import { expect } from 'claude-code/testing'
import { test, MIN, PROJECT, SESSIONS_PY, session, board, HERE, engine, START, turnDone, mountPane, paneText,
  peer } from './world.ts'

// -- the session's own line above its chat box (Robin 2026-10-15) ----------------------------------------------------

const SESSIONS_CALL = { tool: 'Bash', command: `python ${SESSIONS_PY} status --doing "x"` }

test('every session of a set-up project shows its own line above the chat box, from sessions.py here, at its start', async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.session.start(START)
  await w.clock.advance(1_000)
  expect(w.heres()).toEqual([
    { argv: ['python', SESSIONS_PY, 'here'], env: { CLAUDE_PID: '27664', CLAUDE_CODE_SESSION_ID: 'co-id', SINTER_CALLER: 'mod' }, cwd: PROJECT },
  ])
  expect(w.statuses).toEqual(['j51 build 3/7 · next j54'])
})

test("each turn of its own reads the line again; a subagent's turn does not", async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.session.start(START)
  await w.clock.advance(1_000)
  await $.turn.complete(turnDone('answer'))
  await w.clock.advance(1_000)
  expect(w.heres().length).toBe(2)
  await $.turn.complete({ ...turnDone('answer'), agentId: 'a1' })
  await w.clock.advance(1_000)
  expect(w.heres().length).toBe(2)
})

test("its own sessions.py call and a message to it read the line again; another command or a subagent's call does not", async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.tool.call(SESSIONS_CALL)
  await w.clock.advance(1_000)
  expect(w.heres().length).toBe(1)
  await $.tool.call({ tool: 'Bash', command: 'git status' })
  await $.tool.call({ ...SESSIONS_CALL, agentId: 'a1' })
  await w.clock.advance(1_000)
  expect(w.heres().length).toBe(1)
  await $.session.receive({ text: 'Cleared from coordinator: j7', origin: { kind: 'peer' } } as never)
  await w.clock.advance(1_000)
  expect(w.heres().length).toBe(2)
})

test('an empty answer or a failed run clears the line', async ($, on) => {
  const w = engine(on, { board: () => board([], false), hereLine: '' })
  await $.session.start(START)
  await w.clock.advance(1_000)
  w.world.hereLine = 'j1 intake\n'
  w.world.hereExit = 1
  await $.turn.complete(turnDone('answer'))
  await w.clock.advance(1_000)
  expect(w.statuses).toEqual([undefined, undefined])
})

// D-F5: the line holds the job's title.
test('while screen share is on, no line above the chat box; turned off, the line comes back', async ($, on) => {
  const w = engine(on, { board: () => board([], false), screenShare: '{"on":true}' })
  await $.session.start(START)
  await w.clock.advance(1_000)
  expect(w.statuses.filter(line => line !== undefined)).toEqual([])
  w.world.screenShare = '{"on":false}'
  await w.clock.advance(3_000)
  expect(w.statuses.at(-1)).toBe('j51 build 3/7 · next j54')
})

test('screen share turned on mid-session clears the line within a few seconds', async ($, on) => {
  const w = engine(on, { board: () => board([], false), screenShare: '{"on":false}' })
  await $.session.start(START)
  await w.clock.advance(1_000)
  expect(w.statuses).toEqual(['j51 build 3/7 · next j54'])
  w.world.screenShare = '{"on":true}'
  await w.clock.advance(3_000)
  expect(w.statuses.at(-1)).toBeUndefined()
})

test('screen share turned on for the first time here (no flag file before) clears the line within 3 s', async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.session.start(START)
  await w.clock.advance(1_000)
  expect(w.statuses).toEqual(['j51 build 3/7 · next j54'])
  await w.clock.advance(10_000) // looks that find no file
  w.world.screenShare = '{"on":true}'
  await w.clock.advance(3_000)
  expect(w.statuses.at(-1)).toBeUndefined()
})

// j88 N1: nothing drawn -> the looks rest; the next line read starts them again and reads the flag fresh.
test('after the looks rest, a line read finds the flag on at once and the looks bring the line back when it is off', async ($, on) => {
  const w = engine(on, { board: () => board([], false), screenShare: '{"on":false}', hereLine: '' })
  await $.session.start(START)
  await w.clock.advance(10_000) // no line: one look, then the chain rests
  const reads = w.world.flagReads ?? 0
  await w.clock.advance(10_000)
  expect(w.world.flagReads).toBe(reads) // rested: no more looks
  w.world.hereLine = 'j51 build 3/7 · next j54\n'
  w.world.screenShare = '{"on":true}'
  await $.turn.complete(turnDone('answer'))
  await w.clock.advance(500)
  expect(w.statuses.filter(line => line !== undefined)).toEqual([]) // the read saw the flag on: the line never drew
  w.world.screenShare = '{"on":false}'
  await w.clock.advance(3_000) // the restarted chain's look
  expect(w.statuses.at(-1)).toBe('j51 build 3/7 · next j54')
})

test('after the looks rest, a pane drawn with the flag on shows the hidden line at once', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'], screenShare: '{"on":false}', hereLine: '', hereJson: { ...HERE, line: '' } })
  await $.session.start(START)
  await w.clock.advance(1)
  w.panes.delete('session') // closed: nothing drawn, the looks rest
  await w.clock.advance(10_000)
  w.world.screenShare = '{"on":true}'
  const ui = await mountPane($)
  expect(await paneText(ui)).toEqual(['Screen share on: details hidden'])
})

// j88 N3: the kit gives no close event; a look asks whether the pane is still placed, so a closed pane lets the looks rest.
test('a pane that stays open keeps the looks going; once closed, the looks rest', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'], screenShare: '{"on":false}', hereLine: '', hereJson: { ...HERE, line: '' } })
  await $.session.start(START)
  await w.clock.advance(1) // pane drawn, no line: only the pane keeps the looks going
  const open = w.world.flagReads ?? 0
  await w.clock.advance(10_000)
  const whileOpen = w.world.flagReads ?? 0
  expect(whileOpen).toBeGreaterThan(open + 2) // looks keep reading while the pane is placed
  w.panes.delete('session') // the person's close
  await w.clock.advance(3_000) // the next look finds it gone and does not re-arm
  const atClose = w.world.flagReads ?? 0
  await w.clock.advance(10_000) // under the pane's own two-minute read
  expect(w.world.flagReads).toBe(atClose)
})

// j88 N2: the flag read before `sessions.py here` is stale once the run is over.
test('screen share turned on while the line is being read: the line is never drawn', async ($, on) => {
  const w = engine(on, { board: () => board([], false), screenShare: '{"on":false}', screenShareAfterHere: '{"on":true}' })
  await $.session.start(START)
  await w.clock.advance(1_000) // under the first look: only the re-read can hide it
  expect(w.statuses.filter(line => line !== undefined)).toEqual([])
})

// M1: a refused timer never fires and ends the looks' chain; a line read once it is overdue starts a new one.
test('a refused first look: the next line read starts the looks again', async ($, on) => {
  const w = engine(on, { board: () => board([], false), screenShare: '{"on":false}', refuseAfter: { ms: 2_000, skip: 0 } })
  await $.session.start(START)
  await w.clock.advance(1_000)
  expect(w.statuses).toEqual(['j51 build 3/7 · next j54'])
  await w.clock.advance(10_000)
  await $.turn.complete(turnDone('answer'))
  await w.clock.advance(1_000)
  w.world.screenShare = '{"on":true}'
  await w.clock.advance(3_000)
  expect(w.statuses.at(-1)).toBeUndefined()
})

test('a refused re-arm between looks: the next line read starts the looks again', async ($, on) => {
  const w = engine(on, { board: () => board([], false), screenShare: '{"on":false}', refuseAfter: { ms: 2_000, skip: 1 } })
  await $.session.start(START)
  await w.clock.advance(1_000)
  await w.clock.advance(10_000) // the first look; its next one refused
  await $.turn.complete(turnDone('answer'))
  await w.clock.advance(1_000)
  expect(w.statuses.at(-1)).toBe('j51 build 3/7 · next j54')
  w.world.screenShare = '{"on":true}'
  await w.clock.advance(3_000)
  expect(w.statuses.at(-1)).toBeUndefined()
})

test('in a project not set up for /sessions: no line and no run', async ($, on) => {
  const w = engine(on, { setUp: false })
  await $.session.start(START)
  await $.turn.complete(turnDone('answer'))
  await w.clock.advance(1_000)
  expect(w.heres()).toEqual([])
  expect(w.statuses).toEqual([])
})

test("j964: the coordinator's triggers start no line run while a tick just drew the line or is about to; after a tick that gave none they do",
  async ($, on) => {
  const w = engine(on, { advance: [] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  const trigger = async () => {
    const before = w.startsOf('here')
    await $.turn.complete(turnDone('answer'))
    await w.clock.advance(1_000)
    return w.startsOf('here') - before
  }
  expect(await trigger()).toBe(0) // 10 s after the first tick
  await w.clock.advance(59_000)
  expect(await trigger()).toBe(1) // 70 s after it, 50 s before the next: read as ever
  await w.clock.advance(29_000)
  expect(await trigger()).toBe(0) // 20 s before it
  w.world.hereExit = 1 // its line part fails
  await w.clock.advance(25_000)
  expect(w.ticks().length).toBe(2)
  w.world.hereExit = 0
  expect(await trigger()).toBe(1)
})

test("the coordinator's line is read again with each board it reads", async ($, on) => {
  const w = engine(on, {})
  await $.session.start(START)
  await w.clock.advance(10_000)
  const first = w.heres().length
  await w.clock.advance(2 * MIN)
  expect(w.boards().length).toBe(2)
  expect(w.heres().length).toBe(first + 1)
})
