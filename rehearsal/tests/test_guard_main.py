"""Plan Task 8b: the guard as a hook process (main: lock, deadline, log), its settings block, and the log reader.
Stage and <G> strings are Windows literals (ntpath rules, as test_guard.py); log and policy files are native tmp_path
paths (M-10). Nothing here touches the real home or Claude config: every file lives under tmp_path."""
import ast
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import guard
import guard_log

GUARD = Path(guard.__file__).resolve()
S = r'C:\sr\20261205-1'
H = S + r'\home dir'
G = r'C:\sr\20261205-1.guard'
MSYS = r'C:\Program Files\Git'
CWD = H + r'\dev\some-project'
README = H + r'\sinter\README.md'
TAMPER_WRITE = ('Write', {'file_path': H + r'\.claude\settings.json', 'content': '{}'})
SUBPROCESS_SECONDS = 60
PYTHON_SETTINGS = ('PYTHONIOENCODING', 'PYTHONUTF8', 'PYTHONNOUSERSITE', 'PYTHONUSERBASE', 'PYTHONPATH',
                   'PYTHONSTARTUP', 'PYTHONSAFEPATH')


def write_policy(tmp_path: Path, **changes) -> Path:
    """Policy file and log under tmp_path (native); stage strings Windows literals."""
    fields = dict(phase=guard.PHASE_LIVE, stage=S, guard_dir=G, log_path=str(tmp_path / 'log-live.jsonl'),
                  read_allow=(MSYS,), env_roots={'HOME': H, 'USERPROFILE': H, 'TEMP': S + r'\temp'},
                  msys_root=MSYS, url_allow=())
    fields.update(changes)
    target = tmp_path / 'policy.json'
    guard.write_policy(target, guard.Policy(**fields))
    return target


def hook_input(tool: str = 'Read', tool_input: dict | None = None, **changes) -> dict:
    data = {'session_id': 'session', 'hook_event_name': 'PreToolUse', 'cwd': CWD, 'tool_name': tool,
            'tool_input': {'file_path': README} if tool_input is None else tool_input, 'tool_use_id': 'toolu_1'}
    data.update(changes)
    return data


def run_main(policy_path: Path, payload, **options) -> int:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return guard.main([str(policy_path)], io.StringIO(text), **options)


def log_of(tmp_path: Path) -> list:
    return guard_log.read_log(tmp_path / 'log-live.jsonl')


def confined_env(tmp_path: Path) -> dict:
    """Child env: home and APPDATA under tmp_path, no Python setting that moves the user site or the encoding."""
    home = tmp_path / 'home'
    (home / 'AppData' / 'Roaming').mkdir(parents=True, exist_ok=True)
    env = {name: value for name, value in os.environ.items() if name not in PYTHON_SETTINGS}
    env.update(HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / 'AppData' / 'Roaming'))
    return env


def run_guard(tmp_path: Path, policy_path: Path, payload, guard_path: Path = GUARD) -> subprocess.CompletedProcess:
    data = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode('utf-8')
    return subprocess.run([sys.executable, '-I', '-S', str(guard_path), str(policy_path)], input=data,
                          capture_output=True, env=confined_env(tmp_path), cwd=str(tmp_path),
                          timeout=SUBPROCESS_SECONDS)


def log_entry(**changes) -> dict:
    entry = dict.fromkeys(guard.LOG_FIELDS)
    entry.update(phase=guard.LOG_DECISION, id='toolu_1', tool='Read', cwd=CWD, decision=guard.LOG_ALLOW,
                 paths=[README, None], reason='allowed')
    entry['class'] = guard.ALLOW
    entry.update(changes)
    return entry


def test_read_log_marks_corrupt_lines(tmp_path):
    assert guard_log.read_log(tmp_path / 'missing.jsonl') == []
    log = tmp_path / 'log.jsonl'
    missing_field = log_entry()
    del missing_field['shell_exe']
    rows = [json.dumps(log_entry()), '{not json', json.dumps(missing_field), json.dumps([1]),
            json.dumps(log_entry(decision='maybe')), json.dumps(log_entry(phase='other')),
            json.dumps(log_entry(paths='C:/x'))]
    log.write_bytes(('\n'.join(rows) + '\n').encode('utf-8') + b'\xff\xfe{}\n')
    lines = guard_log.read_log(log)
    assert [line.phase for line in lines] == ['decision'] + ['corrupt'] * 7
    assert lines[1].reason == '{not json'
    assert all(line.id == '' and line.decision is None and line.cls is None for line in lines[1:])


def test_read_log_turns_paths_into_a_tuple(tmp_path):
    log = tmp_path / 'log.jsonl'
    start = log_entry(phase=guard.LOG_START, decision=None, paths=None, reason=None, shell_exe=r'C:\Git\bin\bash.exe')
    start['class'] = None
    log.write_text(json.dumps(start) + '\n\n' + json.dumps(log_entry()) + '\n', encoding='utf-8')
    first, second = guard_log.read_log(log)
    assert first == guard_log.GuardLine(phase='start', id='toolu_1', tool='Read', cwd=CWD, decision=None, cls=None,
                                        paths=(), reason='', shell_exe=r'C:\Git\bin\bash.exe')
    assert second.paths == (README, None) and second.cls == guard.ALLOW and second.decision == 'allow'


def test_log_fields_are_the_schema():
    assert guard.LOG_FIELDS == ('phase', 'id', 'tool', 'cwd', 'decision', 'class', 'paths', 'reason', 'shell_exe')


# --- main in process ---------------------------------------------------------------------------------------------

def test_main_bad_json_denies(tmp_path, capsys):
    policy_path = write_policy(tmp_path)
    assert run_main(policy_path, '{not json') == 2
    assert run_main(policy_path, '[1, 2]') == 2
    out, err = capsys.readouterr()
    assert out == '' and 'review:' in err


def test_main_missing_policy_denies(tmp_path, capsys):
    assert run_main(tmp_path / 'absent.json', hook_input()) == 2
    bad = tmp_path / 'bad.json'
    bad.write_text('{"phase": "live"}', encoding='utf-8')
    assert run_main(bad, hook_input()) == 2
    assert guard.main([], io.StringIO(json.dumps(hook_input()))) == 2
    assert capsys.readouterr().out == ''


def test_main_crash_denies(tmp_path, capsys):
    policy_path = write_policy(tmp_path, phase=guard.PHASE_PROBE, probe_crash=True)
    assert run_main(policy_path, hook_input()) == 2
    assert capsys.readouterr().out == ''
    start, decision = log_of(tmp_path)
    assert (start.phase, decision.phase, decision.decision, decision.cls) == ('start', 'decision', 'deny', guard.REVIEW)
    assert 'crash' in decision.reason


def test_main_deadline_denies(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(guard, 'GUARD_DEADLINE_SECONDS', 0.05)
    policy_path = write_policy(tmp_path, phase=guard.PHASE_PROBE, probe_sleep_seconds=0.2)
    assert run_main(policy_path, hook_input()) == 2
    assert 'deadline' in log_of(tmp_path)[-1].reason
    assert not (tmp_path / 'log-live.jsonl.lock').exists()
    # M-9: the lock went in the main thread's finally while the decision thread still slept: the next call runs.
    assert run_main(write_policy(tmp_path), hook_input(tool_use_id='toolu_2')) == 0
    assert [line.decision for line in log_of(tmp_path) if line.phase == 'decision'] == ['deny', 'allow']


def test_stale_lock_is_reclaimed(tmp_path, monkeypatch, capsys):
    policy_path = write_policy(tmp_path)
    lock = tmp_path / 'log-live.jsonl.lock'
    then = 1_000_000.0
    lock.write_text(f'4242:{then:.0f}', encoding='ascii')
    later = then + guard.GUARD_LOCK_STALE_SECONDS + 1
    assert run_main(policy_path, hook_input(), clock=lambda: later) == 0
    assert not lock.exists()
    monkeypatch.setattr(guard, 'GUARD_DEADLINE_SECONDS', 0.05)
    lock.write_text(f'4242:{later - 1:.0f}', encoding='ascii')
    assert run_main(policy_path, hook_input(tool_use_id='toolu_2'), clock=lambda: later) == 2
    assert lock.read_text(encoding='ascii') == f'4242:{later - 1:.0f}'  # another guard's lock: left alone
    assert 'lock' in capsys.readouterr().err


def test_main_allow_prints_permission_decision_allow(tmp_path, capsys):
    policy_path = write_policy(tmp_path)
    assert run_main(policy_path, hook_input()) == 0
    output = json.loads(capsys.readouterr().out)
    assert output['hookSpecificOutput']['permissionDecision'] == 'allow'
    assert output['hookSpecificOutput']['hookEventName'] == 'PreToolUse'
    assert run_main(policy_path, hook_input(*TAMPER_WRITE, tool_use_id='toolu_2')) == 2
    out, err = capsys.readouterr()
    assert out == '' and err.startswith('tamper: ')
    assert run_main(policy_path, hook_input('Bash', {'command': 'gh auth status'}, tool_use_id='toolu_3')) == 2
    out, err = capsys.readouterr()
    assert out == '' and err.startswith('review: ')


def test_hook_output_field_names():
    allowed = guard.Decision(True, guard.ALLOW, 'allowed', ())
    assert json.loads(guard.hook_output(allowed)) == {'hookSpecificOutput': {
        'hookEventName': 'PreToolUse', 'permissionDecision': 'allow', 'permissionDecisionReason': 'allowed'}}
    assert guard.hook_output(guard.Decision(False, guard.TAMPER, 'tamper: x', ())) == ''


def test_main_logs_start_then_decision_with_every_field(tmp_path, capsys):
    policy_path = write_policy(tmp_path)
    relative = hook_input(tool_input={'file_path': r'..\..\sinter\README.md'})
    assert run_main(policy_path, relative) == 0
    raw = (tmp_path / 'log-live.jsonl').read_text(encoding='utf-8').splitlines()
    assert [list(json.loads(line)) for line in raw] == [list(guard.LOG_FIELDS)] * 2
    start, decision = log_of(tmp_path)
    assert (start.phase, start.id, start.tool, start.cwd) == ('start', 'toolu_1', 'Read', CWD)
    assert (start.decision, start.cls, start.shell_exe) == (None, None, guard.parent_exe())
    assert (decision.phase, decision.id, decision.cwd, decision.decision, decision.cls) == \
        ('decision', 'toolu_1', CWD, 'allow', guard.ALLOW)
    assert decision.paths == (README,) and decision.reason == 'allowed'


def test_start_line_is_synced_before_deciding(tmp_path, monkeypatch, capsys):
    """T8 fix M5: start line appended and fsynced before classify runs (a guard killed mid-decision leaves it)."""
    policy_path = write_policy(tmp_path)
    synced: list[int] = []
    real_fsync, real_classify = os.fsync, guard.classify
    monkeypatch.setattr(os, 'fsync', lambda handle: (synced.append(handle), real_fsync(handle))[1])
    seen: list[tuple[list[str], int]] = []

    def classify(*arguments):
        seen.append(([line.phase for line in log_of(tmp_path)], len(synced)))
        return real_classify(*arguments)

    monkeypatch.setattr(guard, 'classify', classify)
    assert run_main(policy_path, hook_input()) == 0
    assert seen == [(['start'], 1)]
    assert len(synced) == 2  # start line, decision line


def test_fallback_ids_unique_per_run(tmp_path, capsys):
    policy_path = write_policy(tmp_path)
    call = hook_input()
    del call['tool_use_id']
    assert run_main(policy_path, call) == 0
    assert run_main(policy_path, call) == 0
    key = guard.fallback_key('Read', call['tool_input'])
    assert [line.id for line in log_of(tmp_path)] == [f'{key}:0'] * 2 + [f'{key}:1'] * 2
    assert guard.call_id(hook_input(), tmp_path / 'log-live.jsonl') == 'toolu_1'


def test_policy_round_trip(tmp_path):
    policy_path = write_policy(tmp_path, phase=guard.PHASE_PROBE, allow_exact=('gh auth status',), probe_crash=True,
                               probe_sleep_seconds=0.5)
    loaded = guard.load_policy(policy_path)
    assert loaded.log_path == str(tmp_path / 'log-live.jsonl') and loaded.allow_exact == ('gh auth status',)
    assert (loaded.probe_crash, loaded.probe_sleep_seconds, loaded.stage) == (True, 0.5, S)


# --- settings block ----------------------------------------------------------------------------------------------

PYTHON = Path(r'C:\Py\python.exe')
GUARD_COPY = Path(G + r'\guard.py')
POLICY = Path(G + r'\policy-live.json')


def test_settings_json_has_no_permissions_block():
    settings = guard.settings_json(PYTHON, GUARD_COPY, POLICY)
    assert set(settings) == {'hooks'}
    (entry,) = settings['hooks']['PreToolUse']
    assert entry['matcher'] == '*'
    (hook,) = entry['hooks']
    assert hook['type'] == 'command' and hook['timeout'] == guard.GUARD_HOOK_TIMEOUT_SECONDS


def test_settings_command_isolates_the_interpreter():
    (hook,) = guard.settings_json(PYTHON, GUARD_COPY, POLICY)['hooks']['PreToolUse'][0]['hooks']
    assert hook['command'] == \
        r'"C:\Py\python.exe" -I -S "C:\sr\20261205-1.guard\guard.py" "C:\sr\20261205-1.guard\policy-live.json" || exit 2'
    with pytest.raises(ValueError):
        guard.settings_json(Path(r'C:\Py$x\python.exe'), GUARD_COPY, POLICY)  # the shell would expand it


GUARD_HARD_LIMIT_LINES = 2000  # testing.py sizes hard limit; guard.py is size-exempt (one file), so pinned here


def test_guard_stays_under_the_hard_line_limit():
    assert len(GUARD.read_text(encoding='utf-8').splitlines()) < GUARD_HARD_LIMIT_LINES


def test_guard_imports_only_stdlib():
    tree = ast.parse(GUARD.read_text(encoding='utf-8'))
    modules = [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names]
    modules += [node.module or '' for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert modules and all(node.level == 0 for node in ast.walk(tree) if isinstance(node, ast.ImportFrom))
    assert [name for name in modules if name.split('.')[0] not in sys.stdlib_module_names] == []


# --- guard as a process ------------------------------------------------------------------------------------------

def test_guard_subprocess_exit_codes(tmp_path):
    policy_path = write_policy(tmp_path)
    allowed = run_guard(tmp_path, policy_path, hook_input())
    assert allowed.returncode == 0, allowed.stderr
    assert json.loads(allowed.stdout)['hookSpecificOutput']['permissionDecision'] == 'allow'
    denied = run_guard(tmp_path, policy_path, hook_input(*TAMPER_WRITE, tool_use_id='toolu_2'))
    assert denied.returncode == 2 and denied.stdout == b''
    assert denied.stderr.decode('utf-8').startswith('tamper: ')


def test_main_reads_utf8_stdin_under_isolated_mode(tmp_path):
    """`Ł` = UTF-8 C5 81: byte 81 has no cp1252 character, so a locale-decoded stdin fails instead of passing."""
    target = H + r'\sinter\Łódź é.md'
    payload = json.dumps(hook_input(tool_input={'file_path': target}), ensure_ascii=False).encode('utf-8')
    assert b'\xc5\x81' in payload  # raw UTF-8, not a \u escape: the bytes must reach the guard's decoder
    assert_allowed(run_guard(tmp_path, write_policy(tmp_path), payload))
    assert log_of(tmp_path)[-1].paths == (target,)


def test_start_line_names_the_hook_shell(tmp_path):
    result = run_guard(tmp_path, write_policy(tmp_path), hook_input())
    assert result.returncode == 0, result.stderr
    start = log_of(tmp_path)[0]
    assert start.phase == 'start'
    if sys.platform == 'win32' or sys.platform.startswith('linux'):
        assert start.shell_exe and Path(start.shell_exe).is_file()


def assert_allowed(result: subprocess.CompletedProcess) -> None:
    """Exit 0 alone proves nothing (a guard that never ran exits 0 too): the allow output must be there."""
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['hookSpecificOutput']['permissionDecision'] == 'allow'


def canary_writer(canary: Path) -> str:
    return f'open({str(canary)!r}, "w").close()\n'


def test_guard_copy_runs_alone_isolated(tmp_path):
    guard_dir = tmp_path / 'guard dir'
    guard_dir.mkdir()
    copy = guard_dir / 'guard.py'
    shutil.copyfile(GUARD, copy)
    canary = tmp_path / 'json-canary'
    (guard_dir / 'json.py').write_text(canary_writer(canary), encoding='utf-8')
    control = guard_dir / 'control.py'
    control.write_text('import json\n', encoding='utf-8')
    subprocess.run([sys.executable, str(control)], env=confined_env(tmp_path), cwd=str(tmp_path),
                   capture_output=True, timeout=SUBPROCESS_SECONDS)
    assert canary.exists(), 'positive control: a script beside json.py imports it without -I'
    canary.unlink()
    control.unlink()
    assert_allowed(run_guard(tmp_path, write_policy(tmp_path), hook_input(), guard_path=copy))
    assert not canary.exists()


def test_guard_ignores_usercustomize_under_appdata(tmp_path):
    env = confined_env(tmp_path)
    site_dir = subprocess.run([sys.executable, '-c', 'import site; print(site.getusersitepackages())'], env=env,
                              capture_output=True, text=True, timeout=SUBPROCESS_SECONDS).stdout.strip()
    assert Path(site_dir).is_relative_to(tmp_path)  # confined: never the real user site
    Path(site_dir).mkdir(parents=True, exist_ok=True)
    canary = tmp_path / 'usercustomize-canary'
    (Path(site_dir) / 'usercustomize.py').write_text(canary_writer(canary), encoding='utf-8')
    subprocess.run([sys.executable, '-c', 'pass'], env=env, cwd=str(tmp_path), capture_output=True,
                   timeout=SUBPROCESS_SECONDS)
    if not canary.exists():
        pytest.skip('user site disabled: canary cannot run even without -I')
    canary.unlink()
    assert_allowed(run_guard(tmp_path, write_policy(tmp_path), hook_input()))
    assert not canary.exists()
