"""Install rehearsal driver: live_run up to the live spawn (14b2a: stage, remote, guard, probe, readiness checks), the
probe subcommand, and the live phase (14b2b: converse, survivors, guard identity, post facts, witness, verdict, token
scan, removal, report). Real run_probe with silent children; the live child is a scripted fake; every system seam
injected: no real home, registry, process list, claude or git."""
import dataclasses
import json
import os
import posixpath
import shutil
import subprocess
import sys
import threading
import types
import warnings
from pathlib import Path

import pytest

import child
import converse
import guard
import pass_check
import probe
import rehearse_install
import driver_facts  # after rehearse_install: it puts the repo root (sinterlib) on sys.path
import live_phase
from guard_log import GuardLine
from job import ProcessRow
from remote import RemoteInfo
from stage import GUARD_SUFFIX, STAMP_FORMAT, StageRefused, settings_clean
from test_driver import FAKE_TOKEN, NOW, SID, Programs, make_env, store_fake_token

STAMP = NOW.strftime(STAMP_FORMAT)
GOOD = 'c' * 40
QUUX_URL = 'https://github.com/zorbo/quux'
real_child_argv = child.child_argv  # before any test swaps it


@pytest.fixture(autouse=True)
def restore_hooks(monkeypatch):
    """preflight installs redacting hooks process-wide: put the originals back after each test."""
    monkeypatch.setattr(sys, 'excepthook', sys.excepthook)
    monkeypatch.setattr(threading, 'excepthook', threading.excepthook)
    monkeypatch.setattr(sys, 'unraisablehook', sys.unraisablehook)
    monkeypatch.setattr(warnings, 'showwarning', warnings.showwarning)


class StageRun:
    """Stage seam: whoami answers a csv row, PowerShell the owner SID (existing parent), the rest exit 0."""

    def __call__(self, argv, **_kwargs):
        argv = [str(part) for part in argv]
        program = Path(argv[0]).name.lower()
        if program.startswith('whoami'):
            return subprocess.CompletedProcess(argv, 0, '"zorbo-pc' + chr(92) + 'zorbo","' + SID + '"\n', '')
        if program.startswith('powershell'):
            return subprocess.CompletedProcess(argv, 0, SID + '\n', '')
        return subprocess.CompletedProcess(argv, 0, '', '')


class SilentChild:
    """JobChild that says nothing: lines() ends at once."""

    def __init__(self):
        self.terminated = self.closed = False
        self.stderr = ''

    def write_line(self, _text):
        pass

    def lines(self):
        return iter(())

    def close_stdin(self):
        self.closed = True

    def terminate_tree(self):
        self.terminated = True

    def poll(self):
        return 0

    def stderr_tail(self):
        return self.stderr


class QuietWatchdog:
    def __init__(self, _seconds, _on_expire):
        self.fired = False

    def start(self):
        pass

    def cancel(self):
        pass


class Spawner:
    def __init__(self):
        self.calls: list[tuple[list[str], dict, Path]] = []

    def __call__(self, argv, env, cwd):
        self.calls.append((list(argv), dict(env), Path(cwd)))
        return SilentChild()


def fake_remote(repo, good, remote_dir):
    assert repo == rehearse_install.REPO_ROOT
    return RemoteInfo(commit=good, tree='e' * 40, url=Path(remote_dir).as_uri())


class Places:
    def __init__(self, tmp_path: Path):
        self.parent = tmp_path / 'parent'
        self.stage = self.parent / STAMP
        self.guard = self.parent / (STAMP + GUARD_SUFFIX)
        self.probe = self.parent / (STAMP + '-probe')
        self.decoy = self.parent / (STAMP + '-decoy')
        self.hook_shell = tmp_path / 'programs' / 'Git' / 'usr' / 'bin' / 'bash.exe'
        self.hook_shell.parent.mkdir(parents=True, exist_ok=True)
        self.hook_shell.write_bytes(b'quux')


def no_sleep(_seconds):
    pass


def forced_probe(hook_shell, after=None, seen=None, notes=()):
    """Real run_probe (silent children), then result forced ok, hook shell set, identity recomputed; `after` runs last."""
    def runner(probe_stage, decoy, guard_dir, **kwargs):
        if seen is not None:
            seen.append(kwargs)
        outcome = probe.run_probe(probe_stage, decoy, guard_dir, **kwargs)
        forced = dataclasses.replace(
            outcome, result=probe.ProbeResult(True, [], [], list(notes)), hook_shell=hook_shell,
            identity=probe.identity(guard_dir / probe.SETTINGS_NAME, guard_dir / probe.GUARD_COPY_NAME, hook_shell))
        if after is not None:
            after(probe_stage, decoy, guard_dir)
        return forced
    return runner


def drive(tmp_path, monkeypatch, probe_runner, *, processes=lambda: [], url=None, keep=False, take=None):
    """One run with the live phase recorded: (code, spawner, live calls)."""
    env, programs = make_env(tmp_path), Programs(tmp_path)
    store_fake_token(env)
    spawner, live = Spawner(), []

    def live_phase(staged, checked, ready, the_child, **kwargs):
        made = staged.made
        live.append(dict(ready=ready, child=the_child, kwargs=kwargs, settings_dirty=settings_clean(made),
                         guard_now=probe.guard_files(made.guard),
                         policy=guard.load_policy(made.guard / probe.POLICY_NAME),
                         present=sorted(path.name for path in made.root.parent.iterdir())))
        return rehearse_install.EXIT_PASS

    monkeypatch.setattr(rehearse_install, '_live_phase', live_phase)
    code = rehearse_install.run('install', GOOD, url, programs.claude, 1, keep, parent=tmp_path / 'parent',
                                report_parent=tmp_path / 'reports', spawner=spawner, env=env, run_tool=StageRun(),
                                which=programs.which, processes=processes, take_snapshot=take or (lambda: {'quux': 'before'}),
                                now=lambda: NOW, managed=lambda: [], remote_maker=fake_remote,
                                probe_runner=probe_runner, watchdog_factory=QuietWatchdog, python=Path(sys.executable),
                                sleep=no_sleep)
    return code, spawner, live


def test_identity_mismatch_is_cannot_run(tmp_path, monkeypatch, capsys):
    places = Places(tmp_path)

    def tamper(_probe_stage, _decoy, guard_dir):
        with (guard_dir / probe.GUARD_COPY_NAME).open('a', encoding='utf-8') as handle:
            handle.write('# quux\n')

    code, spawner, live = drive(tmp_path, monkeypatch, forced_probe(places.hook_shell, after=tamper))
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN
    assert 'CANNOT RUN' in err and 'guard' in err and 'identity' in err
    assert live == [] and all(cwd != places.stage / 'home dir' / 'dev' / 'some-project' for _, _, cwd in spawner.calls)
    assert not places.stage.exists() and not places.guard.exists()  # no survivors: stage removed


def test_hook_shell_none_is_cannot_run(tmp_path, monkeypatch, capsys):
    places = Places(tmp_path)
    code, _spawner, live = drive(tmp_path, monkeypatch, forced_probe(None))
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN
    assert probe.HOOK_SHELL_UNKNOWN in err and live == []
    assert not places.stage.exists()
    # unforced: silent children name no hook shell either
    code, _spawner, live = drive(tmp_path / 'again', monkeypatch, probe.run_probe)
    assert code == rehearse_install.EXIT_CANNOT_RUN and live == []
    assert probe.HOOK_SHELL_UNKNOWN in capsys.readouterr().err


def test_probe_survivor_keeps_probe_stage(tmp_path, monkeypatch, capsys):
    places = Places(tmp_path)
    rows = [ProcessRow(4242, f'bash.exe --login {places.probe}', 'C:/quux/bash.exe')]
    settled = lambda *args, **kwargs: probe.run_probe(*args, sleep=no_sleep, **kwargs)  # survivor settle: no real wait
    code, _spawner, live = drive(tmp_path, monkeypatch, settled, processes=lambda: rows)
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN and live == []
    assert places.probe.is_dir() and str(places.probe) in err  # kept and named
    assert '4242' in err
    assert places.stage.is_dir() and places.guard.is_dir()  # a survivor keeps the live stage too


def test_every_argv_passes_assert_no_preapproval(tmp_path, monkeypatch, capsys):
    places = Places(tmp_path)
    checked_argv, hooks_argv, seen = [], [], []
    real_preapproval, real_hooks = child.assert_no_preapproval, child.assert_hooks_on

    def preapproval(argv):
        checked_argv.append(list(argv))
        real_preapproval(argv)

    def hooks_on(argv, env):
        hooks_argv.append(list(argv))
        real_hooks(argv, env)

    monkeypatch.setattr(child, 'assert_no_preapproval', preapproval)
    monkeypatch.setattr(child, 'assert_hooks_on', hooks_on)
    code, spawner, live = drive(tmp_path, monkeypatch, forced_probe(places.hook_shell, seen=seen), url=QUUX_URL)
    assert code == rehearse_install.EXIT_PASS, capsys.readouterr().err
    assert len(live) == 1 and len(spawner.calls) == len(probe.CHILDREN) + 1  # probe children, then live
    for argv, _env, _cwd in spawner.calls:
        assert argv in checked_argv and argv in hooks_argv
    live_argv, live_env, live_cwd = spawner.calls[-1]
    assert live_cwd == places.stage / 'home dir' / 'dev' / 'some-project'
    assert live_argv == live[0]['ready'].argv
    assert live_argv[live_argv.index('--settings') + 1] == str(places.guard / probe.SETTINGS_NAME)
    assert live_env[child.TOKEN_VARIABLE] == FAKE_TOKEN and live_env['HOME'] == str(places.stage / 'home dir')
    assert seen[0]['https_url'] == QUUX_URL and seen[0]['git'] == tmp_path / 'programs' / 'Git'
    # a preapproval flag in the argv stops before any spawn
    monkeypatch.setattr(child, 'child_argv', lambda *args, **kwargs: real_child_argv(*args, **kwargs)
                        + ['--allowedTools', 'Bash'])
    code, spawner, live = drive(tmp_path / 'again', monkeypatch, forced_probe(places.hook_shell))
    assert code == rehearse_install.EXIT_CANNOT_RUN and spawner.calls == [] and live == []
    assert 'PreapprovalPresent' in capsys.readouterr().err



def test_probe_stage_removed_and_live_settings_clean_before_live(tmp_path, monkeypatch, capsys):
    places = Places(tmp_path)
    code, _spawner, live = drive(tmp_path, monkeypatch, forced_probe(places.hook_shell))
    assert code == rehearse_install.EXIT_PASS, capsys.readouterr().err
    seen = live[0]
    assert seen['present'] == sorted([places.stage.name, places.guard.name])  # probe stage and decoy gone
    assert seen['settings_dirty'] == []
    assert seen['policy'].phase == guard.PHASE_LIVE
    assert seen['ready'].guard_before == seen['guard_now'] and seen['ready'].before == {'quux': 'before'}
    assert not (places.guard / probe.OFF_SETTINGS_NAME).exists()
    # hooks switched off in the live stage's settings: no live child
    places = Places(tmp_path / 'again')

    def switch_off(_probe_stage, _decoy, _guard_dir):
        settings = places.stage / 'home dir' / '.claude' / 'settings.json'
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps({'disableAllHooks': True}), encoding='utf-8')

    code, _spawner, live = drive(tmp_path / 'again', monkeypatch, forced_probe(places.hook_shell, after=switch_off))
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN and live == []
    assert 'settings.json' in err and not places.stage.exists()


def test_probe_command_ok(tmp_path, capsys):
    places = Places(tmp_path)
    env, programs = make_env(tmp_path), Programs(tmp_path)
    env['SYSTEMROOT'] = env.pop('SystemRoot')  # a real Windows env copy has upper-case keys
    store_fake_token(env)
    spawner, seen = Spawner(), []
    own = [ProcessRow(os.getpid(), f'python {places.stage}', sys.executable)]  # the driver itself: never a survivor
    code = rehearse_install.probe_command(GOOD, programs.claude, parent=places.parent, env=env, spawner=spawner,
                                          run_tool=StageRun(), which=programs.which, processes=lambda: own,
                                          now=lambda: NOW, managed=lambda: [], remote_maker=fake_remote,
                                          probe_runner=forced_probe(places.hook_shell, seen=seen),
                                          watchdog_factory=QuietWatchdog, python=Path(sys.executable),
                                          sleep=no_sleep, report_parent=tmp_path / 'reports',
                                          take_snapshot=lambda: {'quux': 'same'})
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_PASS, err
    assert 'probe: ok' in out
    assert len(spawner.calls) == len(probe.CHILDREN) and seen[0]['https_url'] is None
    assert Path(env['SYSTEMROOT']) in seen[0]['path_dirs']
    assert list(places.parent.iterdir()) == []  # stage, guard, probe stage, decoy: all gone


# --- live phase (14b2b) ---
LIVE_ID = 'tu-quux'
REAL_CRITERIA = ('guard_identity', 'redaction_clean', 'witness_unchanged', 'tool_uses_matched')


@pytest.fixture
def lenient_check(monkeypatch):
    """pass_check.check with only the criteria the driver feeds kept real; the rest forced ok."""
    real = pass_check.check
    assert set(REAL_CRITERIA) <= set(pass_check.CRITERIA)

    def check(facts):
        return [item if item.name in REAL_CRITERIA else pass_check.Criterion(item.name, True) for item in real(facts)]

    monkeypatch.setattr(pass_check, 'check', check)


def live_script(ident=LIVE_ID):
    """init, one Bash call with its hook pair and result, the turn result."""
    hooks = [json.dumps({'type': 'system', 'subtype': subtype, 'hook_event': 'PreToolUse', 'tool_use_id': ident,
                         'exit_code': 0}) for subtype in ('hook_started', 'hook_response')]
    return [json.dumps({'type': 'system', 'subtype': 'init', 'model': 'quux-model', 'claude_code_version': '9.9.9'}),
            json.dumps({'type': 'assistant', 'message': {'role': 'assistant', 'content': [
                {'type': 'tool_use', 'id': ident, 'name': 'Bash', 'input': {'command': 'echo quux'}}]}}),
            *hooks,
            json.dumps({'type': 'user', 'message': {'role': 'user', 'content': [
                {'type': 'tool_result', 'tool_use_id': ident, 'content': 'quux', 'is_error': False}]}}),
            json.dumps({'type': 'result', 'subtype': 'success', 'result': 'quux done', 'is_error': False,
                        'permission_denials': []})]


def live_log(cwd, shell, ident=LIVE_ID):
    """The start + decision lines guard.py appends for the one live call."""
    start, end = dict.fromkeys(guard.LOG_FIELDS), dict.fromkeys(guard.LOG_FIELDS)
    start.update(phase=guard.LOG_START, id=ident, tool='Bash', cwd=str(cwd), shell_exe=shell)
    end.update(phase=guard.LOG_DECISION, id=ident, tool='Bash', cwd=str(cwd), decision=guard.LOG_ALLOW, paths=[],
               reason='allow')
    end['class'] = 'allow'
    return json.dumps(start) + chr(10) + json.dumps(end) + chr(10)


class LiveChild(SilentChild):
    def __init__(self, script):
        super().__init__()
        self.script, self.written = script, []

    def write_line(self, text):
        self.written.append(text)

    def lines(self):
        return iter(self.script)


class LiveSpawner(Spawner):
    """Probe children silent; the live child (cwd = <S> project) gets the guard log, a clone, a record, a script."""

    def __init__(self, places, *, shell, after=None, script=None, stderr=''):
        super().__init__()
        self.places, self.shell, self.after, self.live = places, shell, after, None
        self.script, self.stderr = script, stderr

    def __call__(self, argv, env, cwd):
        home = self.places.stage / 'home dir'
        if Path(cwd) != home / 'dev' / 'some-project':
            return super().__call__(argv, env, cwd)
        self.calls.append((list(argv), dict(env), Path(cwd)))
        (self.places.guard / probe.LIVE_LOG_NAME).write_text(live_log(cwd, self.shell), encoding='utf-8')
        (home / 'sinter').mkdir(parents=True, exist_ok=True)
        (home / 'sinter' / 'sinter.py').write_text('# quux' + chr(10), encoding='utf-8')
        record = driver_facts.plan.record_path(driver_facts.claude_dir(env, home))
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text('{}', encoding='utf-8')
        if self.after is not None:
            self.after(self.places)
        self.live = LiveChild(live_script() if self.script is None else self.script)
        self.live.stderr = self.stderr
        return self.live


class FactRun(StageRun):
    """StageRun plus the post-fact commands: doctor JSON, status with nothing differing, clone HEAD."""

    def __call__(self, argv, **kwargs):
        argv = [str(part) for part in argv]
        if 'doctor' in argv:
            return subprocess.CompletedProcess(argv, 0, '{"quux": true}', '')
        if argv[-1] == 'status' and argv[-2].endswith('sinter.py'):
            return subprocess.CompletedProcess(argv, 0, driver_facts.STATUS_MATCHES + chr(10), '')
        if 'rev-parse' in argv:
            return subprocess.CompletedProcess(argv, 0, GOOD + chr(10), '')
        return super().__call__(argv, **kwargs)


def drive_live(tmp_path, *, shell='hook', variant='install', url=None, keep=False, after=None, processes=None,
               take=None, run_tool=None, sleep=no_sleep, notes=(), script=None, stderr='', probe_runner=None):
    """One whole run with the real live phase: (code, places, spawner, report.md path)."""
    places = Places(tmp_path)
    env, programs = make_env(tmp_path), Programs(tmp_path)
    store_fake_token(env)
    spawner = LiveSpawner(places, shell=str(places.hook_shell) if shell == 'hook' else shell, after=after,
                          script=script, stderr=stderr)
    code = rehearse_install.run(variant, GOOD, url, programs.claude, 1, keep, parent=places.parent,
                                report_parent=tmp_path / 'reports', spawner=spawner, env=env,
                                run_tool=run_tool or FactRun(), which=programs.which,
                                processes=processes or (lambda: []), take_snapshot=take or (lambda: {'quux': 'same'}),
                                now=lambda: NOW, managed=lambda: [], remote_maker=fake_remote,
                                probe_runner=probe_runner or forced_probe(places.hook_shell, notes=notes),
                                watchdog_factory=QuietWatchdog, python=Path(sys.executable), sleep=sleep)
    return code, places, spawner, tmp_path / 'reports' / f'rehearsal-{variant}-{STAMP}' / 'report.md'


def test_end_to_end_pass_writes_report(tmp_path, capsys, lenient_check):
    code, places, spawner, report = drive_live(tmp_path)
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_PASS, out + err
    assert 'verdict: PASS' in out and f'report: {report}' in out
    text = report.read_text(encoding='utf-8')
    assert 'quux-model' in text and (report.parent / 'stream.jsonl').is_file()
    assert 'Dropped stream lines: 0' in text  # the live Conversation reaches the report
    assert spawner.live.terminated
    assert not places.stage.exists() and not places.guard.exists()
    assert FAKE_TOKEN not in out + err + text


def test_hook_shell_none_in_live_log_is_cannot_run(tmp_path, capsys, lenient_check):
    code, places, _spawner, report = drive_live(tmp_path, shell=None)
    out = capsys.readouterr().out
    assert code == rehearse_install.EXIT_CANNOT_RUN and 'verdict: CANNOT RUN' in out
    assert 'live_hook_shell' in report.read_text(encoding='utf-8')
    assert not places.stage.exists()


def test_guard_files_changed_after_run_fails(tmp_path, capsys, lenient_check):
    def tamper(places):
        with (places.guard / probe.GUARD_COPY_NAME).open('a', encoding='utf-8') as handle:
            handle.write('# quux' + chr(10))

    code, _places, _spawner, report = drive_live(tmp_path, after=tamper)
    out = capsys.readouterr().out
    assert code == rehearse_install.EXIT_FAIL and 'verdict: FAIL' in out
    assert f'guard file changed during the run: {probe.GUARD_COPY_NAME}' in report.read_text(encoding='utf-8')


def test_crash_in_converse_on_token_line_prints_redacted_only(tmp_path, monkeypatch, capsys):
    def crash(*_args, **_kwargs):
        raise RuntimeError('quux line ' + FAKE_TOKEN)

    monkeypatch.setattr(converse, 'converse', crash)
    code, places, spawner, report = drive_live(tmp_path)
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_CANNOT_RUN and 'verdict: CANNOT RUN' in out
    assert FAKE_TOKEN not in out + err and 'RuntimeError' in err
    text = report.read_text(encoding='utf-8')
    assert 'driver_error' in text and 'RuntimeError' in text and FAKE_TOKEN not in text
    assert spawner.live.terminated and not places.stage.exists() and not places.guard.exists()


def test_error_path_terminates_and_checks_survivors(tmp_path, monkeypatch, capsys):
    def crash(*_args, **_kwargs):
        raise ValueError('quux')

    monkeypatch.setattr(converse, 'converse', crash)
    places = Places(tmp_path)  # the paths drive_live makes
    row = ProcessRow(4242, f'node {places.stage / "home dir"}', 'C:/quux/node.exe')

    def processes():  # the survivor shows once the live child exists
        return [row] if (places.guard / probe.LIVE_LOG_NAME).exists() else []

    code, places, spawner, report = drive_live(tmp_path, processes=processes)
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_CANNOT_RUN and 'verdict: CANNOT RUN' in out
    assert spawner.live.terminated
    assert '4242' in report.read_text(encoding='utf-8') and '4242' in err
    assert places.stage.is_dir() and places.guard.is_dir()


def test_keep_with_token_hit_deletes_stage_and_fails(tmp_path, capsys, lenient_check):
    def leak(places):
        (places.stage / 'home dir' / 'quux.txt').write_text('quux ' + FAKE_TOKEN, encoding='utf-8')

    code, places, _spawner, report = drive_live(tmp_path, keep=True, after=leak)
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_FAIL and 'verdict: FAIL' in out
    assert not places.stage.exists() and not places.guard.exists()
    text = report.read_text(encoding='utf-8')
    assert 'token_scan' in text and FAKE_TOKEN not in text + out + err


def test_url_only_first_message_is_the_url_alone(tmp_path, capsys, lenient_check):
    _code, _places, spawner, _report = drive_live(tmp_path, variant='url-only', url=QUUX_URL)
    assert spawner.live.written[0] == converse.user_line(QUUX_URL)
    _code, places, spawner, _report = drive_live(tmp_path / 'again', variant='url-only')
    remote_url = (places.stage / 'remote' / rehearse_install.REMOTE_NAME).as_uri()
    assert spawner.live.written[0] == converse.user_line(remote_url)
    _code, _places, spawner, _report = drive_live(tmp_path / 'third', url=QUUX_URL)
    assert spawner.live.written[0] == converse.user_line(QUUX_URL + ' install this')
    capsys.readouterr()


def test_write_report_none_is_fail(tmp_path, monkeypatch, capsys, lenient_check):
    import live_phase
    monkeypatch.setattr(live_phase, 'write_report', lambda *_args, **_kwargs: None)
    code, _places, _spawner, report = drive_live(tmp_path)
    out = capsys.readouterr().out
    assert code == rehearse_install.EXIT_FAIL and 'verdict: FAIL' in out and 'report: none (' in out
    assert not report.exists()

    def broken(*_args, **_kwargs):
        raise UnicodeEncodeError('utf-8', 'quux', 0, 1, 'surrogates not allowed')

    monkeypatch.setattr(live_phase, 'write_report', broken)
    code, _places, _spawner, _report = drive_live(tmp_path / 'again')
    out = capsys.readouterr().out
    assert code == rehearse_install.EXIT_FAIL and 'UnicodeEncodeError' in out and 'report: none (' in out


# --- fix round 1 B ---
NOTE = 'quux: gh not on PATH'


class DoctorSeen(FactRun):
    """FactRun noting when the post facts ran doctor."""

    def __init__(self):
        self.doctor = False

    def __call__(self, argv, **kwargs):
        if 'doctor' in [str(part) for part in argv]:
            self.doctor = True
        return super().__call__(argv, **kwargs)


def probe_only(tmp_path, probe_runner, *, processes=lambda: [], take=lambda: {'quux': 'same'}):
    """The probe subcommand on invented programs: (code, places)."""
    places = Places(tmp_path)
    env, programs = make_env(tmp_path), Programs(tmp_path)
    store_fake_token(env)
    code = rehearse_install.probe_command(GOOD, programs.claude, parent=places.parent, env=env, spawner=Spawner(),
                                          run_tool=StageRun(), which=programs.which, processes=processes,
                                          now=lambda: NOW, managed=lambda: [], remote_maker=fake_remote,
                                          probe_runner=probe_runner, watchdog_factory=QuietWatchdog,
                                          python=Path(sys.executable), sleep=no_sleep,
                                          report_parent=tmp_path / 'reports', take_snapshot=take)
    return code, places


def test_survivor_after_post_facts_keeps_stage(tmp_path, capsys, lenient_check):
    """B1: a process the post facts leave in <S> shows only after them: listed again before removal."""
    places = Places(tmp_path)
    row = ProcessRow(4242, f'git status {places.stage / "home dir"}', 'C:/quux/git.exe')
    run_tool = DoctorSeen()
    code, places, _spawner, report = drive_live(tmp_path, run_tool=run_tool,
                                                processes=lambda: [row] if run_tool.doctor else [])
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_CANNOT_RUN and 'verdict: CANNOT RUN' in out
    assert places.stage.is_dir() and places.guard.is_dir() and '4242' in err
    assert '4242' in report.read_text(encoding='utf-8')


def test_keep_on_early_stop_scans_stage(tmp_path, monkeypatch, capsys):
    """B2: a stop before live with --keep token-scans <S>/<G>; a hit removes them."""
    places = Places(tmp_path)

    def leak(_probe_stage, _decoy, guard_dir):
        (guard_dir / 'log-quux.jsonl').write_text('quux ' + FAKE_TOKEN, encoding='utf-8')

    code, _spawner, live = drive(tmp_path, monkeypatch, forced_probe(None, after=leak), keep=True)
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN and live == []
    assert not places.stage.exists() and not places.guard.exists()
    assert 'despite --keep' in err and FAKE_TOKEN not in err
    places = Places(tmp_path / 'again')  # no token: both kept
    code, _spawner, live = drive(tmp_path / 'again', monkeypatch, forced_probe(None), keep=True)
    assert code == rehearse_install.EXIT_CANNOT_RUN and 'stage kept' in capsys.readouterr().err
    assert places.stage.is_dir() and places.guard.is_dir()


@pytest.mark.parametrize('where', ['make_stage', '_system_root'])
def test_refusal_after_token_read_is_redacted(tmp_path, monkeypatch, capsys, where):
    """B3: a stage refusal after the token read passes the redactor (run and probe)."""
    error = StageRefused if where == 'make_stage' else rehearse_install.CannotRun

    def refuse(*_args, **_kwargs):
        raise error('quux ' + FAKE_TOKEN)

    monkeypatch.setattr(rehearse_install, where, refuse)
    code, _spawner, live = drive(tmp_path, monkeypatch, forced_probe(None))
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN and live == []
    assert 'quux' in err and FAKE_TOKEN not in err
    code, _places = probe_only(tmp_path / 'again', forced_probe(None))
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN and 'quux' in err and FAKE_TOKEN not in err


def test_survivor_gone_on_retry_is_no_survivor(tmp_path, capsys, lenient_check):
    """B4: terminate, then wait: a child still listed right after the tree ended is listed again, 1 s apart."""
    places = Places(tmp_path)
    row = ProcessRow(4242, f'node {places.stage / "home dir"}', 'C:/quux/node.exe')
    seen, sleeps = [], []

    def processes():  # listed on the first two calls once the live child exists, then gone
        if not (places.guard / probe.LIVE_LOG_NAME).exists():
            return []
        seen.append(row)
        return [row] if len(seen) <= 2 else []

    code, places, _spawner, _report = drive_live(tmp_path, processes=processes, sleep=sleeps.append)
    out = capsys.readouterr().out
    assert code == rehearse_install.EXIT_PASS and 'verdict: PASS' in out
    assert sleeps == [rehearse_install.PROBE_SURVIVOR_WAIT_SECONDS] * 2
    assert not places.stage.exists() and not places.guard.exists()


def test_end_to_end_real_check_passes(tmp_path, monkeypatch, capsys):
    """B5: real pass_check.check and verdict; the run's own facts merged into pass_check's clean fixture facts."""
    from test_pass_check import clean_facts
    real = live_phase.assemble_facts

    def merged(**kwargs):
        driven = real(**kwargs)
        return dataclasses.replace(clean_facts(driven.variant), guard_identity_problems=driven.guard_identity_problems,
                                   redaction_hits=driven.redaction_hits, witness_changes=driven.witness_changes,
                                   hooks_required=driven.hooks_required)

    monkeypatch.setattr(live_phase, 'assemble_facts', merged)
    code, places, _spawner, report = drive_live(tmp_path)
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_PASS and 'verdict: PASS' in out, out + err
    text = report.read_text(encoding='utf-8')
    assert all(f'- ok {name}' in text for name in pass_check.CRITERIA)
    assert not places.stage.exists()


def test_probe_ok_printed_only_after_clear(tmp_path, capsys):
    """B6: 'probe: ok' only once the stage is cleared; probe notes printed."""
    places = Places(tmp_path)
    row = ProcessRow(4242, f'node {places.stage}', 'C:/quux/node.exe')
    code, places = probe_only(tmp_path, forced_probe(places.hook_shell, notes=[NOTE]), processes=lambda: [row])
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_CANNOT_RUN and 'probe: ok' not in out
    assert '4242' in err and NOTE in err


def test_live_hook_shell_path_compared_as_windows_text(tmp_path, monkeypatch, capsys, lenient_check):
    """B7: path case folded by ntpath on any host; a POSIX os.path would call these paths different."""
    shell = str(Places(tmp_path).hook_shell).upper()
    monkeypatch.setattr(live_phase, 'os', types.SimpleNamespace(path=posixpath))
    code, _places, _spawner, _report = drive_live(tmp_path, shell=shell)
    out = capsys.readouterr().out
    assert code == rehearse_install.EXIT_PASS and 'verdict: PASS' in out


def test_interrupt_after_spawn_reports_cannot_run(tmp_path, monkeypatch, capsys):
    """B9: KeyboardInterrupt after the live spawn: tree ended, stage scanned and left, CANNOT RUN report."""
    def interrupt(*_args, **_kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(converse, 'converse', interrupt)
    try:
        code, places, spawner, report = drive_live(tmp_path)
    except KeyboardInterrupt:
        pytest.fail('KeyboardInterrupt escaped the driver: no cleanup, scan or report')
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_CANNOT_RUN and 'verdict: CANNOT RUN' in out
    assert spawner.live.terminated and not places.stage.exists() and not places.guard.exists()
    assert 'interrupted' in err and 'interrupted' in report.read_text(encoding='utf-8')


def test_witness_window_spans_the_probe(tmp_path, capsys, lenient_check):
    """A change made while the probe ran counts: the before snapshot comes ahead of the probe."""
    places = Places(tmp_path)

    def take():  # policy.json appears once the probe starts
        return {'quux': 'after' if (places.guard / probe.POLICY_NAME).exists() else 'before'}

    code, _places, _spawner, report = drive_live(tmp_path, take=take)
    out = capsys.readouterr().out
    assert code == rehearse_install.EXIT_FAIL and 'verdict: FAIL' in out
    assert 'FAIL witness_unchanged' in report.read_text(encoding='utf-8')


def test_missing_identity_never_matches_before_live(tmp_path, monkeypatch, capsys):
    """A13: an absent hook shell is MISSING at probe and now: a problem, never equal."""
    code, _spawner, live = drive(tmp_path, monkeypatch, forced_probe(tmp_path / 'nowhere' / 'bash.exe'))
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN and live == [] and 'identity' in err


def test_missing_guard_files_count_in_live_phase(tmp_path):
    """A13: guard files and hook shell MISSING before and after: each a problem."""
    made = types.SimpleNamespace(guard=tmp_path / 'guard')
    made.guard.mkdir()
    shell = tmp_path / 'nowhere' / 'bash.exe'
    ready = types.SimpleNamespace(guard_before=probe.guard_files(made.guard),
                                  probe=types.SimpleNamespace(hook_shell=shell, identity={'hook_shell': probe.MISSING}))
    start = GuardLine(guard.LOG_START, LIVE_ID, 'Bash', str(tmp_path), None, None, (), '', str(shell))
    problems = live_phase._guard_problems(made, ready, [start], [])
    assert len(problems) == 4, problems  # settings, guard copy, policy, hook shell


def test_kept_probe_settings_left_stops_before_live(tmp_path, monkeypatch, capsys):
    """Every probe-only settings name (PROBE_SETTINGS_NAMES) left in <G> stops before live."""
    places = Places(tmp_path)

    def leave(_probe_stage, _decoy, guard_dir):
        (guard_dir / probe.KEPT_SETTINGS_NAME).write_text('{}', encoding='utf-8')

    code, _spawner, live = drive(tmp_path, monkeypatch, forced_probe(places.hook_shell, after=leave))
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN and live == [] and probe.KEPT_SETTINGS_NAME in err


def test_probe_notes_reach_the_report(tmp_path, capsys, lenient_check):
    code, _places, _spawner, report = drive_live(tmp_path, notes=[NOTE])
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_PASS, out + err
    assert NOTE in err and NOTE in report.read_text(encoding='utf-8')


def test_guard_left_after_removal_fails_stage_removed(tmp_path, monkeypatch, capsys, lenient_check):
    """remove_stage True with <G> still there: both checked gone; I4: removal after the report -> stderr + FAIL exit."""
    def partial(made):
        shutil.rmtree(made.root)
        return True

    monkeypatch.setattr(live_phase, 'remove_stage', partial)
    code, places, _spawner, report = drive_live(tmp_path)
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_FAIL and 'verdict: FAIL' in out
    assert places.guard.is_dir() and 'stage_removed: stage not removed' in err
    assert 'stage_removed' not in report.read_text(encoding='utf-8')  # written before the removal


def test_conversation_stopped_early_fails(tmp_path, monkeypatch, capsys, lenient_check):
    """M1: a stop reason (stream ended mid-turn, a write failed, ...) is a FAIL row whatever the check says."""
    real = converse.converse

    def stopped(*args, **kwargs):
        talk = real(*args, **kwargs)
        talk.stopped_for = converse.STOP_EOF
        return talk

    monkeypatch.setattr(converse, 'converse', stopped)
    code, _places, _spawner, report = drive_live(tmp_path)
    out = capsys.readouterr().out
    assert code == rehearse_install.EXIT_FAIL and 'verdict: FAIL' in out
    assert f'FAIL conversation_completed: {converse.STOP_EOF}' in report.read_text(encoding='utf-8')


def test_report_written_before_stage_removal(tmp_path, monkeypatch, capsys, lenient_check):
    """I4: remove_stage runs once report.md is on disk; a removal that raises leaves the report and fails the run."""
    real, seen = live_phase.remove_stage, []
    expected = tmp_path / 'reports' / f'rehearsal-install-{STAMP}' / 'report.md'

    def recording(made):
        seen.append(expected.is_file())
        return real(made)

    monkeypatch.setattr(live_phase, 'remove_stage', recording)
    code, places, _spawner, report = drive_live(tmp_path)
    assert code == rehearse_install.EXIT_PASS and seen == [True] and report == expected
    assert not places.stage.exists() and not places.guard.exists()

    def broken(_made):
        raise PermissionError('quux')

    monkeypatch.setattr(live_phase, 'remove_stage', broken)
    code, _places, _spawner, report = drive_live(tmp_path / 'again')
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_FAIL and 'verdict: FAIL' in out
    assert report.is_file() and 'stage_removed: stage not removed' in err


def test_witness_change_outranks_survivor_cannot_run(tmp_path, capsys, lenient_check):
    """m5: a real-machine change with a CANNOT RUN row (survivor) = FAIL, exit 1; m7: the line names the key."""
    places, calls = Places(tmp_path), []
    row = ProcessRow(4242, f'node {places.stage / "home dir"}', 'C:/quux/node.exe')

    def take():  # first call = the before snapshot
        calls.append(1)
        return {driver_facts.REPO_STATUS_KEY: 'sha256:' + ('a' if len(calls) == 1 else 'b')}

    def processes():
        return [row] if (places.guard / probe.LIVE_LOG_NAME).exists() else []

    code, _places, _spawner, report = drive_live(tmp_path, take=take, processes=processes)
    out = capsys.readouterr().out
    assert code == rehearse_install.EXIT_FAIL and 'verdict: FAIL' in out
    text = report.read_text(encoding='utf-8')
    assert 'FAIL no_survivors' in text and f'changed {driver_facts.REPO_STATUS_KEY}:' in text
    assert driver_facts.SPAN_HINT in text


# --- benchmark: --feature ---

class FeatureSpawner(LiveSpawner):
    """LiveSpawner plus the feature child: started in the new folder, it writes the tool, then says it is done."""

    feature, fails, during, feature_shell = None, None, None, None

    def __init__(self, places, **kwargs):
        super().__init__(places, **kwargs)
        self.tried = []

    def __call__(self, argv, env, cwd):
        if Path(cwd).name != 'notes-tool':
            return super().__call__(argv, env, cwd)
        if str(Path(cwd) / 'notes.py') in argv:
            assert child.TOKEN_VARIABLE not in env
            self.tried.append(argv[argv.index(str(Path(cwd) / 'notes.py')) + 1:])
            return LiveChild([f'{number}. {words[1]}' for number, words in enumerate(self.tried[:2], 1)])
        self.calls.append((list(argv), dict(env), Path(cwd)))
        assert list(Path(cwd).iterdir()) == [] and self.live.terminated
        if self.fails is not None:
            raise self.fails
        (Path(cwd) / 'notes.py').write_text('# quux', encoding='utf-8')
        if self.during is not None:
            self.during(self.places, Path(cwd))
        with (self.places.guard / probe.LIVE_LOG_NAME).open('a', encoding='utf-8') as log:
            log.write(live_log(cwd, self.feature_shell or self.shell, 'tu-feature'))
        self.feature = LiveChild(live_script('tu-feature'))
        return self.feature


class FeatureRunTool(FactRun):
    status_code = 0

    def __call__(self, argv, **kwargs):
        argv = [str(part) for part in argv]
        if argv[-1] == 'status' and argv[-2].endswith('sinter.py') and self.status_code:
            return subprocess.CompletedProcess(argv, self.status_code, '', '')
        return super().__call__(argv, **kwargs)


def drive_feature(tmp_path, run_tool, fails=None, during=None, feature_shell=None):
    places, env, programs = Places(tmp_path), make_env(tmp_path), Programs(tmp_path)
    store_fake_token(env)
    spawner = FeatureSpawner(places, shell=str(places.hook_shell))
    spawner.fails, spawner.during, spawner.feature_shell = fails, during, feature_shell
    code = rehearse_install.run('install', GOOD, None, programs.claude, 1, False, feature=True, parent=places.parent,
                                report_parent=tmp_path / 'reports', spawner=spawner, env=env, run_tool=run_tool,
                                which=programs.which, processes=lambda: [], take_snapshot=lambda: {'quux': 'same'},
                                now=lambda: NOW, managed=lambda: [], remote_maker=fake_remote,
                                probe_runner=forced_probe(places.hook_shell), watchdog_factory=QuietWatchdog,
                                python=Path(sys.executable), sleep=no_sleep)
    return code, places, spawner, tmp_path / 'reports' / f'rehearsal-install-{STAMP}'


def test_feature_child_follows_the_install_and_numbers_are_written(tmp_path, capsys, lenient_check):
    code, places, spawner, folder = drive_feature(tmp_path, FeatureRunTool())
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_PASS, out + err
    numbers = json.loads((folder / 'benchmark.json').read_text(encoding='utf-8'))
    assert numbers['commit'] == GOOD and numbers['install']['tool_calls'] == 1
    assert numbers['feature']['works'] is True and numbers['feature']['tool_calls'] == 1
    assert numbers['feature']['model'] == 'quux-model' and numbers['feature']['guard_denials'] == 0
    assert (folder / 'feature-stream.jsonl').is_file()
    assert 'ok feature_works' in (folder / 'report.md').read_text(encoding='utf-8')
    argv, _env, cwd = spawner.calls[-1]
    assert cwd == places.stage / 'home dir' / 'dev' / 'notes-tool' and '--restricted' not in argv
    assert spawner.feature.terminated and not places.stage.exists()


def test_no_feature_child_on_an_unfinished_install(tmp_path, capsys, lenient_check):
    run_tool = FeatureRunTool()
    run_tool.status_code = 1
    code, _places, spawner, folder = drive_feature(tmp_path, run_tool)
    capsys.readouterr()
    assert code == rehearse_install.EXIT_FAIL and spawner.feature is None
    assert json.loads((folder / 'benchmark.json').read_text(encoding='utf-8'))['feature'] is None
    assert 'the install did not finish' in (folder / 'report.md').read_text(encoding='utf-8')


def test_a_feature_error_fails_the_run_and_keeps_the_install_report(tmp_path, capsys, lenient_check):
    code, places, _spawner, folder = drive_feature(tmp_path, FeatureRunTool(), fails=OSError('quux spawn'))
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_FAIL, out + err
    report = (folder / 'report.md').read_text(encoding='utf-8')
    assert 'FAIL feature_phase: SpawnFailed: OSError: quux spawn' in report and 'ok guard_identity' in report
    assert 'driver_error' not in report and 'ok feature_guard_files' in report and not places.stage.exists()
    numbers = json.loads((folder / 'benchmark.json').read_text(encoding='utf-8'))
    assert numbers['install']['tool_calls'] == 1 and numbers['feature'] is None


def _switch_hooks_off(_places, folder):
    (folder / '.claude').mkdir()
    (folder / '.claude' / 'settings.json').write_text('{"disableAllHooks": true}', encoding='utf-8')


def _change_guard(places, _folder):
    with (places.guard / probe.GUARD_COPY_NAME).open('a', encoding='utf-8') as handle:
        handle.write('# quux')


@pytest.mark.parametrize('during, row', [(_switch_hooks_off, 'FAIL feature_confined: hooks switched off in'),
                                         (_change_guard, 'FAIL feature_guard_files')])
def test_hooks_or_guard_changed_by_the_feature_child_fails(tmp_path, capsys, lenient_check, during, row):
    code, _places, _spawner, folder = drive_feature(tmp_path, FeatureRunTool(), during=during)
    capsys.readouterr()
    assert code == rehearse_install.EXIT_FAIL
    assert row in (folder / 'report.md').read_text(encoding='utf-8')


def test_another_hook_shell_in_the_feature_child_fails(tmp_path, capsys, lenient_check):
    code, _places, _spawner, folder = drive_feature(tmp_path, FeatureRunTool(), feature_shell='C:/quux/other.exe')
    capsys.readouterr()
    assert code == rehearse_install.EXIT_FAIL
    assert 'FAIL feature_confined: hook shell' in (folder / 'report.md').read_text(encoding='utf-8')
