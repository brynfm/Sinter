import { expect } from 'claude-code/testing'
import { test, MIN, PROJECT, DATA, SESSIONS_PY, session, board, stalled, SHIPS, COLD, engine, START, AS_CO_TOOL } from './world.ts'

// -- the mod's own Carry on to a stalled session (j100, Robin 2026-10-15) --------------------------------------------

// j55: it names the grant (stalled(): tasks 't', granted 19:00Z).
const CARRY_ON =
  `Carry on from coordinator (co-id): it cleared t at ${new Date(Date.parse('2026-10-13T19:00:00Z')).toTimeString().slice(0, 5)}. ` +
  'If your task stopped part way (a usage limit or an error), carry on from your ' +
  'status line. If you wait on an agent of yours, reply "Waiting on an agent" and keep waiting. If you need the user, send Stuck.'

test('a stalled session gets Carry on from the mod, written in its log, and the coordinator is not woken', async ($, on) => {
  const w = engine(on, { board: stalled })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.sends.map(s => s.text)).toEqual([CARRY_ON])
  expect(JSON.stringify(w.sends[0].to)).toContain('guns-0000')
  expect(w.prompts).toEqual([])
  expect(w.writes.get(DATA)).toContain('sent guns Carry on')
})

test('one the engine does not deliver wakes the coordinator on the next tick, saying so', async ($, on) => {
  const w = engine(on, { board: stalled, sendRefused: 'its permission mode differs' })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.sends.length).toBe(1)
  expect(w.prompts).toEqual([])
  await w.clock.advance(2 * MIN)
  expect(w.prompts).toEqual([
    "Heartbeat (coordinator mod): guns idle 12 min with 2 cleared; the mod's Carry on did not reach it. Act per coordinator.md §7.",
  ])
  expect(w.writes.get(DATA)).toContain('its permission mode differs')
})

// -- warm and cold: a session waiting on a cold one wakes the coordinator; the mod sends the cold one nothing (D4) ------

const waitsOnCold = () =>
  board([
    session('guns', { waitsOn: { name: 'ships', job: 'the sights', since: '2026-10-13T19:45:00Z', id: 'ships-0000', cold: true } }),
    session('ships', { cold: true, idleMinutes: 120, queued: [{ id: 7, job: 'Sights', queued: '2026-10-13T19:00:00Z', sender: { id: 'guns-0000', name: 'guns' } }] }),
  ])
const WAITS = 'guns waits on ships (cold, idle 120 min), ships holds j7: wake ships with a grant, give guns other work, or let guns wait'

test('a session waiting on a cold one wakes the coordinator, once, and the mod sends the cold one nothing', async ($, on) => {
  const w = engine(on, { board: waitsOnCold })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(w.prompts).toEqual([`Heartbeat (coordinator mod): ${WAITS}. Act per coordinator.md §7.`])
  expect(w.writes.get(DATA)).toContain('guns waits on ships')
  await w.clock.advance(10 * MIN)
  expect(w.prompts.length).toBe(1) // once per wait
  expect(w.sends).toEqual([])
})

// -- warm and cold: a model's message to a cold session is filed in its queue, not sent (D5, spec 2026-10-17) --------

const TO_SHIPS = 'acme-65'
const WHOLE = 'Fit the guns\nThe whole message, as long as it needs to be.'
const toShips = (over: object = {}) => ({ to: TO_SHIPS, text: WHOLE, origin: { kind: 'model' as const }, ...over }) as never
const REFUSAL =
  'ships is cold (idle 120 min, 150k context): not sent; filed as j17 in its queue. Need the result? sessions.py wait ' +
  '--on 73239255 --job "<the job, one line>" --then "<what you will do with the answer>"; the coordinator decides when to wake it.'

test('a model\'s message to a cold session is filed in its queue with the whole message on standard input, and the send is refused', async ($, on) => {
  const w = engine(on, { reach: COLD })
  expect(await $.session.send(toShips())).toEqual({ isDelivered: false, reason: REFUSAL })
  expect(w.sends).toEqual([])
  expect(w.reaches()).toEqual([{ argv: ['python', SESSIONS_PY, 'reach', `--to=${TO_SHIPS}`, '--json'], env: AS_CO_TOOL, cwd: PROJECT }])
  expect(w.queues()).toEqual([
    { argv: ['python', SESSIONS_PY, 'queue', SHIPS, '--job=Fit the guns', '--text-file', '-'], env: AS_CO_TOOL, cwd: PROJECT, stdin: WHOLE },
  ])
})

test('a missing label suppresses the cold send and tells the model how to resend', async ($, on) => {
  const queueOut = 'Not filed: no label. Resend starting with Work:, Note: or Into j<N>: (or pass --work, --note, --into j<N>).\n'
  const w = engine(on, { reach: COLD, queueExit: 2, queueOut })
  expect(await $.session.send(toShips())).toEqual({
    isDelivered: false, reason: 'Not sent, not filed: no label. Resend starting with Work:, Note: or Into j<N>:',
  })
  expect(w.sends).toEqual([])
  expect(w.queues().length).toBe(1)
})

test('only the exact no-label refusal on stderr with exit 2 suppresses the cold send', async ($, on) => {
  const line = 'Not filed: no label. Resend starting with Work:, Note: or Into j<N>: (or pass --work, --note, --into j<N>).'
  const w = engine(on, { reach: COLD, queueExit: 2, queueOut: 'prior output', queueErr: `warning\r\n${line}\r\n` })
  expect(await $.session.send(toShips())).toEqual({
    isDelivered: false, reason: 'Not sent, not filed: no label. Resend starting with Work:, Note: or Into j<N>:',
  })
  expect(w.sends.length).toBe(0)
  w.world.queueErr = 'quoted: ' + line
  await $.session.send(toShips())
  w.world.queueExit = 1
  w.world.queueErr = line
  await $.session.send(toShips())
  expect(w.sends.length).toBe(2)
})

test('a cold note stays filed once, with the warning and relabel command', async ($, on) => {
  const warning = 'Filed as note n7; it names j17: if it belongs there, sessions.py relabel n7 --into j17.'
  const w = engine(on, { reach: COLD, queueOut: `Filed for ships as note n7: for j17.\n${warning}\n` })
  expect(await $.session.send(toShips({ text: 'Note: for j17' }))).toEqual({ isDelivered: false,
    reason: `not sent; filed for ships as note n7, not a job. If it is work: sessions.py relabel n7 --work.\n${warning}` })
  expect(w.sends).toEqual([])
  expect(w.queues()[0].stdin).toBe('Note: for j17')
})

test('a first line or an address that begins with a dash is not an option: the values go as --job=<line> and --to=<address> (review M2)', async ($, on) => {
  const w = engine(on, { reach: COLD })
  expect(await $.session.send(toShips({ text: '---\nThe whole message.' }))).toEqual({ isDelivered: false, reason: REFUSAL })
  expect(w.queues().map(r => r.argv)).toEqual([['python', SESSIONS_PY, 'queue', SHIPS, '--job=---', '--text-file', '-']])
  expect(w.queues()[0].stdin).toBe('---\nThe whole message.')
  expect(await $.session.send(toShips({ to: '-ships', text: '-v2 fix\nmore' }))).toEqual({ isDelivered: false, reason: REFUSAL })
  expect(w.reaches()[1].argv).toEqual(['python', SESSIONS_PY, 'reach', '--to=-ships', '--json'])
  expect(w.queues()[1].argv).toContain('--job=-v2 fix')
})

test('a hand-back to a cold session is filed as a follow-up, not a new request; the text is filed as written (review M5)', async ($, on) => {
  const w = engine(on, { reach: { ...COLD, handBack: true } })
  expect(await $.session.send(toShips())).toEqual({ isDelivered: false, reason: REFUSAL })
  expect(w.queues().map(r => r.argv)).toEqual([['python', SESSIONS_PY, 'queue', SHIPS, '--job=follow up: Fit the guns', '--text-file', '-']])
  expect(w.queues()[0].stdin).toBe(WHOLE)
})

// j219 R23: `reach` to a merged session's retired name says no and names the target, in a normal no's shape; the hook
// files the message in the target's queue. Its refusal says the merge, never cold (P8).
const GUNS_MERGED = 'fe81d7a0-f69f-4560-9c4a-c374ba821894'
const RETIRED = {
  allow: false, id: GUNS_MERGED, name: 'guns', cold: true, idleMinutes: 120, context: 150_000, why: 'merged into guns', handBack: false,
  sendTo: 'acme-64',
}

test("a message to a retired name is filed in its merge target's queue, and the send is refused (j219 R23)", async ($, on) => {
  const w = engine(on, { reach: RETIRED })
  const result = (await $.session.send(toShips({ to: 'sound' }))) as { isDelivered: boolean; reason: string }
  expect(result.isDelivered).toBe(false)
  expect(result.reason.startsWith('that session is merged into guns: not sent; filed as j17 in its queue')).toBe(true)
  expect(result.reason).toContain('--on fe81d7a0 ')
  expect(w.sends).toEqual([])
  expect(w.reaches().map(r => r.argv)).toEqual([['python', SESSIONS_PY, 'reach', '--to=sound', '--json']])
  expect(w.queues().map(r => r.argv)).toEqual([['python', SESSIONS_PY, 'queue', GUNS_MERGED, '--job=Fit the guns', '--text-file', '-']])
})

test('a message longer than the queue keeps is filed, and the refusal says only its start was', async ($, on) => {
  const w = engine(on, { reach: COLD })
  const result = (await $.session.send(toShips({ text: 'x'.repeat(9_000) }))) as { isDelivered: boolean; reason: string }
  expect(result.isDelivered).toBe(false)
  expect(result.reason.endsWith(' Only its first 8000 characters were filed: file the rest with sessions.py queue.')).toBe(true)
  expect(w.queues()[0].stdin?.length).toBe(9_000) // the whole text goes to the queue command, which keeps the start
})

test('a message the script lets through goes on, and nothing is filed: to a session nobody runs, or one it names', async ($, on) => {
  const w = engine(on, {})
  expect(await $.session.send(toShips())).toEqual({ isDelivered: true })
  expect(w.sends.map(s => s.text)).toEqual([WHOLE])
  expect(w.reaches().length).toBe(1)
  expect(w.queues()).toEqual([])
  w.world.reach = { ...COLD, allow: true, cold: false, why: 'warm' } // it names the receiver, and lets the message through
  expect(await $.session.send(toShips())).toEqual({ isDelivered: true })
  expect(w.sends.length).toBe(2)
  expect(w.queues()).toEqual([])
})

test("a plugin's message passes with nothing asked: the mod's own Carry on is no model's send", async ($, on) => {
  const w = engine(on, { reach: COLD })
  expect(await $.session.send(toShips({ origin: { kind: 'plugin', name: 'other' } }))).toEqual({ isDelivered: true })
  expect(w.sends.length).toBe(1)
  expect(w.reaches()).toEqual([])
})

test('in a project not set up for /sessions nothing is asked and the message goes', async ($, on) => {
  const w = engine(on, { setUp: false, reach: COLD })
  expect(await $.session.send(toShips())).toEqual({ isDelivered: true })
  expect(w.runs).toEqual([])
})

test("a subagent's message is judged as the session's own: filed as the session", async ($, on) => {
  const w = engine(on, { reach: COLD })
  expect(await $.session.send(toShips({ agentId: 'a1' }))).toEqual({ isDelivered: false, reason: REFUSAL })
  expect(w.queues().map(r => r.env)).toEqual([AS_CO_TOOL])
})

test('with no process id for this session nothing is asked: the coordinator could not be told from a peer, so the message goes', async ($, on) => {
  const w = engine(on, { reach: COLD, noPid: true })
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(await $.session.send(toShips())).toEqual({ isDelivered: true })
  expect(w.reaches()).toEqual([])
  await w.clock.advance(2 * MIN)
  expect(w.writes.get(DATA)).toContain('send not checked: no process id')
})

test('a message with no words cannot be filed and goes', async ($, on) => {
  const w = engine(on, { reach: COLD })
  expect(await $.session.send(toShips({ text: ' \n\t ' }))).toEqual({ isDelivered: true })
  expect(w.queues()).toEqual([])
})

test('every failure delivers the message: no answer, a refusal, garbage, a denial naming no one; a filing that did not take', async ($, on) => {
  const w = engine(on, {})
  await $.session.start(START)
  await w.clock.advance(10_000)
  const goes = async () => {
    const before = w.sends.length
    expect(await $.session.send(toShips())).toEqual({ isDelivered: true })
    expect(w.sends.length).toBe(before + 1)
  }
  const failures: object[] = [
    { reachFails: true },
    { reachExit: 2, reach: { error: 'This must run inside a Claude Code session' } },
    { reach: 'Traceback (most recent call last):' },
    { reach: { ...COLD, id: null } },
    { reach: COLD, queueFails: true },
    { reach: COLD, queueExit: 2, queueOut: 'The sessions database is busy' },
    { reach: COLD, queueOut: 'Nothing was queued.' },
  ]
  for (const failure of failures) {
    Object.assign(w.world, { reach: undefined, reachExit: undefined, reachFails: undefined, queueFails: undefined, queueExit: undefined, queueOut: undefined }, failure)
    await goes()
  }
  await w.clock.advance(2 * MIN)
  const log = w.writes.get(DATA) ?? ''
  expect(log).toContain('send not checked (exit -1)') // no answer
  expect(log).toContain('send not checked (exit 2)') // a refusal
  expect(log).toContain('send not filed (exit -1)')
  expect(log).toContain('send not filed (exit 2)')
})

test('a message to a session that is cold is noted in the log once filed', async ($, on) => {
  const w = engine(on, { reach: COLD })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await $.session.send(toShips())
  await w.clock.advance(2 * MIN)
  expect(w.writes.get(DATA)).toContain('filed a message for ships as j17: it is cold')
})
