"""Tests for the merge records in the sessions database (j219 task 1, spec 2026-11-30 M3, M7): schema 18's `merges`
and `merged_sessions`, their lookups, `_merge` following them, `forget` freeing a target's names, the export."""
import json
import os
import sqlite3
from datetime import timedelta

import pytest

import sessions
import sessions_store as store
import sessions_notes_store as notes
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
        assert conn.execute('PRAGMA user_version').fetchone()[0] == store.SCHEMA_VERSION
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
    assert list((db(tmp_path).parent / 'backup').glob(f'pre-v{store.SCHEMA_VERSION}-*.db'))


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


def schema_21_rows(conn, owner, by):
    """One of each schema 21 row naming `owner` or `by` in every sessions-key column (j478 spec Merges): notes.owner,
    origin_from, read_by; job_links.by; refused.target, sender. Returns (note, link rowid, refused) ids."""
    first, second = (store.new_job(conn, owner, title, 'intake', STAMP, 'command', False) for title in ('Old', 'New'))
    number = notes.add_note(conn, owner, 'Heads up', 'Read me.', 'label', 'queued', STAMP, origin_from=by)
    notes.mark_notes_read(conn, [number], LATER, by=by)
    notes.add_link(conn, first, second, 'folds', STAMP, by)
    link = conn.execute('SELECT MAX(rowid) FROM job_links').fetchone()[0]
    refused = notes.add_refused(conn, owner, by, 'SFX', 'Mix', 'Mix it.', STAMP)
    return number, link, refused


def schema_21_keys(conn, number, link, refused):
    found = conn.execute('SELECT owner, origin_from, read_by FROM notes WHERE id = ?', (number,)).fetchone()
    by = conn.execute('SELECT by FROM job_links WHERE rowid = ?', (link,)).fetchone()[0]
    sent = conn.execute('SELECT target, sender FROM refused WHERE id = ?', (refused,)).fetchone()
    return (*found, by, *sent)


def test_merge_repoints_notes_links_and_refused(tmp_path):
    for sid in (SID_A, SID_B):
        put_file(tmp_path, sid, 'A part.')
    with sessions._writing(project(tmp_path)) as conn:
        target, gone = store.key_of(conn, SID_A), store.key_of(conn, SID_B)
        owned = schema_21_rows(conn, gone, gone)
        named = schema_21_rows(conn, target, gone)
        store._merge(conn, gone, target, LATER)
        assert schema_21_keys(conn, *owned) == (target,) * 6
        assert schema_21_keys(conn, *named) == (target,) * 6
        assert notes.unread_count(conn, [target]) == 0 and len(notes.notes_of(conn, [target])) == 2
        assert conn.execute('SELECT COUNT(*) FROM job_links').fetchone()[0] == 2  # moved, none gone


def test_clear_former_id_keeps_its_notes(tmp_path):
    # /clear: the row keeps its key under the new id, its notes with it; a party row the new id had folds in
    put_file(tmp_path, SID_A, 'Effects.')
    with sessions._writing(project(tmp_path)) as conn:
        key, party = store.key_of(conn, SID_A), store.party(conn, SID_C, 'effects')
        mine = notes.add_note(conn, key, 'Before the clear', 'Kept.', 'label', 'queued', STAMP)
        early = notes.add_note(conn, party, 'Under the new id', 'Folds in.', 'label', 'queued', STAMP,
                               origin_from=party)
        [data] = store.read_sessions(conn)
        store.write_session(conn, {**data, 'sessionId': SID_C, 'formerIds': [SID_A]}, LATER, previous_id=SID_A)
        assert store.key_of(conn, SID_C) == key
        assert [found['id'] for found in notes.unread_notes(conn, [key])] == [mine, early]
        assert notes.note(conn, early)['origin_from'] == key


def export_setting(root):
    """A merge into `effects` whose record holds every kind of thing the export must leave out: conversation ids,
    sessions row ids (old_id, counts keys), paths, extra, an ask map."""
    put_file(root, SID_A, 'Effects.', name='effects')
    with sessions._writing(project(root)) as conn:
        target = store.key_of(conn, SID_A)
        held = {**source((SID_B, SID_D), old_id=777), 'note': 'Sound' + chr(0x202E) + ' effects.',
                'wait': {'onId': SID_C, 'on': 'music', 'job': 'Mix the score'}, 'extra': {'pinned': SID_C},
                'handoff': f'C:/Users/someone/handoffs/{SID_B}/handoff.md'}
        number = store.record_merge(conn, target, 'effects', 'plan01', 'C:/Users/someone/backup/merge-plan01.db',
                                    {str(target): {'request': 1, 'asks': 0}, '777': {'request': 2, 'asks': 1},
                                     '888': {'asks': 3}}, [held], ['SFX', 'VFX'], STAMP)
    return number


def leaks(text):
    found = [sid for sid in (SID_A, SID_B, SID_C, SID_D) if sid[:8] in text]
    return found + [word for word in ('777', '888', 'someone', 'handoff', 'backup', 'pinned', 'ask_map', 'ids',
                                      'old_id', 'extra', 'snapshot', 'name_key') if word in text]


def test_export_merge_objects_hold_names_never_ids(tmp_path):
    number = export_setting(tmp_path)
    with sessions._reading(project(tmp_path)) as conn:
        found = sessions.export_data(conn, NOW, None, None, False)
        texted = sessions.export_data(conn, NOW, None, None, True)
    assert sessions.EXPORT_VERSION == 2 == found['schema_version']
    assert list(found)[-5:] == ['merges', 'merged_sessions', 'notes', 'job_links', 'refused']
    assert found['merges'] == [{
        'id': number, 'at': STAMP, 'new_name': 'effects', 'plan_id': 'plan01', 'target': 'effects',
        'names': ['SFX', 'VFX'],
        'counts': [{'party': 'effects', 'counts': {'request': 1, 'asks': 0}},
                   {'party': 'SFX', 'counts': {'request': 2, 'asks': 1}}, {'party': None, 'counts': {'asks': 3}}],
        'sources': [{'name': 'SFX', 'registered': 'SFX'}]}]
    assert found['merged_sessions'] == [{'name': 'SFX', 'target': 'effects', 'merge_id': number},
                                        {'name': 'VFX', 'target': 'effects', 'merge_id': number}]
    assert leaks(json.dumps(found['merges'] + found['merged_sessions'])) == []
    assert texted['merges'][0]['sources'] == [{'name': 'SFX', 'registered': 'SFX', 'note': 'Sound effects.',
                                               'doing': 'mixing', 'stuck': '', 'wait': 'Mix the score'}]
    assert leaks(json.dumps(texted['merges'])) == []
    assert list(found['merges'][0]) == ['id', 'at', 'new_name', 'plan_id', 'target', 'names', 'counts', 'sources']
    assert list(texted['merges'][0]['sources'][0]) == ['name', 'registered', 'note', 'doing', 'stuck', 'wait']
    assert list(found['merged_sessions'][0]) == ['name', 'target', 'merge_id']
    empty = sessions.export_data(None, NOW, None, None, False)
    assert (empty['merges'], empty['merged_sessions']) == ([], [])


def test_export_reads_a_hand_edited_counts_key_as_no_party(tmp_path):
    """T1-M6: a counts key of digits outside ASCII ('²' passes isdigit, int() raises): no party, the export runs."""
    put_file(tmp_path, SID_A, 'Effects.', name='effects')
    with sessions._writing(project(tmp_path)) as conn:
        store.record_merge(conn, store.key_of(conn, SID_A), 'effects', 'plan01', 'snap.db',
                           {'²': {'asks': 1}, '٣': {'asks': 2}}, [source((SID_D,))], ['SFX'], STAMP)
    with sessions._reading(project(tmp_path)) as conn:
        found = sessions.export_data(conn, NOW, None, None, False)
    assert found['merges'][0]['counts'] == [{'party': None, 'counts': {'asks': 1}},
                                            {'party': None, 'counts': {'asks': 2}}]


def test_export_leaves_out_retired_names_whose_merge_is_unreadable(tmp_path):
    """T1-M7: a damaged merges row is skipped by every reader; a retired name pointing at it names no merge the
    export holds, so it is left out too."""
    number = export_setting(tmp_path)
    with sessions._writing(project(tmp_path)) as conn:
        conn.execute("UPDATE merges SET counts = 'not json' WHERE id = ?", (number,))
    with sessions._reading(project(tmp_path)) as conn:
        found = sessions.export_data(conn, NOW, None, None, False)
    assert (found['merges'], found['merged_sessions']) == ([], [])


def test_snapshot_holds_no_merge_ids_or_text(tmp_path):
    export_setting(tmp_path)
    assert cli(tmp_path, 'snapshot', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    written = (project(tmp_path) / '.claude' / 'session-roles' / 'export' / 'sinter-export.json').read_text(
        encoding='utf-8')
    merges = json.loads(written)
    assert merges['merges'][0]['sources'] == [{'name': 'SFX', 'registered': 'SFX'}]
    assert leaks(json.dumps([merges['merges'], merges['merged_sessions']])) == []


def test_adopt_absorbing_a_merged_source_id_never_takes_the_target(tmp_path):
    put_file(tmp_path, SID_A, 'Effects.')
    put_file(tmp_path, SID_B, 'Guns.')
    with sessions._writing(project(tmp_path)) as conn:
        target = store.key_of(conn, SID_A)
        number = store.new_job(conn, target, 'Mix the shots', 'build', STAMP, 'command', True)
        merge_into(conn, target)  # the record holds SID_D
        store.write_session(conn, {'sessionId': SID_B, 'note': 'Guns.'}, LATER, absorbs=SID_D)
        assert store.key_of(conn, SID_A) == target
        assert store.job(conn, number)['owner'] == target
        assert store.merged_name(conn, 'SFX') == (target, 'SFX')
        row = conn.execute('SELECT has_file, note FROM sessions WHERE id = ?', (target,)).fetchone()
        assert (row['has_file'], row['note']) == (1, 'Effects.')


@pytest.mark.parametrize('counts, sources', [
    ([], [source((SID_D,))]),
    ({}, {'ids': [SID_D]}),
    ({}, ['not a source']),
    ({}, [{**source(()), 'ids': SID_D}]),
    ({}, [{**source(()), 'ids': [7]}]),
])
def test_record_merge_refuses_a_malformed_record(tmp_path, counts, sources):
    put_file(tmp_path, SID_A, 'Effects.')
    with sessions._writing(project(tmp_path)) as conn:
        with pytest.raises(ValueError):
            store.record_merge(conn, store.key_of(conn, SID_A), 'effects', 'plan01', 'snap.db', counts, sources,
                               ['SFX'], STAMP)
        assert store.merge_records(conn) == []


def test_a_malformed_stored_record_is_skipped_on_read(tmp_path):
    put_file(tmp_path, SID_A, 'Effects.')
    with sessions._writing(project(tmp_path)) as conn:
        target = store.key_of(conn, SID_A)
        for counts, sources in (('{}', '[{"ids": "' + SID_D + '"}]'), ('not json', '[]'), ('{}', 'not json'),
                                ('[]', '[]')):
            conn.execute('INSERT INTO merges (target, at, counts, sources) VALUES (?, ?, ?, ?)',
                         (target, STAMP, counts, sources))
        good = merge_into(conn, target, ids=(SID_B,))
        assert store.merged_conversation(conn, SID_D) is None
        assert store.merged_conversation(conn, SID_D[:8]) is None  # a string `ids` is never a substring match
        assert store.merged_conversation(conn, SID_B) == target
        assert [record.id for record in store.merge_records(conn)] == [good]
