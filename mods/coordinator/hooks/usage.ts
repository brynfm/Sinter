// Rate-limit readings: this session's own (saved through sessions.py usage for the coordinator's budget) and the
// board's newest.

import type { EngineInterface } from 'claude-code'
import type { Usage } from './board.ts'
import { live, note, type RateLimits } from './live.ts'
import { EVENT_TIMEOUT_MS, projectRoot, readPid, runSessions } from './run.ts'

export type Usages = { fiveHour: Usage | null; sevenDay: Usage | null }
export type Reading = Usages & { at: string } // board --json's usage: the newest reading any session saved

const usagesOf = (limits: { kind: string; percentUsed: number; resetsAt?: string }[]): Usages => {
  const pick = (kind: string): Usage | null => {
    const limit = limits.find(l => l.kind === kind)
    return limit ? { percentUsed: limit.percentUsed, resetsAt: limit.resetsAt ?? null } : null
  }
  return { fiveHour: pick('five_hour'), sevenDay: pick('seven_day') }
}

export async function usageNow($: EngineInterface): Promise<Usages> {
  return usagesOf((await $.session.usage()).rateLimits)
}

// The board's usage as a reading, or null when it is missing or lacks a time.
export const readingFrom = (value: unknown): Reading | null => {
  if (typeof value !== 'object' || value === null) return null
  const raw = value as Record<string, unknown>
  const usage = (part: unknown): Usage | null => {
    const u = part as Record<string, unknown> | null
    if (typeof u !== 'object' || u === null || typeof u.percentUsed !== 'number' || !Number.isFinite(u.percentUsed)) return null
    return { percentUsed: u.percentUsed, resetsAt: typeof u.resetsAt === 'string' ? u.resetsAt : null }
  }
  if (typeof raw.at !== 'string' || !Number.isFinite(Date.parse(raw.at))) return null
  return { at: raw.at, sevenDay: usage(raw.sevenDay), fiveHour: usage(raw.fiveHour) }
}

// Every session, coordinator or not: its rate-limit reading, whenever a window moves a whole point, saved through
// `sessions.py usage` for the coordinator's usage budget (spec B2, J6). Only in a project set up for /sessions.
// F14: off the hook's path (`$.clock.after`), as runAsked; one run at a time, bounded by EVENT_TIMEOUT_MS.
export async function writeUsage($: EngineInterface, e: { rateLimits: RateLimits; changed: string[] }) {
  if (!e.changed.includes('rateLimits') || e.rateLimits.length === 0) return
  live.usageNext = e.rateLimits
  const now = await $.clock.now()
  // N3: the flag is cleared only inside the callback; a dropped callback (session end, reload) must not block every later reading.
  if (live.usageRunning && now - live.usageRunAt < 2 * EVENT_TIMEOUT_MS) return
  const run = ++live.usageRun
  live.usageRunning = true
  live.usageRunAt = now
  $.clock.after(0, async () => {
    try {
      for (let limits = live.usageNext; limits !== null && live.usageRun === run; limits = live.usageNext) {
        live.usageNext = null
        await saveUsage($, limits).catch(error => note($, `usage failed: ${String(error).slice(0, 160)}`).catch(() => {}))
      }
    } finally {
      if (live.usageRun === run) live.usageRunning = false
    }
  })
}

async function saveUsage($: EngineInterface, rateLimits: RateLimits) {
  const root = await projectRoot($)
  if (!(await $.fs.exists(`${root}/.claude/rules/sessions.md`))) return
  await readPid($) // a measure can come before the first tick (R32)
  const { fiveHour, sevenDay } = usagesOf(rateLimits)
  if (!fiveHour && !sevenDay) return
  const window = (flag: string, usage: Usage | null) =>
    usage ? [`--${flag}`, String(usage.percentUsed), ...(usage.resetsAt ? [`--${flag}-resets`, usage.resetsAt] : [])] : []
  const ran = await runSessions($, ['usage', ...window('seven-day', sevenDay), ...window('five-hour', fiveHour)], EVENT_TIMEOUT_MS)
  if (ran.exitCode !== 0) await note($, `usage failed (exit ${ran.exitCode}): ${(ran.stdout + ran.stderr).trim().slice(0, 160)}`)
}
