import { describe, expect, test } from 'claude-code/testing'
import { GROWTH_BOUND, growth, growthBound, type Shape } from './growth.ts'

// growth.ts on a fake clock: a judge costs a*n + b*n^2 fake ms for n characters, times a load factor per call, so each
// measurement is exact and takes no real time. Twin of tests/test_growth.py.
const A = 0.1
const B = 7.65e-5 // at n = 1000: a*n = 100 ms, b*n^2 = 76.5 ms -> quadratic share gives x9.2 at factor 4 (as BASE)
type Cost = (n: number) => number
type Load = (call: number, n: number) => number
const shape: Shape = size => 'x'.repeat(8000 * size) // scale 1 = 1000 characters: over the floor, no doubling
const mixed: Cost = n => A * n + B * n * n
const linear: Cost = n => A * n
const steady: Load = () => 1

// judge(cost, load) for one text costs cost(n) * load(call, n) on the fake clock `now`; lengths: n of each call
const fakeClock = () => {
  let now = 0
  const lengths: number[] = []
  const judge = (cost: Cost, load: Load) => (text: string) => {
    lengths.push(text.length)
    now += cost(text.length) * load(lengths.length, text.length)
  }
  return { judge, lengths, now: () => now }
}

describe('growth.ts (j441 final review I1): a second measurement keeps the fastest time per scale', () => {
  test('a slow scale 1 on the second measurement does not pass quadratic code', async () => {
    // calls 1-3 scale 1 (floor), 4-6 scaled, scale 1, scaled (x9.2: measured again), then every scale 1 under load x1.55:
    // the lower of two ratios (x5.94) would pass; the fastest time per scale keeps x9.2
    const clock = fakeClock()
    const ratio = await growth(shape, clock.judge(mixed, (call, n) => (call > 6 && n === 1000 ? 1.55 : 1)), 4, clock.now)
    expect(Math.abs(ratio - 9.2)).toBeLessThan(0.01)
    expect(ratio).toBeGreaterThanOrEqual(GROWTH_BOUND)
  })
  test('a slow scaled run on linear code is measured again', async () => {
    const clock = fakeClock()
    const ratio = await growth(shape, clock.judge(linear, call => (call === 4 || call === 6 ? 1.57 : 1)), 4, clock.now)
    expect(Math.abs(ratio - 4)).toBeLessThan(1e-6)
    expect(clock.lengths).toEqual([1000, 1000, 1000, 4000, 1000, 4000, 4000, 1000, 4000])
  })
  test('the second measurement reuses the size after the floor doubling', async () => {
    // scale 1 at BASE costs 6 ms, under the 20 ms floor: doubled twice to 24 ms; the first scaled runs under load
    const clock = fakeClock()
    const load: Load = call => (call === 10 || call === 12 ? 1.6 : 1)
    const ratio = await growth(shape, clock.judge(n => 0.006 * n, load), 4, clock.now)
    const runs = (n: number, count: number) => Array<number>(count).fill(n)
    expect(clock.lengths).toEqual([
      ...runs(1000, 3), ...runs(2000, 3), ...runs(4000, 3), 16000, 4000, 16000, 16000, 4000, 16000,
    ])
    expect(Math.abs(ratio - 4)).toBeLessThan(1e-6)
  })
  test('a larger factor scales the run and the bound', async () => {
    expect(growthBound()).toBe(GROWTH_BOUND)
    expect(growthBound(8)).toBe(2 * GROWTH_BOUND)
    const clock = fakeClock()
    expect(Math.abs((await growth(shape, clock.judge(linear, steady), 8, clock.now)) - 8)).toBeLessThan(1e-6)
    expect(clock.lengths).toEqual([1000, 1000, 1000, 8000, 1000, 8000])
    // x9.2 at factor 4 -> about x32 at 8
    expect(await growth(shape, clock.judge(mixed, steady), 8, clock.now)).toBeGreaterThanOrEqual(growthBound(8))
  })
})

describe('growth.ts (j509 FR-M9): CPU load on two measurements of linear code', () => {
  test('a third measurement keeps the fastest times; quadratic code still fails', async () => {
    // scale 1 = 30 ms, over the floor; both scaled runs of the first two measurements slowed x1.6 (x6.4 each)
    const slowScaled: Load = (call, n) => (call <= 9 && n === 4000 ? 1.6 : 1)
    const clock = fakeClock()
    expect(Math.abs((await growth(shape, clock.judge(n => 0.03 * n, slowScaled), 4, clock.now)) - 4)).toBeLessThan(1e-6)
    expect(clock.lengths.length).toBe(12)
    const again = fakeClock()
    expect(await growth(shape, again.judge(mixed, steady), 4, again.now)).toBeGreaterThanOrEqual(GROWTH_BOUND)
  })
  test('no third measurement starts when its share of the time would pass the limit', async () => {
    const clock = fakeClock()
    const heavy: Cost = n => 0.5 * n // scale 1 = 500 ms: the floor and one measurement (scaled runs x8) cost 10000 fake ms
    await growth(shape, clock.judge(heavy, (call, n) => (n === 4000 ? 2 : 1)), 4, clock.now)
    expect(clock.lengths.length).toBe(9)
  })
})

describe('growth.ts: a length cap keeps every timed text under it', () => {
  test('the floor doubling stops before a scaled text would reach the cap', async () => {
    // scale 1 at BASE costs 6 ms: doubled once to 2000 characters; the next one's scaled text (16000) reaches 12000
    const clock = fakeClock()
    const ratio = await growth(shape, clock.judge(n => 0.006 * n, steady), 4, clock.now, 12000)
    expect(clock.lengths).toEqual([1000, 1000, 1000, 2000, 2000, 2000, 8000, 2000, 8000])
    expect(Math.abs(ratio - 4)).toBeLessThan(1e-6)
  })
  test('a scaled text at or over the cap is an error, never a timing', async () => {
    const clock = fakeClock()
    let said = ''
    try {
      await growth(shape, clock.judge(linear, steady), 4, clock.now, 4000)
    } catch (error) {
      said = String(error)
    }
    expect(said).toContain('4000 characters')
    expect(said).toContain('cap 4000')
    expect(clock.lengths.every(n => n < 4000)).toBe(true)
  })
})
