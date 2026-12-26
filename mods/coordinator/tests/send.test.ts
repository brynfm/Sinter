import { expect, test } from 'claude-code/testing'
import { FILED_TEXT_MAX, coldRefusal, filedNumber, jobLine, parseReach, standbyRefusal, type Reach } from '../hooks/send.ts'

const reach = (over: Partial<Reach> = {}): Reach => ({
  allow: false, id: '73239255-5541-4fe5-a139-c1bcc509206e', name: 'ships', cold: true, idleMinutes: 120, context: 150_000, why: 'cold', handBack: false, ...over,
})
const job = (id: number) => ({ kind: 'job' as const, id })
const printed = (value: object) => `${JSON.stringify(value)}\n`

test('reach --json is read whole: a verdict to file, or one to deliver', () => {
  expect(parseReach(0, printed(reach()))).toEqual(reach())
  expect(parseReach(0, printed(reach({ allow: true, why: 'warm', cold: false })))?.allow).toBe(true)
  expect(parseReach(0, printed({ allow: true, id: null, name: null, cold: false, idleMinutes: null, context: null, why: 'not a running session' }))?.id).toBeNull()
})

test("a retired name's no names its merge target, closed or running: a verdict to file, never null (j219 R23)", () => {
  const closed = { allow: false, id: 'fe81d7a0-f69f-4560-9c4a-c374ba821894', name: 'guns', cold: false, idleMinutes: null, context: null, why: 'merged into guns', handBack: false }
  expect(parseReach(0, printed({ ...closed, sendTo: null }))).toEqual(closed)
  const running = { ...closed, cold: true, idleMinutes: 120, context: 150_000 }
  expect(parseReach(0, printed({ ...running, sendTo: 'acme-64' }))).toEqual(running)
})

test('handBack says the message answers work the receiver gave the sender; an older answer without it says no (review M5)', () => {
  expect(parseReach(0, printed(reach({ handBack: true })))?.handBack).toBe(true)
  expect(parseReach(0, printed(reach({ handBack: false })))?.handBack).toBe(false)
  const { handBack: _gone, ...older } = reach()
  expect(parseReach(0, printed(older))).toEqual(reach({ handBack: false }))
})

test('labelled work for a chat on standby is refused with the line that names the holder; the rest goes on', () => {
  const line = 'guns does not hold rivers: ships (Claude) does. Name that chat.'
  const waiting = parseReach(0, printed(reach({ standby: line })))!
  for (const job of ['Work: the sights', 'note: for later', 'Into j12: more'])
    expect(standbyRefusal(waiting, job)).toStartWith(`Not sent, not filed: ${line}`)
  for (const job of ['Which colour?', 'Work: Question from ships: which colour?']) expect(standbyRefusal(waiting, job)).toBeNull()
  expect(standbyRefusal({ ...waiting, handBack: true }, 'Work: the sights')).toBeNull()
  expect(standbyRefusal(parseReach(0, printed(reach()))!, 'Work: the sights')).toBeNull() // an older script
})

test('anything else is no verdict: an exit code, a refusal, garbage, a field of the wrong kind, a denial with no one to file for', () => {
  expect(parseReach(2, printed(reach()))).toBeNull()
  expect(parseReach(0, printed({ error: 'This must run inside a Claude Code session' }))).toBeNull()
  expect(parseReach(0, 'Traceback (most recent call last):')).toBeNull()
  expect(parseReach(0, '')).toBeNull()
  expect(parseReach(0, '[]')).toBeNull()
  expect(parseReach(0, 'null')).toBeNull()
  for (const bad of [{ allow: 'no' }, { id: 7 }, { name: 7 }, { cold: 'yes' }, { idleMinutes: '5' }, { context: '9' }, { why: 3 }, { handBack: 'yes' }])
    expect(parseReach(0, printed({ ...reach(), ...bad }))).toBeNull()
  expect(parseReach(0, printed({ ...reach(), id: null }))).toBeNull() // allow false, no id
  const { why: _gone, ...noWhy } = reach()
  expect(parseReach(0, printed(noWhy))).toBeNull()
})

test("the job is the message's first line, whitespace as one space, cut to the 200 a job line takes", () => {
  expect(jobLine('Sights: box reflex first.\nThe rest.')).toBe('Sights: box reflex first.')
  expect(jobLine('\n\n  Question   from\tguns:  which map?  \r\nmore')).toBe('Question from guns: which map?')
  expect(jobLine('x'.repeat(200))).toBe('x'.repeat(200))
  const cut = jobLine('y'.repeat(201))!
  expect(cut.length).toBe(200)
  expect(cut.endsWith('...')).toBe(true)
  expect(jobLine('')).toBeNull()
  expect(jobLine(' \n\t\n ')).toBeNull()
})

test("a hand-back is filed as a follow-up: the job reads 'follow up: ' and the first line, cut to the same 200 (review M5)", () => {
  expect(jobLine('Sights: box reflex first.\nThe rest.', true)).toBe('follow up: Sights: box reflex first.')
  expect(jobLine('Sights: box reflex first.\nThe rest.', false)).toBe('Sights: box reflex first.')
  const cut = jobLine('y'.repeat(300), true)!
  expect(cut.length).toBe(200)
  expect(cut.startsWith('follow up: yyy')).toBe(true)
  expect(cut.endsWith('...')).toBe(true)
  expect(jobLine('x'.repeat(189), true)).toBe(`follow up: ${'x'.repeat(189)}`)
  expect(jobLine('', true)).toBeNull()
  expect(jobLine(' \n ', true)).toBeNull()
})

test('a cut never splits a character in two', () => {
  const cut = jobLine('😀'.repeat(250))!
  expect([...cut].length).toBe(200)
  expect(cut.endsWith('...')).toBe(true)
  expect(cut).not.toMatch(/[\ud800-\udbff](?![\udc00-\udfff])/)
})

test("filing is read from the queue command's own words: the job it made", () => {
  expect(filedNumber(0, 'Queued for ships as j17: Sights: box reflex. It is in its backlog, from you; nothing was sent to wake it.\n')).toEqual(job(17))
  expect(filedNumber(0, 'Queued for ships as j17: Sights.\nj17 is in p3 Guns, phase build.\n')).toEqual(job(17))
  expect(filedNumber(0, 'Filed for ships as note n7 on j17: Context.\n')).toEqual({ kind: 'note', id: 7 })
  expect(filedNumber(2, 'Filed for ships as note n7: Context.\n')).toBeNull()
  expect(filedNumber(2, 'Not filed: no label. Resend starting with Work:, Note: or Into j<N>: (or pass --work, --note, --into j<N>).\r\n')).toEqual({ kind: 'refused', id: null })
  expect(filedNumber(2, 'The sessions database is busy')).toBeNull()
  expect(filedNumber(2, 'Queued for ships as j17: Sights.\n')).toBeNull()
  expect(filedNumber(0, 'This project has no coordinator: queue records work in a project that has one.')).toBeNull()
  expect(filedNumber(0, '')).toBeNull()
})

test('the refusal tells the sender what happened, the handle, and how to wait for the result', () => {
  expect(coldRefusal(reach(), job(17))).toBe(
    'ships is cold (idle 120 min, 150k context): not sent; filed as j17 in its queue. Need the result? sessions.py wait ' +
      '--on 73239255 --job "<the job, one line>" --then "<what you will do with the answer>"; the coordinator decides when to wake it.',
  )
})

test('a message longer than a queued job keeps is said to be cut, never silently', () => {
  expect(coldRefusal(reach(), job(17), 8000)).not.toContain('Only its first')
  expect(coldRefusal(reach(), job(17), 8001).endsWith(' Only its first 8000 characters were filed: file the rest with sessions.py queue.')).toBe(true)
  expect(FILED_TEXT_MAX).toBe(8000)
})

test('a refusal says only what it knows: no idle time, no prompt size, no name', () => {
  expect(coldRefusal(reach({ idleMinutes: null, context: null }), job(3)).startsWith('ships is cold: not sent; filed as j3')).toBe(true)
  expect(coldRefusal(reach({ context: null }), job(3)).startsWith('ships is cold (idle 120 min): not sent;')).toBe(true)
  expect(coldRefusal(reach({ name: null }), job(3)).startsWith('that session is cold (idle 120 min, 150k context):')).toBe(true)
  expect(coldRefusal(reach({ context: 149_600 }), job(3))).toContain('150k context')
})

test("a retired name's refusal says it merged into its target, never that the target is cold (j219 P8)", () => {
  const merged = reach({ name: 'guns', why: 'merged into guns', cold: false, idleMinutes: null, context: null })
  expect(coldRefusal(merged, job(17))).toBe(
    'that session is merged into guns: not sent; filed as j17 in its queue. Need the result? sessions.py wait ' +
      '--on 73239255 --job "<the job, one line>" --then "<what you will do with the answer>"; the coordinator decides when to wake it.',
  )
  expect(coldRefusal({ ...merged, cold: true, idleMinutes: 120 }, job(17))).not.toContain('cold')
})
