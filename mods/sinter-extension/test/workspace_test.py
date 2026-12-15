"""Isolated project and interactive command boundaries, never a live model or board."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
RUNTIME = HERE.parent / "workspace"
START = RUNTIME / "start.py"
SAMPLE = {"projectName": "Hillside", "generatedAt": "2026-12-12T08:00:00Z",
          "sessions": [{"name": "Studio", "id": "studio"}], "askSummary": {"open": 0}}


class TestWorkspace(unittest.TestCase):
    def setUp(self):
        local = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(local.cleanup)
        self.root = Path(local.name) / "Two spaces & (third)"
        self.root.mkdir()

    def call(self, *args, status=0, cwd=None, error=None):
        p = subprocess.run([sys.executable, "-I", "-B", "-S", str(START), *args], cwd=cwd or self.root,
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
        self.assertEqual(p.returncode, status, p.stderr.decode("utf8", "replace")[:140])
        if status:
            self.assertNotIn(b"Traceback", p.stderr)
            self.assertNotIn(b"Two spaces", p.stderr)
            self.assertFalse(p.stdout)
            if error is not None:
                self.assertIn(error, p.stderr.decode("utf8", "replace"))
        else:
            self.assertFalse(p.stderr)
        return p.stdout

    def publish(self, **updates):
        target = self.root / ".claude/session-roles/dashboard/board-data.js"
        target.parent.mkdir(parents=True, exist_ok=True)
        envelope = {"board": {**SAMPLE, "project": str(self.root), **updates}, "error": None,
                    "unrelated": "omit-this"}
        target.write_text("window.__BOARD__ = " + json.dumps(envelope) + ";\n", encoding="utf8")
        return target

    def test_no_board_still_lists_available_harnesses_and_no_content_from_cwd(self):
        (self.root / "tools.py").write_text("raise SystemExit(9)")
        (self.root / "sitecustomize.py").write_text("raise SystemExit(9)")
        r = json.loads(self.call("status"))
        self.assertEqual(r["version"], 1)
        self.assertRegex(r["project"], r"^[a-f0-9]{64}$")
        self.assertEqual(set(r["tools"]), {"pi", "claude", "codex", "agy"})
        self.assertTrue(all(type(b) is bool for b in r["tools"].values()))
        self.assertTrue(set(r["resume"]) <= {k for k, v in r["tools"].items() if v})
        self.assertEqual(r["board"], None)
        self.assertEqual(set(self.root.iterdir()), {self.root / "tools.py", self.root / "sitecustomize.py"})

    def test_live_published_sessions_and_job_links_but_no_commands(self):
        target = self.publish(jobs=[dict(id=8, title="Render task", owner={"id": "studio", "name": "Studio"},
                                         stage="build", current=True, closedAt=None)])
        original = target.read_bytes()
        result = self.call("status")
        self.assertNotIn(b"omit-this", result)
        r = json.loads(result)
        self.assertEqual(r["board"]["sessions"][0]["title"], "Studio")
        self.assertEqual(r["board"]["jobOwners"]["j8"], r["board"]["sessions"][0]["key"])
        self.assertIn(b"Render task", self.call("board", "--view", "jobs", "--bound", r["project"]))
        self.assertEqual(original, target.read_bytes())
        self.publish(project=str(self.root.parent))
        self.assertIsNone(json.loads(self.call("status"))["board"])
        self.call("board", status=2)

    def test_project_scope_mismatch_never_falls_back_to_a_parent_or_another_folder(self):
        self.publish()
        token = json.loads(self.call("status"))["project"]
        child = self.root / "other"
        child.mkdir()
        other = json.loads(self.call("status", cwd=child))
        self.assertNotEqual(other["project"], token)
        self.assertIsNone(other["board"])
        for op in (["board"], ["status"], ["launch", "pi"], ["menu"], ["capacity"]):
            self.call(*op, "--bound", token, cwd=child, status=2)
        self.call("status", "--bound", "", status=2)
        self.call("status", "--bound", "x" * 64, status=2)

    def test_never_takes_session_id_prompt_untrusted_executable_or_redirected_start(self):
        # The parser itself refuses these, before any folder, binding or terminal check.
        forged = (["capacity", "--path", ".."], ["launch", "pi", "forged"], ["launch", "pi", "--prompt", "something"],
                  ["launch", "codex", "--resume", "last"], ["launch", "../agent"], ["launch", "cmd"],
                  ["launch", "claude", "--res"], ["board", "--project", ".."])
        for args in forged:
            with self.subTest(args=args):
                self.call(*args, status=2, error="Invalid workspace command")

    def test_well_formed_commands_without_a_binding_or_terminal_are_refused_after_parsing(self):
        # capacity needs --bound; launch and menu need a terminal (stdin here is not one).
        for args in (["capacity"], ["launch", "pi"], ["menu"]):
            with self.subTest(args=args):
                self.call(*args, status=2, error="Sinter could not verify this folder or action")

    def test_interactive_launch_rechecks_binding_and_keeps_caller_arguments_fixed(self):
        spec = importlib.util.spec_from_file_location("sinter_workspace_test", START)
        runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner)
        token = runner.identity(self.root)
        with patch.object(runner, "interactive", return_value=True), \
             patch.object(runner.tools, "discover", return_value={"pi": True}), \
             patch.object(runner.tools, "launch", return_value=17) as launch:
            self.assertEqual(runner.start("pi", False, self.root, token), 17)
            launch.assert_called_once_with("pi", False, self.root)
            launch.reset_mock()
            for args in [("pi", False, self.root, "0" * 64), ("unknown", False, self.root, token),
                         ("claude", False, self.root, token)]:
                with self.assertRaises(ValueError):
                    runner.start(*args)
            launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
