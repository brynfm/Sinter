"""j362 T1b (Pi sessions plan R1, R2, R5; spec D1, D5): outside_hook_core, the stdlib core the Pi and Antigravity hooks
load alone. Its copied rules equal their sources ({pi_state}: sessions_pi_state.state_dir; row id: sessions_ag.row_id).
j361: ag_hook imports the core and holds no copy of it; that test reads harness/antigravity/ag_hook.py's text (the
`sessions` target lists it as an input)."""
import ast
import hashlib
import json
import ntpath
import os
import subprocess
import sys
import textwrap
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import outside_hook_core as core
import outside_hook_cost as cost
import outside_hook_plan as plans
import sessions_ag
import sessions_base
import sessions_pi_billing
import sessions_pi_state
from sessions_base import NO_WINDOW

HERE = Path(__file__).resolve().parent
CORE_PATH = HERE.parent / 'skill' / 'outside_hook_core.py'
HOOK_PATH = HERE.parents[2] / 'harness' / 'antigravity' / 'ag_hook.py'
FIXTURE = HERE / 'golden' / 'pi-state.json'
FLAGS = NO_WINDOW if sys.platform == 'win32' else 0
UUID = '3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'
CONVERSATIONS = (
    UUID,  # Antigravity's and Pi's ids: a 36-character UUID, kept as given
    'a' * 61,  # the longest kept
    'a' * 62,  # one past: the sha256 form
    '',  # empty: the sha256 form
    ntpath.join('C:', 'Users', 'someone', '.pi', 'agent', 'sessions', 'x.jsonl'),  # path-like
    'id with spaces', 'na' + chr(0xEF) + 've', 'id_underscore', 'x/../y', '-', chr(0xD800),  # bad characters
)


def fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding='utf-8'))


def refuse_replace(monkeypatch) -> list[float]:
    """Every os.replace fails (a reader holds the file); the pauses are recorded, never slept."""
    def refuse(source, target):
        raise PermissionError(5, 'Access is denied')

    pauses: list[float] = []
    monkeypatch.setattr(os, 'replace', refuse)
    monkeypatch.setattr(time, 'sleep', pauses.append)
    return pauses


# -- {pi_state}: sessions_pi_state.state_dir, copied ----------------------------------------------------------------

STATE_CASES = {
    # case: (env given, process env, folders made, marks made, platform, expected); paths under the test's temp folder
    'sinter': ({'SINTER_PI_STATE': 'mine'}, {}, (), (), 'win32', 'mine'),
    'cide-old-prefix': ({'CIDE_PI_STATE': 'mine'}, {}, (), (), 'win32', 'mine'),
    'sinter-before-cide': ({'SINTER_PI_STATE': 'mine', 'CIDE_PI_STATE': 'other'}, {}, (), (), 'win32', 'mine'),
    'empty-value-is-unset': ({'SINTER_PI_STATE': ''}, {'SINTER_PI_STATE': 'machine'}, (), (), 'win32', 'machine'),
    'process-env': ({}, {'SINTER_PI_STATE': 'machine'}, (), (), 'win32', 'machine'),
    'process-env-cide': ({}, {'CIDE_PI_STATE': 'machine'}, (), (), 'win32', 'machine'),
    'empty': ({}, {}, (), (), 'win32', 'home/.local/state/sinter/pi'),
    'localappdata': ({'LOCALAPPDATA': 'local'}, {}, (), (), 'win32', 'local/sinter/pi'),
    'localappdata-process': ({}, {'LOCALAPPDATA': 'local'}, (), (), 'win32', 'local/sinter/pi'),
    'localappdata-not-windows': ({'LOCALAPPDATA': 'local'}, {}, (), (), 'linux', 'home/.local/state/sinter/pi'),
    'old-folder': ({'LOCALAPPDATA': 'local'}, {}, ('local/cide',), (), 'win32', 'local/cide/pi'),
    'old-folder-migrated': ({'LOCALAPPDATA': 'local'}, {}, ('local/cide', 'local/sinter'), ('local/sinter/.migrated',),
                            'win32', 'local/sinter/pi'),
    'old-folder-installed': ({'LOCALAPPDATA': 'local'}, {}, ('local/cide', 'local/sinter'),
                             ('local/sinter/installed.json',), 'win32', 'local/sinter/pi'),
    'old-home-folder': ({}, {}, ('home/.local/state/cide',), (), 'linux', 'home/.local/state/cide/pi'),
}


@pytest.mark.parametrize('case', STATE_CASES)
def test_pi_state_dir_matches_sessions_pi_state(case, tmp_path, monkeypatch, capsys):
    given, process, folders, marks, platform, expected = STATE_CASES[case]
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))  # Path.home() on every platform
    monkeypatch.setenv('USERPROFILE', str(home))
    for name in ('SINTER_PI_STATE', 'CIDE_PI_STATE', 'LOCALAPPDATA'):
        monkeypatch.delenv(name, raising=False)
    for name, value in process.items():
        monkeypatch.setenv(name, str(tmp_path / value))
    for folder in folders:
        (tmp_path / folder).mkdir(parents=True)
    for mark in marks:
        (tmp_path / mark).write_text('', encoding='utf-8')
    env = {name: (str(tmp_path / value) if value else '') for name, value in given.items()}
    found = core.pi_state_dir(env, platform)
    assert found == sessions_pi_state.state_dir(env, platform)
    assert found == tmp_path / expected
    capsys.readouterr()  # the old-prefix note, once per module


# -- Pi's agent folder (plan R2) --------------------------------------------------------------------------------------

def test_pi_agent_dir(tmp_path, monkeypatch):
    windows, other = tmp_path / 'win-home', tmp_path / 'posix-home'
    both = {'USERPROFILE': str(windows), 'HOME': str(other)}
    given = tmp_path / 'agent'
    assert core.pi_agent_dir({**both, 'PI_CODING_AGENT_DIR': str(given)}, 'win32') == given
    assert core.pi_agent_dir({**both, 'PI_CODING_AGENT_DIR': ''}, 'win32') == windows / '.pi' / 'agent'
    assert core.pi_agent_dir(both, 'win32') == windows / '.pi' / 'agent'
    assert core.pi_agent_dir(both, 'linux') == other / '.pi' / 'agent'
    assert core.pi_agent_dir({'HOME': str(other)}, 'win32') == other / '.pi' / 'agent'
    assert core.pi_agent_dir({'USERPROFILE': str(windows)}, 'linux') == windows / '.pi' / 'agent'
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('USERPROFILE', str(tmp_path))
    assert core.pi_agent_dir({}) == Path.home() / '.pi' / 'agent'
    # Pi's getAgentDir expands a leading ~ (and ~ plus a backslash on Windows) and a shell drive path on Windows
    assert core.pi_agent_dir({**both, 'PI_CODING_AGENT_DIR': '~'}, 'linux') == other
    assert core.pi_agent_dir({**both, 'PI_CODING_AGENT_DIR': '~/pi-agent'}, 'linux') == other / 'pi-agent'
    assert core.pi_agent_dir({**both, 'PI_CODING_AGENT_DIR': '~' + ntpath.sep + 'pi'}, 'win32') == windows / 'pi'
    assert core.pi_agent_dir({**both, 'PI_CODING_AGENT_DIR': '~' + ntpath.sep + 'pi'}, 'linux', tmp_path) == \
        tmp_path / ('~' + ntpath.sep + 'pi')  # not Pi's ~ form there: a relative name
    assert core.pi_agent_dir({'PI_CODING_AGENT_DIR': '/c/Users/someone/pi'}, 'win32') == \
        Path('C:' + ntpath.sep + ntpath.sep.join(('Users', 'someone', 'pi')))
    assert core.pi_agent_dir({'PI_CODING_AGENT_DIR': '/mnt/d/pi'}, 'win32') == Path('D:' + ntpath.sep + 'pi')
    assert core.pi_agent_dir({'PI_CODING_AGENT_DIR': '/cygdrive/e'}, 'win32') == Path('E:' + ntpath.sep)
    assert core.pi_agent_dir({'PI_CODING_AGENT_DIR': '/c/Users/someone/pi'}, 'linux') == Path('/c/Users/someone/pi')
    assert core.pi_agent_dir({'PI_CODING_AGENT_DIR': '//server/share'}, 'win32') == Path('//server/share')


def test_pi_agent_dir_file_url_and_relative_values(tmp_path):
    """T1b-M3: a file:// value is Pi's fileURLToPath form; a relative one Pi reads against its own working folder: joined
    to the caller's `cwd`, refused (ValueError) without one, never read against this process's folder."""
    sep = ntpath.sep

    def agent(value, platform, cwd=None):
        return core.pi_agent_dir({'PI_CODING_AGENT_DIR': value}, platform, cwd)

    assert agent('file:///C:/Users/someone/pi', 'win32') == Path('C:' + sep + sep.join(('Users', 'someone', 'pi')))
    assert agent('FILE:///d:/a%20b/pi', 'win32') == Path('d:' + sep + 'a b' + sep + 'pi')
    assert agent('file://server/share/pi', 'win32') == Path(sep * 2 + sep.join(('server', 'share', 'pi')))
    assert agent('file:///home/someone/pi', 'linux') == Path('/home/someone/pi')
    assert agent('file://localhost/home/x', 'linux') == Path('/home/x')
    for bad, platform in (('file://server/x', 'linux'), ('file:///a%2fb', 'linux'), ('file:///C:/a%2Fb', 'win32'),
                          ('file:///C:/a%5cb', 'win32'), ('file:///no-drive', 'win32'), ('file:', 'linux')):
        with pytest.raises(ValueError):
            agent(bad, platform)
    assert agent('pi-agent', 'linux', tmp_path) == tmp_path / 'pi-agent'
    assert agent('pi-agent', 'win32', tmp_path) == tmp_path / 'pi-agent'
    for platform in ('linux', 'win32'):
        with pytest.raises(ValueError):
            agent('pi-agent', platform)
    assert agent('/opt/pi', 'linux') == Path('/opt/pi')  # absolute: `cwd` unused
    # the shell-drive rule takes ASCII letters only, as Pi's JS /i does: U+017F and U+212A stay as given
    for letter in (chr(0x17F), chr(0x212A)):
        assert core._windows_shell_path('/' + letter + '/x') == '/' + letter + '/x'


# -- row id: sessions_ag.row_id, copied and given a prefix -----------------------------------------------------------

def test_row_id_matches_sessions_ag_rule():
    for conversation in CONVERSATIONS:
        assert core.row_id(conversation, core.AG_PREFIX) == sessions_ag.row_id(conversation), repr(conversation)
    assert core.AG_PREFIX == sessions_base.AG_PREFIX
    # T4a-M1: sessions_ag.row_id calls this rule, so the loop above compares it with itself; literals pin the values
    assert core.row_id(UUID, core.AG_PREFIX) == 'ag-' + UUID
    assert core.row_id('', core.AG_PREFIX) == 'ag-' + hashlib.sha256(b'').hexdigest()[:61]
    assert core.row_id(UUID, core.PI_PREFIX) == 'pi-' + UUID
    long = 'b' * 62
    assert core.row_id(long, core.PI_PREFIX) == 'pi-' + hashlib.sha256(long.encode('utf-8')).hexdigest()[:61]
    for conversation in CONVERSATIONS:
        for prefix in core.ROW_PREFIXES:
            row = core.row_id(conversation, prefix)
            assert sessions_base.SESSION_ID.fullmatch(row) and core.ROW_ID.fullmatch(row), row
    with pytest.raises(ValueError):
        core.row_id(UUID, 'claude-')


def test_state_file_names_only_a_row_id(tmp_path):
    """<pi state>/sessions/<row id>.json (spec D1); a name that is not a row id never becomes a path."""
    row = core.row_id(UUID, core.PI_PREFIX)
    assert core.state_file(tmp_path, row) == tmp_path / 'sessions' / f'{row}.json'
    assert core.lock_file(core.state_file(tmp_path, row)) == tmp_path / 'sessions' / f'{row}.json.lock'
    for bad in ('../x', 'pi-' + 'a' * 62, 'claude-1', 'pi-a/b', 'pi-', UUID):
        with pytest.raises(ValueError):
            core.state_file(tmp_path, bad)


# -- the lock and the atomic write ----------------------------------------------------------------------------------

HOLD = textwrap.dedent('''
    import sys
    from pathlib import Path
    sys.path.insert(0, sys.argv[1])
    import outside_hook_core
    lock = Path(sys.argv[2])
    print(outside_hook_core.lock(lock), flush=True)
    sys.stdin.read()
    outside_hook_core.unlock(lock)
''')


def test_lock_and_atomic_write(tmp_path, monkeypatch):
    state = core.state_file(tmp_path / 'pi-state', core.row_id(UUID, core.PI_PREFIX))
    lock = core.lock_file(state)
    assert core.lock(lock) and lock.is_file()  # the folders are made
    assert not core.lock(lock)  # held: refused within LOCK_WAIT_S
    old = time.time() - core.LOCK_STALE_S - 5
    os.utime(lock, (old, old))
    assert core.lock(lock)  # a killed hook's lock: taken over
    core.unlock(lock)
    core.unlock(lock)  # gone already: no error
    assert not lock.exists()
    with core.locked(lock):
        assert lock.is_file()
    assert not lock.exists()
    # another process holds it: refused until it lets go
    child = subprocess.Popen([sys.executable, '-I', '-c', HOLD, str(CORE_PATH.parent), str(lock)],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             creationflags=FLAGS)
    try:
        assert child.stdout.readline().strip() == 'True'
        assert not core.lock(lock)
    finally:
        try:
            out, err = child.communicate('', timeout=60)
        except subprocess.TimeoutExpired:  # T1b-M4: never left running
            child.kill()
            out, err = child.communicate()
    assert child.returncode == 0, err
    assert core.lock(lock)
    core.unlock(lock)
    # the write: whole file or nothing, no temp file left
    data = fixture()
    assert core.write_atomic(state, data)
    assert json.loads(state.read_text(encoding='utf-8')) == data
    changed = {**data, core.KEY_BUSY: False}
    assert core.write_atomic(state, changed)
    assert json.loads(state.read_text(encoding='utf-8')) == changed
    assert sorted(path.name for path in state.parent.iterdir()) == [state.name]
    pauses = refuse_replace(monkeypatch)
    assert not core.write_atomic(state, data)
    assert pauses == [core.REPLACE_PAUSE_S] * (core.REPLACE_TRIES - 1)
    assert json.loads(state.read_text(encoding='utf-8')) == changed  # the old file stands
    assert sorted(path.name for path in state.parent.iterdir()) == [state.name]
    assert not core.write_atomic(tmp_path / 'missing' / 'x.json', data)  # no folder: False, nothing raised


def test_lock_refused_when_its_folder_cannot_be_made(tmp_path):
    blocker = tmp_path / 'file'
    blocker.write_text('', encoding='utf-8')
    assert not core.lock(blocker / 'sessions' / 'x.json.lock')


def test_locked_names_a_folder_failure_apart_from_busy(tmp_path):
    """No lock folder is no contender: its own error, the cause named; still a LockBusy for callers catching that."""
    blocker = tmp_path / 'file'
    blocker.write_text('', encoding='utf-8')
    ran = []
    with pytest.raises(core.LockUnavailable) as raised:
        with core.locked(blocker / 'sessions' / 'x.json.lock', 0.05):
            ran.append(True)
    assert ran == [] and 'lock folder not made' in str(raised.value)
    assert issubclass(core.LockUnavailable, core.LockBusy)


def test_locked_never_runs_its_body_without_the_lock(tmp_path):
    """T1b-M2: a lock another holder has -> LockBusy before the body; the holder's lock stays."""
    lock = tmp_path / 'x.json.lock'
    lock.write_text('', encoding='utf-8')  # another holder's
    ran = []
    with pytest.raises(core.LockBusy):
        with core.locked(lock, 0.05):
            ran.append(True)
    assert ran == [] and lock.is_file()
    assert issubclass(core.LockBusy, OSError)  # a caller that refuses on OSError refuses on it too


def test_locked_removes_its_lock_when_the_body_raises(tmp_path):
    """T1b-M4: an exception in the body still lets the lock go."""
    lock = tmp_path / 'x.json.lock'
    with pytest.raises(RuntimeError):
        with core.locked(lock):
            assert lock.is_file()
            raise RuntimeError('boom')
    assert not lock.exists()


def test_a_stale_lock_that_cannot_be_removed_is_refused(tmp_path):
    """T1b-M4: a stale lock unlink cannot remove (here a folder) -> refused within the wait; no breaker left over."""
    folder = tmp_path / 'locks'
    folder.mkdir()
    lock = folder / 'x.json.lock'
    lock.mkdir()
    old = time.time() - core.LOCK_STALE_S - 5
    os.utime(lock, (old, old))
    assert core.lock(lock, 0.05) is False
    assert sorted(path.name for path in folder.iterdir()) == [lock.name]


def test_only_one_hook_breaks_a_stale_lock(tmp_path, monkeypatch):
    """T1b-M1: hook B finds a killed holder's lock stale; before B acts, hook A breaks it and takes it. B must not break
    A's fresh lock: A holds it, B is refused."""
    folder = tmp_path / 'locks'
    folder.mkdir()
    lock = folder / 'x.json.lock'
    lock.write_text('', encoding='utf-8')
    old = time.time() - core.LOCK_STALE_S - 5
    os.utime(lock, (old, old))
    real_stale, started, first = core._stale, [], []

    def stale_then_a_takes_it(path):
        found = real_stale(path)
        if found and path == lock and not started:
            started.append(True)
            first.append(core.lock(lock))  # hook A, inside B's window
        return found

    monkeypatch.setattr(core, '_stale', stale_then_a_takes_it)
    assert core.lock(lock, 0.1) is False  # hook B
    assert first == [True] and lock.is_file()
    assert sorted(path.name for path in folder.iterdir()) == [lock.name]


def test_each_write_uses_its_own_temp_file(tmp_path, monkeypatch):
    """T1b-M1: a temp name per write, in the target's folder (two writers never share one)."""
    sources, real_replace = [], os.replace

    def spy(source, target):
        sources.append(Path(source))
        real_replace(source, target)

    monkeypatch.setattr(os, 'replace', spy)
    state = tmp_path / 'states' / 'x.json'
    state.parent.mkdir()
    assert core.write_atomic(state, {'a': 1}) and core.write_atomic(state, {'a': 2})
    assert len(set(sources)) == 2 and all(source.parent == state.parent for source in sources)
    assert sorted(path.name for path in state.parent.iterdir()) == [state.name]


def test_a_failed_temp_write_leaves_no_temp_file(tmp_path, monkeypatch):
    """T1b-M4: the temp write fails -> False, the old file stands, no temp file left."""
    state = tmp_path / 'states' / 'x.json'
    state.parent.mkdir()
    assert core.write_atomic(state, {'a': 1})
    before = state.read_bytes()
    monkeypatch.setattr(core.json, 'dumps', lambda *args, **kwargs: 'x' * 4096 + chr(0xD800))  # unencodable
    assert core.write_atomic(state, {'a': 2}) is False
    assert state.read_bytes() == before
    assert sorted(path.name for path in state.parent.iterdir()) == [state.name]


def test_write_atomic_takes_any_mapping(tmp_path):
    """T1b-M6: a read-only mapping writes as the dict would."""
    from types import MappingProxyType
    mine, theirs = tmp_path / 'proxy.json', tmp_path / 'dict.json'
    assert core.write_atomic(mine, MappingProxyType({'a': 1})) and core.write_atomic(theirs, {'a': 1})
    assert mine.read_bytes() == theirs.read_bytes()


# -- the state file's keys --------------------------------------------------------------------------------------------

def test_state_fixture_round_trip(tmp_path):
    """golden/pi-state.json holds one full state file, every key in STATE_KEYS order; the core writes it back whole."""
    data = fixture()
    assert tuple(data) == core.STATE_KEYS
    assert len(set(core.STATE_KEYS)) == len(core.STATE_KEYS) == 16
    owner = data[core.KEY_SELECTION_OWNER]
    assert owner == {'mark': data[core.KEY_EXTENSION_MARK], 'generation': 'ef' * 16}
    assert all(kind in ('plan', 'key', 'unknown') for each in data[core.KEY_BILLING].values() for _, kind in each)
    assert set(data[core.KEY_BOUND]) == {core.BOUND_NAME, core.BOUND_TREE}
    assert all(set(each) == {core.PROCESS_PID, core.PROCESS_START, core.PROCESS_VIEW}
               for each in data[core.KEY_PROCESSES])
    assert set(data[core.KEY_WAKES]) == {core.WAKES_DATE, core.WAKES_COUNT}
    assert set(data[core.KEY_COST]) == {core.COST_OFFSET, core.COST_BY_DAY, core.COST_BY_MONTH_PROVIDER,
                                        core.COST_PLAN_BY_PROVIDER, core.COST_HELD, core.COST_HELD_CALL_AT}
    written = datetime.strptime(data[core.KEY_SEEN_AT], core.STAMP_FORMAT).replace(tzinfo=timezone.utc)
    assert cost.cost_update(data[core.KEY_COST], tmp_path / 'missing.jsonl', now=written) == data[core.KEY_COST]
    for key in (core.KEY_SEEN_AT, core.KEY_ENDED_AT, core.KEY_EXTENSION_SEEN_AT):
        datetime.strptime(data[key], core.STAMP_FORMAT)
    assert core.STAMP_FORMAT == sessions_base.STAMP_FORMAT
    assert core.ROW_ID.fullmatch(data[core.KEY_SUCCESSOR])
    state = core.state_file(tmp_path, core.row_id(UUID, core.PI_PREFIX))
    state.parent.mkdir(parents=True)
    assert core.write_atomic(state, data)
    assert json.loads(state.read_text(encoding='utf-8')) == data
    assert state.read_text(encoding='utf-8') == FIXTURE.read_text(encoding='utf-8')  # the fixture is the core's form


# -- ag_hook holds no copy of the core (j361: it imports it; the copies and their parity test are gone) ---------------

def test_kept_keys_keeps_pending_then_newest():
    """The notify keys both hooks keep (the cases the retired ag_hook parity test ran): duplicates once, every pending
    key, then the newest of the rest up to NOTIFIED_MAX."""
    many = [f'job:{number}' for number in range(core.NOTIFIED_MAX + 50)]
    assert core.kept_keys([], set()) == []
    assert core.kept_keys(['a', 'b', 'a'], {'a'}) == ['a', 'b']
    assert core.kept_keys(many, set()) == many[50:]
    assert core.kept_keys(many, set(many[:10])) == many[:10] + many[60:]
    assert core.kept_keys(many + many[:5], set(many[-3:])) == many[50:]


def test_ag_hook_holds_no_copy_of_the_core():
    """Every top-level name ag_hook defines that the core defines too is a one-line delegate to the core's (`return
    core.<name>(...)`); none of its retired copies is back; it imports the core."""
    hook = ast.parse(HOOK_PATH.read_text(encoding='utf-8'))
    core_tree = ast.parse(CORE_PATH.read_text(encoding='utf-8'))

    def defined(tree):
        names = {}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                names[node.name] = node
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                for target in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                    if isinstance(target, ast.Name):
                        names[target.id] = node
        return names

    mine, theirs = defined(hook), defined(core_tree)
    for name in sorted(set(mine) & set(theirs)):
        node = mine[name]
        body = node.body if isinstance(node, ast.FunctionDef) else []
        can_document = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))  # an Assign has no docstring
        documented = can_document and ast.get_docstring(node) is not None
        delegate = (len(body) == 1 + documented and isinstance(body[-1], ast.Return)
                    and isinstance(body[-1].value, ast.Call) and isinstance(body[-1].value.func, ast.Attribute)
                    and isinstance(body[-1].value.func.value, ast.Name) and body[-1].value.func.value.id == 'core'
                    and body[-1].value.func.attr == name)
        assert delegate, f'ag_hook defines {name}, which the core holds: import it instead'
    retired = ('_snapshot', '_binding_in', '_pending_in', '_coordinator_data', '_grant_of', '_parse_stamp', '_paused',
               '_kept', '_write_state', '_lock', '_stale', '_removed', 'Unreadable', 'Binding', 'binding')
    assert not set(retired) & set(mine), sorted(set(retired) & set(mine))
    imports = {alias.name for node in ast.walk(hook) if isinstance(node, ast.Import) for alias in node.names}
    assert 'outside_hook_core' in imports


# -- the core stands alone (the Pi hook loads it with `python -I`) ---------------------------------------------------

def test_core_stands_alone(tmp_path):
    """Imports only the standard library, never a sessions module; runs from a folder holding nothing else."""
    tree = ast.parse(CORE_PATH.read_text(encoding='utf-8'))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split('.')[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, 'relative import'
            imported.add(node.module.split('.')[0])
    assert imported <= set(sys.stdlib_module_names) | {'__future__'}, imported
    alone = tmp_path / 'alone'
    alone.mkdir()
    (alone / CORE_PATH.name).write_bytes(CORE_PATH.read_bytes())
    script = textwrap.dedent('''
        import sys
        from pathlib import Path
        sys.path.insert(0, sys.argv[1])
        import outside_hook_core as core
        state = core.state_file(core.pi_state_dir({'SINTER_PI_STATE': sys.argv[2]}), core.row_id('x', core.PI_PREFIX))
        with core.locked(core.lock_file(state)):
            print(core.lock_file(state).is_file(), core.write_atomic(state, {core.KEY_BUSY: True}), flush=True)
        print(sorted(name for name in sys.modules if name.startswith('sessions')))
    ''')
    ran = subprocess.run([sys.executable, '-I', '-c', script, str(alone), str(tmp_path / 'state')],
                         capture_output=True, text=True, timeout=60, creationflags=FLAGS)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.split('\n')[:2] == ['True True', '[]']


def test_cost_parser_stands_with_core_only(tmp_path):
    """T9-a split: outside_hook_cost imports the standard library and outside_hook_core only; with just those two in a
    folder, under `python -I`, it parses a session file and loads no sessions module."""
    cost_path = CORE_PATH.with_name('outside_hook_cost.py')
    imported = set()
    for node in ast.walk(ast.parse(cost_path.read_text(encoding='utf-8'))):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split('.')[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, 'relative import'
            imported.add(node.module.split('.')[0])
    assert imported <= set(sys.stdlib_module_names) | {'__future__', 'outside_hook_core'}, imported
    alone = tmp_path / 'alone'
    alone.mkdir()
    for source in (CORE_PATH, cost_path):
        (alone / source.name).write_bytes(source.read_bytes())
    session = tmp_path / 'session.jsonl'
    entry = {'type': 'message', 'timestamp': '2026-12-01T10:00:00.000Z',
             'message': {'role': 'assistant', 'provider': 'anthropic', 'model': 'm', 'usage': {'cost': {'total': 0.5}}}}
    session.write_text(json.dumps({'type': 'session', 'timestamp': '2026-12-01T09:00:00.000Z'}) + '\n'
                       + json.dumps(entry) + '\n', encoding='utf-8')
    script = textwrap.dedent('''
        import sys
        from datetime import timezone
        sys.path.insert(0, sys.argv[1])
        import outside_hook_cost as cost
        print(cost.cost_update(None, sys.argv[2], zone=timezone.utc)['byDay'])
        print(sorted(name for name in sys.modules if name.startswith('sessions')))
    ''')
    ran = subprocess.run([sys.executable, '-I', '-c', script, str(alone), str(session)],
                         capture_output=True, text=True, timeout=60, creationflags=FLAGS)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.split('\n')[:2] == ["{'2026-12-01': 0.5}", '[]']


def test_plan_gates_stand_with_core_and_cost_only():
    """F-M5 split: outside_hook_plan imports the standard library, outside_hook_core and outside_hook_cost only (the
    hook loads all three from its own folder), and cost never imports it back (no cycle)."""
    def imports(path):
        found = set()
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.Import):
                found |= {alias.name.split('.')[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0, 'relative import'
                found.add(node.module.split('.')[0])
        return found

    allowed = set(sys.stdlib_module_names) | {'__future__', 'outside_hook_core', 'outside_hook_cost'}
    assert imports(CORE_PATH.with_name('outside_hook_plan.py')) <= allowed
    assert 'outside_hook_plan' not in imports(CORE_PATH.with_name('outside_hook_cost.py'))


# -- j484 D5: a session entry's billing from the row's probe history ------------------------------------------------

BRACKET_AT = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


def probes(*items: tuple[int, str]) -> list[list[str]]:
    """A billing history as `pi session billing` writes it: [stamp, kind], `seconds` after BRACKET_AT."""
    return [[(BRACKET_AT + timedelta(seconds=seconds)).isoformat(timespec='milliseconds'), kind]
            for seconds, kind in items]


def test_plan_out_store(tmp_path):
    now = BRACKET_AT
    later = now + timedelta(seconds=90, microseconds=123456)
    assert plans.plan_out(tmp_path, 'openai', now) is None
    assert plans.mark_plan_out(tmp_path, 'openai', later.astimezone(timezone(timedelta(hours=2))), now)
    assert plans.mark_plan_out(tmp_path, 'openai-codex', None, now)
    expected = {'since': '2026-12-01T10:00:00Z', 'until': '2026-12-01T10:01:30.123456Z'}
    assert plans.plan_out(tmp_path, 'openai', later - timedelta(microseconds=1)) == expected
    assert plans.plan_out(tmp_path, 'openai', later) is None
    assert plans.plan_out(tmp_path, 'openai-codex', later + timedelta(days=100)) == {**expected, 'until': None}
    assert plans.clear_plan_out(tmp_path, 'openai-codex')
    assert plans.plan_out(tmp_path, 'openai-codex', now) is None
    assert plans.plan_out(tmp_path, 'openai', now) == expected
    assert plans.clear_plan_out(tmp_path, 'openai-codex')  # safe to retry


def test_plan_out_stale_and_unsupported_writes_do_not_replace_mark(tmp_path):
    now = BRACKET_AT
    assert plans.mark_plan_out(tmp_path, 'openai', None, now)
    path = tmp_path / core.PLAN_STATE_FILE
    before = path.read_bytes()
    assert not plans.mark_plan_out(tmp_path, 'anthropic', None, now)
    assert not plans.clear_plan_out(tmp_path, 'anthropic')
    assert not plans.mark_plan_out(tmp_path, 'openai', now, now)
    assert not plans.mark_plan_out(tmp_path, 'openai', now + timedelta(hours=1), now - timedelta(seconds=3))
    assert path.read_bytes() == before


@pytest.mark.parametrize('first,second', [(None, 20), (80, 20), (20, 80), (20, None)])
def test_plan_out_equal_timestamps_keep_stricter_reset(tmp_path, first, second):
    def reset(seconds):
        return None if seconds is None else BRACKET_AT + timedelta(seconds=seconds)

    assert plans.mark_plan_out(tmp_path, 'openai', reset(first), BRACKET_AT)
    plans.mark_plan_out(tmp_path, 'openai', reset(second), BRACKET_AT)
    mark = plans.plan_out(tmp_path, 'openai', BRACKET_AT + timedelta(seconds=50))
    assert mark and mark['until'] == (None if None in (first, second) else '2026-12-01T10:01:20Z')


def test_plan_out_lock_busy(tmp_path, monkeypatch):
    """F-M7: lock held -> the user's clear raises LockBusy (its verb says so); a mark answers False (not recorded), so a
    hook detector keeps the rest of its event answer. Nothing written."""
    assert plans.mark_plan_out(tmp_path, 'openai', None, BRACKET_AT)
    path = tmp_path / core.PLAN_STATE_FILE
    before = path.read_bytes()
    monkeypatch.setattr(core, 'LOCK_WAIT_S', 0)
    with core.locked(core.lock_file(path)):
        with pytest.raises(core.LockBusy):
            plans.clear_plan_out(tmp_path, 'openai')
        assert plans.mark_plan_out(tmp_path, 'openai-codex', None, BRACKET_AT) is False
        assert plans.plan_out(tmp_path, 'openai', BRACKET_AT)
    assert path.read_bytes() == before


def test_plan_out_failed_replace_and_interrupted_clear(tmp_path, monkeypatch):
    assert plans.mark_plan_out(tmp_path, 'openai', None, BRACKET_AT)
    path = tmp_path / core.PLAN_STATE_FILE
    lock = core.lock_file(path)
    before = path.read_bytes()

    def blocked(source, dest):
        assert dest == path and lock.exists() and path.read_bytes() == before
        raise OSError('interrupted replace')

    def interrupted(*args):
        assert lock.exists()
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(core.os, 'replace', blocked)
        patch.setattr(core, 'REPLACE_TRIES', 1)
        assert not plans.clear_plan_out(tmp_path, 'openai')
        assert not plans.mark_plan_out(tmp_path, 'openai-codex', None, BRACKET_AT)
        assert not list(tmp_path.glob('*.tmp'))
        patch.setattr(core, 'write_atomic', interrupted)
        with pytest.raises(KeyboardInterrupt):
            plans.clear_plan_out(tmp_path, 'openai')
    assert not lock.exists() and path.read_bytes() == before


def test_plan_out_concurrent_clear_and_mark(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    assert plans.mark_plan_out(tmp_path, 'openai', None, BRACKET_AT)
    original = core.write_atomic
    clearing, attempted = Event(), Event()
    real_lock = core.lock

    def watched_lock(path, wait=None):
        if clearing.is_set():
            attempted.set()
        return real_lock(path, wait=3)

    def paused_clear(path, data):
        if not clearing.is_set():
            clearing.set()
            assert attempted.wait(3)
        return original(path, data)

    monkeypatch.setattr(core, 'lock', watched_lock)
    monkeypatch.setattr(core, 'write_atomic', paused_clear)
    with ThreadPoolExecutor(max_workers=2) as pool:
        clear = pool.submit(plans.clear_plan_out, tmp_path, 'openai')
        assert clearing.wait(3)
        mark = pool.submit(plans.mark_plan_out, tmp_path, 'openai-codex', None, BRACKET_AT)
        assert clear.result(timeout=5) and mark.result(timeout=5)
    assert plans.plan_out(tmp_path, 'openai', BRACKET_AT) is None
    assert plans.plan_out(tmp_path, 'openai-codex', BRACKET_AT)


@pytest.mark.parametrize('raw', ['{', '[]', 'null', '[' * 20000 + ']' * 20000], ids=['torn', 'list', 'null', 'deep'])
def test_plan_out_unreadable_file_preserved(tmp_path, raw):
    path = tmp_path / core.PLAN_STATE_FILE
    path.write_text(raw, encoding='utf-8')
    assert plans.plan_out(tmp_path, 'openai', BRACKET_AT) is None
    assert not plans.mark_plan_out(tmp_path, 'openai', None, BRACKET_AT)
    assert not plans.clear_plan_out(tmp_path, 'openai')
    assert path.read_text(encoding='utf-8') == raw


def test_plan_out_duplicate_provider_does_not_erase_a_mark(tmp_path):
    path = tmp_path / core.PLAN_STATE_FILE
    raw = '{"openai":{"since":"2026-12-01T10:00:00Z","until":null},"openai":null}'
    path.write_text(raw, encoding='utf-8')
    assert not plans.mark_plan_out(tmp_path, 'openai-codex', None, BRACKET_AT)
    assert not plans.clear_plan_out(tmp_path, 'openai')
    assert path.read_text(encoding='utf-8') == raw


def test_plan_out_malformed_record_never_becomes_an_indefinite_mark(tmp_path):
    path = tmp_path / core.PLAN_STATE_FILE
    valid = {'since': '2026-12-01T10:00:00Z', 'until': None}
    for bad in (None, {}, {'since': valid['since']}, {**valid, 'since': 'x'}, {**valid, 'until': 'x'},
                {**valid, 'until': '9999-12-31T23:59:59-05:00'}, {**valid, 'until': '2026-12-01T09:00:00Z'}):
        path.write_text(json.dumps({'openai': bad, 'openai-codex': valid}), encoding='utf-8')
        assert plans.plan_out(tmp_path, 'openai', BRACKET_AT) is None
        assert plans.plan_out(tmp_path, 'openai-codex', BRACKET_AT) == valid
        assert plans.clear_plan_out(tmp_path, 'openai')
        assert json.loads(path.read_text(encoding='utf-8')) == {'openai-codex': valid}


def test_entry_kind_bracketing():
    """D5: plan only between two plan probes; no probe after the entry yet -> held; anything else -> key."""
    assert cost.entry_kind(probes((-60, 'plan'), (60, 'plan')), BRACKET_AT) == 'plan'
    assert cost.entry_kind(probes((-60, 'plan'), (60, 'key')), BRACKET_AT) == 'key'
    assert cost.entry_kind(probes((-60, 'plan'), (60, 'unknown')), BRACKET_AT) == 'key'
    assert cost.entry_kind(probes((-60, 'plan')), BRACKET_AT) == 'held'
    assert cost.entry_kind(probes((-60, 'key'), (60, 'plan')), BRACKET_AT) == 'key'
    assert cost.entry_kind(probes((-60, 'unknown'), (60, 'plan')), BRACKET_AT) == 'key'
    assert cost.entry_kind(probes((60, 'plan'), (90, 'plan')), BRACKET_AT) == 'key'  # no probe before it
    for absent in (None, [], 'x', {}):
        assert cost.entry_kind(absent, BRACKET_AT) == 'key', absent
    assert cost.entry_kind(probes((0, 'plan'), (60, 'plan')), BRACKET_AT) == 'plan'  # a probe at the entry: before it
    assert cost.entry_kind(probes((60, 'plan'), (-60, 'plan')), BRACKET_AT) == 'plan'  # time order, not list order
    started = BRACKET_AT - timedelta(seconds=30)  # R15: the bracket opens at the request's start
    assert cost.entry_kind(probes((-60, 'key'), (-10, 'plan'), (60, 'plan')), BRACKET_AT, started) == 'key'
    assert cost.entry_kind(probes((-60, 'plan'), (-10, 'plan'), (60, 'plan')), BRACKET_AT, started) == 'plan'


def test_latest_kind():
    """The newest probe's kind; no history, or a damaged one -> 'none'."""
    billing = {'openai': probes((-60, 'plan'), (60, 'key')), 'anthropic': probes((0, 'unknown'))}
    assert plans.latest_kind(billing, 'openai') == 'key'
    assert plans.latest_kind(billing, 'anthropic') == 'unknown'
    assert plans.latest_kind({'openai': probes((60, 'plan'), (-60, 'key'))}, 'openai') == 'plan'
    assert plans.latest_kind(billing, 'openai-codex') == 'none'
    for damaged in (None, 'x', {'openai': 'x'}, {'openai': []}, {'openai': probes((0, 'plan')) + [['x', 'plan']]},
                    {'openai': probes((0, 'plan')) + [['x', 'key']]},  # ruling T5-M1 read side: whole history void
                    {'openai': probes((0, 'plan')) + [[BRACKET_AT.isoformat(), 'maybe']]}):
        assert plans.latest_kind(damaged, 'openai') == 'none', damaged


def test_cost_hold_min_pinned():
    """Spec D5, F-I2: the hold = 2 heartbeats (board.ts BILLING_HEARTBEAT_MS, its run timer's spacing) and outlasts two
    billing probe timeouts (R2); the stdlib parser keeps its own copies of the verb's values."""
    board = (CORE_PATH.parent / 'pi' / 'sinter-session' / 'board.ts').read_text(encoding='utf-8')
    assert f'export const BILLING_HEARTBEAT_MS = {cost.BILLING_HEARTBEAT_S * 1000:_};' in board
    assert cost.HOLD_MIN_S == 2 * cost.BILLING_HEARTBEAT_S >= 2 * sessions_pi_billing.BILLING_PROBE_SECONDS
    assert cost.BILLING_KINDS == sessions_pi_billing.KINDS


def test_free_roles_in_lists_unbound_externals_of_one_harness():
    """Stage 2 D2: roles of the `externals` names starting with the harness, minus every sessions.name, sorted."""
    import sqlite3
    conn = sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE externals (name TEXT PRIMARY KEY, added_at TEXT NOT NULL)')
    conn.execute('CREATE TABLE sessions (id INTEGER PRIMARY KEY, name TEXT)')
    conn.executemany('INSERT INTO externals VALUES (?, ?)',
                     [(name, 'x') for name in ('pi:b', 'pi:a', 'pi:c', 'pi:', 'antigravity:z', 'pi:d')])
    conn.executemany('INSERT INTO sessions (name) VALUES (?)', [('pi:c',), (None,), ('guns',)])
    assert core.free_roles_in(conn, core.PI_HARNESS) == ['a', 'b', 'd']
    assert core.free_roles_in(conn, core.AG_HARNESS) == ['z']
    conn.execute("INSERT INTO sessions (name) VALUES ('pi:a'), ('pi:b'), ('pi:d')")
    assert core.free_roles_in(conn, core.PI_HARNESS) == []


def test_antigravity_hint_and_binding_unchanged_at_schema_24():
    """j614 S2b T8: from PI_SEATS_FROM Pi reads role_bindings (a vacant seat offered, the binding the seat it holds,
    role powers never); Antigravity still reads the externals list and sessions names alone."""
    import sqlite3
    import role_fence
    import sessions_role_store as roles
    assert set(core.POWER_ROLES) == set(role_fence.ROLE_POWERS)
    conn = sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE externals (name TEXT PRIMARY KEY, added_at TEXT NOT NULL)')
    conn.execute('CREATE TABLE sessions (id INTEGER PRIMARY KEY, conversation_id TEXT, name TEXT)')
    roles.create_tables(conn)
    conn.execute(f'PRAGMA user_version = {core.PI_SEATS_FROM}')
    conn.executemany('INSERT INTO externals VALUES (?, ?)',
                     [(name, 'x') for name in ('antigravity:y', 'antigravity:z', 'pi:p')])
    conn.executemany('INSERT INTO sessions (id, conversation_id, name) VALUES (?, ?, ?)',
                     [(1, 'ag-1', 'antigravity:y'), (2, 'pi-2', 'pi:p')])
    conn.executemany("INSERT INTO role_bindings (role, holder, since, revision) VALUES (?, ?, 'x', 1)",
                     [('vacant', None), ('z', 'pi-2'), ('coordinator', None)])
    conn.execute("INSERT INTO role_members (role, member_id, harness, label, joined_at, joined_how, left_at) "
                 "VALUES ('vacant', '1', 'claude', 'builder', 'x', 'session', 'x')")
    assert core.free_roles_in(conn, core.AG_HARNESS) == ['z']
    assert core.binding_in(conn, 'ag-1', core.AG_HARNESS) == core.Binding('antigravity:y', 1)
    assert core.binding_in(conn, 'ag-1', core.PI_HARNESS) is None
    assert core.free_roles_in(conn, core.PI_HARNESS) == ['vacant']
    assert core.binding_in(conn, 'pi-2', core.PI_HARNESS) == core.Binding('pi:z', 2)


def test_pi_tested_range_is_one_ascending_pair():
    assert core.PI_VERSION_ENV == 'SINTER_PI_VERSION'
    assert core.PI_TESTED_FROM < core.PI_TESTED_BELOW
    assert all(type(part) is int for part in core.PI_TESTED_FROM + core.PI_TESTED_BELOW)


def test_read_only_uri_gives_a_share_an_empty_authority(tmp_path):
    """j570: SQLite refuses `file://server/...` (server read as the authority); a share needs `file:////server/...`."""
    assert core.read_only_uri(Path('//server/share/work/x.db')) == 'file:////server/share/work/x.db?mode=ro'
    local = tmp_path / 'a b#c.db'
    assert core.read_only_uri(local) == local.as_uri() + '?mode=ro'  # a local path: unchanged, escaped


def test_snapshot_opens_a_share_by_the_empty_authority_uri(monkeypatch):
    opened = []

    class Refused(Exception):
        pass

    def connect(target, **_):
        opened.append(target)
        raise Refused

    monkeypatch.setattr(core.sqlite3, 'connect', connect)
    monkeypatch.setattr(core, '_refuse_linked', lambda db: None)  # asks no server
    with pytest.raises(Refused):
        with core.snapshot(Path('//server/share/work/x.db')):
            pass
    assert opened == ['file:////server/share/work/x.db?mode=ro']
