"""Tests for `grants` (j55 D5): the standing grants, the parks and the recent take-backs, read-only."""
import sessions
from helpers import NOW, SID_A, SID_B, SID_C, START, alive, coordinated, coordinator_file, crew, me, read_coordinator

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
        f'parked: ships: by coordinator since {clock("2026-10-06T19:40:00Z")}, until {clock("2026-10-06T22:00:00Z")}: '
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
