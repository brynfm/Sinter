"""Linear-time checks as a growth ratio (twin of mods/guard/tests/growth.ts): an absolute bound fails on a slow machine
and passes quadratic code on a fast one; the ratio of two sizes holds on any machine. A shape builds its crafted text at
`size` times its full repeat counts. Scale 1 = BASE of full, fastest of three; scale `factor`, fastest of two: a pause
for garbage collection is no growth. Timed in CPU seconds of this thread (cpu_clock): load on the machine is no
growth either; a judge that waits or spawns needs clock=time.perf_counter. Linear = factor; fails at growth_bound(factor). Default factor 4; a shape whose
quadratic code shows under about 12 at 4 uses 8: a scale-1 time slowed by load cannot pull it under the bound."""
import gc
import time

import cpu_clock

GROWTH_BOUND = 6  # at factor 4
BASE = 1 / 8
# A judge waits, so the CPU clock cannot time it: almost no CPU at all AND a small share of wall. Share alone would refuse
# a busy judge starved by load (testing runs below normal priority).
CPU_SHARE, IDLE_SECONDS = 0.02, 0.001
RETRIES = 3  # re-measures while at or over the bound: one was not enough under parallel root runs (j482)
HEAVY_SECONDS = 0.2  # below BASE a scale-1 time under this doubles too: only a judge this slow is measured on less
FLOOR_SECONDS = 0.02  # as growth.ts (20 ms); a scale-1 time under this is mostly noise: the size doubles until over it, up to full


def growth_bound(factor=4):
    """The bound at a factor: GROWTH_BOUND at 4, in proportion to linear growth (= factor)."""
    return GROWTH_BOUND * factor / 4


def times(text, count):
    """text repeated count times, count truncated as JS String.repeat does: the shapes read as in growth.ts."""
    return text * int(count)


def _fastest(text, judge, rounds, clock, wall):
    """Collector off while timed, as timeit: in pytest's large heap each full collection costs the heap, and a larger
    input triggers more of them (pi models run: x6.0 in pytest, x4.0 alone)."""
    best = float('inf')
    for _ in range(rounds):
        gc.disable()
        try:
            began, started = wall(), clock()
            judge(text)
            spent, waited = clock() - started, wall() - began
        finally:
            gc.enable()
        if spent < IDLE_SECONDS and spent < CPU_SHARE * waited:
            raise ValueError('judge waits or spawns: pass clock=time.perf_counter')
        best = min(best, spent)
    return best


def growth(shape, judge, factor=4, clock=cpu_clock.thread_seconds, wall=time.perf_counter, max_length=None, base=BASE):
    """time(scale factor) / time(scale 1) for one shape: (single, scaled, ratio). At or over growth_bound(factor),
    both scales measured again at the same size, up to RETRIES times, each one's fastest time kept, then one ratio:
    noise only adds time, so the lower of two ratios would favour a slow scale-1 time (parallel load hit x6.26 on linear
    code); quadratic code stays over the bound on every retry. Order per measurement: scaled, scale 1, scaled, so a
    change in the machine's speed falls on both; the last only while at or over the bound: it can only lower the ratio. clock, wall: seconds, injected by tests/test_growth.py. max_length:
    every timed text stays under it (a guard's unread-refusal line: a text over it times the refusal, not the
    judgement); the floor doubling stops below it, a scaled text at or over it at base raises. base: where scale 1
    starts; under BASE only a judge slower than HEAVY_SECONDS stays there. A judge that stops at a time limit needs that
    limit off, or a slow scaled run passes as cut short."""
    size = base
    scaled_length = len(shape(factor * size))
    if max_length is not None and scaled_length >= max_length:
        raise ValueError(f'growth: scaled text {scaled_length} characters, at or over the cap {max_length}: '
                         'shrink the shape')

    def under_cap(next_size):
        return max_length is None or len(shape(factor * next_size)) < max_length
    clock()  # the first call calibrates (cpu_clock): never inside a timed round
    single = _fastest(shape(size), judge, 3, clock, wall)
    while single < (HEAVY_SECONDS if size < BASE else FLOOR_SECONDS) and size < 1 and under_cap(size * 2):
        size *= 2
        single = _fastest(shape(size), judge, 3, clock, wall)
    small, big = shape(size), shape(factor * size)

    def interleaved(single):
        first = _fastest(big, judge, 1, clock, wall)
        single = min(single, _fastest(small, judge, 1, clock, wall))
        if first / single < growth_bound(factor):
            return single, first
        return single, min(first, _fastest(big, judge, 1, clock, wall))

    single, scaled = interleaved(single)
    for _ in range(RETRIES):
        if scaled / single < growth_bound(factor):
            break
        single, again = interleaved(single)
        scaled = min(scaled, again)
    return single, scaled, scaled / single
