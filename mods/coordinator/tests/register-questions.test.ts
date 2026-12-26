import { expect } from 'claude-code/testing'
import { test, NOW, MIN, SESSIONS_PY, session, board, engine, turnDone, published, logged, typed, coordinatorUp,
  peer, typed as prompt } from './world.ts'
import { SEAT_AGENT_DENY, SEAT_WORD_DENY } from '../hooks/seatmove.ts'

// -- a question to the person reaches Needs you (j54, Robin 2026-10-15) ---------------------------------------------

const asking = (answer: string) => ({ ...turnDone('answer'), answer })

const askeds = (w: { runs: { argv: string[] }[] }) =>
  w.runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'asked').map(r => r.argv.slice(3))

test('a turn of its own that ends on a question makes it an ask, then reads the status line again', async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.turn.complete(asking('Spec written.\n\nWhich of A or B?'))
  await w.clock.advance(1_000)
  expect(askeds(w)).toEqual([['Which of A or B?']])
  expect(w.heres().length).toBe(1)
})

test("an answer with no closing question, an error or a subagent's question asks nothing", async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.turn.complete(asking('All built.'))
  await $.turn.complete({ ...asking('Which?'), reason: 'error' })
  await $.turn.complete({ ...asking('Which?'), agentId: 'a1' })
  await w.clock.advance(1_000)
  expect(askeds(w)).toEqual([])
})

test("the person's next prompt answers it through spoke; another session's, a plugin's or a meta prompt does not", async ($, on) => {
  // j444: a peer's message the session takes up never clears the person's question.
  const w = engine(on, { board: () => board([], false) })
  await $.turn.complete(asking('Which of A or B?'))
  await w.clock.advance(1_000)
  await $.prompt.submit(typed('peer'))
  await $.prompt.submit(typed('plugin'))
  await $.prompt.submit(typed('unclassified', true))
  await w.clock.advance(1_000)
  expect(askeds(w)).toEqual([['Which of A or B?']])
  expect(spokes(w)).toBe(0)
  await $.prompt.submit(typed('composer'))
  await w.clock.advance(1_000)
  expect(askeds(w)).toEqual([['Which of A or B?']])
  expect(spokes(w)).toBe(1)
  await $.turn.complete(asking('Which of A or B?'))  // asked again after the answer: a new ask
  await w.clock.advance(1_000)
  expect(askeds(w)).toEqual([['Which of A or B?'], ['Which of A or B?']])
})

test('a new question keeps the one still waiting; the same question again runs nothing', async ($, on) => {
  // j444: a later turn's question answered the earlier one, which then vanished from Needs you unanswered.
  const w = engine(on, { board: () => board([], false) })
  await $.turn.complete(asking('Which map?'))
  await $.turn.complete(asking('Which map?'))
  await $.turn.complete(asking('Which mode?'))
  await w.clock.advance(1_000)
  expect(askeds(w)).toEqual([['Which map?'], ['Which mode?']])
})

test("the question dialog's question waits on the person while it is open, and is cleared once answered", async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.tool.call({ tool: 'AskUserQuestion', questions: [{ question: 'Which map?', header: 'Map', options: [], multiSelect: false }] } as never)
  await w.clock.advance(1_000)
  expect(askeds(w)).toEqual([['--dialog', 'Which map?'], ['--answered', 'Which map?']]) // j152: marked a dialog
})

test('in a project not set up for /sessions: no run', async ($, on) => {
  const w = engine(on, { setUp: false })
  await $.turn.complete(asking('Which map?'))
  await $.prompt.submit(typed('sdk'))
  await w.clock.advance(1_000)
  expect(askeds(w)).toEqual([])
  expect(spokes(w)).toBe(0)
})

// j289: only the person's prompt holds a place at once; the session's own turns, a peer's or a plugin's never do.
const spokes = (w: { runs: { argv: string[] }[] }) =>
  w.runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'spoke').length

test("the person's prompt runs spoke; a peer's, a plugin's or a meta prompt does not", async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.prompt.submit(typed('peer'))
  await $.prompt.submit(typed('plugin'))
  await $.prompt.submit(typed('unclassified', true))
  await w.clock.advance(1_000)
  expect(spokes(w)).toBe(0)
  await $.prompt.submit(typed('composer'))
  await w.clock.advance(1_000)
  expect(spokes(w)).toBe(1)
})

// -- remote mode (j631, j377): a dialog only when the user typed here lately, agents never record an answer, a typed
// prompt ends remote ------------------------------------------------------------------------------------------------

const DIALOG = {
  tool: 'AskUserQuestion', questions: [{ question: 'Which map?', header: 'Map', options: [], multiSelect: false }],
}
const AGENT_DENY = "Only the coordinator's own conversation records the user's answer or decides for the user: tell your caller."
const REMOTE_DENY = 'Remote mode: no question dialog. Put it on the board: sessions.py ask --why "<the question>".'
const remoteChecks = (w: { runs: { argv: string[] }[] }) =>
  w.runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'remote').map(r => r.argv.slice(2))
const spokeRuns = (w: { runs: { argv: string[] }[] }) =>
  w.runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'spoke').map(r => r.argv.slice(2))

test("while the check holds it the dialog is refused with the check's words: no ask, no dialog", async ($, on) => {
  const w = engine(on, { board: () => board([], false), remoteExit: 0, remoteOut: `${REMOTE_DENY}\n` })
  const result = await $.tool.call(DIALOG as never)
  expect(result).toEqual({ deny: REMOTE_DENY })
  expect(remoteChecks(w)).toEqual([['remote', '--check', '--hold']])
  expect(w.toolRuns).toEqual([])
  await w.clock.advance(1_000)
  expect(askeds(w)).toEqual([])
})

test('the check opening it, or failing: the dialog opens as before', async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.tool.call(DIALOG as never)
  w.world.remoteFails = true
  await $.tool.call({ ...DIALOG, questions: [{ ...DIALOG.questions[0], question: 'Which mode?' }] } as never)
  expect(w.toolRuns).toEqual(['AskUserQuestion', 'AskUserQuestion'])
  await w.clock.advance(1_000)
  expect(askeds(w)).toEqual([
    ['--dialog', 'Which map?'], ['--answered', 'Which map?'], ['--dialog', 'Which mode?'], ['--answered', 'Which mode?'],
  ])
})

test("a subagent's dialog is checked as an agent's", async ($, on) => {
  const w = engine(on, { board: () => board([], false), remoteExit: 0, remoteOut: REMOTE_DENY })
  expect(await $.tool.call({ ...DIALOG, agentId: 'a1' } as never)).toEqual({ deny: REMOTE_DENY })
  expect(remoteChecks(w)).toEqual([['remote', '--check', '--hold', '--agent']])
  expect(w.toolRuns).toEqual([])
})

// j377 R1: the mod's own stamp of the user's last typed prompt (typedByPerson) goes to the check; Python judges its age.
const HOLD_DENY = 'No question dialog now (the user has not typed in this window lately, or is away): file it.'
const stamp = (ms: number) => new Date(ms).toISOString()

test('a composer prompt: the dialog check carries its stamp', async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.prompt.submit(typed('composer'))
  await w.clock.advance(5 * MIN)
  await $.tool.call(DIALOG as never)
  expect(remoteChecks(w)).toEqual([['remote', '--check', '--hold', '--typed-at', stamp(NOW)]])
  // ISO 8601 with its offset: Python reads an offset-less stamp as none (held)
  expect(remoteChecks(w)[0]?.[4]).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/)
  expect(w.toolRuns).toEqual(['AskUserQuestion'])
})

test("held after the stamp grows old: the check's words deny", async ($, on) => {
  const w = engine(on, { board: () => board([], false), remoteExit: 0, remoteOut: `${HOLD_DENY}\n` })
  await $.prompt.submit(typed('composer'))
  await w.clock.advance(15 * MIN)
  expect(await $.tool.call(DIALOG as never)).toEqual({ deny: HOLD_DENY })
  expect(remoteChecks(w)).toEqual([['remote', '--check', '--hold', '--typed-at', stamp(NOW)]])
  expect(w.toolRuns).toEqual([])
})

test('auto-continuation and bridge prompts set no stamp', async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.prompt.submit(typed('auto-continuation'))
  await $.prompt.submit(typed('bridge'))
  await w.clock.advance(MIN)
  await $.tool.call(DIALOG as never)
  expect(remoteChecks(w)).toEqual([['remote', '--check', '--hold']])
})

test('an sdk prompt counts only with no phone attached', async ($, on) => {
  const w = engine(on, { board: () => board([], false), surfaces: ['mobile'] })
  await $.prompt.submit(typed('sdk'))
  await w.clock.advance(MIN)
  await $.tool.call(DIALOG as never)
  expect(remoteChecks(w)).toEqual([['remote', '--check', '--hold']])
  w.world.surfaces = ['vscode']
  await $.prompt.submit(typed('sdk'))
  const typedAt = NOW + MIN
  await w.clock.advance(MIN)
  await $.tool.call({ ...DIALOG, questions: [{ ...DIALOG.questions[0], question: 'Which mode?' }] } as never)
  expect(remoteChecks(w)[1]).toEqual(['remote', '--check', '--hold', '--typed-at', stamp(typedAt)])
})

test("a subagent's dialog uses the session's stamp", async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.prompt.submit(typed('composer'))
  await w.clock.advance(MIN)
  await $.tool.call({ ...DIALOG, agentId: 'a1' } as never)
  expect(remoteChecks(w)).toEqual([['remote', '--check', '--hold', '--typed-at', stamp(NOW), '--agent']])
})

test("a subagent's ask --answer --text is refused before it runs; the main loop's runs", async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  const command = `python ${SESSIONS_PY} ask --for guns --answer a3 --text "A, please"`
  const refused = await $.tool.call({ tool: 'Bash', command, agentId: 'a1' } as never)
  expect(refused).toEqual({ deny: AGENT_DENY })
  expect(w.toolRuns).toEqual([])
  await $.tool.call({ tool: 'Bash', command } as never)
  expect(w.toolRuns).toEqual(['Bash'])
  expect(remoteChecks(w)).toEqual([])
})

test("a subagent's answer through the sessions tool is refused too, with no run", async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  const args = ['ask', '--for', 'guns', '--answer', 'a3', '--text', 'A, please']
  const refused = await $.tool.call({ tool: 'mcp__coordinator__sessions', args, agentId: 'a1' } as never)
  // A registered tool answers as its own refusals do (`isError`, text result), not with a hook's `deny`.
  expect(refused).toEqual({ isError: true, result: AGENT_DENY, text: AGENT_DENY })
  expect(w.runs.filter(r => r.argv[2] === 'ask')).toEqual([])
})

// j377 I1: spoke stamps the user's typed prompt (a relayed line then ages off once seen): the mod's alone, on a prompt.
const SPOKE_DENY = "Only the coordinator mod runs sessions.py spoke, on the user's typed prompt: never from a tool call."

test('a model running sessions.py spoke is refused, main loop or subagent, shell or sessions tool: no run', async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  const commands = [`python ${SESSIONS_PY} spoke --typed`, `python "${SESSIONS_PY}" spoke`,
    `& python C:\\Users\\robin\\.claude\\skills\\sessions\\sessions.py spoke --typed`, `python ${SESSIONS_PY} board; python ${SESSIONS_PY} spoke --typed`]
  for (const command of commands) {
    expect(await $.tool.call({ tool: 'Bash', command } as never)).toEqual({ deny: SPOKE_DENY })
    expect(await $.tool.call({ tool: 'PowerShell', command, agentId: 'a1' } as never)).toEqual({ deny: SPOKE_DENY })
  }
  expect(w.toolRuns).toEqual([])
  const viaTool = await $.tool.call({ tool: 'mcp__coordinator__sessions', args: ['spoke', '--typed'] } as never)
  expect(viaTool).toEqual({ isError: true, result: SPOKE_DENY, text: SPOKE_DENY })
  expect(spokeRuns(w)).toEqual([])
})

test("the mod's own spoke on a typed prompt still runs; a command naming spoke otherwise runs", async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.prompt.submit(typed('composer'))
  await w.clock.advance(1_000)
  expect(spokeRuns(w)).toEqual([['spoke', '--typed']])
  await $.tool.call({ tool: 'Bash', command: `python ${SESSIONS_PY} status --doing "spoke to guns"` } as never)
  await $.tool.call({ tool: 'Bash', command: 'grep -n spoke sessions.py' } as never)
  expect(w.toolRuns).toEqual(['Bash', 'Bash'])
})

test('a typed prompt runs spoke --typed; an auto-continuation runs spoke alone', async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  await $.prompt.submit(typed('composer'))
  await w.clock.advance(1_000)
  await $.prompt.submit(typed('auto-continuation'))
  await w.clock.advance(1_000)
  await $.prompt.submit(typed('sdk'))
  await w.clock.advance(1_000)
  expect(spokeRuns(w)).toEqual([['spoke', '--typed'], ['spoke'], ['spoke', '--typed']])
})

// j197: a phone's prompt through Remote Control to a VS Code session came as `sdk` and ended remote while the user
// was away. A phone attached at that moment: the prompt may be its, so spoke alone (it still holds the place).
test('with a phone attached a panel prompt runs spoke alone; with it gone, spoke --typed', async ($, on) => {
  const w = engine(on, { board: () => board([], false), surfaces: ['vscode', 'mobile'] })
  await $.prompt.submit(typed('sdk'))
  await w.clock.advance(1_000)
  await $.prompt.submit(typed('composer'))
  await w.clock.advance(1_000)
  w.world.surfaces = ['vscode']
  await $.prompt.submit(typed('bridge'))
  await w.clock.advance(1_000)
  await $.prompt.submit(typed('sdk'))
  await w.clock.advance(1_000)
  expect(spokeRuns(w)).toEqual([['spoke'], ['spoke'], ['spoke'], ['spoke', '--typed']])
})

test('who is attached unreadable: the prompt runs spoke alone, and the failed read is noted', async ($, on) => {
  const w = await coordinatorUp($, on)
  const failedReads = () => published(w).mod.log.filter((line: string) => line.includes('surfaces read failed')).length
  const before = failedReads()
  w.world.surfacesFail = true
  await $.prompt.submit(typed('sdk'))
  await w.clock.advance(2 * MIN)
  expect(spokeRuns(w)).toEqual([['spoke']])
  expect(failedReads()).toBe(before + 1)
  await $.tool.call(DIALOG as never) // nor is the prompt stamped as typed
  expect(remoteChecks(w).at(-1)).toEqual(['remote', '--check', '--hold'])
})

test("a typed prompt that ended remote is noted with its origin and surfaces, never its text", async ($, on) => {
  const w = await coordinatorUp($, on, { surfaces: ['vscode'], spokeOut: 'Remote off: the user typed in this session.\n' })
  await $.prompt.submit(typed('sdk'))
  await w.clock.advance(2 * MIN)
  expect(spokeRuns(w)).toEqual([['spoke', '--typed']])
  const ended = published(w).mod.log.filter((line: string) => line.includes('remote ended by a typed prompt'))
  expect(ended.length).toBe(1)
  expect(ended[0]).toContain('origin sdk; surfaces vscode')
  expect(ended[0]).toContain('Remote off: the user typed in this session.')
  expect(ended[0]).not.toContain('A, please')
})

test('a typed prompt whose spoke switched nothing notes nothing', async ($, on) => {
  const w = await coordinatorUp($, on, { surfaces: ['vscode'] })
  await $.prompt.submit(typed('composer'))
  await w.clock.advance(2 * MIN)
  expect(spokeRuns(w)).toEqual([['spoke', '--typed']])
  expect(logged(w, 'remote ended')).toBe(false)
})

test("the coordinator's seat goes on the user's word alone, never by an agent, in a shell or the sessions tool", async ($, on) => {
  const w = engine(on, { board: () => board([], false) })
  const refusal = async (call: object) => {
    const answer = await $.tool.call(call as never) as { deny?: string; isError?: boolean; result?: unknown }
    return answer.deny ?? (answer.isError ? answer.result : null)
  }
  const shell = (command: string, over: object = {}) => refusal({ tool: 'Bash', command, ...over })
  const byTool = (args: string[], over: object = {}) => refusal({ tool: 'mcp__coordinator__sessions', args, ...over })
  const RELEASE = `python ${SESSIONS_PY} role release coordinator --to codex`
  const both = async () => [await shell(RELEASE), await byTool(['role', 'release', '--to=codex', 'coordinator'])]
  const REFUSED = [SEAT_WORD_DENY, SEAT_WORD_DENY]

  expect(await both()).toEqual(REFUSED) // no prompt known
  for (const kind of ['composer', 'sdk', 'bridge']) {
    await $.prompt.submit(prompt(kind))
    await $.turn.complete({ ...turnDone('answer'), agentId: 'a1' }) // an agent's end is not the turn's
    expect([kind, ...await both()]).toEqual([kind, null, null])
    await $.turn.complete(turnDone('answer'))
    expect([kind, ...await both()]).toEqual([kind, ...REFUSED])
    await $.prompt.submit(prompt(kind, true))
    expect([kind, ...await both()]).toEqual([kind, ...REFUSED])
    await $.turn.complete(turnDone('answer'))
  }
  for (const kind of ['task-notification', 'scheduled-trigger', 'peer', 'peer-send-message', 'projects-relay', 'channel',
    'coordinator', 'observer', 'observer-activity', 'auto-continuation', 'unclassified', 'slack-ping', 'plugin']) {
    await $.prompt.submit(prompt(kind)) // it begins the turn
    expect([kind, ...await both()]).toEqual([kind, ...REFUSED])
    await $.turn.complete(turnDone('answer'))
  }
  await $.prompt.submit({ text: '/model', wait: false, origin: { kind: 'composer' }, command: { name: 'model', args: '' } } as never)
  expect(await both()).toEqual(REFUSED) // no turn began with it
  await $.turn.start({ text: '/model', turnId: 't1' })
  expect(await both()).toEqual([null, null])
  await $.turn.complete(turnDone('answer'))

  // Typed over a running turn, it counts for the turn it starts, once; one that did not enter counts for none.
  const typedOver = (text: string) => ({ text, wait: false, origin: { kind: 'composer' }, turnId: 't1' }) as never
  const nextTurn = async (text: string) => {
    await $.turn.complete(turnDone('answer'))
    await $.turn.start({ text, turnId: 't2' })
    return both()
  }
  await $.prompt.submit(typedOver('Hand the seat to Codex.'))
  await $.prompt.submit(typedOver('Go'))
  expect(await nextTurn('Google says so')).toEqual(REFUSED)
  expect(await nextTurn('Hand the seat to Codex.')).toEqual([null, null])
  expect(await nextTurn('Hand the seat to Codex.')).toEqual(REFUSED)
  expect(await nextTurn('Go\nand rest')).toEqual([null, null])
  await $.prompt.submit(typedOver('Carry on.')) // the running turn takes it in
  await w.clock.advance(61 * MIN)
  expect(await nextTurn('Carry on.')).toEqual(REFUSED)
  await $.turn.complete(turnDone('answer'))
  w.world.promptDrop = 'blocked'
  await $.prompt.submit(typedOver('Now, please.'))
  expect(await both()).toEqual(REFUSED)
  expect(await nextTurn('Now, please.')).toEqual(REFUSED)
  w.world.promptDrop = undefined

  // A peer's message after the user's word takes it back only once that word is old.
  await $.prompt.submit(prompt('composer'))
  await $.prompt.submit(prompt('peer'))
  expect(await both()).toEqual([null, null])
  await w.clock.advance(11 * MIN)
  expect(await both()).toEqual(REFUSED)
  await $.turn.complete(turnDone('answer'))

  // Each form a shell takes; the neighbours of these words run.
  const BACKSLASH = String.fromCharCode(92)
  for (const command of [
    'cd /x && python3 ~/.claude/skills/sessions/sessions.py role   release --to codex coordinator; echo ok',
    `& "C:${BACKSLASH}A b${BACKSLASH}sessions.py" "role" 'release' "coordinator" --to claude`,
    `python sessions.py role release --text "the tester's note; more" --dry-run coordinator`,
    `python sessions.py role release ${BACKSLASH}\n  coordinator --to codex`,
    'S=~/.claude/skills/sessions/sessions.py; python "$S" role release coordinator',
    'bash -lc "python sessions.py role release coordinator --to codex"',
    '(python sessions.py role release coordinator)',
    'python sessions.py role claim coordinator && python sessions.py role release coordinator --to codex',
  ]) expect([command, await shell(command, { tool: 'PowerShell' })]).toEqual([command, SEAT_WORD_DENY])
  for (const command of [
    'python sessions.py role claim coordinator', // the mod's own prompt asks for it, and no hook of the mod sees that one
    'python sessions.py role release tester --to ships --text "coordinator said so"',
    'python sessions.py role show coordinator; echo role release coordinator',
    'git commit -m "say sessions.py role release coordinator"',
  ]) expect([command, await shell(command)]).toEqual([command, null])
  expect(await byTool(['role', 'claim', 'coordinator'])).toBe(null)

  await $.prompt.submit(prompt('composer'))
  for (const verb of ['release', 'claim']) {
    for (const tool of ['Bash', 'PowerShell', 'Monitor'])
      expect(await shell(`python sessions.py role ${verb} coordinator`, { tool, agentId: 'a1' })).toBe(SEAT_AGENT_DENY)
    expect(await byTool(['role', verb, 'coordinator'], { agentId: 'a1' })).toBe(SEAT_AGENT_DENY)
  }
})
