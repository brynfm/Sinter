import { expect } from 'claude-code/testing'
import { test, NOW, MIN, PROJECT, DASHBOARD, SESSIONS_PY, session, board, PANE_PROPS, engine, START, turnDone,
  logged, mountPane } from './world.ts'

// -- the sessions tool: sessions.py with no shell (j105, Robin 2026-10-15) --------------------------------------------

const TOOL = 'mcp__coordinator__sessions'
const toolRunsOf = (w: { runs: { argv: string[]; stdin?: string }[] }) =>
  w.runs.filter(r => r.argv[0].startsWith('python') && ['status', 'backlog', 'jobs'].includes(r.argv[2]))

test('in a project set up for /sessions, each session registers the sessions tool at its start, in the tool list', async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.session.start(START)
  await w.clock.advance(1_000)
  expect(w.registered.map(r => (r as { name: string; isDeferred: boolean }).name)).toEqual(['sessions'])
  expect((w.registered[0] as { isDeferred: boolean }).isDeferred).toBe(false)
})

test('in a project not set up: no tool', async ($, on) => {
  const w = engine(on, { setUp: false })
  await $.session.start(START)
  await w.clock.advance(1_000)
  expect(w.registered).toEqual([])
})

test("a call runs sessions.py as the session, the words whole, a handover's text on standard input", async ($, on) => {
  const w = engine(on, { board: () => board([], false), toolOut: 'Recorded as j9.\n' })
  const result = await $.tool.call({ tool: TOOL, args: ['backlog', 'add', '--from', 'ab12cd34', '--job', `Robin's "gun"`], text: 'All of it.' } as never)
  expect(toolRunsOf(w)).toEqual([{
    argv: ['python', SESSIONS_PY, 'backlog', 'add', '--from', 'ab12cd34', '--job', `Robin's "gun"`, '--text-file', '-'],
    env: { CLAUDE_PID: '27664', CLAUDE_CODE_SESSION_ID: 'co-id', SINTER_CALLER: 'tool' }, cwd: PROJECT, stdin: 'All of it.',
  }])
  // The engine holds a registered tool's answer to its output schema: `result` a string, never an object.
  expect(result).toEqual({ result: 'Recorded as j9.' })
  await w.clock.advance(1_000)
  expect(w.heres().length).toBe(1)
})

test("a subagent's write is refused with no run; its read runs", async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  const refused = await $.tool.call({ tool: TOOL, args: ['status', '--doing', 'x'], agentId: 'a1' } as never)
  const said = (refused as { text: string }).text
  expect(said).toContain('from a subagent is refused')
  expect(refused).toEqual({ isError: true, result: said, text: said })
  expect(toolRunsOf(w)).toEqual([])
  await $.tool.call({ tool: TOOL, args: ['jobs'], agentId: 'a1' } as never)
  expect(toolRunsOf(w).map(r => r.argv[2])).toEqual(['jobs'])
})

test('in VS Code a set-up session opens its pane at start, fills it from here --json, and the line comes with it', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'] })
  await $.session.start(START)
  await w.clock.advance(1)
  expect(w.opens).toEqual([{ id: 'session', title: 'Session' }])
  expect(w.commands).toEqual(['session-pane'])
  expect(w.paneRuns().length).toBe(1)
  expect(w.statuses.at(-1)).toBe('j2 build · next j3')
  const ui = await mountPane($)
  expect((await ui.find({ text: /^guns · busy$/ }))?.text).toBe('guns · busy')
  expect(await ui.find({ type: 'Text', text: /^\+ j2 build · 30 min$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^Fit the gun$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^\+ j3 intake · 30 min$/ })).toBeDefined()
})

test('a job row opens to its text and history on a press, and closes on the next', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'] })
  await $.session.start(START)
  await w.clock.advance(1)
  const ui = await mountPane($)
  expect(await ui.find({ type: 'Text', text: /Text of j3/ })).toBeUndefined()
  await ui.press({ key: 'job-3' })
  expect((await ui.find({ type: 'Text', text: /Text of j3/ }))?.text).toBe('  Text of j3.')
  await ui.press({ key: 'job-3' })
  expect(await ui.find({ type: 'Text', text: /Text of j3/ })).toBeUndefined()
})

// j271: a narrow pane cut the job row at its edge. The press target is the short head; the rest wraps under it.
test('a job row is a short head to press, then the rest, wrapped', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'] })
  await $.session.start(START)
  await w.clock.advance(1)
  const ui = await mountPane($)
  expect((await ui.find({ key: 'job-3' }))?.text).toBe('+ j3 intake · 30 min')
  const rest = await ui.find({ type: 'Text', text: /^Paint it$/ })
  expect(rest?.props.wrap).toBe('wrap')
})

test('in a terminal no pane opens by itself, and the line stays plain', async ($, on) => {
  const w = engine(on, { surfaces: ['terminal'] })
  await $.session.start(START)
  await w.clock.advance(1)
  expect(w.opens).toEqual([])
  expect(w.paneRuns().length).toBe(0)
  expect(w.heres().length).toBe(1)
})

test('outside a set-up project: no pane and no command', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'], setUp: false })
  await $.session.start(START)
  await w.clock.advance(1)
  expect([w.opens, w.commands]).toEqual([[], []])
})

test('with the pane option off none opens by itself, and /session-pane still opens it', { options: { pane: false } }, async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'] })
  await $.session.start(START)
  await w.clock.advance(1)
  expect(w.opens).toEqual([])
  await $.command.run({ command: 'session-pane', args: '' })
  await w.clock.advance(1)
  expect(w.opens).toEqual([{ id: 'session', title: 'Session' }])
  expect(w.paneRuns().length).toBe(1)
})

test('a surface attached after the start opens the pane once it is VS Code', async ($, on) => {
  const w = engine(on, {})
  await $.session.start(START)
  await w.clock.advance(1)
  expect(w.opens).toEqual([])
  w.world.surfaces = ['vscode']
  await $.session.attach({ surface: 'vscode', clientId: 'c1' } as never)
  await w.clock.advance(1)
  expect(w.opens).toEqual([{ id: 'session', title: 'Session' }])
})

test('closed by the person, it stays closed and reads no more; /session-pane opens it again', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'], board: () => board([], false) })
  await $.session.start(START)
  await w.clock.advance(1)
  w.panes.delete('session') // the person's close: the engine's record of the mod's panes loses it
  await $.turn.complete(turnDone('answer'))
  await w.clock.advance(1)
  expect(w.opens.length).toBe(1)
  expect(w.paneRuns().length).toBe(1) // the turn read the plain line only
  expect(w.heres().length).toBe(2)
  const answer = await $.command.run({ command: 'session-pane', args: '' })
  await w.clock.advance(1)
  expect(answer).toMatchObject({ text: 'Session pane opened.' })
  expect(w.opens.length).toBe(2)
  expect(w.paneRuns().length).toBe(2)
})

test('while open it reads again every two minutes; once closed, it stops', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'], board: () => board([], false), roles: { 'sessions.db': 1 } })
  await $.session.start(START)
  await w.clock.advance(1)
  w.world.roles!['sessions.db'] = 2 // j597: with nothing changed the read is skipped
  await w.clock.advance(2 * MIN)
  expect(w.paneRuns().length).toBe(2)
  w.panes.delete('session')
  await w.clock.advance(6 * MIN)
  expect(w.paneRuns().length).toBe(2)
})

test('a failed read clears the line and keeps the pane, which says it was not updated', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'] })
  await $.session.start(START)
  await w.clock.advance(1)
  w.world.hereExit = 1
  await $.turn.complete(turnDone('answer'))
  await w.clock.advance(1)
  expect(w.statuses.at(-1)).toBeUndefined()
  const ui = await mountPane($)
  expect(await ui.find({ type: 'Text', text: /Fit the gun/ })).toBeDefined()
  expect((await ui.find({ type: 'Text', text: /^Not updated/ }))?.text).toBe('Not updated: here --json exit 1')
})

test('an older sessions.py without here --json: the plain line still shows, the pane says why, the log notes it', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'], hereJsonExit: 2 })
  await $.session.start(START)
  await w.clock.advance(1)
  expect(w.heres().map(r => r.argv.slice(2))).toEqual([['here', '--json'], ['here']])
  expect(w.statuses.at(-1)).toBe('j51 build 3/7 · next j54')
  const ui = await mountPane($)
  expect((await ui.find({ type: 'Text', text: /^Not updated/ }))?.text).toBe(
    'Not updated: here --json exit 2: sessions.py: error: unrecognized arguments: --json (sessions.py is older than the mod: run sinter.py install --harness claude)')
  await w.clock.advance(2 * MIN + 10_000) // the coordinator publishes its log with the next board
  expect(logged(w, 'here --json exit 2')).toBe(true)
})

test('opened by itself once in this conversation, it never opens by itself again, a reload included', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'], store: { paneOpened: ['co-id'] } })
  await $.session.start(START)
  await w.clock.advance(1)
  expect(w.opens).toEqual([])
})

test('the first unasked open is kept in the store, per conversation', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'], store: { paneOpened: ['older-id'] } })
  await $.session.start(START)
  await w.clock.advance(1)
  expect(w.store.get('paneOpened')).toEqual(['older-id', 'co-id'])
  expect(w.opens.length).toBe(1)
})

test('a session drawn in a terminal as well as VS Code opens no pane by itself', async ($, on) => {
  const w = engine(on, { surfaces: ['terminal', 'vscode'] })
  await $.session.start(START)
  await w.clock.advance(1)
  expect(w.opens).toEqual([])
})

const ASK_FILE = `${DASHBOARD}/open-terminal.json`

test("the pane ends with Open terminal in VS Code; a press asks the board extension for this session's terminal", async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'] })
  await $.session.start(START)
  await w.clock.advance(1)
  const ui = await mountPane($)
  await ui.press({ key: 'terminal' })
  await w.clock.advance(1)
  const ask = JSON.parse(w.writes.get(ASK_FILE) ?? '{}')
  expect(ask.id).toBe('guns-0000')
  expect(Date.parse(ask.at)).toBeGreaterThanOrEqual(NOW)
  await w.clock.advance(10_000) // its check, done before the test ends
})

test('Open terminal sits under the session heading, above every row, so it stays put as rows come and go', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'] })
  await $.session.start(START)
  await w.clock.advance(1)
  const ui = await mountPane($)
  const shown = (await ui.findAll({})).filter(el => el.type === 'Text' || el.type === 'Button')
    .map(el => (el.key === 'terminal' ? 'BUTTON' : el.text))
  expect(shown.slice(0, 3)).toEqual(['guns · busy', 'BUTTON', 'Doing: Fit the gun'])
})

test('an ask no window took in 10 s: the pane says so, and the next press clears it; one taken says nothing', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'] })
  await $.session.start(START)
  await w.clock.advance(1)
  const ui = await mountPane($)
  await ui.press({ key: 'terminal' })
  await w.clock.advance(10_000)
  expect((await ui.find({ type: 'Text', text: /^Terminal not opened/ }))?.text).toContain('Reload the VS Code window')
  await ui.press({ key: 'terminal' })
  await w.clock.advance(1)
  expect(await ui.find({ type: 'Text', text: /^Terminal not opened/ })).toBeUndefined()
  w.writes.delete(ASK_FILE) // the extension took it
  await w.clock.advance(10_000)
  expect(await ui.find({ type: 'Text', text: /^Terminal not opened/ })).toBeUndefined()
})

test('a pane drawn in a terminal has no Open terminal', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'] })
  await $.session.start(START)
  await w.clock.advance(1)
  const ui = await $.ui.mount({ plugin: 'coordinator', surface: 'terminal', component: 'Pane', requestId: 'session', props: PANE_PROPS })
  expect(await ui.find({ text: /guns · busy/ })).toBeDefined()
  expect(await ui.find({ key: 'terminal' })).toBeUndefined()
})

test('a pane open but drawn nowhere reads the plain line only', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'], paneUnplaced: true })
  await $.session.start(START)
  await w.clock.advance(1)
  expect(w.opens.length).toBe(1)
  expect(w.paneRuns().length).toBe(0)
  expect(w.heres().length).toBe(1)
})
