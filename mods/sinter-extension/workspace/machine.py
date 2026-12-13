"""One foreground Windows reading per request. No process inspection or saved history."""
import ctypes
import sys
import time


class _MemoryStatus(ctypes.Structure):
    # MEMORYSTATUSEX. Only the first two 64-bit fields describe physical RAM.
    _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                ("total", ctypes.c_uint64), ("available", ctypes.c_uint64),
                ("unused", ctypes.c_uint64 * 5)]


def _windows():
    if sys.platform != "win32":
        raise OSError
    return ctypes.WinDLL("kernel32.dll", winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32


def _times(api):
    # FILETIME is a low DWORD then a high DWORD on little-endian Windows.
    idle, kernel, user = ctypes.c_uint64(), ctypes.c_uint64(), ctypes.c_uint64()
    if api.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        return idle.value, kernel.value, user.value
    return None


def _cpu(api):
    first = _times(api)
    if first is None:
        return None
    time.sleep(0.5)
    second = _times(api)
    if second is None:
        return None
    idle, kernel, user = (end - start for start, end in zip(first, second))
    total = kernel + user  # kernel includes idle
    if not 0 <= idle <= kernel or user < 0 or total <= 0:
        return None
    return round(100 * (1 - idle / total), 1)


def _ram(api):
    status = _MemoryStatus()
    status.length = ctypes.sizeof(status)
    if api.GlobalMemoryStatusEx(ctypes.byref(status)) and status.available <= status.total:
        total = status.total >> 20
        if 0 < total <= 2**30:
            return status.available >> 20, total
    return None, None


def sample():
    """Use the sessions_busy CPU interval and report available physical RAM in MiB."""
    cpu = free = total = None
    try:
        api = _windows()
    except (OSError, AttributeError):
        pass
    else:
        try:
            cpu = _cpu(api)
        except (OSError, AttributeError):
            pass
        try:
            free, total = _ram(api)
        except (OSError, AttributeError):
            pass
    stamp = int(time.time())
    if stamp <= 0:
        raise ValueError("Clock unavailable")
    return {"t": stamp, "cpu": cpu, "freeMiB": free, "totalMiB": total}


def _line(row):
    stamp = time.strftime("%H:%M:%S UTC", time.gmtime(row["t"]))
    cpu = "unavailable" if row["cpu"] is None else f"{row['cpu']:.1f}%"
    ram = "unavailable" if row["freeMiB"] is None else f"{row['freeMiB']} / {row['totalMiB']} MiB"
    return f"{stamp}  CPU {cpu}  RAM {ram}"


def menu(check):
    """The workspace check raises on loss of trust. Check again after the sampling delay."""
    def verify():
        if check() is False:
            raise ValueError("Unavailable")

    history = []
    verify()
    while True:
        row = sample()
        verify()
        history = [row] + [old for old in history if old["t"] < row["t"]][:5]
        print("\nMachine  /  newest first  /  RAM available / total")
        for reading in history:
            print(_line(reading))
        while True:
            choice = input("\nR Refresh   Q Back  ").strip().lower()
            verify()
            if choice == "q":
                return
            if choice == "r":
                break
