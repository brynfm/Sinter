"""probe.py fix pass 4a3 (I2): a probe child that ends with no result shows its stderr tail, redacted then scrubbed,
on stderr only; every child's whole tail is scanned for the token. Fakes from test_probe: no real claude or home."""
import probe
from redact import MARK
from test_probe import FAKE_TOKEN, World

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
