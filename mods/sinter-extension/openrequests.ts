// j404 route D, the extension side: `sessions.py open` writes `open-<uuid>.json` ({uuid, name, cwd, at, env}) in the
// board folder; the window whose workspace holds `cwd` claims it by rename (`open-<uuid>.claimed`; Python withdraws an
// unclaimed one by its own rename) and opens a terminal running `sessions.py launch <uuid>`, argv built here, never
// read from the request. `open-<uuid>.started` (pid) or `.failed` answers Python. The terminal's process id maps to the
// session and the terminal's name in workspaceState, which a window reload keeps (same process): CloseAsks closes such
// a terminal, SeenStamp stamps the active one seen. Closing also checks the terminal or its original launch, since a
// different terminal can have the same name and process id. A terminal VS Code revives after a full quit runs under
// a new id: rebind moves its entry (final review I2). Kept apart from `vscode` (all injected): plain Node tests.
// Seen: only while the opened terminal is in front and focused (review I3: activeTerminal alone = last focused).
'use strict'

import type * as vs from 'vscode'
import type { BoardApi } from './board'
import type { Offer } from './offers'
import type { TerminalEnvApi } from './terminalEnv'

const path: typeof import('node:path') = require('node:path')
const childProcess: typeof import('node:child_process') = require('node:child_process') // through the module: a test's stand-in is seen
const { sessionsScript, tmuxName, tmuxFolder, terminalAsk }: BoardApi = require('./board.js')
const { withoutFolderPrograms }: TerminalEnvApi = require('./terminalEnv.js')

// Copy; source skills/sessions/skill/sessions_open.py (a Python test pins it): a request older is Python's, given up.
const OPEN_WAIT_SECONDS = 30
// Copy; source skills/sessions/skill/sessions_launch.py (a Python test pins it): the opener's markers, dropped (null).
const OPEN_DROPPED_ENV = ['CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_CODE_SESSION_ID', 'CLAUDE_PID',
  'CLAUDE_CODE_MESSAGING_SOCKET', 'CLAUDE_CODE_MESSAGING_TOKEN', 'SINTER_CALLER',
  'PI_CODING_AGENT', 'PI_SESSION_ID', 'SINTER_PI_MARK', 'SINTER_PI_PID', 'AI_AGENT',
  'CODEX_THREAD_ID', 'CODEX_SESSION_ID'] as const
const KEPT_ENV = 'CLAUDE_CONFIG_DIR' // the opener's account: its own value or ~/.claude-<name> only
const CONFIG_NAME = /^[A-Za-z0-9_-][A-Za-z0-9._-]*$/ // the <name> of ~/.claude-<name>
const SKEW_MS = 5_000 // a request this far in the future is still taken (clocks)
const NAME_MAX = 200
const REQUEST = /^open-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.json$/i
const SESSION_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const OPENED_TERMINALS = 'sinter.openedTerminals' // workspaceState: {processId: {id, name, tmux?}}
const TMUX_KILL_TIMEOUT_MS = 5_000
const PYTHON_FILE = /^(?:python|.*[\\/]python\.exe)$/i

type Env = Record<string, string | undefined>
// `pressed`: the user's Start on an offer; `proved`: Sinter saw that press itself and wrote it down (seatPress.ts), so `launch`
// asks for its note; `letsIn`: its question said that the chat joins without a code; `harness`: the
// program it starts when that is not Claude Code. All startOffer's alone: never read from a request file, which any chat can write.
export type OpenRequest = {
  uuid: string; name: string; cwd: string; env: Record<string, string | null>; pressed?: true; proved?: true; letsIn?: true; harness?: string
}
export type LaunchOptions = { name: string; cwd: string; shellPath: string; shellArgs: string[]; env: Record<string, string | null> }
type Terminal = Pick<vs.Terminal, 'name' | 'processId' | 'dispose' | 'show' | 'creationOptions' | 'exitStatus'>
type Opened = { id: string; name: string; tmux?: string } // tmux: its tmux session
type TabGroup = { readonly viewColumn: number; readonly activeTab: { readonly label: string } | undefined }
export type OpenHost = {
  fs: Pick<typeof import('node:fs'), 'readdirSync' | 'readFileSync' | 'renameSync' | 'writeFileSync' | 'unlinkSync' | 'rmSync'>
  now: () => number // ms
  locate: () => string | null // the board folder this window holds
  roots: () => string[] // the workspace folders
  window: { readonly terminals: readonly Terminal[]; readonly activeTerminal: Terminal | undefined;
    readonly state: { focused: boolean }; createTerminal(options: LaunchOptions): Terminal }
  state: Pick<vs.Memento, 'get' | 'update'> // workspaceState
  env: Env
  platform: string
  home: string
  python: () => string // the program by its full path (pythonProgram.ts); throws when none is found
  hasTmux: () => boolean
  recordOpened: (id: string, folder: string, openedAt: number, ownStart?: boolean) => void // BoardView's: openedHere and opened.json
  forgetOpened: (id: string, folder: string) => void
  status: (text: string) => void
  exec: (file: string, args: string[]) => Promise<boolean> // runFile; true: exit 0
  // The fresh `sessions.py board --json` (BoardView's, as the tab close): the row's closeByCoordinator; null: unreadable.
  recheck: (id: string, folder: string) => Promise<boolean | null>
}

// A program run quietly, its output dropped: true when it exited 0.
const runFile = (file: string, args: string[]): Promise<boolean> => new Promise(resolve => {
  try {
    childProcess.execFile(file, args, { timeout: TMUX_KILL_TIMEOUT_MS, windowsHide: true }, error => resolve(!error))
  } catch {
    resolve(false)
  }
})

const key = (file: string, platform: string): string => {
  const resolved = path.resolve(file)
  return platform === 'win32' ? resolved.toLowerCase() : resolved
}

// `inner` is `outer` or below it; both absolute.
const within = (outer: string, inner: string, platform: string): boolean => {
  const relative = path.relative(key(outer, platform), key(inner, platform))
  return relative === '' || (!relative.startsWith('..') && !path.isAbsolute(relative))
}

// CLAUDE_CONFIG_DIR a request may set: this window's own (its env's, else ~/.claude) or ~/.claude-<name>.
const configAllowed = (value: string, env: Env, home: string, platform: string): boolean => {
  if (!path.isAbsolute(value)) return false
  const own = env[KEPT_ENV] || path.join(home, '.claude')
  if (key(value, platform) === key(own, platform)) return true
  const parent = key(path.dirname(path.resolve(value)), platform)
  const name = path.basename(path.resolve(value))
  return parent === key(home, platform) && name.startsWith('.claude-') && CONFIG_NAME.test(name.slice('.claude-'.length))
}

// The env delta a request may carry: OPEN_DROPPED_ENV keys set to null, CLAUDE_CONFIG_DIR when allowed, as the resolved
// path that was checked (a raw `link/..` leads elsewhere). Else ignored.
const acceptedEnv = (asked: unknown, env: Env, home: string, platform: string): Record<string, string | null> => {
  const kept: Record<string, string | null> = {}
  if (!asked || typeof asked !== 'object' || Array.isArray(asked)) return kept
  for (const [name, value] of Object.entries(asked)) {
    if (value === null && [KEPT_ENV, ...OPEN_DROPPED_ENV].includes(name.toUpperCase())) kept[name] = null
    else if (name === KEPT_ENV && typeof value === 'string' && configAllowed(value, env, home, platform))
      kept[name] = path.resolve(value)
  }
  return kept
}

// A request file's text as one this window takes; null: not its own (another workspace's, stale, damaged, a bad uuid).
// Only uuid, name, cwd, at and env are read: any argv in it is ignored.
const openRequest = (text: string, fileUuid: string, now: number, roots: string[], host: Pick<OpenHost, 'env' | 'home' | 'platform'>):
  OpenRequest | null => {
  let asked: unknown
  try {
    asked = JSON.parse(text)
  } catch {
    return null
  }
  if (!asked || typeof asked !== 'object' || Array.isArray(asked)) return null
  const { uuid, name, cwd, at, env } = asked as Record<string, unknown>
  if (typeof uuid !== 'string' || !SESSION_ID.test(uuid) || uuid !== fileUuid) return null
  if (typeof name !== 'string' || !name.trim() || name.length > NAME_MAX || /[\x00-\x1f\x7f]/.test(name)) return null
  if (typeof cwd !== 'string' || !path.isAbsolute(cwd) || !roots.some(root => within(root, cwd, host.platform))) return null
  const when = typeof at === 'string' ? Date.parse(at) : NaN
  if (!(when > now - OPEN_WAIT_SECONDS * 1000 && when < now + SKEW_MS)) return null
  return { uuid, name, cwd: path.resolve(cwd), env: acceptedEnv(env, host.env, host.home, host.platform) }
}

// The terminal for a request: `sessions.py launch <uuid>`, inside tmux off Windows when tmux exists (new-session -A:
// a revived terminal attaches to the running one). Named as resumeTerminalName, never ending ` [<shortId>]`: terminalFor
// would take it for the session's own shell terminal. The tmux session's name carries the short id: never the one
// terminalOptions makes for that session's shell. tmux gives a new session its server's environment, never this
// terminal's (review I2): `env` sets the request's CLAUDE_CONFIG_DIR or unsets it (never ~/.claude: Claude Code then reads
// <dir>/.claude.json, not ~/.claude.json).
const tmuxSession = (request: OpenRequest): string => {
  const shortId = request.uuid.slice(0, 8)
  return `${tmuxName(path.basename(request.cwd), { id: request.uuid, name: request.name, shortId })}-${shortId}`
}
const launchOptions = (request: OpenRequest, env: Env, platform: string, home: string, tmux: boolean,
  python: string): LaunchOptions => {
  const config = request.env[KEPT_ENV]
  // null: the default account, whatever this window's own is.
  const { script } = sessionsScript(config === undefined ? env : { ...env, [KEPT_ENV]: config ?? undefined }, platform, home)
  const launch = [python, script, 'launch', ...(request.proved ? [PROVED] : []), ...(request.letsIn ? [LETS_IN] : []), ...(request.pressed ? ['--offer'] : []), request.uuid]
  const name = `${request.harness ?? 'Claude'}: ${request.name} (opened)`
  const base = { name, cwd: request.cwd, env: request.env }
  if (platform === 'win32' || !tmux) return withoutFolderPrograms({ ...base, shellPath: launch[0], shellArgs: launch.slice(1) })
  const account = typeof config === 'string' ? [`${KEPT_ENV}=${config}`] : ['-u', KEPT_ENV]
  // The server may have been born in a chat, and gives its markers to every session: `launch` refuses those.
  const dropped = OPEN_DROPPED_ENV.flatMap(marker => ['-u', marker])
  return { ...base, shellPath: 'tmux',
    shellArgs: ['new-session', '-A', '-s', tmuxSession(request), ...tmuxFolder(request.cwd), 'env', ...dropped, ...account, ...launch] }
}

// A tmux argv without its `-c <folder>`, which versions before 1.15.2 gave for any folder's name.
const withoutFolder = (words: string[], cwd: string): string[] =>
  words[4] === '-c' && words[5] === cwd ? [...words.slice(0, 4), ...words.slice(6)] : words
// An argv without its `-u <marker>` pairs: a terminal made before a marker joined the list is still ours.
const withoutDropped = (words: string[]): string[] => words.filter((word, i) =>
  !(word === '-u' && isDropped(words[i + 1])) && !(isDropped(word) && words[i - 1] === '-u'))
const isDropped = (word: string | undefined): boolean => (OPEN_DROPPED_ENV as readonly (string | undefined)[]).includes(word)

const PROVED = '--pressed' // before LETS_IN
const LETS_IN = '--lets-in' // stands before `--offer <uuid>`
// The session a terminal's argv starts (creationOptions.shellArgs ending `launch <uuid>`: plain, or after tmux's
// `env ...`); undefined: VS Code gave no argv; null: an argv naming none.
const launchedId = (terminal: Terminal): string | null | undefined => {
  const options = terminal.creationOptions as { shellArgs?: unknown } | undefined
  const args = options ? options.shellArgs : undefined
  if (args === undefined) return undefined
  const words: unknown[] = typeof args === 'string' ? args.trim().split(/\s+/) : Array.isArray(args) ? args : []
  const id = words.at(-1)
  const before = [isPressed, letsIn, isProved].filter(has => has(words)).length
  return words.at(-2 - before) === 'launch' && typeof id === 'string' && SESSION_ID.test(id) ? id : null
}
const isPressed = (words: unknown[]): boolean => words.at(-2) === '--offer'
const letsIn = (words: unknown[]): boolean => isPressed(words) && words.at(-3) === LETS_IN
const isProved = (words: unknown[]): boolean => isPressed(words) && words.at(letsIn(words) ? -4 : -3) === PROVED

class OpenRequests {
  declare host: OpenHost
  declare startedHere: WeakMap<Terminal, Opened>
  declare timer: ReturnType<typeof setInterval> | null
  declare inFront: boolean // a terminal took the focus (terminalFocused) and nothing took it since
  declare frontKey: string | null | undefined // the front tab last seen (frontTabChanged)

  constructor(host: OpenHost) {
    this.host = host
    this.startedHere = new WeakMap()
    this.timer = null
    this.inFront = false
    this.frontKey = undefined
  }

  // onDidChangeActiveTerminal: a terminal now has the focus (undefined: none left).
  terminalFocused(terminal: Terminal | undefined): void {
    this.inFront = terminal !== undefined
  }

  // onDidChangeActiveTextEditor, onDidChangeTextEditorSelection: the focus is in an editor.
  editorFocused(): void {
    this.inFront = false
  }

  // A tab event: a different tab in front took the focus; the same one (a label or state change) did not.
  frontTabChanged(group: TabGroup | undefined): void {
    const tab = group && group.activeTab
    const key = tab ? `${group.viewColumn}:${tab.label}` : null
    if (key !== this.frontKey) this.inFront = false
    this.frontKey = key
  }

  start(everyMs: number): void {
    this.stop()
    this.check()
    this.timer = setInterval(() => this.check(), everyMs)
  }

  stop(): void {
    if (this.timer) clearInterval(this.timer)
    this.timer = null
  }

  // Each request in the board folder this window holds; the board is looked up each time (folders, settings change).
  check(): void {
    const folder = this.host.locate()
    if (!folder) return
    let names: string[]
    try {
      names = this.host.fs.readdirSync(folder)
    } catch {
      return
    }
    for (const name of names) {
      const match = REQUEST.exec(name)
      if (match) void this.take(folder, path.join(folder, name), match[1])
    }
  }

  // Read, checked, claimed, then the terminal; its process id answers Python. Synchronous up to the terminal.
  async take(folder: string, file: string, uuid: string): Promise<void> {
    const { fs } = this.host
    let text: string
    try {
      text = fs.readFileSync(file, 'utf8')
    } catch {
      return // withdrawn or taken since the listing
    }
    const request = openRequest(text, uuid, this.host.now(), this.host.roots(), this.host)
    if (!request) return
    const claimed = path.join(folder, `open-${uuid}.claimed`)
    try {
      fs.renameSync(file, claimed)
    } catch {
      return // Python withdrew it, or another window claimed it first
    }
    const openedAt = this.host.now()
    const pid = await this.launch(request, started => {
      this.answer(folder, uuid, 'started', String(started)) // first: a failed map save never hides a started terminal (review M1)
      this.host.recordOpened(uuid, folder, openedAt)
    })
    if (pid === undefined) this.answer(folder, uuid, 'failed', 'no terminal process')
    try {
      fs.unlinkSync(claimed)
    } catch {
      // gone already: nothing to tidy
    }
  }

  // The launch terminal for a request; its process id (undefined: none). `started` runs first once it has one, then the
  // map save (a failed save: no coordinator close or seen stamp from this terminal; it runs).
  async launch(request: OpenRequest, started: (pid: number) => void, current?: () => boolean): Promise<number | undefined> {
    let pid: number | undefined
    let entry: Opened | undefined
    try {
      const tmux = this.host.platform !== 'win32' && this.host.hasTmux()
      const terminal = this.host.window.createTerminal(launchOptions(request, this.host.env, this.host.platform, this.host.home, tmux,
        this.host.python()))
      entry = { id: request.uuid, name: terminal.name, ...(tmux ? { tmux: tmuxSession(request) } : {}) }
      this.startedHere.set(terminal, entry)
      try {
        terminal.show(true) // final review I1: a first-run prompt (folder trust) never waits unseen; focus stays put
      } catch {
        // not shown: it runs all the same
      }
      pid = await terminal.processId
    } catch {
      pid = undefined
    }
    if (!entry || typeof pid !== 'number') return undefined
    if (current && !current()) return pid // already launched, but no longer ours to record or close
    started(pid)
    try {
      await this.remember(pid, entry)
    } catch {
      // not saved: see above
    }
    return pid
  }

  // A closed route D session reopened (review I2): its launch terminal, as a request's, with no request file; `launch`
  // itself refuses a second copy. The opener's markers dropped, this window's account kept. `asked`: the coordinator's
  // reopen (recorded opened, so it may close it), else the user's (never auto-closed). True: a terminal started.
  async reopen(id: string, name: string, cwd: string, folder: string, asked: boolean,
    current?: () => boolean): Promise<boolean> {
    const openedAt = this.host.now()
    const env: Record<string, string | null> = Object.fromEntries(OPEN_DROPPED_ENV.map(key => [key, null]))
    const pid = await this.launch({ uuid: id, name, cwd, env }, () => {
      if (asked) this.host.recordOpened(id, folder, openedAt, true)
      else this.host.forgetOpened(id, folder)
    }, current)
    if (pid === undefined && (!current || current())) this.host.status(`Could not open ${name}'s terminal.`)
    return pid !== undefined
  }

  // The account folder an offer names, when it is not this window's own; '' when it is.
  otherAccount(config: string): string {
    const { env, home, platform } = this.host
    const wanted = config || path.join(home, '.claude')
    return key(wanted, platform) === key(env[KEPT_ENV] || path.join(home, '.claude'), platform) ? '' : wanted
  }

  // An offer's Start (offers.ts): `launch --offer <uuid>` in a terminal, on the offerer's account; the user's own, so never
  // auto-closed. An account folder outside configAllowed: said, nothing started, never quietly on this window's. `proved`:
  // the press is written down, and the line says so.
  async startOffer(offer: Offer, project: string, folder: string, proved = false): Promise<boolean> {
    const { env, home, platform } = this.host
    if (offer.config && !configAllowed(offer.config, env, home, platform)) {
      this.host.status(`${offer.name} belongs to the account folder ${offer.config}, which VS Code may not use: ask the coordinator for its terminal line.`)
      return false
    }
    const asked: Record<string, string | null> = Object.fromEntries(OPEN_DROPPED_ENV.map(marker => [marker, null]))
    asked[KEPT_ENV] = offer.config || null
    const pid = await this.launch({ uuid: offer.uuid, name: offer.name, cwd: project, env: asked, pressed: true,
      ...(proved ? { proved: true } : {}), ...(offer.letsIn ? { letsIn: true } : {}), ...(offer.harness ? { harness: offer.harness } : {}) }, () => this.host.forgetOpened(offer.uuid, folder))
    if (pid === undefined) this.host.status(`No terminal came up for ${offer.name}.`)
    return pid !== undefined
  }

  // `open-<uuid>.<ending>`, written whole (temp + rename): Python never reads it half-written.
  answer(folder: string, uuid: string, ending: string, text: string): void {
    const file = path.join(folder, `open-${uuid}.${ending}`)
    const temp = `${file}.${process.pid}.tmp`
    try {
      this.host.fs.rmSync(temp, { force: true })
      this.host.fs.writeFileSync(temp, text, { flag: 'wx' }) // its name can be guessed: a link waiting there is not followed
      this.host.fs.renameSync(temp, file)
    } catch {
      // read-only or gone: Python's wait lapses into did not start
    }
  }

  // The map as kept; an entry not {id, name} is dropped.
  opened(): Record<string, Opened> {
    const kept = this.host.state.get<unknown>(OPENED_TERMINALS)
    const map: Record<string, Opened> = {}
    if (kept && typeof kept === 'object' && !Array.isArray(kept))
      for (const [pid, entry] of Object.entries(kept)) {
        const { id, name, tmux } = entry && typeof entry === 'object' ? entry as Record<string, unknown> : {}
        if (typeof id === 'string' && SESSION_ID.test(id) && typeof name === 'string')
          map[pid] = typeof tmux === 'string' && tmux ? { id, name, tmux } : { id, name }
      }
    return map
  }

  async remember(pid: number, entry: Opened): Promise<void> {
    await this.host.state.update(OPENED_TERMINALS, { ...this.opened(), [String(pid)]: entry })
  }

  async forget(pid: number | undefined): Promise<void> {
    const map = this.opened()
    if (pid === undefined || !(String(pid) in map)) return
    delete map[String(pid)]
    await this.host.state.update(OPENED_TERMINALS, map)
  }

  // The session an opened terminal runs; null: not one this window opened. A miss tries rebind.
  async sessionOf(terminal: Terminal | undefined): Promise<string | null> {
    if (!terminal) return null
    let pid: number | undefined
    try {
      pid = await terminal.processId
    } catch {
      return null
    }
    if (pid === undefined) return null
    const entry = this.opened()[String(pid)]
    if (!entry || entry.name !== terminal.name) return this.rebind(terminal, pid)
    const launched = launchedId(terminal)
    const original = this.startedHere.get(terminal)
    if (original && original.id !== entry.id) return null
    return launched === undefined || launched === entry.id ? entry.id : null
  }

  // A terminal VS Code revived after a full quit (final review I2): its entry sits under a process id no live terminal
  // has. Taken by its name and the session its launch argv names (launchedId); with no argv from VS Code, by its name
  // alone when that names one session. Every such entry moves to `pid`. Else null: a stranger never matches.
  async rebind(terminal: Terminal, pid: number): Promise<string | null> {
    const launched = launchedId(terminal)
    if (launched === null) return null
    const live = new Set<string>()
    for (const other of [...this.host.window.terminals]) {
      try {
        const otherPid = await other.processId
        if (otherPid !== undefined) live.add(String(otherPid))
      } catch {
        // ended: not live
      }
    }
    const map = this.opened()
    const stale = Object.entries(map).filter(([key, entry]) => !live.has(key) && entry.name === terminal.name
      && (launched === undefined || entry.id === launched))
    if (stale.length === 0 || new Set(stale.map(([, entry]) => entry.id)).size !== 1) return null
    for (const [key] of stale) delete map[key]
    const [, entry] = stale[stale.length - 1]
    map[String(pid)] = entry
    try {
      await this.host.state.update(OPENED_TERMINALS, map)
    } catch {
      // not saved: matched now, tried again next time
    }
    return entry.id
  }

  // A session the map holds: its close ask is this module's (sync: CloseAsks decides at once).
  holds(id: string): boolean {
    return Object.values(this.opened()).some(entry => entry.id === id)
  }

  // The session of the opened terminal in front; checked after the process id: a focus change meanwhile counts.
  async activeSession(): Promise<string | null> {
    if (!this.inFront) return null
    const terminal = this.host.window.activeTerminal
    const id = await this.sessionOf(terminal)
    return this.inFront && this.host.window.activeTerminal === terminal ? id : null
  }

  async terminalOf(id: string, closing = false): Promise<Terminal | null> {
    for (const terminal of [...this.host.window.terminals]) {
      // Do not even move a stale mapping to an unverified terminal while looking for a close target.
      if (closing && !Object.values(this.opened()).some(e => e.id === id && this.verified(terminal, e))) continue
      if (await this.sessionOf(terminal) === id) return terminal
    }
    return null
  }

  // PID and display name can both be reused. Closing requires the original terminal object or a restored
  // launch matching the exact command we would build here, including the workspace and any tmux target.
  verified(terminal: Terminal, entry: Opened): boolean {
    if (terminal.name !== entry.name) return false
    const launched = launchedId(terminal)
    if (launched !== undefined && launched !== entry.id) return false
    const original = this.startedHere.get(terminal)
    if (original) return original.id === entry.id && original.name === entry.name && original.tmux === entry.tmux
    const options = terminal.creationOptions as vs.TerminalOptions | undefined
    if (!options || !Array.isArray(options.shellArgs) || typeof options.cwd !== 'string') return false
    const cwd = options.cwd
    const { env, home, platform } = this.host
    if (!path.isAbsolute(cwd) || !this.host.roots().some(root => within(root, cwd, platform))) return false
    const name = /^Claude: (.+) \(opened\)$/.exec(entry.name)?.[1]
    if (!name) return false
    const request: OpenRequest = { name, uuid: entry.id, cwd, env: acceptedEnv(options.env, env, home, platform),
      ...(isPressed(options.shellArgs) ? { pressed: true } : {}), ...(isProved(options.shellArgs) ? { proved: true } : {}),
      ...(letsIn(options.shellArgs) ? { letsIn: true } : {}) }
    if (entry.tmux && (platform === 'win32' || entry.tmux !== tmuxSession(request))) return false
    // Any python.exe: PATH may have changed since; a bare `python` is a terminal an older version made.
    const python = platform !== 'win32' ? 'python3' : PYTHON_FILE.test(options.shellPath ?? '') ? options.shellPath ?? '' : ''
    const expected = launchOptions(request, env, platform, home, !!entry.tmux, python)
    const args = withoutDropped(withoutFolder(options.shellArgs, cwd))
    const words = withoutDropped(withoutFolder(expected.shellArgs, cwd))
    return options.shellPath === expected.shellPath && args.length === words.length && words.every((word, i) => args[i] === word)
  }

  // Re-read the live object and mapping after each wait, immediately before a close action.
  current(terminal: Terminal, id: string, pid: number): Opened | undefined {
    if (terminal.exitStatus || !this.host.window.terminals.includes(terminal)) return undefined
    const entry = this.opened()[String(pid)]
    return entry?.id === id && this.verified(terminal, entry) ? entry : undefined
  }

  // The coordinator's close ask (close.json, `text`) for an opened terminal's session: fresh, its terminal here, claimed
  // (`claim`, CloseAsks'), still marked auto close on a fresh board (review I4, as the tab close), not in use (the active
  // terminal of a focused window: the last instant), then its tmux session killed (review I1: closing the client leaves
  // claude running) and the terminal disposed; a failed kill (T6-RR-m4): terminal and entry kept, false. A stale one:
  // claimed, dropped. False: no terminal of it here, nothing claimed (CloseAsks tries its Claude tab; review M2), or the kill failed.
  async closeAsked(text: string, id: string, folder: string, claim: () => boolean,
    current: () => boolean = () => this.host.locate() === folder): Promise<boolean> {
    const terminal = await this.terminalOf(id, true)
    if (!current()) return true
    if (!terminal) return false
    const readPid = async (): Promise<number | undefined> => {
      try { return await terminal.processId } catch { return undefined }
    }
    const pid = await readPid()
    if (!current()) return true
    if (pid === undefined) return false
    const entry = this.current(terminal, id, pid)
    if (!entry) return false
    if (terminalAsk(text, this.host.now()) !== id) {
      if (claim()) this.host.status('A close ask came too late: not acted on.')
      return true
    }
    if (!claim()) return true
    const marked = await this.host.recheck(id, folder)
    if (!current()) return true
    if (marked !== true) {
      this.host.status(marked === null ? `Could not check ${terminal.name}: not closed.`
        : `${terminal.name} is no longer marked auto close: not closed.`)
      return true
    }
    const ready = (observed: number | undefined): boolean => {
      if (!current()) return false
      const live = this.current(terminal, id, pid)
      if (observed !== pid || !live || live.tmux !== entry.tmux || terminalAsk(text, this.host.now()) !== id) {
        this.host.status(`${terminal.name} or the close request changed: not closed.`)
        return false
      }
      if (this.host.window.activeTerminal === terminal && this.host.window.state.focused) {
        this.host.status(`${terminal.name} is in use: not closed.`)
        return false
      }
      return true
    }
    if (!ready(await readPid())) return true
    if (entry.tmux) {
      if (!await this.host.exec('tmux', ['kill-session', '-t', entry.tmux])) {
        this.host.status(`Could not stop ${terminal.name}: not closed.`) // claude would run on, detached: keep terminal and entry
        return false
      }
      // Session gone: focus, an expired ask or the client's exit no longer keep the terminal. Only another process in
      // it, or its pid's entry now naming another launch, does. An unreadable pid or an entry already forgotten (the
      // client exited, terminalClosed ran) is this session ending.
      const after = await readPid(), mapped = this.opened()[String(pid)]
      if ((after !== undefined && after !== pid) || (mapped && mapped.id !== id)) {
        this.host.status(`${terminal.name} changed while its session stopped: left open.`)
        return true
      }
    }
    terminal.dispose()
    await this.forget(pid)
    if (!entry.tmux && !current()) return true
    this.host.forgetOpened(id, folder)
    this.host.status(`Closed ${terminal.name}, as the coordinator asked.`)
    return true
  }

  // A terminal closed (onDidCloseTerminal): out of the map.
  async terminalClosed(terminal: Terminal): Promise<void> {
    let pid: number | undefined
    try {
      pid = await terminal.processId
    } catch {
      return
    }
    if (pid === undefined) return
    const entry = this.opened()[String(pid)]
    if (entry && this.verified(terminal, entry)) await this.forget(pid)
  }
}

const api = { OpenRequests, openRequest, launchOptions, acceptedEnv, runFile, OPEN_WAIT_SECONDS, OPEN_DROPPED_ENV }
module.exports = api
export type OpenRequestsApi = typeof api
