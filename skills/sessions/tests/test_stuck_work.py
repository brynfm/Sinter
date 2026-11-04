"""Stuck work (j42 T3): work nobody picks up, flagged on the board past an age; past twice it, one Needs you item."""
from datetime import datetime, timedelta, timezone

import sessions
import sessions_roadmap
from helpers import (SID_A, SID_B, SID_C, START, coordinated, coordinator_file, crew, directory, me, project, put_file,
                     request, wait_on, write_record)
from sessions import State
from sessions_base import CLEARED_STUCK_HOURS, HANDOVER_STUCK_HOURS, STUCK_NEEDS_YOU_TIMES, WAIT_STUCK_HOURS

GRANTED = datetime(2026, 10, 6, 19, 30, tzinfo=timezone.utc)
RECEIVED = datetime(2026, 10, 6, 19, 0, tzinfo=timezone.utc)  # helpers' request and wait stamp
MINUTE = timedelta(minutes=1)
DAY = {'id': '2026-10-06T19:12:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}


def _read(root, now, text=False):
    def state_of(p, start):
        return State.RUNNING

    env = me(root, sid=SID_C, pid=102)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, now, state_of, caller=caller)
    files = sessions.load_session_files(caller.root)
    if text:
        return sessions.format_board(root, caller, directory, files, now, state_of)
    return sessions.board_data(root, caller, directory, files, now, state_of)


def _stuck(root, now):
    return _read(root, now)['stuck']


def _crew(root, **coordinator):
    crew(root)
    for pid, sid in ((100, SID_A), (101, SID_B)):  # last turns ended before the grant
        write_record(root, pid, sid, statusUpdatedAt=int((RECEIVED - MINUTE).timestamp() * 1000))
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, day=DAY, **coordinator)


def _queue(*numbers):
    return {SID_A: {'name': 'guns', 'items': [{'id': n, 'job': f'Queued {n}', 'text': '', 'queued': '2026-10-06T19:00:00Z'}
                                              for n in numbers]}}


def _cleared(root):
    _crew(root, queue=_queue(1), grants={SID_A: {'name': 'guns', 'count': 1, 'tasks': 'j1', 'granted': sessions._stamp(GRANTED),
                                                 'pid': 100, 'procStart': str(START + 100)}})


def test_a_cleared_job_nobody_started_is_flagged_at_its_age_not_before(tmp_path):
    _cleared(tmp_path)
    due = GRANTED + timedelta(hours=CLEARED_STUCK_HOURS)
    assert _stuck(tmp_path, due - MINUTE) == []
    assert _stuck(tmp_path, due) == [{'kind': 'cleared', 'session': SID_A, 'name': 'guns', 'jobs': [1], 'what': 'j1',
                                      'since': sessions._stamp(GRANTED), 'hours': CLEARED_STUCK_HOURS,
                                      'needsYou': False}]


def test_queued_work_never_cleared_is_waiting_by_design_never_flagged(tmp_path):
    _crew(tmp_path, queue=_queue(1, 2))
    assert _stuck(tmp_path, RECEIVED + timedelta(days=3)) == []


def test_a_handover_with_no_stage_move_is_flagged_at_its_age(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns')])
    due = RECEIVED + timedelta(hours=HANDOVER_STUCK_HOURS)
    assert _stuck(tmp_path, due - MINUTE) == []
    [item] = _stuck(tmp_path, due)
    assert (item['kind'], item['session'], item['jobs'], item['what'], item['hours'], item['needsYou']) == (
        'handover', SID_A, [1], 'fit the craft guns', HANDOVER_STUCK_HOURS, False)


def test_an_unanswered_wait_is_flagged_at_its_age(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='fit the craft guns'))
    due = RECEIVED + timedelta(hours=WAIT_STUCK_HOURS)
    assert _stuck(tmp_path, due - MINUTE) == []
    [item] = _stuck(tmp_path, due)
    assert (item['kind'], item['session'], item['what'], item['hours'], item['needsYou']) == (
        'wait', SID_B, 'guns: fit the craft guns', WAIT_STUCK_HOURS, False)


def test_twice_the_age_makes_one_needs_you_item_the_same_on_every_refresh(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns')])
    due = RECEIVED + timedelta(hours=HANDOVER_STUCK_HOURS * STUCK_NEEDS_YOU_TIMES)
    assert [item['needsYou'] for item in _stuck(tmp_path, due - MINUTE)] == [False]
    first, later = _stuck(tmp_path, due), _stuck(tmp_path, due + timedelta(hours=1))
    assert [item['needsYou'] for item in first] == [item['needsYou'] for item in later] == [True]
    assert [(i['kind'], i['session'], i['jobs']) for i in first] == [(i['kind'], i['session'], i['jobs']) for i in later]


def test_the_text_board_marks_the_line_and_lists_stuck_work_for_the_coordinator(tmp_path):
    _cleared(tmp_path)
    text = _read(tmp_path, GRANTED + timedelta(hours=CLEARED_STUCK_HOURS * STUCK_NEEDS_YOU_TIMES), text=True)
    assert f'  cleared: 1 of 1 left (j1), unpicked {CLEARED_STUCK_HOURS * STUCK_NEEDS_YOU_TIMES}h' in text
    assert 'Stuck work: 1, 1 for Robin:' in text
    assert f'  guns: cleared j1, unpicked {CLEARED_STUCK_HOURS * STUCK_NEEDS_YOU_TIMES}h; for Robin' in text


def test_the_roadmap_counts_stuck_work_past_twice_its_age_as_needing_you(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns')])
    due = RECEIVED + timedelta(hours=HANDOVER_STUCK_HOURS * STUCK_NEEDS_YOU_TIMES)
    with sessions._reading(project(tmp_path)) as conn:
        counts = [sessions_roadmap.roadmap_data(conn, None, 'Acme', directory(tmp_path), now)['needsYou']
                  for now in (due - MINUTE, due)]
    assert counts == [0, 1]
