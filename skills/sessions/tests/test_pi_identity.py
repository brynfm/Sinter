"""j240 D4: a Pi worker's environment and its kernel-state mark; sessions.py refuses a marked caller every verb but
`busy` [C2, C3]."""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import sessions_pi_identity as identity
from helpers import cli, patch_all
from sessions_base import NO_WINDOW
from sessions_pi_identity import ENV_KEEP, PI_WORKER_ONLY, worker_env

A_SESSION = '0b6c5c1e-1111-4222-8333-444455556666'
RUNNER = 4242  # a pid the seams say holds the runner mark
REAL_SEAMS = (identity._ancestor_pids, identity._job_member_pids, identity._runner_mark_at)  # conftest replaces them
SKILL = Path(__file__).resolve().parent.parent / 'skill'


def seams(monkeypatch, ancestors=(), members=(), marked=()):
    """The mark's default seams answer from these lists; returns the log of seam calls."""
    calls = []

    def log(name, value):
        def seam(*args):
            calls.append(name)
            return value(*args)
        return seam
    monkeypatch.setattr(identity, '_ancestor_pids', log('ancestors', lambda: list(ancestors)))
    monkeypatch.setattr(identity, '_job_member_pids', log('members', lambda: list(members)))
    monkeypatch.setattr(identity, '_runner_mark_at', log('mark', lambda pid: pid in marked))
    return calls


def refused(tmp_path, capsys, *argv, **env):
    code, out = cli(tmp_path, *argv, **env), capsys.readouterr().out
    return code == 2 and PI_WORKER_ONLY in out


def test_env_keep_is_the_spec_list():
    assert ENV_KEEP == ('PATH', 'SystemRoot', 'ComSpec', 'PATHEXT', 'TEMP', 'TMP', 'USERPROFILE', 'HOME', 'APPDATA',
                        'LOCALAPPDATA', 'ProgramFiles', 'ProgramFiles(x86)', 'ProgramData', 'NUMBER_OF_PROCESSORS',
                        'PROCESSOR_ARCHITECTURE', 'OS')


def test_worker_env_exact_keys(tmp_path):
    kept = {key: f'v-{key}' for key in ENV_KEEP if key != 'PATH'}
    source = {**kept, 'Path': 'C:/bin', 'ANTHROPIC_API_KEY': 'k', 'GEMINI_API_KEY': 'k', 'GH_TOKEN': 't',
              'CLAUDE_PID': '1', 'CLAUDE_CODE_SESSION_ID': A_SESSION, 'SINTER_X': 'x', 'ANTIGRAVITY_Y': 'y'}
    if sys.platform == 'win32':
        kept['PATH'] = 'C:/bin'  # Windows names are case-insensitive: Path is PATH
    runs = tmp_path / 'runs'
    added = {'SINTER_PI_RUN': 'j7-1', 'PI_SKIP_VERSION_CHECK': '1', 'GIT_TERMINAL_PROMPT': '0',
             'GCM_INTERACTIVE': 'never', 'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'credential.helper',
             'GIT_CONFIG_VALUE_0': '', 'SINTER_PI_GUARD_CONFIG': str(runs / 'j7-1.guard.json'),
             'SINTER_TESTS_DIR': str(runs / 'j7-1.tests'), 'PYTHONDONTWRITEBYTECODE': '1'}
    assert worker_env(source, 'j7-1', tmp_path) == {**kept, **added}


def test_mark_from_ancestor_mutex(tmp_path, monkeypatch, capsys):
    assert identity.pi_worker_caller({}, ancestors=lambda: [os.getpid(), 8, RUNNER], job_members=lambda: [],
                                     mutex_exists=lambda pid: pid == RUNNER)
    seams(monkeypatch, ancestors=[os.getpid(), 8, RUNNER], marked=[RUNNER])
    assert refused(tmp_path, capsys, 'status', '--doing', 'x')


def test_mark_from_job_member(tmp_path, monkeypatch, capsys):
    """An orphaned grandchild: no ancestor walk reaches the runner, its job does."""
    assert identity.pi_worker_caller({}, ancestors=lambda: [os.getpid(), 8], job_members=lambda: [os.getpid(), RUNNER],
                                     mutex_exists=lambda pid: pid == RUNNER)
    seams(monkeypatch, ancestors=[os.getpid(), 8], members=[os.getpid(), RUNNER], marked=[RUNNER])
    assert refused(tmp_path, capsys, 'status', '--doing', 'x')


def test_state_dir_redirect_does_not_unmark(tmp_path, monkeypatch, capsys):
    empty = tmp_path / 'elsewhere'
    empty.mkdir()
    seams(monkeypatch, ancestors=[os.getpid(), RUNNER], marked=[RUNNER])
    assert refused(tmp_path, capsys, 'status', '--doing', 'x', SINTER_PI_STATE=str(empty))


def test_identity_variables_do_not_unmark(tmp_path, monkeypatch, capsys):
    seams(monkeypatch, ancestors=[os.getpid(), RUNNER], marked=[RUNNER])
    assert refused(tmp_path, capsys, 'status', '--doing', 'x', CLAUDE_CODE_SESSION_ID=A_SESSION, CLAUDE_PID='77')


@pytest.mark.parametrize('argv', [[], ['status', '--doing', 'x'], ['go', '--task', 'x'], ['key'], ['pi', 'models'],
                                  ['inbox', '--external', 'antigravity:x']],
                         ids=['listing', 'status', 'go', 'key', 'pi', 'inbox-external'])
def test_env_mark_alone_refuses(tmp_path, monkeypatch, capsys, argv):
    calls = seams(monkeypatch)
    assert refused(tmp_path, capsys, *argv, SINTER_PI_RUN='j7-1')
    assert calls == []  # the env mark answers before any kernel query


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows environment names are case-insensitive')
def test_env_mark_any_case_on_windows():
    assert identity.pi_worker_caller({'sinter_pi_run': 'j7-1'}, lambda: [], lambda: [], lambda pid: False)


def test_busy_allowed_for_worker(tmp_path, monkeypatch, capsys):
    def busy(env, as_json=False, ignore_disk=False, own=None):
        print('Free: test')
        return 0
    patch_all(monkeypatch, 'run_busy', busy)
    seams(monkeypatch, ancestors=[os.getpid(), RUNNER], marked=[RUNNER])
    assert cli(tmp_path, 'busy', SINTER_PI_RUN='j7-1') == 0
    out = capsys.readouterr().out
    assert 'Free: test' in out and PI_WORKER_ONLY not in out


def test_claude_session_unaffected(tmp_path, monkeypatch, capsys):
    calls = seams(monkeypatch, ancestors=[os.getpid(), 8, 9], members=[], marked=[RUNNER])
    gated = cli(tmp_path, 'status', '--doing', 'x', CLAUDE_CODE_SESSION_ID=A_SESSION), capsys.readouterr().out
    assert 'ancestors' in calls and 'members' in calls and 'mark' in calls
    patch_all(monkeypatch, 'worker_refusal', lambda *args, **given: None)
    ungated = cli(tmp_path, 'status', '--doing', 'x', CLAUDE_CODE_SESSION_ID=A_SESSION), capsys.readouterr().out
    assert gated == ungated and PI_WORKER_ONLY not in gated[1]


def test_a_failing_kernel_query_fails_closed():
    def broken(*args):
        raise OSError('no process snapshot')
    assert identity.pi_worker_caller({}, broken, lambda: [], lambda pid: False)
    assert identity.pi_worker_caller({}, lambda: [1], broken, lambda pid: False)
    assert identity.pi_worker_caller({}, lambda: [1], lambda: [], broken)


@pytest.mark.parametrize('seam, query', [('_ancestor_pids', 'ancestor walk'), ('_job_member_pids', 'job member list'),
                                         ('_runner_mark_at', 'runner mark check')])
def test_a_failing_kernel_query_refuses_naming_it(tmp_path, monkeypatch, capsys, seam, query):
    """Still fail closed, but the refusal names the query that failed: a broken kernel query is no Pi worker."""
    seams(monkeypatch, ancestors=[os.getpid()])

    def broken(*args):
        raise OSError('no process snapshot')
    monkeypatch.setattr(identity, seam, broken)
    code, out = cli(tmp_path, 'status', '--doing', 'x'), capsys.readouterr().out
    assert code == 2 and query in out and 'no process snapshot' in out and PI_WORKER_ONLY not in out


def test_chain_stops_at_a_reused_parent():
    parents = {10: 11, 11: 12, 12: 13}
    created = {10: 100, 11: 90, 12: 95, 13: 80}  # 12 was created after its child 11: a reused pid
    assert identity.chain_pids(10, parents.get, created.get) == [10, 11]
    assert identity.chain_pids(10, parents.get, None) == [10, 11, 12, 13]
    assert identity.chain_pids(10, {10: 11, 11: 10}.get, None) == [10, 11]  # a loop ends the walk


# -- the real kernel objects: a holder process, an asker below it ----------------------------------------------------
HOLDER = r'''
import ctypes, os, subprocess, sys, time
from pathlib import Path
skill, folder, case = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
sys.path.insert(0, skill)
import sessions_pi_identity
(folder / 'holder.tmp').write_text(str(os.getpid()))
os.replace(folder / 'holder.tmp', folder / 'holder')
mark = sessions_pi_identity.hold_runner_mark()
if case == 'orphan':
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.CreateJobObjectW.restype = ctypes.c_void_p
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    job = kernel32.CreateJobObjectW(None, None)
    if not job or not kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess()):
        raise ctypes.WinError(ctypes.get_last_error())
    # the launcher starts the asker and exits first: no ancestor walk from the asker reaches this process
    subprocess.run([sys.executable, str(folder / 'launch.py'), skill, str(folder)], check=True)
else:
    subprocess.Popen([sys.executable, str(folder / 'asker.py'), skill, str(folder)])
(folder / 'started').write_text('')
deadline = time.monotonic() + 60
while not (folder / 'release').exists() and time.monotonic() < deadline:
    time.sleep(0.05)
'''
LAUNCH = r'''
import subprocess, sys
from pathlib import Path
subprocess.Popen([sys.executable, str(Path(sys.argv[2]) / 'asker.py'), sys.argv[1], sys.argv[2]])
'''
ASKER = r'''
import os, sys, time, traceback
from pathlib import Path
skill, folder = sys.argv[1], Path(sys.argv[2])
sys.path.insert(0, skill)


def wait_for(name):
    deadline = time.monotonic() + 60
    while not (folder / name).exists():
        if time.monotonic() > deadline:
            sys.exit(0)
        time.sleep(0.05)


def answer(name, ask):
    try:
        text = ask()
    except Exception:
        text = traceback.format_exc()
    (folder / (name + '.tmp')).write_text(text)
    os.replace(folder / (name + '.tmp'), folder / name)


import sessions_pi_identity as identity
wait_for('started')
holder = int((folder / 'holder').read_text())
answer('before', lambda: f'{identity.pi_worker_caller({})} {holder in identity._ancestor_pids()}')
wait_for('holder-gone')
answer('after', lambda: str(identity.pi_worker_caller({})))
'''


def read_when_there(path: Path, holder: subprocess.Popen) -> str:
    deadline = time.monotonic() + 60
    while not path.exists():
        assert time.monotonic() < deadline, f'no {path.name} within 60 s'
        if holder.poll() is not None and path.name == 'before':
            pytest.fail('the holder ended early: ' + (path.parent / 'holder.err').read_text(errors='replace'))
        time.sleep(0.05)
    return path.read_text()


@pytest.mark.skipif(sys.platform != 'win32', reason='the named mutex and the Job Object are Windows kernel objects')
@pytest.mark.parametrize('case', ['child', 'orphan'])
def test_real_mutex_round_trip(tmp_path, case):
    """`child`: the asker runs below the holder (the ancestor walk finds it). `orphan`: the asker's parent exited and
    the holder's Job Object holds the asker (the job's member list finds it). Holder gone -> the same asker is no
    worker."""
    ancestors, members, mark_at = REAL_SEAMS
    if identity.pi_worker_caller({}, ancestors, members, mark_at):
        pytest.skip('a Pi worker runs these tests: every process here carries its mark')
    if case == 'orphan' and sys.prefix != sys.base_prefix:
        pytest.skip('venv redirector nests its own Job Object: the holder job no longer lists the orphan (known limit)')
    for name, text in (('holder.py', HOLDER), ('launch.py', LAUNCH), ('asker.py', ASKER)):
        (tmp_path / name).write_text(text, encoding='utf-8')
    with open(tmp_path / 'holder.err', 'wb') as errors:
        holder = subprocess.Popen([sys.executable, str(tmp_path / 'holder.py'), str(SKILL), str(tmp_path), case],
                                  stdout=subprocess.DEVNULL, stderr=errors, creationflags=NO_WINDOW)
    try:
        expected = 'True True' if case == 'child' else 'True False'  # worker; holder on the asker's ancestor chain
        assert read_when_there(tmp_path / 'before', holder) == expected
        holder_pid = int((tmp_path / 'holder').read_text())  # under a venv, holder.pid is its redirector's
        assert mark_at(holder_pid)
        (tmp_path / 'release').write_text('')
        holder.wait(timeout=30)
        assert not mark_at(holder_pid)
        (tmp_path / 'holder-gone').write_text('')
        assert read_when_there(tmp_path / 'after', holder) == 'False'
    finally:
        if holder.poll() is None:
            holder.kill()
        (tmp_path / 'release').write_text('')
        (tmp_path / 'started').write_text('')
        (tmp_path / 'holder-gone').write_text('')
