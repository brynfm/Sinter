// The Fable guard, engine side (fable.ts holds the logic): the weekly window reading (sessions.py usage --fable),
// the spend verdict (sessions.py fable) and what a step or spawn goes out on, the autonomous turn's hold, the lines
// that tell the model.

import type { AgentSpawnInput, EngineInterface, TurnStepInput } from 'claude-code'
import type { BoardFableGuard as FableGuard } from './board.ts'
import {
  agentIdOf, FABLE_VERDICT_MS, FABLE_VERDICT_TIMEOUT_MS, fableOutcome, fableReadEvery, heldVerdict, isFable, opusFor,
  parseVerdict, type Presence, presenceOf, telling, upRewrite,
} from './fable.ts'
import { live, MIN, note } from './live.ts'
import { readPid, runSessions } from './run.ts'

// j74: the Fable weekly window (`sessions.py usage --fable`: one headless claude start, no model call), the coordinator's
// alone; a failure noted at most once an hour. The run's own timeout covers the probe's (60 s) and its exit wait.
export const FABLE_READ_MS = 30 * MIN
const FABLE_NOTE_MS = 60 * MIN
const FABLE_TIMEOUT_MS = 120_000
const KEY_LOOP_OFF_MS = 30 * MIN // a "no key main loop on Fable" stands this long; then asked again (`--refresh` too)

// j74: every FABLE_READ_MS the coordinator starts `sessions.py usage --fable`, which records the Fable weekly window
// on its account; the next board carries it. Not awaited: the probe takes seconds, the tick never waits on it.
async function fableFailed($: EngineInterface, why: string) {
  const now = await $.clock.now()
  if (live.fableNotedAt !== null && now - live.fableNotedAt < FABLE_NOTE_MS) return
  live.fableNotedAt = now
  await note($, `Fable reading failed ${why.slice(0, 160)}`)
}

// j108 final I1: a held main-loop step, any session: a reading every FABLE_NEAR_MS while the hold steps, so the share
// stops it before overshoot; the stamp is the coordinator's too (one reading serves both). Not awaited.
async function heldReading($: EngineInterface) {
  const now = await $.clock.now()
  if (live.fableReadAt !== null && now - live.fableReadAt < fableReadEvery(null, FABLE_READ_MS, true)) return
  startFableReading($, now)
}

export function startFableReading($: EngineInterface, now: number) {
  live.fableReadAt = now
  runSessions($, ['usage', '--fable'], FABLE_TIMEOUT_MS).then(
    ran => ran.exitCode === 0 ? undefined : fableFailed($, `(exit ${ran.exitCode}): ${(ran.stdout + ran.stderr).trim()}`),
    error => fableFailed($, `: ${String(error)}`),
  ).catch(() => {})
}

// j116 D3-D4: the Fable spend guard, every session. A Fable step or spawn asks `sessions.py fable` for the verdict (one
// run per FABLE_VERDICT_MS, shared by the steps meanwhile) and goes out on opus when it says so. Who is there is read
// from the surfaces at each step (fable.ts presenceOf: headless -> opus always, C1; unattended, I1/M13); sessions.py's
// own checks cover the rest.
export const FABLE_MAIN = '' // the main loop's key in live.fableLines; an agent's is its id

// The verdict run; null when it failed (noted at most once an hour): unknown by D2.
async function askFable($: EngineInterface, presence: Presence): Promise<FableGuard | null> {
  let said: string
  try {
    const args = ['fable', '--json', '--refresh', ...(presence === 'unattended' ? ['--unattended'] : [])]
    const ran = await runSessions($, args, FABLE_VERDICT_TIMEOUT_MS)
    const verdict = ran.exitCode === 0 ? parseVerdict(ran.stdout) : null
    if (verdict !== null) return verdict
    said = `(exit ${ran.exitCode}): ${(ran.stdout + ran.stderr).trim()}`
  } catch (error) {
    said = `: ${String(error)}`
  }
  const now = await $.clock.now()
  if (live.fableVerdictNotedAt === null || now - live.fableVerdictNotedAt >= FABLE_NOTE_MS) {
    live.fableVerdictNotedAt = now
    await note($, `Fable verdict failed ${said.slice(0, 160)}`)
  }
  return null
}

async function fableVerdict($: EngineInterface, presence: Presence): Promise<FableGuard | null> {
  if (live.fableAsking !== null) return live.fableAsking
  const now = await $.clock.now()
  if (live.fableAsking !== null) return live.fableAsking // another step started the run while this one read the clock
  if (live.fableVerdictAt !== null && now - live.fableVerdictAt < FABLE_VERDICT_MS) return live.fableVerdict
  live.fableVerdictAt = now
  const asking = askFable($, presence).then(fresh => {
    if (fresh !== null) live.fableGood = { verdict: fresh, at: now }
    return fresh ?? heldVerdict(live.fableGood, now) // I2: a failed run keeps the last good verdict
  })
  live.fableAsking = asking
  try {
    live.fableVerdict = await asking
    return live.fableVerdict
  } finally {
    live.fableAsking = null
  }
}

// A Fable step's or spawn's outcome, and the line telling it (I7) when one is due. The process id is read outside the
// verdict run: its failure is the guard's own, which the hooks turn into "untouched".
type FableReading = { presence: Presence; verdict: FableGuard | null }
async function fableReading($: EngineInterface): Promise<FableReading> {
  const presence = presenceOf(await $.session.surfaces(), live.mode === 'autonomous')
  if (presence === 'headless') return { presence, verdict: null } // C1: headless needs no verdict
  await readPid($)
  return { presence, verdict: await fableVerdict($, presence) }
}

async function fableTell($: EngineInterface, outcome: 'fable' | 'opus', verdict: FableGuard | null, presence: Presence) {
  const told = telling(live.fableTold, outcome, verdict, await $.clock.now(), presence, live.mode === 'autonomous')
  live.fableTold = told.told
  return told.line
}

// M-5: a held step passes the reading it took; else one is taken here.
async function fableJudge($: EngineInterface, reading: FableReading | null = null): Promise<{ outcome: 'fable' | 'opus'; line: string | null }> {
  const { presence, verdict } = reading ?? await fableReading($)
  const outcome = fableOutcome(verdict, presence)
  return { outcome, line: await fableTell($, outcome, verdict, presence) }
}

// Whether a recent verdict said that no key session's main loop goes on Fable.
async function keyLoopOff($: EngineInterface): Promise<boolean> {
  const last = live.fableGood
  return last?.verdict.keyMainLoop === false && (await $.clock.now()) - last.at < KEY_LOOP_OFF_MS
}

// j108 D3: in an autonomous project a key session's main loop goes out on Fable for the turn, where sessions.py allows
// it (keyMainLoop): decided at the turn's first main step, then each step up before j116's guard (fableStep), which
// takes it down on any cause; one kept on its own model by a cause is told. Where it does not, every main loop stays
// on its own model and that first step asks once per KEY_LOOP_OFF_MS. Agent steps, a Fable main loop: as they were.
// Mode no longer autonomous mid-turn (M-2): the hold clears. Returns the reading it took, for j116's guard (M-5).
async function fableMain($: EngineInterface, e: TurnStepInput): Promise<{ step: TurnStepInput; reading: FableReading | null }> {
  if (e.agentId !== undefined) return { step: e, reading: null }
  let reading: FableReading | null = null
  if (!live.fableHoldDecided) {
    live.fableHoldDecided = true
    if (live.mode === 'autonomous' && !isFable(e.model) && !(await keyLoopOff($))) {
      reading = await fableReading($)
      const { presence, verdict } = reading
      if (presence !== 'headless' && upRewrite(e.model, verdict, false) !== null) live.fableHold = { ownModel: e.model }
      else if (presence !== 'headless' && verdict?.key === true && (verdict.cause ?? null) !== null) {
        const line = await fableTell($, 'opus', verdict, presence)
        if (line !== null) fableQueue(FABLE_MAIN, line)
      }
    }
  }
  const hold = live.fableHold
  if (hold === null) return { step: e, reading }
  if (live.mode !== 'autonomous') {
    live.fableHold = null
    return { step: e, reading }
  }
  if (e.model !== hold.ownModel) return { step: e, reading } // final I2: a side call, not the main loop: j116 per step
  reading ??= await fableReading($)
  const model = upRewrite(hold.ownModel, reading.verdict, true)
  if (model === null) live.fableHold = null
  else await heldReading($)
  return { step: model === null ? e : { ...e, model }, reading }
}

// Order per step (j108 D3): up first, then j116's guard on the rewritten step. Either's failure: the step as it was.
// An up-rewritten step the guard takes down goes out as it came (M-1: the session's own model), never opus for it;
// one that came on Fable keeps the guard's opus.
export async function fableSteps($: EngineInterface, e: TurnStepInput): Promise<TurnStepInput> {
  const { step: up, reading } = await fableMain($, e)
  const step = await fableStep($, up, reading)
  return up !== e && !isFable(step.model) && !isFable(e.model) ? e : step
}

// j108 D3, review I2: in a held turn the main loop's `inherit` spawn would get its Fable: it starts on the session's
// own model, no verdict asked. A nested agent's spawn (parentAgentId set, I-1): its parent's model, j116 D4 as before.
// No model: the agent definition's own stands (its Fable steps pass j116's guard).
export const heldSpawn = (e: AgentSpawnInput): AgentSpawnInput =>
  live.fableHold !== null && e.model === 'inherit' && e.parentAgentId === undefined && !e.resume && !e.fork
    ? { ...e, model: live.fableHold.ownModel }
    : e

// M11: an agent that ended waits on no Agent call any more; its lines no call took go to the main loop (an Agent
// result naming no agent would lose them). A nested agent's line its parent agent's call took stays there (ruling).
export const fableAgentEnded = (id: string) => {
  live.fableForeground.delete(id)
  const lines = live.fableLines.get(id) ?? []
  live.fableLines.delete(id)
  if (lines.length > 0) live.fableLines.set(FABLE_MAIN, [...(live.fableLines.get(FABLE_MAIN) ?? []), ...lines])
}

export const fableQueue = (key: string, line: string) => live.fableLines.set(key, [...(live.fableLines.get(key) ?? []), line])
export const fableTake = (key: string): string[] => {
  const lines = live.fableLines.get(key) ?? []
  live.fableLines.delete(key)
  return lines
}

// I7: the lines as context the model reads after a tool's result (a PostToolUse hook's additionalContext): the main
// loop's on its next tool call; an agent's on the Agent call that started it, read by its parent. A refused call
// carries none: they wait. Cannot throw (it runs after `next`).
export const withFableLines = <R extends { deny?: unknown; context?: readonly string[] }>(e: { tool: string; agentId?: string }, result: R): R => {
  if (result.deny !== undefined) return result
  const lines: string[] = []
  if (e.tool === 'Agent') {
    const id = agentIdOf(result)
    if (id !== null) {
      live.fableForeground.delete(id) // finished, or it answered at its start: no longer waiting on this call
      lines.push(...fableTake(id))
    }
  }
  if (e.agentId === undefined) lines.push(...fableTake(FABLE_MAIN))
  return lines.length === 0 ? result : { ...result, context: [...(result.context ?? []), ...lines] }
}

// D3: a Fable step goes out on opus when the verdict says so. Its line goes where it is read soonest: a foreground
// agent's own Agent call (its parent reads that result), else the main loop (a background agent's call answered at
// its start).
async function fableStep($: EngineInterface, e: TurnStepInput, reading: FableReading | null = null): Promise<TurnStepInput> {
  if (!isFable(e.model)) return e
  const { outcome, line } = await fableJudge($, reading)
  if (line !== null) fableQueue(e.agentId !== undefined && live.fableForeground.has(e.agentId) ? e.agentId : FABLE_MAIN, line)
  return outcome === 'opus' ? { ...e, model: opusFor(e.model) } : e // M2: a context suffix carries over
}

// D4: a spawn naming Fable, or inheriting from a Fable parent, starts on opus when the verdict says so. No model: its
// steps decide (D3); so do a resume's (its model is fixed) and a fork's (it always inherits).
export async function fableSpawn($: EngineInterface, e: AgentSpawnInput): Promise<{ spawn: AgentSpawnInput; line: string | null }> {
  if (e.resume || e.fork) return { spawn: e, line: null }
  if (!isFable(e.model) && !(e.model === 'inherit' && isFable(e.parentModel))) return { spawn: e, line: null }
  const { outcome, line } = await fableJudge($)
  return { spawn: outcome === 'opus' ? { ...e, model: opusFor(isFable(e.model) ? e.model : e.parentModel) } : e, line }
}
