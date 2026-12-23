"""harness/antigravity/guard.py: G1 (python with no program) + G5 (whole-drive or home search), POSIX only (j56 T3).
Case lists ported from mods/guard/tests/rules.test.ts (G1) and drivesearch.test.ts (G5), bash/Linux cases only."""
import dataclasses
import importlib.util
import json
import os
import re
import subprocess
import sys
import time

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


# --- j58 T9: the inbox verbs of sessions.py + (G7) ---

SESSIONS = '~/.claude/skills/sessions/sessions.py'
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
    for command in ('python3 sessions.py job j3 done',):
        out = json.loads(run_main(json.dumps(payload(command)), home, platform='win32'))
        assert out['decision'] == 'deny'


# --- j215 T3: Windows commands (PowerShell/cmd), G7 `ag`, G9 agentapi ---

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


G1_POWERSHELL_SAMPLES = [  # the evidence's G1 false alarm (2026-12-17): a lookup naming python, never a start
    "$py = (Get-Command python).Source; Test-Path (Join-Path (Split-Path $py) 'pythonw.exe')",
    "Test-Path (Join-Path (Split-Path (Get-Command python).Source) 'pythonw.exe')",
]


@pytest.mark.parametrize('command', G1_POWERSHELL_SAMPLES)
def test_windows_g1_lookup_sample_allowed(command, home):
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


def _ts_set(source, name):
    """The words of `const <name> = new Set([...])` in a mod's source."""
    found = re.search(rf'const {name} = new Set\(\[(.*?)\]\)', source, re.DOTALL)
    assert found, name
    return frozenset(re.findall(r"'([^']*)'", found.group(1)))


def judged_raw(command, home, platform, cwd='C:/w'):
    args = {'command': command, 'Cwd': cwd}
    return guard.judge({'toolCall': {'name': 'run_command', 'args': args}}, home.as_posix(), platform)


SINGLES = chr(0x2018) + chr(0x2019)


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g10_fix_4_smart_quotes_dropped(platform, home):
    """S4: PowerShell joins smart quotes like plain ones; G10 shares the hidden set."""
    said = judged_raw(f'cat ~/.claude/.cred{SINGLES}entials.json', home, platform) or ''
    assert 'guard G10' in said, said


CR = chr(13)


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


# --- j524: newlines, heredoc bodies and `#` as bash reads them (shell.ts parity; j509 FR-M8, FR-C1, FR-I1) ---
# A relative walk into the config folder names no home: only the words half knows it (the raw half refuses every
# `~/.claude` form whatever the parse). Through the hook's entry; `@` stands for a backslash.


def j524(command, home):
    """judge() itself (hook_output turns an exception into allowed), in a project folder beside the config folder."""
    return g10(command, home, 'linux', home.as_posix() + '/proj')


NEWLINE = chr(10)
TAB = chr(9)
CREDENTIALS_READ = 'cd ../.claude; cat .credentials.json'
J524_LOGIN = [
    NEWLINE.join(['cd ../.claude', 'cat .credentials.json']),  # a newline ends a command
    NEWLINE.join(["cat <<'EOF'", 'x', 'EOF', CREDENTIALS_READ]),  # a line after a body
    NEWLINE.join(['cat <<EOF; ' + CREDENTIALS_READ, 'x', 'EOF']),  # past the operator, on its own line
    NEWLINE.join(['cat <<A; cat <<B', 'a', 'A', 'b', 'B', CREDENTIALS_READ]),  # two bodies, in order
    NEWLINE.join(['cat <<A <<B', 'a', 'A', 'b', 'B', CREDENTIALS_READ]),
    NEWLINE.join(['cat <<A; cat <<B; ' + CREDENTIALS_READ, 'a', 'A', 'b', 'B']),
    NEWLINE.join(['cat <<-EOF', TAB + 'x', TAB + 'EOF', CREDENTIALS_READ]),  # `<<-`: tabs before the delimiter
    NEWLINE.join(['x=$(cat <<EOF', 'body', 'EOF', ')', CREDENTIALS_READ]),  # a body inside a substitution
    # FR-I1: an unquoted delimiter runs the body's substitutions, in the folder the command runs in
    NEWLINE.join(['cd ../.claude; cat <<EOF', '$(cat .credentials.json)', 'EOF']),
    NEWLINE.join(['cd ../.claude; cat <<EOF', 'x `cat .credentials.json` y', 'EOF']),
    NEWLINE.join(['cd ../.claude; cat <<EOF', '${x:-$(cat .credentials.json)}', 'EOF']),
    NEWLINE.join(['cd ../.claude; cat <<EOF', 'a', '$(cat .credentials.json)', 'EOF', 'ls']),
    # FR-C1: a `#` inside a word is no comment
    'cd ../.claude; cat $(true)# .credentials.json', 'cd ../.claude; cat @ # .credentials.json',
    'cd ../.claude; cat $((1))# .credentials.json', 'cd ../.claude; cat a#b .credentials.json',
    'cd ../.claude; cat `true`# .credentials.json',
    # a line continuation joins two lines, never splits a word
    NEWLINE.join(['cd ../.claude; cat @', '.credentials.json']), NEWLINE.join(['cd ../.claude; cat .cred@', 'entials.json']),
    # no heredoc: quoted, a shift, a quoted string over lines, a comment
    NEWLINE.join(["echo 'a <<EOF'", CREDENTIALS_READ]), NEWLINE.join(['echo $((1<<2))', CREDENTIALS_READ]),
    NEWLINE.join(['python -c "', 'print(1<<2)', '"', CREDENTIALS_READ]), NEWLINE.join(['# <<EOF', CREDENTIALS_READ]),
]
J524_HISTORY = [NEWLINE.join(['cd ../.claude', 'tail history.jsonl']),
                NEWLINE.join(['cd ../.claude; cat <<EOF', '$(tail history.jsonl)', 'EOF'])]
J524_ALLOWED = [
    # a quoted delimiter (quote or backslash anywhere in it): the body is text
    NEWLINE.join(["cd ../.claude; cat <<'EOF'", '$(cat .credentials.json)', 'EOF']),
    NEWLINE.join(['cd ../.claude; cat <<"EOF"', '$(cat .credentials.json)', 'EOF']),
    NEWLINE.join(['cd ../.claude; cat <<@EOF', '`cat .credentials.json`', 'EOF']),
    NEWLINE.join(['cd ../.claude; cat <<E"O"F', '$(cat .credentials.json)', 'EOF']),
    NEWLINE.join(['cd ../.claude; cat <<EOF', 'cat .credentials.json', 'EOF']),  # a body line is text, not a command
    'cd ../.claude # cat .credentials.json', NEWLINE.join(['cd ../.claude', '# cat .credentials.json']),  # comments
    'cd ../.claude; echo $((1<<2))', 'echo "a<<b"', NEWLINE.join(["python - <<'EOF'", 'print(1)', 'EOF']),
    NEWLINE.join(['python - <<EOF', 'print(1)', 'EOF']), NEWLINE.join(['cat <<EOF', 'python', 'EOF']),
    NEWLINE.join(['ls |', 'python -']),  # a pipe across a newline still feeds the next command
]


@pytest.mark.parametrize('command', J524_LOGIN)
def test_g10_j524_bash_lines_are_judged(command, home):
    assert 'login file' in (j524(command, home) or ''), command


@pytest.mark.parametrize('command', J524_HISTORY)
def test_g10_j524_history_after_a_newline_or_in_a_body(command, home):
    assert 'conversation history' in (j524(command, home) or ''), command


@pytest.mark.parametrize('command', J524_ALLOWED)
def test_j524_bodies_comments_and_quoted_shifts_stay_allowed(command, home):
    assert j524(command, home) is None, command


@pytest.mark.parametrize('command', [
    NEWLINE.join(['cat <<EOF', 'x', 'EOF', 'python']), 'cat <<< x; python',  # judging goes on past a body
    NEWLINE.join(['cat <<EOF', '`python`', 'EOF']),  # FR-I1 for G1 too
    NEWLINE.join(['python', 'echo "unclosed']),  # bash runs the lines before one it cannot read
])
def test_g1_j524_lines_after_and_inside_bodies(command, home):
    assert 'guard G1' in (verdict(command, home) or ''), command


def test_j524_segments():
    assert guard.segments(NEWLINE.join(['ls', 'pwd'])) == [(['ls'], False), (['pwd'], False)]
    assert guard.segments(NEWLINE.join(['ls |', 'wc'])) == [(['ls'], False), (['wc'], True)]
    assert guard.segments(NEWLINE.join(['cat <<A; echo x', 'a', 'A', 'ls'])) == [
        (['cat'], True), (['echo', 'x'], False), (['ls'], False)]
    assert guard.segments(NEWLINE.join(['cat <<EOF', '$(id)', 'EOF'])) == [(['id'], False), (['cat'], True)]
    assert guard.segments(NEWLINE.join(['ls', 'echo "unclosed'])) == [(['ls'], False)]
    deep = times('$(', 3000) + 'id' + times(')', 3000)  # nesting past the recursion limit: no error
    assert guard.segments(NEWLINE.join(['cat <<EOF', deep, 'EOF']))[-1] == (['cat'], True)
    assert guard.segments(NEWLINE.join(['cat <<EOF', times('"$(', 3000), 'EOF'])) == [(['cat'], True)]


# Second commit: a substitution in double quotes or backticks on a normal line is a command of its own, judged in the
# folder its line runs in; words after one stay in their command. `@` stands for a backslash.
J524_SUBSTITUTED_LOGIN = [
    'cd ../.claude; echo "$(cat .credentials.json)"', 'cd ../.claude; echo `cat .credentials.json`',
    'cd ../.claude; echo "${x:-$(cat .credentials.json)}"', 'cd ../.claude; cat $(true) .credentials.json',
    NEWLINE.join(['cd ../.claude; echo "$(cat <<EOF', '$(cat .credentials.json)', 'EOF', ')"']),
    'cd ../.claude; echo "a `cat .credentials.json` b"', 'cd ../.claude; echo x > "$(cat .credentials.json)"',
    'cd ../.claude; diff <(cat a) .credentials.json', 'cd ../.claude; echo "$(echo "$(cat .credentials.json)")"',
    'cd ../.claude; echo "$(true)" | cat $(true) .credentials.json',
    'cd ../.claude; echo "$(x=1; cat .credentials.json)"', 'cd ../.claude; echo "$(echo a # )' + NEWLINE
    + 'cat .credentials.json)"',
    # a body line holding `)` and a quote is body text, never the substitution's end
    NEWLINE.join(['echo $(cat <<EOF', ")'", 'EOF', 'cd ../.claude; cat .credentials.json', ')']),
    NEWLINE.join(['echo "$(cat <<EOF', ")'", 'EOF', 'cd ../.claude; cat .credentials.json', ')"']),
    'cd ../.claude; echo ' + times('$(', 200) + 'cat .credentials.json' + times(')', 200),  # deep: every level
    # a cd inside a substitution (a subshell) never reaches the commands after it
    'cd ../.claude; echo $(cd /tmp); cat .credentials.json', 'cd ../.claude; echo "$(cd /tmp)"; cat .credentials.json',
    'cd ../.claude; echo `cd /tmp`; cat .credentials.json', 'cd ../.claude; echo $(cd /tmp) $(cat .credentials.json)',
    NEWLINE.join(['cd ../.claude; cat <<EOF', '$(cd /tmp)', 'EOF', 'cat .credentials.json']),
]
J524_SUBSTITUTED_ALLOWED = [
    "cd ../.claude; echo '$(cat .credentials.json)'", 'cd ../.claude; echo "@$(cat .credentials.json)"',
    NEWLINE.join(["cd ../.claude; echo \"$(cat <<'EOF'", '$(cat .credentials.json)', 'EOF', ')"']),
    'git commit -m "fix: use `ls` here"', 'echo "$(date)"', 'x=$(git rev-parse HEAD); echo "$x"',
    'echo "$(cd ../.claude)"; cat .credentials.json',  # the cd stayed in its subshell
]


@pytest.mark.parametrize('command', ["bash -c 'cd /; echo \"$(cd /tmp)\"; find . -name x'",
                                     "bash -c 'cd /; echo `cd /tmp`; find . -name x'"])
def test_g5_j524_a_cd_in_a_programs_substitution_stays_in_it(command, home):
    assert 'guard G5' in (verdict(command, home) or ''), command


# Task review fixes (temp/j524/task-review.md): each shape was refused at a349adda; bash runs it. `@` = a backslash.
QUOTED_EOF = 'git commit -m "$(cat <<' + "'EOF'"
J524_REVIEW_REFUSED = [
    pytest.param('guard G10', NEWLINE.join([QUOTED_EOF, 'msg', 'EOF)" && cd ../.claude && cat .credentials.json']),
                 id='C1-E4'),
    pytest.param('guard G1', NEWLINE.join([QUOTED_EOF, 'msg', 'EOF)" && python']), id='C1-E5'),
    pytest.param('guard G10', NEWLINE.join(['x=$(cat <<EOF', 'hi', 'EOF)', CREDENTIALS_READ]), id='C1-later-line'),
    pytest.param('guard G10', 'echo $(echo ${x:-(} ) ; cd ../.claude ; echo ${y:-)} ; cat .credentials.json',
                 id='C2-L1b'),
    pytest.param('guard G10', NEWLINE.join(['echo $(echo ${x:-(} )', 'cd ../.claude', 'echo ${y:-)}',
                                            'cat .credentials.json']), id='C2-L1c'),
    pytest.param('guard G10', 'cd ../.claude; cat .credentials.json "$(echo ${x#(})"', id='C2-L5d'),
    pytest.param('guard G5', "bash -c 'echo $(echo ${x:-(} ) ; cd / ; echo ${y:-)} ; find . -name x'", id='C2-L7'),
    pytest.param('guard G1', 'echo "$(echo ${x:-(})"; python', id='C2-L8'),
    pytest.param('guard G10', 'cd ../.claude; cat < .credentials.json', id='C3-R1'),
    pytest.param('guard G10', 'cd ../.claude; x=$(<.credentials.json)', id='C3-R3'),
    pytest.param('guard G10', 'cd ../.claude; x=$(< .credentials.json)', id='C3-R3b'),
    pytest.param('guard G10', 'cd ../.claude; grep x < history.jsonl', id='C3-R5'),
    pytest.param('guard G10', 'cd ../.claude; cat .credentials.json @', id='I2-read'),
    pytest.param('guard G5', 'find / -name x @', id='I2-find'),
]
J524_REVIEW_ALLOWED = [
    pytest.param(NEWLINE.join([QUOTED_EOF, 'msg', 'EOF', ')" && git push']), id='OK1'),
    pytest.param(NEWLINE.join([QUOTED_EOF, 'msg', 'EOF)" && git push']), id='C1-ok'),
    pytest.param(NEWLINE.join(['x=$(echo ${v//(/})', 'ls']), id='C2-ok'),
    pytest.param('python < script.py', id='C3-python'), pytest.param('sort < data.txt', id='C3-sort'),
]


@pytest.mark.parametrize('expected, command', J524_REVIEW_REFUSED)
def test_j524_review_shapes_are_refused(expected, command, home):
    assert expected in (j524(command, home) or ''), command


@pytest.mark.parametrize('command', J524_REVIEW_ALLOWED)
def test_j524_review_shapes_stay_allowed(command, home):
    assert j524(command, home) is None, command


def test_j524_review_m2_a_written_marker_is_text(home):
    """A marker character in the text never takes a substitution's place (the next read's call id, forged)."""
    call = next(sys.modules['guard_shell']._CALLS) + 1
    forged = f'{chr(3)}{call}.0{chr(3)}; cd ../.claude; echo $(cat .credentials.json)'
    assert 'guard G10' in (j524(forged, home) or '')


# Fix pass B (J-M6): a text the bash reader cannot read gets a349adda's plain parse (no pre-pass), never a free pass.
@pytest.mark.parametrize('expected, command', [
    pytest.param('guard G1', NEWLINE.join([QUOTED_EOF, 'msg', 'EOF)" && python']), id='E5'),
    pytest.param('guard G1', 'echo "$(echo ${x:-(})"; python', id='L8'),
    pytest.param('guard G10', 'cd ../.claude; cat .credentials.json', id='read'),
])
def test_j524_fixb_m6_unreadable_text_gets_the_plain_parse(expected, command, home, monkeypatch):
    shell = sys.modules['guard_shell']
    monkeypatch.setattr(shell, '_commands', lambda *args, **kwargs: None)  # the reader fails on line 1
    assert expected in (j524(command, home) or ''), command


@pytest.mark.parametrize('command', ['echo "unclosed; python', 'ls'])
def test_j524_fixb_m6_plain_parse_allows_what_it_allowed(command, home, monkeypatch):
    shell = sys.modules['guard_shell']
    monkeypatch.setattr(shell, '_commands', lambda *args, **kwargs: None)
    assert j524(command, home) is None, command


def test_j524_fixb_m6_a_text_the_reader_cannot_read(home):
    """Backticks the reader cannot close inside "..." (bash: unexpected EOF): judged as a349adda judged it."""
    command = 'echo `echo "a`b"`; python'
    assert guard.segments(command, scopes=True) is not None
    assert 'guard G1' in (j524(command, home) or ''), command


# Final review FR-I1: a reader bug (an exception) drops its reading, never the plain one; the plain reading is judged
# first, so a rule raising on a reader-only word comes after a base refusal. Through hook_output, where an exception
# would mean allowed.
J524_FR_I1_REFUSED = [pytest.param('login file', 'cd ../.claude; cat .credentials.json', id='read'),
                      pytest.param('guard G1', 'ls; python', id='prompt'),
                      pytest.param('guard G5', 'find / -name x', id='drive')]


def _raises(*args, **kwargs):
    raise IndexError('reader bug')


@pytest.mark.parametrize('broken', ['read_bash', '_commands'])
@pytest.mark.parametrize('expected, command', J524_FR_I1_REFUSED)
def test_j524_fr_i1_a_raising_reader_drops_only_its_reading(expected, command, broken, home, monkeypatch):
    monkeypatch.setattr(sys.modules['guard_shell'], broken, _raises)
    assert expected in (hook_reason(command, home) or ''), command


@pytest.mark.parametrize('expected, command', [
    pytest.param('guard G1', 'echo $(true) ; python', id='prompt'),  # plain: `)` apart from `;` ends a command
    pytest.param('login file', 'echo $(true) ; cd ../.claude; cat .credentials.json', id='read'),
    # R2-I1: a reader-only word inside a runner's program or eval: the plain pass refused first
    pytest.param('guard G1', "bash -c 'echo $(true)' ; python", id='runner-prompt'),
    pytest.param('guard G5', "bash -c 'echo $(true)' ; find / -name x", id='runner-drive'),
    pytest.param('guard G7', "bash -c 'echo $(true)' ; python3 sessions.py status", id='runner-sessions'),
    pytest.param('guard G1', "eval 'echo $(true)' ; python", id='eval-prompt'),
])
def test_j524_fr_i1_a_rule_raising_on_a_substituted_word_comes_after_the_plain_reading(expected, command, home,
                                                                                       monkeypatch):
    real = guard.python_refusal

    def raising_on_substituted(argv, *args):
        if any(guard.SUBSTITUTED in word for word in argv):
            raise IndexError('rule bug on a substituted word')
        return real(argv, *args)
    monkeypatch.setattr(guard, 'python_refusal', raising_on_substituted)
    assert expected in (hook_reason(command, home) or ''), command


# Fix pass B (task review J-I1): an unquoted paren is an operator of its own (shlex glued `;(` into one word), a
# `( ... )` group and a pipeline of two or more commands or one run with `&` are subshells: a cd there stays there.
J524_I1_REFUSED = [
    pytest.param('guard G1', 'ls;(python)', id='P1'), pytest.param('guard G1', 'true&&(python)', id='P2'),
    pytest.param('guard G10', 'cd ../.claude;(cat .credentials.json)', id='P3'),
    pytest.param('guard G10', 'cd ../.claude; (cd /tmp) ; cat .credentials.json', id='S1'),
    pytest.param('guard G10', NEWLINE.join(['cd ../.claude; (cd /tmp)', 'cat .credentials.json']), id='S2'),
    pytest.param('guard G10', NEWLINE.join(['cd ../.claude', '(cd /tmp)', 'cat .credentials.json']), id='S2-lines'),
    pytest.param('guard G10', 'cd ../.claude && (cd /tmp && ls) && cat .credentials.json', id='S3'),
    pytest.param('guard G10', 'cd ../.claude; cd /tmp | true; cat .credentials.json', id='B7'),
    pytest.param('guard G10', 'cd ../.claude; cd /tmp & cat .credentials.json', id='B9'),
    pytest.param('guard G10', 'cd ../.claude; true | (cd /tmp); cat .credentials.json', id='pipe-into-group'),
    pytest.param('guard G10', 'cd ../.claude; (true) | cd /tmp; cat .credentials.json', id='group-piped-on'),
    pytest.param('guard G10', 'cd ../.claude; echo $( (cd /tmp) ; cat .credentials.json)', id='group-in-substitution'),
    pytest.param('guard G5', "bash -c 'cd /; (cd /tmp) ; find . -name x'", id='group-in-program'),
    # arithmetic over lines: its `))` closes it, never the substitution around it (refused at a349adda)
    pytest.param('guard G10', NEWLINE.join(['cd ../.claude; x=$(echo $((1 +', '2)); cd /tmp); cat .credentials.json']),
                 id='B6'),
]
J524_I1_ALLOWED = [
    pytest.param('(cd sub && make)', id='group'), pytest.param('cd x; (ls)', id='group-after-cd'),
    pytest.param('case "$1" in start) echo go;; stop) echo halt;; esac', id='case'),
    pytest.param(NEWLINE.join(['case "$1" in', '  a|b) ls ;;', '  *) pwd ;;', 'esac']), id='case-lines'),
    pytest.param('cd ../.claude; (cd /tmp; cat .credentials.json)', id='read-in-the-group-folder'),
    # `$((` whose first `)` has no `)` after it: a group inside `$(` to bash, so a later line's `#` is a comment
    pytest.param(NEWLINE.join(['x=$((cd /tmp && ls) | wc -l)', '# python later']), id='no-arithmetic-then-comment'),
]
# Fix pass C: `shopt -s lastpipe` (set in the text or where the guard cannot see it) runs a `|` pipeline's last command
# in this shell: its cd carries on. Both readings judged; a refusal in either stands. A `&` pipeline stays a subshell.
J524_LASTPIPE_REFUSED = [
    pytest.param('guard G10', 'shopt -s lastpipe; true | cd ../.claude; cat .credentials.json', id='lastpipe-set'),
    pytest.param('guard G10', 'true | cd ../.claude; cat .credentials.json', id='lastpipe-set-elsewhere'),
    pytest.param('guard G10', 'cd ../.claude; true | cd /tmp; cat .credentials.json', id='default-cd-in-subshell'),
    pytest.param('guard G10', 'true |& cd ../.claude && cat .credentials.json', id='and-list'),
    pytest.param('guard G10', NEWLINE.join(['true | cd ../.claude', 'cat .credentials.json']), id='lines'),
    pytest.param('guard G10', 'echo $(true | cd ../.claude; cat .credentials.json)', id='in-substitution'),
    pytest.param('guard G10', '(true | cd ../.claude; cat .credentials.json)', id='in-group'),
    pytest.param('guard G5', "bash -c 'true | cd /; find . -name x'", id='in-program'),
]
J524_LASTPIPE_ALLOWED = [
    pytest.param('cd ../.claude | true; ls', id='cd-first'), pytest.param('git log | head', id='plain-pipe'),
    pytest.param('(true | cd ../.claude); cat .credentials.json', id='cd-stays-in-group'),
]


# Fix pass B (J-M1): a top-level heredoc ends where bash ends it. Unquoted delimiter: an odd backslash run joins the
# next line before the compare (`<<-` strips tabs after); the word takes a balanced `$(...)`; no blank is dropped.
J524_M1_REFUSED = [
    pytest.param(NEWLINE.join(['cat <<EOF', 'x', 'E@', 'OF', CREDENTIALS_READ, 'EOF']), id='a-joined'),
    pytest.param(NEWLINE.join(['cat <<-EOF', TAB + 'x', TAB + 'E@', 'OF', CREDENTIALS_READ, 'EOF']), id='a-dash'),
    pytest.param(NEWLINE.join(['cat <<EOF', 'x@@', 'EOF', CREDENTIALS_READ]), id='a-even-run-ends-no-line'),
    pytest.param(NEWLINE.join(['x=$(cat <<EOF', 'hi', 'EO@', 'F)', CREDENTIALS_READ]), id='a-in-substitution'),
    pytest.param(NEWLINE.join(['cat <<$(x)', '$(x)', CREDENTIALS_READ, '$']), id='b-substitution-word'),
    pytest.param(NEWLINE.join(['cat <<a$(x)b', 'a$(x)b', CREDENTIALS_READ, '$']), id='b-word-around'),
    pytest.param(NEWLINE.join(['cat <<EOF', 'EOF ', "it's", 'EOF', CREDENTIALS_READ]), id='c-trailing-blank'),
]
J524_M1_ALLOWED = [
    pytest.param(NEWLINE.join(["cat <<'EOF'", 'E@', 'OF', CREDENTIALS_READ, 'EOF']), id='quoted-never-joins'),
    pytest.param(NEWLINE.join(['cat <<-EOF', TAB + 'E@', TAB + 'OF', CREDENTIALS_READ, 'EOF']), id='dash-tabs-kept-inside'),
    pytest.param(NEWLINE.join(['cat <<EOF', 'EOF ', CREDENTIALS_READ, 'EOF']), id='blank-line-is-body'),
]


@pytest.mark.parametrize('command', J524_M1_REFUSED)
def test_j524_fixb_m1_heredoc_ends_as_bash_reads_them(command, home):
    assert 'guard G10' in (j524(command, home) or ''), command


@pytest.mark.parametrize('command', J524_M1_ALLOWED)
def test_j524_fixb_m1_bodies_stay_text(command, home):
    assert j524(command, home) is None, command


# Fix pass B (J-M5): a substitution glued to a name may print nothing; the word without it is judged too.
@pytest.mark.parametrize('command', ['cd ../.claude; cat .credentials.json$(true)',
                                     'cd ../.claude; cat .credentials.json`true`',
                                     'cd ../.claude; cat .cred$(true)entials.json',
                                     'cd ../.claude; cat "$(true).credentials.json"'])
def test_j524_fixb_m5_word_without_its_substitution_is_judged(command, home):
    assert 'guard G10' in (j524(command, home) or ''), command


@pytest.mark.parametrize('command', ['cat notes$(date +%F).txt', 'cd ../.claude; cat settings$(true).txt',
                                     'cd ../.claude; find $(echo /tmp) -name x'])  # a word only substituted: kept
def test_j524_fixb_m5_other_words_stay_allowed(command, home):
    assert j524(command, home) is None, command


@pytest.mark.parametrize('expected, command', J524_I1_REFUSED)
def test_j524_fixb_i1_groups_and_pipelines_refused(expected, command, home):
    assert expected in (j524(command, home) or ''), command


@pytest.mark.parametrize('command', J524_I1_ALLOWED)
def test_j524_fixb_i1_groups_and_pipelines_allowed(command, home):
    assert j524(command, home) is None, command


@pytest.mark.parametrize('expected, command', J524_LASTPIPE_REFUSED)
def test_j524_fixc_lastpipe_reading_refused(expected, command, home):
    assert expected in (j524(command, home) or ''), command


@pytest.mark.parametrize('command', J524_LASTPIPE_ALLOWED)
def test_j524_fixc_lastpipe_reading_allowed(command, home):
    assert j524(command, home) is None, command


@pytest.mark.parametrize('command', J524_SUBSTITUTED_LOGIN)
def test_g10_j524_substitutions_in_quotes_and_backticks_are_judged(command, home):
    assert 'login file' in (j524(command, home) or ''), command


@pytest.mark.parametrize('command', J524_SUBSTITUTED_ALLOWED)
def test_j524_quoted_text_and_quoted_bodies_stay_allowed(command, home):
    assert j524(command, home) is None, command


@pytest.mark.parametrize('command', ['echo "$(python)"', 'echo `python`', 'x="$(python)"', 'cat <(python)'])
def test_g1_j524_substitutions_start_their_program(command, home):
    assert 'guard G1' in (verdict(command, home) or ''), command


def test_j524_substitution_segments():
    shown = '$(...)'  # a substitution's word in argv: its output is unknown, the command it runs judged on its own
    assert guard.segments('cat $(true) x') == [(['true'], False), (['cat', shown, 'x'], False)]
    assert guard.segments('echo "a$(id)b" `pwd`') == [(['id'], False), (['pwd'], False), (['echo', f'a{shown}b', shown],
                                                                                         False)]
    assert guard.segments('ls | sh $(id)') == [(['id'], False), (['ls'], False), (['sh', shown], True)]
    assert guard.segments(NEWLINE.join(['echo "$(cat <<EOF', '$(id)', 'EOF', ')"'])) == [
        (['id'], False), (['cat'], True), (['echo', shown], False)]
    deep = times('$(', 3000) + 'id' + times(')', 3000)  # past the recursion limit: no error, the inside judged
    assert guard.segments('echo ' + deep)[0] == (['id'], False)
    opened, closed = (None, 'open'), (None, 'close')  # scopes: a substitution's commands, a subshell's
    assert guard.segments('echo $(cd /tmp) `pwd`; ls', scopes=True) == [
        opened, (['cd', '/tmp'], False), closed, opened, (['pwd'], False), closed, (['echo', shown, shown], False),
        (['ls'], False)]


# Growth ratio: tests/growth.py. Long runs of each form the bash pre-pass reads.
J524_RUNS = [
    pytest.param(lambda size: times('ls' + NEWLINE, 40000 * size), id='lines'),
    pytest.param(lambda size: 'cat ' + times('<<A ', 20000 * size) + NEWLINE + times('A' + NEWLINE, 20000 * size),
                 id='heredocs'),
    pytest.param(lambda size: 'cat <<A' + NEWLINE + times('$(x)`y`', 5000 * size) + NEWLINE + 'A', id='body-runs'),
    pytest.param(lambda size: 'echo ' + times('a#', 60000 * size), id='mid-word-hashes'),
    pytest.param(lambda size: 'echo ' + times('$((1<<2))', 20000 * size), id='shifts'),
    pytest.param(lambda size: 'echo ' + times('"$(', 30000 * size), id='open-substitutions'),
    pytest.param(lambda size: 'cat <<EOF' + NEWLINE + '$(' + times('"$(', 30000 * size), id='open-body-substitutions'),
    pytest.param(lambda size: 'echo ' + times('$(', 20000 * size) + times(NEWLINE + '$((', 20000 * size), id='open-lines'),
    pytest.param(lambda size: 'cat ' + times('<<"a ', 20000 * size), id='unclosed-delimiters'),
    pytest.param(lambda size: 'echo ' + times('"$(x)" ', 10000 * size), id='quoted-substitutions'),
    pytest.param(lambda size: 'echo ' + times('`x` ', 10000 * size), id='backticks'),
    pytest.param(lambda size: 'echo ' + times('$(', 5000 * size) + 'x' + times(')', 5000 * size),
                 id='deep-substitutions'),
    pytest.param(lambda size: times('a $(x) | ', 10000 * size) + 'b', id='piped-substitutions'),
    # fix pass B: groups and pipelines (J-I1), joined body lines and `$(...)` in delimiters (J-M1)
    pytest.param(lambda size: times('(a | b) ; ', 10000 * size), id='groups'),
    pytest.param(lambda size: times('(', 20000 * size) + times(')', 20000 * size), id='nested-groups'),
    pytest.param(lambda size: 'cat <<EOF' + NEWLINE + times('x@' + NEWLINE, 20000 * size), id='joined-body-lines'),
    pytest.param(lambda size: 'cat ' + times('<<$(x) ', 10000 * size), id='delimiter-substitutions'),
    pytest.param(lambda size: 'cat ' + times('<<$( ', 10000 * size), id='open-delimiter-substitutions'),
    # fix pass D: operators and blanks escaped in `${...}`, `$${`, nested quotes in `${...}`, `$((` read as `$( (`
    pytest.param(lambda size: 'echo ${x:-' + times(' |&;<>', 10000 * size) + '}', id='brace-operators'),
    pytest.param(lambda size: 'echo ' + times('$${ ', 20000 * size), id='pid-braces'),
    pytest.param(lambda size: 'echo "' + times('${x:-"', 10000 * size), id='nested-brace-quotes'),
    pytest.param(lambda size: 'x=' + times('$((a) ', 10000 * size), id='arithmetic-groups'),
    pytest.param(lambda size: 'x=$(cat ' + times('<<A ', 80000 * size) + NEWLINE + times('A )' + NEWLINE, 80000 * size),
                 id='early-ends'),
    # final review FR-M2: runners two deep, pipes and substitutions inside: every reading of every level judged
    pytest.param(lambda size: 'bash -c "bash -c @"' + times('$(x) | ', 8000 * size) + 'true@""', id='nested-runners'),
]


@pytest.mark.parametrize('shape', J524_RUNS)
def test_j524_bash_reads_are_linear(shape, home):
    single, quadruple, ratio = growth(shape, lambda text: hook_reason(text, home))
    assert ratio < GROWTH_BOUND, (single, quadruple)


def test_j524_fr_m2_a_runner_program_is_read_once_per_judge(home, monkeypatch):
    """FR-M2: each outer reading meets the same runner program; within one judge() it is read and judged once."""
    read = []
    real = guard.readings
    monkeypatch.setattr(guard, 'readings', lambda text: read.append(text) or real(text))
    command = 'bash -c "bash -c @"' + times('$(x) | ', 50) + 'true@""'
    assert j524(command, home) is None
    assert len(read) == len(set(read)), read


# Fix pass D (re-review RR-C1..C4): a reading the bash reader gets wrong but can still read never loosens a349adda.
# Each bash reading is judged, a349adda's plain parse (plain_segments) always among them; a refusal in any stands.
J524_NET_REFUSED = [
    pytest.param('guard G10', 'cd ../.claude ${x/a|b}; cat .credentials.json', id='RE1'),
    pytest.param('guard G10', 'cd ../.claude ${x/&/}; cat .credentials.json', id='RE2'),
    pytest.param('guard G10', 'cd ../.claude ${x:+$((1|1))}; cat .credentials.json', id='RE3'),
    pytest.param('guard G10', 'cd ../.claude ${x//|/} && cat .credentials.json', id='RE4'),
    pytest.param('guard G5', "bash -c 'cd / ${x/a|b}; find . -name x'", id='RE5'),
    pytest.param('guard G10', 'pushd ../.claude ${x/a|b}; cat .credentials.json', id='RE6'),
    pytest.param('guard G10', 'true | cd ../.claude ${x/a|b}; cat .credentials.json', id='RL12'),
    pytest.param('guard G10', 'echo ${x:-"}"(}; cd ../.claude; echo ${y:-"}")}; cat .credentials.json', id='RC1'),
    pytest.param('guard G10', 'echo $(echo ${x:-"}"(} ) ; cd ../.claude ; echo ${y:-"}")} ; cat .credentials.json',
                 id='RC2'),
    pytest.param('guard G10', 'echo ${x:-"a}b"(}; cd ../.claude; echo ${y:-"}")}; cat .credentials.json', id='RC5'),
    pytest.param('guard G10', 'echo $(echo $${) ; cd ../.claude ; echo } ; case x in x) ;; esac ; cat .credentials.json',
                 id='RD3'),
    pytest.param('guard G10', 'echo $(echo ${x:-((} ) ; cd ../.claude ; case x in x) ;; esac ; cat .credentials.json',
                 id='RO2'),
    # J-I1's subshell readings allowed these; a349adda refused them (over-refusal = base behaviour)
    pytest.param('guard G10', '(cd ../.claude) ; cat .credentials.json', id='I1-cd-stays-in-group'),
    pytest.param('guard G10', 'cd ../.claude | true; cat .credentials.json', id='I1-cd-stays-in-pipeline'),
    pytest.param('guard G10', 'true | cd ../.claude & cat .credentials.json', id='lastpipe-background-pipeline'),
    pytest.param('guard G10', 'cd ../.claude | (true); cat .credentials.json', id='lastpipe-group-last'),
    # a runner fed by a pipe: its program's plain parse is judged too
    pytest.param('guard G7', at_backslash('echo "echo @${x:-((} ;' + NEWLINE + "# it's" + NEWLINE
                                          + 'python3 sessions.py status" | sh'), id='piped-program'),
]


@pytest.mark.parametrize('expected, command', J524_NET_REFUSED)
def test_j524_fixd_net_every_reading_judged(expected, command, home):
    assert expected in (j524(command, home) or ''), command


@pytest.mark.parametrize('command', ['ls', 'cd x ${y/a|b}; cat z', 'true | cd x; ls', NEWLINE.join(['a', 'b'])])
def test_j524_fixd_net_readings_hold_the_plain_parse(command):
    shell = sys.modules['guard_shell']
    assert shell.plain_segments(command) in shell.readings(command), command


# Fix pass D (RR-I1): in `$(` bash ends a body early only at a line starting with the delimiter AND holding a `)`
# after it; the line's later heredocs then read their bodies from the next line.
J524_FIXD_EARLY_END_REFUSED = [
    pytest.param(NEWLINE.join(['cd ../.claude; echo $(cat <<EOF', 'EOFx', ')', 'cd /tmp', 'EOF',
                               '); cat .credentials.json']), id='RF1'),
    pytest.param(NEWLINE.join(['cd ../.claude; echo $(cat <<A <<B', 'a', 'A', ')', 'cd /tmp', 'B',
                               '); cat .credentials.json']), id='RF2'),
    pytest.param(NEWLINE.join(['cd ../.claude; echo $(cat <<A; cat <<B', 'a', 'A', ')', 'cd /tmp', 'B',
                               '); cat .credentials.json']), id='RF5'),
    pytest.param(NEWLINE.join(['cd ../.claude; echo $(cat <<A <<B', 'a', 'A )', 'cd /tmp', 'B',
                               'cat .credentials.json']), id='RF9'),
]
J524_FIXD_EARLY_END_ALLOWED = [
    pytest.param(NEWLINE.join(['x=$(cat <<EOF', 'EOFx', 'python', 'EOF', ')', 'ls']), id='word-start-is-body'),
    pytest.param(NEWLINE.join(['x=$(cat <<A <<B', 'a', 'A )', 'python', 'B', 'ls']), id='later-heredoc-kept'),
    pytest.param(NEWLINE.join(['x=$(cat <<A <<B', 'a', 'A', 'python', 'B', ')', 'ls']), id='both-bodies'),
]


@pytest.mark.parametrize('command', J524_FIXD_EARLY_END_REFUSED)
def test_j524_fixd_i1_early_end_as_bash_reads_it(command, home):
    assert 'guard G10' in (j524(command, home) or ''), command


@pytest.mark.parametrize('command', J524_FIXD_EARLY_END_ALLOWED)
def test_j524_fixd_i1_bodies_stay_text(command, home):
    assert j524(command, home) is None, command


# Fix pass D, the reader (RR-C1..C4, RR-M1, M2, M4): shapes a349adda allowed too, so the net cannot refuse them.
J524_FIXD_READER_REFUSED = [
    # RR-C1: `|`, `&`, `;`, `<`, `>`, blanks in an unquoted `${...}` stay in its word: no pipeline, no background
    pytest.param(NEWLINE.join(['ls', 'cd ../.claude ${x/a|b}', 'cat .credentials.json']), id='C1-pipe-lines'),
    pytest.param(NEWLINE.join(['ls', 'cd ../.claude ${x/a&b}', 'cat .credentials.json']), id='C1-amp-lines'),
    # RR-M2: `<<` in `${...}` is no heredoc
    pytest.param(NEWLINE.join(['echo ${x/<</}', CREDENTIALS_READ]), id='M2-RQ1'),
    # RR-C2: a quoted `}` in an unquoted `${...}` is text; a quote in a quoted `${...}` nests
    pytest.param(NEWLINE.join(['echo ${x:-"}"(}', 'cd ../.claude', 'echo ${y:-"}")}', 'cat .credentials.json']),
                 id='C2-RC6'),
    pytest.param(NEWLINE.join(['echo "${x:-"("}"', 'cd ../.claude', 'cat .credentials.json']), id='C2-nested-quote'),
    # RR-C3: `$$` is the pid, its `{` text
    pytest.param('cd ../.claude; echo $${ ; (cd /tmp) ; cat .credentials.json', id='C3-RD1'),
    pytest.param('echo $${x}; cd ../.claude; echo $${ ; (cd /tmp) ; cat .credentials.json', id='C3-RD5'),
    # RR-C4: `((` in `${...}` is text, no arithmetic
    pytest.param(NEWLINE.join(['echo ${x:-((}', "# it's a note", CREDENTIALS_READ]), id='C4-RO1'),
    # RR-M1: a `$((` bash reads as `$( (`: the group is a subshell
    pytest.param('cd ../.claude; x=$((true; cd /tmp) ; true) ; cat .credentials.json', id='M1-RP1'),
    # RR-M4: a `<` target with a substitution glued on
    pytest.param('cd ../.claude; x=$(<.credentials.json$(true))', id='M4-RG1'),
    pytest.param('cd ../.claude; cat < .credentials.json$(true)', id='M4-RG2'),
]
J524_FIXD_READER_ALLOWED = [
    pytest.param('echo ${x//|/,}', id='C1-ok-replace'), pytest.param('echo ${x/a|b/c} | wc -c', id='C1-ok-piped'),
    pytest.param('echo ${PATH//:/ }', id='C1-ok-blank'),
    pytest.param('echo ${x:-"}"}; ls', id='C2-ok-quoted-brace'), pytest.param('echo "${x:-"a"}"', id='C2-ok-nested'),
    pytest.param('echo "${var:-default (none)}"', id='C2-ok-parens'),
    pytest.param('cd ../.claude; echo ${x:-"}"(}; cd /tmp; echo ${y:-"}")}; cat .credentials.json', id='C2-RC3'),
    pytest.param('echo "pid $$"; ls', id='C3-ok-pid'), pytest.param('echo $${x}; ls', id='C3-ok-pid-brace'),
    pytest.param('echo ${x:-((}; ls', id='C4-ok'), pytest.param('echo ${x:-$((1+2))}', id='C4-ok-arithmetic'),
    pytest.param(NEWLINE.join(['x=$((cd /tmp && ls) | wc -l)', '# python later']), id='M1-ok'),
    pytest.param('diff <(sort a) <(sort b)', id='M4-ok'),
    pytest.param('sort < data$(date +%F).txt', id='M4-ok-glued'),
]


@pytest.mark.parametrize('command', J524_FIXD_READER_REFUSED)
def test_j524_fixd_reader_refused(command, home):
    assert 'guard G10' in (j524(command, home) or ''), command


@pytest.mark.parametrize('command', J524_FIXD_READER_ALLOWED)
def test_j524_fixd_reader_allowed(command, home):
    assert j524(command, home) is None, command


# Final review FR-M1: a case pattern's words and the lines of `name=( ... )` run nothing (bash 5.2: the case body ran,
# the array held its words), nor does a line after `for NAME in`; their one-line forms keep the plain parse's verdict.
J524_FR_M1_ALLOWED = [
    NEWLINE.join(['case "$lang" in', '  python)', '    echo py ;;', 'esac']),
    NEWLINE.join(['case "$lang" in', '  python|python3) echo py ;;', 'esac']),
    NEWLINE.join(['tools=(', '  python', '  git', ')', 'echo "${tools[@]}"']),
    NEWLINE.join(['for t in', 'python', 'do echo; done']),
]


@pytest.mark.parametrize('command', J524_FR_M1_ALLOWED)
def test_j524_fr_m1_case_patterns_and_array_lines_run_nothing(command, home):
    assert j524(command, home) is None, command


@pytest.mark.parametrize('command', ['case x in a) python ;; esac', 'x=(python)'])
def test_j524_fr_m1_one_line_forms_keep_their_verdict(command, home):
    assert 'guard G1' in (j524(command, home) or ''), command


# Re-review R2-M1: FR-M1 drops nothing bash runs: an unmatched `)` ends a pattern only inside a case, the command after
# an array's `)` runs, and a quoted or escaped `for` is no keyword (bash 5.2 ran each). HD: main's plain parse stops
# at its `<<`.
HD = NEWLINE.join(['cat <<EOF', 'hi', 'EOF', ''])
J524_R2_M1_REFUSED = [
    pytest.param('guard G1', HD + 'a=(x) python', id='after-array'),
    pytest.param('guard G5', HD + 'a=(x) find / -name x', id='after-array-search'),
    pytest.param('guard G1', NEWLINE.join(['"for" x in', 'python']), id='quoted-for'),
    pytest.param('guard G1', NEWLINE.join(['@for x in', 'python']), id='escaped-for'),
    pytest.param('guard G1', NEWLINE.join(['((cd /tmp)', 'echo b', 'python )']), id='nested-subshells'),
    pytest.param('guard G1', HD + '((true) ; python )', id='nested-subshells-one-line'),
    pytest.param('guard G1', NEWLINE.join(['echo $((true)', 'echo b', 'python )']), id='substitution-group'),
    pytest.param('guard G1', HD + 'echo $((true) ; python )', id='substitution-group-one-line'),
]


@pytest.mark.parametrize('expected, command', J524_R2_M1_REFUSED)
def test_j524_r2_m1_commands_bash_runs_stay_judged(expected, command, home):
    assert expected in (j524(command, home) or ''), command


def test_j524_r2_i2_the_reader_pass_stops_at_its_budget(home, monkeypatch):
    """Re-review R2-I2: the reader pass stops READER_BUDGET_SECONDS after judge() starts and pass 1's verdict stands;
    the review's 100k nested-runner shape ends within the budget plus a margin over its plain-only time."""
    shape = 'bash -c "bash -c @"' + times('$(x) | ', 14000) + 'true@""'
    reader_only = NEWLINE.join(['cat <<EOF', '$(python)', 'EOF'])
    monkeypatch.setattr(guard, 'READER_BUDGET_SECONDS', 0)
    monkeypatch.setattr(guard, 'then_names', lambda _, written, named: written())  # the names pass has its own time
    assert hook_reason(reader_only, home) is None  # budget spent at once: the plain pass's verdict
    started = time.perf_counter()
    assert hook_reason(shape, home) is None
    plain_only = time.perf_counter() - started
    monkeypatch.undo()
    assert 'guard G1' in (hook_reason(reader_only, home) or '')
    started = time.perf_counter()
    assert hook_reason(shape, home) is None
    spent = time.perf_counter() - started
    assert spent < 2 * plain_only + guard.READER_BUDGET_SECONDS + 1.5, (plain_only, spent)


def function_chain(levels):
    """R2-I1: f0 runs bash; each next function calls the one before twice; the last called (the caller feeds it)."""
    calls = ''.join(f'f{level}() {{ f{level - 1}; f{level - 1}; }}; ' for level in range(1, levels + 1))
    return 'f0() { bash; }; ' + calls + f'f{levels}'


# j590: reader gaps left by j524 (temp/j524 reviews), each refused where bash 5.2 runs the named command or reads the
# login file (Git Bash 5.2.37 checked the cd shapes). Pass 1 (the plain parse) is unchanged but for G10 in a runner's
# program (RR-M5).
J590_REFUSED = [
    pytest.param('guard G10', 'cd ../.claude; cd /tmp x; cat .credentials.json', id='JM3-cd-too-many-operands'),
    pytest.param('guard G10', NEWLINE.join(["bash <<'EOF'", CREDENTIALS_READ, 'EOF']), id='JM4-heredoc-runner'),
    pytest.param('guard G10', 'bash <<< "' + CREDENTIALS_READ + '"', id='JM4-here-string-runner'),
    pytest.param('guard G1', "sh <<< 'python'", id='JM4-here-string-python'),
    pytest.param('guard G10', "bash -c '" + CREDENTIALS_READ + "'", id='RRM5-runner-program'),
    pytest.param('guard G10', "bash -c '" + CREDENTIALS_READ + "$(true)'", id='RRM5-runner-glued-substitution'),
    pytest.param('guard G10', '{ cd ../.claude; }; cat .credentials.json', id='RRM6-brace-group'),
    pytest.param('guard G10', 'echo x | while read l; do cd ../.claude; done; cat .credentials.json',
                 id='RRM6-lastpipe-loop'),
    pytest.param('guard G10', 'echo "${x:-" ' + "' " + '"}"; ' + CREDENTIALS_READ + " # '", id='RRM3-nested-quote'),
    pytest.param('guard G10', NEWLINE.join(['cd ../.claude; x=$((true) ; cd /tmp)', 'cat .credentials.json']),
                 id='RRM1-substitution-group'),
    pytest.param('guard G10', 'cd ../.claude; (case x in x) cd /tmp ;; esac) ; cat .credentials.json',
                 id='FB5-case-in-group'),
    pytest.param('guard G10', NEWLINE.join(['cd ../.claude; echo $(case x in x) cd /tmp ;; esac)',
                                            'cat .credentials.json']), id='FB5-case-in-substitution'),
    pytest.param('guard G10', 'echo "$((true); ' + CREDENTIALS_READ + ')"', id='FRM3-quoted-substitution-group'),
    pytest.param('guard G10', 'cd ../.claude; echo "$((cd /tmp); cat .credentials.json)"', id='FRM3-quoted-cd-stays'),
    pytest.param('guard G10', '((' + CREDENTIALS_READ + ') | wc)', id='FRM3-two-groups'),
    # R3M1-quoted-case, R3M2-quoted-for-after-for: bash -c runs nothing in either (a syntax error); each guards the
    # reader's rule that a quoted `case`/`for` is no keyword, so no pattern or word list hides `python` (bash -i,
    # reading line by line, runs R3M2's)
    pytest.param('guard G1', NEWLINE.join(['"case" x', '((cd /tmp)', 'echo b', 'python )']), id='R3M1-quoted-case'),
    pytest.param('guard G1', NEWLINE.join(['case x in a) ((cd /tmp)', 'echo b', 'python ) ;; esac']),
                 id='R3M1-groups-in-case'),
    pytest.param('guard G1', NEWLINE.join(['for a in', 'x', 'do :; done', '"for" x in', 'python']),
                 id='R3M2-quoted-for-after-for'),
    pytest.param('guard G1', 'for x in a; do python; done', id='keyword-do'),
    pytest.param('guard G1', 'if true; then python; fi', id='keyword-then'),
    pytest.param('guard G1', 'if false; then :; else python; fi', id='keyword-else'),
    pytest.param('guard G1', '! python', id='keyword-bang'),
    pytest.param('guard G1', 'time python', id='keyword-time'),
    pytest.param('guard G5', 'for x in a; do find / -name x; done', id='keyword-do-search'),
    # Fix pass (temp/j590/task-review-t1.md): aa6ff618's reading always judged first (C1, C2), fed compounds and
    # pipes (I2), `time -p` (I3), `command`/`builtin` (M2)
    pytest.param('guard G1', NEWLINE.join(['for x "in"', 'python']), id='C1-quoted-in'),
    pytest.param('guard G1', 'cat <<<x; case x in x) "esac" ;; python ) echo;; esac', id='C1-quoted-esac'),
    pytest.param('guard G1', "cat <<<x; true || echo \"$(( ' ))\" ; python ; echo \"'\"", id='C2-arithmetic-quote'),
    pytest.param('guard G10', NEWLINE.join(['{ bash; } <<E', CREDENTIALS_READ, 'E']), id='I2-brace-group-fed'),
    pytest.param('guard G10', NEWLINE.join(['if true; then bash; fi <<E', CREDENTIALS_READ, 'E']), id='I2-if-fed'),
    pytest.param('guard G10', NEWLINE.join(['while read l; do bash; done <<E', 'first', CREDENTIALS_READ, 'E']),
                 id='I2-loop-fed'),
    pytest.param('guard G10', NEWLINE.join(['cat <<E | bash', CREDENTIALS_READ, 'E']), id='I2-piped-heredoc'),
    pytest.param('guard G1', NEWLINE.join(['pwsh <<E', 'python', 'E']), id='I2-pwsh-fed'),
    pytest.param('guard G1', 'bash.exe <<< python', id='I2-bash-exe-fed'),
    pytest.param('guard G10', 'time -p ' + CREDENTIALS_READ, id='I3-time-p'),
    pytest.param('guard G10', 'command ' + CREDENTIALS_READ, id='M2-command-cd'),
    pytest.param('guard G10', 'builtin ' + CREDENTIALS_READ, id='M2-builtin-cd'),
    # Fix pass 2 (temp/j590/rereview-r1.md): `command`/`builtin` quoted, escaped, repeated (RR-M1); pwsh's `-` program
    # read from stdin (RR-M2); a piped feed through tee, into a group, a loop, a function (RR-M3); `bash -s` (RR-M4)
    pytest.param('guard G10', '"command" ' + CREDENTIALS_READ, id='RRM1-quoted-command'),
    pytest.param('guard G10', '@command ' + CREDENTIALS_READ, id='RRM1-escaped-command'),
    pytest.param('guard G10', 'command builtin ' + CREDENTIALS_READ, id='RRM1-command-builtin'),
    pytest.param('guard G10', NEWLINE.join(['pwsh -Command - <<E', 'Set-Location ../.claude',
                                            'Get-Content .credentials.json', 'E']), id='RRM2-pwsh-command-stdin'),
    pytest.param('guard G1', NEWLINE.join(['cat <<E | pwsh -File -', 'python', 'E']), id='RRM2-pwsh-file-stdin'),
    pytest.param('guard G10', NEWLINE.join(['cat <<E | tee /dev/null | bash', CREDENTIALS_READ, 'E']), id='RRM3-tee'),
    pytest.param('guard G10', NEWLINE.join(['cat <<E | (bash)', CREDENTIALS_READ, 'E']), id='RRM3-group'),
    pytest.param('guard G10', NEWLINE.join(['cat <<E | while read l; do bash; done', 'first', CREDENTIALS_READ, 'E']),
                 id='RRM3-loop'),
    pytest.param('guard G10', NEWLINE.join(['f() { bash; }; f <<E', CREDENTIALS_READ, 'E']), id='RRM3-function'),
    pytest.param('guard G1', NEWLINE.join(['bash -s <<EOF', 'python', 'EOF']), id='RRM4-bash-s'),
    # Fix pass 3 (temp/j590/rereview-r2.md): a function chain doubling its calls per level (R2-I1: unbounded, 2^N);
    # more wrappers before the runner (R2-M1)
    pytest.param('guard G1', NEWLINE.join([function_chain(24) + ' <<E', 'python', 'E']), id='R2I1-chain-24'),
    pytest.param('guard G1', NEWLINE.join([function_chain(40) + ' <<E', 'python', 'E']), id='R2I1-chain-40'),
    pytest.param('guard G1', NEWLINE.join(['ionice -c3 bash <<E', 'python', 'E']), id='R2M1-ionice'),
    pytest.param('guard G1', NEWLINE.join(['flock /tmp/lock bash <<E', 'python', 'E']), id='R2M1-flock'),
]
J590_ALLOWED = [
    pytest.param(NEWLINE.join(['git commit -m "$(cat <<' + "'EOF'", 'Fix python', '', 'EOF', ')"']), id='commit'),
    pytest.param(NEWLINE.join(['python - <<EOF', 'print(1)', 'EOF']), id='python-heredoc'),
    pytest.param(NEWLINE.join(['bash <<EOF', 'echo hi', 'ls -la', 'EOF']), id='runner-heredoc'),
    pytest.param('sh <<< "ls -la"', id='runner-here-string'),
    pytest.param("bash -c 'cd /tmp && cat notes.txt'", id='runner-program'),
    pytest.param('case $x in a) echo a;; *) echo b;; esac', id='case'),
    pytest.param('y=$(case $x in a) echo a;; (b) echo b;; esac); echo $y', id='case-in-substitution'),
    pytest.param('(case x in x) echo a ;; esac); ls', id='case-in-group'),
    pytest.param('arr=(a b c); echo ${arr[@]}', id='array'),
    pytest.param('for f in a b; do python script.py $f; done', id='loop'),
    pytest.param('if [ -f x ]; then echo y; else echo n; fi', id='if'),
    pytest.param('{ echo a; echo b; } > out.txt', id='brace-group'),
    pytest.param('cd x && make', id='cd-make'),
    pytest.param('cd /tmp x; ls', id='cd-too-many-operands'),
    pytest.param('echo "$((1+2))"; ((i++)); echo $((1<<2))', id='arithmetic'),
    pytest.param('echo "${x:-"default"}"; ls', id='nested-quote'),
    pytest.param(NEWLINE.join(['cat <<E | bash', 'echo hi', 'E']), id='piped-heredoc-runner'),
    pytest.param(NEWLINE.join(['while read l; do echo "$l"; done <<E', 'a', 'E']), id='fed-loop'),
    pytest.param('command -v python; time -p make', id='command-time-p'),
    # RR-M4: a runner only as the command word, a script operand's stdin no program
    pytest.param(NEWLINE.join(['bash ./install.sh <<EOF', 'yes', 'python', 'EOF']), id='RRM4-script-input'),
    pytest.param('echo bash <<< "python"', id='RRM4-runner-as-argument'),
    pytest.param(NEWLINE.join(['cat <<EOF | grep -c bash', 'python', 'EOF']), id='RRM4-piped-to-grep'),
    pytest.param('command -v agy', id='RRM1-command-v'),
    pytest.param(NEWLINE.join(['function f { ls; }; f <<E', 'python', 'E']), id='j668-function-no-runner'),
    pytest.param(NEWLINE.join(['"function" f { bash; }; f <<E', 'python', 'E']), id='j668-quoted-function-word'),
    pytest.param(NEWLINE.join(['build() { make -j4 "$@"; }', 'check() ( cd tests && pytest -q )', 'build && check']),
                 id='j668-everyday-definitions'),
    pytest.param(NEWLINE.join(['f() { :; }', 'case "$1" in a) (ls) ;; b) (pwd) ;; esac']), id='j668-case-groups'),
    pytest.param(NEWLINE.join(['function f', 'ls']), id='j668-function-word-then-command'),
]

# j668 (pass j668, after every pass before): more function forms bash defines (`function` keyword, a subshell or other
# compound body, a body on the next line, a feed on the definition); review T1 C1 (a case pattern's `)` before a
# group), C2 (`function f` + newline + a compound) and M1 (`f() for ...`): passes 2a/2b refuse C1/C2 too.
J668_REFUSED = [
    pytest.param('guard G1', NEWLINE.join(['function f { bash; }; f <<E', 'python', 'E']), id='function-keyword'),
    pytest.param('guard G10', NEWLINE.join(['function f() { bash; }; f <<E', CREDENTIALS_READ, 'E']),
                 id='function-keyword-parens'),
    pytest.param('guard G1', NEWLINE.join(['f() ( bash ); f <<E', 'python', 'E']), id='subshell-body'),
    pytest.param('guard G1', NEWLINE.join(['function f', '{ bash; }', 'f <<E', 'python', 'E']), id='body-next-line'),
    pytest.param('guard G1', NEWLINE.join(['f() { bash; } <<E', 'python', 'E', 'f']), id='definition-feed'),
    pytest.param('guard G1', NEWLINE.join(['function f ( )', '{ bash; }', 'f <<E', 'python', 'E']), id='spaced-parens'),
    pytest.param('guard G1', NEWLINE.join(['f() for i in 1; do bash; done', 'f <<E', 'python', 'E']), id='M1-for-body'),
    pytest.param('guard G1', NEWLINE.join(['f() if true; then bash; fi', 'f <<E', 'python', 'E']), id='M1-if-body'),
    pytest.param('guard G1', NEWLINE.join(['g() { :; }; case x in x) { bash; } ;; esac <<E', 'python', 'E']),
                 id='C1-case-brace'),
]
# T1 C1, C2: the j668 reading alone feeds the runner (`bash -c <feed>`), no definition misread
J668_READ_ALONE = [
    pytest.param(NEWLINE.join(['g() { :; }; case x in x) (bash) ;; esac <<E', 'python', 'E']), id='C1-case-group'),
    pytest.param(NEWLINE.join(['f() { :; }', '{ case x in x) ( bash ) ;; esac; } <<E', 'python', 'E']), id='C1-braces'),
    pytest.param(NEWLINE.join(['f() { :; }', 'cat <<E | { case x in x) ( bash ) ;; esac; }', 'python', 'E']),
                 id='C1-piped'),
    pytest.param(NEWLINE.join(['function f', 'if :; then bash; fi <<E', 'python', 'E', 'f']), id='C2-if'),
    pytest.param(NEWLINE.join(['function f', 'while :; do bash; break; done <<E', 'python', 'E', 'f']), id='C2-while'),
    pytest.param(NEWLINE.join(['function f', 'bash <<E', 'python', 'E']), id='C2-no-body'),
]


@pytest.mark.parametrize('expected, command', J590_REFUSED)
def test_j590_reader_gaps_refused(expected, command, home):
    assert expected in (j524(command, home) or ''), command


@pytest.mark.parametrize('command', J590_ALLOWED)
def test_j590_controls_stay_allowed(command, home):
    assert j524(command, home) is None, command


@pytest.mark.parametrize('expected, command', J668_REFUSED)
def test_j668_function_forms_refused(expected, command, home):
    assert expected in (j524(command, home) or ''), command


@pytest.mark.parametrize('command', J668_READ_ALONE)
def test_j668_reading_alone_feeds_the_runner(command):
    readings = sys.modules['guard_shell'].readings(command, 'j668')
    assert any(argv and argv[:2] == ['bash', '-c'] and 'python' in argv[2] for reading in readings
               for argv, _ in reading), command


def test_j590_rr_c1_passes_1_and_2a_judge_a_repeated_program_once_each(home, monkeypatch):
    """Re-review RR-C1: passes 1 and 2a run with j590's extras off and aa6ff618's memo key, so a runner program met
    again after a cd is judged once per pass (no extra work eats 2a's budget); 2a refuses before any extras pass."""
    calls = []
    real = guard._runner_program_refusal

    def counted(*args):
        calls.append((guard._pass, guard._extras))
        return real(*args)
    monkeypatch.setattr(guard, '_runner_program_refusal', counted)
    command = 'cd a; bash -c "echo x"; cd b; bash -c "echo x"; cat <<<x; python'
    assert 'guard G1' in (j524(command, home) or '')
    # the shipped AG profile, exactly: its G2-G4 context rule reads a runner's surroundings, so each of the 2 runners
    # is judged where it stands (FR-M2, as Codex): 2 in pass 1, 4 in pass 2a (its bash readings); no extras pass.
    # More = a runner judged more often than this per line: the growth this pin guards.
    assert calls == [('plain', False)] * 2 + [('reader', False)] * 4
    # a profile with no context rule keeps the memo: once per pass
    calls.clear()
    no_context = dataclasses.replace(guard.AG, context_segment_rules=())
    args = {'command': command, 'Cwd': home.as_posix() + '/proj'}
    assert 'guard G1' in (guard.judge({'toolCall': {'args': args}}, home.as_posix(), 'linux', no_context) or '')
    assert calls == [('plain', False), ('reader', False)]


def test_j590_r2_i1_function_chain_judged_fast(home):
    """Re-review R2-I1: a 40-level doubling function chain (2^40 calls) is read in linear time and refused."""
    started = time.perf_counter()
    assert 'guard G1' in (j524(NEWLINE.join([function_chain(40) + ' <<E', 'python', 'E']), home) or '')
    assert time.perf_counter() - started < 1.0
