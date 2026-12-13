"""j277 Task 14: the private runner branch (spec D23, plan P6, P11, PF11, PF17): Pi on a private file, nothing but enums,
counts, sizes and validated names coming back. Fake Pi only, the runner in-process, temp folders."""
import argparse
import dataclasses
import json
import os
import re
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

import privacy_scan
import privacy_schema
import sessions_pi
import sessions_pi_local_cli
import sessions_pi_local
import sessions_pi_private as private
import sessions_pi_private_runner as private_runner
import sessions_pi_run_local as run_local
import sessions_pi_runner as runner
import sessions_pi_state as pi_state
from sessions_base import process_creation_time
from sessions_pi_state import Budget
from test_pi_private import ABSENT, link_folder, local_setup, marked, outside_file, state
from test_pi_run_local import COUNTS, LOCAL
from test_pi_runner import assistant, settled
from test_pi_state import _dead as dead_process

FAKE = Path(__file__).resolve().parent / 'fake_pi.py'
RUN = 'j7-1'
TASK = 'Describe the shape of the people file.\n'
PLANTED = 'Quillfeather7731'  # a cell of the private file
STDERR_MARK = 'stderr-mark-5521'
TEST_OUTPUT = 'test-output-mark-9912'
REPORT_MARK = 'report-mark-4410'
COLUMN = 'Fernwick'
SCHEMA = {'version': 1, 'format': 'csv', 'sheets': [{'name': 'people', 'rows': 1, 'columns': [
    {'name': COLUMN, 'kind': 'text'}, {'name': 'Tolly', 'kind': 'number'}]}]}
CHECK = f'''
import sys
from pathlib import Path
print('{TEST_OUTPUT}')
print('{TEST_OUTPUT}', file=sys.stderr)
out = Path('out') / 'result.csv'
sys.exit(0 if out.is_file() and out.read_text(encoding='utf-8') == 'good' else 3)
'''
ADDED = {'runnerPid', 'runnerStart', 'started', 'ended', 'reason', 'rounds', 'turns', 'tokens', 'costUsd', 'costCheck',
         'piExit', 'handed', 'result'}  # what the runner may add to a private record


def write(path, text):
    return {'edit': {'path': str(path), 'text': text}}


def talk():
    return {'events': [assistant(cost=0.001, text=REPORT_MARK), settled()]}


def schema_round(schema=None):
    return [write('schema.json', json.dumps(schema or SCHEMA)), {'stderr': STDERR_MARK}, talk()]


def result_round(text):
    return [write('out/result.csv', text), {'stderr': STDERR_MARK}, talk()]


class Rig:
    """A claimed private run as `pi run --private` leaves it (record, brief copy, run folder, agent dir with the gated
    model file, private config) and the fake Pi's script."""

    def __init__(self, tmp_path, monkeypatch, settings, rounds, want='headers', source=None, test=False, fix_rounds=1,
                 budget=True, **caps):
        self.tmp, self.state = tmp_path, state()
        local_setup()
        models = pi_state.load_models(self.state)
        budgets = {LOCAL: Budget(**{**COUNTS, 'fix_rounds': fix_rounds, **caps})} if budget else {}
        pi_state.save_models(self.state, dataclasses.replace(models, budgets=budgets))
        self.source = source or outside_file(tmp_path)
        self.source.write_text(f'name,age\n{PLANTED},41\n', encoding='utf-8')
        self.out = tmp_path / 'handed'
        command = None
        if test:
            check = tmp_path / 'check.py'
            check.write_text(CHECK, encoding='utf-8')
            command = f'"{sys.executable}" "{check}"'
        gated = private.gate(self.source, 'qwen', self.state, ABSENT, settings)
        args = argparse.Namespace(private=str(self.source), want=want, test=command, resume=None, model='qwen',
                                  out=None if want == 'result' else str(self.out))
        prep = private.PrivateRunPrep(gated, args, ABSENT)
        record = {'title': 'Shape of the people file', 'project': str(tmp_path), 'model': 'qwen', 'thinking': 'off',
                  'tier': 'mechanical', 'dispatcher': 'session-a', **prep.fields()}
        assert pi_state.claim_run(self.state, 'j7', record) == RUN
        self.brief = self.state / 'runs' / f'{RUN}.brief.md'
        self.brief.write_text(TASK, encoding='utf-8')
        where = prep.prepare(self.state, RUN)
        claimed = pi_state.read_run(self.state, RUN).record
        pi_state.write_record(self.state, RUN, {**claimed, **where, 'brief': str(self.brief)})
        self.before = dict(self.record())
        self.config = json.loads(private.config_path(self.state, RUN).read_text(encoding='utf-8'))
        self.folder, self.agent = Path(self.config['runFolder']), Path(self.config['agentDir'])
        self.script = tmp_path / 'fake' / 'script.json'
        self.script.parent.mkdir()
        self.script.write_text(json.dumps({'rounds': rounds}), encoding='utf-8')
        monkeypatch.setattr(runner, 'PI_COMMAND', [sys.executable, str(FAKE), str(self.script)])

    def go(self):
        code = private_runner.PrivateRunner(self.state, RUN).go()
        return code, self.record()

    def record(self):
        return pi_state.read_run(self.state, RUN).record

    def calls(self):
        path = self.script.with_name('script.json.calls.jsonl')
        return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []

    def ledger(self):
        return [line for line in pi_state.read_ledger(self.state) if line.get('run') == RUN]

    def state_files(self):
        return [path for path in self.state.rglob('*') if path.is_file()]


@pytest.fixture
def make(tmp_path, monkeypatch, deny_settings):
    return lambda rounds, **options: Rig(tmp_path, monkeypatch, deny_settings, rounds, **options)


def handed(rig):
    return sorted(path.name for path in rig.out.iterdir()) if rig.out.is_dir() else []


# -- nothing Claude can read ---------------------------------------------------------------------------------------


def test_private_folder_holds_no_report_test_jsonl_or_stderr(make):
    rig = make([result_round('good')], want='result')
    code, record = rig.go()
    assert (code, record['state'], record['reason']) == (0, 'done', 'done')
    files = rig.state_files()
    for path in files:
        data = path.read_bytes()
        for mark in (STDERR_MARK, TEST_OUTPUT, REPORT_MARK, PLANTED):
            assert mark.encode() not in data, (path, mark)
    names = {path.name for path in files}
    assert not {f'{RUN}.report.md', f'{RUN}.test.txt', f'{RUN}.pi.txt', f'{RUN}.fix-1.md'} & names
    inside = [path for path in (rig.state / 'private').rglob('*') if path.is_file()]
    assert not [path for path in inside if path.suffix in ('.jsonl', '.txt') or 'report' in path.name]


def test_record_holds_enums_and_counts_only(make):
    rig = make([schema_round()])
    code, record = rig.go()
    assert (code, record['state'], record['reason']) == (0, 'done', 'done')
    added = set(record) - set(rig.before)
    assert added <= ADDED, added - ADDED
    assert record['reason'] in private.REASONS
    for key in ('rounds', 'turns', 'piExit'):
        assert type(record[key]) is int, key
    assert all(type(value) is int for value in record['tokens'].values())
    assert record['handed'] == {'file': 'headers.json', 'sheets': 1, 'columns': 2, 'rows': 1}
    text = json.dumps(record)
    for mark in (COLUMN, REPORT_MARK, PLANTED, STDERR_MARK):
        assert mark not in text, mark
    assert not {'report', 'testOutput', 'session', 'sessionDir', 'commit'} & set(record)


def test_ledger_reason_is_enum(make):
    rig = make([schema_round({**SCHEMA, 'note': PLANTED})])
    code, record = rig.go()
    assert (code, record['state'], record['reason']) == (1, 'failed', 'schema-refused')
    [start, end] = rig.ledger()
    assert start['kind'] == 'start' and 'reason' not in start
    assert end['kind'] == 'end' and end['reason'] == 'schema-refused' and end['status'] == 'failed'
    assert PLANTED not in json.dumps(rig.ledger())


def test_one_round_no_fix_file(make):
    """T15 M2: no test, so no fix round: one Pi round, its prompt in the run folder, no fix file anywhere."""
    rig = make([result_round('bad'), result_round('good')], want='result')
    code, record = rig.go()
    assert code == 0 and record['rounds'] == 1
    [call] = rig.calls()
    assert call['argv'][-1] == f'@{rig.folder / "brief.md"}'
    assert not [path for path in rig.state_files() if 'fix' in path.name]


def test_lease_released_after_private_run(make, monkeypatch):
    rig = make([schema_round()])
    released = []
    monkeypatch.setattr(run_local, 'runner_ended', lambda record: released.append(record.get('state')))
    assert rig.go()[0] == 0
    assert released == ['done']


# -- the gated model file (P11) ------------------------------------------------------------------------------------


def test_model_file_changed_before_launch_stops_run(make):
    rig = make([result_round('good')], want='result')
    (rig.agent / 'models.json').write_text('{"providers": {}}', encoding='utf-8')
    code, record = rig.go()
    assert (code, record['state'], record['reason']) == (1, 'failed', 'model-changed')
    assert rig.calls() == []


def test_user_models_changed_after_gate_worker_uses_gated_endpoint(make, monkeypatch):
    rig = make([schema_round()])
    gated = (rig.agent / 'models.json').read_text(encoding='utf-8')
    user = sessions_pi_local.PI_AGENT_DIR
    data = json.loads((user / 'models.json').read_text(encoding='utf-8'))
    url = data['providers'][LOCAL]['baseUrl']
    assert url in gated
    data['providers'][LOCAL]['baseUrl'] = 'http://127.0.0.1:9/elsewhere'
    (user / 'models.json').write_text(json.dumps(data), encoding='utf-8')
    monkeypatch.setenv('PI_CODING_AGENT_DIR', str(user))
    assert rig.go()[0] == 0
    [call] = rig.calls()
    assert call['argv'][call['argv'].index('--agent-dir') + 1] == str(rig.agent)
    assert call['agentModels'] == gated and 'elsewhere' not in call['agentModels']


# -- the hand-over -------------------------------------------------------------------------------------------------


def test_result_written_under_marked_folder(make, tmp_path):
    root = marked(tmp_path, ('/data/', 'restricted'))
    rig = make([result_round('good')], want='result', source=root / 'data' / 'people.csv')
    code, record = rig.go()
    assert (code, record['state'], record['reason']) == (0, 'done', 'done')
    target = root / 'data' / 'pi-out' / RUN
    assert Path(rig.config['resultDir']) == target
    assert (target / 'result.csv').read_text(encoding='utf-8') == 'good'
    assert not (rig.folder / 'out').exists()
    assert record['result']['testExit'] is None and record['result']['error'] == 'none'
    assert [(item['name'], item['bytes']) for item in record['result']['outputs']] == [('result.csv', 4)]
    assert 'handed' not in record


def test_stand_in_handed_to_out(make):
    rig = make([schema_round()], want='stand-in')
    code, record = rig.go()
    assert (code, record['state'], record['reason']) == (0, 'done', 'done')
    assert handed(rig) == ['stand-in.xlsx']
    with zipfile.ZipFile(rig.out / 'stand-in.xlsx') as book:
        workbook = book.read('xl/workbook.xml').decode('utf-8')
    assert workbook.index('name="_about"') < workbook.index('name="people"')
    assert record['handed'] == {'file': 'stand-in.xlsx', 'sheets': 1, 'columns': 2, 'rows': 1}
    assert 'Handed stand-in.xlsx: sheets 1, columns 2, rows 1.' in _status_text(rig)  # final I1


def _listed(tmp_path):
    folder = tmp_path / '.claude' / 'sinter'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / privacy_scan.USER_LIST).write_text(f'{COLUMN}\n', encoding='utf-8')


def _unreadable(tmp_path):
    (tmp_path / '.claude' / 'sinter' / privacy_scan.USER_LIST).mkdir(parents=True)


@pytest.mark.parametrize('case', ['free-string', 'listed-stand-in', 'listed-headers', 'no-schema', 'lists-unreadable'])
def test_schema_refused_nothing_handed_over(make, tmp_path, case):
    want = 'stand-in' if case == 'listed-stand-in' else 'headers'
    steps = {'free-string': schema_round({**SCHEMA, 'note': PLANTED}),
             'no-schema': [talk()]}.get(case, schema_round())
    if case.startswith('listed'):
        _listed(tmp_path)
    if case == 'lists-unreadable':
        _unreadable(tmp_path)
    rig = make([steps], want=want)
    code, record = rig.go()
    assert (code, record['state'], record['reason']) == (1, 'failed', 'schema-refused')
    assert handed(rig) == []
    assert 'handed' not in record and PLANTED not in json.dumps(record) and COLUMN not in json.dumps(record)


# -- the class, the prompt, the flags ------------------------------------------------------------------------------


def test_run_reads_record_then_picks_private_runner(make, monkeypatch):
    rig = make([schema_round()])
    picked = []

    def end(job, code):
        raise SystemExit(code)

    monkeypatch.setattr(runner, 'hold_runner_mark', lambda: object())
    monkeypatch.setattr(runner, 'assign_self_to_new_job', lambda: None)
    monkeypatch.setattr(runner, 'end_own_job', end)
    monkeypatch.setattr(runner._Runner, 'go', lambda self: picked.append(type(self)) or 0)
    with pytest.raises(SystemExit):
        runner.run(rig.state, RUN)
    pi_state.write_record(rig.state, 'j7-2', {'run': 'j7-2', 'job': 'j7', 'state': 'starting'})
    with pytest.raises(SystemExit):
        runner.run(rig.state, 'j7-2')
    assert picked == [private_runner.PrivateRunner, runner._Runner]


def _named(text):
    return set(re.findall('`([^`]+)`', text))


def test_private_prompt_names_exactly_schema_json_and_out(tmp_path):
    worker = runner.PRIVATE_WORKER_MD.read_text(encoding='utf-8')
    source = str(tmp_path / 'private-data' / 'people.csv')
    for want in ('stand-in', 'headers', 'result'):
        prompt = private_runner.private_prompt(TASK, source, want)
        assert TASK.strip() in prompt and source in prompt
        assert _named(prompt + worker) - {source} == {'schema.json', 'out/'}, want
        files = set(re.findall('[A-Za-z0-9_.-]+[.](?:json|jsonl|md|txt|csv|xlsx)', prompt + worker))
        assert files - {'people.csv'} == {'schema.json'}, want
    assert 'schema.json' in private_runner.private_prompt(TASK, source, 'headers')
    assert 'schema.json' not in private_runner.private_prompt(TASK, source, 'result')
    assert 'test' not in worker.casefold().replace('tests, builds', '')  # T15 M2: no test runs after the worker


def test_record_with_a_test_command_never_runs_it(make, tmp_path):
    """T15 M2: a private record holding `test` (an older record) fails before Pi starts; the command never runs."""
    rig = make([result_round('good')], want='result')
    marker = tmp_path / 'ran.txt'
    script = tmp_path / 'mark.py'
    script.write_text(f'open({str(marker)!r}, "w").close()', encoding='utf-8')
    pi_state.write_record(rig.state, RUN, {**rig.record(), 'test': f'"{sys.executable}" "{script}"'})
    code, record = rig.go()
    assert (code, record['state'], record['reason']) == (1, 'failed', 'worker-failed')
    assert rig.calls() == [] and not marker.exists()
    assert private.prepare_private  # the CLI refuses --test with --private (test_pi_private)


def test_private_rounds_pass_no_session_flag(make):
    rig = make([result_round('good')], want='result')
    code, record = rig.go()
    assert code == 0
    for call in rig.calls():
        argv = call['argv']
        assert not {'--session', '--session-id', '--session-dir'} & set(argv)
        assert '--no-session' in argv and '-nc' in argv  # PF17: no AGENTS.md or CLAUDE.md from the cwd up
        assert argv[argv.index('--agent-dir') + 1] == str(rig.agent)
        assert argv[argv.index('--append-system-prompt') + 1] == str(runner.PRIVATE_WORKER_MD)
        assert os.path.samefile(call['cwd'], rig.folder)
    prompt = rig.folder / 'brief.md'
    assert runner.pi_argv(record, True, prompt) == runner.pi_argv(record, False, prompt)
    assert not {'session', 'sessionDir'} & set(record)


@pytest.mark.parametrize('case', ['no-budget', 'cap', 'pi-crash', 'stop', 'setup'])
def test_non_enum_reason_recorded_as_worker_failed(make, monkeypatch, case):
    steps = {'pi-crash': [{'crash': 1}]}.get(case, schema_round())
    rig = make([steps], budget=case != 'no-budget', **({'max_turns': 1} if case == 'cap' else {}))
    if case == 'stop':
        (rig.state / 'runs' / f'{RUN}.stop').write_text('', encoding='utf-8')
    if case == 'setup':
        def refuse():
            raise OSError('no job object here')

        monkeypatch.setattr(runner, 'hold_runner_mark', lambda: object())
        monkeypatch.setattr(runner, 'assign_self_to_new_job', refuse)
        monkeypatch.setattr(runner, 'end_own_job', lambda job, code: None)
        runner.run(rig.state, RUN)
        record = rig.record()
    else:
        record = rig.go()[1]
    status = {'cap': 'over-budget', 'stop': 'stopped'}.get(case, 'failed')
    reason = 'stopped' if case == 'stop' else 'worker-failed'
    assert (record['state'], record['reason']) == (status, reason)
    assert runner.PRIVATE_FAILED == 'worker-failed' and runner.PRIVATE_FAILED in private.REASONS
    ends = [line for line in rig.ledger() if line.get('kind') == 'end']
    assert [line['reason'] for line in ends] == ([] if case == 'setup' else [reason])


def test_no_report_file_after_pi_round_or_finish(make):
    rig = make([schema_round()])
    code, record = rig.go()
    assert code == 0 and 'report' not in record
    assert not [path for path in rig.state_files() if 'report' in path.name]
    leftover = private_runner.PrivateRunner(rig.state, RUN)
    leftover.report_text = REPORT_MARK
    leftover.save_report()
    assert 'report' not in leftover.record
    assert not [path for path in rig.state_files() if 'report' in path.name]


# -- fix round 1 (review I1, M1, M2) -------------------------------------------------------------------------------

LISTED_OUTPUT = f'{COLUMN}-report.csv'  # fits the output-name shape: only the lists withhold it
NOW = datetime.now(timezone.utc)


def _status_text(rig):
    return sessions_pi.summary(pi_state.read_run(rig.state, RUN))


def _shown_text(rig):
    """What reaches Claude: the record, the ledger, `pi status`."""
    return json.dumps(rig.record()) + json.dumps(rig.ledger()) + _status_text(rig)


def test_status_prints_result_fields(make):
    """final I1: `pi status` prints the result status, all Claude gets (D23, pi-route.md): per output its name, size
    and rows per sheet, plus the error class."""
    rig = make([result_round('good')], want='result')
    rig.go()
    shown = _status_text(rig)
    assert 'Result: error none; test exit none.' in shown
    assert 'Output result.csv: 4 bytes; rows per sheet 1.' in shown


def test_status_prints_no_free_text_from_a_forged_record():
    """final I1: only code-made shapes are printed: a record edited by hand shows no text of its own."""
    record = {'state': 'done', 'reason': 'done', 'private': True,
              'handed': {'file': f'{PLANTED}.xlsx', 'sheets': PLANTED, 'columns': True, 'rows': 2},
              'result': {'testExit': PLANTED, 'error': PLANTED, 'outputs': [
                  {'name': f'{PLANTED}\n<said>', 'bytes': PLANTED, 'rows': [1, PLANTED]}, PLANTED]}}
    shown = sessions_pi.summary(pi_state.RunView(RUN, record, False))
    assert PLANTED not in shown
    assert 'Handed (file unknown): sheets ?, columns ?, rows 2.' in shown
    assert 'Result: error unknown; test exit ?.' in shown
    assert 'Output (name withheld): size ?; rows per sheet ?.' in shown


@pytest.mark.parametrize('case', ['listed', 'lists-unreadable'])
def test_listed_output_name_withheld(make, tmp_path, case):
    assert privacy_schema._shown_name(LISTED_OUTPUT) == LISTED_OUTPUT
    (_listed if case == 'listed' else _unreadable)(tmp_path)
    rig = make([[write(f'out/{LISTED_OUTPUT}', 'a,b'), *result_round('good')]], want='result')
    code, record = rig.go()
    assert (code, record['state'], record['reason']) == (0, 'done', 'done')
    shown = 'result.csv' if case == 'listed' else None  # unreadable lists: every name withheld (fail closed)
    assert [(item['name'], item['bytes'], item['rows']) for item in record['result']['outputs']] == [
        (None, 3, [1]), (shown, 4, [1])]
    assert COLUMN not in _shown_text(rig)
    assert 'Output (name withheld): 3 bytes; rows per sheet 1.' in _status_text(rig)  # final I1


def test_result_out_link_never_moved(make, tmp_path):
    rig = make([result_round('good')], want='result')
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    link_folder(rig.folder / 'out', elsewhere)
    code, record = rig.go()
    assert (code, record['state'], record['reason']) == (1, 'failed', 'worker-failed')
    assert (elsewhere / 'result.csv').read_text(encoding='utf-8') == 'good'
    assert privacy_schema._linked(rig.folder / 'out')
    assert not os.path.lexists(rig.config['resultDir'])


def test_result_dir_present_never_merged(make):
    rig = make([result_round('good')], want='result')
    target = Path(rig.config['resultDir'])
    target.mkdir(parents=True)
    (target / 'keep.txt').write_text('mine', encoding='utf-8')
    code, record = rig.go()
    assert (code, record['state'], record['reason']) == (1, 'failed', 'worker-failed')
    assert sorted(path.name for path in target.iterdir()) == ['keep.txt']
    assert (rig.folder / 'out' / 'result.csv').read_text(encoding='utf-8') == 'good'


@pytest.mark.parametrize('case', ['link', 'over-size'])
def test_schema_link_or_over_size_refused(make, tmp_path, monkeypatch, case):
    rig = make([schema_round()])
    if case == 'over-size':
        monkeypatch.setattr(private_runner, 'SCHEMA_BYTES_MAX', len(json.dumps(SCHEMA)) - 1)
    else:
        real = tmp_path / 'elsewhere-schema.json'
        real.write_text(json.dumps(SCHEMA), encoding='utf-8')
        try:
            os.symlink(real, rig.folder / 'schema.json')
            rig.script.write_text(json.dumps({'rounds': [[talk()]]}), encoding='utf-8')
        except OSError:  # no file links on this machine: the link check sees the worker's schema.json as one
            seen = private_runner._linked
            monkeypatch.setattr(private_runner, '_linked', lambda path: Path(path).name == 'schema.json' or seen(path))
    code, record = rig.go()
    assert (code, record['state'], record['reason']) == (1, 'failed', 'schema-refused')
    assert handed(rig) == [] and 'handed' not in record


def _runner_dead(rig):
    pid, start = dead_process()
    pi_state.write_record(rig.state, RUN, {**rig.record(), 'state': 'running', 'runnerPid': pid, 'runnerStart': start})


@pytest.mark.parametrize('case', ['gone', 'never-started'])
def test_reconcile_writes_enum_on_private_record(make, case):
    rig = make([schema_round()])
    if case == 'gone':
        _runner_dead(rig)
    else:
        launched = time.time() - 2 * pi_state.RUNNER_START_SECONDS
        pi_state.write_record(rig.state, RUN, {**rig.record(), 'launchedAt': launched})
    assert pi_state.reconcile(rig.state, NOW) == [RUN]
    record = rig.record()
    assert (record['state'], record['reason']) == ('stopped' if case == 'gone' else 'failed', 'worker-failed')
    assert [line['reason'] for line in rig.ledger() if line.get('kind') == 'end'] == ['worker-failed']


@pytest.mark.parametrize('outcome, reason', [('stopped', sessions_pi.STOP_FORCED),
                                             ('failed', sessions_pi_local_cli.LOCAL_STOPPED)])
def test_forced_stop_writes_stopped_on_private_record(make, outcome, reason):
    rig = make([schema_round()])
    pid = os.getpid()
    pi_state.write_record(rig.state, RUN, {**rig.record(), 'state': 'running', 'runnerPid': pid,
                                           'runnerStart': process_creation_time(pid)})
    assert pi_state.end_run_forced(rig.state, RUN, NOW, outcome, reason, lambda _pid: _runner_dead(rig), 5,
                                   sleep=lambda _seconds: None)
    record = rig.record()
    assert (record['state'], record['reason']) == (outcome, 'stopped')
    assert [line['reason'] for line in rig.ledger() if line.get('kind') == 'end'] == ['stopped']


def test_launch_failure_writes_worker_failed_on_private_record(make):
    rig = make([schema_round()])
    assert sessions_pi._end_unstarted(rig.state, RUN, '[WinError 2] The system cannot find the file', NOW)
    record = rig.record()
    assert (record['state'], record['reason']) == ('failed', 'worker-failed')
    assert [line['reason'] for line in rig.ledger() if line.get('kind') == 'end'] == ['worker-failed']
