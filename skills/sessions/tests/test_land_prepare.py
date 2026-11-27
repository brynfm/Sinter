"""sessions_land_run (j208 T4a, landing-gate spec G7 steps 2-7): prepare_lane checks main against the batch record and
the lane's tree, rebases the lane branch onto the batch head, checks the owned files and the commit messages; main is
never touched. Repos under tmp_path only; the names list is an invented word in the tmp main tree."""
import subprocess
from pathlib import Path

import pytest

import sessions_land_run as land_run
import sessions_land_state as land_state
from helpers import git, patch_all
from land_helpers import NL, commit, edit, land, lane_repo, land_stays_in_tmp, main_state
from sessions_external import PRIVATE_NOT_UTF8
from sessions_land_state import LandError
from sessions_lanes import load_lane_rules

WORD = 'Zorblat'  # invented: the tmp main tree's names list
NAMES = 'private-names.local.txt'
BRANCH = 'worktree-agent-a1'
IN_PROGRESS = ('rebase-merge', 'rebase-apply', 'MERGE_HEAD')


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


def opened(repo, capsys):
    assert land(repo, '--open', 'plan.md', '1') == 0
    assert land(repo, '--agents', 'plan.md', '1', '1=a1', '2=a2') == 0
    capsys.readouterr()


def prepare(repo, owned=None):
    """prepare_lane for Task 1 (agent a1) as the record holds it; `owned` replaces the lane's owned paths."""
    record = land_state.this_batch(land_state.common_dir(repo.main), plan(repo), 1)
    lane = record.lanes[0]
    if owned is not None:
        lane.owned = owned
    return land_run.prepare_lane(repo.main, plan(repo), record, lane, load_lane_rules(repo.main))


def refused(repo, code=1, owned=None):
    """The LandError text; main's HEAD, status and record bytes as before."""
    before = main_state(repo)
    with pytest.raises(LandError) as caught:
        prepare(repo, owned)
    assert caught.value.code == code, str(caught.value)
    assert main_state(repo) == before
    return str(caught.value)


def lane_commit(repo, path='tools/alpha.py', text='lane', message='lane work'):
    edit(repo.lanes['a1'], path, text + NL)
    return commit(repo.lanes['a1'], message)


def branch_tip(repo):
    return ok(repo.main, 'rev-parse', 'refs/heads/' + BRANCH)


def lane_git_dir(repo):
    return Path(ok(repo.lanes['a1'], 'rev-parse', '--absolute-git-dir'))


def side_conflict(repo):
    """Branch `side` from base, its alpha change conflicting with the lane's; the lane back on its branch."""
    lane = repo.lanes['a1']
    ok(lane, 'checkout', '-q', '-b', 'side', repo.base)
    edit(lane, 'tools/alpha.py', 'side' + NL)
    commit(lane, 'side work')
    ok(lane, 'checkout', '-q', BRANCH)


def conflicting_open(repo, capsys):
    """Main commits an alpha change, --open after; the lane, still at base, commits another. -> (head, lane tip)."""
    edit(repo.main, 'tools/alpha.py', 'main' + NL)
    head = commit(repo.main, 'main alpha')
    opened(repo, capsys)
    return head, lane_commit(repo)


def answer(monkeypatch, matches, stderr):
    """run_git answers 1 with `stderr` for the calls `matches(args)` picks; every other call runs (guarded)."""
    real = land_run.run_git

    def run_git(folder, *args, **options):
        if matches(args):
            return subprocess.CompletedProcess(['git', *args], 1, b'', stderr)
        return real(folder, *args, **options)
    patch_all(monkeypatch, 'run_git', run_git)


def names_list(repo, raw):
    (repo.main / NAMES).write_bytes(raw)


# -- step 2: main ------------------------------------------------------------------------------------


def test_prepare_rebases_onto_record_head(repo, capsys):
    opened(repo, capsys)
    old = lane_commit(repo)
    edit(repo.main, 'tools/beta.py', 'foreign' + NL)
    head = commit(repo.main, 'foreign')
    assert land(repo, '--accept', 'plan.md', '1') == 0
    capsys.readouterr()
    before = main_state(repo)
    prepared = prepare(repo)
    assert main_state(repo) == before
    assert (prepared.head, prepared.old) == (head, old)
    assert prepared.tip != old and prepared.tip == branch_tip(repo)
    assert ok(repo.main, 'merge-base', prepared.tip, head) == head
    assert ok(repo.lanes['a1'], 'rev-parse', 'HEAD') == prepared.tip
    assert prepared.tree == repo.lanes['a1'].resolve()


def test_main_moved_refused(repo, capsys):
    opened(repo, capsys)
    lane_commit(repo)
    edit(repo.main, 'tools/beta.py', 'foreign' + NL)
    now = commit(repo.main, 'foreign')
    assert refused(repo) == (f'Main moved outside landings: {repo.base}..{now}: git log; sessions.py land --accept '
                             'plan.md 1 once explained.')


def test_main_tree_changed_refused(repo, capsys):
    opened(repo, capsys)
    lane_commit(repo)
    old = land_state.read_record(land_state.common_dir(repo.main)).snapshot
    (repo.main / 'notes.txt').write_text('stray' + NL, encoding='utf-8')
    new = land_state.snapshot(repo.main, plan(repo), 1, load_lane_rules(repo.main))
    assert refused(repo) == (f'Main tree changed outside landings (snapshot {old} -> {new}): git status; sessions.py '
                             'land --accept plan.md 1 once explained.')


@pytest.mark.parametrize('where', ['branch', 'detached'])
def test_main_other_branch_refused(repo, capsys, where):
    opened(repo, capsys)
    lane_commit(repo)
    ok(repo.main, 'checkout', '-q', *(['-b', 'other'] if where == 'branch' else ['--detach']))
    on = 'refs/heads/other' if where == 'branch' else 'a detached HEAD'
    assert refused(repo) == f'Main is on {on}, the batch opened on refs/heads/main: stop for the owner.'


# -- step 3: the lane tree ---------------------------------------------------------------------------


def test_lane_tree_missing_refused(repo, capsys):
    opened(repo, capsys)
    old = lane_commit(repo)
    ok(repo.main, 'worktree', 'remove', '--force', str(repo.lanes['a1']))
    assert branch_tip(repo) == old  # the branch is kept
    assert refused(repo) == ("Task 1's lane tree (agent a1) is not listed: resume its builder, or --given-up at "
                             'close.')


def test_lane_head_off_branch_refused(repo, capsys):
    opened(repo, capsys)
    lane_commit(repo)
    ok(repo.lanes['a1'], 'checkout', '-q', '--detach')
    assert refused(repo) == f"Task 1's lane tree (agent a1) is not on {BRANCH}: resume its builder."


@pytest.mark.parametrize('operation', ['rebase', 'merge'])
def test_operation_in_progress_refused_not_aborted(repo, capsys, operation):
    opened(repo, capsys)
    lane_commit(repo)
    side_conflict(repo)
    assert git(repo.lanes['a1'], operation, 'side').returncode != 0
    marker = lane_git_dir(repo) / ('rebase-merge' if operation == 'rebase' else 'MERGE_HEAD')
    assert marker.exists()
    assert refused(repo) == ("Task 1's lane tree (agent a1) has a rebase or merge in progress: resume its builder "
                             '(never aborted here).')
    assert marker.exists()


@pytest.mark.parametrize('dirt, entry', [('tools/alpha.py', ' M tools/alpha.py'),  # an unstaged tracked edit
                                         ('tools/new.py', '?? tools/new.py')])  # an untracked file
def test_dirty_lane_refused(repo, capsys, dirt, entry):
    """Final review F4: the entries are listed, so a stat-only ` M` (same bytes, other line endings) shows its path."""
    opened(repo, capsys)
    lane_commit(repo)
    (repo.lanes['a1'] / dirt).write_text('dirt' + NL, encoding='utf-8')
    assert refused(repo) == NL.join(["Task 1's lane tree (agent a1) is not clean: resume its builder.", entry])


def test_dirty_lane_lists_ten_entries_then_the_rest_counted(repo, capsys):
    opened(repo, capsys)
    lane_commit(repo)
    for number in range(12):
        (repo.lanes['a1'] / f'stray{number:02}.txt').write_bytes(b'dirt')
    assert refused(repo).splitlines() == ["Task 1's lane tree (agent a1) is not clean: resume its builder.",
                                          *[f'?? stray{number:02}.txt' for number in range(10)], '+2 more']


# -- step 4: the rebase ------------------------------------------------------------------------------


def test_conflict_aborted_branch_restored(repo, capsys):
    head, old = conflicting_open(repo, capsys)
    assert refused(repo) == (f'Task 1: conflict rebasing onto {head} (tools/alpha.py): resume the builder to repair '
                             'in its tree.')
    assert branch_tip(repo) == old
    assert ok(repo.lanes['a1'], 'symbolic-ref', 'HEAD') == 'refs/heads/' + BRANCH
    assert ok(repo.lanes['a1'], 'status', '--porcelain=v1', '--untracked-files=all') == ''
    assert not any((lane_git_dir(repo) / name).exists() for name in IN_PROGRESS)


def test_non_conflict_rebase_failure_exit_2(repo, capsys, monkeypatch):
    opened(repo, capsys)
    old = lane_commit(repo)
    answer(monkeypatch, lambda args: args[:1] == ('rebase',) and '--abort' not in args, b'boom')
    assert refused(repo, code=2) == 'Task 1: rebase failed: boom'
    assert branch_tip(repo) == old


def test_abort_failure_exit_2(repo, capsys, monkeypatch):
    conflicting_open(repo, capsys)
    answer(monkeypatch, lambda args: args == ('rebase', '--abort'), b'abort refused')
    assert 'abort refused' in refused(repo, code=2)


# -- steps 5-6: the range and the owned files --------------------------------------------------------


def test_empty_range_refused(repo, capsys):
    opened(repo, capsys)
    assert refused(repo) == f'Task 1: no commits to land ({repo.base}..{repo.base} is empty).'


def test_outside_path_refused(repo, capsys):
    opened(repo, capsys)
    lane_commit(repo)
    lane_commit(repo, path='tools/beta.py')
    assert refused(repo) == "Outside Task 1's owned files:" + NL + 'tools/beta.py'


def test_owned_glob_covers_changed(repo, capsys):
    opened(repo, capsys)
    lane_commit(repo, path='tools/beta.py')
    lane_commit(repo, path='tools/new/gamma.py')
    assert prepare(repo, owned=['tools/**']).tip == branch_tip(repo)


# -- step 7: the commit messages ---------------------------------------------------------------------


def test_message_name_hit_names_sha_not_name(repo, capsys):
    names_list(repo, (WORD + NL).encode('utf-8'))
    opened(repo, capsys)
    hit = lane_commit(repo, path='tools/tests/test_alpha.py',
                      message='lane tests' + NL + NL + 'about ' + WORD.lower() + ' here')
    lane_commit(repo, message='lane work' + NL + NL + 'nothing listed')  # newer: the hit is log's second entry
    text = refused(repo)
    assert text == (f'Task 1: commit {hit} line 3 holds a private name (substring match, any case): reword it in '
                    'the lane (resume the builder).')
    captured = capsys.readouterr()
    assert WORD.casefold() not in (text + captured.out + captured.err).casefold(), 'the listed word was printed'


def test_names_list_without_hit_passes(repo, capsys):
    names_list(repo, ('# invented' + NL + WORD + ' = a placeholder' + NL).encode('utf-8'))
    opened(repo, capsys)
    lane_commit(repo, message='lane work' + NL + NL + 'nothing listed here')
    assert prepare(repo).notes == ()


def test_no_names_list_note(repo, capsys):
    opened(repo, capsys)
    lane_commit(repo)
    assert prepare(repo).notes == ('Commit messages not scanned: no private-names.local.txt in the main tree.',)


def test_unreadable_names_list_exit_2(repo, capsys):
    names_list(repo, bytes([0xFF]))
    opened(repo, capsys)
    lane_commit(repo)
    assert refused(repo, code=2) == PRIVATE_NOT_UTF8


def test_names_list_read_only_under_tmp(tmp_path):
    with pytest.raises(AssertionError, match='outside the test folder'):
        land_run.private_names(tmp_path.parent)
