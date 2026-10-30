"""Tests for `state`: is a session running? Read-only, for the side bar's reopen (stage D, spec D3, ruling S5): it
opens a closed conversation only when this says `not running` at that moment."""
import pytest

import sessions
from helpers import patch_all  # noqa: E402
from helpers import (NOW, SID_A, SID_C, SID_D, jsonl, project, put_file, title, write_record, write_transcript)
from sessions import State


def state(root, key, states=None, capsys=None):
    """`state` as the extension runs it: from the project folder, with no session in its environment."""
    states = states or {}
    return sessions.run_state(root, {'CLAUDE_CONFIG_DIR': str(root)}, key,
                              state_of=lambda pid, start: states.get(pid, State.RUNNING))


def setting(root):
    write_record(root, 100, SID_A)
    write_transcript(root, SID_A, jsonl(title(SID_A, 'guns')))
    put_file(root, SID_A, 'Weapons.', formerIds=[SID_D])
    put_file(root, SID_C, 'UI.')  # closed
    put_file(root, SID_D, 'Weapons, before a clear.')


@pytest.fixture(autouse=True)
def in_project(tmp_path, monkeypatch):
    monkeypatch.chdir(project(tmp_path))


def test_a_closed_session_is_not_running_by_its_full_id_or_eight_characters(tmp_path, capsys):
    setting(tmp_path)
    assert state(tmp_path, SID_C) == 0
    assert state(tmp_path, SID_C[:8]) == 0
    assert capsys.readouterr().out == 'not running\nnot running\n'


def test_a_running_session_is_running_and_so_is_an_id_it_had_before_a_clear(tmp_path, capsys):
    setting(tmp_path)
    assert state(tmp_path, SID_A) == 1
    assert state(tmp_path, SID_D[:8]) == 1
    assert capsys.readouterr().out == 'running\nrunning\n'


def test_a_session_whose_process_cannot_be_checked_counts_as_running(tmp_path, capsys):
    setting(tmp_path)
    assert state(tmp_path, SID_A, states={100: State.UNVERIFIED}) == 1
    assert capsys.readouterr().out == 'running\n'


def test_a_session_whose_process_is_gone_is_not_running(tmp_path, capsys):
    setting(tmp_path)
    assert state(tmp_path, SID_A, states={100: State.GONE}) == 0
    assert capsys.readouterr().out == 'not running\n'


def test_unreadable_records_say_unknown(tmp_path, capsys, monkeypatch):
    setting(tmp_path)

    def unreadable(root, stamp):
        raise sessions.RecordsUnavailable('no records')

    patch_all(monkeypatch, 'load_records', unreadable)
    assert state(tmp_path, SID_C) == 1
    assert capsys.readouterr().out == 'unknown\n'


def test_an_id_no_file_holds_or_too_short_says_unknown(tmp_path, capsys):
    setting(tmp_path)
    assert state(tmp_path, '9c1f4e2a') == 1
    assert state(tmp_path, SID_C[:7]) == 1
    assert state(tmp_path, '') == 1
    assert capsys.readouterr().out == 'unknown\nunknown\nunknown\n'


def test_state_writes_nothing(tmp_path):
    setting(tmp_path)
    folder = project(tmp_path) / '.claude' / 'session-roles'
    before = {path.name: path.read_bytes() for path in folder.iterdir()}
    state(tmp_path, SID_C)
    assert {path.name: path.read_bytes() for path in folder.iterdir()} == before


def test_the_command_line_takes_state(tmp_path, capsys):
    setting(tmp_path)
    assert sessions.main(['state', SID_C[:8]], {'CLAUDE_CONFIG_DIR': str(tmp_path)}, NOW) == 0
    assert capsys.readouterr().out == 'not running\n'


# Review D2: a conversation running from another folder (a worktree, another clone) is running all the same: a
# reopen of it would start a second copy.
def test_a_session_running_from_another_projects_folder_is_running(tmp_path, capsys):
    setting(tmp_path)
    other = project(tmp_path, 'Acme-worktree')
    write_record(tmp_path, 103, SID_C, cwd=str(other))
    assert state(tmp_path, SID_C) == 1
    assert capsys.readouterr().out == 'running\n'
