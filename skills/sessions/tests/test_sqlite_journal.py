"""A journal beside a database that Sinter did not write: no writing open touches it."""
import contextlib
import json
import os
import sqlite3
import struct
import subprocess
import sys

import pytest

import sessions_store as store
import sessions_tokens as tokens
import sqlite_journal
from helpers import cli, jsonl, project, SID_A, title, write_record, write_transcript
from sessions_mode import permission_denial

def planted(database, end=sqlite_journal.CLOSING_MARK):
    """A real database with a journal beside it that ends in `end`. Returns the journal."""
    database.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(database)
    conn.execute('CREATE TABLE kept (x)')
    conn.commit()
    conn.close()
    journal = database.with_name(database.name + '-journal')
    journal.write_bytes(b'from elsewhere' + end)
    return journal


@pytest.mark.parametrize('place', ['a command', 'a hook', 'its backup', 'a linked database', 'the token store'])
def test_a_journal_sinter_did_not_write_is_refused_and_touched_by_nothing(tmp_path, monkeypatch, capsys, place):
    # Fault: a store is opened for writing with a journal Sinter did not write beside it.
    folder = project(tmp_path) / '.claude' / 'session-roles'
    database = folder / store.DB_NAME
    if place in ('a command', 'a hook'):
        journal = planted(database)
        if place == 'a hook':  # each permission question asks it, in any project
            assert permission_denial(json.dumps({'cwd': str(project(tmp_path)), 'tool_name': 'Bash'})) == ''
        else:
            write_record(tmp_path, 100, SID_A)
            write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns')))
            assert cli(tmp_path, 'status', '--doing', 'x', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 1
            said = capsys.readouterr().out
            assert str(journal) in said and 'tell the user' in said
    elif place == 'its backup':
        target = folder / 'backup' / 'x.db'
        monkeypatch.setattr(store.secrets, 'token_hex', lambda size: 'known')  # a chat sees the name in the folder
        journal = planted(target.with_name('x.db.known.partial'))
        store.connect(database).close()
        conn = store.connect(database)
        with pytest.raises(store.StoreForeign):
            store._copy(conn, target)
        conn.close()
    elif place == 'a linked database':
        journal = planted(tmp_path / 'data' / 'other.db')
        folder.mkdir(parents=True, exist_ok=True)
        try:
            database.symlink_to(tmp_path / 'data' / 'other.db')
        except OSError:
            pytest.skip('this machine makes no file links')
        with pytest.raises(store.StoreLinked):
            store.connect(database)
    else:
        journal = planted(tokens.db_path(tmp_path))
        with pytest.raises(tokens.StoreTooNew, match='was not written by Sinter'):
            tokens.open_store(tmp_path)
    assert journal.read_bytes() == b'from elsewhere' + sqlite_journal.CLOSING_MARK


KILLED = """
import os, sqlite3, sys
conn = sqlite3.connect(sys.argv[1], isolation_level=None)
conn.execute('PRAGMA cache_size = 1')
conn.execute('BEGIN')
conn.executemany('INSERT INTO kept VALUES (?)', [('x' * 3000,)] * 50)
os._exit(0)
"""


def test_a_journal_of_a_killed_writer_still_rolls_back(tmp_path):
    # Fault: the check refuses Sinter's own journal, and a store is shut for good after one crash.
    database = project(tmp_path) / '.claude' / 'session-roles' / store.DB_NAME
    planted(database).unlink()
    subprocess.run([sys.executable, '-c', KILLED, str(database)], check=True)
    journal = database.with_name(database.name + '-journal')
    assert journal.stat().st_size
    conn = store.connect(database)
    assert conn.execute('SELECT count(*) AS rows FROM kept').fetchone()['rows'] == 0
    conn.close()
    assert not journal.exists() or not journal.stat().st_size


def test_two_copies_at_once_each_finish_theirs(tmp_path, monkeypatch):
    # Fault: the second copy takes the first one's file, which is then renamed half written: an empty backup.
    database, target = tmp_path / store.DB_NAME, tmp_path / 'x.db'
    planted(database).unlink()
    conn, second = store.connect(database), store.connect(database)
    done, turns = store.Connection.backup, []

    def with_another(source, copy, **options):
        turns.append(source)
        if len(turns) == 1:
            store._copy(second, target)
            target.unlink()
        done(source, copy, **options)
    monkeypatch.setattr(store.Connection, 'backup', with_another)
    store._copy(conn, target)
    conn.close()
    second.close()
    with contextlib.closing(sqlite3.connect(target)) as copied:
        assert copied.execute('SELECT count(*) FROM kept').fetchone()[0] == 0
    assert not list(tmp_path.glob('*.partial'))


LOCK_PAGE = 0x40000000 // 4096 + 1


def names(outside):
    """A journal SQLite plays back and then deletes the file `outside`, which it names."""
    mark, name = sqlite_journal.CLOSING_MARK, outside.as_posix().encode()
    head = (mark + struct.pack('>IIIII', 0, 1, 2, 512, 4096)).ljust(512, b'\0')
    return head + struct.pack('>I', LOCK_PAGE) + name + struct.pack('>II', len(name), sum(name)) + mark


@pytest.mark.parametrize('step', ['open', 'wal', 'read', 'read moment', 'write lock', 'write', 'backup', 'copy'])
def test_a_journal_put_there_after_the_look_is_never_played_back(tmp_path, monkeypatch, step):
    # Fault: SQLite plays back a journal put there between the check and its lock, and deletes the file it names.
    database = project(tmp_path) / '.claude' / 'session-roles' / store.DB_NAME
    planted(database).unlink()
    outside = tmp_path / 'outside.txt'
    outside.write_text('mine')
    target = database.with_name('x.db')
    beside = target.with_name('x.db.known.partial') if step == 'copy' else database
    monkeypatch.setattr(store.secrets, 'token_hex', lambda size: 'known')
    if step == 'copy':  # a chat fills it at once: beside an empty file SQLite only drops the journal
        keeps = sqlite_journal.Guard.keep_copy

        def filled(guard, copy):
            planted(beside).unlink()
            keeps(guard, copy)
        monkeypatch.setattr(sqlite_journal.Guard, 'keep_copy', filled)
    # The look is done, the lock comes next; a WAL store: the lock is there, the switch to DELETE comes next
    before, armed = 'close' if step == 'wal' else '_reads', []
    done = getattr(sqlite_journal.Guard, before)

    def then_plants(guard):
        found = done(guard)
        if armed and guard._database == beside and found is not False:
            beside.with_name(beside.name + '-journal').write_bytes(names(outside))
        return found

    monkeypatch.setattr(sqlite_journal.Guard, before, then_plants)
    monkeypatch.setattr(store, 'BUSY_SECONDS', 0.3)
    if step == 'wal':
        other = sqlite3.connect(database)
        other.execute('PRAGMA journal_mode = WAL')
        other.close()
    conn = None if step in ('open', 'wal') else store.connect(database)
    armed.append(True)
    with pytest.raises((store.StoreForeign, sqlite_journal.ForeignJournal)):
        if step in ('open', 'wal'):
            store.connect(database).execute('SELECT x FROM kept')
        elif step == 'read':
            conn.execute('SELECT x FROM kept')
        elif step == 'read moment':
            store.begin_read(conn)
            conn.execute('SELECT x FROM kept')
        elif step == 'write lock':
            store.begin_write(conn)
        elif step == 'write':
            conn.execute('INSERT INTO kept VALUES (1)')
        elif step == 'backup':
            with sqlite3.connect(':memory:') as copy:
                conn.backup(copy)
        else:
            store._copy(conn, target)
    if conn is not None:
        conn.close()
    assert outside.read_text() == 'mine'


def test_the_journal_a_test_plants_does_delete_what_it_names(tmp_path):
    # Fault: the journal above is no longer one SQLite plays back, and that test passes whatever the code does.
    database = tmp_path / 'plain.db'
    planted(database).write_bytes(names(outside := tmp_path / 'outside.txt'))
    outside.write_text('mine')
    conn = sqlite3.connect(database)
    conn.execute('SELECT x FROM kept').fetchall()
    conn.close()
    assert not outside.exists()


def with_wrong_header(database):
    """SQLite corrects the page count within BEGIN IMMEDIATE, so the journal is open before any write."""
    with database.open('r+b') as file:
        file.seek(28)
        file.write(struct.pack('>I', 9))
        file.seek(92)
        file.write(struct.pack('>I', 999))


def put_at_the_end(database, outside):
    with database.with_name(database.name + '-journal').open('ab') as journal:
        journal.write(names(outside)[516:])


@pytest.mark.parametrize('end', ['commit', 'rollback', 'close', 'write, rollback', 'write, close', 'write, held',
                                 'header, rollback', 'header, close', 'header, held', 'new, rollback'])
def test_no_end_of_a_transaction_reads_what_was_put_at_the_end_of_its_journal(tmp_path, monkeypatch, end):
    # Fault: SQLite's own ROLLBACK, or a close, deletes the file named at the end of the journal it has open.
    database = tmp_path / store.DB_NAME
    if 'new' not in end:
        planted(database).unlink()
    if 'header' in end:
        with_wrong_header(database)
    outside = tmp_path / 'outside.txt'
    outside.write_text('mine')
    monkeypatch.setattr(store, 'BUSY_SECONDS', 0.2)
    conn = store.connect(database)
    store.begin_write(conn)
    if 'write' in end:
        conn.execute('INSERT INTO kept VALUES (1)')
    if ',' in end:
        put_at_the_end(database, outside)
    held = sqlite3.connect(database, isolation_level=None)
    if 'held' in end:  # a chat reads on, so neither the commit nor the undo gets its lock
        held.execute('BEGIN')
        held.execute('SELECT x FROM kept').fetchall()
        with pytest.raises(store.StoreBusy):
            store.commit(conn)
    if 'commit' in end:
        store.commit(conn)
    elif 'close' not in end:
        store.rollback(conn)
    conn.close()
    conn.close()  # as a caller's `finally` does; it hid the first error
    assert outside.read_text() == 'mine'
    if 'held' in end:
        held.execute('ROLLBACK')
        store.connect(database).close()
        assert outside.read_text() == 'mine' and not sqlite_journal._held
    if 'new' not in end:
        assert held.execute('SELECT count(*) FROM kept').fetchone()[0] == 0
        held.execute('INSERT INTO kept VALUES (2)')  # no lock was left
    held.close()


def test_a_journal_emptied_as_begin_opens_it_still_counts_as_open(tmp_path, monkeypatch):
    # Fault: another chat empties it at once, the end goes to SQLite's own ROLLBACK, and what is put there is read.
    database = tmp_path / store.DB_NAME
    planted(database).unlink()
    with_wrong_header(database)
    run = sqlite_journal._run

    def emptied(conn, sql, *parameters):
        done = run(conn, sql, *parameters)
        if sql == 'BEGIN IMMEDIATE':
            os.truncate(database.with_name(database.name + '-journal'), 0)
        return done
    conn = store.connect(database)
    monkeypatch.setattr(sqlite_journal, '_run', emptied)
    store.begin_write(conn)
    assert conn.guard._is_open
    conn.close()


@pytest.mark.parametrize('kind', ['keep', 'keep_copy'])
def test_a_kept_database_is_kept_from_others_and_a_reader_there_costs_nothing(tmp_path, monkeypatch, kind):
    # Fault: the lock goes after the keep; a reader's hold ends in SQLite's own ROLLBACK, or in a copy without end.
    database = tmp_path / store.DB_NAME
    planted(database).unlink()
    outside = tmp_path / 'outside.txt'
    outside.write_text('mine')
    uri = database.as_uri() + '?mode=ro'
    guard, conn = sqlite_journal.Guard(database, uri, 0.2, lambda: tmp_path / 'private'), sqlite3.connect(database, isolation_level=None)
    getattr(guard, kind)(conn)
    other = sqlite3.connect(database, isolation_level=None, timeout=0)
    with pytest.raises(sqlite3.OperationalError, match='locked'):
        other.execute('BEGIN IMMEDIATE')
    conn.execute('BEGIN')
    conn.execute('INSERT INTO kept VALUES (1)')
    assert database.with_name(database.name + '-journal').exists() == (kind == 'keep')  # a copy has none to read
    conn.execute('COMMIT')
    conn.close()
    with_wrong_header(database)
    other.execute('BEGIN')
    other.execute('SELECT x FROM kept').fetchall()
    ends, conn = guard.end, sqlite3.connect(database, isolation_level=None)

    def then_ends(*about):
        put_at_the_end(database, outside)
        return ends(*about)

    monkeypatch.setattr(guard, 'end', then_ends)
    with pytest.raises(sqlite3.OperationalError, match='locked'):
        getattr(guard, kind)(conn)
    assert outside.read_text() == 'mine'
    other.close()
    sqlite_journal.finish_held()
    if kind == 'keep_copy':
        conn.close()
    guard.close()
    assert outside.read_text() == 'mine'


@pytest.mark.parametrize('is_open', [True, False])
@pytest.mark.parametrize('is_read_only', [True, False])
def test_no_connection_reaches_a_file_linked_under_a_wal_side_name(tmp_path, is_read_only, is_open):
    # Fault: with WAL in the header a read-only connection too, an open one as well, empties the file `-shm` leads to.
    database = tmp_path / store.DB_NAME
    planted(database).unlink()
    conn = store.connect(database, read_only=is_read_only) if is_open else None
    with database.open('r+b') as file:
        file.seek(18)
        file.write(b'\2\2')
    outside = tmp_path / 'outside.txt'
    outside.write_text('mine')
    os.link(outside, database.with_name(database.name + '-shm'))
    with pytest.raises((store.StoreForeign, sqlite_journal.ForeignJournal)):
        (conn or store.connect(database, read_only=is_read_only)).execute('SELECT x FROM kept')
    if conn is not None:
        conn.close()
    assert outside.read_text() == 'mine'


ENDS = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import sessions_store as store
store.BUSY_SECONDS = 0.1
conn = store.connect(Path(sys.argv[2]))
store.begin_write(conn)
conn.execute('INSERT INTO kept VALUES (1)')
with open(sys.argv[2] + '-journal', 'ab') as journal:
    journal.write(bytes.fromhex(sys.argv[3]))
print('written', flush=True)
sys.stdin.readline()
store.rollback(conn)
conn.close()
"""


def test_a_process_that_ends_beside_a_reader_reads_no_journal_end(tmp_path):
    # Fault: the interpreter's end closes a held connection, which is SQLite's own ROLLBACK.
    database = tmp_path / store.DB_NAME
    planted(database).unlink()
    outside = tmp_path / 'outside.txt'
    outside.write_text('mine')
    skill = os.path.dirname(store.__file__)
    child = subprocess.Popen([sys.executable, '-c', ENDS, skill, str(database), names(outside)[516:].hex()],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert child.stdout.readline() == 'written\n'
    held = sqlite3.connect(database, isolation_level=None)
    held.execute('BEGIN')
    held.execute('SELECT x FROM kept').fetchall()
    child.communicate('end\n', timeout=30)
    held.close()
    assert child.returncode == 0 and outside.read_text() == 'mine'


def test_a_write_reaches_no_file_linked_under_the_journal_name(tmp_path):
    # Fault: SQLite opens the journal at its first write, through a link put there since the lock.
    database = tmp_path / store.DB_NAME
    planted(database).unlink()
    outside = tmp_path / 'outside.txt'
    outside.write_text('mine')
    conn = store.connect(database)
    store.begin_write(conn)
    os.link(outside, database.with_name(database.name + '-journal'))
    with pytest.raises(sqlite_journal.ForeignJournal):
        conn.execute('INSERT INTO kept VALUES (1)')
    conn.close()
    assert outside.read_text() == 'mine'


def test_a_transaction_without_a_write_leaves_the_file_as_it_is_and_wal_goes(tmp_path):
    # Fault: an empty transaction counts as a change, so every reader of the store reloads; a WAL store stays WAL.
    database = tmp_path / store.DB_NAME
    planted(database).unlink()
    before = database.read_bytes()
    conn = store.connect(database)
    store.begin_write(conn)
    store.commit(conn)
    assert database.read_bytes() == before
    conn.execute('INSERT INTO kept VALUES (1)')
    conn.close()
    other = sqlite3.connect(database)
    other.execute('PRAGMA journal_mode = WAL')
    other.close()
    conn = store.connect(database)
    assert conn.execute('SELECT x FROM kept').fetchone()['x'] == 1
    assert conn.execute('PRAGMA journal_mode').fetchone()[0] == 'delete'
    conn.close()
    assert not database.with_name(database.name + '-wal').exists()
