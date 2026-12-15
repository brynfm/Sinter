import { expect } from 'claude-code/testing'
import { STATUS_LINE_TIMEOUT_MS } from '../hooks/register.ts'
import { test, MIN, DATA, board, engine, START, coordinatorUp } from './world.ts'
import type { World, Kit } from './world.ts'

// -- remote follows the phone (j152): on when one attaches to the coordinator; never off when it leaves (d118) ------

const PHONE = { surface: 'mobile', clientId: 'p1' }
const remoteSwitches = (w: { runs: { argv: string[] }[] }) =>
  w.runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'remote' && r.argv[3] !== '--check').map(r => r.argv.slice(2))
const toastLines = (w: { toasts: () => Record<string, string>[] }) =>
  w.toasts().map(env => `${env.CLAUDE_TOAST_TITLE}: ${env.CLAUDE_TOAST_TEXT}`)
const SWITCHED_ON = [['remote', 'on']]

const phoneIn = async ($: Kit, w: { world: World; clock: { advance: (ms: number) => Promise<unknown> } }, clientId = 'p1') => {
  w.world.surfaces = ['mobile']
  await $.session.attach({ ...PHONE, clientId } as never)
  await w.clock.advance(1)
}

test('a phone attaching to the coordinator switches remote on, with a toast; a PC surface switches nothing', async ($, on) => {
  const w = await coordinatorUp($, on)
  w.world.surfaces = ['vscode', 'desktop']
  await $.session.attach({ surface: 'vscode', clientId: 'c1' } as never)
  await $.session.attach({ surface: 'desktop', clientId: 'c2' } as never)
  await w.clock.advance(1)
  expect(remoteSwitches(w)).toEqual([])
  await phoneIn($, w)
  expect(remoteSwitches(w)).toEqual(SWITCHED_ON)
  expect(toastLines(w)).toEqual(['Remote on: Phone attached'])
})

test('in a session that is not the coordinator a phone switches nothing, at attach or at a board read', async ($, on) => {
  const w = engine(on, { board: () => board([], false), surfaces: ['mobile'] })
  await $.session.start(START)
  await w.clock.advance(10_000)
  await phoneIn($, w)
  await w.clock.advance(2 * MIN)
  expect(remoteSwitches(w)).toEqual([])
  expect(toastLines(w)).toEqual([])
})

test('a phone attached before the first board read switches remote on at the read that makes it the coordinator', async ($, on) => {
  const w = engine(on, {})
  w.world.surfaces = ['mobile']
  await $.session.attach(PHONE as never) // not yet known as the coordinator: missed here
  await $.session.start(START)
  await w.clock.advance(10_000)
  expect(remoteSwitches(w)).toEqual(SWITCHED_ON)
  await w.clock.advance(2 * MIN) // later reads: no second switch
  expect(remoteSwitches(w)).toEqual(SWITCHED_ON)
})

// d118: remote off while the user is away holds a session in a dialog for hours; on while at the PC costs little.
test('a phone leaving switches nothing, however long it stays gone', async ($, on) => {
  const w = await coordinatorUp($, on)
  await phoneIn($, w)
  w.world.surfaces = [] // the engine drops the client from its roster before the hooks run
  await $.session.detach({ ...PHONE, reason: 'detach' } as never)
  await w.clock.advance(30 * MIN)
  expect(remoteSwitches(w)).toEqual(SWITCHED_ON)
  expect(toastLines(w).filter(line => line.startsWith('Remote'))).toEqual(['Remote on: Phone attached'])
})

test('no toast when the switch changed nothing: already on, or on by hand', async ($, on) => {
  const w = await coordinatorUp($, on, { remoteSwitchOut: 'Remote is already on.' })
  await phoneIn($, w)
  expect(remoteSwitches(w)).toEqual(SWITCHED_ON)
  expect(toastLines(w)).toEqual([])
})

test('a remote switch that fails or never answers throws nothing and shows no toast', async ($, on) => {
  const w = await coordinatorUp($, on, { remoteSwitchExit: 2 }) // its changed line printed, yet a failure
  await phoneIn($, w)
  w.world.remoteSwitchFails = true
  await phoneIn($, w)
  expect(remoteSwitches(w)).toEqual([...SWITCHED_ON, ...SWITCHED_ON])
  expect(toastLines(w)).toEqual([])
})

// M2: one run that never answers ends only itself; an on queued behind it still runs.
test('a switch run that never answers drops no on queued behind it', async ($, on) => {
  const w = await coordinatorUp($, on, { remoteSwitchFailsOnce: true })
  w.world.surfaces = ['mobile']
  await $.session.attach({ ...PHONE, clientId: 'p1' } as never)
  await $.session.attach({ ...PHONE, clientId: 'p2' } as never)
  await w.clock.advance(1)
  expect(remoteSwitches(w)).toEqual([...SWITCHED_ON, ...SWITCHED_ON])
  expect(toastLines(w)).toEqual(['Remote on: Phone attached'])
})

// M3: whatever follows the engine's attach, the attach runs once.
test('a refused switch timer at a phone attach: the attach runs once', async ($, on) => {
  const w = await coordinatorUp($, on)
  const before = w.attaches()
  w.world.refuseAfter = { ms: 0, skip: 0 }
  await phoneIn($, w)
  expect(w.attaches()).toBe(before + 1)
  expect(remoteSwitches(w)).toEqual([])
  // The refused timer never ran its callback: the in-flight flag must not outlive twice the run's timeout.
  await w.clock.advance(2 * STATUS_LINE_TIMEOUT_MS + 1)
  await phoneIn($, w, 'p2')
  expect(remoteSwitches(w)).toEqual(SWITCHED_ON)
})

// j163 m1: a step after the engine's own attach throws: the attach runs once (never again through `.catch`), the failure
// is noted, and a later attach still switches remote on.
test('a throw in the step after a phone attach: the attach runs once, the failure is noted, a later attach switches', async ($, on) => {
  const w = await coordinatorUp($, on)
  const before = w.attaches()
  w.world.surfaces = ['mobile']
  w.world.nowThrows = true
  await $.session.attach({ ...PHONE, clientId: 'p1' } as never)
  await w.clock.advance(1)
  expect(w.attaches()).toBe(before + 1)
  expect(remoteSwitches(w)).toEqual([])
  await phoneIn($, w, 'p2')
  expect(w.attaches()).toBe(before + 2)
  expect(remoteSwitches(w)).toEqual(SWITCHED_ON)
  await w.clock.advance(2 * MIN) // the next page write carries the log
  expect(w.writes.get(DATA)).toContain('attach follow-up failed: HooksError: no implementation for clock.now')
})
