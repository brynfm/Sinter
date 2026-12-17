"""Fictional readers only. Also runs directly under python -I -B -S."""
import ctypes as c
import io
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
import uuid
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workspace"))
import sinter_capacity as core
import sinter_capacity_read as reader

MIB = 1 << 20
LIMIT = 1 << 40
EMPTY = dict(ramMiB=None, freeMiB=None, commitFreeMiB=None, diskMiB=None, diskFreeMiB=None,
             memory="unknown", capacityMiB=None, gpus=None, fit="unmeasured")
DESC = "DriverDesc"
QWORD = "HardwareInformation.qwMemorySize"
DWORD = "HardwareInformation.MemorySize"
CPU = "ProcessorNameString"
HANDLE = (1 << 33) + 8 if c.sizeof(c.c_void_p) == 8 else 8


def string(value):
    return 1, (value + "\0").encode("utf-16-le")


def adapter(name, size):
    return {DESC: string(name), QWORD: (11, (size * MIB).to_bytes(8, "little"))}


class Windows:
    """Device, kernel and bounded registry calls. No Win32 runtime required."""
    def __init__(self, rows=()):
        self.rows = rows
        self.cpu = string("fictional CPU")
        self.folder = "Z:\\SyntheticOS"
        self.drive = 3
        self.memory = (32 * MIB, 7 * MIB, 80 * MIB, 49 * MIB)
        self.disk = (500 * MIB, 0)
        self.closed = []
        self.queries = []
        self.last_error = 259
        self.SetupDiGetClassDevsW = Mock(side_effect=self.present)
        self.SetupDiOpenDevRegKey = Mock(side_effect=self.driver)
        self.SetupDiDestroyDeviceInfoList = Mock(return_value=1)

    def GlobalMemoryStatusEx(self, info):
        assert info._obj.length == 64
        if not self.memory:
            return 0
        (c.c_uint64 * 4).from_buffer(info._obj, 8)[:] = self.memory
        return 1

    def GetSystemWindowsDirectoryW(self, dest, length):
        if len(self.folder) < length:
            dest.value = self.folder
        return len(self.folder)

    def GetDriveTypeW(self, root):
        assert root == "Z:\\"
        return self.drive

    def GetDiskFreeSpaceExW(self, root, available, total, unused):
        assert self.drive == 3 and root == "Z:\\" and unused is None
        total._obj.value, available._obj.value = self.disk
        return 1

    def present(self, guid, enum, hwnd, flags):
        self.display_guid = bytes(guid._obj)
        assert (enum, hwnd, flags) == (None, None, 2)
        return HANDLE

    def SetupDiEnumDeviceInfo(self, devices, index, ptr):
        assert devices.value == HANDLE and ptr._obj.size == 24 + c.sizeof(c.c_void_p)
        assert index <= 16
        ptr._obj.instance = index
        return int(index < len(self.rows))

    def driver(self, devices, ptr, scope, profile, kind, rights):
        assert devices.value == HANDLE and (scope, profile, kind, rights) == (1, 0, 2, 1)
        return HANDLE + 1 + ptr._obj.instance

    def RegOpenKeyExW(self, hive, path, options, rights, key):
        assert hive.value == c.c_void_p(-2147483646).value
        assert path == r"HARDWARE\DESCRIPTION\System\CentralProcessor\0" and (options, rights) == (0, 1)
        key._obj.value = HANDLE + 100
        return 0

    def RegQueryValueExW(self, key, name, reserved, kind, buf, size):
        self.queries.append(name)
        assert reserved is None and size._obj.value == len(buf) <= 1024
        if key.value == HANDLE + 100:
            assert name == CPU
            value = self.cpu
        else:
            assert name in (DESC, QWORD, DWORD)
            value = self.rows[key.value - HANDLE - 1].get(name)
        if value is None:
            return 2
        kind._obj.value, data = value
        size._obj.value = len(data)
        if len(data) > len(buf):
            return 234
        buf[:len(data)] = data
        return 0

    def RegCloseKey(self, key):
        self.closed.append(key.value)
        return 0

    def sample(self):
        calls = []

        def dll(name, **kwargs):
            assert kwargs == {"winmode": 0x800, "use_last_error": True}
            calls.append(name)
            return self

        with patch.object(reader, "_PLATFORM", "win32"), patch.object(reader.c, "WinDLL", dll, create=True), \
             patch.object(reader.c, "get_last_error", lambda: self.last_error, create=True), \
             patch.object(reader, "_linux", side_effect=AssertionError):
            result = reader.sample()
        assert calls == ["kernel32.dll", "advapi32.dll", "setupapi.dll"]
        return result


class Contract(unittest.TestCase):
    def test_exact_shape_and_ceiling(self):
        self.assertEqual(core.report(), EMPTY)
        self.assertEqual(core.report(ram=LIMIT, free=0, disk=LIMIT, disk_free=LIMIT, commit_free=LIMIT,
                                     gpus=[core.Gpu("nvidia", LIMIT, 0)]),
                         dict(EMPTY, ramMiB=LIMIT, freeMiB=0, diskMiB=LIMIT, diskFreeMiB=LIMIT, commitFreeMiB=LIMIT,
                              memory="dedicated", capacityMiB=LIMIT,
                              gpus=[dict(vendor="nvidia", totalMiB=LIMIT, freeMiB=0)]))

    def test_invalid_fields_never_escape(self):
        for bad in (-1, True, 1.5, float("nan"), float("inf"), "hidden", {}, LIMIT + 1):
            self.assertEqual(core.report(ram=bad, free=0, disk=bad, disk_free=0, commit_free=bad), EMPTY)
            self.assertEqual(core.report(gpus=[core.Gpu("nvidia", bad, bad)]),
                             dict(EMPTY, gpus=[dict(vendor="nvidia", totalMiB=None, freeMiB=None)]))
        for bad in (["hidden"], [core.Gpu("hidden")], [core.Gpu("nvidia", 10)] * 17, "hidden"):
            self.assertEqual(core.report(gpus=bad), EMPTY)
        self.assertEqual(core.report(ram=0, free=0, disk=0, disk_free=0), EMPTY)
        self.assertEqual(core.report(ram=1, free=2, disk=1, disk_free=2, commit_free=0),
                         dict(EMPTY, ramMiB=1, diskMiB=1, commitFreeMiB=0))
        self.assertEqual(core.report(gpus=[core.Gpu("intel", 512, 513)])["gpus"][0]["freeMiB"], None)

    def test_no_unearned_capacity(self):
        for cards, hint in [([], True), ([core.Gpu("other", 8192)], False), ([core.Gpu("amd", 4096)], True),
                            ([core.Gpu("intel", 4096)], None), ([core.Gpu("nvidia")], True),
                            ([core.Gpu("amd", 512)], False)]:
            data = core.report(ram=30000, gpus=cards, unified_hint=hint)
            self.assertEqual((data["memory"], data["capacityMiB"]), ("unknown", None))
        data = core.report(gpus=[core.Gpu("apple", 1)], unified_hint=True)
        self.assertEqual(data["memory"], "unknown")


class WindowsCases(unittest.TestCase):
    def test_present_devices_use_display_class_guid(self):
        machine = Windows()
        machine.sample()
        expected = uuid.UUID("4d36e968-e325-11ce-bfc1-08002be10318").bytes_le
        self.assertEqual(machine.display_guid, expected)

    def test_present_only_and_no_identity(self):
        machine = Windows([adapter("NVIDIA hidden", 12288), adapter("NVIDIA second", 24576)])
        machine.stale = adapter("NVIDIA stale", 64000)
        data = machine.sample()
        self.assertEqual(data, dict(EMPTY, ramMiB=32, freeMiB=7, commitFreeMiB=49, diskMiB=500, diskFreeMiB=0,
                                    memory="dedicated", capacityMiB=24576,
                                    gpus=[dict(vendor="nvidia", totalMiB=n, freeMiB=None) for n in (12288, 24576)]))
        self.assertEqual(machine.queries, [DESC, QWORD] * 2)
        self.assertEqual(machine.closed, [HANDLE + 1, HANDLE + 2])
        machine.SetupDiDestroyDeviceInfoList.assert_called_once()
        self.assertNotIn("hidden", json.dumps(data, allow_nan=False))

    def test_unified_ambiguity_and_legacy_binary(self):
        small = {DESC: string("Intel chip"), DWORD: (3, (512 * MIB).to_bytes(4, "little"))}
        for cpu in ("Core Ultra sample", "Ryzen AI example", "Snapdragon X sample"):
            machine = Windows([small])
            machine.cpu = string(cpu)
            data = machine.sample()
            self.assertEqual((data["memory"], data["capacityMiB"]), ("unified", 32))
            self.assertEqual(machine.closed, [HANDLE + 1, HANDLE + 100])
            machine.rows = [adapter("AMD example", 4096)]
            self.assertEqual(machine.sample()["memory"], "unknown")
        self.assertEqual(Windows([adapter("AMD Radeon", 4096)]).sample()["memory"], "unknown")

    def test_a_cpu_outside_the_family_list_cannot_prove_dedicated_memory(self):
        for kind in ("AMD Integrated Graphics", "Intel onboard graphics"):
            machine = Windows([adapter(kind, 8192)])
            machine.cpu = string("Fictional APU outside family list")
            data = machine.sample()
            self.assertEqual((data["memory"], data["capacityMiB"]), ("unknown", None))
            self.assertEqual(data["gpus"][0]["totalMiB"], 8192)
            self.assertNotIn("Fictional", json.dumps(data))

    def test_unusable_registry_fields(self):
        for bad in [(11, b"x"), (3, b"\xff" * 8), (4, (8 * MIB).to_bytes(8, "little")), string("unknown")]:
            card = {DESC: string("NVIDIA"), QWORD: bad, DWORD: (4, b"\xff" * 4)}
            self.assertIsNone(Windows([card]).sample()["capacityMiB"])
        machine = Windows([{DESC: string("x" * 1024), QWORD: (3, (8 * MIB).to_bytes(8, "little"))}])
        self.assertEqual(machine.sample()["gpus"], [dict(vendor="other", totalMiB=8, freeMiB=None)])

    def test_failed_or_truncated_device_list(self):
        self.assertEqual(Windows().sample()["gpus"], [])
        self.assertEqual(len(Windows([adapter("NVIDIA", 16)] * 16).sample()["gpus"]), 16)
        many = Windows([adapter("NVIDIA", 16)] * 17)
        self.assertIsNone(many.sample()["gpus"])
        self.assertEqual(len(many.closed), 16)
        broken = Windows([adapter("NVIDIA", 16)])
        broken.last_error = 5
        self.assertIsNone(broken.sample()["gpus"])
        broken.SetupDiDestroyDeviceInfoList.assert_called_once()
        broken.SetupDiOpenDevRegKey.side_effect = lambda *args: -1
        self.assertIsNone(broken.sample()["gpus"])

    def test_missing_sources_independent_and_raw_bytes_validated(self):
        machine = Windows()
        machine.memory = (MIB, MIB + 1, 2 * MIB, 0)
        machine.disk = (MIB, MIB + 1)
        data = machine.sample()
        self.assertIsNone(data["freeMiB"])
        self.assertIsNone(data["diskFreeMiB"])
        self.assertEqual(data["commitFreeMiB"], 0)
        machine.memory = None
        machine.RegQueryValueExW = Mock(side_effect=OSError("hidden"))
        machine.rows = [adapter("NVIDIA", 8192)]
        self.assertEqual(machine.sample(), dict(EMPTY, diskMiB=1))
        self.assertEqual(machine.closed, [HANDLE + 1])

    def test_system_fixed_only(self):
        for folder, drive in [(r"\\host\share", 3), ("X" * 500, 3), ("", 3), ("Z:\\Windows", 2), ("Z:\\OS", 4)]:
            machine = Windows()
            machine.folder, machine.drive = folder, drive
            self.assertIsNone(machine.sample()["diskMiB"])

    def test_family_table_never_invents_a_hint(self):
        for content in (b"{", b"x" * 1025, b'{"schema":true,"families":["CPU"]}',
                        b'{"schema":1,"families":[""]}', b'{"schema":1,"families":"CPU"}', None):
            machine = Windows([adapter("Intel", 8192)])
            source = Mock()
            source.lstat.return_value = SimpleNamespace(st_mode=0o100444)
            if content is None:
                source.open.side_effect = OSError("hidden")
            else:
                source.open.return_value = io.BytesIO(content)
            with patch.object(reader, "Path") as path:
                path.return_value.with_name.return_value = source
                data = machine.sample()
            self.assertEqual(data["memory"], "unknown")
            self.assertEqual(data["gpus"][0]["totalMiB"], 8192)
            self.assertNotIn(CPU, machine.queries)

    def test_linked_table_not_opened(self):
        machine = Windows([adapter("Intel", 512)])
        with patch.object(reader, "Path") as path:
            table = path.return_value.with_name.return_value
            table.lstat.return_value = SimpleNamespace(st_mode=0o100444, st_file_attributes=0x400)
            self.assertEqual(machine.sample()["memory"], "unknown")
            table.open.assert_not_called()

    def test_invalid_set_handle_never_used(self):
        for handle in (None, -1):
            machine = Windows()
            machine.SetupDiGetClassDevsW.side_effect = lambda *args: handle
            self.assertIsNone(machine.sample()["gpus"])
            machine.SetupDiOpenDevRegKey.assert_not_called()
            machine.SetupDiDestroyDeviceInfoList.assert_not_called()

    def test_failure_is_local_to_one_source(self):
        machine = Windows([adapter("NVIDIA", 4096)])
        machine.GetDiskFreeSpaceExW = Mock(side_effect=PermissionError("hidden"))
        machine.memory = (LIMIT * MIB + 1, 0, 100 * MIB, 42 * MIB)
        self.assertEqual(machine.sample(), dict(EMPTY, commitFreeMiB=42, memory="dedicated", capacityMiB=4096,
                                               gpus=[dict(vendor="nvidia", totalMiB=4096, freeMiB=None)]))
        machine.GetDiskFreeSpaceExW.assert_called_once()

    def test_missing_windows(self):
        with patch.object(reader, "_PLATFORM", "win32"), patch.object(reader, "_dll", side_effect=OSError("hidden")):
            self.assertEqual(reader.sample(), EMPTY)


class Platforms(unittest.TestCase):
    def test_linux_bounded_physical_only(self):
        for payload, expected in [(b"MemTotal: 8192 kB\nMemAvailable: 4096 kB\nSwapFree: 900000 kB\n",
                                   dict(EMPTY, ramMiB=8, freeMiB=4)),
                                  (b"MemTotal: 1024 kB\nMemAvailable: 1025 kB\n", dict(EMPTY, ramMiB=1)),
                                  (b"MemTotal: 1 MB\n", EMPTY), (b"x" * 16385, EMPTY)]:
            files = SimpleNamespace(open=Mock(return_value=7), read=Mock(return_value=payload), close=Mock(),
                                    O_RDONLY=0, O_NONBLOCK=2, O_NOFOLLOW=4)
            with patch.object(reader, "_PLATFORM", "linux"), patch.object(reader, "os", files), \
                 patch.object(reader, "_windows", side_effect=AssertionError):
                self.assertEqual(reader.sample(), expected)
            files.open.assert_called_once_with("/proc/meminfo", 6)
            files.read.assert_called_once_with(7, 16385)
            files.close.assert_called_once_with(7)

    def test_linux_denied_closes_reader(self):
        files = SimpleNamespace(open=Mock(return_value=7), read=Mock(side_effect=PermissionError("hidden")),
                                close=Mock(), O_RDONLY=0, O_NONBLOCK=2, O_NOFOLLOW=4)
        with patch.object(reader, "_PLATFORM", "linux"), patch.object(reader, "os", files), \
             patch.object(reader, "_windows", side_effect=AssertionError):
            self.assertEqual(reader.sample(), EMPTY)
        files.close.assert_called_once_with(7)

    def test_unsupported_never_falls_through(self):
        with patch.object(reader, "_PLATFORM", "darwin"), patch.object(reader, "_linux", side_effect=AssertionError), \
             patch.object(reader, "_windows", side_effect=AssertionError):
            self.assertEqual(reader.sample(), EMPTY)


class Drives:
    """Fake kernel32 drive calls."""
    def __init__(self, types, sizes=None, list_ok=True):
        self.types, self.list_ok = types, list_ok
        self.sizes = sizes or {root: (500 * MIB, 100 * MIB) for root in types}

    def GetLogicalDriveStringsW(self, length, buf):
        if not self.list_ok:
            return 0
        text = "".join(root + "\0" for root in self.types) + "\0"
        buf[:len(text)] = text
        return len(text) - 1

    def GetDriveTypeW(self, root):
        return self.types[root]

    def GetDiskFreeSpaceExW(self, root, available, total, unused):
        total._obj.value, available._obj.value = self.sizes[root]
        return 1


def disks_on(platform, **seams):
    with patch.object(reader, "_PLATFORM", platform):
        patches = [patch.object(reader, name, value) for name, value in seams.items()]
        for item in patches:
            item.start()
        try:
            return reader.fixed_disks()
        finally:
            for item in patches:
                item.stop()


class FixedDisks(unittest.TestCase):
    def test_fixed_disks_windows_fixed_only(self):
        kernel = Drives({"C:\\": 3, "E:\\": 2, "Z:\\": 4})
        rows = disks_on("win32", _dll=lambda name, **kw: kernel)
        self.assertEqual([row[0] for row in rows], ["C:\\"])

    def test_fixed_disks_values_mib(self):
        kernel = Drives({"C:\\": 3}, {"C:\\": (500 * MIB + 5, 120 * MIB)})
        self.assertEqual(disks_on("win32", _dll=lambda name, **kw: kernel), [("C:\\", 500, 120)])

    def test_fixed_disks_unreadable_none(self):
        kernel = Drives({"C:\\": 3}, list_ok=False)
        self.assertIsNone(disks_on("win32", _dll=lambda name, **kw: kernel))
        self.assertIsNone(disks_on("win32", _dll=Mock(side_effect=OSError("hidden"))))
        self.assertIsNone(disks_on("linux", _read_mounts=Mock(side_effect=OSError("hidden"))))
        self.assertIsNone(disks_on("plan9"))

    def test_report_fields_unchanged(self):
        self.assertEqual(set(core.report()), set(EMPTY))
        self.assertEqual(core.report(), EMPTY)

    def test_fixed_disks_skips_network_mounts(self):
        mounts = "/dev/sda1 / ext4 rw 0 0\nserver:/x /mnt/share nfs4 rw 0 0\n//h/s /media/smb cifs rw 0 0\n"
        asked = []

        def statvfs(path):
            asked.append(path)
            if path != "/":
                raise AssertionError("network or unlisted path statted: " + path)
            return SimpleNamespace(f_blocks=1000, f_bavail=250, f_frsize=MIB)

        listing = {"/mnt": ["share"], "/media": ["smb"]}
        rows = disks_on("linux", _read_mounts=lambda: mounts, _statvfs=statvfs, _home=lambda: "/",
                        _listdir=lambda path: listing[path])
        self.assertEqual(rows, [("/", 1000, 250)])
        self.assertEqual(asked, ["/"])

    def test_fixed_disks_linux_real_local_mounts_only(self):
        mounts = ("/dev/sda1 / ext4 rw 0 0\n/dev/sdb1 /mnt/data ext4 rw 0 0\ntmpfs /mnt/wsl tmpfs rw 0 0\n"
                  "overlay /mnt/layer overlay rw 0 0\nrc: /mnt/cloud fuse.rclone rw 0 0\n"
                  "systemd-1 /mnt/auto autofs rw 0 0\nhost /mnt/ceph ceph rw 0 0\n/dev/sdc1 /media/me/usb\\040disk ext4 rw 0 0\n")
        asked = []

        def statvfs(path):
            asked.append(path)
            return SimpleNamespace(f_blocks=1000, f_bavail=250, f_frsize=MIB)

        listing = {"/mnt": ["data", "wsl", "layer", "cloud", "auto", "ceph", "plain"], "/media": ["me"]}
        rows = disks_on("linux", _read_mounts=lambda: mounts, _statvfs=statvfs, _home=lambda: "/home/me",
                        _listdir=lambda path: listing[path])  # /mnt/plain, /media/me, /home/me: not mount points
        self.assertEqual([row[0] for row in rows], ["/", "/mnt/data"])
        self.assertEqual(asked, ["/", "/mnt/data"])

    def test_fixed_disks_linux_truncated_mount_table_unreadable(self):
        from unittest.mock import mock_open
        big = "x" * ((1 << 20) + 1)
        with patch.object(reader, "open", mock_open(read_data=big), create=True):
            self.assertIsNone(disks_on("linux", _statvfs=Mock(side_effect=AssertionError("statted"))))

    def test_fixed_disks_macos_local_only(self):
        def statvfs(path):
            return SimpleNamespace(f_blocks=10, f_bavail=5, f_frsize=MIB)

        mounts = ("/dev/disk3s1s1 on / (apfs, sealed, local, read-only, journaled)\n"
                  "/dev/disk5s1 on /Volumes/My Data (apfs, local, nodev, nosuid, journaled, noowners)\n"
                  "//u@nas/share on /Volumes/Net (smbfs, nodev, nosuid, mounted by u)\n"
                  "/dev/disk3s4@snap on /Volumes/com.apple.TimeMachine.localsnapshots/Backups.backupdb/m/x/Data "
                  "(apfs, local, read-only, journaled, nobrowse)\n"
                  "map auto_home on /System/Volumes/Data/home (autofs, automounted, nobrowse)\n")
        rows = disks_on("darwin", _mac_mounts=lambda: mounts, _statvfs=statvfs)
        self.assertEqual([row[0] for row in rows], ["/", "/Volumes/My Data"])

    def test_fixed_disks_macos_mount_timeout_unreadable(self):
        # a hung mount listing marks disks unknown; it never escapes as a crash
        hung = Mock(side_effect=reader.subprocess.TimeoutExpired(["/sbin/mount"], 5))
        with patch.object(reader.subprocess, "run", hung):
            self.assertIsNone(disks_on("darwin", _statvfs=Mock(side_effect=AssertionError("statted"))))


if __name__ == "__main__":
    unittest.main()
