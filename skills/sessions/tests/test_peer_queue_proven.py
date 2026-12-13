"""j260 spec D3: a session that is not the coordinator files queued work only as itself, proven by process
(own_process) and by conversation; a forged CLAUDE_PID or conversation id files nothing. With spec D1 on the
coordinator branch, a forger of the coordinator's environment is admitted by neither branch."""
import pytest

import sessions_coordination
import sessions_process_chain
import sessions_work
from helpers import NOW, SID_A, SID_B, SID_C, SID_D, START, alive, coordinated, coordinator_file, crew, jobs_of, me, \
    project, put_file
from sessions_base import Refusal
from sessions_coordination import UNAVAILABLE_LINE

REFUSED = ('queue files work as a running session of this project: run it from that session (outside agents: '
           'sessions.py send --external).')  # spec D3, verbatim


@pytest.fixture(autouse=True)
def no_real_walk(monkeypatch):
    """A gate bypassing the seam would read this machine's processes: fail loudly instead."""
    def walked(*_args, **_kwargs):
        pytest.fail('the real process chain was read: a gate bypassed sessions_coordination.CHAIN')
    monkeypatch.setattr(sessions_process_chain, 'chain_state', walked)


def setting(root):
    """guns (A, 100), ships (B, 101), terrain (C, 102) running; terrain holds the coordinator role."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102)


def chain(monkeypatch, state):
    monkeypatch.setattr(sessions_coordination, 'CHAIN', lambda pid, caller: state)


def without_record(root, monkeypatch, pid=None):
    """guns' conversation id, but no CLAUDE_PID naming a record: the folder is the working directory."""
    monkeypatch.chdir(project(root))
    env = {'CLAUDE_CONFIG_DIR': str(root), 'CLAUDE_CODE_SESSION_ID': SID_A}
    if pid is not None:
        env['CLAUDE_PID'] = str(pid)
    return env


def file_for(root, env, session='ships'):
    return sessions_work.run_queue(root, env, NOW, session, job='Sights', state_of=alive, work=True)


def refused(root, env, session='ships'):
    with pytest.raises(Refusal) as refusal:
        file_for(root, env, session)
    assert str(refusal.value) == REFUSED
    assert jobs_of(root) == []


def test_queue_real_id_no_own_record_refused(tmp_path, monkeypatch):
    setting(tmp_path)
    refused(tmp_path, without_record(tmp_path, monkeypatch, pid=999))


def test_queue_own_running_chain_false_refused(tmp_path, monkeypatch):
    setting(tmp_path)
    chain(monkeypatch, False)  # guns' record runs, but this process is outside its chain
    refused(tmp_path, me(tmp_path))


def test_queue_conversation_mismatch_refused(tmp_path):
    setting(tmp_path)
    put_file(tmp_path, SID_B, 'Ships.')
    refused(tmp_path, me(tmp_path, sid=SID_B, pid=100), session='guns')  # guns' process, ships' conversation id


def test_queue_honest_peer_files_with_sender_proven(tmp_path, capsys):
    setting(tmp_path)
    assert file_for(tmp_path, me(tmp_path)) == 0
    [job] = jobs_of(tmp_path)
    assert (job['origin_id'], job['origin_name'], job['owner_name']) == (SID_A, 'guns', 'ships')
    assert UNAVAILABLE_LINE not in capsys.readouterr().err


def test_queue_chain_unavailable_conversation_mismatch_refused(tmp_path, monkeypatch):
    setting(tmp_path)
    chain(monkeypatch, None)  # spec D3: env identity, the conversation match still applies
    put_file(tmp_path, SID_B, 'Ships.')
    refused(tmp_path, me(tmp_path, sid=SID_B, pid=100), session='guns')


def test_queue_after_clear_record_id_in_former_ids_accepted(tmp_path):
    setting(tmp_path)  # process 100's record still names conversation A
    put_file(tmp_path, SID_D, 'Guns.', formerIds=[SID_A])  # guns ran /clear: its file is under D now
    assert file_for(tmp_path, me(tmp_path, sid=SID_D, pid=100)) == 0
    [job] = jobs_of(tmp_path)
    assert job['origin_id'] == SID_D


def test_queue_chain_unavailable_files_by_env_with_line(tmp_path, monkeypatch, capsys):
    setting(tmp_path)
    chain(monkeypatch, None)
    assert file_for(tmp_path, me(tmp_path)) == 0
    [job] = jobs_of(tmp_path)
    assert job['origin_id'] == SID_A
    assert capsys.readouterr().err.count(UNAVAILABLE_LINE) == 1


def test_queue_own_none_chain_none_refused_no_crash(tmp_path, monkeypatch):
    setting(tmp_path)

    def read(pid, caller):
        pytest.fail('CHAIN read although the caller has no own record')
    monkeypatch.setattr(sessions_coordination, 'CHAIN', read)
    refused(tmp_path, without_record(tmp_path, monkeypatch))


def test_run_queue_forged_coordinator_pid_admitted_by_neither_branch(tmp_path, monkeypatch):
    setting(tmp_path)
    chain(monkeypatch, False)  # terrain's CLAUDE_PID and conversation id, set from outside its process chain
    refused(tmp_path, me(tmp_path, sid=SID_C, pid=102), session='guns')
