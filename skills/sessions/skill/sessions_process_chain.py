"""The process tree above this process (j260 D1a, j215 D3): the caller's chain as a tri-state (`chain_state`), the
walk the Pi worker mark reuses (`walk_chain`), and the cheap walk for agy, Claude Code, Pi or Codex above (`markers_here`).
Readers only: no gate decides here. Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from typing import Any

from sessions_base import PS, PS_ENV
from sessions_process_arguments import process_arguments
from sessions_strays import runs_codex_cli, runs_pi_cli, _short_name

CHAIN_HOPS_MAX = 64  # parent walk stops here: a loop or a deep tree is never the caller's own chain


def _kernel32() -> Any:
    import ctypes
    return ctypes.WinDLL('kernel32', use_last_error=True)  # type: ignore[attr-defined,unused-ignore]


def _windows_created(pid: int) -> int | None:
    """Creation time of `pid` (FILETIME, 100 ns ticks); unreadable (gone, denied) -> None."""
    import ctypes
    from ctypes import wintypes

    query_limited_information = 0x1000
    kernel32 = _kernel32()
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel32.OpenProcess(query_limited_information, False, pid)
    if not handle:
        return None
    try:
        created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
        if not kernel32.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel),
                                        ctypes.byref(user)):
            return None
        return (int(created.dwHighDateTime) << 32) | int(created.dwLowDateTime)
    finally:
        kernel32.CloseHandle(handle)


def _windows_parents() -> dict[int, int]:
    """pid -> parent pid for every process, from one Toolhelp32 snapshot."""
    return {pid: parent for pid, (parent, _) in _windows_snapshot().items()}


def _windows_snapshot() -> dict[int, tuple[int, str]]:
    """pid -> (parent pid, exe file name) for every process, from one Toolhelp32 snapshot (~10 ms)."""
    import ctypes
    from ctypes import wintypes

    class ProcessEntry(ctypes.Structure):
        _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD), ('th32ProcessID', wintypes.DWORD),
                    ('th32DefaultHeapID', ctypes.c_size_t), ('th32ModuleID', wintypes.DWORD),
                    ('cntThreads', wintypes.DWORD), ('th32ParentProcessID', wintypes.DWORD),
                    ('pcPriClassBase', ctypes.c_long), ('dwFlags', wintypes.DWORD),
                    ('szExeFile', ctypes.c_wchar * 260)]

    snapshot_processes = 0x00000002
    kernel32 = _kernel32()
    kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ProcessEntry)]
    kernel32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ProcessEntry)]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    snapshot = kernel32.CreateToolhelp32Snapshot(snapshot_processes, 0)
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


def _posix_parent(pid: int) -> int | None:
    if sys.platform.startswith('linux'):
        with open(f'/proc/{pid}/stat', encoding='utf-8', errors='replace') as stat:
            # comm (field 2) may hold spaces or ')': fields after the last ')' are state, ppid (field 4), ...
            return int(stat.read().rsplit(')', 1)[1].split()[1])
    ran = subprocess.run([PS, '-o', 'ppid=', '-p', str(pid)], capture_output=True, text=True, timeout=10,
                         env=PS_ENV)
    found = ran.stdout.strip()
    if ran.returncode != 0 or not found.isdigit():  # D1a: a ps that ran and failed is a read error (None)
        raise OSError(f'ps -p {pid} failed')
    return int(found)


def walk_chain(pid: int, start: int, parent_of: Callable[[int], int | None],
               created_of: Callable[[int], int | None] | None) -> bool:
    """True when `pid` is `start` or an ancestor reached by `parent_of`. `created_of` given (Windows: a parent pid
    outlives its process and may be reused): each hop's parent must be readable and created no later than its child,
    else the chain breaks (False). None (Linux, macOS: an orphan is re-parented, its parent pid is always live): no
    check. Stops on a loop, a pid <= 0 or CHAIN_HOPS_MAX hops."""
    current: int | None = start
    seen: set[int] = set()
    for _ in range(CHAIN_HOPS_MAX):
        if current is None or current <= 0 or current in seen:
            return False
        if current == pid:
            return True
        seen.add(current)
        parent = parent_of(current)
        if parent is not None and created_of is not None:
            child_created, parent_created = created_of(current), created_of(parent)
            if child_created is None or parent_created is None or parent_created > child_created:
                return False  # a reused pid: that process is no ancestor
        current = parent
    return False


def _ns_levels() -> int:
    """NSpid values in /proc/self/status: over 1 = a nested pid namespace (a sandbox), its root's parent unseen."""
    if not sys.platform.startswith('linux'):
        return 1
    with open('/proc/self/status', encoding='utf-8', errors='replace') as status:
        return next((len(line.split()) - 1 for line in status if line.startswith('NSpid:')), 1)


def chain_state(pid: int, start: int | None = None, parent_of: Callable[[int], int | None] | None = None,
                created_of: Callable[[int], int | None] | None = None,
                ns_levels: Callable[[], int] | None = None) -> bool | None:
    """Whether `pid` is `start` (None: this process) or an ancestor (spec D1a). None = ancestry unreadable here: a
    table or hop read error (OSError, a `ps` timeout), unknown platform, or the walk ended at a nested pid namespace's
    root. False = readable and absent, a hop broke, or an odd read (ValueError and the like). `parent_of` None = the
    platform's readers; a given `created_of` is kept (win32 default: _windows_created); never _linux_hop: it
    swallows OSError, locking an honest caller out."""
    try:
        if pid <= 0:
            return False
        if parent_of is None:
            if sys.platform == 'win32':
                parent_of = _windows_parents().get
                created_of = created_of or _windows_created
            elif sys.platform.startswith('linux') or sys.platform == 'darwin':
                parent_of = _posix_parent
            else:
                return None
        read_parent = parent_of
        parents: list[int | None] = []

        def recorded(current: int) -> int | None:  # chain_pids' recorder: the last hop read says where the walk ended
            parents.append(read_parent(current))
            return parents[-1]
        if walk_chain(pid, os.getpid() if start is None else start, recorded, created_of):
            return True
        at_root = bool(parents) and (parents[-1] is None or parents[-1] <= 0)
        return None if at_root and (ns_levels or _ns_levels)() > 1 else False
    except (OSError, subprocess.SubprocessError):
        return None
    except Exception:  # an odd /proc or ps text: readable, so no chain
        return False


def in_process_chain(pid: int) -> bool:
    """`chain_state(pid) is True`: this process or an ancestor. Never raises: a gate never crashes."""
    try:
        return chain_state(pid) is True
    except Exception:
        return False


# -- the nearest harness above this process: one cheap walk, never the full lister ---------
Hop = Callable[[int], 'tuple[int, str, int | None] | None']  # pid -> (parent pid, exe name, creation time | None)
MAC_PS_SECONDS = 2


def _stat_hop(text: str) -> tuple[int, str]:
    """(ppid, comm) from /proc/<pid>/stat text; comm may hold spaces or ')': it ends at the last ')'."""
    head, tail = text.rsplit(')', 1)
    return int(tail.split()[1]), head.split('(', 1)[1]


def _linux_hop(pid: int) -> tuple[int, str, int | None] | None:
    try:
        with open(f'/proc/{pid}/stat', encoding='utf-8', errors='replace') as stat:
            parent, name = _stat_hop(stat.read())
    except OSError:
        return None
    return parent, name, None


def _ps_table(text: str) -> dict[int, tuple[int, str, int | None]]:
    """`ps -A -o pid=,ppid=,comm=` output -> pid -> (parent, program, None); a line that does not parse is skipped."""
    table: dict[int, tuple[int, str, int | None]] = {}
    for line in text.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            table[int(parts[0])] = (int(parts[1]), parts[2], None)
    return table


def _ancestry() -> tuple[Hop, bool]:
    """This platform's hop and whether each hop checks creation times (Windows: a parent pid outlives its process
    and may be reused). The seam tests replace. Raises on an unknown platform or an unreadable table."""
    if sys.platform == 'win32':
        rows = _windows_snapshot()

        def windows_hop(pid: int) -> tuple[int, str, int | None] | None:
            return (rows[pid][0], rows[pid][1], _windows_created(pid)) if pid in rows else None
        return windows_hop, True
    if sys.platform.startswith('linux'):
        return _linux_hop, False
    if sys.platform == 'darwin':
        ran = subprocess.run([PS, '-A', '-o', 'pid=,ppid=,comm='], capture_output=True, text=True,
                             timeout=MAC_PS_SECONDS, env=PS_ENV)
        if ran.returncode != 0:
            raise OSError('ps failed')
        return _ps_table(ran.stdout).get, False
    raise OSError(f'no process walk on {sys.platform}')


def _arguments(pid: int) -> list[str] | None:
    """A process's command line; unreadable, or any error -> None. The seam tests replace."""
    try:
        return process_arguments(pid)
    except Exception:  # ruling: any error -> not read, never a crash in a gate
        return None


def _marker(name: str, pid: int, arguments: Callable[[int], list[str] | None] | None) -> str | None:
    # Claude Code by name only: the snapshot, /proc stat and ps comm hold no command line, so a `node` running Claude
    # Code (npm install) is not seen; with ANTIGRAVITY_ keys such a session stays refused (the safe side). A renamed
    # binary may pass as `claude`: under ruling (c) that cancels only the env test, never an `agy` above. Pi: `pi` by
    # name, or `node` whose command line (read for node only: the walk stays cheap) runs Pi's cli.js. Codex: `codex*`,
    # its app's helper exes too (as role_identity.marker), or `node` running its npm package
    short = _short_name(name)
    if short in ('agy', 'claude', 'pi'):
        return short
    if short.startswith('codex'):
        return 'codex'
    if short == 'node' and arguments is not None:
        command_line = arguments(pid) or ()
        return 'pi' if runs_pi_cli(command_line) else 'codex' if runs_codex_cli(command_line) else None
    return None


def markers_above(start: int, hop: Hop, check_created: bool,
                  arguments: Callable[[int], list[str] | None] | None = None) -> set[str]:
    """Which of 'agy', 'claude', 'pi' and 'codex' run anywhere above `start` (itself excluded), up to where the chain ends:
    `start` unknown, a parent unreadable or (`check_created`) created after its child, a loop, CHAIN_HOPS_MAX hops.
    What was seen below a break is kept. `arguments` (a pid's command line) None: a `node` is no harness."""
    found: set[str] = set()
    current = hop(start)
    seen = {start}
    for _ in range(CHAIN_HOPS_MAX):
        if current is None:
            break
        parent_pid, _, created = current
        if parent_pid <= 0 or parent_pid in seen:
            break
        parent = hop(parent_pid)
        if parent is None:
            break
        if check_created and (created is None or parent[2] is None or parent[2] > created):
            break  # a reused pid: that process is no ancestor
        marker = _marker(parent[1], parent_pid, arguments)
        if marker is not None:
            found.add(marker)
        seen.add(parent_pid)
        current = parent
    return found


def markers_here() -> set[str]:
    """`markers_above` from this process on this platform; any error -> none found (the env test alone decides)."""
    try:
        hop, check_created = _ancestry()
        return markers_above(os.getpid(), hop, check_created, _arguments)
    except Exception:  # ruling: any error -> not found, never a crash in a gate
        return set()
