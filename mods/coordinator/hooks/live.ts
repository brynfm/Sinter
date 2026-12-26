// The coordinator mod's per-load state and log, shared by every hooks module: one instance (ES module); a reload
// starts it over.

import type { EngineInterface } from 'claude-code'
import type { JobOwner } from './advance.ts'
import type { Desk, Running } from './agents.ts'
import type { BoardFableGuard as FableGuard, DashboardData, Here, RequestResult } from './board.ts'
import type { Stamps } from './changes.ts'
import type { DayRoll, Memory } from './decide.ts'
import type { Held, Told } from './fable.ts'
import { addToLog, clearOldLogs, MOD_LOG_LINES } from './modlog.ts'
import type { Retry } from './storelook.ts'
import type { Platform, Program } from './toast.ts'

export const MIN = 60_000

const LOG_LINES = 20
const CLEAR_LOGS_MS = 24 * 60 * MIN

export const slashes = (path: string) => path.replace(/\\/g, '/')
export const iso = (ms: number) => new Date(ms).toISOString()

// This load's own state: a reload starts it over (memory that must outlast one is in $.store).
export const live = {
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
  turnOk: false, // j762: any main turn answered since the last tick: an error's back-off hold ends
  lastWakeAt: null as number | null,
  lastWake: null as { at: string; reasons: string[] } | null,
  // A wake the engine refused: its reason keys, and what decide's memory held before it (F4): told again next tick.
  refusedWake: null as { keys: string[]; before: BeforeWake } | null,
  dashboard: null as string | null, // the project's dashboard folder, while this session is its coordinator
  seatNotice: null as string | null, // j765 D5: the seat-gone line, waiting for the next prompt
  // The look for an offer of the coordinator's seat (seatmove.ts), every chat:
  seatFolder: null as string | null, // the last board's project's session files; null: none read, this chat's own folder
  seatStamp: null as string | null, // the conversation and stamp last answered for
  seatAsk: false, // ask at the next look though the stamp did not change
  seatLooking: false,
  seatRetry: { stamp: null, failures: 0, askedAt: 0 } as Retry,
  seatMovedTold: null as string | null, // the move of a seat the user moved away, once it was said
  seatTold: null as string | null, // the offer (its `made`) this chat was prompted for
  seatWoken: null as string | null, // the wake this chat was prompted for
  seatNoticeIn: null as string | null, // the notice the running turn's prompt took in
  // The look for the user's backup coordinator (seatmove.ts), every chat:
  backupLookAt: null as number | null, // when this chat looks next; null: not planned yet
  backupAgain: false, // that look is the second one of a case, due whatever the mark's age
  backupLooking: false,
  // The look for what a coordinator outside Claude gave this chat (wakelook.ts), every chat:
  wakeLooking: false,
  wakeIn: null as string | null, // the conversation that is looked for
  wakeSeen: null as number | null, // the time of its file at the last look
  wakeDue: false, // sessions.py is to be asked once the chat is idle
  wakeAgainAt: null as number | null, // when it is to be asked again; null: it named no time
  wakeFound: false, // an ask of this conversation found something
  // A claim whose prompt the chat was no longer free for: since when, and when it is judged again.
  wakeKept: null as { at: number; askAt: number } | null,
  wakeGivenAt: null as number | null, // when such a prompt last went in
  wakeStopped: false, // the user interrupted the last turn and typed nothing since
  wakeSubmits: [] as number[], // the last hour's prompts
  wakeRetry: { stamp: null, failures: 0, askedAt: 0 } as Retry,
  promptsEntering: [] as { at: number }[], // prompts of the mod's own that have not entered yet (idle.ts)
  // The turn's newest prompt: whether the user's words, and when such words last entered this turn; null: unknown.
  newestPrompt: null as { isSpoken: boolean; spokenAt: number | null } | null,
  // The user's prompts that may start a later turn: typed over a running one, or a slash command's line.
  typedOver: [] as { text: string; at: number }[],
  firstTickAt: null as number | null, // this load's first tick: live.json keeps missing rows LIVE_GRACE_MS after it
  roles: null as string | null, // the project's session files (`.claude/session-roles`), watched by the beat
  claudeSessions: null as string | null, // Claude Code's `<config>/sessions` folder, listed by the beat for busy/idle changes
  boardReadAt: null as number | null, // the last board read that worked: the mod is the heartbeat while it is recent
  loopToldAt: null as number | null, // a tick told the model to end its /loop: ticks within LOOP_TELL_MS are dropped
  gates: [] as RegExp[], // the board's gate patterns (R15)
  badGates: '', // the patterns last named as unreadable
  page: null as DashboardData | null, // the data file as this load last wrote it
  pageStamp: null as string | null, // the mod's page files when last copied (j166)
  log: [] as string[],
  tick: 0, // the running tick's number: a tick given up as stale finds a newer number and changes nothing
  tickRunning: false,
  tickStartedAt: 0,
  timer: null as { cancel: () => void } | null, // the next tick's, the only one
  dueAt: null as number | null, // when `timer` fires
  pokedDuringTick: false,
  beating: false,
  stamps: null as Stamps | null, // the beat's last listing taken in (changes.ts); null: none yet
  pids: null as number[] | null, // the last board's `pids`; null: none given (older sessions.py), every file counts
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
  lineReads: 0, // line readings begun (a `here` run, a tick): each one's number orders it
  lineDrawn: 0, // the number of the reading the line last drew: an older one never draws over it
  tickMissing: false, // the installed sessions.py has no `tick`: this load runs the separate commands
  asked: null as string | null, // the question this mod last made the stuck line, for `asked --answered`
  typedAt: null as number | null, // j377 R1: the user's last typed prompt here (typedByPerson), the dialog check's --typed-at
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
  paneReadAt: null as number | null, // when the pane's last own read began: the timed read comes by 5 min after it
  paneStamps: null as Stamps | null, // listed as that read began (changes.ts); null: none, unlistable, or it failed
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
  agentsSaved: null as number | null, // the count `sessions.py agents` last saved; null: none yet, or unsure
  agentsRetryMs: 0, // no save before this: the last one failed; 0: it did not
  agentsQueued: false, // a save waits for the burst to settle
  agentsSaving: false, // a save is under way: up to a minute when the run hangs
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
  jobs: [] as JobOwner[], // the last board's jobs, in the coordinator's chat: a Done with no wrapper is its first job's owner's
  dayOpen: false, // the last board's day open, paused or not: a closed day wakes for no digest, so its Dones go through
  saidDoneShape: false,
  heldChain: Promise.resolve() as Promise<unknown>, // the held Dones' reads and writes, one at a time
  heldMoved: false, // this load moved an older load's $.state list to the store
  mode: null as string | null, // the last board's project mode (j68): `autonomous` rolls the day each tick
  roll: null as DayRoll | null, // a roll that opened a day, kept until remember stores decide's memory (a failed tick waits)
  logPending: [] as string[], // noted, not yet in this chat's log file (modlog.ts)
  logChain: Promise.resolve() as Promise<unknown>, // the log files' work, one at a time, in order; nobody waits for it
  logsClearedAt: null as number | null, // when this load last cleared old log files
}

// The last lines for the page, and each one to the chat's log file. A failed write is never noted: it would loop.
export async function note($: EngineInterface, line: string) {
  const said = `${iso(await $.clock.now())} ${line}`
  live.log = [...live.log, said].slice(-LOG_LINES)
  live.logPending = [...live.logPending, said].slice(-MOD_LOG_LINES)
  flushLog($)
}

// Also once a round (steps.ts tidy): lines that waited for the project, or for a failed write, need no next note.
export function flushLog($: EngineInterface) {
  live.logChain = live.logChain.then(() => writeLog($)).catch(() => {})
}

// The log files' folder, below the main folder's session files for a chat in a worktree; null: no such files here, and
// a log never makes them.
async function logFolder($: EngineInterface): Promise<string | null> {
  const roles = live.seatFolder ?? `${slashes(await $.session.root())}/.claude/session-roles`
  return (await $.fs.stat(roles).catch(() => null)) && `${roles}/mod-log`
}

// Before the first look at the project's agreement (`agreed` null) the lines wait, as after a failed write.
async function writeLog($: EngineInterface) {
  if (live.agreed === false) live.logPending = []
  if (!live.agreed || live.logPending.length === 0) return
  const folder = await logFolder($)
  if (folder === null) return
  const lines = live.logPending
  live.logPending = []
  try {
    await addToLog($, folder, await $.session.id(), lines)
  } catch {
    live.logPending = [...lines, ...live.logPending].slice(-MOD_LOG_LINES)
  }
}

// Once a day per load, off the tick's path: the files of chats long quiet.
export function tidyLogs($: EngineInterface, now: number) {
  if (live.logsClearedAt !== null && now - live.logsClearedAt < CLEAR_LOGS_MS) return
  live.logsClearedAt = now
  live.logChain = live.logChain.then(async () => {
    const folder = await logFolder($)
    if (folder !== null) await clearOldLogs($, folder, now)
  }).catch(() => {}) // no such folder yet
}

// F4: what a wake itself sets in memory beyond `delivered`: a refused wake puts these back. news: the lines it carried.
export type BeforeWake = Pick<Memory, 'freeSeen' | 'placeHeld' | 'remoteWas' | 'news'>

export type RateLimits = { kind: string; percentUsed: number; resetsAt?: string }[]
