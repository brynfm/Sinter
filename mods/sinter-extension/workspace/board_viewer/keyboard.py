"""Small keyboard adapter for a local console or a remote UTF-8 PTY."""

from contextlib import contextmanager, nullcontext
import os
import sys

_BEGIN = "\x1b[?1049h\x1b[?25l"
_END = "\x1b[0m\x1b[?25h\x1b[?1049l"
_CLEAR = "\x1b[H\x1b[2J"
_NAMES = {"\x1b": "esc", "\n": "enter", "\r": "enter", "\t": "tab", "\b": "back", "\x7f": "back",
          "\x03": "quit", "\x04": "quit", "": "quit"}
_ARROWS = {"A": "up", "B": "down", "H": "home", "F": "end"}


def _posix_reader(fd):
    import select
    pending = []

    def read():
        if not pending and not select.select([fd], [], [], 0.2)[0]:
            return None
        return _posix_key(fd, pending)
    return read


def _posix_key(fd, pending):
    import select

    def ready():
        return select.select([fd], [], [], 0.055)[0]

    raw = pending.pop() if pending else os.read(fd, 1)
    if raw == b"\x1b":
        if not ready():
            return "esc"
        kind = os.read(fd, 1)
        if kind not in (b"[", b"O"):
            # Esc and the next key can arrive together on a remote terminal.
            if kind:
                pending.append(kind)
            return "esc"
        code = ""
        while len(code) < 24 and ready():
            b = os.read(fd, 1)
            if not b:
                return "quit"
            char = chr(b[0])
            if "@" <= char <= "~":
                if char == "~":
                    return {"1": "home", "4": "end", "5": "pageup", "6": "pagedown"}.get(code, "ignore")
                return _ARROWS.get(char, "ignore")
            code += char
        return "ignore"
    for _ in range(4):
        try:
            value = raw.decode("utf-8")
            return _NAMES.get(value, value)
        except UnicodeDecodeError as exc:
            if exc.reason != "unexpected end of data" or not ready():
                return "ignore"
            raw += os.read(fd, 1)
    return "ignore"


def _windows_read():
    import msvcrt
    import time
    if msvcrt.kbhit():
        return _windows_key()
    time.sleep(0.08)
    return None


def _windows_key():
    import msvcrt
    char = msvcrt.getwch()
    if char in ("\xe0", "\x00"):
        return {"H": "up", "P": "down", "G": "home", "O": "end", "I": "pageup",
                "Q": "pagedown"}.get(msvcrt.getwch(), "ignore")
    return _NAMES.get(char, char)


@contextmanager
def _windows_console():
    # Change only this console mode during the interaction. Restore on every exit.
    import ctypes
    from ctypes import wintypes
    import msvcrt
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = wintypes.HANDLE(msvcrt.get_osfhandle(sys.stdout.fileno()))
    mode = wintypes.DWORD()
    if not kernel.GetConsoleMode(handle, ctypes.byref(mode)):
        yield None
        return
    changed = not (mode.value & 4)
    if changed and not kernel.SetConsoleMode(handle, mode.value | 4):
        yield None
        return
    try:
        yield _windows_read
    finally:
        if changed:
            kernel.SetConsoleMode(handle, mode.value)


@contextmanager
def _posix_console():
    import termios
    import tty
    fd = sys.stdin.fileno()
    original = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd, termios.TCSANOW)
        yield _posix_reader(fd)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, original)


def console(requested):
    if not (requested and sys.stdin.isatty() and sys.stdout.isatty()) or os.getenv("TERM") == "dumb":
        return nullcontext(None)
    return _windows_console() if os.name == "nt" else _posix_console()


@contextmanager
def screen(stream):
    def paint(frame):
        stream.write(_CLEAR + frame)
        stream.flush()
    try:
        stream.write(_BEGIN)
        yield paint
    finally:
        stream.write(_END)
        stream.flush()
