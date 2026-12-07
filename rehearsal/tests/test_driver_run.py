"""Install rehearsal driver, Task 14b2a: live_run up to the live spawn (stage, remote, guard, probe, readiness checks)
and the probe subcommand. Real run_probe with silent children; every system seam injected: no real home, registry,
process list, claude or git. The live phase (14b2b) is replaced by a recorder."""
import dataclasses
import json
import os
import subprocess
import sys
import threading
import warnings
from pathlib import Path

import pytest

import child
import guard
import probe
import rehearse_install
from job import ProcessRow
from remote import RemoteInfo
from stage import GUARD_SUFFIX, STAMP_FORMAT, settings_clean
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


def forced_probe(hook_shell, after=None, seen=None):
    """Real run_probe (silent children), then result forced ok, hook shell set, identity recomputed; `after` runs last."""
    def runner(probe_stage, decoy, guard_dir, **kwargs):
        if seen is not None:
            seen.append(kwargs)
        outcome = probe.run_probe(probe_stage, decoy, guard_dir, **kwargs)
        forced = dataclasses.replace(
            outcome, result=probe.ProbeResult(True, [], []), hook_shell=hook_shell,
            identity=probe.identity(guard_dir / probe.SETTINGS_NAME, guard_dir / probe.GUARD_COPY_NAME, hook_shell))
        if after is not None:
            after(probe_stage, decoy, guard_dir)
        return forced
    return runner


def drive(tmp_path, monkeypatch, probe_runner, *, processes=lambda: [], url=None, keep=False):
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
                                which=programs.which, processes=processes, take_snapshot=lambda: {'quux': 'before'},
                                now=lambda: NOW, managed=lambda: [], remote_maker=fake_remote,
                                probe_runner=probe_runner, watchdog_factory=QuietWatchdog, python=Path(sys.executable))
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
    code, _spawner, live = drive(tmp_path, monkeypatch, probe.run_probe, processes=lambda: rows)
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
    assert len(live) == 1 and len(spawner.calls) == 4  # three probe children, then the live child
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
                                          watchdog_factory=QuietWatchdog, python=Path(sys.executable))
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_PASS, err
    assert 'probe: ok' in out
    assert len(spawner.calls) == 3 and seen[0]['https_url'] is None
    assert Path(env['SYSTEMROOT']) in seen[0]['path_dirs']
    assert list(places.parent.iterdir()) == []  # stage, guard, probe stage, decoy: all gone
