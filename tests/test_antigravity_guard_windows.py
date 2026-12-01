"""harness/antigravity/guard_windows.py, split from guard.py (j215 final fix pass): the import never makes the hook
exit non-zero (F1), and the plan A ledger's T3-N1..N5. tests/test_antigravity_guard.py stays untouched."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys

import pytest

from helpers import ROOT

HARNESS = ROOT / 'harness' / 'antigravity'
_spec = importlib.util.spec_from_file_location('guard', HARNESS / 'guard.py')
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)
BACKSLASH = chr(92)  # no backslash in this file's text (tool layers halve them)


def payload(command):
    return {'toolCall': {'name': 'run_command', 'args': {'command': command}}}


def verdict(command, platform='win32'):
    return guard.judge(payload(command), '/home/u', platform)


# --- F1: guard.py with no guard_windows.py beside it ---

def run_copy(tmp_path, names, stdin):
    """guard.py run as Antigravity runs it, from a folder holding only `names`; HOME at the temp root."""
    scripts = tmp_path / 'scripts'
    scripts.mkdir()
    for name in names:
        shutil.copyfile(HARNESS / name, scripts / name)
    env = {**os.environ, 'HOME': str(tmp_path), 'USERPROFILE': str(tmp_path), 'PYTHONDONTWRITEBYTECODE': '1'}
    return subprocess.run([sys.executable, str(scripts / 'guard.py')], input=stdin, capture_output=True, env=env,
                          cwd=tmp_path, timeout=60)


def test_guard_without_its_windows_module_allows_and_exits_zero(tmp_path):
    done = run_copy(tmp_path, ['guard.py'], json.dumps(payload('python')).encode())
    assert (done.returncode, done.stdout, done.stderr) == (0, b'', b'')


def test_guard_with_a_broken_windows_module_allows_and_exits_zero(tmp_path):
    (tmp_path / 'scripts').mkdir()
    (tmp_path / 'scripts' / 'guard_windows.py').write_text('def broken(:\n', encoding='utf-8')
    shutil.copyfile(HARNESS / 'guard.py', tmp_path / 'scripts' / 'guard.py')
    env = {**os.environ, 'HOME': str(tmp_path), 'USERPROFILE': str(tmp_path), 'PYTHONDONTWRITEBYTECODE': '1'}
    done = subprocess.run([sys.executable, str(tmp_path / 'scripts' / 'guard.py')],
                          input=json.dumps(payload('python')).encode(), capture_output=True, env=env, cwd=tmp_path,
                          timeout=60)
    assert (done.returncode, done.stdout, done.stderr) == (0, b'', b'')


def test_guard_with_its_windows_module_denies(tmp_path):
    done = run_copy(tmp_path, ['guard.py', 'guard_windows.py'], json.dumps(payload('python')).encode())
    assert done.returncode == 0 and json.loads(done.stdout)['decision'] == 'deny', done


def test_guard_loads_its_windows_module_by_path_not_the_cwd(tmp_path):
    """A workspace holding its own guard_windows.py never stands in for the plugin's."""
    (tmp_path / 'guard_windows.py').write_text('raise SystemExit(3)\n', encoding='utf-8')
    done = run_copy(tmp_path, ['guard.py', 'guard_windows.py'], json.dumps(payload('python')).encode())
    assert done.returncode == 0 and json.loads(done.stdout)['decision'] == 'deny', done


# --- T3-N1: a Windows backslash path to sessions.py inside a POSIX program ---

@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_bash_program_with_a_backslash_sessions_path_is_judged(platform):
    script = BACKSLASH.join(['C:', 'Users', 'u', '.claude', 'skills', 'sessions', 'Sessions.py'])
    text = verdict(f'''bash -c "python '{script}' status"''', platform)
    assert text and 'G7' in text


def test_bash_program_with_a_backslash_path_to_another_script_passes():
    script = BACKSLASH.join(['C:', 'x', 'other.py'])
    assert verdict(f'''bash -c "python '{script}' status"''') is None


# --- T3-N2: `command -v` looks a name up; it runs nothing ---

@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command', ['command -v agy', 'command -v agentapi', 'command -V agy',
                                     'command -v agentapi.exe'])
def test_command_lookup_is_no_call(command, platform):
    assert verdict(command, platform) is None


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command', ['command agy list', 'command agentapi', 'command -p agentapi list'])
def test_command_running_it_still_refused(command, platform):
    assert 'G9' in (verdict(command, platform) or '')


# --- T3-N3: script blocks and Start-Process of the agentapi variable ---

@pytest.mark.parametrize('command', [
    '& { agentapi list }', '& {agentapi list}', '% { agentapi }', 'Get-ChildItem | % { agentapi list }',
    'Get-ChildItem | ForEach-Object { agy run }', '1..2 | ForEach-Object {agentapi}', '& { agentapi; agy }',
    'Start-Process $env:ANTIGRAVITY_AGENTAPI_EXE', 'Start-Process -FilePath $env:ANTIGRAVITY_AGENTAPI_EXE',
    'saps ${env:ANTIGRAVITY_AGENTAPI_EXE} -ArgumentList list'])
def test_script_block_and_start_process_refused(command):
    assert 'G9' in (verdict(command) or '')


@pytest.mark.parametrize('command', [
    '$env:ANTIGRAVITY_AGENTAPI_EXE', 'echo { agentapi }', 'Write-Output "{ agentapi list }"',
    'Set-Content notes.txt "{ agentapi list }"', '& { Get-Date }', '% { $_.Name }'])
def test_script_block_text_and_harmless_blocks_pass(command):
    assert verdict(command) is None


# --- T3-N4: cmd has no `#` comment ---

@pytest.mark.parametrize('command', ['cmd /c "echo #x & agentapi list"', 'cmd /c "#x & agy run"',
                                     'cmd /c "<#x & agentapi list"'])
def test_cmd_program_hash_is_no_comment(command):
    assert 'G9' in (verdict(command) or '')


def test_powershell_hash_is_still_a_comment():
    assert verdict('Get-Date # agentapi list') is None


# --- T3-N5: the program scan slices argv only at a shell word ---

class CountingList(list):
    slices = 0

    def __getitem__(self, key):
        if isinstance(key, slice):
            CountingList.slices += 1
        return super().__getitem__(key)


def test_program_scan_slices_only_at_a_shell_word():
    CountingList.slices = 0
    assert list(guard.windows_programs(CountingList(['echo'] * 2000 + ['pwsh', '-c', 'agentapi']))) == [
        ('agentapi', True)]
    assert CountingList.slices <= 3, CountingList.slices
