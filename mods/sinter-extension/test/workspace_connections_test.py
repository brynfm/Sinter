"""The same local setup list serves VS Code and terminals. No account fixtures needed."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workspace"))
import start
import connection_plan as plan


class Connections(unittest.TestCase):
    def setUp(self):
        trial = tempfile.TemporaryDirectory()
        self.addCleanup(trial.cleanup)
        self.base = Path(trial.name).resolve()
        self.home = self.base / "home"
        self.local = self.home / "AppData/Local"
        self.local.mkdir(parents=True)
        self.project = self.base / "project"
        self.project.mkdir()
        self.token = start.identity(self.project)
        self.folder = self.local / "sinter/workspace/connections"
        self.path = self.folder / (self.token + ".list")
        self.enterContext(patch.object(start.tools, "_folders", return_value=(self.home, self.home, self.home)))
        self.enterContext(patch.object(start.tools, "discover", return_value={"pi": True}))
        self.enterContext(patch.object(start.tools, "launch", side_effect=AssertionError))
        self.enterContext(patch.object(start.live, "read", side_effect=AssertionError))

    def get(self, service="github", change=None):
        return start.connections(self.project, self.token, service, change)

    def test_read_without_files_and_no_assumption_of_access(self):
        for service in ("github", "drive", "custom"):
            result = self.get(service)
            self.assertEqual(result["project"], self.token)
            self.assertEqual(result["service"], service)
            self.assertNotIn(str(self.base), json.dumps(result))
            rows = result["entries"]
            self.assertEqual([row["id"] for row in rows], list(start.LABELS))
            self.assertEqual([row["installed"] for row in rows], [True, False, False, False])
            self.assertTrue(all(row["access"] == "unknown" and not row["wanted"] for row in rows))
            self.assertTrue(all(len(row["steps"]) >= 2 and row["scope"] for row in rows))
        self.assertFalse(self.folder.exists())

    def test_selected_choices_are_per_project_per_tool_per_service_and_reversible(self):
        a = self.get()
        b = self.get(change=("pi", a["etag"]))
        self.assertTrue(b["entries"][0]["wanted"])
        self.assertNotEqual(a["etag"], b["etag"])
        self.assertFalse(self.get("drive")["entries"][0]["wanted"])
        self.assertFalse(self.get()["entries"][1]["wanted"])
        self.assertEqual(b, self.get())
        other = self.base / "elsewhere"
        other.mkdir()
        another = start.connections(other, start.identity(other), "github")
        self.assertFalse(any(r["wanted"] for r in another["entries"]))
        self.assertEqual(list(self.folder.iterdir()), [self.path])
        self.assertLess(self.path.stat().st_size, 128)
        self.assertEqual(list(self.project.iterdir()), [])
        c = self.get(change=("pi", b["etag"]))
        self.assertFalse(c["entries"][0]["wanted"])
        self.assertEqual(c, self.get())

    def test_never_adopt_stale_edited_moved_linked_or_locked_choices(self):
        token = self.get()["etag"]
        b = self.get(change=("pi", token))
        saved = self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.get(change=("pi", token))
        lock = self.path.with_suffix(".lock")
        lock.write_bytes(b"held")
        with self.assertRaises(OSError):
            self.get(change=("pi", b["etag"]))
        self.assertEqual(lock.read_bytes(), b"held")
        self.assertEqual(self.path.read_bytes(), saved)
        self.path.write_bytes(b"foreign\n")
        with self.assertRaises(ValueError):
            self.get()
        self.assertEqual(self.path.read_bytes(), b"foreign\n")
        self.path.write_bytes(saved)
        other = self.base / "another"
        other.mkdir()
        (self.folder / (start.identity(other) + ".list")).write_bytes(saved)
        with self.assertRaises(ValueError):
            start.connections(other, start.identity(other), "github")
        (self.base / "second").hardlink_to(self.path)
        with self.assertRaises(ValueError):
            self.get()

    def test_stale_folder_and_unknown_values_refused(self):
        tag = self.get()["etag"]
        for service, action in [("custom", ("xx", tag)), ("other", None), ("drive", ("pi", "../token"))]:
            with self.assertRaises(ValueError):
                self.get(service, action)
        self.assertFalse(self.folder.exists())
        self.project.rename(self.base / "moved")
        self.project.mkdir()
        with self.assertRaises(ValueError):
            self.get(change=("pi", tag))
        self.assertFalse(self.folder.exists())

    def test_failed_staging_write_leaves_no_file_behind(self):
        tag = self.get()["etag"]
        real = plan.NamedTemporaryFile

        def disk_full(*args, **kwargs):
            staging = real(*args, **kwargs)
            staging.write = Mock(side_effect=OSError(28, "No space left on device"))
            return staging

        with patch.object(plan, "NamedTemporaryFile", disk_full):
            with self.assertRaises(OSError):
                self.get(change=("pi", tag))
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual(self.get()["etag"], tag)

    def test_unbound_writes_and_implicit_changes_refused(self):
        with patch.object(Path, "cwd", return_value=self.project):
            for args in [["--toggle", "pi", "--etag", self.get()["etag"]], ["--bound", self.token, "--toggle", "pi"],
                         ["--bound", self.token, "--etag", "0"*64]]:
                with self.assertRaises(ValueError):
                    start.main(["connections", "--json", *args])
        self.assertFalse(self.folder.exists())


if __name__ == "__main__":
    unittest.main()
