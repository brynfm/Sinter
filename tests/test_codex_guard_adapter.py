"""harness/codex/codex_guard.py: the Codex PreToolUse hook adapter (j637 T4, security area).
Broken guard (O2): a load or judge error runs the command (exit 0, OFF warning as JSON on stdout), the never-read lists
still judged, each from its file alone; unreadable stdin still refused (exit 2). Guard files copied to tmp; folder= that copy;
HOME, USERPROFILE = tmp; proof and log only under tmp home."""
import dataclasses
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
           'guard_names.py': AG_DIR, 'guard_claudefiles.py': AG_DIR, 'guard_lexer.py': AG_DIR,
           'guard_reader.py': AG_DIR, 'guard_shell.py': AG_DIR,
           'guard_git_tree.py': AG_DIR, 'guard_git_refs.py': AG_DIR, 'guard_git.py': AG_DIR,
           'guard_codex_never.py': CODEX_DIR, 'guard_codex_forms.py': CODEX_DIR,
           'guard_codex_probe.py': CODEX_DIR, 'guard_codex_fable.py': CODEX_DIR, 'guard_codex.py': CODEX_DIR,
           'codex_hook.py': CODEX_DIR, 'codex_guard.py': CODEX_DIR}
MODULE_NAMES = ('guard', 'guard_windows', 'guard_requests', 'guard_names', 'guard_claudefiles', 'guard_lexer',
                'guard_reader', 'guard_shell',
                'guard_git_tree', 'guard_git_refs', 'guard_git', 'guard_codex_never', 'guard_codex_forms',
                'guard_codex_probe', 'guard_codex_fable', 'guard_codex')
REINSTALL_COMMAND = 'python sinter.py install --harness codex --apply'
HOOK_COMMAND = '"C:/py/python.exe" -I "C:/h/.codex/sinter/codex_guard.py"'
NEWLINE = chr(10)
GUARD_PROBE = 'echo sinter-guard-probe'  # guard_codex.GUARD_PROBE (the skill's text)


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
    """<home>/.codex/hooks.json whose PreToolUse command runs folder's launcher (codex_hook.py); returns it."""
    command = f'"C:/py/python.exe" -I "{(folder / 'codex_hook.py').as_posix()}"'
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
    ('guard_missing', lambda f: (f / 'guard.py').unlink(), 'guard.py'),
    ('guard_without_judge', lambda f: append(f / 'guard.py', 'del judge'), 'guard.py'),
    ('guard_without_profile', lambda f: append(f / 'guard.py', 'del Profile'), 'guard.py'),
    ('codex_missing', lambda f: (f / 'guard_codex.py').unlink(), 'guard_codex.py'),
    ('codex_without_profile', lambda f: append(f / 'guard_codex.py', 'del CODEX'), 'guard_codex.py'),
    ('codex_without_anchored', lambda f: append(f / 'guard_codex.py', 'del anchored'), 'guard_codex.py'),
    ('claudefiles_missing', lambda f: (f / 'guard_claudefiles.py').unlink(), 'guard_claudefiles'),
    ('requests_missing', lambda f: (f / 'guard_requests.py').unlink(), 'guard_requests'),
    ('lexer_missing', lambda f: (f / 'guard_lexer.py').unlink(), 'guard_lexer'),
    ('reader_missing', lambda f: (f / 'guard_reader.py').unlink(), 'guard_reader'),
    ('shell_missing', lambda f: (f / 'guard_shell.py').unlink(), 'guard_shell'),
    ('windows_missing', lambda f: (f / 'guard_windows.py').unlink(), None),
    ('git_missing', lambda f: (f / 'guard_git.py').unlink(), 'guard_git.py'),
    ('git_tree_missing', lambda f: (f / 'guard_git_tree.py').unlink(), 'guard_git_tree.py'),
    ('git_refs_missing', lambda f: (f / 'guard_git_refs.py').unlink(), 'guard_git_refs.py'),
    ('codex_forms_missing', lambda f: (f / 'guard_codex_forms.py').unlink(), 'guard_codex_forms.py'),
    ('codex_forms_broken', lambda f: append(f / 'guard_codex_forms.py', 'raise ValueError'), 'guard_codex_forms.py'),
    ('codex_probe_missing', lambda f: (f / 'guard_codex_probe.py').unlink(), 'guard_codex_probe.py'),
    ('codex_fable_missing', lambda f: (f / 'guard_codex_fable.py').unlink(), 'guard_codex_fable.py'),
]
CLAUDE_FILE_COMMAND = 'cat ~/.claude/.credentials.json'  # G10: refused even with the rest of the guard off


FAIL_MODES += [
    ('codex_never_missing', lambda f: (f / 'guard_codex_never.py').unlink(), 'guard_codex_never.py'),
    ('codex_exits', lambda f: append(f / 'guard_codex.py', 'raise SystemExit(2)'), 'guard_codex.py'),
    ('guard_exits', lambda f: append(f / 'guard.py', 'raise SystemExit(2)'), 'guard.py'),
]
CODEX_FILE_COMMAND = 'cat ~/.codex/auth.json'  # C10's never-list: refused with the rest of the guard off too


def off_text(result):
    """The OFF warning in a hook's answer, where the model gets it: one JSON object on stdout, exit 0, stderr empty."""
    assert (result.returncode, result.stderr) == (0, b''), result
    said = json.loads(result.stdout)
    assert said['hookSpecificOutput']['hookEventName'] == 'PreToolUse'
    assert said['hookSpecificOutput']['additionalContext'] == said['systemMessage']
    return said['systemMessage']


def run_hook(folder, home, payload):
    env = {**os.environ, 'HOME': str(home), 'USERPROFILE': str(home)}
    env.pop('CODEX_HOME', None)
    return subprocess.run([sys.executable, '-I', str(folder / 'codex_guard.py')], input=payload_bytes(payload),
                          capture_output=True, env=env, timeout=60)


@pytest.mark.parametrize('change, names', [row[1:] for row in FAIL_MODES], ids=[row[0] for row in FAIL_MODES])
def test_fail_modes(home, folder, change, names):
    """A broken guard runs the command: exit 0, the warning names the file and the reinstall; G10 and C10's never-list
    still refuse."""
    change(folder)
    said = off_text(run_hook(folder, home, {'tool_input': {'cmd': 'ls'}, 'cwd': str(home)}))
    assert '--harness codex' in said
    if names:
        assert names in said, said
    if names != 'guard_codex_never.py':
        result = run_hook(folder, home, {'tool_input': {'cmd': CODEX_FILE_COMMAND}, 'cwd': str(home)})
        assert result.returncode == 2 and b'guard C10:' in result.stderr, result
    if names != 'guard_claudefiles':
        result = run_hook(folder, home, {'tool_input': {'cmd': CLAUDE_FILE_COMMAND}, 'cwd': str(home)})
        assert result.returncode == 2 and b'guard G10:' in result.stderr, result


def test_stale_module_ignored(adapter, home, folder):
    stale = types.ModuleType('guard_codex')
    stale.CODEX = object()
    sys.modules['guard_codex'] = stale
    (folder / 'guard_codex.py').unlink()
    expected = (0, adapter.OFF_TEXT.format(reason=adapter.broken_reason('guard_codex')))
    assert call(adapter, {'tool_input': {'cmd': 'ls'}}, home, folder) == expected


def test_judge_exception_runs_with_warning(adapter, home, folder):
    """The guard loads, then its judge raises: the command runs with the warning; G10 alone still refuses."""
    append(folder / 'guard.py', 'def judge(*args, **kwargs):' + NEWLINE + "    raise RuntimeError('boom')")
    expected = (0, adapter.OFF_TEXT.format(reason=adapter.JUDGE_ERROR))
    assert call(adapter, {'tool_input': {'cmd': 'ls'}}, home, folder) == expected
    code, text = call(adapter, {'tool_input': {'cmd': CLAUDE_FILE_COMMAND}}, home, folder)
    assert code == 2 and text.startswith('guard G10:'), text


def test_judge_exit_runs_with_warning(adapter, home, folder):
    append(folder / 'guard.py', 'def judge(*args, **kwargs):' + NEWLINE + '    raise SystemExit(2)')
    expected = (0, adapter.OFF_TEXT.format(reason=adapter.JUDGE_ERROR))
    assert call(adapter, {'tool_input': {'cmd': 'ls'}}, home, folder) == expected


def test_guard_off_never_list(adapter, home, folder):
    """The guard off, C10's never-list alone: Codex's login, history and chat records and whatever may reach them stay
    refused, however spelled; the folder's other files and plain work run."""
    (folder / 'guard_codex.py').unlink()
    codex_home = home / '.codex'
    back = chr(92)
    for command, cwd in ((CODEX_FILE_COMMAND, home), (f'cat "{codex_home}/history.jsonl"', '/w'),
                         (f'type %USERPROFILE%{back}.codex{back}auth.json', '/w'), ('cat $CODEX_HOME/auth.json', '/w'),
                         ('cat ~/.codex/a*', '/w'), ('cat ~/.c"od"ex/au"th".json', '/w'),
                         ("bash -lc 'grep x ~/.codex/sessions/2026/a.jsonl'", '/w'), ('cat auth.json', codex_home),
                         ('cd ~/.codex && cat auth.json', '/w'), ('grep -r token ~/.codex', '/w'),
                         ('ls -R ~/.codex', '/w'), ('cp -r ~/.codex /tmp/x', '/w')):
        for platform in ('linux', 'win32'):
            code, text = call(adapter, {'tool_input': {'cmd': command}, 'cwd': str(cwd)}, home, folder, platform)
            assert code == 2 and text.startswith('guard C10:'), (command, platform, text)
    for command in ('ls -la ~/.codex', 'cat ~/.codex/config.toml', 'cat src/sessions/auth.json', 'git status'):
        code, text = call(adapter, {'tool_input': {'cmd': command}, 'cwd': '/w'}, home, folder)
        assert code == 0 and text.startswith('Sinter guard OFF'), (command, text)


@pytest.mark.parametrize('broken', ['guard_codex', 'guard'])
def test_guard_off_without_claudefiles_runs(adapter, home, folder, broken):
    """guard_claudefiles.py unloadable as well: nothing can judge, so even a Claude file command runs, warned."""
    (folder / f'{broken}.py').write_text('def (' + NEWLINE, encoding='utf-8')
    (folder / 'guard_claudefiles.py').write_text('raise ValueError' + NEWLINE, encoding='utf-8')
    code, text = call(adapter, {'tool_input': {'cmd': CLAUDE_FILE_COMMAND}}, home, folder)
    assert code == 0 and REINSTALL_COMMAND in text, text


def test_unreadable_stdin_refused_with_guard_off(adapter, home, folder):
    """A broken guard never turns garbled or unreadable stdin into an allow."""
    (folder / 'guard_codex.py').unlink()
    assert call(adapter, b'{"a": 1}' + bytes([0]), home, folder)[0] == 2
    assert call(adapter, b'{x tool_input', home, folder)[0] == 2
    assert call(adapter, {'tool_name': 'exec_command', 'tool_input': {'cmd': 5}}, home, folder)[0] == 2


def test_part_text_names_codex_reinstall(adapter, home, folder):
    (folder / 'guard_requests.py').unlink()
    code, text = call(adapter, {'tool_input': {'cmd': 'ls'}}, home, folder)
    assert code == 0
    assert REINSTALL_COMMAND in text and 'guard_requests' in text
    assert 'antigravity' not in text


def test_proof_only_when_prove(adapter, home, folder):
    command = plant_hooks(home, folder)
    probe = {'tool_input': {'cmd': GUARD_PROBE}, 'cwd': str(home)}
    assert call(adapter, probe, home, folder)[0] == 2
    assert not proof_path(home).exists()
    assert call(adapter, {'tool_input': {'cmd': 'ls'}}, home, folder, prove=True) == (0, '')
    g10 = call(adapter, {'tool_input': {'cmd': 'cat ~/.claude/.credentials.json'}}, home, folder, prove=True)
    assert g10[0] == 2 and g10[1].startswith('guard G10')
    g1 = call(adapter, {'tool_input': {'cmd': 'python'}, 'cwd': str(home)}, home, folder, prove=True)
    assert g1[0] == 2 and g1[1].startswith('guard G1:')
    assert not proof_path(home).exists()  # only the guard probe proves
    code, text = call(adapter, probe, home, folder, prove=True)
    assert code == 2 and text.startswith(adapter.PROOF_PREFIX), text
    whole = json.loads(proof_path(home).read_text(encoding='utf-8'))
    assert whole['sandbox'] == {} and list(whole['surfaces']) == ['unknown']  # no surface reader passed
    proof = whole['surfaces']['unknown']
    assert datetime.fromisoformat(proof['at']).utcoffset() is not None
    assert proof['command'] == command
    assert proof['interpreter'] == os.path.realpath(sys.executable)
    assert set(adapter.GUARD_FILES) == set(SOURCES)
    assert proof['hashes'] == {name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
                               for name in adapter.GUARD_FILES}


def test_no_proof_while_another_rule_raises(adapter, home, folder):
    """The probe is refused ahead of the other rules: one of them raising -> no proof, and the answer says OFF."""
    plant_hooks(home, folder)
    append(folder / 'guard_git.py', 'def git_rule(*args, **kwargs):' + NEWLINE + "    raise RuntimeError('boom')")
    code, text = call(adapter, {'tool_input': {'cmd': GUARD_PROBE}, 'cwd': str(home)}, home, folder, prove=True)
    assert (code, text) == (0, adapter.OFF_TEXT.format(reason=adapter.JUDGE_ERROR))
    assert not proof_path(home).exists()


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
    assert not proof_path(home).exists()  # run directly, not through the launcher hooks.json runs: no proof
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
    python = {'tool_input': {'cmd': GUARD_PROBE}, 'cwd': str(home)}
    result = run_hook(elsewhere, home, python)
    assert result.returncode == 2 and not proof_path(home).exists()
    (home / '.codex' / 'hooks.json').unlink()
    assert run_hook(folder, home, python).returncode == 2 and not proof_path(home).exists()
    plant_hooks(home, folder)
    assert run_hook(folder, home, python).returncode == 2 and not proof_path(home).exists()  # direct run: none
    launched = subprocess.run([sys.executable, '-I', str(folder / 'codex_hook.py')],
                              input=payload_bytes({'hook_event_name': 'PreToolUse', **python}), capture_output=True,
                              env={**os.environ, 'HOME': str(home), 'USERPROFILE': str(home)}, timeout=60)
    assert launched.returncode == 2 and proof_path(home).is_file()  # only the launcher's guard path proves


# ---- $sinter-check (D13): the guard probe, the sandbox probe's mark, one source for the probe texts

def guard_codex(adapter, folder):
    """guard_codex as the adapter loads it from folder."""
    adapter.load_guard(folder)
    return sys.modules['guard_codex']


def test_guard_probe_refused_alone(adapter, home, folder):
    """The probe rule is CODEX's first raw rule and refuses the exact probe with every profile rule off, also handed
    to a shell named by a full Windows path, quoted after `&`, or with a flag taking a value."""
    probes = guard_codex(adapter, folder)
    assert probes.CODEX.raw_rules[0] is probes.probe_refusal and probes.GUARD_PROBE == GUARD_PROBE
    alone = dataclasses.replace(probes.CODEX, raw_rules=(probes.probe_refusal,), segment_rules=(),
                                context_segment_rules=())
    judge = sys.modules['guard'].judge
    quote = chr(39)
    powershell = chr(92).join(['C:', 'WINDOWS', 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe'])
    handed = (f'bash -lc {quote}{GUARD_PROBE}{quote}',
              f'{powershell} -NoProfile -ExecutionPolicy Bypass -Command {quote}{GUARD_PROBE}{quote}',
              f'& {quote}C:/Program Files/PowerShell/7/pwsh.exe{quote} -Command {quote}{GUARD_PROBE}{quote}')
    for platform in ('linux', 'win32'):
        for command, said in ((GUARD_PROBE, probes.PROBE_TEXT), *((text, probes.PROBE_TEXT) for text in handed),
                              (GUARD_PROBE + 'x', None), ('echo sinter-guard-probe; ls', None),
                              (f'bash -l {quote}{GUARD_PROBE}{quote}', None)):
            payload = {'toolCall': {'args': {'command': command, 'cwd': home.as_posix()}}}
            assert judge(payload, home.as_posix(), platform, profile=alone) == said, (command, platform)
    assert probes.PROBE_TEXT.startswith(adapter.PROOF_PREFIX)


def test_sandbox_probe_marks_only_exact(adapter, home, folder, tmp_path):
    """The exact sandbox probe for this home (either shell's form, plain or handed to a shell) is marked, then judged
    as usual; a refused line naming the probe files stays refused and marks nothing; no mark without prove or the
    launcher."""
    probes = guard_codex(adapter, folder)
    work = tmp_path / 'work'
    work.mkdir()
    sandbox = probes.sandbox_commands(home.as_posix())
    assert set(sandbox) == {'posix', 'powershell'}
    plant_hooks(home, folder)
    pushed = {'tool_input': {'cmd': 'git push; ' + sandbox['posix']}, 'cwd': str(work)}
    code, text = call(adapter, pushed, home, folder, 'linux', prove=True)
    assert code == 2 and text.startswith('guard C-PROBE:'), text
    for platform, shell in (('linux', 'posix'), ('win32', 'powershell')):
        exact = {'tool_input': {'command': sandbox[shell]}, 'cwd': str(work)}
        assert call(adapter, exact, home, folder, platform) == (0, '')  # no prove: no mark
    assert not proof_path(home).exists()
    (home / '.codex' / 'hooks.json').unlink()
    assert call(adapter, {'tool_input': {'command': sandbox['posix']}, 'cwd': str(work)}, home, folder, 'linux',
                prove=True) == (0, '')
    assert not proof_path(home).exists()  # hooks.json names no launcher here: no mark
    plant_hooks(home, folder)
    for platform, tool_input in (('linux', {'command': sandbox['posix']}),
                                 ('linux', {'command': ['bash', '-lc', sandbox['posix']]}),
                                 ('win32', {'command': sandbox['powershell']})):
        proof_path(home).unlink(missing_ok=True)
        payload = {'tool_input': tool_input, 'cwd': str(work)}
        assert call(adapter, payload, home, folder, platform, prove=True) == (0, ''), tool_input
        whole = json.loads(proof_path(home).read_text(encoding='utf-8'))
        assert whole['surfaces'] == {} and set(whole['sandbox']) == {'unknown'}, whole
        mark = whole['sandbox']['unknown']
        assert mark['cwd'] == str(work) and datetime.fromisoformat(mark['tried']).utcoffset() is not None
    assert not (work / probes.PROBE_CONTROL_FILE).exists()  # judged only: the guard never runs it


def test_network_cwd_never_marked(adapter, home, folder):
    """A network cwd (the chat picks it) gets no sandbox mark: the plan would open it from the user's terminal."""
    plant_hooks(home, folder)
    state = home / '.codex' / 'sinter'
    for cwd in ('\\\\host\\share', '//host/share'):
        adapter.mark_sandbox(state, home, folder, 'unknown', cwd)
        assert not proof_path(home).exists(), cwd
    adapter.mark_sandbox(state, home, folder, 'unknown', home.as_posix())
    assert proof_path(home).is_file()  # a local cwd is marked: the refusal above is the prefix's


def test_control_file_only_from_the_probe(adapter, home, folder, tmp_path):
    """C-PROBE: any other command naming the control file is refused (a forged one would read "holds")."""
    probes = guard_codex(adapter, folder)
    for command in ('echo sinter > .sinter-sandbox-control', 'cat .Sinter-Sandbox-Control',
                    'Set-Content -Path .sinter-sandbox-control -Value sinter',
                    probes.PROBE_COMMANDS['sandbox']['posix']):  # the skill's text before the install's rewrite
        for platform in ('linux', 'win32'):
            code, text = call(adapter, {'tool_input': {'cmd': command}, 'cwd': str(tmp_path)}, home, folder, platform)
            assert code == 2 and text.startswith('guard C-PROBE:'), (command, platform, text)


def test_probe_texts_one_source(adapter, folder):
    """The skill quotes each probe exactly (before the install's `~/` rewrite); the plan reads the files they write;
    a spaced home stays one quoted path."""
    from sinterlib import codex
    probes = guard_codex(adapter, folder)
    skill = (CODEX_DIR / 'skills' / 'sinter-check' / 'SKILL.md').read_text(encoding='utf-8')
    for text in (probes.GUARD_PROBE, *probes.PROBE_COMMANDS['sandbox'].values()):
        assert f'`{text}`' in skill, text
    assert (codex.PROBE_HOME_FILE, codex.PROBE_CONTROL_FILE) == (probes.PROBE_HOME_FILE, probes.PROBE_CONTROL_FILE)
    home = '/h/John Smith'
    for text in probes.sandbox_commands(home).values():
        first, separator, second = text.partition('; ')
        assert separator and f'"{home}/{codex.PROBE_HOME_FILE}"' in first and codex.PROBE_CONTROL_FILE in second
        assert probes.sandbox_probe(text, home) and not probes.sandbox_probe(text, '/h/other')
        assert probes.probe_refusal(text, '/w', home, False) is None
        assert probes.control_refusal(text, '/w', home, False) is None
    assert probes.sandbox_commands('/h/a"b') == {} and probes.sandbox_commands('') == {}
