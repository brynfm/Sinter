"""Helpers the `sessions.py land` test files share (j208, landing-gate plan T2a): the guard that keeps every land call
inside the test's temp folder, and a main tree with lane worktrees to land from."""
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

import sessions
import sessions_external
import sessions_land_run
import sessions_land_state
from helpers import NOW, git, patch_all, project

NL = chr(10)
TICK = chr(96)
TRACKED = ('tools/alpha.py', 'tools/beta.py', 'tools/tests/test_alpha.py', 'tools/tests/test_beta.py')


def _code(path):
    return TICK + path + TICK


def _task(task_id, name, *paths):
    return ['### Task ' + task_id + ': ' + name, '', '**Files:**', *['- Modify: ' + _code(path) for path in paths], '']


PLAN = NL.join(['# A plan', '', 'Batch: Task 1, Task 2', '',
                *_task('1', 'alpha', 'tools/alpha.py', 'tools/tests/test_alpha.py'),
                *_task('2', 'beta', 'tools/beta.py', 'tools/tests/test_beta.py')])


def _inside(path, root):
    resolved = Path(path).resolve()
    assert resolved.is_relative_to(root), f'land call outside the test folder: {resolved}'


def land_stays_in_tmp(tmp_path, monkeypatch):
    """Every git run, record write and lock of the land modules names a folder under tmp_path, and the main tree found
    lies there too: a test never reaches the real repo. conftest's GIT_CEILING_DIRECTORIES keeps git itself from
    finding a repository above tmp_path's parent, so checking the argument suffices. The private-names list is read
    only from a project there too: a test never opens the real one. The Claude config is tmp_path/config for code that
    reads os.environ (owner_in_view, the runner lookup), no sandbox flag reaches it from the real environment, and the
    test runner found lies under tmp_path (final review F6)."""
    root = tmp_path.resolve()
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'config'))
    monkeypatch.delenv('SANDBOX_RUNTIME', raising=False)
    real_git = sessions_land_state.run_git
    real_write = sessions_land_state.write_record
    real_whole = sessions_land_state.write_whole
    real_lock = sessions_land_state.land_lock
    real_main = sessions_land_state.main_tree
    real_names = sessions_external.private_names
    real_runner = sessions_land_run.runner_path

    def run_git(folder, *args, **options):
        _inside(folder, root)
        return real_git(folder, *args, **options)

    def write_record(common, record):
        _inside(common, root)
        return real_write(common, record)

    def write_whole(path, text):  # land --branch's role record (j353 T6)
        _inside(path, root)
        return real_whole(path, text)

    def land_lock(common, command, now):
        _inside(common, root)
        return real_lock(common, command, now)

    def main_tree(cwd):
        found = real_main(cwd)
        _inside(found, root)
        return found

    def private_names(project):
        _inside(project, root)
        return real_names(project)

    def runner_path(env, here=None):
        found = real_runner(env, here)
        if found is not None:
            _inside(found, root)
        return found

    patch_all(monkeypatch, 'run_git', run_git)
    patch_all(monkeypatch, 'write_record', write_record)
    patch_all(monkeypatch, 'write_whole', write_whole)
    patch_all(monkeypatch, 'land_lock', land_lock)
    patch_all(monkeypatch, 'main_tree', main_tree)
    patch_all(monkeypatch, 'private_names', private_names)
    patch_all(monkeypatch, 'runner_path', runner_path)


@dataclass
class LaneRepo:
    main: Path
    lanes: dict[str, Path]
    base: str
    env: dict[str, str]


def git_ok(folder, *args):
    """git in `folder`, asserted to exit 0; its stdout stripped."""
    ran = git(folder, *args)
    assert ran.returncode == 0, ran.stderr
    return ran.stdout.strip()


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))


def lane_repo(tmp_path, monkeypatch, agents=('a1', 'a2')):
    """A main tree on branch main with tools/ committed as `base`, an untracked plan.md (PLAN), and one lane worktree
    per agent at .claude/worktrees/agent-<id> on branch worktree-agent-<id>. No machine or user git config reaches
    it."""
    empty = tmp_path / 'gitconfig'
    empty.write_text('', encoding='utf-8')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(empty))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    # One init instead of separate branch and config commands for every fixture.
    # Use a private template so an inherited GIT_TEMPLATE_DIR cannot supply hooks.
    template = tmp_path / 'lane-template'
    _write(template / 'HEAD', 'ref: refs/heads/main' + NL)
    _write(template / 'config', NL.join(['[user]', 'name = Lane Tester', 'email = lane.tester@example.invalid',
                                         '[commit]', 'gpgsign = false',
                                         '[core]', 'longpaths = true', '']))  # Windows: a deep temp folder passes 260 characters
    main = project(tmp_path, 'Main', set_up=False)
    git_ok(main, 'init', '-q', '--template=' + str(template))
    monkeypatch.chdir(main)
    for path in TRACKED:
        _write(main / path, 'x = 1' + NL)
    _write(main / '.claude' / 'tests.json', json.dumps({'version': 1, 'targets': []}) + NL)
    git_ok(main, 'add', '.')
    git_ok(main, 'commit', '-q', '-m', 'base')
    base = git_ok(main, 'rev-parse', 'HEAD')
    _write(main / 'plan.md', PLAN)
    lanes = {}
    for agent in agents:
        git_ok(main, 'worktree', 'add', '-q', '.claude/worktrees/agent-' + agent, '-b', 'worktree-agent-' + agent)
        lanes[agent] = main / '.claude' / 'worktrees' / ('agent-' + agent)
    config = tmp_path / 'config'
    config.mkdir(exist_ok=True)
    return LaneRepo(main, lanes, base, {'CLAUDE_CONFIG_DIR': str(config)})


def commit(folder, message='change'):
    """Commit what is staged; the new HEAD."""
    git_ok(folder, 'commit', '-q', '-m', message)
    return git_ok(folder, 'rev-parse', 'HEAD')


def edit(folder, path, text='y'):
    """Write `path` under `folder` (exact bytes) and stage it."""
    _write(Path(folder) / path, text)
    git_ok(folder, 'add', '--', path)


def land(repo, *words):
    return sessions.main(['land', *words], repo.env, NOW)


def main_state(repo):
    """What a refused land must leave as it was: HEAD, the status entries, the batch record's bytes (None: none)."""
    head = git_ok(repo.main, 'rev-parse', 'HEAD')
    status = subprocess.run(['git', '-C', str(repo.main), '--no-optional-locks', 'status', '--porcelain=v1', '-z',
                             '--untracked-files=all'], capture_output=True)
    assert status.returncode == 0, status.stderr
    record = repo.main / '.git' / sessions_land_state.STATE_FOLDER / sessions_land_state.RECORD_NAME
    return head, status.stdout, record.read_bytes() if record.exists() else None


THIS_VIEW = object()


def plant_lock(common, pid, start, command='land plan.md 1', view=THIS_VIEW):
    """A landing lock as another land run writes it. view: its pid view, by default this run's (pid_view, as the
    test may have faked it); None = a lock of the format before views, without the key."""
    path = Path(common) / sessions_land_state.STATE_FOLDER / sessions_land_state.LOCK_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {'pid': pid, 'start': start, 'command': command, 'time': NOW.isoformat(timespec='seconds')}
    if view is not None:
        data['view'] = sessions_land_state.pid_view() if view is THIS_VIEW else view
    path.write_bytes(json.dumps(data).encode('utf-8'))
    return path
