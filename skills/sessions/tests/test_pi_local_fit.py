"""sessions_pi_local_fit (j374 spec D1, D2): the shared limits reader, the start argv's context, the pure fit rule
(fit_context with a fake load), and `pi local setup --fit` on the real acquire / stop_server with the server test seams
(SPAWN, HTTP_GET, KILL_TREE, PROCESS_ARGUMENTS) and a fake card. Never a real server, GPU or Pi folder."""
import json

import pytest

import sessions_pi_local_fit as fit
from sessions_base import Refusal

GIB_PER_TOKEN = 39 / 1024 / 1024  # evidence: ~39 KiB of video memory per context token
AT_128K = 20.94  # evidence: GiB the server took at 131072 on a 24 GB card
WEIGHTS = AT_128K - 131072 * GIB_PER_TOKEN
DESKTOP = 0.55  # evidence: 565 MiB the desktop holds
CARD_24, CARD_20, CARD_16 = 23.99, 20.0, 16.0
RESERVE, FLOOR, STEP = 2.5, 32768, 4096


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
        2.5, 2.0, 32768, 4096)
    assert fit.local_limit('diskFloorGb') > 0


@pytest.mark.parametrize('key, value', [
    ('vramReserveGb', 0), ('vramReserveGb', -1), ('vramReserveGb', True), ('vramReserveGb', '2.5'),
    ('othersVramMaxGb', 0), ('othersVramMaxGb', None), ('contextFloor', 32768.5), ('contextFloor', 0),
    ('contextStep', 0), ('contextStep', 4096.0), ('contextFloor', 30000)])
def test_unusable_fit_limits_refused_naming_the_key(tmp_path, monkeypatch, key, value):
    data = {'schema': 1, 'diskFloorGb': 20, 'vramReserveGb': 2.5, 'othersVramMaxGb': 2.0, 'contextFloor': 32768,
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
    ([PROGRAM, '-c=40000'], 1, 40000),
    ([PROGRAM, '--ctx-size=32768', '-np', '1'], 1, 32768),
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


def test_20gb_card_fits_smaller_with_a_slope():
    result, calls = fitted(CARD_20)
    assert calls == [131072, FLOOR, 2 * FLOOR, 36864]
    assert result.context == 36864 and result.slope == pytest.approx(GIB_PER_TOKEN)
    assert (131072 - result.context) * result.slope == pytest.approx(3.5, abs=0.05)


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
    result, calls = fitted(CARD_20, overrides={2 * FLOOR: None})
    assert calls == [131072, FLOOR, 2 * FLOOR] and result.context == FLOOR


def test_no_second_load_when_twice_the_floor_is_not_below_asked():
    result, calls = fitted(CARD_20, asked=65536, overrides={65536: None})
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
    budget = CARD_20 - RESERVE
    load, calls = linear(CARD_20, overrides={2 * FLOOR: 17.49})  # predicts 67125, floored to 65536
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
