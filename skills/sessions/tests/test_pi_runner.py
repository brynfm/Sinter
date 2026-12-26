"""Pi runner (j240 Task 5; spec D2 spawn + run loop, D3 flags): the event tally, round status, caps, the run loop
against a fake Pi (fake_pi.py through the PI_COMMAND seam: never real Pi, never API tokens), the Job Object's end.
Every run is a separate runner process: the runner puts itself in a kill-on-close job and ends it, never pytest."""
import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import outside_hook_core as core
import outside_hook_plan as plans
import sessions_pi_identity
import sessions_pi_job
import sessions_pi_models
import sessions_pi_runner as runner
import sessions_pi_spend as spend
import sessions_pi_state as pi_state
from sessions_base import DETACHED_PROCESS, NO_WINDOW, TEXT_MAX, Refusal, State, process_creation_time, process_state
from sessions_pi_state import Budget, ModelEntry, Models

TESTS = Path(__file__).resolve().parent
SKILL = TESTS.parent / 'skill'
FAKE = TESTS / 'fake_pi.py'
SAMPLE = TESTS / 'data' / 'pi_events_sample.jsonl'
WAIT = 60
QUIET = NO_WINDOW if sys.platform == 'win32' else 0
SAMPLE_COST = 0.00085673  # the seven assistant message_end costs in the captured stream
RUN = 'j7-1'


# -- events in the captured stream's shapes ----------------------------------------------------------------------------

def assistant(cost=0.01, text='Done.', stop='stop', tokens=(10, 5, 100, 20)):
    given, made, read, written = tokens
    return {'type': 'message_end', 'message': {
        'role': 'assistant', 'content': [{'type': 'text', 'text': text}], 'api': 'anthropic-messages',
        'provider': 'anthropic', 'model': 'claude-haiku-5-5',
        'usage': {'input': given, 'output': made, 'cacheRead': read, 'cacheWrite': written,
                  'totalTokens': given + made + read + written,
                  'cost': {'input': 0, 'output': 0, 'cacheRead': 0, 'cacheWrite': 0, 'total': cost,
                           'totalFromProvider': False}},
        'stopReason': stop}}


def tool_result(text, details=None):
    """A tool result as Pi emits it; a blocked call's reason is its whole text (agent-loop createErrorToolResult)."""
    return {'type': 'message_end', 'message': {
        'role': 'toolResult', 'toolCallId': 'toolu_1', 'toolName': 'read', 'content': [{'type': 'text', 'text': text}],
        'details': details or {}, 'isError': True}}


def settled(aborted=False):
    return {'type': 'agent_settled', 'aborted': aborted}


def session_entry(cost, role='assistant'):
    return {'type': 'message', 'id': 'a1', 'parentId': None, 'timestamp': '2026-12-02T00:00:00.000Z',
            'message': {'role': role, 'content': [], 'usage': {'input': 1, 'output': 1, 'cacheRead': 0, 'cacheWrite': 0,
                                                               'cost': {'total': cost}}}}


def sample_events():
    return [json.loads(line) for line in SAMPLE.read_text(encoding='utf-8').splitlines()]


# -- pure parts ----------------------------------------------------------------------------------------------------

def test_argv_exact(tmp_path):
    record = {'run': RUN, 'piModel': 'anthropic/claude-haiku-5-5', 'thinking': 'off',
              'sessionDir': str(tmp_path / 'sessions')}
    brief, fix = tmp_path / 'runs' / f'{RUN}.brief.md', tmp_path / 'runs' / f'{RUN}.fix-1.md'
    head = ['--mode', 'json', '-p', '--model', 'anthropic/claude-haiku-5-5', '--thinking', 'off',
            '--session-dir', str(tmp_path / 'sessions')]
    middle = ['-ne', '-e', str(SKILL / 'pi' / 'sinter-guard.ts'), '-ns', '-np', '--no-themes', '--no-mcp', '-na',
              '--append-system-prompt', str(SKILL / 'pi' / 'worker.md'), '--tools']
    assert runner.pi_argv(record, False, brief) == [
        *head, '--session-id', 'sinter-j7-1', *middle, 'read,grep,find,ls,edit,write', f'@{brief}']
    assert runner.pi_argv(record, True, fix) == [
        *head, '--session', 'sinter-j7-1', *middle, 'read,grep,find,ls,edit,write', f'@{fix}']
    assert runner.pi_argv({**record, 'readOnly': True, 'session': 'sinter-j7-0'}, True, fix) == [
        *head, '--session', 'sinter-j7-0', *middle, 'read,grep,find,ls', f'@{fix}']


def test_guard_config_absolute_outside_clone(tmp_path):
    state, clone = tmp_path / 'state', tmp_path / 'state' / 'work' / RUN
    brief = state / 'runs' / f'{RUN}.brief.md'
    path = runner.write_guard_config(state, RUN, sys.executable, clone, brief)
    assert path == state / 'runs' / f'{RUN}.guard.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    assert data == {'python': os.path.abspath(sys.executable), 'guard': str(SKILL / 'pi' / 'guard_pi.py'),
                    'clone': str(clone), 'brief': str(brief)}
    assert all(os.path.isabs(value) for value in data.values())
    with pytest.raises(ValueError):
        runner.write_guard_config(state, RUN, sys.executable, clone, clone / 'brief.md')


def test_guard_unavailable_text_matches_the_guard():
    spec = importlib.util.spec_from_file_location('guard_pi_for_runner', SKILL / 'pi' / 'guard_pi.py')
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    assert runner.GUARD_UNAVAILABLE == guard.UNAVAILABLE
    assert f'"{runner.GUARD_UNAVAILABLE}"' in (SKILL / 'pi' / 'sinter-guard.ts').read_text(encoding='utf-8')


def test_feed_sums_usage_from_sample_fixture():
    tally = runner.Tally()
    events = sample_events()
    for number, event in enumerate(events):
        runner.feed(tally, event, float(number))
    ends = [event['message'] for event in events
            if event['type'] == 'message_end' and event['message']['role'] == 'assistant']
    assert tally.turns == len(ends) == 7
    assert tally.cost == pytest.approx(sum(message['usage']['cost']['total'] for message in ends))
    assert tally.cost == pytest.approx(SAMPLE_COST)
    assert tally.tokens == {'input': 16, 'output': 419, 'cacheRead': 19613, 'cacheWrite': 3596}
    assert tally.settled and not tally.aborted and tally.stop_reason == 'stop'
    assert tally.last_event_at == len(events) - 1 and tally.guard_failures_in_row == 0
    assert runner.round_status(tally) == ('ok', '')
    assert runner.assistant_text(events[103]) == 'DONE'


def test_feed_counts_subagent_usage():
    tally = runner.Tally()
    usage = {'input': 3, 'output': 4, 'cacheRead': 5, 'cacheWrite': 6, 'cost': 0.25, 'turns': 2}
    runner.feed(tally, tool_result('two agents ran', {'results': [{'usage': usage}, {'usage': usage}]}), 1.0)
    assert tally.cost == pytest.approx(0.5) and tally.turns == 0
    assert tally.tokens == {'input': 6, 'output': 8, 'cacheRead': 10, 'cacheWrite': 12}


@pytest.mark.parametrize('cost', [-1.0, float('nan'), 'a lot', True, None])
def test_feed_ignores_a_cost_that_is_no_cost(cost):
    tally = runner.Tally()
    event = assistant()
    event['message']['usage']['cost']['total'] = cost
    runner.feed(tally, event, 1.0)
    assert tally.cost == 0.0 and tally.turns == 1


@pytest.mark.parametrize('stop', ['error', 'aborted', 'length'])
def test_status_failed_on_stop_reason(stop):
    tally = runner.Tally()
    for event in (assistant(stop=stop), settled()):
        runner.feed(tally, event, 1.0)
    status, reason = runner.round_status(tally)
    assert status == 'failed' and stop in reason


def test_status_failed_on_aborted():
    tally = runner.Tally()
    for event in (assistant(), settled(aborted=True)):
        runner.feed(tally, event, 1.0)
    assert runner.round_status(tally) == ('failed', runner.PI_ABORTED)
    runner.feed(tally, {'type': 'agent_settled'}, 2.0)  # no aborted key: not proved settled cleanly
    assert runner.round_status(tally)[0] == 'failed'


def test_status_failed_no_settled():
    tally = runner.Tally()
    for event in sample_events()[:-1]:  # the stream cut before agent_settled
        runner.feed(tally, event, 1.0)
    assert runner.round_status(tally) == ('failed', runner.PI_UNSETTLED)


def test_guard_failures_three_in_row_failed():
    tally = runner.Tally()
    down = 'Sinter guard unavailable: exit 1'
    for text in (down, down, 'alpha\n', down, down):
        runner.feed(tally, tool_result(text), 1.0)
    assert tally.guard_failures_in_row == 2  # a good result in between starts the count again
    runner.feed(tally, tool_result('Sinter guard denied: outside the clone'), 1.0)
    assert tally.guard_failures_in_row == 0  # a judged deny is the guard working
    for _ in range(3):
        runner.feed(tally, tool_result(down), 1.0)
    runner.feed(tally, settled(), 2.0)
    status, reason = runner.round_status(tally)
    assert status == 'failed' and 'guard' in reason


BUDGET = Budget(monthly_usd=10.0, max_run_usd=1.0, max_turns=5, max_minutes=30, idle_minutes=5, fix_rounds=1)


def tally_of(**fields):
    tally = runner.Tally(cost=0.5, turns=1, last_event_at=1000.0)
    tally.tokens['input'] = 10
    for key, value in fields.items():
        setattr(tally, key, value)
    return tally


@pytest.mark.parametrize('fields, other, now, api, reason', [
    ({}, 0.0, 1000.0, True, None),
    ({'cost': 1.0}, 0.0, 1000.0, True, 'max-run-usd'),
    ({}, 9.5, 1000.0, True, 'monthly-usd'),
    ({}, 9.49, 1000.0, True, None),
    ({'turns': 5}, 0.0, 1000.0, True, 'max-turns'),
    ({'last_event_at': 2799.0}, 0.0, 1000.0 + 30 * 60, True, 'max-minutes'),
    ({}, 0.0, 1000.0 + 5 * 60, True, 'idle'),
    ({'cost': 0.0}, 0.0, 1000.0, True, 'catalog-miss'),
    ({'cost': 0.0}, 0.0, 1000.0, False, None),
])
def test_caps_each_reason(fields, other, now, api, reason):
    assert runner.cap_hit(tally_of(**fields), BUDGET, other, 1000.0, now, api) == reason


def test_caps_left_out_cap_nothing():
    open_budget = Budget(monthly_usd=None, max_run_usd=None, max_turns=None, max_minutes=None, idle_minutes=None,
                         fix_rounds=0)
    assert runner.cap_hit(tally_of(cost=1e6, turns=10 ** 6), open_budget, 1e9, 0.0, 1e9, True) is None


def test_cap_hit_plan_budget_ignores_usd():
    """j484 D3: a plan run bills no dollars: no USD caps, no catalog miss; the count caps still stop it."""
    models = Models({}, {})
    plan_budget = runner.run_budget(Budget(1.0, 0.5, 5, 60, 10, 1), 'plan')
    assert (plan_budget.monthly_usd, plan_budget.max_run_usd) == (None, None)
    assert (plan_budget.max_turns, plan_budget.max_minutes, plan_budget.idle_minutes) == (5, 60, 10)
    assert runner.run_budget(BUDGET, 'key') == BUDGET
    assert runner.api_billed('openai', models, 'plan') is False and runner.api_billed('openai', models) is True
    tokens = {'input': 10, 'output': 5, 'cacheRead': 0, 'cacheWrite': 0}
    billed = runner.api_billed('openai', models, 'plan')
    assert runner.cap_hit(runner.Tally(cost=50, tokens=dict(tokens), turns=1), plan_budget, 0, 0, 1, billed) is None
    assert runner.cap_hit(runner.Tally(cost=0, tokens=dict(tokens), turns=1), plan_budget, 0, 0, 1, billed) is None
    assert runner.cap_hit(runner.Tally(cost=50, tokens=dict(tokens), turns=5), plan_budget, 0, 0, 1,
                          billed) == 'max-turns'


@pytest.fixture
def d3_worker(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, 'worker_env', lambda *args: {})
    monkeypatch.setattr(runner, 'PI_COMMAND', ['synthetic-pi'])
    monkeypatch.setattr(runner.subprocess, 'Popen', lambda *args, **kwargs: pytest.fail('unexpected launch'))
    worker = runner._Runner(tmp_path, RUN)
    worker.record = {'run': RUN, 'provider': 'openai', 'model': 'demo', 'piModel': 'openai/demo',
                     'thinking': 'off', 'brief': str(tmp_path / 'brief.md'), 'clone': str(tmp_path),
                     **worker.session_defaults()}
    monkeypatch.setattr(worker, 'refresh_spend', lambda: None)
    monkeypatch.setattr(worker, 'pi_env', lambda: {})
    monkeypatch.setattr(worker, 'pi_files', lambda: ())
    monkeypatch.setattr(runner, 'write_guard_config', lambda *args: None)
    return worker


@pytest.mark.parametrize('missing', ['maxTurns', 'maxMinutes', 'idleMinutes', 'all'])
def test_d3_plan_caps_rechecked_at_start(d3_worker, missing):
    worker = d3_worker
    worker.record['billing'] = 'plan'
    caps = pi_state.budget_data(BUDGET)
    for name, _ in pi_state.COUNT_KEYS:
        if missing in (name, 'all'):
            caps.pop(name)
    budget = pi_state.budget_from('openai', caps)
    entry = ModelEntry('demo', 'openai/demo', 'off', (), 1, (), '')  # now key, unlike the dispatched run
    pi_state.save_models(worker.state, Models({'demo': entry}, {'openai': budget}))
    failure = worker.budget_start()
    assert failure and failure[0] == 'failed' and 'count cap' in failure[1]
    assert (missing if missing != 'all' else 'maxTurns, maxMinutes, idleMinutes') in failure[1]
    del worker.record['billing']
    assert worker.budget_start() is None and worker.budget == budget


@pytest.mark.parametrize('phase', ['fresh', 'resume', 'fix', 'setup', 'read-error', 'plan', 'local', 'no-monthly-cap'])
def test_d3_monthly_spend_at_launch(d3_worker, monkeypatch, phase):
    """Other usage can land after preflight, even during authentication or the final round setup."""
    worker = d3_worker
    if phase in ('plan', 'local', 'no-monthly-cap'):
        _check_launch_exemption(worker, monkeypatch, phase)
        return
    rounds = int(phase == 'fix')
    worker.record.update(provider='anthropic', piModel='anthropic/demo', rounds=rounds, resume=phase == 'resume')
    worker.tally.cost = 0.5 if rounds else 0.0
    worker.write_live()
    budget = Budget(10.0, 2.0, 5, 30, 5, 1)
    monkeypatch.setattr(runner, 'load_models', lambda _: Models({}, {'anthropic': budget}))
    monkeypatch.delattr(worker, 'refresh_spend')  # use the actual reader on the temporary session row
    monkeypatch.setattr(spend, 'refresh_levels', lambda *args: None)
    _session_spend(worker.state, 8.0)
    assert worker.budget_start() is None and worker.provider_other == 8.0

    def unavailable(*args, **kwargs):
        raise PermissionError('synthetic locked record')

    def probe(argv):
        if phase == 'read-error':
            monkeypatch.setattr(spend, 'month_spend', unavailable)
        elif phase != 'setup':
            _session_spend(worker.state, 10.0 - worker.tally.cost)
        return 0, json.dumps({'status': 'ready', 'provider': 'anthropic', 'authType': 'api_key'})

    def setup():
        if phase == 'setup':
            _session_spend(worker.state, 10.0)
        return {}

    monkeypatch.setattr(worker, 'auth_probe', probe)
    monkeypatch.setattr(worker, 'pi_env', setup)
    prompt = worker.file('fix-1.md') if rounds else Path(worker.record['brief'])
    with pytest.raises(runner._Ended) as ended:
        worker.pi_round(phase in ('resume', 'fix'), prompt)
    if phase == 'read-error':
        assert ended.value.status == 'stopped' and 'spend' in ended.value.reason.lower()
        assert 'Check spend with sessions.py pi models and retry.' in ended.value.reason
        worker.refresh_spend()  # N4: the normal event path still tolerates the same read failure
        assert worker.provider_other == 8.0
    else:
        assert (ended.value.status, ended.value.reason) == ('over-budget', 'monthly-usd')
        assert worker.provider_other + worker.tally.cost == 10.0
    assert worker.record['rounds'] == pi_state.read_run(worker.state, RUN).record['rounds'] == rounds


def _check_launch_exemption(worker, monkeypatch, mode):
    worker.record.update(rounds=0, billing='plan' if mode == 'plan' else 'key')
    worker.local, worker.billed = mode == 'local', mode == 'no-monthly-cap'
    worker.billing = worker.record['billing']
    worker.budget = runner.run_budget(Budget(10.0 if mode == 'plan' else None, None, 5, 30, 5, 1), worker.billing)
    worker.write_live()
    monkeypatch.setattr(spend, 'month_spend', lambda *a, **kw: pytest.fail('unexpected dollar check'))
    monkeypatch.setattr(worker, 'login_check', lambda: None)
    child = SimpleNamespace(returncode=0)
    monkeypatch.setattr(runner.subprocess, 'Popen', lambda *a, **kw: child)
    monkeypatch.setattr(worker, 'read_events', lambda process: setattr(worker.tally, 'settled', True))
    worker.pi_round(False, Path(worker.record['brief']))
    assert worker.record['rounds'] == 1


def test_d3_fix_deadline_during_login(d3_worker, monkeypatch):
    worker = d3_worker
    worker.record.update(billing='plan', rounds=1)
    worker.write_live()
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(runner, 'time', SimpleNamespace(monotonic=lambda: clock.now))
    pi_state.save_models(worker.state, Models({}, {'openai': Budget(0, 0, 5, 1, 1, 1)}))
    assert worker.budget_start() is None
    clock.now = 59.0

    def probe(argv):
        clock.now += 5.0
        return 0, json.dumps({'status': 'ready', 'provider': 'openai', 'authType': 'oauth'})

    monkeypatch.setattr(worker, 'auth_probe', probe)
    with pytest.raises(runner._Ended, match='max-minutes') as stopped:
        worker.pi_round(True, worker.file('fix-1.md'))
    assert stopped.value.status == 'over-budget' and clock.now == 64.0
    assert worker.record['rounds'] == pi_state.read_run(worker.state, RUN).record['rounds'] == 1


@pytest.mark.parametrize('outcome', ['spawn-error', 'write-error', 'success'])
def test_d3_rounds_count_only_started_processes(d3_worker, monkeypatch, outcome):
    worker = d3_worker
    worker.budget = BUDGET
    worker.record['rounds'] = 0
    worker.write_live()
    child, killed = SimpleNamespace(returncode=0), []
    monkeypatch.setattr(worker, 'login_check', lambda: None)
    monkeypatch.setattr(runner, '_kill', killed.append)

    def spawn(*args, **kwargs):
        if outcome == 'spawn-error':
            raise OSError('spawn-error')
        return child

    def read(process):
        assert process is child
        assert pi_state.read_run(worker.state, RUN).record['rounds'] == worker.record['rounds']
        worker.tally.settled = True

    def failed_write():
        raise OSError('write-error')

    monkeypatch.setattr(runner.subprocess, 'Popen', spawn)
    monkeypatch.setattr(worker, 'read_events', read)
    if outcome == 'success':
        for count in (1, 2):
            worker.pi_round(count == 2, worker.file('brief.md'))
            assert worker.record['rounds'] == count and not killed
    else:
        if outcome == 'write-error':
            monkeypatch.setattr(worker, 'write_live', failed_write)
        with pytest.raises(OSError, match=outcome):
            worker.pi_round(False, worker.file('brief.md'))
        if outcome == 'spawn-error':
            assert worker.record['rounds'] == pi_state.read_run(worker.state, RUN).record['rounds'] == 0
            assert not killed
        else:
            assert worker.record['rounds'] == 1 and killed == [child]


@pytest.mark.parametrize('observed', [0.0, 0.125])
def test_d3_failed_key_resume_without_baseline(d3_worker, observed):
    worker = d3_worker
    worker.record.update(resume=True, session='sinter-j7-0')
    folder = Path(worker.record['sessionDir'])
    folder.mkdir()
    (folder / 'earlier_sinter-j7-0.jsonl').write_text(json.dumps(session_entry(8.0)), encoding='utf-8')
    failure = worker.budget_start()  # no budget: before capturing the previous run's session total
    assert failure and failure[0] == 'failed'
    if observed:
        runner.feed(worker.tally, assistant(cost=observed), 0.0)
    worker.finish(*failure)
    assert worker.record['costCheck'] == {'events': observed, 'session': 0.0}
    assert worker.record['costUsd'] == pi_state.read_ledger(worker.state)[0]['costUsd'] == observed


@pytest.mark.parametrize('prior', [0.0, 8.0])
def test_d3_resume_with_baseline_charges_delta(d3_worker, prior):
    worker = d3_worker
    worker.record.update(resume=True, session='sinter-j7-0')
    path = Path(worker.record['sessionDir']) / 'earlier_sinter-j7-0.jsonl'
    path.parent.mkdir()
    path.write_text(json.dumps(session_entry(prior)) + '\n', encoding='utf-8')
    pi_state.save_models(worker.state, Models({}, {'openai': BUDGET}))
    assert worker.budget_start() is None
    with path.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(session_entry(0.25)) + '\n')
    worker.finish('done', '')
    assert worker.record['costUsd'] == pi_state.read_ledger(worker.state)[0]['costUsd'] == 0.25


def test_session_total(tmp_path):
    path = tmp_path / 'session.jsonl'
    lines = [json.dumps(entry) for entry in (
        {'type': 'session', 'id': 'sinter-j7-1'}, session_entry(0.25), session_entry(0.5, role='user'),
        {'type': 'message', 'message': {'role': 'toolResult', 'details': {'results': [{'usage': {'cost': 0.125}}]}}},
        session_entry(0.125))]
    path.write_text('\n'.join(lines) + '\n{"torn', encoding='utf-8')
    assert runner.session_total(path) == pytest.approx(0.5)
    assert runner.session_total(tmp_path / 'none.jsonl') == 0.0


def test_runner_flags():
    assert runner.runner_flags(False) == DETACHED_PROCESS | sessions_pi_job.NEW_PROCESS_GROUP
    assert runner.runner_flags(True) == runner.runner_flags(False) | sessions_pi_job.BREAKAWAY_FROM_JOB
    assert not runner.runner_flags(True) & NO_WINDOW  # Win32 ignores it beside DETACHED_PROCESS [I5]
    assert sessions_pi_job.job_stance() in (sessions_pi_job.FREE, sessions_pi_job.BREAKAWAY, sessions_pi_job.TRAPPED)


def test_pi_cli_version_gate(tmp_path, monkeypatch):
    package = tmp_path / 'node_modules' / '@earendil-works' / 'pi-coding-agent'
    cli = package / 'dist' / 'bundle' / 'cli.js'
    cli.parent.mkdir(parents=True)
    cli.write_text('', encoding='utf-8')
    (cli.parent / 'package.json').write_text('{"type": "module"}', encoding='utf-8')  # not the package's own
    monkeypatch.setattr(sessions_pi_models, 'pi_command', lambda: ['node', str(cli)])
    for version, good in (('1.7.0', True), ('1.12.3', True), ('1.6.9', False), ('2.0.0', False), ('x', False)):
        (package / 'package.json').write_text(json.dumps({'name': '@earendil-works/pi-coding-agent',
                                                          'version': version}), encoding='utf-8')
        if good:
            assert runner.pi_cli() == cli
            assert (runner.newer_line() is not None) == (version == '1.12.3')
        else:
            with pytest.raises(Refusal):
                runner.pi_cli()
    monkeypatch.setattr(sessions_pi_models, 'pi_command', lambda: None)
    with pytest.raises(Refusal):
        runner.pi_cli()


# -- the run loop, a runner process against fake Pi -------------------------------------------------------------------

DRIVER = '''
import json, sys
from pathlib import Path
here = Path(__file__).resolve().parent
seams = json.loads((here / 'seams.json').read_text(encoding='utf-8'))
sys.path.insert(0, seams['skill'])
import sessions_pi_runner as runner
runner.PI_COMMAND = seams['pi']
runner.RUNNER_SCRIPT = Path(__file__).resolve()
sys.exit(runner.main(sys.argv[1:]))
'''
CHECK = '''
import sys
from pathlib import Path
text = Path('app.txt').read_text(encoding='utf-8')
for number in range(1, 101):
    print(f'line {number}')
print('app.txt =', text)
sys.exit(0 if text == sys.argv[1] else 1)
'''


def git(folder, *args):
    done = subprocess.run(['git', '-C', str(folder), *args], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


class Rig:
    """A claimed run: models.json, a clone on branch pi/j7-1 with one base commit, the brief outside it, the fake
    Pi's script and the driver the runner process starts from."""

    def __init__(self, tmp_path, rounds, fix_rounds=1, want='good', plan=False, auth=None, **budget):
        """`plan`: an openai entry billed to a plan (record `billing: plan`); `auth`: fake Pi's authType per probe."""
        self.tmp, self.state = tmp_path, Path(os.environ['SINTER_PI_STATE'])
        caps = {'monthly_usd': 10.0, 'max_run_usd': 5.0, 'max_turns': 50, 'max_minutes': 10, 'idle_minutes': 5}
        name, model, provider = ('gpt', 'openai/gpt-5', 'openai') if plan else (
            'haiku', 'anthropic/claude-haiku-5-5', 'anthropic')
        pi_state.save_models(self.state, Models(
            {name: ModelEntry(name, model, 'off', ('mechanical',), 1, (), '', 'plan' if plan else 'key')},
            {provider: Budget(**{**caps, **budget}, fix_rounds=fix_rounds)}))
        self.clone = self.state / 'work' / RUN
        self.clone.mkdir(parents=True)
        git(self.clone, 'init', '-q')
        git(self.clone, 'config', 'user.name', 'Pi Test')
        git(self.clone, 'config', 'user.email', 'pi-test@example.invalid')
        (self.clone / 'app.txt').write_text('old', encoding='utf-8')
        git(self.clone, 'add', '-A')
        git(self.clone, 'commit', '-q', '-m', 'base')
        git(self.clone, 'checkout', '-q', '-b', f'pi/{RUN}')
        self.base = git(self.clone, 'rev-parse', 'HEAD')
        check = tmp_path / 'check.py'
        check.write_text(CHECK, encoding='utf-8')
        record = {'project': str(tmp_path / 'project'), 'title': 'Fix the parser', 'model': name,
                  'piModel': model, 'provider': provider, 'thinking': 'off',
                  'tier': 'mechanical', 'clone': str(self.clone), 'branch': f'pi/{RUN}',
                  'test': f'"{sys.executable}" "{check}" {want}', 'readOnly': False,
                  **({'billing': 'plan'} if plan else {})}
        assert pi_state.claim_run(self.state, 'j7', record) == RUN
        self.brief = self.state / 'runs' / f'{RUN}.brief.md'
        self.brief.write_text('Make app.txt say good.\n', encoding='utf-8')
        claimed = pi_state.read_run(self.state, RUN).record
        pi_state.write_record(self.state, RUN, {**claimed, 'brief': str(self.brief)})
        self.script = tmp_path / 'fake' / 'script.json'
        self.script.parent.mkdir()
        self.script.write_text(json.dumps({'rounds': rounds, **({'auth': auth} if auth is not None else {})}),
                               encoding='utf-8')
        self.driver = tmp_path / 'drive' / 'sessions_pi_runner_drive.py'
        self.driver.parent.mkdir()
        self.driver.write_text(DRIVER, encoding='utf-8')
        (self.driver.parent / 'seams.json').write_text(json.dumps(
            {'skill': str(SKILL), 'pi': [sys.executable, str(FAKE), str(self.script)]}), encoding='utf-8')
        self.log = tmp_path / 'runner.log'

    def start(self):
        with open(self.log, 'wb') as log:
            return subprocess.Popen([sys.executable, str(self.driver), '--run', str(self.state), RUN],
                                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, creationflags=QUIET)

    def run(self):
        process = self.start()
        try:
            process.wait(timeout=WAIT)
        finally:
            if process.poll() is None:
                process.kill()
        return self.record()

    def record(self):
        return pi_state.read_run(self.state, RUN).record

    def calls(self):
        path = self.script.with_name('script.json.calls.jsonl')
        return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []

    def auths(self):
        path = self.script.with_name('script.json.auth.jsonl')
        return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []

    def commits(self):
        return git(self.clone, 'log', '--format=%s', f'{self.base}..HEAD').splitlines()

    def ended(self):
        return [line for line in pi_state.read_ledger(self.state) if line.get('kind') == 'end']

    def file(self, suffix):
        return self.state / 'runs' / f'{RUN}.{suffix}'

    def wait_for(self, check, what):
        deadline = time.monotonic() + WAIT
        while not check():
            assert time.monotonic() < deadline, f'{what}: not within {WAIT} s; runner log: ' + (
                self.log.read_text(errors='replace') if self.log.exists() else '(none)')
            time.sleep(0.05)


def edit(text):
    return {'edit': {'path': 'app.txt', 'text': text}}


def gone(pid, created):
    deadline = time.monotonic() + 15
    while process_state(pid, created) is not State.GONE:
        if time.monotonic() > deadline:
            return False
        time.sleep(0.1)
    return True


def test_loop_pass_commits_once(tmp_path):
    rig = Rig(tmp_path, [[edit('good'), {'sample': True}]])
    record = rig.run()
    assert record['state'] == 'done' and record['reason'] == '' and record['rounds'] == 1
    assert record['testExit'] == 0 and record['commit'] == git(rig.clone, 'rev-parse', 'HEAD')
    assert rig.commits() == ['pi j7-1: Fix the parser']
    assert git(rig.clone, 'status', '--porcelain') == ''
    assert record['costUsd'] == pytest.approx(SAMPLE_COST) and record['turns'] == 7
    [call] = rig.calls()
    assert call['argv'] == runner.pi_argv(record, False, rig.brief)
    assert os.path.samefile(call['cwd'], rig.clone)
    assert call['run'] == RUN and call['guard'] == str(rig.file('guard.json'))
    assert 'SINTER_PI_STATE' not in call['env'] and not any(key.startswith('CLAUDE') for key in call['env'])


def test_loop_fail_resume_then_pass(tmp_path):
    rig = Rig(tmp_path, [[edit('bad'), {'sample': True}], [edit('good'), {'sample': True}]])
    record = rig.run()
    assert record['state'] == 'done' and record['rounds'] == 2
    first, second = rig.calls()
    fix = rig.file('fix-1.md')
    assert first['argv'][first['argv'].index('--session-id') + 1] == 'sinter-j7-1'
    assert second['argv'][second['argv'].index('--session') + 1] == 'sinter-j7-1' and '--session-id' not in second['argv']
    assert second['argv'][-1] == f'@{fix}'
    lines = set(fix.read_text(encoding='utf-8').splitlines())
    assert {'line 42', 'line 100', 'app.txt = bad'} <= lines and 'line 41' not in lines  # the last 60 lines
    assert rig.commits() == ['pi j7-1: Fix the parser']
    assert record['costUsd'] == pytest.approx(2 * SAMPLE_COST)


def test_loop_fix_rounds_exhausted_failed(tmp_path):
    rig = Rig(tmp_path, [[edit('bad'), {'sample': True}]], fix_rounds=1)
    record = rig.run()
    assert record['state'] == 'failed' and 'tests failed after 2' in record['reason']
    assert record['testExit'] == 1 and len(rig.calls()) == 2
    assert rig.commits() == []


def test_status_failed_on_stop_reason_error_exit0(tmp_path):
    """Review focus 2: Pi exits 0, its last assistant message says error: failed, no tests, no commit."""
    rig = Rig(tmp_path, [[edit('good'), {'events': [assistant(stop='error'), settled()]}, {'exit': 0}]])
    record = rig.run()
    assert record['state'] == 'failed' and 'stopReason error' in record['reason'] and record['piExit'] == 0
    assert not rig.file('test.txt').exists() and rig.commits() == []


@pytest.mark.parametrize('ending, reason', [
    ([{'events': [assistant(), settled(aborted=True)]}, {'exit': 0}], runner.PI_ABORTED),
    ([{'events': [assistant()]}, {'exit': 0}], runner.PI_UNSETTLED),
    ([{'events': [assistant()]}, {'crash': 0}], runner.PI_UNSETTLED)])
def test_round_failed_without_nonzero_exit_never_commits(tmp_path, ending, reason):
    rig = Rig(tmp_path, [[edit('good'), *ending]])
    record = rig.run()
    assert (record['state'], record['reason']) == ('failed', reason)
    assert not rig.file('test.txt').exists() and rig.commits() == []


def test_catalog_miss_stops(tmp_path):
    rig = Rig(tmp_path, [[edit('good'), {'events': [assistant(cost=0.0)]}, {'sleep': 30}, {'sample': True}]])
    started = time.monotonic()
    record = rig.run()
    assert (record['state'], record['reason']) == ('stopped', 'catalog-miss')
    assert time.monotonic() - started < 25  # stopped at the event, not after Pi's sleep
    assert not rig.file('test.txt').exists() and rig.commits() == []


def test_cap_over_budget_ends_round(tmp_path):
    rig = Rig(tmp_path, [[{'events': [assistant(cost=0.75)]}, {'sleep': 30}, {'sample': True}]], max_run_usd=0.5)
    record = rig.run()
    assert (record['state'], record['reason']) == ('over-budget', 'max-run-usd')
    assert record['costUsd'] == pytest.approx(0.75)


def test_ledger_start_end_lines(tmp_path):
    rig = Rig(tmp_path, [[edit('good'), {'sample': True}]])
    rig.run()
    start, end = pi_state.read_ledger(rig.state)
    shared = {'run': RUN, 'job': 'j7', 'project': str(tmp_path / 'project'), 'model': 'haiku',
              'provider': 'anthropic', 'tier': 'mechanical'}
    assert start == {'kind': 'start', **shared, 'at': start['at']}
    assert end == {'kind': 'end', **shared, 'costUsd': pytest.approx(SAMPLE_COST), 'status': 'done', 'reason': '',
                   'at': end['at']}


PLAN_ROUND = [{'events': [assistant(cost=0.0), settled()]}, {'exit': 0}]  # a plan answer: tokens, no dollars


def test_plan_limit_before_runner_skips_probe_and_provider(tmp_path):
    rig = Rig(tmp_path, [[edit('good'), *PLAN_ROUND]], plan=True, auth=['oauth'])
    assert plans.mark_plan_out(rig.state, 'openai', None, datetime.now(timezone.utc))
    record = rig.run()
    assert record['state'] == 'stopped' and 'pi models plan-clear openai' in record['reason']
    assert not rig.calls() and not rig.auths() and not rig.commits()
    assert [line['status'] for line in rig.ended()] == ['stopped']


@pytest.mark.parametrize('code, provider', [(0, 'openai-codex'), (1, 'openai')])
def test_plan_runner_contradictory_answer(tmp_path, monkeypatch, code, provider):
    worker = runner._Runner(tmp_path, RUN)
    worker.record = {'provider': 'openai', 'model': 'plan', 'brief': str(tmp_path / 'brief.md')}
    worker.billing = 'plan'
    answer = json.dumps({'status': 'ready', 'provider': provider, 'authType': 'oauth'})
    monkeypatch.setattr(worker, 'guard_private', lambda: None)  # it asks for pi_cwd before the login check
    monkeypatch.setattr(worker, 'pi_files', lambda: ())
    monkeypatch.setattr(worker, 'auth_probe', lambda argv: (code, answer))
    monkeypatch.setattr(worker, 'pi_cwd', lambda: pytest.fail('continued after contradictory evidence'))
    with pytest.raises(runner._Ended, match='login-check-failed') as stopped:
        worker.pi_round(False, tmp_path / 'brief.md')
    assert stopped.value.status == 'stopped'


def test_plan_limit_after_runner_auth_stops_provider(tmp_path, monkeypatch):
    rig = Rig(tmp_path, [[edit('good'), *PLAN_ROUND]], plan=True, auth=['oauth'])
    worker = runner._Runner(rig.state, RUN)
    worker.record = {**rig.record(), **worker.session_defaults()}
    worker.billing = 'plan'
    monkeypatch.setattr(worker, 'login_check', lambda: plans.mark_plan_out(
        rig.state, 'openai', None, datetime.now(timezone.utc)))
    monkeypatch.setattr(runner, 'PI_COMMAND', ['synthetic-pi'])
    monkeypatch.setattr(runner.subprocess, 'Popen', lambda *args, **kwargs: pytest.fail('launched after probe'))
    with pytest.raises(runner._Ended, match='pi models plan-clear openai'):
        worker.pi_round(False, rig.brief)


def test_plan_run_cost_zero_with_tokens_not_stopped(tmp_path):
    rig = Rig(tmp_path, [[edit('good'), *PLAN_ROUND]], plan=True, auth=['oauth'])
    record = rig.run()
    assert (record['state'], record['reason']) == ('done', '') and record['billing'] == 'plan'
    assert record['costUsd'] == 0.0 and record['tokens']['input'] == 10
    assert rig.commits() == ['pi j7-1: Fix the parser']


@pytest.mark.parametrize('plan', [True, False])
def test_plan_run_ledger_lines_carry_billing(tmp_path, plan):
    """R9: start and end lines say `billing: plan` only for a plan run; a key run's lines have no billing key."""
    rig = Rig(tmp_path, [[edit('good'), *PLAN_ROUND]] if plan else [[edit('good'), {'sample': True}]], plan=plan,
              auth=['oauth'] if plan else None)
    assert rig.run()['state'] == 'done'
    start, end = pi_state.read_ledger(rig.state)
    assert (start['kind'], end['kind']) == ('start', 'end')
    if plan:
        assert start['billing'] == end['billing'] == 'plan'
    else:
        assert 'billing' not in start and 'billing' not in end


def test_login_changed_mid_run_ends_run(tmp_path):
    """R12: the login moved from the plan to a key between rounds: stopped before Pi starts again."""
    rig = Rig(tmp_path, [[edit('bad'), *PLAN_ROUND], [edit('good'), *PLAN_ROUND]], plan=True,
              auth=['oauth', 'api_key'])
    record = rig.run()
    assert record['state'] == 'stopped' and record['reason'].startswith('login-changed')
    assert len(rig.calls()) == 1 and len(rig.auths()) == 2 and rig.commits() == []


def test_login_changed_in_last_round_books_key(tmp_path):
    """F-M6: one closing probe after the last round: the login moved to a key during it -> end reason login-changed,
    the run booked key (record and end line), so its dollars reach provider_spend; the work keeps its status."""
    rig = Rig(tmp_path, [[edit('good'), {'events': [assistant(cost=0.25), settled()]}, {'exit': 0}]], plan=True,
              auth=['oauth', 'api_key'])
    record = rig.run()
    assert record['reason'].startswith('login-changed'), record['reason']
    assert record['state'] == 'done' and record['billing'] == 'key' and len(rig.auths()) == 2
    end = [line for line in pi_state.read_ledger(rig.state) if line['kind'] == 'end']
    assert len(end) == 1 and 'billing' not in end[0] and end[0]['reason'].startswith('login-changed')
    assert pi_state.provider_spend(rig.state, 'openai', datetime.now(timezone.utc)) == 0.25


def test_plan_login_unchanged_after_last_round_stays_plan(tmp_path):
    """F-M6: the closing probe still says oauth: the run stays plan, its reason unchanged."""
    rig = Rig(tmp_path, [[edit('good'), *PLAN_ROUND]], plan=True, auth=['oauth'])
    record = rig.run()
    assert (record['state'], record['reason'], record['billing']) == ('done', '', 'plan')
    assert len(rig.auths()) == 2


def test_closing_probe_not_ready_books_key(tmp_path):
    """Ruling F-M6 not-ready: the closing probe has no ready answer -> unknown login = key: the run books key, its
    status and reason kept."""
    rig = Rig(tmp_path, [[edit('good'), {'events': [assistant(cost=0.25), settled()]}, {'exit': 0}]], plan=True,
              auth=['oauth', None])
    record = rig.run()
    assert (record['state'], record['reason'], record['billing']) == ('done', '', 'key') and len(rig.auths()) == 2
    assert pi_state.provider_spend(rig.state, 'openai', datetime.now(timezone.utc)) == 0.25


def test_login_probe_failure_ends_run_check_failed(tmp_path):
    """M5: a check with no ready answer fails closed; a round ran before it -> the run books key (ruling F-M6)."""
    rig = Rig(tmp_path, [[edit('bad'), *PLAN_ROUND], [edit('good'), *PLAN_ROUND]], plan=True, auth=['oauth', None])
    record = rig.run()
    assert record['state'] == 'stopped' and record['reason'].startswith('login-check-failed')
    assert record['billing'] == 'key'
    assert len(rig.calls()) == 1 and rig.commits() == []


def _probe_worker(tmp_path, monkeypatch, run):
    worker = runner._Runner(tmp_path, RUN)
    worker.record = {'provider': 'openai', 'model': 'plan'}
    worker.billing = 'plan'
    monkeypatch.setattr(worker, 'pi_env', lambda: {'PI_ONLY': '1'})
    monkeypatch.setattr(runner, 'PI_COMMAND', ['synthetic-pi'])
    monkeypatch.setattr(subprocess, 'run', run)
    return worker


def test_auth_probe_runs_as_pi_children_do(tmp_path, monkeypatch):
    """T4-M2: the probe dies with the runner as Pi and the tests do (preexec_fn); Pi's own env, stdin closed."""
    seen = {}

    def run(argv, **kwargs):
        seen.update(kwargs, argv=argv)
        return subprocess.CompletedProcess(argv, 0, stdout='{}', stderr='')

    worker = _probe_worker(tmp_path, monkeypatch, run)
    assert worker.auth_probe(['auth', 'check']) == (0, '{}')
    assert seen['argv'] == ['synthetic-pi', 'auth', 'check'] and seen['preexec_fn'] is worker.preexec
    assert seen['env'] == {'PI_ONLY': '1'} and seen['stdin'] == subprocess.DEVNULL


def test_auth_probe_blank_stdout_answers_stderr(tmp_path, monkeypatch):
    """T4-M1: whitespace-only stdout -> stderr, as _probe_pi answers."""
    worker = _probe_worker(tmp_path, monkeypatch,
                           lambda argv, **kwargs: subprocess.CompletedProcess(argv, 1, stdout=' \n', stderr='boom'))
    assert worker.auth_probe(['auth', 'check']) == (1, 'boom')


def test_auth_probe_timeout_ends_login_check_failed(tmp_path, monkeypatch):
    """T4-M3: a hung probe answers 127 and the round-start check ends the run login-check-failed, never runner error."""
    def run(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, kwargs.get('timeout'))

    worker = _probe_worker(tmp_path, monkeypatch, run)
    code, out = worker.auth_probe(['auth', 'check'])
    assert code == 127 and 'timed out' in out
    with pytest.raises(runner._Ended) as ended:
        worker.login_check()
    assert ended.value.status == 'stopped' and ended.value.reason.startswith('login-check-failed')


def test_round_start_probes_login(tmp_path):
    """R11: every round start probes, first included; `--no-refresh` so a check never rewrites Pi's tokens."""
    rig = Rig(tmp_path, [[edit('bad'), {'sample': True}], [edit('good'), {'sample': True}]])
    assert rig.run()['state'] == 'done'
    probes = rig.auths()
    assert len(probes) == len(rig.calls()) == 2
    assert all(probe['argv'] == ['auth', 'check', '--provider', 'anthropic', '--json', '--no-refresh']
               for probe in probes)


def test_report_written_capped(tmp_path):
    long = 'Changed app.txt.\n' + 'x' * (TEXT_MAX + 500)
    rig = Rig(tmp_path, [[edit('good'), {'events': [assistant(text='first'), assistant(text=long), settled()]}]])
    record = rig.run()
    report = Path(record['report'])
    assert report == rig.file('report.md')
    text = report.read_text(encoding='utf-8')
    assert len(text) == TEXT_MAX and text.startswith('Changed app.txt.\nxxx')


def test_session_total_cross_check(tmp_path):
    rig = Rig(tmp_path, [[edit('good'), {'session': [session_entry(0.25), session_entry(0.25)]},
                          {'events': [assistant(cost=0.01), settled()]}]])
    record = rig.run()
    assert record['state'] == 'done'
    assert record['costCheck'] == {'events': pytest.approx(0.01), 'session': pytest.approx(0.5)}
    assert record['costUsd'] == pytest.approx(0.5)
    assert rig.ended()[0]['costUsd'] == pytest.approx(0.5)


def test_pi_stdin_closed(tmp_path):
    rig = Rig(tmp_path, [[{'stdin': True}, edit('good'), {'sample': True}]])
    record = rig.run()
    assert record['state'] == 'done'
    assert json.loads(rig.script.with_name('script.json.stdin').read_text(encoding='utf-8')) == {'eof': True,
                                                                                                'read': ''}


def test_cost_written_each_message(tmp_path):
    """Review focus 6: a runner killed mid-round leaves its cost in the record; provider_spend counts it."""
    pi_pid = tmp_path / 'pi.pid'
    rig = Rig(tmp_path, [[{'pidfile': str(pi_pid)}, {'events': [assistant(cost=0.25)]}, {'sleep': 60}]])
    process = rig.start()
    try:
        rig.wait_for(lambda: (rig.record().get('costUsd') or 0) > 0 and pi_pid.exists(), 'a cost in the record')
        runner_pid = rig.record()['runnerPid']
        pi = int(pi_pid.read_text())
        pi_created = process_creation_time(pi)
        os.kill(runner_pid, signal.SIGTERM)
        process.wait(timeout=WAIT)
        record = rig.record()
        assert record['state'] == 'running' and record['costUsd'] == pytest.approx(0.25) and rig.ended() == []
        assert pi_state.provider_spend(rig.state, 'anthropic', datetime.now(timezone.utc)) == pytest.approx(0.25)
        if sys.platform == 'win32':
            assert gone(pi, pi_created), 'kill-on-close: Pi dies with its runner'
        else:
            os.kill(pi, signal.SIGKILL)
    finally:
        if process.poll() is None:
            process.kill()


def test_stop_file_ends_run(tmp_path):
    sleeper = tmp_path / 'sleeper.pid'
    rig = Rig(tmp_path, [[{'sleeper': str(sleeper)}, {'events': [assistant(cost=0.01)]}, {'sleep': 60}]])
    process = rig.start()
    try:
        rig.wait_for(lambda: sleeper.exists() and (rig.record().get('costUsd') or 0) > 0, 'the sleeper child')
        child = int(sleeper.read_text())
        created = process_creation_time(child)
        rig.file('stop').write_text('', encoding='utf-8')
        process.wait(timeout=WAIT)
        record = rig.record()
        assert (record['state'], record['reason']) == ('stopped', runner.STOP_ASKED)
        [end] = rig.ended()
        assert end['status'] == 'stopped' and end['costUsd'] == pytest.approx(0.01)
        assert gone(child, created), "the job's end kills what Pi started"
    finally:
        if process.poll() is None:
            process.kill()


PARENT = '''
import json, sys, time
from pathlib import Path
seams = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
sys.path.insert(0, seams['skill'])
import sessions_pi_runner as runner
runner.RUNNER_SCRIPT = Path(sys.argv[2])
runner.launch(Path(sys.argv[3]), sys.argv[4])
Path(sys.argv[5]).write_text('launched')
time.sleep(120)
'''


def launch_from_parent(rig, tmp_path, env=None):
    """A parent process calls launch() on the rig's run, then sleeps; returns it and the file it writes on return."""
    parent_script, launched = tmp_path / 'parent.py', tmp_path / 'launched'
    parent_script.write_text(PARENT, encoding='utf-8')
    parent = subprocess.Popen([sys.executable, str(parent_script), str(rig.driver.parent / 'seams.json'),
                               str(rig.driver), str(rig.state), RUN, str(launched)], env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              creationflags=QUIET)
    return parent, launched


def test_runner_survives_launcher_parent_kill(tmp_path):
    """Parent-id kill only: the process that called launch() is killed by pid; the runner, started detached by the
    launcher (which has exited), runs on to done. Claude Code's own stop of its background Bash call is proved by P0
    and L1 [m9]."""
    rig = Rig(tmp_path, [[{'sleep': 2}, edit('good'), {'sample': True}]])
    parent, launched = launch_from_parent(rig, tmp_path)
    try:
        rig.wait_for(launched.exists, 'launch() returned')
        assert rig.record().get('state') not in pi_state.ENDED_STATES, 'launch() returns before the run ends'
        parent.kill()
        parent.wait(timeout=WAIT)
        rig.wait_for(lambda: rig.record().get('state') in pi_state.ENDED_STATES, 'the run ended')
        record = rig.record()
        assert record['state'] == 'done' and record['runnerPid'] != parent.pid
        assert rig.commits() == ['pi j7-1: Fix the parser']
    finally:
        if parent.poll() is None:
            parent.kill()


ENV_DUMP = ("import os\n(here / ('env' + sys.argv[1] + '.json')).write_text(json.dumps(sorted(os.environ)), "
            "encoding='utf-8')\n")
DISPATCHER_ENV = {'CLAUDE_CODE_SESSION_ID': '0b6c5c1e-1111-4222-8333-444455556666', 'CLAUDE_PID': '100',
                  'CLAUDE_CONFIG_DIR': 'c:/x', 'ANTHROPIC_API_KEY': 'k', 'GEMINI_API_KEY': 'k', 'GH_TOKEN': 't',
                  'SINTER_OTHER': 'x'}


def with_driver_lines(rig, lines):
    """The rig's driver with `lines` run before main (the runner process's own seams)."""
    rig.driver.write_text(DRIVER.replace('sys.exit(', lines + 'sys.exit('), encoding='utf-8')


def test_runner_env_holds_no_dispatcher_identity(tmp_path):
    """I1: the runner, parent of worker test code, gets the allowlist and its state folder; never the dispatcher's
    session identity, CLAUDE_*, provider keys or other SINTER_* (worker code can read a parent's environment)."""
    rig = Rig(tmp_path, [[edit('good'), {'sample': True}]])
    with_driver_lines(rig, ENV_DUMP)
    parent, launched = launch_from_parent(rig, tmp_path, env={**os.environ, **DISPATCHER_ENV})
    try:
        rig.wait_for(lambda: rig.record().get('state') in pi_state.ENDED_STATES, 'the run ended')
        kept = {key.upper() for key in (*sessions_pi_identity.ENV_KEEP, 'SINTER_PI_STATE')}
        runner_env = json.loads((rig.driver.parent / 'env--run.json').read_text(encoding='utf-8'))
        assert {key.upper() for key in runner_env} <= kept, runner_env
        assert rig.record()['state'] == 'done'
    finally:
        if parent.poll() is None:
            parent.kill()


@pytest.mark.skipif(sys.platform != 'win32', reason='Job Objects are Windows')
@pytest.mark.parametrize('stance, breakaway_fails', [('trapped', False), ('breakaway', True)])
def test_launcher_in_a_job_that_keeps_children_refuses(tmp_path, monkeypatch, capsys, stance, breakaway_fails):
    """I2: a runner inside the launcher's job would mark the dispatcher a worker: the launcher refuses, named."""
    started = []

    def popen(argv, **options):
        if breakaway_fails and options['creationflags'] & sessions_pi_job.BREAKAWAY_FROM_JOB:
            raise OSError('access denied')
        started.append(options)
    monkeypatch.setattr(runner.subprocess, 'Popen', popen)
    monkeypatch.setattr(runner, 'job_stance', lambda: stance, raising=False)
    assert runner._start_runner(tmp_path, RUN) != 0
    assert started == [] and 'Job Object' in capsys.readouterr().err


@pytest.mark.skipif(sys.platform != 'win32', reason='Job Objects are Windows')
@pytest.mark.parametrize('stance, flags', [('free', 0), ('breakaway', sessions_pi_job.BREAKAWAY_FROM_JOB)])
def test_launcher_outside_or_breaking_away_starts(tmp_path, monkeypatch, stance, flags):
    started = []
    monkeypatch.setattr(runner.subprocess, 'Popen', lambda argv, **options: started.append(options))
    monkeypatch.setattr(runner, 'job_stance', lambda: stance, raising=False)
    assert runner._start_runner(tmp_path, RUN) == 0
    [options] = started
    assert options['creationflags'] == runner.runner_flags(bool(flags)) and options['env']['SINTER_PI_STATE'] == str(tmp_path)


def test_runner_that_lost_the_start_marker_leaves_the_run(tmp_path):
    """M6.1: pi run's failure path took runs/<run>.started first: a runner that read `starting` exits 2, record kept."""
    rig = Rig(tmp_path, [[edit('good'), {'sample': True}]])
    assert pi_state.claim_start(rig.state, RUN)
    before = rig.record()
    process = rig.start()
    assert process.wait(timeout=WAIT) == 2
    assert rig.record() == before and rig.calls() == [] and pi_state.read_ledger(rig.state) == []


def test_runner_setup_failure_fails_the_run_with_its_reason(tmp_path):
    """M5.2: a mark or job that cannot be made ends the run failed, reason named; never a silent `starting`."""
    rig = Rig(tmp_path, [[edit('good'), {'sample': True}]])
    with_driver_lines(rig, "def refuse():\n    raise OSError('no mutex here')\nrunner.hold_runner_mark = refuse\n")
    process = rig.start()
    assert process.wait(timeout=WAIT) == 1
    record = rig.record()
    assert record['state'] == 'failed' and 'no mutex here' in record['reason'] and rig.calls() == []


def test_missing_pi_files_fail_the_round(tmp_path, monkeypatch):
    """M5.1: worker.md or the guard missing: the round fails closed before Pi starts."""
    monkeypatch.setattr(runner, 'PI_COMMAND', [sys.executable, '-c', 'pass'])
    monkeypatch.setattr(runner, 'WORKER_MD', tmp_path / 'gone.md')
    worker = runner._Runner(tmp_path / 'state', RUN)
    (tmp_path / 'clone').mkdir()
    worker.record = {'clone': str(tmp_path / 'clone'), 'brief': str(tmp_path / 'brief.md'), 'piModel': 'a/b', 'thinking': 'off'}
    with pytest.raises(runner._Ended) as ended:
        worker.pi_round(False, tmp_path / 'brief.md')
    assert ended.value.status == 'failed' and 'gone.md' in ended.value.reason


def test_spend_read_failure_keeps_the_last_value(tmp_path, monkeypatch):
    """N4: another run's record locked past the retries: the last spend stands, the run goes on."""
    worker = runner._Runner(tmp_path, RUN)
    worker.record, worker.provider_other = {'provider': 'anthropic', 'costUsd': 0.5}, 1.25

    def locked(*args, **kwargs):
        raise PermissionError('locked')
    monkeypatch.setattr(spend, 'month_spend', locked)
    monkeypatch.setattr(runner, 'runs', locked, raising=False)
    worker.refresh_spend()
    assert worker.provider_other == 1.25


def test_spend_of_others_leaves_out_this_run_as_read(tmp_path):
    """M5.5: this run's record on disk (any cost) is left out, never its in-memory cost subtracted from it."""
    state = tmp_path
    pi_state.write_record(state, RUN, {'run': RUN, 'provider': 'anthropic', 'state': 'running', 'costUsd': 2.0})
    pi_state.write_record(state, 'j8-1', {'run': 'j8-1', 'provider': 'anthropic', 'state': 'running', 'costUsd': 1.0})
    worker = runner._Runner(state, RUN)
    worker.record = {'provider': 'anthropic', 'costUsd': 0.5}
    worker.refresh_spend()
    assert worker.provider_other == pytest.approx(1.0)


def test_children_die_with_the_runner_on_linux():
    """N6(a): Linux only, a preexec asks the kernel to kill Pi and the tests when the runner dies; elsewhere none."""
    assert runner.die_with_runner('win32') is None and runner.die_with_runner('darwin') is None
    if sys.platform.startswith('linux'):
        assert callable(runner.die_with_runner('linux'))


def test_feed_counts_a_tool_result_own_usage():
    """M5.6: a tool result's own usage counts (spend overstated, never hidden), as session_total counts it."""
    tally = runner.Tally()
    event = tool_result('ok')
    event['message']['usage'] = {'input': 3, 'cost': {'total': 0.02}}
    runner.feed(tally, event, 1.0)
    assert tally.cost == pytest.approx(0.02) and tally.tokens.get('input') == 3


def test_session_total_counts_a_tool_result_own_usage(tmp_path):
    path = tmp_path / 's.jsonl'
    path.write_text(json.dumps(session_entry(0.03, role='toolResult')) + '\n', encoding='utf-8')
    assert runner.session_total(path) == pytest.approx(0.03)


def test_loop_guard_down_mid_round_ends_it(tmp_path):
    """M5.3: three guard-unavailable results in a row end the round while Pi still runs; nothing committed."""
    down = tool_result(f'{runner.GUARD_UNAVAILABLE}: timeout')
    rig = Rig(tmp_path, [[edit('good'), {'events': [down, down, down]}, {'sleep': 60}]])
    record = rig.run()
    assert (record['state'], record['reason']) == ('failed', runner.GUARD_DOWN.format(count=3)) and rig.commits() == []


def test_loop_no_budget_fails_before_pi(tmp_path):
    rig = Rig(tmp_path, [[edit('good'), {'sample': True}]])
    pi_state.save_models(rig.state, Models(pi_state.load_models(rig.state).entries, {}))
    record = rig.run()
    assert (record['state'], record['reason']) == ('failed', runner.NO_BUDGET.format(provider='anthropic'))
    assert rig.calls() == []


def test_loop_no_changes_is_done_without_commit(tmp_path):
    rig = Rig(tmp_path, [[{'sample': True}]], want='old')
    record = rig.run()
    assert (record['state'], record['reason']) == ('done', runner.NO_CHANGES) and rig.commits() == []


def test_loop_git_failure_fails_the_run(tmp_path):
    rig = Rig(tmp_path, [[edit('good'), {'sample': True}]])
    (rig.clone / '.git' / 'hooks' / 'pre-commit').write_text('#!/bin/sh\nexit 1\n', encoding='utf-8', newline='\n')
    record = rig.run()
    assert record['state'] == 'failed' and record['reason'].startswith('git commit failed') and rig.commits() == []


def test_loop_end_line_never_twice(tmp_path):
    rig = Rig(tmp_path, [[edit('good'), {'sample': True}]])
    pi_state.append_ledger(rig.state, {'kind': 'end', 'run': RUN, 'provider': 'anthropic', 'costUsd': 0.0})
    assert rig.run()['state'] == 'done' and len(rig.ended()) == 1


def test_loop_monthly_cap_before_the_first_round(tmp_path):
    rig = Rig(tmp_path, [[edit('good'), {'sample': True}]])
    pi_state.append_ledger(rig.state, {'kind': 'end', 'run': 'j1-1', 'provider': 'anthropic', 'costUsd': 10.0})
    record = rig.run()
    assert (record['state'], record['reason']) == ('over-budget', 'monthly-usd') and rig.calls() == []


def _session_spend(state, usd):
    """A Pi session's state file holding `usd` on anthropic in the real current month (the runner reads the clock)."""
    path = core.state_file(state, 'pi-' + 'a' * 8)
    path.parent.mkdir(parents=True, exist_ok=True)
    month = spend.month_key(datetime.now(timezone.utc))
    path.write_text(json.dumps({core.KEY_COST: {core.COST_BY_MONTH_PROVIDER: {month: {'anthropic': usd}}}}),
                    encoding='utf-8')


def test_runner_monthly_stop_counts_sessions(tmp_path):
    """j402 D3: Pi session spend counts toward the run's monthly stop (190 by sessions + 10 by this run = the cap)."""
    rig = Rig(tmp_path, [[edit('good'), {'events': [assistant(cost=10.0)]}, {'sleep': 30}, {'sample': True}]],
              monthly_usd=200.0, max_run_usd=None)
    _session_spend(rig.state, 190.0)
    record = rig.run()
    assert (record['state'], record['reason']) == ('over-budget', 'monthly-usd')


def test_runner_survives_level_write_failure(tmp_path, monkeypatch):
    """The level file is advisory: a failed write leaves the run's spend refresh whole."""
    state = tmp_path
    pi_state.save_models(state, Models({}, {'anthropic': Budget(200.0, None, None, None, None, 1)}))
    _session_spend(state, 5.0)
    pi_state.write_record(state, 'j8-1', {'run': 'j8-1', 'provider': 'anthropic', 'state': 'running', 'costUsd': 1.0})
    writes = []

    def refused(*args):
        writes.append(args)
        raise OSError('locked')
    monkeypatch.setattr(spend, '_write_atomic', refused)
    worker = runner._Runner(state, RUN)
    worker.record = {'provider': 'anthropic'}
    worker.refresh_spend()
    assert writes and worker.provider_other == pytest.approx(6.0)


def test_not_starting_record_left_alone(tmp_path):
    rig = Rig(tmp_path, [[edit('good'), {'sample': True}]])
    done = {**rig.record(), 'state': 'done'}
    pi_state.write_record(rig.state, RUN, done)
    process = rig.start()
    assert process.wait(timeout=WAIT) == 2
    assert rig.record() == done and rig.calls() == [] and pi_state.read_ledger(rig.state) == []


def test_kill_tree(tmp_path):
    child_pid = tmp_path / 'child.pid'
    code = ('import subprocess, sys, time; from pathlib import Path; '
            "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)']); "
            f'Path({str(child_pid)!r}).write_text(str(c.pid)); time.sleep(600)')
    kwargs = {'start_new_session': True} if sys.platform != 'win32' else {'creationflags': QUIET}
    parent = subprocess.Popen([sys.executable, '-c', code], stdin=subprocess.DEVNULL, **kwargs)
    try:
        deadline = time.monotonic() + WAIT
        while not child_pid.exists():
            assert time.monotonic() < deadline
            time.sleep(0.05)
        child = int(child_pid.read_text())
        created = process_creation_time(child)
        sessions_pi_job.kill_tree(parent.pid)
        parent.wait(timeout=WAIT)
        assert gone(child, created)
    finally:
        if parent.poll() is None:
            parent.kill()
