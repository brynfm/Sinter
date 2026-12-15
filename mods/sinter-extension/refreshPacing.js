// Generated from refreshPacing.ts by mods/build/build.mts: edit the .ts and rebuild.
// When a watcher- or focus-driven session read may run. Each read starts Python, so: none while no Sinter view is on
// screen (a stale mark instead, caught up when one shows); while one is, reads settle after a burst and keep a minimum
// gap between starts. The last event always gets its read. Reads a person asks for bypass this and report `started`.
'use strict'

const SETTLE_MS = 350
const MINIMUM_GAP_MS = 5000












const realClock        = {
  now: () => Date.now(),
  set: (run, ms) => setTimeout(run, ms),
  clear: timer => clearTimeout(timer                                 ),
}

function pacing(visible               , read            , clock        = realClock)         {
  let stale = false
  let lastStart = -Infinity
  let timer

  const cancel = ()       => {
    if (timer !== undefined) clock.clear(timer)
    timer = undefined
  }
  const fire = ()       => {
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


