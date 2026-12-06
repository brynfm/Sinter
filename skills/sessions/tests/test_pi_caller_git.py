"""The Pi caller's project through a real linked worktree (j353 spec D2 [I5, R2-I3], plan R3): a Pi session started in
its own tree `.claude/worktrees/pi-<role>` belongs to the main tree's project, and a command run in that tree maps to
main the same way. Real `git worktree`: target sessions-git. Temp roots only; no machine or user git config."""
import json
import os

import sessions_pi_caller as caller
from helpers import SID_C, START, coordinated, coordinator_file, git, git_project

PI_ENV = {'PI_CODING_AGENT': 'true', 'PI_SESSION_ID': '7c1e9a20-3b4d-4f5e-8a6b-9c0d1e2f3a4b'}


def git_ok(folder, *args):
    ran = git(folder, *args)
    assert ran.returncode == 0, ran.stderr
    return ran.stdout.strip()


def session_file(tmp_path, started):
    """A Pi session file: its header line, `cwd` = where Pi started."""
    path = tmp_path / 'pi-sessions' / 'session.jsonl'
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({'type': 'session', 'cwd': str(started)}) + chr(10), encoding='utf-8')
    return path


def same(path):
    return os.path.normcase(os.path.realpath(path))


def test_cwd_in_own_tree_maps_to_main(tmp_path, monkeypatch):
    main = git_project(tmp_path, monkeypatch)
    git_ok(main, 'config', 'user.name', 'Tree Tester')
    git_ok(main, 'config', 'user.email', 'tree.tester@example.invalid')
    git_ok(main, 'config', 'commit.gpgsign', 'false')
    (main / 'src').mkdir()
    (main / 'src' / 'a.py').write_text('x = 1\n', encoding='utf-8')
    git_ok(main, 'add', '.')
    git_ok(main, 'commit', '-q', '-m', 'base')
    git_ok(main, 'worktree', 'add', '-q', '.claude/worktrees/pi-builder', '-b', 'pi/builder')
    tree = main / '.claude' / 'worktrees' / 'pi-builder'
    coordinated(tmp_path, main)  # the coordinator lives in the main tree only
    coordinator_file(tmp_path, SID_C, 102, START + 102, folder=main)
    assert same(caller.project_main_tree(tree)) == same(main)
    assert same(caller.project_main_tree(tree / 'src')) == same(main / 'src')
    assert same(caller.project_main_tree(main)) == same(main)
    for started, here in ((tree, tree / 'src'), (tree / 'src', main), (main, tree)):
        env = {**PI_ENV, 'PI_SESSION_FILE': str(session_file(tmp_path, started))}
        assert same(caller.pi_project(env, here)) == same(main), (started, here)
