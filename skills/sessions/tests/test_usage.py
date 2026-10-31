"""Tests for usage in the database (spec 2026-10-15 stage 1b, J6): each session's newest rate-limit reading, saved
by `sessions.py usage` from its mod; `board --json` carries the newest any session saved."""
import json
from datetime import timedelta

import pytest

import sessions
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, alive, cli, crew, me, project, put_file


def usage(root, sid=SID_A, pid=100, now=NOW, **options):
    return sessions.run_usage(root, me(root, sid=sid, pid=pid), now, **options)


def board_usage(root, capsys):
    capsys.readouterr()
    assert cli(root, 'board', '--json', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    return json.loads(capsys.readouterr().out)['usage']


def test_a_reading_is_saved_and_the_board_carries_it(tmp_path, capsys):
    crew(tmp_path)
    assert usage(tmp_path, seven_day=42.0, seven_day_resets='2026-10-17T07:00:00Z', five_hour=12.5,
                 five_hour_resets='2026-10-06T23:00:00Z') == 0
    assert capsys.readouterr().out == 'Usage saved.\n'
    assert board_usage(tmp_path, capsys) == {
        'at': '2026-10-06T20:00:00Z', 'sevenDay': {'percentUsed': 42.0, 'resetsAt': '2026-10-17T07:00:00Z'},
        'fiveHour': {'percentUsed': 12.5, 'resetsAt': '2026-10-06T23:00:00Z'}}


def test_the_newest_reading_wins_whichever_session_saved_it(tmp_path, capsys):
    crew(tmp_path)
    usage(tmp_path, seven_day=42.0)
    usage(tmp_path, sid=SID_B, pid=101, now=NOW + timedelta(minutes=5), seven_day=43.0)
    assert board_usage(tmp_path, capsys) == {'at': '2026-10-06T20:05:00Z', 'fiveHour': None,
                                             'sevenDay': {'percentUsed': 43.0, 'resetsAt': None}}


def test_each_session_on_the_board_carries_when_its_own_limit_resets(tmp_path, capsys):
    # j279: the coordinator mod sends a session Carry on at its own reset; two accounts reset apart.
    crew(tmp_path)
    usage(tmp_path, five_hour=100.0, five_hour_resets='2026-10-06T22:40:00.000Z', seven_day=99.5,
          seven_day_resets='2026-10-09T15:00:00.000Z')  # both at the limit: the later reset
    usage(tmp_path, sid=SID_B, pid=101, five_hour=98.0, five_hour_resets='2026-10-06T22:40:00.000Z')
    usage(tmp_path, sid=SID_C, pid=102, five_hour=100.0, five_hour_resets='2026-10-06T19:00:00.000Z')  # reset before
    env = me(tmp_path)
    caller = sessions.find_caller(tmp_path, env)
    directory = sessions.build_directory(tmp_path, env, NOW, alive, caller=caller)
    data = sessions.board_data(tmp_path, caller, directory, sessions.load_session_files(caller.root), NOW, alive)
    limits = {entry['id']: entry['limitedUntil'] for entry in data['sessions']}
    assert limits == {SID_A: '2026-10-09T15:00:00.000Z', SID_B: None, SID_C: None}


def test_no_reading_yet_is_null_on_the_board(tmp_path, capsys):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    assert board_usage(tmp_path, capsys) is None


@pytest.mark.parametrize('options, refusal', [
    ({}, 'usage needs --seven-day or --five-hour'),
    ({'seven_day': float('nan')}, '--seven-day must be 0-100'),
    ({'five_hour': -1.0}, '--five-hour must be 0-100'),
    ({'seven_day': 5.0, 'seven_day_resets': 'Friday'}, '--seven-day-resets must be an ISO 8601 stamp'),
    ({'five_hour': 5.0, 'seven_day_resets': '2026-10-17T07:00:00Z'}, '--seven-day-resets needs --seven-day'),
])
def test_a_reading_that_is_not_one_is_refused_and_nothing_saved(tmp_path, options, refusal):
    crew(tmp_path)
    with pytest.raises(sessions.Refusal, match=refusal):
        usage(tmp_path, **options)
    assert not (project(tmp_path) / sessions.DATABASE).exists()


def test_the_command_line_takes_usage(tmp_path, capsys):
    crew(tmp_path)
    assert cli(tmp_path, 'usage', '--seven-day', '42', '--five-hour', '3', CLAUDE_CODE_SESSION_ID=SID_A,
               CLAUDE_PID='100') == 0
    assert board_usage(tmp_path, capsys)['fiveHour'] == {'percentUsed': 3.0, 'resetsAt': None}


def test_a_new_database_notes_when_job_handles_began(tmp_path):
    put_file(tmp_path, SID_A, 'Weapons.')
    conn = store.connect(project(tmp_path) / sessions.DATABASE)
    assert sessions._parse_moment(store.get_setting(conn, 'handles_since')) is not None
    conn.close()


def test_a_version_one_database_is_upgraded_by_a_read_and_opens_the_old_handles_window(tmp_path, capsys):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.')
    conn = store.connect(project(tmp_path) / sessions.DATABASE)
    store.begin_write(conn)
    for table in ('job_after', 'project_history', 'projects', 'job_history'):  # back to version 1's tables
        conn.execute(f'DROP TABLE {table}')
    conn.execute('DROP TABLE jobs')  # no jobs yet: version 1's empty table (stage 4's CHECK names `current`)
    conn.execute('DROP TABLE asks')  # version 1's asks: no job or turn (schema 7)
    for statement in store.SCHEMA:
        if statement.startswith(('CREATE TABLE jobs (', 'CREATE INDEX jobs_open', 'CREATE TABLE asks (')):
            conn.execute(statement)
    conn.execute('DROP TABLE usage')
    conn.execute("DELETE FROM settings WHERE key = 'handles_since'")
    conn.execute('PRAGMA user_version = 1')
    store.commit(conn)
    conn.close()
    assert board_usage(tmp_path, capsys) is None
    conn = store.connect(project(tmp_path) / sessions.DATABASE)
    assert store.version(conn) == store.SCHEMA_VERSION and store.get_setting(conn, 'handles_since') is not None
    conn.close()
