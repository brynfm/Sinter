// The session board's page. Data: `window.__BOARD__`, set by board-data.js, which the coordinator mod rewrites within
// seconds of a change and at least every two minutes (shape: coordinator/hooks/board.ts, DashboardData). Opened as a
// file, the page re-loads that script every 10 s; in the VS Code side bar the extension posts the data in instead. A load that fails, or a file caught
// half-written, keeps the last good data.

// A classic script (index.html loads it by <script>): its types come by `import()` queries, never an import statement.
type BoardData = import('../hooks/board').DashboardData
type Board = import('../hooks/board').Board
type BoardSession = import('../hooks/board').BoardSession
type BoardCoordinator = import('../hooks/board').BoardCoordinator
type BoardGone = import('../hooks/board').BoardGone
type BoardClosedBar = import('../hooks/board').BoardClosedBar
type BoardStatus = import('../hooks/board').BoardStatus
type BoardWait = import('../hooks/board').BoardWait
type BoardAsk = import('../hooks/board').BoardAsk
type BoardJob = import('../hooks/board').BoardJob
type BoardStuck = import('../hooks/board').BoardStuck
type BoardProject = import('../hooks/board').BoardProject
type BoardDay = import('../hooks/board').BoardDay
type BoardBudget = import('../hooks/board').BoardBudget
type BoardAccount = import('../hooks/board').BoardAccount
type FableGuard = import('../hooks/board').BoardFableGuard
type TokensSummary = import('../hooks/board').TokensSummary
type TestsStatus = import('../hooks/board').TestsStatus
type AccountRequest = import('../../vscode-board/messages').AccountRequest
type Usage = import('../hooks/board').Usage
type ModState = import('../hooks/board').ModState
type RequestResult = import('../hooks/board').RequestResult
type PageMessage = import('../../vscode-board/messages').PageMessage
type ExtensionMessage = import('../../vscode-board/messages').ExtensionMessage
type RequestPayload = import('../../vscode-board/messages').RequestPayload
type AskRef = Extract<PageMessage, { type: 'run' }>['ask']
// The webview's saved state: the motion switch, folded spaces, and each keptChoice field.
type PageState = { still?: boolean; folded?: string[]; [field: string]: unknown }
type VsCodeApi = { postMessage(message: PageMessage): void; getState(): PageState | undefined; setState(state: PageState): void }
// The page's handlers sit on elements: their events' targets are elements.
type UiEvent = MouseEvent & KeyboardEvent & { target: Element }
type Child = Node | string | number | null | undefined | false | Child[]
type Attrs = Record<string, string | number | boolean | null | undefined | Record<string, string> | ((event: UiEvent) => void)>
type Kind = 'busy' | 'cleared' | 'queued' | 'empty' | 'unknown'
type Item = { text: string; handle: string }
type JobRef = { handle: string; stage: string }
// A question for you, or a command a session asks you to run (`session`, `run` and `ask` set).
type Need = { id: string | null; session?: string; term: string | null; name: string; space: string | null; question: string; run?: string
  ask?: AskRef; askId?: number; age: number | null; job: JobRef | null; now?: boolean; waiting?: boolean; raised?: string
  stuck?: string; closed?: string // closed: an open-me closed session's id (j161), its Reopen's target
  later?: boolean; sameAs?: string } // j171: the ask's own marks, as sessions.py writes them
// A closed session's column (j161): dimmed after the running ones; `text` what the readout says of it.
type ClosedColumn = { id: string; name: string | null; height: number; openMe: boolean; className: string; text: string }
type CommandNeed = Need & { session: string; run: string; ask: AskRef }
// One holder's needs under one header (T2): `age` the newest, `now` any waits now; `job` the job every item names
// ('' none), `jobsDiffer` when they name different ones (each item then leads with its own).
type NeedGroup = { key: string; name: string; term: string | null; space: string | null; needs: Need[]; now: boolean
  age: number | null; job: string; jobsDiffer: boolean }
// A viewer's open or shut for a NeedGroup, with the keys of its items waiting now when chosen.
type NeedChoice = { open: boolean; now: string[] }
// Whoever may ask you something: a session or the coordinator, as Needs you reads them.
type Asker = { id: string; state: string | null; stuck: string; stuckKind?: string; stuckAnswered?: boolean; age: number | null; asks?: BoardAsk[]; waitingFor?: string | null; unverified?: boolean }
type Pace = { used: number; gone: number | null; by: number | null; over: boolean; days: number }
type Tag = { text: string; warn?: boolean }
type SpaceGroup = { name: string; purpose: string; running: BoardSession[]; gone: BoardGone[]; needs: number }
type Progress = { done: number; total: number }
type StuckHolder = { stuck: string; stuckKind?: string; stuckOn?: string | null } | null | undefined
type NextHolder = { status?: BoardStatus | null; next?: string[]; nextJobs?: number[] }
type Kept = { read: () => string | undefined; write: (value: string) => void }
// The Tokens section (j743), drawn from tokensView: a week on the sparkline, oldest first.
// `few`: under SPARK_MIN_CALLS calls, drawn as a fixed stub that sets no scale.
type SparkPoint = { label: string; height: number; tick: boolean; soFar: boolean; few: boolean; title: string }
// `tests`: hours waiting on test runs (j752 D8), null without runs this week or last, or in older data.
type TokensView = { headline: string; detail: string; compactions: string | null; spark: SparkPoint[]
  tests: { text: string; title: string } | null
  cache: { key: string; tokens: number; share: number }[]; cacheText: string; contentTitle: string
  categories: { text: string; title: string | null }[]; unexplained: string; older: string | null; skipped: string
  lastUpdate: string | null; footnote: string }

declare const module: { exports: unknown } | undefined // Node's, when a test loads this file
declare const acquireVsCodeApi: undefined | (() => VsCodeApi) // the webview's, in the VS Code side bar only
interface Window { __BOARD__?: unknown; __THEME__?: string } // set by board-data.js; theme.js, VS Code's choice (the side bar's extension)

(() => {
  'use strict'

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

  // The coordinator's bar (j381, the user 2026-10-20): first in the graph and set apart, drawn from its own turn as a
  // session's is; counted in nothing. Null while it is not running.
  const coordinatorBar = (board: Board | null | undefined): { id: string; name: string; height: number; busy: boolean; needs: boolean;
    fill: number | null; cold: boolean } | null => {
    const co = board && board.coordinator
    if (!board || !co || !co.running) return null
    const busy = Boolean(co.isBusy)
    const needs = needsOf(board).some(n => n.term === co.id)
    return { id: co.id, name: co.name || 'coordinator', height: heightFor(busy, co.idleMinutes, co.warmUntil, needs, board), busy, needs,
      fill: fillOf(co.context, board.contextCap), cold: Boolean(co.cold) }
  }

  // j161 (the user: every session's bar, closing tabs must not make the project look smaller): each closed session
  // (closedBars: dormant, then old, work 0 too) as a short dimmed column after the running ones; open-me ones amber.
  // A running id, or the running coordinator's, is never drawn twice. Older data: none.
  // j167: a lost one (transcript gone, nothing to reopen) is drawn apart, never amber.
  const closedText = (c: BoardClosedBar): string => c.transcriptGone ? 'lost: its conversation is gone; recover or forget'
    : c.openMe ? `closed, ${c.ready} ready: open me`
    : c.ready > 0 ? `closed, ${c.ready} ready` : c.work > 0 ? `closed, ${c.work} held` : 'closed, nothing queued'
  const closedColumns = (board: Board | null | undefined): ClosedColumn[] => {
    if (!board || !Array.isArray(board.closedBars)) return []
    const running = new Set(board.sessions.map(s => s.id))
    if (board.coordinator && board.coordinator.running) running.add(board.coordinator.id)
    return board.closedBars.filter(c => c && !running.has(c.id)).map(c => ({ id: c.id, name: c.name, height: GRAPH_FLOOR,
      openMe: Boolean(c.openMe) && !c.transcriptGone,
      className: `bar closed cold${c.transcriptGone ? ' lost' : c.openMe ? ' open-me needs' : ''}`, text: closedText(c) }))
  }

  // Running agents (the user, 2026-10-22): one box per agent under its session's bar, stacked down from the graph's
  // bottom line; past AGENT_BOXES_MOST the readout gives the number.
  const agentBoxes = (count: number | null | undefined): number =>
    Math.max(0, Math.min(AGENT_BOXES_MOST, Math.floor(Number(count) || 0)))
  const agentsText = (count: number | null | undefined): string =>
    !count || count < 1 ? '' : `${count} agent${count === 1 ? '' : 's'} running`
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

  // ---- Header ------------------------------------------------------------------------------------------------------

  // j23: the theme the board wears in the side bar. Another light theme gets the light plain theme, else CIDE's.
  const THEMES = [['cide', 'CIDE'], ['light', 'Light'], ['dark', 'Dark']]
  const themeForVsCode = (name: string | undefined, light: boolean): string =>
    name === 'CIDE Light' ? 'light' : name === 'CIDE Dark' ? 'dark' : light ? 'light' : 'cide'

  // j33: a browser tab's theme. VS Code's choice, unless this browser picked another while that choice stood (`saved`:
  // `<picked> <VS Code's theme then>`). No VS Code here: the pick stands.
  const browserTheme = (follow: string | undefined, saved: string | undefined): string => {
    const known = (name: string | undefined): boolean => THEMES.some(([key]) => key === name)
    const [picked, when = ''] = (saved ?? '').split(' ')
    if (known(picked) && when === (follow ?? '')) return picked
    return known(follow) ? follow as string : 'cide'
  }

  // The header's Roadmap link. `missing`: no page yet, the click says so. No board or older data: unknown, it just opens.
  const roadmapLink = (board: Pick<Board, 'roadmapAt'> | null): { missing: boolean; title: string } => {
    if (board && board.roadmapAt === null) return { missing: true, title: ROADMAP_MISSING }
    if (!board || !board.roadmapAt) return { missing: false, title: 'Open the roadmap page' }
    return { missing: false, title: `Open the roadmap page, written ${new Date(board.roadmapAt).toLocaleString()}` }
  }

  const renderHeader = (board: Board | null, needs: Need[]): void => {
    byId('project').textContent = board ? board.projectName : 'Session board'

    const roadmap = byId('roadmap')
    const roadmapState = roadmapLink(board)
    roadmap.title = roadmapState.title
    if (!roadmapState.missing) roadmap.textContent = 'Roadmap' // a page has come since a click said to run it

    const coLine = byId('coordinator')
    const co = board ? coordinatorLine(board) : null
    coLine.hidden = !co
    fill(coLine, co ? h(`span${co.warn ? '.warn' : ''}`, {}, co.text) : null)

    const dayEl = byId('day')
    const day = board ? dayLine(board.day, Date.now()) : null
    const mark = board ? modeMark(board.day) : null
    dayEl.hidden = !day
    fill(dayEl, mark ? h(`span.mode${mark.letter === 'A' ? '.auto' : ''}`, { title: mark.title }, mark.letter) : null,
      day ? h(`span${day.warn ? '.warn' : ''}`, {}, day.text) : null)

    // A warning never sits behind a closed fold (j105 D8): the wake hold and a failed read, here, not under System.
    const troubleEl = document.getElementById('trouble') // an older index.html has none
    if (troubleEl) {
      const trouble = troubleLines(data ? data.mod : null, data ? data.error : null, Date.now())
      troubleEl.hidden = trouble.length === 0
      fill(troubleEl, trouble.flatMap((line, i) => [i ? h('br') : null, h('span.warn', {}, line)]))
    }

    // In the System fold (j105 D5): the testing role's line, not the owner's.
    const testsEl = byId('tests')
    const tests = board ? testsLine(board.tests, Date.now()) : null
    testsEl.hidden = !tests
    fill(testsEl, tests)
    testsEl.title = board && board.tests ? testsTitle(board.tests) : ''

    renderGauges(board)
    renderGraph(board, needs)
  }

  const trackPercent = (fraction: number): string => `${Math.round(Math.min(1, Math.max(0, fraction)) * 100)}%`
  // `mark`: a fraction where a tick stands on the track (the week's even pace).
  const meter = (fraction: number, warn: boolean, mark: number | null = null, mini = false): HTMLElement =>
    h(`i.meter${mini ? '.mini' : ''}${warn ? '.warn' : ''}`, {}, h('i', { style: { '--v': trackPercent(fraction) } }),
      mark === null ? null : h('b', { style: { '--m': trackPercent(mark) } }))

  // Done solid, running hatched after it (dayTasks).
  const splitMeter = (done: number | null, running: number | null, warn: boolean): HTMLElement =>
    h(`i.meter.split${warn ? '.warn' : ''}`, {}, h('i', { style: { '--v': trackPercent(done ?? 0) } }),
      h('i.run', { style: { '--v': trackPercent(running ?? 0) } }))

  // ---- Controls (the side bar only: a browser page cannot reach the extension, so it shows values alone) -------------

  let pending = 0 // requests waiting for the coordinator mod, as the extension counts them
  let asked: RequestPayload = {} // what this side bar last asked for, by key, shown until none wait

  const ask = (payload: RequestPayload): void => {
    Object.assign(asked, payload)
    vscode?.postMessage({ type: 'request', ...payload })
    renderGauges(data && data.board)
  }

  // A fold toggle's text (j105 D11): plus shut, the minus sign (U+2212) open; its state is aria-expanded.
  const foldMark = (open: boolean): string => (open ? '−' : '+')
  // An outlined button posting one request; disabled past an edge (`payload` null). Nothing on the browser page.
  const control = (label: string, title: string, payload: RequestPayload | null, pressed?: boolean): HTMLElement | null =>
    vscode
      ? h('button.ctl', { type: 'button', title, disabled: payload === null, 'aria-pressed': pressed === undefined ? null : String(pressed),
          onclick: payload === null ? null : () => ask(payload) }, label)
      : null
  const step = (key: 'atOnce' | 'total', value: number | null, delta: number, started?: number): RequestPayload | null => {
    const next = stepped(key, value, delta, started)
    return next === null ? null : { [key]: next }
  }
  const controls = (...buttons: (HTMLElement | null)[]): HTMLElement | null => (vscode ? h('span.ctls', {}, buttons) : null)
  // The day's total in the side bar (j364, the user 2026-10-20): a number or unlimited, each chosen by a click; never unset.
  const totalChoices = (total: number | null, started: number): { label: string; title: string; payload: RequestPayload | null }[] =>
    total
      ? [{ label: '−', title: 'Lower the total', payload: step('total', total, -1) },
        { label: '+', title: 'Raise the total', payload: step('total', total, 1) },
        { label: 'unlimited', title: 'No total: the day may start any number of tasks', payload: { total: null } }]
      : [{ label: 'set', title: 'Set a total: what started plus five', payload: step('total', null, 0, started) }]

  const renderGauges = (board: Board | null | undefined): void => {
    const rows: HTMLElement[] = []
    const now = Date.now()
    const day = board && board.day
    if (day && day.open) {
      const { base, limit, pace, note } = placesOf(day, asked)
      const slots: HTMLElement[] = []
      const full = Math.min(day.working, limit)
      for (let i = 0; i < limit; i++) slots.push(h(`i.slot${i < full ? '.full' : ''}`))
      if (day.working > limit) {
        slots.push(h('i.slot.gap'))
        for (let i = limit; i < Math.min(day.working, limit + 8); i++) slots.push(h('i.slot.over'))
      }
      // j289: places held, not "working" (the readout's busy count). Who holds each: the graph's capped columns, and
      // this row's title (the user, 2026-10-30: never in its text).
      const holders = board.sessions.filter(s => s.place).map(s => `${nameOf(s)}: ${placeWhy(s).replace(/^holds a place: /, '')}`).join('\n')
      rows.push(h('dt', {}, 'Places'), h('dd', { title: holders || null }, h('span.slots', { 'aria-hidden': 'true' }, slots),
        `${day.working} of ${limit}${note ? ` (${note})` : ''}`,
        controls(control('−', 'Lower the limit', step('atOnce', base, -1)), control('+', 'Raise the limit', step('atOnce', base, 1)),
          control('pace', "Follow the week's pace: places scale with the pace the allowance left can keep until the resets",
            { pace: !pace }, pace))))
      const total = 'total' in asked ? asked.total ?? null : day.total
      const tasks = dayTasks({ ...day, total })
      rows.push(h('dt', {}, 'Tasks'), h('dd', {},
        total ? splitMeter(tasks.done, tasks.running, tasks.full) : null,
        tasks.text,
        controls(...totalChoices(total, day.started).map(c => control(c.label, c.title, c.payload)))))
    }
    const budget = board && board.budget
    const weekDays = weekDaysOf(board, asked)
    const usage = data && data.usage
    const accounts = (board && board.accounts) || []
    const { week: weekPace, counted, rows: accountRows } = weekView(accounts, usage && usage.sevenDay, now, weekDays)
    const advised = accounts.some(a => a.advice?.kind === 'switch') // j497 D6: the Week line carries the hint
    const five = fiveHourShown(accounts, usage && usage.fiveHour)
    const items = usageItems(five, budget, weekPace, counted, advised)
    if (items.length > 0)
      rows.push(h('dd.usage', {}, items.map(i => h(`span.use${i.warn ? '.warn' : ''}`, { title: i.title }, h('span.use-name', {}, i.label),
        meter(i.fraction, i.warn, i.mark, true), `${i.value}%`)),
      usage && (usage.fiveHour || usage.sevenDay) ? h('span.as-of', { title: usageAsOf(usage.readAt) }, Number.isFinite(ms(usage.readAt)) ? clockOf(ms(usage.readAt)) : '?') : null))
    const note = accountsNote(accounts)
    if (note) rows.push(h('dt', {}, 'Account'), h('dd.warn', {}, note))
    const system = document.getElementById('system') // an older index.html has none
    if (system && systemOpens(accountsNoteShown, note)) system.setAttribute('open', '')
    accountsNoteShown = note
    if (vscode && pending > 0) rows.push(h('dt', {}), h('dd.warn', {}, 'pending: waiting for the coordinator mod'))
    for (const r of recentResults(data && data.mod && data.mod.requests, now))
      rows.push(h('dt', {}), h(`dd${r.ok ? '.muted' : '.warn'}`, {}, r.said))
    const fableLine = gaugeFableText(accounts, board && board.fableGuard, now)
    if (fableLine) rows.push(h('dt', {}, 'Fable'), h(`dd${board && board.fableGuard && board.fableGuard.verdict === 'opus' ? '.warn' : ''}`, {}, fableLine))
    fill(byId('gauges'), rows)
    renderUsage(budget, five, weekPace, counted, advised)
    renderAccounts(accounts, accountRows, now, weekDays, (board && board.fableGuard) || null)
    renderTokens(board)
    renderWorkWeek(budget, weekDays)
    renderDayMode(board)
  }

  // The work week in force: what this side bar asked for while it waits, else the budget's; seven with no budget.
  const weekDaysOf = (board: Board | null | undefined, asked: RequestPayload): number =>
    asked.weekDays ?? (board && board.budget ? board.budget.weekDays : 7)

  // The work week (user 2026-10-14): one setting at the bottom, by the Motion switch, for the daily budget's share and
  // the Week line's even pace. Shown when the board carries a budget; the browser page shows the value alone.
  const WORK_WEEKS: [number, string, string][] = [[5, '5 d', 'Monday to Friday: a fifth of the week a day; even pace counts weekdays only'],
    [7, '7 d', 'Every day: a seventh of the week a day; even pace over all seven days'],
    [0, 'off', 'No daily budget; even pace over all seven days']]
  // The day's mode, by the work week at the bottom (j104): a pair of switches in the side bar, the word on a page.
  // Remote on (j631): " · remote" after the mode; with no day open the line is "Remote: on" alone.
  const remoteMark = (board: Board | null | undefined): string => board && board.remote ? ' · remote' : ''
  const dayModeText = (board: Board | null | undefined, mode: string | undefined): string => {
    const day = board && board.day
    if (!(day && day.open)) return board && board.remote ? 'Remote: on' : ''
    return `Day mode: ${mode === 'auto' ? 'autonomous' : 'manual'}${remoteMark(board)}`
  }
  const renderDayMode = (board: Board | null | undefined): void => {
    const el = byId('day-mode')
    if (!el) return
    const day = board && board.day
    const text = dayModeText(board, day ? asked.mode ?? day.mode : undefined)
    el.hidden = !text
    if (el.hidden) return fill(el)
    if (!day || !day.open) return fill(el, text)
    const mode = asked.mode ?? day.mode
    if (!vscode) return fill(el, text)
    fill(el, 'Day mode', controls(control('manual', 'The coordinator hands out work when you say', modeRequest(day, 'normal'), mode !== 'auto'),
      control('autonomous', "The coordinator hands out the day's work by itself, up to the total",
        modeRequest(day, 'auto'), mode === 'auto')), remoteMark(board))
  }

  // open all (side bar only): every session tab in this window shown in turn, so each loads after a reload. The
  // extension says how far it got; pressed again while it runs, nothing happens.
  const openAllText = (progress: Progress | null): string => !progress ? ''
    : progress.total === 0 ? 'no session tabs in this window'
      : progress.done < progress.total ? `opening ${progress.done + 1} of ${progress.total}` : `opened ${progress.total}`
  let openAllProgress: Progress | null = null
  const renderOpenAll = (): void => {
    const el = byId('open-all')
    if (!el || !vscode) return
    el.hidden = false
    const running = Boolean(openAllProgress && openAllProgress.done < openAllProgress.total)
    fill(el, 'Sessions', h('span.ctls', {}, h('button.ctl', { type: 'button', disabled: running,
      title: 'Show every session tab in this window in turn, so each loads (after a reload)',
      onclick: () => vscode.postMessage({ type: 'openAll' }) }, 'open all')),
    openAllProgress ? h('span.muted', {}, ` ${openAllText(openAllProgress)}`) : null)
  }

  // Usage in full, by the accounts (the user, 2026-10-30): the top keeps one line of numbers, usageItems.
  const renderUsage = (budget: BoardBudget | null | undefined, five: Usage | null | undefined, weekPace: Pace | null,
    counted: number, advised: boolean): void => {
    const el = document.getElementById('usage') // an older index.html has none
    if (!el) return
    const out: HTMLElement[] = []
    const used = today(budget)
    if (used)
      out.push(h('dt', {}, 'Today'), h(`dd${used.over ? '.warn' : ''}`, {},
        used.fraction === null ? null : meter(used.fraction, used.over), used.text))
    if (weekPace)
      out.push(h('dt', {}, 'Week'), h(`dd${weekPace.over || advised ? '.warn' : ''}`, {},
        meter(weekPace.used / 100, weekPace.over, weekPace.gone === null ? null : weekPace.gone / 100),
        paceText(weekPace) + weekSuffix(weekPace, counted, advised)))
    if (five) {
      const warn = five.percentUsed >= FIVE_HOUR_WARN
      const reset = ms(five.resetsAt)
      out.push(h('dt', {}, '5 h'), h(`dd${warn ? '.warn' : ''}`, {}, meter(five.percentUsed / 100, warn),
        percent(five.percentUsed), Number.isFinite(reset) ? `, resets ${clockOf(reset)}` : ''))
    }
    el.hidden = out.length === 0
    const title = document.getElementById('usage-title')
    if (title) title.hidden = el.hidden
    fill(el, out)
  }

  const renderWorkWeek = (budget: BoardBudget | null | undefined, weekDays: number): void => {
    const el = byId('work-week')
    if (!el) return
    el.hidden = !budget
    fill(el, budget ? ['Work week', vscode
      ? controls(...WORK_WEEKS.map(([n, label, title]) => control(label, title, { weekDays: n }, weekDays === n)))
      : `: ${weekDays === 5 ? 'Mon–Fri' : weekDays === 7 ? '7 days' : 'off'}`] : null)
  }

  // The usage figures are the freshest any session read (each session's mod writes its reading; the coordinator's own
  // is as old as its last turn).
  const usageAsOf = (readAt: string | null): string => {
    const t = ms(readAt)
    return Number.isFinite(t) ? `as of ${clockOf(t)}` : 'read before the mod loaded'
  }

  const percent = (n: number): string => `${Math.round(n * 10) / 10}%`
  const FIVE_HOUR_WARN = 90
  // The top's usage line (the user, 2026-10-30): 5 h, today, week, each a small bar and its number; what the number
  // means is its title, and Usage below. Today against its share of the week; past that the bar stays full.
  const usageItems = (five: Usage | null | undefined, budget: BoardBudget | null | undefined, week: Pace | null, counted: number,
    advised: boolean): { label: string; value: number; fraction: number; warn: boolean; mark: number | null; title: string }[] => {
    const items = []
    if (five) {
      const reset = ms(five.resetsAt)
      items.push({ label: '5h', value: Math.round(five.percentUsed), fraction: five.percentUsed / 100, warn: five.percentUsed >= FIVE_HOUR_WARN,
        mark: null, title: `5 h: ${percent(five.percentUsed)}${Number.isFinite(reset) ? `, resets ${clockOf(reset)}` : ''}` })
    }
    const used = today(budget)
    if (budget && used) {
      const share = used.fraction === null ? budget.usedToday : (budget.usedToday / (budget.budget as number)) * 100
      items.push({ label: 'Today', value: Math.round(share), fraction: used.fraction ?? budget.usedToday / 100, warn: used.over, mark: null,
        title: `Today: ${used.text}` })
    }
    if (week)
      items.push({ label: 'Week', value: Math.round(week.used), fraction: week.used / 100, warn: week.over || advised,
        mark: week.gone === null ? null : week.gone / 100, title: `Week: ${paceText(week)}${weekSuffix(week, counted, advised)}` })
    return items
  }
  const DAY_MS = 24 * 60 * MIN
  const WEEK_MS = 7 * DAY_MS

  // Monday-Friday time between two instants, by local day.
  const weekdayMs = (from: number, to: number): number => {
    let total = 0
    for (let t = from; t < to;) {
      const d = new Date(t)
      const end = Math.min(to, new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1).getTime())
      if (d.getDay() % 6 !== 0) total += end - t
      t = end
    }
    return total
  }

  // The week's use against the share of its seven-day window gone (spec S17): `by` how many points apart, `over` when
  // the use runs ahead of the time, `days` the week it is paced on. A five-day work week (user 2026-10-14) counts
  // Monday-Friday time only: any seven days hold exactly five weekdays, so even pace climbs a fifth a weekday and stands
  // still at the weekend. Seven, or the budget off: the whole window. With no reset time: the use alone.
  const pace = (sevenDay: Usage | null | undefined, now: number, weekDays = 7): Pace | null => {
    if (!sevenDay) return null
    const used = sevenDay.percentUsed
    const days = weekDays === 5 ? 5 : 7
    const reset = ms(sevenDay.resetsAt)
    if (!Number.isFinite(reset)) return { used, gone: null, by: null, over: false, days }
    const start = reset - WEEK_MS
    const spent = days === 5 ? weekdayMs(start, Math.min(now, reset)) : now - start
    const gone = Math.round(Math.min(100, Math.max(0, (spent / (days * DAY_MS)) * 100)))
    return { used, gone, by: Math.round(Math.abs(used - gone)), over: used > gone, days }
  }

  // Days of even pace (j497 D4): ahead or behind, to a tenth; under a twentieth of a day is even. Shared table: pace_cases.json `days`.
  const daysText = (days: number): string => {
    const tenths = Math.round(Math.abs(days) * 10)
    return tenths === 0 ? 'on even pace' : `${(tenths / 10).toFixed(1)} days ${days > 0 ? 'ahead of' : 'behind'} even pace`
  }

  // The week line (user 2026-10-14): what is used, and how far ahead of or behind an even pace, in days of the week.
  const paceText = (p: Pace): string =>
    `${percent(p.used)} used${p.gone === null ? '' : `; ${daysText((p.used - p.gone) * p.days / 100)}`}`

  // The week line's tail (j497 D6): which week, the accounts counted, a switch advised; none with nothing to say.
  const weekSuffix = (p: Pace, counted: number, advised: boolean): string => {
    const parts = [...(p.gone === null ? [] : [p.days === 5 ? 'Mon–Fri' : '7 days']),
      ...(counted > 0 ? [`${counted} accounts`] : []), ...(advised ? ['switch advised'] : [])]
    return parts.length > 0 ? ` (${parts.join(', ')})` : ''
  }

  // ---- Accounts (j276): each tracked account's week, and the week across them (spec D5, D8) -------------------------

  const PLAN_LABELS: Record<NonNullable<AccountRequest['plan']>, string> = { pro: 'Pro', max: 'Max', ultra: 'Ultra',
    'teams-standard': 'Teams Standard', 'teams-premium': 'Teams Premium' }
  const PLAN_KEYS = ['pro', 'max', 'ultra', 'teams-standard', 'teams-premium'] as const
  // j74: an older sessions.py's board may carry the old keys (sessions_base.py OLD_PLANS).
  const OLD_PLANS: Record<string, string> = { max5x: 'max', max20x: 'ultra' }
  const planOf = (a: BoardAccount): string | null => (a.plan ? OLD_PLANS[a.plan] ?? a.plan : null)
  // Ultra has weekly limits only (sessions_base.py FIVE_HOUR_PLANS): no five-hour figure for it.
  const hasFiveHour = (a: BoardAccount): boolean => planOf(a) !== 'ultra'
  // The top's five-hour reading, unless the account in use has no five-hour limit.
  const fiveHourShown = (accounts: BoardAccount[], five: Usage | null | undefined): Usage | null => {
    const using = accounts.find(a => a.inUse && a.state === 'tracked')
    return five && !(using && !hasFiveHour(using)) ? five : null
  }

  // The top's one line about accounts (the user, 2026-10-22: the top shows usage; accounts and plans sit below, with
  // the settings): an account the board does not track waits there.
  // The System fold opens itself when that note appears (it says "below"), once: shut by the viewer it stays shut,
  // and nothing closes it (j105).
  const systemOpens = (before: string | null, now: string | null): boolean => before === null && now !== null
  let accountsNoteShown: string | null = null
  const accountsNote = (accounts: BoardAccount[]): string | null =>
    accounts.some(a => a.prompt) ? 'New account: track it under Accounts below' : null

  // The Accounts list at the bottom: each tracked account's week and plan, then any account the board does not track
  // yet, with its choices (D3, D8). Hidden with none.
  const renderAccounts = (accounts: BoardAccount[], rows: BoardAccount[], now: number, weekDays: number,
    guard: FableGuard | null): void => {
    const el = byId('accounts')
    if (!el) return
    const tracked = accounts.filter(a => a.state === 'tracked')
    const out: HTMLElement[] = []
    const total = accountsTotalText(accounts, now, weekDays) // the user, 2026-10-22: the list opens with its total
    const pool = poolOf(accounts)
    const combined = combinedPace(accounts, now, weekDays)
    if (total && combined)
      out.push(h('dt', {}, 'Total'), h('dd', {}, meter(combined.used / 100, false, combined.gone === null ? null : combined.gone / 100), total))
    for (const account of rows) {
      const p = accountPace(account, now, weekDays)
      const advice = account.advice
      const warn = advice?.kind === 'switch' // the target: marked, warn, the reason last (j497 D6)
      const name = account.name || account.key
      out.push(h('dt', {}, warn ? `→ ${name}` : name), h(`dd${warn ? '.warn' : account.active ? '' : '.muted'}`, {},
        p ? meter(p.used / 100, warn, p.gone === null ? null : p.gone / 100) : null,
        accountRowText(account, now, weekDays, pool, guard) + (warn && advice ? `; ${advice.text}` : ''),
        advice?.kind === 'next' ? h('span.muted', {}, `; ${advice.text}`) : null,
        controls(...accountChoices(account, tracked).map(c => control(c.label, c.title, c.payload, c.pressed)))))
    }
    for (const account of accounts.filter(a => a.prompt)) {
      const reset = ms(currentWeek(account, now)?.resetsAt)
      out.push(h('dt', {}, 'Account'), h('dd.warn', {},
        `Untracked account${Number.isFinite(reset) ? ` (week resets ${dayClockOf(reset)})` : ''}`,
        controls(...accountChoices(account, tracked).map(c => control(c.label, c.title, c.payload, c.pressed)))))
    }
    el.hidden = out.length === 0
    const title = byId('accounts-title')
    if (title) title.hidden = el.hidden
    fill(el, out)
  }
  const WEEKDAY_NAMES = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
  const dayClockOf = (t: number): string => `${WEEKDAY_NAMES[new Date(t).getDay()]} ${clockOf(t)}`

  // ---- Tokens (j743): the token view's summary (sessions.py tokens), under the accounts ---------------------------
  // The user, 2026-10-29: never biased, never overstating a saving. The ratio is input per output token, never cost; a
  // marker says when something changed, never what it saved; an estimate carries ≈; unexplained and skipped show.
  const TOKENS_FOOTNOTE = "This machine's transcripts. Input includes cache reads; output includes thinking. " +
    'Not recorded: compaction requests (shown apart, estimated) and small helper requests. ' +
    'Task mix, model and effort differ week to week: markers show when things changed, not what each change saved.'
  const TOKENS_CATEGORIES = 5
  const TOKENS_SKIPPED_SHOWN = 5
  // A week under this many calls is too few to compare: it neither sets the sparkline's scale nor is scaled by it
  // (fixture W34: 20 calls at ratio 587 squeezed every real week).
  const SPARK_MIN_CALLS = 100
  const SPARK_STUB = 0.15 // a too-few week's fixed height
  const CONTENT_TITLE = 'Content this week (estimate: split by size)' // categories split a step's exact input by size
  const REMAINDER_TITLE = 'The remainder: input not tied to a recorded entry (system prompt and tool schemas)'
  // Every negative category, signed, after the top rows (final review I1): without it the positives overstate what the
  // context still carries (dropped thinking was counted in output kept).
  const LESS_TITLE = 'Input that left the context: thinking dropped, a model family reading it in fewer tokens, ' +
    'and shrinks the transcript does not explain'
  // Hours waiting on tests (j752 D8): shell test commands from start to result, as the text view says.
  const TESTS_TITLE = 'Wall time from each test command to its result: includes lock waits and permission prompts. ' +
    'Overlapping or parallel runs add their waits together.'
  const TOKEN_UNITS: [string, number][] = [['k', 1e3], ['M', 1e6], ['B', 1e9]]

  // Three figures: 950, 124 k, 44.8 M, 6.57 B.
  const tokenCount = (n: number): string => {
    if (Math.abs(n) < 999.5) return String(Math.round(n))
    for (const [unit, scale] of TOKEN_UNITS) {
      const figures = Number((n / scale).toPrecision(3))
      if (Math.abs(figures) < 1000 || unit === 'B') return `${figures} ${unit}`
    }
    return String(n)
  }
  const ratioText = (ratio: number): string => (ratio >= 10 ? String(Math.round(ratio)) : ratio.toFixed(1))
  // A share (0-1) as a percent; one under half the last digit shown reads `<0.1%` (`>-0.1%` below zero: its sign
  // kept), never a rounded 0. The text view's _share_percent does the same.
  const shareText = (share: number, digits = 1): string => {
    const value = share * 100
    const least = 10 ** -digits
    if (value !== 0 && Math.abs(value) < least / 2) return value > 0 ? `<${least}%` : `>-${least}%`
    return `${value.toFixed(digits)}%`
  }
  const olderText = (count: number): string => (count === 1
    ? '1 transcript counted under an older definition (its file is gone).'
    : `${count} transcripts counted under an older definition (their files are gone).`)

  // The section's words and shapes from the summary; null without one (before the first scan, or older data).
  const tokensView = (tokens: TokensSummary | null | undefined): TokensView | null => {
    if (!tokens || !tokens.weeks || tokens.weeks.length === 0) return null
    const week = tokens.weeks[0]
    const median = week.inputPerCallMedian
    const p90 = week.inputPerCallP90
    const perCall = median === null ? ''
      : ` · ≈${tokenCount(median)} input per call (median)${p90 === null ? '' : `, ≈${tokenCount(p90)} (p90)`}`
    const one = week.compactions === 1
    const compacted = `${week.compactions} compaction${one ? '' : 's'}: ≈${tokenCount(week.compactionPre)} input to ` +
      `${one ? 'its request' : 'their requests'}, an estimate outside the ratio`
    const top = Math.max(0, ...tokens.weeks.filter(w => w.calls >= SPARK_MIN_CALLS).map(w => w.ratio ?? 0))
    const spark = [...tokens.weeks].reverse().map(w => {
      const few = w.calls < SPARK_MIN_CALLS
      const ratio = few ? `only ${w.calls} calls: too few to compare`
        : `${w.ratio === null ? 'no output' : `${ratioText(w.ratio)} input per output`}, ${w.calls} calls`
      return { label: w.label, soFar: w.soFar, tick: w.markers.length > 0, few,
        height: few ? SPARK_STUB : top > 0 && w.ratio !== null ? w.ratio / top : 0,
        title: [`${w.label}${w.soFar ? ' (so far)' : ''}: ${ratio}`, ...w.markers].join('; ') }
    })
    const cacheTotal = tokens.cache.reduce((sum, c) => sum + Math.max(0, c.tokens), 0)
    const cache = tokens.cache.map(c => ({ key: c.key, tokens: c.tokens,
      share: cacheTotal > 0 ? c.tokens / cacheTotal : 0 }))
    const skipped = tokens.skipped.slice(0, TOKENS_SKIPPED_SHOWN)
      .map(s => `${s.kind} (${s.count} line${s.count === 1 ? '' : 's'})`)
    const more = tokens.skipped.length - skipped.length
    const unexplained = tokens.unexplainedShare
    const categoryText = (c: { name: string; tokens: number }): string =>
      `${c.name} ≈${tokenCount(c.tokens)}${week.input > 0 ? ` (≈${shareText(c.tokens / week.input)})` : ''}`
    const positives = tokens.categories.thisWeek.filter(c => c.tokens > 0)
    const negatives = tokens.categories.thisWeek.filter(c => c.tokens < 0).sort((a, b) => a.tokens - b.tokens)
    const prior = tokens.weeks.length > 1 ? tokens.weeks[1] : null
    const tested = [week, prior].some(w => w !== null && ((w.testRuns ?? 0) > 0 || (w.testBackground ?? 0) > 0))
    const tests = !tested ? null : {
      text: `waiting on tests (wall): ${(week.testHours ?? 0).toFixed(1)} h this week, ` +
        `${(prior?.testHours ?? 0).toFixed(1)} h last week`,
      title: `${TESTS_TITLE} This week: ${week.testRuns ?? 0} runs, ${week.testRunsLong ?? 0} over ` +
        `${tokens.testLongMinutes ?? '?'} min, ` +
        `${week.testBackground ?? 0} started in the background (not timed).` }
    return {
      headline: week.ratio === null ? 'No output yet this week'
        : `${ratioText(week.ratio)} input tokens per output token this week`,
      detail: `${tokenCount(week.input)} input · ${tokenCount(week.output)} output${perCall}`,
      compactions: week.compactions > 0 ? compacted : null,
      tests,
      spark,
      cache,
      cacheText: cache.length ? `This week: ${cache.map(c => `${c.key} ${shareText(c.share)}`).join(' · ')}` : '',
      contentTitle: CONTENT_TITLE,
      categories: [...positives.slice(0, TOKENS_CATEGORIES).map(c => ({ text: categoryText(c),
        title: c.name === 'system and tools' ? REMAINDER_TITLE : null })),
      ...(negatives.length ? [{ text: `less: ${negatives.map(categoryText).join(' · ')}`, title: LESS_TITLE }] : [])],
      unexplained: unexplained === null ? 'not known yet' : `${shareText(unexplained, 2)} of all stored input`,
      older: tokens.olderDefinition ? olderText(tokens.olderDefinition) : null,
      skipped: skipped.length === 0 ? 'none' : skipped.join(', ') + (more > 0 ? `, and ${more} more kinds` : ''),
      lastUpdate: tokens.lastUpdate,
      footnote: TOKENS_FOOTNOTE,
    }
  }

  // The weekly ratio, oldest left, each week's height against the tallest; a tick over a week with a marker. A week's
  // changes are its title, read on hover: when things changed, never a before and after.
  const sparkline = (points: SparkPoint[]): HTMLElement =>
    h('span.spark', { role: 'img', 'aria-label': 'Input per output token by week, oldest first; a tick: a change' },
      points.map(p => h(`i${p.soFar ? '.so-far' : ''}${p.few ? '.few' : ''}`,
        { title: p.title, style: { '--v': trackPercent(p.height) } },
        p.tick ? h('b') : null)))

  // This week's cache use, one segment per kind (read, new, re-written ...), each its share wide.
  const cacheBar = (cache: TokensView['cache']): HTMLElement =>
    h('i.meter.stack', {}, cache.map(c => h(`i.c-${c.key.replace(/ /g, '-')}`,
      { title: `${c.key} ${tokenCount(c.tokens)} (${shareText(c.share)})`, style: { '--v': trackPercent(c.share) } })))

  // The last scan, local date and time and its age: a stalled scan (busy machine) shows under "this week".
  const scannedText = (lastUpdate: string | null, now: number): string => {
    const t = ms(lastUpdate)
    if (!Number.isFinite(t)) return ''
    const d = new Date(t)
    return `Scanned ${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${clockOf(t)} ` +
      `(${span((now - t) / MIN)} ago)`
  }

  // The ratio and its weeks show; the rest folds behind More detail (the user 2026-11-12: the block took the space).
  // Open or shut for the page's life; a re-draw keeps it.
  let tokensOpen = false
  let tokensBoard: Board | null | undefined = null // the board last drawn, for the fold's own re-draw
  const renderTokens = (board: Board | null | undefined): void => {
    tokensBoard = board
    const el = byId('tokens')
    if (!el) return // an index.html from before the token view
    const view = tokensView(board && board.tokens)
    el.hidden = view === null
    const title = byId('tokens-title')
    if (title) title.hidden = el.hidden
    if (!view) return fill(el)
    const scanned = scannedText(view.lastUpdate, Date.now())
    const footnote = (scanned ? `${scanned}. ` : '') + view.footnote
    const categories = view.categories.map(c => h('li', { title: c.title }, c.text))
    fill(el,
      h('dt', {}, 'Ratio'), h('dd', {}, view.headline),
      h('dt', {}, 'Weeks'), h('dd', {}, sparkline(view.spark)),
      h('dt', {}), h('dd', {}, h('button.ctl.fold', { type: 'button', 'aria-expanded': String(tokensOpen),
        'data-focus': 'fold:tokens', onclick: () => { tokensOpen = !tokensOpen
          keepFocus(document, () => byId('tokens'), () => renderTokens(tokensBoard)) } },
        foldMark(tokensOpen)), ' More detail'),
      ...(tokensOpen ? tokenDetail(view, footnote, categories) : []))
  }

  // Under More detail: the counts, cache, content, compactions, tests, unexplained, skipped and the footnote.
  const tokenDetail = (view: TokensView, footnote: string, categories: HTMLElement[]): Child[] => [
      h('dt', {}), h('dd', {}, view.detail),
      h('dt', {}, 'Cache'), h('dd', {}, cacheBar(view.cache), view.cacheText),
      // The content row's title spans both columns: a long label in the label column would widen every row.
      categories.length ? [h('dt.wide', {}, view.contentTitle), h('dt', {}), h('dd', {}, h('ol.token-rows', {}, categories))]
        : null,
      view.compactions ? [h('dt', {}, 'Compacted'), h('dd', {}, view.compactions)] : null,
      view.tests ? [h('dt', {}, 'Tests'), h('dd', { title: view.tests.title }, view.tests.text)] : null,
      h('dt', {}, 'Unexplained'), h('dd', {}, view.unexplained),
      view.older ? [h('dt', {}), h('dd', {}, view.older)] : null,
      h('dt', {}, 'Skipped'), h('dd', {}, view.skipped),
      h('dt', {}), h('dd.muted', {}, footnote)]

  // The account's current seven-day window: a reset already past moves on by whole weeks, nothing used in it yet.
  const currentWeek = (account: BoardAccount, now: number): Usage | null => {
    const week = account.sevenDay
    if (!week) return null
    const reset = ms(week.resetsAt)
    if (!Number.isFinite(reset) || reset > now) return week
    const weeks = Math.floor((now - reset) / WEEK_MS) + 1
    return { percentUsed: 0, resetsAt: new Date(reset + weeks * WEEK_MS).toISOString() }
  }

  // `pace()` on the account's current window.
  const accountPace = (account: BoardAccount, now: number, weekDays: number): Pace | null =>
    pace(currentWeek(account, now), now, weekDays)

  // The accounts the combined week counts (D5): tracked, active, with a size and a seven-day reading.
  const combinedAccounts = (accounts: BoardAccount[]): BoardAccount[] =>
    accounts.filter(a => a.state === 'tracked' && a.active && a.size !== null && a.size > 0 && a.sevenDay !== null)

  // The week across accounts (D5): use and time gone, each weighted by size; null under two accounts. Time gone is
  // unknown when any account's reset is.
  const combinedPace = (accounts: BoardAccount[], now: number, weekDays: number): Pace | null => {
    const counted = combinedAccounts(accounts)
    if (counted.length < 2) return null
    const paces = counted.map(a => ({ size: a.size ?? 0, pace: accountPace(a, now, weekDays) }))
    const total = paces.reduce((sum, p) => sum + p.size, 0)
    const used = paces.reduce((sum, p) => sum + p.size * (p.pace ? p.pace.used : 0), 0) / total
    const days = weekDays === 5 ? 5 : 7
    if (paces.some(p => !p.pace || p.pace.gone === null)) return { used, gone: null, by: null, over: false, days }
    const gone = Math.round(paces.reduce((sum, p) => sum + p.size * (p.pace?.gone ?? 0), 0) / total)
    return { used, gone, by: Math.round(Math.abs(used - gone)), over: used > gone, days }
  }

  // The pool the account rows are measured in (j497 D4): the counted accounts' sizes, when two or more count.
  const poolOf = (accounts: BoardAccount[]): number | null => {
    const counted = combinedAccounts(accounts)
    return counted.length < 2 ? null : counted.reduce((sum, a) => sum + (a.size ?? 0), 0)
  }

  // The Week line and the account rows under it (D8): two or more counted, the combined week; else one tracked and
  // active, its own; else the newest reading's. A row for each tracked account, even when the week cannot combine
  // them (one idle for weeks, or the only one), so its plan can always be set here (D4).
  const weekView = (accounts: BoardAccount[], sevenDay: Usage | null | undefined, now: number, weekDays: number):
    { week: Pace | null; counted: number; rows: BoardAccount[] } => {
    const tracked = accounts.filter(a => a.state === 'tracked')
    const combined = combinedPace(accounts, now, weekDays)
    const active = tracked.filter(a => a.active)
    const week = combined ?? (active.length === 1 ? accountPace(active[0], now, weekDays) : pace(sevenDay, now, weekDays))
    return { week, counted: combined ? combinedAccounts(accounts).length : 0, rows: tracked }
  }

  // One account's row (D8): its use, its own even pace, its reset, its five hours, in use or when it was read, advice.
  // The Accounts list's Total row: the combined week (D5), as the Week line counts it; null under two counted.
  const accountsTotalText = (accounts: BoardAccount[], now: number, weekDays: number): string | null => {
    const p = combinedPace(accounts, now, weekDays)
    if (!p) return null
    return [`${percent(p.used)} used`, ...(p.gone === null ? [] : [daysText((p.used - p.gone) * p.days / 100)]),
      `${combinedAccounts(accounts).length} accounts`].join('; ')
  }

  // `pool`: the counted accounts' total size, so rows are in days of the pool's even pace and add up to the Week line
  // (j497 D4); null: the account's own days. Advice is not here: renderAccounts adds it.
  // j116 D8: the account in use's Fable part from the board's verdict (`fableGuard`): its share, `-> opus` past it, no
  // window, a share unreadable. No verdict (an older sessions.py): the reading alone, as before.
  const fableText = (fable: Usage | null | undefined, guard: FableGuard | null, now: number): string | null => {
    const opus = guard && guard.verdict === 'opus' ? ' -> opus' : ''
    // Probed, no window: unknown, no percent, a read time (task A's board).
    if (guard && guard.state === 'unknown' && guard.percentUsed === null && guard.readAt !== null) return `no Fable window${opus}`
    const used = guard ? guard.percentUsed : fable ? fable.percentUsed : null
    const resetsAt = guard ? guard.resetsAt : fable ? fable.resetsAt : null
    const head = used === null ? 'Fable' : `Fable ${percent(ms(resetsAt) <= now ? 0 : used)}`
    if (!guard) return used === null ? null : head
    // sessions_fable.py's wording: the setting named, what it fell back to
    const share = guard.shareSource === 'setting' ? `share ${guard.share}%`
      : `CIDE_FABLE_SHARE ${guard.shareSource === 'default' ? 'not set' : 'unreadable'}: ${guard.share}`
    // j108 owner change: the pace note is an indication from the board (sessions_fable.ahead_of_even_pace), no verdict reads it
    return `${head} (${share})${opus}${guard.aheadOfPace ? ', ahead of even pace' : ''}`
  }

  // j108 D3: a key session's Fable marker on its row; warn when it went down to opus. null: no marker (not key, attended).
  const fableMarkView = (mark: string | null | undefined): { text: string; warn: boolean } | null =>
    mark ? { text: mark, warn: mark.includes('-> opus') } : null
  const fableMarkSpan = (mark: string | null | undefined): HTMLElement | null => {
    const view = fableMarkView(mark)
    return view ? h(`span${view.warn ? '.warn' : ''}`, {}, view.text) : null
  }

  // j116 M6: the Fable line in the gauges when no tracked account is in use (its row carries the text otherwise), so the
  // `-> opus` marker shows on a machine without tracked accounts. No verdict (an older board): none.
  const gaugeFableText = (accounts: BoardAccount[], guard: FableGuard | null | undefined, now: number): string | null =>
    guard && !accounts.some(a => a.inUse && a.state === 'tracked') ? fableText(null, guard, now) : null

  const accountRowText = (account: BoardAccount, now: number, weekDays: number, pool: number | null = null,
    guard: FableGuard | null = null): string => {
    const parts: string[] = []
    const p = accountPace(account, now, weekDays)
    const week = currentWeek(account, now)
    if (p) {
      const share = pool && account.size ? account.size / pool : 1 // its size in the pool
      parts.push(`${percent(p.used)} used`, ...(p.gone === null ? [] : [daysText((p.used - p.gone) * p.days / 100 * share)]))
    }
    const reset = ms(week && week.resetsAt)
    if (Number.isFinite(reset)) parts.push(`resets ${dayClockOf(reset)}`)
    const fable = fableText(account.fable, account.inUse ? guard : null, now) // j74: the Fable weekly window, once read
    if (fable) parts.push(fable)
    const five = account.fiveHour
    if (five && hasFiveHour(account)) parts.push(`5 h ${percent(ms(five.resetsAt) <= now ? 0 : five.percentUsed)}`)
    const at = ms(account.at)
    if (account.inUse) parts.push('in use')
    else if (Number.isFinite(at))
      parts.push(`as of ${new Date(at).toDateString() === new Date(now).toDateString() ? clockOf(at) : dayClockOf(at)}`)
    return parts.join('; ')
  }

  // An account's buttons, in the `totalChoices` pattern. Prompted (D3): track it on a plan, it is a tracked account whose
  // reset moved, not now, never. Tracked: its plan, the current one pressed.
  type Choice = { label: string; title: string; payload: RequestPayload | null; pressed?: boolean }
  const asking = (account: AccountRequest): RequestPayload => ({ account })
  const accountChoices = (account: BoardAccount, tracked: BoardAccount[]): Choice[] => {
    const anchor = account.anchor
    if (account.state === 'tracked')
      return PLAN_KEYS.map(plan => ({
        label: PLAN_LABELS[plan], title: `Its plan is ${PLAN_LABELS[plan]}: sets its size unless set by hand`,
        payload: planOf(account) === plan ? null : asking({ action: 'set', anchor, plan }), pressed: planOf(account) === plan }))
    const nameOfAccount = (a: BoardAccount): string => {
      const plan = PLAN_KEYS.find(key => key === planOf(a))
      return a.name || (plan ? PLAN_LABELS[plan] : a.key)
    }
    return [
      ...PLAN_KEYS.map(plan => ({ label: `track: ${PLAN_LABELS[plan]}`, title: `Track this account on the ${PLAN_LABELS[plan]} plan`,
        payload: asking({ action: 'track', anchor, plan }) })),
      ...tracked.map(into => ({ label: `moved: ${nameOfAccount(into)}`, title: `This is ${nameOfAccount(into)}, whose weekly reset moved`,
        payload: asking({ action: 'moved', anchor, into: into.anchor }) })),
      { label: 'not now', title: 'Ask again when this account is switched to next', payload: asking({ action: 'notNow', anchor }) },
      { label: 'never', title: 'Never ask about this account (sessions.py account can undo it)', payload: asking({ action: 'never', anchor }) },
    ]
  }

  // The day as one line (spec B5): no mode word; a pause, until its time, in amber.
  const dayLine = (day: BoardDay | null | undefined, now: number): { text: string; warn: boolean } => {
    if (!day || !day.open)
      return { text: day && day.closed ? `No day open (closed ${clockOf(ms(day.closed))})` : 'No day open', warn: false }
    const until = ms(day.pausedUntil)
    if (Number.isFinite(until) && until > now)
      return { text: `Paused until ${clockOf(until)}: ${day.pauseReason || 'no reason given'}`, warn: true }
    const open = (now - ms(day.since)) / MIN
    return { text: `Day open since ${clockOf(ms(day.since))}${Number.isFinite(open) ? ` (${span(open)})` : ''}`, warn: false }
  }

  // The project's test status (testing.py, j752 D7): one line, its last full run, budget and age, then the runner's
  // flag words marked as warnings; a failed full run marked FAIL. None with no record.
  const testsLine = (tests: TestsStatus | null | undefined, now: number): Child[] | null => {
    if (!tests) return null
    const full = tests.lastFull
    const age = full ? (now - ms(full.at)) / MIN : NaN
    const budget = tests.budgetMinutes != null ? ` (budget ${tests.budgetMinutes})` : ''
    const out: Child[] = [full ? `tests: full ${full.minutes} min` : 'tests: no full run']
    if (full && !full.passed) out.push(' ', h('span.warn', {}, 'FAIL'))
    out.push(budget + (Number.isFinite(age) ? `, ${span(age)} ago` : ''))
    for (const flag of testFlags(tests)) out.push(' · ', h('span.warn', {}, flag))
    return out
  }
  const testFlags = (tests: TestsStatus): string[] => {
    const f = tests.flags
    return [f.overBudget.length ? 'OVER BUDGET' : '', f.slower.length ? `SLOWER ${f.slower.join(' ')}` : '',
      f.fellBack ? `FELL BACK ${f.fellBack}` : '', f.checkDue ? 'CHECK DUE' : ''].filter(Boolean)
  }
  // The System fold's summary (j105 D5): the tests line is inside it, so the summary says when that line is flagged.
  const systemTitle = (tests: TestsStatus | null | undefined): string =>
    `System${tests && ((tests.lastFull && !tests.lastFull.passed) || testFlags(tests).length) ? ', tests flagged' : ''}`
  // The header's warnings (j105 D8), a line each: wakes held by a usage limit, the board's last read failed.
  const troubleLines = (mod: Pick<ModState, 'holdUntil'> | null | undefined, error: string | null | undefined, now: number): string[] => {
    const hold = mod ? ms(mod.holdUntil) : NaN
    return [Number.isFinite(hold) && hold > now ? `Wakes held until ${clockOf(hold)}, usage limit` : '', error ? `Board: ${error}` : '']
      .filter(Boolean)
  }

  const testsTitle = (tests: TestsStatus): string => [
    `Record for ${tests.root}, updated ${tests.updated}`,
    tests.lastFull
      ? `Last full run ${tests.lastFull.at}: ${tests.lastFull.passed ? 'PASS' : 'FAIL'}`
      : 'No full run yet',
    tests.flags.overBudget.length ? `Over budget: ${tests.flags.overBudget.join(', ')}` : '',
    tests.flags.fellBackTop.length ? `Fell back most: ${tests.flags.fellBackTop.join(', ')}` : '',
    `Last check: ${tests.checked ?? 'never'}`,
  ].filter(Boolean).join('\n')

  // The day's mode at the top (j104, user 2026-10-15): one letter, the words on hover; none with no day open.
  // The day's places (j440): the number set (`base`, a click's ask shown at once), and with the week's pace on, the
  // places now, moved as sessions.py moved them (`atOnceNow`) and why; a −/+ ask keeps the move until the board's
  // next data.
  const placesOf = (day: BoardDay, asked: RequestPayload): { base: number; limit: number; pace: boolean; note: string | null } => {
    const base = asked.atOnce ?? day.atOnce
    const pace = asked.pace ?? day.pace ?? false
    if (!pace || asked.pace === true && !day.pace) return { base, limit: base, pace, note: null }
    const moved = (day.atOnceNow ?? day.atOnce) - day.atOnce
    return { base, limit: Math.max(1, base + moved), pace, note: day.paceNote ?? null }
  }

  const modeMark = (day: BoardDay | null | undefined): { letter: string; title: string } | null => (!day || !day.open ? null : day.mode === 'auto'
    ? { letter: 'A', title: "Autonomous: the coordinator hands out the day's work by itself, up to the total" }
    : { letter: 'M', title: 'Manual: the coordinator hands out work when you say' })
  // The picker's request: autonomous needs a total (sessions.py refuses one without); none set, what started plus
  // five, as the total's own [set] does.
  const modeRequest = (day: BoardDay, mode: 'auto' | 'normal'): RequestPayload =>
    mode === 'auto' && (day.total === null || day.total === undefined)
      ? { mode, total: stepped('total', null, 0, day.started) } : { mode }

  // The day's tasks (j92, user 2026-10-15: "started 10 of 12" read as ten at work): today's starts as done and
  // running (a working session on today's start), of the total; the meter's two parts, null with no total.
  const dayTasks = (day: BoardDay): { text: string; done: number | null; running: number | null; full: boolean } => {
    const running = Math.max(0, Math.min(day.started, day.running || 0))
    const done = day.started - running
    if (!day.total) return { text: `${done} done, ${running} running, unlimited`, done: null, running: null, full: false }
    return { text: `${done} done, ${running} running of ${day.total}`, done: Math.min(1, done / day.total),
      running: Math.min(1, running / day.total), full: day.started >= day.total }
  }

  // The coordinator's line, only when something is wrong with it: its questions are in Needs you.
  const coordinatorLine = (board: Board): { text: string; warn: boolean } | null => {
    const co = board.coordinator
    if (!co) return { text: 'No coordinator is set up in this project.', warn: false }
    return co.running ? null : { text: 'Coordinator not running', warn: true }
  }

  // Today's use against its share of the week (sessions.py's ledger); null in data from before the budget.
  const today = (budget: BoardBudget | null | undefined): { text: string; fraction: number | null; over: boolean } | null => {
    if (!budget) return null
    const used = budget.usedToday
    if (budget.budget === null || !budget.weekDays) return { text: `${percent(used)}, budget off`, fraction: null, over: false }
    return { text: `${(used / budget.budget).toFixed(1)} days' worth used`, fraction: Math.min(1, used / budget.budget), over: used >= budget.budget }
  }

  // A control's next value: the limit 1-20, the total 1 or more (sessions.py's own bounds; j159: no ceiling, the CLI
  // has none), null past an edge (no request). No total yet: what started plus five.
  const BOUNDS = { atOnce: [1, 20], total: [1, Infinity] }
  const stepped = (kind: 'atOnce' | 'total', value: number | null | undefined, delta: number, started = 0): number | null => {
    const [low, high] = BOUNDS[kind]
    if (value === null || value === undefined) return Math.min(high, Math.max(low, started + 5))
    const next = value + delta
    return next < low || next > high ? null : next
  }

  // What the coordinator mod said of the side bar's requests in the last minute.
  const recentResults = (results: RequestResult[] | null | undefined, now: number): RequestResult[] => (Array.isArray(results) ? results : []).filter(r => now - ms(r.at) < MIN)

  // Stale once two writes the mod promised are missed, plus half a minute of slack (user, 2026-10-14: flag missed
  // updates, not one late one). The promise is its own: next write minus this one; five minutes when it names none.
  const staleness = (mod: ModState | null | undefined, now: number): { stale: boolean; minutes: number | null } => {
    const written = mod ? ms(mod.writtenAt) : NaN
    if (!Number.isFinite(written)) return { stale: true, minutes: null }
    const next = ms(mod?.nextTickAt)
    const after = Number.isFinite(next) && next > written ? 2 * (next - written) + STALE_SLACK_MS : STALE_MS
    return { stale: now - written > after, minutes: Math.floor((now - written) / MIN) }
  }

  // ---- The graph ---------------------------------------------------------------------------------------------------

  const bars = new Map<string, HTMLElement>() // session id -> its column
  const closedIds = new Set<string>() // the columns drawn as closed now: a click reopens (side bar) rather than opens
  const agentCols = new Map<string, HTMLElement>() // session id -> its agents' column, in the strip under the graph

  // Why a session holds one of the day's places: the capped columns' meaning, and the readout's words for one.
  const placeWhy = (s: BoardSession): string =>
    !s.place ? '' : `holds a place: ${s.place === 'spoken' ? `you spoke ${clockOf(ms(s.spokenAt))}` : s.place}`

  const describe = (s: BoardSession, board: Board): { st: { text: string; tone: string }; what: string } => {
    const st = stateText(s, board)
    const what = s.status && s.status.stuck ? `${stuckLabel(s.status)}${s.status.stuck}` : s.status ? s.status.doing : ''
    return { st, what }
  }

  // A column, made once per id and kept, so a moved one keeps its transition.
  const barOf = (id: string, name: string | null): HTMLElement => {
    let bar = bars.get(id)
    if (!bar) {
      bar = h('button.bar', {
        type: 'button',
        role: 'listitem',
        onmouseenter: () => point(id),
        onfocus: () => point(id),
        onmouseleave: () => point(null),
        onblur: () => point(null),
        onclick: () => (closedIds.has(id) ? reopenSession(id) : openSession(id, name)),
      })
      bars.set(id, bar)
    }
    return bar
  }

  const columnClasses = (c: { fill: number | null; cold: boolean }): string => `${c.fill !== null ? ' filled' : ''}${c.cold ? ' cold' : ''}`
  const setColumn = (bar: HTMLElement, c: { height: number; fill: number | null }): void => {
    bar.style.setProperty('--h', `${c.height}%`)
    if (c.fill === null) bar.style.removeProperty('--fill')
    else bar.style.setProperty('--fill', `${c.fill}%`)
  }

  // Its agents' column under the bar: pointing or clicking it does what the bar does.
  const agentColOf = (id: string, name: string | null): HTMLElement => {
    let col = agentCols.get(id)
    if (!col) {
      col = h('span.agent-col', {
        onmouseenter: () => point(id),
        onmouseleave: () => point(null),
        onclick: () => openSession(id, name),
      })
      agentCols.set(id, col)
    }
    return col
  }
  const setAgents = (col: HTMLElement, id: string, count: number | undefined, coordinator: boolean): HTMLElement => {
    col.className = `agent-col${coordinator ? ' coordinator' : ''}${pointed === id ? ' pointed' : ''}`
    const boxes = agentBoxes(count)
    if (col.childElementCount !== boxes) col.replaceChildren(...Array.from({ length: boxes }, () => h('i')))
    return col
  }

  const renderGraph = (board: Board | null, needs: Need[]): void => {
    const box = byId('bars')
    box.style.setProperty('--cold', String(GRAPH_COLD / 100)) // the cold line's height: style.css .graph-cold
    const strip = document.getElementById('agents-strip') // an older index.html has none
    const list = board ? sorted(board) : []
    const seen = new Set<string>()
    const co = coordinatorBar(board)
    if (co) {
      seen.add(co.id)
      const bar = barOf(co.id, co.name)
      const agents = board && board.coordinator ? board.coordinator.agents : 0
      bar.className = `bar coordinator${co.busy ? ' busy' : ''}${co.needs ? ' needs' : ''}${columnClasses(co)}${pointed === co.id ? ' pointed' : ''}`
      setColumn(bar, co)
      bar.setAttribute('aria-label', `${co.name}, the coordinator, counted in nothing${agents ? `, ${agentsText(agents)}` : ''}`)
      box.append(bar)
      if (strip) strip.append(setAgents(agentColOf(co.id, co.name), co.id, agents, true))
    }
    if (board) list.forEach((s, index) => {
      seen.add(s.id)
      const bar = barOf(s.id, s.name)
      const column = columnOf(s, board)
      bar.className = `bar ${kindOf(s)}${needsYou(s) ? ' needs' : ''}${s.place ? ' holds' : ''}${columnClasses(column)}${pointed === s.id ? ' pointed' : ''}`
      setColumn(bar, column)
      bar.style.setProperty('--phase', `${-((index * 0.37) % 2.4).toFixed(2)}s`) // busy columns shimmer out of step
      if (!rendered && !still) bar.style.transitionDelay = `${index * 22}ms`
      const { st, what } = describe(s, board)
      bar.setAttribute('aria-label', `${nameOf(s)}, ${st.text}${s.place ? `, ${placeWhy(s)}` : ''}${s.agents ? `, ${agentsText(s.agents)}` : ''}${what ? `, ${what}` : ''}`)
      box.append(bar) // in order; an existing column moves and keeps its transition
      if (strip) strip.append(setAgents(agentColOf(s.id, s.name), s.id, s.agents, false))
    })
    closedIds.clear()
    for (const c of closedColumns(board)) {
      seen.add(c.id)
      closedIds.add(c.id)
      const bar = barOf(c.id, c.name)
      bar.className = `${c.className}${pointed === c.id ? ' pointed' : ''}`
      setColumn(bar, { height: c.height, fill: null })
      bar.setAttribute('aria-label', `${c.name || String(c.id).slice(0, 8)}, ${c.text}`)
      box.append(bar)
      if (strip) strip.append(setAgents(agentColOf(c.id, c.name), c.id, 0, false)) // empty: keeps the strip in step
    }
    for (const [id, bar] of bars) if (!seen.has(id)) { bar.remove(); bars.delete(id) }
    for (const [id, col] of agentCols) if (!seen.has(id)) { col.remove(); agentCols.delete(id) }
    renderReadout(board, needs)
  }

  const point = (id: string | null): void => {
    pointed = id
    for (const [key, bar] of bars) bar.classList.toggle('pointed', key === id)
    for (const [key, col] of agentCols) col.classList.toggle('pointed', key === id)
    renderReadout(data && data.board, null)
  }

  // A terminal cursor: blinks while the mod writes on time, solid red when its data is stale (CSS, `.board.stale`).
  const cursor = () => h('i.cursor', { 'aria-hidden': 'true' })

  // The readout at rest (the user, 2026-10-30): how many of each kind, in the fewest words.
  const readoutWords = (board: Board, needs: number): string[] => {
    const kinds = counts(board)
    const agents = agentsTotal(board)
    return [...(kinds.busy ? [`${kinds.busy} busy`] : []), ...(needs ? [`${needs} need${needs === 1 ? 's' : ''} you`] : []),
      ...(kinds.cleared ? [`${kinds.cleared} cleared`] : []), ...(kinds.queued ? [`${kinds.queued} queued`] : []),
      ...(kinds.empty ? [`${kinds.empty} no tasks`] : []), ...(kinds.unknown ? [`${kinds.unknown} unknown`] : []), ...(agents ? [`${agents} agent${agents === 1 ? '' : 's'}`] : [])]
  }

  const renderReadout = (board: Board | null | undefined, needsList: Need[] | null): void => {
    const out = byId('readout')
    out.title = ''
    if (!board) return fill(out)
    const agentsNote = (count: number | undefined) => count ? [' · ', h('span.on', {}, agentsText(count))] : []
    const co = pointed ? coordinatorBar(board) : null
    if (co && co.id === pointed && board.coordinator)
      return fill(out, h('b', {}, co.name), '  ', h(`span${co.needs ? '.warn' : co.busy ? '.on' : ''}`, {},
        coordinatorEntry(board)?.state.text || ''), ...agentsNote(board.coordinator.agents), cursor(),
        h('span.what', {}, 'The coordinator: counted in nothing.'))
    const closed = pointed ? closedColumns(board).find(c => c.id === pointed) : null
    if (closed)
      return fill(out, h('b', {}, closed.name || String(closed.id).slice(0, 8)), '  ', h(`span${closed.openMe ? '.warn' : '.dim'}`, {}, closed.text),
        cursor(), vscode ? h('span.what', {}, 'Click to reopen it.') : null)
    const s = pointed && board.sessions.find(x => x.id === pointed)
    if (s) {
      const { st, what } = describe(s, board)
      return fill(out, h('b', {}, nameOf(s)), '  ', h(`span${st.tone ? `.${st.tone}` : ''}`, {}, st.text),
        ...agentsNote(s.agents), s.place ? ` · ${placeWhy(s)}` : null, cursor(), what ? h('span.what', {}, what) : null)
    }
    const needs = needsList ? needsCount(needsList) : boardNeedsCount(board)
    const parts = readoutWords(board, needs).map(word => (/ needs? you$/.test(word) ? h('span.warn', {}, word)
      : / no tasks$/.test(word) ? h('span.empty-count', {}, word) : / agents?$/.test(word) ? h('span.on', {}, word) : word))
    // What the graph's marks mean: its title, never on show (the user, 2026-10-30).
    const legend = `Taller: worked more recently · over the dashed line: cache warm, the height over it the time left${board.contextCap ? ` · fill: context used of ${Math.round(board.contextCap / 1000)}k` : ''}` +
      ` · bright cap: holds a place · dim: cold cache · short dim columns at the end: closed sessions, amber ones to open · boxes under the line: agents running. ${vscode ? 'Click a column to open its session.' : 'Point at a column for its session.'}`
    out.title = legend
    fill(out, h('b', {}, String(board.sessions.length)), parts.flatMap(p => [' · ', p]), cursor())
  }

  // ---- Needs you ---------------------------------------------------------------------------------------------------

  // Each thing a session asks of you (j441): a command to run, or a question or decision, kept until the session marks it
  // done whatever turns come between (j444); `now`, a prompt waiting on your reply now, not only something owed. `term`
  // is the session it shows and opens (the coordinator's too: needOpens); `id` a session's own, none for the
  // coordinator; `session` and `ask` are what a run click carries.
  const needsOf = (board: Board): Need[] => {
    const out: Need[] = []
    const asked = (holder: BoardSession | BoardCoordinator, id: string | null, name: string, space: string | null = null): Need[] => openAsksOf(holder).map(a => {
      const age = (Date.now() - ms(a.at)) / MIN
      const need: Need = { id, session: holder.id, term: holder.id, name, space, question: a.dialog ? `${a.why} (dialog open: answer at the PC)` : a.why, askId: a.id,
        age: Number.isFinite(age) ? Math.max(0, age) : null, job: askJobOf(board, a, holder.id), now: Boolean(a.now),
        ...(a.later ? { later: true } : {}), ...(a.sameAs ? { sameAs: a.sameAs } : {}) }
      return a.run ? { ...need, run: a.run, ask: { id: a.id, at: a.at, run: a.run } } : need
    })
    // A stuck line on you (from before asks held them), unless an ask holds that question; Claude Code's own prompt open.
    const question = (who: Asker, id: string | null, name: string, space: string | null): Need[] => {
      const stuck = stuckKind(who) === 'user' && !who.stuckAnswered ? who.stuck : '' // j145: an answered line waits on its session
      const found: Need[] = []
      if (stuck && !asksOf(who).some(a => a.why === stuck))
        found.push({ id, term: who.id, name, space, question: stuck, age: who.age, job: currentJobOf(board, who.id) })
      // T2: an unchecked process's prompt may be open: kept, said so, never `now` (its row says unknown).
      const waits = who.waitingFor ? ` for ${who.waitingFor}` : ' for your answer in its window'
      if (who.state === 'waiting')
        found.push({ id, term: who.id, name, space, question: who.unverified ? `May be waiting${waits} (its process could not be checked).` : `Waiting${waits}.`,
          age: null, job: currentJobOf(board, who.id), now: !who.unverified, waiting: true })
      return found
    }
    const co = board.coordinator
    // j443: one ask per action, the session's first: a coordinator's ask for a command a session asks for is not shown.
    const command = (run: string): string => run.split(/\s+/).filter(Boolean).join(' ').toLowerCase()
    const sessionRuns = new Set(board.sessions.flatMap(s => asksOf(s)).filter(a => a.run).map(a => command(a.run)))
    if (co && co.running)
      out.push(...question({ id: co.id, state: co.state, stuck: co.stuck, stuckKind: co.stuckKind, stuckAnswered: co.stuckAnswered, age: null, asks: co.asks }, null, co.name, null),
        ...asked(co, null, co.name).filter(n => !n.run || !sessionRuns.has(command(n.run))))
    for (const s of sorted(board)) {
      const who: Asker = { id: s.id, state: s.state, stuck: s.status ? s.status.stuck : '', stuckKind: s.status?.stuckKind, stuckAnswered: s.status?.stuckAnswered,
        age: s.status ? since(s.status.ageMinutes, board) : null, asks: s.asks, waitingFor: s.waitingFor, unverified: s.unverified }
      out.push(...question(who, s.id, nameOf(s), s.space || null), ...asked(s, s.id, nameOf(s), s.space || null))
    }
    // Work nobody picked up past twice its age (j42 T3): yours to chase, under the running session that holds it (a
    // closed one's, as its asks, only on the text board).
    for (const w of board.stuck ?? []) {
      const s = board.sessions.find(x => x.id === w.session)
      if (!w.needsYou || !(s || (co && co.id === w.session))) continue
      const age = (Date.now() - ms(w.since)) / MIN
      out.push({ id: s ? s.id : null, term: w.session, name: w.name,
        space: s?.space || null, question: stuckQuestion(w), age: Number.isFinite(age) ? Math.max(0, age) : null, job: null,
        stuck: `${w.kind}:${w.session}:${w.jobs.join(',')}` })
    }
    // j161: a closed session with ready work (openMe: sessions.py says so) is yours to open; never the coordinator's.
    for (const g of board.notRunning ?? [])
      if (g.openMe && !g.coordinator && !g.transcriptGone)
        out.push({ id: null, term: null, name: g.name || `(no name) ${String(g.id).slice(0, 8)}`, space: g.space || null,
          question: openMeText(g, board.lineMax), age: null, job: null, closed: g.id })
    // CIDE work raised from anywhere: yours to take up or drop, no session holds it (j1). A file's or an issue's title.
    for (const r of board.raised ?? []) {
      const age = (Date.now() - ms(r.at)) / MIN
      out.push({ id: null, term: null, name: 'Raised', space: null, question: `${r.where}: ${r.title}`, raised: r.where,
        age: Number.isFinite(age) ? Math.max(0, age) : null, job: null })
    }
    return [...out.filter(n => n.now), ...out.filter(n => !n.now)] // what waits on your reply now, first
  }

  // The text board's open-me line (sessions_workload.open_me_text), its top job when the JSON names one, cut at the
  // board's line width (`lineMax` from the board JSON) as format_board's _cut does: lineMax - 3 characters and `...`.
  // No lineMax (older data): uncut. reopenFailed (j161 Part 2): the mod's 2nd reopen today did not start, as
  // sessions_workload.reopen_failed_text.
  const openMeText = (g: { id: string; name: string | null; ready?: number; top?: string; topTitle?: string;
                           reopenFailed?: boolean }, lineMax?: number): string => {
    const name = g.name || `(no name) ${String(g.id).slice(0, 8)}`
    const line = g.reopenFailed ? `opened ${name}, it did not start`
      : `open me: ${name}, ${g.ready || 0} ready` + (g.top ? ` (top: ${g.top} ${g.topTitle || ''})` : '')
    return lineMax === undefined || line.length <= lineMax ? line : `${line.slice(0, lineMax - 3)}...`
  }

  // Stuck work (j42 T3): its age mark on a line, its Needs you question, the item for a session's grant, handover or wait.
  const unpickedText = (w: BoardStuck): string => w.answered ? 'answered: run wait --done'
    : `${w.kind === 'wait' ? 'unanswered' : 'unpicked'} ${w.hours}h`
  const stuckQuestion = (w: BoardStuck): string => w.kind === 'cleared' ? `Cleared ${w.what}, nothing started: ${unpickedText(w)}.`
    : w.kind === 'wait' ? `Waits on ${w.what}: ${unpickedText(w)}.` : `Handover j${w.jobs[0]} (${w.what}): ${unpickedText(w)}.`
  const stuckOf = (board: Board, session: string, kind: BoardStuck['kind']): BoardStuck[] =>
    (board.stuck ?? []).filter(w => w.session === session && w.kind === kind)
  const stuckMark = (items: BoardStuck[]): HTMLElement | null => {
    const oldest = items.reduce<BoardStuck | null>((top, w) => (!top || w.hours > top.hours ? w : top), null)
    return oldest ? h('span.warn', {}, `, ${unpickedText(oldest)}`) : null
  }

  // The job an ask was asked in (a decision can outlive it), else the holder's current one.
  const askJobOf = (board: Board, a: BoardAsk, holder: string): JobRef | null => {
    if (a.job === null || a.job === undefined) return currentJobOf(board, holder)
    const job = (board.jobs || []).find(j => j.id === a.job)
    return { handle: `j${a.job}`, stage: job ? job.stage : 'done' }
  }

  const needKey = (n: Need): string => n.raised ? `raised#${n.raised}` : n.stuck ? `stuck#${n.stuck}` : n.closed ? `closed#${n.closed}`
    : `${n.session || n.id || 'coordinator'}${n.askId !== undefined ? `#a${n.askId}` : n.now || n.waiting ? '#now' : ''}`

  // A command to run: in the side bar a button that types it, unrun, into its session's terminal (the extension checks
  // it against its own latest data first); on the browser page the command alone, to copy.
  const isCommand = (n: Need): n is CommandNeed => Boolean(n.ask)
  const runLine = (n: CommandNeed): HTMLElement =>
    vscode
      ? h('button.run', { type: 'button', title: 'Type it into its terminal, unrun: read it there, then press Enter',
          onclick: e => { e.stopPropagation(); vscode.postMessage({ type: 'run', session: n.session, ask: n.ask }) },
          onkeydown: e => e.stopPropagation() }, h('code', {}, n.run))
      : h('p.run', {}, h('code', {}, n.run))
  // An open-me closed session's Reopen (j161), in the side bar only, as the Not running fold's (goneRow).
  const reopenLine = (n: Need): HTMLElement | null => {
    const id = n.closed
    return vscode && id
      ? h('button.ctl.reopen', { type: 'button', title: 'Open it in a Claude tab, if it runs nowhere',
          onclick: e => { e.stopPropagation(); vscode.postMessage({ type: 'reopen', id }) },
          onkeydown: e => e.stopPropagation() }, 'reopen')
      : null
  }

  // What a card opens on a click (j389): the session its term shows, the coordinator included, as its bar does; the
  // session's own name, as a bar passes it. Null when that session is not running.
  const needOpens = (board: Board | null | undefined, n: Need): { id: string; name: string | null } | null => {
    const target = termTarget(board, n.term)
    if (!board || !target) return null
    const s = board.sessions.find(x => x.id === target.id)
    return { id: target.id, name: s ? s.name : target.name }
  }

  // T2 (the user, 2026-11-04: one session's name, term, age and job typed once, not on each item): needs grouped by
  // holder in needsOf's order, so coordinator first and `now` first still hold; raised work under its own header.
  const needGroups = (needs: Need[]): NeedGroup[] => {
    const groups = new Map<string, NeedGroup>()
    for (const n of needs) {
      const key = n.raised ? 'raised' : n.term || n.session || n.id || n.name
      let group = groups.get(key)
      if (!group) groups.set(key, group = { key, name: n.name, term: n.term, space: n.space, needs: [], now: false, age: null, job: '', jobsDiffer: false })
      group.needs.push(n)
      group.now = group.now || Boolean(n.now)
      if (n.age !== null && (group.age === null || n.age < group.age)) group.age = n.age
    }
    const jobOf = (n: Need): string => (n.job ? `${n.job.handle} at ${n.job.stage}` : '')
    for (const group of groups.values()) {
      group.jobsDiffer = group.needs.some(n => jobOf(n) !== jobOf(group.needs[0]))
      group.job = group.jobsDiffer ? '' : jobOf(group.needs[0])
    }
    return [...groups.values()]
  }

  // A header's count with its reasons, "3: 2 questions, 1 command": a prompt open now, an ask, a command to run, a
  // stuck line on you, raised work.
  const NEED_KINDS: [string, string, string][] = [['waiting', 'waiting', 'waiting'], ['question', 'question', 'questions'],
    ['command', 'command', 'commands'], ['stuck', 'stuck', 'stuck'], ['raised', 'raised', 'raised'], ['open', 'to open', 'to open']]
  const needKind = (n: Need): string => n.raised ? 'raised' : n.closed ? 'open' : isCommand(n) ? 'command' : n.askId !== undefined ? 'question'
    : n.waiting ? 'waiting' : 'stuck'
  const needCount = (needs: Need[]): string => NEED_KINDS.map(([kind, one, more]) => {
    const count = needs.filter(n => needKind(n) === kind).length
    return count ? `${count} ${count === 1 ? one : more}` : ''
  }).filter(Boolean).join(', ')

  // A viewer's choice for a group: open or shut, and the keys of its items waiting now when made. Default: open up to
  // NEED_GROUP_OPEN_MOST items or when one waits now. A shut choice gives way to an item waiting now that came after it
  // (T2 review: a shut group hid an urgent ask; `.board.still` stops the flash, so opening is the signal).
  const NEED_GROUP_OPEN_MOST = 3
  const nowKeys = (group: NeedGroup): string[] => group.needs.filter(n => n.now).map(needKey)
  const needGroupOpen = (group: NeedGroup, chosen: Record<string, NeedChoice>): boolean => {
    const choice = chosen[group.key]
    const overtaken = choice && !choice.open && nowKeys(group).some(key => !choice.now.includes(key))
    return choice && !overtaken ? choice.open : group.now || group.needs.length <= NEED_GROUP_OPEN_MOST
  }
  const needGroupToggled = (chosen: Record<string, NeedChoice>, group: NeedGroup): Record<string, NeedChoice> =>
    ({ ...chosen, [group.key]: { open: !needGroupOpen(group, chosen), now: nowKeys(group) } })
  // The choices still standing: of groups on show, not overtaken by an item waiting now. No board yet (startup, a
  // missed read): all kept, so a reload never wipes them.
  const needChoicesKept = (chosen: Record<string, NeedChoice>, groups: NeedGroup[], board: Board | null | undefined): Record<string, NeedChoice> =>
    !board ? chosen : Object.fromEntries(groups.filter(g => chosen[g.key] && needGroupOpen(g, chosen) === chosen[g.key].open).map(g => [g.key, chosen[g.key]]))

  // When it was asked (stuck work: how long it is stuck), or that it waits on you now.
  const needWhenText = (now: boolean | undefined, age: number | null, stuck: boolean): string | null =>
    now ? 'waiting on you now' : age === null ? null : stuck ? `stuck ${span(age)}` : `asked ${span(age)} ago`
  const needWhen = (now: boolean | undefined, age: number | null, stuck = false): HTMLElement | null => {
    const text = needWhenText(now, age, stuck)
    return text === null ? null : h(now ? 'span.state.now' : 'span.state', {}, text)
  }

  // j171 D2, D3: a `later` ask (work goes on without it) is muted and says so; a `sameAs` one names the older ask it
  // repeats. Neither mark: no class, no suffix.
  const askMarks = (n: Need): { className: string | null; suffix: string } => ({
    className: n.later ? 'later' : null,
    suffix: `${n.later ? ' (when you can)' : ''}${n.sameAs ? ` (same as ${n.sameAs})` : ''}`,
  })
  // The title's count: a `sameAs` duplicate is shown, never counted (its older ask is).
  const needsCount = (needs: Need[]): number => needs.filter(n => !n.sameAs).length
  // j171 M1: the readout and the window title count as the Needs you title does.
  const boardNeedsCount = (board: Board | null | undefined): number => (board ? needsCount(needsOf(board)) : 0)
  // j171 D4: the line under the title from the board's askSummary; null when absent (older sessions.py) or none open.
  const askSummaryText = (summary: Board['askSummary'] | null | undefined, now: number): string | null => {
    if (!summary || !(summary.open > 0)) return null
    // j171 M4: the text board's Questions line, word for word; the page's own age format.
    const head = `Questions: ${summary.open} open (${summary.newToday} new today)`
    const oldest = summary.oldest
    if (!oldest) return `${head}.`
    const age = (now - ms(oldest.at)) / MIN
    return `${head}; oldest ${oldest.name} a${oldest.id}${Number.isFinite(age) ? `, ${span(age)}` : ''}.`
  }

  // One need as a row of its own: a group of one, as before T2.
  const needRow = (board: Board | null, n: Need, arrived: Set<string>): HTMLElement => {
    const opens = needOpens(board, n)
    const marks = askMarks(n)
    return h(`li.row.needs${arrived.has(needKey(n)) ? '.arrived' : ''}${opens ? '.link' : ''}${marks.className ? `.${marks.className}` : ''}`, { tabindex: opens ? '0' : null,
      'data-focus': `need:${needKey(n)}`, onclick: opens ? () => openSession(opens.id, opens.name) : null,
      onkeydown: opens ? e => { if (e.key === 'Enter') openSession(opens.id, opens.name) } : null },
      h('div.row-name', {}, h('span.name', {}, n.name)),
      h('div.row-top', {}, termControl(board, n.term), n.space ? h('span.space-tag', {}, n.space) : null, needWhen(n.now, n.age, Boolean(n.stuck))),
      h('p.question', {}, n.job ? h('span.muted', {}, needLead(n)) : null, n.question + marks.suffix),
      isCommand(n) ? runLine(n) : null, reopenLine(n))
  }

  // A group's header (name, term, space, newest age, count and reasons, a shared job) and, open, its items with only
  // what differs: the question, its job when the items' jobs differ, a `now` mark, the run button. A header click or
  // its +/− toggles; an item's click opens its session, as a row's does.
  const needGroupRow = (board: Board | null, group: NeedGroup, arrived: Set<string>, open: boolean): HTMLElement => {
    const opens = needOpens(board, group.needs[0])
    const toggle = (): void => toggleNeedGroup(group)
    const items = open ? h('ul.need-items', {}, group.needs.map(n => h(`li.need-item${arrived.has(needKey(n)) ? '.arrived' : ''}${opens ? '.link' : ''}${askMarks(n).className ? `.${askMarks(n).className}` : ''}`,
      { tabindex: opens ? '0' : null, 'data-focus': `need:${needKey(n)}`,
        onclick: opens ? () => openSession(opens.id, opens.name) : null,
        onkeydown: opens ? e => { if (e.key === 'Enter') openSession(opens.id, opens.name) } : null },
      h('p.question', {}, n.now && !group.needs.every(x => x.now) ? h('span.state.now', {}, 'now: ') : null,
        group.jobsDiffer && n.job ? h('span.muted', {}, needLead(n)) : null, n.question + askMarks(n).suffix),
      isCommand(n) ? runLine(n) : null, reopenLine(n)))) : null
    // Open, the new item flashes, not the whole group.
    return h(`li.row.needs.need-group${!open && group.needs.some(n => arrived.has(needKey(n))) ? '.arrived' : ''}${open ? '' : '.folded'}`, {},
      h('div.need-head', { onclick: toggle },
        h('div.row-name', {}, h('span.name', {}, group.name)),
        h('div.row-top', {}, h('button.ctl.fold.need-toggle', { type: 'button', 'aria-expanded': String(open), 'data-focus': `group:${group.key}`,
          title: open ? 'Fold its items away' : 'Show its items', onclick: e => { e.stopPropagation(); toggle() } }, foldMark(open)),
          termControl(board, group.term), group.space ? h('span.space-tag', {}, group.space) : null,
          h('span.counts', {}, needCount(group.needs)), needWhen(group.now, group.age, group.needs.every(n => Boolean(n.stuck))),
          group.job ? h('span.muted', {}, group.job) : null)),
      items)
  }

  const renderNeeds = (board: Board | null, needs: Need[], arrived: Set<string>): void => {
    const box = byId('needs')
    box.classList.toggle('has-items', needs.length > 0)
    const count = needsCount(needs)
    fill(byId('needs-title'), 'Needs you', count ? h('span.count', {}, ` ${count}`) : null)
    const summary = byId('needs-summary') as HTMLElement | null // absent in a page from before j171
    if (summary) {
      const line = askSummaryText(board?.askSummary, Date.now())
      summary.textContent = line ?? ''
      summary.hidden = line === null
    }
    const groups = needGroups(needs)
    const read = readNeedsOpen()
    const chosen = needChoicesKept(read, groups, board)
    if (Object.keys(chosen).length !== Object.keys(read).length) writeNeedsOpen(chosen)
    const rows = groups.map(group =>
      group.needs.length === 1 ? needRow(board, group.needs[0], arrived) : needGroupRow(board, group, arrived, needGroupOpen(group, chosen)))
    fill(byId('needs-rows'), rows.length ? rows : h('li.nothing', {}, board ? 'Nothing needs you.' : ''))
  }

  // ---- Jobs (pure) -------------------------------------------------------------------------------------------------

  // A job moves intake -> done (sessions.py STAGES); the board groups open ones furthest first (spec stage 3).
  const STAGES = ['intake', 'spec', 'plan', 'build', 'review', 'gates', 'done']
  const STAGE_GROUPS = ['gates', 'review', 'build', 'plan', 'spec', 'intake']
  const EARLIER_MAX = 50
  const ORIGIN_WORDS: Record<string, string> = { request: 'your request', queued: 'queued', log: 'log', next: 'next list' }

  const jobsOf = (board: Board | null | undefined): BoardJob[] => (board && Array.isArray(board.jobs) ? board.jobs : [])
  const openJobs = (board: Board | null | undefined): BoardJob[] => jobsOf(board).filter(j => !j.closedAt)
  // A stamp's milliseconds, unreadable ones last (sorting) and said as ? (tags).
  const msOr = (iso: string | null, fallback: number): number => { const t = ms(iso); return Number.isFinite(t) ? t : fallback }
  // Current first, then longest in its stage, then by handle.
  const jobOrder = (a: BoardJob, b: BoardJob): number => Number(Boolean(b.current)) - Number(Boolean(a.current)) ||
    msOr(a.stageAt, Infinity) - msOr(b.stageAt, Infinity) || a.id - b.id
  const newestClosed = (a: BoardJob, b: BoardJob): number => msOr(b.closedAt, -Infinity) - msOr(a.closedAt, -Infinity) || b.id - a.id
  const isDoneToday = (j: BoardJob): boolean => Boolean(j.closedAt) && j.closedToday && j.closedHow === 'done'

  const doneToday = (board: Board | null | undefined): BoardJob[] => jobsOf(board).filter(isDoneToday).sort(newestClosed)
  // The rest closed: earlier days, and today's dropped and merged (tagged so); newest first.
  const earlierJobs = (board: Board | null | undefined): BoardJob[] => jobsOf(board).filter(j => j.closedAt && !isDoneToday(j)).sort(newestClosed).slice(0, EARLIER_MAX)

  // By stage. A stage this page does not know (a newer sessions.py) gets a group of its own after intake. Intake is
  // drawn folded (R40: a project imported ~40 of them); done today too (the user 2026-11-12: it took the space).
  const jobsByStage = (board: Board | null | undefined): { stage: string; jobs: BoardJob[]; folded: boolean }[] => {
    const open = openJobs(board)
    const stages = [...STAGE_GROUPS, ...new Set(open.map(j => j.stage).filter(s => !STAGE_GROUPS.includes(s)))]
    return [...stages.map(stage => ({ stage, jobs: open.filter(j => j.stage === stage).sort(jobOrder), folded: stage === 'intake' })),
      { stage: 'done', jobs: doneToday(board), folded: true }].filter(g => g.jobs.length)
  }

  // By session: the coordinator, then sessions in the Sessions order, then owners not running (by name). Set aside:
  // not current and either set aside or past intake (a re-queued job keeps its stage, R38).
  // These jobs' owners as [id, name]: the coordinator, then sessions in the Sessions order, then owners not running
  // (by name).
  const ownersOf = (board: Board, jobs: BoardJob[]): [string, string][] => {
    const order = [...(board.coordinator ? [board.coordinator.id] : []), ...sorted(board).map(s => s.id)]
    const rank = (id: string): number => { const at = order.indexOf(id); return at < 0 ? order.length : at }
    const owners = new Map<string, string>()
    for (const j of jobs) if (!owners.has(j.owner.id)) owners.set(j.owner.id, j.owner.name)
    return [...owners].sort(([a, an], [b, bn]) => rank(a) - rank(b) || String(an).localeCompare(String(bn)))
  }

  // By session: only the current task shows; the rest fold, set aside or past intake first, then intake (the user
  // 2026-10-21: a long list under every session buried the board). Order (the user 2026-11-24): fewest open tasks
  // first, ties in ownersOf order (stable sort), sessions with none open (done today only) last; done not counted.
  const jobsBySession = (board: Board) => {
    const open = openJobs(board)
    const done = doneToday(board)
    const openCount = (id: string): number => open.filter(j => j.owner.id === id).length
    const rank = (id: string): number => openCount(id) || Infinity
    return ownersOf(board, [...open, ...done])
      .sort(([a], [b]) => (rank(a) === rank(b) ? 0 : rank(a) < rank(b) ? -1 : 1))
      .map(([id, name]) => {
        const mine = open.filter(j => j.owner.id === id)
        const session = board.sessions.find(s => s.id === id)
        const aside = mine.filter(j => !j.current && (j.setAside || j.stage !== 'intake')).sort(jobOrder)
        const intake = mine.filter(j => !j.current && !j.setAside && j.stage === 'intake').sort(jobOrder)
        return { id, name, cleared: session ? session.cleared : null,
          current: mine.filter(j => j.current), aside, intake, folded: [...aside, ...intake],
          done: done.filter(j => j.owner.id === id) }
      })
  }

  const stageDots = (stage: string): { name: string; filled: boolean; now: boolean }[] => {
    const at = STAGES.indexOf(stage)
    return STAGES.map((name, i) => ({ name, filled: at >= 0 && i <= at, now: i === at }))
  }

  const jobProgress = (j: BoardJob): string => (j.plan ? `${j.stage} ${j.plan.done || 0}/${j.plan.total ?? '?'}` : j.stage)

  // A job's facts as one tag (sessions_jobs.fact_tags words them the same): only what its session's calls showed;
  // {} says so on an open job past intake (a closed one may predate facts; intake has none to show); older data with no
  // field: no tag.
  const jobFacts = (j: BoardJob): Tag | null => {
    const f = j.facts
    if (!f) return null
    const words: string[] = []
    if (f.committed) words.push(f.committed.count === 1 ? `committed ${f.committed.last}` : `committed ${f.committed.count}, last ${f.committed.last}`)
    if (f.pushed) words.push(`pushed ${f.pushed.ref}`)
    if (f.tested) words.push(`tests ${f.tested.result}`)
    return words.length ? { text: words.join(' · ') } : j.closedAt || j.stage === 'intake' ? null : { text: 'no facts yet' }
  }

  // After the dots: time in stage (closed: how and when), its facts, origin, its project (`p1 design`, `p1 (dropped)`: projects
  // spec P5), held and on what, the owner's grant (current job only), set aside, a wait. `warn`: drawn amber, it needs
  // you.
  const jobTags = (j: BoardJob, board: Board, now = Date.now()): Tag[] => {
    const ago = (iso: string | null): string => { const t = ms(iso); return Number.isFinite(t) ? span((now - t) / MIN) : '?' }
    const facts = jobFacts(j)
    const tags: Tag[] = [{ text: j.closedAt ? `${j.closedHow} ${ago(j.closedAt)} ago` : `${ago(j.stageAt)} in ${j.stage}` },
      ...(facts ? [facts] : []), { text: ORIGIN_WORDS[j.origin] || `from ${j.from || 'another session'}` }]
    if (j.project)
      tags.push({ text: `${j.project.handle}${j.project.closedHow ? ` (${j.project.closedHow})` : ''}${j.project.phase ? ` ${j.project.phase}` : ''}` })
    if (j.closedAt) return tags
    const waitsOn = (j.after || []).filter(a => a.open).map(a => a.handle)
    if (j.held && waitsOn.length) tags.push({ text: `held: after ${waitsOn.join(', ')}` })
    const s = j.current ? board.sessions.find(x => x.id === j.owner.id) : null
    if (s && holdsClearance(s)) tags.push({ text: `cleared ${s.cleared.left} of ${s.cleared.count}` })
    if (!j.current && j.setAside) tags.push({ text: 'set aside' })
    const stuck = (board.stuck ?? []).find(w => w.session === j.owner.id && w.jobs.includes(j.id))
    if (stuck) tags.push({ text: unpickedText(stuck), warn: stuck.needsYou })
    if (j.waiting) tags.push({ text: `waiting on ${j.waiting}`, warn: j.waiting === 'you' })
    return tags
  }

  const currentJobOf = (board: Board, id: string | null): JobRef | null => {
    const j = id ? openJobs(board).find(x => x.current && x.owner.id === id) : null
    return j ? { handle: j.handle, stage: j.stage } : null
  }
  // The words before a Needs you question that name the session's current job (J35); a question that already says
  // it waits ("Waiting for permission.") gets the job alone (review P7).
  const needLead = (n: Need): string => (!n.job ? '' : /^(may be )?waiting\b/i.test(n.question || '') ? `${n.job.handle} at ${n.job.stage}: `
    : `${n.job.handle} at ${n.job.stage}, waiting on you: `)

  // ---- Projects (pure) --------------------------------------------------------------------------------------------

  const projectsOf = (board: Board | null | undefined): BoardProject[] => (board && Array.isArray(board.projects) ? board.projects : [])
  // After a project's name: done of counted with the percent, its phases' counts (unphased: other), its state, the
  // due date with why and the days left. sessions.py decided each (projects spec); a missing one is left out.
  const projectFacts = (p: BoardProject): string[] => {
    const facts: string[] = []
    if (Number.isInteger(p.percent)) facts.push(`${p.done}/${p.counted} ${p.percent}%`)
    const phases = p.phases || []
    if (phases.some(x => x.phase !== null)) facts.push(phases.map(x => `${x.phase ?? 'other'} ${x.done}/${x.counted}`).join(' · '))
    facts.push(p.state)
    if (p.due) {
      const left = p.daysLeft
      const days = left === null || !Number.isInteger(left) ? '' : left === 0 ? ' · due today' : left > 0 ? ` · ${left} d` : ` · ${-left} d late`
      facts.push(`due ${p.due}${p.dueWhy ? ` (${p.dueWhy})` : ''}${days}`)
    }
    return facts
  }
  // A project's row (j105 D10): its counts beside the name, the other facts under it; "no date" says nothing.
  // Nothing counted: no counts fact, every fact stays under the name.
  const projectRowFacts = (p: BoardProject): { counts: string; meta: string[] } => {
    const facts = projectFacts(p).filter(f => f !== 'no date')
    const counted = Number.isInteger(p.percent)
    return { counts: counted ? facts[0] : '', meta: counted ? facts.slice(1) : facts }
  }
  // First in a project's detail: who leads it.
  const projectLeadLine = (p: BoardProject): string => (p.lead ? `Lead: ${p.lead.name}` : 'No lead')
  // A project's documents folder (analysis and design spec), after the lead in its detail; null when unset or in a
  // board from before schema 6.
  const projectDocsLine = (p: BoardProject | null | undefined): string | null => (p && p.docs ? `Docs: ${p.docs}` : null)
  // Amber is the page's attention colour (R39): at risk and late. No red.
  const projectStateClass = (state: string): string => (state === 'at risk' || state === 'late' ? 'warn' : '')
  // A project's tasks on the board, by session in the Tasks order; each session's by handle.
  const projectTasks = (board: Board, p: BoardProject): { id: string; name: string; jobs: BoardJob[] }[] => {
    const mine = jobsOf(board).filter(j => j.project && j.project.handle === p.handle)
    return ownersOf(board, mine).map(([id, name]) => ({ id, name, jobs: mine.filter(j => j.owner.id === id).sort((a, b) => a.id - b.id) }))
  }

  // By session is the default (the user 2026-11-24); a viewer's kept 'stage' wins.
  const jobsViewOf = (chosen: unknown): 'session' | 'stage' => (chosen === 'stage' ? 'stage' : 'session')

  // A session's own next tasks (R41), a closed one's from its `notRunning` entry (board truth §8); every one (user:
  // hidden ones read as lost). Each with its job's handle (stage 4: `nextJobs`, aligned with `next`). Notes never
  // reach the page: sessions.py leaves them off the list (a task starting with None stays: review F2).
  const nextOf = (s: NextHolder): Item[] => {
    const lines = (s.status ? s.status.next : s.next) || []
    const ids = (s.status ? s.status.nextJobs : s.nextJobs) || []
    return lines.map((text, i) => ({ text, handle: Number.isInteger(ids[i]) ? `j${ids[i]}` : '' }))
  }
  // The filter box (j92): the sessions, closed sessions and jobs whose own words hold the text, any case; the board
  // itself for an empty filter. A session: its name, space, lines, next tasks, open and queued jobs. A job: its
  // title, handle or owner's name. Needs you and the header read the whole board.
  const filterBoard = (board: Board | null | undefined, query: string): Board | null | undefined => {
    const q = String(query || '').trim().toLowerCase()
    if (!q || !board) return board
    const has = (...words: unknown[]): boolean => words.some(w => typeof w === 'string' && w.toLowerCase().includes(q))
    const keepSession = (s: BoardSession): boolean => has(nameOf(s), s.space, s.status && s.status.doing, s.status && s.status.stuck,
      ...nextOf(s).map(n => n.text), ...(s.open || []).map(r => r.job), ...(s.queued || []).map(x => x.job))
    return { ...board,
      sessions: board.sessions.filter(keepSession),
      notRunning: (board.notRunning || []).filter(g => has(g.name, g.space, g.doing, ...nextOf(g).map(n => n.text))),
      jobs: jobsOf(board).filter(j => has(j.title, j.handle, j.owner && j.owner.name)) }
  }

  // What a session says it is doing, with its current job's handle (R48), or null.
  // A doing line that opens with its own handle ("j435 ...", "j4: ...") drops it: the handle span says it (j435).
  const doingOf = (status: { doing: string | null; currentJob?: number | null } | null | undefined): Item | null => {
    if (!status || !status.doing) return null
    if (!Number.isInteger(status.currentJob)) return { text: status.doing, handle: '' }
    const handle = `j${status.currentJob}`
    const rest = status.doing.replace(new RegExp(`^${handle}(?!\\d)\\s*[:\\-]?\\s*`, 'i'), '')
    return { text: rest || status.doing, handle }
  }
  // A task with its handle first (a next task, a doing line); none for null.
  const withHandle = (item: Item | null): Child[] => (item ? [item.handle ? h('span.handle', {}, item.handle) : null,
    item.handle ? ' ' : null, item.text] : [])
  const taskItem = (item: Item): HTMLElement => h('li', {}, ...withHandle(item))

  // ---- Jobs (drawn) ------------------------------------------------------------------------------------------------

  const expanded = new Set<number>() // job ids opened by a click, for this page's life
  const unfolded = new Set<string>() // folded parts the viewer opened: 'earlier', 'stage:intake', 'intake:<owner id>',
  // 'done:<owner id>'
  // Re-drawn, a section would lose the focused button: focus goes back to its match in `box()` (`data-focus`; review
  // F4, projects final review).
  const keepFocus = (doc: { activeElement: (Element & { dataset?: DOMStringMap }) | null },
    box: () => HTMLElement | null, draw: () => void): void => {
    const was = doc.activeElement && doc.activeElement.dataset ? doc.activeElement.dataset.focus : null
    draw()
    const into = was && box()
    const again = into && [...into.querySelectorAll<HTMLElement>('[data-focus]')].find(x => x.dataset.focus === was)
    if (again) again.focus()
  }
  const redrawJobs = (): void => keepFocus(document, () => byId('jobs-body'), () => renderJobs(data && data.board))
  const toggleIn = <T,>(set: Set<T>, key: T): void => {
    if (set.has(key)) set.delete(key)
    else set.add(key)
    redrawJobs()
  }
  // A click on a name or a detail stays there: it must not fold the row.
  const keep = (e: Event): void => e.stopPropagation()

  const dotsOf = (stage: string): HTMLElement => h('span.dots', { role: 'img', 'aria-label': `stage ${stage}` },
    stageDots(stage).map(d => h(`i.dot${d.filled ? '.filled' : ''}${d.now ? '.now' : ''}`, { title: d.name })))

  const ownerOf = (j: BoardJob, board: Board): HTMLElement => {
    const s = board.sessions.find(x => x.id === j.owner.id)
    // sessionLink does not stop its click: the span keeps it from folding the row (review P10 checked).
    return withTerm(h('span.owner', { onclick: keep },
      s ? sessionLink(s.id, j.owner.name, s.name) : h('span.name', {}, j.owner.name)), termControl(board, j.owner.id))
  }

  const jobDetail = (j: BoardJob): HTMLElement => h('div.job-detail', { onclick: keep },
    j.text ? h('p.job-text', {}, j.text) : null,
    j.plan ? h('p.dim', {}, `plan ${j.plan.file}${j.plan.task ? `, task ${j.plan.task}` : ''}`) : null,
    h('ol.history', {}, (j.history || []).map(x => h('li', {},
      h('span.muted', {}, `${Number.isFinite(ms(x.at)) ? dateClockOf(ms(x.at)) : '?'} `),
      x.stage, h('span.muted', {}, ` by ${x.by}`), x.note ? ` ${x.note}` : ''))))

  // One job. The row toggles its text and history; the title is the keyboard's way to it.
  const jobRow = (j: BoardJob, board: Board, showOwner = true): HTMLElement => {
    const open = expanded.has(j.id)
    const tone = j.closedAt ? '.closed' : j.waiting === 'you' ? '.needs' : j.current ? '.current'
      : j.setAside ? '.aside' : j.stage === 'intake' ? '.intake' : ''
    return h(`li.row.job${tone}`, { onclick: () => toggleIn(expanded, j.id) },
      h('div.row-top', {}, h('span.handle', {}, j.handle), showOwner ? ownerOf(j, board) : null,
        h('span.state', {}, jobProgress(j))),
      h('button.job-title', { type: 'button', 'data-focus': `job:${j.id}`, 'aria-expanded': String(open), title: open ? 'Hide its text and history' : 'Show its text and history',
        onclick: e => { keep(e); toggleIn(expanded, j.id) } }, j.title || '(no title)'),
      h('div.meta', {}, dotsOf(j.stage), jobTags(j, board).map(t => h(t.warn ? 'span.warn' : 'span', {}, t.text))),
      open ? jobDetail(j) : null)
  }

  // A stage as a task group's title: sentence case; the done group holds today's only.
  const stageTitle = (stage: string): string => (stage === 'done' ? 'Done today' : stage.charAt(0).toUpperCase() + stage.slice(1))

  const foldedJobs = (key: string, title: string, jobs: BoardJob[], board: Board, showOwner = true): HTMLElement => {
    const open = unfolded.has(key) || filterText.trim() !== '' // a filter's matches are never behind a fold
    return h('div.group.job-fold', {},
      h('h3.group-title', {}, h('button.ctl.fold', { type: 'button', 'aria-expanded': String(open),
        'data-focus': `fold:${key}`, onclick: () => toggleIn(unfolded, key) }, foldMark(open)), ' ', title, ' ', h('span.count', {}, String(jobs.length))),
      open ? h('ul.job-rows', {}, jobs.map(j => jobRow(j, board, showOwner))) : null)
  }

  const stageGroups = (board: Board): HTMLElement[] => jobsByStage(board).map(g => g.folded ? foldedJobs(`stage:${g.stage}`, stageTitle(g.stage), g.jobs, board)
    : h('div.group.job-group', {},
      h('h3.group-title', {}, stageTitle(g.stage), ' ', h('span.count', {}, String(g.jobs.length))),
      h('ul.job-rows', {}, g.jobs.map(j => jobRow(j, board)))))

  const sessionGroups = (board: Board): HTMLElement[] => jobsBySession(board).map(g => {
    const s = board.sessions.find(x => x.id === g.id)
    return h('div.group.job-group', {},
      h('h3.group-title', {}, withTerm(s ? sessionLink(s.id, g.name, s.name) : h('span.name', {}, g.name), termControl(board, g.id)),
        ' ', h('span.count', {}, String(g.current.length + g.aside.length + g.intake.length)),
        g.cleared && g.cleared.left > 0 ? h('span', {}, ` cleared ${g.cleared.left} of ${g.cleared.count}`) : null),
      g.current.length ? h('ul.job-rows', {}, g.current.map(j => jobRow(j, board, false))) : null,
      g.folded.length ? foldedJobs(`queued:${g.id}`, 'Queued', g.folded, board, false) : null,
      g.done.length ? foldedJobs(`done:${g.id}`, 'Done today', g.done, board, false) : null)
  })

  const renderJobs = (whole: Board | null | undefined): void => {
    const body = byId('jobs-body')
    if (!body) return // an older index.html, for the one poll while the mod copies the page's files (install)
    const board = filterBoard(whole, filterText)
    const open = openJobs(board)
    fill(byId('jobs-title'), 'Tasks', open.length ? h('span.count', {}, ` ${open.length}`) : null)
    if (!board) return fill(body)
    const view = jobsViewOf(jobsView.read())
    const switcher = h('div.view-switch', {}, 'Group by ', ['session', 'stage'].map(choice => h('button.ctl', {
      type: 'button', 'aria-pressed': String(view === choice),
      title: choice === 'stage' ? 'Group tasks by stage' : 'Group tasks by session',
      'data-focus': `view:${choice}`, onclick: () => { jobsView.write(choice); redrawJobs() } }, choice)))
    const groups = view === 'session' ? sessionGroups(board) : stageGroups(board)
    const earlier = earlierJobs(board)
    fill(body, switcher, groups.length ? h('div.job-groups', {}, groups) : h('p.nothing', {}, 'No open tasks.'),
      earlier.length ? foldedJobs('earlier', 'Earlier', earlier, board) : null)
  }

  // ---- Projects (drawn) ------------------------------------------------------------------------------------------

  // Projects a viewer opened, kept like the session rows (projectsOpenKept); ids gone from the board drop at the next
  // toggle.
  const readProjectsOpen = (): Set<number> => {
    try {
      return new Set(JSON.parse(projectsOpenKept.read() || '[]'))
    } catch {
      return new Set()
    }
  }
  const toggleProject = (id: number): void => {
    const board = data && data.board
    const open = new Set([...readProjectsOpen()].filter(x => projectsOf(board).some(p => p.id === x)))
    if (open.has(id)) open.delete(id)
    else open.add(id)
    projectsOpenKept.write(JSON.stringify([...open]))
    keepFocus(document, () => byId('projects-rows'), () => renderProjects(board))
  }

  const projectTaskRow = (j: BoardJob, board: Board): HTMLElement => h(`li.row.job${j.closedAt ? '.closed' : ''}`, {},
    h('div.row-top', {}, h('span.handle', {}, j.handle), h('span.name', {}, j.title || '(no title)'), h('span.state', {}, jobProgress(j))),
    h('div.meta', {}, jobTags(j, board).map(t => h(t.warn ? 'span.warn' : 'span', {}, t.text))))

  // An open project: its tasks by session, held ones tagged, then its history.
  const projectDetail = (p: BoardProject, board: Board): HTMLElement => h('div.job-detail', { onclick: keep },
    h('div.muted', {}, projectLeadLine(p)),
    projectDocsLine(p) ? h('div.muted', {}, projectDocsLine(p)) : null,
    projectTasks(board, p).map(g => h('div.group', {}, h('h3.group-title', {}, g.name, ' ', h('span.count', {}, String(g.jobs.length))),
      h('ul.job-rows', {}, g.jobs.map(j => projectTaskRow(j, board))))),
    (p.history || []).length ? h('ol.history', {}, p.history.map(x => h('li', {},
      h('span.muted', {}, `${Number.isFinite(ms(x.at)) ? dateClockOf(ms(x.at)) : '?'} `), x.change, h('span.muted', {}, ` by ${x.by}`)))) : null)

  const projectRow = (p: BoardProject, board: Board): HTMLElement => {
    const open = readProjectsOpen().has(p.id)
    const tone = projectStateClass(p.state)
    const { counts, meta } = projectRowFacts(p)
    return h(`li.row.project${p.closedAt ? '.closed' : ''}`, { onclick: () => toggleProject(p.id) },
      h('div.row-top', {}, h('span.handle', {}, p.handle),
        h('button.job-title', { type: 'button', 'data-focus': `project:${p.id}`, 'aria-expanded': String(open),
          title: open ? 'Hide its tasks and history' : 'Show its tasks and history',
          onclick: e => { keep(e); toggleProject(p.id) } }, p.name),
        counts ? h('span.state', {}, counts) : null),
      meta.length ? h('div.meta', {}, meta.map(f => h(f === p.state && tone ? `span.${tone}` : 'span', {}, f))) : null,
      open ? projectDetail(p, board) : null)
  }

  // Under Tasks, in its section (j105 D10); shown only when the board has a project (projects spec: no project,
  // nothing new).
  const renderProjects = (board: Board | null | undefined): void => {
    const box = byId('projects')
    if (!box) return // an older index.html, for the one poll while the mod copies the page's files
    const list = projectsOf(board)
    box.hidden = list.length === 0
    fill(byId('projects-title'), 'Projects', list.length ? h('span.count', {}, ` ${list.length}`) : null)
    fill(byId('projects-rows'), board ? list.map(p => projectRow(p, board)) : [])
  }

  // ---- Sessions ----------------------------------------------------------------------------------------------------

  let terminalIds = new Set<string>() // sessions with a terminal open in this window, as the extension reports them

  // The running session or coordinator a term beside this id would open; null for a closed one or none.
  const termTarget = (board: Board | null | undefined, id: string | null): { id: string; name: string } | null => {
    if (!board || !id) return null
    const s = board.sessions.find(x => x.id === id)
    if (s) return { id: s.id, name: nameOf(s) }
    const co = board.coordinator
    return co && co.running && co.id === id ? { id: co.id, name: co.name || 'coordinator' } : null
  }

  // The side bar's term, beside a running session's name wherever it appears (user, 2026-10-14: no scrolling to
  // Sessions): the extension brings the session's Claude tab forward and opens or shows its terminal in its project
  // folder. Accent-filled while that terminal is open. Inside a clickable row, the click stays the button's.
  const termControl = (board: Board | null | undefined, id: string | null): HTMLElement | null => {
    const s = vscode ? termTarget(board, id) : null
    if (!s) return null
    const open = terminalIds.has(s.id)
    return h(`button.ctl.term${open ? '.open' : ''}`, { type: 'button',
      title: open ? `Show ${s.name} and its terminal` : `Show ${s.name} and open a terminal in its project folder`,
      onclick: e => { e.stopPropagation(); vscode?.postMessage({ type: 'terminal', id: s.id }) },
      onkeydown: e => e.stopPropagation() }, 'term')
  }
  // The coordinator's row (j363, the user 2026-10-20: they run commands in its window): first in Sessions, in a group of its
  // own, counted in nothing (sessions.py leaves it out of `sessions` and of the day's working). Null with no coordinator
  // or when the filter leaves it out.
  const coordinatorEntry = (board: Board | null | undefined, query = ''): { id: string; name: string; state: { text: string; tone: string } } | null => {
    const co = board && board.coordinator
    if (!co) return null
    const name = co.name || 'coordinator'
    const q = String(query || '').trim().toLowerCase()
    if (q && !name.toLowerCase().includes(q) && !'coordinator'.includes(q)) return null
    const state = !co.running ? { text: 'not running', tone: 'warn' }
      : co.state === 'waiting' ? { text: 'waiting for you', tone: 'warn' }
        : co.state === 'busy' ? { text: 'busy', tone: 'on' } : { text: co.state || 'idle', tone: '' }
    return { id: co.id, name, state }
  }
  const coordinatorRow = (board: Board, query: string): HTMLElement | null => {
    const co = coordinatorEntry(board, query)
    if (!co) return null
    return h('div.group.honorary', {},
      h('h3.group-title', { title: "Never counted toward the day's sessions at once" }, 'Coordinator'),
      h('ul.group-rows', {}, h('li.row.coordinator', { id: `row-${co.id}` },
        h('div.row-top.wraps', {}, sessionLink(co.id, co.name),
          h(`span.state${co.state.tone ? `.${co.state.tone}` : ''}`, {}, co.state.text),
          fableMarkSpan(board.coordinator && board.coordinator.fableMark), termControl(board, co.id)))))
  }

  // A name and its term as one item of the row, so the row lays out as it did with the name alone.
  const withTerm = (name: HTMLElement, term: HTMLElement | null): HTMLElement => (term ? h('span.who', {}, name, term) : name)

  // The status line's age on a row: amber when the session worked past it (`stale`, board truth §4), muted from two
  // hours otherwise.
  const statusAge = (status: BoardStatus | null, board: Board): { text: string; warn: boolean } | null => {
    const age = status ? since(status.ageMinutes, board) : null
    if (age === null || !status) return null
    if (status.stale) return { text: `status ${span(age)} old: may be out of date`, warn: true }
    return age >= 120 ? { text: `status ${span(age)} old`, warn: false } : null
  }

  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
  const dateClockOf = (t: number): string => `${new Date(t).getDate()} ${MONTHS[new Date(t).getMonth()]} ${clockOf(t)}`

  // Claude tabs never typed into (board truth §6): no rows, one quiet line; null when none.
  const emptyTabsLine = (board: Board | null | undefined): string | null => {
    const tabs = (board && board.emptyTabs) || []
    if (!tabs.length) return null
    const one = tabs.length === 1
    const oldest = Math.min(...tabs.map(t => ms(t.openedAt)).filter(Number.isFinite))
    const when = !Number.isFinite(oldest) ? ' yet' : one ? ` since ${dateClockOf(oldest)}` : `, the oldest since ${dateClockOf(oldest)}`
    return `${tabs.length} empty Claude tab${one ? '' : 's'} (nothing typed${when}): use or close ${one ? 'it' : 'them'} in VS Code`
  }

  // j55: a parked session's line (as the board's text row): why, by whom, since, until. null: not parked (absent in
  // data from an older sessions.py, or null).
  const parkText = (s: BoardSession): string | null => {
    const park = s.park
    if (park == null) return null
    const until = park.until != null ? `, until ${clockOf(ms(park.until))}` : ''
    return `${park.reason} (by ${park.by} since ${clockOf(ms(park.since))}${until})`
  }

  // A folded session row's counts, on its top line (j92): parked, its grant, requests, queued work, commands to run.
  const foldedCounts = (s: BoardSession): string[] => [
    ...(s.park != null ? ['parked'] : []),
    ...(s.cleared ? [`${s.cleared.left} of ${s.cleared.count} cleared`] : []),
    ...(s.open && s.open.length ? [`${s.open.length} open`] : []),
    ...(s.queued && s.queued.length ? [`${s.queued.length} queued`] : []),
    ...(openAsksOf(s).length ? [`${openAsksOf(s).length} to run`] : []), // review M3: answered: not the user's
    ...(s.ready ? [`${s.ready} ready`] : []), // j161: work advance could grant now (sessions.py counts it)
  ]
  // j161: running, nothing queued, idle long enough (sessions.py canClose; no TS copy of its rule): a quiet mark.
  const canCloseMark = (s: BoardSession): { text: string; title: string } | null => s.canClose
    ? { text: 'can close', title: 'Nothing queued and idle a while: you may close its tab; it stays on the graph.' } : null
  // j161 Part 3: in VS Code a close button (the extension checks again, then closes its one Claude tab); a browser has
  // no tab to close: the mark only.
  const closeControl = (s: BoardSession, inVsCode: boolean): { kind: 'button' | 'mark'; text: string; title: string } | null => {
    const mark = canCloseMark(s)
    if (!mark) return null
    return inVsCode
      ? { kind: 'button', text: 'close', title: 'Close its Claude tab: nothing queued and idle a while (checked again first); it stays on the graph.' }
      : { kind: 'mark', ...mark }
  }
  const canCloseSpan = (s: BoardSession): HTMLElement | null => {
    const control = closeControl(s, Boolean(vscode))
    if (!control) return null
    return control.kind === 'button'
      ? h('button.ctl.close', { type: 'button', title: control.title,
        onclick: e => { e.stopPropagation(); vscode?.postMessage({ type: 'close', id: s.id }) },
        onkeydown: e => e.stopPropagation() }, control.text)
      : h('span.dim', { title: control.title }, control.text)
  }

  // `showSpace`: the activity view on a board with spaces tags each row with its space, first on the meta line: beside
  // the name it cost the name its last letters at side-bar width. A one-line asleep row carries none.
  const sessionRow = (s: BoardSession, board: Board, changed: Set<string>, showSpace = false): HTMLElement => {
    const kind = kindOf(s)
    const st = stateText(s, board)
    const sleeping = asleep(s, board) && !needsYou(s)
    const folded = !sleeping && !openRows.has(s.id)
    const park = parkText(s)
    const classes = `li.row.${kind}${sleeping ? '.asleep' : ''}${needsYou(s) ? '.needs' : ''}${changed.has(s.id) ? '.changed' : ''}${folded ? '.folded' : ''}${park !== null ? '.parked' : ''}`
    const state = h(`span.state${st.tone ? `.${st.tone}` : ''}`, { title: s.unverified ? 'Its process could not be checked' : null }, st.text)
    // The name is never cut (j373, user 2026-10-20: at side-bar width it went first): its own line, the controls below;
    // an asleep row stays one line while it fits and wraps the rest below the name when it does not.
    if (sleeping)
      return h(classes, { id: `row-${s.id}`, title: s.status ? s.status.doing : '' },
        h('div.row-top.wraps', {}, sessionLink(s.id, nameOf(s), s.name),
          park !== null ? h('span.counts', { title: park }, 'parked') : null, state, canCloseSpan(s), termControl(board, s.id)))
    const counts = folded ? foldedCounts(s) : []
    const fold = h('button.ctl.fold', { type: 'button', 'aria-expanded': String(!folded),
      title: folded ? 'Show all of it' : 'Fold it to a few lines', onclick: e => { e.stopPropagation(); toggleRow(s.id) } },
      foldMark(!folded))
    const top = [h('div.row-name', {}, sessionLink(s.id, nameOf(s), s.name)),
      h('div.row-top', {}, fold, counts.length ? h('span.counts', {}, counts.join(' · ')) : null, state, canCloseSpan(s),
        termControl(board, s.id))]

    const status = s.status
    const meta: (string | HTMLElement)[] = []
    if (showSpace && s.space) meta.push(h('span.space-tag', {}, s.space))
    const fableMark = fableMarkSpan(s.fableMark)
    if (fableMark) meta.push(fableMark)
    if (s.cleared) {
      const pips: HTMLElement[] = []
      for (let i = 0; i < Math.min(s.cleared.count, 12); i++) pips.push(h(`i.pip${i < s.cleared.left ? '.left' : ''}`))
      meta.push(h('span', { title: s.cleared.tasks || null }, h('span.pips', { 'aria-hidden': 'true' }, pips),
        `${s.cleared.left} of ${s.cleared.count} cleared`, stuckMark(stuckOf(board, s.id, 'cleared'))))
    }
    if (s.open && s.open.length)
      meta.push(h('span', { title: s.open.map(r => `${r.from}: ${r.job}`).join('\n') }, `${s.open.length} open`,
        stuckMark(stuckOf(board, s.id, 'handover'))))
    if (s.queued && s.queued.length)
      meta.push(h('span', { title: s.queued.map(q => `j${q.id}: ${q.job}`).join('\n') }, `${s.queued.length} queued`))
    if (openAsksOf(s).length) meta.push(h('span.warn', { title: openAsksOf(s).map(a => a.run).join('\n') }, `${openAsksOf(s).length} to run`)) // review M3
    if (s.ready) meta.push(`${s.ready} ready`)
    if (s.waitsOn && !waitSaidByStuck(status, s.waitsOn))
      meta.push(h('span', { title: s.waitsOn.job }, `waits on ${s.waitsOn.name}`, stuckMark(stuckOf(board, s.id, 'wait')))) // else the stuck line says it
    if (s.releasedAt) meta.push(`released ${clockOf(ms(s.releasedAt))}`)
    const age = statusAge(status, board)
    if (age) meta.push(age.warn ? h('span.warn', {}, age.text) : age.text)

    // A click on the row, not on its buttons, folds or unfolds it.
    const onclick = (e: UiEvent): void => { if (!(e.target.closest && e.target.closest('button, a, input'))) toggleRow(s.id) }
    return h(classes, { id: `row-${s.id}`, onclick }, ...top,
      h('div.row-body', {},
        park !== null ? h('p.parked', {}, h('span.dim', {}, 'Parked: '), park) : null,
        s.state === 'waiting' ? h('p.question', {}, h('span.dim', {}, 'Waiting for: '), s.waitingFor || 'your answer in its window') : null,
        status && status.stuck ? h('p.question', {}, h('span.dim', {}, stuckLabel(status)), status.stuck) : null,
        doingOf(status) ? h('p.doing', {}, ...withHandle(doingOf(status))) : null,
        nextOf(s).length ? h('ol.steps', {}, nextOf(s).map(taskItem)) : null),
      !folded && meta.length ? h('div.meta', {}, meta) : null)
  }

  // The filter box's text (j92): Jobs and Sessions draw the board filterBoard leaves; Esc clears it.
  let filterText = ''

  // Sessions under their spaces, in the agreement's order, then those in none (a session whose space is not listed
  // goes there too, never dropped); null when the board has no spaces: the kind groups and #gone stand as before.
  const spaceGroups = (board: Board | null | undefined): SpaceGroup[] | null => {
    const spaces = (board && board.spaces) || []
    if (!board || !spaces.length) return null
    const list = sorted(board)
    const gone = (board && board.notRunning) || []
    const named = new Set(spaces.map(sp => sp.name))
    const group = (name: string, purpose: string, holds: (space: string | null | undefined) => boolean): SpaceGroup => {
      const running = list.filter(s => holds(s.space))
      return { name, purpose, running, gone: gone.filter(g => holds(g.space)), needs: running.filter(needsYou).length }
    }
    return [...spaces.map(sp => group(sp.name, sp.purpose, space => space === sp.name)),
      group('No space', '', space => !space || !named.has(space))].filter(g => g.running.length || g.gone.length)
  }

  // How the Sessions list is drawn: by activity (the kind groups) unless the viewer chose space and the board has
  // spaces. User, 2026-10-14: space groups split the list in a way that read worse, so activity is the default.
  const boardView = (board: Board | null | undefined, chosen: unknown): 'space' | 'activity' => chosen === 'space' && spaceGroups(board) ? 'space' : 'activity'

  // A viewer's choice kept across reloads: in the side bar the webview's own state (`field`, beside the others), in a
  // browser its storage (`key`); for this page's life alone when storage is refused (a private window).
  const keptChoice = (field: string, key: string,
    host: { vscode: VsCodeApi | null; storage: () => Storage } = { vscode, storage: () => localStorage }): Kept => {
    let here: string | undefined
    return {
      read: () => {
        try {
          // The webview's saved state or the browser's storage: strings this page wrote.
          return (host.vscode ? (host.vscode.getState() || {})[field] as string | undefined : host.storage().getItem(key)) || here
        } catch {
          return here
        }
      },
      write: (value: string): void => {
        here = value
        try {
          if (host.vscode) host.vscode.setState({ ...(host.vscode.getState() || {}), [field]: value })
          else host.storage().setItem(key, value)
        } catch {
          // Storage refused: `here` keeps the choice until the page closes.
        }
      },
    }
  }
  const sessionsView = keptChoice('view', 'claude-board-view')
  const jobsView = keptChoice('jobsView', 'claude-board-jobs-view')
  const projectsOpenKept = keptChoice('projectsOpen', 'claude-board-projects-open')

  // Session rows a viewer unfolded (j92, user 2026-10-15: rows fold to a few lines by default), kept like the views;
  // read once a drawing. Ids of sessions gone from the board drop at the next toggle.
  const openRowsKept = keptChoice('openRows', 'claude-board-open-rows')
  const readOpenRows = (): Set<string> => {
    try {
      return new Set(JSON.parse(openRowsKept.read() || '[]'))
    } catch {
      return new Set()
    }
  }
  let openRows = new Set<string>()
  const toggleRow = (id: string): void => {
    const board = data && data.board
    const open = new Set([...readOpenRows()].filter(x => board && board.sessions.some(s => s.id === x)))
    if (open.has(id)) open.delete(id)
    else open.add(id)
    openRowsKept.write(JSON.stringify([...open]))
    renderSessions(board, new Set())
  }

  // Needs-you groups a viewer opened or shut (T2), kept like the rows; keys of groups gone drop at the next toggle.
  const needsOpenKept = keptChoice('needsOpen', 'claude-board-needs-open')
  const readNeedsOpen = (): Record<string, NeedChoice> => {
    try {
      const chosen: unknown = JSON.parse(needsOpenKept.read() || '{}')
      if (!chosen || typeof chosen !== 'object') return {}
      // Only well-formed choices: storage this page wrote, an older shape dropped.
      return Object.fromEntries(Object.entries(chosen as Record<string, Partial<NeedChoice> | null>)
        .filter(([, c]) => c && typeof c.open === 'boolean' && Array.isArray(c.now))) as Record<string, NeedChoice>
    } catch {
      return {}
    }
  }
  const writeNeedsOpen = (chosen: Record<string, NeedChoice>): void => needsOpenKept.write(JSON.stringify(chosen))
  const toggleNeedGroup = (group: NeedGroup): void => {
    const board = data && data.board
    const needs = board ? needsOf(board) : []
    writeNeedsOpen(needGroupToggled(readNeedsOpen(), group))
    keepFocus(document, () => byId('needs-rows'), () => renderNeeds(board || null, needs, new Set()))
  }

  // A folded space, per viewer: the side bar's own state, the browser's storage. DOM-side, so untested; foldKey is.
  const FOLD_KEY = 'claude-board-folded'
  const foldKey = (board: Board, name: string): string => `${board.project}|${name}`
  const readFolded = (): Set<string> => {
    try {
      return new Set(vscode ? (vscode.getState() || {}).folded || [] : JSON.parse(localStorage.getItem(FOLD_KEY) || '[]'))
    } catch {
      return new Set()
    }
  }
  const writeFolded = (folded: Set<string>): void => {
    try {
      if (vscode) vscode.setState({ ...(vscode.getState() || {}), folded: [...folded] })
      else localStorage.setItem(FOLD_KEY, JSON.stringify([...folded]))
    } catch {
      // Storage refused (a private window): folding still works until the page closes.
    }
  }

  // A closed session: its name, reopen in the side bar, what it holds. `tag` is plain `li` in the Not running list
  // (its markup as before spaces), `li.row.gone` inside a space.
  // The Not running fold's summary (j105 D9); none closed: no text, and the fold is hidden. `holding`: how many hold
  // open or queued work, so the shut fold says what waits inside it (D8).
  const goneSummary = (count: number, holding: number): string =>
    count > 0 ? `Not running ${count}${holding > 0 ? `, ${holding} ${holding === 1 ? 'holds' : 'hold'} work` : ''}` : ''
  // A closed session whose transcript is gone (j157): nothing to reopen; the marker says why and the way out.
  const goneMark = (g: BoardGone): { text: string; title: string } | null => g.transcriptGone
    ? { text: 'transcript gone',
        title: `Its conversation file is gone: sessions.py recover-prompt "${g.name || String(g.id).slice(0, 8)}" rebuilds a starting prompt, or forget it.` }
    : null
  const goneRow = (g: BoardGone, tag = 'li'): HTMLElement => { const mark = goneMark(g); return h(tag, {}, h('span.name', {}, g.name || `(no name) ${String(g.id).slice(0, 8)}`),
    mark ? h('span.dim', { title: mark.title }, ` ${mark.text} `) : null,
    vscode && !mark ? h('button.ctl.reopen', { type: 'button', title: 'Open it in a Claude tab, if it runs nowhere',
      onclick: () => vscode.postMessage({ type: 'reopen', id: g.id }) }, 'reopen') : null,
    g.open ? h('span.warn', {}, `${g.open} open `) : null,
    g.queued ? h('span.warn', {}, `${g.queued} queued `) : null,
    ...withHandle(doingOf({ doing: g.doing, currentJob: g.currentJob })),
    nextOf(g).length ? h('ol.steps', {}, nextOf(g).map(taskItem)) : null) }

  const spaceGroup = (g: SpaceGroup, board: Board, changed: Set<string>): HTMLElement => {
    const key = foldKey(board, g.name)
    const open = !readFolded().has(key)
    const toggle = () => {
      const folded = readFolded()
      if (open) folded.add(key)
      else folded.delete(key)
      writeFolded(folded)
      renderSessions(data && data.board, new Set())
    }
    return h('div.group.space', {},
      h('h3.group-title', { title: g.purpose || '' },
        h('button.ctl.fold', { type: 'button', 'aria-expanded': String(open), title: open ? 'Fold this space' : 'Unfold this space',
          onclick: toggle }, foldMark(open)), ' ', g.name, ' ', h('span.count', {}, String(g.running.length)),
        g.needs ? h('span.warn', {}, ` ${g.needs} need${g.needs === 1 ? 's' : ''} you`) : null),
      open ? h('ul.group-rows', {}, [...g.running.map(s => sessionRow(s, board, changed)), ...g.gone.map(x => goneRow(x, 'li.row.gone'))]) : null)
  }

  // The two views as a pair of switches; drawn only when the board has spaces.
  const viewSwitch = (view: string): HTMLElement => h('div.view-switch', {}, 'Group by ',
    ['activity', 'space'].map(choice => h('button.ctl', { type: 'button', 'aria-pressed': String(view === choice),
      title: choice === 'activity' ? 'Group sessions by what they are doing' : 'Group sessions by space',
      onclick: () => {
        sessionsView.write(choice)
        renderSessions(data && data.board, new Set())
        renderSide(data && data.board)
      } }, choice)))

  const renderSessions = (whole: Board | null | undefined, changed: Set<string>): void => {
    const groups = byId('groups')
    if (!whole) return fill(groups)
    openRows = readOpenRows()
    const board = filterBoard(whole, filterText)
    if (!board) return fill(groups) // never: a board filtered is a board
    const none = filterText.trim() ? `Nothing here matches "${filterText.trim()}".` : 'No session is running.'
    const bySpace = spaceGroups(board)
    const view = boardView(board, sessionsView.read())
    const switcher = bySpace ? viewSwitch(view) : null
    const tabs = emptyTabsLine(board)
    const quiet = tabs ? h('p.muted.empty-tabs', {}, tabs) : null
    const co = coordinatorRow(whole, filterText)
    if (view === 'space' && bySpace)
      return fill(groups, switcher, co, bySpace.length ? bySpace.map(g => spaceGroup(g, board, changed)) : h('p.nothing', {}, none), quiet)
    const list = sorted(board)
    const out: HTMLElement[] = []
    for (const group of GROUPS) {
      const members = list.filter(s => kindOf(s) === group.kind)
      if (!members.length) continue
      out.push(h('div.group', {},
        h('h3.group-title', {}, group.title, ' ', h('span.count', {}, String(members.length))),
        h('ul.group-rows', {}, members.map(s => sessionRow(s, board, changed, Boolean(bySpace))))))
    }
    fill(groups, switcher, co, out.length ? out : h('p.nothing', {}, none), quiet)
  }

  // What a session is doing, as one string: a change in it flashes the row when new data comes.
  const signatures = (board: Board): Map<string, string> =>
    new Map(board.sessions.map(s => [s.id, JSON.stringify([s.state, s.isBusy, s.status && s.status.doing,
      s.status && s.status.stuck, s.cleared && s.cleared.left])]))

  // Sessions new or changed since `before`; none when there is no before (the first data shows no flashes).
  const changedIds = (before: Map<string, string> | null, after: Map<string, string>): Set<string> =>
    new Set(before ? [...after].filter(([id, sig]) => before.get(id) !== sig).map(([id]) => id) : [])

  // In the VS Code side bar a session opens its own tab (the extension checks it is open in this window first); on
  // the full page, where no click can reach VS Code safely, it shows the session's row.
  const openSession = (id: string, name: string | null): void => {
    if (vscode) vscode.postMessage({ type: 'open', id, name })
    else showRow(id)
  }
  // A closed column's click (j161): the side bar reopens it (the extension checks it runs nowhere); the page has no row.
  const reopenSession = (id: string): void => {
    if (vscode) vscode.postMessage({ type: 'reopen', id })
  }

  // `name`: what a click posts, the session's own name (null when it has none: the side bar then says why, board
  // truth §6); `label`: what the link shows.
  const sessionLink = (id: string | null, label: string, name: string | null = label): HTMLElement =>
    id ? h('button.name.link', { type: 'button', title: vscode ? `Open ${label}` : label, onclick: () => openSession(id, name) }, label)
      : h('span.name', {}, label)

  const showRow = (id: string): void => {
    const row = byId(`row-${id}`)
    if (!row) return
    row.scrollIntoView({ behavior: still ? 'auto' : 'smooth', block: 'center' })
    row.classList.remove('unflash')
    row.classList.add('flash')
    setTimeout(() => { row.classList.remove('flash'); row.classList.add('unflash') }, 600)
  }

  // ---- Heartbeat and not running -------------------------------------------------------------------------------------

  const renderSide = (board: Board | null | undefined): void => {
    const mod = data && data.mod
    const facts: HTMLElement[] = []
    if (mod) {
      if (mod.lastWake)
        facts.push(h('dt', {}, 'Last wake'), h('dd', {}, clockOf(ms(mod.lastWake.at)), h('br'),
          h('span.muted', {}, mod.lastWake.reasons.join('; '))))
      else facts.push(h('dt', {}, 'Last wake'), h('dd.muted', {}, 'None since the mod loaded.'))
    }
    // The wake hold and a failed read: the header's #trouble (troubleLines), never behind this fold.
    const systemTitleEl = document.getElementById('system-title') // an older index.html has none
    if (systemTitleEl) systemTitleEl.textContent = systemTitle(board && board.tests)
    fill(byId('mod'), h('dt', {}, 'Updated'), h('dd', { id: 'updated' }), h('dt', {}, 'Next beat'),
      h('dd', { id: 'next-beat' }), facts)

    const lines = (mod && mod.log) || []
    fill(byId('log'), lines.length
      ? [...lines].reverse().map(line => {
          const at = line.indexOf(' ')
          const t = ms(line.slice(0, at))
          return h('li', {}, Number.isFinite(t) ? h('time', {}, secondsClockOf(t)) : null, Number.isFinite(t) ? line.slice(at + 1) : line)
        })
      : h('li', {}, 'Nothing logged since the mod loaded.'))
    const summary = byId('log-box').querySelector('summary')
    if (summary) summary.textContent = `Mod log (${lines.length})`

    // In the side bar, reopen opens a closed session's conversation in a Claude tab: the extension asks
    // sessions.py state first, and opens nothing for a session running anywhere. In the space view, each closed
    // session sits in its own space instead (spec §3). A fold at the foot of Sessions, hidden with none (j105 D9).
    const gone = (board && board.notRunning) || []
    const inSpaces = Boolean(board && boardView(board, sessionsView.read()) === 'space')
    const goneBox = document.getElementById('gone-box') // an older index.html has none
    if (goneBox) goneBox.hidden = inSpaces || gone.length === 0
    byId('gone-title').textContent = goneSummary(gone.length, gone.filter(g => g.open || g.queued).length)
    fill(byId('gone'), inSpaces ? [] : gone.map(g => goneRow(g)))
  }

  // ---- Live parts: the clock, the heartbeat, the data's age -----------------------------------------------------------

  // The footer (j105): the alarm and what to check while the data is stale; nothing while it is fresh (the time is
  // under System, Updated) or missing (the notice says it).
  const footLines = (hasData: boolean, stale: boolean, minutes: number | null): { flag: string; text: string } | null =>
    hasData && stale
      ? { flag: minutes === null ? 'No data yet' : `No update for ${span(minutes)}`,
          text: 'The coordinator mod writes this at least every two minutes from the coordinator’s session. ' +
            'Check that the session is open and the mod is enabled.' }
      : null

  const live = (): void => {
    const now = Date.now()
    byId('clock').textContent = clockOf(now)
    const mod = data && data.mod
    const written = mod ? ms(mod.writtenAt) : NaN
    const next = mod ? ms(mod.nextTickAt) : NaN
    const { stale, minutes } = staleness(mod, now)
    const beat = byId('beat')
    beat.classList.toggle('stale', Boolean(data) && stale)
    byId('board').classList.toggle('stale', Boolean(data) && stale)
    // The alarm sits under the clock, where the eye goes; the footer below keeps the explanation.
    byId('stale-row').hidden = !(data && stale)
    if (data && stale) byId('stale-flag').textContent = minutes === null ? 'no data' : `no update ${span(minutes)}`
    if (Number.isFinite(written) && Number.isFinite(next) && next > written)
      byId('beat-fill').style.width = `${Math.min(100, ((now - written) / (next - written)) * 100)}%`

    const updated = byId('updated')
    if (updated) updated.textContent = Number.isFinite(written) ? `${secondsClockOf(written)}, ${seconds(now - written)} ago` : 'never'
    const nextBeat = byId('next-beat')
    if (nextBeat) nextBeat.textContent = !Number.isFinite(next) ? 'unknown' : next > now ? `in ${seconds(next - now)}` : 'due now'

    const foot = footLines(Boolean(data), stale, minutes)
    fill(byId('foot'), foot ? [h('span.stale', {}, foot.flag), h('br'), foot.text] : null)

    const needs = boardNeedsCount(data && data.board)
    const project = data && data.board ? data.board.projectName : 'Session'
    document.title = needs ? `(${needs}) needs you – ${project}` : `${project} board`
    setIcon(needs > 0 ? 'needs' : data && stale ? 'stale' : 'ok')
  }

  // The tab icon's colours: the page tokens of the theme showing (`read`: a token's value, any spacing). A token that
  // reads empty (no stylesheet yet): null, no icon; the page writes no colour of its own.
  const ICON_COLOURS: [key: 'ground' | 'mark' | 'needs' | 'stale', token: string][] =
    [['ground', '--scrim'], ['mark', '--accent'], ['needs', '--amber'], ['stale', '--red']]
  const iconColours = (read: (token: string) => string | null | undefined): Record<'ground' | 'mark' | 'needs' | 'stale', string> | null => {
    const out = { ground: '', mark: '', needs: '', stale: '' }
    for (const [key, token] of ICON_COLOURS) out[key] = (read(token) ?? '').trim()
    return Object.values(out).every(Boolean) ? out : null
  }

  let iconState: string | null = null
  const setIcon = (state: 'needs' | 'stale' | 'ok'): void => {
    if (state === iconState || vscode) return
    const colours = iconColours(name => getComputedStyle(document.documentElement).getPropertyValue(name))
    if (!colours) return // the state is not kept: the next tick draws it
    iconState = state
    const c = document.createElement('canvas')
    c.width = c.height = 32
    const g = c.getContext('2d')! // a new canvas always has a 2d context
    g.fillStyle = colours.ground
    g.fillRect(0, 0, 32, 32)
    g.fillStyle = colours.mark
    g.fillRect(3, 3, 12, 3); g.fillRect(3, 3, 3, 12) // top-left bracket
    g.fillRect(17, 26, 12, 3); g.fillRect(26, 17, 3, 12) // bottom-right bracket
    if (state !== 'ok') {
      g.fillStyle = state === 'needs' ? colours.needs : colours.stale
      g.beginPath(); g.arc(21, 11, 7, 0, Math.PI * 2); g.fill()
    }
    let link = document.querySelector('link[rel="icon"]')
    if (!link) { link = h('link', { rel: 'icon' }); document.head.append(link) }
    link.setAttribute('href', c.toDataURL('image/png'))
  }

  // ---- Rendering ---------------------------------------------------------------------------------------------------

  let seenSignatures: Map<string, string> | null = null // at the last new data
  let seenNeeds: Set<string> | null = null

  // `fresh`: new data, so flash what changed; a re-render of the same data (idle times moving on) flashes nothing.
  const render = (fresh?: boolean): void => {
    const board = data && data.board
    const root = byId('board')
    root.classList.toggle('no-data', !board)
    const needs = board ? needsOf(board) : []
    let changed = new Set<string>()
    let arrived = new Set<string>()
    if (fresh && board) {
      const now = signatures(board)
      changed = changedIds(seenSignatures, now)
      seenSignatures = now
      const keys = needs.map(needKey)
      const before = seenNeeds
      arrived = new Set(before ? keys.filter(k => !before.has(k)) : [])
      seenNeeds = new Set(keys)
    }
    const rise = !rendered && board && !still
    if (rise) root.classList.add('rising')
    renderHeader(board, needs)
    keepFocus(document, () => byId('needs-rows'), () => renderNeeds(board, needs, arrived))
    renderProjects(board)
    renderJobs(board)
    renderSessions(board, changed)
    renderSide(board)
    renderNotice(board)
    live()
    if (rise) {
      void root.offsetHeight // lay the empty columns out, so the rise has somewhere to start
      requestAnimationFrame(() => {
        root.classList.remove('rising')
        setTimeout(() => { for (const bar of bars.values()) bar.style.transitionDelay = '' }, 1500)
      })
    }
    if (board) rendered = true
  }

  const renderNotice = (board: Board | null | undefined): void => {
    const head = byId('head')
    const old = head.querySelector('.notice')
    if (old) old.remove()
    let notice = null
    if (!data)
      notice = h('p.notice', {}, h('b', {}, 'No data yet. '),
        'This page shows what the coordinator mod writes, at least every two minutes, from the session that holds the ' +
        'coordinator role. If this lasts, check that the mod is installed and the coordinator session is open.')
    // A failed read's error is said once, in #trouble (troubleLines); with the last board still showing, there alone.
    else if (!board && data.error)
      notice = h('p.notice', {}, h('b', {}, 'The board could not be read.'))
    if (notice) head.insertBefore(notice, byId('beat'))
  }

  // New data against the last: null to ignore it (a repeat, or not the board's data). A failed read keeps the last
  // board, so the page never goes blank.
  const merge = (prev: BoardData | null, received: unknown): BoardData | null => {
    if (!received || typeof received !== 'object' || !('mod' in received) || !received.mod) return null
    const next = received as BoardData // the mod's data file or the extension's post: board.ts's shape
    if (prev && next.mod.writtenAt === prev.mod.writtenAt) return null
    return !next.board && prev && prev.board ? { ...next, board: prev.board } : next
  }

  const accept = (next: unknown): void => {
    const merged = merge(data, next)
    if (!merged) return
    data = merged
    receivedAt = Date.now()
    render(true)
  }

  // Loaded by a test (vscode-board/test/page.test.js): hand over the pure parts and draw nothing.
  if (typeof module === 'object' && module.exports)
    module.exports = { themeForVsCode, browserTheme, span, needsYou, holdsClearance, kindOf, asleep, counts, sorted, heightOf, stateText, needsOf, needKey, askMarks, needsCount, boardNeedsCount, askSummaryText, needGroups, needCount, needWhenText, needGroupOpen, needGroupToggled, needChoicesKept, merge,
      doingOf,
      spaceGroups, boardView, foldKey,
      signatures, changedIds, usageAsOf, staleness, pace, dayLine, coordinatorLine, today, stepped, recentResults,
      accountPace, combinedPace, weekView, daysText, weekSuffix, accountRowText, gaugeFableText, fableMarkView, accountsTotalText, accountChoices, accountsNote, fiveHourShown, placesOf, agentBoxes, agentsText, agentsTotal, usageItems, readoutWords, placeWhy,
      stuckKind, stuckLabel, paceText, statusAge, emptyTabsLine, weekDaysOf, waitSaidByStuck, termTarget, coordinatorEntry, totalChoices, coordinatorBar, needOpens, fillOf, columnOf, GRAPH_COLD, GRAPH_FLOOR, closedColumns, openMeText, canCloseMark, closeControl,
      jobsByStage, jobsBySession, doneToday, earlierJobs, stageDots, jobProgress, jobTags, needLead, keptChoice, openAllText, dayModeText, remoteMark, roadmapLink,
      jobsViewOf, nextOf, dayTasks, foldedCounts, parkText, filterBoard, modeMark, modeRequest, projectFacts, projectStateClass,
      projectTasks, projectsOf, keepFocus, projectDocsLine, tokenCount, tokensView, scannedText, renderTokens,
      troubleLines, goneSummary, goneMark, projectRowFacts, projectLeadLine, systemTitle, systemOpens, footLines, iconColours, foldMark, stageTitle }
  if (typeof document === 'undefined') return

  // ---- Filter box (j92): typing filters Jobs and Sessions; Esc clears it ------------------------------------------

  const filterBox = byId('filter')
  if (filterBox instanceof HTMLInputElement) {
    const refilter = () => {
      filterText = filterBox.value
      renderJobs(data && data.board)
      renderSessions(data && data.board, new Set())
    }
    filterBox.addEventListener('input', refilter)
    filterBox.addEventListener('keydown', e => {
      if (e.key !== 'Escape') return
      filterBox.value = ''
      refilter()
    })
  }

  // ---- Roadmap link: a browser tab's; the side bar has the view's toolbar button (extension) ----

  byId('roadmap').hidden = Boolean(vscode)
  byId('roadmap').addEventListener('click', e => {
    if (roadmapLink(data ? data.board : null).missing) {
      e.preventDefault()
      byId('roadmap').textContent = 'Run sessions.py roadmap'
    }
  })

  // ---- Theme (j23): the side bar follows VS Code's; a browser tab has its own switch ----------------------------------

  const showTheme = (name: string): void => {
    document.documentElement.dataset.theme = name
    iconState = null // the tab icon wears the theme's tokens: drawn again at the next tick
  }
  let paintTheme = (): void => {} // a browser tab's, again after each theme.js read
  if (vscode) {
    const follow = (): void => showTheme(themeForVsCode(document.body.dataset.vscodeThemeName, document.body.classList.contains('vscode-light')))
    follow()
    new MutationObserver(follow).observe(document.body, { attributes: true, attributeFilter: ['class', 'data-vscode-theme-name'] })
  } else {
    const kept = keptChoice('theme', 'cide-theme')
    const box = document.createElement('span')
    box.className = 'theme-switch'
    box.setAttribute('role', 'group')
    box.setAttribute('aria-label', 'Theme')
    for (const [name, label] of THEMES) {
      const button = document.createElement('button')
      button.type = 'button'
      button.textContent = label
      button.dataset.theme = name
      button.addEventListener('click', () => {
        kept.write(`${name} ${window.__THEME__ ?? ''}`)
        paintTheme()
      })
      box.append(button)
    }
    paintTheme = () => {
      const now = browserTheme(window.__THEME__, kept.read())
      showTheme(now)
      for (const button of Array.from(box.children) as HTMLElement[]) button.setAttribute('aria-pressed', String(button.dataset.theme === now))
    }
    paintTheme()
    const row = document.getElementById('theme-row') // in the System fold (j105 D5); an older index.html has none
    if (row) {
      row.hidden = false
      row.append('Theme', box)
    } else byId('roadmap').after(box)
  }

  // ---- Motion switch -------------------------------------------------------------------------------------------------

  const readStill = (): boolean => {
    try {
      return vscode ? Boolean((vscode.getState() || {}).still) : localStorage.getItem(STILL_KEY) === '1'
    } catch {
      return false
    }
  }
  const writeStill = (value: boolean): void => {
    try {
      if (vscode) vscode.setState({ ...(vscode.getState() || {}), still: value })
      else localStorage.setItem(STILL_KEY, value ? '1' : '0')
    } catch {
      // Storage refused (a private window): the switch still works until the page closes.
    }
  }
  const showStill = (): void => {
    byId('board').classList.toggle('still', still)
    const button = byId('motion')
    button.textContent = 'Motion' // its state is aria-pressed alone; set here for an older index.html's bracketed text
    button.setAttribute('aria-pressed', String(!still))
  }
  still = readStill()
  showStill()
  byId('motion').addEventListener('click', () => {
    still = !still
    writeStill(still)
    showStill()
  })

  // ---- Data in -----------------------------------------------------------------------------------------------------

  if (vscode) {
    window.addEventListener('message', event => {
      const message = event.data as ExtensionMessage | null | undefined // the extension's posts
      if (message && message.type === 'board') accept(message.data)
      if (message && message.type === 'pending' && Number.isInteger(message.count)) {
        pending = message.count
        if (pending === 0) asked = {} // applied or refused: the board and the results say which
        renderGauges(data && data.board)
      }
      if (message && message.type === 'openAll' && Number.isInteger(message.done) && Number.isInteger(message.total)) {
        openAllProgress = { done: message.done, total: message.total }
        renderOpenAll()
      }
      if (message && message.type === 'terminals' && Array.isArray(message.ids)) {
        terminalIds = new Set(message.ids)
        renderSessions(data && data.board, new Set())
      }
    })
    renderOpenAll()
    vscode.postMessage({ type: 'ready' })
  } else {
    // A file:// page cannot fetch, so it loads the data as a script. Clear the slot first: a file caught
    // half-written fails to parse and leaves it empty, and the last good data stays.
    const reload = (): void => {
      window.__BOARD__ = undefined
      const script = h('script', { src: `board-data.js?t=${Date.now()}` })
      const done = () => {
        script.remove()
        if (window.__BOARD__) accept(window.__BOARD__)
      }
      script.addEventListener('load', done)
      script.addEventListener('error', done)
      document.body.append(script)
      // VS Code's theme may have changed since this tab opened. No file: left as it is.
      const theme = h('script', { src: `theme.js?t=${Date.now()}` })
      theme.addEventListener('load', () => { theme.remove(); paintTheme() })
      theme.addEventListener('error', () => theme.remove())
      document.body.append(theme)
    }
    if (window.__BOARD__) accept(window.__BOARD__)
    setInterval(reload, POLL_MS)
  }

  render()
  setInterval(live, 1000)
  setInterval(() => { if (data && Date.now() - receivedAt >= 15_000) render() }, 30_000) // idle times move on
})()
