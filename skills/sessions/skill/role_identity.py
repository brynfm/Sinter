"""Caller identity (j508 spec D2): the process chain above this one, its nearest harness, the Claude session rows it
proves, the owner's console proof, the project's db path. Stdlib and the leaves below only, no sessions import: the git
pre-push hook and hooks/compact-handoff.py load it. Readers only: callers decide. Tests inject the walk and the console."""
from __future__ import annotations

import calendar
import decimal
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import git_start  # stdlib only
import pid_namespace  # the Bash sandbox rule, stdlib only
# j676 T1 M5: the console lives in role_console (stdlib leaf); its names stay importable from here
from role_console import (  # noqa: F401 -- re-exported for callers and tests
    CODE_LETTERS, code_typed_back, Console, open_console, OWNER_PROMPT, ROLE_CONFIRM_SECONDS, _TtyConsole,
    _WindowsConsole)

CHAIN_HOPS_MAX = 64  # walk length cap: a loop or a deep tree is never the caller's own chain
FILETIME_PER_SECOND = 10_000_000
LSTART_FORMAT = '%a %b %d %H:%M:%S %Y'  # macOS `ps -o lstart` in UTC: Claude Code's procStart there
PS = '/bin/ps'  # full path, fixed env: a PATH `ps` could forge the chain
PS_ENV = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'TZ': 'UTC'}
PS_SECONDS = 0.8  # inside the 1 s identity budget
PROC_ROOT = Path('/proc')  # Linux process files (tests point it at a temp folder)
PROJECT_DB = Path('.claude', 'session-roles', 'sessions.db')  # the role db under a main tree: sessions_base.DATABASE
HARNESSES = ('claude', 'pi', 'antigravity', 'codex')
# Pi's entry script as node's script argument (as sessions_strays.PI_CLI); Codex CLI's npm package in node's command
PI_CLI = re.compile(r'pi-coding-agent[\\/]dist[\\/](?:[^\\/]+[\\/])*cli\.js\Z', re.IGNORECASE)
CODEX_PACKAGE = '@openai/codex'
# Claude Code's npm install: node runs the package's cli.js (its `bin`); the script argument only (j568, j508 F-M8)
CLAUDE_CLI = re.compile(r'(?:\A|[\\/])@anthropic-ai[\\/]claude-code[\\/]cli\.js\Z', re.IGNORECASE)
# node's script argument, read fail closed (j665, j568 review M5, j670 Part A): an option before it must be known
# neither to change what node runs nor to load other code first; any other option -> no script, marker UNPROVEN.
# Checked against node 26 (`node --help`).
# Options that make node run something other than the next argument as main (eval, check, a package script, a
# snapshot, a config file that may take the script's place, a virtual file system), or load code before it or change
# which files load (j670: preloads, env files that may set NODE_OPTIONS, an OpenSSL config that may load providers,
# the debugger, resolution conditions and symlink modes), `=` form or bare: no script.
NODE_MODE_OPTIONS = frozenset({
    '-e', '--eval', '-p', '--print', '-c', '--check', '-i', '--interactive', '-v', '--version', '-h', '--help',
    '--v8-options', '--completion-bash', '--run', '--test', '--prof-process', '--snapshot-blob', '--build-snapshot',
    '--build-snapshot-config', '--build-sea', '--experimental-sea-config', '--config-file',
    '--experimental-config-file', '--experimental-default-config-file', '--vfs-load', '--test-global-setup',
    '--entry-url', '--experimental-package-map',
    '-r', '--require', '--import', '--loader', '--experimental-loader', '--env-file', '--env-file-if-exists',
    '--openssl-config', '--inspect', '--inspect-brk', '--inspect-wait', '--inspect-port', '--debug-port',
    '--inspect-publish-uid', '-C', '--conditions', '--preserve-symlinks', '--preserve-symlinks-main'})
# Options whose value may come as the next argument and that leave the script as main: the value is skipped.
NODE_VALUE_OPTIONS = frozenset({
    '--title', '--input-type',
    '--redirect-warnings', '--report-dir', '--report-directory', '--report-filename', '--report-signal',
    '--allow-fs-read', '--allow-fs-write', '--cpu-prof-dir', '--cpu-prof-interval', '--cpu-prof-name',
    '--diagnostic-dir', '--disable-proto', '--disable-warning', '--dns-result-order', '--heap-prof-dir',
    '--heap-prof-interval', '--heap-prof-name', '--heapsnapshot-near-heap-limit', '--heapsnapshot-signal',
    '--icu-data-dir', '--localstorage-file', '--max-http-header-size', '--max-old-space-size-percentage',
    '--network-family-autoselection-attempt-timeout', '--secure-heap', '--secure-heap-min',
    '--tls-cipher-list', '--tls-keylog', '--trace-event-categories', '--trace-event-file-pattern',
    '--unhandled-rejections', '--use-largepages', '--v8-pool-size'})
# Bare switches known to leave the script as main. An unknown bare option may take a value: no script.
NODE_SWITCHES = frozenset({
    '--no-warnings', '--no-deprecation', '--enable-source-maps', '--expose-gc', '--trace-warnings',
    '--trace-deprecation', '--trace-uncaught', '--experimental-strip-types', '--no-experimental-strip-types',
    '--experimental-vm-modules', '--experimental-require-module', '--abort-on-uncaught-exception', '--watch'})
# value only inline (V8 `--max-old-space-size=N`); bare form: unknown
NODE_INLINE_VALUE_OPTIONS = frozenset({'--max-old-space-size', '--max-semi-space-size', '--stack-size'})
UNPROVEN = 'unknown'  # marker of a node row whose script is unproven: the walk proves no harness (j670 Part 0)
CLAUDE_ENV_ROWS = ('claude', UNPROVEN)  # nearest markers a Claude env id may bind to (j676 D1 C2 a: macOS npm node)
NO_OTHER_HARNESS = (None, 'claude')  # markers of a walk with no harness but Claude Code (j682)
CODEX_THREAD_ENV = 'CODEX_THREAD_ID'  # Codex puts its thread id in its shell commands' env (S2 T0)
CODEX_SESSION_ENV = 'CODEX_SESSION_ID'  # T0: the thread id in a chat, another id in its sub-agents (ruling d411)
WORKER_ENV = ('CLAUDE_CODE_SESSION_ID', 'CLAUDE_PID', 'PI_SESSION_ID')  # a dispatcher's env inherited: a worker
WALK, ENV_ONLY, SUBAGENT = 'walk', 'env', 'subagent'  # codex_how: a Codex chat's proof; a sub-agent's refusal
# The kernel's exe path of a native Claude Code (j670 Part C): `claude`, or the version file the native installer's
# `~/.local/bin/claude` symlink points at (`~/.local/share/claude/versions/2.1.348`); ' (deleted)' once updated past.
CLAUDE_EXE = re.compile(r'(?:\A|/)(?:claude|claude/versions/\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?)(?: \(deleted\))?\Z')
PROC_PIDPATH_SIZE = 4096  # PROC_PIDPATHINFO_MAXSIZE (macOS libproc)
PI_ENV_KEYS = ('PI_CODING_AGENT', 'PI_SESSION_ID', 'SINTER_PI_MARK')  # present, empty too = Pi's shell
SESSION_ENV = 'CLAUDE_CODE_SESSION_ID'
HERDR_ENV = 'HERDR_ENV'  # set in every pane of Herdr
WALKS: dict[int, 'list[Proc] | None'] = {}  # read_walk's own-process walk by pid (tests reset it)


@dataclass(frozen=True)
class Proc:
    pid: int
    parent: int
    name: str  # exe name (Windows), comm (Linux), ps comm (macOS)
    created: int  # FILETIME (Windows), clock ticks since boot (Linux), epoch seconds (macOS): procStart's units
    command: str  # read for `node` only, else ''
    # node's exact argv when the reader has it (Linux NUL split, Windows CommandLineToArgvW); None = no exact argv:
    # the node row's script is unproven (j670 Part B)
    arguments: tuple[str, ...] | None = None
    # comm (Linux) or argv0 (macOS) says claude, the kernel's exe path does not: marker UNPROVEN (j670 Part C)
    claude_unproven: bool = False


@dataclass(frozen=True)
class Caller:
    harness: str | None  # one of HARNESSES, None = no harness seen or none proven
    how: str  # 'env' | 'bridge' | 'anonymous' | 'worker'
    session_rows: tuple[int, ...]  # sessions.id rows proven; () for every non-Claude caller
    walk_readable: bool


class WalkUnreadable(Exception):
    """A row of the chain cannot be read here (denied, a listed parent unopenable, past the deadline): read_walk ->
    None, never a shorter walk that drops a harness (Windows: a denied row named no harness ends the walk, j718)."""


class ProjectUnknown(Exception):
    """git cannot say which project `cwd` is in (failed, timed out, missing): a fence refuses, never reads 'no db'."""


# -- the walk ----------------------------------------------------------------------------------------------------------

def walk_from(start: int, hop: Callable[[int], Proc | None]) -> list[Proc]:
    """`start` and its ancestors, nearest first. `hop` -> None = that pid is gone; raises (WalkUnreadable) = it cannot
    be read here, and so does the walk (T2-I1; j718: a hop may end it at a denied row named no harness). Ends at a
    gone parent, a parent created after its child (a reused pid), a loop, pid <= 0, or CHAIN_HOPS_MAX rows. `start`
    gone -> []."""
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


def _plain_argv0(command: str) -> bool:
    """argv[0] both splitters read alike: shell32 ends an unquoted argv[0] at any char <= 0x20 with quotes literal,
    UCRT (node's wmain) only at space or tab with quotes toggling (j670 T1 C1). Plain = no NUL, and argv[0] either
    quote-free or exactly `"<no quote>"` then space, tab or the end. Control chars: `_windows_arguments`, up to the
    script only (j670 R1 I1: after it both splitters agree, a multi-line prompt keeps its role)."""
    if '\0' in command:
        return False
    if not command.startswith('"'):
        return '"' not in re.split(r'[ \t]', command, maxsplit=1)[0]
    closing = command.find('"', 1)
    return closing > 0 and (closing + 1 == len(command) or command[closing + 1] in ' \t')


def _raw_tokens(command: str, count: int) -> tuple[list[str], int] | None:
    """The first `count` arguments of `command` by the rules shell32 and UCRT share (space or tab ends one outside
    quotes, a quote toggles, other characters literal) and the offset where the last ends; None: fewer, or one ends
    inside a quote."""
    tokens: list[str] = []
    index, size = 0, len(command)
    while len(tokens) < count:
        while index < size and command[index] in ' \t':
            index += 1
        if index == size:
            return None
        token: list[str] = []
        quoted = False
        while index < size and (quoted or command[index] not in ' \t'):
            if command[index] == '"':
                quoted = not quoted
            else:
                token.append(command[index])
            index += 1
        if quoted:
            return None
        tokens.append(''.join(token))
    return tokens, index


def _command_line_to_argv(command: str) -> tuple[str, ...] | None:
    """shell32 CommandLineToArgvW; None when the call fails. Never called with empty text (it would return this
    process's own path)."""
    import ctypes
    from ctypes import wintypes
    shell32 = ctypes.WinDLL('shell32', use_last_error=True)  # type: ignore[attr-defined,unused-ignore]
    shell32.CommandLineToArgvW.restype = ctypes.POINTER(wintypes.LPWSTR)
    shell32.CommandLineToArgvW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    kernel32 = _kernel32()
    kernel32.LocalFree.restype = ctypes.c_void_p
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    count = ctypes.c_int()
    block = shell32.CommandLineToArgvW(command, ctypes.byref(count))
    if not block:
        return None
    try:
        return tuple(str(block[index]) for index in range(count.value))
    finally:
        kernel32.LocalFree(ctypes.cast(block, ctypes.c_void_p))


def _windows_arguments(command: str) -> tuple[str, ...] | None:
    r"""A node row's argv: shell32's parse of its command line (j670 Part B). None (unproven): empty text, an argv[0]
    the splitters read differently (`_plain_argv0`), the call failing, or up to the end of node's script token a `\"`,
    a `""`, a control char but tab, a quote left open, or a split that differs from the shared rules (UCRT and shell32 differ there). Text
    after the script is the script's own arguments: not checked (`claude -p "say \"hi\""` keeps its role)."""
    if not command.strip() or not _plain_argv0(command):
        return None
    arguments = _command_line_to_argv(command)
    if arguments is None:
        return None
    script = _node_script_index(arguments)
    if script is None:
        return arguments  # no script proven: the marker reads UNPROVEN
    raw = _raw_tokens(command, script + 1)
    if raw is None or raw[0] != list(arguments[:script + 1]):
        return None
    head = command[:raw[1]]
    if any(ord(character) < 0x20 and character != '\t' for character in head):
        return None
    return None if '\\"' in head or '""' in head else arguments


def _named_no_harness(name: str) -> bool:
    """A denied Windows row whose exe name can be no harness's: marker() by name alone is None (node: UNPROVEN).
    j718: the Codex desktop app is started by sihost.exe under a SYSTEM svchost.exe; a denied row is another account's,
    so a harness of ours above it is out of reach; residual as a gone parent's (ENV_ONLY, ruling d410)."""
    return marker(Proc(0, 0, name, 0, '')) is None  # node without argv -> UNPROVEN: stays unreadable


def _harness_named_above(table: Mapping[int, tuple[int, str]], pid: int, younger_than: int) -> bool:
    """j720 (review j718-M3): a harness name (or node) on the snapshot's parent links from `pid` up. `younger_than`: the
    creation time of the denied row's readable child. A readable row created after it is a reused pid (wininit.exe's
    parent smss.exe exits at boot: its pid is free for reuse), not an ancestor: the look ends there (review j720-I1).
    A harness-named row not readable: True, the walk stays unreadable (fail closed)."""
    seen: set[int] = set()
    bound = younger_than
    while pid > 0 and pid in table and pid not in seen and len(seen) < CHAIN_HOPS_MAX:
        seen.add(pid)
        parent, name = table[pid]
        read = _windows_process(pid, False)
        if read is not None:
            if read[0] > bound:
                return False  # newer than its child: a reused pid, the true chain ended before it
            bound = read[0]
        if not _named_no_harness(name):
            return True
        pid = parent
    return False


def _windows_hop() -> Callable[[int], Proc | None]:
    table = _windows_table()
    last_created = [0]  # the creation time of the row the hop returned last: the next row's child

    def hop(pid: int) -> Proc | None:
        if pid not in table:
            return None  # exited: the chain ends (a detached start)
        parent, name = table[pid]
        node = _short_name(name) == 'node'
        read = _windows_process(pid, node)
        if read is None:  # listed but denied (another account, a service)
            if _named_no_harness(name) and not _harness_named_above(table, parent, last_created[0]):
                return None  # j718: its name marks no harness (svchost.exe): the walk ends here, as at a gone parent
            raise WalkUnreadable(f'{name} ({pid}) listed, not readable')  # T2-I1: could be a harness, never dropped
        last_created[0] = read[0]
        return Proc(pid, parent, name, read[0], read[1], _windows_arguments(read[1]) if node else None)
    return hop


def _linux_stat(folder: Path) -> tuple[str, int, int]:
    """/proc/<pid>/stat: (comm (field 2, may hold spaces or ')'), ppid (4), starttime (22))."""
    text = (folder / 'stat').read_text(encoding='utf-8', errors='replace')
    head, tail = text.rsplit(')', 1)
    fields = tail.split()
    return head.split('(', 1)[1], int(fields[1]), int(fields[19])


def _linux_arguments(folder: Path) -> tuple[str, ...]:
    """/proc/<pid>/cmdline split exactly at NUL, one trailing '' dropped (more stay: a title's zero fill)."""
    parts = (folder / 'cmdline').read_bytes().decode(errors='replace').split('\0')
    return tuple(parts[:-1] if parts[-1] == '' else parts)


def _linux_exe(folder: Path) -> str:
    return os.readlink(folder / 'exe')  # the kernel's exe path: comm is process-set (prctl, `--title`)


def _linux_hop(pid: int) -> Proc | None:
    """stat; node -> its exact argv; comm claude -> the kernel's exe must be Claude's (j670 Part C). An extra read
    re-reads stat's start: a pid reused meanwhile -> WalkUnreadable."""
    folder = PROC_ROOT / str(pid)
    try:
        name, parent, start = _linux_stat(folder)
        short = _short_name(name)
        claude = short == 'claude'
        arguments = _linux_arguments(folder) if short == 'node' else None
        unproven = claude and CLAUDE_EXE.search(_linux_exe(folder)) is None
        if (claude or arguments is not None) and _linux_stat(folder)[2] != start:
            raise WalkUnreadable(f'/proc/{pid} reused while read')
        command = ' '.join(arguments).strip() if arguments is not None else ''
        return Proc(pid, parent, name, start, command, arguments, unproven)
    except (OSError, ValueError, IndexError) as error:  # an orphan is re-parented: a failed read is never "gone"
        raise WalkUnreadable(f'/proc/{pid} unreadable') from error


def _macos_exe_path(pid: int) -> str:
    """libproc proc_pidpath: the kernel's exe path of `pid` (j670 Part C; unverified until a Mac run). OSError on a
    failed call."""
    import ctypes
    libsystem = ctypes.CDLL('/usr/lib/libSystem.B.dylib', use_errno=True)
    libsystem.proc_pidpath.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    libsystem.proc_pidpath.restype = ctypes.c_int
    buffer = ctypes.create_string_buffer(PROC_PIDPATH_SIZE)
    size = libsystem.proc_pidpath(pid, buffer, PROC_PIDPATH_SIZE)
    if size <= 0:
        raise OSError(ctypes.get_errno(), f'proc_pidpath {pid} failed')
    return buffer.raw[:size].decode(errors='replace')


def _ps_claude_unproven(pid: int, exe_path: Callable[[int], str]) -> bool:
    """ps comm is argv0 (`exec -a claude`): a claude row needs the kernel's exe path to be Claude's."""
    try:
        return CLAUDE_EXE.search(exe_path(pid)) is None
    except (OSError, AttributeError) as error:  # no libproc (other POSIX), a denied or gone pid
        raise WalkUnreadable(f'claude {pid} exe path unread') from error


def _ps_walk(start: int, clock: Callable[[], float] = time.monotonic,
             exe_path: Callable[[int], str] = _macos_exe_path) -> list[Proc]:
    """One `ps -A` table (macOS, other POSIX): pid, ppid, lstart (5 words, UTC), comm; args for node only. Every ps
    call shares one PS_SECONDS deadline (T2-M2); past it, a pid missing from the table or an args read failing ->
    WalkUnreadable (T2-I1). No exact argv reader here: a node row's script is unproven (j670 Part B, D1 I2); a
    claude row by its exe path (`exe_path`)."""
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
        unproven = _short_name(name) == 'claude' and _ps_claude_unproven(pid, exe_path)
        return Proc(pid, parent, name, started, command, None, unproven)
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
    """This process's chain upward (`pid` None = this process, read once per process: WALKS), nearest first; None =
    unreadable here (any read error, unknown start). Never raises: a gate never crashes."""
    if pid is None:  # j676 D1 M1: one walk per process for find_caller and the role verbs
        return WALKS[os.getpid()] if os.getpid() in WALKS else WALKS.setdefault(os.getpid(), read_walk(os.getpid()))
    try:
        return _walk_here(pid) or None
    except Exception:  # ruling: any read error = unreadable, never a crash
        return None


# -- markers -----------------------------------------------------------------------------------------------------------

def _node_script_index(arguments: Sequence[str]) -> int | None:
    """Index of node's script: first argument after argv[0] that is no node option nor its value, or the one after
    `--`. None (no script proven: fail closed) for a mode option, a short-option cluster or single-dash V8 flag (`-pe`
    evals), any option not known to leave the script as main, stdin (`-` or `''`: node reads stdin for both), or no
    script at all (the REPL)."""
    index = 1
    while index < len(arguments):
        argument = arguments[index]
        if argument == '--':
            index += 1
            return index if index < len(arguments) and arguments[index] not in ('', '-') else None
        if argument in ('', '-'):
            return None  # code from stdin: unproven
        if not argument.startswith('-'):
            return index
        name = argument.split('=', 1)[0]
        if name in NODE_MODE_OPTIONS or (len(argument) > 2 and argument[1] != '-'):
            return None
        if '=' in argument:  # `--name=value`: inline value, only for a known value option or inline-only one
            if name not in NODE_VALUE_OPTIONS and name not in NODE_INLINE_VALUE_OPTIONS:
                return None  # unknown name, `_` spelling (`--snapshot_blob=`), a switch given a value: fail closed
        elif argument in NODE_VALUE_OPTIONS:
            index += 1  # its value
        elif argument not in NODE_SWITCHES:
            return None
        index += 1
    return None


def _node_script(arguments: Sequence[str]) -> str | None:
    index = _node_script_index(arguments)
    return None if index is None else arguments[index]


def marker(proc: Proc) -> str | None:
    """'claude' | 'pi' | 'antigravity' (agy) | 'codex' by exe name (`codex*`: the Codex app's helper exes too); a
    `node` row by its exact argv: Pi's cli.js as script -> 'pi', the Codex npm package -> 'codex', Claude Code's cli.js
    -> 'claude', no exact argv or no script proven -> UNPROVEN (never in HARNESSES), a proven script of none -> None. A
    claude name the kernel's exe path does not back -> UNPROVEN. Else None."""
    short = _short_name(proc.name)
    if short in ('claude', 'pi'):
        return UNPROVEN if proc.claude_unproven else short  # readers set claude_unproven on claude rows only
    if short == 'agy':
        return 'antigravity'
    if short.startswith('codex'):
        return 'codex'
    if short == 'node':
        script = _node_script(proc.arguments) if proc.arguments is not None else None
        if script is None:
            return UNPROVEN
        if PI_CLI.search(script) is not None:
            return 'pi'
        if CODEX_PACKAGE + '/' in script.replace('\\', '/').lower():
            return 'codex'
        if CLAUDE_CLI.search(script) is not None:
            return 'claude'
    return None


def nearest_harness(walk: list[Proc]) -> str | None:
    """agy anywhere in the walk -> 'antigravity' (j215 ruling); else the nearest marker; None = none, or the nearest is
    UNPROVEN (j670 D1 C1: an unproven node row never hands the caller to a harness above it)."""
    found = [marker(proc) for proc in walk]
    if 'antigravity' in found:
        return 'antigravity'
    nearest = next((name for name in found if name is not None), None)
    return None if nearest == UNPROVEN else nearest


# -- Claude identity ---------------------------------------------------------------------------------------------------

def has_record(folder: Path) -> bool:
    """Whether config folder `folder` holds an install record: `sinter`'s, or an old install's in `cide` until the state
    move marked it left. Unreadable, or a link whose target is away -> OSError: never read as "no record", which would
    move the root."""
    def there(*parts: str) -> bool:
        try:
            os.stat(folder.joinpath(*parts))
        except (FileNotFoundError, NotADirectoryError):
            return False
        return True

    if there('sinter', 'installed.json') or (there('cide', 'installed.json') and not there('sinter', '.migrated')):
        return True
    if os.path.lexists(folder) and not os.path.exists(folder):
        raise OSError(f'{folder} is a link whose target cannot be reached')
    return False


def account_folders(home: Path) -> list[Path]:
    """Each account's `.claude-<name>` in the home folder with a record, by name. Lists it; unreadable -> OSError."""
    names = sorted(name for name in os.listdir(home) if os.path.normcase(name).startswith('.claude-'))
    return [home / name for name in names if has_record(home / name)]


def own_root(home: Path) -> Path | None:
    """Home's `.sinter` when Sinter is recorded there and in no Claude folder, else None."""
    own = home / '.sinter'
    return own if config_root({}, home) == own else None


def config_root(env: Mapping[str, str], home: Path | None = None) -> Path:
    """The folder Sinter works from: CLAUDE_CONFIG_DIR; home's `.sinter` when only it has a record; else home's
    `.claude`, also when an account's `.claude-<name>` has a record (it may be a hand copy: never picked here) or a
    folder is unreadable. Copied into every script that runs alone (source: sinterlib/roots.py);
    tests/test_sinter_data_dir.py keeps the copies equal."""
    value = env.get('CLAUDE_CONFIG_DIR')
    if value is None and os.name == 'nt' and env is not os.environ:  # a plain dict may hold the name in another case
        value = next((found for name, found in env.items() if name.upper() == 'CLAUDE_CONFIG_DIR'), None)
    if value:
        return Path(value)
    home = Path.home() if home is None else home
    claude, own = home / '.claude', home / '.sinter'
    try:  # the home folder is listed last: only a machine with an own record pays for it
        alone = not has_record(claude) and has_record(own) and not account_folders(home)
    except OSError:
        return claude
    return own if alone else claude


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
    """(pid, start) of this session's CLAUDE_PID record; unreadable -> None."""
    found = _pid_record(env, env.get('CLAUDE_PID', ''))
    return None if found is None else (found[0], found[1])


def _pid_record(env: Mapping[str, str], pid_text: str | int) -> tuple[int, int, str] | None:
    """(pid, start, sessionId) of a process's Claude Code record (<config root>/sessions/<pid>.json); unreadable ->
    None."""
    try:
        pid = int(pid_text)
        data = json.loads((config_root(env) / 'sessions' / f'{pid}.json').read_text(encoding='utf-8'))
        start = start_value(data.get('procStart'))
        if pid <= 0 or int(data['pid']) != pid or start is None:
            return None
        return pid, start, str(data.get('sessionId') or '')
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def harness_row(walk: list[Proc]) -> Proc | None:
    """j676: the nearest marked row when claude or unknown (macOS npm node, D1 C2 a); None = agy anywhere (j215),
    another harness nearest, or none. The row a Claude env id must be bound to (sessions_caller_proof too)."""
    if nearest_harness(walk) == 'antigravity':  # agy anywhere: nearest_harness holds the j215 rule
        return None
    nearest = next(((proc, name) for proc in walk if (name := marker(proc)) is not None), None)
    return nearest[0] if nearest is not None and nearest[1] in CLAUDE_ENV_ROWS else None


def bound_session(env: Mapping[str, str], walk: list[Proc]) -> str | None:
    """j676 D1 C1: the conversation id of the Claude Code process the walk proves: harness_row's record, its start
    the row's; None = no such record."""
    row = harness_row(walk)
    record = _pid_record(env, row.pid) if row is not None else None
    if row is None or record is None or not _same_start(record[1], row.created):
        return None
    return record[2] or None


BOUND_SESSION = bound_session  # the test seam: read as role_identity.BOUND_SESSION (conftest: an honest caller)


def under_other_harness(env: Mapping[str, str], walk: list[Proc]) -> bool:
    """j682: another harness's marker (UNPROVEN too: fail closed) anywhere in the walk, or a Codex thread id in the env
    (empty too). A Claude Code process there (a Codex chat's `claude -p`) is that harness's worker, whatever session it
    holds or resumes. Claude under Claude is no other harness."""
    return _has_key(env, CODEX_THREAD_ENV) or any(name not in NO_OTHER_HARNESS for name in map(marker, walk))


def nested_claude(caller: Caller) -> bool:
    """resolve's answer for a Claude under another harness: a worker. A Codex worker is none: a Codex holder under its own
    npm launcher reads as one (codex_how tells them apart)."""
    return caller.how == 'worker' and caller.harness in CLAUDE_ENV_ROWS


def _bound_env_rows(conn: sqlite3.Connection, env: Mapping[str, str], walk: list[Proc]) -> tuple[int, ...]:
    """The env id's rows only when it is the bound process's conversation, or one its session held before (/clear:
    both ids on one sessions row through former_ids) and no Claude Code record holds now (T1 C1 b)."""
    session_id, bound = env.get(SESSION_ENV) or '', BOUND_SESSION(env, walk)
    if not session_id or not bound:
        return ()
    rows = _env_rows(conn, session_id)
    if session_id == bound:
        return rows
    if _held_by_a_record(env, session_id):  # a running session's id is never another process's former id
        return ()
    return tuple(sorted(set(rows) & set(_env_rows(conn, bound))))


def _held_by_a_record(env: Mapping[str, str], session_id: str) -> bool:
    """A Claude Code record (<config root>/sessions/*.json) whose current conversation is `session_id`. A crashed
    process's stale record counts too (fail closed); an unreadable record file proves nothing either way."""
    for path in (config_root(env) / 'sessions').glob('*.json'):
        try:
            if json.loads(path.read_text(encoding='utf-8')).get('sessionId') == session_id:
                return True
        except (OSError, ValueError, AttributeError):
            continue
    return False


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
    if walk is None or under_other_harness(env, walk):  # j682: a worker is no legacy holder
        return False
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
    above it -> 'worker', else 'anonymous'. Claude under another harness (under_other_harness, j682) -> 'worker', no
    rows. Claude: CLAUDE_CODE_SESSION_ID bound to the process (bound_session) -> sessions or former_ids rows ('env');
    else the /clear bridge ('bridge'). Claude env counts only when the readable walk's nearest harness is claude
    (T2-I3): no harness in the walk (a detached retry) or an unreadable walk -> 'anonymous'. `project`: the caller's
    project folder (`conn` is its db)."""
    readable = walk is not None
    nearest = nearest_harness(walk) if walk is not None else None
    if walk is not None and nearest not in (None, 'claude'):
        at = next(index for index, proc in enumerate(walk) if marker(proc) == nearest)
        above = any(marker(proc) is not None for proc in walk[at + 1:])
        return Caller(nearest, 'worker' if above else 'anonymous', (), readable)
    if nearest is not None and _pi_env(env):  # claude nearest; j670 belt: never Claude's proof under Pi's env marks
        nearest = None
    if walk is not None and nearest is not None and under_other_harness(env, walk):
        return Caller(nearest, 'worker', (), readable)
    if conn is not None and walk is not None and nearest is not None:  # claude nearest
        try:
            rows = _bound_env_rows(conn, env, walk)  # j676 D1 C1: the id must be this process's, not any in the db
            if rows:
                return Caller('claude', 'env', rows, readable)
            rows = _bridge_rows(conn, env, walk)
            if rows:
                return Caller('claude', 'bridge', rows, readable)
        except sqlite3.Error:  # no such table (older schema), a locked or damaged file: nothing proven
            pass
    return Caller(nearest, 'anonymous', (), readable)


def _codex_worker(walk: list[Proc]) -> bool:
    """Review F-I1 (lead ruling d409; S1 resolve left as is): codex rows directly above the nearest one are that
    chat's own launcher (command runner -> codex.exe, npm's node codex.js, the desktop app); any marker past them
    (another harness, UNPROVEN, a codex row after a shell) makes the caller a worker."""
    found = [marker(proc) for proc in walk]
    above = found.index('codex') + 1
    while above < len(found) and found[above] == 'codex':
        above += 1
    return any(name is not None for name in found[above:])


def codex_how(env: Mapping[str, str], walk: list[Proc] | None, caller: Caller) -> str:
    """How a caller stands as a Codex chat. WALK: nearest harness Codex, under its own launcher only. ENV_ONLY (ruling
    d410): a cut walk with no marker at all (sandboxed desktop), the thread id set, no Claude, Pi or other harness env
    key; residual: a local process can learn a thread id (rollout file names). 'worker'. SUBAGENT (ruling d411):
    CODEX_SESSION_ENV set and not the thread id (T0: only a sub-agent). 'none': not a Codex chat. Grants nothing by
    itself: the caller asks what the chat may do. Names Codex itself: the hook's path reads no harness table."""
    if walk is None:
        return 'none'
    thread = (env.get(CODEX_THREAD_ENV) or '').strip()
    dispatched = any(_has_key(env, key) for key in WORKER_ENV)
    if caller.harness == 'codex':
        if _codex_worker(walk) or dispatched:
            return 'worker'
        how = WALK
    elif (caller.harness is None and thread and not dispatched and not _harness_env(env)
          and all(marker(proc) is None for proc in walk)):
        how = ENV_ONLY
    else:
        return 'worker' if caller.how == 'worker' else 'none'
    session = (env.get(CODEX_SESSION_ENV) or '').strip()
    return SUBAGENT if session and thread and session != thread else how


# -- the owner at the console ------------------------------------------------------------------------------------------

def _has_key(env: Mapping[str, str], name: str) -> bool:
    return any(key.upper() == name for key in env) if sys.platform == 'win32' else name in env


def _harness_env(env: Mapping[str, str]) -> bool:
    """A harness's env marks (as sessions_directory._terminal_only): CLAUDE_CODE_SESSION_ID present (empty too), Pi's
    keys or AI_AGENT=pi, any ANTIGRAVITY_ key."""
    if _has_key(env, SESSION_ENV) or _pi_env(env):
        return True
    return any(key.upper().startswith('ANTIGRAVITY_') for key in env)


def _pi_env(env: Mapping[str, str]) -> bool:
    """Pi's env marks: its keys (empty too) or AI_AGENT=pi."""
    if any(_has_key(env, name) for name in PI_ENV_KEYS):
        return True
    return any(key.upper() == 'AI_AGENT' and value.strip().lower() == 'pi' for key, value in env.items())


def _proc_text(*parts: str) -> str:
    return PROC_ROOT.joinpath(*parts).read_text(encoding='utf-8', errors='replace')


def _pid_one_comm() -> str | None:
    try:
        return _proc_text('1', 'comm').strip()
    except OSError:
        return None


def _pid_one_argv() -> list[str] | None:
    try:
        return _proc_text('1', 'cmdline').rstrip('\0').split('\0')
    except OSError:
        return None


def _bash_sandbox_once() -> bool:
    if not _sandbox_seen:  # a process keeps its PID namespace
        _sandbox_seen.append(pid_namespace.live_nested(sys.platform, _ns_levels, os.readlink, _pid_one_comm,
                                                       _pid_one_argv, lambda: os.environ.get('SANDBOX_RUNTIME') == '1'))
    return _sandbox_seen[0]


_sandbox_seen: list[bool] = []
BASH_SANDBOX: Callable[[], bool] = _bash_sandbox_once  # test seam (conftest: False), as sessions_base's NESTED


def in_bash_sandbox() -> bool:
    """j729: this process runs in a Linux Bash sandbox (pid_namespace.live_nested, the rule sessions_base's
    PID_NAMESPACE_NESTED reads). Its walk is readable but cut at that pid 1 (bubblewrap's own /proc: NSpid one level,
    so _linux_walk's T2-M1 test misses it): no marker in it proves no harness above. The walk stays readable for
    codex_how's ENV_ONLY (ruling d410: a cut-walk Codex chat) and caller_proof's sandbox rule. Limit (review M2):
    the owner in a terminal that is itself a bwrap PID namespace (Flatpak) reads as sandboxed: refused, fail closed."""
    return BASH_SANDBOX()


def in_herdr(env: Mapping[str, str], walk: list[Proc] | None) -> bool:
    """This process runs in a pane of Herdr (`herdr*`: its Linux download's name too), whose server lets any program of
    the account read the screen and type there: a code typed back proves nobody. Both signs, as a shell can drop the
    variable. Its own question, never a marker(): a chat in a pane is no other harness's worker. Not seen: a WSL shell or an
    ssh session opened in a pane, a tmux server started elsewhere and attached in one. Other programs that share a
    terminal (tmux, screen) are not asked about."""
    return _has_key(env, HERDR_ENV) or any(_short_name(proc.name).startswith('herdr') for proc in walk or ())


def owner_at_console(env: Mapping[str, str], walk: list[Proc] | None, console: Console | None, action: str) -> bool:
    """The owner's proof (spec D2): walk readable with no harness marker, no harness env marks, AND 4 random letters
    typed back at this process's console within ROLE_CONFIRM_SECONDS. A detached or new-window start passes the walk
    but cannot type the code. Never in a Bash sandbox (its walk is cut, a harness above unseen), nor in Herdr."""
    if (walk is None or any(marker(proc) is not None for proc in walk) or _harness_env(env) or console is None
            or in_herdr(env, walk) or in_bash_sandbox()):
        return False
    return code_typed_back(console, action)


# -- the project's db --------------------------------------------------------------------------------------------------

def project_db(cwd: Path, timeout_s: float = 5.0) -> Path | None:
    """The main tree's sessions.db for `cwd` (a worktree too): `git rev-parse --git-common-dir` -> its parent ->
    .claude/session-roles/sessions.db. Not checked to exist. None = git says cwd is in no repo (no db: a fence
    allows). Raises ProjectUnknown when git fails, times out, is missing, refuses the repo, prints nothing or prints
    what is not UTF-8 (T2-M4, F-I1): a fence refuses on it, never reads it as None. git prints paths in UTF-8 (Git
    for Windows too): the locale's code page garbled a non-ASCII main tree's path into a folder that does not exist."""
    try:
        ran = git_start.git(cwd, 'rev-parse', '--git-common-dir', seconds=timeout_s,
                            env={**os.environ, 'LC_ALL': 'C'})
        found = ran.stdout.decode('utf-8').strip()
    except UnicodeDecodeError as error:  # the bytes only: never echoed (a path)
        raise ProjectUnknown('git: output is not UTF-8') from error
    except (OSError, subprocess.SubprocessError) as error:
        raise ProjectUnknown(f'git: {error}') from error
    if ran.returncode != 0 and b'not a git repository' in ran.stderr:  # LC_ALL=C: git's own words
        return None
    if ran.returncode != 0 or not found:
        raise ProjectUnknown(f'git rev-parse exit {ran.returncode}')
    common = Path(found) if Path(found).is_absolute() else Path(cwd) / found
    return common.resolve().parent / PROJECT_DB


def project_main(db: Path) -> Path:
    """The main tree holding `db`, a project_db answer."""
    return db.parents[len(PROJECT_DB.parts) - 1]


def open_read_only(db: Path, seconds: float) -> sqlite3.Connection:
    """`db` on db_uri's URI. Refused where a WAL side name is a link: a read-only open writes through it once the header
    says WAL (sqlite_journal.linked_beside's rule, here because the role files load no other module)."""
    for place in {os.path.abspath(db), os.path.realpath(db)}:
        for name in (place + '-wal', place + '-shm'):
            try:
                found = os.lstat(name)
            except FileNotFoundError:
                continue
            except OSError as error:
                raise sqlite3.OperationalError(f'{name} could not be looked at: {error}') from error
            if not stat.S_ISREG(found.st_mode) or found.st_nlink > 1:
                raise sqlite3.OperationalError(f'{name} is a link or has a second name')
    return sqlite3.connect(db_uri(db), uri=True, timeout=seconds, isolation_level=None)


def db_uri(db: Path) -> str:
    """`db`'s read-only SQLite URI (absolute; a space or '#' escaped). A UNC path (a share, or a mapped drive
    resolve() names by its share) gets an empty authority: SQLite refuses `file://server/...` (F-M1)."""
    uri = Path(os.path.abspath(db)).as_uri()
    if not uri.startswith('file:///'):
        uri = 'file:////' + uri[len('file://'):]
    return uri + '?mode=ro'
