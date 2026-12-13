"""Offline launcher tests. No installed harness is invoked."""

import json
import os
from pathlib import Path
import signal
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workspace"))
import tools


class WorkspaceTools(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root = base / "Team A & B"
        self.root.mkdir()
        self.home = base / "Fictional User"
        self.programs = base / "Program Files"
        self.windows = base / "Windows"
        self.windows.mkdir()
        (self.programs / "Git/bin").mkdir(parents=True)
        self.npm = self.home / "AppData/Roaming/npm/node_modules"
        self.node = self.programs / "nodejs/node.exe"
        self.claude = self.home / ".local/bin/claude.exe"
        self.agy = self.home / "AppData/Local/agy/bin/agy.exe"
        self.pi = self.npm / "@earendil-works/pi-coding-agent/dist/bundle/cli.js"
        self.codex = self.npm / "@openai/codex/bin/codex.js"
        self.native = self.npm / "@openai/codex/node_modules/@openai/codex-win32-x64"
        self.binary = self.native / "vendor/x86_64-pc-windows-msvc/bin/codex.exe"
        for path in (self.node, self.claude, self.agy, self.pi, self.codex, self.binary):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"stub")
        self.metadata(self.pi.parents[2], name="@earendil-works/pi-coding-agent",
                      bin={"pi": "dist/bundle/cli.js"})
        self.metadata(self.codex.parents[1], name="@openai/codex", bin={"codex": "bin/codex.js"},
                      optionalDependencies={"@openai/codex-win32-x64": "npm:@openai/codex@1.2.3-win32-x64"})
        self.metadata(self.native, name="@openai/codex", version="1.2.3-win32-x64",
                      os=["win32"], cpu=["x64"])
        self.stub("_folders", return_value=(self.home, self.programs, self.windows))
        self.stub("_interactive", return_value=True)
        self.popen = self.stub("subprocess.Popen")
        self.popen.return_value.wait.return_value = 7

    def stub(self, name, **kwargs):
        mock = patch("tools." + name, **kwargs)
        self.addCleanup(mock.stop)
        return mock.start()

    @staticmethod
    def metadata(folder, **fields):
        (folder / "package.json").write_text(json.dumps(fields), encoding="utf-8")

    def test_fixed_argv_for_new_and_picker_ignores_path_and_parent_identity(self):
        for name in ("claude.exe", "node.exe", "pi.cmd", "codex.ps1", "agy.exe"):
            (self.root / name).touch()
        fake = dict(PATH=str(self.root), USERPROFILE=str(self.root), APPDATA=str(self.root),
                    LOCALAPPDATA=str(self.root), NODE_OPTIONS="--require fake", SINTER_ROLE="demo",
                    CLAUDECODE="1", CODEX_THREAD_ID="fake", PI_SESSION_ID="fake", EXAMPLE_KEY="marker")
        with patch.dict(os.environ, fake):
            self.assertEqual(tools.discover(), dict(pi=True, claude=True, codex=True, agy=True))
            self.popen.assert_not_called()
            self.assertEqual(tools.RESUMABLE, frozenset({"pi", "claude", "codex"}))
            for tool, base, picker in (("pi", [self.node, self.pi], "--resume"),
                                       ("claude", [self.claude], "--resume"),
                                       ("codex", [self.node, self.codex], "resume"),
                                       ("agy", [self.agy], None)):
                for resume in (False, True) if picker else (False,):
                    self.assertEqual(tools.launch(tool, resume, self.root), 7)
                    args, options = self.popen.call_args
                    self.assertEqual(args[0], list(map(str, base)) + ([picker] if resume else []))
                    self.assertFalse(options.get("shell"))
                    self.assertEqual(options["cwd"], self.root)
                    for stream in ("stdin", "stdout", "stderr"):
                        self.assertIsNone(options.get(stream))
                    self.assertFalse(set(fake).difference({"PATH", "USERPROFILE", "APPDATA", "LOCALAPPDATA"})
                                     .intersection(options["env"]))
                    self.assertNotIn(str(self.root), options["env"]["PATH"])
                    self.assertEqual(options["env"]["USERPROFILE"], str(self.home))

    def test_child_path_contains_this_python_and_bash_without_parent_overrides(self):
        with patch.dict(os.environ, {"PATH": str(self.root), "PYTHONPATH": str(self.root),
                                     "TERM": "not-a-terminal-name", "NO_COLOR": "do-not-copy"}):
            self.assertEqual(tools.launch("claude", False, self.root), 7)
        env = self.popen.call_args.kwargs["env"]
        paths = env["PATH"].split(os.pathsep)
        self.assertEqual(paths[0], str(Path(sys.executable).resolve().parent))
        self.assertIn(str(self.programs / "Git/bin"), paths)
        self.assertNotIn(str(self.root), paths)
        self.assertNotIn("PYTHONPATH", env)
        self.assertEqual(env["PYTHONUTF8"], "1")
        self.assertEqual(env["TERM"], "xterm-256color")
        self.assertEqual(env["NO_COLOR"], "1")

    def test_interpreter_inside_project_is_refused(self):
        python = self.root / "python.exe"
        python.write_bytes(b"stub")
        with patch.object(sys, "executable", str(python)):
            self.assertNotEqual(tools.launch("claude", False, self.root), 0)
        self.popen.assert_not_called()

    def test_root_replaced_during_resolution_is_refused(self):
        resolve = tools._command

        def replace(*args):
            result = resolve(*args)
            self.root.rename(self.root.with_name("previous"))
            self.root.mkdir()
            return result

        with patch.object(tools, "_command", side_effect=replace):
            self.assertNotEqual(tools.launch("pi", False, self.root), 0)
        self.popen.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows directory sharing")
    def test_windows_holds_directory_only_through_process_creation(self):
        moved = self.root.with_name("moved")

        def spawn(*args, **kwargs):
            with self.assertRaises(PermissionError):
                self.root.rename(moved)
            return self.popen.return_value

        self.popen.side_effect = spawn
        self.assertEqual(tools.launch("claude", False, self.root), 7)
        self.root.rename(moved)

    def test_unknown_tools_invalid_roots_and_noninteractive_input_are_refused(self):
        for key, resume, root in [("agy", True, self.root), ("pi --continue", False, self.root),
                                  ("codex", "last", self.root), ("pi", 1, self.root),
                                  ("claude", False, Path(".")), ("pi", False, self.root / "absent"),
                                  ("pi", False, self.root / ".."), ("pi", False, self.pi),
                                  ("pi", False, self.home), ("claude", False, self.home.parent)]:
            self.assertNotEqual(tools.launch(key, resume, root), 0)
        with patch.object(tools, "_interactive", return_value=False):
            self.assertNotEqual(tools.launch("pi", False, self.root), 0)
        self.popen.assert_not_called()

    def test_incomplete_or_redirected_install_never_falls_back_to_shims(self):
        self.metadata(self.pi.parents[2], name="@earendil-works/pi-coding-agent",
                      bin={"pi": "../../elsewhere.js"})
        self.binary.unlink()
        self.claude.rename(self.claude.with_suffix(".cmd"))
        self.agy.rename(self.agy.with_suffix(".ps1"))
        self.assertEqual(tools.discover(), dict(pi=False, claude=False, codex=False, agy=False))
        for key in tools.discover():
            self.assertNotEqual(tools.launch(key, False, self.root), 0)
        self.popen.assert_not_called()

    def test_damaged_metadata_missing_node_and_unavailable_platform(self):
        (self.codex.parents[1] / "package.json").write_text("{", encoding="utf-8")
        self.assertEqual(tools.discover(), dict(pi=True, claude=True, codex=False, agy=True))
        self.node.unlink()
        self.assertFalse(tools.discover()["pi"])
        with patch.object(tools, "_folders", side_effect=OSError):
            self.assertEqual(tools.discover(), dict(pi=False, claude=False, codex=False, agy=False))
            self.assertNotEqual(tools.launch("claude", False, self.root), 0)
        self.popen.assert_not_called()

    def test_interrupt_handler_restored_and_spawn_failure_refused(self):
        original = signal.getsignal(signal.SIGINT)

        def wait():
            handler = signal.getsignal(signal.SIGINT)
            self.assertNotEqual(handler, original)
            handler(signal.SIGINT, None)
            return 0xC000013A

        self.popen.return_value.wait.side_effect = wait
        self.assertEqual(tools.launch("agy", False, self.root), 130)
        self.popen.return_value.kill.assert_not_called()
        self.popen.return_value.terminate.assert_not_called()
        self.assertEqual(signal.getsignal(signal.SIGINT), original)
        self.popen.side_effect = OSError("stub")
        self.assertNotEqual(tools.launch("agy", False, self.root), 0)
        self.assertEqual(signal.getsignal(signal.SIGINT), original)

    def test_refuse_before_spawn_if_parent_cannot_manage_console_interrupts(self):
        with patch.object(signal, "signal", side_effect=ValueError("not the main thread")):
            self.assertNotEqual(tools.launch("agy", False, self.root), 0)
        self.popen.assert_not_called()

    def test_inert_child_runs_in_selected_directory(self):
        # Substitute only an isolated Python check for the executable, with real process waiting.
        script = "import os,sys;sys.exit(23 if os.getcwd()==sys.argv[1] else 24)"
        with patch.object(tools, "_command", return_value=[
                sys.executable, "-I", "-B", "-S", "-c", script, str(self.root)]), \
                patch("tools.subprocess.Popen", REAL_POPEN):
            self.assertEqual(tools.launch("claude", False, self.root), 23)


REAL_POPEN = tools.subprocess.Popen

if __name__ == "__main__":
    unittest.main()
