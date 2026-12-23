"""j571 (j461 review S-I1): `background --hook` runs before the parser and `_dispatch`, so the Pi, Antigravity and
worker gates never judged it; its stdin `description` reached the board as a task line under any session id named.
Fix: the hook saves only for a caller the gates count as a Claude Code session (same functions, one walk)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

import sessions_directory
import sessions_pi_identity
from test_background_busy import SHELL, scene, ships, stop_hook
from helpers import NOW

TAINTED = dict(SHELL, description='PRIVATE TEXT FROM A RAISED CHAT')


def saved(root):
    row = ships(root)
    return row['background'], row['isBusy']


def run_as(root, monkeypatch, extra_env, markers=frozenset()):
    monkeypatch.setattr(sessions_directory, '_markers_above', lambda: set(markers))
    real = stop_hook.__globals__['sessions'].main

    def with_env(argv, env, at):
        return real(argv, {**env, **extra_env}, at)
    monkeypatch.setattr(stop_hook.__globals__['sessions'], 'main', with_env)
    return stop_hook(root, monkeypatch, [TAINTED], NOW)


def test_control_a_claude_code_stop_still_saves(tmp_path, monkeypatch):
    scene(tmp_path)
    assert run_as(tmp_path, monkeypatch, {}, {'claude'}) == 0
    lines, busy = saved(tmp_path)
    assert busy is True and any('PRIVATE TEXT' in str(line) for line in lines)


def test_a_pi_shell_saves_nothing(tmp_path, monkeypatch):
    scene(tmp_path)
    assert run_as(tmp_path, monkeypatch, {'PI_CODING_AGENT': '1', 'PI_SESSION_ID': 'abc'}) == 0
    assert saved(tmp_path) == ([], False)


def test_a_pi_shell_with_its_env_dropped_saves_nothing(tmp_path, monkeypatch):
    scene(tmp_path)
    assert run_as(tmp_path, monkeypatch, {}, {'pi'}) == 0
    assert saved(tmp_path) == ([], False)


def test_an_antigravity_chat_saves_nothing(tmp_path, monkeypatch):
    scene(tmp_path)
    assert run_as(tmp_path, monkeypatch, {'ANTIGRAVITY_CONVERSATION_ID': 'c1'}) == 0
    assert saved(tmp_path) == ([], False)


def test_an_agy_above_saves_nothing_even_with_claude_above(tmp_path, monkeypatch):
    scene(tmp_path)
    assert run_as(tmp_path, monkeypatch, {}, {'agy', 'claude'}) == 0
    assert saved(tmp_path) == ([], False)


def test_claude_code_in_an_antigravity_terminal_still_saves(tmp_path, monkeypatch):
    """The gate's own rule (j215 D3): ANTIGRAVITY_ keys with Claude Code above and no agy = a Claude session."""
    scene(tmp_path)
    assert run_as(tmp_path, monkeypatch, {'ANTIGRAVITY_EDITOR': '1'}, {'claude'}) == 0
    assert saved(tmp_path)[1] is True


@pytest.mark.parametrize('env, above, saves', [
    ({'CODEX_THREAD_ID': 't1'}, set(), False), ({}, {'codex', 'claude'}, False),
    ({'CODEX_THREAD_ID': 't1'}, {'claude'}, True)], ids=['codex shell', 'codex above', 'claude from a codex shell'])
def test_a_codex_chat_saves_nothing(tmp_path, monkeypatch, env, above, saves):
    scene(tmp_path)
    assert run_as(tmp_path, monkeypatch, env, above) == 0
    assert saved(tmp_path)[1] is saves


def test_a_pi_worker_saves_nothing(tmp_path, monkeypatch):
    scene(tmp_path)
    monkeypatch.setattr(sessions_pi_identity, 'worker_refusal', lambda env, *a, **k: 'worker')
    assert run_as(tmp_path, monkeypatch, {}, {'claude'}) == 0
    assert saved(tmp_path) == ([], False)


# -- j571 task review R-M5 ------------------------------------------------------------------------------------------

def test_a_project_not_set_up_never_runs_the_check(tmp_path, monkeypatch):
    """Review m8: the Stop hook runs in every project; only a set-up one pays the check's imports and walk."""
    import sessions_background
    monkeypatch.setattr(sessions_background, 'claude_code_caller', lambda env: pytest.fail('check ran'))
    assert stop_hook(tmp_path, monkeypatch, [TAINTED], NOW) == 0  # no agreement under tmp_path: nothing set up


def test_a_gate_function_that_raises_saves_nothing(tmp_path, monkeypatch):
    import sessions_pi_caller

    def broken(env, markers):
        raise RuntimeError('walk failed')
    scene(tmp_path)
    monkeypatch.setattr(sessions_pi_caller, 'pi_context', broken)
    assert run_as(tmp_path, monkeypatch, {}, {'claude'}) == 0
    assert saved(tmp_path) == ([], False)


def test_claude_code_started_from_a_pi_shell_saves_nothing(tmp_path, monkeypatch):
    scene(tmp_path)
    assert run_as(tmp_path, monkeypatch, {}, {'pi', 'claude'}) == 0
    assert saved(tmp_path) == ([], False)


def test_the_check_imports_load_in_a_fresh_process():
    """The hook's fast path loads its module alone, then the check's lazy imports: a cycle there would make every
    caller False (no background lines for anyone), silently. Same for the S-M3 lazy imports."""
    skill = Path(__file__).resolve().parent.parent / 'skill'
    code = ('import sessions_background, functools\n'
            'import sessions_directory, sessions_pi_caller, sessions_pi_identity\n'
            'import sessions_fold, sessions_coordinator_store, sessions_sender_check\n'
            'print("ok")\n')
    ran = subprocess.run([sys.executable, '-c', code], cwd=skill, capture_output=True, text=True, timeout=60,
                         env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
    assert (ran.returncode, ran.stdout.strip()) == (0, 'ok'), ran.stderr
