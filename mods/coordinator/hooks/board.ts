// The board as `sessions.py board --json` prints it (ClaudeSessions, design §6), and the data file the dashboard
// page loads. Pure.

// `stuckKind`: who can unstick the stuck line (sessions.py, board truth §3): the user, a session (`stuckOn` names
// it) or the tree; '' with none. `stale`: the session worked 30+ min past the line (§4). Absent in older data: a
// line without a kind is the user's.
export type StuckKind = '' | 'user' | 'session' | 'blocked'
export type BoardStatus = {
  doing: string
  next: string[]
  nextJobs?: number[] // stage 4: each next task's job, aligned with next
  currentJob?: number | null // stage 4: the current job's id
  stuck: string
  at: string
  ageMinutes: number | null
  stuckKind?: StuckKind
  stuckOn?: string | null
  stuckJob?: number | null // j68 T5: the job the stuck line holds (`status --job`); absent or null: the whole session
  stuckAnswered?: boolean // j142: an answered ask is this line's question (its why, or named a<N>): holds nothing
  stale?: boolean
}
export type BoardRequest = { from: string; job: string; received: string }
// `id`: the waited-on session's id now; `cold`: it runs and a message to it would re-write its prompt cache (warm and
// cold, spec 2026-10-17). Absent in data from before it.
export type BoardWait = { name: string; job: string; since: string; id?: string; cold?: boolean }
// Work queued for a session (`sessions.py queue`); absent in data from before the queue. `sender`: the session that
// filed it (warm and cold, spec 2026-10-17 D3: any session may), its id now; absent on the coordinator's own items.
// `from`: cleared outside work (j58), its outside name; absent on any other item. Its body never rides the board (R25).
export type BoardQueued = {
  id: number; job: string; queued: string; sender?: { id: string; name: string }; from?: string
}
// A command the sandbox refused that the user must run (`sessions.py ask`): printable ASCII only. Absent in data
// from before asks.
// What a session asks of the user (`sessions.py ask`): a command (`run`), or with `run` empty a question or decision
// (j441); `job` the job it was asked in; `blocks` the job it holds (`ask --job`, j68 T5; absent or null: the whole session); `turn` the mod made it from a turn that ended on a question; `now` that
// question is the session's last word, waiting on the user's reply now (j444); `dialog` its question tool's dialog is
// open: only the PC answers it (j152). `later` work goes on without it: never toasted, woken or buzzed; `sameAs`
// "NAME aN": another running session's older ask with the same key, shown once (j171 D2, D3). Absent: neither.
export type BoardAsk = { id: number; run: string; why: string; at: string; job?: number | null; blocks?: number | null; turn?: boolean; dialog?: boolean; now?: boolean; detail?: string; atPc?: boolean; answered?: boolean; later?: boolean; sameAs?: string }
// A named group of sessions (the agreement's `## Spaces`; sessions.py spaces design §1): grouping only.
export type BoardSpace = { name: string; purpose: string; sessions: string[]; folders: string[] }
// A session parked (`sessions.py park`, j55): never ready, nudged, placed or granted. `until` null: until lifted.
export type Park = { by: 'coordinator' | 'self'; since: string; until: string | null; reason: string }

// An Antigravity chat's row (`sessions.py board --json` `antigravity[]`): display only, never in `sessions`, never named
// by a mod action. `status`: its own lines, already marked `(outside, unverified)`; `seenAt` null: never seen;
// `quietSeconds`: set while it is quiet; `open`: its open jobs counted; `place`: why it holds a place, else null.
export type AgBoardRow = {
  name: string; id: string; status: string | null; seenAt: string | null; busy: boolean; quietSeconds: number | null
  open: number; place: string | null
}

// A Pi session's row (`sessions.py board --json` `piSessions[]`, j381): an `antigravity[]` row's keys + `model` (marked as
// outside text; null: the state keeps none), `costToday` (USD; null: none), `noExtension` (Pi spec D5). Display only.
// Spelled out, not `AgBoardRow &`: the contract check (tests/board_contract.py) reads object types only.
export type PiBoardRow = {
  name: string; id: string; status: string | null; seenAt: string | null; busy: boolean; quietSeconds: number | null
  open: number; place: string | null
  model: string | null; costToday: number | null; noExtension: boolean
  role: string | null // the role whose seat it holds; null = a Pi seat (a member holding no seat too)
}

// A Codex role member's row (`sessions.py board --json` `codexSessions[]`, j636 S1d): an `antigravity[]` row's keys +
// `holder` (holds its role's seat). Codex has no hooks yet: seenAt null, never busy. Display only; spelled out as Pi's.
export type CodexBoardRow = {
  name: string; id: string; status: string | null; seenAt: string | null; busy: boolean; quietSeconds: number | null
  open: number; place: string | null
  holder: boolean
}

// j774: a Codex chat holding a place by an open coordinator task (`board --json` `codexPlaces[]`): its chat id, label,
// oldest open task (`m<id>`) and that task's send stamp (UTC), and how many more it holds. Display only.
export type CodexPlace = { chat: string; label: string; task: string; since: string; more: number }

// j475: one background task of a session (a run_in_background shell, a Monitor; sessions_background.background_state):
// running while its idle period trusts it, else how it ended, shown BACKGROUND_ENDED_MINUTES. Stamps UTC.
export type BackgroundLine = { what: string; kind: string; state: 'running' | 'done' | 'failed' | 'stopped' | 'ended'; since: string; endedAt: string | null }

export type BoardSession = {
  notesUnread?: number
  toTriage?: number
  name: string | null
  id: string
  shortId: string
  state: string
  waitingFor: string | null
  unverified: boolean
  isBusy: boolean
  cold?: boolean // idle past the prompt cache's life, with a big prompt: a message to it re-writes the whole prompt
  // j290: last request + WARM_MINUTES (sessions_base.py), past or not; null while busy or not known. context: the
  // last request's prompt, tokens (what a cold wake re-writes).
  warmUntil?: string | null
  context?: number | null
  agents?: number // its agents running now, as its mod last saved them (`sessions.py agents`); absent in older data
  background?: BackgroundLine[] // j475: its background tasks, newest first; absent in older data
  backgroundRunning?: number // j475: how many of them run now
  limitedUntil?: string | null // its own newest reading has a window at 99%+: that window's reset (j279)
  idleMinutes: number | null
  releasedAt: string | null // the last hand release's stamp, raw: the page shows it
  // j191: that release still keeps it from ready (within ACTIVE_MINUTES, as advance's _ready); absent in older data
  releaseHolds?: boolean
  // j191: why advance would not offer it work now (sessions_advance.not_ready: `no next line`, `asks the user`, ...);
  // null: it would, or no coordinator. Absent in older data.
  notReady?: string | null
  status: BoardStatus | null
  cleared: { left: number; count: number; tasks: string; grantedAt: string; jobs?: number[] } | null  // jobs: ids the grant names (j126); absent in older data
  open: BoardRequest[]
  waitsOn: BoardWait | null
  queued?: BoardQueued[]
  asks?: BoardAsk[]
  countsAsWorking: boolean
  // Why it holds a place at once (j289): its turn runs, clearance left, granted and stopped at a usage limit not yet
  // reset (j293), or the user prompted it lately (spokenAt).
  place?: 'busy' | 'cleared' | 'limited' | 'spoken' | null
  spokenAt?: string | null
  space?: string | null
  park?: Park | null // absent (older sessions.py) or null: not parked; readers test `!= null`
  // j78: cleared, idle 30+ min, no wait, ask or stuck line, holding a place while another waits for one
  // (sessions_advance.place_holders); absent in older data: not flagged
  holdsPlace?: boolean
  fableMark?: string | null // j108 D3: `Fable (key)` (main loop may run on Fable) | `Fable -> opus (<cause>)`; key sessions, autonomous
  // j161: open jobs it owns (+ answered asks), those advance could grant now, and closable now (sessions_board.can_close:
  // nothing queued, idle CLOSE_IDLE_MINUTES+). Absent in older data.
  work?: number
  ready?: number
  canClose?: boolean
  // j169: its process start (ms since 1970; null when unknown), and whether the coordinator may close its tab now
  // (rev 3 R3, sessions_board.close_by_coordinator: reopened by the coordinator, canClose, no stuck line, no question,
  // not used within USER_QUIET_MINUTES). Absent in older data.
  startedAt?: number | null
  closeByCoordinator?: boolean
  // j209: went idle after the user last looked at it (sessions_board.finished_unseen; seen.json). Absent in older data.
  finishedUnseen?: boolean
  triage?: boolean // j478 T: triage_due (sessions_workload.py): stamp missing or past TRIAGE_DUE_DAYS, a job tagged after it, or a newer coordinator flag; absent in older data
  // j161 final review I2: hours ready work waited (sessions_base.py PASSED_OVER_HOURS); present only past it
  passedOver?: number
  // j404: the session that opened it (`sessions.py open`), its conversation id; null: none. opened: 'opening' |
  // 'running' | 'did not start' (sessions_nesting.py); null: never opened. A child lists under a listed parent.
  // Absent in older data.
  parent?: string | null
  opened?: string | null
  terminalTab?: boolean // j404: route D started it (sessions_nesting tab_data): reopens as its launch terminal; absent: not
}

// A session not running that holds requests, queued work or a status line (board truth §8): its tasks stay on the
// board while it is closed. The fields after `space` are absent in older data.
export type BoardGone = {
  notesUnread?: number
  toTriage?: number
  name: string | null
  id: string
  open: number
  queued?: number
  doing: string | null
  space?: string | null
  next?: string[]
  nextJobs?: number[]
  currentJob?: number | null
  requests?: BoardRequest[]
  queuedJobs?: BoardQueued[]
  transcriptGone?: boolean  // its role file stays, its transcript is gone: `sessions.py recover-prompt` (GitHub #43)
  // j161: ready > 0 and transcript there: open it (Needs you, Reopen). work/ready as BoardSession. Absent in older data.
  openMe?: boolean
  work?: number
  ready?: number
  coordinator?: boolean // j161: the closed session is the coordinator: never in Needs you; absent: not
  top?: string // j161: its first ready job ("j12") and that job's title, when ready > 0; absent: none
  topTitle?: string
  triage?: boolean // as BoardSession
  passedOver?: number // as BoardSession
  reopenFailed?: boolean // j161 Part 2: the mod's 2nd reopen today did not start: `opened NAME, it did not start`
  reopenWhy?: string // j427: the extension's reason the claimed reopen did not start (today's, one line): `...: WHY`
  parent?: string | null // j404: as BoardSession; opened 'did not start': an opened row with no record, top level
  opened?: string | null
  terminalTab?: boolean // as BoardSession
}

// j161: one bar per registered closed session (dormant, then old), work 0 too: the graph draws them dimmed.
export type BoardClosedBar = {
  notesUnread?: number
  toTriage?: number
  id: string
  name: string | null
  space: string | null
  work: number
  ready: number
  openMe: boolean
  coordinator?: boolean // the closed coordinator's bar; absent: not
  top?: string // as BoardGone
  topTitle?: string
  triage?: boolean
  reopenFailed?: boolean // as BoardGone
  reopenWhy?: string // as BoardGone, only beside reopenFailed
  transcriptGone?: boolean // as BoardGone: lost, drawn apart (j167)
  terminalTab?: boolean // as BoardSession
}

export type BoardJobHistory = { stage: string; at: string; by: string; note: string }

// One job (sessions stage 3): stamps UTC; `closedToday` and the owner's name are sessions.py's (the page displays).
// `waiting`: 'you', a session's name, or null; set on an open current job only. A job closed before today: no text.
export type BoardJob = {
  id: number
  handle: string
  title: string
  text: string
  owner: { id: string; name: string }
  stage: string
  stageAt: string
  createdAt: string
  plan: { file: string; task: number | null; done: number; total: number | null } | null
  origin: string
  // j58: when the coordinator cleared outside work (origin 'external'); null for any other job. Absent in older data.
  clearedAt?: string | null
  from: string | null
  current: boolean
  setAside: string | null
  closedAt: string | null
  closedHow: string | null
  closedToday: boolean
  waiting: string | null
  // Its project (projects spec), the jobs it comes after, and held: open, after an open one (go refuses it, P1).
  // Absent in older data.
  project?: BoardJobProject | null
  after?: BoardJobAfter[]
  held?: boolean
  // What its session's calls showed while it was current (OpenRig pick 3); a kind never seen is absent, {}: none yet.
  // Absent in older data.
  facts?: BoardJobFacts
  // j161 4c: when it reached review or gates and stayed (sessions.py's rule); null otherwise or closed. Absent in
  // older data.
  finishedAt?: string | null
  history: BoardJobHistory[]
}

// One uncleared outside job on the board (j58): its id, the outside name that filed it, the session it is for.
export type BoardOutside = { id: number; name: string; session: string; title: string }

export type BoardJobFacts = {
  committed?: { count: number; last: string }
  pushed?: { ref: string }
  tested?: { result: string; counts: string }
}

export type BoardJobProject = { handle: string; name: string; phase: string | null; closedHow: string | null }

export type BoardJobAfter = { handle: string; open: boolean; owner: string }

export type ProjectState = 'dropped' | 'done' | 'no tasks yet' | 'no date' | 'late' | 'at risk' | 'on track'

// A project (projects spec): a delivery date and why, its tasks counted unweighted. State and numbers are
// sessions.py's; the page displays. `elapsed`: whole percent of start-to-due gone; `percent` null: no tasks yet.
export type BoardProject = {
  id: number
  handle: string
  name: string
  lead: { id: string; name: string } | null
  start: string
  due: string | null
  dueWhy: string
  state: ProjectState
  percent: number | null
  done: number
  counted: number
  elapsed: number | null
  daysLeft: number | null
  phases: BoardProjectPhase[]
  closedAt: string | null
  closedHow: string | null
  docs?: string | null // its documents folder (schema 6); absent in boards from before it
  rank: number | null // its place on the roadmap, lowest first; null: unranked
  history: BoardProjectChange[]
}

export type BoardProjectPhase = { phase: string | null; done: number; counted: number }

export type BoardProjectChange = { at: string; by: string; change: string }

// Sinter work raised from anywhere (sessions.py raised): `where` a file's name or `#24`; `at` a stamp, '' when unknown.
export type BoardRaised = { where: string; title: string; at: string }

// One thing that waits on the user (`sessions.py board --json` `needs.items[]`): `kind` ask, stuck, prompt, open, offer
// or reports, drawn from the row that `session`, `ask` or `offer` names; `own`: the fields of a chat
// with no row to draw from (closed; or `outside`: an Antigravity or Pi chat, `why` its own words, already marked
// `(outside, unverified)`; `at` '' when unknown). `now` is only here: an ask's own mark leaves out an open dialog.
export type BoardNeedOwn = { name: string; id: string; why: string; run: string; at: string; later: boolean; gone: boolean; outside?: boolean }
export type BoardNeed = {
  kind: string; atPc: boolean; session?: string; ask?: number; offer?: string; also?: string[]
  now?: boolean; unverified?: boolean; text?: string; own?: BoardNeedOwn
}
// `items` in drawing order; `count` = `questions` + `atPc` = the items' number: every surface prints it.
export type BoardNeeds = { count: number; questions: number; atPc: number; items: BoardNeed[] }
// What waits on whoever coordinates, never on the user: raised Sinter work and undelivered messages between chats.
export type BoardReports = { raised: number; undelivered: number; oldest?: { title: string; at: string } }

// A session offered without a button card (sessions.py offer), waiting for the user's Start in VS Code; `at` a stamp.
export type BoardOffer = { uuid: string; name: string; why: string; at: string }

// j377 G10: an answer the coordinator relayed to a session's ask, kept until the user has seen it (sessions.py
// board --json `relayedAnswers`). `words` raw, set by another session; `recorder` the relaying session's name, null
// when unknown; `at` the relay stamp.
export type BoardRelayed = { session: string; sessionId: string; ask: number; question: string; words: string; recorder: string | null; at: string }

// What the coordinator decided for the user on a session's ask, kept as long as a relayed answer (board --json
// `decidedAnswers`). All text raw, from sessions; `option` the line it picked, `at` when.
export type BoardDecided = { session: string; sessionId: string; ask: number; question: string; option: string; reason: string; state: 'read' | 'not read' | 'not used'; at: string }

// Work nobody picked up past its age (sessions.py, j42 T3): a grant unstarted, a handover unmoved, a wait unanswered.
// `since` its last move; `overdue` past twice its age: the coordinator's to take back or drop, never a Needs you item
// (j649). `needsYou` always false now, kept for older pages. The same item each refresh until it moves.
// `answered`: a wait whose hand-back came, owing `wait --done`; never overdue. A handover a session waits on
// is one item, its `what` naming the waiter.
export type BoardStuck = {
  kind: 'cleared' | 'handover' | 'wait'
  session: string
  name: string
  jobs: number[]
  what: string
  since: string
  hours: number
  needsYou: boolean
  overdue: boolean
  answered: boolean
}

// A role's seat and members as codes (sessions_role_lines, `role show --json`): no command text, path or id of a
// conversation. `continue`: how a member takes the role up; null for a left member, an id a pasted line cannot carry,
// or a Pi member holding no seat (it joins by its extension's /sinter-join, no pasted line).
// `tag`: 'pi' for every Pi member row (holder or not); piSessions[] `role` names only the seat a Pi chat holds.
export type RoleHolder = { member: string | null; harness: string | null; harnessLabel: string | null; label: string; legacy: boolean }
export type RoleMember = {
  member: string; harness: string; label: string; joinedAt: string; leftAt: string | null; tag: 'pi' | null
  chat: { harness: string; label: string; mode: 'running' | 'resume' | 'recover' | 'picker' | 'none' | 'unknown' }
  continue: 'holds' | 'claim' | 'owner-takeover' | 'setup' | 'none' | null
  // Absent in older data, as RoleLine's below. `chatName`: the chat's name now (`label` is the one it joined with);
  // null: none to show. `standby`: the role's work moves with its seat, which another chat, or nobody, holds.
  chatName?: string | null
  standby?: boolean
  ownJobs?: number // open jobs a standby chat keeps for itself; else 0
}
export type RoleLine = {
  role: string; revision: number; since: string | null; reservedFor: string | null
  state: 'held' | 'holder-gone' | 'vacant' | 'reserved'
  fenceOff: boolean  // j728 W2: the owner switched this role's fence off
  holder: RoleHolder | null
  openJobs?: number | null // the role's open jobs; null: it has no list for work, or is a role with powers
  sharedWith?: string[] // the holder's other roles: one list, so the same jobs count under each
  shownAs?: string | null // 'nobody holds it', 'waiting for X'; null: held, or a role with powers
  members: RoleMember[]
}

// `line`: the board's `held:` line (relayed by, or typed in, `by`).
export type BoardHalt = { state: 'stop' | 'pause' | 'wrap-up'; since: string; by: string; relayed: boolean; line: string }

export type Board = {
  roles?: RoleLine[] // every role's seat and members; absent when they cannot be read, and in older data
  rolesVersion?: number
  refused?: { sender: string; target: string; title: string; at: string; resent: boolean }[]
  generatedAt: string
  project: string
  projectName: string
  caller: { name: string | null; id: string | null; isCoordinator: boolean }
  coordinator: BoardCoordinator | null
  day: BoardDay | null
  sessions: BoardSession[]
  pids?: number[] // this project's running processes: the beat counts only their `<pid>.json`; absent in older data
  antigravity?: AgBoardRow[] // Antigravity chats, shown only; absent: none (older data, or none bound)
  piSessions?: PiBoardRow[] // Pi sessions, shown only; absent in older data
  codexSessions?: CodexBoardRow[] // Codex role members, shown only; absent in older data
  codexPlaces?: CodexPlace[] // j774: Codex chats holding a place by an open task; absent in older data
  // Claude tabs never typed into (§6): not in `sessions`. Absent in older data.
  emptyTabs?: { id: string; shortId: string; openedAt: string | null }[]
  notRunning: BoardGone[]
  closedBars?: BoardClosedBar[] // j161: every closed session's bar; absent in older data
  spaces?: BoardSpace[]
  // The local date and when it ends (the next local midnight, UTC), as sessions.py reckons them.
  today?: { date: string; endsAt: string }
  // The project's mode (sessions.py settings, j68): the mod rolls the day only in `autonomous`. Absent in older data.
  projectMode?: { mode: string; dayStart: string; label: string }
  // The daily usage budget's ledger (sessions.py `budget`), with defaults before any reading; null with no coordinator.
  budget?: BoardBudget | null
  usage?: { at: string; fiveHour: Usage | null; sevenDay: Usage | null } | null // newest any session saved (sessions.py usage)
  // The accounts the board tracks, then those it asks about (j276 D8); [] with none, absent in older data.
  accounts?: BoardAccount[]
  otherTools?: BoardOtherTool[] // j707: Codex and Antigravity beside the accounts, indication only; absent in older data
  level?: BoardLevel | null // this Claude folder's usage level; null: could not be read; absent in older data
  fableGuard?: BoardFableGuard | null // j116 D8: the attended Fable verdict; null with no registry, absent in older data
  sinter_update?: BoardSinterUpdate | null // Sinter update waiting for the installed clone; null: none; absent in older data
  // j497: the machine's chats working against its warning total (sessions_machine.py); over: past it. Text only.
  // null: no line (this project only, or the warning off); absent in older data.
  machine?: { line: string; over: boolean } | null
  gates?: string[] // the project's gate patterns (sessions.py gates): a command matching one moves its
  // session's job to gates
  jobs?: BoardJob[] // open, closed today, the newest 50 closed (sessions.py board --json)
  projects?: BoardProject[] // open, closed today, closed with an open task linked; by due date
  raised?: BoardRaised[] // only on Sinter's own board; absent in older data
  stuck?: BoardStuck[] // absent in older data
  // The context size a session compacts at: the top-level `autoCompactWindow` in the user's settings; null when unset.
  contextCap?: number | null
  // How long after its last request a session's cache stays warm (sessions.py WARM_MINUTES): the graph's cold line (j406).
  warmMinutes?: number
  // Where the text board cuts a line (sessions.py BOARD_LINE_MAX); the page cuts its open-me text there. Absent: no cut.
  lineMax?: number
  // j161 4c: idle this long (sessions.py CLOSE_IDLE_MINUTES) before an open job that looks finished is named; and how
  // many look so now (`sessions.py jobs --stale` lists them). Absent in older data.
  closeIdleMinutes?: number
  staleJobs?: number
  // j169 final review I1: seen this recently = in use (sessions.py USER_QUIET_MINUTES); the mod's close asks for a
  // run come again this long after the last. Absent in older data: never again for that run.
  userQuietMinutes?: number
  // j219 M10: orphans merges left (`sessions.py merge --check` names them); absent when none.
  mergeOrphans?: number
  // The project's remote switch (sessions.py remote, j631): questions go to the board, not a dialog, while the
  // coordinator runs. Absent in older data.
  remote?: boolean
  // j765 D4: the user's stop, pause or wrap-up (sessions.py halt): every automatic send holds while it stands. null: none
  // stands; absent in older data.
  halt?: BoardHalt | null
  // The user's open asks, a closed session's too, duplicates once, later ones in; newToday on the local day. Absent in
  // older data. nudge: the text board's line after its Needs you count, null below its threshold; absent in older data.
  askSummary?: { open: number; newToday: number; oldest: { name: string; id: number; at: string } | null
    nudge?: string | null }
  needs?: BoardNeeds // absent in older data
  reports?: BoardReports // absent when nobody coordinates, and in older data
  offers?: BoardOffer[] // absent when none, and in older data
  relayedAnswers?: BoardRelayed[] // j377 G10: oldest first; absent when none, and in older data
  decidedAnswers?: BoardDecided[] // oldest first; absent when none, and in older data
  decidedMost?: number // the most of them to draw, the newest; with decidedAnswers, absent in older data: all
  // Every decision logged for the user since the coordinator's last digest (`sessions.py digest`); absent when none, and
  // in older data.
  decidedSince?: { since: string; count: number; taste: number }
  // When remote last went on over a prompt the user had typed; absent once a text board showed it, and in older data.
  awayAgain?: string
  // j58: outside work (filed by a harness outside Claude Code) waiting for the coordinator's clear, oldest first, the
  // first few (sessions.py BOARD_SHOWN), then how many more; only on the coordinator's and the user's board, else
  // [] and 0. `title` cleaned, unescaped: outside text, unverified. Absent in older data.
  outside?: BoardOutside[]
  outsideMore?: number
  // The token view (sessions.py tokens, j743): read from the store, never a scan; null before the first scan or on
  // any read error. Absent in older data.
  tokens?: TokensSummary | null
  // The caller's project's test status (testing.py status.json, j752 D7): null with no record or an unreadable one.
  // Absent in older data.
  tests?: TestsStatus | null
  // When `sessions.py roadmap` last wrote its page (its data file's mtime, UTC stamp); null with no page yet. Absent in
  // older data.
  roadmapAt?: string | null
  // Pi worker runs (sessions.py pi, j240 D7): null without models.json or on any read error. Absent in older data.
  pi?: PiSummary | null
  // j161 Part 2 (reopen on grant): sessions.py REOPEN_WAIT_MINUTES; the fresh reopen.json ask holding a place (its
  // session not running yet); pending plan items whose session is not running, in plan order. Absent in older data.
  reopenWaitMinutes?: number
  reopening?: { id: string; at: string } | null
  planNotRunning?: { item: string; id: string }[]
  // j483: same order, with held items included when present. 'user' reopens a question only, never a grant.
  reopenPlan?: { item: string; id: string; hold?: 'held' | 'parked' | 'user' }[]
}

// sessions_pi_board.pi_summary: live runs, runs ended today, this month's spend per provider (usd = workers + Pi sessions, budget null = none set, level none|ok|warn|wind-down|spent).
export type PiSummary = {
  running: { run: string; model: string | null; job: string | null }[]
  doneToday: number
  failedToday: number
  spend: { provider: string; usd: number; budget: number | null; workersUsd: number; sessionsUsd: number; level: string }[]
  plan?: PiPlanRow[]
  diagnostic?: { warning: string; budgets: string[] }
}

export type PiPlanRow = {
  provider: string
  tokens5h: number
  tokens7d: number
  cacheRead5h: number
  cacheRead7d: number
  workerRuns7d: number
  out: { since: string; until: string | null } | null
}

// testing.py's status.json for one project, camelCase. Minutes = seconds / 60 to 0.1; `overBudget` holds 'full' for
// the full tier; `fellBackTop` up to 3 paths.
export type TestsStatus = {
  root: string; updated: string; budgetMinutes: number | null
  lastFull: { at: string; minutes: number; passed: boolean } | null
  checked: string | null
  flags: { overBudget: string[]; slower: string[]; fellBack: number; fellBackTop: string[]; checkDue: boolean }
}

// The token view's summary (sessions_tokens.summary). Every list sorted largest first; shares are fractions (0-1),
// tokens whole numbers. Weeks newest first, the first the current week (`soFar`).
export type TokensSummary = {
  generatedAt: string
  lastUpdate: string | null // the last scan, UTC stamp
  scope: string // a project's name, or 'all'
  weeks: TokensWeek[]
  // Input by content; sums to the week's input. Negative ones (thinking dropped, model change, unexplained) sort last.
  categories: { thisWeek: TokensCategory[]; lastWeek: TokensCategory[] }
  cache: TokensCacheRow[] // this week: read, uncached, new, rewrite cold / after thinking drop / other
  who: TokensWho[] // this week, top 10 by input
  skipped: TokensSkipped[] // entry kinds not counted, lines
  unexplainedShare: number | null // of all stored input
  // Transcripts whose rows an older definition version made: their files gone, never read again. Absent in older data.
  olderDefinition?: number
  testLongMinutes?: number // a test run longer than this counts in a week's testRunsLong. Absent in older data.
}

export type TokensWeek = {
  label: string // ISO week: 2026-W44
  soFar: boolean
  ratio: number | null // input / output; null with no output
  input: number
  output: number
  calls: number
  inputPerCallMedian: number | null // from the input histogram: within 6%
  inputPerCallP90: number | null
  rewriteCold: number
  rewriteOther: number
  rewriteAfterDrop: number
  compactions: number
  compactionPre: number // their preTokens: an estimate, outside input and the ratio
  // Shell test runs (j752 D8): wall hours from tool_use to result (lock waits and permission prompts included), runs
  // timed, those over testLongMinutes, those started in the background (untimed). Absent in older data.
  testHours?: number
  testRuns?: number
  testRunsLong?: number
  testBackground?: number
  agentStartMedian: number | null // agents' first-call input
  agentInputMedian: number | null // agents' total input
  instructionsShare: number | null
  models: TokensModelShare[] // share of the week's input
  efforts: TokensEffortShare[]
  markers: string[] // changes that week (token-changes.json) and ids first seen
}

export type TokensModelShare = { id: string; share: number }
export type TokensEffortShare = { level: string; share: number }
export type TokensCategory = { name: string; tokens: number }
export type TokensCacheRow = { key: string; tokens: number }
export type TokensWho = { project: string; kind: string; model: string; effort: string; input: number; output: number }
export type TokensSkipped = { kind: string; count: number }

// `budget`: today's share of the week, null when off; `usedToday`: `used` when its date is today, else 0.
export type BoardCoordinator = {
  notesUnread?: number
  name: string
  id: string
  running: boolean
  state: string | null
  stuck: string
  stuckKind?: StuckKind
  stuckAnswered?: boolean // j145: as BoardStatus's: an answered ask is its stuck line's question
  fableMark?: string | null // j108 D3: as BoardSession's
  open: BoardRequest[]
  waitsOn: BoardWait | null
  asks?: BoardAsk[]
  // Its bar in the graph (j381), as a session's; absent in older data, none of it while not running.
  isBusy?: boolean
  cold?: boolean
  warmUntil?: string | null
  context?: number | null
  idleMinutes?: number | null
  agents?: number
  background?: BackgroundLine[]
  backgroundRunning?: number
  // A holder outside Claude alone: its tool; `id` is then a role member's, `running` false once its chat has left.
  harness?: string
  lastSeen?: string | null
}

export type BoardDay = {
  open: boolean
  mode: 'auto' | 'normal'
  since: string
  closed: string | null
  atOnce: number
  total: number | null
  working: number
  started: number
  running?: number // working sessions on a start of today's (j92): done = started - running
  pausedUntil?: string | null // set only while paused (`day pause`)
  pauseReason?: string | null
  pace?: boolean // j440, j497: the places at once follow the forward pace across accounts
  atOnceNow?: number // the places at once now: atOnce moved by the pace, else atOnce
  paceNote?: string | null // why the pace moved it ("2 - 1: pace 63% of even until the resets")
  // j161 Part 2: advance's room (the week's share unspent, under the day's total) and the share spent (null: not).
  // Absent in older data.
  room?: boolean
  shareSpent?: number | null
}

// `sessions.py here --json` (j116): the session's line and its part of the board, for the pane beside its chat.
// `session` is its row (null for the coordinator, which `coordinator` describes); `jobs`, its open ones and those
// closed today, each with its history.
export type Here = {
  at: string
  line: string
  name: string | null
  isCoordinator: boolean
  session: BoardSession | null
  coordinator: BoardCoordinator | null
  jobs: BoardJob[]
  day: BoardDay | null
  remote?: boolean // the board's `remote`
  pids?: number[] // the board's `pids`: the pane's timed read counts only their `<pid>.json`
  level?: BoardLevel | null // the board's `level`
}

export type BoardBudget = {
  weekDays: number
  date: string | null
  used: number
  last: number | null
  resetsAt: string | null
  at: string | null
  budget: number | null
  usedToday: number
  left?: string // the reset of the meter an account switch left today (j202); the mod never reads it
}

// One Claude account by its weekly reset (`anchor`: seconds into the week, `key`: that as `thu-1000` in UTC). `tracked`
// ones carry name, plan and size; a `seen` one is offered (`prompt`, `promptSince`: when it was switched in). `sevenDay`
// and `fiveHour` are its newest reading, taken at `at`; `inUse` is the registry's newest account (D7); `advice` is a
// tracked account's place in the spend order (D5 of the j497 spec): `switch` to it now, or `next` after the target.
export type AccountAdvice = { kind: 'switch' | 'next'; text: string }

export type BoardAccount = {
  key: string
  anchor: number
  state: 'tracked' | 'seen'
  name: string | null
  plan: string | null
  size: number | null
  sevenDay: Usage | null
  fiveHour: Usage | null
  fable?: Usage | null // j74: the Fable weekly window (`sessions.py usage --fable`); absent from an older board
  at: string
  active: boolean
  inUse: boolean
  advice: AccountAdvice | null
  prompt: boolean
  promptSince: string | null
  level?: string | null // the usage level in force for it; null: none, or several Claude folders; absent in older data
}

// The usage level the install recorded (sessions_level.py). `number`: 1 to 4, its place in `names`; both null with none
// recorded. `suggested`: the level of the largest tracked plan. `hint`: one line while that differs and is not kept
// (request `levelKeep`). `scope`: which projects the level covers, a full sentence.
export type BoardLevel = {
  name: string | null
  number: number | null
  names: string[]
  suggested: string | null
  hint: string | null
  scope: string
}

// j707: a Codex account (`key` codex- + its weekly reset as thu-1000) or a tool entered by hand. `state`: `read`;
// `reset` (every reset passed, no reading since: percentUsed null); `none` (by hand, no reading). `near`: a window at
// sessions_base.py OTHER_TOOL_NEAR_PERCENT, its reset ahead. Never read by holds, pace or switch advice.
export type BoardOtherTool = {
  tool: 'codex' | 'antigravity'
  key: string
  name: string | null
  plan: string | null
  windows: { label: string; percentUsed: number | null; resetsAt: string | null }[]
  at: string | null
  state: 'read' | 'reset' | 'none'
  near: boolean
  level?: string | null // Codex only: the level in its own Sinter record; null: none there; absent in older data
}

// One side-bar request as `sessions.py requests` answered it, with when the mod ran it.
export type RequestResult = { id: string; ok: boolean; said: string; at: string }

export type Usage = { percentUsed: number; resetsAt: string | null }

// The update check's cache as the board reads it (sessions_sinter_update.py): forward or replaced, clone unmoved.
export type BoardSinterUpdate = {
  class: 'forward' | 'replaced'
  incoming: number | null // commits waiting; null for a replaced history
  line: string // the text board's top line, word for word
  target: string // the check's target commit: the extension's toast shows once per one
  title: string // VS Code's confirm, plain (no command)
  detail: string // the confirm's detail: where it reinstalls, reload, undo
}

// j116 D2: `sessions.py fable --json`'s verdict on the Fable meter (percent of the in-plan Fable allowance) against the
// share (SINTER_FABLE_SHARE). Steps and spawns read it per session (hooks/fable.ts); the board carries the attended one.
export type FableCause = 'share' | 'unknown' | 'zero' | 'headless' // j108 owner change: every cause hard
export type BoardFableGuard = {
  verdict: 'fable' | 'opus'
  state: 'under' | 'over' | 'unknown'
  percentUsed: number | null
  share: number
  shareSource: 'setting' | 'default' | 'unreadable'
  readAt: string | null
  resetsAt: string | null
  unattended: boolean
  cause?: FableCause | null // j108 D2: why the verdict is opus; null when fable; absent from an older sessions.py
  key?: boolean // j108 D2: the caller is a key session; absent on the board's guard (no caller), older sessions.py
  mainLoop?: 'fable' | 'opus' // j108 D2: the caller's main loop; absent as `key`
  keyMainLoop?: boolean // whether a key session's main loop may go on Fable; absent as `key`
  aheadOfPace?: boolean // j108 D3: the board's guard only: Fable meter at or over the even pace; an indication, no verdict reads it
  reason: string
}

// What the page shows besides the board: the mod's own state.
export type ModState = {
  writtenAt: string
  nextTickAt: string
  lastWake: { at: string; reasons: string[] } | null
  holdUntil: string | null
  log: string[]
  notices: Notice[] // the last notifications, numbered: the side bar raises new ones where system ones cannot reach
  requests?: RequestResult[] // the last side-bar requests applied or refused
}

// One notification the mod raised; `id` counts up across reloads.
export type Notice = { id: number; at: string; title: string; text: string }

// `readAt`: the coordinator's last turn. The engine's figures come from the last API response, so they are as old as
// that; null before a turn since the mod loaded.
export type DashboardData = {
  board: Board | null
  error: string | null
  usage: { fiveHour: Usage | null; sevenDay: Usage | null; readAt: string | null }
  mod: ModState
}

// `board --json`'s output, or why it cannot be used: a refusal comes back as `{ error }` with a non-zero exit.
export const readBoard = (exitCode: number, stdout: string): { board: Board } | { error: string } => {
  let parsed: unknown
  try {
    parsed = JSON.parse(stdout)
  } catch {
    return { error: `board --json printed no JSON (exit ${exitCode}): ${stdout.trim().slice(0, 200)}` }
  }
  if (typeof parsed === 'object' && parsed !== null && 'error' in parsed) return { error: String(parsed.error) }
  if (exitCode !== 0) return { error: `board --json exited ${exitCode}` }
  if (typeof parsed !== 'object' || parsed === null || !Array.isArray((parsed as Board).sessions))
    return { error: 'board --json printed something that is not a board' }
  return { board: parsed as Board }
}

// The data file a `file://` page can load with a script tag (a page there cannot fetch). `</` is escaped so no
// text in the board can close the script early.
export const dataScript = (data: DashboardData): string =>
  `window.__BOARD__ = ${JSON.stringify(data).replace(/<\//g, '<\\/')};\n`
