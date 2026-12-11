"""Process identity: whether the process behind a record is still that session (Windows, Linux, macOS, other POSIX),
and the pid view it was recorded in.

One copy, shared by sessions.py and the Pi session hook. Stdlib only; sessions_base and sessions_land_state import
their names back."""
from __future__ import annotations

import calendar
import enum
import functools
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

LSTART_FORMAT = '%a %b %d %H:%M:%S %Y'  # macOS `ps -o lstart`, Claude Code's procStart there (CIDE #12)
PS_SECONDS = 5
PS = '/bin/ps'  # macOS identity reads: full path, fixed env; a PATH `ps` forged the chain
PS_ENV = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}

# Windows process checks, through kernel32.
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259
ERROR_INVALID_PARAMETER = 87
FILETIME_PER_SECOND = 10_000_000


class State(enum.Enum):
    RUNNING = 'running'
    UNVERIFIED = 'unverified'  # the process exists, but its start time could not be checked
    GONE = 'gone'


def _lstart_seconds(text: str) -> int | None:
    """`ps -o lstart` text (UTC, C locale) as seconds since the epoch: Claude Code runs ps with TZ=UTC (CIDE #12)."""
    try:
        return calendar.timegm(time.strptime(text.strip(), LSTART_FORMAT))
    except (ValueError, OverflowError):
        return None


def _int_or_none(value: object) -> int | None:
    try:
        return int(str(value))
    except ValueError:
        return None


def _read_proc(path: str) -> str:
    return Path(path).read_text(encoding='utf-8', errors='replace')


@functools.lru_cache(maxsize=1)
def _kernel32():
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    kernel32.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    return kernel32


def _creation_filetime(kernel32, handle) -> int | None:
    import ctypes
    from ctypes import wintypes
    times = [wintypes.FILETIME() for _ in range(4)]
    if not kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
        return None
    return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime


def _windows_state(pid: int, proc_start: int | None) -> State:
    """Windows reuses process ids, so a live process whose creation time differs from the record's by more
    than a second is a stranger."""
    import ctypes
    from ctypes import wintypes
    kernel32 = _kernel32()
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        # 87: no such process. Anything else (5 is access denied) means it exists but is not ours
        # to open; listing it unverified beats hiding a live session.
        return State.GONE if ctypes.get_last_error() == ERROR_INVALID_PARAMETER else State.UNVERIFIED
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return State.UNVERIFIED
        if code.value != STILL_ACTIVE:
            return State.GONE
        if proc_start is None:
            return State.RUNNING
        created = _creation_filetime(kernel32, handle)
        if created is None:
            return State.UNVERIFIED
        return State.RUNNING if abs(created - proc_start) <= FILETIME_PER_SECOND else State.GONE
    finally:
        kernel32.CloseHandle(handle)


def _stat_fields(text: str) -> tuple[str, str] | None:
    """The state and the start time from a /proc/<pid>/stat line, or None if it cannot be parsed.

    The start time is field 22 (`starttime`). The command name in field 2 can hold spaces and brackets, so the
    fields are counted after the last ')': the first is the state (field 3), the twentieth the start time.
    """
    close = text.rfind(')')
    if close < 0:
        return None
    fields = text[close + 1:].split()
    if len(fields) < 20:
        return None
    return fields[0], fields[19]


def _posix_state(pid: int, alive: State, kill: Callable[[int, int], None] = os.kill) -> State:
    """Whether a process exists, by os.kill(pid, 0), which on POSIX sends no signal.

    Never on Windows: there CPython turns every signal but CTRL_C_EVENT and CTRL_BREAK_EVENT into
    TerminateProcess, so the call would kill the session.
    """
    if sys.platform == 'win32' and kill is os.kill:
        raise RuntimeError('os.kill(pid, 0) terminates the process on Windows')
    try:
        kill(pid, 0)
    except ProcessLookupError:
        return State.GONE
    except OSError:  # PermissionError: it exists, and belongs to another user
        return State.UNVERIFIED
    return alive


def _ps_start(pid: int, run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> int | None:
    """A process's start on macOS, by `ps` in the C locale (English names, as strptime reads them) and in UTC, as
    Claude Code writes procStart."""
    try:
        done = run([PS, '-o', 'lstart=', '-p', str(pid)], capture_output=True, text=True, timeout=PS_SECONDS,
                   env={**PS_ENV, 'TZ': 'UTC'})
    except (OSError, subprocess.SubprocessError):
        return None
    return _lstart_seconds(done.stdout) if done.returncode == 0 and done.stdout.strip() else None


def _darwin_state(pid: int, proc_start: int | None, start_of: Callable[[int], int | None] = _ps_start,
                  kill: Callable[[int, int], None] = os.kill) -> State:
    """macOS records carry the start as whole seconds (CIDE #12): a live pid whose start differs was reused."""
    alive = _posix_state(pid, State.RUNNING, kill)
    if alive is not State.RUNNING or proc_start is None:
        return alive
    started = start_of(pid)
    if started is None:
        return State.UNVERIFIED
    return State.RUNNING if abs(started - proc_start) <= 1 else State.GONE


def _linux_state(pid: int, proc_start: int | None, read: Callable[[str], str] = _read_proc,
                 kill: Callable[[int, int], None] = os.kill) -> State:
    """Linux records carry the start time from /proc (clock ticks since boot), which must match exactly."""
    try:
        text = read(f'/proc/{pid}/stat')
    except FileNotFoundError:
        return State.GONE
    except OSError:  # /proc hidden from this user: existence only
        return _posix_state(pid, State.UNVERIFIED, kill)
    parsed = _stat_fields(text)
    if parsed is None:
        return State.UNVERIFIED
    state, started = parsed
    if state == 'Z':
        return State.GONE
    if proc_start is None:
        return State.RUNNING
    return State.RUNNING if _int_or_none(started) == proc_start else State.GONE


def process_state(pid: int, proc_start: int | None) -> State:
    """Whether the process behind a session record is still that session."""
    if sys.platform == 'win32':
        return _windows_state(pid, proc_start)
    if sys.platform.startswith('linux'):
        return _linux_state(pid, proc_start)
    if sys.platform == 'darwin':
        return _darwin_state(pid, proc_start)
    return _posix_state(pid, State.RUNNING)  # others: existence only, untested


PID_MOST = 2 ** 31 - 1  # pid_t's top: past it os.kill overflows; ctypes cuts a Windows id to 32 bits (another process)


def pid_from_text(text: object) -> int | None:
    """A pid from env text (SINTER_PI_PID): ASCII digits only (int() takes other scripts' digits), > 0, <= PID_MOST;
    else None."""
    if not isinstance(text, str) or not re.fullmatch('[0-9]+', text):
        return None
    digits = text.lstrip('0')
    if len(digits) > len(str(PID_MOST)):  # before int(): a long text never reaches its digit limit
        return None
    pid = int(digits or '0')
    return pid if 0 < pid <= PID_MOST else None


def pid_view(platform: str = sys.platform, readlink: Callable[[str], str] = os.readlink) -> str:
    """The PID namespace this process's pids belong to (spec G2, review I1). Linux: `pid:[<inode>]`; the Bash sandbox
    gives each command a namespace of its own, so a pid in a lock written there means nothing outside it. `host`
    elsewhere, or when /proc cannot be read. Tests fake it."""
    if not platform.startswith('linux'):
        return 'host'
    try:
        return readlink('/proc/self/ns/pid')
    except OSError:
        return 'host'


def same_view(view: str | None, here: str) -> bool:
    """Whether a pid recorded in pid view `view` can be checked from `here` (this process's pid_view): a pid from
    another view counts as running (sessions_pi_state._alive's rule). None (no view recorded): unknown on Linux,
    where pid views exist; elsewhere every pid is the host's."""
    if view is None:
        return not sys.platform.startswith('linux')
    return view == here


def process_creation_time(pid: int) -> int | None:
    """When a process started, in its session record's unit: a FILETIME on Windows, clock ticks since boot on
    Linux, seconds since the epoch on macOS (`ps lstart`, UTC). None on other platforms, or when the process cannot
    be read. `check`, the Pi session hook and the tests use it."""
    if sys.platform == 'win32':
        kernel32 = _kernel32()
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            return _creation_filetime(kernel32, handle)
        finally:
            kernel32.CloseHandle(handle)
    if sys.platform.startswith('linux'):
        try:
            parsed = _stat_fields(_read_proc(f'/proc/{pid}/stat'))
        except OSError:
            return None
        return _int_or_none(parsed[1]) if parsed else None
    if sys.platform == 'darwin':
        return _ps_start(pid)
    return None
