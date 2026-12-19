"""sessions_pi_server (j272 Task 4): the on-demand local model server: acquire, leases, verify, stop, reconcile,
orphans, the GPU hold it takes and the waiters it frees. Fake SPAWN / HTTP_GET / KILL_TREE / PROCESS_ARGUMENTS and a
fake process table; temp roots only (conftest). The one real kill runs on a child Python process this test starts.
Its lower half sessions_pi_server_stop binds its own names: `seam` sets a name in each half holding it."""
import json
import os
import subprocess
import sys
import threading
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

import sessions_busy
import sessions_gpu as gpu
import sessions_pi_job
import sessions_pi_local
import sessions_pi_server as server
import sessions_pi_server_stop as stop
import sessions_pi_server_os as server_os
from helpers import NOW, SID_A, SID_B, cli, project
from sessions_base import Refusal, process_creation_time
from sessions_land_state import pid_view
from sessions_pi_local import LocalProvider, key_path, local_root, provider_checksum, write_key
from sessions_pi_state import RUNS_FOLDER, Models, pi_file_lock, save_models, state_dir, write_record

KEY = 'k' * 64
ENV = {'CLAUDE_PID': '100'}
ENV_B = {'CLAUDE_PID': '101'}
FIRST_SERVER_PID = 5000


class Crash(BaseException):
    """A process killed between spawn and its server.json write: no handler of the module runs."""


class Machine:
    """One fake PC: processes by (pid, start; start = pid * 10), at most one local server and its answers."""

    def __init__(self):
        self.running = {(pid, pid * 10) for pid in range(100, 300)}
        self.running.add((os.getpid(), process_creation_time(os.getpid())))  # the launcher record names this process
        self.next_pid = FIRST_SERVER_PID
        self.spawned, self.logs, self.calls, self.events = [], [], [], []
        self.argv_of = {}
        self.up, self.port = False, None  # port None: answers on every port (a foreign server)
        self.server = None  # (pid, start) of the last spawned server: its port goes silent once it is gone (j681)
        self.alias, self.props_protected, self.models_protected = 'model-a', True, False
        self.loaded = None  # what /v1/models lists while up; None: the alias
        self.ps = None  # /api/ps answer: None -> 404, else the loaded list (Ollama)
        self.never_ready, self.log_text, self.crash = False, 'llama server listening\n', None
        self.busy, self.vram, self.ram = [], 40.0, 30.0
        self.clock = 0.0
        self.lock = threading.Lock()

    def alive(self, pid, start, view=None):
        return (pid, start) in self.running or (start is None and any(each == pid for each, _ in self.running))

    def spawn(self, argv, log, pidfile):
        with self.lock:
            pid = self.next_pid
            self.next_pid += 1
            self.spawned.append(list(argv))
            self.logs.append(log)
            self.argv_of[pid] = list(argv)
            self.running.add((pid, pid * 10))
            self.server = (pid, pid * 10)
            port = argv[argv.index('--port') + 1] if '--port' in argv[:-1] else argv[-1]  # j359: flags may follow
            self.up, self.port = not self.never_ready, port
        with open(log, 'a', encoding='utf-8') as handle:
            handle.write(self.log_text)
        pidfile.parent.mkdir(parents=True, exist_ok=True)
        pidfile.write_text(json.dumps({'pid': pid, 'start': pid * 10, 'view': pid_view()}), encoding='utf-8')
        if self.crash is not None:
            raise self.crash
        return pid, pid * 10

    def serve_foreign(self, loaded=('foreign-model',), ps=None):
        self.up, self.port, self.loaded, self.ps = True, None, list(loaded), ps

    def http(self, url, key, timeout):
        assert timeout <= 2
        self.calls.append((url, key))
        if not self.up or (self.port is not None and f':{self.port}/' not in url):
            raise OSError('connection refused')
        if self.port is not None and self.server is not None and self.server not in self.running:
            raise OSError('connection refused')  # its server process is gone
        if url.endswith('/api/ps'):
            return (404, b'') if self.ps is None else (200, json.dumps({'models': self.ps}).encode())
        if url.endswith('/v1/models'):
            if self.models_protected and key != KEY:
                return 401, b'{"error": "Invalid API Key"}'
            served = [self.alias] if self.loaded is None else self.loaded
            return 200, json.dumps({'object': 'list', 'data': [{'id': each} for each in served]}).encode()
        if url.endswith('/props'):
            return (200, b'{}') if key == KEY or not self.props_protected else (401, b'{"error": "Invalid API Key"}')
        return 404, b''

    def kill(self, pid, start, grace):
        self.events.append(('exit', pid))
        self.running.discard((pid, start))
        self.up = False

    def arguments(self, pid):
        return self.argv_of.get(pid)

    def sleep(self, seconds):
        self.clock += seconds

    def monotonic(self):
        return self.clock


def seam(monkeypatch, name, value):
    """`name` set in each server module holding it (N7 split: a name one half imports is its own binding)."""
    halves = [half for half in (server, stop) if name in vars(half)]
    assert halves, f'no server module holds {name}'
    for half in halves:
        monkeypatch.setattr(half, name, value)


@pytest.fixture
def machine(monkeypatch):
    fake = Machine()
    for name, value in (('SPAWN', fake.spawn), ('HTTP_GET', fake.http), ('KILL_TREE', fake.kill),
                        ('PROCESS_ARGUMENTS', fake.arguments), ('_alive', fake.alive), ('SLEEP', fake.sleep),
                        ('MONOTONIC', fake.monotonic)):
        seam(monkeypatch, name, value)
    monkeypatch.setattr(gpu, '_alive', fake.alive)
    monkeypatch.setattr(gpu, 'process_creation_time', lambda pid: pid * 10)
    monkeypatch.setattr(sessions_busy, 'busy_reasons', lambda env: list(fake.busy))
    monkeypatch.setattr(sessions_busy, 'free_vram_gb', lambda: fake.vram)
    monkeypatch.setattr(sessions_busy, 'available_ram_gb', lambda: fake.ram)
    return fake


def provider(name='sinter-local', port=9931, **changes) -> LocalProvider:
    program = str(local_root(ENV) / 'b1' / 'llama-server.exe')
    base = LocalProvider(name=name, mode='on-demand', base_url=f'http://127.0.0.1:{port}/v1', alias='model-a',
                         key_file=str(key_path(ENV, name)), start=(program, '--port', str(port)), health_seconds=5,
                         stop_grace_seconds=1, vram_gb=18.0, ram_gb=4.0, vram_measurable=True, private_ok=False,
                         checksum='')
    base = replace(base, **changes)
    return replace(base, checksum=provider_checksum(base))


def set_up(*providers):
    save_models(state_dir(ENV), Models({}, {}, {each.name: each for each in providers}))
    for each in providers:
        write_key(key_path(ENV, each.name), KEY)
    return providers[0]


def lease(tmp_path, job='j7', pid=200, keep_up=False, session=SID_A):
    return server.Lease(run='', pid=pid, start=pid * 10, view=pid_view(), keep_up=keep_up, session=session,
                        root=str(project(tmp_path)), job=job)


def key_of(tmp_path, job='j7'):
    return gpu.root_key(project(tmp_path)), job


def opened(root, job):
    return True


def closed(root, job):
    return False


def start(p, the_lease=None, by='run', env=ENV, job_open=opened):
    server.acquire(env, p, the_lease, by, NOW, job_open)


def record(p):
    return json.loads(server.server_json(ENV, p.name).read_text(encoding='utf-8'))


def is_up(p):
    return server.server_json(ENV, p.name).exists()


def holders():
    path = gpu.gpu_path(ENV)
    return json.loads(path.read_text(encoding='utf-8'))['holders'] if path.exists() else []


def waiters():
    return json.loads(gpu.gpu_path(ENV).read_text(encoding='utf-8'))['waiters']


def exits(machine):
    return [event for event in machine.events if event[0] == 'exit']


def engine_take(tmp_path, env=ENV_B, session=SID_B, job='j9'):
    root = project(tmp_path)
    return gpu.take(env, 'engine', root, session, job, 'engine step', NOW, server.live_servers(env),
                    server.probe_endpoints(env), opened, gpu.Waiter(gpu.root_key(root), session, job, 'engine'))


# -- the conftest seams -------------------------------------------------------------------------------------------


def test_conftest_seams_refuse(tmp_path):
    """Task 1 carry: no test starts a real server, opens a socket, kills or reads a real process, or writes Pi's own
    agent folder unless it sets its own seam."""
    for name, call in (('sessions_pi_server.SPAWN', lambda: server.SPAWN(['x'], tmp_path / 'log', tmp_path / 'pid')),
                       ('sessions_pi_server.HTTP_GET', lambda: server.HTTP_GET('http://127.0.0.1:1/v1/models', None, 1)),
                       ('sessions_pi_server_stop.KILL_TREE', lambda: stop.KILL_TREE(1, None, 0)),
                       ('sessions_pi_server_stop.PROCESS_ARGUMENTS', lambda: stop.PROCESS_ARGUMENTS(1))):
        with pytest.raises(AssertionError, match=f'test touched the real {name}'):
            call()
    assert sessions_pi_local.PI_AGENT_DIR == tmp_path / 'pi-agent'


# -- acquire --------------------------------------------------------------------------------------------------------


def test_acquire_starts_and_records(tmp_path, machine):
    p = set_up(provider())
    start(p, lease(tmp_path))
    assert machine.spawned == [list(p.start)]
    assert machine.logs == [local_root(ENV) / 'logs' / 'sinter-local.log']
    data = record(p)
    assert (data['pid'], data['start'], data['alias'], data['startedBy']) == (FIRST_SERVER_PID, 50000, 'model-a', 'run')
    assert 'starting' not in data and 'launcherPid' not in data
    assert [(each['job'], each['pid'], each['run']) for each in data['leases']] == [('j7', 200, '')]
    assert not (server.server_json(ENV, p.name).with_suffix('.pid')).exists()  # copied into server.json
    assert [(each['kind'], each['job'], each['what']) for each in holders()] == [('local', 'j7', 'server sinter-local')]
    props = 'http://127.0.0.1:9931/props'
    assert (props, None) in machine.calls and (props, KEY) in machine.calls  # the key is enforced


def test_two_acquires_one_server(tmp_path, machine):
    p = set_up(provider())
    barrier, errors = threading.Barrier(2), []

    def run(job, pid):
        barrier.wait()
        try:
            start(p, lease(tmp_path, job=job, pid=pid))
        except BaseException as error:  # noqa: BLE001 -- reported below
            errors.append(error)

    threads = [threading.Thread(target=run, args=('j7', 200)), threading.Thread(target=run, args=('j8', 201))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    assert errors == [] and len(machine.spawned) == 1
    assert sorted(each['job'] for each in record(p)['leases']) == ['j7', 'j8']


def test_busy_raises_machine_busy_no_spawn(tmp_path, machine):
    p = set_up(provider())
    machine.busy = ['GPU at 91%']
    with pytest.raises(server.MachineBusy, match='GPU at 91%'):
        start(p, lease(tmp_path))
    assert machine.spawned == [] and not is_up(p) and holders() == []


def test_vram_short_raises(tmp_path, machine):
    p = set_up(provider())
    machine.vram = 18.5  # vramGb 18 + 1 spare needed
    with pytest.raises(server.MachineBusy, match='video memory'):
        start(p, lease(tmp_path))
    assert machine.spawned == []


def test_vram_unmeasurable_skips_half(tmp_path, machine):
    p = set_up(provider())
    machine.vram, machine.ram = None, 5.0  # no VRAM reader: that half skipped; RAM still checked (ramGb 4 + 2)
    with pytest.raises(server.MachineBusy, match='memory'):
        start(p, lease(tmp_path))
    machine.ram = 6.5
    start(p, lease(tmp_path))
    assert len(machine.spawned) == 1


def test_vram_not_measurable_at_setup_skips_the_reader(tmp_path, machine):
    p = set_up(provider(vram_measurable=False))
    machine.vram = 1.0
    start(p, lease(tmp_path))
    assert len(machine.spawned) == 1


def test_engine_holder_blocks_acquire_and_records_waiter(tmp_path, machine):
    p = set_up(provider())
    taken, _ = engine_take(tmp_path)
    assert taken
    with pytest.raises(server.MachineBusy) as busy:
        start(p, lease(tmp_path))
    assert str(busy.value).startswith('GPU held by engine: ')
    assert machine.spawned == [] and not is_up(p)
    assert {(each['session'], each['job'], each['kind']) for each in waiters()} == {(SID_A, 'j7', 'local')}


def test_foreign_port_refused(tmp_path, machine):
    p = set_up(provider())
    machine.serve_foreign()
    with pytest.raises(Refusal, match='9931'):
        start(p, lease(tmp_path))
    assert machine.spawned == [] and holders() == []


def test_verify_401_required(tmp_path, machine):
    p = set_up(provider())
    machine.props_protected = False  # answers without the key
    with pytest.raises(Refusal, match='key'):
        start(p, lease(tmp_path))
    assert exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(p) and holders() == []


def test_models_route_used_when_it_needs_the_key(tmp_path, machine):
    p = set_up(provider())
    machine.models_protected, machine.props_protected = True, False  # a server whose /v1/models needs the key
    start(p, lease(tmp_path))
    assert is_up(p) and not any(url.endswith('/props') for url, _ in machine.calls)


def test_alias_mismatch_kills_and_refuses(tmp_path, machine):
    p = set_up(provider())
    machine.alias = 'other-model'
    with pytest.raises(Refusal, match='other-model'):
        start(p, lease(tmp_path))
    assert exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(p) and holders() == []


def test_health_timeout_resource_sign_is_busy(tmp_path, machine):
    p = set_up(provider())
    machine.never_ready, machine.log_text = True, 'loading\nggml_cuda: CUDA error: out of memory\n'
    with pytest.raises(server.MachineBusy, match='out of memory'):
        start(p, lease(tmp_path))
    assert exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(p) and holders() == []


def test_health_timeout_without_sign_refuses_with_log_tail(tmp_path, machine):
    p = set_up(provider())
    machine.never_ready, machine.log_text = True, 'error: model file b1/model.gguf not found\n'
    with pytest.raises(Refusal, match='model.gguf not found'):
        start(p, lease(tmp_path))
    assert exits(machine) == [('exit', FIRST_SERVER_PID)]


def test_second_provider_refused_while_one_up(tmp_path, machine):
    first, second = provider(), provider(name='second', port=9932)
    set_up(first, second)
    start(first, lease(tmp_path))
    with pytest.raises(server.MachineBusy, match='sinter-local'):
        start(second, lease(tmp_path, job='j8', pid=201))
    assert len(machine.spawned) == 1


def test_refuses_path_lookup_and_bad_url(tmp_path, machine):
    relative = set_up(provider(start=('llama-server', '--port', '9931')))
    with pytest.raises(Refusal, match='full path'):
        start(relative, lease(tmp_path))
    remote = set_up(provider(base_url='http://203.0.113.5:9931/v1'))
    with pytest.raises(Refusal, match='not a loopback'):
        start(remote, lease(tmp_path))
    assert machine.spawned == []


def test_log_rotated_at_start(tmp_path, machine):
    p = set_up(provider())
    log = local_root(ENV) / 'logs' / 'sinter-local.log'
    log.parent.mkdir(parents=True)
    log.write_bytes(b'x' * server.LOG_ROTATE_BYTES)
    start(p, lease(tmp_path))
    assert log.with_name('sinter-local.log.1').stat().st_size == server.LOG_ROTATE_BYTES
    assert log.read_text(encoding='utf-8') == machine.log_text
    server.stop_server(ENV, p.name, NOW, lambda run: None)
    start(p, lease(tmp_path))  # a small log stays: appended to
    assert log.read_text(encoding='utf-8') == machine.log_text * 2


# -- leases and releases ---------------------------------------------------------------------------------------------


def test_release_with_other_lease_keeps_server(tmp_path, machine):
    p = set_up(provider())
    start(p, lease(tmp_path))
    start(p, lease(tmp_path, job='j8', pid=201))
    assert server.drop_lease(ENV, p.name, key_of(tmp_path), NOW, opened) == []
    assert exits(machine) == [] and [each['job'] for each in record(p)['leases']] == ['j8']


def test_last_release_stops_and_returns_waiters(tmp_path, machine):
    p = set_up(provider())
    start(p, lease(tmp_path))
    taken, blocker = engine_take(tmp_path)
    assert not taken and blocker.what == 'server sinter-local'
    woken = server.drop_lease(ENV, p.name, key_of(tmp_path), NOW, opened)
    assert woken == [gpu.Waiter(gpu.root_key(project(tmp_path)), SID_B, 'j9', 'engine')]
    assert exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(p) and holders() == []


def test_a_start_ending_with_its_chat_template_is_ours(tmp_path, machine):
    """j359: setup appends --chat-template-file to the start; the server spawned from that start is OURS, so its last
    release stops it."""
    program = str(local_root(ENV) / 'b1' / 'llama-server.exe')
    template = str(local_root(ENV) / 'templates' / 'sinter-local.jinja')
    p = set_up(provider(start=(program, '--jinja', '--port', '9931', '--chat-template-file', template)))
    start(p, lease(tmp_path))
    assert machine.spawned == [list(p.start)] and is_up(p)
    server.drop_lease(ENV, p.name, key_of(tmp_path), NOW, opened)
    assert exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(p)


def test_wake_after_exit_only(tmp_path, machine, monkeypatch):
    p = set_up(provider())
    start(p, lease(tmp_path))
    real = stop.server_gone

    def gone(*args):
        machine.events.append(('release',))
        return real(*args)

    seam(monkeypatch, 'server_gone', gone)
    server.drop_lease(ENV, p.name, key_of(tmp_path), NOW, opened)
    assert machine.events == [('exit', FIRST_SERVER_PID), ('release',)]


def test_server_exit_wakes_when_hold_already_gone(tmp_path, machine):
    """The starter's session ended (its hold pruned) while a run kept the server: the exit still frees the waiter."""
    p = set_up(provider())
    start(p, lease(tmp_path))
    machine.running.discard((100, 1000))
    assert gpu.blocking_holder(ENV_B, 'engine', NOW, [], [], opened)[0] is None  # hold pruned; the server stays
    taken, _ = engine_take(tmp_path)
    assert not taken  # blocked by the live server alone
    woken = server.drop_lease(ENV, p.name, key_of(tmp_path), NOW, opened)
    assert [each.job for each in woken] == ['j9']


def test_hand_started_never_stopped_by_release(tmp_path, machine):
    p = set_up(provider())
    start(p, None, 'hand')
    start(p, lease(tmp_path))
    server.drop_lease(ENV, p.name, key_of(tmp_path), NOW, opened)
    assert server.reconcile_local(ENV, NOW, opened) == []
    assert exits(machine) == [] and record(p)['startedBy'] == 'hand' and record(p)['leases'] == []


def test_keep_up_survives_release_until_job_closed(tmp_path, machine):
    p = set_up(provider())
    start(p, lease(tmp_path, keep_up=True))
    server.drop_lease(ENV, p.name, key_of(tmp_path), NOW, opened)
    assert server.reconcile_local(ENV, NOW, opened) == [] and exits(machine) == []
    server.reconcile_local(ENV, NOW, closed)
    assert exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(p)


def test_keep_up_ends_when_later_run_omits_it(tmp_path, machine):
    p = set_up(provider())
    start(p, lease(tmp_path, keep_up=True))
    server.drop_lease(ENV, p.name, key_of(tmp_path), NOW, opened)
    assert exits(machine) == []
    start(p, lease(tmp_path, pid=202))  # same session + job, no --keep-up
    server.drop_lease(ENV, p.name, key_of(tmp_path), NOW, opened)
    assert exits(machine) == [('exit', FIRST_SERVER_PID)] and len(machine.spawned) == 1


def test_keep_up_ends_on_dead_session(tmp_path, machine):
    p = set_up(provider())
    start(p, lease(tmp_path, keep_up=True))  # the session = CLAUDE_PID 100
    server.drop_lease(ENV, p.name, key_of(tmp_path), NOW, opened)
    assert server.status_lines(ENV, NOW) == [f'Local model: sinter-local up, started by run, kept up by {SID_A[:8]} j7']
    machine.running.discard((100, 1000))
    server.reconcile_local(ENV, NOW, opened)
    assert exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(p)


def test_update_lease_moves_liveness_to_the_run_record(tmp_path, machine):
    p = set_up(provider())
    start(p, lease(tmp_path))
    state = state_dir(ENV)
    write_record(state, 'j7-1', {'run': 'j7-1', 'job': 'j7', 'state': 'running'})
    server.update_lease(ENV, p.name, key_of(tmp_path), 'j7-1', 210, 2100, NOW)
    assert [(each['run'], each['pid']) for each in record(p)['leases']] == [('j7-1', 210)]
    machine.running.discard((200, 2000))  # the dispatching pi run ended: the run record now decides
    assert server.reconcile_local(ENV, NOW, opened) == [] and exits(machine) == []
    assert server.status_lines(ENV, NOW) == ['Local model: sinter-local up, started by run, runs: j7-1']
    write_record(state, 'j7-1', {'run': 'j7-1', 'job': 'j7', 'state': 'done'})
    server.reconcile_local(ENV, NOW, opened)
    assert exits(machine) == [('exit', FIRST_SERVER_PID)]


def test_update_lease_of_a_stopped_server_refuses(tmp_path, machine):
    p = set_up(provider())
    with pytest.raises(Refusal, match='j7'):
        server.update_lease(ENV, p.name, key_of(tmp_path), 'j7-1', 210, 2100, NOW)


# -- liveness, orphans, reconcile ------------------------------------------------------------------------------------


def test_reconcile_stops_orphan(tmp_path, machine):
    p = set_up(provider())
    start(p, lease(tmp_path))
    machine.running.discard((200, 2000))  # the dispatcher died before any runner
    assert [each.what for each in server.live_servers(ENV)] == ['server sinter-local (orphan: run pi local stop)']
    assert server.status_lines(ENV, NOW) == ['Local model: sinter-local up, started by run, orphan: run pi local stop']
    server.reconcile_local(ENV, NOW, opened)
    assert exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(p) and holders() == []


def test_pid_reuse_seen_dead(tmp_path, machine):
    p = set_up(provider())
    start(p, lease(tmp_path))
    machine.running.discard((FIRST_SERVER_PID, FIRST_SERVER_PID * 10))
    machine.running.add((FIRST_SERVER_PID, 77))  # same pid, another process
    assert server.live_servers(ENV) == []
    server.reconcile_local(ENV, NOW, opened)
    assert exits(machine) == [] and not is_up(p)  # nothing killed: the record goes


def test_crash_after_spawn_is_own_orphan(tmp_path, machine):
    p = set_up(provider())
    machine.crash = Crash()
    with pytest.raises(Crash):
        start(p, lease(tmp_path))
    assert record(p)['starting'] is True and server.server_json(ENV, p.name).with_suffix('.pid').exists()
    machine.crash = None
    server.reconcile_local(ENV, NOW, opened)
    assert exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(p) and holders() == []
    assert not server.server_json(ENV, p.name).with_suffix('.pid').exists()


def test_reconcile_skips_a_held_lock(tmp_path, machine):
    p = set_up(provider())
    start(p, lease(tmp_path))
    machine.running.discard((200, 2000))
    held, done = threading.Event(), threading.Event()

    def hold():
        with pi_file_lock(server.server_json(ENV, p.name).with_suffix('.lock'), NOW, '{holder} {path}', 1):
            held.set()
            done.wait(10)

    holder = threading.Thread(target=hold)
    holder.start()
    held.wait(10)
    try:
        assert server.reconcile_local(ENV, NOW, opened) == [] and exits(machine) == []
    finally:
        done.set()
        holder.join(10)


# -- stop ------------------------------------------------------------------------------------------------------------


def test_stop_refuses_pid_with_other_argv(tmp_path, machine):
    """j299 R2-I4: server.json is writable by any local program; a pid whose command line is not the provider's
    start argv is never killed. Its record goes; the refusal carries the waiters that freed (M5, N3)."""
    p = set_up(provider())
    start(p, lease(tmp_path))
    assert not engine_take(tmp_path)[0]
    machine.argv_of[FIRST_SERVER_PID] = ['C:/Windows/notepad.exe', 'notes.txt']
    machine.up = False  # the server went; its port is silent (j681 F2: an answering port keeps the hold)
    with pytest.raises(Refusal, match='not the server') as caught:
        server.stop_server(ENV, p.name, NOW, lambda run: None)
    assert [each.job for each in server.woken_of(caught.value)] == ['j9']
    assert exits(machine) == [] and not is_up(p)


def test_run_end_on_another_program_returns_the_waiters_it_freed(tmp_path, machine, capsys):
    """N3: a run's end finding its server's pid now another program: never killed, the record goes, the note is
    printed and the waiters that freed come back."""
    p = set_up(provider())
    start(p, lease(tmp_path))
    assert not engine_take(tmp_path)[0]
    machine.argv_of[FIRST_SERVER_PID] = ['C:/Windows/notepad.exe', 'notes.txt']
    machine.up = False  # the server went; its port is silent (j681 F2)
    woken = server.drop_lease(ENV, p.name, key_of(tmp_path), NOW, opened)
    assert [each.job for each in woken] == ['j9'] and 'not the server' in capsys.readouterr().err
    assert exits(machine) == [] and not is_up(p)


def test_leftover_start_naming_another_program_is_cleared_and_the_start_goes_on(tmp_path, machine, capsys):
    """N3: a crashed start's pidfile naming another program: never killed, its record goes with a note, and this
    start goes on."""
    p = set_up(provider())
    path = server.server_json(ENV, p.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'provider': p.name, 'starting': True, 'launcherPid': 299, 'launcherStart': 1,
                                'view': pid_view(), 'checksum': p.checksum, 'leases': []}), encoding='utf-8')
    path.with_suffix('.pid').write_text(json.dumps({'pid': 250, 'start': 2500, 'view': pid_view()}),
                                        encoding='utf-8')
    machine.argv_of[250] = ['C:/Windows/notepad.exe', 'notes.txt']
    start(p, lease(tmp_path))
    assert 'not the server' in capsys.readouterr().err and record(p)['pid'] == FIRST_SERVER_PID
    assert exits(machine) == []


@pytest.mark.parametrize('dropped', ['start', 'checksum'])
def test_record_without_start_or_checksum_is_never_killed(tmp_path, machine, dropped):
    """j681 F1: a record is proof only with its integer start (the live process's) and the provider's checksum; a
    record lacking either, its argv the provider's start, is never killed while its port answers."""
    p = set_up(provider())
    start(p, lease(tmp_path))
    data = record(p)
    del data[dropped]
    server.server_json(ENV, p.name).write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(Refusal, match='cannot check'):
        server.stop_server(ENV, p.name, NOW, lambda run: None)
    assert exits(machine) == [] and is_up(p)


def test_kill_tree_without_a_start_kills_nothing(monkeypatch):
    """j681 F1: the real kill_tree never ends a pid it cannot re-check by its start."""
    monkeypatch.setattr(server_os, '_windows_kill', lambda *args: pytest.fail('killed without a start'))
    monkeypatch.setattr(server_os, '_posix_kill', lambda *args: pytest.fail('killed without a start'))
    server_os.kill_tree(4242, None, 0)


@pytest.mark.parametrize('cause', ['server died', 'pid names another program'])
def test_answering_port_keeps_the_hold_of_a_record_not_proven_ours(tmp_path, machine, capsys, cause):
    """j681 F2: no process proven ours but the provider's port answers: the record becomes a hold marker, the GPU hold
    and its waiters stay, one line says why; once the port is silent a later pi command frees them."""
    p = set_up(provider())
    start(p, lease(tmp_path))
    assert not engine_take(tmp_path)[0]
    if cause == 'server died':
        machine.running.discard((FIRST_SERVER_PID, FIRST_SERVER_PID * 10))
        machine.serve_foreign()  # another program took the port
    else:
        machine.argv_of[FIRST_SERVER_PID] = ['C:/Windows/notepad.exe', 'notes.txt']
    machine.running.discard((200, 2000))  # its run ended: reconcile settles the record
    assert server.reconcile_local(ENV, NOW, opened) == [] and 'Hold kept' in capsys.readouterr().err
    assert exits(machine) == [] and gpu.freed_waiters(ENV) == [] and len(holders()) == 1
    assert server.server_up(ENV, p.name) and 'pid' not in record(p)
    with pytest.raises(Refusal, match='Hold kept'):
        server.stop_server(ENV, p.name, NOW, lambda run: None)
    machine.up = False
    assert [each.job for each in server.reconcile_local(ENV, NOW, opened)] == ['j9']
    assert not is_up(p) and holders() == [] and exits(machine) == []


def test_clear_frees_only_its_own_providers_hold(tmp_path, machine):
    """j681 F3: a record's holder naming another provider's server never frees that server's hold."""
    first, second = provider(), provider(name='second', port=9932)
    set_up(first, second)
    start(second, None, 'hand')
    held = holders()
    assert [each['what'] for each in held] == ['server second']
    path = server.server_json(ENV, first.name)
    path.write_text(json.dumps({'provider': first.name, 'pid': 299, 'start': 1, 'view': pid_view(),
                                'checksum': first.checksum, 'startedBy': 'run', 'leases': [],
                                'holder': {'root': held[0]['root'], 'session': held[0]['session'],
                                           'job': held[0]['job'], 'what': 'server second'}}), encoding='utf-8')
    server.reconcile_local(ENV, NOW, opened)  # pid 299 is dead and port 9931 silent: the junk record goes
    assert not is_up(first) and [each['what'] for each in holders()] == ['server second']


def test_start_never_joins_a_live_record_not_proven_ours(tmp_path, machine):
    """j681 F5: a record naming a live process that is not the server (a forged pid) is never joined, even while the
    provider's real server answers on its port: the start is refused, no lease lands."""
    p = set_up(provider())
    start(p, None, 'hand')
    data = {**record(p), 'pid': 250, 'start': 2500}
    server.server_json(ENV, p.name).write_text(json.dumps(data), encoding='utf-8')
    machine.argv_of[250] = ['C:/Windows/notepad.exe', 'notes.txt']
    with pytest.raises(Refusal, match='Hold kept'):
        start(p, lease(tmp_path))
    assert record(p).get('leases') is None and exits(machine) == []


def test_stop_ends_live_runs_first(tmp_path, machine):
    p = set_up(provider())
    start(p, None, 'hand')
    start(p, lease(tmp_path))
    state = state_dir(ENV)
    write_record(state, 'j7-1', {'run': 'j7-1', 'job': 'j7', 'state': 'running'})
    server.update_lease(ENV, p.name, key_of(tmp_path), 'j7-1', 210, 2100, NOW)
    ended = []
    woken = server.stop_server(ENV, p.name, NOW, lambda run: ended.append((run, list(machine.events))))
    assert ended == [('j7-1', [])]  # before the server went
    assert woken == [] and exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(p)


def test_load_failures_tell_did_not_load_from_other_refusals(tmp_path, machine):
    """j374 D1: a fit tells a load that did not load (out of memory; exited or not ready, no sign, not busy) from a
    wait (busy now) and a wrong server (another model): OutOfMemory and NotLoaded; the others stay as they were."""
    p = set_up(provider())
    machine.never_ready, machine.log_text = True, 'loading\n'
    with pytest.raises(server.NotLoaded):
        start(p, None, 'hand')
    machine.log_text = 'ggml_cuda: CUDA error: out of memory\n'  # the log is appended: the sign is now in its tail
    with pytest.raises(server.OutOfMemory):
        start(p, None, 'hand')
    server._log(ENV, p.name).unlink()
    machine.busy = ['CPU 90%']
    busy = server._failure(ENV, p, server._Unverified(server.EXITED, resource=True))
    assert isinstance(busy, server.MachineBusy) and not isinstance(busy, server.OutOfMemory)
    machine.busy = []
    other = server._failure(ENV, p, server._Unverified('it serves x, not model-a', resource=False))
    assert type(other) is Refusal


def test_busy_is_read_once_the_failed_server_stopped(tmp_path, machine, monkeypatch):
    """j374 T1 review M-2: a server still loading when its check fails keeps the machine busy itself; busy is read
    after its stop, so its own load never turns a did-not-load into a wait."""
    p = set_up(provider())
    monkeypatch.setattr(sessions_busy, 'busy_reasons', lambda env: ['CPU 95%'] if any(
        pid in machine.argv_of for pid, _ in machine.running) else [])  # busy while a spawned server runs
    machine.never_ready, machine.log_text = True, 'loading\n'
    with pytest.raises(server.NotLoaded):
        start(p, None, 'hand')
    assert exits(machine) == [('exit', FIRST_SERVER_PID)]


def test_a_timeout_is_told_from_an_exit(tmp_path, machine):
    """j374 spec 2.2 D1: not ready within healthSeconds (a cold first load may need longer) is NotReady, which a fit
    tries once more; an exit is NotLoaded only."""
    p = set_up(provider())
    machine.never_ready, machine.log_text = True, 'loading\n'
    with pytest.raises(server.NotReady):
        start(p, None, 'hand')
    exited = server._failure(ENV, p, server._Unverified(server.EXITED, resource=True))
    assert isinstance(exited, server.NotLoaded) and not isinstance(exited, server.NotReady)


def test_stop_with_an_unsaved_provider_stops_its_trial_server(tmp_path, machine):
    """j374 D2: a trial load runs an unsaved provider object (its own -c, its own checksum). Stopped with the saved
    record, the checksum differs: UNCHECKABLE, the server stays. Stopped with the trial object: it ends, the record goes,
    the hold ends."""
    saved = set_up(provider())
    trial = provider(start=(saved.start[0], '-c', '65536', *saved.start[1:]))  # the fake serves the last item's port
    start(trial, None, 'hand')
    with pytest.raises(Refusal, match='cannot check'):
        server.stop_server(ENV, saved.name, NOW, lambda run: None)
    assert is_up(saved) and exits(machine) == []
    assert server.stop_server(ENV, saved.name, NOW, lambda run: None, unsaved=trial) == []
    assert exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(saved) and holders() == []


def test_stop_of_nothing_refuses(machine):
    p = set_up(provider())
    with pytest.raises(Refusal, match='No local model server'):
        server.stop_server(ENV, p.name, NOW, lambda run: None)


def test_local_stop_mid_run_real_lock(tmp_path, machine):
    """pi local stop while a run's runner ends at the same moment: real file locks; one stop, no deadlock."""
    p = set_up(provider())
    start(p, lease(tmp_path))
    state = state_dir(ENV)
    write_record(state, 'j7-1', {'run': 'j7-1', 'job': 'j7', 'state': 'running'})
    server.update_lease(ENV, p.name, key_of(tmp_path), 'j7-1', 210, 2100, NOW)
    runner_ends, results = [], []

    def end_run(run):
        write_record(state, run, {'run': run, 'job': 'j7', 'state': 'stopped'})
        thread = threading.Thread(target=lambda: results.append(server.drop_lease(ENV, p.name, key_of(tmp_path), NOW,
                                                                                  opened)))
        thread.start()
        runner_ends.append(thread)

    server.stop_server(ENV, p.name, NOW, end_run)
    for thread in runner_ends:
        thread.join(20)
    assert len(runner_ends) == 1 and not runner_ends[0].is_alive() and len(results) == 1
    assert exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(p)


def test_drop_lease_leaves_lease_when_lock_busy(tmp_path, machine, monkeypatch):
    monkeypatch.setattr(server, 'LOCK_SLACK_SECONDS', 0.3)
    p = set_up(provider(health_seconds=1, stop_grace_seconds=0))
    start(p, lease(tmp_path))
    state = state_dir(ENV)
    write_record(state, 'j7-1', {'run': 'j7-1', 'job': 'j7', 'state': 'running'})
    server.update_lease(ENV, p.name, key_of(tmp_path), 'j7-1', 210, 2100, NOW)
    write_record(state, 'j7-1', {'run': 'j7-1', 'job': 'j7', 'state': 'done'})
    held, done = threading.Event(), threading.Event()

    def hold():
        with pi_file_lock(server.server_json(ENV, p.name).with_suffix('.lock'), NOW, '{holder} {path}', 1):
            held.set()
            done.wait(10)

    holder = threading.Thread(target=hold)
    holder.start()
    held.wait(10)
    try:
        assert server.drop_lease(ENV, p.name, key_of(tmp_path), NOW, opened) == []
        assert [each['run'] for each in record(p)['leases']] == ['j7-1'] and exits(machine) == []
    finally:
        done.set()
        holder.join(10)
    server.reconcile_local(ENV, NOW, opened)  # the run record ended: the lease reads dead, the server stops
    assert exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(p)


# -- gpu take, go: live servers and probes ---------------------------------------------------------------------------


def test_lock_order_no_deadlock(tmp_path, machine):
    """pi run (server.lock, then gpu.lock) and gpu take (gpu.lock only) at once: both return, exactly one wins."""
    p = set_up(provider())
    barrier, results = threading.Barrier(2), {}

    def local():
        barrier.wait()
        try:
            start(p, lease(tmp_path))
            results['local'] = True
        except server.MachineBusy:
            results['local'] = False

    def engine():
        barrier.wait()
        results['engine'] = engine_take(tmp_path)[0]

    threads = [threading.Thread(target=local), threading.Thread(target=engine)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert not any(thread.is_alive() for thread in threads)
    assert sorted(results.values()) == [False, True]


def test_gpu_take_blocked_by_hand_started_server(tmp_path, machine, capsys):
    p = set_up(provider())
    start(p, None, 'hand')
    capsys.readouterr()
    assert cli(tmp_path, 'gpu', 'take', '--kind', 'engine', '--job', 'j9', CLAUDE_CODE_SESSION_ID=SID_B,
               CLAUDE_PID='101') == 75
    assert capsys.readouterr().out == ('GPU held by local: server sinter-local. Wait: you will be '
                                       'told when it is free.\n')


def test_probe_counts_a_loaded_model_only(machine):
    """D5b as amended (j299 R13): a loopback endpoint outside server.json holds the GPU only while a model is loaded."""
    p = set_up(provider(mode='always-on'))
    assert server.probe_endpoints(ENV) == []  # nothing answers
    machine.serve_foreign(loaded=[])
    assert server.probe_endpoints(ENV) == []  # answers, no model loaded
    machine.serve_foreign(loaded=['m'])
    assert server.probe_endpoints(ENV) == [p.base_url]
    machine.serve_foreign(loaded=['m'], ps=[])  # Ollama: /api/ps answers first, nothing loaded
    assert server.probe_endpoints(ENV) == []
    machine.serve_foreign(loaded=[], ps=[{'name': 'm'}])
    assert server.probe_endpoints(ENV) == [p.base_url]


def test_probe_skips_a_server_of_its_own(tmp_path, machine):
    p = set_up(provider())
    start(p, lease(tmp_path))
    calls = len(machine.calls)
    assert server.probe_endpoints(ENV) == [] and len(machine.calls) == calls  # live_servers names it instead
    assert [each.what for each in server.live_servers(ENV)] == ['server sinter-local']


# -- failure paths (review fix round 1) ------------------------------------------------------------------------------


def run_on(tmp_path, p, run='j7-1', job='j7', pid=210):
    write_record(state_dir(ENV), run, {'run': run, 'job': job, 'state': 'running'})
    server.update_lease(ENV, p.name, key_of(tmp_path, job), run, pid, pid * 10, NOW)


def hold_lock(p):
    """server.lock held by another thread until the returned event is set; the thread is returned to join."""
    path = server.server_json(ENV, p.name).with_suffix('.lock')
    path.parent.mkdir(parents=True, exist_ok=True)
    held, done = threading.Event(), threading.Event()

    def hold():
        with pi_file_lock(path, NOW, '{holder} {path}', 1):
            held.set()
            done.wait(10)

    holder = threading.Thread(target=hold)
    holder.start()
    held.wait(10)
    return done, holder


def test_drop_lease_keeps_the_run_of_another_keep_up_lease(tmp_path, machine):
    """I1: a run's end drops its own lease only; a keep-up lease of another job keeps its live run and pid."""
    p = set_up(provider())
    start(p, lease(tmp_path, keep_up=True))
    run_on(tmp_path, p)
    start(p, lease(tmp_path, job='j8', pid=201))
    assert server.drop_lease(ENV, p.name, key_of(tmp_path, 'j8'), NOW, opened) == []
    assert [(each['job'], each['run'], each['pid']) for each in record(p)['leases']] == [('j7', 'j7-1', 210)]
    ended = []
    server.stop_server(ENV, p.name, NOW, ended.append)
    assert ended == ['j7-1']


def test_log_held_open_fails_the_start_with_nothing_held(tmp_path, machine, monkeypatch):
    """I2 (D2d): a log that cannot be rotated (another program holds it open) fails the start before anything is
    held: no GPU hold, no record."""
    p = set_up(provider())
    log = local_root(ENV) / 'logs' / 'sinter-local.log'
    log.parent.mkdir(parents=True)
    log.write_bytes(b'x' * server.LOG_ROTATE_BYTES)
    real = os.replace

    def replace_file(source, target):
        if Path(source) == log:
            raise PermissionError(13, 'used by another process', str(log))
        real(source, target)

    monkeypatch.setattr(os, 'replace', replace_file)
    with pytest.raises(Refusal, match='log'):
        start(p, lease(tmp_path))
    assert machine.spawned == [] and not is_up(p) and holders() == []


def test_failure_between_take_and_spawn_clears_and_wakes(tmp_path, machine, monkeypatch):
    """I2 (D2d): the take failing (gpu.lock busy past its wait) removes the starting record; an engine step that
    counted that record meanwhile is woken."""
    p = set_up(provider())

    def busy(*args, **kwargs):
        assert not engine_take(tmp_path)[0]  # it read the starting record lock-free and waits on it
        raise Refusal('Another command is changing the GPU record')

    monkeypatch.setattr(server, 'take', busy)
    with pytest.raises(Refusal, match='GPU record'):
        start(p, lease(tmp_path))
    assert machine.spawned == [] and not is_up(p) and holders() == []
    assert [each.job for each in gpu.freed_waiters(ENV)] == ['j9']


def test_gpu_record_unreachable_refuses_with_nothing_left(tmp_path, machine, monkeypatch):
    p = set_up(provider())

    def unreachable(*args, **kwargs):
        raise gpu.GpuUnreachable(gpu.gpu_path(ENV), 'a file stands where its folder should be')

    monkeypatch.setattr(server, 'take', unreachable)
    with pytest.raises(Refusal, match='GPU record unreachable'):
        start(p, lease(tmp_path))
    assert machine.spawned == [] and not is_up(p)


def test_spawn_failure_clears_the_hold(tmp_path, machine):
    p = set_up(provider())
    machine.crash = OSError('the server launcher failed (exit 3): breakaway refused')
    with pytest.raises(Refusal, match='did not start'):
        start(p, lease(tmp_path))
    assert not is_up(p) and holders() == [] and not server.server_json(ENV, p.name).with_suffix('.pid').exists()


def test_take_refused_after_the_check_keeps_this_run_waiting(tmp_path, machine, monkeypatch):
    """An engine step taking the GPU between acquire's check and its take: the start's record goes, and this run's
    own waiter stays waiting (its record's removal frees nothing it waits on)."""
    p = set_up(provider())
    monkeypatch.setattr(sessions_busy, 'busy_reasons', lambda env: [] if engine_take(tmp_path)[0] else ['?'])
    with pytest.raises(server.MachineBusy, match='GPU held by engine'):
        start(p, lease(tmp_path))
    assert [(each['job'], each['kind']) for each in waiters()] == [('j7', 'local')]
    assert gpu.freed_waiters(ENV) == [] and not is_up(p)


def test_server_exiting_while_loading_refuses_with_its_log(tmp_path, machine, monkeypatch):
    p = set_up(provider())
    machine.log_text = 'error: cannot open model\n'
    spawn = machine.spawn

    def exits_at_once(argv, log, pidfile):
        pid, began = spawn(argv, log, pidfile)
        machine.running.discard((pid, began))
        machine.up = False
        return pid, began

    monkeypatch.setattr(server, 'SPAWN', exits_at_once)
    with pytest.raises(Refusal, match='it exited'):
        start(p, lease(tmp_path))
    assert exits(machine) == [] and not is_up(p) and holders() == []


def test_join_of_a_server_failing_its_check_refuses_and_leaves_it(tmp_path, machine):
    p = set_up(provider())
    start(p, lease(tmp_path))
    machine.alias = 'other-model'
    with pytest.raises(Refusal, match='other-model'):
        start(p, lease(tmp_path, job='j8', pid=201))
    assert exits(machine) == [] and [each['job'] for each in record(p)['leases']] == ['j7']


def test_stop_that_outlives_the_kill_keeps_the_record(tmp_path, machine, monkeypatch):
    p = set_up(provider())
    start(p, lease(tmp_path))
    seam(monkeypatch, 'KILL_TREE', lambda pid, began, grace: None)
    with pytest.raises(Refusal, match='did not end'):
        server.stop_server(ENV, p.name, NOW, lambda run: None)
    assert is_up(p) and len(holders()) == 1


def make_unverifiable(machine, p, cause):
    if cause == 'provider removed':
        save_models(state_dir(ENV), Models({}, {}, {}))
    elif cause == 'provider changed':
        set_up(provider(start=(p.start[0], '--port', '9931', '--ctx-size', '8192')))
    elif cause == 'argv unreadable':
        machine.argv_of.pop(FIRST_SERVER_PID)
    else:  # a record another pid view wrote (a sandbox): its pid means another process here
        server.server_json(ENV, p.name).write_text(json.dumps({**record(p), 'view': 'another-view'}), encoding='utf-8')


@pytest.mark.parametrize('cause', ['provider removed', 'provider changed', 'argv unreadable', 'other view'])
def test_unverifiable_server_kept_while_it_answers(tmp_path, machine, cause):
    """I3 (D2b: wake only after exit): a stop that cannot check the recorded pid is the server Sinter started never
    kills it, and keeps its record and its waiters while its port answers; once nothing answers the record goes."""
    p = set_up(provider())
    start(p, lease(tmp_path))
    assert not engine_take(tmp_path)[0]
    make_unverifiable(machine, p, cause)
    with pytest.raises(Refusal, match='cannot check'):
        server.stop_server(ENV, p.name, NOW, lambda run: None)
    assert is_up(p) and exits(machine) == [] and gpu.freed_waiters(ENV) == []
    machine.up = False  # its port answers no more: gone for Sinter's purposes
    if cause == 'provider removed':  # j681 F4: no provider, no port to probe: never cleared from here
        with pytest.raises(Refusal, match='cannot check'):
            server.stop_server(ENV, p.name, NOW, lambda run: None)
        assert is_up(p) and gpu.freed_waiters(ENV) == []
        return
    woken = server.stop_server(ENV, p.name, NOW, lambda run: None)
    assert not is_up(p) and exits(machine) == [] and [each.job for each in woken] == ['j9']


def test_removed_provider_never_probes_the_records_base_url(tmp_path, machine):
    """j681 F4: probes use only the provider's configured base URL: a record's own baseUrl (a forged silent port)
    never clears a record whose provider is gone; the stop refuses, the record stays."""
    p = set_up(provider())
    start(p, lease(tmp_path))
    server.server_json(ENV, p.name).write_text(json.dumps({**record(p), 'baseUrl': 'http://127.0.0.1:9999/v1'}),
                                               encoding='utf-8')
    save_models(state_dir(ENV), Models({}, {}, {}))
    with pytest.raises(Refusal, match='cannot check'):
        server.stop_server(ENV, p.name, NOW, lambda run: None)
    assert is_up(p) and exits(machine) == [] and not any(':9999/' in url for url, _ in machine.calls)


def test_reconcile_of_a_record_from_another_view(tmp_path, machine):
    """I3: an orphan another pid view recorded is never killed from here; it stays while its port answers and does
    not stick once nothing does."""
    p = set_up(provider())
    start(p, lease(tmp_path))
    machine.running.discard((200, 2000))
    make_unverifiable(machine, p, 'other view')
    assert server.reconcile_local(ENV, NOW, opened) == [] and is_up(p)
    machine.up = False
    server.reconcile_local(ENV, NOW, opened)
    assert not is_up(p) and exits(machine) == []


def test_a_sandbox_never_clears_a_record_of_another_view(tmp_path, machine, monkeypatch):
    """I3: from a nested pid view (the Bash sandbox: each command its own namespace, maybe its own loopback) a silent
    port proves nothing about the host's server: never cleared nor probed from there."""
    p = set_up(provider())
    start(p, lease(tmp_path))
    machine.up, calls = False, len(machine.calls)
    seam(monkeypatch, 'pid_view', lambda: 'pid:[4026532999]')
    with pytest.raises(Refusal, match='cannot check'):
        server.stop_server(ENV, p.name, NOW, lambda run: None)
    assert is_up(p) and exits(machine) == [] and len(machine.calls) == calls


def hold_marker(machine, tmp_path, p):
    """A run-started server died and another program took its port: reconcile leaves a hold marker, j9 waiting."""
    start(p, lease(tmp_path))
    assert not engine_take(tmp_path)[0]
    machine.running -= {(FIRST_SERVER_PID, FIRST_SERVER_PID * 10), (200, 2000)}
    machine.serve_foreign()
    server.reconcile_local(ENV, NOW, opened)
    assert record(p).get('portHeld') is True and len(holders()) == 1


def test_a_sandbox_never_clears_a_hold_marker(tmp_path, machine, monkeypatch):
    """j681 P1: a hold marker (no pid) seen from a nested pid view is never probed there: a silent port from a sandbox
    proves nothing about the host's, so the hold and its waiters stay."""
    p = set_up(provider())
    hold_marker(machine, tmp_path, p)
    machine.up, calls = False, len(machine.calls)
    seam(monkeypatch, 'pid_view', lambda: 'pid:[4026532999]')
    assert server.reconcile_local(ENV, NOW, opened) == []
    assert is_up(p) and len(holders()) == 1 and gpu.freed_waiters(ENV) == [] and len(machine.calls) == calls


def test_spawn_without_a_start_time_fails_and_kills_nothing(tmp_path, machine, monkeypatch):
    """j681 P6: a launcher that read no start time: the start fails and says so, its process (never provable ours)
    is never killed, the record stays for a later check."""
    p = set_up(provider())
    spawn = machine.spawn

    def no_start(argv, log, pidfile):
        pid, _ = spawn(argv, log, pidfile)
        pidfile.write_text(json.dumps({'pid': pid, 'start': None, 'view': pid_view()}), encoding='utf-8')
        return pid, None

    monkeypatch.setattr(server, 'SPAWN', no_start)
    with pytest.raises(Refusal, match='(?s)did not start: no start time.*cannot check'):
        start(p, lease(tmp_path))
    assert exits(machine) == [] and is_up(p)


def test_other_server_up_records_the_waiter_its_stop_wakes(tmp_path, machine):
    """I4 (D2b): a run blocked by another on-demand server waits on it; that server's stop wakes it."""
    first, second = provider(), provider(name='second', port=9932)
    set_up(first, second)
    start(first, None, 'hand')
    with pytest.raises(server.MachineBusy, match='sinter-local'):
        start(second, lease(tmp_path, job='j8', pid=201))
    assert [(each['job'], each['kind']) for each in waiters()] == [('j8', 'local')]
    woken = server.stop_server(ENV, first.name, NOW, lambda run: None)
    assert [each.job for each in woken] == ['j8']


def test_two_providers_starting_at_once_wait_on_each_other(tmp_path, machine, monkeypatch):
    """I4: the other-server check sits in gpu.lock's check-and-set. A second provider's start whose intent lands
    after this start's first check refuses this take and records its waiter; that start's end wakes it."""
    first, second = provider(), provider(name='second', port=9932)
    set_up(first, second)
    intent = {'provider': 'second', 'starting': True, 'launcherPid': os.getpid(),
              'launcherStart': process_creation_time(os.getpid()), 'view': pid_view(),
              'holder': {'root': '', 'session': '', 'job': '', 'what': 'server second'}, 'leases': []}

    def second_starts(env):
        path = server.server_json(ENV, 'second')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(intent), encoding='utf-8')
        return []

    monkeypatch.setattr(sessions_busy, 'busy_reasons', second_starts)
    with pytest.raises(server.MachineBusy, match='second'):
        start(first, lease(tmp_path))
    assert not is_up(first) and holders() == []
    assert [(each['job'], each['kind']) for each in waiters()] == [('j7', 'local')]
    woken = server.stop_server(ENV, 'second', NOW, lambda run: None)
    assert [each.job for each in woken] == ['j7']


def test_on_demand_needs_a_loopback_url(tmp_path, machine):
    """M2 (D1): an on-demand server runs on this machine; an https URL elsewhere is never probed nor started."""
    p = set_up(provider(base_url='https://203.0.113.5:9931/v1'))
    with pytest.raises(Refusal, match='loopback'):
        start(p, lease(tmp_path))
    assert machine.spawned == [] and machine.calls == []


def test_unreadable_record_under_the_lock_is_never_taken_as_dead(tmp_path, machine, monkeypatch):
    """M3: server.json present but unreadable (a scanner holds it) under server.lock refuses; the live server keeps
    its record."""
    p = set_up(provider())
    start(p, lease(tmp_path))
    path, real = server.server_json(ENV, p.name), Path.read_text

    def read_text(self, *args, **kwargs):
        if self == path:
            raise PermissionError(13, 'being scanned', str(self))
        return real(self, *args, **kwargs)

    seam(monkeypatch, 'REPLACE_PAUSE_SECONDS', 0)
    monkeypatch.setattr(Path, 'read_text', read_text)
    with pytest.raises(Refusal, match='cannot be read'):
        start(p, lease(tmp_path, job='j8', pid=201))
    assert path.exists() and exits(machine) == []


def test_unreadable_run_record_never_breaks_the_readers(tmp_path, machine):
    """M4: a run record that cannot be read (here a folder in its place) counts as live; go and gpu take never fail
    on it."""
    p = set_up(provider())
    start(p, lease(tmp_path))
    server.update_lease(ENV, p.name, key_of(tmp_path), 'j7-1', 210, 2100, NOW)
    (state_dir(ENV) / RUNS_FOLDER / 'j7-1.json').mkdir(parents=True)
    assert [each.what for each in server.live_servers(ENV)] == ['server sinter-local']
    assert server.status_lines(ENV, NOW) == ['Local model: sinter-local up, started by run, runs: j7-1']


def test_server_lock_held_past_its_wait_is_machine_busy(tmp_path, machine, monkeypatch):
    """M6: another start or stop outlasting the bounded server.lock wait is a wait (exit 75), never a refusal."""
    monkeypatch.setattr(server, 'LOCK_SLACK_SECONDS', 0.3)
    p = set_up(provider(health_seconds=1, stop_grace_seconds=0))
    done, holder = hold_lock(p)
    try:
        with pytest.raises(server.MachineBusy, match='starting or stopping'):
            start(p, lease(tmp_path))
    finally:
        done.set()
        holder.join(10)
    assert machine.spawned == []


def test_taskkill_timeout_reads_as_not_delivered(monkeypatch):
    """M7: taskkill outliving its timeout is an undelivered ask (the forced kill follows), never an exception."""
    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired('taskkill', 30)

    monkeypatch.setattr(server_os.subprocess, 'run', slow)
    assert server_os._taskkill(4242, False) is False


def test_server_env_keeps_only_the_basics_and_gpu_selection():
    """M1: the server gets the runner's base env and GPU selection; never session identity, keys or LLAMA_* (they
    change the server outside its start checksum)."""
    source = {'PATH': 'p', 'SystemRoot': 'r', 'CUDA_VISIBLE_DEVICES': '0', 'GGML_CUDA_NO_PINNED': '1',
              'CLAUDE_PID': '1', 'SINTER_PI_RUN': 'j7-1', 'LLAMA_API_KEY': 'x', 'LLAMA_ARG_HOST': '0.0.0.0',
              'OPENAI_API_KEY': 'k'}
    assert server_os.server_env(source) == {'PATH': 'p', 'SystemRoot': 'r', 'CUDA_VISIBLE_DEVICES': '0',
                                            'GGML_CUDA_NO_PINNED': '1'}


def test_launcher_starts_the_server_with_that_env(tmp_path, monkeypatch):
    seen = {}

    class Started:
        pid = os.getpid()

    def popen(argv, **kwargs):
        seen.update(kwargs)
        return Started()

    monkeypatch.setattr(server_os.subprocess, 'Popen', popen)
    monkeypatch.setattr(sessions_pi_job, 'job_stance', lambda: sessions_pi_job.FREE)
    monkeypatch.setenv('LLAMA_API_KEY', 'x')
    monkeypatch.setenv('CLAUDE_PID', '1')
    assert server_os._launch(tmp_path / 'server.pid', tmp_path / 'server.log', ['program']) == 0
    assert seen['env'] == server_os.server_env(os.environ) and 'LLAMA_API_KEY' not in seen['env']


def test_launcher_runs_the_approved_path_only(tmp_path, monkeypatch):
    """T2 warning (T5): the program is argv[0] itself (Popen executable=): no PATH or extension lookup."""
    seen = {}

    class Started:
        pid = os.getpid()

    def popen(argv, **kwargs):
        seen.update(kwargs, argv=list(argv))
        return Started()

    monkeypatch.setattr(server_os.subprocess, 'Popen', popen)
    monkeypatch.setattr(sessions_pi_job, 'job_stance', lambda: sessions_pi_job.FREE)
    program = str(tmp_path / 'bin' / 'llama-server.exe')
    assert server_os._launch(tmp_path / 'server.pid', tmp_path / 'server.log', [program, '--port', '1']) == 0
    assert seen['executable'] == program and seen['argv'] == [program, '--port', '1']


def test_force_passes_an_engine_hold_never_another_server(tmp_path, machine):
    """M9 (T5): --force overrides a live engine holder only; one on-demand server per machine stays."""
    p, other = provider(), provider(name='other-local', port=9932)
    set_up(p, other)
    assert engine_take(tmp_path)[0]
    with pytest.raises(server.MachineBusy, match='GPU held by engine'):
        server.acquire(ENV, p, None, 'hand', NOW, opened)
    server.acquire(ENV, p, None, 'hand', NOW, opened, force=True)
    assert is_up(p) and [each['kind'] for each in holders()] == ['engine', 'local']
    with pytest.raises(server.MachineBusy, match='sinter-local'):
        server.acquire(ENV, other, None, 'hand', NOW, opened, force=True)


def test_stop_module_shadows_no_earlier_part():
    """T4-R2-M1: sessions.<name> answers with the first part holding it (_PARTS order): the stop module's own
    helpers carry names no other part holds."""
    import sessions
    assert not {'UNREADABLE', '_remove', '_int'} & set(vars(stop))
    for name in ('SERVER_FILE_UNREADABLE', '_remove_server_file', '_server_int'):
        holders_of = [part.__name__ for part in (sessions, *sessions._PARTS) if name in vars(part)]
        assert holders_of == ['sessions_pi_server_stop'], (name, holders_of)


def test_server_env_keeps_the_loader_path():
    """N6: LD_LIBRARY_PATH is a loader path, not a secret: a Linux CUDA build outside the default paths needs it."""
    assert server_os.server_env({'LD_LIBRARY_PATH': '/opt/cuda/lib64', 'PATH': 'p'}) == {
        'LD_LIBRARY_PATH': '/opt/cuda/lib64', 'PATH': 'p'}


def test_failed_start_carries_the_waiters_it_woke(tmp_path, machine, monkeypatch):
    """N1 (D2b): a start failing before its spawn frees the waiters that counted its starting record; its refusal
    carries them, so the caller prints their wake lines."""
    p = set_up(provider())

    def busy(*args, **kwargs):
        assert not engine_take(tmp_path)[0]
        raise Refusal('Another command is changing the GPU record')

    monkeypatch.setattr(server, 'take', busy)
    with pytest.raises(Refusal, match='GPU record') as caught:
        start(p, lease(tmp_path))
    assert [each.job for each in server.woken_of(caught.value)] == ['j9']


def test_failed_check_after_spawn_carries_the_waiters_it_woke(tmp_path, machine, monkeypatch):
    """N1 (D2b): an engine step blocked by the loading server is freed when the server fails its check and stops;
    the refusal carries that waiter."""
    p = set_up(provider())
    machine.alias = 'other-model'
    spawn = machine.spawn

    def spawn_then_engine_waits(argv, log, pidfile):
        spawned = spawn(argv, log, pidfile)
        assert not engine_take(tmp_path)[0]
        return spawned

    monkeypatch.setattr(server, 'SPAWN', spawn_then_engine_waits)
    with pytest.raises(Refusal, match='other-model') as caught:
        start(p, lease(tmp_path))
    assert exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(p)
    assert [each.job for each in server.woken_of(caught.value)] == ['j9']


def test_unidentified_start_keeps_its_check_failure(tmp_path, machine, monkeypatch):
    """N5: a start failing its check whose process cannot be identified for the stop (command line unreadable) keeps
    the check's failure in its refusal, and never says the port answers: no probe ran."""
    p = set_up(provider())
    machine.alias = 'other-model'
    spawn = machine.spawn

    def spawn_unreadable(argv, log, pidfile):
        pid, began = spawn(argv, log, pidfile)
        machine.argv_of.pop(pid)
        return pid, began

    monkeypatch.setattr(server, 'SPAWN', spawn_unreadable)
    with pytest.raises(Refusal, match='cannot check') as caught:
        start(p, lease(tmp_path))
    assert 'other-model' in str(caught.value) and 'port still answers' not in str(caught.value)
    assert exits(machine) == []


def test_record_of_another_view_says_how_to_clear_it(tmp_path, machine, monkeypatch):
    """N4: a record another pid view wrote, seen from a nested one (its sandbox maybe gone): the refusal says to run
    the verb on the host or delete the record's files; no probe ran, so it never says the port answers."""
    p = set_up(provider())
    start(p, lease(tmp_path))
    seam(monkeypatch, 'pid_view', lambda: 'pid:[4026532999]')
    with pytest.raises(Refusal, match='cannot check') as caught:
        server.stop_server(ENV, p.name, NOW, lambda run: None)
    text, path = str(caught.value), server.server_json(ENV, p.name)
    assert 'on the host' in text and str(path.with_suffix('.pid')) in text and 'port still answers' not in text


def test_record_not_utf8_reads_as_no_record(tmp_path, machine):
    """N2: server.json bytes that are not UTF-8 (a torn or foreign write) read as no record: go and gpu take never
    fail on it."""
    p = set_up(provider())
    path = server.server_json(ENV, p.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'\xff\xfe{"pid": 1}')
    assert server.live_servers(ENV) == [] and server.status_lines(ENV, NOW) == []
    assert engine_take(tmp_path)[0]


# -- final fix pass (j352: final review I2) ------------------------------------------------------------------------


def test_own_engine_step_blocking_a_run_names_its_release(tmp_path, machine):
    """Final review I2: a run blocked by its own session's engine step records no waiter (only its release frees
    it), so its text names the release, never a wake."""
    p = set_up(provider())
    assert engine_take(tmp_path, env=ENV, session=SID_A, job='j3')[0]
    with pytest.raises(server.MachineBusy) as busy:
        start(p, lease(tmp_path))
    assert str(busy.value) == ('GPU held by your own engine step (j3): run sessions.py gpu release --job j3, then run '
                               'again.')
    assert waiters() == [] and machine.spawned == []


def test_hand_start_blocked_by_an_engine_step_names_force(tmp_path, machine):
    """Final review I2 (spec D2): a hand start records no waiter, so no wake comes: its text names --force."""
    p = set_up(provider())
    assert engine_take(tmp_path)[0]
    with pytest.raises(server.MachineBusy) as busy:
        server.acquire(ENV, p, None, 'hand', NOW, opened)
    text = str(busy.value)
    assert text.startswith(f'GPU held by engine: {SID_B[:8]} j9 (') and 'you will be told' not in text
    assert 'pi local start sinter-local --force' in text and waiters() == []


# -- the real kill -------------------------------------------------------------------------------------------------


def test_kill_skips_reused_pid():
    """The real kill_tree re-checks the start on the process it opened: a pid naming another start is left alone.
    Tried on a child Python process this test starts."""
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        began = process_creation_time(child.pid)
        if began is None:
            pytest.skip('no process start on this platform')
        server_os.kill_tree(child.pid, began + 10 ** 9, 0)
        assert child.poll() is None
        server_os.kill_tree(child.pid, began, 0)
        assert child.wait(timeout=15) is not None
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=15)


def test_gpu_lock_busy_is_a_wait_for_a_run(tmp_path, machine, monkeypatch):
    """Final review M3 (plan: 75 for every wait): gpu.lock busy past its wait, at the check or at the take, is
    MachineBusy (exit 75), with nothing left behind."""
    p = set_up(provider())

    def busy(*args, **kwargs):
        raise gpu.GpuBusy('Another command is changing the GPU record (pid 1).')

    for name in ('gpu_wait', 'take'):
        with monkeypatch.context() as patch:
            patch.setattr(server, name, busy)
            with pytest.raises(server.MachineBusy, match='changing the GPU record'):
                start(p, lease(tmp_path))
        assert machine.spawned == [] and not is_up(p)


# -- final fix pass, part 2 (j352: final review M1, M2, M4) --------------------------------------------------------


def test_hand_server_hold_never_goes_stale_and_the_gpu_line_names_it(tmp_path, machine):
    """Final review M2: a hand start from a terminal holds with no process; past engineStepMaxMinutes its hold stays
    while its server is up (no stale note, no false wake) and the GPU line names it."""
    p = set_up(provider())
    start(p, None, 'hand', env={})
    later = NOW + timedelta(minutes=gpu.DEFAULT_MAX_MINUTES + 1)
    root = project(tmp_path)
    taken, _ = gpu.take(ENV_B, 'engine', root, SID_B, 'j9', 'engine step', later, server.live_servers(ENV_B), [],
                        opened, None)
    data = json.loads(gpu.gpu_path(ENV).read_text(encoding='utf-8'))
    assert not taken and [each['what'] for each in data['holders']] == ['server sinter-local'] and data['stale'] == []
    assert gpu.gpu_line(ENV, later) == 'GPU: local, server sinter-local'


def test_board_gpu_line_names_a_live_server_without_a_hold(tmp_path, machine):
    """Final review M2: a server holding the GPU through server.json alone (its starter's hold gone) shows on the GPU
    line too, never `GPU: free` beside it."""
    p = set_up(provider())
    start(p, None, 'hand', env={})
    gpu.gpu_path(ENV).write_text(json.dumps({'holders': []}), encoding='utf-8')
    assert gpu.gpu_line(ENV, NOW) == 'GPU: local, server sinter-local, started by hand'


def test_server_hold_ends_once_its_server_is_down(tmp_path, machine, monkeypatch):
    """Final review M4 (+M2): a stop whose GPU write meets a busy gpu.lock still ends; the hold it left ends at the
    next locked read, as its server is not up, and that read frees the waiters."""
    p = set_up(provider())
    start(p, lease(tmp_path))
    assert not engine_take(tmp_path)[0]

    def busy(*args):
        raise gpu.GpuBusy('Another command is changing the GPU record (pid 1).')

    seam(monkeypatch, 'server_gone', busy)
    assert server.stop_server(ENV, p.name, NOW, lambda run: None) == []
    assert not is_up(p) and [each['what'] for each in holders()] == ['server sinter-local']
    blocker, woken = gpu.blocking_holder(ENV, 'engine', NOW, [], [], opened)
    assert blocker is None and [(each.session, each.job) for each in woken] == [(SID_B, 'j9')]
    assert holders() == []


def test_gpu_release_and_free_keep_a_server_hold_while_it_is_up(tmp_path, machine, capsys):
    """Final review M1: bare gpu release and gpu free leave an up server's hold (the model stays loaded) and name
    pi local stop; once that server is down the hold is released as any other."""
    p = set_up(provider())
    start(p, lease(tmp_path))
    session = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100'}
    assert cli(tmp_path, 'gpu', 'release', **session) == 0
    kept = gpu.SERVER_KEPT.format(provider='sinter-local')
    assert capsys.readouterr().out == f'GPU holds released: 0.\n{kept}\n'
    with pytest.raises(Refusal, match='pi local stop sinter-local'):
        gpu.free(ENV, gpu.job_key(project(tmp_path), 'j7'), NOW)
    assert [each['what'] for each in holders()] == ['server sinter-local']
    machine.running.discard((FIRST_SERVER_PID, FIRST_SERVER_PID * 10))  # its process ended unseen
    assert cli(tmp_path, 'gpu', 'release', **session) == 0
    assert capsys.readouterr().out == 'GPU holds released: 1.\n' and holders() == []


def test_server_file_held_open_is_a_refusal_the_cleanup_prints(tmp_path, machine, monkeypatch, capsys):
    """Final review M9: server.json held open past the retries (a scanner) is a Refusal the run's end prints, never a
    traceback; the record stays for the next pi verb to retry."""
    p = set_up(provider())
    start(p, lease(tmp_path))
    real = Path.unlink

    def held(self, *args, **kwargs):
        if self.name == 'sinter-local.json':
            raise PermissionError(13, 'The process cannot access the file')
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', held)
    monkeypatch.setattr(stop, 'REPLACE_PAUSE_SECONDS', 0)
    assert server.drop_lease(ENV, p.name, key_of(tmp_path), NOW, opened) == []
    assert 'cannot be removed' in capsys.readouterr().err and is_up(p)


def test_spawn_failure_after_the_server_started_stops_it(tmp_path, machine):
    """Ledger T4-OS1: the launcher failing after the server started (its pidfile written) stops what the pidfile names,
    so no loaded server is left untracked."""
    p = set_up(provider())
    machine.crash = OSError('the server launcher failed (exit 3)')
    with pytest.raises(Refusal, match='did not start'):
        start(p, lease(tmp_path))
    assert exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(p) and holders() == []
