"""T4b-M8: `worktrees` and a left Pi role's tree (`.claude/worktrees/pi-<role>` on `pi/<role>`, as join makes it):
listed `left` once pi:<role> is off the externals list; `--clean pi-<role>` removes it and its branch only when the tree
is clean and the branch tip is landed (on main, or recorded landed by land --branch); else kept with why; a role still
listed refuses; a bare --clean never touches it. Ignored files are named as agent trees' are (j380 M1): a listing keeps
a tree holding ignored files that are not build output, a named clean lists them, then removes them with it. Real git
repositories; the database in the temp folder."""
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

import sessions
import sessions_land_branch as branch_land
import sessions_store as store
import sessions_worktrees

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
    (root / '.gitignore').write_text('.claude/\ntemp/\ntarget/\n', encoding='utf-8')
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


def test_left_tree_with_an_edit_git_is_told_not_to_look_at_is_kept(repo, capsys):
    path = landed_tree(repo)
    held = git(path, 'ls-files').split()[0]
    git(path, 'update-index', '--skip-worktree', held)
    (path / held).write_text('an edit status never shows\n', encoding='utf-8')
    run(repo, clean=True, names=['pi-mapper'])
    assert (path / held).is_file() and 'files git skips checking' in capsys.readouterr().out


def test_a_role_still_listed_refuses(repo, capsys):
    path = pi_tree(repo, 'keeper', 'keep\n')
    git(repo, 'merge', '-q', '--ff-only', 'pi/keeper')
    assert run(repo) == 0
    assert 'pi-keeper' not in capsys.readouterr().out  # a listed role's tree is its session's, not left
    with pytest.raises(sessions.Refusal, match='pi:keeper is still on the externals list'):
        run(repo, clean=True, names=['pi-keeper'])
    assert path.exists() and 'pi/keeper' in branches(repo)


def landed_tree(repo: Path, role: str = 'mapper') -> Path:
    """A left role's tree whose branch is on main, clean."""
    path = pi_tree(repo, role, 'map\n')
    git(repo, 'merge', '-q', '--ff-only', f'pi/{role}')
    leave(repo, role)
    return path


def pi_line(out: str, folder: str = 'pi-mapper') -> str:
    return next(line for line in out.splitlines() if line.lstrip().startswith(folder))


def test_ignored_notes_named_in_the_listing_and_listed_before_a_named_clean_deletes_them(repo, capsys):
    """j380 M1: as agent trees: ignored files that are not build output keep the tree in a listing, named; a named
    clean lists them (count, bytes, paths), then removes them with the tree."""
    path = landed_tree(repo)
    (path / 'temp').mkdir()
    (path / 'temp' / 'notes.md').write_bytes(b'kept notes\n')  # 11 bytes on every platform
    assert run(repo) == 0
    line = pi_line(capsys.readouterr().out)
    assert 'kept: ignored files that are not build output: temp/' in line and '--clean pi-mapper' in line, line
    assert run(repo, names=['pi-mapper']) == 0  # named, no --clean: what would go, measured
    line = pi_line(capsys.readouterr().out)
    assert 'removable (ignored content goes with it: 1 file, 11 bytes: temp/)' in line, line
    assert path.exists()
    assert run(repo, clean=True, names=['pi-mapper']) == 0
    out = capsys.readouterr().out
    assert 'ignored files deleted with pi-mapper: 1 file, 11 bytes' in out and '    temp/' in out, out
    assert 'removed (ignored content deleted: temp/)' in pi_line(out), out
    assert not path.exists() and 'pi/mapper' not in branches(repo)


def test_build_output_alone_does_not_keep_the_tree_and_is_named(repo, capsys):
    path = landed_tree(repo)
    (path / 'target').mkdir()
    (path / 'target' / 'x.o').write_bytes(b'obj')
    assert run(repo) == 0
    line = pi_line(capsys.readouterr().out)
    assert 'removable (ignored content goes with it: target/): --clean pi-mapper' in line, line


def test_a_pending_landing_keeps_the_tree_and_branch(repo, capsys):
    """j380 M4: the record names the tip landed, but a landing is in flight (pending): not landed, nothing removed."""
    path = pi_tree(repo, 'mapper', 'map\n')
    tip = git(repo, 'rev-parse', 'pi/mapper').strip()
    base = git(repo, 'rev-parse', 'main').strip()
    git(repo, 'cherry-pick', '-x', 'pi/mapper')
    record = branch_land.branch_record_path(repo / '.git', 'mapper')
    record.parent.mkdir(parents=True, exist_ok=True)
    pending = {'sha': tip, 'head': tip, 'base': base, 'at': STAMP}
    record.write_text(json.dumps({'landed': [tip], 'pending': pending}), encoding='utf-8')
    leave(repo, 'mapper')
    assert run(repo, clean=True, names=['pi-mapper']) == 0
    out = capsys.readouterr().out
    assert path.exists() and 'pi/mapper' in branches(repo)
    assert 'kept' in out and 'not landed' in out and 'removed' not in out, out


def test_a_tree_on_another_branch_is_kept(repo, capsys):
    path = landed_tree(repo)
    git(path, 'switch', '-q', '-c', 'other')
    assert run(repo, clean=True, names=['pi-mapper']) == 0
    out = capsys.readouterr().out
    assert path.exists() and {'pi/mapper', 'other'} <= branches(repo)
    assert 'kept: on other, not its own pi/mapper' in out, out


def test_a_commit_after_the_judging_keeps_the_branch(repo, capsys, monkeypatch):
    """j380 M4: landed when judged; a commit reaches pi/mapper while the tree goes: the second check keeps the
    branch (its tip is no longer landed)."""
    path = landed_tree(repo)
    real_git = sessions_worktrees._git

    def git_then_commit(cwd, *args, **kwargs):
        ran = real_git(cwd, *args, **kwargs)
        if 'remove' in args:
            tree = git(repo, 'rev-parse', 'pi/mapper^{tree}').strip()
            late = git(repo, 'commit-tree', tree, '-p', 'pi/mapper', '-m', 'late').strip()
            git(repo, 'update-ref', 'refs/heads/pi/mapper', late)
        return ran
    monkeypatch.setattr(sessions_worktrees, '_git', git_then_commit)
    assert run(repo, clean=True, names=['pi-mapper']) == 0
    out = capsys.readouterr().out
    assert not path.exists() and 'pi/mapper' in branches(repo)
    assert 'removed; branch pi/mapper kept' in out and 'not landed' in out, out


def test_workspace_route_cleans_a_named_left_tree(repo, capsys):
    """j380 M4: from a workspace board root (`Style: workspace` agreement) a named pi-<role> goes to run_named too."""
    rules = repo / '.claude' / 'rules'
    rules.mkdir(parents=True, exist_ok=True)
    (rules / 'sessions.md').write_text('<!-- /sessions agreement for: Robin -->\nStyle: workspace\n# Working\n',
                                       encoding='utf-8')
    assert sessions_worktrees.workspace_root(repo) == repo  # the workspace route, not the one-repository one
    path = landed_tree(repo)
    assert run(repo, clean=True, names=['pi-mapper']) == 0
    assert not path.exists() and 'pi/mapper' not in branches(repo)
    assert 'removed' in pi_line(capsys.readouterr().out)


def test_the_branch_of_a_cleaned_tree_goes_without_a_hook(repo, tmp_path):
    """Fault: a clean nobody asked for runs a hook of the project."""
    path, mark = landed_tree(repo), tmp_path / 'started'
    hook = repo / '.git' / 'hooks' / 'reference-transaction'
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f'#!/bin/sh\necho x >> {mark.as_posix()}\n', newline='\n')
    hook.chmod(0o755)
    git(repo, 'branch', 'other')
    assert mark.exists(), 'the trap itself does not work here'
    mark.unlink()
    assert run(repo, clean=True, names=['pi-mapper']) == 0
    assert not path.exists() and 'pi/mapper' not in branches(repo) and not mark.exists()
