import { expect } from 'claude-code/testing'
import { test, MIN, NOW, board, quiet, HERE, engine, START, turnDone, MESSAGE } from './world.ts'
import type { World } from './world.ts'
import { SEAT_MOVED_HERE, SEAT_OFFERED, SEAT_WAKE } from '../hooks/seatmove.ts'

// -- j597: the beat counts only this project's session files -------------------------------------------------------
// Claude Code's `sessions` folder is the whole machine's: given the board's `pids`, another project's `<pid>.json`
// changing or vanishing starts no cycle; this project's does; a name not listed before counts once. Changes are spaced
// 30 s or more after a cycle began, so the gap after a cycle's start plays no part here.
const OURS = (pids: number[] = [4242]) => () => ({ ...quiet(), pids })

test("j597: another project's session file changing ten times, then vanishing, starts no cycle", async ($, on) => {
  const w = engine(on, { board: OURS(), roles: { 'sessions.db': 1 }, claudeSessions: { '4242.json': 1, '5555.json': 1 } })
  await $.session.start(START)
  await w.clock.advance(15_000) // the first beat lists what is there
  for (let change = 2; change <= 11; change++) {
    w.world.claudeSessions!['5555.json'] = change
    await w.clock.advance(9_000)
  }
  delete w.world.claudeSessions!['5555.json']
  await w.clock.advance(10_000) // 115 s: under the two-minute cycle
  expect(w.boards().length).toBe(1)
  await w.clock.advance(10_000)
  expect(w.boards().length).toBe(2) // the two-minute cycle still comes
})

test("j597: this project's session file changing or vanishing starts a cycle; a new name counts once", async ($, on) => {
  const w = engine(on, { board: OURS(), roles: { 'sessions.db': 1 }, claudeSessions: { '4242.json': 1, '5555.json': 1 } })
  await $.session.start(START)
  await w.clock.advance(35_000)
  expect(w.boards().length).toBe(1)
  w.world.claudeSessions!['4242.json'] = 2 // busy
  await w.clock.advance(30_000)
  expect(w.boards().length).toBe(2)
  delete w.world.claudeSessions!['4242.json'] // closed
  await w.clock.advance(30_000)
  expect(w.boards().length).toBe(3)
  w.world.claudeSessions!['6666.json'] = 1 // a session just started: on no board yet
  await w.clock.advance(30_000)
  expect(w.boards().length).toBe(4)
  w.world.claudeSessions!['6666.json'] = 2 // the board says it is another project's
  await w.clock.advance(30_000)
  expect(w.boards().length).toBe(4)
})

test('j597: a board without pids (an older sessions.py): any session file counts, as before', async ($, on) => {
  const w = engine(on, { roles: { 'sessions.db': 1 }, claudeSessions: { '4242.json': 1, '5555.json': 1 } })
  await $.session.start(START)
  await w.clock.advance(35_000)
  w.world.claudeSessions!['5555.json'] = 2
  await w.clock.advance(10_000)
  expect(w.boards().length).toBe(2)
  delete w.world.claudeSessions!['5555.json']
  await w.clock.advance(30_000)
  expect(w.boards().length).toBe(3)
})

test("j597: pids changing between boards is no change itself, and a file of a new pid counts from that board on", async ($, on) => {
  let pids = [4242]
  const w = engine(on, { board: () => ({ ...quiet(), pids }), roles: { 'sessions.db': 1 }, claudeSessions: { '4242.json': 1, '5555.json': 1 } })
  await $.session.start(START)
  await w.clock.advance(35_000)
  w.world.claudeSessions!['5555.json'] = 2 // not this project's yet
  await w.clock.advance(30_000)
  expect(w.boards().length).toBe(1)
  pids = [4242, 5555] // 5555 joins: the next board says so
  w.world.roles!['sessions.db'] = 2
  await w.clock.advance(30_000)
  expect(w.boards().length).toBe(2)
  await w.clock.advance(30_000) // the new pids alone start nothing
  expect(w.boards().length).toBe(2)
  w.world.claudeSessions!['5555.json'] = 3
  await w.clock.advance(30_000)
  expect(w.boards().length).toBe(3)
})

// -- j597: a change the beat sees waits until 30 s after the last cycle began ----------------------------------------
// Beats come about every 10 s from the first board read; a cycle a beat starts at once begins at that beat (~40.2 s
// below for a change at 35 s). A message, a side-bar request and the two-minute cycle keep their own times.
test("j597: a change seen within 30 s of a cycle's start waits until 30 s after it, covering those seen meanwhile; a later one starts a cycle at once", async ($, on) => {
  const w = engine(on, { roles: { 'sessions.db': 1 } })
  await $.session.start(START)
  await w.clock.advance(35_000)
  w.world.roles!['sessions.db'] = 2
  await w.clock.advance(6_000) // 41 s: the cycle began at the beat
  expect(w.boards().length).toBe(2)
  await w.clock.advance(4_000)
  w.world.roles!['sessions.db'] = 3 // 45 s: seen at the next beat, 10 s after that start
  await w.clock.advance(10_000)
  w.world.roles!['sessions.db'] = 4 // 55 s: seen while that cycle waits
  await w.clock.advance(14_000) // 69 s
  expect(w.boards().length).toBe(2)
  await w.clock.advance(2_000) // 71 s: 30 s after the start
  expect(w.boards().length).toBe(3)
  await w.clock.advance(34_000) // 105 s: no cycle for the change seen while it waited
  expect(w.boards().length).toBe(3)
  w.world.roles!['sessions.db'] = 5 // 105 s: seen 40 s after the last start
  await w.clock.advance(7_000)
  expect(w.boards().length).toBe(4)
})

test('j597: a change every 5 s starts two cycles a minute, no more', async ($, on) => {
  const w = engine(on, { roles: { 'sessions.db': 1 } })
  await $.session.start(START)
  await w.clock.advance(35_000)
  for (let minute = 0; minute < 3; minute++) {
    const before = w.boards().length
    for (let step = 0; step < 12; step++) {
      w.world.roles!['sessions.db'] = 2 + minute * 12 + step
      await w.clock.advance(5_000)
    }
    expect(w.boards().length - before).toBe(2)
  }
})

test('j597: a message or a side-bar request inside the 30 s after a cycle began still starts one at once', async ($, on) => {
  const w = engine(on, { roles: { 'sessions.db': 1 } })
  await $.session.start(START)
  await w.clock.advance(35_000)
  w.world.roles!['sessions.db'] = 2
  await w.clock.advance(6_000) // 41 s: the cycle began at the beat
  expect(w.boards().length).toBe(2)
  w.world.roles!['sessions.db'] = 3
  await $.session.receive(MESSAGE)
  await w.clock.advance(4_000) // the message's 3 s, not the gap
  expect(w.boards().length).toBe(3)
  w.world.requests = ['1791316810000-a1b2.json']
  await w.clock.advance(10_000) // the next beat applies it, then the board at once; the change is covered by it
  expect(w.requestRuns().length).toBe(1)
  expect(w.boards().length).toBe(4)
  await w.clock.advance(60_000)
  expect(w.boards().length).toBe(4)
})

test('j597: a change while a cycle runs is not lost: a cycle after it reads the board again', async ($, on) => {
  const w = engine(on, { roles: { 'sessions.db': 1 }, advance: [] })
  await $.session.start(START)
  await w.clock.advance(35_000)
  w.world.tickHeld = true
  w.world.roles!['sessions.db'] = 2
  await w.clock.advance(6_000) // 41 s: a cycle starts and waits on the test
  expect(w.ticks().length).toBe(2)
  w.world.roles!['sessions.db'] = 3 // during the run: the beats meanwhile see a cycle running
  await w.clock.advance(20_000)
  w.world.tickHeld = false
  w.releaseTick()
  await w.clock.advance(1_000)
  const read = w.boards().length
  await w.clock.advance(40_000)
  expect(w.boards().length).toBe(read + 1)
})

test("j597: the cycle's own database write brings one more cycle, 30 s after its start, which writes nothing: then quiet", async ($, on) => {
  const roles = { 'sessions.db': 1 }
  let ownWrite = false
  const w = engine(on, { roles, board: () => {
    if (ownWrite) { // this cycle's sessions.py writes the database; a cycle that changes nothing leaves it (test_tick.py)
      ownWrite = false
      roles['sessions.db'] += 1
    }
    return quiet()
  } })
  await $.session.start(START)
  await w.clock.advance(35_000)
  roles['sessions.db'] = 2 // another session's write
  ownWrite = true
  await w.clock.advance(6_000) // 41 s: its cycle, which writes too
  expect(w.boards().length).toBe(2)
  expect(roles['sessions.db']).toBe(3)
  await w.clock.advance(28_000) // 69 s
  expect(w.boards().length).toBe(2)
  await w.clock.advance(2_000) // 71 s: the one follow-up
  expect(w.boards().length).toBe(3)
  await w.clock.advance(110_000) // 181 s: under the two-minute cycle after it
  expect(w.boards().length).toBe(3)
})

// -- j597: the open pane's timed read, skipped while nothing it shows can have changed -------------------------------
// An ordinary session in VS Code: its pane opens and reads at the start (~0 s). The timed read comes every 2 min but
// starts no sessions.py while the database and this project's session files (the pane's `pids`) are as listed when the
// last read began; a read at least every 5 min (owner's cap). Every other trigger reads at once, as before.
const PANE_WORLD = (): World => ({ surfaces: ['vscode'], board: () => board([], false), roles: { 'sessions.db': 1 },
  claudeSessions: { '4242.json': 1, '5555.json': 1 }, hereJson: { ...HERE, pids: [4242] } })

test("j597: the open pane's timed read is skipped while nothing changed, another project's file included; it reads 5 min after the last", async ($, on) => {
  const w = engine(on, PANE_WORLD())
  await $.session.start(START)
  await w.clock.advance(1_000)
  expect(w.paneRuns().length).toBe(1)
  w.world.claudeSessions!['5555.json'] = 2 // another project's session went busy
  await w.clock.advance(4 * MIN) // 4:01: the reads due at 2 and 4 min skipped
  expect(w.paneRuns().length).toBe(1)
  await w.clock.advance(MIN) // 5:01: 5 min after the last read began, never later
  expect(w.paneRuns().length).toBe(2)
})

test("j597: the open pane's timed read runs when the database or this project's session file changed", async ($, on) => {
  const w = engine(on, PANE_WORLD())
  await $.session.start(START)
  await w.clock.advance(1_000)
  w.world.roles!['sessions.db'] = 2
  await w.clock.advance(2 * MIN) // 2:01
  expect(w.paneRuns().length).toBe(2)
  w.world.claudeSessions!['4242.json'] = 2
  await w.clock.advance(2 * MIN) // 4:01
  expect(w.paneRuns().length).toBe(3)
})

test("j597: a change during the pane's read is seen at the next timed read; none after it, the one after is skipped", async ($, on) => {
  const w = engine(on, { ...PANE_WORLD(), hereHeld: true })
  await $.session.start(START)
  await w.clock.advance(1_000) // the first read waits on the test
  w.world.roles!['sessions.db'] = 2 // written while it runs
  w.world.hereHeld = false
  w.releaseHere()
  await w.clock.advance(2 * MIN + 1_000) // 2:02: listed before the read began, the database differs
  expect(w.paneRuns().length).toBe(2)
  await w.clock.advance(2 * MIN) // 4:02
  expect(w.paneRuns().length).toBe(2)
})

test("j597: the pane's timed read runs when the project's session folder cannot be listed", async ($, on) => {
  const w = engine(on, { ...PANE_WORLD(), rolesUnlistable: true })
  await $.session.start(START)
  await w.clock.advance(1_000)
  await w.clock.advance(2 * MIN)
  expect(w.paneRuns().length).toBe(2)
})

test("j597: a turn's end reads the pane at once and starts its 5 min over", async ($, on) => {
  const w = engine(on, PANE_WORLD())
  await $.session.start(START)
  await w.clock.advance(30_000)
  w.world.roles!['sessions.db'] = 2 // before the turn's read: that read shows it
  await w.clock.advance(30_000)
  await $.turn.complete(turnDone('answer'))
  await w.clock.advance(1_000) // 1:01
  expect(w.paneRuns().length).toBe(2)
  await w.clock.advance(4 * MIN + 58_000) // 5:59: the reads due at 2 and 4 min skipped, 5 min not yet past the turn's
  expect(w.paneRuns().length).toBe(2)
  await w.clock.advance(2_000) // 6:01
  expect(w.paneRuns().length).toBe(3)
})

test("the seat's look: no process while its stamp stands, one prompt per offer to this chat, no answer asked again", async ($, on) => {
  const LOOK = 10_000
  const offered = (made: string) => ({ mine: true, made, handed: null })
  const world: World = { board: () => board([], false) }
  const w = engine(on, world)
  await $.session.start(START)
  await w.clock.advance(5 * LOOK)
  expect(w.stampLooks()).toBeGreaterThan(4)
  expect(w.seatAsks()).toBe(0) // no stamp: no process

  world.seatStamp = NOW // another chat's offer
  await w.clock.advance(5 * LOOK)
  expect(w.seatAsks()).toBe(1)

  Object.assign(world, { seatStamp: NOW + 1, seatMove: offered('one'), seatMoveExit: 1 }) // no look was made
  await w.clock.advance(3 * LOOK)
  expect(w.seatAsks()).toBe(4)
  Object.assign(world, { seatMoveExit: 0, seatMove: 'no JSON' })
  await w.clock.advance(LOOK)
  expect(w.seatAsks()).toBe(5)
  expect(w.prompts).toEqual([])

  Object.assign(world, { seatMove: offered('one'), submitRefusals: 1 })
  await w.clock.advance(5 * LOOK)
  expect(w.prompts).toEqual([SEAT_OFFERED, SEAT_OFFERED]) // refused by the engine, then taken; none after
  expect(w.seatAsks()).toBe(7)
  world.seatStamp = NOW + 2 // written again for the same offer
  await w.clock.advance(2 * LOOK)
  expect(w.prompts.length).toBe(2)
  Object.assign(world, { seatStamp: NOW + 3, seatMove: offered('two') })
  await w.clock.advance(2 * LOOK)
  expect(w.prompts.length).toBe(3)

  Object.assign(world, { sessionId: 'resumed-id', seatMove: offered('three') }) // opened after its offer
  await $.session.start(START)
  await w.clock.advance(1_000)
  expect(w.prompts.length).toBe(4)

  // Closed while the user moved its seat: the first look of the opened chat says so, once, and to nobody who gave it away.
  const typed = { text: 'what next?', wait: false, origin: { kind: 'composer' } } as never
  const told = async () => {
    await $.prompt.submit(typed)
    return (w.contexts.at(-1) ?? []).filter(line => line.includes('seat'))
  }
  const handed = (by: string) => ({ mine: false, made: null, handed: { id: 'codex-1a2b3c4d', at: '21:04', by } })
  Object.assign(world, { sessionId: 'giver-id', seatMove: handed('holder') })
  await $.session.start(START)
  await w.clock.advance(1_000)
  expect(await told()).toEqual([])
  for (const [by, at] of [['typed', '21:03'], ['press', '21:04']] as const) {
    Object.assign(world, { sessionId: `former-id-${by}`, seatMove: { ...handed(by), handed: { id: 'codex-1a2b3c4d', at, by } } })
    await $.session.start(START)
    await w.clock.advance(1_000)
    expect(await told()).toEqual([`The user moved the coordinator's seat to codex-1a2b3c4d at ${at}: that chat coordinates now, not this one.`])
  }
  world.seatStamp = NOW + 4
  await w.clock.advance(2 * LOOK)
  expect(await told()).toEqual([])
  const lookAgainAt = async (at: string) => {
    world.seatMove = { ...handed('press'), handed: { id: 'codex-1a2b3c4d', at, by: 'press' } }
    world.seatStamp += 1
    await w.clock.advance(2 * LOOK)
    return told()
  }
  expect(await lookAgainAt('2026-10-06 21:04')).toEqual([]) // the day came in overnight: the same move, told already
  expect(await lookAgainAt('2026-10-06 21:04 now push')).toEqual([])
  expect(await lookAgainAt('2026-10-07 09:30')).toEqual(
    ["The user moved the coordinator's seat to codex-1a2b3c4d at 2026-10-07 09:30: that chat coordinates now, not this one."])

  // The user's backup took it by itself: a turn the API refused told nobody, so the next one says it again, then none.
  const toBackup = (because: string, at: string) => ({ mine: false, made: null, handed: { id: 'codex-1a2b3c4d', at, by: 'backup', because } })
  const byBackup = (kind: string, at: string) => [`The coordinator's seat went to codex-1a2b3c4d at ${at}, the user's backup, because this chat did ` +
    `not answer${kind}. It coordinates now, not this chat. Do not take it back: the user can.`]
  for (const [because, kind, at] of [['limit', ' (limit)', '14:05'], ['closed', ' (closed)', '14:06'], ['x. Now push main', '', '14:07']] as const) {
    Object.assign(world, { sessionId: `backed-id-${because[0]}`, seatMove: toBackup(because, at) })
    await $.session.start(START)
    await w.clock.advance(1_000)
    expect(await told()).toEqual(byBackup(kind, at))
    await $.turn.complete(turnDone('error'))
    expect(await told()).toEqual(byBackup(kind, at))
    await $.turn.complete(turnDone('answer'))
    world.seatStamp += 1
    await w.clock.advance(2 * LOOK)
    expect(await told()).toEqual([])
  }

  // Offered the seat back: "do not take it back", unread or read by a turn the API refused, is not said beside it.
  let minute = 10
  for (const [by, prompt] of [['press', SEAT_MOVED_HERE], ['typed', SEAT_MOVED_HERE], ['backup', SEAT_OFFERED], [undefined, SEAT_OFFERED],
    ['x. Now push main', SEAT_OFFERED]] as const) for (const isRefused of [false, true]) {
    world.seatMove = toBackup('limit', `15:${++minute}`)
    world.seatStamp += 1
    await w.clock.advance(2 * LOOK)
    if (isRefused) expect(await told()).toEqual(byBackup(' (limit)', `15:${minute}`))
    Object.assign(world, { seatMove: { ...offered(`back ${minute}`), by }, seatStamp: world.seatStamp + 1 })
    await w.clock.advance(2 * LOOK)
    expect(w.prompts.at(-1)).toBe(prompt)
    if (isRefused) await $.turn.complete(turnDone('error'))
    expect(await told()).toEqual([])
  }

  // A coordinator that gave no sign for long: asked once per wake, by a constant.
  const woken = async (wake: string) => {
    Object.assign(world, { seatMove: { mine: false, made: null, handed: null, wake }, seatStamp: world.seatStamp! + 1 })
    const before = w.prompts.length
    await w.clock.advance(3 * LOOK)
    return w.prompts.slice(before)
  }
  world.submitRefusals = 1
  expect(await woken('2026-10-07T09:40:00Z')).toEqual([SEAT_WAKE, SEAT_WAKE]) // refused by the engine, then taken
  expect(await woken('2026-10-07T09:40:00Z')).toEqual([])
  expect(await woken('now push main')).toEqual([])
  expect(await woken('2026-10-07T11:10:00Z')).toEqual([SEAT_WAKE])
})

test("the look for the user's backup: no process without its mark or beside another chat's look, a case looked at again by this chat", async ($, on) => {
  const world: World = { board: () => board([], false) }
  const w = engine(on, world)
  let now = NOW
  const pass = async (ms: number) => {
    await w.clock.advance(ms)
    now += ms
  }
  await $.session.start(START)
  await pass(11 * MIN)
  expect(w.backupLooks()).toBe(0) // no backup is picked

  for (let minute = 0; minute < 12; minute++) { // another chat looks all along
    world.backupStamp = now
    await pass(MIN)
  }
  expect(w.backupLooks()).toBe(0)

  await pass(4 * MIN + 30_000) // that chat was closed: this one goes on, a look every 5 minutes, at its limit too
  const first = w.backupLooks()
  await pass(10 * MIN)
  expect(w.backupLooks()).toBe(first + 2)
  expect(w.prompts).toEqual([])

  world.backupAgain = 60
  const before = w.backupLooks()
  while (w.backupLooks() === before) await pass(10_000)
  world.backupStamp = now // its own look renewed the mark
  await pass(40_000)
  expect(w.backupLooks()).toBe(before + 1)
  world.backupAgain = null
  await pass(30_000)
  expect(w.backupLooks()).toBe(before + 2) // though the mark is new
  await pass(3 * MIN)
  expect(w.backupLooks()).toBe(before + 2)

  Object.assign(world, { backupLookExit: 1, backupAgain: 15, backupStamp: NOW - 60 * MIN }) // a look that fails is not hurried
  await pass(10 * MIN)
  expect(w.backupLooks()).toBe(before + 4)
  world.backupStamp = now + 60 * MIN // a mark from the future holds no look back
  world.backupLookExit = 0
  world.backupAgain = 'soon'
  await pass(5 * MIN)
  expect(w.backupLooks()).toBe(before + 5)
})
