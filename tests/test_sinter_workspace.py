"""Only temporary project and installation roots. No settings, account or agent reads."""
import importlib.util
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("test_setup_workspace", HERE / "scripts/sinter_workspace.py")
setup = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(setup)


def core_drift():
    """Files under SOURCE versus FILES entries sourced there: (on disk but unlisted, listed but absent)."""
    present = set()
    # Deliberately stricter than install.packed_files: any file here must be listed, even one the pack would skip.
    for path in setup.SOURCE.rglob("*"):
        relative = path.relative_to(setup.SOURCE)
        if path.is_file() and not any(part.startswith(".") or part == "__pycache__" for part in relative.parts):
            present.add(relative.as_posix())
    listed = {name for name in setup.FILES if setup.source_for(name) == setup.SOURCE / name}
    return sorted(present - listed), sorted(listed - present)


class CoreFileList(unittest.TestCase):
    """FILES is the one core file list: the extension packs the folder, Zed copies FILES."""

    def assert_no_drift(self):
        unlisted, absent = core_drift()
        if unlisted or absent:
            self.fail(f"Workspace core and FILES differ. In the folder but not in FILES: {unlisted}; "
                      f"in FILES but not in the folder: {absent}. "
                      "Add it to FILES in scripts/sinter_workspace.py (or remove the stale name).")

    def test_every_core_file_in_the_folder_is_in_files_and_back(self):
        self.assert_no_drift()

    def test_the_check_names_an_unlisted_and_a_missing_file(self):
        with TemporaryDirectory(dir=Path(__file__).resolve().parent) as trial:
            copy = Path(trial) / "workspace"
            for name in setup.FILES:
                if name not in setup.STARTERS:
                    (copy / name).parent.mkdir(parents=True, exist_ok=True)
                    (copy / name).write_bytes(b"")
            (copy / "new_core.py").write_bytes(b"")
            (copy / "machine.py").unlink()
            (copy / "__pycache__").mkdir()
            (copy / "__pycache__/start.cpython-313.pyc").write_bytes(b"")
            (copy / ".DS_Store").write_bytes(b"")
            with patch.object(setup, "SOURCE", copy):
                self.assertEqual(core_drift(), (["new_core.py"], ["machine.py"]))
                with self.assertRaisesRegex(AssertionError, "new_core.py.*machine.py.*Add it to FILES"):
                    self.assert_no_drift()


@unittest.skipUnless(os.name == "nt", "Windows local tasks")
class Installer(unittest.TestCase):
    def setUp(self):
        trial = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(trial.cleanup)
        root = Path(trial.name)
        self.project = root / "My project"
        self.project.mkdir()
        (self.project / ".git").mkdir()
        self.install = root / "Local"
        self.install.mkdir()
        self.shell = root / "powershell.exe"
        self.shell.write_bytes(b"placeholder")
        self.tasks = self.project / ".zed/tasks.json"

    def run_setup(self, mode):
        return setup.configure(self.project, self.install, self.shell, mode)

    def test_no_changes_until_apply_and_project_bound_install_is_idempotent(self):
        before = self.run_setup("plan")
        self.assertFalse(self.tasks.parent.exists())
        self.assertFalse(list(self.install.iterdir()))
        with self.assertRaises((OSError, ValueError)):
            self.run_setup("verify")
        active = self.run_setup("apply")
        self.assertEqual(active, before)
        self.assertEqual(active, self.run_setup("verify"))
        self.assertTrue(active.is_relative_to(self.install))
        self.assertEqual(active.read_bytes(), (setup.SOURCE / "start.py").read_bytes())
        rows = json.loads(self.tasks.read_bytes())
        self.assertEqual(len(rows), 12)
        self.assertTrue(all(str(active) in row['command'] and row['save']=='none' for row in rows))
        self.assertTrue(all(row['cwd']=='$ZED_WORKTREE_ROOT' for row in rows))
        mark = self.tasks.stat().st_mtime_ns
        self.assertEqual(active, self.run_setup("apply"))
        self.assertEqual(mark, self.tasks.stat().st_mtime_ns)
        other = self.project.parent / "Elsewhere"
        other.mkdir()
        self.assertNotEqual(setup.binding(other), setup.binding(self.project))

    def test_does_not_modify_alien_tasks_or_install_over_a_mismatch(self):
        self.tasks.parent.mkdir()
        self.tasks.write_bytes(b" // user's own tasks\n[]")
        with self.assertRaises((OSError, ValueError)):
            self.run_setup("apply")
        self.assertEqual(self.tasks.read_bytes(), b" // user's own tasks\n[]")
        self.assertFalse(list(self.install.iterdir()))

    def test_altered_runtime_is_unavailable_and_never_repaired_in_place(self):
        active = self.run_setup("apply")
        (active.parent / "tools.py").write_bytes(b"edited")
        for mode in ("apply", "verify"):
            with self.assertRaises((OSError, ValueError)):
                self.run_setup(mode)
        self.assertEqual((active.parent / "tools.py").read_bytes(), b"edited")

    def test_requires_exact_project_and_local_separate_installation(self):
        with self.assertRaises((OSError, ValueError)):
            setup.configure(self.project.parent, self.install, self.shell, "apply")
        with self.assertRaises((OSError, ValueError)):
            setup.configure(self.project, self.project, self.shell, "apply")
        self.assertFalse(self.tasks.exists())
        self.assertFalse(list(self.install.iterdir()))

    def test_exact_generated_upgrade_and_conflicting_local_edit(self):
        with patch.object(setup, "FILES", setup.LEGACY):
            prior = self.run_setup("apply")
        previous = self.tasks.read_bytes()
        with self.assertRaises(ValueError):
            self.run_setup("apply")
        with self.assertRaises(ValueError):
            self.run_setup("verify")
        def upgrade(mode):
            return setup.configure(self.project, self.install, self.shell, mode, upgrade=True)
        candidate = upgrade("plan")
        self.assertNotEqual(candidate, prior)
        self.assertEqual(self.tasks.read_bytes(), previous)
        self.tasks.write_bytes(previous + b" ")
        with self.assertRaises(ValueError):
            upgrade("apply")
        self.assertEqual(self.tasks.read_bytes(), previous + b" ")
        self.tasks.write_bytes(previous)
        self.assertEqual(upgrade("apply"), candidate)
        self.assertEqual(self.run_setup("verify"), candidate)
        self.assertTrue(prior.is_file())
        self.assertNotEqual(self.tasks.read_bytes(), previous)
        backups = list((self.install / "sinter/workspace/recovery").glob("*.json"))
        self.assertEqual([p.read_bytes() for p in backups], [previous])

    def test_accepts_a_verified_intermediate_database_runtime(self):
        with patch.object(setup, "FILES", setup.WITH_DATABASE):
            prior = self.run_setup("apply")
        current = setup.configure(self.project, self.install, self.shell, "apply", upgrade=True)
        self.assertNotEqual(prior, current)
        self.assertEqual(current, self.run_setup("verify"))

    def test_upgrades_a_verified_connections_runtime_and_keeps_its_recovery_data(self):
        with patch.object(setup, "FILES", setup.WITH_CONNECTIONS):
            prior = self.run_setup("apply")
        before = self.tasks.read_bytes()
        self.assertFalse((prior.parent / "machine.py").exists())
        current = setup.configure(self.project, self.install, self.shell, "apply", upgrade=True)
        self.assertNotEqual(prior, current)
        self.assertTrue((current.parent / "machine.py").is_file())
        self.assertEqual(current, self.run_setup("verify"))
        self.assertTrue(prior.is_file())
        backups = list((self.install / "sinter/workspace/recovery").glob("*.json"))
        self.assertEqual([p.read_bytes() for p in backups], [before])

    def test_verified_machine_runtime_upgrades_with_recovery_and_no_extra_tasks(self):
        with patch.object(setup, "FILES", setup.WITH_MACHINE):
            prior = self.run_setup("apply")
        before = self.tasks.read_bytes()
        current = setup.configure(self.project, self.install, self.shell, "apply", upgrade=True)
        self.assertNotEqual(prior, current)
        self.assertEqual(current, self.run_setup("verify"))
        self.assertEqual(len(json.loads(self.tasks.read_bytes())), 12)
        self.assertFalse((prior.parent / "sinter_capacity.py").exists())
        for name in ("sinter_capacity.py", "sinter_capacity_read.py", "sinter_capacity_report.py", "apu-families.json"):
            self.assertEqual((current.parent / name).read_bytes(), (setup.SOURCE / name).read_bytes())
        backups = list((self.install / "sinter/workspace/recovery").glob("*.json"))
        self.assertEqual([p.read_bytes() for p in backups], [before])

    def test_upgrades_the_hardware_runtime_with_one_copy_of_the_starter_catalog(self):
        with patch.object(setup, "FILES", setup.WITH_CAPACITY):
            prior = self.run_setup("apply")
        before = self.tasks.read_bytes()
        entry = setup.configure(self.project, self.install, self.shell, "apply", upgrade=True)
        self.assertEqual(self.run_setup("verify"), entry)
        self.assertNotEqual(entry, prior)
        self.assertNotEqual(before, self.tasks.read_bytes())
        self.assertEqual(len(json.loads(self.tasks.read_bytes())), 12)
        self.assertFalse((prior.parent / "starters").exists())
        for name, source in setup.STARTERS.items():
            self.assertEqual((entry.parent / name).read_bytes(), source.read_bytes())
        self.assertTrue((entry.parent / "starter_menu.py").is_file())
        unexpected = entry.parent / "starters/stacks/extra.py"
        unexpected.write_bytes(b"example")
        with self.assertRaises((ValueError, OSError)):
            self.run_setup("verify")
        self.assertEqual(unexpected.read_bytes(), b"example")

    def test_apply_writes_exactly_files_and_verify_rejects_a_missing_or_extra_file(self):
        folder = self.run_setup("apply").parent
        written = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
        self.assertEqual(written, set(setup.FILES))
        for name in setup.FILES:
            self.assertEqual((folder / name).read_bytes(), setup.source_for(name).read_bytes())
        extra = folder / "extra.py"
        extra.write_bytes(b"example")
        with self.assertRaises((ValueError, OSError)):
            self.run_setup("verify")
        extra.unlink()
        self.run_setup("verify")
        missing = folder / "board_viewer/view.py"
        missing.unlink()
        for mode in ("apply", "verify"):
            with self.assertRaises((ValueError, OSError)):
                self.run_setup(mode)
        self.assertFalse(missing.exists())

    def test_edited_previous_runtime_cannot_authorize_an_upgrade(self):
        with patch.object(setup, "FILES", setup.LEGACY):
            prior = self.run_setup("apply")
        before = self.tasks.read_bytes()
        prior.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            setup.configure(self.project, self.install, self.shell, "apply", upgrade=True)
        self.assertEqual(before, self.tasks.read_bytes())

    def test_link_is_separate_from_an_install_and_refuses_a_changed_database(self):
        token = setup.binding(self.project)
        path = self.install / "sinter/workspace/links" / (token + ".sha256")
        self.run_setup("apply")
        self.assertFalse(path.exists())
        original = setup.binding
        def linked(mode):
            return setup.configure(self.project, self.install, self.shell, mode, link=True)
        with self.assertRaises(ValueError):
            linked("apply")
        self.assertFalse(path.exists())
        for digit in ("a", "b"):
            def inspect(p, database=False, *, expected=None):
                if not database:
                    return original(p)
                if digit == "b":
                    self.assertEqual(expected, "a" * 64)
                    raise ValueError
                return digit * 64
            with patch.object(setup, "binding", side_effect=inspect):
                if digit == "a":
                    linked("plan")
                    self.assertFalse(path.exists())
                    linked("apply")
                    linked("verify")
                else:
                    for mode in ("apply", "verify"):
                        with self.assertRaises(ValueError):
                            linked(mode)
                self.assertEqual(path.read_bytes(), b"a" * 64)


if __name__ == "__main__":
    unittest.main()
