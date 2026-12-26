// j116 Fable spend guard, the pure parts (spec docs/2026-11-12-fable-spend-guard-spec.md D3-D5); fableguard.ts talks
// to the engine. The verdict is sessions.py's (`fable --json`, D2: mod first, never mod only); the mod caches it,
// applies it to Fable steps and spawns, and says so once per reset.

import type { BoardFableGuard as FableGuard, FableCause } from './board.ts'

export const FABLE_VERDICT_MS = 60_000 // one `sessions.py fable` per session per period (M5)
export const FABLE_VERDICT_TIMEOUT_MS = 5_000
export const FABLE_VERDICT_STALE_MS = 10 * 60_000 // I2: a `fable` verdict stands this long while the runs after it fail
const HOUR_MS = 3_600_000
export const FABLE_NEAR_MS = 5 * 60_000 // D5: the coordinator's reading cadence just under the share
export const FABLE_NEAR_BAND = 15 // D5: "just under" = within this many points below the share
export const FABLE_SETTING = 'SINTER_FABLE_SHARE' // texts name the setting, never its value as a constant (M10)
export const FABLE_AGAIN = 'Fable again: the Fable week reset'

// M3, one rule in all four predicates (sessions_fable.py is_fable, sinter-notice.py is_fable, guard rules.ts isFable):
// trimmed, lowercase, a trailing `[...]` dropped; then `fable`, `fable-...`, or holding `claude-fable`.
const SUFFIX = /\[[^\]]*\]$/
export const isFable = (model: unknown): boolean => {
  if (typeof model !== 'string') return false
  const m = model.trim().toLowerCase().replace(SUFFIX, '')
  return m === 'fable' || m.startsWith('fable-') || m.includes('claude-fable')
}

// M2: what a Fable step or spawn goes out on: opus, keeping a context suffix (`fable[1m]` -> `opus[1m]`).
export const opusFor = (model: unknown): string => {
  const suffix = typeof model === 'string' ? SUFFIX.exec(model.trim())?.[0] : undefined
  return suffix ? `opus${suffix.toLowerCase()}` : 'opus'
}

// j108 D3: a key session's main-loop step held on Fable, keeping its context suffix (`opus[1m]` -> `fable[1m]`).
export const fableFor = (model: unknown): string => {
  const suffix = typeof model === 'string' ? SUFFIX.exec(model.trim())?.[0] : undefined
  return suffix ? `fable${suffix.toLowerCase()}` : 'fable'
}

// j108 D3: the model a main-loop step goes out on before j116's guard; null = as it was. Not holding: the verdict's
// main loop decides. Holding: Fable until the main loop is opus with no cause (mode attended, key off); any cause
// leaves the hold and j116's guard takes the step down (owner change: every cause hard).
export const upRewrite = (own: string, verdict: FableGuard | null, holding: boolean): string | null => {
  if (!holding) return verdict?.mainLoop === 'fable' ? fableFor(own) : null
  return verdict !== null && (verdict.mainLoop ?? 'opus') === 'opus' && (verdict.cause ?? null) === null ? null : fableFor(own)
}

// Who answers Claude Code's credit prompt, read from the surfaces at each step. None attached (a plain -p run, an SDK
// host drawing nowhere) = headless (C1): never Fable. A terminal, the VS Code panel or the desktop app = a person
// there (I1: not isInteractive, false for every panel session). Only other surfaces (the phone: Remote Control,
// M13) or an autonomous project = unattended.
export type Presence = 'attended' | 'unattended' | 'headless'
const AT_HAND: readonly string[] = ['terminal', 'vscode', 'desktop']
export const presenceOf = (surfaces: readonly string[], autonomous: boolean): Presence =>
  surfaces.length === 0 ? 'headless'
    : autonomous || !surfaces.some(surface => AT_HAND.includes(surface)) ? 'unattended' : 'attended'

// `sessions.py fable --json`'s last line; null when it is no verdict (an older sessions.py, a crash's text). j108's
// fields are left out when absent (an older sessions.py): read as no cause, not key, main loop opus.
const CAUSES: readonly FableCause[] = ['share', 'unknown', 'zero', 'headless']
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
    ...('cause' in v ? { cause: CAUSES.find(cause => cause === v.cause) ?? null } : {}),
    ...('key' in v ? { key: v.key === true } : {}),
    ...('mainLoop' in v ? { mainLoop: v.mainLoop === 'fable' ? 'fable' as const : 'opus' as const } : {}),
    ...('keyMainLoop' in v ? { keyMainLoop: v.keyMainLoop !== false } : {}),
    reason: text(v.reason) ?? '',
  }
}

// What a Fable step or spawn runs on. Headless: opus, no verdict needed (C1). sessions.py was asked with
// `--unattended` when the session is, so its verdict stands; none (the run failed, nothing held) is unknown by D2:
// attended -> Fable (Claude Code asks the person), unattended -> opus.
export const fableOutcome = (verdict: FableGuard | null, presence: Presence): 'fable' | 'opus' =>
  presence === 'headless' ? 'opus' : verdict === null ? (presence === 'unattended' ? 'opus' : 'fable') : verdict.verdict

// I2: the last verdict a run gave, and when. What stands when a later run fails: `opus` until its reset (share 0: for
// good; no reset: as `fable`), `fable` at most FABLE_VERDICT_STALE_MS after it was read; else none (D2's unknown).
export type Held = { verdict: FableGuard; at: number }
export const heldVerdict = (last: Held | null, now: number): FableGuard | null => {
  if (last === null) return null
  const v = last.verdict
  if (v.verdict === 'opus') {
    if (v.share === 0) return v
    const reset = Date.parse(v.resetsAt ?? '')
    if (Number.isFinite(reset)) return now < reset ? v : null
  }
  return now - last.at <= FABLE_VERDICT_STALE_MS ? v : null
}

const percentText = (n: number) => `${Math.round(n * 10) / 10}%`

export const opusLine = (verdict: FableGuard | null, presence: Presence = 'attended'): string => {
  if (presence === 'headless') return "Fable -> opus: headless session, no one to answer Claude Code's credit prompt"
  if (verdict !== null && verdict.state === 'over' && verdict.percentUsed !== null)
    return `Fable -> opus: Fable week ${percentText(verdict.percentUsed)} >= share ${verdict.share}% (${FABLE_SETTING})`
  const why = verdict === null ? 'no Fable verdict (sessions.py fable failed) in an unattended session' : verdict.reason
  return `Fable -> opus: ${why} (${FABLE_SETTING})`
}

// The last "-> opus" line this session gave (I7: once per session per reset): its key (the verdict's reset rounded
// to the hour, M1: each probe's stamp jitters; '' = none; `headless`) and its reset as a time (null: none to wait for).
export type Told = { key: string; resetsAt: number | null }

const HEADLESS_KEY = 'headless'

// One step's or spawn's telling: the line to give (null: none) and what stands told after it. Fable back is told only
// once the reset the "-> opus" line waited for has passed (M7); a flip before that (one failed verdict) says nothing.
// j108 D3: in an autonomous project the key and the line carry the verdict's cause; no cause: j116 byte for byte (I3).
export const telling = (told: Told | null, outcome: 'fable' | 'opus', verdict: FableGuard | null, now: number,
  presence: Presence = 'attended', autonomous = false): { line: string | null; told: Told | null } => {
  if (outcome === 'opus') {
    const reset = presence === 'headless' ? NaN : Date.parse(verdict?.resetsAt ?? '')
    const cause = autonomous ? verdict?.cause ?? null : null
    const base = presence === 'headless' ? HEADLESS_KEY
      : Number.isFinite(reset) ? new Date(Math.round(reset / HOUR_MS) * HOUR_MS).toISOString() : ''
    const key = cause === null ? base : `${base}|${cause}`
    if (told !== null && told.key === key) return { line: null, told }
    const line = opusLine(verdict, presence)
    return { line: cause === null ? line : `${line} [${cause}]`, told: { key, resetsAt: Number.isFinite(reset) ? reset : null } }
  }
  if (told !== null && told.resetsAt !== null && now >= told.resetsAt) return { line: FABLE_AGAIN, told: null }
  return { line: null, told }
}

// D5: how often the coordinator reads the Fable week: every FABLE_NEAR_MS while the last reading sits in
// [share - FABLE_NEAR_BAND, share); else `normalMs` (at or over the share the verdict holds opus until the reset).
// j108 final I1: a session holding its main loop on Fable burns between readings: FABLE_NEAR_MS whatever the distance.
export const fableReadEvery = (guard: FableGuard | null | undefined, normalMs: number, holding = false): number => {
  if (holding) return FABLE_NEAR_MS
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
