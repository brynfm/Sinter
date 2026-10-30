// The agent context cap (j296): a subagent cannot see its own context, and builders ran to 313k-335k against a
// 250k cap written in their briefs. Each model step reports usage; context = input + cache read + cache write +
// output, what the next request carries. Past WARN_FRACTION of the cap the agent's next tool result tells it its
// context, once per climb; at the cap every tool call is refused with what to do instead. The main loop is never
// capped (autoCompactWindow governs it), nor any loop whose spawn the guard did not see: the engine's own forks
// (memory, compaction) and a fork start at the session's whole context; agents running across a reload of this mod
// go uncapped. Default cap = the `agentContextCap` option (thousand tokens, 0 = off); a brief or a resume prompt
// overrides it with a `Context cap: Nk` line. Fails open: an error lets the call through.

import type { On } from 'claude-code'

const WARN_FRACTION = 0.8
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
    if (agent && usage) {
      agent.context = usage.input_tokens + usage.cache_read_input_tokens + usage.cache_creation_input_tokens + usage.output_tokens
      if (agent.context < capOf(agent) * WARN_FRACTION) agent.warned = false // compacted: warn again on the climb
    }
    return response
  })

  on('tool.call', async ($, e, next) => {
    const agent = e.agentId === undefined ? undefined : agents.get(e.agentId)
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
    const ran = await next(e)
    if (ran.deny !== undefined) return ran
    agent.warned = true
    const note =
      `Context: ${where} (guard mod). Finish the step you are on, leave the tree building, commit, then report; ` +
      `from ${thousands(cap)} every tool call is refused.`
    return { ...ran, context: [...(ran.context ?? []), note] }
  }).catch(($, e, next) => next(e))
}
