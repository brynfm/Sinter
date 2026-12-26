import type { On } from 'claude-code'
import { mock, test as kitTest } from 'claude-code/testing'
import { MIGRATED_MARK, OLD_STATE_NAME, STATE_NAME } from '../hooks/screenshareflag.ts'

// The kit allows a test 5000 ms of real time. The clock is injected, but each advance still runs the mod's hooks and
// mocks on the CPU: on a loaded machine (CPU 86%) a heavy test passed in 5.1 s. A hang still fails, just later.
export const LOADED_MS = 30_000
export const test: typeof kitTest = (name, ...rest) => {
  const [first, second] = rest as [unknown, unknown]
  if (typeof first === 'function') return kitTest(name, { timeoutMs: LOADED_MS }, first as never)
  return kitTest(name, { timeoutMs: LOADED_MS, ...(first as object) }, second as never)
}

export const escaped = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
// The state folder resolver's probes: either name's folder and its marks (names from the hook, never spelled here).
export const STATE_FOLDER_CHECK = new RegExp(`/(${escaped(STATE_NAME)}|${escaped(OLD_STATE_NAME)})(/installed\\.json|/${escaped(MIGRATED_MARK)})?$`)
export const NOW = Date.parse('2026-10-13T20:00:00Z')
export const MIN = 60_000
// A Windows-style path is relative on a POSIX engine (the fs hooks would see it under the mod's folder), so the fixtures take
// the host's own absolute spelling: `C:/Dev/Acme` beside Windows, `/dev/Acme` elsewhere (the world's `linux` flag only fakes the mod's view).
export const IS_POSIX_HOST = !/^file:\/\/\/[A-Za-z]:/.test(import.meta.url)
export const SEP = IS_POSIX_HOST ? '/' : String.fromCharCode(92) // the engine's own separator (a backslash on Windows)
export const PROJECT = IS_POSIX_HOST ? '/dev/Acme' : 'C:/Dev/Acme'
export const MEMORY_KEY = `memory:${PROJECT}` // j187: by project path, never folder name
export const PROJECT_NATIVE = PROJECT.split('/').join(SEP) // what the engine's session.root says
export const ROBIN_HOME = IS_POSIX_HOST ? '/users/Robin' : 'C:/Users/Robin'
export const DASHBOARD = `${PROJECT}/.claude/session-roles/dashboard`
export const DATA = `${DASHBOARD}/board-data.js`
export const ROLES = `${PROJECT}/.claude/session-roles`
export const SESSIONS_PY = `${ROBIN_HOME}/.claude/skills/sessions/sessions.py`
export const SESSIONS_PY_LINUX = '/home/robin/.claude/skills/sessions/sessions.py'
export const CONFIG_DIR = IS_POSIX_HOST ? '/claude-config' : 'D:/claude-config' // CLAUDE_CONFIG_DIR, kept off the home folder
export const SESSIONS_PY_CONFIG_DIR = `${CONFIG_DIR}/skills/sessions/sessions.py`
export const slashes = (path: string) => path.replace(/\\/g, '/')
// j152: what `sessions.py remote on|off` prints when the state changed (sessions_remote.py ON_PREFIX, OFF_PREFIX).
export const REMOTE_ON_LINE = 'Remote on: questions from the sessions come to you; sessions.py remote lists them (remote.md).'
export const REMOTE_OFF_LINE = 'Remote off: sessions ask in their own windows again.'
export const CONVERSATIONS = `${ROBIN_HOME}/.claude/projects`

export const session = (name: string, over: object = {}) => ({
  name, id: `${name}-0000`, shortId: name, state: 'idle', waitingFor: null, unverified: false, isBusy: false,
  idleMinutes: 1, releasedAt: null, status: null, cleared: null, open: [], waitsOn: null, countsAsWorking: false,
  ...over,
})
export const board = (sessions: object[], isCoordinator = true) => ({
  generatedAt: '2026-10-13T20:00:00Z', project: PROJECT_NATIVE, projectName: 'Acme',
  caller: { name: isCoordinator ? 'coordinator' : 'guns', id: 'co-id', isCoordinator },
  coordinator: { name: 'coordinator', id: 'co-id', running: true, state: 'idle', stuck: '', open: [], waitsOn: null },
  day: { open: true, mode: 'auto', since: '2026-10-13T18:00:00Z', closed: null, atOnce: 2, total: 50, working: 2, started: 3 },
  sessions, notRunning: [],
})
export const stalled = () => board([session('guns', { idleMinutes: 12, cleared: { left: 2, count: 3, tasks: 't', grantedAt: '2026-10-13T19:00:00Z' } })])
export const stuck = () =>
  board([session('ships', { status: { doing: 'd', next: [], stuck: 'which map?', at: '2026-10-13T19:00:00Z', ageMinutes: 60 } })])
export const quiet = () => board([session('guns')])
// The mod's own Carry on off (the `nudge` option): a stalled session wakes the coordinator, as these tests need.
export const OFF = { options: { nudge: false } }

export type World = {
  board?: () => object
  boardExit?: number
  setUp?: boolean
  existsFails?: boolean // fs.exists on the project's sessions.md rejects
  heavy?: boolean
  usage?: { kind: string; percentUsed: number; resetsAt: string }[]
  pageVersion?: number // the mod's own page files: their time in a listing and a mark in their text (an install changes it)
  toastFails?: boolean
  linux?: boolean // the machine: Windows unless this is set
  configDir?: string // CLAUDE_CONFIG_DIR, when the user keeps Claude Code's folder elsewhere
  submitRefusals?: number // how many wakes the engine refuses before it takes one
  submitRefusalLate?: boolean // the first refusal comes only when the test calls `refuseLate` (a prompt that waits to enter)
  rolesThere?: boolean // the project's session files folder can be looked at (fs.stat): the log file goes below it
  roles?: Record<string, number> // the project's session files: name -> last modified (ms)
  claudeSessions?: Record<string, number> // Claude Code's own `sessions` folder (config dir, else home's `.claude`): name -> last modified; unset = no such folder
  rolesUnlistable?: boolean // the project's session files folder cannot be listed
  hangBoardOnce?: boolean // the next board run never returns (a timer callback that died)
  headless?: boolean // Linux with no desktop: neither DISPLAY nor WAYLAND_DISPLAY set
  tidyExit?: number // what `sessions.py tidy` exits with (0 unless set)
  agentsAnswers?: (number | 'timed out')[] // what each `sessions.py agents` exits with, in order; then 0
  backupExit?: number // what `sessions.py backup` exits with (0 unless set)
  snapshotExit?: number // what `sessions.py snapshot` exits with (0 unless set): 1 = its check failed
  snapshotStderr?: string // what it writes to stderr (an old sessions.py: argparse's error)
  tokensExit?: number // what `sessions.py tokens` exits with (0 unless set)
  cwd?: string // where a shell `cd` took the session; its project root stays PROJECT
  root?: string // what session.root says, when not PROJECT_NATIVE (a surface's drive-letter case)
  boardUsage?: object | null // board --json's usage: the newest reading any session saved
  budgetReply?: object // what `sessions.py budget` prints
  budgetExit?: number // what `sessions.py budget` exits with (0 unless set): 2 = the accounts registry is damaged
  requests?: string[] // the files waiting in the dashboard's `requests` folder
  agentMeta?: string | null // agent a1's meta file; null: its project folder is there, the file not
  requestReplies?: object[] // what `sessions.py requests` prints, a line each; the run empties the folder
  requestsExit?: number
  jobExits?: number[] // what each `sessions.py job` run exits with, in turn (0 once used up)
  toolText?: string // the text a tool call answers with ('ok' unless set)
  toolAnswer?: object // the whole answer a tool call gives instead (a deny, an error)
  // The session's cron jobs (CronList, CronDelete); unset, neither tool exists (a call is denied). `cronCheck`: the
  // permission verdict for either (allow unless set).
  crons?: { id: string; prompt: string }[]
  cronCheck?: 'allow' | 'ask' | 'deny'
  cronListError?: boolean // CronList answers isError
  cronListNoJobs?: boolean // CronList answers a result without a `jobs` array (an engine shape change)
  cronDeleteFails?: string[] // the job ids whose CronDelete answers isError
  cronHang?: boolean // CronDelete answers only when the test calls `releaseCron` (a dialog left open)
  eventWriteFails?: boolean // writing an event file is refused
  liveWriteFails?: boolean // writing session-roles/live.json is refused
  hereLine?: string // what `sessions.py here` prints (a line unless set)
  screenShareAfterHere?: string // the flag file's text once `sessions.py here` has run (it flips during the run)
  flagReads?: number // fs.read calls of the flag file (counted by the engine)
  hereExit?: number
  sendRefused?: string // the engine does not deliver a session.send: why
  toolOut?: string // what a sessions.py command run through the sessions tool prints
  surfaces?: string[] // what the session draws on ($.session.surfaces): none unless set
  surfacesFail?: boolean // $.session.surfaces is refused
  spokeOut?: string // what `sessions.py spoke` prints (nothing unless set)
  hereJson?: object | null // what `sessions.py here --json` prints (HERE unless set)
  afterHereJson?: () => void // a workspace switch during a targeted read
  pauseFirstEnv?: () => Promise<void> // hold the first start's probe behind the next session.start
  onSurfaces?: () => void // change identity during the prompt's typed check
  sessionId?: string
  hereJsonExit?: number // what `here --json` exits with, its stderr an older sessions.py's (0 unless set)
  store?: Record<string, unknown> // what the mod's store holds at the start
  paneUnplaced?: boolean // the pane is open but no surface draws it
  panesFail?: boolean // $.ui.panes is refused
  reach?: object | string // what `sessions.py reach --json` prints (an allow unless set)
  reachExit?: number // what it exits with (0 unless set)
  reachFails?: boolean // the run never gets an answer (a timeout): the engine rejects it
  queueOut?: string // what `sessions.py queue` prints (the job it made unless set)
  queueErr?: string
  queueExit?: number // what it exits with (0 unless set)
  queueFails?: boolean // the run never gets an answer
  noPid?: boolean // the probe for the engine's process id prints nothing
  // `sessions.py advance --json` (j549): each run prints the next answer (JSON unless a string), then the empty answer
  // once used up; unset, it fails as an older sessions.py's would.
  advance?: (object | string)[]
  advanceExit?: number
  advanceHang?: boolean // a run never returns
  advanceHeld?: boolean // each run waits until the test releases it (`releaseAdvance`)
  usageHeld?: boolean // each `usage` run waits until the test releases it (`releaseUsage`)
  promptDrop?: string // the engine drops every prompt: why
  remoteExit?: number // what `sessions.py remote --check` exits with (1 unless set: remote not in force)
  remoteOut?: string // what it prints
  remoteFails?: boolean // the run never gets an answer
  // j152 `sessions.py remote on|off`: what it prints (its direction's changed line unless set), exits with, or
  // never answering.
  remoteSwitchOut?: string
  remoteSwitchExit?: number
  remoteSwitchFails?: boolean
  remoteSwitchFailsOnce?: boolean // the next run only never answers (M2)
  // `sessions.py day roll --json` (j68): each run prints the next answer (JSON unless a string), then nothing rolled.
  dayRoll?: (object | string)[]
  dayRollExit?: number
  dayRollFails?: boolean // the run never gets an answer: the engine rejects it
  storeSetFails?: string // a store write to a key starting so is refused: the step writing it throws
  fableExit?: number // what `sessions.py usage --fable` exits with (0 unless set)
  fableFails?: boolean // that run never gets an answer: the engine rejects it
  fable?: object | string // what `sessions.py fable --json` prints (FABLE_UNDER unless set; j116)
  fableVerdictExit?: number // what it exits with (0 unless set)
  fableVerdictFails?: boolean // that run never gets an answer (a timeout): the engine rejects it
  pidFailsOnce?: boolean // the probe for the engine's process id is refused once
  probe?: boolean // SINTER_USAGE_PROBE=1: this is `usage --fable`'s headless claude (j74)
  screenShare?: string // the screen-share flag file's text (`<config dir>/sinter/screen-share.json`); unset: no file
  // The engine refuses one `$.clock.after` of `ms` (a refused period, M1): the one after `skip` such calls went through.
  refuseAfter?: { ms: number; skip: number }
  // The engine's next `$.clock.now` throws once (a failure in the mod's step after the engine's own attach, j163 m1).
  nowThrows?: boolean
  busyExit?: number // what `sessions.py busy` exits with (0 unless set; 75: a heavy program or a busy machine)
  listHeld?: boolean // the program list does not come until the test refuses it (`refuseList`): a machine at its limit
  busyHeld?: boolean // each `busy` run waits until the test releases it (`releaseBusy`): a slow busy
  // `sessions.py tick --json [--pane]` (j597): composed from the command handlers (tickAnswer) unless one of these says
  // otherwise. `tickParts`: a part given as sessions.py would print it, in place of its handler's.
  tickMissing?: boolean // an installed sessions.py older than the mod: argparse refuses `tick` (exit 2)
  tickOut?: string // what the tick prints instead (exit tickExit, 0 unless set)
  tickExit?: number
  tickFails?: boolean // the run never gets an answer: the engine rejects it
  tickHang?: boolean // a run never returns
  tickHeld?: boolean // each run waits until the test releases it (`releaseTick`); its parts are read then
  tickParts?: Record<string, TickPart>
  hereHeld?: boolean // each `here` run of its own waits until the test releases it (`releaseHere`)
  closeAskExits?: number[] // what each `sessions.py close-ask` exits with, in turn (0 once used up; 2: a refusal)
  seatStamp?: number // when `seat.stamp` beside the store was written (ms); unset: no such file
  seatMove?: object | string // what `sessions.py role seat-move --json` prints (no offer to this chat unless set)
  seatMoveExit?: number // what it exits with (0 unless set)
  backupStamp?: number // when `backup.stamp` beside the store was written (ms); unset: no backup is picked
  backupAgain?: unknown // the `again` that `sessions.py role backup --look mod --json` prints (null unless set)
  backupLookExit?: number // what it exits with (0 unless set)
  wakes?: Record<string, number> // the files in `wakes` beside the store: conversation -> last modified (ms); unset: no such folder
  wakeHeld?: boolean // each `wake` run waits until the test releases it (`releaseWake`)
  wake?: object | string // what `sessions.py wake --json` prints (nothing waits unless set)
  roleExit?: number // what `role claim` and `role release` exit with (0 unless set)
  closeAskFails?: boolean // each `sessions.py close-ask` run is refused by the engine (a timeout, a denial): it throws
}

// `here --json` (j116): guns, busy on j2 with j3 next; the pane draws it.
export const paneJob = (id: number, over: object = {}) => ({
  id, handle: `j${id}`, title: `Job ${id}`, text: `Text of j${id}.`, owner: { id: 'co-id', name: 'guns' }, stage: 'intake',
  stageAt: '2026-10-13T19:30:00Z', createdAt: '2026-10-13T19:00:00Z', plan: null, origin: 'next', from: null,
  current: false, setAside: null, closedAt: null, closedHow: null, closedToday: false, waiting: null,
  history: [{ stage: 'intake', at: '2026-10-13T19:00:00Z', by: 'command', note: 'new' }], ...over,
})
export const HERE = {
  at: '2026-10-13T20:00:00Z', line: 'j2 build · next j3', name: 'guns', isCoordinator: false,
  session: session('guns', { isBusy: true, status: { doing: 'Fit the gun', next: ['Paint it'], nextJobs: [3], currentJob: 2,
    stuck: '', at: '2026-10-13T19:50:00Z', ageMinutes: 10 } }),
  coordinator: null, jobs: [paneJob(2, { title: 'Fit the gun', stage: 'build', current: true }), paneJob(3, { title: 'Paint it' })],
  day: null,
}
export const PANE_PROPS = { title: 'Session', isFocused: false, bodyColumns: 48, placement: 'dock' as const,
  scroll: { offset: 0, bodyRows: 40 }, view: {} }

export const ran = (stdout: string, exitCode = 0) => ({ exitCode, stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false })
// One part of `tick --json`'s answer (sessions_tick.py): the data its command prints, or what it says and exits with.
export type TickPart = { exit: number; data?: unknown; error?: string }
export type RunInit = { env?: Record<string, string>; cwd?: string; stdin?: string; timeoutMs?: number } | undefined

// `sessions.py reach --json` (warm and cold, D5): the message may go, to a session nobody runs; or may not, to a cold one.
export const ALLOW = { allow: true, id: null, name: null, cold: false, idleMinutes: null, context: null, why: 'not a running session' }
export const SHIPS = '73239255-5541-4fe5-a139-c1bcc509206e'
export const COLD = { allow: false, id: SHIPS, name: 'ships', cold: true, idleMinutes: 120, context: 150_000, why: 'cold' }

// j116: `sessions.py fable --json`'s verdicts (task A's interface): under the share, and past it until 21:00.
export const FABLE_UNDER = { verdict: 'fable', state: 'under', percentUsed: 40, share: 80, shareSource: 'setting',
  readAt: '2026-10-13T19:50:00Z', resetsAt: '2026-10-13T21:00:00Z', unattended: false, reason: 'Fable week 40% under share 80%' }
export const FABLE_OVER = { ...FABLE_UNDER, verdict: 'opus', state: 'over', percentUsed: 85, reason: 'Fable week 85% at or over share 80%' }

// The engine beneath the mod: its clock, store, environment, the disk, processes, prompts and turns. `world` is
// read on every call, so a test changes what the mod sees by changing it.
export const engine = (on: On, world: World) => {
  // mock.clock answers clock.after; a refusal the world asks for comes before it.
  const clockOn = ((name: string, handler: (...args: unknown[]) => unknown) => on(name as never, (name === 'clock.now' ? (
    ($: unknown, e: unknown, next: unknown) => {
      if (!world.nowThrows) return handler($, e, next)
      world.nowThrows = false
      throw new Error('clock failed')
    }) : name !== 'clock.after' ? handler
    : ($: unknown, e: { ms: number }, next: unknown) => {
      const refuse = world.refuseAfter
      if (refuse === undefined || e.ms !== refuse.ms) return handler($, e, next)
      if (refuse.skip-- > 0) return handler($, e, next)
      world.refuseAfter = undefined
      return { deny: 'timers refused for a period' }
    }) as never)) as unknown as On
  const clock = mock.clock(clockOn, { now: NOW })
  // The mod's store (get and set are all it uses), readable by a test.
  const store = new Map<string, unknown>(Object.entries(world.store ?? {}))
  on('store.get', ($, e) => ({ value: store.get(e.key) }))
  on('store.delete', ($, e) => {
    store.delete(e.key)
    return { value: undefined }
  })
  on('store.set', ($, e) => {
    if (world.storeSetFails && e.key.startsWith(world.storeSetFails)) return { deny: 'the store is busy' }
    store.set(e.key, e.value)
    return { value: undefined }
  })
  // Keep the kit's normal environment implementation. One race test delays just its first answer.
  const envOn = !world.pauseFirstEnv ? on : ((name: string, handler: (...args: unknown[]) => unknown) =>
    on(name as never, ((...args: unknown[]) => {
      const wait = world.pauseFirstEnv
      world.pauseFirstEnv = undefined
      return wait ? wait().then(() => handler(...args)) : handler(...args)
    }) as never)) as unknown as On
  mock.env(envOn, {
    ...(world.linux ? { HOME: '/home/robin', ...(world.headless ? {} : { DISPLAY: ':0' }) } : { USERPROFILE: ROBIN_HOME.split('/').join(SEP), OS: 'Windows_NT' }),
    ...(world.configDir ? { CLAUDE_CONFIG_DIR: world.configDir } : {}),
    ...(world.probe ? { SINTER_USAGE_PROBE: '1' } : {}),
  })
  const runs: { argv: string[]; env?: Record<string, string>; cwd?: string; stdin?: string }[] = []
  const registered: object[] = [] // each $.tool.register
  const writes = new Map<string, string>()
  const writeLog: string[] = [] // every fs.write's path, in order: a rewrite of the same text shows
  const prompts: string[] = []
  const promptEvents: object[] = [] // each prompt as it arrived, beside `prompts`
  const checked: string[] = []
  const toolRuns: string[] = []
  const sends: { to: unknown; text: string }[] = [] // each $.session.send
  const contexts: (readonly string[])[] = [] // each prompt's context, beside `prompts`
  const advanceWaiting: (() => void)[] = [] // advance runs held (`advanceHeld`), oldest first
  const releaseAdvance = () => advanceWaiting.shift()?.()
  const usageWaiting: (() => void)[] = [] // usage runs held (`usageHeld`), oldest first
  const releaseUsage = () => usageWaiting.shift()?.()
  const busyWaiting: (() => void)[] = [] // busy runs held (`busyHeld`), oldest first
  let listWaiting: (() => void) | undefined
  const refuseList = () => listWaiting?.()
  const releaseBusy = () => busyWaiting.shift()?.()
  const tickWaiting: (() => void)[] = [] // tick runs held (`tickHeld`), oldest first
  const releaseTick = () => tickWaiting.shift()?.()
  const wakeWaiting: (() => void)[] = [] // `wake` runs held (`wakeHeld`), oldest first
  const releaseWake = () => wakeWaiting.shift()?.()
  const hereWaiting: (() => void)[] = [] // `here` runs held (`hereHeld`), oldest first
  const releaseHere = () => hereWaiting.shift()?.()
  const starts: string[][] = [] // each process start's argv: a tick once (its parts are in `runs`, as their commands)
  const cronWaiting: (() => void)[] = [] // CronDelete calls held (`cronHang`), oldest first
  const releaseCron = () => cronWaiting.shift()?.()
  const lateRefusals: (() => void)[] = []
  const refuseLate = () => lateRefusals.shift()?.()
  const timeouts: (number | undefined)[] = [] // each usage run's timeoutMs
  // The mod's $.state writes, the last value by key; the kit beneath keeps them (the test's `$` has no `state`).
  const state = new Map<string, unknown>()
  const stateWrites: string[] = [] // each write's key, in order
  on('state.set', ($, e, next) => {
    const write = e as { key: string; value: unknown }
    state.set(write.key, write.value)
    stateWrites.push(write.key)
    return next(e)
  })
  const statuses: (string | undefined)[] = [] // each $.ui.status: the line above the chat box
  on('session.cwd', () => ({ value: world.cwd ?? PROJECT_NATIVE }))
  on('session.root', () => ({ value: world.root ?? PROJECT_NATIVE }))
  on('session.id', () => ({ value: world.sessionId ?? 'co-id' }))
  on('session.usage', () => ({
    value: { startedAt: 0, context: { tokens: 0, window: 1, percent: 0 }, rateLimits: world.usage ?? [] },
  }))
  on('fs.exists', ($, e) => {
    if (slashes(e.path).endsWith(`/${STATE_NAME}/screen-share.json`)) return { value: world.screenShare !== undefined } // polled: not in `checked`
    if (STATE_FOLDER_CHECK.test(slashes(e.path))) return { value: false } // the state folder resolver's checks: no old folder here, not in `checked`
    checked.push(slashes(e.path))
    if (world.existsFails && slashes(e.path) === `${PROJECT}/.claude/rules/sessions.md`) return { deny: 'the disk is gone' }
    if (world.agentMeta !== undefined && slashes(e.path) === `${CONVERSATIONS}/c--Dev-Acme/co-id/subagents`) return { value: true }
    if (world.roadmapWritten && slashes(e.path).endsWith('/roadmap/index.html')) return { value: true }
    return { value: world.setUp !== false && slashes(e.path).toLowerCase() === `${PROJECT}/.claude/rules/sessions.md`.toLowerCase() }
  })
  on('fs.read', ($, e) => {
    const path = slashes(e.path)
    if (writes.has(path)) return { value: writes.get(path)! }
    if (path === `${world.linux ? '/home/robin' : ROBIN_HOME}/.claude/${STATE_NAME}/screen-share.json` && world.screenShare !== undefined) {
      world.flagReads = (world.flagReads ?? 0) + 1
      return { value: world.screenShare }
    }
    if (path === `${CONVERSATIONS}/c--Dev-Acme/co-id/subagents/agent-a1.meta.json` && typeof world.agentMeta === 'string') {
      return { value: world.agentMeta }
    }
    if (path.includes('/coordinator/dashboard/') || path.includes('/coordinator/roadmap/')) {
      return { value: `page ${path.split('/').pop()}${world.pageVersion === undefined ? '' : ` v${world.pageVersion}`}` }
    }
    return { deny: 'no such file' }
  })
  const unnamed = new Map<string, string>() // ownfolder.ts writes a temporary name, then renames it
  on('fs.write', ($, e) => {
    if (world.eventWriteFails && slashes(e.path).includes('/session-roles/events/')) return { deny: 'disk full' }
    if (world.liveWriteFails && slashes(e.path).includes('/session-roles/live.json')) return { deny: 'disk full' }
    unnamed.set(slashes(e.path), e.text)
    return { value: { isSet: true, version: 1 } }
  })
  on('fs.rename', ($, e) => {
    writes.set(slashes(e.to), unnamed.get(slashes(e.from))!)
    writeLog.push(slashes(e.to))
    return { value: undefined }
  })
  let wakeLooks = 0 // each look in `wakes`, the folder's own too
  let stampLooks = 0 // each look at the seat's stamp
  on('fs.stat', ($, e) => {
    if (slashes(e.path) === `${ROLES}/backup.stamp` && world.backupStamp !== undefined) {
      return { value: { kind: 'file' as const, size: 0, mtimeMs: world.backupStamp, isLink: false } }
    }
    if (slashes(e.path).startsWith(`${ROLES}/wakes/`) || slashes(e.path) === `${ROLES}/wakes`) {
      wakeLooks += 1
      const name = slashes(e.path).slice(`${ROLES}/wakes/`.length)
      const mtimeMs = name === '' ? 1 : world.wakes?.[name]
      if (world.wakes === undefined || mtimeMs === undefined) return { deny: 'ENOENT: no such file' }
      return { value: { kind: name === '' ? 'directory' as const : 'file' as const, size: 0, mtimeMs, isLink: false } }
    }
    if (world.rolesThere && slashes(e.path) === ROLES) return { value: { kind: 'directory' as const, size: 0, mtimeMs: 1, isLink: false } }
    if (world.rolesThere && writes.has(slashes(e.path))) return { value: { kind: 'file' as const, size: 1, mtimeMs: 1, isLink: false } }
    if (slashes(e.path) !== `${ROLES}/seat.stamp`) return { deny: 'ENOENT: no such folder' } // ownfolder.ts's look: not made yet
    stampLooks += 1
    if (world.seatStamp === undefined) return { deny: 'ENOENT: no such file' }
    return { value: { kind: 'file' as const, size: 24, mtimeMs: world.seatStamp, isLink: false } }
  })
  on('fs.list', ($, e) => {
    listings.push(e.path ?? '')
    const file = (name: string, mtimeMs = 1) => ({ name, kind: 'file' as const, size: 10, mtimeMs, isLink: false })
    if (slashes(e.path ?? '') === CONVERSATIONS && world.agentMeta !== undefined) {
      conversationLists++
      return { value: ['other', 'c--Dev-Acme'].map(name => ({ name, kind: 'directory' as never, size: 0, mtimeMs: 1, isLink: false })) }
    }
    if (slashes(e.path ?? '') === `${DASHBOARD}/requests` && world.requests) return { value: world.requests.map(name => file(name)) }
    if (/\/coordinator\/(dashboard|roadmap)$/.test(slashes(e.path ?? '')) && world.pageVersion !== undefined) {
      return { value: ['index.html', 'style.css', 'app.js', 'app.ts'].map(name => file(name, world.pageVersion)) }
    }
    const claudeHome = (world.configDir && slashes(world.configDir)) ?? `${world.linux ? '/home/robin' : ROBIN_HOME}/.claude`
    if (slashes(e.path ?? '') === `${claudeHome}/sessions` && world.claudeSessions) return { value: Object.entries(world.claudeSessions).map(([name, mtimeMs]) => file(name, mtimeMs)) }
    if (slashes(e.path ?? '') !== ROLES || world.rolesUnlistable) return { deny: 'no such folder' }
    return { value: Object.entries(world.roles ?? {}).map(([name, mtimeMs]) => file(name, mtimeMs)) }
  })
  const listings: string[] = [] // every path fs.list was asked for
  let conversationLists = 0 // fs.list on Claude Code's conversations folder
  const received: string[] = [] // each message that reached the bottom: delivered to the model
  on('session.receive', ($, e) => {
    received.push(e.text)
    return { text: e.text }
  })
  on('process.run', ($, e) => {
    const argv = [...e.argv]
    starts.push(argv)
    if (isSessionsPy(argv) && argv[2] === 'tick') {
      if (world.tickHeld) return new Promise<Awaited<ReturnType<typeof tickAnswer>>>(resolve => tickWaiting.push(() => resolve(tickAnswer(argv, e.init))))
      return tickAnswer(argv, e.init)
    }
    if (world.hereHeld && isSessionsPy(argv) && argv[2] === 'here') {
      return new Promise<ReturnType<typeof answer>>(resolve => hereWaiting.push(() => resolve(answer(argv, e.init))))
    }
    return answer(argv, e.init)
  })
  const isSessionsPy = (argv: string[]) =>
    argv[0] === (world.linux ? 'python3' : 'python') && [SESSIONS_PY, SESSIONS_PY_LINUX, SESSIONS_PY_CONFIG_DIR].includes(slashes(argv[1] ?? ''))
  // One command's answer, recorded in `runs`: a start of its own, or a tick's part.
  const answer = (argv: string[], init: RunInit) => {
    runs.push({ argv, env: init?.env, ...(init?.cwd === undefined ? {} : { cwd: init.cwd }),
      ...(init?.stdin === undefined ? {} : { stdin: init.stdin }) })
    const python = world.linux ? 'python3' : 'python'
    if (argv[0] === python && argv[1] === '-c') {
      if (world.pidFailsOnce) {
        world.pidFailsOnce = false
        return { deny: 'refused' }
      }
      return { value: ran(world.noPid ? '' : '27664\n') }
    }
    if (argv[0] === python && [SESSIONS_PY, SESSIONS_PY_LINUX, SESSIONS_PY_CONFIG_DIR].includes(slashes(argv[1]))) {
      if (argv[2] === 'fable') {
        if (world.fableVerdictFails) return { deny: 'timed out' }
        const printed = typeof world.fable === 'string' ? world.fable : JSON.stringify(world.fable ?? FABLE_UNDER)
        return { value: ran(`${printed}\n`, world.fableVerdictExit ?? 0) }
      }
      if (argv[2] === 'here' && argv[3] === '--json') {
        world.afterHereJson?.()
        if ((world.hereJsonExit ?? 0) !== 0) {
          return { value: { ...ran('', world.hereJsonExit), stderr: 'sessions.py: error: unrecognized arguments: --json\n' } }
        }
        return { value: ran(`${JSON.stringify(world.hereJson === undefined ? HERE : world.hereJson)}\n`, world.hereExit ?? 0) }
      }
      if (argv[2] === 'here' && world.screenShareAfterHere !== undefined) world.screenShare = world.screenShareAfterHere
      if (argv[2] === 'here') return { value: ran(world.hereLine ?? 'j51 build 3/7 · next j54\n', world.hereExit ?? 0) }
      if (argv[2] === 'tidy') return { value: ran('Deleted 3 subagent transcripts (1.2 MB) last written more than 30 days ago.\n', world.tidyExit ?? 0) }
      if (argv[2] === 'backup') return { value: ran('Backed up to x.\n', world.backupExit ?? 0) }
      if (argv[2] === 'snapshot') {
        if (world.snapshotStderr !== undefined) return { value: { ...ran('', world.snapshotExit ?? 0), stderr: world.snapshotStderr } }
        const said = world.snapshotExit ? 'Snapshot: x Check: FAIL as_of; not replaced' : 'Snapshot: x (as_of s, 1 projects, 2 jobs). Check: pass'
        return { value: ran(`${said}\n`, world.snapshotExit ?? 0) }
      }
      if (argv[2] === 'tokens') return { value: ran(world.tokensExit ? 'Could not start the token scan.\n' : '', world.tokensExit ?? 0) }
      if (argv[2] === 'usage' && argv[3] === '--fable') {
        if (world.fableFails) return { deny: 'timed out' }
        const said = world.fableExit ? 'Fable week: no reading (no answer within 60 s)\n' : 'Fable week: 12% used, resets Sat 08:00\n'
        return { value: ran(said, world.fableExit ?? 0) }
      }
      if (argv[2] === 'usage') {
        timeouts.push(init?.timeoutMs)
        if (world.usageHeld) return new Promise(resolve => usageWaiting.push(() => resolve({ value: ran('Usage saved.\n') })))
        return { value: ran('Usage saved.\n') }
      }
      if (['status', 'backlog', 'jobs'].includes(argv[2])) return { value: ran(world.toolOut ?? 'Status saved.\n') }
      if (argv[2] === 'role' && argv[3] === 'seat-move') {
        const answer = world.seatMove ?? { mine: false, made: null, handed: null }
        return { value: ran(`${typeof answer === 'string' ? answer : JSON.stringify(answer)}\n`, world.seatMoveExit ?? 0) }
      }
      if (argv[2] === 'wake') {
        const answer = world.wake ?? { wake: null, again: null }
        const said = { value: ran(`${typeof answer === 'string' ? answer : JSON.stringify(answer)}\n`) }
        if (world.wakeHeld) return new Promise<typeof said>(resolve => wakeWaiting.push(() => resolve(said)))
        return said
      }
      if (argv[2] === 'role' && argv[3] === 'backup') {
        if (argv.slice(4).join(' ') !== '--look mod --json') return { value: ran('', 2) }
        return { value: ran(`${JSON.stringify({ again: world.backupAgain ?? null })}\n`, world.backupLookExit ?? 0) }
      }
      if (argv[2] === 'role') return { value: ran('You hold the seat.\n', world.roleExit ?? 0) }
      if (argv[2] === 'agents') {
        const answer = world.agentsAnswers?.shift() ?? 0
        return answer === 'timed out' ? { deny: answer } : { value: ran('Agents saved.\n', answer) }
      }
      if (argv[2] === 'job') return { value: ran('No job change.\n', world.jobExits?.shift() ?? 0) }
      if (argv[2] === 'close-ask') {
        if (world.closeAskFails) return { deny: 'timed out' }
        const exit = world.closeAskExits?.shift() ?? 0
        if (exit === 2) return { value: { ...ran('', 2), stderr: `${argv[3]} is not marked auto close: the coordinator did not reopen it.\n` } }
        return { value: ran(exit === 0 ? `Asked to close ${argv[3]}.\n` : '', exit) }
      }
      if (argv[2] === 'busy') {
        const answer = () => ({ value: ran(world.busyExit ? 'busy: hold costly work\n' : '', world.busyExit ?? 0) })
        if (world.busyHeld) return new Promise<ReturnType<typeof answer>>(resolve => busyWaiting.push(() => resolve(answer())))
        return answer()
      }
      if (argv[2] === 'reach') {
        if (world.reachFails) return { deny: 'timed out' }
        const printed = typeof world.reach === 'string' ? world.reach : JSON.stringify(world.reach ?? ALLOW)
        return { value: ran(`${printed}\n`, world.reachExit ?? 0) }
      }
      if (argv[2] === 'queue') {
        if (world.queueFails) return { deny: 'timed out' }
        const output = ran(world.queueOut ?? 'Queued for ships as j17: Fit the guns. It is in its backlog, from you; nothing was sent to wake it.\n', world.queueExit ?? 0)
        return { value: { ...output, stderr: world.queueErr ?? '' } }
      }
      if (argv[2] === 'day' && argv[3] === 'roll') {
        if (world.dayRollFails) return { deny: 'timed out' }
        const next = world.dayRoll?.shift() ?? { rolled: false, day: null, dropped: [] }
        return { value: ran(`${typeof next === 'string' ? next : JSON.stringify(next)}\n`, world.dayRollExit ?? 0) }
      }
      if (argv[2] === 'budget') {
        if (world.budgetExit) return { value: ran('The accounts registry is damaged: fix or remove it.\n', world.budgetExit) }
        return { value: ran(`${JSON.stringify(world.budgetReply ?? { used: 0, justSpent: false })}\n`) }
      }
      if (argv[2] === 'remote' && (argv[3] === 'on' || argv[3] === 'off')) {
        if (world.remoteSwitchFails) return { deny: 'timed out' }
        if (world.remoteSwitchFailsOnce) {
          world.remoteSwitchFailsOnce = false
          return { deny: 'timed out' }
        }
        const changed = argv[3] === 'on' ? `${REMOTE_ON_LINE}\n` : `${REMOTE_OFF_LINE}\n`
        return { value: ran(world.remoteSwitchOut ?? changed, world.remoteSwitchExit ?? 0) }
      }
      if (argv[2] === 'remote') {
        if (world.remoteFails) return { deny: 'timed out' }
        return { value: ran(world.remoteOut ?? '', world.remoteExit ?? 1) }
      }
      if (argv[2] === 'advance') {
        if (world.advanceHang) return new Promise<never>(() => {})
        const answer = () => {
          if (world.advance === undefined) return { value: { ...ran('', 2), stderr: "sessions.py: error: invalid choice: 'advance'\n" } }
          const next = world.advance.shift() ?? { released: [], sends: [], needs: [], cleared: [] }
          return { value: ran(`${typeof next === 'string' ? next : JSON.stringify(next)}\n`, world.advanceExit ?? 0) }
        }
        if (world.advanceHeld) return new Promise<ReturnType<typeof answer>>(resolve => advanceWaiting.push(() => resolve(answer())))
        return answer()
      }
      if (argv[2] === 'spoke') return { value: ran(world.spokeOut ?? '') }
      if (argv[2] === 'requests') {
        if ((world.requestsExit ?? 0) !== 0) return { value: ran('', world.requestsExit) }
        world.requests = []
        return { value: ran((world.requestReplies ?? []).map(reply => `${JSON.stringify(reply)}\n`).join('')) }
      }
      if (world.hangBoardOnce) {
        world.hangBoardOnce = false
        return new Promise<never>(() => {})
      }
      const usage = world.boardUsage !== undefined ? { usage: world.boardUsage } : {}
      return { value: ran(JSON.stringify({ ...(world.board ?? quiet)(), ...usage }), world.boardExit ?? 0) }
    }
    if (argv[0] === 'tasklist' && world.listHeld)
      return new Promise<never>((_, reject) => { listWaiting = () => reject(new Error('aborted: still running after 15000ms')) })
    if (argv[0] === 'tasklist') return { value: ran(world.heavy ? '"Blender.exe","1"\r\n' : '"explorer.exe","1"\r\n') }
    if (world.linux && argv[0] === 'uname') return { value: ran('Linux\n') }
    if (world.linux && argv[0] === 'ps') return { value: ran(world.heavy ? 'systemd\nBlender\n' : 'systemd\n') }
    if (argv[0] === 'powershell' || (world.linux && argv[0] === 'notify-send'))
      return world.toastFails ? { deny: 'the notifier would not start' } : { value: ran('') }
    return { deny: `unexpected process ${argv.join(' ')}` }
  }
  // `sessions.py tick --json [--pane]`: sessions_tick.py's parts in its order and by its rules, each from its own
  // command's handler above (recorded in `runs` as that command), so a world set for those commands means the same.
  // roll: the board's caller the coordinator of an autonomous project; advance: the day open, not paused; here and
  // pane (--pane): the board's caller the coordinator. A roll that rolled: the board alone after it; an advance that
  // acted (sends, released, lapsed): no here, pane (review cut 1 F1). A command's failure becomes its part's {exit, error}.
  const tickAnswer = async (argv: string[], init: RunInit) => {
    if (world.tickMissing) {
      return { value: { ...ran('', 2), stderr: "usage: sessions.py [-h] {setup,here,board} ...\nsessions.py: error: argument command: invalid choice: 'tick' (choose from setup, here, board)\n" } }
    }
    if (world.tickFails) return { deny: 'timed out' }
    if (world.tickHang) return new Promise<never>(() => {})
    if (world.tickOut !== undefined) return { value: ran(world.tickOut, world.tickExit ?? 0) }
    const part = async (name: string, args: string[]): Promise<TickPart> => {
      const given = world.tickParts?.[name]
      if (given) return given
      const got = await answer([argv[0], argv[1], ...args], init)
      if ('deny' in got) return { exit: 1, error: String(got.deny) }
      const { exitCode, stdout, stderr } = got.value
      let parsed: unknown
      try {
        parsed = JSON.parse(stdout)
      } catch {
        parsed = undefined
      }
      const said = (parsed as { error?: unknown } | undefined)?.error
      if (exitCode !== 0) return { exit: exitCode, error: typeof said === 'string' ? said : (stderr.trim() || stdout.trim()) }
      if (!args.includes('--json')) return { exit: 0, data: stdout.split('\n')[0]?.trim() || null }
      return { exit: 0, data: parsed === undefined ? stdout.trim() : parsed }
    }
    type Seen = { caller?: { isCoordinator?: boolean }; projectMode?: { mode?: string }; day?: { open?: boolean; pausedUntil?: string } }
    const before = (world.board ?? quiet)() as Seen
    const answered: Record<string, TickPart> = {}
    if (before.caller?.isCoordinator && before.projectMode?.mode === 'autonomous') answered.roll = await part('roll', ['day', 'roll', '--json'])
    answered.board = await part('board', ['board', '--json'])
    const read = answered.board.exit === 0 ? answered.board.data as Seen : null
    const rolled = (answered.roll?.data as { rolled?: unknown } | null | undefined)?.rolled === true
    if (read?.caller?.isCoordinator && !rolled) {
      const paused = !!read.day?.pausedUntil && Date.parse(read.day.pausedUntil) > NOW
      if (read.day?.open && !paused) answered.advance = await part('advance', ['advance', '--json'])
      const acted = answered.advance?.data as Record<string, unknown> | null | undefined
      if (!['sends', 'released', 'lapsed'].some(key => Array.isArray(acted?.[key]) && (acted[key] as unknown[]).length > 0)) {
        answered.here = await part('here', ['here'])
        if (argv.includes('--pane')) answered.pane = await part('pane', ['here', '--json'])
      }
    }
    return { value: ran(`${JSON.stringify(answered)}\n`) }
  }
  on('prompt.submit', ($, e) => {
    prompts.push(e.text)
    promptEvents.push(e)
    contexts.push(e.context ?? [])
    if (world.submitRefusalLate) {
      world.submitRefusalLate = false
      return new Promise(resolve => lateRefusals.push(() => resolve({ drop: 'the session is closing' })))
    }
    if ((world.submitRefusals ?? 0) > 0) {
      world.submitRefusals = (world.submitRefusals ?? 0) - 1
      return { drop: 'the session is closing' }
    }
    if (world.promptDrop) return { drop: world.promptDrop }
    return { text: e.text, ...(e.context === undefined ? {} : { context: e.context }) }
  })
  on('session.start', ($, e) => ({ cwd: e.cwd }))
  on('session.measure', ($, e) => ({ changed: e.changed }))
  on('turn.start', ($, e) => ({ turnId: e.turnId }))
  on('turn.complete', () => ({ text: '' }))
  on('tool.call', ($, e) => {
    toolRuns.push(e.tool)
    if (e.tool === 'CronList' || e.tool === 'CronDelete') {
      if (world.crons === undefined) return { deny: `No such tool: ${e.tool}` }
      if (e.tool === 'CronList' && world.cronListError) return { result: {}, text: 'cron store unreadable', isError: true } as never
      if (e.tool === 'CronList' && world.cronListNoJobs) return { result: {}, text: '' } as never
      if (e.tool === 'CronList') return { result: { jobs: world.crons.map(j => ({ ...j, cron: '*/10 * * * *', humanSchedule: 'every 10 minutes' })) }, text: '' } as never
      const id = (e as { id?: string }).id
      if (world.cronHang) return new Promise(resolve => cronWaiting.push(() => resolve({ result: { id }, text: '' }))) as never
      if (id !== undefined && world.cronDeleteFails?.includes(id)) return { result: {}, text: 'no such job', isError: true } as never
      world.crons = world.crons.filter(j => j.id !== id)
      return { result: { id }, text: '' } as never
    }
    return (world.toolAnswer ?? { result: {}, text: world.toolText ?? 'ok' }) as never
  })
  on('command.run', () => ({ text: '' }))
  on('tool.check', ($, e) => ({ decision: e.tool.startsWith('Cron') ? world.cronCheck ?? 'allow' : 'allow' }))
  on('tool.register', ($, e) => {
    registered.push(e)
    return { value: { tool: `mcp__coordinator__${(e as { name: string }).name}` } }
  })
  on('session.send', ($, e) => {
    sends.push({ to: e.to, text: e.text })
    return world.sendRefused ? { isDelivered: false, reason: world.sendRefused } : { isDelivered: true }
  })
  on('ui.status', ($, e) => {
    statuses.push(e.text)
    return { value: undefined }
  })
  const opens: object[] = [] // each $.ui.open
  const commands: string[] = [] // each $.command.register, by name
  const panes = new Set<string>() // the mod's open panes, as the engine records them
  let surfaceReads = 0 // each $.session.surfaces (M-5)
  on('session.surfaces', () => {
    surfaceReads += 1
    world.onSurfaces?.()
    if (world.surfacesFail) return { deny: 'no roster' }
    return { value: (world.surfaces ?? []) as never }
  })
  on('ui.open', ($, e) => {
    opens.push(e)
    panes.add(e.id)
    return { value: { isPlaced: true as const } }
  })
  let attaches = 0 // each time the engine's own attach ran (M3: once per attach)
  on('session.attach', ($, e) => {
    attaches += 1
    return { clientId: e.clientId, handle: 'h1' }
  })
  on('session.detach', ($, e) => ({ clientId: e.clientId }))
  on('ui.panes', () => world.panesFail ? { deny: 'no pane list' } : ({ value: [...panes].map(id => ({ id, title: 'Session', isShown: !world.paneUnplaced, isFocused: false,
    isPlaced: !world.paneUnplaced })) }))
  on('command.register', ($, e) => {
    commands.push(e.name)
    return { value: { command: e.name } }
  })
  const boards = () => runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'board')
  const ticks = () => starts.filter(argv => argv[0].startsWith('python') && argv[2] === 'tick')
  // sessions.py starts by command: the cycle's own (tick, board, advance, day, here) once each per start
  const startsOf = (command: string) => starts.filter(argv => argv[0].startsWith('python') && argv[2] === command).length
  const tidies = () => runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'tidy').map(r => r.argv.slice(2))
  const backups = () => runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'backup').map(r => r.argv.slice(2))
  const dailies = () => runs.filter(r => r.argv[0].startsWith('python') && ['backup', 'snapshot'].includes(r.argv[2])).map(r => r.argv[2])
  const tokenRuns = () => runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'tokens').map(r => r.argv.slice(2))
  const toasts = () => runs.filter(r => r.argv[0] === 'powershell').map(r => r.env ?? {})
  const budgets = () => runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'budget')
  const usages = () => runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'usage' && r.argv[3] !== '--fable')
  const fableRuns = () => runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'usage' && r.argv[3] === '--fable')
  const agentRuns = () => runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'agents').map(r => r.argv.slice(2))
  const requestRuns = () => runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'requests')
  const jobRuns = () => runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'job').map(r => r.argv.slice(2))
  const heres = () => runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'here')
  const reaches = () => runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'reach')
  const queues = () => runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'queue')
  const events = () => [...writes].filter(([path]) => path.startsWith(`${ROLES}/events/`)).map(([, text]) => JSON.parse(text))
  const paneRuns = () => heres().filter(r => r.argv[3] === '--json')
  const advances = () => runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'advance').map(r => r.argv.slice(2))
  const dayRolls = () => runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'day')
  const fableAsks = () => runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'fable').map(r => r.argv.slice(2))
  const busyRuns = () => runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'busy')
  const seatAsks = () => runs.filter(r => r.argv[2] === 'role' && r.argv[3] === 'seat-move').length
  const wakeAsks = () => runs.filter(r => r.argv[2] === 'wake').map(r => r.argv.slice(2))
  const backupLooks = () => runs.filter(r => r.argv[2] === 'role' && r.argv[3] === 'backup').length
  const closeAsks = () => runs.filter(r => r.argv[0].startsWith('python') && r.argv[2] === 'close-ask').map(r => r.argv[3])
  return { starts, ticks, startsOf, releaseTick, releaseWake, releaseHere, listings, writeLog, seatAsks, backupLooks, wakeAsks, wakeLooks: () => wakeLooks, promptEvents, stampLooks: () => stampLooks, busyRuns, closeAsks, fableAsks, fableRuns, dayRolls, clock, runs, writes, prompts, checked, boards, tidies, backups, dailies, tokenRuns, toasts, budgets, usages, agentRuns, requestRuns, jobRuns, events, toolRuns, statuses, heres, reaches, queues, sends, registered, world, opens, commands, panes, paneRuns, store, contexts, advances, releaseAdvance, releaseUsage, usageWaiting, releaseBusy, refuseList, busyWaiting, releaseCron, refuseLate, timeouts, state, stateWrites, received, conversationLists: () => conversationLists, surfaceReads: () => surfaceReads, attaches: () => attaches }
}

export const START = { cwd: PROJECT_NATIVE, surface: null, isInteractive: true }
export const turnDone = (reason: 'answer' | 'error') => ({ answer: '', durationMs: 1, isAborted: false, turnId: 't1', reason })

export const MESSAGE = { origin: { kind: 'peer' as const }, text: 'Done for coordinator: the map.' }

// The data file as the side bar reads it.
export const published = (w: { writes: Map<string, string> }) => {
  const text = w.writes.get(DATA) ?? ''
  return JSON.parse(text.slice(text.indexOf('{'), text.lastIndexOf('}') + 1))
}

export const AS_COORDINATOR = { CLAUDE_PID: '27664', CLAUDE_CODE_SESSION_ID: 'co-id', SINTER_CALLER: 'mod' }

export const logged = (w: ReturnType<typeof engine>, text: string) => published(w).mod.log.some((line: string) => line.includes(text))

export const typed = (kind: string, isMeta?: true) =>
  ({ text: 'A, please', wait: false, origin: { kind }, ...(isMeta ? { isMeta } : {}) }) as never

// The coordinator's session once its first board read made it one.
export const coordinatorUp = async ($: Kit, on: On, world: World = {}) => {
  const w = engine(on, world)
  await $.session.start(START)
  await w.clock.advance(10_000)
  return w
}

export const AS_CO = { CLAUDE_PID: '27664', CLAUDE_CODE_SESSION_ID: 'co-id', SINTER_CALLER: 'mod' }
export const AS_CO_TOOL = { ...AS_CO, SINTER_CALLER: 'tool' } // the model's own call (sessions_calls.py)

// -- the session pane beside the chat (j116) ----------------------------------------------------------------------

export const mountPane = ($: Parameters<Parameters<typeof test>[1]>[0]) =>
  $.ui.mount({ plugin: 'coordinator', surface: 'vscode', component: 'Pane', requestId: 'session', props: PANE_PROPS })

// Running agents (the user, 2026-10-22): each session's mod counts its agents and saves the count, which the board
// draws as one box per agent under the session's bar.
export const agentStart = (id: string) => ({ text: '', turnId: `t-${id}`, agentId: id }) as never

// j775 D1-D2, the helper desk: the pane's Agents section, from this session's agents' spawns, turns and steps.
export const DESK_SPAWN = { tool_use_id: 'u1', prompt: 'brief', description: 'Build T2', subagentType: 'lean-worker',
  provider: { plugin: 'engine', tier: 'core' }, parentModel: 'opus', background: true, fork: false } as const
export type Tokens = { input_tokens: number; cache_read_input_tokens: number; cache_creation_input_tokens: number;
  output_tokens: number }
export const STEP_TOKENS: Tokens = { input_tokens: 10_000, cache_read_input_tokens: 132_000, cache_creation_input_tokens: 0,
  output_tokens: 0 }

export const paneText = async (ui: Awaited<ReturnType<typeof mountPane>>) =>
  (await ui.findAll({ type: 'Text' })).map(el => el.text)

// j549 D3: a routine Done held without a coordinator turn; `sessions.py advance` each board read sends the next work.
// Kept in the store, by project: a consumed message has no other copy, and $.state does not outlive a restart.
export const HELD_KEY = `heldDones:${PROJECT}`
export const held = (w: { store: Map<string, unknown> }) => (w.store.get(HELD_KEY) ?? []) as { at: number; sender: string; body: string }[]
export const HOLD = 'routine Done: the mod sent the next work'
export const GUNS_ADDRESS = 'acme-dd'
export const wrapped = (body: string, from = GUNS_ADDRESS) =>
  `<cross-session-message from="uds:\\\\.\\pipe\\LOCAL\\cc-msg-1" from-name="${from}" from-mode="prompting">\n${body}\n</cross-session-message>`
export const peer = (text: string, kind = 'peer-send-message') => ({ origin: { kind }, text }) as never
export const DONE = 'Done for coordinator: j7 (1a2b3c4d). Next: nothing.'
export const GRANT = {
  sessionId: 'ships-0000', name: 'ships', address: 'acme-65',
  text: "Cleared from coordinator (co-id): j9; sessions.py jobs lists them; backlog has queued ones' text.",
}
export const EMPTY = { released: [], sends: [], needs: [], cleared: [] }

// guns busy all along: no day end in a long test. j7 is guns's.
export const working = () => ({ ...board([session('guns', { isBusy: true, idleMinutes: null })]), jobs: [paneJob(7, { owner: { id: 'guns-0000', name: 'guns' } })] })

export type Clocked = { clock: { advance: (ms: number) => Promise<unknown> } }

export const started = async (w: Clocked, $: { session: { start: (e: never) => Promise<unknown> } }) => {
  await $.session.start(START as never)
  await w.clock.advance(10_000)
}
export const logOf = (w: { writes: Map<string, string> }) => w.writes.get(DATA) ?? ''

export const projectMode = (mode: string) => ({ projectMode: { mode, dayStart: '06:00', label: mode } })
export const autonomousQuiet = () => ({ ...quiet(), ...projectMode('autonomous') })
export const ROLL = { rolled: true, day: '2026-10-14T04:00:00Z', dropped: ['j1', 'j3'] }
export const ROLLED = 'Heartbeat (coordinator mod): day rolled; the plan carried over: check it still fits. Act per coordinator.md §7.'

export type Kit = Parameters<Parameters<typeof test>[1]>[0]

// j161 4c: finished, not closed. This session's own `(jN)` commit, the job still current and open, idle past the board's
// closeIdleMinutes: one prompt per commit hash. A session that is not the coordinator reads the board every 10 min.
export const FINISHED_JOB = (over: object = {}) => ({
  id: 7, handle: 'j7', title: 'Fit the guns', text: '', owner: { id: 'co-id', name: 'guns' }, stage: 'review',
  stageAt: '2026-10-13T19:00:00Z', createdAt: '2026-10-13T18:00:00Z', plan: null, origin: 'request', from: null,
  current: true, setAside: null, closedAt: null, closedHow: null, closedToday: false, waiting: null,
  finishedAt: '2026-10-13T19:00:00Z',
  history: [{ stage: 'build', at: '2026-10-13T18:30:00Z', by: 'mod', note: '' },
    { stage: 'review', at: '2026-10-13T19:00:00Z', by: 'mod', note: '' }],
  ...over,
})
export const finishing = (job: object = FINISHED_JOB()) => () => ({ ...board([], false), closeIdleMinutes: 30, jobs: [job] })
export const COMMIT = { tool: 'Bash', command: 'git commit -m "Review fixes (j7)" -- a.py' }
export const committed = (hash: string) => [`[main ${hash}] Review fixes (j7)`, ' 1 file changed, 2 insertions(+)'].join(String.fromCharCode(10))
export const FINISHED_NOTICE = 'j7 still open: job j7 done, or say what is left (coordinator mod)'
export const commitTurn = async ($: Kit, w: ReturnType<typeof engine>, hash: string, turnId: string) => {
  w.world.toolText = committed(hash)
  await $.turn.start({ text: 'fix', turnId })
  await $.tool.call(COMMIT)
  await $.turn.complete({ ...turnDone('answer'), turnId })
}

// j161 Part 2 (Task 4a): the coordinator's tick writes reopen.json for the first planned closed session with ready
// work while a place is free, at most once per pending ask and twice a day per session.
export const REOPEN = `${DASHBOARD}/reopen.json`

export const closedBar = (name: string, over: object = {}) => ({ id: `${name}-0000`, name, space: null, work: 1, ready: 1, openMe: true, ...over })
export const reopenBoard = (over: object = {}, day: object = {}, isCoordinator = true) => () => {
  const b = board([session('guns', { countsAsWorking: true })], isCoordinator)
  return { ...b, day: { ...b.day, working: 1, atOnceNow: 2, room: true, shareSpent: null, ...day },
    closedBars: [closedBar('ui'), closedBar('map')], planNotRunning: [{ item: 'p1', id: 'ui-0000' }, { item: 'p2', id: 'map-0000' }],
    reopenWaitMinutes: 10, reopening: null, today: { date: '2026-10-13', endsAt: '2026-10-13T23:00:00Z' },
    projectMode: { mode: 'autonomous', dayStart: '08:00', label: 'autonomous' }, ...over }
}
