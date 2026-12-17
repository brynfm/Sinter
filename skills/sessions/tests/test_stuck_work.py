"""Stuck work (j42 T3): work nobody picks up, flagged on the board past an age; past twice it, overdue: the
coordinator's to take back or drop, never a Needs you item (j649)."""
from datetime import datetime, timedelta, timezone

import sessions
import sessions_roadmap
import pytest

import sessions_store as store
from helpers import (SID_A, SID_B, SID_C, START, cli, coordinated, coordinator_file, crew, directory, me, project,
                     put_file, request, wait_on, write_record)
from sessions import State
from sessions_base import CLEARED_STUCK_HOURS, HANDOVER_STUCK_HOURS, STUCK_OVERDUE_TIMES, WAIT_STUCK_HOURS

GRANTED = datetime(2026, 10, 6, 19, 30, tzinfo=timezone.utc)
RECEIVED = datetime(2026, 10, 6, 19, 0, tzinfo=timezone.utc)  # helpers' request and wait stamp
MINUTE = timedelta(minutes=1)
DAY = {'id': '2026-10-06T19:12:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}


def _read(root, now, text=False, brief=False):
    def state_of(p, start):
        return State.RUNNING

    env = me(root, sid=SID_C, pid=102)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, now, state_of, caller=caller)
    files = sessions.load_session_files(caller.root)
    if text:
        return sessions.format_board(root, caller, directory, files, now, state_of, brief=brief)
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


def _cleared(root, count=1, tasks='j1'):
    _crew(root, queue=_queue(1), grants={SID_A: {'name': 'guns', 'count': count, 'tasks': tasks,
                                                 'granted': sessions._stamp(GRANTED), 'pid': 100,
                                                 'procStart': str(START + 100)}})


def _ms(moment):
    return int(moment.timestamp() * 1000)


def test_a_cleared_job_nobody_started_is_flagged_at_its_age_not_before(tmp_path):
    _cleared(tmp_path)
    due = GRANTED + timedelta(hours=CLEARED_STUCK_HOURS)
    assert _stuck(tmp_path, due - MINUTE) == []
    assert _stuck(tmp_path, due) == [{'kind': 'cleared', 'session': SID_A, 'name': 'guns', 'jobs': [1], 'what': 'j1',
                                      'since': sessions._stamp(GRANTED), 'hours': CLEARED_STUCK_HOURS,
                                      'needsYou': False, 'overdue': False, 'answered': False}]


def test_queued_work_never_cleared_is_waiting_by_design_never_flagged(tmp_path):
    _crew(tmp_path, queue=_queue(1, 2))
    assert _stuck(tmp_path, RECEIVED + timedelta(days=3)) == []


def test_a_handover_with_no_stage_move_is_flagged_at_its_age(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns')])
    due = RECEIVED + timedelta(hours=HANDOVER_STUCK_HOURS)
    assert _stuck(tmp_path, due - MINUTE) == []
    [item] = _stuck(tmp_path, due)
    assert (item['kind'], item['session'], item['jobs'], item['what'], item['hours'], item['overdue']) == (
        'handover', SID_A, [1], 'fit the craft guns', HANDOVER_STUCK_HOURS, False)


def test_an_unanswered_wait_is_flagged_at_its_age(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='fit the craft guns'))
    due = RECEIVED + timedelta(hours=WAIT_STUCK_HOURS)
    assert _stuck(tmp_path, due - MINUTE) == []
    [item] = _stuck(tmp_path, due)
    assert (item['kind'], item['session'], item['what'], item['hours'], item['overdue']) == (
        'wait', SID_B, 'guns: fit the craft guns', WAIT_STUCK_HOURS, False)


def test_twice_the_age_makes_one_overdue_item_never_needs_you_the_same_on_every_refresh(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns')])
    due = RECEIVED + timedelta(hours=HANDOVER_STUCK_HOURS * STUCK_OVERDUE_TIMES)
    assert [item['overdue'] for item in _stuck(tmp_path, due - MINUTE)] == [False]
    first, later = _stuck(tmp_path, due), _stuck(tmp_path, due + timedelta(hours=1))
    assert [item['overdue'] for item in first] == [item['overdue'] for item in later] == [True]
    assert [item['needsYou'] for item in first + later] == [False, False]  # kept for older pages, never set
    assert [(i['kind'], i['session'], i['jobs']) for i in first] == [(i['kind'], i['session'], i['jobs']) for i in later]


def test_the_text_board_lists_stuck_work_once_its_mark_before_the_long_free_text(tmp_path):
    tasks = 'j1 ' + 'x' * 137  # 140 characters: the median job title here
    _cleared(tmp_path, tasks=tasks)
    text = _read(tmp_path, GRANTED + timedelta(hours=CLEARED_STUCK_HOURS * STUCK_OVERDUE_TIMES), text=True)
    hours = CLEARED_STUCK_HOURS * STUCK_OVERDUE_TIMES
    assert 'Stuck work: 1, 1 overdue:' in text
    [line] = [line for line in text.splitlines() if line.startswith('  guns [')]
    assert line.startswith(f'  guns [unpicked {hours}h; overdue] cleared j1 x') and len(line) <= 120
    assert text.count('unpicked') == 1  # the section only: the page marks the lines
    brief = _read(tmp_path, GRANTED + timedelta(hours=hours), text=True, brief=True).splitlines()
    assert 'Stuck work: 1, 1 overdue (board)' in brief
    assert 'Stuck work: 1 (board)' in _read(tmp_path, GRANTED + timedelta(hours=CLEARED_STUCK_HOURS), text=True,
                                             brief=True).splitlines()  # none overdue: as before


def test_the_roadmap_never_counts_overdue_stuck_work_as_needing_you(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns')])
    due = RECEIVED + timedelta(hours=HANDOVER_STUCK_HOURS * STUCK_OVERDUE_TIMES)
    with sessions._reading(project(tmp_path)) as conn:
        counts = [sessions_roadmap.roadmap_data(conn, None, 'Acme', directory(tmp_path), now)['needsYou']
                  for now in (due - MINUTE, due)]
    assert counts == [0, 0]


LATE = GRANTED + timedelta(hours=CLEARED_STUCK_HOURS * STUCK_OVERDUE_TIMES)


def test_a_session_in_a_long_turn_is_never_flagged_cleared(tmp_path):
    _cleared(tmp_path)
    write_record(tmp_path, 100, SID_A, status='busy', statusUpdatedAt=_ms(RECEIVED))
    assert _stuck(tmp_path, LATE) == []


@pytest.mark.parametrize('waits', ['prompt', 'ask', 'stuck'])
def test_a_session_waiting_on_the_user_is_never_flagged_cleared(tmp_path, waits):
    _cleared(tmp_path)
    if waits == 'prompt':
        write_record(tmp_path, 100, SID_A, status='waiting', waitingFor='permission', statusUpdatedAt=_ms(RECEIVED))
    elif waits == 'ask':
        cli(tmp_path, 'ask', '--why', 'which barrel?', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100')
    else:
        put_file(tmp_path, SID_A, 'Weapons.', status={'doing': 'guns', 'next': [], 'stuck': 'which map?',
                                                      'at': '2026-10-06T19:00:00Z'})
    assert _stuck(tmp_path, LATE + timedelta(hours=1)) == []


def test_a_named_current_job_is_never_flagged_cleared(tmp_path):
    _cleared(tmp_path, tasks='j2')
    cli(tmp_path, 'job', 'new', 'Fit the gun', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100')
    with sessions._reading(project(tmp_path)) as conn:
        assert [(row['id'], row['current']) for row in store.board_jobs(conn, '', 0)[0]] == [(1, 0), (2, 1)]
    assert _stuck(tmp_path, LATE + timedelta(hours=1)) == []


def test_a_start_under_the_grant_resets_the_age(tmp_path):
    _cleared(tmp_path, count=2)
    started = GRANTED + timedelta(hours=2)
    put_file(tmp_path, SID_A, 'Weapons.', starts=[{'day': DAY['id'], 'task': 'j1', 'at': sessions._stamp(started),
                                                   'by': 'grant', 'grant': sessions._stamp(GRANTED)}])
    due = started + timedelta(hours=CLEARED_STUCK_HOURS)
    assert _stuck(tmp_path, due - MINUTE) == []
    assert [item['since'] for item in _stuck(tmp_path, due)] == [sessions._stamp(started)]


def test_a_wait_whose_hand_back_came_says_run_wait_done_and_never_needs_you(tmp_path):
    crew(tmp_path)
    back = RECEIVED + timedelta(hours=1)
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='fit the craft guns'),
             backlog=[request(SID_A, 'guns', job='guns fitted', received=sessions._stamp(back))])
    now = back + timedelta(hours=WAIT_STUCK_HOURS * STUCK_OVERDUE_TIMES)
    [item] = _stuck(tmp_path, now)
    assert (item['kind'], item['answered'], item['overdue'], item['since']) == ('wait', True, False,
                                                                                 sessions._stamp(back))
    text = _read(tmp_path, now, text=True)
    assert '  ships [answered: run wait --done] waits on guns: fit the craft guns' in text
    assert '  waits on guns: fit the craft guns\n' in text


def test_a_wait_on_an_unmoved_handover_of_the_same_job_is_one_item_named_for_both(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns')])
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='fit the craft guns'))
    assert [item['kind'] for item in _stuck(tmp_path, RECEIVED + timedelta(hours=WAIT_STUCK_HOURS))] == ['wait']
    [item] = _stuck(tmp_path, RECEIVED + timedelta(hours=HANDOVER_STUCK_HOURS))
    assert (item['kind'], item['session'], item['what']) == ('handover', SID_A, 'fit the craft guns; ships waits on it')


def test_the_text_board_reads_the_jobs_once(tmp_path, monkeypatch):
    _cleared(tmp_path)
    reads = []
    real = store.board_jobs
    monkeypatch.setattr(store, 'board_jobs', lambda *args: reads.append(1) or real(*args))
    _read(tmp_path, LATE, text=True)
    assert len(reads) == 1


@pytest.mark.parametrize('parked', [False, True])
def test_a_parked_sessions_handover_and_a_wait_on_it_are_never_flagged(tmp_path, parked):
    # j55 final F3: asking a parked session about its work would wake it; the park says it waits by design.
    _crew(tmp_path, **({'parks': {SID_A: {'by': 'coordinator', 'since': '2026-10-06T19:00:00Z', 'until': None,
                                         'reason': 'waits for review'}}} if parked else {}))
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns')])
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='paint the guns'))
    due = RECEIVED + timedelta(hours=max(HANDOVER_STUCK_HOURS, WAIT_STUCK_HOURS))
    assert [(item['kind'], item['session']) for item in _stuck(tmp_path, due)] == (
        [] if parked else [('handover', SID_A), ('wait', SID_B)])
