"""j552: `all` (and the board's every-project read) opens another project's sessions database read only: never made,
upgraded, journalled or written, whatever its schema. The caller's own database keeps today's upgrade."""
import hashlib
import sqlite3

import pytest

import sessions_store as store
from helpers import NOW, SID_A, SID_B, listing, project, put_file, write_record  # noqa: F401
from sessions_base import COORDINATOR_PART, DATABASE

NOTE = 'Dashboards.'
NOTES_TABLES = ('DROP TABLE IF EXISTS notes', 'DROP TABLE IF EXISTS job_links', 'DROP TABLE IF EXISTS refused')


def other_project(tmp_path, name='Dash'):
    """The caller (process 100) in Acme; another project `name`, with a coordinator section, whose running session
    (process 101) has a note in its own database. Returns that database's path."""
    folder = project(tmp_path, name)
    agreement = folder / '.claude' / 'rules' / 'sessions.md'
    agreement.write_text(agreement.read_text(encoding='utf-8') + f'\n{COORDINATOR_PART}\n\nOne session paces.\n',
                         encoding='utf-8')
    write_record(tmp_path, 100, SID_A)
    write_record(tmp_path, 101, SID_B, cwd=str(folder))
    put_file(tmp_path, SID_B, NOTE, folder=folder)
    return folder / DATABASE


def reshape(path, version, *statements):
    """The database as another schema left it: `statements` run, then its version set."""
    conn = sqlite3.connect(path)
    try:
        for statement in statements:
            conn.execute(statement)
        conn.execute(f'PRAGMA user_version = {version}')
        conn.commit()
    finally:
        conn.close()


def version_of(path):
    """The schema version from the file header (offset 60, big-endian): read without opening SQLite."""
    return int.from_bytes(path.read_bytes()[60:64], 'big')


def snapshot(path):
    """The database's bytes and every file in its folder (a journal, -wal, -shm or backup would show)."""
    folder = path.parent
    return (hashlib.sha256(path.read_bytes()).hexdigest(),
            sorted(item.relative_to(folder).as_posix() for item in folder.rglob('*')))


def test_an_older_other_store_is_read_as_it_is_and_never_upgraded(tmp_path):
    path = other_project(tmp_path, 'Dash #2')  # a space and a hash: the read-only URI quotes both
    reshape(path, store.SCHEMA_VERSION - 1, *NOTES_TABLES)  # the previous schema's shape
    before = snapshot(path)
    text = listing(tmp_path, pid=100, everything=True)
    assert NOTE in text and '[Dash #2]' in text
    assert version_of(path) == store.SCHEMA_VERSION - 1
    assert snapshot(path) == before


@pytest.mark.parametrize('missing', ['ALTER TABLE sessions DROP COLUMN ask_last', 'DROP TABLE waits'],
                         ids=['column', 'table'])
def test_an_other_store_missing_what_the_reader_needs_lists_its_sessions_from_their_records(tmp_path, missing):
    path = other_project(tmp_path)
    reshape(path, store.SCHEMA_VERSION - 1, *NOTES_TABLES, missing)
    before = snapshot(path)
    text = listing(tmp_path, pid=100, everything=True)
    assert '[Dash]' in text and NOTE not in text
    assert version_of(path) == store.SCHEMA_VERSION - 1
    assert snapshot(path) == before


def test_an_other_store_with_a_row_the_reader_cannot_take_lists_its_sessions_from_their_records(tmp_path):
    """Review M1: a NULL conversation id (hand edit, damage) raised AttributeError out of `all`."""
    path = other_project(tmp_path)
    reshape(path, store.SCHEMA_VERSION, 'PRAGMA legacy_alter_table = ON',  # the table without its NOT NULL, as
            'ALTER TABLE sessions RENAME TO sessions_kept',  # another schema or a hand edit may leave it
            'CREATE TABLE sessions AS SELECT * FROM sessions_kept', 'DROP TABLE sessions_kept',
            'UPDATE sessions SET conversation_id = NULL')
    before = snapshot(path)
    text = listing(tmp_path, pid=100, everything=True)
    assert '[Dash]' in text and NOTE not in text
    assert snapshot(path) == before


def test_a_newer_other_store_is_read_as_it_is_and_never_written(tmp_path):
    path = other_project(tmp_path)
    reshape(path, store.SCHEMA_VERSION + 1)
    before = snapshot(path)
    assert NOTE in listing(tmp_path, pid=100, everything=True)
    assert version_of(path) == store.SCHEMA_VERSION + 1
    assert snapshot(path) == before


def test_an_other_store_left_in_wal_mode_is_not_opened_and_keeps_its_mode(tmp_path):
    path = other_project(tmp_path)
    conn = sqlite3.connect(path)
    assert conn.execute('PRAGMA journal_mode = WAL').fetchone()[0] == 'wal'
    conn.close()  # the last connection: its -wal and -shm files go, the header stays WAL
    before = snapshot(path)
    text = listing(tmp_path, pid=100, everything=True)
    assert '[Dash]' in text
    assert snapshot(path) == before


def test_an_other_stores_hot_journal_is_left_for_its_own_sessions(tmp_path):
    """A journal left by a killed writer: the caller's own read rolls it back (plan P7); another project's never."""
    path = other_project(tmp_path)
    journal = path.with_name(path.name + '-journal')
    spare = tmp_path / 'spare'
    spare.mkdir()
    copy = spare / path.name
    copy.write_bytes(path.read_bytes())
    writer = sqlite3.connect(copy, isolation_level=None)
    writer.execute('CREATE TABLE ballast (x TEXT)')
    writer.execute('INSERT INTO ballast SELECT hex(randomblob(400)) FROM (WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL '
                   'SELECT i + 1 FROM n WHERE i < 300) SELECT i FROM n)')
    writer.execute('PRAGMA cache_size = 1')
    writer.execute('BEGIN IMMEDIATE')
    writer.execute("UPDATE ballast SET x = 'spilled'")  # past the cache: the database file changes, the journal holds
    path.write_bytes(copy.read_bytes())  # the moment a killed writer leaves behind
    journal.write_bytes(copy.with_name(copy.name + '-journal').read_bytes())
    writer.execute('ROLLBACK')
    writer.close()
    before = snapshot(path)
    assert '[Dash]' in listing(tmp_path, pid=100, everything=True)
    assert snapshot(path) == before and journal.is_file()


def test_another_project_without_a_store_gets_none(tmp_path):
    folder = project(tmp_path, 'Dash')
    write_record(tmp_path, 100, SID_A)
    write_record(tmp_path, 101, SID_B, cwd=str(folder))
    assert '[Dash]' in listing(tmp_path, pid=100, everything=True)
    assert not (folder / DATABASE).exists() and not (folder / DATABASE).parent.exists()


def test_the_callers_own_older_store_is_still_upgraded_by_all(tmp_path):
    other_project(tmp_path)
    own = project(tmp_path) / DATABASE
    put_file(tmp_path, SID_A, 'Weapons.')
    reshape(own, store.SCHEMA_VERSION - 1, *NOTES_TABLES)
    assert 'Weapons.' in listing(tmp_path, pid=100, everything=True)
    assert version_of(own) == store.SCHEMA_VERSION
