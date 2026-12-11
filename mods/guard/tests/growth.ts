// Linear-time checks as a growth ratio (twin of tests/growth.py): an absolute bound fails on a slow runner (the plugin
// runner is 10-30x slower than node) and passes quadratic code on a fast machine; the ratio of two sizes holds on any
// machine. A shape builds its crafted text at `size` times its full repeat counts. Scale 1 = BASE of full, fastest of
// three; scale `factor`, fastest of two: a pause for garbage collection is no growth. Linear = factor; fails at
// growthBound(factor). Default factor 4; a shape whose quadratic code shows under about 12 at 4 uses 8: a scale-1 time
// slowed by load cannot pull it under the bound. Each test has 5000 ms in the runner: the scaled run stays well under.
export const GROWTH_BOUND = 6 // at factor 4
const BASE = 1 / 8
const FLOOR_MS = 20 // a scale-1 time under this is mostly noise (5 ms: a [ run in backups/ hit 6x): size doubles, up to full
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

// time(scale factor) / time(scale 1) for one shape. At or over growthBound(factor), both scales measured once more at
// the same size and each one's fastest time kept, then one ratio: noise only adds time, so the lower of two ratios
// would favour a slow scale-1 time (parallel load hit x6.26 on linear code). now: ms, injected by growth.test.ts.
export const growth = async (
  shape: Shape,
  judge: Judge,
  factor = 4,
  now: () => number = () => performance.now(),
): Promise<number> => {
  let size = BASE
  let single = await fastest(shape(size), judge, 3, now)
  while (single < FLOOR_MS && size < 1) {
    size *= 2
    single = await fastest(shape(size), judge, 3, now)
  }
  let scaled = await fastest(shape(factor * size), judge, 2, now)
  if (scaled / single >= growthBound(factor)) {
    single = Math.min(single, await fastest(shape(size), judge, 3, now))
    scaled = Math.min(scaled, await fastest(shape(factor * size), judge, 2, now))
  }
  return scaled / single
}
