"""Tests for the merge records in the sessions database (j219 task 1, spec 2026-11-30 M3, M7): schema 18's `merges`
and `merged_sessions`, their lookups, `_merge` following them, `forget` freeing a target's names, the export."""
import os
import sqlite3
from datetime import timedelta

import sessions
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, SID_D, cli, jsonl, project, put_file, title, write_record, write_transcript
from test_adopt import SID_E, adopt, setting

STAMP = '2026-11-30T10:00:00Z'
LATER = '2026-11-30T11:00:00Z'
TABLES = ('merges', 'merged_sessions')


def db(root):
    return project(root) / '.claude' / 'session-roles' / store.DB_NAME


def source(ids, name='SFX', old_id=7):
    return {'ids': list(ids), 'old_id': old_id, 'name': name, 'registered': name, 'note': 'Sound effects.',
            'wait': None, 'doing': 'mixing', 'stuck': '', 'stuck_job': None, 'extra': None, 'ask_map': {'3': 9},
            'handoff': None}


def merge_into(conn, target, names=('SFX', 'VFX'), ids=(SID_D,), new_name='effects', stamp=STAMP):
    return store.record_merge(conn, target, new_name, 'plan01', 'backup/merge-plan01.db',
                              {str(target): {'request': 1, 'asks': 0}}, [source(ids)], list(names), stamp)


def table_sql(conn):
    return {row['name']: row['sql'] for row in conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE name IN ('merges', 'merged_sessions')")}


def test_upgrade_17_to_18_runs_the_step(tmp_path):
    put_file(tmp_path, SID_A, 'Effects.')
    with sessions._writing(project(tmp_path)) as conn:
        for table in ('merged_sessions', 'merges'):
            conn.execute(f'DROP TABLE IF EXISTS {table}')
        conn.execute('PRAGMA user_version = 17')
    old = sqlite3.connect(db(tmp_path))
    try:
        assert old.execute("SELECT COUNT(*) FROM sqlite_master WHERE name IN ('merges', 'merged_sessions')"
                           ).fetchone()[0] == 0
    finally:
        old.close()
    with sessions._writing(project(tmp_path)) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] == 18 == store.SCHEMA_VERSION
        upgraded = table_sql(conn)
    assert set(upgraded) == set(TABLES)
    fresh = store.connect(tmp_path / 'fresh' / store.DB_NAME)
    try:
        store.begin_write(fresh)
        store.create(fresh)
        store.commit(fresh)
        assert table_sql(fresh) == upgraded
    finally:
        fresh.close()
    assert list((db(tmp_path).parent / 'backup').glob('pre-v18-*.db'))


def test_record_merge_and_lookup(tmp_path):
    put_file(tmp_path, SID_A, 'Effects.')
    with sessions._writing(project(tmp_path)) as conn:
        target = store.key_of(conn, SID_A)
        number = merge_into(conn, target, ids=(SID_B, SID_D))
        assert store.merged_name(conn, 'sfx') == (target, 'SFX')
        assert store.merged_name(conn, 'VFX') == (target, 'VFX')
        assert store.merged_name(conn, 'effects') is None
        assert store.merged_conversation(conn, SID_D) == target
        assert store.merged_conversation(conn, SID_B) == target
        assert store.merged_conversation(conn, SID_C) is None
        assert store.conversation_of(conn, target) == SID_A
        assert store.conversation_of(conn, target + 99) is None
        [record] = store.merge_records(conn)
    assert record == store.MergeRecord(
        id=number, target=target, at=STAMP, new_name='effects', plan_id='plan01', snapshot='backup/merge-plan01.db',
        counts={str(target): {'request': 1, 'asks': 0}}, sources=[source((SID_B, SID_D))], names=['SFX', 'VFX'])


def test_newest_merge_replaces_a_name(tmp_path):
    put_file(tmp_path, SID_A, 'Effects.')
    put_file(tmp_path, SID_B, 'Audio.')
    with sessions._writing(project(tmp_path)) as conn:
        first, second = store.key_of(conn, SID_A), store.key_of(conn, SID_B)
        merge_into(conn, first, names=('SFX', 'VFX'))
        merge_into(conn, second, names=('sfx',), ids=(SID_C,), new_name='audio', stamp=LATER)
        assert store.merged_name(conn, 'SFX') == (second, 'sfx')
        assert store.merged_name(conn, 'vfx') == (first, 'VFX')
        assert [record.names for record in store.merge_records(conn)] == [['VFX'], ['sfx']]


def test_adopt_of_a_target_repoints_records(tmp_path):
    setting(tmp_path)
    with sessions._writing(project(tmp_path)) as conn:
        merge_into(conn, store.key_of(conn, SID_E))
    assert adopt(tmp_path) == 0
    with sessions._writing(project(tmp_path)) as conn:
        adopter = store.key_of(conn, SID_A)
        assert store.merged_name(conn, 'SFX') == (adopter, 'SFX')
        assert [record.target for record in store.merge_records(conn)] == [adopter]
        assert store.merged_conversation(conn, SID_D) == adopter


def current_jobs(conn, owner):
    return [(row['title'], row['current'], row['set_aside']) for row in conn.execute(
        'SELECT title, current, set_aside FROM jobs WHERE owner = ? ORDER BY id', (owner,))]


def test_set_aside_all(tmp_path):
    for sid in (SID_A, SID_B, SID_C):
        put_file(tmp_path, sid, 'A part.')
    with sessions._writing(project(tmp_path)) as conn:
        target, kept, aside = (store.key_of(conn, sid) for sid in (SID_A, SID_B, SID_C))
        store.new_job(conn, kept, 'Kept current', 'build', STAMP, 'command', True)
        store.new_job(conn, aside, 'Set aside', 'build', STAMP, 'command', True)
        store._merge(conn, kept, target, LATER)  # adopt's default: the target has no current job, so it stays
        assert current_jobs(conn, target) == [('Kept current', 1, None)]
        conn.execute('UPDATE jobs SET current = 0 WHERE owner = ?', (target,))
        store._merge(conn, aside, target, LATER, set_aside_all=True)
        assert current_jobs(conn, target) == [('Kept current', 0, None), ('Set aside', 0, LATER)]


def test_forget_of_a_target_frees_names(tmp_path, capsys):
    write_record(tmp_path, 100, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns')))
    path = write_transcript(tmp_path, SID_C, jsonl(title(SID_C, 'effects')))
    stamp = (NOW - timedelta(days=20)).timestamp()
    os.utime(path, (stamp, stamp))
    put_file(tmp_path, SID_C, 'Effects.')
    with sessions._writing(project(tmp_path)) as conn:
        merge_into(conn, store.key_of(conn, SID_C))
    capsys.readouterr()
    assert cli(tmp_path, 'forget', 'effects', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    out = capsys.readouterr().out
    assert sessions.NAMES_FREE.format(names='SFX, VFX') in out.splitlines()
    assert 'names SFX, VFX are free again' in out
    with sessions._writing(project(tmp_path)) as conn:
        assert store.merged_name(conn, 'SFX') is None
        assert len(store.merge_records(conn)) == 1  # the merge's record stays


def test_forget_of_a_merged_source_id_is_a_no_op(tmp_path):
    put_file(tmp_path, SID_A, 'Effects.')
    with sessions._writing(project(tmp_path)) as conn:
        target = store.key_of(conn, SID_A)
        number = store.new_job(conn, target, 'Mix the shots', 'build', STAMP, 'command', True)
        merge_into(conn, target)
        assert store.forget_session(conn, SID_D, LATER) == []
        row = conn.execute('SELECT has_file, note FROM sessions WHERE id = ?', (target,)).fetchone()
        assert (row['has_file'], row['note']) == (1, 'Effects.')
        assert store.job(conn, number)['closed_at'] is None
        assert store.merged_name(conn, 'SFX') == (target, 'SFX')


def test_key_of_finds_a_merged_conversation(tmp_path):
    put_file(tmp_path, SID_A, 'Effects.')
    with sessions._writing(project(tmp_path)) as conn:
        target = store.key_of(conn, SID_A)
        assert store.key_of(conn, SID_D) is None
        merge_into(conn, target)
        assert store.key_of(conn, SID_D) == target
        assert store.party(conn, SID_D, 'SFX') == target  # no row of its own made for a merged conversation
        assert store.key_of(conn, SID_C) is None


def test_export_holds_merge_tables(tmp_path):
    put_file(tmp_path, SID_A, 'Effects.')
    with sessions._writing(project(tmp_path)) as conn:
        target = store.key_of(conn, SID_A)
        number = merge_into(conn, target)
    with sessions._reading(project(tmp_path)) as conn:
        found = sessions.export_data(conn, NOW, None, None, False)
        merges = [dict(row) for row in conn.execute('SELECT * FROM merges')]
    assert sessions.EXPORT_VERSION == 2 == found['schema_version']
    assert list(found)[-2:] == ['merges', 'mergedSessions']
    assert found['merges'] == merges and [row['id'] for row in found['merges']] == [number]
    assert found['mergedSessions'] == [{'name': 'SFX', 'name_key': 'sfx', 'target': target, 'merge_id': number},
                                       {'name': 'VFX', 'name_key': 'vfx', 'target': target, 'merge_id': number}]
    assert sessions.export_data(None, NOW, None, None, False)['merges'] == []
