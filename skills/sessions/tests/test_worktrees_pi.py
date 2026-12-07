"""T4b-M8: `worktrees` and a left Pi role's tree (`.claude/worktrees/pi-<role>` on `pi/<role>`, as join makes it):
listed `left` once pi:<role> is off the externals list; `--clean pi-<role>` removes it and its branch only when the tree
is clean and the branch tip is landed (on main, or recorded landed by land --branch); else kept with why; a role still
listed refuses; a bare --clean never touches it. Real git repositories; the database in the temp folder."""
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

import sessions
import sessions_land_branch as branch_land
import sessions_store as store

NOW = datetime.now(timezone.utc)
STAMP = '2026-12-07T09:00:00Z'


def git(cwd: Path, *args: str) -> str:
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
    git(root, 'add', '.')
    git(root, 'commit', '-q', '-m', 'base')
    with sessions._writing(root) as conn:
        for role in ('mapper', 'keeper'):
            store.add_external(conn, 'pi:' + role, STAMP)
    return root


def pi_tree(repo: Path, role: str, *commits: str) -> Path:
    path = repo / '.claude' / 'worktrees' / f'pi-{role}'
    git(repo, 'worktree', 'add', '-q', '-b', f'pi/{role}', str(path), 'HEAD')
    for index, text in enumerate(commits):
        (path / f'{role}-{index}.txt').write_text(text, encoding='utf-8')
        git(path, 'add', '.')
        git(path, 'commit', '-q', '-m', f'{role} work {index}')
    return path


def leave(repo: Path, role: str) -> None:
    with sessions._writing(repo) as conn:
        store.remove_external(conn, 'pi:' + role)


def branches(repo: Path) -> set[str]:
    return set(git(repo, 'branch', '--format=%(refname:short)').split())


def run(repo: Path, clean=False, names=()) -> int:
    return sessions.run_worktrees(repo, NOW, clean=clean, names=names)


def test_left_landed_clean_tree_listed_then_removed_with_its_branch(repo, capsys):
    path = pi_tree(repo, 'mapper', 'map\n')
    git(repo, 'merge', '-q', '--ff-only', 'pi/mapper')
    leave(repo, 'mapper')
    assert run(repo) == 0
    line = next(line for line in capsys.readouterr().out.splitlines() if 'pi-mapper' in line)
    assert 'left' in line and '--clean pi-mapper' in line
    assert run(repo, clean=True) == 0  # bare --clean never touches it
    assert path.exists() and 'pi/mapper' in branches(repo)
    capsys.readouterr()
    assert run(repo, clean=True, names=['pi-mapper']) == 0
    assert not path.exists() and 'pi/mapper' not in branches(repo)
    assert 'removed' in capsys.readouterr().out


def test_left_tree_landed_by_the_land_record_is_removed(repo):
    """land --branch lands a rebased copy: the role's record names the branch-side sha as landed."""
    path = pi_tree(repo, 'mapper', 'map\n')
    tip = git(repo, 'rev-parse', 'pi/mapper').strip()
    git(repo, 'cherry-pick', '-x', 'pi/mapper')
    record = branch_land.branch_record_path(repo / '.git', 'mapper')
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({'landed': [tip], 'pending': None}), encoding='utf-8')
    leave(repo, 'mapper')
    assert run(repo, clean=True, names=['pi-mapper']) == 0
    assert not path.exists() and 'pi/mapper' not in branches(repo)


def test_left_unlanded_tree_is_kept_with_the_reason(repo, capsys):
    path = pi_tree(repo, 'mapper', 'not on main\n')
    leave(repo, 'mapper')
    assert run(repo, clean=True, names=['pi-mapper']) == 0
    out = capsys.readouterr().out
    assert path.exists() and 'pi/mapper' in branches(repo)
    assert 'kept' in out and 'not landed' in out and 'removed' not in out


def test_left_dirty_tree_is_kept_with_the_reason(repo, capsys):
    path = pi_tree(repo, 'mapper', 'map\n')
    git(repo, 'merge', '-q', '--ff-only', 'pi/mapper')
    (path / 'notes.txt').write_text('never committed\n', encoding='utf-8')
    leave(repo, 'mapper')
    assert run(repo, clean=True, names=['pi-mapper']) == 0
    out = capsys.readouterr().out
    assert path.exists() and 'pi/mapper' in branches(repo)
    assert 'kept' in out and '1 uncommitted change' in out


def test_a_role_still_listed_refuses(repo, capsys):
    path = pi_tree(repo, 'keeper', 'keep\n')
    git(repo, 'merge', '-q', '--ff-only', 'pi/keeper')
    assert run(repo) == 0
    assert 'pi-keeper' not in capsys.readouterr().out  # a listed role's tree is its session's, not left
    with pytest.raises(sessions.Refusal, match='pi:keeper is still on the externals list'):
        run(repo, clean=True, names=['pi-keeper'])
    assert path.exists() and 'pi/keeper' in branches(repo)
