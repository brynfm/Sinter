"""One targeted run per job, then only what failed (testing_once), through the runner's command line."""
import sys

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
    assert 'only what failed' in again.out and '1 passed' not in again.err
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
