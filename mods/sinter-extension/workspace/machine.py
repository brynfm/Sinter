"""Foreground Windows readings on request. No process inspection or saved history."""
import ctypes
import sys
import time

import sinter_capacity_report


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


def _stop_requested():
    # Consume input only from this foreground Windows console while Watch is selected.
    if sys.platform != "win32" or not sys.stdin.isatty() or not sys.stdout.isatty():
        return True
    import msvcrt
    if not msvcrt.kbhit():
        return False
    if msvcrt.getwch() in ("\x00", "\xe0") and msvcrt.kbhit():
        msvcrt.getwch()
    return True


def _watch(verify, remember):
    """Up to ten minutes. Stop on input, loss of trust, or unavailable console."""
    verify()
    if sys.platform != "win32" or not sys.stdin.isatty() or not sys.stdout.isatty():
        print("Watch needs an interactive Windows terminal.")
        return
    print("Watching every 15 seconds for up to 10 minutes. Press any key to stop.", flush=True)
    start = time.monotonic()
    latest = start
    for _ in range(40):
        due = latest + 15
        while True:
            if _stop_requested():
                return
            now = time.monotonic()
            if now < latest or now - start >= 600:
                return
            if now >= due:
                break
            time.sleep(min(0.25, due - now))
        verify()
        row = sample()
        verify()
        if _stop_requested():
            return
        latest = time.monotonic()
        if latest < now or latest - start >= 600:
            return
        remember(row)
        print(_line(row), flush=True)


def menu(check):
    """The workspace check raises on loss of trust. Check again after the sampling delay."""
    def verify():
        if check() is False:
            raise ValueError("Unavailable")

    history = []

    def remember(row):
        history[:] = [row] + [old for old in history if old["t"] < row["t"]][:59]

    verify()
    choice = "r"
    while True:
        if choice == "w":
            _watch(verify, remember)
            verify()
        elif choice == "r":
            row = sample()
            verify()
            remember(row)
        elif choice == "c":
            try:
                report = sinter_capacity_report.render()
            except (OSError, ValueError, RuntimeError):
                report = "Hardware check unavailable."
            verify()
            print("\n" + report)
        print("\nMachine  /  newest first  /  RAM available / total")
        for reading in history if choice == "h" else history[:6]:
            print(_line(reading))
        while True:
            choice = input("\nR Refresh   Q Back   W Watch 10 min   H History   C Capacity  ").strip().lower()
            verify()
            if choice == "q":
                return
            if choice in ("r", "w", "h", "c"):
                break
