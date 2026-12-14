"""Only isolated source and zipapp invocations against synthetic fixtures."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipapp
from zipfile import ZipFile, ZIP_STORED

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[2] / "docs/terminal-board"  # developer packaging tool; absent in a published clone
if not (TOOLS / "make_archive.py").is_file():
    raise unittest.SkipTest("docs/terminal-board is not in this checkout")
sys.path[:0] = [str(HERE), str(TOOLS), str(HERE.parent / "workspace")]
import make_archive
from board_cli_test import publish, saved


ROOT = TOOLS


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        fixture = TemporaryDirectory(dir=ROOT)
        self.addCleanup(fixture.cleanup)
        self.folder = Path(fixture.name)
        self.empty = self.folder / "empty"
        self.empty.mkdir()
        self.archive = self.folder / "sinter-board.pyz"
        make_archive.write_archive(str(self.folder))

    def test_exact_members_and_bytes(self):
        shipped = HERE.parent / "workspace"
        # The portable reader handles published snapshots only. The database
        # adapter belongs to the separately linked local workspace.
        expected = {"__main__.py"} | {f"board_viewer/{p.name}" for p in (shipped / "board_viewer").glob("*.py")
                                     if p.name != "live.py"}
        self.assertIsNone(zipapp.get_interpreter(str(self.archive)))
        with ZipFile(self.archive) as app:
            self.assertEqual(app.namelist(), sorted(expected))
            self.assertIsNone(app.testzip())
            for entry in app.infolist():
                source = ROOT if entry.filename == "__main__.py" else shipped
                self.assertEqual(app.read(entry), (source / entry.filename).read_bytes())
                self.assertEqual(entry.compress_type, ZIP_STORED)
                self.assertEqual(entry.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertEqual(entry.external_attr >> 16, 0o100644)

    def test_repeatable_bytes_from_another_directory(self):
        result = self.run_python(ROOT / "make_archive.py", str(self.empty))
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b"", b""))
        self.assertEqual((self.empty / self.archive.name).read_bytes(), self.archive.read_bytes())

    def test_destination_required_no_overwrite_or_traversal(self):
        before = self.archive.stat()
        self.assertNotEqual(self.run_python(ROOT / "make_archive.py").returncode, 0)
        for folder in (self.folder, self.folder / "missing", self.empty / ".." / "empty", ""):
            with self.subTest(folder=folder), self.assertRaises((ValueError, OSError)):
                make_archive.write_archive(str(folder))
        self.assertEqual(self.archive.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertEqual(list(self.empty.iterdir()), [])

    def test_unc_syntax_rejected_before_lookup(self):
        with patch.object(make_archive, "check_path", side_effect=AssertionError):
            for prefix in ("//", "\\\\", "/\\", "\\/"):
                with self.assertRaises(ValueError):
                    make_archive.write_archive(prefix + "example.invalid/share")

    def test_refuse_linked_file(self):
        alias = self.empty / self.archive.name
        alias.hardlink_to(self.archive)
        with self.assertRaises(OSError):
            make_archive.write_archive(str(self.empty))
        with self.assertRaises(ValueError):
            make_archive.check_path(alias, directory=False)

    @unittest.skipUnless(os.name == "posix", "POSIX fixture")
    def test_refuse_linked_folder(self):
        link = self.folder / "alias"
        link.symlink_to(self.empty, target_is_directory=True)
        with self.assertRaises(ValueError):
            make_archive.write_archive(str(link))
        self.assertEqual(list(self.empty.iterdir()), [])

    def run_python(self, program, *args):
        return subprocess.run([sys.executable, "-I", "-B", str(program), *args],
                              cwd=self.empty, stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=10, check=False)

    def compare(self, *args, status=0):
        original = self.run_python(ROOT, *args)
        packaged = self.run_python(self.archive, *args)
        for result in (original, packaged):
            self.assertEqual(result.returncode, status)
            self.assertFalse(result.stdout if status else result.stderr)
        self.assertEqual((original.stdout, original.stderr), (packaged.stdout, packaged.stderr))
        self.assertEqual(list(self.empty.iterdir()), [])
        return (packaged.stderr if status else packaged.stdout).decode("utf-8")

    def test_cli_equivalence(self):
        sample = json.loads(self.compare("--demo", "--json"))
        self.assertTrue(sample["demo"])
        self.assertEqual(sample["name"], "Summit Trail")
        plain = self.compare("--demo", "--plain")
        self.assertIn("Summit Trail", plain)
        self.assertNotIn("\x1b", plain)
        self.assertIn("No saved Sinter board here", self.compare("--plain", status=2))

        root = self.folder / "fictional"
        file = publish(root, saved(root, generatedAt="2026-12-12T17:20:00.1Z"))
        before = file.read_bytes()
        data = json.loads(self.compare("--project", str(root), "--json"))
        self.assertFalse(data["demo"])
        self.assertEqual(data["name"], "Ridge")
        self.assertEqual(data["sessions"][0]["detail"], "Ready.")
        self.assertEqual(file.read_bytes(), before)
        publish(root, saved(root, generatedAt="2026-12-12T17:20:00ZZ"))
        error = self.compare("--project", str(root), "--plain", status=2)
        self.assertIn("Cannot verify", error)
        self.assertNotIn(str(root), error)
