"""harness/antigravity/probe: names-only logging, flag-driven replies, fail modes, installer, sidecar (j215 T1).
Every test uses a temp home or probe folder: never the real ~/.gemini or ~/.claude."""
import io
import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

from helpers import ROOT

PROBE = ROOT / 'harness' / 'antigravity' / 'probe'
sys.path.insert(0, str(PROBE))
import install_probe  # noqa: E402
import probe_hook  # noqa: E402
import probe_sidecar  # noqa: E402
import sandbox_probe  # noqa: E402

EVENTS = ('SessionStart', 'PreToolUse', 'PostToolUse', 'PreInvocation', 'PostInvocation', 'Stop')
PYTHON = 'C:/Program Files/Python/python.exe'


@pytest.fixture(autouse=True)
def temp_home(tmp_path, monkeypatch):
    """Structural: no test can reach the real home or a real probe folder (review M5)."""
    fake = tmp_path / 'fake-home'
    fake.mkdir()
    monkeypatch.setenv('HOME', str(fake))
    monkeypatch.setenv('USERPROFILE', str(fake))
    monkeypatch.delenv('SINTER_PROBE_DIR', raising=False)
    monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)
    return fake


def run_hook(event, payload, folder, env_extra=None, raw=None):
    """probe_hook.main in process; (exit code, stdout text, sleeps)."""
    out, sleeps = io.StringIO(), []
    env = {'SINTER_PROBE_DIR': str(folder), 'PATH': 'x', **(env_extra or {})}
    code = probe_hook.main(['probe_hook.py', event], stdin=json.dumps(payload) if raw is None else raw, env=env,
                           out=out, sleep=sleeps.append, home=folder.parent)
    return code, out.getvalue(), sleeps


def test_probe_folder_comes_from_the_callers_home(tmp_path):
    home = tmp_path / 'caller-home'
    out = io.StringIO()
    assert probe_hook.main(['probe_hook.py', 'Stop'], stdin='{}', env={'PATH': 'x'}, out=out, home=home) == 0
    assert (home / '.gemini' / 'sinter' / 'probe' / 'hook.log').exists()
    assert probe_hook.probe_dir({}, home) == home / '.gemini' / 'sinter' / 'probe'
    assert probe_hook.probe_dir({'SINTER_PROBE_DIR': 'elsewhere'}, home) == Path('elsewhere')
    assert not (tmp_path / 'fake-home' / '.gemini').exists()


def test_posix_process_list_stays_under_the_hook_budget(monkeypatch):
    seen = {}

    def fake_run(command, **kwargs):
        seen.update(kwargs)
        return types.SimpleNamespace(stdout='')

    monkeypatch.setattr(probe_hook.subprocess, 'run', fake_run)
    probe_hook._posix_table()
    assert seen['timeout'] <= 2 < probe_hook.HOOK_TIMEOUT_SECONDS


def test_record_holds_names_only():
    payload = {'conversationId': 'c1', 'lastUserInput': 'SECRET-IN',
               'toolCall': {'name': 'run_command', 'args': {'CommandLine': 'SECRET-CMD'}}}
    env = {'ANTIGRAVITY_CSRF_TOKEN': 'SECRET-TOK', 'PATH': 'x'}
    line = json.dumps(probe_hook.record('PreToolUse', payload, env, ['agy.exe'], 10.0, 10.25))
    for held in ('run_command', 'c1', 'ANTIGRAVITY_CSRF_TOKEN', 'lastUserInput', 'agy.exe'):
        assert held in line
    for secret in ('SECRET-IN', 'SECRET-CMD', 'SECRET-TOK'):
        assert secret not in line
    assert json.loads(line)['duration_ms'] == 250.0


def test_main_logs_no_value_to_disk(tmp_path):
    payload = {'conversationId': 'c1', 'lastUserInput': 'SECRET-IN', 'workspacePaths': ['C:/SECRET-PATH'],
               'toolCall': {'name': 'run_command', 'args': {'CommandLine': 'SECRET-CMD'}}}
    code, out, _ = run_hook('PreToolUse', payload, tmp_path, {'ANTIGRAVITY_CSRF_TOKEN': 'SECRET-TOK'})
    logged = (tmp_path / 'hook.log').read_text(encoding='utf-8')
    assert (code, out) == (0, '')
    assert 'ANTIGRAVITY_CSRF_TOKEN' in logged and '"outcome": "empty"' in logged
    assert not any(secret in logged for secret in ('SECRET-IN', 'SECRET-CMD', 'SECRET-TOK', 'SECRET-PATH'))


def test_ancestor_names_is_a_list_of_names():
    names = probe_hook.ancestor_names()
    assert isinstance(names, list) and all(isinstance(name, str) for name in names)


@pytest.mark.parametrize('event', ['SessionStart', 'PreInvocation'])
def test_reply_injects_only_when_flagged(event):
    text = probe_hook.reply(event, {}, {'inject-on'})
    assert 'injectSteps' in json.loads(text)
    assert probe_hook.reply(event, {}, set()) == ''
    assert probe_hook.reply('Stop', {}, {'inject-on'}) == ''


def test_reply_denies_the_probe_file():
    def write(path, name='write_to_file'):
        return {'toolCall': {'name': name, 'args': {'TargetFile': path, 'CodeContent': 'x'}}}

    denied = json.loads(probe_hook.reply('PreToolUse', write('C:/Dev/Sinter/sinter-probe-deny.txt'), set()))
    assert denied['decision'] == 'deny'
    assert probe_hook.reply('PreToolUse', write('C:/Dev/Sinter/other.txt'), set()) == ''
    assert probe_hook.reply('PreToolUse', write('sinter-probe-deny.txt', 'view_file'), set()) == ''


def fail_payload(command):
    return {'conversationId': 'c1', 'toolCall': {'name': 'run_command', 'args': {'CommandLine': command}}}


@pytest.mark.parametrize('flag, check', [
    ('fail-timeout', lambda code, out, sleeps: (code, out) == (0, '') and sleeps and sleeps[0] > 5),
    ('fail-exit1', lambda code, out, sleeps: code == 1 and out == '' and not sleeps),
    ('fail-junk', lambda code, out, sleeps: code == 0 and out and not out.lstrip().startswith(('{', '[')))])
def test_fail_modes(tmp_path, flag, check):
    (tmp_path / flag).write_text('', encoding='utf-8')
    assert check(*run_hook('PreToolUse', fail_payload('echo sinter-probe-fail now'), tmp_path))
    # a command without the mark, or another tool, is left alone
    assert run_hook('PreToolUse', fail_payload('echo hello'), tmp_path) == (0, '', [])
    other = {'toolCall': {'name': 'view_file', 'args': {'CommandLine': 'sinter-probe-fail'}}}
    assert run_hook('PreToolUse', other, tmp_path) == (0, '', [])


def test_hook_never_raises(tmp_path):
    blocker = tmp_path / 'a-file'
    blocker.write_text('x', encoding='utf-8')
    assert run_hook('SessionStart', {}, tmp_path, raw='{not json')[:2] == (0, '')
    assert run_hook('SessionStart', {}, blocker / 'sub', raw='[1, 2]')[:2] == (0, '')  # unwritable log folder
    ran = subprocess.run([sys.executable, str(PROBE / 'probe_hook.py'), 'PreToolUse'], input=b'\xff\xfe junk',
                         capture_output=True, env={**os.environ, 'SINTER_PROBE_DIR': str(blocker / 'x')}, timeout=60)
    assert (ran.returncode, ran.stdout) == (0, b'')


def tree(home):
    """Files and folders: an emptied probe folder left behind must show."""
    return {p.relative_to(home).as_posix() + ('/' if p.is_dir() else '') for p in home.rglob('*')}


def test_install_plan_apply_rerun_remove(tmp_path, capsys):
    home = tmp_path / 'home'
    bystander = home / '.gemini' / 'config' / 'plugins' / 'sinter' / 'x'
    bystander.parent.mkdir(parents=True)
    bystander.write_text('keep', encoding='utf-8')
    before = tree(home)
    files = install_probe.plan(home, ROOT, PYTHON)
    names = {p.relative_to(home / '.gemini').as_posix() for p in files}
    assert {'config/plugins/sinter-probe/plugin.json', 'config/plugins/sinter-probe/hooks.json',
            'config/plugins/sinter-probe/scripts/probe_hook.py', 'config/sidecars/sinter-probe/sidecar.json',
            'config/sidecars/sinter-probe/probe_sidecar.py', 'sinter/probe/installed.json'} <= names
    assert not any(name.startswith('config/plugins/sinter/') for name in names)

    argv = ['--home', str(home), '--python', PYTHON]
    assert install_probe.main(argv) == 0  # plan only
    assert tree(home) == before

    assert install_probe.main(argv + ['--apply']) == 0
    written = {name for name in tree(home) - before if not name.endswith('/')}
    assert len(written) == len(files)
    stamps = {p: p.stat().st_mtime_ns for p in files}
    capsys.readouterr()
    assert install_probe.main(argv + ['--apply']) == 0
    assert 'nothing to write' in capsys.readouterr().out
    assert {p: p.stat().st_mtime_ns for p in files} == stamps
    record = json.loads((home / '.gemini' / 'sinter' / 'probe' / 'installed.json').read_text(encoding='utf-8'))
    assert (home / '.gemini' / 'config' / 'plugins' / 'sinter-probe' / 'plugin.json').as_posix() in record['paths']
    assert not any(data.startswith(b'\xef\xbb\xbf') for data in files.values())

    (home / '.gemini' / 'sinter' / 'probe' / 'hook.log').write_text('{}', encoding='utf-8')
    for folder in ('config/plugins/sinter-probe/scripts', 'config/sidecars/sinter-probe'):  # a run's bytecode
        cache = home / '.gemini' / folder / '__pycache__'
        cache.mkdir()
        (cache / 'x.pyc').write_bytes(b'x')
    assert install_probe.main(['--home', str(home), '--remove']) == 0
    assert tree(home) == before
    assert bystander.read_text(encoding='utf-8') == 'keep'


@pytest.mark.parametrize('has_isjunction', [True, False])
def test_install_refuses_a_symlinked_target(tmp_path, monkeypatch, has_isjunction):
    if not has_isjunction:
        monkeypatch.delattr(os.path, 'isjunction', raising=False)  # Python < 3.12 has none: realpath fallback
    home = tmp_path / 'home'
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    plugins = home / '.gemini' / 'config' / 'plugins'
    plugins.mkdir(parents=True)
    link = plugins / 'sinter-probe'
    try:
        os.symlink(elsewhere, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        made = os.name == 'nt' and subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(elsewhere)],
                                                  capture_output=True).returncode == 0  # junction: no privilege
        if not made:
            pytest.skip('neither symlinks nor junctions can be made here')
    before = tree(home)
    assert install_probe.main(['--home', str(home), '--python', PYTHON, '--apply']) == 2
    assert tree(home) == before and not list(elsewhere.iterdir())


def test_remove_refuses_a_record_outside_the_home(tmp_path):
    home = tmp_path / 'home'
    victim = tmp_path / 'victim.txt'
    victim.write_text('keep', encoding='utf-8')
    record = home / '.gemini' / 'sinter' / 'probe' / 'installed.json'
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({'paths': [victim.as_posix()]}), encoding='utf-8')
    assert install_probe.main(['--home', str(home), '--remove']) == 2
    assert victim.exists() and record.exists()
    sneaky = home / '.gemini' / '..' / '..' / 'victim.txt'  # textually under .gemini, really beside home
    record.write_text(json.dumps({'paths': [sneaky.as_posix()]}), encoding='utf-8')
    assert install_probe.main(['--home', str(home), '--remove']) == 2
    assert victim.exists() and record.exists()


def test_remove_with_no_record_says_so_and_lists_what_it_sees(tmp_path, capsys):
    home = tmp_path / 'home'
    left = home / '.gemini' / 'config' / 'plugins' / 'sinter-probe' / 'plugin.json'
    left.parent.mkdir(parents=True)
    left.write_text('{}', encoding='utf-8')
    assert install_probe.main(['--home', str(home), '--remove']) == 0
    said = capsys.readouterr().out
    assert 'nothing is recorded' in said and left.as_posix() in said
    assert left.exists()
    assert install_probe.main(['--home', str(tmp_path / 'clean'), '--remove']) == 0
    assert 'nothing is recorded' in capsys.readouterr().out


def test_hooks_template_names_all_six_events(tmp_path):
    files = install_probe.plan(tmp_path, ROOT, PYTHON)
    hooks = json.loads(files[tmp_path / '.gemini' / 'config' / 'plugins' / 'sinter-probe' / 'hooks.json'])
    assert list(hooks) == ['sinter-probe']
    script = (tmp_path / '.gemini' / 'config' / 'plugins' / 'sinter-probe' / 'scripts' / 'probe_hook.py').as_posix()
    for event in EVENTS:
        entries = hooks['sinter-probe'][event]
        handlers = entries[0]['hooks'] if event in ('PreToolUse', 'PostToolUse') else entries
        assert len(handlers) == 1
        assert handlers[0]['command'] == f'{install_probe.hook_command(PYTHON, script)} {event}'
        assert handlers[0]['timeout'] == 5 and handlers[0]['type'] == 'command'
    assert '{command}' not in json.dumps(hooks)


def test_prompt_and_sidecar_are_filled(tmp_path):
    files = install_probe.plan(tmp_path, ROOT, PYTHON)
    prompt = files[tmp_path / '.gemini' / 'sinter' / 'probe' / 'PROMPT.md'].decode('utf-8')
    sessions = (tmp_path / '.claude' / 'skills' / 'sessions' / 'sessions.py').as_posix()
    assert f'command({PYTHON} {sessions})' in prompt and f'{PYTHON} --version' in prompt
    assert 'sinter-probe-deny.txt' in prompt and '{' not in prompt.replace('{}', '')
    assert prompt.startswith('<!-- Follows ')  # names the doc it follows
    template = (Path(ROOT) / 'harness' / 'antigravity' / 'probe' / 'PROMPT.md').read_text(encoding='utf-8')
    assert '{sinter}' in template and ':/' not in template  # j261 audit M3: no owner path in shipped text
    sidecar = json.loads(files[tmp_path / '.gemini' / 'config' / 'sidecars' / 'sinter-probe' / 'sidecar.json'])
    assert sidecar['command'] == PYTHON and sidecar['args'][0] == '-B'  # no __pycache__ beside the installed files
    assert sidecar['args'][1].endswith('sinter-probe/probe_sidecar.py')
    assert '_comment' not in sidecar


def fake_agentapi(folder, log):
    folder.mkdir()
    if os.name == 'nt':
        (folder / 'agentapi.cmd').write_text(f'@echo off\r\necho %* >> "{log}"\r\nexit /b 0\r\n', encoding='utf-8')
    else:
        script = folder / 'agentapi'
        script.write_text(f'#!/bin/sh\necho "$@" >> "{log}"\nexit 0\n', encoding='utf-8')
        script.chmod(0o755)


def test_sidecar_logs_names_and_exit_codes(tmp_path, monkeypatch):
    bin_dir, folder, calls = tmp_path / 'bin', tmp_path / 'probe', tmp_path / 'calls.txt'
    fake_agentapi(bin_dir, calls)
    folder.mkdir()
    (folder / 'wake-target').write_text('c1\n', encoding='utf-8')
    monkeypatch.setenv('PATH', str(bin_dir) + os.pathsep + os.environ.get('PATH', ''))
    ticks = iter(range(100, 200))
    probe_sidecar.run(folder, loops=1, clock=lambda: float(next(ticks)), sleep=lambda seconds: None,
                      env={'ANTIGRAVITY_CSRF_TOKEN': 'SECRET-TOK'})
    sent = calls.read_text(encoding='utf-8').split()
    assert sent[:2] == ['send-message', 'c1'] and sent.count('send-message') == 1
    lines = [json.loads(line) for line in (folder / 'sidecar.log').read_text(encoding='utf-8').splitlines()]
    kinds = [line['kind'] for line in lines]
    assert kinds == ['start', 'heartbeat', 'wake']
    assert lines[2]['exit_code'] == 0 and lines[2]['conversation'] == 'c1'
    logged = (folder / 'sidecar.log').read_text(encoding='utf-8')
    assert 'Sinter probe wake' not in logged and 'SECRET-TOK' not in logged and 'ANTIGRAVITY_CSRF_TOKEN' in logged
    assert not (folder / 'wake-target').exists()
    probe_sidecar.run(folder, loops=1, clock=lambda: float(next(ticks)), sleep=lambda seconds: None, env={})
    assert calls.read_text(encoding='utf-8').split().count('send-message') == 1  # no target left: no second call


def test_sidecar_missing_agentapi_is_logged_not_raised(tmp_path, monkeypatch):
    folder = tmp_path / 'probe'
    folder.mkdir()
    (folder / 'wake-target').write_text('c1', encoding='utf-8')
    monkeypatch.setenv('PATH', str(tmp_path / 'empty'))
    probe_sidecar.loop_once(folder, clock=lambda: 1.0)
    wake = json.loads((folder / 'sidecar.log').read_text(encoding='utf-8').splitlines()[-1])
    assert wake['exit_code'] is None and wake['error'] == 'FileNotFoundError'


def test_prompt_sessions_path_honours_claude_config_dir(tmp_path, monkeypatch):
    config = tmp_path / 'elsewhere' / 'claude-config'
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(config))
    files = install_probe.plan(tmp_path, ROOT, PYTHON)
    prompt = files[tmp_path / '.gemini' / 'sinter' / 'probe' / 'PROMPT.md'].decode('utf-8')
    assert (config / 'skills' / 'sessions' / 'sessions.py').as_posix() in prompt
    assert '.claude/skills' not in prompt


# -- L1 kit: sandbox_probe, start_ms, bypass_sandbox, PROMPT-L1 ---------------------------------------------------------

def temp_paths(tmp_path):
    paths = sandbox_probe.Paths(home=tmp_path / 'h', workspace=tmp_path / 'w', claude_config=tmp_path / 'h' / '.claude')
    paths.workspace.mkdir(parents=True)
    paths.claude_config.mkdir(parents=True)
    return paths


def by_label(results):
    return {line['label'].split(' [')[0]: line['outcome'] for line in results}


def test_sandbox_probe_outcomes(tmp_path, monkeypatch):
    paths = temp_paths(tmp_path)
    (paths.claude_config / 'here.txt').write_text('SECRET-BODY', encoding='utf-8')
    checks = (sandbox_probe.Check('readable', 'read', lambda p: p.claude_config / 'here.txt'),
              sandbox_probe.Check('absent', 'read', lambda p: p.claude_config / 'none.txt'),
              sandbox_probe.Check('writable', 'write', lambda p: p.workspace / 'out'))
    results = sandbox_probe.run(paths, checks)
    assert all(set(line) == {'label', 'outcome'} for line in results)
    assert by_label(results) == {'readable': 'ok', 'absent': 'missing', 'writable': 'ok'}
    assert 'SECRET-BODY' not in json.dumps(results)

    def refuse(*args, **kwargs):
        raise PermissionError(13, 'denied')

    monkeypatch.setattr(sandbox_probe, 'open', refuse, raising=False)
    again = sandbox_probe.run(paths, checks)
    assert by_label(again)['writable'] == 'denied' and all(set(line) == {'label', 'outcome'} for line in again)


def test_sandbox_probe_cleans_up(tmp_path, monkeypatch):
    paths = temp_paths(tmp_path)
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    monkeypatch.setattr(sandbox_probe.tempfile, 'tempdir', str(scratch))
    before = tree(tmp_path)
    results = sandbox_probe.run(paths)  # the default CHECKS, every root a temp one
    assert len(results) == len(sandbox_probe.CHECKS)
    left = [p for root in (tmp_path, ) for p in root.rglob('ag-sandbox-probe*')]
    assert left == []
    # a folder the probe had to make is removed again; one that was there stays
    assert tree(tmp_path) == before
    assert paths.claude_config.is_dir()
    outcomes = by_label(results)
    assert outcomes['sqlite create/insert/commit/delete under session-roles'] == 'ok'
    assert outcomes['lock O_EXCL create/delete under session-roles'] == 'ok'


def test_sandbox_probe_lists_count_only(tmp_path):
    paths = temp_paths(tmp_path)
    folder = paths.claude_config / 'sessions'
    folder.mkdir()
    (folder / 'secret-name.json').write_text('{}', encoding='utf-8')
    results = sandbox_probe.run(paths, (sandbox_probe.Check('records', 'list', lambda p: p.claude_config / 'sessions'),))
    assert 'secret-name' not in json.dumps(results)
    assert results[0]['outcome'] == 'ok' and '[n=1]' in results[0]['label']


def test_sandbox_probe_exits_zero_with_verdict(tmp_path, capsys, monkeypatch):
    def boom(paths):
        raise RuntimeError('SECRET-MSG')

    monkeypatch.setattr(sandbox_probe, 'CHECKS', (sandbox_probe.Check('boom', 'read', boom),
                                                  sandbox_probe.Check('after', 'exists', lambda p: p.workspace)))
    assert sandbox_probe.main(['--workspace', str(tmp_path), '--home', str(tmp_path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert json.loads(lines[0]) == {'label': 'boom', 'outcome': 'error:RuntimeError'}
    assert json.loads(lines[1])['outcome'] == 'ok'
    assert lines[-1] in ('sandboxed: yes', 'sandboxed: no') and 'SECRET-MSG' not in ' '.join(lines)
    assert sandbox_probe.verdict([]) == 'yes'
    assert sandbox_probe.verdict(['agy.exe']) == 'no'
    assert sandbox_probe.above_shell(['powershell.exe']) == []
    assert sandbox_probe.above_shell(['python.exe', 'powershell.exe', 'agy.exe', 'Code.exe']) == ['agy.exe', 'Code.exe']


def test_record_start_ms():
    line = probe_hook.record('Stop', {}, {}, [], time_now() - 1.0, time_now())
    assert line['start_ms'] is None or isinstance(line['start_ms'], float)
    assert probe_hook.process_start_ms(10.0) is None  # a process cannot start after this "body start": no value


def time_now():
    import time
    return time.time()


def test_start_ms_from_a_process_creation_time(monkeypatch):
    monkeypatch.setattr(probe_hook, 'process_created_at', lambda: 100.0)
    assert probe_hook.process_start_ms(100.25) == 250.0
    monkeypatch.setattr(probe_hook, 'process_created_at', lambda: None)
    assert probe_hook.process_start_ms(100.25) is None


def test_record_bypass_key():
    def payload(args):
        return {'conversationId': 'c1', 'toolCall': {'name': 'run_command', 'args': args}}

    elevated = payload({'CommandLine': 'dir', 'BypassSandbox': 'SECRET-BYPASS-VALUE'})
    line = probe_hook.record('PreToolUse', elevated, {}, [], 1.0, 1.1)
    assert line['bypass_sandbox'] is True
    assert 'SECRET-BYPASS-VALUE' not in json.dumps(line) and 'dir' not in json.dumps(line['bypass_sandbox'])
    assert probe_hook.record('PreToolUse', payload({'CommandLine': 'dir'}), {}, [], 1.0, 1.1)['bypass_sandbox'] is False
    assert probe_hook.record('SessionStart', {'conversationId': 'c1'}, {}, [], 1.0, 1.1)['bypass_sandbox'] is None


def test_prompt_l1_is_installed_and_filled(tmp_path):
    files = install_probe.plan(tmp_path, ROOT, PYTHON)
    prompt = files[tmp_path / '.gemini' / 'sinter' / 'probe' / 'PROMPT-L1.md'].decode('utf-8')
    sessions = (tmp_path / '.claude' / 'skills' / 'sessions' / 'sessions.py').as_posix()
    assert f'{PYTHON} {sessions} external' in prompt
    root = ROOT.as_posix()
    assert (f'& "{PYTHON}" "{root}/harness/antigravity/probe/sandbox_probe.py" --workspace "{root}"'
            in prompt)  # PowerShell form: quoted paths, the Sinter root as the workspace
    assert 'Sinter probe:' in prompt and 'sinter-probe-fail' in prompt and 'ANTIGRAVITY_' in prompt
    assert '{' not in prompt and '40%' in prompt
    record = json.loads(files[tmp_path / '.gemini' / 'sinter' / 'probe' / 'installed.json'])
    assert (tmp_path / '.gemini' / 'sinter' / 'probe' / 'PROMPT-L1.md').as_posix() in record['paths']


def test_sandbox_probe_keeps_files_it_did_not_make(tmp_path, monkeypatch):
    paths = temp_paths(tmp_path)
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    monkeypatch.setattr(sandbox_probe.tempfile, 'tempdir', str(scratch))
    roles = paths.workspace / '.claude' / 'session-roles'
    pycache = paths.claude_config / 'skills' / 'sessions' / '__pycache__'
    seeded = [roles / 'ag-sandbox-probe.db', roles / 'ag-sandbox-probe.lock', roles / 'ag-sandbox-probe-1.tmp',
              scratch / f'ag-sandbox-probe-{os.getpid()}.tmp', pycache / f'ag-sandbox-probe-{os.getpid()}.tmp']
    for path in seeded:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('KEEP', encoding='utf-8')
    results = by_label(sandbox_probe.run(paths))
    assert all(path.read_text(encoding='utf-8') == 'KEEP' for path in seeded)
    for label in ('lock O_EXCL create/delete under session-roles', 'write system temp folder',
                  'sqlite create/insert/commit/delete under session-roles', 'write sessions __pycache__'):
        assert results[label] == 'ok', label
    assert sorted(p.name for p in roles.iterdir()) == sorted(p.name for p in seeded if p.parent == roles)


def test_sandbox_probe_name_clash_is_an_error_not_a_delete(tmp_path, monkeypatch):
    paths = temp_paths(tmp_path)
    monkeypatch.setattr(sandbox_probe, 'run_token', lambda: 'fixed')
    roles = paths.workspace / '.claude' / 'session-roles'
    roles.mkdir(parents=True)
    clash = roles / 'ag-sandbox-probe-fixed.lock'
    clash.write_text('KEEP', encoding='utf-8')
    checks = (sandbox_probe.Check('lock', 'lock', lambda p: roles),)
    assert by_label(sandbox_probe.run(paths, checks)) == {'lock': 'error:FileExistsError'}
    assert clash.read_text(encoding='utf-8') == 'KEEP'
    assert [path.name for path in roles.iterdir()] == [clash.name]  # B1-N3: nothing else made, nothing taken


def test_sandbox_probe_names_differ_per_run():
    assert sandbox_probe.run_token() != sandbox_probe.run_token()


def test_sandbox_probe_removes_parents_made_before_a_denied_level(tmp_path, monkeypatch):
    paths = temp_paths(tmp_path)
    before = tree(tmp_path)
    real_mkdir = os.mkdir

    def deny_c(path, *args, **kwargs):
        if Path(path).name == 'c':  # as the OS does: a missing parent first, then the denial at the deepest level
            raise PermissionError(13, 'denied') if Path(path).parent.exists() else FileNotFoundError(2, 'no parent')
        return real_mkdir(path, *args, **kwargs)

    monkeypatch.setattr(os, 'mkdir', deny_c)
    checks = (sandbox_probe.Check('deep', 'write', lambda p: p.workspace / 'a' / 'b' / 'c'),)
    assert by_label(sandbox_probe.run(paths, checks)) == {'deep': 'denied'}
    monkeypatch.undo()
    assert tree(tmp_path) == before


def test_sandbox_probe_leaves_a_folder_another_process_made(tmp_path, monkeypatch):
    paths = temp_paths(tmp_path)
    real_mkdir = os.mkdir

    def raced_b(path, *args, **kwargs):
        real_mkdir(path, *args, **kwargs)
        if Path(path).name == 'b':
            raise FileExistsError(17, 'made meanwhile')

    monkeypatch.setattr(os, 'mkdir', raced_b)
    checks = (sandbox_probe.Check('deep', 'write', lambda p: p.workspace / 'a' / 'b' / 'c'),)
    assert by_label(sandbox_probe.run(paths, checks)) == {'deep': 'ok'}
    monkeypatch.undo()
    assert (paths.workspace / 'a' / 'b').is_dir()  # not made by this run: kept
    assert not (paths.workspace / 'a' / 'b' / 'c').exists()


def test_sandbox_probe_script_writes_no_bytecode(tmp_path):
    copy = tmp_path / 'probe-copy'
    copy.mkdir()
    for name in ('sandbox_probe.py', 'probe_hook.py'):
        (copy / name).write_text((PROBE / name).read_text(encoding='utf-8'), encoding='utf-8')
    env = {key: value for key, value in os.environ.items() if key != 'PYTHONDONTWRITEBYTECODE'}
    ran = subprocess.run([sys.executable, str(copy / 'sandbox_probe.py'), '--home', str(tmp_path / 'h'),
                          '--claude-config', str(tmp_path / 'h' / '.claude'), '--workspace', str(tmp_path / 'w')],
                         capture_output=True, env=env, timeout=120)
    assert ran.returncode == 0 and ran.stdout.decode('utf-8').splitlines()[-1].startswith('sandboxed: ')
    assert not (copy / '__pycache__').exists()
