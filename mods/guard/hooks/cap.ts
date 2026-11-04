// The agent context cap (j296): a subagent cannot see its own context, and builders ran to 313k-335k against a
// 250k cap written in their briefs. Each model step reports usage; context = input + cache read + cache write +
// output, what the next request carries. Past WARN_FRACTION of the cap the agent's next tool result tells it its
// context, once per climb; at the cap every tool call is refused with what to do instead. The main loop is never
// capped or refused (autoCompactWindow governs it), but at MAIN_WARN_FRACTION of that window its next tool result
// says compaction is near (rewrite handoff.md), once per climb; the window = `autoCompactWindow` from
// `$.settings.read` (tokens), the one source, read once a session (the engine reads it only at start); unset -> off.
// Not read: env CLAUDE_CODE_AUTO_COMPACT_WINDOW or a per-model /autocompact override: the warning follows the
// top-level setting only. Nor is any loop capped whose spawn the guard did not see: the engine's own forks (memory,
// compaction) and a fork start at the session's whole context; agents running across a reload of this mod go
// uncapped. Default cap = the `agentContextCap` option (thousand tokens, 0 = off); a brief or a resume prompt
// overrides it with a `Context cap: Nk` line. Fails open: an error lets the call through.

import type { EngineInterface, On } from 'claude-code'

const WARN_FRACTION = 0.8
const MAIN_WARN_FRACTION = 0.9
// Smallest autoCompactWindow the engine accepts (plugin API: 100000 to 1000000): below this share of it the main loop
// cannot be near compaction, so the settings are not read.
const MIN_COMPACT_WINDOW = 100_000
const KEPT_AGENTS = 200
const CAP_LINE = /context cap:?\s*(\d+)\s*k\b/i
// How an agent delivers its report: never refused, or the report the refusal asks for is lost (live check
// 2026-10-18, agent a14702235e137ec71: four hand-backs refused). TaskStop: what stops its leftovers (leftovers.ts).
const NEVER_REFUSED = new Set(['SubagentHandback', 'TaskStop'])

type Agent = { capTokens?: number; context?: number; warned: boolean }

export const briefCap = (prompt: string): number | undefined => {
  const match = CAP_LINE.exec(prompt)
  return match ? Number(match[1]) * 1000 : undefined
}

const thousands = (tokens: number) => `${Math.round(tokens / 1000)}k`

// The main loop's compact window in tokens; undefined when unset or unreadable (feature off). The whole object is
// read and the key taken: the same answer whether or not the engine projects a one-key read.
const compactWindow = async ($: EngineInterface): Promise<number | undefined> => {
  try {
    const value = (await $.settings.read())['autoCompactWindow']
    return typeof value === 'number' && value >= MIN_COMPACT_WINDOW ? value : undefined
  } catch {
    return undefined
  }
}

export const registerCap = (on: On, defaultCapThousands: number) => {
  const agents = new Map<string, Agent>()
  const agentOf = (id: string) => {
    let agent = agents.get(id)
    if (!agent) {
      agent = { warned: false }
      agents.set(id, agent)
      if (agents.size > KEPT_AGENTS) agents.delete(agents.keys().next().value as string)
    }
    return agent
  }
  const main: { context?: number; warned: boolean } = { warned: false }
  // The session's compact window: one settings read, shared by every call after it.
  let compact: Promise<number | undefined> | undefined
  const capOf = (agent: Agent) => agent.capTokens ?? defaultCapThousands * 1000

  on('agent.spawn', async ($, e, next) => {
    const spawned = await next(e)
    const id = e.resume?.agentId ?? spawned.agentId
    if (id === undefined || e.fork || e.isTeammate) return spawned
    const agent = agentOf(id)
    agent.capTokens = briefCap(e.prompt) ?? agent.capTokens
    return spawned
  }).catch(($, e, next) => next(e))

  on('turn.step', async function* ($, e, next) {
    const response = yield* next(e)
    const usage = response.usage
    const agent = e.agentId === undefined ? undefined : agents.get(e.agentId)
    const context = usage
      ? usage.input_tokens + usage.cache_read_input_tokens + usage.cache_creation_input_tokens + usage.output_tokens
      : undefined
    if (e.agentId === undefined && context !== undefined) main.context = context
    if (agent && context !== undefined) {
      agent.context = context
      if (agent.context < capOf(agent) * WARN_FRACTION) agent.warned = false // compacted: warn again on the climb
    }
    return response
  })

  on('tool.call', async ($, e, next) => {
    if (e.agentId === undefined) {
      const context = main.context
      if (context === undefined || NEVER_REFUSED.has(e.tool)) return next(e)
      // Not near any window the engine allows: re-arm without reading the settings.
      const near = context >= MIN_COMPACT_WINDOW * MAIN_WARN_FRACTION
      const tokens = near ? await (compact ??= compactWindow($)) : undefined
      if (tokens === undefined || context < tokens * MAIN_WARN_FRACTION) {
        main.warned = false // compacted: warn again on the climb
        return next(e)
      }
      if (main.warned) return next(e)
      main.warned = true // before the call: calls made at once in one step get one note
      const ran = await next(e)
      if (ran.deny !== undefined) {
        main.warned = false // refused: the next call carries the note
        return ran
      }
      const note =
        `Context ${thousands(context)} of the ${thousands(tokens)} compact window: auto compaction is near. ` +
        'Rewrite handoff.md now (Compacting rule), so the post-compact note is current.'
      return { ...ran, context: [...(ran.context ?? []), note] }
    }
    const agent = agents.get(e.agentId)
    if (!agent || agent.context === undefined || capOf(agent) <= 0 || NEVER_REFUSED.has(e.tool)) return next(e)
    const cap = capOf(agent)
    const where = `${thousands(agent.context)} of your ${thousands(cap)} context cap`
    if (agent.context >= cap)
      return {
        deny:
          `Refused by the guard mod: you are at ${where}. No more work: deliver your report now, the way your ` +
          'brief or your tools say to: what is done (commits), what is left, where you stopped, and any file you ' +
          'changed and did not commit.',
      }
    if (agent.context < cap * WARN_FRACTION || agent.warned) return next(e)
    agent.warned = true // before the call: calls made at once in one step get one note
    const ran = await next(e)
    if (ran.deny !== undefined) {
      agent.warned = false // refused: the next call carries the note
      return ran
    }
    const note =
      `Context: ${where} (guard mod). Finish the step you are on, leave the tree building, commit, then report; ` +
      `from ${thousands(cap)} every tool call is refused.`
    return { ...ran, context: [...(ran.context ?? []), note] }
  }).catch(($, e, next) => next(e))
}
