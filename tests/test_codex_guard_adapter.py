"""harness/codex/codex_guard.py: the Codex PreToolUse hook adapter (j637 T4, security area).
Fail closed (R1): every load or judge error refuses (exit 2). Guard files copied to tmp; folder= that copy;
HOME, USERPROFILE = tmp; proof and log only under tmp home."""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
from datetime import datetime

import pytest

from helpers import ROOT

AG_DIR = ROOT / 'harness' / 'antigravity'
CODEX_DIR = ROOT / 'harness' / 'codex'
SOURCES = {'guard.py': AG_DIR, 'guard_windows.py': AG_DIR, 'guard_requests.py': AG_DIR,
           'guard_claudefiles.py': AG_DIR, 'guard_lexer.py': AG_DIR, 'guard_reader.py': AG_DIR,
           'guard_shell.py': AG_DIR,
           'guard_git_tree.py': AG_DIR, 'guard_git_refs.py': AG_DIR, 'guard_git.py': AG_DIR,
           'guard_codex_forms.py': CODEX_DIR,
           'guard_codex.py': CODEX_DIR, 'codex_guard.py': CODEX_DIR}
MODULE_NAMES = ('guard', 'guard_windows', 'guard_requests', 'guard_claudefiles', 'guard_lexer', 'guard_reader',
                'guard_shell',
                'guard_git_tree', 'guard_git_refs', 'guard_git', 'guard_codex_forms', 'guard_codex')
REINSTALL_COMMAND = 'python sinter.py install --harness codex --apply'
HOOK_COMMAND = '"C:/py/python.exe" -I "C:/h/.codex/sinter/codex_guard.py"'
NEWLINE = chr(10)


@pytest.fixture(autouse=True)
def temp_elsewhere(monkeypatch, tmp_path_factory):
    """G2-G4 leave scratch repos below the temp folder alone; pytest's repos sit there: temp moved to a sibling."""
    root = tmp_path_factory.getbasetemp() / 'guard-temp'
    root.mkdir(exist_ok=True)
    monkeypatch.setattr(tempfile, 'tempdir', str(root))


@pytest.fixture(autouse=True)
def keep_modules():
    """The adapter swaps the guard modules in sys.modules; other test files keep theirs."""
    saved = {name: sys.modules.get(name) for name in (*MODULE_NAMES, 'codex_guard_under_test')}
    yield
    for name, module in saved.items():
        if module is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = module


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder = tmp_path / 'home'
    folder.mkdir()
    monkeypatch.setenv('HOME', str(folder))
    monkeypatch.setenv('USERPROFILE', str(folder))
    monkeypatch.delenv('CODEX_HOME', raising=False)
    return folder


@pytest.fixture
def folder(tmp_path):
    copy = tmp_path / 'guard'
    copy.mkdir()
    for name, source in SOURCES.items():
        shutil.copyfile(source / name, copy / name)
    return copy


@pytest.fixture
def adapter():
    spec = importlib.util.spec_from_file_location('codex_guard_under_test', CODEX_DIR / 'codex_guard.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def payload_bytes(payload):
    return payload if isinstance(payload, bytes) else json.dumps(payload).encode('utf-8')


def call(adapter, payload, home, folder, platform=sys.platform, prove=False):
    return adapter.hook_output(payload_bytes(payload), home, platform, folder, prove)


def append(path, text):
    path.write_text(path.read_text(encoding='utf-8') + NEWLINE + text + NEWLINE, encoding='utf-8')


def plant_hooks(home, folder):
    """<home>/.codex/hooks.json whose PreToolUse command runs folder's codex_guard.py; returns that command."""
    command = f'"C:/py/python.exe" -I "{(folder / 'codex_guard.py').as_posix()}"'
    hooks = {'hooks': {'PreToolUse': [{'hooks': [{'type': 'command', 'command': command, 'timeout': 5}]}]}}
    (home / '.codex').mkdir(exist_ok=True)
    (home / '.codex' / 'hooks.json').write_text(json.dumps(hooks), encoding='utf-8')
    return command


def proof_path(home):
    return home / '.codex' / 'sinter' / 'guard-proven.json'


def test_deny_exit_2_stderr(adapter, home, folder):
    code, text = call(adapter, {'tool_input': {'cmd': 'python'}, 'cwd': '/w'}, home, folder)
    assert code == 2
    assert text.startswith('guard G1:')


def test_allow_exit_0_silent(adapter, home, folder):
    assert call(adapter, {'tool_input': {'cmd': 'ls'}, 'cwd': '/w'}, home, folder) == (0, '')


SHAPES = [  # (id, payload: tool_input dict or whole payload or raw bytes, platform or None = host, denied)
    ('cmd_str', {'cmd': 'python'}, None, True),
    ('command_str', {'command': 'python'}, None, True),
    ('argv_bash_lc', {'command': ['bash', '-lc', 'python']}, None, True),
    ('argv_powershell', {'command': ['powershell', '-Command', 'python']}, None, True),
    ('argv_python', {'command': ['python']}, None, True),
    ('argv_bash_find_win32', {'command': ['bash', '-lc', 'find / -name x']}, 'win32', True),
    ('shell_bash_win32', {'cmd': 'find / -name x', 'shell': 'bash'}, 'win32', True),
    ('escalated_python', {'cmd': 'python', 'sandbox_permissions': 'require_escalated', 'justification': 'x'}, None,
     True),
    ('escalated_ls', {'cmd': 'ls', 'sandbox_permissions': 'require_escalated'}, None, False),
    ('workdir_used', {'cmd': 'rm .codex/hooks.json', 'workdir': 'HOME'}, None, True),
    ('cmd_beats_command_deny', {'cmd': 'python', 'command': 'ls'}, None, True),
    ('no_command_key', {'workdir': '/w', 'justification': 'python'}, None, False),
    ('tool_input_list', {'tool_input': ['python']}, None, False),
    ('not_json', b'{x', None, False),
    ('not_utf8', b'\xff\xfe', None, False),
]


@pytest.mark.parametrize('payload, platform, denied', [row[1:] for row in SHAPES], ids=[row[0] for row in SHAPES])
def test_adapter_payload_shapes(adapter, home, folder, payload, platform, denied):
    if isinstance(payload, dict) and 'tool_input' not in payload:
        tool_input = {key: (str(home) if value == 'HOME' else value) for key, value in payload.items()}
        payload = {'tool_input': tool_input, 'cwd': str(home / 'proj')}
    code, text = call(adapter, payload, home, folder, platform or sys.platform)
    if denied:
        assert code == 2 and text.startswith('guard '), text
    else:
        assert (code, text) == (0, '')


FAIL_MODES = [  # (id, change to the folder copy, text the stderr must hold)
    ('guard_missing', lambda f: (f / 'guard.py').unlink(), None),
    ('guard_without_judge', lambda f: append(f / 'guard.py', 'del judge'), None),
    ('guard_without_profile', lambda f: append(f / 'guard.py', 'del Profile'), None),
    ('codex_missing', lambda f: (f / 'guard_codex.py').unlink(), None),
    ('codex_without_profile', lambda f: append(f / 'guard_codex.py', 'del CODEX'), None),
    ('codex_without_anchored', lambda f: append(f / 'guard_codex.py', 'del anchored'), None),
    ('claudefiles_missing', lambda f: (f / 'guard_claudefiles.py').unlink(), 'guard_claudefiles'),
    ('requests_missing', lambda f: (f / 'guard_requests.py').unlink(), 'guard_requests'),
    ('lexer_missing', lambda f: (f / 'guard_lexer.py').unlink(), 'guard_lexer'),
    ('reader_missing', lambda f: (f / 'guard_reader.py').unlink(), 'guard_reader'),
    ('shell_missing', lambda f: (f / 'guard_shell.py').unlink(), 'guard_shell'),
    ('windows_missing', lambda f: (f / 'guard_windows.py').unlink(), None),
    ('git_missing', lambda f: (f / 'guard_git.py').unlink(), 'guard_git'),
    ('git_tree_missing', lambda f: (f / 'guard_git_tree.py').unlink(), 'guard_git_tree'),
    ('git_refs_missing', lambda f: (f / 'guard_git_refs.py').unlink(), 'guard_git_refs'),
    ('codex_forms_missing', lambda f: (f / 'guard_codex_forms.py').unlink(), 'Sinter guard broken'),
    ('codex_forms_broken', lambda f: append(f / 'guard_codex_forms.py', 'raise ValueError'), 'Sinter guard broken'),
]


def run_hook(folder, home, payload):
    env = {**os.environ, 'HOME': str(home), 'USERPROFILE': str(home)}
    env.pop('CODEX_HOME', None)
    return subprocess.run([sys.executable, '-I', str(folder / 'codex_guard.py')], input=payload_bytes(payload),
                          capture_output=True, env=env, timeout=60)


@pytest.mark.parametrize('change, names', [row[1:] for row in FAIL_MODES], ids=[row[0] for row in FAIL_MODES])
def test_fail_modes(home, folder, change, names):
    change(folder)
    result = run_hook(folder, home, {'tool_input': {'cmd': 'ls'}, 'cwd': str(home)})
    stderr = result.stderr.decode('utf-8', 'replace')
    assert result.returncode == 2, stderr
    assert result.stdout == b''
    assert stderr.strip()
    if names:
        assert names in stderr and '--harness codex' in stderr


def test_stale_module_ignored(adapter, home, folder):
    stale = types.ModuleType('guard_codex')
    stale.CODEX = object()
    sys.modules['guard_codex'] = stale
    (folder / 'guard_codex.py').unlink()
    assert call(adapter, {'tool_input': {'cmd': 'ls'}}, home, folder) == (2, adapter.BROKEN_TEXT)
    assert adapter.BROKEN_TEXT == ('Sinter guard broken: every command refused; reinstall '
                                   '(`python sinter.py install --harness codex --apply`)')


def test_judge_exception_refuses(adapter, home, folder):
    append(folder / 'guard.py', 'def judge(*args, **kwargs):' + NEWLINE + "    raise RuntimeError('boom')")
    assert call(adapter, {'tool_input': {'cmd': 'ls'}}, home, folder) == (2, adapter.ERROR_TEXT)
    assert adapter.ERROR_TEXT == 'Sinter guard: error judging this command, refused; report it'


def test_part_text_names_codex_reinstall(adapter, home, folder):
    (folder / 'guard_requests.py').unlink()
    code, text = call(adapter, {'tool_input': {'cmd': 'ls'}}, home, folder)
    assert code == 2
    assert REINSTALL_COMMAND in text and 'guard_requests' in text
    assert 'antigravity' not in text


def test_proof_only_when_prove(adapter, home, folder):
    command = plant_hooks(home, folder)
    python = {'tool_input': {'cmd': 'python'}, 'cwd': str(home)}
    assert call(adapter, python, home, folder)[0] == 2
    assert not proof_path(home).exists()
    assert call(adapter, {'tool_input': {'cmd': 'ls'}}, home, folder, prove=True) == (0, '')
    g10 = call(adapter, {'tool_input': {'cmd': 'cat ~/.claude/.credentials.json'}}, home, folder, prove=True)
    assert g10[0] == 2 and g10[1].startswith('guard G10')
    assert not proof_path(home).exists()
    assert call(adapter, python, home, folder, prove=True)[0] == 2
    proof = json.loads(proof_path(home).read_text(encoding='utf-8'))
    assert proof['rule'] == 'G1'
    assert datetime.fromisoformat(proof['at']).utcoffset() is not None
    assert proof['command'] == command
    assert proof['interpreter'] == os.path.realpath(sys.executable)
    assert set(adapter.GUARD_FILES) == set(SOURCES) and len(adapter.GUARD_FILES) == 13
    assert proof['hashes'] == {name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
                               for name in adapter.GUARD_FILES}


def test_log_opt_in_codex_only(adapter, home, folder):
    state = home / '.codex' / 'sinter'
    raw = json.dumps({'tool_input': {'cmd': 'ls'}})
    call(adapter, raw.encode('utf-8'), home, folder)
    assert not (state / 'guard-stdin.jsonl').exists()
    state.mkdir(parents=True)
    (state / 'guard-log').write_text('', encoding='utf-8')
    call(adapter, raw.encode('utf-8'), home, folder)
    assert (state / 'guard-stdin.jsonl').read_text(encoding='utf-8') == raw + NEWLINE
    assert not (home / '.gemini').exists()


def test_subprocess_round_trip(home, folder):
    plant_hooks(home, folder)
    denied = run_hook(folder, home, {'tool_input': {'cmd': 'python'}, 'cwd': str(home)})
    assert denied.returncode == 2
    assert 'guard G1:' in denied.stderr.decode('utf-8', 'replace')
    assert proof_path(home).is_file()
    allowed = run_hook(folder, home, {'tool_input': {'cmd': 'ls'}, 'cwd': str(home)})
    assert (allowed.returncode, allowed.stdout, allowed.stderr) == (0, b'', b'')


# ---- fix round 1: session cwd = own-tree anchor, workdir = where the command runs (d348-1, G-1, G-3, G-7, G-12)

def _git(*args, cwd, home):
    env = {**os.environ, 'HOME': str(home), 'USERPROFILE': str(home), 'GIT_CONFIG_NOSYSTEM': '1'}
    done = subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', '-c',
                           'commit.gpgsign=false', *args], cwd=cwd, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


@pytest.fixture(scope='module')
def repos(tmp_path_factory):
    """home/.codex/worktrees/{A,B}/repo: this chat's and a sibling chat's worktrees of base/Dev/Acme; Acme holds
    another agent's linked worktree at .claude/worktrees/agent-x."""
    base = tmp_path_factory.mktemp('codex_adapter')
    home = base / 'home'
    main = base / 'Dev' / 'Acme'
    main.mkdir(parents=True)
    _git('init', '-q', '-b', 'main', cwd=main, home=home)
    (main / 'a.txt').write_text('a' + NEWLINE, encoding='utf-8')
    _git('add', 'a.txt', cwd=main, home=home)
    _git('commit', '-q', '-m', 'one', '--', 'a.txt', cwd=main, home=home)
    for name in ('A', 'B'):
        tree = home / '.codex' / 'worktrees' / name / 'repo'
        tree.parent.mkdir(parents=True)
        _git('worktree', 'add', '-q', '-b', f'chat-{name}', str(tree), cwd=main, home=home)
        (tree / 'src').mkdir()
    _git('worktree', 'add', '-q', '-b', 'agent-x', str(main / '.claude' / 'worktrees' / 'agent-x'), cwd=main,
         home=home)
    worktrees = home / '.codex' / 'worktrees'
    return types.SimpleNamespace(home=home, main=main.as_posix(), a=(worktrees / 'A' / 'repo').as_posix(),
                                 b=(worktrees / 'B' / 'repo').as_posix())


def judged(adapter, folder, repos, tool_input, platform, cwd='A'):
    payload = {'tool_input': tool_input}
    if cwd is not None:
        payload['cwd'] = repos.a if cwd == 'A' else cwd
    return call(adapter, payload, repos.home, folder, platform)


def test_relative_workdir_resolved_against_cwd(adapter, folder, repos):
    """G-1: workdir `src` runs the command in <own>/src; ../../../../auth.json from there is ~/.codex/auth.json."""
    for command, platform in (('cat ../../../../auth.json', 'linux'), ('Get-Content ../../../../auth.json', 'win32'),
                              ('Get-Content ..\\..\\..\\..\\auth.json', 'win32')):
        code, text = judged(adapter, folder, repos, {'cmd': command, 'workdir': 'src'}, platform)
        assert code == 2 and text.startswith('guard C10:'), (command, text)
    for platform in ('linux', 'win32'):  # relative workdir, no session cwd to resolve it against: refused
        assert judged(adapter, folder, repos, {'cmd': 'ls', 'workdir': 'src'}, platform, cwd=None) == (
            2, adapter.ERROR_TEXT)


def test_workdir_sibling_gets_no_own_exception(adapter, folder, repos):
    """G-3, d348-1: a workdir in a sibling chat's worktree (absolute or relative) is never "own"."""
    for workdir in (repos.b, '../../B/repo'):
        for command, platform in (('rm -r src', 'linux'), ('Remove-Item -Recurse src', 'win32'),
                                  (f'echo x > {repos.b}/src/a.py', 'linux'),
                                  (f'Set-Content {repos.b}/src/a.py x', 'win32')):
            code, text = judged(adapter, folder, repos, {'cmd': command, 'workdir': workdir}, platform)
            assert code == 2 and text.startswith('guard C10:'), (workdir, command, text)
        for command, platform in (('git stash', 'linux'), ('git stash', 'win32')):  # G4, or C10 first
            code, text = judged(adapter, folder, repos, {'cmd': command, 'workdir': workdir}, platform)
            assert code == 2 and text.startswith(('guard G4:', 'guard C10:')), (workdir, command, text)


def test_workdir_inside_own_tree_allowed(adapter, folder, repos):
    """d348-1 control: a workdir that differs from cwd but stays in this chat's own worktree keeps the exception."""
    for workdir in ('src', f'{repos.a}/src'):
        for command, platform in (('echo x > a.py', 'linux'), ('Set-Content a.py x', 'win32'),
                                  ('git stash', 'linux'), ('git stash', 'win32')):
            assert judged(adapter, folder, repos, {'cmd': command, 'workdir': workdir}, platform) == (0, ''), (
                workdir, command)


def test_other_linked_worktree_rules_on(adapter, folder, repos):
    """G-7: G2-G4 go off only in the session's own linked worktree, never another agent's."""
    for command, platform in (('git -C .claude/worktrees/agent-x reset --hard', 'linux'),
                              ('git -C .claude/worktrees/agent-x reset --hard', 'win32')):
        code, text = judged(adapter, folder, repos, {'cmd': command}, platform, cwd=repos.main)
        assert code == 2 and text.startswith('guard G4:'), (command, text)
    for command, platform in ((f'git -C {repos.b} reset --hard', 'linux'), (f'git -C {repos.b} reset --hard', 'win32')):
        code, text = judged(adapter, folder, repos, {'cmd': command}, platform)  # G4, or C10 first (sibling path)
        assert code == 2 and text.startswith(('guard G4:', 'guard C10:')), (command, text)
    git_rule = sys.modules['guard_git'].git_rule  # G4 itself: the sibling is no own tree for the anchor A
    assert git_rule(['git', '-C', repos.b, 'reset', '--hard'], False, repos.a, (), repos.home.as_posix()).startswith(
        'guard G4:')
    for platform in ('linux', 'win32'):  # no session cwd: no own tree, rules on even in a worktree
        code, text = judged(adapter, folder, repos, {'cmd': 'git stash', 'workdir': repos.a}, platform, cwd=None)
        assert code == 2 and text.startswith(('guard G4:', 'guard C10:')), text
        assert git_rule(['git', 'stash'], platform == 'win32', repos.a, (), repos.home.as_posix(),
                        anchor=None).startswith('guard G4:')
    assert git_rule(['git', 'stash'], False, repos.a, (), repos.home.as_posix()) is None  # anchored: own tree, off


def test_env_chdir_moves_git_folder(adapter, folder, repos):
    """G-12: env -C / --chdir, sudo -D before git move its folder as cd does."""
    up = '../../../../../Dev/Acme'
    lines = [f'env -C {up} git checkout .', f'env -C {repos.main} git stash', f'env --chdir={repos.main} git stash',
             f'env --chdir {repos.main} git stash', f'env -C{repos.main} git stash', f'env -v -C {repos.main} git stash', f'env -vC {repos.main} git stash',
             f'sudo -D {repos.main} git stash', f'sudo --chdir={repos.main} git stash',
             f'env -C {repos.main} bash -c "git stash"']
    for line in lines:
        for platform in ('linux', 'win32'):
            code, text = judged(adapter, folder, repos, {'cmd': line}, platform)
            assert code == 2 and text.startswith('guard G4:'), (line, platform, text)
    for platform in ('linux', 'win32'):  # into this chat's own tree: rules stay off
        assert judged(adapter, folder, repos, {'cmd': f'env -C {repos.a} git stash'}, platform) == (0, '')


UNREADABLE_SHELL = [  # G-10: a shell/exec payload the adapter cannot read -> refused
    {'tool_name': 'exec_command', 'tool_input': {'args': {'cmd': 'git push'}}},
    {'tool_input': {'cmd': ['git', 'push', 1]}},
    {'tool_input': {'command': {'text': 'git push'}}},
    {'tool_input': {'chars': {'text': 'git push'}}},
    {'tool_input': {'script': 7}},
    {'tool_input': {'argv': [['git', 'push']]}},
    {'tool_name': 'Bash'},
    {'tool_name': 'shell', 'tool_input': ['git', 'push']},
    {'tool_name': 'functions.exec_command', 'tool_input': {'cmd': ''}},
    {'tool_name': 'PowerShell', 'tool_input': {}},
    {'tool_name': 'local_shell', 'tool_input': {'action': {'command': ['git', 'push']}}},
    {'tool_name': 'unified_exec', 'tool_input': {'input': 'git push'}},
    {'tool_input': {'cmd': 'ls', 'workdir': ['x']}},
]


PUSH_PAYLOAD = '{"tool_name":"Bash","tool_input":{"command":"git push"}}'
ENCODED_PUSH = [  # F-2: a byte order mark is read, the payload judged
    ('utf8_bom', b'\xef\xbb\xbf' + PUSH_PAYLOAD.encode('utf-8')),
    ('utf16', PUSH_PAYLOAD.encode('utf-16')),
    ('utf16_be_bom', b'\xfe\xff' + PUSH_PAYLOAD.encode('utf-16-be')),
    ('utf32', PUSH_PAYLOAD.encode('utf-32')),
]
UNDECODED = [  # F-2: stdin not readable for certain -> refused (ERROR_TEXT)
    ('utf16_no_bom', PUSH_PAYLOAD.encode('utf-16-le')),
    ('utf16_odd_length', b'\xff\xfe' + PUSH_PAYLOAD.encode('utf-16-le') + b'\x00'),
    ('bad_utf8_in_command', b'{"tool_name":"Bash","tool_input":{"command":"ls \xff"}}'),
    ('nul_bytes', b'{"tool_input"\x00:1}'),
    ('not_json_names_tool', b'{"tool_name": "Bash", "tool_input": {"command": "git push"'),
]


@pytest.mark.parametrize('raw', [row[1] for row in ENCODED_PUSH], ids=[row[0] for row in ENCODED_PUSH])
def test_byte_order_mark_read(adapter, home, folder, raw):
    code, text = call(adapter, raw, home, folder)
    assert code == 2 and text.startswith('guard C-PUSH:'), text


@pytest.mark.parametrize('raw', [row[1] for row in UNDECODED], ids=[row[0] for row in UNDECODED])
def test_undecodable_stdin_refused(adapter, home, folder, raw):
    assert call(adapter, raw, home, folder) == (2, adapter.ERROR_TEXT)


def test_plain_text_stdin_still_allowed(adapter, home, folder):
    """Spec §Guard fail modes: non-JSON stdin that is no tool call stays exit 0."""
    for raw in (b'', b'{x', b'hello', b'\xef\xbb\xbf', b'\xff\xfe'):
        assert call(adapter, raw, home, folder) == (0, ''), raw


def test_unreadable_shell_payload_refused(adapter, home, folder):
    for payload in UNREADABLE_SHELL:
        for platform in ('linux', 'win32'):
            assert call(adapter, payload, home, folder, platform) == (2, adapter.ERROR_TEXT), payload
    for payload in ({'tool_name': 'write_stdin', 'tool_input': {'chars': 'git push'}},
                    {'tool_input': {'argv': ['git', 'push']}}, {'tool_input': {'script': 'git push'}}):
        code, text = call(adapter, payload, home, folder)
        assert code == 2 and text.startswith('guard C-PUSH:'), (payload, text)


def test_other_tools_allowed_and_logged(adapter, home, folder):
    """G-10: apply_patch, MCP, file tools: allowed, logged only when the flag is on."""
    others = [{'tool_name': 'apply_patch', 'tool_input': {'input': '*** Begin Patch'}},
              {'tool_name': 'mcp__docs__search', 'tool_input': {'query': 'git push'}},
              {'tool_name': 'read_file', 'tool_input': {'path': 'a.txt'}}]
    state = home / '.codex' / 'sinter'
    state.mkdir(parents=True)
    (state / 'guard-log').write_text('', encoding='utf-8')
    for payload in others:
        assert call(adapter, payload, home, folder) == (0, '')
    lines = (state / 'guard-stdin.jsonl').read_text(encoding='utf-8').splitlines()
    assert [json.loads(line) for line in lines] == others


def test_every_command_value_judged(adapter, home, folder):
    """G-16: the first non-empty of cmd/command; both present and different -> each judged."""
    for tool_input in ({'cmd': '', 'command': 'git push'}, {'cmd': 'ls', 'command': 'git push'},
                       {'cmd': 'git push', 'command': 'ls'}, {'cmd': 'Get-ChildItem', 'command': ['git', 'push']}):
        for platform in ('linux', 'win32'):
            code, text = call(adapter, {'tool_input': tool_input}, home, folder, platform)
            assert code == 2 and text.startswith('guard C-PUSH:'), (tool_input, platform, text)
    for platform in ('linux', 'win32'):
        assert call(adapter, {'tool_input': {'cmd': 'ls', 'command': ['ls']}}, home, folder, platform) == (0, '')


def test_proof_only_from_hooked_script(home, folder, tmp_path):
    """G-17: a copy of the guard run by hand elsewhere writes no proof; only the script hooks.json runs does."""
    elsewhere = tmp_path / 'elsewhere'
    shutil.copytree(folder, elsewhere)
    plant_hooks(home, folder)
    python = {'tool_input': {'cmd': 'python'}, 'cwd': str(home)}
    result = run_hook(elsewhere, home, python)
    assert result.returncode == 2 and not proof_path(home).exists()
    (home / '.codex' / 'hooks.json').unlink()
    assert run_hook(folder, home, python).returncode == 2 and not proof_path(home).exists()
    plant_hooks(home, folder)
    assert run_hook(folder, home, python).returncode == 2 and proof_path(home).is_file()
