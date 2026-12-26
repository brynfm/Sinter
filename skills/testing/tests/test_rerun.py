"""`run --failed` also runs what the fix newly touches (testing_rerun), so its line proves the fixed job."""
import json
import os
import sys
from pathlib import Path

import pytest

import testing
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


def test_targets_a_stopped_run_never_reached_keep_the_job_unproven_until_they_ran(repo):
    """Fault: two targets hit their time limit, the third never ran; both pass on the rerun and the job counts as
    proven, the third's failure unseen."""
    slow = "import pathlib, time; time.sleep(60 if pathlib.Path('slow').exists() else 0)"
    repo.write_map({'version': 1, 'full': {'budget_minutes': 5}, 'no_tests': ['.claude/**', 'slow'], 'targets': [
        *({'name': name, 'paths': [f'{name}/**'], 'command': ['{python}', '-c', slow], 'timeout_seconds': 3}
          for name in 'ab'),
        {'name': 'c', 'paths': ['c/**'], 'command': ['{python}', '-c', READS.format('c')]}]})
    write(repo, a='1', b='1', c='1')
    base = repo.commit()
    write(repo, a='2', b='2', c='bad')
    repo.commit(message='j7: all three')
    repo.write('.git/info/exclude', 'slow')
    repo.write('slow')
    stopped = run(repo, '--since', base)
    assert stopped.code == 1 and '1 target(s) never ran (c)' in stopped.out + stopped.err, stopped.out + stopped.err
    (repo.path / 'slow').unlink()
    assert run(repo, '--failed').code == 0 and not covered(repo, base)
    rest = run(repo, '--since', base, '--fix')
    assert rest.code == 1 and 'c' in rest.out and not covered(repo, base), rest.out + rest.err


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
    lines = [json.loads(line) for line in (testing.record_dir(repo.path, os.environ) / 'runs.jsonl').open()]
    assert {line['job'] for line in lines if line['kind'] == 'run'} == {'j7'}  # `where` finds a job's repeats by it


def test_a_rerun_on_an_uncommitted_fix_adds_nothing_and_the_fix_run_finds_the_break(repo, groups):
    write(repo, a='3', b='bad')
    assert added(repo) == (0, [], ['a'])
    repo.commit(message='j7: fix a, more in b')
    assert not covered(repo, groups) and run(repo, '--since', groups, '--fix').code == 1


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


def test_a_log_a_stopped_process_still_holds_never_costs_the_result(repo, groups, monkeypatch):
    """j829: Windows refused to delete the temp log, the traceback came before the job's line was written."""
    write(repo, a='3')
    repo.commit(message='j7: fix a')
    real, held = testing_rerun._rerun, []

    def rerun(config, root, failed, last, report, work, turn, hooks):
        held.append(open(work / 'logs' / 'held.log', 'w'))  # Windows: its folder cannot be deleted now
        return real(config, root, failed, last, report, work, turn, hooks)
    monkeypatch.setattr(testing_rerun, '_rerun', rerun)
    done = run(repo, '--failed')
    held[0].close()
    assert done.code == 0 and covered(repo, groups), done.out + done.err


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


def shared_core(repo, **more):
    """core.py is read by test_one, which fails from 2 on, and test_two, from 9 on; other.py by test_three. The base."""
    more |= {'version': 1, 'full': {'budget_minutes': 5}, 'no_tests': ['.claude/**', '*.md']}
    repo.write_map({**more, 'targets': [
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
    return base


def test_a_fix_in_risky_code_runs_every_test_that_reads_it(repo):
    """Fault: the fix breaks a test that passed before it and reads the same file; the job counts as proven."""
    base = shared_core(repo, risky=['core.py'])
    repo.write('tests/test_one.py', 'import core\ndef test_one():\n    assert core.VALUE == 10\n')
    repo.write('core.py', 'VALUE = 10\n')
    repo.commit(message='j7: fix core')
    again = run(repo, '--failed')
    assert again.code == 1 and 'test_two' in again.out and 'test_three' not in again.out, again.out
    assert not covered(repo, base)


def test_a_fix_in_risky_code_runs_its_other_targets_beside_one_that_reruns_whole(repo):
    """Fault: target a runs whole again, so the shared file counts as read and target b, which the fix breaks, does not
    run."""
    says = "import pathlib; raise SystemExit('{0}' in pathlib.Path('core.txt').read_text())"
    repo.write_map({'version': 1, 'full': {'budget_minutes': 5}, 'no_tests': ['.claude/**'], 'risky': ['core.txt'],
                    'targets': [{'name': name, 'paths': ['core.txt'], 'command': ['{python}', '-c', says.format(name)]}
                                for name in 'ab']})
    repo.write('core.txt', '1')
    base = repo.commit()
    repo.write('core.txt', 'a')
    repo.commit(message='j7: core')
    assert run(repo, '--since', base).code == 1
    repo.write('core.txt', 'b')
    repo.commit(message='j7: fix core')
    assert added(repo) == (1, ['b'], ['a', 'b']) and not covered(repo, base)


def test_a_file_git_is_told_not_to_check_edited_during_the_run_is_no_proof(repo):
    """Fault: git status is silent about it, and the job counts as proven on content no commit holds."""
    edits = "import pathlib; pathlib.Path('core.txt').write_text('edited while it runs')"
    repo.write_map({'version': 1, 'full': {'budget_minutes': 5}, 'no_tests': ['.claude/**', '*.md'], 'targets': [
        {'name': 'a', 'paths': ['*.txt'], 'command': ['{python}', '-c', edits]}]})
    repo.write('core.txt', '1')
    repo.write('NOTES.md')
    base = repo.commit()
    repo.write('core.txt', 'edited while it runs')
    repo.commit(message='j7: core')
    repo.git('update-index', '--assume-unchanged', 'core.txt', 'NOTES.md')
    repo.write('NOTES.md', 'mine')  # no test reads it
    assert run(repo, '--since', base).code == 0 and covered(repo, base)
    repo.git('update-index', '--no-assume-unchanged', 'core.txt')
    repo.write('core.txt', '2')
    repo.commit(message='j7: core again')
    repo.git('update-index', '--assume-unchanged', 'core.txt')
    assert run(repo, '--since', base, '--fix').code == 0 and not covered(repo, base)


def test_an_ordinary_fix_adds_only_the_always_targets(repo):
    """The other reader of the fixed file passed in the first run and does not run again."""
    base = shared_core(repo)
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


def test_a_run_counts_for_every_job_it_asked_and_never_over_an_open_failure(repo, groups):
    """Fault: j8's commit asks for a run of its own though j7's just passed it; or j7's pass hides what j8 failed."""
    write(repo, a='3')
    repo.commit(message='j7: fix a')
    assert run(repo, '--failed').code == 0
    write(repo, b='bad')
    start = repo.git('rev-parse', 'HEAD')
    repo.commit(message='j8: only b')
    assert repo.cli('run', '--since', start, '--job', 'j8').code == 1
    write(repo, b='5')
    repo.commit(message='j9: b again')
    assert repo.cli('run', '--since', start, '--job', 'j9').code == 0
    assert not covered(repo, start)  # j8's failure stands until j8's own rerun
    assert repo.cli('run', '--failed', '--job', 'j8').code == 0 and covered(repo, start)
    write(repo, b='6')
    end = repo.commit(message='j10: b once more')
    assert repo.cli('run', '--since', start, '--job', 'j9', '--fix').code == 0
    assert repo.cli('covered', f'{end}~1', end).code == 0
    ran = len(run_lines(repo))
    assert repo.cli('run', '--since', f'{end}~1', '--job', 'j10').code == 0 and len(run_lines(repo)) == ran  # reused
    repo.write('b/new.txt', 'bad')  # no commit holds it: the runs above never read it
    assert repo.cli('run', '--since', f'{end}~1', '--job', 'j11').code == 1


def run_lines(repo):
    lines = [json.loads(line) for line in (testing.record_dir(repo.path, os.environ) / 'runs.jsonl').open()]
    return [line for line in lines if line['kind'] == 'run']


def test_a_rerun_never_speaks_for_a_commit_another_job_put_in_between(repo, groups):
    """Fault: the rerun leaves j8's commit to j8's run, and its line covers that commit all the same."""
    write(repo, b='bad')
    end = repo.commit(message='j8: breaks b')
    write(repo, a='3')
    repo.commit(message='j7: fix a')
    assert added(repo) == (0, ['scan'], ['a', 'scan'])
    assert not covered(repo, groups) and repo.cli('covered', end, 'HEAD').code == 0


def test_a_rerun_without_another_jobs_commit_the_run_had_speaks_for_its_own_job_only(repo, groups):
    """Fault: j9's commit, asked beside j8's, counts as asked on the tree the rerun ran without j8's."""
    write(repo, b='3')
    repo.commit(message='j8: makes room in b')
    repo.write('b/more.txt', 'fine')
    kept = repo.commit(message='j9: needs that room')
    assert run(repo, '--since', groups, '--fresh').code == 2  # its failure is open: --failed
    assert repo.cli('run', '--since', groups, '--job', 'j5').code == 1  # a: bad
    repo.git('reset', '-q', '--hard', 'HEAD~2')
    repo.git('cherry-pick', kept)
    write(repo, a='3')
    repo.commit(message='j5: fix a')
    assert repo.cli('run', '--failed', '--job', 'j5').code == 0
    assert repo.cli('covered', 'HEAD~2', 'HEAD').code == 1


def test_a_commit_of_two_jobs_is_covered_by_either_ones_run_while_neither_failed_on_it(repo, groups):
    """Fault: no run of j7 or j8 ever counts for `j7, j8: ...`; or j7's pass hides what j8 failed on it."""
    write(repo, a='3')
    repo.commit(message='j7: fix a')
    assert run(repo, '--failed').code == 0
    base = repo.git('rev-parse', 'HEAD')
    write(repo, b='4')
    repo.commit(message='j7, j8: b')
    path = testing.record_dir(repo.path, os.environ) / 'runs.jsonl'
    before = path.read_text()
    assert repo.cli('run', '--since', base, '--job', 'j8').code == 0
    old = [{**json.loads(line), 'any_job': False} for line in path.read_text().splitlines()]  # speaks for j8 alone
    path.write_text(''.join(json.dumps(line) + '\n' for line in old))
    assert covered(repo, base)
    failed = {**old[-1], 'job': 'j7', 'failed': {'b': []}, 'clean': False}
    path.write_text(before + ''.join(json.dumps(line) + '\n' for line in (old[-1], failed)))
    assert not covered(repo, base)


@pytest.mark.parametrize('subject', ['b without a job', 'j8: b (j12)', 'j8: b'])
def test_another_jobs_pass_never_covers_a_commit_a_run_failed_on_or_never_saw_alone(repo, subject):
    """Fault: j9's fix on top passes, and the broken commit below, landed without it, counts as tested."""
    repo.write_map({'version': 1, 'full': {'budget_minutes': 5}, 'no_tests': ['.claude/**'], 'targets': [
        {'name': 'b', 'paths': ['b/**'], 'command': ['{python}', '-c', READS.format('b')]}]})
    write(repo, b='1')
    base = repo.commit()
    write(repo, b='bad')
    broken = repo.commit(message=subject)
    write(repo, b='3')
    repo.commit(message='j9: b fixed')
    assert repo.cli('run', '--since', base, '--job', 'j9').code == 0
    assert covered(repo, base) and repo.cli('covered', base, broken).code == 1
    repo.git('checkout', '-q', '--detach', broken)
    assert repo.cli('run', '--since', base, '--job', 'j8').code == 1
    repo.git('checkout', '-q', '-')
    assert not covered(repo, base)  # j8's failure is open now


def test_another_jobs_pass_never_covers_a_commit_moved_off_the_one_it_needs(repo, groups):
    """Fault: j9's commit, tested on top of j8's, counts as tested on a base without j8's."""
    write(repo, a='3')
    repo.commit(message='j7: fix a')
    assert run(repo, '--failed').code == 0
    base = repo.git('rev-parse', 'HEAD')
    write(repo, b='4')
    room = repo.commit(message='j8: makes room in b')
    write(repo, a='4')
    needs = repo.commit(message='j9: needs that room')
    assert repo.cli('run', '--since', base, '--job', 'j8').code == 0
    assert repo.cli('covered', room, needs).code == 0  # it lies below
    repo.git('checkout', '-q', '-b', 'alone', base)
    repo.git('cherry-pick', needs)
    assert repo.cli('covered', base, 'HEAD').code == 1
    repo.git('reset', '-q', '--hard', base)
    repo.git('commit', '-q', '--allow-empty', '-m', 'j5: other work')
    repo.git('cherry-pick', room, needs)
    assert repo.cli('covered', 'HEAD~1', 'HEAD').code == 0  # it lies below as another sha


def test_a_failure_git_shows_no_patch_ids_for_stays_open_for_every_commit(repo):
    """Fault: j8 failed on the bad commit beside a text with a NUL; moved to another sha, j9's fix on top covers it."""
    repo.write_map({'version': 1, 'full': {'budget_minutes': 5}, 'no_tests': ['.claude/**', '.git*'], 'targets': [
        {'name': 'b', 'paths': ['b/**', 'c/**'], 'command': ['{python}', '-c', READS.format('b')]}]})
    repo.write('.gitattributes', '*.bin diff\n')
    write(repo, b='1')
    base = repo.commit()
    write(repo, b='bad')
    bad = repo.commit(message='no job here')
    repo.write_bytes('c/x.bin', b'x\ny\0z\n')
    repo.commit(message='j8: c')
    assert repo.cli('run', '--since', base, '--job', 'j8').code == 1
    repo.git('checkout', '-q', '-b', 'other', base)
    repo.git('commit', '-q', '--allow-empty', '-m', 'j9: start')
    repo.git('cherry-pick', bad)
    write(repo, b='3')
    repo.commit(message='j9: b fixed')
    assert repo.cli('run', '--since', base, '--job', 'j9').code == 0
    assert not covered(repo, base)


@pytest.mark.parametrize('kind', ['context', 'nul', 'submodule'])
def test_two_patches_the_machines_settings_show_alike_are_two(repo, kind):
    """Fault: the diff of another change reads as this one's: no context lines, text after a NUL, a hidden pointer."""
    repo.write_map({'version': 1, 'full': {'budget_minutes': 5}, 'no_tests': ['.claude/**', '.git*'], 'targets': [
        {'name': 'a', 'paths': ['a/**', 'sub'], 'command': ['{python}', '-c', '0']}]})
    rows = b'a\nb\nc\nd\ne\nf\ng\nh\n'
    before, one, two = {'context': (rows, b'X\n' + rows, rows + b'X\n'), 'submodule': (b'x\n', b'z\n', b'z\n'),
                        'nul': (b'x\n', b'x\ny\0good\n', b'x\ny\0other\n')}[kind]
    repo.write_bytes('a/f.bin', before)
    repo.write('.gitattributes', '*.bin diff\n')
    repo.write('.gitmodules', '[submodule "sub"]\n\tpath = sub\n\turl = ./x\n\tignore = all\n')
    first = repo.commit()
    if kind == 'submodule':
        repo.git('update-index', '--add', '--cacheinfo', '160000', first, 'sub')
        repo.git('commit', '-q', '-m', 'the pointer')
    if kind == 'context':
        repo.git('config', 'diff.context', '0')
    base = repo.git('rev-parse', 'HEAD')
    repo.write_bytes('a/f.bin', one)
    repo.commit(message='j7: one')  # no folder for the pointer: it goes, unseen in a diff that hides it
    assert run(repo, '--since', base).code == 0 and covered(repo, base)
    repo.git('checkout', '-q', '-b', 'other', base)
    repo.write_bytes('a/f.bin', two)
    repo.git('add', 'a/f.bin')
    if kind == 'submodule':
        repo.git('update-index', '--add', '--cacheinfo', '160000', base, 'sub')
    repo.git('commit', '-q', '--date=2020-01-01T00:00:00', '-m', 'j8: two')  # a run before it was written never counts
    assert not covered(repo, base)


@pytest.mark.parametrize('change, took, asked, ran', [
    ({'timeout_seconds': 900}, None, False, False), ({'timeout_seconds': 200}, None, True, False),
    ({'timeout_seconds': 200}, 250, True, True), ({'paths': ['b/**', '.claude/**']}, None, True, True),
    ({'command': ['{python}', '-c', READS.format('b') + '  # 2']}, None, True, True),
], ids=['raised', 'lowered', 'lowered-below-the-pass', 'paths', 'command'])
def test_after_a_map_change_a_rerun_asks_again_what_the_map_judges_otherwise(repo, groups, change, took, asked, ran):
    """Fault: a pass under the old entry stands for the new one; or every target runs again for one entry."""
    record = testing.record_dir(repo.path, os.environ) / 'runs.jsonl'
    rows = [json.loads(row) for row in record.open()]
    record.write_text(''.join(json.dumps(row | ({'seconds': took} if took and row.get('target') == 'b' else {})) + '\n'
                              for row in rows))
    entries = json.loads((repo.path / '.claude/tests.json').read_text())
    entries['targets'][1].update(change)
    repo.write_map(entries)
    write(repo, a='3')
    repo.commit(message='j7: fix a, the entry of b')
    code, more, names = added(repo)
    assert (code, 'b' in more, 'b' in names) == (0, asked, ran) and covered(repo, groups)


def test_a_map_changed_for_every_target_or_leaving_a_path_untested_is_no_proof(repo, groups):
    entries = json.loads((repo.path / '.claude/tests.json').read_text())
    for change in ({'full_on': ['lock.txt', 'other.txt']}, {'targets': entries['targets'][::2]}):
        repo.write_map({**entries, **change})
        write(repo, a='3')
        repo.commit(message='j7: fix a, the map')
        again = run(repo, '--failed')
        assert again.code == 0 and not covered(repo, groups), again.out + again.err
        repo.git('reset', '-q', '--hard', 'HEAD~1')
        repo.write('a/a.txt', 'bad')
        forget_last(repo)


def forget_last(repo):
    path = testing.record_dir(repo.path, os.environ) / 'runs.jsonl'
    rows = path.read_bytes().splitlines(keepends=True)
    last = max(i for i, row in enumerate(rows) if json.loads(row).get('kind') == 'job-run')
    path.write_bytes(b''.join(rows[:last]))
