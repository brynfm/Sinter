// Which calls may move a session's job (spec "Stage 2"; sessions.py job --event-file decides, R15). Cheap and in
// process: a workflow skill's name, a plan script's name anywhere in a shell command, or one of the project's gate
// patterns (board --json `gates`). Pure; register.ts sends what passes.

// sessions_jobs.SKILL_STAGES's keys and SCRIPTS: tests/test_job_rules.py holds the lists equal.
export const MAPPED_SKILLS = ['brainstorming', 'writing-plans', 'executing-plans', 'subagent-driven-development', 'requesting-code-review', 'code-review', 'security-review']
export const PLAN_SCRIPTS = ['task-start', 'task-brief', 'task-done', 'review-package']
const RESULT_TEXT_MAX = 2048 // task-done prints its ledger line last (R31)

export type JobEvent = { kind: 'skill'; skill: string; args: string } | { kind: 'shell'; command: string; resultText?: string }

// `superpowers:brainstorming` -> `brainstorming`.
export const skillName = (name: string) => name.slice(name.lastIndexOf(':') + 1).trim()

// The board's gate patterns as regular expressions; one JavaScript cannot read is left out and named.
export const compileGates = (patterns: unknown): { gates: RegExp[]; bad: string[] } => {
  const gates: RegExp[] = []
  const bad: string[] = []
  for (const pattern of Array.isArray(patterns) ? patterns : []) {
    if (typeof pattern !== 'string') continue
    try {
      gates.push(new RegExp(pattern))
    } catch {
      bad.push(pattern)
    }
  }
  return { gates, bad }
}

type ToolCall = { tool: string; agentId?: string; skill?: unknown; args?: unknown; command?: unknown }

// A main-loop tool call's event, or null; a subagent's (agentId set) never.
export const toolEvent = (e: ToolCall, gates: RegExp[]): JobEvent | null => {
  if (e.agentId !== undefined) return null
  if (e.tool === 'Skill' && typeof e.skill === 'string' && MAPPED_SKILLS.includes(skillName(e.skill)))
    return { kind: 'skill', skill: e.skill, args: typeof e.args === 'string' ? e.args : '' }
  if ((e.tool === 'Bash' || e.tool === 'PowerShell') && typeof e.command === 'string') {
    const command = e.command
    if (PLAN_SCRIPTS.some(name => command.includes(name)) || gates.some(gate => gate.test(command))) return { kind: 'shell', command }
  }
  return null
}

// A typed slash command's event, or null; one a plugin ran is not the session's own act. No origin: not a plugin's (R16).
export const commandEvent = (e: { command: string; args: string; origin?: { kind: string } }): JobEvent | null =>
  e.origin?.kind !== 'plugin' && MAPPED_SKILLS.includes(skillName(e.command)) ? { kind: 'skill', skill: e.command, args: e.args } : null

// A call that ran: not refused, not failed.
export const answered = (result: { deny?: unknown; isError?: unknown }) => result.deny === undefined && result.isError !== true

// task-done's answer travels with its event: sessions.py looks for the ledger line in it.
export const withResult = (event: JobEvent, text: string | undefined): JobEvent =>
  event.kind === 'shell' && event.command.includes('task-done') ? { ...event, resultText: (text ?? '').slice(-RESULT_TEXT_MAX) } : event
