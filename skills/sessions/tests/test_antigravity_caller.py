"""An Antigravity caller (j215 D3): an env key starting ANTIGRAVITY_, or an `agy` process above this one, and no Claude
Code process nearer above than the nearest `agy` (ruling 2026-11-29: Claude Code started in an Antigravity editor
terminal may carry ANTIGRAVITY_ keys), runs only `ag <verb>`, `inbox --external NAME`, `send --external NAME ...` and
`external` (the list). The gate's walk is the cheap ancestor walk (`sessions_external._ancestry`), never the lister."""
import os

import pytest

import sessions_directory
import sessions_external
import sessions_strays
from helpers import cli, patch_all
from sessions_base import Refusal
from sessions_directory import OUTSIDE_VERBS, _terminal_only
from sessions_strays import Process, agy_above

AG_ENV = {'ANTIGRAVITY_CONVERSATION_ID': 'c1'}
A_SESSION = '0b6c5c1e-1111-4222-8333-444455556666'
REAL_NEAREST = getattr(sessions_directory, '_nearest_marker', None)  # conftest replaces it in every test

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
ALLOWED = [['inbox', '--external', 'antigravity:x'],
           ['send', '--external', 'antigravity:x', '--to', 'y', '--text', 't'],
           ['external']]


@pytest.fixture
def nothing_leaves_the_temp_folder(monkeypatch):
    """Should the gate let a verb through, it still reaches no real process list and posts nothing."""
    patch_all(monkeypatch, 'read_processes', lambda: None)
    patch_all(monkeypatch, 'post_raised', lambda *args, **given: 0)


def ancestors(*names: str) -> dict[int, tuple[int, str, int | None]]:
    """This process, then `names` from its parent upward: pid -> (parent pid, exe name, creation time), each parent
    created before its child."""
    table: dict[int, tuple[int, str, int | None]] = {}
    pid, created = os.getpid(), 100
    for index, name in enumerate(('python.exe', *names)):
        parent = 1000 + index
        table[pid] = (parent, name, created)
        pid, created = parent, created - 1
    return table


@pytest.fixture
def walk(monkeypatch):
    """`walk(table)`: the gate's real walk over `table` instead of the machine's processes; returns the list of
    `_ancestry` calls (one per walk)."""
    monkeypatch.setattr(sessions_directory, '_nearest_marker', REAL_NEAREST)

    def use(table, check_created=True):
        calls = []

        def ancestry():
            calls.append(1)
            return table.get, check_created
        monkeypatch.setattr(sessions_external, '_ancestry', ancestry)
        return calls
    return use


def chain(top: str) -> list[Process]:
    """python <- cmd <- `top`, this process at the bottom (a Windows `cmd /c` chain), as the full lister reads it."""
    return [Process(7, 1, top, 100.0, None, top), Process(8, 7, 'cmd.exe', 50.0, None, 'cmd.exe /c python'),
            Process(os.getpid(), 8, 'python.exe', 1.0, None, 'python.exe sessions.py')]


CALLERS = {'env': (AG_ENV, ancestors('cmd.exe')), 'agy above': ({}, ancestors('cmd.exe', 'agy.exe'))}


@pytest.mark.parametrize('caller', CALLERS)
@pytest.mark.parametrize('argv', REFUSED, ids=[' '.join(argv) for argv in REFUSED])
def test_each_terminal_only_and_ungated_verb_refused_for_an_ag_caller(tmp_path, capsys, walk, argv, caller,
                                                                      nothing_leaves_the_temp_folder):
    env, table = CALLERS[caller]
    walk(table)
    assert cli(tmp_path, *argv, **env) == 2
    assert OUTSIDE_VERBS in capsys.readouterr().out


def test_refused_with_env_stripped_but_agy_above(tmp_path, capsys, walk):
    walk(ancestors('cmd.exe', 'agy.exe'))
    assert cli(tmp_path, 'status', '--doing', 'x') == 2
    assert OUTSIDE_VERBS in capsys.readouterr().out
    walk(ancestors('cmd.exe', 'claude.exe'))
    cli(tmp_path, 'status', '--doing', 'x')
    assert OUTSIDE_VERBS not in capsys.readouterr().out


@pytest.mark.parametrize('argv', ALLOWED, ids=['inbox', 'send', 'external'])
def test_allowed_forms_pass_the_gate_without_a_walk(tmp_path, capsys, walk, argv):
    calls = walk(ancestors('cmd.exe', 'agy.exe'))
    cli(tmp_path, *argv, **AG_ENV)
    assert OUTSIDE_VERBS not in capsys.readouterr().out
    assert calls == []


def test_external_with_an_action_refused(tmp_path, capsys):
    assert cli(tmp_path, 'external', 'add', 'antigravity:x', **AG_ENV) == 2
    assert OUTSIDE_VERBS in capsys.readouterr().out


def test_send_without_external_refused(tmp_path, capsys):
    assert cli(tmp_path, 'send', '--to', 'external:antigravity:x', '--text', 't', **AG_ENV) == 2
    assert OUTSIDE_VERBS in capsys.readouterr().out


def test_claude_session_walks_once_never_reads_the_lister_and_behaves_as_before(tmp_path, monkeypatch, capsys, walk):
    def lister():
        raise AssertionError('the gate read the full process list')
    monkeypatch.setattr(sessions_directory, '_process_rows', sessions_strays.read_processes)
    patch_all(monkeypatch, 'read_processes', lister)
    calls = walk(ancestors('bash.exe', 'claude.exe'))
    gated = cli(tmp_path, 'status', '--doing', 'x', CLAUDE_CODE_SESSION_ID=A_SESSION), capsys.readouterr().out
    assert calls == [1]
    patch_all(monkeypatch, 'antigravity_caller', lambda *args, **given: False)
    ungated = cli(tmp_path, 'status', '--doing', 'x', CLAUDE_CODE_SESSION_ID=A_SESSION), capsys.readouterr().out
    assert gated == ungated
    assert OUTSIDE_VERBS not in gated[1]


def test_ag_env_with_claude_nearer_than_agy_is_a_claude_session(tmp_path, capsys, walk):
    walk(ancestors('bash.exe', 'claude.exe', 'agy.exe'))
    cli(tmp_path, 'status', '--doing', 'x', CLAUDE_CODE_SESSION_ID=A_SESSION, **AG_ENV)
    assert OUTSIDE_VERBS not in capsys.readouterr().out


def test_ag_env_with_agy_nearer_than_claude_refused(tmp_path, capsys, walk):
    walk(ancestors('cmd.exe', 'agy.exe', 'claude.exe'))
    assert cli(tmp_path, 'status', '--doing', 'x', CLAUDE_CODE_SESSION_ID=A_SESSION, **AG_ENV) == 2
    assert OUTSIDE_VERBS in capsys.readouterr().out


def test_ag_env_with_neither_above_refused(tmp_path, capsys, walk):
    walk(ancestors('cmd.exe', 'explorer.exe'))
    assert cli(tmp_path, 'status', '--doing', 'x', **AG_ENV) == 2
    assert OUTSIDE_VERBS in capsys.readouterr().out


def test_stripped_env_agy_above_no_claude_refused():
    table = ancestors('cmd.exe', 'agy.exe')
    assert sessions_directory.antigravity_caller({}, nearest=lambda: sessions_external.nearest_marker(
        os.getpid(), table.get, True)) is True


def test_walk_failure_uses_env_alone(monkeypatch, walk):
    def broken():
        raise OSError('no snapshot')
    walk({})
    monkeypatch.setattr(sessions_external, '_ancestry', broken)
    assert sessions_directory.antigravity_caller({'PATH': 'x'}) is False
    assert sessions_directory.antigravity_caller(AG_ENV) is True


def test_nearest_marker_stops_at_a_reused_parent_id():
    table = ancestors('cmd.exe', 'agy.exe')
    agy = next(pid for pid, row in table.items() if row[1] == 'agy.exe')
    table[agy] = (table[agy][0], 'agy.exe', 1000)  # created after its child: that id was reused
    assert sessions_external.nearest_marker(os.getpid(), table.get, True) is None
    assert sessions_external.nearest_marker(os.getpid(), table.get, False) == 'agy'  # POSIX: no creation check


def test_nearest_marker_names_and_loops():
    assert sessions_external.nearest_marker(os.getpid(), ancestors('C:/Tools/agy.exe').get, True) == 'agy'
    assert sessions_external.nearest_marker(os.getpid(), ancestors('/usr/local/bin/claude').get, True) == 'claude'
    assert sessions_external.nearest_marker(os.getpid(), ancestors('node.exe').get, True) is None  # no command line
    looped = {os.getpid(): (5, 'python', None), 5: (6, 'sh', None), 6: (5, 'sh', None)}
    assert sessions_external.nearest_marker(os.getpid(), looped.get, False) is None


def test_linux_stat_and_mac_ps_parse():
    assert sessions_external._stat_hop('42 (we) ird) S 7 42 42 0') == (7, 'we) ird')
    assert sessions_external._ps_table(' 10  1 /usr/bin/agy\n 11 10 /bin/zsh -l\nbad\n') == {
        10: (1, '/usr/bin/agy', None), 11: (10, '/bin/zsh -l', None)}


def test_the_env_test_alone():
    assert sessions_directory.antigravity_env({'ANTIGRAVITY_EDITOR_APP_ROOT': 'x'}) is True
    assert sessions_directory.antigravity_env({'CLAUDE_CODE_SESSION_ID': A_SESSION}) is False


def test_terminal_only_refuses_an_ag_caller_without_reading_the_list():
    calls = []
    with pytest.raises(Refusal, match='Antigravity'):
        _terminal_only({'ANTIGRAVITY_CSRF_TOKEN': 't'}, processes=lambda: calls.append(1) or [])
    assert calls == []


def test_terminal_only_refuses_with_agy_above():
    with pytest.raises(Refusal, match='Antigravity'):
        _terminal_only({}, processes=lambda: chain('agy.exe'))


def test_the_lister_never_sees_the_callers_home(monkeypatch):
    """Windows PowerShell given a fresh USERPROFILE creates AppData/Roaming under it: a write into the caller's (a
    test's temp) home."""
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
