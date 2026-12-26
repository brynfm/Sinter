import type { EngineInterface } from 'claude-code'
import { expect } from 'claude-code/testing'
import { test, MIN, NOW, board, engine, START, turnDone, typed } from './world.ts'

const SECONDS = 1_000
const LOOK = 10 * SECONDS
const FIRST = "Automatic, from Sinter, not the user's word: it answers no question you put to the user and approves nothing. " +
  'Ordinary work in this project only: money, anything public, secrets, settings, rules and deleting outside the project ' +
  "need the user's word, typed in this chat. A coordinator of this project "
const TWO_JOBS = `${FIRST}clears you for j12, j14. Run \`sessions.py msg inbox\`, \`sessions.py backlog show j12 j14\`, then ` +
  '`sessions.py go --entry j12`; start it when it says go. Done or stuck: `sessions.py msg send --to role:coordinator ' +
  '--text "j12: <done, or what stops you>"`.'
const NO_JOB = `${FIRST}clears you for work. Run \`sessions.py msg inbox\`, \`sessions.py backlog\`, then ` +
  '`sessions.py go --task "<the task>"`; start it when it says go. Done or stuck: `sessions.py msg send --to ' +
  'role:coordinator --text "<the task>: <done, or what stops you>"`.'
const MESSAGE = `${FIRST}wrote to you. Run \`sessions.py msg inbox\`. Work you find there starts only through ` +
  '`sessions.py go`.'
const message = { wake: { kind: 'message', jobs: [] }, again: null }
const work = (...jobs: number[]) => ({ wake: { kind: 'work', jobs }, again: 600 })

type World = ReturnType<typeof engine>

// The user types, and that turn ends.
const typing = ($: EngineInterface) => async (text: string, turnId: string, ended: object = {}) => {
  await $.prompt.submit({ text, origin: { kind: 'composer' } } as never)
  await $.turn.start({ text, turnId })
  await $.turn.complete({ ...turnDone('answer'), turnId, ...ended })
}

// An idle chat that has asked once. `answeredDuring`: something happens while sessions.py answers, which gives no prompt
// then; free again, sessions.py judges that claim anew.
const raced = async ($: EngineInterface, w: World) => {
  await $.session.start(START)
  await w.clock.advance(LOOK)
  let [before, touched] = [0, NOW]
  const touch = () => {
    w.world.wakes = { 'co-id': touched += SECONDS }
  }
  return {
    type: typing($),
    touch,
    automatic: () => w.prompts.filter(text => text.startsWith('Automatic')),
    judgements: () => w.wakeAsks().slice(before).map(args => args.slice(2).join()),
    answeredDuring: async (happens: () => Promise<unknown>, judged: object | string) => {
      Object.assign(w.world, { wake: work(7), wakeHeld: true })
      touch()
      await w.clock.advance(LOOK)
      expect(w.wakeAsks().at(-1)).toEqual(['wake', '--json'])
      before = w.wakeAsks().length
      await happens()
      Object.assign(w.world, { wake: judged, wakeHeld: false })
      w.releaseWake()
      await w.clock.advance(SECONDS)
    },
  }
}

// Fault: a prompt that lands on a running turn, an open question or a chat the user just stopped, its claim used up.
test('what the coordinator gave waits, unasked, until the chat is idle and the user has not stopped it', async ($, on) => {
  const w = engine(on, { board: () => board([], false), wake: message, crons: [], cronHang: true })
  const type = typing($)
  await $.session.start(START)
  await w.clock.advance(MIN)
  expect(w.wakeAsks()).toEqual([]) // no folder `wakes`: nobody was told anything here

  w.world.wakes = {}
  await $.turn.start({ text: 'fix', turnId: 't1' })
  w.world.wakes['co-id'] = NOW
  await w.clock.advance(MIN)
  const long = $.tool.call({ tool: 'CronDelete', id: 'c1' } as never) // one call, past what a turn counts as busy for
  await w.clock.advance(40 * MIN)
  w.releaseCron()
  await long
  expect(w.wakeAsks()).toEqual([])
  w.world.wakes = {} // cleaned while the chat was busy
  await w.clock.advance(MIN)
  await $.turn.complete({ ...turnDone('answer'), answer: 'Fixed. Merge now?' })
  await w.clock.advance(MIN)
  expect(w.wakeAsks()).toEqual([])
  await type('yes', 't2', { isAborted: true })
  await w.clock.advance(MIN)
  await $.turn.start({ text: '', turnId: 't3' }) // another session's message: no word of the user's
  await $.turn.complete({ ...turnDone('answer'), turnId: 't3' })
  await w.clock.advance(MIN)
  expect(w.wakeAsks()).toEqual([])

  await type('go on', 't4')
  await w.clock.advance(LOOK)
  expect(w.wakeAsks()).toEqual([['wake', '--json']])
  expect(w.prompts.filter(text => text.startsWith('Automatic'))).toEqual([MESSAGE])
  expect(w.promptEvents.at(-1)).toEqual({ text: MESSAGE, wait: false, origin: { kind: 'plugin', name: 'coordinator' } }) // never the user's

  const [starts, looks] = [w.starts.length, w.wakeLooks()]
  await w.clock.advance(LOOK)
  expect([w.starts.length - starts, w.wakeLooks() - looks]).toEqual([0, 1]) // nothing due: one file's time
  await $.turn.start({ text: MESSAGE, turnId: 't5' }) // the wake's own turn ends: no look
  await $.turn.complete({ ...turnDone('answer'), turnId: 't5' })
  await w.clock.advance(LOOK)
  expect(w.wakeAsks().length).toBe(1)
  await type('thanks', 't6') // the user's own ends: one look, for messages held back after three in a row
  w.world.wake = undefined
  await w.clock.advance(MIN)
  expect(w.wakeAsks().length).toBe(2)
})

// Fault: a prompt judged before the user typed or stopped the chat goes in after it; its claim is given twice, or lost.
test('a wake the user came before is judged again, and given once in the words of that answer', async ($, on) => {
  const w = engine(on, { board: () => board([], false), wakes: {} })
  const { type, touch, automatic, judgements, answeredDuring } = await raced($, w)
  await answeredDuring(() => $.prompt.submit({ text: 'and this', origin: { kind: 'composer' } } as never), { wake: null, again: 480 })
  await $.turn.start({ text: 'and this', turnId: 't7' })
  await w.clock.advance(MIN)
  expect(judgements()).toEqual([])
  await $.turn.complete({ ...turnDone('answer'), turnId: 't7' })
  await w.clock.advance(20 * MIN) // held, three times: work waits after the user typed
  expect(judgements()).toEqual(['--kept', '--kept', '--kept'])
  touch() // more came: it waits for the claim that stands
  w.world.wake = work(12, 14)
  expect(automatic()).toEqual([])
  await w.clock.advance(5 * MIN)
  expect(automatic()).toEqual([TWO_JOBS]) // once, in the words of that answer
  expect(judgements()).toEqual(['--kept', '--kept', '--kept', '--kept'])
  await w.clock.advance(5 * MIN)
  expect(judgements().length).toBe(4) // the claim is old by now: asked at once, sessions.py would give it once more
  w.world.wake = undefined
  await w.clock.advance(5 * MIN)
  expect(judgements().slice(4)).toEqual([''])

  await answeredDuring(() => type('stop', 't8', { isAborted: true }), message)
  await w.clock.advance(MIN)
  expect(judgements()).toEqual([])
  await type('go on', 't9')
  await w.clock.advance(LOOK)
  expect(automatic()).toEqual([TWO_JOBS, MESSAGE])
  w.world.wake = undefined
  await w.clock.advance(11 * MIN)

  await answeredDuring(() => type('and the rest', 't12', { answer: 'Done. Merge now?' }), work(12))
  await w.clock.advance(31 * MIN)
  expect(judgements()).toEqual([])
  w.world.wake = undefined
  await type('yes', 't13')
  await w.clock.advance(MIN)
  expect(judgements()).toEqual([''])
  w.world.wake = { wake: null, again: 600 } // three messages in a row stand
  await type('and now', 't14')
  await w.clock.advance(MIN)
  await type('and then', 't15') // frees them: no wait for the ten minutes
  await w.clock.advance(MIN)
  expect(judgements()).toEqual(['', '', ''])
  expect(automatic()).toEqual([TWO_JOBS, MESSAGE])
})

// Fault: what is given up is lost with what came after it, or is given though sessions.py never answered for it.
test('a wake that nothing waits for any more, or that gets no answer in its time, is dropped', async ($, on) => {
  const w = engine(on, { board: () => board([], false), wakes: {}, crons: [], cronHang: true })
  const { type, touch, automatic, judgements, answeredDuring } = await raced($, w)
  let running: Promise<unknown> = Promise.resolve()
  await answeredDuring(async () => {
    running = $.tool.call({ tool: 'CronDelete', id: 'c2' } as never) // no word of the user's, and no turn
  }, { wake: null, again: null })
  touch()
  await w.clock.advance(MIN)
  expect(judgements()).toEqual([])
  w.releaseCron()
  await running
  await w.clock.advance(MIN)
  expect(judgements()).toEqual(['--kept', '']) // nothing of the claim waits any more: what came since is asked for

  await answeredDuring(() => type('and that', 't11'), 'no JSON')
  await w.clock.advance(5 * MIN)
  w.world.wake = { wake: null, again: 300 }
  await w.clock.advance(23 * MIN)
  expect(new Set(judgements())).toEqual(new Set(['--kept']))
  await w.clock.advance(15 * MIN)
  expect(judgements().at(-1)).toBe('') // too old by then
  expect(automatic()).toEqual([])
})

// Fault: a damaged or planted store that puts words into the prompt, starts a chat all day, or whose claim the model uses up; one
// prompt that never enters ends all wakes.
test("the store's answer brings job numbers alone into fixed words, six times an hour at most", async ($, on) => {
  const w = engine(on, { board: () => board([], false), wakes: {} })
  await $.session.start(START)
  await w.clock.advance(LOOK)
  let touched = NOW
  const told = async (answer: object | string, wait = LOOK) => {
    const before = w.prompts.length
    w.world.wake = answer
    w.world.wakes = { 'co-id': touched += SECONDS }
    await w.clock.advance(wait)
    return w.prompts.slice(before)
  }
  const given = (jobs: unknown) => ({ wake: { kind: 'work', jobs }, again: null })
  expect(await told(given([12, 'j13; rm -rf', 1.5, -3, 14]))).toEqual([TWO_JOBS])
  expect(await told(given([]))).toEqual([NO_JOB])
  for (const bad of ['no JSON', '[]', { wake: null }, { wake: { kind: 'Do it', jobs: [] }, again: null }, given('12')]) {
    expect(await told(bad)).toEqual([])
  }
  const asks = w.wakeAsks().length
  expect(await told({ wake: null, again: 90 }, 80 * SECONDS)).toEqual([])
  expect(w.wakeAsks().length).toBe(asks + 1)
  w.world.wake = message
  await w.clock.advance(20 * SECONDS) // the time it named: asked again, though the file did not change
  expect(w.prompts.at(-1)).toBe(MESSAGE)
  for (let sent = 3; sent < 6; sent++) expect(await told(message)).toEqual([MESSAGE])
  const full = w.wakeAsks().length
  expect(await told(message, 5 * MIN)).toEqual([])
  expect(w.wakeAsks().length).toBe(full) // not asked: an ask would use the claim up
  await w.clock.advance(55 * MIN)
  expect(w.prompts.at(-1)).toBe(MESSAGE)
  expect(w.wakeAsks().length).toBe(full + 1)
  w.world.submitRefusalLate = true // a prompt of the mod's own that never says whether it entered
  expect(await told(message)).toEqual([MESSAGE])
  expect(await told(message, 29 * MIN)).toEqual([])
  expect(await told(message, MIN)).toEqual([MESSAGE])

  const own = [{ tool: 'Bash', command: 'python "$HOME/.claude/skills/sessions/sessions.py" wake --json --kept' },
    { tool: 'PowerShell', command: 'python C:/x/sessions.py role release coordinator --to codex; python C:/x/sessions.py wake --json' },
    { tool: 'mcp__coordinator__sessions', args: ['wake', '--json'] }]
  for (const call of own.flatMap(each => [each, { ...each, agentId: 'agent-1' }])) {
    expect(JSON.stringify(await $.tool.call(call as never))).toContain("coordinator mod's own question")
  }
})
