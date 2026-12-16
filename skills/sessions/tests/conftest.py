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
import sessions_coordination  # noqa: E402
import sessions_directory  # noqa: E402
import sessions_pi_billing  # noqa: E402
import sessions_pi_identity  # noqa: E402
import sessions_pi_models  # noqa: E402
import sessions_pi_server  # noqa: E402
import sessions_pi_server_stop  # noqa: E402
import sessions_sender_check  # noqa: E402
import sessions_setup  # noqa: E402
import sessions_trust_change  # noqa: E402
import sessions_trust_floor  # noqa: E402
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
        for seam in ('_windows', '_linux', '_darwin'):  # snapshot() then answers {}
            monkeypatch.setattr(sessions_busy_top, seam, _refuse(f'sessions_busy_top.{seam}'))
    for module, seam in ((sessions_pi_server, 'SPAWN'), (sessions_pi_server, 'HTTP_GET'),
                         (sessions_pi_server_stop, 'KILL_TREE'), (sessions_pi_server_stop, 'PROCESS_ARGUMENTS')):
        monkeypatch.setattr(module, seam, _refuse(f'{module.__name__}.{seam}'))
    if importlib.util.find_spec('sessions_pi_local') is not None:
        import sessions_pi_local
        monkeypatch.setattr(sessions_pi_local, 'PI_AGENT_DIR', tmp_path / 'pi-agent')
    if importlib.util.find_spec('sessions_pi_local_fetch') is not None:  # j272 Task 5: no real download
        import sessions_pi_local_fetch
        for seam in ('URL_SIZE', 'URL_OPEN'):
            monkeypatch.setattr(sessions_pi_local_fetch, seam, _refuse(f'sessions_pi_local_fetch.{seam}'))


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


def confine_role_identity(monkeypatch, path):
    """j508 (spec D9): every test here (T2-I2): the process walk and the console raise unless the test sets its own (a
    role check reached from grant, queue, day or land never reads the real ones). test_role_*.py also: no caller
    identity leaks in from the session running the tests (Claude Code's, Pi's and Antigravity's env marks, a fence
    token), the temp roots kept."""
    monkeypatch.setattr(role_identity, 'read_walk', _refuse('role_identity.read_walk'))
    monkeypatch.setattr(role_identity, 'open_console', _refuse('role_identity.open_console'))
    if not path.name.startswith('test_role_'):
        return
    for key in list(os.environ):
        upper = key.upper()
        if upper not in ROLE_SCRUB_KEEP and (upper.startswith(ROLE_SCRUB_PREFIXES) or upper in ROLE_SCRUB_NAMES):
            monkeypatch.delenv(key, raising=False)


@pytest.fixture(autouse=True)
def role_identity_scrubbed(request, monkeypatch, privacy_roots, pi_state_in_the_temp_folder):
    confine_role_identity(monkeypatch, request.path)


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


@pytest.fixture(autouse=True)
def no_process_list(monkeypatch):
    """No terminal-only gate reads the machine's processes (F2): a run inside Claude Code would refuse, one outside
    would not. A test that needs rows sets its own. Nor does the Antigravity gate's ancestor walk (j215 D3)."""
    monkeypatch.setattr(sessions_directory, '_process_rows', lambda: None)
    monkeypatch.setattr(sessions_directory, '_markers_above', lambda: set())


@pytest.fixture(autouse=True)
def chain_is_honest(monkeypatch):
    """j260 D7: the process chain emulates an honest caller (the env-picked record's pid is in the chain), never the
    real walk: tests run outside the sessions they model. Forgery tests set False, unreadable ones None."""
    monkeypatch.setattr(sessions_coordination, 'CHAIN', lambda pid, caller: caller.own is not None
                        and pid == caller.own.pid)
    monkeypatch.setattr(sessions_coordination, '_unavailable_said', False)


@pytest.fixture(autouse=True)
def pid_namespace_not_nested(monkeypatch):
    """Tests model a host session: never the runner's own PID namespace (a sandboxed runner would read as nested).
    Sandbox tests set sessions_base.PID_NAMESPACE_NESTED to True."""
    monkeypatch.setattr(sessions_base, 'PID_NAMESPACE_NESTED', lambda: False)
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
