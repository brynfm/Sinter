"""Migrate's own store in its stamp folder (spec M3, M4 intro, M4.2, M4.8, M6): saved copies of shared files, the
state folder copy, the lists of what migrate made (created.json, new_dirs.json, bulk.json), the step record, end.json,
the hash listing rollback and --end show, and copy back.

Every write: a temp file beside the target, fsync, os.replace. A SQLite file (SQLITE_HEADER first) is never copied as
plain bytes nor opened in place: a scratch copy of it with its -wal and -journal is opened and copied through the
backup API (opening a WAL source can checkpoint it: a write under a folder migrate never writes). Its hash =
CONTENT_HASH: sha256 of its user_version and iterdump() text, so a checkpoint changes nothing (rev 5.1 M-2).
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Iterator

from sinterlib import config
from sinterlib.old_names import MIGRATED_MARK
from sinterlib.store_scan import foreign_journal

SQLITE_HEADER = b'SQLite format 3\x00'
SQLITE_SIDECARS = ('-wal', '-shm', '.lock')  # name endings: never hashed, never listed (rev 4.2 I-3)
SETTLED_SIDECARS = ('-wal', '-journal')  # beside the scratch copy: SQLite folds the -wal, rolls a hot -journal back
COPY_SKIPPED = (*SETTLED_SIDECARS, '-shm')  # never copied: settled into the backup-made copy (M-2)
CLI_VOLATILE = ('up-to-date-pins.json', 'blocklist.json', 'plugin-catalog-cache.json')  # Claude Code's own files in
# <claude>/plugins/: saved and copied back, never hashed nor listed (rev 5.1 I-5)
BULK_PATHS: dict[str, tuple[str, ...]] = {  # per state root, relative to its old state folder; moved, never copied (M-1)
    'claude': ('tests',),  # <claude>/<state>/tests/: test records per project
    'gemini': (),  # ~/.gemini/<state>/
    'local': ('pi/work', 'llama/*'),  # %LOCALAPPDATA%/<state>/ (Linux ~/.local/state/<state>/); `*` = every folder
}
NOT_COPIED: dict[str, tuple[str, ...]] = {'claude': ('notice',), 'gemini': (), 'local': ()}  # old folder keeps it (M4.1)
SAVED_DIR = 'saved'
SAVED_FILE = 'saved.json'
CREATED_FILE = 'created.json'
NEW_DIRS_FILE = 'new_dirs.json'
BULK_FILE = 'bulk.json'
RECORD_FILE = 'record.json'
END_FILE = 'end.json'
CLEANING_DIR = '.cleaning'  # in the migration folder: stamp folders clean is removing; a dot name, so no stamp (C-1)
INSTALLED_FILE = 'installed.json'  # copied last, just before the marker: the resolver switches on either (P24)
END_STEP = 'end'  # the step whose mark closes a run: a record without it = a half run (M7)
REPLACE_TRIES = 10
REPLACE_PAUSE_SECONDS = 0.05  # os.replace fails on Windows while another process has the target open
HASH_CHUNK = 1 << 20
BYTECODE_DIR, BYTECODE_SUFFIX = '__pycache__', '.pyc'  # Python's caches: pruned as empty (carry 9)
# CRASH_POINT step names inside this module (T9's STEPS use their own names):
CRASH_CREATED = 'store:created'  # 'after': created.json lists the path, nothing created yet
CRASH_NEW_DIR = 'store:new_dir'  # 'after': new_dirs.json lists the folder, not made yet
CRASH_BULK = 'store:bulk'  # 'after': bulk.json lists the move, not moved yet
CRASH_INSTALLED = 'store:installed'  # 'before': every other file copied and bulk moved; installed.json not copied
CRASH_MARKER = 'store:marker'  # 'before': installed.json copied; the marker not written


def _no_crash(step: str, when: str) -> None:
    """The default CRASH_POINT: nothing. Tests set one that raises SystemExit at a chosen (step, when)."""


CRASH_POINT: Callable[[str, str], None] = _no_crash  # (step, 'before' | 'after'); called through this module global


# --- writes and hashes ---

def _replace(source: str, target: Path) -> None:
    for attempt in range(REPLACE_TRIES):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == REPLACE_TRIES - 1:
                raise
            time.sleep(REPLACE_PAUSE_SECONDS)


def _fsync(path: str) -> None:
    with open(path, 'rb+') as handle:
        os.fsync(handle.fileno())


@contextlib.contextmanager
def _temp_beside(target: Path) -> Iterator[str]:
    """A temp file path beside `target`; the body fills it; then fsync and os.replace onto `target`."""
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp = tempfile.mkstemp(prefix=target.name + '.', suffix='.tmp', dir=target.parent)
    os.close(descriptor)
    try:
        yield temp
        _fsync(temp)
        _replace(temp, target)
    finally:
        for leftover in (temp, temp + '-wal', temp + '-shm', temp + '-journal'):
            if os.path.exists(leftover):
                os.unlink(leftover)


def write_atomic(path: Path, data: bytes) -> None:
    with _temp_beside(path) as temp:
        with open(temp, 'wb') as handle:
            handle.write(data)


def _write_json(path: Path, data) -> None:
    write_atomic(path, (json.dumps(data, indent=2) + '\n').encode('utf-8'))


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def is_sqlite(path: Path) -> bool:
    """A SQLite database: its header, or (an empty main file) a -wal beside it."""
    try:
        with open(path, 'rb') as handle:
            if handle.read(len(SQLITE_HEADER)) == SQLITE_HEADER:
                return True
    except OSError:
        return False
    return path.with_name(path.name + '-wal').is_file()


@contextlib.contextmanager
def _scratch_connection(path: Path) -> Iterator[sqlite3.Connection]:
    """A connection to a scratch copy of `path` with its SETTLED_SIDECARS: the source is never opened, so never
    checkpointed nor rolled back; a stale journal settles in the scratch folder."""
    with tempfile.TemporaryDirectory() as scratch:
        copy = Path(scratch) / path.name
        shutil.copyfile(path, copy)
        for sidecar in SETTLED_SIDECARS:
            beside = path.with_name(path.name + sidecar)
            if beside.is_file():
                shutil.copyfile(beside, copy.with_name(copy.name + sidecar))
        if foreign_journal(copy) is not None:  # the copy, which is the one played back: the source's may change
            raise SqliteCopyError(f'{path}-journal was not written by Sinter: move it aside, then run migrate again')
        connection = sqlite3.connect(copy)
        try:
            yield connection
        finally:
            connection.close()


class SqliteCopyError(OSError):
    """A SQLite file the backup API could not copy whose bytes alone could lose rows: the step stops (I4)."""


def _settled_sidecars(path: Path) -> list[Path]:
    """`path`'s SETTLED_SIDECARS holding bytes: data its main file alone lacks."""
    found = []
    for sidecar in SETTLED_SIDECARS:
        beside = path.with_name(path.name + sidecar)
        with contextlib.suppress(OSError):
            if beside.is_file() and beside.stat().st_size:
                found.append(beside)
    return found


def content_hash(path: Path) -> str:
    """sha256 of a SQLite file's user_version line and iterdump() text (its -wal included; equal across a checkpoint;
    user_version = the stores' layout gate, not in the dump), else of its bytes."""
    parts = [path]
    if is_sqlite(path):
        try:
            with _scratch_connection(path) as connection:
                user_version = connection.execute('PRAGMA user_version').fetchone()[0]
                text = f'user_version={user_version}\n' + '\n'.join(connection.iterdump())
            return hashlib.sha256(text.encode('utf-8')).hexdigest()
        except sqlite3.DatabaseError:
            parts += _settled_sidecars(path)  # a header but no readable database: its bytes and its sidecars' (I4)
    digest = hashlib.sha256()
    for part in parts:
        with open(part, 'rb') as handle:
            for chunk in iter(lambda: handle.read(HASH_CHUNK), b''):
                digest.update(chunk)
    return digest.hexdigest()


CONTENT_HASH: Callable[[Path], str] = content_hash  # every hash in this module goes through this name (test seam)


def _copy_sqlite(source: Path, target: Path) -> None:
    """`source` (WAL folded) into one file at `target` through the backup API; mtime kept."""
    with _temp_beside(target) as temp:
        with _scratch_connection(source) as reader:
            writer = sqlite3.connect(temp)
            try:
                reader.backup(writer)
            finally:
                writer.close()
        shutil.copystat(source, temp)


def _copy_file(source: Path, target: Path) -> None:
    """A SQLite file through the backup API, any other by shutil.copy2 (mtime kept); atomic either way. A failed
    backup falls back to the main file's bytes only when SQLite calls it no database and no -wal/-journal holds data;
    busy or locked (OperationalError) or a sidecar with data: SqliteCopyError, nothing written (bytes lose rows; I4)."""
    if is_sqlite(source):
        try:
            _copy_sqlite(source, target)
            return
        except sqlite3.DatabaseError as error:
            beside = _settled_sidecars(source)
            if isinstance(error, sqlite3.OperationalError) or beside:
                held = f'; {", ".join(path.name for path in beside)} holds rows its bytes lack' if beside else ''
                raise SqliteCopyError(f'{source}: SQLite could not copy it ({error}){held}: not copied') from error
    with _temp_beside(target) as temp:
        shutil.copy2(source, temp)


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink()


# --- path sets ---

def _norm(path: Path | str) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


class _PathSet:
    """Paths and everything under them."""

    def __init__(self, paths) -> None:
        self.roots = {_norm(path) for path in paths}

    def holds(self, path: Path | str) -> bool:
        norm = _norm(path)
        return any(norm == root or norm.startswith(root.rstrip(os.sep) + os.sep) for root in self.roots)

    def touches(self, path: Path | str) -> bool:
        """`path` in the set, or a folder holding one of its paths."""
        prefix = _norm(path).rstrip(os.sep) + os.sep
        return self.holds(path) or any(root.startswith(prefix) for root in self.roots)


def _bytecode(path: Path) -> bool:
    """Carry 9: a *.pyc right in a BYTECODE_DIR; Python writes it again (the notice hook runs without -B)."""
    return path.parent.name == BYTECODE_DIR and path.name.endswith(BYTECODE_SUFFIX)


def _not_hashed(path: Path, skipped: _PathSet) -> bool:
    """T13c-m3: _bytecode too, so new state gaining it after the first session never asks a typed yes."""
    return (skipped.holds(path) or path.name.endswith(SQLITE_SIDECARS) or _bytecode(path)
            or (path.name in CLI_VOLATILE and path.parent.name == 'plugins'))


def _hash_paths(root: Path, skipped: _PathSet) -> list[Path]:
    """The files under `root` (itself when a file or absent), minus skipped ones; skipped folders never entered.
    T13c-m5: never into a foreign tree: a link or junction folder (root too) never walked, a link file under `root`
    never hashed (config.is_link; os.walk enters a junction). A root file link stays: copy_back writes through it."""
    if _not_hashed(root, skipped):
        return []
    if not root.is_dir():
        return [root]
    if config.is_link(root):
        return []
    found = []
    for directory, folders, files in os.walk(root):
        here = Path(directory)
        folders[:] = sorted(name for name in folders
                            if not skipped.holds(here / name) and not config.is_link(here / name))
        found += [here / name for name in sorted(files)
                  if not _not_hashed(here / name, skipped) and not config.is_link(here / name)]
    return found


def _hash_or_none(path: Path) -> str | None:
    return CONTENT_HASH(path) if path.is_file() else None


def bulk_in(kind: str, old: Path) -> list[Path]:
    """Each BULK_PATHS entry for state root `kind` present under `old`; `<folder>/*` = every folder right under it."""
    return _present(old, BULK_PATHS[kind])


def not_copied_in(kind: str, old: Path) -> list[Path]:
    return _present(old, NOT_COPIED[kind])


def _present(old: Path, patterns: tuple[str, ...]) -> list[Path]:
    found = []
    for pattern in patterns:
        if pattern.endswith('/*'):
            parent = old / pattern[:-2]
            if parent.is_dir():
                found += sorted(child for child in parent.iterdir() if child.is_dir())
        elif (old / pattern).exists():
            found.append(old / pattern)
    return found


# --- saved copies (M3) ---

@dataclass
class SavedSources:
    files: list[Path] = field(default_factory=list)
    dirs: list[Path] = field(default_factory=list)  # copied whole: each file under one is a saved file
    sqlite: list[Path] = field(default_factory=list)
    roots: list[Path] = field(default_factory=list)  # write roots: an absent path's absent folders below one recorded


@dataclass
class SavedFile:
    path: str  # the live path
    present: bool
    size: int = 0  # absent: these stay empty
    sha256: str = ''  # CONTENT_HASH of the copy
    mtime: float = 0.0
    copy: str = ''  # relative to <stamp_dir>/saved/
    sqlite: bool = False  # from SavedSources.sqlite: a sessions.db rollback reverses by verb (verb_restored); absent
    # from a saved.json written before the field = False


@dataclass
class SavedSet:
    folder: Path  # the stamp folder: saved.json in it, copies under folder / SAVED_DIR
    files: dict[str, SavedFile]
    absent_dirs: list[str] = field(default_factory=list)  # absent at save: copy_back removes each when empty


def _absent_dirs(paths: Iterable[Path], roots: list[Path]) -> list[str]:
    """Review T13b I-3: each path's highest ancestor absent now, strictly below a write root (never a root, never past
    one). Install makes it (setup skill folder, notice copy); rollback removes it only when empty: never contents."""
    bounds = _PathSet(roots)
    found: dict[str, None] = {}
    for path in paths:
        top = None
        for parent in path.parents:
            if _norm(parent) in bounds.roots or not bounds.holds(parent) or os.path.lexists(parent):
                break
            top = parent
        if top is not None:
            found.setdefault(str(top))
    return list(found)


def save_copies(stamp_dir: Path, sources: SavedSources) -> SavedSet:
    """Each source copied under <stamp_dir>/saved/ by a flat name `<n><suffix>` (rev 5.1 M-6: long paths, drive
    letters), the live-path map in saved.json; a path absent now recorded absent, its absent folders below a write
    root in `absent_dirs`; -wal/-shm never copied. T13c-m5: a link or junction folder (a source too) never walked, a
    link file in a walked folder never saved: the listing never hashes, copy_back never writes, a foreign tree."""
    paths: dict[str, Path] = {}
    for path in [*sources.files, *sources.sqlite, *sources.dirs]:
        if path.is_dir():
            if config.is_link(path):
                continue
            for directory, folders, files in os.walk(path):
                here = Path(directory)
                folders[:] = sorted(name for name in folders if not config.is_link(here / name))
                for name in sorted(files):
                    if not name.endswith(COPY_SKIPPED) and not config.is_link(here / name):
                        paths.setdefault(str(here / name), here / name)
        else:
            paths.setdefault(str(path), path)
    copies = stamp_dir / SAVED_DIR
    copies.mkdir(parents=True, exist_ok=True)
    from_sqlite = _PathSet(sources.sqlite)
    files: dict[str, SavedFile] = {}
    for index, (key, path) in enumerate(paths.items()):
        if not path.is_file():
            files[key] = SavedFile(key, False, sqlite=from_sqlite.holds(key))
            continue
        status = path.stat()
        name = f'{index}{path.suffix}'
        _copy_file(path, copies / name)
        files[key] = SavedFile(key, True, status.st_size, CONTENT_HASH(copies / name), status.st_mtime, name,
                               from_sqlite.holds(key))
    absent = _absent_dirs((path for key, path in paths.items() if not files[key].present), sources.roots)
    _write_json(stamp_dir / SAVED_FILE, {'files': {key: asdict(entry) for key, entry in files.items()},
                                         'absent_dirs': absent})
    return SavedSet(stamp_dir, files, absent)


def read_saved(stamp_dir: Path) -> SavedSet | None:
    data = _read_json(stamp_dir / SAVED_FILE)
    if data is None:
        return None
    return SavedSet(stamp_dir, {key: SavedFile(**entry) for key, entry in data.get('files', {}).items()},
                    [str(path) for path in data.get('absent_dirs', [])])  # none in a saved.json from before the field


def verb_restored(saved: SavedSet) -> list[Path]:
    """The live paths of the saved SQLite entries: the sessions.db files rollback reverses by the rename-names verb
    (M6 step 2, M-7), rows written since migrate kept; never copied back nor listed: copy_back's and listing's skip."""
    return [Path(key) for key, entry in saved.files.items() if entry.sqlite]


def copy_back(saved: SavedSet, skip: list[Path]) -> list[str]:
    """M6 step 2: each saved file whose live CONTENT_HASH differs copied back (SQLite: its COPY_SKIPPED sidecars
    deleted first, then the backup API; others copy2, mtime kept); a path saved absent and present now deleted; then
    each `absent_dirs` folder pruned (_prune_empty). A path under `skip` (or a folder holding one) never written nor
    deleted: pass verb_restored(saved). Returns the paths written or removed; a second run writes nothing."""
    skipped = _PathSet(skip)
    written = []
    for key, entry in saved.files.items():
        live = Path(key)
        if skipped.touches(live):
            continue
        if not entry.present:
            if live.exists() or live.is_symlink():
                _remove(live)
                written.append(key)
            continue
        if live.is_file() and CONTENT_HASH(live) == entry.sha256:
            continue
        copy = saved.folder / SAVED_DIR / entry.copy
        if live.exists() and not live.is_file():
            _remove(live)
        if is_sqlite(copy):
            for sidecar in COPY_SKIPPED:
                live.with_name(live.name + sidecar).unlink(missing_ok=True)
        _copy_file(copy, live)
        written.append(key)
    for folder in sorted(saved.absent_dirs, key=lambda key: len(Path(key).parts), reverse=True):
        if not skipped.touches(folder):
            written += _prune_empty(Path(folder))
    return written


def _prune_empty(folder: Path) -> list[str]:
    """`folder` and each folder under it, deepest first, removed only when empty: a file anywhere keeps its folders.
    Carry 9: a BYTECODE_DIR holding only *.pyc files counts as empty. Carry 12: never into a link or junction
    (config.is_link; os.walk enters a junction): one found keeps the folders holding it."""
    if config.is_link(folder) or not folder.is_dir():
        return []
    try:
        children = sorted(folder.iterdir())
    except OSError:
        return []
    removed = []
    for child in children:
        if not config.is_link(child) and child.is_dir():
            removed += _prune_empty(child)
    if folder.name == BYTECODE_DIR:
        removed += _drop_bytecode(folder)
    try:
        os.rmdir(folder)  # refused unless empty
    except OSError:
        return removed
    return [*removed, str(folder)]


def _drop_bytecode(folder: Path) -> list[str]:
    """Each *.pyc in `folder` deleted when plain *.pyc files are all it holds (Python writes them again); else none."""
    try:
        entries = sorted(folder.iterdir())
    except OSError:
        return []
    if not all(_bytecode(entry) and not config.is_link(entry) and entry.is_file() for entry in entries):
        return []
    for entry in entries:
        entry.unlink()
    return [str(entry) for entry in entries]


# --- lists of what migrate made (M4 intro) ---

class _PathList:
    """A list of paths in one JSON file of the stamp folder; each add written (temp, fsync, replace) before the act
    it announces, then CRASH_POINT(<its step>, 'after')."""
    FILE = ''
    CRASH = ''

    def __init__(self, stamp_dir: Path) -> None:
        self.folder = stamp_dir
        self.path = stamp_dir / self.FILE

    def paths(self) -> list[Path]:
        data = _read_json(self.path) or {}
        return [Path(item) for item in data.get('paths', [])]

    def add(self, path: Path) -> None:
        """Refuses a path already present (ValueError, nothing appended: rev 5.1 I-2): never listed as made here."""
        if path.exists() or path.is_symlink():
            raise ValueError(f'{path} is already there: migrate never lists what it did not make')
        listed = [str(item) for item in self.paths()]
        if str(path) not in listed:
            _write_json(self.path, {'paths': [*listed, str(path)]})
        CRASH_POINT(self.CRASH, 'after')


class CreatedList(_PathList):
    """created.json: every path migrate or its CLI calls make, besides new state folders (NewDirs); no hashes."""
    FILE = CREATED_FILE
    CRASH = CRASH_CREATED


class NewDirs(_PathList):
    """new_dirs.json: each new state folder migrate made (rev 5.1 C-1); only rollback's new_dirs step removes them."""
    FILE = NEW_DIRS_FILE
    CRASH = CRASH_NEW_DIR


class BulkList:
    """bulk.json: (old, new) per bulk move, written before the move."""

    def __init__(self, stamp_dir: Path) -> None:
        self.folder = stamp_dir
        self.path = stamp_dir / BULK_FILE

    def moves(self) -> list[tuple[Path, Path]]:
        data = _read_json(self.path) or {}
        return [(Path(old), Path(new)) for old, new in data.get('moves', [])]

    def add(self, old: Path, new: Path) -> None:
        moves = [[str(one), str(other)] for one, other in self.moves()]
        if [str(old), str(new)] not in moves:
            _write_json(self.path, {'moves': [*moves, [str(old), str(new)]]})
        CRASH_POINT(CRASH_BULK, 'after')


def move_bulk(old: Path, new: Path, bulk: BulkList) -> None:
    """Same-volume rename, bulk.json first. `new` present: old's entries merged in (same file in both: newer kept,
    the older one left where it is; a linked folder on either side never entered, left where it is: T9-M7), no
    bulk.json entry: merge not undone, rollback never moves it (rev 5.2 M-11)."""
    if not old.exists():
        return
    if new.exists():
        _merge(old, new)
        return
    bulk.add(old, new)
    new.parent.mkdir(parents=True, exist_ok=True)
    os.rename(old, new)


def _merge(source: Path, target: Path) -> None:
    for child in sorted(source.iterdir()):
        there = target / child.name
        if not there.exists():
            os.rename(child, there)
        elif config.is_link(child) or config.is_link(there):
            continue  # entering would empty or write a foreign folder
        elif child.is_dir() and there.is_dir():
            _merge(child, there)
        elif child.is_file() and there.is_file() and child.stat().st_mtime > there.stat().st_mtime:
            _replace(str(child), there)
    with contextlib.suppress(OSError):
        source.rmdir()  # only when emptied


# --- state copy (M4.2) ---

def copy_state(old: Path, new: Path, bulk: list[Path], skip: list[Path], created: CreatedList) -> None:
    """Copy one state folder old -> new minus `bulk` and `skip` (copy2, mtimes kept; SQLite by the backup API; -wal and
    -shm never), then move each `bulk` path to its place under `new` (move_bulk, bulk.json in the stamp folder), then
    installed.json, then MIGRATED_MARK holding the stamp id, last (rev 5.1 C-2, M-4; P24). `new` absent: listed in
    new_dirs.json before it is made, never in created.json (C-1); `new` holding only tests/: each top-level child made
    is listed in created.json first, the tests/ there never. Writes under `old` only by the bulk moves."""
    if not old.is_dir():
        raise ValueError(f'{old}: no state folder to copy')
    stamp_dir = created.folder
    held = new.exists()
    if held:
        others = sorted(child.name for child in new.iterdir() if child.name != 'tests')
        if others:
            raise ValueError(f'{new} holds {", ".join(others)}: only tests/ may be there before the copy')
    else:
        NewDirs(stamp_dir).add(new)
        new.mkdir(parents=True)

    def make(target: Path) -> None:  # a top-level child of a folder that was there: listed before it is made
        if held and target.parent == new:
            created.add(target)

    excluded = _PathSet([*bulk, *skip])
    record = old / INSTALLED_FILE
    for directory, folders, files in os.walk(old):
        here = Path(directory)
        folders[:] = sorted(name for name in folders if not excluded.holds(here / name))
        into = new / here.relative_to(old)
        for name in folders:
            make(into / name)
            (into / name).mkdir()
        for name in sorted(files):
            source = here / name
            if source == record or name.endswith(COPY_SKIPPED) or excluded.holds(source):
                continue
            make(into / name)
            _copy_file(source, into / name)
    moves = BulkList(stamp_dir)
    for path in bulk:
        move_bulk(path, new / path.relative_to(old), moves)
    CRASH_POINT(CRASH_INSTALLED, 'before')
    if record.is_file():
        make(new / INSTALLED_FILE)
        _copy_file(record, new / INSTALLED_FILE)
    CRASH_POINT(CRASH_MARKER, 'before')
    make(new / MIGRATED_MARK)
    write_atomic(new / MIGRATED_MARK, stamp_dir.name.encode('utf-8'))


def stamp_folders(migration: Path) -> list[Path]:
    """The stamp folders in the migration folder, sorted. A dot-folder (CLEANING_DIR) is none: rollback, end, clean,
    half runs, plan and apply never take what clean has started removing (review T10b C-1)."""
    if not migration.is_dir():
        return []
    return sorted(each for each in migration.iterdir() if each.is_dir() and not each.name.startswith('.'))


# --- step record (M7) ---

class Record:
    """record.json: a done mark per step (written after the step's acts), old_dirs (each old state folder, written
    before its copy: rev 5.1 C-3), names (R4: each renamed name, old -> new)."""

    def __init__(self, stamp_dir: Path) -> None:
        self.folder = stamp_dir
        self.path = stamp_dir / RECORD_FILE

    def _data(self) -> dict:
        data = _read_json(self.path) or {}
        return {'done': list(data.get('done', [])), 'old_dirs': list(data.get('old_dirs', [])),
                'names': dict(data.get('names', {}))}

    def mark(self, step: str) -> None:
        data = self._data()
        if step not in data['done']:
            data['done'].append(step)
        _write_json(self.path, data)

    def done(self, step: str) -> bool:
        return step in self._data()['done']

    def half_run(self) -> bool:
        return self.path.is_file() and not self.done(END_STEP)

    @property
    def old_dirs(self) -> list[Path]:
        return [Path(item) for item in self._data()['old_dirs']]

    def add_old_dir(self, path: Path) -> None:
        data = self._data()
        if str(path) not in data['old_dirs']:
            data['old_dirs'].append(str(path))
        _write_json(self.path, data)

    @property
    def names(self) -> dict[str, str]:
        return self._data()['names']

    @names.setter
    def names(self, names: dict[str, str]) -> None:
        data = self._data()
        data['names'] = dict(names)
        _write_json(self.path, data)


# --- end.json and the listing (M4.8, M6, M9) ---

@dataclass
class End:
    time: str
    hashes: dict[str, str | None]  # path -> CONTENT_HASH; None = absent then
    install_commit: str | None = None  # the commit the migration install wrote (M9 (b)); rollback checks it (M-8)


def _time_text(now) -> str:
    return now.isoformat(timespec='seconds') if isinstance(now, datetime) else str(now)


def _skipped(stamp_dir: Path, skip) -> _PathSet:
    """`skip` plus every bulk.json new place: bulk is never hashed."""
    return _PathSet([*(skip or []), *(new for _, new in BulkList(stamp_dir).moves())])


def _walk(saved: SavedSet, created: CreatedList, new_dirs: list[Path], skip) -> tuple[list[Path], _PathSet]:
    """The listing's one set: each saved path's live file, each created path (files under created folders), every
    file under the new state folders and the folders absent at save (a file made there since the end shows, though
    rollback keeps it); minus skip, bulk.json new places, CLI_VOLATILE and SQLite sidecars. One file once, however
    many spellings reach it (_norm; T6-N2)."""
    skipped = _skipped(created.folder, skip)
    found: dict[str, Path] = {}
    for root in [*(Path(key) for key in saved.files), *created.paths(), *new_dirs,
                 *(Path(key) for key in saved.absent_dirs)]:
        for path in _hash_paths(root, skipped):
            found.setdefault(_norm(path), path)
    return list(found.values()), skipped


def write_end(stamp_dir: Path, saved: SavedSet, created: CreatedList, new_dirs: list[Path], skip: list[Path],
              now) -> End:
    """end.json: the time and CONTENT_HASH of every file the listing walks (absent -> None). Keeps a recorded
    install_commit (F9 and --end write again)."""
    paths, _ = _walk(saved, created, new_dirs, skip)
    before = read_end(stamp_dir)
    end = End(_time_text(now), {str(path): _hash_or_none(path) for path in paths},
              before.install_commit if before else None)
    _write_json(stamp_dir / END_FILE, asdict(end))
    return end


def read_end(stamp_dir: Path) -> End | None:
    data = _read_json(stamp_dir / END_FILE)
    if data is None:
        return None
    return End(str(data.get('time', '')), dict(data.get('hashes', {})), data.get('install_commit'))


def update_end(stamp_dir: Path, paths: list[Path], now, install_commit: str | None = None) -> End:
    """M9 (b): only the entries for `paths` (files under a given folder included; one gone -> None) change; every
    other entry kept, so a foreign write before it stays listed. A path naming a key in another case (_norm equal)
    updates that key, never a second one. `install_commit` recorded when given."""
    end = read_end(stamp_dir)
    if end is None:
        raise ValueError(f'{stamp_dir / END_FILE} is missing: no end to update')
    skipped = _skipped(stamp_dir, [])
    hashes = dict(end.hashes)
    keys = {_norm(key): key for key in hashes}
    for root in paths:
        under = _PathSet([root])
        for key in [key for key in hashes if under.holds(key) and not Path(key).exists()]:
            hashes[key] = None
        for path in _hash_paths(root, skipped):
            hashes[keys.setdefault(_norm(path), str(path))] = _hash_or_none(path)
    updated = End(_time_text(now), hashes, install_commit if install_commit is not None else end.install_commit)
    _write_json(stamp_dir / END_FILE, asdict(updated))
    return updated


def listing(saved: SavedSet, created: CreatedList, new_dirs: list[Path], end: End | None,
            skip: list[Path]) -> list[str]:
    """M6: the files rollback would lose. One hash walk (_walk); listed = hash differs from end.json, absent from
    end.hashes, or hashed there and gone now; no mtime rule. No end.json = []. Sorted, absolute. `skip` required:
    verb_restored(saved) at least (the verb keeps those rows). end.hashes looked up by _norm: a key update_end wrote
    in another spelling is the same file (T6-N2)."""
    if end is None:
        return []
    paths, skipped = _walk(saved, created, new_dirs, skip)
    ends = {_norm(key): key for key in end.hashes}
    current = {_norm(path): (str(path), _hash_or_none(path)) for path in paths}  # norm -> (shown path, hash now)
    for norm, key in ends.items():
        if norm not in current and not _not_hashed(Path(key), skipped):
            current[norm] = (key, _hash_or_none(Path(key)))
    listed = [shown for norm, (shown, now_hash) in current.items()
              if (end.hashes[ends[norm]] != now_hash if norm in ends else now_hash is not None)]
    return sorted(listed)


def format_listed(paths: list[str]) -> str:
    """The --check stdout protocol (rev 5.1 I-9): `LISTED <n>`, then one `  - <path>` line each."""
    return '\n'.join([f'LISTED {len(paths)}', *(f'  - {path}' for path in paths)])
