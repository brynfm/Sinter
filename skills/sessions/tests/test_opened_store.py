"""Tests for opened sessions' rows (j404 task 1, spec 2026-12-09 Design): schema 19's columns and an opened row's life
(register, /clear, adopt, forget, stale), and the name check before the spawn."""
import inspect
import typing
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
STALE = sessions._stamp(NOW - timedelta(minutes=opened.OPEN_START_MINUTES, seconds=1))  # did not start, at NOW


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


def opening(root, sid=SID_B, name='scout', parent=SID_A, route='console', model='opus', stamp=STAMP, live=()):
    """An opened row for `sid`, its parent `parent`'s row (None: no parent); `live`: conversations running now."""
    with writing(root) as conn:
        parent_key = store.key_of(conn, parent) if parent else None
        return opened.record_opening(conn, sid, name, parent_key, route, model, stamp, live)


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
                opened.record_opening(conn, SID_D, name, None, 'console', 'opus', LATER, {SID_C})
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
    """Parent, state and when it opened carry; route and model never (final review I3): the target was never
    opened in a terminal tab, nor on the child's model."""
    put_file(tmp_path, SID_A, 'Lead.')
    opening(tmp_path, route='vscode', model='sonnet')
    write(tmp_path, SID_B, 'scout')
    write(tmp_path, SID_C, 'scout two')
    write(tmp_path, SID_C, 'scout two', absorbs=SID_B)  # the child adopted by a session never opened
    assert opened_part(row(tmp_path, SID_C)) == (key(tmp_path, SID_A), 'running', STAMP, None, None)
    assert opened.in_terminal_tab(project(tmp_path), [SID_C]) == set()  # restore and reopen treat it as any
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


def lead_running(root):
    """lead (SID_A, process 100) running and registered: the caller of forget."""
    write_record(root, 100, SID_A)
    write_transcript(root, SID_A, jsonl(title(SID_A, 'lead')))
    put_file(root, SID_A, 'Lead.')


def test_forget_accepts_an_opened_row_without_a_file_and_clears_it(tmp_path, capsys):
    lead_running(tmp_path)
    opening(tmp_path, stamp=STALE)  # scout never started: no file
    assert sessions.run_forget(tmp_path, me(tmp_path), NOW, 'scout', state_of=alive) == 0
    assert 'scout' in capsys.readouterr().out
    found = row(tmp_path, SID_B)
    assert (found['has_file'], found['parent'], found['opened_state']) == (0, None, None)
    with writing(tmp_path) as conn:
        assert opened.opened_row(conn, SID_B) is None
    opening(tmp_path, sid=SID_C, name='ships', stamp=STALE)
    assert sessions.run_forget(tmp_path, me(tmp_path), NOW, SID_C[:8], state_of=alive) == 0  # by its id's start
    assert opened_part(row(tmp_path, SID_C))[:2] == (None, None)
    opening(tmp_path, sid=SID_D, name='docks')
    write(tmp_path, SID_D, 'docks')  # registered, then closed: forget clears its columns too
    with writing(tmp_path) as conn:
        store.forget_session(conn, SID_D, LATER)
    assert opened_part(row(tmp_path, SID_D))[:2] == (None, None)


def brief_file(root, sid):
    """The brief copy open keeps for `sid` (sessions_launch.brief_copy's place), written."""
    path = project(root) / sessions.FILES_DIR / 'opened' / f'{sid}.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('Brief.', encoding='utf-8')
    return path


def test_forget_of_an_opened_row_removes_only_its_brief_copy(tmp_path):
    lead_running(tmp_path)
    kept = [brief_file(tmp_path, SID_F), brief_file(tmp_path, SID_A)]  # another opened session's; the lead's id
    beside = project(tmp_path) / sessions.FILES_DIR / 'opened' / 'notes.md'
    beside.write_text('Mine.', encoding='utf-8')
    opening(tmp_path, stamp=STALE)  # scout never started: forgotten by the no-file path
    scout = brief_file(tmp_path, SID_B)
    assert sessions.run_forget(tmp_path, me(tmp_path), NOW, 'scout', state_of=alive) == 0
    assert not scout.exists()
    opening(tmp_path, sid=SID_C, name='docks', stamp=STALE)
    docks = brief_file(tmp_path, SID_C)
    write(tmp_path, SID_C, 'docks')
    write(tmp_path, SID_D, 'docks', previous=SID_C)  # registered, /clear'd, closed: its brief named by its first id
    assert sessions.run_forget(tmp_path, me(tmp_path), NOW, 'docks', state_of=alive) == 0
    assert not docks.exists()
    assert all(path.exists() for path in (*kept, beside))


def test_forget_refuses_an_opened_row_still_starting(tmp_path):
    lead_running(tmp_path)
    opening(tmp_path, stamp=sessions._stamp(NOW))  # opened just now: it may register yet
    with pytest.raises(sessions.Refusal, match=r'^scout is still starting'):
        sessions.run_forget(tmp_path, me(tmp_path), NOW, 'scout', state_of=alive)
    assert row(tmp_path, SID_B)['opened_state'] == 'opening'


def test_forget_of_an_ambiguous_name_never_falls_back_to_an_opened_row(tmp_path):
    lead_running(tmp_path)
    put_file(tmp_path, SID_C, 'One.', name='scout')
    put_file(tmp_path, SID_D, 'Two.', name='scout')
    opening(tmp_path, sid=SID_F, stamp=STALE)
    with pytest.raises(sessions.Refusal, match=r'^2 closed sessions are called scout'):
        sessions.run_forget(tmp_path, me(tmp_path), NOW, 'scout', state_of=alive)
    assert row(tmp_path, SID_F)['opened_state'] == 'opening'


def test_a_closed_opened_name_can_be_opened_again(tmp_path):
    put_file(tmp_path, SID_A, 'Lead.')
    opening(tmp_path, sid=SID_C, name='guns')
    write(tmp_path, SID_C, 'guns')  # registered, then closed: not among the live conversations
    again = opening(tmp_path, sid=SID_D, name='guns', stamp=LATER)
    assert row(tmp_path, SID_D)['id'] == again


def test_a_merge_into_a_session_with_a_file_carries_opening_as_running(tmp_path):
    put_file(tmp_path, SID_A, 'Lead.')
    gone = opening(tmp_path)  # scout: opening, no file
    write(tmp_path, SID_C, 'scout two')  # a session with a file, never opened
    with writing(tmp_path) as conn:
        store._merge(conn, gone, store.key_of(conn, SID_C), LATER)  # the merge command's fold: no register after
    assert opened_part(row(tmp_path, SID_C))[:2] == (key(tmp_path, SID_A), 'running')


def test_the_stores_calls_into_opened_rows_are_typed():
    protocol = typing.get_type_hints(store._opened)['return']
    assert protocol is not typing.Any
    for name in ('add_columns', 'repoint_parents', 'mark_running', 'clear_opened'):
        wanted, found = inspect.signature(getattr(protocol, name)), inspect.signature(getattr(opened, name))
        assert [(part.name, part.annotation) for part in list(wanted.parameters.values())[1:]] == [
            (part.name, part.annotation) for part in found.parameters.values()]
        assert wanted.return_annotation == found.return_annotation


def test_stale_opening_is_listed_and_frees_its_name(tmp_path):
    put_file(tmp_path, SID_A, 'Lead.')
    number = opening(tmp_path)
    minutes = timedelta(minutes=opened.OPEN_START_MINUTES)
    late = OPENED_AT + minutes + timedelta(seconds=1)
    with writing(tmp_path) as conn:
        assert opened.stale_opening(conn, OPENED_AT + minutes) == []
        assert opened.stale_opening(conn, late) == [number]
        with pytest.raises(opened.NameTaken):
            opened.record_opening(conn, SID_C, 'scout', None, 'console', 'opus', sessions._stamp(OPENED_AT + minutes),
                                  ())
        again = opened.record_opening(conn, SID_C, 'scout', None, 'console', 'opus', sessions._stamp(late), ())
        assert opened.stale_opening(conn, late) == [number]  # the new one is not stale
    assert row(tmp_path, SID_C)['id'] == again


def test_stale_opening_with_a_live_conversation_still_holds_its_name(tmp_path):
    put_file(tmp_path, SID_A, 'Lead.')
    opening(tmp_path)  # scout: opening, its conversation stuck on a prompt
    late = sessions._stamp(OPENED_AT + timedelta(minutes=opened.OPEN_START_MINUTES, seconds=1))
    with writing(tmp_path) as conn:
        with pytest.raises(opened.NameTaken):
            opened.record_opening(conn, SID_C, 'scout', None, 'console', 'opus', late, {SID_B})
        again = opened.record_opening(conn, SID_C, 'scout', None, 'console', 'opus', late, {SID_D})  # not live: free
    assert row(tmp_path, SID_C)['id'] == again
