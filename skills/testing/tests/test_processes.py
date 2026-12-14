"""How many processes a target's command starts, its budget and its flags."""
import sys
from datetime import datetime, timedelta, timezone

import pytest

import testing
import testing_job
import testing_records
from test_run import project, run_lines  # noqa: F401  (the fixture)

WINDOWS = pytest.mark.skipif(sys.platform != 'win32', reason='Job Objects: Windows only')


def run(tmp_path, code, timeout=60):
    (tmp_path / 'logs').mkdir(exist_ok=True)
    return testing.run_command('t', [sys.executable, '-c', code], tmp_path, tmp_path, timeout, False)


CHILDREN = ('import subprocess, sys\n'
            'for _ in range(3):\n'
            "    subprocess.run([sys.executable, '-c', 'pass'], creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))")


@WINDOWS
def test_counts_every_process_the_target_started(tmp_path):
    outcome = run(tmp_path, CHILDREN)
    assert outcome.word == 'PASS' and outcome.processes >= 4, outcome


@WINDOWS
def test_the_job_does_not_kill_on_close_once_resumed(tmp_path):
    proc, count = testing_job.start([sys.executable, '-c', 'pass'])
    import ctypes
    kernel, _, limits_type, _ = testing_job._windows()
    limits = limits_type()
    assert kernel.QueryInformationJobObject(count._job, testing_job.EXTENDED_LIMITS, ctypes.byref(limits),
                                            ctypes.sizeof(limits), None)
    proc.wait(timeout=30)
    count.close()
    assert limits.BasicLimitInformation.LimitFlags == testing_job.BREAKAWAY_OK


def test_timeout_still_kills_the_tree_and_records_no_count(tmp_path):
    outcome = run(tmp_path, 'import time\ntime.sleep(60)', timeout=1)
    assert (outcome.word, outcome.reason, outcome.processes) == ('FAIL', 'timeout', None)


@WINDOWS
def test_job_failure_still_runs_the_target(tmp_path, monkeypatch):
    def broken(*_):
        raise TypeError('no job')

    monkeypatch.setattr(testing_job, '_new_job', broken)
    outcome = run(tmp_path, 'pass', timeout=30)
    assert (outcome.word, outcome.processes) == ('PASS', None)


def test_inside_a_pi_run_no_job(tmp_path, monkeypatch):
    monkeypatch.setenv('SINTER_PI_RUN', '1')
    assert run(tmp_path, 'pass').processes is None


START = datetime(2026, 12, 1, tzinfo=timezone.utc)


def status(tmp_path, counts, budget=None):
    records = [{'kind': 'run', 'target': 'a', 'seconds': 1.0, 'passed': True, 'processes': count,
                'time': testing.stamp(START + timedelta(minutes=i))} for i, count in enumerate(counts)]
    config = None
    if budget is not None:
        (tmp_path / '.claude').mkdir(exist_ok=True)
        (tmp_path / '.claude' / 'tests.json').write_text(
            '{"version": 1, "targets": [{"name": "a", "paths": ["a/**"], "command": ["x"], "budget_processes": %d}], '
            '"full": {"budget_minutes": 1}}' % budget, encoding='utf-8')
        config = testing.load_config(tmp_path)
    return testing_records._status_from(records, config, tmp_path, START + timedelta(hours=1))


def test_over_processes_flag(tmp_path):
    found = status(tmp_path, [8, 30], budget=20)
    assert found['flags']['over_processes'] == ['a'] and found['flags']['more_processes'] == []
    texts = testing_records._flag_texts(found['flags'])
    assert any(text.startswith('OVER PROCESSES a') for text in texts), texts


def test_more_processes_flag_needs_history_and_50(tmp_path):
    assert status(tmp_path, [100] * 4 + [500])['flags']['more_processes'] == []
    assert status(tmp_path, [20] * 5 + [60])['flags']['more_processes'] == []  # 3 x, but only 40 more
    assert status(tmp_path, [200] * 5 + [290])['flags']['more_processes'] == []  # 90 more, under 1.5 x
    assert status(tmp_path, [100] * 5 + [200])['flags']['more_processes'] == ['a']


def test_check_due_names_a_process_spike_as_a_count(tmp_path):
    found = status(tmp_path, [100] * 5 + [200])
    [due] = [text for text in testing_records._flag_texts(found['flags']) if text.startswith('CHECK DUE')]
    assert '(200 processes > 1.5 x median 100)' in due, due


@pytest.mark.parametrize('value', ['0', '-1', '1.5', 'true'])
def test_budget_processes_must_be_positive(tmp_path, value):
    (tmp_path / '.claude').mkdir()
    (tmp_path / '.claude' / 'tests.json').write_text(
        '{"version": 1, "targets": [{"name": "a", "paths": ["a/**"], "command": ["x"], "budget_processes": %s}], '
        '"full": {"budget_minutes": 1}}' % value, encoding='utf-8')
    with pytest.raises(testing.ConfigError, match='budget_processes'):
        testing.load_config(tmp_path)
