"""sessions_pi_local_fit (j374 spec D1, D2): the shared limits reader, the start argv's context, the pure fit rule
(fit_context with a fake load), and `pi local setup --fit` on the real acquire / stop_server with the server test seams
(SPAWN, HTTP_GET, KILL_TREE, PROCESS_ARGUMENTS) and a fake card. Never a real server, GPU or Pi folder."""
import json

import pytest

import sessions_busy
import sessions_pi_local_fit as fit
import sessions_pi_server as server
from helpers import NOW
from sessions_base import Refusal
from sessions_pi_local import key_path, provider_checksum
from sessions_pi_server_stop import _pidfile, server_file, server_json
from sessions_pi_state import load_models, state_dir
from test_pi_local_cli import (URL, machine, nothing_written, pi_agent_in_temp, pi_local,  # noqa: F401 (fixtures)
                               pi_models_path, program)
from test_pi_server import ENV, FIRST_SERVER_PID, KEY, exits, seam

GIB_PER_TOKEN = 39 / 1024 / 1024  # evidence: ~39 KiB of video memory per context token
AT_128K = 20.94  # evidence: GiB the server took at 131072 on a 24 GB card
WEIGHTS = AT_128K - 131072 * GIB_PER_TOKEN
DESKTOP = 0.55  # evidence: 565 MiB the desktop holds
CARD_24, CARD_21, CARD_20, CARD_16 = 23.99, 21.0, 20.0, 16.0
RESERVE, FLOOR, STEP = 2.5, 40960, 4096


def footprint(size):
    return WEIGHTS + size * GIB_PER_TOKEN


def linear(total, overrides=None):
    """A fake load on a card of `total` GiB: the linear footprint, None (did not load) past the card; `overrides`
    gives a size its own answer."""
    calls = []

    def load(size):
        calls.append(size)
        if overrides and size in overrides:
            return overrides[size]
        taken = footprint(size)
        return None if taken > total - DESKTOP else taken

    return load, calls


def fitted(total, asked=131072, overrides=None):
    load, calls = linear(total, overrides)
    return fit.fit_context(asked, FLOOR, STEP, total - RESERVE, load), calls


# -- limits -----------------------------------------------------------------------------------------------------------


def test_shipped_limits_are_the_spec_values():
    limits = fit.fit_limits()
    assert (limits.vram_reserve_gb, limits.others_vram_max_gb, limits.context_floor, limits.context_step) == (
        2.5, 2.0, 40960, 4096)
    assert fit.local_limit('diskFloorGb') > 0


@pytest.mark.parametrize('key, value', [
    ('vramReserveGb', 0), ('vramReserveGb', -1), ('vramReserveGb', True), ('vramReserveGb', '2.5'),
    ('othersVramMaxGb', 0), ('othersVramMaxGb', None), ('contextFloor', 40960.5), ('contextFloor', 0),
    ('contextStep', 0), ('contextStep', 4096.0), ('contextFloor', 30000)])
def test_unusable_fit_limits_refused_naming_the_key(tmp_path, monkeypatch, key, value):
    data = {'schema': 1, 'diskFloorGb': 20, 'vramReserveGb': 2.5, 'othersVramMaxGb': 2.0, 'contextFloor': 40960,
            'contextStep': 4096, key: value}
    if value is None:
        del data[key]
    limits = tmp_path / 'local-limits.json'
    limits.write_text(json.dumps(data), encoding='utf-8')
    monkeypatch.setattr(fit, 'LIMITS_FILE', limits)
    with pytest.raises(Refusal, match=key):
        fit.fit_limits()


def test_a_bad_fit_limit_leaves_the_disk_floor_readable(tmp_path, monkeypatch):
    limits = tmp_path / 'local-limits.json'
    limits.write_text(json.dumps({'schema': 1, 'diskFloorGb': 0, 'contextStep': 'x'}), encoding='utf-8')
    monkeypatch.setattr(fit, 'LIMITS_FILE', limits)
    assert fit.local_limit('diskFloorGb') == 0


# -- the start argv's context ------------------------------------------------------------------------------------------

PROGRAM = 'C:/llama/llama-server.exe'


@pytest.mark.parametrize('argv, index, size', [
    ([PROGRAM, '-c', '131072', '--port', '9931'], 2, 131072),
    ([PROGRAM, '--ctx-size', '65536'], 2, 65536),
    ([PROGRAM, '-c=45000'], 1, 45000),
    ([PROGRAM, '--ctx-size=40960', '-np', '1'], 1, 40960),
    ([PROGRAM, '-c', '131072', '--parallel=1'], 2, 131072),
])
def test_context_argument_found_once(argv, index, size):
    found = fit.context_argument(argv, FLOOR)
    assert (found.index, found.asked) == (index, size)
    assert fit.with_context(argv, found, 36864)[index].endswith('36864')
    assert len(fit.with_context(argv, found, 36864)) == len(argv)


def test_with_context_keeps_the_flag_spelling():
    argv = [PROGRAM, '-c=131072', '--port', '9931']
    assert fit.with_context(argv, fit.context_argument(argv, FLOOR), 36864) == (PROGRAM, '-c=36864', '--port', '9931')
    argv = [PROGRAM, '--ctx-size', '131072']
    assert fit.with_context(argv, fit.context_argument(argv, FLOOR), 36864) == (PROGRAM, '--ctx-size', '36864')


@pytest.mark.parametrize('argv', [
    [PROGRAM, '--port', '9931'],
    [PROGRAM, '-c', '131072', '--ctx-size', '131072'],
    [PROGRAM, '-c', '131072', '-c=65536'],
    [PROGRAM, '-c', '16384'],
    [PROGRAM, '-c', '36864'],
    [PROGRAM, '-c', 'big'],
    [PROGRAM, '-c', '-1'],
    [PROGRAM, '-c=', '--port', '9931'],
    [PROGRAM, '--port', '9931', '-c'],
])
def test_context_argument_refused(argv):
    with pytest.raises(Refusal, match=str(FLOOR)):
        fit.context_argument(argv, FLOOR)


@pytest.mark.parametrize('flag', [['--parallel', '2'], ['-np', '4'], ['--parallel=2'], ['-np=3']])
def test_more_than_one_slot_refused(flag):
    with pytest.raises(Refusal, match='parallel 1'):
        fit.context_argument([PROGRAM, '-c', '131072', *flag], FLOOR)


# -- the pure fit rule ------------------------------------------------------------------------------------------------


def test_24gb_card_fits_131072_in_one_load():
    result, calls = fitted(CARD_24)
    assert (result.context, calls) == (131072, [131072])
    assert result.footprint == pytest.approx(AT_128K)


def test_21gb_card_fits_smaller_with_a_slope():
    result, calls = fitted(CARD_21)  # budget 18.5: floor 17.59 fits, 2 x floor 19.11 loads over it
    assert calls == [131072, FLOOR, 2 * FLOOR, 61440]
    assert result.context == 61440 and result.slope == pytest.approx(GIB_PER_TOKEN)
    assert (131072 - result.context) * result.slope == pytest.approx(2.59, abs=0.01)


def test_20gb_card_fits_nothing_at_the_floor():
    result, calls = fitted(CARD_20)  # floor 40960 takes 17.59 GiB, over the budget 17.5
    assert result is None and calls == [131072, FLOOR]


def test_16gb_card_fits_nothing():
    result, calls = fitted(CARD_16)
    assert result is None and calls == [131072, FLOOR]


def test_slope_from_the_asked_load_when_it_loaded():
    result, calls = fitted(22.0)  # 131072 loads (20.94 <= 21.45) but is over the budget 19.5
    assert calls == [131072, FLOOR, 90112] and result.context == 90112


def test_no_rise_takes_the_largest_verified():
    result, calls = fitted(CARD_20, overrides={FLOOR: 17.0, 2 * FLOOR: 17.0})
    assert calls == [131072, FLOOR, 2 * FLOOR] and (result.context, result.slope) == (2 * FLOOR, None)
    result, calls = fitted(CARD_20, overrides={FLOOR: 17.2, 2 * FLOOR: 17.1})
    assert result.context == 2 * FLOOR


def test_no_second_point_takes_the_floor():
    result, calls = fitted(CARD_21, overrides={2 * FLOOR: None})
    assert calls == [131072, FLOOR, 2 * FLOOR] and result.context == FLOOR


def test_no_second_load_when_twice_the_floor_is_not_below_asked():
    result, calls = fitted(CARD_21, asked=65536, overrides={65536: None})
    assert calls == [65536, FLOOR] and result.context == FLOOR


def test_c_short_goes_two_steps_down_once():
    result, calls = fitted(22.0, overrides={90112: 19.6})
    assert calls == [131072, FLOOR, 90112, 81920] and result.context == 81920


def test_c_short_twice_takes_the_largest_verified():
    result, calls = fitted(22.0, overrides={90112: 19.6, 81920: None})
    assert calls == [131072, FLOOR, 90112, 81920] and result.context == FLOOR


def test_predicted_size_stays_below_asked():
    result, calls = fitted(CARD_20, overrides={FLOOR: 17.0, 2 * FLOOR: 17.001, 131072 - STEP: 17.3})
    assert calls == [131072, FLOOR, 2 * FLOOR, 131072 - STEP] and result.context == 131072 - STEP


def test_asked_not_a_step_multiple_that_fits_is_kept():
    result, calls = fitted(CARD_24, asked=100000)
    assert (result.context, calls) == (100000, [100000])


def test_c_equal_to_a_verified_size_is_not_loaded_again():
    budget = CARD_21 - RESERVE
    load, calls = linear(CARD_21, overrides={2 * FLOOR: 18.49})  # predicts 82374, floored to 81920
    result = fit.fit_context(131072, FLOOR, STEP, budget, load)
    assert calls == [131072, FLOOR, 2 * FLOOR] and result.context == 2 * FLOOR


def test_unsettled_after_a_verified_load_takes_it():
    def load(size):
        if size == FLOOR:
            raise fit.Unsettled(size, 17.0)
        return None

    result = fit.fit_context(131072, FLOOR, STEP, CARD_20 - RESERVE, load)
    assert (result.context, result.footprint) == (FLOOR, 17.0)


def test_unsettled_with_nothing_verified_is_raised():
    def load(size):
        raise fit.Unsettled(size, None)

    with pytest.raises(fit.Unsettled):
        fit.fit_context(131072, FLOOR, STEP, CARD_20 - RESERVE, load)


# -- pi local setup --fit, through the CLI on the real acquire / stop_server ------------------------------------------

NAME = 'sinter-local'
RAM_TAKEN = 4.5  # GiB of memory the fake server takes while up
OUT_OF_MEMORY_LOG = 'llama_init: cudaMalloc failed: out of memory\n'


class Card:
    """The one fake NVIDIA card of a fit: `total` GiB; used = the desktop + the linear footprint of the server up (the
    -c of its last spawn); a start past the card logs llama.cpp's out-of-memory line and exits. `stuck` GiB stay used
    after the first start. Records each spawn's size, whether the key file was there, and whether server.lock was
    held at each card read."""

    def __init__(self, machine):
        self.machine, self.total, self.desktop = machine, CARD_24, DESKTOP
        self.taken, self.stuck, self.left = 0.0, 0.0, 0.0
        self.sizes, self.keys, self.locked = [], [], []
        self.machine_spawn = machine.spawn

    def spawn(self, argv, log, pidfile):
        size = int(fit._flag_values(argv, fit.CONTEXT_FLAGS)[0][2])
        self.sizes.append(size)
        self.keys.append(key_path(ENV, NAME).exists())
        taken = footprint(size)
        out_of_memory = taken > self.total - self.desktop
        self.machine.log_text = OUT_OF_MEMORY_LOG if out_of_memory else 'llama server listening\n'
        self.left = self.stuck
        pid, start = self.machine_spawn(argv, log, pidfile)
        if out_of_memory:
            self.machine.up = False
            self.machine.running.discard((pid, start))
        self.taken = 0.0 if out_of_memory else taken
        return pid, start

    def cards(self):
        self.locked.append(server_file(ENV, NAME, '.lock').exists())
        return [(self.total, self.desktop + self.left + (self.taken if self.machine.up else 0.0))]


@pytest.fixture
def card(machine, monkeypatch):
    fake = Card(machine)
    seam(monkeypatch, 'SPAWN', fake.spawn)
    monkeypatch.setattr(sessions_busy, 'gpu_cards', fake.cards)
    monkeypatch.setattr(sessions_busy, 'available_ram_gb', lambda: machine.ram - (RAM_TAKEN if machine.up else 0.0))
    monkeypatch.setattr(server, 'read_key', lambda p, env: KEY)  # the fake server takes the test key
    monkeypatch.setattr(fit, 'SLEEP', machine.sleep)
    monkeypatch.setattr(fit, 'MONOTONIC', machine.monotonic)
    monkeypatch.setattr(fit, 'NOW', lambda: NOW)
    return fake


def fit_setup(tmp_path, context=('-c', '131072'), *extra, fit_flag=True):
    argv = [str(program()), *context, '--api-key-file', '{keyFile}', '--port', '9931']
    start = tmp_path / 'start.json'
    start.write_text(json.dumps(argv), encoding='utf-8')
    return pi_local('setup', NAME, '--mode', 'on-demand', '--alias', 'model-a', '--base-url', URL, '--start-file',
                    str(start), *(['--fit'] if fit_flag else []), *extra)


def files_now():
    """models.json, Pi's models.json and the key, bytes (None: absent)."""
    paths = (state_dir(ENV) / 'models.json', pi_models_path(), key_path(ENV, NAME))
    return tuple(path.read_bytes() if path.exists() else None for path in paths)


def no_server():
    return not server_json(ENV, NAME).exists() and not _pidfile(ENV, NAME).exists()


def pi_entry():
    return json.loads(pi_models_path().read_text(encoding='utf-8'))['providers'][NAME]


def test_setup_fit_on_a_24gb_card_keeps_the_asked_context_after_one_load(tmp_path, machine, card, capsys):
    assert fit_setup(tmp_path) == 0
    out = capsys.readouterr().out
    p = load_models(state_dir(ENV)).local[NAME]
    assert card.sizes == [131072] and card.keys == [True]  # the key written before the first load
    assert p.start[1:3] == ('-c', '131072') and p.checksum == provider_checksum(p)
    assert (p.vram_gb, p.ram_gb, p.vram_measurable) == (20.9, RAM_TAKEN, True)
    assert 'Fit sinter-local: context 131072 (asked 131072); server 20.94 GiB of 23.99 GiB, 3.05 GiB left ' \
           '(reserve 2.5 GiB).' in out
    assert out.index('Local provider sinter-local set up') < out.index('Fit sinter-local')
    assert [model.get('contextWindow') for model in pi_entry()['models']] == [131072]
    assert no_server() and exits(machine) == [('exit', FIRST_SERVER_PID)]


def test_setup_fit_on_a_21gb_card_writes_the_largest_context_that_fits(tmp_path, machine, card, capsys):
    card.total = CARD_21
    pi_file = tmp_path / 'pi.json'
    pi_file.write_text(json.dumps({'api': 'openai-completions', 'models': [
        {'id': 'model-a', 'contextWindow': 131072}, {'id': 'model-b'}, {'id': 'model-c', 'contextWindow': 32768}]}),
        encoding='utf-8')
    assert fit_setup(tmp_path, ('-c=131072',), '--pi-file', str(pi_file)) == 0
    out = capsys.readouterr().out
    assert card.sizes == [131072, FLOOR, 2 * FLOOR, 61440]  # 131072 ran out of memory: did not load
    p = load_models(state_dir(ENV)).local[NAME]
    assert p.start[1] == '-c=61440' and p.checksum == provider_checksum(p)  # the flag spelling kept
    assert p.vram_gb == round(round(footprint(61440), 2), 1)
    assert 'Fit sinter-local: context 61440 (asked 131072)' in out
    assert 'smaller than asked: 131072 needs about 2.6 GiB more.' in out
    assert [model.get('contextWindow') for model in pi_entry()['models']] == [61440, 61440, 32768]
    assert all(card.locked[1:]) and no_server()  # server.lock held from the first trial load to the end


def test_setup_fit_reads_both_files_after_the_fit(tmp_path, machine, card, capsys, monkeypatch):
    """D2: nothing read before the fit is written after it: a provider another program adds meanwhile stays."""
    spawn = card.spawn

    def adding(argv, log, pidfile):
        pi_models_path().parent.mkdir(parents=True, exist_ok=True)
        pi_models_path().write_text(json.dumps({'providers': {'other': {'baseUrl': 'https://example.invalid'}}}),
                                    encoding='utf-8')
        return spawn(argv, log, pidfile)

    seam(monkeypatch, 'SPAWN', adding)
    assert fit_setup(tmp_path) == 0, capsys.readouterr().out
    assert set(json.loads(pi_models_path().read_text(encoding='utf-8'))['providers']) == {'other', NAME}


@pytest.mark.parametrize('earlier', [False, True])
@pytest.mark.parametrize('case, code, said, sizes', [
    ('nothing fits', 2, 'cannot run model-a with 40960 context', [131072, FLOOR]),  # each start out of memory
    ('gpu busy', 2, 'Other programs hold 2.50 GiB', []),
    ('machine busy', 75, 'Machine busy: a game runs', []),
    ('unstable', 2, 'did not come back', [131072]),
    ('no memory', 2, 'GiB of memory left', [131072]),
    ('interrupt reading', None, '', [131072]),
    ('interrupt spawn', None, '', [131072]),
])
def test_setup_fit_non_success_leaves_everything_as_it_was(tmp_path, machine, card, capsys, monkeypatch, earlier,
                                                          case, code, said, sizes):
    """D2: every non-success (refusal, 75, Ctrl-C): no server.json, no pidfile, models.json, Pi's models.json and an
    earlier provider of the name unchanged, a key this setup made removed."""
    if earlier:
        assert fit_setup(tmp_path, ('-c', '65536'), fit_flag=False) == 0
    before = files_now()
    assert (before[2] is not None) is earlier
    if case in ('nothing fits', 'unstable'):
        card.total, card.stuck = CARD_16, (1.0 if case == 'unstable' else 0.0)
    elif case == 'gpu busy':
        card.desktop = 2.5
    elif case == 'machine busy':
        machine.busy = ['a game runs']
    elif case == 'no memory':
        machine.ram = 5.0
    elif case == 'interrupt reading':
        reads = card.cards

        def interrupted():
            if machine.up:
                raise KeyboardInterrupt
            return reads()

        monkeypatch.setattr(sessions_busy, 'gpu_cards', interrupted)
    elif case == 'interrupt spawn':
        machine.crash = KeyboardInterrupt()
    capsys.readouterr()
    if code is None:
        with pytest.raises(KeyboardInterrupt):
            fit_setup(tmp_path)
        assert exits(machine) == [('exit', FIRST_SERVER_PID)]  # the trial server stopped
    else:
        assert fit_setup(tmp_path) == code
        assert said in capsys.readouterr().out
    assert card.sizes == sizes and all(card.keys)
    assert files_now() == before and no_server()


@pytest.mark.parametrize('cards, said', [
    (None, 'no video memory reader'), ([], 'no video memory reader'),
    ([(CARD_24, DESKTOP), (CARD_24, DESKTOP)], '2 graphics cards')])
def test_setup_fit_without_one_readable_card_sets_up_as_today(tmp_path, machine, card, capsys, monkeypatch, cards,
                                                             said):
    """D1: no reader or more than one card: today's setup, then --measure, the asked -c kept, said plainly."""
    monkeypatch.setattr(sessions_busy, 'gpu_cards', lambda: cards)
    assert fit_setup(tmp_path) == 0
    out = capsys.readouterr().out
    assert said in out and 'give a smaller -c by hand' in out and 'Measured sinter-local' in out
    assert load_models(state_dir(ENV)).local[NAME].start[1:3] == ('-c', '131072') and card.sizes == [131072]


@pytest.mark.parametrize('context, said', [
    ((), 'exactly one -c N'),
    (('-c', '36864'), 'at least 40960'),
    (('-c', '131072', '--ctx-size', '65536'), 'exactly one -c N'),
    (('-c', 'all'), 'exactly one -c N'),
    (('-c', '131072', '--parallel', '2'), 'Use --parallel 1'),
    (('-c', '131072', '-np=2'), 'Use --parallel 1'),
])
def test_setup_fit_refuses_a_start_it_cannot_size(tmp_path, machine, card, capsys, monkeypatch, context, said):
    monkeypatch.setattr(sessions_busy, 'gpu_cards', lambda: pytest.fail('read the card before the start was checked'))
    assert fit_setup(tmp_path, context) == 2
    assert said in capsys.readouterr().out
    assert nothing_written() and card.sizes == []


def test_setup_fit_is_on_demand_only(tmp_path, capsys):
    key = tmp_path / 'key'
    key.write_text('k' * 64, encoding='utf-8')
    assert pi_local('setup', NAME, '--mode', 'always-on', '--alias', 'model-a', '--base-url', URL, '--key-file',
                    str(key), '--fit') == 2
    assert '--fit do not apply' in capsys.readouterr().out
    assert nothing_written()
