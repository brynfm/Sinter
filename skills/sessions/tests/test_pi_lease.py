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
import sessions_directory
import sessions_gpu as gpu
import sessions_outside
import sessions_pi_caller
import sessions_pi_identity
import sessions_pi_lease as lease
import sessions_pi_local_cli as local_cli
import sessions_pi_server as server
import sessions_pi_state
import sessions_process_chain
from helpers import NOW, SID_B
from outside_cases import pi_env
from sessions_base import Refusal, process_creation_time
from sessions_land_state import pid_view
from sessions_pi_state import MODELS_DAMAGED, MODELS_FILE, state_dir
from test_pi_local_cli import pi_local, run_on_server, runner_killer, session_stop
from test_pi_server import FIRST_SERVER_PID, exits, hold_lock, is_up, key_of, opened, provider, record, set_up, start
from test_pi_server import ENV, machine  # noqa: F401 - machine: the fake PC fixture
from test_pi_server import lease as worker_lease  # a worker run's Lease; lease.run_lease is the verb

CHAT = 'c0ffee00-1111-2222-3333-444455556666'
PI_PID, PI_START = 4242, 777
JOB = 'pi-session:4242:777'
SECOND = 'local-b'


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


def answer(name, kind, line=None, pending=False):
    return {'local': kind != 'local-false', 'leased': kind == 'leased', 'pending': pending, 'line': line,
            'key': f'lease:{name}:{kind}'}


def session_lease(session=CHAT):
    return {'root': gpu.root_key(os.getcwd()), 'job': JOB, 'run': '', 'pid': None, 'start': None, 'keepUp': False,
            'session': session, 'piSession': True, 'sessionPid': PI_PID, 'sessionStart': PI_START, 'view': pid_view()}


def two_providers():
    """P and a second provider SECOND; returns P."""
    return set_up(provider(), provider(SECOND, 9932, health_seconds=1, stop_grace_seconds=0))


def second_holding_mine():
    """SECOND up, hand-started, holding this Pi process's lease: its record scripted (the fake PC runs one server
    through acquire). Returns its server.json."""
    path = server.server_json(ENV, SECOND)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'provider': SECOND, 'startedBy': 'hand', 'pid': 250, 'start': 2500, 'view': pid_view(),
                                'leases': [session_lease()]}), encoding='utf-8')
    return path


def unchanged(*paths):
    """Each file's bytes now; call the result to assert none changed."""
    before = [path.read_bytes() for path in paths]
    return lambda: [path.read_bytes() for path in paths] == before


def jobs(p):
    return [each['job'] for each in record(p)['leases']]


# -- the verb -------------------------------------------------------------------------------------------------------


def test_lease_on_a_hold_marker_is_not_up(tmp_path, pi, capsys):
    """j681 P2: a hold marker (a program Sinter did not start holds the port) is no server to lease: not-up, the
    marker untouched."""
    p = two_providers()
    path = server.server_json(ENV, p.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'provider': p.name, 'portHeld': True, 'view': pid_view(), 'baseUrl': p.base_url,
                                'since': '2026-12-18T00:00:00Z',
                                'holder': {'root': '', 'session': '', 'job': '', 'what': f'server {p.name}'}}),
                    encoding='utf-8')
    same = unchanged(path)
    assert ask(capsys, p.name) == answer(p.name, 'not-up', lease.NOT_UP_FOR_SESSION.format(provider=p.name))
    assert same()


def test_lease_verb(tmp_path, pi, capsys):
    p = two_providers()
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
    same = unchanged(path, second_holding_mine())  # M1: a refusal drops no lease of this process elsewhere either
    assert lease.NOT_ABOVE.format(pid=PI_PID) == refused(p.name, lambda: [os.getpid(), 9000, 1])
    assert refused(p.name, broken).startswith(lease.WALK_FAILED.split('{')[0])
    assert same()
    assert ask(capsys, p.name) == answer(p.name, 'leased')
    assert record(p)['leases'] == [session_lease()] and jobs(provider(SECOND)) == []
    assert ask(capsys, p.name) == answer(p.name, 'leased')  # again: replaced, still one
    assert record(p)['leases'] == [session_lease()]


def test_lease_before_the_first_message(tmp_path, pi, capsys):
    """Final review I1: Pi writes its session file at the first persisted message, after session_start (and maybe
    after the first before_agent_start): a path set but not on disk, or empty (--no-session) -> the project from this
    command's cwd (the hook's rule, ruling T7-d), so a fresh session holds its lease from session_start."""
    p = two_providers()
    start(p, by='hand')
    for file in (str(tmp_path / 'none.jsonl'), '', '   '):
        assert ask(capsys, p.name, PI_SESSION_FILE=file) == answer(p.name, 'leased'), file
        assert record(p)['leases'] == [session_lease()], file


def test_lease_refuses_without_writing(tmp_path, pi, capsys, monkeypatch):
    """F4: the session = PI_SESSION_ID stripped, blank refused; SINTER_PI_PID ASCII digits > 0; a start that cannot
    be read; Claude Code markers: refused, nothing written (M1: on P, nor this process's lease on another server)."""
    p = two_providers()
    start(p, by='hand')
    path = server.server_json(ENV, p.name)
    same = unchanged(path, second_holding_mine())
    for blank in ('', '   '):
        assert refused(p.name, PI_SESSION_ID=blank) == sessions_pi_caller.PI_NO_SESSION_ID
    assert refused(p.name, PI_SESSION_ID='a b') == sessions_pi_caller.PI_NO_SESSION_ID
    for bad in ('', '0', '-1', '42abc', '\uff14\uff12', '9' * 40):
        assert refused(p.name, SINTER_PI_PID=bad) == lease.NO_PI_PID, bad
    assert refused(p.name, CLAUDE_PID='100') == sessions_pi_caller.PI_BOTH_MARKERS
    monkeypatch.setattr(lease, 'process_creation_time', lambda pid: None)
    assert refused(p.name) == lease.NO_START.format(pid=PI_PID)
    assert same()
    monkeypatch.setattr(lease, 'process_creation_time', lambda pid: PI_START)
    assert ask(capsys, p.name, PI_SESSION_ID=f'  {CHAT} ') == answer(p.name, 'leased')
    assert record(p)['leases'] == [session_lease()]


def test_lease_refuses_damaged_models_without_writing(tmp_path, pi, capsys):
    """I1: models.json unreadable -> MODELS_DAMAGED before any write; never read as a cloud provider, which would
    drop this process's lease and leave a run-started server to stop under a live Pi."""
    p = two_providers()
    start(p, worker_lease(tmp_path, 'j7'))
    assert ask(capsys, p.name)['leased']
    path = server.server_json(ENV, p.name)
    same = unchanged(path, second_holding_mine())
    models = state_dir(ENV) / MODELS_FILE
    models.write_text('{not json', encoding='utf-8')
    for name in (p.name, 'anthropic'):
        assert refused(name).startswith(MODELS_DAMAGED.split('({detail})')[0].format(path=models)), name
    assert same() and jobs(p) == ['j7', JOB]


def test_lease_refuses_a_caller_that_is_no_pi_session(tmp_path, pi, capsys, monkeypatch):
    """M3: no Pi keys -> the refusal every other `pi session` verb gives (sessions_outside.outside_caller): under
    Claude Code (its env key, or claude above) the Pi-sessions-only text; a plain terminal the harness's no-id text."""
    p = two_providers()
    start(p, by='hand')
    same = unchanged(server.server_json(ENV, p.name), second_holding_mine())
    texts, config = sessions_outside.PI.texts, {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config')}
    for env, said in (({'CLAUDE_CODE_SESSION_ID': CHAT}, texts.only), ({}, texts.no_id)):
        with pytest.raises(Refusal) as refusal:
            lease.run_lease(env, NOW, p.name, above)
        assert str(refusal.value) == said
        assert sessions.main(['pi', 'session', 'lease', '--provider', p.name], {**config, **env}, NOW) == 2
        assert capsys.readouterr().out.strip() == said
    monkeypatch.setattr(sessions_directory, '_markers_above', lambda: {'claude'})
    with pytest.raises(Refusal, match='are for a Pi session'):
        lease.run_lease({}, NOW, p.name, above)
    assert same()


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
    """Windows: sessions_pi_identity's snapshot walk; Linux and macOS: sessions_process_chain._posix_parent hop by hop;
    another platform: an error, so a refusal (fail closed)."""
    parents = {os.getpid(): PI_PID, PI_PID: 1, 1: 0}
    monkeypatch.setattr(sessions_process_chain, '_posix_parent', parents.get)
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
    """The real `_alive` on this process: live with its own start; the same live pid with another start (a reused
    pid, M2) is not."""
    alive = {'piSession': True, 'sessionPid': os.getpid(), 'sessionStart': process_creation_time(os.getpid()),
             'view': pid_view()}
    assert alive['sessionStart'] is not None and server._session_held(alive)
    assert not server._session_held({**alive, 'sessionStart': alive['sessionStart'] + 10**9})
    assert not server._session_held({**alive, 'piSession': 'true'})
    assert not server._session_held({**alive, 'sessionPid': None})


def test_reused_pid_neither_takes_nor_drops_the_old_lease(tmp_path, pi, capsys, monkeypatch):
    """M2: Pi's pid reused by a new process (same pid, new start) is another lease: the old one stays where it is,
    neither replaced on P nor dropped on a switch."""
    p = two_providers()
    start(p, by='hand')
    assert ask(capsys, p.name)['leased']
    pi.running.discard((PI_PID, PI_START))
    pi.running.add((PI_PID, 999))
    monkeypatch.setattr(lease, 'process_creation_time', lambda pid: 999 if pid == PI_PID else None)
    assert ask(capsys, 'anthropic') == answer('anthropic', 'local-false')  # a switch: drops only its own
    assert jobs(p) == [JOB]
    assert ask(capsys, p.name)['leased']
    assert jobs(p) == [JOB, 'pi-session:4242:999']


@pytest.mark.parametrize('other', ['run', 'pi'])
def test_lease_switch_keeps_a_server_another_lease_holds(tmp_path, pi, capsys, monkeypatch, other):
    """M2: on a switch, the old run-started server stays up while another live lease holds it: its run's, or another
    Pi process's."""
    one, two = provider('local-a', 9931), provider('local-b', 9932)
    set_up(one, two)
    start(one, worker_lease(tmp_path, 'j7'))
    if other == 'pi':
        pi.running.add((4343, 888))
        monkeypatch.setattr(lease, 'process_creation_time', lambda pid: {PI_PID: PI_START, 4343: 888}.get(pid))
        assert ask(capsys, one.name, lambda: [os.getpid(), 4343], SINTER_PI_PID='4343')['leased']
    assert ask(capsys, one.name)['leased']
    if other == 'pi':
        server.drop_lease(ENV, one.name, key_of(tmp_path, 'j7'), NOW, opened)  # its run ended
    assert ask(capsys, two.name)['key'] == f'lease:{two.name}:not-up'
    assert is_up(one) and not exits(pi)
    assert jobs(one) == (['j7'] if other == 'run' else ['pi-session:4343:888'])


def test_lease_pending_while_an_old_lease_stays(tmp_path, pi, capsys, monkeypatch):
    """M5: this process's lease on another server that cannot be cleared now (its server.lock busy, its server.json
    unreadable) answers `pending` true, so the extension asks again; once cleared, false."""
    p = two_providers()
    start(p, by='hand')
    second = second_holding_mine()
    monkeypatch.setattr(server, '_lock_wait', lambda local: 0.0)
    done, holder = hold_lock(provider(SECOND))
    try:
        assert ask(capsys, p.name) == answer(p.name, 'leased', pending=True)
        assert ask(capsys, 'anthropic') == answer('anthropic', 'local-false', pending=True)
    finally:
        done.set()
        holder.join(10)
    assert jobs(provider(SECOND)) == [JOB]
    assert ask(capsys, 'anthropic') == answer('anthropic', 'local-false')
    assert jobs(provider(SECOND)) == []
    second.unlink()
    second.mkdir()  # a server.json that cannot be read: whether it holds this process's lease cannot be told
    assert ask(capsys, p.name) == answer(p.name, 'leased', pending=True)
    second.rmdir()
    assert ask(capsys, p.name) == answer(p.name, 'leased')


def test_lease_survives_run_end(tmp_path, pi, capsys):
    p = set_up(provider())
    start(p, worker_lease(tmp_path, 'j7'))
    assert ask(capsys, p.name)['leased']
    assert server.drop_lease(ENV, p.name, key_of(tmp_path, 'j7'), NOW, opened) == []
    assert is_up(p) and not exits(pi) and jobs(p) == [JOB]
    assert 'orphan' not in server.live_servers(ENV)[0].what


def test_lease_dies_with_process(tmp_path, pi, capsys):
    p = set_up(provider())
    start(p, worker_lease(tmp_path, 'j7'))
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
    start(one, worker_lease(tmp_path, 'j7'))
    assert ask(capsys, one.name)['leased']
    server.drop_lease(ENV, one.name, key_of(tmp_path, 'j7'), NOW, opened)  # its run ended: the lease keeps it up
    assert is_up(one)
    assert ask(capsys, two.name) == answer(two.name, 'not-up', lease.NOT_UP_FOR_SESSION.format(provider=two.name))
    assert not is_up(one) and exits(pi) == [('exit', FIRST_SERVER_PID)]


def test_lease_provider_switch_cloud(tmp_path, pi, capsys):
    p = set_up(provider())
    start(p, worker_lease(tmp_path, 'j7'))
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
    start(p, worker_lease(tmp_path, 'j7'))
    assert ask(capsys, p.name)['leased']
    server.stop_server(ENV, p.name, NOW, lambda run: None)
    assert not is_up(p)
    start(p, worker_lease(tmp_path, 'j8'))  # a run restarts it: a new record, no session lease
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


# -- pi local stop (D6, stop side) ------------------------------------------------------------------------------------


@pytest.fixture
def stopper(pi, monkeypatch):
    """`pi local stop` on the fake PC (test_pi_local_cli's seams): run records read by its process table, a runner's
    kill recorded, never a real one."""
    monkeypatch.setattr(sessions_pi_state, '_alive', pi.alive)
    monkeypatch.setattr(local_cli, 'SLEEP', pi.sleep)
    monkeypatch.setattr(local_cli, 'MONOTONIC', pi.monotonic)
    runner_killer(pi, monkeypatch)
    return pi


def run_state(run='j7-1'):
    return json.loads((state_dir(ENV) / 'runs' / f'{run}.json').read_text(encoding='utf-8'))['state']


def kept(p):
    return lease.KEPT.format(name=p.name, row=CHAT[:8])


def test_stop_no_name_skips_leased(tmp_path, stopper, capsys):
    """M1: a bare stop skips a server a live Pi session leases before anything ends (its run goes on); once that Pi
    is gone (its pid no longer runs with that start), the bare stop ends the run and stops the server."""
    p = set_up(provider())
    run_on_server(tmp_path, p)
    assert ask(capsys, p.name)['leased']
    assert pi_local('stop') == 0
    assert capsys.readouterr().out.splitlines() == [kept(p)]
    assert stopper.events == [] and is_up(p) and jobs(p) == ['j7', JOB] and run_state() == 'running'
    stopper.running.discard((PI_PID, PI_START))
    stopper.running.add((PI_PID, 999))  # the pid reused: no longer that Pi
    assert pi_local('stop') == 0
    assert capsys.readouterr().out.splitlines() == [f'Local model {p.name} stopped.']
    assert stopper.events == [('runner', 210), ('exit', FIRST_SERVER_PID)] and not is_up(p)


def test_stop_named_terminal(tmp_path, stopper, capsys):
    """Named from the user's terminal: stopped as before, a line naming the Pi session cut off."""
    p = set_up(provider())
    start(p, by='hand')
    assert ask(capsys, p.name)['leased']
    assert pi_local('stop', p.name) == 0
    assert capsys.readouterr().out.splitlines() == [f'Local model {p.name} stopped.',
                                                    lease.CUT_OFF.format(name=p.name, row=CHAT[:8])]
    assert exits(stopper) == [('exit', FIRST_SERVER_PID)] and not is_up(p)


@pytest.mark.parametrize('named', [True, False])
def test_stop_session_caller_refused(tmp_path, stopper, capsys, named):
    """A session's stop: named, refused (_refuse_others names the Pi session beside the others' uses); bare, kept."""
    p = set_up(provider())
    start(p, by='hand')
    assert ask(capsys, p.name)['leased']
    code = session_stop(tmp_path, *([p.name] if named else []), sid=SID_B)
    out = capsys.readouterr().out
    if named:
        assert code == 2 and f'(Pi session {CHAT[:8]})' in out and "only the user's terminal" in out, out
    else:  # naming it is refused for a session: its kept line says who stops it instead (T10b-m4)
        assert code == 0 and out.splitlines() == [lease.KEPT_FOR_SESSION.format(name=p.name, row=CHAT[:8])], out
        assert 'name it' not in out, out
    assert exits(stopper) == [] and is_up(p) and jobs(p) == [JOB]


def test_stop_session_refused_names_pi_session_once(tmp_path, stopper, capsys, monkeypatch):
    """Two Pi processes on one row: a session's named stop is refused naming that Pi session once (T10b-m3)."""
    p = set_up(provider())
    start(p, by='hand')
    assert ask(capsys, p.name)['leased']
    stopper.running.add((4343, 888))
    monkeypatch.setattr(lease, 'process_creation_time', lambda pid: {PI_PID: PI_START, 4343: 888}.get(pid))
    assert ask(capsys, p.name, lambda: [os.getpid(), 4343], SINTER_PI_PID='4343')['leased']
    assert jobs(p) == [JOB, 'pi-session:4343:888']
    assert session_stop(tmp_path, p.name, sid=SID_B) == 2
    out = capsys.readouterr().out
    assert out.count(f'Pi session {CHAT[:8]}') == 1, out
    assert exits(stopper) == [] and is_up(p)


def test_lease_vs_stop_race(tmp_path, stopper, capsys, monkeypatch):
    """The lock-free check is advice: a lease landing after it, before server.lock, keeps the server (the check under
    the lock decides); the run the stop ended in that window stays ended (accepted)."""
    p = set_up(provider())
    run_on_server(tmp_path, p)
    check, lock, armed = lease.leased_rows, server.server_lock, []

    def checked(env, name):
        armed.append(name)
        return check(env, name)

    def lease_then_lock(env, name, now, wait):
        if armed:
            armed.clear()
            assert lease.run_lease(pi_shell(), NOW, p.name, above) == 0  # Pi's turn takes and lets go of the lock
        return lock(env, name, now, wait)

    monkeypatch.setattr(lease, 'leased_rows', checked)
    monkeypatch.setattr(server, 'server_lock', lease_then_lock)
    assert pi_local('stop') == 0
    assert kept(p) in capsys.readouterr().out.splitlines()
    assert stopper.events == [('runner', 210)] and is_up(p) and JOB in jobs(p) and run_state() == 'failed'


def test_stop_texts_name_pi_session(tmp_path, pi, capsys, monkeypatch):
    """A run-started server only a Pi session holds: its gpu holder and status line name the Pi session (no Claude
    Code session or job), never as an orphan; two Pi processes on one row named once."""
    p = set_up(provider())
    start(p, worker_lease(tmp_path, 'j7'))
    assert ask(capsys, p.name)['leased']
    server.drop_lease(ENV, p.name, key_of(tmp_path, 'j7'), NOW, opened)
    holder, = server.live_servers(ENV)
    assert (holder.session, holder.job) == ('', '')
    assert holder.what == f'{server.SERVER_WHAT}{p.name}, Pi session {CHAT[:8]}'
    assert gpu.server_of(holder) == p.name  # the GPU go check still finds the server behind the Pi session's name
    assert f'Pi session {CHAT[:8]}' in gpu.holder_text(holder) and 'orphan' not in gpu.holder_text(holder)
    line, = server.status_lines(ENV, NOW)
    assert f'Pi session {CHAT[:8]}' in line and 'orphan' not in line, line
    pi.running.add((4343, 888))
    monkeypatch.setattr(lease, 'process_creation_time', lambda pid: {PI_PID: PI_START, 4343: 888}.get(pid))
    assert ask(capsys, p.name, lambda: [os.getpid(), 4343], SINTER_PI_PID='4343')['leased']
    assert jobs(p) == [JOB, 'pi-session:4343:888']
    line, = server.status_lines(ENV, NOW)
    assert line.count('Pi session') == 1, line
