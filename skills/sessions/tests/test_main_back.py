"""`sessions.py main-back` (j937): the coordinator puts the main folder back on main, only when nothing is lost. Same
tmp repo as test_land_branch: never the real one."""
import os
import sys
from types import SimpleNamespace

import pytest

import sessions
import sessions_land_worktree as worktree
import sessions_main_back as main_back
from helpers import NOW
from land_helpers import commit, edit, git_ok, main_state
from test_land_branch import host_view, main_commit, repo, stays_in_tmp  # noqa: F401


@pytest.fixture(autouse=True)
def coordinated(monkeypatch):
    monkeypatch.setattr(main_back, 'project_coordinator', lambda project: SimpleNamespace(holder='x'))
    monkeypatch.setattr(worktree, 'coordinator_here', lambda held: True)


def back(repo, capsys, *words):
    code = sessions.main(['main-back', *words], repo.env, NOW)
    return code, capsys.readouterr().out


def left_on_side(repo):
    """The main folder on `side`, one commit of its own (side.txt, beta changed); main one commit further."""
    git_ok(repo.main, 'switch', '-q', '-c', 'side')
    edit(repo.main, 'side.txt')
    edit(repo.main, 'tools/beta.py', 'side')
    tip = commit(repo.main, 'side')
    git_ok(repo.main, 'switch', '-q', 'main')
    main_commit(repo, 'only-main.txt')
    git_ok(repo.main, 'switch', '-q', 'side')
    return tip


def where(repo):
    return git_ok(repo.main, 'rev-parse', '--symbolic-full-name', 'HEAD'), main_state(repo)


def test_back_on_main_with_every_commit_and_change_kept(repo, capsys):
    tip = left_on_side(repo)
    (repo.main / 'tools' / 'alpha.py').write_bytes(b'not committed')  # the same on both branches: git carries it
    (repo.main / 'new.txt').write_bytes(b'not tracked')
    before = where(repo)
    code, out = back(repo, capsys, '--dry-run')
    assert (code, where(repo)) == (0, before) and 'would put' in out
    code, out = back(repo, capsys)
    assert code == 0 and 'on main again' in out and 'side keeps the commits left behind' in out
    assert git_ok(repo.main, 'symbolic-ref', 'HEAD') == 'refs/heads/main'
    assert git_ok(repo.main, 'rev-parse', 'side') == tip
    assert (repo.main / 'tools' / 'alpha.py').read_bytes() == b'not committed'
    assert (repo.main / 'new.txt').read_bytes() == b'not tracked'
    assert back(repo, capsys) == (0, 'The main folder is on main already.\n')


def test_a_file_that_becomes_a_folder_and_a_submodule_are_no_leftovers(repo, capsys):
    git_ok(repo.main, 'switch', '-q', '-c', 'side')
    edit(repo.main, 'swap')
    git_ok(repo.main, 'update-index', '--add', '--cacheinfo', '160000', git_ok(repo.main, 'rev-parse', 'HEAD'), 'sub')
    commit(repo.main, 'side')
    git_ok(repo.main, 'switch', '-q', 'main')
    main_commit(repo, 'swap/inner.txt')
    git_ok(repo.main, 'switch', '-q', 'side')
    (repo.main / 'sub').mkdir(exist_ok=True)
    (repo.main / 'sub' / 'own.txt').write_bytes(b'the submodule keeps this')
    code, out = back(repo, capsys)
    assert code == 0 and 'on main again' in out, out
    assert (repo.main / 'swap' / 'inner.txt').is_file()


def not_the_coordinator(repo, monkeypatch):
    monkeypatch.setattr(worktree, 'coordinator_here', lambda held: False)


def a_change_main_would_replace(repo, monkeypatch):
    (repo.main / 'tools' / 'beta.py').write_bytes(b'not committed')


def an_ignored_file_where_main_has_one(repo, monkeypatch):
    (repo.main / '.git' / 'info').mkdir(exist_ok=True)
    (repo.main / '.git' / 'info' / 'exclude').write_bytes(b'only-main.txt\n')
    (repo.main / 'only-main.txt').write_bytes(b'mine')


def a_merge_under_way(repo, monkeypatch):
    (repo.main / '.git' / 'MERGE_HEAD').write_bytes(git_ok(repo.main, 'rev-parse', 'main').encode() + b'\n')


def commits_no_branch_holds(repo, monkeypatch):
    git_ok(repo.main, 'switch', '-q', '--detach')
    edit(repo.main, 'loose.txt')
    commit(repo.main, 'loose')


def commits_only_a_tag_holds(repo, monkeypatch):
    commits_no_branch_holds(repo, monkeypatch)
    git_ok(repo.main, 'tag', 'kept')


def staged_only(repo, monkeypatch):
    edit(repo.main, 'tools/beta.py', 'staged')
    (repo.main / 'tools' / 'beta.py').write_bytes(git_ok(repo.main, 'show', 'HEAD:tools/beta.py').encode())


def staged_below_a_file_of_main(repo, monkeypatch):
    edit(repo.main, 'only-main.txt/inner.txt')
    (repo.main / 'only-main.txt' / 'inner.txt').unlink()
    (repo.main / 'only-main.txt').rmdir()


def git_told_to_look_elsewhere(repo, monkeypatch):
    monkeypatch.setenv('GIT_WORK_TREE', str(repo.main.parent))


@pytest.mark.parametrize('spoil, said', [
    (commits_only_a_tag_holds, 'no branch holds'), (staged_only, 'differ on main'),
    (staged_below_a_file_of_main, 'only-main.txt/inner.txt'), (git_told_to_look_elsewhere, 'GIT_WORK_TREE'),
    (not_the_coordinator, "only the project's coordinator"), (a_change_main_would_replace, 'differ on main'),
    (an_ignored_file_where_main_has_one, 'would be replaced'), (a_merge_under_way, 'MERGE_HEAD'),
    (commits_no_branch_holds, 'no branch holds')])
def test_refused_and_nothing_changed(repo, capsys, monkeypatch, spoil, said):
    left_on_side(repo)
    spoil(repo, monkeypatch)
    with monkeypatch.context() as plain:
        plain.delenv('GIT_WORK_TREE', raising=False)
        before = where(repo)
    code, out = back(repo, capsys)
    assert code == 1 and said in out, out
    monkeypatch.delenv('GIT_WORK_TREE', raising=False)
    assert where(repo) == before


def test_a_switch_that_stops_half_way_says_so(repo, capsys):
    """Git writes the files first and moves HEAD last: a hook's no comes between."""
    left_on_side(repo)
    hooks = repo.main / '.git' / 'hooks'
    hooks.mkdir(exist_ok=True)
    (hooks / 'reference-transaction').write_bytes(b'#!/bin/sh\nexit 1\n')
    os.chmod(hooks / 'reference-transaction', 0o755)
    code, out = back(repo, capsys)
    assert code == 1 and out.startswith('HALF MOVED') and 'only-main.txt' in out and 'tools/beta.py' in out, out


@pytest.mark.skipif(sys.platform != 'win32', reason='only Windows keeps an open file from being replaced')
def test_a_file_another_program_holds_open_is_named(repo, capsys):
    left_on_side(repo)
    with open(repo.main / 'tools' / 'beta.py', 'rb'), open(repo.main / 'side.txt', 'rb'):
        code, out = back(repo, capsys)
    assert code == 1 and out.startswith('NOT DONE') and 'side.txt' in out and 'tools/beta.py' in out, out
