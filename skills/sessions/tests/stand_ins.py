"""Stand-ins every test here gets for what the machine holds: processes, GPU, servers, Pi, Codex; conftest's.

Apart from it for the runner's choice of tests: a part conftest.py names runs all of them when it changes, a part named
here the tests that name it (none does: all). Those code_map.RUN_EVERY_TEST lists stay in conftest.py."""
import functools
import importlib.util
import os

import pytest

import board_contract
import role_identity
import sessions
import sessions_busy
import sessions_busy_top
import sessions_codex_chats
import sessions_msg_ring
import sessions_msg_ring_due
import sessions_own_load
import sessions_pi_billing
import sessions_pi_models
import sessions_pi_server
import sessions_pi_server_os
import sessions_pi_server_stop
import sessions_user_view
from helpers import patch_all


def _refuse(seam):
    def refuse(*args, **kwargs):
        raise AssertionError(f'test touched the real {seam}')
    return refuse


@pytest.fixture(scope='session', autouse=True)
def one_parser():
    """The parser, built once per first word for every call in a test's own process. A test that starts sessions.py as a
    program builds its own."""
    real = sessions.build_parser

    @functools.cache
    def built(*words):
        return real(*words), sessions.sessions_calls._parser_verbs

    def build_parser(*words):
        parser, verbs = built(*words)
        sessions.sessions_calls.known_verbs(verbs)  # building sets the call log's verbs too, more than it builds
        return parser
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sessions, 'build_parser', build_parser)
        yield


@pytest.fixture(autouse=True)
def no_real_pi(monkeypatch):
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
    monkeypatch.setattr(sessions_msg_ring, 'extension_only', lambda: None)
    monkeypatch.setattr(sessions_msg_ring, 'run', _refuse('codex queue'))
    monkeypatch.setattr(sessions_msg_ring_due, 'spawn', _refuse('the detached msg ring child'))


@pytest.fixture(autouse=True)
def no_own_load(monkeypatch):
    """busy's own-tree snapshot reads no real processes (j497 T5)."""
    monkeypatch.setattr(sessions_own_load, 'snapshot', lambda: [])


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
