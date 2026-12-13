"""No Zed or harness required. Only an inert temporary start.py is executed."""

import json
import os
from pathlib import Path, PureWindowsPath
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
try:
    from sinter_zed import render
finally:
    sys.path.pop(0)


PYTHON = PureWindowsPath("C:/Program Files/Python/python.exe")
SCRIPT = PureWindowsPath("D:/Sinter Tools/workspace/start.py")
SHELL = PureWindowsPath("C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe")
TOKEN = "0123456789abcdef" * 4


class ZedTasks(unittest.TestCase):
    def test_all_routes_are_fixed_bound_and_interactive(self):
        raw = render(PYTHON, SCRIPT, TOKEN, SHELL)
        self.assertEqual(raw, render(PYTHON, SCRIPT, TOKEN, SHELL))
        tasks = json.loads(raw.decode("utf-8"))
        routes = {
            "Workspace": "menu", "Roles": "board", "Jobs": "board --view jobs",
            "Requests": "board --view needs", "New Pi": "launch pi",
            "New Claude Code": "launch claude", "New Codex": "launch codex",
            "New Antigravity": "launch agy", "Resume Pi": "launch pi --resume",
            "Resume Claude Code": "launch claude --resume", "Resume Codex": "launch codex --resume",
            "Check tools": "doctor",
        }
        self.assertEqual([t["label"] for t in tasks], ["Sinter: " + label for label in routes])
        for task, args in zip(tasks, routes.values()):
            with self.subTest(label=task["label"]):
                self.assertEqual(task["cwd"], "$ZED_WORKTREE_ROOT")
                self.assertEqual(task["shell"], {"with_arguments": {
                    "program": str(SHELL), "args": ["-NoLogo", "-NoProfile"]}})
                self.assertTrue(task["use_new_terminal"])
                self.assertTrue(task["allow_concurrent_runs"])
                self.assertEqual(task["reveal_target"], "center")
                self.assertEqual(task["save"], "none")
                self.assertFalse(task["show_command"])
                self.assertNotIn("args", task)
                self.assertEqual(task["env"], {"PATHEXT": ".EXE"})
                self.assertNotIn("$", task["command"])
                prefix, _, command = task["command"].rpartition("; ")
                self.assertEqual(command, f"& '{PYTHON}' -I -B -S '{SCRIPT}' {args} --bound {TOKEN}")
                if "--resume" in args:
                    self.assertIn("other projects", prefix)
                else:
                    self.assertFalse(prefix)

    def test_invalid_bindings_or_unsafe_windows_paths_fail_before_rendering(self):
        for token in (None, 0, TOKEN.upper(), TOKEN[:-1], TOKEN + "\n", "z" * 64, TOKEN + "; exit"):
            with self.subTest(token=token), self.assertRaises(ValueError):
                render(PYTHON, SCRIPT, token, SHELL)
        for part in ("..", "dir.", "trailing ", "NUL.txt", "COM1", "a:b", "a\nb", "a’b", "a\u202eb",
                     "$ZED_FILE", "a'b", 'a"b', "a&b", "a;b", "a|b", "a%X%", "a*b", "a[1]", "a" + chr(96)):
            with self.subTest(part=part), self.assertRaises(ValueError):
                render(PYTHON, PureWindowsPath("C:/Tools") / part / "workspace/start.py", TOKEN, SHELL)
        for index, path in [(0, "python.exe"), (0, "C:python.exe"), (0, "//host/share/python.exe"),
                            (0, "//?/C:/python.exe"), (0, "C:/Python/python.cmd"),
                            (1, "C:/other/start.py"), (1, "C:/workspace/other.py"),
                            (2, "powershell.exe"), (2, "C:/Tools/powershell.ps1")]:
            paths = [PYTHON, SCRIPT, SHELL]
            paths[index] = PureWindowsPath(path)
            with self.subTest(path=path), self.assertRaises(ValueError):
                render(paths[0], paths[1], TOKEN, paths[2])

    @unittest.skipUnless(os.name == "nt", "requires Windows PowerShell")
    def test_windows_powershell_receives_literal_arguments_in_empty_worktree(self):
        import ctypes
        system = ctypes.create_unicode_buffer(260)
        self.assertTrue(0 < ctypes.windll.kernel32.GetSystemDirectoryW(system, len(system)) < len(system))
        ps = Path(system.value) / "WindowsPowerShell/v1.0/powershell.exe"
        python = Path(sys.executable).resolve(strict=True)
        scratch = ROOT / "temp"
        with tempfile.TemporaryDirectory(dir=scratch if scratch.is_dir() else None, prefix="zed sample ") as tmp:
            folder = Path(tmp)
            env = dict.fromkeys(("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"), tmp)
            windows = str(Path(system.value).parent)
            env.update(SystemRoot=windows, WINDIR=windows, PATH=system.value)
            worktree = folder / "Empty & fictional"
            worktree.mkdir()
            script = folder / "workspace/start.py"
            script.parent.mkdir()
            script.write_text("import json, os, sys\n"
                              "print(json.dumps([sys.argv, os.getcwd(), sys.flags.isolated, "
                              "sys.flags.dont_write_bytecode, sys.flags.no_site]))\n", encoding="utf-8")
            tasks = json.loads(render(python, script, TOKEN, ps))
            for label, expected in [("Requests", ["board", "--view", "needs"]),
                                    ("Resume Codex", ["launch", "codex", "--resume"])]:
                task = next(t for t in tasks if t["label"] == "Sinter: " + label)
                shell = task["shell"]["with_arguments"]
                self.assertEqual(shell["program"], str(ps))
                # Zed ShellBuilder adds -C after the explicit PowerShell arguments.
                result = subprocess.run([str(ps), *shell["args"], "-C", task["command"]],
                                        cwd=worktree, env=env | task["env"], stdin=subprocess.DEVNULL, capture_output=True,
                                        timeout=8, check=True, shell=False)
                lines = result.stdout.decode("ascii").splitlines()
                self.assertEqual(len(lines), 2 if "--resume" in expected else 1)
                self.assertEqual(json.loads(lines[-1]), [
                    [str(script), *expected, "--bound", TOKEN], str(worktree), 1, 1, 1])
                self.assertFalse(result.stderr)
                self.assertEqual(list(worktree.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
