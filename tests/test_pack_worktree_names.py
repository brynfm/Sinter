"""j207 D0: the private-name list sits in the main checkout (gitignored); a linked worktree must still find it."""
import shutil
import subprocess
from pathlib import Path

import pytest

from sinterlib import pack

pytestmark = pytest.mark.skipif(shutil.which('git') is None, reason='git is not installed')

NAMES = ['Zorblax', 'quuxinator']
NL = chr(10)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(['git', '-c', 'user.name=Test Person', '-c', 'user.email=test@example.com',
                           '-c', 'commit.gpgsign=false', *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


def main_repo(tmp_path: Path) -> Path:
    folder = tmp_path / 'main'
    folder.mkdir()
    (folder / 'a.txt').write_text('plain' + NL, encoding='utf-8')
    git(folder, 'init', '-q')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'one')
    return folder


def worktree(main: Path, tmp_path: Path) -> Path:
    folder = tmp_path / 'linked'
    git(main, 'worktree', 'add', '-q', str(folder), '-b', 'side')
    return folder


def write_list(folder: Path, names: list[str]) -> None:
    (folder / pack.PRIVATE_NAMES).write_text(NL.join(names) + NL, encoding='utf-8')


def test_worktree_finds_main_repo_list(tmp_path):
    main = main_repo(tmp_path)
    write_list(main, NAMES)
    linked = worktree(main, tmp_path)
    assert pack._names(linked) == NAMES
    (linked / 'b.txt').write_text('holds zorblax here' + NL, encoding='utf-8')
    git(linked, 'add', 'b.txt')
    assert pack.private_hits(linked) == ['b.txt: private name']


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


def fake_git(answers, calls):
    """pack._git answering from a table, recording each call's arguments."""
    def run(sinter, *args, stdin=None):
        calls.append(args)
        return answers[args]
    return run


def test_old_git_echoed_flag_falls_back_to_the_relative_dir(tmp_path, monkeypatch):
    # review T1-m2: git < 2.31 echoes --path-format back with exit 0; the second rev-parse answers and its relative
    # value is joined to the folder.
    linked = tmp_path / 'linked'
    linked.mkdir()
    calls = []
    answers = {('rev-parse', '--path-format=absolute', '--git-common-dir'):
               pack._Done(0, '--path-format=absolute' + NL + '../main/.git' + NL, ''),
               ('rev-parse', '--git-common-dir'): pack._Done(0, '../main/.git' + NL, '')}
    monkeypatch.setattr(pack, '_git', fake_git(answers, calls))
    assert pack._common_dir(linked) == linked / '../main/.git'
    assert calls == list(answers)
    assert pack.names_file(linked) == linked / '../main' / pack.PRIVATE_NAMES


def test_common_dir_not_named_git_reads_the_folder(tmp_path, monkeypatch):
    # review T1-m2: a common dir such as x.git (a bare repo's) is no main checkout: the folder's own path.
    linked = tmp_path / 'linked'
    linked.mkdir()
    answers = {('rev-parse', '--path-format=absolute', '--git-common-dir'):
               pack._Done(0, (tmp_path / 'x.git').as_posix() + NL, '')}
    monkeypatch.setattr(pack, '_git', fake_git(answers, []))
    assert pack.names_file(linked) == linked / pack.PRIVATE_NAMES
