"""Migrate's store (plan j285 T6; spec M3, M4 intro, M4.2, M4.8, M6): saved copies, state copy, the lists of what
migrate made, end.json, the listing, copy back. Old-side state comes from old_home; every other name is neutral."""
import hashlib
import json
import os
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import pytest

from old_home import LLAMA_BUILD, LLAMA_MODEL, OldHome, TEST_SLUG, TOKENS_DB, WAL_ONLY_ROW, build_old_home
from sinterlib import config, migrate_store
from sinterlib.migrate_store import (
    BulkList, CLI_VOLATILE, CRASH_BULK, CRASH_CREATED, CRASH_INSTALLED, CRASH_MARKER, CRASH_NEW_DIR, CreatedList,
    END_STEP, NewDirs, Record, SQLITE_HEADER, SavedFile, SavedSources, bulk_in, copy_back, copy_state, format_listed,
    listing, move_bulk, not_copied_in, read_end, read_saved, save_copies, update_end, write_end)
from sinterlib.old_names import MIGRATED_MARK, MIGRATION_DIR, NEW_STATE, OLD_STATE

STAMP = '2026-12-06_120000'
NOW = datetime(2026, 12, 6, 12, 0, 0)
OLD_TIME = 1_600_000_000  # an mtime well before any test runs
MAIN_ROW = 'in the main file'
WAL_ROW = 'only in the write-ahead log'


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))
    return path


def _leave_wal_row(path: Path, row: str) -> None:
    """`row` written only to the -wal: the main file alone lacks it (the last close would fold it: put back)."""
    connection = sqlite3.connect(path, isolation_level=None)
    try:
        connection.execute('PRAGMA journal_mode = WAL')
        connection.execute('CREATE TABLE IF NOT EXISTS t (name TEXT)')
        connection.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        connection.execute('PRAGMA wal_autocheckpoint = 0')
        connection.execute('INSERT INTO t (name) VALUES (?)', (row,))
        main, wal = path.read_bytes(), path.with_name(path.name + '-wal').read_bytes()
    finally:
        connection.close()
    path.write_bytes(main)
    path.with_name(path.name + '-wal').write_bytes(wal)
    path.with_name(path.name + '-shm').unlink(missing_ok=True)


def _wal_db(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, isolation_level=None)
    try:
        connection.execute('CREATE TABLE t (name TEXT)')
        connection.execute('INSERT INTO t (name) VALUES (?)', (MAIN_ROW,))
    finally:
        connection.close()
    _leave_wal_row(path, WAL_ROW)
    return path


def _add_row(path: Path, row: str) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.execute('INSERT INTO t (name) VALUES (?)', (row,))
        connection.commit()
    finally:
        connection.close()


def _hot_journal_db(path: Path, work: Path, rows: int) -> None:
    """`path` torn mid-transaction, its hot -journal beside it: both copied from `work` after the cache spilled
    (journal synced, main file partly rewritten), the way a crashed writer leaves them."""
    work.mkdir(parents=True)
    live = work / path.name
    connection = sqlite3.connect(live, isolation_level=None)
    try:
        connection.execute('PRAGMA journal_mode = DELETE')
        connection.execute('CREATE TABLE t (name TEXT)')
        connection.executemany('INSERT INTO t (name) VALUES (?)', [(f'{MAIN_ROW} {n} {"x" * 200}',) for n in range(rows)])
        connection.execute('PRAGMA cache_size = 2')
        connection.execute('BEGIN')
        connection.execute("UPDATE t SET name = 'torn'")
        shutil.copyfile(live, path)
        shutil.copyfile(live.with_name(live.name + '-journal'), path.with_name(path.name + '-journal'))
        connection.execute('ROLLBACK')
    finally:
        connection.close()


def _rows(path: Path, table: str = 't') -> list[str]:
    connection = sqlite3.connect(path)
    try:
        return sorted(row[0] for row in connection.execute(f'SELECT name FROM {table}'))
    finally:
        connection.close()


def _bytes(*paths: Path) -> list[bytes]:
    return [path.read_bytes() for path in paths]


def _sidecars(path: Path) -> list[Path]:
    return [path.with_name(path.name + end) for end in ('-wal', '-shm') if path.with_name(path.name + end).exists()]


def _tree(folder: Path) -> dict[str, tuple[bytes, int]]:
    return {path.relative_to(folder).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns)
            for path in sorted(folder.rglob('*')) if path.is_file()}


def _crash_at(monkeypatch, step: str, when: str) -> None:
    def point(at: str, moment: str) -> None:
        if (at, moment) == (step, when):
            raise SystemExit(f'crash at {at} {moment}')
    monkeypatch.setattr(migrate_store, 'CRASH_POINT', point)


@pytest.fixture
def old_home(tmp_path) -> OldHome:
    built = build_old_home(tmp_path / 'machine')
    built.assert_old()
    return built


def _stamp(built: OldHome) -> Path:
    return built.claude / MIGRATION_DIR / STAMP


def _claude_state(built: OldHome) -> tuple[Path, Path]:
    return built.claude / OLD_STATE, built.claude / NEW_STATE


def _copy_claude(built: OldHome) -> tuple[Path, Path, CreatedList]:
    old, new = _claude_state(built)
    created = CreatedList(_stamp(built))
    copy_state(old, new, bulk_in('claude', old), not_copied_in('claude', old), created)
    return old, new, created


# --- saved copies ---

def test_save_copies_records_size_sha_mtime_and_absent(tmp_path):
    live = tmp_path / 'live'
    one = _write(live / 'a' / 'settings.json', '{"x": 1}')
    os.utime(one, (OLD_TIME, OLD_TIME))
    folder = live / 'plugins' / 'data' / 'p-oldp'
    inside = [_write(folder / 'state.json', '{}'), _write(folder / 'sub' / 'deep.txt', 'deep')]
    gone = live / 'b' / 'absent.json'
    stamp = tmp_path / 'stamp' / STAMP
    saved = save_copies(stamp, SavedSources(files=[one, gone], dirs=[folder], sqlite=[]))
    entry = saved.files[str(one)]
    assert entry.present and entry.size == one.stat().st_size and entry.mtime == one.stat().st_mtime
    assert entry.sha256 == hashlib.sha256(one.read_bytes()).hexdigest()
    assert (stamp / 'saved' / entry.copy).read_bytes() == one.read_bytes()
    assert saved.files[str(gone)] == SavedFile(str(gone), False, 0, '', 0.0, '')
    assert {str(path) for path in inside} <= set(saved.files)
    assert read_saved(stamp) == saved


def test_sqlite_saved_by_backup_api(tmp_path):
    database = _wal_db(tmp_path / 'live' / 'names.db')
    before = _bytes(database, database.with_name(database.name + '-wal'))
    stamp = tmp_path / 'stamp' / STAMP
    saved = save_copies(stamp, SavedSources(sqlite=[database]))
    copy = stamp / 'saved' / saved.files[str(database)].copy
    assert [path.name for path in (stamp / 'saved').iterdir()] == [copy.name]  # no -wal, no -shm
    assert copy.read_bytes().startswith(SQLITE_HEADER)
    assert _bytes(database, database.with_name(database.name + '-wal')) == before  # the source never opened
    assert _rows(copy) == sorted([MAIN_ROW, WAL_ROW])


def test_content_hash_equal_after_wal_checkpoint(tmp_path):
    database = _wal_db(tmp_path / 'names.db')
    before = _bytes(database)
    first = migrate_store.CONTENT_HASH(database)
    assert _bytes(database) == before and database.with_name(database.name + '-wal').is_file()  # hashing wrote nothing
    connection = sqlite3.connect(database)
    connection.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    connection.close()
    assert _bytes(database) != before
    assert migrate_store.CONTENT_HASH(database) == first


def test_content_hash_sees_user_version(tmp_path):
    database = _wal_db(tmp_path / 'names.db')
    first = migrate_store.CONTENT_HASH(database)
    connection = sqlite3.connect(database)
    connection.execute('PRAGMA user_version = 7')  # a layout gate: no row changes
    connection.close()
    assert migrate_store.CONTENT_HASH(database) != first


def test_saved_copies_flat_names_with_map(tmp_path):
    live = tmp_path / 'live'
    paths = [_write(live / 'one' / 'deep' / 'er' / 'settings.json', '1'), _write(live / 'two' / 'settings.json', '2'),
             _write(live / 'three' / 'key', '3')]
    stamp = tmp_path / 'stamp' / STAMP
    saved = save_copies(stamp, SavedSources(files=paths))
    copies = sorted((stamp / 'saved').iterdir())
    assert all(copy.is_file() for copy in copies) and len(copies) == len(paths)
    assert len({saved.files[str(path)].copy for path in paths}) == len(paths)
    mapped = json.loads((stamp / 'saved.json').read_text(encoding='utf-8'))['files']
    for path in paths:
        copy = saved.files[str(path)].copy
        assert '/' not in copy and '\\' not in copy and copy.split('.')[0].isdigit()
        assert mapped[str(path)]['copy'] == copy
        assert (stamp / 'saved' / copy).read_bytes() == path.read_bytes()


# --- state copy ---

def test_copy_state_keeps_mtimes_skips_bulk_and_notice(old_home):
    old, new = _claude_state(old_home)
    assert bulk_in('claude', old) == [old / 'tests'] and not_copied_in('claude', old) == [old / 'notice']
    before = _tree(old)
    _copy_claude(old_home)
    bulk = {rel: value for rel, value in before.items() if rel.startswith('tests/')}
    assert _tree(old) == {rel: value for rel, value in before.items() if rel not in bulk}  # only bulk left old
    copied = _tree(new)
    for rel, (data, mtime) in before.items():
        if rel.startswith('notice/') or rel.endswith(('-wal', '-shm')):
            assert rel not in copied
        elif rel != TOKENS_DB:
            assert copied[rel] == (data, mtime)
    assert copied[TOKENS_DB][1] == before[TOKENS_DB][1]
    assert {rel: value for rel, value in copied.items() if rel.startswith('tests/')} == bulk  # moved, once
    assert BulkList(_stamp(old_home)).moves() == [(old / 'tests', new / 'tests')]
    assert (new / MIGRATED_MARK).read_text(encoding='utf-8') == STAMP


def test_copy_state_sqlite_by_backup_api(old_home):
    old, new = _claude_state(old_home)
    sources = [old / TOKENS_DB, old / (TOKENS_DB + '-wal')]
    before = _bytes(*sources)
    _copy_claude(old_home)
    assert _sidecars(new / TOKENS_DB) == []
    assert (new / TOKENS_DB).read_bytes().startswith(SQLITE_HEADER)
    assert _bytes(*sources) == before
    assert WAL_ONLY_ROW[0] in _rows(new / TOKENS_DB, 'meta')


def test_unreadable_db_copied_as_bytes(old_home):
    old, new = _claude_state(old_home)
    broken = old / 'broken.db'
    broken.write_bytes(SQLITE_HEADER + bytes(4096))  # a valid header, no readable database, nothing beside it
    broken.with_name(broken.name + '-wal').write_bytes(b'')  # an empty log holds no rows
    _copy_claude(old_home)
    assert (new / 'broken.db').read_bytes() == broken.read_bytes() and _sidecars(new / 'broken.db') == []
    assert (new / MIGRATED_MARK).is_file()
    saved = save_copies(_stamp(old_home), SavedSources(sqlite=[broken]))
    broken.write_bytes(SQLITE_HEADER + bytes(8192))
    assert copy_back(saved, []) == [str(broken)]
    assert broken.read_bytes() == SQLITE_HEADER + bytes(4096)


@pytest.mark.parametrize('sidecar', ['-wal', '-journal'])
def test_unreadable_db_with_a_full_sidecar_never_byte_copied(old_home, sidecar):
    old, new = _claude_state(old_home)
    broken = old / 'broken.db'
    broken.write_bytes(SQLITE_HEADER + bytes(4096))
    broken.with_name(broken.name + sidecar).write_bytes(b'rows a byte copy of the main file would lose')
    with pytest.raises(migrate_store.SqliteCopyError, match='broken.db: SQLite could not copy it'):
        _copy_claude(old_home)
    assert not (new / 'broken.db').exists() and not (new / MIGRATED_MARK).exists()


def test_unreadable_db_hash_sees_its_sidecars(tmp_path):
    """The byte-hash fallback reads the -wal and -journal too: a change only there is listed, never missed (I4)."""
    broken = _write(tmp_path / 'broken.db', '')
    broken.write_bytes(SQLITE_HEADER + bytes(4096))
    alone = migrate_store.content_hash(broken)
    wal = broken.with_name(broken.name + '-wal')
    wal.write_bytes(b'first')
    first = migrate_store.content_hash(broken)
    wal.write_bytes(b'second')
    assert len({alone, first, migrate_store.content_hash(broken)}) == 3
    wal.unlink()
    assert migrate_store.content_hash(broken) == alone == hashlib.sha256(broken.read_bytes()).hexdigest()


def test_busy_wal_db_never_byte_copied(old_home, monkeypatch):
    """A backup that fails busy or locked on a valid WAL database stops the copy: bytes would lose WAL-only rows (I4)."""
    old, new = _claude_state(old_home)  # assert_old: WAL_ONLY_ROW lives only in tokens.db's -wal

    def busy(source, target):
        raise sqlite3.OperationalError('database is locked')

    monkeypatch.setattr(migrate_store, '_copy_sqlite', busy)
    with pytest.raises(migrate_store.SqliteCopyError, match='database is locked'):
        _copy_claude(old_home)
    assert not (new / TOKENS_DB).exists()


def test_busy_db_without_sidecars_never_byte_copied(tmp_path, monkeypatch):
    database = tmp_path / 'live' / 'names.db'
    database.parent.mkdir()
    connection = sqlite3.connect(database)
    connection.execute('CREATE TABLE t (name TEXT)')
    connection.commit()
    connection.close()

    def busy(source, target):
        raise sqlite3.OperationalError('database is busy')

    monkeypatch.setattr(migrate_store, '_copy_sqlite', busy)
    with pytest.raises(migrate_store.SqliteCopyError):
        migrate_store._copy_file(database, tmp_path / 'copy' / 'names.db')
    assert not (tmp_path / 'copy' / 'names.db').exists()


def test_copy_state_leaves_rollback_journal_behind(old_home, tmp_path):
    old, new = _claude_state(old_home)
    rows = 400
    _hot_journal_db(old / 'journal.db', tmp_path / 'work', rows)
    journal = old / 'journal.db-journal'
    before = _bytes(old / 'journal.db', journal)
    _copy_claude(old_home)
    assert not (new / 'journal.db-journal').exists()
    assert _bytes(old / 'journal.db', journal) == before  # the source never opened
    copied = _rows(new / 'journal.db')
    assert len(copied) == rows and all(row.startswith(MAIN_ROW) for row in copied)  # settled in the scratch copy


def test_copy_state_into_new_holding_tests_lists_children_only(old_home):
    old, new = _claude_state(old_home)
    own = _write(new / 'tests' / 'c--dev-newname' / 'record.jsonl', '{}\n')
    _copy_claude(old_home)
    listed = CreatedList(_stamp(old_home)).paths()
    assert sorted(listed) == sorted(child for child in new.iterdir() if child.name != 'tests')
    assert new / MIGRATED_MARK in listed and new / 'installed.json' in listed
    assert NewDirs(_stamp(old_home)).paths() == []
    assert own.is_file() and (new / 'tests' / TEST_SLUG / 'record.jsonl').is_file()


def test_merged_tests_not_in_bulk_list(old_home):
    old, new = _claude_state(old_home)
    _write(new / 'tests' / 'c--dev-newname' / 'record.jsonl', '{}\n')
    slugs = sorted(child.name for child in (old / 'tests').iterdir())
    _copy_claude(old_home)
    assert BulkList(_stamp(old_home)).moves() == []
    assert all((new / 'tests' / slug).is_dir() for slug in slugs)


def test_copy_state_writes_new_dirs_not_created(old_home, monkeypatch):
    old, new = _claude_state(old_home)
    stamp = _stamp(old_home)
    _crash_at(monkeypatch, CRASH_NEW_DIR, 'after')
    with pytest.raises(SystemExit):
        copy_state(old, new, bulk_in('claude', old), not_copied_in('claude', old), CreatedList(stamp))
    assert NewDirs(stamp).paths() == [new] and not new.exists()  # on disk before the create
    monkeypatch.setattr(migrate_store, 'CRASH_POINT', migrate_store._no_crash)
    copy_state(old, new, bulk_in('claude', old), not_copied_in('claude', old), CreatedList(stamp))
    assert NewDirs(stamp).paths() == [new]
    assert new not in CreatedList(stamp).paths() and CreatedList(stamp).paths() == []


def test_created_list_on_disk_before_create(old_home, monkeypatch):
    old, new = _claude_state(old_home)
    new.mkdir(parents=True)
    stamp = _stamp(old_home)
    _crash_at(monkeypatch, CRASH_CREATED, 'after')
    with pytest.raises(SystemExit):
        copy_state(old, new, bulk_in('claude', old), not_copied_in('claude', old), CreatedList(stamp))
    listed = CreatedList(stamp).paths()
    assert len(listed) == 1 and listed[0].parent == new and not listed[0].exists()
    assert json.loads((stamp / 'created.json').read_text(encoding='utf-8')) == {'paths': [str(listed[0])]}
    assert not list(stamp.glob('*.tmp'))


def test_created_add_refuses_present_path(tmp_path):
    stamp = tmp_path / 'stamp' / STAMP
    present = _write(tmp_path / 'live' / 'newp' / 'state.json', '{}')
    for listing_class in (CreatedList, NewDirs):
        with pytest.raises(ValueError):
            listing_class(stamp).add(present)
        with pytest.raises(ValueError):
            listing_class(stamp).add(present.parent)
    assert not (stamp / 'created.json').exists() and not (stamp / 'new_dirs.json').exists()


def test_bulk_list_written_before_move(old_home, monkeypatch):
    old, new = _claude_state(old_home)
    _crash_at(monkeypatch, CRASH_BULK, 'after')
    with pytest.raises(SystemExit):
        _copy_claude(old_home)
    assert BulkList(_stamp(old_home)).moves() == [(old / 'tests', new / 'tests')]
    assert (old / 'tests' / TEST_SLUG).is_dir() and not (new / 'tests').exists()
    assert not (new / MIGRATED_MARK).exists()


def test_move_bulk_merge_keeps_newer(tmp_path):
    source, target = tmp_path / 'oldp' / 'tests', tmp_path / 'newp' / 'tests'
    pairs = {'s1': ('old newer', 2_000_000_000, 'new older', OLD_TIME),
             's2': ('old older', OLD_TIME, 'new newer', 2_000_000_000)}
    for slug, (old_text, old_time, new_text, new_time) in pairs.items():
        os.utime(_write(source / slug / 'r.jsonl', old_text), (old_time, old_time))
        os.utime(_write(target / slug / 'r.jsonl', new_text), (new_time, new_time))
    _write(source / 's3' / 'r.jsonl', 'only old')
    stamp = tmp_path / 'stamp' / STAMP
    move_bulk(source, target, BulkList(stamp))
    assert {slug: (target / slug / 'r.jsonl').read_text(encoding='utf-8') for slug in ('s1', 's2', 's3')} == {
        's1': 'old newer', 's2': 'new newer', 's3': 'only old'}
    assert BulkList(stamp).moves() == []


def test_move_bulk_merge_never_enters_a_link(tmp_path):
    """Review T9-M7: merging into an existing new bulk folder never moves files out of a linked child (a foreign
    folder emptied) nor into a linked target child (foreign files written): both stay as they are, left beside."""
    source, target = tmp_path / 'oldp' / 'tests', tmp_path / 'newp' / 'tests'
    foreign_out, foreign_in = tmp_path / 'elsewhere' / 'out', tmp_path / 'elsewhere' / 'in'
    _write(foreign_out / 'f.jsonl', 'foreign, linked from old')
    _write(foreign_in / 'g.jsonl', 'foreign, linked from new')
    _write(target / 's1' / 'r.jsonl', 'new s1')
    _link_folder(foreign_out, source / 's1')
    _write(source / 's2' / 'h.jsonl', 'old s2')
    _link_folder(foreign_in, target / 's2')
    move_bulk(source, target, BulkList(tmp_path / 'stamp' / STAMP))
    assert sorted(path.name for path in foreign_out.iterdir()) == ['f.jsonl']
    assert sorted(path.name for path in foreign_in.iterdir()) == ['g.jsonl']
    assert not (target / 's1' / 'f.jsonl').exists() and (source / 's2' / 'h.jsonl').is_file()


def test_bulk_paths_cover_every_llama_folder(old_home):
    old, new = old_home.local / OLD_STATE, old_home.local / NEW_STATE
    bulk = bulk_in('local', old)
    assert sorted(bulk) == sorted([old / 'pi' / 'work', old / 'llama' / 'models', old / 'llama' / LLAMA_BUILD])
    copy_state(old, new, bulk, not_copied_in('local', old), CreatedList(_stamp(old_home)))
    assert (new / 'llama' / 'models' / LLAMA_MODEL).is_file() and not (old / 'llama' / 'models').exists()
    assert (new / 'llama' / LLAMA_BUILD / 'tool.txt').is_file() and not (old / 'llama' / LLAMA_BUILD).exists()
    assert (new / 'llama' / 'key').is_file() and (old / 'llama' / 'key').is_file()  # copied, not bulk
    assert (new / MIGRATED_MARK).read_text(encoding='utf-8') == STAMP


def test_marker_holds_stamp_written_last(old_home, monkeypatch):
    old, new = _claude_state(old_home)
    _crash_at(monkeypatch, CRASH_MARKER, 'before')
    with pytest.raises(SystemExit):
        _copy_claude(old_home)
    assert not (new / MIGRATED_MARK).exists()
    assert (new / 'installed.json').is_file() and (new / 'tests' / TEST_SLUG).is_dir()  # bulk moved before the mark
    monkeypatch.setattr(migrate_store, 'CRASH_POINT', migrate_store._no_crash)
    gemini_old, gemini_new = old_home.gemini / OLD_STATE, old_home.gemini / NEW_STATE
    copy_state(gemini_old, gemini_new, [], [], CreatedList(_stamp(old_home)))
    assert (gemini_new / MIGRATED_MARK).read_text(encoding='utf-8') == STAMP


def test_installed_json_copied_last_before_marker(old_home, monkeypatch):
    """P24: the resolver switches on installed.json too, so it comes after every other file, just before the mark."""
    old, new = _claude_state(old_home)
    order = []
    real_copy, real_write, real_move = migrate_store._copy_file, migrate_store.write_atomic, migrate_store.move_bulk
    monkeypatch.setattr(migrate_store, '_copy_file', lambda source, target: (order.append(target),
                                                                              real_copy(source, target)))
    monkeypatch.setattr(migrate_store, 'write_atomic', lambda path, data: (order.append(path) if path.parent == new
                                                                            else None, real_write(path, data)))
    monkeypatch.setattr(migrate_store, 'move_bulk', lambda source, target, bulk: (order.append(target),
                                                                                  real_move(source, target, bulk)))
    _copy_claude(old_home)
    assert order[-2:] == [new / 'installed.json', new / MIGRATED_MARK]
    assert new / 'tests' in order[:-2] and new / 'machine.json' in order[:-2]
    gemini_old, gemini_new = old_home.gemini / OLD_STATE, old_home.gemini / NEW_STATE
    _crash_at(monkeypatch, CRASH_INSTALLED, 'before')
    with pytest.raises(SystemExit):
        copy_state(gemini_old, gemini_new, [], [], CreatedList(_stamp(old_home)))
    assert not (gemini_new / 'installed.json').exists() and not (gemini_new / MIGRATED_MARK).exists()
    assert any((gemini_new / 'backup').rglob('*.txt'))  # every other file already there


# --- end.json and the listing ---

class World:
    """A migrated machine in neutral names: saved files, created folders, one new state folder with a bulk place."""

    def __init__(self, root: Path) -> None:
        self.stamp = root / 'stamp' / STAMP
        live = root / 'live'
        self.settings = _write(live / 'claude' / 'settings.json', '{"a": 1}')
        self.installed_by_install = _write(live / 'claude' / 'CLAUDE.md', 'rules\n')
        self.pins = _write(live / 'claude' / 'plugins' / CLI_VOLATILE[0], '{}')
        self.saved = save_copies(self.stamp, SavedSources(files=[self.settings, self.installed_by_install, self.pins]))
        self.created = CreatedList(self.stamp)
        self.data_dir = live / 'claude' / 'plugins' / 'data' / 'p-newp'
        self.ag_data = live / 'gemini' / 'plugin_data' / 'newp'
        for folder in (self.data_dir, self.ag_data):
            self.created.add(folder)
            _write(folder / 'state.json', '{}')
        self.state = live / 'claude' / 'newp'
        NewDirs(self.stamp).add(self.state)
        _write(self.state / 'installed.json', '{}')
        _wal_db(self.state / 'tokens.db')
        _write(self.state / 'tokens.lock', '1')
        self.bulk_place = self.state / 'tests'
        BulkList(self.stamp).add(live / 'claude' / 'oldp' / 'tests', self.bulk_place)
        self.bulk_file = _write(self.bulk_place / 'slug' / 'record.jsonl', '{}\n')
        self.new_dirs = NewDirs(self.stamp).paths()

    def write_end(self):
        return write_end(self.stamp, self.saved, self.created, self.new_dirs, [], NOW)

    def listing(self) -> list[str]:
        return listing(self.saved, self.created, self.new_dirs, read_end(self.stamp), [])


def test_listing_empty_right_after_write_end(tmp_path):
    world = World(tmp_path)
    end = world.write_end()
    assert read_end(world.stamp) == end and end.time == NOW.isoformat(timespec='seconds')
    assert str(world.state / 'tokens.db') in end.hashes and str(world.data_dir / 'state.json') in end.hashes
    assert world.listing() == []


def test_listing_names_foreign_write_to_saved_file(tmp_path):
    world = World(tmp_path)
    world.write_end()
    _write(world.settings, '{"a": "foreign"}')
    assert world.listing() == [str(world.settings)]


def test_listing_names_new_file_under_created_data_dir(tmp_path):
    world = World(tmp_path)
    world.write_end()
    new_files = [_write(world.data_dir / 'x', 'x'), _write(world.ag_data / 'NEW' / 'y', 'y')]
    assert world.listing() == sorted(str(path) for path in new_files)


def test_listing_names_new_file_with_old_mtime(tmp_path):
    world = World(tmp_path)
    world.write_end()
    old = _write(tmp_path / 'elsewhere' / 'old.txt', 'old')
    os.utime(old, (OLD_TIME, OLD_TIME))
    shutil.copy2(old, world.state / 'old.txt')
    assert world.listing() == [str(world.state / 'old.txt')]


def test_listing_skips_bulk_and_cli_volatile(tmp_path, monkeypatch):
    world = World(tmp_path)
    hashed = []
    real = migrate_store.CONTENT_HASH
    monkeypatch.setattr(migrate_store, 'CONTENT_HASH', lambda path: (hashed.append(path), real(path))[1])
    end = world.write_end()
    assert hashed and not [path for path in hashed if world.bulk_place in path.parents or path.name in CLI_VOLATILE]
    assert str(world.bulk_file) not in end.hashes and str(world.pins) not in end.hashes
    _write(world.bulk_file, 'changed\n')
    _write(world.bulk_place / 'slug' / 'more.jsonl', 'new\n')
    _write(world.pins, '{"changed": true}')
    assert world.listing() == []


def test_update_end_keeps_other_entries(tmp_path):
    world = World(tmp_path)
    first = world.write_end()
    _write(world.settings, '{"a": "foreign"}')
    _write(world.installed_by_install, 'rules by install\n')
    install_backup = _write(world.state / 'backup' / 'b1' / 'apply.json', '{}')
    end = update_end(world.stamp, [world.installed_by_install, world.state / 'backup'], NOW, install_commit='abc123')
    assert end.hashes[str(world.settings)] == first.hashes[str(world.settings)]
    assert str(install_backup) in end.hashes and read_end(world.stamp).install_commit == 'abc123'
    assert world.listing() == [str(world.settings)]
    assert world.write_end().install_commit == 'abc123'  # a later write_end keeps it


@pytest.mark.skipif(os.name != 'nt', reason='a drive letter in either case names one file on Windows only')
def test_update_end_maps_case_swapped_path_onto_its_key(tmp_path):
    world = World(tmp_path)
    world.write_end()
    _write(world.installed_by_install, 'rules by install\n')
    given = str(world.installed_by_install)
    end = update_end(world.stamp, [Path(given[0].swapcase() + given[1:])], NOW)
    assert [key for key in end.hashes if key.lower() == given.lower()] == [given]
    assert world.listing() == []


def _respelled(world, path: Path, how: str) -> Path:
    """`path` spelled another way that names the same file: through `x/..` (everywhere) or its drive swapcased."""
    if how == 'case':
        return Path(str(path)[0].swapcase() + str(path)[1:])
    (world.state / 'x').mkdir(exist_ok=True)
    return world.state / 'x' / '..' / path.relative_to(world.state)


@pytest.mark.parametrize('how', ['dotdot', pytest.param('case', marks=pytest.mark.skipif(
    os.name != 'nt', reason='a drive letter in either case names one file on Windows only'))])
def test_listing_matches_end_keys_by_norm(tmp_path, how):
    """T6-N2: a file update_end first hashed under another spelling of its folder is the walk's file: never listed
    (no spurious typed yes at F9); the walk lists one file once however many spellings reach it."""
    world = World(tmp_path)
    world.write_end()
    _write(world.state / 'backup' / 'b1' / 'apply.json', '{}')
    update_end(world.stamp, [_respelled(world, world.state / 'backup', how)], NOW)
    assert world.listing() == []
    one = write_end(world.stamp, world.saved, world.created, world.new_dirs, [], NOW)
    both = write_end(world.stamp, world.saved, world.created, [*world.new_dirs, _respelled(world, world.state, how)],
                     [], NOW)
    assert sorted(both.hashes) == sorted(one.hashes)


def test_listing_skips_verb_restored_db(tmp_path):
    world = World(tmp_path)
    database = _wal_db(tmp_path / 'live' / 'sessions' / 'names.db')
    saved = save_copies(world.stamp, SavedSources(files=[world.settings], sqlite=[database]))
    write_end(world.stamp, saved, world.created, world.new_dirs, [], NOW)
    _add_row(database, 'written after the end')
    end = read_end(world.stamp)
    assert listing(saved, world.created, world.new_dirs, end, []) == [str(database)]  # without the skip: listed
    assert listing(saved, world.created, world.new_dirs, end, migrate_store.verb_restored(saved)) == []


def test_listing_and_copy_back_need_skip(tmp_path):
    world = World(tmp_path)
    world.write_end()
    with pytest.raises(TypeError):
        listing(world.saved, world.created, world.new_dirs, read_end(world.stamp))
    with pytest.raises(TypeError):
        copy_back(world.saved)


def test_listing_empty_without_end(tmp_path):
    world = World(tmp_path)
    _write(world.settings, '{"a": "foreign"}')
    assert listing(world.saved, world.created, world.new_dirs, None, []) == []


def test_listing_and_end_skip_bytecode_caches(tmp_path):
    """T13c-m3: a `__pycache__`'s *.pyc (the notice hook runs without -B: new state gains them after the first
    session) never in end.json nor listed: no spurious typed yes. A .pyc outside one, or another file in one, is."""
    world = World(tmp_path)
    cache = world.state / 'hooks' / '__pycache__'
    early = _write(cache / 'a.cpython-313.pyc', 'bytecode')
    assert str(early) not in world.write_end().hashes
    _write(cache / 'b.cpython-313.pyc', 'bytecode')
    _write(early, 'bytecode again')
    loose, own = _write(world.state / 'hooks' / 'loose.pyc', 'x'), _write(cache / 'notes.txt', 'the user')
    assert world.listing() == sorted(str(path) for path in (loose, own))
    hashed = update_end(world.stamp, [world.state], NOW).hashes
    assert str(loose) in hashed and str(own) in hashed and not [key for key in hashed if '__pycache__' in key
                                                                    and key.endswith('.pyc')]


def _link_folder(target: Path, link: Path) -> None:
    """A junction on Windows (no privilege needed), else a symlink folder; the test skips when neither can be made."""
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        if sys.platform == 'win32':
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        else:
            os.symlink(target, link, target_is_directory=True)
    except OSError as error:
        pytest.skip(f'no link folder can be made here: {error}')
    assert config.is_link(link)


@pytest.mark.parametrize('where', ['inside', 'itself'])
def test_hash_walk_never_enters_a_link(tmp_path, where):
    """T13c-m5: a junction (symlink folder off Windows) under a walked new folder, or a created folder itself one:
    end.json, update_end and the listing never walk the foreign tree behind it (os.walk enters a junction)."""
    world = World(tmp_path)
    foreign = _write(tmp_path / 'clone' / 'skills' / 'SKILL.md', 'tracked')
    if where == 'inside':
        link = world.state / 'skills'
    else:
        link = tmp_path / 'live' / 'gemini' / 'plugin_data' / 'linked'
        world.created.add(link)
    _link_folder(foreign.parent, link)
    assert (link / 'SKILL.md').is_file()
    assert not [key for key in world.write_end().hashes if key.endswith('SKILL.md')]
    _write(foreign, 'changed in the clone')
    _write(foreign.parent / 'new.md', 'new in the clone')
    assert world.listing() == []
    hashed = update_end(world.stamp, [world.state, link], NOW).hashes
    assert not [key for key in hashed if key.endswith(('SKILL.md', 'new.md'))]


@pytest.mark.parametrize('where', ['inside', 'itself'])
def test_save_copies_never_enters_a_link(tmp_path, where):
    """T13c-m5: a saved folder's junction (a hand-built setup links into a clone), or a saved folder itself one, never
    walked: nothing behind it saved, so the listing never hashes it and copy_back never writes through it."""
    folder = tmp_path / 'live' / 'plugin' / 'oldp'
    own = _write(folder / 'plugin.json', '{}')
    foreign = _write(tmp_path / 'clone' / 'skills' / 'SKILL.md', 'tracked')
    link = folder / 'skills' if where == 'inside' else tmp_path / 'live' / 'plugin' / 'linked'
    _link_folder(foreign.parent, link)
    saved = save_copies(tmp_path / 'stamp' / STAMP, SavedSources(dirs=[folder, *([link] if where == 'itself' else [])]))
    assert list(saved.files) == [str(own)]
    _write(foreign, 'changed in the clone')
    copy_back(saved, [])
    assert foreign.read_text(encoding='utf-8') == 'changed in the clone' and config.is_link(link)


def test_walks_never_hash_nor_save_a_link_file(tmp_path, monkeypatch):
    """T13c-m5: a link file under a walked folder is never hashed nor saved (its target is another tree). A seam marks
    it: a real file symlink needs a privilege on Windows."""
    world = World(tmp_path)
    linked = _write(world.state / 'linked.md', 'behind a link')
    saved_folder = tmp_path / 'live' / 'plugin' / 'oldp'
    own = _write(saved_folder / 'plugin.json', '{}')
    _write(saved_folder / 'linked.md', 'behind a link')
    real = config.is_link
    monkeypatch.setattr(config, 'is_link', lambda path: Path(path).name == 'linked.md' or real(path))
    assert str(linked) not in world.write_end().hashes
    _write(linked, 'changed behind the link')
    assert world.listing() == []
    assert list(save_copies(tmp_path / 'stamp2' / STAMP, SavedSources(dirs=[saved_folder])).files) == [str(own)]


def test_format_listed():
    assert format_listed(['C:/a', 'C:/b']) == 'LISTED 2\n  - C:/a\n  - C:/b'
    assert format_listed([]) == 'LISTED 0'


# --- copy back ---

def _saved_world(root: Path):
    present = _write(root / 'live' / 'settings.json', '{"a": 1}')
    os.utime(present, (OLD_TIME, OLD_TIME))
    absent = root / 'live' / 'later.json'
    folder = root / 'live' / 'plugin' / 'oldp'
    inside = _write(folder / 'plugin.json', '{"name": "oldp"}')
    saved = save_copies(root / 'stamp' / STAMP, SavedSources(files=[present, absent], dirs=[folder]))
    _write(present, '{"a": 2}')
    _write(absent, 'made later')
    shutil.rmtree(folder)
    return saved, present, absent, inside


def test_copy_back_restores_and_deletes_saved_absent(tmp_path):
    saved, present, absent, inside = _saved_world(tmp_path)
    assert sorted(copy_back(saved, [])) == sorted(str(path) for path in (present, absent, inside))
    assert present.read_text(encoding='utf-8') == '{"a": 1}' and present.stat().st_mtime == OLD_TIME
    assert not absent.exists() and inside.read_text(encoding='utf-8') == '{"name": "oldp"}'


def test_copy_back_second_run_writes_nothing(tmp_path):
    saved, *_ = _saved_world(tmp_path)
    assert copy_back(saved, [])
    assert copy_back(saved, []) == []


def test_copy_back_sqlite_by_backup_api_wal_shm_removed(tmp_path):
    database = _wal_db(tmp_path / 'live' / 'names.db')
    saved = save_copies(tmp_path / 'stamp' / STAMP, SavedSources(sqlite=[database]))
    connection = sqlite3.connect(database)
    connection.execute("INSERT INTO t (name) VALUES ('foreign')")
    connection.commit()
    connection.close()
    _leave_wal_row(database, 'foreign, in the log')
    database.with_name(database.name + '-shm').write_bytes(b'stale')
    assert copy_back(saved, []) == [str(database)]
    assert _sidecars(database) == []
    assert migrate_store.CONTENT_HASH(database) == saved.files[str(database)].sha256
    assert _rows(database) == sorted([MAIN_ROW, WAL_ROW])
    assert copy_back(saved, []) == []


def test_copy_back_skips_verb_restored_db(tmp_path):
    live = tmp_path / 'live'
    database = _wal_db(live / 'names.db')
    later = live / 'later' / 'names.db'
    settings = _write(live / 'settings.json', '{"a": 1}')
    stamp = tmp_path / 'stamp' / STAMP
    saved = save_copies(stamp, SavedSources(files=[settings], sqlite=[database, later]))
    assert saved.files[str(database)].sqlite and saved.files[str(later)].sqlite and not saved.files[str(settings)].sqlite
    assert read_saved(stamp) == saved
    skip = migrate_store.verb_restored(saved)
    assert skip == [database, later]
    _add_row(database, 'written after save')
    _wal_db(later)
    _write(settings, '{"a": 2}')
    assert copy_back(saved, skip) == [str(settings)]
    assert 'written after save' in _rows(database) and later.is_file()
    data = json.loads((stamp / 'saved.json').read_text(encoding='utf-8'))
    for entry in data['files'].values():
        del entry['sqlite']  # a saved.json written before the field: read as not SQLite
    (stamp / 'saved.json').write_text(json.dumps(data), encoding='utf-8')
    assert not any(entry.sqlite for entry in read_saved(stamp).files.values())


# --- folders absent at save (review T13b I-3) ---

def _absent_world(root: Path):
    """A write root holding `kept/` (there at save, empty); saved absent: a file in kept/, one two folders down in
    `made/`, one under an absent root, one outside every root."""
    write_root = root / 'live'
    kept = write_root / 'kept'
    kept.mkdir(parents=True)
    in_kept, made = kept / 'a.md', write_root / 'made' / 'inner' / 'b.md'
    outside, under_absent = root / 'elsewhere' / 'deep' / 'c.md', root / 'gone' / 'deep' / 'd.md'
    saved = save_copies(root / 'stamp' / STAMP, SavedSources(files=[in_kept, made, outside, under_absent],
                                                             roots=[write_root, root / 'gone' / 'deep']))
    return saved, write_root, kept, in_kept, made


def test_saved_records_highest_folder_absent_under_a_root(tmp_path):
    saved, write_root, *_ = _absent_world(tmp_path)
    assert saved.absent_dirs == [str(write_root / 'made')]  # never kept/ (there), the root, nor past it
    assert read_saved(saved.folder) == saved
    data = json.loads((saved.folder / 'saved.json').read_text(encoding='utf-8'))
    del data['absent_dirs']  # a saved.json written before the field: none
    (saved.folder / 'saved.json').write_text(json.dumps(data), encoding='utf-8')
    assert read_saved(saved.folder).absent_dirs == []


def test_copy_back_removes_empty_folders_absent_at_save_only(tmp_path):
    saved, write_root, kept, in_kept, made = _absent_world(tmp_path)
    _write(in_kept, 'by install')
    _write(made, 'by install')
    (made.parent.parent / 'empty').mkdir()
    copy_back(saved, [])
    assert not (write_root / 'made').exists()  # bottom-up: inner/, empty/, then made/
    assert kept.is_dir() and not any(kept.iterdir())  # there at save, empty: kept


def test_folder_absent_at_save_with_a_foreign_file_kept_and_listed(tmp_path):
    saved, write_root, kept, in_kept, made = _absent_world(tmp_path)
    created = CreatedList(saved.folder)
    write_end(saved.folder, saved, created, [], [], NOW)
    _write(made, 'by install')
    foreign = _write(write_root / 'made' / 'notes.txt', 'the user')
    assert str(foreign) in listing(saved, created, [], read_end(saved.folder), [])
    copy_back(saved, [])
    assert foreign.is_file() and not made.exists() and not made.parent.exists()  # contents never removed


def test_copy_back_keeps_absent_folder_holding_a_skipped_path(tmp_path):
    saved, write_root, *_ = _absent_world(tmp_path)
    (write_root / 'made' / 'inner').mkdir(parents=True)
    assert copy_back(saved, [write_root / 'made' / 'inner' / 'names.db']) == []
    assert (write_root / 'made' / 'inner').is_dir()


def test_copy_back_prunes_folders_holding_only_bytecode_caches(tmp_path):
    """Carry 9: a `__pycache__` holding only *.pyc files counts as empty (Python makes them again)."""
    saved, write_root, kept, in_kept, made = _absent_world(tmp_path)
    _write(made, 'by install')
    _write(made.parent / '__pycache__' / 'b.cpython-313.pyc', 'bytecode')
    _write(made.parent.parent / '__pycache__' / 'top.cpython-313.opt-1.pyc', 'bytecode')
    copy_back(saved, [])
    assert not (write_root / 'made').exists()


def test_copy_back_keeps_a_cache_holding_more_than_bytecode(tmp_path):
    """Carry 9: a `__pycache__` holding anything but *.pyc files keeps all of it; a .pyc outside one keeps its folder."""
    saved, write_root, kept, in_kept, made = _absent_world(tmp_path)
    cache = made.parent / '__pycache__'
    own, bytecode = _write(cache / 'notes.txt', 'the user'), _write(cache / 'b.cpython-313.pyc', 'bytecode')
    loose = _write(write_root / 'made' / 'loose.pyc', 'bytecode')
    copy_back(saved, [])
    assert own.is_file() and bytecode.is_file() and loose.is_file()


@pytest.mark.skipif(sys.platform != 'win32', reason='junctions are Windows only')
@pytest.mark.parametrize('where', ['inside', 'itself'])
def test_prune_never_enters_a_junction(tmp_path, where):
    """Carry 12: a junction under a folder absent at save, or that folder itself one: never entered (the empty folder
    and the cache behind it stay), the junction kept, so the folders holding it too."""
    import _winapi
    saved, write_root, kept, in_kept, made = _absent_world(tmp_path)
    target = tmp_path / 'target'
    (target / 'empty').mkdir(parents=True)
    bytecode = _write(target / '__pycache__' / 'x.cpython-313.pyc', 'bytecode')
    link = made.parent / 'link' if where == 'inside' else write_root / 'made'
    link.parent.mkdir(parents=True, exist_ok=True)
    _winapi.CreateJunction(str(target), str(link))
    assert config.is_link(link)
    copy_back(saved, [])
    assert (target / 'empty').is_dir() and bytecode.is_file()
    assert config.is_link(link) and (write_root / 'made').is_dir()


# --- step record ---

def test_record_marks_steps_half_run_old_dirs_names(tmp_path):
    stamp = tmp_path / 'stamp' / STAMP
    record = Record(stamp)
    assert not record.half_run()
    record.add_old_dir(tmp_path / 'oldp')
    assert record.half_run() and record.old_dirs == [tmp_path / 'oldp']
    record.mark('state')
    record.names = {'oldp dev': 'newp dev'}
    again = Record(stamp)
    assert again.done('state') and not again.done('settings') and again.names == {'oldp dev': 'newp dev'}
    again.mark(END_STEP)
    assert not Record(stamp).half_run() and Record(stamp).old_dirs == [tmp_path / 'oldp']
