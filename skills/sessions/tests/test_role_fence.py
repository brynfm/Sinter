"""j508 Task 4 fix round 1: the entry fence of grant, day, a due day roll and the coordinator queue forms (spec D7).
git silent -> the command's own database decides (T4-I1)."""
import json

import pytest

import role_identity as identity
import sessions
import sessions_day
import sessions_role as role
import sessions_role_store as roles
import sessions_work
from helpers import NOW, SID_B, SID_C, alive, me, project
from sessions_base import Refusal
from sessions_files import _writing
from test_day_roll import PLUS_TWO, ROLL, setting as day_setting
from test_role_claim import CODEX_WALK, add_guns, holder_c
from test_role_commands import CLAUDE_WALK, SHELL_WALK, UNDER_CLAUDE, Console, log_rows, move


def git_silent(monkeypatch):
    """git cannot name the main tree (missing, timed out, safe.directory refused): faked, never real git."""
    def silent(folder, timeout_s=5.0):
        raise identity.ProjectUnknown('git: timed out')
    monkeypatch.setattr(identity, 'project_db', silent)


def test_unbound_project_entry_powers_allowed_when_git_cannot_name_the_project(tmp_path, monkeypatch, capsys):
    """T4-I1, brief "no binding -> no-op": a due day roll, grant, day and the coordinator queue forms pass; nothing
    logged."""
    monkeypatch.setattr(sessions_day, 'LOCAL_ZONE', PLUS_TWO)
    day_setting(tmp_path)  # autonomous, a closed yesterday; terrain (SID_C, 102) holds the coordinator record, no binding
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


ENTRY = {'grant': lambda root, env: sessions.run_grant(root, env, ROLL, 'guns', 1, 'x', state_of=alive),
         'day': lambda root, env: sessions.run_day(root, env, ROLL, 'open', unlimited=True, state_of=alive),
         'day roll': lambda root, env: sessions.run_day_roll(root, env, ROLL, as_json=True, state_of=alive),
         'queue listing': lambda root, env: sessions.run_queue(root, env, ROLL, 'guns', state_of=alive)}


def bound_due_roll(tmp_path, monkeypatch, walk):
    """terrain (SID_C, 102) holds coordinator (binding and record) in an autonomous project whose day roll is due."""
    monkeypatch.setattr(sessions_day, 'LOCAL_ZONE', PLUS_TWO)
    day_setting(tmp_path)
    return holder_c(tmp_path, monkeypatch, walk=walk, record=False)


def refused_text(found):
    with _writing(found) as conn:
        held = roles.binding(conn, 'coordinator')
    return role.POWER_REFUSED.format(role='coordinator', member=held.holder, harness='claude', time=held.since)


def powers(found):
    return [row[0] for row in log_rows(found) if row[0].startswith('power')]


@pytest.mark.parametrize('call', list(ENTRY)[:3])
def test_stale_codex_chat_grant_day_and_day_roll_power_refused(tmp_path, monkeypatch, call):
    """T4-I2 (brief T6): walk [codex], no Claude env, no member row: the role fence answers first, as at queue
    (POWER_REFUSED and a 'power refused' row), never the session check's env line; nothing written."""
    found = bound_due_roll(tmp_path, monkeypatch, CODEX_WALK)
    before = sessions.load_coordinator(found).data
    with pytest.raises(Refusal) as refused:
        ENTRY[call](tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path)})
    assert str(refused.value) == refused_text(found)
    assert powers(found) == ['power refused'] and sessions.load_coordinator(found).data == before


def test_entry_fences_never_ask_the_owner_for_a_code(tmp_path, monkeypatch):
    """T4-I2: owner proof is for owner commands only. A plain terminal whose console would type the right code: grant,
    day, a due day roll and the queue listing are refused (POWER_REFUSED, logged); the console is never opened."""
    found = bound_due_roll(tmp_path, monkeypatch, SHELL_WALK)
    opened = []
    monkeypatch.setattr(identity, 'open_console', lambda: opened.append(True) or Console())
    for call in ENTRY.values():
        with pytest.raises(Refusal) as refused:
            call(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path)})
        assert str(refused.value) == refused_text(found)
    assert opened == [] and powers(found) == ['power refused'] * len(ENTRY)


QUEUE_FORMS = {'listing': {}, '--drop': {'drop': 'j1'}, 'filing for a session': {'job': 'Fit the gun', 'work': True}}


def worker_under_the_holder(tmp_path, monkeypatch, found, form):
    """P-I5: a Codex worker under the Claude holder (walk [codex, claude]) with the holder's inherited
    CLAUDE_CODE_SESSION_ID and CLAUDE_PID: the mirror passes."""
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: UNDER_CLAUDE)
    return me(tmp_path, sid=SID_C, pid=102)


def former_holder(tmp_path, monkeypatch, found, form):
    """terrain after the seat moved to guns. Its filing under its own session id is a peer filing (D3: filed as
    today); the coordinator filing form is the one from no session."""
    move(found, add_guns(found))
    terrain = me(tmp_path, sid=SID_C, pid=102)
    if 'job' in form:
        del terrain['CLAUDE_CODE_SESSION_ID']
    return terrain


QUEUE_CALLERS = {'inherited-env worker': worker_under_the_holder, 'former holder': former_holder}


@pytest.mark.parametrize('form', list(QUEUE_FORMS))
@pytest.mark.parametrize('who', list(QUEUE_CALLERS))
def test_queue_coordinator_forms_power_refused_for_inherited_env_worker_and_former_holder(tmp_path, monkeypatch,
                                                                                        who, form):
    """T4-I5 (brief T6, P-I5): the holder files j1 for ships (allowed); then the caller's listing, --drop or filing for
    a session: exact POWER_REFUSED, a 'power refused' row, nothing written. The worker's filing passes the mirror
    (coordinator_process proves the holder's process): only the late queue fence refuses it."""
    found = holder_c(tmp_path, monkeypatch)
    terrain = me(tmp_path, sid=SID_C, pid=102)
    assert sessions.run_queue(tmp_path, terrain, NOW, 'ships', job='Sights', state_of=alive, work=True) == 0
    real, proven = sessions_work.coordinator_process, []

    def spied(*args, **named):
        proven.append(real(*args, **named))
        return proven[-1]
    monkeypatch.setattr(sessions_work, 'coordinator_process', spied)
    env = QUEUE_CALLERS[who](tmp_path, monkeypatch, found, QUEUE_FORMS[form])
    before = sessions.load_coordinator(found).data
    assert [item['id'] for item in before['queue'][SID_B]['items']] == [1]
    with _writing(found) as conn:
        seat_before = roles.binding(conn, 'coordinator')
    with pytest.raises(Refusal) as refused:
        sessions.run_queue(tmp_path, env, NOW, 'ships', state_of=alive, **QUEUE_FORMS[form])
    assert str(refused.value) == refused_text(found)
    assert powers(found) == ['power allowed', 'power refused']
    assert proven == ([True] if (who, form) == ('inherited-env worker', 'filing for a session') else [])
    with _writing(found) as conn:
        assert roles.binding(conn, 'coordinator') == seat_before
    assert sessions.load_coordinator(found).data == before
