"""Session stores a rollback leaves newer than its code (j727 D1, D4): which stores, the schema the code knows, and the
backup each would go back to. Read only: every store and backup opens `mode=ro`. Never imports the sessions skill
(rollback undoes it); its rules are re-implemented here, pinned by tests/test_store_restore.py."""
import functools
import importlib.util
import json
import os
import re
import socket
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sinterlib import plan as planning
from sinterlib.config import posix

STORE_ITEM = 'skills/sessions/sessions_store.py'  # manifest id of the installed copy (config.skills_wanted)
FENCE_ITEM = 'skills/sessions/role_fence.py'
FENCE_CHECK = b'def store_newer('  # j732 D5b: the pre-push fence refuses powers on a newer store
DATABASE = ('.claude', 'session-roles', 'sessions.db')  # sessions_base.DATABASE
LOG_NAME = 'store-upgrades.jsonl'  # sessions_upgrade_log.LOG_NAME, beside the install record
SCHEMA_LINE = re.compile(rb'^SCHEMA_VERSION = ([0-9]+)', re.M)  # sessions_upgrade_log, role_fence: same rule
BUSY_SECONDS = 5  # sessions_store.BUSY_SECONDS: a read waits this long on a writer
PRE_UPGRADE = re.compile(r'pre-v([0-9]+)-([0-9]{4}-[0-9]{2}-[0-9]{2})(?:-([0-9]{4}))?\.db')  # backup_before_upgrade
ASIDE_GLOB = 'rolled-back-v*.db'
SIDE_FILES = ('-journal', '-wal')
CWD = Path.cwd  # seam: tests point it at a temp folder


@dataclass
class Store:
    path: Path
    version: int | None  # its user_version; None: could not be read (locked, a hot journal, not a database)
    backup: Path | None = None
    backup_version: int | None = None
    why: str = ''  # no backup: the reason
    elsewhere: bool = False  # no local record of the upgrade to its version


def schema_in(data: bytes | None) -> int | None:
    found = SCHEMA_LINE.search(data) if data else None
    return int(found.group(1)) if found else None


def read_only_uri(path: Path, mode: str = 'ro') -> str:
    """Absolute `mode=ro` (or `rw`: never creates the file) URI; a share gets an empty authority
    (outside_hook_core.read_only_uri's rule)."""
    uri = Path(os.path.abspath(path)).as_uri()
    if not uri.startswith('file:///'):
        uri = 'file:////' + uri[len('file://'):]
    return uri + f'?mode={mode}'


@functools.lru_cache(maxsize=1)
def _sqlite_journal():
    """This checkout's own file: a rollback changes the installed one."""
    file = Path(__file__).resolve().parents[1] / 'skills' / 'sessions' / 'skill' / 'sqlite_journal.py'
    spec = importlib.util.spec_from_file_location('sinter_sqlite_journal', file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def foreign_journal(path: Path) -> Path | None:
    """sqlite_journal's rule."""
    return _sqlite_journal().foreign_journal(path)


def journal_refused() -> type[sqlite3.OperationalError]:
    """What a guard raises for a journal the user looks at first."""
    return _sqlite_journal().ForeignJournal


def guard(path: Path):
    """sqlite_journal.Guard for a writing connection to `path`."""
    from sinterlib import placeholders
    module = _sqlite_journal()
    return module.Guard(path, read_only_uri(path), BUSY_SECONDS,
                        lambda: placeholders.state_base() / 'sinter' / module.RECOVERY_FOLDER)


def read_only(path: Path, timeout: float | None = None, mode: str = 'ro', **options) -> sqlite3.Connection:
    look = _sqlite_journal().linked_beside if mode == 'ro' else foreign_journal
    try:
        journal = look(path)
    except OSError as error:
        raise sqlite3.OperationalError(f'its journal could not be read: {error}') from error
    if journal is not None:
        raise sqlite3.OperationalError(f'{journal} was not written by Sinter: move it aside first')
    return sqlite3.connect(read_only_uri(path, mode), uri=True, isolation_level=None,
                           timeout=BUSY_SECONDS if timeout is None else timeout, **options)


def version_of(path: Path) -> int | None:
    """user_version, raw and read-only; None when it cannot be read."""
    try:
        conn = read_only(path)
        try:
            return conn.execute('PRAGMA user_version').fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error:
        return None


def checked(path: Path, pragma: str = 'quick_check') -> bool:
    try:
        conn = read_only(path)
        try:
            return conn.execute(f'PRAGMA {pragma}').fetchone()[0] == 'ok'
        finally:
            conn.close()
    except sqlite3.Error:
        return False


def change_counter(path: Path) -> bytes | None:
    """The header's file change counter (bytes 24-27): every commit in rollback-journal mode moves it."""
    try:
        with path.open('rb') as file:
            header = file.read(100)
    except OSError:
        return None
    return header[24:28] if len(header) == 100 else None


def log_entries(data: Path) -> list[dict]:
    try:
        text = planning.record_path(data).with_name(LOG_NAME).read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError):
        return []
    out = []
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and isinstance(entry.get('store'), str):
            out.append(entry)
    return out


def project_store(cwd: Path) -> Path | None:
    """The current folder's project store: the first `.claude/session-roles/sessions.db` at or above it."""
    for folder in (cwd, *cwd.parents):
        candidate = folder.joinpath(*DATABASE)
        if candidate.is_file():
            return candidate
    return None


def _key(path: Path) -> str:
    """One store, one key, however it is spelled (the skill logs resolve(); the walk may pass a junction or a mapped
    drive)."""
    try:
        return os.path.normcase(str(Path(path).resolve()))
    except OSError:
        return os.path.normcase(os.path.abspath(path))


def store_paths(data: Path, cwd: Path | None = None) -> list[Path]:
    """D1/D4: every store in the upgrade log that still exists, then the current folder's project store; each once."""
    found = [Path(entry['store']) for entry in log_entries(data)]
    here = project_store(CWD() if cwd is None else cwd)
    out, seen = [], set()
    for path in found + ([here] if here else []):
        if path.is_file() and _key(path) not in seen:
            seen.add(_key(path))
            out.append(path)
    return out


def mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def pre_upgrade_backups(store: Path) -> list[Path]:
    """`backup/pre-v<N>-<date>[-NNNN].db` beside the store, newest first by (date, suffix), tie by mtime."""
    folder = store.parent / 'backup'
    named = []
    for path in folder.glob('pre-v*.db') if folder.is_dir() else ():
        match = PRE_UPGRADE.fullmatch(path.name)
        if match and path.is_file():
            named.append(((match.group(2), int(match.group(3) or 0), mtime(path)), path))
    return [path for _, path in sorted(named, key=lambda each: each[0], reverse=True)]


def pick_backup(store: Path, target: int) -> tuple[Path | None, int | None, str]:
    """D1: the newest pre-upgrade backup at or below `target`, with no journal beside it, passing quick_check."""
    candidates = pre_upgrade_backups(store)
    if not candidates:
        return None, None, 'no pre-upgrade backup beside it'
    for path in candidates:
        if any(os.path.lexists(str(path) + side) for side in SIDE_FILES):
            continue
        found = version_of(path)
        if found is not None and 1 <= found <= target and checked(path):
            return path, found, ''
    return None, None, f'no pre-upgrade backup at or below schema {target} that reads clean (no journal beside it)'


def this_machine() -> str:
    return socket.gethostname().lower()  # sessions_upgrade_log writes the same


def elsewhere(store: Path, version: int, entries: list[dict]) -> bool:
    """D1: no local record of this store's upgrade to `version` on this machine: another machine may have written it."""
    host = this_machine()
    return not any(_key(Path(entry['store'])) == _key(store) and entry.get('to') == version
                   and entry.get('machine') == host for entry in entries)


def survey(data: Path, target: int, cwd: Path | None = None) -> list[Store]:
    """The stores newer than `target` (or unreadable), each with its backup or the reason it has none."""
    entries = log_entries(data)
    out = []
    for path in store_paths(data, cwd):
        version = version_of(path)
        if version is not None and version <= target:
            continue
        store = Store(path, version)
        if version is not None:
            store.backup, store.backup_version, store.why = pick_backup(path, target)
            store.elsewhere = elsewhere(path, version, entries)
        out.append(store)
    return out


def asides(data: Path, cwd: Path | None = None) -> list[Path]:
    """D5 redo: the `backup/rolled-back-*` copies beside each known store."""
    out = []
    for store in store_paths(data, cwd):
        folder = store.parent / 'backup'
        out += sorted(folder.glob(ASIDE_GLOB)) if folder.is_dir() else []
    return out


def when(path: Path) -> str:
    stamp = mtime(path)
    return datetime.fromtimestamp(stamp).strftime('%Y-%m-%d %H:%M') if stamp else 'unknown time'


def store_line(store: Store, target: int) -> str:
    """One plan line: store, from, to, backup, loss window; or why it stays as it is."""
    where = posix(store.path)
    if store.version is None:
        return f'  store {where}: cannot be read now (locked, a hot journal, or not a database): left as it is'
    if store.backup is None:
        return f'  store {where}: schema {store.version}, newer than {target}; {store.why}: left as it is'
    line = (f'  store {where}: schema {store.version} -> {store.backup_version} from backup/{store.backup.name}; '
            f'writes since {when(store.backup)} leave the store (kept in an aside copy beside it)')
    if store.elsewhere:
        line += ('; no local upgrade record: may be upgraded elsewhere; restoring loses those writes '
                 '(restored only with --include-elsewhere)')
    return line


def fence_warning(fence: bytes | None) -> list[str]:
    """D5b: the code rolled back to has a pre-push fence that does not check a newer store."""
    if fence is None or FENCE_CHECK in fence:
        return []
    return ['The code rolled back to predates the pre-push fence\'s store check: a store left newer than it is read '
            'without that check. Restore the stores, or install again soon.']
