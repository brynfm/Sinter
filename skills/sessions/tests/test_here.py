"""`here`: a session's own line, for the coordinator mod's status line above its chat box (Robin 2026-10-15)."""
import json
from datetime import datetime, timezone

import board_contract
import sessions
from sessions_when import when_text
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, cli, coordinated, coordinator_file, crew, me,
                     project, put_file, write_record)

JOB = {'id': 51, 'stage': 'build', 'plan_file': 'docs/plan.md', 'plan_done': 3, 'plan_total': 7}
DAY_ID = '2026-10-06T19:12:00Z'


def status(doing='', stuck='', on=''):
    return sessions.Status(doing=doing, next=(), stuck=stuck, at='2026-10-06T19:00:00Z', stuck_on=on)


def test_a_working_session_shows_its_job_clearance_and_next():
    assert sessions._here_line(JOB, (2, 3), (54, 60, 61), status('Task 4'), now=NOW) == (
        'j51 build 3/7 · cleared 2 of 3 · next j54 +2')
    assert sessions._here_line({**JOB, 'plan_file': None}, None, (54,), status(), now=NOW) == 'j51 build · next j54'


def test_with_no_current_job_it_shows_what_it_is_doing_or_says_so():
    assert sessions._here_line(None, None, (), status('Reading the board'), now=NOW) == 'Reading the board'
    assert sessions._here_line(None, None, (), None, now=NOW) == 'no current task'
    assert sessions._here_line(None, None, (7,), status('x' * 60), now=NOW) == 'x' * 37 + '... · next j7'


def test_a_question_for_the_user_is_the_whole_line():
    assert sessions._here_line(JOB, (2, 3), (54,), status(stuck='Which hull?', on='user'), now=NOW) == (
        'waiting on you: Which hull?')
    assert len(sessions._here_line(JOB, None, (), status(stuck='q' * 300, on='user'), now=NOW)) == (
        sessions.BOARD_LINE_MAX)


def test_a_wait_on_a_session_or_a_block_comes_last():
    assert sessions._here_line(JOB, None, (), status(stuck='ships to land the hull', on=SID_B), now=NOW) == (
        'j51 build 3/7 · waits: ships to land the hull')
    assert sessions._here_line(JOB, None, (), status(stuck='the tree does not build', on='blocked'), now=NOW) == (
        'j51 build 3/7 · blocked: the tree does not build')


def test_the_coordinators_line_is_its_day_done_and_running_of_the_total():
    assert sessions._coordinator_here_line(True, 12, 8, 3, 2) == 'coordinator · 2 waiting on you · 8 done, 3 running of 12'
    assert sessions._coordinator_here_line(True, None, 8, 3, 0) == 'coordinator · 8 done, 3 running, unlimited'
    assert sessions._coordinator_here_line(False, 12, 0, 0, 1) == 'coordinator · 1 waiting on you · no day open'


def test_outside_a_set_up_project_it_says_nothing(tmp_path, capsys):
    assert cli(tmp_path, 'here', **me(tmp_path)) == 0
    assert capsys.readouterr().out == ''


def test_a_session_with_a_current_job_and_a_next_list(tmp_path, capsys):
    crew(tmp_path)
    sessions.run_status(tmp_path, me(tmp_path), NOW, None, ['Fit the gun', 'Paint it', 'Test it'], None, None,
                        state_of=alive)
    cli(tmp_path, 'go', '--entry', 'j2', **me(tmp_path))  # no coordinator: j2 current
    capsys.readouterr()
    assert sessions.run_here(tmp_path, me(tmp_path), NOW, state_of=alive) == 0
    assert capsys.readouterr().out == 'j2 intake · next j1 +1\n'


def paced(root):
    """As the board's day test: guns busy with a grant of 3 and one start under it; terrain (102) the coordinator."""
    crew(root, statuses=('busy', 'idle', 'idle'))
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102,
                     day={'id': DAY_ID, 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': 20},
                     grants={SID_A: {'name': 'guns', 'count': 3, 'tasks': 'attachments tasks 5-7',
                                     'granted': '2026-10-06T19:30:00Z', 'pid': 100, 'procStart': str(START + 100)}})
    put_file(root, SID_A, 'Weapons.', status={'doing': 'attachments task 5', 'next': ['task 6'], 'stuck': '',
                                              'at': '2026-10-06T19:48:00Z'},
             starts=[{'day': DAY_ID, 'task': 'attachments task 5', 'at': '2026-10-06T19:31:00Z', 'by': 'grant',
                      'grant': '2026-10-06T19:30:00Z'}])
    put_file(root, SID_B, 'Craft.', status={'doing': '', 'next': [], 'stuck': 'Which hull?', 'stuckOn': 'user',
                                            'at': '2026-10-06T19:40:00Z'},
             starts=[{'day': DAY_ID, 'task': 'hull spec', 'at': '2026-10-06T19:20:00Z', 'by': 'wait'}])


def test_a_cleared_session_shows_what_is_left_of_its_grant(tmp_path, capsys):
    paced(tmp_path)
    assert sessions.run_here(tmp_path, me(tmp_path), NOW, state_of=alive) == 0
    assert capsys.readouterr().out == 'attachments task 5 · cleared 2 of 3 · next j1\n'


def test_the_coordinators_own_tab_counts_the_days_tasks_done_and_running(tmp_path, capsys):
    # guns works on its start (running); ships' start is over and it waits on the user (done, waiting on you).
    paced(tmp_path)
    assert sessions.run_here(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, state_of=alive) == 0
    assert capsys.readouterr().out == 'coordinator · 1 waiting on you · 1 done, 1 running of 20\n'


# -- here --json: the session pane beside the chat (j116) ------------------------------------------------------------

def here_json(root, capsys, **who):
    capsys.readouterr()
    assert sessions.run_here(root, me(root, **who), NOW, state_of=alive, as_json=True) == 0
    return json.loads(capsys.readouterr().out)


def matches_the_mods_here_type(found):
    return board_contract.problems(found, ('ref', 'Here'), board_contract.board_types()) == []


def test_here_json_is_this_sessions_part_of_the_board_with_its_own_jobs_alone(tmp_path, capsys):
    crew(tmp_path)
    sessions.run_status(tmp_path, me(tmp_path), NOW, None, ['Fit the gun', 'Paint it'], None, None, state_of=alive)
    cli(tmp_path, 'go', '--entry', 'j2', **me(tmp_path))
    cli(tmp_path, 'job', 'new', 'Hull', CLAUDE_CODE_SESSION_ID=SID_B, CLAUDE_PID='101')  # ships' job: not guns'
    found = here_json(tmp_path, capsys)
    assert found['line'] == 'j2 intake · next j1'
    assert (found['name'], found['isCoordinator'], found['session']['id'], found['coordinator']) == (
        'guns', False, SID_A, None)
    assert sorted((job['handle'], job['current']) for job in found['jobs']) == [('j1', False), ('j2', True)]
    assert found['jobs'][0]['history']  # each job with its stages, for the pane's history line
    assert matches_the_mods_here_type(found)


def test_here_json_for_the_coordinator_carries_its_own_part_and_the_day(tmp_path, capsys):
    paced(tmp_path)
    found = here_json(tmp_path, capsys, sid=SID_C, pid=102)
    assert found['line'] == 'coordinator · 1 waiting on you · 1 done, 1 running of 20'
    assert (found['isCoordinator'], found['session'], found['coordinator']['id']) == (True, None, SID_C)
    assert found['day']['total'] == 20
    assert matches_the_mods_here_type(found)


def test_here_json_carries_the_boards_pids_for_the_panes_timed_read(tmp_path, capsys):
    # The mod skips the open pane's timed read while only other projects' `<pid>.json` files changed.
    crew(tmp_path)
    write_record(tmp_path, 104, SID_D, cwd=str(project(tmp_path, 'Other')))
    found = here_json(tmp_path, capsys)
    assert found['pids'] == [100, 101, 102] and matches_the_mods_here_type(found)


def test_here_shows_own_park(tmp_path, capsys):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, parks={SID_A: {
        'by': 'coordinator', 'since': '2026-10-06T19:30:00Z', 'until': '2026-10-06T22:00:00Z', 'reason': 'review'}})
    put_file(tmp_path, SID_A, 'Weapons.', status={'doing': 'Reading the board', 'next': [], 'stuck': '',
                                                  'at': '2026-10-06T19:48:00Z'})
    assert sessions.run_here(tmp_path, me(tmp_path), NOW, state_of=alive) == 0
    until = when_text('2026-10-06T22:00:00Z', NOW)  # past local midnight in a zone east of UTC: dated (j478 F4)
    assert capsys.readouterr().out == f'parked until {until}: review · Reading the board\n'
    found = here_json(tmp_path, capsys)
    assert found['session']['park']['reason'] == 'review' and matches_the_mods_here_type(found)
    assert sessions._here_line(None, None, (), None, sessions.Park('self', NOW, None, 'usage'), now=NOW) == (
        'parked: usage · no current task')


def test_here_json_outside_a_set_up_project_is_null(tmp_path, capsys):
    assert cli(tmp_path, 'here', '--json', **me(tmp_path)) == 0
    assert capsys.readouterr().out == 'null\n'


def test_here_shows_a_park_ending_another_day_with_its_date(tmp_path, capsys):
    """Task 13 review m1 (j478 F4): the here line's park end, not today, carries its date."""
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, parks={SID_A: {
        'by': 'coordinator', 'since': '2026-10-06T19:30:00Z', 'until': '2026-10-08T12:00:00Z', 'reason': 'review'}})
    put_file(tmp_path, SID_A, 'Weapons.', status={'doing': 'Reading the board', 'next': [], 'stuck': '',
                                                  'at': '2026-10-06T19:48:00Z'})
    assert sessions.run_here(tmp_path, me(tmp_path), NOW, state_of=alive) == 0
    until = datetime(2026, 10, 8, 12, 0, tzinfo=timezone.utc).astimezone().strftime('%Y-%m-%d %H:%M')
    assert capsys.readouterr().out == f'parked until {until}: review · Reading the board\n'
