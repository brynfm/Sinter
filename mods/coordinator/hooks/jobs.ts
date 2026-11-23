// Which calls may move a session's job (spec "Stage 2"; sessions.py job --event-file decides, R15). Cheap and in
// process: a workflow skill's name, a plan script's name anywhere in a shell command, or one of the project's gate
// patterns (board --json `gates`). Pure; register.ts sends what passes.

import { isShellTool } from './sessionstool.ts'

// sessions_jobs.SKILL_STAGES's keys and SCRIPTS: tests/test_job_rules.py holds the lists equal.
export const MAPPED_SKILLS = ['brainstorming', 'writing-plans', 'executing-plans', 'subagent-driven-development', 'requesting-code-review', 'code-review', 'security-review']
export const PLAN_SCRIPTS = ['task-start', 'task-brief', 'task-done', 'review-package']
const RESULT_TEXT_MAX = 2048 // task-done prints its ledger line last (R31)
// Job facts (OpenRig pick 3): a command that may show a commit, a push or a test run's total; sessions.py parses the
// command and its answer strictly, this only picks what to send (each one sent holds its call ~0.3 s): `git [options]
// commit|push` or a Python's `testing.py run` as a command, at the start or after `;`, `&`, `|`, `(` or a new line.
// Its answer's head (git commit's `[branch hash]`) and tail (push ref lines, testing.py's total line), FACT_TEXT_MAX in all.
const GIT_FACT = /(?:^|[;&|(\n])[ \t]*(?:[^\s;&|]*[\\/])?git(?:\.exe)?(?:[ \t]+(?:-[Cc][ \t]+\S+|-\S+))*[ \t]+(?:commit|push)\b/
const TEST_FACT = /(?:^|[;&|(\n])[ \t]*(?:(?:[^\s;&|]*[\\/])?(?:py|python[0-9.]*)(?:\.exe)?(?:[ \t]+-\S+)*[ \t]+)?["']?[^\s;&|"']*testing\.py["']?[ \t]+run\b/
export const factCommand = (command: string): boolean => GIT_FACT.test(command) || TEST_FACT.test(command)
// j161 4c: a commit's answer, `[branch hash] subject` (`[main (root-commit) hash]` too), its subject ending `(jN)`.
const GIT_COMMIT = /(?:^|[;&|(\n])[ \t]*(?:[^\s;&|]*[\\/])?git(?:\.exe)?(?:[ \t]+(?:-[Cc][ \t]+\S+|-\S+))*[ \t]+commit\b/
const COMMIT_ANSWER = /^\[[^\]\n]*? ([0-9a-f]{7,40})\] (.*)$/m
const JOB_SUBJECT = /\(j([0-9]+)\)[ \t]*$/
// What the stage rules call finished work (sessions_work.FINISHED_STAGES).
const FINISHED_STAGES = ['review', 'gates']

// A `git commit` call's new commit, when its subject ends `(jN)`: its hash and job; else null.
export const committedJob = (command: string, text: string | undefined): { hash: string; job: number } | null => {
  if (!GIT_COMMIT.test(command)) return null
  const answer = COMMIT_ANSWER.exec(text ?? '')
  const job = answer === null ? null : JOB_SUBJECT.exec(answer[2])
  return answer === null || job === null ? null : { hash: answer[1], job: Number(job[1]) }
}

// When a job last reached review or gates and stayed there (ms), as sessions_work._reached_finish reads its history;
// null while its stage is neither: a job sent back to build is not finished.
export const finishReachedAt = (job: { stage: string; history?: { stage: string; at: string }[] }): number | null => {
  if (!FINISHED_STAGES.includes(job.stage)) return null
  let reached: number | null = null
  for (const row of [...(job.history ?? [])].reverse()) {
    if (!FINISHED_STAGES.includes(row.stage)) break
    const at = Date.parse(row.at)
    reached = Number.isFinite(at) ? at : reached
  }
  return reached
}
const FACT_TEXT_MAX = 8192

export type JobEvent = { kind: 'skill'; skill: string; args: string }
  | { kind: 'shell'; command: string; resultText?: string; factsOnly?: boolean; startedAt?: number }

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
  if (isShellTool(e.tool) && typeof e.command === 'string') {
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
  result.deny === undefined && isShellTool(e.tool) && typeof e.command === 'string' && factCommand(e.command)
    ? { kind: 'shell', command: e.command, factsOnly: true } : null

const headAndTail = (text: string): string =>
  text.length <= FACT_TEXT_MAX ? text : `${text.slice(0, FACT_TEXT_MAX / 2)}\n${text.slice(-FACT_TEXT_MAX / 2)}`

// task-done's answer travels with its event: sessions.py looks for the ledger line in it; a fact command's, for its
// facts (its tail keeps task-done's ledger line), with when the call started (`startedAt`, ms): a test run redirected
// to a file is read from it only when the file is no older.
export const withResult = (event: JobEvent, text: string | undefined, startedAt?: number): JobEvent => {
  if (event.kind !== 'shell') return event
  if (factCommand(event.command))
    return { ...event, resultText: headAndTail(text ?? ''), ...(startedAt !== undefined ? { startedAt } : {}) }
  return event.command.includes('task-done') ? { ...event, resultText: (text ?? '').slice(-RESULT_TEXT_MAX) } : event
}
