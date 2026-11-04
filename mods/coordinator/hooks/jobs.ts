// Which calls may move a session's job (spec "Stage 2"; sessions.py job --event-file decides, R15). Cheap and in
// process: a workflow skill's name, a plan script's name anywhere in a shell command, or one of the project's gate
// patterns (board --json `gates`). Pure; register.ts sends what passes.

// sessions_jobs.SKILL_STAGES's keys and SCRIPTS: tests/test_job_rules.py holds the lists equal.
export const MAPPED_SKILLS = ['brainstorming', 'writing-plans', 'executing-plans', 'subagent-driven-development', 'requesting-code-review', 'code-review', 'security-review']
export const PLAN_SCRIPTS = ['task-start', 'task-brief', 'task-done', 'review-package']
const RESULT_TEXT_MAX = 2048 // task-done prints its ledger line last (R31)
// Job facts (OpenRig pick 3): a command that may show a commit, a push or a test run's total; sessions.py parses the
// command and its answer strictly, this only picks what to send. Its answer's head (git commit's `[branch hash]`) and
// tail (push ref lines, testing.py's total line), FACT_TEXT_MAX in all.
const FACT_COMMAND = /\bgit\b[\s\S]*\b(?:commit|push)\b|testing\.py/
const FACT_TEXT_MAX = 8192

export type JobEvent = { kind: 'skill'; skill: string; args: string }
  | { kind: 'shell'; command: string; resultText?: string; factsOnly?: boolean }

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

// A shell call that may show a job fact, as a facts-only event (never a stage move): a subagent's too (its work is the
// job's), a failed one too (a test run that failed exits 1); a refused one never ran: none.
export const factEvent = (e: ToolCall, result: { deny?: unknown }): JobEvent | null =>
  result.deny === undefined && (e.tool === 'Bash' || e.tool === 'PowerShell') && typeof e.command === 'string' && FACT_COMMAND.test(e.command)
    ? { kind: 'shell', command: e.command, factsOnly: true } : null

const headAndTail = (text: string): string =>
  text.length <= FACT_TEXT_MAX ? text : `${text.slice(0, FACT_TEXT_MAX / 2)}\n${text.slice(-FACT_TEXT_MAX / 2)}`

// task-done's answer travels with its event: sessions.py looks for the ledger line in it; a fact command's, for its
// facts (its tail keeps task-done's ledger line).
export const withResult = (event: JobEvent, text: string | undefined): JobEvent => {
  if (event.kind !== 'shell') return event
  if (FACT_COMMAND.test(event.command)) return { ...event, resultText: headAndTail(text ?? '') }
  return event.command.includes('task-done') ? { ...event, resultText: (text ?? '').slice(-RESULT_TEXT_MAX) } : event
}
