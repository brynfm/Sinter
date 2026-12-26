// Board page part: constants, the page's state, DOM and time helpers, what each session is.
// Parts share one scope: the build joins them, in tsconfig.json `files` order, into app.js (one classic script).

const MIN = 60_000
const POLL_MS = 10_000
const STALE_MS = 5 * MIN
const STALE_SLACK_MS = 30_000
const LONG_IDLE_MIN = 6 * 60
const GRAPH_SPAN_MIN = 3 * 24 * 60 // the graph's floor: three days idle
const GRAPH_TOP = 94 // an idle column's tallest, in percent: under a busy one's 100
const GRAPH_FLOOR = 25 // its shortest (the user 2026-10-20: at least a quarter), room enough to show its fill
const GRAPH_COLD = 60 // the cold line (j406): where the j382 log scale had a column an hour idle, so older ones stay put
const AGENT_BOXES_MOST = 10 // boxes under a bar (the user, 2026-10-22: 9 or 10 agents at once); more: the readout's number
const WARM_FALLBACK_MIN = 60 // the cache's own hour, for a board from before `warmMinutes`

// The ids index.html holds; the few an older index.html lacks are checked where they are used.
const byId = (id: string): HTMLElement => document.getElementById(id) as HTMLElement
const vscode = typeof acquireVsCodeApi === 'function' ? acquireVsCodeApi() : null
// A Reopen button's title (Not running fold, Needs you): route D's session (board `terminalTab`) reopens as its launch
// terminal, any other in a Claude tab (final review M4).
const reopenTitle = (terminal: boolean | undefined): string => terminal === true
  ? 'Open its terminal tab again (sessions.py launch), if it runs nowhere'
  : 'Open it in a Claude tab, if it runs nowhere'
// Motion follows the page's own switch, not the system's reduce-motion: the user asked for a moving board, and their
// Windows animation effects are off (2026-10-13), which browsers report as reduce-motion.
const STILL_KEY = 'claudeBoard.still'
const ROADMAP_MISSING = 'No roadmap page yet: run sessions.py roadmap'
let still = false

let data: BoardData | null = null // the last good DashboardData
let receivedAt = 0
let rendered = false
let pointed: string | null = null // the session id under the pointer or focus, in the graph

// ---- Helpers ---------------------------------------------------------------------------------------------------

// A DOM element from a tag with classes (`div.row.busy`), attributes, and children (strings become text, never
// markup: every string on this page comes from a session).
const h = (spec: string, attrs?: Attrs | null, ...children: Child[]): HTMLElement => {
  const [tag, ...classes] = spec.split('.')
  const node = document.createElement(tag || 'div')
  if (classes.length) node.className = classes.join(' ')
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue
    if (key === 'style' && typeof value === 'object') // a custom property (`--v`) takes setProperty: plain assignment sets nothing
      for (const [name, v] of Object.entries(value)) name.startsWith('--') ? node.style.setProperty(name, v) : Object.assign(node.style, { [name]: v })
    else if (key.startsWith('on')) node.addEventListener(key.slice(2), value as EventListener) // this page's own handlers
    else node.setAttribute(key, value === true ? '' : String(value))
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue
    node.append(child instanceof Node ? child : document.createTextNode(String(child)))
  }
  return node
}

const fill = (node: HTMLElement, ...children: Child[]): void => {
  node.replaceChildren()
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue
    node.append(child instanceof Node ? child : document.createTextNode(String(child)))
  }
}

const ms = (iso: string | null | undefined): number => (iso ? Date.parse(iso) : NaN)
const pad = (n: number): string => String(n).padStart(2, '0')
const clockOf = (t: number): string => {
  const d = new Date(t)
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`
}
const secondsClockOf = (t: number): string => `${clockOf(t)}:${pad(new Date(t).getSeconds())}`

// A span of minutes, said the short way: 12 min, 3 h 20 min, 28 h, 2 d 4 h.
const span = (minutes: number): string => {
  const m = Math.max(0, Math.round(minutes))
  if (m < 1) return 'under 1 min'
  if (m < 60) return `${m} min`
  if (m < 10 * 60) return m % 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m / 60} h`
  if (m < 48 * 60) return `${Math.round(m / 60)} h`
  const hours = Math.floor((m % 1440) / 60)
  return hours ? `${Math.floor(m / 1440)} d ${hours} h` : `${Math.floor(m / 1440)} d`
}

const seconds = (t: number): string => {
  const s = Math.max(0, Math.round(t / 1000))
  if (s < 60) return `${s} s`
  return s % 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s / 60} min`
}

// Minutes the board counted, plus the time since it was read.
const since = (minutes: number | null | undefined, board: Board): number | null => {
  if (minutes === null || minutes === undefined) return null
  const extra = Math.max(0, Date.now() - ms(board.generatedAt)) / MIN
  return minutes + (Number.isFinite(extra) ? extra : 0)
}

const nameOf = (s: { name: string | null; id: string; shortId?: string }): string => s.name || `(no name) ${s.shortId || String(s.id).slice(0, 8)}`

// ---- What each session is ----------------------------------------------------------------------------------------

// A stuck line's kind (sessions.py, board truth §3); a line from before kinds, or of a kind this page does not know
// (a newer sessions.py), is the user's: shown under Needs you rather than lost.
const stuckKind = (status: StuckHolder): '' | 'user' | 'session' | 'blocked' => (!status || !status.stuck ? ''
  : status.stuckKind === 'session' || status.stuckKind === 'blocked' ? status.stuckKind : 'user')
// The stuck line already says this wait (`wait --on` wrote it): same job, on a session. Not by name: the stuck line
// names the waited-on session as it is called now, the wait as it was called then.
const waitSaidByStuck = (status: BoardStatus | null, waitsOn: BoardWait): boolean => stuckKind(status) === 'session' && status?.stuck === waitsOn.job
// The words before a stuck line: who can unstick it.
const stuckLabel = (status: StuckHolder): string => {
  const kind = stuckKind(status)
  return kind === 'session' ? `Waiting on ${status?.stuckOn || 'another session'}: ` : kind === 'blocked' ? 'Blocked: ' : 'Stuck: '
}
// j142: a stuck line sessions.py marks stuckAnswered is an answered ask's question: it waits on its session.
const hasQuestion = (s: BoardSession): boolean =>
  (stuckKind(s.status) === 'user' && !s.status?.stuckAnswered) || s.state === 'waiting'
const asksOf = (s: { asks?: BoardAsk[] }): BoardAsk[] => (Array.isArray(s.asks) ? s.asks : []) // commands it asks you to run (`sessions.py ask`)
// j142: an ask the coordinator recorded the user's answer for waits on its session (`ask --answer`), not on the user,
// as sessions.py remote and the roadmap count it.
const openAsksOf = (s: { asks?: BoardAsk[] }): BoardAsk[] => asksOf(s).filter(a => !a.answered)
const needsYou = (s: BoardSession): boolean => hasQuestion(s) || openAsksOf(s).length > 0
const holdsClearance = (s: BoardSession): s is BoardSession & { cleared: NonNullable<BoardSession['cleared']> } => Boolean(s.cleared && s.cleared.left > 0)

// Work it holds but has not been granted: next tasks, handovers, the coordinator's queue for it, a wait on another
// session, a question for you.
const hasWork = (s: BoardSession): boolean =>
  Boolean((s.status && s.status.stuck) || (s.status && s.status.next && s.status.next.length) || (s.open && s.open.length) ||
    (s.queued && s.queued.length) || s.waitsOn || needsYou(s))

// Idle is three things (user 2026-10-14): granted and not working, work queued but not granted, and nothing to do,
// a session that may have been forgotten.
// Busy as far as the board can tell: an unchecked process (`unverified`, T2) is unknown, its own kind, never busy.
const busyNow = (s: BoardSession): boolean => Boolean(s.isBusy) && !s.unverified
const kindOf = (s: BoardSession): Kind => {
  if (s.unverified) return 'unknown'
  if (s.isBusy) return 'busy'
  if (holdsClearance(s)) return 'cleared'
  return hasWork(s) ? 'queued' : 'empty'
}

// Idle six hours or more: drawn as a short row, in whichever group it belongs to.
const asleep = (s: BoardSession, board: Board): boolean => {
  const idle = since(s.idleMinutes, board)
  return !busyNow(s) && idle !== null && idle >= LONG_IDLE_MIN
}

const GROUPS: { kind: Kind; title: string }[] = [
  { kind: 'busy', title: 'Working' },
  { kind: 'cleared', title: 'Granted, not working' },
  { kind: 'queued', title: 'Tasks queued, not granted' },
  { kind: 'empty', title: 'No tasks' },
  { kind: 'unknown', title: 'Unknown: its process could not be checked' },
]

const counts = (board: Board): Record<Kind, number> => {
  const out = { busy: 0, cleared: 0, queued: 0, empty: 0, unknown: 0 }
  for (const s of board.sessions) out[kindOf(s)]++
  return out
}

const sorted = (board: Board): BoardSession[] => {
  const rank = (s: BoardSession): number => {
    if (busyNow(s)) return 0
    if (needsYou(s)) return 1
    return { busy: 0, cleared: 2, queued: 3, empty: 4, unknown: 5 }[kindOf(s)]
  }
  // The idle time as the board gave it: the time since then is the same for every session, and a clock read per
  // session put two equally idle ones in either order.
  const idle = (s: BoardSession): number => s.idleMinutes ?? Infinity
  return [...board.sessions].sort(
    (a, b) => rank(a) - rank(b) || idle(a) - idle(b) || nameOf(a).localeCompare(nameOf(b)),
  )
}

// The graph's height: busy is full; else the age of its last request (its idle time when warmUntil is not known),
// split at GRAPH_COLD, where the cache goes cold (j406, the user 2026-10-20). Over the line: linear in the warm time
// left, GRAPH_TOP with the whole window left. Under it: log down to GRAPH_FLOOR at three days (j382: scaled, not cut
// off, so days apart still differ).
const heightFor = (busy: boolean, idleMinutes: number | null | undefined, warmUntil: string | null | undefined,
  needs: boolean, board: Board): number => {
  if (busy) return 100
  const window = board.warmMinutes || WARM_FALLBACK_MIN
  const until = ms(warmUntil)
  const age = Number.isFinite(until) ? window - (until - Date.now()) / MIN : since(idleMinutes ?? null, board)
  if (age === null) return needs ? 40 : GRAPH_FLOOR
  if (age < window) return Math.round(GRAPH_COLD + (GRAPH_TOP - GRAPH_COLD) * (1 - Math.max(0, age) / window))
  const fresh = Math.max(0, 1 - Math.log10(age / window) / Math.log10(GRAPH_SPAN_MIN / window))
  return Math.round(GRAPH_FLOOR + (GRAPH_COLD - GRAPH_FLOOR) * fresh)
}
const heightOf = (s: BoardSession, board: Board): number => heightFor(busyNow(s), s.idleMinutes, s.warmUntil, needsYou(s), board)

// A column's fill (j382, the user 2026-10-20): the context used against the size a session compacts at, in percent;
// the hollow above it is the context free. Null, a solid column, when either is unknown. Any context shows.
const fillOf = (context: number | null | undefined, cap: number | null | undefined): number | null =>
  context == null || !cap || cap <= 0 ? null : Math.min(100, Math.max(context > 0 ? 1 : 0, Math.round((context / cap) * 100)))

// What a session's column is drawn from besides its kind: height, fill, and a cold cache (a wake re-writes it all).
const columnOf = (s: BoardSession, board: Board): { height: number; fill: number | null; cold: boolean } =>
  ({ height: heightOf(s, board), fill: fillOf(s.context, board.contextCap), cold: Boolean(s.cold) })

// A coordinator whose chat runs outside Claude (`harness`): its id is a role member's, so nothing here opens it.
const isOutsideClaude = (co: BoardCoordinator | null | undefined): boolean =>
  Boolean(co && co.harness && co.harness !== 'claude')

// The coordinator outside Claude, from the page's roles: they change with the seat, the rest of the data may be older.
const outsideHolder = (board: Board | null | undefined): RoleHolder | null => {
  const line = board && Array.isArray(board.roles) ? board.roles.find(role => role.role === 'coordinator') : undefined
  const holder = line ? line.holder : null
  return holder && holder.harness && holder.harness !== 'claude' ? holder : null
}
const coordinatesFrom = (holder: RoleHolder): string => `${holder.label} coordinates from ${holder.harnessLabel || holder.harness}`
// Who brings the page up to date then; null: the coordinator's own Claude chat does.
const outsideKeeps = (board: PageBoard | null | undefined): string | null => {
  const holder = outsideHolder(board)
  if (!holder) return null
  return `${coordinatesFrom(holder)}. ` + (board && board.noMachineId
    ? 'This machine has no machine id, so nothing brings this page up to date by itself.'
    : 'An open Claude chat or a VS Code window on this project brings this page up to date.')
}
// What a press of the side bar waits for.
const pendingText = (board: PageBoard | null | undefined): string => {
  const holder = outsideHolder(board)
  if (!holder) return 'pending: waiting for the coordinator mod'
  return board && board.noMachineId ? `not applied while ${coordinatesFrom(holder)}: this machine has no machine id`
    : 'pending: applied within about 2 minutes'
}

// The coordinator's bar (j381, the user 2026-10-20): first in the graph and set apart, drawn from its own turn as a
// session's is; counted in nothing. Null while it is not running, and outside Claude, whose turn nobody reads.
const coordinatorBar = (board: Board | null | undefined): { id: string; name: string; height: number; busy: boolean; needs: boolean;
  fill: number | null; cold: boolean } | null => {
  const co = board && board.coordinator
  if (!board || !co || !co.running || isOutsideClaude(co)) return null
  const busy = Boolean(co.isBusy)
  const needs = needsOf(board).some(n => n.term === co.id)
  return { id: co.id, name: co.name || 'coordinator', height: heightFor(busy, co.idleMinutes, co.warmUntil, needs, board), busy, needs,
    fill: fillOf(co.context, board.contextCap), cold: Boolean(co.cold) }
}

// j161 (the user: every session's bar, closing tabs must not make the project look smaller): each closed session
// (closedBars: dormant, then old, work 0 too) as a short dimmed column after the running ones; open-me ones amber.
// A running id, or the running coordinator's, is never drawn twice. Older data: none.
// j167: a lost one (transcript gone, nothing to reopen) is drawn apart, never amber.
const queueInfo = (s?: { notesUnread?: number; toTriage?: number } | null): string[] => [
  ...(s?.notesUnread ? [`${s.notesUnread} unread notes`] : []),
  ...(s?.toTriage ? [`${s.toTriage} to triage`] : []),
]
const closedText = (c: BoardClosedBar): string => c.transcriptGone ? 'lost: its conversation is gone; recover or forget'
  : c.openMe ? `closed, ${c.ready} ready: open me`
  : c.ready > 0 ? `closed, ${c.ready} ready` : c.work > 0 ? `closed, ${c.work} held`
  : c.toTriage || c.notesUnread ? 'closed' : 'closed, nothing queued'
const closedColumns = (board: Board | null | undefined): ClosedColumn[] => {
  if (!board || !Array.isArray(board.closedBars)) return []
  const running = new Set(board.sessions.map(s => s.id))
  if (board.coordinator && board.coordinator.running) running.add(board.coordinator.id)
  return board.closedBars.filter(c => c && !running.has(c.id)).map(c => ({ id: c.id, name: c.name, height: GRAPH_FLOOR,
    openMe: Boolean(c.openMe) && !c.transcriptGone,
    className: `bar closed cold${c.transcriptGone ? ' lost' : c.openMe ? ' open-me needs' : ''}`,
    text: [closedText(c), ...queueInfo(c)].join(', ') }))
}

// Running agents (the user, 2026-10-22): one box per agent under its session's bar, stacked down from the graph's
// bottom line; past AGENT_BOXES_MOST the readout gives the number.
const agentBoxes = (count: number | null | undefined): number =>
  Math.max(0, Math.min(AGENT_BOXES_MOST, Math.floor(Number(count) || 0)))
const agentsText = (count: number | null | undefined): string =>
  !count || count < 1 ? '' : `${count} agent${count === 1 ? '' : 's'} running`
// j475: a background task's line under its session (board.ts BackgroundLine): running -> kind, what, how long;
// ended -> how, what, how long it ran, how long ago. A bad stamp drops its part.
const backgroundLineText = (line: BackgroundLine, now: number): { text: string; tone: string } => {
  const since = ms(line.since)
  if (line.state === 'running')
    return { text: `${line.kind}: ${line.what}${Number.isFinite(since) ? ` · ${span((now - since) / 60_000)}` : ''}`, tone: 'on' }
  const ended = ms(line.endedAt)
  const ran = Number.isFinite(since) && Number.isFinite(ended) ? ` · ran ${span((ended - since) / 60_000)}` : ''
  const ago = Number.isFinite(ended) ? ` · ${span((now - ended) / 60_000)} ago` : ''
  return { text: `${line.state}: ${line.what}${ran}${ago}`, tone: line.state === 'failed' ? 'warn' : 'dim' }
}
// One hollow box per running background task under its session's bar, after its agents' boxes (j475).
const backgroundBoxes = agentBoxes
const agentsTotal = (board: Board): number =>
  board.sessions.reduce((sum, s) => sum + (s.agents || 0), 0) + (board.coordinator && board.coordinator.running ? board.coordinator.agents || 0 : 0)

// T2: a process that could not be checked (`unverified`) is unknown: its record's busy, idle or waiting is a guess.
const stateText = (s: BoardSession, board: Board): { text: string; tone: string } => {
  if (s.unverified) return { text: 'unknown' + cacheText(s, board), tone: '' }
  if (s.state === 'waiting') return { text: 'waiting for you', tone: 'warn' }
  if (s.isBusy) return { text: 'busy', tone: 'on' }
  const idle = since(s.idleMinutes, board)
  return { text: (idle === null ? s.state || 'idle' : `idle ${span(idle)}`) + cacheText(s, board), tone: '' }
}

// j290: its cache: cold (a wake re-writes it all) or how soon it goes cold (j406), and its context size; j382: of the
// cap, if known.
const cacheText = (s: BoardSession, board: Board): string => {
  const until = ms(s.warmUntil)
  const cache = s.cold ? ' · cold' : until > Date.now() ? ` · cold in ${span((until - Date.now()) / MIN)} (${clockOf(until)})` : ''
  const cap = board.contextCap ? ` of ${Math.round(board.contextCap / 1000)}k` : ''
  return cache + (s.context != null ? ` · ${Math.round(s.context / 1000)}k${cap} context` : '')
}
