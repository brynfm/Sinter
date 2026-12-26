"""tests/growth.py on a fake clock: a judge costs a*n + b*n^2 fake seconds for n characters, times a load factor per
call, so each measurement is exact and the test takes no real time."""
import time

import pytest

import cpu_clock
import growth

A, B = 1e-4, 7.65e-8  # at n = 1000: a*n = 0.1 s, b*n^2 = 0.0765 s -> quadratic share gives x9.2 at factor 4 (as BASE)


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.lengths = []  # n of each judged text, in order

    def judge(self, cost, load):
        def judged(text):
            self.lengths.append(len(text))
            self.now += cost(len(text)) * load(len(self.lengths), len(text))
        return judged


@pytest.fixture
def clock():
    return FakeClock()


def measured(clock, cost, load, factor=4):
    return growth.growth(shape, clock.judge(cost, load), factor, lambda: clock.now, lambda: clock.now)


def shape(size):
    return 'x' * int(8000 * size)  # scale 1 = 1000 characters: over the floor, no doubling


PAIR = [4000, 1000, 4000]  # one measurement after the floor loop: scaled, scale 1, scaled
PASSED = PAIR[:2]  # under the bound: a second scaled run can only lower the ratio, never change the answer


def mixed(n):
    return A * n + B * n * n


def linear(n):
    return A * n


def test_a_slow_scale_one_on_the_second_measurement_does_not_pass_quadratic_code(clock):
    """Calls 1-3 scale 1 (floor), 4-6 scaled, scale 1, scaled (x9.2: measured again), then everything under load x1.55
    but the scaled runs: the lower of two ratios (x5.94) would pass; the fastest time per scale keeps x9.2."""
    load = lambda call, n: 1.55 if call > 6 and n == 1000 else 1.0
    single, scaled, ratio = measured(clock, mixed, load)
    assert ratio == pytest.approx(9.2, abs=0.01) and ratio >= growth.GROWTH_BOUND, (single, scaled)


def test_a_slow_scaled_run_on_linear_code_is_measured_again(clock):
    """Calls 4 and 6 (scale 4) under load x1.57: x6.28, at the bound; measured again, linear code shows x4."""
    load = lambda call, n: 1.57 if call in (4, 6) else 1.0
    single, scaled, ratio = measured(clock, linear, load)
    assert ratio == pytest.approx(4.0, rel=1e-6), (single, scaled)
    assert clock.lengths == [1000] * 3 + PAIR + PASSED


def test_load_on_the_first_two_scaled_pairs_is_measured_again_until_it_clears(clock):
    """Calls 4, 6, 7 and 9 (every scaled run of two measurements) under load x1.6: x6.4 twice; a third measurement
    shows x4 (j482: parallel root runs hit x6.24-x6.59 on linear code after one retry)."""
    load = lambda call, n: 1.6 if call in (4, 6, 7, 9) else 1.0
    single, scaled, ratio = measured(clock, linear, load)
    assert ratio == pytest.approx(4.0, rel=1e-6), (single, scaled)
    assert clock.lengths == [1000] * 3 + PAIR * 2 + PASSED


def test_quadratic_code_stays_over_the_bound_after_every_retry(clock):
    """No load: x9.2 each time; measured RETRIES more times, then reported over the bound."""
    single, scaled, ratio = measured(clock, mixed, lambda call, n: 1.0)
    assert ratio == pytest.approx(9.2, abs=0.01), (single, scaled)
    assert clock.lengths == [1000] * 3 + PAIR * (1 + growth.RETRIES)


def test_the_second_measurement_reuses_the_size_after_the_floor_doubling(clock):
    """Scale 1 at BASE costs 0.006 s, under the 0.02 s floor: doubled twice to 0.024 s, then both measurements there."""
    cost = lambda n: 6e-6 * n
    load = lambda call, n: 1.6 if call in (10, 12) else 1.0  # first scaled runs (n = 16000) under load: measured again
    single, scaled, ratio = measured(clock, cost, load)
    assert clock.lengths == [1000] * 3 + [2000] * 3 + [4000] * 3 + [16000, 4000, 16000] + [16000, 4000]
    assert ratio == pytest.approx(4.0, rel=1e-6), (single, scaled)


def test_a_larger_factor_scales_the_run_and_the_bound(clock):
    assert growth.growth_bound() == growth.GROWTH_BOUND and growth.growth_bound(8) == 2 * growth.GROWTH_BOUND
    single, scaled, ratio = measured(clock, linear, lambda call, n: 1.0, 8)
    assert ratio == pytest.approx(8.0, rel=1e-6) and clock.lengths == [1000] * 3 + [8000, 1000], (single, scaled)
    clock.lengths.clear()
    single, scaled, ratio = measured(clock, mixed, lambda call, n: 1.0, 8)
    assert ratio >= growth.growth_bound(8), (single, scaled)  # x9.2 at 4 -> about x32 at 8


def test_the_floor_doubling_stops_before_a_scaled_text_would_reach_the_cap(clock):
    """Scale 1 at BASE costs 0.006 s: doubled once to 2000 characters; the next doubling's scaled text (16000) reaches
    the cap 12000."""
    single, scaled, ratio = growth.growth(shape, clock.judge(lambda n: 6e-6 * n, lambda call, n: 1.0), 4,
                                          lambda: clock.now, lambda: clock.now, max_length=12000)
    assert clock.lengths == [1000] * 3 + [2000] * 3 + [8000, 2000]
    assert ratio == pytest.approx(4.0, rel=1e-6), (single, scaled)


def test_only_a_heavy_judge_is_measured_on_less_than_the_base(clock):
    """Started at a quarter of BASE: 250 characters at 1 ms each are heavy and stay; at 0.1 ms the size doubles to BASE."""
    start = growth.BASE / 4
    for cost, lengths in ((1e-3, [250] * 3 + [1000, 250]), (1e-4, [250] * 3 + [500] * 3 + [1000] * 3 + PASSED)):
        clock.lengths.clear()
        growth.growth(shape, clock.judge(lambda n: cost * n, lambda call, n: 1.0), 4, lambda: clock.now,
                      lambda: clock.now, base=start)
        assert clock.lengths == lengths


def test_a_scaled_text_at_or_over_the_cap_is_an_error_never_a_timing(clock):
    with pytest.raises(ValueError, match='4000 characters.*cap 4000'):
        growth.growth(shape, clock.judge(linear, lambda call, n: 1.0), 4, lambda: clock.now, lambda: clock.now,
                      max_length=4000)
    assert all(n < 4000 for n in clock.lengths), clock.lengths


def test_the_default_clock_ignores_sleep():
    started = cpu_clock.thread_seconds()
    time.sleep(0.2)
    assert cpu_clock.thread_seconds() - started < 0.1


def test_a_sleeping_judge_is_refused():
    with pytest.raises(ValueError, match='waits or spawns'):
        growth.growth(shape, lambda text: time.sleep(0.05))


def test_a_busy_judge_starved_by_load_is_not_refused():
    cpu, wall = [0.0], [0.0]

    def judged(text):  # 0.1 ms per character of CPU, a hundred times that on the wall: under 2% of it
        cpu[0] += 1e-4 * len(text)
        wall[0] += 1e-2 * len(text)

    assert growth.growth(shape, judged, 4, lambda: cpu[0], lambda: wall[0])[2] == pytest.approx(4.0)


def test_the_clock_is_called_before_the_first_timed_round():
    calls, cpu, wall = [], [0.0], [0.0]

    def clock():
        if not calls:
            wall[0] += 100.0  # calibration
        calls.append(None)
        return cpu[0]

    def judged(text):
        assert calls, 'timed before the clock was warm'
        cpu[0] += 1e-7 * len(text)
        wall[0] += 1e-7 * len(text)

    assert growth.growth(shape, judged, 4, clock, lambda: wall[0])[2] == pytest.approx(4.0)
