"""An Antigravity caller (j215 D3; ruling 2026-11-29, option c): an `agy` process anywhere above this one, or an env
key starting ANTIGRAVITY_ with no Claude Code above (Claude Code started in an Antigravity editor terminal may carry
those keys), runs only `ag <verb>`, `inbox --external NAME`, `send --external NAME ...` and
`external` (the list). The gate's walk is the cheap ancestor walk (`sessions_process_chain._ancestry`), never the lister."""
import os
import sys
import time

import pytest

import sessions_directory
import sessions_process_chain
import sessions_strays
from helpers import cli, patch_all
from sessions_base import Refusal
from sessions_directory import OUTSIDE_VERBS, _terminal_only
from sessions_strays import Process, agy_above

AG_ENV = {'ANTIGRAVITY_CONVERSATION_ID': 'c1'}
A_SESSION = '0b6c5c1e-1111-4222-8333-444455556666'
REAL_MARKERS = getattr(sessions_directory, '_markers_above', None)  # conftest replaces it in every test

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
    monkeypatch.setattr('sessions_raised.post', lambda *args, **given: 0)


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
    monkeypatch.setattr(sessions_directory, '_markers_above', REAL_MARKERS)

    def use(table, check_created=True):
        calls = []

        def ancestry():
            calls.append(1)
            return table.get, check_created
        monkeypatch.setattr(sessions_process_chain, '_ancestry', ancestry)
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
def test_allowed_forms_pass_the_gate_with_one_walk(tmp_path, capsys, walk, argv):
    calls = walk(ancestors('cmd.exe', 'agy.exe'))
    cli(tmp_path, *argv, **AG_ENV)
    assert OUTSIDE_VERBS not in capsys.readouterr().out
    assert calls == [1]  # the Pi gate's walk, every time (a Pi without its keys); the AG gate adds none


def test_external_with_an_action_refused(tmp_path, capsys):
    assert cli(tmp_path, 'external', 'add', 'antigravity:x', **AG_ENV) == 2
    assert OUTSIDE_VERBS in capsys.readouterr().out


def test_send_without_external_refused(tmp_path, capsys):
    assert cli(tmp_path, 'send', '--to', 'external:antigravity:x', '--text', 't', **AG_ENV) == 2
    assert OUTSIDE_VERBS in capsys.readouterr().out


@pytest.mark.parametrize('caller', CALLERS)
def test_bare_busy_allowed(tmp_path, capsys, monkeypatch, walk, caller):
    """Owner 2026-12-16: an Antigravity chat checks machine load before heavy work; run_busy stubbed (no real load)."""
    env, table = CALLERS[caller]
    walk(table)
    ran = []
    patch_all(monkeypatch, 'run_busy', lambda given_env, as_json=False, ignore_disk=False, own=None: ran.append(as_json) or 0)
    assert cli(tmp_path, 'busy', **env) == 0
    assert OUTSIDE_VERBS not in capsys.readouterr().out
    assert ran == [False]


@pytest.mark.parametrize('caller', CALLERS)
def test_busy_json_refused(tmp_path, capsys, monkeypatch, walk, caller):
    env, table = CALLERS[caller]
    walk(table)
    patch_all(monkeypatch, 'run_busy', lambda *args, **given: pytest.fail('busy --json ran for an AG caller'))
    assert cli(tmp_path, 'busy', '--json', **env) == 2
    assert OUTSIDE_VERBS in capsys.readouterr().out


def test_every_busy_option_at_its_default(monkeypatch):
    """T3b-1: an AG caller's busy passes only with every busy option at its parser default, a future option too."""
    import argparse
    import sessions_parser
    real = sessions_parser.build_parser

    def with_future_option():
        parser = real()
        busy = next(action.choices['busy'] for action in parser._actions
                    if isinstance(action, argparse._SubParsersAction))
        busy.add_argument('--deep', action='store_true')
        return parser
    monkeypatch.setattr(sessions_parser, 'build_parser', with_future_option)
    parser = with_future_option()
    assert sessions_directory.outside_allowed(parser.parse_args(['busy']))
    assert not sessions_directory.outside_allowed(parser.parse_args(['busy', '--deep']))
    assert not sessions_directory.outside_allowed(parser.parse_args(['busy', '--json']))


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


def test_renamed_claude_between_the_caller_and_agy_refused(tmp_path, capsys, walk):
    """N1: any binary named `claude` (a renamed python) under an agy: the agy above still decides."""
    walk(ancestors('claude.exe', 'cmd.exe', 'agy.exe'))
    assert cli(tmp_path, 'status', '--doing', 'x') == 2
    assert OUTSIDE_VERBS in capsys.readouterr().out


def test_ag_env_with_claude_above_and_no_agy_is_a_claude_session(tmp_path, capsys, walk):
    walk(ancestors('bash.exe', 'claude.exe', 'code.exe'))
    cli(tmp_path, 'status', '--doing', 'x', CLAUDE_CODE_SESSION_ID=A_SESSION, **AG_ENV)
    assert OUTSIDE_VERBS not in capsys.readouterr().out


def test_ag_env_with_claude_and_agy_above_refused(tmp_path, capsys, walk):
    for chain_names in (('bash.exe', 'claude.exe', 'agy.exe'), ('cmd.exe', 'agy.exe', 'claude.exe')):
        walk(ancestors(*chain_names))
        assert cli(tmp_path, 'status', '--doing', 'x', CLAUDE_CODE_SESSION_ID=A_SESSION, **AG_ENV) == 2
        assert OUTSIDE_VERBS in capsys.readouterr().out


def test_ag_env_with_nothing_found_refused(tmp_path, capsys, walk):
    walk(ancestors('cmd.exe', 'explorer.exe'))
    assert cli(tmp_path, 'status', '--doing', 'x', **AG_ENV) == 2
    assert OUTSIDE_VERBS in capsys.readouterr().out


def test_stripped_env_agy_above_refused(tmp_path, capsys, walk):
    walk(ancestors('cmd.exe', 'agy.exe'))
    assert cli(tmp_path, 'status', '--doing', 'x') == 2
    assert OUTSIDE_VERBS in capsys.readouterr().out


def test_walk_failure_uses_env_alone(monkeypatch, walk):
    def broken():
        raise OSError('no snapshot')
    walk({})
    monkeypatch.setattr(sessions_process_chain, '_ancestry', broken)
    assert sessions_directory.antigravity_caller({'PATH': 'x'}) is False
    assert sessions_directory.antigravity_caller(AG_ENV) is True


def test_the_one_rule():
    decide = sessions_directory.antigravity_decision
    assert decide({}, {'agy'}) is True
    assert decide({}, {'agy', 'claude'}) is True
    assert decide(AG_ENV, {'agy', 'claude'}) is True
    assert decide(AG_ENV, {'claude'}) is False
    assert decide(AG_ENV, set()) is True
    assert decide({}, {'claude'}) is False
    assert decide({}, set()) is False


def test_markers_keep_what_was_seen_below_a_reused_parent_id():
    table = ancestors('cmd.exe', 'claude.exe', 'agy.exe')
    agy = next(pid for pid, row in table.items() if row[1] == 'agy.exe')
    table[agy] = (table[agy][0], 'agy.exe', 1000)  # created after its child: that id was reused
    assert sessions_process_chain.markers_above(os.getpid(), table.get, True) == {'claude'}
    assert sessions_process_chain.markers_above(os.getpid(), table.get, False) == {'claude', 'agy'}  # POSIX: no times


def test_markers_names_and_loops():
    assert sessions_process_chain.markers_above(os.getpid(), ancestors('C:/Tools/agy.exe').get, True) == {'agy'}
    assert sessions_process_chain.markers_above(os.getpid(), ancestors('/usr/local/bin/claude').get, True) == {'claude'}
    assert sessions_process_chain.markers_above(os.getpid(), ancestors('node.exe').get, True) == set()  # no command line
    looped = {os.getpid(): (5, 'python', None), 5: (6, 'agy', None), 6: (5, 'sh', None)}
    assert sessions_process_chain.markers_above(os.getpid(), looped.get, False) == {'agy'}
    assert sessions_process_chain.markers_above(os.getpid(), {}.get, True) == set()  # this process unknown


def test_the_real_walk_on_this_platform():
    """N2: no stub. The machine's own chain: it returns in time, raises nothing, and never sees agy (this suite is
    never run from an Antigravity agent)."""
    started = time.perf_counter()
    hop, check_created = sessions_process_chain._ancestry()
    assert hop(os.getpid()) is not None
    found = sessions_process_chain.markers_here()
    assert time.perf_counter() - started < 1.0
    assert 'agy' not in found
    if sys.platform == 'win32':
        assert os.getpid() in sessions_process_chain._windows_snapshot()


def test_linux_stat_and_mac_ps_parse():
    assert sessions_process_chain._stat_hop('42 (we) ird) S 7 42 42 0') == (7, 'we) ird')
    assert sessions_process_chain._ps_table(' 10  1 /usr/bin/agy\n 11 10 /bin/zsh -l\nbad\n') == {
        10: (1, '/usr/bin/agy', None), 11: (10, '/bin/zsh -l', None)}


def test_the_env_test_alone():
    assert sessions_directory.antigravity_env({'ANTIGRAVITY_EDITOR_APP_ROOT': 'x'}) is True
    assert sessions_directory.antigravity_env({'CLAUDE_CODE_SESSION_ID': A_SESSION}) is False


def test_terminal_only_uses_the_one_rule():
    with pytest.raises(Refusal, match='Antigravity'):
        _terminal_only({'ANTIGRAVITY_CSRF_TOKEN': 't'}, processes=lambda: [])
    with pytest.raises(Refusal, match='own terminal'):  # AG keys, Claude Code above, no agy: a Claude session
        _terminal_only({'ANTIGRAVITY_CSRF_TOKEN': 't'}, processes=lambda: chain('claude.exe'))
    claude_under_agy = [Process(6, 1, 'agy.exe', 200.0, None, 'agy.exe'), *chain('claude.exe')]
    claude_under_agy[1] = Process(7, 6, 'claude.exe', 100.0, None, 'claude.exe')
    with pytest.raises(Refusal, match='Antigravity'):  # N3: agy anywhere above, also past a nearer Claude Code
        _terminal_only({'CLAUDE_CODE_SESSION_ID': A_SESSION}, processes=lambda: claude_under_agy)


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
