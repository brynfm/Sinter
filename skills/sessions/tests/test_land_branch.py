"""sessions_land_branch.land_branch (j353 T6, Pi sessions spec D3 Landing): `land --branch pi/<role> --commit <sha>`
lands one commit of a joined Pi session's branch on main from a temporary landing tree (rebase onto main, protected
paths, private names, targeted tests, merge --ff-only), the role's record written ahead under the batch landing lock;
the Pi branch and its live tree untouched. Repos under tmp_path only (land_stays_in_tmp); the runner is a test
function, never testing.py; a names list is an invented word in the tmp main tree."""
import json
import os
import shutil
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

import sessions
import sessions_land_branch as branch_land
import sessions_land_escape as land_escape
import sessions_land_new_tests as land_new_tests
import sessions_land_run as land_run
import sessions_land_state as land_state
import sessions_store as store
from helpers import NOW, git, patch_all
from land_helpers import (COUNTED, NL, commit, edit, git_ok, land, lane_repo, land_stays_in_tmp, new_test_counter,
                          plant_lock)
from sessions_base import process_creation_time
from sessions_land_state import LandError

ROLE = 'builder'
BRANCH = 'pi/' + ROLE
OTHER_HARNESS = 'antigravity:helper'  # on the externals list, but no Pi role: pi/helper is refused
PASSED = 'total 3 passed'
STAMP = NOW.isoformat(timespec='seconds')
DB_STAMP = NOW.strftime('%Y-%m-%dT%H:%M:%SZ')
WORD = 'Zorblat'  # invented: the tmp main tree's names list
IGNORED = ('.claude/session-roles/', '.claude/worktrees/', 'temp/')  # as a project ignores them: db, trees, outputs
USAGE_LINE = ('sessions.py land --branch <pi/role|j<N>|worktree-agent-id> --commit <sha> [--protected-ok] [--ok d<N>] '
              '[--tests on|off]')
PROTECTED = ('.pi/settings.json', '.agents/skills/x.md', '.gemini/settings.json', 'AGENTS.md', 'tools/AGENTS.md',
             'hooks/guard.py', 'CLAUDE.md', '.claude/settings.json', '.gitignore', '.claude/tests.json',
             'settings/shared.json', 'rules/x.md', 'mods/board/hooks/x.py', 'docs/CLAUDE.md',  # dev note 2
             '.mcp.json', 'app/.mcp.json', '.vscode/tasks.json', '.husky/post-merge', '.githooks/pre-push',
             'GEMINI.md', '.pre-commit-config.yaml', 'lefthook.yml', '.lefthook-local.toml', '.lefthook/pre-commit/x.sh')
LINES = tuple(f'l{number}' for number in range(1, 9))  # a file whose hunks keep 3 lines of context


@pytest.fixture(autouse=True)
def stays_in_tmp(tmp_path, monkeypatch):
    land_stays_in_tmp(tmp_path, monkeypatch)


@pytest.fixture(autouse=True)
def host_view(monkeypatch):
    """This run's pid view is faked: no test reads /proc, and every system answers alike."""
    patch_all(monkeypatch, 'pid_view', lambda: 'host', raising=False)


@dataclass
class PiRepo:
    main: Path
    tree: Path  # the Pi session's live tree: .claude/worktrees/pi-<role> on pi/<role>
    env: dict[str, str]
    start: str  # main's head when the Pi branch was made


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """lane_repo's main tree (no lanes) with a .gitignore committed, pi:<role> and OTHER_HARNESS on the externals
    list, the Pi tree made from main as join makes it."""
    base = lane_repo(tmp_path, monkeypatch, agents=(), more=_with_pi_tree)
    main = base.main
    with sessions._writing(main) as conn:
        for name in ('pi:' + ROLE, OTHER_HARNESS):
            store.add_external(conn, name, DB_STAMP)
    return PiRepo(main, main / '.claude' / 'worktrees' / ('pi-' + ROLE), base.env, base.base)


def _with_pi_tree(main):
    (main / '.gitignore').write_bytes((NL.join(IGNORED) + NL).encode())
    git_ok(main, 'add', '.gitignore')
    commit(main, 'ignore')
    git_ok(main, 'worktree', 'add', '-q', '.claude/worktrees/pi-' + ROLE, '-b', BRANCH)


class Killed(Exception):
    """Stands for the process killed mid-way."""


def killed():
    raise Killed()


def pi_commit(repo, path='tools/alpha.py', text='pi', message='pi work'):
    edit(repo.tree, path, text + NL)
    return commit(repo.tree, message)


def main_commit(repo, path='tools/beta.py', text='main moved', message='main moved'):
    edit(repo.main, path, text + NL)
    return commit(repo.main, message)


def content(folder, path):
    return (Path(folder) / path).read_bytes().decode('utf-8')


def head_of(folder):
    return git_ok(folder, 'rev-parse', 'HEAD')


def common(repo):
    return land_state.common_dir(repo.main)


def record_file(repo):
    return branch_land.branch_record_path(common(repo), ROLE)


def stored(repo):
    path = record_file(repo)
    return json.loads(path.read_bytes()) if path.exists() else None


def temps(repo):
    """Temp files left beside the role records."""
    folder = record_file(repo).parent
    return sorted(path.name for path in folder.glob('*.tmp')) if folder.is_dir() else []


def trees(repo):
    """The repo's worktree folders, as git lists them, resolved."""
    listed = git_ok(repo.main, 'worktree', 'list', '--porcelain')
    return [Path(line[len('worktree '):]).resolve() for line in listed.splitlines() if line.startswith('worktree ')]


def only_main_and_pi(repo):
    return trees(repo) == [repo.main.resolve(), repo.tree.resolve()]


def status(folder):
    ran = subprocess.run(['git', '-C', str(folder), '--no-optional-locks', 'status', '--porcelain=v1', '-z',
                          '--untracked-files=all'], capture_output=True)
    assert ran.returncode == 0, ran.stderr
    return ran.stdout


def main_state(repo):
    """What a refused landing leaves as it was: main's HEAD and status, the role's record bytes, the worktrees."""
    path = record_file(repo)
    return head_of(repo.main), status(repo.main), path.read_bytes() if path.exists() else None, trees(repo)


def pi_state(repo):
    """The Pi session's side: its branch tip, its tree's HEAD ref and status, every file under its tools/."""
    files = {path.relative_to(repo.tree).as_posix(): path.read_bytes()
             for path in sorted((repo.tree / 'tools').rglob('*')) if path.is_file()}
    return (git_ok(repo.main, 'rev-parse', 'refs/heads/' + BRANCH), git_ok(repo.tree, 'symbolic-ref', 'HEAD'),
            status(repo.tree), files)


def subjects(repo):
    return git_ok(repo.main, 'log', '--format=%s', 'HEAD').splitlines()


def passing(tree, since, output, env):
    return 0, PASSED


def never(tree, since, output, env):
    raise AssertionError('the runner ran')


def landed(repo, sha, branch=BRANCH, protected_ok=False, runner=passing, tests='on'):
    return branch_land.land_branch(repo.main.resolve(), branch, sha, repo.env, NOW, protected_ok, runner, tests=tests)


def refused(repo, sha, code=1, branch=BRANCH, protected_ok=False, runner=never):
    """The LandError text; main's HEAD, status, the role's record bytes and the worktrees as before."""
    before = main_state(repo)
    with pytest.raises(LandError) as caught:
        landed(repo, sha, branch, protected_ok, runner)
    assert caught.value.code == code, str(caught.value)
    assert main_state(repo) == before
    return str(caught.value)


@pytest.mark.parametrize('message, noted', [
    ('the page fixes its title', True), ('add a prefix to the title', False),
    ('fix the title\n\nEscape: use', False)])
def test_landed_fix_without_a_stage_gets_a_note(repo, message, noted):
    edit(repo.tree, 'tools/alpha.py', 'pi' + NL)
    lines = landed(repo, commit(repo.tree, message))
    assert any('names no stage' in line for line in lines) is noted, lines


@pytest.mark.parametrize('message, answer, said', [
    ('nine tests', COUNTED, '9 new tests for 1 new code files; 5 pass without a reason'),
    ('nine tests\n\nA body.\nNew-tests: a gate, each row its own hole', COUNTED, 'a gate, each row its own hole'),
    ('five tests', {'flags': []}, None),
    ('a counter that breaks', 'no answer', 'New tests not counted: JSONDecodeError.'),
    ('a counter of another kind', {'flags': [1]}, 'New tests not counted: TypeError.')])
def test_more_new_tests_than_the_limit_land_only_with_a_written_reason(repo, message, answer, said):
    new_test_counter(repo, answer)
    edit(repo.main, '.claude/tests.json', '{}')
    commit(repo.main, 'a map')
    edit(repo.tree, 'tools/alpha.py', 'pi' + NL)
    sha = commit(repo.tree, message)
    if answer == COUNTED and 'New-tests' not in message:
        assert said in refused(repo, sha)
    else:
        lines = landed(repo, sha)
        assert [said in line for line in lines if 'ew tests' in line] == ([True] if said else []), lines


def test_a_counter_whose_git_hangs_does_not_hold_the_landing(tmp_path, monkeypatch):
    runner, pid = tmp_path / 'testing.py', tmp_path / 'pid'
    (tmp_path / '.claude').mkdir()
    (tmp_path / '.claude' / 'tests.json').write_text('{}', encoding='utf-8')
    runner.write_text(NL.join([
        'import subprocess, sys, time', 'from pathlib import Path',
        "hung = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'], stdout=sys.stdout)",
        f'Path({str(pid)!r}).write_text(str(hung.pid))', 'time.sleep(60)']), encoding='utf-8')
    monkeypatch.setattr(land_new_tests, 'SECONDS', 3)
    try:
        assert land_new_tests.new_tests_checked(tmp_path, 'a', 'b', BRANCH, runner, {}) == [
            'New tests not counted: TimeoutExpired.']
    finally:
        if pid.exists():  # a slow machine may be stopped before it
            os.kill(int(pid.read_text()), signal.SIGTERM)  # gone already, had the call waited for it: an error here


def test_note_that_cannot_ask_git_leaves_the_landing_as_it_is(repo, monkeypatch):
    def slow(*args, **options):
        raise LandError(2, 'git log ran past 60 s')
    monkeypatch.setattr(land_escape, 'run_git', slow)
    edit(repo.tree, 'tools/alpha.py', 'pi' + NL)
    sha = commit(repo.tree, 'fix the title')
    assert sha in landed(repo, sha)[-1]


def spy_merge(monkeypatch, before=None, after=None):
    """Main's `merge` runs, recorded as (folder, args); `before` runs in place of the merge's start, `after` once git's
    merge has returned. Wraps land_stays_in_tmp's guard."""
    real = land_state.run_git
    calls = []

    def run_git(folder, *args, **options):
        merging = 'merge' in args
        if merging:
            calls.append((Path(folder).resolve(), args))
            if before is not None:
                before()
        ran = real(folder, *args, **options)
        if merging and after is not None:
            after()
        return ran
    patch_all(monkeypatch, 'run_git', run_git)
    return calls, real


def said(capsys):
    return capsys.readouterr().out


# -- which branch and commit ------------------------------------------------------------------------


@pytest.mark.parametrize('branch', ['pi/ghost', 'pi/Bad_Role', 'pi/builder/x', 'refs/heads/pi/builder', 'pi:builder',
                                    'feature/x', 'worktree-agent-a1', 'pi/helper'])
def test_branch_must_be_pi_role_on_list(repo, branch):
    sha = pi_commit(repo)
    if branch in ('pi/ghost', 'feature/x', 'pi/helper'):
        git_ok(repo.main, 'branch', branch, sha)  # the branch there, at the Pi commit: refused for its name alone
    assert branch in refused(repo, sha, branch=branch)


@pytest.mark.parametrize('branch', ['main', 'refs/heads/main', 'HEAD', 'origin/main'])
def test_main_refused(repo, branch):
    sha = main_commit(repo)  # the commit is on main: the branch alone refuses
    assert branch in refused(repo, sha, branch=branch)


@pytest.mark.parametrize('case', ['on main', 'other branch', 'no such commit', 'short', 'branch name', 'option',
                                  'expression'])
def test_commit_must_be_on_branch(repo, case):
    """A full sha reachable from pi/<role> only; a full sha elsewhere -> 1; anything else (never an option or a rev
    expression handed to git) -> 2."""
    sha = pi_commit(repo)
    if case == 'on main':
        given = main_commit(repo)
    elif case == 'other branch':
        given = git_ok(repo.main, 'commit-tree', repo.start + '^{tree}', '-p', repo.start, '-m', 'side')
        git_ok(repo.main, 'branch', 'side', given)
    elif case == 'no such commit':
        given = 'e' * 40
    else:
        given = {'short': sha[:12], 'branch name': BRANCH, 'option': '--all', 'expression': sha + '^0'}[case]
    code = 1 if case in ('on main', 'other branch', 'no such commit') else 2
    text = refused(repo, given, code)
    if code == 1:
        assert given in text and BRANCH in text


# -- a landing -------------------------------------------------------------------------------------


def test_lands_in_temp_tree_ff_only(repo, tmp_path, monkeypatch):
    sha = pi_commit(repo)
    moved = main_commit(repo)  # main moved after the Pi branch was made: a real rebase
    merged, _ = spy_merge(monkeypatch)
    seen = []

    def runner(tree, since, output, env):
        tree = Path(tree).resolve()
        detached = git(tree, 'symbolic-ref', '-q', 'HEAD').returncode != 0
        seen.append((tree, since, head_of(tree), detached, trees(repo)))
        return 0, PASSED
    lines = landed(repo, sha, runner=runner)
    head = head_of(repo.main)
    assert git_ok(repo.main, 'rev-list', '--parents', '-n', '1', head).split() == [head, moved]  # no merge commit
    assert head != sha  # rebased in the landing tree, never the Pi commit itself
    assert (content(repo.main, 'tools/alpha.py'), content(repo.main, 'tools/beta.py')) == ('pi' + NL, 'main moved' + NL)
    [(tree, since, at, detached, listed)] = seen
    assert (since, at, detached) == (moved, head, True)  # tests ran on the rebased commit, detached
    assert tree not in (repo.main.resolve(), repo.tree.resolve()) and tree.is_relative_to(tmp_path.resolve())
    assert tree in listed and tree == branch_land.landing_tree_path(common(repo), ROLE).resolve()  # ruling 8
    assert not tree.exists() and only_main_and_pi(repo)  # the landing tree removed after
    [(where, args)] = merged
    assert where == repo.main.resolve() and '--ff-only' in args and 'merge.autoStash=false' in args
    record = stored(repo)
    assert (record['landed'], record['pending']) == ([sha], None) and temps(repo) == []
    assert land_run.SKIP_NOTE in lines and sha in lines[-1] and head in lines[-1]
    assert git_ok(repo.main, 'status', '--porcelain', '--untracked-files=no') == ''


def test_pi_branch_and_tree_untouched(repo):
    sha = pi_commit(repo)
    later = pi_commit(repo, 'tools/tests/test_alpha.py', 'later', 'later work')  # the Pi session kept working
    (repo.tree / 'tools' / 'beta.py').write_bytes(('unsaved' + NL).encode())  # uncommitted, in its live tree
    (repo.tree / 'tools' / 'notes.txt').write_bytes(('new' + NL).encode())  # untracked there
    main_commit(repo)
    before = pi_state(repo)
    landed(repo, sha)
    assert pi_state(repo) == before and before[0] == later
    assert content(repo.main, 'tools/alpha.py') == 'pi' + NL
    assert content(repo.main, 'tools/tests/test_alpha.py') == 'x = 1' + NL  # the later commit stays out


def test_update_refs_config_leaves_pi_branch(repo):
    """Review M1: a user's rebase.updateRefs=true moves a branch no tree has checked out (pi/<role>, its session
    stopped) to the landing tree's rebased tip; the landing rebase turns it off."""
    sha = pi_commit(repo)
    main_commit(repo)
    git_ok(repo.tree, 'checkout', '-q', '--detach')  # pi/builder checked out in no tree
    git_ok(repo.main, 'config', 'rebase.updateRefs', 'true')
    landed(repo, sha)
    assert git_ok(repo.main, 'rev-parse', 'refs/heads/' + BRANCH) == sha and head_of(repo.main) != sha


def test_tests_fail_no_merge(repo, monkeypatch):
    sha = pi_commit(repo)
    main_commit(repo)
    merged, _ = spy_merge(monkeypatch)
    ran = []

    def runner(tree, since, output, env):
        ran.append(tree)
        return 1, 'total 1 failed'
    text = refused(repo, sha, 1, runner=runner)  # nothing written, the landing tree gone
    assert len(ran) == 1 and merged == [] and text.startswith(BRANCH + ': ')  # review M7: no `Task pi/<role>`


def test_same_sha_twice_refused_as_landed(repo):
    """Spec D3: a later Pi write built from pre-rebase content never reaches main through a second land of an unchanged
    commit."""
    sha = pi_commit(repo)
    main_commit(repo)
    landed(repo, sha)
    later = pi_commit(repo, 'tools/tests/test_alpha.py', 'later', 'later work')  # built on the pre-rebase commit
    main_commit(repo, 'tools/beta.py', 'main again', 'main again')
    assert sha in refused(repo, sha)
    landed(repo, later)
    assert (subjects(repo).count('pi work'), subjects(repo).count('later work')) == (1, 1)
    assert content(repo.main, 'tools/tests/test_alpha.py') == 'later' + NL
    assert stored(repo)['landed'] == [later]  # sha landed through later (review M11)


def test_killed_after_merge_rerun_finishes_once(repo, monkeypatch):
    sha = pi_commit(repo)
    moved = main_commit(repo)
    _, real = spy_merge(monkeypatch, after=killed)
    with pytest.raises(Killed):
        landed(repo, sha)
    patch_all(monkeypatch, 'run_git', real)
    head = head_of(repo.main)
    assert head != moved and git_ok(repo.main, 'rev-parse', head + '^') == moved  # the merge happened
    record = stored(repo)
    assert (record['landed'], record['pending']) == ([], {'sha': sha, 'head': head, 'base': moved, 'at': STAMP})
    lines = landed(repo, sha, runner=never)
    assert head_of(repo.main) == head and sha in lines[-1] and head in lines[-1]
    record = stored(repo)
    assert (record['landed'], record['pending']) == ([sha], None)
    assert subjects(repo).count('pi work') == 1 and only_main_and_pi(repo)
    refused(repo, sha)  # finished once: a third run is a second landing of the same sha


def test_killed_before_merge_rerun_lands(repo, monkeypatch):
    sha = pi_commit(repo)
    moved = main_commit(repo)
    _, real = spy_merge(monkeypatch, before=killed)
    with pytest.raises(Killed):
        landed(repo, sha)
    patch_all(monkeypatch, 'run_git', real)
    assert head_of(repo.main) == moved
    record = stored(repo)
    assert record['landed'] == [] and (record['pending']['sha'], record['pending']['at']) == (sha, STAMP)
    assert record['pending']['base'] == moved  # ruling 2: main at the base -> it never merged: landed fresh
    landed(repo, sha)
    head = head_of(repo.main)
    assert git_ok(repo.main, 'rev-parse', head + '^') == moved and content(repo.main, 'tools/alpha.py') == 'pi' + NL
    record = stored(repo)
    assert (record['landed'], record['pending']) == ([sha], None)
    assert subjects(repo).count('pi work') == 1 and only_main_and_pi(repo)


def test_killed_after_merge_main_went_on_rerun_marks_landed(repo, monkeypatch):
    """Ruling 2: main past the pending merge result (holds it) -> landed, pending cleared; no tests, no merge."""
    sha = pi_commit(repo)
    main_commit(repo)
    _, real = spy_merge(monkeypatch, after=killed)
    with pytest.raises(Killed):
        landed(repo, sha)
    patch_all(monkeypatch, 'run_git', real)
    merged = head_of(repo.main)
    later = main_commit(repo, 'tools/beta.py', 'main again', 'main again')  # main went on past the landing
    lines = landed(repo, sha, runner=never)
    assert head_of(repo.main) == later and sha in lines[-1] and merged in lines[-1]
    record = stored(repo)
    assert (record['landed'], record['pending']) == ([sha], None)
    assert subjects(repo).count('pi work') == 1 and only_main_and_pi(repo)


def test_pending_main_elsewhere_refused_naming_record(repo, monkeypatch):
    """Dev note 3: pending set, main neither holding its result nor at its base -> refused naming the record; never
    guessed, nothing written."""
    sha = pi_commit(repo)
    main_commit(repo)
    _, real = spy_merge(monkeypatch, before=killed)
    with pytest.raises(Killed):
        landed(repo, sha)
    patch_all(monkeypatch, 'run_git', real)
    main_commit(repo, 'tools/beta.py', 'main again', 'main again')  # main moved after the killed run
    text = refused(repo, sha)
    assert str(record_file(repo)) in text and stored(repo)['pending']['sha'] == sha
    assert 'null' in text  # review M4: how to clear the record once the owner judged it


@pytest.mark.parametrize('left', ['changed by the landing', 'elsewhere'])
def test_killed_mid_merge_half_written_refused(repo, monkeypatch, left):
    """Dev change 2, review M2: pending set, main at its base, a path the landing changes dirty in main (a killed
    checkout's half-written file, or the user's edit) -> refused 2 naming it and the record, nothing restored or
    written; a dirty path the landing leaves alone -> landed fresh."""
    sha = pi_commit(repo)
    main_commit(repo)
    _, real = spy_merge(monkeypatch, before=killed)
    with pytest.raises(Killed):
        landed(repo, sha)
    patch_all(monkeypatch, 'run_git', real)
    path = 'tools/alpha.py' if left == 'changed by the landing' else 'tools/gamma.py'
    (repo.main / path).write_bytes(('half' + NL).encode())
    if left == 'elsewhere':
        landed(repo, sha)
        assert content(repo.main, 'tools/alpha.py') == 'pi' + NL and stored(repo)['pending'] is None
    else:
        text = refused(repo, sha, 2)
        assert path in text and str(record_file(repo)) in text and 'half-written' in text
        assert 'commit or stash' in text and '"pending" to null' in text  # T6-N3: the way out of own edits
        assert stored(repo)['pending']['sha'] == sha
    assert content(repo.main, path) == 'half' + NL


def test_main_status_failure_writes_no_pending(repo, monkeypatch):
    """Review M3: main's status is read before the pending landing is written: git status failing there leaves no
    record (a pending with no merge would stop the next run once main moves)."""
    sha = pi_commit(repo)
    real = land_state.run_git
    ran = []
    main = repo.main.resolve()

    def run_git(folder, *args, **options):
        if ran and 'status' in args and Path(folder).resolve() == main:
            return subprocess.CompletedProcess(args, 128, b'', b'fatal: index unreadable')
        return real(folder, *args, **options)
    patch_all(monkeypatch, 'run_git', run_git)

    def runner(tree, since, output, env):
        ran.append(tree)
        return 0, PASSED
    with pytest.raises(LandError) as caught:
        landed(repo, sha, runner=runner)
    assert caught.value.code == 2 and stored(repo) is None and head_of(repo.main) == repo.start


def test_main_tree_changed_during_tests_refused(repo):
    """Review M8, ruling 5 (land_lane's snapshot rule): main's tree changed while the tests ran -> refused 1, no merge,
    nothing written, the change left as it is."""
    sha = pi_commit(repo)

    def runner(tree, since, output, env):
        (repo.main / 'tools' / 'beta.py').write_bytes(('saved meanwhile' + NL).encode())
        return 0, PASSED
    with pytest.raises(LandError) as caught:
        landed(repo, sha, runner=runner)
    assert caught.value.code == 1 and 'tree changed' in str(caught.value)
    assert head_of(repo.main) == repo.start and stored(repo) is None and only_main_and_pi(repo)
    assert content(repo.main, 'tools/beta.py') == 'saved meanwhile' + NL


def test_main_moved_during_tests_refused(repo, monkeypatch):
    """Review M10: main committed to while the tests ran -> refused 1 `Main moved` before any merge, nothing written."""
    sha = pi_commit(repo)
    merged, _ = spy_merge(monkeypatch)
    moved = []

    def runner(tree, since, output, env):
        moved.append(main_commit(repo))
        return 0, PASSED
    with pytest.raises(LandError) as caught:
        landed(repo, sha, runner=runner)
    assert caught.value.code == 1 and 'Main moved' in str(caught.value) and merged == []
    assert head_of(repo.main) == moved[0] and stored(repo) is None and only_main_and_pi(repo)


def test_main_moved_before_merge_refused_not_stuck(repo, monkeypatch):
    """Review M4: main moved between the recheck and the merge: ff-only refuses, nothing landed -> the record as before,
    refused 1 `land again`; the rerun lands (no pending left to stop on)."""
    sha = pi_commit(repo)
    _, real = spy_merge(monkeypatch, before=lambda: main_commit(repo, 'tools/beta.py', 'meanwhile', 'meanwhile'))
    with pytest.raises(LandError) as caught:
        landed(repo, sha)
    assert caught.value.code == 1 and 'land again' in str(caught.value)
    assert stored(repo) is None and only_main_and_pi(repo)
    patch_all(monkeypatch, 'run_git', real)
    landed(repo, sha)
    assert content(repo.main, 'tools/alpha.py') == 'pi' + NL and stored(repo)['landed'] == [sha]


def test_main_moved_and_changed_during_merge_keeps_pending(repo, monkeypatch):
    """Review M10, M4: main moved during the merge and its tree changed: what happened is not known -> 2 naming the
    record and how to clear it once judged; pending kept."""
    sha = pi_commit(repo)

    def meanwhile():
        main_commit(repo, 'tools/beta.py', 'meanwhile', 'meanwhile')
        (repo.main / 'tools' / 'new.txt').write_bytes(('new' + NL).encode())
    spy_merge(monkeypatch, before=meanwhile)
    with pytest.raises(LandError) as caught:
        landed(repo, sha)
    text = str(caught.value)
    assert caught.value.code == 2 and str(record_file(repo)) in text and 'null' in text
    assert stored(repo)['pending']['sha'] == sha


@pytest.mark.parametrize('then', ['lands', 'refused'])
def test_finished_line_kept_when_another_commit_asked(repo, monkeypatch, then):
    """Review M5: a killed run's landing of X finished by a run asked for Y: X's line comes first, before Y's landing
    or Y's refusal."""
    sha = pi_commit(repo)
    _, real = spy_merge(monkeypatch, after=killed)
    with pytest.raises(Killed):
        landed(repo, sha)
    patch_all(monkeypatch, 'run_git', real)
    later = pi_commit(repo, 'AGENTS.md' if then == 'refused' else 'tools/tests/test_alpha.py', 'later', 'later work')
    if then == 'lands':
        lines = landed(repo, later)
        assert sha in lines[0] and 'killed run' in lines[0] and later in lines[-1]
    else:
        with pytest.raises(LandError) as caught:
            landed(repo, later)
        first = str(caught.value).splitlines()[0]
        assert caught.value.code == 1 and sha in first and 'killed run' in first and 'AGENTS.md' in str(caught.value)
    assert stored(repo)['pending'] is None and subjects(repo).count('pi work') == 1


@pytest.mark.parametrize('code', [0, 1])
def test_tree_left_after_landing_named_never_masking(repo, monkeypatch, code):
    """Review M6: removing the landing tree after the landing fails (git worktree list fails then): the landing's own
    result stands (its lines and record; a refusal keeps its exit), one more line names the tree left."""
    sha = pi_commit(repo)
    real = land_state.run_git
    done = []

    def run_git(folder, *args, **options):
        if done and args[:2] == ('worktree', 'list'):
            return subprocess.CompletedProcess(args, 128, b'', b'fatal: worktrees unreadable')
        ran = real(folder, *args, **options)
        if 'merge' in args:
            done.append(args)
        return ran
    patch_all(monkeypatch, 'run_git', run_git)

    def runner(tree, since, output, env):
        if code:
            done.append(tree)
        return code, PASSED
    tree = str(branch_land.landing_tree_path(common(repo), ROLE))
    if code == 0:
        lines = landed(repo, sha, runner=runner)
        assert sha in lines[-2] and tree in lines[-1] and stored(repo)['landed'] == [sha]
    else:
        with pytest.raises(LandError) as caught:
            landed(repo, sha, runner=runner)
        assert caught.value.code == 1 and 'tests failed' in str(caught.value) and tree in str(caught.value)


def test_test_output_beside_the_record(repo):
    """Review M9: the tests' output goes beside the role's record (git common dir), never into main's tree."""
    sha = pi_commit(repo)
    seen = []

    def runner(tree, since, output, env):
        seen.append(Path(output).resolve())
        return 0, PASSED
    landed(repo, sha, runner=runner)
    assert seen == [(record_file(repo).parent / 'land-pi-builder.txt').resolve()]


def test_landed_keeps_only_what_later_landings_need(repo):
    """Review M11: the record keeps one sha per line of work still on the Pi branch, so a landing's checks stay a few
    git calls: an ancestor of a later landed sha counts as landed through it (ruling 3); a sha the branch no longer
    holds (the Pi session rebased past it) never matches a commit on it again."""
    first = pi_commit(repo)
    landed(repo, first)
    second = pi_commit(repo, 'tools/tests/test_alpha.py', 'later', 'later work')
    landed(repo, second)
    assert stored(repo)['landed'] == [second]
    assert first in refused(repo, first)  # landed through second
    git_ok(repo.tree, 'reset', '-q', '--hard', 'main')  # the Pi session took main: its old shas left the branch
    third = pi_commit(repo, 'tools/gamma.py', 'third', 'third work')
    landed(repo, third)
    assert stored(repo)['landed'] == [third] and content(repo.main, 'tools/gamma.py') == 'third' + NL


def test_prune_keeps_landed_shas_when_git_fails(repo, monkeypatch):
    """B-M7 (T6-N1): `--is-ancestor` exits 1 for no; any other exit (a transient git error) keeps the sha, so the same
    unchanged commit is still refused as landed."""
    first = pi_commit(repo)
    landed(repo, first)
    second = pi_commit(repo, 'tools/gamma.py', 'second', 'second work')
    real_git, real_pruned = branch_land.run_git, branch_land._pruned

    def flaky(folder, *args, **kwargs):
        if args[:3] == ('merge-base', '--is-ancestor', second) and args[3].startswith('refs/heads/'):
            return subprocess.CompletedProcess(['git', *args], 128, b'', b'fatal: transient')
        return real_git(folder, *args, **kwargs)

    def pruned_with_git_failing(main, branch, shas):
        monkeypatch.setattr(branch_land, 'run_git', flaky)
        try:
            return real_pruned(main, branch, shas)
        finally:
            monkeypatch.setattr(branch_land, 'run_git', real_git)

    monkeypatch.setattr(branch_land, '_pruned', pruned_with_git_failing)
    landed(repo, second)
    assert stored(repo)['landed'] == [second]  # first through second; second not dropped
    assert second in refused(repo, second)


def test_ancestor_of_landed_refused(repo):
    """Ruling 3: a commit whose change arrived with a landed child counts as landed."""
    first = pi_commit(repo)
    second = pi_commit(repo, 'tools/tests/test_alpha.py', 'later', 'later work')
    landed(repo, second)  # the branch's history up to it: both arrive
    assert first in refused(repo, first)
    assert stored(repo)['landed'] == [second] and content(repo.main, 'tools/alpha.py') == 'pi' + NL


def test_child_lands_only_its_own_change(repo):
    """Dev note 1, ruling 4: land A, main rewrites A's line, land B (A's child): only B's change arrives (rebase --onto
    main A). A's landed copy differs from A in context, so a plain rebase would replay A and conflict."""
    main_commit(repo, 'tools/gamma.py', NL.join(LINES), 'gamma')
    git_ok(repo.tree, 'merge', '-q', '--ff-only', 'main')  # the Pi branch takes main's gamma
    first = pi_commit(repo, 'tools/gamma.py', NL.join(['pi', *LINES[1:]]), 'pi work')
    main_commit(repo, 'tools/gamma.py', NL.join([*LINES[:3], 'm4', *LINES[4:]]), 'main near')  # inside A's context
    landed(repo, first)
    main_commit(repo, 'tools/gamma.py', NL.join(['main', *LINES[1:3], 'm4', *LINES[4:]]), 'main rewrote')
    second = pi_commit(repo, 'tools/gamma.py', NL.join(['pi', *LINES[1:7], 'pib']), 'later work')
    landed(repo, second)
    assert content(repo.main, 'tools/gamma.py') == NL.join(['main', *LINES[1:3], 'm4', *LINES[4:7], 'pib']) + NL
    assert subjects(repo).count('pi work') == 1 and stored(repo)['landed'] == [second]  # first through it (M11)


def test_commit_already_on_main_refused(repo):
    assert repo.start in refused(repo, repo.start)  # on pi/builder too: nothing to land


def test_conflict_refused_nothing_written(repo):
    """Dev note 4: a refusal after the landing tree was made writes no record, leaves no tree and no temp file."""
    landed(repo, pi_commit(repo))
    later = pi_commit(repo, 'tools/beta.py', 'pi beta', 'later work')
    main_commit(repo, 'tools/beta.py', 'main beta', 'main beta')
    text = refused(repo, later)  # record bytes, trees, main's HEAD and status as before
    assert 'tools/beta.py' in text and temps(repo) == []
    assert text.startswith(BRANCH + ': ') and 'resume' not in text and 'left in progress' not in text  # dev change 1
    assert 'rebase pi/builder onto main in its own tree and land again.' in text  # B2-M5: a Pi session has a tree


def test_landing_tree_changed_by_tests_refused(repo):
    """Dev change 1, review M7: a file the tests leave in the landing tree refuses with the branch caller's text (no
    builder to resume); nothing written, the tree gone."""
    sha = pi_commit(repo)

    def runner(tree, since, output, env):
        (Path(tree) / 'left.txt').write_bytes(('left' + NL).encode())
        return 0, PASSED
    text = refused(repo, sha, runner=runner)
    assert text.startswith(BRANCH + ': ') and 'landing tree changed' in text and 'resume' not in text


def test_main_detached_refused(repo):
    """Review M10: main with no branch checked out has no target."""
    sha = pi_commit(repo)
    git_ok(repo.main, 'checkout', '-q', '--detach')
    assert 'detached' in refused(repo, sha)


def test_no_shared_history_refused(repo):
    """Review M10: pi/<role> made an orphan: nothing to rebase onto."""
    git_ok(repo.tree, 'checkout', '-q', '--orphan', 'orphan')
    sha = pi_commit(repo, message='orphan work')
    git_ok(repo.main, 'branch', '-f', BRANCH, sha)
    assert 'share no history' in refused(repo, sha)


def test_change_already_on_main_leaves_nothing_refused(repo):
    """Review M10: main made the same change: the rebase drops the commit, nothing left to land."""
    sha = pi_commit(repo)
    main_commit(repo, 'tools/alpha.py', 'pi', 'same change')
    assert 'leaves nothing to land' in refused(repo, sha)


def test_leftover_tree_not_removable_refused(repo, monkeypatch):
    """Review M10: a killed run's landing tree that cannot be removed refuses 2 naming it."""
    sha = pi_commit(repo)
    monkeypatch.setattr(branch_land, '_drop_tree', lambda main, tree: 'the link x could not be taken away')
    said = refused(repo, sha, 2)
    assert str(branch_land.landing_tree_path(common(repo), ROLE)) in said and 'the link x' in said


@pytest.mark.parametrize('raw', [b'{', b'[]', b'{"landed": ["abc"], "pending": null}',
                                 b'{"landed": [], "pending": {"sha": "x"}}'])
def test_malformed_record_refused(repo, raw):
    """Review M10: a record that is not one refuses 2 naming it; never repaired."""
    sha = pi_commit(repo)
    path = record_file(repo)
    path.parent.mkdir(parents=True)
    path.write_bytes(raw)
    assert str(path) in refused(repo, sha, 2)


def test_landing_tree_over_the_cap_refused_before_any_tree(repo, monkeypatch):
    """B2-M1: the landing tree passes join's room check (sessions_room.check_room, the hook's cap and floor) before
    it exists; refused 2 naming the cap, nothing written, no tree."""
    sha = pi_commit(repo)
    monkeypatch.setattr(branch_land, 'MAX_TREE_MB', 0)
    text = refused(repo, sha, 2)
    assert 'MAX_TREE_MB' in text and 'land again' in text
    assert not branch_land.landing_tree_path(common(repo), ROLE).exists() and only_main_and_pi(repo)


LFS_GB = 30
LFS_POINTER = NL.join(['version https://git-lfs.github.com/spec/v1', 'oid sha256:' + 'ab' * 32,
                       f'size {LFS_GB * 1024 ** 3}', ''])


def fake_disk(free_gb):
    """A free-disk reader for the landing tree's room check: `free_gb` GiB free, whatever the path."""
    return lambda _path: SimpleNamespace(free=free_gb * 1024 ** 3)  # check_room reads .free only


def test_landing_tree_counts_lfs_files_at_full_size(repo, monkeypatch):
    """N-M3: the landing tree smudges LFS (T11-f): a pointer of 30 GiB counts 30 GiB, not its own bytes; 40 GiB free
    leaves 10, under the floor (cap raised: the floor alone). The refusal names both ways out; no tree."""
    sha = pi_commit(repo, 'assets/big.bin', LFS_POINTER.rstrip(NL))
    monkeypatch.setattr(branch_land, 'MAX_TREE_MB', 1 << 30)
    monkeypatch.setattr(branch_land.shutil, 'disk_usage', fake_disk(40))
    text = refused(repo, sha, 2)
    assert 'MIN_FREE_GB' in text and text.endswith(branch_land.ROOM_FIX)
    assert 'free disk space' in branch_land.ROOM_FIX and 'LFS files too large for this disk' in branch_land.ROOM_FIX
    assert not branch_land.landing_tree_path(common(repo), ROLE).exists() and only_main_and_pi(repo)


def test_landing_tree_lfs_over_the_cap_refused(repo, monkeypatch):
    """N-M3: the same 30 GiB pointer is over the cap (MAX_TREE_MB) with any free disk."""
    sha = pi_commit(repo, 'assets/big.bin', LFS_POINTER.rstrip(NL))
    monkeypatch.setattr(branch_land.shutil, 'disk_usage', fake_disk(10_000))
    text = refused(repo, sha, 2)
    assert 'MAX_TREE_MB' in text and 'LFS' in text and text.endswith(branch_land.ROOM_FIX)


def test_landing_tree_smudges_lfs(repo, monkeypatch):
    """Ruling T11-f: the landing tree's add runs with no GIT_LFS_SKIP_SMUDGE (join's tree keeps pointers): tests there
    may read LFS content."""
    sha = pi_commit(repo)
    real, adds = branch_land.run_git, []

    def spy(folder, *args, **kwargs):
        if args[:2] == ('worktree', 'add'):
            adds.append(kwargs.get('env'))
        return real(folder, *args, **kwargs)

    monkeypatch.setattr(branch_land, 'run_git', spy)
    landed(repo, sha)
    assert adds == [None]


@pytest.mark.parametrize('left', ['listed', 'folder only', 'listed, folder gone'])
def test_killed_run_tree_removed_on_rerun(repo, left):
    """Ruling 8: a landing tree left by a killed run is removed before the next landing makes its own."""
    sha = pi_commit(repo)
    tree = branch_land.landing_tree_path(common(repo), ROLE)
    if left == 'folder only':
        (tree / 'tools').mkdir(parents=True)
        (tree / 'tools' / 'alpha.py').write_bytes(('half' + NL).encode())
    else:
        git_ok(repo.main, 'worktree', 'add', '-q', '--detach', str(tree), repo.start)
        (tree / 'stray.txt').write_bytes(('left' + NL).encode())
    if left == 'listed, folder gone':
        shutil.rmtree(tree)
    landed(repo, sha)
    assert not tree.exists() and only_main_and_pi(repo) and stored(repo)['landed'] == [sha]


def test_killed_writer_temp_removed(repo):
    """Ruling 1: the role record's writer cleans its own temp files (a killed writer's), under the landing lock."""
    sha = pi_commit(repo)
    folder = record_file(repo).parent
    folder.mkdir(parents=True)
    stray = folder / (record_file(repo).name + '.99999.tmp')
    stray.write_bytes(b'{')
    landed(repo, sha)
    assert not stray.exists() and temps(repo) == []


def test_main_uncommitted_elsewhere_lands(repo):
    """Ruling 5, as land_lane: main's uncommitted edits stay; only git's ff-only merge judges them."""
    (repo.main / 'tools' / 'beta.py').write_bytes(('unsaved' + NL).encode())
    landed(repo, pi_commit(repo))
    assert (content(repo.main, 'tools/alpha.py'), content(repo.main, 'tools/beta.py')) == ('pi' + NL, 'unsaved' + NL)


@pytest.mark.parametrize('before', ['no record', 'one landed'])
def test_main_uncommitted_overlap_merge_refused(repo, before):
    """The merge git refuses (main's edit in the way): refused after the tests, the record as before (absent stays
    absent), main's tree and edit untouched, the landing tree gone."""
    if before == 'one landed':
        landed(repo, pi_commit(repo, 'tools/tests/test_beta.py', 'first', 'first work'))
    sha = pi_commit(repo)
    (repo.main / 'tools' / 'alpha.py').write_bytes(('unsaved' + NL).encode())
    text = refused(repo, sha, runner=passing)
    assert 'tools/alpha.py' in text and content(repo.main, 'tools/alpha.py') == 'unsaved' + NL and temps(repo) == []


def test_a_staged_file_never_committed_stops_a_file_over_its_folder(repo):
    git_ok(repo.tree, 'rm', '-r', '-q', 'tools/tests')
    sha = pi_commit(repo, 'tools/tests')
    edit(repo.main, 'tools/tests/draft.py', 'mine' + NL)
    git_ok(repo.main, 'add', 'tools/tests/draft.py')
    assert 'tools/tests/draft.py' in refused(repo, sha, runner=passing)
    assert content(repo.main, 'tools/tests/draft.py') == 'mine' + NL


@pytest.mark.parametrize('staged, theirs', [('draft', 'draft/part.py'), ('draft/part.py', 'draft')])
def test_a_file_only_staged_and_gone_from_disk_stops_what_lands_over_or_under_it(repo, staged, theirs):
    """Fault: git's fast-forward goes through and drops the staged file, or leaves the landed one out of the index."""
    sha = pi_commit(repo, theirs)
    edit(repo.main, staged, 'mine' + NL)
    git_ok(repo.main, 'add', staged)
    (repo.main / staged).unlink()
    if '/' in staged:
        (repo.main / 'draft').rmdir()
    assert staged in refused(repo, sha, runner=passing).splitlines()[-1]
    assert git_ok(repo.main, 'show', f':{staged}').strip() == 'mine'


def test_a_submodule_only_staged_stops_what_lands_under_it_whatever_the_settings_hide(repo):
    sha = pi_commit(repo, 'lib/part.py')
    git_ok(repo.main, 'config', 'diff.ignoreSubmodules', 'all')
    git_ok(repo.main, 'update-index', '--add', '--cacheinfo', f'160000,{repo.start},lib')
    with pytest.raises(LandError) as caught:
        landed(repo, sha)
    assert str(caught.value).splitlines()[-1].strip() == 'lib' and git_ok(repo.main, 'ls-files', 'lib') == 'lib'


def ignored_in_main(repo, name):
    info = repo.main / '.git' / 'info'
    info.mkdir(exist_ok=True)
    (info / 'exclude').write_text(name + NL, encoding='utf-8')


def test_a_file_git_ignores_in_main_is_never_replaced(repo):
    sha = pi_commit(repo, 'tools/keep.local')
    ignored_in_main(repo, 'keep.local')
    (repo.main / 'tools' / 'keep.local').write_bytes(b'mine')
    text = refused(repo, sha, runner=passing)
    assert 'tools/keep.local' in text and (repo.main / 'tools' / 'keep.local').read_bytes() == b'mine'


def test_refused_while_batch_open(repo):
    """Ruling 6: an open batch's next lane would refuse `Main moved outside landings`: refused first, naming it."""
    sha = pi_commit(repo)
    land_state.write_record(common(repo), land_state.BatchRecord('plan', 3, 'refs/heads/main', repo.start, repo.start,
                                                                 '0' * 16, []))
    assert 'Batch 3' in refused(repo, sha)


# -- the gates -------------------------------------------------------------------------------------


def test_each_protected_path_is_judged_so_and_no_lookalike():
    lookalikes = ('tools/settings/x.json', 'tools/rules/x.md', 'mods/board/x.py', 'mods/hooks.py', 'tools/hooks/x.py',
                  'tools/pi/x.py')
    assert branch_land.protected_paths([*PROTECTED, *lookalikes], branch_land.PROTECTED_BRANCH) == [*PROTECTED]


def test_replace_ref_does_not_hide_a_protected_path(repo):
    """j581 (j554 final review F4): refs/replace/<X> -> a stand-in changing only tools/alpha.py. git diff/log read the
    stand-in, merge and push carry X: run_git reads real objects, so X's hooks/x is refused and main stays put."""
    stand_in = pi_commit(repo, 'tools/alpha.py', 'pi', 'pi work')
    git_ok(repo.tree, 'reset', '-q', '--hard', repo.start)
    sha = pi_commit(repo, 'hooks/x', 'pi', 'pi work')
    git_ok(repo.main, 'replace', sha, stand_in)
    before = head_of(repo.main)
    text = refused(repo, sha)
    assert 'hooks/x' in text and '--protected-ok' in text and 'tools/alpha.py' not in text
    assert head_of(repo.main) == before


@pytest.mark.parametrize('named', ['tools/git', '{main}/tools/git', 'tools/git/_'])
def test_the_projects_own_hooks_folder_is_a_protected_path(repo, named):
    """Fault: core.hooksPath names a folder in the tree; a branch's hook in it landed without a word."""
    git_ok(repo.main, 'config', 'core.hooksPath', named.format(main=repo.main.as_posix()))
    text = refused(repo, pi_commit(repo, 'tools/git/post-merge'))
    assert 'tools/git/post-merge' in text and '--protected-ok' in text


def test_ignored_submodule_at_a_protected_path_refused(repo):
    git_ok(repo.main, 'config', 'diff.ignoreSubmodules', 'all')
    git_ok(repo.tree, 'update-index', '--add', '--cacheinfo', f'160000,{"1" * 40},hooks/parts')
    git_ok(repo.tree, 'commit', '-q', '-m', 'pi work')
    text = refused(repo, head_of(repo.tree))
    assert 'hooks/parts' in text and '--protected-ok' in text


def test_main_rename_into_protected_refused(repo):
    """Review I1: main moved x/foo.py to hooks/foo.py after the fork, the Pi branch edits x/foo.py. The branch side
    shows only x/foo.py; the rebase follows the rename, so the landed range changes hooks/foo.py: refused naming it
    before the tests; --protected-ok lands it."""
    main_commit(repo, 'x/foo.py', NL.join(LINES), 'foo')
    git_ok(repo.tree, 'merge', '-q', '--ff-only', 'main')  # the Pi branch takes main's x/foo.py
    (repo.main / 'hooks').mkdir()
    git_ok(repo.main, 'mv', 'x/foo.py', 'hooks/foo.py')
    commit(repo.main, 'foo into hooks')
    sha = pi_commit(repo, 'x/foo.py', NL.join(['pi', *LINES[1:]]), 'pi work')
    text = refused(repo, sha)
    assert 'hooks/foo.py' in text and '--protected-ok' in text
    landed(repo, sha, protected_ok=True)
    assert content(repo.main, 'hooks/foo.py') == NL.join(['pi', *LINES[1:]]) + NL
    assert not (repo.main / 'x' / 'foo.py').exists() and stored(repo)['landed'] == [sha]


def test_protected_branch_short_names_and_nested_dot_folders():
    """B2-I1: an 8.3 alias part (CLAUDE~1 = .claude on a volume with short names) is protected; B2-M2: .pi, .agents,
    .gemini at any depth, as the fence protects them (a Pi started in that folder loads them)."""
    short = ('CLAUDE~1/settings.local.json', 'GITHUB~1/workflows/x.yml', 'PIC454~1/extensions/x.ts')
    nested = ('packages/app/.pi/extensions/x.ts', 'tools/.agents/skills/x.md', 'a/b/.GEMINI/settings.json')
    assert branch_land.protected_paths([*short, *nested, 'tools/pi/x.ts', 'tools/x.pi', 'src/a~b.py'],
                                       branch_land.PROTECTED_BRANCH) == [*short, *nested]


def test_short_name_path_refused_without_protected_ok(repo):
    """B2-I1: a commit holding CLAUDE~1/settings.local.json (git takes it; a Windows checkout writes .claude/...)."""
    edit(repo.tree, 'tools/alpha.py', 'pi' + NL)
    blob = git_ok(repo.tree, 'rev-parse', ':tools/alpha.py')
    git_ok(repo.tree, 'update-index', '--add', '--cacheinfo', f'100644,{blob},CLAUDE~1/settings.local.json')
    sha = commit(repo.tree, 'pi work')
    text = refused(repo, sha)
    assert 'CLAUDE~1/settings.local.json' in text and '--protected-ok' in text and 'tools/alpha.py' not in text


def test_protected_branch_link_named_as_a_protected_folder():
    """N-M4: a git symlink is one path whose last part is the name: `.pi` at any depth, or a whole protected folder."""
    links = ('packages/app/.pi', '.agents', 'a/.claude', '.GEMINI', 'hooks', 'mods/board/hooks', 'settings')
    assert branch_land.protected_paths([*links, 'tools/x.pi', 'tools/hooks', 'mods/hooks'],
                                       branch_land.PROTECTED_BRANCH) == list(links)


@pytest.mark.parametrize('link', ['.pi', 'sub/.claude'])
def test_symlink_named_as_a_protected_folder_refused(repo, link):
    """N-M4: a commit adding a symlink blob (mode 120000) named `.pi` lands only with --protected-ok."""
    edit(repo.tree, 'tools/alpha.py', 'pi' + NL)
    blob = git_ok(repo.tree, 'rev-parse', ':tools/alpha.py')  # the link's target text; any blob serves
    git_ok(repo.tree, 'update-index', '--add', '--cacheinfo', f'120000,{blob},{link}')
    sha = commit(repo.tree, 'pi work')
    text = refused(repo, sha)
    assert f'  {link}' in text.splitlines() and '--protected-ok' in text and 'tools/alpha.py' not in text


def test_protected_refusal_names_each_path_found(repo):
    for path in ('settings/shared.json', 'tools/gamma.py', 'mods/board/hooks/x.py'):
        edit(repo.tree, path, 'pi' + NL)
    text = refused(repo, commit(repo.tree, 'pi work'))
    assert 'settings/shared.json' in text and 'mods/board/hooks/x.py' in text and 'tools/gamma.py' not in text


def test_private_name_in_message_refused(repo):
    (repo.main / 'private-names.local.txt').write_bytes((WORD + NL).encode())
    sha = pi_commit(repo, message='pi work for ' + WORD.lower())
    text = refused(repo, sha)
    assert sha in text and WORD.casefold() not in text.casefold()
    assert text.startswith(BRANCH + ': ') and 'resume' not in text and 'land again' in text  # dev change 1
    assert 'reword it on pi/builder in its own tree' in text  # B2-M5


def test_landing_lock_shared_with_batches(repo):
    """The batch landing lock (<common>/sinter/land.lock) is held while the tests run, and a lock held by a batch
    landing refuses with 75."""
    sha = pi_commit(repo)
    lock = common(repo) / land_state.STATE_FOLDER / land_state.LOCK_NAME
    holders = []

    def runner(tree, since, output, env):
        holders.append(json.loads(lock.read_bytes())['pid'])
        return 0, PASSED
    landed(repo, sha, runner=runner)
    assert holders == [os.getpid()] and not lock.exists()
    later = pi_commit(repo, 'tools/tests/test_alpha.py', 'later', 'later work')
    plant_lock(common(repo), os.getpid(), process_creation_time(os.getpid()))
    assert 'Landing in progress' in refused(repo, later, 75)


# -- the command -----------------------------------------------------------------------------------


def test_cli_land_branch_lands(repo, capsys, monkeypatch):
    sha = pi_commit(repo)
    patch_all(monkeypatch, 'run_tests', passing)
    assert land(repo, '--branch', BRANCH, '--commit', sha) == 0
    head = head_of(repo.main)
    last = next(line for line in said(capsys).splitlines() if sha in line)  # the landing line; a behind hint may follow
    assert head != repo.start and sha in last and head in last


def test_cli_protected_ok_flag(repo, capsys, monkeypatch):
    sha = pi_commit(repo, 'AGENTS.md', 'pi')
    patch_all(monkeypatch, 'run_tests', passing)
    assert land(repo, '--branch', BRANCH, '--commit', sha) == 1
    assert 'AGENTS.md' in said(capsys) and head_of(repo.main) == repo.start
    assert land(repo, '--branch', BRANCH, '--commit', sha, '--protected-ok') == 0
    assert content(repo.main, 'AGENTS.md') == 'pi' + NL


@pytest.mark.parametrize('words', [('--branch', BRANCH), ('--commit', 'SHA'), ('--branch', BRANCH, '--commit', 'SHA',
                                                                                'plan.md'),
                                   ('--protected-ok', 'plan.md', '1'),
                                   ('--status', '--branch', BRANCH, '--commit', 'SHA')])  # no form takes both
def test_cli_branch_usage(repo, capsys, words):
    sha = pi_commit(repo)
    before = main_state(repo)
    assert land(repo, *[sha if word == 'SHA' else word for word in words]) == 2
    assert USAGE_LINE in said(capsys)
    assert main_state(repo) == before


# -- the test run's setting ---------------------------------------------------------------------------


def test_a_pi_branch_runs_its_tests_by_default(repo):
    sha = pi_commit(repo)
    calls = []

    def runner(tree, since, output, env):
        calls.append(tree)
        return 0, PASSED
    lines = landed(repo, sha, runner=runner, tests=None)
    assert len(calls) == 1 and lines[-1].endswith(f'; tests: {PASSED} (on: outside-written code)')


def test_tests_off_skips_a_pi_branch_run(repo):
    sha = pi_commit(repo)
    lines = landed(repo, sha, runner=never, tests='off')
    assert lines[-1].endswith('; tests: off at landing (push batch runs the full tier)')
    assert stored(repo)['landed'] == [sha] and head_of(repo.main) != repo.start
