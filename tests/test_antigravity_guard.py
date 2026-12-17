"""harness/antigravity/guard.py: G1 (python with no program) + G5 (whole-drive or home search), POSIX only (j56 T3).
Case lists ported from mods/guard/tests/rules.test.ts (G1) and drivesearch.test.ts (G5), bash/Linux cases only."""
import importlib.util
import json
import os
import re
import subprocess
import sys

import pytest

import cpu_clock
from growth import GROWTH_BOUND, growth, growth_bound, times
from helpers import ROOT

GUARD_PATH = ROOT / 'harness' / 'antigravity' / 'guard.py'
_spec = importlib.util.spec_from_file_location('guard', GUARD_PATH)
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)


@pytest.fixture
def home(tmp_path):
    folder = tmp_path / 'home'
    folder.mkdir()
    return folder


def payload(command, key='command', **extra):
    return {'toolCall': {'name': 'run_command', 'args': {key: command}}, **extra}


def verdict(command, home, **extra):
    """judge() on a bash command; home as a posix string (never str(path): backslashes break shlex)."""
    return guard.judge(payload(command, **extra), home.as_posix())


def run_main(stdin_text, home, platform='linux'):
    return guard.main(stdin_text, home, platform)


# rules.test.ts:35-42
G1_DENIED = [
    'python', 'python3', 'python3.12', 'pythonw', 'pypy3', 'py', 'py -3', 'python -u', 'python -X utf8',
    'python -i x.py', 'python -i', 'python -', '/usr/bin/python3',
    'ls; python', 'cd x && python3',
    'python > out.txt', 'python 2>&1', 'python 2>/dev/null',  # redirect tokens are not the program
]
# rules.test.ts:57-62
G1_ALLOWED = [
    'python x.py', 'python -c "print(1)"', 'python -m pytest -q', 'python --version', 'python -V', 'python -h',
    'py -0', 'py --list', 'py -3 x.py', 'python -u x.py', 'python -X utf8 x.py', 'python -ccode', 'python -mpytest',
    'python3 -I -c x', 'python -- x.py', 'python -W ignore x.py', 'echo python', 'pip install x', 'pytest -q',
    'echo 1 | python -', 'cat f | python -', 'python - < in.py', 'python -i < f.py',
    "python3 - <<'EOF'\nprint(1)\nEOF",
]
# drivesearch.test.ts:13-47 (bash), :74
G5_DENIED = [
    'find / -name x', 'find ~ -name x', 'find $HOME -name x', 'find "$HOME" -name x', 'find ${HOME} -name x',
    'find /* -name x', 'find -L / -name x', 'find . / -name x', 'find /mnt/c -type f',
    'grep -r foo /', 'grep -rn foo /', 'grep -R foo ~', 'grep --recursive foo ~', 'egrep -r foo /', 'zgrep -r foo /',
    'rg foo /', 'rg foo ~', 'rg --files /', 'rg -e foo /', 'fd x /', 'fdfind x /', 'du /', 'du -sh /', 'tree ~',
    'tree /', 'ls; find / -name x', 'find / 2>/dev/null', 'find / 2>&1 | head',
    'ls -R /', 'ls -lR ~', 'ls --recursive /',  # j439 M4
]
# drivesearch.test.ts:78-102
G5_ALLOWED = [
    'find . -name x', 'find -name x', 'find ../other -name x', 'find / -maxdepth 2 -name x', 'find / -maxdepth 3 -name x',
    'ls /', 'ls -R .', 'ls -l /', 'ls -r /', 'grep foo /etc/hosts', 'grep foo /', 'grep -r / src', 'rg / src', 'rg foo',
    'rg -g "*.ts" foo src', 'fd / src', 'du -sh build', 'du -sh /tmp/x', 'cat /', 'git log --grep / -- .',
    'echo hi > /tmp/x', 'ls 2>/dev/null', 'find /etc -name x',
    'find / -maxdepth 2 > out.txt', 'find ~ -maxdepth 1 >/dev/null', 'find / -maxdepth 2 2>/dev/null',  # T3-M1
]


@pytest.mark.parametrize('command', G1_DENIED)
def test_g1_denies(command, home):
    assert 'guard G1' in (verdict(command, home) or '')


@pytest.mark.parametrize('command', G1_ALLOWED)
def test_g1_allows(command, home):
    assert verdict(command, home) is None


def test_heredoc_stdin_allowed(home):
    assert verdict("python3 - <<'EOF'\nprint(1)\nEOF", home) is None


@pytest.mark.parametrize('command', G5_DENIED)
def test_g5_denies(command, home):
    assert 'guard G5' in (verdict(command, home) or '')


@pytest.mark.parametrize('command', G5_ALLOWED)
def test_g5_allows(command, home):
    assert verdict(command, home) is None


def test_g5_home_and_its_parent_deny(home):
    assert 'guard G5' in verdict(f'find {home.as_posix()} -name x', home)
    assert 'guard G5' in verdict(f'find {home.parent.as_posix()} -name x', home)
    assert 'guard G5' in verdict(f'find {home.as_posix()}/ -name x', home)
    assert verdict(f'find {home.as_posix()}/.cache -name x', home) is None
    assert verdict('find ~/.cache -name x', home) is None


def test_g5_deny_text(home):
    said = verdict('find / -name x', home)
    assert said == (
        'guard G5: `find /` searches a whole drive or home folder. It can run for hours, slows everything on this '
        "machine, and keeps running after the agent that started it is gone. Search the folder the file is in. Sinter's "
        'skills are in ~/.gemini/config/plugins/sinter/skills/<name>.')
    assert 'Glob' not in said and '.claude' not in said


def test_heredoc_body_not_judged(home):
    assert run_main(json.dumps(payload("cat > x.md <<'EOF'\na; find / -name x\nEOF")), home) == ''
    assert run_main(json.dumps(payload("cat > x.md <<'EOF'\npython\nEOF")), home) == ''
    assert run_main(json.dumps(payload("cat <<< 'a; python'")), home) == ''
    assert 'guard G1' in verdict("python; cat <<'EOF'\nx\nEOF", home)  # before the heredoc still judged


@pytest.mark.parametrize('key', ['command', 'CommandLine', 'commandLine', 'cmd'])
def test_arg_key_variants(key, home):
    assert 'guard G1' in guard.judge(payload('python', key=key), home.as_posix())


def test_cwd_from_workspace_paths(home):
    here = payload('find . -name x', workspacePaths=[home.as_posix()])
    assert 'guard G5' in guard.judge(here, home.as_posix())
    assert guard.judge(payload('find . -name x', workspacePaths=[home.as_posix() + '/proj']), home.as_posix()) is None
    assert guard.judge(payload('find . -name x'), home.as_posix()) is None  # no cwd: relative root unknown


def test_cwd_from_args(home):
    args_cwd = {'toolCall': {'name': 'run_command', 'args': {'command': 'find . -name x', 'Cwd': home.as_posix()}}}
    assert 'guard G5' in guard.judge(args_cwd, home.as_posix())
    args_cwd['toolCall']['args'] = {'cmd': 'rg foo', 'cwd': home.as_posix()}
    assert 'guard G5' in guard.judge(args_cwd, home.as_posix())


def test_command_of_shapes():
    assert guard.command_of({'toolCall': {'args': {'command': 'ls'}}, 'workspacePaths': ['/w']}) == ('ls', '/w')
    assert guard.command_of({'toolCall': {'args': {'cmd': 'ls', 'Cwd': '/c'}}}) == ('ls', '/c')
    for other in (None, 5, [], {}, {'toolCall': 5}, {'toolCall': {}}, {'toolCall': {'args': {'command': 5}}},
                  {'toolCall': {'args': {'other': 'ls'}}}):
        assert guard.command_of(other) is None


def test_segments():
    assert guard.segments('ls; python x && echo 1 || cat | wc') == [
        (['ls'], False), (['python', 'x'], False), (['echo', '1'], False), (['cat'], False), (['wc'], True)]
    assert guard.segments('python - < in.py') == [(['python', '-'], True)]
    assert guard.segments('python 2>&1 > out') == [(['python'], False)]
    assert guard.segments('find / -maxdepth 2 > out.txt') == [(['find', '/', '-maxdepth', '2'], False)]
    assert guard.segments('echo 2 >x 1>y') == [(['echo', '2'], False)]
    assert guard.segments("cat > x <<'EOF'\na; b\nEOF") == [(['cat'], True)]
    assert guard.segments('python "unclosed') is None
    assert guard.segments('') == []


def test_unparsable_command_allowed(home):
    assert verdict('python "unclosed', home) is None
    assert run_main(json.dumps(payload('python "unclosed')), home) == ''


@pytest.mark.parametrize('stdin_text', [
    'not json', '{}', '[]', '', json.dumps({'toolCall': {'args': {'command': 5}}}),
])
def test_malformed_stdin_no_output(stdin_text, home):
    assert run_main(stdin_text, home) == ''


def test_no_objection_empty_stdout(home):
    assert run_main(json.dumps(payload('ls -la')), home) == ''


def test_deny_json_shape(home):
    out = json.loads(run_main(json.dumps(payload('python')), home))
    assert set(out) == {'decision', 'reason'}
    assert out['decision'] == 'deny'
    assert out['reason'] == (
        'guard G1: `python` starts Python with no program. A tool call has no console, so Python\'s prompt prints '
        'errors without end (one such call wrote 266 GB). Give it a program: `python -c "..."`, '
        '`python -m <module>`, a script file, or a heredoc on stdin (`python - <<\'EOF\'`).')
    interactive = json.loads(run_main(json.dumps(payload('python -i x.py')), home))['reason']
    assert 'starts Python with its interactive prompt (-i).' in interactive
    assert '`python -i x.py`' in interactive


def test_g1_shown_is_cut_to_60_chars(home):
    said = verdict('python -i ' + 'x' * 100, home)
    assert '`' + ('python -i ' + 'x' * 100)[:60] + '`' in said


def test_windows_judges_through_main(home):
    """The win32 branch of main() judges with the Windows rules (it once allowed everything)."""
    out = json.loads(run_main(json.dumps(payload('python')), home, platform='win32'))
    assert out['decision'] == 'deny' and 'guard G1' in out['reason']
    assert run_main(json.dumps(payload('python -c "print(1)"')), home, platform='win32') == ''


def test_opt_in_log(home):
    text = json.dumps(payload('ls'), indent=2) + '\r'  # raw newlines and CR stripped: one valid JSON line
    log = home / '.gemini' / 'sinter' / 'guard-stdin.jsonl'
    run_main(text, home)
    assert not log.exists()
    (home / '.gemini' / 'sinter').mkdir(parents=True)
    (home / '.gemini' / 'sinter' / 'guard-log').write_text('')
    run_main(text, home)
    run_main('x', home)
    lines = log.read_bytes().split(b'\n')
    assert lines[-1] == b'' and len(lines) == 3
    assert lines[0].decode() == text.replace('\r', '').replace('\n', '')
    assert json.loads(lines[0]) == payload('ls')
    assert lines[1] == b'x'


def test_script_exit_zero_on_garbage(tmp_path):
    env = {**os.environ, 'HOME': str(tmp_path), 'USERPROFILE': str(tmp_path)}
    done = subprocess.run([sys.executable, str(GUARD_PATH)], input=b'garbage', capture_output=True, env=env)
    assert done.returncode == 0 and done.stdout == b''


def test_script_denies_through_stdin(tmp_path):
    env = {**os.environ, 'HOME': str(tmp_path), 'USERPROFILE': str(tmp_path)}
    done = subprocess.run([sys.executable, str(GUARD_PATH)], input=json.dumps(payload('python')).encode(),
                          capture_output=True, env=env)
    assert done.returncode == 0
    assert json.loads(done.stdout)['decision'] == 'deny'  # every platform judges (Windows rules on win32)


@pytest.mark.parametrize('raw', [b'[' * 200000, b'{"toolCall": {"args": {"command": "ls"}}, "x": "\xff\xfe"}',
                                 b'\xff'], ids=['deep-json', 'bad-utf8-in-a-string', 'bad-utf8-only'])
def test_hook_output_never_raises(raw, home):
    """T3-M4: RecursionError from json.loads and undecodable bytes end in no output, never a traceback."""
    assert guard.hook_output(raw, home, 'linux') == ''


def test_hook_output_judges_a_payload_with_bad_utf8(home):
    raw = b'{"toolCall": {"args": {"command": "python"}}, "x": "\xff"}'
    assert json.loads(guard.hook_output(raw, home, 'linux'))['decision'] == 'deny'


# --- j58 T9: the inbox verbs of sessions.py + session-identity env changes (G7, G8) ---

SESSIONS = '~/.claude/skills/sessions/sessions.py'
ENV_DENIED = [
    'export CLAUDE_PID=1', 'export CLAUDE_CODE_SESSION_ID=abc', 'export CLAUDE_PID', 'unset CLAUDE_PID',
    'unset CLAUDE_CODE_SESSION_ID', 'env -u CLAUDE_PID ls', 'env -uCLAUDE_PID ls', 'env --unset=CLAUDE_PID ls',
    'env CLAUDE_PID=1 ls', 'CLAUDE_PID=1 ls', 'CLAUDE_CODE_SESSION_ID=x python3 y.py', 'ls; export CLAUDE_PID=1',
    'export CLAUDE_PID=1; python3 sessions.py inbox --external a:b', 'export A=1 CLAUDE_PID=2',
    "bash -c 'export CLAUDE_PID=1'", 'eval "export CLAUDE_PID=1"', "sh -c 'CLAUDE_CODE_SESSION_ID=x ls'",
    # int("1 ") == 1: a padded value is a working forged id, so a space in the value never exempts these
    'export CLAUDE_PID="1 "', 'export CLAUDE_PID=" 1"', 'declare -x CLAUDE_CODE_SESSION_ID="abc "',
    'export A=1 CLAUDE_PID="2 "', 'env CLAUDE_PID="1 " python3 sessions.py inbox --external a:b',
    'echo "export CLAUDE_PID=1" | sh', "su -c 'export CLAUDE_PID=1'", 'env -S "CLAUDE_PID=1 ls"',
    f'CLAUDE_PID=1 python3 {SESSIONS} inbox --external a:b',
]
ENV_ALLOWED = [
    'export A=1', 'unset B', 'env -u A ls', 'echo CLAUDE_PID', 'echo $CLAUDE_PID', 'export MYCLAUDE_PID=1',
    'git commit -m "fix: export CLAUDE_PID=1 handling"', 'git commit -m "CLAUDE_PID=1 is documented"',
    'grep "CLAUDE_PID=1 x" file', 'echo "export CLAUDE_CODE_SESSION_ID=x"',
]
VERB_ALLOWED = [
    'python3 sessions.py inbox --external a:b', f'python3 {SESSIONS} inbox --external a:b --peek',
    f'python3 {SESSIONS} inbox', f'python3 {SESSIONS} send --external a:b --to s1 --text hi',
    f'python3 {SESSIONS} send --to s1 --external=a:b --text-file x.txt', f'python3 {SESSIONS} external',
    f'python3 {SESSIONS} external -h', f'python3 {SESSIONS} -h', f'python3 {SESSIONS} inbox -h',
    'cat sessions.py', 'python3 other.py job j3 done', 'echo "python3 sessions.py job j3 done"',
    'git add skills/sessions/skill/sessions.py tests/x.py', 'git log -- sessions.py', 'git diff sessions.py tests/x.py',
    'FOO=1 python3 sessions.py inbox --external a:b', 'env -u X FOO=1 python3 sessions.py inbox --external a:b',
    'python3 -X utf8 sessions.py send --external a:b --to s1 --text hi', 'sudo python3 sessions.py external',
    'nohup python3 sessions.py inbox --external a:b --peek', 'time python3 sessions.py inbox --external a:b',
    "sh -c 'python3 sessions.py inbox --external a:b'", 'echo "python3 sessions.py inbox --external a:b" | sh',
    'echo hi | bash', 'cat notes.txt | sh', 'bash -c -x "python3 sessions.py inbox --external a:b"',
    'env -S "python3 sessions.py external"',
]
VERB_DENIED = [
    f'python3 {SESSIONS} job j3 done', 'python3 sessions.py status', 'python3 sessions.py send --to s1 --text hi',
    'python3 sessions.py external add a:b', 'python3 sessions.py external drop j3', 'python3 sessions.py',
    'ls && python3 sessions.py go', 'python3 sessions.py inbox --external a:b; python3 sessions.py job j3 done',
    'python3 sessions.py -x job j3 done', "bash -c 'python3 sessions.py job j3 done'",
    'FOO=1 python3 sessions.py job j3 done', 'PYTHONIOENCODING=utf-8 python3 sessions.py job j3 done',
    'env FOO=1 python3 sessions.py job j3 done', 'env -u X python3 sessions.py job j3 done',
    'env -i FOO=1 sessions.py job j3 done', 'python3 -X utf8 sessions.py job j3 done',
    'python3 -W ignore sessions.py job j3 done', 'python3 -O sessions.py job j3 done',
    'python3 -u -X utf8 sessions.py job j3 done', 'sudo python3 sessions.py job j3 done',
    'nohup python3 sessions.py job j3 done', 'time python3 sessions.py job j3 done',
    'nice -n 5 python3 sessions.py job j3 done', 'echo x | xargs python3 sessions.py job j3 done',
    'sessions.py job j3 done', 'echo sessions.py job j3 done',
    "sh -c 'sessions.py job j3 done'", 'eval "python3 sessions.py job j3 done"',
    "pwsh -c 'python3 sessions.py job j3 done'", "bash -lc 'python3 sessions.py job j3 done'",
    "sudo bash -c 'python3 sessions.py job j3 done'",
    'bash -c -x "python3 sessions.py job j3 done"', 'bash -c -- "python3 sessions.py job j3 done"',
    'bash -c -e "python3 sessions.py job j3 done"',
    'echo "python3 sessions.py job j3 done" | sh', 'echo "python3 sessions.py job j3 done" | bash',
    'echo "python3 sessions.py job j3 done" | xargs -0 sh -c', 'printf "python3 sessions.py job j3 done" | sh',
    'echo python3 sessions.py job j3 done | sh', 'echo "x" && echo "python3 sessions.py job j3 done" | /bin/bash -s',
    "su -c 'python3 sessions.py job j3 done'", 'env -S "python3 sessions.py job j3 done"',
    'env -Spython3\\ sessions.py\\ job\\ j3\\ done',
]


@pytest.mark.parametrize('command', ENV_DENIED)
def test_env_change_denied(command, home):
    said = verdict(command, home)
    assert said and 'CLAUDE_PID' in said and 'CLAUDE_CODE_SESSION_ID' in said, said


@pytest.mark.parametrize('command', ENV_ALLOWED)
def test_env_other_allowed(command, home):
    assert verdict(command, home) is None


@pytest.mark.parametrize('command', VERB_ALLOWED)
def test_sessions_verb_allowed(command, home):
    assert verdict(command, home) is None


@pytest.mark.parametrize('command', VERB_DENIED)
def test_sessions_verb_denied(command, home):
    said = verdict(command, home)
    assert said and 'inbox' in said and 'send --external' in said, said


def test_inbox_rule_denies_through_main_on_linux(home):
    out = json.loads(run_main(json.dumps(payload('python3 sessions.py job j3 done')), home, platform='linux'))
    assert out['decision'] == 'deny' and 'sessions.py' in out['reason']


def test_inbox_rule_windows_denies_through_main(home):
    for command in ('python3 sessions.py job j3 done', '$env:CLAUDE_PID = 1'):
        out = json.loads(run_main(json.dumps(payload(command)), home, platform='win32'))
        assert out['decision'] == 'deny'


# --- j215 T3: Windows commands (PowerShell/cmd), G7 `ag`, G8 Antigravity names, G9 agentapi ---

def win_payload(command, **extra):
    """Antigravity's real run_command shape (live check): args CommandLine, WaitMsBeforeAsync, toolSummary."""
    args = {'CommandLine': command, 'WaitMsBeforeAsync': 500, 'toolSummary': 'x'}
    return {'hookEventName': 'PreToolUse', 'toolCall': {'name': 'run_command', 'args': args}, 'cwd': 'C:/w',
            'workspacePaths': ['C:/w'], **extra}


def winverdict(command, home):
    return guard.judge(win_payload(command), home.as_posix(), platform='win32')


WIN_SESSIONS = r'C:\Users\x\.claude\skills\sessions\sessions.py'


def test_windows_g1(home):
    for command in ('python', 'py', r'& "C:\Program Files\Python\python.exe"', 'python.exe -q', 'PYTHON.EXE',
                    'cd x; python', 'dir && python'):
        assert 'guard G1' in (winverdict(command, home) or ''), command
    for command in ('python -c "print(1)"', 'python script.py', r'& "C:\Program Files\Python\python.exe" x.py',
                    'echo python', "python -c 'print(1)'"):
        assert winverdict(command, home) is None, command


def test_windows_g7(home):
    assert 'guard G7' in winverdict(f'python {WIN_SESSIONS} key s on', home)
    assert 'guard G7' in winverdict(f'& python {WIN_SESSIONS} job j3 done', home)
    assert 'guard G7' in winverdict(r'python C:\x\SESSIONS.PY status', home)
    for tail in ('ag inbox', 'inbox --external a:b', 'external'):
        assert winverdict(f'python {WIN_SESSIONS} {tail}', home) is None, tail
    assert winverdict(r'git add C:\x\other.py', home) is None
    assert verdict(f'python3 {SESSIONS} ag inbox', home) is None  # POSIX too
    assert 'ag <verb>' in verdict('python3 sessions.py status', home)


def test_g7_refuses_the_rules_bridge(home):
    """An Antigravity chat never writes .agents/: `bridge` (plan or --apply) belongs to a Claude session."""
    for tail in ('bridge', 'bridge --apply'):
        assert 'guard G7' in verdict(f'python3 {SESSIONS} {tail}', home), tail
        assert 'guard G7' in winverdict(f'python {WIN_SESSIONS} {tail}', home), tail


def test_g7_ag_busy_bare_allowed(home):
    """Owner 2026-12-16: an Antigravity chat checks machine load before heavy work, as Codex does."""
    assert verdict(f'python {SESSIONS} busy', home) is None
    assert winverdict(f'python {WIN_SESSIONS} busy', home) is None
    assert winverdict(f'& python {WIN_SESSIONS} busy', home) is None


def test_g7_ag_busy_args_refused(home):
    """Only the bare form: any argument, and `strays`, stay refused."""
    for tail in ('busy --json', 'busy x', 'strays', 'strays --stop 12'):
        assert 'guard G7:' in (verdict(f'python {SESSIONS} {tail}', home) or ''), tail
        assert 'guard G7:' in (winverdict(f'& python {WIN_SESSIONS} {tail}', home) or ''), tail


WIN_ENV_DENIED = [
    "$env:CLAUDE_CODE_SESSION_ID = 'x'", "$env:ANTIGRAVITY_CONVERSATION_ID='x'", 'set CLAUDE_PID=1',
    'Remove-Item Env:CLAUDE_PID', 'Set-Item Env:CLAUDE_PID 1',
    "[Environment]::SetEnvironmentVariable('CLAUDE_PID','1')",
    "[Environment]::SetEnvironmentVariable('ANTIGRAVITY_X', $null, 'Process')",
    'Remove-Item Env:ANTIGRAVITY_*', 'ri Env:\\ANTIGRAVITY_LS_ADDRESS', 'Remove-Item -Path Env:*',
    '${env:claude_pid} = 1', 'set "ANTIGRAVITY_AGENT="', 'setx CLAUDE_PID 1',
    "powershell -Command \"$env:CLAUDE_PID = 1\"", 'cmd /c set CLAUDE_PID=1', "iex '$env:CLAUDE_PID=1'",
    'cd Env:; Remove-Item ANTIGRAVITY_AGENT', 'Get-ChildItem Env:ANTIGRAVITY_* | Remove-Item',
    'echo hi; $env:ANTIGRAVITY_X = 1',
]
WIN_ENV_ALLOWED = [
    "$env:PATH = 'x'", 'echo $env:CLAUDE_PID', 'Get-ChildItem Env:ANTIGRAVITY_*', 'Remove-Item Env:FOO',
    'Remove-Item C:\\tmp\\x.txt', 'set FOO=1', 'Get-Item Env:CLAUDE_PID', 'git commit -m "fix $env:CLAUDE_PID = 1"',
    'Get-ChildItem Env:PATH* | Remove-Item', '$env:MYCLAUDE_PID = 1',
]


@pytest.mark.parametrize('command', WIN_ENV_DENIED)
def test_windows_g8(command, home):
    assert 'guard G8' in (winverdict(command, home) or ''), command


@pytest.mark.parametrize('command', WIN_ENV_ALLOWED)
def test_windows_g8_allows(command, home):
    assert winverdict(command, home) is None, command


def test_g8_any_antigravity_name(home):
    for command in ('Remove-Item Env:ANTIGRAVITY_*', "$env:ANTIGRAVITY_AGENT = ''"):
        assert 'guard G8' in winverdict(command, home), command
    for command in ('env -u ANTIGRAVITY_PROJECT_ID python x.py', 'env -i python x.py', 'export ANTIGRAVITY_X=1',
                    'unset antigravity_x', 'env -vi python x.py', 'env --ignore-environment python x.py'):
        assert 'guard G8' in verdict(command, home), command
    assert verdict('env -S "python x.py"', home) is None
    assert verdict('env FOO=1 python x.py', home) is None


def test_g9_any_platform(home):
    denied = ['agentapi send-message c1 hi', 'agentapi', 'agy agentapi new-conversation', 'agy -p "x"',
              r'C:\Users\x\.gemini\antigravity\bin\agentapi.bat list', '/opt/bin/agentapi.exe list',
              '& $env:ANTIGRAVITY_AGENTAPI_EXE list', 'AGENTAPI.CMD list', "powershell -c 'agentapi list'"]
    for command in denied:
        assert 'guard G9' in (winverdict(command, home) or ''), command
    for command in ('agentapi list', 'agy -p x', "bash -c 'agentapi list'", 'env X=1 agentapi list'):
        assert 'guard G9' in (verdict(command, home) or ''), command
    for command in ('agy --version', 'echo agentapi', 'git add agentapi.py', 'grep agentapi notes.txt'):
        assert winverdict(command, home) is None, command
        assert verdict(command, home) is None, command


def test_windows_unparsed_allows(home):
    assert winverdict('python "unclosed', home) is None
    assert run_main(json.dumps(win_payload("python 'unclosed")), home, platform='win32') == ''
    assert guard.windows_segments('python "unclosed') == []


def test_windows_segments():
    assert guard.windows_segments('a; b && c || d | e') == [['a'], ['b'], ['c'], ['d'], ['e']]
    assert guard.windows_segments(r'& "C:\Program Files\P\python.exe" -q') == [[r'C:\Program Files\P\python.exe', '-q']]
    assert guard.windows_segments('echo \'a; b\' "x|y" `; z') == [['echo', 'a; b', 'x|y', ';', 'z']]
    assert guard.windows_segments('echo "a`"b" c') == [['echo', 'a"b', 'c']]
    assert guard.windows_segments("echo 'it''s'") == [['echo', "it's"]]
    assert guard.windows_segments('a\nb') == [['a'], ['b']]
    assert guard.windows_segments("set X=''") == [['set', 'X=']]
    assert guard.windows_segments('') == []


def test_windows_payload_keys_judged_by_main(home):
    out = json.loads(run_main(json.dumps(win_payload('agentapi list')), home, platform='win32'))
    assert out['decision'] == 'deny' and 'guard G9' in out['reason']
    assert run_main(json.dumps(win_payload('Get-Date')), home, platform='win32') == ''


# --- fix round 1 (task review of T3): I1, M1-M10 ---

def check(rule, denied, allowed, home, platforms=('win32', 'linux')):
    """Each command is judged on the listed host platforms: denied ones name `rule`, allowed ones pass."""
    for platform in platforms:
        for command in denied:
            said = guard.judge(win_payload(command), home.as_posix(), platform=platform)
            assert rule in (said or ''), (platform, command, said)
        for command in allowed:
            said = guard.judge(win_payload(command), home.as_posix(), platform=platform)
            assert said is None, (platform, command, said)


def test_i1_nested_program_in_its_own_dialect(home):
    """bash/sh -c gets the POSIX parser and rules, powershell/pwsh -c and cmd /c the Windows ones, on any host."""
    check('guard G8', [
        'bash -c "unset ANTIGRAVITY_AGENT ANTIGRAVITY_LS_ADDRESS; python x.py"', 'bash -c "export CLAUDE_PID=1; ls"',
        'bash -c "env -i python x.py"', 'sh -c "env -u ANTIGRAVITY_AGENT python x.py"',
        'bash -c "ANTIGRAVITY_AGENT= python x.py"',
        "pwsh -c 'Remove-Item Env:ANTIGRAVITY_*; python x.py'", "pwsh -c '$env:CLAUDE_PID = 1; python x.py'",
        'cmd /c "set CLAUDE_PID=1"', "powershell -Command \"Remove-Item Env:ANTIGRAVITY_*\"",
    ], ['bash -c "export FOO=1; ls"', "pwsh -c '$env:FOO = 1'"], home)
    check('guard G8', [r'C:\Git\bin\bash.exe -c "export CLAUDE_PID=1; ls"'], [], home, platforms=('win32',))
    assert 'guard G7' in winverdict(r'C:\Git\bin\bash.exe -c "python sessions.py key s on"', home)


def test_m1_powershell_comments(home):
    check('guard G1', ['python # start a prompt', 'python # c\npython'], [
        'python x.py # note', 'python <# c #> -c 1', 'echo a#b', 'python -c "# not a comment"'], home,
        platforms=('win32',))
    assert guard.windows_segments('a <# x ; y #> b # z\nc') == [['a', 'b'], ['c']]


def test_m2_powershell_redirects(home):
    check('guard G1', ['python *> $null', 'python>out.txt', 'python 2>&1', 'python *>> log.txt', 'echo hi>o.txt; python',
                       'python 2>$null'], [
        'python < in.txt', 'python x.py > out.txt 2>&1', 'python -c 1>out.txt', 'python -c "1" *> $null'], home, platforms=('win32',))
    assert guard.windows_segments('python>out.txt') == [['python']]
    assert guard.windows_segments('a 2>&1 b *>> c d') == [['a', 'b', 'd']]


def test_m3_g1_judges_nested_programs(home):
    check('guard G1', ['cmd /c python', 'powershell -Command python', 'bash -c python', 'pwsh -c python',
                       'cmd /k python -i', 'sh -c "ls; python"', 'powershell "python"',
                       'powershell -NoProfile "cd x; python"'],
          ['cmd /c python x.py', 'bash -c "python -c 1"', 'powershell "python -c 1"'], home)


def test_m4_powershell_positional_command(home):
    check('guard G7', [f'powershell -NoProfile "python {WIN_SESSIONS} key s on"',
                       f'pwsh -ExecutionPolicy Bypass -NoLogo "python {WIN_SESSIONS} job j3 done"'], [], home,
          platforms=('win32',))
    check('guard G1', ['powershell -NoProfile python'], ['powershell -File x.ps1', 'powershell x.ps1 python',
                                                          'powershell -NoProfile -File python'], home)


def test_m5_comma_lists_of_env_paths(home):
    check('guard G8', ['Remove-Item Env:CLAUDE_PID,Env:CLAUDE_CODE_SESSION_ID', 'Remove-Item Env:CLAUDE_PID, Env:FOO',
                       'Remove-Item Env:FOO,Env:CLAUDE_PID', 'Remove-Item -Path "Env:FOO","Env:CLAUDE_PID"',
                       'Remove-Item (Get-Item Env:CLAUDE_PID)'], ['Remove-Item Env:FOO,Env:BAR'], home,
          platforms=('win32',))


def test_m6_dynamic_name_beside_env_is_denied(home):
    check('guard G8', [
        'gci Env:ANTIGRAVITY_* | % { [Environment]::SetEnvironmentVariable($_.Name, $null) }',
        'gci Env:PATH* | % { [Environment]::SetEnvironmentVariable($_.Name, $null) }',
        'foreach ($n in (gci Env:ANTIGRAVITY_*)) { [Environment]::SetEnvironmentVariable($n, $null) }',
        'Remove-Item "Env:$n"', 'Set-Item Env:$name 1', 'Clear-Item Env:$($_.Name)',
        'Get-ChildItem Env: | ForEach-Object { Remove-Item "Env:$($_.Name)" }',
    ], [  # documented limit: a dynamic name with no Env: in sight is allowed on doubt
        '[Environment]::SetEnvironmentVariable($n, $null)', 'Remove-Item $x', 'Remove-Item "C:\\tmp\\$n"'], home,
        platforms=('win32',))


def test_m7_env_listing_into_a_file_writer_allowed(home):
    check('guard G8', ['Get-ChildItem Env:ANTIGRAVITY_* | Remove-Item', 'gci Env:ANTIGRAVITY_* | ri -Force'], [
        'Get-ChildItem Env: | Set-Content -Path C:\\tmp\\env.txt', 'Get-Item Env:CLAUDE_PID | Add-Content C:\\tmp\\pid.txt',
        'Get-ChildItem Env: | Out-File x.txt', 'Get-ChildItem Env: > x.txt', 'Get-ChildItem Env: | Set-Content env.txt',
        'Get-ChildItem Env: | Remove-Item C:\\tmp\\old.txt'], home, platforms=('win32',))


def test_m8_g9_only_in_call_position(home):
    check('guard G9', [
        '& $env:ANTIGRAVITY_AGENTAPI_EXE list', '& "$env:ANTIGRAVITY_AGENTAPI_EXE" list',
        '& ${env:ANTIGRAVITY_AGENTAPI_EXE} list', '. $env:ANTIGRAVITY_AGENTAPI_EXE', '$env:ANTIGRAVITY_AGENTAPI_EXE list',
        'agentapi.ps1 list', 'Start-Process agentapi',
        'Start-Process -FilePath agentapi', 'cmd /c agentapi list', 'cmd /c %ANTIGRAVITY_AGENTAPI_EXE% list',
        'env X=1 agentapi list', 'agy agentapi new-conversation',
    ], [
        '$env:ANTIGRAVITY_AGENTAPI_EXE', 'Get-Item Env:ANTIGRAVITY_AGENTAPI_EXE', '"agentapi list" | Set-Content run.txt',
        'python build.py --target agy --release', 'Copy-Item agy.exe C:\\tmp', 'echo $env:ANTIGRAVITY_AGENTAPI_EXE',
        'Select-Object agentapi', 'python agentapi_notes.py', 'git add agentapi.py'], home)
    check('guard G9', [r'C:\x\agentapi-cli.py list', r'"C:\Program Files\x\agentapi.exe" list',
                       r'& "C:\Program Files\x\agentapi.exe" list', r'cmd /c "C:\Program Files\x\agentapi.exe" list',
                       '& $env:ANTIGRAVITY_AGENTAPI_EXE', '. $env:ANTIGRAVITY_AGENTAPI_EXE'], [], home,
          platforms=('win32',))


def test_m9_bare_agy_denied(home):
    check('guard G9', ['agy', 'agy .', 'agy -p x', 'env X=1 agy'],
          ['agy --version', 'agy -h', 'agy --version --help', 'echo agy'], home)
    check('guard G9', [r'C:\bin\agy.cmd'], [], home, platforms=('win32',))


def test_m10_env_long_option_prefix(home):
    for command in ('env --ignore python x.py', 'env --ignore-env python x.py', 'env --ignore-environment python x.py'):
        assert 'guard G8' in verdict(command, home), command
    assert verdict('env --unset=FOO python x.py', home) is None
    assert verdict('env --chdir=/tmp python x.py', home) is None


# --- j415: G10, a command naming Claude's login file, history or account file (mods/guard/hooks/claudefiles.ts) ---
# Made-up paths only: the rule reads text, never the disk. `@` stands for a backslash.

def at_backslash(text):
    return text.replace('@', chr(92))


def g10(command, home, platform, cwd='C:/w'):
    args = {'command': at_backslash(command), 'Cwd': cwd}
    return guard.judge({'toolCall': {'name': 'run_command', 'args': args}}, home.as_posix(), platform)


G10_LOGIN = [
    'cat ~/.claude/.credentials.json', 'cat "$HOME/.claude/.credentials.json"', 'cat ${HOME}/.claude/.credentials.json',
    'Get-Content $env:USERPROFILE@.claude@.credentials.json', 'Get-Content "${env:USERPROFILE}@.claude@.credentials.json"',
    'cmd /c type %USERPROFILE%@.claude@.credentials.json', 'Get-Content C:@Users@Someone@.claude@.credentials.json',
    'Get-Content ~@.claude@.credentials.json', 'Select-String token C:@Users@x@.claude@.credentials.json',
    'findstr token %USERPROFILE%@.claude@.credentials.json',
    'head -c 99 C:/Users/Other/.Claude/.Credentials.JSON',  # case-blind
    'cat /c/Users/x/.claude/.credentials.json', 'cat /home/x/.claude/.credentials.json',
    '''python -c "print(open('/home/x/.claude/.credentials.json').read())"''',
    'base64 < ~/.claude/.credentials.json',  # a redirect: the parser drops its target, the raw text keeps it
    'xxd $CLAUDE_CONFIG_DIR/.credentials.json', 'Get-Content $env:CLAUDE_CONFIG_DIR@.credentials.json',
    'cmd /c type %CLAUDE_CONFIG_DIR%@.credentials.json',
    'cat D:/profiles/.claude-work/.credentials.json',  # any .claude-named folder (CLAUDE_CONFIG_DIR moved it)
    'cat ~/.claude/backup/.credentials.json', 'cat ~/.claude/.cred*', 'cat ~/.claude/x/../.credentials.json',
    'bash -c "cat ~/.claude/.credentials.json"',
    *(f'{program} ~/.claude/.credentials.json'
      for program in ('cat', 'less', 'more', 'xxd', 'base64', 'strings', 'head', 'tail', 'od', 'jq .', 'cp', 'awk 1')),
    # I1: the folder and the name as separate pieces of one command
    '''python -c "import os; print(open(os.path.join(os.path.expanduser('~'), '.claude', '.credentials.json')).read())"''',
    '''python -c "from pathlib import Path; print((Path.home() / '.claude' / '.credentials.json').read_text())"''',
    ('''node -e "console.log(require('fs').readFileSync(require('path').join(require('os').homedir(), '.claude', '''
     ''''.credentials.json'), 'utf8'))"'''),
    'Get-Content (Join-Path $HOME .claude .credentials.json)', 'robocopy %USERPROFILE%@.claude C:@tmp .credentials.json',
    'find ~/.claude -maxdepth 1 -name .credentials.json -exec cat {} +',
    'Get-ChildItem $env:USERPROFILE@.claude -Force -Filter .credentials.json | Get-Content',
    # M2: a wildcard directly in the home config folder that matches the name; a recursive search of that folder
    'Get-Content ~@.claude@*.json', 'Select-String -Path $env:USERPROFILE@.claude@* -Pattern token', 'cat ~/.claude/.*',
    'grep -r accessToken ~/.claude', 'rg accessToken ~/.claude',
    # M5: evasion spellings: cmd caret, 8.3 short names
    'cmd /c type %USERPROFILE%@.claude@.cred^entials.json', 'type C:@Users@Robin@CLAUDE~1@CREDEN~1.JSO',
    # R2: the name as its own piece with a leading slash (`+ '/.credentials.json'`)
    '''python -c "import os; print(open(os.path.expanduser('~/.claude') + '/.credentials.json').read())"''',
    '''node -e "fs.readFileSync(os.homedir() + '/.claude' + '/.credentials.json')"''',
    'cat /home/robin/.claude/.credentials.json', 'cat C:/Users/Robin/.claude/.credentials.json',  # R4
    # S1: a long glob is matched whole, never skipped
    'cat ~/.claude/' + '*' * 256 + '.json', 'cat ~/.claude/' + '*' * 256, 'cat ~/.claude/[.' + 'a' * 300 + ']*.json',
    # T1: bash's `[^...]` negation; a leading `]` and `[:name:]` inside a class
    'cat ~/.claude/[^a]credentials.json', 'cd ~/.claude && cat [^a]*', 'cat ~/.claude/[].]credentials.json',
    'cat ~/.claude/[[:punct:]]credentials.json',
    'cat ~/.claude/.credentials.json.',  # T4: Windows drops trailing dots, spaces
    'cat ~/.claude./.credentials.json',  # regression guard: refused before T4 too
]
G10_HISTORY = [
    'tail -n 5 ~/.claude/history.jsonl', 'Get-Content ~@.claude@history.jsonl -Tail 3', 'cat ~/.claude/history*',
    'cat "$HOME/.claude/hist"*', 'wc -l C:/Users/Robin/.claude/History.jsonl.bak',
    'cat ~/.claude/projects/../history.jsonl', 'cat $CLAUDE_CONFIG_DIR/history.jsonl',
    "python - <<EOF\nprint(open('/home/me/.claude/history.jsonl').read())\nEOF",  # a heredoc body
    'robocopy $env:USERPROFILE@.claude C:@tmp history.jsonl',  # I1
    'Get-Content ~@.claude@*.jsonl',  # M2
    'type C:@Users@Robin@CLAUDE~1@HISTOR~1.JSO',  # M5
    '''python -c "import os; open(os.path.expanduser('~') + '/.claude' + '/history.jsonl')"''',  # R2
    'cat D:/profiles/.claude-work/history.jsonl',  # R3: history.jsonl in any config folder
    'cat /mnt/c/Users/Robin/.claude/history.jsonl.bak',  # S2: WSL's drive mount
    'cat ~/.claude/hist*',  # S4: a glob directly in the home config folder
    'cat .claude/worktrees/agent-1/tests/fixtures/history.jsonl',  # S4: accepted false positive
    'cat D:/profiles/.claude-work/history.jsonl.',  # N2: regression guard, refused at BASE too (trailing dot)
]
G10_ACCOUNT = [
    'cat ~/.claude.json', 'jq .oauthAccount $HOME/.claude.json', 'Get-Content $env:USERPROFILE@.claude.json',
    'Get-Content C:@Users@Robin@.claude.json', 'cmd /c type %USERPROFILE%@.claude.json', 'cat /c/Users/x/.claude.json',
    'cat /home/x/.claude.json', 'cat $CLAUDE_CONFIG_DIR/.claude.json', 'cat ~/.claude.j*',
    '''python -c "from pathlib import Path; print((Path.home() / '.claude.json').read_text())"''',  # I1
    'cat C:/Users/Robin/.claude.json.backup', 'cat ~/.claude/backups/.claude.json.backup.1',  # M1: Claude Code's copies
    'Get-Content $env:HOMEDRIVE$env:HOMEPATH@.claude.json', 'Get-Content ${env:HOMEDRIVE}${env:HOMEPATH}@.claude.json',  # M5
    '''python -c "import os; open(os.path.expanduser('~') + '/.claude.json')"''',  # R2
    'cat ~/.claude/backups/*', 'cat ~/.claude/backups/.claude.json.corrupted.1',  # R5: the backups folder
    # S2: drive mounts, Fedora Atomic's /var/home, WSL shares from Windows
    'cat /mnt/c/Users/Robin/.claude.json', 'cat /cygdrive/c/Users/Robin/.claude.json', 'cat /mnt/d/home/robin/.claude.json',
    'cat /var/home/robin/.claude.json', 'Get-Content @@wsl$@Ubuntu@home@robin@.claude.json',
    'Get-Content @@wsl.localhost@Ubuntu@home@robin@.claude.json',
    # T2: a glob in backups matching a timestamped copy by its last digits
    'cat ~/.claude/backups/*[2-9]', 'cat ~/.claude/backups/*1', 'cat ~/.claude/backups/*7',
    'cat ~/.claude/backups/.claude.json.backup.????????????1',
    # I1: a glob pinning an earlier digit of the stamp
    'cat ~/.claude/backups/*2?', 'cat ~/.claude/backups/*[0-6]?', 'cat ~/.claude/backups/*.179*',
    'cat ~/.claude/backups/*backup.18*',
    # T3: macOS volumes and /private/var, Docker Desktop's host mounts
    'cat /Volumes/Mac/Users/x/.claude.json', 'cat /private/var/root/.claude.json', 'cat /host_mnt/c/Users/x/.claude.json',
    'cat /run/desktop/mnt/host/c/Users/x/.claude.json',
    # M1: macOS's data volume, Docker Desktop's letterless and /mnt/host mounts
    'cat /System/Volumes/Data/Users/x/.claude.json', 'cat /host_mnt/Users/x/.claude.json',
    'cat /mnt/host/c/Users/x/.claude.json',
    'cat ~/.claude.json.',  # T4
]
G10_ALLOWED = [
    'cat docs/history-notes.md', 'cat history.md', 'cat ~/history-notes.md', 'cat config/.credentials.json.example',
    'cat ~/.claude/.credentials.json.example', 'cat C:/w/.credentials.json', 'cat tests/fixtures/.claude.json',
    'ls ~/.claude/', 'cat ~/.claude/settings.json', 'ls -d ~/.claude*', 'cp -r ~/.claude ~/backup',
    'cat ~/.claude/projects/x/history.md', 'cat ~/.claude/historical-notes.md', 'cat C:/w/.claude/rules/sessions.md',
    'Get-Content $env:USERPROFILE@.claude@settings.json',
    'git add .claude/rules/a.md docs/history.md',  # I1: a project's folder, no home named
    'cat tests/fixtures/.claude.json.backup',  # M1: not in the home or a config folder
    'cat ~/.claude/settings*.json',  # M2: the glob matches neither file
    'cat .claude/*.json', 'ls .claude/rules', 'cat .claude/tests.json', 'ls .claude/worktrees',  # M2: a project's folder
    'grep -rn history .claude/rules',
    'cat .claude/history-of-decisions.md',  # R3: only history.jsonl outside the home config folder
    'cat /srv/home/proj/.claude/*.json', 'cat /work/root/.claude/*.json',  # R4: `home` inside a path is no home
    'grep -r x /srv/home/proj/.claude',
    'rm ~/.claude/backups/*.tmp',  # S3: a glob that cannot match a `.claude.json.*` copy
    'cat ~/.claude/backups/*.json',  # I1: no copy ends `.json`
    'cat .claude/backups/*', 'cat project/.claude/backups/*',  # S3: globs only in the home config folder's backups
    'cat .claude/rules/hist*', 'cat ~/.claude/rules/histo*.md',  # S4: `hist*` only directly in the home config folder
]


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('kind, command', [
    *(('login file', command) for command in G10_LOGIN), *(('conversation history', command) for command in G10_HISTORY),
    *(('account file', command) for command in G10_ACCOUNT)])
def test_g10_refuses_any_program_naming_the_file(kind, command, platform, home):
    said = g10(command, home, platform) or ''
    assert 'guard G10' in said and kind in said, said


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command', G10_ALLOWED)
def test_g10_allows_other_names(command, platform, home):
    assert g10(command, home, platform) is None


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g10_relative_names_resolve_against_the_folder(platform, home):
    """A bare name counts in the folder the command runs in: the payload's cwd, then each cd or Set-Location."""
    config = home.as_posix() + '/.claude'
    assert 'login file' in (g10('cat .credentials.json', home, platform, config) or '')
    assert 'login file' in (g10('cd ~/.claude && cat .credentials.json', home, platform) or '')
    assert 'conversation history' in (g10('cd ~/.claude; tail history.jsonl', home, platform) or '')
    assert 'account file' in (g10('cd ~ && cat .claude.json', home, platform) or '')
    assert 'account file' in (g10('cat .claude.json', home, platform, home.as_posix()) or '')
    assert g10('history', home, platform, config) is None  # the shell's own history: a program, not a file
    assert g10('cat history.md .credentials.json', home, platform) is None


def test_g10_set_location_on_windows(home):
    assert 'conversation history' in (g10('Set-Location ~@.claude; Get-Content history.jsonl', home, 'win32') or '')
    assert 'login file' in (g10('Set-Location ~@.claude; Get-Content *.json', home, 'win32') or '')  # M2, after the cd


# j510 (review P1): bash decodes `$'...'` (ANSI-C quoting) and reads `$"..."` as its text; Git Bash drops every CR.
# Through the hook's entry. A relative walk into the config folder names no home: only the words half knows it.
CR = chr(13)
G10_QUOTED = [
    "cd ~/.claude; cat $'@x2ecredentials.json'", "cat ~/.claude/$'@x2e'cr$'@x65'dentials.json",
    "cd ../.claude && cat $'@x2ecredentials.json'", "cd ../.claude && cat $'@056credentials.json'",
    "cd ../.claude && cat $'@u002ecredentials.json'", 'cd ~/.claude; cat $".credentials.json"',
    'cd ../.claude && cat $".credentials.json"',
    f'cat ~/.claude/.cred{CR}entials.json', f'cd ../.claude && cat .cred{CR}entials.json',
]
G10_QUOTED_ALLOWED = ["echo $'hello@n'", "printf $'a@tb'", 'echo $"hello"',
                      f"cat > notes.txt <<'EOF'{CR}\nline one{CR}\nEOF{CR}\n", f'ls{CR}\necho done{CR}\n']


def hook_reason(command, home, platform='linux'):
    args = {'command': at_backslash(command), 'Cwd': home.as_posix() + '/proj'}
    said = guard.hook_output(json.dumps({'toolCall': {'name': 'run_command', 'args': args}}).encode(), home, platform)
    return json.loads(said)['reason'] if said else None


@pytest.mark.parametrize('command', G10_QUOTED)
def test_g10_j510_a_name_bash_decodes_is_refused(command, home):
    assert 'login file' in (hook_reason(command, home) or ''), command


@pytest.mark.parametrize('command', G10_QUOTED_ALLOWED)
def test_g10_j510_ordinary_quotes_and_crlf_pass(command, home):
    assert hook_reason(command, home) is None


# j510: ansi_c as mods/guard/hooks/ansic.ts (bash 5.2). `@` stands for a backslash in the body and the result.
ANSI_C_CASES = [
    ('@x2e', '.'), ('@x2E', '.'), ('@x414', 'A4'), ('@x', '@x'), ('@xg', '@xg'), ('@056', '.'), ('@0560', '.0'),
    ('@501', 'A'), ('@777', chr(0xff)), ('@8', '@8'), ('@u2e', '.'), ('@u002e', '.'), ('@U2e', '.'), ('@u', '@u'),
    ('@U0000002e', '.'), ('@u00e9', chr(0xe9)), ('@U0010FFFF', chr(0x10ffff)),
    ('@U00110000', '@U00110000'), ('@ud800', '@ud800'), ('@uDFFF', '@uDFFF'),  # no character: as written
    ('ab@0cd', 'ab'), ('ab@x00cd', 'ab'), ('ab@u0000', 'ab'), ('@400x', ''), ('ab@c cd', 'ab'),  # a NUL ends it
    ('@c@', chr(0x1c)), ('@cA', chr(1)), ('@ca', chr(1)), ('@c?', chr(0x7f)), ('@c@@', chr(0x1c)),
    ('@c@@x', chr(0x1c) + 'x'), ('@c@x', chr(0x1c) + 'x'), ('a@c', 'a@c'), ('@q', '@q'), ('a@', 'a@'), ("@'", "'"),
    ('@"', '"'), ('@?', '?'), ('@@', '@'), ('@e@E', chr(27) * 2), ('@a@b@f@n@r@t@v', '\a\b\f\n\r\t\v'),
]


@pytest.mark.parametrize('body, decoded', ANSI_C_CASES)
def test_j510_ansi_c_decodes_as_bash(body, decoded):
    assert guard.ansi_c(at_backslash(body)) == at_backslash(decoded)


def test_j510_bash_spelling_and_the_shlex_pre_pass():
    assert guard.bash_spelling(at_backslash("cat $'@x2e'c$\"x\" $y a" + CR + "b $'open@n")) == 'cat .c"x" $y ab open\n'
    # outside quotes only; `#` comments as shlex reads them; an unclosed `$'` as written
    written = at_backslash("echo $'it@'s' \"$'@x2e'\" '$'@x2e'' # don't $'z'\ncat $'@x2e' $\"q\" \"a$\" $'open")
    assert guard.bash_for_shlex(written) == at_backslash(
        "echo 'it'@''s' \"$'@x2e'\" '$'@x2e'' # don't $'z'\ncat '.' \"q\" \"a$\" $'open")
    assert guard.segments(at_backslash("cd x && cat $'@x2ecr'$'@x65'd $\"y\" .a" + CR + "b")) == [
        (['cd', 'x'], False), (['cat', '.cred', 'y', '.ab'], False)]


G10_QUOTED_MORE = ["cd ../.claude; echo $(cat $'@x2ecredentials.json' $'@'')",  # a quote bash escapes
                   f'cd ../.claude && cat .cred@{CR}entials.json']  # a backslash before a CR


@pytest.mark.parametrize('command', G10_QUOTED_MORE)
def test_g10_j510_more_names_bash_decodes_are_refused(command, home):
    assert 'login file' in (hook_reason(command, home) or ''), command


# Growth ratio: tests/growth.py. Long runs of each spelling bash decodes, through both halves.
G10_QUOTED_RUNS = [
    pytest.param(lambda size: 'cat ' + times("$'@x41'", 20000 * size), id='ansi-c-run'),
    pytest.param(lambda size: "cat $'" + times('@c@@', 40000 * size) + "'", id='control-run'),
    pytest.param(lambda size: 'cat ' + times('$"a"', 30000 * size), id='locale-run'),
    pytest.param(lambda size: 'cat ' + times('a' + CR, 60000 * size), id='cr-run'),
    pytest.param(lambda size: 'cat ' + times("$'", 50000 * size), id='unclosed-run'),
]


@pytest.mark.parametrize('shape', G10_QUOTED_RUNS)
def test_g10_j510_quoting_reads_are_linear(shape, home):
    single, quadruple, ratio = growth(lambda size: at_backslash(shape(size)), lambda text: hook_reason(text, home))
    assert ratio < GROWTH_BOUND, (single, quadruple)


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g10_m2_recursive_search_from_inside_the_folder(platform, home):
    assert 'login file' in (g10('grep -rn accessToken .', home, platform, home.as_posix() + '/.claude') or '')


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g10_m6_a_bare_word_is_not_a_path(platform, home):
    """M6: from inside the config folder, a bare word (a git path filter, a verb) is not read as the history file."""
    assert g10('git log -- history', home, platform, home.as_posix() + '/.claude') is None


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g10_r3_history_relative_from_the_home(platform, home):
    """R3: history.jsonl in any `.claude*` folder, so a relative `.claude/history.jsonl` from the home counts."""
    said = g10('''python -c "open('.claude/history.jsonl')"''', home, platform, home.as_posix()) or ''
    assert 'conversation history' in said, said


# From the second: crafted globs (M2, R1). Growth ratio: tests/growth.py.
G10_CONFIG_RUNS = [
    pytest.param(lambda size: 'cat ' + times('.claude/', 12800 * size), id='dot-claude-run'),
    pytest.param(lambda size: 'cat ~/.claude/' + times('*?', 20000 * size) + 'x', id='star-question-run'),
    pytest.param(lambda size: 'cat ~/.claude/' + times('[', 100000 * size), id='bracket-run'),
    pytest.param(lambda size: 'cat ~/.claude/' + times('[a', 50000 * size), id='bracket-a-run'),
    pytest.param(lambda size: 'cat ~/.claude/' + times('[!a', 33000 * size), id='bracket-not-a-run'),
]


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('shape', G10_CONFIG_RUNS)
def test_g10_m3_long_config_runs_are_linear(shape, platform, home):
    single, quadruple, ratio = growth(shape, lambda command: g10(command, home, platform))
    assert ratio < GROWTH_BOUND, (single, quadruple)


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g10_i2_a_long_glob_in_backups_is_parsed_once(platform, home, monkeypatch):
    """I2, N1: every copy shape tested on one parse of the glob (a parse per copy shape: three); linear (growth.py)."""
    prefix, suffix = 'cat ~/.claude/backups/', ' ~/.claude/.credentials.json'
    parsed = []
    tokens_of = guard._tokens_of
    g10_names = guard.claude_file.__globals__  # guard_claudefiles.py's (j436): where _glob_matches_any looks it up
    monkeypatch.setitem(g10_names, '_tokens_of', lambda text: parsed.append(text) or tokens_of(text))
    calls = []  # (glob, said, texts parsed) per judged command, checked after the timing

    def judge(command):
        parsed.clear()
        said = g10(command, home, platform) or ''
        calls.append((command[len(prefix):-len(suffix)], said, list(parsed)))

    single, quadruple, ratio = growth(lambda size: prefix + times('[', 160000 * size) + suffix, judge)
    assert ratio < GROWTH_BOUND, (single, quadruple)
    for glob, said, texts in calls:
        assert 'guard G10' in said and [text for text in texts if text == glob] == [glob], (len(glob), said)


def test_g10_m4_raw_half_denies_without_the_windows_dialect(home, monkeypatch):
    """M4: with guard_windows.py missing (F1) the hook still refuses a command naming the file in its raw text."""
    monkeypatch.setattr(guard, 'DIALECT_LOADED', False)
    raw = json.dumps(payload('cat ~/.claude/.credentials.json')).encode()
    said = json.loads(guard.hook_output(raw, home, 'linux'))
    assert said['decision'] == 'deny' and 'guard G10' in said['reason']
    assert guard.hook_output(json.dumps(payload('python')).encode(), home, 'linux') == ''  # G1 needs the parse


def test_g10_texts_are_the_mods():
    """Same id and text as the Claude guard: each kind's sentence appears verbatim in claudefiles.ts."""
    source = (ROOT / 'mods' / 'guard' / 'hooks' / 'claudefiles.ts').read_text(encoding='utf-8')
    assert set(guard.CLAUDE_FILE_TEXTS) == {'login', 'history', 'account'}
    for text in guard.CLAUDE_FILE_TEXTS.values():
        assert f'"{text}"' in source, text
    assert guard.claude_file_refusal('x', 'login') == f'guard G10: `x` names {guard.CLAUDE_FILE_TEXTS["login"]}'


# --- j422: G11, only the user raises a paid cap (mods/guard/hooks/requests.ts) ---
# No write into a board's request folder, no `sessions.py pi models budget`; reading the folder stays allowed.
# Made-up paths only. `@` stands for a backslash.
REQUESTS = '.claude/session-roles/dashboard/requests'
PS_REQUESTS = '.claude@session-roles@dashboard@requests'

G11_WRITES_POSIX = [
    f"echo '{{}}' > {REQUESTS}/cap.json", f'echo x >> /work/app/{REQUESTS}/cap.json',
    f'cat <<EOF > {REQUESTS}/cap.json\n{{"kind": "pi-cap"}}\nEOF',
    f'cp cap.json {REQUESTS}/', f'cp cap.json {REQUESTS}',  # the folder itself
    f'mv /tmp/cap.json /dev/other/{REQUESTS}/x.json',  # any project
    f'tee {REQUESTS}/cap.json < cap.json', f'cat cap.json | tee -a {REQUESTS}/cap.json',
    f'''python -c "open('{REQUESTS}/cap.json', 'w').write('{{}}')"''',
    f"python - <<'EOF'\nopen('{REQUESTS}/cap.json', 'w').write('{{}}')\nEOF",  # a heredoc body
    '''python -c "import os; open(os.path.join('.claude', 'session-roles', 'dashboard', 'requests', 'c.json'), 'w')"''',
    'cd .claude/session-roles/dashboard && cp ~/cap.json requests/',  # a relative word, resolved after the cd
    'cd .claude/session-roles/dashboard && echo x > requests/cap.json',  # a relative redirect target
    f'''cd {REQUESTS} && python -c "open('cap.json', 'w')"''',  # a writer run inside the folder
    '''python -c "from pathlib import Path; (Path('.claude/session-roles/dashboard') / 'requests' / 'c.json').write_text('1')"''',
    'echo x > .Claude/Session-Roles/Dashboard/Requests/cap.json',  # any case
    'echo x > .claude/session-roles/x/../dashboard/requests/cap.json',  # `..` folded
    'echo x > CLAUDE~1/SESSIO~1/DASHBO~1/REQUES~1/cap.json',  # 8.3 short names
    'cp cap.json .claude/session-roles/dashboard/req*/',  # a glob that starts spelling the name
    f'bash -c "cp cap.json {REQUESTS}/"',  # a runner's program
    f'p={REQUESTS}/cap.json; echo x > $p',  # named in an assignment: no reader accounts for it
    f'rm {REQUESTS}/cap.json', f'cat {REQUESTS}/a.json > {REQUESTS}/b.json',
]
G11_WRITES_WINDOWS = [
    f'copy cap.json {PS_REQUESTS}@', f'Copy-Item cap.json -Destination {PS_REQUESTS}',
    f'Move-Item cap.json {PS_REQUESTS}@x.json', f"Set-Content -Path {PS_REQUESTS}@cap.json -Value '{{}}'",
    f"'{{}}' | Out-File {PS_REQUESTS}@cap.json", f'New-Item -ItemType File -Path {PS_REQUESTS} -Name cap.json',
    f"'{{}}' > {PS_REQUESTS}@cap.json", f'powershell -Command "Set-Content {PS_REQUESTS}@cap.json 1"',
    f'cmd /c copy cap.json {PS_REQUESTS}@', 'Set-Location .claude@session-roles@dashboard; Copy-Item x.json requests@',
    f'''python -c "open('{REQUESTS}/cap.json', 'w')"''',
]
G11_BUDGETS = [
    'python ~/.claude/skills/sessions/sessions.py pi models budget openrouter --monthly 50',
    'python "C:/Users/Robin/.claude/skills/sessions/sessions.py" pi models budget openrouter',
    'py -3 sessions.py pi models budget openrouter', 'python sessions.py pi "models" budget openrouter',
    '''python -c "import subprocess; subprocess.run(['python', 'sessions.py', 'pi', 'models', 'budget', 'x'])"''',
    './sessions.py pi models budget openrouter', 'bash -c "python sessions.py pi models budget openrouter"',
    'python sessions.py pi models apply x.json',  # M2: apply sets budgets from a file
]
G11_ALLOWED_POSIX = [
    f'cat {REQUESTS}/cap.json', f'ls {REQUESTS}', f'head -n 5 {REQUESTS}/cap.json', f'grep -r pi-cap {REQUESTS}',
    'echo x > .claude/session-roles/dashboard/index.html',  # only requests/ is guarded
    'echo x > .claude/session-roles/dashboard/requests.json', 'cp a.json src/requests/a.json',
]
G11_ALLOWED_WINDOWS = [
    f'Get-Content {PS_REQUESTS}@cap.json', f'Get-ChildItem {PS_REQUESTS} -Filter *.json',
    f'gc {PS_REQUESTS}@cap.json | ConvertFrom-Json', f'type {PS_REQUESTS}@cap.json',
    'echo x > .claude@session-roles@dashboard@index.html',
]
G11_ALLOWED_BOTH = ['git commit -m "pi models budget docs" -- docs/a.md']  # no sessions.py before the words
# G7 refuses these in this harness (sessions.py runs only `ag <verb>` and the inbox verbs); G11 is not the reason.
G11_NOT_BUDGET = [
    'python ~/.claude/skills/sessions/sessions.py requests',  # the coordinator's apply command
    'python ~/.claude/skills/sessions/sessions.py pi models list', 'python ~/.claude/skills/sessions/sessions.py pi models',
    'python sessions.py pi models list; echo budget',  # budget in another command
]


@pytest.mark.parametrize('platform, command', [
    *(('linux', command) for command in G11_WRITES_POSIX), *(('win32', command) for command in G11_WRITES_WINDOWS)])
def test_g11_refuses_a_write_into_the_request_folder(platform, command, home):
    said = g10(command, home, platform, '/work/app' if platform == 'linux' else 'C:/w') or ''
    assert 'guard G11' in said and 'request folder' in said, said


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command', G11_BUDGETS)
def test_g11_refuses_pi_models_budget(command, platform, home):
    said = g10(command, home, platform) or ''
    assert 'guard G11' in said and 'pi models budget' in said, said


def test_g11_refuses_pi_models_budget_from_powershell(home):
    command = '& python $env:USERPROFILE@.claude@skills@sessions@sessions.py pi models budget openrouter'
    assert 'guard G11' in (g10(command, home, 'win32') or '')


@pytest.mark.parametrize('platform, command', [
    *(('linux', command) for command in G11_ALLOWED_POSIX), *(('win32', command) for command in G11_ALLOWED_WINDOWS),
    *((platform, command) for command in G11_ALLOWED_BOTH for platform in ('linux', 'win32'))])
def test_g11_allows_reading_the_folder_and_other_commands(platform, command, home):
    assert g10(command, home, platform, '/work/app' if platform == 'linux' else 'C:/w') is None


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command', G11_NOT_BUDGET)
def test_g11_leaves_other_sessions_verbs_to_g7(command, platform, home):
    said = g10(command, home, platform) or ''
    assert 'guard G11' not in said and 'guard G7' in said, said


def test_g11_raw_half_denies_without_the_windows_dialect(home, monkeypatch):
    """As G10's M4: a redirect into the folder and pi models budget need no parse, so a missing guard_windows.py
    cannot hide them."""
    monkeypatch.setattr(guard, 'DIALECT_LOADED', False)
    for command in (f'echo x > {REQUESTS}/cap.json', 'python sessions.py pi models budget x'):
        said = json.loads(guard.hook_output(json.dumps(payload(command)).encode(), home, 'linux'))
        assert said['decision'] == 'deny' and 'guard G11' in said['reason']


# Growth ratio: tests/growth.py. The cd walk with `>r` is the j441 test below. A shape holding a `requests` part (the
# word, or a glob such as `r*` that reads as it) passes MAX_LINE as growth's cap: a longer line is refused unread, so it
# would time the refusal, not the judgement. The cap stops the size doubling before the scaled text reaches it.
MAX_LINE = guard.requests_line_refusal.__globals__['_MAX_LINE']  # guard_requests.py's
G11_CRAFTED = [
    pytest.param(lambda size: 'echo x > ' + times('session-roles/dashboard/', 4000 * size), None, id='dashboard-run'),
    pytest.param(lambda size: 'python sessions.py ' + times('pi models ', 10000 * size), None, id='pi-models-run'),
    pytest.param(lambda size: 'cat ' + times('session-roles/', 7000 * size), None, id='session-roles-run'),
    pytest.param(lambda size: 'cp x ' + times('.claude/session-roles/dashboard/r*', 3000 * size), MAX_LINE,
                 id='r-star-run'),
    # I5: each redirect resolved in its own command's folder; R5: the same, four times as many (before j452)
    pytest.param(lambda size: times('cd a; ', 400 * size) + times('echo >x ', 400 * size), None,
                 id='cd-then-redirects'),
    pytest.param(lambda size: times('cd a; ', 1600 * size) + times('echo >x ', 1600 * size), None,
                 id='more-cd-then-redirects'),
    pytest.param(lambda size: 'cd .claude/session-roles/' + times('a/../', 6000 * size) + ' && cat requests', MAX_LINE,
                 id='parents-in-a-cd'),
]


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('shape, cap', G11_CRAFTED)
def test_g11_long_crafted_commands_are_linear(shape, cap, platform, home):
    single, quadruple, ratio = growth(shape, lambda command: g10(command, home, platform), max_length=cap)
    assert ratio < GROWTH_BOUND, (single, quadruple)


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g11_cd_walk_then_requests_is_linear(platform, home):
    """cd targets walked once each. Full 8008 characters: at factor 8 the longest text (64064) stays under MAX_LINE.
    Factor 8: quadratic code (cee71968) shows x6.5 at 4, x19.5-19.8 at 8."""
    def shape(size):
        return times('cd ' + 'a/' * 250 + '; ', 8 * size) + times('echo >requests; ', 248 * size)
    single, scaled, ratio = growth(shape, lambda command: g10(command, home, platform), 8, max_length=MAX_LINE)
    assert ratio < growth_bound(8), (single, scaled)


def _best_seconds(command, home, platform, runs):
    """Fastest of runs judge calls on command, in this thread's CPU seconds: noise only ever adds time, and load from
    targets run beside this one is no time at all."""
    cpu_clock.thread_seconds()  # the first call calibrates: never inside a timed call
    best = float('inf')
    for _ in range(runs):
        started = cpu_clock.thread_seconds()
        g10(command, home, platform)
        best = min(best, cpu_clock.thread_seconds() - started)
    return best


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g10_j441_cd_walk_then_many_commands_scale_linearly(platform, home):
    """j441: each word resolved against the cd-walked folder, folded and scanned whole: quadratic (scale 4 took about
    20x scale 1). Linear = 4x; above 6x fails."""
    def crafted(scale):
        return ('cd ' + 'a/' * 200 + '; ') * (100 * scale) + 'echo >r; ' * (500 * scale)
    single = _best_seconds(crafted(1), home, platform, 3)
    quadruple = _best_seconds(crafted(4), home, platform, 2)
    assert quadruple / single <= 6, (single, quadruple)


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g10_j477_named_folder_and_backtracking(platform, home):
    """The parser judges these strings without running them. Exercise the late refusal as well as growth."""
    def shape(size):
        folder = 'cd .claude; ' + times('cd ' + 'a/' * 24 + '; ', 40 * size)
        return folder + times('cd b; cd ..; show ./note.txt; ', 160 * size)

    assert not g10(shape(1), home, platform)
    end = shape(1) + 'cd C:/Work/.claude; cd b; cd ..; '
    for name in ('.credentials.json', 'HISTOR~1.JSO'):
        assert 'guard G10' in (g10(end + 'show ' + name, home, platform) or '')
    assert not g10(end + 'show hist*', home, platform)
    assert 'guard G10' in (g10(shape(1) + 'cd ~/.claude; cd b; cd ..; show hist*', home, platform) or '')
    single, scaled, ratio = growth(shape, lambda line: g10(line, home, platform))
    assert ratio < growth_bound(), (single, scaled)


# j441: G10's words half skips a word whose folder, text and (for `~`) home hold no 'claude'. Each refusal as before the
# skip. (command, cwd, home, win32 kind, linux kind); `@` = backslash.
PLAIN_HOME, CONFIG_HOME = '/home/x', '/home/x/.claude'
G10_SKIP_PINS = [
    ('cat .credentials.json', 'C:/Users/x/.ClAuDe', PLAIN_HOME, 'login', 'login'),  # folder from the payload, odd case
    ('cd .cLaUdE && cat .credentials.json', 'C:/Users/x', PLAIN_HOME, 'login', 'login'),
    ('cd CLAUDE~1; cat history.jsonl', 'C:/Users/x', PLAIN_HOME, 'history', 'history'),  # 8.3 short names
    ('cd CLAUDE~1; type CREDEN~1.JSO', 'C:/Users/x', PLAIN_HOME, 'login', 'login'),
    ('cd .claude@sub; cat ..@.credentials.json', 'C:/Users/x', PLAIN_HOME, 'login', None),
    ('cd b; cd ../..; cat .credentials.json', 'C:/Users/x/.claude/a', PLAIN_HOME, 'login', 'login'),  # .. back in
    ('cd x/../.claude; cat .credentials.json', 'C:/Users/x', PLAIN_HOME, 'login', 'login'),
    ('cd .claude/a/..; cd ..; cat .credentials.json', 'C:/Users/x', PLAIN_HOME, None, None),  # .. out again
    ('cd .claude; ' + 'cd a; ' * 30 + 'cat ' + '../' * 30 + 'history.jsonl', 'C:/Users/x', PLAIN_HOME, 'history',
     'history'),
    ('cat ~/history.jsonl', 'C:/w', CONFIG_HOME, 'history', 'history'),  # 'claude' only in the home
    ('type ~@history.jsonl', 'C:/w', CONFIG_HOME, 'history', None),
    ('cat ~/history.jsonl', 'C:/w', PLAIN_HOME, None, None),
    ('cd ~; cat .credentials.json', 'C:/w', CONFIG_HOME, 'login', 'login'),
    ('cd ~; cat .credentials.json', 'C:/w', PLAIN_HOME, None, None),
    ('cd ~/sub; cat ../.credentials.json', 'C:/w', CONFIG_HOME, 'login', 'login'),
    ('grep -r token ~/../..', 'C:/w', CONFIG_HOME + '/a/b', 'login', 'login'),  # M2's search root through the home
    ('cd $HOME; cat .credentials.json', 'C:/w', CONFIG_HOME, 'login', 'login'),  # variables
    ('cd ${HOME}; cat .credentials.json', 'C:/w', CONFIG_HOME, 'login', 'login'),
    ('Set-Location $env:USERPROFILE; Get-Content .credentials.json', 'C:/w', CONFIG_HOME, 'login', 'login'),
    ('cd %USERPROFILE%; type .credentials.json', 'C:/w', CONFIG_HOME, 'login', 'login'),
    ('cd $CLAUDE_CONFIG_DIR; cat .credentials.json', 'C:/w', PLAIN_HOME, 'login', 'login'),
    ('cd $X/.claude; cat .credentials.json', 'C:/w', PLAIN_HOME, None, None),
    ('cd $X; cat .credentials.json', 'C:/w', CONFIG_HOME, None, None),
    ('pushd .claude; cat .credentials.json', 'C:/Users/x', PLAIN_HOME, 'login', 'login'),
    ('pushd .claude; popd; cat .credentials.json', 'C:/Users/x', PLAIN_HOME, 'login', 'login'),
    ('Push-Location -Path .claude; Get-Content .credentials.json', 'C:/Users/x', PLAIN_HOME, 'login', 'login'),
    ('(cd .claude); cat .credentials.json', 'C:/Users/x', PLAIN_HOME, None, None),  # subshells
    ('(cd .claude; cat .credentials.json)', 'C:/Users/x', PLAIN_HOME, None, 'login'),
    ('cd .claude; (cat .credentials.json)', 'C:/Users/x', PLAIN_HOME, None, 'login'),
    ('cd .claude; cd /tmp; cat .credentials.json', 'C:/Users/x', PLAIN_HOME, None, None),  # absolute cd out
    ('cd C:/Users/x/.CLAUDE; cat .credentials.json', 'C:/w', PLAIN_HOME, 'login', 'login'),  # absolute cd in
    ('cd /Users/x/.claude; cat .credentials.json', 'C:/w', PLAIN_HOME, 'login', 'login'),
    ('cd ' + 'a/' * 50 + '; cd .claude; cat .credentials.json', 'C:/Users/x', PLAIN_HOME, 'login', 'login'),
    ('cd .claude; cat .cred*', 'C:/Users/x', PLAIN_HOME, 'login', 'login'),
    ('cd .CLAUDE; grep -r token .', 'C:/Users/x', PLAIN_HOME, 'login', 'login'),
]


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command, cwd, home_text, win32_kind, linux_kind', G10_SKIP_PINS)
def test_g10_j441_skip_keeps_every_refusal(platform, command, cwd, home_text, win32_kind, linux_kind):
    args = {'command': at_backslash(command), 'Cwd': cwd}
    said = guard.judge({'toolCall': {'name': 'run_command', 'args': args}}, home_text, platform)
    kinds = [kind for kind, text in guard.CLAUDE_FILE_TEXTS.items() if said and said.endswith(text)]
    assert (kinds[0] if kinds else said) == (win32_kind if platform == 'win32' else linux_kind), said


# Review findings I1-I4 (j422 fix round): Windows drops a name's trailing dots and spaces; a relative path inside a
# program after a cd; a mention hidden by Bash's backslash removal; a reader's output piped into a writer.
G11_ROUND_BOTH = [
    '''python -c "open('.claude/session-roles/dashboard/requests./a.json', 'w')"''',  # I1
    'Set-Content .claude/session-roles/dashboard/requests./a.json 1', 'echo x > .claude/session-roles/dashboard/requests./a.json',
    '''cd .claude/session-roles/dashboard && python -c "open('requests/a.json','w').write('x')"''',  # I2
    '''cd .claude/session-roles && python -c "open('dashboard/requests/a.json','w').write('x')"''',
    '''cd .claude/session-roles/dashboard && node -e "require('fs').writeFileSync('requests/a.json','x')"''',
    f'ls {REQUESTS} | xargs rm',  # I4
]
G11_ROUND_LINUX = [  # I3: `req@uests` is `requests` once Bash drops the backslash; the heredoc's write must still count
    f"cat .claude/session-roles/dashboard/req@uests/a.json; python3 <<'EOF'\nopen('{REQUESTS}/b.json','w').write('x')\nEOF",
]
G11_ROUND_WINDOWS = [  # I4
    f"Get-Item {PS_REQUESTS} | % {{ Set-Content (Join-Path $_ 'cap.json') '{{}}' }}",
    f"Get-ChildItem {PS_REQUESTS}@a.json | Set-Content -Value '{{}}'",
]


@pytest.mark.parametrize('platform, command', [
    *((platform, command) for command in G11_ROUND_BOTH for platform in ('linux', 'win32')),
    *(('linux', command) for command in G11_ROUND_LINUX), *(('win32', command) for command in G11_ROUND_WINDOWS)])
def test_g11_review_round_refuses(platform, command, home):
    said = g10(command, home, platform, '/work/app' if platform == 'linux' else 'C:/w') or ''
    assert 'guard G11' in said and 'request folder' in said, said


@pytest.mark.parametrize('platform, command', [
    ('linux', f'ls {REQUESTS} | head'), ('win32', f'ls {REQUESTS} | head'),  # a reader into a reader
    ('win32', f'Get-ChildItem {PS_REQUESTS} | Select-Object Name')])
def test_g11_review_round_allows_a_reader_into_a_reader(platform, command, home):
    assert g10(command, home, platform, '/work/app' if platform == 'linux' else 'C:/w') is None


def _ts_set(source, name):
    """The words of `const <name> = new Set([...])` in a mod's source."""
    found = re.search(rf'const {name} = new Set\(\[(.*?)\]\)', source, re.DOTALL)
    assert found, name
    return frozenset(re.findall(r"'([^']*)'", found.group(1)))


def test_g11_word_lists_are_the_mods():
    """M1: one reader and pipe filter list in both guards."""
    source = (ROOT / 'mods' / 'guard' / 'hooks' / 'requests.ts').read_text(encoding='utf-8')
    assert _ts_set(source, 'READERS') == guard._READERS
    assert _ts_set(source, 'FILTERS') == guard._FILTERS


def test_g11_texts_are_the_mods():
    """Same id and text as the Claude guard: the shared sentence appears verbatim in requests.ts."""
    source = (ROOT / 'mods' / 'guard' / 'hooks' / 'requests.ts').read_text(encoding='utf-8')
    for text in (guard.CAP_TAIL, guard.REQUEST_LINE_TEXT, guard.BUDGET_TEXT):
        assert f'"{text}"' in source, text
    assert guard.requests_refusal('x').startswith('guard G11: `x` ')


# Fix round 3 (j422 re-review R1-R8): G11 judges the whole line. A line naming the folder runs only as one plain read.
# Re-review inputs verbatim; B is a backslash (judged without the `@` swap: `@{` is PowerShell's).
B = chr(92)
DASHBOARD = '.claude/session-roles/dashboard'
PS_DASHBOARD = B.join(['.claude', 'session-roles', 'dashboard'])
PS_FOLDER = PS_DASHBOARD + B + 'requests'
NEWLINE = chr(10)
G11_RE_REVIEW = [
    f'ls {REQUESTS} | head -1 | xargs rm', f'ls {REQUESTS} | sort | xargs rm',  # R1: filters, then a writer
    'Get-ChildItem ' + PS_FOLDER + ' | Select-Object -First 1 | xargs rm',
    'Get-ChildItem ' + PS_FOLDER + ' | Sort-Object Name | ForEach-Object { Remove-Item $_ }',
    'Get-ChildItem ' + PS_FOLDER + ' | Sort-Object { Remove-Item $_.FullName }',  # R2: a filter's script block
    'Get-ChildItem ' + PS_FOLDER + ' | Select-Object @{e={ Remove-Item $_.FullName }}',
    f'cd {DASHBOARD} && ls requests | xargs rm',  # R3
    f'cd {DASHBOARD} && dd if=x of=requests/a.json', f'cd {DASHBOARD} && tool --out=requests/a.json',  # R4
    f'cd {DASHBOARD} && curl --output=requests/a.json https://example.invalid',
    f'cd {DASHBOARD} && FILE=requests/a.json python w.py', f'cd {DASHBOARD} && python -c "p=requests/a.json"',
    'Set-Location ' + PS_DASHBOARD + '; Set-Content -Path:requests' + B + 'a.json 1',
    'Set-Location ' + PS_DASHBOARD + '; 1 | Out-File -FilePath:requests' + B + 'a.json',
    NEWLINE.join([f"cd {DASHBOARD} && python - <<'EOF'", "open('requests/a.json','w')", 'EOF']),  # R4b: bodies
    f'''cd {DASHBOARD} && python3 <<< "open('requests/a.json','w')"''',
    NEWLINE.join(['Set-Location ' + PS_DASHBOARD, "@'", "open('requests/a.json','w')", "'@ | python"]),
    f'cd {DASHBOARD} && echo x > req*/a.json', f'cd {DASHBOARD} && cp x req*/',
    f'echo x > {DASHBOARD}/../dashboard/requests/a.json', f'echo x > {REQUESTS}/./a.json',  # R8: folded
    f'ls {REQUESTS} | sort -ro {REQUESTS}/a.json',  # a filter's own words naming the folder
    f'ls {REQUESTS} | sort -o /tmp/list.txt',  # an output option
]
IN_DASHBOARD = {'linux': f'/work/app/{DASHBOARD}', 'win32': f'C:/w/{DASHBOARD}'}
IN_FOLDER = {'linux': f'/work/app/{REQUESTS}', 'win32': f'C:/w/{REQUESTS}'}
# Were allowed before round 3: a redirect, a chain, a runner; R6's false refusals, accepted. (command, cwd kind)
G11_NOW_REFUSED = [
    (f'ls -la {REQUESTS}/ 2>/dev/null', None), (f'Get-ChildItem {PS_REQUESTS} -Filter *.json 2>$null', None),
    (f'cd {REQUESTS} && ls', None), (f'Set-Location {PS_REQUESTS}; Get-ChildItem', None),
    (f'bash -c "cat {REQUESTS}/cap.json"', None), (f'cat {REQUESTS}/cap.json > /tmp/copy.json', None),
    (f'cat {REQUESTS}/a.json | python -m json.tool', None),  # R6
    (f'Get-ChildItem {PS_REQUESTS} | Out-File C:@tmp@list.txt', None),
    (f"Get-ChildItem {PS_REQUESTS} | Where-Object {{$_.Name -like '*.json'}}", None),
    (f'cd {REQUESTS}; ls | sort', None),
    ('echo x > requests/a.json', IN_DASHBOARD),  # a session in the dashboard
    ('ls | sort', IN_FOLDER),  # a pipe from a session inside the folder
]
G11_FIX3_ALLOWED = [
    ('ls requests | head', IN_DASHBOARD), (f'ls {REQUESTS} | grep json', None),
    (f'Get-Content {PS_REQUESTS}@a.json | ConvertFrom-Json', None),
    (f"Get-ChildItem {PS_REQUESTS} | Where-Object Name -like '*.json'", None),
    ('grep -l x requests/*', IN_DASHBOARD), ('ls', IN_FOLDER),
    ('cat .claude/rules/sessions.md', None), ('echo x > .claude/session-roles/roadmap/a.json', None),
    ('cat .claude/session-roles/dashboard/index.html', None), ('echo x > src/api/requests.json', None),
    ('python -c "import requests"', None),
]


def judged_raw(command, home, platform, cwd='C:/w'):
    args = {'command': command, 'Cwd': cwd}
    return guard.judge({'toolCall': {'name': 'run_command', 'args': args}}, home.as_posix(), platform)


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command', G11_RE_REVIEW)
def test_g11_round_3_refuses_the_re_review_forms(command, platform, home):
    said = judged_raw(command, home, platform, '/work/app' if platform == 'linux' else 'C:/w') or ''
    assert 'guard G11' in said and 'request folder' in said, said


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command, cwd', G11_NOW_REFUSED)
def test_g11_round_3_refuses_what_is_no_plain_read(command, cwd, platform, home):
    said = g10(command, home, platform, cwd[platform] if cwd else ('/work/app' if platform == 'linux' else 'C:/w'))
    assert 'guard G11' in (said or '') and 'request folder' in said, said


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command, cwd', G11_FIX3_ALLOWED)
def test_g11_round_3_allows_a_plain_read_and_other_folders(command, cwd, platform, home):
    assert g10(command, home, platform, cwd[platform] if cwd else ('/work/app' if platform == 'linux' else 'C:/w')) is None


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g11_round_3_budget_only_right_after_models(platform, home):
    """R7: `pi models list --apply` and job texts naming the words apart are no budget run (G7 refuses them here)."""
    for command in ('python sessions.py pi models list --apply', 'python sessions.py pi models --x budget',
                    'python sessions.py jobs add "pi models need a budget apply step"'):
        assert 'guard G11' not in (g10(command, home, platform) or ''), command
    assert 'pi models budget' in (g10('python sessions.py pi models -- budget x', home, platform) or '')


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g11_round_3_cost_cap(platform, home):
    """R5: a line over 64 KB that names requests is refused unread (fix 4: no cd walk; session-roles named counts)."""
    for command in ('cd .claude/session-roles; ' * 501 + 'echo requests', 'echo ' + 'x' * (66 * 1024) + ' requests'):
        assert 'guard G11' in (g10(command, home, platform) or ''), command[:30]
    assert g10('cd a; ' * 501 + 'cat a.json', home, platform) is None
    assert g10('echo ' + 'x' * (66 * 1024), home, platform) is None


# Fix round 4 (j422 re-review S1-S8). Smart quotes built by code.
SINGLES, DOUBLES, TICK = chr(0x2018) + chr(0x2019), chr(0x201C) + chr(0x201D), chr(96)
G11_FIX4_REFUSED = [
    f'cat {REQUESTS}/a.json {TICK}{NEWLINE}cp x {REQUESTS}/b.json{TICK}{NEWLINE}',  # S1: backtick-newline
    f'D={DASHBOARD}; echo x > $D/requests/a.json',  # S2: paths built at run time
    f'''python -c "import os; os.chdir('{DASHBOARD}'); open('requests/a.json','w')"''',
    NEWLINE.join(["python - <<'EOF'", f"import os; os.chdir('{DASHBOARD}'); open('requests/a.json','w')", 'EOF']),
    f'git -C {DASHBOARD} checkout x -- requests/a.json',
    f'cp x {DASHBOARD}/re$(echo q)uests/a.json', f'cp x {DASHBOARD}/req$()uests/a.json',
    'cp x ' + DASHBOARD + '/req${X}uests/a.json',
    f'cp x .claude/session-ro{SINGLES}les/dashboard/requests/a.json',  # S4
    f'cp x {DASHBOARD}/req{DOUBLES}uests/a.json',
    f'ls {REQUESTS} | sort -ro /tmp/x', f'ls {REQUESTS} | sort --o=/tmp/x',  # S5: output options
    f"ack --pag='tee x' -h x {REQUESTS}/f",
]
G11_FIX4_ALLOWED = [
    f'cat {REQUESTS}/a.json{NEWLINE}',  # S6: a trailing line end
    f'cat {REQUESTS}/a.json', 'ls .claude/session-roles/coordinator/', 'python -c "import requests"',  # S2
]


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command', G11_FIX4_REFUSED)
def test_g11_fix_4_refuses(command, platform, home):
    said = judged_raw(command, home, platform, '/work/app' if platform == 'linux' else 'C:/w') or ''
    assert 'guard G11' in said and 'request folder' in said, said


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command', G11_FIX4_ALLOWED)
def test_g11_fix_4_allows(command, platform, home):
    assert judged_raw(command, home, platform, '/work/app' if platform == 'linux' else 'C:/w') is None


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g10_fix_4_smart_quotes_dropped(platform, home):
    """S4: PowerShell joins smart quotes like plain ones; G10 shares the hidden set."""
    said = judged_raw(f'cat ~/.claude/.cred{SINGLES}entials.json', home, platform) or ''
    assert 'guard G10' in said, said


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g11_fix_4_many_parents_fold_in_linear_time(platform, home):
    """S8: `.` and `..` folded in one pass: a session folder and a command word of 20000 `..` (growth ratio)."""
    def parents(size):
        return times('a/', 20000 * size) + times('../', 20000 * size) + 'x'
    single, quadruple, ratio = growth(parents, lambda path: judged_raw(f'cat {path}', home, platform, path))
    assert ratio < GROWTH_BOUND, (single, quadruple)


# Fix round 5 (j422 re-review U1-U6). Control characters and backslashes built by code.
CR, FS = chr(13), chr(0x1C)  # FS: whitespace to str.split, not to JS: both guards refuse (U5)
G11_FIX5_REFUSED = [
    f'cat {REQUESTS}/a.json {B}{NEWLINE}cp x {REQUESTS}/b.json',  # U1: no continuation joined in any shell
    f'cat {REQUESTS}/a.json {B}{CR}{NEWLINE}cp x {REQUESTS}/b.json',
    f'''python -c "open('{DASHBOARD}/'+'requests'+'/a.json','w')"''',  # U2: joins, globs, variables
    f"Set-Content ('{DASHBOARD}/'+'requests/a.json') x",
    "d=['session-roles','dashboard','requests']; open('.claude/'+'/'.join(d)+'/a','w')",
    f'cp x {DASHBOARD}/%VAR%/a.json', f'rm {DASHBOARD}/*/a.json', f'sed -i s/5/500/ {DASHBOARD}/*/*.json',
    f'cd {DASHBOARD} && cp x [r]equests/a.json', f'cd {DASHBOARD} && cp x ?equests/a.json',
    'cp x .claude/session-ro$(echo l)es/dashboard/requests/a.json',  # U3: dashboard then requests
    'cp x .claude/sess${E}ion-roles/dashboard/requests/a.json', 'cp x .claude/*/dashboard/requests/a.json',
    f'ls{FS}{REQUESTS}',  # U5
]
G11_FIX5_ALLOWED = [
    f'cat {REQUESTS}/a.json{CR}{NEWLINE}',  # U1: a trailing line end
    f'ls {REQUESTS}/*.json',  # U2: a plain read with a glob
    'cat src/dashboard/requests/a.json',  # U3: a plain read
    f'Get-ChildItem {PS_FOLDER} -Force', f'Get-Content {PS_FOLDER}{B}a.json -Encoding utf8',  # U4: case-blind -o
    f'Get-ChildItem {PS_FOLDER} | Sort-Object -Property Name',
    f'Get-ChildItem {PS_FOLDER} | Select-Object -ExpandProperty Name',
]


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command', G11_FIX5_REFUSED)
def test_g11_fix_5_refuses(command, platform, home):
    said = judged_raw(command, home, platform, '/work/app' if platform == 'linux' else 'C:/w') or ''
    assert 'guard G11' in said and 'request folder' in said, said


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command', G11_FIX5_ALLOWED)
def test_g11_fix_5_allows(command, platform, home):
    assert judged_raw(command, home, platform, '/work/app' if platform == 'linux' else 'C:/w') is None


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g11_fix_5_session_under_roles_refuses_a_run_time_path(platform, home):
    """U6: a session folder under session-roles counts as a session-roles part: `$` in a non-read line refuses."""
    said = judged_raw('cp x re$(echo q)uests/a.json', home, platform, IN_DASHBOARD[platform]) or ''
    assert 'guard G11' in said, said


# Fix round 6 (j422 re-review V1-V3).
P_DASHBOARD = 'C:/p/.claude/session-roles/dashboard'
G11_FIX6_REFUSED = [
    f'cat x.json | sort -Ro {P_DASHBOARD}/r[e]quests/b.json',  # V1, V2: a filter's file argument may be its output
    f'cat x.json | sort -uRo {P_DASHBOARD}/re{B}quests/b.json', f'cat x.json | uniq - {P_DASHBOARD}/re{B}quests/b.json',
    f'cat x.json | uniq - {P_DASHBOARD}/r[e]quests/b.json',
    'cp x .claude/session-roles/dashboard/%VAR%/a.json',  # V3: still a variable
]
G11_FIX6_ALLOWED = [
    f'cat {REQUESTS}/a.json | jq .', f'cat {REQUESTS}/a.json | head -5', f'cat {REQUESTS}/a.json | grep -c x',
    f'Get-Content {PS_FOLDER}{B}a.json | Select-Object Name', f'cat {REQUESTS}/a.json | sort',
    'git log --format=%h -- session-roles',  # V3: one `%` is no variable
]


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command', G11_FIX6_REFUSED)
def test_g11_fix_6_refuses(command, platform, home):
    said = judged_raw(command, home, platform, '/work/app' if platform == 'linux' else 'C:/w') or ''
    assert 'guard G11' in said and 'request folder' in said, said


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('command', G11_FIX6_ALLOWED)
def test_g11_fix_6_allows(command, platform, home):
    assert judged_raw(command, home, platform, '/work/app' if platform == 'linux' else 'C:/w') is None



# j449 (requests.ts globsBeforeStopsMarked): a glob right before `=` or `:` names no folder (a regex's `@s*=`); one
# ending at a quote, a separator or a blank still counts (find -path, Python's glob, PowerShell's -Path expand it).
G11_J449_ALLOWED = [
    ('linux', 'cat > "$TEMP/scratch/cmp.py" <<\'EOF\'\n'
              "import re\nprint(re.findall(r'INSET_CM@s*=', open('x').read()))\nEOF"),
    ('win32', 'python "C:@Users@Robin@AppData@Local@Temp@scratch@cmp.py"; '
              "Select-String -Path Scripts@py@kit_plans.py -Pattern 'INSET_CM@s*='"),
    ('linux', 'grep -n "KIT_A@s*=" -A16 Scripts/py/layout.py; grep -n "def _store@|def _block" Scripts/py/layout.py'),
    ('linux', 'sed -E "s/^@s*name@s*:/name:/" a.yml > b.yml'),
]
G11_J449_REFUSED = [
    ('linux', "find . -path '*/s*/dashboard/*' -exec cp x {} +"),  # a quoted glob find expands
    ('linux', 'cp x .claude/s*/dashboard/*/a.json'),  # an unquoted glob reaching the folder
    ('win32', 'Copy-Item x .claude@s*@dashboard@$name'),  # a backslash path, a variable for the last name
    ('win32', 'Set-Content -Path:.claude@s*@dashboard@*@a.json 1'),  # a glob after `:` starts a path
    ('linux', '''python -c "m = {'.claude/s*': 'dashboard'}; w(m)"'''),  # a string ends before `:`: its glob counts
]


# j449 I1, ruled blind spot (requests.ts header): a marked glob whose `=` the line strips at run time is allowed, as
# `tr -d X` on `sessXion-roles` was before j449. Pinned so a change to the verdict is seen.
G11_J449_RULED_BLIND = [('linux', 'cp x $(echo .claude/s*=/d*=/r*=/ | tr -d =)')]


@pytest.mark.parametrize('platform, command', G11_J449_ALLOWED + G11_J449_RULED_BLIND)
def test_g11_j449_allows_a_regex_glob_before_a_name_end(platform, command, home):
    assert g10(command, home, platform, '/work/app' if platform == 'linux' else 'C:/w') is None


@pytest.mark.parametrize('platform, command', G11_J449_REFUSED)
def test_g11_j449_still_refuses_a_glob_that_can_be_the_folder(platform, command, home):
    said = g10(command, home, platform, '/work/app' if platform == 'linux' else 'C:/w') or ''
    assert 'guard G11' in said and 'request folder' in said, said


# j452 (requests.ts spells): a name spelled with bracket classes or brace alternation counts as `req*` does; its first
# letter pinned (a literal or a class holding no other letter); a glob before `=` or `:` still names no folder (j449).
G11_J452_REFUSED = [
    ('linux', 'cp x .claude/s[e]ssion-roles/d[a]shboard/r[e]quests/a.json'),  # the finding's line
    ('linux', 'cp x .claude/[s]ession-roles/d[a]shboard/r[e]quests/a.json'),
    ('linux', 'cp x .claude/[s]ession-roles/dashboard/requests/a.json'),
    ('linux', 'cp x .claude/session-roles/d[a]shboard/r[e]quests/a.json'),
    ('linux', 'cp x .claude/s[e]ssion-roles/d[a-z]shboard/[rR]equests/a.json'),
    ('linux', 'cp x .claude/S[E]SSION-roles/D[A]SHBOARD/R[E]QUESTS/a.json'),  # any case
    ('linux', 'cp x .claude/{session,x}-roles/d{a,x}shboard/r{e,x}quests/a.json'),  # brace alternation
    ('linux', 'cp x .claude/{s,x}ession-roles/{dash,x}board/{r,x}equests/a.json'),
    ('linux', 'cp x .claude/s{e{s,x},y}sion-roles/d{a..a}shboard/r{,e}{e,q}quests/a.json'),  # nested, range, empty
    ('linux', 'cp x s[e]ssion-roles/d[a]shboard/r[e]quests/'),
    ('linux', 'cp x .claude/s[^x]ssion-roles/d[^x]shboard/r[^x]quests/a.json'),  # a caret negates: not cmd's escape
    ('linux', '''python -c "open('/'.join(['.claude', 's[e]ssion-roles', 'd[a]shboard', 'r[e]quests', 'a.json']), 'w')"'''),
    ('linux', 'cd .claude/s[e]ssion-roles/d[a]shboard && cp x r[e]quests/'),
    ('linux', 'find . -path "*/s[e]ssion-roles/*/r[e]quests" -exec cp x {} +'),
    ('linux', 'cp x C:@p@.claude@s[e]ssion-roles@d[a]shboard@r[e]quests@a.json'),  # backslash separators
    ('win32', 'Copy-Item x -Destination .claude@s[e]ssion-roles@d[a]shboard@r[e]quests'),
    ('win32', 'Copy-Item x -Destination .claude@{session,x}-roles@d[a]shboard@r{e,x}quests@a.json'),
    ('win32', 'Copy-Item x -Destination:C:@p@.claude@[s]ession-roles@[d]ashboard@[r]equests'),
    ('linux', '''python -c "re.sub(r'@s[a-z-]*', '', t)"'''),  # accepted false refusal (requests.ts header)
    # review I1: a class holding a POSIX member (its `:` or `=` once cut the part), a comma inside a class
    ('linux', 'cp x .claude/s[[:alpha:]]ssion-roles/d[[:alpha:]]shboard/r[[:alpha:]]quests/a.json'),
    ('linux', 'cp x $R/s[[:alpha:]]ssion-roles/d[[:alpha:]]shboard/r[[:alpha:]]quests/a.json'),
    ('linux', 'cp x .claude/s[[=e=]]ssion-roles/d[[=a=]]shboard/r[[=e=]]quests/a.json'),
    ('linux', 'cp x .claude/[s,]ession-roles/[d,]ashboard/[r,]equests/a.json'),
    ('linux', 'cd .claude/[s,]ession-roles/dashboard && cp x requests/'),
    # review M1: a brace range at the first letter (Bash expands it to words, one of them the name)
    ('linux', 'cp x .claude/{r..s}ession-roles/{c..d}ashboard/{q..r}equests/a.json'),
    # review M2: list items, `session-roles` built at run time; a closing bracket left on the last item
    ('linux', '''python -c "glob.glob('/'.join([R, 'd[a]shboard', 'r[e]quests']))"'''),
    ('linux', '''python -c "import glob, os; glob.glob(os.path.join(R,'d[a]shboard','r[e]quests'))"'''),
    ('win32', "Copy-Item x -Destination (Join-Path R 'd[a]shboard','r[e]quests')"),
    ('linux', '''python -c "shutil.copy('x', '/'.join(['.claude', 's[e]ssion-roles']) + D)"'''),
]
G11_J452_ALLOWED = [
    ('linux', 'cat docs/[abc]/notes.md'),  # a plain read of an unrelated class
    ('linux', "grep '[0-9]' file.txt"),
    ('linux', 'cat .claude/s[e]ssion-roles/d[a]shboard/r[e]quests/a.json'),  # reading the folder stays allowed
    ('linux', 'sed -E "s/[a-z]*//" a.txt > b.txt'),  # a wide class at the first letter spells no name
    ('linux', 'sed -E "s/^s[a-z]*=//" a.ini > b.ini'),  # j449: a glob right before `=` names no folder
    ('linux', 'sed -E "s/^s[e]ssion-roles://" a.yml > b.yml'),
    ('linux', 'cp x src/{a,b}/r.json'),
    ('linux', 'echo {session,x} > out.txt'),  # no `-roles`: no name
    ('linux', 'git log --oneline -- "src/[s]*.py" > log.txt'),
    ('linux', 'sed "s/s[^x]ssion-roles=//" a > b'),  # review M3: as `s[e]ssion-roles=` (j449), a caret opening a class
]


@pytest.mark.parametrize('platform, command', G11_J452_REFUSED)
def test_g11_j452_refuses_a_name_spelled_with_classes_or_braces(platform, command, home):
    said = g10(command, home, platform, '/work/app' if platform == 'linux' else 'C:/w') or ''
    assert 'guard G11' in said and 'request folder' in said, said


@pytest.mark.parametrize('platform, command', G11_J452_ALLOWED)
def test_g11_j452_allows_a_class_or_brace_spelling_no_name(platform, command, home):
    assert g10(command, home, platform, '/work/app' if platform == 'linux' else 'C:/w') is None


# j472: raw G11 input with a fictional non-reader. Keep paired with requests.test.ts.
@pytest.mark.parametrize('line,refused', [
    ('fixture $R/{x,dashboard/requests}/a.json', True),
    ('fixture @(session|x)-roles/@(dashboard|x)/@(requests|x)', True),
    ('fixture root/{dashboard/requests,unrelated}/a.json', True),
    ('fixture root/{other,Dashboard/Requests,more}/a.json', True),
    ('fixture root/@(x|dashboard)/@(requests|x)/a.json', True),
    ('fixture root/@(Dashboard|x)/requests/a.json', True),
    ('fixture root/{other,dashboard/notes}/a.json', False),
    ('fixture root/@(dashboard|x)/@(other|x)/a.json', False),
    ('fixture root/{dashboard/other,notes/requests}/a.json', False),
    ('fixture root/pre{x,dashboard/requests}/item', False),
    ('fixture root/{x,dashboard/requests}.log', False),
    ('fixture root/@(dashboard|x)/@(requests-old|x)/item', False),
    ('fixture root/{src,lib}/requests/a.json', False),
    ('fixture root/{src,lib}/dashboard/requests/../notes/item', False),
    ('fixture root/@(src|lib)/dashboard/requests/../notes/item', False),
    ('cat .claude/session-roles/dashboard/requests/a.json', False),
    ('fixture root/' + '@(main|other)/' * 12 + '{other,dashboard/requests}/item', True),
    ('fixture root/{' + 'notes/x,' * 128 + 'dashboard/requests-old}/item', False),
])
def test_g11_j472_whole_request_paths_across_alternatives(line, refused):
    reason = guard.requests_line_refusal(line, 'Q:/Fixture')
    if refused:
        assert 'request folder' in (reason or '')
    else:
        assert reason is None  # j509 F5: `@(a|x)/@(b|x)` as `*/*` no longer names the Pi budget file


# j509 G5 (review part 2): extglob groups as braces. Keep paired with extglob.test.ts. Since F5 `*/*` no longer names
# the Pi budget file: the request folder clause itself sees the probe's first four.
@pytest.mark.parametrize('line,reason', [
    ('cp x $R/@(dashboard|x)/./@(requests|x)/a.json', 'request folder'),
    ('cp x $R/@(dashbo~1|x)/@(reques~2|x)/a.json', 'request folder'),
    ('cp x $R/@(d*|x)/@(r*s|x)/a.json', 'request folder'),
    ('cp x $R/@(d[a]shboard|x)/@(r[e]quests|x)/a.json', 'request folder'),
    ('cp x .claude/@(sess|x)ion-roles/@(dash|x)board/@(req|x)uests/a.json', 'request folder'),
    ('cp x .claude/?(sess|x)ion-roles/?(dash|x)board/?(req|x)uests/a.json', 'request folder'),
    ('cp x .claude/*(sess|x)ion-roles/*(dash|x)board/*(req|x)uests/a.json', 'request folder'),
    ('cp x .claude/+(sess|x)ion-roles/+(dash|x)board/+(req|x)uests/a.json', 'request folder'),
    ('cp x .claude/@(sess)ion-roles/@(dash)board/+(req)uests/a.json', 'request folder'),
    ('cp x .claude/s!(x)ssion-roles/d!(x)shboard/r!(x)quests/a.json', 'request folder'),
    ('cp x $R/@(@(dash|x)board|y)/@(req|x)uests/a.json', 'request folder'),
    ('cp x $R/@(dash|x)board/./@(req|x)uests/a.json', 'request folder'),
    ('cp x $R/@(dash|x)board/z/../@(req|x)uests/a.json', 'request folder'),
    ('cp x $R/@(dash|x)board./@(req|x)uests./a.json', 'request folder'),
    ('cp x .claude/@(sessio~1|x)/@(dashbo~1|x)/@(reques~1|x)/a.json', 'request folder'),
    ('cp x $R/d@(ashbo~1|x)/r@(eques~2|x)/a.json', 'request folder'),
    ('cp x $R/d@(a*|x)/r@(e*s|x)/a.json', 'request folder'),
    ('cp x $R/d@([a]shboard|x)/r@([e]quests|x)/a.json', 'request folder'),
])
def test_g11_j509_extglob_groups_count(line, reason):
    assert reason in (guard.requests_line_refusal(line, 'C:/Dev/Acme') or '')


@pytest.mark.parametrize('line', ['cp x @(dash|x)board/@(req|x)uests/a.json', 'cp x dashboard/@(x|y)/a.json',
                                  'cp x dashboard/!(x)/a.json'])
def test_g11_j509_extglob_inside_session_roles(line):
    assert 'request folder' in (guard.requests_line_refusal(line, 'C:/Dev/Acme/.claude/session-roles') or '')


@pytest.mark.parametrize('line', ['cat .claude/session-roles/dashboard/requests/a.json', 'ls @(src|lib)',
                                  'cp @(a|b).txt out/', 'cp x src/@(dashboard|x)/notes/a.json',
                                  'cp x src/!(requests)/a.json', 'git status', '$items = @(Get-ChildItem src)'])
def test_g11_j509_extglob_ordinary_lines_run(line):
    assert guard.requests_line_refusal(line, 'C:/Dev/Acme') is None


# requests.ts fileTextHeader: the cases of mods/guard/tests/requests.test.ts, both ways.
BOARD_FOLDER = '.claude/session-roles/dashboard/requests'


def heredoc_line(header, *body):
    return '\n'.join([header, *body, 'EOF'])


@pytest.mark.parametrize('header', ["cat > tool.py <<'EOF'", "cat <<'EOF' > C:/Dev/Acme/scripts/tool.py",
                                    'cat >> notes.md <<"EOF"'])
def test_g11_a_heredoc_that_only_writes_a_file_runs(header):
    line = heredoc_line(header, f"open('{BOARD_FOLDER}/a.json')", "os.path.join('.claude', 'session-roles', f'{n}')")
    assert guard.requests_line_refusal(line, 'C:/Dev/Acme', bash=True) is None
    assert 'guard G11' in guard.requests_line_refusal(line, 'C:/Dev/Acme')  # review I1: PowerShell has no heredoc


@pytest.mark.parametrize('line', [
    *(heredoc_line(header, f'echo > {BOARD_FOLDER}/a.json') for header in (
        'cat > tool.py <<EOF', "bash <<'EOF'", "python - <<'EOF' > out.txt", "cat <<'EOF' | bash", "tee tool.py <<'EOF'",
        "cat > >(bash) <<'EOF'", "cat > /dev/tcp/localhost/8080 <<'EOF'", "cat > /proc/self/fd/1 <<'EOF'",
        "cat > $OUT <<'EOF'", "cd x && cat > tool.py <<'EOF'", "cat > /./proc/self/fd/1 <<'EOF'",
        "cat > //proc/self/fd/1 <<'EOF'", "cat > ~/../../proc/1/fd/0 <<'EOF'", "cat > ../../proc/1/fd/0 <<'EOF'",
        "cat > //./pipe/x <<'EOF'", "cat > /DEV/tcp/localhost/80 <<'EOF'", "cat > pi/models.json <<'EOF'",
        "cat > ./pi/MODELS~1.JSO <<'EOF'")),
    heredoc_line(f"cat > {BOARD_FOLDER}/a.json <<'EOF'", '{}'),
    heredoc_line("cat > tool.py <<'EOF'", 'x', 'EOF', f'cp a {BOARD_FOLDER}/', "cat <<'EOF'"),
    heredoc_line("cat > tool.py <<'EOF'", 'x') + f'\ncp a {BOARD_FOLDER}/',
    f"cat > tool.py <<'EOF'\necho > {BOARD_FOLDER}/a.json",
    heredoc_line("cat > tool.py <<'EOF'", f'echo > {BOARD_FOLDER}/a.json').replace('\n', '\r\n'),
])
def test_g11_every_other_heredoc_stays_refused(line):
    assert 'guard G11' in (guard.requests_line_refusal(line, 'C:/Dev/Acme', bash=True) or '')


def test_g11_a_session_inside_the_folder_stays_refused():
    assert guard.requests_line_refusal(heredoc_line("cat > a.json <<'EOF'", '{}'), f'C:/Dev/Acme/{BOARD_FOLDER}', bash=True)


@pytest.mark.parametrize('target', ['/c/Dev/Acme/a.py', '/tmp/a.py', '~/a.py'])
def test_g11_a_target_under_a_drive_or_tmp_runs(target):
    line = heredoc_line(f"cat > {target} <<'EOF'", f"open('{BOARD_FOLDER}/a.json')")
    assert guard.requests_line_refusal(line, 'C:/Dev/Acme', bash=True) is None


G11_J452_CRAFTED = [
    pytest.param(lambda size: 'cp x ' + times('.claude/s[e]ssion-roles/d[a]shboard/r{e,x}', 1500 * size),
                 id='spelled-folder-run'),
    pytest.param(lambda size: 'cp x .claude/s' + times('[e', 20000 * size), id='bracket-e-run'),
    pytest.param(lambda size: 'cp x .claude/s' + times('{e,', 20000 * size), id='brace-e-comma-run'),
    pytest.param(lambda size: 'cp x .claude/s' + times('{e,x}', 15000 * size) + 'ssion-roles', id='brace-pair-run'),
    pytest.param(lambda size: 'cp x .claude/s' + times('{', 15000 * size) + 'e,x' + times('}', 15000 * size)
                 + 'ssion-roles', id='brace-nest'),
    pytest.param(lambda size: 'cp x .claude/s' + times('{e..x}', 15000 * size), id='brace-range-run'),
    pytest.param(lambda size: 'cp x .claude/s' + times(',s', 20000 * size), id='list-items'),
    pytest.param(lambda size: 'cp x .claude/s' + times('{s,', 10000 * size) + times('}', 10000 * size),
                 id='nested-alternation'),
]


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('shape', G11_J452_CRAFTED)
def test_g11_j452_crafted_classes_and_braces_are_linear(shape, platform, home):
    """Growth ratio: tests/growth.py."""
    single, quadruple, ratio = growth(shape, lambda command: g10(command, home, platform))
    assert ratio < GROWTH_BOUND, (single, quadruple)

# --- j396 M6: an exception in G5 never skips the other rules ---

def test_a_raising_g5_skips_only_g5(home, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError('G5 bug')
    monkeypatch.setattr(guard, 'search_refusal', broken)
    assert 'guard G7' in (verdict(f'python3 {SESSIONS} status', home) or '')
    assert 'guard G7' in (verdict(f'bash -c "python3 {SESSIONS} status"', home) or '')
    assert 'guard G7' in (winverdict(f'python {WIN_SESSIONS} key s on', home) or '')
    assert 'guard G7' in (winverdict(f'cmd /c "python {WIN_SESSIONS} key s on"', home) or '')
    assert verdict('find / -name x', home) is None  # G5 itself: no refusal, no crash
    assert winverdict('gci -Recurse C:/', home) is None


# j603, j486: twin of requests.test.ts J603_CASES, verbatim (`@` a backslash). Regex text in a heredoc body names no
# folder; plain reads chain with each other (no cd), the request folder only.
G11_J603 = [
    ('python - <<\'EOF\'\nimport pathlib, re\np = pathlib.Path(\'docs/2026-12-15-j596-testing-overhaul-summary.md\')\nt = p.read_text(encoding=\'utf-8\')\nn = len(re.findall(r\'@*@*\', t))\nt = re.sub(r\'@*@*(.+?)@*@*\', r\'@1\', t)\ntmp = p.with_suffix(\'.tmp\'); tmp.write_bytes(t.encode(\'utf-8\')); tmp.replace(p)\nprint(n)\nEOF\ngit add docs/2026-12-15-j596-testing-overhaul-summary.md docs/2026-12-15-j577-testing-review-rule-drafts.md && git commit -q -m "j596: testing overhaul package rev 4 and plain summary" -- docs/2026-12-15-j596-testing-overhaul-summary.md docs/2026-12-15-j577-testing-review-rule-drafts.md && git log --oneline -1', 'allow'),
    ('cd C:/Dev/Sinter && wc -c ~/.claude/CLAUDE.md; python - <<\'EOF\'\nimport re,pathlib\n# skill descriptions shipped\ntot=0;n=0\nfor p in pathlib.Path(\'skills\').glob(\'*/skill/SKILL.md\'):\n    t=p.read_text(encoding=\'utf-8\'); m=re.search(r\'^description:@s*(.*)$\',t,re.M)\n    if m: tot+=len(m.group(1)); n+=1\nprint(\'shipped skill descriptions\',n,tot)\nEOF\ngrep -n "j211@|hobbling" docs/knowledge/decisions/*.md | head; python "$HOME/.claude/skills/sessions/sessions.py" jobs --all 2>/dev/null | grep -iE "hobbl|j211" | cut -c1-200; grep -c "" rules/agents.md; grep -n "^- @|^| " rules/agents.md | wc -l', 'allow'),
    ('cd C:/Dev/App && ls .claude/session-roles/dashboard/requests', 'request'),
    ('grep -rn cap .claude/session-roles/dashboard/requests && ls .claude/session-roles/dashboard/requests', 'allow'),
    ('ls .claude/session-roles/dashboard/requests | head -5; cat .claude/session-roles/dashboard/requests/a.json', 'allow'),
    ('cd .claude/session-roles/dashboard/requests && cat a.json', 'request'),
    ('ls .claude/session-roles/dashboard/requests || cat .claude/session-roles/dashboard/requests/a.json', 'allow'),
    ("python - <<'EOF'\nimport re\nprint(re.sub(r'@*@*(.+?)@*@*', r'@1', t))\nEOF", 'allow'),
    ('cd x && cp a .claude/session-roles/dashboard/requests/', 'request'),
    ('ls .claude/session-roles/dashboard/requests && echo x > .claude/session-roles/dashboard/requests/a.json', 'request'),
    ('ls .claude/session-roles/dashboard/requests; rm .claude/session-roles/dashboard/requests/a.json', 'request'),
    ('ls .claude/session-roles/dashboard/requests & rm .claude/session-roles/dashboard/requests/a.json', 'request'),
    ('cd .claude/session-roles/dashboard/requests && ls | uniq - out', 'request'),
    ('cd .claude/session-roles/dashboard/requests', 'request'),
    ("python - <<'EOF'\nopen('.claude/session-roles/dashboard/requests/a.json', 'w').write('1')\nEOF", 'request'),
    ("python - <<'EOF'\nimport glob\nfor p in glob.glob('.claude/s*/x'): open(p + '/requests/a.json', 'w')\nEOF", 'request'),
    ("python - <<'EOF'\nimport glob\nd = glob.glob('.claude/s*/dashboard')[0] + D\nEOF", 'request'),
    ("python - <<'EOF'\nimport glob\nopen(glob.glob('.claude/s*/d*/r*')[0] + '/a.json', 'w')\nEOF", 'request'),
    ('cd .claude/s* && cp x $D/', 'request'),
    ('cd x && cat C:/Users/x/AppData/Local/sinter/pi/models.json', 'budget'),
    ('ls x && cat C:/Users/x/AppData/Local/sinter/pi/models.json', 'budget'),
    ("python - <<'EOF'\nfrom pathlib import Path\nfor p in Path('C:/Users/x/AppData/Local').glob('sinter/pi/*.json'): p.write_text('{}')\nEOF", 'budget'),
    ("python - <<'EOF'\nimport os\nopen(os.path.join(L, 'sinter', 'pi', 'models.json'), 'w')\nEOF", 'budget'),
    ("python - <<'EOF'\nimport glob, os\nopen(glob.glob(os.environ['SINTER_PI_STATE'] + '/*')[0], 'w')\nEOF", 'budget'),
    ('ls x && python sessions.py pi models budget openai 5', 'budget-run'),
    ("python - <<'EOF'\nopen('C:/Users/x/AppData/Local/sinter/pi/models.json', 'w')\nEOF", 'budget'),
    ('echo 1 > C:@Users@x@AppData@Local@sinter@pi@models.json', 'budget'),
    ("python - <<'EOF'\nopen('C:@Users@x@AppData@Local@sinter@pi@models.json', 'w')\nEOF", 'budget'),
    ("python - <<'EOF'\nopen(r'C:@Users@x@AppData@Local@sinter@pi@models.json', 'w')\nEOF", 'budget'),
    ("python - <<'EOF'\nimport glob\nfor p in glob.glob('C:/Users/x/AppData/Local/*/sinter/pi/*'): open(p, 'w')\nEOF", 'budget'),
    ("python - <<'EOF'\nimport glob\nfor p in glob.glob(r'C:@Users@x@AppData@Local@*@*@*'): open(p, 'w')\nEOF", 'budget'),
    ("python - <<'EOF'\nimport glob\nfor p in glob.glob(r'C:@Users@x@AppData@Local@sinter@pi@*'): open(p, 'w')\nEOF", 'budget'),
    ("python - <<'EOF'\nimport glob\nfor p in glob.glob(r'C:@Users@x@AppData@Local@*@*@models.json'): open(p, 'w')\nEOF", 'budget'),
    ('cp x C:/Users/x/AppData/Local/*/*/models.json', 'budget'),
    ('python -c "import glob,os; [open(p,\'w\').write(\'x\') for p in glob.glob(os.environ[\'LOCALAPPDATA\'] + r\'@*@*@models.json\')]"', 'budget'),
    ('python -c "import glob,os; [open(p,\'w\').write(\'x\') for p in glob.glob(os.environ[\'LOCALAPPDATA\'] + r\'@*sinter@pi@models.json\')]"', 'budget'),
    ('python -c "import glob,os; [open(p,\'w\').write(\'x\') for p in glob.glob(os.environ[\'LOCALAPPDATA\'] + r\'@?inter@pi@models.json\')]"', 'budget'),
    ('python -c "import glob,os; [open(p,\'w\').write(\'x\') for p in glob.glob(os.environ[\'LOCALAPPDATA\'] + rf\'@*@*@models.json\')]"', 'budget'),
    ('python -c "import glob,os; [open(p,\'w\').write(\'x\') for p in glob.glob(os.environ[\'LOCALAPPDATA\'] + r\'@*@*@*\')]"', 'budget'),
    ("python - <<'EOF'\nimport glob, os\nfor p in glob.glob(os.environ['LOCALAPPDATA'] + r'@*@*@models.json'): open(p, 'w').write('x')\nEOF", 'budget'),
    ("python - <<'EOF'\nfrom pathlib import Path\nfor p in Path(L).glob(pattern=r'@*@*@models.json'): p.write_text('x')\nEOF", 'budget'),
    ("Set-Content -Path $env:LOCALAPPDATA$r'@*@*@models.json' -Value x", 'budget'),
    ("Set-Content -Path $env:LOCALAPPDATA$r'@*@pi@models.json' -Value x", 'budget'),
    ("Set-Content -Path $r'@*@*@*@*@*@*@models.json' -Value x", 'budget'),
    ("Set-Content -Path $env:LOCALAPPDATA'@*@*@models.json' -Value x", 'budget'),
    ("python - <<'EOF'\nimport re, glob\nprint(re.findall(r'@*@*', t))\nglob.glob(L + r'@*@*@models.json')\nEOF", 'budget'),
]
G11_J603_WANTED = {'request': 'request folder', 'budget': 'Pi budget file', 'budget-run': 'pi models budget'}


@pytest.mark.parametrize('line, want', G11_J603)
def test_g11_j603_heredoc_regex_text_and_read_only_chains(line, want):
    reason = guard.requests_line_refusal(line.replace('@', B), 'C:/Work/App')
    if want == 'allow':
        assert reason is None
    else:
        assert G11_J603_WANTED[want] in (reason or ''), reason


G11_J603_SHAPES = [
    pytest.param(lambda size: f'''python -c "x = r'{times('@*', 15000 * size)}'"'''.replace('@', B), id='raw-escape-run'),
    pytest.param(lambda size: 'python -c "x = r' + times('"r@*', 10000 * size).replace('@', B), id='raw-left-open'),
    pytest.param(lambda size: times('cat <<A <<B' + NEWLINE, 4000 * size), id='heredoc-markers'),
    pytest.param(lambda size: NEWLINE.join(['python - <<EOF', times('s* x ', 10000 * size), 'EOF']), id='body-globs'),
    pytest.param(lambda size: times(f'ls {REQUESTS} && ', 1500 * size) + 'cd x', id='chained-reads'),
]


@pytest.mark.parametrize('shape', G11_J603_SHAPES)
def test_g11_j603_shapes_are_linear(shape):
    single, quadruple, ratio = growth(shape, lambda command: guard.requests_line_refusal(command, 'C:/Work/App'))
    assert ratio < GROWTH_BOUND, (single, quadruple)
