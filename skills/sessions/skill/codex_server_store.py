"""The store of one server call (codex_server_child): one file, held open from before the first look to after the last
connection. A chat owns its state folder and can swap it for another project's at any moment, so the held file says
itself where it is, and every connection must be on that file. Its locks, its journal and the end of its transaction go
through sqlite_journal.Guard; this program runs outside the chat's sandbox, so it can undo a killed writer's too.
Two gaps stay, accepted, each a hostile chat's hit inside one library call. Every system: Guard's own limits, where a
journal can still delete a file outside the project. Not Windows, which moves nothing above a held file: a swap between
SQLite's own look at the file and its next open by path, or between sqlite_recovery's opens of a store and its journal,
can damage the other project's store, not only leave a journal there."""
from __future__ import annotations

import contextlib
import os
import sqlite3
import stat
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import sessions_store as store
from codex_server import linked_file, OTHER_STORE, own_place, store_problem
from outside_hook_core import read_only_uri
from sessions_base import DATABASE, FILES_DIR, Refusal
from sessions_files import refuse_gone
from sessions_msg_members import script_command
from sessions_setup_agents import setup_first
from sqlite_journal import Guard

RETRY_SECONDS = 0.05
OTHER_VERSION = ("This project's store is from another version of Sinter. Ask the user to run this once in their own "
                 "terminal, in the project's folder: {command} role show")  # any read there upgrades it; setup does not


def _plain(path: str) -> str:
    """Without the prefix Windows gives a handle's path (and a long resolved one)."""
    if path.startswith('\\\\?\\UNC\\'):
        return '\\\\' + path[8:]
    return path.removeprefix('\\\\?\\')


def _own_path(descriptor: int) -> str:
    """Where the open file is now, from the system, no path looked up; OSError where it cannot tell."""
    if sys.platform == 'win32':
        import ctypes
        import msvcrt
        from ctypes import wintypes
        ask = ctypes.WinDLL('kernel32', use_last_error=True).GetFinalPathNameByHandleW
        ask.argtypes, ask.restype = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD), wintypes.DWORD
        text = ctypes.create_unicode_buffer(1 << 15)
        if not 0 < ask(msvcrt.get_osfhandle(descriptor), text, len(text), 0) < len(text):
            raise ctypes.WinError(ctypes.get_last_error())
        return _plain(text.value)
    if sys.platform == 'darwin':
        import fcntl
        return os.fsdecode(fcntl.fcntl(descriptor, fcntl.F_GETPATH, bytes(1024)).split(b'\0', 1)[0])
    return os.readlink(f'/proc/self/fd/{descriptor}')


def _descriptors() -> dict[int, os.stat_result]:
    """This process's open files; the one that lists them is closed again and left out."""
    found = {}
    for number in map(int, os.listdir('/dev/fd' if sys.platform == 'darwin' else '/proc/self/fd')):
        with contextlib.suppress(OSError):
            found[number] = os.fstat(number)
    return found


class _Begun(store.Connection):
    """Comes with its transaction open: the first BEGIN of who asked for it is that one."""

    begun: tuple[str, ...] = ()  # the BEGINs its transaction answers
    live = True

    def execute(self, sql: str, *values: object) -> sqlite3.Cursor:  # type: ignore[override]
        if sql in self.begun and self.in_transaction:
            self.begun = ()
            return self.cursor()
        return super().execute(sql, *values)

    def close(self) -> None:
        self.live = False
        super().close()


class _Held:
    """sessions_store.HELD: opens `asked` (the project's store) as the file `pin` is, at its own path."""

    def __init__(self, asked: Path, own: str, pin: int, main: Path, root: Path) -> None:
        self.asked, self.path, self.main, self.root = asked, Path(own), main, root
        self.pin, self.file = pin, os.fstat(pin)
        self.opened: list[_Begun] = []

    def connect(self, path: Path) -> store.Connection:
        """A connection with its write lock taken, for a read too: a journal left there is judged, then read, in one
        try. No try waits on a lock, which a chat could hold to stretch the time between the two. One asked for while
        another is open only reads: the first one's lock would shut it out, and keeps any journal from being read."""
        if path != self.asked:
            raise Refusal(OTHER_STORE.format(name=path.name))
        end = time.monotonic() + store.BUSY_SECONDS
        while True:
            try:
                return store.connect(self.path, held=self)
            except store.StoreBusy:
                if time.monotonic() >= end:
                    raise
            time.sleep(RETRY_SECONDS)

    def _nested(self) -> bool:
        return any(conn.live for conn in self.opened)

    def open(self) -> store.Connection:
        """One try, before any statement: never makes the file, and only a connection on the held one comes back."""
        problem = linked_file(str(self.path.parent))
        if problem is not None:
            raise Refusal(problem)
        nested = self._nested()
        before = {} if sys.platform == 'win32' else _descriptors()
        conn = sqlite3.connect(read_only_uri(self.path).removesuffix('ro') + 'rw', uri=True, timeout=0,
                               isolation_level=None, factory=_Begun)
        if sys.platform != 'win32':  # there the held file keeps its whole path in place
            new = [found for number, found in _descriptors().items()
                   if number not in before and stat.S_ISREG(found.st_mode)]
            # none new beside an open one: SQLite took back a descriptor it kept of that same file
            if not (new or nested or any(each.is_held for each in self.opened)) or not all(os.path.samestat(found, self.file) for found in new):
                conn.close()
                raise Refusal(OTHER_STORE.format(name=FILES_DIR.as_posix()))
        return conn

    def guard(self) -> Guard:
        """Waits on no lock while a connection is opened: `connect` begins again with a new one."""
        return Guard(self.path, read_only_uri(self.path), 0, store._recovery_folder)

    def begin(self, conn: _Begun) -> None:
        """TRUNCATE: SQLite ends the journal through its open handle, never by a path that may lead elsewhere by then."""
        begins = ('BEGIN',) if self._nested() else ('BEGIN IMMEDIATE', 'BEGIN')
        self.opened.append(conn)
        mode = conn.execute('PRAGMA journal_mode = TRUNCATE').fetchone()[0]
        if mode != 'truncate':  # left in WAL by a program that has it open
            raise store.StoreBusy(self.path, f'journal mode {mode}')
        conn.execute(begins[0])
        version = conn.execute('PRAGMA user_version').fetchone()[0]
        if version == 0:
            refuse_gone(self.path)
        if version != store.SCHEMA_VERSION:  # never made or upgraded here: both open files beside the store
            raise Refusal(OTHER_VERSION.format(command=script_command(self.root)) if version else
                          setup_first(self.root, self.main, for_tool=True))
        assert conn.guard is not None
        conn.guard._seconds = store.BUSY_SECONDS  # from here on, as any connection's
        conn.execute(f'PRAGMA busy_timeout = {store.BUSY_SECONDS * 1000}')  # the commit waits for readers
        conn.begun = begins


@contextlib.contextmanager
def held(main: Path, root: Path) -> Iterator[None]:
    """`main` (the main tree as the server resolved it, not looked up again): this process's stores are its one store,
    of this Sinter's version; else a Refusal. `root`: Sinter's folder."""
    asked, problem = main / DATABASE, store_problem(main)  # a first look, for its plain words; the pin decides
    if problem is not None:
        raise Refusal(problem)
    try:  # NONBLOCK: a pipe left there would hold the open
        pin = os.open(asked, os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_NOFOLLOW', 0))
    except FileNotFoundError as error:
        refuse_gone(asked)
        raise Refusal(setup_first(root, main, for_tool=True)) from error
    except (OSError, ValueError) as error:
        raise Refusal(OTHER_STORE.format(name=DATABASE.name)) from error
    keeper = None
    try:
        try:
            own, found = _own_path(pin), os.fstat(pin)
            folder, name = os.path.split(own)
            if not own_place(_plain(str(main)), folder):
                raise Refusal(OTHER_STORE.format(name=FILES_DIR.as_posix()))
            if os.path.normcase(name) != DATABASE.name or not stat.S_ISREG(found.st_mode) or found.st_nlink != 1:
                raise Refusal(OTHER_STORE.format(name=DATABASE.name))
        except (OSError, ValueError) as error:
            raise Refusal(OTHER_STORE.format(name=FILES_DIR.as_posix())) from error
        keeper = store.HELD = _Held(asked, own, pin, main, root)
        store.connect(asked).close()  # the store's version, before any verb
        yield
    finally:
        store.HELD = None
        opened = keeper.opened if keeper is not None else []
        for conn in opened:
            conn.close()
        if not any(conn.is_held for conn in opened):  # one whose undo waits for a reader needs its lock to the end
            os.close(pin)  # last: closing any descriptor of a file drops all of the process's locks on it
