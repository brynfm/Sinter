"""The Pi caller's project through a real linked worktree (j353 spec D2 [I5, R2-I3], plan R3): a Pi session started in
its own tree `.claude/worktrees/pi-<role>` belongs to the main tree's project, and a command run in that tree maps to
main the same way. Real `git worktree`: target sessions-git. Temp roots only; no machine or user git config. The Pi
hook's own mapping (no git: its 1 s budget) gives the same project (T7b review I3)."""
import importlib.util
import json
import os
from pathlib import Path

import sessions_pi_caller as caller
from helpers import SID_C, START, coordinated, coordinator_file, git, git_project, project

HOOK_FILE = Path(__file__).resolve().parents[1] / 'skill' / 'pi' / 'pi_session_hook.py'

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


def main_and_tree(tmp_path, monkeypatch):
    """A git project with one commit (src/a.py) and its linked tree .claude/worktrees/pi-builder."""
    main = git_project(tmp_path, monkeypatch)
    git_ok(main, 'config', 'user.name', 'Tree Tester')
    git_ok(main, 'config', 'user.email', 'tree.tester@example.invalid')
    git_ok(main, 'config', 'commit.gpgsign', 'false')
    (main / 'src').mkdir()
    (main / 'src' / 'a.py').write_text('x = 1\n', encoding='utf-8')
    git_ok(main, 'add', '.')
    git_ok(main, 'commit', '-q', '-m', 'base')
    git_ok(main, 'worktree', 'add', '-q', '.claude/worktrees/pi-builder', '-b', 'pi/builder')
    return main, main / '.claude' / 'worktrees' / 'pi-builder'


def test_cwd_in_own_tree_maps_to_main(tmp_path, monkeypatch):
    main, tree = main_and_tree(tmp_path, monkeypatch)
    coordinated(tmp_path, main)  # the coordinator lives in the main tree only
    coordinator_file(tmp_path, SID_C, 102, START + 102, folder=main)
    assert same(caller.project_main_tree(tree)) == same(main)
    assert same(caller.project_main_tree(tree / 'src')) == same(main / 'src')
    assert same(caller.project_main_tree(main)) == same(main)
    for started, here in ((tree, tree / 'src'), (tree / 'src', main), (main, tree)):
        env = {**PI_ENV, 'PI_SESSION_FILE': str(session_file(tmp_path, started))}
        assert same(caller.pi_project(env, here)) == same(main), (started, here)


def test_hook_project_is_the_callers(tmp_path, monkeypatch):
    """T7b review I3: the hook's project for a start folder (no git: a linked tree's .git file and commondir) equals
    sessions.py's (git rev-parse, worktree list): main tree, a folder in it, a linked tree (absolute and, where git
    has --relative-paths, relative gitdir), a folder in it, and a set-up folder outside any repository."""
    spec = importlib.util.spec_from_file_location('pi_session_hook_for_git', HOOK_FILE)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    main, tree = main_and_tree(tmp_path, monkeypatch)
    folders = [main, main / 'src', tree, tree / 'src']
    if git(main, 'worktree', 'add', '-q', '--relative-paths', '.claude/worktrees/pi-relative', '-b',
           'pi/relative').returncode == 0:  # git 2.48 and later
        relative = main / '.claude' / 'worktrees' / 'pi-relative'
        assert not Path((relative / '.git').read_text(encoding='utf-8').split(':', 1)[1].strip()).is_absolute()
        folders += [relative, relative / 'src']
    plain = project(tmp_path, 'Plain')
    (plain / 'docs').mkdir()
    folders += [plain, plain / 'docs']
    for folder in folders:
        found = hook.project_of(str(folder), hook._home())
        assert found is not None and same(found) == same(caller._pi_main_project(folder)), folder
    assert same(hook.project_of(str(tree / 'src'), hook._home())) == same(main)
