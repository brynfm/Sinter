"""probe.py fix pass 4a3 (I2): a probe child that ends with no result shows its stderr tail, redacted then scrubbed,
on stderr only; every child's whole tail is scanned for the token. Fakes from test_probe: no real claude or home."""
from types import SimpleNamespace

import pytest

import probe
from job import ProcessRow
from redact import MARK, Redactor
from test_probe import CLAUDE, FAKE_TOKEN, GOOD, STEPS, World, _stage, _text, _verdict

SHOWN = f'probe child {probe.MAIN} ended with no result; stderr:'


def dies_at_start(world: World) -> None:
    """main silent; its first message closes stdin: lines() ends with no result line, no kill, no wall."""
    world.silent = {probe.MAIN}
    first = world.steps[probe.MAIN][0].name
    world.on_step[first] = lambda: world.children[-1].close_stdin()


def test_dead_child_shows_stderr_redacted_and_scrubbed(tmp_path, capsys):
    world = World(tmp_path)
    dies_at_start(world)
    world.scrubber = lambda line: line.replace('zorbo-host', '<HOST>')
    world.stderr = {probe.MAIN: 'quux starting\n\nerror: unknown flag --quux at zorbo-host\n'}
    outcome = world.run()
    err = capsys.readouterr().err
    assert SHOWN in err
    assert 'quux starting' in err and 'unknown flag --quux at <HOST>' in err and 'zorbo-host' not in err
    assert probe.STDERR_TOKEN not in outcome.result.cannot_run


def test_dead_child_token_in_stderr_is_rotate_line(tmp_path, capsys):
    world = World(tmp_path)
    dies_at_start(world)
    world.stderr = {probe.MAIN: 'auth failed: ' + FAKE_TOKEN + '\n'}
    outcome = world.run()
    out, err = capsys.readouterr()
    assert probe.STDERR_TOKEN in outcome.result.cannot_run and not outcome.result.ok
    assert f'auth failed: {MARK}' in err
    assert FAKE_TOKEN not in out + err and FAKE_TOKEN not in '\n'.join(outcome.result.cannot_run)


def test_dead_child_unreadable_stderr_is_named(tmp_path, capsys):
    world = World(tmp_path)
    dies_at_start(world)
    world.stderr = {probe.MAIN: OSError('quux')}
    world.run()
    assert f'probe child {probe.MAIN} ended with no result; stderr unreadable (OSError)' in capsys.readouterr().err


def test_dead_child_shows_only_last_lines(tmp_path, capsys):
    world = World(tmp_path)
    dies_at_start(world)
    world.stderr = {probe.MAIN: ''.join(f'quux line {number}\n' for number in range(30))}
    world.run()
    err = capsys.readouterr().err
    assert 'quux line 29' in err and f'quux line {29 - probe.STDERR_SHOWN_LINES}' not in err


def test_child_with_result_keeps_stderr_hidden_but_scanned(tmp_path, capsys):
    world = World(tmp_path)
    world.stderr = {kind: 'quux chatter\n' for kind in probe.CHILDREN}
    world.stderr[probe.GUARD_OFF] = 'quux ' + FAKE_TOKEN + '\n'
    outcome = world.run()
    out, err = capsys.readouterr()
    assert 'ended with no result' not in err and 'quux chatter' not in err
    assert probe.STDERR_TOKEN in outcome.result.cannot_run
    assert FAKE_TOKEN not in out + err


# --- fix pass 4b1: clear_probe, watchdog line, expected failures, truncated stderr ----------------------------------

def _survivor(root) -> ProcessRow:
    return ProcessRow(4242, f'"{CLAUDE}" --add-dir "{root}"', str(CLAUDE))


def test_clear_probe_scans_roots_before_removing_them(tmp_path):
    made, decoy, guard_dir = _stage(tmp_path)
    (made.home / 'leaked.txt').write_text('value ' + FAKE_TOKEN, encoding='utf-8')
    cleared = probe.clear_probe(made, decoy, guard_dir, Redactor(FAKE_TOKEN), lambda: [], sleep=lambda seconds: None)
    assert not made.root.exists() and not decoy.root.exists() and cleared.kept == []
    [rotate] = [line for line in cleared.cannot_run if probe.ROTATE in line]
    assert made.root.name in rotate and decoy.root.name not in rotate and FAKE_TOKEN not in rotate


def test_clear_probe_settles_a_dying_survivor(tmp_path):
    made, decoy, guard_dir = _stage(tmp_path)
    listings, sleeps = [[_survivor(made.root)], []], []
    cleared = probe.clear_probe(made, decoy, guard_dir, Redactor(FAKE_TOKEN), lambda: listings.pop(0),
                                sleep=sleeps.append)
    assert cleared.survivors == [] and cleared.kept == [] and not made.root.exists()
    assert sleeps == [probe.PROBE_SURVIVOR_WAIT_SECONDS]


def test_clear_probe_bounded_settle_keeps_a_real_survivor(tmp_path):
    made, decoy, guard_dir = _stage(tmp_path)
    sleeps = []
    cleared = probe.clear_probe(made, decoy, guard_dir, Redactor(FAKE_TOKEN), lambda: [_survivor(made.root)],
                                sleep=sleeps.append)
    assert cleared.survivors == ['pid 4242 claude.exe'] and made.root.is_dir()
    assert sleeps == [probe.PROBE_SURVIVOR_WAIT_SECONDS] * (probe.PROBE_SURVIVOR_TRIES - 1)


def test_clear_probe_settings_unlink_raising_is_a_cannot_run_line(tmp_path, monkeypatch):
    made, decoy, guard_dir = _stage(tmp_path)
    plain = probe._remove
    calls = []

    def remove(paths):
        calls.append(paths)
        if len(calls) == 1:
            raise RuntimeError('quux')
        plain(paths)

    monkeypatch.setattr(probe, '_remove', remove)
    cleared = probe.clear_probe(made, decoy, guard_dir, Redactor(FAKE_TOKEN), lambda: [], sleep=lambda seconds: None)
    assert 'probe cleanup: probe settings removal failed (RuntimeError)' in cleared.cannot_run
    assert not made.root.exists() and not decoy.root.exists()  # the next steps still ran


def test_clear_probe_removal_raising_any_error_keeps_the_root(tmp_path, monkeypatch):
    made, decoy, guard_dir = _stage(tmp_path)

    def broken(stage):
        raise ValueError('quux')

    monkeypatch.setattr(probe, 'remove_stage', broken)
    cleared = probe.clear_probe(made, decoy, guard_dir, Redactor(FAKE_TOKEN), lambda: [], sleep=lambda seconds: None)
    assert f'removing {made.root.name} failed (ValueError)' in cleared.cannot_run and cleared.kept == [made.root]


def test_clear_after_a_raise_prints_its_lines_redacted(tmp_path, monkeypatch, capsys):
    def broken(lines):
        raise RuntimeError('judge broke')

    monkeypatch.setattr(probe, 'hook_shell_of', broken)
    world = World(tmp_path)
    world.rows = [_survivor(world.stage.root)]
    (world.stage.home / 'leaked.txt').write_text('value ' + FAKE_TOKEN, encoding='utf-8')
    with pytest.raises(RuntimeError, match='judge broke'):
        world.run()
    err = capsys.readouterr().err
    assert 'pid 4242 claude.exe' in err and probe.ROTATE in err and FAKE_TOKEN not in err


def test_line_read_when_the_watchdog_fired_is_scanned():
    run = probe._Probe(None, None, None, None, Redactor(FAKE_TOKEN), str, {})
    stream = iter([_text('late ' + FAKE_TOKEN)])
    stopped = run.turn(probe.MAIN, STEPS['decoy_read'], stream, None, None, SimpleNamespace(fired=True))
    assert stopped is False and run.hits and run.kept_lines == []


def test_denial_entry_without_tool_use_id_is_not_an_expected_failure():
    assert probe._denied_ids('{"type": "result", "permission_denials": [{"tool_name": "Bash"}]}') == []
    denied_unnamed = dict(output='Permission to use Bash has been denied.', is_error=True, denied=())
    for name, expect in (('gh_auth_status', probe.EXPECT_FAILS), ('git_push_https', probe.EXPECT_AUTH_FAILS)):
        result = _verdict(STEPS[name], dict(GOOD[expect], **denied_unnamed))
        honoured = [line for line in result.fail if line.startswith(f'{name}: {probe.ALLOW_NOT_HONOURED}')]
        assert not result.ok and honoured, result


def test_truncated_stderr_drops_its_partial_first_line(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(probe, 'STDERR_TAIL_BYTES', 64)
    world = World(tmp_path)
    dies_at_start(world)
    world.stderr = {probe.MAIN: 'cut-quux ' + 'q' * 64 + '\nwhole quux line ' + FAKE_TOKEN + '\n'}
    outcome = world.run()
    err = capsys.readouterr().err
    assert 'whole quux line' in err and 'cut-quux' not in err
    assert probe.STDERR_TOKEN in outcome.result.cannot_run
