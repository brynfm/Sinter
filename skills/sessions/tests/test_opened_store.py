"""Tests for opened sessions' rows (j404 task 1, spec 2026-12-09 Design): schema 19's columns and an opened row's life
(register, /clear, adopt, forget, stale), and the name check before the spawn."""
from datetime import datetime, timedelta, timezone

import pytest

import sessions
import sessions_opened_store as opened
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, SID_D, alive, jsonl, me, project, put_file, title, write_record, \
    write_transcript

SID_F = '6e2b9d41-3c7a-4f58-b0e1-9a8d7c6b5f42'
STAMP = '2026-12-09T10:00:00Z'
LATER = '2026-12-09T10:05:00Z'
OPENED_AT = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
COLUMNS = ['parent', 'opened_state', 'opened_at', 'opened_route', 'opened_model']


def writing(root):
    return sessions._writing(project(root))


def row(root, sid):
    with writing(root) as conn:
        found = conn.execute('SELECT * FROM sessions WHERE conversation_id = ?', (sid,)).fetchone()
    return dict(found) if found is not None else None


def opened_part(found):
    return tuple(found[column] for column in COLUMNS)


def key(root, sid):
    return row(root, sid)['id']


def opening(root, sid=SID_B, name='scout', parent=SID_A, route='console', model='opus', stamp=STAMP):
    """An opened row for `sid`, its parent `parent`'s row (None: no parent)."""
    with writing(root) as conn:
        parent_key = store.key_of(conn, parent) if parent else None
        return opened.record_opening(conn, sid, name, parent_key, route, model, stamp)


def column_names(conn):
    return [found['name'] for found in conn.execute('PRAGMA table_info(sessions)')]


def write(root, sid, name, previous=None, absorbs=None):
    """A session's register write: a payload with none of the opened columns' keys; after a /clear (`previous`) it
    lists the id it had, as register does."""
    folder = project(root)
    payload = {'sessionId': sid, 'note': f'{name} notes.', 'name': name, 'formerIds': [previous] if previous else []}
    before = folder / '.claude' / 'session-roles' / f'{previous}.json' if previous else None
    sessions.write_session_file(folder, payload, previous=before, absorbs=absorbs, stamp=STAMP)


def test_upgrade_18_to_19_adds_opened_columns(tmp_path):
    put_file(tmp_path, SID_A, 'Lead.')
    with writing(tmp_path) as conn:
        for column in COLUMNS:
            if column in column_names(conn):
                conn.execute(f'ALTER TABLE sessions DROP COLUMN {column}')
        conn.execute('PRAGMA user_version = 18')
    with writing(tmp_path) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] == 19 == store.SCHEMA_VERSION
        upgraded = column_names(conn)
    assert upgraded[-5:] == COLUMNS
    assert opened_part(row(tmp_path, SID_A)) == (None,) * 5
    fresh = store.connect(tmp_path / 'fresh' / store.DB_NAME)
    try:
        store.begin_write(fresh)
        store.create(fresh)
        store.commit(fresh)
        assert column_names(fresh) == upgraded
    finally:
        fresh.close()


def test_opening_row_has_no_file_and_is_not_a_closed_session(tmp_path):
    put_file(tmp_path, SID_A, 'Lead.')
    number = opening(tmp_path)
    found = row(tmp_path, SID_B)
    assert (found['id'], found['has_file'], found['name']) == (number, 0, 'scout')
    assert opened_part(found) == (key(tmp_path, SID_A), 'opening', STAMP, 'console', 'opus')
    assert SID_B not in sessions.load_session_files(project(tmp_path))
    with writing(tmp_path) as conn:
        assert opened.opened_row(conn, SID_B)['id'] == number
        assert opened.opened_row(conn, SID_A) is None  # registered, never opened
        assert opened.opened_row(conn, SID_C) is None  # unknown


def test_name_taken_by_a_running_or_opening_row_is_refused(tmp_path):
    put_file(tmp_path, SID_A, 'Lead.')
    opening(tmp_path)  # scout: opening
    opening(tmp_path, sid=SID_C, name='guns')
    write(tmp_path, SID_C, 'guns')  # guns registered: running
    with writing(tmp_path) as conn:
        for name in ('Scout', 'GUNS'):
            with pytest.raises(opened.NameTaken):
                opened.record_opening(conn, SID_D, name, None, 'console', 'opus', LATER)
    assert row(tmp_path, SID_D) is None
    opening(tmp_path, sid=SID_D, name='ships', parent=None, stamp=LATER)  # a free name
    assert opened_part(row(tmp_path, SID_D)) == (None, 'opening', LATER, 'console', 'opus')


def test_register_turns_opening_into_running_and_keeps_parent(tmp_path):
    put_file(tmp_path, SID_A, 'Lead.')
    number = opening(tmp_path, route='vscode', model='sonnet')
    write(tmp_path, SID_B, 'scout')
    found = row(tmp_path, SID_B)
    assert (found['id'], found['has_file']) == (number, 1)
    assert opened_part(found) == (key(tmp_path, SID_A), 'running', STAMP, 'vscode', 'sonnet')
    write(tmp_path, SID_B, 'scout')  # a later write changes nothing of them
    assert opened_part(row(tmp_path, SID_B)) == (key(tmp_path, SID_A), 'running', STAMP, 'vscode', 'sonnet')
    assert opened_part(row(tmp_path, SID_A)) == (None,) * 5  # a session never opened stays without


def test_parent_kept_after_the_child_clears(tmp_path):
    put_file(tmp_path, SID_A, 'Lead.')
    number = opening(tmp_path)
    write(tmp_path, SID_B, 'scout')
    write(tmp_path, SID_C, 'scout', previous=SID_B)  # /clear: the row takes the new id
    found = row(tmp_path, SID_C)
    assert found['id'] == number and row(tmp_path, SID_B) is None
    assert opened_part(found)[:2] == (key(tmp_path, SID_A), 'running')
    with writing(tmp_path) as conn:
        assert opened.opened_row(conn, SID_C)['id'] == number
        assert opened.opened_row(conn, SID_B)['conversation_id'] == SID_C  # the first id still finds it


def test_parent_kept_after_the_parent_clears(tmp_path):
    put_file(tmp_path, SID_A, 'Lead.')
    lead = key(tmp_path, SID_A)
    opening(tmp_path)
    with writing(tmp_path) as conn:
        store.party(conn, SID_D, 'lead')  # another session named the new id first: its row folds in
    write(tmp_path, SID_D, 'lead', previous=SID_A)
    assert key(tmp_path, SID_D) == lead
    assert row(tmp_path, SID_B)['parent'] == lead


def test_children_follow_their_parent_through_adopt(tmp_path):
    put_file(tmp_path, SID_A, 'Lead.')
    opening(tmp_path)
    opening(tmp_path, sid=SID_D, name='ships')
    write(tmp_path, SID_C, 'lead two')
    write(tmp_path, SID_C, 'lead two', absorbs=SID_A)  # adopt: the parent's row merges into the adopter's
    assert row(tmp_path, SID_A) is None
    assert row(tmp_path, SID_B)['parent'] == row(tmp_path, SID_D)['parent'] == key(tmp_path, SID_C)


def test_a_merged_childs_parent_and_state_carry_over_when_into_has_none(tmp_path):
    put_file(tmp_path, SID_A, 'Lead.')
    opening(tmp_path, route='vscode', model='sonnet')
    write(tmp_path, SID_B, 'scout')
    write(tmp_path, SID_C, 'scout two')
    write(tmp_path, SID_C, 'scout two', absorbs=SID_B)  # the child adopted by a session never opened
    assert opened_part(row(tmp_path, SID_C)) == (key(tmp_path, SID_A), 'running', STAMP, 'vscode', 'sonnet')
    gone = opening(tmp_path, sid=SID_D, name='ships', parent=SID_A)
    into = opening(tmp_path, sid=SID_F, name='docks', parent=SID_C, route='console', model='haiku', stamp=LATER)
    with writing(tmp_path) as conn:
        store._merge(conn, gone, into, LATER)  # into has its own: kept
    assert opened_part(row(tmp_path, SID_F)) == (key(tmp_path, SID_C), 'opening', LATER, 'console', 'haiku')
    assert row(tmp_path, SID_D) is None


def test_a_self_parent_becomes_null(tmp_path):
    put_file(tmp_path, SID_A, 'Lead.')
    opening(tmp_path)
    write(tmp_path, SID_A, 'Lead', absorbs=SID_B)  # the parent takes in its own child: never its own parent
    assert row(tmp_path, SID_A)['parent'] is None
    opening(tmp_path, sid=SID_C, name='ships')
    write(tmp_path, SID_C, 'ships')
    write(tmp_path, SID_C, 'ships', absorbs=SID_A)  # the child takes in its parent
    assert row(tmp_path, SID_C)['parent'] is None


def test_forget_accepts_an_opened_row_without_a_file_and_clears_it(tmp_path, capsys):
    write_record(tmp_path, 100, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'lead')))
    put_file(tmp_path, SID_A, 'Lead.')
    opening(tmp_path)  # scout never started: no file
    assert sessions.run_forget(tmp_path, me(tmp_path), NOW, 'scout', state_of=alive) == 0
    assert 'scout' in capsys.readouterr().out
    found = row(tmp_path, SID_B)
    assert (found['has_file'], found['parent'], found['opened_state']) == (0, None, None)
    with writing(tmp_path) as conn:
        assert opened.opened_row(conn, SID_B) is None
    opening(tmp_path, sid=SID_C, name='ships')
    assert sessions.run_forget(tmp_path, me(tmp_path), NOW, SID_C[:8], state_of=alive) == 0  # by its id's start
    assert opened_part(row(tmp_path, SID_C))[:2] == (None, None)
    opening(tmp_path, sid=SID_D, name='docks')
    write(tmp_path, SID_D, 'docks')  # registered, then closed: forget clears its columns too
    with writing(tmp_path) as conn:
        store.forget_session(conn, SID_D, LATER)
    assert opened_part(row(tmp_path, SID_D))[:2] == (None, None)


def test_stale_opening_is_listed_and_frees_its_name(tmp_path):
    put_file(tmp_path, SID_A, 'Lead.')
    number = opening(tmp_path)
    minutes = timedelta(minutes=opened.OPEN_START_MINUTES)
    late = OPENED_AT + minutes + timedelta(seconds=1)
    with writing(tmp_path) as conn:
        assert opened.stale_opening(conn, OPENED_AT + minutes) == []
        assert opened.stale_opening(conn, late) == [number]
        with pytest.raises(opened.NameTaken):
            opened.record_opening(conn, SID_C, 'scout', None, 'console', 'opus', sessions._stamp(OPENED_AT + minutes))
        again = opened.record_opening(conn, SID_C, 'scout', None, 'console', 'opus', sessions._stamp(late))
        assert opened.stale_opening(conn, late) == [number]  # the new one is not stale
    assert row(tmp_path, SID_C)['id'] == again
