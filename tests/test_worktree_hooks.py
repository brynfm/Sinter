"""hooks/worktree-create.py and hooks/worktree-remove.py (j185), run by subprocess as Claude Code runs them (JSON on
stdin, the path on stdout), on throwaway git repositories in tmp_path, the hook's own process in tmp_path too: every
write stays there."""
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
    # ignored in every worktree of this repository: a report folder and a build folder, as CIDE's temp/ and target/
    (root / '.git' / 'info' / 'exclude').write_text('temp/\ntarget/\n', encoding='utf-8')
    return root


def lower_drive(path) -> str:
    """A session folder as VS Code gives it on Windows: drive letter in lowercase."""
    text = str(path)
    return text[0].lower() + text[1:] if len(text) > 1 and text[1] == ':' else text


def hook(script: Path, run_in: Path, **payload) -> subprocess.CompletedProcess:
    """A hook run as Claude Code runs it, its process in run_in (a tmp folder): a payload missing a field never
    reaches the CIDE checkout through the process's own folder."""
    return subprocess.run([sys.executable, str(script)], input=json.dumps(payload).encode('utf-8'),
                          capture_output=True, timeout=60, cwd=run_in)


def create(repo: Path, name: str) -> subprocess.CompletedProcess:
    return hook(CREATE, repo.parent, hook_event_name='WorktreeCreate', session_id='s1', cwd=lower_drive(repo),
                name=name)


def remove(repo: Path, path) -> subprocess.CompletedProcess:
    return hook(REMOVE, repo.parent, hook_event_name='WorktreeRemove', session_id='s1', cwd=str(repo),
                worktree_path=str(path))


def made(repo: Path, name: str) -> Path:
    done = create(repo, name)
    assert done.returncode == 0, done.stderr.decode()
    return Path(done.stdout.decode('utf-8'))


def branches(repo: Path) -> set:
    return set(git(repo, 'branch', '--format=%(refname:short)').split())


def commit(tree: Path, name: str) -> None:
    (tree / name).write_text('agent work\n', encoding='utf-8')
    git(tree, 'add', '.')
    git(tree, 'commit', '-q', '-m', f'agent work {name}')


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


def test_create_says_a_name_with_a_slash_is_not_supported_by_the_cide_hook(repo):
    done = create(repo, 'feat/x')
    assert done.returncode == 1 and done.stdout == b''
    assert b'not supported by the CIDE worktree hook' in done.stderr


def test_create_outside_a_repository_fails_with_nothing_on_stdout(tmp_path):
    done = hook(CREATE, tmp_path, hook_event_name='WorktreeCreate', cwd=str(tmp_path), name='agent-a3')
    assert done.returncode == 1 and done.stdout == b'' and done.stderr


def test_create_refuses_a_payload_without_cwd_even_run_from_inside_a_repository(repo):
    done = hook(CREATE, repo, hook_event_name='WorktreeCreate', session_id='s1', name='agent-a4')
    assert done.returncode == 1 and done.stdout == b'' and b'cwd' in done.stderr
    assert not (repo / '.claude').exists() and branches(repo) == {'main'}


def test_create_never_resumes_a_locked_worktree_a_stopped_add_left_and_names_the_fix(repo):
    path = made(repo, 'agent-a5')
    git(repo, 'worktree', 'lock', '--reason', 'initializing', str(path))  # what a killed `git worktree add` leaves
    done = create(repo, 'agent-a5')
    assert done.returncode == 1 and done.stdout == b''
    assert b'git worktree unlock' in done.stderr and b'git worktree remove' in done.stderr
    assert path.is_dir() and 'locked initializing' in git(repo, 'worktree', 'list', '--porcelain')


def test_create_attaches_a_leftover_branch_with_no_worktree_and_says_so(repo):
    git(repo, 'branch', 'worktree-agent-a6')
    git(repo, 'switch', '-q', 'worktree-agent-a6')
    commit(repo, 'earlier.txt')  # work the branch kept after its folder went
    git(repo, 'switch', '-q', 'main')
    tip = git(repo, 'rev-parse', 'worktree-agent-a6').strip()
    done = create(repo, 'agent-a6')
    assert done.returncode == 0, done.stderr.decode()
    path = Path(done.stdout.decode('utf-8'))
    assert git(path, 'branch', '--show-current').strip() == 'worktree-agent-a6'
    assert git(path, 'rev-parse', 'HEAD').strip() == tip and (path / 'earlier.txt').is_file()
    assert b'attached existing branch worktree-agent-a6' in done.stderr


def test_create_refuses_a_leftover_branch_checked_out_elsewhere(repo, tmp_path):
    elsewhere = tmp_path / 'elsewhere'
    git(repo, 'worktree', 'add', '-q', '-b', 'worktree-agent-a7', str(elsewhere), 'HEAD')
    done = create(repo, 'agent-a7')
    assert done.returncode == 1 and done.stdout == b'' and b'checked out' in done.stderr
    assert not (repo / '.claude' / 'worktrees' / 'agent-a7').exists() and elsewhere.is_dir()


def test_create_warns_that_a_worktreeinclude_file_is_not_applied(repo):
    (repo / '.worktreeinclude').write_text('.env\n', encoding='utf-8')
    done = create(repo, 'agent-a8')
    assert done.returncode == 0, done.stderr.decode()
    assert b'.worktreeinclude' in done.stderr and b'not applied' in done.stderr


def test_create_warns_that_sparse_checkout_is_not_applied(repo):
    git(repo, 'config', 'core.sparseCheckout', 'true')
    done = create(repo, 'agent-a9')
    assert done.returncode == 0, done.stderr.decode()
    assert b'sparse' in done.stderr and b'not applied' in done.stderr


def test_remove_takes_a_clean_unchanged_worktree_and_its_branch(repo):
    path = made(repo, 'agent-r1')
    done = remove(repo, path)
    assert done.returncode == 0, done.stderr.decode()
    assert not path.exists() and 'worktree-agent-r1' not in branches(repo)


def test_remove_keeps_a_dirty_worktree_and_says_why_on_one_line_without_failing(repo):
    path = made(repo, 'agent-r2')
    (path / 'notes.txt').write_text('never committed\n', encoding='utf-8')
    done = remove(repo, path)
    assert done.returncode == 0 and b'kept' in done.stderr and b'uncommitted' in done.stderr
    assert done.stderr.decode().count('\n') == 1  # one line: the reason, whatever git printed
    assert (path / 'notes.txt').is_file() and 'worktree-agent-r2' in branches(repo)


def test_remove_keeps_a_worktree_whose_commits_are_on_no_other_branch(repo):
    path = made(repo, 'agent-r3')
    commit(path, 'done.txt')
    done = remove(repo, path)
    assert done.returncode == 0 and b'1 commit(s) not reachable from any other branch' in done.stderr
    assert path.is_dir() and 'worktree-agent-r3' in branches(repo)


def test_remove_takes_one_whose_commits_are_merged(repo):
    path = made(repo, 'agent-r4')
    commit(path, 'done.txt')
    git(repo, 'merge', '-q', '--ff-only', 'worktree-agent-r4')
    assert remove(repo, path).returncode == 0
    assert not path.exists() and 'worktree-agent-r4' not in branches(repo)


def test_remove_keeps_commits_a_detached_main_tree_head_alone_reaches(repo):
    path = made(repo, 'agent-r5')
    commit(path, 'done.txt')
    git(repo, 'switch', '-q', '--detach', 'worktree-agent-r5')  # main tree mid-rebase or bisect: HEAD off any branch
    done = remove(repo, path)
    assert done.returncode == 0 and b'not reachable from any other branch' in done.stderr
    assert path.is_dir() and 'worktree-agent-r5' in branches(repo)


def test_remove_keeps_a_worktree_with_ignored_files_that_are_not_build_output(repo):
    path = made(repo, 'agent-r6')
    (path / 'temp').mkdir()
    (path / 'temp' / 'x.md').write_text('a review report\n', encoding='utf-8')
    done = remove(repo, path)
    assert done.returncode == 0 and b'kept' in done.stderr and b'temp/' in done.stderr
    assert (path / 'temp' / 'x.md').is_file() and 'worktree-agent-r6' in branches(repo)


def test_remove_takes_a_worktree_whose_only_ignored_files_are_build_output(repo):
    path = made(repo, 'agent-r7')
    (path / 'target').mkdir()
    (path / 'target' / 'out.bin').write_bytes(b'0')
    done = remove(repo, path)
    assert done.returncode == 0, done.stderr.decode()
    assert not path.exists() and 'worktree-agent-r7' not in branches(repo)


def test_remove_keeps_a_worktree_off_its_own_branch(repo):
    path = made(repo, 'agent-r8')
    git(path, 'switch', '-q', '-c', 'side')
    done = remove(repo, path)
    assert done.returncode == 0 and b'not on its own branch' in done.stderr
    assert path.is_dir() and {'side', 'worktree-agent-r8'} <= branches(repo)


def test_remove_keeps_a_worktree_on_a_detached_head(repo):
    path = made(repo, 'agent-r9')
    git(path, 'switch', '-q', '--detach')
    commit(path, 'detached.txt')
    done = remove(repo, path)
    assert done.returncode == 0 and b'kept' in done.stderr
    assert (path / 'detached.txt').is_file()


def test_remove_keeps_commits_made_on_a_detached_head_and_left_behind(repo):
    path = made(repo, 'agent-r10')
    git(path, 'switch', '-q', '--detach')
    commit(path, 'detached.txt')
    git(path, 'switch', '-q', 'worktree-agent-r10')  # back on its branch: the commit lives in its HEAD log alone
    done = remove(repo, path)
    assert done.returncode == 0 and b'1 commit(s) not reachable from any other branch' in done.stderr
    assert path.is_dir() and 'worktree-agent-r10' in branches(repo)


def test_remove_keeps_a_locked_worktree_and_its_lock(repo):
    path = made(repo, 'agent-r11')
    git(repo, 'worktree', 'lock', '--reason', 'held on purpose', str(path))
    done = remove(repo, path)
    assert done.returncode == 0 and b'kept' in done.stderr and b'locked' in done.stderr
    assert path.is_dir() and 'locked held on purpose' in git(repo, 'worktree', 'list', '--porcelain')


@pytest.mark.skipif(sys.platform != 'win32', reason='only Windows stops a delete at a file a program holds open')
def test_remove_stopped_part_way_says_partly_deleted_not_kept(repo):
    path = made(repo, 'agent-r12')
    (path / 'target').mkdir()
    held = path / 'target' / 'held.bin'
    held.write_bytes(b'0')
    with held.open('rb'):
        done = remove(repo, path)
    assert done.returncode == 0 and b'partly deleted' in done.stderr and b'kept' not in done.stderr
    assert done.stderr.decode().count('\n') == 1
    assert 'worktree-agent-r12' in branches(repo)


def test_remove_refuses_a_payload_without_cwd(repo):
    path = made(repo, 'agent-r13')
    done = hook(REMOVE, repo.parent, hook_event_name='WorktreeRemove', session_id='s1', worktree_path=str(path))
    assert done.returncode == 1 and b'cwd' in done.stderr
    assert path.is_dir() and 'worktree-agent-r13' in branches(repo)


@pytest.mark.parametrize('where', ['beside', 'other-folder', 'climbs-out'])
def test_remove_refuses_a_worktree_outside_claude_worktrees_and_touches_nothing(repo, tmp_path, where):
    outside = {'beside': tmp_path / 'agent-o1', 'other-folder': repo / '.claude' / 'other' / 'agent-o1',
               'climbs-out': repo / '.claude' / 'other' / 'agent-o1'}[where]
    git(repo, 'worktree', 'add', '-q', '-b', 'worktree-agent-o1', str(outside), 'HEAD')
    given = repo / '.claude' / 'worktrees' / '..' / 'other' / 'agent-o1' if where == 'climbs-out' else outside
    done = remove(repo, given)
    assert done.returncode == 1 and b'refused' in done.stderr
    assert outside.is_dir() and 'worktree-agent-o1' in branches(repo)


def test_remove_refuses_a_plain_folder_under_claude_worktrees(repo):
    folder = repo / '.claude' / 'worktrees' / 'agent-p1'
    folder.mkdir(parents=True)
    (folder / 'keep.txt').write_text('not a worktree\n', encoding='utf-8')
    done = remove(repo, folder)
    assert done.returncode == 1 and (folder / 'keep.txt').is_file()
