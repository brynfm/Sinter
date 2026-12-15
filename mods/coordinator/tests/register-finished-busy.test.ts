import { expect } from 'claude-code/testing'
import { test, MIN, session, board, engine, START, turnDone, finishing, COMMIT, committed, FINISHED_NOTICE,
  commitTurn } from './world.ts'

test('a long turn still calling tools is not idle, past the busy expiry too', async ($, on) => {
  const w = engine(on, { board: finishing() })
  await $.session.start(START)
  w.world.toolText = committed('abc1234')
  await $.turn.start({ text: 'fix', turnId: 't1' })
  await $.tool.call(COMMIT)
  w.world.toolText = 'ok'
  for (let i = 0; i < 7; i++) {
    await w.clock.advance(10 * MIN)
    await $.tool.call({ tool: 'Bash', command: 'pytest -q' })
  }
  expect(w.prompts).toEqual([])
  await $.turn.complete(turnDone('answer'))
  await w.clock.advance(20 * MIN)
  expect(w.prompts).toEqual([])
  await w.clock.advance(20 * MIN)
  expect(w.prompts).toEqual([FINISHED_NOTICE])
})

test("no notice while the session waits on the user's answer; armed again once the person speaks", async ($, on) => {
  const w = engine(on, { board: finishing() })
  await $.session.start(START)
  w.world.toolText = committed('abc1234')
  await $.turn.start({ text: 'fix', turnId: 't1' })
  await $.tool.call(COMMIT)
  await $.turn.complete({ ...turnDone('answer'), answer: 'Fixed. Merge now?' })
  await w.clock.advance(45 * MIN)
  expect(w.prompts.filter(text => text === FINISHED_NOTICE)).toEqual([])
  await $.prompt.submit({ text: 'not yet', origin: { kind: 'composer' } } as never)
  await $.turn.start({ text: 'not yet', turnId: 't2' })
  await $.turn.complete({ ...turnDone('answer'), turnId: 't2' })
  await w.clock.advance(45 * MIN)
  expect(w.prompts.filter(text => text === FINISHED_NOTICE)).toEqual([FINISHED_NOTICE])
})

test('a dropped notice is tried again; its hash is marked told only once it entered', async ($, on) => {
  const w = engine(on, { board: finishing(), promptDrop: 'the session is closing' })
  await $.session.start(START)
  await commitTurn($, w, 'abc1234', 't1')
  await w.clock.advance(35 * MIN) // one check past the wait: at 30 min
  expect(w.prompts).toEqual([FINISHED_NOTICE])
  expect(w.store.get('finished')).toBe(undefined)
  w.world.promptDrop = undefined
  await w.clock.advance(10 * MIN)
  expect(w.prompts).toEqual([FINISHED_NOTICE, FINISHED_NOTICE])
  expect(w.store.get('finished')).toEqual({ 'co-id': 'abc1234' })
  await w.clock.advance(30 * MIN)
  expect(w.prompts.length).toBe(2)
})

test('a foreground agent working past the window keeps the notice back', async ($, on) => {
  const w = engine(on, { board: finishing() })
  await $.session.start(START)
  w.world.toolText = committed('abc1234')
  await $.turn.start({ text: 'review', turnId: 't1' })
  await $.tool.call(COMMIT)
  w.world.toolText = 'ok'
  await $.turn.start({ text: '', turnId: 'a1', agentId: 'agent-1' } as never)
  for (let i = 0; i < 7; i++) {
    await w.clock.advance(10 * MIN)
    await $.tool.call({ tool: 'Bash', command: 'pytest -q', agentId: 'agent-1' } as never)
  }
  expect(w.prompts).toEqual([])
})

test('one tool call running past the window keeps the notice back', async ($, on) => {
  const w = engine(on, { board: finishing(), crons: [], cronHang: true })
  await $.session.start(START)
  await commitTurn($, w, 'abc1234', 't1')
  await $.turn.start({ text: 'tidy', turnId: 't2' })
  const deleting = $.tool.call({ tool: 'CronDelete', id: 'c1' } as never)
  await w.clock.advance(70 * MIN)
  expect(w.prompts).toEqual([])
  // ledger f1: a call left pending at the test's end was refused once the engine went, a rejection nothing handled
  w.releaseCron()
  await deleting
})
