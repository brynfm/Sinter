import type { On } from 'claude-code'
import { expect } from 'claude-code/testing'
import { test, NOW, MIN, PROJECT, SESSIONS_PY, session, board, stuck, quiet, HERE, ran, engine, START, turnDone,
  typed, AS_CO, HELD_KEY, held, HOLD, GUNS_ADDRESS, wrapped, peer, DONE, GRANT, EMPTY, working, started, logOf } from './world.ts'
import type { World, Clocked } from './world.ts'

const GUNS_RELEASED = { ...EMPTY, released: [{ sessionId: 'guns-0000', name: 'guns', address: GUNS_ADDRESS }], sends: [GRANT] }
const REFUSED = { sig: 'refused:ships-0000:j9', text: 'Needs you: grant refused for ships: the day is full' }

type Receiver = { session: { receive: (e: never) => Promise<unknown> } }

// A peer's delivery 10 s into the session; the clock runs on past the settle while the mod waits.
const deliver = async (w: Clocked, $: Receiver, text: string, kind?: string) => {
  const delivered = $.session.receive(peer(text, kind))
  await w.clock.advance(10_000)
  return delivered
}

test("a routine Done is held once advance ran after the settle: its sends went out, no turn", async ($, on) => {
  const w = engine(on, { board: working })
  await started(w, $)
  w.world.advance = [GUNS_RELEASED] // the board read the message brings (POKE_MS) runs it first
  const heres = w.heres().length
  const delivered = $.session.receive(peer(wrapped(DONE)))
  await w.clock.advance(1_000)
  expect(w.heres().length).toBe(heres) // the coordinator's tick drew the line just now: no run for a delivery
  await w.clock.advance(3_000)
  expect(w.advances().length).toBe(2) // the start's board read and the poke's: the Done's waits out the settle
  await w.clock.advance(6_000)
  expect(await delivered).toEqual({ consumed: HOLD })
  expect(w.advances()).toEqual([['advance', '--json'], ['advance', '--json'], ['advance', '--json']])
  expect(w.sends).toEqual([{ to: 'ships-0000', text: GRANT.text }])
  expect(w.prompts).toEqual([])
  expect(w.boards().length).toBe(2) // the message still brought the board early
  expect(held(w)).toEqual([{ at: NOW + 10_000, sender: 'guns', body: DONE }])
  await w.clock.advance(2 * MIN)
  expect(logOf(w)).toContain('granted ships')
  expect(logOf(w)).toContain('released guns')
  expect(logOf(w)).toContain('held a routine Done from guns')
})

test('a grant that lapsed in the mod\'s advance run is noted in the log (j78)', async ($, on) => {
  const w = engine(on, { board: working })
  w.world.advance = [{ ...EMPTY, lapsed: [{ sessionId: 'ships-0000', name: 'ships' }] }]
  await started(w, $)
  await w.clock.advance(2 * MIN)
  expect(logOf(w)).toContain('grant lapsed: ships')
})

test("a Done with no wrapper is the first job's owner's: held, and its leak read by that session", async ($, on) => {
  const w = engine(on, { board: working })
  await started(w, $)
  w.world.advance = [EMPTY, EMPTY]
  expect(await deliver(w, $, 'Done: j7.', 'peer')).toEqual({ consumed: HOLD })
  w.world.advance = [EMPTY, { ...EMPTY, cleared: [{ sessionId: 'guns-0000', name: 'guns', address: GUNS_ADDRESS, left: 0, open: ['j8'] }] }]
  expect(await deliver(w, $, 'Done: j7, more.', 'peer')).toEqual({ text: 'Done: j7, more.' })
  expect(held(w)).toEqual([{ at: NOW + 10_000, sender: 'guns', body: 'Done: j7.' }])
})

test('a Done asking something, Stuck, a Question, or from no known sender is delivered, no advance run for it', async ($, on) => {
  const w = engine(on, { board: working })
  await started(w, $)
  w.world.advance = []
  for (const text of [
    wrapped('Done for coordinator: j7. Question: inline or subagent-driven?'),
    wrapped('Stuck: which map? j7'),
    wrapped('Question from guns: j7'),
    'Done for coordinator: the map.', // no wrapper and no job: unknown
    'Done: j99.', // a job the board does not hold
  ]) expect(await deliver(w, $, text)).toEqual({ text })
  // Only the board reads' runs: one at the start, one per message's board read.
  expect(w.advances().length).toBe(1 + 5)
})

test('a Done followed by a second message or by a question outside its wrapper is delivered, no advance run for it', async ($, on) => {
  const w = engine(on, { board: working })
  await started(w, $)
  w.world.advance = []
  for (const text of [
    `${wrapped(DONE)}\n${wrapped('Stuck: which map? j7')}`,
    `${wrapped(DONE)}\nOne more thing: inline or subagent-driven?`,
    `${wrapped(DONE)}\n${wrapped('Done: j8.')}`,
  ]) expect(await deliver(w, $, text)).toEqual({ text })
  expect(w.advances().length).toBe(1 + 3)
})

test('advance failing, timing out or printing no answer, or the sender leaking its place: the Done is delivered; its sends still go', async ($, on) => {
  const w = engine(on, { board: working })
  await started(w, $)
  w.world.advance = [EMPTY, 'whatever']
  w.world.advanceExit = 0
  expect(await deliver(w, $, wrapped(DONE))).toEqual({ text: wrapped(DONE) })
  w.world.advance = [EMPTY, 'Nothing to advance.']
  expect(await deliver(w, $, wrapped(DONE))).toEqual({ text: wrapped(DONE) })
  const leak = { sessionId: 'guns-0000', name: 'guns', address: GUNS_ADDRESS, left: 0, open: ['j8'] }
  w.world.advance = [EMPTY, { ...EMPTY, sends: [GRANT], cleared: [leak] }]
  expect(await deliver(w, $, wrapped(DONE))).toEqual({ text: wrapped(DONE) })
  expect(w.sends).toEqual([{ to: 'ships-0000', text: GRANT.text }])
  w.world.advance = [EMPTY, EMPTY]
  w.world.advanceExit = 1
  expect(await deliver(w, $, wrapped(DONE))).toEqual({ text: wrapped(DONE) })
  expect(held(w)).toEqual([])
})

// Needs are no reason to deliver: decide's deduped reasons wake for them, and the wake carries the digest. A standing
// need no longer turns each later Done into a turn.
test('a Done is held while a known need stands; a new need wakes once, the digest in that wake', async ($, on) => {
  const NEW = { sig: 'dropped:guns-0000:j8', text: 'Needs you: guns dropped j8' }
  const standing = { ...EMPTY, needs: [REFUSED] }
  const more = { ...EMPTY, needs: [REFUSED, NEW] }
  const w = engine(on, { board: working })
  await started(w, $)
  // The poke's board read finds the need and wakes for it; the Done's own run after the settle names it again.
  w.world.advance = [standing, standing]
  expect(await deliver(w, $, wrapped(DONE))).toEqual({ consumed: HOLD })
  expect(w.prompts.length).toBe(1)
  expect(w.prompts[0]).toContain(REFUSED.text)
  w.world.advance = [standing, standing]
  expect(await deliver(w, $, wrapped('Done: j7, the rest.'))).toEqual({ consumed: HOLD })
  expect(w.prompts.length).toBe(1)
  expect(held(w).length).toBe(2)
  // The next board read's run names a new need: one wake, carrying both held Dones.
  w.world.advance = [more, more, more]
  await w.clock.advance(2 * MIN)
  expect(w.prompts.length).toBe(2)
  expect(w.prompts[1]).toContain(NEW.text)
  expect(w.prompts[1]).not.toContain(REFUSED.text)
  expect(w.prompts[1]).toContain(`${GUNS_ADDRESS}: ${DONE}`)
  expect(w.prompts[1]).toContain(`${GUNS_ADDRESS}: Done: j7, the rest.`)
  expect(held(w)).toEqual([])
  await w.clock.advance(4 * MIN)
  expect(w.prompts.length).toBe(2)
})

test('a hung advance run is given up after its timeout: the Done is delivered and the next run goes', async ($, on) => {
  const w = engine(on, { board: working })
  await started(w, $)
  w.world.advanceHang = true
  const delivered = $.session.receive(peer(wrapped(DONE)))
  await w.clock.advance(20_000)
  expect(w.advances().length).toBe(2) // the poke's board read's run hangs; the Done's waits behind it
  await w.clock.advance(30_000)
  expect(w.advances().length).toBe(3)
  expect(await delivered).toEqual({ text: wrapped(DONE) })
  w.world.advanceHang = false
  w.world.advance = [EMPTY, EMPTY]
  expect(await deliver(w, $, wrapped(DONE))).toEqual({ consumed: HOLD })
})

test("the sender's grant used up with jobs open after advance: its place would leak, the Done is delivered", async ($, on) => {
  const w = engine(on, { board: working })
  await started(w, $)
  const spent = { ...EMPTY, cleared: [{ sessionId: 'guns-0000', name: 'guns', address: GUNS_ADDRESS, left: 0, open: ['j8'] }] }
  w.world.advance = [EMPTY, spent]
  expect(await deliver(w, $, wrapped(DONE))).toEqual({ text: wrapped(DONE) })
  // Left 0 with none open, or clearance left: held.
  w.world.advance = [EMPTY, { ...EMPTY, cleared: [{ ...spent.cleared[0], left: 1 }] }]
  expect(await deliver(w, $, wrapped(DONE))).toEqual({ consumed: HOLD })
})

test("j765: advance answers the user's halt: nothing granted or sent, the Done is delivered", async ($, on) => {
  const w = engine(on, { board: working })
  await started(w, $)
  const halt = { state: 'wrap-up', since: '2026-10-13T19:50:00Z', by: 'coordinator', relayed: true, line: 'held: wrap-up' }
  w.world.advance = [EMPTY, { ...EMPTY, halt }]
  expect(await deliver(w, $, wrapped(DONE))).toEqual({ text: wrapped(DONE) })
  expect(w.sends).toEqual([])
  expect(held(w)).toEqual([])
})

// Two running sessions share its derived address: advance gives it as `uds:<pipe>` (sessions_directory.py
// send_address), the wrapper's from-name stays the derived one and its `from` is the pipe.
test("a sender advance names by its pipe is matched by the wrapper's from: named, and its leak read", async ($, on) => {
  const PIPE = 'uds:\\\\.\\PIPE\\LOCAL\\cc-msg-1' // the wrapper's `from`, in another case
  const w = engine(on, { board: working })
  await started(w, $)
  w.world.advance = [EMPTY, { ...EMPTY, released: [{ sessionId: 'guns-0000', name: 'guns', address: PIPE }] }]
  expect(await deliver(w, $, wrapped(DONE))).toEqual({ consumed: HOLD })
  expect(held(w).map(h => h.sender)).toEqual(['guns'])
  w.world.advance = [EMPTY, { ...EMPTY, cleared: [{ sessionId: 'guns-0000', name: 'guns', address: PIPE, left: 0, open: ['j8'] }] }]
  expect(await deliver(w, $, wrapped(DONE))).toEqual({ text: wrapped(DONE) })
})

// A hook above answers first, as the engine's .catch does once a hook's budget runs out: the dispatch goes on without
// the mod's hook, whose `next.signal` aborts. A Done naming "(late)" is answered after the settle, mid-advance.
const ANSWERS_FIRST = {
  plugins: [{
    name: 'answers-first', tier: 'prepend' as const,
    register(on: On) {
      on('session.receive', async ($, e, next) => {
        next(e).catch(() => {})
        await $.clock.sleep(e.text.includes('(late)') ? 6_000 : 1_000)
        return { text: e.text }
      })
    },
  }],
}

test('a Done hold cut short mid-settle or mid-advance: delivered once, by what answered; never held; noted', ANSWERS_FIRST, async ($, on) => {
  const w = engine(on, { board: working })
  await started(w, $)
  w.world.advance = [EMPTY, EMPTY, EMPTY, EMPTY, EMPTY]
  const settling = $.session.receive(peer(wrapped(DONE)))
  await w.clock.advance(10_000)
  expect(await settling).toEqual({ text: wrapped(DONE) })
  w.world.advanceHeld = true
  const late = wrapped('Done: j7 (late).')
  const advancing = $.session.receive(peer(late))
  await w.clock.advance(7_000)
  expect(await advancing).toEqual({ text: late })
  w.releaseAdvance() // the poke's board read's run
  await w.clock.advance(100)
  w.releaseAdvance() // the Done's, which the hook no longer waits on
  w.world.advanceHeld = false
  await w.clock.advance(2 * MIN)
  // Nothing reached the model beneath the hook: a late `next` would have delivered it a second time.
  expect(w.received).toEqual([])
  expect(held(w)).toEqual([])
  expect(logOf(w).split('a Done hold ran out of time: delivered').length - 1).toBe(2)
})

test('advance runs one at a time', async ($, on) => {
  const w = engine(on, { board: working })
  await started(w, $)
  w.world.advanceHeld = true
  w.world.advance = [EMPTY, EMPTY]
  const delivered = $.session.receive(peer(wrapped(DONE)))
  await w.clock.advance(8_000)
  expect(w.advances().length).toBe(2) // the poke's run waits on the test; the Done's waits on it
  w.releaseAdvance()
  await w.clock.advance(100)
  expect(w.advances().length).toBe(3)
  w.releaseAdvance()
  expect(await delivered).toEqual({ consumed: HOLD })
})

test('the guard: not the coordinator: delivered, and no advance run', async ($, on) => {
  const w = engine(on, { board: () => ({ ...working(), caller: { name: 'guns', id: 'co-id', isCoordinator: false } }) })
  await started(w, $)
  w.world.advance = [EMPTY, EMPTY, EMPTY]
  expect(await deliver(w, $, wrapped(DONE))).toEqual({ text: wrapped(DONE) })
  expect(w.advances()).toEqual([])
})

test('the guard: a board read five minutes stale', async ($, on) => {
  const world: World = { board: working }
  const w = engine(on, world)
  await started(w, $)
  world.board = () => ({ error: 'Could not read the records.' })
  world.boardExit = 1
  await w.clock.advance(6 * MIN)
  w.world.advance = [EMPTY, EMPTY, EMPTY]
  expect(await deliver(w, $, wrapped(DONE))).toEqual({ text: wrapped(DONE) })
})

test('the guard: holdDone off', { options: { holdDone: false } }, async ($, on) => {
  const w = engine(on, { board: working })
  await started(w, $)
  w.world.advance = [EMPTY, EMPTY, EMPTY]
  expect(await deliver(w, $, wrapped(DONE))).toEqual({ text: wrapped(DONE) })
})

test("the guard: an agent's message or one not from a peer", async ($, on) => {
  const w = engine(on, { board: working })
  await started(w, $)
  w.world.advance = [EMPTY, EMPTY, EMPTY, EMPTY]
  const forAgent = { origin: { kind: 'peer-send-message' }, text: wrapped(DONE), agentId: 'a1' } as never
  expect(await $.session.receive(forAgent)).toEqual({ text: wrapped(DONE) })
  expect(await deliver(w, $, wrapped(DONE), 'bridge')).toEqual({ text: wrapped(DONE) })
})

test('an earlier start finishing late cannot rearm a reminder already delivered by the newer start', async ($, on) => {
  let resume!: () => void
  let entered!: () => void
  const blocked = new Promise<void>(resolve => { entered = resolve })
  const release = new Promise<void>(resolve => { resume = resolve })
  const w = engine(on, { hereJson: noteHere(3), pauseFirstEnv: () => { entered(); return release } })
  const earlier = $.session.start(START)
  await blocked
  try {
    await $.session.start(START)
    await $.prompt.submit(notePrompt)
    expect(w.contexts.at(-1)).toEqual(['3 unread notes (sessions.py notes)'])
  } finally {
    resume()
    await earlier
  }
  await $.prompt.submit(notePrompt)
  expect(w.contexts.at(-1)).toEqual([])
  expect(w.paneRuns().length).toBe(1)
})

test('a typed prompt cannot borrow the new caller’s notes or consume its reminder', async ($, on) => {
  const w = engine(on, { hereJson: noteHere(2), board: quiet })
  await started(w, $)
  w.world.onSurfaces = () => {
    w.world.onSurfaces = undefined
    w.world.sessionId = 'other-id'
    w.world.hereJson = noteHere(8, 'other-id')
  }
  await $.prompt.submit(notePrompt)
  expect(w.world.sessionId).toBe('other-id')
  expect(w.contexts.at(-1)).toEqual([])
  expect(w.paneRuns().length).toBe(0)
  await $.prompt.submit(notePrompt)
  expect(w.contexts.at(-1)).toEqual(['8 unread notes (sessions.py notes)'])
  expect(w.paneRuns().length).toBe(1)
})

test('a folder switch before the reminder read leaves it due for the next prompt', async ($, on) => {
  const w = engine(on, { hereJson: noteHere(6), board: quiet })
  await started(w, $)
  w.world.onSurfaces = () => {
    w.world.onSurfaces = undefined
    w.world.root = PROJECT + '/elsewhere'
  }
  await $.prompt.submit(notePrompt)
  expect(w.world.root).toBe(PROJECT + '/elsewhere')
  expect(w.contexts.at(-1)).toEqual([])
  w.world.root = PROJECT
  await $.prompt.submit(notePrompt)
  expect(w.contexts.at(-1)).toEqual(['6 unread notes (sessions.py notes)'])
  expect(w.paneRuns().length).toBe(1)
})

const notePrompt = { text: 'hello', wait: false, origin: { kind: 'composer' } } as never
const noteCompact = { text: '/compact focus', wait: false, origin: { kind: 'composer' },
  command: { name: 'compact', kind: 'builtin' } } as never
const noteHere = (notesUnread: number, id = 'co-id') => ({ ...HERE, session: session('guns', { id, notesUnread }) })

test('unread notes enter the very first peer prompt before any tick and refresh once after compact', async ($, on) => {
  const w = engine(on, { hereJson: noteHere(3), cwd: PROJECT + '/elsewhere' })
  await $.session.start(START)
  await $.prompt.submit(notePrompt)
  expect(w.contexts.at(-1)).toEqual(['3 unread notes (sessions.py notes)'])
  expect(w.paneRuns()).toEqual([{ argv: ['python', SESSIONS_PY, 'here', '--json'], env: AS_CO, cwd: PROJECT }])
  w.world.hereJson = noteHere(7)
  await $.prompt.submit(notePrompt)
  expect(w.contexts.at(-1)).toEqual([])
  await $.prompt.submit(noteCompact)
  expect(w.paneRuns().length).toBe(1)
  await $.prompt.submit(notePrompt)
  expect(w.contexts.at(-1)).toEqual(['7 unread notes (sessions.py notes)'])
  await $.prompt.submit(notePrompt)
  expect(w.contexts.at(-1)).toEqual([])
  expect(w.paneRuns().length).toBe(2)
})

test('a dropped coordinator prompt retries with a fresh count and never reuses stale board data', async ($, on) => {
  const b = quiet()
  const here = (notesUnread: number) => ({ ...HERE, isCoordinator: true, session: null,
    coordinator: { ...b.coordinator, notesUnread } })
  const w = engine(on, { board: () => ({ ...b, coordinator: { ...b.coordinator, notesUnread: 9 } }), hereJson: here(3) })
  await started(w, $)
  w.world.promptDrop = 'closing'
  await $.prompt.submit(notePrompt)
  expect(w.contexts.at(-1)).toEqual(['3 unread notes (sessions.py notes)'])
  w.world.promptDrop = undefined
  w.world.hereJson = here(4)
  await $.prompt.submit(notePrompt)
  expect(w.contexts.at(-1)).toEqual(['4 unread notes (sessions.py notes)'])
  await $.prompt.submit(noteCompact)
  w.world.hereJsonExit = 2
  await $.prompt.submit(notePrompt)
  expect(w.contexts.at(-1)).toEqual([])
  w.world.hereJsonExit = 0
  await $.prompt.submit(notePrompt)
  expect(w.contexts.at(-1)).toEqual([])
  expect(w.paneRuns().length).toBe(3)
})

test('unread notes reject another session, invalid counts, dropped compact and a folder switch', async ($, on) => {
  const w = engine(on, { hereJson: noteHere(5, 'other-id') })
  await $.session.start(START)
  await $.prompt.submit(notePrompt)
  expect(w.contexts.at(-1)).toEqual([])
  w.world.promptDrop = 'closing'
  await $.prompt.submit(noteCompact)
  w.world.promptDrop = undefined
  w.world.hereJson = noteHere(3)
  await $.prompt.submit(notePrompt)
  expect(w.paneRuns().length).toBe(1)
  for (const value of [null, noteHere(-1), noteHere(0), noteHere(1.5)]) {
    await $.prompt.submit(noteCompact)
    w.world.hereJson = value
    await $.prompt.submit(notePrompt)
    expect(w.contexts.at(-1)).toEqual([])
  }
  await $.prompt.submit(noteCompact)
  w.world.hereJson = noteHere(6)
  w.world.afterHereJson = () => { w.world.root = PROJECT + '/other' }
  await $.prompt.submit(notePrompt)
  expect(w.contexts.at(-1)).toEqual([])
  expect(w.paneRuns().length).toBe(6)
})

test("held Dones ride on the coordinator's next prompt as one context entry, cleared once it entered", async ($, on) => {
  const w = engine(on, { board: working })
  await started(w, $)
  w.world.advance = [GUNS_RELEASED, EMPTY]
  expect(await deliver(w, $, wrapped(DONE))).toEqual({ consumed: HOLD })
  const typed = { text: 'what next?', wait: false, origin: { kind: 'composer' } } as never
  // Dropped: kept for the next.
  w.world.promptDrop = 'the session is closing'
  await $.prompt.submit(typed)
  expect(held(w).length).toBe(1)
  w.world.promptDrop = undefined
  await $.prompt.submit(typed)
  const digest = w.contexts.at(-1) ?? []
  expect(digest.length).toBe(1)
  expect(digest[0]).toContain('Done messages the mod held')
  expect(digest[0]).toContain(`guns: ${DONE}`)
  expect(held(w)).toEqual([])
  await $.prompt.submit(typed)
  expect(w.contexts.at(-1)).toEqual([])
})

test('a held Done outlives a restart: a fresh load on the same store carries it on the first prompt', async ($, on) => {
  const kept = [{ at: NOW - 5 * MIN, sender: 'guns', body: DONE }]
  const w = engine(on, { board: working, store: { [HELD_KEY]: kept } })
  await started(w, $)
  await $.prompt.submit({ text: 'what next?', wait: false, origin: { kind: 'composer' } } as never)
  expect(w.contexts.at(-1)?.[0]).toContain(`guns: ${DONE}`)
  expect(held(w)).toEqual([])
})

test('a list an older load kept in $.state moves to the store once', async ($, on) => {
  const old = { at: NOW - 5 * MIN, sender: 'guns', body: DONE }
  const kept = { at: NOW - 9 * MIN, sender: 'ships', body: 'Done: j9.' }
  const w = engine(on, { board: working, store: { [HELD_KEY]: [kept] } })
  // The old value, until the mod writes the key (the kit keeps that write). The event's answer wraps the read.
  on('state.get', ($, e, next) =>
    (e as { key: string }).key === 'heldDones' && !w.state.has('heldDones') ? { value: { value: [old], version: 1 } } : next(e))
  await started(w, $)
  w.world.advance = [EMPTY, EMPTY]
  await deliver(w, $, wrapped(DONE))
  expect(w.state.get('heldDones')).toEqual([])
  expect(held(w).map(h => h.sender)).toEqual(['ships', 'guns', GUNS_ADDRESS])
})

test("another session of the project neither carries nor clears the coordinator's held Dones", async ($, on) => {
  const kept = [{ at: NOW - 5 * MIN, sender: 'guns', body: DONE }]
  const w = engine(on, { board: () => ({ ...working(), caller: { name: 'guns', id: 'co-id', isCoordinator: false } }), store: { [HELD_KEY]: kept } })
  await started(w, $)
  await $.prompt.submit({ text: 'what next?', wait: false, origin: { kind: 'composer' } } as never)
  expect(w.contexts.at(-1)).toEqual([])
  expect(held(w)).toEqual(kept)
})

test('a slash command carries no digest', async ($, on) => {
  const w = engine(on, { board: working })
  await started(w, $)
  w.world.advance = [EMPTY, EMPTY]
  await deliver(w, $, wrapped(DONE))
  await $.prompt.submit({ text: '/compact', wait: false, origin: { kind: 'composer' }, command: { name: 'compact', kind: 'builtin' } } as never)
  expect(w.contexts.at(-1)).toEqual([])
  expect(held(w).length).toBe(1)
})

// No warmUntil on this board, no warmMinutes: the cache's hour less WARM_LEAD_MS (F2).
test('held Dones 55 min old: one wake, carrying the digest', async ($, on) => {
  // No line: the screen-share looks rest (D-F5), so the long advance runs few timers.
  const w = engine(on, { board: working, hereLine: '' })
  await started(w, $)
  w.world.advance = [EMPTY, EMPTY]
  expect(await deliver(w, $, wrapped(DONE))).toEqual({ consumed: HOLD })
  await w.clock.advance(45 * MIN)
  expect(w.prompts).toEqual([])
  await w.clock.advance(10 * MIN)
  expect(w.prompts.length).toBe(1)
  expect(w.prompts[0]).toContain('1 routine Done held since')
  // The mod's own prompt passes none of its hooks: the digest is in it. No advance answer named that address: by it.
  expect(w.prompts[0]).toContain(`${GUNS_ADDRESS}: ${DONE}`)
  // The digest rides in the wake text alone, never a second time as context (d.ts says only the calling hook is
  // skipped; 97 live wake digests 2026-11-05 carried none twice).
  expect(w.contexts[0]).toEqual([])
  expect(held(w)).toEqual([])
  await w.clock.advance(2 * 60 * MIN)
  expect(w.prompts.length).toBe(1)
})

// The list is cleared exactly when a digest entered: still held an hour on means none carried it.
test('a turn that could not carry the digest (/compact) does not stop the wake an hour on', async ($, on) => {
  // No line: the screen-share looks rest (D-F5), so the long advance runs few timers.
  const w = engine(on, { board: working, hereLine: '' })
  await started(w, $)
  w.world.advance = [EMPTY, EMPTY]
  expect(await deliver(w, $, wrapped(DONE))).toEqual({ consumed: HOLD })
  await $.prompt.submit({ text: '/compact', wait: false, origin: { kind: 'composer' }, command: { name: 'compact', kind: 'builtin' } } as never)
  await $.turn.start({ turnId: 't1' } as never)
  await $.turn.complete(turnDone('answer') as never)
  await w.clock.advance(65 * MIN)
  expect(w.prompts.length).toBe(2)
  expect(w.prompts[1]).toContain('1 routine Done held since')
  expect(w.prompts[1]).toContain(`${GUNS_ADDRESS}: ${DONE}`)
  expect(held(w)).toEqual([])
  await w.clock.advance(2 * 60 * MIN)
  expect(w.prompts.length).toBe(2)
})

test("a board read's advance sends its grants with no Done; the tick's decision reads it", async ($, on) => {
  const ready = () => board([session('ships', { status: { doing: 'd', next: ['task'], stuck: '', at: '2026-10-13T19:00:00Z', ageMinutes: 1 } })])
  const free = () => ({ ...ready(), day: { ...ready().day, working: 1 } })
  const FREE_NEED = { sig: 'free:ships-0000', text: 'Needs you: a place is free; ready: ships' }
  const w = engine(on, { board: free, advance: [GUNS_RELEASED, { ...EMPTY, needs: [FREE_NEED] }, { ...EMPTY, needs: [FREE_NEED, REFUSED] }] })
  await started(w, $)
  expect(w.sends).toEqual([{ to: 'ships-0000', text: GRANT.text }])
  expect(w.prompts).toEqual([]) // advance granted: no free wake
  await w.clock.advance(2 * MIN)
  expect(w.prompts.length).toBe(1)
  expect(w.prompts[0]).toContain(FREE_NEED.text)
  await w.clock.advance(3 * MIN)
  expect(w.prompts.length).toBe(2)
  expect(w.prompts[1]).toContain(REFUSED.text)
  expect(w.prompts[1]).not.toContain(FREE_NEED.text)
  await w.clock.advance(10 * MIN)
  expect(w.prompts.length).toBe(2)
})

test('no advance run while the day is paused or closed, nor outside the coordinator', async ($, on) => {
  const paused = () => ({ ...working(), day: { ...working().day, pausedUntil: '2026-10-13T23:00:00Z', pauseReason: 'rendering' } })
  const w = engine(on, { board: paused, advance: [] })
  await started(w, $)
  w.world.board = () => ({ ...working(), day: { ...working().day, open: false } })
  await w.clock.advance(2 * MIN)
  expect(w.advances()).toEqual([])
})

test('the day closed: a routine Done is delivered with no advance run, since nothing would wake for its digest', async ($, on) => {
  const w = engine(on, { board: () => ({ ...working(), day: { ...working().day, open: false } }) })
  await started(w, $)
  w.world.advance = [EMPTY, EMPTY]
  expect(await deliver(w, $, wrapped(DONE))).toEqual({ text: wrapped(DONE) })
  expect(w.advances()).toEqual([])
  expect(held(w)).toEqual([])
})

test('the day paused: a routine Done is held, and the next turn carries it', async ($, on) => {
  const w = engine(on, { board: () => ({ ...working(), day: { ...working().day, pausedUntil: '2026-10-13T23:00:00Z', pauseReason: 'rendering' } }) })
  await started(w, $)
  w.world.advance = [EMPTY]
  expect(await deliver(w, $, wrapped(DONE))).toEqual({ consumed: HOLD })
  expect(w.advances().length).toBe(1) // the Done's own: a paused day's board reads run none
  await $.prompt.submit({ text: 'what next?', wait: false, origin: { kind: 'composer' } } as never)
  expect(w.contexts.at(-1)?.[0]).toContain(`${GUNS_ADDRESS}: ${DONE}`)
})
