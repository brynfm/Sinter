// Board page part: the page's types and the globals it reads. Types only: emits nothing.
// Parts share one scope: the build joins them, in tsconfig.json `files` order, into app.js (one classic script).

// Classic scripts (index.html loads the joined app.js by <script>): their types come by `import()` queries, never an
// import statement.
type BoardData = import('../hooks/board').DashboardData
type Board = import('../hooks/board').Board
type BoardSession = import('../hooks/board').BoardSession
type BackgroundLine = import('../hooks/board').BackgroundLine
type AgBoardRow = import('../hooks/board').AgBoardRow
type PiBoardRow = import('../hooks/board').PiBoardRow
type CodexBoardRow = import('../hooks/board').CodexBoardRow
type CodexPlace = import('../hooks/board').CodexPlace
type BoardCoordinator = import('../hooks/board').BoardCoordinator
type BoardGone = import('../hooks/board').BoardGone
type BoardClosedBar = import('../hooks/board').BoardClosedBar
type BoardStatus = import('../hooks/board').BoardStatus
type BoardWait = import('../hooks/board').BoardWait
type BoardAsk = import('../hooks/board').BoardAsk
type BoardNeed = import('../hooks/board').BoardNeed
type BoardRelayed = import('../hooks/board').BoardRelayed
type BoardDecided = import('../hooks/board').BoardDecided
type BoardJob = import('../hooks/board').BoardJob
type BoardStuck = import('../hooks/board').BoardStuck
type BoardProject = import('../hooks/board').BoardProject
type BoardDay = import('../hooks/board').BoardDay
type RoleLine = import('../hooks/board').RoleLine
type RoleHolder = import('../hooks/board').RoleHolder
type RoleMember = import('../hooks/board').RoleMember
type BoardBudget = import('../hooks/board').BoardBudget
type BoardAccount = import('../hooks/board').BoardAccount
type BoardLevel = import('../hooks/board').BoardLevel
type BoardOtherTool = import('../hooks/board').BoardOtherTool
type FableGuard = import('../hooks/board').BoardFableGuard
type TokensSummary = import('../hooks/board').TokensSummary
type TestsStatus = import('../hooks/board').TestsStatus
type AccountRequest = import('../../sinter-extension/messages').AccountRequest
type Usage = import('../hooks/board').Usage
type ModState = import('../hooks/board').ModState
type RequestResult = import('../hooks/board').RequestResult
// `noMachineId`: set where the coordinator is outside Claude and nothing goes on by itself on this machine.
type PageBoard = Board & { noMachineId?: boolean }
type PageMessage = import('../../sinter-extension/messages').PageMessage
type ExtensionMessage = import('../../sinter-extension/messages').ExtensionMessage
type RequestPayload = import('../../sinter-extension/messages').RequestPayload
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
  closed?: string // a closed session's id, its Reopen's target: open me, or its question waits
  gone?: boolean // that session's conversation is gone: said, no Reopen
  away?: boolean // its session is not running: its command is shown, never typed into a terminal
  atPc?: boolean // the part it is drawn in; absent in older data, which has no parts
  also?: string[] // the other sessions that ask the same
  other?: string // a kind this page does not know: drawn by its words
  offer?: string // an offered session's uuid: its button asks VS Code's Start question again
  closedTerminal?: boolean // that session is route D's (board terminalTab): Reopen opens its launch terminal
  later?: boolean; sameAs?: string } // j171: the ask's own marks, as sessions.py writes them
// A closed session's column (j161): dimmed after the running ones; `text` what the readout says of it.
type ClosedColumn = { id: string; name: string | null; height: number; openMe: boolean; className: string; text: string }
type CommandNeed = Need & { session: string; run: string; ask: AskRef }
// One holder's needs under one header (T2): `age` the newest, `now` any waits now; `job` the job every item names
// ('' none), `jobsDiffer` when they name different ones (each item then leads with its own).
type NeedGroup = { key: string; name: string; term: string | null; space: string | null; needs: Need[]; now: boolean
  age: number | null; job: string; jobsDiffer: boolean }
// A part of Needs you with its own count: the questions, or what only the PC can do.
type NeedPart = { title: string; count: number; groups: NeedGroup[] }
// A viewer's open or shut for a NeedGroup, with the keys of its items waiting now when chosen.
type NeedChoice = { open: boolean; now: string[] }
// Whoever may ask you something: a session or the coordinator, as Needs you reads them.
type Asker = { id: string; state: string | null; stuck: string; stuckKind?: string; stuckAnswered?: boolean; age: number | null; asks?: BoardAsk[]; waitingFor?: string | null; unverified?: boolean }
type Pace = { used: number; gone: number | null; by: number | null; over: boolean; days: number }
type Tag = { text: string; warn?: boolean }
// j614 S6 T3: board --json `chats[]` and a role member's `row`/`state`, read ahead of board.ts (board_contract AHEAD).
type BoardChat = { row: string; tool: string; role: string | null; holder: boolean; open: boolean; busy: boolean; seenAt?: string | null
  member?: string | null } // the role member it joins (a Claude member's `row` is null: no conversation id in roles[])
type RoleMemberChat = RoleMember & { row?: string | null; state?: string }
// One chat drawn in a role row: the board row it joins by `row`.
type RoleChat = { chat: BoardChat; kind: 'session' | 'coordinator' | 'antigravity' | 'pi' | 'codex'; rank: number; name: string
  session?: BoardSession; outside?: AgBoardRow | PiBoardRow | CodexBoardRow }
// `first`: the holder's line when its full row is not here (closed, or drawn under another role). `standby`: one line per
// standby chat; `chat` its full row, null when it has none here.
type RoleStandby = { key: string; name: string; text: string; chat: RoleChat | null }
type RoleRow = { role: RoleLine; title: string; first: RoleMemberChat | null; chats: RoleChat[]; standby: RoleStandby[]
  members: RoleMemberChat[]; rank: number }
// The Sessions list by role: the coordinator's role, the others by state group, then the board left with no role.
type RoleBoard = { coordinator: RoleRow | null; roles: RoleRow[]; noRole: Board }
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
interface Window { __BOARD__?: unknown; __THEME__?: string; __SINTER_COLORS__?: unknown } // board-data.js and theme.js
