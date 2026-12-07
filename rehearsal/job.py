"""Live rehearsal child inside a Windows Job Object, its watchdog, the leftover-process check (spec install-from-link
§5; plan Task 9, I3, M5).

Spawn: suspended -> job (kill on close) -> assigned -> resumed, so the child runs no instruction outside the job and
every process it starts inherits it. Job handle not inheritable: the driver's death closes it and ends the tree.
Windows-only calls live inside functions (I13); off win32 `spawn_in_job` raises JobUnsupported. Windows `<claude>`
must be an `.exe`: the driver refuses a `.cmd` shim before calling here.
"""
from __future__ import annotations

import functools
import json
import os
import re
import subprocess
import sys
import threading
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence

CREATE_SUSPENDED = 0x00000004
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000  # the PowerShell process listing only
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9  # JobObjectExtendedLimitInformation
SYNCHRONIZE = 0x00100000
PROCESS_QUERY_LIMITED_INFORMATION = 0x00001000
WAIT_TIMEOUT = 0x00000102
ERROR_ACCESS_DENIED = 5
KILLED_EXIT_CODE = 1
STDERR_TAIL_BYTES = 64 * 1024
STDERR_PIECE_CHARS = 8192  # readline bound: a newline-free stream still drains in pieces
STDERR_JOIN_SECONDS = 2.0
FAILED_SPAWN_WAIT_SECONDS = 5.0
LIST_SECONDS = 60
# Non-ASCII -> \uXXXX inside the JSON strings: output stays ASCII whatever the console code page.
LIST_SCRIPT = ("$ErrorActionPreference = 'Stop'; "
               '$json = Get-CimInstance Win32_Process | Select-Object ProcessId, CommandLine, ExecutablePath '
               '| ConvertTo-Json -Compress; '
               "[regex]::Replace([string]$json, '[^\\x00-\\x7f]', { param($m) '\\u{0:x4}' -f [int][char]$m.Value })")


class JobUnsupported(Exception):
    """Not Windows: no Job Object, no live rehearsal."""


class JobFailed(Exception):
    """Job create, limit, assign or resume failed; the child was killed first."""


class ProcessListFailed(Exception):
    """The PowerShell process listing failed or timed out."""


@functools.lru_cache(maxsize=None)
def _kernel32() -> Any:
    import ctypes
    from ctypes import wintypes

    kernel32: Any = ctypes.WinDLL('kernel32', use_last_error=True)  # type: ignore[attr-defined,unused-ignore]
    handle = ctypes.c_void_p  # 64-bit handles: an undeclared c_int would truncate them
    kernel32.CreateJobObjectW.restype = handle
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.SetInformationJobObject.argtypes = [handle, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [handle, handle]
    kernel32.TerminateJobObject.restype = wintypes.BOOL
    kernel32.TerminateJobObject.argtypes = [handle, wintypes.UINT]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [handle]
    kernel32.OpenProcess.restype = handle
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.WaitForSingleObject.argtypes = [handle, wintypes.DWORD]
    return kernel32


@functools.lru_cache(maxsize=None)
def _ntdll() -> Any:
    import ctypes

    ntdll: Any = ctypes.WinDLL('ntdll')  # type: ignore[attr-defined,unused-ignore]
    ntdll.NtResumeProcess.restype = ctypes.c_long  # NTSTATUS: negative = failure
    ntdll.NtResumeProcess.argtypes = [ctypes.c_void_p]
    return ntdll


def _kill_on_close_limits() -> Any:
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE set."""
    import ctypes
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [('PerProcessUserTimeLimit', ctypes.c_int64), ('PerJobUserTimeLimit', ctypes.c_int64),
                    ('LimitFlags', wintypes.DWORD), ('MinimumWorkingSetSize', ctypes.c_size_t),
                    ('MaximumWorkingSetSize', ctypes.c_size_t), ('ActiveProcessLimit', wintypes.DWORD),
                    ('Affinity', ctypes.c_size_t), ('PriorityClass', wintypes.DWORD),
                    ('SchedulingClass', wintypes.DWORD)]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [('BasicLimitInformation', BasicLimits), ('IoInfo', ctypes.c_ulonglong * 6),
                    ('ProcessMemoryLimit', ctypes.c_size_t), ('JobMemoryLimit', ctypes.c_size_t),
                    ('PeakProcessMemoryUsed', ctypes.c_size_t), ('PeakJobMemoryUsed', ctypes.c_size_t)]

    limits = ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    return limits


def _windows_error(call: str) -> str:
    import ctypes
    return f'{call}: Windows error {ctypes.get_last_error()}'  # type: ignore[attr-defined,unused-ignore]


class _Tail:
    """Last `limit` UTF-8 bytes of a stream, kept as whole pieces (thread-safe)."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._pieces: deque[tuple[str, int]] = deque()
        self._size = 0
        self._lock = threading.Lock()

    def add(self, piece: str) -> None:
        encoded = piece.encode('utf-8', 'replace')
        if len(encoded) > self._limit:
            encoded = encoded[-self._limit:]
            piece = encoded.decode('utf-8', 'ignore')
        with self._lock:
            self._pieces.append((piece, len(encoded)))
            self._size += len(encoded)
            while self._size > self._limit:
                self._size -= self._pieces.popleft()[1]

    def text(self) -> str:
        with self._lock:
            return ''.join(piece for piece, _ in self._pieces)


class JobChild:
    """A child running inside its own Job Object. Pipes: text, UTF-8, errors='replace'; stderr drained by a daemon
    thread into a bounded tail, so a chatty child never blocks on a full stderr pipe."""

    def __init__(self, process: subprocess.Popen, job_handle: int) -> None:
        self._process = process
        self._job: int | None = job_handle
        self._job_lock = threading.Lock()
        self._stderr = _Tail(STDERR_TAIL_BYTES)
        self._stderr_reader = threading.Thread(target=self._drain_stderr, name='rehearsal-stderr', daemon=True)
        self._stderr_reader.start()

    @property
    def pid(self) -> int:
        return self._process.pid

    def _drain_stderr(self) -> None:
        stream = self._process.stderr
        if stream is None:
            return
        try:
            while True:
                piece = stream.readline(STDERR_PIECE_CHARS)
                if not piece:
                    return
                self._stderr.add(piece)
        except (OSError, ValueError):  # pipe broken or closed under the reader
            return

    def write_line(self, text: str) -> None:
        stdin = self._process.stdin
        assert stdin is not None
        stdin.write(text + '\n')
        stdin.flush()

    def close_stdin(self) -> None:
        stdin = self._process.stdin
        if stdin is not None and not stdin.closed:
            try:
                stdin.close()
            except OSError:  # child already gone: nothing left to tell it
                pass

    def lines(self) -> Iterator[str]:
        """stdout lines without their line end; blocks; ends when every holder of the pipe has exited."""
        stdout = self._process.stdout
        assert stdout is not None
        for line in stdout:
            yield line.rstrip('\r\n')

    def poll(self) -> int | None:
        return self._process.poll()

    def terminate_tree(self) -> None:
        """TerminateJobObject, then close the handle (kill on close ends anything the terminate missed). Idempotent;
        safe after the child exited; the handle closes once."""
        with self._job_lock:
            job, self._job = self._job, None
        if job is None:
            return
        kernel32 = _kernel32()
        try:
            if not kernel32.TerminateJobObject(job, KILLED_EXIT_CODE) and self._process.poll() is None:
                self._process.kill()
        finally:
            kernel32.CloseHandle(job)

    def stderr_tail(self) -> str:
        """Last 64 KiB of stderr; once the child has exited, waits (bounded) for the reader to finish the pipe."""
        if self._process.poll() is not None:
            self._stderr_reader.join(STDERR_JOIN_SECONDS)
        return self._stderr.text()


def _end_failed_spawn(process: subprocess.Popen) -> None:
    try:
        process.kill()
    except OSError:
        pass
    for stream in (process.stdin, process.stdout, process.stderr):
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass
    try:
        process.wait(FAILED_SPAWN_WAIT_SECONDS)
    except subprocess.TimeoutExpired:
        pass


def spawn_in_job(argv: list[str], env: dict[str, str], cwd: Path) -> JobChild:
    """Start `argv` suspended, put it in a new kill-on-close Job Object, resume it (I3). Any job step failing -> the
    child is killed, JobFailed. Popen's own errors (no such program) propagate as OSError."""
    if sys.platform != 'win32':
        raise JobUnsupported('Job Objects exist on Windows only')
    import ctypes

    kernel32, ntdll = _kernel32(), _ntdll()
    process = subprocess.Popen(list(argv), env=dict(env), cwd=str(cwd), stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8',
                               errors='replace', creationflags=CREATE_SUSPENDED | CREATE_NEW_PROCESS_GROUP)
    process_handle = int(process._handle)  # type: ignore[attr-defined]  # Windows Popen keeps the process handle
    job = None
    try:
        job = kernel32.CreateJobObjectW(None, None)  # no security attributes: handle not inheritable
        if not job:
            raise JobFailed(_windows_error('CreateJobObjectW'))
        limits = _kill_on_close_limits()
        if not kernel32.SetInformationJobObject(job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits),
                                                ctypes.sizeof(limits)):
            raise JobFailed(_windows_error('SetInformationJobObject'))
        if not kernel32.AssignProcessToJobObject(job, process_handle):
            raise JobFailed(_windows_error('AssignProcessToJobObject'))
        status = ntdll.NtResumeProcess(process_handle)
        if status < 0:
            raise JobFailed(f'NtResumeProcess: NTSTATUS 0x{status & 0xFFFFFFFF:08X}')
    except BaseException:
        if job:
            kernel32.TerminateJobObject(job, KILLED_EXIT_CODE)
            kernel32.CloseHandle(job)
        _end_failed_spawn(process)
        raise
    return JobChild(process, job)


def process_alive(pid: int) -> bool:
    """Windows: the process exists and has not exited (an exited process still held open counts as gone)."""
    if sys.platform != 'win32':
        raise JobUnsupported('process_alive is Windows-only')
    import ctypes

    kernel32 = _kernel32()
    handle = kernel32.OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ctypes.get_last_error() == ERROR_ACCESS_DENIED  # type: ignore[attr-defined,unused-ignore]
    try:
        return kernel32.WaitForSingleObject(handle, 0) == WAIT_TIMEOUT
    finally:
        kernel32.CloseHandle(handle)


class Watchdog:
    """Calls `on_expire` once after `seconds` on a timer thread, whatever the reader is blocked on; `cancel` stops
    it, also when its timer fires as the cancel lands. `fired` is set before `on_expire` runs."""

    def __init__(self, seconds: float, on_expire: Callable[[], None],
                 timer_factory: Callable[[float, Callable[[], None]], Any] = threading.Timer) -> None:
        self.seconds = seconds
        self.fired = False
        self._on_expire = on_expire
        self._timer_factory = timer_factory
        self._timer: Any = None
        self._cancelled = False
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if self._timer is not None or self._cancelled:
                return
            timer = self._timer_factory(self.seconds, self._expire)
            if isinstance(timer, threading.Thread):
                timer.daemon = True  # a pending watchdog never holds the driver's exit
            self._timer = timer
        timer.start()

    def cancel(self) -> None:
        with self._lock:
            self._cancelled = True
            timer = self._timer
        if timer is not None:
            timer.cancel()

    def _expire(self) -> None:
        with self._lock:
            if self._cancelled or self.fired:
                return
            self.fired = True
        self._on_expire()


@dataclass(frozen=True)
class ProcessRow:
    pid: int
    command: str
    exe: str


def rows_from_json(text: str) -> list[ProcessRow]:
    """ConvertTo-Json output: one object comes as a dict, null fields as ''; rows without an int pid dropped."""
    data = json.loads(text) if text.strip() else None
    items = [data] if isinstance(data, dict) else data if isinstance(data, list) else []
    rows: list[ProcessRow] = []
    for item in items:
        pid = item.get('ProcessId') if isinstance(item, dict) else None
        if isinstance(pid, int) and not isinstance(pid, bool):
            rows.append(ProcessRow(pid, item.get('CommandLine') or '', item.get('ExecutablePath') or ''))
    return rows


def list_processes() -> list[ProcessRow]:
    """Every process: pid, command line, program path (Win32_Process through Windows PowerShell 5.1, JSON)."""
    if sys.platform != 'win32':
        raise JobUnsupported('list_processes is Windows-only')
    system_root = os.environ.get('SystemRoot') or os.environ.get('windir')
    if not system_root:
        raise ProcessListFailed('SystemRoot is not set')
    powershell = Path(system_root) / 'System32' / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'
    try:
        result = subprocess.run([str(powershell), '-NoProfile', '-NonInteractive', '-Command', LIST_SCRIPT],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=LIST_SECONDS,
                                creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ProcessListFailed(f'{type(exc).__name__}: {exc}') from None
    if result.returncode != 0:
        last = result.stderr.decode('utf-8', 'replace').strip().splitlines()[-1:] or ['']
        raise ProcessListFailed(f'powershell exit {result.returncode}: {last[0][:300]}')
    try:
        return rows_from_json(result.stdout.decode('utf-8', 'replace'))
    except ValueError as exc:
        raise ProcessListFailed(f'not JSON: {exc}') from None


def _stage_forms(stage: Path) -> list[str]:
    """As given, `/`-separated, MSYS `/c/...`, JSON-escaped `\\\\`; same forms as redact.path_forms (lone copy)."""
    text = str(stage).rstrip('\\/')
    slashed = text.replace('\\', '/')
    forms = [text, slashed]
    if len(slashed) > 2 and slashed[1] == ':' and slashed[0].isalpha():
        forms.append('/' + slashed[0].lower() + slashed[2:])
    if '\\' in text:
        forms.append(text.replace('\\', '\\\\'))
    return [form for index, form in enumerate(forms) if form and form not in forms[:index]]


def survivors(stage: Path, rows: Sequence[ProcessRow]) -> list[ProcessRow]:
    """Rows naming the stage `<S>` in their command line or program path, any case, any path form; the next character
    may not continue the folder name (`...-1` never matches `...-10`; `<S>.guard` does). Residual (stated): CIM does
    not expose a process's working folder, so a leftover that only sits in `<S>` goes unseen. The caller drops its
    own pid when its command line names the stage."""
    forms = _stage_forms(stage)
    pattern = re.compile('(?:' + '|'.join(re.escape(form) for form in forms) + r')(?![A-Za-z0-9_-])', re.IGNORECASE)
    return [row for row in rows if pattern.search(row.command) or pattern.search(row.exe)]
