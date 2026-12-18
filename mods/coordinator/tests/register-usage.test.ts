import { expect } from 'claude-code/testing'
import { test, MIN, SEP, PROJECT, ROBIN_HOME, DATA, ROLES, SESSIONS_PY, CONFIG_DIR, slashes, session, board,
  quiet, engine, START, published, AS_COORDINATOR, logged, held, working } from './world.ts'

// -- the usage budget and the side bar's requests (stage B) -----------------------------------------

const LIMITS = [
  { kind: 'five_hour', percentUsed: 12.5, resetsAt: '2026-10-13T23:00:00Z' },
  { kind: 'seven_day', percentUsed: 42, resetsAt: '2026-10-17T07:00:00Z' },
]
const measured = (rateLimits: object[], changed: string[]) =>
  ({ context: { tokens: 0, window: 1, percent: 0 }, rateLimits, changed }) as never
const READING = { at: '2026-10-13T19:59:00.000Z', sevenDay: { percentUsed: 30, resetsAt: '2026-10-17T07:00:00Z' }, fiveHour: null }

test('every session of a set-up project saves its rate-limit reading through sessions.py when a window moves', async ($, on) => {
  const w = engine(on, { board: () => board([], false), boardUsage: READING }) // a reading on the board: budget must still not run
  await $.session.start(START)
  await w.clock.advance(10_000)
  await $.session.measure(measured(LIMITS, ['rateLimits']))
  await w.clock.advance(0)
  expect(w.usages()).toEqual([{
    argv: ['python', SESSIONS_PY, 'usage', '--seven-day', '42', '--seven-day-resets', '2026-10-17T07:00:00Z',
      '--five-hour', '12.5', '--five-hour-resets', '2026-10-13T23:00:00Z'],
    env: AS_COORDINATOR, cwd: PROJECT,
  }])
  await $.session.measure(measured(LIMITS, ['context']))
  await $.session.measure(measured([], ['rateLimits']))
  await w.clock.advance(0)
  expect(w.usages().length).toBe(1)
  expect(w.budgets()).toEqual([]) // not the coordinator: it only saves the reading
  expect(w.writes.has(`${ROLES}/_usage.json`)).toBe(false)
})

test('in a project not set up for /sessions, no reading is saved', async ($, on) => {
  const w = engine(on, { setUp: false })
  await $.session.start(START)
  await $.session.measure(measured(LIMITS, ['rateLimits']))
  await w.clock.advance(0)
  expect(w.usages()).toEqual([])
})

test('a reading measured before the first tick still runs the right python', async ($, on) => {
  const w = engine(on, {})
  await $.session.measure(measured(LIMITS, ['rateLimits']))
  await w.clock.advance(0)
  expect(w.usages().map(r => r.argv[0])).toEqual(['python'])
  expect(w.usages()[0].env).toEqual(AS_COORDINATOR)
})

// F14: the measure hook never waits on python: the run goes off its path, one at a time, the newest reading next.
test('a rate-limit reading is saved off the measure hook, one run at a time, the newest reading after it', async ($, on) => {
  const w = engine(on, { board: () => board([], false), usageHeld: true })
  await $.session.start(START)
  await w.clock.advance(10_000)
  const reading = (percentUsed: number) => [{ kind: 'five_hour', percentUsed, resetsAt: '2026-10-13T23:00:00Z' }]
  let returned = false
  void Promise.resolve($.session.measure(measured(reading(10), ['rateLimits']))).then(() => { returned = true })
  await w.clock.advance(0)
  expect(returned).toBe(true)
  expect(w.usages().length).toBe(1)
  expect(w.usageWaiting.length).toBe(1) // still running
  await $.session.measure(measured(reading(11), ['rateLimits']))
  await $.session.measure(measured(reading(12), ['rateLimits']))
  await w.clock.advance(0)
  expect(w.usages().length).toBe(1)
  w.releaseUsage()
  await w.clock.advance(0)
  expect(w.usages().map(r => r.argv[4])).toEqual(['10', '12'])
  w.releaseUsage()
  await w.clock.advance(0)
  expect(w.usages().length).toBe(2)
  expect(w.timeouts).toEqual([6_000, 6_000])
})

// N3: a run that never ends (its callback dropped) must not block every later reading.
test('a usage run stuck past twice its timeout no longer blocks the newest reading', async ($, on) => {
  const w = engine(on, { board: () => board([], false), usageHeld: true })
  await $.session.start(START)
  await w.clock.advance(10_000)
  const reading = (percentUsed: number) => [{ kind: 'five_hour', percentUsed, resetsAt: '2026-10-13T23:00:00Z' }]
  await $.session.measure(measured(reading(10), ['rateLimits']))
  await w.clock.advance(0)
  expect(w.usages().length).toBe(1)
  await w.clock.advance(5_000)
  await $.session.measure(measured(reading(11), ['rateLimits']))
  await w.clock.advance(0)
  expect(w.usages().length).toBe(1) // still within the bound
  await w.clock.advance(8_000)
  await $.session.measure(measured(reading(12), ['rateLimits']))
  await w.clock.advance(0)
  expect(w.usages().map(r => r.argv[4])).toEqual(['10', '12'])
})

test('the coordinator gives each newer reading on the board to sessions.py budget, as itself, after it reads it', async ($, on) => {
  const w = engine(on, { boardUsage: READING })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.budgets()).toEqual([{
    argv: ['python', SESSIONS_PY, 'budget', '--percent', '30', '--resets-at', '2026-10-17T07:00:00Z', '--at', READING.at],
    env: AS_COORDINATOR, cwd: PROJECT,
  }])
  const order = w.runs.map(r => r.argv[2]).filter(Boolean)
  expect(order.indexOf('board')).toBeLessThan(order.indexOf('budget'))
  await w.clock.advance(2 * MIN)
  expect(w.budgets().length).toBe(1)
  w.world.boardUsage = { at: '2026-10-13T20:03:00.000Z', sevenDay: { percentUsed: 31, resetsAt: null }, fiveHour: null }
  await w.clock.advance(2 * MIN)
  expect(w.budgets().map(r => r.argv.slice(2))).toEqual([
    ['budget', '--percent', '30', '--resets-at', '2026-10-17T07:00:00Z', '--at', READING.at],
    ['budget', '--percent', '31', '--at', '2026-10-13T20:03:00.000Z'],
  ])
})

test('a failed budget run is tried again each tick but noted once an hour', async ($, on) => {
  // No line: the screen-share looks rest (D-F5), so the long advance runs few timers.
  const w = engine(on, { boardUsage: READING, budgetExit: 2, hereLine: '' })
  await $.session.start(START)
  await w.clock.advance(10_000)
  const failures = () => published(w).mod.log.filter((line: string) => line.includes('budget failed')).length
  expect(w.budgets().length).toBe(1)
  await w.clock.advance(2 * MIN) // the log is published by the next tick's board write
  expect(failures()).toBe(1)
  expect(logged(w, 'budget failed (exit 2): The accounts registry is damaged')).toBe(true)
  await w.clock.advance(20 * MIN)
  expect(w.budgets().length).toBeGreaterThan(5) // retried every tick
  expect(failures()).toBe(1)
  await w.clock.advance(43 * MIN)
  expect(failures()).toBe(2)
})

test("a reading that spends today's share reads the board again at once, not on the next beat", async ($, on) => {
  // Final review 1b M3: budget runs after the board, so the board this tick read predates the spend (j275: its notice).
  const w = engine(on, { boardUsage: READING, budgetReply: { used: 20, spent: true, justSpent: true } })
  await $.session.start(START)
  await w.clock.advance(1_000) // the first tick, budget included
  const read = w.boards().length
  expect(w.budgets().length).toBe(1)
  await w.clock.advance(4_000) // a poke follows in 3 s; the beat would wait 10
  expect(w.boards().length).toBe(read + 1)
})

test('a reading the ledger already holds is not given again, as after a reload', async ($, on) => {
  const held = () => ({ ...board([session('guns')]), budget: { weekDays: 5, date: '2026-10-13', used: 4, last: 30, resetsAt: null, at: READING.at, budget: 20, usedToday: 4 } })
  const w = engine(on, { boardUsage: READING, board: held })
  await $.session.start(START)
  await w.clock.advance(5 * MIN)
  expect(w.budgets()).toEqual([])
})

test('a reading without the seven-day window, or none at all, gives sessions.py nothing', async ($, on) => {
  const w = engine(on, { boardUsage: { at: READING.at, sevenDay: null, fiveHour: { percentUsed: 3 } } })
  await $.session.start(START)
  await w.clock.advance(5 * MIN)
  w.world.boardUsage = undefined
  await w.clock.advance(5 * MIN)
  expect(w.budgets()).toEqual([])
})

test("the page's usage figures are the freshest reading: a session's newer than the coordinator's own", async ($, on) => {
  const w = engine(on, { boardUsage: READING, usage: [{ kind: 'seven_day', percentUsed: 20, resetsAt: '2026-10-17T07:00:00Z' }] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(published(w).usage).toEqual({ fiveHour: null, sevenDay: { percentUsed: 30, resetsAt: '2026-10-17T07:00:00Z' }, readAt: READING.at })
})

test('side-bar requests are applied by sessions.py requests within ten seconds, then the board, and the page shows what each said', async ($, on) => {
  const said = { id: '1791316810000-a1b2', ok: true, said: 'Day set: autonomous mode, 4 working at once, at most 50 tasks.' }
  const w = engine(on, { requestReplies: [said] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  w.world.requests = ['1791316810000-a1b2.json']
  await w.clock.advance(10_000)
  expect(w.requestRuns()).toEqual([{ argv: ['python', SESSIONS_PY, 'requests'], env: AS_COORDINATOR, cwd: PROJECT }])
  expect(w.boards().length).toBe(2)
  const shown = published(w).mod.requests
  expect(shown.map((r: { id: string; ok: boolean; said: string }) => [r.id, r.ok, r.said])).toEqual([[said.id, true, said.said]])
  expect(typeof shown[0].at).toBe('string')
  await w.clock.advance(30_000)
  expect(w.requestRuns().length).toBe(1)
})

test('a request still being written (.json.tmp) waits', async ($, on) => {
  const w = engine(on, { requests: ['1791316810000-a1b2.json.tmp'] })
  await $.session.start(START)
  await w.clock.advance(30_000)
  expect(w.requestRuns()).toEqual([])
})

test('a session that is not the coordinator never applies a request', async ($, on) => {
  const w = engine(on, { board: () => board([], false), requests: ['1791316810000-a1b2.json'] })
  await $.session.start(START)
  await w.clock.advance(30_000)
  expect(w.requestRuns()).toEqual([])
})

test('a requests run that fails is noted and tried again a minute later, not every ten seconds', async ($, on) => {
  const w = engine(on, { requestsExit: 2 })
  await $.session.start(START)
  await w.clock.advance(10_000)
  w.world.requests = ['1791316810000-a1b2.json']
  await w.clock.advance(30_000)
  expect(w.requestRuns().length).toBe(1)
  await w.clock.advance(40_000)
  expect(w.requestRuns().length).toBe(2)
  await w.clock.advance(MIN) // the two-minute tick publishes the log
  expect(published(w).mod.log.some((line: string) => line.includes('requests failed (exit 2)'))).toBe(true)
})

test('a changed sessions database refreshes the board within ten seconds', async ($, on) => {
  const w = engine(on, { roles: { 'sessions.db': 1 } })
  await $.session.start(START)
  await w.clock.advance(30_000)
  expect(w.boards().length).toBe(1)
  w.world.roles!['sessions.db'] = 2
  await w.clock.advance(10_000)
  expect(w.boards().length).toBe(2)
  w.world.roles!['sessions.db-journal'] = 3
  await w.clock.advance(30_000)
  expect(w.boards().length).toBe(2)
})

test("a change to one of Claude Code's session files alone refreshes the board within ten seconds; one seen within 30 s of a cycle's start, 30 s after it", async ($, on) => {
  const w = engine(on, { roles: { 'sessions.db': 1 }, claudeSessions: { '4242.json': 1 } })
  await $.session.start(START)
  await w.clock.advance(30_000)
  expect(w.boards().length).toBe(1)
  w.world.claudeSessions!['4242.json'] = 2
  await w.clock.advance(10_000)
  expect(w.boards().length).toBe(2)
  w.world.claudeSessions!['9999.json'] = 3 // a session that started
  await w.clock.advance(30_000) // j597: seen within 30 s of the last cycle's start, it waits until 30 s after it
  expect(w.boards().length).toBe(3)
})

test("a .key file or a non-json file in Claude Code's sessions folder starts no board run", async ($, on) => {
  const w = engine(on, { roles: { 'sessions.db': 1 }, claudeSessions: { '4242.json': 1, '4242.key': 1 } })
  await $.session.start(START)
  await w.clock.advance(30_000)
  expect(w.boards().length).toBe(1)
  w.world.claudeSessions!['4242.key'] = 2
  w.world.claudeSessions!['notes.txt'] = 3
  w.world.claudeSessions!['4242.json.tmp'] = 4
  await w.clock.advance(30_000)
  expect(w.boards().length).toBe(1)
})

test('with CLAUDE_CONFIG_DIR set, that folder\'s sessions are watched, not the home folder\'s', async ($, on) => {
  const w = engine(on, { roles: { 'sessions.db': 1 }, configDir: CONFIG_DIR.split('/').join(SEP), claudeSessions: { '4242.json': 1 } })
  await $.session.start(START)
  await w.clock.advance(30_000)
  expect(w.boards().length).toBe(1)
  w.world.claudeSessions!['4242.json'] = 2
  await w.clock.advance(10_000)
  expect(w.boards().length).toBe(2)
  const listed = w.listings.map(slashes) // the engine hands the mock its own separators
  expect(listed).toContain(`${CONFIG_DIR}/sessions`)
  expect(listed).not.toContain(`${ROBIN_HOME}/.claude/sessions`)
})

test("with no Claude Code sessions folder, the beat still follows the sessions database", async ($, on) => {
  const w = engine(on, { roles: { 'sessions.db': 1 } })
  await $.session.start(START)
  await w.clock.advance(30_000)
  expect(w.boards().length).toBe(1)
  w.world.roles!['sessions.db'] = 2
  await w.clock.advance(10_000)
  expect(w.boards().length).toBe(2)
})

test('once a day per project, in any session: the sessions database is backed up', async ($, on) => {
  // No line: the screen-share looks rest (D-F5), so the long advance runs few timers.
  const w = engine(on, { board: () => board([session('guns')], false), hereLine: '' })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.backups()).toEqual([['backup']])
  await w.clock.advance(23 * 60 * MIN)
  expect(w.backups().length).toBe(1)
  await w.clock.advance(61 * MIN)
  expect(w.backups()).toEqual([['backup'], ['backup']])
})

test('a backup that fails is noted and tried the next day; the board goes on', async ($, on) => {
  const w = engine(on, { backupExit: 1 })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.boards().length).toBe(1)
  expect(published(w).mod.log.some((line: string) => line.includes('backup failed (exit 1)'))).toBe(true)
  await w.clock.advance(2 * MIN)
  expect(w.backups().length).toBe(1)
})

test('in a project not set up for /sessions: no backup', async ($, on) => {
  const w = engine(on, { setUp: false })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.backups()).toEqual([])
  expect(w.dailies()).toEqual([])
})

test('after the daily backup: the export snapshot is written, its check line noted', async ($, on) => {
  const w = engine(on, {})
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.dailies()).toEqual(['backup', 'snapshot'])
  expect(published(w).mod.log.some((line: string) => line.includes('snapshot: Snapshot: x (as_of s, 1 projects, 2 jobs). Check: pass'))).toBe(true)
})

test('once a day per project, in any session: the export snapshot, each time after the backup', async ($, on) => {
  // No line: the screen-share looks rest (D-F5), so the long advance runs few timers.
  const w = engine(on, { board: () => board([session('guns')], false), hereLine: '' })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.dailies()).toEqual(['backup', 'snapshot'])
  await w.clock.advance(23 * 60 * MIN)
  expect(w.dailies()).toEqual(['backup', 'snapshot'])
  await w.clock.advance(61 * MIN)
  expect(w.dailies()).toEqual(['backup', 'snapshot', 'backup', 'snapshot'])
})

test('a daily step that fails with only stderr notes its stderr: an old sessions.py without snapshot', async ($, on) => {
  const w = engine(on, { snapshotExit: 2, snapshotStderr: "sessions.py: error: argument command: invalid choice: 'snapshot'\n" })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(published(w).mod.log.some((line: string) => line.includes("snapshot failed (exit 2): sessions.py: error: argument command: invalid choice: 'snapshot'"))).toBe(true)
})

test('a snapshot whose check fails is noted and tried the next day; the board goes on', async ($, on) => {
  const w = engine(on, { snapshotExit: 1 })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.boards().length).toBe(1)
  expect(published(w).mod.log.some((line: string) => line.includes('snapshot failed (exit 1): Snapshot: x Check: FAIL as_of; not replaced'))).toBe(true)
  await w.clock.advance(2 * MIN)
  expect(w.dailies()).toEqual(['backup', 'snapshot'])
})

const TOKENS = ['tokens', '--update', '--detach', '--if-older', '60', '--quiet']

test('once an hour, in any session: the token scan is started detached', async ($, on) => {
  // No line: the screen-share looks rest (D-F5), so the long advance runs few timers.
  const w = engine(on, { board: () => board([session('guns')], false), hereLine: '' })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.tokenRuns()).toEqual([TOKENS])
  await w.clock.advance(2 * MIN)
  expect(w.tokenRuns().length).toBe(1)
  await w.clock.advance(61 * MIN)
  expect(w.tokenRuns()).toEqual([TOKENS, TOKENS])
})

test('a token scan that will not start is noted and tried again in an hour; the board goes on', async ($, on) => {
  const w = engine(on, { tokensExit: 1 })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.boards().length).toBe(1)
  expect(published(w).mod.log.some((line: string) => line.includes('tokens failed (exit 1)'))).toBe(true)
  await w.clock.advance(2 * MIN)
  expect(w.tokenRuns().length).toBe(1)
  expect(w.boards().length).toBe(2)
})

// j74: the Fable weekly window, read headless by `sessions.py usage --fable`, the coordinator's alone, every 30 minutes.
test('the coordinator reads the Fable week on its first tick, then not again within 30 minutes', async ($, on) => {
  // No line: the screen-share looks rest (D-F5), so the long advance runs few timers.
  const w = engine(on, { hereLine: '' })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.fableRuns().map(r => ({ argv: r.argv, env: r.env, cwd: r.cwd }))).toEqual([
    { argv: ['python', SESSIONS_PY, 'usage', '--fable'], env: { CLAUDE_PID: '27664', CLAUDE_CODE_SESSION_ID: 'co-id', SINTER_CALLER: 'mod' }, cwd: PROJECT },
  ])
  await w.clock.advance(28 * MIN)
  expect(w.fableRuns().length).toBe(1)
  await w.clock.advance(3 * MIN)
  expect(w.fableRuns().length).toBe(2)
})

test('a session not the coordinator never reads the Fable week', async ($, on) => {
  // No line: the screen-share looks rest (D-F5), so the long advance runs few timers.
  const w = engine(on, { board: () => board([session('guns')], false), hereLine: '' })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(31 * MIN)
  expect(w.boards().length).toBeGreaterThan(0)
  expect(w.fableRuns()).toEqual([])
})

test('a failed Fable reading is noted once an hour and the tick goes on', async ($, on) => {
  // No line: the screen-share looks rest (D-F5), so the long advance runs few timers.
  const w = engine(on, { fableExit: 1, hereLine: '' })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.writes.get(DATA)?.startsWith('window.__BOARD__ = {')).toBe(true)
  const failures = () => published(w).mod.log.filter((line: string) => line.includes('Fable reading failed')).length
  await w.clock.advance(2 * MIN)
  expect(failures()).toBe(1)
  expect(logged(w, 'Fable reading failed (exit 1): Fable week: no reading (no answer within 60 s)')).toBe(true)
  await w.clock.advance(29 * MIN)
  expect(w.fableRuns().length).toBe(2)
  expect(failures()).toBe(1)
  await w.clock.advance(31 * MIN)
  expect(w.fableRuns().length).toBe(3)
  expect(failures()).toBe(2)
})

test('a Fable reading that never answers does not hold the tick', async ($, on) => {
  const w = engine(on, { fableFails: true })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.fableRuns().length).toBe(1)
  await w.clock.advance(2 * MIN)
  expect(w.boards().length).toBe(2)
  expect(logged(w, 'Fable reading failed')).toBe(true)
})

test("in usage --fable's headless claude (SINTER_USAGE_PROBE=1) the mod starts nothing", async ($, on) => {
  const w = engine(on, { probe: true })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.runs.filter(r => r.argv[0].startsWith('python'))).toEqual([])
})

const SKILL_CALL = { tool: 'Skill', skill: 'superpowers:brainstorming', args: 'Jobs on the board' } as const

test('a workflow skill the session runs goes to sessions.py once, as an event file in the project', async ($, on) => {
  const w = engine(on, {})
  const result = await $.tool.call(SKILL_CALL) // before any tick: the process id is read first (R32)
  expect(result.text).toBe('ok')
  expect(w.toolRuns).toEqual(['Skill'])
  expect(w.jobRuns().length).toBe(1)
  expect(w.runs.find(r => r.argv[2] === 'job')?.env?.CLAUDE_PID).toBe('27664')
  const [, flag, path] = w.jobRuns()[0]
  expect(flag).toBe('--event-file')
  expect(path.startsWith(`${ROLES}/events/`) && path.endsWith('.json')).toBe(true)
  expect(w.events()).toEqual([{ kind: 'skill', skill: 'superpowers:brainstorming', args: 'Jobs on the board' }])
})

test('a shell command goes only when it runs a plan script or meets a gate pattern from the board', async ($, on) => {
  const w = engine(on, { board: () => ({ ...quiet(), gates: ['Scripts[\\\\/]netcheck\\.ps1\\b'] }) })
  await $.session.start(START)
  await w.clock.advance(1_000) // the first tick reads the board and its gate patterns
  await $.tool.call({ tool: 'Bash', command: 'git status' })
  expect(w.jobRuns().length).toBe(0)
  await $.tool.call({ tool: 'Bash', command: 'bash scripts/task-start docs/plan.md 3' })
  await $.tool.call({ tool: 'PowerShell', command: 'Scripts\\netcheck.ps1' })
  expect(w.events()).toEqual([
    { kind: 'shell', command: 'bash scripts/task-start docs/plan.md 3' },
    { kind: 'shell', command: 'Scripts\\netcheck.ps1' },
  ])
})

test('task-done carries the end of its answer, where the ledger line is', async ($, on) => {
  const w = engine(on, { toolText: `${'x'.repeat(3000)}\nledger: Task 3: complete` })
  await $.tool.call({ tool: 'Bash', command: 'task-done docs/plan.md 3 abc -- pytest' })
  const [event] = w.events()
  expect(event.resultText.length).toBe(2048)
  expect(event.resultText.endsWith('ledger: Task 3: complete')).toBe(true)
})

test('a refused or failed call moves nothing', async ($, on) => {
  const w = engine(on, { toolAnswer: { deny: 'not allowed' } })
  await $.tool.call(SKILL_CALL)
  w.world.toolAnswer = { isError: true, result: 'boom', text: 'boom' }
  await $.tool.call(SKILL_CALL)
  expect(w.jobRuns().length).toBe(0)
})

test('a typed command goes to sessions.py as the Skill call does', async ($, on) => {
  // The kit's command.run carries no origin: a plugin's run is tested pure, in jobs.test.ts (R16).
  const w = engine(on, {})
  await $.command.run({ command: 'superpowers:brainstorming', args: 'x' })
  expect(w.jobRuns().length).toBe(1)
  expect(w.events()).toEqual([{ kind: 'skill', skill: 'superpowers:brainstorming', args: 'x' }])
})

test("a subagent's call moves nothing", async ($, on) => {
  const w = engine(on, {})
  await $.tool.call({ ...SKILL_CALL, agentId: 'a1' } as never)
  expect(w.toolRuns).toEqual(['Skill'])
  expect(w.jobRuns().length).toBe(0)
})

test('a failed event run is tried once more after two seconds, then noted; the call keeps its result and ran once', async ($, on) => {
  const w = engine(on, { jobExits: [2, 2] })
  await $.session.start(START)
  await w.clock.advance(1_000)
  const call = $.tool.call(SKILL_CALL)
  await w.clock.advance(2_000)
  const result = await call
  expect(result.text).toBe('ok')
  expect(w.toolRuns).toEqual(['Skill'])
  expect(w.jobRuns().length).toBe(2)
  await w.clock.advance(2 * MIN) // the next tick publishes the log
  expect(logged(w, 'job event failed (exit 2')).toBe(true)
})

test('a failed run its retry saves is not noted', async ($, on) => {
  const w = engine(on, { jobExits: [2, 0] })
  await $.session.start(START)
  await w.clock.advance(1_000)
  const call = $.tool.call(SKILL_CALL)
  await w.clock.advance(2_000)
  await call
  expect(w.jobRuns().length).toBe(2)
  await w.clock.advance(2 * MIN)
  expect(logged(w, 'job event failed')).toBe(false)
})

test('an event that cannot be written is noted; the call keeps its result and ran once', async ($, on) => {
  const w = engine(on, { eventWriteFails: true })
  await $.session.start(START)
  await w.clock.advance(1_000)
  const result = await $.tool.call(SKILL_CALL)
  expect(result.text).toBe('ok')
  expect(w.toolRuns).toEqual(['Skill'])
  expect(w.jobRuns().length).toBe(0)
  await w.clock.advance(2 * MIN + 2_000) // the next tick publishes the log
  expect(logged(w, 'job event not written')).toBe(true) // final review M2
})

test('in a project not set up for /sessions, no event', async ($, on) => {
  const w = engine(on, { setUp: false })
  await $.tool.call(SKILL_CALL)
  expect(w.jobRuns().length).toBe(0)
})
