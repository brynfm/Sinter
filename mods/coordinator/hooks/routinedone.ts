// The day plan's routine step and routine Dones (j549 D3): sessions.py advance run by the mod, a routine Done held
// once advance sent the next work, the held Dones kept in $.store until a digest carries them.

import type { EngineInterface } from 'claude-code'
import type { CoordinatorHeldDone } from '../types'
import {
  addressKey, type Advance, deliveryOf, heldKey, isRoutineDone, leaksPlace, parseAdvance, senderOf,
} from './advance.ts'
import type { Board } from './board.ts'
import { beatsForCoordinator } from './heartbeat.ts'
import { live, note } from './live.ts'
import { projectRoot, type Ran, runSessions } from './run.ts'

// Routine Done without a coordinator turn (j549 D3, docs/2026-10-23-routine-done-design.md).
export const ADVANCE_TIMEOUT_MS = 20_000 // a run past this counts as failed and frees the lock
const DONE_SETTLE_MS = 5_000 // a Done's sender writes its status just after sending (POKE_MS): advance after that
const DONE_HELD = 'routine Done: the mod sent the next work'
export const DONE_CUT_SHORT = 'a Done hold ran out of time: delivered' // the dispatch went on without the hook
const DONE_SHAPE_CHARS = 200 // the first delivery logged, to see whether `e.text` carries the wrapper
// + the project root, in $.store: the held Dones outlive a restart (a consumed message has no other copy).
const HELD_DONES_KEY = 'heldDones:'
// An older load's list, in $.state (lost at a restart): moved to the store by the first read or write of a load.
const HELD_DONES_STATE = { plugin: 'coordinator', key: 'heldDones' } as const

// The day open and not paused: advance's fill runs only then (spec D2 step 3), so the mod runs it only then.
export const planOpen = (day: Board['day'] | null, now: number) =>
  !!day?.open && !(day.pausedUntil && Date.parse(day.pausedUntil) > now)

type AdvanceRead = { advance: Advance | null; why: string }

// An advance run's answer (a tick's advance part too), or why there is none.
export const advanceRead = (ran: Ran): AdvanceRead => {
  const advance = parseAdvance(ran.exitCode, ran.stdout)
  return { advance, why: advance ? '' : `exit ${ran.exitCode}: ${(ran.stdout + ran.stderr).trim().slice(0, 160)}` }
}

// A failed advance or one that granted: the free places may have moved (live.placeChanges).
export const movesPlaces = (advance: Advance | null) => advance === null || advance.sends.length > 0

// One `sessions.py advance --json`, given up after ADVANCE_TIMEOUT_MS (a hung run counts as failed). Null: no answer.
function advanceOnce($: EngineInterface): Promise<AdvanceRead> {
  return new Promise(resolve => {
    const timer = $.clock.after(ADVANCE_TIMEOUT_MS, () => resolve({ advance: null, why: 'timed out' }))
    runSessions($, ['advance', '--json'], ADVANCE_TIMEOUT_MS).then(ran => {
      timer.cancel()
      resolve(advanceRead(ran))
    }, error => {
      timer.cancel()
      resolve({ advance: null, why: String(error).slice(0, 160) })
    })
  })
}

// Advance, one run at a time (a tick's and a Done's may overlap), then its grants sent as the mod's Carry on is.
export async function advancePlan($: EngineInterface): Promise<Advance | null> {
  // Counted inside the chain: a reopen awaiting the chain sees every advance done before it (review I1).
  const run = live.advanceChain.then(() => advanceOnce($)).then(ran => {
    if (movesPlaces(ran.advance)) live.placeChanges++
    return ran
  })
  live.advanceChain = run.then(() => {}, () => {})
  return advanceSent($, await run)
}

// An advance's answer acted on (this file's run, a tick's part): a failure noted once per change; else the names its
// sessions go by kept, releases and lapses noted, grants sent.
export async function advanceSent($: EngineInterface, { advance, why }: AdvanceRead): Promise<Advance | null> {
  if (advance === null) {
    if (why !== live.advanceSaid) await note($, `advance failed (${why})`)
    live.advanceSaid = why
    return null
  }
  live.advanceSaid = ''
  for (const entry of [...advance.cleared, ...advance.sends, ...advance.released])
    if (entry.address) live.addressNames.set(addressKey(entry.address), entry.name)
  for (const r of advance.released) await note($, `released ${r.name}`)
  for (const l of advance.lapsed ?? []) await note($, `grant lapsed: ${l.name}`)
  for (const s of advance.sends) {
    try {
      const sent = await $.session.send({ to: { sessionId: s.sessionId }, text: s.text })
      await note($, sent.isDelivered ? `granted ${s.name}` : `granted ${s.name}, not delivered: ${sent.reason}`)
    } catch (error) {
      await note($, `granted ${s.name}, send failed: ${String(error).slice(0, 120)}`)
    }
  }
  return advance
}

// A routine Done from another session (spec D3): held, the reason, once advance after the settle answered and the
// sender's place does not leak; else null, and it is delivered. Needs are no reason to deliver: decide's deduped
// `free` and `needs:<sig>` wake for them, the digest in that wake, so a standing need costs no turn per Done.
// `signal`: the dispatch's. Aborted mid-settle or mid-advance (the budget ran out and the hook's .catch delivered it, or
// a hook above answered): nothing held, one note, and the wait for advance given up (its run goes on, its sends too).
export async function holdRoutineDone(
  $: EngineInterface, e: { text: string; origin: { kind: string }; agentId?: string }, signal: AbortSignal,
): Promise<string | null> {
  if (!live.holdDone || e.agentId !== undefined) return null
  if (e.origin.kind !== 'peer-send-message' && e.origin.kind !== 'peer') return null
  if (!(await beatsForCoordinator($))) return null
  if (!live.saidDoneShape) {
    live.saidDoneShape = true
    await note($, `a peer's message arrives as: ${e.text.slice(0, DONE_SHAPE_CHARS)}`)
  }
  if (!isRoutineDone(e.text)) return null
  const delivery = deliveryOf(e.text)
  const sender = senderOf(delivery, live.jobs)
  if (sender === null) return null
  // Closed: nothing would wake for the digest. Paused: held, the next turn carries it.
  if (!live.dayOpen) return null
  const at = await $.clock.now()
  const abandoned = new Promise<null>(resolve => {
    if (signal.aborted) resolve(null)
    else signal.addEventListener('abort', () => resolve(null), { once: true })
  })
  const settled = await $.clock.sleep(DONE_SETTLE_MS, { signal }).then(() => true, () => false)
  const advance = settled ? await Promise.race([advancePlan($), abandoned]) : null
  if (signal.aborted) {
    await note($, DONE_CUT_SHORT)
    return null
  }
  // j765 D4: the user's halt: advance sent no next work, so the Done is delivered, never held.
  if (advance === null || advance.halt !== undefined || leaksPlace(advance, sender)) return null
  // By address: the name an advance answer gave either of them (this one's included), else the first address.
  const name = 'addresses' in sender
    ? (sender.addresses.map(a => live.addressNames.get(addressKey(a))).find(n => n !== undefined) ?? sender.addresses[0])
    : sender.name
  await changeHeld($, held => [...held, { at, sender: name, body: delivery.body }])
  await note($, `held a routine Done from ${name}`)
  return DONE_HELD
}

// The held Dones, in $.store by project. Every read and write in turn (an in-process chain), so a hold and a clear
// never drop each other's change; the first of a load moves an older load's $.state list in.
function withHeld<T>($: EngineInterface, work: (key: string, held: CoordinatorHeldDone[]) => Promise<T>): Promise<T> {
  const run = live.heldChain.then(async () => {
    const key = `${HELD_DONES_KEY}${await projectRoot($)}`
    if (!live.heldMoved) {
      live.heldMoved = true
      await moveStateHeld($, key).catch(error => note($, `held Dones not moved from $.state: ${String(error).slice(0, 120)}`))
    }
    return work(key, ((await $.store.get(key)) as CoordinatorHeldDone[] | undefined) ?? [])
  })
  live.heldChain = run.catch(() => {})
  return run
}

export function readHeld($: EngineInterface) {
  return withHeld($, async (_key, held) => held)
}

function changeHeld($: EngineInterface, change: (held: CoordinatorHeldDone[]) => CoordinatorHeldDone[]) {
  return withHeld($, (key, held) => $.store.set(key, change(held)))
}

// Oldest first, none twice (a move that stopped between its two writes is made again by the next load).
async function moveStateHeld($: EngineInterface, key: string) {
  const { value: old = [] } = await $.state.get(HELD_DONES_STATE)
  if (old.length === 0) return
  const kept = ((await $.store.get(key)) as CoordinatorHeldDone[] | undefined) ?? []
  const keys = new Set(kept.map(heldKey))
  await $.store.set(key, [...kept, ...old.filter(h => !keys.has(heldKey(h)))].sort((a, b) => a.at - b.at))
  await $.state.set(HELD_DONES_STATE, [])
}

// The held Dones a digest carried, by heldKey: one held while it was entering stays for the next.
export async function clearCarried($: EngineInterface, carried: readonly CoordinatorHeldDone[]) {
  const keys = new Set(carried.map(heldKey))
  await changeHeld($, now => now.filter(h => !keys.has(heldKey(h))))
}
