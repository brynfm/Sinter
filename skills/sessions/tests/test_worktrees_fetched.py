"""A repository in a build folder that a build only fetched goes with its worktree; one with anything of its own stays."""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

from helpers import link_folder
from sessions_worktrees_fetched import is_only_fetched
from test_worktrees import agent, git, LATER, repo, run  # noqa: F401  (repo: a fixture)

AS_CMAKE = ('clone', '-q', '--no-checkout', '--config', 'advice.detachedHead=false')
MINE = ('-c', 'user.name=test', '-c', 'user.email=test@example.com')


@pytest.fixture
def fetched(tmp_path):
    source, folder = tmp_path / 'source', tmp_path / 'build' / '_deps' / 'lib-src'
    git(tmp_path, 'init', '-q', '-b', 'main', str(source))
    (source / 'lib.txt').write_text('lib\n', encoding='utf-8')
    (source / '.gitattributes').write_text('*.txt filter=ours\n', encoding='utf-8')
    (source / '.gitignore').write_text('notes.md\n', encoding='utf-8')
    git(source, 'add', '.')
    git(source, *MINE, 'commit', '-q', '-m', 'lib')
    git(source, 'tag', 'v1')
    git(tmp_path, *AS_CMAKE, str(source), str(folder))
    git(folder, 'checkout', '-q', 'v1')
    git(folder, 'remote', 'set-url', 'origin', 'https://example.com/lib.git')
    cloned_from(folder, b'https://example.com/lib.git')
    return folder


def cloned_from(folder, source):
    for log in (folder / '.git' / 'logs').rglob('*'):
        if log.is_file():
            log.write_bytes(re.sub(rb'clone: from .*', b'clone: from ' + source, log.read_bytes()))


def commit(folder):
    git(folder, *MINE, 'commit', '-q', '--allow-empty', '-m', 'mine')


def committed_and_left(folder):
    commit(folder)
    git(folder, 'checkout', '-q', 'v1')


def stashed(folder):
    (folder / 'lib.txt').write_text('edited\n', encoding='utf-8')
    git(folder, *MINE, 'stash', '-q')


def edited_unseen(folder):
    git(folder, 'update-index', '--skip-worktree', 'lib.txt')
    (folder / 'lib.txt').write_text('edited\n', encoding='utf-8')


def written_into_a_ref(folder):
    made = git(folder, *MINE, 'commit-tree', '-m', 'mine', 'HEAD^{tree}').strip()
    git(folder, 'update-ref', 'refs/heads/kept', made)


def made_in_a_worktree_since_removed(folder):
    other = folder.parent / 'w'
    git(folder, 'worktree', 'add', '-q', '--detach', str(other), 'v1')
    commit(other)
    git(other, 'branch', 'kept')
    git(folder, 'worktree', 'remove', str(other))
    assert not (folder / '.git' / 'worktrees').exists()


def another_folder(folder):
    other = folder.parent / 'other'
    git(folder.parent, 'clone', '-q', str(folder.parents[2] / 'source'), str(other))
    commit(other)
    return other


def fetched_from_a_folder(folder):
    git(folder, 'fetch', '-q', str(another_folder(folder)), 'main')
    git(folder, 'reset', '-q', '--hard', 'FETCH_HEAD')


def fetched_into_the_servers_branch(folder):
    another_folder(folder)
    git(folder, 'fetch', '-q', '../other', '+main:refs/remotes/origin/main')


def fetched_while_the_source_was_a_folder(folder):
    another_folder(folder)
    git(folder, 'remote', 'set-url', 'origin', '../other')
    git(folder, 'fetch', '-q', 'origin')
    git(folder, 'remote', 'set-url', 'origin', 'https://example.com/lib.git')


def commit_in_a_branch_file_with_no_line_end(folder):
    commit_with_no_log(folder)
    ref = folder / '.git' / 'refs' / 'heads' / 'kept'
    ref.write_bytes(ref.read_bytes().strip())


def commit_with_no_log(folder):
    made = git(folder, *MINE, 'commit-tree', '-m', 'mine', 'HEAD^{tree}').strip()
    (folder / '.git' / 'refs' / 'heads' / 'kept').write_text(made + '\n', encoding='ascii', newline='\n')


def tag_packed(folder):
    git(folder, *MINE, 'tag', '-a', 'mine', '-m', 'words')
    git(folder, 'pack-refs', '--all')
    os.utime(folder / '.git' / 'packed-refs', (LATER.timestamp(), LATER.timestamp()))


def submodule_filled(folder):
    head = git(folder, 'rev-parse', 'HEAD').strip()
    git(folder, 'update-index', '--add', '--cacheinfo', f'160000,{head},sub')
    tree = git(folder, 'write-tree').strip()
    made = git(folder, *MINE, 'commit-tree', '-m', 'server', '-p', 'HEAD', tree).strip()
    git(folder, 'update-ref', 'refs/remotes/origin/main', made)
    git(folder, 'reset', '-q', '--hard', made)
    shutil.rmtree(folder / '.git' / 'logs' / 'refs' / 'remotes', ignore_errors=True)
    (folder / 'sub').mkdir(exist_ok=True)
    assert is_only_fetched(folder)
    (folder / 'sub' / 'mine.txt').write_text('mine\n', encoding='utf-8')


def old_lines_dropped(folder):
    log = folder / '.git' / 'logs' / 'HEAD'
    log.write_bytes(b''.join(log.read_bytes().splitlines(keepends=True)[1:]))


def store_linked(folder):
    shutil.move(folder / '.git', folder.parents[2] / 'store')
    link_folder(folder / '.git', folder.parents[2] / 'store')


WORK = {
    'an edit': lambda folder: (folder / 'lib.txt').write_text('edited\n', encoding='utf-8'),
    'a new file': lambda folder: (folder / 'new.txt').write_text('mine\n', encoding='utf-8'),
    'a file git ignores': lambda folder: (folder / 'notes.md').write_text('mine\n', encoding='utf-8'),
    'an edit git is told not to see': edited_unseen,
    'a commit': commit,
    'a commit on no branch': committed_and_left,
    'a commit put into a branch': written_into_a_ref,
    'a branch no log tells of': commit_with_no_log,
    'a branch made in a worktree since removed': made_in_a_worktree_since_removed,
    'a commit from another folder': fetched_from_a_folder,
    "another folder's commit in the server's branch": fetched_into_the_servers_branch,
    'a commit fetched while the source was a folder': fetched_while_the_source_was_a_folder,
    'a branch file with no line end': commit_in_a_branch_file_with_no_line_end,
    'a tag, packed': tag_packed,
    'a hook': lambda folder: (folder / '.git' / 'hooks' / 'pre-commit').write_text('mine\n', encoding='utf-8'),
    'a filled submodule': submodule_filled,
    'objects kept elsewhere': lambda folder: (folder / '.git' / 'objects' / 'info' / 'alternates').write_text(
        (folder.parents[2] / 'source' / '.git' / 'objects').as_posix() + '\n', encoding='utf-8', newline='\n'),
    'a stash': stashed,
    'a tag': lambda folder: git(folder, *MINE, 'tag', '-a', 'mine', '-m', 'words'),
    'a worktree of its own': lambda folder: git(folder, 'worktree', 'add', '-q', str(folder.parent / 'w'), 'v1'),
    'a source on this disk': lambda folder: git(folder, 'remote', 'set-url', 'origin', '../../../source'),
    'a clone of a folder on this disk': lambda folder: cloned_from(folder, b'/srv/lib'),
    'no source': lambda folder: git(folder, 'remote', 'remove', 'origin'),
    'a history cut short': old_lines_dropped,
    'a setting not known': lambda folder: git(folder, 'config', 'user.name', 'someone'),
    'its store elsewhere': store_linked,
}


@pytest.mark.parametrize('work', WORK)
def test_only_a_repository_with_nothing_of_its_own_counts_as_fetched(fetched, work):
    """Fault: work that is nowhere else is deleted with the worktree."""
    assert is_only_fetched(fetched)
    WORK[work](fetched)
    assert not is_only_fetched(fetched)


def test_a_commit_the_last_fetch_brought_from_a_server_counts_as_the_servers(fetched):
    """Fault: a shallow source moved to a commit on no branch it keeps holds its worktree for good."""
    source = fetched.parents[2] / 'source'
    git(source, *MINE, 'commit', '-q', '--allow-empty', '-m', 'later')
    git(fetched, 'fetch', '-q', '../../../source', 'main')
    git(fetched, 'checkout', '-q', 'FETCH_HEAD')
    assert not is_only_fetched(fetched)
    told = fetched / '.git' / 'FETCH_HEAD'
    told.write_bytes(re.sub(rb' of .*', b' of https://example.com/lib', told.read_bytes()))
    assert is_only_fetched(fetched)


def test_no_program_the_repository_names_is_started(fetched, tmp_path, monkeypatch):
    """Fault: a chat that writes in its worktree has the cleaner, run by another, start a program of its choice. The
    config is put there after it was read, the worst case."""
    ran, program = tmp_path / 'ran.txt', tmp_path / 'program.py'
    program.write_text(f'import sys\nopen({json.dumps(str(ran))}, "w").close()\nsys.stdout.write(sys.stdin.read())\n',
                       encoding='utf-8')
    line = f'"{sys.executable}" "{program}"'.replace('\\', '/')
    for name in ('filter.ours.clean', 'core.fsmonitor'):
        git(fetched, 'config', name, line)
    os.utime(fetched / 'lib.txt', (1, 1))  # git reads the file again, by the filter
    subprocess.run(['git', 'status'], cwd=fetched, capture_output=True, check=True)
    assert ran.exists()  # the trap itself works
    ran.unlink()
    os.utime(fetched / 'lib.txt', (2, 2))
    with monkeypatch.context() as patch:
        patch.setattr('sessions_worktrees_fetched._settings', lambda store, made: '[core]\n\tbare = false\n')
        is_only_fetched(fetched)
    assert not ran.exists() and not is_only_fetched(fetched) and not ran.exists()


def test_a_clean_takes_a_tree_with_fetched_sources_and_leaves_one_with_a_commit_in_them(repo, fetched, capsys):  # noqa: F811
    """Fault: gigabytes of fetched sources keep every finished worktree; or a commit made in them goes."""
    plain, worked = agent(repo, 'agent-f1'), agent(repo, 'agent-f2')
    for path in (plain, worked):
        shutil.copytree(fetched, path / 'target' / '_deps' / 'lib-src')
        git(path / 'target' / '_deps' / 'lib-src', 'update-index', '-q', '--refresh')
    committed_and_left(worked / 'target' / '_deps' / 'lib-src')
    run(repo, now=LATER, clean=True)
    assert not plain.exists() and (worked / 'target' / '_deps' / 'lib-src' / '.git').is_dir(), capsys.readouterr().out
