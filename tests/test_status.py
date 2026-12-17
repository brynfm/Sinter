import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
from datetime import datetime

import pytest

from helpers import ROOT, World

NOW = datetime(2026, 10, 15, 9, 30, 0)


def installed(world, files=None):
    for name, text in (files or {'SKILL.md': 'S'}).items():
        world.sinter_file(f'skills/s/skill/{name}', text)
    world.machine({'root': 'C:/Dev', 'python': 'python', 'skills': ['s'], 'rules': ['one']})
    assert world.run('install', '--machine', 'home', '--apply', now=NOW)[0] == 0


def test_a_clean_machine_says_so_and_brief_says_nothing(tmp_path):
    world = World(tmp_path)
    installed(world)
    assert world.run('status')[1].strip() == 'This machine matches Sinter.'
    assert world.run('status', '--brief') == (0, '')


def test_each_list_gets_its_items(tmp_path):
    world = World(tmp_path)
    installed(world, {'SKILL.md': 'S', 'a.py': 'A', 'b.py': 'B', 'c.py': 'C', 'd.py': 'D'})
    world.live_file('skills/s/a.py', 'mine')                 # edited here
    world.sinter_file('skills/s/skill/b.py', 'B2')             # newer in Sinter
    world.live_file('skills/s/c.py', 'mine')
    world.sinter_file('skills/s/skill/c.py', 'C2')             # both
    (world.claude / 'skills/s/d.py').unlink()                # missing
    world.live_file('skills/other/SKILL.md', 'O')            # unknown skill
    world.live_file('skills/s/extra.txt', 'x')               # unknown file inside a managed skill
    world.live_file('hooks/mine.sh', 'x')                    # unknown hook script
    world.live_file('hooks/compact-handoff.log', 'log')      # not a script: ignored
    world.live_file('agents/mine.md', 'x')                   # unknown agent definition
    world.live_file('agents/notes.txt', 'x')                 # not a definition: ignored
    world.live_file('skills/synced/x/SKILL.md', 'x')         # unmanaged
    out = world.run('status', python_ok=False)[1]
    for expected in ('edited here, not in Sinter', 'skills/s/a.py', 'newer in Sinter, not installed', 'skills/s/b.py',
                     'changed on both sides', 'skills/s/c.py', 'recorded but missing here', 'skills/s/d.py',
                     'here but unknown to Sinter', 'skills/other', 'skills/s/extra.txt', 'hooks/mine.sh',
                     'agents/mine.md', '"python" does not run Python here'):
        assert expected in out
    assert 'compact-handoff.log' not in out and 'synced' not in out and 'notes.txt' not in out


def test_keep_local_quietens_status(tmp_path):
    world = World(tmp_path)
    installed(world)
    world.live_file('skills/engineering/x/SKILL.md', 'x')
    world.run('keep-local', 'skills/engineering')
    assert world.run('status', '--brief') == (0, '')


def test_brief_is_one_line_of_counts(tmp_path):
    world = World(tmp_path)
    installed(world, {'SKILL.md': 'S', 'a.py': 'A'})
    world.live_file('skills/s/a.py', 'mine')
    world.live_file('skills/other/SKILL.md', 'O')
    assert world.run('status', '--brief')[1].strip() == \
        'Sinter: 1 edited here, not in Sinter; 1 here but unknown to Sinter. Run: sinter.py status'


def test_brief_never_fails_aloud(tmp_path):
    world = World(tmp_path)
    world.live_file('sinter/installed.json', '{broken')
    assert world.run('status', '--brief') == (0, '')


def test_not_installed_says_how_to_start(tmp_path):
    assert 'install --machine NAME' in World(tmp_path).run('status')[1]


# The hook gives its notice check 1 s (BUDGET_SECONDS) and the Fable verdict 2 s (FABLE_SECONDS): a Python start on a loaded
# machine (CPU 95%, compile, AV scan) can pass either, and no line prints (j330/j332/j492). This loader lifts those
# budgets only; tests assert output, not speed.
# -I keeps cwd off sys.path, as running the hook as a script does: a planted json.py in cwd must still not run.
NOTICE_LOADER = ('import importlib.util, sys\n'
                 'spec = importlib.util.spec_from_file_location("sinter_notice_hook", sys.argv[1])\n'
                 'hook = importlib.util.module_from_spec(spec)\n'
                 'spec.loader.exec_module(hook)\n'
                 'hook.BUDGET_SECONDS = hook.FABLE_SECONDS = 25\n'
                 'sys.exit(hook.main())\n')


def run_notice_hook(env, cwd, payload=b'{}'):
    return subprocess.run([sys.executable, '-I', '-c', NOTICE_LOADER, str(ROOT / 'hooks' / 'sinter-notice.py')],
                          input=payload, capture_output=True, env=env, cwd=cwd, timeout=60)


def test_the_notice_hook_prints_brief_and_nothing_when_clean(tmp_path):
    world = World(tmp_path)
    # The hook runs the installed copy of sinterlib: the fake Sinter folder needs the real one at install.
    shutil.copytree(ROOT / 'sinterlib', world.sinter / 'sinterlib', ignore=shutil.ignore_patterns('__pycache__'))
    installed(world)
    env = {**os.environ, 'CLAUDE_CONFIG_DIR': str(world.claude), 'USERPROFILE': str(world.home), 'HOME': str(world.home)}
    cwd = world.home / 'elsewhere'  # under home: the walk stops inside tmp
    cwd.mkdir()
    (cwd / '.git').mkdir()
    (cwd / '.sinter').mkdir()  # a git tree with a marker: no nudge
    done = run_notice_hook(env, cwd)
    assert done.returncode == 0 and done.stdout == b''
    world.live_file('skills/other/SKILL.md', 'O')
    done = run_notice_hook(env, cwd)
    assert done.stdout.decode().startswith('Sinter: 1 here but unknown to Sinter')


def test_the_notice_hook_tests_survive_a_slow_notice(tmp_path):
    # j332: a notice check slower than the hook's 1 s budget (a loaded machine: compile, AV scan) still prints its line
    # through run_notice_hook; a plain script run of the same world prints nothing (the flake's exact output).
    world = World(tmp_path)
    shutil.copytree(ROOT / 'sinterlib', world.sinter / 'sinterlib', ignore=shutil.ignore_patterns('__pycache__'))
    installed(world)
    notice = world.claude / 'sinter/notice/sinterlib/notice.py'
    notice.write_text('import time\ntime.sleep(1.5)\n' + notice.read_text(encoding='utf-8'), encoding='utf-8')
    env = {**os.environ, 'CLAUDE_CONFIG_DIR': str(world.claude), 'USERPROFILE': str(world.home), 'HOME': str(world.home)}
    cwd = world.home / 'elsewhere'
    cwd.mkdir()
    (cwd / '.git').mkdir()
    (cwd / '.sinter').mkdir()
    plain = subprocess.run([sys.executable, str(ROOT / 'hooks' / 'sinter-notice.py')], input=b'{}', capture_output=True,
                           env=env, cwd=cwd, timeout=30)
    assert (plain.returncode, plain.stdout) == (0, b'')  # over budget: the hook gives up quietly
    done = run_notice_hook(env, cwd)
    assert done.stdout.decode().startswith('Sinter: '), done.stdout + done.stderr  # the planted edit counts as here


def test_the_notice_hook_runs_nothing_from_the_sinter_folder(tmp_path):
    """Security unit 6 F3: sandboxed Bash may write <sinter>; the hook runs outside the sandbox."""
    world = World(tmp_path)
    shutil.copytree(ROOT / 'sinterlib', world.sinter / 'sinterlib', ignore=shutil.ignore_patterns('__pycache__'))
    installed(world)
    assert (world.claude / 'sinter/notice/sinterlib/notice.py').is_file()
    marker = tmp_path / 'ran.txt'
    payload = f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran')\n"
    for planted in ('sinter.py', 'sinterlib/__init__.py', 'sinterlib/notice.py', 'sinterlib/status.py', 'sinterlib/config.py',
                    'json.py', 're.py', 'hashlib.py'):
        (world.sinter / planted).write_text(payload, encoding='utf-8')
    env = {**os.environ, 'CLAUDE_CONFIG_DIR': str(world.claude), 'USERPROFILE': str(world.home), 'HOME': str(world.home)}
    done = run_notice_hook(env, world.sinter)
    assert not marker.exists()
    assert done.stdout.decode().startswith('Sinter: '), done.stdout + done.stderr  # planted files count as newer in Sinter: the check still ran


def test_the_notice_hook_prints_nothing_before_the_copy_exists(tmp_path):
    world = World(tmp_path)
    installed(world)
    env = {**os.environ, 'CLAUDE_CONFIG_DIR': str(world.claude), 'USERPROFILE': str(world.home), 'HOME': str(world.home)}
    cwd = world.home / 'elsewhere'
    cwd.mkdir()
    (cwd / '.git').mkdir()
    (cwd / '.sinter').mkdir()  # marked git tree: no nudge, and no notice before the copy exists
    done = subprocess.run([sys.executable, str(ROOT / 'hooks' / 'sinter-notice.py')], input=b'{}', capture_output=True,
                          env=env, cwd=cwd, timeout=30)
    assert done.returncode == 0 and done.stdout == b''


NUDGE = 'No Sinter project here: the new-project skill sets one up.'


def load_hook(patient=False):
    spec = importlib.util.spec_from_file_location('sinter_notice_hook', ROOT / 'hooks' / 'sinter-notice.py')
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    if patient:  # budgets lifted: a loaded machine must not turn a verdict into silence
        hook.FABLE_SECONDS = 25
    return hook


def git_tree(parent, name='proj'):
    top = parent / name
    (top / '.git').mkdir(parents=True)
    return top


def test_nudge_in_a_git_tree_without_a_marker(tmp_path):
    top = git_tree(tmp_path)
    (top / 'sub').mkdir()
    hook = load_hook()
    assert hook.project_nudge(top, tmp_path / 'home', None) == NUDGE
    assert hook.project_nudge(top / 'sub', tmp_path / 'home', None) == NUDGE


@pytest.mark.parametrize('marker', ['.claude/rules/sessions.md', '.claude/session-roles', '.sinter'])
def test_nudge_is_silent_when_the_git_top_has_a_marker(tmp_path, marker):
    top = git_tree(tmp_path)
    path = top / marker
    if marker.endswith('.md'):
        path.parent.mkdir(parents=True)
        path.write_text('x')
    else:
        path.mkdir(parents=True)
    (top / 'sub').mkdir()
    hook = load_hook()
    assert hook.project_nudge(top, tmp_path / 'home', None) is None
    assert hook.project_nudge(top / 'sub', tmp_path / 'home', None) is None


def test_nudge_in_an_empty_folder(tmp_path):
    empty = tmp_path / 'fresh'
    empty.mkdir()
    assert load_hook().project_nudge(empty, tmp_path / 'home', None) == NUDGE


def test_an_empty_folder_inside_a_marked_tree_is_silent(tmp_path):
    top = git_tree(tmp_path)
    (top / '.sinter').mkdir()
    empty = top / 'new'
    empty.mkdir()
    assert load_hook().project_nudge(empty, tmp_path / 'home', None) is None


def test_nudge_is_silent_in_home_even_when_home_is_a_git_tree_or_empty(tmp_path):
    hook = load_hook()
    home = tmp_path / 'home'
    home.mkdir()
    assert hook.project_nudge(home, home, None) is None  # empty
    (home / '.git').mkdir()
    assert hook.project_nudge(home, home, None) is None  # git tree without a marker
    (home / 'proj').mkdir()
    (home / 'proj' / 'f.txt').write_text('x')
    assert hook.project_nudge(home / 'proj', home, None) == hook.NUDGE_NO_GIT  # the walk stops at home: its .git does not count


def test_nudge_is_silent_in_the_projects_root_but_not_below_it(tmp_path):
    hook = load_hook()
    root = git_tree(tmp_path, 'dev')
    below = git_tree(root, 'proj')
    assert hook.project_nudge(root, tmp_path / 'home', root) is None
    assert hook.project_nudge(below, tmp_path / 'home', root) == NUDGE


def test_nudge_in_a_non_empty_folder_without_git_names_new_project(tmp_path):
    folder = tmp_path / 'plain'
    folder.mkdir()
    (folder / 'a.txt').write_text('x')
    line = load_hook().project_nudge(folder, tmp_path, None)  # home = tmp_path: the walk stops inside tmp
    assert line is not None and 'new project' in line and 'new-project' in line


def test_non_git_nudge_is_silent_in_home_and_the_projects_root(tmp_path):
    hook = load_hook()
    home = tmp_path / 'home'
    home.mkdir()
    (home / 'a.txt').write_text('x')
    assert hook.project_nudge(home, home, None) is None
    root = tmp_path / 'dev'
    root.mkdir()
    (root / 'a.txt').write_text('x')
    assert hook.project_nudge(root, home, root) is None


def test_no_nudge_in_a_marked_git_tree_with_files(tmp_path):
    top = git_tree(tmp_path)
    (top / '.sinter').mkdir()
    (top / 'f.txt').write_text('x')
    assert load_hook().project_nudge(top, tmp_path / 'home', None) is None


def test_nudge_walk_stops_after_32_levels(tmp_path):
    top = git_tree(tmp_path)
    folder = top
    for _ in range(32):
        folder = folder / 'a'
    folder.mkdir(parents=True)
    (folder / 'f.txt').write_text('x')
    hook = load_hook()
    assert hook.project_nudge(folder, tmp_path / 'home', None) == NUDGE  # .git 32 levels up: found
    deeper = folder / 'a'
    deeper.mkdir()
    (deeper / 'f.txt').write_text('x')
    line = hook.project_nudge(deeper, tmp_path, None)  # 33 up: no git found, folder not empty: the no-git nudge
    assert line is not None and line != NUDGE


def test_nudge_never_opens_a_file(tmp_path, monkeypatch):
    top = git_tree(tmp_path)
    hook = load_hook()

    def refuse(*args, **kwargs):
        raise AssertionError('opened a file')

    monkeypatch.setattr('builtins.open', refuse)
    monkeypatch.setattr(pathlib.Path, 'read_text', refuse)
    monkeypatch.setattr(pathlib.Path, 'read_bytes', refuse)
    assert hook.project_nudge(top, tmp_path / 'home', None) == NUDGE
    (top / '.sinter').mkdir()
    assert hook.project_nudge(top, tmp_path / 'home', None) is None


def hook_env(world):
    return {**os.environ, 'CLAUDE_CONFIG_DIR': str(world.claude), 'USERPROFILE': str(world.home), 'HOME': str(world.home)}


def run_hook(world, cwd):
    return subprocess.run([sys.executable, str(ROOT / 'hooks' / 'sinter-notice.py')], input=b'{}', capture_output=True,
                          env=hook_env(world), cwd=cwd, timeout=30)


def test_the_hook_nudges_after_the_notice_line(tmp_path, monkeypatch):
    monkeypatch.setenv('SINTER_NOTICE_SECONDS', '60')  # the 1 s budget dropped the line on a loaded machine (j664)
    world = World(tmp_path)
    shutil.copytree(ROOT / 'sinterlib', world.sinter / 'sinterlib', ignore=shutil.ignore_patterns('__pycache__'))
    installed(world)
    world.live_file('skills/other/SKILL.md', 'O')
    done = run_hook(world, git_tree(tmp_path))
    lines = done.stdout.decode().splitlines()
    assert lines[0].startswith('Sinter: 1 here but unknown to Sinter') and lines[1:] == [NUDGE]


def test_a_notice_slower_than_its_budget_is_dropped_and_the_nudge_stays(tmp_path, monkeypatch):
    monkeypatch.setenv('SINTER_NOTICE_SECONDS', '0.001')
    world = World(tmp_path)
    shutil.copytree(ROOT / 'sinterlib', world.sinter / 'sinterlib', ignore=shutil.ignore_patterns('__pycache__'))
    installed(world)
    world.live_file('skills/other/SKILL.md', 'O')
    assert run_hook(world, git_tree(tmp_path)).stdout.decode().splitlines() == [NUDGE]


def test_in_the_usage_probe_the_hook_prints_nothing(tmp_path):
    # j74: `sessions.py usage --fable` starts a headless Claude Code with SINTER_USAGE_PROBE=1; its hooks stay silent.
    world = World(tmp_path)
    installed(world)
    done = subprocess.run([sys.executable, str(ROOT / 'hooks' / 'sinter-notice.py')], input=b'{}', capture_output=True,
                          env={**hook_env(world), 'SINTER_USAGE_PROBE': '1'}, cwd=git_tree(tmp_path), timeout=30)
    assert (done.returncode, done.stdout) == (0, b'')


def test_the_hook_nudges_without_an_installed_copy(tmp_path):
    world = World(tmp_path)
    installed(world)
    assert run_hook(world, git_tree(tmp_path)).stdout.decode().splitlines() == [NUDGE]


def test_the_hook_is_silent_in_the_recorded_root_and_the_machine_lists_root(tmp_path):
    world = World(tmp_path)
    installed(world)
    record_path = world.claude / 'sinter' / 'installed.json'
    record = json.loads(record_path.read_text(encoding='utf-8'))
    del record['projects_folder']  # a record from before j104: the list's root is read live
    record_path.write_text(json.dumps(record), encoding='utf-8')
    # the machine list's root
    world.machine({'root': '{home}/work', 'python': 'python', 'skills': ['s'], 'rules': ['one']})
    work = git_tree(world.home, 'work')
    assert run_hook(world, work).stdout == b''
    assert run_hook(world, git_tree(work, 'p')).stdout.decode().splitlines() == [NUDGE]
    # the record's own root wins over the list's
    record['root'] = str(tmp_path / 'other')
    record_path.write_text(json.dumps(record), encoding='utf-8')
    assert run_hook(world, git_tree(tmp_path, 'other')).stdout == b''
    assert run_hook(world, work).stdout.decode().splitlines() == [NUDGE]
    # neither names one: the default {home}/dev
    del record['root']
    record_path.write_text(json.dumps(record), encoding='utf-8')
    world.machine({'python': 'python', 'skills': ['s'], 'rules': ['one']})
    assert run_hook(world, git_tree(world.home, 'dev')).stdout == b''


def test_the_hook_is_silent_in_home(tmp_path):
    world = World(tmp_path)
    installed(world)
    (world.home / '.git').mkdir()
    assert run_hook(world, world.home).stdout == b''


def test_the_hook_default_root_is_the_configs():
    from sinterlib import config
    assert load_hook().ROOT_DEFAULT == config.ROOT_DEFAULT


def test_a_git_file_linked_worktree_or_submodule_is_silent(tmp_path):
    top = tmp_path / 'linked'
    top.mkdir()
    (top / '.git').write_text('gitdir: elsewhere')  # never read
    (top / 'sub').mkdir()
    hook = load_hook()
    assert hook.project_nudge(top, tmp_path, None) is None
    assert hook.project_nudge(top / 'sub', tmp_path, None) is None


def test_main_prints_nothing_when_home_cannot_be_found(monkeypatch, capfdbinary):
    hook = load_hook()

    def no_home(*args, **kwargs):
        raise RuntimeError('no home')

    monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)
    monkeypatch.setattr(pathlib.Path, 'home', no_home)
    assert hook.main() == 0
    assert capfdbinary.readouterr().out == b''


def test_the_walk_uses_the_real_paths_once(tmp_path):
    real = git_tree(tmp_path, 'real')
    (real / 'sub').mkdir()
    link = tmp_path / 'link'
    try:
        link.symlink_to(real, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip('no symlinks here')
    hook = load_hook()
    assert hook.project_nudge(link / 'sub', tmp_path / 'home', None) == NUDGE
    assert hook.project_nudge(link, tmp_path / 'home', real) is None  # root through another name


def record_for(world, machine='home', **extra):
    return {'sinter': str(world.sinter), 'machine': machine, **extra}


def test_projects_root_reads_a_machine_list_and_the_local_copy(tmp_path):
    world = World(tmp_path)
    hook = load_hook()
    world.machine({'root': '{home}/work'})
    assert hook.projects_root(world.claude, world.home, record_for(world)) == world.home / 'work'
    world.live_file('sinter/machine.json', json.dumps({'root': '{claude}/mine'}))
    assert hook.projects_root(world.claude, world.home, record_for(world, 'local')) == world.claude / 'mine'
    assert hook.projects_root(world.claude, world.home, record_for(world, root='{home}/r')) == world.home / 'r'


def test_projects_root_reads_the_recorded_projects_folder_first(tmp_path):
    # j104 review M1: an old name with no list file, or a root held in the local list, reads the folder install used
    world = World(tmp_path)
    hook = load_hook()
    record = record_for(world, 'home', projects_folder='{home}/p')
    assert hook.projects_root(world.claude, world.home, record) == world.home / 'p'
    record['root'] = '{home}/r'
    assert hook.projects_root(world.claude, world.home, record) == world.home / 'r'  # --root still wins


@pytest.mark.parametrize('record', [None, [], 'text', 5, {}, {'sinter': 5}, {'machine': 'home'}])
def test_projects_root_is_none_for_a_garbage_record(tmp_path, record):
    world = World(tmp_path)
    assert load_hook().projects_root(world.claude, world.home, record) is None


def test_projects_root_refuses_a_machine_name_that_leaves_the_machines_folder(tmp_path):
    world = World(tmp_path)
    hook = load_hook()
    world.sinter_file('x.json', json.dumps({'root': '/elsewhere'}))  # sinter/machines/../x.json
    assert hook.projects_root(world.claude, world.home, record_for(world, '../x')) is None
    outside = tmp_path / 'abs.json'
    outside.write_text(json.dumps({'root': '/elsewhere'}))
    assert hook.projects_root(world.claude, world.home, record_for(world, str(tmp_path / 'abs'))) is None
    assert hook.projects_root(world.claude, world.home, record_for(world, 'home')) is not None  # a plain name works


def test_projects_root_reads_at_most_64k_of_a_machine_list(tmp_path):
    world = World(tmp_path)
    world.machine({'root': '/elsewhere', 'pad': 'a' * 70000})
    assert load_hook().projects_root(world.claude, world.home, record_for(world)) is None


def test_the_hook_nudges_with_a_garbage_install_record(tmp_path):
    world = World(tmp_path)
    world.live_file('sinter/installed.json', '{broken')
    assert run_hook(world, git_tree(world.home)).stdout.decode().splitlines() == [NUDGE]


# j116 D7: a session that starts on Fable past its share hears it once; any other session pays nothing.

def fake_sessions(world, said, marker=None):
    """A stand-in sessions.py under the claude folder: prints `said` for `fable --json`, touches `marker` when run."""
    touch = f"open({str(marker)!r}, 'w').close()\n" if marker else ''
    world.live_file('skills/sessions/sessions.py', f"import sys\n{touch}sys.stdout.write({said!r})\n")


def test_a_session_not_on_fable_never_asks_for_the_verdict(tmp_path):
    world = World(tmp_path)
    marker = tmp_path / 'ran'
    fake_sessions(world, json.dumps({'verdict': 'opus', 'reason': 'x'}), marker)
    hook = load_hook()
    for model in (None, '', 'opus', 'claude-opus-5-5', 5):
        assert hook.fable_line(world.claude, model) is None
    assert not marker.exists()


# M3: one Fable rule in all four predicates; the same rows as skills/sessions/tests/test_fable.py FABLE_ROWS.
@pytest.mark.parametrize('model, expected', [
    ('fable', True), ('Fable', True), (' FABLE ', True), ('fable[1m]', True), ('fable-5-2', True), ('Fable-5-2[1m]', True),
    ('claude-fable-5', True), ('CLAUDE-FABLE-5-2[1m]', True), ('us.anthropic.claude-fable-5-v1', True),
    ('fables', False), ('fable5', False), ('fable_x', False), ('fable.x', False), ('xfable', False), ('not-fable', False),
    ('fable[1m]x', False), ('opus', False), ('claude-opus-5-5', False), ('inherit', False), ('', False), (None, False),
    (5, False)])
def test_the_hook_fable_predicate(model, expected):
    assert load_hook().is_fable(model) is expected


@pytest.mark.parametrize('model', ['fable', 'Fable[1m]', 'claude-fable-5-2'])
def test_a_fable_session_past_its_share_is_told_to_switch(tmp_path, model):
    world = World(tmp_path)
    fake_sessions(world, json.dumps({'verdict': 'opus', 'reason': 'Fable week 85% >= share 80% (SINTER_FABLE_SHARE)'}))
    line = load_hook(patient=True).fable_line(world.claude, model)
    assert line is not None and '/model opus' in line and 'SINTER_FABLE_SHARE' in line


@pytest.mark.parametrize('said', [json.dumps({'verdict': 'fable', 'reason': 'under'}), '{broken', '', '[]'])
def test_a_fable_session_under_its_share_or_without_a_verdict_hears_nothing(tmp_path, said):
    world = World(tmp_path)
    fake_sessions(world, said)
    assert load_hook(patient=True).fable_line(world.claude, 'fable') is None


def test_no_sessions_script_means_no_fable_line(tmp_path):
    assert load_hook().fable_line(World(tmp_path).claude, 'fable') is None


def test_the_hook_reads_the_model_from_its_input_and_says_the_fable_line(tmp_path):
    world = World(tmp_path)
    fake_sessions(world, json.dumps({'verdict': 'opus', 'reason': 'Fable week 85% >= share 80% (SINTER_FABLE_SHARE)'}))
    done = run_notice_hook(hook_env(world), world.home, b'{"model": "fable"}')
    assert any('/model opus' in line for line in done.stdout.decode().splitlines())


def test_the_fable_tests_survive_a_slow_verdict(tmp_path):
    # j492: a verdict slower than the hook's 2 s (a loaded machine) prints nothing from a plain load; patient prints it.
    world = World(tmp_path)
    world.live_file('skills/sessions/sessions.py', 'import sys, time\ntime.sleep(2.6)\n'
                    'sys.stdout.write(%r)\n' % json.dumps({'verdict': 'opus', 'reason': 'Fable week 85% (SINTER_FABLE_SHARE)'}))
    assert load_hook().fable_line(world.claude, 'fable') is None
    line = load_hook(patient=True).fable_line(world.claude, 'fable')
    assert line is not None and '/model opus' in line

LATER = datetime(2026, 10, 15, 9, 31, 0)


# j172 D1: install --apply checks itself: the record from disk, the plan and lists recomputed; LAST line Check: ...

def writing(monkeypatch, change):
    """write_bytes through `change(path, data)`: returns the bytes to write, or None to skip the write."""
    from sinterlib import apply as applying
    real = applying.write_bytes

    def write(path, data):
        data = change(path, data)
        if data is not None:
            real(path, data)
    monkeypatch.setattr(applying, 'write_bytes', write)


def a_skill(world):
    world.sinter_file('skills/s/skill/SKILL.md', 'S')
    world.sinter_file('skills/s/skill/a.py', 'A')
    world.machine({'root': 'C:/Dev', 'python': 'python', 'skills': ['s'], 'rules': ['one']})


def checked(world, python_ok=True, now=NOW, *flags) -> tuple:
    code, out = world.run('install', *(flags or ('--machine', 'home')), '--apply', python_ok=python_ok, now=now)
    return code, out.splitlines()


def test_self_check_passes_on_a_clean_install(tmp_path):
    from sinterlib import config, plan
    from sinterlib import status as statusing
    world = World(tmp_path)
    installed(world)
    record = plan.load_record(world.claude)
    context = config.load(world.sinter, world.env, record.machine, record, harness=config.select_harness(None, world.env))
    assert statusing.self_check(context, True) == []
    assert statusing.self_check(context, False)[0].startswith('Python: "python" does not run Python here')


def test_a_file_edited_while_installing_fails_the_check(tmp_path, monkeypatch):
    world = World(tmp_path)
    a_skill(world)
    writing(monkeypatch, lambda path, data: b'other' if path.name == 'a.py' else data)
    code, lines = checked(world)
    assert code == 1 and lines[-1] == 'Check: FAIL'
    assert any(line.startswith('edited here, not in Sinter: skills/s/a.py  [keep it:') for line in lines)


def test_a_file_missing_after_the_install_fails_the_check(tmp_path, monkeypatch):
    world = World(tmp_path)
    a_skill(world)
    writing(monkeypatch, lambda path, data: None if path.name == 'a.py' else data)
    code, lines = checked(world)
    assert code == 1 and lines[-1] == 'Check: FAIL'
    assert 'recorded but missing here: skills/s/a.py  [sinter.py install, then --apply]' in lines


def test_an_item_still_to_write_after_the_install_fails_the_check(tmp_path, monkeypatch):
    world = World(tmp_path)
    a_skill(world)

    def sinter_moves_on(path, data):  # Sinter gains a file while the record is written
        if path.name == 'installed.json':
            world.sinter_file('skills/s/skill/b.py', 'B')
        return data
    writing(monkeypatch, sinter_moves_on)
    code, lines = checked(world)
    assert code == 1 and lines[-1] == 'Check: FAIL'
    assert 'newer in Sinter, not installed: skills/s/b.py  [sinter.py install, then --apply]' in lines


def test_python_not_running_fails_the_check(tmp_path):
    world = World(tmp_path)
    a_skill(world)
    code, lines = checked(world, python_ok=False)
    assert code == 1 and lines[-1] == 'Check: FAIL'
    assert any(line.startswith('Python: "python" does not run Python here') for line in lines)


def test_a_record_missing_on_disk_fails_the_check_though_the_apply_held_it(tmp_path, monkeypatch):
    world = World(tmp_path)
    a_skill(world)
    writing(monkeypatch, lambda path, data: None if path.name == 'installed.json' else data)
    code, lines = checked(world)
    assert code == 1 and lines[-1] == 'Check: FAIL'
    record = (world.claude / 'sinter' / 'installed.json').as_posix()
    assert f'The install record is missing: {record}.  [sinter.py install, then --apply]' in lines


def test_a_refusal_while_checking_is_a_cause_line(tmp_path, monkeypatch):
    from sinterlib import config, plan
    world = World(tmp_path)
    a_skill(world)
    real, calls = plan.build, []

    def build(ctx, record):
        calls.append(1)
        if len(calls) > 1:
            raise config.Refusal('Cannot read the lists.')
        return real(ctx, record)
    monkeypatch.setattr(plan, 'build', build)
    code, lines = checked(world)
    assert code == 1 and lines[-2:] == ['The check could not run: Cannot read the lists.', 'Check: FAIL']


def edited_while_installing(monkeypatch):
    writing(monkeypatch, lambda path, data: b'other' if path.name == 'a.py' else data)


def test_a_failed_check_names_rollback_only_when_there_is_a_record_to_go_back_to(tmp_path, monkeypatch):
    world = World(tmp_path)
    a_skill(world)
    edited_while_installing(monkeypatch)
    code, lines = checked(world)
    assert code == 1 and not any('rollback' in line for line in lines)  # a first install: rollback would refuse
    world.sinter_file('skills/s/skill/a.py', 'A2')  # edited here and in Sinter: --discard writes Sinter's, edited again
    code, lines = checked(world, True, LATER, '--machine', 'home', '--discard', 'skills/s/a.py')
    assert code == 1 and lines[-2:] == ['Undo this install: sinter.py rollback, then --apply.', 'Check: FAIL']


def test_a_python_only_failure_names_no_rollback(tmp_path):
    # j172 I2: rollback leaves "python" as it is, so it fixes nothing
    world = World(tmp_path)
    a_skill(world)
    assert checked(world)[0] == 0
    world.sinter_file('skills/s/skill/a.py', 'A2')
    code, lines = checked(world, False, LATER, '--machine', 'home')
    assert code == 1 and lines[-1] == 'Check: FAIL'
    assert not any('rollback' in line for line in lines)


THIRD = datetime(2026, 10, 15, 9, 32, 0)


def test_a_failed_check_after_an_apply_that_wrote_nothing_names_no_rollback(tmp_path, monkeypatch):
    # j172 I2: the newest folder is the apply before; rollback would undo that one
    world = World(tmp_path)
    a_skill(world)
    assert checked(world)[0] == 0
    world.sinter_file('skills/s/skill/a.py', 'A2')
    assert checked(world, True, LATER, '--machine', 'home')[0] == 0

    def sinter_moves_on(path, data):
        if path.name == 'installed.json':
            world.sinter_file('skills/s/skill/b.py', 'B')
        return data
    writing(monkeypatch, sinter_moves_on)
    code, lines = checked(world, True, THIRD, '--machine', 'home')
    assert code == 1 and 'Nothing to write; the record is up to date.' in lines
    assert 'newer in Sinter, not installed: skills/s/b.py  [sinter.py install, then --apply]' in lines
    assert lines[-1] == 'Check: FAIL' and not any('rollback' in line for line in lines)


def test_a_file_changed_on_both_sides_while_installing_fails_the_check(tmp_path, monkeypatch):
    world = World(tmp_path)
    a_skill(world)

    def both(path, data):
        if path.name == 'installed.json':
            world.sinter_file('skills/s/skill/a.py', 'A2')
        return b'other' if path.name == 'a.py' else data
    writing(monkeypatch, both)
    code, lines = checked(world)
    assert code == 1 and lines[-1] == 'Check: FAIL'
    assert any(line.startswith('changed on both sides: skills/s/a.py  [adopt overwrites') for line in lines), lines


def test_a_file_unknown_to_sinter_is_a_note_and_the_check_passes(tmp_path):
    world = World(tmp_path)
    a_skill(world)
    world.live_file('skills/mine/SKILL.md', 'M')
    code, lines = checked(world)
    assert code == 0 and lines[-2:] == ['Note: 1 here but unknown to Sinter: sinter.py status lists them.', 'Check: pass']


def test_old_project_marker_counts(tmp_path, monkeypatch):
    """A project set up under the old product name keeps its marker: no nudge for it (neutral markers)."""
    hook = load_hook()
    monkeypatch.setattr(hook, 'PROJECT_MARKER', '.newp')
    monkeypatch.setattr(hook, 'OLD_PROJECT_MARKER', '.oldp')
    top = git_tree(tmp_path)
    home = tmp_path / 'home'
    assert hook.project_nudge(top, home, None) == hook.NUDGE
    for marker in ('.oldp', '.newp'):
        (top / marker).mkdir()
        assert hook.project_nudge(top, home, None) is None, marker
        (top / marker).rmdir()
