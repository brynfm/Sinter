// Linear-time checks as a growth ratio (j452): an absolute bound fails on a slow runner (the plugin runner is 10-30x
// slower than node) and passes quadratic code on a fast machine (j441); the ratio of two sizes holds on any machine.
// A shape builds its crafted text at `size` times its full repeat counts. Scale 1 = BASE of full, fastest of three;
// scale 4, fastest of two (j441 M2: three took 59.5 s on quadratic code): a pause for garbage collection is no growth.
// Linear = 4x; GROWTH_BOUND fails. Scale 4 = half of full: about 1.5 s or less in the runner (5000 ms per test).
export const GROWTH_BOUND = 6
const BASE = 1 / 8
const FLOOR_MS = 20 // a scale-1 time under this is mostly noise (5 ms: a [ run in backups/ hit 6x): size doubles, up to full
export type Shape = (size: number) => string

const fastest = async (text: string, judge: (text: string) => unknown, rounds: number): Promise<number> => {
  let best = Infinity
  for (let round = 0; round < rounds; round++) {
    const started = performance.now()
    await judge(text)
    best = Math.min(best, performance.now() - started)
  }
  return best
}

const measured = async (shape: Shape, judge: (text: string) => unknown): Promise<number> => {
  let size = BASE
  let once = await fastest(shape(size), judge, 3)
  while (once < FLOOR_MS && size < 1) {
    size *= 2
    once = await fastest(shape(size), judge, 3)
  }
  return (await fastest(shape(4 * size), judge, 2)) / once
}

// time(scale 4) / time(scale 1) for one shape. At or over GROWTH_BOUND, measured once more and the lower kept: load
// from parallel work hit x6.26 once on linear code (Python twin); quadratic code fails both.
export const growth = async (shape: Shape, judge: (text: string) => unknown): Promise<number> => {
  const first = await measured(shape, judge)
  return first < GROWTH_BOUND ? first : Math.min(first, await measured(shape, judge))
}
