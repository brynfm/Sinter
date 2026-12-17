"""Drive only the packaged fictional demo in a disposable native terminal."""

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[2] / "mods/build/terminal-board"  # developer packaging tool, never packed
sys.path[:0] = [str(HERE), str(TOOLS), str(HERE.parent / "workspace")]
import make_archive

# Hang guards, not speed claims: each wait ends once its condition holds. Wide, so a child slowed by targets run
# beside this one (a full tier side by side) still starts, answers and exits inside it.
WAIT_SECONDS = 30


class TerminalArchiveTests(unittest.TestCase):
    def exercise(self, read, write, resize):
        def frame(keys, *expected, end="q quit"):
            if keys:
                write(keys)
            limit = time.monotonic() + WAIT_SECONDS
            text = ""
            while time.monotonic() < limit:
                chunk = read()
                if not chunk:
                    time.sleep(0.01)
                    continue
                text += chunk
                self.assertLess(len(text), 128_000)
                last = text.rsplit("\x1b[2J", 1)[-1].replace("\r", "")
                if end in last and all(part in last for part in expected):
                    return last
            self.fail(f"No terminal response for {keys!r}, expected {expected!r} and {end!r}")

        frame("", "Summit Trail", "> Design")
        ask = frame("2", "> a8", "o sender")
        frame("o", "> Coordinator", "Esc back to Needs")
        self.assertEqual(frame("\x1b", "> a8", "o sender"), ask)
        blocked = frame("b", "> j42", "o owner", "Esc back to Needs")
        frame("o", "> Export", "Esc back to Jobs")
        self.assertEqual(frame("\x1b", "> j42", "o owner"), blocked)
        self.assertEqual(frame("\x1b", "> a8", "b job"), ask)
        job = frame("3/route\rj\r", "Filter  route", "> j41", "o owner", "Enter less")
        frame("o", "> Design", "j39", "j41", "Esc back to Jobs")
        self.assertEqual(frame("\x1b", "> j41", "Enter less"), job)
        editing = frame("/", "> j41", end="Backspace delete")
        resize(19, 5)
        frame("", "Resize", end="q exits")
        resize(108, 26)
        self.assertEqual(frame("", "> j41", end="Backspace delete"), editing)
        resize(19, 5)
        frame("", "Resize", end="q exits")
        frame("q", "\x1b[?25h", end="\x1b[?1049l")

    def test_demo_input_resize_and_restore(self):
        self.run_sample()

    def test_cleanup_on_failed_terminal_check(self):
        # An error must neither orphan the test process nor prevent its folder from closing.
        with patch.object(self, "exercise", side_effect=AssertionError("simulated early failure")), \
             self.assertRaisesRegex(AssertionError, "simulated early failure"):
            self.run_sample()

    def run_sample(self):
        with TemporaryDirectory(dir=make_archive.ROOT) as folder:
            make_archive.write_archive(folder)
            env = dict.fromkeys(("HOME", "USERPROFILE", "TEMP", "TMP", "APPDATA", "LOCALAPPDATA"), folder)
            # Inherited dimensions can describe the shell before the terminal was split.
            env.update(TERM="xterm-256color", NO_COLOR="1", LANG="C.UTF-8", COLUMNS="108", LINES="26")
            args = [sys.executable, "-I", "-B", "-S", str(Path(folder) / "sinter-board.pyz"), "--demo"]
            if os.name == "nt":
                env.update(SystemRoot=os.environ["SystemRoot"], PATH=str(Path(sys.executable).parent))
                self.windows(folder, args, env)
            else:
                self.posix(folder, args, env)

    def windows(self, folder, args, env):
        try:
            from winpty import Backend, PTY
        except ModuleNotFoundError as exc:
            if exc.name != "winpty":
                raise
            self.skipTest("Windows terminal test needs an existing pywinpty with ConPTY support")
        import _winapi
        terminal = PTY(108, 26, backend=Backend.ConPTY)
        block = "".join(key + "=" + value + "\0" for key, value in env.items())
        terminal.spawn(args[0], cmdline=" " + subprocess.list2cmdline(args[1:]), cwd=folder, env=block)

        def read():
            chunk = terminal.read(blocking=False)
            # ConPTY asks its host for device attributes during startup.
            if "\x1b[c" in chunk:
                terminal.write("\x1b[?1;0c")
            return chunk

        # Hold a handle to this exact child, even on failure. Never look up a PID at cleanup.
        self.assertTrue(terminal.isalive() and terminal.pid > 0)
        process_terminate = 0x0001
        child = _winapi.OpenProcess(_winapi.SYNCHRONIZE | process_terminate, False, terminal.pid)
        try:
            self.assertTrue(terminal.isalive())
            try:
                self.exercise(read, terminal.write, terminal.set_size)
                self.assertEqual(_winapi.WaitForSingleObject(child, WAIT_SECONDS * 1000), _winapi.WAIT_OBJECT_0)
                self.assertEqual(terminal.get_exitstatus(), 0)
            finally:
                if _winapi.WaitForSingleObject(child, 0) == _winapi.WAIT_TIMEOUT:
                    try:
                        _winapi.TerminateProcess(child, 1)
                    except PermissionError:
                        # Termination can race with a natural exit.
                        if _winapi.WaitForSingleObject(child, 0) != _winapi.WAIT_OBJECT_0:
                            raise
                    self.assertEqual(_winapi.WaitForSingleObject(child, WAIT_SECONDS * 1000), _winapi.WAIT_OBJECT_0)
        finally:
            _winapi.CloseHandle(child)

    def posix(self, folder, args, env):
        import fcntl
        import select
        import struct
        import termios

        master, slave = os.openpty()

        def resize(width, height):
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", height, width, 0, 0))

        def read():
            if select.select([master], [], [], 0)[0]:
                return os.read(master, 16384).decode("utf-8", "replace")
            return ""

        try:
            initial = termios.tcgetattr(slave)
            resize(108, 26)
            with subprocess.Popen(args, cwd=folder, env=env, stdin=slave, stdout=slave, stderr=slave,
                                  start_new_session=True) as child:
                try:
                    self.exercise(read, lambda s: os.write(master, s.encode()), resize)
                    self.assertEqual(child.wait(timeout=WAIT_SECONDS), 0)
                finally:
                    if child.poll() is None:
                        child.kill()
            self.assertEqual(termios.tcgetattr(slave), initial)
        finally:
            os.close(master)
            os.close(slave)
