"""sessions_land_state.snapshot (j208 T2b, landing-gate spec G4): a short hash of the main tree's working state, the
batch's own files and the unwatched globs left out, that land compares to see main move under a batch."""
import hashlib
import os
import re
import subprocess

import pytest

import sessions_land_state as land_state
from helpers import git, patch_all
from land_helpers import lane_repo, land_stays_in_tmp
from sessions_lanes import LaneRules

NO_RULES = LaneRules((), ())
DOCS_UNWATCHED = LaneRules((), ('docs/**',))


@pytest.fixture(autouse=True)
def stays_in_tmp(tmp_path, monkeypatch):
    land_stays_in_tmp(tmp_path, monkeypatch)


def put(folder, path, text):
    target = folder / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(text.encode('utf-8'))


def git_ok(folder, *args):
    ran = git(folder, *args)
    assert ran.returncode == 0, ran.stderr


def snap(repo, rules=NO_RULES, number=1, plan=None):
    return land_state.snapshot(repo.main, plan or repo.main / 'plan.md', number, rules)


def test_snapshot_stable(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch)
    put(repo.main, 'tools/alpha.py', 'x = 2')
    first = snap(repo)
    assert snap(repo) == first
    assert re.fullmatch('[0-9a-f]{16}', first)


@pytest.mark.parametrize('path, rules', [
    ('plan.md', NO_RULES),
    ('.superpowers/sdd/plan/progress.md', NO_RULES),
    ('temp/batch1-task-1-report.md', NO_RULES),
    ('.claude/worktrees/x.txt', NO_RULES),
    ('docs/a.md', DOCS_UNWATCHED),
])
def test_snapshot_excludes(tmp_path, monkeypatch, path, rules):
    repo = lane_repo(tmp_path, monkeypatch)
    first = snap(repo, rules)
    put(repo.main, path, 'written by the batch')
    assert snap(repo, rules) == first
    put(repo.main, 'tools/stray.py', 'stray = 1')
    assert snap(repo, rules) != first


def test_snapshot_nested_worktree_entry(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch)
    first = snap(repo)
    git_ok(repo.main, 'worktree', 'add', '-q', '.claude/worktrees/agent-a3', '-b', 'worktree-agent-a3')
    assert snap(repo) == first


def test_snapshot_sees_second_edit_of_dirty_file(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch)
    put(repo.main, 'tools/alpha.py', 'x = 2')
    first = snap(repo)
    put(repo.main, 'tools/alpha.py', 'x = 3')
    assert snap(repo) != first


def test_snapshot_sees_second_edit_of_untracked_file(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch)
    put(repo.main, 'tools/new.py', 'n = 1')
    first = snap(repo)
    put(repo.main, 'tools/new.py', 'n = 2')
    assert snap(repo) != first


def test_snapshot_rename_entry(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch)
    git_ok(repo.main, 'mv', 'tools/alpha.py', 'tools/gamma.py')
    first = snap(repo)
    assert snap(repo) == first
    put(repo.main, 'tools/gamma.py', 'x = 9')
    assert snap(repo) != first


def test_snapshot_rename_into_excluded_path_dropped(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch)
    first = snap(repo, DOCS_UNWATCHED)
    put(repo.main, 'docs/keep.md', 'k')
    git_ok(repo.main, 'add', '--', 'docs/keep.md')
    git_ok(repo.main, 'mv', 'docs/keep.md', 'docs/moved.md')
    assert snap(repo, DOCS_UNWATCHED) == first


def test_snapshot_rename_out_of_unwatched_folder_seen(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch)
    first = snap(repo, DOCS_UNWATCHED)
    (repo.main / 'docs').mkdir()
    git_ok(repo.main, 'mv', 'tools/alpha.py', 'docs/alpha.py')
    assert snap(repo, DOCS_UNWATCHED) != first


def test_snapshot_rename_from_unwatched_into_watched_seen(tmp_path, monkeypatch):
    """Final review T2b-r1: the source excluded, the new path watched -> the entry counts."""
    repo = lane_repo(tmp_path, monkeypatch)
    put(repo.main, 'docs/keep.md', 'k')
    git_ok(repo.main, 'add', '--', 'docs/keep.md')
    git_ok(repo.main, 'commit', '-q', '-m', 'docs')
    first = snap(repo, DOCS_UNWATCHED)
    git_ok(repo.main, 'mv', 'docs/keep.md', 'tools/keep.md')
    assert snap(repo, DOCS_UNWATCHED) != first


def status_bytes(folder):
    ran = subprocess.run(['git', '-C', str(folder), 'status', '--porcelain=v1', '-z', '--untracked-files=all'],
                         capture_output=True)
    assert ran.returncode == 0, ran.stderr
    return ran.stdout


def test_snapshot_worktree_column_rename_pairs_source(tmp_path, monkeypatch):
    """git add -N of a moved file: ` R new` then its source; a source starting R must not swallow the next entry."""
    repo = lane_repo(tmp_path, monkeypatch, agents=())
    put(repo.main, 'Readme.md', 'readme text, its own bytes')
    git_ok(repo.main, 'add', '--', 'Readme.md')
    git_ok(repo.main, 'commit', '-q', '-m', 'readme')
    (repo.main / 'Readme.md').rename(repo.main / 'Rnew.md')
    git_ok(repo.main, 'add', '-N', '--', 'Rnew.md')
    put(repo.main, 'aaa.py', 'a = 1')
    nul = chr(0).encode()
    assert (b' R Rnew.md' + nul + b'Readme.md' + nul + b'?? aaa.py' + nul) in status_bytes(repo.main)
    first = snap(repo)
    assert snap(repo) == first
    put(repo.main, 'aaa.py', 'a = 2')
    assert snap(repo) != first


def test_snapshot_copy_entry_pairs_source(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch, agents=())
    git_ok(repo.main, 'config', 'status.renames', 'copies')
    put(repo.main, 'tools/source.py', 'source = 1' + chr(10) + 'more = 2' + chr(10))
    git_ok(repo.main, 'add', '--', 'tools/source.py')
    git_ok(repo.main, 'commit', '-q', '-m', 'source')
    put(repo.main, 'tools/copy.py', 'source = 1' + chr(10) + 'more = 2' + chr(10))
    put(repo.main, 'tools/source.py', 'source = 1' + chr(10) + 'more = 2' + chr(10) + 'extra = 3' + chr(10))
    git_ok(repo.main, 'add', '--', 'tools/copy.py', 'tools/source.py')
    put(repo.main, 'aaa.py', 'a = 1')
    nul = chr(0).encode()
    assert (b'C  tools/copy.py' + nul + b'tools/source.py' + nul) in status_bytes(repo.main)
    first = snap(repo)
    assert snap(repo) == first
    put(repo.main, 'aaa.py', 'a = 2')
    assert snap(repo) != first
    put(repo.main, 'tools/copy.py', 'changed')
    assert snap(repo) != first


def test_snapshot_symlink_digests_its_text(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch)
    put(repo.main, 'tools/one.txt', 'same bytes')
    put(repo.main, 'tools/two.txt', 'same bytes')
    link = repo.main / 'tools' / 'link'
    try:
        os.symlink('one.txt', link)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f'cannot create a symlink here: {error}')
    first = snap(repo)
    assert snap(repo) == first
    link.unlink()
    os.symlink('two.txt', link)
    assert snap(repo) != first


def test_digest_of_a_link_is_its_text(tmp_path):
    """Runs where creating a symlink needs a privilege too: the link check and readlink are injected."""
    target = tmp_path / 'link'
    target.write_bytes(b'same bytes')
    one = land_state._digest(target, is_link=lambda path: True, readlink=lambda path: 'one.txt')
    two = land_state._digest(target, is_link=lambda path: True, readlink=lambda path: 'two.txt')
    assert one == hashlib.sha256(b'one.txt').hexdigest()
    assert two != one
    assert land_state._digest(target, is_link=lambda path: True, readlink=refuse_read) == '-'


def refuse_read(path):
    raise OSError('gone')


def test_snapshot_plan_outside_main_tree(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch)
    plan = tmp_path / 'plans' / 'outside.md'
    put(tmp_path, 'plans/outside.md', 'plan text')
    first = snap(repo, plan=plan)
    assert re.fullmatch('[0-9a-f]{16}', first)
    put(tmp_path, 'plans/outside.md', 'plan text, edited')
    assert snap(repo, plan=plan) == first


def test_snapshot_other_batch_files_seen(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch)
    first = snap(repo, number=1)
    put(repo.main, 'temp/batch2-task-1-x.txt', 'another batch')
    assert snap(repo, number=1) != first


def test_snapshot_absent_and_folder_digest_dash(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch)
    (repo.main / 'tools' / 'beta.py').unlink()
    first = snap(repo)
    assert snap(repo) == first
    assert land_state._digest(repo.main / 'tools' / 'beta.py') == '-'
    assert land_state._digest(repo.main / 'tools') == '-'


def test_snapshot_unreadable_file_digest_dash(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch)
    put(repo.main, 'tools/alpha.py', 'x = 2')
    readable = snap(repo)

    def refuse(*args, **options):
        raise PermissionError('held')

    patch_all(monkeypatch, 'open', refuse, raising=False)
    unreadable = snap(repo)
    assert re.fullmatch('[0-9a-f]{16}', unreadable)
    assert unreadable != readable


def test_snapshot_never_writes_or_locks(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch)

    def refuse(*args, **options):
        raise AssertionError('snapshot wrote or locked')

    patch_all(monkeypatch, 'write_record', refuse)
    patch_all(monkeypatch, 'land_lock', refuse)
    assert re.fullmatch('[0-9a-f]{16}', snap(repo))


def test_snapshot_git_failure_exit_2(tmp_path, monkeypatch):
    repo = lane_repo(tmp_path, monkeypatch)
    patch_all(monkeypatch, 'run_git', lambda folder, *args, **options: subprocess.CompletedProcess(
        ['git', *args], 128, b'', b'fatal: not a git repository'))
    with pytest.raises(land_state.LandError) as raised:
        snap(repo)
    assert raised.value.code == 2
    assert str(raised.value) == f'git status failed in {repo.main}: fatal: not a git repository'
