"""Shared setup: the skill and the helpers on the import path, and every test run inside a set-up project."""
import importlib.util
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'skill'))
sys.path.insert(0, os.path.dirname(__file__))

import board_contract  # noqa: E402
import outside_hook_high_water  # noqa: E402
import outside_hook_honour  # noqa: E402
import outside_hook_privacy  # noqa: E402
import outside_hook_store  # noqa: E402
import privacy_managed  # noqa: E402
import privacy_scan  # noqa: E402
import role_identity  # noqa: E402
import sessions  # noqa: E402
import sessions_base  # noqa: E402
import sessions_busy  # noqa: E402
import sessions_busy_top  # noqa: E402
import sessions_caller_proof  # noqa: E402
import sessions_codex_chats  # noqa: E402
import sessions_coordination  # noqa: E402
import sessions_directory  # noqa: E402
import sessions_msg_ring  # noqa: E402
import sessions_msg_ring_due  # noqa: E402
import sessions_pi_billing  # noqa: E402
import sessions_pi_identity  # noqa: E402
import sessions_pi_models  # noqa: E402
import sessions_pi_server  # noqa: E402
import sessions_pi_server_os  # noqa: E402
import sessions_pi_server_stop  # noqa: E402
import sessions_sender_check  # noqa: E402
import sessions_setup  # noqa: E402
import sessions_trust_change  # noqa: E402
import sessions_trust_floor  # noqa: E402
import sessions_upgrade_log  # noqa: E402
import sessions_user_view  # noqa: E402
from helpers import patch_all  # noqa: E402
from helpers import project  # noqa: E402
from helpers import use_home  # noqa: E402


@pytest.fixture(autouse=True)
def walk_stops_at_the_temp_folder(tmp_path, monkeypatch):
    """GitHub #40: the project walk stops below the home folder, so the temp folder is home: a test in a folder with no
    agreement never climbs out of its temp folder into a real project (basetemp inside one) and writes its sessions.db.
    A test that needs another home sets it after this."""
    use_home(monkeypatch, tmp_path)


@pytest.fixture(autouse=True)
def git_stays_in_the_temp_folder(tmp_path, monkeypatch):
    """j161 review m6: git never finds a repository enclosing the temp folder (the board's `(jN)` lookup reads one)."""
    monkeypatch.setenv('GIT_CEILING_DIRECTORIES', str(tmp_path.parent))


@pytest.fixture(autouse=True)
def in_project(tmp_path, monkeypatch):
    """Every test starts in a set-up project, as a session's Bash tool would."""
    monkeypatch.chdir(project(tmp_path))


@pytest.fixture(autouse=True)
def accounts_registry(tmp_path, monkeypatch):
    """No test reads or writes the machine-wide accounts registry: every one gets its own (usage accounts, j276)."""
    monkeypatch.setenv('SINTER_ACCOUNTS', str(tmp_path / 'accounts.json'))


@pytest.fixture(autouse=True)
def no_real_vscode_extensions(monkeypatch):
    """j347: no test reads the machine's VS Code extensions folder by VSCODE_EXTENSIONS: the home one is tmp_path."""
    monkeypatch.delenv('VSCODE_EXTENSIONS', raising=False)


@pytest.fixture(autouse=True)
def test_turn_folder(tmp_path, monkeypatch):
    """A runner started by a test never takes, or inherits, the machine's test turn."""
    monkeypatch.setenv('SINTER_TEST_QUEUE_DIR', str(tmp_path / 'test-queue'))
    monkeypatch.delenv('SINTER_TEST_TURN', raising=False)
    monkeypatch.setenv('SINTER_TEST_SLOTS', '1')  # one heavy run at a time, whatever this machine's slots
    for name in ('SINTER_TEST_WORKERS', 'SINTER_TEST_RESERVE_THREADS'):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def tests_record(tmp_path, monkeypatch):
    """No test reads the machine's test-run record (testing.py, j752 D7): every one gets its own folder."""
    monkeypatch.setenv('SINTER_TESTS_DIR', str(tmp_path / 'tests-record'))


@pytest.fixture(autouse=True)
def pi_state_in_the_temp_folder(tmp_path, monkeypatch):
    """No test reads or writes the machine's Pi state (j240 I1): {pi_state} = a temp folder, and no run mark is
    inherited from a Pi worker that runs the tests: neither its env nor its kernel mark (j240 D4: the seams answer
    "not a worker"; a test that proves the mark sets its own)."""
    monkeypatch.setenv('SINTER_PI_STATE', str(tmp_path / 'pi-state'))
    monkeypatch.delenv('SINTER_PI_RUN', raising=False)
    monkeypatch.setattr(sessions_pi_identity, '_ancestor_pids', lambda: [])
    monkeypatch.setattr(sessions_pi_identity, '_job_member_pids', lambda: [])
    monkeypatch.setattr(sessions_pi_identity, '_runner_mark_at', lambda pid: False)
    monkeypatch.setattr(sessions_pi_models, 'PI_PROBE', _pi_probe)
    monkeypatch.setattr(sessions_pi_billing, 'BILLING_PROBE', _billing_probe)


def _pi_probe(argv):
    """Never real Pi (j240): `pi auth check` answers ready with an API key; anything else fails. A test that needs
    other answers sets its own."""
    if argv[:2] == ['auth', 'check']:
        return 0, '{"status": "ready", "authType": "api_key"}'
    return 1, 'no real Pi in tests'


def _billing_probe(argv):
    """Never real Pi (j484 I3): `pi session billing`'s probe answers not ready, so the verb records unknown. A test
    that needs other answers sets its own."""
    return 0, '{"status": "missing"}'


def pytest_configure(config):
    config.addinivalue_line('markers', 'real_machine_readers: the VRAM/RAM/process reader tests; they call the real reader, '
                                       'so the conftest stub is left off')


def _refuse(seam):
    def refuse(*args, **kwargs):
        raise AssertionError(f'test touched the real {seam}')
    return refuse


@pytest.fixture(autouse=True)
def no_real_gpu_or_server(request, tmp_path, monkeypatch):
    """j272: no test reaches the real GPU, RAM, a local-model server or Pi's agent folder: each seam raises. A test that
    needs one sets its own. Modules a later task creates are patched only once importlib finds them. Tests marked
    `real_machine_readers` call the real VRAM/RAM/card readers with injected fakes: only those stay unstubbed."""
    if request.node.get_closest_marker('real_machine_readers') is None:
        monkeypatch.setattr(sessions_busy, 'free_vram_gb', _refuse('sessions_busy.free_vram_gb'))
        monkeypatch.setattr(sessions_busy, 'available_ram_gb', _refuse('sessions_busy.available_ram_gb'))
        monkeypatch.setattr(sessions_busy, 'gpu_cards', _refuse('sessions_busy.gpu_cards'))  # j374 fit
        monkeypatch.setattr(sessions_busy, 'memory_headroom', _refuse('sessions_busy.memory_headroom'))
        monkeypatch.setattr(sessions_busy, 'disk_rows', lambda env: [])  # this machine's free space decides no test
        for seam in ('_windows', '_linux', '_darwin'):  # snapshot() then answers {}
            monkeypatch.setattr(sessions_busy_top, seam, _refuse(f'sessions_busy_top.{seam}'))
    for module, seam in ((sessions_pi_server, 'SPAWN'), (sessions_pi_server, 'HTTP_GET'),
                         (sessions_pi_server_os, 'HTTP_POST'),
                         (sessions_pi_server_stop, 'KILL_TREE'), (sessions_pi_server_stop, 'PROCESS_ARGUMENTS')):
        monkeypatch.setattr(module, seam, _refuse(f'{module.__name__}.{seam}'))
    if importlib.util.find_spec('sessions_pi_local') is not None:
        import sessions_pi_local
        monkeypatch.setattr(sessions_pi_local, 'PI_AGENT_DIR', tmp_path / 'pi-agent')
    if importlib.util.find_spec('sessions_pi_local_fetch') is not None:  # j272 Task 5: no real download
        import sessions_pi_local_fetch
        for seam in ('URL_SIZE', 'URL_OPEN'):
            monkeypatch.setattr(sessions_pi_local_fetch, seam, _refuse(f'sessions_pi_local_fetch.{seam}'))
        monkeypatch.setattr(sessions_pi_local_fetch, 'DRIVE_ROOT',  # j299 M9: every drive (D:) a temp folder
                            lambda letter: tmp_path / 'drives' / letter.upper())
    if importlib.util.find_spec('sessions_pi_local_estimate') is not None:  # no real capacity reader
        import sessions_pi_local_estimate
        for seam in ('CAPACITY', 'DISKS'):
            monkeypatch.setattr(sessions_pi_local_estimate, seam, _refuse(f'sessions_pi_local_estimate.{seam}'))
    if importlib.util.find_spec('sessions_pi_scan') is not None:  # no real pi on PATH, nor its package.json
        import sessions_pi_scan
        monkeypatch.setattr(sessions_pi_scan, 'PI_COMMAND', _refuse('sessions_pi_scan.PI_COMMAND'))


@pytest.fixture(autouse=True)
def privacy_roots(tmp_path, monkeypatch):
    """j277: no test reads the machine's Claude config, app data or privacy store: env roots (reaching hook
    subprocesses) and the store root point under the temp folder, the known-folder call raises, and a level walk
    reads no privacy.json above the temp folder."""
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / '.claude'))  # the default under the temp home
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    monkeypatch.setenv('APPDATA', str(tmp_path / 'appdata'))
    monkeypatch.setattr(outside_hook_privacy, 'STORE_ROOT_OF', lambda platform: tmp_path / 'machine-store-absent')
    monkeypatch.setattr(outside_hook_privacy, 'KNOWN_FOLDER', _refuse('outside_hook_privacy.KNOWN_FOLDER'))
    monkeypatch.setattr(outside_hook_privacy, 'WALK_CEILING', tmp_path)
    monkeypatch.setattr(privacy_scan, 'LISTS_DIR_OF', lambda env: tmp_path / '.claude' / 'sinter')  # j277 T3


ROLE_SCRUB_PREFIXES = ('CLAUDE_CODE_', 'SINTER_PI_', 'ANTIGRAVITY_')
ROLE_SCRUB_NAMES = ('CLAUDE_PID', 'PI_SESSION_ID', 'PI_CODING_AGENT', 'AI_AGENT', 'SINTER_ROLE_FENCE')
ROLE_SCRUB_KEEP = ('CLAUDE_CONFIG_DIR', 'SINTER_PI_STATE')  # temp roots set above: deleting one reads the real home
# The chat running the tests: its harness id never reaches any test (a test that needs one sets it).
HARNESS_SESSION_ENVS = ('CLAUDE_CODE_SESSION_ID', 'CODEX_THREAD_ID', 'CODEX_SESSION_ID', 'PI_SESSION_ID',
                        'ANTIGRAVITY_CONVERSATION_ID')


def confine_role_identity(monkeypatch, path):
    """j508 (spec D9): every test here (T2-I2): the process walk and the console raise unless the test sets its own (a
    role check reached from grant, queue, day or land never reads the real ones). test_role_*.py also: no caller
    identity leaks in from the session running the tests (Claude Code's, Pi's and Antigravity's env marks, a fence
    token), the temp roots kept."""
    monkeypatch.setattr(role_identity, 'read_walk', _refuse('role_identity.read_walk'))
    monkeypatch.setattr(role_identity, 'open_console', _refuse('role_identity.open_console'))
    for key in HARNESS_SESSION_ENVS:
        monkeypatch.delenv(key, raising=False)
    if not path.name.startswith('test_role_'):
        return
    for key in list(os.environ):
        upper = key.upper()
        if upper not in ROLE_SCRUB_KEEP and (upper.startswith(ROLE_SCRUB_PREFIXES) or upper in ROLE_SCRUB_NAMES):
            monkeypatch.delenv(key, raising=False)


@pytest.fixture(autouse=True)
def role_identity_scrubbed(request, monkeypatch, privacy_roots, pi_state_in_the_temp_folder):
    confine_role_identity(monkeypatch, request.path)


TERMINAL_WALK = [role_identity.Proc(pid=4100, parent=4000, name='pwsh.exe', created=1, command='')]  # no marker


@pytest.fixture(autouse=True)
def user_view_walk(monkeypatch):
    """S2 D5: the board reads the user's terminal (a walk with no harness marker) unless a test sets its own walk;
    the per-process cache (role_identity.WALKS) is reset by caller_proof_is_honest; no Codex env mark leaks in from the
    runner."""
    monkeypatch.setattr(sessions_user_view, 'process_walk', lambda: list(TERMINAL_WALK))
    for key in list(os.environ):
        if key.upper().startswith('CODEX_'):
            monkeypatch.delenv(key, raising=False)


@pytest.fixture(autouse=True)
def codex_seams(tmp_path, monkeypatch):
    """j686: no test reads the machine's Codex chats or rings one (a ring spends the user's allowance)."""
    monkeypatch.setattr(sessions_codex_chats, 'sessions_folder', lambda env: tmp_path / 'codex-sessions')
    monkeypatch.setattr(sessions_msg_ring, 'codex_program', lambda: None)
    monkeypatch.setattr(sessions_msg_ring, 'run', _refuse('codex queue'))
    monkeypatch.setattr(sessions_msg_ring_due, 'spawn', _refuse('the detached msg ring child'))


@pytest.fixture(autouse=True)
def store_seams(monkeypatch):
    """j325 T5: no test reads a real ACL, file attribute, registry value, token, sudo or git through the store reader:
    each seam raises (a test that needs one sets it); the per-process elevation verdict starts empty."""
    for seam in ('SDDL_OF', 'ATTRIBUTES_OF', 'REGISTRY_DWORD', 'TOKEN_ELEVATED', 'BUILTIN_ADMIN', 'SUDO_PROBE'):
        monkeypatch.setattr(outside_hook_honour, seam, _refuse(f'outside_hook_honour.{seam}'))
    monkeypatch.setattr(outside_hook_store, 'GIT', _refuse('outside_hook_store.GIT'))
    monkeypatch.setattr(outside_hook_store, '_ELEVATION', {})
    monkeypatch.setattr(sessions_trust_change, 'ELEVATE', _refuse('sessions_trust_change.ELEVATE'))  # F2
    monkeypatch.setattr(sessions_trust_floor, 'ANSWER', _refuse('sessions_trust_floor.ANSWER'))  # T9: terminal input


@pytest.fixture(autouse=True)
def upgrade_log_confined(tmp_path, monkeypatch):
    """j727 D4: an upgrade's log line never reaches a real install's data folder: the skill's own folder is a temp
    one with no install record above it (a test that wants the line makes one)."""
    monkeypatch.setattr(sessions_upgrade_log, 'SKILL_DIR', tmp_path / 'no-install' / 'skills' / 'sessions')


@pytest.fixture(autouse=True)
def high_water_folder(tmp_path, monkeypatch):
    """j325 T14: no test reads or writes the machine's high-water records (R1): ROOT is a temp folder and both real
    path calls raise (a test that needs one sets its own)."""
    monkeypatch.setattr(outside_hook_high_water, 'ROOT', tmp_path / 'high-water')
    for seam in ('PROFILE_DIR', 'PASSWD_HOME'):
        monkeypatch.setattr(outside_hook_high_water, seam, _refuse(f'outside_hook_high_water.{seam}'))


@pytest.fixture(autouse=True)
def no_sender(monkeypatch):
    """j325 T15: every test starts as no gate ran (SENDER None, T16 sets it) and with no store a test before opened
    (process_store caches one per process)."""
    monkeypatch.setattr(sessions_sender_check, 'SENDER', None)
    sessions_sender_check.process_store.cache_clear()
    yield
    sessions_sender_check.process_store.cache_clear()


@pytest.fixture
def privacy_git(tmp_path, monkeypatch):
    """j277: git reads no real global or system config (every test_privacy_* / test_pi_private* module uses it)."""
    config = tmp_path / 'gitconfig-global'
    config.write_bytes(b'')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(config))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')


@pytest.fixture
def deny_settings(tmp_path):
    """j277 T12: the machine settings the private-run gate reads (helpers.cli's config root = tmp_path), holding the
    run-folder deny for this test's {pi_state}. Every private-run test (T12, T14, T15, T19) uses it."""
    import json
    import sessions_pi_private
    path = tmp_path / 'settings.json'
    data = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    line = sessions_pi_private.deny_line(sessions_pi_private.Path(os.environ['SINTER_PI_STATE']))
    data.setdefault('permissions', {}).setdefault('deny', []).append(line)
    path.write_text(json.dumps(data), encoding='utf-8')
    return path


# j299 M9: write, delete and kill tests (manifests, fetch, remove) run confined. One audit hook per process (hooks
# cannot be removed), live only while a pi_confined test runs: every open for writing, create, delete, rename, link
# and kill is judged at the interpreter, whatever module or call made it.
_CONFINED_ROOTS: list[tuple[str, ...]] = []  # the folders writes may touch; empty = no confinement
_CONFINED_REFUSED: list[list[str]] = []
_CONFINEMENT_HOOKED: list[bool] = []
_PATH_EVENTS = {'os.remove': (0,), 'os.rmdir': (0,), 'os.mkdir': (0,), 'shutil.rmtree': (0,), 'os.rename': (0, 1),
                'os.symlink': (1,), 'os.link': (1,), 'os.truncate': (0,), 'os.chmod': (0,),
                '_winapi.CreateJunction': (1,)}  # os.replace audits as os.rename
_KILL_EVENTS = ('os.kill', 'os.killpg', 'signal.pthread_kill', '_winapi.TerminateProcess',
                # FL-1: any launch (taskkill is Sinter's Windows kill; a child's writes are not audited here)
                'subprocess.Popen', 'os.system', 'os.posix_spawn', 'os.posix_spawnp', 'os.exec', 'os.spawn',
                'os.startfile', '_winapi.CreateProcess')
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC


def _confined_targets(event, args):
    if event == 'subprocess.Popen' and args and args[0] == sessions_base.PS:
        return []  # RR-1: macOS `/bin/ps` (process start, argv) only reads; every lock's liveness check runs it
    if event in _KILL_EVENTS:
        return [f'process {args[0] if args else "?"}']
    if event == 'open':
        path, mode, flags = (tuple(args) + (None, None, None))[:3]
        writing = (isinstance(mode, str) and any(char in mode for char in 'wax+')) or (
            isinstance(flags, int) and flags & _WRITE_FLAGS)
        return [path] if writing else []
    return [args[index] for index in _PATH_EVENTS.get(event, ()) if index < len(args)]


def _outside(path, roots):
    if isinstance(path, int) or path is None:  # an open descriptor: its file was judged when opened
        return False
    if isinstance(path, str) and path.startswith('process '):
        return True
    full = os.path.normcase(os.path.abspath(os.fsdecode(path)))
    if '__pycache__' in full.split(os.sep):  # the interpreter's own bytecode cache
        return False
    return not any(full == root or full.startswith(root.rstrip(os.sep) + os.sep) for root in roots)


def _confinement_hook(event, args):
    if not _CONFINED_ROOTS:
        return
    for target in _confined_targets(event, args):
        if _outside(target, _CONFINED_ROOTS[-1]):
            text = f'pi_confined: {event} outside the test folder: {target}'
            _CONFINED_REFUSED[-1].append(text)
            raise PermissionError(text)


@pytest.fixture
def pi_confined(tmp_path):
    """Writes, deletes, renames and links outside tmp_path, and every kill or process launch, raise PermissionError
    while the test runs (M9, FL-1); each
    refusal is also kept, and the test fails at teardown when one was swallowed. Yields that list: a test proving a
    refusal clears it."""
    if not _CONFINEMENT_HOOKED:
        sys.addaudithook(_confinement_hook)
        _CONFINEMENT_HOOKED.append(True)
    roots = {os.path.normcase(os.path.abspath(tmp_path)), os.path.normcase(os.path.realpath(tmp_path))}
    refused: list[str] = []
    _CONFINED_REFUSED.append(refused)
    _CONFINED_ROOTS.append(tuple(roots))
    try:
        yield refused
    finally:
        _CONFINED_ROOTS.pop()
        _CONFINED_REFUSED.pop()
    assert not refused, 'writes outside the test folder were refused: ' + '; '.join(refused)


@pytest.fixture(autouse=True)
def no_process_list(monkeypatch):
    """No terminal-only gate reads the machine's processes (F2): a run inside Claude Code would refuse, one outside
    would not. A test that needs rows sets its own. Nor does the Antigravity gate's ancestor walk (j215 D3), nor
    busy's own-tree snapshot (j497 T5)."""
    import sessions_own_load
    monkeypatch.setattr(sessions_directory, '_process_rows', lambda: None)
    monkeypatch.setattr(sessions_directory, '_markers_above', lambda: set())
    monkeypatch.setattr(sessions_own_load, 'snapshot', lambda: [])


@pytest.fixture(autouse=True)
def places_in_tmp(monkeypatch, tmp_path):
    """j497: the machine record folder is a temp folder, never the real local state; the default total is the same
    on every machine (64 threads -> 16), so a board shows the machine line only where a test sets it up."""
    monkeypatch.setenv('SINTER_PLACES_DIR', str(tmp_path / 'places'))
    import sessions_machine
    monkeypatch.setattr(sessions_machine, '_threads', lambda: 64)


def _honest_proof(env, records, records_read, linked_ids, walk_reader=None):
    """j676: tests model a session whose env id is bound to its Claude Code process (the runner's real walk and
    records never decide). Forgery tests put sessions_caller_proof.prove back and feed their own walk."""
    session_id = env.get('CLAUDE_CODE_SESSION_ID', '')
    own_pid = sessions_base._int_or_none(env.get('CLAUDE_PID'))
    own = next((record for record in records if record.pid == own_pid), None)
    proven = session_id if sessions_base.SESSION_ID.fullmatch(session_id) else ''
    return sessions_caller_proof.Proof(proven, False, own)


@pytest.fixture(autouse=True)
def caller_proof_is_honest(monkeypatch):
    monkeypatch.setattr(sessions_caller_proof, 'PROVE', _honest_proof)
    monkeypatch.setattr(sessions_caller_proof, 'COMMAND', None)
    monkeypatch.setattr(role_identity, 'WALKS', {})  # D1 I4: no walk cached across tests
    # role verbs (resolve): the fed walk's claude row is the env id's own process; binding tests put bound_session back
    monkeypatch.setattr(role_identity, 'BOUND_SESSION', lambda env, walk: env.get('CLAUDE_CODE_SESSION_ID') or None)


@pytest.fixture(autouse=True)
def chain_is_honest(monkeypatch):
    """j260 D7: the process chain emulates an honest caller (the env-picked record's pid is in the chain), never the
    real walk: tests run outside the sessions they model. Forgery tests set False, unreadable ones None."""
    monkeypatch.setattr(sessions_coordination, 'CHAIN', lambda pid, caller: caller.own is not None
                        and pid == caller.own.pid)
    monkeypatch.setattr(sessions_coordination, 'NESTED', lambda: False)  # j682: no test reads the runner's walk
    monkeypatch.setattr(sessions_coordination, '_unavailable_said', False)


@pytest.fixture(autouse=True)
def pid_namespace_not_nested(monkeypatch):
    """Tests model a host session: never the runner's own PID namespace (a sandboxed runner would read as nested).
    Sandbox tests set sessions_base.PID_NAMESPACE_NESTED to True."""
    monkeypatch.setattr(sessions_base, 'PID_NAMESPACE_NESTED', lambda: False)
    monkeypatch.setattr(role_identity, 'BASH_SANDBOX', lambda: False)  # j729: its own seam (identity path)
    monkeypatch.setattr(sessions_base, 'PID_ONE_COMM', lambda: None, raising=False)  # never the runner's /proc/1
    monkeypatch.setattr(sessions_base, 'PID_ONE_ARGV', lambda: None, raising=False)
    monkeypatch.setattr(sessions_base, 'SANDBOX_RUNTIME_SET', lambda: False, raising=False)  # never the runner's env


@pytest.fixture(autouse=True)
def no_managed_folders(monkeypatch):
    """No test reads the machine's managed settings folders (j151): a policy there would change `check`'s answer. A test
    that needs one sets its own."""
    monkeypatch.setattr(sessions_setup, 'managed_folders', lambda: [])
    monkeypatch.setattr(privacy_managed, 'read_policy', lambda scope: None)  # j456: no host registry or MDM
    monkeypatch.setattr(privacy_managed, '_native_linux', lambda: True)  # simulate native Linux even under WSL


@pytest.fixture(autouse=True)
def board_matches_the_mods_types(monkeypatch):
    """Every board a test builds matches the Board types the coordinator mod reads (j46 B3): a field renamed on
    either side fails here, not silently in the mod."""
    real = sessions.board_data

    def checked(*args, **kwargs):
        board = real(*args, **kwargs)
        found = board_contract.board_problems(board)
        assert not found, 'board --json and mods/coordinator/hooks/board.ts disagree: ' + '; '.join(found)
        return board

    patch_all(monkeypatch, 'board_data', checked)
