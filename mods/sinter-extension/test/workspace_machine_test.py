"""Synthetic counters and terminal input only. Never sample this host."""
import ctypes
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workspace"))
import machine


class FakeWindows:
    def __init__(self, readings, memory):
        self.readings = iter(readings)
        self.memory = memory

    def GetSystemTimes(self, idle, kernel, user):
        values = next(self.readings)
        if values is None:
            return 0
        for pointer, value in zip((idle, kernel, user), values):
            ctypes.c_uint64.from_buffer(pointer._obj).value = value
        return 1

    def GlobalMemoryStatusEx(self, pointer):
        self.length = ctypes.c_uint32.from_buffer(pointer._obj).value
        if self.memory is None:
            return 0
        # MEMORYSTATUSEX starts with two DWORDs then total and available physical bytes.
        (ctypes.c_uint64 * 4).from_buffer(pointer._obj, 8)[:] = (*self.memory, 777, 444)
        return 1


class Machine(unittest.TestCase):
    def measure(self, readings, memory):
        api = FakeWindows(readings, memory)
        with patch.object(machine, "_windows", return_value=api), patch.object(machine.time, "sleep") as pause, \
             patch.object(machine.time, "time", return_value=172800.9):
            result = machine.sample()
        self.assertEqual(api.length, 64)
        if readings[0] is not None:
            pause.assert_called_once_with(0.5)
        return result

    def test_physical_ram_and_kernel_includes_idle_across_low_word_rollover(self):
        high = 2**32
        result = self.measure([(high - 5, high + 50, 100), (high + 5, high + 65, 115)],
                              ((8192 << 20) + 77, (1536 << 20) + 11))
        self.assertEqual(result, {"t": 172800, "cpu": 66.7, "freeMiB": 1536, "totalMiB": 8192})

    def test_endpoints_and_independent_failures(self):
        for idle, expected in [(0, 100.0), (100, 0.0)]:
            result = self.measure([(0, 0, 0), (idle, 100, 0)], None)
            self.assertIs(type(result["cpu"]), float)
            self.assertEqual(result["cpu"], expected)
            self.assertIsNone(result["freeMiB"])
            self.assertIsNone(result["totalMiB"])
        for second in (None, (3, 10, 2), (1, 20, 2), (9, 11, 2), (4, 9, 20)):
            with self.subTest(second=second):
                result = self.measure([(3, 10, 2), second], (1 << 20, 0))
                self.assertEqual(result, {"t": 172800, "cpu": None, "freeMiB": 0, "totalMiB": 1})
        for memory in ((0, 0), (1 << 20, (1 << 20) + 1), (2**51, 1)):
            result = self.measure([None], memory)
            self.assertEqual(result, {"t": 172800, "cpu": None, "freeMiB": None, "totalMiB": None})

    def test_api_unavailable(self):
        with patch.object(machine, "_windows", side_effect=OSError("hidden")), \
             patch.object(machine.time, "time", return_value=123):
            self.assertEqual(machine.sample(), {"t": 123, "cpu": None, "freeMiB": None, "totalMiB": None})

    def test_clock_and_permission_fail_closed(self):
        with patch.object(machine, "_windows", side_effect=OSError), patch.object(machine.time, "time", return_value=0):
            with self.assertRaises(ValueError):
                machine.sample()
        with patch.object(machine, "sample") as read, self.assertRaises(ValueError):
            machine.menu(lambda: False)
        read.assert_not_called()

    def test_refresh_only_bounded_newest_first_and_duplicate_second(self):
        samples = [dict(t=172800+i, cpu=float(i), freeMiB=i, totalMiB=20) for i in range(8)]
        samples.append(dict(t=172807, cpu=None, freeMiB=None, totalMiB=None))
        with patch.object(machine, "sample", side_effect=samples) as read, \
             patch("builtins.input", side_effect=["", "x", "R"] + ["r"] * 7 + ["Q"]), \
             patch("sys.stdout", new_callable=io.StringIO) as out:
            machine.menu(lambda: None)
        self.assertEqual(read.call_count, len(samples))
        lines = [line for line in out.getvalue().splitlines() if "UTC" in line][-6:]
        self.assertEqual([line.split()[0] for line in lines], [f"00:00:0{i}" for i in range(7, 1, -1)])
        self.assertIn("CPU unavailable", lines[0])
        self.assertIn("RAM unavailable", lines[0])
        self.assertIn("6.0%", lines[1])
        self.assertIn("6 / 20 MiB", lines[1])

    def test_clock_correction_discards_later_readings(self):
        rows = [dict(t=stamp, cpu=1, freeMiB=2, totalMiB=3) for stamp in (120, 180, 60)]
        with patch.object(machine, "sample", side_effect=rows), \
             patch("builtins.input", side_effect=["r", "r", "q"]), \
             patch("sys.stdout", new_callable=io.StringIO) as out:
            machine.menu(lambda: None)
        latest = out.getvalue().rsplit("newest first", 1)[-1]
        self.assertEqual(latest.count(" UTC"), 1)
        self.assertIn("00:01:00 UTC", latest)

    def test_revocation_before_sampling_display_and_actions(self):
        for at, key in (("entry", "q"), ("display", "q"), ("action", "r"), ("action", "q")):
            revoked = at == "entry"
            def check():
                if revoked:
                    raise ValueError("revoked")
            def sample():
                nonlocal revoked
                revoked = at == "display"
                return dict(t=1, cpu=20.0, freeMiB=1, totalMiB=2)
            def choose(prompt):
                nonlocal revoked
                revoked = True
                return key
            with self.subTest(at=at, key=key), patch.object(machine, "sample", side_effect=sample) as read, \
                 patch("builtins.input", side_effect=choose), patch("sys.stdout", new_callable=io.StringIO) as out:
                with self.assertRaises(ValueError):
                    machine.menu(check)
                self.assertEqual(read.call_count, int(at != "entry"))
                if at != "action":
                    self.assertEqual(out.getvalue(), "")


    def test_history_never_polls_and_bounds_sixty(self):
        rows = [dict(t=i, cpu=i, freeMiB=2, totalMiB=3) for i in range(1, 73)]
        with patch.object(machine, "sample", side_effect=rows) as read, \
             patch("builtins.input", side_effect=["r"] * 71 + ["h", "q"]), \
             patch("sys.stdout", new_callable=io.StringIO) as out:
            machine.menu(lambda: None)
        latest = out.getvalue().rsplit("newest first", 1)[-1]
        self.assertEqual(latest.count(" UTC"), 60)
        self.assertEqual(read.call_count, 72)

    def test_bounded_watch_stops_on_deadline_or_key(self):
        for stop in (True, False):
            now = [0.0]
            def advance(seconds):
                now[0] += seconds
            def key():
                return stop and now[0] >= 31
            with patch.object(sys, "platform", "win32"), \
                 patch.object(sys, "stdin") as stdin, patch("sys.stdout") as stdout, \
                 patch.object(machine, "sample", return_value=dict(t=1, cpu=0, freeMiB=1, totalMiB=2)) as read, \
                 patch.object(machine, "_stop_requested", side_effect=key), \
                 patch.object(machine.time, "monotonic", side_effect=lambda: now[0]), \
                 patch.object(machine.time, "sleep", side_effect=advance):
                stdin.isatty.return_value = stdout.isatty.return_value = True
                history = []
                machine._watch(lambda: None, history.append)
                self.assertEqual(len(history), 2 if stop else 39)
                self.assertEqual(read.call_count, len(history))
                self.assertLessEqual(now[0], 600)

    def test_watch_refuses_a_pipe_and_rechecks_before_display(self):
        with patch.object(sys, "platform", "win32"), \
             patch.object(sys, "stdin") as stdin, patch("sys.stdout") as stdout, \
             patch.object(machine, "sample") as read, \
             patch.object(machine, "_stop_requested", return_value=False), \
             patch.object(machine.time, "monotonic", side_effect=[0, 15]):
            stdin.isatty.return_value = False
            stdout.isatty.return_value = True
            history = []
            machine._watch(lambda: None, history.append)
            read.assert_not_called()
            stdin.isatty.return_value = True
            calls = iter([True, True, False])
            def verify():
                if not next(calls):
                    raise ValueError("untrusted")
            with self.assertRaises(ValueError):
                machine._watch(verify, history.append)
            self.assertEqual(history, [])
            read.assert_called_once()


if __name__ == "__main__":
    unittest.main()
