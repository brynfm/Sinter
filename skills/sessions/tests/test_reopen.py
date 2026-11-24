"""j161 Part 2, Task 4a (ruling R11): the coordinator mod's reopen ask holds a place in Python's count until its
session registers or REOPEN_WAIT_MINUTES pass; the board JSON carries what the mod's choice reads; a reopen that did
not start twice today shows as `opened NAME, it did not start`."""
import json
from datetime import timedelta

import sessions
from helpers import NOW, SID_C, SID_D, alive, me, project, write_record
from sessions_base import FILES_DIR, REOPEN_FAILED_FILE, REOPEN_FILE, REOPEN_WAIT_MINUTES
from test_board_json import board_json, closed_entry, bar, closed_session
from test_plan_advance import advance, plan, send, setting, states, status


def ask(root, sid=SID_D, at=NOW):
    """The mod's reopen.json, `at` as JavaScript's toISOString writes it."""
    folder = project(root) / FILES_DIR / 'dashboard'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / REOPEN_FILE).write_text(json.dumps({'id': sid, 'at': at.strftime('%Y-%m-%dT%H:%M:%S.000Z')}),
                                      encoding='utf-8')


def failed(root, sid=SID_D, day=None):
    folder = project(root) / FILES_DIR / 'dashboard'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / REOPEN_FAILED_FILE).write_text(json.dumps({sid: day or NOW.astimezone().date().isoformat()}),
                                             encoding='utf-8')


def one_place(root):
    """One place; guns, ships running; UI (SID_D) closed with j4 ready; ships's j3 planned."""
    setting(root, at_once=1)
    closed_session(root, status=status('panel'))
    plan(root, 'add', 'ships', 1, 'j3')


def test_pending_reopen_holds_place(tmp_path, capsys):
    one_place(tmp_path)
    ask(tmp_path)
    advance(tmp_path, capsys)
    assert states(tmp_path) == [('p1', 'pending')]  # UI's ask holds the one place


def test_pending_reopen_holds_place_until_the_wait_passes(tmp_path, capsys):
    one_place(tmp_path)
    ask(tmp_path, at=NOW - timedelta(minutes=REOPEN_WAIT_MINUTES))
    assert advance(tmp_path, capsys)[0] == send('ships', 'j3')


def test_pending_reopen_holds_place_until_registered(tmp_path, capsys):
    one_place(tmp_path)
    ask(tmp_path)
    write_record(tmp_path, 103, SID_D)  # UI started: idle, no grant, so no place of its own
    assert advance(tmp_path, capsys)[0] == send('ships', 'j3')


def test_board_day_working_counts_the_ask(tmp_path, capsys):
    one_place(tmp_path)
    ask(tmp_path)
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert data['day']['working'] == 1


def test_board_json_carries_the_reopen_fields(tmp_path):
    setting(tmp_path, at_once=1)
    closed_session(tmp_path, status=status('panel'))
    plan(tmp_path, 'add', 'UI', 1, 'j4')
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert data['reopenWaitMinutes'] == REOPEN_WAIT_MINUTES
    assert data['reopenAttended'] is False  # until Task 4b proves an open without focus
    assert data['reopening'] is None
    assert data['planNotRunning'] == [{'item': 'p1', 'id': SID_D}]
    assert data['day']['room'] is True and data['day']['shareSpent'] is None
    ask(tmp_path)
    assert board_json(tmp_path, sid=SID_C, pid=102)['reopening'] == {'id': SID_D, 'at': '2026-10-06T20:00:00.000Z'}


def test_board_json_room_false_past_the_share(tmp_path, monkeypatch):
    import sessions_board
    setting(tmp_path, at_once=1)
    monkeypatch.setattr(sessions_board, 'past_share', lambda root, now: 50)
    day = board_json(tmp_path, sid=SID_C, pid=102)['day']
    assert day['room'] is False and day['shareSpent'] == 50


def test_reopen_attempt_cap_needs_you_line(tmp_path, capsys):
    setting(tmp_path)
    closed_session(tmp_path, status=status('panel'))
    failed(tmp_path)
    out = advance(tmp_path, capsys, as_json=True)
    assert {'sig': f'reopen-failed:{SID_D}:j4', 'text': 'opened UI, it did not start'} in out['needs']
    assert not [need for need in out['needs'] if need['sig'].startswith('closed:')]
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert closed_entry(data, SID_D)['reopenFailed'] is True and bar(data, SID_D)['reopenFailed'] is True
    capsys.readouterr()
    sessions.run_board(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, state_of=alive)
    assert 'opened UI, it did not start' in capsys.readouterr().out


def test_a_failure_recorded_another_day_is_not_shown(tmp_path, capsys):
    setting(tmp_path)
    closed_session(tmp_path, status=status('panel'))
    failed(tmp_path, day='2026-10-05')
    out = advance(tmp_path, capsys, as_json=True)
    assert not [need for need in out['needs'] if need['sig'].startswith('reopen-failed:')]
    assert 'reopenFailed' not in closed_entry(board_json(tmp_path, sid=SID_C, pid=102), SID_D)
