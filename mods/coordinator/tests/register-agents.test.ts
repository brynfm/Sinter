import type { On } from 'claude-code'
import { expect } from 'claude-code/testing'
import { test, MIN, DASHBOARD, session, board, quiet, engine, START, turnDone, AS_COORDINATOR, mountPane,
  agentStart, DESK_SPAWN, STEP_TOKENS, paneText } from './world.ts'

const agentEnd = (id: string) => ({ ...turnDone('answer'), turnId: `t-${id}`, agentId: id }) as never

test('each session saves its running agents through sessions.py a second after they change, a burst as one run', async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.session.start(START)
  await $.turn.start(agentStart('a1'))
  await $.turn.start(agentStart('a2'))
  expect(w.agentRuns()).toEqual([])
  await w.clock.advance(1_500)
  expect(w.agentRuns()).toEqual([['agents', '--running', '2']])
  expect(w.runs.find(r => r.argv[2] === 'agents')!.env).toEqual(AS_COORDINATOR)
  await $.turn.complete(agentEnd('a1'))
  await w.clock.advance(1_500)
  await $.turn.complete(agentEnd('a2'))
  await w.clock.advance(1_500)
  expect(w.agentRuns()).toEqual([['agents', '--running', '2'], ['agents', '--running', '1'], ['agents', '--running', '0']])
})

test('a count that did not move is not saved again, and the main loop is no agent', async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.session.start(START)
  await $.turn.start({ text: 'hi', turnId: 'main' } as never)
  await w.clock.advance(1_500)
  expect(w.agentRuns()).toEqual([])
  await $.turn.start(agentStart('a1'))
  await $.turn.complete(agentEnd('a1'))
  await $.turn.start(agentStart('a2'))
  await w.clock.advance(1_500)
  expect(w.agentRuns()).toEqual([['agents', '--running', '1']])
  await $.turn.complete(agentEnd('a2'))
  await $.turn.start(agentStart('a3'))
  await w.clock.advance(1_500)
  expect(w.agentRuns()).toEqual([['agents', '--running', '1']])
})

test('an end heard with no start (the mod reloaded meanwhile) saves the true count, none', async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.session.start(START)
  await $.turn.complete(agentEnd('before-reload'))
  await w.clock.advance(1_500)
  expect(w.agentRuns()).toEqual([['agents', '--running', '0']])
})

test('an agent not heard from in two hours stops counting; its tool calls are heard', async ($, on) => {
  // No line: the screen-share looks rest (D-F5), so the long advance runs few timers.
  const w = engine(on, { board: () => board([], false), hereLine: '' })
  await $.session.start(START)
  await $.turn.start(agentStart('quiet'))
  await $.turn.start(agentStart('busy'))
  await w.clock.advance(1_500)
  await w.clock.advance(90 * MIN)
  await $.tool.call({ tool: 'Read', file_path: 'a.md', agentId: 'busy' } as never)
  await w.clock.advance(31 * MIN)
  await $.turn.start(agentStart('new'))
  await $.turn.start(agentStart('new2'))
  await w.clock.advance(1_500)
  // quiet, silent 121 minutes, is gone, saved by the look with nothing else happening; busy, heard 31 minutes ago,
  // stays: busy, new and new2.
  expect(w.agentRuns().map(run => run[2])).toEqual(['2', '1', '3'])
})

test('a save that failed, by its exit or a timeout, is tried again a minute later, until one works', async ($, on) => {
  const w = engine(on, { board: () => board([], false), agentsAnswers: [0, 2, 'timed out'] })
  await $.session.start(START)
  await $.turn.start(agentStart('a1'))
  await w.clock.advance(1_500)
  await $.turn.complete(agentEnd('a1')) // the chat's last event: no other change brings a save
  await w.clock.advance(50_000)
  const [one, none] = [['agents', '--running', '1'], ['agents', '--running', '0']]
  expect(w.agentRuns()).toEqual([one, none])
  await w.clock.advance(25_000)
  expect(w.agentRuns()).toEqual([one, none, none])
  await w.clock.advance(5 * MIN)
  expect(w.agentRuns()).toEqual([one, none, none, none])
})

// The engine's model step beneath the mod: each answers `tokens.now` as its usage.
const stepper = (on: On) => {
  const tokens = { now: STEP_TOKENS }
  on('turn.step', async function* ($, e) {
    return { turnId: e.turnId, index: e.index, answer: '', toolUses: [], stopReason: 'tool_use' as const,
      usage: { ...tokens.now, model: 'opus' } }
  })
  return tokens
}
const modelStep = async ($: Parameters<Parameters<typeof test>[1]>[0], agentId?: string) => {
  const stream = $.turn.step({ turnId: 't', index: 0, model: 'opus', messageCount: 2, ...(agentId ? { agentId } : {}) })
  for await (const _ of stream) {
    // Nothing streams from the fake: only the result matters.
  }
  return stream.result
}

// D-F5: the pane holds jobs, requests and agents' work.
test('while screen share is on, the pane draws one line and no session text; turned off, it fills again', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'], screenShare: '{"on":true}' })
  await $.session.start(START)
  await w.clock.advance(1)
  const ui = await mountPane($)
  expect(await paneText(ui)).toEqual(['Screen share on: details hidden'])
  w.world.screenShare = '{"on":false}'
  await w.clock.advance(3_000)
  expect(await ui.find({ type: 'Text', text: /^Fit the gun$/ })).toBeDefined()
})

test('screen share turned on with the pane drawn hides it within a few seconds', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'], screenShare: '{"on":false}' })
  await $.session.start(START)
  await w.clock.advance(1)
  const ui = await mountPane($)
  expect(await ui.find({ type: 'Text', text: /^Fit the gun$/ })).toBeDefined()
  w.world.screenShare = '{"on":true}'
  await w.clock.advance(3_000)
  expect(await paneText(ui)).toEqual(['Screen share on: details hidden'])
})

for (const roadmapWritten of [true, false]) {
  test(`a roadmap page ${roadmapWritten ? 'already written gets the new page files' : 'not written: no roadmap folder appears'}`, async ($, on) => {
    const w = engine(on, { roadmapWritten })
    await $.session.start(START)
    await w.clock.advance(10_000)
    const roadmapFiles = [...w.writes.keys()].filter(path => path.includes('/session-roles/roadmap/'))
    expect(roadmapFiles.length).toBe(roadmapWritten ? 3 : 0)
  })
}

// j166: the mod loads in place from its folder, so an install changed the page's files under a running coordinator,
// and the project's copy stayed old until the next load.
test('page files changed in the mod reach the project at the next tick; unchanged ones are not written again', async ($, on) => {
  const w = engine(on, { pageVersion: 1, roadmapWritten: true })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.writes.get(`${DASHBOARD}/app.js`)).toBe('page app.js v1')
  const pageWrites = () => w.writeLog.filter(path => /\/session-roles\/(dashboard|roadmap)\/(index\.html|style\.css|app\.js)$/.test(path)).length
  expect(pageWrites()).toBe(6)
  await w.clock.advance(2 * MIN)
  expect(pageWrites()).toBe(6)
  w.world.pageVersion = 2
  await w.clock.advance(2 * MIN)
  expect(w.writes.get(`${DASHBOARD}/app.js`)).toBe('page app.js v2')
  expect(w.writes.get(`${DASHBOARD.replace('dashboard', 'roadmap')}/style.css`)).toBe('page style.css v2')
  expect(pageWrites()).toBe(12)
})

const levelRuns = (w: ReturnType<typeof engine>) =>
  w.runs.filter(run => run.argv[2] === 'job' && run.argv[3] === '--agent-seen').map(run => run.argv[4])

test('an agent reports its model and effort once, from its first step; the main loop reports nothing', async ($, on) => {
  const w = engine(on, { agentMeta: '{"agentType":"lean-worker","model":"opus","effort":"xhigh"}' })
  stepper(on)
  on('agent.spawn', () => ({ model: 'opus', agentId: 'a1' }))
  await $.session.start(START)
  await w.clock.advance(1)
  await $.agent.spawn(DESK_SPAWN)
  await $.turn.start(agentStart('a1'))
  await modelStep($)
  await w.clock.advance(1)
  expect(levelRuns(w)).toEqual([])
  await modelStep($, 'a1')
  await modelStep($, 'a1')
  await w.clock.advance(1)
  expect(levelRuns(w)).toEqual(['opus xhigh'])
})

test('an agent with no meta file reports nothing', async ($, on) => {
  const w = engine(on, {})
  stepper(on)
  on('agent.spawn', () => ({ model: 'opus', agentId: 'a1' }))
  await $.session.start(START)
  await w.clock.advance(1)
  await $.agent.spawn(DESK_SPAWN)
  await $.turn.start(agentStart('a1'))
  await modelStep($, 'a1')
  await w.clock.advance(1)
  expect(levelRuns(w)).toEqual([])
})

test('the pane lists a running agent from its spawn, turn and steps, and the total; main-loop steps add nothing',
  async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'] })
  const tokens = stepper(on)
  on('agent.spawn', () => ({ model: 'opus', agentId: 'a1' }))
  await $.session.start(START)
  await w.clock.advance(1)
  const ui = await mountPane($)
  expect(await paneText(ui)).toContain('None this conversation')
  await $.agent.spawn(DESK_SPAWN)
  await $.turn.start(agentStart('a1'))
  expect(await paneText(ui)).toContain('Build T2 · 0 min · cost 0k')
  expect(await paneText(ui)).toContain('1 agent this conversation · cost 0k')
  await modelStep($, 'a1') // 142k context; cost 10k + 13.2k
  tokens.now = { ...STEP_TOKENS, output_tokens: 1_000_000 }
  await modelStep($) // the main loop's: no row, no cost
  await w.clock.advance(12 * MIN)
  const shown = await paneText(ui)
  expect(shown).toContain('Build T2 · 12 min · 142k context · cost 23k')
  expect(shown).toContain('1 agent this conversation · cost 23k')
  await $.turn.complete(agentEnd('a1'))
  const after = await paneText(ui)
  expect(after.some(text => text.startsWith('Build T2'))).toBe(false)
  expect(after).toContain('1 agent this conversation · cost 23k')
})

// j22: Claude Code's meta file for agent a1, in the folder of the project that holds this session.
test('a running agent shows the model and effort of its meta file; the folder is looked for once', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'], agentMeta: '{"agentType":"lean-worker","model":"opus","effort":"xhigh"}' })
  on('agent.spawn', () => ({ model: 'opus', agentId: 'a1' }))
  await $.session.start(START)
  await w.clock.advance(1)
  const ui = await mountPane($)
  await $.agent.spawn(DESK_SPAWN)
  await $.turn.start(agentStart('a1'))
  expect(await paneText(ui)).toContain('Build T2 · opus xhigh · 0 min · cost 0k')
  await w.clock.advance(MIN)
  expect(await paneText(ui)).toContain('Build T2 · opus xhigh · 1 min · cost 0k')
  expect(w.conversationLists()).toBe(1)
  expect([...w.writes.keys()].filter(path => path.includes('/projects/'))).toEqual([])
})

for (const [how, text, expected] of [
  ['absent', null, 'agent · 0 min · cost 0k'],
  ['torn', '{torn', 'agent · 0 min · cost 0k'],
  ['with no effort', '{"model":"sonnet"}', 'agent · sonnet · 0 min · cost 0k'],
] as const) {
  test(`its meta file ${how}: the row shows what is known, no error`, async ($, on) => {
    const w = engine(on, { surfaces: ['vscode'], agentMeta: text })
    await $.session.start(START)
    await w.clock.advance(1)
    const ui = await mountPane($)
    await $.turn.start(agentStart('a1'))
    expect(await paneText(ui)).toContain(expected)
  })
}

test('no conversations folder: the row still draws; the Agents rows wrap at the width of the pane', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'] })
  on('agent.spawn', () => ({ model: 'opus', agentId: 'a1' }))
  await $.session.start(START)
  await w.clock.advance(1)
  const ui = await mountPane($)
  await $.agent.spawn(DESK_SPAWN)
  await $.turn.start(agentStart('a1'))
  const texts = await ui.findAll({ type: 'Text' })
  for (const start of ['Build T2 · 0 min', '1 agent this conversation']) {
    expect(texts.find(el => el.text.startsWith(start))?.props.wrap).toBe('wrap')
  }
})

test('steps go on after a reload: the id the total holds counts once, the cost adds on', async ($, on) => {
  const w = engine(on, {})
  stepper(on)
  // An earlier load of the mod wrote the total; this load's memory knows no agent.
  on('state.get', ($, e, next) => (e as { key: string }).key === 'desk' && !w.state.has('desk')
    ? { value: { value: { ids: ['a1'], cost: 50_000 }, version: 1 } } : next(e))
  await $.session.start(START)
  await modelStep($, 'a1')
  await $.turn.complete(agentEnd('a1'))
  expect(w.state.get('desk')).toEqual({ ids: ['a1'], cost: 50_000 + 10_000 + 132_000 * 0.1 })
  await modelStep($, 'a2')
  await w.clock.advance(6_000)
  expect((w.state.get('desk') as { ids: string[] }).ids).toEqual(['a1', 'a2'])
})

test('an agent with no spawn heard takes its description from the agent list, else reads agent', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'] })
  on('agent.list', () => ({ value: [{ id: 'a9', description: 'Listed task', type: 'lean-worker',
    status: 'running' as const }] }))
  await $.session.start(START)
  await w.clock.advance(1)
  await $.turn.start(agentStart('a9'))
  await $.turn.start(agentStart('a8'))
  const ui = await mountPane($)
  const shown = await paneText(ui)
  expect(shown).toContain('Listed task · 0 min · cost 0k')
  expect(shown).toContain('agent · 0 min · cost 0k')
  expect(shown).toContain('2 agents this conversation · cost 0k')
})

// Final M17 / T1-M5, T1-M1: an agent in flight across a mod reload (module memory empty) has a row from its next step,
// its elapsed time counts from that step, and the 30 s redraw runs for it.
test('after a reload an agent in flight gets a row at its next step, and the 30 s redraw moves its time',
  async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'] })
  stepper(on)
  on('agent.list', () => ({ value: [] }))
  await $.session.start(START)
  await w.clock.advance(1)
  const ui = await mountPane($)
  await modelStep($, 'inflight')
  expect(await paneText(ui)).toContain('agent · 0 min · 142k context · cost 23k')
  await w.clock.advance(61_000) // two ticks; the 2-min pane refresh not yet
  expect(await paneText(ui)).toContain('agent · 1 min · 142k context · cost 23k')
})

// T1-M3: steps write the conversation total at most once per 5 s: one trailing write for a burst.
test('ten steps within 4 s write the total once, 5 s after the last write', async ($, on) => {
  const w = engine(on, {})
  stepper(on)
  const writes = () => w.stateWrites.filter(key => key === 'desk').length
  await $.session.start(START)
  await $.turn.start(agentStart('burst')) // forced: 1
  expect(writes()).toBe(1)
  for (let n = 0; n < 10; n++) {
    await modelStep($, 'burst')
    await w.clock.advance(400)
  }
  expect(writes()).toBe(1)
  await w.clock.advance(1_100) // 5 s after the forced write: the trailing one
  expect(writes()).toBe(2)
  expect(w.state.get('desk')).toEqual({ ids: ['burst'], cost: 10 * (10_000 + 132_000 * 0.1) })
  await w.clock.advance(10_000)
  expect(writes()).toBe(2)
})

// T1-M6: rows from module memory, the total not written yet (a write that failed or has not landed).
test('the total never counts fewer agents than the rows it sits under', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'] })
  on('agent.list', () => ({ value: [] }))
  on('state.get', ($, e, next) => (e as { key: string }).key === 'desk'
    ? { value: { value: undefined, version: 0 } } : next(e))
  await $.session.start(START)
  await w.clock.advance(1)
  const ui = await mountPane($)
  await $.turn.start(agentStart('first'))
  await $.turn.start(agentStart('second'))
  await w.clock.advance(31_000) // the 30 s redraw: this test's total is never written, so no write redraws
  expect(await paneText(ui)).toContain('2 agents this conversation · cost 0k')
})

// Final M18: a running agent the list cannot describe is looked up once, not on every redraw.
test('the agent list is asked once for an agent it cannot describe', async ($, on) => {
  const w = engine(on, { surfaces: ['vscode'] })
  let listed = 0
  on('agent.list', () => {
    listed++
    return { value: [] }
  })
  await $.session.start(START)
  await w.clock.advance(1)
  const ui = await mountPane($)
  await $.turn.start(agentStart('unlisted'))
  await w.clock.advance(3 * MIN) // six ticks and a pane refresh
  expect(await paneText(ui)).toContain('agent · 3 min · cost 0k')
  expect(listed).toBe(1)
})

test('in a project not set up for /sessions, no count is saved', async ($, on) => {
  const w = engine(on, { setUp: false })
  await $.session.start(START)
  await $.turn.start(agentStart('a1'))
  await w.clock.advance(1_500)
  expect(w.agentRuns()).toEqual([])
})
