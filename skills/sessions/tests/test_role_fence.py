"""j508 Task 4 fix round 1: the entry fence of grant, day, a due day roll and the coordinator queue forms (spec D7).
git silent -> the command's own database decides (T4-I1)."""
import json

import pytest

import role_identity as identity
import sessions
import sessions_day
from helpers import NOW, SID_C, alive, me, project
from sessions_base import Refusal
from test_role_claim import holder_c
from test_role_commands import CLAUDE_WALK, UNDER_CLAUDE, log_rows


def git_silent(monkeypatch):
    """git cannot name the main tree (missing, timed out, safe.directory refused): faked, never real git."""
    def silent(folder, timeout_s=5.0):
        raise identity.ProjectUnknown('git: timed out')
    monkeypatch.setattr(identity, 'project_db', silent)


def test_unbound_project_entry_powers_allowed_when_git_cannot_name_the_project(tmp_path, monkeypatch, capsys):
    """T4-I1, brief "no binding -> no-op": a due day roll, grant, day and the coordinator queue forms pass; nothing
    logged."""
    from test_day_roll import PLUS_TWO, ROLL, setting
    monkeypatch.setattr(sessions_day, 'LOCAL_ZONE', PLUS_TWO)
    setting(tmp_path)  # autonomous, a closed yesterday; terrain (SID_C, 102) holds the coordinator record, no binding
    git_silent(monkeypatch)
    terrain = me(tmp_path, sid=SID_C, pid=102)
    capsys.readouterr()
    assert sessions.run_day_roll(tmp_path, terrain, ROLL, as_json=True, state_of=alive) == 0
    assert json.loads(capsys.readouterr().out)['rolled'] is True
    assert sessions.run_grant(tmp_path, terrain, ROLL, 'ships', 1, 'hull', state_of=alive) == 0
    assert sessions.run_day(tmp_path, terrain, ROLL, 'set', at_once=2, state_of=alive) == 0
    assert sessions.run_queue(tmp_path, terrain, ROLL, 'guns', job='Sights', state_of=alive, work=True) == 0
    number = capsys.readouterr().out.split('Queued for guns as j')[1].split(':')[0]
    assert sessions.run_queue(tmp_path, terrain, ROLL, 'guns', state_of=alive) == 0
    assert 'Sights' in capsys.readouterr().out
    assert sessions.run_queue(tmp_path, terrain, ROLL, 'guns', drop=f'j{number}', state_of=alive) == 0
    assert log_rows(project(tmp_path)) == []


def test_bound_project_role_check_applies_when_git_cannot_name_the_project(tmp_path, monkeypatch):
    """T4-I1: a binding in the command's own database: the holder passes, a Codex worker with the holder's inherited
    env is refused (POWER_REFUSED), each logged."""
    found = holder_c(tmp_path, monkeypatch, walk=CLAUDE_WALK)
    git_silent(monkeypatch)
    terrain = me(tmp_path, sid=SID_C, pid=102)
    assert sessions.run_day(tmp_path, terrain, NOW, 'open', unlimited=True, state_of=alive) == 0
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: UNDER_CLAUDE)
    with pytest.raises(Refusal) as refused:
        sessions.run_grant(tmp_path, terrain, NOW, 'guns', 1, 'x', state_of=alive)
    assert str(refused.value).startswith('coordinator is held by')
    assert [row[0] for row in log_rows(found) if row[0].startswith('power')] == ['power allowed', 'power refused']
