"""Tests for `status`: what a session is doing, its next tasks and what it is stuck on, for the coordinator."""
import shutil

import pytest

import sessions
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, cli, coordinated, coordinator_file, crew, me,
                     no_record, project, put_file, read_file, refuse_database, write_record)

STATUS = {'doing': 'attachments plan, task 5', 'next': ['task 6 [delivers]', 'task 7'], 'stuck': '',
          'at': '2026-10-08T21:30:00Z'}
LATER = 5 * sessions.FILETIME_PER_SECOND


def status(root, doing=None, upcoming=None, stuck=None, on=None, env=None):
    return sessions.run_status(root, env or me(root), NOW, doing, upcoming, stuck, on, state_of=alive)


def test_status_replaces_the_fields_given_and_keeps_the_rest(tmp_path, capsys):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status=STATUS)
    assert status(tmp_path, doing='attachments plan, task 6') == 0
    assert read_file(tmp_path)['status'] == {'doing': 'attachments plan, task 6',
                                             'next': ['task 6 [delivers]', 'task 7'], 'stuck': '',
                                             'at': '2026-10-06T20:00:00Z'}
    assert capsys.readouterr().out == 'Status saved.\n'


def test_an_empty_value_clears_its_field_and_every_line_is_one_line(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status={**STATUS, 'stuck': 'the gates'})
    status(tmp_path, upcoming=[''], stuck='', doing='  waiting\nfor the\tbuild ')
    assert read_file(tmp_path)['status'] == {'doing': 'waiting for the build', 'next': [], 'stuck': '',
                                             'at': '2026-10-06T20:00:00Z'}


def test_a_session_with_no_file_yet_gets_one_holding_only_its_status(tmp_path):
    crew(tmp_path)
    status(tmp_path, upcoming=['task 1'])
    data = read_file(tmp_path)
    assert (data['note'], data['backlog'], data['status']['next']) == (None, [], ['task 1'])


@pytest.mark.parametrize('kwargs, refusal', [
    ({}, 'status needs --doing, --next, --stuck or --job-done'),
    ({'upcoming': ['a', 'b', 'c', 'd', 'e', 'f']}, 'At most 5 --next'),
    ({'doing': 'x' * 201}, '--doing must be one line of at most 200 characters; this one is 201'),
    ({'stuck': 'waiting on acme-57', 'on': 'user'}, 'This one mentions acme-57'),
    ({'stuck': 'which map?'}, '--stuck needs --on'),
    ({'stuck': 'which map?', 'on': ' '}, '--stuck needs --on'),
    ({'doing': 'x', 'on': 'user'}, '--on goes with a --stuck line'),
    ({'stuck': '', 'on': 'user'}, '--on goes with a --stuck line'),
    ({'stuck': 'x', 'on': 'guns'}, 'cannot be stuck on itself'),
    ({'stuck': 'x', 'on': 'nobody'}, 'No session in this project is called nobody'),
])
def test_status_refuses_what_the_board_cannot_carry(tmp_path, kwargs, refusal):
    crew(tmp_path)
    with pytest.raises(sessions.Refusal, match=refusal):
        status(tmp_path, **kwargs)
    assert no_record(tmp_path)


def test_status_refuses_outside_a_session_or_in_a_project_not_set_up(tmp_path, monkeypatch):
    crew(tmp_path)
    with pytest.raises(sessions.Refusal, match='inside a Claude Code session'):
        status(tmp_path, doing='x', env={'CLAUDE_CONFIG_DIR': str(tmp_path)})
    monkeypatch.chdir(project(tmp_path, 'Input', set_up=False))
    with pytest.raises(sessions.Refusal, match='not set up'):
        status(tmp_path, doing='x', env={'CLAUDE_CONFIG_DIR': str(tmp_path), 'CLAUDE_CODE_SESSION_ID': SID_B})


def test_a_status_the_busy_database_refuses_changes_nothing(tmp_path, monkeypatch):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status=STATUS)
    refuse_database(monkeypatch)
    with pytest.raises(store.StoreBusy):
        status(tmp_path, doing='task 6')
    assert read_file(tmp_path)['status'] == STATUS


def test_status_gives_the_coordinators_pipe_and_says_nothing_of_a_name_another_project_shares(tmp_path, capsys):
    # j642 (the user, 2026-10-24): a Done goes to the coordinator this line names; by name it could reach another
    # project's session of that name, so the line gives the pipe. Names may repeat across projects: no warning.
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    write_record(tmp_path, 102, SID_C, messagingSocketPath=r'\\.\pipe\claude-terrain')
    other = tmp_path / 'data-app'
    other.mkdir()
    write_record(tmp_path, 103, SID_D, name='acme-64', cwd=str(other))  # guns' derived name, elsewhere
    status(tmp_path, doing='task 5')
    assert capsys.readouterr().out == (
        r'Status saved. The coordinator here is terrain (send to uds:\\.\pipe\claude-terrain).' + '\n')


def test_status_names_the_coordinator_and_says_when_it_is_not_running(tmp_path, capsys):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    status(tmp_path, doing='task 5')
    assert capsys.readouterr().out == 'Status saved. The coordinator here is terrain.\n'
    write_record(tmp_path, 102, SID_D)  # terrain closed; pid 102 now runs another conversation
    coordinator_file(tmp_path, SID_C, 102, START + 102 + LATER)
    status(tmp_path, doing='task 6')
    assert capsys.readouterr().out == 'Status saved. The coordinator here is terrain. It is not running.\n'


def test_status_says_when_whether_the_coordinator_runs_could_not_be_checked(tmp_path, monkeypatch, capsys):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    shutil.rmtree(tmp_path / 'sessions')  # Claude Code's records cannot be read
    monkeypatch.chdir(project(tmp_path))
    status(tmp_path, doing='task 5')
    assert capsys.readouterr().out == ('Status saved. The coordinator here is terrain. Whether it is running could '
                                       'not be checked.\n')


def test_a_stuck_line_says_who_can_unstick_it_and_keeps_its_kind_until_cleared(tmp_path):
    # Board truth §3: only a line the user must answer is theirs on the board.
    crew(tmp_path)
    status(tmp_path, stuck='which map?', on='User')
    assert read_file(tmp_path)['status']['stuckOn'] == 'user'
    status(tmp_path, stuck='the gates are red', on='BLOCKED')
    assert read_file(tmp_path)['status']['stuckOn'] == 'blocked'
    status(tmp_path, stuck='the hull mounts', on='ships')
    assert read_file(tmp_path)['status'] == {'doing': '', 'next': [], 'stuck': 'the hull mounts', 'stuckOn': SID_B,
                                             'at': '2026-10-06T20:00:00Z'}
    status(tmp_path, doing='task 6')
    assert read_file(tmp_path)['status']['stuckOn'] == SID_B
    status(tmp_path, stuck='')
    assert 'stuckOn' not in read_file(tmp_path)['status']


def test_status_on_from_the_command_line(tmp_path):
    crew(tmp_path)
    assert cli(tmp_path, 'status', '--stuck', 'which map?', '--on', 'user', CLAUDE_CODE_SESSION_ID=SID_A,
               CLAUDE_PID='100') == 0
    assert read_file(tmp_path)['status']['stuckOn'] == 'user'
