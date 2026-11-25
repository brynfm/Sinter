// The coordinator mod's loop (design §5): every two minutes, in the session holding a /sessions project's
// coordinator role, read the board, raise desktop notifications for the user, wake the coordinator when something
// needs it, and write the dashboard's data; sooner when a session file changes or a message arrives (user: the
// board lagged up to two minutes). Each step of a tick runs in its own short timer callback (one long callback was
// seen to die silently). One tick at a time, one timer for the next. What to do is decide.ts's; this file only
// talks to the engine.

import type { AgentSpawnInput, EngineInterface, Register, TurnStepInput } from 'claude-code'
import {
  addressKey, deliveryOf, digestText, heldKey, isRoutineDone, leaksPlace, parseAdvance, senderOf, type Advance,
} from './advance.ts'
import type { CoordinatorHeldDone } from '../types'
import {
  dataScript, readBoard, type Board, type BoardJob, type DashboardData, type BoardFableGuard as FableGuard, type Here, type Notice, type RequestResult,
  type Usage,
} from './board.ts'
import {
  FABLE_VERDICT_MS, FABLE_VERDICT_TIMEOUT_MS, agentIdOf, fableOutcome, fableReadEvery, heldVerdict, isFable, opusFor, parseVerdict,
  presenceOf, telling, upRewrite, type Held, type Presence, type Told,
} from './fable.ts'
import {
  answered, commandEvent, committedJob, compileGates, factCommand, factEvent, toolEvent, withResult, type JobEvent,
} from './jobs.ts'
import {
  clock, closeAsked, closeChoice, closedNews, decide, freshMemory, NEWS_KEPT, reopenChoice, reopenWritten, TICK_MS, wakePrompt, type DayRoll, type Decision,
  type Memory, type Toast,
} from './decide.ts'
import {
  PANE, PANE_COMMAND, PANE_TITLE, REOPEN_ASK, REOPEN_FAILED, TERMINAL_ASK, currentJobs, paneLines, paneReadError, paneSessionId, parseHere,
  type PaneDesk,
} from './pane.ts'
import { drawPane } from './panedraw.tsx'
import { fromThePerson, questionOf, toolQuestion, typedByPerson } from './question.ts'
import { AGENT_ANSWER_DENY, answersByAgent } from './remote.ts'
import { coldRefusal, filedNumber, jobLine, parseReach } from './send.ts'
import { SESSIONS_TOOL, SESSIONS_TOOL_SPEC, isShellTool, sessionsCall, sessionsText } from './sessionstool.ts'
import { onFromText, readText, screenShareOn } from './screenshareflag.ts'
import { refreshesStatusLine } from './statusline.ts'
import {
  agentEnded, agentFailedText, agentStopped, agentHeard, agentMeta, agentStarted, agentStepped, agentsRunning, deskEnded, deskListed, deskMetaDue, deskMetaRead,
  deskRows, deskSpawned,
  deskStarted, deskStepped, deskTotal, hasJobLine, type Desk, type Running, withJobLine,
} from './agents.ts'
import { isRunning, parsePrograms, psNames, tasklistNames, toastCommand, type Platform, type Program } from './toast.ts'

const MIN = 60_000
const ROLE_RECHECK_MS = 10 * MIN
const LIVE_GRACE_MS = 15 * MIN // a load this young keeps live.json's rows not yet back on the board
const LIVE_KEEP_MS = 24 * 60 * MIN // a kept row no older than this (restore's RESTORE_STALE): a weekend-old row never looks fresh
const LIVE_LIST_MS = 10 * MIN // live.json re-stamped this often unchanged: an older stamp = the coordinator stopped
const LIVE_AHEAD_MS = 5 * MIN // a kept row stamped further ahead is dropped: a future `at` would stay fresh (final I2)
// A full session id: restore hands kept ids to code.cmd, and cmd.exe runs `&` `|` `^` `%` in one (final I2).
const SESSION_ID = /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/
const AGREEMENT_RECHECK_MS = 30 * MIN
// j159: a shell call that may set the project up for /sessions or make this session its coordinator: the tick runs
// now, so the board and the sessions tool follow in seconds, not at AGREEMENT_RECHECK_MS or the next TICK_MS.
const SETS_UP = /sessions\.py["']?[ \t]+(?:setup|register)\b/
const STEP_MS = 50
const SUSPECT_WINDOW_MS = 10 * MIN // an API error this soon after a wake: a usage limit, likely
const BUSY_EXPIRES_MS = 30 * MIN // a turn with no end seen (a background agent's) stops counting as busy
const LOG_LINES = 20
const PAGE_FILES = ['index.html', 'style.css', 'app.js']
const BEAT_MS = 10_000 // how often the coordinator session looks for changed session files
const POKE_MS = 3_000 // a message's sender may write its status just after sending
const TICK_STALE_MS = 5 * MIN // a tick this old never finished: a callback died
const NOTICES_KEPT = 20
const TIDY_EVERY_MS = 24 * 60 * MIN
const TIDY_KEY = 'tidy' // in $.store, shared by every session on this machine: one tidy a day between them
// The project's sessions database (sessions.py, stage 1a): every session's write lands in it. Its journal
// (`sessions.db-journal`) comes and goes inside a write; only the database itself is watched.
const DB_FILE = 'sessions.db'
const BACKUP_KEY = 'backup:' // + the project root, in $.store: one backup a day per project, between its sessions
const TOKENS_EVERY_MS = 60 * MIN
// j74: the Fable weekly window (`sessions.py usage --fable`: one headless claude start, no model call), the coordinator's
// alone; a failure noted at most once an hour. The run's own timeout covers the probe's (60 s) and its exit wait.
const FABLE_READ_MS = 30 * MIN
const FABLE_NOTE_MS = 60 * MIN
const BUDGET_NOTE_MS = 60 * MIN // a failed budget run (a damaged registry exits 2) retries each tick; its note does not
const FABLE_TIMEOUT_MS = 120_000
const TOKENS_KEY = 'tokens' // in $.store, machine-wide as the token store is: one scan start an hour between sessions
const REQUESTS_KEPT = 5
const REQUESTS_RETRY_MS = MIN // after a failed `requests` run: not every beat
const EVENT_RETRY_MS = 2_000
const EVENT_TIMEOUT_MS = 6_000 // above the database's 5 s busy wait: a lock wait is no failure (R29)
export const STATUS_LINE_TIMEOUT_MS = 20_000 // tests/register.test.ts reads it
// One heartbeat (the user, 2026-10-23): while this mod beats for the coordinator (its board read this recent, coordinator.md
// §7), a /loop tick ends its /loop: the mod deletes the job itself (CronList, CronDelete; only when the permission check
// allows both, so no dialog) and the tick tells the model so. A tick finding no such job (queued or overlapping, its
// loop already gone) is dropped with one short line, no turn. Where the mod cannot end it, the model is told to at most
// once an hour; the ticks between are dropped with that line, which the engine shows the user (j78: a long notice each
// tick flooded the panel). 47 ticks on 10-22 and 10-23 acted 3 times; one came back after a compaction. Where the mod is
// not loaded (a sandbox), nothing here runs and the /loop is the heartbeat.
// Only the bare tick: a scheduled prompt carrying more (a reset-time Carry on) goes on.
const LOOP_TICK = 'Heartbeat: coordinator.md §7.'
const BEAT_FRESH_MS = 5 * MIN
const LOOP_END = 'The coordinator mod is this session\'s heartbeat: it reads the board every two minutes and wakes you ' +
  'when something needs you, so a /loop only doubles the cost (the user, 2026-10-23: one heartbeat). End this /loop ' +
  'now (CronList, then CronDelete on its "Heartbeat: coordinator.md §7." job) and do nothing else this turn.'
const LOOP_ENDED = "The coordinator mod ended this session's /loop heartbeat itself (CronDelete): the mod is the " +
  'heartbeat (coordinator.md §7). Do nothing else this turn.'
const LOOP_DROPPED = 'Heartbeat tick dropped.' // shown the user: the shortest that still says what it was
const LOOP_TELL_MS = 60 * MIN
const LOOP_CALL_TIMEOUT_MS = 10_000 // the cron calls given up after this (a dialog the check did not foresee): failed
// Routine Done without a coordinator turn (j549 D3, docs/2026-10-23-routine-done-design.md).
const ADVANCE_TIMEOUT_MS = 20_000 // a run past this counts as failed and frees the lock
const DONE_SETTLE_MS = 5_000 // a Done's sender writes its status just after sending (POKE_MS): advance after that
const DONE_HELD = 'routine Done: the mod sent the next work'
const DONE_CUT_SHORT = 'a Done hold ran out of time: delivered' // the dispatch went on without the hook
const DONE_SHAPE_CHARS = 200 // the first delivery logged, to see whether `e.text` carries the wrapper
// + the project root, in $.store: the held Dones outlive a restart (a consumed message has no other copy).
const HELD_DONES_KEY = 'heldDones:'
// An older load's list, in $.state (lost at a restart): moved to the store by the first read or write of a load.
const HELD_DONES_STATE = { plugin: 'coordinator', key: 'heldDones' } as const

const slashes = (path: string) => path.replace(/\\/g, '/')
const iso = (ms: number) => new Date(ms).toISOString()

// This load's own state: a reload starts it over (memory that must outlast one is in $.store).
const live = {
  started: false,
  agreed: null as boolean | null, // the project's sessions.md as the last tick found it; null: not looked yet (j159)
  toolRegistered: false, // the sessions tool is registered in this load: a file gone and back registers nothing twice (j164)
  pid: null as string | null,
  platform: null as Platform | null,
  heavyPrograms: [] as Program[], // the `heavyPrograms` option: notifications wait while one of these runs
  keep: { subagentDays: 30, conversationDays: 365 }, // the `subagentDays` and `conversationDays` options
  nudge: true, // the `nudge` option: the mod sends a stalled session Carry on itself
  nudgeRefused: [] as string[], // sessions whose Carry on the engine did not deliver, for the next tick
  busySince: null as number | null,
  lastActiveMs: null as number | null,
  // j161 4c: this session's last `(jN)` commit (any loop's), when its call ran: an idle check may name the job finished
  committed: null as { hash: string; job: number; at: number } | null,
  lastToolMs: null as number | null, // the main loop's last tool call, start or end: a long turn is not idle (j161 I2)
  finishedSending: null as string | null, // the commit hash whose notice is entering now
  toolsInFlight: 0, // tool calls of any loop not yet answered: a long one is no idle time (j161 N1)
  usageSuspect: false,
  wakeOk: false, // F3: a turn after a wake ended without an API error: decide's back-off starts over
  lastWakeAt: null as number | null,
  lastWake: null as { at: string; reasons: string[] } | null,
  // A wake the engine refused: its reason keys, and what decide's memory held before it (F4): told again next tick.
  refusedWake: null as { keys: string[]; before: BeforeWake } | null,
  dashboard: null as string | null, // the project's dashboard folder, while this session is its coordinator
  firstTickAt: null as number | null, // this load's first tick: live.json keeps missing rows LIVE_GRACE_MS after it
  roles: null as string | null, // the project's session files (`.claude/session-roles`), watched by the beat
  boardReadAt: null as number | null, // the last board read that worked: the mod is the heartbeat while it is recent
  loopToldAt: null as number | null, // a tick told the model to end its /loop: ticks within LOOP_TELL_MS are dropped
  gates: [] as RegExp[], // the board's gate patterns (R15)
  badGates: '', // the patterns last named as unreadable
  pageStamp: null as string | null, // the mod's page files when last copied (j166)
  log: [] as string[],
  tick: 0, // the running tick's number: a tick given up as stale finds a newer number and changes nothing
  tickRunning: false,
  tickStartedAt: 0,
  timer: null as { cancel: () => void } | null, // the next tick's, the only one
  dueAt: null as number | null, // when `timer` fires
  pokedDuringTick: false,
  beating: false,
  signature: null as string | null, // the session files' names, times and sizes at the last beat
  saidHeadless: false,
  budgetAt: null as number | null, // the newest usage reading sessions.py's budget ledger holds
  fableReadAt: null as number | null, // the last `usage --fable` start
  fableNotedAt: null as number | null, // the last failed Fable reading noted
  // j116 Fable spend guard (fable.ts), every session:
  fableGood: null as Held | null, // I2: the last verdict a run gave, and when: it stands while later runs fail
  fableVerdict: null as FableGuard | null, // the verdict in force: the last run's, or held (heldVerdict); null: none
  fableVerdictAt: null as number | null, // when that run started: one per FABLE_VERDICT_MS
  fableAsking: null as Promise<FableGuard | null> | null, // the run in flight: steps meanwhile wait on it
  fableVerdictNotedAt: null as number | null, // the last failed verdict run noted
  fableTold: null as Told | null, // the last "-> opus" line given (I7: once per reset)
  fableLines: new Map<string, string[]>(), // lines waiting for their loop: FABLE_MAIN's, or an agent's by its id
  fableForeground: new Set<string>(), // agents this load started in the foreground: their Agent call answers once they end
  fableHold: null as { ownModel: string } | null, // j108 D3: this turn's main loop goes out on Fable; the model it began on
  fableHoldDecided: false, // j108 D3: this turn's first main step decided the hold; both reset at a main turn.start
  budgetNotedAt: null as number | null, // the last failed budget run noted
  requests: [] as RequestResult[], // the last side-bar requests, as `sessions.py requests` answered them
  requesting: false,
  requestsRetryAt: 0,
  statusLineRunning: false,
  statusLineAgain: false, // asked for while a run was under way: one more run after it
  asked: null as string | null, // the question this mod last made the stuck line, for `asked --answered`
  askQueue: [] as string[][], // `asked` runs waiting, in order: a clear never overtakes its set
  asking: false,
  // F14: `usage` runs off the measure hook's path, one at a time; a reading measured meanwhile waits, the newest kept.
  usageNext: null as RateLimits | null,
  usageRunning: false,
  usageRunAt: 0, // when the run started; one older than twice its timeout is taken as lost (callback dropped)
  usageRun: 0, // run number: a superseded run stops reading
  speaking: false, // a `spoke` run in flight: a prompt meanwhile needs no second
  // j152: `remote on` runs waiting, run one at a time.
  remoteQueue: 0,
  remoteSwitching: false,
  remoteSwitchingAt: 0, // when the switch run started; one older than twice its timeout is taken as lost (timer refused, callback dropped)
  remoteSwitchRun: 0, // run number: a stale callback never clears a newer run's flag
  paneOption: true, // the `pane` option: open the session pane by itself in VS Code
  paneOpened: false, // checked once this session whether it opens by itself (the store says per conversation)
  paneTimer: false, // a two-minute read is waiting
  screenShare: null as boolean | null, // D-F5: the switch at the last read; null: none yet
  screenSharePolled: false, // a look at the switch is armed
  screenShareArmedAt: 0, // when it was armed
  screenShareChain: 0, // the armed chain's number: a look of an older one (re-armed as lost) ends it
  lineShown: false, // D-F5: the line above the chat box holds text
  paneShown: false, // the pane was placed at the last line read, or drew since
  here: null as Here | null, // `here --json`'s last answer, which the pane draws
  paneError: null as string | null, // why the last `here --json` gave no data; null once one did
  paneRows: new Set<number>(), // the job rows the person opened
  levelSent: new Set<string>(), // j25: agents whose model and effort went to the current job
  terminalNote: null as string | null, // why the pane's last Open terminal opened none; cleared by the next press
  agents: new Map() as Running, // this session's agents running now (agents.ts)
  agentStops: new Map<string, number>(), // API-error stops per agent id (agents.ts agentStopped, j173)
  agentsSaved: null as number | null, // the count `sessions.py agents` last saved; null: none yet by this load
  agentsQueued: false, // a save waits for the burst to settle
  agentsChain: Promise.resolve(), // one save at a time, in order
  desk: new Map() as Desk, // the helper desk's per-agent records (agents.ts, j775 D1)
  deskPending: { ids: [] as string[], cost: 0 }, // seen since the last write of the conversation total
  deskWrittenMs: 0, // when the total was last written
  deskQueued: false, // a throttled step's write waits
  deskChain: Promise.resolve(), // one total write at a time, in order
  deskTicking: false, // the 30 s redraw waits
  deskProjectFolder: null as string | null, // Claude Code's folder for this project, once found (j22)
  holdDone: true, // the `holdDone` option: routine Dones held once advance sent the next work (j549 D3)
  advanceChain: Promise.resolve() as Promise<unknown>, // one `sessions.py advance` at a time
  placeChanges: 0, // advance runs that sent a grant or failed (places unknown): a reopen decided before one is stale
  loopChain: Promise.resolve() as Promise<unknown>, // one /loop end at a time: an overlapping tick sees the first's result
  advanceSaid: '', // the last advance failure noted: told once per change
  addressNames: new Map<string, string>(), // session names by addressKey, from every advance answer: a Done's sender
  jobs: [] as BoardJob[], // the last board's jobs: a Done with no wrapper is its first job's owner's
  dayOpen: false, // the last board's day open, paused or not: a closed day wakes for no digest, so its Dones go through
  saidDoneShape: false,
  heldChain: Promise.resolve() as Promise<unknown>, // the held Dones' reads and writes, one at a time
  heldMoved: false, // this load moved an older load's $.state list to the store
  mode: null as string | null, // the last board's project mode (j68): `autonomous` rolls the day each tick
  roll: null as DayRoll | null, // a roll that opened a day, kept until remember stores decide's memory (a failed tick waits)
}

// Every session of a set-up project: its running agents, saved through `sessions.py agents` AGENTS_SETTLE_MS after a
// change (a burst of starts is one run), only when the count moved; sessions.db changes, so the board follows.
const AGENTS_SETTLE_MS = 1_000

const reportAgents = ($: EngineInterface) => {
  if (live.agentsQueued) return
  live.agentsQueued = true
  $.clock.after(AGENTS_SETTLE_MS, () => {
    live.agentsQueued = false
    live.agentsChain = live.agentsChain.then(() => saveAgents($)).catch(() => {})
  })
}

const saveAgents = async ($: EngineInterface) => {
  const running = agentsRunning(live.agents, await $.clock.now())
  if (running === live.agentsSaved) return
  const root = await projectRoot($)
  if (!(await $.fs.exists(`${root}/.claude/rules/sessions.md`))) return
  await readPid($)
  const ran = await runSessions($, ['agents', '--running', String(running)])
  if (ran.exitCode === 0) live.agentsSaved = running
  else await note($, `agents failed (exit ${ran.exitCode}): ${(ran.stdout + ran.stderr).trim().slice(0, 160)}`)
}

// j775 D1, the helper desk's conversation total, in $.state: the pane reads it while drawing, so a write redraws it.
// Written at an agent's start and end; for its steps at most once per DESK_WRITE_MS (the throttle gates the write).
const DESK_STATE = { plugin: 'coordinator', key: 'desk' } as const
const DESK_WRITE_MS = 5_000
const DESK_TICK_MS = 30_000 // while an agent runs: its elapsed time moves

const deskSeen = ($: EngineInterface, id: string, cost: number, now: number, force: boolean) => {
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

const writeDesk = ($: EngineInterface, now: number) => {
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
const deskTick = ($: EngineInterface) => {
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
const deskProjectFolder = async ($: EngineInterface, session: string) => {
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
const agentMetaFile = async ($: EngineInterface, id: string) => {
  try {
    const session = await $.session.id()
    const folder = await deskProjectFolder($, session)
    return folder === null ? null : agentMeta(await $.fs.read(`${folder}/${session}/subagents/agent-${id}.meta.json`))
  } catch {
    return null // Not there, or not readable: the caller asks again.
  }
}

const deskMetaFill = async ($: EngineInterface, id: string, now: number) => {
  if (!deskMetaDue(live.desk, id, now)) return
  deskMetaRead(live.desk, id, await agentMetaFile($, id), now)
}

// j71 spec 9: a new agent's brief names the session's current job, as `here --json` gives it to the pane. Unchanged:
// a resume (its content is fixed), fork, teammate or workflow agent; a brief with its own Job line; no sessions set-up;
// no current job; any failure. One run per spawn it changes, before the spawn: a failure never holds it. Cost: one
// here --json, 375-389 ms (measured 2026-11-12, home machine), per new agent of a fan-out; the pane's last answer is
// not used, as it can name the job before a `go` the session just ran.
const withCurrentJob = async ($: EngineInterface, e: AgentSpawnInput): Promise<AgentSpawnInput> => {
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
const jobLevelSeen = async ($: EngineInterface, id: string) => {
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
const paneDesk = async ($: EngineInterface): Promise<PaneDesk | null> => {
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

const PANE_REFRESH_MS = 2 * 60_000 // while the pane is open: ages move, and another session's change may not reach here
const SCREEN_SHARE_POLL_MS = 2_000 // screen-share's own poll: turned on, the line and pane hide as its rows do
const SCREEN_SHARE_LOST_MS = 3 * SCREEN_SHARE_POLL_MS // an armed look this overdue was refused (M1): armed again
const SCREEN_SHARE_HIDDEN = 'Screen share on: details hidden'
const TERMINAL_ASK_WAIT_MS = 10_000 // the extension looks every 3 s: an ask still there 10 s on was taken by none
const PANE_OPENED_KEY = 'paneOpened' // the conversations whose pane opened by itself: never again, a reload included
const PANE_OPENED_KEPT = 100
const FINISHED_KEY = 'finished' // j161 4c: {[sessionId]: commit hash told}
const FINISHED_KEPT = 100 // sessions remembered: the newest

const note = async ($: EngineInterface, line: string) => {
  live.log = [...live.log, `${iso(await $.clock.now())} ${line}`].slice(-LOG_LINES)
}

type Usages = { fiveHour: Usage | null; sevenDay: Usage | null }
type Reading = Usages & { at: string } // board --json's usage: the newest reading any session saved
type Tick = {
  board?: Board
  error?: string
  heavy?: boolean // a heavy program runs
  usage?: Usages
  reading?: Reading
  decision?: Decision
  advance?: Advance | null // this tick's `sessions.py advance --json`; absent: not run
  placeChanges?: number // live.placeChanges as the board was read: the reopen choice's places are as of then
  memoryKey?: string
  before?: Omit<BeforeWake, 'news'> // the memory a wake changes, as loaded before decide (F4)
  notices?: Notice[]
}
// F4: what a wake itself sets in memory beyond `delivered`: a refused wake puts these back. news: the lines it carried.
type BeforeWake = Pick<Memory, 'freeSeen' | 'placeHeld' | 'remoteWas' | 'news'>
// A step returns nothing to go on, or how long until the next tick to stop this one there.
type Step = ($: EngineInterface, tick: Tick) => Promise<number | undefined>

const usagesOf = (limits: { kind: string; percentUsed: number; resetsAt?: string }[]): Usages => {
  const pick = (kind: string): Usage | null => {
    const limit = limits.find(l => l.kind === kind)
    return limit ? { percentUsed: limit.percentUsed, resetsAt: limit.resetsAt ?? null } : null
  }
  return { fiveHour: pick('five_hour'), sevenDay: pick('seven_day') }
}

const usageNow = async ($: EngineInterface): Promise<Usages> => usagesOf((await $.session.usage()).rateLimits)

// The board's usage as a reading, or null when it is missing or lacks a time.
const readingFrom = (value: unknown): Reading | null => {
  if (typeof value !== 'object' || value === null) return null
  const raw = value as Record<string, unknown>
  const usage = (part: unknown): Usage | null => {
    const u = part as Record<string, unknown> | null
    if (typeof u !== 'object' || u === null || typeof u.percentUsed !== 'number' || !Number.isFinite(u.percentUsed)) return null
    return { percentUsed: u.percentUsed, resetsAt: typeof u.resetsAt === 'string' ? u.resetsAt : null }
  }
  if (typeof raw.at !== 'string' || !Number.isFinite(Date.parse(raw.at))) return null
  return { at: raw.at, sevenDay: usage(raw.sevenDay), fiveHour: usage(raw.fiveHour) }
}

// The project root, never the working directory: a shell `cd` moves the latter (2026-10-14: the coordinator's
// `cd .claude/session-roles` stopped the board for good).
const projectRoot = async ($: EngineInterface) => slashes(await $.session.root())

const agreement: Step = async $ => {
  const found = await $.fs.exists(`${await projectRoot($)}/.claude/rules/sessions.md`)
  if (found && live.agreed === false && !live.toolRegistered) registerSessionsTool($) // j159: set up since this session started; j164: once
  live.agreed = found
  return found ? undefined : AGREEMENT_RECHECK_MS
}

// Windows names itself in OS; elsewhere `uname -s` says Linux or Darwin.
const platformOf = async ($: EngineInterface): Promise<Platform> => {
  if ((await $.env.get('OS')) === 'Windows_NT') return 'windows'
  const ran = await $.process.run(['uname', '-s'], { timeoutMs: 15_000 })
  const name = ran.stdout.trim()
  return name === 'Linux' ? 'linux' : name === 'Darwin' ? 'mac' : 'other'
}

// The /sessions skill's own rule: `python` on Windows, `python3` elsewhere.
const python = () => (live.platform === 'windows' ? 'python' : 'python3')

// sessions.py tells sessions apart by Claude Code's process id, which a mod's child does not inherit: the
// child's parent is the engine, so a python child's getppid() is it (probe, 2026-10-13). Read once, by the first
// tick, measure or event: a reading or call before the first tick needs it too (R32).
const readPid = async ($: EngineInterface) => {
  if (live.platform === null) live.platform = await platformOf($)
  if (live.pid === null) {
    const ran = await $.process.run([python(), '-c', 'import os;print(os.getppid())'], { timeoutMs: 15_000 })
    live.pid = ran.stdout.trim() || null
  }
}

const enginePid: Step = async $ => {
  await readPid($)
  return undefined
}

const configFolder = async ($: EngineInterface) => {
  const home = slashes((await $.env.get('USERPROFILE')) ?? (await $.env.get('HOME')) ?? '')
  return slashes((await $.env.get('CLAUDE_CONFIG_DIR')) || `${home}/.claude`)
}

// Where the /sessions installer puts the skill: CLAUDE_CONFIG_DIR, else ~/.claude.
const sessionsScript = async ($: EngineInterface) => `${await configFolder($)}/skills/sessions/sessions.py`

// Once a day per project, by any of its sessions: `sessions.py backup` copies the database to
// session-roles/backup/ (seven kept). Marked before it runs, so a failing backup waits a day. Never stops the tick.
const backupProject = async ($: EngineInterface) => {
  const root = await projectRoot($)
  const key = `${BACKUP_KEY}${root}`
  const now = await $.clock.now()
  const mark = (await $.store.get(key)) as { at: number } | undefined
  if (mark && now - mark.at < TIDY_EVERY_MS) return
  await $.store.set(key, { at: now })
  try {
    const ran = await runSessions($, ['backup'])
    const said = ran.stdout.trim().split('\n').join(' ').slice(0, 200)
    await note($, ran.exitCode === 0 ? `backup: ${said}` : `backup failed (exit ${ran.exitCode}): ${said}`)
  } catch (error) {
    await note($, `backup failed: ${String(error).slice(0, 160)}`)
  }
}

// Once a day, between all sessions on this machine: subagent transcripts past `subagentDays` deleted, Claude Code's
// conversation retention set to `conversationDays` (sessions.py tidy). Marked before it runs, so a failing tidy
// waits a day; a changed setting runs it at once. Never stops the tick: the board matters more. The project's
// daily backup runs first.
const tidy: Step = async $ => {
  await backupProject($)
  const now = await $.clock.now()
  const { subagentDays, conversationDays } = live.keep
  const mark = (await $.store.get(TIDY_KEY)) as { at: number; subagentDays: number; conversationDays: number } | undefined
  const same = mark && mark.subagentDays === subagentDays && mark.conversationDays === conversationDays
  if (same && now - mark.at < TIDY_EVERY_MS) return undefined
  await $.store.set(TIDY_KEY, { at: now, subagentDays, conversationDays })
  try {
    const argv = [python(), await sessionsScript($), 'tidy', '--subagent-days', String(subagentDays),
      '--conversation-days', String(conversationDays)]
    const ran = await $.process.run(argv, { cwd: await projectRoot($), timeoutMs: 120_000 })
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
const tokens: Step = async $ => {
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

// sessions.py run as this session: its id and Claude Code's process id say who asks (the coordinator's commands
// refuse anyone else).
const runSessions = async ($: EngineInterface, args: string[], timeoutMs = 60_000, stdin?: string) => {
  const env: Record<string, string> = { CLAUDE_CODE_SESSION_ID: await $.session.id() }
  if (live.pid) env.CLAUDE_PID = live.pid
  return $.process.run([python(), await sessionsScript($), ...args], {
    cwd: await projectRoot($),
    env,
    timeoutMs,
    ...(stdin === undefined ? {} : { stdin }),
  })
}

// The usage budget (spec B3): a reading on the board newer than the ledger's goes to `sessions.py budget`, which
// counts today's share of the week; spent, decide tells the user and the coordinator once, and nothing pauses (j275).
// After the board (it carries the reading, R9): its write changes sessions.db, so the next beat shows the spend. A
// failed run is tried again next tick.
const readUsage = (tick: Tick): Reading | null => readingFrom(tick.board?.usage)

const budget: Step = async ($, tick) => {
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
    await note($, `today's usage share spent (${worth}): a warning, the day runs on`)
  }
  return undefined
}

// j74: every FABLE_READ_MS the coordinator starts `sessions.py usage --fable`, which records the Fable weekly window
// on its account; the next board carries it. Not awaited: the probe takes seconds, the tick never waits on it.
const fableFailed = async ($: EngineInterface, why: string) => {
  const now = await $.clock.now()
  if (live.fableNotedAt !== null && now - live.fableNotedAt < FABLE_NOTE_MS) return
  live.fableNotedAt = now
  await note($, `Fable reading failed ${why.slice(0, 160)}`)
}

// j116 D5: every FABLE_NEAR_MS while the board's last reading sits just under the share (fableReadEvery).
const readFable: Step = async ($, tick) => {
  if (!live.dashboard) return undefined
  const now = await $.clock.now()
  if (live.fableReadAt !== null && now - live.fableReadAt < fableReadEvery(tick.board?.fableGuard, FABLE_READ_MS)) return undefined
  startFableReading($, now)
  return undefined
}

// j108 final I1: a held main-loop step, any session: a reading every FABLE_NEAR_MS while the hold steps, so the share
// stops it before overshoot; the stamp is the coordinator's too (one reading serves both). Not awaited.
const heldReading = async ($: EngineInterface) => {
  const now = await $.clock.now()
  if (live.fableReadAt !== null && now - live.fableReadAt < fableReadEvery(null, FABLE_READ_MS, true)) return
  startFableReading($, now)
}

const startFableReading = ($: EngineInterface, now: number) => {
  live.fableReadAt = now
  runSessions($, ['usage', '--fable'], FABLE_TIMEOUT_MS).then(
    ran => ran.exitCode === 0 ? undefined : fableFailed($, `(exit ${ran.exitCode}): ${(ran.stdout + ran.stderr).trim()}`),
    error => fableFailed($, `: ${String(error)}`),
  ).catch(() => {})
}

// j116 D3-D4: the Fable spend guard, every session. A Fable step or spawn asks `sessions.py fable` for the verdict (one
// run per FABLE_VERDICT_MS, shared by the steps meanwhile) and goes out on opus when it says so. Who is there is read
// from the surfaces at each step (fable.ts presenceOf: headless -> opus always, C1; unattended, I1/M13); sessions.py's
// own checks cover the rest.
const FABLE_MAIN = '' // the main loop's key in live.fableLines; an agent's is its id

// The verdict run; null when it failed (noted at most once an hour): unknown by D2.
const askFable = async ($: EngineInterface, presence: Presence): Promise<FableGuard | null> => {
  let said: string
  try {
    const args = ['fable', '--json', '--refresh', ...(presence === 'unattended' ? ['--unattended'] : [])]
    const ran = await runSessions($, args, FABLE_VERDICT_TIMEOUT_MS)
    const verdict = ran.exitCode === 0 ? parseVerdict(ran.stdout) : null
    if (verdict !== null) return verdict
    said = `(exit ${ran.exitCode}): ${(ran.stdout + ran.stderr).trim()}`
  } catch (error) {
    said = `: ${String(error)}`
  }
  const now = await $.clock.now()
  if (live.fableVerdictNotedAt === null || now - live.fableVerdictNotedAt >= FABLE_NOTE_MS) {
    live.fableVerdictNotedAt = now
    await note($, `Fable verdict failed ${said.slice(0, 160)}`)
  }
  return null
}

const fableVerdict = async ($: EngineInterface, presence: Presence): Promise<FableGuard | null> => {
  if (live.fableAsking !== null) return live.fableAsking
  const now = await $.clock.now()
  if (live.fableAsking !== null) return live.fableAsking // another step started the run while this one read the clock
  if (live.fableVerdictAt !== null && now - live.fableVerdictAt < FABLE_VERDICT_MS) return live.fableVerdict
  live.fableVerdictAt = now
  const asking = askFable($, presence).then(fresh => {
    if (fresh !== null) live.fableGood = { verdict: fresh, at: now }
    return fresh ?? heldVerdict(live.fableGood, now) // I2: a failed run keeps the last good verdict
  })
  live.fableAsking = asking
  try {
    live.fableVerdict = await asking
    return live.fableVerdict
  } finally {
    live.fableAsking = null
  }
}

// A Fable step's or spawn's outcome, and the line telling it (I7) when one is due. The process id is read outside the
// verdict run: its failure is the guard's own, which the hooks turn into "untouched".
type FableReading = { presence: Presence; verdict: FableGuard | null }
const fableReading = async ($: EngineInterface): Promise<FableReading> => {
  const presence = presenceOf(await $.session.surfaces(), live.mode === 'autonomous')
  if (presence === 'headless') return { presence, verdict: null } // C1: headless needs no verdict
  await readPid($)
  return { presence, verdict: await fableVerdict($, presence) }
}

const fableTell = async ($: EngineInterface, outcome: 'fable' | 'opus', verdict: FableGuard | null, presence: Presence) => {
  const told = telling(live.fableTold, outcome, verdict, await $.clock.now(), presence, live.mode === 'autonomous')
  live.fableTold = told.told
  return told.line
}

// M-5: a held step passes the reading it took; else one is taken here.
const fableJudge = async ($: EngineInterface, reading: FableReading | null = null): Promise<{ outcome: 'fable' | 'opus'; line: string | null }> => {
  const { presence, verdict } = reading ?? await fableReading($)
  const outcome = fableOutcome(verdict, presence)
  return { outcome, line: await fableTell($, outcome, verdict, presence) }
}

// j108 D3: in an autonomous project a key session's main loop goes out on Fable for the turn: decided at the turn's
// first main step by the verdict's main loop, then each step up before j116's guard (fableStep), which takes it down
// on any cause. A key session kept on its own model by a cause is told. Agent steps, a Fable main loop: as they were.
// Mode no longer autonomous mid-turn (M-2): the hold clears. Returns the reading it took, for j116's guard (M-5).
const fableMain = async ($: EngineInterface, e: TurnStepInput): Promise<{ step: TurnStepInput; reading: FableReading | null }> => {
  if (e.agentId !== undefined) return { step: e, reading: null }
  let reading: FableReading | null = null
  if (!live.fableHoldDecided) {
    live.fableHoldDecided = true
    if (live.mode === 'autonomous' && !isFable(e.model)) {
      reading = await fableReading($)
      const { presence, verdict } = reading
      if (presence !== 'headless' && upRewrite(e.model, verdict, false) !== null) live.fableHold = { ownModel: e.model }
      else if (presence !== 'headless' && verdict?.key === true && (verdict.cause ?? null) !== null) {
        const line = await fableTell($, 'opus', verdict, presence)
        if (line !== null) fableQueue(FABLE_MAIN, line)
      }
    }
  }
  const hold = live.fableHold
  if (hold === null) return { step: e, reading }
  if (live.mode !== 'autonomous') {
    live.fableHold = null
    return { step: e, reading }
  }
  if (e.model !== hold.ownModel) return { step: e, reading } // final I2: a side call, not the main loop: j116 per step
  reading ??= await fableReading($)
  const model = upRewrite(hold.ownModel, reading.verdict, true)
  if (model === null) live.fableHold = null
  else await heldReading($)
  return { step: model === null ? e : { ...e, model }, reading }
}

// Order per step (j108 D3): up first, then j116's guard on the rewritten step. Either's failure: the step as it was.
// An up-rewritten step the guard takes down goes out as it came (M-1: the session's own model), never opus for it;
// one that came on Fable keeps the guard's opus.
const fableSteps = async ($: EngineInterface, e: TurnStepInput): Promise<TurnStepInput> => {
  const { step: up, reading } = await fableMain($, e)
  const step = await fableStep($, up, reading)
  return up !== e && !isFable(step.model) && !isFable(e.model) ? e : step
}

// j108 D3, review I2: in a held turn the main loop's `inherit` spawn would get its Fable: it starts on the session's
// own model, no verdict asked. A nested agent's spawn (parentAgentId set, I-1): its parent's model, j116 D4 as before.
// No model: the agent definition's own stands (its Fable steps pass j116's guard).
const heldSpawn = (e: AgentSpawnInput): AgentSpawnInput =>
  live.fableHold !== null && e.model === 'inherit' && e.parentAgentId === undefined && !e.resume && !e.fork
    ? { ...e, model: live.fableHold.ownModel }
    : e

// M11: an agent that ended waits on no Agent call any more; its lines no call took go to the main loop (an Agent
// result naming no agent would lose them). A nested agent's line its parent agent's call took stays there (ruling).
const fableAgentEnded = (id: string) => {
  live.fableForeground.delete(id)
  const lines = live.fableLines.get(id) ?? []
  live.fableLines.delete(id)
  if (lines.length > 0) live.fableLines.set(FABLE_MAIN, [...(live.fableLines.get(FABLE_MAIN) ?? []), ...lines])
}

const fableQueue = (key: string, line: string) => live.fableLines.set(key, [...(live.fableLines.get(key) ?? []), line])
const fableTake = (key: string): string[] => {
  const lines = live.fableLines.get(key) ?? []
  live.fableLines.delete(key)
  return lines
}

// I7: the lines as context the model reads after a tool's result (a PostToolUse hook's additionalContext): the main
// loop's on its next tool call; an agent's on the Agent call that started it, read by its parent. A refused call
// carries none: they wait. Cannot throw (it runs after `next`).
const withFableLines = <R extends { deny?: unknown; context?: readonly string[] }>(e: { tool: string; agentId?: string }, result: R): R => {
  if (result.deny !== undefined) return result
  const lines: string[] = []
  if (e.tool === 'Agent') {
    const id = agentIdOf(result)
    if (id !== null) {
      live.fableForeground.delete(id) // finished, or it answered at its start: no longer waiting on this call
      lines.push(...fableTake(id))
    }
  }
  if (e.agentId === undefined) lines.push(...fableTake(FABLE_MAIN))
  return lines.length === 0 ? result : { ...result, context: [...(result.context ?? []), ...lines] }
}

// D3: a Fable step goes out on opus when the verdict says so. Its line goes where it is read soonest: a foreground
// agent's own Agent call (its parent reads that result), else the main loop (a background agent's call answered at
// its start).
const fableStep = async ($: EngineInterface, e: TurnStepInput, reading: FableReading | null = null): Promise<TurnStepInput> => {
  if (!isFable(e.model)) return e
  const { outcome, line } = await fableJudge($, reading)
  if (line !== null) fableQueue(e.agentId !== undefined && live.fableForeground.has(e.agentId) ? e.agentId : FABLE_MAIN, line)
  return outcome === 'opus' ? { ...e, model: opusFor(e.model) } : e // M2: a context suffix carries over
}

// D4: a spawn naming Fable, or inheriting from a Fable parent, starts on opus when the verdict says so. No model: its
// steps decide (D3); so do a resume's (its model is fixed) and a fork's (it always inherits).
const fableSpawn = async ($: EngineInterface, e: AgentSpawnInput): Promise<{ spawn: AgentSpawnInput; line: string | null }> => {
  if (e.resume || e.fork) return { spawn: e, line: null }
  if (!isFable(e.model) && !(e.model === 'inherit' && isFable(e.parentModel))) return { spawn: e, line: null }
  const { outcome, line } = await fableJudge($)
  return { spawn: outcome === 'opus' ? { ...e, model: opusFor(isFable(e.model) ? e.model : e.parentModel) } : e, line }
}

// j68: in an autonomous project the mod rolls the day itself at the project's start hour, before it reads the board,
// so the board shows the new day. The previous board says the mode: a first tick rolls nothing. A failed roll is
// noted; the tick goes on.
const rollTheDay: Step = async $ => {
  if (!live.dashboard || live.mode !== 'autonomous') return undefined
  try {
    const ran = await runSessions($, ['day', 'roll', '--json'])
    const said = (ran.stdout + ran.stderr).trim().split('\n').join(' ').slice(0, 160)
    if (ran.exitCode !== 0) {
      await note($, `day roll failed (exit ${ran.exitCode}): ${said}`)
      return undefined
    }
    let reply: { rolled?: unknown; day?: unknown; dropped?: unknown }
    try {
      reply = JSON.parse(ran.stdout.trim().split('\n').pop() ?? '')
    } catch {
      await note($, `day roll failed: unreadable answer: ${said}`)
      return undefined
    }
    if (reply.rolled === true && typeof reply.day === 'string') {
      const dropped = Array.isArray(reply.dropped) ? reply.dropped.filter((d): d is string => typeof d === 'string') : []
      live.roll = { day: reply.day, dropped }
      await note($, `day rolled: ${reply.day}, dropped ${dropped.join(', ') || 'none'}`)
    }
  } catch (error) {
    await note($, `day roll failed: ${String(error).slice(0, 160)}`)
  }
  return undefined
}

const readTheBoard: Step = async ($, tick) => {
  const ran = await runSessions($, ['board', '--json'])
  const got = readBoard(ran.exitCode, ran.stdout)
  if ('error' in got) {
    tick.error = got.error
    await note($, `board failed: ${got.error.slice(0, 160)}`)
    return live.dashboard ? undefined : ROLE_RECHECK_MS
  }
  tick.board = got.board
  tick.placeChanges = live.placeChanges
  live.boardReadAt = await $.clock.now()
  live.jobs = got.board.jobs ?? []
  live.dayOpen = !!got.board.day?.open
  live.mode = got.board.projectMode?.mode ?? null
  const { gates, bad } = compileGates(got.board.gates)
  live.gates = gates
  if (bad.join('\n') !== live.badGates) {
    live.badGates = bad.join('\n')
    if (bad.length > 0) await note($, `gate patterns JavaScript cannot read, left out: ${bad.join(', ').slice(0, 160)}`)
  }
  const held = Date.parse(got.board.budget?.at ?? '') // the ledger's newest reading: after a reload, not given again
  if (Number.isFinite(held)) live.budgetAt = Math.max(live.budgetAt ?? held, held)
  const wasCoordinator = live.dashboard !== null
  live.roles = got.board.caller.isCoordinator ? `${slashes(got.board.project)}/.claude/session-roles` : null
  live.dashboard = live.roles && `${live.roles}/dashboard`
  if (live.dashboard && !wasCoordinator) await phoneAtTakeOver($) // j152: a phone attached before this read
  if (live.dashboard && !live.beating) {
    live.beating = true
    $.clock.every(BEAT_MS, () => {
      beat($).catch(error => note($, `beat failed: ${String(error).slice(0, 160)}`).catch(() => {}))
    })
  }
  // Each board read runs the day plan's routine step (j549 D3): what it grants goes out with no model call.
  if (live.dashboard && planOpen(got.board.day, live.boardReadAt)) tick.advance = await advancePlan($)
  await finishedCheck($, got.board).catch(error => note($, `finished check failed: ${String(error).slice(0, 160)}`))
  return live.dashboard ? undefined : ROLE_RECHECK_MS
}

// j161 4c, every session, its own job only: after its `(jN)` commit, idle the board's closeIdleMinutes (from that
// commit or its last turn, whichever is later; never while busy), the job still its current one and open, and the
// commit after the job reached review or gates or its status doing nothing: one prompt. `finished` in the store
// holds the commit told, by session: one prompt per hash; a new commit re-arms. A closed job's commit is forgotten.
const finishedCheck = async ($: EngineInterface, board: Board) => {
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
  if (live.busySince !== null && now - live.busySince < BUSY_EXPIRES_MS) return
  if (live.asked !== null || live.finishedSending === commit.hash) return // review I3: a question waits on the user
  // N1: an agent at work or a call still running is no idle time (the prompt would queue and enter at the turn's end)
  if (live.toolsInFlight > 0 || agentsRunning(live.agents, now) > 0) return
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
  let submitted: ReturnType<typeof $.prompt.submit>
  live.finishedSending = commit.hash
  try {
    submitted = $.prompt.submit({ text })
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
const writeLiveList: Step = async ($, tick) => {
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
    await $.fs.write(path, JSON.stringify(rows))
  } catch (error) {
    await note($, `live list not written: ${String(error).slice(0, 160)}`).catch(() => {})
  }
  return undefined
}

// The day open and not paused: advance's fill runs only then (spec D2 step 3), so the mod runs it only then.
const planOpen = (day: Board['day'] | null, now: number) =>
  !!day?.open && !(day.pausedUntil && Date.parse(day.pausedUntil) > now)

// One `sessions.py advance --json`, given up after ADVANCE_TIMEOUT_MS (a hung run counts as failed). Null: no answer.
const advanceOnce = ($: EngineInterface): Promise<{ advance: Advance | null; why: string }> => new Promise(resolve => {
  const timer = $.clock.after(ADVANCE_TIMEOUT_MS, () => resolve({ advance: null, why: 'timed out' }))
  runSessions($, ['advance', '--json'], ADVANCE_TIMEOUT_MS).then(ran => {
    timer.cancel()
    const advance = parseAdvance(ran.exitCode, ran.stdout)
    resolve({ advance, why: advance ? '' : `exit ${ran.exitCode}: ${(ran.stdout + ran.stderr).trim().slice(0, 160)}` })
  }, error => {
    timer.cancel()
    resolve({ advance: null, why: String(error).slice(0, 160) })
  })
})

// Advance, one run at a time (a board read's and a Done's may overlap), then its grants sent as the mod's Carry on is.
const advancePlan = async ($: EngineInterface): Promise<Advance | null> => {
  // Counted inside the chain: a reopen awaiting the chain sees every advance done before it (review I1).
  const run = live.advanceChain.then(() => advanceOnce($)).then(ran => {
    if (ran.advance === null || ran.advance.sends.length > 0) live.placeChanges++
    return ran
  })
  live.advanceChain = run.catch(() => {})
  const { advance, why } = await run
  if (advance === null) {
    if (why !== live.advanceSaid) await note($, `advance failed (${why})`)
    live.advanceSaid = why
    return null
  }
  live.advanceSaid = ''
  for (const entry of [...advance.cleared, ...advance.sends, ...advance.released])
    if (entry.address) live.addressNames.set(addressKey(entry.address), entry.name)
  for (const r of advance.released) await note($, `released ${r.name}`)
  for (const l of advance.lapsed ?? []) await note($, `grant lapsed: ${l.name}`)
  for (const s of advance.sends) {
    try {
      const sent = await $.session.send({ to: { sessionId: s.sessionId }, text: s.text })
      await note($, sent.isDelivered ? `granted ${s.name}` : `granted ${s.name}, not delivered: ${sent.reason}`)
    } catch (error) {
      await note($, `granted ${s.name}, send failed: ${String(error).slice(0, 120)}`)
    }
  }
  return advance
}

// While this session beats for the coordinator (its board read this recent): the /loop guard's test (j546).
const beatsForCoordinator = async ($: EngineInterface) =>
  live.dashboard !== null && live.boardReadAt !== null && (await $.clock.now()) - live.boardReadAt < BEAT_FRESH_MS

// Deletes this session's bare /loop heartbeat jobs (j78): 'ended' once every one went; 'none': CronList holds none (the
// loop is gone already); 'failed': a check short of allow (a dialog would open), an error or a throw. Each call asked
// first.
type LoopEnd = 'ended' | 'none' | 'failed'
const endLoopOnce = async ($: EngineInterface): Promise<LoopEnd> => {
  try {
    if ((await $.tool.check({ tool: 'CronList', input: {} })).decision !== 'allow') return 'failed'
    const listed = await $.tool.call({ tool: 'CronList' })
    if (listed.deny !== undefined || listed.isError) return 'failed'
    const jobs = (listed.result as { jobs?: { id?: unknown; prompt?: unknown }[] } | undefined)?.jobs
    if (!Array.isArray(jobs)) return 'failed' // an answer shape the mod does not know: only a real empty list is 'none'
    const ids = jobs.filter(j => typeof j.id === 'string' && typeof j.prompt === 'string' && j.prompt.trim() === LOOP_TICK)
      .map(j => j.id as string)
    if (ids.length === 0) return 'none'
    for (const id of ids) {
      if ((await $.tool.check({ tool: 'CronDelete', input: { id } })).decision !== 'allow') return 'failed'
      const deleted = await $.tool.call({ tool: 'CronDelete', id })
      if (deleted.deny !== undefined || deleted.isError) return 'failed'
    }
    return 'ended'
  } catch {
    return 'failed'
  }
}

// One at a time (ticks may overlap), each given up as 'failed' after LOOP_CALL_TIMEOUT_MS: the hook never hangs.
const endLoop = ($: EngineInterface): Promise<LoopEnd> => {
  const run = live.loopChain.then(() => new Promise<LoopEnd>(resolve => {
    const timer = $.clock.after(LOOP_CALL_TIMEOUT_MS, () => resolve('failed'))
    void endLoopOnce($).then(result => {
      timer.cancel()
      resolve(result)
    })
  }))
  live.loopChain = run
  return run
}

// A routine Done from another session (spec D3): held, the reason, once advance after the settle answered and the
// sender's place does not leak; else null, and it is delivered. Needs are no reason to deliver: decide's deduped
// `free` and `needs:<sig>` wake for them, the digest in that wake, so a standing need costs no turn per Done.
// `signal`: the dispatch's. Aborted mid-settle or mid-advance (the budget ran out and the hook's .catch delivered it, or
// a hook above answered): nothing held, one note, and the wait for advance given up (its run goes on, its sends too).
const holdRoutineDone = async (
  $: EngineInterface, e: { text: string; origin: { kind: string }; agentId?: string }, signal: AbortSignal,
): Promise<string | null> => {
  if (!live.holdDone || e.agentId !== undefined) return null
  if (e.origin.kind !== 'peer-send-message' && e.origin.kind !== 'peer') return null
  if (!(await beatsForCoordinator($))) return null
  if (!live.saidDoneShape) {
    live.saidDoneShape = true
    await note($, `a peer's message arrives as: ${e.text.slice(0, DONE_SHAPE_CHARS)}`)
  }
  if (!isRoutineDone(e.text)) return null
  const delivery = deliveryOf(e.text)
  const sender = senderOf(delivery, live.jobs)
  if (sender === null) return null
  // Closed: nothing would wake for the digest. Paused: held, the next turn carries it.
  if (!live.dayOpen) return null
  const at = await $.clock.now()
  const abandoned = new Promise<null>(resolve => {
    if (signal.aborted) resolve(null)
    else signal.addEventListener('abort', () => resolve(null), { once: true })
  })
  const settled = await $.clock.sleep(DONE_SETTLE_MS, { signal }).then(() => true, () => false)
  const advance = settled ? await Promise.race([advancePlan($), abandoned]) : null
  if (signal.aborted) {
    await note($, DONE_CUT_SHORT)
    return null
  }
  if (advance === null || leaksPlace(advance, sender)) return null
  // By address: the name an advance answer gave either of them (this one's included), else the first address.
  const name = 'addresses' in sender
    ? (sender.addresses.map(a => live.addressNames.get(addressKey(a))).find(n => n !== undefined) ?? sender.addresses[0])
    : sender.name
  await changeHeld($, held => [...held, { at, sender: name, body: delivery.body }])
  await note($, `held a routine Done from ${name}`)
  return DONE_HELD
}

// The held Dones, in $.store by project. Every read and write in turn (an in-process chain), so a hold and a clear
// never drop each other's change; the first of a load moves an older load's $.state list in.
const withHeld = <T>($: EngineInterface, work: (key: string, held: CoordinatorHeldDone[]) => Promise<T>): Promise<T> => {
  const run = live.heldChain.then(async () => {
    const key = `${HELD_DONES_KEY}${await projectRoot($)}`
    if (!live.heldMoved) {
      live.heldMoved = true
      await moveStateHeld($, key).catch(error => note($, `held Dones not moved from $.state: ${String(error).slice(0, 120)}`))
    }
    return work(key, ((await $.store.get(key)) as CoordinatorHeldDone[] | undefined) ?? [])
  })
  live.heldChain = run.catch(() => {})
  return run
}
const readHeld = ($: EngineInterface) => withHeld($, async (_key, held) => held)
const changeHeld = ($: EngineInterface, change: (held: CoordinatorHeldDone[]) => CoordinatorHeldDone[]) =>
  withHeld($, (key, held) => $.store.set(key, change(held)))

// Oldest first, none twice (a move that stopped between its two writes is made again by the next load).
const moveStateHeld = async ($: EngineInterface, key: string) => {
  const { value: old = [] } = await $.state.get(HELD_DONES_STATE)
  if (old.length === 0) return
  const kept = ((await $.store.get(key)) as CoordinatorHeldDone[] | undefined) ?? []
  const keys = new Set(kept.map(heldKey))
  await $.store.set(key, [...kept, ...old.filter(h => !keys.has(heldKey(h)))].sort((a, b) => a.at - b.at))
  await $.state.set(HELD_DONES_STATE, [])
}

// The page itself, from the plugin into the project, only where it changed.
const copyPageFiles = async ($: EngineInterface, from: string, to: string) => {
  for (const file of PAGE_FILES) {
    const text = await $.fs.read(`${$.plugin.root}/${from}/${file}`)
    let old: string | null = null
    try {
      old = await $.fs.read(`${to}/${file}`)
    } catch {
      // Not copied yet.
    }
    if (old !== text) await $.fs.write(`${to}/${file}`, text)
  }
}

// j166: the mod loads in place from its folder, so an install or pull changes the page's files under a running
// coordinator. Their names, sizes and times, one listing a folder each tick; a new stamp copies again. A folder that
// cannot be listed stamps the same each time: copied once a load, as before.
const pageStamp = async ($: EngineInterface) => {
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

const copyPage: Step = async $ => {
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
const heavy: Step = async ($, tick) => {
  if (!tick.board) return undefined
  if (await screenShareOn($)) tick.heavy = true
  if (tick.heavy || live.heavyPrograms.length === 0) return undefined
  const windows = live.platform === 'windows'
  const ran = await $.process.run(windows ? ['tasklist', '/FO', 'CSV', '/NH'] : ['ps', '-A', '-o', 'comm='], { timeoutMs: 15_000 })
  tick.heavy = isRunning(windows ? tasklistNames(ran.stdout) : psNames(ran.stdout), live.heavyPrograms)
  return undefined
}

// memory: and notices: by project path (j187): a folder name collides across projects and changes on a rename. A
// value kept under the folder name (before j187) is read once, moved under the path, the old key deleted.
const byProject = async <T>($: EngineInterface, prefix: string, name: string): Promise<{ key: string; value: T | undefined }> => {
  const key = `${prefix}${(await projectRoot($)).replace(/^[a-z]:/, drive => drive.toUpperCase())}` // VS Code says c:, the CLI C:
  const value = (await $.store.get(key)) as T | undefined
  if (value !== undefined) return { key, value }
  const old = (await $.store.get(`${prefix}${name}`)) as T | undefined
  if (old === undefined) return { key, value }
  await $.store.set(key, old)
  await $.store.delete(`${prefix}${name}`)
  return { key, value: old }
}

const think: Step = async ($, tick) => {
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
  live.nudgeRefused = []
  tick.memoryKey = key
  return undefined
}

// Memory is kept only after the notifications and the wake have gone: a step that fails before this leaves the
// last memory, so the next tick decides the same again (Fable review I4).
const remember: Step = async ($, tick) => {
  if (tick.decision && tick.memoryKey) {
    await reopen($, tick).catch(error => note($, `reopen failed: ${String(error).slice(0, 160)}`))
    await closeStep($, tick).catch(error => note($, `close failed: ${String(error).slice(0, 160)}`))
    await $.store.set(tick.memoryKey, tick.decision.memory)
    live.roll = null // j68: the stored memory holds the roll now; a tick that failed before here gives it decide again
  }
  return undefined
}

// j161 Part 2 (reopen on grant): the coordinator's own tick, before its memory is kept. decide.ts's reopenChoice picks
// the session; `sessions.py busy` exit 75 (a heavy program, a busy machine) holds the write to a later tick; the write
// is reopen.json {id, at} beside the board's data, counted in memory `reopens`. Sessions whose last try today did not
// start go to reopen-failed.json (written only when it changes), which sessions.py turns into a Needs-you line.
const reopen = async ($: EngineInterface, tick: Tick) => {
  const board = tick.board
  const memory = tick.decision?.memory
  if (!board || !memory || !live.dashboard || !board.caller.isCoordinator) return
  const now = await $.clock.now()
  const choice = reopenChoice(board, memory.reopens ?? {}, now)
  memory.reopens = choice.reopens
  const folder = `${await projectRoot($)}/.claude/session-roles/dashboard`
  const failed = JSON.stringify(choice.failed)
  const before = await $.fs.read(`${folder}/${REOPEN_FAILED}`).catch(() => null)
  if (before !== failed && (before !== null || Object.keys(choice.failed).length > 0))
    await $.fs.write(`${folder}/${REOPEN_FAILED}`, failed)
  if (!choice.target || !board.today) return
  // I1: an advance since the board read (this tick's, a Done's) that granted or failed may hold the free place now.
  const placesMoved = async () => {
    await live.advanceChain
    return live.placeChanges !== tick.placeChanges
  }
  const heldByAdvance = `reopen of ${choice.target.name} held: an advance since the board read granted or failed`
  if (await placesMoved()) return note($, heldByAdvance)
  const busy = await runSessions($, ['busy'], 30_000)
  if (busy.exitCode !== 0) { // m1: only a clean 0 lets it go; 75 busy, else the check itself failed
    await note($, `reopen of ${choice.target.name} held: ` + (busy.exitCode === 75
      ? 'sessions.py busy says the machine is busy' : `sessions.py busy failed (exit ${busy.exitCode})`))
    return
  }
  if (await placesMoved()) return note($, heldByAdvance)
  // M-a: clock read again after the waits: the extension drops an ask older than ASK_FRESH_MS (vscode-board board.ts).
  const written = await $.clock.now()
  await $.fs.write(`${folder}/${REOPEN_ASK}`, JSON.stringify({ id: choice.target.id, at: iso(written) }))
  memory.reopens = reopenWritten(memory.reopens, choice.target.id, board.today.date, written)
  await note($, `reopen asked: ${choice.target.name}`)
}

// j169 D6 (close when idle): the coordinator's own tick, after reopen, before its memory is kept. First the sessions an
// earlier close-ask took: gone from the board -> news for the next wake (closedNews). Then decide.ts's closeChoice
// picks at most one running row the board marks autoClose; `sessions.py close-ask` re-checks it and writes close.json
// for the claude-board extension. Exit 0: counted, remembered by name; exit 2: the board moved, refusal noted, not
// counted; any other exit, or a run that throws (timeout, denial: t2m3): noted, counted (a run that keeps failing
// stops at CLOSE_ATTEMPTS). No busy hold: a close frees memory.
const closeStep = async ($: EngineInterface, tick: Tick) => {
  const board = tick.board
  const memory = tick.decision?.memory
  if (!board || !memory || !live.dashboard || !board.caller.isCoordinator) return
  const told = closedNews(board, memory.closeAsked, memory.closes, memory.news)
  memory.closeAsked = told.asked
  memory.news = told.news
  const choice = closeChoice(board, memory.closes, await $.clock.now())
  memory.closes = choice.closes
  const target = choice.target
  if (!target) return
  let ran: Awaited<ReturnType<typeof runSessions>>
  try {
    ran = await runSessions($, ['close-ask', target.id], 30_000)
  } catch (error) {
    memory.closes = closeAsked(memory.closes, target.id, target.startedAt)
    return note($, `close of ${target.name} failed: ${String(error).slice(0, 160)}`)
  }
  const said = (ran.stdout + ran.stderr).trim().split('\n')[0].slice(0, 160)
  if (ran.exitCode === 2) return note($, `close of ${target.name} refused: ${said}`)
  memory.closes = closeAsked(memory.closes, target.id, target.startedAt)
  if (ran.exitCode !== 0) return note($, `close of ${target.name} failed (exit ${ran.exitCode})${said ? `: ${said}` : ''}`)
  memory.closeAsked = { ...memory.closeAsked, [target.id]: target.name }
  await note($, `close asked: ${target.name}`)
}

// The notifications, numbered and kept (the last twenty, across reloads), for the side bar to raise where the
// system's own cannot reach: a VS Code window on a remote machine.
const recordNotices = async ($: EngineInterface, project: string, toasts: Toast[]): Promise<Notice[]> => {
  const { key, value } = await byProject<{ last: number; items: Notice[] }>($, 'notices:', project)
  const kept = value ?? { last: 0, items: [] }
  if (toasts.length === 0) return kept.items
  const at = iso(await $.clock.now())
  let last = kept.last
  const items = [...kept.items, ...toasts.map(toast => ({ id: ++last, at, title: toast.title, text: toast.text }))]
  await $.store.set(key, { last, items: items.slice(-NOTICES_KEPT) })
  return items.slice(-NOTICES_KEPT)
}

// Linux with no desktop (a server reached over SSH): notify-send has nowhere to show.
const headless = async ($: EngineInterface) =>
  live.platform === 'linux' && !(await $.env.get('DISPLAY')) && !(await $.env.get('WAYLAND_DISPLAY'))

const notify: Step = async ($, tick) => {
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

// One toast, every caller's (MODS.md lists this one notification command). A failure is a note, never a throw: one
// failed notification must not stop the rest of the tick, the wake and the page still go out.
const showToast = async ($: EngineInterface, toast: Toast) => {
  const command = toastCommand($.plugin.root, toast, live.platform ?? 'other')
  if (command === null) {
    await note($, `no notifier on this system: ${toast.title}`)
    return
  }
  try {
    const ran = await $.process.run(command.argv, { env: command.env, timeoutMs: 20_000 })
    await note($, `notified: ${toast.title}${ran.exitCode === 0 ? '' : ` (failed, exit ${ran.exitCode})`}`)
  } catch (error) {
    await note($, `notify failed: ${toast.title}: ${String(error).slice(0, 120)}`)
  }
}

// A stalled session's Carry on, from the coordinator's session with no model call (j100). One the engine does not
// deliver (the receiver's permission mode differs, it closed) wakes the coordinator next tick.
const nudge: Step = async ($, tick) => {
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

const wake: Step = async ($, tick) => {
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
  const digest = held.length === 0 ? null : digestText(held)
  const text = digest === null ? wakePrompt(reasons) : `${wakePrompt(reasons)}\n\n${digest}`
  $.prompt.submit({ text }).then(async result => {
    if (result.drop !== undefined) return refused()
    if (digest !== null && result.text.includes(digest)) await clearCarried($, held)
  }, refused)
  return undefined
}

// The held Dones a digest carried, by heldKey: one held while it was entering stays for the next.
const clearCarried = async ($: EngineInterface, carried: readonly CoordinatorHeldDone[]) => {
  const keys = new Set(carried.map(heldKey))
  await changeHeld($, now => now.filter(h => !keys.has(heldKey(h))))
}

const publish: Step = async ($, tick) => {
  if (!live.dashboard) return undefined
  const now = await $.clock.now()
  const hold = tick.decision?.memory.holdUntil ?? null
  // The freshest figures: the coordinator's own, as old as its last turn, or the newest any session wrote.
  const readAt = live.lastActiveMs === null ? null : iso(live.lastActiveMs)
  const reading = tick.reading ?? readUsage(tick)
  const usage =
    reading && (readAt === null || Date.parse(reading.at) > Date.parse(readAt))
      ? { fiveHour: reading.fiveHour, sevenDay: reading.sevenDay, readAt: reading.at }
      : { ...(tick.usage ?? { fiveHour: null, sevenDay: null }), readAt }
  const data: DashboardData = {
    board: tick.board ?? null,
    error: tick.error ?? null,
    usage,
    mod: {
      writtenAt: iso(now),
      nextTickAt: iso(now + TICK_MS),
      lastWake: live.lastWake,
      holdUntil: hold === null ? null : iso(hold),
      log: live.log,
      notices: tick.notices ?? [],
      requests: live.requests,
    },
  }
  await $.fs.write(`${live.dashboard}/board-data.js`, dataScript(data))
  return undefined
}

// The engine traces `$` only through direct calls to named functions, so the steps are called by name.
const STEP_NAMES = ['agreement', 'enginePid', 'tidy', 'tokens', 'rollTheDay', 'readTheBoard', 'writeLiveList', 'budget', 'readFable', 'copyPage', 'heavy', 'think', 'notify', 'nudge', 'wake', 'remember', 'publish']

const runStep = ($: EngineInterface, index: number, tick: Tick): Promise<number | undefined> => {
  switch (index) {
    case 0:
      return agreement($, tick)
    case 1:
      return enginePid($, tick)
    case 2:
      return tidy($, tick)
    case 3:
      return tokens($, tick)
    case 4:
      return rollTheDay($, tick)
    case 5:
      return readTheBoard($, tick)
    case 6:
      return writeLiveList($, tick)
    case 7:
      return budget($, tick)
    case 8:
      return readFable($, tick)
    case 9:
      return copyPage($, tick)
    case 10:
      return heavy($, tick)
    case 11:
      return think($, tick)
    case 12:
      return notify($, tick)
    case 13:
      return nudge($, tick)
    case 14:
      return wake($, tick)
    case 15:
      return remember($, tick)
    default:
      return publish($, tick)
  }
}

// The next tick in `ms`; an earlier one already set stands. Not while a tick runs: its end sets the next. One timer
// only: an extra self-scheduling chain doubled every toast and wake (Fable review 2026-10-13).
const schedule = async ($: EngineInterface, ms: number) => {
  if (live.tickRunning) return
  const at = (await $.clock.now()) + ms
  if (live.timer && live.dueAt !== null && live.dueAt <= at) return
  live.timer?.cancel()
  live.dueAt = at
  live.timer = $.clock.after(ms, () => {
    live.timer = null
    live.dueAt = null
    runTick($)
  })
}

const runTick = ($: EngineInterface) => {
  if (live.tickRunning) return
  const number = ++live.tick
  live.tickRunning = true
  live.pokedDuringTick = false
  const tick: Tick = {}
  const finish = (ms: number) => {
    if (live.tick !== number) return
    live.tickRunning = false
    if (live.dashboard !== null) refreshStatusLine($) // the coordinator's line is its day: new with each board
    schedule($, live.pokedDuringTick ? Math.min(ms, POKE_MS) : ms).catch(() => {})
  }
  const step = (index: number) => {
    $.clock.after(index === 0 ? 0 : STEP_MS, async () => {
      if (live.tick !== number) return
      let stop: number | undefined
      try {
        if (index === 0) live.tickStartedAt = await $.clock.now()
        if (index === 0 && live.firstTickAt === null) live.firstTickAt = live.tickStartedAt
        stop = await runStep($, index, tick)
      } catch (error) {
        await note($, `${STEP_NAMES[index]} failed: ${String(error).slice(0, 160)}`).catch(() => {})
        stop = TICK_MS
      }
      if (stop !== undefined) finish(stop)
      else if (index + 1 < STEP_NAMES.length) step(index + 1)
      else finish(TICK_MS)
    })
  }
  step(0)
}

// The session database's time and size (every record is in it since stage 1a; no .json is watched). Null when the
// folder cannot be listed.
const rolesSignature = async ($: EngineInterface, folder: string): Promise<string | null> => {
  try {
    const entries = await $.fs.list(folder)
    return entries
      .filter(entry => entry.kind === 'file' && entry.name === DB_FILE)
      .map(entry => `${entry.name}:${entry.mtimeMs}:${entry.size}`)
      .sort()
      .join('|')
  } catch {
    return null
  }
}

// The side bar's requests (spec B1): `.json` files in the dashboard's `requests` folder go to `sessions.py requests`,
// which applies and deletes them; then the board at once, so the side bar shows the change. A `.json.tmp` is still
// being written. A failed run waits a minute.
const applyRequests = async ($: EngineInterface) => {
  if (!live.dashboard || live.requesting) return
  const now = await $.clock.now()
  if (now < live.requestsRetryAt) return
  let waiting = false
  try {
    waiting = (await $.fs.list(`${live.dashboard}/requests`)).some(entry => entry.kind === 'file' && entry.name.endsWith('.json'))
  } catch {
    return // no folder: no requests yet
  }
  if (!waiting) return
  live.requesting = true
  try {
    const ran = await runSessions($, ['requests'])
    if (ran.exitCode !== 0) {
      live.requestsRetryAt = now + REQUESTS_RETRY_MS
      await note($, `requests failed (exit ${ran.exitCode}): ${(ran.stdout + ran.stderr).trim().slice(0, 160)}`)
      return
    }
    const results: RequestResult[] = []
    for (const line of ran.stdout.split('\n')) {
      try {
        const r = JSON.parse(line)
        if (typeof r?.id === 'string' && typeof r.ok === 'boolean' && typeof r.said === 'string')
          results.push({ id: r.id, ok: r.ok, said: r.said, at: iso(now) })
      } catch {
        // A blank line, or a stray one.
      }
    }
    live.requests = [...live.requests, ...results].slice(-REQUESTS_KEPT)
    for (const r of results) await note($, `request ${r.id}: ${r.said}`)
    if (live.tickRunning) live.pokedDuringTick = true
    else await schedule($, 0)
  } finally {
    live.requesting = false
  }
}

// Every ten seconds, in the coordinator session only: waiting side-bar requests are applied; a changed session file
// starts the next tick now; a tick running five minutes is given up (its callback died) and another started.
const beat = async ($: EngineInterface) => {
  await applyRequests($).catch(error => note($, `requests failed: ${String(error).slice(0, 160)}`))
  const now = await $.clock.now()
  if (live.tickRunning) {
    if (now - live.tickStartedAt < TICK_STALE_MS) return
    await note($, 'a tick ran five minutes without finishing; starting another')
    live.tick++
    live.tickRunning = false
    await schedule($, 0)
    return
  }
  if (!live.roles) return
  const signature = await rolesSignature($, live.roles)
  if (signature === null) return
  const changed = live.signature !== null && signature !== live.signature
  live.signature = signature
  if (changed) await schedule($, 0)
}

// A message for the coordinator: the board again in a few seconds, its sender's status written by then.
const poke = async ($: EngineInterface) => {
  if (!live.dashboard) return
  if (live.tickRunning) live.pokedDuringTick = true
  else await schedule($, POKE_MS)
}

// Every session, coordinator or not: its rate-limit reading, whenever a window moves a whole point, saved through
// `sessions.py usage` for the coordinator's usage budget (spec B2, J6). Only in a project set up for /sessions.
// F14: off the hook's path (`$.clock.after`), as runAsked; one run at a time, bounded by EVENT_TIMEOUT_MS.
type RateLimits = { kind: string; percentUsed: number; resetsAt?: string }[]
const writeUsage = async ($: EngineInterface, e: { rateLimits: RateLimits; changed: string[] }) => {
  if (!e.changed.includes('rateLimits') || e.rateLimits.length === 0) return
  live.usageNext = e.rateLimits
  const now = await $.clock.now()
  // N3: the flag is cleared only inside the callback; a dropped callback (session end, reload) must not block every later reading.
  if (live.usageRunning && now - live.usageRunAt < 2 * EVENT_TIMEOUT_MS) return
  const run = ++live.usageRun
  live.usageRunning = true
  live.usageRunAt = now
  $.clock.after(0, async () => {
    try {
      for (let limits = live.usageNext; limits !== null && live.usageRun === run; limits = live.usageNext) {
        live.usageNext = null
        await saveUsage($, limits).catch(error => note($, `usage failed: ${String(error).slice(0, 160)}`).catch(() => {}))
      }
    } finally {
      if (live.usageRun === run) live.usageRunning = false
    }
  })
}

const saveUsage = async ($: EngineInterface, rateLimits: RateLimits) => {
  const root = await projectRoot($)
  if (!(await $.fs.exists(`${root}/.claude/rules/sessions.md`))) return
  await readPid($) // a measure can come before the first tick (R32)
  const { fiveHour, sevenDay } = usagesOf(rateLimits)
  if (!fiveHour && !sevenDay) return
  const window = (flag: string, usage: Usage | null) =>
    usage ? [`--${flag}`, String(usage.percentUsed), ...(usage.resetsAt ? [`--${flag}-resets`, usage.resetsAt] : [])] : []
  const ran = await runSessions($, ['usage', ...window('seven-day', sevenDay), ...window('five-hour', fiveHour)], EVENT_TIMEOUT_MS)
  if (ran.exitCode !== 0) await note($, `usage failed (exit ${ran.exitCode}): ${(ran.stdout + ran.stderr).trim().slice(0, 160)}`)
}

// A call that may move a job's stage, to `sessions.py job --event-file` (spec J27): written to the project's events
// folder, then run and awaited (mapped calls only, ~0.3 s). A failed run is tried once more after 2 s unless the
// call was abandoned, then noted, as is an event that cannot be written. The call's result never changes; a throw
// here is the hook's .catch's.
const sendEvent = async ($: EngineInterface, event: JobEvent, signal?: AbortSignal) => {
  const root = await projectRoot($)
  if (!(await $.fs.exists(`${root}/.claude/rules/sessions.md`))) return
  await readPid($)
  const name = `${await $.clock.now()}-${Math.floor(Math.random() * 0x10000).toString(16).padStart(4, '0')}.json`
  const path = `${root}/.claude/session-roles/events/${name}`
  try {
    await $.fs.write(path, JSON.stringify(event))
  } catch (error) {
    await note($, `job event not written (${String(error).slice(0, 160)})`)
    return
  }
  let failure = ''
  for (let attempt = 0; attempt < 2; attempt++) {
    if (attempt > 0) {
      if (signal?.aborted) break
      await $.clock.sleep(EVENT_RETRY_MS, signal ? { signal } : undefined).catch(() => {})
      if (signal?.aborted) break
    }
    try {
      const ran = await runSessions($, ['job', '--event-file', path], EVENT_TIMEOUT_MS)
      if (ran.exitCode === 0) return
      failure = `exit ${ran.exitCode}: ${(ran.stdout + ran.stderr).trim().slice(0, 160)}`
    } catch (error) {
      failure = String(error).slice(0, 160)
    }
  }
  await note($, `job event failed (${failure})`)
}

// Warm and cold (spec 2026-10-17 D5): a model's message to a session gone cold re-writes its whole prompt cache, so it
// is filed in that session's queue instead (`sessions.py queue`, as this session, the message on standard input) and the
// send is refused with where it went. `sessions.py reach` judges; anything unclear lets the message go (a wrong refusal
// strands work, a wrong delivery costs one cold write): no answer in SEND_TIMEOUT_MS, an error, output that is no
// verdict, a filing that did not take. One line of the mod's log says so.
const SEND_TIMEOUT_MS = 5_000

const sendRun = async ($: EngineInterface, args: string[], stdin?: string) => {
  try {
    return await runSessions($, args, SEND_TIMEOUT_MS, stdin)
  } catch (error) {
    return { exitCode: -1, stdout: '', stderr: String(error) }
  }
}

const judgeSend = async ($: EngineInterface, e: { to: string; text: string }): Promise<string | null> => {
  if (!(await $.fs.exists(`${await projectRoot($)}/.claude/rules/sessions.md`))) return null
  await readPid($)
  if (live.pid === null) {
    await note($, 'send not checked: no process id') // the coordinator could not be told from a peer, and its sends would be filed
    return null
  }
  // Values as --opt=<value>: an address or a first line like `---` or `-v2` would else be read as an option.
  const asked = await sendRun($, ['reach', `--to=${e.to}`, '--json'])
  const reach = parseReach(asked.exitCode, asked.stdout)
  if (reach === null) {
    await note($, `send not checked (exit ${asked.exitCode}): ${(asked.stdout + asked.stderr).trim().slice(0, 120)}`)
    return null
  }
  const job = jobLine(e.text, reach.handBack)
  if (reach.allow || reach.id === null || job === null) return null
  const filed = await sendRun($, ['queue', reach.id, `--job=${job}`, '--text-file', '-'], e.text)
  const number = filedNumber(filed.exitCode, filed.stdout)
  if (number === null) {
    await note($, `send not filed (exit ${filed.exitCode}): ${(filed.stdout + filed.stderr).trim().slice(0, 120)}`)
    return null
  }
  await note($, `filed a message for ${reach.name ?? reach.id.slice(0, 8)} as j${number}: it is cold`)
  return coldRefusal(reach, number, e.text.length)
}

const paneIsPlaced = async ($: EngineInterface) => (await $.ui.panes()).some(open => open.id === PANE && open.isPlaced)

// The session's own line above its chat box (user 2026-10-15): `sessions.py here` prints it (job, clearance, next;
// the coordinator's day), nothing outside a /sessions project. Off the hook's path, one run at a time; asked for
// during a run, once more after it. An empty answer or a failed run clears the line.
const refreshStatusLine = ($: EngineInterface) => {
  if (live.statusLineRunning) {
    live.statusLineAgain = true
    return
  }
  live.statusLineRunning = true
  $.clock.after(0, async () => {
    try {
      do {
        live.statusLineAgain = false
        if (!(await $.fs.exists(`${await projectRoot($)}/.claude/rules/sessions.md`))) return
        await openPaneUnasked($)
        await pollScreenShare($)
        live.screenShare = await screenShareOn($)
        if (live.screenShare) { // D-F5: the line and the pane hold job titles and requests
          $.ui.status(undefined)
          live.lineShown = false
          $.ui.invalidate('ui.render')
          continue
        }
        await readPid($)
        const pane = await paneIsPlaced($)
        live.paneShown = pane
        let ran = await runSessions($, pane ? ['here', '--json'] : ['here'], STATUS_LINE_TIMEOUT_MS)
        let line = ''
        const here = pane && ran.exitCode === 0 ? parseHere(ran.stdout) : undefined
        if (pane && here !== undefined) {
          live.here = here
          live.paneError = null
          line = here?.line ?? ''
        } else if (pane) { // the pane keeps its data under a warning; the line comes from plain `here`
          const error = paneReadError(ran)
          if (error !== live.paneError) await note($, `pane: ${error}`)
          live.paneError = error
          ran = await runSessions($, ['here'], STATUS_LINE_TIMEOUT_MS)
        }
        live.screenShare = await screenShareOn($) // j88 N2: the run above can take seconds; the flag may have flipped in it
        if (pane) $.ui.invalidate('ui.render')
        if (here === undefined && ran.exitCode === 0) line = ran.stdout.split('\n')[0].trim()
        live.lineShown = !live.screenShare && line !== ''
        $.ui.status(live.lineShown ? line : undefined)
        await pollScreenShare($) // drawn now: looks while there is something to hide
        if (pane) schedulePaneRead($)
      } while (live.statusLineAgain)
    } catch (error) {
      await note($, `status line failed: ${String(error).slice(0, 160)}`).catch(() => {})
    } finally {
      live.statusLineRunning = false
    }
  })
}

// D-F5: a look at the switch every SCREEN_SHARE_POLL_MS while there is something to hide (a line, a pane) or the
// switch is on; a change hides or brings back the line and the pane within a look. Nothing drawn: the looks rest, and
// the next line read or pane draw starts them (a session with no line pays no timer).
const pollScreenShare = async ($: EngineInterface) => {
  const now = await $.clock.now()
  if (live.screenSharePolled && now - live.screenShareArmedAt <= SCREEN_SHARE_LOST_MS) return
  live.screenSharePolled = armScreenShareLook($, now)
}

// M1: the engine can refuse timers for a period: a refused `after` never fires (or throws). The next line read or pane
// draw past SCREEN_SHARE_LOST_MS arms a new chain; a late look of the old one then ends there.
const armScreenShareLook = ($: EngineInterface, now: number): boolean => {
  const chain = ++live.screenShareChain
  try {
    $.clock.after(SCREEN_SHARE_POLL_MS, () => lookAtScreenShare($, chain))
    live.screenShareArmedAt = now
    return true
  } catch {
    return false
  }
}

const lookAtScreenShare = async ($: EngineInterface, chain: number) => {
  if (chain !== live.screenShareChain) return
  try {
    const on = onFromText(await readText($).catch(() => undefined))
    if (on !== live.screenShare) {
      live.screenShare = on
      if (on) {
        $.ui.status(undefined)
        live.lineShown = false
        $.ui.invalidate('ui.render')
      } else {
        refreshStatusLine($) // its line read starts the looks again
      }
    }
  } finally {
    // j88 N3: the kit gives no close event; a look asks whether the pane is still placed, so a closed one lets the looks rest.
    if (live.paneShown) live.paneShown = await paneIsPlaced($).catch(() => true)
    const drawn = live.screenShare === true || live.lineShown || live.paneShown
    live.screenSharePolled = drawn && armScreenShareLook($, await $.clock.now().catch(() => live.screenShareArmedAt))
  }
}

// The pane's Open terminal (user, 2026-10-16): an ask beside the board's data, which the claude-board extension takes
// and opens the session's terminal as the board's term does. A pane cannot reach VS Code itself (a Link draws only
// https:). Still there 10 s on: no window took it, and the pane says so.
const askTerminal = async ($: EngineInterface, id: string) => {
  const file = `${await projectRoot($)}/.claude/session-roles/dashboard/${TERMINAL_ASK}`
  const ask = JSON.stringify({ id, at: new Date(await $.clock.now()).toISOString() })
  await $.fs.write(file, ask)
  if (live.terminalNote !== null) {
    live.terminalNote = null
    $.ui.invalidate('ui.render')
  }
  await $.clock.sleep(TERMINAL_ASK_WAIT_MS)
  const left = await $.fs.read(file).catch(() => null)
  if (left !== ask) return // taken, or a later press's
  live.terminalNote = 'Terminal not opened: no VS Code window took the ask. Reload the VS Code window (claude-board 0.8.0 or later).'
  $.ui.invalidate('ui.render')
}

// j116: the session pane opens by itself once a conversation, where it docks beside the chat (VS Code alone: a
// terminal drawing the session too would get it inline), unless the option is off. Kept in the store, so closed by
// the person it stays closed, a /reload-plugins included. `/session-pane` opens it anywhere, at any time.
const openPaneUnasked = async ($: EngineInterface) => {
  if (!live.paneOption || live.paneOpened) return
  const surfaces = await $.session.surfaces()
  if (!surfaces.includes('vscode') || surfaces.includes('terminal')) return
  live.paneOpened = true
  const id = await $.session.id()
  const opened = ((await $.store.get(PANE_OPENED_KEY)) as string[] | undefined) ?? []
  if (opened.includes(id)) return
  await $.store.set(PANE_OPENED_KEY, [...opened, id].slice(-PANE_OPENED_KEPT))
  await $.ui.open({ id: PANE, title: PANE_TITLE })
}

// While the pane is open, one read every two minutes; the first read after it closed schedules none. The
// coordinator reads its line with every board already.
const schedulePaneRead = ($: EngineInterface) => {
  if (live.paneTimer || live.dashboard !== null) return
  live.paneTimer = true
  $.clock.after(PANE_REFRESH_MS, () => {
    live.paneTimer = false
    refreshStatusLine($)
  })
}

// j54, j444: a question put to the person is a turn's ask (`sessions.py asked`), in Needs you whatever turns follow:
// a later question never answers it, nor does another session's message; the person's next prompt does (`spoke`), and
// a question dialog's own answer closes its question. Off the hook's path, one run at a time.
const runAsked = ($: EngineInterface, args: string[]) => {
  live.askQueue.push(args)
  if (live.asking) return
  live.asking = true
  $.clock.after(0, async () => {
    try {
      if (!(await $.fs.exists(`${await projectRoot($)}/.claude/rules/sessions.md`))) {
        live.askQueue = []
        return
      }
      await readPid($)
      for (let args = live.askQueue.shift(); args !== undefined; args = live.askQueue.shift()) {
        const ran = await runSessions($, ['asked', ...args], STATUS_LINE_TIMEOUT_MS)
        if (ran.exitCode !== 0) await note($, `asked failed (${ran.exitCode}): ${(ran.stderr || ran.stdout).trim().slice(0, 160)}`)
      }
    } catch (error) {
      await note($, `asked failed: ${String(error).slice(0, 160)}`).catch(() => {})
    } finally {
      live.asking = false
      live.askQueue = []
      refreshStatusLine($)
    }
  })
}

// j152: a question dialog's (AskUserQuestion) is marked `--dialog`: it holds the session until answered at the PC.
const questionAsked = ($: EngineInterface, question: string, dialog = false) => {
  if (live.asked === question) return
  live.asked = question
  runAsked($, dialog ? ['--dialog', question] : [question])
}

const questionAnswered = ($: EngineInterface, question: string | null = live.asked) => {
  if (question === null || live.asked !== question) return
  live.asked = null
  runAsked($, ['--answered', question])
}

// j631 D2: while remote is in force (`sessions.py remote --check` exits 0, its words the refusal) a question dialog
// would hold the session until the user is back: refused, the question goes to the board. Any other answer (not in
// force, a failure, a timeout): null, the dialog opens as before.
const remoteRefusal = async ($: EngineInterface, isAgent: boolean): Promise<string | null> => {
  try {
    if (!(await $.fs.exists(`${await projectRoot($)}/.claude/rules/sessions.md`))) return null
    await readPid($)
    const ran = await runSessions($, ['remote', '--check', ...(isAgent ? ['--agent'] : [])], STATUS_LINE_TIMEOUT_MS)
    if (ran.exitCode === 0) return ran.stdout.trim() || null
    const said = (ran.stderr || ran.stdout).trim().slice(0, 160)
    if (ran.exitCode !== 1) await note($, `remote --check failed (${ran.exitCode}): ${said}`)
    return null
  } catch (error) {
    await note($, `remote --check failed: ${String(error).slice(0, 160)}`).catch(() => {})
    return null
  }
}

// j289: the person's prompt, off the hook's path, so this session holds a place at once while they talk to it
// (`sessions.py spoke`); its own turns never do. j631 D1: one typed at the PC (`--typed`) also ends remote.
const runSpoke = ($: EngineInterface, typed: boolean) => {
  if (live.speaking) return
  live.speaking = true
  $.clock.after(0, async () => {
    try {
      if (!(await $.fs.exists(`${await projectRoot($)}/.claude/rules/sessions.md`))) return
      await readPid($)
      const ran = await runSessions($, typed ? ['spoke', '--typed'] : ['spoke'], STATUS_LINE_TIMEOUT_MS)
      if (ran.exitCode !== 0) await note($, `spoke failed (${ran.exitCode}): ${(ran.stderr || ran.stdout).trim().slice(0, 160)}`)
    } catch (error) {
      await note($, `spoke failed: ${String(error).slice(0, 160)}`).catch(() => {})
    } finally {
      live.speaking = false
    }
  })
}

// j152: a phone attaching to the coordinator's session switches remote on (`remote on`). d118: never off on
// the phone leaving: off while the user is away holds a session in a dialog for hours; it goes off when the user is
// back (a prompt typed in another session, `remote off`). Only a changed state toasts: its line starts with
// sessions_remote.py's ON_PREFIX (tests/test_remote_prefix.py holds the two equal).
// desktop, vscode, terminal = the user at a PC. Remote Control in a browser: the surface it declares is unconfirmed
// (the kit's types name none), so it is not counted.
const REMOTE_SURFACES: readonly string[] = ['mobile']
const REMOTE_ON_PREFIX = 'Remote on:'
const REMOTE_ON_TOAST: Toast = { title: 'Remote on', text: 'Phone attached' }
const isRemoteSurface = (surface: unknown) => typeof surface === 'string' && REMOTE_SURFACES.includes(surface)

// Off the hook's path, one run at a time. M2: a run that throws ends only itself, noted; the queue goes on. M3: a
// timer the engine refuses leaves no run marked in flight.
const switchRemoteOn = async ($: EngineInterface) => {
  live.remoteQueue += 1
  const now = await $.clock.now()
  // A refused timer returns no signal: the flag older than twice the run's timeout is taken as lost.
  if (live.remoteSwitching && now - live.remoteSwitchingAt < 2 * STATUS_LINE_TIMEOUT_MS) return
  const run = ++live.remoteSwitchRun
  live.remoteQueue = 1 // the lost run's waiting ons died with it: one switch serves them all
  live.remoteSwitching = true
  live.remoteSwitchingAt = now
  try {
    $.clock.after(0, async () => {
      try {
        if (!(await $.fs.exists(`${await projectRoot($)}/.claude/rules/sessions.md`))) return
        await readPid($)
        for (; live.remoteQueue > 0; live.remoteQueue -= 1) {
          try {
            const ran = await runSessions($, ['remote', 'on'], STATUS_LINE_TIMEOUT_MS)
            if (ran.exitCode !== 0) {
              await note($, `remote on failed (${ran.exitCode}): ${(ran.stderr || ran.stdout).trim().slice(0, 160)}`)
              continue
            }
            if (ran.stdout.trimStart().startsWith(REMOTE_ON_PREFIX)) await remoteToast($, REMOTE_ON_TOAST)
          } catch (error) {
            await note($, `remote on failed: ${String(error).slice(0, 160)}`).catch(() => {})
          }
        }
      } catch (error) {
        await note($, `remote switch failed: ${String(error).slice(0, 160)}`).catch(() => {})
      } finally {
        if (live.remoteSwitchRun === run) {
          live.remoteSwitching = false
          live.remoteQueue = 0
        }
      }
    })
  } catch (error) {
    if (live.remoteSwitchRun === run) {
      live.remoteSwitching = false
      live.remoteQueue = 0
    }
    throw error
  }
}

const remoteToast = async ($: EngineInterface, toast: Toast) => {
  if (!(await headless($))) await showToast($, toast)
}

// A phone attached before this session knew it was the coordinator (its first board read) counts from that read.
const phoneAtTakeOver = async ($: EngineInterface) => {
  try {
    if ((await $.session.surfaces()).some(isRemoteSurface)) await switchRemoteOn($)
  } catch (error) {
    await note($, `surfaces read failed: ${String(error).slice(0, 160)}`).catch(() => {})
  }
}

// j105: the sessions tool, and j116 the pane's command, in each session of a set-up project; registered off the
// hook's path, once bound.
const registerSessionsTool = ($: EngineInterface) => {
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

const ensureStarted = ($: EngineInterface) => {
  if (live.started) return
  live.started = true
  runTick($)
}

// j129: one prompt to this session, in a set-up project only; a failed disk check or submit sends nothing and never throws.
const tellAgentFailed = async ($: EngineInterface, text: string) => {
  try {
    if (await $.fs.exists(`${await projectRoot($)}/.claude/rules/sessions.md`)) $.prompt.submit({ text }).catch(() => {})
  } catch {}
}

export const register: Register = (on, options) => {
  live.heavyPrograms = parsePrograms(typeof options.heavyPrograms === 'string' ? options.heavyPrograms : '')
  const days = (value: unknown, fallback: number) => {
    const number = Number(value)
    return Number.isInteger(number) && number >= 1 ? number : fallback
  }
  live.keep = { subagentDays: days(options.subagentDays, 30), conversationDays: days(options.conversationDays, 365) }
  live.nudge = options.nudge !== false
  live.paneOption = options.pane !== false
  live.holdDone = options.holdDone !== false
  on('session.start', async ($, e, next) => {
    // j74: `usage --fable`'s headless claude is no session of the user's: no tick, status line or tool there.
    if ((await $.env.get('CIDE_USAGE_PROBE')) === '1') return next(e)
    ensureStarted($)
    refreshStatusLine($)
    registerSessionsTool($)
    return next(e)
  })

  // The sessions tool's calls, answered here: a registered tool no hook answers fails.
  on('tool.call', { tool: SESSIONS_TOOL }, async ($, e) => {
    // The stage-move hook below never sees this tool's calls: a subagent recording an answer is refused here (j631 D4),
    // as this tool's own refusals are.
    if (answersByAgent(e as never)) return { isError: true as const, result: AGENT_ANSWER_DENY, text: AGENT_ANSWER_DENY }
    const call = sessionsCall(e as never)
    // The engine holds the answer to a registered tool's output schema: `result` is the text, never an object.
    if ('refuse' in call) return { isError: true as const, result: call.refuse, text: call.refuse }
    await readPid($)
    const ran = await runSessions($, call.args, 60_000, call.stdin)
    if (e.agentId === undefined) refreshStatusLine($)
    const said = sessionsText(ran)
    return ran.exitCode === 0 ? { result: said } : { isError: true as const, result: said, text: said }
  })

  // j116: the session pane. Drawn from `here --json`'s last answer; a job row's press opens or closes it.
  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    // D-F5: jobs, requests and agents' work are session text.
    live.paneShown = true
    await pollScreenShare($)
    if (await screenShareOn($)) return drawPane($.ui.resolve(e), [{ text: SCREEN_SHARE_HIDDEN, tone: 'dim' }], () => {})
    const desk = await paneDesk($)
    const id = paneSessionId(live.here)
    const terminal = e.surface === 'vscode' && id !== null ? {
      note: live.terminalNote,
      ask: () => void askTerminal($, id).catch(error => note($, `terminal ask failed: ${String(error).slice(0, 160)}`)),
    } : null
    return drawPane($.ui.resolve(e), paneLines(live.here, live.paneRows, live.paneError, desk), job => {
      if (!live.paneRows.delete(job)) live.paneRows.add(job)
      $.ui.invalidate('ui.render')
    }, terminal)
  })

  on('command.run', { command: PANE_COMMAND }, async $ => {
    const opened = await $.ui.open({ id: PANE, title: PANE_TITLE })
    refreshStatusLine($)
    return { text: opened.isPlaced ? 'Session pane opened.' : `Session pane opened; it shows once a surface places it (${opened.reason}).` }
  })

  // A surface attached after the start (VS Code's panel opening late): the pane may open now. j152: a phone attaching
  // to the coordinator's session switches remote on.
  on('session.attach', async ($, e, next) => {
    const result = await next(e)
    try { // M3: a throw here must not reach .catch, which would run the attach a second time
      if (e.surface === 'vscode') refreshStatusLine($)
      if (live.dashboard !== null && isRemoteSurface(e.surface)) await switchRemoteOn($)
    } catch (error) {
      await note($, `attach follow-up failed: ${String(error).slice(0, 160)}`).catch(() => {})
    }
    return result
  }).catch(($, e, next) => next(e))

  on('turn.start', async ($, e, next) => {
    // A background agent's turn is not the coordinator's: it neither makes it busy nor counts as its last turn.
    if (e.agentId !== undefined) {
      const now = await $.clock.now()
      agentStarted(live.agents, e.agentId, now)
      deskStarted(live.desk, e.agentId, now)
      deskSeen($, e.agentId, 0, now, true)
      deskTick($)
      reportAgents($)
      ensureStarted($)
      return next(e)
    }
    const now = await $.clock.now()
    live.busySince = now
    live.lastActiveMs = now
    live.fableHold = null // j108 D3: each main turn decides its own hold
    live.fableHoldDecided = false
    ensureStarted($)
    return next(e)
  })

  // j775 D1: the helper desk's description; a resume keeps the first. j71: the brief gets its Job line first. j116 D4:
  // a Fable spawn past the share starts on opus; its line waits for its Agent call's result (a workflow agent's, which
  // names no agent, for the main loop). The guard's own failure leaves the spawn as it was.
  on('agent.spawn', async ($, e, next) => {
    const pinned = heldSpawn(e)
    const fable = await fableSpawn($, pinned).catch(async error => {
      await note($, `Fable guard failed on a spawn: ${String(error).slice(0, 120)}`).catch(() => {})
      return { spawn: pinned, line: null }
    })
    const spawned = await next(await withCurrentJob($, fable.spawn))
    const id = e.resume?.agentId ?? spawned.agentId
    if (id !== undefined) {
      deskSpawned(live.desk, id, e.description)
      if (!fable.spawn.background && !e.isTeammate && !e.workflow) live.fableForeground.add(id)
    }
    if (fable.line !== null) fableQueue(id !== undefined && !e.workflow ? id : FABLE_MAIN, fable.line)
    return spawned
  }).catch(($, e, next) => next(e))

  // j775 D1: an agent's step: its context, its cost. Main-loop steps ignored; an error never fails the step. An agent
  // in flight across a mod reload is known again from its first step here, and the 30 s redraw runs for it. j116 D3:
  // first, any loop's Fable step past the share goes out on opus; the guard's own failure sends it as it was (M13).
  on('turn.step', async function* ($, e, next) {
    const step = await fableSteps($, e).catch(async error => {
      await note($, `Fable guard failed on a step: ${String(error).slice(0, 120)}`).catch(() => {})
      return e
    })
    const response = yield* next(step)
    if (e.agentId === undefined) return response
    void jobLevelSeen($, e.agentId).catch(error => note($, `agent level not recorded: ${String(error).slice(0, 120)}`).catch(() => {}))
    try {
      const usage = response?.usage
      if (!usage) return response
      const now = await $.clock.now()
      agentStepped(live.agents, e.agentId, now)
      deskSeen($, e.agentId, deskStepped(live.desk, e.agentId, usage, now), now, false)
      deskTick($)
    } catch (error) {
      await note($, `desk step not read: ${String(error).slice(0, 120)}`).catch(() => {})
    }
    return response
  })

  // Observe only, like session.receive below.
  on('session.measure', async ($, e, next) => {
    try {
      await writeUsage($, e)
    } catch {
      // Observe only: a reading not saved never holds the measure.
    }
    return next(e)
  })

  // Stage moves (spec stage 2): a workflow skill, plan script or gate command the main loop ran, once it answered.
  // A subagent's call, a refused or failed one: nothing. Else a fact command's (factEvent): its facts only, for any
  // loop's call that ran. A hook that throws never fails the call (J28).
  // j631: refusals first, before a question is recorded and before the call runs: a subagent recording the user's
  // answer (D4); a question dialog while remote is in force (D2).
  on('tool.call', async ($, e, next) => {
    if (e.agentId !== undefined) agentHeard(live.agents, e.agentId, await $.clock.now())
    live.lastToolMs = await $.clock.now() // every loop's (N1): a subagent's work is no idle time
    if (answersByAgent(e as never)) return { deny: AGENT_ANSWER_DENY }
    if (e.tool === 'AskUserQuestion') {
      const refusal = await remoteRefusal($, e.agentId !== undefined)
      if (refusal !== null) return { deny: refusal }
    }
    const question = toolQuestion(e as never)
    if (question !== null) questionAsked($, question, true)
    const command = (e as { command?: unknown }).command
    const started = typeof command === 'string' && factCommand(command) ? await $.clock.now() : undefined
    live.toolsInFlight += 1
    let result: Awaited<ReturnType<typeof next>>
    try {
      result = await next(e)
    } finally {
      live.toolsInFlight -= 1
    }
    if (question !== null) questionAnswered($, question)
    live.lastToolMs = await $.clock.now()
    const commit = answered(result) && isShellTool(e.tool) && typeof command === 'string' ? committedJob(command, result.text) : null
    if (commit !== null) live.committed = { ...commit, at: await $.clock.now() }
    if (live.dashboard === null && isShellTool(e.tool) && typeof command === 'string' && SETS_UP.test(command)) {
      if (live.tickRunning) live.pokedDuringTick = true
      else await schedule($, 0).catch(() => {})
    }
    const event = (answered(result) ? toolEvent(e, live.gates) : null) ?? factEvent(e, result)
    if (event !== null) await sendEvent($, withResult(event, result.text, started), next.signal)
    if (refreshesStatusLine(e)) refreshStatusLine($)
    return withFableLines(e, result)
  }).catch(($, e, next) => next(e))

  on('prompt.submit', async ($, e, next) => {
    if (e.origin?.kind === 'scheduled-trigger' && e.text.trim() === LOOP_TICK && (await beatsForCoordinator($))) {
      const now = await $.clock.now()
      if (live.loopToldAt !== null && now - live.loopToldAt < LOOP_TELL_MS) return { drop: LOOP_DROPPED }
      const ended = await endLoop($)
      if (ended === 'ended') return next({ ...e, text: LOOP_ENDED })
      if (ended === 'none') return { drop: LOOP_DROPPED } // its loop gone already: no turn, no hold
      // an overlapping tick may have told the model while this one waited behind it
      const after = await $.clock.now()
      if (live.loopToldAt !== null && after - live.loopToldAt < LOOP_TELL_MS) return { drop: LOOP_DROPPED }
      live.loopToldAt = after
      return next({ ...e, text: LOOP_END })
    }
    if (fromThePerson(e)) {
      live.asked = null // `spoke` answers every turn's question
      runSpoke($, typedByPerson(e))
    }
    // Held Dones (j549 D3) ride on the next prompt, whatever starts it, as one context entry (never the system prompt:
    // that re-writes the cache). Cleared only once that entry entered; one held meanwhile stays (by heldKey). The
    // coordinator's session only: the list is the project's, in the store every session of it reads.
    // j116 I7: a main-loop Fable line no tool result carried rides along too; one the prompt did not take waits.
    if (e.command) return next(e)
    const held = live.dashboard === null ? [] : await readHeld($)
    const digest = held.length > 0 ? digestText(held) : null
    const fable = fableTake(FABLE_MAIN)
    if (digest === null && fable.length === 0) return next(e)
    const keepFable = () => live.fableLines.set(FABLE_MAIN, [...fable, ...(live.fableLines.get(FABLE_MAIN) ?? [])])
    let result: Awaited<ReturnType<typeof next>>
    try {
      result = await next({ ...e, context: [...(e.context ?? []), ...fable, ...(digest === null ? [] : [digest])] })
    } catch (error) {
      keepFable()
      throw error
    }
    const entered = result.drop === undefined ? result.context ?? [] : []
    if (!fable.every(line => entered.includes(line))) keepFable()
    if (digest !== null && entered.includes(digest)) await clearCarried($, held)
    return result
  }).catch(($, e, next) => next(e))

  on('command.run', async ($, e, next) => {
    const result = await next(e)
    const event = commandEvent(e)
    if (event !== null) await sendEvent($, event, next.signal)
    return result
  }).catch(($, e, next) => next(e))

  // Every message goes on, but a routine Done the mod held (j549 D3): answered without `next`, it never reaches the
  // model. A hold that fails delivers.
  on('session.receive', async ($, e, next) => {
    if (e.agentId === undefined) {
      await poke($).catch(() => {})
      refreshStatusLine($) // a grant or a handover may change its line
    }
    const held = await holdRoutineDone($, e, next.signal).catch(async error => {
      await note($, `Done not held: ${String(error).slice(0, 120)}`).catch(() => {})
      return null
    })
    if (held !== null) return { consumed: held }
    // Abandoned: the dispatch went on without this hook (its .catch delivered, or a hook above answered); a `next` now
    // would deliver the message beneath again. The answer is read by nobody.
    if (next.signal.aborted) return { consumed: DONE_CUT_SHORT }
    return next(e)
  }).catch(($, e, next) => next(e))

  // Warm and cold: only the model's own SendMessage is judged; a plugin's send (the mod's Carry on and wake) goes.
  // Refusing is answering without `next`; a hook that fails goes on as if it were absent (fail open).
  on('session.send', async ($, e, next) => {
    if (e.origin.kind !== 'model') return next(e)
    const refusal = await judgeSend($, e).catch(async error => {
      await note($, `send not checked: ${String(error).slice(0, 120)}`).catch(() => {})
      return null
    })
    return refusal === null ? next(e) : { isDelivered: false as const, reason: refusal }
  }).catch(($, e, next) => next(e))

  on('turn.complete', async ($, e, next) => {
    if (e.agentId === undefined) {
      const now = await $.clock.now()
      live.busySince = null
      live.lastActiveMs = now
      if (live.lastWakeAt !== null && now - live.lastWakeAt < SUSPECT_WINDOW_MS) {
        if (e.reason === 'error') live.usageSuspect = true
        live.wakeOk = e.reason !== 'error'
      }
      const question = e.reason === 'answer' ? questionOf(e.answer) : null
      if (question !== null) questionAsked($, question)
      refreshStatusLine($)
    } else {
      // j129: an agent ended on an API error: nothing else tells its session it is gone.
      const failed = e.reason === 'error' ? { description: live.desk.get(e.agentId)?.description ?? '', at: clock(await $.clock.now()) } : null
      fableAgentEnded(e.agentId)
      agentEnded(live.agents, e.agentId)
      deskEnded(live.desk, live.agents, e.agentId)
      deskSeen($, e.agentId, 0, await $.clock.now(), true) // the total stays; the row leaves with this redraw
      reportAgents($)
      const stops = agentStopped(live.agentStops, e.agentId, failed !== null)
      if (failed !== null) await tellAgentFailed($, agentFailedText(e.agentId, failed.description, failed.at, stops))
    }
    ensureStarted($)
    return next(e)
  })
}
