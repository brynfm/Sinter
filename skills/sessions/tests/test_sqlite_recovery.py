"""A killed writer's journal is played back on a private copy: the same store as SQLite's own, and nothing else touched."""
import importlib.util
import json
import shutil
import sqlite3
import struct
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

import outside_hook_core
import role_identity
import sessions_background
import sessions_store as store
import sqlite_journal
import sqlite_recovery
from sessions_tick import failure_of
from helpers import link_folder
from test_sqlite_journal import names, planted

HOOKS = Path(__file__).resolve().parents[3] / 'hooks'
KILLED = """
import os, sqlite3, sys
conn = sqlite3.connect(sys.argv[1], isolation_level=None)
conn.execute('PRAGMA cache_size = 1')
conn.execute('BEGIN')
conn.execute("UPDATE kept SET x = x || 'b'")
conn.executemany('INSERT INTO kept VALUES (?)', [('y' * 3000,)] * 200)
os._exit(0)
"""


@pytest.fixture
def crashed(tmp_path):
    """A store of 200 rows whose writer was killed half-way through changing them all and adding as many."""
    database = tmp_path / 'project' / store.DB_NAME
    planted(database).unlink()
    conn = sqlite3.connect(database)
    conn.executemany('INSERT INTO kept VALUES (?)', [('a' * 3000,)] * 200)
    conn.commit()
    conn.close()
    subprocess.run([sys.executable, '-c', KILLED, str(database)], check=True)
    return database


def journal_of(database):
    return database.with_name(database.name + '-journal')


def as_sqlite_does(database, folder):
    """The bytes SQLite itself makes of a copy of the pair."""
    folder.mkdir()
    copy = folder / database.name
    shutil.copyfile(database, copy)
    shutil.copyfile(journal_of(database), journal_of(copy))
    conn = sqlite3.connect(copy)
    conn.execute(sqlite_journal.FIRST_READ).fetchone()
    conn.close()
    return copy.read_bytes()


def test_the_store_comes_back_as_sqlite_makes_it_and_the_pair_as_found_stays_until_a_backup(crashed, tmp_path, capsys):
    # Fault: another store than SQLite's, or no way back to what was there before it.
    right, found = as_sqlite_does(crashed, tmp_path / 'sqlite'), (crashed.read_bytes(), journal_of(crashed).read_bytes())
    assert right != found[0]
    conn = store.connect(crashed)
    assert crashed.read_bytes() == right and journal_of(crashed).stat().st_size == 0
    private = store._recovery_folder()
    assert private.parent == tmp_path  # conftest's, never the machine's
    box, = sqlite_recovery.folder_of(crashed, private).iterdir()
    assert str(box) in capsys.readouterr().err
    assert ((box / 'sessions.db').read_bytes(), (box / 'journal-as-found').read_bytes()) == found
    store.backup(conn, crashed.parent, '2026-01-02')
    conn.close()
    assert not box.exists()


@pytest.mark.parametrize('moment', ['before the program', 'after the copy', 'at the write-back'])
def test_a_journal_put_there_during_the_recovery_deletes_nothing(crashed, tmp_path, monkeypatch, moment):
    # Fault: what is played back is what lies under the journal's name later, not what was looked at.
    outside = tmp_path / 'outside.txt'
    outside.write_text('mine')
    right = as_sqlite_does(crashed, tmp_path / 'sqlite')
    module, step = {'before the program': (sqlite_journal, '_play_back'), 'after the copy': (sqlite_recovery, '_play_back'),
                    'at the write-back': (sqlite_recovery, '_write_back')}[moment]
    done = getattr(module, step)

    def after_a_plant(*about):
        journal_of(crashed).write_bytes(names(outside))
        return done(*about)
    monkeypatch.setattr(module, step, after_a_plant)
    before = crashed.read_bytes()
    if moment == 'before the program':
        with pytest.raises(store.StoreForeign):
            store.connect(crashed)
        assert crashed.read_bytes() == before
    else:
        sqlite_recovery.recover(crashed, tmp_path / 'private')
        assert crashed.read_bytes() == right and journal_of(crashed).stat().st_size == 0
    assert outside.read_text() == 'mine'


def test_a_recovery_killed_half_way_is_finished_by_the_next_opener(crashed, tmp_path):
    # Fault: the journal is gone before the store is whole.
    right = as_sqlite_does(crashed, tmp_path / 'sqlite')
    killed = f"""
import os, sys
sys.path.insert(0, {str(Path(sqlite_recovery.__file__).parent)!r})
import sqlite_recovery
writes, done = [], sqlite_recovery._write
def killed(file, data):
    writes.append(1)
    if len(writes) == 3:
        done(file, data[:100])
        os._exit(9)
    done(file, data)
sqlite_recovery._write = killed
sqlite_recovery.main(*sys.argv[1:3])
"""
    before = crashed.read_bytes()
    assert subprocess.run([sys.executable, '-c', killed, str(crashed), str(tmp_path / 'private')]).returncode == 9
    assert crashed.read_bytes() not in (before, right)
    store.connect(crashed).close()
    assert crashed.read_bytes() == right


def test_two_recoveries_at_once_leave_one_right_store(crashed, tmp_path):
    # Fault: the second one writes what it read before the first was done.
    right = as_sqlite_does(crashed, tmp_path / 'sqlite')
    program = [sys.executable, '-I', sqlite_recovery.__file__, str(crashed), str(tmp_path / 'private')]
    both = [subprocess.Popen(program, stdout=subprocess.PIPE) for _ in range(2)]
    said = sorted(json.loads(one.communicate()[0])['result'] for one in both)
    assert said in (['busy', 'done'], ['done', 'none'])
    assert crashed.read_bytes() == right


@pytest.mark.parametrize('doubt', ['a reader', 'an unsound result', 'a second name', 'a change'])
def test_nothing_is_written_in_doubt(crashed, tmp_path, monkeypatch, doubt):
    # Fault: a store somebody reads, one that would not be whole, or another file under its name is written over.
    monkeypatch.setattr(store, 'BUSY_SECONDS', 0.3)
    expected, words = store.StoreBusy, 'locked'
    aside, reader = journal_of(crashed).rename(tmp_path / 'aside'), None
    if doubt == 'an unsound result':
        with crashed.open('r+b') as file:
            file.seek(4096)
            file.write(b'\xff' * 4096)
        text = bytearray(aside.read_bytes())
        text[512 + 4:] = b''  # a journal without its pages
        aside.write_bytes(text)
        expected, words = store.StoreForeign, 'does not make the store sound'
    elif doubt == 'a second name':
        (tmp_path / 'other').hardlink_to(crashed)
        expected, words = store.StoreForeign, 'second name'
    elif doubt == 'a change':
        look = sqlite_recovery._play_back

        def then_changed(box, name):
            played = look(box, name)
            with crashed.open('ab') as file:
                file.write(b'later')
            return played
        monkeypatch.setattr(sqlite_recovery, '_play_back', then_changed)
        expected, words = sqlite_recovery.Busy, None
    before, text = crashed.read_bytes(), aside.read_bytes()  # none after the reader: on POSIX that drops its lock
    if doubt == 'a reader':
        reader = sqlite3.connect(crashed, isolation_level=None)
        reader.execute('PRAGMA schema_version')
        reader.execute('BEGIN')
        reader.execute('PRAGMA user_version').fetchone()
    aside.rename(journal_of(crashed))
    with pytest.raises(expected, match=words):
        if doubt == 'a change':
            sqlite_recovery.recover(crashed, tmp_path / 'private')
        else:
            store.connect(crashed)
    assert crashed.read_bytes().removesuffix(b'later') == before and journal_of(crashed).read_bytes() == text
    if reader is not None:
        reader.close()


def test_recoveries_that_never_finish_leave_a_few_pairs_the_first_one_among_them(crashed, tmp_path, monkeypatch):
    # Fault: another chat that keeps the write-back from ending fills the user's disk, or the pair as found is gone.
    first, private = crashed.read_bytes(), tmp_path / 'private'

    def stopped(store_file, played):
        store_file.seek(0)
        sqlite_recovery._write(store_file, played.read_bytes()[:sqlite_recovery.CHUNK * 2])
        raise OSError('stopped')
    monkeypatch.setattr(sqlite_recovery, '_write_back', stopped)
    folder = sqlite_recovery.folder_of(crashed, private)
    (folder / f'2020-01-01{sqlite_recovery.UNFINISHED}').mkdir(parents=True)
    for _ in range(sqlite_recovery.KEPT + 3):
        assert sqlite_recovery.main(str(crashed), str(private)) == {'result': sqlite_recovery.FAILED, 'why': 'stopped'}
        (min(folder.iterdir()) / 'work').mkdir(exist_ok=True)  # what a killed one leaves
    sqlite_recovery.main(str(crashed), str(private))
    pairs = sorted(folder.iterdir())
    assert len(pairs) == sqlite_recovery.KEPT and (pairs[0] / 'sessions.db').read_bytes() == first
    assert all(sorted(each.name for each in pair.iterdir()) == ['journal-as-found', 'sessions.db'] for pair in pairs)


@pytest.mark.parametrize('is_held', [False, True])
def test_a_store_that_cannot_be_written_is_told_from_one_held(crashed, tmp_path, monkeypatch, is_held):
    # Fault: "try again" for ever for a read-only store, or "read-only" for one a scanner holds for a moment.
    if is_held:
        def shut(*_):
            raise PermissionError('shared with nobody')
        monkeypatch.setattr(sqlite_recovery.os, 'open', shut)
    else:
        crashed.chmod(0o444)
    try:
        said = sqlite_recovery.main(str(crashed), str(tmp_path / 'private'))['result']
    finally:
        crashed.chmod(0o644)
    assert said == (sqlite_recovery.BUSY if is_held and sys.platform == 'win32' else sqlite_recovery.READ_ONLY)


@pytest.mark.parametrize('page_size', [4096, 0])  # 0: SQLite takes the store's own
def test_a_journal_that_would_make_the_store_huge_is_refused(crashed, tmp_path, page_size):
    # Fault: SQLite lengthens the copy to what the journal's first lines say: gigabytes for a small file.
    with journal_of(crashed).open('r+b') as file:
        file.seek(16)
        file.write(struct.pack('>3I', sqlite_recovery.LARGEST // 4096 + 1, 512, page_size))
    before = crashed.read_bytes()
    with pytest.raises(store.StoreForeign, match='too large') as raised:
        store.connect(crashed)
    assert 'will not help' in failure_of(raised.value)[0]
    assert crashed.read_bytes() == before and not [*tmp_path.rglob('journal-as-found')]


@pytest.mark.parametrize('fault', ['no program', 'no answer'])
def test_a_recovery_that_cannot_run_says_so_once_and_what_to_do(crashed, monkeypatch, fault):
    # Fault: "busy, try again" for ever, or a traceback; the user never learns that a journal waits.
    monkeypatch.setattr(sys, 'executable', None if fault == 'no program' else shutil.which('hostname'))
    with pytest.raises(store.StoreForeign) as raised:
        store.connect(crashed)
    said, code = failure_of(raised.value)
    assert code == 1 and str(journal_of(crashed)) in said and 'could not be played back' in said
    assert 'Do not move that file' in said and 'tell the user' in said


def set_up_with(crashed, project):
    """A project whose store is the crashed one."""
    database = project / '.claude' / 'session-roles' / store.DB_NAME
    database.parent.mkdir(parents=True)
    (project / '.claude' / 'rules').mkdir()
    (project / '.claude' / 'rules' / 'sessions.md').write_text('x')
    subprocess.run(['git', 'init', '-q', str(project)], check=True)
    for each in (crashed, journal_of(crashed)):
        each.rename(database.with_name(each.name))
    return database


def end_or_start(hook, folder, root):
    """A turn's end or a chat's start in `folder`."""
    (root / 'skills' / 'sessions').mkdir(parents=True, exist_ok=True)
    (root / 'skills' / 'sessions' / 'role_identity.py').write_text('')
    session, env = '11111111-2222-4333-8444-555555555555', {'CLAUDE_CONFIG_DIR': str(root)}
    if hook == 'Stop':
        text = json.dumps({'hook_event_name': 'Stop', 'session_id': session, 'cwd': str(folder)})
        sessions_background.run_background_hook(root, env, text, datetime.now(timezone.utc))
    else:
        spec = importlib.util.spec_from_file_location('compact_handoff', HOOKS / 'compact-handoff.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.role_lines(str(folder), session, env)


@pytest.mark.parametrize('hook, is_worktree', [('Stop', False), ('Stop', True), ('SessionStart', False)])
def test_what_a_sandboxed_command_may_not_undo_a_hook_does(crashed, tmp_path, monkeypatch, hook, is_worktree):
    # Fault: where every chat's commands run in a sandbox, one killed command shuts the store until a person acts.
    project = tmp_path / 'set-up'
    database, allowed = set_up_with(crashed, project), store._recovery_folder()
    (tmp_path / 'file').write_text('')
    monkeypatch.setattr(store, '_recovery_folder', lambda: tmp_path / 'file' / 'private')
    with pytest.raises(store.StoreForeign) as raised:
        store.connect(database)
    assert 'end your turn, then run this again' in failure_of(raised.value)[0]
    monkeypatch.setattr(store, '_recovery_folder', lambda: allowed)
    folder = project
    if is_worktree:
        folder, admin = tmp_path / 'lane', project / '.git' / 'worktrees' / 'lane'
        shutil.copytree(project / '.claude' / 'rules', folder / '.claude' / 'rules')
        admin.mkdir(parents=True)
        (admin / 'commondir').write_text('../..')
        (folder / '.git').write_text(f'gitdir: {admin}')
    end_or_start(hook, folder, tmp_path / 'config')
    end = time.monotonic() + 20  # a hook does not wait for it
    while journal_of(database).stat().st_size and time.monotonic() < end:
        time.sleep(0.05)
    assert journal_of(database).stat().st_size == 0
    store.connect(database).close()
    assert not [*allowed.glob('*.tried')]


@pytest.mark.parametrize('case', ['a link out of the project', 'no agreement', 'no agreement at a start'])
def test_a_hook_undoes_nothing_outside_a_project_that_is_set_up(crashed, tmp_path, monkeypatch, case):
    # Fault: a hook, outside every sandbox, writes where the chat itself may not; or works for a cloned stranger.
    asked = []
    monkeypatch.setattr(sqlite_journal, 'undo_stopped_write', lambda *about: asked.append(about))
    project, outside = tmp_path / 'set-up', tmp_path / 'outside'
    database = set_up_with(crashed, project)
    if case.startswith('a link'):
        database.parent.rename(outside)
        link_folder(database.parent, outside)
    else:
        (project / '.claude' / 'rules' / 'sessions.md').unlink()
    end_or_start('SessionStart' if case.endswith('start') else 'Stop', project, tmp_path / 'config')
    assert asked == []


def test_a_store_that_takes_long_to_look_at_is_given_up_and_left_alone_by_hooks(tmp_path, monkeypatch):
    # Fault: a project's own database keeps a program busy for as long as it likes, at every turn's end.
    monkeypatch.setattr(sqlite_recovery, 'CHECK_SECONDS', 0.5)
    database, private = tmp_path / store.DB_NAME, tmp_path / 'private'
    slow = "length(replace(hex(zeroblob(1000000)), '0', 'ab')) + a"
    conn = sqlite3.connect(database, isolation_level=None)
    conn.execute(f'CREATE TABLE made (a, b AS ({slow}) NOT NULL, CHECK ({slow} > 0))')
    conn.execute('PRAGMA ignore_check_constraints = ON')
    conn.execute('WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n LIMIT 2000) INSERT INTO made SELECT i FROM n')
    conn.close()
    journal_of(database).write_bytes(b'x')
    began = time.monotonic()
    said = sqlite_recovery.main(str(database), str(private), sqlite_journal.HOOK_TRIES)
    assert said['result'] == sqlite_recovery.REFUSED and time.monotonic() - began < 10
    assert sqlite_recovery.main(str(database), str(private), sqlite_journal.HOOK_TRIES) == {'result': sqlite_recovery.NONE}
    assert sqlite_recovery.main(str(database), str(private))['result'] == sqlite_recovery.REFUSED  # a person asked


def hook_reads(database, seconds):
    with outside_hook_core.snapshot(database, seconds) as conn:
        return conn


@pytest.mark.parametrize('opens', [role_identity.open_read_only, hook_reads])
def test_a_plain_reader_refuses_a_link_under_a_wal_side_name(tmp_path, opens):
    # Fault: with WAL in the header a read-only open empties the file `-shm` leads to.
    database = tmp_path / store.DB_NAME
    planted(database).unlink()
    conn = sqlite3.connect(database)
    conn.execute(f'PRAGMA user_version = {outside_hook_core.SCHEMA_EXPECTED}')
    conn.close()
    opens(database, 1).close()
    outside = tmp_path / 'outside.txt'
    outside.write_text('mine')
    database.with_name(database.name + '-shm').hardlink_to(outside)
    with pytest.raises(sqlite3.OperationalError, match='second name'):
        opens(database, 1)
