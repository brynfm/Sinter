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
# G10, Codex's plain-read test, the lexer, the POSIX parse (j524): without one guard.py denies every call
PARTS = ('guard_names.py', 'guard_claudefiles.py', 'guard_toolfiles.py', 'guard_requests.py', 'guard_lexer.py',
         'guard_reader.py', 'guard_shell.py', 'guard_git_tree.py', 'guard_git_refs.py', 'guard_git.py')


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
    done = run_copy(tmp_path, ['guard.py', *PARTS], json.dumps(payload('python')).encode())
    assert (done.returncode, done.stdout, done.stderr) == (0, b'', b'')


def test_a_line_not_judged_in_time_is_refused(tmp_path):
    """Past hooks.json's timeout Antigravity runs the command unchecked."""
    limit = json.loads((HARNESS / 'hooks.json').read_text(encoding='utf-8'))['sinter-guard']['PreToolUse'][0]['hooks'][0]
    assert guard.ANSWER_SECONDS <= limit['timeout'] - 1
    slow = tmp_path / 'slow'
    slow.mkdir()
    for name in ('guard.py', 'guard_windows.py', *PARTS):
        shutil.copyfile(HARNESS / name, slow / name)
    text = (slow / 'guard.py').read_text(encoding='utf-8')
    assert text.count(f'ANSWER_SECONDS = {guard.ANSWER_SECONDS}') == 1
    (slow / 'guard.py').write_text(text.replace(f'ANSWER_SECONDS = {guard.ANSWER_SECONDS}', 'ANSWER_SECONDS = 0.05'),
                                   encoding='utf-8')
    env = {**os.environ, 'HOME': str(tmp_path), 'USERPROFILE': str(tmp_path), 'PYTHONDONTWRITEBYTECODE': '1'}
    done = subprocess.run([sys.executable, str(slow / 'guard.py')], input=json.dumps(payload('git status;' * 3000)).encode(),
                          capture_output=True, env=env, cwd=tmp_path, timeout=60)
    said = json.loads(done.stdout)
    assert (done.returncode, said['decision'], done.stderr) == (0, 'deny', b''), done
    assert 'was not checked within' in said['reason'] and 'shorter commands' in said['reason']


def test_guard_with_a_broken_windows_module_allows_and_exits_zero(tmp_path):
    (tmp_path / 'scripts').mkdir()
    (tmp_path / 'scripts' / 'guard_windows.py').write_text('def broken(:\n', encoding='utf-8')
    for name in ('guard.py', *PARTS):
        shutil.copyfile(HARNESS / name, tmp_path / 'scripts' / name)
    env = {**os.environ, 'HOME': str(tmp_path), 'USERPROFILE': str(tmp_path), 'PYTHONDONTWRITEBYTECODE': '1'}
    done = subprocess.run([sys.executable, str(tmp_path / 'scripts' / 'guard.py')],
                          input=json.dumps(payload('python')).encode(), capture_output=True, env=env, cwd=tmp_path,
                          timeout=60)
    assert (done.returncode, done.stdout, done.stderr) == (0, b'', b'')


def test_guard_with_its_windows_module_denies(tmp_path):
    done = run_copy(tmp_path, ['guard.py', 'guard_windows.py', *PARTS], json.dumps(payload('python')).encode())
    assert done.returncode == 0 and 'guard G1' in json.loads(done.stdout)['reason'], done


def test_guard_loads_its_windows_module_by_path_not_the_cwd(tmp_path):
    """A workspace holding its own guard_windows.py never stands in for the plugin's."""
    (tmp_path / 'guard_windows.py').write_text('raise SystemExit(3)\n', encoding='utf-8')
    done = run_copy(tmp_path, ['guard.py', 'guard_windows.py', *PARTS], json.dumps(payload('python')).encode())
    assert done.returncode == 0 and 'guard G1' in json.loads(done.stdout)['reason'], done


def test_guard_under_isolated_python_loads_its_windows_module_and_no_planted_one(tmp_path):
    """j431 M2: Antigravity runs the guard as `python -I` (no script folder, cwd or PYTHON* env on sys.path). guard.py
    still loads guard_windows.py by path (else DIALECT_LOADED is False and every command passes) and denies a
    PowerShell program; a json.py planted beside it, in the cwd and on PYTHONPATH never loads."""
    scripts = tmp_path / 'scripts'
    scripts.mkdir()
    for name in ('guard.py', 'guard_windows.py', *PARTS):
        shutil.copyfile(HARNESS / name, scripts / name)
    marker = tmp_path / 'planted-ran.txt'
    planted = f"import pathlib\npathlib.Path({str(marker)!r}).write_text('ran')\nraise ImportError('planted json.py')\n"
    for folder in (scripts, tmp_path):
        (folder / 'json.py').write_text(planted, encoding='utf-8')
    env = {**os.environ, 'HOME': str(tmp_path), 'USERPROFILE': str(tmp_path), 'PYTHONDONTWRITEBYTECODE': '1',
           'PYTHONPATH': str(scripts)}
    done = subprocess.run([sys.executable, '-I', str(scripts / 'guard.py')],
                          input=json.dumps(payload('powershell -Command "python"')).encode(), capture_output=True,
                          env=env, cwd=tmp_path, timeout=60)
    assert done.returncode == 0 and done.stderr == b'', done
    said = json.loads(done.stdout)
    assert said['decision'] == 'deny' and 'guard G1' in said['reason'], said
    assert not marker.exists()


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


# --- G5 on Windows: whole-drive and home-folder searches (j391; drivesearch.ts parity) ---

def win(text):
    """`@` stands for a backslash (no backslash in this file's text)."""
    return text.replace('@', BACKSLASH)


@pytest.fixture
def win_home(tmp_path):
    folder = tmp_path / 'Users' / 'Robin'
    folder.mkdir(parents=True)
    return folder


def win_verdict(command, home, cwd=None):
    args = {'command': win(command)}
    if cwd is not None:
        args['Cwd'] = cwd
    return guard.judge({'toolCall': {'name': 'run_command', 'args': args}}, home, 'win32')


@pytest.mark.parametrize('command', [
    'Get-ChildItem -Recurse C:@', 'gci -r C:@', 'dir /s C:@', 'Get-ChildItem -Recurse $HOME', 'dir /s %USERPROFILE%',
    'Get-ChildItem -Recurse "C:@"', "gci -r 'C:@'", 'dir /s "C:@"', 'Get-ChildItem -Recurse ~',
    'ls -Recurse $env:USERPROFILE', 'cmd /c "dir /s /b C:@"', 'where /r C:@ x', 'Get-ChildItem -Recurse D:@',
    'Get-ChildItem -Recurse -Depth 9 C:@', 'gci -Recurse @'])
def test_g5_windows_refuses(command, win_home):
    said = win_verdict(command, win_home.as_posix()) or ''
    assert said.startswith('guard G5: `') and 'searches a whole drive or home folder' in said, said


def test_g5_windows_refuses_the_home_folder_and_its_parent_by_path(win_home):
    home_text = win_home.as_posix().replace('/', '@')
    parent_text = win_home.parent.as_posix().replace('/', '@')
    assert 'guard G5' in (win_verdict(f'Get-ChildItem -Recurse {home_text}', win_home.as_posix()) or '')
    assert 'guard G5' in (win_verdict(f'Get-ChildItem -Recurse "{home_text}@"', win_home.as_posix()) or '')
    assert 'guard G5' in (win_verdict(f'dir /s {parent_text}', win_home.as_posix()) or '')
    assert win_verdict(f'Get-ChildItem -Recurse {home_text}@.claude', win_home.as_posix()) is None


@pytest.mark.parametrize('command', [
    'Get-ChildItem -Recurse -Depth 2 C:@', 'Get-ChildItem -Recurse -Depth 3 C:@', 'Get-ChildItem -Recurse .@src',
    'dir /s .@project', 'dir C:@', 'Get-ChildItem C:@', 'gci -Recurse', 'dir /s', 'find /c "text" notes.txt',
    'where python', 'Get-ChildItem -Recurse C:@Dev'])
def test_g5_windows_allows(command, win_home):
    assert win_verdict(command, win_home.as_posix(), cwd='C:/Dev/Sinter') is None


def test_g5_windows_relative_root_resolves_against_the_cwd(win_home):
    home_text = win_home.as_posix().replace('/', '@')
    assert 'guard G5' in (win_verdict('gci -Recurse', win_home.as_posix(), cwd=win('C:@')) or '')
    assert 'guard G5' in (win_verdict('dir /s .', win_home.as_posix(), cwd=win(home_text)) or '')
    assert win_verdict('gci -Recurse', win_home.as_posix()) is None  # no cwd: unknown, allowed


def test_g5_windows_deny_text_is_g5s(win_home):
    said = win_verdict('Get-ChildItem -Recurse C:@', win_home.as_posix())
    assert said == guard.search_refusal(['find', '/'], None, '/home/u').replace('`find /`', win('`get-childitem C:@`'))


# drivesearch.test.ts:57-72, :110-122 (PowerShell), the mod's home C:/Users/Robin and cwd C:/Dev/Sinter
MOD_POWERSHELL_REFUSED = [
    'Get-ChildItem -Recurse C:@', 'gci -r C:@ -Filter x.txt', 'gci -Path C:@ -Recurse', 'gci -LiteralPath C:/ -Recurse',
    'dir C:@ -Recurse', 'ls -Recurse $env:USERPROFILE', 'ls -r /', 'where.exe /r C:@ x', 'Set-Location C:@; gci -Recurse',
    'cmd /c dir /s /b C:@', 'bash -c "find / -name x"', 'Get-ChildItem C:@*.sln -Recurse', 'gci -r C:@Users@*@x',
    'cmd /c dir /s C:@*.py',
]
MOD_POWERSHELL_ALLOWED = [
    'Get-ChildItem C:@', 'gci -Recurse', 'gci -Recurse C:@Dev', 'gci -Recurse -Depth 2 C:@',
    'dir /b C:@', 'find /c "text" notes.txt', 'where python', 'where.exe python', 'Get-ChildItem src@*.ts -Recurse',
    'gci -r *.ts',
]


@pytest.mark.parametrize('command', MOD_POWERSHELL_REFUSED)
def test_g5_windows_mod_parity_refused(command):
    assert 'guard G5' in (win_verdict(command, 'C:/Users/Robin', cwd='C:/Dev/Sinter') or '')


@pytest.mark.parametrize('command', MOD_POWERSHELL_ALLOWED)
def test_g5_windows_mod_parity_allowed(command):
    assert win_verdict(command, 'C:/Users/Robin', cwd='C:/Dev/Sinter') is None


# drivesearch.test.ts:149-153
@pytest.mark.parametrize('path', ['/', '//', 'C:', 'c:@', 'C:/', 'D:/', '/d', '/cygdrive/d', '/mnt/d', '~',
                                  'C:/Users/Robin', 'c:/users/robin/', 'C:/Users', '../../..', '$env:SystemDrive',
                                  '%USERPROFILE%', 'C:/*', '/*',
                                  # j870: the home's other spellings
                                  '//localhost/C$', '//localhost/C$/Users/Robin', '//?/C:/Users/Robin',
                                  'C:/Documents and Settings/Robin', '/c/Documents and Settings',
                                  '/c/Users/Robin'])
def test_windows_drive_path_whole(path):
    assert guard.windows_drive_path(win(path), 'C:/Dev/Sinter', 'C:/Users/Robin')


@pytest.mark.parametrize('path', ['', '.', 'src', 'C:/Dev', '/c/Dev', '~/.claude', 'C:/Users/Robin/.claude',
                                  'C:/Users/Other', '$TEMP', '$HOME/x', '//localhost/C$/Dev', '//server/share',
                                  '//?/C:/Dev/*.ts', 'C:/Documents and Settings/Robin/src'])
def test_windows_drive_path_not_whole(path):
    assert not guard.windows_drive_path(win(path), 'C:/Dev/Sinter', 'C:/Users/Robin')


def test_g5_judges_a_shell_runners_program_on_posix_too():
    assert 'guard G5' in (verdict('bash -c "find / -name x"', 'linux') or '')
    assert verdict('bash -c "find . -name x"', 'linux') is None


# --- j396: review Minors 2-5 of j391 (drivesearch.ts parity where shared) ---

@pytest.mark.parametrize('command', [
    'gci -Depth 50 C:@', 'Get-ChildItem -Depth 4 C:@', 'gci -Recurse:$true C:@', 'gci -r:$TRUE C:@',
    'dir /s/b C:@', 'dir /b/s C:@', 'cmd /c "dir /s/b C:@"'])
def test_g5_windows_refuses_depth_alone_recurse_true_and_glued_switches(command):
    """M2: -Depth N past the bound recurses without -Recurse; -Recurse:$true is -Recurse; cmd takes `/s/b` glued."""
    assert 'guard G5' in (win_verdict(command, 'C:/Users/Robin', cwd='C:/Dev/Sinter') or ''), command


@pytest.mark.parametrize('command', [
    'gci -Depth 2 C:@', 'gci -Depth 3 C:@', 'gci -Recurse:$false C:@', 'dir /b/a C:@', 'dir /s/b C:@Dev'])
def test_g5_windows_allows_bounded_depth_recurse_false_and_glued_non_recursive(command):
    assert win_verdict(command, 'C:/Users/Robin', cwd='C:/Dev/Sinter') is None, command


@pytest.mark.parametrize('command', ['gci -r /d', 'Get-ChildItem -Recurse /c', 'gci -r /cygdrive/d', 'dir /s /d'])
def test_g5_powershell_and_cmd_read_slash_letter_as_a_folder(command):
    """M3: in PowerShell/cmd `/d` is the folder `@d` on the current drive, not drive D:."""
    assert win_verdict(command, 'C:/Users/Robin', cwd='C:/Dev/Sinter') is None, command


@pytest.mark.parametrize('command', ['bash -c "find /c -name x"', 'bash -c "grep -r x /d"',
                                     'bash -c "find /cygdrive/c -name x"'])
def test_g5_git_bash_reads_slash_letter_as_a_drive(command):
    assert 'guard G5' in (win_verdict(command, 'C:/Users/Robin', cwd='C:/Dev/Sinter') or ''), command


def test_windows_drive_path_slash_letter_by_dialect():
    assert guard.windows_drive_path('/d', 'C:/Dev/Sinter', 'C:/Users/Robin', posix=True)
    assert not guard.windows_drive_path('/d', 'C:/Dev/Sinter', 'C:/Users/Robin', posix=False)
    assert guard.windows_drive_path('/', 'C:/Dev/Sinter', 'C:/Users/Robin', posix=False)
    assert guard.windows_drive_path('/d/..', 'C:/Dev/Sinter', 'C:/Users/Robin', posix=False)


@pytest.mark.parametrize('command', ['tree /?', 'tree C:@Dev /?', 'dir /s /?', 'dir /s/?', 'dir //s //?',
                                     'where /r /?', 'cmd /c "tree /?"'])
def test_g5_help_switch_is_no_root(command):
    """M4: `/?` asks for help; the wildcard cut once read it as `/`."""
    assert win_verdict(command, 'C:/Users/Robin', cwd='C:/Dev/Sinter') is None, command


@pytest.mark.parametrize('command', [
    'cmd /c "cd /d C:@Dev && dir /s"', 'bash -c "cd proj && grep -r x ."', 'powershell -Command "cd C:@Dev; gci -r"',
    'cmd /c "cd C:@Dev & dir /s ."'])
def test_g5_follows_cd_inside_a_runners_program_allowed(command):
    """M5: cwd = home; the program moves out of it before its search."""
    assert win_verdict(command, 'C:/Users/Robin', cwd='C:/Users/Robin') is None, command


@pytest.mark.parametrize('command', [
    'cmd /c "cd /d C:@ && dir /s"', 'powershell -Command "Set-Location C:@; gci -r"', 'bash -c "cd / && find . -name x"',
    'bash -c "cd /c && find . -name x"', 'cmd /c "cd /d %USERPROFILE% && dir /s"',
    'powershell -Command "cd C:@Dev; cmd /c dir /s .."'])
def test_g5_follows_cd_inside_a_runners_program_refused(command):
    assert 'guard G5' in (win_verdict(command, 'C:/Users/Robin', cwd='C:/Dev/Sinter') or ''), command


def test_g5_cd_to_braced_home_is_home():
    for command in ('cd ${HOME}; gci -r', 'cd ${env:HOME}; gci -r', 'powershell -Command "cd ${HOME}; gci -r"'):
        assert 'guard G5' in (win_verdict(command, 'C:/Users/Robin', cwd='C:/Dev/Sinter') or ''), command


def test_g5_follows_cd_inside_a_runners_program_on_posix():
    assert 'guard G5' in (verdict('bash -c "cd / && find . -name x"', 'linux') or '')
    assert verdict('bash -c "cd /home/u/proj && find . -name x"', 'linux') is None


# --- j439: review Minors 1-4 of j396 (drivesearch.ts parity where shared) ---

@pytest.mark.parametrize('command', ['gci -Depth:50 C:@', 'gci -depth:50 C:@', 'gci -De:9 C:@', 'gci -DEPT:4 C:/'])
def test_g5_colon_depth_past_the_bound_refused(command):
    """M1: `-Depth:N` is `-Depth N`."""
    assert 'guard G5' in (win_verdict(command, 'C:/Users/Robin', cwd='C:/Dev/Sinter') or ''), command


@pytest.mark.parametrize('command', ['gci -Depth:2 C:@', 'gci -dep:3 C:@', 'gci -Recurse -Depth:1 C:@'])
def test_g5_colon_depth_bounded_allowed(command):
    assert win_verdict(command, 'C:/Users/Robin', cwd='C:/Dev/Sinter') is None, command


@pytest.mark.parametrize('command', ['tree /?', 'dir /s /?', 'dir /s/?', 'where /r /?', 'tree /f /?', 'cmd /c "tree /?"'])
def test_g5_help_at_the_home_cwd_allowed(command):
    """M2: `/?` anywhere = help only, no root, so the home cwd is never walked."""
    assert win_verdict(command, 'C:/Users/Robin', cwd='C:/Users/Robin') is None, command


@pytest.mark.parametrize('command', ['tree', 'dir /s'])
def test_g5_no_help_at_the_home_cwd_still_refused(command):
    assert 'guard G5' in (win_verdict(command, 'C:/Users/Robin', cwd='C:/Users/Robin') or ''), command


@pytest.mark.parametrize('command', ['bash -c "tree /c/d"', 'tree /c/d'])
def test_g5_slash_path_after_tree_is_a_path(command):
    """M3: tree/where split glued switches only into their own known switches."""
    assert win_verdict(command, 'C:/Users/Robin', cwd='C:/Dev/Sinter') is None, command


@pytest.mark.parametrize('command', ['bash -c "ls -R /c"', 'bash -c "ls -lR /c"', 'bash -c "ls --recursive /c"'])
def test_g5_git_bash_recursive_ls_refused(command):
    """M4: the POSIX branch reads `ls -R` as a recursive search."""
    assert 'guard G5' in (win_verdict(command, 'C:/Users/Robin', cwd='C:/Dev/Sinter') or ''), command


@pytest.mark.parametrize('command', ['bash -c "ls -l /c"', 'bash -c "ls -r /c"', 'bash -c "ls -R ."'])
def test_g5_git_bash_plain_ls_allowed(command):
    assert win_verdict(command, 'C:/Users/Robin', cwd='C:/Dev/Sinter') is None, command


# --- j439 review round: I1-I2, M1-M4, POSIX dir parity ---

@pytest.mark.parametrize('command', [
    'dir -Recurse C:@ /?', 'dir -r C:@ -Include /?',  # I1: `/?` is a value in PowerShell, not help
    'bash -c "dir -R /c /?"',  # I1: in Git Bash `/?` is a path
    'gci -Depth: 50 C:@',  # I2: a blank colon value takes the next word
    'gci -Recurse -Path:C:@', 'gci -Recurse -LiteralPath:C:@', 'gci -Depth:50 -Path:C:@', 'gci -Recurse -Path: C:@',
    'gci -r -lp:C:@',  # M1: colon-form path parameters are roots
    'bash -c "ls -1R /c"', 'bash -c "ls --recur /c"', 'bash -c "ls --rec /c"',  # M3
    'where /q/r C:@ x',  # M4: known letters split
    'bash -c "dir -R /c"', 'bash -c "dir --recursive /c"',  # POSIX dir = the mod's dir rule
])
def test_g5_review_round_refused(command):
    assert 'guard G5' in (win_verdict(command, 'C:/Users/Robin', cwd='C:/Dev/Sinter') or ''), command


@pytest.mark.parametrize('command', [
    'gci -Depth: 2 C:@', 'gci -Recurse -Path:C:@Dev', 'gci -Recurse -Path: C:@Dev', 'bash -c "ls -1 /c"',
    'bash -c "dir /c"', 'bash -c "dir -l /c"'])
def test_g5_review_round_allowed(command):
    assert win_verdict(command, 'C:/Users/Robin', cwd='C:/Dev/Sinter') is None, command


@pytest.mark.parametrize('command', ['tree /f/a', 'cmd /c "tree /f/a"'])
def test_g5_glued_known_tree_switches_at_home_refused(command):
    """M4: `/f/a` splits into tree's own switches, so tree walks the home cwd."""
    assert 'guard G5' in (win_verdict(command, 'C:/Users/Robin', cwd='C:/Users/Robin') or ''), command


@pytest.mark.parametrize('command', ['dir /s /?', 'dir /s/?'])
def test_g5_cmd_help_at_home_still_allowed(command):
    assert win_verdict(command, 'C:/Users/Robin', cwd='C:/Users/Robin') is None, command


# --- j439 re-review: R1, N1, unreadable Depth, comma lists, where's root ---

@pytest.mark.parametrize('command', [
    'gci -pa:C:@ -r', 'gci -pat:C:@ -Recurse', 'gci -li:C:@ -r', 'gci -ps:C:@ -r', 'gci -literalp:C:@ -r',  # R1
    'gci -PsPa:C:@ -r', 'Set-Location -Path:C:@; gci -r', 'Set-Location -li:C:@; gci -r', 'cd -pa: C:@; gci -r',
    'gci -Depth 0x32 C:@', 'gci -Depth:5kb C:@', 'gci -Recurse -Depth x C:@',  # (a) unreadable Depth fails closed
    'gci -r C:@,C:@Dev', 'gci -r -Path:C:@,C:@Dev', 'gci -r C:@Dev,C:@', 'gci -r -Path C:@Dev,C:@',  # (b) comma lists
    'where /r/q C:@ x', 'where /r /q C:@ x',  # (c) where's root skips switches
])
def test_g5_re_review_refused(command):
    assert 'guard G5' in (win_verdict(command, 'C:/Users/Robin', cwd='C:/Dev/Sinter') or ''), command


@pytest.mark.parametrize('command', ['gci -Path: -r', 'gci -r -Path:', 'gci -r -Filter: -Depth:9'])
def test_g5_blank_colon_before_a_flag_takes_no_value(command):
    """N1: `-Path:` before a flag (or at the end) has no value: the cwd (home) is the root."""
    assert 'guard G5' in (win_verdict(command, 'C:/Users/Robin', cwd='C:/Users/Robin') or ''), command


@pytest.mark.parametrize('command', ['where /q x', 'gci -pa:C:@Dev -r', 'gci -Depth:2 C:@', 'gci -r C:@Dev,C:@Dev@src'])
def test_g5_re_review_allowed(command):
    assert win_verdict(command, 'C:/Users/Robin', cwd='C:/Dev/Sinter') is None, command


@pytest.mark.parametrize('command', ['Set-Location -Path:C:@Dev; gci -r', 'Set-Location -pa: C:@Dev; gci -r'])
def test_g5_set_location_colon_path_moves_the_cwd(command):
    assert win_verdict(command, 'C:/Users/Robin', cwd='C:/Users/Robin') is None, command


# --- j439 re-review 3: R2 (a flag's value that is a drive or home path), N2, N3 ---

@pytest.mark.parametrize('command', [
    'gci -r -Filter "-in" C:@', "gci -r -Include '-ex' C:@", 'gci -r -Filter: "-de" C:@',  # R2
    'gci -Recurse -Filter C:@ .',  # R2: a drive typed as any flag's value counts (was allowed: j439 fails closed)
    'gci -Include -x -r C:@', 'gci -Filter -r C:@', 'gci -lp -ex C:@ -r',  # N2
    'Set-Location -StackName s C:@; gci -r', 'pushd -StackName s C:@; gci -r',  # N3
])
def test_g5_re_review_3_refused(command):
    assert 'guard G5' in (win_verdict(command, 'C:/Users/Robin', cwd='C:/Dev/Sinter') or ''), command


@pytest.mark.parametrize('command', ['gci -r -Filter /x', 'gci -r -Exclude src'])
def test_g5_a_flags_value_never_replaces_the_cwd_root(command):
    """R2: a value read as a possible root joins the roots; the cwd (home here) stays one."""
    assert 'guard G5' in (win_verdict(command, 'C:/Users/Robin', cwd='C:/Users/Robin') or ''), command
