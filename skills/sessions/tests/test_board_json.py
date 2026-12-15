"""Tests for `board --json`: the board's data, machine-readable, for the coordinator mod (ClaudeMods design §6)."""
import json
import os

import pytest
from datetime import timedelta
from pathlib import Path

import sessions
import sessions_board
import sessions_progress
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, cli, coordinated, coordinator_file, crew, jsonl, me,
                     project, put_file, request, title, wait_on, with_spaces, write_record, write_transcript)
from sessions import Space, State
from sessions_base import _clock

NOW_MS = 1791316800000  # NOW, in milliseconds
GUNS = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100'}


def board_json(root, sid=SID_A, pid=100, states=None):
    states = states or {}

    def state_of(p, start):
        return states.get(p, State.RUNNING)

    env = me(root, sid=sid, pid=pid)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, NOW, state_of, caller=caller)
    return sessions.board_data(root, caller, directory, sessions.load_session_files(caller.root), NOW, state_of)


def session(data, name):
    return next(row for row in data['sessions'] if row['name'] == name)


def test_each_session_carries_its_state_status_requests_and_wait_never_their_text(tmp_path):
    crew(tmp_path, statuses=('busy', 'idle', 'idle'))
    put_file(tmp_path, SID_A, 'Weapons.', status={'doing': 'attachments plan, task 5',
                                                  'next': ['task 6 [delivers]', 'task 7'], 'stuck': '',
                                                  'at': '2026-10-06T19:48:00Z'},
             backlog=[request(SID_B, 'ships', job='fit the craft guns', text='SECRET whole message')])
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='fit the craft guns'))
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert data['project'] == str(project(tmp_path)) and data['projectName'] == 'Acme'
    assert data['generatedAt'] == '2026-10-06T20:00:00Z'
    assert data['caller'] == {'name': 'terrain', 'id': SID_C, 'isCoordinator': False}
    assert data['coordinator'] is None and data['day'] is None
    guns = session(data, 'guns')
    assert guns['id'] == SID_A and guns['shortId'] == SID_A[:8]
    assert guns['state'] == 'busy' and guns['isBusy'] is True and guns['unverified'] is False
    assert guns['status'] == {'doing': 'attachments plan, task 5', 'next': ['task 6 [delivers]', 'task 7'],
                              'nextJobs': [2, 3], 'currentJob': None, 'stuck': '', 'stuckKind': '', 'stuckAnswered': False, 'stuckOn': None, 'stuckJob': None, 'at': '2026-10-06T19:48:00Z',
                              'ageMinutes': 12, 'stale': False}
    assert guns['open'] == [{'from': 'ships', 'job': 'fit the craft guns', 'received': '2026-10-06T19:00:00Z'}]
    ships = session(data, 'ships')
    assert ships['status'] is None and ships['open'] == []
    assert ships['waitsOn'] == {'name': 'guns', 'job': 'fit the craft guns', 'since': '2026-10-06T19:00:00Z',
                                'id': SID_A, 'cold': False}
    assert [row['name'] for row in data['sessions']] == ['guns', 'ships', 'terrain']
    assert 'SECRET' not in json.dumps(data['sessions'])  # jobs carry text (stage 3)


def test_the_coordinator_is_described_apart_and_the_caller_knows_whether_it_is_it(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    put_file(tmp_path, SID_C, 'Coordinator.', status={'doing': 'the day', 'next': [], 'stuck': 'waiting for Robin',
                                                      'at': '2026-10-06T19:50:00Z'},
             backlog=[request(SID_A, 'guns', job='place the turret bug')],
             waiting=wait_on(SID_B, 'ships', job='a decision'))
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert data['caller'] == {'name': 'terrain', 'id': SID_C, 'isCoordinator': True}
    assert {key: value for key, value in data['coordinator'].items() if key not in GRAPH_KEYS} == {
        'name': 'terrain', 'id': SID_C, 'running': True, 'state': 'idle', 'stuck': 'waiting for Robin',
        'stuckKind': 'user', 'stuckAnswered': False, 'fableMark': None,  # j108 D3: attended project, no marker
        'open': [{'from': 'guns', 'job': 'place the turret bug', 'received': '2026-10-06T19:00:00Z'}],
        'waitsOn': {'name': 'ships', 'job': 'a decision', 'since': '2026-10-06T19:00:00Z', 'id': SID_B,
                    'cold': False}, 'asks': [], 'notesUnread': 0}
    assert 'terrain' not in [row['name'] for row in data['sessions']]
    assert board_json(tmp_path)['caller'] == {'name': 'guns', 'id': SID_A, 'isCoordinator': False}


GRAPH_KEYS = ('isBusy', 'idleMinutes', 'context', 'cold', 'warmUntil', 'agents', 'background', 'backgroundRunning')


def test_the_coordinator_carries_what_a_sessions_bar_is_drawn_from_as_its_row_would(tmp_path):
    """j381 (the user 2026-10-20): the coordinator has a bar in the board's graph, counted in nothing, drawn from the
    same facts as a session's: its row's, as they would read were it a session."""
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    write_record(tmp_path, 102, SID_C, statusUpdatedAt=NOW_MS - 25 * 60_000)
    held = board_json(tmp_path, sid=SID_C, pid=102)['coordinator']
    assert (held['isBusy'], held['idleMinutes']) == (False, 25)
    coordinator_file(tmp_path, SID_D, 199, START + 199)  # the role elsewhere: terrain is a session like any other
    plain = session(board_json(tmp_path), 'terrain')
    assert {key: held[key] for key in GRAPH_KEYS} == {key: plain[key] for key in GRAPH_KEYS}
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    write_record(tmp_path, 102, SID_C, status='busy', statusUpdatedAt=NOW_MS - 25 * 60_000)
    held = board_json(tmp_path, sid=SID_C, pid=102)['coordinator']
    assert (held['isBusy'], held['idleMinutes']) == (True, None)  # a running turn is never idle


def test_a_coordinator_not_running_is_named_and_marked_so(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_D, 199, START + 199)
    data = board_json(tmp_path)
    assert data['coordinator']['running'] is False and data['coordinator']['state'] is None
    assert {key: data['coordinator'][key] for key in GRAPH_KEYS} == {
        'isBusy': False, 'idleMinutes': None, 'context': None, 'cold': False, 'warmUntil': None, 'agents': 0,
        'background': [], 'backgroundRunning': 0}


def test_the_day_and_each_sessions_clearance_and_whether_it_counts_as_working(tmp_path):
    crew(tmp_path, statuses=('busy', 'idle', 'idle'))
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102,
                     day={'id': '2026-10-06T19:12:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': 20},
                     grants={SID_A: {'name': 'guns', 'count': 3, 'tasks': 'attachments tasks 5-7',
                                     'granted': '2026-10-06T19:30:00Z', 'pid': 100, 'procStart': str(START + 100)}})
    put_file(tmp_path, SID_A, 'Weapons.', starts=[{'day': '2026-10-06T19:12:00Z', 'task': 'attachments task 5',
                                                   'at': '2026-10-06T19:31:00Z', 'by': 'grant',
                                                   'grant': '2026-10-06T19:30:00Z'}])
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert data['day'] == {'open': True, 'mode': 'normal', 'since': '2026-10-06T19:12:00Z', 'closed': None,
                           'atOnce': 3, 'total': 20, 'working': 1, 'started': 1, 'running': 1, 'pausedUntil': None,
                           'pauseReason': None, 'pace': False, 'atOnceNow': 3, 'paceNote': None,
                           'room': True, 'shareSpent': None}  # running: a working session on today's start (j92: done = started - running)
    guns, ships = session(data, 'guns'), session(data, 'ships')
    assert guns['cleared'] == {'left': 2, 'count': 3, 'tasks': 'attachments tasks 5-7',
                               'grantedAt': '2026-10-06T19:30:00Z', 'jobs': []}  # j126: no job handle in the grant
    assert guns['countsAsWorking'] is True and guns['place'] == 'busy'  # busy before cleared
    assert ships['cleared'] is None and ships['countsAsWorking'] is False and ships['place'] is None


def test_a_clearance_lists_the_job_ids_its_grant_names(tmp_path):
    crew(tmp_path, statuses=('busy', 'idle', 'idle'))
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102,
                     day={'id': '2026-10-06T19:12:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': 20},
                     grants={SID_A: {'name': 'guns', 'count': 2, 'tasks': 'j1706 then j12, not j1706x or aj5',
                                     'granted': '2026-10-06T19:30:00Z', 'pid': 100, 'procStart': str(START + 100)}})
    guns = session(board_json(tmp_path, sid=SID_C, pid=102), 'guns')
    assert guns['cleared']['jobs'] == [12, 1706]


def test_a_session_the_user_spoke_to_holds_a_place_and_says_when(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102,
                     day={'id': '2026-10-06T19:12:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None})
    assert sessions.run_spoke(tmp_path, me(tmp_path, sid=SID_B, pid=101), NOW - timedelta(minutes=3)) == 0
    data = board_json(tmp_path, sid=SID_C, pid=102)
    ships = session(data, 'ships')
    assert (ships['place'], ships['spokenAt'], ships['countsAsWorking']) == ('spoken', '2026-10-06T19:57:00Z', True)
    assert data['day']['working'] == 1 and session(data, 'guns')['spokenAt'] is None


def test_a_granted_session_idle_at_its_usage_limit_holds_a_limited_place(tmp_path):
    # j293: its clearance spent by go, the turn ended by the usage limit: it holds its place until the reset
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102,
                     day={'id': '2026-10-06T19:12:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 1, 'total': None},
                     grants={SID_A: {'name': 'guns', 'count': 1, 'tasks': 'j1', 'granted': '2026-10-06T19:30:00Z',
                                     'pid': 100, 'procStart': str(START + 100)}})
    put_file(tmp_path, SID_A, 'Weapons.', starts=[{'day': '2026-10-06T19:12:00Z', 'task': 'Sights',
                                                   'at': '2026-10-06T19:31:00Z', 'by': 'grant',
                                                   'grant': '2026-10-06T19:30:00Z'}])
    assert sessions.run_usage(tmp_path, me(tmp_path), NOW, five_hour=100.0,
                              five_hour_resets='2026-10-06T22:00:00Z') == 0
    guns = session(board_json(tmp_path, sid=SID_C, pid=102), 'guns')
    assert (guns['place'], guns['countsAsWorking']) == ('limited', True)


def test_board_json_park_object_and_null(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, parks={SID_A: {
        'by': 'self', 'since': '2026-10-06T19:30:00Z', 'until': '2026-10-06T22:00:00Z', 'reason': 'waits for review'}})
    data = board_json(tmp_path)  # the autouse conftest checks the shape against board.ts
    assert session(data, 'guns')['park'] == {'by': 'self', 'since': '2026-10-06T19:30:00Z',
                                             'until': '2026-10-06T22:00:00Z', 'reason': 'waits for review'}
    assert session(data, 'ships')['park'] is None


def test_a_closed_day_says_when_it_closed(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102,
                     day={'id': '2026-10-06T09:00:00Z', 'closed': '2026-10-06T19:00:00Z'})
    day = board_json(tmp_path)['day']
    assert day['open'] is False and day['closed'] == '2026-10-06T19:00:00Z' and day['working'] == day['running'] == 0


def test_idle_minutes_waiting_unverified_and_release_are_raw_values(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, released={SID_B: '2026-10-06T19:55:00Z'})
    write_record(tmp_path, 100, SID_A, statusUpdatedAt=NOW_MS - 25 * 60_000)
    write_record(tmp_path, 101, SID_B, status='waiting', waitingFor='permission',
                 statusUpdatedAt=NOW_MS - 3 * 3_600_000)
    write_record(tmp_path, 103, SID_D, status='busy', statusUpdatedAt=NOW_MS - 3 * 3_600_000)
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'UI')))
    data = board_json(tmp_path, sid=SID_C, pid=102, states={100: State.UNVERIFIED})
    guns, ships, ui = session(data, 'guns'), session(data, 'ships'), session(data, 'UI')
    assert (guns['state'], guns['idleMinutes'], guns['unverified'], guns['releasedAt']) == ('idle', 25, True, None)
    assert (ships['state'], ships['waitingFor'], ships['idleMinutes']) == ('waiting', 'permission', 180)
    assert ships['releasedAt'] == '2026-10-06T19:55:00Z'
    assert (ui['isBusy'], ui['idleMinutes']) == (True, None)  # a running turn is never idle


def test_release_holds_reads_true_within_active_minutes_false_after(tmp_path):
    # j191: releasedAt stays raw (the page shows it); releaseHolds is what decide.ts's `ready` reads
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102,
                     released={SID_A: '2026-10-06T19:55:00Z', SID_B: '2026-10-06T19:45:00Z'})
    data = board_json(tmp_path, sid=SID_C, pid=102)
    guns, ships = session(data, 'guns'), session(data, 'ships')
    assert (guns['releasedAt'], guns['releaseHolds']) == ('2026-10-06T19:55:00Z', True)  # 5 min old
    assert (ships['releasedAt'], ships['releaseHolds']) == ('2026-10-06T19:45:00Z', False)  # 15 min old


def test_a_release_stamped_ahead_of_now_holds_nothing(tmp_path):
    # j191 review M2: another clock's stamp 30 min ahead held ready 40 min; a minute ahead is still this one's
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102,
                     released={SID_A: '2026-10-06T20:30:00Z', SID_B: '2026-10-06T20:00:30Z'})
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert (session(data, 'guns')['releaseHolds'], session(data, 'ships')['releaseHolds']) == (False, True)


def test_a_board_read_by_a_session_keeps_its_own_rows_not_ready_as_advance_reads_it(tmp_path):
    # j191 review M5: not_offered excludes the coordinator's process, never the board's reader
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    put_file(tmp_path, SID_A, 'Guns.', status=next_status('recoil'))
    put_file(tmp_path, SID_B, 'Craft.')
    own_job(tmp_path, SID_B, 'the hull')
    data = board_json(tmp_path, sid=SID_A, pid=100)
    assert (session(data, 'guns')['notReady'], session(data, 'ships')['notReady']) == (None, 'no next line')


def test_not_ready_carries_advances_reason(tmp_path):
    # j191: advance's own reason (sessions_advance.not_ready) per session; None when it would offer it, or no coordinator
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Guns.')
    own_job(tmp_path, SID_A, 'the recoil')
    put_file(tmp_path, SID_B, 'Craft.', status=next_status('hull'))
    assert [row['notReady'] for row in board_json(tmp_path, sid=SID_C, pid=102)['sessions']] == [None, None, None]
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, released={SID_B: '2026-10-06T19:58:00Z'})
    write_record(tmp_path, 103, SID_D, status='busy')
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'UI')))
    put_file(tmp_path, SID_D, 'UI.', status=next_status('panel'))
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert session(data, 'guns')['notReady'] == 'no next line'
    assert session(data, 'ships')['notReady'] == f'released by hand at {_clock("2026-10-06T19:58:00Z")}'
    assert session(data, 'UI')['notReady'] == 'busy'
    coordinator_file(tmp_path, SID_C, 102, START + 102, released={SID_B: '2026-10-06T19:45:00Z'})  # lapsed
    assert session(board_json(tmp_path, sid=SID_C, pid=102), 'ships')['notReady'] is None


def test_a_stuck_line_is_carried(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_B, 'Craft.', status={'doing': 'fits', 'next': [], 'stuck': 'which map? Robin to say',
                                                'at': '2026-10-06T19:40:00Z'})
    assert session(board_json(tmp_path), 'ships')['status']['stuck'] == 'which map? Robin to say'


def test_sessions_not_running_appear_only_with_work(tmp_path):
    crew(tmp_path)
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'UI')))
    put_file(tmp_path, SID_D, 'UI.', updatedAt='2026-10-06T19:00:00Z',
             backlog=[request(SID_A, 'guns', job='draw the ammo counter')])
    assert board_json(tmp_path)['notRunning'] == [{'name': 'UI', 'id': SID_D, 'open': 1, 'queued': 0,
                                                     'doing': None, 'space': None, 'next': [], 'nextJobs': [],
                                                     'currentJob': None,
                                                     'requests': [{'from': 'guns', 'job': 'draw the ammo counter',
                                                                   'received': '2026-10-06T19:00:00Z'}],
                                                     'queuedJobs': [], 'openMe': True, 'work': 1, 'ready': 1, 'toTriage': 0,
                                                     'top': 'j1', 'topTitle': 'draw the ammo counter', 'triage': False,
                                                     'notesUnread': 0,
                                                     'parent': None, 'opened': None}]
    with sessions._writing(project(tmp_path)) as conn:  # UI finishes j1 (backlog done; spec W)
        store.close_job(conn, 1, 'done', '2026-10-06T19:30:00Z', 'command')
    assert board_json(tmp_path)['notRunning'] == []


def test_the_command_prints_ascii_json_and_writes_nothing(tmp_path, capsys):
    crew(tmp_path)
    put_file(tmp_path, SID_B, 'Craft.', status={'doing': 'fits → done…', 'next': ['hull'], 'stuck': '',
                                                'at': '2026-10-06T19:40:00Z'})  # j161: a closed one shows with work
    folder = project(tmp_path) / '.claude' / 'session-roles'
    before = sorted(path.name for path in folder.iterdir())
    assert cli(tmp_path, 'board', '--json', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    out = capsys.readouterr().out
    assert out.isascii()  # piped stdout is cp1252 on Windows: a non-ASCII character would raise
    # the command checks real processes, and these are not running: ships is listed as not running
    assert [row['doing'] for row in json.loads(out)['notRunning']] == ['fits → done…']
    assert sorted(path.name for path in folder.iterdir()) == before


def test_a_refusal_comes_back_as_json_with_its_exit_code(tmp_path, capsys):
    plain = project(tmp_path, 'Input', set_up=False)
    write_record(tmp_path, 100, SID_A, cwd=str(plain))
    assert cli(tmp_path, 'board', '--json', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 2
    assert 'not set up' in json.loads(capsys.readouterr().out)['error']


def test_without_json_the_board_is_the_page_it_was(tmp_path, capsys):
    crew(tmp_path)
    assert cli(tmp_path, 'board', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    assert capsys.readouterr().out.startswith('Acme: no coordinator. ')


def test_the_board_carries_the_spaces_and_each_sessions_space(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_D, 'UI.', backlog=[request(SID_A, 'guns')])
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'UI')))
    assert board_json(tmp_path)['spaces'] == []
    with_spaces(tmp_path, Space('Game', 'the play itself.', ('guns',), ()), Space('Interface', 'screens.', ('ui',)))
    data = board_json(tmp_path)
    assert data['spaces'] == [{'name': 'Game', 'purpose': 'the play itself.', 'sessions': ['guns'], 'folders': []},
                              {'name': 'Interface', 'purpose': 'screens.', 'sessions': ['ui'], 'folders': []}]
    assert {item['name']: item['space'] for item in data['sessions']} == {'guns': 'Game', 'ships': None,
                                                                          'terrain': None}
    assert [(item['name'], item['space']) for item in data['notRunning']] == [('UI', 'Interface')]


def test_a_stuck_line_carries_its_kind_and_the_session_it_waits_on_by_name(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status={'doing': 'd', 'next': [], 'stuck': 'the gates are red',
                                                  'stuckOn': 'blocked', 'at': '2026-10-06T19:50:00Z'})
    put_file(tmp_path, SID_B, 'Craft.', status={'doing': 'd', 'next': [], 'stuck': 'the gun mounts',
                                                'stuckOn': SID_A, 'at': '2026-10-06T19:50:00Z'})
    put_file(tmp_path, SID_C, 'Maps.', status={'doing': 'd', 'next': [], 'stuck': 'which map?',
                                               'stuckOn': 'nonsense', 'at': '2026-10-06T19:50:00Z'})
    data = board_json(tmp_path)
    kinds = {row['name']: (row['status']['stuckKind'], row['status']['stuckOn']) for row in data['sessions']}
    assert kinds == {'guns': ('blocked', None), 'ships': ('session', 'guns'), 'terrain': ('user', None)}


def test_a_status_line_the_session_worked_past_is_flagged_stale(tmp_path):
    # Board truth §4: 30+ min old, and the session busy now, or its state changed 5+ min after the line.
    crew(tmp_path, statuses=('busy', 'idle', 'idle'))
    write_record(tmp_path, 101, SID_B, status='idle', statusUpdatedAt=1791315900000)  # idle since 19:45
    write_record(tmp_path, 102, SID_C, status='idle', statusUpdatedAt=1791313380000)  # idle since 19:03
    line = {'doing': 'd', 'next': [], 'stuck': '', 'at': '2026-10-06T19:00:00Z'}
    for sid in (SID_A, SID_B, SID_C):
        put_file(tmp_path, sid, 'Note.', status=line)
    put_file(tmp_path, SID_D, 'UI.', status={**line, 'at': '2026-10-06T19:50:00Z'})
    write_record(tmp_path, 103, SID_D, status='busy')
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'UI')))
    stale = {row['name']: row['status']['stale'] for row in board_json(tmp_path)['sessions']}
    assert stale == {'guns': True, 'ships': True, 'terrain': False, 'UI': False}


def test_a_line_left_at_a_tasks_start_is_stale_once_the_session_worked_past_it(tmp_path):
    # Final review minor 4: a line written as a task started, the task done 10 min later, idle since: `doing` named a
    # finished task for hours, never flagged (the gap had to be 30 min). A line written as the session stopped is not.
    crew(tmp_path)
    write_record(tmp_path, 101, SID_B, status='idle', statusUpdatedAt=1791313800000)  # idle since 19:10
    write_record(tmp_path, 102, SID_C, status='idle', statusUpdatedAt=1791313380000)  # idle since 19:03
    for sid in (SID_B, SID_C):
        put_file(tmp_path, sid, 'Note.', status={'doing': 'd', 'next': [], 'stuck': '', 'at': '2026-10-06T19:00:00Z'})
    stale = {row['name']: row['status']['stale'] for row in board_json(tmp_path)['sessions'] if row['status']}
    assert stale == {'ships': True, 'terrain': False}


def test_an_empty_claude_tab_is_no_row_but_one_entry(tmp_path):
    # Board truth §6: a running record with no transcript and no session file: a tab never typed into.
    crew(tmp_path)
    write_record(tmp_path, 103, SID_D, statusUpdatedAt=1791313200000)
    data = board_json(tmp_path)
    assert data['emptyTabs'] == [{'id': SID_D, 'shortId': SID_D[:8], 'openedAt': '2026-10-06T19:00:00Z'}]
    assert SID_D not in [row['id'] for row in data['sessions']]


def test_an_empty_tab_never_counts_as_working(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, grants={},
                     day={'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None})
    before = board_json(tmp_path)['day']['working']
    write_record(tmp_path, 103, SID_D, statusUpdatedAt=1791316680000)  # opened 19:58: a recent state change
    assert board_json(tmp_path)['day']['working'] == before


def test_pids_are_this_projects_running_sessions_sorted_never_another_projects_or_a_gone_one(tmp_path):
    # The mod's beat counts a Claude Code `<pid>.json` change only for these.
    crew(tmp_path)
    write_record(tmp_path, 103, SID_D, statusUpdatedAt=1791313200000)  # an empty tab: running here too
    write_record(tmp_path, 104, '0b7c1e52-6d0a-4c1e-9f3e-2f5b8a9d4e10', cwd=str(project(tmp_path, 'Other')))
    write_record(tmp_path, 99, '9e2b6f1a-3c4d-4e5f-8a7b-6c5d4e3f2a1b')  # its process gone
    assert board_json(tmp_path, states={99: State.GONE})['pids'] == [100, 101, 102, 103]


def test_a_closed_session_keeps_its_tasks_on_the_board_never_a_requests_text(tmp_path):
    # Spec §8: after a restart the board's Tasks fell from 60-80 to 13; the files still held them.
    crew(tmp_path)
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'UI')))
    put_file(tmp_path, SID_D, 'UI.', updatedAt='2026-10-06T19:00:00Z',
             backlog=[request(SID_A, 'guns', job='draw the ammo counter', text='SECRET')],
             status={'doing': 'screens', 'next': ['settings tab', 'deploy screen'], 'stuck': '',
                     'at': '2026-10-06T19:00:00Z'})
    [gone] = board_json(tmp_path)['notRunning']
    assert gone['next'] == ['settings tab', 'deploy screen'] and gone['queuedJobs'] == []
    assert gone['requests'] == [{'from': 'guns', 'job': 'draw the ammo counter', 'received': '2026-10-06T19:00:00Z'}]
    assert 'SECRET' not in json.dumps(gone)


def test_jobs_carry_every_field_the_page_draws(tmp_path):
    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Fit the gun', **GUNS)
    cli(tmp_path, 'status', '--doing', 'Fit the gun', '--stuck', 'which barrel?', '--on', 'user', **GUNS)
    with sessions._writing(project(tmp_path)) as conn:
        store.set_fields(conn, 1, plan_file='docs/p.md', plan_task=3, plan_done=2)
    [job] = board_json(tmp_path)['jobs']
    assert job == {
        'id': 1, 'handle': 'j1', 'title': 'Fit the gun', 'text': '', 'owner': {'id': SID_A, 'name': 'guns'},
        'stage': 'intake', 'stageAt': '2026-10-06T20:00:00Z', 'createdAt': '2026-10-06T20:00:00Z',
        'plan': {'file': 'docs/p.md', 'task': 3, 'done': 2, 'total': None}, 'origin': 'request', 'clearedAt': None,
        'from': None, 'current': True, 'setAside': None, 'closedAt': None, 'closedHow': None, 'closedToday': False,
        'waiting': 'you', 'project': None, 'after': [], 'held': False, 'facts': {},
        'finishedAt': None,
        'history': [{'stage': 'intake', 'at': '2026-10-06T20:00:00Z', 'by': 'session', 'note': 'new'},
                    {'stage': 'intake', 'at': '2026-10-06T20:00:00Z', 'by': 'command', 'note': 'current'}]}  # j478 B


def _planned_job(root, done=1, total=7, plan='docs/plans/p.md'):
    """j1, current, on `plan` with its field at `done` of `total`."""
    crew(root)
    cli(root, 'job', 'new', 'Fit the gun', **GUNS)
    with sessions._writing(project(root)) as conn:
        store.set_fields(conn, 1, plan_file=plan, plan_task=done + 1, plan_done=done, plan_total=total)


def _ledger(root, folder, text, marker=None):
    """An SDD workspace (superpowers `sdd-workspace`): `progress.md` and, when given, its `plan-path` marker."""
    place = project(root) / '.superpowers' / 'sdd' / folder
    place.mkdir(parents=True, exist_ok=True)
    (place / 'progress.md').write_text(text, encoding='utf-8')
    if marker is not None:
        (place / 'plan-path').write_text(marker + '\n', encoding='utf-8')


def test_plan_done_counts_distinct_completed_tasks_in_the_ledger(tmp_path):
    # j775 D3: the field moves only on task-brief/task-done; out-of-order briefs read wrong (j752 `build 2/7`).
    _planned_job(tmp_path, done=1)
    _ledger(tmp_path, 'p', '# SDD ledger — plan: docs/plans/p.md\nTask 1: complete\n'
                           '- Task 3: complete (abc123, review clean)\nTask 3: complete\nTask 4: in progress\n')
    assert board_json(tmp_path)['jobs'][0]['plan']['done'] == 2


def test_a_suffixed_workspace_is_found_by_its_plan_path_marker(tmp_path):
    _planned_job(tmp_path, done=0)
    _ledger(tmp_path, 'p', '# SDD ledger — plan: docs/other/p.md\nTask 1: complete\n', marker='docs/other/p.md')
    _ledger(tmp_path, 'p-plans', '# SDD ledger — plan: docs/plans/p.md\n* Task 1: complete\nTask 2: complete\n'
                                 'Task 5: complete\n', marker='docs/plans/p.md')
    assert board_json(tmp_path)['jobs'][0]['plan']['done'] == 3


def test_a_ledger_naming_another_plan_is_ignored(tmp_path):
    _planned_job(tmp_path, done=1)
    _ledger(tmp_path, 'p', '# SDD ledger — plan: docs/old/p.md\nTask 1: complete\nTask 2: complete\n'
                           'Task 3: complete\n')
    assert board_json(tmp_path)['jobs'][0]['plan']['done'] == 1


def test_no_ledger_leaves_the_field_and_done_never_passes_total(tmp_path):
    _planned_job(tmp_path, done=4)
    assert board_json(tmp_path)['jobs'][0]['plan']['done'] == 4
    _ledger(tmp_path, 'p', '# SDD ledger — plan: docs/plans/p.md\n'
            + ''.join(f'Task {n}: complete\n' for n in range(1, 10)))
    assert board_json(tmp_path)['jobs'][0]['plan']['done'] == 7


def test_an_unreadable_ledger_leaves_the_field(tmp_path):
    # j775 T1-M3: progress.md a folder (any OSError): the field stands, the board still draws.
    _planned_job(tmp_path, done=2)
    (project(tmp_path) / '.superpowers' / 'sdd' / 'p' / 'progress.md').mkdir(parents=True)
    assert board_json(tmp_path)['jobs'][0]['plan']['done'] == 2


def test_a_marker_less_stem_folder_of_another_plan_loses_to_this_plans_marker(tmp_path):
    # j775 T1-M3: two plans named p.md; the legacy `p/` (no marker) is the other plan's, `p-2/` is marked for this one.
    _planned_job(tmp_path, done=0)
    _ledger(tmp_path, 'p', '# SDD ledger — plan: docs/old/p.md\nTask 1: complete\nTask 2: complete\n'
                           'Task 3: complete\n')
    _ledger(tmp_path, 'p-2', '# SDD ledger — plan: docs/plans/p.md\nTask 1: complete\n', marker='docs/plans/p.md')
    assert board_json(tmp_path)['jobs'][0]['plan']['done'] == 1


def test_the_ledger_markers_are_read_once_per_board_not_once_per_job(tmp_path, monkeypatch):
    # j775 T1-M4: jobs x workspaces small reads each board call -> one read per marker.
    _planned_job(tmp_path, done=0)
    cli(tmp_path, 'job', 'new', 'Paint it', **GUNS)
    with sessions._writing(project(tmp_path)) as conn:
        store.set_fields(conn, 2, plan_file='docs/plans/q.md', plan_task=1, plan_done=0, plan_total=5)
    _ledger(tmp_path, 'p-plans', '# SDD ledger — plan: docs/plans/p.md\nTask 1: complete\n', marker='docs/plans/p.md')
    _ledger(tmp_path, 'q-plans', '# SDD ledger — plan: docs/plans/q.md\nTask 1: complete\nTask 2: complete\n',
            marker='docs/plans/q.md')
    reads = []
    original_open = Path.open

    def counted(self, *args, **kwargs):
        if self.name == 'plan-path':
            reads.append(self.parent.name)
        return original_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'open', counted)
    done = {job['id']: job['plan']['done'] for job in board_json(tmp_path)['jobs']}
    assert done == {1: 1, 2: 2}
    assert sorted(reads) == ['p-plans', 'q-plans']


@pytest.mark.parametrize('component', ['.superpowers', 'sdd', 'p'])
def test_ledger_never_enters_a_linked_directory(tmp_path, component):
    _planned_job(tmp_path, done=0)
    place = project(tmp_path)
    for part in ('.superpowers', 'sdd', 'p'):
        place = place / part
        if part == component:
            target = tmp_path / 'elsewhere'
            target.mkdir()
            if os.name == 'nt':
                import _winapi
                _winapi.CreateJunction(str(target), str(place))
            else:
                place.symlink_to(target, target_is_directory=True)
            place = target
        else:
            place.mkdir()
    (place / 'progress.md').write_text('# SDD ledger — plan: docs/plans/p.md\nTask 1: complete\n', encoding='utf-8')
    assert board_json(tmp_path)['jobs'][0]['plan']['done'] == 0


@pytest.mark.parametrize('name', ['plan-path', 'progress.md'])
@pytest.mark.parametrize('kind', ['linked', 'oversize', 'directory'])
def test_ledger_rejects_unsafe_files_before_open_and_never_falls_back(tmp_path, monkeypatch, name, kind):
    _planned_job(tmp_path, done=0)
    place = project(tmp_path) / '.superpowers' / 'sdd' / 'p'
    place.mkdir(parents=True)
    unsafe = place / name
    for path, text in [(place / 'plan-path', 'docs/plans/p.md'),
                       (place / 'progress.md', '# SDD ledger — plan: docs/plans/p.md\nTask 1: complete\n')]:
        if path != unsafe:
            path.write_text(text, encoding='utf-8')
        elif kind == 'linked':
            target = tmp_path / 'elsewhere'
            target.write_text(text, encoding='utf-8')
            path.hardlink_to(target)
        elif kind == 'directory':
            path.mkdir()
        else:
            path.write_text(text + ' ' * (16384 if name == 'plan-path' else 1048576), encoding='utf-8')
    original_open = Path.open

    def guarded(path, *args, **kwargs):
        assert path != unsafe
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'open', guarded)
    assert board_json(tmp_path)['jobs'][0]['plan']['done'] == 0


def test_unmarked_ledger_lookup_never_treats_a_parent_as_a_workspace(tmp_path):
    _planned_job(tmp_path, done=0, plan='..')
    base = project(tmp_path) / '.superpowers' / 'sdd'
    base.mkdir(parents=True)
    (base.parent / 'progress.md').write_text('# SDD ledger — plan: ..\nTask 1: complete\n', encoding='utf-8')
    assert board_json(tmp_path)['jobs'][0]['plan']['done'] == 0


def test_ledger_header_plan_limit_in_utf8_bytes_caches_a_miss_without_fallback(tmp_path):
    plan = 'é' * 8189 + 'x/p.md'
    assert len(plan.encode('utf-8')) == sessions_progress.MARKER_BYTES
    valid = f'# SDD ledger — plan: {plan}\nTask 1: complete\n'
    _ledger(tmp_path, 'p', valid)
    root = project(tmp_path)
    assert sessions_progress.PlanProgress(root).done(plan, 0, 7, False) == 1

    matching = valid.replace(plan, 'docs/p.md')
    _ledger(tmp_path, 'marked', valid.replace(plan, plan + 'x'), marker='docs/p.md')
    _ledger(tmp_path, 'p', matching)
    progress = sessions_progress.PlanProgress(root)
    assert progress.done('docs/p.md', 0, 7, False) == 0
    assert progress.counts == {root / '.superpowers' / 'sdd' / 'marked': None}
    _ledger(tmp_path, 'marked', matching)
    assert progress.done('docs/p.md', 0, 7, False) == 0


def test_ledger_growth_after_metadata_check_discards_even_a_valid_prefix(tmp_path, monkeypatch):
    _planned_job(tmp_path, done=0)
    _ledger(tmp_path, 'p', '# SDD ledger — plan: docs/plans/p.md\nTask 1: complete\n')
    ledger = project(tmp_path) / '.superpowers' / 'sdd' / 'p' / 'progress.md'
    monkeypatch.setattr(sessions_progress, 'LEDGER_BYTES', ledger.stat().st_size)
    original_open = Path.open

    def growing(path, *args, **kwargs):
        if path == ledger:
            with original_open(path, 'ab') as handle:
                handle.write(b' ')
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'open', growing)
    assert board_json(tmp_path)['jobs'][0]['plan']['done'] == 0


def test_ledger_scan_counts_all_directory_entries_and_never_uses_a_partial_index(tmp_path, monkeypatch):
    _planned_job(tmp_path, done=0)
    monkeypatch.setattr(sessions_progress, 'LEDGER_ENTRIES', 1)
    _ledger(tmp_path, 'one', '# SDD ledger — plan: docs/plans/p.md\nTask 1: complete\n', marker='docs/plans/p.md')
    assert board_json(tmp_path)['jobs'][0]['plan']['done'] == 1
    (project(tmp_path) / '.superpowers' / 'sdd' / 'note.txt').touch()
    assert board_json(tmp_path)['jobs'][0]['plan']['done'] == 0


def test_a_handover_job_carries_its_text_and_sender_and_the_sessions_open_list_never_the_text(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns',
                                                           text='SECRET whole message')])
    data = board_json(tmp_path, sid=SID_C, pid=102)
    [job] = data['jobs']
    assert (job['origin'], job['from'], job['text']) == ('handover', 'ships', 'SECRET whole message')
    assert 'SECRET' not in json.dumps(data['sessions'])


def test_a_sessions_open_requests_are_its_open_handover_jobs(tmp_path):
    """J31: open (and queued) come from the jobs table since 1a; this pins it."""
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns'),
                                                   request(SID_C, 'terrain', job='a ridge')])
    data = board_json(tmp_path, sid=SID_C, pid=102)
    handovers = [job['title'] for job in data['jobs'] if job['owner']['id'] == SID_A and job['origin'] == 'handover']
    assert [entry['job'] for entry in session(data, 'guns')['open']] == handovers == ['fit the craft guns', 'a ridge']


def test_next_local_midnight_is_not_done_today_on_either_board(tmp_path):
    from test_board import board as text_board

    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Open one', **GUNS)
    end = sessions_board._tomorrow(NOW)
    with sessions._writing(project(tmp_path)) as conn:
        owner = store.key_of(conn, SID_A)
        for title, moment in [('Last second', end - timedelta(seconds=1)), ('Next day', end)]:
            number = store.new_job(conn, owner, title, 'build', sessions._stamp(NOW), 'session', current=False,
                                   text='description')
            store.close_job(conn, number, 'done', sessions._stamp(moment), 'session')
    jobs = {row['title']: row for row in board_json(tmp_path)['jobs']}
    assert jobs['Last second']['closedToday'] is True and jobs['Last second']['text'] == 'description'
    assert jobs['Next day']['closedToday'] is False and jobs['Next day']['text'] == ''
    assert '1 done today.' in text_board(tmp_path)


def test_jobs_hold_the_open_those_closed_today_and_the_last_50_closed(tmp_path):
    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Open one', **GUNS)
    start = NOW - timedelta(days=3)
    with sessions._writing(project(tmp_path)) as conn:
        key = store.key_of(conn, SID_A)
        for n in range(52):
            number = store.new_job(conn, key, f'old {n}', 'build', sessions._stamp(start), 'session', current=False,
                                   text=f'text {n}')
            store.close_job(conn, number, 'done', sessions._stamp(start + timedelta(minutes=n)), 'session')
        today = store.new_job(conn, key, 'Dropped today', 'plan', sessions._stamp(start), 'session', current=False,
                              text='kept')
        store.close_job(conn, today, 'dropped', sessions._stamp(NOW), 'session')
    jobs = {job['title']: job for job in board_json(tmp_path)['jobs']}
    assert jobs['Open one']['closedToday'] is False and jobs['Open one']['closedAt'] is None
    dropped = jobs['Dropped today']
    assert (dropped['closedToday'], dropped['closedHow'], dropped['stage']) == (True, 'dropped', 'plan')  # J36
    assert {title for title in jobs if title.startswith('old ')} == {f'old {n}' for n in range(3, 52)}
    assert jobs['old 51']['closedToday'] is False and jobs['old 51']['stage'] == 'done'
    assert (jobs['old 51']['text'], dropped['text']) == ('', 'kept')  # R42: no text closed before today


def test_a_job_whose_owner_the_board_does_not_list_is_named_by_its_id_start(tmp_path):
    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Mine', **GUNS)
    with sessions._writing(project(tmp_path)) as conn:
        store.new_job(conn, store.party(conn, SID_D, None), 'Left behind', 'spec', sessions._stamp(NOW), 'session',
                      current=True)
    jobs = {job['title']: job for job in board_json(tmp_path)['jobs']}
    assert jobs['Left behind']['owner'] == {'id': SID_D, 'name': SID_D[:8]}
    assert jobs['Left behind']['waiting'] is None


def test_a_project_with_no_jobs_carries_an_empty_list(tmp_path):
    crew(tmp_path)
    assert board_json(tmp_path)['jobs'] == []


def test_the_board_carries_the_context_size_a_session_compacts_at(tmp_path):
    """j382 (the user 2026-10-20): each column in the board's graph fills with the context used against the size a
    session compacts at, the top-level `autoCompactWindow` in the user's Claude Code settings; null when it is not
    set or not a positive whole number."""
    crew(tmp_path)
    assert board_json(tmp_path)['contextCap'] is None
    for value, cap in ((400000, 400000), ('400000', None), (0, None), (True, None), (2.5, None)):
        (tmp_path / 'settings.json').write_text(json.dumps({'autoCompactWindow': value}), encoding='utf-8')
        assert board_json(tmp_path)['contextCap'] == cap, value
    (tmp_path / 'settings.json').write_text('{not json', encoding='utf-8')
    assert board_json(tmp_path)['contextCap'] is None


def test_the_sessions_models_auto_window_beats_the_top_level_one(tmp_path):
    """j255: Sinter sets its window per alias; sessions run opus, so that entry wins; `auto` (Claude Code's own
    prompt writes it) reads as Claude Code's tuned window."""
    crew(tmp_path)
    for settings, cap in (({'modelSettings': {'opus': {'autoCompactWindow': 'auto'}}}, sessions_board.AUTO_WINDOW_TOKENS),
                          ({'autoCompactWindow': 200000, 'modelSettings': {'opus': {'autoCompactWindow': 300000}}}, 300000),
                          ({'autoCompactWindow': 200000, 'modelSettings': {'sonnet': {'autoCompactWindow': 'auto'}}}, 200000),
                          ({'modelSettings': {'opus': {'autoCompactWindow': 'big'}}}, None),
                          ({'modelSettings': ['opus']}, None)):
        (tmp_path / 'settings.json').write_text(json.dumps(settings), encoding='utf-8')
        assert board_json(tmp_path)['contextCap'] == cap, settings


def test_the_board_carries_how_long_a_cache_stays_warm(tmp_path):
    """j406: the graph's cold line scales each warm column by the time left against the whole warm window."""
    crew(tmp_path)
    assert board_json(tmp_path)['warmMinutes'] == sessions.WARM_MINUTES


def test_only_sinters_own_board_carries_what_was_raised(tmp_path, monkeypatch):
    crew(tmp_path)
    monkeypatch.setattr('sessions_raised._start_detached', lambda: True)
    assert board_json(tmp_path)['raised'] == []
    folder = project(tmp_path)
    (tmp_path / 'sinter').mkdir()
    (tmp_path / 'sinter' / 'installed.json').write_text(json.dumps({'sinter': str(folder)}), encoding='utf-8')
    (folder / 'issues').mkdir()
    (folder / 'issues' / 'one.md').write_text('# Fix the hook\nbody', encoding='utf-8')
    rows = board_json(tmp_path)['raised']
    assert [(row['where'], row['title']) for row in rows] == [('one.md', 'Fix the hook')]


def test_board_asks_carry_detail_at_pc_and_answered(tmp_path):
    crew(tmp_path)
    ask = {'id': 1, 'run': '', 'why': 'Which way?', 'at': '2026-10-06T20:00:00Z'}
    put_file(tmp_path, SID_A, 'Weapons.', asks=[{**ask, 'detail': 'A: x\nB: y', 'atPc': True}, {**ask, 'id': 2}],
             askLast=2)
    with sessions._writing(project(tmp_path)) as conn:
        store.put_answer(conn, SID_A, 2, 'B.', '2026-10-06T20:05:00Z', SID_C)
    rows = session(board_json(tmp_path), 'guns')['asks']
    assert [(row['detail'], row['atPc'], row['answered']) for row in rows] == [
        ('A: x\nB: y', True, False), ('', False, True)]
    assert 'answer' not in rows[1]  # the text stays in the store: the board only says it was answered


def _token_store(root, read=1000, output=10):
    """A token store with one week's row (NOW's day): what a scan left."""
    import sessions_tokens
    connection = sessions_tokens.open_store(root)
    try:
        connection.execute('INSERT INTO buckets (path, day, project, kind, model, effort, calls, uncached, '
                           'cache_write, cache_read, output, compactions, compaction_pre, version) '
                           'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                           ('demo/t.jsonl', '2026-10-06', 'demo', 'main', 'claude-opus-5-5', 'xhigh', 1, 0, 0, read,
                            output, 0, 0, sessions_tokens.DEFINITION_VERSION))
        connection.execute('INSERT INTO input_histogram VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                           ('demo/t.jsonl', '2026-10-06', 'demo', 'main', 'claude-opus-5-5', 'xhigh', 5, 1))
        connection.execute("INSERT OR REPLACE INTO meta VALUES ('last_update', ?)", (NOW.isoformat(),))
    finally:
        connection.close()


def test_board_carries_tokens_from_the_store_without_scanning(tmp_path, monkeypatch):
    """j743: `tokens` is the store's summary, read never scanned (the board tick must stay quick)."""
    import sessions_tokens
    crew(tmp_path)
    _token_store(tmp_path)

    def scan(*args, **kwargs):
        raise AssertionError('the board scanned')

    monkeypatch.setattr(sessions_tokens, 'update', scan)
    monkeypatch.setattr(sessions_tokens, 'list_transcripts', scan)
    tokens = board_json(tmp_path)['tokens']
    assert tokens['weeks'][0]['label'] == '2026-W41' and tokens['weeks'][0]['input'] == 1000
    assert tokens['weeks'][0]['ratio'] == 100.0 and tokens['scope'] == 'all'


def test_board_without_a_store_has_null_tokens_and_creates_no_file(tmp_path):
    crew(tmp_path)
    assert board_json(tmp_path)['tokens'] is None
    assert not (tmp_path / 'sinter' / 'tokens.db').exists()


def test_board_answers_while_an_update_holds_a_write_lock(tmp_path):
    """Review Focus: a scan writing the store must not fail or hold up the board; it shows the last committed numbers.
    In WAL a reader never waits, so this proves no exception and an answer within 2.5 s."""
    import time
    import sessions_tokens
    crew(tmp_path)
    _token_store(tmp_path)
    writer = sessions_tokens.open_store(tmp_path)
    try:
        writer.execute('BEGIN IMMEDIATE')
        writer.execute('UPDATE buckets SET cache_read = cache_read + 5000')
        started = time.monotonic()
        tokens = board_json(tmp_path)['tokens']
        assert time.monotonic() - started < 2.5
        assert tokens['weeks'][0]['input'] == 1000
    finally:
        writer.execute('ROLLBACK')
        writer.close()


def _tests_record(tmp, key='a1b2c3', **changes):
    """A testing.py status.json (plan Shared interfaces) under SINTER_TESTS_DIR/<key>/, for the project in `tmp`."""
    status = {'version': 1, 'root': project(tmp).resolve().as_posix(), 'updated': '2026-10-06T11:00:00Z',
              'budget_minutes': 5,
              'last_full': {'time': '2026-10-06T10:50:00Z', 'seconds': 251, 'passed': False, 'head': 'abc1234'},
              'checked': None, 'targets': {},
              'flags': {'over_budget': ['full'], 'slower': ['sessions'], 'fell_back': 2,
                        'fell_back_top': ['skill/x.py'], 'check_due': True}}
    status.update(changes)
    folder = Path(os.environ['SINTER_TESTS_DIR']) / key
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'status.json').write_text(json.dumps(status), encoding='utf-8')


def test_board_tests_status_present(tmp_path):
    """D7: the caller's project's status.json, camelCase; minutes = seconds / 60 to 0.1."""
    crew(tmp_path)
    _tests_record(tmp_path, key='other', root='/elsewhere/project')
    _tests_record(tmp_path)
    tests = board_json(tmp_path)['tests']
    assert tests == {'root': project(tmp_path).resolve().as_posix(), 'updated': '2026-10-06T11:00:00Z',
                     'budgetMinutes': 5, 'lastFull': {'at': '2026-10-06T10:50:00Z', 'minutes': 4.2, 'passed': False},
                     'checked': None,
                     'flags': {'overBudget': ['full'], 'slower': ['sessions'], 'fellBack': 2,
                               'fellBackTop': ['skill/x.py'], 'checkDue': True}}


def test_board_tests_status_with_no_full_run_or_budget(tmp_path):
    crew(tmp_path)
    _tests_record(tmp_path, last_full=None, budget_minutes=None, checked='2026-10-01T09:00:00Z')
    tests = board_json(tmp_path)['tests']
    assert tests['lastFull'] is None and tests['budgetMinutes'] is None and tests['checked'] == '2026-10-01T09:00:00Z'


def test_board_tests_status_absent(tmp_path):
    """None with no record, and with only another project's."""
    crew(tmp_path)
    assert board_json(tmp_path)['tests'] is None
    _tests_record(tmp_path, key='other', root='/elsewhere/project')
    assert board_json(tmp_path)['tests'] is None


def test_board_tests_status_corrupt_is_none(tmp_path):
    """Bad JSON or a missing key: skipped (None with no other), and the board still answers."""
    crew(tmp_path)
    folder = Path(os.environ['SINTER_TESTS_DIR']) / 'broken'
    folder.mkdir(parents=True)
    (folder / 'status.json').write_text('{"root": ', encoding='utf-8')
    assert board_json(tmp_path)['tests'] is None
    _tests_record(tmp_path, flags={'over_budget': []})
    assert board_json(tmp_path)['tests'] is None
    _tests_record(tmp_path, key='ours')
    assert board_json(tmp_path)['tests']['flags']['checkDue'] is True  # the broken ones never hide a good one


def test_board_tests_status_non_finite_is_skipped(tmp_path):
    """NaN or Infinity in a hand-edited status.json would make the board's JSON invalid for JSON.parse: skipped."""
    crew(tmp_path)
    _tests_record(tmp_path, budget_minutes=float('nan'))
    assert board_json(tmp_path)['tests'] is None
    _tests_record(tmp_path, last_full={'time': '2026-10-06T10:50:00Z', 'seconds': float('inf'), 'passed': True})
    assert board_json(tmp_path)['tests'] is None


def test_board_tests_status_boolean_is_not_a_duration(tmp_path):
    """An invalid record must not hide the next valid record for the same project."""
    _tests_record(tmp_path, key='first', last_full={'time': '2026-10-06T10:50:00Z', 'seconds': True, 'passed': True})
    _tests_record(tmp_path, key='second')
    assert sessions_board._tests_status(tmp_path, project(tmp_path))['lastFull']['minutes'] == 4.2


def test_board_parts_keep_the_board_facade(tmp_path, monkeypatch):
    from helpers import patch_all

    for name in ('BOARD_STAGES', '_board_job_rows', '_board_jobs_lines', '_publishable_job', '_board_jobs',
                 'StuckWork', '_stuck_work', '_board_state', '_here_line', '_tests_view', '_strings'):
        assert getattr(sessions, name) is getattr(sessions_board, name)
    _tests_record(tmp_path)
    patch_all(monkeypatch, '_strings', lambda _: ['sentinel'])
    flags = sessions_board._tests_status(tmp_path, project(tmp_path))['flags']
    assert flags['overBudget'] == ['sentinel']
    monkeypatch.setattr(sessions_board, '_tests_view', lambda _: {'updated': 'stub'})
    assert sessions._tests_status(tmp_path, project(tmp_path)) == {'updated': 'stub'}


def test_board_jobs_keep_direct_call_and_patch_points(tmp_path, monkeypatch):
    from helpers import patch_all
    from test_board import board

    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Paint rail', **GUNS)
    patch_all(monkeypatch, '_publishable_job', lambda row: False)
    assert board_json(tmp_path)['jobs'] == []
    monkeypatch.setattr(sessions_board, '_board_jobs_lines', lambda *args: ['Jobs: replacement'])
    assert 'Jobs: replacement' in board(tmp_path)


def test_board_tests_status_matches_a_non_canonical_root(tmp_path):
    """The record's root and the caller's project compare after realpath and normcase: a `sub/..` detour (and, on
    Windows, other letter case) still matches."""
    crew(tmp_path)
    odd = str(project(tmp_path).resolve() / 'sub' / '..')
    _tests_record(tmp_path, root=odd.upper() if os.name == 'nt' else odd)
    assert board_json(tmp_path)['tests'] is not None


def test_board_roadmap_at_null_then_stamp(tmp_path):
    crew(tmp_path)
    before = board_json(tmp_path)
    assert before['roadmapAt'] is None
    data_file = Path(before['project']) / '.claude' / 'session-roles' / 'roadmap' / 'roadmap-data.js'
    data_file.parent.mkdir(parents=True)
    data_file.write_text('window.__ROADMAP__ = {}', encoding='utf-8')
    moment = (NOW - timedelta(minutes=5)).timestamp()
    os.utime(data_file, (moment, moment))
    assert board_json(tmp_path)['roadmapAt'] == sessions._stamp(NOW - timedelta(minutes=5))


# -- j161: work and ready counts, open me, can close, the graph's closed bars (spec 2026-11-23 Part 1) ----------------

SID_E = '9b1c2d3e-4f50-4a6b-8c7d-0e1f2a3b4c5d'
NEXT_AT = '2026-10-06T19:00:00Z'


def next_status(*lines):
    return {'doing': '', 'next': list(lines), 'stuck': '', 'at': NEXT_AT}


def own_job(root, sid, job_title, stage='build', after=(), at=NEXT_AT):
    """An open job of the session's own, at `stage`, made at `at`; `after`: the open jobs it is held after."""
    with sessions._writing(project(root)) as conn:
        number = store.new_job(conn, store.key_of(conn, sid), job_title, stage, at, 'command', False)
        if after:
            store.set_after(conn, number, after)
    return number


def closed_session(root, sid=SID_D, name='UI', old=False, **fields):
    """A registered session that is not running, its transcript kept (quiet over two weeks with `old`)."""
    path = write_transcript(root, sid, jsonl(title(sid, name)))
    if old:
        moment = (NOW - timedelta(days=30)).timestamp()
        os.utime(path, (moment, moment))
    put_file(root, sid, f'{name}.', **fields)


def bar(data, sid):
    return next((item for item in data['closedBars'] if item['id'] == sid), None)


def closed_entry(data, sid):
    return next((item for item in data['notRunning'] if item['id'] == sid), None)


def test_work_counts_each_job_once(tmp_path):
    # spec Shared definitions [I1]: queued and backlog work are rows of jobs, counted once: 1 queued + 1 backlog + 1 own
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, queueLast=4,
                     queue={SID_D: {'name': 'UI', 'items': [{'id': 4, 'job': 'Settings tab', 'text': '',
                                                              'queued': NEXT_AT}]}})
    closed_session(tmp_path, backlog=[request(SID_B, 'ships', job='an icon')], status=next_status('panel'))
    ui = closed_entry(board_json(tmp_path, sid=SID_C, pid=102), SID_D)
    assert (ui['work'], ui['ready'], ui['openMe']) == (3, 3, True)


def test_own_jobs_only_closed_is_dormant(tmp_path):
    # [I2]: a closed session quiet over two weeks holding only its own jobs is dormant, not old
    crew(tmp_path)
    closed_session(tmp_path, old=True)
    own_job(tmp_path, SID_D, 'the panel')
    listed = sessions.build_directory(tmp_path, me(tmp_path), NOW, lambda p, s: State.RUNNING)
    assert [entry.session_id for entry in listed.dormant] == [SID_D] and listed.old == []


def test_former_conversation_counts_under_running(tmp_path):
    # Review Focus 1: a former conversation of a running session: its jobs count once, under the running one
    crew(tmp_path)
    put_file(tmp_path, SID_D, 'Guns before a clear.', name='guns')
    own_job(tmp_path, SID_D, 'the recoil')
    put_file(tmp_path, SID_A, 'Guns.', formerIds=[SID_D])
    own_job(tmp_path, SID_A, 'the spread')
    data = board_json(tmp_path, sid=SID_C, pid=102)
    guns = session(data, 'guns')
    assert (guns['work'], guns['ready']) == (2, 2)
    assert closed_entry(data, SID_D) is None and not (bar(data, SID_D) or {}).get('openMe')


def test_open_me_line(tmp_path):
    crew(tmp_path)
    closed_session(tmp_path, status=next_status('panel', 'icons'))
    ui = closed_entry(board_json(tmp_path), SID_D)
    assert (ui['openMe'], ui['work'], ui['ready']) == (True, 2, 2)


def test_held_only_is_quiet_in_json(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Guns.')
    first = own_job(tmp_path, SID_A, 'the recoil')
    closed_session(tmp_path)
    own_job(tmp_path, SID_D, 'the panel', after=[first])
    own_job(tmp_path, SID_D, 'the icons', after=[first])
    ui = closed_entry(board_json(tmp_path), SID_D)
    assert (ui['openMe'], ui['work'], ui['ready']) == (False, 2, 0)


def test_closed_without_work_dropped_from_json(tmp_path):
    crew(tmp_path)
    closed_session(tmp_path, status={'doing': 'the panel', 'next': [], 'stuck': '', 'at': NEXT_AT})
    data = board_json(tmp_path)
    assert closed_entry(data, SID_D) is None
    assert bar(data, SID_D) == {'id': SID_D, 'name': 'UI', 'space': None, 'work': 0, 'ready': 0, 'toTriage': 0,
                                'openMe': False,
                                'triage': False, 'notesUnread': 0}


def test_closed_bars_hold_dormant_and_old_never_a_same_name_one_holding_nothing(tmp_path):
    # M7: closedBars = every registered closed session (dormant + old); the :345 dedupe stays out
    crew(tmp_path)
    closed_session(tmp_path, status=next_status('panel'))
    closed_session(tmp_path, sid=SID_E, name='Audio', old=True)
    put_file(tmp_path, '0d1e2f3a-4b5c-4d6e-8f70-8192a3b4c5d6', 'Guns again.', name='guns')  # same name, nothing held
    data = board_json(tmp_path)
    assert sorted(item['id'] for item in data['closedBars']) == sorted([SID_D, SID_E])
    assert bar(data, SID_D)['openMe'] is True and bar(data, SID_E)['work'] == 0


def test_running_rows_carry_work_ready_and_can_close(tmp_path):
    # M7: `ready` on running rows; can close needs work 0 and idle CLOSE_IDLE_MINUTES
    idle_since = NOW_MS - (sessions.CLOSE_IDLE_MINUTES + 5) * 60_000
    for pid, sid, name in ((100, SID_A, 'guns'), (101, SID_B, 'ships')):
        write_record(tmp_path, pid, sid, statusUpdatedAt=idle_since)
        write_transcript(tmp_path, sid, jsonl(title(sid, name)))
    put_file(tmp_path, SID_A, 'Guns.', status=next_status('recoil'))
    own_job(tmp_path, SID_A, 'the spread', stage='spec')  # UNBUILT: work, never ready
    data = board_json(tmp_path, sid=SID_B, pid=101)
    guns, ships = session(data, 'guns'), session(data, 'ships')
    assert (guns['work'], guns['ready'], guns['canClose']) == (2, 1, False)
    assert (ships['work'], ships['ready'], ships['canClose']) == (0, 0, True)


# -- j161 fix round (review .superpowers/j161-1a-review.md) ----------------------------------------------------------

def test_closed_bars_skip_a_running_sessions_former_id_under_another_name(tmp_path):
    # M1/M2: a former conversation renamed after its /clear is no bar of its own: it counts under the running one
    crew(tmp_path)
    closed_session(tmp_path, name='old guns', status=next_status('the recoil'))
    put_file(tmp_path, SID_A, 'Guns.', formerIds=[SID_D])
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert bar(data, SID_D) is None and closed_entry(data, SID_D) is None
    assert session(data, 'guns')['work'] == 1


def _whole_session_hold(tmp_path, **fields):
    crew(tmp_path)
    closed_session(tmp_path, **{'status': next_status('panel'), **fields})  # one next job, and the hold
    return closed_entry(board_json(tmp_path), SID_D)


@pytest.mark.parametrize('fields', [
    {'status': {**next_status('panel'), 'stuck': 'which icon set?', 'stuckOn': 'user'}},
    {'asks': [{'id': 1, 'run': '', 'why': 'Which icons?', 'at': '2026-10-06T19:50:00Z', 'turn': True}], 'askLast': 1},
    {'asks': [{'id': 1, 'run': '', 'why': 'Which icons?', 'at': '2026-10-06T19:50:00Z'}], 'askLast': 1},
    {'waiting': wait_on(SID_A, 'guns')},
], ids=['stuck on the user', 'turn ask', 'ask naming no job', 'waits on a session'])
def test_a_whole_session_hold_makes_a_closed_session_ready_0_never_open_me(tmp_path, fields):
    # I1 + R14: every hold _ready keeps holds here too: reopening cannot help while it waits
    ui = _whole_session_hold(tmp_path, **fields)
    assert (ui['work'], ui['ready'], ui['openMe']) == (1, 0, False)


def test_a_closed_coordinator_carries_its_flag(tmp_path):
    # M3: the views leave a closed coordinator out of Needs you
    crew(tmp_path)
    coordinated(tmp_path)
    closed_session(tmp_path, status=next_status('the day'))
    closed_session(tmp_path, sid=SID_E, name='Audio', status=next_status('mix'))
    coordinator_file(tmp_path, SID_D, 999, START + 999)
    data = board_json(tmp_path)
    assert closed_entry(data, SID_D)['coordinator'] is True and bar(data, SID_D)['coordinator'] is True
    assert 'coordinator' not in closed_entry(data, SID_E) and 'coordinator' not in bar(data, SID_E)
