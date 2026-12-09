"""Pi workers (j240 D4): a worker's environment, and the mark that tells sessions.py its caller is a Pi worker.

The mark comes from kernel state only, never env or files: a worker's code can set SINTER_PI_STATE, delete its run
record or set the session identity variables [C2, C3]. Windows: the runner holds the named mutex RUNNER_MUTEX for its
own pid; a caller is a worker when it, an ancestor (sessions_process_chain's snapshot walk, creation times checked) or a
member of its own Job Object (the runner's job: covers an orphaned grandchild) holds one. POSIX: the runner leads its
own session; the caller's session leader, alive, holds RUNNER_ARGV in its command line. SINTER_PI_RUN in the env is a
second signal. No process lister: `_dispatch` asks on every call."""

from __future__ import annotations

import ntpath
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import sessions_process_chain
from sessions_pi_state import RUNS_FOLDER, STATE_ENV

ENV_KEEP: tuple[str, ...] = (
    'PATH', 'SystemRoot', 'ComSpec', 'PATHEXT', 'TEMP', 'TMP', 'USERPROFILE', 'HOME', 'APPDATA', 'LOCALAPPDATA',
    'ProgramFiles', 'ProgramFiles(x86)', 'ProgramData', 'NUMBER_OF_PROCESSORS', 'PROCESSOR_ARCHITECTURE', 'OS')
RUN_ENV = 'SINTER_PI_RUN'
RUNNER_MUTEX = 'Local\\sinter-pi-runner-{pid}'
RUNNER_ARGV = 'sessions_pi_runner'  # POSIX: the runner's command line names its module
PI_WORKER_ONLY = 'a Pi worker: only `busy` runs from here'
PI_QUERY_FAILED = 'cannot tell whether a Pi worker calls: the {query} failed ({error}); only `busy` runs'

SYNCHRONIZE = 0x00100000  # least access that opens a mutex: its existence is the mark
MUTEX_ABSENT = (2, 3)  # ERROR_FILE_NOT_FOUND, ERROR_PATH_NOT_FOUND; any other failure (denied = it exists) -> held
JOB_PROCESS_ID_LIST = 3  # JobObjectBasicProcessIdList
ERROR_MORE_DATA = 234
JOB_LIST_ROOM = 64  # first buffer, in pids; grows on ERROR_MORE_DATA
JOB_LIST_TRIES = 8
PS = '/bin/ps'  # full path, fixed env: a worker's PATH or locale never changes the answer
PS_SECONDS = 2
# L1 live probe 2026-12-02: app execution aliases start outside the runner's Job Object (owner evidence)
ALIAS_FOLDER = '\\microsoft\\windowsapps'  # normalized PATH entry or file folder ends so
APPEXECLINK = 0x8000001B  # stat.IO_REPARSE_TAG_APPEXECLINK; stat defines it on Windows only
FIRST_TOKEN = re.compile(r'\s*(?:"([^"]*)"|([^"\s]\S*))')  # cmd: "quoted" or up to whitespace; unclosed quote: none

which: Callable[..., str | None] = shutil.which  # seams: tests fake an alias on any OS
lstat: Callable[[str], Any] = os.lstat


def _kept(source: Mapping[str, str]) -> dict[str, str]:
    """ENV_KEEP from `source`, names case-insensitive on Windows."""
    folded = {key.upper(): value for key, value in source.items()} if sys.platform == 'win32' else {}
    env: dict[str, str] = {}
    for key in ENV_KEEP:
        value = source.get(key, folded.get(key.upper()))
        if value is not None:
            env[key] = value
    return env


def runner_env(source: Mapping[str, str], state: Path) -> dict[str, str]:
    """The runner's own env (I1): ENV_KEEP and its state folder. It is the parent of worker test code, which can read
    a parent's environment: never the dispatcher's session identity, CLAUDE_*, provider keys or other SINTER_*."""
    return {**_kept(source), STATE_ENV: str(state)}


def worker_env(source: Mapping[str, str], run: str, state: Path) -> dict[str, str]:
    """The env of Pi and of the run's test command: ENV_KEEP from `source` (names case-insensitive on Windows), then
    the run's own keys. Nothing else: no provider keys, tokens, CLAUDE_*, ANTIGRAVITY_* or other SINTER_* (spec D4)."""
    env = _kept(source)
    if sys.platform == 'win32' and 'PATH' in env:  # Windows: no alias folder, no empty entry
        env['PATH'] = ';'.join(entry for entry in env['PATH'].split(';')
                               if entry.strip().strip('"') and not alias_folder(entry))
    runs = state / RUNS_FOLDER
    env.update({RUN_ENV: run, 'PI_SKIP_VERSION_CHECK': '1', 'GIT_TERMINAL_PROMPT': '0', 'GCM_INTERACTIVE': 'never',
                'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'credential.helper', 'GIT_CONFIG_VALUE_0': '',
                'SINTER_PI_GUARD_CONFIG': str(runs / f'{run}.guard.json'), 'SINTER_TESTS_DIR': str(runs / f'{run}.tests'),
                'PYTHONDONTWRITEBYTECODE': '1'})  # test runs leave no __pycache__ in the clone for the runner to commit
    return env


def alias_folder(entry: str) -> bool:
    """`entry`, a PATH entry or a file's folder, is the WindowsApps app execution alias folder (Windows path rules on
    any OS)."""
    cleaned = entry.strip().strip('"')
    return bool(cleaned) and ntpath.normcase(ntpath.normpath(ntpath.expandvars(cleaned))).endswith(ALIAS_FOLDER)


def _is_alias(path: str) -> bool:
    try:
        tag = getattr(lstat(path), 'st_reparse_tag', 0)
    except OSError:
        return False
    return tag == APPEXECLINK or alias_folder(ntpath.dirname(path))


def alias_program(command: str, path: str | None) -> str | None:
    """Windows: the first program of `command` (as written, its quotes off) when it is an app execution alias,
    typed as a path or found on `path` (the dispatcher's PATH); else None. Unparsable, unresolvable, a shell builtin or
    unreadable: None (the worker PATH drops the alias folder, so such a command fails visibly in the run)."""
    if sys.platform != 'win32':
        return None
    first = FIRST_TOKEN.match(command)  # first token only: a later stray quote never hides the program
    program = (first.group(1) or first.group(2)) if first is not None else None
    if not program:
        return None
    target = ntpath.expandvars(program)
    if ('\\' in target or '/' in target or ntpath.splitdrive(target)[0]) and _is_alias(target):
        return program
    found = which(target, path=path)
    return program if found is not None and _is_alias(found) else None


@dataclass(frozen=True)
class RunnerMark:
    """The runner's mutex handle, kept for its life: the kernel closes it when the runner ends, and the mark with it.
    Never inherited (created without an inheritable handle)."""
    handle: int


def hold_runner_mark() -> RunnerMark | None:
    """The runner, at start. Windows: the named mutex for its own pid. POSIX: lead its own session (None)."""
    if sys.platform == 'win32':
        return _hold_windows_mutex()
    if os.getsid(0) != os.getpid():
        os.setsid()
    return None


def pi_worker_caller(env: Mapping[str, str], ancestors: Callable[[], list[int]] | None = None,
                     job_members: Callable[[], list[int]] | None = None,
                     mutex_exists: Callable[[int], bool] | None = None) -> bool:
    """True when worker_refusal refuses this caller."""
    return worker_refusal(env, ancestors, job_members, mutex_exists) is not None


def worker_refusal(env: Mapping[str, str], ancestors: Callable[[], list[int]] | None = None,
                   job_members: Callable[[], list[int]] | None = None,
                   mutex_exists: Callable[[int], bool] | None = None) -> str | None:
    """PI_WORKER_ONLY when this caller is a Pi worker: SINTER_PI_RUN set, or any ancestor or job member pid carries
    the runner mark. A kernel query that fails -> PI_QUERY_FAILED naming it: fail closed, no error clears a caller.
    Seams default to the kernel (conftest answers "not a worker")."""
    if _run_in(env):
        return PI_WORKER_ONLY
    candidates: list[int] = []
    queries = (('ancestor walk', ancestors or _ancestor_pids), ('job member list', job_members or _job_member_pids))
    for query, ask in queries:
        try:
            candidates.extend(ask())
        except Exception as error:  # noqa: BLE001 - fail closed (C2)
            return _query_failed(query, error)
    marked = mutex_exists or _runner_mark_at
    for pid in dict.fromkeys(candidates):
        try:
            if marked(pid):
                return PI_WORKER_ONLY
        except Exception as error:  # noqa: BLE001 - fail closed (C2)
            return _query_failed(f'runner mark check (pid {pid})', error)
    return None


def _query_failed(query: str, error: Exception) -> str:
    return PI_QUERY_FAILED.format(query=query, error=f'{type(error).__name__}: {error}')


def chain_pids(start: int, parent_of: Callable[[int], int | None],
               created_of: Callable[[int], int | None] | None) -> list[int]:
    """`start`, then each ancestor sessions_process_chain.walk_chain reaches: it asks `parent_of` only of a process already
    in the chain, so those calls list the chain. A parent created after its child (a reused pid) ends it."""
    chain: list[int] = []

    def recorded(pid: int) -> int | None:
        chain.append(pid)
        return parent_of(pid)
    sessions_process_chain.walk_chain(0, start, recorded, created_of)  # target 0 is never walked to: on to the end
    return chain


def _run_in(env: Mapping[str, str]) -> bool:
    if sys.platform == 'win32':
        return any(key.upper() == RUN_ENV for key in env)
    return RUN_ENV in env


def _ancestor_pids() -> list[int]:
    """Windows: this process and its ancestors from one snapshot. POSIX: none (the session leader stands in)."""
    if sys.platform == 'win32':
        chain = sessions_process_chain
        return chain_pids(os.getpid(), chain._windows_parents().get, chain._windows_created)
    return []


def _job_member_pids() -> list[int]:
    """Windows: every process of this process's own Job Object (no job: none). POSIX: the session leader."""
    if sys.platform == 'win32':
        return _windows_job_members()
    return [os.getsid(0)]


def _runner_mark_at(pid: int) -> bool:
    if sys.platform == 'win32':
        return _windows_mutex_held(pid)
    return _posix_runner_at(pid)


def _last_error() -> int:
    import ctypes
    return int(ctypes.get_last_error())  # type: ignore[attr-defined,unused-ignore]


def _hold_windows_mutex() -> RunnerMark:
    import ctypes
    from ctypes import wintypes

    kernel32 = sessions_process_chain._kernel32()
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    name = RUNNER_MUTEX.format(pid=os.getpid())
    handle = kernel32.CreateMutexW(None, False, name)
    if not handle:
        raise OSError(f'cannot create {name}: Windows error {_last_error()}')
    return RunnerMark(int(handle))


def _windows_mutex_held(pid: int) -> bool:
    import ctypes
    from ctypes import wintypes

    kernel32 = sessions_process_chain._kernel32()
    kernel32.OpenMutexW.restype = ctypes.c_void_p
    kernel32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel32.OpenMutexW(SYNCHRONIZE, False, RUNNER_MUTEX.format(pid=pid))
    if handle:
        kernel32.CloseHandle(handle)
        return True
    return _last_error() not in MUTEX_ABSENT


def _windows_job_members() -> list[int]:
    import ctypes
    from ctypes import wintypes

    kernel32: Any = sessions_process_chain._kernel32()
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.IsProcessInJob.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL)]
    kernel32.QueryInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                                   ctypes.c_void_p]
    in_job = wintypes.BOOL()
    if not kernel32.IsProcessInJob(kernel32.GetCurrentProcess(), None, ctypes.byref(in_job)):
        raise OSError(f'IsProcessInJob: Windows error {_last_error()}')
    if not in_job.value:
        return []  # no job: QueryInformationJobObject(NULL) would fail (access denied)
    room = JOB_LIST_ROOM
    for _ in range(JOB_LIST_TRIES):
        class ProcessIdList(ctypes.Structure):  # JOBOBJECT_BASIC_PROCESS_ID_LIST with room for `room` pids
            _fields_ = [('assigned', wintypes.DWORD), ('listed', wintypes.DWORD), ('ids', ctypes.c_size_t * room)]
        found = ProcessIdList()
        if kernel32.QueryInformationJobObject(None, JOB_PROCESS_ID_LIST, ctypes.byref(found), ctypes.sizeof(found),
                                              None):
            return [int(pid) for pid in found.ids[:found.listed]]
        error = _last_error()
        if error != ERROR_MORE_DATA:
            raise OSError(f'QueryInformationJobObject: Windows error {error}')
        room = max(room * 2, int(found.assigned) + JOB_LIST_ROOM)
    raise OSError('the job member list kept growing')


def _posix_runner_at(pid: int) -> bool:
    """`pid` alive with RUNNER_ARGV in its command line. Linux: /proc (gone -> False); else `ps` by full path."""
    if pid <= 0:
        return False
    if sys.platform.startswith('linux'):
        try:
            with open(f'/proc/{pid}/cmdline', 'rb') as cmdline:
                return RUNNER_ARGV.encode() in cmdline.read()
        except FileNotFoundError:
            return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass  # alive, another user's: ps still reads its command line
    ran = subprocess.run([PS, '-o', 'command=', '-p', str(pid)], capture_output=True, text=True, timeout=PS_SECONDS,
                         env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'})
    if ran.returncode != 0:
        raise OSError(f'ps -p {pid} failed')
    return RUNNER_ARGV in ran.stdout
