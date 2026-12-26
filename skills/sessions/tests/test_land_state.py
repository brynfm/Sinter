"""sessions_land_state (j208 T2a, landing-gate spec G1-G3): the git runner, the main tree, the batch record in the git
common dir, the landing lock, lane trees, the agent-name rule, the printed lines."""
import ast
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import git_start
import land_helpers
import sessions
import sessions_land_state as land_state
import sessions_worktrees
from helpers import NOW, patch_all
from land_helpers import NL, lane_repo, land_stays_in_tmp, main_state, plant_lock
from sessions_base import State, process_creation_time, process_state
from sessions_batch import GIT_SECONDS, check_plan
from sessions_land_state import BatchRecord, Landing, Lane, LandError

STAMP = NOW.isoformat(timespec='seconds')
REAL_OPEN = os.open
REAL_REPLACE = os.replace
REAL_REMOVE = os.remove
REAL_PID_VIEW = getattr(land_state, 'pid_view', None)  # before host_view fakes it


@pytest.fixture(autouse=True)
def stays_in_tmp(tmp_path, monkeypatch):
    land_stays_in_tmp(tmp_path, monkeypatch)


@pytest.fixture(autouse=True)
def host_view(monkeypatch):
    """This run's pid view is faked: no test reads /proc, and every system answers alike."""
    this_view(monkeypatch, 'host')


def this_view(monkeypatch, view):
    patch_all(monkeypatch, 'pid_view', lambda: view, raising=False)


def fake_run(monkeypatch, answer=b'', error=None):
    calls = []

    def run(command, **options):
        calls.append((command, options))
        if error is not None:
            raise error
        return subprocess.CompletedProcess(command, 0, answer, b'')

    monkeypatch.setattr(land_state.subprocess, 'run', run)
    return calls


def answer_git(monkeypatch, stdout, code=0):
    patch_all(monkeypatch, 'run_git', lambda folder, *args, **options: subprocess.CompletedProcess(
        ['git', *args], code, stdout, b''))


def sample(plan='/work/Main/plan.md', number=1):
    first = Landing('base1', 'head1', 'tip1', 'PASS root', STAMP)
    second = Landing('head1', 'head2', 'tip2', 'REUSED root', '2026-10-06T20:05:00+00:00')
    pending = Landing('head2', 'head3', 'tip3', 'PASS sessions', '2026-10-06T20:09:00+00:00')
    lanes = [Lane('1', 'a1', ['tools/alpha.py', 'tools/tests/test_alpha.py'], 'open', pending, [first, second]),
             Lane('2', None, ['tools/b*.py'], 'given-up', None, [])]
    return BatchRecord(plan, number, 'refs/heads/main', 'base1', 'head2', '0123456789abcdef', lanes)


def record_path(common):
    return common / land_state.STATE_FOLDER / land_state.RECORD_NAME


def lock_path(common):
    return common / land_state.STATE_FOLDER / land_state.LOCK_NAME


def in_view(monkeypatch, answer=True):
    patch_all(monkeypatch, 'owner_in_view', lambda pid, *args, **options: answer)


def ended_process():
    """pid and start of a child that has exited and reads gone. The start is read while it runs: should the system hand
    the pid to another process at once, that one has another start and still reads gone."""
    child = subprocess.Popen([sys.executable, '-c', 'pass'])
    start = process_creation_time(child.pid)
    child.wait()
    deadline = time.monotonic() + 10
    while process_state(child.pid, start) is not State.GONE:
        assert time.monotonic() < deadline, f'pid {child.pid} never read as gone'
        time.sleep(0.05)
    return child.pid, start


def refused(call):
    with pytest.raises(LandError) as raised:
        call()
    return raised.value


# -- the git runner ---------------------------------------------------------------------------------


def test_run_git_read_has_timeout(tmp_path, monkeypatch):
    calls = fake_run(monkeypatch, b'abc')
    ran = land_state.run_git(tmp_path, 'rev-parse', 'HEAD')
    [(command, options)] = calls
    assert command[1:3] == ['-c', 'core.longpaths=true'] and command[-2:] == ['rev-parse', 'HEAD'] and ran.stdout == b'abc'
    assert options['timeout'] == GIT_SECONDS and options['stdin'] is subprocess.DEVNULL
    assert options['cwd'] == tmp_path and options['capture_output'] is True


def test_run_git_data_goes_to_stdin(tmp_path, monkeypatch):
    calls = fake_run(monkeypatch)
    land_state.run_git(tmp_path, 'hash-object', '--stdin', data=b'x')
    [(command, options)] = calls
    assert options['input'] == b'x' and options.get('stdin') is None


def test_run_git_mutating_no_timeout_gc_off(tmp_path, monkeypatch):
    calls = fake_run(monkeypatch)
    land_state.run_git(tmp_path, 'rebase', 'x', mutating=True)
    command, options = calls[-1]  # before it: whose hooks may run; no repository here, so none
    assert command == ['git', '-c', 'core.longpaths=true', '-c', 'gc.auto=0', '-c', 'core.fsmonitor=false', '-c',
                       f'core.hooksPath={git_start.NOWHERE}', 'rebase', 'x']
    assert options['timeout'] is None and options['stdin'] is subprocess.DEVNULL


@pytest.mark.parametrize('named, runs', [('.husky', False), ('{main}/.husky', False), ('{lane}/.husky', False),
                                         ('{main}/../own-hooks', True), ('{main}/.git/hooks', True), (None, True)],
                         ids=['relative', 'in-main', 'in-the-lane', 'outside', 'in-the-store', 'not-set'])
def test_a_landing_runs_no_hook_the_branch_brings(tmp_path, monkeypatch, capsys, named, runs):
    """Fault: with core.hooksPath in the project, the merge ran the post-merge its own branch had just brought, and the
    rebase the lane's pre-rebase. A user's own hooks, and those in `.git/hooks`, still run."""
    repo, ran = lane_repo(tmp_path, monkeypatch), tmp_path / 'RAN'
    main, lane = repo.main, repo.lanes['a1']
    for folder in (lane / '.husky', main / '.git' / 'hooks', main.parent / 'own-hooks'):
        folder.mkdir(parents=True, exist_ok=True)
        for name in ('pre-rebase', 'post-merge'):
            (folder / name).write_text(f'#!/bin/sh\necho {name} >> "{ran.as_posix()}"\n', encoding='utf-8',
                                       newline='\n')
            (folder / name).chmod(0o755)
    land_helpers.git_ok(lane, 'add', '-A')
    land_helpers.git_ok(lane, 'update-index', '--chmod=+x', '.husky/pre-rebase', '.husky/post-merge')
    land_helpers.commit(lane, 'hooks')
    land_helpers.edit(main, 'tools/more.py')
    head = land_helpers.commit(main, 'main moves on')  # else git has nothing to rebase and asks no hook
    ran.unlink(missing_ok=True)
    if named is not None:
        named_folder = named.format(main=main.as_posix(), lane=lane.as_posix())
        land_helpers.git_ok(main, 'config', 'core.hooksPath', named_folder)
    own = git_start.Tree(main, lane)
    assert land_state.run_git(lane, 'rebase', head, mutating=True, tree=own).returncode == 0
    assert land_state.run_git(main, 'merge', '--ff-only', 'worktree-agent-a1', mutating=True).returncode == 0
    assert (main / '.husky' / 'post-merge').is_file()
    assert (ran.read_text(encoding='utf-8') if ran.exists() else '') == ('pre-rebase\npost-merge\n' if runs else '')
    # `{main}/.husky` is not there before the merge: nothing was left out
    assert ('left out here' in capsys.readouterr().err) is (named in ('.husky', '{lane}/.husky'))


@pytest.mark.parametrize('error', [FileNotFoundError(2, 'no git here'), subprocess.TimeoutExpired(['git'], 60)],
                         ids=['os-error', 'timeout'])
def test_run_git_os_error_exit_2(tmp_path, monkeypatch, error):
    fake_run(monkeypatch, error=error)
    found = refused(lambda: land_state.run_git(tmp_path, 'status'))
    assert found.code == 2 and str(tmp_path) in str(found)


@pytest.mark.parametrize('call', ['run_git', 'write_record', 'land_lock'])
def test_guard_refuses_folder_outside_tmp(tmp_path, monkeypatch, call):
    calls = fake_run(monkeypatch)
    outside = tmp_path.parent / 'outside'  # beside the test's folder: a guard that let it through writes nothing real
    with pytest.raises(AssertionError):
        if call == 'run_git':
            land_state.run_git(Path(sessions.__file__).parent, 'status')  # git itself is faked
        elif call == 'write_record':
            land_state.write_record(outside, None)
        else:
            land_state.land_lock(outside, 'land plan.md 1', NOW)
    assert calls == [] and not outside.exists()


# -- the main tree and the common dir -------------------------------------------------------------


def test_lane_repo_ignores_an_ambient_git_template(tmp_path, monkeypatch):
    # Only inert sample data. An inherited template must never configure a landing test.
    ambient = tmp_path / 'ambient'
    ambient.mkdir()
    (ambient / 'marker').write_bytes(b'foreign template')
    monkeypatch.setenv('GIT_TEMPLATE_DIR', str(ambient))
    monkeypatch.setattr(land_helpers, '_BUILT', {})  # built here, under that variable: no earlier test's copy
    repo = lane_repo(tmp_path, monkeypatch, agents=())
    assert not (repo.main / '.git' / 'marker').exists()
    assert land_state.run_git(repo.main, 'symbolic-ref', 'HEAD').stdout.strip() == b'refs/heads/main'
    local = land_state.run_git(repo.main, 'config', '--local', '--get-regexp', '^(user[.](name|email)|commit[.]gpgsign)$')
    assert local.returncode == 0
    assert set(local.stdout.splitlines()) == {
        b'user.name Lane Tester', b'user.email lane.tester@example.invalid', b'commit.gpgsign false'}


def test_main_tree_from_subfolder(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch, agents=('a1',))
    assert land_state.main_tree(repo.main / 'tools') == repo.main.resolve()


def test_main_tree_from_linked_worktree_refused(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch, agents=('a1',))
    before = main_state(repo)
    error = refused(lambda: land_state.main_tree(repo.lanes['a1']))
    assert error.code == 2
    assert str(error) == f'Run land from the main tree {repo.main.resolve()}, not a linked worktree.'
    assert main_state(repo) == before


def test_main_tree_outside_a_repo_exit_2(tmp_path):
    error = refused(lambda: land_state.main_tree(tmp_path))
    assert error.code == 2 and str(error) == f'Not a git repository: {tmp_path}'


def test_common_dir_of_a_repo(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch, agents=())
    assert land_state.common_dir(repo.main) == (repo.main / '.git').resolve()


@pytest.mark.parametrize('other', [
    'dotted',
    pytest.param('case', marks=pytest.mark.skipif(os.name != 'nt', reason='case-blind paths: Windows only'))])
def test_plan_key_normalised(tmp_path, other):
    # The plan file does not exist: resolve() keeps an absent path's case, so only the fold makes the two keys one.
    (tmp_path / 'tools').mkdir()
    key = land_state.plan_key(tmp_path / 'plan.md')
    asked = tmp_path / 'tools' / '..' / 'plan.md' if other == 'dotted' else tmp_path / 'PLAN.MD'
    assert land_state.plan_key(asked) == key
    assert key.endswith('/plan.md') and chr(92) not in key
    if other == 'case':
        assert key == key.casefold()


# -- the batch record -------------------------------------------------------------------------------


def test_record_round_trip(tmp_path):
    common = tmp_path / 'common'
    common.mkdir()
    land_state.write_record(common, sample())
    assert land_state.read_record(common) == sample()
    raw = record_path(common).read_bytes()
    assert raw.endswith(b'}' + NL.encode('ascii')) and (NL + '  "plan": ').encode('ascii') in raw
    data = json.loads(raw)
    assert list(data) == ['version', 'plan', 'number', 'ref', 'base', 'head', 'snapshot', 'lanes']
    assert data['version'] == 1
    assert list(data['lanes'][0]) == ['task', 'agent', 'owned', 'state', 'pending', 'landings']
    assert list(data['lanes'][0]['pending']) == ['land_base', 'head', 'rebased_from', 'tests', 'time']
    assert data['lanes'][1]['agent'] is None and data['lanes'][1]['pending'] is None
    assert sorted(path.name for path in record_path(common).parent.iterdir()) == [land_state.RECORD_NAME]


def test_no_record_reads_none(tmp_path):
    assert land_state.read_record(tmp_path) is None


def _without_owned():
    data = {'version': 1, **json.loads(json.dumps(sample(), default=vars))}
    del data['lanes'][0]['owned']
    return json.dumps(data).encode('utf-8')


@pytest.mark.parametrize('raw', [b'{not json', b'[1]', _without_owned(), bytes([0xFF]) + b'{}'],
                         ids=['bad-json', 'not-an-object', 'lane-missing-a-key', 'not-utf-8'])
def test_record_unreadable_exit_2(tmp_path, raw):
    path = record_path(tmp_path)
    path.parent.mkdir()
    path.write_bytes(raw)
    error = refused(lambda: land_state.read_record(tmp_path))
    assert error.code == 2 and str(error).startswith(f'{path} is not a batch record: ')
    assert NL not in str(error) and path.read_bytes() == raw


def test_record_read_refused_exit_2(tmp_path):
    path = record_path(tmp_path)
    path.mkdir(parents=True)  # a folder where the file goes: reading it fails on every system
    error = refused(lambda: land_state.read_record(tmp_path))
    assert error.code == 2 and str(error).startswith(f'Cannot read {path}: ')


def test_unknown_version_exit_2(tmp_path):
    path = record_path(tmp_path)
    path.parent.mkdir()
    path.write_bytes(json.dumps({'version': 2}).encode('utf-8'))
    error = refused(lambda: land_state.read_record(tmp_path))
    assert error.code == 2 and str(error) == f'{path} has version 2; this sessions.py reads version 1.'


def test_write_none_deletes(tmp_path):
    land_state.write_record(tmp_path, sample())
    land_state.write_record(tmp_path, None)
    assert not record_path(tmp_path).exists()
    land_state.write_record(tmp_path, None)  # absent: nothing to do
    assert land_state.read_record(tmp_path) is None


def test_delete_held_retried_then_75(tmp_path, monkeypatch):
    land_state.write_record(tmp_path, sample())
    pauses = []
    real = os.remove

    def held(path):  # the record alone: an absent earlier name's record (removed first, T3-N1) is no file to hold
        if Path(path) == record_path(tmp_path):
            raise PermissionError(13, 'held')
        real(path)

    monkeypatch.setattr(land_state.os, 'remove', held)
    monkeypatch.setattr(land_state.time, 'sleep', pauses.append)
    error = refused(lambda: land_state.write_record(tmp_path, None))
    assert error.code == 75
    assert str(error) == f'open-batch.json held by another process: {record_path(tmp_path)}; run again.'
    assert pauses == [land_state.REPLACE_PAUSE_SECONDS] * (land_state.REPLACE_TRIES - 1)


def test_replace_retries_then_75(tmp_path, monkeypatch):
    land_state.write_record(tmp_path, sample())
    path = record_path(tmp_path)
    old = path.read_bytes()
    tries, pauses = [], []

    def held(source, target):
        tries.append(target)
        raise PermissionError(13, 'held')

    monkeypatch.setattr(land_state.os, 'replace', held)
    monkeypatch.setattr(land_state.time, 'sleep', pauses.append)
    error = refused(lambda: land_state.write_record(tmp_path, sample(number=2)))
    assert error.code == 75 and str(error) == f'open-batch.json held by another process: {path}; run again.'
    assert len(tries) == land_state.REPLACE_TRIES
    assert pauses == [land_state.REPLACE_PAUSE_SECONDS] * (land_state.REPLACE_TRIES - 1)
    assert path.read_bytes() == old and [entry.name for entry in path.parent.iterdir()] == [land_state.RECORD_NAME]


def test_replace_failing_once_then_written(tmp_path, monkeypatch):
    land_state.write_record(tmp_path, sample())
    tries, pauses = [], []

    def once(source, target):
        tries.append(target)
        if len(tries) == 1:
            raise PermissionError(13, 'held')
        REAL_REPLACE(source, target)

    monkeypatch.setattr(land_state.os, 'replace', once)
    monkeypatch.setattr(land_state.time, 'sleep', pauses.append)
    land_state.write_record(tmp_path, sample(number=2))
    assert land_state.read_record(tmp_path) == sample(number=2)
    assert len(tries) == 2 and pauses == [land_state.REPLACE_PAUSE_SECONDS]


@pytest.mark.parametrize('blocked', ['folder-create', 'temp-write'])
def test_record_write_refused_exit_2_names_path(tmp_path, blocked):
    folder = tmp_path / land_state.STATE_FOLDER
    if blocked == 'folder-create':
        folder.write_bytes(b'')  # a file where the folder goes
        named = folder
    else:
        named = folder / f'{land_state.RECORD_NAME}.{os.getpid()}.tmp'
        named.mkdir(parents=True)  # a folder where the temp file goes
    error = refused(lambda: land_state.write_record(tmp_path, sample()))
    assert error.code == 2 and str(named) in str(error)
    assert not record_path(tmp_path).is_file()


@pytest.mark.parametrize('case', ['none', 'other-plan', 'other-number', 'match'])
def test_this_batch(tmp_path, case):
    plan = tmp_path / 'plan.md'
    if case != 'none':
        land_state.write_record(tmp_path, sample(plan=land_state.plan_key(plan), number=1))
    asked = tmp_path / 'other.md' if case == 'other-plan' else plan
    number = 2 if case == 'other-number' else 1
    if case == 'match':
        assert land_state.this_batch(tmp_path, asked, number) == sample(plan=land_state.plan_key(plan))
        assert land_state.this_batch(tmp_path, asked) == sample(plan=land_state.plan_key(plan))
        return
    error = refused(lambda: land_state.this_batch(tmp_path, asked, number))
    assert error.code == 1
    if case == 'none':
        assert str(error) == 'No open batch: sessions.py land --open <plan> <n> first.'
    else:
        assert str(error) == f'Open batch is Batch 1 of {land_state.plan_key(plan)}: sessions.py land --status.'


# -- the landing lock -------------------------------------------------------------------------------


def held_text(pid, path, command='land plan.md 1'):
    return f'Landing in progress (pid {pid}, {command}): {path}. Run again when it ends.'


def test_live_pid_lock_75(tmp_path, monkeypatch):
    in_view(monkeypatch)
    path = plant_lock(tmp_path, os.getpid(), process_creation_time(os.getpid()))
    before = path.read_bytes()
    with pytest.raises(LandError) as raised:
        with land_state.land_lock(tmp_path, 'land plan.md 2', NOW):
            pytest.fail('the lock was taken')
    assert raised.value.code == 75 and str(raised.value) == held_text(os.getpid(), path)
    assert path.read_bytes() == before


def test_dead_pid_lock_taken_over(tmp_path, monkeypatch, capsys):
    in_view(monkeypatch)
    pid, start = ended_process()
    path = plant_lock(tmp_path, pid, start)
    with land_state.land_lock(tmp_path, 'land --accept plan.md 1', NOW):
        inside = json.loads(path.read_bytes())
    assert capsys.readouterr().out == (f'Took over the landing lock from pid {pid} (land plan.md 1, {STAMP}): '
                                       'it had ended.' + NL)
    assert inside == {'pid': os.getpid(), 'start': process_creation_time(os.getpid()),
                      'command': 'land --accept plan.md 1', 'time': STAMP, 'view': 'host'}
    assert not path.exists()


@pytest.mark.skipif(process_creation_time(os.getpid()) is None, reason='no process start times on this system')
def test_reused_pid_lock_taken_over(tmp_path, monkeypatch, capsys):
    in_view(monkeypatch)
    path = plant_lock(tmp_path, os.getpid(), process_creation_time(os.getpid()) + 10**9)
    with land_state.land_lock(tmp_path, 'land plan.md 1', NOW):
        assert json.loads(path.read_bytes())['pid'] == os.getpid()
    assert 'Took over the landing lock from pid' in capsys.readouterr().out
    assert not path.exists()


def test_out_of_view_lock_75(tmp_path, monkeypatch):
    """Final review F5: a same-view holder this run cannot judge (the Bash sandbox) is held; the line says so and names
    the way out, never "run again when it ends" (it may have ended)."""
    in_view(monkeypatch, False)
    pid, start = ended_process()
    path = plant_lock(tmp_path, pid, start)
    before = path.read_bytes()
    with pytest.raises(LandError) as raised:
        with land_state.land_lock(tmp_path, 'land plan.md 1', NOW):
            pytest.fail('the lock was taken')
    assert raised.value.code == 75
    assert str(raised.value) == (f'Landing lock {path} is held by pid {pid} (land plan.md 1), which this run cannot see '
                                 '(the Bash sandbox): run land outside the sandbox, or delete the lock only when no '
                                 'landing runs.')
    assert path.read_bytes() == before


@pytest.mark.parametrize('content, old', [(b'', False), (b'', True), (b'{"pid": ', True)],
                         ids=['empty-young', 'empty-old', 'unparsable-old'])
def test_empty_lock(tmp_path, monkeypatch, content, old):
    in_view(monkeypatch)
    path = lock_path(tmp_path)
    path.parent.mkdir()
    path.write_bytes(content)
    if old:
        past = time.time() - land_state.LOCK_EMPTY_SECONDS - 5
        os.utime(path, (past, past))
        with land_state.land_lock(tmp_path, 'land plan.md 1', NOW):
            assert json.loads(path.read_bytes())['pid'] == os.getpid()
        assert not path.exists()
        return
    with pytest.raises(LandError) as raised:
        with land_state.land_lock(tmp_path, 'land plan.md 1', NOW):
            pytest.fail('the lock was taken')
    assert raised.value.code == 75
    assert str(raised.value) == (f'Landing lock {path} is being written or broken: run again; remove it once no land '
                                 'runs.')
    assert path.read_bytes() == content


def test_lock_create_refused_exit_2(tmp_path, monkeypatch):
    path = lock_path(tmp_path)

    def refuse(name, flags, *rest):
        if Path(name).name == land_state.LOCK_NAME:
            raise PermissionError(13, 'refused')
        return REAL_OPEN(name, flags, *rest)

    monkeypatch.setattr(land_state.os, 'open', refuse)
    monkeypatch.setattr(land_state, 'LOCK_PENDING_SECONDS', 0.0)
    with pytest.raises(LandError) as raised:
        with land_state.land_lock(tmp_path, 'land plan.md 1', NOW):
            pytest.fail('the lock was taken')
    assert raised.value.code == 2 and str(raised.value).startswith(f'Cannot create the landing lock {path}: ')
    assert not path.exists()


@pytest.mark.parametrize('clears, seen', [(True, True), (True, False), (False, True)],
                         ids=['delete-completes', 'gone-before-the-look', 'stays-pending'])
def test_lock_delete_pending_retried(tmp_path, monkeypatch, clears, seen):
    """Windows: the last holder's lock still being deleted refuses a create with PermissionError; by the look for it, it
    may be gone."""
    monkeypatch.setattr(land_state, 'WINDOWS', True)
    path = plant_lock(tmp_path, os.getpid(), None)
    if not seen:
        path.unlink()
    pauses = []
    monkeypatch.setattr(land_state.time, 'sleep', pauses.append)
    if not clears:
        monkeypatch.setattr(land_state, 'LOCK_PENDING_SECONDS', 0.0)
    calls = []

    def pending(name, flags, *rest):
        if Path(name).name != land_state.LOCK_NAME:
            return REAL_OPEN(name, flags, *rest)
        calls.append(name)
        if clears and len(calls) == 2:
            path.unlink(missing_ok=True)  # the delete completed
            return REAL_OPEN(name, flags, *rest)
        raise PermissionError(13, 'delete pending')

    monkeypatch.setattr(land_state.os, 'open', pending)
    if clears:
        with land_state.land_lock(tmp_path, 'land plan.md 1', NOW):
            assert json.loads(path.read_bytes())['command'] == 'land plan.md 1'
        assert pauses == [land_state.LOCK_PAUSE_SECONDS] and not path.exists()
        return
    error = refused(lambda: land_state.land_lock(tmp_path, 'land plan.md 1', NOW).__enter__())
    assert error.code == 75 and str(path) in str(error)


def test_lost_take_over_race_held_75(tmp_path, monkeypatch, capsys):
    """A take-over happens once: another run that took the freed lock first holds it, even when it too has ended. The
    take-over line is printed only by the run that then holds the lock."""
    in_view(monkeypatch)
    (first, first_start), (second, second_start) = ended_process(), ended_process()
    path = plant_lock(tmp_path, first, first_start)
    calls = []

    def racing(name, flags, *rest):
        if Path(name).name == land_state.LOCK_NAME:
            calls.append(name)
            if len(calls) == 2:
                plant_lock(tmp_path, second, second_start, 'land plan.md 2')
        return REAL_OPEN(name, flags, *rest)

    monkeypatch.setattr(land_state.os, 'open', racing)
    error = refused(lambda: land_state.land_lock(tmp_path, 'land plan.md 1', NOW).__enter__())
    assert error.code == 75 and str(error) == held_text(second, path, 'land plan.md 2')
    assert 'Took over' not in capsys.readouterr().out


def test_take_over_never_removes_a_newer_lock(tmp_path, monkeypatch, capsys):
    """Another run took the dead holder's lock over while this one judged it: its new lock is not removed."""
    in_view(monkeypatch)
    dead, start = ended_process()
    path = plant_lock(tmp_path, dead, start)
    newer = []

    def judged_meanwhile(pid, start):
        path.unlink()
        newer.append(plant_lock(tmp_path, os.getpid(), process_creation_time(os.getpid()), 'land plan.md 2'))
        return land_state.State.GONE

    patch_all(monkeypatch, 'process_state', judged_meanwhile)
    error = refused(lambda: land_state.land_lock(tmp_path, 'land plan.md 1', NOW).__enter__())
    assert error.code == 75 and str(error) == held_text(os.getpid(), path, 'land plan.md 2')
    assert json.loads(path.read_bytes())['command'] == 'land plan.md 2' and 'Took over' not in capsys.readouterr().out


class BodyFailed(Exception):
    pass


def test_lock_released_after_error(tmp_path, monkeypatch):
    with pytest.raises(BodyFailed):
        with land_state.land_lock(tmp_path, 'land plan.md 1', NOW):
            assert lock_path(tmp_path).exists()
            raise BodyFailed
    assert not lock_path(tmp_path).exists()


def test_lock_kept_when_another_holds_it(tmp_path, monkeypatch):
    with land_state.land_lock(tmp_path, 'land plan.md 1', NOW):
        lock_path(tmp_path).unlink()
        other = plant_lock(tmp_path, os.getpid() + 1, 12345, 'land plan.md 2').read_bytes()
    assert lock_path(tmp_path).read_bytes() == other


@pytest.mark.parametrize('frees', [True, False], ids=['reader-done', 'reader-stays'])
def test_release_retried_while_a_reader_holds_the_lock(tmp_path, monkeypatch, frees):
    """Windows: a run reading the lock as this one releases it makes the remove fail (no FILE_SHARE_DELETE)."""
    pauses, removes = [], []

    def being_read(path):
        removes.append(path)
        if not frees or len(removes) == 1:
            raise PermissionError(13, 'being read')
        REAL_REMOVE(path)

    with land_state.land_lock(tmp_path, 'land plan.md 1', NOW):
        monkeypatch.setattr(land_state.os, 'remove', being_read)
        monkeypatch.setattr(land_state.time, 'sleep', pauses.append)
    assert lock_path(tmp_path).exists() is not frees  # still held at the end: left for a later run to take over
    tries = 2 if frees else land_state.REPLACE_TRIES
    assert len(removes) == tries and pauses == [land_state.REPLACE_PAUSE_SECONDS] * (tries - 1)


def test_lock_clears_stray_temp_records(tmp_path):
    """A run killed between its temp write and the replace left open-batch.json.<pid>.tmp. Readers never look at it;
    the next run to hold the lock (so no write is in flight) removes it."""
    folder = tmp_path / land_state.STATE_FOLDER
    land_state.write_record(tmp_path, sample())
    stray = folder / f'{land_state.RECORD_NAME}.99999.tmp'
    stray.write_bytes(b'{')
    kept = folder / 'notes.txt'
    kept.write_bytes(b'x')
    assert land_state.read_record(tmp_path) == sample()
    with land_state.land_lock(tmp_path, 'land plan.md 1', NOW):
        assert not stray.exists()
    assert kept.exists() and land_state.read_record(tmp_path) == sample()


@pytest.mark.parametrize('fault', [OSError(5, 'denied'), TypeError('a changed signature')], ids=['os-error', 'other'])
def test_judge_fault(tmp_path, monkeypatch, fault):
    """The OS could not say whether the holder runs: held. Any other fault is a bug and is raised, never hidden."""
    def broken(pid, *args, **options):
        raise fault

    patch_all(monkeypatch, 'owner_in_view', broken)
    pid, start = ended_process()
    path = plant_lock(tmp_path, pid, start)
    if isinstance(fault, OSError):
        error = refused(lambda: land_state.land_lock(tmp_path, 'land plan.md 2', NOW).__enter__())
        assert error.code == 75 and str(error) == held_text(pid, path)
    else:
        with pytest.raises(TypeError):
            land_state.land_lock(tmp_path, 'land plan.md 2', NOW).__enter__()
    assert path.exists()


# -- pid views: a lock from another PID namespace (Linux Bash sandbox) ------------------------------


OTHER_VIEW = 'pid:[4026532001]'


def other_view_text(path, pid, command='land plan.md 1'):
    return (f'Landing lock {path} is held from another pid view (pid {pid}, {command}): delete it only when no '
            'landing runs in the other view.')


@pytest.mark.parametrize('ended', [False, True], ids=['live', 'dead'])
def test_other_view_lock_held_75(tmp_path, monkeypatch, capsys, ended):
    """Its pid means nothing in this view (spec G2, review I1): held even when that pid reads gone here."""
    in_view(monkeypatch)
    pid, start = ended_process() if ended else (os.getpid(), process_creation_time(os.getpid()))
    path = plant_lock(tmp_path, pid, start, view=OTHER_VIEW)
    before = path.read_bytes()
    error = refused(lambda: land_state.land_lock(tmp_path, 'land plan.md 2', NOW).__enter__())
    assert error.code == 75 and str(error) == other_view_text(path, pid)
    assert path.read_bytes() == before and 'Took over' not in capsys.readouterr().out


@pytest.mark.parametrize('view', ['host', OTHER_VIEW], ids=['this-run-host', 'this-run-other'])
def test_lock_without_view_read_as_host(tmp_path, monkeypatch, view):
    in_view(monkeypatch)
    this_view(monkeypatch, view)
    pid, start = ended_process()
    path = plant_lock(tmp_path, pid, start, view=None)
    if view == 'host':
        with land_state.land_lock(tmp_path, 'land plan.md 2', NOW):
            assert json.loads(path.read_bytes())['view'] == 'host'
        return
    error = refused(lambda: land_state.land_lock(tmp_path, 'land plan.md 2', NOW).__enter__())
    assert error.code == 75 and str(error) == other_view_text(path, pid)


@pytest.mark.parametrize('platform, answer, expected', [
    ('linux', 'pid:[4026531836]', 'pid:[4026531836]'),
    ('linux', OSError(2, 'no /proc'), 'host'),
    ('win32', 'never read', 'host')], ids=['linux', 'linux-no-proc', 'windows'])
def test_pid_view(platform, answer, expected):
    asked = []

    def readlink(path):
        asked.append(path)
        if isinstance(answer, OSError):
            raise answer
        return answer

    assert REAL_PID_VIEW(platform, readlink) == expected
    assert asked == ([] if platform == 'win32' else ['/proc/self/ns/pid'])


# -- lanes, names, lines ----------------------------------------------------------------------------


def test_lane_tree_by_branch(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch)
    assert land_state.lane_branch('a1') == 'worktree-agent-a1'
    assert land_state.lane_tree(repo.main, 'a1') == repo.lanes['a1'].resolve()
    assert land_state.lane_tree(repo.main, 'a2') == repo.lanes['a2'].resolve()
    assert land_state.lane_tree(repo.main, 'zz') is None


def test_lane_repo_plan_is_one_batch(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch, agents=())
    checked = check_plan(repo.main, repo.main / 'plan.md')
    assert checked.parse_refusals == [] and [batch.members for batch in checked.batches] == [('1', '2')]
    assert [[span.path for span in task.files] for task in checked.tasks] == [
        ['tools/alpha.py', 'tools/tests/test_alpha.py'], ['tools/beta.py', 'tools/tests/test_beta.py']]


def _hook_value(tree, name):
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name
                                                for target in node.targets):
            return node.value
    raise AssertionError(f'hooks/worktree-create.py has no {name}')


def test_agent_name_matches_hook():
    hook = Path(__file__).resolve().parents[3] / 'hooks' / 'worktree-create.py'
    tree = ast.parse(hook.read_text(encoding='utf-8'))
    name = _hook_value(tree, 'NAME')
    assert isinstance(name, ast.Call) and name.args[0].value == land_state.AGENT_NAME.pattern
    assert _hook_value(tree, 'BRANCH_PREFIX').value == sessions_worktrees.BRANCH_PREFIX
    assert land_state.AGENT_NAME.fullmatch(sessions_worktrees.AGENT_PREFIX + 'a1')
    assert not land_state.AGENT_NAME.fullmatch(sessions_worktrees.AGENT_PREFIX + 'a/b')


def test_lines():
    assert land_state.batch_line(sample()) == 'Batch 1: BASE base1; snapshot 0123456789abcdef'
    landing = Landing('b1', 'h1', 'r1', 'PASS root', STAMP)
    assert land_state.landing_line('2a', landing) == 'Task 2a: landed b1..h1; rebased r1 -> h1; tests: PASS root'


# -- an earlier product name's folder (the rename of the product) -------------------------------------------------

def _old_record(tmp_path, monkeypatch):
    """A record an earlier name's run left: the state folder names are neutral, the record is real."""
    monkeypatch.setattr(land_state, 'STATE_FOLDER', 'newname')
    monkeypatch.setattr(land_state, 'OLD_STATE_FOLDER', 'oldname')
    old = tmp_path / 'oldname' / land_state.RECORD_NAME
    old.parent.mkdir()
    old.write_bytes((json.dumps({'version': 1, **json.loads(json.dumps(sample(), default=vars))}) + NL).encode('utf-8'))
    return old


def test_old_land_record_read_when_the_new_folder_has_none(tmp_path, monkeypatch):
    _old_record(tmp_path, monkeypatch)
    assert land_state.read_record(tmp_path) == sample()


def test_the_next_write_retires_the_old_land_record(tmp_path, monkeypatch):
    old = _old_record(tmp_path, monkeypatch)
    changed = sample(number=7)
    land_state.write_record(tmp_path, changed)
    assert not old.exists() and (tmp_path / 'newname' / land_state.RECORD_NAME).is_file()
    assert land_state.read_record(tmp_path) == changed


def test_deleting_the_land_record_deletes_the_old_one_too(tmp_path, monkeypatch):
    old = _old_record(tmp_path, monkeypatch)
    land_state.write_record(tmp_path, None)
    assert not old.exists() and land_state.read_record(tmp_path) is None


def _write_record(path, record):
    path.parent.mkdir(exist_ok=True)
    path.write_bytes((json.dumps({'version': 1, **json.loads(json.dumps(record, default=vars))}) + NL).encode('utf-8'))


def test_both_land_records_the_new_one_wins(tmp_path, monkeypatch):
    _old_record(tmp_path, monkeypatch)
    _write_record(tmp_path / 'newname' / land_state.RECORD_NAME, sample(number=7))
    assert land_state.read_record(tmp_path) == sample(number=7)


def test_a_failed_write_keeps_the_old_land_record(tmp_path, monkeypatch):
    """The new record is written before the old one goes: a failed write leaves the open batch readable."""
    old = _old_record(tmp_path, monkeypatch)

    def full(_descriptor):
        raise OSError(28, 'No space left on device')

    with monkeypatch.context() as patched:
        patched.setattr(land_state.os, 'fsync', full)
        with pytest.raises(LandError):
            land_state.write_record(tmp_path, sample(number=7))
    assert old.is_file() and land_state.read_record(tmp_path) == sample()


def test_a_failed_close_never_brings_the_old_land_record_back(tmp_path, monkeypatch):
    """T3-N1: a close removes the earlier name's record first, then the new one: a failed remove of the new one leaves
    it the open batch, never the old one come back to life. A normal close removes both."""
    old = _old_record(tmp_path, monkeypatch)
    new = tmp_path / 'newname' / land_state.RECORD_NAME
    _write_record(new, sample(number=7))
    real = land_state._remove

    def held(path):
        if path == new:
            raise OSError(5, 'Input/output error')  # not EACCES: no PermissionError retries
        real(path)

    with monkeypatch.context() as patched:
        patched.setattr(land_state, '_remove', held)
        with pytest.raises(LandError):
            land_state.write_record(tmp_path, None)
    assert not old.exists() and land_state.read_record(tmp_path) == sample(number=7)
    land_state.write_record(tmp_path, None)
    assert not new.exists() and not old.exists() and land_state.read_record(tmp_path) is None
