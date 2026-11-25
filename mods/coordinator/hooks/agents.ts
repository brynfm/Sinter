// The agents running in this session (the user, 2026-10-22): the board draws one box per agent under the session's
// bar. An agent counts from its turn's start to its end; the engine gives every start its end, an aborted run's too,
// so SILENT_MS only guards an end that never came.

export const SILENT_MS = 2 * 60 * 60_000

export type Running = Map<string, number> // agent id -> when last heard (ms)

export const agentStarted = (running: Running, id: string, now: number): void => {
  running.set(id, now)
}

// Its tool call: still at work.
export const agentHeard = (running: Running, id: string, now: number): void => {
  if (running.has(id)) running.set(id, now)
}

// Its model step: running, an id this load never saw start included (an agent in flight across a mod reload).
export const agentStepped = (running: Running, id: string, now: number): void => {
  running.set(id, now)
}

export const agentEnded = (running: Running, id: string): void => {
  running.delete(id)
}

// How many run now; one silent past SILENT_MS is dropped.
export const agentsRunning = (running: Running, now: number): number => {
  for (const [id, heard] of running) if (now - heard > SILENT_MS) running.delete(id)
  return running.size
}

// j775 D1, the helper desk: per agent, module memory (lost on a mod reload, as Running is): what it does, when this
// run started (a resume restarts it), its context at the last step, its cost over every step, resumes included;
// `listTried`: the agent list was asked for its description once (a miss is not asked again); j22: `model`, `effort`
// from its meta file, `metaAskedMs` when first asked, `metaDone` once read.
export type StepUsage = {
  input_tokens: number
  cache_read_input_tokens: number
  cache_creation_input_tokens: number
  output_tokens: number
}
export type DeskAgent = {
  description: string; runStartedMs: number | null; context: number | null; cost: number; listTried: boolean
  model?: string; effort?: string; metaAskedMs?: number; metaDone?: boolean
}
export type Desk = Map<string, DeskAgent>
export type DeskRow = {
  id: string; description: string; elapsedMs: number; context: number | null; cost: number; model?: string; effort?: string
}
// Model and effort as Claude Code wrote them at spawn; either may be missing.
export type AgentMeta = { model?: string; effort?: string }
// The conversation's total, in $.state (survives a reload): the last DESK_IDS_KEPT agent ids seen, each once.
export type DeskTotal = { ids: string[]; cost: number }

export const DESK_IDS_KEPT = 500
// A meta file not there yet is asked for this long (the spawn writes it; order against the turn's start not promised).
export const DESK_META_WAIT_MS = 60_000
// Records outlive an end (a resume adds to its cost); past this many, the oldest ended go.
export const DESK_RECORDS_KEPT = 100
// Input-equivalent tokens (docs/2026-10-24-capture-and-agent-cost.md): input 1, cache write 1.25, read 0.1, output 5.
// Source: INPUT_EQUIVALENT_WEIGHTS in skills/sessions/skill/sessions_tokens.py; change it there first, then here.
export const stepCost = (usage: StepUsage) => usage.input_tokens + 1.25 * usage.cache_creation_input_tokens
  + 0.1 * usage.cache_read_input_tokens + 5 * usage.output_tokens
// The context the next request carries (guard/hooks/cap.ts reads it the same way).
export const stepContext = (usage: StepUsage) => usage.input_tokens + usage.cache_read_input_tokens
  + usage.cache_creation_input_tokens + usage.output_tokens

const recordOf = (desk: Desk, id: string): DeskAgent => {
  let record = desk.get(id)
  if (record === undefined) {
    record = { description: '', runStartedMs: null, context: null, cost: 0, listTried: false }
    desk.set(id, record)
  }
  return record
}

// Its spawn, or a resume: the first non-empty description stands.
export const deskSpawned = (desk: Desk, id: string, description: string): void => {
  const record = recordOf(desk, id)
  if (!record.description) record.description = description.trim()
}

export const deskStarted = (desk: Desk, id: string, now: number): void => {
  recordOf(desk, id).runStartedMs = now
}

// The agent list's description, asked once: a miss stays a miss; a later spawn's description still stands.
export const deskListed = (desk: Desk, id: string, description: string): void => {
  deskSpawned(desk, id, description)
  recordOf(desk, id).listTried = true
}

const metaField = (value: unknown) => typeof value === 'string' && value.trim() ? value.trim() : undefined

// `<session>/subagents/agent-<id>.meta.json`, Claude Code's own: anything unexpected gives nothing, never an error.
export const agentMeta = (text: string): AgentMeta => {
  try {
    const value = JSON.parse(text) as Record<string, unknown> | null
    const model = metaField(value?.model)
    const effort = metaField(value?.effort)
    return { ...(model ? { model } : {}), ...(effort ? { effort } : {}) }
  } catch {
    return {}
  }
}

export const deskMetaDue = (desk: Desk, id: string, now: number): boolean => {
  const record = recordOf(desk, id)
  return !record.metaDone && now - (record.metaAskedMs ?? now) <= DESK_META_WAIT_MS
}

// An answer: the file's fields (done), or null for no file (asked again until the wait is over).
export const deskMetaRead = (desk: Desk, id: string, meta: AgentMeta | null, now: number): void => {
  const record = recordOf(desk, id)
  record.metaAskedMs ??= now
  if (meta === null) return
  Object.assign(record, meta, { metaDone: true })
}

// Its end: the record moves to the back; past DESK_RECORDS_KEPT the oldest not running go.
export const deskEnded = (desk: Desk, running: Running, id: string): void => {
  const record = desk.get(id)
  if (record === undefined) return
  desk.delete(id)
  desk.set(id, record)
  for (const old of desk.keys()) {
    if (desk.size <= DESK_RECORDS_KEPT) break
    if (!running.has(old)) desk.delete(old)
  }
}

// One model step: the context it carried; the cost it added, returned for the conversation total. A run whose start
// this load never saw (a mod reload) counts from its first step seen.
export const deskStepped = (desk: Desk, id: string, usage: StepUsage, now: number): number => {
  const record = recordOf(desk, id)
  record.runStartedMs ??= now
  const cost = stepCost(usage)
  record.context = stepContext(usage)
  record.cost += cost
  return cost
}

// A row per running agent, oldest run first; one with no record (start and steps unseen) counts from when heard.
export const deskRows = (running: Running, desk: Desk, now: number): DeskRow[] =>
  [...running].map(([id, heard]) => {
    const record = desk.get(id)
    const started = record?.runStartedMs ?? heard
    return { id, description: record?.description ?? '', elapsedMs: Math.max(0, now - started),
      context: record?.context ?? null, cost: record?.cost ?? 0, started,
      ...(record?.model ? { model: record.model } : {}), ...(record?.effort ? { effort: record.effort } : {}) }
  }).sort((a, b) => a.started - b.started).map(({ started, ...row }) => row)

// The total after `ids` were seen (moved to the end, so a working agent is never the one dropped) and `cost` added.
export const deskTotal = (prev: DeskTotal | undefined, ids: string[], cost: number): DeskTotal => {
  const seen = (prev?.ids ?? []).filter(id => !ids.includes(id))
  return { ids: [...seen, ...ids].slice(-DESK_IDS_KEPT), cost: (prev?.cost ?? 0) + cost }
}

// j71 spec 9: a new agent's brief names the session's current job on a `Job: j<id>` first line (rules/agents.md); a
// brief with a Job line keeps its own. JOB_LINE = the token reader's BRIEF_JOB (sessions_tokens_read.py): any case,
// the j optional, indented; a line either reads as a Job line, the other does too.
export const JOB_LINE = /^\s*Job:\s*j?(\d+)\b/im

export const hasJobLine = (prompt: string): boolean => JOB_LINE.test(prompt)

export const withJobLine = (prompt: string, job: number | null): string =>
  job === null || hasJobLine(prompt) ? prompt : `Job: j${job}\n${prompt}`

// j173 (SRE overload: retries that never stop feed the next outage): an agent's API-error stops, by id. At the
// AGENT_STOPS_MAX-th its session is told to report it stuck, not resume it again. Insertion order = age; past
// AGENT_STOPS_KEPT the oldest goes (a fresh count, never a wrong "stuck"). An end without an error clears it: stops
// across usage windows of an agent that then ran on never add up to "stuck" (review M3).
export const AGENT_STOPS_MAX = 3
export const AGENT_STOPS_KEPT = 100
export const agentStopped = (stops: Map<string, number>, id: string, failed = true): number => {
  if (!failed) {
    stops.delete(id)
    return 0
  }
  const count = (stops.get(id) ?? 0) + 1
  stops.delete(id)
  stops.set(id, count)
  for (const old of stops.keys()) {
    if (stops.size <= AGENT_STOPS_KEPT) break
    stops.delete(old)
  }
  return count
}
const ordinal = (n: number) => `${n}${n % 100 >= 11 && n % 100 <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] ?? 'th'}`

// j129: told to the agent's own session when the agent stopped on an API error (nothing else says it is gone).
export const agentFailedText = (id: string, description: string, at: string, stops = 1): string => {
  const agent = `Your agent ${description === '' ? '' : `"${description}" `}(${id}) stopped on an API error at ${at}`
  if (stops >= AGENT_STOPS_MAX)
    return `${agent}, its ${ordinal(stops)} stop. Do not resume it again: report it stuck ` +
      `(your status line's stuck, or tell the user), then carry on another way. (coordinator mod)`
  return `${agent}. ` +
    `If you were waiting on it, resume it now (SendMessage to ${id}; after a usage limit, wait for the reset), or carry on another way. (coordinator mod)`
}
