"""A killed writer's journal, played back by Sinter: SQLite, asked to do it in place, takes whatever journal lies there at
that moment and deletes the file its end names. Here: the store and its journal are copied out under SQLite's own lock,
looked at and played back on the copy, and the result goes back through the handle that holds the lock. Any doubt:
nothing is written. The pair as found stays in the private folder until the next good daily backup (`forget`).
sqlite_journal.Guard starts this file as a program: on POSIX closing a handle drops every lock its process has on the file.
Limit: a folder of the path swapped between the opens of the store and of its journal."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import struct
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO

LOCK_AT, LOCK_SIZE = 0x40000000, 512  # SQLite's lock bytes
LARGEST = 1 << 28  # of a store, its journal and what comes of them: another chat may write both, in the user's disk
CHUNK = 1 << 16
KEPT = 5  # pairs per store, for the same reason: the oldest, nearest to the crash, and the newest
RENAME_TRIES, RENAME_WAIT = 10, 0.1  # seconds
CHECK_SECONDS = 10  # what lies in the store decides how long looking at it takes
UNFINISHED = '.part'  # a pair whose store was not written yet
JOURNAL_HEAD = struct.Struct('>8s5I')  # mark, records, nonce, the store's pages before, sector size, page size
JOURNAL_MARK = bytes.fromhex('d9d505f920a163d7')
DONE, NONE, BUSY, READ_ONLY, REFUSED, FAILED, SHUT = 'done', 'none', 'busy', 'read only', 'refused', 'failed', 'shut'


class Refused(Exception):
    """`file` is for the user to look at; the text says what is wrong with it."""

    def __init__(self, file: str, why: str) -> None:
        super().__init__(why)
        self.file = file


class Busy(Exception):
    """Another program has the store."""


class ReadOnly(Exception):
    """The store or its journal cannot be written here."""


class Shut(Exception):
    """The private folder cannot be written from here: a chat's command in a sandbox. Never another folder instead: one
    a chat can write is one another chat can."""


def recover(database: Path, private: Path, tries: int = 0) -> Path | None:
    """Plays `database`'s waiting journal back. The folder with the pair as found; None: the store was right as it was.
    `tries` (0: any number): a pair refused once, or tried that often, is left alone; hooks ask at every turn's end.
    Refused, Busy, ReadOnly, Shut: the store is as it was. OSError: that, or half written with its journal still waiting."""
    place = os.path.realpath(database)
    folder = folder_of(database, private)
    with _open_plain(place) as store, _locked(store):
        try:
            journal = _open_plain(place + '-journal')
        except FileNotFoundError:
            return None
        with journal:
            try:
                folder.mkdir(parents=True, exist_ok=True, mode=0o700)
                _tidy(folder)
                tried = folder.with_suffix('.tried')
                pair = ' '.join(f'{info.st_size} {info.st_mtime_ns} {info.st_ino}'
                                for info in (os.fstat(store.fileno()), os.fstat(journal.fileno())))
                times = _times(tried, pair) + 1
                if tries and times > tries:
                    _drop_if_empty(folder)
                    return None
                tried.write_text(f'{times} {pair}', encoding='utf-8')
                stamp = datetime.now(timezone.utc).strftime('%Y-%m-%d_%H%M%S_%f-')
                box = Path(tempfile.mkdtemp(prefix=stamp, suffix=UNFINISHED, dir=folder))
            except OSError as error:
                raise Shut(str(error)) from error
            is_kept = False
            try:
                found = box / 'sessions.db'
                _copy_out(store, found, place)
                _copy_out(journal, box / 'journal-as-found', place + '-journal')
                played = _play_back(box, place + '-journal')
                if not _is_same(store, found):
                    raise Busy
                if not _is_same(store, played):
                    os.fsync(journal.fileno())  # it must outlast a power cut from here on
                    box = _renamed(box, box.with_suffix(''))
                    is_kept = True
                    _write_back(store, box / 'work' / played.name)
                journal.truncate(0)
                os.fsync(journal.fileno())
                tried.unlink(missing_ok=True)
            except Refused:
                with contextlib.suppress(OSError):
                    tried.write_text(f'{1 << 30} {pair}', encoding='utf-8')
                raise
            finally:
                shutil.rmtree(box / 'work' if is_kept else box, ignore_errors=True)
                _drop_if_empty(folder)
    return box if is_kept else None


def _times(tried: Path, pair: str) -> int:
    with contextlib.suppress(OSError, ValueError):
        times, _, known = tried.read_text(encoding='utf-8').partition(' ')
        return int(times) if known == pair else 0
    return 0


def _renamed(box: Path, name: Path) -> Path:
    for _ in range(RENAME_TRIES - 1):
        with contextlib.suppress(PermissionError):  # Windows: while a scanner has a file of it open
            return box.rename(name)
        time.sleep(RENAME_WAIT)
    return box.rename(name)


def _tidy(folder: Path) -> None:
    """What stopped recoveries left, and pairs past KEPT once one more comes. The caller holds the store's lock."""
    pairs = []
    for box in sorted(folder.iterdir()):
        if box.suffix == UNFINISHED:
            shutil.rmtree(box, ignore_errors=True)
        else:
            shutil.rmtree(box / 'work', ignore_errors=True)
            pairs.append(box)
    for old in pairs[1:max(1, len(pairs) - KEPT + 2)]:
        shutil.rmtree(old, ignore_errors=True)


def folder_of(database: Path, private: Path) -> Path:
    place = os.path.normcase(os.path.realpath(database))
    return private / hashlib.sha256(place.encode('utf-8', 'surrogatepass')).hexdigest()[:16]


def forget(database: Path, private: Path, before: float) -> None:
    """The pairs of `database` older than `before`: a good backup was begun then."""
    with contextlib.suppress(OSError):
        for box in folder_of(database, private).iterdir():
            if box.stat().st_mtime < before:
                shutil.rmtree(box, ignore_errors=True)
    _drop_if_empty(folder_of(database, private))


def _drop_if_empty(folder: Path) -> None:
    with contextlib.suppress(OSError):
        folder.rmdir()


def _open_plain(path: str) -> BinaryIO:
    """For reading and writing, unbuffered; Refused: a link, a second name, or no plain file."""
    is_writable = sys.platform == 'win32'  # refused there: held by a program that shares it with nobody, or just going
    try:
        named = os.lstat(path)
        if not stat.S_ISREG(named.st_mode) or named.st_nlink > 1:
            raise Refused(path, 'is a link or has a second name')
        is_writable = is_writable and not named.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY
        file = os.open(path, os.O_RDWR | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0))
    except FileNotFoundError:
        raise
    except OSError as error:
        raise (Busy if is_writable else ReadOnly)(str(error)) from error
    opened = os.fstat(file)
    if os.path.samestat(named, opened) and opened.st_nlink <= 1:
        return os.fdopen(file, 'r+b', buffering=0)
    os.close(file)
    raise Refused(path, 'is a link or has a second name')


@contextlib.contextmanager
def _locked(store: BinaryIO) -> Iterator[None]:
    """SQLite's exclusive lock, as it takes it to play a journal back: no reader, no writer."""
    if sys.platform == 'win32':
        import msvcrt

        def lock(kind: int) -> None:
            store.seek(LOCK_AT)
            msvcrt.locking(store.fileno(), kind, LOCK_SIZE)
        take, give = msvcrt.LK_NBLCK, msvcrt.LK_UNLCK
    else:
        import fcntl

        def lock(kind: int) -> None:
            fcntl.lockf(store.fileno(), kind, LOCK_SIZE, LOCK_AT)
        take, give = fcntl.LOCK_EX | fcntl.LOCK_NB, fcntl.LOCK_UN
    try:
        lock(take)
    except OSError as error:
        raise Busy from error
    try:
        yield
    finally:
        lock(give)


def _copy_out(source: BinaryIO, target: Path, name: str) -> None:
    source.seek(0)
    size = 0
    with target.open('xb') as copy:
        while part := source.read(CHUNK):
            size += len(part)
            if size > LARGEST:
                raise Refused(name, 'is too large to be played back')
            copy.write(part)
        copy.flush()
        os.fsync(copy.fileno())


def _play_back(box: Path, journal: str) -> Path:
    """The store as SQLite makes it from a copy of the pair in `box`, checked."""
    from sqlite_journal import FIRST_READ, NOT_OURS, foreign_journal
    work = box / 'work'
    work.mkdir()
    store = work / 'sessions.db'
    shutil.copyfile(box / 'sessions.db', store)
    shutil.copyfile(box / 'journal-as-found', work / 'sessions.db-journal')
    if foreign_journal(store) is not None:
        raise Refused(journal, NOT_OURS)
    with (work / 'sessions.db-journal').open('rb') as file:
        head = file.read(JOURNAL_HEAD.size)
    if len(head) == JOURNAL_HEAD.size:
        mark, _, _, pages, _, page_size = JOURNAL_HEAD.unpack(head)
        # SQLite makes the store that long at once; 0 = the store's own page size, at most 64 KB
        if mark == JOURNAL_MARK and pages * (page_size or 1 << 16) > LARGEST:
            raise Refused(journal, 'would make the store too large')
    try:
        with contextlib.closing(sqlite3.connect(store, isolation_level=None)) as conn:
            stop = threading.Timer(CHECK_SECONDS, conn.interrupt)
            stop.daemon = True
            stop.start()
            try:
                conn.execute(FIRST_READ).fetchone()
                conn.execute('PRAGMA ignore_check_constraints = ON')  # the store's own text, run once per row
                verdict = str(conn.execute('PRAGMA quick_check').fetchone()[0])
            finally:
                stop.cancel()
    except sqlite3.Error as error:
        verdict = str(error)
    if verdict != 'ok':
        raise Refused(journal, f'does not make the store sound again ({verdict.splitlines()[0]})')
    return store


def _is_same(store: BinaryIO, other: Path) -> bool:
    store.seek(0)
    with other.open('rb') as file:
        while True:
            part = file.read(CHUNK)
            if _read(store, CHUNK) != part:
                return False
            if not part:
                return True


def _write_back(store: BinaryIO, played: Path) -> None:
    """Only what differs. Stopped half-way: the journal still holds every page that was not right."""
    with played.open('rb') as file:
        at = 0
        while part := file.read(CHUNK):
            store.seek(at)
            if _read(store, len(part)) != part:
                store.seek(at)
                _write(store, part)
            at += len(part)
    store.truncate(at)
    os.fsync(store.fileno())


def _read(file: BinaryIO, size: int) -> bytes:
    """An unbuffered read may give less than there is."""
    parts = b''
    while len(parts) < size and (part := file.read(size - len(parts))):
        parts += part
    return parts


def _write(file: BinaryIO, data: bytes) -> None:
    rest = memoryview(data)
    while rest:
        rest = rest[file.write(rest):]


def main(database: str, private: str, tries: int = 0) -> dict[str, str]:
    """What sqlite_journal reads."""
    try:
        kept = recover(Path(database), Path(private), tries)
        return {'result': DONE, 'kept': str(kept)} if kept else {'result': NONE}
    except Refused as refused:
        return {'result': REFUSED, 'file': refused.file, 'why': str(refused)}
    except Busy:
        return {'result': BUSY}
    except ReadOnly as error:
        return {'result': READ_ONLY, 'why': str(error)}
    except Shut as error:
        return {'result': SHUT, 'why': str(error)}
    except (OSError, sqlite3.Error) as error:
        return {'result': FAILED, 'why': str(error)}


if __name__ == '__main__':
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # started with -I
    if len(sys.argv) > 3:  # its starter may be gone by then; what it leaves, the next one clears
        limit = threading.Timer(float(sys.argv[3]), os._exit, (3,))
        limit.daemon = True
        limit.start()
    print(json.dumps(main(sys.argv[1], sys.argv[2], *map(int, sys.argv[4:5]))))
