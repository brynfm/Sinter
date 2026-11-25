import { expect, test } from 'claude-code/testing'

import {
  AGENT_STOPS_KEPT, AGENT_STOPS_MAX, agentFailedText, agentMeta, agentStopped, agentStepped, DESK_META_WAIT_MS, DESK_RECORDS_KEPT, deskEnded, deskListed, deskMetaDue, deskMetaRead, deskRows,
  deskSpawned, deskStarted, deskStepped, deskTotal, type Desk, type Running, withJobLine,
} from '../hooks/agents.ts'

const MIN = 60_000
// One model step's usage: input, cache read, cache write, output.
const usage = (input: number, read: number, write: number, output: number) =>
  ({ input_tokens: input, cache_read_input_tokens: read, cache_creation_input_tokens: write, output_tokens: output })

test('a spawn, two steps and a resume: context is the last step, cost every step, the first description', () => {
  const desk: Desk = new Map()
  deskSpawned(desk, 'a1', 'Build T2')
  deskStarted(desk, 'a1', 1_000)
  expect(deskStepped(desk, 'a1', usage(100, 10_000, 2_000, 400), 2_000)).toBe(100 + 1_000 + 2_500 + 2_000)
  deskStepped(desk, 'a1', usage(10, 20_000, 1_000, 200), 3_000)
  deskSpawned(desk, 'a1', 'resume: fix it') // a resume keeps the first
  deskStarted(desk, 'a1', 9_000)
  expect(desk.get('a1')).toEqual({ description: 'Build T2', runStartedMs: 9_000, context: 10 + 20_000 + 1_000 + 200,
    cost: 5_600 + 10 + 2_000 + 1_250 + 1_000, listTried: false })
})

test('an empty spawn description takes the next one given; a step before any start starts the run there', () => {
  const desk: Desk = new Map()
  deskStepped(desk, 'a2', usage(1, 0, 0, 0), 7_000) // after a reload: the first step this load saw
  deskStepped(desk, 'a2', usage(1, 0, 0, 0), 8_000)
  deskSpawned(desk, 'a2', '')
  deskSpawned(desk, 'a2', 'Review T1')
  expect(desk.get('a2')).toEqual({ description: 'Review T1', runStartedMs: 7_000, context: 1, cost: 2, listTried: false })
})

test('a step from an agent this load never saw start makes it running; a tool call alone does not', () => {
  const running: Running = new Map()
  agentStepped(running, 'b1', 5_000)
  agentStepped(running, 'b1', 6_000)
  expect([...running]).toEqual([['b1', 6_000]])
})

test('the agent list is asked once per agent: a miss is kept, a later spawn description still wins', () => {
  const desk: Desk = new Map()
  deskListed(desk, 'c1', '')
  expect(desk.get('c1')?.listTried).toBe(true)
  deskSpawned(desk, 'c1', 'Resumed task')
  deskListed(desk, 'c1', 'Listed later')
  expect(desk.get('c1')?.description).toBe('Resumed task')
})

test('records: an ended agent moves to the back; past the cap the oldest ended go, a running one never', () => {
  const desk: Desk = new Map()
  const running: Running = new Map([['run0', 0]])
  deskStarted(desk, 'run0', 0)
  for (let n = 0; n < DESK_RECORDS_KEPT + 5; n++) {
    deskStarted(desk, `x${n}`, n)
    deskEnded(desk, running, `x${n}`)
  }
  deskEnded(desk, running, 'x50') // a resumed agent's second end: its record kept, now the newest
  deskEnded(desk, running, 'x0') // pruned already: no record made
  expect(desk.size).toBe(DESK_RECORDS_KEPT)
  expect(desk.has('run0')).toBe(true)
  expect([desk.has('x0'), desk.has('x5'), desk.has('x6')]).toEqual([false, false, true])
  expect([...desk.keys()].at(-1)).toBe('x50')
})

test('agent meta: model and effort when strings; any other field, shape or text gives nothing', () => {
  expect(agentMeta('{"agentType":"lean-worker","model":"opus","effort":"xhigh"}')).toEqual({ model: 'opus', effort: 'xhigh' })
  expect(agentMeta('{"model":"opus"}')).toEqual({ model: 'opus' })
  expect(agentMeta('{"effort":"high","model":7}')).toEqual({ effort: 'high' })
  expect(agentMeta('{"model":" ","effort":null}')).toEqual({})
  for (const text of ['', 'not json', '[]', 'null', '3']) expect(agentMeta(text)).toEqual({})
})

test('the meta file: on a row once read; asked until found or the wait is over', () => {
  const desk: Desk = new Map()
  const running: Running = new Map([['a1', 0]])
  deskStarted(desk, 'a1', 0)
  expect(deskMetaDue(desk, 'a1', 0)).toBe(true)
  deskMetaRead(desk, 'a1', null, 0) // not there yet
  expect(deskMetaDue(desk, 'a1', DESK_META_WAIT_MS)).toBe(true)
  expect(deskMetaDue(desk, 'a1', DESK_META_WAIT_MS + 1)).toBe(false)
  deskMetaRead(desk, 'a1', { model: 'opus', effort: 'xhigh' }, 5)
  expect(deskMetaDue(desk, 'a1', 6)).toBe(false)
  expect(deskRows(running, desk, 0)[0]).toMatchObject({ model: 'opus', effort: 'xhigh' })
  expect(deskRows(new Map([['none', 0]]), desk, 0)[0].model).toBeUndefined()
})

test('rows: running agents only, oldest run first, elapsed from the run start', () => {
  const desk: Desk = new Map()
  const running: Running = new Map([['late', 50 * MIN], ['early', 40 * MIN]])
  deskStarted(desk, 'late', 30 * MIN)
  deskStarted(desk, 'early', 10 * MIN)
  deskStarted(desk, 'ended', 0)
  deskStepped(desk, 'early', usage(142_000, 0, 0, 0), 45 * MIN)
  expect(deskRows(running, desk, 60 * MIN)).toEqual([
    { id: 'early', description: '', elapsedMs: 50 * MIN, context: 142_000, cost: 142_000 },
    { id: 'late', description: '', elapsedMs: 30 * MIN, context: null, cost: 0 },
  ])
})

test('the conversation total: an id counted once, the last 500 kept, cost added', () => {
  expect(deskTotal(undefined, ['a1'], 10)).toEqual({ ids: ['a1'], cost: 10 })
  expect(deskTotal({ ids: ['a1', 'a2'], cost: 10 }, ['a1'], 5)).toEqual({ ids: ['a2', 'a1'], cost: 15 })
  const many = Array.from({ length: 500 }, (_, n) => `x${n}`)
  const kept = deskTotal({ ids: many, cost: 0 }, ['new'], 0)
  expect(kept.ids.length).toBe(500)
  expect([kept.ids[0], kept.ids.at(-1)]).toEqual(['x1', 'new'])
})

test('a brief gets the job as its first line, unless a line is a Job line (the token reader reads it too)', () => {
  expect(withJobLine('Build T2', 7)).toBe('Job: j7\nBuild T2')
  expect(withJobLine('Build T2', null)).toBe('Build T2')
  expect(withJobLine('Read this.\nJob: j3\nBuild.', 7)).toBe('Read this.\nJob: j3\nBuild.')
  expect(withJobLine('Job:j3', 7)).toBe('Job:j3')
  expect(withJobLine('See Job: j3', 7)).toBe('Job: j7\nSee Job: j3')
  for (const line of [' Job: j3', 'Job: J3', 'Job: 3', 'job:j3']) expect(withJobLine(line, 7)).toBe(line)
  expect(withJobLine('Job: none', 7)).toBe('Job: j7\nJob: none')
})

test('j129: the failed-agent text names the agent, its description when it has one', () => {
  expect(agentFailedText('a1', 'Build T2', '14:05')).toBe(
    'Your agent "Build T2" (a1) stopped on an API error at 14:05. If you were waiting on it, resume it now (SendMessage to a1; after a usage limit, wait for the reset), or carry on another way. (coordinator mod)')
  expect(agentFailedText('a1', '', '14:05')).toBe(
    'Your agent (a1) stopped on an API error at 14:05. If you were waiting on it, resume it now (SendMessage to a1; after a usage limit, wait for the reset), or carry on another way. (coordinator mod)')
})

test('j173: an agent stopped on an API error AGENT_STOPS_MAX times is reported stuck, never resumed again', () => {
  expect(AGENT_STOPS_MAX).toBe(3)
  expect(agentFailedText('a1', 'Build T2', '14:05', 2)).toBe(agentFailedText('a1', 'Build T2', '14:05'))
  expect(agentFailedText('a1', 'Build T2', '14:05', 3)).toBe(
    'Your agent "Build T2" (a1) stopped on an API error at 14:05, its 3rd stop. Do not resume it again: report it stuck ' +
    "(your status line's stuck, or tell the user), then carry on another way. (coordinator mod)")
  expect(agentFailedText('a1', '', '14:05', 4)).toContain('(a1) stopped on an API error at 14:05, its 4th stop. Do not resume it again')
})

test('j173: stops are counted per agent id, the oldest dropped past AGENT_STOPS_KEPT', () => {
  const stops = new Map<string, number>()
  expect(agentStopped(stops, 'a1')).toBe(1)
  expect(agentStopped(stops, 'a2')).toBe(1)
  expect(agentStopped(stops, 'a1')).toBe(2)
  for (let i = 0; i < AGENT_STOPS_KEPT; i++) agentStopped(stops, `x${i}`)
  expect(stops.size).toBe(AGENT_STOPS_KEPT)
  expect(stops.has('a2')).toBe(false)
  expect(agentStopped(stops, 'a1')).toBe(1) // dropped too: a fresh count, never a wrong "stuck"
})

test('j173 review M3: an agent that ends without an error starts its count again (usage-limit stops do not add up)', () => {
  const stops = new Map<string, number>()
  agentStopped(stops, 'a1')
  agentStopped(stops, 'a1')
  expect(agentStopped(stops, 'a1', false)).toBe(0)
  expect(stops.has('a1')).toBe(false)
  expect(agentStopped(stops, 'a1')).toBe(1)
})
