import { expect } from 'claude-code/testing'
import { test, MIN, PROJECT, DATA, SESSIONS_PY, board, OFF, paneJob, HERE, ran, engine, START, turnDone,
  published, AS_COORDINATOR, held, HOLD, GUNS_ADDRESS, wrapped, peer, DONE, GRANT, EMPTY, working, started,
  logOf, projectMode, autonomousQuiet, ROLL, ROLLED, REOPEN, reopenBoard } from './world.ts'
import type { World } from './world.ts'
import { SEAT_GONE } from '../hooks/seatmove.ts'
import { stalled } from './world.ts'

// -- j597: the cycle's sessions.py work in one start (`sessions.py tick --json`) ------------------------------------
// The fake's tick (tickAnswer) answers each part from that command's handler, so `runs` still lists a board, advance,
// day roll or line read per part; `starts` (startsOf, ticks) counts the processes started.

type Engine = ReturnType<typeof engine>
const CYCLE_COMMANDS = ['board', 'advance', 'day']
const autonomousWorking = () => ({ ...working(), ...projectMode('autonomous') })

test('j597: one sessions.py start per cycle: the tick answers roll, board, advance and the line; none starts alone', async ($, on) => {
  const w = engine(on, { board: autonomousWorking, advance: [], dayRoll: [ROLL] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  const heresAtStart = w.startsOf('here') // the first tick rolled, so read no line: the mod's own `here` (F1)
  expect(w.ticks()).toEqual([['python', SESSIONS_PY, 'tick', '--json']])
  expect(CYCLE_COMMANDS.map(w.startsOf)).toEqual([0, 0, 0])
  // The first tick rolls too (sessions.py decides, d267), before the board; a roll that rolled: the board alone after
  // it (review cut 1 F1).
  expect(w.runs.filter(r => CYCLE_COMMANDS.includes(r.argv[2])).map(r => r.argv[2])).toEqual(['day', 'board'])
  expect(w.runs.find(r => r.argv[2] === 'board')).toEqual({ argv: ['python', SESSIONS_PY, 'board', '--json'], env: AS_COORDINATOR, cwd: PROJECT })
  expect(logOf(w)).toContain('day rolled: 2026-10-14T04:00:00Z, dropped j1, j3')
  expect(w.writes.get(DATA)).toContain('"projectName":"Acme"')
  w.world.hereLine = 'the tick reads the line\n'
  await w.clock.advance(2 * MIN)
  // The next tick: roll, board, advance and the line, one start.
  expect(w.runs.filter(r => CYCLE_COMMANDS.includes(r.argv[2])).map(r => r.argv[2])).toEqual(['day', 'board', 'day', 'board', 'advance'])
  expect(w.statuses.at(-1)).toBe('the tick reads the line')
  expect(w.ticks().length).toBe(2)
  expect(CYCLE_COMMANDS.map(w.startsOf)).toEqual([0, 0, 0])
  expect(w.startsOf('here')).toBe(heresAtStart)
})

// Review cut 1 F1: a saved answer the mod acts on ends sessions.py's tick early, so no later part pushes it past the
// mod's 20 s; the parts it leaves out come from the mod's own runs, or the next tick.
test('j597: a tick that rolled answers roll and board alone: the day rolled wake, no failure noted, no advance of its own', async ($, on) => {
  const w = engine(on, { board: autonomousWorking, advance: [], dayRoll: [ROLL] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.ticks().length).toBe(1)
  expect(w.runs.filter(r => CYCLE_COMMANDS.includes(r.argv[2])).map(r => r.argv[2])).toEqual(['day', 'board']) // no advance part
  expect(w.runs.filter(r => r.argv[2] === 'here').length).toBe(w.startsOf('here')) // no line or pane part: the mod's own runs
  expect(w.prompts).toEqual([ROLLED])
  expect(logOf(w)).not.toContain('failed')
  expect(w.startsOf('advance')).toBe(0) // the next tick advances
  await w.clock.advance(2 * MIN)
  expect(w.advances().length).toBe(1)
  expect(w.prompts).toEqual([ROLLED])
})

test('j597: a tick whose advance granted reads no line: the grant goes out once, the line drawn through one here run', async ($, on) => {
  const w = engine(on, { board: working, advance: [] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  const heres = w.startsOf('here')
  const lineReads = w.runs.filter(r => r.argv[2] === 'here').length
  Object.assign(w.world, { advance: [{ ...EMPTY, sends: [GRANT] }], hereLine: 'drawn after the grant\n' })
  await w.clock.advance(2 * MIN)
  expect(w.ticks().length).toBe(2)
  expect(w.sends).toEqual([{ to: 'ships-0000', text: GRANT.text }])
  expect(w.startsOf('here')).toBe(heres + 1)
  expect(w.runs.filter(r => r.argv[2] === 'here').length).toBe(lineReads + 1) // the tick read none
  expect(w.statuses.at(-1)).toBe('drawn after the grant')
  expect(logOf(w)).not.toContain('failed')
  await w.clock.advance(2 * MIN)
  expect(w.sends.length).toBe(1) // once: the next tick's advance granted nothing
  expect(w.startsOf('here')).toBe(heres + 1) // and it read the line itself
})

test('j597: another session ticks too: one start, the board part alone, nothing drawn at its end', async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.ticks().length).toBe(1)
  expect(['board', 'advance', 'day', 'here'].map(w.startsOf)).toEqual([0, 0, 0, 1]) // the start's line read only
  expect(w.boards().length).toBe(1)
  expect(w.advances()).toEqual([])
  expect(w.statuses).toEqual(['j51 build 3/7 · next j54'])
  expect([...w.writes.keys()]).toEqual([])
})

test('j597: with the pane placed and screen share off the tick reads the pane too; pane and line drawn from it', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'], screenShare: '{"on":false}' })
  await $.session.start(START)
  await w.clock.advance(10_000) // the first tick: no board yet says coordinator, so no --pane; the pane opened by itself
  expect(w.ticks()).toEqual([['python', SESSIONS_PY, 'tick', '--json']])
  await w.clock.advance(2 * MIN) // past the pane's own two-minute read, set before the session was the coordinator
  const heres = w.startsOf('here')
  w.world.hereJson = { ...HERE, line: 'the pane part says' }
  await w.clock.advance(2 * MIN)
  expect(w.ticks().at(-1)).toEqual(['python', SESSIONS_PY, 'tick', '--json', '--pane'])
  expect(w.startsOf('here')).toBe(heres)
  expect(w.statuses.at(-1)).toBe('the pane part says')
})

// Each part's failure acts as that command's own did; the others still count. `second`: the world for the second
// tick, after a good first made the session the coordinator (the line is drawn at a coordinator's tick end only).
for (const [name, first, second, check] of [
  ['the roll', { board: autonomousQuiet, advance: [] }, { tickParts: { roll: { exit: 2, error: 'The sessions database is busy.' } } },
    (w: Engine) => {
      expect(logOf(w)).toContain('day roll failed (exit 2): ')
      expect(logOf(w)).toContain('The sessions database is busy.')
      expect(w.writes.get(DATA)).toContain('"error":null')
    }],
  ['the board', { advance: [] }, { tickParts: { board: { exit: 2, error: 'The sessions database is busy.' } } },
    (w: Engine) => {
      expect(logOf(w)).toContain('board failed: The sessions database is busy.')
      expect(published(w).error).toBe('The sessions database is busy.')
    }],
  ['advance', { board: working, advance: [] }, { tickParts: { advance: { exit: 1, error: 'The sessions database is busy.' } } },
    (w: Engine) => {
      expect(logOf(w)).toContain('advance failed (exit 1: ')
      expect(w.writes.get(DATA)).toContain('"error":null')
    }],
  ['the line', { advance: [] }, { tickParts: { here: { exit: 1, error: 'boom' } } }, (w: Engine) => {
    expect(w.writes.get(DATA)).toContain('"error":null')
  }],
] as [string, World, World, (w: Engine) => void][]) {
  test(`j597: the tick's part for ${name} failing alone: noted as its command's failure, the rest still counts`, async ($, on) => {
    const w = engine(on, first)
    await $.session.start(START)
    await w.clock.advance(10_000)
    const heres = w.startsOf('here')
    Object.assign(w.world, second, { hereLine: 'drawn after the tick\n' })
    await w.clock.advance(2 * MIN)
    expect(w.ticks().length).toBe(2)
    expect(CYCLE_COMMANDS.map(w.startsOf)).toEqual([0, 0, 0])
    check(w)
    // The line: from the tick's part, else (no part, or it failed) one `here` run, as before.
    const ownRun = name === 'the board' || name === 'the line'
    expect(w.startsOf('here')).toBe(heres + (ownRun ? 1 : 0))
    expect(w.statuses.at(-1)).toBe('drawn after the tick')
  })
}

test("j597: the tick's pane part failing alone: noted for the pane; the line from the tick's line part", async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'], screenShare: '{"on":false}' })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(2 * MIN) // past the pane's own two-minute read, set before the session was the coordinator
  const heres = w.startsOf('here')
  w.world.tickParts = { pane: { exit: 1, error: 'The sessions database is busy.' } }
  w.world.hereLine = 'the line part says\n'
  await w.clock.advance(2 * MIN)
  expect(w.ticks().at(-1)).toEqual(['python', SESSIONS_PY, 'tick', '--json', '--pane'])
  await w.clock.advance(2 * MIN) // the note, made at the tick's end, reaches the page with the next tick's
  expect(logOf(w)).toContain('pane: here --json exit 1')
  expect(w.startsOf('here')).toBe(heres)
  expect(w.statuses.at(-1)).toBe('the line part says')
  await $.turn.complete(turnDone('answer')) // no tick has read this pane: a trigger does
  await w.clock.advance(1_000)
  expect(w.startsOf('here')).toBe(heres + 1)
})

test("the seat lost: the chat's own line replaces the one its ticks drew", async ($, on) => {
  const w = engine(on, { advance: [] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  const heres = w.startsOf('here')
  Object.assign(w.world, { board: () => board([], false), hereLine: 'its own line\n' })
  await w.clock.advance(2 * MIN)
  expect(w.startsOf('here')).toBe(heres + 1)
  expect(w.statuses.at(-1)).toBe('its own line')
})

// A whole tick that fails is a failed board read, as a failed `board --json` was: noted, the page shows it, no second
// start for the board or advance; the line comes from one `here` run.
for (const [name, broken, said] of [
  ['exits with an error', { tickOut: 'Traceback (most recent call last):\n  boom\n', tickExit: 1 }, 'board failed: tick --json exit 1: boom'],
  ['prints no JSON', { tickOut: 'not json\n' }, 'board failed: tick --json printed no JSON: not json'],
  ['prints JSON without a board', { tickOut: '{"roll":{"exit":0,"data":null}}\n' }, 'board failed: tick --json printed something that is not its answer'],
  ['prints a part that is not one', { tickOut: '{"board":{"exit":0,"data":{}},"here":{"exit":1}}\n' }, 'board failed: tick --json printed something that is not its answer'],
  ['gets no answer', { tickFails: true }, 'board failed: tick --json failed: '],
] as [string, World, string][]) {
  test(`j597: a tick that ${name} is a failed board read: noted, no second start, the line from one here run`, async ($, on) => {
    const w = engine(on, { advance: [] })
    await $.session.start(START)
    await w.clock.advance(10_000)
    const heres = w.startsOf('here')
    Object.assign(w.world, broken)
    await w.clock.advance(2 * MIN)
    expect(w.ticks().length).toBe(2)
    expect(CYCLE_COMMANDS.map(w.startsOf)).toEqual([0, 0, 0])
    expect(logOf(w)).toContain(said)
    expect(w.startsOf('here')).toBe(heres + 1)
  })
}

test('j597: a tick that never returns is given up after 20 s as a failed board read; the next comes on time', async ($, on) => {
  const w = engine(on, { advance: [] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  w.world.tickHang = true
  await w.clock.advance(2 * MIN) // the second tick started a few seconds ago and waits
  expect(logOf(w)).not.toContain('tick --json timed out')
  await w.clock.advance(15_000)
  expect(logOf(w)).toContain('board failed: tick --json timed out')
  w.world.tickHang = false
  await w.clock.advance(2 * MIN)
  expect(w.ticks().length).toBe(3)
  expect(published(w).error).toBe(null)
})

test('j597: an installed sessions.py without tick: noted once, then this load runs the separate commands', async ($, on) => {
  const w = engine(on, { board: working, advance: [{ ...EMPTY, sends: [GRANT] }], tickMissing: true })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.ticks().length).toBe(1)
  expect(w.startsOf('board')).toBe(1)
  expect(w.startsOf('advance')).toBe(1)
  expect(w.sends).toEqual([{ to: 'ships-0000', text: GRANT.text }])
  await w.clock.advance(4 * MIN)
  expect(w.ticks().length).toBe(1)
  expect(w.startsOf('board')).toBe(3)
  expect(logOf(w).split('sessions.py has no tick').length - 1).toBe(1)
  expect(published(w).error).toBe(null)
})

test("j597: a tick's grants go out once, even when the mod cannot read the board the tick gave", async ($, on) => {
  const w = engine(on, { board: working, advance: [] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  w.world.advance = [{ ...EMPTY, sends: [GRANT], released: [{ sessionId: 'guns-0000', name: 'guns', address: GUNS_ADDRESS }] }]
  w.world.tickParts = { board: { exit: 0, data: { ...working(), sessions: 'not a list' } } }
  await w.clock.advance(2 * MIN)
  expect(logOf(w)).toContain('board failed: board --json printed something that is not a board')
  expect(w.sends).toEqual([{ to: 'ships-0000', text: GRANT.text }])
  expect(logOf(w)).toContain('released guns')
  w.world.tickParts = undefined
  await w.clock.advance(4 * MIN)
  expect(w.sends.length).toBe(1)
  expect(w.startsOf('advance')).toBe(0)
})

// The tick holds the advance chain: a Done's advance waits for it, and a grant that Done's run sent after the tick's
// board was read makes the tick's reopen choice stale (review I1).
test("j597: a Done's advance waits for a running tick; its grant makes that tick's reopen stale", async ($, on) => {
  const jobs = [paneJob(7, { owner: { id: 'guns-0000', name: 'guns' } })]
  const w = engine(on, { ...OFF, advance: [], board: reopenBoard({ jobs }, { working: 2 }) })
  await started(w, $)
  expect(w.writes.has(REOPEN)).toBe(false) // no place free yet
  w.world.board = reopenBoard({ jobs })
  w.world.tickHeld = true
  w.world.advance = [EMPTY, { ...EMPTY, sends: [GRANT] }]
  const delivered = $.session.receive(peer(wrapped(DONE)))
  await w.clock.advance(8_000) // the poke's tick (3 s) waits on the test; the Done's advance (5 s settle) waits on it
  expect(w.ticks().length).toBe(2)
  expect(w.startsOf('advance')).toBe(0)
  w.releaseTick()
  await w.clock.advance(100)
  expect(w.startsOf('advance')).toBe(1)
  expect(await delivered).toEqual({ consumed: HOLD })
  await w.clock.advance(5_000)
  expect(logOf(w)).toContain('reopen of ui held: an advance since the board read granted or failed')
  expect(w.writes.has(REOPEN)).toBe(false)
  expect(w.sends).toEqual([{ to: 'ships-0000', text: GRANT.text }])
})

test("j597: the tick's own grant makes its reopen stale; with none, the reopen is written", async ($, on) => {
  const w = engine(on, { ...OFF, advance: [{ ...EMPTY, sends: [GRANT] }], board: reopenBoard() })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.ticks().length).toBe(1)
  expect(w.startsOf('advance')).toBe(0)
  expect(logOf(w)).toContain('reopen of ui held: an advance since the board read granted or failed')
  expect(w.writes.has(REOPEN)).toBe(false)
  await w.clock.advance(2 * MIN) // advance granted nothing this time
  expect(JSON.parse(w.writes.get(REOPEN)!).id).toBe('ui-0000')
})

// j88 N2, D-F5: the flag is looked at after the tick's run, before the line is drawn from it.
test('j597: screen share turned on during the tick: the line is hidden, not drawn from the tick', async ($, on) => {
  const w = engine(on, { advance: [], screenShare: '{"on":false}' })
  await $.session.start(START)
  await w.clock.advance(10_000)
  const heres = w.startsOf('here')
  w.world.hereLine = 'never shown\n'
  w.world.screenShareAfterHere = '{"on":true}' // flips as the tick reads the line
  await w.clock.advance(2 * MIN)
  expect(w.ticks().length).toBe(2)
  expect(w.startsOf('here')).toBe(heres)
  expect(w.statuses).not.toContain('never shown')
  expect(w.statuses.at(-1)).toBeUndefined()
})

// The tick's reading is numbered as its run returns (review cut 1 F2): its `here` part runs last in sessions.py, so a
// line run begun while the tick ran read before it; one begun after the run returned read after it.
test("j597: a line run begun after the tick's run returned keeps its line: the tick's older reading is not drawn", async ($, on) => {
  const w = engine(on, { advance: [] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  w.world.tickHeld = true
  await w.clock.advance(2 * MIN) // the second tick waits on the test
  expect(w.ticks().length).toBe(2)
  w.world.hereLine = 'read while the tick ran\n'
  await $.turn.complete(turnDone('answer'))
  await w.clock.advance(1_000)
  expect(w.statuses.at(-1)).toBe('read while the tick ran')
  w.world.hereLine = 'the tick read this later\n'
  w.releaseTick()
  await w.clock.advance(1_000)
  expect(w.statuses.at(-1)).toBe('the tick read this later') // the newer reading
  await w.clock.advance(2 * MIN) // the third tick waits on the test
  expect(w.ticks().length).toBe(3)
  w.world.hereLine = 'the tick read this earlier\n'
  w.releaseTick()
  await w.clock.advance(10) // its run returned; the cycle's later steps still to come
  w.world.hereLine = 'read after the tick returned\n'
  await $.turn.complete(turnDone('answer'))
  await w.clock.advance(1_000)
  expect(w.statuses).not.toContain('the tick read this earlier')
  expect(w.statuses.at(-1)).toBe('read after the tick returned')
})

// Review cut 1 F3: the pane's state unreadable costs the tick its --pane, never the cycle.
test('j597: the pane list refused as the cycle starts: the tick runs without --pane and the cycle goes on', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'], screenShare: '{"on":false}', advance: [] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(4 * MIN) // the session the coordinator, its pane placed: --pane
  expect(w.ticks().at(-1)).toEqual(['python', SESSIONS_PY, 'tick', '--json', '--pane'])
  const ticks = w.ticks().length
  const boards = w.boards().length
  w.world.panesFail = true
  await w.clock.advance(2 * MIN)
  expect(w.ticks().length).toBe(ticks + 1)
  expect(w.ticks().at(-1)).toEqual(['python', SESSIONS_PY, 'tick', '--json'])
  expect(w.boards().length).toBe(boards + 1)
  await w.clock.advance(2 * MIN) // a note reaches the page with the next tick's
  expect(logOf(w)).not.toContain('rollTheDay failed')
})

// A line run under way as the tick ends: the tick's reading is dropped and the run after it reads anew, so neither an
// older reading lands last nor is the later request lost.
test("j597: a line run under way as the tick ends: the tick's reading dropped, one more run after it reads anew", async ($, on) => {
  const w = engine(on, { advance: [] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  w.world.hereHeld = true
  await w.clock.advance(65_000) // past the last tick's minute, the second tick not yet near: a trigger reads
  await $.turn.complete(turnDone('answer')) // a line run starts, and waits on the test
  await w.clock.advance(100)
  const heres = w.startsOf('here')
  w.world.hereLine = 'the tick read this\n'
  await w.clock.advance(48_000) // the tick runs and ends while that run waits
  expect(w.ticks().length).toBe(2)
  w.world.hereLine = 'the waiting run read this\n'
  w.releaseHere()
  await w.clock.advance(100)
  w.world.hereLine = 'the newest run read this\n'
  w.releaseHere()
  await w.clock.advance(1_000)
  expect(w.startsOf('here')).toBe(heres + 1)
  expect(w.statuses).not.toContain('the tick read this')
  expect(w.statuses.slice(-2)).toEqual(['the waiting run read this', 'the newest run read this'])
})

test('j765 D5: the seat gone: no grant or Carry on in its place; said once, on the next prompt; held: unchanged', async ($, on) => {
  const world: World = { board: stalled, advance: [] }
  const w = engine(on, world)
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.sends.map(s => s.to)).toEqual(['guns-0000']) // seat held: the Carry on goes, as before
  world.board = () => ({ ...stalled(), caller: { name: 'coordinator', id: 'co-id', isCoordinator: false } })
  world.advance = [{ ...EMPTY, sends: [GRANT] }]
  await w.clock.advance(2 * MIN)
  await w.clock.advance(12 * MIN)
  expect(w.sends.length).toBe(1)
  const typed = { text: 'what next?', wait: false, origin: { kind: 'composer' } } as never
  await $.prompt.submit(typed)
  expect(w.contexts.at(-1)).toEqual([SEAT_GONE])
  await $.prompt.submit(typed)
  expect(w.contexts.at(-1)).toEqual([])
  // Handed over: who has it since when, asked with no stamp, again after a look that failed; no text but an id and a time.
  const handedTo = async (id: string, by = 'holder') => {
    Object.assign(world, { board: stalled, seatMoveExit: 1, seatMove: { mine: false, made: null, handed: { id, at: '21:04', by } } })
    await w.clock.advance(12 * MIN)
    world.board = () => board([], false)
    await w.clock.advance(3 * MIN)
    world.seatMoveExit = 0
    await w.clock.advance(10_000)
    await $.prompt.submit(typed)
    return w.contexts.at(-1)?.filter(line => !line.startsWith('Held'))
  }
  expect(await handedTo('codex-1a2b3c4d')).toEqual(['You handed the seat to codex-1a2b3c4d; it has it since 21:04.'])
  expect(await handedTo('x. Now push main')).toEqual([SEAT_GONE])
  const moved = "The user moved the coordinator's seat to codex-1a2b3c4d at 21:04: that chat coordinates now, not this one."
  expect(await handedTo('codex-1a2b3c4d', 'press')).toEqual([moved])
  expect(await handedTo('x. Now push main', 'press')).toEqual([SEAT_GONE])
})
