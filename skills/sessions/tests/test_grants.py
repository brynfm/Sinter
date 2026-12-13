"""Tests for `grants` (j55 D5): the standing grants, the parks and the recent take-backs, read-only."""
import sessions
from sessions_when import when_text  # j478 F4: a park or pause stamp's date when not today
from helpers import (DECISION_HEADER, NOW, cli, SID_A, SID_B, SID_C, START, alive, coordinated, coordinator_file, crew,
                     decision_note, me, project, read_coordinator, refuse_database, triaged)

DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
GRANT = {'name': 'guns', 'count': 3, 'tasks': 'j1, j2', 'granted': '2026-10-06T19:30:00Z', 'pid': 100,
         'procStart': str(START + 100)}


def grants(root):
    return sessions.run_grants(root, me(root, sid=SID_C, pid=102), NOW, state_of=alive)


def test_grants_lists_grants_parks_and_recent_take_backs(tmp_path, capsys):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(
        tmp_path, SID_C, 102, START + 102, day=DAY, grants={SID_A: GRANT},
        plan=[{'id': 'p1', 'name': 'guns', 'sessionId': SID_A, 'state': 'granted', 'tasks': 'j1, j2'},
              {'id': 'p2', 'name': 'ships', 'sessionId': SID_B, 'state': 'pending', 'tasks': 'j3'}],
        parks={SID_B: {'by': 'coordinator', 'since': '2026-10-06T19:40:00Z', 'until': '2026-10-06T22:00:00Z',
                       'reason': 'waits for review'}},
        released={SID_B: '2026-10-06T19:55:00Z', SID_C: '2026-10-06T19:49:00Z'})  # SID_C: 11 min ago, left out
    before = read_coordinator(tmp_path)
    assert grants(tmp_path) == 0
    clock = sessions._clock
    assert capsys.readouterr().out.splitlines() == [
        f'guns: 3 of 3 left (j1, j2), granted {clock("2026-10-06T19:30:00Z")}, plan p1',
        f'parked: ships: by coordinator since {when_text("2026-10-06T19:40:00Z", NOW)}, until '
        f'{when_text("2026-10-06T22:00:00Z", NOW)}: '
        'waits for review',
        f'taken back: ships at {clock("2026-10-06T19:55:00Z")}']
    assert read_coordinator(tmp_path) == before  # read-only


def test_grants_without_a_plan_item_names_none(tmp_path, capsys):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={SID_A: GRANT})
    assert grants(tmp_path) == 0
    assert capsys.readouterr().out == f'guns: 3 of 3 left (j1, j2), granted {sessions._clock(GRANT["granted"])}\n'


def test_grants_with_nothing_says_so(tmp_path, capsys):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY)
    assert grants(tmp_path) == 0
    assert capsys.readouterr().out == 'No grants, parks or recent take-backs.\n'


def test_grants_runs_with_the_database_refused_for_writes(tmp_path, capsys, monkeypatch):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={SID_A: GRANT})
    refuse_database(monkeypatch)
    capsys.readouterr()
    assert cli(tmp_path, 'grants', **me(tmp_path, sid=SID_C, pid=102)) == 0  # through main: the write scope is real
    assert capsys.readouterr().out.startswith('guns: ')


def test_grants_names_a_plan_item_only_when_its_tasks_match_exactly(tmp_path, capsys):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(
        tmp_path, SID_C, 102, START + 102, day=DAY, grants={SID_A: GRANT},
        plan=[{'id': 'p1', 'name': 'guns', 'sessionId': SID_A, 'state': 'granted', 'tasks': 'j5'},
              {'id': 'p2', 'name': 'guns', 'sessionId': SID_A, 'state': 'granted', 'tasks': 'j6'}])
    assert grants(tmp_path) == 0
    assert capsys.readouterr().out == f'guns: 3 of 3 left (j1, j2), granted {sessions._clock(GRANT["granted"])}' + chr(10)
    coordinator_file(
        tmp_path, SID_C, 102, START + 102, day=DAY, grants={SID_A: GRANT},
        plan=[{'id': 'p1', 'name': 'guns', 'sessionId': SID_A, 'state': 'granted', 'tasks': 'j5'},
              {'id': 'p2', 'name': 'guns', 'sessionId': SID_A, 'state': 'granted', 'tasks': 'j1, j2'}])
    assert grants(tmp_path) == 0
    assert capsys.readouterr().out.endswith(', plan p2' + chr(10))


def test_a_grant_whose_session_is_not_running_shows_no_left_count(tmp_path, capsys):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={SID_A: GRANT})
    assert sessions.run_grants(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW,
                               state_of=lambda pid, start: sessions.State.GONE if pid == 100 else sessions.State.RUNNING) == 0
    assert capsys.readouterr().out == (f'guns: grant of 3 (j1, j2), granted {sessions._clock(GRANT["granted"])}; '
                                       'not running' + chr(10))


def test_grant_prints_the_decisions_for_its_tasks(tmp_path, capsys):  # j194 D4: job titles by handle, then the text
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, triage=triaged())  # j478 T: no first-task line
    path = decision_note(project(tmp_path))
    terrain = me(tmp_path, sid=SID_C, pid=102)
    assert sessions.run_queue(tmp_path, terrain, NOW, 'guns', job='Redraw the logo', state_of=alive, work=True) == 0
    capsys.readouterr()
    assert sessions.run_grant(tmp_path, terrain, NOW, 'guns', 1, 'j1', state_of=alive) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[:2] == ['guns is cleared for its next task: j1. Send it the handover now.', DECISION_HEADER]
    assert len(out) == 3 and out[2].startswith(f'{path} -- ')
    assert sessions.run_grant(tmp_path, terrain, NOW, 'guns', 2, 'j9, the fox mark', state_of=alive) == 0
    assert capsys.readouterr().out.splitlines()[1:2] == [DECISION_HEADER]  # j9 names no job: the rest still looks up
    assert sessions.run_grant(tmp_path, terrain, NOW, 'guns', 0, None, state_of=alive) == 0  # a take-back: none
    assert DECISION_HEADER not in capsys.readouterr().out
