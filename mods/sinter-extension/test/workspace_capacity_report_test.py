"""Synthetic capacity, session binding and local menu. No machine probes."""
import importlib.util
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

WORKSPACE = Path(__file__).resolve().parents[1] / "workspace"
sys.path.insert(0, str(WORKSPACE))
import machine
import sinter_capacity_report as output
from sinter_capacity import Gpu, report


def example():
    return report(ram=8192, free=2560, commit_free=12288, disk=102400, disk_free=32768,
                  gpus=[Gpu("nvidia", 16384, 2048), Gpu("nvidia", 8192)])


class CapacityReport(unittest.TestCase):
    def test_one_read_per_call_and_no_combining_cards_or_physical_and_commit_memory(self):
        with patch.object(output.sinter_capacity_read, "sample", side_effect=[example(), report()]) as check:
            text = output.render()
            self.assertEqual(check.call_count, 1)
            self.assertIn("2.5 GiB available / 8.0 GiB total", text)
            self.assertIn("12.0 GiB available", text)
            self.assertIn("32.0 GiB available / 100.0 GiB total", text)
            self.assertIn("GPU 1  NVIDIA", text)
            self.assertIn("GPU 2  NVIDIA", text)
            self.assertIn("16.0 GiB on one adapter", text)
            self.assertNotIn("24.0 GiB", text)
            self.assertTrue(text.endswith("Model fit unmeasured."))
            self.assertEqual(json.loads(output.render(as_json=True)), report())
            self.assertEqual(check.call_count, 2)

    def test_unknown_is_distinct_from_empty_and_zero(self):
        with patch.object(output, "snapshot", side_effect=[report(), report(gpus=[], ram=256, free=0),
                                                          report(gpus=[Gpu("intel", 512)], ram=8192, unified_hint=True)]):
            text = output.render()
            self.assertIn("unavailable", text)
            self.assertNotIn("GiB", text)
            text = output.render()
            self.assertIn("none reported", text)
            self.assertIn("0 MiB available / 256 MiB total", text)
            self.assertIn("unified, shared", output.render())

    def test_menu_only_requests_capacity_on_c(self):
        with patch.object(machine, "sample", return_value=dict(t=1, cpu=1, freeMiB=1, totalMiB=2)) as ordinary, \
             patch.object(output, "snapshot", return_value=example()) as check, \
             patch("builtins.input", side_effect=["h", "C", "r", "q"]), \
             patch("sys.stdout", new_callable=io.StringIO) as out:
            machine.menu(lambda: True)
        self.assertEqual(ordinary.call_count, 2)
        self.assertEqual(check.call_count, 1)
        self.assertEqual(out.getvalue().count("Local capacity"), 1)

    def test_lost_trust_during_read_prevents_display(self):
        allowed = [True]

        def lose():
            allowed[0] = False
            return example()

        with patch.object(machine, "sample", return_value=dict(t=1, cpu=1, freeMiB=1, totalMiB=2)), \
             patch.object(output, "snapshot", side_effect=lose), \
             patch("builtins.input", return_value="c"), patch("sys.stdout", new_callable=io.StringIO) as out:
            with self.assertRaises(ValueError):
                machine.menu(lambda: allowed[0])
        self.assertNotIn("Local capacity", out.getvalue())

    def test_command_accepts_only_binding_and_rechecks_before_display(self):
        spec = importlib.util.spec_from_file_location("workspace_sample", WORKSPACE / "start.py")
        entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(entry)
        token = "a" * 64
        with patch.object(entry, "identity", return_value=token), \
             patch.object(output, "snapshot", return_value=example()) as check, \
             patch("sys.stdout", new_callable=io.StringIO) as out:
            with self.assertRaises(ValueError):
                entry.main(["capacity"])
            with self.assertRaises(ValueError):
                entry.main(["capacity", "--bound", "b" * 64])
            check.assert_not_called()
            with patch.object(entry, "match", side_effect=[None, ValueError()]):
                with self.assertRaises(ValueError):
                    entry.main(["capacity", "--bound", token])
            self.assertEqual(out.getvalue(), "")
            self.assertEqual(entry.main(["capacity", "--bound", token]), 0)
            self.assertEqual(json.loads(out.getvalue()), example())
            self.assertEqual(check.call_count, 2)


if __name__ == "__main__":
    unittest.main()
