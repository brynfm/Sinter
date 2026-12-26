import { expect } from 'claude-code/testing'
import { test, NOW, MIN, SEP, PROJECT, PROJECT_NATIVE, DASHBOARD, DATA, SESSIONS_PY, SESSIONS_PY_LINUX,
  CONFIG_DIR, SESSIONS_PY_CONFIG_DIR, slashes, session, board, stalled, stuck, quiet, OFF, engine, START,
  turnDone, MESSAGE, published, held, working, ROLES, EMPTY } from './world.ts'
import type { World } from './world.ts'

test('in the coordinator session: reads the board as itself, writes the page and its data, again two minutes on', async ($, on) => {
  const w = engine(on, {})
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.boards()).toEqual([
    { argv: ['python', SESSIONS_PY, 'board', '--json'], env: { CLAUDE_PID: '27664', CLAUDE_CODE_SESSION_ID: 'co-id', SINTER_CALLER: 'mod' }, cwd: PROJECT },
  ])
  expect(w.writes.get(DATA)?.startsWith('window.__BOARD__ = {')).toBe(true)
  expect(w.writes.get(DATA)).toContain('"projectName":"Acme"')
  for (const file of ['index.html', 'style.css', 'app.js']) expect(w.writes.get(`${DASHBOARD}/${file}`)).toBe(`page ${file}`)
  await w.clock.advance(2 * MIN)
  expect(w.boards().length).toBe(2)
})

test('starts once, however many starts and turns it sees', async ($, on) => {
  const w = engine(on, {})
  await $.session.start(START)
  await $.session.start(START)
  await $.turn.start({ text: 'hi', turnId: 't1' })
  await w.clock.advance(10_000)
  expect(w.boards().length).toBe(1)
})

test('starts on its first turn when no session start came', async ($, on) => {
  const w = engine(on, {})
  await $.turn.start({ text: 'hi', turnId: 't1' })
  await w.clock.advance(10_000)
  expect(w.boards().length).toBe(1)
})

test('in another session: no page, no data, a role check every ten minutes', async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.boards().length).toBe(1)
  expect([...w.writes.keys()]).toEqual([])
  await w.clock.advance(5 * MIN)
  expect(w.boards().length).toBe(1)
  await w.clock.advance(6 * MIN)
  expect(w.boards().length).toBe(2)
})

// 2026-10-14: the coordinator's own shell `cd .claude/session-roles` moved its working directory, the agreement
// was looked for there, and the board stopped for good.
test('a shell cd into a subfolder does not stop the board: the project root is where it looks and runs', async ($, on) => {
  const w = engine(on, { cwd: `${PROJECT_NATIVE}${SEP}.claude${SEP}session-roles` })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect([...new Set(w.checked)]).toEqual([`${PROJECT}/.claude/rules/sessions.md`, `${DASHBOARD.replace('dashboard', 'roadmap')}/index.html`]) // the tick's, the status line's; the page copy's
  expect(w.boards().map(r => r.cwd)).toEqual([PROJECT])
  expect(w.tidies().length).toBe(1)
  expect(w.runs.filter(r => r.argv[2] === 'tidy').map(r => r.cwd)).toEqual([PROJECT])
  expect(w.writes.get(DATA)?.startsWith('window.__BOARD__ = {')).toBe(true)
})

test('in a project not set up for /sessions: no board, a recheck every thirty minutes', async ($, on) => {
  const w = engine(on, { setUp: false })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.runs).toEqual([])
  expect([...new Set(w.checked)]).toEqual([`${PROJECT}/.claude/rules/sessions.md`])
  const checks = w.checked.length // the tick's and the status line's
  await w.clock.advance(31 * MIN)
  expect(w.checked.length).toBe(checks + 1)
})

// j159: a project set up mid-session waited for the thirty-minute recheck, and its sessions tool for a reload.
test('a project set up mid-session: sessions.py setup runs the tick now, and the sessions tool and pane register', async ($, on) => {
  const w = engine(on, { setUp: false, board: () => board([], false) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect([w.boards().length, w.registered.length, w.commands.length]).toEqual([0, 0, 0])
  w.world.setUp = true
  await $.tool.call({ tool: 'Bash', command: `python "${SESSIONS_PY}" setup` })
  await w.clock.advance(10_000)
  expect(w.boards().length).toBe(1)
  expect(w.registered.map(r => (r as { name: string }).name)).toEqual(['sessions'])
  expect(w.commands).toEqual(['session-pane'])
})

test('set up from elsewhere: the recheck that finds the agreement registers the sessions tool and pane, once', async ($, on) => {
  const w = engine(on, { setUp: false, board: () => board([], false) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  w.world.setUp = true
  await w.clock.advance(31 * MIN)
  expect(w.boards().length).toBe(1)
  await w.clock.advance(5 * MIN)
  expect(w.registered.map(r => (r as { name: string }).name)).toEqual(['sessions'])
  expect(w.commands).toEqual(['session-pane'])
  await w.clock.advance(7 * 2 * MIN) // j164: more ticks register nothing again
  expect(w.registered.length).toBe(1)
  expect(w.commands.length).toBe(1)
})

// j164: the agreement file deleted and set up again registers nothing a second time.
test('the agreement gone and back (true, false, true) registers the sessions tool once', async ($, on) => {
  const w = engine(on, { setUp: false, board: () => board([], false) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  w.world.setUp = true
  await $.tool.call({ tool: 'Bash', command: `python "${SESSIONS_PY}" setup` })
  await w.clock.advance(10_000)
  expect(w.registered.length).toBe(1)
  w.world.setUp = false
  await w.clock.advance(10 * MIN) // a tick finds it gone: agreed false, the recheck is thirty minutes out
  w.world.setUp = true
  await w.clock.advance(31 * MIN)
  await w.clock.advance(5 * MIN)
  expect(w.registered.length).toBe(1)
  expect(w.commands.length).toBe(1)
})

test('register --coordinator in a session not yet the coordinator: the board follows in seconds, not the next tick', async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.boards().length).toBe(1)
  w.world.board = quiet
  await $.tool.call({ tool: 'Bash', command: `python ${SESSIONS_PY} register --coordinator` })
  await w.clock.advance(10_000)
  expect(w.boards().length).toBe(2)
  expect(w.writes.get(DATA)?.startsWith('window.__BOARD__ = {')).toBe(true)
})

test('another sessions.py command, or one in a set-up coordinator session, starts no extra tick', async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await $.tool.call({ tool: 'Bash', command: `python ${SESSIONS_PY} status --doing "x"` })
  await w.clock.advance(10_000)
  expect(w.boards().length).toBe(1)
})

test('a set-up command in a session that is already the coordinator starts no extra board (j164)', async ($, on) => {
  const w = engine(on, { board: quiet })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.boards().length).toBe(1)
  await $.tool.call({ tool: 'Bash', command: `python "${SESSIONS_PY}" setup` })
  await w.clock.advance(10_000)
  expect(w.boards().length).toBe(1)
})

test('a stalled session wakes the coordinator with the heartbeat prompt, and the page shows the wake', OFF, async ($, on) => {
  const w = engine(on, { board: stalled })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.prompts).toEqual(['Heartbeat (coordinator mod): guns idle 12 min with 2 cleared. Act per coordinator.md §7.'])
  expect(w.writes.get(DATA)).toContain('guns idle 12 min with 2 cleared')
  await w.clock.advance(4 * MIN)
  expect(w.prompts.length).toBe(1)
})

test('a busy coordinator is woken only after its turn ends and two minutes pass', OFF, async ($, on) => {
  const w = engine(on, { board: stalled })
  await $.session.start(START)
  await $.turn.start({ text: 'hi', turnId: 't1' })
  await w.clock.advance(10_000)
  expect(w.prompts).toEqual([])
  await $.turn.complete(turnDone('answer'))
  await w.clock.advance(1 * MIN)
  expect(w.prompts).toEqual([])
  await w.clock.advance(4 * MIN)
  expect(w.prompts.length).toBe(1)
})

test('an API error right after a wake holds the next wakes, then says the window reset', OFF, async ($, on) => {
  // No line: the screen-share looks rest (D-F5), so the long advance runs few timers.
  const world: World = { board: stalled, hereLine: '' }
  const w = engine(on, world)
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.prompts.length).toBe(1)
  await $.turn.start({ text: '', turnId: 't1' })
  await $.turn.complete(turnDone('error'))
  world.board = () => board([session('ships', { idleMinutes: 12, cleared: { left: 0, count: 2, tasks: 't', grantedAt: '2026-10-13T19:30:00Z' } })])
  await w.clock.advance(4 * MIN)
  expect(w.prompts.length).toBe(1)
  await w.clock.advance(4 * MIN)
  expect(w.prompts.length).toBe(2)
  expect(w.prompts[1]).toContain('usage window reset')
  expect(w.prompts[1]).toContain('ships used its clearance without Done')
  // F3: the next wake errs too: twice the back-off. One that ends without error starts it over.
  await $.turn.start({ text: '', turnId: 't2' })
  await $.turn.complete(turnDone('error'))
  world.board = () => board([session('guns', { idleMinutes: 12, cleared: { left: 0, count: 2, tasks: 't', grantedAt: '2026-10-13T19:30:00Z' } })])
  await w.clock.advance(8 * MIN)
  expect(w.prompts.length).toBe(2)
  await w.clock.advance(4 * MIN)
  expect(w.prompts.length).toBe(3)
  await $.turn.start({ text: '', turnId: 't3' })
  await $.turn.complete(turnDone('answer'))
  world.board = () => board([session('tanks', { idleMinutes: 12, cleared: { left: 0, count: 2, tasks: 't', grantedAt: '2026-10-13T19:30:00Z' } })])
  await w.clock.advance(5 * MIN)
  expect(w.prompts.length).toBe(4)
  await $.turn.start({ text: '', turnId: 't4' })
  await $.turn.complete(turnDone('error'))
  world.board = () => board([session('subs', { idleMinutes: 12, cleared: { left: 0, count: 2, tasks: 't', grantedAt: '2026-10-13T19:30:00Z' } })])
  await w.clock.advance(4 * MIN)
  expect(w.prompts.length).toBe(4)
  await w.clock.advance(4 * MIN)
  expect(w.prompts.length).toBe(5)
})

test('a session that needs Robin: one notification through the toast script', async ($, on) => {
  const w = engine(on, { board: stuck })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.toasts()).toEqual([{ CLAUDE_TOAST_TITLE: 'ships needs you', CLAUDE_TOAST_TEXT: 'which map?' }])
  await w.clock.advance(4 * MIN)
  expect(w.toasts().length).toBe(1)
})

test('while a program named in the heavyPrograms option runs, the notification waits, then comes as one', { options: { heavyPrograms: 'Blender' } }, async ($, on) => {
  const world: World = { board: stuck, heavy: true }
  const w = engine(on, world)
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.toasts()).toEqual([])
  world.heavy = false
  await w.clock.advance(2 * MIN)
  expect(w.toasts().map(t => t.CLAUDE_TOAST_TITLE)).toEqual(['While you were busy'])
})

// D-F5: a notification shows a session's stuck line or question on the shared screen.
test('while screen share is on, the notification waits, then comes as one when it is off', async ($, on) => {
  const world: World = { board: stuck, screenShare: '{"on":true}' }
  const w = engine(on, world)
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.toasts()).toEqual([])
  world.screenShare = '{"on":false}'
  await w.clock.advance(2 * MIN)
  expect(w.toasts().map(t => t.CLAUDE_TOAST_TITLE)).toEqual(['While you were busy'])
})

test('a broken screen-share flag counts as on: no notification', async ($, on) => {
  const w = engine(on, { board: stuck, screenShare: '{"on":' })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.toasts()).toEqual([])
})

test("the page's usage figures carry when they were read: the coordinator's last turn, or null before one", async ($, on) => {
  const w = engine(on, { usage: [{ kind: 'five_hour', percentUsed: 40, resetsAt: '2026-10-13T23:00:00Z' }] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.writes.get(DATA)).toContain('"fiveHour":{"percentUsed":40,"resetsAt":"2026-10-13T23:00:00Z"}')
  expect(w.writes.get(DATA)).toContain('"readAt":null')
  await w.clock.advance(MIN)
  await $.turn.start({ text: 'hi', turnId: 't1' })
  await $.turn.complete(turnDone('answer'))
  await w.clock.advance(2 * MIN)
  expect(w.writes.get(DATA)).toContain(`"readAt":"${new Date(NOW + 10_000 + MIN).toISOString()}"`)
})

test('a board that fails after a good one: its error on the page, nothing else', async ($, on) => {
  const world: World = { board: quiet }
  const w = engine(on, world)
  await $.session.start(START)
  await w.clock.advance(10_000)
  world.board = () => ({ error: 'Could not read the records.' })
  world.boardExit = 1
  await w.clock.advance(2 * MIN)
  expect(w.writes.get(DATA)).toContain('"error":"Could not read the records."')
  expect(w.prompts).toEqual([])
  expect(w.toasts()).toEqual([])
})

const stalledAndStuck = () =>
  board([
    session('guns', { idleMinutes: 12, cleared: { left: 2, count: 3, tasks: 't', grantedAt: '2026-10-13T19:00:00Z' } }),
    session('ships', { status: { doing: 'd', next: [], stuck: 'which map?', at: '2026-10-13T19:00:00Z', ageMinutes: 60 } }),
  ])

test("a background agent's turn neither makes the coordinator busy nor counts as its last turn (Fable review I3)", OFF, async ($, on) => {
  const w = engine(on, { board: stalled })
  await $.session.start(START)
  await $.turn.start({ text: '', turnId: 'a1', agentId: 'agent-1' } as never)
  await w.clock.advance(10_000)
  expect(w.prompts.length).toBe(1)
})

test('a notification that fails still lets the wake and the page through (Fable review I4)', OFF, async ($, on) => {
  const w = engine(on, { board: stalledAndStuck, toastFails: true })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.toasts().length).toBe(1)
  expect(w.prompts.length).toBe(1)
  expect(w.writes.get(DATA)).toContain('"lastWake":{')
})

test('a wake the engine refuses is tried again on the next tick (Fable review I4)', OFF, async ($, on) => {
  const w = engine(on, { board: stalled, submitRefusals: 1 })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.prompts.length).toBe(1)
  await w.clock.advance(2 * MIN)
  expect(w.prompts.length).toBe(2)
  await w.clock.advance(4 * MIN)
  expect(w.prompts.length).toBe(2)
})

// F4: the wake that told them set freeSeen and emptied the news before the engine refused it: both come again.
test('a refused wake keeps its free place and the news for the next', async ($, on) => {
  const FREE_NEED = { sig: 'free:ships-0000', text: 'Needs you: a place is free; ready: ships' }
  const both = () => {
    const b = board([
      session('ships', { status: { doing: 'd', next: ['task'], stuck: '', at: '2026-10-13T19:00:00Z', ageMinutes: 1 } }),
      session('guns', { idleMinutes: 12, cleared: { left: 2, count: 3, tasks: 't', grantedAt: '2026-10-13T19:00:00Z' } }),
    ])
    return { ...b, day: { ...b.day, working: 1 } }
  }
  const needs = { released: [], sends: [], needs: [FREE_NEED], cleared: [] }
  const w = engine(on, { board: both, advance: [needs, needs, needs, needs], submitRefusals: 1 })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.prompts.length).toBe(1)
  expect(w.prompts[0]).toContain(FREE_NEED.text)
  expect(w.prompts[0]).toContain('the mod sent guns Carry on')
  await w.clock.advance(2 * MIN)
  expect(w.prompts.length).toBe(2)
  expect(w.prompts[1]).toContain(FREE_NEED.text)
  expect(w.prompts[1]).toContain('the mod sent guns Carry on')
})

// N1: a late refusal puts back only the places its own wake told; a newer wake's entry stays.
test('a late refusal keeps the holding-a-place entry a newer wake told', async ($, on) => {
  const held = (name: string) => session(name, { idleMinutes: 12, holdsPlace: true, cleared: { left: 0, count: 1, tasks: 't', grantedAt: '2026-10-13T19:00:00Z' } })
  const world: World = { board: () => board([held('guns')]), submitRefusalLate: true }
  const w = engine(on, world)
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.prompts.length).toBe(1)
  expect(w.prompts[0]).toContain('guns cleared and idle 12 min, holding a place')
  world.board = () => board([held('guns'), held('ships')])
  await w.clock.advance(2 * MIN)
  expect(w.prompts.length).toBe(2)
  expect(w.prompts[1]).toContain('ships cleared and idle 12 min, holding a place')
  expect(w.prompts[1]).not.toContain('guns cleared')
  w.refuseLate()
  await w.clock.advance(2 * MIN)
  expect(w.prompts.length).toBe(3)
  expect(w.prompts[2]).toContain('guns cleared and idle 12 min, holding a place')
  expect(w.prompts[2]).not.toContain('ships cleared')
  const memory = [...w.store.entries()].find(([key]) => key.startsWith('memory:'))?.[1] as { placeHeld: Record<string, unknown> }
  expect(Object.keys(memory.placeHeld).sort()).toEqual(['guns-0000', 'ships-0000'])
})

test('a refused wake that told the remote end tells it again', async ($, on) => {
  const world: World = { board: () => ({ ...board([]), remote: true }) }
  const w = engine(on, world)
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.prompts).toEqual([])
  world.board = () => board([])
  world.submitRefusals = 1
  await w.clock.advance(2 * MIN)
  expect(w.prompts.length).toBe(1)
  expect(w.prompts[0]).toContain('remote ended')
  await w.clock.advance(2 * MIN)
  expect(w.prompts.length).toBe(2)
  expect(w.prompts[1]).toContain('remote ended')
})

test('a program list that does not come in time ends no tick: the wake and the page go out, the notification waits', { options: { heavyPrograms: 'Blender', nudge: false } }, async ($, on) => {
  const world: World = { board: () => board([...stalled().sessions, ...stuck().sessions]), listHeld: true }
  const w = engine(on, world)
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.prompts).toEqual([])
  await w.clock.advance(15_000)
  w.refuseList()
  await w.clock.advance(10_000)
  expect(w.prompts.length).toBe(1)
  expect(w.writes.get(DATA)).toContain('heavy failed: ')
  expect(w.toasts()).toEqual([])
  world.listHeld = false
  await w.clock.advance(2 * MIN)
  expect(w.toasts().map(t => t.CLAUDE_TOAST_TITLE)).toEqual(['While you were busy'])
})

test('with no heavy programs named, no process list is read', async ($, on) => {
  const w = engine(on, { board: stuck })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.runs.some(r => r.argv[0] === 'tasklist' || r.argv[0] === 'ps')).toBe(false)
  expect(w.toasts().length).toBe(1)
})

test('on Linux: python3, the home folder from HOME, ps for the heavy programs, notify-send for the notification', { options: { heavyPrograms: 'Blender' } }, async ($, on) => {
  const w = engine(on, { board: stuck, linux: true })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.boards().map(r => r.argv)).toEqual([['python3', SESSIONS_PY_LINUX, 'board', '--json']])
  expect(w.runs.some(r => r.argv[0] === 'ps')).toBe(true)
  expect(w.runs.filter(r => r.argv[0] === 'notify-send').map(r => r.argv)).toEqual([
    ['notify-send', '--', 'ships needs you', 'which map?'],
  ])
})

test('with CLAUDE_CONFIG_DIR set, sessions.py is read from there, where the /sessions installer put it', async ($, on) => {
  const w = engine(on, { configDir: CONFIG_DIR.split('/').join(SEP) })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.boards().map(r => slashes(r.argv[1]))).toEqual([SESSIONS_PY_CONFIG_DIR])
})

test('a message to the coordinator refreshes the board a few seconds later, and still reaches the model', async ($, on) => {
  const w = engine(on, {})
  await $.session.start(START)
  await w.clock.advance(10_000)
  const delivered = await $.session.receive(MESSAGE)
  expect(delivered).toEqual({ text: MESSAGE.text })
  await w.clock.advance(5_000)
  expect(w.boards().length).toBe(2)
  await w.clock.advance(60_000)
  expect(w.boards().length).toBe(2)
})

test('a burst of messages makes one extra board run, not one each', async ($, on) => {
  const w = engine(on, {})
  await $.session.start(START)
  await w.clock.advance(10_000)
  for (let i = 0; i < 3; i++) await $.session.receive(MESSAGE)
  await w.clock.advance(15_000)
  expect(w.boards().length).toBe(2)
})

test('a .json file or a temporary file in the session folder starts no board run: only sessions.db is watched', async ($, on) => {
  const w = engine(on, { roles: { 'sessions.db': 1, '_usage.json': 1 } })
  await $.session.start(START)
  await w.clock.advance(30_000)
  expect(w.boards().length).toBe(1)
  w.world.roles!['_usage.json'] = 2
  w.world.roles!['guns-0000.json.4f2a.tmp'] = 3
  await w.clock.advance(30_000)
  expect(w.boards().length).toBe(1)
})

test('the two-minute board run still comes, once, with nothing changed', async ($, on) => {
  const w = engine(on, { roles: { 'sessions.db': 1 } })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(2 * MIN)
  expect(w.boards().length).toBe(2)
  await w.clock.advance(MIN)
  expect(w.boards().length).toBe(2)
})

test('in a session that is not the coordinator, messages and file changes start no board run', async ($, on) => {
  const w = engine(on, { board: () => board([session('guns')], false), roles: { 'sessions.db': 1 } })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await $.session.receive(MESSAGE)
  w.world.roles!['sessions.db'] = 2
  await w.clock.advance(60_000)
  expect(w.boards().length).toBe(1)
  expect(w.runs.filter(r => r.argv[0] === 'python' && r.argv[1] === '-c').length).toBe(1)
})

// The separate commands' path (no tick installed): a hung board run is not given up by itself, so the tick stalls.
test('a board run that never returns is given up after five minutes, and the next one starts', async ($, on) => {
  const w = engine(on, { tickMissing: true })
  await $.session.start(START)
  await w.clock.advance(10_000)
  w.world.hangBoardOnce = true
  await w.clock.advance(2 * MIN)
  expect(w.boards().length).toBe(2)
  await w.clock.advance(6 * MIN)
  expect(w.boards().length).toBe(3)
})

test('each notification is also published, numbered, for the side bar to raise in a remote window', async ($, on) => {
  const w = engine(on, { board: stuck })
  await $.session.start(START)
  await w.clock.advance(10_000)
  const first = published(w).mod.notices
  expect(first.map((n: { id: number; title: string; text: string }) => [n.id, n.title, n.text])).toEqual([[1, 'ships needs you', 'which map?']])
  expect(typeof first[0].at).toBe('string')
  await w.clock.advance(2 * MIN)
  expect(published(w).mod.notices).toEqual(first)
})

test('notices kept under the folder name (before j187) carry on under the project path, moved once', async ($, on) => {
  const kept = { last: 7, items: [{ id: 7, at: '2026-10-13T19:00:00Z', title: 'older', text: 'kept before' }] }
  const w = engine(on, { board: stuck, store: { 'notices:Acme': kept } })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(published(w).mod.notices.map((n: { id: number }) => n.id)).toEqual([7, 8])
  expect(w.store.has('notices:Acme')).toBe(false)
  expect((w.store.get(`notices:${PROJECT}`) as { last: number }).last).toBe(8)
})

test('on a Linux machine with no desktop: no notify-send, and the notice is still published', async ($, on) => {
  const w = engine(on, { board: stuck, linux: true, headless: true })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.runs.some(r => r.argv[0] === 'notify-send')).toBe(false)
  expect(published(w).mod.notices.length).toBe(1)
})

const TIDY = ['tidy', '--subagent-days', '30', '--conversation-days', '365']

test('once a day, in any session of a set-up project: old subagent transcripts go and the retention is set', async ($, on) => {
  // No line: the screen-share looks rest (D-F5), so the long advance runs few timers.
  const w = engine(on, { board: () => board([session('guns')], false), hereLine: '' })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.tidies()).toEqual([TIDY])
  await w.clock.advance(23 * 60 * MIN)
  expect(w.tidies().length).toBe(1)
  await w.clock.advance(61 * MIN)
  expect(w.tidies()).toEqual([TIDY, TIDY])
})

test('the days come from the settings', { options: { subagentDays: 7, conversationDays: 180 } }, async ($, on) => {
  const w = engine(on, {})
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.tidies()).toEqual([['tidy', '--subagent-days', '7', '--conversation-days', '180']])
})

test('a tidy that fails is noted and tried again the next day; the board goes on', async ($, on) => {
  const w = engine(on, { tidyExit: 1 })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.boards().length).toBe(1)
  expect(published(w).mod.log.some((line: string) => line.includes('tidy failed (exit 1)'))).toBe(true)
  await w.clock.advance(2 * MIN)
  expect(w.tidies().length).toBe(1)
})

test('in a project not set up for /sessions: no tidy', async ($, on) => {
  const w = engine(on, { setUp: false })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.tidies()).toEqual([])
})

test('wake log line holds key heads only', OFF, async ($, on) => {
  const need = { sig: 'refused:ships-0000:j7', text: 'Needs you: grant refused for ships: the day is full' }
  const w = engine(on, { board: stalled, advance: [{ ...EMPTY, needs: [need] }] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.prompts.length).toBe(1)
  const lines = (w.writes.get(`${ROLES}/wakes.jsonl`) ?? '').trim().split('\n').map(line => JSON.parse(line))
  expect(lines.length).toBe(1)
  expect(Object.keys(lines[0]).sort()).toEqual(['at', 'held', 'keys'])
  expect([...lines[0].keys].sort()).toEqual(['needs:refused', 'stalled'])
  expect(lines[0].held).toBe(0)
})

// Fault: a chat that is no coordinator keeps its failures in memory only, or one failure fills its file.
test('what fails in any chat lands in its own log file, the same line again counted', async ($, on) => {
  const w = engine(on, { board: () => board([], false), boardExit: 3, rolesThere: true })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await w.clock.advance(30 * MIN)
  const lines = (w.writes.get(`${ROLES}/mod-log/co-id.log`) ?? '').trim().split('\n').filter(line => line.includes('board failed'))
  expect(lines.length).toBe(1)
  expect(lines[0]).toMatch(/^2026-10-13T\S+ board failed: .* \(x\d+, last 2026-10-13T\S+\)$/)
})

test('a role claim coordinator that ran, by shell or by the sessions tool: the tick at once; a failed one: none', async ($, on) => {
  const world: World = { board: () => board([], false) }
  const w = engine(on, world)
  await $.session.start(START)
  await w.clock.advance(10_000)
  const ticksAfter = async (call: object) => {
    const before = w.ticks().length
    await $.tool.call(call as never)
    await w.clock.advance(5_000)
    return w.ticks().length - before
  }
  const byShell = { tool: 'Bash', command: `python ${SESSIONS_PY} role claim coordinator` }
  const byTool = { tool: 'mcp__coordinator__sessions', args: ['role', 'claim', 'coordinator'] }
  expect(await ticksAfter(byShell)).toBe(1)
  expect(await ticksAfter(byTool)).toBe(1)
  Object.assign(world, { roleExit: 1, toolAnswer: { result: {}, text: 'refused', isError: true } })
  expect(await ticksAfter(byShell)).toBe(0)
  expect(await ticksAfter(byTool)).toBe(0)
})
