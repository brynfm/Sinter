"""Single explicit local reading for the workspace. Importing this module samples nothing."""
from __future__ import annotations

import ctypes as c
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

from sinter_capacity import Gpu, MAX_GPUS, MAX_MIB, Vendor, report

_PLATFORM = sys.platform
_MIB = 1 << 20
_UNAVAILABLE = (OSError, ValueError, AttributeError, OverflowError, RecursionError, c.ArgumentError)
_DWORD, _HANDLE = c.c_uint32, c.c_void_p
_INVALID_HANDLE = _HANDLE(-1).value
_QUERY_VALUE = 1
_NO_MORE_ITEMS = 259


class _Memory(c.Structure):
    _fields_ = [("length", _DWORD), ("load", _DWORD), ("total", c.c_uint64), ("free", c.c_uint64),
                ("commit_limit", c.c_uint64), ("commit_free", c.c_uint64), ("unused", c.c_uint64 * 3)]


class _Device(c.Structure):
    # SP_DEVINFO_DATA. Reserved is pointer-sized, including on 64-bit Python.
    _fields_ = [("size", _DWORD), ("guid", _DWORD * 4), ("instance", _DWORD), ("reserved", _HANDLE)]


def _dll(name: str):
    return c.WinDLL(name, winmode=0x800, use_last_error=True)  # LOAD_LIBRARY_SEARCH_SYSTEM32


def _mib(size: int) -> int | None:
    return size // _MIB if 0 <= size <= MAX_MIB * _MIB else None


def _pair(size: int, available: int) -> tuple[int | None, int | None]:
    return _mib(size), _mib(available) if available <= size else None


def _ram(kernel) -> tuple[int | None, int | None, int | None]:
    data = _Memory()
    data.length = c.sizeof(data)
    if not kernel.GlobalMemoryStatusEx(c.byref(data)):
        return None, None, None
    return (*_pair(data.total, data.free), _mib(data.commit_free))


def _disk(kernel) -> tuple[int | None, int | None]:
    folder = c.create_unicode_buffer(260)
    length = kernel.GetSystemWindowsDirectoryW(folder, len(folder))
    if not 0 < length < len(folder) or len(folder.value) != length or not re.match(r"^[A-Za-z]:\\", folder.value):
        return None, None
    root = folder.value[:3]
    if kernel.GetDriveTypeW(root) != 3:  # DRIVE_FIXED
        return None, None
    available, total = c.c_uint64(), c.c_uint64()
    if not kernel.GetDiskFreeSpaceExW(root, c.byref(available), c.byref(total), None):
        return None, None
    return _pair(total.value, available.value)  # both reflect the caller's quota


_MAX_DISKS = 26
_MOUNTS_MOST = 1 << 20
# Network, auto-mounted (autofs: statvfs triggers the mount) or FUSE cloud types: statvfs may block on these.
_NETWORK_FS = re.compile(r"^(nfs.*|cifs|smb.*|9p|afs|autofs|ceph|glusterfs|davfs.*|lustre|"
                         r"fuse\.(sshfs|rclone|s3fs|gcsfuse|glusterfs|davfs2))$")
_PSEUDO_FS = re.compile(r"^(tmpfs|ramfs|overlay|squashfs|devtmpfs|devpts|proc|sysfs|cgroup2?|securityfs|debugfs|"
                        r"tracefs|configfs|fusectl|bpf|pstore|mqueue|hugetlbfs|binfmt_misc|autofs)$")


def _read_mounts() -> str:  # seam: Linux mount table
    with open("/proc/self/mounts", encoding="utf-8", errors="replace") as handle:
        text = handle.read(_MOUNTS_MOST + 1)
    if len(text) > _MOUNTS_MOST:
        raise OSError("mount table past the read cap")  # a cut table could hide a network mount: unreadable
    return text


def _statvfs(path: str):  # seam
    return os.statvfs(path)


def _listdir(path: str) -> list[str]:  # seam
    return sorted(os.listdir(path))


def _home() -> str:  # seam
    return str(Path.home())


def _mac_mounts() -> str:  # seam: /sbin/mount lists from the kernel table (MNT_NOWAIT): asks no volume, never blocks
    try:
        done = subprocess.run(["/sbin/mount"], capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
    except subprocess.SubprocessError as error:  # a hung listing (TimeoutExpired) = disks unknown, never a crash
        raise OSError(f"mount: {type(error).__name__}") from None
    if done.returncode != 0:
        raise OSError(f"mount exit {done.returncode}")
    return done.stdout[:1 << 20]


def _mac_local_points(text: str) -> list[str]:
    """Mount points whose option list holds `local` ("<device> on <point> (<type>, <options>)")."""
    points = []
    for line in text.splitlines():
        found = re.match(r"^.+? on (.+) \(([^()]*)\)$", line)
        if found and "local" in [option.strip() for option in found.group(2).split(",")]:
            points.append(found.group(1))
    return points


def _vfs_row(root: str, stats) -> tuple[str, int, int] | None:
    total, free = _pair(stats.f_blocks * stats.f_frsize, stats.f_bavail * stats.f_frsize)
    return (root, total, free) if total is not None and free is not None else None


def _windows_disks() -> list[tuple[str, int, int]] | None:
    kernel = _dll("kernel32.dll")
    buf = c.create_unicode_buffer(256)
    length = kernel.GetLogicalDriveStringsW(len(buf), buf)
    if not 0 < length < len(buf):
        return None
    rows = []
    for root in buf[:length].split("\0"):
        if not re.match(r"^[A-Za-z]:\\$", root) or kernel.GetDriveTypeW(root) != 3:  # DRIVE_FIXED
            continue
        available, total = c.c_uint64(), c.c_uint64()
        if not kernel.GetDiskFreeSpaceExW(root, c.byref(available), c.byref(total), None):
            continue
        size, free = _pair(total.value, available.value)
        if size is not None and free is not None:
            rows.append((root, size, free))
    return rows


def _mount_types(text: str) -> dict[str, str]:
    """Mount point -> filesystem type from /proc/self/mounts (a later line shadows an earlier one)."""
    types = {}
    for line in text.splitlines():
        parts = line.split(" ")
        if len(parts) >= 3:
            types[re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), parts[1])] = parts[2]
    return types


def _linux_disks() -> list[tuple[str, int, int]] | None:
    types = _mount_types(_read_mounts())
    candidates = ["/", _home()]
    for parent in ("/mnt", "/media"):
        try:
            candidates += [f"{parent}/{name}" for name in _listdir(parent)]
        except OSError:
            pass

    def is_disk(path: str) -> bool:  # before any statvfs: a dead network mount blocks it
        kind = types.get(path)
        if kind is not None and _NETWORK_FS.match(kind):
            return False
        # A folder that is no mount point repeats its parent's disk; a pseudo type is no disk (root excepted: a container's)
        return path == "/" or (kind is not None and not _PSEUDO_FS.match(kind))
    return _stat_rows(candidates, is_disk)


def _mac_disks() -> list[tuple[str, int, int]] | None:
    local = _mac_local_points(_mac_mounts())  # before any statvfs: a dead network volume blocks it
    # Time Machine local snapshots mount under /Volumes too: the same disk again, never a disk of their own
    candidates = ["/"] + [point for point in local if point.startswith("/Volumes/")
                          and not point.startswith("/Volumes/com.apple.TimeMachine.")]
    return _stat_rows(candidates, lambda path: path == "/" or path in local)


def _stat_rows(candidates: list[str], allowed) -> list[tuple[str, int, int]] | None:
    rows, seen = [], set()
    for path in candidates:
        if path in seen or len(rows) >= _MAX_DISKS:
            continue
        seen.add(path)
        try:
            if not allowed(path):  # before any statvfs: a dead network mount blocks
                continue
            row = _vfs_row(path, _statvfs(path))
        except _UNAVAILABLE:
            continue
        if row:
            rows.append(row)
    return rows


def fixed_disks() -> list[tuple[str, int, int]] | None:
    """Fixed local drives as (root, total MiB, free MiB), at most 26. None when unreadable."""
    try:
        if _PLATFORM == "win32":
            rows = _windows_disks()
        elif _PLATFORM == "linux":
            rows = _linux_disks()
        elif _PLATFORM == "darwin":
            rows = _mac_disks()
        else:
            return None
    except _UNAVAILABLE:
        return None
    return None if rows is None else rows[:_MAX_DISKS]


def _value(reg, key, name: str) -> str | int | None:
    # Fixed buffer. No size query or retry on truncated/unavailable data.
    buf = (c.c_ubyte * 1024)()
    kind, size = _DWORD(), _DWORD(c.sizeof(buf))
    if reg.RegQueryValueExW(key, name, None, c.byref(kind), buf, c.byref(size)) or size.value > len(buf):
        return None
    raw = bytes(buf[:size.value])
    if kind.value == 1:  # REG_SZ
        try:
            text = raw.decode("utf-16-le").removesuffix("\0")
        except UnicodeError:
            return None
        return text if text.strip() and "\0" not in text else None
    # DWORD, QWORD or the matching little-endian REG_BINARY. Reject all-ones sentinels.
    width = 8 if name == "HardwareInformation.qwMemorySize" else 4
    if kind.value in (3, 11 if width == 8 else 4) and len(raw) == width:
        size_bytes = int.from_bytes(raw, "little")
        if _MIB <= size_bytes < (1 << (width * 8)) - 1:
            return _mib(size_bytes)
    return None


def _adapter(reg, key) -> Gpu:
    desc = _value(reg, key, "DriverDesc")
    text = desc.casefold() if isinstance(desc, str) else ""
    vendor: Vendor = "other"
    if "nvidia" in text:
        vendor = "nvidia"
    elif "amd" in text or "radeon" in text:
        vendor = "amd"
    elif "intel" in text:
        vendor = "intel"
    total = _value(reg, key, "HardwareInformation.qwMemorySize")
    if not isinstance(total, int):
        total = _value(reg, key, "HardwareInformation.MemorySize")
    return Gpu(vendor, total if isinstance(total, int) else None)


def _adapters(setup, reg, last_error) -> list[Gpu] | None:
    # Display class {4d36e968-e325-11ce-bfc1-08002be10318}, DIGCF_PRESENT only.
    guid = (_DWORD * 4).from_buffer_copy(bytes.fromhex("68e9364d25e3ce11bfc108002be10318"))
    setup.SetupDiGetClassDevsW.restype = _HANDLE
    setup.SetupDiOpenDevRegKey.restype = _HANDLE
    devices = _HANDLE(setup.SetupDiGetClassDevsW(c.byref(guid), None, None, 2))
    if devices.value in (None, _INVALID_HANDLE):
        return None
    cards = []
    try:
        for index in range(MAX_GPUS + 1):
            data = _Device()
            data.size = c.sizeof(data)
            if not setup.SetupDiEnumDeviceInfo(devices, index, c.byref(data)):
                return cards if last_error() == _NO_MORE_ITEMS else None
            if index == MAX_GPUS:
                return None  # a truncated list could pick the wrong card
            # Global driver key of this present adapter only. No historical class-key walk.
            key = _HANDLE(setup.SetupDiOpenDevRegKey(devices, c.byref(data), 1, 0, 2, _QUERY_VALUE))
            if key.value in (None, _INVALID_HANDLE):
                return None
            try:
                cards.append(_adapter(reg, key))
            finally:
                reg.RegCloseKey(key)
    finally:
        setup.SetupDiDestroyDeviceInfoList(devices)
    return None


def _hint(reg) -> bool | None:
    families_file = Path(__file__).with_name("apu-families.json")
    info = families_file.lstat()
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        return None
    with families_file.open("rb") as stream:
        raw = stream.read(1025)
    if len(raw) > 1024:
        return None
    data = json.loads(raw.decode("utf-8"))
    if type(data) is not dict or type(data.get("schema")) is not int or data["schema"] != 1:
        return None
    names = data.get("families")
    if type(names) is not list or not names or not all(type(s) is str and s.strip() for s in names):
        return None
    key = _HANDLE()
    path = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
    if reg.RegOpenKeyExW(_HANDLE(-2147483646), path, 0, _QUERY_VALUE, c.byref(key)):  # HKLM
        return None
    try:
        cpu = _value(reg, key, "ProcessorNameString")
        if not isinstance(cpu, str):
            return None
        # Family matches suggest shared RAM. An absent match says nothing about a GPU reservation.
        return True if any(s.casefold() in cpu.casefold() for s in names) else None
    finally:
        reg.RegCloseKey(key)


def _windows() -> dict:
    ram = free = commit = disk = disk_free = cards = hint = None
    try:
        kernel = _dll("kernel32.dll")
    except _UNAVAILABLE:
        pass
    else:
        try:
            ram, free, commit = _ram(kernel)
        except _UNAVAILABLE:
            pass
        try:
            disk, disk_free = _disk(kernel)
        except _UNAVAILABLE:
            pass
    try:
        reg = _dll("advapi32.dll")
        cards = _adapters(_dll("setupapi.dll"), reg, c.get_last_error)
        if cards and all(g.vendor in ("amd", "intel") and g.total is not None for g in cards):
            hint = _hint(reg)
    except _UNAVAILABLE:
        pass
    return report(ram=ram, free=free, commit_free=commit, disk=disk, disk_free=disk_free,
                  gpus=cards, unified_hint=hint)


def _linux() -> dict:
    # Fixed kernel interface. No mount scan, swap, executable search or shell.
    fd = os.open("/proc/meminfo", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        text = os.read(fd, 16385)
    finally:
        os.close(fd)
    if len(text) > 16384:
        return report()
    values = {}
    for key in (b"MemTotal", b"MemAvailable"):
        found = re.findall(rb"^" + key + rb":[ \t]*([0-9]{1,18})[ \t]+kB[ \t]*$", text, re.MULTILINE)
        if len(found) == 1:
            values[key] = int(found[0]) * 1024
    total = values.get(b"MemTotal", 0)
    ram, free = _pair(total, values.get(b"MemAvailable", total + 1))
    return report(ram=ram, free=free)


def sample() -> dict:
    """One local snapshot on explicit request. Unavailable facts stay null."""
    if _PLATFORM == "win32":
        return _windows()
    if _PLATFORM == "linux":
        try:
            return _linux()
        except _UNAVAILABLE:
            pass
    return report()
