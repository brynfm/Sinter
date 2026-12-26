"""sessions_land_run.land_lane (j208 T4c, landing-gate spec G7 steps 1 and 8-10): `land <plan> <task>` recovers a
pending landing, prepares the lane, runs its tests, writes the landing ahead, fast-forwards main and records it.
Repos under tmp_path only; the runner is a test function, never the real testing.py; a names list is an invented word
in the tmp main tree."""
import json
import os
import re
import shlex
import subprocess

import pytest

import sessions
import sessions_land_run as land_run
import sessions_land_state as land_state
import sessions_land_tests as land_tests
import sessions_outside
from helpers import NOW, git, patch_all
from land_helpers import (COUNTED, NL, commit, edit, land, lane_repo, land_stays_in_tmp, main_state, new_test_counter,
                          plant_lock)
from sessions_base import process_creation_time
from sessions_land_state import LandError, Landing

BRANCHES = {'1': 'worktree-agent-a1', '2': 'worktree-agent-a2'}
AGENTS = {'1': 'a1', '2': 'a2'}
PASSED = 'total 3 passed'
STAMP = NOW.isoformat(timespec='seconds')
WORD = 'Zorblat'  # invented: the tmp main tree's names list


@pytest.fixture(autouse=True)
def stays_in_tmp(tmp_path, monkeypatch):
    land_stays_in_tmp(tmp_path, monkeypatch)


@pytest.fixture(autouse=True)
def host_view(monkeypatch):
    """This run's pid view is faked: no test reads /proc, and every system answers alike."""
    patch_all(monkeypatch, 'pid_view', lambda: 'host', raising=False)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    return lane_repo(tmp_path, monkeypatch)


def ok(folder, *args):
    ran = git(folder, *args)
    assert ran.returncode == 0, ran.stderr
    return ran.stdout.strip()


def plan(repo):
    return (repo.main / 'plan.md').resolve()


def opened(repo, capsys, agents=True):
    assert land(repo, '--open', 'plan.md', '1') == 0
    if agents:
        assert land(repo, '--agents', 'plan.md', '1', '1=a1', '2=a2') == 0
    capsys.readouterr()


def common(repo):
    return land_state.common_dir(repo.main)


def record(repo):
    return land_state.read_record(common(repo))


def lane_of(repo, task='1'):
    return next(lane for lane in record(repo).lanes if lane.task == task)


def lane_commit(repo, task='1', path=None, text='lane', message='lane work'):
    path = path or ('tools/alpha.py' if task == '1' else 'tools/beta.py')
    tree = repo.lanes[AGENTS[task]]
    edit(tree, path, text + NL)
    return commit(tree, message)


def main_commit(repo, path='tools/beta.py', text='foreign', message='foreign'):
    edit(repo.main, path, text + NL)
    return commit(repo.main, message)


def tip_of(repo, task='1'):
    return ok(repo.main, 'rev-parse', 'refs/heads/' + BRANCHES[task])


def head_of(repo):
    return ok(repo.main, 'rev-parse', 'HEAD')


def passing(tree, since, output, env):
    return 0, PASSED


def never(tree, since, output, env):
    raise AssertionError('the runner ran')


def landed(repo, task='1', runner=passing, tests='on'):
    return land_run.land_lane(repo.main.resolve(), plan(repo), task, repo.env, NOW, runner, tests=tests)


def refused(repo, code=1, task='1', runner=passing):
    """The LandError text; main's HEAD, status and record bytes as before."""
    before = main_state(repo)
    with pytest.raises(LandError) as caught:
        landed(repo, task, runner)
    assert caught.value.code == code, str(caught.value)
    assert main_state(repo) == before
    return str(caught.value)


def line(task, base, tip, old, tests=PASSED):
    return f'Task {task}: landed {base}..{tip}; rebased {old} -> {tip}; tests: {tests}'


def output_path(repo, task='1'):
    return repo.main.resolve() / 'temp' / f'batch1-task-{task}-land.txt'


def test_a_lane_with_more_new_tests_than_the_limit_is_refused(repo, capsys):
    main_commit(repo, '.claude/tests.json', '{}', 'a map')
    opened(repo, capsys)
    new_test_counter(repo, COUNTED)
    lane_commit(repo)
    assert 'Task 1: 9 new tests for 1 new code files; 5 pass without a reason' in refused(repo, runner=never)


def set_record(repo, change):
    stored = record(repo)
    change(stored)
    land_state.write_record(common(repo), stored)


def still_open(repo, task='1'):
    lane = lane_of(repo, task)
    assert (lane.state, lane.pending, lane.landings) == ('open', None, [])


def said(capsys):
    return capsys.readouterr().out


# -- a landing ----------------------------------------------------------------------------------------


def test_lands_and_prints_line(repo, capsys):
    head = main_commit(repo)
    opened(repo, capsys)
    old = lane_commit(repo)
    calls = []

    def runner(tree, since, output, env):
        calls.append((tree, since, output, dict(env)))
        return 0, PASSED

    lines = landed(repo, runner=runner)
    tip = tip_of(repo)
    assert tip != old and head_of(repo) == tip
    assert lines[-1] == line('1', head, tip, old)
    [(tree, since, output, env)] = calls
    assert (tree, since, output) == (repo.lanes['a1'].resolve(), head, output_path(repo))
    assert env['CLAUDE_CONFIG_DIR'] == repo.env['CLAUDE_CONFIG_DIR'] and set(os.environ) <= set(env)
    stored = record(repo)
    assert stored.head == tip
    assert stored.snapshot == land_state.snapshot(repo.main, plan(repo), 1, land_run.lane_rules(repo.main))
    lane = stored.lanes[0]
    assert (lane.state, lane.pending) == ('landed', None)
    assert lane.landings == [Landing(head, tip, old, PASSED, STAMP)]


def test_runner_env_caller_keys_win(repo, capsys, monkeypatch):
    """Ledger T4b-m4: the runner gets the machine's environment with the caller's keys over it."""
    monkeypatch.setenv('LAND_ORDER_PROBE', 'machine')
    monkeypatch.setenv('LAND_MACHINE_ONLY', 'kept')
    repo.env['LAND_ORDER_PROBE'] = 'caller'
    opened(repo, capsys)
    lane_commit(repo)
    seen = []

    def runner(tree, since, output, env):
        seen.append(dict(env))
        return 0, PASSED
    landed(repo, runner=runner)
    assert (seen[0]['LAND_ORDER_PROBE'], seen[0]['LAND_MACHINE_ONLY']) == ('caller', 'kept')


@pytest.mark.parametrize('change', ['commit', 'tracked', 'untracked'])
def test_lane_changed_during_tests_refused(repo, capsys, change):
    opened(repo, capsys)
    lane_commit(repo)

    def runner(tree, since, output, env):
        if change == 'commit':
            edit(tree, 'tools/alpha.py', 'more' + NL)
            commit(tree, 'more')
        elif change == 'tracked':
            (tree / 'tools' / 'alpha.py').write_bytes(b'dirty')
        else:
            (tree / 'stray.txt').write_bytes(b'stray')
        return 0, PASSED

    assert refused(repo, runner=runner) == 'Task 1: lane changed during the landing: resume its builder.'
    still_open(repo)


def test_lane_changed_before_tests_refused(repo, capsys, monkeypatch):
    opened(repo, capsys)
    lane_commit(repo)
    real = land_run.prepare_lane

    def prepare_lane(*args):
        prepared = real(*args)
        (prepared.tree / 'stray.txt').write_bytes(b'stray')
        return prepared
    patch_all(monkeypatch, 'prepare_lane', prepare_lane)
    assert refused(repo, runner=never) == 'Task 1: lane changed during the landing: resume its builder.'
    still_open(repo)


def test_lock_held_while_tests_run(repo, capsys):
    opened(repo, capsys)
    lane_commit(repo)
    seen = []

    def runner(tree, since, output, env):
        lock = common(repo) / land_state.STATE_FOLDER / land_state.LOCK_NAME
        seen.append(json.loads(lock.read_bytes()))
        return 0, PASSED

    landed(repo, runner=runner)
    assert [(held['pid'], held['command']) for held in seen] == [(os.getpid(), f'land {plan(repo)} 1')]


def test_runner_writing_ignored_files_lands(repo, capsys):
    head = main_commit(repo, '.gitignore', 'build/', 'ignore build')
    opened(repo, capsys)
    old = lane_commit(repo)

    def runner(tree, since, output, env):
        (tree / 'build').mkdir()
        (tree / 'build' / 'x').write_bytes(b'built')
        return 0, PASSED

    lines = landed(repo, runner=runner)
    assert lines[-1] == line('1', head, tip_of(repo), old)
    assert head_of(repo) == tip_of(repo)


@pytest.mark.parametrize('change', ['commit', 'tracked'])
def test_main_changed_during_tests_refused(repo, capsys, change):
    opened(repo, capsys)
    lane_commit(repo)
    stored = main_state(repo)[2]
    moved = []

    def runner(tree, since, output, env):
        if change == 'commit':
            moved.append(main_commit(repo))
        else:
            (repo.main / 'tools' / 'beta.py').write_bytes(b'dirty')
        return 0, PASSED

    with pytest.raises(LandError) as caught:
        landed(repo, runner=runner)
    assert caught.value.code == 1
    if change == 'commit':
        assert str(caught.value).startswith(f'Main moved outside landings: {repo.base}..{moved[0]}: ')
        assert head_of(repo) == moved[0]
    else:
        assert str(caught.value).startswith('Main tree changed outside landings (snapshot ')
        assert head_of(repo) == repo.base
    assert main_state(repo)[2] == stored
    still_open(repo)


@pytest.mark.parametrize('code, result, exit_code', [
    (0, 'nothing to test', 0), (1, 'total 1 failed', 1), (2, 'exit 2, no total line', 3),
    (3, 'exit 3, no total line', 3), (75, 'total 0 passed', 75), (9, 'exit 9, no total line', 3)])
def test_runner_codes(repo, capsys, code, result, exit_code):
    opened(repo, capsys)
    old = lane_commit(repo)

    def runner(tree, since, output, env):
        return code, result

    if exit_code == 0:
        assert landed(repo, runner=runner)[-1] == line('1', repo.base, old, old, 'nothing to test')
        return
    text = refused(repo, exit_code, runner=runner)
    output = output_path(repo)
    assert text == {1: f'Task 1: tests failed: {result} (output {output}).',
                    3: f'Task 1: tests could not prove it: {result} (output {output}).',
                    75: f'Task 1: tests paused: {result}; hold, tell the user once.'}[exit_code]
    still_open(repo)
    assert tip_of(repo) == old


# -- the merge ----------------------------------------------------------------------------------------


def merge_answers(monkeypatch, before_answer):
    """run_git's `merge` runs `before_answer()` and answers 1; every other call runs (guarded)."""
    real = land_run.run_git

    def run_git(folder, *args, **options):
        if 'merge' in args:
            before_answer()
            return subprocess.CompletedProcess(['git', *args], 1, b'', b'error: simulated merge failure')
        return real(folder, *args, **options)
    patch_all(monkeypatch, 'run_git', run_git)


def test_merge_failure_main_unchanged_1(repo, capsys):
    (repo.main / 'tools' / 'new.py').write_bytes(b'main copy' + NL.encode())
    opened(repo, capsys)
    set_record(repo, lambda stored: setattr(stored.lanes[0], 'owned', sorted([*stored.lanes[0].owned,
                                                                                'tools/new.py'])))
    lane_commit(repo, path='tools/new.py')
    text = refused(repo)
    assert text.startswith('Task 1: merge refused: ') and 'tools/new.py' in text
    still_open(repo)


def test_a_file_git_ignores_in_main_is_never_replaced(repo, capsys):
    opened(repo, capsys)
    set_record(repo, lambda stored: setattr(stored.lanes[0], 'owned', sorted([*stored.lanes[0].owned,
                                                                                'tools/new.py'])))
    lane_commit(repo, path='tools/new.py')
    (repo.main / '.git' / 'info').mkdir(exist_ok=True)
    (repo.main / '.git' / 'info' / 'exclude').write_text('new.py' + NL, encoding='utf-8')
    (repo.main / 'tools' / 'new.py').write_bytes(b'mine')
    text = refused(repo)
    assert text.startswith('Task 1: merge refused: ') and 'tools/new.py' in text
    assert (repo.main / 'tools' / 'new.py').read_bytes() == b'mine'
    still_open(repo)


def test_a_lanes_rebase_never_replaces_a_file_the_lane_took_out_of_git(repo, capsys):
    """Committed by mistake, then only untracked: replaying both commits writes the old text and deletes it."""
    opened(repo, capsys)
    set_record(repo, lambda stored: setattr(stored.lanes[0], 'owned', sorted([*stored.lanes[0].owned,
                                                                                'tools/new.py'])))
    lane_commit(repo, '1', 'tools/new.py')
    tree = repo.lanes[AGENTS['1']]
    ok(tree, 'rm', '-q', '--cached', 'tools/new.py')
    (repo.main / '.git' / 'info').mkdir(exist_ok=True)
    (repo.main / '.git' / 'info' / 'exclude').write_text('new.py' + NL, encoding='utf-8')
    ok(tree, 'commit', '-q', '-m', 'lane work')
    (tree / 'tools' / 'new.py').write_bytes(b'mine')
    lane_commit(repo, '2')
    assert land(repo, 'plan.md', '2') == 0
    assert 'Task 1: rebase refused' in refused(repo)
    assert (tree / 'tools' / 'new.py').read_bytes() == b'mine'


def test_a_lanes_rebase_never_replaces_a_file_git_ignores_there(repo, capsys):
    opened(repo, capsys)
    set_record(repo, lambda stored: setattr(stored.lanes[1], 'owned', sorted([*stored.lanes[1].owned,
                                                                                'tools/new.py'])))
    lane_commit(repo, '1')
    lane_commit(repo, '2', 'tools/new.py')
    assert land(repo, 'plan.md', '2') == 0
    (repo.main / '.git' / 'info').mkdir(exist_ok=True)
    (repo.main / '.git' / 'info' / 'exclude').write_text('new.py' + NL, encoding='utf-8')
    held = repo.lanes[AGENTS['1']] / 'tools' / 'new.py'
    held.write_bytes(b'mine')
    capsys.readouterr()
    assert land(repo, 'plan.md', '1') == 1
    said = capsys.readouterr()
    assert 'Task 1: rebase refused' in said.out + said.err and held.read_bytes() == b'mine'


def test_merge_never_autostashes_main(repo, capsys):
    """merge.autoStash set (a user's config): main's uncommitted edit to a file the lane changes, accepted into the
    snapshot, makes the ff merge refuse; git never stashes it, resets main and re-applies it with conflict markers."""
    opened(repo, capsys)
    (repo.main / 'tools' / 'alpha.py').write_bytes(b'owner edit' + NL.encode())
    assert land(repo, '--accept', 'plan.md', '1') == 0
    capsys.readouterr()
    ok(repo.main, 'config', 'merge.autoStash', 'true')
    lane_commit(repo)
    text = refused(repo)
    assert text.startswith('Task 1: merge refused: ') and 'tools/alpha.py' in text
    assert ok(repo.main, 'stash', 'list') == ''
    assert (repo.main / 'tools' / 'alpha.py').read_bytes() == b'owner edit' + NL.encode()
    still_open(repo)


def test_merge_runs_on_git_without_no_autostash(repo, capsys, monkeypatch):
    """Final review F2: `merge --no-autostash` needs git 2.27; an older git answers 129 `unknown option` after the
    whole test run. The config form, `-c merge.autoStash=false`, works on every git."""
    real = land_run.run_git

    def old_git(folder, *args, **options):
        if 'merge' in args and '--no-autostash' in args:
            return subprocess.CompletedProcess(['git', *args], 129, b'', b"error: unknown option `no-autostash'")
        return real(folder, *args, **options)
    patch_all(monkeypatch, 'run_git', old_git)
    opened(repo, capsys)
    old = lane_commit(repo)
    assert landed(repo)[-1] == line('1', repo.base, old, old)
    assert head_of(repo) == old


@pytest.mark.parametrize('name', ['plan.md', 'my plans/plan.md'])
def test_refusal_command_names_the_plan_back(repo, capsys, name):
    """Final review F3: a printed repair command names the plan posix, relative to the main tree, quoted on a space;
    run in the main tree it reaches the same record."""
    (repo.main / name).parent.mkdir(exist_ok=True)
    (repo.main / name).write_bytes((repo.main / 'plan.md').read_bytes())
    assert land(repo, '--open', name, '1') == 0
    assert land(repo, '--agents', name, '1', '1=a1', '2=a2') == 0
    capsys.readouterr()
    lane_commit(repo)
    main_commit(repo)
    assert land(repo, name, '1') == 1
    command = re.search('sessions[.]py (land --accept .+) once explained', said(capsys)).group(1)
    words = shlex.split(command)
    assert words[2] == name
    arguments = sessions.build_parser().parse_args(words)
    assert land_state.plan_key(repo.main.resolve() / arguments.plan) == record(repo).plan


def test_merge_failure_main_changed_2(repo, capsys, monkeypatch):
    opened(repo, capsys)
    lane_commit(repo)
    merge_answers(monkeypatch, lambda: (repo.main / 'tools' / 'beta.py').write_bytes(b'half'))
    with pytest.raises(LandError) as caught:
        landed(repo)
    assert caught.value.code == 2
    assert str(caught.value) == NL.join(['Main tree left changed by a failed merge:', ' M tools/beta.py'])
    assert head_of(repo) == repo.base
    still_open(repo)


def test_main_moved_during_merge_keeps_pending(repo, capsys, monkeypatch):
    opened(repo, capsys)
    old = lane_commit(repo)
    moved = []
    merge_answers(monkeypatch, lambda: moved.append(main_commit(repo)))
    with pytest.raises(LandError) as caught:
        landed(repo)
    assert caught.value.code == 2
    assert str(caught.value) == f'Main moved during the merge to {moved[0]}: stop for the owner.'
    lane = lane_of(repo)
    assert lane.pending == Landing(repo.base, old, old, PASSED, STAMP) and lane.landings == []


class Killed(Exception):
    """Stands for the process killed mid-way."""


def test_crash_after_merge_rerun_prints_stored_line(repo, capsys, monkeypatch):
    opened(repo, capsys)
    old = lane_commit(repo)
    real = land_run.write_record
    writes = []

    def write_record(where, stored):
        writes.append(stored)
        if len(writes) == 2:  # step 10's write, after the merge
            raise Killed()
        return real(where, stored)
    patch_all(monkeypatch, 'write_record', write_record)
    with pytest.raises(Killed):
        landed(repo)
    patch_all(monkeypatch, 'write_record', real)
    assert head_of(repo) == old
    assert lane_of(repo).pending == Landing(repo.base, old, old, PASSED, STAMP)
    assert landed(repo, runner=never) == [line('1', repo.base, old, old)]
    stored = record(repo)
    lane = stored.lanes[0]
    assert (lane.state, lane.pending, lane.landings) == ('landed', None, [Landing(repo.base, old, old, PASSED, STAMP)])
    assert stored.head == old


def killed_after_merge(repo, monkeypatch):
    """A landing of Task 1 killed at step 10's write: main at the tip, the pending landing kept."""
    real = land_run.write_record
    writes = []

    def write_record(where, stored):
        writes.append(stored)
        if len(writes) == 2:
            raise Killed()
        return real(where, stored)
    patch_all(monkeypatch, 'write_record', write_record)
    with pytest.raises(Killed):
        landed(repo)
    patch_all(monkeypatch, 'write_record', real)


def test_crash_rerun_on_other_branch_refused(repo, capsys, monkeypatch):
    opened(repo, capsys)
    old = lane_commit(repo)
    killed_after_merge(repo, monkeypatch)
    ok(repo.main, 'checkout', '-q', '-b', 'other')
    assert head_of(repo) == old
    assert refused(repo, runner=never) == ('Main is on refs/heads/other, the batch opened on refs/heads/main: stop for '
                                           'the owner.')
    assert lane_of(repo).pending == Landing(repo.base, old, old, PASSED, STAMP)


# -- step 1: record, task, agent, recovery ------------------------------------------------------------


def test_pending_with_head_at_base_cleared_and_lands(repo, capsys):
    opened(repo, capsys)
    old = lane_commit(repo)
    set_record(repo, lambda stored: setattr(stored.lanes[0], 'pending',
                                            Landing(repo.base, old, old, 'total 9 passed', STAMP)))
    assert landed(repo)[-1] == line('1', repo.base, old, old)
    lane = lane_of(repo)
    assert (lane.state, lane.pending, lane.landings) == ('landed', None, [Landing(repo.base, old, old, PASSED, STAMP)])


def test_pending_at_base_cleared_then_prepare_refusal(repo, capsys, monkeypatch):
    opened(repo, capsys)
    old = lane_commit(repo)
    set_record(repo, lambda stored: setattr(stored.lanes[0], 'pending', Landing(repo.base, old, old, PASSED, STAMP)))
    (repo.lanes['a1'] / 'stray.txt').write_bytes(b'stray')
    real = land_run.write_record
    writes = []
    patch_all(monkeypatch, 'write_record', lambda where, stored: writes.append(stored) or real(where, stored))
    with pytest.raises(LandError) as caught:
        landed(repo, runner=never)
    assert (caught.value.code, str(caught.value)) == (1, "Task 1's lane tree (agent a1) is not clean: resume its "
                                                         'builder.' + NL + '?? stray.txt')
    assert len(writes) == 1
    assert head_of(repo) == repo.base
    still_open(repo)


def test_pending_with_main_elsewhere_refused(repo, capsys):
    opened(repo, capsys)
    old = lane_commit(repo)
    set_record(repo, lambda stored: setattr(stored.lanes[0], 'pending', Landing(repo.base, old, old, PASSED, STAMP)))
    foreign = main_commit(repo)
    assert refused(repo, runner=never) == (f'Task 1: pending landing {repo.base}..{old}, main at {foreign}: stop for '
                                           'the owner (sessions.py land --status).')


def pending_on(repo, task='1'):
    """The lane's landing written ahead, killed before the merge: main still at the record head. -> the lane's tip."""
    old = lane_commit(repo, task)
    index = int(task) - 1
    set_record(repo, lambda stored: setattr(stored.lanes[index], 'pending', Landing(repo.base, old, old, PASSED, STAMP)))
    return old


def test_other_lane_pending_refused_then_both_land(repo, capsys):
    """Final review I1: lane 1's landing killed before its merge; landing lane 2 first names lane 1's rerun and writes
    nothing, so no later command meets a pending landing whose main moved on."""
    opened(repo, capsys)
    old1 = pending_on(repo, '1')
    old2 = lane_commit(repo, '2')
    assert refused(repo, task='2', runner=never) == (f'Task 1 has a pending landing: rerun sessions.py land plan.md 1 '
                                                     'first.')
    assert landed(repo, '1')[-1] == line('1', repo.base, old1, old1)
    assert landed(repo, '2')[-1] == line('2', old1, tip_of(repo, '2'), old2)
    assert head_of(repo) == tip_of(repo, '2')


def test_pending_at_base_with_main_changed_kept_2(repo, capsys):
    """Final review F1: killed during the merge's checkout, main at land_base with its tree half merged: the gate's own
    leftover, never offered to --accept; the pending landing stays."""
    opened(repo, capsys)
    old = pending_on(repo)
    (repo.main / 'tools' / 'alpha.py').write_bytes(b'half merged' + NL.encode())
    assert refused(repo, code=2, runner=never) == NL.join(['Main tree left changed by a killed landing: stop for the '
                                                           'owner.', ' M tools/alpha.py'])
    assert lane_of(repo).pending == Landing(repo.base, old, old, PASSED, STAMP)


@pytest.mark.parametrize('where', ['land_base', 'elsewhere'])
def test_pending_recovery_on_other_branch_refused(repo, capsys, where):
    """Ledger T4c-r2: main on another branch stops for the owner before any recovery case, the pending kept."""
    opened(repo, capsys)
    old = pending_on(repo)
    if where == 'elsewhere':
        main_commit(repo)
    ok(repo.main, 'checkout', '-q', '-b', 'other')
    assert refused(repo, runner=never) == ('Main is on refs/heads/other, the batch opened on refs/heads/main: stop for '
                                           'the owner.')
    assert lane_of(repo).pending == Landing(repo.base, old, old, PASSED, STAMP)


def test_rerun_after_landing_prints_stored_line(repo, capsys):
    opened(repo, capsys)
    lane_commit(repo)
    first = landed(repo)
    before = main_state(repo)
    assert landed(repo, runner=never) == [first[-1]]
    assert main_state(repo) == before
    assert len(lane_of(repo).landings) == 1


def test_relanding_after_fix_round(repo, capsys):
    opened(repo, capsys)
    first = lane_commit(repo)
    landed(repo)
    second = lane_commit(repo, text='fixed', message='fix round')
    assert landed(repo)[-1] == line('1', first, second, second)
    stored = record(repo)
    assert stored.head == second == head_of(repo)
    assert [landing.head for landing in stored.lanes[0].landings] == [first, second]


def test_lands_any_order(repo, capsys):
    opened(repo, capsys)
    old1 = lane_commit(repo, '1')
    old2 = lane_commit(repo, '2')
    assert landed(repo, '2')[-1] == line('2', repo.base, old2, old2)
    lines = landed(repo, '1')
    tip1 = tip_of(repo, '1')
    assert tip1 != old1 and lines[-1] == line('1', old2, tip1, old1)
    assert head_of(repo) == tip1
    assert ok(repo.main, 'merge-base', old2, tip1) == old2


def test_foreign_commit_between_landings_refused(repo, capsys):
    opened(repo, capsys)
    tip1 = lane_commit(repo, '1')
    lane_commit(repo, '2')
    landed(repo, '1')
    foreign = main_commit(repo, 'tools/tests/test_beta.py')
    assert refused(repo, task='2', runner=never) == (f'Main moved outside landings: {tip1}..{foreign}: git log; '
                                                     'sessions.py land --accept plan.md 1 once explained.')
    still_open(repo, '2')


@pytest.mark.parametrize('case', ['no record', 'task absent', 'agent unset'])
def test_step_one_refusals(repo, capsys, case):
    if case != 'no record':
        opened(repo, capsys, agents=case != 'agent unset')
    text = refused(repo, task='9' if case == 'task absent' else '1', runner=never)
    if case == 'no record':
        assert text == 'No open batch: sessions.py land --open <plan> <n> first.'
    elif case == 'task absent':
        assert text == 'Task 9 is not in Batch 1.'
    else:
        assert text == 'Task 1 has no agent: sessions.py land --agents plan.md 1 1=<agent id> first.'


# -- the command --------------------------------------------------------------------------------------

BEHIND_LINE = 'Next, as a background shell task (it reports back when it ends): testing.py behind'  # the map's there


def test_cli_land_task_lands(repo, capsys, monkeypatch):
    opened(repo, capsys)
    old = lane_commit(repo)
    patch_all(monkeypatch, 'run_tests', lambda tree, since, output, env: (0, 'total 2 passed'))
    assert land(repo, 'plan.md', '1', '--tests', 'on') == 0
    assert said(capsys).splitlines()[-2:] == [line('1', repo.base, old, old, 'total 2 passed'), BEHIND_LINE]
    assert head_of(repo) == old


def test_land_holds_the_lock(repo, capsys, monkeypatch):
    opened(repo, capsys)
    lane_commit(repo)
    patch_all(monkeypatch, 'run_tests', never)
    plant_lock(repo.main / '.git', os.getpid(), process_creation_time(os.getpid()))
    state = main_state(repo)
    assert land(repo, 'plan.md', '1') == 75
    assert 'Landing in progress' in said(capsys)
    assert main_state(repo) == state


@pytest.mark.parametrize('listed', [False, True])
def test_skip_note_printed_before_landing_line(repo, capsys, monkeypatch, listed):
    if listed:
        (repo.main / 'private-names.local.txt').write_bytes(WORD.encode() + NL.encode())
    opened(repo, capsys)
    old = lane_commit(repo)
    patch_all(monkeypatch, 'run_tests', passing)
    assert land(repo, 'plan.md', '1', '--tests', 'on') == 0
    landing = line('1', repo.base, old, old) + NL + BEHIND_LINE
    assert said(capsys) == (landing + NL if listed else land_run.SKIP_NOTE + NL + landing + NL)


# -- the test run's setting ---------------------------------------------------------------------------

OFF_LINE = 'tests: off at landing (push batch runs the full tier)'


@pytest.mark.parametrize('branch, choice, expected', [
    ('worktree-agent-a1', 'on', (True, 'set by --tests')),
    ('pi/builder', 'off', (False, 'set by --tests')),
    ('pi/builder', None, (True, 'outside-written code')),
    ('j7', None, (False, 'build stage')),
    ('worktree-agent-a1', None, (False, 'build stage')),
    ('main-pi/x', None, (False, 'build stage')),
])
def test_landing_tests_on_order(branch, choice, expected):
    assert land_tests.landing_tests_on(branch, choice) == expected


def test_default_off_on_a_lane_skips_the_run(repo, capsys, monkeypatch):
    opened(repo, capsys)
    old = lane_commit(repo)
    patch_all(monkeypatch, 'run_tests', never)
    assert land(repo, 'plan.md', '1') == 0
    last = said(capsys).splitlines()[-2]  # [-1]: BEHIND_LINE
    assert last == f'Task 1: landed {repo.base}..{old}; rebased {old} -> {old}; ' + OFF_LINE
    assert lane_of(repo).landings[-1].tests == 'off' and head_of(repo) == old


def test_off_landing_rerun_prints_the_same_line(repo, capsys):
    opened(repo, capsys)
    lane_commit(repo)
    first = landed(repo, runner=never, tests=None)
    assert first[-1].endswith(OFF_LINE)
    assert landed(repo, runner=never, tests=None) == [first[-1]]


def test_pi_prefix_matches_the_pi_branch_name():
    assert sessions_outside.PI_BRANCH.format(role='') == land_tests.PI_BRANCH_PREFIX


@pytest.mark.parametrize('call, expected', [
    (lambda: land_tests.tests_shown(PASSED, None, 'outside-written code'), f'{PASSED} (on: outside-written code)'),
    (lambda: land_tests.tests_shown(PASSED, 'on', 'set by --tests'), PASSED),
    (lambda: land_tests.tests_text('off'), 'off at landing (push batch runs the full tier)'),
    (lambda: land_tests.tests_text(PASSED), PASSED),
])
def test_tests_shown_and_text(call, expected):
    assert call() == expected
