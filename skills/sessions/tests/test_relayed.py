"""Tests for the relayed-answers log (j377 spec G10): schema 19's `relayed_answers`, its upgrade step, merge moving
its rows (session and recorder), forget keeping them. Rows put by SQL: the log's writes come with task 5b."""
import sqlite3

import sessions
import sessions_merge_proof as proof
import sessions_store as store
from helpers import SID_A, SID_B, SID_C, project, put_file

STAMP = '2026-12-07T10:00:00Z'


def db(root):
    return project(root) / '.claude' / 'session-roles' / store.DB_NAME


def table_sql(conn):
    return conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'relayed_answers'").fetchone()


def relay(conn, session, recorder):
    return conn.execute('INSERT INTO relayed_answers (at, session, ask_id, question, words, recorder) '
                        'VALUES (?, ?, 1, ?, ?, ?)', (STAMP, session, 'Ship it?', 'Yes', recorder)).lastrowid


def keys_of(conn, row):
    found = conn.execute('SELECT session, recorder FROM relayed_answers WHERE id = ?', (row,)).fetchone()
    return None if found is None else (found['session'], found['recorder'])


def source(sid, old_id, name):
    return {'ids': [sid], 'old_id': old_id, 'name': name, 'registered': name, 'note': '', 'wait': None, 'doing': '',
            'stuck': '', 'stuck_job': None, 'extra': None, 'ask_map': {}, 'handoff': None}


def test_upgrade_18_to_19_adds_the_relayed_answers_table(tmp_path):
    put_file(tmp_path, SID_A, 'Guns.')
    with sessions._writing(project(tmp_path)) as conn:
        conn.execute('DROP TABLE IF EXISTS relayed_answers')
        conn.execute('PRAGMA user_version = 18')
    old = sqlite3.connect(db(tmp_path))
    try:
        assert old.execute("SELECT COUNT(*) FROM sqlite_master WHERE name = 'relayed_answers'").fetchone()[0] == 0
    finally:
        old.close()
    with sessions._writing(project(tmp_path)) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] == store.SCHEMA_VERSION
        upgraded = table_sql(conn)
    assert upgraded is not None
    fresh = store.connect(tmp_path / 'fresh' / store.DB_NAME)
    try:
        store.begin_write(fresh)
        store.create(fresh)
        store.commit(fresh)
        assert tuple(table_sql(fresh)) == tuple(upgraded)
    finally:
        fresh.close()
    assert list((db(tmp_path).parent / 'backup').glob('pre-v19-*.db'))


def test_merge_moves_a_relayed_answer_row_to_the_target(tmp_path):
    for sid, note in ((SID_A, 'Guns.'), (SID_B, 'Ships.'), (SID_C, 'Terrain.')):
        put_file(tmp_path, sid, note)
    with sessions._writing(project(tmp_path)) as conn:
        guns, ships, terrain = (store.key_of(conn, sid) for sid in (SID_A, SID_B, SID_C))
        row = relay(conn, guns, terrain)
        unrecorded = conn.execute('INSERT INTO relayed_answers (at, session, ask_id, question, words) '
                                  "VALUES (?, ?, 2, 'Why?', 'Because')", (STAMP, terrain)).lastrowid
        store._merge(conn, guns, ships, STAMP)
        assert keys_of(conn, row) == (ships, terrain)
        store._merge(conn, terrain, ships, STAMP)
        assert keys_of(conn, row) == (ships, ships)
        assert keys_of(conn, unrecorded) == (ships, None)  # a NULL recorder stays NULL
        number = store.record_merge(conn, ships, 'fleet', 'plan01', 'backup/merge-plan01.db', {},
                                    [source(SID_A, guns, 'guns'), source(SID_C, terrain, 'terrain')],
                                    ['guns', 'terrain'], STAMP)
        record = next(found for found in store.merge_records(conn) if found.id == number)
        assert not [line for line in proof.db_proof(conn, record, None) if 'relayed_answers' in line]
        left = relay(conn, guns, terrain)  # a row a faulty merge left behind: both references named
        assert {line for line in proof.db_proof(conn, record, None) if 'relayed_answers' in line} == {
            f'relayed_answers row {left}: session {guns} has no sessions row',
            f'relayed_answers row {left}: recorder {terrain} has no sessions row'}


def test_forget_keeps_a_relayed_answer_row(tmp_path):
    for sid, note in ((SID_A, 'Guns.'), (SID_C, 'Terrain.')):
        put_file(tmp_path, sid, note)
    with sessions._writing(project(tmp_path)) as conn:
        guns, terrain = store.key_of(conn, SID_A), store.key_of(conn, SID_C)
        asked, recorded = relay(conn, guns, terrain), relay(conn, terrain, guns)
        store.forget_session(conn, SID_A, STAMP)
        assert keys_of(conn, asked) == (guns, terrain)  # an audit line outlives its session's record
        assert keys_of(conn, recorded) == (terrain, guns)
