"""j727: rollback and restore-stores put a session store newer than the code rolled back to back to its pre-upgrade
backup (design docs/2026-12-18-j727-rollback-schema-design.md, Tests 1-4, 7, 8). Temp config, temp projects, a fake
sessions skill holding only what rollback reads; never a real store."""
import json
import os
import sqlite3
import struct
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

from helpers import World
from sinterlib import migrate_store, store_restore, store_scan

SESSIONS_SKILL = Path(__file__).resolve().parent.parent / 'skills' / 'sessions' / 'skill'

NOW = datetime(2026, 12, 18, 9, 30, 0)
LATER = datetime(2026, 12, 18, 9, 31, 0)
LATEST = datetime(2026, 12, 18, 9, 32, 0)
FENCE_OLD = 'def push_refusal():\n    pass\n'
FENCE_NEW = 'def store_newer(conn):\n    pass\n'


def sessions_code(world, schema, fence):
    world.sinter_file('skills/sessions/skill/SKILL.md', 'Sessions.')
    world.sinter_file('skills/sessions/skill/sessions_store.py', f'"""Store."""\nSCHEMA_VERSION = {schema}\n')
    world.sinter_file('skills/sessions/skill/role_fence.py', fence)
    world.machine({'root': 'C:/Dev', 'skills': ['sessions'], 'rules': ['one']})


def two_installs(world):
    """Schema 22 code, then schema 24 code: a rollback goes back to 22."""
    sessions_code(world, 22, FENCE_OLD)
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0
    sessions_code(world, 24, FENCE_NEW)
    code, out = world.run('install', '--apply', now=LATER)
    assert code == 0, out


def database(path, version, rows=('kept',)):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE notes (text TEXT)')
    conn.executemany('INSERT INTO notes VALUES (?)', [(row,) for row in rows])
    conn.commit()
    conn.execute(f'PRAGMA user_version = {version}')
    conn.close()
    return path


def store(root, name='Acme'):
    return root / 'work' / name / '.claude' / 'session-roles' / 'sessions.db'


def read(path):
    conn = sqlite3.connect(store_scan.read_only_uri(path), uri=True)
    try:
        return (conn.execute('PRAGMA user_version').fetchone()[0],
                sorted(row[0] for row in conn.execute('SELECT text FROM notes')))
    finally:
        conn.close()


def upgraded(world, path, logged=True):
    """A store the 24 code upgraded from 22: its pre-upgrade backup beside it, the line in the log."""
    database(path, 24, ('kept', 'since'))
    database(path.parent / 'backup' / 'pre-v24-2026-12-17.db', 22)
    if logged:
        log_line(world, path, 24)
    return path


def log_line(world, path, to):
    with (world.claude / 'sinter' / store_scan.LOG_NAME).open('a', encoding='utf-8') as file:
        file.write(json.dumps({'at': '2026-12-17T10:00:00+00:00', 'store': path.resolve().as_posix(), 'from': to - 2,
                               'to': to, 'backup': 'pre.db', 'machine': store_scan.this_machine()}) + '\n')


def asides(path):
    return sorted((path.parent / 'backup').glob('rolled-back-*'))


def test_the_plan_lists_a_store_above_the_target_with_its_newest_usable_backup(tmp_path):
    world = World(tmp_path)
    two_installs(world)
    above = upgraded(world, store(tmp_path))
    backups = above.parent / 'backup'
    (backups / 'pre-v24-2026-12-17.db').unlink()
    now = time.time()
    for name, version, age in (('pre-v24-2026-12-17.db', 21, 0),  # same date, no suffix: newest mtime, still older
                               ('pre-v24-2026-12-17-0001.db', 22, 50),  # picked: newest (date, suffix), at the target
                               ('pre-v23-2026-12-17-0001.db', 22, 100),  # same (date, suffix): older mtime loses
                               ('pre-v23-2026-12-01.db', 22, 0),
                               ('pre-v9-2026-12-18.db', 23, 0)):  # newest by date, but above the target: skipped
        os.utime(database(backups / name, version), (now - age, now - age))
    level = database(store(tmp_path, 'Level'), 22)  # at the target: not listed
    log_line(world, level, 22)
    code, out = world.run('rollback', now=LATEST)
    assert code == 0, out
    lines = out.splitlines()
    listed = [line for line in lines if line.startswith('  store ')]
    assert len(listed) == 1 and above.as_posix() in listed[0], out
    assert 'schema 24 -> 22 from backup/pre-v24-2026-12-17-0001.db' in listed[0], listed
    assert any('predates the pre-push fence' in line for line in lines)  # D5b: the 22 code's fence has no check
    assert store_restore.STOP_FIRST in lines
    assert lines[-1] == 'Roll it back and restore the stores: sinter.py rollback --apply --restore-stores'
    assert read(above)[0] == 24


def test_restore_stores_puts_the_backup_back_and_keeps_the_newer_store_aside(tmp_path):
    world = World(tmp_path)
    two_installs(world)
    path = upgraded(world, store(tmp_path))
    code, out = world.run('rollback', '--apply', '--restore-stores', now=LATEST)
    assert code == 0, out
    assert read(path) == (22, ['kept'])
    [aside] = asides(path)
    assert aside.name == 'rolled-back-v24-2026-12-18_093200.db' and read(aside) == (24, ['kept', 'since'])
    assert any('restored, schema 24 -> 22' in line and aside.as_posix() in line for line in out.splitlines()), out
    assert world.live_bytes('skills/sessions/sessions_store.py').endswith(b'SCHEMA_VERSION = 22\n')
    code, out = world.run('rollback', now=datetime(2026, 12, 18, 9, 33))  # the redo names what stays aside
    assert code == 0 and f'  not merged back; kept at {aside.as_posix()}' in out.splitlines(), out


def test_a_writer_holding_the_lock_is_waited_for_a_bounded_time_and_the_store_left_as_it_is(tmp_path, monkeypatch):
    world = World(tmp_path)
    two_installs(world)
    path = upgraded(world, store(tmp_path))
    monkeypatch.setattr(store_scan, 'BUSY_SECONDS', 0.2)
    writer = sqlite3.connect(path, isolation_level=None)
    writer.execute('BEGIN IMMEDIATE')
    try:
        code, out = world.run('rollback', '--apply', '--restore-stores', now=LATEST)
    finally:
        writer.execute('ROLLBACK')
        writer.close()
    assert code == 1 and out.splitlines()[-3:] == [store_restore.RETRY, 'Not every store was restored; each is named '
                                                  'above.', 'Check: FAIL'], out
    assert store_restore.STOP_FIRST not in out  # RR27-F1: the plan printed it
    assert any('left as it is: a writer held it' in line for line in out.splitlines()), out
    assert read(path) == (24, ['kept', 'since']) and not asides(path)


def test_a_reader_blocking_the_restore_past_its_deadline_leaves_the_store_as_it_was(tmp_path, monkeypatch):
    world = World(tmp_path)
    two_installs(world)
    path = upgraded(world, store(tmp_path))
    monkeypatch.setattr(store_scan, 'BUSY_SECONDS', 0.2)
    monkeypatch.setattr(store_restore, 'RESTORE_SECONDS', 0.5)
    monkeypatch.setattr(store_restore, 'JOIN_SECONDS', 2)
    reader = sqlite3.connect(path, isolation_level=None)
    reader.execute('BEGIN')
    reader.execute('SELECT * FROM notes').fetchall()  # holds a shared lock: the restore cannot write
    try:
        code, out = world.run('rollback', '--apply', '--restore-stores', now=LATEST)
    finally:
        reader.execute('ROLLBACK')
        reader.close()
    assert code == 1, out
    assert any('left as it is (not done in 0.5 s)' in line for line in out.splitlines()), out
    assert read(path) == (24, ['kept', 'since'])


@pytest.mark.parametrize('beside', ['-journal', None])
def test_a_backup_with_a_journal_beside_it_or_none_at_the_target_is_named_and_untouched(tmp_path, beside):
    world = World(tmp_path)
    two_installs(world)
    path = upgraded(world, store(tmp_path))
    backup = path.parent / 'backup' / 'pre-v24-2026-12-17.db'
    if beside:
        (path.parent / 'backup' / f'{backup.name}{beside}').write_bytes(b'')
    else:
        backup.unlink()
        database(backup, 23)  # above the target 22
    code, out = world.run('rollback', '--apply', '--restore-stores', now=LATEST)
    assert code == 1, out
    assert any('no pre-upgrade backup at or below schema 22' in line and 'left as it is' in line
               for line in out.splitlines()), out
    assert read(path) == (24, ['kept', 'since']) and not asides(path)


def test_restore_stores_after_a_files_only_rollback_restores(tmp_path):
    world = World(tmp_path)
    two_installs(world)
    path = upgraded(world, store(tmp_path))
    code, out = world.run('rollback', '--apply', now=LATEST)
    assert code == 0 and out.splitlines()[-1].endswith(': sinter.py restore-stores --apply'), out
    assert read(path)[0] == 24
    code, out = world.run('restore-stores', now=LATEST)
    assert code == 0 and out.splitlines()[-1] == 'Restore them: sinter.py restore-stores --apply', out
    assert read(path)[0] == 24
    code, out = world.run('restore-stores', '--apply', now=LATEST)
    assert code == 0, out
    assert read(path) == (22, ['kept']) and len(asides(path)) == 1


def test_a_write_between_aside_and_restore_is_redone_once_then_the_store_is_left(tmp_path, monkeypatch):
    world = World(tmp_path)
    two_installs(world)
    path = upgraded(world, store(tmp_path))
    real = store_restore._take_aside
    writes = []

    def then_a_write(*args):
        made = real(*args)
        if len(writes) < limit[0]:
            writes.append(made)
            conn = sqlite3.connect(path)
            conn.execute("INSERT INTO notes VALUES ('late')")
            conn.commit()
            conn.close()
        return made

    limit = [2]
    assert world.run('rollback', '--apply', now=LATEST)[0] == 0  # files only
    monkeypatch.setattr(store_restore, '_take_aside', then_a_write)
    code, out = world.run('restore-stores', '--apply', now=LATEST)
    assert code == 1 and len(writes) == 2, out
    assert any('writers still running' in line for line in out.splitlines()), out
    assert read(path)[0] == 24 and not asides(path)
    limit[0], writes[:] = 1, []  # one write after the first aside only: the second aside holds it
    code, out = world.run('restore-stores', '--apply', now=LATEST)
    assert code == 0 and len(writes) == 1, out
    [aside] = asides(path)
    assert read(path) == (22, ['kept']) and read(aside) == (24, ['kept', 'late', 'late', 'late', 'since'])


def test_a_store_with_no_local_upgrade_record_is_restored_only_with_include_elsewhere(tmp_path, monkeypatch):
    world = World(tmp_path)
    two_installs(world)
    path = upgraded(world, store(tmp_path), logged=False)
    monkeypatch.setattr(store_scan, 'CWD', lambda: path.parent.parent.parent / 'src')  # found from the current folder
    assert world.run('rollback', '--apply', now=LATEST)[0] == 0  # files only
    code, out = world.run('restore-stores', now=LATEST)
    assert code == 0 and 'no local upgrade record: may be upgraded elsewhere' in out, out
    assert out.splitlines()[-1] == 'Restore them: sinter.py restore-stores --apply --include-elsewhere'
    code, out = world.run('restore-stores', '--apply', now=LATEST)
    assert code == 1 and 'add --include-elsewhere' in out and read(path)[0] == 24, out
    code, out = world.run('restore-stores', '--apply', '--include-elsewhere', now=LATEST)
    assert code == 0 and read(path)[0] == 22, out


def test_the_store_rules_match_the_sessions_skill():
    """sinterlib cannot import the skill (rollback undoes it): its copies of the skill's rules stay equal."""
    sys.path.insert(0, str(SESSIONS_SKILL))
    try:
        import role_fence
        import sessions_base
        import sessions_store
        import sessions_upgrade_log
    finally:
        sys.path.remove(str(SESSIONS_SKILL))
    assert store_scan.SCHEMA_LINE.pattern == sessions_upgrade_log.SCHEMA_LINE.pattern == role_fence.SCHEMA_LINE.pattern
    assert store_scan.schema_in((SESSIONS_SKILL / 'sessions_store.py').read_bytes()) == sessions_store.SCHEMA_VERSION
    assert store_scan.LOG_NAME == sessions_upgrade_log.LOG_NAME
    assert store_scan.BUSY_SECONDS == sessions_store.BUSY_SECONDS
    assert store_scan.DATABASE == sessions_base.DATABASE.parts
    for name in (f'pre-v{sessions_store.SCHEMA_VERSION}-2026-12-18.db', 'pre-v24-2026-12-18-0001.db'):
        assert store_scan.PRE_UPGRADE.fullmatch(name), name
    assert store_scan.FENCE_CHECK in (SESSIONS_SKILL / 'role_fence.py').read_bytes()


def test_one_store_spelled_two_ways_is_listed_once(tmp_path, monkeypatch):
    """TR27-F1: the log names the store by one path, the current folder reaches it by another (a junction or link)."""
    world = World(tmp_path)
    two_installs(world)
    path = upgraded(world, store(tmp_path))
    alias = tmp_path / 'alias'
    if os.name == 'nt':
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(alias), str(path.parent.parent.parent)], check=True,
                       capture_output=True)
    else:
        alias.symlink_to(path.parent.parent.parent)
    monkeypatch.setattr(store_scan, 'CWD', lambda: alias)
    assert world.run('rollback', '--apply', now=LATEST)[0] == 0  # files only
    code, out = world.run('restore-stores', now=LATEST)
    listed = [line for line in out.splitlines() if line.startswith('  store ')]
    assert code == 0 and len(listed) == 1 and 'elsewhere' not in listed[0], out


def test_a_restore_still_running_after_its_interrupt_is_reported_as_unknown(tmp_path, monkeypatch):
    """TR27-F2: never read as settled while the copy may still finish."""
    path = upgraded(World(tmp_path), store(tmp_path), logged=False)
    found = store_scan.Store(path, 24, path.parent / 'backup' / 'pre-v24-2026-12-17.db', 22)
    monkeypatch.setattr(store_restore, '_restore', lambda *args: (store_restore.UNKNOWN, 'did not stop'))
    outcome, lines = store_restore.restore_one(found, LATEST)
    assert outcome == store_restore.CHECK and 'CHECK IT after this command ends' in lines[0], lines


def test_a_restore_refused_before_its_copy_keeps_no_aside(tmp_path, monkeypatch):
    """TR27-F3: a write after the aside, seen just before the copy: the store holds every write, no aside stays."""
    world = World(tmp_path)
    two_installs(world)
    path = upgraded(world, store(tmp_path))
    assert world.run('rollback', '--apply', now=LATEST)[0] == 0  # files only
    real, calls = store_scan.change_counter, []

    def moved_third_time(target):
        calls.append(target)
        return b'moved' if len(calls) == 3 else real(target)
    monkeypatch.setattr(store_scan, 'change_counter', moved_third_time)
    code, out = world.run('restore-stores', '--apply', now=LATEST)
    assert code == 1 and 'left as it is: a write came after its aside copy' in out, out
    assert read(path)[0] == 24 and not asides(path)


def test_a_write_that_lands_while_the_restore_waits_for_its_lock_is_not_lost(tmp_path, monkeypatch):
    # Fault: the counter is read, a writer still commits, and the backup goes over a row no aside copy has.
    path = upgraded(World(tmp_path), store(tmp_path), logged=False)
    found = store_scan.Store(path, 24, path.parent / 'backup' / 'pre-v24-2026-12-17.db', 22)
    kept, keep = read(path)[1], type(store_scan.guard(path)).keep

    def late(guard, conn):
        if guard._database == path:
            writer = sqlite3.connect(path)
            writer.execute("INSERT INTO notes VALUES ('late')")
            writer.commit()
            writer.close()
        keep(guard, conn)
    monkeypatch.setattr(type(store_scan.guard(path)), 'keep', late)
    outcome, lines = store_restore.restore_one(found, LATEST)
    assert outcome == store_restore.UNTOUCHED and 'a write came after its aside copy' in lines[0], lines
    assert read(path) == (24, sorted([*kept, 'late']))


def test_a_journal_put_beside_the_aside_copy_is_not_played_back(tmp_path, monkeypatch):
    # Fault: the aside copy's own check opens it anew and plays back a journal put there since, which names a file.
    path = upgraded(World(tmp_path), store(tmp_path), logged=False)
    outside, mark = tmp_path / 'outside.txt', bytes.fromhex('d9d505f920a163d7')
    outside.write_text('mine')
    name, planted = outside.as_posix().encode(), []
    journal = ((mark + struct.pack('>IIIII', 0, 1, 2, 512, 4096)).ljust(512, b'\0') + struct.pack('>I', 262145) + name
               + struct.pack('>II', len(name), sum(name)) + mark)

    def plants(seconds):
        def progress(status, remaining, total):
            for partial in path.parent.glob('backup/*.partial'):
                planted.append(partial)
                partial.with_name(partial.name + '-journal').write_bytes(journal)
        return progress
    monkeypatch.setattr(store_restore, '_deadline', plants)
    store_restore._take_aside(path, 24, LATEST)
    assert planted and outside.read_text() == 'mine'


@pytest.mark.parametrize('step', ['drain', 'restore'])
def test_a_reader_beside_an_open_journal_leaves_the_store_and_what_the_journal_names(tmp_path, monkeypatch, step):
    # Fault: the lock ends in SQLite's own ROLLBACK, or a close, which deletes the file named at the journal's end.
    path = upgraded(World(tmp_path), store(tmp_path), logged=False)
    found = store_scan.Store(path, 24, path.parent / 'backup' / 'pre-v24-2026-12-17.db', 22)
    outside, before = tmp_path / 'outside.txt', read(path)
    outside.write_text('mine')
    name, ends = outside.as_posix().encode(), type(store_scan.guard(path)).end
    reader, calls = sqlite3.connect(path, isolation_level=None, check_same_thread=False), []

    def beside_a_reader(guard, conn, *more):
        calls.append(guard)
        if len(calls) == (1 if step == 'drain' else 2):
            with path.with_name(path.name + '-journal').open('ab') as journal:
                journal.write(struct.pack('>I', 262145) + name + struct.pack('>II', len(name), sum(name))
                              + bytes.fromhex('d9d505f920a163d7'))
            reader.execute('BEGIN')
            reader.execute('SELECT * FROM notes').fetchall()
        return ends(guard, conn, *more)
    monkeypatch.setattr(type(store_scan.guard(path)), 'end', beside_a_reader)
    drain = store_restore._drain

    def then_wrong_header(target):  # SQLite corrects the page count within BEGIN, so the journal is open from there
        if step == 'restore':
            drain(target)
        with target.open('r+b') as file:
            file.seek(28)
            file.write(struct.pack('>I', 99))
            file.seek(92)
            file.write(struct.pack('>I', 999))
        if step == 'drain':
            drain(target)
    monkeypatch.setattr(store_restore, '_drain', then_wrong_header)
    outcome, lines = store_restore.restore_one(found, LATEST)
    assert outcome == store_restore.UNTOUCHED and 'left as it is' in lines[0], lines
    assert step == 'drain' or 'it could not be locked' in lines[0], lines
    reader.close()
    store_scan._sqlite_journal().finish_held()
    assert outside.read_text() == 'mine' and read(path) == before


def test_an_unexpected_error_before_the_copy_reads_the_store_and_keeps_its_aside(tmp_path, monkeypatch):
    """RR27-F2: only an explicit refusal drops the aside; any other error reads the store after (D2.5)."""
    path = upgraded(World(tmp_path), store(tmp_path), logged=False)
    found = store_scan.Store(path, 24, path.parent / 'backup' / 'pre-v24-2026-12-17.db', 22)

    def fails(guard, conn):
        raise sqlite3.OperationalError('disk I/O error')
    monkeypatch.setattr(type(store_scan.guard(path)), 'delete_mode', fails)
    outcome, lines = store_restore.restore_one(found, LATEST)
    [aside] = asides(path)
    assert outcome == store_restore.UNTOUCHED and 'disk I/O error' in lines[0] and aside.as_posix() in lines[0], lines
    assert read(path) == (24, ['kept', 'since']) and read(aside) == (24, ['kept', 'since'])


def test_a_store_gone_since_the_survey_is_not_made_again(tmp_path):
    """TR27-F4: read-write opens never create a missing store."""
    path = upgraded(World(tmp_path), store(tmp_path), logged=False)
    found = store_scan.Store(path, 24, path.parent / 'backup' / 'pre-v24-2026-12-17.db', 22)
    path.unlink()
    outcome, lines = store_restore.restore_one(found, LATEST)
    assert outcome == store_restore.UNTOUCHED and not path.exists(), lines
    assert store_restore._restore(found.backup, path, b'')[0] == store_restore.NOT_STARTED and not path.exists()


def test_a_store_with_a_journal_sinter_did_not_write_is_left_as_it_is(tmp_path):
    # Fault: a restore, or a move of the old install, opens such a store for writing.
    path = tmp_path / 'sessions.db'
    database(path, 5)
    journal = path.with_name('sessions.db-journal')
    journal.write_bytes(b'from elsewhere' + bytes.fromhex('d9d505f920a163d7'))
    with pytest.raises(store_restore.Untouched, match='was not written by Sinter'):
        store_restore._drain(path)
    with pytest.raises(sqlite3.OperationalError, match='was not written by Sinter'):
        store_scan.read_only(path, mode='rw')
    with pytest.raises(migrate_store.SqliteCopyError, match='was not written by Sinter'):
        migrate_store.content_hash(path)
    assert journal.is_file()
