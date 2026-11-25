"""hooks/worktree-create.py and hooks/worktree-remove.py (j185), run by subprocess as Claude Code runs them (JSON on
stdin, the path on stdout), on throwaway git repositories in tmp_path: every write stays there."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import ROOT

CREATE = ROOT / 'hooks' / 'worktree-create.py'
REMOVE = ROOT / 'hooks' / 'worktree-remove.py'


def git(cwd, *args: str) -> str:
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / 'repo'
    root.mkdir()
    git(root, 'init', '-q', '-b', 'main')
    git(root, 'config', 'user.email', 'test@example.com')
    git(root, 'config', 'user.name', 'test')
    git(root, 'config', 'core.autocrlf', 'false')
    (root / '.gitignore').write_text('.claude/\n', encoding='utf-8')
    (root / 'base.txt').write_text('base\n', encoding='utf-8')
    git(root, 'add', '.')
    git(root, 'commit', '-q', '-m', 'base')
    return root


def lower_drive(path) -> str:
    """A session folder as VS Code gives it on Windows: drive letter in lowercase."""
    text = str(path)
    return text[0].lower() + text[1:] if len(text) > 1 and text[1] == ':' else text


def hook(script: Path, **payload) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(script)], input=json.dumps(payload).encode('utf-8'),
                          capture_output=True, timeout=60)


def create(repo: Path, name: str) -> subprocess.CompletedProcess:
    return hook(CREATE, hook_event_name='WorktreeCreate', session_id='s1', cwd=lower_drive(repo), name=name)


def remove(path) -> subprocess.CompletedProcess:
    return hook(REMOVE, hook_event_name='WorktreeRemove', session_id='s1', worktree_path=str(path))


def made(repo: Path, name: str) -> Path:
    done = create(repo, name)
    assert done.returncode == 0, done.stderr.decode()
    return Path(done.stdout.decode('utf-8'))


def branches(repo: Path) -> set:
    return set(git(repo, 'branch', '--format=%(refname:short)').split())


def test_create_prints_the_path_exactly_as_git_spells_it_from_a_lowercase_drive_session_folder(repo):
    if sys.platform == 'win32':
        assert lower_drive(repo) != str(repo)  # the case that made Claude Code refuse
    done = create(repo, 'agent-a1')
    assert done.returncode == 0, done.stderr.decode()
    printed = done.stdout.decode('utf-8')
    assert Path(printed).is_absolute() and Path(printed).is_dir()
    top = git(printed, 'rev-parse', '--show-toplevel').strip()
    assert printed.replace(os.sep, '/') == top  # exact case: Claude Code compares the two as strings
    assert Path(printed).parent == Path(git(repo, 'rev-parse', '--show-toplevel').strip()) / '.claude' / 'worktrees'
    assert git(printed, 'branch', '--show-current').strip() == 'worktree-agent-a1'


def test_create_twice_with_one_name_gives_the_same_worktree_back(repo):
    first = made(repo, 'agent-a2')
    (first / 'work.txt').write_text('in progress\n', encoding='utf-8')
    assert made(repo, 'agent-a2') == first
    assert (first / 'work.txt').is_file()
    assert len(git(repo, 'worktree', 'list').splitlines()) == 2  # the main tree and this one


@pytest.mark.parametrize('name', ['../evil', 'a/b', 'a' + os.sep + 'b', '', '.', '..', 'x' * 65, 'c:x', 'a b'])
def test_create_refuses_a_name_that_is_not_one_plain_folder_name(repo, name):
    done = create(repo, name)
    assert done.returncode == 1 and done.stdout == b'' and b'refused' in done.stderr
    assert not (repo / '.claude').exists() and branches(repo) == {'main'}


def test_create_outside_a_repository_fails_with_nothing_on_stdout(tmp_path):
    done = hook(CREATE, hook_event_name='WorktreeCreate', cwd=str(tmp_path), name='agent-a3')
    assert done.returncode == 1 and done.stdout == b'' and done.stderr


def test_remove_takes_a_clean_unchanged_worktree_and_its_branch(repo):
    path = made(repo, 'agent-r1')
    done = remove(path)
    assert done.returncode == 0, done.stderr.decode()
    assert not path.exists() and 'worktree-agent-r1' not in branches(repo)


def test_remove_keeps_a_dirty_worktree_and_says_so_without_failing(repo):
    path = made(repo, 'agent-r2')
    (path / 'notes.txt').write_text('never committed\n', encoding='utf-8')
    done = remove(path)
    assert done.returncode == 0 and b'kept' in done.stderr
    assert (path / 'notes.txt').is_file() and 'worktree-agent-r2' in branches(repo)


def test_remove_keeps_a_worktree_whose_commits_are_not_on_head(repo):
    path = made(repo, 'agent-r3')
    (path / 'done.txt').write_text('agent work\n', encoding='utf-8')
    git(path, 'add', '.')
    git(path, 'commit', '-q', '-m', 'agent work')
    done = remove(path)
    assert done.returncode == 0 and b'1 commit(s) not on HEAD' in done.stderr
    assert path.is_dir() and 'worktree-agent-r3' in branches(repo)


def test_remove_takes_one_whose_commits_are_merged(repo):
    path = made(repo, 'agent-r4')
    (path / 'done.txt').write_text('agent work\n', encoding='utf-8')
    git(path, 'add', '.')
    git(path, 'commit', '-q', '-m', 'agent work')
    git(repo, 'merge', '-q', '--ff-only', 'worktree-agent-r4')
    assert remove(path).returncode == 0
    assert not path.exists() and 'worktree-agent-r4' not in branches(repo)


@pytest.mark.parametrize('where', ['beside', 'other-folder', 'climbs-out'])
def test_remove_refuses_a_worktree_outside_claude_worktrees_and_touches_nothing(repo, tmp_path, where):
    outside = {'beside': tmp_path / 'agent-o1', 'other-folder': repo / '.claude' / 'other' / 'agent-o1',
               'climbs-out': repo / '.claude' / 'other' / 'agent-o1'}[where]
    git(repo, 'worktree', 'add', '-q', '-b', 'worktree-agent-o1', str(outside), 'HEAD')
    given = repo / '.claude' / 'worktrees' / '..' / 'other' / 'agent-o1' if where == 'climbs-out' else outside
    done = remove(given)
    assert done.returncode == 1 and b'refused' in done.stderr
    assert outside.is_dir() and 'worktree-agent-o1' in branches(repo)


def test_remove_refuses_a_plain_folder_under_claude_worktrees(repo):
    folder = repo / '.claude' / 'worktrees' / 'agent-p1'
    folder.mkdir(parents=True)
    (folder / 'keep.txt').write_text('not a worktree\n', encoding='utf-8')
    done = remove(folder)
    assert done.returncode == 1 and (folder / 'keep.txt').is_file()
