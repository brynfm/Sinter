"""harness/antigravity/guard.py: G1 (python with no program) + G5 (whole-drive or home search), POSIX only (j56 T3).
Case lists ported from mods/guard/tests/rules.test.ts (G1) and drivesearch.test.ts (G5), bash/Linux cases only."""
import importlib.util
import json
import os
import subprocess
import sys

import pytest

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
]
# drivesearch.test.ts:78-102
G5_ALLOWED = [
    'find . -name x', 'find -name x', 'find ../other -name x', 'find / -maxdepth 2 -name x', 'find / -maxdepth 3 -name x',
    'ls /', 'ls -R .', 'grep foo /etc/hosts', 'grep foo /', 'grep -r / src', 'rg / src', 'rg foo',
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
        "machine, and keeps running after the agent that started it is gone. Search the folder the file is in. CIDE's "
        'skills are in ~/.gemini/config/plugins/cide/skills/<name>.')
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


def test_windows_allows_all(home):
    assert run_main(json.dumps(payload('python')), home, platform='win32') == ''


def test_opt_in_log(home):
    text = json.dumps(payload('ls'), indent=2) + '\r'  # raw newlines and CR stripped: one valid JSON line
    log = home / '.gemini' / 'cide' / 'guard-stdin.jsonl'
    run_main(text, home)
    assert not log.exists()
    (home / '.gemini' / 'cide').mkdir(parents=True)
    (home / '.gemini' / 'cide' / 'guard-log').write_text('')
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
    if sys.platform == 'win32':
        assert done.stdout == b''
    else:
        assert json.loads(done.stdout)['decision'] == 'deny'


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


def test_inbox_rule_windows_allows_all(home):
    """The win32 early return in main() skips every rule, these included."""
    for command in ('python3 sessions.py job j3 done', 'export CLAUDE_PID=1'):
        assert run_main(json.dumps(payload(command)), home, platform='win32') == ''
