"""Windows app execution aliases (WindowsApps): their processes leave the run's Job Object. The worker PATH drops the
alias folder; `pi run` refuses a --test command that starts an alias, before anything is claimed, cloned or spent.
Seams `which`/`lstat` fake an alias on any OS."""
import os
import sys
from types import SimpleNamespace

import pytest

import sessions_pi
import sessions_pi_identity as identity
import sessions_pi_runner as runner
import sessions_pi_state as pi_state
from test_pi_run import Pi, no_launch

ALIAS_FOLDER = r'C:\Users\x\AppData\Local\Microsoft\WindowsApps'
ALIAS_PY = ALIAS_FOLDER + r'\py.exe'
REAL_PYTHON = r'C:\Python313\python.exe'
APPEXECLINK = 0x8000001B  # IO_REPARSE_TAG_APPEXECLINK (stat names it on Windows only)
windows_only = pytest.mark.skipif(sys.platform != 'win32', reason='pi run checks the test command on Windows only')


def fake_lookup(monkeypatch, found, tag):
    """`which` finds `found` (None: nothing); `lstat` of any path reports reparse tag `tag`. Returns the which calls."""
    calls = []
    monkeypatch.setattr(identity, 'which', lambda name, path=None: calls.append((name, path)) or found)
    monkeypatch.setattr(identity, 'lstat', lambda path: SimpleNamespace(st_reparse_tag=tag))
    return calls


@pytest.mark.parametrize('alias', [ALIAS_FOLDER, ALIAS_FOLDER + '\\', f'"{ALIAS_FOLDER}"', f' "{ALIAS_FOLDER}\\" ',
                                   r'c:\USERS\x\appdata\local\MICROSOFT\windowsapps',
                                   'C:/Users/x/AppData/Local/Microsoft/WindowsApps/',
                                   r'%LOCALAPPDATA%\Microsoft\WindowsApps'])
def test_worker_path_drops_alias_folder(monkeypatch, tmp_path, alias):
    monkeypatch.setattr(sys, 'platform', 'win32')
    kept = [r'C:\Program Files\Git\cmd', r'C:\Python313\Scripts', r'C:\Program Files\WindowsApps\Pkg', r'D:\tools']
    path = ';'.join([kept[0], alias, '', kept[1], kept[2], ' ', kept[3]])
    env = identity.worker_env({'PATH': path}, 'run-1', tmp_path)
    assert env['PATH'] == ';'.join(kept)


def test_runner_path_keeps_alias_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, 'platform', 'win32')
    path = ';'.join([r'C:\Program Files\Git\cmd', ALIAS_FOLDER])
    assert identity.runner_env({'PATH': path}, tmp_path)['PATH'] == path


def test_posix_worker_path_untouched(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, 'platform', 'linux')
    path = '/usr/bin::/mnt/c/Users/x/AppData/Local/Microsoft/WindowsApps'
    assert identity.worker_env({'PATH': path}, 'run-1', tmp_path)['PATH'] == path


@pytest.mark.parametrize('command, found, tag, program', [
    ('py -m pytest', ALIAS_PY, APPEXECLINK, 'py'),
    ('py -m pytest', ALIAS_PY, 0, 'py'),  # the alias folder alone is enough
    ('py -m pytest', r'C:\Tools\py.exe', APPEXECLINK, 'py'),  # the reparse tag alone is enough
    (f'"{ALIAS_PY}" -m pytest', None, APPEXECLINK, ALIAS_PY),
    (f'{ALIAS_PY} -m pytest', None, 0, ALIAS_PY),
    (f'"{ALIAS_PY}" -m pytest -k "a', None, APPEXECLINK, ALIAS_PY),  # a later stray quote hides nothing
    ('python -m pytest', REAL_PYTHON, 0, None),
    ('nosuchtool -x', None, APPEXECLINK, None),  # unresolvable: the run fails visibly instead
    ('cd sub && py -m pytest', None, 0, None),  # a shell builtin first
    ('"unbalanced -m pytest', ALIAS_PY, APPEXECLINK, None),  # no program: cmd quotes to the line end
    ('', ALIAS_PY, APPEXECLINK, None),
])
def test_alias_program(monkeypatch, command, found, tag, program):
    monkeypatch.setattr(sys, 'platform', 'win32')
    fake_lookup(monkeypatch, found, tag)
    assert identity.alias_program(command, r'C:\bin') == program


def test_alias_program_lstat_failing_is_no_alias(monkeypatch):
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setattr(identity, 'which', lambda name, path=None: r'C:\Tools\py.exe')

    def missing(path):
        raise FileNotFoundError(path)
    monkeypatch.setattr(identity, 'lstat', missing)
    assert identity.alias_program('py -m pytest', None) is None


def test_alias_program_never_off_windows(monkeypatch):
    monkeypatch.setattr(sys, 'platform', 'linux')
    fake_lookup(monkeypatch, ALIAS_PY, APPEXECLINK)
    assert identity.alias_program('py -m pytest', None) is None
    assert identity.alias_program(f'"{ALIAS_PY}" -m pytest', None) is None


@pytest.fixture
def pi(tmp_path, monkeypatch):
    rig = Pi(tmp_path, monkeypatch)
    yield rig
    rig.finish()


@windows_only
@pytest.mark.parametrize('command, found, program', [('py -m pytest', ALIAS_PY, 'py'),
                                                     (f'"{ALIAS_PY}" -m pytest', None, ALIAS_PY)])
def test_run_refuses_alias_test_command(pi, monkeypatch, capsys, command, found, program):
    calls = fake_lookup(monkeypatch, found, APPEXECLINK)
    monkeypatch.setattr(runner, 'launch', lambda state, run: pytest.fail('launched'))
    monkeypatch.setattr(sessions_pi, 'auth_check', lambda provider: pytest.fail('a Pi start spent'))
    pi.test = command
    capsys.readouterr()
    assert pi.run() == 2
    out = capsys.readouterr().out
    assert sessions_pi.TEST_ALIAS.format(program=program) in out and out.count('\n') == 1, out
    assert calls == ([] if found is None else [(program, os.environ.get('PATH'))])  # the dispatcher's PATH
    runs = pi.state / 'runs'
    assert not (runs.exists() and list(runs.glob('*.json'))) and pi_state.read_ledger(pi.state) == []
    assert not ((pi.state / 'work').exists() and any((pi.state / 'work').iterdir())) and not (pi.state / 'start.lock').exists()


@windows_only
def test_run_goes_on_for_a_real_interpreter(pi, monkeypatch):
    calls = fake_lookup(monkeypatch, REAL_PYTHON, 0)
    monkeypatch.setattr(runner, 'launch', lambda state, run: no_launch(pi, state, run))
    pi.test = 'python -m pytest'
    assert pi.run() == 0 and pi.record()['test'] == 'python -m pytest'
    assert calls == [('python', os.environ.get('PATH'))]
