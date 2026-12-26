"""sessions_pi_state (j240 Task 2, spec D1-D2): {pi_state}, models.json, the ledger, the start lock, run claims,
liveness from pid + start, provider spend, reconcile. Two-process tests spawn `python -c` children that import the
module from the skill folder; the state folder is always the test's temp folder."""
import json
import os
import subprocess
import sys
import textwrap
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import sessions_pi_state as pi_state
from sessions_base import NO_WINDOW, Refusal, process_creation_time
from sessions_pi_state import (STATE_ENV, Budget, ModelEntry, Models, append_ledger, claim_run, load_models,
                               provider_spend, read_ledger, read_run, reconcile, runs, save_models, start_lock,
                               state_dir, write_record)

SKILL = Path(__file__).resolve().parent.parent / 'skill'
FLAGS = NO_WINDOW if sys.platform == 'win32' else 0
NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)

CLAIM = textwrap.dedent('''
    import sys, time
    from pathlib import Path
    sys.path.insert(0, sys.argv[1])
    import sessions_pi_state
    go = Path(sys.argv[3])
    while not go.exists():
        time.sleep(0.01)
    print(sessions_pi_state.claim_run(Path(sys.argv[2]), 'j7', {'provider': 'anthropic'}), flush=True)
    if len(sys.argv) > 4:
        sys.stdin.read()
''')

HOLD = textwrap.dedent('''
    import sys
    from datetime import datetime, timezone
    from pathlib import Path
    sys.path.insert(0, sys.argv[1])
    import sessions_pi_state
    with sessions_pi_state.start_lock(Path(sys.argv[2]), datetime.now(timezone.utc)):
        print('held', flush=True)
        sys.stdin.read()
''')


def _spawn(script, *args):
    return subprocess.Popen([sys.executable, '-c', script, str(SKILL), *map(str, args)], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, creationflags=FLAGS)


def _end(child):
    child.kill()
    child.communicate(timeout=60)


def _dead():
    """A pid and start of a process that has ended."""
    child = subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read()'], stdin=subprocess.PIPE,
                             creationflags=FLAGS)
    start = process_creation_time(child.pid)
    _end(child)
    return child.pid, start


def _me():
    return os.getpid(), process_creation_time(os.getpid())


@pytest.fixture
def state(tmp_path):
    return tmp_path / 'pi-state'


def test_state_dir_order(tmp_path, monkeypatch):
    mine, machine = tmp_path / 'mine', tmp_path / 'machine'
    monkeypatch.setenv(STATE_ENV, str(machine))
    assert state_dir({STATE_ENV: str(mine)}) == mine
    assert state_dir({}) == machine
    assert state_dir({STATE_ENV: ''}) == machine
    monkeypatch.delenv(STATE_ENV)
    local = tmp_path / 'local'
    assert state_dir({'LOCALAPPDATA': str(local)}, platform='win32') == local / 'sinter' / 'pi'
    monkeypatch.setenv('LOCALAPPDATA', str(local))
    assert state_dir({}, platform='win32') == local / 'sinter' / 'pi'
    assert state_dir({}, platform='linux') == tmp_path / '.local' / 'state' / 'sinter' / 'pi'
    monkeypatch.delenv('LOCALAPPDATA')
    assert state_dir({}, platform='win32') == tmp_path / '.local' / 'state' / 'sinter' / 'pi'


def test_no_default_under_real_folder(tmp_path):
    assert state_dir(os.environ).is_relative_to(tmp_path)
    assert state_dir({}).is_relative_to(tmp_path)
    assert 'SINTER_PI_RUN' not in os.environ


def _models():
    return Models(
        entries={'haiku': ModelEntry('haiku', 'anthropic/claude-haiku-4-5', 'off', ('mechanical',), 1, (), 'cheap'),
                 'flash': ModelEntry('flash', 'google/gemini-flash', 'low', (), 2, ('C:/Dev/Acme',), '')},
        budgets={'anthropic': Budget(5.0, 1.0, 40, 30, 5, 2), 'google': Budget(None, None, None, None, None, 1)})


def test_models_round_trip(state, tmp_path):
    assert load_models(tmp_path / 'nowhere') == Models({}, {})
    models = _models()
    save_models(state, models)
    assert load_models(state) == models
    assert models.entries['flash'].provider == 'google'
    assert [path.name for path in state.iterdir()] == ['models.json']
    data = json.loads((state / 'models.json').read_text(encoding='utf-8'))
    assert [entry['name'] for entry in data['entries']] == ['flash', 'haiku']  # by name
    assert data['entries'][1]['atOnce'] == 1 and data['budgets']['anthropic']['fixRounds'] == 2


def _entry(**changes):
    entry = {'name': 'haiku', 'model': 'anthropic/claude-haiku-4-5', 'thinking': 'off', 'tiers': [], 'atOnce': 1,
             'projects': [], 'notes': ''}
    return {**entry, **changes}


BUDGET = {'monthlyUsd': 5, 'maxRunUsd': 1, 'maxTurns': 40, 'maxMinutes': 30, 'idleMinutes': 5, 'fixRounds': 2}


@pytest.mark.parametrize('text', [
    '{', '[]', '{"entries": {}, "budgets": {}}',
    json.dumps({'entries': [_entry(name='Bad Name')], 'budgets': {}}),
    json.dumps({'entries': [_entry(), _entry()], 'budgets': {}}),
    json.dumps({'entries': [_entry(tiers=['easy'])], 'budgets': {}}),
    json.dumps({'entries': [_entry(atOnce=0)], 'budgets': {}}),
    json.dumps({'entries': [_entry(model='no-slash')], 'budgets': {}}),
    json.dumps({'entries': [], 'budgets': {'anthropic': {**BUDGET, 'fixRounds': None}}}),
    json.dumps({'entries': [], 'budgets': {'anthropic': {**BUDGET, 'monthlyUsd': '5'}}}),
    json.dumps({'entries': [], 'budgets': {'anthropic': {**BUDGET, 'maxTurns': True}}}),
])
def test_models_damaged_refused(state, text):
    state.mkdir()
    (state / 'models.json').write_text(text, encoding='utf-8')
    with pytest.raises(Refusal, match='cannot be read'):
        load_models(state)


def test_claim_run_two_processes(state, tmp_path):
    go = tmp_path / 'go'
    children = [_spawn(CLAIM, state, go) for _ in range(2)]
    go.write_text('', encoding='utf-8')
    found = {}
    for child in children:
        out, err = child.communicate(timeout=60)
        assert child.returncode == 0, err
        found[out.strip()] = child.pid
    assert sorted(found) == ['j7-1', 'j7-2']
    for run, pid in found.items():
        record = read_run(state, run).record
        assert (record['state'], record['claimerPid'], record['run'], record['job']) == ('starting', pid, run, 'j7')
        assert record['provider'] == 'anthropic'


def test_starting_counts_live_until_claimer_dies(state, tmp_path):
    go = tmp_path / 'go'
    go.write_text('', encoding='utf-8')
    child = _spawn(CLAIM, state, go, 'hold')
    try:
        run = child.stdout.readline().strip()
        assert read_run(state, run).live
    finally:
        _end(child)
    assert not read_run(state, run).live
    mine = claim_run(state, 'j8', {})
    assert mine == 'j8-1' and read_run(state, mine).live
    pid, start = _dead()
    record = read_run(state, mine).record
    write_record(state, mine, {**record, 'state': 'running', 'runnerPid': pid, 'runnerStart': start})
    assert not read_run(state, mine).live  # the runner's pid written: the claimer no longer counts


def test_start_lock_two_processes(state, monkeypatch):
    monkeypatch.setattr(pi_state, 'START_WAIT_SECONDS', 0.3)
    holder = _spawn(HOLD, state)
    try:
        assert holder.stdout.readline().strip() == 'held'
        began = time.monotonic()
        with pytest.raises(Refusal, match=f'pid {holder.pid}'):
            with start_lock(state, NOW):
                pytest.fail('the lock was held')
        assert time.monotonic() - began >= 0.3
    finally:
        _end(holder)
    assert (state / 'start.lock').exists()  # killed: its lock stays, stale
    with start_lock(state, NOW):
        held = json.loads((state / 'start.lock').read_text(encoding='utf-8'))
        assert held['pid'] == os.getpid()
        with start_lock(state, NOW):  # this process again: no wait on itself
            pass
        assert (state / 'start.lock').exists()
    assert not (state / 'start.lock').exists()


def test_start_lock_left_by_an_ended_thread_of_this_process_is_taken_over(state, monkeypatch):
    """A lock this process holds for a thread that has ended (its release failed) is left, not busy: taken at once."""
    import threading
    monkeypatch.setattr(pi_state, 'START_WAIT_SECONDS', 5)
    ended = threading.Thread(target=lambda: None)
    ended.start()
    ended.join()
    assert ended.ident not in {thread.ident for thread in threading.enumerate()}
    state.mkdir()
    mine = {'pid': os.getpid(), 'start': process_creation_time(os.getpid()), 'view': pi_state.pid_view(),
            'thread': ended.ident, 'time': '2026-12-07T00:00:00Z'}
    (state / 'start.lock').write_text(json.dumps(mine), encoding='utf-8')
    began = time.monotonic()
    with start_lock(state, NOW):
        assert json.loads((state / 'start.lock').read_text(encoding='utf-8'))['thread'] != ended.ident
    assert time.monotonic() - began < 1


def test_start_lock_left_by_this_thread_outside_a_hold_is_taken_over(state, monkeypatch):
    """A lock naming this live thread with no hold of it here (its release failed) is left, not busy: no self-wait."""
    import threading
    monkeypatch.setattr(pi_state, 'START_WAIT_SECONDS', 5)
    state.mkdir()
    mine = {'pid': os.getpid(), 'start': process_creation_time(os.getpid()), 'view': pi_state.pid_view(),
            'thread': threading.get_ident(), 'time': '2026-12-07T00:00:00Z'}
    (state / 'start.lock').write_text(json.dumps(mine), encoding='utf-8')
    began = time.monotonic()
    with start_lock(state, NOW):
        assert json.loads((state / 'start.lock').read_text(encoding='utf-8'))['time'] != mine['time']
    assert time.monotonic() - began < 1


def test_start_lock_release_retries_a_remove_refused_for_a_moment(state, monkeypatch):
    """Windows: deleting the lock while a waiter reads it is refused for a moment; release retries, never leaks it."""
    refusals = []
    real_remove = os.remove

    def busy_then_real(path):
        if len(refusals) < 2:
            refusals.append(path)
            raise PermissionError(13, 'in use', str(path))
        real_remove(path)

    monkeypatch.setattr(pi_state.os, 'remove', busy_then_real)
    with start_lock(state, NOW):
        pass
    assert len(refusals) == 2
    assert not (state / 'start.lock').exists()


def test_start_lock_unreadable_lock_waits_then_busy(state, monkeypatch):
    """Windows: a lock its holder is deleting cannot be read for a moment: busy, waited, never a traceback."""
    monkeypatch.setattr(pi_state, 'START_WAIT_SECONDS', 0.2)
    state.mkdir()
    (state / 'start.lock').write_text('{}', encoding='utf-8')

    def in_use(path):
        raise PermissionError(13, 'in use', str(path))

    monkeypatch.setattr(pi_state, '_seen', in_use)
    with pytest.raises(Refusal, match='its lock cannot be read'):
        with start_lock(state, NOW):
            pytest.fail('taken while unreadable')


@pytest.mark.skipif(sys.platform != 'win32', reason='a deleted file lingers on Windows only')
def test_start_lock_gone_between_the_refusal_and_the_look(state, monkeypatch):
    """Fault: a lock whose delete ends just after it refused the next one's file fails that run with a traceback. A
    folder that takes no file still raises."""
    refusals = []
    real_open = os.open

    def refused(path, *how):
        if str(path).endswith('start.lock') and len(refusals) < most:
            refusals.append(path)
            raise PermissionError(13, 'being deleted', str(path))
        return real_open(path, *how)

    monkeypatch.setattr(pi_state.os, 'open', refused)
    monkeypatch.setattr(pi_state, 'LOCK_PAUSE_SECONDS', 0)
    most = 2
    with start_lock(state, NOW):
        assert len(refusals) == 2
    most = 1000
    with pytest.raises(PermissionError):
        with start_lock(state, NOW):
            pytest.fail('taken where no file can be made')
    refusals.clear()
    with pytest.raises(PermissionError):  # a try-lock says so too, never "busy"
        with pi_state.pi_file_lock(state / 'start.lock', NOW, 'busy {holder} {path}', 0.0):
            pytest.fail('taken where no file can be made')


def test_read_run_liveness_from_pid_not_status(state):
    pid, start = _me()
    write_record(state, 'j1-1', {'job': 'j1', 'state': 'done', 'runnerPid': pid, 'runnerStart': start})
    assert read_run(state, 'j1-1').live
    dead_pid, dead_start = _dead()
    write_record(state, 'j2-1', {'job': 'j2', 'state': 'running', 'runnerPid': dead_pid, 'runnerStart': dead_start})
    assert not read_run(state, 'j2-1').live
    if start is not None:  # a reused pid: same number, another start
        write_record(state, 'j3-1', {'job': 'j3', 'state': 'running', 'runnerPid': pid, 'runnerStart': start + 10 ** 9})
        assert not read_run(state, 'j3-1').live
    assert read_run(state, 'j9-9') is None
    assert read_run(state, '../models') is None
    write_record(state, 'j10-1', {'job': 'j10', 'state': 'done'})
    assert [view.run for view in runs(state)][:2] == ['j1-1', 'j2-1'] and runs(state)[-1].run == 'j10-1'
    assert not read_run(state, 'j10-1').live
    assert not [path for path in (state / 'runs').iterdir() if path.suffix != '.json']


def _end_line(run, provider, cost, at=NOW):
    return {'kind': 'end', 'run': run, 'provider': provider, 'costUsd': cost, 'status': 'done', 'at': at.isoformat()}


def test_provider_spend_counts_open_records(state):
    pid, start = _me()
    dead_pid, dead_start = _dead()
    append_ledger(state, _end_line('j1-1', 'anthropic', 1.25))
    write_record(state, 'j1-1', {'provider': 'anthropic', 'costUsd': 1.25, 'state': 'done'})  # ended: ledger only
    write_record(state, 'j2-1', {'provider': 'anthropic', 'costUsd': 0.5, 'state': 'running', 'runnerPid': pid,
                                 'runnerStart': start})
    write_record(state, 'j3-1', {'provider': 'anthropic', 'costUsd': 0.25, 'state': 'running', 'runnerPid': dead_pid,
                                 'runnerStart': dead_start})  # killed mid-round, not reconciled yet: still counted
    write_record(state, 'j4-1', {'provider': 'google', 'costUsd': 9.0, 'state': 'running'})
    append_ledger(state, _end_line('j5-1', 'google', 3.0))
    assert provider_spend(state, 'anthropic', NOW) == pytest.approx(2.0)
    assert provider_spend(state, 'google', NOW) == pytest.approx(12.0)
    assert provider_spend(state, 'openai', NOW) == 0


def test_omitted_legacy_cost_is_still_accepted(state):
    write_record(state, 'j1-1', {'provider': 'fixture', 'private': True, 'state': 'done'})
    assert reconcile(state, NOW) == ['j1-1']
    assert read_ledger(state)[0]['costUsd'] == 0.0
    assert provider_spend(state, 'fixture', NOW) == 0.0


@pytest.mark.parametrize('amount', [10**400, float('inf'), float('-inf'), float('nan'), -1, True, None, 'fixture-value'])
def test_malformed_cost_stops_reconciliation_and_spend_without_booking_zero(state, amount):
    write_record(state, 'j1-1', {'provider': 'fixture', 'private': True, 'costUsd': amount, 'state': 'done'})
    with pytest.raises(Refusal, match='invalid recorded cost'):
        reconcile(state, NOW)
    assert read_ledger(state) == []
    with pytest.raises(Refusal, match='invalid recorded cost'):
        provider_spend(state, 'fixture', NOW)
    with pytest.raises(Refusal, match='invalid recorded cost'):
        provider_spend(state, 'fixture', NOW, lines=[_end_line('j2-1', 'fixture', amount)], views=[])


def test_private_status_survives_bad_cost_before_formatting(state, monkeypatch, capsys):
    import sessions_pi as pi
    import sessions_pi_run_local as local

    monkeypatch.setattr(local, 'project_of', lambda *_: state.parent)
    monkeypatch.setattr(local, 'settle', lambda *_: None)
    write_record(state, 'j1-1', {'private': True, 'costUsd': 10**400, 'state': 'done', 'reason': 'fixture-text',
                                 'project': 'fixture-path', 'testOutput': 'fixture-log'})
    for key in ('j1-1', None):
        assert pi._status(state.parent, {}, state, NOW, key) == 0
        text = capsys.readouterr().out
        assert 'invalid recorded cost' in text and 'fixture-' not in text and 'Pi run j1-1: done' in text
        assert '$' not in text and read_ledger(state) == []


def test_invalid_cost_does_not_crash_ordinary_status(state, monkeypatch, capsys):
    import sessions_pi as pi
    import sessions_pi_run_local as local

    monkeypatch.setattr(local, 'project_of', lambda *_: state.parent)
    monkeypatch.setattr(local, 'settle', lambda *_: None)
    write_record(state, 'j1-1', {'state': 'done', 'costUsd': 10**400, 'model': 'ordinary'})
    assert pi._status(state.parent, {}, state, NOW, 'j1-1') == 0
    text = capsys.readouterr().out
    assert 'invalid recorded cost' in text and 'Cost ?' in text and 'ordinary' in text
    assert read_ledger(state) == []


def test_reconcile_dead_run_once(state):
    pid, start = _me()
    dead_pid, dead_start = _dead()
    write_record(state, 'j1-1', {'provider': 'anthropic', 'costUsd': 1.0, 'state': 'done', 'runnerPid': dead_pid,
                                 'runnerStart': dead_start})
    append_ledger(state, _end_line('j1-1', 'anthropic', 1.0))
    write_record(state, 'j2-1', {'provider': 'anthropic', 'costUsd': 0.5, 'state': 'running', 'runnerPid': pid,
                                 'runnerStart': start})
    write_record(state, 'j3-1', {'job': 'j3', 'project': 'C:/Dev/Acme', 'model': 'haiku', 'provider': 'anthropic',
                                 'costUsd': 0.25, 'state': 'running', 'runnerPid': dead_pid, 'runnerStart': dead_start})
    assert reconcile(state, NOW) == ['j3-1']
    ends = [line for line in read_ledger(state) if line.get('kind') == 'end' and line.get('run') == 'j3-1']
    assert len(ends) == 1
    assert {key: ends[0][key] for key in ('status', 'reason', 'costUsd', 'provider', 'model', 'project', 'at')} == {
        'status': 'stopped', 'reason': 'runner gone', 'costUsd': 0.25, 'provider': 'anthropic', 'model': 'haiku',
        'project': 'C:/Dev/Acme', 'at': NOW.isoformat()}
    assert read_run(state, 'j3-1').record['state'] == 'stopped'
    assert reconcile(state, NOW) == []
    assert provider_spend(state, 'anthropic', NOW) == pytest.approx(1.75)
    assert not (state / 'start.lock').exists()


def test_month_edges_local(state, monkeypatch):
    first = datetime(2026, 12, 1).astimezone()  # local midnight, 1 December
    append_ledger(state, _end_line('j1-1', 'anthropic', 1.0, (first - timedelta(seconds=1)).astimezone(timezone.utc)))
    append_ledger(state, _end_line('j2-1', 'anthropic', 2.0, first.astimezone(timezone.utc)))
    assert provider_spend(state, 'anthropic', datetime(2026, 12, 20, 12).astimezone()) == pytest.approx(2.0)
    assert provider_spend(state, 'anthropic', datetime(2026, 11, 20, 12).astimezone()) == pytest.approx(1.0)
    assert provider_spend(state, 'anthropic', datetime(2027, 1, 2, 12).astimezone()) == 0
    west = timezone(timedelta(hours=-5))
    monkeypatch.setattr(pi_state, '_local_zone', lambda: west)
    late = datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc)  # 30 November, 22:00 at -5
    append_ledger(state, _end_line('j3-1', 'openai', 4.0, late))
    assert provider_spend(state, 'openai', datetime(2026, 11, 30, 23, tzinfo=west)) == pytest.approx(4.0)
    assert provider_spend(state, 'openai', datetime(2026, 12, 1, 12, tzinfo=timezone.utc)) == 0


def test_ledger_torn_line_skipped(state):
    assert read_ledger(state) == []
    append_ledger(state, {'kind': 'start', 'run': 'j1-1'})
    with open(state / 'ledger.jsonl', 'ab') as ledger:
        ledger.write(b'[1, 2]\n{"kind": "end", "ru')  # a list line, then a writer killed mid-line
    append_ledger(state, {'kind': 'end', 'run': 'j1-1', 'costUsd': 1.0})
    lines = read_ledger(state)
    assert [line['kind'] for line in lines] == ['start', 'end']
    assert all(isinstance(line['at'], str) for line in lines)
    append_ledger(state, {'kind': 'verdict', 'run': 'j1-1', 'at': NOW.isoformat()})
    assert read_ledger(state)[-1]['at'] == NOW.isoformat()  # a given `at` is kept


def test_provider_spend_counts_one_end_line_per_run(state):
    """N1: a second end line for a run (the runner's fallback past the lock wait) is never counted twice."""
    append_ledger(state, _end_line('j1-1', 'anthropic', 1.0))
    append_ledger(state, _end_line('j1-1', 'anthropic', 1.0))
    assert provider_spend(state, 'anthropic', NOW) == pytest.approx(1.0)


@pytest.mark.skipif(sys.platform != 'win32', reason='a POSIX O_APPEND write is atomic')
def test_ledger_append_holds_its_lock_while_it_writes(state, monkeypatch):
    """M2.1: Windows emulates O_APPEND by seek + write: two appenders hold a byte-range lock past the data."""
    import msvcrt
    seen = []
    real_write = os.write
    where = getattr(pi_state, 'LEDGER_LOCK_AT', 1 << 40)

    def write(handle, data):
        other = os.open(state / 'ledger.jsonl', os.O_RDWR | getattr(os, 'O_BINARY', 0))
        try:
            os.lseek(other, where, os.SEEK_SET)
            try:
                msvcrt.locking(other, msvcrt.LK_NBLCK, 1)
            except OSError:
                seen.append('held')
            else:
                os.lseek(other, where, os.SEEK_SET)
                msvcrt.locking(other, msvcrt.LK_UNLCK, 1)
                seen.append('free')
        finally:
            os.close(other)
        return real_write(handle, data)
    monkeypatch.setattr(pi_state.os, 'write', write)
    append_ledger(state, {'kind': 'start', 'run': 'j1-1'})
    monkeypatch.undo()
    assert seen == ['held'] and [line['run'] for line in read_ledger(state)] == ['j1-1']


@pytest.mark.parametrize('budget', ['{"monthlyUsd": NaN, "fixRounds": 1}', '{"maxRunUsd": Infinity, "fixRounds": 1}'])
def test_budget_not_a_finite_number_refused(state, budget):
    """M2.2: NaN compares false with every cap, so a NaN cap would never stop a run."""
    state.mkdir()
    (state / 'models.json').write_text('{"entries": [], "budgets": {"anthropic": ' + budget + '}}', encoding='utf-8')
    with pytest.raises(Refusal, match='cannot be read'):
        load_models(state)


def test_budget_provider_named_as_model_ids_name_it():
    """M2.4: one provider pattern: a provider a model id may carry can have a budget."""
    assert pi_state.budget_from('vercel.ai-gateway', {'fixRounds': 1}).fix_rounds == 1
    assert pi_state.entry_from({'name': 'v', 'model': 'vercel.ai-gateway/x', 'thinking': 'off', 'tiers': [],
                                'atOnce': 1, 'projects': [], 'notes': ''}).provider == 'vercel.ai-gateway'
    with pytest.raises(ValueError):
        pi_state.budget_from('Anthropic', {'fixRounds': 1})


def test_reconcile_finished_record_books_at_its_end(state):
    """M2.3: a run that ended but whose runner died before its end line: the line carries the record's end time."""
    dead_pid, dead_start = _dead()
    ended = '2026-11-15T12:00:00+00:00'
    write_record(state, 'j1-1', {'provider': 'anthropic', 'costUsd': 1.0, 'state': 'done', 'reason': '',
                                 'ended': ended, 'runnerPid': dead_pid, 'runnerStart': dead_start})
    assert reconcile(state, NOW) == ['j1-1']
    [end] = [line for line in read_ledger(state) if line.get('kind') == 'end']
    assert (end['status'], end['at'], end['costUsd']) == ('done', ended, 1.0)
    assert read_run(state, 'j1-1').record['state'] == 'done'
    assert provider_spend(state, 'anthropic', NOW) == 0  # booked in November


def test_reconcile_unreadable_record(state):
    """M2.3: a record a killed writer left broken: one end line at no cost, the file left as it is."""
    (state / 'runs').mkdir(parents=True)
    path = state / 'runs' / 'j1-1.json'
    path.write_text('{', encoding='utf-8')
    old = time.time() - 120
    os.utime(path, (old, old))
    assert reconcile(state, NOW) == ['j1-1'] and reconcile(state, NOW) == []
    [end] = [line for line in read_ledger(state) if line.get('kind') == 'end']
    assert (end['status'], end['costUsd']) == ('stopped', 0.0) and path.read_text(encoding='utf-8') == '{'


def _entry_data(model, **more):
    return {'name': 'a', 'model': model, 'thinking': 'low', 'tiers': [], 'atOnce': 1, 'projects': [], 'notes': '',
            **more}


def test_entry_billing_round_trip():
    """j484 D1: billing kind on an entry; missing = key; written only when plan (old files byte-identical)."""
    assert pi_state.entry_from(_entry_data('openai/m', billing='plan')).billing == 'plan'
    key = pi_state.entry_from(_entry_data('openai/m'))
    assert key.billing == 'key' and 'billing' not in pi_state.entry_data(key)
    assert pi_state.entry_data(pi_state.entry_from(_entry_data('openai/m', billing='plan')))['billing'] == 'plan'


def test_models_file_without_billing_byte_identical(state):
    text = json.dumps({'entries': [_entry_data('anthropic/claude-haiku-4-5')],
                       'budgets': {'anthropic': {'monthlyUsd': 5.0, 'maxRunUsd': None, 'maxTurns': None,
                                                 'maxMinutes': None, 'idleMinutes': None, 'fixRounds': 1}}},
                      indent=2) + '\n'
    state.mkdir(parents=True, exist_ok=True)
    (state / 'models.json').write_text(text, encoding='utf-8')
    save_models(state, load_models(state))
    assert (state / 'models.json').read_bytes() == text.encode('utf-8')


def test_entry_billing_rules(monkeypatch):
    """j484 D1: plan only on PLAN_PROVIDERS; openai-codex only plan; a kind outside BILLINGS refused; a local
    provider takes no plan."""
    for model in ('anthropic/x', 'google/x'):
        with pytest.raises(ValueError, match='openai, openai-codex'):
            pi_state.entry_from(_entry_data(model, billing='plan'))
    for more in ({'billing': 'key'}, {}):
        with pytest.raises(ValueError, match='--billing plan'):
            pi_state.entry_from(_entry_data('openai-codex/x', **more))
    with pytest.raises(ValueError, match='billing'):
        pi_state.entry_from(_entry_data('openai/x', billing='other'))
    from sessions_pi_local import LocalProvider, local_data, provider_checksum
    local = LocalProvider('sinter-local', 'on-demand', 'http://127.0.0.1:9931/v1', 'model-a', 'k', ('llama-server',),
                          120, 10, None, None, False, False, '')
    local = LocalProvider(**{**local.__dict__, 'checksum': provider_checksum(local)})
    monkeypatch.setattr(pi_state, 'PLAN_PROVIDERS', (*pi_state.PLAN_PROVIDERS, 'sinter-local'))  # reach the local rule
    with pytest.raises(ValueError, match='local provider'):
        pi_state.models_from({'entries': [_entry_data('sinter-local/model-a', billing='plan')], 'budgets': {},
                              'local': local_data({'sinter-local': local})})


def test_entry_billing_refusals_name_the_file_field():
    """T1-M1 (D8): an apply file or hand edit reaches these too: each names the file field as well as the flag."""
    cases = [(_entry_data('openai/x', billing='Plan'), 'set "billing" to key or plan'),
             (_entry_data('openai-codex/x', billing='key'), '--billing plan (or "billing": "plan" in the file)'),
             (_entry_data('google/x', billing='plan'), '--billing key (or "billing": "key" in the file)')]
    for data, fix in cases:
        with pytest.raises(ValueError) as refused:
            pi_state.entry_from(data)
        assert fix in str(refused.value), str(refused.value)


def test_plan_only_rule_one_source(monkeypatch):
    """T2-M3: plan-only providers live in sessions_pi_state alone; the login check and the private gate use it."""
    import sessions_pi_models
    import sessions_pi_private
    assert sessions_pi_models.PLAN_ONLY_PROVIDERS is pi_state.PLAN_ONLY_PROVIDERS
    assert sessions_pi_private.PLAN_ONLY_PROVIDERS is pi_state.PLAN_ONLY_PROVIDERS
    monkeypatch.setattr(pi_state, 'PLAN_ONLY_PROVIDERS', ('openai-codex', 'openai'))
    with pytest.raises(ValueError, match='ChatGPT plan only'):
        pi_state.entry_from(_entry_data('openai/x', billing='key'))
    for provider in ('openai-codex', 'openai'):
        monkeypatch.setattr(sessions_pi_private, 'PLAN_ONLY_PROVIDERS', pi_state.PLAN_ONLY_PROVIDERS)
        with pytest.raises(sessions_pi_private.PrivateRefused):
            sessions_pi_private._checked_billing('w', provider, None, 'key')


def test_provider_spend_skips_plan(state):
    """j484 D3: a plan run's end line and its live record are no dollars; an old line without billing counts."""
    pid, start = _me()
    append_ledger(state, {**_end_line('j1-1', 'openai', 3.0), 'billing': 'plan'})
    append_ledger(state, _end_line('j2-1', 'openai', 2.0))
    write_record(state, 'j3-1', {'provider': 'openai', 'costUsd': 4.0, 'state': 'running', 'billing': 'plan',
                                 'runnerPid': pid, 'runnerStart': start})
    assert provider_spend(state, 'openai', NOW) == pytest.approx(2.0)


def test_reconcile_end_line_carries_plan_billing(state):
    """j484 R9: reconcile's end line of a plan record says billing plan; a key record's line has no billing key."""
    dead_pid, dead_start = _dead()
    write_record(state, 'j1-1', {'provider': 'openai', 'costUsd': 0.0, 'state': 'running', 'billing': 'plan',
                                 'runnerPid': dead_pid, 'runnerStart': dead_start})
    write_record(state, 'j2-1', {'provider': 'anthropic', 'costUsd': 0.5, 'state': 'running',
                                 'runnerPid': dead_pid, 'runnerStart': dead_start})
    assert sorted(reconcile(state, NOW)) == ['j1-1', 'j2-1']
    ends = {line['run']: line for line in read_ledger(state) if line.get('kind') == 'end'}
    assert ends['j1-1']['billing'] == 'plan' and 'billing' not in ends['j2-1']
