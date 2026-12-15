"""j571 (j461 review S-I1): `background --hook` runs before the parser and `_dispatch`, so the Pi, Antigravity and
worker gates never judged it; its stdin `description` reached the board as a task line under any session id named.
Fix: the hook saves only for a caller the gates count as a Claude Code session (same functions, one walk)."""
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


def test_a_pi_worker_saves_nothing(tmp_path, monkeypatch):
    scene(tmp_path)
    monkeypatch.setattr(sessions_pi_identity, 'worker_refusal', lambda env, *a, **k: 'worker')
    assert run_as(tmp_path, monkeypatch, {}, {'claude'}) == 0
    assert saved(tmp_path) == ([], False)
