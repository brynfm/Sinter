"""j207 D0: the private-name list sits in the main checkout (gitignored); a linked worktree must still find it."""
import shutil
import subprocess
from pathlib import Path

import pytest

from cidelib import pack

pytestmark = pytest.mark.skipif(shutil.which('git') is None, reason='git is not installed')

NAMES = ['Zorblax', 'quuxinator']


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(['git', '-c', 'user.name=Test Person', '-c', 'user.email=test@example.com',
                           '-c', 'commit.gpgsign=false', *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


def main_repo(tmp_path: Path) -> Path:
    folder = tmp_path / 'main'
    folder.mkdir()
    (folder / 'a.txt').write_text('plain\n', encoding='utf-8')
    git(folder, 'init', '-q')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'one')
    return folder


def worktree(main: Path, tmp_path: Path) -> Path:
    folder = tmp_path / 'linked'
    git(main, 'worktree', 'add', '-q', str(folder), '-b', 'side')
    return folder


def write_list(folder: Path, names: list[str]) -> None:
    (folder / pack.PRIVATE_NAMES).write_text('\n'.join(names) + '\n', encoding='utf-8')


def test_worktree_finds_main_repo_list(tmp_path):
    main = main_repo(tmp_path)
    write_list(main, NAMES)
    linked = worktree(main, tmp_path)
    assert pack._names(linked) == NAMES
    (linked / 'b.txt').write_text('holds zorblax here\n', encoding='utf-8')
    git(linked, 'add', 'b.txt')
    assert pack.private_hits(linked) == ['b.txt: zorblax']


def test_own_list_wins(tmp_path):
    main = main_repo(tmp_path)
    write_list(main, NAMES)
    linked = worktree(main, tmp_path)
    write_list(linked, ['own-only'])
    assert pack._names(linked) == ['own-only']
    assert pack.names_file(linked) == linked / pack.PRIVATE_NAMES


def test_worktree_without_list_skips(tmp_path):
    main = main_repo(tmp_path)
    linked = worktree(main, tmp_path)
    assert pack._names(linked) == []
    assert pack.unchecked_note(linked) != []


def test_not_a_repo_reads_folder(tmp_path):
    folder = tmp_path / 'plain'
    folder.mkdir()
    assert pack.names_file(folder) == folder / pack.PRIVATE_NAMES
    assert pack._names(folder) == []
    write_list(folder, NAMES)
    assert pack._names(folder) == NAMES
