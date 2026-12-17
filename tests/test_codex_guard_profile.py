"""harness/antigravity/guard.py Profile seam (j637 T2): judge() threads a Profile through G7 and the runner-program
recursion; AG = today's policy, the default. Raw and segment rules are the hooks a Codex profile fills later."""
import dataclasses
import importlib.util

import pytest

from helpers import ROOT

GUARD_PATH = ROOT / 'harness' / 'antigravity' / 'guard.py'
_spec = importlib.util.spec_from_file_location('guard', GUARD_PATH)
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)

AG_REINSTALL = 'python sinter.py install --harness antigravity --apply'


@pytest.fixture
def home(tmp_path):
    folder = tmp_path / 'home'
    folder.mkdir()
    return folder


def payload(command, key='command', **extra):
    return {'toolCall': {'name': 'run_command', 'args': {key: command}}, **extra}


def stub(**changes):
    return dataclasses.replace(guard.AG, name='stub', **changes)


def test_default_profile_is_ag(home):
    commands = [
        ('python', 'G1'), ('find / -name x', 'G5'), ('python x/sessions.py status', 'G7'),
        ('export CLAUDE_PID=1', 'G8'), ('agentapi list', 'G9'), ('cat ~/.claude/.credentials.json', 'G10'),
        ('python ~/.claude/skills/sessions/sessions.py pi models budget openrouter --monthly 50', 'G11'),
        ('python x/sessions.py inbox', None), ('git status', None), ('ls -la', None)]
    for command, rule in commands:
        said = guard.judge(payload(command), home.as_posix())
        assert said == guard.judge(payload(command), home.as_posix(), profile=guard.AG), command
        assert (said is None) == (rule is None), (command, said)


def test_raw_rule_called_after_g10_g11(home):
    profile = stub(raw_rules=(lambda command, cwd, home_text, windows: 'RAW' if 'zz' in command else None,))
    assert guard.judge(payload('echo zz'), home.as_posix(), profile=profile) == 'RAW'
    said = guard.judge(payload('cat ~/.claude/.credentials.json zz'), home.as_posix(), profile=profile)
    assert said == guard.judge(payload('cat ~/.claude/.credentials.json'), home.as_posix()), said
    assert said != 'RAW'


def test_segment_rule_reaches_runner_programs(home):
    profile = stub(segment_rules=(lambda argv, windows: 'SEG' if argv[:1] == ['zz'] else None,))
    for command in ['zz', 'bash -c "zz"', 'echo zz | sh']:
        assert guard.judge(payload(command), home.as_posix(), profile=profile) == 'SEG', command
    for command in ['cmd /c zz', 'powershell -Command zz', '& zz']:
        assert guard.judge(payload(command), home.as_posix(), 'win32', profile) == 'SEG', command
    assert guard.judge(payload('echo zz'), home.as_posix(), profile=profile) is None


def test_sessions_policy_threaded(home):
    profile = stub(sessions_allowed=lambda verb, rest: False, sessions_text='NOPE')
    for command in ['python x/sessions.py inbox', 'bash -c "python x/sessions.py inbox"',
                    'echo "python x/sessions.py inbox" | sh']:
        assert guard.judge(payload(command), home.as_posix(), profile=profile) == 'NOPE', command
        assert guard.judge(payload(command), home.as_posix()) is None, command
    for command in ['python x/sessions.py inbox', 'powershell -Command "python x/sessions.py inbox"']:
        assert guard.judge(payload(command), home.as_posix(), 'win32', profile) == 'NOPE', command


def test_part_text_per_profile(home, monkeypatch):
    monkeypatch.setattr(guard, 'MISSING_PART', 'guard_requests')
    said = guard.judge(payload('ls'), home.as_posix(), profile=stub(reinstall='REINSTALL-X'))
    assert 'guard_requests.py' in said and 'REINSTALL-X' in said, said
    said = guard.judge(payload('ls'), home.as_posix())
    assert 'guard_requests.py' in said and AG_REINSTALL in said, said
    assert guard.part_missing_text(guard.AG) == said
    monkeypatch.setattr(guard, 'MISSING_PART', None)
    assert guard.part_missing_text(guard.AG) is None


def test_dialect_required_fails_closed(home, monkeypatch):
    monkeypatch.setattr(guard, 'DIALECT_LOADED', False)
    said = guard.judge(payload('ls'), home.as_posix(), profile=stub(dialect_required=True, reinstall='REINSTALL-X'))
    assert 'guard_windows.py' in said and 'REINSTALL-X' in said, said
    assert guard.judge(payload('ls'), home.as_posix()) is None  # AG: F1 unchanged, a missing dialect is not judge's
