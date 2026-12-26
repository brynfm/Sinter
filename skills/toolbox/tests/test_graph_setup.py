"""graph.py setup, remove, status and the lock file. Tmp state and repositories, a stub for every child program."""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

GRAPH_DIR = Path(__file__).resolve().parents[1] / 'skill' / 'graph'
sys.path.insert(0, str(GRAPH_DIR))

import graph  # noqa: E402
import graph_fresh  # noqa: E402
import graph_ignore  # noqa: E402
import graph_install  # noqa: E402
import graph_run  # noqa: E402
import graph_setup  # noqa: E402
import lock_from_uv  # noqa: E402

NL = chr(10)
VERSION = graph_run.pinned_version()
REAL_RUN_CHILD = graph_run.run_child


def git(cwd, *args):
    subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', '-c', 'commit.gpgsign=false',
                    *args], cwd=cwd, check=True, capture_output=True)


class Children:
    """Stands in for graph_run.run_child: venv, pip and Graphify's update write what the real ones do; a venv python
    holding the text 'dead' does not start."""

    def __init__(self):
        self.calls = []
        self.fail = {}  # step -> the exception to raise, or stderr text of an exit 1
        self.during_update = lambda: None

    def __call__(self, command, state, env, timeout):
        step = ('start' if graph_install.START_CHECK[-1] in command else 'probe' if '-c' in command else
                'venv' if 'venv' in command else 'pip' if 'pip' in command else
                'update' if 'update' in command else 'lookup' if '--graph' in command else 'audit')
        self.calls.append((step, command, dict(env), timeout))
        failure = self.fail.get(step)
        if isinstance(failure, BaseException):
            raise failure
        if step == 'probe':
            return graph_run.ChildResult(0, 'cpython 3 12 4' + NL, '')
        if step == 'start' and Path(command[0]).read_text(encoding='utf-8') == 'dead':
            return graph_run.ChildResult(103, '', 'No Python')
        if step == 'venv':
            make_venv(Path(command[-1]))
        if step == 'update':
            self.during_update()
            folder = Path(command[command.index('update') + 1]) / 'graphify-out'
            folder.mkdir(exist_ok=True)
            (folder / 'graph.json').write_text('{"nodes": []}', encoding='utf-8')
        return graph_run.ChildResult(1, '', failure) if failure else graph_run.ChildResult(0, '', '')

    def steps(self):
        return [call[0] for call in self.calls]


def make_venv(folder, marker=None):
    python = graph_run.venv_python(folder)
    python.parent.mkdir(parents=True)
    python.write_text('', encoding='utf-8')
    (folder / 'pyvenv.cfg').write_text('home = x', encoding='utf-8')
    if marker:
        (folder / graph_run.INSTALL_MARKER).write_text(marker, encoding='utf-8')


def make_repo(folder):
    folder.mkdir()
    git(folder, 'init', '-q', '-b', 'main')
    (folder / 'a.py').write_text('def target():' + NL + '    pass' + NL, encoding='utf-8')
    git(folder, 'add', '.')
    git(folder, 'commit', '-q', '-m', 'one')
    return folder


@pytest.fixture
def world(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', os.devnull)
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    monkeypatch.setenv('GIT_CEILING_DIRECTORIES', str(tmp_path))
    monkeypatch.setenv(graph_run.STATE_ENV, str(tmp_path / 'state'))
    monkeypatch.setattr(graph_run, 'sleep', lambda seconds: None)
    monkeypatch.setattr(graph_install, 'LOCK_WAIT_SECONDS', 0)

    class World:
        state = tmp_path / 'state'
        children = Children()
        main = make_repo(tmp_path / 'main')
        exclude = main / '.git' / 'info' / 'exclude'
        tmp = tmp_path

        def run(self, *argv, cwd=None):
            monkeypatch.chdir(cwd or self.main)
            code = graph.main(list(argv))
            captured = capsys.readouterr()
            return code, captured.out + captured.err

        def roots(self):
            return json.loads((self.state / 'roots.json').read_text(encoding='utf-8'))['roots']

        def folders(self):
            return sorted(path.name for path in self.state.iterdir() if path.is_dir())
    w = World()
    monkeypatch.setattr(graph_run, 'run_child', w.children)
    return w


def snapshot(folder):
    """Every file and folder below, .git's own bookkeeping left out except info/exclude."""
    return {path.relative_to(folder).as_posix(): path.read_bytes() if path.is_file() else None
            for path in folder.rglob('*')
            if '.git' not in path.relative_to(folder).parts or path.name == 'exclude'}


# The lock file

def lock_entries():
    """[(name, marker or '', [(wheel file, hash)])] of the shipped graphify.lock."""
    entries, files = [], []
    lines = graph_run.LOCK_FILE.read_text(encoding='utf-8').splitlines()
    for line in lines:
        if line.startswith('#'):
            files += re.findall(r'[^\s/]+\.whl$', line)
        elif line.startswith(' '):
            entries[-1][2].append(re.fullmatch(r'    --hash=sha256:([0-9a-f]{64})( \\)?', line).group(1))
        else:
            name, marker = re.fullmatch(r'([a-z0-9-]+)==[0-9.]+(?: ; (.+))? \\', line).groups()
            entries.append((name, marker or '', [], files))
            files = []
    assert all(len(hashes) == len(names) for _name, _marker, hashes, names in entries)
    return [(name, marker, list(zip(names, hashes))) for name, marker, hashes, names in entries]


def selected(marker, minor):
    """The lock's markers compare python_full_version alone; anything else fails the test."""
    if not marker:
        return True
    operator, bound = re.fullmatch(r"python_full_version (<|>=) '3\.(\d+)'", marker).groups()
    return minor < int(bound) if operator == '<' else minor >= int(bound)


def wheel_fits(file, minor, platform):
    python, abi, target = file.removesuffix('.whl').split('-')[-3:]
    if target == 'any':
        return python in ('py3', 'py2.py3') and abi == 'none'
    limited = abi == 'abi3' and int(python.removeprefix('cp3')) <= minor
    return ((limited or python == abi == f'cp3{minor}')
            and any(re.fullmatch(platform, tag) for tag in target.split('.')))


@pytest.mark.parametrize('minor', [11, 12, 13, 14])
@pytest.mark.parametrize('platform', ['win_amd64', r'macosx_1[01]_\d+_(arm64|universal2)',
                                      r'manylinux(1|2010|2014|_2_\d+)_x86_64'])
def test_lock_holds_one_version_and_a_wheel_of_each_package_everywhere(minor, platform):
    chosen = [(name, wheels) for name, marker, wheels in lock_entries() if selected(marker, minor)]
    names = [name for name, _wheels in chosen]
    assert 'graphifyy' in names and 'networkx' in names and len(names) == len(set(names)) > 25
    assert {name for name, _marker, _wheels in lock_entries()} == set(names)
    assert [name for name, wheels in chosen
            if not any(wheel_fits(file, minor, platform) for file, _hash in wheels)] == []


def uv_lock(**changes):
    values = {'dependency': '{ name = "one", marker = "sys_platform == \'linux\'" }', 'version': '2.0',
              'registry': 'https://pypi.org/simple', **changes}
    wheel = '{ url = "https://x/%s", hash = "sha256:%s" }'
    return NL.join([
        '[[package]]', 'name = "graphifyy"', 'version = "1.0"', 'source = { editable = "." }',
        f'dependencies = [{values["dependency"]}]', '[package.optional-dependencies]', 'all = [{ name = "extra" }]',
        '[package.dev-dependencies]', 'dev = [{ name = "extra" }]',
        '[[package]]', 'name = "one"', f'version = "{values["version"]}"',
        f'source = {{ registry = "{values["registry"]}" }}', 'dependencies = [{ name = "two" }]',
        'sdist = { url = "https://x/one.tar.gz", hash = "sha256:' + 'f' * 64 + '" }',
        'wheels = [' + wheel % ('one-b.whl', 'b' * 64) + ', ' + wheel % ('one-a.whl', 'a' * 64) + ']',
        *[line for name in ('two', 'extra') for line in (
            '[[package]]', f'name = "{name}"', 'version = "1"', 'source = { registry = "https://pypi.org/simple" }',
            'wheels = [' + wheel % (name + '.whl', 'c' * 64) + ']')]])


def test_lock_generator_takes_core_dependencies_markers_and_wheel_hashes_only():
    text = lock_from_uv.lock_text(uv_lock(), '1.0', 'd' * 64)
    assert [line for line in text.splitlines() if not line.startswith('#')] == [
        'graphifyy==1.0 \\', '    --hash=sha256:' + 'd' * 64,
        "one==2.0 ; sys_platform == 'linux' \\", '    --hash=sha256:' + 'a' * 64 + ' \\',
        '    --hash=sha256:' + 'b' * 64,
        "two==1 ; sys_platform == 'linux' \\", '    --hash=sha256:' + 'c' * 64]


@pytest.mark.parametrize('changes', [
    {'version': '2.0 --index-url=https://evil.invalid'}, {'registry': 'https://evil.invalid/simple'},
    {'dependency': '{ name = "one", marker = "x\\n--pre" }'}, {'dependency': '{ name = "one", extra = ["all"] }'},
])
def test_lock_generator_refuses_what_is_not_a_plain_pinned_package(changes):
    with pytest.raises(lock_from_uv.LockError):
        lock_from_uv.lock_text(uv_lock(**changes), '1.0', 'd' * 64)


# setup

def test_setup_installs_by_hash_records_the_root_and_a_second_run_only_refreshes(world, monkeypatch):
    monkeypatch.setenv('PIP_INDEX_URL', 'https://evil.invalid')
    monkeypatch.setenv('PYTHONPATH', str(world.main))
    code, out = world.run('setup')
    assert code == 0 and f'code graph ready: {world.main}' in out and 'pip-audit' in out
    assert [step for step in world.children.steps() if step != 'audit'] == ['probe', 'venv', 'pip', 'start', 'update']
    assert world.children.calls[-1][3] == 600
    start = next(call for call in world.children.calls if call[0] == 'start')[1][-1]
    assert all(name in start for name in ('graphify', 'numpy', 'rapidfuzz', 'yaml', 'tree_sitter'))  # compiled ones
    ignored = (world.main / '.graphifyignore').read_text(encoding='utf-8').splitlines()[1:]
    assert '.graphifyignore' in out and all(line.startswith('/') for line in ignored if line.endswith('/'))
    pip = next(call for call in world.children.calls if call[0] == 'pip')
    assert pip[1][1:] == ['-I', '-m', 'pip', 'install', '--disable-pip-version-check', '--no-input', '--require-hashes',
                          '--no-deps', '--only-binary', ':all:', '-r', str(graph_run.LOCK_FILE)]
    allowed = {name.upper() for name in (*graph_run.ALLOWED_ENV, *graph_run.FORCED_ENV)}
    for _step, _command, env, _timeout in world.children.calls:
        assert {name.upper() for name in env} <= allowed
    assert world.folders() == [VERSION] and world.roots() == [str(world.main.resolve())]
    assert graph_fresh.set_up_here(world.main, world.state) and graph_fresh.read_stamp(world.main)
    assert subprocess.run(['git', 'status', '--porcelain'], cwd=world.main, capture_output=True).stdout == b''
    before, exclude = len(world.children.calls), world.exclude.read_bytes()
    code, out = world.run('setup')
    assert code == 0 and 'already set up' in out
    assert world.children.steps()[before:] == ['start', 'update']
    assert world.exclude.read_bytes() == exclude and len(world.roots()) == 1


def test_setup_and_remove_refuse_while_another_session_holds_the_lock(world):
    with graph_install.setup_lock(world.state):
        for command in ('setup', 'remove'):
            code, out = world.run(command)
            assert code == 0 and 'setup running in another session' in out
    assert world.children.calls == [] and not (world.main / 'graphify-out').exists()
    code, _out = world.run('setup')
    assert code == 0 and world.folders() == [VERSION]


@pytest.mark.parametrize('step', ['venv', 'pip', 'start'])
@pytest.mark.parametrize('outdated', [False, True])
def test_failed_install_leaves_no_new_version_and_an_outdated_one_as_it_was(world, step, outdated):
    if outdated:
        make_venv(world.state / VERSION, 'older')
    before = snapshot(world.main), snapshot(world.state) if outdated else {}
    for failure in (f'hashes differ in {world.state}', KeyboardInterrupt()):
        world.children.fail = {step: failure}
        code, out = world.run('setup')
        assert code == 1 and str(world.state) not in out
        assert isinstance(failure, BaseException) or 'hashes differ in <graphify>' in out
        after = {name: data for name, data in snapshot(world.state).items() if name != 'setup.lock'}
        assert (snapshot(world.main), after) == before


def test_outdated_install_comes_back_when_the_new_one_cannot_take_its_place(world, monkeypatch):
    make_venv(world.state / VERSION, 'older')
    move = graph_install.move

    def refuse_new(source, target):
        if source.name == f'tmp-graphify-{os.getpid()}':
            raise PermissionError('in use')
        move(source, target)
    monkeypatch.setattr(graph_install, 'move', refuse_new)
    code, _out = world.run('setup')
    assert code == 1 and world.folders() == [VERSION]
    assert (world.state / VERSION / graph_run.INSTALL_MARKER).read_text(encoding='utf-8') == 'older'


@pytest.mark.parametrize('damage', ['older lock', 'dead'])
def test_an_outdated_or_dead_install_is_built_again(world, damage):
    world.run('setup')
    install = world.state / VERSION
    if damage == 'dead':  # Windows: python.exe is a copy that outlives the Python it starts
        graph_run.venv_python(install).write_text('dead', encoding='utf-8')
    else:
        (install / graph_run.INSTALL_MARKER).write_text('older', encoding='utf-8')
    _code, out = world.run('def', 'target')
    assert ('older lock' in out) == (damage == 'older lock')
    code, _out = world.run('setup')
    assert code == 0 and world.children.steps().count('venv') == world.children.steps().count('pip') == 2
    assert graph_run.built_from_lock(install) and graph_run.venv_python(install).read_text(encoding='utf-8') == ''
    assert world.folders() == [VERSION]
    _code, out = world.run('def', 'target')
    assert 'older lock' not in out


def test_failed_first_graph_undoes_the_repository_and_keeps_the_install_and_other_roots(world):
    other = make_repo(world.tmp / 'other')
    world.run('setup', cwd=other)
    world.exclude.write_bytes(b'mine/\r\nlast')
    before = snapshot(world.main)
    for failure in ('boom', KeyboardInterrupt()):
        world.children.fail = {'update': failure}
        code, out = world.run('setup')
        assert code == 1 and 'code graph ready' not in out
        assert snapshot(world.main) == before and world.roots() == [str(other.resolve())]
        assert world.folders() == [VERSION] and (other / 'graphify-out' / 'graph.json').is_file()


def test_failed_refresh_of_a_set_up_repository_undoes_nothing(world):
    world.run('setup')
    before = snapshot(world.main)
    world.children.fail = {'update': 'boom'}
    code, out = world.run('setup')
    assert code == 1 and 'refresh failed: boom' in out
    assert snapshot(world.main) == before and len(world.roots()) == 1


def link_folder(link, target):
    if os.name == 'nt':  # a junction needs no privilege
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(target)], check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize('kind', ['foreign', 'tracked', 'linked'])
def test_setup_and_remove_leave_a_graph_folder_that_is_not_ours(world, kind):
    folder, elsewhere = world.main / 'graphify-out', world.tmp / 'elsewhere'
    (elsewhere if kind == 'linked' else folder).mkdir()
    (elsewhere if kind == 'linked' else folder).joinpath('graph.json').write_text('{"theirs": 1}', encoding='utf-8')
    if kind == 'linked':
        link_folder(folder, elsewhere)
    if kind == 'tracked':
        git(world.main, 'add', '-f', 'graphify-out')
        git(world.main, 'commit', '-q', '-m', 'planted')
    if kind != 'foreign':  # even a recorded root: the folder came later, by a pull or by hand
        world.state.mkdir()
        (world.state / 'roots.json').write_text(json.dumps({'roots': [str(world.main.resolve())]}), encoding='utf-8')
    before = snapshot(world.main)
    for command, said in (('setup', 'nothing changed'), ('remove', 'nothing removed')):
        code, out = world.run(command)
        assert code == 0 and said in out
    assert snapshot(world.main) == before and world.children.calls == []
    assert (folder / 'graph.json').read_text(encoding='utf-8') == '{"theirs": 1}'


def test_linked_worktree_and_non_git_folder_are_refused(world):
    worktree, plain = world.tmp / 'wt', world.tmp / 'plain'
    git(world.main, 'worktree', 'add', '-q', '-b', 'branch', str(worktree))
    plain.mkdir()
    for command in ('setup', 'remove'):
        code, out = world.run(command, cwd=worktree)
        assert code == 0 and 'linked worktree' in out and str(world.main) in out
        code, out = world.run(command, cwd=plain)
        assert code == 0 and 'not a git repository' in out
    assert world.children.calls == [] and not world.state.exists()


def test_damaged_record_stops_setup_and_remove_untouched(world):
    world.run('setup')
    (world.state / 'roots.json').write_text('{"roots": "x"', encoding='utf-8')
    before = snapshot(world.main), snapshot(world.state)
    for command in ('setup', 'remove'):
        code, out = world.run(command)
        assert code == 1 and 'damaged' in out
        assert (snapshot(world.main), snapshot(world.state)) == before


def test_install_programs_in_the_repository_are_never_picked(world, monkeypatch):
    tools = world.main / 'tools'
    tools.mkdir()
    for name in ('pip-audit', *(candidate[0] for candidate in graph_install.PYTHON_CANDIDATES)):
        program = tools / (name + '.exe' if os.name == 'nt' else name)
        program.write_text('x', encoding='utf-8')
        program.chmod(0o755)
    monkeypatch.setenv('PATH', os.pathsep.join([str(tools), os.environ['PATH']]))
    world.run('setup')
    assert not [call for call in world.children.calls if str(tools) in ' '.join(call[1]) + str(call[2])]


def test_prune_keeps_the_pinned_and_newest_other_and_everything_it_cannot_name(world):
    for name in ('0.1.0', '0.9.2', '0.9.10'):
        make_venv(world.state / name, 'older')
    (world.state / f'tmp-graphify-{os.getpid()}' / 'half').mkdir(parents=True)
    (world.state / 'tmp-graphify-1-old0').mkdir()
    theirs = {'3.11.9', '3.12.1', 'tmp-2024', 'tmp-graphify-x', '0.0.1', 'notes'}
    for name in ('3.11.9', '3.12.1'):  # a person's own venvs in a shared state folder
        make_venv(world.state / name)
    (world.state / 'tmp-2024').mkdir()
    (world.state / 'tmp-graphify-x').mkdir()
    (world.state / '0.0.1').mkdir()  # no venv in it
    (world.state / 'notes').mkdir()
    elsewhere = world.tmp / 'elsewhere'
    make_venv(elsewhere, 'older')
    link_folder(world.state / '0.0.2', elsewhere)
    code, _out = world.run('setup')
    assert code == 0
    assert set(world.folders()) == {VERSION, '0.9.10', '0.0.2', *theirs}
    code, _out = world.run('remove')
    assert code == 0 and set(world.folders()) == {'0.0.2', *theirs}
    assert (elsewhere / 'pyvenv.cfg').is_file() and (world.state / '3.11.9' / 'pyvenv.cfg').is_file()


def test_an_unmarked_folder_with_the_pinned_name_is_never_replaced(world):
    make_venv(world.state / VERSION)
    before = snapshot(world.state)
    code, out = world.run('setup')
    assert code == 1 and 'not an install of ours' in out and world.children.calls == []
    assert {name: data for name, data in snapshot(world.state).items() if name != 'setup.lock'} == before


@pytest.mark.skipif(os.name != 'nt', reason='only Windows refuses to rename a folder in use')
def test_old_install_in_use_is_left_whole(world):
    for name in ('0.9.1', '0.9.2'):
        make_venv(world.state / name, 'older')
    with graph_run.venv_python(world.state / '0.9.1').open('rb'):
        code, out = world.run('setup')
    assert code == 0 and '0.9.1 is in use' in out
    assert (world.state / '0.9.1' / 'pyvenv.cfg').is_file()


# remove, status

@pytest.mark.parametrize('exclude', [b'', b'mine/' + b'\r\n' + b'last', b'graphify-out/' + b'\n' + b'mine/' + b'\n'])
def test_remove_deletes_what_setup_made_and_nothing_else(world, exclude):
    world.exclude.write_bytes(exclude)
    (world.main / 'notes.txt').write_text('mine', encoding='utf-8')
    before = snapshot(world.main)
    other = make_repo(world.tmp / 'other')
    world.run('setup')
    world.run('setup', cwd=other)
    (world.state / 'lookups.jsonl').write_text('{}' + NL, encoding='utf-8')
    (world.state / 'notes').mkdir()
    code, out = world.run('remove')
    assert code == 0 and 'kept for 1 other' in out
    assert snapshot(world.main) == before
    assert world.folders() == [VERSION, 'notes'] and world.roots() == [str(other.resolve())]
    assert (other / 'graphify-out' / 'graph.json').is_file()
    code, _out = world.run('remove', cwd=other)
    assert code == 0 and world.folders() == ['notes'] and world.roots() == []
    assert (world.state / 'lookups.jsonl').is_file()
    code, out = world.run('remove')
    assert code == 0 and 'not set up here; nothing removed' in out


def test_remove_keeps_a_users_ignore_file_and_lines_added_after_ours(world):
    (world.main / '.graphifyignore').write_text('vendor/' + NL, encoding='utf-8')
    world.exclude.write_bytes(b'first')
    world.run('setup')
    with world.exclude.open('ab') as out:
        out.write(b'graphify-out/\nlater/\n')
    code, out = world.run('remove')
    assert code == 0 and '.graphifyignore left' in out
    assert (world.main / '.graphifyignore').read_text(encoding='utf-8') == 'vendor/' + NL
    assert world.exclude.read_bytes() == b'first\ngraphify-out/\nlater/\n'
    assert graph_ignore.EXCLUDE_MARKER not in world.exclude.read_bytes()


@pytest.mark.parametrize('gone', ['other', 'other/.git'])
def test_remove_deletes_the_install_when_every_other_recorded_repository_is_gone(world, gone):
    other = make_repo(world.tmp / 'other')
    world.run('setup', cwd=other)
    world.run('setup')
    recorded = str(other.resolve())
    (world.tmp / gone).rename(world.tmp / 'moved')
    code, out = world.run('remove')
    assert code == 0 and 'kept' not in out and 'deleted too' in out
    assert world.folders() == [] and world.roots() == [recorded]
    (world.tmp / 'moved').rename(world.tmp / gone)  # the drive is back
    code, _out = world.run('setup', cwd=other)
    assert code == 0 and world.folders() == [VERSION] and graph_fresh.set_up_here(other, world.state)


def test_remove_says_a_part_left_behind_is_left(world, monkeypatch):
    world.run('setup')
    delete = graph_install.delete_tree
    with monkeypatch.context() as patch:  # Windows: libraries a running Python has loaded
        patch.setattr(graph_install, 'delete_tree', lambda folder: folder.parent != world.state and delete(folder))
        code, out = world.run('remove')
    assert code == 0 and 'in use: left' in out and 'deleted too' not in out and len(world.folders()) == 1
    code, out = world.run('remove')
    assert code == 0 and 'unused Graphify install is removed' in out and world.folders() == []


def test_remove_deletes_an_install_no_repository_ever_used(world):
    world.children.fail = {'update': 'boom'}
    world.run('setup')
    assert world.folders() == [VERSION] and world.roots() == []
    code, out = world.run('remove')
    assert code == 0 and 'unused Graphify install is removed' in out and world.folders() == []


@pytest.mark.parametrize('killed_at', ['add_ignore_file', 'add_exclude_lines'])
def test_remove_cleans_up_after_a_setup_killed_between_its_writes(world, monkeypatch, killed_at):
    before = snapshot(world.main)

    def die(*_arguments):
        raise KeyboardInterrupt
    with monkeypatch.context() as patch:
        patch.setattr(graph_ignore, killed_at, die)
        patch.setattr(graph_setup, '_undo', lambda *_arguments: [])  # a kill runs no undo
        world.run('setup')
    code, _out = world.run('remove')
    assert code == 0 and snapshot(world.main) == before
    assert world.roots() == [] and world.folders() == []


@pytest.mark.parametrize('command', [['update'], ['def', 'target']])
@pytest.mark.parametrize('damaged', [False, True])
def test_graph_made_again_after_a_remove_is_deleted_only_on_a_sound_record(world, command, damaged):
    world.run('setup')
    (world.main / 'a.py').write_text('def target():' + NL + '    return 1' + NL, encoding='utf-8')

    def remove_in_another_session():
        assert graph_setup.remove(world.main, os.environ, lambda text: None) == 0
        assert not (world.main / 'graphify-out').exists()
        if damaged:
            (world.state / 'roots.json').write_text('{"roots"', encoding='utf-8')
    world.children.during_update = remove_in_another_session
    code, out = world.run(*command)
    assert code == 0 and 'no longer set up here' in out
    assert (world.main / 'graphify-out').exists() == damaged


@pytest.mark.parametrize('command', [['def', 'target'], ['update'], ['status'], ['setup'], ['remove']])
@pytest.mark.parametrize('place', ['relative', 'inside', 'inside, from a worktree'])
def test_state_folder_a_repository_can_supply_is_refused(world, monkeypatch, command, place):
    state, cwd = world.main / 'state', world.main
    make_venv(state / VERSION, graph_run.lock_digest())
    (state / 'roots.json').write_text(json.dumps({'roots': [str(world.main.resolve())]}), encoding='utf-8')
    (world.main / 'graphify-out').mkdir()
    (world.main / 'graphify-out' / 'graph.json').write_text('{}', encoding='utf-8')
    graph_fresh.write_stamp(world.main, graph_fresh.make_stamp(world.main, VERSION))
    if 'worktree' in place:
        cwd = world.tmp / 'wt'
        git(world.main, 'worktree', 'add', '-q', '-b', 'branch', str(cwd))
    monkeypatch.setenv(graph_run.STATE_ENV, 'state' if place == 'relative' else str(state))
    before = snapshot(world.main)
    code, out = world.run(*command, cwd=cwd)
    assert code == 0 and 'must be absolute and outside the repository' in out
    assert world.children.calls == [] and snapshot(world.main) == before


@pytest.mark.parametrize('spelling', ['link', 'extended'])
def test_state_folder_in_the_repository_under_another_name_is_refused(world, monkeypatch, spelling):
    (world.main / 'state').mkdir()
    if spelling == 'link':
        root = world.tmp / 'alias'
        try:
            link_folder(root, world.main)
        except (OSError, subprocess.CalledProcessError):
            pytest.skip('no links here')
    elif os.name == 'nt':
        root = Path('\\\\?\\' + str(world.main))
    else:
        pytest.skip('Windows paths only')
    monkeypatch.setenv(graph_run.STATE_ENV, str(root / 'state'))
    code, out = world.run('setup')
    assert code == 0 and 'outside the repository' in out
    assert world.children.calls == [] and list((world.main / 'state').iterdir()) == []


def test_status_counts_recent_lookups_and_marks_missing_roots(world):
    code, out = world.run('status')
    assert code == 0 and 'not installed' in out and 'this repository: not set up' in out
    assert not world.state.exists()
    world.run('setup')
    gone = str(world.tmp / 'gone')
    (world.state / 'roots.json').write_text(json.dumps({'roots': [*world.roots(), gone]}), encoding='utf-8')
    now = time.time()
    lines = [json.dumps({'time': now - 60}), json.dumps({'time': now - 8 * 86400}), 'broken', '[]', '{"time": "x"}',
             json.dumps({'time': now - 6 * 86400})]
    (world.state / 'lookups.jsonl').write_text(NL.join(lines), encoding='utf-8')
    code, out = world.run('status')
    assert code == 0 and f'Graphify {VERSION}: installed' in out and f'{gone} (folder missing)' in out
    assert 'this repository: graph 0 min old' in out and 'last 7 days: 2' in out
    assert str(world.state) not in out


@pytest.mark.skipif(os.environ.get('SINTER_SLOW_GRAPH_TEST') != '1', reason='installs from PyPI: weekly batch only')
def test_real_install_answers_a_lookup(world, monkeypatch):
    monkeypatch.setattr(graph_run, 'run_child', REAL_RUN_CHILD)
    code, out = world.run('setup')
    assert code == 0, out
    code, out = world.run('def', 'target')
    assert code == 0 and 'a.py' in out
    code, _out = world.run('remove')
    assert code == 0 and world.folders() == []


@pytest.mark.parametrize('place', ['cache', '.git/info'])
def test_nothing_is_written_behind_a_link_below_the_folders_it_names(world, place):
    # Fault: Graphify's cache, or git's exclude file, is written in a folder of the user's.
    world.run('setup')
    theirs = world.tmp / 'theirs'
    theirs.mkdir()
    (theirs / 'exclude').write_text('mine', encoding='utf-8')
    link = world.main / ('graphify-out/cache' if place == 'cache' else place)
    if link.is_dir():
        shutil.rmtree(link)
    link_folder(link, theirs)
    built = len(world.children.calls)
    code, out = world.run('update' if place == 'cache' else 'setup')
    assert (theirs / 'exclude').read_text(encoding='utf-8') == 'mine' and len(list(theirs.iterdir())) == 1
    assert len(world.children.calls) == built, (code, out)
