import type { On } from 'claude-code'
import { expect } from 'claude-code/testing'
import { test, MIN, session, board, quiet, paneJob, HERE, FABLE_UNDER, FABLE_OVER, engine, START, turnDone,
  logged, typed, agentStart, DESK_SPAWN, STEP_TOKENS, held, peer, projectMode, autonomousQuiet } from './world.ts'
import type { World, Kit } from './world.ts'

// j71 spec 9: the brief the engine's spawn gets.
const spawnedPrompts = (on: On) => {
  const prompts: string[] = []
  on('agent.spawn', ($, e) => {
    prompts.push(e.prompt)
    return { model: 'opus', agentId: 'a1' }
  })
  return prompts
}
const hereJsonRuns = (w: ReturnType<typeof engine>) =>
  w.runs.filter(run => run.argv[2] === 'here' && run.argv[3] === '--json').length

test('a new agent brief starts with the current job; a brief naming its job is not changed, asks nothing',
  async ($, on) => {
  const w = engine(on, {})
  const prompts = spawnedPrompts(on)
  await $.session.start(START)
  await w.clock.advance(1)
  const before = hereJsonRuns(w)
  await $.agent.spawn(DESK_SPAWN)
  expect(hereJsonRuns(w)).toBe(before + 1)
  await $.agent.spawn({ ...DESK_SPAWN, prompt: 'Read this.\nJob: j9\nBuild.' })
  expect(prompts).toEqual(['Job: j2\nbrief', 'Read this.\nJob: j9\nBuild.'])
  expect(hereJsonRuns(w)).toBe(before + 1)
})

const UNCHANGED: [string, World][] = [
  ['no job is current', { hereJson: { ...HERE, jobs: [paneJob(3)] } }],
  ['the current job is closed', { hereJson: { ...HERE,
    jobs: [paneJob(2, { current: true, closedAt: '2026-10-13T19:55:00Z', closedHow: 'done' })] } }],
  ['here --json fails', { hereJsonExit: 2 }],
  ['here --json prints null', { hereJson: null }],
  ['here --json has another shape', { hereJson: { ...HERE, jobs: 'none' } }],
  ['the project has no sessions set-up', { setUp: false }],
]
for (const [why, world] of UNCHANGED) {
  test(`a brief is spawned as written when ${why}`, async ($, on) => {
    const w = engine(on, world)
    const prompts = spawnedPrompts(on)
    await $.session.start(START)
    await w.clock.advance(1)
    expect(await $.agent.spawn(DESK_SPAWN)).toMatchObject({ agentId: 'a1' })
    expect(prompts).toEqual(['brief'])
  })
}

test('a resume, a fork, a teammate and a workflow agent keep their prompt and ask nothing', async ($, on) => {
  const w = engine(on, {})
  const prompts = spawnedPrompts(on)
  await $.session.start(START)
  await w.clock.advance(1)
  const before = hereJsonRuns(w)
  await $.agent.spawn({ ...DESK_SPAWN, prompt: 'Carry on.', resume: { agentId: 'a0' } })
  await $.agent.spawn({ ...DESK_SPAWN, subagentType: 'fork', fork: true, prompt: 'Look into X.' })
  await $.agent.spawn({ ...DESK_SPAWN, isTeammate: true, prompt: 'Join the team.' })
  await $.agent.spawn({ ...DESK_SPAWN, workflow: { runId: 'wf_1', agentIndex: 1 }, prompt: 'Step one.' })
  expect(prompts).toEqual(['Carry on.', 'Look into X.', 'Join the team.', 'Step one.'])
  expect(hereJsonRuns(w)).toBe(before)
})

// j116 D3-D5: the Fable spend guard (spec docs/2026-11-12-fable-spend-guard-spec.md).
const FABLE_ID = 'claude-fable-5-2'
const FABLE_TOLD = 'Fable -> opus: Fable week 85% >= share 80% (SINTER_FABLE_SHARE)'
const FABLE_BLIND = 'Fable -> opus: no Fable verdict (sessions.py fable failed) in an unattended session (SINTER_FABLE_SHARE)'
const FABLE_HEADLESS = "Fable -> opus: headless session, no one to answer Claude Code's credit prompt"
// Who is there is read from the surfaces at each step (I1, C1): a terminal = attended; none (the fake's default) = headless.
const AT_TERMINAL = { surfaces: ['terminal'] }
const BASH = { tool: 'Bash', command: 'git status' } as const
const AGENT_CALL = { tool: 'Agent', prompt: 'brief', description: 'Build T2' } as never
// The engine's model step beneath the mod: records the model each step went out on.
const modelsStepper = (on: On) => {
  const models: string[] = []
  on('turn.step', async function* ($, e) {
    models.push(e.model)
    return { turnId: e.turnId, index: e.index, answer: '', toolUses: [], stopReason: 'tool_use' as const,
      usage: { ...STEP_TOKENS, model: e.model } }
  })
  return models
}
const stepOn = async ($: Parameters<Parameters<typeof test>[1]>[0], model: string, agentId?: string) => {
  const stream = $.turn.step({ turnId: 't', index: 0, model, messageCount: 2, ...(agentId ? { agentId } : {}) })
  for await (const _ of stream) {
    // Nothing streams from the fake: only the model it saw matters.
  }
  return stream.result
}
const fableLines = (result: unknown) =>
  ((result as { context?: string[] }).context ?? []).filter(line => line.startsWith('Fable'))

test('a Fable step past the share goes out on opus; the main loop is told once, on its next tool result', async ($, on) => {
  const w = engine(on, { ...AT_TERMINAL, fable: FABLE_OVER })
  const models = modelsStepper(on)
  await $.session.start(START)
  await stepOn($, FABLE_ID)
  expect(models).toEqual(['opus'])
  expect(fableLines(await $.tool.call(BASH))).toEqual([FABLE_TOLD])
  await stepOn($, 'fable[1m]')
  expect(models).toEqual(['opus', 'opus[1m]']) // M2: the context suffix carries over
  expect(fableLines(await $.tool.call(BASH))).toEqual([])
  expect(w.fableAsks()).toEqual([['fable', '--json', '--refresh']])
})

test('with no tool call after the step, the main loop is told on its next prompt', async ($, on) => {
  const w = engine(on, { ...AT_TERMINAL, fable: FABLE_OVER })
  modelsStepper(on)
  await $.session.start(START)
  await stepOn($, FABLE_ID)
  await $.prompt.submit(typed('peer'))
  expect(w.contexts.at(-1)).toEqual([FABLE_TOLD])
  await $.prompt.submit(typed('peer'))
  expect(w.contexts.at(-1)).toEqual([])
})

test('under the share a Fable step goes out as it was; a step on another model asks nothing', async ($, on) => {
  const w = engine(on, { ...AT_TERMINAL })
  const models = modelsStepper(on)
  await $.session.start(START)
  await stepOn($, 'claude-opus-4-1')
  await stepOn($, 'sonnet')
  expect(w.fableAsks()).toEqual([])
  await stepOn($, FABLE_ID)
  expect(models).toEqual(['claude-opus-4-1', 'sonnet', FABLE_ID])
  expect(fableLines(await $.tool.call(BASH))).toEqual([])
  w.world.fable = FABLE_OVER
  await stepOn($, 'claude-opus-4-1')
  expect(models.at(-1)).toBe('claude-opus-4-1')
})

for (const [how, world] of [
  ['never answers', { fableVerdictFails: true }],
  ['exits 2', { fableVerdictExit: 2, fable: 'Traceback (most recent call last)' }],
  ['prints no verdict', { fable: 'Fable: opus (an older sessions.py)' }],
] as const) {
  for (const [who, surfaces, isInteractive] of [
    ['a terminal session', ['terminal'], true],
    ['a VS Code panel session (an SDK process: isInteractive false, I1)', ['vscode'], false],
    ['a Remote Control session (the phone alone, M13)', ['mobile'], true],
  ] as const) {
    const attended = surfaces[0] !== 'mobile'
    test(`a verdict run that ${how}: ${who} goes on ${attended ? 'Fable' : 'opus, told'}`, async ($, on) => {
      const w = engine(on, { ...world, surfaces: [...surfaces] })
      const models = modelsStepper(on)
      await $.session.start({ ...START, isInteractive })
      await stepOn($, FABLE_ID)
      expect(models).toEqual([attended ? FABLE_ID : 'opus'])
      expect(w.fableAsks()).toEqual([['fable', '--json', '--refresh', ...(attended ? [] : ['--unattended'])]])
      expect(fableLines(await $.tool.call(BASH))).toEqual(attended ? [] : [FABLE_BLIND])
    })
  }
}

test('a headless session (no surface: a plain -p run) puts every Fable step and spawn on opus, under the share too (C1)',
  async ($, on) => {
  const w = engine(on, { fable: FABLE_UNDER })
  const models = modelsStepper(on)
  const spawned: (string | undefined)[] = []
  on('agent.spawn', ($, e) => {
    spawned.push(e.model)
    return { model: e.model ?? 'opus', agentId: 'a1' }
  })
  await $.session.start({ ...START, isInteractive: false })
  await stepOn($, FABLE_ID)
  await stepOn($, 'fable[1m]')
  await $.agent.spawn({ ...DESK_SPAWN, model: 'fable' })
  expect(models).toEqual(['opus', 'opus[1m]'])
  expect(spawned).toEqual(['opus'])
  expect(w.fableAsks()).toEqual([]) // no verdict needed
  expect(fableLines(await $.tool.call(BASH))).toEqual([FABLE_HEADLESS])
  await stepOn($, 'claude-opus-4-1')
  expect(models.at(-1)).toBe('claude-opus-4-1')
})

test('a failed run keeps the last good verdict: opus until its reset, one run a minute, nothing told again (I2)',
  async ($, on) => {
  const w = engine(on, { ...AT_TERMINAL, fable: FABLE_OVER, hereLine: '' })
  const models = modelsStepper(on)
  await $.session.start(START)
  await stepOn($, FABLE_ID)
  expect(fableLines(await $.tool.call(BASH))).toEqual([FABLE_TOLD])
  w.world.fableVerdictFails = true
  for (let minute = 1; minute <= 5; minute++) {
    await w.clock.advance(61_000)
    await stepOn($, FABLE_ID)
    await stepOn($, FABLE_ID)
  }
  expect(models).toEqual(Array(11).fill('opus'))
  expect(w.fableAsks().length).toBe(6)
  expect(fableLines(await $.tool.call(BASH))).toEqual([])
  await w.clock.advance(60 * MIN) // past the reading's reset (21:00): unknown, attended -> Fable, told once
  await stepOn($, FABLE_ID)
  expect(models.at(-1)).toBe(FABLE_ID)
  expect(fableLines(await $.tool.call(BASH))).toEqual(['Fable again: the Fable week reset'])
})

test('a failed run keeps a fable verdict for FABLE_VERDICT_STALE_MS, then the unknown rule (I2)', async ($, on) => {
  const w = engine(on, { surfaces: ['mobile'], fable: FABLE_UNDER, hereLine: '' })
  const models = modelsStepper(on)
  await $.session.start(START)
  await stepOn($, FABLE_ID)
  w.world.fableVerdictFails = true
  await w.clock.advance(9 * MIN)
  await stepOn($, FABLE_ID)
  expect(models).toEqual([FABLE_ID, FABLE_ID]) // unattended, yet the last good fable stands
  await w.clock.advance(2 * MIN)
  await stepOn($, FABLE_ID)
  expect(models.at(-1)).toBe('opus')
  expect(fableLines(await $.tool.call(BASH))).toEqual([FABLE_BLIND])
})

test("an ended agent's untaken line goes to the main loop; it waits on no Agent call after (M11)", async ($, on) => {
  const w = engine(on, { ...AT_TERMINAL, fable: FABLE_OVER })
  on('agent.spawn', ($, e) => ({ model: e.model ?? 'opus', agentId: 'a1' }))
  await $.session.start(START)
  await $.agent.spawn({ ...DESK_SPAWN, model: 'fable', background: false })
  await $.turn.complete({ ...turnDone('answer'), agentId: 'a1' })
  w.world.toolAnswer = { result: 'done, no record' } // an Agent result that names no agent
  expect(fableLines(await $.tool.call(AGENT_CALL))).toEqual([FABLE_TOLD])
})

test('in an autonomous project a failed verdict puts a Fable step on opus, and sessions.py is told unattended', async ($, on) => {
  const autonomous = () => ({ ...quiet(), projectMode: { mode: 'autonomous', dayStart: '06:00', label: 'autonomous' } })
  const w = engine(on, { ...AT_TERMINAL, board: autonomous, fableVerdictFails: true })
  const models = modelsStepper(on)
  await $.session.start(START)
  await w.clock.advance(10_000) // the board says the mode
  await stepOn($, FABLE_ID)
  expect(models).toEqual(['opus'])
  expect(w.fableAsks()).toEqual([['fable', '--json', '--refresh', '--unattended']])
})

test("the guard's own failure never fails the step: it goes out as it was, and is noted", async ($, on) => {
  const w = engine(on, { ...AT_TERMINAL, fable: FABLE_OVER, pidFailsOnce: true })
  const models = modelsStepper(on)
  await stepOn($, FABLE_ID) // before any tick: the guard reads the process id itself, and that is refused
  expect(models).toEqual([FABLE_ID])
  expect(w.fableAsks()).toEqual([])
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(logged(w, 'Fable guard failed on a step')).toBe(true)
})

test('one sessions.py fable run a minute, however many Fable steps; steps at once share the run', async ($, on) => {
  const w = engine(on, { ...AT_TERMINAL, fable: FABLE_OVER })
  const models = modelsStepper(on)
  await $.session.start(START)
  await Promise.all([stepOn($, FABLE_ID), stepOn($, FABLE_ID, 'a1'), stepOn($, FABLE_ID)])
  await stepOn($, FABLE_ID)
  expect(w.fableAsks().length).toBe(1)
  await w.clock.advance(59_000)
  await stepOn($, FABLE_ID)
  expect(w.fableAsks().length).toBe(1)
  await w.clock.advance(2_000)
  await stepOn($, FABLE_ID)
  expect(w.fableAsks().length).toBe(2)
  expect(models).toEqual(['opus', 'opus', 'opus', 'opus', 'opus', 'opus'])
})

test('a spawn past the share starts on opus when it names Fable or inherits a Fable parent; no model is left alone',
  async ($, on) => {
  const w = engine(on, { ...AT_TERMINAL, fable: FABLE_OVER })
  const spawned: (string | undefined)[] = []
  on('agent.spawn', ($, e) => {
    spawned.push(e.model)
    return { model: e.model ?? 'opus', agentId: `a${spawned.length}` }
  })
  await $.session.start(START)
  await $.agent.spawn({ ...DESK_SPAWN, model: 'fable' })
  await $.agent.spawn({ ...DESK_SPAWN, model: FABLE_ID })
  await $.agent.spawn({ ...DESK_SPAWN, model: 'inherit', parentModel: 'fable[1m]' })
  await $.agent.spawn({ ...DESK_SPAWN, parentModel: FABLE_ID })
  await $.agent.spawn({ ...DESK_SPAWN, model: 'inherit' })
  await $.agent.spawn({ ...DESK_SPAWN, model: 'sonnet', parentModel: FABLE_ID })
  expect(spawned).toEqual(['opus', 'opus', 'opus[1m]', undefined, 'inherit', 'sonnet']) // M2: the parent's suffix
  expect(w.fableAsks().length).toBe(1)
  w.world.fable = FABLE_UNDER
  await w.clock.advance(61_000)
  await $.agent.spawn({ ...DESK_SPAWN, model: 'fable' })
  expect(spawned.at(-1)).toBe('fable')
})

test("a spawn put on opus is told through its Agent call's result, not the main loop's other tools", async ($, on) => {
  const w = engine(on, { ...AT_TERMINAL, fable: FABLE_OVER })
  on('agent.spawn', ($, e) => ({ model: e.model ?? 'opus', agentId: 'a1' }))
  await $.session.start(START)
  await $.agent.spawn({ ...DESK_SPAWN, model: 'fable' })
  expect(fableLines(await $.tool.call(BASH))).toEqual([])
  w.world.toolAnswer = { result: { status: 'async_launched', agentId: 'a1' }, text: 'launched' }
  expect(fableLines(await $.tool.call(AGENT_CALL))).toEqual([FABLE_TOLD])
})

test("a foreground agent's Fable step put on opus is told through its Agent call's result; a background one's, the main loop",
  async ($, on) => {
  const w = engine(on, { ...AT_TERMINAL, fable: FABLE_OVER })
  const models = modelsStepper(on)
  let next = 0
  on('agent.spawn', ($, e) => ({ model: e.model ?? 'opus', agentId: `a${++next}` }))
  await $.session.start(START)
  await $.agent.spawn({ ...DESK_SPAWN, background: false }) // no model: its steps decide (D3)
  await stepOn($, FABLE_ID, 'a1')
  expect(models).toEqual(['opus'])
  expect(fableLines(await $.tool.call(BASH))).toEqual([])
  w.world.toolAnswer = { result: { status: 'completed', agentId: 'a1', content: [] }, text: 'done' }
  expect(fableLines(await $.tool.call(AGENT_CALL))).toEqual([FABLE_TOLD])
  // A new week past the share, told again: a background agent's Agent call answered at its start, so the main loop hears.
  w.world.fable = { ...FABLE_OVER, resetsAt: '2026-10-20T21:00:00Z' }
  w.world.toolAnswer = undefined
  await w.clock.advance(61_000)
  await $.agent.spawn(DESK_SPAWN)
  await stepOn($, FABLE_ID, 'a2')
  expect(fableLines(await $.tool.call(BASH))).toEqual([FABLE_TOLD])
})

test('the coordinator reads the Fable week every 5 minutes while the last reading is just under the share', async ($, on) => {
  const near = { ...FABLE_UNDER, percentUsed: 70 }
  const w = engine(on, { board: () => ({ ...quiet(), fableGuard: near }), hereLine: '' })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.fableRuns().length).toBe(1)
  await w.clock.advance(4 * MIN)
  expect(w.fableRuns().length).toBe(1)
  await w.clock.advance(3 * MIN)
  expect(w.fableRuns().length).toBe(2)
  // At or over the share: the verdict holds opus until the reset; the normal half hour.
  w.world.board = () => ({ ...quiet(), fableGuard: { ...near, percentUsed: 85 } })
  await w.clock.advance(7 * MIN)
  expect(w.fableRuns().length).toBe(2)
})

test('Fable back after the reset is told once', async ($, on) => {
  const w = engine(on, { ...AT_TERMINAL, fable: FABLE_OVER, hereLine: '' })
  const models = modelsStepper(on)
  await $.session.start(START)
  await stepOn($, FABLE_ID)
  expect(fableLines(await $.tool.call(BASH))).toEqual([FABLE_TOLD])
  w.world.fable = { ...FABLE_UNDER, percentUsed: 2, resetsAt: '2026-10-20T21:00:00Z' }
  await w.clock.advance(61 * MIN) // past 21:00
  await stepOn($, FABLE_ID)
  expect(models).toEqual(['opus', FABLE_ID])
  expect(fableLines(await $.tool.call(BASH))).toEqual(['Fable again: the Fable week reset'])
  await w.clock.advance(61_000)
  await stepOn($, FABLE_ID)
  expect(fableLines(await $.tool.call(BASH))).toEqual([])
})

// j108 D3: in an autonomous project a key session's main loop runs on Fable, held for the turn (owner change: every
// cause hard, a held step goes down per step as j116).
const KEY_FABLE = { ...FABLE_UNDER, unattended: true, cause: null, key: true, mainLoop: 'fable' }
const KEY_SHARE = { ...FABLE_OVER, unattended: true, cause: 'share', key: true, mainLoop: 'opus' }
const KEY_DROPPED = { ...KEY_FABLE, key: false, mainLoop: 'opus' } // mode attended again, or the key flag off
const KEY_ZERO = { ...KEY_SHARE, share: 0, cause: 'zero', reason: 'share 0: opus always' }
const ASK_UNATTENDED = ['fable', '--json', '--refresh', '--unattended']
const MAIN_TURN = { text: 'go', turnId: 't1' }

// A session at a terminal in an autonomous project (unattended by the mode), the board read once.
const keySession = async ($: Kit, on: On, fable: object, spawned?: (string | undefined)[]) => {
  const w = engine(on, { ...AT_TERMINAL, board: autonomousQuiet, fable } as never)
  const models = modelsStepper(on)
  if (spawned) on('agent.spawn', ($, e) => {
    spawned.push(e.model)
    return { model: e.model ?? 'opus', agentId: `a${spawned.length}` }
  })
  await $.session.start(START)
  await w.clock.advance(10_000) // the board says the mode
  return { w, models }
}

test('a key session in an autonomous project: an opus main-loop step goes out on Fable, held for the turn', async ($, on) => {
  const { w, models } = await keySession($, on, KEY_FABLE)
  await $.turn.start(MAIN_TURN)
  await stepOn($, 'opus[1m]')
  await stepOn($, 'opus[1m]')
  expect(models).toEqual(['fable[1m]', 'fable[1m]'])
  expect(w.fableAsks()).toEqual([ASK_UNATTENDED])
  expect(fableLines(await $.tool.call(BASH))).toEqual([])
})

for (const [how, world, asks] of [
  ['in attended mode', { ...AT_TERMINAL, board: () => ({ ...quiet(), ...projectMode('attended') }), fable: KEY_FABLE }, 0],
  ['for a verdict whose main loop is opus', { ...AT_TERMINAL, board: autonomousQuiet, fable: KEY_DROPPED }, 1],
  ['in a headless session', { board: autonomousQuiet, fable: KEY_FABLE }, 0],
] as const) {
  test(`no up-rewrite ${how}: the main loop stays on its own model, nothing told`, async ($, on) => {
    const w = engine(on, world as never)
    const models = modelsStepper(on)
    await $.session.start(START)
    await w.clock.advance(10_000)
    await $.turn.start(MAIN_TURN)
    await stepOn($, 'opus')
    await stepOn($, 'opus')
    expect(models).toEqual(['opus', 'opus'])
    expect(w.fableAsks().length).toBe(asks)
    expect(fableLines(await $.tool.call(BASH))).toEqual([])
  })
}

test('the hold clears at the next main turn.start; an agent turn.start leaves it', async ($, on) => {
  const { w, models } = await keySession($, on, KEY_FABLE)
  await $.turn.start(MAIN_TURN)
  await stepOn($, 'opus[1m]')
  await $.turn.start(agentStart('a1'))
  await stepOn($, 'opus', 'a1') // an agent's step: j116's guard alone
  await stepOn($, 'opus[1m]') // still held
  await stepOn($, 'sonnet') // another model than the hold began on: as it came (final I2)
  await $.turn.start({ text: 'next', turnId: 't2' })
  await stepOn($, 'sonnet') // decided again, from this turn's model
  expect(models).toEqual(['fable[1m]', 'opus', 'fable[1m]', 'sonnet', 'fable'])
  expect(w.fableAsks()).toEqual([ASK_UNATTENDED])
})

test('mid-turn a share stop takes a held step to opus, told with its cause; Fable again puts it back', async ($, on) => {
  const { w, models } = await keySession($, on, KEY_FABLE)
  await $.turn.start(MAIN_TURN)
  await stepOn($, 'opus[1m]')
  w.world.fable = KEY_SHARE
  await w.clock.advance(61_000)
  await stepOn($, 'opus[1m]')
  expect(models).toEqual(['fable[1m]', 'opus[1m]'])
  expect(fableLines(await $.tool.call(BASH))).toEqual([`${FABLE_TOLD} [share]`])
  w.world.fable = KEY_FABLE
  await w.clock.advance(61_000)
  await stepOn($, 'opus[1m]')
  expect(models.at(-1)).toBe('fable[1m]')
  expect(fableLines(await $.tool.call(BASH))).toEqual([])
})

test('a key session at share 0 stays on its own model, told once with the cause zero (M5)', async ($, on) => {
  const { models } = await keySession($, on, KEY_ZERO)
  await $.turn.start(MAIN_TURN)
  await stepOn($, 'opus')
  expect(models).toEqual(['opus'])
  expect(fableLines(await $.tool.call(BASH))).toEqual(['Fable -> opus: Fable week 85% >= share 0% (SINTER_FABLE_SHARE) [zero]'])
  await $.turn.start({ text: 'next', turnId: 't2' })
  await stepOn($, 'opus')
  expect(models).toEqual(['opus', 'opus'])
  expect(fableLines(await $.tool.call(BASH))).toEqual([])
})

test('mode attended or the key flag off stops up-rewrites within one verdict period', async ($, on) => {
  const { w, models } = await keySession($, on, KEY_FABLE)
  await $.turn.start(MAIN_TURN)
  await stepOn($, 'opus[1m]')
  w.world.fable = KEY_DROPPED
  await w.clock.advance(30_000)
  await stepOn($, 'opus[1m]') // the verdict in force still says Fable
  await w.clock.advance(31_000)
  await stepOn($, 'opus[1m]')
  await stepOn($, 'opus[1m]')
  expect(models).toEqual(['fable[1m]', 'fable[1m]', 'opus[1m]', 'opus[1m]'])
  expect(fableLines(await $.tool.call(BASH))).toEqual([])
})

test("in a held turn an inherit spawn runs on the session's own model, no verdict asked; no model or another is left alone; an explicit fable spawn follows the full verdict (I2)",
  async ($, on) => {
  const spawned: (string | undefined)[] = []
  const { w } = await keySession($, on, KEY_FABLE, spawned)
  await $.turn.start(MAIN_TURN)
  await stepOn($, 'opus[1m]')
  await $.agent.spawn({ ...DESK_SPAWN, model: 'inherit', parentModel: 'fable[1m]' })
  await $.agent.spawn({ ...DESK_SPAWN, parentModel: 'fable[1m]' }) // the agent definition's own model stands
  await $.agent.spawn({ ...DESK_SPAWN, model: 'sonnet', parentModel: 'fable[1m]' })
  await $.agent.spawn({ ...DESK_SPAWN, model: 'inherit', parentModel: 'fable[1m]', fork: true }) // a fork always inherits
  expect(spawned).toEqual(['opus[1m]', undefined, 'sonnet', 'inherit'])
  expect(w.fableAsks().length).toBe(1)
  await $.agent.spawn({ ...DESK_SPAWN, model: 'fable' })
  w.world.fable = KEY_SHARE
  await w.clock.advance(61_000)
  await $.agent.spawn({ ...DESK_SPAWN, model: 'fable' })
  expect(spawned.slice(4)).toEqual(['fable', 'opus'])
})

test('a mod loaded mid-turn decides the hold at the first main step, with no turn.start seen', async ($, on) => {
  const { models } = await keySession($, on, KEY_FABLE)
  await stepOn($, 'opus')
  await stepOn($, 'opus')
  expect(models).toEqual(['fable', 'fable'])
})

test('a verdict from an older sessions.py, with no main loop, never puts the main loop on Fable', async ($, on) => {
  const { w, models } = await keySession($, on, FABLE_UNDER)
  await $.turn.start(MAIN_TURN)
  await stepOn($, 'opus')
  expect(models).toEqual(['opus'])
  expect(w.fableAsks()).toEqual([ASK_UNATTENDED])
  expect(fableLines(await $.tool.call(BASH))).toEqual([])
})

test('j964: once a verdict said no key main loop goes on Fable, later turns ask none; a Fable step, a spawn still do', async ($, on) => {
  const spawned: (string | undefined)[] = []
  const { w, models } = await keySession($, on, { ...KEY_DROPPED, key: true, keyMainLoop: false }, spawned)
  await $.turn.start(MAIN_TURN)
  await stepOn($, 'opus')
  expect(w.fableAsks()).toEqual([ASK_UNATTENDED])
  await w.clock.advance(61_000)
  await $.turn.start({ text: 'next', turnId: 't2' })
  await stepOn($, 'opus')
  expect(w.fableAsks().length).toBe(1)
  w.world.fable = { ...KEY_SHARE, keyMainLoop: false }
  await stepOn($, 'fable')
  expect(w.fableAsks().length).toBe(2)
  expect(models).toEqual(['opus', 'opus', 'opus'])
  expect(fableLines(await $.tool.call(BASH))).toEqual([`${FABLE_TOLD} [share]`])
  await w.clock.advance(61_000)
  await $.agent.spawn({ ...DESK_SPAWN, model: 'fable' })
  expect(w.fableAsks().length).toBe(3)
  expect(spawned).toEqual(['opus'])
})

test('a verdict with no key main loop on Fable stands 30 minutes; then a main turn asks again', async ($, on) => {
  const w = engine(on, { ...AT_TERMINAL, board: () => ({ ...board([], false), ...projectMode('autonomous') }), hereLine: '',
    fable: { ...KEY_DROPPED, keyMainLoop: false } } as never)
  modelsStepper(on)
  await $.session.start(START)
  await w.clock.advance(10_000)
  const turn = async (turnId: string) => {
    await $.turn.start({ text: 'go', turnId })
    await stepOn($, 'opus')
    return w.fableAsks().length
  }
  expect(await turn('t1')).toBe(1)
  await w.clock.advance(29 * MIN)
  expect(await turn('t2')).toBe(1)
  await w.clock.advance(2 * MIN)
  expect(await turn('t3')).toBe(2)
})

test('j964: a key session kept on its own model is told at a later turn while key main loops may go on Fable', async ($, on) => {
  const { w } = await keySession($, on, { ...KEY_DROPPED, keyMainLoop: true })
  await $.turn.start(MAIN_TURN)
  await stepOn($, 'opus')
  expect(fableLines(await $.tool.call(BASH))).toEqual([])
  w.world.fable = { ...KEY_SHARE, keyMainLoop: true }
  await w.clock.advance(61_000)
  await $.turn.start({ text: 'next', turnId: 't2' })
  await stepOn($, 'opus')
  expect(w.fableAsks().length).toBe(2)
  expect(fableLines(await $.tool.call(BASH))).toEqual([`${FABLE_TOLD} [share]`])
})

test("in a held turn a nested agent's inherit spawn is left alone; a Fable parent's child follows j116 D4 (I-1)", async ($, on) => {
  const spawned: (string | undefined)[] = []
  const { w } = await keySession($, on, KEY_FABLE, spawned)
  await $.turn.start(MAIN_TURN)
  await stepOn($, 'opus[1m]')
  await $.agent.spawn({ ...DESK_SPAWN, model: 'inherit', parentModel: 'fable[1m]' }) // the main loop's: pinned
  await $.agent.spawn({ ...DESK_SPAWN, model: 'inherit', parentModel: 'sonnet', parentAgentId: 'a1' } as never)
  w.world.fable = KEY_SHARE
  await w.clock.advance(61_000)
  await $.agent.spawn({ ...DESK_SPAWN, model: 'inherit', parentModel: 'fable', parentAgentId: 'a1' } as never)
  expect(spawned).toEqual(['opus[1m]', 'inherit', 'opus'])
})

test("a held step j116's guard takes down goes out on the step as it came, told as j116 (M-1)", async ($, on) => {
  const { w, models } = await keySession($, on, KEY_FABLE)
  await $.turn.start(MAIN_TURN)
  await stepOn($, 'sonnet')
  w.world.fable = KEY_SHARE
  await w.clock.advance(61_000)
  await stepOn($, 'sonnet')
  await stepOn($, 'fable') // a Fable step taken down stays off Fable
  expect(models).toEqual(['fable', 'sonnet', 'opus'])
  expect(fableLines(await $.tool.call(BASH))).toEqual([`${FABLE_TOLD} [share]`])
})

test('a held step after the mode turned attended: the hold clears, the step as it came (M-2)', async ($, on) => {
  const { w, models } = await keySession($, on, KEY_FABLE)
  await $.turn.start(MAIN_TURN)
  await stepOn($, 'opus')
  w.world.board = () => ({ ...quiet(), ...projectMode('attended') }) as never
  await w.clock.advance(2 * MIN) // the next tick's board says the mode; sessions.py still says Fable
  await stepOn($, 'opus')
  w.world.board = autonomousQuiet as never
  await w.clock.advance(2 * MIN)
  await stepOn($, 'opus') // cleared for the rest of the turn
  expect(models).toEqual(['fable', 'opus', 'opus'])
})

test('a key session whose own model is Fable: no hold, j116 alone (M-4)', async ($, on) => {
  const spawned: (string | undefined)[] = []
  const { w, models } = await keySession($, on, KEY_FABLE, spawned)
  await $.turn.start(MAIN_TURN)
  await stepOn($, 'fable')
  await $.agent.spawn({ ...DESK_SPAWN, model: 'inherit', parentModel: 'fable' }) // no hold: not pinned
  w.world.fable = KEY_SHARE
  await w.clock.advance(61_000)
  await stepOn($, 'fable')
  expect(models).toEqual(['fable', 'opus'])
  expect(spawned).toEqual(['inherit'])
  expect(fableLines(await $.tool.call(BASH))).toEqual([`${FABLE_TOLD} [share]`])
})

test('a held step whose verdict runs fail with nothing held: the step as it came, told (M-4)', async ($, on) => {
  const { w, models } = await keySession($, on, KEY_FABLE)
  await $.turn.start(MAIN_TURN)
  await stepOn($, 'sonnet')
  w.world.fableVerdictFails = true
  await w.clock.advance(11 * MIN) // past the last good verdict's standing (I2)
  await stepOn($, 'sonnet')
  expect(models).toEqual(['fable', 'sonnet'])
  expect(fableLines(await $.tool.call(BASH))).toEqual([FABLE_BLIND])
})

test('a held step reads who is there and the verdict once (M-5)', async ($, on) => {
  const { w, models } = await keySession($, on, KEY_FABLE)
  await $.turn.start(MAIN_TURN)
  const before = w.surfaceReads()
  await stepOn($, 'opus') // the turn's first: decides the hold and steps on that one reading
  expect(w.surfaceReads() - before).toBe(1)
  await stepOn($, 'opus')
  expect(w.surfaceReads() - before).toBe(2)
  expect(models).toEqual(['fable', 'fable'])
})

// j108 final I2/T2: in a held turn only the model the turn began on is the main loop's; a side call on another model
// (compaction, a small-model call, a model change) goes out as it came, j116's guard per step.
test('in a held turn a main step on another model than the hold began on goes out as it came, j116 per step (I2)', async ($, on) => {
  const { w, models } = await keySession($, on, KEY_FABLE)
  await $.turn.start(MAIN_TURN)
  await stepOn($, 'opus[1m]')
  await stepOn($, 'haiku')
  await stepOn($, 'opus') // the same model, another context: not the hold's
  await stepOn($, 'opus[1m]')
  expect(models).toEqual(['fable[1m]', 'haiku', 'opus', 'fable[1m]'])
  w.world.fable = KEY_SHARE
  await w.clock.advance(61_000)
  await stepOn($, 'fable') // a Fable side call past the share: j116's opus
  expect(models.at(-1)).toBe('opus')
  expect(fableLines(await $.tool.call(BASH))).toEqual([`${FABLE_TOLD} [share]`])
})

// j108 final T3: who is there is read at each held step; none attached any more = headless (C1), never Fable.
test('in a held turn the surfaces gone mid-turn: the step as it came, told the headless line (T3)', async ($, on) => {
  const { w, models } = await keySession($, on, KEY_FABLE)
  await $.turn.start(MAIN_TURN)
  await stepOn($, 'opus[1m]')
  w.world.surfaces = []
  await stepOn($, 'opus[1m]')
  expect(models).toEqual(['fable[1m]', 'opus[1m]'])
  expect(fableLines(await $.tool.call(BASH))).toEqual(["Fable -> opus: headless session, no one to answer Claude Code's credit prompt"])
})

// j108 final T6: a new turn whose verdict run fails holds on the last good `fable` verdict for FABLE_VERDICT_STALE_MS (I2).
test('a new turn while the verdict runs fail: held on the last good verdict within its standing, none after (T6)', async ($, on) => {
  const { w, models } = await keySession($, on, KEY_FABLE)
  await $.turn.start(MAIN_TURN)
  await stepOn($, 'opus')
  w.world.fableVerdictFails = true
  await w.clock.advance(5 * MIN)
  await $.turn.start({ text: 'next', turnId: 't2' })
  await stepOn($, 'opus') // the run fails; the verdict read 5 min ago stands
  await w.clock.advance(6 * MIN)
  await $.turn.start({ text: 'third', turnId: 't3' })
  await stepOn($, 'opus') // 11 min: nothing stands; unattended and unknown: no hold
  expect(models).toEqual(['fable', 'fable', 'opus'])
})

// The fixture resolves disk and process calls as microtasks. Detached prompts (including their
// first unread-note check) and usage reads must finish before counting their effects.
const settled = () => new Promise(resolve => setTimeout(resolve, 0))

// j108 final I1: a held main loop burns Fable between readings; while it holds, the session reads the week every
// FABLE_NEAR_MS itself (no coordinator needed), sharing the coordinator's stamp; outside a hold, j74/j116 as before.
test('a session holding its main loop on Fable reads the Fable week every 5 minutes while it steps; none after the hold (I1)', async ($, on) => {
  const w = engine(on, { ...AT_TERMINAL, board: () => ({ ...board([session('guns')], false), ...projectMode('autonomous') }), fable: KEY_FABLE, hereLine: '' } as never)
  const models = modelsStepper(on)
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.fableRuns()).toEqual([]) // not the coordinator: no reading of its own (j74)
  // The held reading starts unawaited (fableguard.ts heldReading): its run reaches process.run a few microtasks after
  // the step returns, so each count waits one macrotask (every microtask drained) first.
  await $.turn.start(MAIN_TURN)
  await stepOn($, 'opus')
  await settled()
  expect(w.fableRuns().length).toBe(1)
  await w.clock.advance(4 * MIN)
  await stepOn($, 'opus')
  await settled()
  expect(w.fableRuns().length).toBe(1)
  await w.clock.advance(2 * MIN)
  await stepOn($, 'opus')
  await settled()
  expect(w.fableRuns().length).toBe(2)
  w.world.fable = KEY_DROPPED // the hold ends
  await w.clock.advance(61_000)
  await stepOn($, 'opus')
  await w.clock.advance(6 * MIN)
  await stepOn($, 'opus')
  await settled()
  expect(models).toEqual(['fable', 'fable', 'fable', 'opus', 'opus'])
  expect(w.fableRuns().length).toBe(2)
})

test('j129: an agent that ends on an API error tells its own session once; other ends and main-loop errors do not', async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.session.start(START)
  await w.clock.advance(1_000)
  const before = w.prompts.length
  await $.turn.start({ text: '', turnId: 't9', agentId: 'a1' } as never)
  await $.turn.complete({ ...turnDone('answer'), agentId: 'a1' } as never)
  await $.turn.complete(turnDone('error'))
  await settled()
  expect(w.prompts.length).toBe(before)
  await $.turn.start({ text: '', turnId: 't9', agentId: 'a1' } as never)
  await $.turn.complete({ ...turnDone('error'), agentId: 'a1' } as never)
  await settled()
  expect(w.prompts.length).toBe(before + 1)
  expect(w.prompts[before]).toContain('(a1) stopped on an API error')
})

test('j129: an agent that ends on an API error tells nothing in a project that is not set up', async ($, on) => {
  const w = engine(on, { setUp: false })
  await $.session.start(START)
  await w.clock.advance(1_000)
  const before = w.prompts.length
  await $.turn.start({ text: '', turnId: 't9', agentId: 'a1' } as never)
  await $.turn.complete({ ...turnDone('error'), agentId: 'a1' } as never)
  await settled()
  expect(w.prompts.length).toBe(before)
})

test('j129: the agent-error prompt names the agent by its description', async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  on('agent.spawn', () => ({ model: 'opus', agentId: 'a1' }))
  await $.session.start(START)
  await w.clock.advance(1_000)
  await $.agent.spawn(DESK_SPAWN)
  const before = w.prompts.length
  await $.turn.start({ text: '', turnId: 't9', agentId: 'a1' } as never)
  await $.turn.complete({ ...turnDone('error'), agentId: 'a1' } as never)
  await settled()
  expect(w.prompts.length).toBe(before + 1)
  expect(w.prompts[before]).toContain('"Build T2" (a1)')
})

test('j129: a disk check that fails on an agent error end sends nothing and the hook still reaches the tick start', async ($, on) => {
  const w = engine(on, { board: () => board([], false), existsFails: true })
  await $.turn.complete({ ...turnDone('error'), agentId: 'a1' } as never) // no session start: only this hook's ensureStarted runs the tick
  w.world.existsFails = false // a hook that throws is skipped by the engine, so only the tick it never started is missing
  await w.clock.advance(1_000)
  expect(w.prompts).toEqual([])
  expect(w.boards().length).toBeGreaterThan(0)
})
