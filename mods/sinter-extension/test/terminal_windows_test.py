"""Real Windows terminal tests for start.py and tools.py. Requires an existing pywinpty.

Run with python -I -B terminal_windows_test.py. No model, editor or installed tool is used.
The fixture owns the only allowed launch vector, this test in isolated child mode.
"""
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import time
import unittest


SELF = Path(__file__).resolve()
HERE = SELF.parent
RUNTIME = HERE.parent / "workspace"
PYTHON = Path(sys.executable).resolve()
FLAGS = ["-I", "-B", "-S"]
ROOTS = ("North & (one)", "South two")
NOISE = ("NODE_OPTIONS", "CODEX_HOME", "CLAUDE_CONFIG_DIR", "PI_CODING_AGENT_DIR", "SINTER_TEST_PARENT")
PICK = {"pi": "--resume", "claude": "--resume", "codex": "resume"}
# Hang guards, not speed claims: each wait ends once its condition holds. Wide, so a child slowed by targets run
# beside this one (a full tier side by side) still starts, answers and exits inside it.
WAIT_SECONDS = 30


def routes(base):
    home = base / "home"
    node = base / "programs/nodejs/node.exe"
    npm = home / "AppData/Roaming/npm/node_modules"
    return {
        "pi": [node, npm / "@earendil-works/pi-coding-agent/dist/bundle/cli.js"],
        "claude": [home / ".local/bin/claude.exe"],
        "codex": [node, npm / "@openai/codex/bin/codex.js"],
        "agy": [home / "AppData/Local/agy/bin/agy.exe"],
    }


def plant(base):
    def put(path, value=None):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(json.dumps(value).encode("ascii") if value else b"INERT")

    for name in ROOTS:
        root = base / name
        put(root / "tools.py")
        put(root / "node.exe")
    for path in {p for command in routes(base).values() for p in command}:
        put(path)
    npm = base / "home/AppData/Roaming/npm/node_modules"
    pi = "@earendil-works/pi-coding-agent"
    put(npm / pi / "package.json", dict(name=pi, bin={"pi": "dist/bundle/cli.js"}))
    codex, native = "@openai/codex", "@openai/codex-win32-x64"
    version = "0.0.0-win32-x64"
    put(npm / codex / "package.json", dict(name=codex, bin={"codex": "bin/codex.js"},
        optionalDependencies={native: f"npm:{codex}@{version}"}))
    folder = npm / codex / "node_modules" / native
    put(folder / "package.json", dict(name=codex, version=version, os=["win32"], cpu=["x64"]))
    put(folder / "vendor/x86_64-pc-windows-msvc/bin/codex.exe")
    (base / "home/AppData/Local/Temp").mkdir(parents=True)
    (base / "windows/System32").mkdir(parents=True)


def fake_child(base, side, name, *args):
    """Report inherited terminal and directory, then wait for an input unique to this pane."""
    import _winapi
    import threading

    parent = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, os.getppid())

    def guard():
        # Bound the synthetic child even if the host or the test fails.
        _winapi.WaitForSingleObject(parent, 4 * WAIT_SECONDS * 1000)
        os._exit(91)

    threading.Thread(target=guard, daemon=True).start()
    root = base / ROOTS[int(side)]
    assert Path.cwd() == root
    assert all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr))
    assert not set(NOISE).intersection(os.environ)
    assert Path(os.environ["HOME"]) == Path(os.environ["USERPROFILE"]) == base / "home"
    assert Path(os.environ["APPDATA"]) == base / "home/AppData/Roaming"
    assert Path(os.environ["LOCALAPPDATA"]) == base / "home/AppData/Local"
    assert Path(os.environ["TEMP"]) == base / "home/AppData/Local/Temp"
    assert os.environ["NoDefaultCurrentDirectoryInExePath"] == "1"
    assert all(Path(p) == PYTHON.parent or Path(p).is_relative_to(base) for p in os.environ["PATH"].split(";"))
    assert str(root) not in os.environ["PATH"]
    try:
        print("READY", side, name, args[0] if args else "new", flush=True)
        answer = input()
    except KeyboardInterrupt:
        print("INTERRUPTED", side, flush=True)
        return 130
    assert answer == "done" + side
    print("FINISHED", side, flush=True)
    return 17 if side == "1" else 0


def worker(base, side, *args):
    """Keep the real discovery, menu, cwd check, signal handling and wait. Substitute only inert targets."""
    import ctypes
    import signal
    # A real terminal starts start.py with Ctrl+C enabled. This runner may inherit it disabled
    # (agent shells, jobs in a new process group) and ConPTY passes that on: input() then
    # reads Ctrl+C as EOF in the worker and its children. Start as a real terminal does.
    if not ctypes.WinDLL("kernel32.dll", use_last_error=True).SetConsoleCtrlHandler(None, False):
        raise ctypes.WinError(ctypes.get_last_error())
    root = base / ROOTS[int(side)]
    assert Path.cwd() == root and base.parent == HERE and base.name.startswith("pty-")
    assert all(os.environ[key] == "fixture" for key in NOISE)
    assert (RUNTIME / "start.py").resolve(strict=True) == RUNTIME / "start.py"
    vectors = {}
    for key, files in routes(base).items():
        command = tuple(map(str, files))
        vectors[command] = (key,)
        if key in PICK:
            vectors[(*command, PICK[key])] = (key, PICK[key])
    original = subprocess.Popen
    permitted = None

    def audit(event, values):
        if event == "subprocess.Popen":
            if permitted is None or values[:3] != permitted:
                raise AssertionError("unexpected process")
        if event in {"os.system", "os.startfile", "os.exec", "os.spawn", "sqlite3.connect", "socket.connect"}:
            raise AssertionError(event)
        if event == "open" and not isinstance(values[0], int):
            path = Path(os.fsdecode(values[0])).resolve()
            code = path.suffix in {".py", ".pyc", ".pyd"} and any(
                path.is_relative_to(folder) for folder in (RUNTIME, Path(sys.base_prefix) / "Lib"))
            if not (code or path.is_relative_to(base)):
                raise AssertionError("read outside fixture")

    def spawn(argv, *, executable, cwd, env, shell):
        nonlocal permitted
        assert shell is False and cwd == root and executable == argv[0]
        target = vectors[tuple(argv)]
        assert all(p.read_bytes() == b"INERT" for p in routes(base)[target[0]])
        cmd = [str(PYTHON), *FLAGS, str(SELF), "_child", str(base), side, *target]
        permitted = (str(PYTHON), subprocess.list2cmdline(cmd), str(root))
        try:
            return original(cmd, executable=str(PYTHON), cwd=str(cwd), env=env, shell=False)
        finally:
            permitted = None

    sys.addaudithook(audit)
    subprocess.Popen = spawn
    sys.path.insert(0, str(RUNTIME))
    import tools
    assert Path(tools.__file__) == RUNTIME / "tools.py"
    tools._folders = lambda: (base / "home", base / "programs", base / "windows")
    sys.argv = [str(RUNTIME / "start.py"), *args]
    previous = signal.getsignal(signal.SIGINT)
    assert previous == signal.default_int_handler
    try:
        runpy.run_path(sys.argv[0], run_name="__main__")
    finally:
        assert signal.getsignal(signal.SIGINT) == previous


@unittest.skipUnless(os.name == "nt", "Windows ConPTY")
class TestWorkspaceTerminal(unittest.TestCase):
    def setUp(self):
        try:
            from winpty import Backend, PTY
        except ModuleNotFoundError as exc:
            if exc.name != "winpty":
                raise
            self.skipTest("needs existing pywinpty with ConPTY")
        self.terminal = lambda: PTY(110, 32, backend=Backend.ConPTY)
        scratch = tempfile.TemporaryDirectory(prefix="pty-", dir=HERE)
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        plant(self.base)

    def args(self, side, *args):
        home = str(self.base / "home")
        env = dict.fromkeys(("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"), home)
        env.update(dict.fromkeys(NOISE, "fixture"))
        env.update(SystemRoot=os.environ["SystemRoot"], PATH=str(self.base / "programs"), NO_COLOR="1")
        cmd = [*FLAGS, str(SELF), "_worker", str(self.base), str(side), *args]
        return cmd, self.base / ROOTS[side], env

    def open_terminal(self, side, *args):
        import _winapi
        cmd, cwd, env = self.args(side, *args)
        term = self.terminal()
        block = "".join(f"{k}={v}\0" for k, v in sorted(env.items()))
        term.spawn(str(PYTHON), cmdline=" " + subprocess.list2cmdline(cmd), cwd=str(cwd), env=block)
        self.assertTrue(term.isalive() and term.pid > 0)
        handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE | 1, False, term.pid)

        def cleanup():
            try:
                if _winapi.WaitForSingleObject(handle, 0) == _winapi.WAIT_TIMEOUT:
                    _winapi.TerminateProcess(handle, 1)
                    self.assertEqual(_winapi.WaitForSingleObject(handle, WAIT_SECONDS * 1000), 0)
            finally:
                _winapi.CloseHandle(handle)

        if not term.isalive():
            _winapi.CloseHandle(handle)
            self.fail("workspace exited before attaching the terminal")
        self.addCleanup(cleanup)
        return term

    def expect(self, term, marker):
        text = ""
        limit = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < limit:
            chunk = term.read(blocking=False)
            if chunk:
                if "\x1b[c" in chunk:
                    term.write("\x1b[?1;0c")
                text += chunk
                self.assertLess(len(text), 32000)
                plain = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", text).replace("\r", "")
                if marker in plain:
                    return plain
            else:
                time.sleep(0.01)
        self.fail(f"Missing {marker!r}: {plain[-400:] if text else 'no output'}")

    def closed(self, term, code=0):
        limit = time.monotonic() + WAIT_SECONDS
        tail = ""
        while term.isalive() and time.monotonic() < limit:
            tail = (tail + term.read(blocking=False))[-256:]
            time.sleep(0.01)
        self.assertFalse(term.isalive())
        self.assertEqual(term.get_exitstatus(), code, tail)

    def test_menu_waits_and_routes_all_new_and_picker_commands(self):
        term = self.open_terminal(0, "menu")
        menu = self.expect(term, "Choose  ")
        self.assertIn(ROOTS[0], menu)
        self.assertNotIn("R4", menu)
        term.write("R4\r")
        self.assertIn("unavailable", self.expect(term, "Choose  "))
        for index, tool in enumerate(routes(self.base), 1):
            for picker in (False, True) if tool in PICK else (False,):
                choice = ("R" if picker else "") + str(index)
                term.write(choice + "\r")
                output = self.expect(term, f"READY 0 {tool} {PICK[tool] if picker else 'new'}")
                self.assertEqual("picker can show other projects" in output, picker)
                self.assertNotIn("Choose  ", output)
                self.assertTrue(term.isalive())
                term.write("done0\r")
                returned = self.expect(term, "Choose  ")
                self.assertIn("FINISHED 0", returned)
                self.assertNotIn("exited with code", returned)
        term.write("q\r")
        self.closed(term)

    def test_connections_setup_is_shared_by_project_and_runs_no_tool(self):
        term = self.open_terminal(0, "menu")
        self.expect(term, "Choose  ")
        term.write("C\r")
        self.assertIn("Access unknown", self.expect(term, "choose a service  "))
        term.write("T1\r")
        self.assertIn("[x] Pi", self.expect(term, "choose a service  "))
        term.write("D\r")
        self.assertIn("[ ] Pi", self.expect(term, "choose a service  "))
        term.write("G\r")
        self.assertIn("[x] Pi", self.expect(term, "choose a service  "))
        term.write("1\r")
        self.assertIn("read-only", self.expect(term, "Press Enter to return"))
        term.write("\r")
        self.expect(term, "choose a service  ")
        term.write("q\r")
        self.expect(term, "Choose  ")
        term.write("q\r")
        self.closed(term)
        reader = self.open_terminal(0, "connections")
        self.assertIn("[x] Pi", self.expect(reader, "Antigravity"))
        self.closed(reader)
        elsewhere = self.open_terminal(1, "connections")
        self.assertIn("[ ] Pi", self.expect(elsewhere, "Antigravity"))
        self.closed(elsewhere)

    def test_two_terminals_wait_for_their_own_children(self):
        left = self.open_terminal(0, "launch", "pi", "--resume")
        self.expect(left, "READY 0 pi --resume")
        right = self.open_terminal(1, "launch", "codex", "--resume")
        self.expect(right, "READY 1 codex resume")
        self.assertTrue(left.isalive() and right.isalive())
        right.write("done1\r")
        self.expect(right, "FINISHED 1")
        self.closed(right, 17)
        self.assertTrue(left.isalive())
        left.write("done0\r")
        self.expect(left, "FINISHED 0")
        self.closed(left)

    def interrupt_child(self, term=None):
        if term is None:
            term = self.open_terminal(0)
            self.expect(term, "Choose  ")
        term.write("2\r")
        self.expect(term, "READY 0 claude new")
        term.write("\x03")
        returned = self.expect(term, "Choose  ")
        self.assertIn("INTERRUPTED 0", returned)
        self.assertIn("exited with code 130", returned)
        return term

    def test_interrupt_child_then_quit_menu(self):
        term = self.interrupt_child()
        term.write("x\r")
        self.assertIn("Choose a listed option", self.expect(term, "Choose  "))
        term.write("Q\r")
        self.closed(term)

    def test_menu_interrupt_after_child_interrupt(self):
        term = self.interrupt_child()
        # The next child must receive Ctrl+C too, and the menu must handle it after both waits.
        self.interrupt_child(term)
        term.write("\x03")
        self.closed(term, 130)

    def test_binding_rejects_other_root_before_launch(self):
        cmd, cwd, env = self.args(0, "binding")
        result = subprocess.run([str(PYTHON), *cmd], cwd=cwd, env=env, capture_output=True, timeout=WAIT_SECONDS)
        self.assertEqual(result.returncode, 0)
        token = result.stdout.decode("ascii").strip()
        self.assertRegex(token, r"^[0-9a-f]{64}$")
        term = self.open_terminal(1, "launch", "agy", "--bound", token)
        self.expect(term, "could not verify")
        self.closed(term, 2)
        matching = self.open_terminal(0, "launch", "agy", "--bound", token)
        self.expect(matching, "READY 0 agy new")
        matching.write("done0\r")
        self.expect(matching, "FINISHED 0")
        self.closed(matching)


if __name__ == "__main__":
    if sys.flags.no_site:
        assert sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
        mode = {"_worker": worker, "_child": fake_child}[sys.argv[1]]
        raise SystemExit(mode(Path(sys.argv[2]), *sys.argv[3:]))
    unittest.main()
