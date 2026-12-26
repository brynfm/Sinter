"""`testing.py behind`: a pass over what landed, in its own checkout (under tmp_path), with a fake runner: the test
'fails' wherever the checkout's state.txt says broken."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import testing_behind
import testing_covered
import testing_turn

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
TEST = 'tests/test_a.py::test_x'


def git(folder, *args):
    done = subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], cwd=folder,
                          capture_output=True, creationflags=NO_WINDOW)
    assert done.returncode == 0, done.stderr
    return done.stdout.decode().strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv(testing_behind.ENV_DIR, str(tmp_path / 'behind'))
    main = tmp_path / 'main'
    (main / 'tests').mkdir(parents=True)
    git(main, 'init', '-q', '-b', 'main')
    (main / 'tests' / 'test_a.py').write_text('def test_x():\n    pass\n')
    return main


def commit(main, state, subject):
    (main / 'state.txt').write_text(state)
    git(main, 'add', '-A')
    git(main, 'commit', '-q', '-m', subject)
    return git(main, 'rev-parse', 'HEAD')


class Fake:
    """Target 'a' passes unless state.txt says broken. With a map (.claude/tests.json) in the checkout, it answers as
    testing.py does: an unknown target, or --one on a target with no `one`, is an exit-2 error. `extra`: more results
    of the range run, each also listed in `selected`; `selected`: units the plan names beyond those."""

    def __init__(self, log, test=TEST, extra=(), selected=()):
        self.calls, self.log, self.extra, self.selected = [], log, list(extra), list(selected)
        self.green = False  # a failure that was only load: everything passes from now on
        log.write_text(f'FAILED {test} - boom\n')

    def __call__(self, tree, words):
        self.calls.append(list(words))
        good = self.green or 'broken' not in (tree / 'state.txt').read_text()
        mapped = tree / '.claude' / 'tests.json'
        targets = {t['name']: t for t in json.loads(mapped.read_text())['targets']} if mapped.is_file() else None
        if '--one' in words or '--target' in words:
            name = words[words.index('--one' if '--one' in words else '--target') + 1]
            if targets is not None and name not in targets:
                return {'exit': 2, 'error': f'{words[1]} names no such target: {name}'}
            if '--one' in words and targets is not None and 'one' not in targets[name]:
                return {'exit': 2, 'error': f'target {name} has no "one" command in the map'}
        if '--plan' in words:
            return {'exit': 0, 'full': False, 'selected': ['a', *(r['name'] for r in self.extra), *self.selected]}
        if '--one' in words:
            return {'exit': 0 if good else 1}
        results = [{'name': 'a', 'outcome': 'PASS' if good else 'FAIL', 'log': None if good else str(self.log)}]
        results += self.extra
        for flag in ('--target', '--only'):  # one target per call, as testing.py runs it
            if flag in words:
                results = [r for r in results if r['name'] == words[words.index(flag) + 1]]
        words_of = [r['outcome'] for r in results]
        code = 1 if 'FAIL' in words_of else 3 if 'CANNOT RUN' in words_of else 0
        return {'exit': code, 'results': results, 'selected': ['a', *(r['name'] for r in self.extra), *self.selected],
                'reused': []}


def run(main, tmp_path, fake, said):
    return testing_behind.behind(main, tmp_path / 'records', 'main', os.environ, fake, said.append, lambda s: None)


def start_at(tmp_path, sha):
    (tmp_path / 'records').mkdir(exist_ok=True)
    (tmp_path / 'records' / testing_behind.STATE_FILE).write_text(json.dumps({'from': sha}))


def stored_from(tmp_path):
    return json.loads((tmp_path / 'records' / testing_behind.STATE_FILE).read_text())['from']


def test_the_breaking_commit_of_three_is_named(repo, tmp_path):
    base = commit(repo, 'ok', 'base')
    commit(repo, 'ok 2', 'j7: first')
    breaking = commit(repo, 'broken', 'j8: second')
    head = commit(repo, 'broken 3', 'j9: third')
    start_at(tmp_path, base)
    said = []
    assert run(repo, tmp_path, Fake(tmp_path / 'a.log'), said) == 1
    [failure] = testing_behind.open_failures(tmp_path / 'records')
    assert failure['culprit'] == breaking and failure['job'] == 'j8' and failure['test'] == TEST, said
    assert stored_from(tmp_path) == head
    assert (tmp_path / 'behind').is_dir() and not (repo / 'behind').exists()  # its checkout: under the confined root


def test_a_green_pass_moves_from(repo, tmp_path):
    base = commit(repo, 'ok', 'base')
    head = commit(repo, 'ok 2', 'next')
    start_at(tmp_path, base)
    said = []
    assert run(repo, tmp_path, Fake(tmp_path / 'a.log'), said) == 0
    assert stored_from(tmp_path) == head and any('PASS' in line for line in said), said


def job_run(tmp_path, job, head, base, failed=None, clean=True, tree=True):
    """A passed (or failed) `job-run` line in the record folder, as testing.py writes it."""
    (tmp_path / 'records').mkdir(exist_ok=True)
    with (tmp_path / 'records' / 'runs.jsonl').open('a', encoding='utf-8') as out:
        out.write(json.dumps({'kind': 'job-run', 'job': job, 'head': head, 'time': '2026-12-17T10:00:00Z',
                              'failed': failed or {}, 'clean': clean and not failed, 'base': base,
                              'committed_tree': tree}) + '\n')


def test_a_range_whose_commits_each_had_a_passed_job_run_runs_nothing(repo, tmp_path):
    base = commit(repo, 'ok', 'base')
    commit(repo, 'broken', 'j7: first')
    head = commit(repo, 'broken 2', 'j8: second')
    job_run(tmp_path, 'j7', head, base)  # the run's head holds both commits: a landing is the run's own commits
    job_run(tmp_path, 'j8', head, base)
    start_at(tmp_path, base)
    said, fake = [], Fake(tmp_path / 'a.log')
    assert run(repo, tmp_path, fake, said) == 0
    assert fake.calls == [] and stored_from(tmp_path) == head and any('not re-run' in line for line in said), said


def test_a_rebased_landing_is_covered_by_its_branchs_passed_job_run(repo, tmp_path):
    base = commit(repo, 'ok', 'base')
    git(repo, 'checkout', '-q', '-b', 'j7')
    (repo / 'feature.txt').write_text('feature')
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'j7: feature')
    branch_head = git(repo, 'rev-parse', 'HEAD')
    git(repo, 'checkout', '-q', 'main')
    commit(repo, 'ok 2', 'j9: someone else landed first')  # no passed run of its own: not covered
    start_at(tmp_path, git(repo, 'rev-parse', 'HEAD'))
    git(repo, 'cherry-pick', branch_head)  # the landing: another sha, the same change
    landed = git(repo, 'rev-parse', 'HEAD')
    assert landed != branch_head
    job_run(tmp_path, 'j7', branch_head, base)
    said, fake = [], Fake(tmp_path / 'a.log')
    assert run(repo, tmp_path, fake, said) == 0
    assert fake.calls == [] and stored_from(tmp_path) == landed, said


def test_a_subject_with_a_note_beside_the_job_counts_for_that_job_alone(repo, tmp_path):
    from testing_records import read_records
    base = commit(repo, 'ok', 'base')
    commit(repo, 'ok 2', 'Verbs keep their check (j7 review M1)')
    commit(repo, 'ok 3', 'Front page (j7, draft)')
    other = [commit(repo, text, subject) for text, subject in (
        ('ok 4', 'Close (j70 draft)'), ('ok 5', 'As j7 did (see j7)'), ('ok 6', 'Close (j7 draft) again'),
        ('ok 7', 'j8: close (j7 review M1)'))]  # the leading job is the commit's own
    head = git(repo, 'rev-parse', 'HEAD')
    job_run(tmp_path, 'j7', head, base)
    assert testing_covered.untested(repo, base, head, read_records(tmp_path / 'records')) == other
    job_run(tmp_path, 'j8', head, base)
    assert testing_covered.untested(repo, base, head, read_records(tmp_path / 'records')) == other[:-1]


def test_a_git_that_gives_no_patch_id_still_covers_the_runs_own_commits(repo, tmp_path, monkeypatch):
    from testing_records import read_records
    monkeypatch.setattr(testing_covered, '_patch_ids', lambda *args: {})
    base = commit(repo, 'ok', 'base')
    git(repo, 'checkout', '-q', '-b', 'j7')
    ran = commit(repo, 'ok 2', 'j7: change')
    job_run(tmp_path, 'j7', ran, base)
    records = read_records(tmp_path / 'records')
    assert testing_covered.untested(repo, base, ran, records) == []
    git(repo, 'checkout', '-q', 'main')
    (repo / 'other.txt').write_text('x')
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'docs')
    start = git(repo, 'rev-parse', 'HEAD')
    git(repo, 'cherry-pick', ran)
    landed = git(repo, 'rev-parse', 'HEAD')
    assert testing_covered.untested(repo, start, landed, records) == [landed]


def test_a_listing_git_broke_off_covers_nothing(repo, tmp_path, monkeypatch):
    """Catches: names printed before git failed taken for the commits a passed run held."""
    from testing_records import read_records
    base = commit(repo, 'ok', 'base')
    ran = commit(repo, 'ok 2', 'j7: change')
    job_run(tmp_path, 'j7', ran, base)
    real = testing_covered._git

    def broken(folder, *args, **options):
        done = real(folder, *args, **options)
        return subprocess.CompletedProcess(done.args, 128, done.stdout, b'') if args[0] == 'rev-list' else done

    monkeypatch.setattr(testing_covered, '_patch_ids', lambda *args: {})
    monkeypatch.setattr(testing_covered, '_git', broken)
    assert testing_covered.untested(repo, base, ran, read_records(tmp_path / 'records')) == [ran]


def test_a_change_of_indent_is_not_the_change_the_run_held(repo, tmp_path):
    from testing_records import read_records
    base = commit(repo, 'if x:\n    a()\nb()\n', 'base')
    git(repo, 'checkout', '-q', '-b', 'j7')
    ran = commit(repo, 'if x:\n    a()\n    b()\n    c()\n', 'j7: c')
    git(repo, 'checkout', '-q', 'main')
    landed = commit(repo, 'if x:\n    a()\n    b()\nc()\n', 'j7: c')
    job_run(tmp_path, 'j7', ran, base)
    assert testing_covered.untested(repo, base, landed, read_records(tmp_path / 'records')) == [landed]


def test_a_run_that_was_not_clean_or_a_commit_made_after_it_is_not_covered(repo, tmp_path):
    base = commit(repo, 'ok', 'base')
    first = commit(repo, 'ok 2', 'j7: first')
    job_run(tmp_path, 'j7', first, base, clean=False)  # CANNOT RUN or a subset: proves nothing
    commit(repo, 'ok 3', 'j8: after its run')
    job_run(tmp_path, 'j8', first, base)  # the run's head predates the commit
    from testing_records import read_records
    missing = testing_covered.untested(repo, base, git(repo, 'rev-parse', 'HEAD'), read_records(tmp_path / 'records'))
    assert len(missing) == 2


def test_a_commit_touching_only_paths_the_map_says_need_no_test_is_covered(repo, tmp_path):
    base = commit(repo, 'ok', 'base')
    (repo / 'docs').mkdir()
    (repo / 'docs' / 'note.md').write_text('words')
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'docs only')
    docs = git(repo, 'rev-parse', 'HEAD')
    code = commit(repo, 'ok 2', 'code with no job run')
    (tmp_path / 'records').mkdir(exist_ok=True)
    counted = lambda path: not path.startswith('docs/')  # noqa: E731
    assert testing_covered.untested(repo, base, code, [], counted) == [code]
    assert testing_covered.untested(repo, base, docs, [], counted) == []
    assert testing_covered.untested(repo, base, docs, [], None) == [docs]  # an unreadable map: every commit needs a run


def test_the_covered_command_exits_by_whether_every_commit_had_a_passed_run(repo, tmp_path, monkeypatch, capsys):
    import argparse
    import testing
    base = commit(repo, 'ok', 'base')
    head = commit(repo, 'ok 2', 'j7: first')
    monkeypatch.chdir(repo)
    monkeypatch.setenv('SINTER_TESTS_DIR', str(tmp_path / 'records'))
    monkeypatch.setattr(testing, 'record_dir', lambda root, env: tmp_path / 'records')
    args = argparse.Namespace(start=base, to=head)
    assert testing_covered.command(args) == 1  # no job-run line yet
    job_run(tmp_path, 'j7', head, base)
    assert testing_covered.command(args) == 0
    assert testing_covered.command(argparse.Namespace(start='0' * 40, to=head)) == 2


def test_a_long_range_is_covered_to_its_first_commit_and_a_cut_one_is_said(repo, tmp_path, monkeypatch, capsys):
    """2026-12-23: a run of 151 commits proved only the newest 80, the others read as never run."""
    import argparse
    import testing
    before = commit(repo, 'ok', 'j7: made before the range')
    base = commit(repo, 'ok 0', 'base')
    chain = ''.join(f'commit refs/heads/main\ncommitter t <t@example.invalid> {n} +0000\ndata 5\nj7: x\n{parent}'
                    f'M 100644 inline n.txt\ndata 3\n{n}\n' for n, parent in
                    ((n, f'from {base}\n' if n == 100 else '') for n in range(100, 200)))
    done = subprocess.run(['git', 'fast-import', '--quiet'], cwd=repo, input=chain.encode(), capture_output=True,
                          creationflags=NO_WINDOW)
    assert done.returncode == 0, done.stderr
    head = git(repo, 'rev-parse', 'main')
    assert git(repo, 'rev-list', '--count', f'{base}..{head}') == '100'
    job_run(tmp_path, 'j7', head, base)
    monkeypatch.chdir(repo)
    monkeypatch.setattr(testing, 'record_dir', lambda root, env: tmp_path / 'records')
    assert testing_covered.command(argparse.Namespace(start=base, to=head)) == 0
    from testing_records import read_records
    assert testing_covered.untested(repo, git(repo, 'commit-tree', f'{before}^{{tree}}', '-m', 'empty'), before,
                                    read_records(tmp_path / 'records')) == [before]
    capsys.readouterr()
    monkeypatch.setattr(testing_covered, 'RANGE_COMMITS', 5)
    assert testing_covered.command(argparse.Namespace(start=base, to=head)) == 1
    said = capsys.readouterr().out
    assert 'cannot tell for 95 commit(s)' in said and head[:10] in said and 'no passed job run' not in said


def test_one_commit_without_a_passed_job_run_makes_behind_run_the_range(repo, tmp_path):
    base = commit(repo, 'ok', 'base')
    commit(repo, 'ok 2', 'j7: first')
    head = commit(repo, 'ok 3', 'j8: second')
    job_run(tmp_path, 'j7', head, base)
    job_run(tmp_path, 'j8', head, base, failed={'a': ['t']})  # j8's only run failed: not covered
    start_at(tmp_path, base)
    said, fake = [], Fake(tmp_path / 'a.log')
    assert run(repo, tmp_path, fake, said) == 0
    assert fake.calls and stored_from(tmp_path) == head, said


def test_a_second_pass_while_one_holds_the_lock_exits(repo, tmp_path):
    commit(repo, 'ok', 'base')
    commit(repo, 'ok 2', 'next')
    folder = tmp_path / 'records'
    folder.mkdir()
    descriptor = os.open(folder / testing_behind.LOCK_FILE, os.O_RDWR | os.O_CREAT)
    testing_turn._lock(descriptor)
    try:
        said, fake = [], Fake(tmp_path / 'a.log')
        assert run(repo, tmp_path, fake, said) == 0
        assert fake.calls == [] and 'already running' in said[0]
    finally:
        testing_turn._unlock(descriptor)
        os.close(descriptor)


def test_a_pre_existing_failure_names_no_commit_and_closes_once_green(repo, tmp_path):
    base = commit(repo, 'broken', 'base')
    commit(repo, 'broken 2', 'j7: unrelated')
    start_at(tmp_path, base)
    said, fake = [], Fake(tmp_path / 'a.log')
    assert run(repo, tmp_path, fake, said) == 1
    [failure] = testing_behind.open_failures(tmp_path / 'records')
    assert failure['culprit'] is None and 'no culprit' in testing_behind.failure_text(failure)
    commit(repo, 'ok', 'j9: fix')
    assert run(repo, tmp_path, fake, said) == 0
    assert testing_behind.open_failures(tmp_path / 'records') == []


def test_nothing_new_still_rechecks_an_open_failure_and_closes_it_when_green(repo, tmp_path):
    base = commit(repo, 'broken', 'base')
    commit(repo, 'broken 2', 'j7: unrelated')
    start_at(tmp_path, base)
    said, fake = [], Fake(tmp_path / 'a.log')
    assert run(repo, tmp_path, fake, said) == 1  # a failure that was only load: open, no culprit
    fake.green = True
    assert run(repo, tmp_path, fake, said) == 0  # no new commit: the open failure is still rerun at the tip
    assert testing_behind.open_failures(tmp_path / 'records') == []


def put_map(main, targets):
    (main / '.claude').mkdir(exist_ok=True)
    (main / '.claude' / 'tests.json').write_text(json.dumps({'version': 1, 'targets': targets}))


def test_the_callers_git_location_never_reaches_behinds_git(repo, tmp_path, monkeypatch):
    other = tmp_path / 'other'
    other.mkdir()
    git(other, 'init', '-q', '-b', 'main')
    (other / 'f.txt').write_text('x')
    git(other, 'add', '-A')
    git(other, 'commit', '-q', '-m', 'other')
    base = commit(repo, 'ok', 'base')
    head = commit(repo, 'ok 2', 'next')
    start_at(tmp_path, base)
    monkeypatch.setenv('GIT_DIR', str(other / '.git'))  # as a git hook exports it
    monkeypatch.setenv('GIT_WORK_TREE', str(other))
    said = []
    assert run(repo, tmp_path, Fake(tmp_path / 'a.log'), said) == 0, said
    monkeypatch.delenv('GIT_DIR')
    monkeypatch.delenv('GIT_WORK_TREE')
    assert git(other, 'symbolic-ref', 'HEAD') == 'refs/heads/main' and stored_from(tmp_path) == head


def test_a_behind_pass_env_never_reaches_the_tests():
    assert 'SINTER_BEHIND' not in os.environ  # who.behind would fail the record tests at every commit


def test_behinds_runs_keep_their_own_record_folder(tmp_path):
    env = testing_behind.child_env({'PATH': 'p'}, tmp_path / 'records')
    assert env['SINTER_TESTS_DIR'] == str(tmp_path / 'records' / 'behind-runs')  # unit locks never meet a builder's
    assert env['SINTER_TESTS_REUSE_FROM'] == str(tmp_path / 'records')  # its runs reuse the main folder's passes


def test_a_failure_whose_test_text_is_not_found_is_never_called_flaky(repo, tmp_path):
    inherited = 'tests/test_a.py::TestB::test_inherited'  # defined in a base class elsewhere
    base = commit(repo, 'ok', 'base')
    commit(repo, 'broken', 'j8: break')
    start_at(tmp_path, base)
    said = []
    assert run(repo, tmp_path, Fake(tmp_path / 'a.log', test=inherited), said) == 1, said
    [failure] = testing_behind.open_failures(tmp_path / 'records')
    assert failure['test'] == inherited


def test_a_range_runs_one_target_per_call_and_waits_for_a_queued_run_between_them(repo, tmp_path, monkeypatch):
    """A push's run queued for the slots gets them between two targets, not after the whole range."""
    base = commit(repo, 'ok', 'base')
    commit(repo, 'ok 2', 'second')
    said, fake = [], Fake(tmp_path / 'a.log', extra=[{'name': 'b', 'outcome': 'PASS'}])
    waiting = iter([False, True, False, False, False, False, False, False])  # a queued run appears before the 2nd call
    monkeypatch.setattr(testing_behind, '_tickets_waiting', lambda where: next(waiting, False))
    naps = []
    start_at(tmp_path, base)
    code = testing_behind.behind(repo, tmp_path / 'records', 'main', os.environ, fake, said.append, naps.append)
    targets = [words[words.index('--only') + 1] for words in fake.calls if '--only' in words]
    assert targets[:2] == ['a', 'b'] and naps, (fake.calls, naps)  # one call each; it waited between them
    assert code == 0, said


def test_a_target_the_plan_already_reuses_gets_no_call_of_its_own(repo, tmp_path):
    base = commit(repo, 'ok', 'base')
    commit(repo, 'ok 2', 'second')
    fake = Fake(tmp_path / 'a.log', extra=[{'name': 'b', 'outcome': 'PASS'}])
    plan = fake.__call__

    def with_reused(tree, words):
        found = plan(tree, words)
        return {**found, 'reused': [{'name': 'b'}]} if '--plan' in words else found
    start_at(tmp_path, base)
    said = []
    assert testing_behind.behind(repo, tmp_path / 'records', 'main', os.environ, with_reused, said.append,
                                 lambda s: None) == 0, said
    assert [words[words.index('--only') + 1] for words in fake.calls if '--only' in words] == ['a']


def test_a_selected_unit_with_no_result_keeps_from(repo, tmp_path):
    base = commit(repo, 'ok', 'base')
    commit(repo, 'ok 2', 'next')
    start_at(tmp_path, base)
    said = []
    assert run(repo, tmp_path, Fake(tmp_path / 'a.log', selected=['b']), said) == 3, said  # b never ran
    assert stored_from(tmp_path) == base


@pytest.mark.parametrize('dies', ['--plan', 'no list'])
def test_a_plan_that_dies_or_lists_nothing_keeps_from_and_says_why(repo, tmp_path, dies):
    base = commit(repo, 'ok', 'base')
    head = commit(repo, 'ok 2', 'next')
    start_at(tmp_path, base)
    said, fake = [], Fake(tmp_path / 'a.log')

    def dying(tree, words):
        if dies in words:
            return testing_behind.parsed('', 'Traceback:\nMemoryError\n', 1)
        return {'exit': 0} if dies == 'no list' and '--plan' in words else fake(tree, words)
    records = tmp_path / 'records'
    assert testing_behind.behind(repo, records, 'main', os.environ, dying, said.append, lambda s: None) == 3, said
    why = 'the plan lists no targets' if dies == 'no list' else 'exit 1, no report: MemoryError'
    assert stored_from(tmp_path) == base and any(why in line for line in said), said
    assert run(repo, tmp_path, fake, said) == 0 and stored_from(tmp_path) == head  # the same range, tried again


def test_a_rerun_that_dies_names_no_culprit_and_the_next_pass_does_beside_a_dead_target(repo, tmp_path):
    base = commit(repo, 'ok', 'base')
    commit(repo, 'ok 2', 'j7: first')
    breaking = commit(repo, 'broken', 'j8: second')
    commit(repo, 'broken 3', 'j9: third')
    start_at(tmp_path, base)
    said, fake = [], Fake(tmp_path / 'a.log', extra=[{'name': 'z', 'outcome': 'PASS'}])

    def dying(tree, words):  # while it looks for the culprit, at a commit that is good
        good = 'broken' not in (tree / 'state.txt').read_text()
        return testing_behind.parsed('', 'Killed', 0) if '--one' in words and good else fake(tree, words)

    def dead_z(tree, words):
        return testing_behind.parsed('', 'Killed', 1) if '--only' in words and 'z' in words else fake(tree, words)
    records = tmp_path / 'records'
    assert testing_behind.behind(repo, records, 'main', os.environ, dying, said.append, lambda s: None) == 3, said
    assert testing_behind.open_failures(records) == [] and stored_from(tmp_path) == base, said
    assert testing_behind.behind(repo, records, 'main', os.environ, dead_z, said.append, lambda s: None) == 1, said
    assert [line['culprit'] for line in testing_behind.open_failures(records)] == [breaking], said
    assert stored_from(tmp_path) == base and 'behind: z: no result (exit 1, no report: Killed)' in said, said


@pytest.mark.parametrize('lacking', ['ok', 'ok 2'])  # the range's start; a commit the bisect asks
def test_failures_whose_recheck_cannot_run_are_all_recorded_with_the_reason(repo, tmp_path, lacking):
    (repo / 'tests' / 'test_a.py').write_text('def test_x():\n    pass\n\n\ndef test_y():\n    pass\n')
    base = commit(repo, 'ok', 'base')
    middle = commit(repo, 'ok 2', 'j7: first')
    commit(repo, 'broken', 'j8: second')
    head = commit(repo, 'broken 3', 'j9: third')
    start_at(tmp_path, base)
    said, fake = [], Fake(tmp_path / 'a.log')
    fake.log.write_text(f'FAILED {TEST} - boom\nFAILED tests/test_a.py::test_y - boom\n')

    def no_tool(tree, words):
        if '--one' in words and (tree / 'state.txt').read_text() == lacking:
            return {'exit': 3, 'results': [{'name': 'a', 'outcome': 'CANNOT RUN', 'reason': 'node not found'}]}
        return fake(tree, words)
    records = tmp_path / 'records'
    assert testing_behind.behind(repo, records, 'main', os.environ, no_tool, said.append, lambda s: None) == 1, said
    found = testing_behind.open_failures(records)
    why = f'cannot run at {(base if lacking == "ok" else middle)[:10]}: node not found'
    assert [(f['test'][-6:], f['culprit'], f['why']) for f in found] == [('test_x', None, why), ('test_y', None, why)]
    assert not any('fails at' in line for line in said) and stored_from(tmp_path) == head, said


def test_a_unit_that_cannot_run_is_unverified_and_the_rest_moves_on(repo, tmp_path):
    base = commit(repo, 'ok', 'base')
    head = commit(repo, 'ok 2', 'next')
    start_at(tmp_path, base)
    said = []
    cannot = {'name': 'b', 'outcome': 'CANNOT RUN', 'reason': 'node not found'}
    assert run(repo, tmp_path, Fake(tmp_path / 'a.log', extra=[cannot]), said) == 3, said
    assert stored_from(tmp_path) == head and any('unverified' in line for line in said), said


def test_an_open_failure_of_a_target_gone_from_the_map_closes(repo, tmp_path):
    put_map(repo, [{'name': 'a', 'one': ['x']}])
    base = commit(repo, 'ok', 'base')
    commit(repo, 'broken', 'j8: break')
    start_at(tmp_path, base)
    fake = Fake(tmp_path / 'a.log')
    assert run(repo, tmp_path, fake, []) == 1
    put_map(repo, [{'name': 'b', 'one': ['x']}])  # target a renamed
    commit(repo, 'broken', 'j9: rename')
    said = []
    run(repo, tmp_path, fake, said)
    assert testing_behind.open_failures(tmp_path / 'records') == [], said


def test_a_target_absent_at_from_counts_as_good_there(repo, tmp_path):
    put_map(repo, [])
    base = commit(repo, 'broken', 'base')  # no target a yet
    put_map(repo, [{'name': 'a', 'one': ['x']}])
    commit(repo, 'ok', 'j7: add a')
    breaking = commit(repo, 'broken', 'j8: break')
    start_at(tmp_path, base)
    said = []
    assert run(repo, tmp_path, Fake(tmp_path / 'a.log'), said) == 1
    [failure] = testing_behind.open_failures(tmp_path / 'records')
    assert failure['culprit'] == breaking, said


def test_a_target_with_no_one_command_is_bisected_as_a_whole(repo, tmp_path):
    put_map(repo, [{'name': 'a'}])
    base = commit(repo, 'ok', 'base')
    commit(repo, 'broken', 'j8: break')
    start_at(tmp_path, base)
    said = []
    assert run(repo, tmp_path, Fake(tmp_path / 'a.log'), said) == 1
    [failure] = testing_behind.open_failures(tmp_path / 'records')
    assert failure['test'] is None, said


def test_the_users_other_worktrees_are_never_pruned(repo, tmp_path):
    base = commit(repo, 'ok', 'base')
    commit(repo, 'ok 2', 'next')
    away = tmp_path / 'away'
    git(repo, 'worktree', 'add', '-q', '--detach', str(away), base)
    shutil.rmtree(away)  # a drive not mounted now
    start_at(tmp_path, base)
    assert run(repo, tmp_path, Fake(tmp_path / 'a.log'), []) == 0
    assert 'away' in git(repo, 'worktree', 'list', '--porcelain')


def test_a_stale_index_lock_in_its_checkout_is_cleared(repo, tmp_path):
    base = commit(repo, 'ok', 'base')
    commit(repo, 'ok 2', 'next')
    start_at(tmp_path, base)
    assert run(repo, tmp_path, Fake(tmp_path / 'a.log'), []) == 0
    [tree] = (tmp_path / 'behind').glob('*/.git')
    gitdir = git(tree.parent, 'rev-parse', '--absolute-git-dir')
    (Path(gitdir) / 'index.lock').write_text('')  # a pass killed mid-checkout
    head = commit(repo, 'ok 3', 'third')
    said = []
    assert run(repo, tmp_path, Fake(tmp_path / 'a.log'), said) == 0, said
    assert stored_from(tmp_path) == head


def test_a_report_of_exit_2_with_nothing_run_is_no_error():
    report = json.dumps({'scope': 'x', 'results': [], 'reused': [{'name': 'a'}], 'exit': 2})
    assert 'error' not in testing_behind.parsed(report, '', 2)
    assert testing_behind.parsed('', 'boom', 2)['error'] == 'boom'


def test_a_run_on_a_dirty_tree_or_without_a_base_or_before_its_base_covers_nothing(repo, tmp_path):
    from testing_records import read_records
    base = commit(repo, 'ok', 'base')
    early = commit(repo, 'ok 2', 'j7: made before the run\'s base')
    middle = commit(repo, 'ok 3', 'j8: dirty')
    last = commit(repo, 'ok 4', 'j9: no base')
    job_run(tmp_path, 'j7', last, middle)  # base after the commit: it lies outside base..head
    job_run(tmp_path, 'j8', last, base, tree=False)  # uncommitted edits in the tree: the line proves nothing
    job_run(tmp_path, 'j9', last, None)  # no base recorded
    missing = testing_covered.untested(repo, base, last, read_records(tmp_path / 'records'))
    assert missing == [early, middle, last]


@pytest.mark.skipif(sys.platform != 'win32', reason='junctions are Windows only')
def test_a_junction_where_the_checkout_belongs_goes_and_what_it_leads_to_stays(repo, tmp_path):
    import _winapi
    main = repo
    commit(main, 'fine', 'j1: one')
    kept, tree = tmp_path / 'kept', tmp_path / 'behind' / 'tree'
    kept.mkdir()
    (kept / 'file.txt').write_text('mine', encoding='utf-8')
    tree.parent.mkdir()
    _winapi.CreateJunction(str(kept), str(tree))
    testing_behind.checkout(main, tree, git(main, 'rev-parse', 'HEAD'))
    assert (kept / 'file.txt').is_file() and (tree / '.git').is_file()
    (tree / '.git').unlink()
    with pytest.raises(testing_behind.BehindError, match='in the way'):
        testing_behind.checkout(main, tree, 'HEAD')


@pytest.mark.skipif(sys.platform != 'win32', reason='junctions are Windows only')
def test_the_next_checkout_deletes_nothing_behind_a_junction_a_test_left(repo, tmp_path):
    """git enters a junction: at a path the new commit has as a file, over a tracked folder, in a folder that became a
    file, in an untracked folder when something git ignores lies behind it. An ignored one stays."""
    import _winapi
    (repo / 'Over').mkdir()
    (repo / 'Over' / 'mine.txt').write_text('old', encoding='utf-8')
    (repo / ' space').mkdir()
    (repo / ' space' / 'mine.txt').write_text('old', encoding='utf-8')
    (repo / 'folder').mkdir()
    (repo / 'folder' / 'a.txt').write_text('a', encoding='utf-8')
    (repo / '.gitignore').write_text('packages/\nfolder/inner\n*.pyc\n', encoding='utf-8')
    old = commit(repo, 'one', 'j1: one')
    shutil.rmtree(repo / 'folder')
    for name in ('Over', ' space'):
        shutil.rmtree(repo / name)
    for name in ('folder', 'becomes'):
        (repo / name).write_text('a file now', encoding='utf-8')
    new = commit(repo, 'two', 'j1: two')
    tree = tmp_path / 'behind' / 'tree'
    testing_behind.checkout(repo, tree, old)
    for name in ('Over', ' space'):
        shutil.rmtree(tree / name)
    (tree / 'packages').mkdir()
    (tree / 'loose').mkdir()
    places = ('becomes', 'over', 'folder/inner', ' space', 'loose/link', 'packages/link')
    for number, place in enumerate(places):
        behind = tmp_path / f'kept{number}'  # the test's own folder: a failing run empties nothing else
        behind.mkdir()
        for name in ('mine.txt', 'mine.pyc'):
            (behind / name).write_text('mine', encoding='utf-8')
        _winapi.CreateJunction(str(behind), str(tree / place))
    testing_behind.checkout(repo, tree, new)
    held = [(tmp_path / f'kept{number}' / 'mine.txt') for number in range(len(places))]
    assert [path.is_file() and path.read_text(encoding='utf-8') for path in held] == ['mine'] * len(places)
    assert [(tree / name).read_text(encoding='utf-8') for name in ('folder', 'becomes')] == ['a file now'] * 2
    assert (tree / 'packages' / 'link' / 'mine.txt').is_file() and not (tree / 'loose').exists()
