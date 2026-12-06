"""pi run on local providers (j272 Task 6; spec D1, D2, D2b, D5): refusals before any server, the lease from acquire
to the runner to every end, always-on endpoint checks, the key in Pi's env only, local budgets, per-provider billing.
The fake PC is test_pi_server's Machine; the pi run rig is test_pi_run's Pi; a launched run's runner is this test
process (stand_in): no real server, Pi, download or network."""
import contextlib
import json
import os
import sys
from dataclasses import replace

import pytest

import sessions_gpu as gpu
import sessions_pi
import sessions_pi_local
import sessions_pi_models
import sessions_pi_run_local as run_local
import sessions_pi_runner as runner
import sessions_pi_server as server
import sessions_pi_state as pi_state
from helpers import NOW, SID_B, cli
from sessions_base import Refusal
from sessions_busy import MACHINE_BUSY
from sessions_files import load_session_files
from sessions_pi_land import stopper_ids
from sessions_pi_local import key_env_name, key_path, write_key
from sessions_pi_state import Budget, ModelEntry, Models
from test_pi_run import ME, Pi, stand_in
from test_pi_runner import tally_of
from test_pi_server import KEY, engine_take, machine, provider  # noqa: F401 - machine: the fake PC fixture

LOCAL = 'sinter-local'
VARIABLE = key_env_name(LOCAL)
COUNTS = {'monthly_usd': None, 'max_run_usd': None, 'max_turns': 50, 'max_minutes': 10, 'idle_minutes': 5,
          'fix_rounds': 1}
TERMINAL = {}  # no CLAUDE_CODE_SESSION_ID: the user's terminal
REMOTE = 'https://models.example.org/v1'


def local_provider(mode='on-demand', **changes):
    if mode == 'always-on':
        changes = {'start': (), 'vram_gb': None, 'ram_gb': None, **changes}
    return provider(LOCAL, mode=mode, **changes)


def install(state, p, entries=('qwen',), projects=()):
    """The local provider, its key, its entries and count-only budget, and Pi's own provider entry."""
    models = pi_state.load_models(state)
    added = {name: ModelEntry(name, f'{LOCAL}/model-a', 'off', ('mechanical',), 1, tuple(projects), '')
             for name in entries}
    pi_state.save_models(state, replace(models, entries={**models.entries, **added},
                                        budgets={**models.budgets, LOCAL: Budget(**COUNTS)}, local={LOCAL: p}))
    write_key(key_path(ME, LOCAL), KEY)
    agent = sessions_pi_local.PI_AGENT_DIR
    agent.mkdir(parents=True, exist_ok=True)
    (agent / 'models.json').write_text(json.dumps({'providers': {LOCAL: {
        'baseUrl': p.base_url, 'apiKey': '$' + VARIABLE, 'models': [{'id': 'model-a'}]}}}), encoding='utf-8')
    return p


@pytest.fixture
def rig(tmp_path, monkeypatch, machine):
    pi = Pi(tmp_path, monkeypatch)
    monkeypatch.setattr(runner, 'launch', stand_in)
    pi.machine = machine
    yield pi
    pi.finish()


def run(rig, model='qwen', job='j7', who=ME, extra=()):
    return cli(rig.root, *rig.argv(job=job, model=model, extra=extra), **who)


def server_record():
    path = server.server_json(ME, LOCAL)
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None


def exits(machine):
    return [event for event in machine.events if event[0] == 'exit']


def stuck_lines(rig):
    files = load_session_files(run_local.project_of(rig.root, ME))
    return [(file.status.stuck, file.status.stuck_on) for file in files.values()
            if file.status is not None and file.status.stuck]


def end_runner(rig, run_id='j7-1', state='done'):
    """The stand-in runner ends its run as the runner does: record ended, then its own release."""
    record = {**rig.record(run_id), 'state': state, 'reason': '', 'ended': NOW.isoformat()}
    pi_state.write_record(rig.state, run_id, record)
    run_local.runner_ended(record)


# -- refusals before any server -------------------------------------------------------------------------------------


def test_refused_run_starts_no_server(rig, capsys):
    install(rig.state, local_provider())
    assert cli(rig.root, *rig.argv(model='qwen', tier='hard'), **ME) != 0
    assert 'not trusted at tier hard' in capsys.readouterr().out
    assert rig.machine.spawned == [] and server_record() is None


def test_dispatcher_env_key_refused(rig, capsys):
    install(rig.state, local_provider())
    assert run(rig, who={**ME, VARIABLE: KEY}) != 0
    assert VARIABLE in capsys.readouterr().out
    assert rig.machine.spawned == []


def test_provider_changed_refuses(rig, capsys):
    p = install(rig.state, local_provider())
    (sessions_pi_local.PI_AGENT_DIR / 'models.json').write_text(json.dumps({'providers': {LOCAL: {
        'baseUrl': 'http://127.0.0.1:9932/v1', 'models': [{'id': 'model-a'}]}}}), encoding='utf-8')
    assert run(rig) != 0
    assert f'provider {p.name} changed outside setup' in capsys.readouterr().out
    assert rig.machine.spawned == []


def test_at_once_per_provider_not_entry(rig, capsys):
    install(rig.state, local_provider(), entries=('qwen', 'qwen2'))
    assert run(rig) == 0
    assert run(rig, model='qwen2', job='j6') != 0
    assert 'one run on it at once (j7-1 runs on it now)' in capsys.readouterr().out
    assert len(rig.machine.spawned) == 1 and pi_state.read_run(rig.state, 'j6-1') is None


def test_loopback_needs_no_projects(rig):
    p = install(rig.state, local_provider())
    sessions_pi_models.check_entry(pi_state.load_models(rig.state).entries['qwen'], TERMINAL, p)
    assert run(rig) == 0
    assert rig.record()['local'] == {'provider': LOCAL, 'mode': 'on-demand'}
    assert len(rig.machine.spawned) == 1


def test_remote_always_on_needs_projects(rig, capsys):
    p = install(rig.state, local_provider('always-on', base_url=REMOTE))
    with pytest.raises(Refusal, match='name each project'):
        sessions_pi_models.check_entry(pi_state.load_models(rig.state).entries['qwen'], TERMINAL, p)
    assert run(rig) != 0
    assert 'is not among its projects' in capsys.readouterr().out
    assert rig.machine.calls == []


def test_keep_up_refused_off_on_demand(rig, capsys):
    assert run(rig, model='haiku', extra=('--keep-up',)) != 0
    assert '--keep-up keeps an on-demand' in capsys.readouterr().out


# -- budgets and billing --------------------------------------------------------------------------------------------


def test_usd_budget_refused_for_local():
    data = {'monthlyUsd': 5, 'maxTurns': 9, 'maxMinutes': 9, 'idleMinutes': 9, 'fixRounds': 1}
    with pytest.raises(ValueError, match='no spend'):
        pi_state.budget_from(LOCAL, data, local=True)
    assert pi_state.budget_from(LOCAL, data).monthly_usd == 5.0  # an API provider keeps its USD caps


def test_local_budget_needs_count_caps(tmp_path):
    with pytest.raises(ValueError, match='idleMinutes'):
        pi_state.budget_from(LOCAL, {'maxTurns': 9, 'maxMinutes': 9, 'fixRounds': 1}, local=True)
    p = local_provider()
    pi_state.save_models(pi_state.state_dir(ME), Models({}, {}, {LOCAL: p}))
    assert cli(tmp_path, 'pi', 'models', 'budget', LOCAL, '--max-turns', '9', '--fix-rounds', '1') == 2
    assert cli(tmp_path, 'pi', 'models', 'budget', LOCAL, '--max-turns', '9', '--max-minutes', '9',
               '--idle-minutes', '9', '--fix-rounds', '1') == 0


def test_zero_cost_local_no_catalog_miss():
    models = Models({}, {}, {LOCAL: local_provider()})
    assert runner.api_billed(LOCAL, models) is False
    assert runner.cap_hit(tally_of(cost=0.0), Budget(**COUNTS), 0.0, 1000.0, 1000.0,
                          runner.api_billed(LOCAL, models)) is None


def test_api_provider_still_billed():
    models = Models({}, {}, {LOCAL: local_provider()})
    assert runner.api_billed('anthropic', models) is True
    assert runner.cap_hit(tally_of(cost=0.0), Budget(**COUNTS), 0.0, 1000.0, 1000.0,
                          runner.api_billed('anthropic', models)) == 'catalog-miss'


def test_models_list_shows_local_no_spend(tmp_path, capsys):
    install(pi_state.state_dir(ME), local_provider())
    assert cli(tmp_path, 'pi', 'models') == 0
    out = capsys.readouterr().out
    assert 'qwen: sinter-local/model-a' in out and 'local, no spend, on-demand' in out


# -- the key reaches Pi only ----------------------------------------------------------------------------------------


@pytest.fixture
def local_runner(tmp_path, monkeypatch):
    state = pi_state.state_dir(ME)
    install(state, local_provider())
    (state / pi_state.RUNS_FOLDER).mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv(VARIABLE, 'from-the-environment')  # never carried: worker_env keeps its allowlist
    worker = runner._Runner(state, 'j7-1')
    worker.record = {'run': 'j7-1', 'provider': LOCAL, 'local': {'provider': LOCAL, 'mode': 'on-demand'},
                     'clone': str(tmp_path)}
    worker.budget = Budget(**COUNTS)
    return worker


def test_local_run_key_only_in_pi_env(local_runner):
    pi_env = local_runner.pi_env()
    assert pi_env[VARIABLE] == KEY
    assert VARIABLE not in local_runner.env
    api = runner._Runner(local_runner.state, 'j8-1')
    api.record = {'run': 'j8-1', 'provider': 'anthropic'}
    assert VARIABLE not in api.pi_env()


def test_test_command_env_lacks_key(local_runner, tmp_path):
    show = tmp_path / 'show.py'
    show.write_text(f'import os\nprint(repr(os.environ.get({VARIABLE!r})))\n', encoding='utf-8')
    local_runner.record['test'] = f'"{sys.executable}" "{show}"'
    local_runner.pi_env()
    assert local_runner.tests() == 0
    assert local_runner.file('test.txt').read_text(encoding='utf-8').strip() == 'None'


# -- always-on ------------------------------------------------------------------------------------------------------


def test_always_on_down_75_then_refused(rig, capsys):
    p = install(rig.state, local_provider('always-on'))
    marker = server.server_file(ME, LOCAL, run_local.DOWN_SUFFIX)
    assert run(rig) == MACHINE_BUSY
    assert 'does not answer' in capsys.readouterr().out
    assert marker.exists() and pi_state.read_run(rig.state, 'j7-1') is None
    assert any('local endpoint sinter-local down' in text and on == 'blocked' for text, on in stuck_lines(rig))
    assert run(rig) != 0
    assert 'endpoint down; check the server' in capsys.readouterr().out
    rig.machine.up = True  # the deployer's server is back: answers on its port with the key
    assert run(rig) == 0
    assert not marker.exists() and rig.machine.spawned == []
    assert (p.base_url + '/models', KEY) in rig.machine.calls


# -- on-demand: busy, the lease, every end --------------------------------------------------------------------------


def test_machine_busy_sets_stuck_and_75(rig, capsys):
    install(rig.state, local_provider())
    rig.machine.busy = ['a heavy program runs']
    assert run(rig) == MACHINE_BUSY
    assert 'Machine busy: a heavy program runs' in capsys.readouterr().out
    assert any('Machine busy' in text and on == 'blocked' for text, on in stuck_lines(rig))
    assert rig.machine.spawned == [] and pi_state.read_run(rig.state, 'j7-1') is None


def test_on_demand_refuses_without_gpu_store(rig, monkeypatch, capsys):
    install(rig.state, local_provider())

    def unreachable(*args, **kwargs):
        raise gpu.GpuUnreachable(gpu.gpu_path(ME), 'a file stands where its folder should be')

    monkeypatch.setattr(server, 'gpu_wait', unreachable)
    assert run(rig) != 0
    assert 'GPU record unreachable' in capsys.readouterr().out
    assert rig.machine.spawned == [] and pi_state.read_run(rig.state, 'j7-1') is None


def test_run_end_drops_lease_and_stops(rig):
    install(rig.state, local_provider())
    assert run(rig) == 0
    leases = server_record()['leases']
    assert [(lease['run'], lease['pid']) for lease in leases] == [('j7-1', os.getpid())]
    end_runner(rig)
    assert len(exits(rig.machine)) == 1 and server_record() is None


def test_runner_go_releases_at_its_end(rig, monkeypatch):
    install(rig.state, local_provider())
    pi_state.write_record(rig.state, 'j7-1', {'run': 'j7-1', 'job': 'j7', 'state': 'starting', 'provider': LOCAL,
                                              'local': {'provider': LOCAL, 'mode': 'on-demand'}})
    released = []
    monkeypatch.setattr(run_local, 'runner_ended', lambda record: released.append(record.get('state')))
    monkeypatch.setattr(runner._Runner, 'loop', lambda self: ('done', ''))
    assert runner._Runner(rig.state, 'j7-1').go() == 0
    assert released == ['done']


def test_pi_stop_force_drops_lease(rig, monkeypatch, capsys):
    install(rig.state, local_provider())
    assert run(rig) == 0

    def kill(pid):  # the stand-in runner is this test process: its record says it died
        pi_state.write_record(rig.state, 'j7-1', {**rig.record(), 'runnerPid': 1, 'runnerStart': 1})

    monkeypatch.setattr(sessions_pi, 'kill_tree', kill)
    assert cli(rig.root, 'pi', 'stop', 'j7-1', '--force') == 0
    assert 'stopped (forced)' in capsys.readouterr().out
    assert rig.record()['state'] == 'stopped'
    assert len(exits(rig.machine)) == 1 and server_record() is None


def test_keep_up_flag_keeps_server(rig, capsys):
    install(rig.state, local_provider())
    assert run(rig, extra=('--keep-up',)) == 0
    end_runner(rig)
    assert exits(rig.machine) == []
    [lease] = server_record()['leases']
    assert lease['keepUp'] is True and lease['run'] == ''
    assert lease['session'] in stopper_ids(rig.root, ME)  # T5-N5: the id space pi local stop compares
    assert cli(rig.root, 'pi', 'local', 'stop', LOCAL, **ME) == 0, capsys.readouterr().out
    assert len(exits(rig.machine)) == 1 and server_record() is None


def test_lease_calls_never_under_start_lock(rig, monkeypatch):
    install(rig.state, local_provider())
    held, seen = [False], []
    real_start, real_server = sessions_pi.start_lock, server.server_lock

    @contextlib.contextmanager
    def start_lock(*args, **kwargs):
        with real_start(*args, **kwargs):
            held[0] = True
            try:
                yield
            finally:
                held[0] = False

    @contextlib.contextmanager
    def server_lock(*args, **kwargs):
        seen.append(held[0])
        with real_server(*args, **kwargs):
            yield

    monkeypatch.setattr(sessions_pi, 'start_lock', start_lock)
    monkeypatch.setattr(server, 'server_lock', server_lock)
    assert run(rig) == 0  # acquire, then update_lease
    end_runner(rig)  # drop_lease
    monkeypatch.setattr(sessions_pi, 'make_clone', lambda *args, **kwargs: (_ for _ in ()).throw(OSError('disk full')))
    assert run(rig, job='j6') == 1  # acquire, then the failure's drop_lease after _end_unstarted
    assert len(seen) >= 4 and not any(seen)
    assert pi_state.read_run(rig.state, 'j6-1').record['state'] == 'failed'
    assert server_record() is None and len(exits(rig.machine)) == 2


def test_runner_end_release_leaves_waiter_visible(rig, tmp_path, capsys):
    install(rig.state, local_provider())
    assert run(rig) == 0
    taken, holder = engine_take(tmp_path, env={'CLAUDE_PID': '101'}, session=SID_B, job='j9')
    assert not taken and holder.kind == 'local'
    end_runner(rig)  # the runner has no caller: the waiter moves to freed, nothing printed
    assert [(waiter.session, waiter.job) for waiter in gpu.freed_waiters(ME)] == [(SID_B, 'j9')]
    capsys.readouterr()
    assert cli(rig.root, 'pi', 'status', **ME) == 0
    assert 'GPU free:' in capsys.readouterr().out


def test_local_stop_wakes_same_project_waiter(rig, tmp_path, capsys):
    """Ruling T6-a: pi local names a freed waiter by the caller's project, so a same-project one gets its line."""
    install(rig.state, local_provider())
    assert cli(rig.root, 'pi', 'local', 'start', LOCAL, **ME) == 0
    taken, holder = engine_take(tmp_path, env={'CLAUDE_PID': '101'}, session=SID_B, job='j9')
    assert not taken and holder.kind == 'local'
    capsys.readouterr()
    assert cli(rig.root, 'pi', 'local', 'stop', LOCAL, **ME) == 0
    assert 'waits - send it one line' in capsys.readouterr().out
