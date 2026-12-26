// This session's agents, engine side (agents.ts holds the logic): the running count saved for the board, the helper
// desk's conversation total and redraw, an agent's model and effort from its meta file, the brief's Job line, the
// pane's Agents section.

import type { AgentSpawnInput, EngineInterface } from 'claude-code'
import {
  agentMeta, agentsRunning, deskListed, deskMetaDue, deskMetaRead, deskRows, deskTotal, hasJobLine, withJobLine,
} from './agents.ts'
import { live, MIN, note } from './live.ts'
import { currentJobs, PANE, type PaneDesk, parseHere } from './pane.ts'
import { configFolder, EVENT_TIMEOUT_MS, projectRoot, readPid, runSessions } from './run.ts'

// Every session of a set-up project: its running agents, saved through `sessions.py agents` AGENTS_SETTLE_MS after a
// change (a burst of starts is one run), only when the count moved; sessions.db changes, so the board follows. A count
// left too high keeps this chat's place, a silent coordinator's seat too: so every look (register.ts lookAround) asks
// again. That saves an agent dropped as silent, and tries a failed save again after AGENTS_RETRY_MS.
const AGENTS_SETTLE_MS = 1_000
const AGENTS_RETRY_MS = MIN

export function reportAgents($: EngineInterface) {
  if (live.agentsQueued) return
  live.agentsQueued = true
  $.clock.after(AGENTS_SETTLE_MS, () => {
    live.agentsQueued = false
    live.agentsChain = live.agentsChain.then(async () => {
      live.agentsSaving = true
      await saveAgents($)
    }).catch(() => {}).finally(() => {
      live.agentsSaving = false
    })
  })
}

// Nothing for a chat that never had an agent: its first save would give an empty tab a row. Nor while a save runs: the
// looks would queue up behind one that hangs, and the next look asks again.
export function agentsLook($: EngineInterface) {
  if (live.agentsSaving) return
  if (live.agents.size > 0 || live.agentsSaved !== null || live.agentsRetryMs > 0) reportAgents($)
}

async function saveAgents($: EngineInterface) {
  const now = await $.clock.now()
  const running = agentsRunning(live.agents, now)
  if (running === live.agentsSaved || now < live.agentsRetryMs) return
  const root = await projectRoot($)
  if (!(await $.fs.exists(`${root}/.claude/rules/sessions.md`))) return
  let failed: string
  try {
    await readPid($)
    const ran = await runSessions($, ['agents', '--running', String(running)])
    if (ran.exitCode === 0) {
      live.agentsSaved = running
      live.agentsRetryMs = 0
      return
    }
    failed = `(exit ${ran.exitCode}): ${(ran.stdout + ran.stderr).trim().slice(0, 160)}`
  } catch (error) {
    failed = `: ${String(error).slice(0, 160)}`
  }
  const isFirst = live.agentsRetryMs === 0 // noted once until a save works: the log is short
  live.agentsSaved = null // a run that timed out may have saved
  live.agentsRetryMs = (await $.clock.now()) + AGENTS_RETRY_MS // `now` is from before the run, which may take as long
  if (isFirst) await note($, `agents failed ${failed}`)
}

// j775 D1, the helper desk's conversation total, in $.state: the pane reads it while drawing, so a write redraws it.
// Written at an agent's start and end; for its steps at most once per DESK_WRITE_MS (the throttle gates the write).
const DESK_STATE = { plugin: 'coordinator', key: 'desk' } as const
const DESK_WRITE_MS = 5_000
const DESK_TICK_MS = 30_000 // while an agent runs: its elapsed time moves

export function deskSeen($: EngineInterface, id: string, cost: number, now: number, force: boolean) {
  const pending = live.deskPending
  if (!pending.ids.includes(id)) pending.ids.push(id)
  pending.cost += cost
  const due = live.deskWrittenMs + DESK_WRITE_MS
  if (force || now >= due) return writeDesk($, now)
  if (live.deskQueued) return
  live.deskQueued = true
  $.clock.after(due - now, async () => {
    live.deskQueued = false
    try {
      writeDesk($, await $.clock.now())
    } catch (error) {
      await note($, `desk total not saved: ${String(error).slice(0, 120)}`).catch(() => {})
    }
  })
}

function writeDesk($: EngineInterface, now: number) {
  const { ids, cost } = live.deskPending
  if (ids.length === 0 && cost === 0) return
  live.deskPending = { ids: [], cost: 0 }
  live.deskWrittenMs = now
  live.deskChain = live.deskChain.then(async () => {
    const { value } = await $.state.get(DESK_STATE)
    await $.state.set(DESK_STATE, deskTotal(value, ids, cost))
  }).catch(error => note($, `desk total not saved: ${String(error).slice(0, 120)}`).catch(() => {}))
}

// While an agent runs and the pane is placed, a redraw every DESK_TICK_MS; never refreshStatusLine (a Python run).
export function deskTick($: EngineInterface) {
  if (live.deskTicking) return
  live.deskTicking = true
  $.clock.after(DESK_TICK_MS, async () => {
    live.deskTicking = false
    try {
      if (agentsRunning(live.agents, await $.clock.now()) === 0) return
      if ((await $.ui.panes()).some(open => open.id === PANE && open.isPlaced)) $.ui.invalidate('ui.render')
      deskTick($)
    } catch (error) {
      await note($, `desk redraw failed: ${String(error).slice(0, 120)}`).catch(() => {})
    }
  })
}

// The folder under `projects` holding this session's agents; found by looking, the naming is Claude Code's own (as
// sessions.py find_transcript). Kept across /clear: the project stays.
async function deskProjectFolder($: EngineInterface, session: string) {
  if (live.deskProjectFolder !== null) return live.deskProjectFolder
  const projects = `${await configFolder($)}/projects`
  for (const entry of await $.fs.list(projects)) {
    if (entry.kind === 'file') continue
    const folder = `${projects}/${entry.name}`
    if (await $.fs.exists(`${folder}/${session}/subagents`)) return (live.deskProjectFolder = folder)
  }
  return null
}

// j22: model and effort from the agent's meta file (the agent.spawn event has `model`, no `effort`). Read only, by this
// one path; a miss or failure leaves the row as it is.
async function agentMetaFile($: EngineInterface, id: string) {
  try {
    const session = await $.session.id()
    const folder = await deskProjectFolder($, session)
    return folder === null ? null : agentMeta(await $.fs.read(`${folder}/${session}/subagents/agent-${id}.meta.json`))
  } catch {
    return null // Not there, or not readable: the caller asks again.
  }
}

async function deskMetaFill($: EngineInterface, id: string, now: number) {
  if (!deskMetaDue(live.desk, id, now)) return
  deskMetaRead(live.desk, id, await agentMetaFile($, id), now)
}

// j71 spec 9: a new agent's brief names the session's current job, as `here --json` gives it to the pane. Unchanged:
// a resume (its content is fixed), fork, teammate or workflow agent; a brief with its own Job line; no sessions set-up;
// no current job; any failure. One run per spawn it changes, before the spawn: a failure never holds it. Cost: one
// here --json, 375-389 ms (measured 2026-11-12, home machine), per new agent of a fan-out; the pane's last answer is
// not used, as it can name the job before a `go` the session just ran.
export async function withCurrentJob($: EngineInterface, e: AgentSpawnInput): Promise<AgentSpawnInput> {
  try {
    if (e.resume || e.fork || e.isTeammate || e.workflow || hasJobLine(e.prompt)) return e
    if (!(await $.fs.exists(`${await projectRoot($)}/.claude/rules/sessions.md`))) return e
    const ran = await runSessions($, ['here', '--json'], EVENT_TIMEOUT_MS)
    const here = ran.exitCode === 0 ? parseHere(ran.stdout) : null
    const job = here ? currentJobs(here)[0]?.id ?? null : null
    return job === null ? e : { ...e, prompt: withJobLine(e.prompt, job) }
  } catch (error) {
    await note($, `job line not added: ${String(error).slice(0, 120)}`).catch(() => {})
    return e
  }
}

// j25: the roadmap's difficulty. An agent's first step with a readable meta file reports to the session's current
// job, once per agent per mod load; no session step, nothing awaited by the step (a resume repeating it is harmless:
// the job keeps the strongest).
export async function jobLevelSeen($: EngineInterface, id: string) {
  if (live.levelSent.has(id)) return
  live.levelSent.add(id)
  const meta = await agentMetaFile($, id)
  if (!meta?.model) {
    live.levelSent.delete(id)
    return
  }
  await runSessions($, ['job', '--agent-seen', [meta.model, meta.effort].filter(Boolean).join(' ')], EVENT_TIMEOUT_MS)
}

// The pane's Agents section: rows from module memory, the total from $.state (read here: its writes redraw). A
// description no spawn gave comes from the agent list, asked once per agent, else the pane reads `agent`. The total
// counts at least the rows (a write not landed yet). Any failure: no section.
export async function paneDesk($: EngineInterface): Promise<PaneDesk | null> {
  try {
    const { value } = await $.state.get(DESK_STATE)
    const now = await $.clock.now()
    for (const id of live.agents.keys()) await deskMetaFill($, id, now)
    const rows = deskRows(live.agents, live.desk, now)
    const unlisted = rows.filter(row => !row.description && !live.desk.get(row.id)?.listTried)
    if (unlisted.length > 0) {
      const listed = await $.agent.list().catch(() => [])
      for (const row of unlisted) {
        row.description = listed.find(agent => agent.id === row.id)?.description ?? ''
        deskListed(live.desk, row.id, row.description)
      }
    }
    return { rows, agents: Math.max(value?.ids.length ?? 0, rows.length), cost: value?.cost ?? 0 }
  } catch {
    return null
  }
}
