"""Before a SQLite database is opened for writing: is the rollback journal beside it one Sinter can have written? One
with a closing mark comes only from a commit across attached databases, and Sinter attaches none. `Guard`: no journal
put there after that look is played back; a killed writer's goes through sqlite_recovery. Read-only opens play none back.
Stdlib only: sinterlib loads this file by path."""
from __future__ import annotations

import atexit
import contextlib
import ctypes
import json
import os
import sqlite3
import stat
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, BinaryIO, TypeVar

CLOSING_MARK = bytes.fromhex('d9d505f920a163d7')
READ_TRIES, READ_PAUSE_SECONDS = 5, 0.02  # Windows: another process's journal, just being deleted, refuses an open
LOCK_PAUSES = (0.001, 0.002, 0.005, 0.01, 0.015, 0.02, 0.025)  # between two tries for a lock; the last one repeats
FIRST_READ = 'SELECT 1 FROM sqlite_master LIMIT 1'  # takes the read lock, where SQLite would play a journal back
NOT_FROM_HERE = 'could not be played back from here'
NOT_OURS = 'was not written by Sinter'
UNDONE = "a stopped program's half-done write was undone"
RECOVERY_FOLDER = 'store-recovery'  # in Sinter's own state folder, which no sandboxed chat writes
RECOVERY_SECONDS = 60  # one play-back; stopped there, the journal still waits
HOOK_WAITS, HOOK_TRIES = 0.6, 3  # seconds a hook waits for one, which then goes on; tries for the same pair
UNDO_SECONDS = 0.5  # what an undo waits for a reader once something was written: its commit has mostly waited in full
Result = TypeVar('Result')


class ForeignJournal(sqlite3.OperationalError):
    """`journal`, beside the database, is not one to play back, or it could not be."""

    def __init__(self, journal: Path, why: str = NOT_OURS) -> None:
        super().__init__(f'{journal} {why}')
        self.journal = journal


class Guard:
    """A read-only connection that reads while a writing one takes its lock: SQLite plays a journal back only with the
    database to itself. Neither waits holding its lock: a third writer's commit would wait for both.
    `begin` and `end`: a transaction that never ends by SQLite's own ROLLBACK while its journal is open; that reads the
    journal's end and deletes the file named there.
    `private`: Sinter's own folder, asked for only when a journal waits.
    Limits: a `database` swapped between the opens; a journal BEGIN opened and another chat renamed at once."""

    def __init__(self, database: Path, read_only_uri: str, seconds: float, private: Callable[[], Path]) -> None:
        self._database, self._uri, self._seconds, self._private = database, read_only_uri, seconds, private
        self._places = places_of(database)
        self._reader: sqlite3.Connection | None = None
        # BEGIN IMMEDIATE itself opened the journal: a new file, or a header SQLite corrects. An empty one that TRUNCATE
        # left counts too: another chat can empty the open one at once
        self._is_open = False
        finish_held()

    def take(self, conn: sqlite3.Connection, lock: Callable[[], Result]) -> Result:
        """`lock()`: `conn`'s first statement of a transaction; it takes its lock or leaves none."""
        end, tries = time.monotonic() + self._seconds, 0
        self._wait_up_to(conn, 0)
        try:
            while True:
                try:
                    refuse_linked(self._places)
                    if self._reads():
                        return lock()
                    self._let_go()
                    self.look()
                    if tries and time.monotonic() >= end:  # another chat may put one there without end
                        raise sqlite3.OperationalError('database is locked')
                    _play_back(self._database, self._private)
                except ForeignJournal:
                    raise
                except sqlite3.OperationalError as error:
                    if not _is_locked(error) or time.monotonic() >= end:
                        raise
                    self.close()  # on a WAL database the reader would keep its lock and look no more
                finally:
                    self._let_go()
                time.sleep(LOCK_PAUSES[min(tries, len(LOCK_PAUSES) - 1)])
                tries += 1
        finally:
            self._wait_up_to(conn, self._seconds)

    def look(self) -> None:
        """ForeignJournal where one is there."""
        _refuse(_foreign_at, self._places)

    def delete_mode(self, conn: sqlite3.Connection) -> str:
        """`conn`'s journal mode, after DELETE is set where the database was left in WAL."""
        def mode() -> str:
            _run(conn, FIRST_READ).fetchone()
            return str(_run(conn, 'PRAGMA journal_mode').fetchone()[0]).lower()
        found = self.take(conn, mode)
        if found == 'wal':
            self.close()  # its read lock lasts as long as it does
            _run(conn, 'PRAGMA journal_mode = OFF').fetchone()  # to DELETE at once would play a waiting journal back
            found = str(_run(conn, 'PRAGMA journal_mode = DELETE').fetchone()[0]).lower()
        return found

    def begin(self, conn: sqlite3.Connection, sql: str = 'BEGIN IMMEDIATE') -> sqlite3.Cursor:
        """A plain BEGIN takes no lock: `conn`'s first read after it goes through `take`."""
        def lock() -> sqlite3.Cursor:
            cursor = _run(conn, sql)
            self._is_open = any(os.path.lexists(journal) for journal in _journals(self._places))
            try:
                _run(conn, 'SAVEPOINT begun')
            except BaseException:
                self._let_go()  # else `end` waits for this guard's own reader
                self.end(conn)  # `conn` still in its transaction = held
                raise
            return cursor
        return lock() if sql.split() == ['BEGIN'] else self.take(conn, lock)

    def end(self, conn: sqlite3.Connection, has_written: bool = False) -> bool:
        """What `begin` began is taken back, then committed: a commit reads no journal. False: a reader holds on, so
        `conn` is held: used and closed no more by its caller."""
        is_open = has_written or self._is_open
        no_commit_waited = 0 if has_written else self._seconds
        self._wait_up_to(conn, max(UNDO_SECONDS, no_commit_waited) if is_open else 0)
        if not _is_undone(conn):
            if is_open:
                _hold(conn)
                return False
            _run(conn, 'ROLLBACK')
        self._wait_up_to(conn, self._seconds)
        return True

    def keep(self, conn: sqlite3.Connection) -> None:
        """`conn` has the write lock until it is closed: a copy into it looks for no journal. A reader may be there."""
        self.begin(conn)
        _run(conn, 'PRAGMA locking_mode = EXCLUSIVE').fetchone()  # after the lock: a refused try would keep its own
        if not self.end(conn):  # else the lock stays, whether it was committed or rolled back
            raise sqlite3.OperationalError('database is locked')

    def keep_copy(self, conn: sqlite3.Connection) -> None:
        """`keep` for a file that is thrown away on any failure: it gets no journal, and no reader beside it, for which
        the backup API would wait without end."""
        def without_journal() -> None:
            _run(conn, FIRST_READ).fetchone()
            _run(conn, 'PRAGMA journal_mode = MEMORY').fetchone()
        self.take(conn, without_journal)
        self.take(conn, lambda: _run(conn, 'BEGIN IMMEDIATE'))
        _run(conn, 'PRAGMA locking_mode = EXCLUSIVE').fetchone()
        try:
            _run(conn, 'COMMIT')
        except BaseException:
            _run(conn, 'ROLLBACK')
            raise

    def close(self) -> None:
        if self._reader is not None:
            self._reader.close()
            self._reader = None

    def _reads(self) -> bool:
        """False: a journal waits to be played back."""
        if self._reader is None:
            self._reader = sqlite3.connect(self._uri, uri=True, timeout=0, isolation_level=None)
        try:
            self._reader.execute('BEGIN')
            self._reader.execute(FIRST_READ).fetchone()
            return True
        except sqlite3.OperationalError as error:
            if _is_hot(error):
                return False
            raise

    def _let_go(self) -> None:
        if self._reader is not None and self._reader.in_transaction:
            self._reader.execute('ROLLBACK')

    @staticmethod
    def _wait_up_to(conn: sqlite3.Connection, seconds: float) -> None:
        _run(conn, f'PRAGMA busy_timeout = {int(seconds * 1000)}')


_held: list[sqlite3.Connection] = []


def _hold(conn: sqlite3.Connection) -> None:
    """Closing it, at the interpreter's end too, would be SQLite's own rollback; so a reference is never given back. At
    worst its lock goes with the process and the journal waits as a killed writer's does."""
    ctypes.pythonapi.Py_IncRef(ctypes.py_object(conn))
    _held.append(conn)


@atexit.register
def finish_held() -> None:
    """Undone and closed where the reader has gone, so others get at the database again."""
    for conn in [*_held]:
        with contextlib.suppress(sqlite3.Error, ValueError):  # another thread's; another thread was first
            _run(conn, 'PRAGMA busy_timeout = 0')
            if _is_undone(conn):
                sqlite3.Connection.close(conn)
                _held.remove(conn)


def _is_undone(conn: sqlite3.Connection) -> bool:
    try:
        if conn.in_transaction:
            _run(conn, 'ROLLBACK TO begun')
            _run(conn, 'COMMIT')
    except sqlite3.ProgrammingError:  # another thread's
        raise
    except sqlite3.Error:
        return not conn.in_transaction  # SQLite may have rolled back by itself
    return True


def _run(conn: sqlite3.Connection, sql: str, *parameters: Any) -> sqlite3.Cursor:
    """Past a subclass's own execute, which calls the guard."""
    return sqlite3.Connection.execute(conn, sql, *parameters)


def is_read_only(error: sqlite3.OperationalError) -> bool:
    """SQLITE_READONLY or one of its extended codes (low byte 8); Python 3.10 has no code, so the text."""
    code = getattr(error, 'sqlite_errorcode', None)
    return (code & 0xFF) == 8 if isinstance(code, int) else 'readonly' in str(error).lower()


def _is_hot(error: sqlite3.OperationalError) -> bool:
    """SQLITE_READONLY_ROLLBACK: a read-only connection met a journal that waits to be played back."""
    code = getattr(error, 'sqlite_errorcode', None)
    return code == 776 if isinstance(code, int) else is_read_only(error)


def _recovery(database: Path, private: Callable[[], Path], *more: str) -> list[str]:
    return [sys.executable, '-I', str(Path(__file__).with_name('sqlite_recovery.py')), os.path.abspath(database),
            str(private()), str(RECOVERY_SECONDS), *more]


def _play_back(database: Path, private: Callable[[], Path]) -> None:
    """By sqlite_recovery, a program of its own. 'database is locked': a reader or writer has it."""
    import subprocess  # rare: not at every hook's start
    try:
        ran = subprocess.run(_recovery(database, private), stdin=subprocess.DEVNULL, capture_output=True,
                             timeout=RECOVERY_SECONDS + 5, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        told = json.loads(ran.stdout) if ran.stdout.strip() else None
        why = ' '.join(ran.stderr.decode('utf-8', 'replace').split())[-300:] or 'it gave no answer'
    except (OSError, TypeError, ValueError, subprocess.SubprocessError) as error:  # TypeError: no `sys.executable`
        told, why = None, str(error)
    said: dict[str, str] = told if isinstance(told, dict) else {}
    result = said.get('result')
    if result == 'refused':
        raise ForeignJournal(Path(said['file']), said['why'])
    if result == 'read only':
        raise sqlite3.OperationalError(f"attempt to write a readonly database, whose journal waits: {said['why']}")
    if result == 'busy':
        raise sqlite3.OperationalError('database is locked')
    if result == 'shut':
        raise ForeignJournal(Path(f'{os.path.realpath(database)}-journal'), f"{NOT_FROM_HERE} ({said['why']})")
    if result not in ('done', 'none'):  # no other try: each may cost the user a copy of the database
        raise ForeignJournal(Path(f'{os.path.realpath(database)}-journal'),
                             f"could not be played back ({said.get('why', why)})")
    if result == 'done':
        print(f"{database}: {UNDONE}. The files as found: {said['kept']}",
              file=sys.stderr)


def undo_stopped_write(database: Path, private: Callable[[], Path]) -> None:
    """For a hook, which runs outside the sandbox that keeps a chat's command out of `private`. A live writer's journal
    is left alone, at once; so is one that is not to be played back: the next command says why. No turn waits for a
    large one: its program goes on alone."""
    import subprocess
    with contextlib.suppress(OSError, TypeError, ValueError, subprocess.SubprocessError):
        if os.path.getsize(f'{database}-journal'):
            subprocess.Popen(_recovery(database, private, str(HOOK_TRIES)), stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).wait(HOOK_WAITS)


def _is_locked(error: sqlite3.OperationalError) -> bool:
    """SQLITE_BUSY (5) or SQLITE_LOCKED (6)."""
    code = getattr(error, 'sqlite_errorcode', None)
    return (code & 0xFF) in (5, 6) if isinstance(code, int) else 'locked' in str(error).lower()


def places_of(database: Path) -> list[str]:
    """SQLite follows a linked database and looks for the journal beside the real one. It works the side files' names out
    once, as it opens the database: so does whoever holds a connection."""
    return list({os.path.abspath(database): None, os.path.realpath(database): None})


def foreign_journal(database: Path) -> Path | None:
    """The journal beside `database` that Sinter did not write: it has the closing mark, a second name, or is no plain
    file. None: none there, or an ordinary one. OSError: there and unreadable. One put there after this look: Guard."""
    return _foreign_at(places_of(database))


def _foreign_at(places: list[str]) -> Path | None:
    finish_held()  # its open journal is Sinter's own, whatever was put at its end
    return next((Path(journal) for journal in _journals(places) if _is_foreign(journal)), _linked_at(places))


def refuse_linked(places: list[str]) -> None:
    """Before each statement that takes a lock: an open connection too turns to WAL when the header says so."""
    _refuse(_linked_at, places)


def _refuse(look: Callable[[list[str]], Path | None], places: list[str]) -> None:
    try:
        found = look(places)
    except OSError as error:
        raise sqlite3.OperationalError(f'its journal could not be read: {error}') from error
    if found is not None:
        raise ForeignJournal(found)


def linked_beside(database: Path) -> Path | None:
    """A WAL side file with a second name or no plain file: SQLite writes its index into `-shm`, on a read-only open
    too, once the database's header says WAL. Limit: a link put there after this look."""
    return _linked_at(places_of(database))


def _linked_at(places: list[str]) -> Path | None:
    names = [place + end for place in places for end in ('-wal', '-shm')]
    return next((Path(name) for name in names if _is_foreign(name, reads_end=False)), None)


def _journals(places: list[str]) -> list[str]:
    return [place + '-journal' for place in places]


def _is_foreign(journal: str, reads_end: bool = True) -> bool:
    for tries_left in reversed(range(READ_TRIES)):
        try:
            found = os.lstat(journal)
            if not stat.S_ISREG(found.st_mode) or found.st_nlink > 1:
                return True
            if not reads_end:
                return False
            with _open_shared(journal) as file:
                file.seek(max(0, file.seek(0, os.SEEK_END) - len(CLOSING_MARK)))
                return file.read(len(CLOSING_MARK)) == CLOSING_MARK
        except FileNotFoundError:
            return False
        except OSError:
            if not tries_left:
                raise
            time.sleep(READ_PAUSE_SECONDS)
    raise AssertionError('unreachable')


def _open_shared(path: str) -> BinaryIO:
    """Open to read. Windows: its writer may still delete it meanwhile; Python's own open would refuse that, and the
    writer waits with the database locked (measured: half the commits under load)."""
    if sys.platform != 'win32':
        return open(path, 'rb')
    import msvcrt
    generic_read, share_all, open_existing = 0x80000000, 0x7, 3
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileW.argtypes = (ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32,
                                   ctypes.c_uint32, ctypes.c_void_p)
    kernel.CreateFileW.restype = ctypes.c_void_p
    handle = kernel.CreateFileW(path, generic_read, share_all, None, open_existing, 0, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    return os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY), 'rb')
