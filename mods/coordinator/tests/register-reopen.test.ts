import { expect } from 'claude-code/testing'
import { test, NOW, MIN, IS_POSIX_HOST, MEMORY_KEY, PROJECT_NATIVE, DASHBOARD, session, board, OFF, paneJob,
  engine, START, held, wrapped, peer, DONE, GRANT, EMPTY, working, logOf, projectMode, autonomousQuiet, ROLL,
  REOPEN, closedBar, reopenBoard } from './world.ts'

const REOPEN_FAILED = `${DASHBOARD}/reopen-failed.json`

test('test_reopen_one_per_place: two closed ready sessions, one place, three ticks -> one reopen.json write', async ($, on) => {
  const w = engine(on, { ...OFF, advance: [], board: reopenBoard() })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(2 * MIN)
  await w.clock.advance(2 * MIN)
  expect(w.boards().length).toBe(3)
  expect(w.busyRuns().length).toBe(1) // busy is asked only when a reopen is chosen
  const ask = JSON.parse(w.writes.get(REOPEN)!)
  expect(Object.keys(ask)).toEqual(['id', 'at'])
  expect(ask.id).toBe('ui-0000')
  expect(Date.parse(ask.at) - NOW).toBeLessThan(10_000) // the first tick's time, as toISOString writes it
  const memory = w.store.get(MEMORY_KEY) as { reopens: Record<string, { day: string; attempts: number }> }
  expect(memory.reopens['ui-0000']).toMatchObject({ day: '2026-10-13', attempts: 1 })
})

// j169 rev 3 R1: an attended project reopens too, remote off.
test('reopen: attended project, remote off -> reopen.json for the planned ready session', async ($, on) => {
  const attended = reopenBoard({ projectMode: { mode: 'attended', dayStart: '08:00', label: 'attended' } })
  const w = engine(on, { ...OFF, advance: [], board: attended })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(JSON.parse(w.writes.get(REOPEN)!).id).toBe('ui-0000')
})

test('test_reopen_busy_75_holds: busy exit 75 -> no write, asked again next tick', async ($, on) => {
  const w = engine(on, { ...OFF, advance: [], board: reopenBoard(), busyExit: 75 })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(2 * MIN)
  expect(w.writes.has(REOPEN)).toBe(false)
  expect(w.busyRuns().length).toBe(2)
})

test('test_reopen_attempt_cap: the 2nd did not start -> reopen-failed.json names it today, no write for it', async ($, on) => {
  const tried = { reopens: { 'ui-0000': { day: '2026-10-13', attempts: 2, at: NOW - 20 * MIN } } }
  const w = engine(on, { ...OFF, advance: [], board: reopenBoard({ closedBars: [closedBar('ui')], planNotRunning: [{ item: 'p1', id: 'ui-0000' }] }),
    store: { [MEMORY_KEY]: tried } })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(JSON.parse(w.writes.get(REOPEN_FAILED)!)).toEqual({ 'ui-0000': '2026-10-13' })
  expect(w.writes.has(REOPEN)).toBe(false)
  expect(w.busyRuns().length).toBe(0)
})

test('reopen: in another session nothing is written and busy is not asked', async ($, on) => {
  const w = engine(on, { ...OFF, advance: [], board: reopenBoard({}, {}, false) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(2 * MIN)
  expect(w.writes.has(REOPEN)).toBe(false)
  expect(w.busyRuns().length).toBe(0)
})

test('reopen: no place free, or no room -> nothing written, busy not asked', async ($, on) => {
  const w = engine(on, { ...OFF, advance: [], board: reopenBoard({}, { working: 2 }) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(2 * MIN)
  w.world.board = reopenBoard({}, { room: false })
  await w.clock.advance(2 * MIN)
  expect(w.boards().length).toBe(3)
  expect(logOf(w).split('reopen held: p1: no place free').length - 1).toBe(1)
  expect(logOf(w)).toContain('reopen held: p1: day or project limit')
  expect(w.sends).toEqual([])
  expect(w.writes.has(REOPEN)).toBe(false)
  expect(w.busyRuns().length).toBe(0)
})

// Task 4a fix round. I1: advance runs in the same tick as the board read the choice used; a grant it sent, or a failed
// run (places unknown), may have taken the free place: no write that tick, the next board read decides.
test('reopen: a tick whose advance granted the free place writes no reopen.json; next tick full -> none', async ($, on) => {
  const w = engine(on, { ...OFF, advance: [{ ...EMPTY, sends: [GRANT] }], board: reopenBoard() })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.advances().length).toBe(1)
  expect(w.writes.has(REOPEN)).toBe(false)
  w.world.board = reopenBoard({}, { working: 2 })
  await w.clock.advance(2 * MIN)
  expect(w.writes.has(REOPEN)).toBe(false)
  expect(w.busyRuns().length).toBe(0)
})

test('reopen: a tick whose advance failed writes no reopen.json', async ($, on) => {
  const w = engine(on, { ...OFF, board: reopenBoard() }) // no advance answer: the run fails
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.advances().length).toBe(1)
  expect(w.writes.has(REOPEN)).toBe(false)
})

// m1: only `busy` exit 0 lets the write go; a crash, timeout or exit 1 holds it like 75.
test('reopen: busy exit 1 -> no write, asked again next tick', async ($, on) => {
  const w = engine(on, { ...OFF, advance: [], board: reopenBoard(), busyExit: 1 })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(2 * MIN)
  expect(w.writes.has(REOPEN)).toBe(false)
  expect(w.busyRuns().length).toBe(2)
})

// m6: reopen-failed.json goes back to {} on a new day, and is not written again while unchanged.
test('reopen: reopen-failed.json reset to {} on a new day, then left alone', async ($, on) => {
  const tried = { reopens: { 'ui-0000': { day: '2026-10-12', attempts: 2, at: NOW - 24 * 60 * MIN } } }
  const w = engine(on, { ...OFF, advance: [], board: reopenBoard({ closedBars: [closedBar('ui', { openMe: false })] }),
    store: { [MEMORY_KEY]: tried } })
  w.writes.set(REOPEN_FAILED, JSON.stringify({ 'ui-0000': '2026-10-12' }))
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.writes.get(REOPEN_FAILED)).toBe('{}')
  await w.clock.advance(2 * MIN)
  await w.clock.advance(2 * MIN)
  expect(w.writeLog.filter(path => path === REOPEN_FAILED).length).toBe(1)
})

test('reopen: a failure unchanged across ticks is written once', async ($, on) => {
  const tried = { reopens: { 'ui-0000': { day: '2026-10-13', attempts: 2, at: NOW - 20 * MIN } } }
  const w = engine(on, { ...OFF, advance: [], board: reopenBoard({ closedBars: [closedBar('ui')], planNotRunning: [{ item: 'p1', id: 'ui-0000' }] }),
    store: { [MEMORY_KEY]: tried } })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(2 * MIN)
  await w.clock.advance(2 * MIN)
  expect(w.writeLog.filter(path => path === REOPEN_FAILED).length).toBe(1)
})

// Final review M-a: `busy` may be slow (GPU query timeouts); the extension drops an ask older than ASK_FRESH_MS
// (sinter-extension board.ts) on arrival. The ask carries the time of its write, not of the board read.
test('reopen: a slow busy still writes a fresh at: the time of the write, in the ask and in memory', async ($, on) => {
  const w = engine(on, { ...OFF, advance: [], board: reopenBoard(), busyHeld: true })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.busyRuns().length).toBe(1)
  expect(w.busyWaiting.length).toBe(1)
  await w.clock.advance(40_000) // past the extension's ASK_FRESH_MS while busy runs
  w.releaseBusy()
  await w.clock.advance(0)
  const ask = JSON.parse(w.writes.get(REOPEN)!)
  expect(ask.id).toBe('ui-0000')
  expect(Date.parse(ask.at)).toBe(NOW + 50_000)
  await w.clock.advance(2 * MIN) // the next tick keeps the memory the first one wrote
  const memory = w.store.get(MEMORY_KEY) as { reopens: Record<string, { at: number }> }
  expect(memory.reopens['ui-0000'].at).toBe(NOW + 50_000)
})

// Ledger 4a M3: a Done's advance that grants while the tick's reopen waits on busy holds the reopen: the grant and the
// reopen never both take the one free place.
test('reopen: a Done-triggered grant while busy runs holds the reopen write', async ($, on) => {
  const w = engine(on, { ...OFF, advance: [], busyHeld: true,
    board: () => ({ ...reopenBoard()(), jobs: [paneJob(7, { owner: { id: 'guns-0000', name: 'guns' } })] }) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.advances().length).toBe(1) // the tick's own run: nothing sent
  expect(w.busyWaiting.length).toBe(1) // the reopen chose ui and waits on busy
  w.world.advance = [{ ...EMPTY, sends: [GRANT] }]
  const delivered = $.session.receive(peer(wrapped(DONE)))
  await w.clock.advance(10_000) // past the Done's settle: its advance grants ships
  await delivered
  expect(w.advances().length).toBe(2)
  expect(w.sends).toEqual([{ to: 'ships-0000', text: GRANT.text }])
  w.releaseBusy()
  await w.clock.advance(0)
  expect(w.writes.has(REOPEN)).toBe(false)
  await w.clock.advance(2 * MIN) // the next tick writes the page's log; its own reopen waits on busy again
  expect(w.writes.has(REOPEN)).toBe(false)
  expect(logOf(w)).toContain('reopen of ui held: an advance since the board read granted or failed')
})

// j169 D6: the coordinator's tick runs `sessions.py close-ask` for the first running row the board marks closeByCoordinator,
// at most once a tick and CLOSE_ATTEMPTS times per process run; a later board without it tells the coordinator.
const STARTED = NOW - 30 * MIN
const idleReopened = (name: string, over: object = {}) => session(name, { startedAt: STARTED, closeByCoordinator: true, ...over })
const closeBoard = (sessions: object[] = [session('guns'), idleReopened('ui')], isCoordinator = true) => () =>
  ({ ...board(sessions, isCoordinator) })
type CloseMem = { closes?: Record<string, { startedAt: number; attempts: number; at?: number; justAsked?: true }>; closeAsked?: Record<string, string>
  news: { key: string; text: string }[]; reopens: Record<string, unknown> }
const memoryOf = (w: { store: Map<string, unknown> }) => w.store.get(MEMORY_KEY) as CloseMem
// The memory's close entries without `at` (each tick's clock drifts a few ms); `at` is checked where it matters.
const countedOf = (w: { store: Map<string, unknown> }) =>
  Object.fromEntries(Object.entries(memoryOf(w).closes ?? {}).map(([id, { at: _at, ...rest }]) => [id, rest]))

test('close: exit 0 -> counted for its run, remembered by name, noted', async ($, on) => {
  const w = engine(on, { ...OFF, advance: [], board: closeBoard() })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.closeAsks()).toEqual(['ui-0000'])
  expect(countedOf(w)).toEqual({ 'ui-0000': { startedAt: STARTED, attempts: 1, justAsked: true } })
  expect(memoryOf(w).closes?.['ui-0000']?.at).toBeGreaterThanOrEqual(NOW)
  expect(memoryOf(w).closes?.['ui-0000']?.at).toBeLessThan(NOW + 10_000)
  expect(memoryOf(w).closeAsked).toEqual({ 'ui-0000': 'ui' })
  expect(logOf(w)).toContain('close asked: ui')
})

test('close: exit 2 (the board moved) -> the refusal noted, nothing counted, asked again next tick', async ($, on) => {
  const w = engine(on, { ...OFF, advance: [], board: closeBoard(), closeAskExits: [2] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(memoryOf(w).closes).toEqual({})
  expect(memoryOf(w).closeAsked).toEqual({})
  expect(logOf(w)).toContain('close of ui refused: ui-0000 is not marked auto close: the coordinator did not reopen it.')
  await w.clock.advance(2 * MIN)
  expect(w.closeAsks()).toEqual(['ui-0000', 'ui-0000'])
  expect(countedOf(w)).toEqual({ 'ui-0000': { startedAt: STARTED, attempts: 1, justAsked: true } })
})

test('close: another exit -> noted and counted, not remembered as asked', async ($, on) => {
  const w = engine(on, { ...OFF, advance: [], board: closeBoard(), closeAskExits: [1] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(countedOf(w)).toEqual({ 'ui-0000': { startedAt: STARTED, attempts: 1, justAsked: true } })
  expect(memoryOf(w).closeAsked).toEqual({})
  expect(logOf(w)).toContain('close of ui failed (exit 1)')
})

// T2 t2m3: a run the engine refuses (timeout, denial) throws; caught, noted and counted, so it stops at CLOSE_ATTEMPTS.
test('close: a close-ask run that throws -> noted and counted; two per run, then no more', async ($, on) => {
  const w = engine(on, { ...OFF, advance: [], board: closeBoard(), closeAskFails: true })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(countedOf(w)).toEqual({ 'ui-0000': { startedAt: STARTED, attempts: 1, justAsked: true } })
  expect(memoryOf(w).closeAsked).toEqual({})
  expect(logOf(w)).toContain('close of ui failed: ')
  await w.clock.advance(2 * MIN)
  await w.clock.advance(2 * MIN)
  expect(countedOf(w)).toEqual({ 'ui-0000': { startedAt: STARTED, attempts: 2 } })
  expect(w.closeAsks()).toEqual(['ui-0000', 'ui-0000'])
})

test('close: one ask per tick, two per run, then the next closeByCoordinator row', async ($, on) => {
  const w = engine(on, { ...OFF, advance: [], board: closeBoard([session('guns'), idleReopened('ui'), idleReopened('map')]) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.closeAsks()).toEqual(['ui-0000'])
  await w.clock.advance(2 * MIN)
  await w.clock.advance(2 * MIN)
  await w.clock.advance(2 * MIN)
  expect(w.closeAsks()).toEqual(['ui-0000', 'ui-0000', 'map-0000', 'map-0000'])
  await w.clock.advance(2 * MIN)
  expect(w.closeAsks().length).toBe(4)
})

// j169 final review I1: an exit-0 ask the extension refused (the tab on screen in the window in use) still counts;
// once the board's userQuietMinutes pass since the last ask, the run gets CLOSE_ATTEMPTS again. An older board
// without the field: never asked again for that run.
test('close: two asks per run, then a third once userQuietMinutes (board) pass since the last', async ($, on) => {
  const w = engine(on, { ...OFF, advance: [], board: () => ({ ...closeBoard()(), userQuietMinutes: 30 }) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(2 * MIN)
  expect(w.closeAsks()).toEqual(['ui-0000', 'ui-0000'])
  const last = memoryOf(w).closes?.['ui-0000']?.at ?? 0
  for (let tick = 0; tick < 20 && w.closeAsks().length === 2; tick++) await w.clock.advance(2 * MIN)
  expect(w.closeAsks()).toEqual(['ui-0000', 'ui-0000', 'ui-0000'])
  const third = memoryOf(w).closes?.['ui-0000']?.at ?? 0
  expect(third - last).toBeGreaterThanOrEqual(30 * MIN) // none before the wait
  expect(third - last).toBeLessThan(33 * MIN) // the first tick after it
  expect(countedOf(w)).toEqual({ 'ui-0000': { startedAt: STARTED, attempts: 1, justAsked: true } })
})

test('close: an older board without userQuietMinutes never asks a third time for the run', async ($, on) => {
  const w = engine(on, { ...OFF, advance: [], board: closeBoard() })
  await $.session.start(START)
  await w.clock.advance(10_000)
  for (let tick = 0; tick < 20; tick++) await w.clock.advance(2 * MIN)
  expect(w.closeAsks()).toEqual(['ui-0000', 'ui-0000'])
})

test('close: the row gone on a later board -> one news line for the next wake; still running -> none', async ($, on) => {
  const w = engine(on, { ...OFF, advance: [], board: closeBoard() })
  await $.session.start(START)
  await w.clock.advance(10_000)
  w.world.board = closeBoard([session('guns'), idleReopened('ui', { closeByCoordinator: false })])
  await w.clock.advance(2 * MIN)
  expect(memoryOf(w).news.filter(n => n.key === 'closed:ui-0000')).toEqual([])
  expect(memoryOf(w).closeAsked).toEqual({ 'ui-0000': 'ui' })
  w.world.board = closeBoard([session('guns')])
  await w.clock.advance(2 * MIN)
  expect(memoryOf(w).news.filter(n => n.key === 'closed:ui-0000')).toEqual([{ key: 'closed:ui-0000', text: 'closed ui (idle, nothing queued)' }])
  expect(memoryOf(w).closeAsked).toEqual({})
  expect(memoryOf(w).closes).toEqual({})
})

test('close: another session never asks', async ($, on) => {
  const w = engine(on, { ...OFF, advance: [], board: closeBoard(undefined, false) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.closeAsks()).toEqual([])
  await w.clock.advance(2 * MIN)
  expect(w.closeAsks()).toEqual([])
})

// T2 t2m5: the coordinator's own row is skipped by id, never asked; a closeByCoordinator row behind it is asked.
test('close: the coordinator is never asked; the closeByCoordinator row after it is', async ($, on) => {
  const rows = [session('coordinator', { id: 'co-id', startedAt: STARTED, closeByCoordinator: true }), idleReopened('ui')]
  const w = engine(on, { ...OFF, advance: [], board: closeBoard(rows) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.closeAsks()).toEqual(['ui-0000'])
})

// j169 review I1: a reopened session seen running is forgotten; closed again the same day, it is reopened again.
test('reopen: memory cleared once the session runs -> reopened again the same day after a close', async ($, on) => {
  const tried = { reopens: { 'ui-0000': { day: '2026-10-13', attempts: 2, at: NOW - 20 * MIN } } }
  const running = () => ({ ...reopenBoard({ closedBars: [closedBar('map')], planNotRunning: [] })(),
    sessions: [session('guns', { countsAsWorking: true }), session('ui')] })
  const w = engine(on, { ...OFF, advance: [], board: running, store: { [MEMORY_KEY]: tried } })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(memoryOf(w).reopens).toEqual({ 'ui-0000': { day: '2026-10-13', attempts: 0, at: NOW - 20 * MIN, total: 2 } })
  w.world.board = reopenBoard()
  await w.clock.advance(2 * MIN)
  expect(JSON.parse(w.writes.get(REOPEN)!).id).toBe('ui-0000')
})

test('memory is keyed by one drive-letter case: a c: root and a C: root share it (j187 review M4)', async ($, on) => {
  const told = { rolled: { day: ROLL.day, dropped: ROLL.dropped }, delivered: { dayroll: { sig: ROLL.day, at: NOW - 30 * MIN } } }
  const lower = IS_POSIX_HOST ? PROJECT_NATIVE : `c${PROJECT_NATIVE.slice(1)}`
  const w = engine(on, { board: autonomousQuiet, dayRoll: [ROLL, ROLL], root: lower, store: { [MEMORY_KEY]: told } })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(6 * MIN)
  expect(w.prompts).toEqual([])
  expect([...w.store.keys()].filter(k => k.startsWith('memory:'))).toEqual([MEMORY_KEY])
})
