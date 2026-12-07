"""Install rehearsal driver minors (j310 fix pass 4b2a): token scan before every stage removal (m2), status format
guard (m6), Ctrl-C before the spawn / in probe / in main (m8), --wall-minutes >= 1 (m9), pre-live witness change =
FAIL, one source for the settle constants. Fakes from test_driver_run: no real home, registry, process list, git."""
import subprocess
import sys
from pathlib import Path

import pytest

import driver_facts  # noqa: E402  rehearse_install (via test_driver_run) put the repo root on sys.path
import probe
import probe_steps
import rehearse_install
from test_driver import FAKE_TOKEN
from test_driver_facts import Answers, facts_for
from test_driver_run import Places, drive, forced_probe, probe_only, restore_hooks  # noqa: F401

ROTATE_LINE = 'removed {name}: login token found or not scannable (1 files): rotate the token'
NO_CHANGE = 'witness: 0 change(s) since the before snapshot'


def leak(_probe_stage, _decoy, guard_dir):
    (guard_dir / 'log-quux.jsonl').write_text('quux ' + FAKE_TOKEN, encoding='utf-8')


def interrupt(*_args, **_kwargs):
    raise KeyboardInterrupt


# --- m2: token scan before removal ---

def test_early_stop_scans_stage_before_removal(tmp_path, monkeypatch, capsys):
    places = Places(tmp_path)
    code, _spawner, live = drive(tmp_path, monkeypatch, forced_probe(None, after=leak))
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN and live == []
    assert ROTATE_LINE.format(name=places.guard.name) in err and FAKE_TOKEN not in err
    assert not places.stage.exists() and not places.guard.exists()


def test_probe_success_scans_stage_before_removal(tmp_path, capsys):
    places = Places(tmp_path)
    code, _places = probe_only(tmp_path, forced_probe(places.hook_shell, after=leak))
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_CANNOT_RUN and 'probe: ok' not in out
    assert ROTATE_LINE.format(name=places.guard.name) in err and FAKE_TOKEN not in out + err
    assert not places.stage.exists() and not places.guard.exists()


# --- m6: status format guard ---

def test_empty_status_format_does_not_crash_import():
    kit = Path(rehearse_install.__file__).resolve().parent
    script = ('import sys; sys.path[:0] = [sys.argv[1], sys.argv[2]]; import sinterlib.status as status; '
              'status.format_status = lambda *args, **kwargs: []; import driver_facts; '
              'print(repr(driver_facts.STATUS_MATCHES))')
    ran = subprocess.run([sys.executable, '-I', '-c', script, str(kit), str(kit.parent)], capture_output=True,
                         text=True, timeout=60, stdin=subprocess.DEVNULL)
    assert ran.returncode == 0, ran.stderr[-400:]
    assert ran.stdout.strip() == 'None'


@pytest.mark.parametrize('unknown', ['', None])
def test_unknown_status_format_is_named(tmp_path, monkeypatch, unknown):
    monkeypatch.setattr(driver_facts, 'STATUS_MATCHES', unknown)
    facts = facts_for(tmp_path, Answers({'sinter.py status': (0, 'Sinter 1.0\n\n')}))
    assert facts.status_ok is False
    assert 'status: status format unknown' in facts.problems


# --- m8: Ctrl-C ---

def test_interrupt_before_spawn_cleans_up(tmp_path, monkeypatch, capsys):
    places = Places(tmp_path)
    monkeypatch.setattr(rehearse_install, '_ready', interrupt)
    try:
        code, _spawner, live = drive(tmp_path, monkeypatch, forced_probe(places.hook_shell, after=leak))
    except KeyboardInterrupt:
        pytest.fail('KeyboardInterrupt escaped live_run before the spawn')
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN and live == []  # live child never spawned
    assert 'CANNOT RUN: interrupted (KeyboardInterrupt)' in err and NO_CHANGE in err
    assert ROTATE_LINE.format(name=places.guard.name) in err
    assert not places.stage.exists() and not places.guard.exists()


def test_interrupt_in_probe_command_cleans_up(tmp_path, capsys):
    places = Places(tmp_path)
    try:
        code, _places = probe_only(tmp_path, interrupt)
    except KeyboardInterrupt:
        pytest.fail('KeyboardInterrupt escaped probe_command')
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_CANNOT_RUN and 'probe: ok' not in out
    assert 'CANNOT RUN: interrupted (KeyboardInterrupt)' in err and NO_CHANGE in err
    assert not places.stage.exists() and not places.guard.exists()


def test_interrupt_in_main_is_cannot_run(monkeypatch, capsys):
    def no_token(_env):
        raise AssertionError('main read the token store')

    monkeypatch.setattr(rehearse_install, '_dispatch', interrupt)
    monkeypatch.setattr(rehearse_install, 'read_token', no_token)
    try:
        code = rehearse_install.main(['delete-token'])
    except KeyboardInterrupt:
        pytest.fail('KeyboardInterrupt escaped main')
    assert code == rehearse_install.EXIT_CANNOT_RUN
    assert 'CANNOT RUN: interrupted (KeyboardInterrupt)' in capsys.readouterr().err


def test_system_exit_in_main_passes_through(monkeypatch):
    def leave(_args):
        raise SystemExit(7)

    monkeypatch.setattr(rehearse_install, '_dispatch', leave)
    with pytest.raises(SystemExit) as raised:
        rehearse_install.main(['delete-token'])
    assert raised.value.code == 7


# --- m9: --wall-minutes ---

@pytest.mark.parametrize('given', ['0', '-3', 'quux'])
def test_wall_minutes_below_one_refused(capsys, given):
    with pytest.raises(SystemExit):
        rehearse_install.build_parser().parse_args(['run', '--variant', 'install', '--good', 'g',
                                                    '--wall-minutes', given])
    assert '--wall-minutes' in capsys.readouterr().err


def test_wall_minutes_one_accepted():
    args = rehearse_install.build_parser().parse_args(['run', '--variant', 'install', '--good', 'g',
                                                       '--wall-minutes', '1'])
    assert args.wall_minutes == 1


# --- settle constants: one source ---

def test_settle_constants_come_from_probe_steps():
    assert rehearse_install.PROBE_SURVIVOR_TRIES is probe_steps.PROBE_SURVIVOR_TRIES
    assert rehearse_install.PROBE_SURVIVOR_WAIT_SECONDS is probe_steps.PROBE_SURVIVOR_WAIT_SECONDS
    assert not hasattr(rehearse_install, 'SURVIVOR_TRIES') and not hasattr(rehearse_install, 'SURVIVOR_WAIT_SECONDS')
    assert probe.PROBE_SURVIVOR_TRIES is probe_steps.PROBE_SURVIVOR_TRIES
