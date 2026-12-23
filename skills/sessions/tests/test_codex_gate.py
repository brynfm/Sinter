"""A Codex chat (its variables in the shell, or a Codex process above) runs only sessions_codex_gate's forms: every other
verb is refused before it reads or writes anything. The walk is the gates' own (`sessions_process_chain._ancestry`)."""
import os

import pytest

import sessions_directory
import sessions_process_chain
from helpers import cli, patch_all
from sessions_codex_gate import CODEX_VERBS

REAL_MARKERS = sessions_directory._markers_above  # conftest replaces it in every test
THREAD, SESSION = {'CODEX_THREAD_ID': 't1'}, {'CODEX_SESSION_ID': ''}
REFUSED = [
    [], ['all'], ['board'], ['status', '--doing', 'x'], ['go', '--task', 'x'], ['job'], ['register', '--note', 'n'],
    ['setup'], ['tidy'], ['tidy', '--dry-run'], ['worktrees', '--clean'], ['strays'], ['strays', '--stop', '1'],
    ['rename-project', '--from', 'a', '--to', 'b'], ['raise', '--title', 't', '--text-file', 'x.md'],
    ['bridge', '--apply'], ['push-main'], ['push-rights'], ['role', 'join', 'builder', '--harness', 'codex'], ['key'],
    ['restore', '--dry-run'], ['raised', '--post', 'x.md'], ['external', 'add', 'codex:x'],
    ['send', '--to', 'y', '--text', 't'], ['busy', '--own', '--json'], ['busy', '--ignore-disk'], ['ag', 'inbox'], ['backup'], ['migrate'],
]
ALLOWED = [['msg', 'inbox'], ['msg', 'members'], ['role', 'show'], ['inbox', '--external', 'codex:x'],
           ['send', '--external', 'codex:x', '--to', 'y', '--text', 't'], ['external'], ['harnesses']]


def ancestors(*names):
    """This process, then `names` from its parent upward: pid -> (parent pid, exe name, creation time)."""
    pids = [os.getpid(), *range(1000, 1000 + len(names))]
    return {pid: (1000 + at, name, 100 - at) for at, (pid, name) in enumerate(zip(pids, ('python.exe', *names)))}


@pytest.fixture
def walk(monkeypatch):
    """`walk(*names)`: the gate's real walk over these processes; returns the calls (one per walk)."""
    monkeypatch.setattr(sessions_directory, '_markers_above', REAL_MARKERS)
    patch_all(monkeypatch, 'read_processes', lambda: None)

    def use(*names):
        calls = []
        table = ancestors(*names)
        monkeypatch.setattr(sessions_process_chain, '_ancestry', lambda: calls.append(1) or (table.get, True))
        return calls
    return use


CALLERS = {'thread id': (THREAD, ('pwsh.exe',)), 'empty session id': (SESSION, ('pwsh.exe',)),
           'process above': ({}, ('cmd.exe', 'codex.exe')), 'claude inside codex': ({}, ('claude.exe', 'codex.exe'))}


@pytest.mark.parametrize('caller', CALLERS)
@pytest.mark.parametrize('argv', REFUSED, ids=[' '.join(argv) or 'listing' for argv in REFUSED])
def test_other_verbs_refused(tmp_path, capsys, walk, argv, caller):
    env, above = CALLERS[caller]
    walk(*above)
    assert cli(tmp_path, *argv, **env) == 2
    assert CODEX_VERBS in capsys.readouterr().out


@pytest.mark.parametrize('argv', ALLOWED, ids=[' '.join(argv) for argv in ALLOWED])
def test_named_forms_pass_with_at_most_one_walk(tmp_path, capsys, walk, argv):
    calls = walk('cmd.exe', 'codex.exe')
    cli(tmp_path, *argv, **THREAD)
    assert CODEX_VERBS not in capsys.readouterr().out
    assert len(calls) <= 1


@pytest.mark.parametrize('argv', [['busy'], ['busy', '--json']], ids=' '.join)
def test_busy_reading_runs(tmp_path, walk, monkeypatch, argv):
    walk('cmd.exe', 'codex.exe')
    patch_all(monkeypatch, 'run_busy', lambda *args, **given: 0)
    assert cli(tmp_path, *argv, **THREAD) == 0


def test_claude_session_with_inherited_variables_passes(tmp_path, capsys, walk):
    """Claude Code started from a Codex shell keeps the variables; no Codex runs above it."""
    walk('bash.exe', 'claude.exe')
    cli(tmp_path, 'job', **THREAD)
    assert CODEX_VERBS not in capsys.readouterr().out


def test_node_running_the_npm_package_is_codex(tmp_path, capsys, walk, monkeypatch):
    walk('cmd.exe', 'node.exe')
    script = 'C:/npm/node_modules/@openai/codex/bin/codex.js'
    monkeypatch.setattr(sessions_process_chain, '_arguments', lambda pid: ['node.exe', script])
    assert cli(tmp_path, 'job') == 2
    assert CODEX_VERBS in capsys.readouterr().out
