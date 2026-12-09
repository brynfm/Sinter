"""`pi session lease` (j350 stage 2 spec D6, lease side): a live Pi session's lease keeps the on-demand local model server
it uses up, one lease per Pi process. Temp state only (conftest), test_pi_server's fake PC (processes, scripted server
records), the ancestor walk injected: never the machine's, but the POSIX reader's own check on POSIX."""
import json
import os
import re
import sys

import pytest

import outside_hook_core as core
import sessions
import sessions_external
import sessions_gpu as gpu
import sessions_pi_caller
import sessions_pi_identity
import sessions_pi_lease as lease
import sessions_pi_server as server
from helpers import NOW
from outside_cases import pi_env
from sessions_base import Refusal
from sessions_land_state import pid_view
from test_pi_server import FIRST_SERVER_PID, exits, is_up, key_of, opened, provider, record, set_up, start
from test_pi_server import ENV, machine  # noqa: F401 - machine: the fake PC fixture
from test_pi_server import lease as run_lease

CHAT = 'c0ffee00-1111-2222-3333-444455556666'
PI_PID, PI_START = 4242, 777
JOB = 'pi-session:4242:777'


def above():
    """This command's chain: itself, a shell, Pi, the terminal."""
    return [os.getpid(), 9000, PI_PID, 1]


def broken():
    raise OSError('no process snapshot')


@pytest.fixture
def pi(machine, monkeypatch):
    """The fake PC with Pi's process running; its start read as PI_START."""
    machine.running.add((PI_PID, PI_START))
    monkeypatch.setattr(lease, 'process_creation_time', lambda pid: PI_START if pid == PI_PID else None)
    return machine


def pi_shell(**changes):
    """A Pi tool shell's env: Pi's keys, its session file (header cwd = this project), SINTER_PI_PID."""
    return {**pi_env(CHAT), core.PI_PID_ENV: str(PI_PID), **changes}


def ask(capsys, name, ancestors=above, **env):
    assert lease.run_lease(pi_shell(**env), NOW, name, ancestors) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1, out
    return json.loads(out[0])


def refused(name, ancestors=above, **env):
    with pytest.raises(Refusal) as refusal:
        lease.run_lease(pi_shell(**env), NOW, name, ancestors)
    return str(refusal.value)


def answer(name, kind, line=None):
    return {'local': kind != 'local-false', 'leased': kind == 'leased', 'line': line, 'key': f'lease:{name}:{kind}'}


def session_lease(session=CHAT):
    return {'root': gpu.root_key(os.getcwd()), 'job': JOB, 'run': '', 'pid': None, 'start': None, 'keepUp': False,
            'session': session, 'piSession': True, 'sessionPid': PI_PID, 'sessionStart': PI_START, 'view': pid_view()}


def jobs(p):
    return [each['job'] for each in record(p)['leases']]


# -- the verb -------------------------------------------------------------------------------------------------------


def test_lease_verb(tmp_path, pi, capsys):
    p = set_up(provider())
    path = server.server_json(ENV, p.name)
    assert ask(capsys, 'anthropic') == answer('anthropic', 'local-false')
    assert ask(capsys, p.name) == answer(p.name, 'not-up', lease.NOT_UP_FOR_SESSION.format(provider=p.name))
    assert '`pi local start sinter-local`' in lease.NOT_UP_FOR_SESSION.format(provider=p.name)
    assert not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'provider': p.name, 'startedBy': 'run', 'starting': True, 'launcherPid': 150,
                                'launcherStart': 1500, 'view': pid_view(), 'leases': []}), encoding='utf-8')
    before = path.read_bytes()
    assert ask(capsys, p.name) == answer(p.name, 'starting', lease.STARTING_FOR_SESSION.format(provider=p.name))
    assert path.read_bytes() == before
    path.unlink()
    start(p, by='hand')
    before = path.read_bytes()
    assert lease.NOT_ABOVE.format(pid=PI_PID) == refused(p.name, lambda: [os.getpid(), 9000, 1])
    assert refused(p.name, broken).startswith(lease.WALK_FAILED.split('{')[0])
    assert refused(p.name, PI_SESSION_FILE=str(tmp_path / 'none.jsonl')) == sessions_pi_caller.PI_FIRST_MESSAGE
    assert path.read_bytes() == before
    assert ask(capsys, p.name) == answer(p.name, 'leased')
    assert record(p)['leases'] == [session_lease()]
    assert ask(capsys, p.name) == answer(p.name, 'leased')  # again: replaced, still one
    assert record(p)['leases'] == [session_lease()]


def test_lease_refuses_without_writing(tmp_path, pi, capsys, monkeypatch):
    """F4: the session = PI_SESSION_ID stripped, blank refused; SINTER_PI_PID ASCII digits > 0; a start that cannot
    be read; Claude Code markers: refused, nothing written."""
    p = set_up(provider())
    start(p, by='hand')
    path = server.server_json(ENV, p.name)
    before = path.read_bytes()
    for blank in ('', '   '):
        assert refused(p.name, PI_SESSION_ID=blank) == sessions_pi_caller.PI_NO_SESSION_ID
    assert refused(p.name, PI_SESSION_ID='a b') == sessions_pi_caller.PI_NO_SESSION_ID
    for bad in ('', '0', '-1', '42abc', '\uff14\uff12', '9' * 40):
        assert refused(p.name, SINTER_PI_PID=bad) == lease.NO_PI_PID, bad
    assert refused(p.name, CLAUDE_PID='100') == sessions_pi_caller.PI_BOTH_MARKERS
    monkeypatch.setattr(lease, 'process_creation_time', lambda pid: None)
    assert refused(p.name) == lease.NO_START.format(pid=PI_PID)
    assert path.read_bytes() == before
    monkeypatch.setattr(lease, 'process_creation_time', lambda pid: PI_START)
    assert ask(capsys, p.name, PI_SESSION_ID=f'  {CHAT} ') == answer(p.name, 'leased')
    assert record(p)['leases'] == [session_lease()]


def test_lease_route_and_parser(tmp_path, pi, capsys, monkeypatch):
    """M7: `pi session lease --provider P` reaches run_lease (call-time import); the default walk is the module's."""
    p = set_up(provider())
    start(p, by='hand')
    monkeypatch.setattr(lease, '_process_chain', above)
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), **pi_shell()}
    assert sessions.main(['pi', 'session', 'lease', '--provider', p.name], env, NOW) == 0
    assert json.loads(capsys.readouterr().out) == answer(p.name, 'leased')
    assert jobs(p) == [JOB]
    monkeypatch.setattr(lease, '_process_chain', lambda: [os.getpid(), 1])
    assert sessions.main(['pi', 'session', 'lease', '--provider', p.name], env, NOW) == 2
    assert capsys.readouterr().out.strip() == lease.NOT_ABOVE.format(pid=PI_PID)


# -- the walk (F3) --------------------------------------------------------------------------------------------------


def test_lease_walk_reads_parents_on_each_platform(monkeypatch):
    """Windows: sessions_pi_identity's snapshot walk; Linux and macOS: sessions_external._posix_parent hop by hop;
    another platform: an error, so a refusal (fail closed)."""
    parents = {os.getpid(): PI_PID, PI_PID: 1, 1: 0}
    monkeypatch.setattr(sessions_external, '_posix_parent', parents.get)
    monkeypatch.setattr(sessions_pi_identity, '_ancestor_pids', lambda: [os.getpid(), 7])
    for platform in ('linux', 'darwin'):
        assert lease._process_chain(platform) == [os.getpid(), PI_PID, 1]
    assert lease._process_chain('win32') == [os.getpid(), 7]
    with pytest.raises(OSError):
        lease._process_chain('sunos5')


@pytest.mark.skipif(sys.platform == 'win32', reason='the POSIX reader; Windows reads one snapshot')
def test_lease_walk_reaches_the_real_parent():
    assert lease._process_chain()[:2] == [os.getpid(), os.getppid()]


# -- liveness: the existing readers follow ----------------------------------------------------------------------------


def test_session_held():
    alive = {'piSession': True, 'sessionPid': os.getpid(), 'sessionStart': None, 'view': pid_view()}
    assert server._session_held(alive)
    assert not server._session_held({**alive, 'piSession': 'true'})
    assert not server._session_held({**alive, 'sessionPid': None})


def test_lease_survives_run_end(tmp_path, pi, capsys):
    p = set_up(provider())
    start(p, run_lease(tmp_path, 'j7'))
    assert ask(capsys, p.name)['leased']
    assert server.drop_lease(ENV, p.name, key_of(tmp_path, 'j7'), NOW, opened) == []
    assert is_up(p) and not exits(pi) and jobs(p) == [JOB]
    assert 'orphan' not in server.live_servers(ENV)[0].what


def test_lease_dies_with_process(tmp_path, pi, capsys):
    p = set_up(provider())
    start(p, run_lease(tmp_path, 'j7'))
    assert ask(capsys, p.name)['leased']
    server.drop_lease(ENV, p.name, key_of(tmp_path, 'j7'), NOW, opened)
    server.reconcile_local(ENV, NOW, opened)
    assert is_up(p) and not exits(pi)
    pi.running.discard((PI_PID, PI_START))  # Pi exits
    server.reconcile_local(ENV, NOW, opened)
    assert not is_up(p) and exits(pi) == [('exit', FIRST_SERVER_PID)]


def test_lease_provider_switch_local(tmp_path, pi, capsys):
    one, two = provider('local-a', 9931), provider('local-b', 9932)
    set_up(one, two)
    start(one, run_lease(tmp_path, 'j7'))
    assert ask(capsys, one.name)['leased']
    server.drop_lease(ENV, one.name, key_of(tmp_path, 'j7'), NOW, opened)  # its run ended: the lease keeps it up
    assert is_up(one)
    assert ask(capsys, two.name) == answer(two.name, 'not-up', lease.NOT_UP_FOR_SESSION.format(provider=two.name))
    assert not is_up(one) and exits(pi) == [('exit', FIRST_SERVER_PID)]


def test_lease_provider_switch_cloud(tmp_path, pi, capsys):
    p = set_up(provider())
    start(p, run_lease(tmp_path, 'j7'))
    assert ask(capsys, p.name)['leased']
    server.drop_lease(ENV, p.name, key_of(tmp_path, 'j7'), NOW, opened)
    assert ask(capsys, 'anthropic') == answer('anthropic', 'local-false')
    assert not is_up(p) and exits(pi) == [('exit', FIRST_SERVER_PID)]


def test_lease_switch_keeps_a_hand_started_server(tmp_path, pi, capsys):
    p = set_up(provider())
    start(p, by='hand')
    assert ask(capsys, p.name)['leased']
    assert ask(capsys, 'anthropic') == answer('anthropic', 'local-false')
    assert is_up(p) and not exits(pi) and record(p)['leases'] == []


def test_lease_retaken_after_restart(tmp_path, pi, capsys):
    p = set_up(provider())
    start(p, run_lease(tmp_path, 'j7'))
    assert ask(capsys, p.name)['leased']
    server.stop_server(ENV, p.name, NOW, lambda run: None)
    assert not is_up(p)
    start(p, run_lease(tmp_path, 'j8'))  # a run restarts it: a new record, no session lease
    assert jobs(p) == ['j8']
    assert ask(capsys, p.name) == answer(p.name, 'leased')
    assert jobs(p) == ['j8', JOB]
    server.drop_lease(ENV, p.name, key_of(tmp_path, 'j8'), NOW, opened)  # the run's end keeps P
    assert is_up(p) and jobs(p) == [JOB]


def test_two_processes_two_leases(tmp_path, pi, capsys, monkeypatch):
    """Key per process: another Pi process on the same row holds its own lease; neither replaces the other."""
    p = set_up(provider())
    start(p, by='hand')
    assert ask(capsys, p.name)['leased']
    pi.running.add((4343, 888))
    monkeypatch.setattr(lease, 'process_creation_time', lambda pid: {PI_PID: PI_START, 4343: 888}.get(pid))
    assert ask(capsys, p.name, lambda: [os.getpid(), 4343], SINTER_PI_PID='4343')['leased']
    assert jobs(p) == [JOB, 'pi-session:4343:888']
    assert re.fullmatch(r'pi-session:\d+:\d+', jobs(p)[1])
