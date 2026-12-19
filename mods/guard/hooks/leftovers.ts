// Background commands an agent leaves behind (CIDE #23, 2026-10-30). Three `find /` runs moved to the background at
// their timeout and ran 3-4 h after their agents had reported. An agent's hand-back ends it: what it left running
// then has no reader. Not at a turn's end: an agent that answered may be waiting on its own test run (probe
// 2026-10-30: the harness holds it "waiting", and it reports when the run ends). Stops by task id through TaskStop,
// so it can only reach what that agent started, process tree included (probe: main loop stopped an agent's task, its
// children went too). Live 2026-10-30, headless, background agent, ping count after its report: guard on 1 -> 0, off
// 1 -> 1. A session's end needs no hook: the harness stops its background commands (same runs: none left after exit).
// A foreground agent's are gone at its report either way. What this never saw (a reload of this mod, an agent with no
// hand-back) and the main loop's own: `sessions.py strays`. Fails open: a failed stop changes nothing the agent reads.

import type { EngineInterface, On } from 'claude-code'
import { SHELL_TOOLS } from './shell.ts'

const KEPT_OWNERS = 200

type Tasks = Map<string, Set<string>> // agent id -> its background task ids

const stopOwner = async ($: EngineInterface, tasks: Tasks, owner: string) => {
  const held = tasks.get(owner)
  if (!held) return
  tasks.delete(owner)
  for (const task of held) await $.tool.call({ tool: 'TaskStop', task_id: task } as never).catch(() => undefined)
}

// turnEnded: another part's listener on the one `turn.complete` hook the kit allows (owner.ts, j296 D1).
export const registerLeftovers = (on: On, turnEnded: (agentId: string | undefined) => void = () => {}) => {
  const tasks: Tasks = new Map()

  for (const { tool } of SHELL_TOOLS) {
    on('tool.call', { tool }, async ($, e, next) => {
      const ran = await next(e)
      const result = ran.result as { backgroundTaskId?: string; taskId?: string } | undefined
      const task = result?.backgroundTaskId ?? (tool === 'Monitor' ? result?.taskId : undefined) // Monitor: its watch
      if (task === undefined || e.agentId === undefined) return ran
      const held = tasks.get(e.agentId) ?? new Set<string>()
      held.add(task)
      tasks.set(e.agentId, held)
      if (tasks.size > KEPT_OWNERS) tasks.delete(tasks.keys().next().value as string)
      return ran
    }).catch(($, e, next) => next(e))
  }

  on('tool.call', { tool: 'SubagentHandback' as never }, async ($, e, next) => {
    const ran = await next(e)
    if (e.agentId !== undefined && ran.deny === undefined) await stopOwner($, tasks, e.agentId)
    return ran
  }).catch(($, e, next) => next(e))

  on('turn.complete', async ($, e, next) => {
    turnEnded(e.agentId)
    if (e.agentId !== undefined && e.reason !== 'answer') await stopOwner($, tasks, e.agentId)
    return next(e)
  }).catch(($, e, next) => next(e))
}
