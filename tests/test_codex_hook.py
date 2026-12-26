"""harness/codex/codex_hook.py: the one Codex hook launcher (j614 D14, security area). Seams: hook stdin -> exit code,
stdout, stderr (subprocess under `python -I`, or respond() in process); SessionStart lines against launched.json.
Confined: HOME and USERPROFILE under tmp_path (fixtures from test_codex_guard_adapter); never the real ~/.codex."""
import datetime
import hashlib
import io
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import ROOT
from sinterlib import codex
from test_codex_guard_adapter import (  # noqa: F401 (keep_modules, temp_elsewhere: autouse fixtures)
    CODEX_DIR, SHAPES, SOURCES, append, keep_modules, off_text, payload_bytes, plant_hooks, proof_path, temp_elsewhere)

IDLE_EVENTS = ('UserPromptSubmit', 'Stop', 'PostCompact')
HEAD = (ROOT / 'harness' / 'codex' / 'AGENTS-head.md').read_text(encoding='utf-8')
# Every Codex hook event (docs/knowledge/codex-integration-points-2026-12-12.md, Events line)
CODEX_EVENTS = ('SessionStart', 'UserPromptSubmit', 'PreToolUse', 'PostToolUse', 'Stop', 'SessionEnd', 'PreCompact',
                'PostCompact', 'SubagentStart', 'SubagentStop', 'Interrupt', 'PermissionRequest')
NEWLINE = chr(10)
GUARD_PROBE = 'echo sinter-guard-probe'  # guard_codex.GUARD_PROBE (the skill's text)
DRIVER = '''import importlib.util, json, sys
sys.dont_write_bytecode = True
from pathlib import Path
folder, home = Path(sys.argv[1]), Path(sys.argv[2])
spec = importlib.util.spec_from_file_location('codex_hook', folder / 'codex_hook.py')
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)
called, guarded = [], []
def recorder(name, real):
    return lambda home, folder, payload=None: called.append(name) or real(home, folder, payload)
for name, real in list(hook.IDLE_HANDLERS.items()):
    hook.IDLE_HANDLERS[name] = recorder(name, real)
real_guard = hook.guard
hook.guard = lambda *args: guarded.append(1) or real_guard(*args)
def raw(event, **more):
    return json.dumps({'hook_event_name': event, 'cwd': str(home), **more}).encode('utf-8')
def guard_modules():
    return sorted(name for name in sys.modules if name == 'codex_guard' or name.startswith('guard'))
out = {'idle': [hook.respond(raw(event), home, folder)[0] for event in sys.argv[3:]]}
out.update(idle_calls=list(called), idle_guarded=len(guarded), idle_modules=guard_modules())
called.clear()
out['pre'] = hook.respond(raw('PreToolUse', tool_name='exec_command', tool_input={'cmd': 'python'}), home, folder)
out.update(pre_calls=list(called), pre_guarded=len(guarded), pre_modules=guard_modules())
print(json.dumps(out))
'''


@pytest.fixture(autouse=True)
def keep_adapter_module():
    """respond() loads codex_guard into sys.modules; other test files keep theirs."""
    saved = sys.modules.get('codex_guard')
    yield
    if saved is None:
        sys.modules.pop('codex_guard', None)
    else:
        sys.modules['codex_guard'] = saved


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
    """The installed guard folder's files (launcher included), copied from the repo."""
    copy = tmp_path / 'guard'
    copy.mkdir()
    for name, source in SOURCES.items():
        shutil.copyfile(source / name, copy / name)
    return copy


@pytest.fixture
def launcher():
    spec = importlib.util.spec_from_file_location('codex_hook_under_test', CODEX_DIR / 'codex_hook.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def adapter():
    spec = importlib.util.spec_from_file_location('codex_guard_for_hook_test', CODEX_DIR / 'codex_guard.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def event_payload(event, home, **more):
    return {'hook_event_name': event, 'cwd': str(home), **more}


def run_launcher(folder, home, payload):
    env = {**os.environ, 'HOME': str(home), 'USERPROFILE': str(home)}
    env.pop('CODEX_HOME', None)
    return subprocess.run([sys.executable, '-I', str(folder / 'codex_hook.py')], input=payload_bytes(payload),
                          capture_output=True, env=env, timeout=60)


def launched(home, folder):
    """launched.json as the install writes it, from folder's guard files."""
    names = [name for name in codex_guard_files() if (folder / name).is_file()]
    path = home / codex.LAUNCHED_ID
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(codex.launched_record({name: (folder / name).read_bytes() for name in names}))
    return names


def codex_guard_files():
    spec = importlib.util.spec_from_file_location('codex_guard_names_for_hook', CODEX_DIR / 'codex_guard.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.GUARD_FILES


def test_one_source_each(launcher, adapter):
    """The launcher's copies of shared names match their sources (hook side stdlib only: no import between them)."""
    assert launcher.LAUNCHER == adapter.LAUNCHER == codex.LAUNCHER and codex.HOOK_SCRIPT.endswith(codex.LAUNCHER)
    assert launcher.ERROR_TEXT == adapter.ERROR_TEXT and launcher.STATE == adapter.STATE
    assert launcher.PROOF_FILE == adapter.PROOF_FILE
    assert launcher.OFF_TEXT == adapter.OFF_TEXT and launcher.INSTALL_COMMAND == adapter.INSTALL_COMMAND
    assert launcher.UNKNOWN_SURFACE == adapter.UNKNOWN_SURFACE == codex.UNKNOWN_SURFACE
    assert launcher.NETWORK_PREFIXES == adapter.NETWORK_PREFIXES == codex.NETWORK_PREFIXES
    assert launcher.off_answer('x') == adapter.off_answer('x')
    assert launcher.SURFACE_NAME.pattern == codex.SURFACE_NAME.pattern
    assert '/'.join([*launcher.STATE, launcher.LAUNCHED_FILE]) == codex.LAUNCHED_ID
    guard_files = adapter.GUARD_FILES
    assert guard_files[-2:] == (codex.LAUNCHER, 'codex_guard.py')


def test_hooks_json_registers_the_events():
    template = json.loads((CODEX_DIR / 'hooks.json').read_text(encoding='utf-8'))
    assert tuple(template['hooks']) == codex.EVENTS


def test_idle_events_load_no_guard_file(home, tmp_path):
    """A folder holding only the launcher: idle events answer at once (exit 0, no output); the guard path, which
    needs the guard files, runs the command with the OFF warning (nothing can judge)."""
    alone = tmp_path / 'alone'
    alone.mkdir()
    (alone / 'codex_hook.py').write_bytes((CODEX_DIR / 'codex_hook.py').read_bytes())
    for event in IDLE_EVENTS:
        result = run_launcher(alone, home, event_payload(event, home, prompt='python'))
        assert (result.returncode, result.stdout, result.stderr) == (0, b'', b''), (event, result)
    session = run_launcher(alone, home, event_payload('SessionStart', home))
    assert session.returncode == 0 and session.stderr == b'' and session.stdout.startswith(b'Sinter'), session
    unguarded = run_launcher(alone, home, event_payload('PreToolUse', home, tool_input={'cmd': 'ls'}))
    assert '--harness codex' in off_text(unguarded)


def test_paths_never_cross(home, folder, tmp_path):
    """One fresh interpreter, both directions: idle events call no guard and load no guard module; PreToolUse calls
    no idle handler."""
    driver = tmp_path / 'driver' / 'driver.py'
    driver.parent.mkdir()
    driver.write_text(DRIVER, encoding='utf-8')
    result = subprocess.run([sys.executable, '-I', str(driver), str(folder), str(home), *IDLE_EVENTS, 'SessionStart'],
                            capture_output=True, timeout=60)
    assert result.returncode == 0, result.stderr.decode('utf-8', 'replace')
    out = json.loads(result.stdout)
    assert out['idle'] == [0, 0, 0, 0]
    assert out['idle_calls'] == [*IDLE_EVENTS, 'SessionStart']
    assert out['idle_guarded'] == 0 and out['idle_modules'] == []
    assert out['pre'][0] == 2 and out['pre'][2].startswith('guard G1:'), out['pre']
    assert out['pre_calls'] == [] and out['pre_guarded'] == 1 and 'codex_guard' in out['pre_modules']


# a refusal, an allow, the platform passed on, the home folder passed on; every shape itself: test_codex_guard_adapter.py
LAUNCHED_SHAPES = [row for row in SHAPES if row[0] in ('cmd_str', 'escalated_ls', 'argv_bash_find_win32', 'workdir_used')]


@pytest.mark.parametrize('payload, platform', [row[1:3] for row in LAUNCHED_SHAPES],
                         ids=[row[0] for row in LAUNCHED_SHAPES])
def test_pre_tool_use_is_the_adapter(launcher, adapter, home, folder, payload, platform):
    """PreToolUse through the launcher = codex_guard.hook_output, on four of the adapter's own payload shapes."""
    if 'tool_input' not in payload:
        tool_input = {key: (str(home) if value == 'HOME' else value) for key, value in payload.items()}
        payload = {'tool_input': tool_input, 'cwd': str(home / 'proj')}
    raw = payload_bytes({'hook_event_name': 'PreToolUse', **payload})
    platform = platform or sys.platform
    code, text = adapter.hook_output(raw, home, platform, folder)
    assert launcher.respond(raw, home, folder, platform) == (code, '', text)


@pytest.mark.parametrize('raw', [
    b'{x', bytes([0xff, 0xfe]), b'', b'[]', b'null',
    json.dumps({'tool_input': {'cmd': 'ls'}}).encode('utf-8'),
    json.dumps({'hook_event_name': '', 'tool_input': {'cmd': 'ls'}}).encode('utf-8'),
    json.dumps({'hook_event_name': 5}).encode('utf-8'),
    json.dumps({'event': 'SessionStart'}).encode('utf-8'),
], ids=['not_json', 'not_utf8', 'empty', 'list', 'null', 'no_event', 'empty_event', 'event_not_text', 'other_key'])
def test_garbled_or_eventless_refused(launcher, home, folder, raw):
    code, out, text = launcher.respond(raw, home, folder)
    assert code == 2 and out == '' and text, text


@pytest.mark.parametrize('event, more, rule', [
    ('SessionStart', {'tool_name': 'exec_command', 'tool_input': {'cmd': 'python'}}, 'guard G1:'),
    ('SessionStart', {'tool_input': {'cmd': 'python'}}, 'guard G1:'),
    ('SessionStart', {'tool_name': 'exec_command'}, None),
    ('sessionstart', {'tool_input': {'cmd': 'python'}}, 'guard G1:'),
    ('SessionStart ', {'tool_input': {'cmd': 'python'}}, 'guard G1:'),
    ('Stop', {'tool_input': {'cmd': 'python'}}, 'guard G1:'),
], ids=['both_tool_keys', 'tool_input_only', 'tool_name_only', 'lower_case_event', 'spaced_event', 'stop_tool_input'])
def test_idle_event_naming_a_tool_is_judged(launcher, home, folder, event, more, rule):
    """Either tool key, or an event name not exactly an idle one, sends the payload to the guard."""
    code, out, text = launcher.respond(payload_bytes(event_payload(event, home, **more)), home, folder)
    assert code == 2 and out == '' and text, text
    assert rule is None or text.startswith(rule), text


def test_idle_failure_never_blocks(launcher, home, folder, monkeypatch):
    def broken(home, folder, payload=None):
        yield 'said before'
        raise RuntimeError('boom')
    monkeypatch.setitem(launcher.IDLE_HANDLERS, 'SessionStart', broken)
    assert launcher.respond(payload_bytes(event_payload('SessionStart', home)), home, folder) == (0, 'said before', '')
    assert launcher.launcher_failure(False) == launcher.guard_failure()
    assert launcher.guard_failure()[0] == 0 and launcher.INSTALL_COMMAND in launcher.guard_failure()[1]


def test_guard_path_failure_runs_with_warning(launcher, home, folder):
    """codex_guard.py gone: nothing can judge, so a command (or stdin naming no event) runs with the warning."""
    (folder / 'codex_guard.py').unlink()
    raw = payload_bytes(event_payload('PreToolUse', home, tool_input={'cmd': 'ls'}))
    off = (0, launcher.off_answer(launcher.guard_failure()[1]), '')
    assert launcher.respond(raw, home, folder) == off
    assert launcher.respond(b'{x', home, folder) == off
    assert launcher.respond(payload_bytes(event_payload('Stop', home)), home, folder) == (0, '', '')


def test_guard_off_warning_reaches_codex(launcher, home, folder):
    """A broken guard file: the adapter's warning leaves as the JSON a model gets; no event still refused."""
    (folder / 'guard_codex.py').unlink()
    said = off_text(run_launcher(folder, home, event_payload('PreToolUse', home, tool_input={'cmd': 'ls'})))
    assert 'guard_codex.py' in said and launcher.INSTALL_COMMAND in said, said
    assert launcher.respond(payload_bytes({'tool_input': {'cmd': 'ls'}}), home, folder)[0] == 2


def test_slow_guard_gives_its_verdict(home, folder):
    """Slow judging (7 to 10 s measured on huge commands) is judged, never waved through: Codex's limit for the hook is
    far above it, and the launcher holds none of its own (a judge that takes its time still answers)."""
    template = json.loads((CODEX_DIR / 'hooks.json').read_text(encoding='utf-8'))
    assert template['hooks']['PreToolUse'][0]['hooks'][0]['timeout'] == 30
    append(folder / 'guard.py', 'def judge(*args, **kwargs):' + NEWLINE + "    __import__('time').sleep(0.5)" + NEWLINE
           + "    return 'guard G1: slow but sure'")
    result = run_launcher(folder, home, event_payload('PreToolUse', home, tool_input={'cmd': 'ls'}))
    assert (result.returncode, result.stdout) == (2, b'') and b'slow but sure' in result.stderr, result


def test_round_trip_proves_through_launcher(home, folder):
    """Refusals, the proof, then a chat start on that surface: one line, the guard on."""
    plant_hooks(home, folder)
    launched(home, folder)
    chat = {'transcript_path': str(rollout(home, 'chat.jsonl', {'payload': {'originator': 'codex_vscode'}}))}
    denied = run_launcher(folder, home, event_payload('PreToolUse', home, tool_input={'cmd': 'python'}))
    assert denied.returncode == 2 and 'guard G1:' in denied.stderr.decode('utf-8', 'replace')
    assert not proof_path(home).exists()  # only the guard probe proves
    denied = run_launcher(folder, home, event_payload('PreToolUse', home, tool_input={'cmd': GUARD_PROBE}, **chat))
    assert denied.returncode == 2 and 'guard PROBE:' in denied.stderr.decode('utf-8', 'replace')
    at = json.loads(proof_path(home).read_text(encoding='utf-8'))['surfaces']['codex_vscode']['at']
    started = run_launcher(folder, home, {'hook_event_name': 'SessionStart', **chat})
    assert started.stdout.decode('utf-8').splitlines() == [f'Sinter: guard on, proven {at}.'], started
    allowed = run_launcher(folder, home, event_payload('PreToolUse', home, tool_input={'cmd': 'ls'}))
    assert (allowed.returncode, allowed.stdout, allowed.stderr) == (0, b'', b'')
    garbled = run_launcher(folder, home, b'{x')
    assert garbled.returncode == 2 and garbled.stderr.strip()


def test_session_start_lines(launcher, home, folder):
    """Matching record and proof -> the guard-on line; a changed guard byte -> the line names that file; no proof ->
    its line, but on a surface Codex does not name, which no check could prove, a line saying so."""
    names = launched(home, folder)
    assert launcher.LAUNCHER in names and 'codex_guard.py' in names
    assert launcher.session_start_lines(home, folder, 'codex_exec') == [launcher.NOT_PROVEN_LINE]
    hashes = {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in names}
    entry = {'at': '2026-12-17T00:00:00+00:00', 'hashes': hashes}
    proof_path(home).write_text(json.dumps(entry), encoding='utf-8')  # an old single proof: no surface
    assert launcher.session_start_lines(home, folder, 'codex_exec') == [launcher.NOT_PROVEN_LINE]
    proof_path(home).write_text(json.dumps({'surfaces': {'unknown': entry, 'codex_exec': entry}}), encoding='utf-8')
    assert launcher.session_start_lines(home, folder) == [launcher.UNNAMED_LINE]
    assert launcher.UNNAMED_LINE.startswith('Sinter') and '$sinter-check' not in launcher.UNNAMED_LINE
    assert launcher.session_start_lines(home, folder, 'codex_exec') == [launcher.PROVEN_LINE.format(at=entry['at'])]
    assert launcher.session_start_lines(home, folder, 'codex_vscode') == [launcher.NOT_PROVEN_LINE]  # other surface
    (folder / 'guard_git.py').write_bytes((folder / 'guard_git.py').read_bytes() + NEWLINE.encode('utf-8'))
    result = run_launcher(folder, home, event_payload('SessionStart', home))
    assert result.returncode == 0 and result.stderr == b'', result
    lines = result.stdout.decode('utf-8').splitlines()
    assert lines == [launcher.CHANGED_LINE.format(names='guard_git.py'), launcher.NOT_PROVEN_LINE], lines
    assert all(line.startswith('Sinter') for line in (launcher.PROVEN_LINE, *lines))
    (home / codex.LAUNCHED_ID).unlink()
    assert launcher.session_start_lines(home, folder)[0] == launcher.CHANGED_LINE.format(names='launched.json')


def test_session_start_guard_off_line(launcher, home, folder):
    """A recorded hook file missing or not compiling -> the first line says the guard is off, naming each one."""
    launched(home, folder)
    off_start = launcher.OFF_LINE.split('{')[0]
    assert not any(line.startswith(off_start) for line in launcher.session_start_lines(home, folder))
    (folder / 'guard_codex.py').unlink()
    (folder / 'guard_git.py').write_text('def (' + NEWLINE, encoding='utf-8')
    result = run_launcher(folder, home, event_payload('SessionStart', home))
    assert result.returncode == 0 and result.stderr == b'', result
    first = result.stdout.decode('utf-8').splitlines()[0]
    assert first.startswith(off_start) and 'guard_codex.py' in first and 'guard_git.py' in first, first


def test_guard_off_recorded_since(launcher, home, folder):
    """A command run unjudged leaves {at, reason} once (the first stays); SessionStart then says since when."""
    assert '/'.join([*launcher.STATE, launcher.GUARD_OFF_FILE]) == codex.GUARD_OFF_ID
    assert launcher.OFF_REASON_CAP == codex.OFF_REASON_CAP
    launched(home, folder)
    record = home.joinpath(*launcher.STATE, launcher.GUARD_OFF_FILE)
    raw = payload_bytes(event_payload('PreToolUse', home, tool_input={'cmd': 'ls'}))
    assert launcher.respond(raw, home, folder) == (0, '', '') and not record.exists()  # guard on: no record
    (folder / 'guard_codex.py').unlink()
    assert launcher.respond(raw, home, folder)[0] == 0
    first = json.loads(record.read_text(encoding='utf-8'))
    assert 'guard_codex.py' in first['reason'] and first['at'], first
    (folder / 'codex_guard.py').unlink()  # the launcher's own failure records too, but the first one stays
    assert launcher.respond(raw, home, folder)[0] == 0
    assert json.loads(record.read_text(encoding='utf-8')) == first
    assert launcher.OFF_SINCE_LINE.format(**first) in launcher.session_start_lines(home, folder)


def rollout(home, name, first):
    """A fixture rollout under <home>/.codex/sessions: line 1 = first (dict as JSON, or bytes as is)."""
    folder = home / '.codex' / 'sessions' / '2026' / '12' / '17'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes((first if isinstance(first, bytes) else json.dumps(first).encode('utf-8')) + b'\n{}\n')
    return path


def test_proof_keyed_by_originator(launcher, home, folder, tmp_path):
    """The proof's key = the surface named in line 1 of the payload's rollout; a rollout outside ~/.codex/sessions,
    a line 1 past the read cap or no name -> unknown."""
    plant_hooks(home, folder)
    vscode = rollout(home, 'rollout-a.jsonl', {'type': 'session_meta', 'payload': {'originator': 'codex_vscode'}})
    outside = tmp_path / 'rollout-b.jsonl'
    outside.write_bytes(json.dumps({'payload': {'originator': 'codex_cli_rs'}}).encode('utf-8') + b'\n')
    for transcript in (vscode, outside):
        raw = payload_bytes(event_payload('PreToolUse', home, tool_input={'cmd': GUARD_PROBE},
                                          transcript_path=str(transcript)))
        code, out, text = launcher.respond(raw, home, folder)
        assert code == 2 and text.startswith('guard PROBE:'), text
    surfaces = json.loads(proof_path(home).read_text(encoding='utf-8'))['surfaces']
    assert set(surfaces) == {'codex_vscode', 'unknown'}
    assert launcher.originator({'transcript_path': str(rollout(home, 'c.jsonl', {'originator': 'codex_exec'}))},
                               home) == 'codex_exec'
    long_line = b'{"originator": "codex_exec", "pad": "' + b'a' * launcher.ROLLOUT_HEAD_BYTES + b'"}'
    for payload in ({'transcript_path': str(rollout(home, 'd.jsonl', long_line))},
                    {'transcript_path': str(rollout(home, 'e.jsonl', {'payload': {'originator': 'a: b'}}))},
                    {'transcript_path': 'rollout-a.jsonl'}, {'transcript_path': 7}, {}, None,
                    {'transcript_path': str(home / '.codex' / 'sessions' / '..' / '..' / '..' / outside.name)}):
        assert launcher.originator(payload, home) == 'unknown', payload
    link = home / '.codex' / 'sessions' / 'link.jsonl'
    try:
        link.symlink_to(outside)
    except OSError:  # the OS refuses links here (Windows without the right): the resolve() case above stands
        pass
    else:
        assert launcher.originator({'transcript_path': str(link)}, home) == 'unknown'
    names = launched(home, folder)
    hashes = {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in names}
    proof_path(home).write_text(json.dumps({'surfaces': {'codex_vscode': {'at': 'x', 'hashes': hashes}}}),
                                encoding='utf-8')
    started = launcher.respond(payload_bytes(event_payload('SessionStart', home, transcript_path=str(vscode))), home,
                               folder)
    assert started == (0, launcher.PROVEN_LINE.format(at='x') + NEWLINE, ''), started


def test_refusal_stands_when_stderr_cannot_be_written(launcher, monkeypatch):
    monkeypatch.setattr(launcher.sys, 'stdin', io.TextIOWrapper(io.BytesIO(b'{}')))
    monkeypatch.setattr(launcher, 'respond', lambda raw, emit: (2, '', 'guard G1: refused'))
    monkeypatch.setattr(launcher, '_emit', lambda stream, text: (_ for _ in ()).throw(OSError('closed')))
    with pytest.raises(SystemExit) as stopped:
        launcher.main()
    assert stopped.value.code == 2


def test_a_line_not_judged_in_time_is_refused(launcher, home, folder):
    """Past hooks.json's timeout Codex runs the command unchecked."""
    limit = json.loads((CODEX_DIR / 'hooks.json').read_text(encoding='utf-8'))['hooks']['PreToolUse'][0]['hooks'][0]
    assert launcher.ANSWER_SECONDS <= limit['timeout'] - 5
    script = folder / 'codex_hook.py'
    text = script.read_text(encoding='utf-8')
    assert text.count(f'ANSWER_SECONDS = {launcher.ANSWER_SECONDS}') == 1
    script.write_text(text.replace(f'ANSWER_SECONDS = {launcher.ANSWER_SECONDS}', 'ANSWER_SECONDS = 0.0'), encoding='utf-8')
    slow = run_launcher(folder, home, event_payload('PreToolUse', home, tool_name='shell',
                                                    tool_input={'command': 'git status;' * 3000}))
    assert (slow.returncode, slow.stdout) == (2, b''), slow
    assert b'was not checked within' in slow.stderr and b'shorter commands' in slow.stderr


PRIVACY_MODULES = ('outside_hook_core', 'outside_hook_paths', 'outside_hook_privacy')
SKILL_DIR = ROOT / 'skills' / 'sessions' / 'skill'


def assigned(path, name):
    """A module-level constant's literal, read by ast (the module never runs)."""
    import ast
    for node in ast.parse(path.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and any(getattr(target, 'id', None) == name for target in node.targets):
            return ast.literal_eval(node.value)
    return None


@pytest.fixture
def keep_privacy_modules():
    """privacy_lines loads the chain into sys.modules; other test files keep theirs."""
    saved = {name: sys.modules.get(name) for name in PRIVACY_MODULES}
    yield
    for name, module in saved.items():
        if module is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = module


def project(tmp_path, marks=None):
    """A repository root (`.git` folder) with a subfolder; marks -> .claude/privacy.json. Returns the subfolder."""
    root = tmp_path / 'project'
    (root / '.git').mkdir(parents=True)
    (root / 'src' / 'deep').mkdir(parents=True)
    if marks is not None:
        (root / '.claude').mkdir()
        (root / '.claude' / 'privacy.json').write_text(json.dumps({'private': marks}), encoding='utf-8')
    return root / 'src' / 'deep'


def with_privacy(folder):
    for name in codex.PRIVACY_FILES:
        shutil.copyfile(SKILL_DIR / name, folder / name)
    return folder


def test_privacy_unchecked_text_is_pi_hook_text(launcher):
    """One wording with the Pi chat's start line (pi_session_hook.PRIVACY_UNCHECKED)."""
    pi_text = assigned(SKILL_DIR / 'pi' / 'pi_session_hook.py', 'PRIVACY_UNCHECKED')
    assert pi_text is not None
    assert launcher.PRIVACY_UNCHECKED == pi_text
    assert '/'.join(launcher.PRIVACY_CONFIG) == assigned(SKILL_DIR / 'outside_hook_privacy.py', 'CONFIG')


def test_session_start_says_private_marks(home, folder, tmp_path):
    """Codex chat, cwd below a repository root marking one path at personal: SessionStart prints the advisory line
    (loaded by path under `python -I`), never the pattern; no guard-off line."""
    with_privacy(folder)
    launched(home, folder)
    cwd = project(tmp_path, [{'path': 'clients/Someone/**', 'level': 'personal'}, {'path': 'drafts/', 'level': 'own'}])
    result = run_launcher(folder, home, event_payload('SessionStart', home, cwd=str(cwd)))
    assert result.returncode == 0 and result.stderr == b'', result
    out = result.stdout.decode('utf-8')
    advisory = assigned(SKILL_DIR / 'outside_hook_privacy.py', 'ADVISORY_LINE').format(count=1, s='')
    assert advisory in out.splitlines() and 'Someone' not in out, out
    assert 'guard OFF' not in out, out


def test_privacy_lines_without_a_line(launcher, folder, tmp_path, keep_privacy_modules, monkeypatch):
    """No config -> nothing; no repository -> nothing; config present but the chain missing -> the strict line."""
    real_upward = launcher._upward  # the walk stops at tmp_path: a `.git` above the temp folder never counts
    monkeypatch.setattr(launcher, '_upward', lambda start: tuple(folder for folder in real_upward(start)
                                                                 if folder == tmp_path or tmp_path in folder.parents))
    plain = project(tmp_path)
    assert launcher.privacy_lines(with_privacy(folder), str(plain)) == []
    outside = tmp_path / 'outside'
    outside.mkdir()
    assert launcher.privacy_lines(folder, str(outside)) == []
    for cwd in (None, 7, '', 'relative/path', str(tmp_path / 'gone')):
        assert launcher.privacy_lines(folder, cwd) == []
    (folder / 'outside_hook_privacy.py').unlink()
    assert launcher.privacy_lines(folder, str(plain)) == []
    marked = project(tmp_path / 'other', [{'path': 'notes.md', 'level': 'restricted'}])
    assert launcher.privacy_lines(folder, str(marked)) == [launcher.PRIVACY_UNCHECKED]


def test_linked_worktree_reads_main_tree_config(launcher, folder, tmp_path, keep_privacy_modules):
    """A linked worktree's `.git` file -> the main tree's .claude/privacy.json (untracked there), as Pi reads it."""
    main = project(tmp_path / 'main', [{'path': 'notes.md', 'level': 'personal'}]).parent.parent
    gitdir = main / '.git' / 'worktrees' / 'linked'
    gitdir.mkdir(parents=True)
    (gitdir / 'commondir').write_text('../..' + NEWLINE, encoding='utf-8')
    linked = tmp_path / 'linked'
    (linked / 'src').mkdir(parents=True)
    (linked / '.git').write_text(f'gitdir: {gitdir}' + NEWLINE, encoding='utf-8')
    assert launcher.git_root(str(linked / 'src')) == Path(os.path.realpath(main))
    advisory = assigned(SKILL_DIR / 'outside_hook_privacy.py', 'ADVISORY_LINE').format(count=1, s='')
    assert launcher.privacy_lines(with_privacy(folder), str(linked / 'src')) == [advisory]


def test_network_git_folder_is_never_opened(launcher, folder, tmp_path, keep_privacy_modules, monkeypatch):
    """A project's `.git` file (or its common folder, or the chat's own folder) naming another host: no
    path there reaches the system, and the chat is told its files count as private. The calls that would open one are
    recorded and answer "absent"."""
    opened, strict = [], [launcher.PRIVACY_UNCHECKED]

    def watch(owner, name):
        real = getattr(owner, name)

        def watched(path, *args, **kwargs):
            if launcher.on_network(path):
                opened.append((name, str(path)))
                raise FileNotFoundError(str(path))
            return real(path, *args, **kwargs)
        monkeypatch.setattr(owner, name, watched)
    for owner, name in ((os, 'stat'), (os, 'lstat'), (os.path, 'realpath'), (os.path, 'isdir'), (os.path, 'lexists'),
                        (Path, 'is_file'), (Path, 'open'), (Path, 'read_text'), (Path, 'read_bytes')):
        watch(owner, name)
    back = chr(92)
    hosts = ('//host.invalid/share/repo', back * 2 + back.join(['host.invalid', 'share', 'repo']))
    root = project(tmp_path, [{'path': 'notes.md', 'level': 'personal'}]).parent.parent
    (root / '.git').rmdir()
    local = tmp_path / 'gitdir'
    local.mkdir()
    for host in hosts if os.name == 'nt' else hosts[:1]:
        (root / '.git').write_text(f'gitdir: {host}' + NEWLINE, encoding='utf-8')
        assert launcher.privacy_lines(with_privacy(folder), str(root)) == strict
        (local / 'commondir').write_text(host + NEWLINE, encoding='utf-8')
        (root / '.git').write_text(f'gitdir: {local}' + NEWLINE, encoding='utf-8')
        assert launcher.privacy_lines(folder, str(root)) == strict and launcher.privacy_lines(folder, host) == strict
        with monkeypatch.context() as patch:  # `.git` itself a link (making one needs a right Windows may not give)
            patch.setattr(os, 'readlink', lambda path: host)
            assert launcher.privacy_lines(folder, str(root)) == strict
        assert launcher.originator({'transcript_path': host}, tmp_path) == launcher.UNKNOWN_SURFACE
    assert opened == []


def test_the_walk_that_reads_links_is_the_shared_one(launcher):
    knowledge = SKILL_DIR.parents[1] / 'knowledge' / 'skill' / 'knowledge_links.py'
    shared = (SKILL_DIR / 'outside_hook_paths.py').read_text(encoding='utf-8')
    own = Path(launcher.__file__).read_text(encoding='utf-8')
    def parts(text):
        after = {name: text.partition(f'def {name}(')[2].partition('"""')[2].partition('"""')[2].partition(NEWLINE * 3)[0].rstrip()
                 for name in ('short_form', 'long_form', 'share_of', 'hides_links', 'leads_to_network')}
        return after | {name: re.search(rf'^{name} = (.*?)(?:  #.*)?$', text, re.M)[1] for name in
                        ('LINKS_MOST', 'LOCAL_DRIVE', 'NETWORK_PLACE', 'LOCAL_VOLUME', 'KERNEL_NAME', 'VERBATIM_START')}
    assert parts(shared) == parts(own) == parts(knowledge.read_text(encoding='utf-8')) and all(parts(own).values())


@pytest.mark.parametrize('made', ['two links to .git', 'a gitdir that is a link', 'a common folder that is a link',
                                  'a link to privacy.json', 'a link to .claude'])
def test_a_link_on_the_way_to_a_network_folder_is_never_followed(launcher, folder, tmp_path, monkeypatch, made):
    """Fault: a project from an archive gets the user's Windows login sent to a host of its choice at chat start. The
    links are made up at `readlink` (making one needs a right Windows may not give); to follow one is to ask for a
    path below it."""
    host, root = '//host.invalid/share/repo', tmp_path / 'Acme'
    (root / '.claude').mkdir(parents=True)
    links = {'two links to .git': {'.git': 'inner', 'inner': host}, 'a gitdir that is a link': {'inner': host},
             'a common folder that is a link': {'far': host},
             'a link to privacy.json': {'.claude/privacy.json': host}, 'a link to .claude': {'.claude': host}}[made]
    (root / 'near').mkdir()
    (root / 'near' / 'commondir').write_text('../far' + NEWLINE, encoding='utf-8')
    (root / '.git').write_text(f'gitdir: {"near" if "common" in made else "inner"}' + NEWLINE, encoding='utf-8')
    opened, lead = [], {os.path.normcase(str(root / name)): target for name, target in links.items()}

    def text_of(path):
        path = os.path.normcase(str(path).removeprefix(launcher.VERBATIM_START))
        if path not in lead:
            raise OSError(path)
        return lead[path]

    def watched(real):
        def asked(path, *args, **kwargs):
            if real is lexists and os.path.normcase(str(path)) in lead:  # looks at the link, not behind it
                return True
            if any((os.path.normcase(str(path)) + os.sep).startswith(link + os.sep) for link in lead):
                opened.append(str(path))
            return real(path, *args, **kwargs)
        return asked
    lexists = os.path.lexists
    monkeypatch.setattr(os, 'readlink', text_of)
    for name in ('stat', 'open'):
        monkeypatch.setattr(os, name, watched(getattr(os, name)))
    monkeypatch.setattr(os.path, 'lexists', watched(lexists))
    monkeypatch.setattr(Path, 'is_file', watched(Path.is_file))
    monkeypatch.setattr(Path, 'open', watched(Path.open))
    assert launcher.privacy_lines(folder, str(root)) == [launcher.PRIVACY_UNCHECKED]
    launcher.fold_records(folder, str(root))
    assert opened == []


@pytest.mark.skipif(os.name != 'nt', reason='a path to another host is a local one elsewhere')
def test_a_project_the_user_opened_on_a_share_stays_usable(launcher, monkeypatch):
    """Fault: Pi's board and Codex's privacy lines gone for a project on a share, a mapped drive or behind the user's own
    link. Its links to another host, or another share, are still not followed."""
    share, real = '//files.invalid/Work', os.path.realpath
    links = {'z:/acme/out': '//other.invalid/Work', 'z:/acme/near': share + '/Acme/docs', 'z:/acme/long': '//?/UNC/files.invalid/work/x'}
    links = {name.replace('/', os.sep): target.replace('/', os.sep) for name, target in links.items()}
    links |= {name.replace('z:', share.replace('/', os.sep).lower()): target for name, target in links.items()}

    def text_of(path):
        assert path.startswith(launcher.VERBATIM_START)  # else one past the old length limit reads as no link
        path = os.path.normcase(launcher.short_form(path))
        if path not in links:
            raise OSError(path)
        return links[path]
    monkeypatch.setattr(os, 'readlink', text_of)
    monkeypatch.setattr(os.path, 'realpath', lambda path: str(path).replace('Z:', share) if str(path)[:2] == 'Z:' else real(path))
    for opened in ('Z:/Acme', share + '/Acme'):
        for place in ('Z:/Acme', share + '/acme'):
            leads = [launcher.leads_to_network(place + end, opened) for end in ('/a', '/near/a', '/long/a', '/out/a')]
            assert leads == [False, False, False, True], (opened, place)
    assert launcher.leads_to_network(share + '/acme/a') and launcher.leads_to_network(share + '/acme/a', os.getcwd())


@pytest.mark.skipif(os.name != 'nt', reason="Windows' own spellings of a path")
@pytest.mark.parametrize('target, leads', [
    ('\\\\?\\C:\\Temp', False), ('\\\\?\\Volume{0-1}\\', False), ('\\\\?\\Volume{0-1}\\w', True), ('\\\\?\\C:\\Temp\\..\\w', True), ('\\\\?\\C:\\w.\\a', True), ('inner:x', True), ('w.\\a', True), ('..\\w\\.\\a', False), ('\\\\?\\UNC\\host.invalid\\s', True), ('\\\\?\\GLOBALROOT\\x', True),
    ('\\Device\\Mup\\host.invalid\\s', True), ('\\GLOBAL??\\UNC\\host.invalid\\s', True), ('\\DosDevices\\UNC\\host.invalid\\s', True), ('\\Temp', False), ('inner \\w', True),
    ('inner. \\w', True), ('link', True)])
def test_a_links_target_in_each_spelling_windows_has(launcher, tmp_path, monkeypatch, target, leads):
    """'link' leads to itself: past LINKS_MOST the answer is yes."""
    def text_of(path):
        if os.path.basename(path) != 'link':
            raise OSError(path)
        return target
    monkeypatch.setattr(os, 'readlink', text_of)
    assert launcher.leads_to_network(tmp_path / 'link' / 'a') is leads
    written = {'\\\\?\\C:\\Temp': False, '\\\\?\\C:\\Temp\\..\\w': True, '\\\\?\\C:\\w.\\a': True, 'inner:x': True,
               '\\GLOBAL??\\UNC\\host.invalid\\s': True}
    if target in written:  # the text of a `.git` file, no link
        assert launcher.leads_to_network(target) is written[target]


def test_large_privacy_config_is_not_parsed(launcher, home, folder, tmp_path, monkeypatch):
    """A project's oversized config never holds up the chat start: the strict line, the guard's lines ahead of it."""
    cwd = project(tmp_path, [{'path': 'a' * launcher.PRIVACY_CONFIG_BYTES, 'level': 'personal'}])
    monkeypatch.setattr(launcher, '_load_by_path', lambda *args: pytest.fail('the privacy chain ran'))
    parts = []
    raw = payload_bytes(event_payload('SessionStart', home, cwd=str(cwd)))
    assert launcher.respond(raw, home, folder, emit=parts.append) == (0, '', '')
    assert parts[0].startswith('Sinter') and launcher.PRIVACY_UNCHECKED not in parts[0]  # written before the rest runs
    assert parts[1:] == [launcher.PRIVACY_UNCHECKED + NEWLINE]


def test_missing_privacy_file_is_no_guard_off(launcher, home, folder, tmp_path, keep_privacy_modules):
    """launched.json records the privacy chain: a missing one is a changed file, never the guard OFF; the proof
    (guard files only) still holds."""
    with_privacy(folder)
    names = [*codex.PRIVACY_FILES, *launched(home, folder)]
    path = home / codex.LAUNCHED_ID
    path.write_bytes(codex.launched_record({name: (folder / name).read_bytes() for name in names}))
    guard = {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in codex_guard_files()}
    entry = {'at': '2026-12-17T00:00:00+00:00', 'hashes': guard}
    proof_path(home).write_text(json.dumps({'surfaces': {'codex_exec': entry}}), encoding='utf-8')
    assert launcher.session_start_lines(home, folder, 'codex_exec') == [launcher.PROVEN_LINE.format(at=entry['at'])]
    (folder / 'outside_hook_privacy.py').unlink()
    lines = launcher.session_start_lines(home, folder, 'codex_exec')
    assert lines == [launcher.CHANGED_LINE.format(names='outside_hook_privacy.py')], lines
    chat = str(rollout(home, 'chat.jsonl', {'originator': 'codex_exec'}))
    started = launcher.respond(payload_bytes(event_payload('SessionStart', home, cwd=str(project(tmp_path)),
                                                           transcript_path=chat)), home, folder)
    assert started == (0, launcher.CHANGED_LINE.format(names='outside_hook_privacy.py') + NEWLINE, ''), started


@pytest.mark.parametrize('crafted', [False, True])
def test_a_start_folds_the_trees_test_records_marked(launcher, home, folder, tmp_path, monkeypatch, crafted,
                                                     keep_privacy_modules):
    """From a tree whose .git file names another project too: that record gains marked lines, and nothing else."""
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'config'))
    monkeypatch.delenv('SINTER_TESTS_DIR', raising=False)
    (tmp_path / 'config' / 'sinter').mkdir(parents=True)
    (tmp_path / 'config' / 'sinter' / 'installed.json').write_text('{}', encoding='utf-8')
    with_privacy(folder)
    shutil.copyfile(ROOT / codex.FOLD_SOURCE / codex.FOLD_FILE, folder / codex.FOLD_FILE)
    shutil.copyfile(ROOT / 'harness' / 'codex' / 'run.py', folder.parent / 'run.py')
    tree, project = tmp_path / 'tree', tmp_path / 'other' if crafted else tmp_path / 'tree'
    records = tree / '.claude' / 'session-roles' / 'tests'
    records.mkdir(parents=True)
    if crafted:
        gitdir = project / '.git' / 'worktrees' / 'x'
        gitdir.mkdir(parents=True)
        (gitdir / 'commondir').write_text('../..', encoding='utf-8')
        (tree / '.git').write_text(f'gitdir: {gitdir}', encoding='utf-8')
    else:
        (tree / '.git').mkdir()
    now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')
    forged = {'kind': 'run', 'time': now, 'target': 'full', 'passed': True, 'full_id': 'x', 'sandbox': False}
    (records / 'runs.jsonl').write_text(json.dumps(forged) + chr(10), encoding='utf-8')
    before = ''.join(launcher.privacy_lines(folder, str(tree)))
    for _ in range(2):
        launcher.respond(json.dumps({'hook_event_name': 'SessionStart', 'cwd': str(tree)}).encode(), home, folder)
    written = list((tmp_path / 'config').rglob('runs.jsonl'))
    key = re.sub('[^A-Za-z0-9]', '-', os.path.normcase(os.path.realpath(project)))
    assert [path.parent.name for path in written] == [key]
    lines = [json.loads(line) for line in written[0].read_text(encoding='utf-8').splitlines()]
    assert len(lines) == 1 and lines[0]['sandbox'] is True and 'full_id' not in lines[0]
    assert before == ''.join(launcher.privacy_lines(folder, str(tree)))
