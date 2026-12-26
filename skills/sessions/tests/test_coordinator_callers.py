"""j260 D1 callers: every coordinator-only path proves the coordinator by process (coordinator_process), never by
environment alone. A forger sets the holder's CLAUDE_PID and conversation id from outside its process chain."""
import argparse

import pytest

import sessions
import sessions_advance
import sessions_coordination
import sessions_day
import sessions_park_verb
import sessions_external as external
import sessions_gpu
import sessions_key
import sessions_process_chain
import sessions_project_commands
import sessions_remote
import sessions_store as store
import sessions_usage
import sessions_work
from helpers import NOW, SID_A, SID_C, START, alive, coordinated, coordinator_file, crew, me, project, register_env
from sessions_base import Refusal
from sessions_coordination import BY_PROCESS, UNAVAILABLE_LINE

AT = '2026-10-06T19:00:00Z'
COORDINATORS_ONLY = 'is the coordinator, not this session. ' + BY_PROCESS  # _as_coordinator's refusal (spec D1)


@pytest.fixture(autouse=True)
def no_real_walk(monkeypatch):
    """A default bound to the real walker (I1) would read this machine's processes: fail loudly instead."""
    def walked(*_args, **_kwargs):
        pytest.fail('the real process chain was read: a gate bypassed sessions_coordination.CHAIN')
    monkeypatch.setattr(sessions_process_chain, 'chain_state', walked)


def setting(root, autonomous=False):
    """guns (A, 100), ships (B, 101), terrain (C, 102): terrain holds the coordinator role; p1 led by guns."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102)
    with sessions._writing(project(root)) as conn:
        if autonomous:
            store.set_setting(conn, 'mode', 'autonomous')
        store.new_project(conn, 'P1', store.party(conn, SID_A, None), '2026-10-01', None, '', AT, 'session')


def chain(monkeypatch, state):
    monkeypatch.setattr(sessions_coordination, 'CHAIN', lambda pid, caller: state)


def terrain(root):
    """The holder's environment: the coordinator's own, or a forger's copy of it."""
    return me(root, sid=SID_C, pid=102)


# (verb, call, the refusal it gives a forged pid): `usage` = budget, the coordinator's usage ledger (`usage` itself is
# any session's reading); gpu free rides _as_coordinator (m5); external add reads module CHAIN (no in_chain given).
FORGED = [
    ('grant', lambda root: sessions_day.run_grant(root, terrain(root), NOW, 'guns', 1, 'j1', state_of=alive),
     COORDINATORS_ONLY),
    ('day', lambda root: sessions_day.run_day(root, terrain(root), NOW, 'open', unlimited=True, state_of=alive),
     COORDINATORS_ONLY),
    ('plan', lambda root: sessions_advance.run_plan(root, terrain(root), NOW, 'list', state_of=alive),
     COORDINATORS_ONLY),
    ('advance', lambda root: sessions_advance.run_advance(root, terrain(root), NOW, state_of=alive),
     COORDINATORS_ONLY),
    ('usage', lambda root: sessions_usage.run_budget(root, terrain(root), NOW, 40.0, None, AT, state_of=alive),
     COORDINATORS_ONLY),
    ('remote', lambda root: sessions_remote.run_remote(root, terrain(root), NOW, 'on', state_of=alive),
     COORDINATORS_ONLY),
    ('park', lambda root: sessions_park_verb.run_park(root, terrain(root), NOW, 'guns', 'x', None, False, state_of=alive),
     'Only the coordinator parks another session'),
    ('key', lambda root: sessions_key.run_key(root, terrain(root), NOW, 'ships', 'on', state_of=alive),
     sessions_key.WHO_MAY),
    ('project-command', lambda root: sessions_project_commands.run_project(root, terrain(root), NOW, ['p1', 'drop'],
                                                                           state_of=alive),
     'only guns or the coordinator changes it'),
    ('gpu-free', lambda root: sessions_gpu.run_gpu(root, terrain(root), NOW,
                                                   argparse.Namespace(gpu_verb='free', job=None), state_of=alive),
     COORDINATORS_ONLY),
    ('external-add', lambda root: external.run_external(root, terrain(root), NOW, 'add', 'antigravity:x',
                                                        state_of=alive),
     external.ADMIN_ONLY),
]


@pytest.mark.parametrize('call, refusal', [case[1:] for case in FORGED], ids=[case[0] for case in FORGED])
def test_forged_pid_refused(tmp_path, monkeypatch, call, refusal):
    setting(tmp_path, autonomous=True)  # key: a change by the coordinator only in mode autonomous
    chain(monkeypatch, False)
    with pytest.raises(Refusal) as refused:
        call(tmp_path)
    assert refusal in str(refused.value)


@pytest.mark.parametrize('call', [case[1] for case in FORGED[:2]], ids=[case[0] for case in FORGED[:2]])
def test_forged_pid_refused_when_git_cannot_name_the_project(tmp_path, monkeypatch, call):
    """j508 D7 (T4-I1, I2): the role fence runs first; git silent in a project with no binding -> the fence reads the
    command's own db and passes; the mirror refuses the forged pid with its reason line, never NO_PROJECT."""
    import role_identity

    def git_silent(folder, timeout_s=5.0):
        raise role_identity.ProjectUnknown('git: timed out')
    setting(tmp_path, autonomous=True)
    chain(monkeypatch, False)
    monkeypatch.setattr(role_identity, 'project_db', git_silent)
    with pytest.raises(Refusal) as refused:
        call(tmp_path)
    assert COORDINATORS_ONLY in str(refused.value) and 'git did not answer' not in str(refused.value)


def honest_grant(root):
    assert sessions_day.run_day(root, terrain(root), NOW, 'open', unlimited=True, state_of=alive) == 0
    return sessions_day.run_grant(root, terrain(root), NOW, 'guns', 1, 'attachments tasks 5-7', state_of=alive)


def test_honest_coordinator_grant_passes(tmp_path, capsys):
    setting(tmp_path)
    assert honest_grant(tmp_path) == 0
    assert sessions.load_coordinator(project(tmp_path)).grants[0].session_id == SID_A
    assert UNAVAILABLE_LINE not in capsys.readouterr().err


def test_unavailable_chain_grant_passes_with_line(tmp_path, monkeypatch, capsys):
    setting(tmp_path)
    chain(monkeypatch, None)
    assert honest_grant(tmp_path) == 0
    assert capsys.readouterr().err.count(UNAVAILABLE_LINE) == 1


def test_unavailable_chain_external_add_refused(tmp_path, monkeypatch):
    setting(tmp_path)
    chain(monkeypatch, None)
    with pytest.raises(Refusal) as refused:
        external.run_external(tmp_path, terrain(tmp_path), NOW, 'add', 'antigravity:x', state_of=alive)
    assert str(refused.value) == external.ADMIN_ONLY


@pytest.mark.parametrize('drop', [None, 'j1'], ids=['listing', 'drop'])
def test_run_queue_forged_coordinator_pid_takes_no_coordinator_branch(tmp_path, monkeypatch, drop):
    setting(tmp_path)
    chain(monkeypatch, False)
    with pytest.raises(Refusal) as refused:
        sessions_work.run_queue(tmp_path, terrain(tmp_path), NOW, 'guns', drop=drop, state_of=alive)
    assert str(refused.value) == ("Listing a queue and --drop are the coordinator's, and terrain is the coordinator, "
                                  f'not this session. {BY_PROCESS} To file work for another session: queue SESSION '
                                  '--job "<one line>" (--text-file for the rest).')  # final review M2


def test_register_coordinator_forged_holder_pid_refused(tmp_path, monkeypatch, capsys):
    setting(tmp_path)
    chain(monkeypatch, False)
    assert sessions.run_register(tmp_path, register_env(tmp_path, sid=SID_C, pid=102), NOW,
                                 'Coordinator: paces the others.', True, state_of=alive) == 2
    assert "terrain is this project's coordinator and is running: only one at a time." in capsys.readouterr().out


def test_unavailable_chain_register_coordinator_refused(tmp_path, monkeypatch, capsys):
    setting(tmp_path)
    chain(monkeypatch, None)
    assert sessions.run_register(tmp_path, register_env(tmp_path, sid=SID_C, pid=102), NOW,
                                 'Coordinator: paces the others.', True, state_of=alive) == 2
    assert "terrain is this project's coordinator and is running: only one at a time." in capsys.readouterr().out


def test_unavailable_chain_run_queue_takes_coordinator_branch(tmp_path, monkeypatch, capsys):
    setting(tmp_path)
    chain(monkeypatch, None)
    assert sessions_work.run_queue(tmp_path, terrain(tmp_path), NOW, 'guns', state_of=alive) == 0
    assert capsys.readouterr().err.count(UNAVAILABLE_LINE) == 1

def test_refusal_says_checked_by_process(tmp_path, monkeypatch):
    setting(tmp_path)
    chain(monkeypatch, False)
    assert BY_PROCESS == "(checked by process: run it from the coordinator's own session)"
    with pytest.raises(Refusal) as refused:
        sessions_day.run_grant(tmp_path, terrain(tmp_path), NOW, 'guns', 1, 'j1', state_of=alive)
    assert str(refused.value) == ("day and grant are the coordinator's, and terrain is the coordinator, not this "
                                  f'session. {BY_PROCESS}')
