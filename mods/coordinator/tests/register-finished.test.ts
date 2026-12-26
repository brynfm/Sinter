import { expect } from 'claude-code/testing'
import { test, MIN, PROJECT, session, board, engine, START, turnDone, FINISHED_JOB, finishing, FINISHED_NOTICE,
  commitTurn } from './world.ts'

test('a (jN) commit then idle past closeIdleMinutes notices once', async ($, on) => {
  const w = engine(on, { board: finishing() })
  await $.session.start(START)
  await commitTurn($, w, 'abc1234', 't1')
  await w.clock.advance(25 * MIN)
  expect(w.prompts).toEqual([])
  await w.clock.advance(20 * MIN)
  expect(w.prompts).toEqual([FINISHED_NOTICE])
  await w.clock.advance(60 * MIN)
  expect(w.prompts).toEqual([FINISHED_NOTICE])
  expect(w.store.get('finished')).toEqual({ 'co-id': 'abc1234' })
})

test('a second commit re-arms', async ($, on) => {
  const w = engine(on, { board: finishing() })
  await $.session.start(START)
  await commitTurn($, w, 'abc1234', 't1')
  await w.clock.advance(45 * MIN)
  expect(w.prompts).toEqual([FINISHED_NOTICE])
  await commitTurn($, w, 'abc1234', 't2') // the same commit again (amended away and back): no second notice
  await w.clock.advance(45 * MIN)
  expect(w.prompts).toEqual([FINISHED_NOTICE])
  await commitTurn($, w, 'def5678', 't3')
  await w.clock.advance(45 * MIN)
  expect(w.prompts).toEqual([FINISHED_NOTICE, FINISHED_NOTICE])
  expect(w.store.get('finished')).toEqual({ 'co-id': 'def5678' })
})

test('no notice while busy', async ($, on) => {
  const w = engine(on, { board: finishing() })
  await $.session.start(START)
  await commitTurn($, w, 'abc1234', 't1')
  await w.clock.advance(5 * MIN)
  await $.turn.start({ text: 'more', turnId: 't2' })
  await w.clock.advance(29 * MIN) // checks at 10, 20 and 30 min: its turn runs
  expect(w.prompts).toEqual([])
  await $.turn.complete({ ...turnDone('answer'), turnId: 't2' })
  await w.clock.advance(20 * MIN) // idle 20 min since that turn
  expect(w.prompts).toEqual([])
  await w.clock.advance(20 * MIN)
  expect(w.prompts).toEqual([FINISHED_NOTICE])
})

test('no notice when the job was closed', async ($, on) => {
  const w = engine(on, { board: finishing(FINISHED_JOB({ current: false, closedAt: '2026-10-13T20:10:00Z', closedHow: 'done' })) })
  await $.session.start(START)
  await commitTurn($, w, 'abc1234', 't1')
  await w.clock.advance(90 * MIN)
  expect(w.prompts).toEqual([])
  expect(w.store.get('finished')).toBe(undefined)
})

test('no notice for a commit made while the job was still at build', async ($, on) => {
  const atBuild = FINISHED_JOB({ stage: 'build', finishedAt: null, history: [{ stage: 'build', at: '2026-10-13T18:30:00Z', by: 'mod', note: '' }] })
  const w = engine(on, { board: finishing(atBuild) })
  await $.session.start(START)
  await commitTurn($, w, 'abc1234', 't1')
  await w.clock.advance(45 * MIN)
  expect(w.prompts).toEqual([])
})

test('a status with nothing it is doing makes a build commit a finished one', async ($, on) => {
  const atBuild = FINISHED_JOB({ stage: 'build', finishedAt: null, history: [{ stage: 'build', at: '2026-10-13T18:30:00Z', by: 'mod', note: '' }] })
  const own = session('guns', { id: 'co-id', status: null })
  const w = engine(on, { board: () => ({ ...board([own], false), closeIdleMinutes: 30, jobs: [atBuild] }) })
  await $.session.start(START)
  await commitTurn($, w, 'abc1234', 't1')
  await w.clock.advance(45 * MIN)
  expect(w.prompts).toEqual([FINISHED_NOTICE])
})

test('a job the board does not name finished gets no notice, whatever its history says', async ($, on) => {
  const w = engine(on, { board: finishing(FINISHED_JOB({ finishedAt: null })) })
  await $.session.start(START)
  await commitTurn($, w, 'abc1234', 't1')
  await w.clock.advance(45 * MIN)
  expect(w.prompts).toEqual([])
})

test('j964: the short board sessions.py answers a chat beside the coordinator brings the notice too', async ($, on) => {
  const short = {
    project: PROJECT, projectName: 'Acme', caller: { id: 'co-id', isCoordinator: false }, projectMode: { mode: 'attended' },
    gates: [], closeIdleMinutes: 30, sessions: [{ id: 'co-id', status: { doing: '' } }],
    jobs: [{ id: 7, owner: { id: 'co-id' }, current: true, closedAt: null, finishedAt: null }],
  }
  const w = engine(on, { board: () => short })
  await $.session.start(START)
  await commitTurn($, w, 'abc1234', 't1')
  await w.clock.advance(45 * MIN)
  expect(w.prompts).toEqual([FINISHED_NOTICE])
})
