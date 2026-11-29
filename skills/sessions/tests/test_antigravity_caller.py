"""An Antigravity caller (j215 D3): an env key starting ANTIGRAVITY_, or an `agy` process above this one, runs only
`ag <verb>`, `inbox --external NAME`, `send --external NAME ...` and `external` (the list)."""
import os

import pytest

import sessions_directory
import sessions_strays
from helpers import cli, patch_all
from sessions_base import Refusal
from sessions_directory import OUTSIDE_VERBS, antigravity_caller, _terminal_only
from sessions_strays import Process, agy_above

AG_ENV = {'ANTIGRAVITY_CONVERSATION_ID': 'c1'}
A_SESSION = '0b6c5c1e-1111-4222-8333-444455556666'

REFUSED = [
    ['key'],
    ['mode', 'autonomous'],
    ['restore', '--dry-run'],
    ['raised', '--post', 'x.md'],
    ['tidy', '--dry-run'],
    ['strays'],
    ['worktrees', '--clean'],
    ['backup'],
    ['migrate'],
    ['rename-project', '--from', 'a', '--to', 'b'],
    ['status', '--doing', 'x'],
    ['go', '--task', 'x'],
    ['job'],
    ['queue', 'someone', '--text', 't'],
    ['grant', 'someone', '--count', '1'],
]


@pytest.fixture
def nothing_leaves_the_temp_folder(monkeypatch):
    """Should the gate let a verb through, it still reaches no real process list and posts nothing."""
    patch_all(monkeypatch, 'read_processes', lambda: None)
    patch_all(monkeypatch, 'post_raised', lambda *args, **given: 0)


def chain(top: str) -> list[Process]:
    """python <- cmd <- `top`, this process at the bottom (a Windows `cmd /c` chain)."""
    return [Process(7, 1, top, 100.0, None, top), Process(8, 7, 'cmd.exe', 50.0, None, 'cmd.exe /c python'),
            Process(os.getpid(), 8, 'python.exe', 1.0, None, 'python.exe sessions.py')]


@pytest.mark.parametrize('argv', REFUSED, ids=[' '.join(argv) for argv in REFUSED])
def test_each_terminal_only_and_ungated_verb_refused_for_an_ag_env(tmp_path, capsys, argv,
                                                                   nothing_leaves_the_temp_folder):
    assert cli(tmp_path, *argv, **AG_ENV) == 2
    assert OUTSIDE_VERBS in capsys.readouterr().out


def test_refused_with_env_stripped_but_agy_above(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sessions_directory, '_process_rows', lambda: chain('agy.exe'))
    assert cli(tmp_path, 'status', '--doing', 'x') == 2
    assert OUTSIDE_VERBS in capsys.readouterr().out
    monkeypatch.setattr(sessions_directory, '_process_rows', lambda: chain('claude.exe'))
    cli(tmp_path, 'status', '--doing', 'x')
    assert OUTSIDE_VERBS not in capsys.readouterr().out


@pytest.mark.parametrize('argv', [['inbox', '--external', 'antigravity:x'],
                                  ['send', '--external', 'antigravity:x', '--to', 'y', '--text', 't'],
                                  ['external']], ids=['inbox', 'send', 'external'])
def test_allowed_forms_pass_the_gate(tmp_path, capsys, argv):
    cli(tmp_path, *argv, **AG_ENV)
    assert OUTSIDE_VERBS not in capsys.readouterr().out


def test_external_with_an_action_refused(tmp_path, capsys):
    assert cli(tmp_path, 'external', 'add', 'antigravity:x', **AG_ENV) == 2
    assert OUTSIDE_VERBS in capsys.readouterr().out


def test_send_without_external_refused(tmp_path, capsys):
    assert cli(tmp_path, 'send', '--to', 'external:antigravity:x', '--text', 't', **AG_ENV) == 2
    assert OUTSIDE_VERBS in capsys.readouterr().out


def test_claude_session_unaffected(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sessions_directory, '_process_rows', lambda: chain('claude.exe'))
    cli(tmp_path, 'status', '--doing', 'x', CLAUDE_CODE_SESSION_ID=A_SESSION)
    assert OUTSIDE_VERBS not in capsys.readouterr().out


def test_a_claude_session_with_an_ag_key_is_an_ag_caller(tmp_path, capsys):
    assert cli(tmp_path, 'status', '--doing', 'x', CLAUDE_CODE_SESSION_ID=A_SESSION, **AG_ENV) == 2
    assert OUTSIDE_VERBS in capsys.readouterr().out


def test_terminal_only_refuses_an_ag_caller():
    with pytest.raises(Refusal):
        _terminal_only({'ANTIGRAVITY_CSRF_TOKEN': 't'}, processes=lambda: [])


def test_terminal_only_refuses_with_agy_above():
    with pytest.raises(Refusal):
        _terminal_only({}, processes=lambda: chain('agy.exe'))


def test_unreadable_process_list_uses_env_alone():
    assert antigravity_caller({'PATH': 'x'}, processes=lambda: None) is False
    assert antigravity_caller(AG_ENV, processes=lambda: None) is True


def test_env_hit_never_reads_the_process_list():
    def unread():
        raise AssertionError('process list read although the env already answered')
    assert antigravity_caller({'ANTIGRAVITY_EDITOR_APP_ROOT': 'x'}, processes=unread) is True


def test_the_lister_never_sees_the_callers_home(monkeypatch):
    """Every call now reads the list: Windows PowerShell given a fresh USERPROFILE creates AppData/Roaming under it,
    a write into the caller's (a test's temp) home."""
    monkeypatch.setenv('USERPROFILE', 'C:/somewhere')
    monkeypatch.setenv('HOME', 'C:/somewhere')
    env = sessions_strays._lister_env('C:/Windows/System32')
    assert {key.upper() for key in env} & {'USERPROFILE', 'HOME'} == set()


def test_agy_above_follows_the_owner_rules():
    rows = chain('agy.exe')
    assert agy_above(os.getpid(), rows) == 7
    assert agy_above(os.getpid(), chain('claude.exe')) is None
    assert agy_above(12345678, rows) is None  # this process unlisted
    reused = [Process(7, 1, 'agy', 10.0, None, 'agy'), *chain('agy.exe')[1:]]  # parent id reused by a younger agy
    assert agy_above(os.getpid(), reused) is None
