"""testing.py worth: what test files cost and caught, the verdicts on record, and the check that enough test minutes
raise. Tmp repo and record folder only."""
import json
import os
from datetime import timedelta
from types import SimpleNamespace

import testing
import testing_once
import testing_records
import testing_worth
from test_record import NOW, budget_config, checked_line, run_line, stamp, status_of, write_lines


def junit(folder, name, *cases):
    (folder / 'junit').mkdir(parents=True, exist_ok=True)
    body = ''.join(f'<testcase classname="{group}" name="{test}" time="{seconds}"/>' for group, test, seconds in cases)
    (folder / 'junit' / f'{name}-1-1000.xml').write_text(f'<testsuites><testsuite>{body}</testsuite></testsuites>')


def job_line(job, head, days, failed=None):
    return {'kind': 'job-run', 'time': stamp(NOW - timedelta(days=days)), 'job': job, 'head': head,
            'failed': failed or {}}


def test_a_catch_is_a_failure_that_a_code_change_answered_and_is_kept_for_good(repo, simple_map, monkeypatch):
    """Faults: a failure fixed in the tests alone shields a brittle test; a real catch is lost when `--failed` passed
    before the commit, when the tool names no test ids, or when its run line is trimmed."""
    monkeypatch.setenv('SINTER_TESTS_NOW', stamp(NOW))
    repo.write_map(simple_map())
    for name in ('tests/test_real.py', 'tests/test_brittle.py', 'web/cart.test.ts', 'a/x.py'):
        repo.write(name, '1\n')
    first = repo.commit()
    repo.write('a/x.py', '2\n')
    code_fixed = repo.commit()
    repo.write('tests/test_brittle.py', '2\n')
    test_fixed = repo.commit()
    folder = testing.record_dir(repo.path, os.environ)
    failed = {'a': ['tests/test_real.py::test_x'], 'web': []}
    write_lines(folder, [{**job_line('j1', first, 89, failed), 'failed_groups': {'web': ['web\\cart.test.ts']}},
                         job_line('j1', first, 89), job_line('j1', code_fixed, 88),
                         job_line('j2', code_fixed, 2, {'a': ['tests/test_brittle.py::test_y']}),
                         job_line('j2', test_fixed, 1)])
    junit(folder, 'a', ('tests.test_real', 'test_x', 600), ('tests.test_brittle.TestGroup', 'test_y[1]', 200),
          ('tests.test_brittle.TestGroup', 'test_y[2]', 220), ('web/cart.test.ts', 'adds', 60))
    expected = [{'file': 'tests/test_brittle.py', 'minutes': 7.0, 'tests': 1, 'caught': 0},
                {'file': 'tests/test_real.py', 'minutes': 10.0, 'tests': 1, 'caught': 1},
                {'file': 'web/cart.test.ts', 'minutes': 1.0, 'tests': 1, 'caught': 1}]
    assert json.loads(repo.cli('worth', '--json').out)['next'] == expected
    testing.rebuild_status(folder, None, repo.path, NOW + timedelta(days=30))  # trims the run lines of j1
    assert not any(line.get('job') == 'j1' and line['kind'] == 'job-run' for line in testing.read_records(folder))
    assert json.loads(repo.cli('worth', '--json').out)['next'] == expected


def test_a_failed_units_report_names_the_files_its_output_does_not(tmp_path):
    """Fault: vitest, jest, cargo and go projects never show a catch, so every test there looks unproven."""
    junit(tmp_path, 'web', ('web/cart.test.ts', 'adds', 1))
    report = tmp_path / 'junit' / 'web-1-1000.xml'
    report.write_text(report.read_text().replace('time="1"/>', 'time="1"><failure/></testcase>'))
    outcome = SimpleNamespace(word='FAIL', exit=1, reason=None, log=tmp_path / 'logs' / 'web-1-1000.log')
    line = testing_once.job_line('j1', 'abc', {'web': outcome}, stamp(NOW), {})
    assert line['failed'] == {'web': []} and line['failed_groups'] == {'web': ['web/cart.test.ts']}


def test_every_file_is_judged_once_before_one_comes_back(repo, simple_map, monkeypatch):
    """Faults: a judged file offered again at every check, never again, or ahead of files nobody judged."""
    monkeypatch.setenv('SINTER_TESTS_NOW', stamp(NOW))
    repo.write_map(simple_map())
    for name in ('tests/test_a.py', 'tests/test_b.py'):
        repo.write(name, '1\n')
    repo.commit()
    folder = testing.record_dir(repo.path, os.environ)
    junit(folder, 'a', ('tests.test_a', 'test_x', 600), ('tests.test_b', 'test_x', 6), ('it::cargo', 'one', 3))
    assert repo.cli('worth', '--judged', 'tests/test_a.py', '--verdict', 'keep').code == 2  # no reason given
    judged = repo.cli('worth', '--judged', './tests/test_a.py', 'it::cargo', '--verdict', 'keep', '--why', 'the only lock test')
    assert judged.code == 0, judged.err

    def offered(now):
        found, _ = testing_worth.report(repo.path, folder, testing.read_records(folder), now)
        return [row['file'] for row in found['next']]

    assert offered(NOW) == ['tests/test_b.py']
    assert offered(NOW + timedelta(days=testing_worth.JUDGED_DAYS)) == ['tests/test_b.py', 'tests/test_a.py', 'it::cargo']
    junit(folder, 'b', ('tests.test_a', 'test_x', 600))
    assert offered(NOW) == ['tests/test_b.py']  # more runs, no dearer one
    junit(folder, 'c', ('tests.test_a', 'test_x', 3000))
    assert offered(NOW) == ['tests/test_b.py', 'tests/test_a.py']


def test_enough_test_minutes_raise_the_check(tmp_path, repo, simple_map):
    """Fault: a busy project's suite goes 30 days unjudged, or its full line counts the same minutes twice."""
    config = budget_config(repo, simple_map)
    seconds = testing_records.DUE_MINUTES * 60
    early = [checked_line(2), run_line('b', 1, seconds=seconds / 2), run_line('b', 3, seconds=seconds)]
    assert status_of(tmp_path, config, early, 'early')['flags']['check_due'] is False
    due = status_of(tmp_path, config, [checked_line(2), run_line('b', 1, seconds=seconds)], 'due')['flags']
    assert due['check_due'] is True and due['check_minutes'] == testing_records.DUE_MINUTES
