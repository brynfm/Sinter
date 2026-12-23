"""`run --failed` also runs what the fix newly touches (testing_rerun), so its line proves the fixed job."""
import json
import os
import sys
from pathlib import Path

import pytest

import testing_covered
import testing_rerun

READS = "import pathlib; raise SystemExit('bad' in ''.join(p.read_text() for p in pathlib.Path('{0}').iterdir()))"
PYTEST = [sys.executable, '-m', 'pytest', 'tests', '-q', '-p', 'no:cacheprovider']
SCAN = {'name': 'scan', 'paths': ['**'], 'always': True, 'command': [
    sys.executable, '-c', "import pathlib; raise SystemExit('forbidden' in pathlib.Path('NOTES.md').read_text())"]}


def write(repo, **texts):
    for name, text in texts.items():
        repo.write(f'{name}/{name}.txt', text)


def run(repo, *words):
    return repo.cli('run', *words, '--job', 'j7')


def added(repo):
    done = run(repo, '--failed', '--json')
    found = json.loads(done.out)
    return done.code, found.get('added', []), [r['name'] for r in found['results']]


@pytest.fixture
def groups(repo):
    """Targets a and b fail while a file of theirs says bad, `scan` runs on any change. j7's run failed a. The base."""
    repo.write_map({'version': 1, 'full': {'budget_minutes': 5}, 'no_tests': ['.claude/**', '*.md'],
                    'full_on': ['lock.txt'], 'targets': [
                        *({'name': name, 'paths': [f'{name}/**'], 'command': ['{python}', '-c', READS.format(name)]}
                          for name in 'ab'), SCAN]})
    write(repo, a='1', b='1')
    repo.write('NOTES.md')
    repo.write('lock.txt')
    base = repo.commit()
    write(repo, a='bad', b='2')
    repo.commit(message='j7: both')
    assert run(repo, '--since', base).code == 1
    return base


def covered(repo, base):
    return repo.cli('covered', base, 'HEAD').code == 0


def test_a_fix_that_breaks_another_target_fails_the_rerun_until_that_is_fixed_too(repo, groups):
    write(repo, a='3', b='bad')
    repo.commit(message='j7: fix a, more in b')
    again = run(repo, '--failed')
    said = 'added for the fix: b (the fix changed b/b.txt, which no failed test reads); scan (runs on any change)'
    assert again.code == 1 and said in again.out, again.out + again.err
    assert not covered(repo, groups)
    write(repo, b='4')
    repo.commit(message='j7: fix b')
    assert added(repo) == (0, ['scan'], ['b', 'scan']) and covered(repo, groups)


def test_a_rerun_on_an_uncommitted_fix_adds_nothing_and_the_fix_run_finds_the_break(repo, groups):
    write(repo, a='3', b='bad')
    assert added(repo) == (0, [], ['a'])
    repo.commit(message='j7: fix a, more in b')
    assert not covered(repo, groups) and run(repo, '--since', groups, '--fix').code == 1


def test_a_fix_that_breaks_a_check_of_the_whole_repository_fails_the_rerun(repo, groups):
    write(repo, a='3')
    repo.write('NOTES.md', 'forbidden')
    repo.commit(message='j7: fix a, a note')
    assert added(repo) == (1, ['scan'], ['a', 'scan']) and not covered(repo, groups)


def test_a_failed_check_of_the_whole_repository_does_not_hide_what_the_fix_breaks(repo, groups):
    write(repo, a='3')
    repo.write('NOTES.md', 'forbidden')
    repo.commit(message='j7: fix a, a note')
    assert run(repo, '--failed').code == 1
    repo.write('NOTES.md')
    write(repo, b='bad')
    repo.commit(message='j7: the note back, more in b')
    assert added(repo) == (1, ['b'], ['scan', 'b']) and not covered(repo, groups)  # scan once, as the failed one


@pytest.fixture
def full_failed(repo):
    """The full command runs a; b is beside it, or in it too. j7's run changed a full_on file and broke a. The base."""
    def build(beside):
        repo.write_map({'version': 1, 'no_tests': ['.claude/**'], 'full_on': ['lock.txt'], 'full': {
            'budget_minutes': 5, 'covers': 'all', 'command': ['{python}', '-c', READS.format('a')]}, 'targets': [
                {'name': name, 'paths': [f'{name}/**'], 'command': ['{python}', '-c', READS.format(name)],
                 **({'beside': True} if beside and name == 'b' else {})} for name in 'ab']})
        write(repo, a='1', b='1')
        repo.write('lock.txt')
        base = repo.commit()
        write(repo, a='bad')
        repo.write('lock.txt', 'new')
        repo.commit(message='j7: lock and a')
        assert run(repo, '--since', base).code == 1
        return base
    return build


def test_after_a_failed_full_command_a_target_beside_it_is_added(repo, full_failed):
    base = full_failed(beside=True)
    write(repo, a='2', b='bad')
    repo.commit(message='j7: fix a, more in b')
    assert added(repo) == (1, ['b'], ['full', 'b']) and not covered(repo, base)


def test_a_full_command_that_covers_every_target_proves_any_fix(repo, full_failed):
    base = full_failed(beside=False)
    write(repo, a='2')
    repo.write('lock.txt', 'newer')
    repo.commit(message='j7: fix a and the lock')
    assert added(repo) == (0, [], ['full']) and covered(repo, base)


def test_a_fix_committed_while_the_rerun_runs_is_no_proof(repo, groups, monkeypatch):
    import testing
    run_command = testing.run_command

    def commits_first(*args, **kwargs):
        repo.commit(message='j7: fix a, more in b')
        return run_command(*args, **kwargs)

    write(repo, a='3', b='bad')
    monkeypatch.setattr(testing, 'run_command', commits_first)
    assert run(repo, '--failed').code == 0 and not covered(repo, groups)


def test_what_another_job_landed_under_a_rebase_is_not_the_fix(repo, groups):
    repo.git('checkout', '-q', '-b', 'other', groups)
    repo.write('b/other.txt', 'fine')
    repo.commit(message='j8: landed meanwhile')
    repo.git('checkout', '-q', '-')
    write(repo, a='3')
    repo.commit(message='j7: fix a')
    repo.git('rebase', '-q', 'other')
    assert added(repo) == (0, ['scan'], ['a', 'scan'])


def test_a_fix_to_a_path_that_selects_every_target_is_no_proof(repo, groups):
    write(repo, a='3')
    repo.write('lock.txt', 'new')
    repo.commit(message='j7: fix a, a new lock')
    again = run(repo, '--failed')
    assert again.code == 0 and 'selects every target' in again.out and not covered(repo, groups)


def test_the_paths_of_a_fix(repo):
    """Of an amended commit only what differs; a dropped commit's files too."""
    import testing
    write(repo, a='1', b='1', c='1')
    repo.commit()
    write(repo, a='2', b='2')
    repo.commit(message='j7: two files')
    write(repo, c='2')
    failed = repo.commit(message='j7: dropped later')
    assert testing_rerun.fix_paths(repo.path, 'j7', failed, testing) == ()
    repo.git('reset', '-q', '--hard', 'HEAD~1')
    write(repo, a='3')
    repo.git('commit', '-q', '-a', '--amend', '--no-edit')
    assert testing_rerun.fix_paths(repo.path, 'j7', failed, testing) == ('a/a.txt', 'c/c.txt')
    assert testing_rerun.fix_paths(repo.path, 'j7', '0' * 40, testing) is None


def test_an_ordinary_fix_adds_only_the_always_targets(repo):
    """core.py is read by the failed test and by another: that one passed in the first run and does not run again."""
    repo.write_map({'version': 1, 'full': {'budget_minutes': 5}, 'no_tests': ['.claude/**', '*.md'], 'targets': [
        {'name': 'unit', 'paths': ['*.py', 'tests/**'], 'command': PYTEST, 'one': [
            '{test}' if word == 'tests' else word for word in PYTEST]}, SCAN]})
    repo.write('.gitignore', '__pycache__/\n')
    repo.write('NOTES.md')
    repo.write('core.py', 'VALUE = 1\n')
    repo.write('other.py', 'VALUE = 1\n')
    repo.write('tests/conftest.py', 'import sys\nsys.path.insert(0, ".")\n')
    for name, module in (('one', 'core'), ('two', 'core'), ('three', 'other')):
        most = 2 if name == 'one' else 9
        repo.write(f'tests/test_{name}.py',
                   f'import {module}\ndef test_{name}():\n    assert {module}.VALUE < {most}\n')
    base = repo.commit()
    repo.write('core.py', 'VALUE = 2\n')
    repo.commit(message='j7: core')
    assert run(repo, '--since', base).code == 1
    repo.write('core.py', 'VALUE = 1  # fixed\n')
    repo.commit(message='j7: fix core')
    assert added(repo) == (0, ['scan'], ['unit', 'scan']) and covered(repo, base)

    repo.write('core.py', 'VALUE = 3\n')
    repo.commit(message='j7: core again')
    assert run(repo, '--since', base, '--fix').code == 1
    repo.write('core.py', 'VALUE = 1\n')
    repo.write('other.py', 'VALUE = 10\n')  # no failed test reads it: its own test runs, by file
    repo.commit(message='j7: fix core, new work')
    again = run(repo, '--failed')
    assert again.code == 1 and 'test_three' in again.out and 'test_two' not in again.out, again.out
    line = [json.loads(row) for f in Path(os.environ['SINTER_TESTS_DIR']).rglob('runs.jsonl')
            for row in f.read_text(encoding='utf-8').splitlines()][-1]
    assert line['failed'] == {'unit': ['tests/test_three.py::test_three']}


def test_a_pause_of_the_added_targets_leaves_the_failure_standing(repo, groups, monkeypatch):
    write(repo, a='3')
    repo.commit(message='j7: fix a')
    with monkeypatch.context() as patched:
        patched.setattr(testing_rerun, '_take_turn', lambda *_: ('PAUSED: held', 'test turn held'))
        assert run(repo, '--failed').code == 75
    assert not covered(repo, groups)
    assert added(repo) == (0, ['scan'], ['a', 'scan']) and covered(repo, groups)


def test_covered_asks_for_a_run_of_what_only_an_always_target_reads(repo, groups):
    head = repo.git('rev-parse', 'HEAD')
    repo.write('NOTES.md', 'more')
    repo.commit(message='j8: a note')
    assert not covered(repo, head)
    assert testing_covered.counter(repo.path)('NOTES.md')
