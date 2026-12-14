"""CPU seconds of the calling thread, for timing tests under load: time another process holds the core does not count.
Windows: thread_time and GetThreadTimes move in 15.6 ms ticks, so QueryThreadCycleTime (cycles) is used."""
import sys
import time

SPINS, SPIN_SECONDS = 5, 0.02
_source = None  # chosen on the first call, never switched: a ratio must not mix two clocks


def _windows():
    import ctypes
    from ctypes import wintypes
    kernel = getattr(ctypes, 'WinDLL')('kernel32', use_last_error=True)
    kernel.GetCurrentThread.restype = wintypes.HANDLE
    kernel.QueryThreadCycleTime.restype = wintypes.BOOL
    kernel.QueryThreadCycleTime.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_ulonglong)]

    def cycles():
        value = ctypes.c_ulonglong()
        if not kernel.QueryThreadCycleTime(kernel.GetCurrentThread(), ctypes.byref(value)):
            raise OSError('QueryThreadCycleTime failed')
        return value.value

    rate = 0.0
    for _ in range(SPINS):  # the fastest spin: one preempted part way reads too low a rate
        started, first = time.perf_counter(), cycles()
        while time.perf_counter() - started < SPIN_SECONDS:
            pass
        rate = max(rate, (cycles() - first) / (time.perf_counter() - started))
    if rate <= 0:
        raise OSError('the cycle counter does not move')
    return lambda: cycles() / rate


def _choose():
    if sys.platform == 'win32':
        try:
            return _windows()
        except (OSError, AttributeError):
            return time.perf_counter  # thread_time here ticks in 15.6 ms: worse than the wall clock
    return getattr(time, 'thread_time', time.perf_counter)


def thread_seconds():
    global _source
    if _source is None:
        _source = _choose()
    return _source()
