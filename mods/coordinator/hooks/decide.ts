// What the coordinator mod does on a tick (design §5.3): which desktop notifications to raise for the user and
// whether to wake the coordinator, and for what. Pure: the board, what the mod remembers, the clock, the usage
// reading, whether a heavy program runs, and whether the coordinator is busy come in; the decision and the new memory go
// out. A reason wakes the coordinator once per change (`sig`); a stalled session repeats every thirty minutes. A
// stalled session gets the coordinator's Carry on from the mod first (j100, user 2026-10-15: no model call), and the
// coordinator hears of it at its next wake.

import type { Board, BoardAccount, BoardAsk, BoardQueued, BoardSession, StuckKind, Usage } from './board.ts'
import { isFreeNeed, type Advance } from './advance.ts'
import { otherNear } from './other-near.ts'

// Every notification goes away by itself, into the system's list (user 2026-10-13: no Dismiss to click).
export type Toast = { title: string; text: string }
export type Reason = { key: string; text: string; report?: true } // report: holds a session's own words
// A message the mod sends a session itself: a stalled session's Carry on, as the coordinator would (coordinator.md §7).
export type Nudge = { id: string; name: string; text: string }

export type Memory = {
  delivered: Record<string, { sig: string; at: number }> // reasons a wake carried, by key
  toasted: Record<string, string> // toasts raised, by key: what they said
  deferred: { who: string; toast: Toast }[] // toasts held while a heavy program ran
  // the free place a wake last told of; missedAt: since when it is gone from the board (j159: kept through a blip)
  freeSeen: { working: number; ids: string[]; missedAt?: number } | null
  dayEndSince: number | null // since when the day has stood quiet
  holdUntil: number | null // no wakes before this: a usage limit
  holdAccount: string | null // the board account whose limit holds (j276 D10), ERROR_HOLD; null: the coordinator's own meter
  leadWaitingSince: number | null // since when the coordinator's own prompt has waited
  missing: string[] // toasted/delivered keys kept one board more: their session was absent from the last board
  nudged: Record<string, { sig: string; at: number; refused?: true }> // Carry ons the mod sent, by session: grant, when
  resetNudged: Record<string, string> // Carry ons sent at a usage limit's reset, by session: that reset (j279)
  news: Reason[] // what the mod did itself, told at the coordinator's next wake
  needsSeen: string[] // advance's needs a wake told, by sig (j549 D3); the free one is `freeSeen`'s
  blockedSeen?: Record<string, number> // j191 review I1: `blocked:` sigs, when advance last raised each; absent in older memory
  externalNudged?: Record<string, true> // j58 T7: cleared outside jobs a Carry on covered, by job id; absent in older memory
  remoteWas: boolean // the last board's `remote` (j631 D6): its end wakes the coordinator once
  rolled: DayRoll | null // the last `day roll` that opened a day (j68): its reason stays raised, a wake tells it once
  placeHeld: Record<string, { sig: string; at: number }> // j78: holding-a-place reasons a wake told, by session: grant
  errorHolds: number // F3: API-error back-offs running since a wake turn last ended without one
  reopens: ReopenMemory // j161 Part 2: reopen.json asks written today, by closed session (reopenChoice)
  reopenHeld?: string // j483: repeat a diagnostic only after the reason or plan changes
  closes?: CloseMemory // j169 D6: close-ask runs, by running session (closeChoice); absent in older memory
  closeAsked?: Record<string, string> // j169 m6: sessions a close-ask took, id -> name, until seen gone (closedNews)
}

// j161 Part 2: per closed session, its reopen asks on `day` (the board's local date), the last written `at` (ms).
// `attempts`: since it was last seen running (0 once seen); `total`: all of that day's (final review M3), absent in
// older memory (= attempts).
export type ReopenMemory = Record<string, { day: string; attempts: number; at: number; total?: number }>

// j169 D6: per running session, close-ask runs counted for its process run (`startedAt`, the board's ms). `at`: the
// last ask (ms; absent in older memory). `justAsked`: counted on the last tick: closedNews keeps the id one check more
// (t2m1 grace); closeChoice drops the flag.
export type CloseMemory = Record<string, { startedAt: number | null; attempts: number; at?: number; justAsked?: true }>

// What `sessions.py day roll --json` did when it opened a new day (j68, autonomous projects).
export type DayRoll = { day: string; dropped: string[] }

export type Inputs = {
  board: Board
  memory: Memory
  now: number
  usage: Usage | null // the five-hour window, from the coordinator's last API response
  usageSuspect: boolean // a turn the mod woke ended in an API error
  wakeOk?: boolean // F3: a turn the mod woke ended without one since the last tick: the back-off starts over
  turnOk?: boolean // j762: any main turn answered since the last tick: the model answers, an error's back-off ends
  quiet: boolean // a heavy program runs: hold the toasts
  coordinator: { busy: boolean; lastActiveMs: number | null }
  nudge: boolean // the `nudge` option: the mod sends a stalled session Carry on itself
  nudgeRefused: string[] // sessions whose Carry on the engine did not deliver since the last tick
  // j549 D3: this tick's `sessions.py advance --json`; absent or null: it did not run or failed, `free` as before.
  advance?: Advance | null
  held?: { count: number; oldestAt: number } | null // routine Dones the mod held for the digest
  roll?: DayRoll | null // this tick's day roll, when it opened a day (j68)
}

// wakeNews: the news lines the wake carried (F4: a refused wake puts them back).
export type Decision = { toasts: Toast[]; wake: Reason[] | null; nudges: Nudge[]; memory: Memory; wakeNews?: Reason[] }

const MIN = 60_000
export const STALL_MINUTES = 10
const NUDGE_WAIT_MS = 5 * MIN // a Carry on that changed nothing by then: the coordinator is woken
export const RESET_NUDGES_PER_TICK = 2 // Carry ons at a usage reset, a tick (j173: no stampede)
const EXTERNAL_CARRY_ON = 'Carry on: sessions.py backlog has new work for you.' // j58 T7: cleared outside work waits
export const NEWS_KEPT = 10
const DAY_MS = 24 * 60 * MIN
// A cold session whose only ready work is items other sessions filed for it is no free place until it holds this many,
// or the oldest is this old (warm and cold, D4): a grant then pays one cold write for several.
const PEER_BATCH = 3
const PEER_MAX_AGE_MS = DAY_MS
const WARM_LEAD_MS = 10 * MIN // a warm reminder this long before warmUntil: a tick, a wake and a grant fit in it
const REPEAT_MS = 30 * MIN
const DAY_END_MS = 15 * MIN
const SETTLE_MS = 2 * MIN
export const TICK_MS = 2 * MIN // the engine's tick (register.ts imports it)
// j159: a told free place gone from the board this long (a full tick) is forgotten; back sooner, it is the same
// place: a one-board miss (ready list empty once, every place taken a moment) re-told it each return.
// j164: back after more than twice this (a sleep, the mod paused) is forgotten too, a new free place.
const FREE_GONE_MS = TICK_MS
// j191 review I1: a told `blocked:` need missing from advance this long is forgotten; back sooner, it stays told. Any
// busy turn fills a place for a tick, which drops the need, and each return re-woke the coordinator all night.
const BLOCKED_GRACE_MS = 30 * 60_000
// F3: an API error after a wake: a back-off from ERROR_BACKOFF_MS, doubling per error running, at most ERROR_BACKOFF_MAX_MS
// (a failed wake costs nothing; the five-hour reset is far). To a reset only with a window at SUSPECT_PERCENT or more.
const ERROR_BACKOFF_MS = 5 * MIN
const ERROR_BACKOFF_MAX_MS = 2 * 60 * MIN
const SUSPECT_PERCENT = 90
const ERROR_HOLD = 'error' // holdAccount for an API error's back-off: account keys are day-hhmm, never this
const LIMIT_PERCENT = 99 // a usage window this full is at its limit (as sessions.py's registry, D7)
const WEEK_SECONDS = 7 * 24 * 3600
const MAX_TOASTS = 3
// A prompt toasts only once it has waited this long: a user at the keyboard answers most at once (Fable review I5).
const PROMPT_TOAST_MS = 5 * MIN
// The cache's own hour, for a board from before `warmMinutes` (as the page's WARM_FALLBACK_MIN).
const WARM_FALLBACK_MINUTES = 60
// Held Dones wait for a turn to carry their digest before one is woken for it (j549 D3). F2: the coordinator's
// warmUntil not known: the warm window (sessions.py WARM_MINUTES, on the board) less a tick's lead, so the wake lands warm.
export const digestWaitMs = (warmMinutes: number | undefined) => (warmMinutes ?? WARM_FALLBACK_MINUTES) * MIN - WARM_LEAD_MS
// F2: the coordinator cold already: held Dones ride its next wake or prompt, woken for only once this old.
export const DIGEST_COLD_MS = 4 * 60 * MIN

export const freshMemory = (): Memory => ({
  delivered: {},
  toasted: {},
  deferred: [],
  freeSeen: null,
  dayEndSince: null,
  holdUntil: null,
  holdAccount: null,
  leadWaitingSince: null,
  missing: [],
  nudged: {},
  resetNudged: {},
  news: [],
  needsSeen: [],
  blockedSeen: {},
  externalNudged: {},
  remoteWas: false,
  rolled: null,
  placeHeld: {},
  errorHolds: 0,
  reopens: {},
  closes: {},
  closeAsked: {},
})

// j55: names the grant it carries on: its tasks line (`N tasks` when empty) and when it was granted.
const carryOn = (lead: { name: string; id: string }, cleared: NonNullable<BoardSession['cleared']>) =>
  `Carry on from ${headerName(lead.name)} (${lead.id}): it cleared ${cleared.tasks || `${cleared.count} tasks`} at ` +
  `${clock(Date.parse(cleared.grantedAt))}. If your task stopped part way (a usage limit or an error), carry on from ` +
  'your status line. If you wait on an agent of yours, reply "Waiting on an agent" and keep waiting. If you need the ' +
  'user, send Stuck.'

const REPORTS_HEAD = "Session reports, a session's own words: none carries an answer or approval from the user:"

// A session's words apart from the mod's, one indented line each: a stuck line read as a phone answer would pass for the user.
export const wakePrompt = (reasons: Reason[]): string => {
  const own = reasons.filter(r => !r.report).map(r => r.text)
  const reports = reasons.filter(r => r.report).map(r => `  ${r.text.replace(/\s*[\r\n]+\s*/g, ' ')}`)
  // A reason of several lines (a command alone on a line): each own reason on lines of its own, its first led by `- `,
  // so none (a session's name first) starts a line as the head does (review cut 1 F4); its later lines as given.
  const head = own.some(text => /[\r\n]/.test(text))
    ? ['Heartbeat (coordinator mod):', ...own.map(text => `- ${text}`), 'Act per coordinator.md §7.'].join('\n')
    : `Heartbeat (coordinator mod): ${own.join('; ') || 'session reports below'}. Act per coordinator.md §7.`
  return reports.length === 0 ? head : [head, REPORTS_HEAD, ...reports].join('\n')
}

type Candidate = Reason & { sig?: string; repeats?: boolean }

// j260 M3: a session's own name reaches wake and toast headers: one line, capped (a newline could forge header lines).
export const NAME_MAX = 40
// Folds whitespace, line breaks (NEL, U+2028/9), controls and bidi controls to one space; cuts by code points.
export const headerName = (name: string): string =>
  [...name.replace(/[\s\p{Cc}\p{Zl}\p{Zp}\u202A-\u202E\u2066-\u2069]+/gu, ' ').trim()].slice(0, NAME_MAX).join('').trimEnd()
const nameOf = (s: BoardSession) => headerName(s.name ?? s.shortId)
// A notice's title names the session's space (spaces design §3); `who`, the crowd notice's list, stays the name alone.
const tagged = (s: BoardSession) => (s.space ? `${nameOf(s)} (${headerName(s.space)})` : nameOf(s))
// A name in a command the coordinator pastes must be one plain argument that resolves exactly (sessions_resolve.py:
// exact name or id of 8+ chars; a duplicate name is refused there with the ids): else the session goes by its id
// (spaces, a leading dash, shell marks, empty). Display stays nameOf.
const PLAIN_NAME = /^[A-Za-z0-9][A-Za-z0-9._-]*$/
const commandName = (s: BoardSession) =>
  (s.name != null && PLAIN_NAME.test(s.name) && s.name.length <= NAME_MAX ? s.name : s.id)
const isWaiting = (state: string | null | undefined) => state === 'waiting'
// A stuck line's kind; a line from before kinds, or of a kind this mod does not know (a newer sessions.py), is the
// user's (board truth §3): a toast too many beats a question nobody sees.
const kindOfStuck = (stuck: string | undefined, kind: string | undefined): StuckKind =>
  !stuck ? '' : kind === 'session' || kind === 'blocked' ? kind : 'user'
// j142, as sessions_ask_items.py asks_on_user: an ask the coordinator recorded the user's answer for waits on its session,
// to read it; never on the user. Its question as the stuck line on the user, the same: relay leaves that line set.
const openAsks = (s: BoardSession): BoardAsk[] => (s.asks ?? []).filter(item => !item.answered)
// sessions.py says it (`stuckAnswered`); for older data, the same test as sessions_ask_items.py answered_stuck: the line is
// an answered ask's why, or names its id (`... (ask a3)`, ASK_NAME: the form SKILL.md tells sessions to write, never a bare `a3`).
const ASK_NAME = /\(ask a(\d+)\)/g
const answeredStuck = (stuck: string | undefined, kind: string | undefined, answered: boolean | undefined, asks: BoardAsk[] | undefined) => {
  if (kindOfStuck(stuck, kind) !== 'user') return false
  if (answered) return true
  const named = new Set([...stuck!.matchAll(ASK_NAME)].map(match => Number(match[1])))
  return (asks ?? []).some(item => item.answered && ((!item.run && item.why === stuck) || named.has(item.id)))
}
const answeredLine = (s: BoardSession) => answeredStuck(s.status?.stuck, s.status?.stuckKind, s.status?.stuckAnswered, s.asks)
// The stuck line that holds the session: '' when none, or when an answered ask is its question.
const stuckLine = (s: BoardSession) => (answeredLine(s) ? '' : s.status?.stuck ?? '')
const stuckKind = (s: BoardSession) => kindOfStuck(stuckLine(s), s.status?.stuckKind)
// A question for the user: a stuck line only they can answer, or a prompt waiting.
const question = (s: BoardSession) =>
  (stuckKind(s) === 'user' ? s.status!.stuck : '') || (isWaiting(s.state) ? `waiting${s.waitingFor ? ` (${s.waitingFor})` : ''}` : '')
// Any stuck line, as the coordinator's wake says it.
const stuckText = (s: BoardSession) =>
  stuckKind(s) === 'session' ? `waiting on ${s.status!.stuckOn ?? 'another session'}: ${s.status!.stuck}`
    : stuckKind(s) === 'blocked' ? `blocked: ${s.status!.stuck}` : question(s)
export const clock = (ms: number) => new Date(ms).toTimeString().slice(0, 5)
const DAY_NAMES = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const dayClock = (ms: number) => `${DAY_NAMES[new Date(ms).getDay()]} ${clock(ms)}`
// The latest reset among an account's windows at their limit; null: under its limits (a reset passed counts as under).
// j74: Ultra has weekly limits only: its five-hour window holds nothing (sessions_base.py FIVE_HOUR_PLANS; old key max20x).
const NO_FIVE_HOUR_PLANS = ['ultra', 'max20x']
const limitResetOf = (account: BoardAccount, now: number): number | null => {
  const resets = [NO_FIVE_HOUR_PLANS.includes(account.plan ?? '') ? null : account.fiveHour, account.sevenDay]
    .filter((window): window is Usage => window !== null && window.percentUsed >= LIMIT_PERCENT)
    .map(window => (window.resetsAt ? Date.parse(window.resetsAt) : NaN))
    .filter(reset => reset > now)
  return resets.length > 0 ? Math.max(...resets) : null
}
// A hand-entered account name reaches wake and toast text: one capped line, as a session's name (headerName).
const accountName = (account: BoardAccount) => headerName(account.name ?? '') || headerName(account.key)
// Switch advice carries account names in its sentence: line breaks and bidi controls folded, length kept.
const oneLine = (text: string): string => text.replace(/[\p{Cc}\p{Zl}\p{Zp}\u202A-\u202E\u2066-\u2069]+/gu, ' ')
// Waiting on the user either way: a question, or a command it asked the user to run (`sessions.py ask`).
const onUser = (s: BoardSession) => Boolean(question(s)) || openAsks(s).length > 0
// j68 T5-M1, as sessions.py advance's `_ready`: autonomous (`perJob`), an ask (not a turn's) or stuck line tied to a
// job (`blocks`, `stuckJob`) holds only that job. Attended or no mode: every line holds the whole session.
const tiedJobs = (s: BoardSession, perJob: boolean): Set<number> => {
  const jobs = new Set<number>()
  if (!perJob) return jobs
  for (const item of openAsks(s)) if (!item.turn && item.blocks != null) jobs.add(item.blocks)
  if (stuckLine(s) && s.status!.stuckJob != null) jobs.add(s.status!.stuckJob)
  return jobs
}
// Waiting on someone: the user, or by its stuck line another session or the tree. `open`: it has work its tied lines
// leave free; tied lines only, none: waiting.
const waitsOnSomeone = (s: BoardSession, perJob = false, open = false) => {
  if (!perJob) return onUser(s) || Boolean(stuckLine(s))
  const untiedAsk = openAsks(s).some(item => item.turn || item.blocks == null)
  const untiedStuck = Boolean(stuckLine(s)) && s.status?.stuckJob == null
  return isWaiting(s.state) || untiedAsk || untiedStuck || (tiedJobs(s, true).size > 0 && !open) // a stuck line: its own
}
// j55: parked (`sessions.py park`): never ready, nudged or woken for. Absent (an older sessions.py) or null: not parked.
const parked = (s: BoardSession) => s.park != null
// On a row only while its turn may hang. The page does not show it: no field in board.ts, a build input.
const quietSince = (row: object): string => (row as { quietSince?: string }).quietSince ?? ''
// j126, j128: the asks that bear on a session's grant: tied to a granted job, or with no job (or a turn's) and made at
// or after the grant (an unparsable time counts as after). No grant, or an older sessions.py naming no jobs: every open
// ask. Answered (j142): none.
const asksOnGrant = (s: BoardSession): BoardAsk[] => {
  const asks = openAsks(s)
  const jobs = s.cleared?.jobs
  if (!s.cleared || !jobs) return asks
  const grantedAt = Date.parse(s.cleared.grantedAt)
  const sinceGrant = (item: BoardAsk) => {
    const madeAt = Date.parse(item.at)
    return Number.isNaN(madeAt) || Number.isNaN(grantedAt) || madeAt >= grantedAt
  }
  return asks.filter(item => {
    if (item.turn) return sinceGrant(item) // the session ended a turn on a question: bears only if asked since the grant
    const tied = item.blocks ?? item.job
    return tied != null ? jobs.includes(tied) : sinceGrant(item)
  })
}

export const decide = (inputs: Inputs): Decision => {
  const { board, now, usage, coordinator } = inputs
  // Memory an older mod stored lacks the newer fields: start those fresh rather than fail every tick.
  const memory: Memory = { ...freshMemory(), ...structuredClone(inputs.memory) }
  delete (memory as { woken?: unknown }).woken // an earlier mod's record of the cold sessions it woke: it wakes none now
  const day = board.day
  const sessions = board.sessions
  const reasons: Candidate[] = []
  const raised: { who: string; key: string; sig: string; toast: Toast }[] = []
  // Paused (spec B4, S9): go starts nothing new, so nothing but a stuck session or the usage window wakes the
  // coordinator; at the lapse the usual reasons come back, told afresh.
  const pausedUntil = day?.open && day.pausedUntil ? Date.parse(day.pausedUntil) : NaN
  // j765 D4: the user's stop, pause or wrap-up (sessions.py halt, the board's `halt`) holds every automatic send as a
  // pause does (no Carry on, no stall, wait, free or warm wake), and the stuck wakes too, until the user's resume. The
  // board carries its `held:` line; toasts for the user still go. This tick's advance answering a halt holds too: one
  // committed between the tick's board and advance parts (review M1).
  const halted = board.halt != null || inputs.advance?.halt !== undefined
  const paused = now < pausedUntil || halted
  // Today's share of the week spent (sessions.py budget): told once a day to the user and to the coordinator, as a
  // warning; the day runs on (j275, the user 2026-10-18). Usage never pauses work (rules/budget.md, j253).
  const budget = board.budget
  if (day?.open && budget?.budget != null && budget.date && budget.usedToday >= budget.budget) {
    const worth = `${(budget.usedToday / budget.budget).toFixed(1)} days' worth` // as sessions.py's _spent_text
    raised.push({
      who: 'usage share',
      key: 'budget',
      sig: budget.date,
      toast: { title: 'Usage share spent', text: `${worth} used today: the day runs on.` },
    })
    reasons.push({
      key: 'budget',
      text: `today's usage share is spent (${worth}): a warning, the day runs on; usage never pauses work`,
      sig: budget.date,
    })
  }

  // An autonomous day rolled, its plan carried over; the coordinator checks it. Kept raised, sig the day id:
  // one wake per day, told again after a refused wake.
  if (inputs.roll) memory.rolled = inputs.roll
  if (memory.rolled) {
    reasons.push({ key: 'dayroll', text: 'day rolled; the plan carried over: check it still fits', sig: memory.rolled.day })
  }

  // A key no longer raised is forgotten, unless its session is absent from this board altogether: a record caught
  // mid-write reads as no session, and forgetting would toast and wake again when it reappears. Kept one board.
  const present = new Set([...sessions.map(s => s.id), ...(board.coordinator ? [board.coordinator.id] : [])])
  const missing: string[] = []
  const forget = (key: string): boolean => {
    const colon = key.indexOf(':')
    const id = colon < 0 ? null : key.slice(colon + 1).split('#')[0] // ask:<session id>#<ask id>
    if (id === null || id === 'many' || present.has(id) || memory.missing.includes(key)) return true
    missing.push(key)
    return false
  }

  // Usage: hold wakes through a limit, then say once that the window reset or the account changed. The board's account
  // in use (j276 D7, D10) holds while at a limit, following a switch to another at its limit; a stray at-limit reading
  // of an account no longer in use holds nothing. The coordinator's own meter only while no account is in use (none
  // tracked: today's path).
  // A limit hold ends early once the account in use is under its limits, or is none the board tracks. An API error's
  // back-off ends at its time or once a main turn answers (j762): the account answers again, whatever the board's.
  const inUse = (board.accounts ?? []).find(a => a.inUse && a.state === 'tracked') ?? null
  const limit = inUse ? limitResetOf(inUse, now) : null
  const limitHeld = memory.holdUntil !== null && now < memory.holdUntil && memory.holdAccount !== ERROR_HOLD
  const endHold = (text: string, sig: string) => {
    reasons.push({ key: 'usage', text: `${text}: carry on from where you stopped`, sig })
    memory.holdUntil = null
    memory.holdAccount = null
  }
  if (inUse && limit !== null) {
    if (memory.holdAccount !== inUse.key || memory.holdUntil === null || limit > memory.holdUntil) {
      memory.holdUntil = limit
      memory.holdAccount = inUse.key
    }
  } else if (inUse && limitHeld) {
    endHold(memory.holdAccount === inUse.key ? `${accountName(inUse)} is under its limits again`
      : `the account in use changed to ${accountName(inUse)}, under its limits`, inUse.key)
  } else if (!inUse && limitHeld && memory.holdAccount !== null) {
    endHold('the account in use is one the board does not track', `untracked:${memory.holdAccount}`)
  }
  // j762: an error's back-off ends once a main turn answered (a sign-in error fixed held every wake, a Codex reply's
  // too, for 20 min). No 'usage' reason: the coordinator is working. A limit hold stays; an error this tick keeps it.
  if (inputs.turnOk && !inputs.usageSuspect && memory.holdAccount === ERROR_HOLD) {
    memory.holdUntil = null
    memory.holdAccount = null
    memory.errorHolds = 0
  }
  if (memory.holdUntil === null) {
    const reset = usage?.resetsAt ? Date.parse(usage.resetsAt) : NaN
    if (inputs.usageSuspect) {
      // The soonest reset of a window near its limit: the coordinator's own five-hour, the in-use account's five-hour. Never a seven-day: a hold to the weekly reset
      // for one error is days of silence (the limit hold at LIMIT_PERCENT covers a weekly window at its limit).
      const near = [usage, ...(inUse && !NO_FIVE_HOUR_PLANS.includes(inUse.plan ?? '') ? [inUse.fiveHour] : [])]
        .filter((window): window is Usage => window != null && window.percentUsed >= SUSPECT_PERCENT)
        .map(window => (window.resetsAt ? Date.parse(window.resetsAt) : NaN))
        .filter(at => at > now)
      const backoff = Math.min(ERROR_BACKOFF_MS * 2 ** Math.min(memory.errorHolds, 10), ERROR_BACKOFF_MAX_MS)
      memory.holdUntil = near.length > 0 ? Math.min(...near) : now + backoff
      memory.holdAccount = ERROR_HOLD
      memory.errorHolds += 1
    } else if (!inUse && usage !== null && usage.percentUsed >= LIMIT_PERCENT && reset > now) {
      memory.holdUntil = reset
      memory.holdAccount = null
    }
  }
  if (inputs.wakeOk) memory.errorHolds = 0
  const held = memory.holdUntil !== null && now < memory.holdUntil
  if (memory.holdUntil !== null && !held) {
    reasons.push({ key: 'usage', text: `usage window reset at ${clock(memory.holdUntil)}: carry on from where you stopped`, sig: String(memory.holdUntil) })
    memory.holdUntil = null
    memory.holdAccount = null
  }

  // Accounts (j276): switch advice (j497 D5) toasts and tells the coordinator once per target change (the key is
  // forgotten while unraised, so a user who leaves and returns is told again); an account the board does not
  // track, switched to, asks the coordinator once per switch to ask the user (D3).
  const tracking = (board.accounts ?? []).some(a => a.state === 'tracked')
  for (const a of board.accounts ?? []) {
    if (a.advice?.kind === 'switch') {
      // Per target and its weekly window, not the account in use (a move between two others is no target change):
      // the index from the anchor, so a reset wandering within the window keeps it.
      const reset = a.sevenDay?.resetsAt ? Date.parse(a.sevenDay.resetsAt) / 1000 : NaN
      const sig = Number.isFinite(reset) ? String(Math.round((reset - a.anchor) / WEEK_SECONDS)) : ''
      const key = `switch:${a.key}`
      const advised = oneLine(a.advice.text)
      raised.push({ who: accountName(a), key, sig, toast: { title: 'Switch advised', text: advised } })
      reasons.push({ key, text: `switch advised: ${advised}; tell the user once: the switch is their /login`, sig })
    }
    // j74 C: free resets left are not readable without the user's login token; at a weekly limit, say one may be.
    if (a.inUse && a.state === 'tracked') {
      const full = ([['weekly', a.sevenDay], ['Fable weekly', a.fable ?? null]] as const)
        .map(([what, window]) => ({ what, reset: window && window.percentUsed >= LIMIT_PERCENT && window.resetsAt ? Date.parse(window.resetsAt) : NaN }))
        .find(limit => limit.reset > now)
      if (full) raised.push({ who: accountName(a), key: `weeklimit:${a.key}`, sig: `${full.what}:${full.reset}`, toast: { title: 'Weekly limit',
        text: `${accountName(a)} is at its ${full.what} limit until ${dayClock(full.reset)}: a free reset may be left (/limit-reset in a session)` } })
    }
    if (!a.prompt) continue
    const reset = a.sevenDay?.resetsAt ? Date.parse(a.sevenDay.resetsAt) : NaN
    const moved = tracking
      ? `; or, if it is a tracked account whose weekly reset moved, sessions.py account moved ${a.key} --into <that account>`
      : ''
    reasons.push({
      key: `account:${a.key}`,
      text: `the user is on an account the board does not track (key ${a.key}` +
        `${Number.isFinite(reset) ? `, week resets ${dayClock(reset)} local` : ''}): ask whether to track it and its plan ` +
        `(Pro, Max, Ultra, Teams Standard or Teams Premium), then sessions.py account track ${a.key} ` +
        `--plan pro|max|ultra|teams-standard|teams-premium${moved}; ` +
        `or sessions.py account not-now|never ${a.key}`,
      sig: a.promptSince ?? '',
    })
  }
  // j707: a Codex account near its limit, once per account and window (other-near.ts). Indication only: no hold.
  for (const n of otherNear(board.otherTools ?? [], dayClock, headerName)) {
    raised.push({ who: n.who, key: n.key, sig: n.sig, toast: { title: n.title, text: n.text } })
    reasons.push({ key: n.key, text: n.text, sig: n.sig })
  }

  // Needs you: every question for the user, once each (a prompt once it has waited); a stuck session holding clearance,
  // once, to the coordinator: on a question, or on a command it asked the user to run (once per newest ask), so its
  // place goes to other work (coordinator.md §4). Only an ask bearing on its grant makes it stuck (j128: an old ask
  // about other work, at-PC or not, called a working session stuck).
  for (const s of sessions) {
    const q = question(s)
    const toastable = stuckKind(s) === 'user' || (s.idleMinutes ?? 0) * MIN >= PROMPT_TOAST_MS
    if (q && toastable)
      raised.push({ who: nameOf(s), key: `needs:${s.id}`, sig: q, toast: { title: `${tagged(s)} needs you`, text: q } })
    const newest = asksOnGrant(s).at(-1)
    const stuck = stuckText(s)
    const why = stuck || (newest ? (newest.run ? `waits on you to run a command (${newest.why})` : `waits on your answer (${newest.why})`) : '')
    if (why && s.cleared && s.cleared.left > 0 && !s.isBusy && (s.idleMinutes ?? 0) >= STALL_MINUTES && !parked(s) && !halted)
      reasons.push({ key: `stuck:${s.id}`, text: `${nameOf(s)} stuck with ${s.cleared.left} cleared: ${why}`, sig: stuck || newest!.at, report: true })
  }
  const lead = board.coordinator
  const leadWaits = lead !== null && isWaiting(lead.state)
  memory.leadWaitingSince = leadWaits ? (memory.leadWaitingSince ?? now) : null
  const leadStuck = lead?.stuck && kindOfStuck(lead.stuck, lead.stuckKind) === 'user'
    && !answeredStuck(lead.stuck, lead.stuckKind, lead.stuckAnswered, lead.asks) ? lead.stuck : '' // j145: an answered line waits on it
  if (lead && (leadStuck || (leadWaits && now - (memory.leadWaitingSince ?? now) >= PROMPT_TOAST_MS))) {
    const text = leadStuck || 'waiting at a prompt'
    raised.push({ who: headerName(lead.name), key: `needs:${lead.id}`, sig: text, toast: { title: `${headerName(lead.name)} needs you`, text } })
  }
  // The coordinator's own turn may hang: only the user can end it. A backup they picked takes over by itself (sessions_seat_silent.py).
  if (lead && quietSince(lead))
    raised.push({ who: headerName(lead.name), key: `hung:${lead.id}`, sig: quietSince(lead), toast: {
      title: `${headerName(lead.name)} may hang`, text: `No step since ${dayClock(Date.parse(quietSince(lead)))}: look at its window` } })
  // What a session asks of you (`sessions.py ask`): a command to run or a question (j441), told once each, never a wake;
  // the session is waiting on the user. A question its stuck line says already has its toast above. j171 D2, D3: a
  // `later` ask (work goes on) or a `sameAs` duplicate (shown once, under the older ask) is never told nor relayed.
  const askers = [...sessions.map(s => ({ id: s.id, name: nameOf(s), title: tagged(s), asks: s.asks, stuck: s.status?.stuck ?? '' })),
    ...(lead ? [{ ...lead, name: headerName(lead.name), title: headerName(lead.name) }] : [])] // the coordinator is never in a space
  for (const a of askers)
    for (const ask of (a.asks ?? []).filter(item => !item.answered && !item.later && !item.sameAs)) // review M2: answered: never re-told
      if (ask.run || ask.why !== a.stuck)
        raised.push({ who: a.name, key: `ask:${a.id}#${ask.id}`, sig: ask.at,
          toast: { title: ask.run ? `${a.title} asks you to run a command` : `${a.title} asks you`, text: ask.why } })
  // j631 D6: while remote, a session's new ask also wakes the coordinator, to relay it to the phone; one for the PC, or
  // answered, waits. Its end wakes it once to stop relaying; no notification: the user is at the PC. These wake with
  // no day open too (the user is away either way); remoteWas stays set until the end is told (a busy tick loses none).
  const remoteKeys = new Set<string>()
  if (board.remote)
    for (const s of sessions)
      for (const ask of s.asks ?? [])
        if (!ask.atPc && !ask.answered && !ask.later && !ask.sameAs) {
          remoteKeys.add(`ask:${s.id}#${ask.id}`)
          reasons.push({ key: `ask:${s.id}#${ask.id}`, sig: ask.at, report: true, text: `${nameOf(s)} asks the user` +
            `${ask.run ? ' to run a command' : ''}, a${ask.id}: ${ask.why} (remote: sessions.py remote; remote.md)` })
        }
  if (memory.remoteWas && !board.remote) {
    remoteKeys.add('remote-ended')
    reasons.push({ key: 'remote-ended', sig: String(now),
      text: 'remote ended: the user is at the PC again (a typed prompt in a session, or remote off); ' +
        'stop sending questions to the phone' })
  }

  // A usage limit (j279): a session's own newest reading at 99%+ names when it resets, each account its own. Until
  // then its stall is explained: no Carry on, no wake. At the reset, one idle since before it gets the mod's Carry on
  // once, whatever Carry on its grant had; a mod message costs no model call, so the coordinator's own hold does not
  // stop it.
  const limitedUntil = (s: BoardSession) => (s.limitedUntil ? Date.parse(s.limitedUntil) : NaN)
  const resetAt = (s: BoardSession) => {
    const until = limitedUntil(s)
    return until <= now && now - until < DAY_MS && (s.idleMinutes ?? 0) * MIN >= now - until ? until : NaN
  }
  for (const [id, until] of Object.entries(memory.resetNudged))
    if (!(now - Date.parse(until) < DAY_MS)) delete memory.resetNudged[id]

  // A held task is not ready work (projects D3): it waits on another; nor, autonomous, a job a tied line holds (T5-M1).
  const perJob = board.projectMode?.mode === 'autonomous'
  const heldTasks = new Set((board.jobs ?? []).filter(job => job.held).map(job => job.id))
  const openJob = (s: BoardSession, id: number) => !heldTasks.has(id) && !tiedJobs(s, perJob).has(id)
  const nextReady = (s: BoardSession) =>
    s.status?.nextJobs?.length ? s.status.nextJobs.some(id => openJob(s, id)) : (s.status?.next.length ?? 0) > 0
  const openQueued = (s: BoardSession) => (s.queued ?? []).filter(item => openJob(s, item.id))
  const waits = (s: BoardSession) => waitsOnSomeone(s, perJob, nextReady(s) || openQueued(s).length > 0)
  // j126 (issue: an open user ask on one job silenced a stall on an unrelated grant): for stalled and spent only, what
  // counts as waiting is what bears on the granted jobs; the same rule attended and autonomous.
  const waitsOnGrant = (s: BoardSession) => {
    if (!s.cleared?.jobs) return waits(s) // an older sessions.py names no jobs: any open ask holds, as before
    return isWaiting(s.state) || Boolean(stuckLine(s)) || asksOnGrant(s).length > 0
  }

  // Stalled: clearance left and idle, with nothing to explain it. Two or more at once: one reason. Parked: none (j55).
  const stalled = sessions.filter(
    s =>
      !paused &&
      !parked(s) &&
      !(limitedUntil(s) > now) &&
      s.cleared !== null &&
      s.cleared.left > 0 &&
      !s.isBusy && // the record's busy, trusted even unverified: an unchecked session is never nudged as stalled
      (s.idleMinutes ?? 0) >= STALL_MINUTES &&
      s.waitsOn === null &&
      !waitsOnGrant(s),
  )
  // The mod's own Carry on first, once per grant; one undelivered, or still stalled five minutes on, wakes the
  // coordinator as before. None while the usage window holds: the sessions share that limit.
  const nudges: Nudge[] = []
  for (const id of inputs.nudgeRefused) {
    if (memory.nudged[id]) memory.nudged[id] = { ...memory.nudged[id], refused: true }
    memory.news = memory.news.filter(n => n.key !== `nudged:${id}`)
  }
  const canNudge = inputs.nudge && lead !== null && !!day?.open && !held
  // j173 (no stampede): at most RESET_NUDGES_PER_TICK a tick, longest idle first; the rest wait their turn, neither
  // Carry on nor wake this tick (`reset` holds both kinds), so the sessions do not all start heavy work together.
  const reset = new Set<string>()
  const resetDue = stalled
    .filter(s => inputs.nudge && lead !== null && !!day?.open && !Number.isNaN(resetAt(s)) && memory.resetNudged[s.id] !== s.limitedUntil)
    .sort((a, b) => (b.idleMinutes ?? 0) - (a.idleMinutes ?? 0))
  for (const [turn, s] of resetDue.entries()) {
    const until = resetAt(s)
    reset.add(s.id)
    if (turn >= RESET_NUDGES_PER_TICK || lead === null) continue
    nudges.push({ id: s.id, name: nameOf(s), text: carryOn(lead, s.cleared!) })
    memory.resetNudged[s.id] = s.limitedUntil!
    memory.nudged[s.id] = { sig: s.cleared!.grantedAt, at: now } // still stalled five minutes on: the coordinator
    const news = { key: `nudged:${s.id}`, text: `the mod sent ${nameOf(s)} Carry on at ${clock(now)} (its usage limit reset at ${clock(until)})` }
    memory.news = [...memory.news.filter(n => n.key !== news.key), news].slice(-NEWS_KEPT)
  }
  // j58 T7: outside work the coordinator cleared waits on a stalled session (same predicate: granted, clearance left,
  // idle, not parked, limited or waiting): the mod's Carry on once per job. One Carry on a session this tick covers its
  // jobs: a reset one sent, or the stall one below (no Carry on for this grant yet); that message gains the backlog line
  // (R37). No Carry on possible (option off, day closed, usage hold), a reset turn deferred (j173) or this grant's Carry
  // on refused (F4: the coordinator is woken at once, review I1): no nudge, the job stays unmarked for a later tick.
  // Before wakeFor: a fresh `nudged` stamp waits NUDGE_WAIT_MS before the coordinator is woken. No mod: the target
  // reads `sessions.py backlog` at turn start; the coordinator's heartbeat covers an idle one.
  const externalNudged = (memory.externalNudged ??= {})
  const boardJobIds = new Set((board.jobs ?? []).map(job => String(job.id)))
  for (const id of Object.keys(externalNudged)) if (!boardJobIds.has(id)) delete externalNudged[id]
  const outsideWork = (board.jobs ?? []).filter(job => job.origin === 'external' && job.clearedAt && !job.closedAt && !job.held)
  const backlogLineFor = new Set<string>() // sessions whose stall Carry on below carries the backlog line
  for (const s of stalled) {
    const sentNow = nudges.find(n => n.id === s.id)
    const told = memory.nudged[s.id]
    const toldThisGrant = told?.sig === s.cleared!.grantedAt
    if (!canNudge || (reset.has(s.id) && !sentNow) || (!sentNow && toldThisGrant && told?.refused)) continue
    const waiting = outsideWork.filter(job => job.owner.id === s.id && !externalNudged[String(job.id)])
    if (waiting.length === 0) continue
    for (const job of waiting) externalNudged[String(job.id)] = true
    if (sentNow) sentNow.text = `${sentNow.text}\n${EXTERNAL_CARRY_ON}`
    else if (!toldThisGrant) backlogLineFor.add(s.id)
    if (sentNow || !toldThisGrant) continue
    nudges.push({ id: s.id, name: nameOf(s), text: EXTERNAL_CARRY_ON })
    // Restamp (review M2): a due coordinator wake waits NUDGE_WAIT_MS more, once per new job; a fresh Carry on earns it.
    memory.nudged[s.id] = { sig: s.cleared!.grantedAt, at: now }
    const handles = waiting.map(job => `j${job.id}`).join(', ')
    const news = { key: `nudged:${s.id}`, text: `the mod sent ${nameOf(s)} Carry on at ${clock(now)} (cleared outside work waits: ${handles})` }
    memory.news = [...memory.news.filter(n => n.key !== news.key), news].slice(-NEWS_KEPT)
  }
  const wakeFor = stalled.filter(s => {
    if (reset.has(s.id)) return false
    const told = memory.nudged[s.id]
    if (told?.sig === s.cleared!.grantedAt) return told.refused === true || now - told.at >= NUDGE_WAIT_MS
    if (!canNudge) return true
    const backlogLine = backlogLineFor.has(s.id) ? `\n${EXTERNAL_CARRY_ON}` : ''
    nudges.push({ id: s.id, name: nameOf(s), text: carryOn(lead!, s.cleared!) + backlogLine })
    memory.nudged[s.id] = { sig: s.cleared!.grantedAt, at: now }
    const news = { key: `nudged:${s.id}`, text: `the mod sent ${nameOf(s)} Carry on at ${clock(now)} (idle ${s.idleMinutes} min with ${s.cleared!.left} cleared)` }
    memory.news = [...memory.news.filter(n => n.key !== news.key), news].slice(-NEWS_KEPT)
    return false
  })
  const after = (s: BoardSession) => {
    const until = resetAt(s)
    const limit = Number.isNaN(until) ? '' : `; its usage limit reset at ${clock(until)}`
    const told = memory.nudged[s.id]
    if (told?.sig !== s.cleared!.grantedAt) return limit
    return (told.refused ? "; the mod's Carry on did not reach it" : `, after the mod's Carry on at ${clock(told.at)}`) + limit
  }
  // j129: a live agent of its own explains an idle session; none means "waiting on an agent" is likely a dead one.
  const agentsOf = (s: BoardSession) => s.agents === undefined ? '' :
    s.agents === 0 ? '; no agent of its own running' : `; ${s.agents} agent${s.agents === 1 ? '' : 's'} of its own running`
  for (const [id, told] of Object.entries(memory.nudged)) {
    const s = sessions.find(x => x.id === id)
    if ((s && s.cleared === null) || now - told.at >= DAY_MS) delete memory.nudged[id]
  }

  // A session waiting on a cold one (warm and cold, spec 2026-10-17 D4; user 2026-10-17: a wait alone does not justify
  // waking the cold session, scheduling is the coordinator's): after STALL_MINUTES the coordinator is woken, once per
  // wait (`since` is the signature), to wake it with a grant, give the waiter other work, or let it wait. The mod sends
  // the cold one nothing. Nothing while the day is paused; the wake's own gates (open day, usage hold) apply as to any reason.
  // Waiter or holder parked (j55): none; a grant to a parked holder is refused anyway.
  for (const s of paused ? [] : sessions) {
    const wait = s.waitsOn
    if (parked(s) || !wait?.cold || !(now - Date.parse(wait.since) >= STALL_MINUTES * MIN)) continue
    const target = sessions.find(t => t.id === wait.id)
    if (!target || parked(target)) continue
    const waiter = nameOf(s)
    const holder = nameOf(target)
    const filedBy = (target.queued ?? []).filter(item => item.sender?.id === s.id).map(item => `j${item.id}`)
    const idle = typeof target.idleMinutes === 'number' ? `, idle ${target.idleMinutes} min` : ''
    reasons.push({
      key: `waits:${s.id}`,
      text:
        `${waiter} waits on ${holder} (cold${idle}), ${holder} holds ${filedBy.length > 0 ? filedBy.join(', ') : `work from ${waiter}`}: ` +
        `wake ${commandName(target)} with a grant, give ${waiter} other work, or let ${waiter} wait`,
      sig: wait.since,
    })
  }

  // News waits for a wake, hours at times (j166): once its grant changed or went it says nothing true of now.
  memory.news = memory.news.filter(n => {
    if (!n.key.startsWith('nudged:')) return true
    const id = n.key.slice('nudged:'.length)
    const s = sessions.find(x => x.id === id)
    return memory.nudged[id] !== undefined && (!s || s.cleared?.grantedAt === memory.nudged[id].sig)
  })
  if (wakeFor.length === 1) {
    const s = wakeFor[0]
    reasons.push({ key: `stalled:${s.id}`, text: `${nameOf(s)} idle ${s.idleMinutes} min with ${s.cleared!.left} cleared${after(s)}${agentsOf(s)}`, sig: s.cleared!.grantedAt, repeats: true })
  } else if (wakeFor.length > 1) {
    const names = wakeFor.map(nameOf).join(', ')
    reasons.push({ key: 'stalled:many', text: `${wakeFor.length} cleared sessions idle ${STALL_MINUTES}+ min: ${names} (a usage limit?)`, sig: wakeFor.map(s => s.id).join(', '), repeats: true })
  }

  // Hung: a turn with no model step for an hour (sessions_board_activity.py quiet_since) and no agent of its own at
  // work. Told once per silence, to look, never to act: a tool of a kind with no time limit is not told apart. Not
  // held by a usage limit: that ends a turn.
  for (const s of paused ? [] : sessions) {
    if (!quietSince(s) || parked(s)) continue
    reasons.push({ key: `hung:${s.id}`, sig: quietSince(s),
      text: `${nameOf(s)} busy, but no step since ${dayClock(Date.parse(quietSince(s)))} and no agent of its own counted: it may hang, and then ` +
        'reads no message. Run sessions.py board; still so in ten minutes: ask the user (sessions.py ask) to stop its turn, ' +
        'and give what it holds to another chat' })
  }

  // Spent: a grant used up, idle, and not released: once per grant.
  for (const s of paused ? [] : sessions) {
    if (s.cleared && s.cleared.left === 0 && !s.isBusy && (s.idleMinutes ?? 0) >= STALL_MINUTES && !waitsOnGrant(s))
      reasons.push({ key: `spent:${s.id}`, text: `${nameOf(s)} used its clearance without Done`, sig: s.cleared.grantedAt })
  }

  // Holding a place (j78: one held a place 11 h): the board's `holdsPlace`. Once per grant (sig: session id + grant
  // stamp), kept in `placeHeld` so a board that stops flagging it a while does not tell it again: kept while the
  // grant stands (`at` = last seen), dropped when it changes or the session is off the board a day.
  for (const [id, told] of Object.entries(memory.placeHeld)) {
    const s = sessions.find(x => x.id === id)
    if (s ? told.sig !== `${s.id}@${s.cleared?.grantedAt}` : now - told.at >= DAY_MS) delete memory.placeHeld[id]
    else if (s) told.at = now
  }
  for (const s of paused ? [] : sessions) {
    if (!s.holdsPlace || !s.cleared) continue
    const sig = `${s.id}@${s.cleared.grantedAt}`
    if (memory.placeHeld[s.id]?.sig === sig) continue
    reasons.push({ key: `holding:${s.id}`, sig,
      text: `${nameOf(s)} cleared and idle ${s.idleMinutes} min, holding a place: grant ${commandName(s)} --count 0 frees it` })
  }

  // Free place: told once per change: a session newly ready (next tasks of its own, or work the coordinator queued
  // for it), or fewer working than last told. A held task is not ready work (projects D3): it waits on another.
  // Items other sessions filed do not make a cold session ready alone: until it holds PEER_BATCH of them, the oldest is
  // PEER_MAX_AGE_MS old, or a session waits on one (a grant serves that wait), one grant would pay a cold write
  // for little. Work the coordinator queued, or the session's own next tasks, ready it at once.
  const awaited = (s: BoardSession, item: BoardQueued) =>
    item.sender !== undefined && sessions.some(t => t.id === item.sender!.id && t.waitsOn?.id === s.id && !parked(t))
  const batching = (s: BoardSession): boolean => {
    if (!s.cold || nextReady(s)) return false
    const open = openQueued(s)
    if (open.length === 0 || open.length >= PEER_BATCH || open.some(item => item.sender === undefined || awaited(s, item))) return false
    return !open.some(item => now - Date.parse(item.queued) >= PEER_MAX_AGE_MS)
  }
  const ready = sessions.filter(
    s =>
      !parked(s) && // j55: never ready, so no free or warm wake names it
      (nextReady(s) || openQueued(s).length > 0) &&
      !batching(s) &&
      !s.cleared?.left &&
      !s.isBusy &&
      !waits(s) &&
      !(s.releaseHolds ?? s.releasedAt !== null) && // j191: holds ACTIVE_MINUTES; older sessions.py: any stamp
      s.waitsOn === null,
  )
  // Room for a grant (q3): `grant` refuses past the day's total, counting what started and what is cleared but not
  // yet started, so a free place without room wakes nobody.
  const clearedLeft = sessions.reduce((sum, s) => sum + (s.cleared?.left ?? 0), 0)
  const room = day?.total == null || day.started + clearedLeft < day.total
  const places = day ? day.atOnceNow ?? day.atOnce : 0 // j440: the week's pace may move the day's number
  // After advance ran (j549 D3) it filled what the day's plan could: a free place is the coordinator's only when advance
  // granted nothing and said so (its free need, whose text the wake carries).
  const advance = inputs.advance ?? null
  const freeNeed = advance?.needs.find(isFreeNeed) ?? null
  const advanceLeavesFree = advance === null || (advance.sends.length === 0 && freeNeed !== null)
  let free: { working: number; ids: string[] } | null = null
  if (!paused && day?.open && room && day.working < places && ready.length > 0) {
    const ids = ready.map(s => s.id)
    let seen = memory.freeSeen
    if (seen?.missedAt !== undefined) {
      seen = now - seen.missedAt > 2 * FREE_GONE_MS ? null : { working: seen.working, ids: seen.ids }
      memory.freeSeen = seen
    }
    if (advanceLeavesFree && (seen === null || day.working < seen.working || ids.some(id => !seen.ids.includes(id)))) {
      reasons.push({ key: 'free', text: freeNeed?.text ?? `${day.working} of ${places} working${day.paceNote ? ` (${day.paceNote})` : ''}; ready: ${ready.map(nameOf).join(', ')}` })
      free = { working: day.working, ids: [...new Set([...(seen?.ids ?? []), ...ids])] }
    }
  } else if (memory.freeSeen !== null) {
    const missedAt = memory.freeSeen.missedAt ?? now
    memory.freeSeen = now - missedAt >= FREE_GONE_MS ? null : { ...memory.freeSeen, missedAt }
  }

  // Advance's other needs (a grant refused, dropped work): once per sig, never while paused (j549 D3). A sig gone from
  // its answer is forgotten, so it is told again if it comes back; one that did not run forgets nothing.
  const needs = advance?.needs.filter(need => !isFreeNeed(need)) ?? []
  // j191 review I1: a `blocked:` sig stays told while missing under BLOCKED_GRACE_MS (a busy blip), as `freeSeen`.
  if (advance !== null) {
    const blockedSeen = (memory.blockedSeen ??= {})
    for (const need of needs) if (need.sig.startsWith('blocked:')) blockedSeen[need.sig] = now
    for (const sig of Object.keys(blockedSeen)) if (now - blockedSeen[sig] >= BLOCKED_GRACE_MS) delete blockedSeen[sig]
    memory.needsSeen = memory.needsSeen.filter(sig => needs.some(need => need.sig === sig) || sig in blockedSeen)
  }
  if (!paused) for (const need of needs) if (!memory.needsSeen.includes(need.sig)) reasons.push({ key: `needs:${need.sig}`, text: need.text })

  // Held Dones (j549 D3): one wake, which carries the digest. No test of turns since: the list is cleared exactly when a
  // digest entered, so one still held was carried by none (a /compact, a prompt whose context did not enter). Once per
  // oldest. F2: due while the coordinator's cache is warm, its warmUntil within WARM_LEAD_MS (or not known: the oldest
  // digestWaitMs old); cold (flagged, or warmUntil past): only at DIGEST_COLD_MS, else the next wake or prompt carries it.
  const heldDones = inputs.held ?? null
  const leadWarmUntil = board.coordinator?.warmUntil ? Date.parse(board.coordinator.warmUntil) : NaN
  const leadCold = board.coordinator?.cold === true || leadWarmUntil <= now
  const heldFor = heldDones ? now - heldDones.oldestAt : 0
  const digestDue = leadCold ? heldFor >= DIGEST_COLD_MS
    : heldFor >= digestWaitMs(board.warmMinutes) || leadWarmUntil - now <= WARM_LEAD_MS
  if (!paused && heldDones && heldDones.count > 0 && digestDue) {
    const plural = heldDones.count === 1 ? '' : 's'
    reasons.push({ key: 'digest', text: `${heldDones.count} routine Done${plural} held since ${clock(heldDones.oldestAt)}: their digest is attached`, sig: String(heldDones.oldestAt) })
  }

  // Warm (j290): a ready session whose cache lapses within WARM_LEAD_MS, a place free: a grant now saves re-writing its
  // whole context. Once per warm window (sig: its warmUntil); none past it (the board says cold then).
  if (!paused && day?.open && room && day.working < places)
    for (const s of ready) {
      const left = s.warmUntil ? Date.parse(s.warmUntil) - now : NaN
      if (!(left > 0 && left <= WARM_LEAD_MS)) continue
      const size = s.context != null ? `${Math.round(s.context / 1000)}k context` : 'context not known'
      reasons.push({
        key: `warm:${s.id}`,
        text: `${nameOf(s)} stays warm ${Math.ceil(left / MIN)} more min (${size}): grant it before then, or its wake re-writes the whole context`,
        sig: s.warmUntil!,
      })
    }

  // Day end: a day that started something, then nothing busy and no grant held for fifteen minutes.
  const quietDay =
    !paused && !!day?.open && day.started > 0 && !coordinator.busy && !sessions.some(s => s.isBusy || s.cleared !== null)
  memory.dayEndSince = quietDay ? (memory.dayEndSince ?? now) : null
  if (quietDay && day && now - (memory.dayEndSince ?? now) >= DAY_END_MS) {
    const count = board.needs?.count ?? raised.length // older data: what this tick raised
    const waits = board.needs ? `thing${count === 1 ? '' : 's'} waiting on you` : `question${count === 1 ? '' : 's'} waiting`
    raised.push({
      who: 'day end',
      key: 'dayend',
      sig: day.since,
      toast: { title: 'Day done', text: `${day.started} started, ${count} ${waits}` },
    })
    // An autonomous project (j68) has no user to tell: the mod's roll opens the next day.
    const endText = board.projectMode?.mode === 'autonomous'
      ? `day quiet: the roll opens tomorrow at ${board.projectMode.dayStart}`
      : `day end: nothing running and no grant for ${DAY_END_MS / MIN} min`
    if (day.mode === 'auto') reasons.push({ key: 'dayend', text: endText, sig: day.since })
  }

  // Toasts: each once; held while a heavy program runs; at most three a tick.
  const fresh = raised.filter(r => memory.toasted[r.key] !== r.sig)
  for (const key of Object.keys(memory.toasted))
    if (key !== 'dayend' && !raised.some(r => r.key === key) && forget(key)) delete memory.toasted[key]
  for (const r of fresh) memory.toasted[r.key] = r.sig
  let toasts: Toast[] = []
  if (inputs.quiet) memory.deferred.push(...fresh.map(r => ({ who: r.who, toast: r.toast })))
  else {
    const out: { who: string; toast: Toast }[] = []
    if (memory.deferred.length > 0) {
      out.push({
        who: 'while you were busy',
        toast: {
          title: 'While you were busy',
          text: memory.deferred.map(d => `${d.toast.title}: ${d.toast.text}`).join('; '),
        },
      })
      memory.deferred = []
    }
    out.push(...fresh.map(r => ({ who: r.who, toast: r.toast })))
    if (out.length > MAX_TOASTS) {
      const rest = out.slice(MAX_TOASTS - 1)
      out.splice(MAX_TOASTS - 1, rest.length, {
        who: 'more',
        toast: { title: `${rest.length} more need you`, text: rest.map(r => r.who).join(', ') },
      })
    }
    toasts = out.map(o => o.toast)
  }

  // Wake: the reasons not yet told (or due again), when a day is open (no day: the remote ones alone), the coordinator
  // is free and nothing holds.
  const due = reasons.filter(r => {
    if (!day?.open && !remoteKeys.has(r.key)) return false
    if (r.sig === undefined) return true
    const told = memory.delivered[r.key]
    return told === undefined || told.sig !== r.sig || (r.repeats === true && now - told.at >= REPEAT_MS)
  })
  // j128: a stuck reason told stays told while what it named is still open on the session (sig = its stuck line's text
  // or an ask's `at`), though the session worked between, its grant lapsed or it was granted again.
  const stuckOpen = (key: string) => {
    if (!key.startsWith('stuck:')) return false
    const s = sessions.find(item => `stuck:${item.id}` === key)
    const sig = memory.delivered[key].sig
    return s !== undefined && (stuckText(s) === sig || openAsks(s).some(item => item.at === sig))
  }
  for (const key of Object.keys(memory.delivered))
    if (!reasons.some(r => r.key === key) && !stuckOpen(key) && forget(key)) delete memory.delivered[key]
  memory.missing = missing
  const settled = coordinator.lastActiveMs === null || now - coordinator.lastActiveMs >= SETTLE_MS
  let wake: Reason[] | null = null
  let wakeNews: Reason[] = []
  if (due.length > 0 && !coordinator.busy && settled && !held) {
    wake = [...due.map(r => ({ key: r.key, text: r.text, ...(r.report ? { report: true as const } : {}) })), ...memory.news]
    wakeNews = memory.news
    memory.news = []
    for (const r of due) if (r.sig !== undefined) memory.delivered[r.key] = { sig: r.sig, at: now }
    for (const r of due) if (r.key.startsWith('needs:')) memory.needsSeen.push(r.key.slice('needs:'.length))
    for (const r of due) if (r.key.startsWith('holding:')) memory.placeHeld[r.key.slice('holding:'.length)] = { sig: r.sig!, at: now }
    if (free) memory.freeSeen = free
  } else if (free === null && memory.freeSeen && day?.open && day.working < places) {
    memory.freeSeen = { ...memory.freeSeen, working: Math.max(memory.freeSeen.working, day.working) }
  }
  if (!day?.open) memory.news = []
  memory.remoteWas = !!board.remote || (memory.remoteWas && !wake?.some(r => r.key === 'remote-ended'))
  return { toasts, wake, nudges, memory, wakeNews }
}

// j161 Part 2 (reopen on grant, ruling R11): which closed session the coordinator's tick asks the Sinter extension (sinter.sinter)
// to open (reopen.json), and which asks failed. Pure; the caller runs `sessions.py busy --json` (exit 75: hold) before it
// writes, then records the write with reopenWritten. Every number is the board's (no copy of a sessions.py constant):
// reopenWaitMinutes, day.room (advance's _room), day.working/atOnceNow, planNotRunning, closedBars.
// target: the first pending or granted item with openMe, or a pending question identified by the board (j501).
// Neither choice grants work. Only on the coordinator's own board, the day open and not paused, room, a
// place free, no ask pending (board.reopening, or one of ours still inside the wait and not registered), under
// REOPEN_ATTEMPTS since it last ran and REOPEN_ATTEMPTS_TOTAL today. Every project mode (j169 rev 3 R1).
// failed: {id: day} for sessions whose last of REOPEN_ATTEMPTS, or of REOPEN_ATTEMPTS_TOTAL today, passed the wait
// unregistered: sessions.py reads it (reopen-failed.json) and shows `opened NAME, it did not start` in Needs you, no
// mod needed to read it.
// reopens: memory with today's entries only.
export const REOPEN_ATTEMPTS = 2
// Final review M3: seen running resets `attempts` (review I1), never this: a session that starts, is seen, then dies
// is not reopened without end. Past it, once its last wait passed unregistered: in `failed` (j433 review BI1), so
// sessions.py frees the place its granted plan item keeps.
export const REOPEN_ATTEMPTS_TOTAL = 4
export type ReopenChoice = { target: { id: string; name: string } | null; failed: Record<string, string>; reopens: ReopenMemory; held?: string }

export const reopenChoice = (board: Board, reopens: ReopenMemory, now: number): ReopenChoice => {
  const today = board.today?.date
  const kept: ReopenMemory = {}
  for (const [id, r] of Object.entries(reopens ?? {})) if (today !== undefined && r.day === today) kept[id] = { ...r }
  const none = { target: null, failed: {}, reopens: kept }
  if (board.reopenWaitMinutes === undefined || today === undefined) return none // an older sessions.py: never
  const waitMs = board.reopenWaitMinutes * MIN
  const closed = board.closedBars ?? []
  // Registered: running under this id, or no longer a closed bar (running under a new id, its former one aliased), or
  // (a new id nothing links: review m3) a running session carries the closed one's name.
  const runningNamed = (name: string | null | undefined) => !!name && board.sessions.some(s => s.name === name)
  const registered = (id: string) => {
    const bar = closed.find(c => c.id === id)
    return board.sessions.some(s => s.id === id) || !bar || runningNamed(bar.name)
  }
  // j169 review I1: a reopen seen running is forgotten, so a session closed later the same day can be reopened again;
  // its day total stays (M3).
  for (const [id, r] of Object.entries(kept))
    if (registered(id)) kept[id] = { day: r.day, attempts: 0, at: r.at, total: r.total ?? r.attempts }
  const failed: Record<string, string> = {}
  // j433 review BI1: past the day's total too (reopened, seen running, closed again): never tried again today, so
  // sessions.py frees the place its granted plan item keeps.
  for (const [id, r] of Object.entries(kept))
    if ((r.attempts >= REOPEN_ATTEMPTS || (r.total ?? r.attempts) >= REOPEN_ATTEMPTS_TOTAL) && now - r.at >= waitMs &&
      !registered(id)) failed[id] = r.day
  const day = board.day
  const pending = board.reopening != null ||
    Object.entries(kept).some(([id, r]) => r.attempts > 0 && now - r.at < waitMs && !registered(id))
  if (!board.caller.isCoordinator) return { ...none, failed }
  // j501: room is authoritative, including any configured autonomous limit. Never re-gate on shareSpent.
  const gate = board.halt ? `user ${board.halt.state}` : !day?.open ? 'day closed' : day.pausedUntil ? 'day paused' : day.room === false ? 'day or project limit' :
    day.room !== true ? 'room unknown' : pending ? 'reopen pending' :
    day.working < (day.atOnceNow ?? day.atOnce) ? '' : 'no place free'
  const plan: NonNullable<Board['reopenPlan']> = board.reopenPlan ?? board.planNotRunning ?? []
  const result: ReopenChoice = { ...none, failed }
  const skips: string[] = []
  for (const item of plan) {
    const bar = closed.find(c => c.id === item.id)
    const tried = kept[item.id]
    // The board checks the named jobs. A job-specific question may leave unrelated work ready.
    const question = item.hold === 'user' && bar && bar.work > 0 &&
      (bar.openMe ? bar.ready > 0 : bar.openMe === false && bar.ready === 0)
    const why = !bar ? 'no closed row' : bar.coordinator || item.id === board.coordinator?.id ? 'coordinator' :
      bar.transcriptGone ? 'transcript gone' : registered(item.id) ? 'already running' :
      bar.reopenFailed ? 'previous start failed' : item.hold === 'parked' ? 'parked' :
      !(question || (item.hold === undefined && bar.openMe)) ? 'no ready planned job' :
      tried && (tried.attempts >= REOPEN_ATTEMPTS || (tried.total ?? tried.attempts) >= REOPEN_ATTEMPTS_TOTAL)
        ? 'attempt limit' : gate
    if (!why && bar) {
      result.target = { id: item.id, name: bar.name ?? item.id.slice(0, 8) }
      break
    }
    // j483: only bounded plan handles and fixed reasons in the heartbeat. No wake, message, question text or name.
    skips.push(`${/^p\d{1,9}$/.test(item.item) ? item.item : 'plan item'}: ${why}`)
  }
  if (skips.length) result.held = skips.slice(0, 3).join(', ') + (skips.length > 3 ? ` (+${skips.length - 3} more)` : '')
  return result
}

// The memory after a reopen.json write for `id` at `now`: one more attempt today, and one more in the day's total.
export const reopenWritten = (reopens: ReopenMemory, id: string, day: string, now: number): ReopenMemory => {
  const before = reopens[id]
  const same = before !== undefined && before.day === day
  return { ...reopens, [id]: { day, attempts: same ? before.attempts + 1 : 1, at: now,
    total: same ? (before.total ?? before.attempts) + 1 : 1 } }
}

// j169 D6 (close when idle): which running session the coordinator's tick asks `sessions.py close-ask` to close. Pure;
// the rule is the board's (`closeByCoordinator`: sessions_board.close_by_coordinator), never copied here; an older
// board's `autoClose` is never read (j169 rev 3 R3). target: the first running row (board order) marked
// closeByCoordinator, never the coordinator, under CLOSE_ATTEMPTS for its process run; only on the
// coordinator's own board. closes: memory without entries whose row is gone or whose startedAt changed (review I5: a
// new process run starts fresh), and without `justAsked` (closedNews read it first). Final review I1: an exit-0 ask
// the extension refuses (tab on screen in the window in use) still counts, so spent asks drop once the board's
// userQuietMinutes pass since the last (`at`; older memory: from `now`): the run gets CLOSE_ATTEMPTS again. No field
// (older board): never dropped.
export const CLOSE_ATTEMPTS = 2
export type CloseChoice = { target: { id: string; name: string; startedAt: number | null } | null; closes: CloseMemory }

export const closeChoice = (board: Board, closes: CloseMemory | undefined, now: number): CloseChoice => {
  const kept: CloseMemory = {}
  const quiet = board.userQuietMinutes
  for (const [id, c] of Object.entries(closes ?? {})) {
    const row = board.sessions.find(s => s.id === id)
    if (!row || (row.startedAt ?? null) !== c.startedAt) continue
    const at = c.at ?? now
    if (c.attempts >= CLOSE_ATTEMPTS && typeof quiet === 'number' && now - at >= quiet * 60_000) continue
    kept[id] = { startedAt: c.startedAt, attempts: c.attempts, at }
  }
  if (!board.caller.isCoordinator) return { target: null, closes: kept }
  for (const s of board.sessions) {
    if (s.closeByCoordinator !== true || s.id === board.coordinator?.id) continue
    if ((kept[s.id]?.attempts ?? 0) >= CLOSE_ATTEMPTS) continue
    return { target: { id: s.id, name: s.name, startedAt: s.startedAt ?? null }, closes: kept }
  }
  return { target: null, closes: kept }
}

// The memory after a close-ask run counted for `id` at `now`: one more for that process run; a new startedAt starts
// at one.
export const closeAsked = (closes: CloseMemory, id: string, startedAt: number | null, now: number): CloseMemory => {
  const before = closes[id]
  return { ...closes, [id]: { startedAt, attempts: before && before.startedAt === startedAt ? before.attempts + 1 : 1,
    at: now, justAsked: true } }
}

// j169 m6: sessions a close-ask took (`asked`, id -> name), checked against this board. Gone from the running rows ->
// a news line for the coordinator's next wake (the phone) and forgotten. Kept while its row runs the same process run
// marked closeByCoordinator under CLOSE_ATTEMPTS, or the tick after an ask (`justAsked`: a close landing late, t2m1);
// else forgotten silently: no longer marked (used again or work queued; a later close is the user's), attempts
// spent, a new run.
// Read `closes` before closeChoice prunes it.
export const closedNews = (board: Board, asked: Record<string, string> | undefined, closes: CloseMemory | undefined,
  news: Reason[]): { asked: Record<string, string>; news: Reason[] } => {
  const kept: Record<string, string> = {}
  let told = news
  for (const [id, name] of Object.entries(asked ?? {})) {
    const row = board.sessions.find(s => s.id === id)
    if (!row) {
      const line = { key: `closed:${id}`, text: `closed ${headerName(name)} (idle, nothing queued)` }
      told = [...told.filter(n => n.key !== line.key), line].slice(-NEWS_KEPT)
      continue
    }
    const counted = closes?.[id]
    if (!counted || counted.startedAt !== (row.startedAt ?? null)) continue
    if (counted.justAsked || (row.closeByCoordinator === true && counted.attempts < CLOSE_ATTEMPTS)) kept[id] = name
  }
  return { asked: kept, news: told }
}
