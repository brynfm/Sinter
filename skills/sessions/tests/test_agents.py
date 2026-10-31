"""Tests for running agents (the user, 2026-10-22): each session's mod saves how many of its agents run now
(`sessions.py agents`); `board --json` gives each running session, and the coordinator, its count, which the board
draws as one box per agent under its bar."""
from datetime import timedelta

import pytest

import sessions
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, START, alive, cli, coordinated, coordinator_file, crew, me, project


def agents(root, running, sid=SID_A, pid=100, now=NOW):
    return sessions.run_agents(root, me(root, sid=sid, pid=pid), now, running)


def board(root, capsys, sid=SID_A, pid=100):
    env = me(root, sid=sid, pid=pid)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, NOW, alive, caller=caller)
    return sessions.board_data(root, caller, directory, sessions.load_session_files(caller.root), NOW, alive)


def counts(data):
    return {entry['id']: entry['agents'] for entry in data['sessions']}


def test_a_count_is_saved_and_the_board_gives_it_to_its_session(tmp_path, capsys):
    crew(tmp_path)
    assert agents(tmp_path, 3) == 0
    assert capsys.readouterr().out == 'Agents saved.\n'
    agents(tmp_path, 1, sid=SID_B, pid=101)
    assert counts(board(tmp_path, capsys)) == {SID_A: 3, SID_B: 1, SID_C: 0}


def test_the_newest_count_replaces_the_last(tmp_path, capsys):
    crew(tmp_path)
    agents(tmp_path, 4)
    agents(tmp_path, 0, now=NOW + timedelta(seconds=30))
    assert counts(board(tmp_path, capsys))[SID_A] == 0


def test_a_count_saved_before_the_session_last_started_counts_nothing(tmp_path, capsys):
    # A reload restarts the session and its mod: the agents counted before died with the old process.
    crew(tmp_path)  # every record started 2026-10-06T18:00:22Z
    agents(tmp_path, 5, now=NOW - timedelta(hours=3))
    assert counts(board(tmp_path, capsys))[SID_A] == 0


def test_the_coordinator_carries_its_own_count(tmp_path, capsys):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    agents(tmp_path, 2, sid=SID_C, pid=102)
    assert board(tmp_path, capsys, sid=SID_C, pid=102)['coordinator']['agents'] == 2


@pytest.mark.parametrize('running', [-1, 1000])
def test_a_count_out_of_range_is_refused(tmp_path, running):
    crew(tmp_path)
    with pytest.raises(sessions.Refusal):
        agents(tmp_path, running)


def test_the_command_line_takes_the_count(tmp_path, capsys):
    crew(tmp_path)
    assert cli(tmp_path, 'agents', '--running', '2', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    assert counts(board(tmp_path, capsys))[SID_A] == 2


def test_a_forgotten_session_loses_its_count(tmp_path):
    crew(tmp_path)
    agents(tmp_path, 2)
    with sessions._writing(project(tmp_path)) as conn:
        store.forget_session(conn, SID_A, '2026-10-06T20:01:00Z')
        assert conn.execute('SELECT COUNT(*) FROM agents').fetchone()[0] == 0


def test_a_version_seven_database_gains_the_agents_table(tmp_path):
    crew(tmp_path)
    agents(tmp_path, 1)  # makes the database at the current version
    path = project(tmp_path) / '.claude' / 'session-roles' / store.DB_NAME
    with sessions._writing(project(tmp_path)) as conn:
        conn.execute('DROP TABLE agents')
        for step in ('DROP TABLE ask_answers', 'ALTER TABLE asks DROP COLUMN detail',
                     'ALTER TABLE asks DROP COLUMN at_pc',  # schema 9 not yet made
                     'ALTER TABLE projects DROP COLUMN rank',  # nor 10
                     'ALTER TABLE jobs DROP COLUMN model', 'ALTER TABLE jobs DROP COLUMN effort'):  # nor 11
            conn.execute(step)
        conn.execute('PRAGMA user_version = 7')
    agents(tmp_path, 3)
    with sessions._writing(project(tmp_path)) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] == store.SCHEMA_VERSION
        assert conn.execute('SELECT running FROM agents').fetchone()[0] == 3
    assert path.exists()
