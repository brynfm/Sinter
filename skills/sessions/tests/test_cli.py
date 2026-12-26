"""Tests for the command line: what each command prints, and the fallbacks when Claude Code's files fail."""
import io
import os
import sys

import sessions
from helpers import (SID_A, SID_C, STAMP, START, cli, coordinated, coordinator_file, jsonl, live_record, put_file,
                     refuse_database, title, wait_on, write_record, write_transcript)


def test_the_listing_prints_and_exits_zero(tmp_path, capsys):
    live_record(tmp_path, name='acme-d3')
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'cross-session')))
    assert cli(tmp_path, CLAUDE_PID=str(os.getpid())) == 0
    out = capsys.readouterr().out
    assert 'Running (1):' in out and 'cross-session' in out and '(you)' in out


def test_the_listing_keeps_a_closed_sessions_file_however_old(tmp_path, capsys):
    live_record(tmp_path)
    file = put_file(tmp_path, SID_C, 'UI.')  # no transcript, nothing open
    assert cli(tmp_path) == 0
    assert file.exists()
    assert 'Also registered, not running for over 14 days: 2a9d8f32' in capsys.readouterr().out


def test_every_command_is_reachable_from_the_command_line(tmp_path, capsys):
    live_record(tmp_path)
    env = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': str(os.getpid())}
    assert cli(tmp_path, 'all', **env) == 0
    assert cli(tmp_path, 'register', '--note', 'Session tooling.', **env) == 0
    assert cli(tmp_path, 'backlog', **env) == 0
    assert cli(tmp_path, 'wait', '--done', **env) == 0
    assert cli(tmp_path, 'status', '--doing', 'Session tooling.', **env) == 0
    assert cli(tmp_path, 'board', **env) == 0
    assert cli(tmp_path, 'setup', '--refresh', '--dry-run', **env) == 0
    capsys.readouterr()
    cli(tmp_path, 'check', **env)
    assert 'platform ' in capsys.readouterr().out


def test_brief_with_json_exits_2(tmp_path, capsys):
    live_record(tmp_path)
    env = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': str(os.getpid())}
    assert cli(tmp_path, 'board', '--brief', '--json', **env) == 2
    assert '--brief' in capsys.readouterr().out
    assert cli(tmp_path, 'board', '--brief', '--publish', **env) == 2
    assert cli(tmp_path, 'board', '--brief', '--loop', **env) == 2
    assert cli(tmp_path, 'board', '--brief', **env) == 0  # the text view alone


def test_a_refused_command_says_why_and_exits_two(tmp_path, capsys):
    live_record(tmp_path)
    env = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': str(os.getpid())}
    assert cli(tmp_path, 'wait', '--on', 'nobody', '--job', 'Job', '--then', 'Then', **env) == 2
    assert 'No session in this project is called nobody' in capsys.readouterr().out


def test_a_write_the_busy_database_refuses_says_so_in_one_line_and_exits_two(tmp_path, monkeypatch, capsys):
    live_record(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', waiting=wait_on(SID_C, 'terrain'))
    env = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': str(os.getpid())}
    refuse_database(monkeypatch)
    assert cli(tmp_path, 'wait', '--done', **env) == 2
    assert capsys.readouterr().out == sessions.BUSY + '\n'


def test_unreadable_records_fall_back_to_list_agents(tmp_path, capsys):
    folder = tmp_path / 'sessions'
    folder.mkdir()
    (folder / '100.json').write_text('garbage', encoding='utf-8')
    assert cli(tmp_path) == 1
    assert capsys.readouterr().out.strip() == sessions.FALLBACK


def test_a_missing_records_folder_falls_back_to_list_agents(tmp_path, capsys):
    assert cli(tmp_path, CLAUDE_CODE_SESSION_ID=SID_A) == 1
    assert 'Use ListAgents instead' in capsys.readouterr().out


def test_records_all_from_elsewhere_fall_back_naming_the_stamp_expected(tmp_path, capsys):
    write_record(tmp_path, 100, SID_A, pidDomain='win32:some-other-pc')
    assert cli(tmp_path) == 1
    out = capsys.readouterr().out
    assert f"carries this machine's stamp ({STAMP})" in out and 'Use ListAgents instead' in out


def test_a_partly_unreadable_folder_lists_the_rest_and_warns(tmp_path, capsys):
    live_record(tmp_path)
    (tmp_path / 'sessions' / '1.json').write_text('{"pid": 1', encoding='utf-8')
    assert cli(tmp_path) == 0
    assert ('Warning: 1 session record(s) could not be read; cross-check with ListAgents.'
            in capsys.readouterr().out)


def test_non_ascii_names_and_notes_survive_a_cp1252_console(tmp_path, monkeypatch):
    live_record(tmp_path)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'art — design ✓')))
    put_file(tmp_path, SID_A, 'Looks — palette, “materials”, 素材.')
    raw = io.BytesIO()
    monkeypatch.setattr(sys, 'stdout', io.TextIOWrapper(raw, encoding='cp1252'))
    assert cli(tmp_path) == 0
    sys.stdout.flush()
    text = raw.getvalue().decode('utf-8')
    assert 'art — design ✓' in text and '“materials”, 素材' in text


def test_register_coordinator_is_reachable_from_the_command_line(tmp_path, capsys):
    live_record(tmp_path)
    coordinated(tmp_path)
    env = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': str(os.getpid())}
    assert cli(tmp_path, 'register', '--note', 'Coordinator: paces the others.', '--coordinator', **env) == 0
    assert "You are this project's coordinator: read " in capsys.readouterr().out


def test_the_coordinators_commands_are_reachable_from_the_command_line(tmp_path, capsys):
    live_record(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_A, os.getpid(), sessions.process_creation_time(os.getpid()))
    env = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': str(os.getpid())}
    assert cli(tmp_path, 'day', 'open', '--at-once', '2', '--total', '5', **env) == 0
    assert cli(tmp_path, 'grant', 'nobody', '--count', '1', '--tasks', 'a task', **env) == 2  # answered: no one
    assert cli(tmp_path, 'go', '--task', 'read the board', **env) == 0  # the coordinator always goes
    assert cli(tmp_path, 'day', 'set', '--normal', '--no-total', **env) == 0  # the old name of --unlimited
    assert cli(tmp_path, 'day', 'set', '--total', '4', **env) == 0
    assert cli(tmp_path, 'day', 'set', '--unlimited', **env) == 0
    assert cli(tmp_path, 'day', 'close', **env) == 0
    capsys.readouterr()
    assert cli(tmp_path, 'day', 'open', **env) == 2  # j364: refused, no total chosen
    assert "Choose today's total" in capsys.readouterr().out
    assert cli(tmp_path, 'day', 'open', '--unlimited', **env) == 0


def test_go_says_stop_with_exit_three_from_the_command_line(tmp_path, capsys):
    live_record(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)  # no record for its process: it is not running
    env = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': str(os.getpid())}
    assert cli(tmp_path, 'go', '--task', 'a task', **env) == 3
    assert 'The coordinator is not running' in capsys.readouterr().out
