"""Helpers the `sessions.py land` test files share (j208, landing-gate plan T2a): the guard that keeps every land call
inside the test's temp folder, and a main tree with lane worktrees to land from."""
import json
import shutil
import subprocess
import tempfile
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


COUNTED = {'flags': [{'path': '*', 'measure': 'tests', 'status': 'WARN', 'tests': 9, 'modules': 1, 'limit': 5}]}


def new_test_counter(repo, answer):
    """The installed testing.py in `repo`'s config, asked as a landing asks: prints `answer`, JSON unless text."""
    _write(Path(repo.env['CLAUDE_CONFIG_DIR']) / 'skills' / 'testing' / 'testing.py', NL.join([
        'import sys', "assert sys.argv[1] == 'shape' and sys.argv[4:] == ['--only', 'tests', '--json']",
        f'print({(answer if isinstance(answer, str) else json.dumps(answer))!r})']))


# A copied file has another creation time: git compares only size and mtime, so the copied index stays true.
COPY_CONFIG = NL.join(['[core]', 'trustctime = false', 'checkStat = minimal', ''])
_BUILT = {}  # (this worker's temp folder, name) -> (the repository built there, what its build returned)


def built_once(tmp_path, name, target, build):
    """Copies into `target` the repository `build(folder)` makes the first time a test worker asks for `name`; returns
    what build returned. Its config must hold COPY_CONFIG. A copy takes a quarter of the time git needs."""
    key = tmp_path.parent, name
    if key not in _BUILT:
        (tmp_path.parent / 'built-once').mkdir(exist_ok=True)
        # its own folder each time: what a failed build left holds read-only objects
        made = Path(tempfile.mkdtemp(prefix=name + '-', dir=tmp_path.parent / 'built-once')).resolve()
        _BUILT[key] = made, build(made)
    made, answer = _BUILT[key]
    shutil.copytree(made, target, dirs_exist_ok=True)
    for link in (target / '.git' / 'worktrees').glob('*/gitdir'):  # git keeps both links of a worktree absolute
        _replace(link, made, target.resolve())
        _replace(Path(link.read_text(encoding='utf-8').strip()), made, target.resolve())
    return answer


def committed_once(tmp_path, name, folder, add=('-A',)):
    """`folder` as a repository whose one commit `base` holds the files in it that `add` names, made once per worker
    and copied in; returns that commit."""
    def build(made):
        shutil.copytree(folder, made, dirs_exist_ok=True)
        git_ok(made, 'init', '-q')
        with open(made / '.git' / 'config', 'a', encoding='utf-8') as config:
            config.write(COPY_CONFIG)
        git_ok(made, 'add', *add)
        git_ok(made, '-c', 'user.name=Owner', '-c', 'user.email=owner@example.invalid', 'commit', '-q', '-m', 'base')
        return git_ok(made, 'rev-parse', 'HEAD')

    return built_once(tmp_path, name, folder, build)


def _replace(path, old, new):
    old, new = (folder.as_posix().encode() + b'/' for folder in (old, new))
    text = path.read_bytes()
    assert old in text, (path, text)
    with open(path, 'r+b') as file:  # not 'wb': Windows refuses that on git's hidden .git file
        file.write(text.replace(old, new))
        file.truncate()


def _nothing_more(main):
    """lane_repo's `more` of a plain lane repository."""


def lane_repo(tmp_path, monkeypatch, agents=('a1', 'a2'), more=_nothing_more):
    """A main tree on branch main with tools/ committed as `base`, an untracked plan.md (PLAN), and one lane worktree
    per agent at .claude/worktrees/agent-<id> on branch worktree-agent-<id>. No machine or user git config reaches
    it. more(main): what a test file adds to every copy (a module function: its name keys the copy), made once too."""
    empty = tmp_path / 'gitconfig'
    empty.write_text('', encoding='utf-8')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(empty))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    main = project(tmp_path, 'Main', set_up=False)
    base = built_once(tmp_path, '-'.join(['lanes', *agents, more.__name__]), main,
                      lambda folder: _build_lanes(folder, agents, more))
    monkeypatch.chdir(main)
    config = tmp_path / 'config'
    config.mkdir(exist_ok=True)
    return LaneRepo(main, {agent: _lane(main, agent) for agent in agents}, base, {'CLAUDE_CONFIG_DIR': str(config)})


def _lane(main, agent):
    return main / '.claude' / 'worktrees' / ('agent-' + agent)


def _build_lanes(main, agents, more):
    # One init instead of separate branch and config commands.
    # Use a private template so an inherited GIT_TEMPLATE_DIR cannot supply hooks.
    template = main.parent / (main.name + '-template')
    _write(template / 'HEAD', 'ref: refs/heads/main' + NL)
    _write(template / 'config', NL.join(['[user]', 'name = Lane Tester', 'email = lane.tester@example.invalid',
                                         '[commit]', 'gpgsign = false', COPY_CONFIG]))
    git_ok(main, 'init', '-q', '--template=' + str(template))
    for path in TRACKED:
        _write(main / path, 'x = 1' + NL)
    _write(main / '.claude' / 'tests.json', json.dumps({'version': 1, 'targets': []}) + NL)
    git_ok(main, 'add', '.')
    git_ok(main, 'commit', '-q', '-m', 'base')
    _write(main / 'plan.md', PLAN)
    for agent in agents:
        git_ok(main, 'worktree', 'add', '-q', str(_lane(main, agent)), '-b', 'worktree-agent-' + agent)
    more(main)
    return git_ok(main, 'rev-parse', 'HEAD')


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
