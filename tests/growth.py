"""Linear-time checks as a growth ratio (j452; twin of mods/guard/tests/growth.ts): an absolute bound fails on a slow
machine and passes quadratic code on a fast one (j441); the ratio of two sizes holds on any machine. A shape builds its
crafted text at `size` times its full repeat counts. Scale 1 = BASE of full, fastest of three; scale 4, fastest of two
(j441 M2: three took 59.5 s on quadratic code): a pause for garbage collection is no growth. Linear = 4x."""
import gc
import time

GROWTH_BOUND = 6
BASE = 1 / 8
FLOOR_SECONDS = 0.02  # as growth.ts (20 ms); a scale-1 time under this is mostly noise: the size doubles until over it, up to full


def times(text, count):
    """text repeated count times, count truncated as JS String.repeat does: the shapes read as in growth.ts."""
    return text * int(count)


def _fastest(text, judge, rounds):
    """Collector off while timed, as timeit: in pytest's large heap each full collection costs the heap, and a larger
    input triggers more of them (pi models run: x6.0 in pytest, x4.0 alone)."""
    best = float('inf')
    for _ in range(rounds):
        gc.disable()
        try:
            started = time.perf_counter()
            judge(text)
            best = min(best, time.perf_counter() - started)
        finally:
            gc.enable()
    return best


def _measured(shape, judge):
    size = BASE
    single = _fastest(shape(size), judge, 3)
    while single < FLOOR_SECONDS and size < 1:
        size *= 2
        single = _fastest(shape(size), judge, 3)
    quadruple = _fastest(shape(4 * size), judge, 2)
    return single, quadruple, quadruple / single


def growth(shape, judge):
    """time(scale 4) / time(scale 1) for one shape: (single, quadruple, ratio). At or over GROWTH_BOUND, measured once
    more and the lower kept: load from parallel workers hit x6.26 once on linear code; quadratic code fails both."""
    first = _measured(shape, judge)
    if first[2] < GROWTH_BOUND:
        return first
    return min(first, _measured(shape, judge), key=lambda measured: measured[2])
