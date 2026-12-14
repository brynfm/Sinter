"""Exercise the incoming key mapping without a console or network."""

from io import StringIO
import os
import types
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workspace"))
from board_viewer import keyboard


class KeyboardTests(unittest.TestCase):
    def test_posix_pty_sequences(self):
        samples = {b"\x1b[A": "up", b"\x1bOB": "down", b"\x1b[5~": "pageup",
                   b"\x1b[6~": "pagedown", b"\x1b[H": "home", b"\x1b[F": "end",
                   b"\x1b": "esc", b"\r": "enter", b"\x03": "quit", b"\x7f": "back",
                   b"": "quit", b"\t": "tab", "🧭".encode(): "🧭", "地".encode(): "地",
                   b"\xf0\xff": "ignore", b"\x1b[9~": "ignore"}
        for raw, key in samples.items():
            queue = [bytes([b]) for b in raw] or [b""]
            with self.subTest(raw=raw), patch("select.select", side_effect=lambda *_: (queue, [], [])), \
                 patch.object(os, "read", side_effect=lambda *_: queue.pop(0)):
                self.assertEqual(keyboard._posix_reader(3)(), key)
                self.assertFalse(queue)

    def test_posix_escape_does_not_consume_the_next_quick_key(self):
        for raw, expected in [(b"\x1b3", "3"), (b"\x1bq", "q"), (b"\x1b\x1b[A", "up"),
                              ("\x1b地".encode(), "地")]:
            queue = [bytes([b]) for b in raw]
            with self.subTest(sequence=raw), patch("select.select", side_effect=lambda *_: (queue, [], [])), \
                 patch.object(os, "read", side_effect=lambda *_: queue.pop(0)):
                read = keyboard._posix_reader(3)
                self.assertEqual(read(), "esc")
                self.assertEqual(read(), expected)
                self.assertIsNone(read())
                self.assertFalse(queue)

    def test_windows_timeout_does_not_read_a_nonexistent_key(self):
        fake = types.SimpleNamespace(kbhit=iter([False, True]).__next__, getwch=lambda: "o")
        with patch.dict("sys.modules", {"msvcrt": fake}), patch("time.sleep") as pause:
            self.assertIsNone(keyboard._windows_read())
            self.assertEqual(keyboard._windows_read(), "o")
        pause.assert_called_once()

    def test_windows_key_mapping(self):
        for seq, response in [(["\xe0", "P"], "down"), (["\x00", "H"], "up"),
                              (["\t"], "tab"), (["\b"], "back"), (["3"], "3")]:
            simulated = types.SimpleNamespace(getwch=iter(seq).__next__)
            with patch.dict("sys.modules", {"msvcrt": simulated}):
                self.assertEqual(keyboard._windows_key(), response)

    def test_screen_restored_on_interrupt(self):
        out = StringIO()
        with self.assertRaises(KeyboardInterrupt):
            with keyboard.screen(out) as paint:
                paint("hello")
                raise KeyboardInterrupt()
        self.assertEqual(out.getvalue(), keyboard._BEGIN + keyboard._CLEAR + "hello" + keyboard._END)

    def test_pipe_and_dumb_fallback(self):
        with patch.dict(os.environ, {"TERM": "dumb"}), keyboard.console(True) as value:
            self.assertIsNone(value)
        with keyboard.console(False) as value:
            self.assertIsNone(value)


if __name__ == "__main__":
    unittest.main()
