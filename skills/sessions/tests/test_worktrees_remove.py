"""sessions_worktrees_remove: git removes a worktree only once no link in it leads outside. Fault caught: git for Windows
goes through a junction in the tree and deletes the files behind it. Every link here is made by `link`, which refuses a
place outside the test's own folder, so a failing run can empty nothing else."""
import os
import shutil
import subprocess
import sys
from functools import partial
from pathlib import Path

import pytest

import sessions_worktrees_one
import sessions_worktrees_remove as removal
from helpers import SID_A, SID_B, cli, write_record
from test_worktrees import agent, claude_locked, git, own_ref, owners, repo, run  # noqa: F401  (repo: its fixture)

WINDOWS = pytest.mark.skipif(sys.platform != 'win32', reason='junctions are Windows only')


def link(tmp_path: Path, place: Path, target: Path) -> None:
    """A junction (elsewhere a symlink), both ends inside the test's own folder or no link at all."""
    own = os.path.realpath(tmp_path) + os.sep
    for end in (place.parent, target):
        assert (os.path.realpath(end) + os.sep).startswith(own), f'{end} is outside the test folder'
    if sys.platform == 'win32':
        import _winapi
        _winapi.CreateJunction(str(target), str(place))
    else:
        place.symlink_to(target, target_is_directory=True)


def ignore_symlinks(repo: Path, *names: str) -> None:
    """Git takes a symlink for a file, so the repository's `target/` ignores none; a junction it takes for a folder."""
    if sys.platform != 'win32':
        with open(repo / '.git' / 'info' / 'exclude', 'a', encoding='utf-8') as exclude:
            exclude.write(''.join(f'{name}\n' for name in names))


@pytest.fixture
def kept(tmp_path) -> Path:
    """A folder outside the tree that a link in it leads to."""
    folder = tmp_path / 'kept'
    (folder / 'deep').mkdir(parents=True)
    (folder / 'deep' / 'file.txt').write_text('mine', encoding='utf-8')
    return folder


def whole(kept: Path) -> bool:
    return (kept / 'deep' / 'file.txt').is_file()


def git_run(folder: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(['git', *args], cwd=folder, capture_output=True, text=True)


def remove(repo: Path, tree: Path, *options: str) -> subprocess.CompletedProcess:
    return removal.remove_worktree(partial(git_run, repo), tree, *options)


def test_the_tree_goes_and_what_its_links_lead_to_stays(repo, tmp_path, kept):
    tree = agent(repo, 'agent-l1')
    inner = tree / 'target' / 'a' / 'b'
    inner.mkdir(parents=True)
    (inner / 'built.o').write_text('built', encoding='utf-8')
    ignore_symlinks(repo, 'node_modules', 'near')
    link(tmp_path, tree / 'node_modules', kept)
    link(tmp_path, inner / 'far', kept)
    link(tmp_path, tree / 'near', inner)  # inside the tree, to the tree
    done = remove(repo, tree)
    assert whole(kept) and done.returncode == 0, done.stderr
    assert not tree.exists() and 'agent-l1' not in git(repo, 'worktree', 'list')


def test_the_cleaner_takes_a_tree_with_a_linked_build_folder_and_leaves_what_is_behind(repo, tmp_path, kept, capsys,
                                                                                      monkeypatch):
    """The --force road, a lock released on the way: kept for a link, the lock is as it was."""
    tree = claude_locked(repo, 'agent-l2', 4252)
    owners(monkeypatch, set())
    ignore_symlinks(repo, 'target')
    link(tmp_path, tree / 'target', kept)
    if sys.platform == 'win32':
        with monkeypatch.context() as held:
            held.setattr(removal.os, 'rmdir', lambda path: None)
            run(repo, clean=True, names=['agent-l2'])
        assert 'the link target is still there' in capsys.readouterr().out and (tree / 'base.txt').is_file()
        assert 'locked claude agent agent-l2 (pid 4252)' in git(repo, 'worktree', 'list', '--porcelain')
    run(repo, clean=True, names=['agent-l2'])
    assert whole(kept) and not os.path.lexists(tree), capsys.readouterr().out


@WINDOWS
def test_a_link_that_cannot_be_taken_away_keeps_the_whole_tree_and_is_named(repo, tmp_path, kept, monkeypatch):
    tree = agent(repo, 'agent-l3')
    link(tmp_path, tree / 'target', kept)
    monkeypatch.setattr(removal.os, 'rmdir', lambda path: (_ for _ in ()).throw(PermissionError(13, 'held')))
    done = remove(repo, tree)
    assert done.returncode == removal.LINK_STAYS and 'target' in done.stderr and 'held' in done.stderr
    assert whole(kept) and (tree / 'base.txt').is_file()
    with pytest.raises(ValueError):  # git reads it from the repository's folder, the look from this process's
        removal.remove_worktree(partial(git_run, repo), os.path.relpath(tree))
    monkeypatch.setattr(removal.os, 'rmdir', lambda path: None)  # says yes, does nothing
    assert remove(repo, tree).returncode == removal.LINK_STAYS and whole(kept) and (tree / 'base.txt').is_file()


@WINDOWS
def test_a_link_in_the_place_of_a_tracked_folder_stays_unless_git_is_forced(repo, tmp_path, kept):
    tree = agent(repo, 'agent-l6')
    (tree / 'deep').mkdir()
    (tree / 'deep' / 'file.txt').write_text('mine', encoding='utf-8')
    git(tree, 'add', '.')
    git(tree, 'commit', '-q', '-m', 'a folder')
    (tree / 'deep' / 'file.txt').unlink()
    (tree / 'deep').rmdir()
    link(tmp_path, tree / 'deep', kept / 'deep')
    done = remove(repo, tree)
    assert done.returncode == removal.LINK_STAYS and (tree / 'deep' / 'file.txt').is_file(), done.stderr
    assert remove(repo, tree, '--force').returncode == 0 and whole(kept) and not tree.exists()


def typed(tmp_path, repo, monkeypatch, tree) -> int:
    monkeypatch.chdir(repo)
    return cli(tmp_path, 'worktrees', '--remove', str(tree), CLAUDE_CODE_SESSION_ID=SID_B)


def test_the_typed_removal_takes_any_tree_leaves_what_is_behind_a_link_and_keeps_the_branch(repo, tmp_path, kept,
                                                                                         monkeypatch, capsys):
    tree = tmp_path / 'side'
    git(repo, 'worktree', 'add', '-q', '-b', 'side', str(tree))
    (tree / 'target').mkdir()
    link(tmp_path, tree / 'target' / 'far', kept)
    (tree / 'notes').mkdir()
    link(tmp_path, tree / 'notes' / 'far', kept)  # ignored, no build folder: nothing in it is the tree's own
    write_record(tmp_path, 100, SID_A)
    gone, elsewhere = agent(repo, 'gone'), tmp_path / 'elsewhere'
    shutil.rmtree(gone)
    elsewhere.mkdir()
    assert typed(tmp_path, elsewhere, monkeypatch, tree) != 0 and tree.is_dir()  # its own word starts nothing
    said = ''.join(capsys.readouterr())
    assert f'cd {repo.as_posix()}, then python' in said and f'worktrees --remove {tree.as_posix()}' in said
    other = agent(repo, 'other')
    for taken in (gone, tree):
        assert typed(tmp_path, other, monkeypatch, taken) == 0, capsys.readouterr()
        assert taken.name not in git(repo, 'worktree', 'list')
    assert whole(kept) and not os.path.lexists(tree) and 'side' in git(repo, 'branch', '--list', 'side')


def put_aside(repo: Path, tree: Path) -> None:
    """A merge under way whose result is HEAD's own files: git took an edit away for it, and status is clean."""
    git(repo, 'branch', 'same', git(repo, 'commit-tree', 'HEAD^{tree}', '-p', 'HEAD', '-m', 'same files').strip())
    git(tree, 'commit', '-q', '--allow-empty', '-m', 'its own')
    (tree / 'base.txt').write_text('mine', encoding='utf-8')
    git(tree, 'merge', '-q', '--autostash', '--no-commit', 'same')
    assert git(tree, 'status', '--porcelain') == ''


def rebased_apart(tree: Path) -> None:
    """Two commits of its branch squashed on a detached HEAD: no branch's log has the result."""
    for text in ('one', 'two'):
        (tree / 'work.txt').write_text(text, encoding='utf-8')
        git(tree, 'add', 'work.txt')
        git(tree, 'commit', '-q', '-m', text if text == 'one' else 'fixup! one')
    git(tree, 'switch', '-q', '--detach')
    git(tree, '-c', 'sequence.editor=true', 'rebase', '-q', '-i', '--autosquash', '--force-rebase', 'HEAD~2')
    git(tree, 'switch', '-q', 'worktree-replayed')


def test_the_typed_removal_takes_a_tree_whose_commits_were_only_replaced(repo, tmp_path, monkeypatch, capsys):
    """Fault: every rebased or amended tree is refused. The branch, which stays, has them in its own log."""
    write_record(tmp_path, 100, SID_A)
    tree = agent(repo, 'moved', 'one', 'two')
    (repo / 'main.txt').write_text('main', encoding='utf-8')
    git(repo, 'add', 'main.txt')
    git(repo, 'commit', '-q', '-m', 'main moved')
    git(tree, 'rebase', '-q', 'main')
    git(tree, 'commit', '-q', '--amend', '-m', 'two, said better')
    git(tree, 'switch', '-q', '-c', 'second')
    (tree / 'third.txt').write_text('three', encoding='utf-8')
    git(tree, 'add', '.')
    git(tree, 'commit', '-q', '-m', 'three')
    git(repo, 'cherry-pick', '-x', 'second')
    git(tree, 'switch', '-q', 'worktree-moved')
    git(repo, 'branch', '-D', 'second')  # landed as a copy
    git(tree, 'switch', '-q', '-c', 'third')
    git(tree, 'commit', '-q', '--allow-empty', '-m', 'reset away')
    git(tree, 'reset', '-q', '--hard', 'HEAD~1')
    git(tree, 'switch', '-q', 'worktree-moved')
    git(repo, 'branch', '-m', 'third', 'renamed')  # its log goes with it
    assert typed(tmp_path, repo, monkeypatch, tree) == 0, capsys.readouterr()


def test_the_typed_removal_keeps_what_somebody_still_needs(repo, tmp_path, monkeypatch, capsys):
    trees = {name: agent(repo, name) for name in ('changed', 'locked', 'apart', 'open', 'outer', 'marked', 'loose', 'own',
                                              'aside', 'away', 'back', 'merging', 'replayed')}
    (trees['changed'] / 'base.txt').write_text('mine', encoding='utf-8')
    (trees['changed'] / 'caf\u00e9.txt').write_text('mine', encoding='utf-8')
    git(repo, 'worktree', 'lock', str(trees['locked']))
    monkeypatch.setattr(sessions_worktrees_one, 'session_running', lambda record: record.pid in (100, 101))
    git(trees['apart'], 'switch', '-q', '--detach')
    git(trees['apart'], 'commit', '-q', '--allow-empty', '-m', 'on no branch')
    git(trees['marked'], 'update-index', '--skip-worktree', 'base.txt')
    (trees['marked'] / 'base.txt').write_text('mine', encoding='utf-8')
    (trees['loose'] / 'notes').mkdir()
    (trees['loose'] / 'notes' / 'caf\u00e9.txt').write_text('mine', encoding='utf-8')
    write_record(tmp_path, 101, SID_B, cwd=str(trees['own']))
    own_ref(trees['aside'])
    git(trees['back'], 'switch', '-q', '--detach')
    git(trees['back'], 'commit', '-q', '--allow-empty', '-m', 'on no branch')
    git(trees['back'], 'switch', '-q', 'worktree-back')
    put_aside(repo, trees['merging'])
    rebased_apart(trees['replayed'])
    git(repo, 'worktree', 'add', '-q', '-b', 'inner', str(trees['outer'] / 'target' / 'inner'))
    write_record(tmp_path, 100, SID_A, cwd=str(trees['open'] / 'deep'))
    for name, why in (('changed', 'has changes: base.txt, caf\u00e9.txt'), ('locked', 'is locked'), ('apart', 'on no branch'), ('open', 'pid 100'),
                      ('outer', 'another worktree lies in it'), ('marked', 'skip-worktree'), ('loose', 'notes/'),
                      ('own', 'This chat itself'), ('aside', 'refs/worktree/kept'),
                      ('back', 'commits on no branch'), ('merging', 'put aside in MERGE_AUTOSTASH'),
                      ('replayed', 'commits on no branch')):
        assert typed(tmp_path, repo, monkeypatch, trees[name]) != 0
        assert why in ''.join(capsys.readouterr()) and (trees[name] / 'base.txt').is_file(), name
    for other, why in ((repo, 'is the main tree'), (tmp_path / 'elsewhere', 'is no worktree')):
        assert typed(tmp_path, repo, monkeypatch, other) != 0 and why in ''.join(capsys.readouterr())
    assert typed(tmp_path, repo, monkeypatch, 'loose') != 0 and trees['loose'].as_posix() in ''.join(capsys.readouterr())
    own_ref(trees['away'])
    shutil.rmtree(trees['away'])
    assert typed(tmp_path, repo, monkeypatch, trees['away']) != 0 and 'refs/worktree/kept' in ''.join(capsys.readouterr())
    assert 'away' in git(repo, 'worktree', 'list')
    module = agent(repo, 'module')
    (repo / '.git' / 'worktrees' / 'module' / 'modules').mkdir()
    assert typed(tmp_path, repo, monkeypatch, module) != 0 and 'remove --force' in ''.join(capsys.readouterr())
    assert (repo / 'base.txt').is_file()
    git(repo, 'config', 'extensions.worktreeConfig', 'true')  # as git sparse-checkout leaves it
    assert typed(tmp_path, repo, monkeypatch, agent(repo, 'sparse')) != 0 and 'By hand' in ''.join(capsys.readouterr())


def test_the_typed_removal_never_says_kept_of_a_tree_that_went_in_part(repo, tmp_path, monkeypatch, capsys):
    tree, given = agent(repo, 'held'), ['worktree', 'remove', '--force']
    write_record(tmp_path, 100, SID_A)
    assert typed(tmp_path, tree, monkeypatch, tree) != 0 and 'runs from inside it' in ''.join(capsys.readouterr())
    real = sessions_worktrees_one._taken

    def in_part(main, path):
        real(main, path)
        path.mkdir()
        return subprocess.CompletedProcess(given, 255, '', 'failed to delete: Permission denied')
    monkeypatch.setattr(sessions_worktrees_one, '_taken', in_part)
    assert typed(tmp_path, repo, monkeypatch, tree) != 0
    said = capsys.readouterr().out
    assert 'removed in part' in said and 'nothing removed' not in said


def test_a_missing_tree_with_submodule_commits_in_git_keeps_its_entry(repo, tmp_path, monkeypatch, capsys):
    bare = tmp_path / 'bare.git'
    git(tmp_path, 'clone', '-q', '--bare', str(repo), str(bare))
    for main, store in ((repo, repo / '.git'), (bare, bare)):
        tree = tmp_path / f'away-{main.name}'
        git(main, 'worktree', 'add', '-q', '-b', tree.name, str(tree))
        (store / 'worktrees' / tree.name / 'modules').mkdir()
        shutil.rmtree(tree)
        assert typed(tmp_path, main, monkeypatch, tree) != 0 and 'submodule commits' in ''.join(capsys.readouterr())
        assert (store / 'worktrees' / tree.name / 'modules').is_dir()


def test_a_tree_that_is_itself_a_link_is_kept(repo, tmp_path):
    tree, real = agent(repo, 'agent-l4'), tmp_path / 'moved'
    os.rename(tree, real)
    link(tmp_path, tree, real)
    assert remove(repo, tree).returncode == removal.LINK_STAYS and (real / 'base.txt').is_file()


def test_a_folder_that_cannot_be_read_keeps_the_tree(repo, monkeypatch):
    tree = agent(repo, 'agent-l5')
    monkeypatch.setattr(removal, '_links_in' if sys.platform == 'win32' else '_mounts_in',
                        lambda root: (_ for _ in ()).throw(PermissionError(13, 'no reading')))
    assert remove(repo, tree).returncode == removal.LINK_STAYS and (tree / 'base.txt').is_file()


def test_mounts_at_or_under_the_tree_are_found_in_the_systems_list_and_neighbours_are_not():
    text = '\n'.join(f'36 35 98:0 /x {point} rw - ext4 /dev/sda1 rw' for point in (
        '/', '/w/tree\\040one/data', '/w/tree\\040one-more', '/w/other'))
    assert removal.mounts_below(text, '/w/tree one') == ['/w/tree one/data']
