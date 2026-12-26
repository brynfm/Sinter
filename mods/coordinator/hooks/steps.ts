// The tick's steps, each in its own short timer callback. Run order = register.ts STEP_NAMES (runStep calls by index),
// not file order: agreement, enginePid, tidy, tokens, cycle.ts's tick (the day roll), register.ts's board read, live.json, the budget,
// the Fable reading, the page, heavy, think (decide), notify, nudge, wake, remember, publish (the dashboard's data).

import type { EngineInterface } from 'claude-code'
import { type Advance, digestText } from './advance.ts'
import { type Board, type DashboardData, dataScript, type Notice } from './board.ts'
import type { Cycle } from './cycle.ts'
import {
  closeAsked, closeChoice, closedNews, decide, type Decision, freshMemory, type Memory, NEWS_KEPT, reopenChoice,
  reopenWritten, TICK_MS, type Toast, wakePrompt,
} from './decide.ts'
import { fableReadEvery } from './fable.ts'
import { FABLE_READ_MS, startFableReading } from './fableguard.ts'
import { BUSY_EXPIRES_MS, isIdle, submitOwn } from './idle.ts'
import { type BeforeWake, flushLog, iso, live, MIN, note, tidyLogs } from './live.ts'
import { PANE_COMMAND, REOPEN_ASK, REOPEN_FAILED } from './pane.ts'
import { clearCarried, readHeld } from './routinedone.ts'
import { writeOwn } from './ownfolder.ts'
import { projectRoot, python, type Ran, readPid, runSessions, sessionsScript } from './run.ts'
import { screenShareOn } from './screenshareflag.ts'
import { SESSIONS_TOOL_SPEC } from './sessionstool.ts'
import { headless, showToast } from './showtoast.ts'
import { isRunning, psNames, tasklistNames } from './toast.ts'
import { type Reading, readingFrom, usageNow, type Usages } from './usage.ts'
import { logWake } from './wakelog.ts'

const LIVE_GRACE_MS = 15 * MIN // a load this young keeps live.json's rows not yet back on the board
const LIVE_KEEP_MS = 24 * 60 * MIN // a kept row no older than this (restore's RESTORE_STALE): a weekend-old row never looks fresh
const LIVE_LIST_MS = 10 * MIN // live.json re-stamped this often unchanged: an older stamp = the coordinator stopped
const LIVE_AHEAD_MS = 5 * MIN // a kept row stamped further ahead is dropped: a future `at` would stay fresh (final I2)
// A full session id: restore hands kept ids to code.cmd, and cmd.exe runs `&` `|` `^` `%` in one (final I2).
const SESSION_ID = /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/
const AGREEMENT_RECHECK_MS = 30 * MIN

const PAGE_FILES = ['index.html', 'style.css', 'app.js']

const NOTICES_KEPT = 20
const TIDY_EVERY_MS = 24 * 60 * MIN
const TIDY_KEY = 'tidy' // in $.store, shared by every session on this machine: one tidy a day between them

const BACKUP_KEY = 'backup:' // + the project root, in $.store: one backup a day per project, between its sessions
const SNAPSHOT_KEY = 'snapshot:' // + the project root, likewise: one export snapshot a day per project (j201)
const TOKENS_EVERY_MS = 60 * MIN
const BUDGET_NOTE_MS = 60 * MIN // a failed budget run (a damaged registry exits 2) retries each tick; its note does not
const TOKENS_KEY = 'tokens' // in $.store, machine-wide as the token store is: one scan start an hour between sessions

const FINISHED_KEY = 'finished' // j161 4c: {[sessionId]: commit hash told}
const FINISHED_KEPT = 100 // sessions remembered: the newest

const PROGRAMS_TIMEOUT_MS = 15_000

export type Tick = {
  board?: Board
  error?: string
  heavy?: boolean // a heavy program runs
  usage?: Usages
  reading?: Reading
  decision?: Decision
  advance?: Advance | null // this tick's `sessions.py advance --json`; absent: not run
  placeChanges?: number // live.placeChanges as the board was read: the reopen choice's places are as of then
  cycle?: Cycle // this tick's `sessions.py tick --json`; absent: the separate commands ran
  memoryKey?: string
  before?: Omit<BeforeWake, 'news'> // the memory a wake changes, as loaded before decide (F4)
  notices?: Notice[]
}
// A step returns nothing to go on, or how long until the next tick to stop this one there.
export type Step = ($: EngineInterface, tick: Tick) => Promise<number | undefined>

export async function agreement($: EngineInterface, _tick: Tick): Promise<number | undefined> {
  const found = await $.fs.exists(`${await projectRoot($)}/.claude/rules/sessions.md`)
  if (found && live.agreed === false && !live.toolRegistered) registerSessionsTool($) // j159: set up since this session started; j164: once
  live.agreed = found
  return found ? undefined : AGREEMENT_RECHECK_MS
}

export async function enginePid($: EngineInterface, _tick: Tick): Promise<number | undefined> {
  await readPid($)
  return undefined
}

// Once a day per project, by any of its sessions: `sessions.py <command>`, its result line in the note. `backup`
// copies the database to session-roles/backup/ (seven kept); `snapshot` writes the export file and checks it
// (export.md, Snapshot file). Marked before it runs, so a failing run waits a day. Never stops the tick.
async function dailyProjectStep($: EngineInterface, prefix: string, command: string) {
  const root = await projectRoot($)
  const key = `${prefix}${root}`
  const now = await $.clock.now()
  const mark = (await $.store.get(key)) as { at: number } | undefined
  if (mark && now - mark.at < TIDY_EVERY_MS) return
  await $.store.set(key, { at: now })
  try {
    const ran = await runSessions($, [command])
    const output = ran.exitCode === 0 ? ran.stdout : ran.stdout + ran.stderr // a failure's reason may be on stderr (argparse)
    const said = output.trim().split('\n').join(' ').slice(0, 200)
    await note($, ran.exitCode === 0 ? `${command}: ${said}` : `${command} failed (exit ${ran.exitCode}): ${said}`)
  } catch (error) {
    await note($, `${command} failed: ${String(error).slice(0, 160)}`)
  }
}

// Once a day, between all sessions on this machine: subagent transcripts past `subagentDays` deleted, Claude Code's
// conversation retention set to `conversationDays` (sessions.py tidy). Marked before it runs, so a failing tidy
// waits a day; a changed setting runs it at once. Never stops the tick: the board matters more. The project's
// daily backup runs first, then its export snapshot.
export async function tidy($: EngineInterface, _tick: Tick): Promise<number | undefined> {
  flushLog($)
  await dailyProjectStep($, BACKUP_KEY, 'backup')
  await dailyProjectStep($, SNAPSHOT_KEY, 'snapshot')
  const now = await $.clock.now()
  tidyLogs($, now)
  const { subagentDays, conversationDays } = live.keep
  const mark = (await $.store.get(TIDY_KEY)) as { at: number; subagentDays: number; conversationDays: number } | undefined
  const same = mark && mark.subagentDays === subagentDays && mark.conversationDays === conversationDays
  if (same && now - mark.at < TIDY_EVERY_MS) return undefined
  await $.store.set(TIDY_KEY, { at: now, subagentDays, conversationDays })
  try {
    const argv = [python(), await sessionsScript($), 'tidy', '--subagent-days', String(subagentDays),
      '--conversation-days', String(conversationDays)]
    const ran = await $.process.run(argv, { cwd: await projectRoot($), env: { SINTER_CALLER: 'mod' }, timeoutMs: 120_000 })
    const said = ran.stdout.trim().split('\n').join(' ').slice(0, 200)
    await note($, ran.exitCode === 0 ? `tidy: ${said}` : `tidy failed (exit ${ran.exitCode}): ${said}`)
  } catch (error) {
    await note($, `tidy failed: ${String(error).slice(0, 160)}`)
  }
  return undefined
}

// Once an hour, between all sessions on this machine: `sessions.py tokens --update --detach` starts the token scan as
// its own console-less, low-priority process and returns at once; the scan itself skips a fresh store or a busy
// machine. Marked before it runs, so a failing start waits an hour. A failure is noted, never stops the tick.
export async function tokens($: EngineInterface, _tick: Tick): Promise<number | undefined> {
  const now = await $.clock.now()
  const mark = (await $.store.get(TOKENS_KEY)) as { at: number } | undefined
  if (mark && now - mark.at < TOKENS_EVERY_MS) return undefined
  await $.store.set(TOKENS_KEY, { at: now })
  try {
    const ran = await runSessions($, ['tokens', '--update', '--detach', '--if-older', '60', '--quiet'])
    const said = ran.stdout.trim().split('\n').join(' ').slice(0, 200)
    if (ran.exitCode !== 0) await note($, `tokens failed (exit ${ran.exitCode}): ${said}`)
  } catch (error) {
    await note($, `tokens failed: ${String(error).slice(0, 160)}`)
  }
  return undefined
}

// The usage budget (spec B3): a reading on the board newer than the ledger's goes to `sessions.py budget`, which
// counts today's share of the week; spent, decide tells the user and the coordinator once, and nothing pauses (j275).
// After the board (it carries the reading, R9): its write changes sessions.db, so the next beat shows the spend. A
// failed run is tried again next tick.
const readUsage = (tick: Tick): Reading | null => readingFrom(tick.board?.usage)

export async function budget($: EngineInterface, tick: Tick): Promise<number | undefined> {
  if (!live.dashboard) return undefined // the coordinator's alone (spec J6)
  const reading = readUsage(tick)
  if (reading === null) return undefined
  tick.reading = reading
  const at = Date.parse(reading.at)
  const seven = reading.sevenDay
  if (seven === null || (live.budgetAt !== null && at <= live.budgetAt)) return undefined
  const ran = await runSessions($, [
    'budget', '--percent', String(seven.percentUsed), ...(seven.resetsAt ? ['--resets-at', seven.resetsAt] : []), '--at', reading.at,
  ])
  if (ran.exitCode !== 0) {
    const now = await $.clock.now()
    if (live.budgetNotedAt === null || now - live.budgetNotedAt >= BUDGET_NOTE_MS) {
      live.budgetNotedAt = now
      await note($, `budget failed (exit ${ran.exitCode}): ${(ran.stdout + ran.stderr).trim().slice(0, 160)}`)
    }
    return undefined
  }
  live.budgetAt = at
  let reply: { justSpent?: unknown; used?: unknown; budget?: unknown } = {}
  try {
    reply = JSON.parse(ran.stdout.trim().split('\n').pop() ?? '')
  } catch {
    // An older sessions.py: the board still shows what it did.
  }
  if (reply.justSpent === true) {
    live.pokedDuringTick = true // this tick's board predates the reading: read it again in POKE_MS, so decide tells it
    const worth = typeof reply.used === 'number' && typeof reply.budget === 'number' && reply.budget > 0
      ? `${(reply.used / reply.budget).toFixed(1)} days' worth`
      : `${String(reply.used)}% used`
    await note($, `today's usage share spent (${worth}): a warning, the day runs on; usage never pauses work`)
  }
  return undefined
}

// j116 D5: every FABLE_NEAR_MS while the board's last reading sits just under the share (fableReadEvery).
export async function readFable($: EngineInterface, tick: Tick): Promise<number | undefined> {
  if (!live.dashboard) return undefined
  const now = await $.clock.now()
  if (live.fableReadAt !== null && now - live.fableReadAt < fableReadEvery(tick.board?.fableGuard, FABLE_READ_MS)) return undefined
  startFableReading($, now)
  return undefined
}

// j68: in an autonomous project the mod rolls the day itself at the project's start hour, before it reads the board,
// so the board shows the new day. A failed roll is noted; the tick goes on. Here the separate commands' path (cycle.ts:
// an installed sessions.py without `tick`): the previous board says the mode, so a first tick rolls nothing.
export async function rollTheDay($: EngineInterface, _tick: Tick): Promise<number | undefined> {
  if (!live.dashboard || live.mode !== 'autonomous') return undefined
  try {
    await takeRoll($, await runSessions($, ['day', 'roll', '--json']))
  } catch (error) {
    await note($, `day roll failed: ${String(error).slice(0, 160)}`)
  }
  return undefined
}

// `day roll --json`'s answer (a tick's roll part too): a failure noted, a roll kept for decide.
export async function takeRoll($: EngineInterface, ran: Ran) {
  const said = (ran.stdout + ran.stderr).trim().split('\n').join(' ').slice(0, 160)
  if (ran.exitCode !== 0) return note($, `day roll failed (exit ${ran.exitCode}): ${said}`)
  let reply: { rolled?: unknown; day?: unknown; dropped?: unknown }
  try {
    reply = JSON.parse(ran.stdout.trim().split('\n').pop() ?? '')
  } catch {
    return note($, `day roll failed: unreadable answer: ${said}`)
  }
  if (reply.rolled === true && typeof reply.day === 'string') {
    const dropped = Array.isArray(reply.dropped) ? reply.dropped.filter((d): d is string => typeof d === 'string') : []
    live.roll = { day: reply.day, dropped }
    await note($, `day rolled: ${reply.day}, dropped ${dropped.join(', ') || 'none'}`)
  }
}

// j161 4c, every session, its own job only: after its `(jN)` commit, idle the board's closeIdleMinutes (from that
// commit or its last turn, whichever is later; never while busy), the job still its current one and open, and the
// commit after the job reached review or gates or its status doing nothing: one prompt. `finished` in the store
// holds the commit told, by session: one prompt per hash; a new commit re-arms. A closed job's commit is forgotten.
export async function finishedCheck($: EngineInterface, board: Board) {
  const commit = live.committed
  const id = board.caller.id
  const minutes = board.closeIdleMinutes
  if (commit === null || id === null || typeof minutes !== 'number') return
  const job = (board.jobs ?? []).find(j => j.id === commit.job)
  if (job === undefined || job.closedAt !== null) {
    live.committed = null
    return
  }
  const now = await $.clock.now()
  if (!isIdle(now) || live.finishedSending === commit.hash) return
  if (now - Math.max(commit.at, live.lastActiveMs ?? commit.at, live.lastToolMs ?? commit.at) < minutes * MIN) return
  if (!job.current || job.owner.id !== id) return
  const parsed = job.finishedAt ? Date.parse(job.finishedAt) : Number.NaN // sessions.py's rule (review I1)
  const reached = Number.isFinite(parsed) ? parsed : null
  const own = board.sessions.find(row => row.id === id)
  const doingNothing = own !== undefined && !own.status?.doing
  if (!doingNothing && (reached === null || commit.at < reached)) return
  const told = ((await $.store.get(FINISHED_KEY)) as Record<string, string> | undefined) ?? {}
  if (told[id] === commit.hash) return
  // Marked told only once it entered (review m2): a dropped or failed one is tried at the next check, with no
  // back-off (a drop costs no turn). A store write failing after it entered repeats it after the next idle span.
  const text = `j${commit.job} still open: job j${commit.job} done, or say what is left (coordinator mod)`
  let submitted: ReturnType<typeof submitOwn>
  live.finishedSending = commit.hash
  try {
    submitted = submitOwn($, text, now)
  } catch (error) {
    live.finishedSending = null // N3: a submit that throws at once leaves nothing entering
    throw error
  }
  submitted.then(async result => {
    if (result.drop !== undefined) return
    const now = ((await $.store.get(FINISHED_KEY)) as Record<string, string> | undefined) ?? {}
    const kept = Object.entries(now).filter(([key]) => key !== id).slice(-(FINISHED_KEPT - 1))
    await $.store.set(FINISHED_KEY, Object.fromEntries([...kept, [id, commit.hash]]))
  }).catch(() => {}).finally(() => {
    if (live.finishedSending === commit.hash) live.finishedSending = null
  })
}

// j68 D8: the coordinator keeps the project's running sessions in `session-roles/live.json` for `sessions.py restore`
// after a restart: `[{id, name, coordinator, at}]`, full ids, coordinator last. Written when the set changes or its
// stamp is LIVE_LIST_MS old, not every tick. A failed write is noted; the tick goes on.
export async function writeLiveList($: EngineInterface, tick: Tick): Promise<number | undefined> {
  if (!live.roles || !tick.board) return undefined
  try {
    const board = tick.board
    const now = await $.clock.now()
    const at = iso(now)
    type LiveRow = { id: string; name: string | null; coordinator: boolean; at: string }
    const rows: LiveRow[] = board.sessions.map(row => ({ id: row.id, name: row.name, coordinator: false, at }))
    const coordinatorId = board.coordinator?.id ?? board.caller.id
    const path = `${live.roles}/live.json`
    let old: LiveRow[] = [] // a missing or malformed file, or bad rows in it: none
    try {
      const parsed: unknown = JSON.parse(await $.fs.read(path))
      if (Array.isArray(parsed)) {
        old = parsed.filter((row): row is LiveRow => typeof row === 'object' && row !== null && typeof row.id === 'string' && row.id !== '')
      }
    } catch {
      old = []
    }
    // Review I1: rows missing from the board stay, with their own `at`, while this load is young (a reboot revives tabs lazily).
    // Re-review N1: only a row whose own `at` is under LIVE_KEEP_MS old. Final I2: no further ahead than LIVE_AHEAD_MS, a full session id.
    if (live.firstTickAt !== null && now - live.firstTickAt < LIVE_GRACE_MS) {
      const seen = new Set([...rows.map(row => row.id), coordinatorId])
      for (const row of old) {
        const stamp = Date.parse(String(row.at))
        const fresh = now - stamp < LIVE_KEEP_MS && stamp - now <= LIVE_AHEAD_MS
        if (!seen.has(row.id) && SESSION_ID.test(row.id) && fresh) rows.push({ id: row.id, name: typeof row.name === 'string' ? row.name : null, coordinator: false, at: String(row.at) })
      }
    }
    if (coordinatorId) rows.push({ id: coordinatorId, name: board.coordinator?.name ?? board.caller.name, coordinator: true, at })
    const shape = (list: LiveRow[]) => JSON.stringify(list.map(row => [row.id, row.name ?? null, row.coordinator === true]))
    const newest = Math.max(...old.map(row => Date.parse(String(row.at))).filter(Number.isFinite), -Infinity)
    if (shape(old) === shape(rows) && now - newest < LIVE_LIST_MS) return undefined
    await writeOwn($, path, JSON.stringify(rows))
  } catch (error) {
    await note($, `live list not written: ${String(error).slice(0, 160)}`).catch(() => {})
  }
  return undefined
}

// The page itself, from the plugin into the project, only where it changed.
async function copyPageFiles($: EngineInterface, from: string, to: string) {
  for (const file of PAGE_FILES) {
    const text = await $.fs.read(`${$.plugin.root}/${from}/${file}`)
    let old: string | null = null
    try {
      old = await $.fs.read(`${to}/${file}`)
    } catch {
      // Not copied yet.
    }
    if (old !== text) await writeOwn($, `${to}/${file}`, text)
  }
}

// j166: the mod loads in place from its folder, so an install or pull changes the page's files under a running
// coordinator. Their names, sizes and times, one listing a folder each tick; a new stamp copies again. A folder that
// cannot be listed stamps the same each time: copied once a load, as before.
async function pageStamp($: EngineInterface) {
  const parts: string[] = []
  for (const from of ['dashboard', 'roadmap']) {
    try {
      for (const entry of await $.fs.list(`${$.plugin.root}/${from}`)) {
        if (PAGE_FILES.includes(entry.name)) parts.push(`${from}/${entry.name}:${entry.size}:${entry.mtimeMs}`)
      }
    } catch {
      parts.push(`${from}:unlisted`)
    }
  }
  return parts.sort().join('|')
}

export async function copyPage($: EngineInterface, _tick: Tick): Promise<number | undefined> {
  if (!live.dashboard) return undefined
  const stamp = await pageStamp($)
  if (stamp === live.pageStamp) return undefined
  await copyPageFiles($, 'dashboard', live.dashboard)
  // j33: a roadmap page already written keeps up too; else it stayed old until the next `sessions.py roadmap`.
  const roadmap = live.dashboard.replace(/dashboard$/, 'roadmap')
  if (await $.fs.exists(`${roadmap}/index.html`)) await copyPageFiles($, 'roadmap', roadmap)
  live.pageStamp = stamp
  return undefined
}

// Screen share on holds toasts as a heavy program does (D-F5): a toast shows a session's stuck line or question.
export async function heavy($: EngineInterface, tick: Tick): Promise<number | undefined> {
  if (!tick.board) return undefined
  if (await screenShareOn($)) tick.heavy = true
  if (tick.heavy || live.heavyPrograms.length === 0) return undefined
  const windows = live.platform === 'windows'
  const asked = await $.clock.now()
  try {
    const ran = await $.process.run(windows ? ['tasklist', '/FO', 'CSV', '/NH'] : ['ps', '-A', '-o', 'comm='], { timeoutMs: PROGRAMS_TIMEOUT_MS })
    tick.heavy = isRunning(windows ? tasklistNames(ran.stdout) : psNames(ran.stdout), live.heavyPrograms)
  } catch (error) {
    // No list in time = a machine at its limit: the toasts wait. One refused at once says nothing: they go out.
    tick.heavy = (await $.clock.now()) - asked >= PROGRAMS_TIMEOUT_MS
    await note($, `heavy failed: ${String(error).slice(0, 160)}`)
  }
  return undefined
}

// memory: and notices: by project path (j187): a folder name collides across projects and changes on a rename. A
// value kept under the folder name (before j187) is read once, moved under the path, the old key deleted.
async function byProject<T>($: EngineInterface, prefix: string, name: string): Promise<{ key: string; value: T | undefined }> {
  const key = `${prefix}${(await projectRoot($)).replace(/^[a-z]:/, drive => drive.toUpperCase())}` // VS Code says c:, the CLI C:
  const value = (await $.store.get(key)) as T | undefined
  if (value !== undefined) return { key, value }
  const old = (await $.store.get(`${prefix}${name}`)) as T | undefined
  if (old === undefined) return { key, value }
  await $.store.set(key, old)
  await $.store.delete(`${prefix}${name}`)
  return { key, value: old }
}

export async function think($: EngineInterface, tick: Tick): Promise<number | undefined> {
  tick.usage = await usageNow($)
  if (!tick.board) return undefined
  const { key, value } = await byProject<Memory>($, 'memory:', tick.board.projectName)
  const memory = value ?? freshMemory()
  if (live.refusedWake) {
    const { keys: refused, before } = live.refusedWake
    for (const reason of refused) delete memory.delivered[reason]
    memory.needsSeen = (memory.needsSeen ?? []).filter(sig => !refused.includes(`needs:${sig}`))
    memory.freeSeen = before.freeSeen
    memory.placeHeld ??= {}
    // Only the places this wake told go back; an entry a newer wake told stays (a late refusal).
    for (const reason of refused) {
      if (!reason.startsWith('holding:')) continue
      const id = reason.slice('holding:'.length)
      if (before.placeHeld[id]) memory.placeHeld[id] = { ...before.placeHeld[id] }
      else delete memory.placeHeld[id]
    }
    if (refused.includes('remote-ended')) memory.remoteWas = true
    const newer = memory.news ?? []
    memory.news = [...before.news.filter(n => !newer.some(m => m.key === n.key)), ...newer].slice(-NEWS_KEPT)
    await note($, `the last wake was refused; telling it again`)
    live.refusedWake = null
  }
  const now = await $.clock.now()
  const busy = live.busySince !== null && now - live.busySince < BUSY_EXPIRES_MS
  const heldDones = await readHeld($)
  tick.before = { freeSeen: memory.freeSeen ?? null, placeHeld: memory.placeHeld ?? {}, remoteWas: memory.remoteWas ?? false }
  tick.decision = decide({
    board: tick.board,
    memory,
    now,
    usage: tick.usage.fiveHour,
    usageSuspect: live.usageSuspect,
    wakeOk: live.wakeOk,
    turnOk: live.turnOk,
    quiet: tick.heavy ?? false,
    coordinator: { busy, lastActiveMs: live.lastActiveMs },
    nudge: live.nudge,
    nudgeRefused: live.nudgeRefused,
    advance: tick.advance ?? null,
    held: heldDones.length === 0 ? null : { count: heldDones.length, oldestAt: Math.min(...heldDones.map(h => h.at)) },
    roll: live.roll,
  })
  live.usageSuspect = false
  live.wakeOk = false
  live.turnOk = false
  live.nudgeRefused = []
  tick.memoryKey = key
  return undefined
}

// Memory is kept only after the notifications and the wake have gone: a step that fails before this leaves the
// last memory, so the next tick decides the same again (Fable review I4).
export async function remember($: EngineInterface, tick: Tick): Promise<number | undefined> {
  if (tick.decision && tick.memoryKey) {
    await reopen($, tick).catch(error => note($, `reopen failed: ${String(error).slice(0, 160)}`))
    await closeStep($, tick).catch(error => note($, `close failed: ${String(error).slice(0, 160)}`))
    await $.store.set(tick.memoryKey, tick.decision.memory)
    live.roll = null // j68: the stored memory holds the roll now; a tick that failed before here gives it decide again
  }
  return undefined
}

// j161 Part 2 (reopen on grant): the coordinator's own tick, before its memory is kept. decide.ts's reopenChoice picks
// the session; `sessions.py busy --json` exit 75 (a heavy program, a busy machine) holds the write to a later tick; the
// write is reopen.json {id, at} beside the board's data, counted in memory `reopens`. Sessions whose last try today did not
// start go to reopen-failed.json (written only when it changes), which sessions.py turns into a Needs-you line.
async function reopen($: EngineInterface, tick: Tick) {
  const board = tick.board
  const memory = tick.decision?.memory
  if (!board || !memory || !live.dashboard || !board.caller.isCoordinator) return
  const now = await $.clock.now()
  const choice = reopenChoice(board, memory.reopens ?? {}, now)
  memory.reopens = choice.reopens
  if (choice.held && choice.held !== memory.reopenHeld) await note($, `reopen held: ${choice.held}`)
  if (choice.held) memory.reopenHeld = choice.held
  else delete memory.reopenHeld
  const folder = `${await projectRoot($)}/.claude/session-roles/dashboard`
  const failed = JSON.stringify(choice.failed)
  const before = await $.fs.read(`${folder}/${REOPEN_FAILED}`).catch(() => null)
  if (before !== failed && (before !== null || Object.keys(choice.failed).length > 0))
    await writeOwn($, `${folder}/${REOPEN_FAILED}`, failed)
  if (!choice.target || !board.today) return
  // I1: an advance since the board read (this tick's, a Done's) that granted or failed may hold the free place now.
  const placesMoved = async () => {
    await live.advanceChain
    return live.placeChanges !== tick.placeChanges
  }
  const heldByAdvance = `reopen of ${choice.target.name} held: an advance since the board read granted or failed`
  if (await placesMoved()) return note($, heldByAdvance)
  // a chat writes little; --json: the machine's verdict only, the coordinator's own processes never hold it (j497)
  const busy = await runSessions($, ['busy', '--ignore-disk', '--json'], 30_000)
  if (busy.exitCode !== 0) { // m1: only a clean 0 lets it go; 75 busy, else the check itself failed
    await note($, `reopen of ${choice.target.name} held: ` + (busy.exitCode === 75
      ? 'sessions.py busy says the machine is busy' : `sessions.py busy failed (exit ${busy.exitCode})`))
    return
  }
  if (await placesMoved()) return note($, heldByAdvance)
  // M-a: clock read again after the waits: the extension drops an ask older than ASK_FRESH_MS (sinter-extension board.ts).
  const written = await $.clock.now()
  await writeOwn($, `${folder}/${REOPEN_ASK}`, JSON.stringify({ id: choice.target.id, at: iso(written) }))
  memory.reopens = reopenWritten(memory.reopens, choice.target.id, board.today.date, written)
  await note($, `reopen asked: ${choice.target.name}`)
}

// j169 D6 (close when idle): the coordinator's own tick, after reopen, before its memory is kept. First the sessions an
// earlier close-ask took: gone from the board -> news for the next wake (closedNews). Then decide.ts's closeChoice
// picks at most one running row the board marks closeByCoordinator; `sessions.py close-ask` re-checks it and writes close.json
// for the Sinter extension (sinter.sinter). Exit 0: counted, remembered by name; exit 2: the board moved, refusal noted, not
// counted; any other exit, or a run that throws (timeout, denial: t2m3): noted, counted (a run that keeps failing
// stops at CLOSE_ATTEMPTS until the board's userQuietMinutes pass: closeChoice). No busy hold: a close frees memory.
async function closeStep($: EngineInterface, tick: Tick) {
  const board = tick.board
  const memory = tick.decision?.memory
  if (!board || !memory || !live.dashboard || !board.caller.isCoordinator) return
  const told = closedNews(board, memory.closeAsked, memory.closes, memory.news)
  memory.closeAsked = told.asked
  memory.news = told.news
  const now = await $.clock.now()
  const choice = closeChoice(board, memory.closes, now)
  memory.closes = choice.closes
  const target = choice.target
  if (!target) return
  let ran: Awaited<ReturnType<typeof runSessions>>
  try {
    ran = await runSessions($, ['close-ask', target.id], 30_000)
  } catch (error) {
    memory.closes = closeAsked(memory.closes, target.id, target.startedAt, now)
    return note($, `close of ${target.name} failed: ${String(error).slice(0, 160)}`)
  }
  const said = (ran.stdout + ran.stderr).trim().split('\n')[0].slice(0, 160)
  if (ran.exitCode === 2) return note($, `close of ${target.name} refused: ${said}`)
  memory.closes = closeAsked(memory.closes, target.id, target.startedAt, now)
  if (ran.exitCode !== 0) return note($, `close of ${target.name} failed (exit ${ran.exitCode})${said ? `: ${said}` : ''}`)
  memory.closeAsked = { ...memory.closeAsked, [target.id]: target.name }
  await note($, `close asked: ${target.name}`)
}

// The notifications, numbered and kept (the last twenty, across reloads), for the side bar to raise where the
// system's own cannot reach: a VS Code window on a remote machine.
async function recordNotices($: EngineInterface, project: string, toasts: Toast[]): Promise<Notice[]> {
  const { key, value } = await byProject<{ last: number; items: Notice[] }>($, 'notices:', project)
  const kept = value ?? { last: 0, items: [] }
  if (toasts.length === 0) return kept.items
  const at = iso(await $.clock.now())
  let last = kept.last
  const items = [...kept.items, ...toasts.map(toast => ({ id: ++last, at, title: toast.title, text: toast.text }))]
  await $.store.set(key, { last, items: items.slice(-NOTICES_KEPT) })
  return items.slice(-NOTICES_KEPT)
}

export async function notify($: EngineInterface, tick: Tick): Promise<number | undefined> {
  const toasts = tick.decision?.toasts ?? []
  if (tick.board) tick.notices = await recordNotices($, tick.board.projectName, toasts)
  if (toasts.length > 0 && (await headless($))) {
    if (!live.saidHeadless) await note($, 'no desktop here: notifications show in the VS Code side bar only')
    live.saidHeadless = true
    return undefined
  }
  for (const toast of toasts) await showToast($, toast)
  return undefined
}

// A stalled session's Carry on, from the coordinator's session with no model call (j100). One the engine does not
// deliver (the receiver's permission mode differs, it closed) wakes the coordinator next tick.
export async function nudge($: EngineInterface, tick: Tick): Promise<number | undefined> {
  for (const n of tick.decision?.nudges ?? []) {
    try {
      const sent = await $.session.send({ to: { sessionId: n.id }, text: n.text })
      if (sent.isDelivered) await note($, `sent ${n.name} Carry on`)
      else {
        live.nudgeRefused.push(n.id)
        await note($, `Carry on to ${n.name} not delivered: ${sent.reason}`)
      }
    } catch (error) {
      live.nudgeRefused.push(n.id)
      await note($, `Carry on to ${n.name} failed: ${String(error).slice(0, 120)}`)
    }
  }
  return undefined
}

export async function wake($: EngineInterface, tick: Tick): Promise<number | undefined> {
  const reasons = tick.decision?.wake
  if (!reasons) return undefined
  const now = await $.clock.now()
  live.lastWakeAt = now
  live.lastWake = { at: iso(now), reasons: reasons.map(r => r.text) }
  await note($, `woke the coordinator: ${reasons.map(r => r.text).join('; ')}`)
  // Not awaited: the prompt enters once the session is idle. A refusal (a `drop`, or a failure) is told again next
  // tick.
  const refused = () => {
    const before = tick.before ?? { freeSeen: null, placeHeld: {}, remoteWas: false }
    live.refusedWake = { keys: reasons.map(r => r.key), before: { ...before, news: tick.decision?.wakeNews ?? [] } }
  }
  // Held Dones (j549 D3) ride in the wake's own text: the engine runs none of this mod's hooks for its own prompt (a
  // re-entry), so prompt.submit below cannot attach them. Cleared once it entered, as there.
  const held = await readHeld($)
  await logWake($, now, reasons.map(r => r.key), held.length)
  const digest = held.length === 0 ? null : digestText(held)
  const text = digest === null ? wakePrompt(reasons) : `${wakePrompt(reasons)}\n\n${digest}`
  submitOwn($, text, now).then(async result => {
    if (result.drop !== undefined) return refused()
    if (digest !== null && result.text.includes(digest)) await clearCarried($, held)
  }, refused)
  return undefined
}

// The page of a round that ended early: what the round did not reach stands as last written, a page with no board would
// refuse every press. With no board read, the seat may have moved since: another writer's page stays.
export async function publishEnded($: EngineInterface, tick: Tick): Promise<void> {
  const last = live.page
  if (!tick.board) {
    if (last === null) return
    const there = await $.fs.read(`${live.dashboard}/board-data.js`)
    if (there !== dataScript(last)) return
  }
  await publish($, tick, last)
}

export async function publish($: EngineInterface, tick: Tick, kept: DashboardData | null = null): Promise<number | undefined> {
  if (!live.dashboard) return undefined
  const now = await $.clock.now()
  const hold = tick.decision?.memory.holdUntil ?? null
  const holdUntil = hold === null ? null : iso(hold)
  // The freshest figures: the coordinator's own, as old as its last turn, or the newest any session wrote.
  const readAt = live.lastActiveMs === null ? null : iso(live.lastActiveMs)
  const reading = tick.reading ?? readUsage(tick)
  const usage =
    reading && (readAt === null || Date.parse(reading.at) > Date.parse(readAt))
      ? { fiveHour: reading.fiveHour, sevenDay: reading.sevenDay, readAt: reading.at }
      : { ...(tick.usage ?? { fiveHour: null, sevenDay: null }), readAt }
  const data: DashboardData = {
    board: tick.board ?? kept?.board ?? null,
    error: tick.error ?? null,
    usage: kept && !tick.board ? kept.usage : usage,
    mod: {
      writtenAt: iso(now),
      nextTickAt: iso(now + TICK_MS),
      lastWake: live.lastWake,
      holdUntil: kept && !tick.decision ? kept.mod.holdUntil : holdUntil,
      log: live.log,
      notices: tick.notices ?? kept?.mod.notices ?? [],
      requests: live.requests,
    },
  }
  await writeOwn($, `${live.dashboard}/board-data.js`, dataScript(data))
  live.page = data
  return undefined
}

// j105: the sessions tool, and j116 the pane's command, in each session of a set-up project; registered off the
// hook's path, once bound.
export function registerSessionsTool($: EngineInterface) {
  $.clock.after(0, async () => {
    try {
      if (!(await $.fs.exists(`${await projectRoot($)}/.claude/rules/sessions.md`))) return
      await $.tool.register(SESSIONS_TOOL_SPEC)
      live.toolRegistered = true
      await $.command.register({ name: PANE_COMMAND,
        description: "Show this session's job, plan, next list and requests in a pane beside the chat" })
    } catch (error) {
      await note($, `sessions tool or pane command not registered: ${String(error).slice(0, 160)}`).catch(() => {})
    }
  })
}
