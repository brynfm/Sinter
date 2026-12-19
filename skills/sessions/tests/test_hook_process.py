"""outside_hook_process: the process identity code Claude rows and Pi hooks share (j350 T1: moved from sessions_base)."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import outside_hook_core as core
import outside_hook_process as process
import sessions
import sessions_base
from helpers import WINDOWS, patch_all
from outside_hook_process import State
from test_liveness import FakeKernel32

SKILL = Path(__file__).resolve().parents[1] / 'skill'
# Pi's install: these side by side in <Pi agent dir>/extensions/sinter-session/ (sessions_pi_session_install)
HOOK_COPIES = (SKILL / 'pi' / 'pi_session_hook.py', SKILL / 'pi' / 'pi_session_snapshot.py',
               SKILL / 'pi' / 'pi_budget_start.py',
               SKILL / 'outside_hook_core.py', SKILL / 'outside_hook_paths.py', SKILL / 'outside_hook_cost.py', SKILL / 'outside_hook_plan.py', SKILL / 'outside_hook_process.py',
               SKILL / 'outside_hook_privacy.py')
FLAGS = sessions_base.NO_WINDOW if sys.platform == 'win32' else 0
SESSION = '3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'
# run with `python -I` in the copy folder: the top-level modules importing the hook adds beside the standard library
# (`before` taken first: site's own imports left out)
NEW_MODULES = (
    'import sys\n'
    'before = set(sys.modules)\n'
    'import importlib.util\n'
    "spec = importlib.util.spec_from_file_location('pi_session_hook', sys.argv[1])\n"
    'module = importlib.util.module_from_spec(spec)\n'
    "sys.modules['pi_session_hook'] = module\n"
    'spec.loader.exec_module(module)\n'
    "new = {name.split('.')[0] for name in set(sys.modules) - before} - {'__main__'}\n"
    "print(' '.join(sorted(new - set(sys.stdlib_module_names))))\n")

MOVED = ('State', 'process_state', 'process_creation_time', '_kernel32', '_creation_filetime', '_windows_state',
         '_stat_fields', '_posix_state', '_ps_start', '_darwin_state', '_linux_state', '_read_proc', '_lstart_seconds',
         '_int_or_none', 'PROCESS_QUERY_LIMITED_INFORMATION', 'STILL_ACTIVE', 'ERROR_INVALID_PARAMETER',
         'FILETIME_PER_SECOND', 'PS_SECONDS', 'LSTART_FORMAT')


def one_start_later_by_two_seconds(created: int) -> int | None:
    """Two seconds after `created`, in the platform's unit; None where the unit is not pinned."""
    if sys.platform == 'win32':
        return created + 2 * process.FILETIME_PER_SECOND
    if sys.platform.startswith('linux'):
        return created + 2 * os.sysconf('SC_CLK_TCK')
    if sys.platform == 'darwin':
        return created + 2
    return None


def test_process_module_parity():
    for name in MOVED:
        assert getattr(sessions_base, name) is getattr(process, name), name
    parts = list(sessions._PARTS)
    assert parts.index(process) < parts.index(sessions_base)
    created = process.process_creation_time(os.getpid())
    if created is not None:
        assert process.process_state(os.getpid(), created) is State.RUNNING
        later = one_start_later_by_two_seconds(created)
        if later is not None:
            assert process.process_state(os.getpid(), later) is State.GONE
    child = subprocess.Popen([sys.executable, '-c', 'pass'])
    child.wait()
    assert process.process_state(child.pid, None) is State.GONE


@WINDOWS
def test_access_denied_unverified(monkeypatch):
    kernel32 = FakeKernel32(open_error=5)
    script = lambda: kernel32
    patch_all(monkeypatch, '_kernel32', script)
    assert process._kernel32 is script
    assert process.process_state(4242, None) is State.UNVERIFIED


PID_TEXTS = {'plain': ('4242', 4242), 'leading zeros': ('0' * 5000 + '4242', 4242), 'long': ('9' * 5000, None),
             'letter': ('42x', None), 'superscript': (chr(0xB2), None),
             'arabic-indic': (chr(0x664) + chr(0x662), None), 'zero': ('0', None), 'empty': ('', None),
             'none': (None, None), 'space': (' 42', None), 'newline': ('42' + chr(10), None), 'minus': ('-42', None),
             'plus': ('+42', None), 'not text': (42, None)}


@pytest.mark.parametrize('text, pid', PID_TEXTS.values(), ids=PID_TEXTS.keys())
def test_pid_from_text(text, pid):
    """A pid from env text: ASCII digits only (int() takes other scripts' digits), above 0."""
    assert process.pid_from_text(text) == pid


def test_pid_from_text_within_pid_t():
    """pid_t's top: past it os.kill overflows on POSIX, and ctypes cuts a Windows id to 32 bits (another process)."""
    assert process.PID_MOST == 2 ** 31 - 1
    assert process.pid_from_text(str(process.PID_MOST)) == process.PID_MOST
    assert process.pid_from_text(str(process.PID_MOST + 1)) is None
    assert process.pid_from_text(str(2 ** 32 + 4)) is None  # a DWORD cut would read pid 4


def test_hook_process_isolated(tmp_path):
    """Pi's install folder (hook, core, cost, process side by side) under `python -I`: a turn answers one JSON line
    and lists the calling process; importing the hook loads nothing but those four beside the standard library."""
    folder = tmp_path / 'sinter-session'
    folder.mkdir()
    for source in HOOK_COPIES:
        shutil.copy2(source, folder / source.name)
    project = tmp_path / 'project'
    (project / '.claude' / 'rules').mkdir(parents=True)
    (project / '.claude' / 'rules' / 'sessions.md').write_text('rules\n', encoding='utf-8')
    home, state = tmp_path / 'home', tmp_path / 'pi-state'
    env = {**os.environ, 'SINTER_PI_STATE': str(state), 'HOME': str(home), 'USERPROFILE': str(home),
           'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), 'PI_CODING_AGENT_DIR': str(tmp_path / 'agent'),
           'TEMP': str(tmp_path), 'TMP': str(tmp_path), 'TMPDIR': str(tmp_path), core.PI_PID_ENV: str(os.getpid())}
    done = subprocess.run([sys.executable, '-I', 'pi_session_hook.py', 'turn', SESSION, str(project),
                           str(tmp_path / 'no-file-yet.jsonl')], capture_output=True, text=True, env=env, cwd=folder,
                          timeout=60, creationflags=FLAGS)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert len(lines) == 1 and json.loads(lines[0])['rowId'] == core.row_id(SESSION, core.PI_PREFIX)
    data = json.loads(core.state_file(state, core.row_id(SESSION, core.PI_PREFIX)).read_text(encoding='utf-8'))
    assert [each[core.PROCESS_PID] for each in data[core.KEY_PROCESSES]] == [os.getpid()]
    probe = subprocess.run([sys.executable, '-I', '-c', NEW_MODULES, str(folder / 'pi_session_hook.py')],
                           capture_output=True, text=True, env=env, cwd=folder, timeout=60, creationflags=FLAGS)
    assert probe.returncode == 0, probe.stderr
    assert set(probe.stdout.split()) == {'outside_hook_core', 'outside_hook_paths', 'outside_hook_cost',
                                         'outside_hook_plan', 'outside_hook_process', 'pi_session_hook',
                                         'pi_session_snapshot', 'pi_budget_start'}
    # j750: a start in the installed layout finds the privacy module beside the hook and warns by count
    (project / '.claude' / 'privacy.json').write_text(json.dumps({'private': [{'path': 'Someone/**',
                                                                             'level': 'personal'}]}), encoding='utf-8')
    started = subprocess.run([sys.executable, '-I', 'pi_session_hook.py', 'start', SESSION, str(project),
                              str(tmp_path / 'no-file-yet.jsonl')], capture_output=True, text=True, env=env, cwd=folder,
                             timeout=60, creationflags=FLAGS)
    assert started.returncode == 0, started.stderr
    warned = [line for line in json.loads(started.stdout.splitlines()[0])['lines'] if 'privacy' in line]
    assert warned == ['Sinter: private files here: 1 privacy mark at personal or above (the `private` list in '
                      '.claude/privacy.json). This chat has no read check on them yet: do not open, print or search '
                      'inside the files they cover.']
