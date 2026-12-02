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

import pytest

import sessions_pi_job
import sessions_pi_models
import sessions_pi_runner as runner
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
    middle = ['-ne', '-e', str(SKILL / 'pi' / 'cide-guard.ts'), '-ns', '-np', '--no-themes', '--no-mcp', '-na',
              '--append-system-prompt', str(SKILL / 'pi' / 'worker.md'), '--tools']
    assert runner.pi_argv(record, False, brief) == [
        *head, '--session-id', 'cide-j7-1', *middle, 'read,grep,find,ls,edit,write', f'@{brief}']
    assert runner.pi_argv(record, True, fix) == [
        *head, '--session', 'cide-j7-1', *middle, 'read,grep,find,ls,edit,write', f'@{fix}']
    assert runner.pi_argv({**record, 'readOnly': True, 'session': 'cide-j7-0'}, True, fix) == [
        *head, '--session', 'cide-j7-0', *middle, 'read,grep,find,ls', f'@{fix}']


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
    assert f'"{runner.GUARD_UNAVAILABLE}"' in (SKILL / 'pi' / 'cide-guard.ts').read_text(encoding='utf-8')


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
    down = 'CIDE guard unavailable: exit 1'
    for text in (down, down, 'alpha\n', down, down):
        runner.feed(tally, tool_result(text), 1.0)
    assert tally.guard_failures_in_row == 2  # a good result in between starts the count again
    runner.feed(tally, tool_result('CIDE guard denied: outside the clone'), 1.0)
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


def test_session_total(tmp_path):
    path = tmp_path / 'session.jsonl'
    lines = [json.dumps(entry) for entry in (
        {'type': 'session', 'id': 'cide-j7-1'}, session_entry(0.25), session_entry(0.5, role='user'),
        {'type': 'message', 'message': {'role': 'toolResult', 'details': {'results': [{'usage': {'cost': 0.125}}]}}},
        session_entry(0.125))]
    path.write_text('\n'.join(lines) + '\n{"torn', encoding='utf-8')
    assert runner.session_total(path) == pytest.approx(0.5)
    assert runner.session_total(tmp_path / 'none.jsonl') == 0.0


def test_runner_flags():
    assert runner.runner_flags(False) == DETACHED_PROCESS | sessions_pi_job.NEW_PROCESS_GROUP
    assert runner.runner_flags(True) == runner.runner_flags(False) | sessions_pi_job.BREAKAWAY_FROM_JOB
    assert not runner.runner_flags(True) & NO_WINDOW  # Win32 ignores it beside DETACHED_PROCESS [I5]
    assert isinstance(sessions_pi_job.breakaway_allowed(), bool)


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

    def __init__(self, tmp_path, rounds, fix_rounds=1, want='good', **budget):
        self.tmp, self.state = tmp_path, Path(os.environ['CIDE_PI_STATE'])
        caps = {'monthly_usd': 10.0, 'max_run_usd': 5.0, 'max_turns': 50, 'max_minutes': 10, 'idle_minutes': 5}
        pi_state.save_models(self.state, Models(
            {'haiku': ModelEntry('haiku', 'anthropic/claude-haiku-5-5', 'off', ('mechanical',), 1, (), '')},
            {'anthropic': Budget(**{**caps, **budget}, fix_rounds=fix_rounds)}))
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
        record = {'project': str(tmp_path / 'project'), 'title': 'Fix the parser', 'model': 'haiku',
                  'piModel': 'anthropic/claude-haiku-5-5', 'provider': 'anthropic', 'thinking': 'off',
                  'tier': 'mechanical', 'clone': str(self.clone), 'branch': f'pi/{RUN}',
                  'test': f'"{sys.executable}" "{check}" {want}', 'readOnly': False}
        assert pi_state.claim_run(self.state, 'j7', record) == RUN
        self.brief = self.state / 'runs' / f'{RUN}.brief.md'
        self.brief.write_text('Make app.txt say good.\n', encoding='utf-8')
        claimed = pi_state.read_run(self.state, RUN).record
        pi_state.write_record(self.state, RUN, {**claimed, 'brief': str(self.brief)})
        self.script = tmp_path / 'fake' / 'script.json'
        self.script.parent.mkdir()
        self.script.write_text(json.dumps({'rounds': rounds}), encoding='utf-8')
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
    assert 'CIDE_PI_STATE' not in call['env'] and not any(key.startswith('CLAUDE') for key in call['env'])


def test_loop_fail_resume_then_pass(tmp_path):
    rig = Rig(tmp_path, [[edit('bad'), {'sample': True}], [edit('good'), {'sample': True}]])
    record = rig.run()
    assert record['state'] == 'done' and record['rounds'] == 2
    first, second = rig.calls()
    fix = rig.file('fix-1.md')
    assert first['argv'][first['argv'].index('--session-id') + 1] == 'cide-j7-1'
    assert second['argv'][second['argv'].index('--session') + 1] == 'cide-j7-1' and '--session-id' not in second['argv']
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


def test_runner_survives_launcher_parent_kill(tmp_path):
    """Parent-id kill only: the process that called launch() is killed by pid; the runner, started detached by the
    launcher (which has exited), runs on to done. Claude Code's own stop of its background Bash call is proved by P0
    and L1 [m9]."""
    rig = Rig(tmp_path, [[{'sleep': 2}, edit('good'), {'sample': True}]])
    parent_script, launched = tmp_path / 'parent.py', tmp_path / 'launched'
    parent_script.write_text(PARENT, encoding='utf-8')
    parent = subprocess.Popen([sys.executable, str(parent_script), str(rig.driver.parent / 'seams.json'),
                               str(rig.driver), str(rig.state), RUN, str(launched)],
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              creationflags=QUIET)
    try:
        rig.wait_for(launched.exists, 'launch() returned')
        parent.kill()
        parent.wait(timeout=WAIT)
        rig.wait_for(lambda: rig.record().get('state') in pi_state.ENDED_STATES, 'the run ended')
        record = rig.record()
        assert record['state'] == 'done' and record['runnerPid'] != parent.pid
        assert rig.commits() == ['pi j7-1: Fix the parser']
    finally:
        if parent.poll() is None:
            parent.kill()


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
