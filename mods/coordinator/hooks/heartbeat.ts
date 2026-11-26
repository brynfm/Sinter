// The /loop heartbeat guard: while this mod beats for the coordinator, the mod ends a /loop heartbeat itself (j78).

import type { EngineInterface } from 'claude-code'
import { live, MIN } from './live.ts'

// One heartbeat (the user, 2026-10-23): while this mod beats for the coordinator (its board read this recent, coordinator.md
// §7), a /loop tick ends its /loop: the mod deletes the job itself (CronList, CronDelete; only when the permission check
// allows both, so no dialog) and the tick tells the model so. A tick finding no such job (queued or overlapping, its
// loop already gone) is dropped with one short line, no turn. Where the mod cannot end it, the model is told to at most
// once an hour; the ticks between are dropped with that line, which the engine shows the user (j78: a long notice each
// tick flooded the panel). 47 ticks on 10-22 and 10-23 acted 3 times; one came back after a compaction. Where the mod is
// not loaded (a sandbox), nothing here runs and the /loop is the heartbeat.
// Only the bare tick: a scheduled prompt carrying more (a reset-time Carry on) goes on.
export const LOOP_TICK = 'Heartbeat: coordinator.md §7.'
const BEAT_FRESH_MS = 5 * MIN
export const LOOP_END = 'The coordinator mod is this session\'s heartbeat: it reads the board every two minutes and wakes you ' +
  'when something needs you, so a /loop only doubles the cost (the user, 2026-10-23: one heartbeat). End this /loop ' +
  'now (CronList, then CronDelete on its "Heartbeat: coordinator.md §7." job) and do nothing else this turn.'
export const LOOP_ENDED = "The coordinator mod ended this session's /loop heartbeat itself (CronDelete): the mod is the " +
  'heartbeat (coordinator.md §7). Do nothing else this turn.'
export const LOOP_DROPPED = 'Heartbeat tick dropped.' // shown the user: the shortest that still says what it was
export const LOOP_TELL_MS = 60 * MIN
const LOOP_CALL_TIMEOUT_MS = 10_000 // the cron calls given up after this (a dialog the check did not foresee): failed

// While this session beats for the coordinator (its board read this recent): the /loop guard's test (j546).
export async function beatsForCoordinator($: EngineInterface) {
  return live.dashboard !== null && live.boardReadAt !== null && (await $.clock.now()) - live.boardReadAt < BEAT_FRESH_MS
}

// Deletes this session's bare /loop heartbeat jobs (j78): 'ended' once every one went; 'none': CronList holds none (the
// loop is gone already); 'failed': a check short of allow (a dialog would open), an error or a throw. Each call asked
// first.
type LoopEnd = 'ended' | 'none' | 'failed'
async function endLoopOnce($: EngineInterface): Promise<LoopEnd> {
  try {
    if ((await $.tool.check({ tool: 'CronList', input: {} })).decision !== 'allow') return 'failed'
    const listed = await $.tool.call({ tool: 'CronList' })
    if (listed.deny !== undefined || listed.isError) return 'failed'
    const jobs = (listed.result as { jobs?: { id?: unknown; prompt?: unknown }[] } | undefined)?.jobs
    if (!Array.isArray(jobs)) return 'failed' // an answer shape the mod does not know: only a real empty list is 'none'
    const ids = jobs.filter(j => typeof j.id === 'string' && typeof j.prompt === 'string' && j.prompt.trim() === LOOP_TICK)
      .map(j => j.id as string)
    if (ids.length === 0) return 'none'
    for (const id of ids) {
      if ((await $.tool.check({ tool: 'CronDelete', input: { id } })).decision !== 'allow') return 'failed'
      const deleted = await $.tool.call({ tool: 'CronDelete', id })
      if (deleted.deny !== undefined || deleted.isError) return 'failed'
    }
    return 'ended'
  } catch {
    return 'failed'
  }
}

// One at a time (ticks may overlap), each given up as 'failed' after LOOP_CALL_TIMEOUT_MS: the hook never hangs.
export function endLoop($: EngineInterface): Promise<LoopEnd> {
  const run = live.loopChain.then(() => new Promise<LoopEnd>(resolve => {
    const timer = $.clock.after(LOOP_CALL_TIMEOUT_MS, () => resolve('failed'))
    void endLoopOnce($).then(result => {
      timer.cancel()
      resolve(result)
    })
  }))
  live.loopChain = run
  return run
}
