// The session pane beside the chat (j116, user 2026-10-16): this session's part of the board in more detail than
// its status line: what it does, what it waits on, its current job with history, its next list, requests, queued
// work, other open jobs and those closed today. A job row opens to its text, plan and every stage it passed.
// Pure: sessionview.ts runs `sessions.py here --json` and keeps the answer; register.ts keeps the open rows and
// draws the lines through `drawPane` (panedraw.tsx).

import type { DeskRow } from './agents.ts'
import type { BoardJob, Here } from './board.ts'

export const PANE = 'session'
export const PANE_TITLE = 'Session'
export const PANE_COMMAND = 'session-pane'
// Beside the board's data: Open terminal's ask, which the Sinter extension takes (sinter-extension/asks.ts, TerminalAsks).
export const TERMINAL_ASK = 'open-terminal.json'
// j161 Part 2: the coordinator's reopen ask {id, at} (extension claims it by unlink), and its record of sessions whose
// last reopen today did not start {id: local date}, which sessions.py reads (sessions_base REOPEN_FILE, REOPEN_FAILED_FILE).
export const REOPEN_ASK = 'reopen.json'
export const REOPEN_FAILED = 'reopen-failed.json'

export type Tone = 'heading' | 'plain' | 'dim' | 'warning'
// A job row's `head` (handle, stage, age) is its press target; the rest of `text` wraps under it (j271).
export type PaneLine = { text: string; tone: Tone; job?: number; head?: string; wrap?: boolean }
// j445: the closed group's row, pressed as a job row is (job ids are all positive). Closed by default, as the board's
// Earlier group: one row with a count; open, each closed task collapsed.
export const CLOSED_GROUP = -1

const MINUTE = 60_000
const JOB_TEXT_LINES = 15 // an open row's text: the head of a handover, enough to know it
const PLAN_CELLS = 10

const pad = (n: number) => String(n).padStart(2, '0')

// Local wall-clock time of a stamp; '' for one that does not parse.
export const clock = (stamp: string) => {
  const date = new Date(stamp)
  return Number.isNaN(date.getTime()) ? '' : `${pad(date.getHours())}:${pad(date.getMinutes())}`
}

// How long from one stamp to another, coarse: minutes, then hours, then days.
export const since = (from: string, to: string) => {
  const ms = Date.parse(to) - Date.parse(from)
  if (!Number.isFinite(ms)) return ''
  const minutes = Math.max(0, Math.round(ms / MINUTE))
  if (minutes < 60) return `${minutes} min`
  return minutes < 48 * 60 ? `${Math.round(minutes / 60)} h` : `${Math.round(minutes / (24 * 60))} d`
}

const stageOf = (job: BoardJob) => {
  if (job.closedAt !== null) return job.closedHow ?? 'closed'
  const plan = job.plan !== null && job.plan.total !== null ? ` ${job.plan.done}/${job.plan.total}` : ''
  return job.stage + plan
}

// Its project, `p1 (dropped)` once that project is dropped (projects spec P5), and held: after an open task.
const linkOf = (job: BoardJob) => {
  const project = job.project ? ` · ${job.project.handle}${job.project.closedHow ? ` (${job.project.closedHow})` : ''}` : ''
  return project + (job.held ? ' · held' : '')
}

const jobLine = (job: BoardJob, at: string, open: boolean): PaneLine => {
  const when = job.closedAt !== null ? clock(job.closedAt) : since(job.stageAt, at)
  const waiting = job.waiting ? ` · waiting on ${job.waiting}` : ''
  const from = job.from && job.origin !== 'next' ? ` · from ${job.from}` : ''
  const head = `${open ? '-' : '+'} ${job.handle} ${stageOf(job)} · ${when}`
  return { text: `${head}${linkOf(job)}${waiting}${from} · ${job.title}`, tone: job.waiting ? 'warning' : 'plain', job: job.id,
    head }
}

// The history in one line: each stage and when first reached; rows repeating a stage (a link, a note) collapse.
const historyLine = (job: BoardJob): PaneLine => ({
  text: `  ${job.history.filter((step, index, all) => index === 0 || all[index - 1].stage !== step.stage)
    .map(step => `${step.stage} ${clock(step.at)}`).join(' > ')}`,
  tone: 'dim', wrap: true,
})

// An open row: the whole title, where it came from, its plan, each stage with who moved it, and its text.
const jobDetail = (job: BoardJob): PaneLine[] => {
  const lines: PaneLine[] = [{ text: `  ${job.title}`, tone: 'plain', wrap: true }]
  if (job.from) lines.push({ text: `  from ${job.from} (${job.origin})`, tone: 'dim' })
  if (job.plan !== null) {
    const task = job.plan.task !== null ? `, task ${job.plan.task}` : ''
    lines.push({ text: `  plan ${job.plan.file}${task}`, tone: 'dim', wrap: true })
  }
  for (const step of job.history) {
    const note = step.note && step.note !== step.stage ? `: ${step.note}` : ''
    lines.push({ text: `  ${clock(step.at)} ${step.stage} (${step.by}${note})`, tone: 'dim', wrap: true })
  }
  const text = job.text.trim().split('\n')
  if (text[0] !== '') {
    for (const line of text.slice(0, JOB_TEXT_LINES)) lines.push({ text: `  ${line}`, tone: 'plain', wrap: true })
    if (text.length > JOB_TEXT_LINES) {
      lines.push({ text: `  ... ${text.length - JOB_TEXT_LINES} more lines: sessions.py job ${job.handle}`, tone: 'dim' })
    }
  }
  return lines
}

// j775 D2, the helper desk: the running agents' rows (agents.ts) and the conversation's total ($.state).
export type PaneDesk = { rows: DeskRow[]; agents: number; cost: number }

const tokens = (count: number) => {
  const thousands = Math.round(count / 1000)
  return thousands < 1000 ? `${thousands}k` : `${(count / 1_000_000).toFixed(1)}M`
}

const elapsed = (ms: number) => {
  const minutes = Math.floor(ms / MINUTE)
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`
}

// The Agents section, always there (the user, 2026-10-30: an absent section reads as a feature missing): a row per
// running agent, oldest first; the conversation's total, or that none ran.
export const deskLines = (desk: PaneDesk | null): PaneLine[] => {
  const lines: PaneLine[] = [{ text: '', tone: 'plain' }, { text: 'Agents', tone: 'heading' }]
  if (desk === null || (desk.agents === 0 && desk.rows.length === 0)) {
    lines.push({ text: 'None this conversation', tone: 'dim' })
    return lines
  }
  for (const row of desk.rows) {
    const context = row.context === null ? '' : ` · ${tokens(row.context)} context`
    const runsOn = [row.model, row.effort].filter(Boolean).join(' ') // j22: what is known of them
    lines.push({ text: `${row.description || 'agent'}${runsOn && ` · ${runsOn}`} · ${elapsed(row.elapsedMs)}${context} · cost ${tokens(row.cost)}`,
      tone: 'plain', wrap: true })
  }
  const count = desk.agents === 1 ? '1 agent' : `${desk.agents} agents`
  lines.push({ text: `${count} this conversation · cost ${tokens(desk.cost)}`, tone: 'dim', wrap: true })
  return lines
}

// 10 cells; a cell fills per whole tenth done, so only all tasks done fills the bar.
export const planBar = (done: number, total: number) => {
  const filled = total > 0 ? Math.min(PLAN_CELLS, Math.max(0, Math.floor((PLAN_CELLS * done) / total))) : 0
  return '▓'.repeat(filled) + '░'.repeat(PLAN_CELLS - filled)
}

const planLine = (job: BoardJob): PaneLine | null => job.plan === null || job.plan.total === null ? null
  : { text: `  Plan ${planBar(job.plan.done, job.plan.total)} ${job.plan.done}/${job.plan.total} tasks · ${job.stage}`,
    tone: 'plain' }

// `answered` (j145): an answered ask is the line's question: it waits on this session, never on the person.
const stuckLine = (stuck: string, kind: string | undefined, waitsOn: string | null, answered?: boolean): PaneLine | null => {
  if (!stuck) return null
  if (answered && (kind === 'user' || kind === undefined || kind === '')) return { text: `Answered: ${stuck}`, tone: 'plain', wrap: true }
  if (kind === 'user') return { text: `Waiting on you: ${stuck}`, tone: 'warning', wrap: true }
  if (kind === 'blocked') return { text: `Blocked: ${stuck}`, tone: 'warning', wrap: true }
  if (kind === 'session') return { text: `Waits on ${waitsOn ?? 'a session'}: ${stuck}`, tone: 'plain', wrap: true }
  return { text: `Stuck: ${stuck}`, tone: 'plain', wrap: true }
}

const dayLine = (here: Here): PaneLine | null => {
  const day = here.day
  if (day === null || !day.open) return here.isCoordinator ? { text: 'No day open', tone: 'dim' } : null
  const running = day.running ?? 0
  const total = day.total === null ? ', unlimited' : ` of ${day.total}` // j364: a total is a number or unlimited
  const paused = day.pausedUntil ? ` · paused until ${clock(day.pausedUntil)}${day.pauseReason ? ` (${day.pauseReason})` : ''}` : ''
  return { text: `Day (${day.mode}): ${day.started - running} done, ${running} running${total}${paused}`,
    tone: paused ? 'warning' : 'dim', wrap: true }
}

// The pane's lines, top to bottom. `opened`: the job rows the person opened; `error`: why the last read failed,
// shown above the data it kept; `desk`: this session's agents.
export const paneLines = (here: Here | null, opened: ReadonlySet<number>, error: string | null = null,
  desk: PaneDesk | null = null): PaneLine[] => {
  const lines: PaneLine[] = error === null ? [] : [{ text: `Not updated: ${error}`, tone: 'warning', wrap: true }]
  if (here === null) {
    return error === null ? [{ text: 'No session data yet: this fills in after the session\'s next turn.', tone: 'dim', wrap: true }] : lines
  }
  const session = here.session
  const status = session?.status ?? null
  const state = session === null ? here.coordinator?.state ?? ''
    : session.unverified ? 'unknown' : session.isBusy ? 'busy' : session.idleMinutes !== null ? `${session.state} ${session.idleMinutes} min` : session.state
  const role = here.isCoordinator && here.name !== 'coordinator' ? ' (coordinator)' : ''
  const mark = here.level === undefined ? '' : ` · L${here.level?.number ?? '–'}` // the board's marker; older data: none
  lines.push({ text: `${here.name ?? 'This session'}${role}${state ? ` · ${state}` : ''}${mark}`, tone: 'heading' })
  const day = dayLine(here)
  if (day !== null) lines.push(day)
  const park = session?.park // j55: absent (older sessions.py) or null: not parked
  if (park != null) {
    const end = park.until ? new Date(park.until) : null
    const date = end && Number.isFinite(end.getTime()) && end.toDateString() !== new Date(here.at).toDateString()
      ? `${end.getFullYear()}-${pad(end.getMonth() + 1)}-${pad(end.getDate())} ` : ''
    const until = park.until != null ? `, until ${date}${clock(park.until)}` : ''
    lines.push({ text: `Parked: ${park.reason} (by ${park.by} since ${clock(park.since)}${until})`, tone: 'warning', wrap: true })
  }
  if (session?.cleared) {
    lines.push({ text: `Cleared ${session.cleared.left} of ${session.cleared.count}: ${session.cleared.tasks}`, tone: 'dim', wrap: true })
  }
  if (status?.doing) lines.push({ text: `Doing: ${status.doing}`, tone: 'plain', wrap: true })
  const stuck = here.isCoordinator && here.coordinator !== null
    ? stuckLine(here.coordinator.stuck, here.coordinator.stuckKind, here.coordinator.waitsOn?.name ?? null, here.coordinator.stuckAnswered)
    : stuckLine(status?.stuck ?? '', status?.stuckKind, session?.waitsOn?.name ?? null, status?.stuckAnswered)
  if (stuck !== null) lines.push(stuck)
  const waitsOn = here.isCoordinator ? here.coordinator?.waitsOn ?? null : session?.waitsOn ?? null
  if (waitsOn !== null && stuck === null) {
    lines.push({ text: `Waits on ${waitsOn.name}: ${waitsOn.job} · since ${clock(waitsOn.since)}`, tone: 'plain', wrap: true })
  }
  lines.push(...deskLines(desk))

  const shown = new Set<number>()
  const section = (heading: string, jobs: BoardJob[], current = false) => {
    if (jobs.length === 0) return
    lines.push({ text: '', tone: 'plain' }, { text: heading, tone: 'heading' })
    for (const job of jobs) {
      shown.add(job.id)
      const open = opened.has(job.id)
      lines.push(jobLine(job, here.at, open))
      const plan = current ? planLine(job) : null
      if (plan !== null) lines.push(plan)
      if (open) lines.push(...jobDetail(job))
      else if (current) lines.push(historyLine(job))
    }
  }
  const byId = new Map(here.jobs.map(job => [job.id, job]))
  const isOpen = (job: BoardJob) => job.closedAt === null
  section('Current task', currentJobs(here), true)

  const next = status?.next ?? []
  const nextJobs = status?.nextJobs ?? []
  if (next.length > 0) {
    lines.push({ text: '', tone: 'plain' }, { text: 'Next', tone: 'heading' })
    next.forEach((text, index) => {
      const job = byId.get(nextJobs[index])
      if (job === undefined || shown.has(job.id)) {
        lines.push({ text: `  ${text}`, tone: 'plain', wrap: true })
        return
      }
      shown.add(job.id)
      const open = opened.has(job.id)
      lines.push(jobLine(job, here.at, open))
      if (open) lines.push(...jobDetail(job))
    })
  }
  const rest = (test: (job: BoardJob) => boolean) => here.jobs.filter(job => isOpen(job) && !shown.has(job.id) && test(job))
  section('Requests', rest(job => job.origin === 'handover'))
  section('Queued by the coordinator', rest(job => job.origin === 'queued'))
  section('Other open tasks', rest(() => true))
  const closed = here.jobs.filter(job => !isOpen(job))
  if (closed.length > 0) {
    const open = opened.has(CLOSED_GROUP)
    const head = `${open ? '-' : '+'} Closed today (${closed.length})`
    lines.push({ text: '', tone: 'plain' }, { text: head, tone: 'heading', job: CLOSED_GROUP, head })
    for (const job of open ? closed : []) {
      lines.push(jobLine(job, here.at, opened.has(job.id)))
      if (opened.has(job.id)) lines.push(...jobDetail(job))
    }
  }
  lines.push({ text: '', tone: 'plain' }, { text: `Updated ${clock(here.at)}`, tone: 'dim' })
  return lines
}

// Why a `here --json` read gave no data, in one line: its exit and the last line of its errors; an older
// sessions.py (no --json) says how to bring it up to date.
export const paneReadError = (ran: { exitCode: number; stderr: string }) => {
  if (ran.exitCode === 0) return 'here --json printed no JSON'
  const said = ran.stderr.trim().split('\n').at(-1)?.trim().slice(0, 200) ?? ''
  const older = said.includes('unrecognized arguments') ? ' (sessions.py is older than the mod: run sinter.py install --harness claude)' : ''
  return `here --json exit ${ran.exitCode}${said ? `: ${said}` : ''}${older}`
}

// The session the pane shows, as the board names it: a coordinator's row is the board's coordinator.
export const paneSessionId = (here: Here | null) => here?.session?.id ?? here?.coordinator?.id ?? null

// The session's current job: open and current (the pane's Current task; a new agent's Job line, j71).
export const currentJobs = (here: Here): BoardJob[] => here.jobs.filter(job => job.current && job.closedAt === null)

// `here --json`'s answer: the data, null outside a set-up project, undefined for anything that is not JSON.
export const parseHere = (text: string): Here | null | undefined => {
  try {
    const value: unknown = JSON.parse(text)
    return value === null || (typeof value === 'object' && !Array.isArray(value)) ? value as Here | null : undefined
  } catch {
    return undefined
  }
}
