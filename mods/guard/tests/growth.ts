// Linear-time checks as a growth ratio (twin of tests/growth.py): an absolute bound fails on a slow runner (the plugin
// runner is 10-30x slower than node) and passes quadratic code on a fast machine; the ratio of two sizes holds on any
// machine. A shape builds its crafted text at `size` times its full repeat counts. Scale 1 = BASE of full, fastest of
// three; scale `factor` once, again while at or over the bound: a pause for garbage collection is no growth.
// Linear = factor; fails at growthBound(factor). Default factor 4; a shape whose quadratic code shows under about 12 at
// 4 uses 8: a scale-1 time slowed by load cannot pull it under the bound. Each test has 5000 ms in the runner: the
// scaled run stays well under.
// Timed on the wall clock, unlike growth.py (CPU time): the plugin runner has no `process`, so no CPU clock.
export const GROWTH_BOUND = 6 // at factor 4
const BASE = 1 / 8
const FLOOR_MS = 20 // a scale-1 time under this is mostly noise (5 ms: a [ run in backups/ hit 6x): size doubles, up to full
// Load can slow the scaled runs again and again: measured again while the next one fits under this (the runner gives
// each test 5000 ms). Slow code stays over the bound each time.
const TIME_LIMIT_MS = 3500
const MEASURES_MAX = 10
export type Shape = (size: number) => string
type Judge = (text: string) => unknown

// The bound at a factor: GROWTH_BOUND at 4, in proportion to linear growth (= factor).
export const growthBound = (factor = 4): number => (GROWTH_BOUND * factor) / 4

const fastest = async (text: string, judge: Judge, rounds: number, now: () => number): Promise<number> => {
  let best = Infinity
  for (let round = 0; round < rounds; round++) {
    const started = now()
    await judge(text)
    best = Math.min(best, now() - started)
  }
  return best
}

// time(scale factor) / time(scale 1) for one shape. At or over growthBound(factor), both scales measured again (up to
// MEASURES_MAX in all, TIME_LIMIT_MS) at the same size and each one's fastest time kept, then one ratio: noise only
// adds time, so the lower of two ratios would favour a slow scale-1 time (parallel load hit x6.26 on linear code). now:
// ms, injected by growth.test.ts.
// maxLength: every timed text stays under it (a guard's unread-refusal line: a text over it times the refusal, not the
// judgement); the floor doubling stops below it, a scaled text at or over it at BASE throws.
export const growth = async (
  shape: Shape,
  judge: Judge,
  factor = 4,
  now: () => number = () => performance.now(),
  maxLength?: number,
): Promise<number> => {
  const started = now()
  let size = BASE
  const scaledLength = shape(factor * size).length
  if (maxLength !== undefined && scaledLength >= maxLength) {
    throw new Error(`growth: scaled text ${scaledLength} characters, at or over the cap ${maxLength}: shrink the shape`)
  }
  const underCap = (next: number) => maxLength === undefined || shape(factor * next).length < maxLength
  let single = await fastest(shape(size), judge, 3, now)
  while (single < FLOOR_MS && size < 1 && underCap(size * 2)) {
    size *= 2
    single = await fastest(shape(size), judge, 3, now)
  }
  const small = shape(size)
  const big = shape(factor * size)
  // scaled, scale 1, scaled: a change in the machine's speed falls on both; the last can only lower the ratio
  const interleaved = async (): Promise<number> => {
    const first = await fastest(big, judge, 1, now)
    single = Math.min(single, await fastest(small, judge, 1, now))
    if (first / single < growthBound(factor)) return first
    return Math.min(first, await fastest(big, judge, 1, now))
  }
  let scaled = await interleaved()
  for (let measures = 1; measures < MEASURES_MAX && scaled / single >= growthBound(factor); measures++) {
    const spent = now() - started
    if (measures > 1 && spent + spent / measures > TIME_LIMIT_MS) break // the second always; more while they fit
    const again = await interleaved()
    scaled = Math.min(scaled, again)
  }
  return scaled / single
}
