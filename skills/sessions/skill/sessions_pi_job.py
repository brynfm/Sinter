"""Pi runner's process containment (j240 D2 spawn, I5): the runner's own Job Object, its end, the outside kill.

Windows: the runner puts itself into a new unnamed Job Object with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE and no breakaway
limit; every child (Pi, its tools, the test command) inherits it. The handle is not inheritable, so the runner's death
closes the job and kills what is left. POSIX: the runner leads its own session (sessions_pi_identity.hold_runner_mark)
and its process group stands in for the job. Before the runner exists, the launcher asks `job_stance`: a launcher
inside a job that allows breakaway starts the runner outside it; one inside a job that keeps its children refuses
(I2), else that job would list the runner and the worker mark (D4) would refuse the dispatching session's own verbs.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
from typing import Any, NoReturn

from sessions_base import NO_WINDOW

NEW_PROCESS_GROUP = 0x00000200  # CREATE_NEW_PROCESS_GROUP
BREAKAWAY_FROM_JOB = 0x01000000  # CREATE_BREAKAWAY_FROM_JOB
LIMIT_BREAKAWAY_OK = 0x00000800  # JOB_OBJECT_LIMIT_BREAKAWAY_OK: a child may leave the job when it asks
LIMIT_SILENT_BREAKAWAY_OK = 0x00001000  # children start outside the job unasked
LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
EXTENDED_LIMIT_INFORMATION = 9  # JobObjectExtendedLimitInformation
KILL_SECONDS = 30
FREE, BREAKAWAY, TRAPPED = 'free', 'breakaway', 'trapped'  # job_stance's answers


def _structures() -> tuple[Any, Any]:
    """JOBOBJECT_BASIC_LIMIT_INFORMATION and JOBOBJECT_EXTENDED_LIMIT_INFORMATION, built on first use (ctypes'
    Windows types only where they exist)."""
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
    return BasicLimits, ExtendedLimits


def _kernel32() -> Any:
    import ctypes
    from ctypes import wintypes

    kernel32: Any = ctypes.WinDLL('kernel32', use_last_error=True)  # type: ignore[attr-defined,unused-ignore]
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.CreateJobObjectW.restype = ctypes.c_void_p
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.QueryInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                                   ctypes.c_void_p]
    kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    kernel32.TerminateJobObject.argtypes = [ctypes.c_void_p, wintypes.UINT]
    kernel32.IsProcessInJob.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL)]
    return kernel32


def _failed(call: str) -> OSError:
    import ctypes
    return OSError(f'{call}: Windows error {ctypes.get_last_error()}')  # type: ignore[attr-defined,unused-ignore]


def assign_self_to_new_job() -> object:
    """Windows: a new unnamed Job Object, kill-on-close, no breakaway; this process assigned to it (children inherit).
    Returns its handle, kept for the runner's life. POSIX: None (the runner already leads its session)."""
    if sys.platform != 'win32':
        return None
    import ctypes

    kernel32 = _kernel32()
    job = kernel32.CreateJobObjectW(None, None)  # no security attributes: the handle is not inheritable
    if not job:
        raise _failed('CreateJobObjectW')
    _, extended = _structures()
    limits = extended()
    limits.BasicLimitInformation.LimitFlags = LIMIT_KILL_ON_JOB_CLOSE
    if not kernel32.SetInformationJobObject(job, EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits),
                                            ctypes.sizeof(limits)):
        raise _failed('SetInformationJobObject')
    if not kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess()):
        raise _failed('AssignProcessToJobObject')
    return int(job)


def end_own_job(handle: object, exit_code: int = 0) -> NoReturn:
    """Ends every process of the runner's job, the runner too (spec D2: stop, caps, end of run). Windows:
    TerminateJobObject; POSIX: SIGTERM to its own process group. Never returns: should the end fail, the runner exits
    anyway and kill-on-close (Windows) ends the rest."""
    try:
        if sys.platform == 'win32':
            if isinstance(handle, int):
                _kernel32().TerminateJobObject(handle, exit_code)
        else:
            os.killpg(0, signal.SIGTERM)
    finally:
        os._exit(exit_code)


def kill_tree(pid: int) -> None:
    """The outside fallback for `pi stop --force`: the runner `pid` and everything below it. Windows: taskkill /T /F
    (the job is unnamed: no outside handle to it); POSIX: SIGKILL to the runner's process group. A gone pid is no
    error."""
    if pid <= 0:
        raise ValueError(f'not a pid: {pid}')
    if sys.platform == 'win32':
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(pid)], stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=KILL_SECONDS, creationflags=NO_WINDOW)
        return
    with contextlib.suppress(ProcessLookupError):
        os.killpg(pid, signal.SIGKILL)


def job_stance() -> str:
    """Where the launcher's children start (I2). FREE: outside any job (POSIX, no job, or a job whose children leave
    unasked). BREAKAWAY: in a job that lets a child leave on request (JOB_OBJECT_LIMIT_BREAKAWAY_OK). TRAPPED: in a job
    that keeps its children, or a query that failed (fail closed: the launcher refuses)."""
    if sys.platform != 'win32':
        return FREE
    import ctypes
    from ctypes import wintypes

    try:
        kernel32 = _kernel32()
        in_job = wintypes.BOOL()
        if not kernel32.IsProcessInJob(kernel32.GetCurrentProcess(), None, ctypes.byref(in_job)):
            return TRAPPED
        if not in_job.value:
            return FREE
        _, extended = _structures()
        limits = extended()
        if not kernel32.QueryInformationJobObject(None, EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits),
                                                  ctypes.sizeof(limits), None):
            return TRAPPED
        flags = int(limits.BasicLimitInformation.LimitFlags)
    except OSError:
        return TRAPPED
    if flags & LIMIT_SILENT_BREAKAWAY_OK:
        return FREE
    return BREAKAWAY if flags & LIMIT_BREAKAWAY_OK else TRAPPED
