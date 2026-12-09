// j404 route D, the extension side: `sessions.py open` writes `open-<uuid>.json` ({uuid, name, cwd, at, env}) in the
// board folder; the window whose workspace holds `cwd` claims it by rename (`open-<uuid>.claimed`; Python withdraws an
// unclaimed one by its own rename) and opens a terminal running `sessions.py launch <uuid>`, argv built here, never
// read from the request. `open-<uuid>.started` (pid) or `.failed` answers Python. The terminal's process id maps to the
// session and the terminal's name in workspaceState, which a window reload keeps (same process): CloseAsks closes such
// a terminal, SeenStamp stamps the active one seen. Both must match: an entry whose terminal ended unseen (VS Code
// quit) never takes a later terminal that got its process id. Kept apart from `vscode` (all injected): plain Node tests.
'use strict'

import type * as vs from 'vscode'
import type { BoardApi } from './board'

const path: typeof import('node:path') = require('node:path')
const { sessionsScript, tmuxName, terminalAsk }: BoardApi = require('./board.js')

// Copy; source skills/sessions/skill/sessions_open.py (a Python test pins it): a request older is Python's, given up.
const OPEN_WAIT_SECONDS = 30
// Copy; source skills/sessions/skill/sessions_launch.py (a Python test pins it): the opener's markers, dropped (null).
const OPEN_DROPPED_ENV = ['CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_CODE_SESSION_ID', 'CLAUDE_PID',
  'CLAUDE_CODE_MESSAGING_SOCKET', 'CLAUDE_CODE_MESSAGING_TOKEN'] as const
const KEPT_ENV = 'CLAUDE_CONFIG_DIR' // the opener's account: its own value or ~/.claude-<name> only
const CONFIG_NAME = /^[A-Za-z0-9_-][A-Za-z0-9._-]*$/ // the <name> of ~/.claude-<name>
const SKEW_MS = 5_000 // a request this far in the future is still taken (clocks)
const NAME_MAX = 200
const REQUEST = /^open-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.json$/i
const SESSION_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const OPENED_TERMINALS = 'sinter.openedTerminals' // workspaceState: {processId: {id, name}}

type Env = Record<string, string | undefined>
export type OpenRequest = { uuid: string; name: string; cwd: string; env: Record<string, string | null> }
export type LaunchOptions = { name: string; cwd: string; shellPath: string; shellArgs: string[]; env: Record<string, string | null> }
type Terminal = Pick<vs.Terminal, 'name' | 'processId' | 'dispose'>
type Opened = { id: string; name: string }
export type OpenHost = {
  fs: Pick<typeof import('node:fs'), 'readdirSync' | 'readFileSync' | 'renameSync' | 'writeFileSync' | 'unlinkSync'>
  now: () => number // ms
  locate: () => string | null // the board folder this window holds
  roots: () => string[] // the workspace folders
  window: { readonly terminals: readonly Terminal[]; readonly activeTerminal: Terminal | undefined;
    readonly state: { focused: boolean }; createTerminal(options: LaunchOptions): Terminal }
  state: Pick<vs.Memento, 'get' | 'update'> // workspaceState
  env: Env
  platform: string
  home: string
  hasTmux: () => boolean
  recordOpened: (id: string, folder: string, openedAt: number) => void // BoardView's: openedHere and opened.json
  forgetOpened: (id: string, folder: string) => void
  status: (text: string) => void
}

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

// The env delta a request may carry: OPEN_DROPPED_ENV keys set to null, CLAUDE_CONFIG_DIR when allowed. Else ignored.
const acceptedEnv = (asked: unknown, env: Env, home: string, platform: string): Record<string, string | null> => {
  const kept: Record<string, string | null> = {}
  if (!asked || typeof asked !== 'object' || Array.isArray(asked)) return kept
  for (const [name, value] of Object.entries(asked)) {
    if (value === null && (OPEN_DROPPED_ENV as readonly string[]).includes(name.toUpperCase())) kept[name] = null
    else if (name === KEPT_ENV && typeof value === 'string' && configAllowed(value, env, home, platform)) kept[name] = value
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
  return { uuid, name, cwd, env: acceptedEnv(env, host.env, host.home, host.platform) }
}

// The terminal for a request: `sessions.py launch <uuid>`, inside tmux off Windows when tmux exists (new-session -A:
// a revived terminal attaches to the running one). Named as resumeTerminalName, never ending ` [<shortId>]`: terminalFor
// would take it for the session's own shell terminal. The tmux session's name carries the short id: never the one
// terminalOptions makes for that session's shell.
const launchOptions = (request: OpenRequest, env: Env, platform: string, home: string, tmux: boolean): LaunchOptions => {
  const config = request.env[KEPT_ENV]
  const { python, script } = sessionsScript(typeof config === 'string' ? { ...env, [KEPT_ENV]: config } : env, platform, home)
  const launch = [python, script, 'launch', request.uuid]
  const name = `Claude: ${request.name} (opened)`
  const base = { name, cwd: request.cwd, env: request.env }
  if (platform === 'win32' || !tmux) return { ...base, shellPath: launch[0], shellArgs: launch.slice(1) }
  const shortId = request.uuid.slice(0, 8)
  const session = `${tmuxName(path.basename(request.cwd), { id: request.uuid, name: request.name, shortId })}-${shortId}`
  return { ...base, shellPath: 'tmux', shellArgs: ['new-session', '-A', '-s', session, '-c', request.cwd, ...launch] }
}

class OpenRequests {
  declare host: OpenHost
  declare timer: ReturnType<typeof setInterval> | null

  constructor(host: OpenHost) {
    this.host = host
    this.timer = null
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
    let pid: number | undefined
    let name = ''
    try {
      const tmux = this.host.platform !== 'win32' && this.host.hasTmux()
      const terminal = this.host.window.createTerminal(launchOptions(request, this.host.env, this.host.platform, this.host.home, tmux))
      name = terminal.name
      pid = await terminal.processId
    } catch {
      pid = undefined
    }
    if (typeof pid === 'number') {
      await this.remember(pid, { id: uuid, name })
      this.answer(folder, uuid, 'started', String(pid))
      this.host.recordOpened(uuid, folder, openedAt)
    } else this.answer(folder, uuid, 'failed', 'no terminal process')
    try {
      fs.unlinkSync(claimed)
    } catch {
      // gone already: nothing to tidy
    }
  }

  // `open-<uuid>.<ending>`, written whole (temp + rename): Python never reads it half-written.
  answer(folder: string, uuid: string, ending: string, text: string): void {
    const file = path.join(folder, `open-${uuid}.${ending}`)
    const temp = `${file}.${process.pid}.tmp`
    try {
      this.host.fs.writeFileSync(temp, text)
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
        const { id, name } = entry && typeof entry === 'object' ? entry as Record<string, unknown> : {}
        if (typeof id === 'string' && SESSION_ID.test(id) && typeof name === 'string') map[pid] = { id, name }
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

  // The session an opened terminal runs; null: not one this window opened.
  async sessionOf(terminal: Terminal | undefined): Promise<string | null> {
    if (!terminal) return null
    let pid: number | undefined
    try {
      pid = await terminal.processId
    } catch {
      return null
    }
    const entry = pid === undefined ? undefined : this.opened()[String(pid)]
    return entry && entry.name === terminal.name ? entry.id : null
  }

  // A session the map holds: its close ask is this module's (sync: CloseAsks decides at once).
  holds(id: string): boolean {
    return Object.values(this.opened()).some(entry => entry.id === id)
  }

  activeSession(): Promise<string | null> {
    return this.sessionOf(this.host.window.activeTerminal)
  }

  async terminalOf(id: string): Promise<Terminal | null> {
    for (const terminal of [...this.host.window.terminals]) if (await this.sessionOf(terminal) === id) return terminal
    return null
  }

  // The coordinator's close ask (close.json, `text`) for an opened terminal's session: fresh, its terminal here, claimed
  // (`claim`, CloseAsks'), not in use (the active terminal of a focused window), then disposed. A stale one: claimed,
  // dropped. No terminal of it here: left for the window that has it.
  async closeAsked(text: string, id: string, folder: string, claim: () => boolean): Promise<void> {
    const terminal = await this.terminalOf(id)
    if (!terminal) return
    if (terminalAsk(text, this.host.now()) !== id) {
      if (claim()) this.host.status('A close ask came too late: not acted on.')
      return
    }
    if (!claim()) return
    if (this.host.window.activeTerminal === terminal && this.host.window.state.focused) {
      this.host.status(`${terminal.name} is in use: not closed.`)
      return
    }
    const pid = await terminal.processId
    terminal.dispose()
    await this.forget(pid)
    this.host.forgetOpened(id, folder)
    this.host.status(`Closed ${terminal.name}, as the coordinator asked.`)
  }

  // A terminal closed (onDidCloseTerminal): out of the map.
  async terminalClosed(terminal: Terminal): Promise<void> {
    let pid: number | undefined
    try {
      pid = await terminal.processId
    } catch {
      return
    }
    await this.forget(pid)
  }
}

const api = { OpenRequests, openRequest, launchOptions, acceptedEnv, OPEN_WAIT_SECONDS, OPEN_DROPPED_ENV }
module.exports = api
export type OpenRequestsApi = typeof api
