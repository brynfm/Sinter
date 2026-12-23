"""One targeted run per job, then only what failed (testing_once), through the runner's command line."""
import json
import os
import sys
from pathlib import Path

import testing_once

TEST_FILE = ("import pathlib\n"
             "def test_good():\n    pass\n"
             "def test_bad():\n    assert not pathlib.Path('a/broken').exists()\n")
MAP = {'version': 1, 'full': {'budget_minutes': 5}, 'no_tests': ['.claude/**'],
       'targets': [{'name': 'a', 'paths': ['a/**'],
                    'command': [sys.executable, '-m', 'pytest', 'a', '-q', '-p', 'no:cacheprovider'],
                    'one': [sys.executable, '-m', 'pytest', '{test}', '-q', '-p', 'no:cacheprovider']}]}


def project(repo):
    repo.write_map(MAP)
    repo.write('a/test_a.py', TEST_FILE)
    base = repo.commit()
    repo.write('a/broken')
    repo.commit(message='j7: change')
    return base


def test_a_second_targeted_run_is_refused_and_failed_reruns_only_the_failure(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    base = project(repo)
    assert repo.cli('run', '--since', base).code == 1
    repo.write('a/more.txt')
    second = repo.cli('run', '--since', base)
    assert second.code == 2 and 'REFUSED: j7' in second.err and 'run --failed' in second.err
    (repo.path / 'a/broken').unlink()
    again = repo.cli('run', '--failed')
    assert again.code == 0, again.out + again.err
    assert 'what failed, in a' in again.out and '1 passed' not in again.err
    assert 'nothing failed' in repo.cli('run', '--failed').out
    repo.write('a/test_a.py', TEST_FILE + '# more\n')  # a change a test reads: a targeted run would run it
    assert 'it passed' in repo.cli('run', '--since', base).err


def test_a_failed_test_since_removed_is_not_asked_for_again(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    base = project(repo)
    assert repo.cli('run', '--since', base).code == 1
    repo.write('a/test_a.py', TEST_FILE.replace('def test_bad', 'def test_renamed'))
    again = repo.cli('run', '--failed')
    assert again.code == 0 and 'GONE' in again.out, again.out + again.err


def test_full_runs_and_runs_with_no_job_are_not_limited(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    base = project(repo)
    (repo.path / 'a/broken').unlink()
    repo.write('a/test_a.py', TEST_FILE + '# fixed\n')  # a change a test reads: the runs below run it
    assert repo.cli('run', '--since', base, '--job', 'none').code == 0
    repo.write('a/more.txt')
    assert repo.cli('run', '--since', base, '--job', 'none').code == 0
    assert repo.cli('run', '--since', base).code != 2  # the job's own run is still there
    assert repo.cli('run', '--full', '--fresh').code == 0


def test_the_job_is_named_by_flag_environment_branch_or_commits(repo):
    base = repo.commit(message='base')
    assert testing_once.job_id(repo.path, None, base, {}) is None
    repo.commit(message='j7: one')
    assert testing_once.job_id(repo.path, None, base, {}) == 'j7'
    repo.commit(message='other (j8)')
    assert testing_once.job_id(repo.path, None, base, {}) is None  # two jobs in the range: not guessed
    assert testing_once.job_id(repo.path, None, base, {'SINTER_JOB': 'j9'}) == 'j9'
    assert testing_once.job_id(repo.path, 'j3', base, {'SINTER_JOB': 'j9'}) == 'j3'
    repo.git('checkout', '-q', '-b', 'j12')
    assert testing_once.job_id(repo.path, None, None, {}) == 'j12'


def test_rerun_takes_every_failed_test_or_the_whole_command():
    command, one = ['pytest', 'a'], ['pytest', '{test}', '-q']
    assert testing_once.rerun_argv(command, one, ['x::a', 'x::b']) == ['pytest', 'x::a', 'x::b', '-q']
    assert testing_once.rerun_argv(command, one, []) == command
    assert testing_once.rerun_argv(command, None, ['x::a']) == command


PARAM_FILE = ("import pytest, pathlib\n"
              "@pytest.mark.parametrize('x', [1, 2, 3])\n"
              "def test_p(x):\n    assert not pathlib.Path('a/broken').exists()\n")


def gone_lines(repo):
    runs = Path(os.environ['SINTER_TESTS_DIR']).rglob('runs.jsonl')
    return [json.loads(row) for f in runs for row in f.read_text().splitlines() if '"gone"' in row]


def test_a_removed_parameter_is_named_gone_and_the_rest_still_rerun(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    repo.write_map(MAP)
    repo.write('.gitignore', '__pycache__/\n')
    repo.write('a/test_a.py', PARAM_FILE)
    base = repo.commit()
    repo.write('a/broken')
    repo.commit(message='j7: change')
    assert repo.cli('run', '--since', base).code == 1
    (repo.path / 'a/broken').unlink()
    repo.write('a/test_a.py', PARAM_FILE.replace('[1, 2, 3]', '[1, 2]'))
    repo.commit(message='j7: fewer')
    repo.write('a/untracked.txt', 'x')
    again = repo.cli('run', '--failed')
    assert again.code == 0, again.out + again.err
    assert 'GONE' in again.out and 'test_p[3]' in again.out
    assert 'After the next commit' in again.out
    assert any('test_p[1]' in line and 'GONE' in line for line in again.out.splitlines()) is False
    assert 'nothing failed' in repo.cli('run', '--failed').out
    assert any('test_p[3]' in str(line['gone']) for line in gone_lines(repo))
    refused = repo.cli('run', '--since', base, '--fix')  # no quiet pass for it on the same head
    assert refused.code == 2 and 'After the next commit' in refused.err, refused.out + refused.err


def test_every_parameter_removed_is_gone_not_a_failure(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    repo.write_map(MAP)
    repo.write('a/test_a.py', PARAM_FILE)
    base = repo.commit()
    repo.write('a/broken')
    repo.commit(message='j7: change')
    assert repo.cli('run', '--since', base).code == 1
    repo.write('a/test_a.py', PARAM_FILE.replace('[1, 2, 3]', '[4]'))
    again = repo.cli('run', '--failed')
    assert again.code == 0, again.out + again.err
    assert all(f'test_p[{i}]' in str(gone_lines(repo)[-1]['gone']) for i in (1, 2, 3))
    status = json.loads(repo.cli('status', '--json').out)
    assert status['gone_tests'][0]['job'] == 'j7'
    assert 'GONE tests j7' in repo.cli('status').out


def test_missing_tests_reads_pytest_not_found_lines(tmp_path):
    log = tmp_path / 'log.txt'
    root = tmp_path / 'r'
    root.mkdir()
    log.write_text(f'ERROR: not found: {root.as_posix()}/a/test_a.py::test_p[3]\n(no match)\n')
    assert testing_once.missing_tests(log, ['a/test_a.py::test_p[3]', 'a/test_a.py::test_p[1]'], root) == \
        ['a/test_a.py::test_p[3]']
    assert testing_once.missing_tests(None, ['x'], root) == []
    log.write_text(f'ERROR: not found: {root.as_posix()}/sub/test_a.py::test_p[3]\n')
    assert testing_once.missing_tests(log, ['test_a.py::test_p[3]'], root) == []  # another folder's file


def fixed_job(repo, dirty=False, vanished=False):
    """j7 fails, a fix commit removes the cause, `run --failed` reruns: what `covered` says of the range."""
    base = project(repo)
    assert repo.cli('run', '--since', base).code == 1
    (repo.path / 'a/broken').unlink()
    if vanished:
        repo.write('a/test_a.py', TEST_FILE.replace('def test_bad', 'def test_renamed'))
    repo.commit(message='j7: fix')
    if dirty:
        repo.write('a/test_a.py', TEST_FILE + '# edited after the commit\n')
    assert repo.cli('run', '--failed').code == 0
    return repo.cli('covered', base, 'HEAD').code


def test_a_job_fixed_through_failed_counts_as_covered(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    assert fixed_job(repo) == 0


def test_a_fixed_job_rerun_on_a_dirty_tree_is_not_covered(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    assert fixed_job(repo, dirty=True) == 1


def test_a_fixed_job_whose_test_vanished_is_not_covered(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    assert fixed_job(repo, vanished=True) == 1


def test_a_job_still_failing_after_the_rerun_is_not_covered(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    base = project(repo)
    assert repo.cli('run', '--since', base).code == 1
    assert repo.cli('run', '--failed').code == 1
    assert repo.cli('covered', base, 'HEAD').code == 1


def test_a_target_run_with_no_job_never_covers_a_commit(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    base = project(repo)
    (repo.path / 'a/broken').unlink()
    repo.commit(message='j7: fix')
    assert repo.cli('run', '--target', 'a').code == 0
    assert repo.cli('covered', base, 'HEAD').code == 1


def test_a_fixed_job_whose_first_run_was_on_a_dirty_tree_is_not_covered(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    base = project(repo)
    repo.write('a/test_a.py', TEST_FILE + '# uncommitted\n')  # a tracked edit while the first run goes
    assert repo.cli('run', '--since', base).code == 1
    (repo.path / 'a/broken').unlink()
    repo.commit(message='j7: fix')
    assert repo.cli('run', '--failed').code == 0
    assert repo.cli('covered', base, 'HEAD').code == 1


def test_a_collection_error_in_the_log_reruns_the_whole_unit(tmp_path):
    log = tmp_path / 'log.txt'
    log.write_text('FAILED a/test_a.py::test_bad - assert\nERROR a/test_b.py - ImportError: no module\n')
    assert testing_once.failed_tests(log) == []
    log.write_text('FAILED a/test_a.py::test_bad - assert\nERROR: not found: x\n')
    assert testing_once.failed_tests(log) == ['a/test_a.py::test_bad']


def passed_job_with_review_fix(repo):
    """j7 passes its run, then a review fix lands as a second commit: the head the run never saw."""
    repo.write_map(MAP)
    repo.write('.gitignore', '__pycache__/\n')  # the run's bytecode must not dirty a later commit
    repo.write('a/test_a.py', TEST_FILE)
    base = repo.commit()
    repo.write('a/more.txt')
    repo.commit(message='j7: change')
    assert repo.cli('run', '--since', base).code == 0
    repo.write('a/test_a.py', TEST_FILE + '# review fix\n')
    repo.commit(message='j7: review fix')
    return base


def test_a_review_fix_after_a_passed_run_is_covered_by_one_fix_run(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    base = passed_job_with_review_fix(repo)
    assert repo.cli('covered', base, 'HEAD').code == 1
    refused = repo.cli('run', '--since', base)
    assert refused.code == 2 and 'REFUSED: j7' in refused.err
    fixed = repo.cli('run', '--since', base, '--fix')
    assert fixed.code == 0, fixed.out + fixed.err
    assert repo.cli('covered', base, 'HEAD').code == 0
    assert repo.cli('run', '--since', base, '--fix').code == 2  # same head: nothing to run
    repo.write('a/test_a.py', TEST_FILE + '# final review fix\n')
    repo.commit(message='j7: final review fix')
    assert repo.cli('covered', base, 'HEAD').code == 1
    assert repo.cli('run', '--since', base, '--fix').code == 0  # each changed head gets its run
    assert repo.cli('covered', base, 'HEAD').code == 0


def test_fix_is_refused_when_the_code_has_not_changed_or_the_run_failed(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    base = project(repo)  # j7 run fails
    assert repo.cli('run', '--since', base).code == 1
    failed = repo.cli('run', '--since', base, '--fix')
    assert failed.code == 2 and '--failed' in failed.err
    (repo.path / 'a/broken').unlink()
    repo.commit(message='j7: fix')
    assert repo.cli('run', '--failed').code == 0
    same = repo.cli('run', '--since', base, '--fix')
    assert same.code == 2  # nothing changed since the last run: nothing to select


def test_a_run_warns_when_commit_subjects_name_another_job(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    repo.write_map(MAP)
    repo.write('.gitignore', '__pycache__/\n')
    repo.write('a/test_a.py', TEST_FILE)
    base = repo.commit()
    repo.write('a/more.txt')
    repo.commit(message='j550 T1: spec job names the commit')
    out = repo.cli('run', '--since', base, '--job', 'j760')
    text = out.out + out.err
    assert 'covered will not match: 1 commit(s) name j550, not j760' in text and '--job j550' in text
    assert out.code == 0  # a warning, never a refusal
    assert testing_once.subject_warning(repo.path, 'j550', base) is None
    assert testing_once.subject_warning(repo.path, 'j760', None) is None
    assert testing_once.subject_warning(repo.path, 'j760', 'HEAD') is None  # an empty range
    repo.write('a/more.txt', 'y')
    repo.commit(message='Close (j760 review M1)')
    assert testing_once.subject_warning(repo.path, 'j760', 'HEAD~1') is None


def test_a_fix_run_whose_targets_were_all_reused_still_writes_the_line(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    base = passed_job_with_review_fix(repo)
    assert repo.cli('run', '--target', 'a').code == 0  # a plain run of the fix head, as a builder does
    reused = repo.cli('run', '--since', base, '--fix')
    assert reused.code == 0 and '1 reused' in reused.err + reused.out, reused.out + reused.err
    assert repo.cli('covered', base, 'HEAD').code == 0


def test_a_fix_run_selects_from_the_change_since_the_last_run_and_needs_since(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    base = passed_job_with_review_fix(repo)  # the range holds a/more.txt and a/test_a.py; the fix touched the test file
    fixed = repo.cli('run', '--since', base, '--fix')
    assert fixed.code == 0 and '1 changed path' in fixed.out, fixed.out + fixed.err  # not the job's whole range
    for flags in (('--target', 'a'), ('--files', 'a/test_a.py'), ('--full',)):
        refused = repo.cli('run', '--fix', '--job', 'j7', *flags)
        assert refused.code == 2 and 'REFUSED: --fix needs --since' in refused.err
