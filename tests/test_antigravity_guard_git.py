"""Antigravity guard G2-G4 (j784): guard_git.py, shared with Codex, as AG's context rule. The mod parity cases run
through AG's judge in tests/test_codex_guard_git.py; here the AG seam: the payload's folder, scratch repos, the
folder's own worktree, Codex's security extras left out. Repos are folders under tmp only (no git run); the temp
folder moved to a sibling so they count as project trees."""
import importlib.util
import json
import tempfile

import pytest

from helpers import ROOT


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = _load('ag_guard_git_test', ROOT / 'harness' / 'antigravity' / 'guard.py')


@pytest.fixture(autouse=True)
def temp_elsewhere(monkeypatch, tmp_path_factory):
    root = tmp_path_factory.getbasetemp() / 'ag-guard-temp'
    root.mkdir(exist_ok=True)
    monkeypatch.setattr(tempfile, 'tempdir', str(root))
    return root


def agree(folder):
    """The /sessions agreement `sessions.py setup` writes: the mod's (and AG's) test for a shared tree."""
    rules = folder / '.claude' / 'rules'
    rules.mkdir(parents=True)
    (rules / 'sessions.md').write_text('agreement', encoding='utf-8')


def project(base, shared=True):
    """A main checkout (a `.git` folder) at base/Dev/proj; shared: set up for /sessions."""
    folder = base / 'Dev' / 'proj'
    (folder / '.git').mkdir(parents=True)
    if shared:
        agree(folder)
    return folder


def worktree(base):
    """A linked worktree at base/Dev/wt of a main checkout at base/Dev/main, its HEAD on main."""
    common = base / 'Dev' / 'main' / '.git'
    entry = common / 'worktrees' / 'wt'
    entry.mkdir(parents=True)
    (common / 'HEAD').write_text('ref: refs/heads/main\n', encoding='utf-8')
    (entry / 'HEAD').write_text('ref: refs/heads/agent\n', encoding='utf-8')
    (entry / 'commondir').write_text('../..\n', encoding='utf-8')
    tree = base / 'Dev' / 'wt'
    tree.mkdir(parents=True)
    (entry / 'gitdir').write_text(f'{(tree / ".git").as_posix()}\n', encoding='utf-8')
    (tree / '.git').write_text(f'gitdir: {entry.as_posix()}\n', encoding='utf-8')
    agree(base / 'Dev' / 'main')
    return tree


def judge(command, folder, windows=False, key='Cwd'):
    args = {'command': command}
    payload = {'toolCall': {'name': 'run_command', 'args': args}}
    if folder is not None:
        if key == 'workspacePaths':
            payload[key] = [folder.as_posix()]
        elif key == 'payload cwd':
            payload['cwd'] = folder.as_posix()
        else:
            args[key] = folder.as_posix()
    return guard.judge(payload, (ROOT / 'tests' / 'no-such-home').as_posix(), 'win32' if windows else 'linux')


REFUSED = [('G2', 'git add -A'), ('G3', 'git commit -m x'), ('G4', 'git reset --hard'), ('G4', 'git stash'),
           ('G4', 'git checkout -- .'), ('G4', 'git switch main')]


@pytest.mark.parametrize('key', ['Cwd', 'cwd', 'payload cwd', 'workspacePaths'])
def test_every_payload_folder_shape_turns_the_rules_on(tmp_path, key):
    folder = project(tmp_path)
    for rule, command in REFUSED:
        for windows in (False, True):
            said = judge(command, folder, windows, key) or ''
            assert said.startswith(f'guard {rule}:'), (command, windows, said)


def test_no_folder_judges_only_a_tree_named_absolutely(tmp_path):
    """No folder in the payload (or piped text): relative calls are off; an absolute -C or cd is judged (mod)."""
    folder = project(tmp_path)
    for _, command in REFUSED:
        assert judge(command, None) is None, command
    assert judge(f'git -C {folder.as_posix()} add -A', None).startswith('guard G2:')
    assert judge(f'cd {folder.as_posix()}; git add -A', None).startswith('guard G2:')
    assert judge(f'echo "git -C {folder.as_posix()} add -A" | bash', folder).startswith('guard G2:')


def test_no_checkout_leaves_the_rules_off_but_a_named_tree_keeps_them(tmp_path):
    """A folder in no checkout holds no shared tree (the mod's rule); `git -C <project>` from it still acts on one."""
    folder = project(tmp_path)
    plain = tmp_path / 'plain'
    plain.mkdir()
    for _, command in REFUSED:
        assert judge(command, plain) is None, command
    assert judge(f'git -C {folder.as_posix()} add -A', plain).startswith('guard G2:')
    assert judge(f'cd {folder.as_posix()} && git commit -m x', plain).startswith('guard G3:')


def test_a_repo_with_no_sessions_agreement_is_left_alone(tmp_path):
    """Review F1: a repo not set up for /sessions (a new project, a toy repo) is unguarded, ref rules included."""
    folder = project(tmp_path, shared=False)
    for _, command in [*REFUSED, ('G4', 'git branch -m main other')]:
        assert judge(command, folder) is None, command
    agree(tmp_path / 'Dev')  # the agreement in a folder above the repo counts too (j228)
    assert judge('git add -A', folder).startswith('guard G2:')


def test_line_and_runner_forms(tmp_path):
    folder = project(tmp_path)
    (folder / 'sub').mkdir()
    for command, windows in (('cd sub && git add -A', False), ('bash -c "git add -A"', False),
                             ('git -C sub commit -m x', False), ('Set-Location sub; git add .', True),
                             ('git.exe stash', True)):
        assert (judge(command, folder, windows) or '').startswith('guard G'), command
    # review F3: cmd's `cd /d DIR` and PowerShell's `Set-Location -Path DIR`, from the tree and from the folder above
    for where in (folder, folder.parent):
        for command in (f'cmd /c "cd /d {folder} && git add -A"', f'Set-Location -Path {folder}; git add -A'):
            assert (judge(command, where, True) or '').startswith('guard G2:'), (command, where)
    for command in ('git add a.txt', 'git commit -m x -- a.txt', 'git status', 'git stash list', 'git log -1'):
        assert judge(command, folder) is None, command


def test_scratch_repo_below_temp_is_left_alone(temp_elsewhere):
    scratch = temp_elsewhere / 'scratch'
    (scratch / '.git').mkdir(parents=True, exist_ok=True)
    if not (scratch / '.claude').exists():
        agree(scratch)  # even set up for /sessions: a throwaway repo below temp stays unguarded
    for _, command in REFUSED:
        assert judge(command, scratch) is None, command


def test_any_worktree_left_alone_but_the_shared_branch_kept(tmp_path):
    """Review F2: every linked worktree is one agent's own copy (the mod), whatever folder the payload names."""
    tree = worktree(tmp_path)
    main = tmp_path / 'Dev' / 'main'
    for command in ('git add -A', 'git commit -m x', 'git reset --hard', 'git checkout -- .'):
        assert judge(command, tree) is None, command
    assert judge(f'git -C {tree.as_posix()} commit -m x', main) is None
    assert judge('cd ../wt; git commit -m x', main) is None
    assert judge('git -C wt commit -m x', tmp_path / 'Dev') is None
    assert judge(f'git -C {main.as_posix()} add -A', tree).startswith('guard G2:')
    assert judge('git branch -m main other', tree).startswith('guard G4:')  # D3: refs are the whole repo's


def test_switch_names_the_coordinated_route_with_no_typed_lift(tmp_path):
    said = judge('git switch main', project(tmp_path))
    assert said.endswith(guard.git_rule.__globals__['refs'].SWITCH_ROUTE) and 'terminal CLI' not in said


def test_codex_security_extras_stay_out(tmp_path, temp_elsewhere):
    """Guard cut 2026-12-17, j761 F3/F5: a plain push free, no unknown-subcommand or inline-alias refusal, no
    hidden-folder refusal, GIT_* words not read; Codex (security on) still refuses each."""
    folder = project(tmp_path)
    scratch = temp_elsewhere / 'scratch-env'
    (scratch / '.git').mkdir(parents=True, exist_ok=True)
    cases = [('git push origin main', folder), ('git lg', folder), ('git -c alias.s=stash s', folder),
             ('git worktree remove x', folder), ('git -C $(pwd) status', folder), ('GIT_DIR=x git add -A', scratch)]
    for command, where in cases:
        assert judge(command, where) is None, command
    codex = guard.git_rule
    for command, where in cases[1:]:
        argv = guard.plain_segments(command)[0][0]
        assert codex(argv, False, where.as_posix()), command


HEADING = '## Decisions: autonomous project'
SKIPS = ['git push --no-verify', 'git push --no-ver origin main', 'git -c core.hooksPath=/dev/null push',
         'git -c core.hookspath push', 'git --config-env=core.hooksPath=EMPTY push', 'bash -c "git push --no-verify"',
         'git status; git push --no-verify', 'cd $X && git push --no-verify', 'git -C "$R" push --no-ver']


def test_push_past_the_scan_refused_in_an_autonomous_project(tmp_path):
    """A secret leaves by a push nobody watches; the rule is the mod's (rules.ts hookSkippingPushes, command.ts)."""
    folder, plain = project(tmp_path), project(tmp_path / 'plain')
    (folder / 'AGENTS.md').write_text(f'# P\n{HEADING}\n', encoding='utf-8')
    (plain / 'AGENTS.md').write_text(f'# P\n```\n{HEADING}\n```\n', encoding='utf-8')  # an example of the section
    for command in SKIPS:
        assert (judge(command, folder) or '').startswith('guard G7: this project is autonomous'), command
        assert judge(command, plain) is None, command
    assert judge(f'git -C {folder.as_posix()} push --no-verify', plain).startswith('guard G7:')
    assert judge('git push --no-verify', folder, True).startswith('guard G7:')
    for command in ('git push', 'git push --no-thin', 'git -c user.name=x push', 'git log --grep=--no-verify'):
        assert judge(command, folder) is None, command
    mod = (ROOT / 'mods' / 'guard' / 'hooks' / 'command.ts').read_text(encoding='utf-8')
    assert f"const AUTONOMOUS_HEADING = '{HEADING}'" in mod and guard.git_rule.__globals__['tree'].AUTONOMOUS_HEADING == HEADING


def test_hook_output_denies_with_the_rule(tmp_path):
    raw = json.dumps({'toolCall': {'name': 'run_command',
                                   'args': {'command': 'git add .', 'Cwd': project(tmp_path).as_posix()}}})
    said = json.loads(guard.hook_output(raw.encode(), ROOT / 'tests' / 'no-such-home', 'linux'))
    assert said['decision'] == 'deny' and said['reason'].startswith('guard G2:')
