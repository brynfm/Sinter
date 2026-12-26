"""Test records a Codex chat left in its own tree, copied into the project's record folder. Such a record is written
inside Codex's sandbox, so the chat can forge every word of it: MARK says so on each line, set here and never read from
the line, and a marked line proves nothing (testing_records.read_records leaves it out).
fold() runs in Codex's SessionStart hook, outside the sandbox, on a file the chat wrote. Stdlib leaf: the launcher loads
this file alone; testing_records and testing_sandbox build on it."""
from __future__ import annotations

import contextlib
import json
import os
import re
import stat
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Sequence

if sys.platform == 'win32':
    import msvcrt
else:
    import fcntl

RUNS_FILE = 'runs.jsonl'
WRITE_LOCK = 'records.lock'  # held for a moment by whoever writes a record file
WRITE_WAIT_SECONDS = 5.0
TRIM_DAYS = 90
CLOCK_SKEW = timedelta(minutes=5)
MARK = 'sandbox'
SANDBOX_KIND = 'sandbox-'  # leads a marked line's kind: a testing.py that knows no MARK skips the kind
TREE_PARTS = ('.claude', 'session-roles', 'tests')  # under the tree the chat works in
TREE_BYTES = 1024 * 1024  # the newest whole lines within these
FOLD_LINES = 200          # and at most this many a time: a chat never swells the project's record
MARKED_LINES = 2000       # nor in all: with this many marked lines in the record fold adds none
FOLD_WAIT_SECONDS = 1.0   # a busy record: the next start folds
LINK_TAGS = (0xA0000003, 0xA000000C)  # Windows: junction, symbolic link (a cloud folder's own tag is no link)


def is_marked(line: Mapping[str, Any]) -> bool:
    """A line from inside Codex's sandbox: any MARK value but a plain false, or a kind of its own."""
    kind = line.get('kind')
    return line.get(MARK, False) is not False or isinstance(kind, str) and kind.startswith(SANDBOX_KIND)


def marked(line: Mapping[str, Any]) -> dict[str, Any]:
    kind = line.get('kind')
    own = {'kind': SANDBOX_KIND + plain_kind(kind)} if isinstance(kind, str) else {}
    return {**line, **own, MARK: True}


def plain_kind(kind: str) -> str:
    return kind.removeprefix(SANDBOX_KIND)


def record_key(main: Path) -> str:
    return re.sub(r'[^A-Za-z0-9]', '-', os.path.normcase(os.path.realpath(main)))


# --- writing a record file -------------------------------------------------------------------------------------------

@contextlib.contextmanager
def one_at_a_time(path: Path, wait_seconds: float, ask_seconds: float = 0.02) -> Iterator[bool | None]:
    """Holds an OS lock on `path` for the block (True); it ends with its process. False: another still holds it after
    `wait_seconds`. None: `path` cannot be opened, nobody can be kept out there."""
    held, mine = None, None
    try:
        held = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        until = time.monotonic() + wait_seconds
        while True:
            try:
                if sys.platform == 'win32':
                    msvcrt.locking(held, msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                mine = True
                break
            except OSError:
                if time.monotonic() >= until:
                    mine = False
                    break
                time.sleep(ask_seconds)
    except OSError:
        pass
    try:
        yield mine
    finally:
        if held is not None:
            with contextlib.suppress(OSError):
                if sys.platform == 'win32':  # Windows frees a closed handle's lock only when it gets to it
                    msvcrt.locking(held, msvcrt.LK_UNLCK, 1)
            os.close(held)


def append_chunks(folder: Path, chunks: Sequence[bytes]) -> bool:
    """One os.write per chunk (whole lines) on an O_APPEND handle; False when the record cannot be written. The caller
    holds WRITE_LOCK."""
    path = Path(folder) / RUNS_FILE
    try:
        lead = b''
        if path.exists():
            with open(path, 'rb') as existing:  # a torn last line has no newline: start a line of our own
                if existing.seek(0, os.SEEK_END) > 0:
                    existing.seek(-1, os.SEEK_END)
                    lead = b'' if existing.read(1) == b'\n' else b'\n'
        handle = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, 'O_BINARY', 0), 0o644)
        try:
            for chunk in chunks:
                os.write(handle, lead + chunk)
                lead = b''
        finally:
            os.close(handle)
    except OSError:
        return False
    return True


# --- reading a file the chat wrote -----------------------------------------------------------------------------------

def is_link(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or getattr(info, 'st_reparse_tag', 0) in LINK_TAGS


def _own_file(info: os.stat_result) -> bool:
    """A plain file with one name: a second name could be another folder's file."""
    return stat.S_ISREG(info.st_mode) and not is_link(info) and info.st_nlink == 1


def _open_plain(tree: Path) -> int:
    """The tree's RUNS_FILE, open for reading; OSError when it or a folder on the way is a link, or it is no plain
    file. The chat may swap a part meanwhile: where the system can, each part is opened from the one before it."""
    flags = os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0)
    if os.open in os.supports_dir_fd and hasattr(os, 'O_NOFOLLOW'):
        inside = os.open(tree, os.O_RDONLY | os.O_DIRECTORY)
        try:
            for part in TREE_PARTS:
                deeper = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=inside)
                os.close(inside)
                inside = deeper
            handle = os.open(RUNS_FILE, flags | os.O_NOFOLLOW, dir_fd=inside)
        finally:
            os.close(inside)
        fits = _own_file(os.fstat(handle))
    else:
        def plain() -> bool:
            folders = [Path(tree, *TREE_PARTS[:count]) for count in range(1, len(TREE_PARTS) + 1)]
            return not any(is_link(os.lstat(folder)) for folder in folders) and _own_file(os.lstat(path))

        path = Path(tree, *TREE_PARTS, RUNS_FILE)
        if not plain():
            raise OSError(f'{path} is no plain file')
        handle = os.open(path, flags)
        fits = plain() and os.path.samestat(os.fstat(handle), os.lstat(path))  # swapped while it was opened
    if not fits:
        os.close(handle)
        raise OSError(f'{RUNS_FILE} is no plain file')
    return handle


def tree_lines(tree: Path) -> list[dict[str, Any]]:
    """The objects of the tree's own record, newest TREE_BYTES, each marked here whatever it says; [] when there is
    none, or a link on the way."""
    try:
        with os.fdopen(_open_plain(Path(tree)), 'rb') as source:
            skipped = max(0, source.seek(0, os.SEEK_END) - TREE_BYTES)
            source.seek(skipped)
            data = source.read(TREE_BYTES)
    except (OSError, ValueError):
        return []
    rows = data.split(b'\n')[1 if skipped else 0:]
    return [marked(line) for row in rows if (line := parsed(row)) is not None]


def parsed(row: bytes) -> dict[str, Any] | None:
    try:
        line = json.loads(row.decode('utf-8'))
    except (ValueError, RecursionError):  # torn, not JSON, not UTF-8, nested to break the parser
        return None
    return line if isinstance(line, dict) else None


# --- what fold keeps -------------------------------------------------------------------------------------------------

def _text(most: int) -> Callable[[Any], bool]:
    return lambda value: isinstance(value, str) and 0 < len(value) <= most and value.isprintable()


def _whole(value: Any) -> bool:
    return type(value) is int and abs(value) < 2 ** 32


def _seconds(value: Any) -> bool:
    return type(value) in (int, float) and 0 <= value <= 30 * 86400  # false for nan and inf; never made a float


def _flag(value: Any) -> bool:
    return isinstance(value, bool)


# kind -> the keys a kept line may hold; the first ones a line cannot do without (NEEDED)
KEYS: dict[str, dict[str, Callable[[Any], bool]]] = {
    'run': {'target': _text(100), 'passed': _flag, 'head': _text(64), 'seconds': _seconds, 'exit': _whole,
            'reason': _text(200)},
    'job-run': {'job': _text(40), 'clean': _flag, 'head': _text(64), 'base': _text(64)}}
NEEDED = 2


def moment_of(value: Any) -> datetime | None:
    if not isinstance(value, str) or not 0 < len(value) <= 40:
        return None
    try:
        moment = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def kept(line: Mapping[str, Any], now: datetime) -> dict[str, Any] | None:
    """What stays of a tree's line, marked; None: nothing (an unknown kind, no time or one ahead of `now` or past
    TRIM_DAYS, which the record's own trim would take out for the next start to add again). Never raises: a line made
    to break this drops itself, never the lines beside it."""
    try:
        return _kept(line, now)
    except Exception:  # noqa: BLE001
        return None


def _kept(line: Mapping[str, Any], now: datetime) -> dict[str, Any] | None:
    kind = plain_kind(line['kind']) if isinstance(line.get('kind'), str) else None
    keys = KEYS.get(kind)
    moment = moment_of(line.get('time'))
    if keys is None or moment is None or not now - timedelta(days=TRIM_DAYS) < moment <= now + CLOCK_SKEW:
        return None
    found = {key: line[key] for key, fits in keys.items() if key in line and fits(line[key])}
    if any(key not in found for key in list(keys)[:NEEDED]):
        return None
    return marked({'kind': kind, 'time': moment.strftime('%Y-%m-%dT%H:%M:%SZ'), **found})


def _new_lines(tree: Path, now: datetime) -> list[dict[str, Any]]:
    return [line for raw in tree_lines(tree) if (line := kept(raw, now)) is not None][-FOLD_LINES:]


def fold(tree: Path, folder: Path, now: datetime | None = None) -> int:
    """Adds the tree's new run lines to `folder`'s RUNS_FILE, in one write; how many. Never raises, never twice the
    same line."""
    try:
        moment = datetime.now(timezone.utc) if now is None else now
        lines = _new_lines(tree, moment)
        if not lines:
            return 0
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        with one_at_a_time(folder / WRITE_LOCK, FOLD_WAIT_SECONDS) as mine:
            if not mine:
                return 0
            texts = dict.fromkeys(json.dumps(line) for line in lines)
            try:
                rows = (folder / RUNS_FILE).read_bytes().split(b'\n')
            except FileNotFoundError:
                rows = []
            # only marked rows are parsed: the record is large, and this runs at every start of a chat
            there = [json.dumps(line) for row in rows if f'"{MARK}"'.encode() in row
                     and (line := parsed(row)) is not None and is_marked(line)]
            room = MARKED_LINES - len(there)
            new = [text for text in texts if text not in there][-room:] if room > 0 else []
            written = bool(new) and append_chunks(folder, [''.join(f'{text}\n' for text in new).encode('ascii')])
        return len(new) if written else 0
    except Exception:  # noqa: BLE001  a chat's start never fails for a record
        return 0


def is_folded(tree: Path, folder: Path, now: datetime) -> bool:
    """Every line fold takes from the tree stands in `folder`'s RUNS_FILE. For a caller about to delete the tree: fold
    says nothing of a write that failed."""
    lines = _new_lines(tree, now)
    try:
        there = set((Path(folder) / RUNS_FILE).read_bytes().split(b'\n')) if lines else set()
    except OSError:
        return False
    return all(json.dumps(line).encode('ascii') in there for line in lines)
