"""Offline launcher tests. No installed harness is invoked."""

from contextlib import redirect_stderr
import io
import json
import os
from pathlib import Path
import shutil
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
        self.program_data = base / "ProgramData"
        self.program_data.mkdir()
        self.stub("_program_data", return_value=self.program_data)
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

    def test_listed_parent_settings_reach_the_child_and_nothing_else(self):
        config = self.home / "claude-config"
        config.mkdir()
        certs = self.home / "corporate.pem"
        certs.write_bytes(b"stub")
        inside = self.root / "codex-home"
        inside.mkdir()
        kept = {"HTTPS_PROXY": "http://proxy.example:8080", "NO_PROXY": "localhost,.example",
                "CLAUDE_CONFIG_DIR": str(config), "NODE_EXTRA_CA_CERTS": str(certs),
                "USERNAME": "Fictional", "PATHEXT": ".COM;.EXE"}
        dropped = {"CODEX_HOME": str(inside),            # inside the project
                   "PI_CODING_AGENT_DIR": "\\pi-agent",  # root-relative: no drive
                   "SSL_CERT_FILE": "corporate.pem",     # relative
                   "HTTP_PROXY": "http://proxy.example\n:8080",
                   "FOO_SECRET": "marker"}
        with patch.dict(os.environ, {**kept, **dropped}), redirect_stderr(io.StringIO()):
            self.assertEqual(tools.launch("claude", False, self.root), 7)
            env = self.popen.call_args.kwargs["env"]
            self.assertEqual({name: env.get(name) for name in kept}, kept)
            self.assertFalse(set(dropped).intersection(env))
            self.assertNotIn("marker", json.dumps(env))
            os.environ["HTTPS_PROXY"] = "http://" + "p" * 5000
            self.assertEqual(tools.launch("claude", False, self.root), 7)
            self.assertNotIn("HTTPS_PROXY", self.popen.call_args.kwargs["env"])
        fixed = {"SystemRoot", "WINDIR", "ComSpec", "USERPROFILE", "HOME", "ProgramFiles", "APPDATA",
                 "LOCALAPPDATA", "TMP", "TEMP", "NoDefaultCurrentDirectoryInExePath", "PATH", "PYTHONUTF8",
                 "TERM", "NO_COLOR", "COLORTERM"}
        self.assertLessEqual(set(env) - fixed, set(tools._PROXIES) | set(tools._FOLDERS) | set(tools._NAMES)
                             | {name.lower() for name in tools._PROXIES})

    def test_lower_case_proxy_reaches_the_child_once(self):
        with patch.dict(os.environ, {"https_proxy": "http://proxy.example:8080"}):
            self.assertEqual(tools.launch("pi", False, self.root), 7)
        env = self.popen.call_args.kwargs["env"]
        found = {name: value for name, value in env.items() if name.upper() == "HTTPS_PROXY"}
        name = "HTTPS_PROXY" if os.name == "nt" else "https_proxy"
        self.assertEqual(found, {name: "http://proxy.example:8080"})

    def launched_env(self, settings, tool="claude"):
        with patch.dict(os.environ, settings), redirect_stderr(io.StringIO()):
            self.assertEqual(tools.launch(tool, False, self.root), 7)
        return self.popen.call_args.kwargs["env"]

    def test_program_data_comes_from_windows_never_the_parent(self):
        inside = self.root / "data"
        inside.mkdir()
        # Relative, inside the project, or a valid folder: the parent's value is never used.
        for parent in ("ProgramData", str(inside), str(self.program_data.parent)):
            self.assertEqual(self.launched_env({"ProgramData": parent})["ProgramData"], str(self.program_data))
        for answer in (dict(return_value=inside), dict(side_effect=OSError), dict(return_value=Path("ProgramData"))):
            with patch.object(tools, "_program_data", **answer):
                self.assertNotIn("ProgramData", self.launched_env({"ProgramData": str(self.program_data)}))

    @unittest.skipUnless(os.name == "nt", "Windows drive letters")
    def test_system_drive_passes_only_as_the_windows_folder_drive(self):
        drive = self.windows.drive
        other = "Y:" if drive.upper() == "Z:" else "Z:"
        for value, expected in ((drive, drive), (drive.lower(), drive.lower()), (drive + "\\foo", None),
                                (other, None), (drive[0], None), ("\\\\server", None)):
            self.assertEqual(self.launched_env({"SystemDrive": value}).get("SystemDrive"), expected, value)

    def test_account_names_and_extensions_pass_only_their_own_shape(self):
        cases = {"PATHEXT": ((".COM;.EXE;.BAT", True), (".COM;;.EXE", False), ("COM", False),
                             (".COM;C:\\evil", False), (".EXE;", False), (".ABCDEFGHI", False)),
                 "USERNAME": (("Fictional User", True), ("..\\x", False), ("a/b", False), ("C:x", False)),
                 "COMPUTERNAME": (("DESK-01", True), ("\\\\host", False), ("a\tb", False))}
        for name, values in cases.items():
            for value, kept in values:
                self.assertEqual(self.launched_env({name: value}).get(name), value if kept else None, (name, value))

    def test_line_breaks_and_nulls_never_pass(self):
        for value in ("proxy\r:8080", "proxy\0", "proxy\u2028:8080", "proxy\u2029"):
            self.assertFalse(tools._text(value), repr(value))
        self.assertNotIn("HTTPS_PROXY", self.launched_env({"HTTPS_PROXY": "http://proxy.example\u2028:8080"}))

    def named(self, settings):
        """Launch with only these path settings set: the child env and the stderr lines."""
        with patch.dict(os.environ, settings), redirect_stderr(io.StringIO()) as shown:
            for name in set(tools._FOLDERS) - set(settings):
                os.environ.pop(name, None)
            self.assertEqual(tools.launch("claude", False, self.root), 7)
        return self.popen.call_args.kwargs["env"], shown.getvalue().splitlines()

    def test_an_unsafe_config_folder_is_named_and_its_value_never_shown(self):
        config = self.home / "claude-config"
        config.mkdir()
        env, lines = self.named({"CLAUDE_CONFIG_DIR": "fixture-secret", "CODEX_HOME": str(self.root)})
        self.assertFalse({"CLAUDE_CONFIG_DIR", "CODEX_HOME"}.intersection(env))
        self.assertEqual(lines, [name + " ignored: not a safe folder outside this project."
                                 for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME")])
        self.assertEqual(self.named({"CLAUDE_CONFIG_DIR": str(config)})[1], [])

    def test_a_config_folder_holding_the_project_is_dropped_and_named(self):
        # Project files must never load as user-level config.
        sibling = self.root.parent / "claude-config"
        sibling.mkdir()
        env, lines = self.named({"CLAUDE_CONFIG_DIR": str(self.root.parent)})
        self.assertNotIn("CLAUDE_CONFIG_DIR", env)
        self.assertEqual(lines, ["CLAUDE_CONFIG_DIR ignored: not a safe folder outside this project."])
        env, lines = self.named({"CLAUDE_CONFIG_DIR": str(sibling)})
        self.assertEqual((env["CLAUDE_CONFIG_DIR"], lines), (str(sibling), []))

    def test_an_unsafe_certificate_file_is_named(self):
        certs = self.home / "corporate.pem"
        inside = self.root / "corporate.pem"
        for path in (certs, inside):
            path.write_bytes(b"stub")
        env, lines = self.named({"NODE_EXTRA_CA_CERTS": "corporate.pem", "SSL_CERT_FILE": str(inside)})
        self.assertFalse({"NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE"}.intersection(env))
        self.assertEqual(lines, [name + " ignored: not a safe file outside this project."
                                 for name in ("NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE")])
        env, lines = self.named({"SSL_CERT_FILE": str(certs)})
        self.assertEqual((env["SSL_CERT_FILE"], lines), (str(certs), []))

    def test_odd_config_paths_are_dropped(self):
        config = self.home / "claude-config"
        config.mkdir()
        for value in ("\\\\server\\share\\config", "\\\\?\\" + str(config), "C:claude-config", str(config) + "."):
            self.assertNotIn("CLAUDE_CONFIG_DIR", self.launched_env({"CLAUDE_CONFIG_DIR": value}), value)
        self.assertEqual(self.launched_env({"CLAUDE_CONFIG_DIR": str(config)})["CLAUDE_CONFIG_DIR"], str(config))

    def test_an_unsafe_user_bin_is_left_out_and_a_system_one_refuses(self):
        real = tools._local
        for odd, code in ((self.home / ".local/bin", 7), (self.programs / "Git/bin", 126)):
            with patch.object(tools, "_local", lambda path: path != odd and real(path)):
                self.popen.reset_mock()
                self.assertEqual(tools.launch("pi", False, self.root), code)
            if code == 7:
                paths = self.popen.call_args.kwargs["env"]["PATH"].split(os.pathsep)
                self.assertNotIn(str(odd), paths)
                self.assertEqual(paths[-1], str(self.home / "AppData/Roaming/npm"))
            else:
                self.popen.assert_not_called()

    def test_a_native_claude_wins_over_its_npm_package(self):
        package = self.npm / "@anthropic-ai/claude-code"
        (package / "cli.js").parent.mkdir(parents=True)
        (package / "cli.js").write_bytes(b"stub")
        self.metadata(package, name="@anthropic-ai/claude-code", bin={"claude": "cli.js"})
        self.assertEqual(tools.launch("claude", False, self.root), 7)
        self.assertEqual(self.popen.call_args.args[0], [str(self.claude)])

    def test_child_path_adds_user_and_npm_bins_only_when_present(self):
        self.assertEqual(tools.launch("claude", False, self.root), 7)
        paths = self.popen.call_args.kwargs["env"]["PATH"].split(os.pathsep)
        self.assertEqual(paths[-2:], [str(self.home / ".local/bin"), str(self.home / "AppData/Roaming/npm")])
        self.claude.unlink()
        self.claude.parent.rmdir()
        shutil.rmtree(self.npm.parent)
        self.assertEqual(tools.launch("agy", False, self.root), 7)
        paths = self.popen.call_args.kwargs["env"]["PATH"].split(os.pathsep)
        self.assertNotIn(str(self.home / ".local/bin"), paths)
        self.assertNotIn(str(self.home / "AppData/Roaming/npm"), paths)

    def test_claude_from_its_npm_package_only_without_a_native_install(self):
        package = self.npm / "@anthropic-ai/claude-code"
        entry = package / "cli.js"
        entry.parent.mkdir(parents=True)
        entry.write_bytes(b"stub")
        self.metadata(package, name="@anthropic-ai/claude-code", bin={"claude": "cli.js"})
        self.claude.unlink()
        self.assertTrue(tools.discover()["claude"])
        self.assertEqual(tools.launch("claude", True, self.root), 7)
        self.assertEqual(self.popen.call_args.args[0], [str(self.node), str(entry), "--resume"])
        for fields in (dict(name="@anthropic-ai/claude-code", bin={"claude": "../elsewhere.js"}),
                       dict(name="@anthropic-ai/claude-code", bin="cli.js"),
                       dict(name="claude-code", bin={"claude": "cli.js"})):
            self.metadata(package, **fields)
            self.assertFalse(tools.discover()["claude"])
        self.metadata(package, name="@anthropic-ai/claude-code", bin={"claude": "cli.js"})
        self.claude.mkdir()  # a native path that is not a file is refused, never passed over
        self.assertFalse(tools.discover()["claude"])
        self.popen.reset_mock()
        self.assertNotEqual(tools.launch("claude", False, self.root), 0)
        self.popen.assert_not_called()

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
