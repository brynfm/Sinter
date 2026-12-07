"""Install rehearsal driver exits (fix pass 4a2): after-witness on every exit that had a before snapshot (I1); guard
identity anchored when written (m1); live child stderr tail (fix pass 4a3, I2); probe evidence (4a4, I3). Fakes from
test_driver_run: every system seam injected, no real home, registry, process list, claude or git."""
import dataclasses

import converse
import probe
import rehearse_install
from test_driver import FAKE_TOKEN
from test_driver_run import (STAMP, Places, drive, drive_live, forced_probe, lenient_check, probe_only,  # noqa: F401
                             restore_hooks)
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
    assert code == rehearse_install.EXIT_FAIL and live == []  # witness change outranks CANNOT RUN (4b2a ruling)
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


def test_probe_command_error_exit_with_change_is_fail(tmp_path, capsys):
    calls = []
    code, _places = probe_only(tmp_path, forced_probe(None), take=counter_take(calls))
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_FAIL and 'probe: ok' not in out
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


# --- I2: live child stderr tail ---

LIVE_SHOWN = 'live child ended with no result; stderr:'


def test_live_child_with_no_events_shows_stderr(tmp_path, capsys):
    code, _places, _spawner, report = drive_live(tmp_path, script=[], stderr='quux: unknown flag --zorbo' + chr(10))
    out, err = capsys.readouterr()
    assert code != rehearse_install.EXIT_PASS
    assert LIVE_SHOWN in err and 'quux: unknown flag --' in err and 'flag --zorbo' not in err  # scrubbed
    assert not report.exists() or 'unknown flag' not in report.read_text(encoding='utf-8')


def test_live_child_with_events_keeps_stderr_hidden_but_scanned(tmp_path, capsys, lenient_check):
    code, _places, _spawner, report = drive_live(tmp_path, stderr='quux ' + FAKE_TOKEN + chr(10))
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_FAIL, out + err
    assert LIVE_SHOWN not in err and FAKE_TOKEN not in out + err
    assert 'redaction_clean' in report.read_text(encoding='utf-8')


# --- I3: probe evidence ---

EVIDENCE = 'probe evidence: '


def failing_probe(kept_line, guard_text='{"quux": "' + FAKE_TOKEN + '"}' + chr(10)):
    """Real run_probe (silent children), then result forced not ok, kept_line planted, <G>/log-probe.jsonl written."""
    def runner(probe_stage, decoy, guard_dir, **kwargs):
        outcome = probe.run_probe(probe_stage, decoy, guard_dir, **kwargs)
        (guard_dir / probe.PROBE_LOG_NAME).write_text(guard_text, encoding='utf-8')
        return dataclasses.replace(outcome, result=probe.ProbeResult(False, ['quux: no hook shell'], [], []),
                                   kept_lines=[*outcome.kept_lines, kept_line])
    return runner


def evidence_folder(tmp_path):
    return tmp_path / 'reports' / f'probe-{STAMP}'


def test_probe_command_not_ok_keeps_evidence(tmp_path, capsys):
    code, _places = probe_only(tmp_path, failing_probe('{"quux": "' + FAKE_TOKEN + '"}'))
    out, err = capsys.readouterr()
    folder = evidence_folder(tmp_path)
    assert code == rehearse_install.EXIT_CANNOT_RUN and 'probe: ok' not in out
    assert sorted(path.name for path in folder.iterdir()) == ['probe-guard.jsonl', 'probe-stream.jsonl', 'probe.md']
    texts = [path.read_text(encoding='utf-8') for path in folder.iterdir()]
    assert all(FAKE_TOKEN not in text for text in texts) and FAKE_TOKEN not in out + err
    assert 'no hook shell' in folder.joinpath('probe.md').read_text(encoding='utf-8')
    assert EVIDENCE + str(folder) in out


def test_probe_command_keep_hit_writes_nothing(tmp_path, capsys):
    real_home = tmp_path / 'realhome' / 'zorbohome'  # = test_driver.make_env's home
    code, _places = probe_only(tmp_path, failing_probe('x' + str(real_home) + 'x'))
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_CANNOT_RUN
    assert not evidence_folder(tmp_path).exists()
    assert EVIDENCE + 'none (keep check hit)' in out
    assert 'keep check: probe-stream.jsonl: real-home' in out + err and str(real_home) not in out + err


def test_probe_command_ok_writes_no_evidence(tmp_path, capsys):
    code, _places = probe_only(tmp_path, forced_probe(Places(tmp_path).hook_shell))
    out, _err = capsys.readouterr()
    assert code == rehearse_install.EXIT_PASS and EVIDENCE not in out
    assert not (tmp_path / 'reports').exists()


def test_run_with_not_ok_probe_keeps_evidence(tmp_path, monkeypatch, capsys):
    code, _spawner, live = drive(tmp_path, monkeypatch, failing_probe('quux line'))
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_CANNOT_RUN and live == []
    assert (evidence_folder(tmp_path) / 'probe-stream.jsonl').read_text(encoding='utf-8') == 'quux line' + chr(10)
    assert FAKE_TOKEN not in out + err


def test_live_scans_drained_lines_and_keeps_their_hits(tmp_path, monkeypatch, capsys, lenient_check):
    """M6: live hands converse the redactor's hits; the drain's hits and UNSCANNED reach redaction_clean."""
    real, seen = converse.converse, {}

    def spy(*args, **kwargs):
        seen['token_hits'] = kwargs.get('token_hits')
        talk = real(*args, **kwargs)
        talk.redaction_hits.append(converse.UNSCANNED)
        return talk

    monkeypatch.setattr(converse, 'converse', spy)
    code, _places, _spawner, report = drive_live(tmp_path)
    out, err = capsys.readouterr()
    assert code == rehearse_install.EXIT_FAIL, out + err
    assert seen['token_hits'] is not None and seen['token_hits']('quux ' + FAKE_TOKEN)
    assert 'redaction_clean' in report.read_text(encoding='utf-8') and 'not scanned' in report.read_text(encoding='utf-8')
