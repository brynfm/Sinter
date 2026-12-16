"""Caller identity (j508 spec D2): the process chain above this one, its nearest harness, the Claude session rows it
proves, the owner's console proof, the project's db path. Stdlib only, no sessions import: the git pre-push hook and
hooks/compact-handoff.py load it. Readers only: callers decide. Tests inject the walk and the console."""
from __future__ import annotations

import calendar
import decimal
import json
import os
import re
import secrets
import sqlite3
import string
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

CHAIN_HOPS_MAX = 64  # walk length cap: a loop or a deep tree is never the caller's own chain
ROLE_CONFIRM_SECONDS = 60  # owner's time to type the code back
OWNER_PROMPT = 'Only the user types this code; a chat or agent never does. Type {code} to {action}:'
CODE_LETTERS = 4
FILETIME_PER_SECOND = 10_000_000
LSTART_FORMAT = '%a %b %d %H:%M:%S %Y'  # macOS `ps -o lstart` in UTC: Claude Code's procStart there
PS = '/bin/ps'  # full path, fixed env: a PATH `ps` could forge the chain
PS_ENV = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'TZ': 'UTC'}
PS_SECONDS = 0.8  # inside the 1 s identity budget
PROC_ROOT = Path('/proc')  # Linux process files (tests point it at a temp folder)
PROJECT_DB = Path('.claude', 'session-roles', 'sessions.db')  # the role db under a main tree: sessions_base.DATABASE
# git from a windowless hook flashes no console; stdlib's constant (this module imports no sessions_base)
NO_WINDOW: int = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
HARNESSES = ('claude', 'pi', 'antigravity', 'codex')
# Pi's entry script as node's script argument (as sessions_strays.PI_CLI); Codex CLI's npm package in node's command
PI_CLI = re.compile(r'pi-coding-agent[\\/]dist[\\/](?:[^\\/]+[\\/])*cli\.js\Z', re.IGNORECASE)
CODEX_PACKAGE = '@openai/codex'
NODE_VALUE_OPTIONS = {'-r', '--require', '--import', '--loader', '--experimental-loader', '-C', '--conditions',
                      '--title', '--env-file', '--inspect-port', '--debug-port', '--input-type', '--redirect-warnings'}
NODE_EVAL_OPTIONS = {'-e', '--eval', '-p', '--print'}
_NODE_PATH = re.compile(r'\s*(?:"[^"]*"|.*?node(?:\.exe)?(?=\s|\Z)|\S+)', re.IGNORECASE)
_ARGUMENT = re.compile(r'(?:"[^"]*"|[^\s"])+')
PI_ENV_KEYS = ('PI_CODING_AGENT', 'PI_SESSION_ID', 'SINTER_PI_MARK')  # present, empty too = Pi's shell
SESSION_ENV = 'CLAUDE_CODE_SESSION_ID'


@dataclass(frozen=True)
class Proc:
    pid: int
    parent: int
    name: str  # exe name (Windows), comm (Linux), ps comm (macOS)
    created: int  # FILETIME (Windows), clock ticks since boot (Linux), epoch seconds (macOS): procStart's units
    command: str  # read for `node` only, else ''


@dataclass(frozen=True)
class Caller:
    harness: str | None  # one of HARNESSES, None = no harness seen
    how: str  # 'env' | 'bridge' | 'anonymous' | 'worker'
    session_rows: tuple[int, ...]  # sessions.id rows proven; () for every non-Claude caller
    walk_readable: bool


class Console(Protocol):
    def ask(self, prompt: str, seconds: int) -> str | None: ...


class WalkUnreadable(Exception):
    """A row of the chain cannot be read here (denied, a listed parent unopenable, past the deadline): read_walk ->
    None, never a shorter walk that drops a harness."""


class ProjectUnknown(Exception):
    """git cannot say which project `cwd` is in (failed, timed out, missing): a fence refuses, never reads 'no db'."""


# -- the walk ----------------------------------------------------------------------------------------------------------

def walk_from(start: int, hop: Callable[[int], Proc | None]) -> list[Proc]:
    """`start` and its ancestors, nearest first. `hop` -> None = that pid is gone; raises (WalkUnreadable) = it cannot
    be read here, and so does the walk (T2-I1: never a shorter walk). Ends at a gone parent, a parent created after
    its child (a reused pid), a loop, pid <= 0, or CHAIN_HOPS_MAX rows. `start` gone -> []."""
    walk: list[Proc] = []
    current = hop(start)
    while current is not None and len(walk) < CHAIN_HOPS_MAX:
        walk.append(current)
        if current.parent <= 0 or any(row.pid == current.parent for row in walk):
            break
        parent = hop(current.parent)
        if parent is None or parent.created > current.created:
            break
        current = parent
    return walk


def _short_name(name: str) -> str:
    base = name.replace('\\', '/').rsplit('/', 1)[-1].lower()
    return base[:-4] if base.endswith('.exe') else base


def _kernel32() -> Any:
    import ctypes
    return ctypes.WinDLL('kernel32', use_last_error=True)  # type: ignore[attr-defined,unused-ignore]


def _windows_table() -> dict[int, tuple[int, str]]:
    """pid -> (parent pid, exe name), one Toolhelp32 snapshot (~10 ms; never the PowerShell CIM lister)."""
    import ctypes
    from ctypes import wintypes

    class ProcessEntry(ctypes.Structure):
        _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD), ('th32ProcessID', wintypes.DWORD),
                    ('th32DefaultHeapID', ctypes.c_size_t), ('th32ModuleID', wintypes.DWORD),
                    ('cntThreads', wintypes.DWORD), ('th32ParentProcessID', wintypes.DWORD),
                    ('pcPriClassBase', ctypes.c_long), ('dwFlags', wintypes.DWORD),
                    ('szExeFile', ctypes.c_wchar * 260)]

    kernel32 = _kernel32()
    kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ProcessEntry)]
    kernel32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ProcessEntry)]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
    if snapshot is None or snapshot == ctypes.c_void_p(-1).value:
        raise OSError('no process snapshot')
    rows: dict[int, tuple[int, str]] = {}
    try:
        entry = ProcessEntry()
        entry.dwSize = ctypes.sizeof(ProcessEntry)
        more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            rows[int(entry.th32ProcessID)] = (int(entry.th32ParentProcessID), str(entry.szExeFile))
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return rows


def _windows_process(pid: int, need_command: bool) -> tuple[int, str] | None:
    """(creation FILETIME, command line or '') of `pid`; unopenable, unreadable, or a needed command line unread ->
    None (a node row's marker is its command: never read as none)."""
    import ctypes
    from ctypes import wintypes

    class UnicodeString(ctypes.Structure):
        _fields_ = (('Length', wintypes.USHORT), ('MaximumLength', wintypes.USHORT), ('Buffer', ctypes.c_void_p))

    kernel32 = _kernel32()
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel32.GetProcessTimes(handle, *(ctypes.byref(item) for item in times)):
            return None
        created = (int(times[0].dwHighDateTime) << 32) | int(times[0].dwLowDateTime)
        if not need_command:
            return created, ''
        ntdll = ctypes.WinDLL('ntdll')  # type: ignore[attr-defined,unused-ignore]
        ntdll.NtQueryInformationProcess.restype = wintypes.LONG
        ntdll.NtQueryInformationProcess.argtypes = (ctypes.c_void_p, wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG,
                                                    ctypes.POINTER(wintypes.ULONG))
        size = wintypes.ULONG()
        ntdll.NtQueryInformationProcess(handle, 60, None, 0, ctypes.byref(size))  # 60: the command line
        if not size.value:
            return None
        buffer = ctypes.create_string_buffer(size.value)
        if ntdll.NtQueryInformationProcess(handle, 60, buffer, size, ctypes.byref(size)) != 0:
            return None
        text = UnicodeString.from_buffer(buffer)
        return created, ctypes.wstring_at(text.Buffer, text.Length // 2) if text.Buffer else ''
    finally:
        kernel32.CloseHandle(handle)


def _windows_hop() -> Callable[[int], Proc | None]:
    table = _windows_table()

    def hop(pid: int) -> Proc | None:
        if pid not in table:
            return None  # exited: the chain ends (a detached start)
        parent, name = table[pid]
        read = _windows_process(pid, _short_name(name) == 'node')
        if read is None:  # listed but denied (another account, a service): its marker unknown
            raise WalkUnreadable(f'{name} ({pid}) listed, not readable')
        return Proc(pid, parent, name, read[0], read[1])
    return hop


def _linux_hop(pid: int) -> Proc | None:
    """/proc/<pid>/stat: comm (field 2, may hold spaces or ')'), ppid (4), starttime (22); cmdline for node only."""
    try:
        text = (PROC_ROOT / str(pid) / 'stat').read_text(encoding='utf-8', errors='replace')
        head, tail = text.rsplit(')', 1)
        fields = tail.split()
        name = head.split('(', 1)[1]
        command = ''
        if _short_name(name) == 'node':
            command = ' '.join((PROC_ROOT / str(pid) / 'cmdline').read_bytes().decode(errors='replace').split('\0')).strip()
        return Proc(pid, int(fields[1]), name, int(fields[19]), command)
    except (OSError, ValueError, IndexError) as error:  # an orphan is re-parented: a failed read is never "gone"
        raise WalkUnreadable(f'/proc/{pid} unreadable') from error


def _ps_walk(start: int, clock: Callable[[], float] = time.monotonic) -> list[Proc]:
    """One `ps -A` table (macOS, other POSIX): pid, ppid, lstart (5 words, UTC), comm; args for node only. Every ps
    call shares one PS_SECONDS deadline (T2-M2); past it, a pid missing from the table or an args read failing ->
    WalkUnreadable (T2-I1)."""
    deadline = clock() + PS_SECONDS

    def left() -> float:
        remaining = deadline - clock()
        if remaining <= 0:
            raise WalkUnreadable('ps past the walk deadline')
        return remaining
    ran = subprocess.run([PS, '-A', '-o', 'pid=,ppid=,lstart=,comm='], capture_output=True, text=True,
                         timeout=left(), env=PS_ENV, stdin=subprocess.DEVNULL)
    if ran.returncode != 0:
        raise OSError('ps failed')
    table: dict[int, tuple[int, int, str]] = {}
    for line in ran.stdout.splitlines():
        parts = line.split(None, 7)
        started = start_value(' '.join(parts[2:7])) if len(parts) == 8 else None
        if started is not None and parts[0].isdigit() and parts[1].isdigit():
            table[int(parts[0])] = (int(parts[1]), started, parts[7])

    def hop(pid: int) -> Proc | None:
        if pid not in table:  # ps -A lists every process: missing or unparsed = unreadable
            raise WalkUnreadable(f'pid {pid} not in the ps table')
        parent, started, name = table[pid]
        command = ''
        if _short_name(name) == 'node':
            args = subprocess.run([PS, '-o', 'args=', '-p', str(pid)], capture_output=True, text=True,
                                  timeout=left(), env=PS_ENV, stdin=subprocess.DEVNULL)
            if args.returncode != 0:
                raise WalkUnreadable(f'node {pid} args unread')
            command = args.stdout.strip()
        return Proc(pid, parent, name, started, command)
    return walk_from(start, hop)


def _ns_levels() -> int:
    """NSpid values in /proc/self/status (as sessions_process_chain._ns_levels): over 1 = a nested pid namespace."""
    status = (PROC_ROOT / 'self' / 'status').read_text(encoding='utf-8', errors='replace')
    return next((len(line.split()) - 1 for line in status.splitlines() if line.startswith('NSpid:')), 1)


def _linux_walk(start: int) -> list[Proc]:
    """T2-M1 (as j260 chain_state): a walk ending at a root (parent <= 0) inside a nested pid namespace ended at the
    namespace's root, its real parent unseen -> WalkUnreadable."""
    walk = walk_from(start, _linux_hop)
    if walk and walk[-1].parent <= 0 and _ns_levels() > 1:
        raise WalkUnreadable('walk ends at a nested pid namespace root')
    return walk


def _walk_here(start: int) -> list[Proc]:
    if sys.platform == 'win32':
        return walk_from(start, _windows_hop())
    if sys.platform.startswith('linux'):
        return _linux_walk(start)
    return _ps_walk(start)


def read_walk(pid: int | None = None) -> list[Proc] | None:
    """This process's chain upward (`pid` None = this process), nearest first; None = unreadable here (any read
    error, unknown start). Never raises: a gate never crashes."""
    try:
        return _walk_here(os.getpid() if pid is None else pid) or None
    except Exception:  # ruling: any read error = unreadable, never a crash
        return None


# -- markers -----------------------------------------------------------------------------------------------------------

def _node_script(arguments: Sequence[str]) -> str | None:
    """node's script: first argument after argv[0] that is no node option nor its value, or the one after `--`."""
    rest = iter(arguments[1:])
    for argument in rest:
        if argument == '--':
            return next(rest, None)
        if argument.split('=', 1)[0] in NODE_EVAL_OPTIONS:
            return None
        if argument in NODE_VALUE_OPTIONS:
            next(rest, None)
        elif argument == '-' or not argument.startswith('-'):
            return argument
    return None


def _command_arguments(command: str) -> list[str]:
    found = _NODE_PATH.match(command)
    first = found.group().strip() if found is not None else ''
    rest = command[found.end():] if found is not None else command
    return [first.replace('"', ''), *(argument.replace('"', '') for argument in _ARGUMENT.findall(rest))]


def marker(proc: Proc) -> str | None:
    """'claude' | 'pi' | 'antigravity' (agy) | 'codex' by exe name (`codex*`: the Codex app's helper exes too); a
    `node` row by its command: Pi's cli.js as script -> 'pi', the Codex npm package -> 'codex'. Else None."""
    short = _short_name(proc.name)
    if short in ('claude', 'pi'):
        return short
    if short == 'agy':
        return 'antigravity'
    if short.startswith('codex'):
        return 'codex'
    if short == 'node':
        script = _node_script(_command_arguments(proc.command))
        if script is not None and PI_CLI.search(script) is not None:
            return 'pi'
        if script is not None and CODEX_PACKAGE + '/' in script.replace('\\', '/').lower():
            return 'codex'
    return None


def nearest_harness(walk: list[Proc]) -> str | None:
    """agy anywhere in the walk -> 'antigravity' (j215 ruling); else the nearest marker; None = none."""
    found = [marker(proc) for proc in walk]
    if 'antigravity' in found:
        return 'antigravity'
    return next((name for name in found if name is not None), None)


# -- Claude identity ---------------------------------------------------------------------------------------------------

def config_root(env: Mapping[str, str]) -> Path:
    """Claude Code's config root: CLAUDE_CONFIG_DIR, else ~/.claude."""
    return Path(env['CLAUDE_CONFIG_DIR']) if env.get('CLAUDE_CONFIG_DIR') else Path.home() / '.claude'


def start_value(value: object) -> int | None:
    """A process start: a decimal (Claude Code's procStart, a FILETIME or ticks) or macOS lstart text (UTC)."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(decimal.Decimal(str(value)))
    except (decimal.InvalidOperation, ValueError, OverflowError):
        try:
            return calendar.timegm(time.strptime(str(value).strip(), LSTART_FORMAT))
        except (ValueError, OverflowError):
            return None


def _same_start(first: int, second: int) -> bool:
    """One process's start read twice: a FILETIME drifts within a second; macOS whole seconds by one; Linux exact."""
    return abs(first - second) <= {'win32': FILETIME_PER_SECOND, 'darwin': 1}.get(sys.platform, 0)


def _record(env: Mapping[str, str]) -> tuple[int, int] | None:
    """(pid, start) of this session's CLAUDE_PID record (<config root>/sessions/<pid>.json); unreadable -> None."""
    try:
        pid = int(env.get('CLAUDE_PID', ''))
        data = json.loads((config_root(env) / 'sessions' / f'{pid}.json').read_text(encoding='utf-8'))
        start = start_value(data.get('procStart'))
        if pid <= 0 or int(data['pid']) != pid or start is None:
            return None
        return pid, start
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _env_rows(conn: sqlite3.Connection, session_id: str) -> tuple[int, ...]:
    found = conn.execute('SELECT id FROM sessions WHERE conversation_id = ? UNION '
                         'SELECT session FROM former_ids WHERE conversation_id = ?', (session_id, session_id))
    return tuple(sorted({int(row[0]) for row in found}))


def _running_record(env: Mapping[str, str], walk: list[Proc] | None) -> tuple[int, int] | None:
    """(pid, start) of the CLAUDE_PID record when that pid is in this walk with the same creation time (an ancestor:
    running; never a reused pid or a forged CLAUDE_PID)."""
    record = _record(env)
    if record is None or walk is None:
        return None
    pid, start = record
    return record if any(proc.pid == pid and _same_start(proc.created, start) for proc in walk) else None


def runs_as(env: Mapping[str, str], walk: list[Proc] | None, pid: int | None, start: int | None) -> bool:
    """The caller is process pid+start, proven as the /clear bridge proves it (spec D3: a legacy holder that is the
    caller's own running session under a new conversation id)."""
    own = _running_record(env, walk)
    return own is not None and pid == own[0] and start is not None and _same_start(start, own[1])


def _bridge_rows(conn: sqlite3.Connection, env: Mapping[str, str], walk: list[Proc]) -> tuple[int, ...]:
    """/clear bridge: the running CLAUDE_PID record's pid+start (_running_record) == an active Claude member's stored
    pid/proc_start."""
    record = _running_record(env, walk)
    if record is None:
        return ()
    pid, start = record
    found = conn.execute("SELECT session_row, proc_start FROM role_members WHERE harness = 'claude' AND pid = ? "
                         'AND left_at IS NULL AND session_row IS NOT NULL', (pid,))
    return tuple(sorted({int(row[0]) for row in found
                         if (stored := start_value(row[1])) is not None and _same_start(stored, start)}))


def resolve(env: Mapping[str, str], project: Path, walk: list[Proc] | None,
            conn: sqlite3.Connection | None) -> Caller:
    """Who calls (spec D2). Nearest non-Claude harness -> that harness, no Claude env read; another harness marker
    above it -> 'worker', else 'anonymous'. Claude: CLAUDE_CODE_SESSION_ID -> sessions or former_ids rows ('env');
    else the /clear bridge ('bridge'). Claude env counts only when the readable walk's nearest harness is claude
    (T2-I3): no harness in the walk (a detached retry) or an unreadable walk -> 'anonymous'. `project`: the caller's
    project folder (`conn` is its db)."""
    readable = walk is not None
    nearest = nearest_harness(walk) if walk is not None else None
    if walk is not None and nearest not in (None, 'claude'):
        at = next(index for index, proc in enumerate(walk) if marker(proc) == nearest)
        above = any(marker(proc) is not None for proc in walk[at + 1:])
        return Caller(nearest, 'worker' if above else 'anonymous', (), readable)
    if conn is not None and walk is not None and nearest == 'claude':
        try:
            rows = _env_rows(conn, env[SESSION_ENV]) if env.get(SESSION_ENV) else ()
            if rows:
                return Caller('claude', 'env', rows, readable)
            rows = _bridge_rows(conn, env, walk)
            if rows:
                return Caller('claude', 'bridge', rows, readable)
        except sqlite3.Error:  # no such table (older schema), a locked or damaged file: nothing proven
            pass
    return Caller(nearest, 'anonymous', (), readable)


# -- the owner at the console ------------------------------------------------------------------------------------------

def _has_key(env: Mapping[str, str], name: str) -> bool:
    return any(key.upper() == name for key in env) if sys.platform == 'win32' else name in env


def _harness_env(env: Mapping[str, str]) -> bool:
    """A harness's env marks (as sessions_directory._terminal_only): CLAUDE_CODE_SESSION_ID present (empty too), Pi's
    keys or AI_AGENT=pi, any ANTIGRAVITY_ key."""
    if _has_key(env, SESSION_ENV) or any(_has_key(env, name) for name in PI_ENV_KEYS):
        return True
    if any(key.upper() == 'AI_AGENT' and value.strip().lower() == 'pi' for key, value in env.items()):
        return True
    return any(key.upper().startswith('ANTIGRAVITY_') for key in env)


def owner_at_console(env: Mapping[str, str], walk: list[Proc] | None, console: Console | None, action: str) -> bool:
    """The owner's proof (spec D2): walk readable with no harness marker, no harness env marks, AND 4 random letters
    typed back at this process's console within ROLE_CONFIRM_SECONDS. A detached or new-window start passes the walk
    but cannot type the code."""
    if walk is None or any(marker(proc) is not None for proc in walk) or _harness_env(env) or console is None:
        return False
    code = ''.join(secrets.choice(string.ascii_uppercase) for _ in range(CODE_LETTERS))
    began = time.monotonic()
    try:
        answer = console.ask(OWNER_PROMPT.format(code=code, action=action), ROLE_CONFIRM_SECONDS)
    except Exception:  # a console that fails mid-read proves nothing
        return False
    in_time = time.monotonic() - began <= ROLE_CONFIRM_SECONDS
    return answer is not None and in_time and secrets.compare_digest(answer.strip().upper(), code)


class _WindowsConsole:
    """Prompt on CONOUT$; keys read by msvcrt, which reads the console input (CONIN$), never stdin."""

    def __init__(self, output: Any) -> None:
        self.output = output

    def ask(self, prompt: str, seconds: int) -> str | None:
        import msvcrt
        while msvcrt.kbhit():  # type-ahead typed before the prompt does not count
            msvcrt.getwch()
        self.output.write(prompt + ' ')
        self.output.flush()
        typed: list[str] = []
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if not msvcrt.kbhit():
                time.sleep(0.05)
                continue
            char = msvcrt.getwch()
            if char in '\r\n':
                self.output.write('\n')
                self.output.flush()
                return ''.join(typed)
            if char in ('\x00', '\xe0'):
                msvcrt.getwch()  # a special key's second code
            elif char == '\b' and typed:
                typed.pop()
                self.output.write('\b \b')
            elif char == '\x03':
                break
            elif char.isprintable():
                typed.append(char)
                self.output.write(char)
            self.output.flush()
        self.output.write('\n')
        self.output.flush()
        return None


class _TtyConsole:
    """Prompt and answer on /dev/tty, the controlling terminal; never stdin."""

    def __init__(self, tty: Any) -> None:
        self.tty = tty

    def ask(self, prompt: str, seconds: int) -> str | None:
        self._flush_input()
        self.tty.write(prompt + ' ')
        self.tty.flush()
        typed: list[str] = []
        deadline = time.monotonic() + seconds
        while (remaining := deadline - time.monotonic()) > 0:  # T2-M5: keys as they come; a raw tty never blocks
            if not self._wait(remaining):
                continue
            chunk = self._read()
            if not chunk:  # the tty closed
                break
            for char in chunk:
                if char in '\r\n':
                    self.tty.write('\n')
                    self.tty.flush()
                    return ''.join(typed)
                if char in ('\x7f', '\b'):
                    typed = typed[:-1]
                elif char == '\x03':
                    remaining = 0
                    break
                elif char.isprintable():
                    typed.append(char)
            if remaining <= 0:
                break
        self.tty.write('\n')
        self.tty.flush()
        return None

    def _flush_input(self) -> None:
        import termios
        termios.tcflush(self.tty.fileno(), termios.TCIFLUSH)  # type: ignore[attr-defined,unused-ignore]  # no type-ahead

    def _wait(self, seconds: float) -> bool:
        import select
        return bool(select.select([self.tty], [], [], seconds)[0])

    def _read(self) -> str:
        return os.read(self.tty.fileno(), 64).decode('utf-8', errors='replace')


def open_console() -> Console | None:
    """This process's own console (Windows CONIN$/CONOUT$, POSIX /dev/tty), never stdin; None when there is none (a
    detached start, a service, a pipe-only session)."""
    try:
        if sys.platform == 'win32':
            with open('CONIN$', encoding='utf-8'):
                pass
            return _WindowsConsole(open('CONOUT$', 'w', encoding='utf-8'))
        return _TtyConsole(open('/dev/tty', 'r+', encoding='utf-8', buffering=1))
    except OSError:
        return None


# -- the project's db --------------------------------------------------------------------------------------------------

def project_db(cwd: Path, timeout_s: float = 5.0) -> Path | None:
    """The main tree's sessions.db for `cwd` (a worktree too): `git rev-parse --git-common-dir` -> its parent ->
    .claude/session-roles/sessions.db. Not checked to exist. None = git says cwd is in no repo (no db: a fence
    allows). Raises ProjectUnknown when git fails, times out, is missing, refuses the repo, prints nothing or prints
    what is not UTF-8 (T2-M4, F-I1): a fence refuses on it, never reads it as None. git prints paths in UTF-8 (Git
    for Windows too): the locale's code page garbled a non-ASCII main tree's path into a folder that does not exist."""
    try:
        ran = subprocess.run(['git', 'rev-parse', '--git-common-dir'], cwd=cwd, capture_output=True,
                             encoding='utf-8', errors='strict', timeout=timeout_s, stdin=subprocess.DEVNULL,
                             env={**os.environ, 'LC_ALL': 'C'},
                             creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    except UnicodeDecodeError as error:  # the bytes only: never echoed (a path)
        raise ProjectUnknown('git: output is not UTF-8') from error
    except (OSError, subprocess.SubprocessError) as error:
        raise ProjectUnknown(f'git: {error}') from error
    found = ran.stdout.strip()
    if ran.returncode != 0 and 'not a git repository' in ran.stderr:  # LC_ALL=C: git's own words
        return None
    if ran.returncode != 0 or not found:
        raise ProjectUnknown(f'git rev-parse exit {ran.returncode}')
    common = Path(found) if Path(found).is_absolute() else Path(cwd) / found
    return common.resolve().parent / PROJECT_DB


def project_main(db: Path) -> Path:
    """The main tree holding `db`, a project_db answer."""
    return db.parents[len(PROJECT_DB.parts) - 1]


def db_uri(db: Path) -> str:
    """`db`'s read-only SQLite URI (absolute; a space or '#' escaped). A UNC path (a share, or a mapped drive
    resolve() names by its share) gets an empty authority: SQLite refuses `file://server/...` (F-M1)."""
    uri = Path(os.path.abspath(db)).as_uri()
    if not uri.startswith('file:///'):
        uri = 'file:////' + uri[len('file://'):]
    return uri + '?mode=ro'
