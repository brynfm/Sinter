"""Install rehearsal driver exits (fix pass 4a2): after-witness on every exit that had a before snapshot (I1); guard
identity anchored when written (m1). Fakes from test_driver_run: every system seam injected, no real home, registry,
process list, claude or git."""
import dataclasses

import converse
import probe
import rehearse_install
from test_driver_run import Places, drive, drive_live, forced_probe, probe_only, restore_hooks  # noqa: F401
from witness import WitnessError

COUNT_ONE = 'witness: 1 change(s) since the before snapshot'
CHANGE_LINE = 'changed quux: before -> after'


def counter_take(calls, *, places=None, fail_after=False):
    """1st call 'before', then 'after' (or WitnessError); records whether the stage still existed at each call."""
    def take():
        calls.append(places.stage.exists() if places is not None else None)
        if len(calls) > 1 and fail_after:
            raise WitnessError('quux registry unreadable')
        return {'quux': 'before' if len(calls) == 1 else 'after'}
    return take


def tampering_probe(hook_shell):
    """Appends to <G>/guard.py, then forced_probe: the outcome's identity already holds the changed file."""
    inner = forced_probe(hook_shell)

    def runner(probe_stage, decoy, guard_dir, **kwargs):
        with (guard_dir / probe.GUARD_COPY_NAME).open('a', encoding='utf-8') as handle:
            handle.write('# quux\n')
        return inner(probe_stage, decoy, guard_dir, **kwargs)
    return runner


# --- I1: after-witness ---

def test_stop_before_live_prints_after_witness(tmp_path, monkeypatch, capsys):
    places, calls = Places(tmp_path), []
    code, _spawner, live = drive(tmp_path, monkeypatch, forced_probe(None), take=counter_take(calls, places=places))
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN and live == []
    assert calls == [True, False]  # after snapshot once the stage is gone
    assert COUNT_ONE in err and CHANGE_LINE in err


def test_stop_before_snapshot_takes_no_witness(tmp_path, monkeypatch, capsys):
    def refuse(*_args, **_kwargs):
        raise rehearse_install.CannotRun('quux remote')

    monkeypatch.setattr(rehearse_install, '_remote_and_guard', refuse)
    calls = []
    code, _spawner, live = drive(tmp_path, monkeypatch, forced_probe(None), take=counter_take(calls))
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN and calls == [] and 'witness' not in err


def test_witness_failure_on_early_stop_is_named(tmp_path, monkeypatch, capsys):
    calls = []
    code, _spawner, _live = drive(tmp_path, monkeypatch, forced_probe(None), take=counter_take(calls, fail_after=True))
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN and len(calls) == 2
    assert 'witness failed' in err and 'quux registry unreadable' in err


def test_driver_error_prints_after_witness(tmp_path, monkeypatch, capsys):
    def interrupt(*_args, **_kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(converse, 'converse', interrupt)
    calls = []
    code, _places, _spawner, report = drive_live(tmp_path, take=counter_take(calls))
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_CANNOT_RUN and 'verdict: CANNOT RUN' in out
    assert len(calls) == 2 and COUNT_ONE in err and CHANGE_LINE in err
    assert 'FAIL witness_unchanged' in report.read_text(encoding='utf-8')


def test_probe_command_change_is_fail(tmp_path, capsys):
    calls = []
    code, places = probe_only(tmp_path, forced_probe(Places(tmp_path).hook_shell),
                              take=counter_take(calls, places=Places(tmp_path)))
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_FAIL and 'probe: ok' not in out
    assert calls == [True, False] and COUNT_ONE in err and CHANGE_LINE in err
    assert list(places.parent.iterdir()) == []


def test_probe_command_witness_failure_is_cannot_run(tmp_path, capsys):
    calls = []
    code, _places = probe_only(tmp_path, forced_probe(Places(tmp_path).hook_shell),
                               take=counter_take(calls, fail_after=True))
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_CANNOT_RUN and 'probe: ok' not in out
    assert 'witness failed' in err


def test_probe_command_error_exit_witnessed_stays_cannot_run(tmp_path, capsys):
    calls = []
    code, _places = probe_only(tmp_path, forced_probe(None), take=counter_take(calls))
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_CANNOT_RUN and 'probe: ok' not in out
    assert len(calls) == 2 and COUNT_ONE in err


# --- m1: guard identity anchor ---

def test_guard_changed_during_probe_is_cannot_run(tmp_path, monkeypatch, capsys):
    places = Places(tmp_path)
    code, _spawner, live = drive(tmp_path, monkeypatch, tampering_probe(places.hook_shell))
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN and live == []
    assert 'guard identity changed during the probe: guard' in err


def test_probe_command_guard_changed_during_probe(tmp_path, capsys):
    code, _places = probe_only(tmp_path, tampering_probe(Places(tmp_path).hook_shell))
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_CANNOT_RUN and 'probe: ok' not in out
    assert 'during the probe' in err


def test_ready_compares_with_anchor(tmp_path, monkeypatch, capsys):
    """settings.json changed after the probe, probe identity rewritten to match: only the anchor sees it."""
    places = Places(tmp_path)
    original = rehearse_install._probe

    def probe_then_tamper(staged, *args, **kwargs):
        outcome = original(staged, *args, **kwargs)
        guard_dir = staged.made.guard
        with (guard_dir / probe.SETTINGS_NAME).open('a', encoding='utf-8') as handle:
            handle.write(' ')
        return dataclasses.replace(outcome, identity=probe.identity(
            guard_dir / probe.SETTINGS_NAME, guard_dir / probe.GUARD_COPY_NAME, outcome.hook_shell))

    monkeypatch.setattr(rehearse_install, '_probe', probe_then_tamper)
    code, _spawner, live = drive(tmp_path, monkeypatch, forced_probe(places.hook_shell))
    err = capsys.readouterr().err
    assert code == rehearse_install.EXIT_CANNOT_RUN and live == []
    assert 'guard identity changed since it was written: settings' in err
