"""How many processes a test command started (Windows): it starts suspended, joins a Job Object, resumes. The job
lets a child break away, and kills on close only until the command is resumed (a runner that dies in between would
leave it suspended for good). Any step failing -> the command runs, not counted.
Inside a Pi run (SINTER_PI_RUN) no job: a nested one would hide orphans from the Pi runner."""
from __future__ import annotations

import os
import subprocess
import sys
from typing import Any

CREATE_SUSPENDED = 0x4
BREAKAWAY_OK = 0x800                       # JOB_OBJECT_LIMIT_BREAKAWAY_OK
KILL_ON_CLOSE = 0x2000                     # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
EXTENDED_LIMITS, BASIC_ACCOUNTING = 9, 1   # JOBOBJECTINFOCLASS


def _windows() -> tuple[Any, Any, Any, Any]:
    """(kernel32, ntdll, limits type, accounting type), typed: all of it before anything starts suspended."""
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [('PerProcessUserTimeLimit', ctypes.c_longlong), ('PerJobUserTimeLimit', ctypes.c_longlong),
                    ('LimitFlags', wintypes.DWORD), ('MinimumWorkingSetSize', ctypes.c_size_t),
                    ('MaximumWorkingSetSize', ctypes.c_size_t), ('ActiveProcessLimit', wintypes.DWORD),
                    ('Affinity', ctypes.c_size_t), ('PriorityClass', wintypes.DWORD),
                    ('SchedulingClass', wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [('BasicLimitInformation', Basic), ('IoInfo', ctypes.c_ulonglong * 6),
                    ('ProcessMemoryLimit', ctypes.c_size_t), ('JobMemoryLimit', ctypes.c_size_t),
                    ('PeakProcessMemoryUsed', ctypes.c_size_t), ('PeakJobMemoryUsed', ctypes.c_size_t)]

    class Accounting(ctypes.Structure):
        _fields_ = [('TotalUserTime', ctypes.c_longlong), ('TotalKernelTime', ctypes.c_longlong),
                    ('ThisPeriodTotalUserTime', ctypes.c_longlong), ('ThisPeriodTotalKernelTime', ctypes.c_longlong),
                    ('TotalPageFaultCount', wintypes.DWORD), ('TotalProcesses', wintypes.DWORD),
                    ('ActiveProcesses', wintypes.DWORD), ('TotalTerminatedProcesses', wintypes.DWORD)]

    kernel = getattr(ctypes, 'WinDLL')('kernel32', use_last_error=True)
    ntdll = getattr(ctypes, 'WinDLL')('ntdll')
    for function, restype, argtypes in (
            (kernel.CreateJobObjectW, wintypes.HANDLE, [ctypes.c_void_p, wintypes.LPCWSTR]),
            (kernel.SetInformationJobObject, wintypes.BOOL,
             [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]),
            (kernel.QueryInformationJobObject, wintypes.BOOL,
             [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]),
            (kernel.AssignProcessToJobObject, wintypes.BOOL, [wintypes.HANDLE, wintypes.HANDLE]),
            (kernel.CloseHandle, wintypes.BOOL, [wintypes.HANDLE]),
            (ntdll.NtResumeProcess, wintypes.LONG, [wintypes.HANDLE])):
        function.restype, function.argtypes = restype, argtypes
    return kernel, ntdll, Extended, Accounting


class ProcessCount:
    def __init__(self, kernel: Any, accounting: Any, job: int) -> None:
        self._kernel, self._accounting, self._job = kernel, accounting, job

    def total(self) -> int | None:
        """Every process that ever ran in the job: the command itself, and a conhost.exe per console it opened."""
        import ctypes
        if not self._job:
            return None
        info = self._accounting()
        if not self._kernel.QueryInformationJobObject(self._job, BASIC_ACCOUNTING, ctypes.byref(info),
                                                      ctypes.sizeof(info), None):
            return None
        return info.TotalProcesses

    def close(self) -> None:
        if self._job:
            self._kernel.CloseHandle(self._job)
            self._job = 0


def _limit(kernel: Any, limits_type: Any, job: int, flags: int) -> bool:
    import ctypes
    limits = limits_type()
    limits.BasicLimitInformation.LimitFlags = flags
    return bool(kernel.SetInformationJobObject(job, EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)))


def _new_job(kernel: Any, limits_type: Any, process: int) -> int:
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise OSError('CreateJobObjectW failed')
    if not (_limit(kernel, limits_type, job, BREAKAWAY_OK | KILL_ON_CLOSE)
            and kernel.AssignProcessToJobObject(job, process)):
        kernel.CloseHandle(job)
        raise OSError('the process could not join the job')
    return job


def _resume(ntdll: Any, proc: subprocess.Popen[Any]) -> None:
    """A process left suspended would hang the run until its timeout: resumed, or killed."""
    if ntdll.NtResumeProcess(int(getattr(proc, '_handle'))) < 0:
        proc.kill()
        proc.wait()


def start(argv: list[str], **popen: Any) -> tuple[subprocess.Popen[Any], ProcessCount | None]:
    """subprocess.Popen(argv, **popen), and a counter for its processes where this machine can give one."""
    if sys.platform != 'win32' or os.environ.get('SINTER_PI_RUN'):
        return subprocess.Popen(argv, **popen), None
    try:
        kernel, ntdll, limits, accounting = _windows()
    except (OSError, AttributeError):
        return subprocess.Popen(argv, **popen), None
    popen = {**popen, 'creationflags': popen.get('creationflags', 0) | CREATE_SUSPENDED}
    proc = subprocess.Popen(argv, **popen)
    count = None
    try:
        count = ProcessCount(kernel, accounting, _new_job(kernel, limits, int(getattr(proc, '_handle'))))
    except Exception:  # not counted; the command still runs
        pass
    finally:  # also on Ctrl+C: never leave it suspended
        _resume(ntdll, proc)
    if count:  # failing leaves kill-on-close: closing after the command only ends what it left behind
        _limit(kernel, limits, count._job, BREAKAWAY_OK)
    return proc, count
