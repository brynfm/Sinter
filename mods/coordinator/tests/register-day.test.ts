import { expect } from 'claude-code/testing'
import { test, NOW, MIN, PROJECT, MEMORY_KEY, DATA, ROLES, SESSIONS_PY, session, board, stuck, quiet, engine,
  START, AS_COORDINATOR, projectMode, autonomousQuiet, ROLL, ROLLED } from './world.ts'
import type { World } from './world.ts'

// j68: an autonomous project's coordinator mod rolls the day on each tick, before it reads the board. ON_OLD: the
// separate commands' path (an installed sessions.py without `tick`), where the mod decides, from the previous board.
const ON_OLD = { tickMissing: true }

test('autonomous project: each tick after the first rolls the day as the coordinator, before the board; a new day wakes once', async ($, on) => {
  const w = engine(on, { ...ON_OLD, board: autonomousQuiet, dayRoll: [ROLL] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.dayRolls()).toEqual([]) // the first tick: no board yet says the mode
  expect(w.prompts).toEqual([])
  await w.clock.advance(2 * MIN)
  expect(w.dayRolls()).toEqual([{ argv: ['python', SESSIONS_PY, 'day', 'roll', '--json'], env: AS_COORDINATOR, cwd: PROJECT }])
  expect(w.runs.filter(r => ['day', 'board'].includes(r.argv[2])).map(r => r.argv[2])).toEqual(['board', 'day', 'board'])
  expect(w.prompts).toEqual([ROLLED])
  await w.clock.advance(4 * MIN)
  expect(w.dayRolls().length).toBe(3)
  expect(w.prompts).toEqual([ROLLED])
})

// ON_OLD: on the tick path sessions.py decides (test_tick.py: an attended project, a session not the coordinator).
test('attended project: no tick rolls the day', async ($, on) => {
  const w = engine(on, { ...ON_OLD, board: () => ({ ...quiet(), ...projectMode('attended') }) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(6 * MIN)
  expect(w.boards().length).toBe(4)
  expect(w.dayRolls()).toEqual([])
  expect(w.prompts).toEqual([])
})

test('autonomous project, a session not the coordinator: no tick rolls the day', async ($, on) => {
  const w = engine(on, { ...ON_OLD, board: () => ({ ...board([], false), ...projectMode('autonomous') }) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(11 * MIN)
  expect(w.boards().length).toBe(2)
  expect(w.dayRolls()).toEqual([])
})

test('a day roll that exits with an error is noted; the tick still reads the board and writes the page', async ($, on) => {
  const w = engine(on, { ...ON_OLD, board: autonomousQuiet, dayRoll: ['Traceback: boom'], dayRollExit: 1 })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(2 * MIN)
  expect(w.dayRolls().length).toBe(1)
  expect(w.boards().length).toBe(2)
  expect(w.writes.get(DATA)).toContain('day roll failed (exit 1): Traceback: boom')
  expect(w.prompts).toEqual([])
})

test('a day roll that prints no JSON is noted; the tick still reads the board', async ($, on) => {
  const w = engine(on, { ...ON_OLD, board: autonomousQuiet, dayRoll: ['not json'] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(2 * MIN)
  expect(w.boards().length).toBe(2)
  expect(w.writes.get(DATA)).toContain('day roll failed: unreadable answer: not json')
  expect(w.prompts).toEqual([])
})

test('a day roll run that gets no answer is noted; the tick still reads the board', async ($, on) => {
  const w = engine(on, { ...ON_OLD, board: autonomousQuiet, dayRollFails: true })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(2 * MIN)
  expect(w.dayRolls().length).toBe(1)
  expect(w.boards().length).toBe(2)
  expect(w.writes.get(DATA)).toContain('day roll failed: ')
  expect(w.writes.get(DATA)).not.toContain('rollTheDay failed')
  expect(w.prompts).toEqual([])
})

test('a roll whose board read fails is told after the next good board', async ($, on) => {
  const world: World = { ...ON_OLD, board: autonomousQuiet, dayRoll: [ROLL] }
  const w = engine(on, world)
  await $.session.start(START)
  await w.clock.advance(10_000)
  world.board = () => ({ error: 'Could not read the records.' })
  world.boardExit = 1
  await w.clock.advance(2 * MIN)
  expect(w.dayRolls().length).toBe(1)
  expect(w.prompts).toEqual([])
  world.board = autonomousQuiet
  world.boardExit = 0
  await w.clock.advance(2 * MIN)
  expect(w.prompts).toEqual([ROLLED])
})

test('a roll survives a tick that fails after deciding: the next tick still wakes for it', async ($, on) => {
  // ships' new question toasts with the roll, and the notices write refused makes the notify step throw before the
  // wake and remember.
  const world: World = { ...ON_OLD, board: autonomousQuiet, dayRoll: [ROLL] }
  const w = engine(on, world)
  await $.session.start(START)
  await w.clock.advance(10_000)
  world.board = () => ({ ...stuck(), ...projectMode('autonomous') })
  world.storeSetFails = 'notices:'
  await w.clock.advance(2 * MIN)
  expect(w.dayRolls().length).toBe(1)
  expect(w.prompts.some(p => p.includes('day rolled'))).toBe(false)
  expect(w.writes.get(DATA)).toContain('the round ended early: notify failed') // the page of the failed tick itself
  world.storeSetFails = undefined
  await w.clock.advance(2 * MIN)
  expect(w.prompts.filter(p => p.includes('day rolled; the plan carried over: check it still fits')).length).toBe(1)
})

test('a round that ends before its board read keeps the last board on the page, and leaves a newer page of another chat', async ($, on) => {
  const world: World = { board: stuck }
  const w = engine(on, world)
  await $.session.start(START)
  await w.clock.advance(10_000)
  const before = w.writes.get(DATA)!
  world.existsFails = true
  await w.clock.advance(2 * MIN)
  const page = JSON.parse(w.writes.get(DATA)!.slice('window.__BOARD__ = '.length, -2))
  expect(page.error).toContain('the round ended early: agreement failed')
  expect(page.board.sessions.length).toBe(stuck().sessions.length)
  expect(page.mod.notices.length).toBeGreaterThan(0)
  const others = before.replace(/"writtenAt":"[^"]*"/, '"writtenAt":"2099-01-01T00:00:00.000Z"')
  w.writes.set(DATA, others)
  await w.clock.advance(2 * MIN)
  expect(w.writes.get(DATA)).toBe(others)
})

test('the same day id rolled twice wakes once', async ($, on) => {
  const w = engine(on, { ...ON_OLD, board: autonomousQuiet, dayRoll: [ROLL, ROLL] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(6 * MIN)
  expect(w.dayRolls().length).toBe(3)
  expect(w.prompts).toEqual([ROLLED])
})

test('memory kept under the folder name (before j187) is used once and moved to the project path', async ($, on) => {
  const told = { rolled: { day: ROLL.day, dropped: ROLL.dropped }, delivered: { dayroll: { sig: ROLL.day, at: NOW - 30 * MIN } } }
  const w = engine(on, { board: autonomousQuiet, dayRoll: [ROLL, ROLL], store: { 'memory:Acme': told } })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(6 * MIN)
  expect(w.prompts).toEqual([])
  expect(w.store.has('memory:Acme')).toBe(false)
  expect(w.store.has(MEMORY_KEY)).toBe(true)
})

test('a reload mid-day keeps the stored memory: the same day id rolled again wakes nobody', async ($, on) => {
  const told = { rolled: { day: ROLL.day, dropped: ROLL.dropped }, delivered: { dayroll: { sig: ROLL.day, at: NOW - 30 * MIN } } }
  const w = engine(on, { ...ON_OLD, board: autonomousQuiet, dayRoll: [ROLL, ROLL], store: { [MEMORY_KEY]: told } })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(6 * MIN)
  expect(w.dayRolls().length).toBe(3)
  expect(w.prompts).toEqual([])
})

// j68 D8: the coordinator keeps the project's running sessions in live.json, for `sessions.py restore` after a restart.
const LIVE = `${ROLES}/live.json`
const liveList = (w: { writes: Map<string, string> }) => JSON.parse(w.writes.get(LIVE) ?? 'null')

test('the coordinator writes live.json from the board: running sessions, then itself as coordinator, stamped now', async ($, on) => {
  const w = engine(on, { board: () => board([session('guns', { id: 'guns-full-uuid' }), session('ships', { name: null, id: 'ships-full-uuid' })]) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  const at = liveList(w)[0].at
  expect(Math.abs(Date.parse(at) - NOW)).toBeLessThan(1000) // the first tick's own time
  expect(liveList(w)).toEqual([
    { id: 'guns-full-uuid', name: 'guns', coordinator: false, at },
    { id: 'ships-full-uuid', name: null, coordinator: false, at },
    { id: 'co-id', name: 'coordinator', coordinator: true, at },
  ])
})

test('live.json is rewritten only when its sessions change or its stamp is ten minutes old', async ($, on) => {
  let sessions = [session('guns')]
  const w = engine(on, { board: () => board(sessions) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  const first = liveList(w)[0].at
  await w.clock.advance(2 * MIN)
  expect(liveList(w)[0].at).toBe(first) // same sessions, two minutes on: left alone
  sessions = [session('guns'), session('ships')]
  await w.clock.advance(2 * MIN)
  expect(liveList(w).map((row: { id: string }) => row.id)).toEqual(['guns-0000', 'ships-0000', 'co-id'])
  const changed = liveList(w)[0].at
  expect(changed).not.toBe(first)
  await w.clock.advance(8 * MIN)
  expect(liveList(w)[0].at).toBe(changed) // eight minutes on: not yet stale
  await w.clock.advance(4 * MIN)
  expect(liveList(w)[0].at).not.toBe(changed) // past ten minutes: stamped again
})

test('a session that is not the coordinator writes no live.json', async ($, on) => {
  const w = engine(on, { board: () => board([session('guns')], false) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(2 * MIN)
  expect(w.writes.has(LIVE)).toBe(false)
})

test('a live.json that cannot be written is noted; the tick goes on to the page', async ($, on) => {
  const w = engine(on, { board: quiet, liveWriteFails: true })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.writes.has(LIVE)).toBe(false)
  expect(w.writes.get(DATA)).toContain('live list not written: ')
})

// Review I1: after a reboot the coordinator's tab revives first; the others revive lazily. Its first ticks must not
// shrink the list restore reads: a row missing from the board stays (its own `at`) until the mod has run 15 minutes.
const OLD_AT = '2026-10-13T19:00:00.000Z'
const GUNS_ID = '0a1b2c3d-0000-4000-8000-00000000a001' // kept rows hold full session ids (final I2)
const SHIPS_ID = '0a1b2c3d-0000-4000-8000-00000000a002'
const OLD_LIST = JSON.stringify([
  { id: GUNS_ID, name: 'guns', coordinator: false, at: OLD_AT },
  { id: SHIPS_ID, name: 'ships', coordinator: false, at: OLD_AT },
  { id: 'co-id', name: 'coordinator', coordinator: true, at: OLD_AT },
])

test('after a restart the first ticks keep the sessions not yet back, each with its own stamp; the coordinator is stamped now', async ($, on) => {
  const w = engine(on, { board: () => board([]) })
  w.writes.set(LIVE, OLD_LIST)
  await $.session.start(START)
  await w.clock.advance(10_000)
  const rows = liveList(w)
  expect(rows.map((row: { id: string }) => row.id)).toEqual([GUNS_ID, SHIPS_ID, 'co-id'])
  expect(rows[0].at).toBe(OLD_AT)
  expect(rows[1].at).toBe(OLD_AT)
  expect(rows[2].at).not.toBe(OLD_AT)
  expect(rows[2].coordinator).toBe(true)
})

test('a session still missing once the mod has run fifteen minutes is dropped from live.json', async ($, on) => {
  const w = engine(on, { board: () => board([]) })
  w.writes.set(LIVE, OLD_LIST)
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(14 * MIN)
  expect(liveList(w).length).toBe(3) // fourteen minutes: still kept
  await w.clock.advance(2 * MIN)
  expect(liveList(w).map((row: { id: string }) => row.id)).toEqual(['co-id'])
})

// Re-review N1: a kept row is never older than 24 h, so a weekend-old list is never made fresh by the coordinator's row.
test('after a restart a missing session whose own stamp is over a day old is dropped at once', async ($, on) => {
  const w = engine(on, { board: () => board([]) })
  const stale = '2026-10-10T20:00:00.000Z' // three days before NOW
  w.writes.set(LIVE, JSON.stringify([
    { id: GUNS_ID, name: 'guns', coordinator: false, at: stale },
    { id: SHIPS_ID, name: 'ships', coordinator: false, at: OLD_AT },
    { id: 'co-id', name: 'coordinator', coordinator: true, at: stale },
  ]))
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(liveList(w).map((row: { id: string }) => row.id)).toEqual([SHIPS_ID, 'co-id'])
})

// Final I2: restore hands kept ids to code.cmd (cmd.exe): a kept row whose id is no session id, or whose stamp lies
// ahead (a future `at` would stay fresh), is dropped.
test('after a restart a kept row whose id is no session id or whose stamp lies ahead is dropped', async ($, on) => {
  const w = engine(on, { board: () => board([]) })
  const ahead = new Date(NOW + 6 * MIN).toISOString()
  const near = new Date(NOW + 4 * MIN).toISOString() // within five minutes: clock skew, kept
  w.writes.set(LIVE, JSON.stringify([
    { id: 'x&calc', name: 'bad', coordinator: false, at: OLD_AT },
    { id: GUNS_ID, name: 'guns', coordinator: false, at: ahead },
    { id: SHIPS_ID, name: 'ships', coordinator: false, at: near },
    { id: `${GUNS_ID}&calc`, name: 'tail', coordinator: false, at: OLD_AT },
    { id: 'co-id', name: 'coordinator', coordinator: true, at: OLD_AT },
  ]))
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(liveList(w).map((row: { id: string }) => row.id)).toEqual([SHIPS_ID, 'co-id'])
})

for (const bad of ['[null]', '{"id":"x"}', '[{"id":5},"guns",{"name":"x"}]', 'not json']) {
  test(`a malformed live.json (${bad}) counts as empty: rewritten from the board, nothing noted`, async ($, on) => {
    const w = engine(on, { board: quiet })
    w.writes.set(LIVE, bad)
    await $.session.start(START)
    await w.clock.advance(10_000)
    expect(liveList(w).map((row: { id: string }) => row.id)).toEqual(['guns-0000', 'co-id'])
    expect(w.writes.get(DATA)).not.toContain('live list not written')
  })
}
