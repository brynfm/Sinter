"""What a job's record line proves: `covered` says yes only for commits whose own content ran."""
import shutil
import subprocess

import pytest

UNPROVEN = "not the job's proof"
READS = "import pathlib; raise SystemExit('bad' in ''.join(p.read_text() for p in pathlib.Path('{0}').iterdir()))"


@pytest.fixture
def job(repo, monkeypatch):
    """Targets a and b fail while a file in their folder says bad. A commit of job j7 changes both. The base."""
    monkeypatch.delenv('SINTER_JOB', raising=False)
    repo.write_map({'version': 1, 'full': {'budget_minutes': 5}, 'no_tests': ['.claude/**'], 'targets': [
        {'name': name, 'paths': [f'{name}/**'], 'command': ['{python}', '-c', READS.format(name)]} for name in 'ab']})
    write(repo, a='1', b='1')
    base = repo.commit()
    write(repo, a='2', b='2')
    repo.commit(message='j7: both')
    return base


def write(repo, **texts):
    for name, text in texts.items():
        repo.write(f'{name}/{name}.txt', text)


def run(repo, *words):
    return repo.cli('run', *words, '--job', 'j7')


def remap(repo, **changes):
    """The map with its top keys changed, committed. The commit."""
    import json
    path = repo.path / '.claude' / 'tests.json'
    repo.write_map({**json.loads(path.read_text(encoding='utf-8')), **changes})
    return repo.commit(message='map')


def covered(repo, base):
    return repo.cli('covered', base, 'HEAD').code == 0


def meanwhile(monkeypatch, act):
    """`act` runs once the units ended, before the run looks at the tree again."""
    import testing_lanes
    run_units = testing_lanes.run_units

    def then_act(*args, **kwargs):
        ran = run_units(*args, **kwargs)
        act()
        return ran

    monkeypatch.setattr(testing_lanes, 'run_units', then_act)


def test_a_commit_landing_while_the_tests_run_is_not_proven(repo, job, monkeypatch):
    def land():
        write(repo, b='bad')
        repo.commit(message='j7: more')

    with monkeypatch.context() as patched:
        meanwhile(patched, land)
        first = run(repo, '--since', job)
    assert first.code == 0 and UNPROVEN in first.out and not covered(repo, job)
    assert run(repo, '--since', job, '--fix').code == 1  # the same head: still its run to come
    write(repo, b='3')
    repo.commit(message='j7: fixed')
    assert run(repo, '--failed').code == 0 and covered(repo, job)


def test_a_commit_landing_while_the_run_selects_is_not_proven(repo, job, monkeypatch):
    import testing
    changed_paths = testing.changed_paths

    def then_land(*args):
        found = changed_paths(*args)
        write(repo, b='bad')
        repo.commit(message='j7: more')
        return found

    write(repo, a='3')
    base = repo.git('rev-parse', 'HEAD').strip()
    repo.commit(message='j7: a')
    with monkeypatch.context() as patched:
        patched.setattr(testing, 'changed_paths', then_land)
        assert run(repo, '--since', base).code == 0
    assert not covered(repo, base)


def test_a_base_that_moves_while_the_tests_run_stays_the_one_selected_from(repo, job, monkeypatch):
    write(repo, a='3')
    repo.commit(message='j7: a')
    repo.git('tag', 'start', 'HEAD~1')
    meanwhile(monkeypatch, lambda: repo.git('tag', '-f', 'start', job))
    assert run(repo, '--since', 'start').code == 0
    assert covered(repo, 'HEAD~1') and not covered(repo, job)


@pytest.mark.parametrize('path, proven', [('.claude/note.txt', True), ('elsewhere/x.txt', False)])
def test_a_commit_no_target_reads_landing_meanwhile(repo, job, monkeypatch, path, proven):
    def land():
        repo.write(path, 'x')
        repo.commit(message='j7: more')

    meanwhile(monkeypatch, land)
    assert run(repo, '--since', job).code == 0 and covered(repo, job) is proven  # False: it has no target


def test_an_edit_made_while_the_tests_run_is_no_proof(repo, job, monkeypatch):
    meanwhile(monkeypatch, lambda: write(repo, b='3'))
    assert run(repo, '--since', job).code == 0 and not covered(repo, job)


def test_a_base_that_left_the_history_while_the_tests_ran_is_no_proof(repo, job, monkeypatch):
    write(repo, b='bad')
    repo.commit(message='j7: b')
    write(repo, a='3')
    repo.commit(message='j7: a')

    def squash():
        repo.git('reset', '-q', '--soft', job)
        repo.git('commit', '-q', '-m', 'j7: squashed')

    with monkeypatch.context() as patched:
        meanwhile(patched, squash)
        assert run(repo, '--since', 'HEAD~1').code == 0 and not covered(repo, job)  # b never ran
    assert run(repo, '--since', job, '--fix').code == 1


@pytest.mark.parametrize('path, proven', [('b/helper.txt', False), ('.claude/note.txt', True)])
def test_an_untracked_file_a_target_reads_is_no_proof(repo, job, path, proven):
    repo.write(path, 'x')
    ran = run(repo, '--since', job)
    assert ran.code == 0 and covered(repo, job) is proven, ran.out
    repo.git('add', path)
    repo.git('commit', '-q', '-m', 'j7: add it')
    run(repo, '--since', job, '--fix')
    assert covered(repo, job)


def test_a_rerun_whose_base_left_the_history_is_no_proof(repo, job):
    write(repo, a='bad')
    repo.commit(message='j7: broken')
    assert run(repo, '--since', 'HEAD~1').code == 1
    write(repo, a='3')
    repo.git('reset', '-q', '--soft', job)
    repo.git('commit', '-qam', 'j7: squashed')
    again = run(repo, '--failed')
    assert again.code == 0 and "not in HEAD's history" in again.out and not covered(repo, job)


def test_a_first_run_on_edits_never_becomes_proof_by_reruns(repo, job):
    write(repo, a='bad', b='bad')
    repo.commit(message='j7: broken')
    write(repo, b='3')  # never committed
    assert run(repo, '--since', job).code == 1
    write(repo, b='bad')
    assert run(repo, '--failed').code == 1
    write(repo, a='3')
    repo.commit(message='j7: a fixed')
    assert run(repo, '--failed').code == 0 and not covered(repo, job)
    assert run(repo, '--since', job, '--fix').code == 1  # b runs on the commits, and fails


def test_a_rerun_beside_an_untracked_file_is_no_proof(repo, job):
    write(repo, a='bad')
    repo.commit(message='j7: broken')
    assert run(repo, '--since', job).code == 1
    write(repo, a='3')
    repo.commit(message='j7: fixed')
    repo.write('a/helper.txt', 'x')
    again = run(repo, '--failed')
    assert again.code == 0 and UNPROVEN in again.out and not covered(repo, job)


@pytest.mark.parametrize('committed', [True, False])
def test_a_rerun_beside_a_path_without_a_target_is_no_proof(repo, job, committed):
    write(repo, a='bad')
    repo.commit(message='j7: broken')
    assert run(repo, '--since', job).code == 1
    write(repo, a='3')
    repo.commit(message='j7: fixed')
    repo.write('elsewhere/x.txt', 'x')
    if committed:
        repo.commit(message='j7: more')
    again = run(repo, '--failed')
    assert again.code == 0 and UNPROVEN in again.out and not covered(repo, job)


def test_reused_passes_beside_an_untracked_file_say_they_prove_nothing(repo, job):
    assert run(repo, '--since', job).code == 0 and covered(repo, job)
    repo.commit(message='j7: empty')
    repo.write('.claude/x.txt', 'x')
    repo.write('elsewhere/x.txt', 'x')
    assert UNPROVEN in run(repo, '--since', job, '--fix').out and not covered(repo, job)


@pytest.mark.parametrize('reads, proven', [('b/**', True), ('vendor/**', False), ('**/*.txt', False)])
def test_a_submodule_without_a_checkout_is_no_proof_when_a_target_may_read_it(repo, job, reads, proven):
    remap(repo, targets=[{'name': 'a', 'paths': ['a/**'], 'inputs': [reads],
                          'command': ['{python}', '-c', READS.format('a')]}])
    head = repo.git('rev-parse', 'HEAD').strip()
    repo.git('update-index', '--add', '--cacheinfo', f'160000,{head},vendor')
    (repo.path / 'vendor').mkdir()
    repo.git('commit', '-q', '-m', 'vendor')
    base = repo.git('rev-parse', 'HEAD').strip()
    write(repo, a='3')
    repo.commit(message='j7: a')
    assert run(repo, '--since', base).code == 0 and covered(repo, base) is proven


@pytest.mark.parametrize('pattern, reads', [('vendor/lib/**', True), ('**/x.py', True), ('v*/l?b', True), ('*/*/*.c', True),
                                            ('*.toml', False), ('vendor/*.txt', False), ('vendor', False), ('a/**', False)])
def test_which_patterns_may_read_a_submodule(pattern, reads):
    import testing
    assert testing._may_read((pattern,), 'vendor/lib/') is reads


def test_a_full_command_may_read_what_a_sparse_checkout_leaves_out(repo, job):
    command = ['{python}', '-c', READS.format('a')]
    base = remap(repo, full={'budget_minutes': 5, 'command': command, 'covers': 'all'}, full_on=['cfg'])
    repo.write('cfg', '1')
    write(repo, c='bad')  # no target reads c
    repo.commit(message='j7: c')
    repo.git('update-index', '--skip-worktree', 'c/c.txt')
    (repo.path / 'c' / 'c.txt').unlink()
    assert run(repo, '--since', base).code == 0 and not covered(repo, base)
    repo.git('update-index', '--no-skip-worktree', 'c/c.txt')
    repo.git('checkout', '-q', '--', 'c')
    assert 'REUSED' not in run(repo, '--since', base, '--fix').out  # the pass never saw c


def test_a_pass_that_missed_a_submodule_is_not_reused_once_it_is_there(repo, job):
    head = repo.git('rev-parse', 'HEAD').strip()
    module = repo.path.parent / 'module'
    script = "import pathlib; raise SystemExit(pathlib.Path('vendor/v.txt').exists())"
    remap(repo, targets=[{'name': 'a', 'paths': ['a/**'], 'inputs': ['vendor/**'], 'command': ['{python}', '-c', script]}],
          no_tests=['.claude/**', 'b/**', 'vendor'])
    repo.git('update-index', '--add', '--cacheinfo', f'160000,{head},vendor')
    (repo.path / 'vendor').mkdir()
    repo.git('commit', '-q', '-m', 'vendor')
    base = repo.git('rev-parse', 'HEAD').strip()
    write(repo, a='3')
    repo.commit(message='j7: a')
    assert run(repo, '--since', base).code == 0 and not covered(repo, base)
    repo.git('clone', '-q', '-n', '.', str(module))
    subprocess.run(['git', '-C', str(module), 'checkout', '-q', head], check=True)
    shutil.rmtree(repo.path / 'vendor')
    shutil.copytree(module, repo.path / 'vendor')
    (repo.path / '.git' / 'info' / 'exclude').write_text('v.txt\n')
    (repo.path / 'vendor' / '.git' / 'info' / 'exclude').write_text('v.txt\n')
    (repo.path / 'vendor' / 'v.txt').write_text('x')
    assert run(repo, '--since', base, '--fix').code == 1 and not covered(repo, base)


@pytest.mark.parametrize('first_fails', [False, True])
def test_a_map_corrected_after_the_run_asks_the_range_again(repo, job, first_fails):
    def targets(a_inputs):
        both = "import pathlib; raise SystemExit('bad' in pathlib.Path('b/b.txt').read_text())"
        return [{'name': 'a', 'paths': ['a/**'], 'inputs': a_inputs, 'command': ['{python}', '-c', both]},
                {'name': 'b', 'paths': ['b/**'], 'command': ['{python}', '-c', '']},
                {'name': 'c', 'paths': ['c/**'], 'inputs': ['.claude/**'],
                 'command': ['{python}', '-c', READS.format('c')]}]

    write(repo, c='1')
    base = remap(repo, targets=targets([]), no_tests=[])
    write(repo, b='bad', c='bad' if first_fails else '2')
    repo.commit(message='j7: b')
    assert run(repo, '--since', base).code == int(first_fails)
    write(repo, c='3')
    remap(repo, targets=targets(['b/**']))
    repo.git('commit', '-q', '--amend', '-m', 'j7: a reads b')
    if first_fails:
        again = run(repo, '--failed')
        assert again.code == 1 and 'a (the map changed for it)' in again.out and not covered(repo, base)
    else:
        assert run(repo, '--since', base, '--fix').code == 1 and not covered(repo, base)


def test_a_map_that_changes_while_the_run_waits_is_no_proof(repo, job, monkeypatch):
    def land():
        remap(repo, no_tests=['.claude/**', 'c/**'])

    meanwhile(monkeypatch, land)
    ran = run(repo, '--since', job)
    assert ran.code == 0 and 'test map changed' in ran.out and not covered(repo, job)


@pytest.mark.parametrize('fails_first', [False, True])
def test_a_path_without_a_target_beside_a_full_on_path_is_no_proof(repo, job, fails_first):
    base = remap(repo, full_on=['cfg'])
    repo.write('cfg', '1')
    repo.write('elsewhere/x.txt', 'x')
    write(repo, a='bad' if fails_first else '3')
    repo.commit(message='j7: x')
    ran = run(repo, '--since', base)
    if fails_first:
        write(repo, a='3')
        repo.commit(message='j7: fixed')
        ran = run(repo, '--failed')
    assert ran.code == 0 and 'elsewhere/x.txt' in ran.out and not covered(repo, base)


def test_a_fix_with_a_path_only_the_full_command_reads_is_no_proof(repo, job):
    base = remap(repo, full={'budget_minutes': 5, 'command': ['{python}', '-c', ''], 'covers': 'all'}, full_on=['cfg'])
    write(repo, a='bad')
    repo.commit(message='j7: broken')
    assert run(repo, '--since', base).code == 1
    write(repo, a='3')
    repo.write('cfg', '1')
    repo.write('elsewhere/x.txt', 'x')
    repo.commit(message='j7: fixed')
    assert 'elsewhere/x.txt' in run(repo, '--failed').out and not covered(repo, base)


def test_a_nested_repository_is_named_and_the_fix_run_waits_until_it_is_gone(repo, job):
    subprocess.run(['git', 'init', '-q', str(repo.path / 'ref')], check=True)
    (repo.path / 'ref' / 'x').write_text('x')
    subprocess.run(['git', '-C', str(repo.path / 'ref'), 'add', 'x'], check=True)
    subprocess.run(['git', '-C', str(repo.path / 'ref'), '-c', 'user.name=t', '-c', 'user.email=t@t',
                    'commit', '-qm', 'x'], check=True)
    assert 'nested repository' in run(repo, '--since', job).out
    refused = run(repo, '--since', job, '--fix')
    assert refused.code == 2 and 'nested repository' in refused.err
    (repo.path / 'ref').rename(repo.path.parent / 'ref')
    assert run(repo, '--since', job, '--fix', '--fresh').code == 2
    assert run(repo, '--since', job, '--fix').code == 0 and covered(repo, job)


def test_a_wider_run_that_reuses_every_pass_becomes_the_proof(repo, job):
    write(repo, a='3')
    repo.commit(message='j7: a')
    assert run(repo, '--since', 'HEAD~1').code == 0
    refused = run(repo, '--since', job)  # b has no pass yet
    assert refused.code == 2 and '--fix' in refused.err
    assert repo.cli('run', '--since', job, '--job', 'none').code == 0
    assert run(repo, '--since', job).code == 0 and covered(repo, job)


def test_a_rerun_says_so_when_another_target_never_started(repo, job):
    missing = {'name': 'c', 'paths': ['a/**'], 'command': ['no-such-program-here']}
    targets = [{'name': 'a', 'paths': ['a/**'], 'command': ['{python}', '-c', READS.format('a')]}, missing]
    base = remap(repo, targets=targets, no_tests=['.claude/**', 'b/**'])
    write(repo, a='bad')
    repo.commit(message='j7: broken')
    run(repo, '--since', base)
    write(repo, a='3')
    repo.commit(message='j7: fixed')
    again = run(repo, '--failed')
    assert again.code == 0 and 'did not run' in again.out and not covered(repo, base)


def test_a_part_of_the_range_leaves_the_job_its_run_on_the_same_head(repo, job):
    write(repo, a='3')
    repo.commit(message='j7: a')
    assert run(repo, '--since', 'HEAD~1').code == 0 and not covered(repo, job)
    assert run(repo, '--since', job, '--fix').code == 0 and covered(repo, job)
    assert run(repo, '--since', job, '--fix').code == 2  # proven: nothing to run


def test_covered_reads_head_in_the_worktree_it_is_asked_in(repo, job):
    assert run(repo, '--since', job).code == 0
    tree = repo.path.parent / 'tree'
    repo.git('worktree', 'add', '-q', '-b', 'j8', str(tree))
    (tree / 'b' / 'b.txt').write_text('bad')
    subprocess.run(['git', '-C', str(tree), 'commit', '-qam', 'j8: b'], check=True)
    assert covered(repo, job)
    assert repo.cli('covered', job, 'HEAD', cwd=tree).code == 1


def test_a_changed_path_without_a_target_is_no_proof(repo, job):
    repo.write('elsewhere/x.txt', 'x')
    repo.commit(message='j7: unread')
    ran = run(repo, '--since', job)
    assert ran.code == 2 and 'NOT COVERED' in ran.out and not covered(repo, job)
