"""Linear-time checks as a growth ratio (twin of mods/guard/tests/growth.ts): an absolute bound fails on a slow machine
and passes quadratic code on a fast one; the ratio of two sizes holds on any machine. A shape builds its crafted text at
`size` times its full repeat counts. Scale 1 = BASE of full, fastest of three; scale `factor`, fastest of two: a pause
for garbage collection is no growth. Linear = factor; fails at growth_bound(factor). Default factor 4; a shape whose
quadratic code shows under about 12 at 4 uses 8: a scale-1 time slowed by load cannot pull it under the bound."""
import gc
import time

GROWTH_BOUND = 6  # at factor 4
BASE = 1 / 8
RETRIES = 3  # re-measures while at or over the bound: one was not enough under parallel root runs (j482)
FLOOR_SECONDS = 0.02  # as growth.ts (20 ms); a scale-1 time under this is mostly noise: the size doubles until over it, up to full


def growth_bound(factor=4):
    """The bound at a factor: GROWTH_BOUND at 4, in proportion to linear growth (= factor)."""
    return GROWTH_BOUND * factor / 4


def times(text, count):
    """text repeated count times, count truncated as JS String.repeat does: the shapes read as in growth.ts."""
    return text * int(count)


def _fastest(text, judge, rounds, clock):
    """Collector off while timed, as timeit: in pytest's large heap each full collection costs the heap, and a larger
    input triggers more of them (pi models run: x6.0 in pytest, x4.0 alone)."""
    best = float('inf')
    for _ in range(rounds):
        gc.disable()
        try:
            started = clock()
            judge(text)
            best = min(best, clock() - started)
        finally:
            gc.enable()
    return best


def growth(shape, judge, factor=4, clock=time.perf_counter):
    """time(scale factor) / time(scale 1) for one shape: (single, scaled, ratio). At or over growth_bound(factor),
    both scales measured again at the same size, up to RETRIES times, each one's fastest time kept, then one ratio:
    noise only adds time, so the lower of two ratios would favour a slow scale-1 time (parallel load hit x6.26 on linear
    code); quadratic code stays over the bound on every retry. clock: seconds, injected by tests/test_growth.py."""
    size = BASE
    single = _fastest(shape(size), judge, 3, clock)
    while single < FLOOR_SECONDS and size < 1:
        size *= 2
        single = _fastest(shape(size), judge, 3, clock)
    scaled = _fastest(shape(factor * size), judge, 2, clock)
    for _ in range(RETRIES):
        if scaled / single < growth_bound(factor):
            break
        single = min(single, _fastest(shape(size), judge, 3, clock))
        scaled = min(scaled, _fastest(shape(factor * size), judge, 2, clock))
    return single, scaled, scaled / single
