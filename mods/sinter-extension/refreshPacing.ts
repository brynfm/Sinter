// When a watcher- or focus-driven session read may run. Each read starts Python, so: none while no Sinter view is on
// screen (a stale mark instead, caught up when one shows); while one is, reads settle after a burst and keep a minimum
// gap between starts. The last event always gets its read. Reads a person asks for bypass this and report `started`.
'use strict'

const SETTLE_MS = 350
const MINIMUM_GAP_MS = 5000

type Clock = { now(): number; set(run: () => void, ms: number): unknown; clear(timer: unknown): void }

type Pacing = {
  changed(): void // a watcher or focus event
  shown(needed: boolean): void // a view became visible: reads at once when stale or needed
  started(): void // a read started, any cause
  isStale(): boolean
  waiting(): boolean // a read is due (timer set or stale): status is about to change
  stop(): void
}

const realClock: Clock = {
  now: () => Date.now(),
  set: (run, ms) => setTimeout(run, ms),
  clear: timer => clearTimeout(timer as ReturnType<typeof setTimeout>),
}

function pacing(visible: () => boolean, read: () => void, clock: Clock = realClock): Pacing {
  let stale = false
  let lastStart = -Infinity
  let timer: unknown

  const cancel = (): void => {
    if (timer !== undefined) clock.clear(timer)
    timer = undefined
  }
  const fire = (): void => {
    timer = undefined
    if (visible()) read()
    else stale = true
  }

  return {
    changed() {
      if (!visible()) {
        stale = true
        return
      }
      cancel()
      const now = clock.now()
      timer = clock.set(fire, Math.max(now + SETTLE_MS, lastStart + MINIMUM_GAP_MS) - now)
    },
    shown(needed) {
      if (stale || needed) read()
    },
    // A read starting now covers every earlier event: the pending one is not needed.
    started() {
      stale = false
      lastStart = clock.now()
      cancel()
    },
    isStale: () => stale,
    waiting: () => stale || timer !== undefined,
    stop: cancel,
  }
}

const api = { pacing, SETTLE_MS, MINIMUM_GAP_MS }
module.exports = api
export type RefreshPacingApi = typeof api
export type { Clock, Pacing }
