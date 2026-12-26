"""The owner's console (j508 spec D2), split from role_identity (j676 T1 M5): this process's own console (Windows
CONIN$/CONOUT$, POSIX /dev/tty), never stdin, and the code typed back at it. role_identity.owner_at_console gates it by
the walk and env. Stdlib only, imports no sibling module: role_identity re-exports these names (hooks load that)."""
from __future__ import annotations

import os
import secrets
import string
import sys
import time
import unicodedata
from collections.abc import Iterable
from typing import Any, Protocol

ROLE_CONFIRM_SECONDS = 60  # owner's time to type the code back
OWNER_PROMPT = 'Only the user types this code; a chat or agent never does. Type {code} to {action}:'
CODE_LETTERS = 4
UNSEEN = frozenset({'Cc', 'Cf', 'Cs', 'Zl', 'Zp'})  # moves the cursor, hides or reorders what is above the code


class Console(Protocol):
    def ask(self, prompt: str, seconds: int) -> str | None: ...


class ShowingConsole(Console, Protocol):
    def show(self, lines: Iterable[str]) -> None: ...


def code_typed_back(console: Console, action: str) -> bool:
    """CODE_LETTERS random letters typed back at `console` within ROLE_CONFIRM_SECONDS."""
    code = ''.join(secrets.choice(string.ascii_uppercase) for _ in range(CODE_LETTERS))
    began = time.monotonic()
    try:
        answer = console.ask(OWNER_PROMPT.format(code=code, action=action), ROLE_CONFIRM_SECONDS)
    except Exception:  # a console that fails mid-read proves nothing
        return False
    in_time = time.monotonic() - began <= ROLE_CONFIRM_SECONDS
    return answer is not None and in_time and secrets.compare_digest(answer.strip().upper(), code)


def _plain(text: str) -> str:
    """One line of the owner's console: a name or a title from the project never rewrites what the code is typed for."""
    return ''.join(' ' if mark in '\t\r\n' else mark for mark in text
                   if mark in '\t\r\n' or unicodedata.category(mark) not in UNSEEN)


def _show(output: Any, lines: Iterable[str]) -> None:
    """What the code is typed for, before it is asked: a command's own output is held until it ends."""
    output.write(''.join(f'{_plain(line)}\n' for line in lines))
    output.flush()


class _WindowsConsole:
    """Prompt on CONOUT$; keys read by msvcrt, which reads the console input (CONIN$), never stdin."""

    def __init__(self, output: Any) -> None:
        self.output = output

    def show(self, lines: Iterable[str]) -> None:
        _show(self.output, lines)

    def ask(self, prompt: str, seconds: int) -> str | None:
        import msvcrt
        while msvcrt.kbhit():  # type-ahead typed before the prompt does not count
            msvcrt.getwch()
        self.output.write(_plain(prompt) + ' ')
        self.output.flush()
        typed: list[str] = []
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if not msvcrt.kbhit():
                time.sleep(0.05)
                continue
            char = msvcrt.getwch()
            if char in '\r\n':
                self.output.write('\n')
                self.output.flush()
                return ''.join(typed)
            if char in ('\x00', '\xe0'):
                msvcrt.getwch()  # a special key's second code
            elif char == '\b' and typed:
                typed.pop()
                self.output.write('\b \b')
            elif char == '\x03':
                break
            elif char.isprintable():
                typed.append(char)
                self.output.write(char)
            self.output.flush()
        self.output.write('\n')
        self.output.flush()
        return None


class _TtyConsole:
    """Prompt and answer on /dev/tty, the controlling terminal; never stdin."""

    def __init__(self, tty: Any) -> None:
        self.tty = tty

    def show(self, lines: Iterable[str]) -> None:
        _show(self.tty, lines)

    def ask(self, prompt: str, seconds: int) -> str | None:
        self._flush_input()
        self.tty.write(_plain(prompt) + ' ')
        self.tty.flush()
        typed: list[str] = []
        deadline = time.monotonic() + seconds
        while (remaining := deadline - time.monotonic()) > 0:  # T2-M5: keys as they come; a raw tty never blocks
            if not self._wait(remaining):
                continue
            chunk = self._read()
            if not chunk:  # the tty closed
                break
            for char in chunk:
                if char in '\r\n':
                    self.tty.write('\n')
                    self.tty.flush()
                    return ''.join(typed)
                if char in ('\x7f', '\b'):
                    typed = typed[:-1]
                elif char == '\x03':
                    remaining = 0
                    break
                elif char.isprintable():
                    typed.append(char)
            if remaining <= 0:
                break
        self.tty.write('\n')
        self.tty.flush()
        return None

    def _flush_input(self) -> None:
        import termios
        termios.tcflush(self.tty.fileno(), termios.TCIFLUSH)  # type: ignore[attr-defined,unused-ignore]  # no type-ahead

    def _wait(self, seconds: float) -> bool:
        import select
        return bool(select.select([self.tty], [], [], seconds)[0])

    def _read(self) -> str:
        return os.read(self.tty.fileno(), 64).decode('utf-8', errors='replace')


def open_console() -> ShowingConsole | None:
    """This process's own console (Windows CONIN$/CONOUT$, POSIX /dev/tty), never stdin; None when there is none (a
    detached start, a service, a pipe-only session)."""
    try:
        if sys.platform == 'win32':
            with open('CONIN$', encoding='utf-8'):
                pass
            return _WindowsConsole(open('CONOUT$', 'w', encoding='utf-8'))
        return open_tty_console('/dev/tty')
    except OSError:
        return None


def open_tty_console(path: str) -> _TtyConsole:
    """One read-write fd on the terminal, wrapped write-only: text 'r+' needs a seekable file and a terminal is not
    (macOS, Linux). Reads go by os.read on the same fd."""
    descriptor = os.open(path, os.O_RDWR | getattr(os, 'O_NOCTTY', 0))
    try:
        return _TtyConsole(open(descriptor, 'w', encoding='utf-8', buffering=1))
    except BaseException:
        os.close(descriptor)
        raise
