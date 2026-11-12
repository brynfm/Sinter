// j116 Fable spend guard, the pure parts (spec docs/2026-11-12-fable-spend-guard-spec.md D3-D5); register.ts talks to
// the engine. The verdict is sessions.py's (`fable --json`, D2: mod first, never mod only); the mod caches it, applies
// it to Fable steps and spawns, and says so once per reset.

import type { BoardFableGuard as FableGuard } from './board.ts'

export const FABLE_VERDICT_MS = 60_000 // one `sessions.py fable` per session per period (M5)
export const FABLE_VERDICT_TIMEOUT_MS = 5_000
export const FABLE_NEAR_MS = 5 * 60_000 // D5: the coordinator's reading cadence just under the share
export const FABLE_NEAR_BAND = 15 // D5: "just under" = within this many points below the share
export const FABLE_SETTING = 'CIDE_FABLE_SHARE' // texts name the setting, never its value as a constant (M10)
export const FABLE_AGAIN = 'Fable again: the Fable week reset'

// M9: alias `fable` (any suffix: `fable[1m]`) or an id holding `claude-fable`, any case. sessions_fable.py has the twin.
export const isFable = (model: unknown): boolean =>
  typeof model === 'string' && (/^fable(?![a-z0-9])/i.test(model.trim()) || /claude-fable/i.test(model))

// `sessions.py fable --json`'s last line; null when it is no verdict (an older sessions.py, a crash's text).
export const parseVerdict = (stdout: string): FableGuard | null => {
  let raw: unknown
  try {
    raw = JSON.parse(stdout.trim().split('\n').pop() ?? '')
  } catch {
    return null
  }
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) return null
  const v = raw as Record<string, unknown>
  if ((v.verdict !== 'fable' && v.verdict !== 'opus') || typeof v.share !== 'number' || !Number.isFinite(v.share)) return null
  const number = (x: unknown) => (typeof x === 'number' && Number.isFinite(x) ? x : null)
  const text = (x: unknown) => (typeof x === 'string' ? x : null)
  return {
    verdict: v.verdict,
    state: v.state === 'under' || v.state === 'over' ? v.state : 'unknown',
    percentUsed: number(v.percentUsed),
    share: v.share,
    shareSource: v.shareSource === 'setting' || v.shareSource === 'default' ? v.shareSource : 'unreadable',
    readAt: text(v.readAt),
    resetsAt: text(v.resetsAt),
    unattended: v.unattended === true,
    reason: text(v.reason) ?? '',
  }
}

// What a Fable step or spawn runs on. sessions.py was asked with `--unattended` when the session is, so its verdict
// stands; none (the run failed) is unknown by D2: attended -> Fable (Claude Code asks the person), unattended -> opus.
export const fableOutcome = (verdict: FableGuard | null, unattended: boolean): 'fable' | 'opus' =>
  verdict === null ? (unattended ? 'opus' : 'fable') : verdict.verdict

const percentText = (n: number) => `${Math.round(n * 10) / 10}%`

export const opusLine = (verdict: FableGuard | null): string => {
  if (verdict !== null && verdict.state === 'over' && verdict.percentUsed !== null)
    return `Fable -> opus: Fable week ${percentText(verdict.percentUsed)} >= share ${verdict.share}% (${FABLE_SETTING})`
  const why = verdict === null ? 'no Fable verdict (sessions.py fable failed) in an unattended session' : verdict.reason
  return `Fable -> opus: ${why} (${FABLE_SETTING})`
}

// The last "-> opus" line this session gave (I7: once per session per reset): its verdict's reset, as text (the key;
// '' = none) and as a time (null: none to wait for).
export type Told = { key: string; resetsAt: number | null }

// One step's or spawn's telling: the line to give (null: none) and what stands told after it. Fable back is told only
// once the reset the "-> opus" line waited for has passed (M7); a flip before that (one failed verdict) says nothing.
export const telling = (told: Told | null, outcome: 'fable' | 'opus', verdict: FableGuard | null, now: number):
  { line: string | null; told: Told | null } => {
  if (outcome === 'opus') {
    const key = verdict?.resetsAt ?? ''
    if (told !== null && told.key === key) return { line: null, told }
    const resetsAt = Date.parse(key)
    return { line: opusLine(verdict), told: { key, resetsAt: Number.isFinite(resetsAt) ? resetsAt : null } }
  }
  if (told !== null && told.resetsAt !== null && now >= told.resetsAt) return { line: FABLE_AGAIN, told: null }
  return { line: null, told }
}

// D5: how often the coordinator reads the Fable week: every FABLE_NEAR_MS while the last reading sits in
// [share - FABLE_NEAR_BAND, share); else `normalMs` (at or over the share the verdict holds opus until the reset).
export const fableReadEvery = (guard: FableGuard | null | undefined, normalMs: number): number => {
  const used = guard?.percentUsed
  const share = guard?.share
  if (typeof used !== 'number' || typeof share !== 'number') return normalMs
  return used >= share - FABLE_NEAR_BAND && used < share ? FABLE_NEAR_MS : normalMs
}

// The agent an Agent call's answer names: its record's `agentId` (completed, launched in the background, a teammate).
export const agentIdOf = (answer: unknown): string | null => {
  if (typeof answer !== 'object' || answer === null) return null
  const record = (answer as { result?: unknown }).result
  if (typeof record !== 'object' || record === null) return null
  const id = (record as { agentId?: unknown }).agentId
  return typeof id === 'string' ? id : null
}
