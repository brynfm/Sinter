"""Tests for `register`: a session's note on what it handles, in its project's folder."""
import os

import pytest

import sessions
from helpers import (NOW, SID_A, SID_B, SID_C, START, cli, jsonl, live_record, project, put_file, read_file,
                     refuse_database, register_env, request, title, wait_on, write_record, write_transcript)


def test_register_writes_the_note_with_what_identifies_the_session(tmp_path):
    write_record(tmp_path, 100, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns')))
    assert sessions.run_register(tmp_path, register_env(tmp_path, pid=100), NOW, 'Weapons: guns.') == 0
    assert read_file(tmp_path) == {
        'sessionId': SID_A, 'note': 'Weapons: guns.', 'name': 'guns', 'pid': 100,
        'procStart': str(START + 100), 'cwd': str(project(tmp_path)), 'updatedAt': '2026-10-06T20:00:00Z',
        'backlog': [], 'waiting': None, 'status': None, 'starts': [], 'formerIds': [],
        'queueDone': [], 'asks': [], 'askLast': 0}


def test_registering_again_replaces_the_note_and_leaves_no_temporary_file(tmp_path):
    write_record(tmp_path, 100, SID_A)
    env = register_env(tmp_path, pid=100)
    sessions.run_register(tmp_path, env, NOW, 'First.')
    sessions.run_register(tmp_path, env, NOW, 'Second.')
    assert read_file(tmp_path)['note'] == 'Second.'
    folder = project(tmp_path) / '.claude' / 'session-roles'
    assert [path.name for path in folder.iterdir()] == ['sessions.db']


def test_registering_keeps_the_requests_and_the_wait(tmp_path):
    write_record(tmp_path, 100, SID_A)
    put_file(tmp_path, SID_A, 'Old.', backlog=[request(SID_B, 'ships')], waiting=wait_on(SID_B, 'ships'))
    sessions.run_register(tmp_path, register_env(tmp_path, pid=100), NOW, 'New.')
    data = read_file(tmp_path)
    assert (data['note'], data['backlog'], data['waiting']) == ('New.', [{**request(SID_B, 'ships'), 'id': 1}],
                                                                wait_on(SID_B, 'ships'))


def test_a_changed_conversation_carries_its_open_work_over_and_drops_the_old_file(tmp_path):
    # /clear: process 100 now holds conversation B; its file from conversation A held a request.
    write_record(tmp_path, 100, SID_B)
    old = put_file(tmp_path, SID_A, 'Weapons.', pid=100, procStart=str(START + 100),
                   backlog=[request(SID_C, 'terrain')])
    sessions.run_register(tmp_path, register_env(tmp_path, sid=SID_B, pid=100), NOW, 'Weapons again.')
    data = read_file(tmp_path, SID_B)
    assert (data['note'], data['backlog']) == ('Weapons again.', [{**request(SID_C, 'terrain'), 'id': 1}])
    assert not old.exists()


def test_a_note_is_trimmed_and_its_newlines_collapsed(tmp_path):
    write_record(tmp_path, 100, SID_A)
    sessions.run_register(tmp_path, register_env(tmp_path, pid=100), NOW, '  Weapons:\n gun parts,\r\n\toptics.  ')
    assert read_file(tmp_path)['note'] == 'Weapons: gun parts, optics.'


@pytest.mark.parametrize('sid', ['', '../../escape', 'a' * 65])
def test_register_refuses_outside_a_session_or_with_a_strange_id(tmp_path, capsys, sid):
    assert sessions.run_register(tmp_path, register_env(tmp_path, sid=sid), NOW, 'Weapons.') == 2
    assert not (project(tmp_path) / '.claude' / 'session-roles').exists()
    assert 'Claude Code session' in capsys.readouterr().out


def test_register_refuses_in_a_project_not_set_up(tmp_path, monkeypatch, capsys):
    plain = project(tmp_path, 'Analysis', set_up=False)
    monkeypatch.chdir(plain)
    assert sessions.run_register(tmp_path, register_env(tmp_path), NOW, 'Reports.') == 2
    assert 'not set up' in capsys.readouterr().out
    assert not (plain / '.claude').exists()


def test_register_refuses_a_note_over_300_characters(tmp_path, capsys):
    assert sessions.run_register(tmp_path, register_env(tmp_path), NOW, 'x' * 301) == 2
    assert 'this one is 301' in capsys.readouterr().out
    assert sessions.run_register(tmp_path, register_env(tmp_path), NOW, 'x' * 300) == 0


def test_register_refuses_an_empty_note(tmp_path):
    assert sessions.run_register(tmp_path, register_env(tmp_path), NOW, ' \n ') == 2


def test_register_refuses_a_note_that_names_a_session_by_its_address(tmp_path, capsys):
    # A derived address is drawn afresh at every restart, so a note that names one points at the wrong
    # session after the next restart (flight's first note did, 2026-10-06). Notes name sessions by name.
    write_record(tmp_path, 100, SID_A)
    note = 'Flight model. Not: the craft actors (Acme-B1).'
    assert sessions.run_register(tmp_path, register_env(tmp_path, pid=100), NOW, note) == 2
    assert not (project(tmp_path) / '.claude' / 'session-roles').exists()
    out = capsys.readouterr().out
    assert 'Acme-B1' in out and 'by name' in out


def test_register_accepts_names_dates_and_model_numbers_that_merely_look_like_addresses(tmp_path):
    # The refusal must catch derived addresses only: '2026-10-06' and 'B1-B4' end in a hyphen and two hex
    # digits too, and UInterface is an address and a name at once.
    write_record(tmp_path, 100, SID_A)
    note = 'Guns: AR-4 Driver, CS-2 Sledge (plan 2026-10-06, stage 2 B1-B4). Not: turrets, UInterface.'
    assert sessions.run_register(tmp_path, register_env(tmp_path, pid=100), NOW, note) == 0
    assert read_file(tmp_path)['note'] == note


def test_register_works_before_the_session_has_a_record(tmp_path):
    assert sessions.run_register(tmp_path, register_env(tmp_path, pid=4242), NOW, 'Weapons.') == 0
    data = read_file(tmp_path)
    assert (data['pid'], data['procStart']) == (4242, None)


def test_register_reports_a_busy_database_and_exits_two(tmp_path, monkeypatch, capsys):
    refuse_database(monkeypatch)
    assert cli(tmp_path, 'register', '--note', 'Weapons.', CLAUDE_CODE_SESSION_ID=SID_A) == 2
    assert capsys.readouterr().out == sessions.BUSY + '\n'


def test_register_prints_this_sessions_row(tmp_path, capsys):
    live_record(tmp_path, name='cross-session')
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'cross-session')))
    env = register_env(tmp_path, pid=os.getpid())
    assert sessions.run_register(tmp_path, env, NOW, 'Session directory tooling.') == 0
    out = capsys.readouterr().out
    assert 'Registered. Your row now reads:' in out
    assert 'cross-session' in out and '(you) Session directory tooling.' in out


def test_registering_keeps_the_status_line(tmp_path):
    write_record(tmp_path, 100, SID_A)
    status = {'doing': 'task 5', 'next': ['task 6'], 'stuck': '', 'at': '2026-10-08T21:30:00Z'}
    put_file(tmp_path, SID_A, 'Old.', status=status)
    sessions.run_register(tmp_path, register_env(tmp_path, pid=100), NOW, 'New.')
    assert read_file(tmp_path)['status'] == status
