"""Tests for `worktrees` (CIDE #22): agent worktrees (`.claude/worktrees/agent-<id>`) listed with a verdict;
`--clean` removes one only when it is on its own branch, every commit that branch ever held is on the main branch, its
tree is clean and its agent is done (named, or idle a day); it reports the rest. Real git repositories: the verdicts
are git's answers, not a model of them."""
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import sessions
import sessions_worktrees
import sessions_worktrees_holds
from land_helpers import COPY_CONFIG, built_once

NOW = datetime.now(timezone.utc)
LATER = NOW + timedelta(hours=sessions.STALE_HOURS + 1)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / 'repo'
    built_once(tmp_path, 'repo', root, lambda folder: build_repo(folder, 'target/\n.claude/\nnotes/\n'))
    return root


def build_repo(root: Path, ignored: str) -> None:
    git(root, 'init', '-q', '-b', 'main')
    with open(root / '.git' / 'config', 'a', encoding='utf-8') as config:
        config.write('[user]\nemail = test@example.com\nname = test\n[core]\nautocrlf = false\n' + COPY_CONFIG)
    (root / '.gitignore').write_text(ignored, encoding='utf-8')
    (root / 'base.txt').write_text('base\n', encoding='utf-8')
    git(root, 'add', '.')
    git(root, 'commit', '-q', '-m', 'base')


def agent(repo: Path, name: str, *commits: str) -> Path:
    """An agent worktree as the Agent tool's isolation makes one: `.claude/worktrees/<name>`, branch
    `worktree-<name>`; each of `commits` = a file's text committed there, one commit each."""
    path = repo / '.claude' / 'worktrees' / name
    git(repo, 'worktree', 'add', '-q', '-b', f'worktree-{name}', str(path), 'HEAD')
    for index, text in enumerate(commits):
        (path / f'{name}-{index}.txt').write_text(text, encoding='utf-8')
        git(path, 'add', '.')
        git(path, 'commit', '-q', '-m', f'{name} work {index}')
    return path


def branches(repo: Path) -> set[str]:
    return set(git(repo, 'branch', '--format=%(refname:short)').split())


def run(repo: Path, now=NOW, clean=False, brief=False, into=None, names=()) -> int:
    return sessions.run_worktrees(repo, now, clean=clean, brief=brief, into=into, names=names)


def test_a_history_line_is_never_an_option_to_git(repo, tmp_path, capsys):
    """Fault: a chat that writes in `.git` has `worktrees`, run by another, empty any file of the user's."""
    path, kept = agent(repo, 'agent-a1'), tmp_path / 'kept.txt'
    kept.write_text('mine', encoding='utf-8')
    commit = git(repo, 'rev-parse', 'HEAD').strip()
    with open(repo / '.git' / 'logs' / 'refs' / 'heads' / 'worktree-agent-a1', 'ab') as log:
        log.write(f'{commit} {commit} a <a@b> 1700000000 +0000\tx\r--output={kept.as_posix()}\n'.encode())
    run(repo, clean=True, names=['agent-a1'])
    assert kept.read_text(encoding='utf-8') == 'mine' and path.exists()
    assert 'no branch history (reflog): look by hand' in capsys.readouterr().out


@pytest.mark.parametrize('subject', ['one\u2028two', 'one'])
def test_a_commit_on_no_branch_keeps_the_tree_whatever_its_log_line_holds(repo, capsys, subject):
    """Fault: a log line the reader cannot take apart counts as no log, and the only copy of a commit goes."""
    path = agent(repo, 'agent-a1')
    git(path, 'checkout', '-q', '--detach')
    git(path, 'commit', '-q', '--allow-empty', '-m', subject, '--')
    git(path, 'checkout', '-q', 'worktree-agent-a1')
    if subject == 'one':
        commit = git(repo, 'rev-parse', 'HEAD').strip()
        with open(repo / '.git' / 'worktrees' / 'agent-a1' / 'logs' / 'HEAD', 'ab') as log:
            log.write(f'{commit} {commit} a <a@b> 1700000000 +0000\tx\rtwo\n'.encode())
    run(repo, clean=True, names=['agent-a1'])
    out = capsys.readouterr().out
    assert path.exists() and ('no longer on its branch' in out or 'no HEAD history' in out)


def test_clean_named_removes_a_cherry_picked_clean_worktree_and_its_branch_with_its_ignored_build_folder(repo, capsys):
    path = agent(repo, 'agent-a1', 'done\n')
    (path / 'target').mkdir()
    (path / 'target' / 'big.bin').write_bytes(b'0' * 1024)  # a build folder: ignored, never a reason to keep
    # -x: a new commit id on main, same change. Without it a same-second pick onto the parent is the same commit.
    git(repo, 'cherry-pick', '-x', 'worktree-agent-a1')
    assert run(repo, clean=True, names=['agent-a1']) == 0
    out = capsys.readouterr().out
    assert not path.exists() and 'worktree-agent-a1' not in branches(repo)
    assert 'agent-a1' in out and 'removed' in out


def test_a_bare_clean_keeps_a_merged_one_active_today_and_sweeps_it_once_idle_a_day(repo, capsys):
    # A builder resumed for review fixes works on in the same worktree after its first commits merge (review I2).
    path = agent(repo, 'agent-a2', 'done\n')
    git(repo, 'merge', '-q', '--ff-only', 'worktree-agent-a2')
    assert run(repo, clean=True) == 0
    out = capsys.readouterr().out
    assert path.exists() and 'worktree-agent-a2' in branches(repo)
    assert 'once its agent is done' in out and '--clean agent-a2' in out
    assert run(repo, now=LATER, clean=True) == 0
    assert not path.exists() and 'worktree-agent-a2' not in branches(repo)


def with_build(path: Path, size: int = 4096) -> Path:
    (path / 'target').mkdir()
    (path / 'target' / 'big.bin').write_bytes(b'0' * size)
    return path


def test_a_bare_clean_removes_a_merged_one_with_big_build_output_at_once_and_nothing_less_sure(repo, capsys, monkeypatch):
    monkeypatch.setattr(sessions_worktrees, 'BIG_BUILD', 4096)
    merged = with_build(agent(repo, 'agent-b1', 'one\n'))
    small = with_build(agent(repo, 'agent-b2', 'two\n'), 100)
    noted = with_build(agent(repo, 'agent-b3', 'three\n'))
    (noted / 'notes').mkdir()
    (noted / 'notes' / 'report.md').write_text('evidence\n', encoding='utf-8')
    dirty = with_build(agent(repo, 'agent-b4', 'four\n'))
    (dirty / 'base.txt').write_text('edited\n', encoding='utf-8')
    git(repo, 'cherry-pick', '-x', *(f'worktree-agent-b{index}' for index in range(1, 5)))
    unmerged = with_build(agent(repo, 'agent-b5', 'five\n'))
    building = with_build(agent(repo, 'agent-b6'))  # nothing committed yet: its agent may be building now
    forwarded = with_build(agent(repo, 'agent-b7'))
    git(forwarded, 'reset', '-q', '--hard', 'HEAD~1')
    git(forwarded, 'merge', '-q', '--ff-only', 'main')  # main's commits, none of its own
    resumed = with_build(agent(repo, 'agent-b8', 'eight\n'))
    git(repo, 'cherry-pick', '-x', 'worktree-agent-b8')
    quiet = NOW + timedelta(hours=sessions_worktrees.QUIET_HOURS, minutes=10)
    assert run(repo, clean=True) == 0
    assert merged.exists()  # written to within the hour
    os.utime(resumed / 'target' / 'big.bin', (quiet.timestamp() - 60,) * 2)  # built in again since its last commit
    assert run(repo, now=quiet, clean=True) == 0
    assert not merged.exists() and 'worktree-agent-b1' not in branches(repo)
    assert all(path.exists() for path in (small, noted, dirty, unmerged, building, forwarded, resumed))


def test_a_name_may_be_the_agent_id_or_the_worktree_path(repo):
    first = agent(repo, 'agent-a3', 'one\n')
    second = agent(repo, 'agent-a4', 'two\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-a3', 'worktree-agent-a4')
    assert run(repo, clean=True, names=['a3', str(second)]) == 0
    assert not first.exists() and not second.exists()


def test_a_name_with_no_agent_worktree_refuses_and_removes_nothing(repo):
    path = agent(repo, 'agent-a5', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-a5')
    with pytest.raises(sessions.Refusal, match='No agent worktree agent-zz here'):
        run(repo, clean=True, names=['agent-a5', 'agent-zz'])
    assert path.exists()


def test_an_unmerged_worktree_is_kept_and_reported_even_when_named(repo, capsys):
    path = agent(repo, 'agent-b1', 'not on main\n')
    assert run(repo, now=LATER, clean=True) == 0
    assert run(repo, clean=True, names=['agent-b1']) == 0
    out = capsys.readouterr().out
    assert path.exists() and 'worktree-agent-b1' in branches(repo)
    assert 'agent-b1' in out and '1 commit not on main' in out and 'removed' not in out


def test_uncommitted_work_is_kept_even_when_every_commit_is_merged(repo, capsys):
    path = agent(repo, 'agent-b2', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-b2')
    (path / 'notes.txt').write_text('never committed\n', encoding='utf-8')
    assert run(repo, now=LATER, clean=True, names=['agent-b2']) == 0
    out = capsys.readouterr().out
    assert path.exists() and 'worktree-agent-b2' in branches(repo)
    assert '1 uncommitted change' in out


def test_one_with_no_commits_is_kept_while_its_agent_may_be_running_and_goes_once_named_or_idle(repo, capsys):
    young = agent(repo, 'agent-c1')
    named = agent(repo, 'agent-c2')
    assert run(repo, clean=True) == 0
    assert young.exists() and named.exists() and 'once its agent is done' in capsys.readouterr().out
    assert run(repo, clean=True, names=['agent-c2']) == 0
    assert young.exists() and not named.exists()
    assert run(repo, now=LATER, clean=True) == 0
    assert not young.exists() and 'worktree-agent-c1' not in branches(repo)


def test_a_locked_worktree_is_kept(repo, capsys):
    path = agent(repo, 'agent-d1', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-d1')
    git(repo, 'worktree', 'lock', str(path))
    assert run(repo, now=LATER) == 0
    out = capsys.readouterr().out
    assert 'kept: locked' in out and 'removable' not in out  # the verdict, not only git's own refusal
    assert run(repo, now=LATER, clean=True, names=['agent-d1']) == 0
    assert path.exists()


def claude_locked(repo: Path, name: str, pid: int, *commits: str) -> Path:
    """An agent worktree locked as Claude Code locks one before its isolation check (j185), which never unlocks it
    when the check refuses."""
    path = agent(repo, name, *commits)
    git(repo, 'worktree', 'lock', '--reason', f'claude agent {name} (pid {pid})', str(path))
    return path


def owners(monkeypatch, running: set[int]) -> None:
    monkeypatch.setattr(sessions_worktrees, 'owner_running', lambda pid: pid in running)


def test_a_claude_agent_lock_whose_process_ended_is_released_and_the_tree_removed(repo, capsys, monkeypatch):
    path = claude_locked(repo, 'agent-l1', 4242)
    owners(monkeypatch, set())
    assert run(repo, now=LATER, clean=True) == 0
    out = capsys.readouterr().out
    assert not path.exists() and 'worktree-agent-l1' not in branches(repo)  # git refuses a locked tree: unlocked first
    assert 'removed' in out and 'pid 4242' in out and 'unlocked first' in out


def test_a_claude_agent_lock_whose_process_ended_still_keeps_unmerged_work(repo, capsys, monkeypatch):
    path = claude_locked(repo, 'agent-l2', 4242, 'not on main\n')
    owners(monkeypatch, set())
    assert run(repo, now=LATER, clean=True, names=['agent-l2']) == 0
    out = capsys.readouterr().out
    assert path.exists() and '1 commit not on main' in out
    assert 'locked' in git(repo, 'worktree', 'list', '--porcelain')  # never unlocked when kept


def test_a_claude_agent_lock_whose_process_runs_keeps_the_tree(repo, capsys, monkeypatch):
    path = claude_locked(repo, 'agent-l3', 4243)
    owners(monkeypatch, {4243})
    assert run(repo, now=LATER, clean=True) == 0
    out = capsys.readouterr().out
    assert path.exists() and 'kept: locked by live pid 4243' in out


def test_named_a_live_lock_on_a_clean_tree_with_no_commits_of_its_own_is_released_and_said(repo, capsys, monkeypatch):
    path = claude_locked(repo, 'agent-l4', 4244)
    owners(monkeypatch, {4244})
    assert run(repo, clean=True, names=['agent-l4']) == 0
    out = capsys.readouterr().out
    assert not path.exists() and 'worktree-agent-l4' not in branches(repo)
    assert 'live pid 4244' in out and 'no commits of its own' in out and 'unlocked first' in out


def test_named_a_live_lock_on_a_dirty_tree_is_kept(repo, capsys, monkeypatch):
    path = claude_locked(repo, 'agent-l5', 4245)
    (path / 'notes.txt').write_text('never committed\n', encoding='utf-8')
    owners(monkeypatch, {4245})
    assert run(repo, clean=True, names=['agent-l5']) == 0
    out = capsys.readouterr().out
    assert path.exists() and 'kept: locked by live pid 4245' in out and '1 uncommitted change' in out


def test_named_a_live_lock_on_a_tree_with_commits_of_its_own_is_kept_even_when_merged(repo, capsys, monkeypatch):
    path = claude_locked(repo, 'agent-l6', 4246, 'done\n')
    git(repo, 'merge', '-q', '--ff-only', 'worktree-agent-l6')
    owners(monkeypatch, {4246})
    assert run(repo, clean=True, names=['agent-l6']) == 0
    out = capsys.readouterr().out
    assert path.exists() and 'kept: locked by live pid 4246' in out


def ended_pid() -> int:
    ended = subprocess.run([sys.executable, '-c', 'import os; print(os.getpid())'], capture_output=True, text=True,
                           check=True)
    return int(ended.stdout)


def test_the_lock_owner_check_sees_this_process_running_and_an_ended_one_gone(monkeypatch):
    monkeypatch.setattr(sessions_worktrees, 'owner_in_view', lambda pid: True, raising=False)  # not the real ~/.claude
    assert sessions_worktrees.owner_running(os.getpid())
    assert not sessions_worktrees.owner_running(ended_pid())


def test_a_claude_agent_lock_whose_pid_this_process_cannot_see_counts_as_running(repo, capsys, monkeypatch):
    pid = ended_pid()  # reads ended from here, as every host pid does from inside the Bash sandbox
    path = claude_locked(repo, 'agent-l7', pid)
    monkeypatch.setattr(sessions_worktrees, 'owner_in_view', lambda pid: False, raising=False)
    assert run(repo, now=LATER, clean=True) == 0
    out = capsys.readouterr().out
    assert path.exists() and f'kept: locked by live pid {pid}' in out


def test_the_view_check_reads_the_sandbox_and_the_session_records(tmp_path):
    view = getattr(sessions_worktrees, 'owner_in_view')
    host, sandbox = 'linux:m1:pid:[1]', 'linux:m1:pid:[2]'
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path)}
    assert view(4242, env, host)  # no records: nothing says this process is elsewhere
    assert not view(4242, {**env, 'SANDBOX_RUNTIME': '1'}, host)
    (tmp_path / 'sessions').mkdir()
    (tmp_path / 'sessions' / '4242.json').write_text(
        '{"pid": 4242, "sessionId": "abc", "pidDomain": "linux:m1:pid:[1]"}', encoding='utf-8')
    assert view(4242, env, host)
    assert not view(4242, env, sandbox)  # the host's record, read from another PID namespace
    assert not view(77, env, sandbox)  # any pid: this process sees none of the host's
    (tmp_path / 'sessions' / '5151.json').write_text(
        '{"pid": 5151, "sessionId": "def", "pidDomain": "win32:other"}', encoding='utf-8')
    assert not view(5151, env, host)  # the owner's record is another machine's
    assert view(4242, env, host)


def failing_git(monkeypatch, *failing: tuple) -> None:
    real = sessions_worktrees._git

    def fake(cwd, *args):
        if any(pair in zip(args, args[1:]) for pair in failing):  # options may stand before the verb
            return subprocess.CompletedProcess(['git', *args], 1, '', 'fatal: made to fail')
        return real(cwd, *args)
    monkeypatch.setattr(sessions_worktrees, '_git', fake)


def test_a_failed_remove_puts_the_claude_lock_back_as_it_was(repo, capsys, monkeypatch):
    path = claude_locked(repo, 'agent-l8', 4247)
    owners(monkeypatch, set())
    failing_git(monkeypatch, ('worktree', 'remove'))
    assert run(repo, now=LATER, clean=True) == 0
    assert path.exists() and 'locked claude agent agent-l8 (pid 4247)' in git(repo, 'worktree', 'list', '--porcelain')


def test_a_failed_relock_says_the_lock_is_gone(repo, capsys, monkeypatch):
    path = claude_locked(repo, 'agent-l9', 4248)
    owners(monkeypatch, set())
    failing_git(monkeypatch, ('worktree', 'remove'), ('worktree', 'lock'))
    assert run(repo, now=LATER, clean=True) == 0
    out = capsys.readouterr().out
    assert path.exists() and 'lock is gone' in out


def test_a_detached_worktree_is_kept(repo, capsys):
    path = repo / '.claude' / 'worktrees' / 'agent-d2'
    git(repo, 'worktree', 'add', '-q', '--detach', str(path), 'HEAD')
    assert run(repo, now=LATER, clean=True) == 0
    assert path.exists() and 'no branch (detached HEAD)' in capsys.readouterr().out


def test_one_on_a_branch_not_its_own_is_kept_and_that_branch_survives(repo, capsys):
    git(repo, 'branch', 'release')  # merged: at main's tip
    path = agent(repo, 'agent-r1')
    git(path, 'switch', '-q', 'release')
    assert run(repo, now=LATER, clean=True) == 0
    out = capsys.readouterr().out
    assert path.exists() and 'release' in branches(repo)
    assert 'on branch release, not its own' in out


def test_one_on_the_branch_work_goes_to_is_kept_and_that_branch_survives(repo, capsys):
    git(repo, 'switch', '-q', '-c', 'dev')
    path = agent(repo, 'agent-r2')
    git(path, 'switch', '-q', 'main')
    assert run(repo, now=LATER, clean=True, into='main') == 0
    assert path.exists() and 'main' in branches(repo)
    assert 'on branch main, not its own' in capsys.readouterr().out


def test_one_whose_own_branch_is_the_branch_work_goes_to_is_kept(repo, capsys):
    path = agent(repo, 'agent-r3', 'done\n')
    assert run(repo, now=LATER, clean=True, into='worktree-agent-r3') == 0
    assert path.exists() and 'worktree-agent-r3' in branches(repo)
    assert 'its branch worktree-agent-r3 is the one work goes to' in capsys.readouterr().out


def test_commits_reset_away_from_its_branch_keep_it(repo, capsys):
    path = agent(repo, 'agent-m1', 'kept nowhere else\n')
    git(path, 'reset', '-q', '--hard', 'HEAD~1')
    assert run(repo, now=LATER, clean=True) == 0
    out = capsys.readouterr().out
    assert path.exists() and 'worktree-agent-m1' in branches(repo)
    assert '1 commit no longer on its branch (reset away or made on a detached HEAD), not on main' in out


def test_commits_made_on_a_detached_head_in_it_keep_it(repo, capsys):
    path = agent(repo, 'agent-m5')
    git(path, 'checkout', '-q', '--detach')
    (path / 'loose.txt').write_text('only on a detached head\n', encoding='utf-8')
    git(path, 'add', '.')
    git(path, 'commit', '-q', '-m', 'detached work')
    git(path, 'checkout', '-q', 'worktree-agent-m5')  # the commit is now only in this worktree's HEAD log
    assert run(repo, clean=True, names=['agent-m5']) == 0
    out = capsys.readouterr().out
    assert path.exists() and '1 commit no longer on its branch' in out


def test_a_commit_amended_away_does_not_keep_it(repo):
    path = agent(repo, 'agent-m6', 'first\n')
    (path / 'agent-m6-0.txt').write_text('amended\n', encoding='utf-8')
    git(path, 'commit', '-q', '-a', '--amend', '-m', 'amended')  # the first version is replaced, by intent
    git(repo, 'merge', '-q', '--ff-only', 'worktree-agent-m6')
    assert run(repo, clean=True, names=['agent-m6']) == 0
    assert not path.exists()


def test_a_merge_commit_not_on_main_keeps_it(repo, capsys):
    git(repo, 'switch', '-q', '-c', 'side')
    (repo / 'side.txt').write_text('side\n', encoding='utf-8')
    git(repo, 'add', '.')
    git(repo, 'commit', '-q', '-m', 'side')
    git(repo, 'switch', '-q', 'main')
    path = agent(repo, 'agent-m7')
    git(path, 'merge', '-q', '--no-ff', '--no-commit', 'side')
    (path / 'evil.txt').write_text('only in the merge\n', encoding='utf-8')  # content no plain commit holds
    git(path, 'add', '.')
    git(path, 'commit', '-q', '-m', 'merge side')
    git(repo, 'cherry-pick', '-x', 'side')
    assert run(repo, now=LATER, clean=True) == 0
    out = capsys.readouterr().out
    assert path.exists() and '1 merge commit not on main' in out


def test_commits_reset_away_whose_change_is_on_main_do_not_keep_it(repo):
    path = agent(repo, 'agent-m2', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-m2')
    git(path, 'reset', '-q', '--hard', 'main')  # the agent took main's copy of its own change
    assert run(repo, now=LATER, clean=True) == 0
    assert not path.exists()


def test_a_tag_named_like_the_main_branch_does_not_stand_in_for_it(repo, capsys):
    path = agent(repo, 'agent-m3', 'only on the tag\n')
    git(repo, 'tag', 'main', 'worktree-agent-m3')  # holds the work; the branch main does not
    assert run(repo, now=LATER, clean=True) == 0
    out = capsys.readouterr().out
    assert path.exists() and '1 commit not on main' in out


def test_a_squash_of_several_commits_does_not_match_them_and_keeps_it(repo, capsys):
    path = agent(repo, 'agent-m4', 'one\n', 'two\n')
    git(repo, 'merge', '-q', '--squash', 'worktree-agent-m4')
    git(repo, 'commit', '-q', '-m', 'squash')
    assert run(repo, now=LATER, clean=True) == 0
    assert path.exists() and '2 commits not on main' in capsys.readouterr().out


def test_clean_leaves_other_worktrees_entries_alone_even_when_their_folder_is_gone(repo):
    own = repo.parent / 'my-own-tree'
    git(repo, 'worktree', 'add', '-q', '-b', 'my-own-tree', str(own), 'HEAD')
    shutil.rmtree(own)  # say, on a drive not mounted now
    gone = agent(repo, 'agent-p6', 'done\n')
    shutil.rmtree(gone)
    assert run(repo, now=LATER, clean=True) == 0
    listed = git(repo, 'worktree', 'list', '--porcelain')
    assert 'my-own-tree' in listed and 'agent-p6' not in listed


def test_a_worktree_whose_folder_is_gone_loses_its_entry_and_keeps_its_branch(repo, capsys):
    path = agent(repo, 'agent-p1', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-p1')
    shutil.rmtree(path)
    assert run(repo, now=LATER, clean=True) == 0
    out = capsys.readouterr().out
    assert 'folder gone' in out and 'worktree-agent-p1' in branches(repo)
    assert 'agent-p1' not in git(repo, 'worktree', 'list')


def test_a_branch_with_no_history_to_check_is_kept(repo, capsys):
    path = agent(repo, 'agent-p2', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-p2')
    (repo / '.git' / 'logs' / 'refs' / 'heads' / 'worktree-agent-p2').unlink()
    assert run(repo, now=LATER, clean=True) == 0
    assert path.exists() and 'no branch history (reflog): look by hand' in capsys.readouterr().out


def test_a_git_cherry_failure_keeps_it(repo, capsys, monkeypatch):
    path = agent(repo, 'agent-p3', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-p3')
    real = sessions_worktrees._git

    def failing(cwd, *args):
        if 'cherry' in args:
            return subprocess.CompletedProcess(['git', *args], 128, '', 'fatal: boom')
        return real(cwd, *args)

    monkeypatch.setattr(sessions_worktrees, '_git', failing)
    assert run(repo, now=LATER, clean=True) == 0
    assert path.exists() and 'git cherry failed' in capsys.readouterr().out


def test_a_git_that_cannot_start_keeps_that_one_and_the_rest_still_run(repo, capsys, monkeypatch):
    held = agent(repo, 'agent-p4', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-p4')
    merged = agent(repo, 'agent-p5', 'merged\n')
    git(repo, 'merge', '-q', '--no-edit', 'worktree-agent-p5')
    real = subprocess.run

    def too_long(argv, *args, **kwargs):  # Windows, a reflog of ~800 shas: WinError 206, command line too long
        if 'merge-base' in argv:
            raise FileNotFoundError(2, 'The filename or extension is too long')
        return real(argv, *args, **kwargs)

    monkeypatch.setattr(sessions_worktrees.subprocess, 'run', too_long)
    assert run(repo, now=LATER, clean=True) == 0
    out = capsys.readouterr().out
    assert held.exists() and 'git merge-base failed' in out
    assert not merged.exists()


def test_a_file_written_after_the_last_check_keeps_the_tree(repo, capsys, monkeypatch):
    """Fault: the removal is forced, so git looks at nothing: without a status right before it the file is gone."""
    path = agent(repo, 'agent-p7', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-p7')
    real, asked = sessions_worktrees_holds.loose_entries, []

    def then_written(tree, ignored):
        asked.append(tree)
        if len(asked) == 2:  # the scan asks first, the second time is the last question before the removal
            (path / 'late.txt').write_text('late\n', encoding='utf-8')
        return real(tree, ignored)

    monkeypatch.setattr(sessions_worktrees_holds, 'loose_entries', then_written)
    assert run(repo, clean=True, names=['agent-p7']) == 0
    assert (path / 'late.txt').is_file() and len(asked) == 2
    out = capsys.readouterr().out
    assert 'it contains modified or untracked files' in out and 'delete the folder' not in out, out


def test_a_repository_with_worktree_settings_keeps_its_trees_and_says_why(repo, capsys):
    """Fault: every tree stays for good, and nobody can tell what keeps it."""
    path = agent(repo, 'agent-p8', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-p8')
    git(repo, 'config', 'extensions.worktreeConfig', 'true')
    run(repo, clean=True, names=['agent-p8'])
    assert path.is_dir() and 'extensions.worktreeConfig' in capsys.readouterr().out
    git(repo, 'config', '--unset', 'extensions.worktreeConfig')
    held = repo / '.git' / 'worktrees' / 'agent-p8' / 'config.worktree'
    held.write_text('', encoding='utf-8')
    run(repo, clean=True, names=['agent-p8'])
    assert path.is_dir() and 'config.worktree' in capsys.readouterr().out
    held.unlink()  # the way out the line names
    run(repo, clean=True, names=['agent-p8'])
    assert not path.exists()


def test_a_commit_landing_after_the_scan_keeps_the_branch_when_the_tree_goes(repo, capsys, monkeypatch):
    # F6: the verdict comes from the scan; an agent still finishing commits before its tree's turn in the loop
    path = agent(repo, 'agent-p6', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-p6')
    real = sessions_worktrees._git

    def late_commit(cwd, *args):
        if 'remove' in args and Path(args[-1]).name == path.name:
            (path / 'late.txt').write_text('late\n', encoding='utf-8')
            git(path, 'add', '.')
            git(path, 'commit', '-q', '-m', 'late work')
        return real(cwd, *args)

    monkeypatch.setattr(sessions_worktrees, '_git', late_commit)
    assert run(repo, clean=True, names=['agent-p6']) == 0
    out = capsys.readouterr().out
    assert not path.exists() and 'worktree-agent-p6' in branches(repo)
    assert 'removed; branch kept: 1 commit not on main' in out


def test_an_ignored_build_folder_is_named_in_the_listing_and_the_outcome(repo, capsys):
    path = agent(repo, 'agent-i1', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-i1')
    (path / 'target').mkdir()
    (path / 'target' / 'big.bin').write_bytes(b'0' * 1024)
    assert run(repo, now=LATER) == 0
    assert 'removable (ignored content goes with it: target/)' in capsys.readouterr().out
    assert run(repo, now=LATER, clean=True) == 0
    out = capsys.readouterr().out
    assert not path.exists() and 'removed (ignored content deleted: target/)' in out


def test_the_full_listing_shows_each_trees_size_on_disk_and_their_total(repo, capsys):
    """j188: an asset-heavy repo's two agent trees held 28.6 GB unseen. Size = the whole folder, build output too."""
    first = agent(repo, 'agent-m1')
    agent(repo, 'agent-m2')
    (first / 'target').mkdir()
    (first / 'target' / 'big.bin').write_bytes(b'0' * 3 * sessions_worktrees.MB)
    assert run(repo) == 0
    lines = capsys.readouterr().out.splitlines()
    assert '  3.0 MB  ' in next(line for line in lines if line.startswith('  agent-m1  '))
    assert '  0.0 MB  ' in next(line for line in lines if line.startswith('  agent-m2  '))
    assert '  On disk: 3.0 MB in all (2 agent worktrees).' in lines


def outside_folder(tmp_path) -> Path:
    """2 MiB in a folder beside the measured one."""
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'store.bin').write_bytes(b'0' * 2 * sessions_worktrees.MB)
    return outside


def measured_folder(tmp_path) -> Path:
    folder = tmp_path / 'tree'
    folder.mkdir()
    (folder / 'a.txt').write_bytes(b'x' * 100)
    return folder


@pytest.mark.skipif(sys.platform != 'win32', reason='a junction is a Windows folder link')
def test_the_size_walk_never_follows_a_junction(tmp_path):
    """j188 review M4: os.path.islink says False for a junction, so os.walk went through it (pnpm's node_modules)."""
    outside = outside_folder(tmp_path)
    folder = measured_folder(tmp_path)
    subprocess.run(['cmd', '/c', 'mklink', '/J', str(folder / 'linked'), str(outside)], check=True, capture_output=True)
    assert (folder / 'linked' / 'store.bin').is_file()  # the junction works
    assert sessions_worktrees._measure(folder, ['.']) == (1, 100)
    assert sessions_worktrees._measure(folder, ['linked'])[1] < sessions_worktrees.MB  # named alone: still not walked


def test_the_size_walk_never_follows_a_symlink(tmp_path):
    outside = outside_folder(tmp_path)
    folder = measured_folder(tmp_path)
    try:
        os.symlink(outside, folder / 'linked', target_is_directory=True)
        os.symlink(outside / 'store.bin', folder / 'store.bin')
    except OSError as error:  # Windows without the symlink privilege (no Developer Mode)
        pytest.skip(f'no symlinks here: {error}')
    assert sessions_worktrees._measure(folder, ['.']) == (1, 100)


def test_the_size_walk_takes_sizes_from_the_folder_reads_not_a_stat_per_file(tmp_path, monkeypatch):
    """j188 review M5: a stat per file made a bare `worktrees` slow on big trees (a Rust target/: 1e5 files and more)."""
    folder = measured_folder(tmp_path)
    for index in range(50):
        (folder / f'f{index}.txt').write_bytes(b'y')
    calls = []
    real_stat, real_lstat = os.stat, os.lstat

    def counted(real):
        def call(*args, **kwargs):
            calls.append(args)
            return real(*args, **kwargs)
        return call
    monkeypatch.setattr(os, 'stat', counted(real_stat))
    monkeypatch.setattr(os, 'lstat', counted(real_lstat))
    assert sessions_worktrees._measure(folder, ['.']) == (51, 150)
    assert len(calls) < 10, len(calls)


def test_the_brief_line_measures_no_folder(repo, monkeypatch):
    """--brief runs after every Agent call: it walks no tree."""
    agent(repo, 'agent-m3')

    def walked(*args):
        raise AssertionError('--brief measured a folder')
    monkeypatch.setattr(sessions_worktrees, '_measure', walked)
    assert run(repo, brief=True) == 0


def merged_with_notes(repo, name):
    """A merged agent worktree holding an ignored non-build folder (notes/: 2 files, 17 bytes) and a build folder."""
    path = agent(repo, name, 'done\n')
    git(repo, 'cherry-pick', '-x', f'worktree-{name}')
    (path / 'notes').mkdir()
    (path / 'notes' / 'x.md').write_bytes(b'evidence\n')
    (path / 'notes' / 'y.md').write_bytes(b'more\n')
    (path / 'target').mkdir()
    (path / 'target' / 'big.bin').write_bytes(b'0' * 100)
    return path


def test_a_bulk_clean_keeps_a_tree_with_ignored_files_that_are_not_build_output_and_names_them(repo, capsys):
    # F7: a report or evidence under an ignored folder (Sinter: docs/, temp/) would go with the tree unseen
    path = merged_with_notes(repo, 'agent-i2')
    assert run(repo, now=LATER) == 0
    listing = capsys.readouterr().out
    assert 'kept: ignored files that are not build output: notes/' in listing and 'removable (' not in listing
    assert run(repo, now=LATER, clean=True) == 0
    out = capsys.readouterr().out
    assert (path / 'notes' / 'x.md').exists() and 'worktree-agent-i2' in branches(repo)
    assert 'kept: ignored files that are not build output: notes/' in out and '--clean agent-i2' in out


def test_a_named_clean_removes_a_tree_with_such_files_and_lists_them_with_their_size_first(repo, capsys):
    # I2 ruling (b): the controller named it, its agent is done and its report read
    path = merged_with_notes(repo, 'agent-i3')
    assert run(repo, now=LATER, names=['agent-i3']) == 0
    listing = capsys.readouterr().out
    assert 'removable (ignored content goes with it: 2 files, 14 bytes: notes/' in listing, listing
    assert run(repo, clean=True, names=['agent-i3']) == 0
    out = capsys.readouterr().out
    assert not path.exists() and 'worktree-agent-i3' not in branches(repo)
    assert out.index('2 files, 14 bytes') < out.index('Agent worktrees in')
    assert 'ignored files deleted with agent-i3: 2 files, 14 bytes' in out and '    notes/' in out
    assert 'removed (ignored content deleted: notes/, target/)' in out


def test_a_named_clean_keeps_an_edit_git_is_told_not_to_look_at(repo, capsys):
    path = agent(repo, 'agent-h1')
    git(path, 'update-index', '--skip-worktree', 'base.txt')
    (path / 'base.txt').write_text('an edit status never shows\n', encoding='utf-8')
    run(repo, clean=True, names=['agent-h1'])
    assert (path / 'base.txt').is_file() and 'files git skips checking' in capsys.readouterr().out


def own_ref(tree, name='refs/worktree/kept'):
    """A commit that only a reference of the tree's own names: git deletes the reference with the tree."""
    made = git(tree, 'commit-tree', 'HEAD^{tree}', '-p', 'HEAD', '-m', 'kept aside').strip()
    git(tree, 'update-ref', name, made)
    return made


@pytest.mark.parametrize('ref', ['refs/worktree/a\u2028b', 'refs/bisect/bad', 'refs/rewritten/onto'])
def test_a_commit_only_the_trees_own_reference_names_keeps_the_tree_and_its_entry(repo, capsys, ref):
    path, missing, spare = agent(repo, 'agent-w1'), agent(repo, 'agent-w2'), agent(repo, 'agent-w3')
    for tree in (path, missing):
        own_ref(tree, ref)
    git(repo, 'tag', '-a', '-m', 'held', 'held', 'HEAD')
    git(spare, 'update-ref', ref, 'refs/tags/held')  # the tag's own object: held there too
    shutil.rmtree(missing)
    run(repo, now=LATER, clean=True)
    said = capsys.readouterr().out
    listed = git(repo, 'worktree', 'list')
    assert path.is_dir() and 'agent-w2' in listed and said.count(ref) == 2, said
    assert not spare.exists(), said


def test_the_entry_of_a_missing_tree_stays_for_a_commit_only_its_head_names(repo, capsys):
    """Fault: `--clean` drops the entry, says "branch kept", and the commit is nowhere."""
    apart, back, staged = agent(repo, 'agent-w4'), agent(repo, 'agent-w5'), agent(repo, 'agent-w6')
    for tree in (apart, back):
        git(tree, 'switch', '-q', '--detach')
        git(tree, 'commit', '-q', '--allow-empty', '-m', 'on no branch')
    lost = git(back, 'rev-parse', 'HEAD').strip()
    git(back, 'switch', '-q', 'worktree-agent-w5')
    for name, text in (('new.txt', 'never committed'), ('same.txt', (repo / 'base.txt').read_text(encoding='utf-8'))):
        (staged / name).write_text(text, encoding='utf-8')
    git(staged, 'add', 'new.txt', 'same.txt')
    for tree in (apart, back, staged):
        shutil.rmtree(tree)
    run(repo, now=LATER, clean=True)
    listed, said = git(repo, 'worktree', 'list'), capsys.readouterr().out
    assert 'agent-w4' in listed and 'agent-w5' in listed and lost[:12] in said, said
    assert 'agent-w6' in listed and 'new.txt, only staged' in said and 'same.txt' not in said, said
    git(repo, 'tag', 'wanted', lost)
    run(repo, now=LATER, clean=True)
    assert 'agent-w5' not in git(repo, 'worktree', 'list')


def test_a_repository_in_build_output_keeps_a_tree_from_a_bulk_clean_and_a_worktree_there_from_any(repo, capsys):
    cloned, holder = agent(repo, 'agent-h2'), agent(repo, 'agent-h3')
    git(repo, 'init', '-q', str(cloned / 'target' / 'inner'))
    git(repo, 'worktree', 'add', '-q', '-b', 'pages', str(holder / 'target' / 'pages'), 'HEAD')
    run(repo, now=LATER, clean=True)
    assert (cloned / 'target' / 'inner' / '.git').is_dir()
    run(repo, clean=True, names=['agent-h3'])
    assert (holder / 'target' / 'pages' / 'base.txt').is_file()
    assert 'another worktree lies in it' in capsys.readouterr().out


def test_a_named_clean_still_keeps_unmerged_work_whatever_is_ignored_in_it(repo, capsys):
    path = agent(repo, 'agent-i4', 'not merged\n')
    (path / 'notes').mkdir()
    (path / 'notes' / 'x.md').write_text('evidence\n', encoding='utf-8')
    for names in ([], ['agent-i4']):
        assert run(repo, now=LATER, clean=True, names=names) == 0
        assert '1 commit not on main' in capsys.readouterr().out
        assert (path / 'notes' / 'x.md').exists() and 'worktree-agent-i4' in branches(repo)


def test_an_ignored_file_under_a_folder_named_like_build_output_is_not_build_output(repo, capsys):
    # M6: `tools/out/run.log` is ignored by `*.log`; `out` is no ignored folder, so the log is judged by its own name
    (repo / '.gitignore').write_text('target/\n.claude/\nnotes/\n*.log\n', encoding='utf-8')
    (repo / 'tools' / 'out').mkdir(parents=True)
    (repo / 'tools' / 'out' / 'keep.txt').write_text('tracked\n', encoding='utf-8')
    git(repo, 'add', '.')
    git(repo, 'commit', '-q', '-m', 'ignore logs')
    path = agent(repo, 'agent-i5', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-i5')
    (path / 'tools' / 'out' / 'run.log').write_text('log\n', encoding='utf-8')
    assert run(repo, now=LATER, clean=True) == 0
    assert (path / 'tools' / 'out' / 'run.log').exists()
    assert 'kept: ignored files that are not build output: tools/out/run.log' in capsys.readouterr().out


def test_a_commit_on_a_detached_head_after_the_scan_keeps_the_tree(repo, capsys, monkeypatch):
    # M1: `worktree remove` deletes the tree's HEAD log, the only record of a detached commit
    path = agent(repo, 'agent-m1', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-m1')

    def detach_and_commit():
        git(path, 'checkout', '-q', '--detach')
        (path / 'late.txt').write_text('late\n', encoding='utf-8')
        git(path, 'add', '.')
        git(path, 'commit', '-q', '-m', 'late work')

    original_clean = sessions_worktrees.clean_judged

    def clean_with_change(main, into, trees, now):
        detach_and_commit()  # after the scan, before the clean's turn for the tree
        return original_clean(main, into, trees, now)

    monkeypatch.setattr(sessions_worktrees, 'clean_judged', clean_with_change)
    assert run(repo, clean=True, names=['agent-m1']) == 0
    out = capsys.readouterr().out
    assert path.exists() and 'worktree-agent-m1' in branches(repo)
    assert 'kept: changed since the scan' in out


def test_an_ignored_file_written_after_the_scan_keeps_the_tree(repo, capsys, monkeypatch):
    # M1: `worktree remove` deletes ignored files without --force
    path = agent(repo, 'agent-m2', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-m2')
    (path / 'target').mkdir()
    original_clean = sessions_worktrees.clean_judged

    def clean_with_change(main, into, trees, now):
        (path / 'notes').mkdir()
        (path / 'notes' / 'late.md').write_text('late\n', encoding='utf-8')
        return original_clean(main, into, trees, now)

    monkeypatch.setattr(sessions_worktrees, 'clean_judged', clean_with_change)
    assert run(repo, clean=True, names=['agent-m2']) == 0
    assert (path / 'notes' / 'late.md').exists() and 'kept: changed since the scan' in capsys.readouterr().out


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows refuses to delete a file a program holds open')
def test_a_remove_stopped_by_a_held_file_says_what_to_do_and_keeps_the_branch(repo, capsys):
    path = agent(repo, 'agent-w1', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-w1')
    (path / 'target').mkdir()
    held = path / 'target' / 'held.bin'
    held.write_bytes(b'0')
    with held.open('rb'):
        assert run(repo, clean=True, names=['agent-w1']) == 0
    out = capsys.readouterr().out
    assert 'git worktree remove failed' in out and 'partly deleted' in out
    assert 'worktree-agent-w1' in branches(repo)


def test_the_main_tree_off_any_branch_needs_into(repo):
    git(repo, 'checkout', '-q', '--detach')
    with pytest.raises(sessions.Refusal, match='not on a branch'):
        run(repo)
    assert run(repo, into='main') == 0


def test_an_unknown_into_refuses(repo):
    with pytest.raises(sessions.Refusal, match='No branch nowhere here'):
        run(repo, into='nowhere')


def test_listing_alone_removes_nothing(repo, capsys):
    path = agent(repo, 'agent-e1', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-e1')
    assert run(repo, now=LATER) == 0
    out = capsys.readouterr().out
    assert path.exists() and 'removable' in out and '--clean' in out


def test_listing_does_not_rewrite_a_worktrees_index_so_its_idle_clock_stands(repo):
    path = agent(repo, 'agent-e2', 'done\n')
    index = Path(git(path, 'rev-parse', '--git-path', 'index').strip())
    index = index if index.is_absolute() else path / index
    old = (NOW - timedelta(days=3)).timestamp()
    os.utime(path / 'base.txt', (old + 60, old + 60))  # same text, new stat: a plain `git status` rewrites the index
    os.utime(index, (old, old))
    assert run(repo) == 0
    assert abs(index.stat().st_mtime - old) < 2


def test_worktrees_that_are_not_an_agents_are_never_touched(repo, tmp_path, capsys):
    mine = repo / '.claude' / 'worktrees' / 'feature'
    git(repo, 'worktree', 'add', '-q', '-b', 'feature', str(mine), 'HEAD')
    beside = tmp_path / 'beside'
    git(repo, 'worktree', 'add', '-q', '-b', 'beside', str(beside), 'HEAD')
    assert run(repo, now=LATER, clean=True) == 0
    assert mine.exists() and beside.exists() and {'feature', 'beside'} <= branches(repo)
    assert 'No agent worktrees' in capsys.readouterr().out


def test_the_listing_shows_other_worktrees_with_size_and_state(repo, tmp_path, capsys):
    beside = tmp_path / 'beside'
    git(repo, 'worktree', 'add', '-q', '--detach', str(beside), 'HEAD')  # as Codex makes them
    with_build(beside, 3 * sessions_worktrees.MB)
    (beside / 'new.txt').write_text('x', encoding='utf-8')
    (beside / 'notes').mkdir()
    (beside / 'notes' / 'r.md').write_text('evidence', encoding='utf-8')
    assert run(repo) == 0
    line = next(line for line in capsys.readouterr().out.splitlines() if beside.as_posix() in line)
    assert 'no branch  3.0 MB (3.0 MB build output)  1 uncommitted change; ignored files not build output: notes/' in line


def test_run_from_inside_an_agent_worktree_reads_the_main_tree(repo, capsys):
    path = agent(repo, 'agent-f1', 'not on main\n')
    assert run(path) == 0
    assert '1 commit not on main' in capsys.readouterr().out


def test_idle_time_never_reads_negative(repo, capsys):
    agent(repo, 'agent-i1', 'not on main\n')
    assert run(repo, now=NOW - timedelta(hours=2)) == 0
    assert 'idle 0 h' in capsys.readouterr().out


def test_agent_branches_left_with_no_worktree_are_listed_with_their_state_never_deleted(repo, capsys):
    merged = agent(repo, 'agent-o1', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-o1')
    unmerged = agent(repo, 'agent-o2', 'not on main\n')
    for path in (merged, unmerged):
        git(repo, 'worktree', 'remove', str(path))
    assert run(repo, now=LATER, clean=True) == 0
    out = capsys.readouterr().out
    assert 'worktree-agent-o1 merged' in out and 'worktree-agent-o2 1 commit not on main' in out
    assert {'worktree-agent-o1', 'worktree-agent-o2'} <= branches(repo)


def test_brief_says_nothing_with_nothing_to_do(repo, capsys):
    agent(repo, 'agent-g1', 'not on main\n')
    assert run(repo, brief=True) == 0
    assert capsys.readouterr().out == ''


def test_brief_names_the_merged_ones_and_the_command(repo, capsys):
    agent(repo, 'agent-h1', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-h1')
    agent(repo, 'agent-h2', 'not on main\n')
    assert run(repo, brief=True) == 0
    line = capsys.readouterr().out
    assert line.count('\n') == 1
    assert 'Agent worktrees here: 2 (1 with nothing unmerged, active in the last day: agent-h1)' in line
    assert 'worktrees --clean' in line
    assert run(repo, now=LATER, brief=True) == 0
    assert '(1 removable now; 1 kept, idle over' in capsys.readouterr().out


def test_brief_flags_day_old_and_too_many(repo, capsys):
    count = sessions.MAX_AGENT_WORKTREES + 1
    for index in range(count):
        agent(repo, f'agent-k{index}', f'not on main {index}\n')
    assert run(repo, brief=True) == 0
    assert f'Agent worktrees here: {count} (more than {sessions.MAX_AGENT_WORKTREES})' in capsys.readouterr().out
    assert run(repo, now=LATER, brief=True) == 0
    assert f'{count} kept, idle over {sessions.STALE_HOURS} h' in capsys.readouterr().out


def test_into_names_the_branch_the_work_goes_to(repo, capsys):
    git(repo, 'branch', 'release')
    agent(repo, 'agent-n0', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-n0')  # on main, not on release
    assert run(repo, now=LATER, clean=True, into='release') == 0
    assert '1 commit not on release' in capsys.readouterr().out


def test_outside_a_repository_it_refuses(tmp_path):
    outside = tmp_path / 'plain'
    outside.mkdir()
    with pytest.raises(sessions.Refusal, match='not in a git repository'):
        run(outside)


def test_the_command_line_reaches_it(repo, monkeypatch, capsys):
    agent(repo, 'agent-n1', 'done\n')
    git(repo, 'cherry-pick', '-x', 'worktree-agent-n1')
    monkeypatch.chdir(repo)
    assert sessions.main(['worktrees', '--clean', 'agent-n1']) == 0
    assert 'worktree-agent-n1' not in branches(repo)


# j232 (design 2026-11-30 D3): run from a workspace board root (cwd's top level holds an agreement with `Style:
# workspace`), `worktrees` covers every repository below it that holds `.claude/worktrees`, each against its own branch.
def make_repo(root: Path) -> Path:
    root.mkdir(parents=True)
    build_repo(root, 'target/\n.claude/\n')
    return root


def agreement(root: Path, style: str = '') -> None:
    rules = root / '.claude' / 'rules'
    rules.mkdir(parents=True, exist_ok=True)
    style_line = f'Style: {style}\n' if style else ''
    (rules / 'sessions.md').write_text(f'<!-- /sessions agreement for: Robin -->\n{style_line}# Working\n',
                                       encoding='utf-8')


@pytest.fixture
def workspace(tmp_path):
    root = make_repo(tmp_path / 'ws')
    agreement(root, 'workspace')
    make_repo(root / 'repoA')
    make_repo(root / 'group' / 'repoB')
    make_repo(root / 'repoC')  # no .claude/worktrees: never named
    (root / 'docs').mkdir()
    return root


def test_a_workspace_root_lists_each_inner_repositorys_trees_under_its_relative_path(workspace, capsys):
    agent(workspace / 'repoA', 'agent-wa', 'not on main\n')
    agent(workspace / 'group' / 'repoB', 'agent-wb', 'not on main\n')
    assert run(workspace / 'docs') == 0  # a folder of the workspace repo: its top level decides
    out = capsys.readouterr().out
    b_at, a_at = out.index('group/repoB:\n'), out.index('repoA:\n')  # the walk's order: folders sorted
    assert b_at < out.index('agent-wb') < a_at < out.index('agent-wa')
    assert f"Agent worktrees in {(workspace / 'repoA').as_posix()} (work goes to main):" in out
    assert f"Agent worktrees in {(workspace / 'group' / 'repoB').as_posix()} (work goes to main):" in out
    assert out.count('1 commit not on main') == 2 and 'repoC' not in out


def test_a_workspace_root_with_no_agent_trees_says_so_once(workspace, capsys):
    assert run(workspace) == 0
    assert capsys.readouterr().out == f'No agent worktrees in any repository of {workspace.as_posix()}.\n'


def test_a_workspace_clean_by_name_finds_the_repository_holding_it(workspace, capsys):
    kept = agent(workspace / 'repoA', 'agent-wc', 'done\n')
    git(workspace / 'repoA', 'cherry-pick', '-x', 'worktree-agent-wc')
    inner = workspace / 'group' / 'repoB'
    path = agent(inner, 'agent-wd', 'done\n')
    git(inner, 'cherry-pick', '-x', 'worktree-agent-wd')
    assert run(workspace, clean=True, names=['wd']) == 0
    out = capsys.readouterr().out
    assert not path.exists() and 'worktree-agent-wd' not in branches(inner)
    assert kept.exists() and 'agent-wc' not in out and 'group/repoB:' in out


def test_a_workspace_clean_of_a_name_no_repository_holds_refuses_and_removes_nothing(workspace):
    path = agent(workspace / 'repoA', 'agent-we', 'done\n')
    git(workspace / 'repoA', 'cherry-pick', '-x', 'worktree-agent-we')
    with pytest.raises(sessions.Refusal, match='No agent worktree agent-zz in any repository'):
        run(workspace, clean=True, names=['agent-we', 'agent-zz'])
    assert path.exists()


def test_a_workspace_brief_gives_one_line_per_repository_needing_attention(workspace, capsys):
    first = workspace / 'repoA'
    agent(first, 'agent-wf', 'done\n')
    git(first, 'cherry-pick', '-x', 'worktree-agent-wf')
    inner = workspace / 'group' / 'repoB'
    agent(inner, 'agent-wg', 'not on main\n')  # recent, unmerged: nothing to say
    assert run(workspace, brief=True) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1 and lines[0].startswith('repoA: Agent worktrees here: 1 (1 with nothing unmerged')
    agent(inner, 'agent-wh', 'done\n')
    git(inner, 'cherry-pick', '-x', 'worktree-agent-wh')
    assert run(workspace, brief=True) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split(':')[0] for line in lines] == ['group/repoB', 'repoA']


def test_a_workspace_into_skips_a_repository_lacking_the_branch_in_one_line(workspace, capsys):
    git(workspace / 'repoA', 'branch', 'release')
    agent(workspace / 'repoA', 'agent-wi', 'not on main\n')
    agent(workspace / 'group' / 'repoB', 'agent-wj', 'not on main\n')
    assert run(workspace, into='release') == 0
    out = capsys.readouterr().out
    assert 'work goes to release' in out and 'agent-wi' in out and 'agent-wj' not in out
    assert out.count('group/repoB') == 1 and 'group/repoB: skipped: No branch release here' in out


def test_a_per_project_agreement_keeps_the_one_repository_output(tmp_path, capsys):
    # D5 pin: no `Style:` line -> the repository's own block exactly as before, a nested repo's trees not looked at.
    root = make_repo(tmp_path / 'proj')
    agreement(root)
    inner = make_repo(root / 'vendor')
    agent(inner, 'agent-wk', 'not on main\n')
    path = agent(root, 'agent-wl', 'not on main\n')
    assert run(root) == 0
    assert capsys.readouterr().out == (f'Agent worktrees in {root.as_posix()} (work goes to main):\n'
                                       f'  agent-wl  worktree-agent-wl  idle 0 h  0.0 MB  {UNMERGED}\n'
                                       '  On disk: 0.0 MB in all (1 agent worktree).\n')  # j232 review M5 (W26)
    assert path.exists()


def test_run_from_inside_an_inner_repository_covers_that_repository_alone(workspace, capsys):
    agent(workspace / 'repoA', 'agent-wm', 'not on main\n')
    agent(workspace / 'group' / 'repoB', 'agent-wn', 'not on main\n')
    assert run(workspace / 'group' / 'repoB') == 0
    assert capsys.readouterr().out == (f"Agent worktrees in {(workspace / 'group' / 'repoB').as_posix()} (work goes "
                                       'to main):\n'
                                       f'  agent-wn  worktree-agent-wn  idle 0 h  0.0 MB  {UNMERGED}\n'
                                       '  On disk: 0.0 MB in all (1 agent worktree).\n')


UNMERGED = 'kept: 1 commit not on main'  # the verdict of a tree with one commit main lacks


def merged_agent(repo: Path, name: str) -> Path:
    path = agent(repo, name, 'done\n')
    git(repo, 'cherry-pick', '-x', f'worktree-{name}')
    return path


def test_a_workspace_clean_by_a_relative_path_names_only_the_repository_under_it(workspace, monkeypatch):
    first = merged_agent(workspace / 'repoA', 'agent-ws')
    second = merged_agent(workspace / 'group' / 'repoB', 'agent-ws')
    monkeypatch.chdir(workspace)  # the command's own folder: a relative path is read from there
    assert run(workspace, clean=True, names=['group/repoB/.claude/worktrees/agent-ws']) == 0
    assert not second.exists() and first.exists()


@pytest.mark.parametrize('relative', [False, True])
def test_a_workspace_clean_by_a_path_no_repository_holds_refuses_naming_the_path(workspace, monkeypatch, relative):
    # j233 review M2: the refusal names the path as given, never a bare agent name
    first = merged_agent(workspace / 'repoA', 'agent-wt')
    monkeypatch.chdir(workspace)
    given = 'repoC/.claude/worktrees/agent-wt' if relative else str(workspace / 'repoC' / '.claude' / 'worktrees'
                                                                    / 'agent-wt')
    with pytest.raises(sessions.Refusal) as refusal:
        run(workspace, clean=True, names=[given])
    assert str(refusal.value) == (f'{given} is not an agent worktree of any repository of {workspace.as_posix()}: '
                                  '`worktrees` lists them.')
    assert first.exists()


def test_a_workspace_clean_of_a_bare_name_two_repositories_hold_refuses_naming_them(workspace):
    first = merged_agent(workspace / 'repoA', 'agent-wr')
    second = merged_agent(workspace / 'group' / 'repoB', 'agent-wr')
    with pytest.raises(sessions.Refusal, match=r'agent-wr is in 2 repositories of .*: group/repoB, repoA'):
        run(workspace, clean=True, names=['wr'])
    assert first.exists() and second.exists()


def test_a_workspace_clean_by_name_whose_repository_refuses_exits_non_zero(workspace, capsys):
    # j232 review M3 (W24): as per project, where the same scan refusal ends the command with exit 2
    path = merged_agent(workspace / 'repoA', 'agent-wp')
    git(workspace / 'repoA', 'checkout', '-q', '--detach')
    assert run(workspace, clean=True, names=['agent-wp']) == 2
    assert 'repoA: skipped: The main tree is not on a branch' in capsys.readouterr().out
    assert path.exists()


def test_trees_at_the_workspace_root_itself_are_labelled_as_the_root(workspace, capsys):
    # j232 review M4 (W25): pre-j231 trees in the workspace repository; never a bare `.:`
    agent(workspace, 'agent-wq', 'not on main\n')
    assert run(workspace) == 0
    out = capsys.readouterr().out
    assert out.startswith('(workspace root):\n') and '.:' not in out


def test_reading_a_branchs_log_starts_no_signature_check(repo, tmp_path):
    """Fault: a listing runs the program the config names for signatures, once a commit in the log carries one."""
    mark, program = tmp_path / 'started', tmp_path / 'gpg.sh'
    program.write_text(f'#!/bin/sh\necho x >> {mark.as_posix()}\n', newline='\n')
    program.chmod(0o755)
    head, _, body = git(repo, 'cat-file', 'commit', 'HEAD').partition('\n\n')
    stored = f'{head}\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n x\n -----END PGP SIGNATURE-----\n\n{body}'
    signed = subprocess.run(['git', 'hash-object', '-t', 'commit', '-w', '--stdin'], cwd=repo, input=stored.encode(),
                            capture_output=True, check=True).stdout.decode().strip()
    git(repo, 'update-ref', '-m', 'signed', 'HEAD', signed)
    git(repo, 'config', 'gpg.program', program.as_posix())
    git(repo, 'config', 'log.showSignature', 'true')
    git(repo, 'reflog', 'show', '--format=%gd', 'HEAD')  # git's own short form looks at no signature
    assert mark.exists(), 'the trap itself does not work here'
    mark.unlink()
    assert sessions_worktrees._reflog(repo, 'HEAD')[0][0] == signed and not mark.exists()
