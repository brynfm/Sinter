import { expect } from 'claude-code/testing'
import { test, MIN, session, board, stalled, quiet, OFF, engine, START } from './world.ts'
import type { World } from './world.ts'

// The user, 2026-10-23: one heartbeat. A /loop tick in the coordinator while this mod beats ends its /loop: the mod
// deletes the job itself (CronList, CronDelete) and tells the model once. Where it cannot, the model is told to end it at
// most once an hour and every other tick is dropped with one short line (j78: a notice a tick flooded the user's panel).
// Where the mod is not the heartbeat, the /loop is.
const LOOP_TICK = 'Heartbeat: coordinator.md §7.'
const scheduled = (text: string) =>
  ({ text, wait: false, origin: { kind: 'scheduled-trigger' }, isMeta: true }) as never

test('a /loop heartbeat tick while the mod beats: the mod deletes the /loop job itself and tells the model once', OFF, async ($, on) => {
  const w = engine(on, { board: quiet, crons: [{ id: 'c1', prompt: LOOP_TICK }, { id: 'c2', prompt: 'Run the nightly report.' }] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  const first = await $.prompt.submit(scheduled(LOOP_TICK)) as { drop?: string }
  expect(first.drop).toBeUndefined()
  expect(w.world.crons).toEqual([{ id: 'c2', prompt: 'Run the nightly report.' }])
  expect(w.toolRuns).toEqual(['CronList', 'CronDelete'])
  expect(w.prompts.length).toBe(1)
  expect(w.prompts[0]).toContain("The coordinator mod ended this session's /loop heartbeat")
  expect(w.prompts[0]).not.toContain('CronDelete on')
})

test('a /loop tick the mod cannot end: told once an hour, the ticks between dropped with one short line', OFF, async ($, on) => {
  // No line: the screen-share looks rest (D-F5), so the long advance runs few timers.
  const w = engine(on, { board: quiet, hereLine: '' }) // no cron tools: the mod cannot end the job
  const told = () => w.prompts.filter(p => p.includes('End this /loop now (CronList, then CronDelete'))
  await $.session.start(START)
  await w.clock.advance(10_000)
  await $.prompt.submit(scheduled(LOOP_TICK))
  expect(told().length).toBe(1)
  await w.clock.advance(10 * MIN)
  const second = await $.prompt.submit(scheduled(LOOP_TICK)) as { drop?: string }
  await w.clock.advance(10 * MIN)
  const third = await $.prompt.submit(scheduled(LOOP_TICK)) as { drop?: string }
  expect(second.drop).toBe('Heartbeat tick dropped.')
  expect(third.drop).toBe('Heartbeat tick dropped.')
  expect(told().length).toBe(1)
  expect(w.prompts).not.toContain(LOOP_TICK)
  await w.clock.advance(41 * MIN) // an hour after the model was told
  await $.prompt.submit(scheduled(LOOP_TICK))
  expect(told().length).toBe(2)
})

test('ticks queued or overlapping after the mod ended the /loop: one model turn, each stray dropped, no hold', OFF, async ($, on) => {
  const w = engine(on, { board: quiet, crons: [{ id: 'c1', prompt: LOOP_TICK }] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  const both = await Promise.all([$.prompt.submit(scheduled(LOOP_TICK)), $.prompt.submit(scheduled(LOOP_TICK))]) as { drop?: string }[]
  expect(w.prompts.length).toBe(1)
  expect(w.prompts[0]).toContain("The coordinator mod ended this session's /loop heartbeat")
  expect(both.map(r => r.drop).filter(d => d !== undefined)).toEqual(['Heartbeat tick dropped.'])
  await w.clock.advance(MIN) // a /loop made again: ended at its first tick, no hour's hold
  w.world.crons = [{ id: 'c3', prompt: LOOP_TICK }]
  await $.prompt.submit(scheduled(LOOP_TICK))
  expect(w.world.crons).toEqual([])
  expect(w.prompts.length).toBe(2)
  expect(w.prompts.some(p => p.includes('End this /loop now'))).toBe(false)
})

test('no bare tick job (a cron that only contains the tick, another cron): none deleted, the tick dropped, the model not told', OFF, async ($, on) => {
  const crons = [{ id: 'c1', prompt: `${LOOP_TICK} Then the nightly report.` }, { id: 'c2', prompt: 'Run the nightly report.' }]
  const w = engine(on, { board: quiet, crons: [...crons] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  const tick = await $.prompt.submit(scheduled(LOOP_TICK)) as { drop?: string }
  expect(tick.drop).toBe('Heartbeat tick dropped.')
  expect(w.world.crons).toEqual(crons)
  expect(w.prompts).toEqual([])
})

for (const [name, world] of [['CronList failing', { cronListError: true }], ['CronList answering no job list', { cronListNoJobs: true }],['CronDelete failing after the first of two jobs', { cronDeleteFails: ['c2'] }]] as const) {
  test(`${name}: the model is told to end it`, OFF, async ($, on) => {
    const w = engine(on, { board: quiet, crons: [{ id: 'c1', prompt: LOOP_TICK }, { id: 'c2', prompt: LOOP_TICK }], ...world } as World)
    await $.session.start(START)
    await w.clock.advance(10_000)
    await $.prompt.submit(scheduled(LOOP_TICK))
    expect(w.prompts.filter(p => p.includes('End this /loop now (CronList, then CronDelete')).length).toBe(1)
    if ('cronDeleteFails' in world) expect(w.world.crons).toEqual([{ id: 'c2', prompt: LOOP_TICK }])
  })
}

test('overlapping ticks the mod cannot end: the model is told once, the second tick dropped (j78 N-1)', OFF, async ($, on) => {
  const w = engine(on, { board: quiet, crons: [{ id: 'c1', prompt: LOOP_TICK }], cronCheck: 'ask' })
  await $.session.start(START)
  await w.clock.advance(10_000)
  const both = await Promise.all([$.prompt.submit(scheduled(LOOP_TICK)), $.prompt.submit(scheduled(LOOP_TICK))]) as { drop?: string }[]
  expect(w.prompts.filter(p => p.includes('End this /loop now (CronList, then CronDelete')).length).toBe(1)
  expect(both.map(r => r.drop).filter(d => d !== undefined)).toEqual(['Heartbeat tick dropped.'])
})

test('a cron call that never answers (a dialog at call time): given up after a while, the model is told', OFF, async ($, on) => {
  const w = engine(on, { board: quiet, crons: [{ id: 'c1', prompt: LOOP_TICK }], cronHang: true })
  await $.session.start(START)
  await w.clock.advance(10_000)
  const tick = $.prompt.submit(scheduled(LOOP_TICK))
  await w.clock.advance(15_000)
  await tick
  expect(w.prompts.filter(p => p.includes('End this /loop now (CronList, then CronDelete')).length).toBe(1)
  w.releaseCron() // nothing left pending past the test (ledger f1)
  await w.clock.advance(0)
})

test('a cron permission that would ask the user: the mod deletes nothing and opens no dialog, the model is told', OFF, async ($, on) => {
  const w = engine(on, { board: quiet, crons: [{ id: 'c1', prompt: LOOP_TICK }], cronCheck: 'ask' })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await $.prompt.submit(scheduled(LOOP_TICK))
  expect(w.toolRuns).toEqual([])
  expect(w.world.crons).toEqual([{ id: 'c1', prompt: LOOP_TICK }])
  expect(w.prompts[0]).toContain('End this /loop now (CronList, then CronDelete')
})

test('a /loop tick goes on where the mod is not the heartbeat: not the coordinator, or its board read failing', OFF, async ($, on) => {
  const world: World = { board: () => board([], false) }
  const w = engine(on, world)
  await $.session.start(START)
  await w.clock.advance(10_000)
  await $.prompt.submit(scheduled(LOOP_TICK))
  expect(w.prompts).toEqual([LOOP_TICK])
})

test('a /loop tick goes on once the board read has failed five minutes', OFF, async ($, on) => {
  const world: World = { board: quiet }
  const w = engine(on, world)
  await $.session.start(START)
  await w.clock.advance(10_000)
  world.board = () => ({ error: 'Could not read the records.' })
  world.boardExit = 1
  await w.clock.advance(4 * MIN)
  await $.prompt.submit(scheduled(LOOP_TICK)) // read 4 min ago: still the heartbeat
  expect(w.prompts.length).toBe(1)
  expect(w.prompts[0]).not.toBe(LOOP_TICK)
  await w.clock.advance(2 * MIN)
  await $.prompt.submit(scheduled(LOOP_TICK))
  expect(w.prompts[1]).toBe(LOOP_TICK)
})

test('another scheduled prompt, a tick carrying more, or the person typing the line goes on unchanged', OFF, async ($, on) => {
  const w = engine(on, { board: quiet })
  await $.session.start(START)
  await w.clock.advance(10_000)
  const more = `${LOOP_TICK} The five-hour usage limit reset at 01:50: send each stalled session Carry on.`
  await $.prompt.submit(scheduled('Run the nightly report.'))
  await $.prompt.submit(scheduled(more))
  await $.prompt.submit({ text: LOOP_TICK, wait: false, origin: { kind: 'composer' } } as never)
  expect(w.prompts).toEqual(['Run the nightly report.', more, LOOP_TICK])
})
