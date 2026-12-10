// The session board in VS Code's secondary side bar: the coordinator mod's page (coordinator/dashboard), shown in a
// webview from the project's `.claude/session-roles/dashboard`, with its data posted in whenever the mod rewrites
// board-data.js. A mod cannot draw in VS Code; this small extension is the drawing surface. In a remote window it
// also raises the mod's notifications, which the system would show on the remote machine.
'use strict'

import type * as vs from 'vscode'
import type { FSWatcher, Stats } from 'node:fs'
import type { DashboardData } from '../coordinator/hooks/board'
import type { AskRef, BoardApi, SessionRef } from './board'
import type { ExtensionMessage, PageMessage } from './messages'
import type { FocusBackApi } from './focusback'
import type { OpenRequestsApi } from './openrequests'
import type { Ready, Waiting, WaitingApi } from './waiting'

const vscode: typeof import('vscode') = require('vscode')
const fs: typeof import('node:fs') = require('node:fs')
const path: typeof import('node:path') = require('node:path')
const crypto: typeof import('node:crypto') = require('node:crypto')
const os: typeof import('node:os') = require('node:os')
const childProcess: typeof import('node:child_process') = require('node:child_process') // called through the module, so a test's stand-in is seen
const {
  parseData, pageHtml, themeScript, findFolder, freshNotices, noticeMessage, notifies, requestBody, requestName, terminalFor, sessionOf,
  askMatches, printable, projectFolder, tabNames, sessionsScript, reopenAllowed, reopenRefused, closeAllowed, terminalOptions, terminalAsk, droppedAsk,
  openAllTargets, tabOwner, seenMerge, clearLineKeys, resumeTerminalName, openGoneWarning, noOpenCommand,
  contributesCommand, noOpenCommandAll, targetFolder, sameFolder, focusAsk, FOCUS_ASK_SECONDS, findFolderAbove, boardIn,
  freshBoard, autoCloseMarked, REOPEN_HOLD_MS, takeReopenLock, dropReopenLock, claimedRefusal,
}: BoardApi = require('./board.js')
const { parseReady, setUpChildren, waitingHtml }: WaitingApi = require('./waiting.js')
const { beforeOpen, putBackAfterOpen }: FocusBackApi = require('./focusback.js')
const { OpenRequests, runFile }: OpenRequestsApi = require('./openrequests.js')
type OpenedTerminals = InstanceType<OpenRequestsApi['OpenRequests']>

type Listener = (now: Stats, before: Stats) => void

const LOOK_AGAIN_MS = 30_000 // no board yet: look for one this often
const POLL_MS = 3_000 // how often the data and page files are checked for a change
const PAGE_FILES = ['index.html', 'style.css', 'app.js']
const SESSION_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const CLAUDE_PANEL = /claudeVSCodePanel$/ // Claude Code's session tabs (VS Code reports `mainThreadWebview-<type>`)
const NOTIFIED = 'notified.json' // beside board-data.js: the last notice any window on this board raised
const TERMINAL_ASK = 'open-terminal.json' // beside board-data.js: the session pane's Open terminal (coordinator/hooks/pane.ts)
const REOPEN_ASK = 'reopen.json' // beside board-data.js: the coordinator asks a closed session reopened (pane.ts REOPEN_ASK)
const REOPEN_CLAIMED = 'reopen.claimed.json' // the ask, renamed by the window that took it: Python still holds its place (R21)
const REOPEN_REFUSED = 'reopen.refused.json' // j427 review m2: why the claimed ask did not start (board.ts claimedRefusal)
const REFUSED_RETRY_MS = 200 // a write refused (Python reading the file, on Windows) is tried once more after this
// j169: names from sessions_base (OPENED_FILE, CLOSE_FILE, CLOSE_CLAIMED_FILE), all beside board-data.js.
const SEEN = 'seen.json' // {id: ISO} (j209): the Claude tab in front while focused and active; Python's finished-not-seen and closeByCoordinator rules read it
const SEEN_STAMP_MS = 60_000 // re-stamped this often while focused and active: well inside sessions_base USER_QUIET_MINUTES
const OPENED = 'opened.json' // {id: openedAt ms}: sessions the coordinator's reopen ask opened; Python's closeByCoordinator reads it
const OPENED_KEEP_MS = 7 * 24 * 3_600_000 // older entries are pruned on each write
const CLOSE_ASK = 'close.json' // {id, at}: sessions.py close-ask asks a coordinator-opened idle session's tab closed
const CLOSE_CLAIMED = 'close.claimed.json' // the close ask, renamed by the window that took it
const FOCUS_ASK = 'focus.json' // {id, folder, at} (j348): Open on a session another window holds; FocusAsks takes it
const FOCUS_CLAIMED = 'focus.claimed.json' // the focus ask, renamed by the window that took it, read back, removed
const FOCUS_CLAIM_DEFER_MS = 1000 // j348 F3: a window without the session's tab waits this long, so one with it wins
const FOCUS_CLAIM_RETRY_MS = 500 // j348 F4: a refused rename (a lock, a scanner; not gone) is tried once more after this
const MOST_RAISED = 3 // at once; the mod already sums a crowd into one
const STATE_TIMEOUT_MS = 15_000 // sessions.py state reads the records and the files: seconds at most
const READY_TIMEOUT_MS = 15_000 // sessions.py ready --json reads the same, once per look while no board is found
const READY_GAP_START_MS = 60_000 // the same answer twice running: the next ask waits this long, then doubles to the cap
const READY_GAP_MAX_MS = 300_000
// Close's fresh sessions.py board --json (final review M-d): 0.3 s, 84 kB measured 2026-11-24; can take seconds (git
// lookups up to 5 s per idle review job), far past state's.
const CLOSE_CHECK_TIMEOUT_MS = 60_000
const BOARD_JSON_MAX = 64 * 1024 * 1024 // sessions.py board --json: 84 kB measured 2026-11-24; execFile's default is 1 MB
const OPEN_ALL_GAP_MS = 1_000 // open all: between two tabs, so each shown loads before the next takes the front
const OPEN_COMMAND = 'claude-vscode.editor.open' // Claude Code's undocumented open route (j347 route A)
const CLAUDE_CODE = 'anthropic.claude-code'
const ROUTES_SEEN = 'sinter.routesCheckedFor' // globalState: the Claude Code version sessions.py routes last ran for

// j347 D3: whether Claude Code still has the open command, per version. getCommands (registered commands) asked once
// Claude Code runs (it starts onStartupFinished); until that answer lands, its package.json's contributed commands say
// (sessions_routes reads the same). No Claude Code = has it (today's behaviour). Synchronous: reopen opens right after state.
class OpenRoute {
  declare version: string | null
  declare available: boolean | null
  declare asking: string | null // the version whose list is being read
  declare warned: Set<string> // versions this window warned of
  constructor() {
    this.version = null
    this.available = null
    this.asking = null
    this.warned = new Set()
  }

  installed(): vs.Extension<unknown> | undefined {
    return vscode.extensions.getExtension(CLAUDE_CODE)
  }

  current(): string | null {
    const found = this.installed()
    const version = found && found.packageJSON && found.packageJSON.version
    return typeof version === 'string' ? version : null
  }

  refresh(): void {
    const version = this.current()
    if (version !== this.version) {
      this.version = version
      this.available = null
    }
    const found = this.installed()
    if (!version || !found || !found.isActive || this.available !== null || this.asking === version) return
    this.asking = version
    void Promise.resolve(vscode.commands.getCommands(true)).then(list => {
      if (this.asking === version) this.asking = null
      if (this.version !== version) return
      this.available = list.includes(OPEN_COMMAND)
      if (!this.available) this.warn(version)
    }, () => {
      if (this.asking === version) this.asking = null
    })
  }

  warn(version: string): void {
    if (this.warned.has(version)) return
    this.warned.add(version)
    void vscode.window.showWarningMessage(openGoneWarning(version))
  }

  ok(): boolean {
    this.refresh()
    if (this.available !== null) return this.available
    const found = this.installed()
    if (!found || !this.version || contributesCommand(found.packageJSON, OPEN_COMMAND)) return true
    this.warn(this.version)
    return false
  }
}

// tmux on this machine: its version answers. Asked when a terminal is made, which is rare.
const hasTmux = (): boolean => {
  try {
    childProcess.execFileSync('tmux', ['-V'], { stdio: 'ignore', timeout: 3000 })
    return true
  } catch {
    return false
  }
}

// The shell a terminal runs, as far as known (j442): the one VS Code detected (`state.shell`, VS Code 1.98+, newer than
// these typings), else the one it was made with, else, on Windows, the default profile's name.
const shellOf = (terminal: vs.Terminal): string | null => {
  const detected = (terminal.state as { shell?: unknown } | undefined)?.shell
  if (typeof detected === 'string' && detected) return detected
  const options = terminal.creationOptions as { shellPath?: unknown } | undefined
  if (options && typeof options.shellPath === 'string' && options.shellPath) return options.shellPath
  if (process.platform !== 'win32') return null
  const profile = vscode.workspace.getConfiguration('terminal.integrated').get<unknown>('defaultProfile.windows')
  return typeof profile === 'string' && profile ? profile : null
}

// A Claude Code session tab; Claude Code's session tabs in this window.
const isClaudeTab = (tab: vs.Tab): boolean =>
  tab.input instanceof vscode.TabInputWebview && CLAUDE_PANEL.test(tab.input.viewType)
const claudeTabs = (): vs.Tab[] => vscode.window.tabGroups.all.flatMap(group => group.tabs).filter(isClaudeTab)

class BoardView implements vs.WebviewViewProvider {
  declare view: vs.WebviewView | null
  declare folder: string | null
  declare watched: [string, Listener][]
  declare lookAgain: ReturnType<typeof setTimeout> | null
  declare latest: DashboardData | null
  declare reopening: Map<string, number>
  declare reopenTerminal: ((id: string, name: string, cwd: string, folder: string, asked: boolean) => Promise<boolean>) | null
  declare closing: Set<string>
  declare openedHere: Set<string>
  declare frontPending: Set<string> // coordinator opens whose focus back is pending (focusback.ts): SeenStamp skips them
  declare focusBacks: Set<() => void> // those waits' end functions (focusback.ts), run on deactivate
  declare openingAll: boolean
  declare route: OpenRoute
  declare focusTimer: ReturnType<typeof setTimeout> | null // j348 D4: this window's focus ask, until taken or lapsed
  declare stopAbove: string // j348 F1: the walk-up for a board stops below this folder (home)
  declare readyAsk: number // j387 R15: the latest ready run; an older one's answer is dropped
  declare lastReady: { project: string; ready: Ready | null } | null // the last answer: the next look starts from it
  declare readyInFlight: string | null // the project a ready run is going for: no second run starts for it (5a m3)
  declare readyAfter: number // no new ask for lastReady's project before this time (ms): the answer keeps being the same
  declare readyGap: number // the wait that set readyAfter (0: none)

  constructor(stopAbove: string) {
    this.route = new OpenRoute()
    this.stopAbove = stopAbove
    this.readyAsk = 0
    this.lastReady = null
    this.readyInFlight = null
    this.readyAfter = 0
    this.readyGap = 0
    this.view = null
    this.folder = null
    this.watched = []
    this.lookAgain = null
    this.latest = null // the last data posted in: a run click is checked against it (S12)
    this.reopening = new Map() // session id -> until when another reopen of it is ignored (ms)
    this.reopenTerminal = null // j404 review I2: OpenRequests.reopen, set once it exists
    this.closing = new Set() // session ids whose close is being checked: a second click waits for the first
    // Session ids this window opened on the coordinator's ask (j169 D7): only these may it close on a close ask. Gone on
    // reload, as the processes it opened are.
    this.openedHere = new Set()
    this.frontPending = new Set()
    this.focusBacks = new Set()
    this.openingAll = false // open all is going through the tabs
    this.focusTimer = null
  }

  // The board shown here, and where focus asks are taken: held, else above a workspace folder (j348 C1).
  locate(): string | null {
    const roots = (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath)
    return this.locateHeld() || findFolderAbove(roots, p => fs.existsSync(p), this.stopAbove)
  }

  // The board this window holds: in a workspace folder or by the setting. Only such a window takes the terminal,
  // reopen and close asks, raises notices and stamps seen (j348 C1: as before the walk-up).
  locateHeld(): string | null {
    const setting = vscode.workspace.getConfiguration('claudeBoard').get('dashboardFolder', '')
    const roots = (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath)
    return findFolder(roots, setting, p => fs.existsSync(p))
  }

  // Every message to the page goes through here: the protocol is messages.ts.
  post(message: ExtensionMessage): void {
    void this.view?.webview.postMessage(message)
  }

  resolveWebviewView(view: vs.WebviewView): void {
    this.view = view
    view.onDidDispose(() => {
      this.stop()
      this.view = null
    })
    // The page asks for the data once it has loaded, including after the view was hidden and shown again.
    view.webview.onDidReceiveMessage((received: unknown) => {
      const message = received as PageMessage | null | undefined // webview content: each handler checks what it uses
      if (message && message.type === 'ready') this.send(true)
      if (message && message.type === 'open') this.openClicked(message.id, message.name)
      if (message && message.type === 'request') this.request(message)
      if (message && message.type === 'terminal') this.terminal(message.id)
      if (message && message.type === 'run') this.run(message.session, message.ask)
      if (message && message.type === 'reopen') this.reopen(message.id)
      if (message && message.type === 'close') this.close(message.id)
      if (message && message.type === 'openAll') void this.openAll()
    })
    this.show()
  }

  show(): void {
    if (!this.view) return
    this.stop()
    const roots = (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath)
    const found = this.locate()
    // R15: a window on a folder above projects: its one set-up child's board, or the list of several.
    const children = this.searchChildren(roots, found)
    const folder = found || (children.length === 1 ? boardIn(children[0]) : null)
    const webview = this.view.webview
    if (!folder || !fs.existsSync(path.join(folder, 'index.html'))) {
      this.folder = null
      webview.options = { enableScripts: false }
      const project = children.length > 1 ? null
        : children.length === 1 ? children[0] : found ? projectFolder(found, roots) : roots[0] || null
      const waiting: Waiting = { folder, children, project, script: sessionsScript(process.env, process.platform, os.homedir()).script }
      const last = this.lastReady && this.lastReady.project === project ? this.lastReady.ready : null
      this.showWaiting({ ...waiting, ready: last })
      if (project) this.askReady(project, waiting)
      this.lookAgain = setTimeout(() => this.show(), LOOK_AGAIN_MS)
      return
    }
    this.folder = folder
    const root = vscode.Uri.file(folder)
    webview.options = { enableScripts: true, localResourceRoots: [root] }
    webview.html = pageHtml(fs.readFileSync(path.join(folder, 'index.html'), 'utf8'), {
      styleUri: webview.asWebviewUri(vscode.Uri.joinPath(root, 'style.css')).toString(),
      scriptUri: webview.asWebviewUri(vscode.Uri.joinPath(root, 'app.js')).toString(),
      cspSource: webview.cspSource,
      nonce: crypto.randomBytes(16).toString('hex'),
    })
    this.watch(path.join(folder, 'board-data.js'), () => this.send(true))
    // The mod copies a new page in when it loads: show the new one.
    for (const file of PAGE_FILES) this.watch(path.join(folder, file), () => this.show())
    // A board shown from the one set-up child below: a second child, or a board of the folder's own, changes the look.
    if (!found) this.lookAgain = setTimeout(() => this.recheckChild(children[0]), LOOK_AGAIN_MS)
  }

  // j387 R15: set-up projects directly below the window's folders, only while no board is held or found above (5a m4: capped).
  searchChildren(roots: string[], found: string | null): string[] {
    return found ? [] : setUpChildren(roots, folder => fs.readdirSync(folder), p => fs.existsSync(p))
  }

  // The 30 s tick of a window showing a child's board: the same one child and no board of its own -> look again, else show.
  recheckChild(child: string): void {
    if (!this.view) return
    const roots = (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath)
    const now = this.searchChildren(roots, this.locate())
    if (now.length === 1 && now[0] === child) this.lookAgain = setTimeout(() => this.recheckChild(child), LOOK_AGAIN_MS)
    else this.show()
  }

  // The same page is not set again: each set reloads the view, and the look comes every 30 s.
  showWaiting(waiting: Waiting): void {
    if (!this.view || this.folder) return
    const html = waitingHtml(waiting)
    if (this.view.webview.html !== html) this.view.webview.html = html
  }

  // j387 R15: `sessions.py ready --json` in the project, the failed items and fixes put on the waiting page. Exit 1 =
  // not ready, its answer read the same; any other failure (no Python, a timeout, other text): today's note alone.
  // 5a m3: no second run while one is going for the project; while the answer stays the same, asks come further apart.
  askReady(project: string, waiting: Waiting): void {
    if (this.readyInFlight === project) return
    if (this.lastReady && this.lastReady.project === project && Date.now() < this.readyAfter) return
    const ask = ++this.readyAsk
    this.readyInFlight = project
    const { python, script } = sessionsScript(process.env, process.platform, os.homedir())
    const answer = (ready: Ready | null): void => {
      if (ask !== this.readyAsk) return
      this.readyInFlight = null
      const same = !!this.lastReady && this.lastReady.project === project && JSON.stringify(this.lastReady.ready) === JSON.stringify(ready)
      this.readyGap = same ? Math.min(this.readyGap ? this.readyGap * 2 : READY_GAP_START_MS, READY_GAP_MAX_MS) : 0
      this.readyAfter = Date.now() + this.readyGap
      this.lastReady = { project, ready }
      this.showWaiting({ ...waiting, ready })
    }
    try {
      childProcess.execFile(python, [script, 'ready', '--json'], { cwd: project, timeout: READY_TIMEOUT_MS, windowsHide: true },
        (error, stdout) => answer(!error || (error as { code?: unknown }).code === 1 ? parseReady(stdout) : null))
    } catch {
      answer(null) // could not start: today's note
    }
  }

  watch(file: string, onChange: () => void): void {
    const listener: Listener = (now, before) => {
      if (now.mtimeMs !== before.mtimeMs) onChange()
    }
    fs.watchFile(file, { interval: POLL_MS }, listener)
    this.watched.push([file, listener])
  }

  stop(): void {
    for (const [file, listener] of this.watched) fs.unwatchFile(file, listener)
    this.watched = []
    clearTimeout(this.lookAgain ?? undefined)
    this.lookAgain = null
  }

  // Post the data in; a file caught half-written is read again a second later, once.
  send(retry: boolean): void {
    if (!this.view || !this.folder) return
    let text
    try {
      text = fs.readFileSync(path.join(this.folder, 'board-data.js'), 'utf8')
    } catch {
      return // not written yet: the page says so
    }
    const data = parseData(text)
    if (data) {
      this.latest = data
      this.post({ type: 'board', data })
      this.postPending()
      this.postTerminals()
    } else if (retry) setTimeout(() => this.send(false), 1000)
  }

  // Which sessions on the board have a terminal open: the page marks their rows.
  postTerminals(): void {
    if (!this.view || !this.latest || !this.latest.board) return
    const board = this.latest.board
    const ids = [...(board.sessions || []), ...(board.coordinator ? [board.coordinator] : [])]
      .map(s => sessionOf(this.latest, s.id))
      .filter((s): s is SessionRef => Boolean(s && terminalFor(vscode.window.terminals, s.shortId)))
      .map(s => s.id)
    this.post({ type: 'terminals', ids })
  }

  // A session's own terminal (S11), opened in its project folder the first time; on Linux with tmux, attached to its
  // tmux session, which outlives it (user, 2026-10-15). Windows: VS Code's own terminals, which a window reload keeps.
  terminalOf(session: SessionRef, data: DashboardData | null, folder: string): vs.Terminal {
    const found = terminalFor(vscode.window.terminals, session.shortId)
    if (found) return found
    const roots = (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath)
    const tmux = process.platform !== 'win32' && hasTmux()
    if (process.platform !== 'win32' && !tmux)
      vscode.window.setStatusBarMessage('tmux not found: a plain terminal, which ends when it is closed.', 8000)
    const project = data && data.board ? data.board.projectName : null
    return vscode.window.createTerminal(terminalOptions(session, project, projectFolder(folder, roots), tmux))
  }

  // term: the session's Claude tab and its terminal together (user, 2026-10-14), the tab first so the terminal
  // keeps the focus; quiet when the tab is not in this window, as a run click is. The pane's ask brings its own data and
  // folder: the side bar may be closed.
  terminal(id: string, data: DashboardData | null = this.latest, folder: string | null = this.folder): void {
    if (!folder || typeof id !== 'string' || !SESSION_ID.test(id)) return
    const session = sessionOf(data, id)
    if (!session) return
    if (session.name) this.openSession(id, session.name, true)
    this.terminalOf(session, data, folder).show()
    this.postTerminals()
  }

  // A command a session asked the user to run, typed into its terminal unrun: the user reads it and presses Enter.
  // Only what the latest data still holds (S12), and only printable ASCII (S13), whatever the data file says. Whatever
  // the user had typed there is cleared first (j442), so the command lands alone.
  run(id: string, ask: AskRef): void {
    if (!this.folder || typeof id !== 'string' || !SESSION_ID.test(id)) return
    const session = askMatches(this.latest, id, ask)
    if (!session) {
      vscode.window.setStatusBarMessage('That request changed: look again.', 5000)
      return
    }
    if (!printable(ask.run)) {
      vscode.window.setStatusBarMessage('That command is not printable ASCII: nothing was typed.', 5000)
      return
    }
    if (session.name) this.openSession(id, session.name, true)
    const terminal = this.terminalOf(session, this.latest, this.folder)
    terminal.show()
    terminal.sendText(clearLineKeys(process.platform, shellOf(terminal)) + ask.run, false)
    this.postTerminals()
  }

  // A control's click (the day's limit and total, the budget's week): a request file in the board's `requests`
  // folder, which the coordinator mod gives to `sessions.py requests` within ten seconds. Written whole (a temporary
  // name, then renamed), so neither reads half of one.
  request(message: PageMessage): void {
    if (!this.view || !this.folder) return
    const now = Date.now()
    const body = requestBody(message, now)
    if (!body) return
    const folder = path.join(this.folder, 'requests')
    try {
      fs.mkdirSync(folder, { recursive: true })
    } catch {
      // writeAtomic says so below.
    }
    if (!writeAtomic(path.join(folder, requestName(now)), JSON.stringify(body)))
      vscode.window.setStatusBarMessage('Could not write the request: the board folder is read-only or gone.', 5000)
    this.postPending()
  }

  // How many requests wait for the coordinator mod: the page says so under its controls while any do.
  postPending(): void {
    if (!this.view || !this.folder) return
    let count = 0
    try {
      count = fs.readdirSync(path.join(this.folder, 'requests')).filter(name => name.endsWith('.json')).length
    } catch {
      // No folder: none ever written.
    }
    this.post({ type: 'pending', count })
  }

  // A closed session's conversation in a Claude tab (spec D3): only one the latest board lists as not running, with no
  // Claude tab of its name here, and only when `sessions.py state` says not running at that moment (S5): Claude Code
  // starts a second copy of a running one. One check at a time per session. The coordinator's ask (ReopenAsks) brings
  // its own data and folder: the side bar may be closed. Claude Code's editor.open has no way to keep the focus where
  // it is (j161 4b: it never passes preserveFocus). `asked`: the coordinator's ask, whose open, once it resolves, is
  // recorded as coordinator-opened (j169 D3) and gives the front back to the tab that held it (rev 3 R5: putBack);
  // a click keeps the new tab in front (the user asked for it).
  reopen(id: string, data: DashboardData | null = this.latest, folder: string | null = this.folder, asked = false): void {
    if (!folder || typeof id !== 'string' || !SESSION_ID.test(id)) return
    const allowed = reopenAllowed(data, id, claudeTabs().map(tab => tab.label))
    if ((this.reopening.get(id) || 0) > Date.now()) {
      // j427 review m1: this window checks or just started it; an ask says why, a click's second press stays quiet
      if (asked) this.notStarted(id, folder, true, allowed.ok ? `${allowed.name} is being opened in this window already.` : allowed.why)
      return
    }
    if (!allowed.ok) {
      this.notStarted(id, folder, asked, allowed.why)
      return
    }
    const { python, script } = sessionsScript(process.env, process.platform, os.homedir())
    const roots = (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath)
    const options = { cwd: projectFolder(folder, roots), timeout: STATE_TIMEOUT_MS, windowsHide: true }
    this.reopening.set(id, Infinity)
    childProcess.execFile(python, [script, 'state', id], options, (error, stdout) => {
      const said = String(stdout || '').trim()
      if (!error && said === 'not running') {
        // j365: another window's click or ask may have passed state too: one start across windows (board.ts)
        const lockAt = Date.now()
        if (takeReopenLock(fs, folder, id, lockAt, process.pid) === 'held') {
          this.reopening.delete(id)
          this.notStarted(id, folder, asked, `${allowed.name} is being opened in another window.`)
          return
        }
        const failed = (): void => dropReopenLock(fs, folder, id, lockAt, process.pid) // review m3: free it at once
        if (allowed.terminal) {
          this.reopening.set(id, Date.now() + REOPEN_HOLD_MS)
          void this.reopenTerminal?.(id, allowed.name, options.cwd, folder, asked).then(started => started, () => false)
            .then(started => {
              if (started) return
              failed()
              if (asked) this.recordRefused(id, folder, `Could not open ${allowed.name}'s terminal.`)
            })
        } else if (this.route.ok()) this.openInTab(id, allowed.name, folder, asked, failed)
        else {
          this.reopening.set(id, Date.now() + REOPEN_HOLD_MS)
          this.resumeInTerminal(id, allowed.name, folder, asked, failed)
        }
        return
      }
      this.reopening.delete(id)
      this.notStarted(id, folder, asked, reopenRefused(allowed.name, allowed.terminal === true, said))
    })
  }

  // j427: a reopen that did not start says why on the status bar; the coordinator's ask (`asked`) also in
  // reopen.refused.json, which Python's board shows (reopenWhy). A click's: the status bar only.
  notStarted(id: string, folder: string, asked: boolean, why: string): void {
    vscode.window.setStatusBarMessage(why, 5000)
    if (asked) this.recordRefused(id, folder, why)
  }

  // Why, by the claimed ask's id and at, while the claim still names this id (a later ask's is left alone). Review m2:
  // its own file, never the claim. Accepted: two windows' refusals race; the later write wins, and Python shows it only
  // while it matches the claim.
  recordRefused(id: string, folder: string, why: string): void {
    let text
    try {
      text = fs.readFileSync(path.join(folder, REOPEN_CLAIMED), 'utf8')
    } catch {
      return // gone: nothing holds the place to say why on
    }
    const refused = claimedRefusal(text, id, why, Date.now())
    if (refused !== null) writeAtomicRetried(path.join(folder, REOPEN_REFUSED), refused)
  }

  // reopen's open by Claude Code's command, after state said not running; `failed` frees its lock.
  openInTab(id: string, name: string, folder: string, asked: boolean, failed: () => void): void {
    const openedAt = Date.now() // before editor.open: a late resolve must not pass the start of the run it made
    this.reopening.set(id, openedAt + REOPEN_HOLD_MS)
    const before = asked ? beforeOpen() : null
    if (asked) this.frontPending.add(id) // m1: not stamped seen while its tab passes the front
    // In a promise: a synchronous throw is a failed open too (T6 re-review M2).
    void new Promise(resolve => resolve(vscode.commands.executeCommand(OPEN_COMMAND, id))).then(() => {
      if (asked) {
        try {
          this.recordOpened(id, folder, openedAt)
        } catch {
          // Final review M4: not expected (writeAtomic answers false); the wait below still runs and clears frontPending.
        }
        // R5 focus back (focusback.ts). By name, not tabOwner: the data lists it closed; reopenAllowed saw no Claude
        // tab of that name here, so one now is this open's.
        putBackAfterOpen(before, tab => isClaudeTab(tab) && Boolean(name) && tabNames(tab.label, name),
          () => this.frontPending.delete(id), this.focusBacks)
      } else this.forgetOpened(id, folder) // reopened by hand: the user's, never auto-closed (review M2)
    }, error => {
      failed()
      this.frontPending.delete(id)
      vscode.window.setStatusBarMessage(`Could not open ${name}.`, 5000)
      if (asked) this.recordRefused(id, folder, `Could not open ${name}: ${error instanceof Error ? error.message : String(error)}`)
    })
  }

  // j347 D3: Claude Code has no open command: the conversation resumes in a terminal of its own, in the project folder,
  // after state said not running. No tab, so never in opened.json (the close path closes Claude tabs only; an older
  // entry goes) and no focus back. The guard test (test_no_headless_model_call RESUME_TERMINAL) allows this one line.
  // `failed` frees its lock; `asked`: the coordinator's ask, whose failure says why (j427 review m1).
  resumeInTerminal(id: string, name: string | null, folder: string, asked: boolean, failed: () => void): void {
    this.forgetOpened(id, folder)
    const roots = (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath)
    const session = { id, name, shortId: id.slice(0, 8) }
    try {
      const terminal = vscode.window.createTerminal({ name: resumeTerminalName(session), cwd: projectFolder(folder, roots) })
      terminal.show()
      terminal.sendText('claude --resume ' + id)
    } catch (error) {
      failed()
      this.reopening.delete(id) // as a failed tab open: the next click tries again
      vscode.window.setStatusBarMessage(`Could not open ${name || session.shortId}.`, 5000)
      if (asked) this.recordRefused(id, folder, `Could not open ${name || session.shortId} in a terminal: ${error instanceof Error ? error.message : String(error)}`)
    }
  }

  // A coordinator-asked open that resolved (j169 D3): this window's set, and `opened.json` for Python's closeByCoordinator rule.
  // `openedAt` replaces any older entry of the id (review I1): every recorded open followed `state` = not running, so
  // it is a new run; an old entry (closed by hand, reload, quit since) would keep that run from ever auto-closing.
  // Entries past OPENED_KEEP_MS go. Unreadable or damaged: rewritten with this entry alone.
  recordOpened(id: string, folder: string, openedAt: number): void {
    this.openedHere.add(id)
    const kept = this.openedEntries(folder, Date.now())
    kept[id] = openedAt
    writeAtomic(path.join(folder, OPENED), JSON.stringify(kept))
  }

  // opened.json's entries younger than OPENED_KEEP_MS, ms integers; {} when missing or damaged.
  openedEntries(folder: string, now: number): Record<string, number> {
    let before: unknown = null
    try {
      before = JSON.parse(fs.readFileSync(path.join(folder, OPENED), 'utf8'))
    } catch {
      // None yet, or damaged: start again.
    }
    const kept: Record<string, number> = {}
    if (before && typeof before === 'object' && !Array.isArray(before))
      for (const [key, at] of Object.entries(before))
        if (typeof at === 'number' && Number.isFinite(at) && at > now - OPENED_KEEP_MS) kept[key] = Math.round(at)
    return kept
  }

  // Close (j161 Part 3, user 2026-11-23: an idle tab costs about 1 GB): one click on a canClose row closes that
  // session's one Claude tab here. Checked on the latest board (closeAllowed: canClose, not the coordinator, one tab
  // only it could own), then again on a fresh `sessions.py board --json`: `state` says only running or not, so the
  // fresh board's canClose is the busy and work re-check (idle long enough, nothing queued, sessions.py's rule). Only
  // the tab closes; nothing is killed.
  close(id: string, folder: string | null = this.folder): void {
    if (!folder || typeof id !== 'string' || !SESSION_ID.test(id) || this.closing.has(id)) return
    const allowed = closeAllowed(this.latest, id, claudeTabs().map(tab => tab.label))
    if (!allowed.ok) {
      vscode.window.setStatusBarMessage(allowed.why, 5000)
      return
    }
    this.closeFresh(id, allowed.name, folder, false)
  }

  // The coordinator's close ask (j169 D7), claimed by this window after its own checks (CloseAsks): the same fresh
  // board check as a click, plus that board's closeByCoordinator for the row.
  closeAsked(id: string, name: string, folder: string): void {
    if (this.closing.has(id)) return
    this.closeFresh(id, name, folder, true)
  }

  // Both closes: a fresh `sessions.py board --json`, then closeChecked.
  closeFresh(id: string, name: string, folder: string, auto: boolean): void {
    // Ledger 5 c1: the id leaves `closing` on every path, a synchronous execFile throw too: else Close is dead until reload.
    this.closing.add(id)
    let asked = false
    try {
      this.askBoard(folder, stdout => {
        try {
          this.closeChecked(id, name, stdout, auto ? folder : null)
        } finally {
          this.closing.delete(id)
        }
      })
      asked = true
    } catch {
      vscode.window.setStatusBarMessage(`Could not check ${name}: not closed.`, 5000)
    } finally {
      if (!asked) this.closing.delete(id)
    }
  }

  // The fresh `sessions.py board --json` the closes read (stdout; null: it failed). Throws as execFile does.
  askBoard(folder: string, done: (stdout: string | null) => void): void {
    const { python, script } = sessionsScript(process.env, process.platform, os.homedir())
    const roots = (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath)
    const options = { cwd: projectFolder(folder, roots), timeout: CLOSE_CHECK_TIMEOUT_MS, windowsHide: true, maxBuffer: BOARD_JSON_MAX }
    childProcess.execFile(python, [script, 'board', '--json'], options, (error, stdout) => done(error ? null : String(stdout || '')))
  }

  // j404 review I4: an opened terminal's close re-checks as the tab close does: the fresh row's closeByCoordinator.
  recheck(id: string, folder: string): Promise<boolean | null> {
    return new Promise(resolve => {
      try {
        this.askBoard(folder, stdout => {
          const board = freshBoard(stdout)
          resolve(board ? autoCloseMarked(board, id) : null)
        })
      } catch {
        resolve(null)
      }
    })
  }

  // Close, the fresh board read (null: it failed): closeAllowed again, then that one tab. Ledger 5 c3: a close that took
  // says so, as Reopen's messages do. `askFolder` set = the coordinator's close ask (j169 D7) from that board folder:
  // also the fresh row's closeByCoordinator (Python re-checks coordinator-opened, canClose, no stuck line or question,
  // not seen within USER_QUIET_MINUTES) and still this window's open; then, at the last instant (rev 3 R3b), never
  // the tab in front of a focused window: in use (VS Code has no other on-screen signal). Once closed, the id leaves
  // this window's set and opened.json (spec m2: kept until seen closed), so a later open records anew.
  closeChecked(id: string, name: string, stdout: string | null, askFolder: string | null = null): void {
    const board = freshBoard(stdout) // sessions.py board_data: the board as the mod posts it
    if (!board) {
      vscode.window.setStatusBarMessage(`Could not check ${name}: not closed.`, 5000)
      return
    }
    if (askFolder) {
      if (!autoCloseMarked(board, id) || !this.openedHere.has(id)) {
        vscode.window.setStatusBarMessage(`${name} is no longer marked auto close: not closed.`, 5000)
        return
      }
    }
    const tabs = claudeTabs()
    const again = closeAllowed({ board }, id, tabs.map(tab => tab.label))
    const tab = again.ok ? tabs.find(t => t.label === again.label) : undefined
    if (!again.ok || !tab) {
      vscode.window.setStatusBarMessage(again.ok ? `${name} is not open in this window.` : again.why, 5000)
      return
    }
    if (askFolder && tab.isActive && vscode.window.state.focused) {
      vscode.window.setStatusBarMessage(`${again.name} is in use: not closed.`, 5000)
      return
    }
    void Promise.resolve(vscode.window.tabGroups.close(tab)).then(closed => {
      if (closed === false) {
        vscode.window.setStatusBarMessage(`Could not close ${again.name}.`, 5000)
        return
      }
      if (askFolder) this.forgetOpened(id, askFolder)
      vscode.window.setStatusBarMessage(askFolder ? `Closed ${again.name} (coordinator).` : `Closed ${again.name}.`, 5000)
    }, () => vscode.window.setStatusBarMessage(`Could not close ${again.name}.`, 5000))
  }

  // A session no longer the coordinator's to close (closed by its ask, or reopened by hand): out of this window's set
  // and opened.json.
  forgetOpened(id: string, folder: string): void {
    this.openedHere.delete(id)
    const kept = this.openedEntries(folder, Date.now())
    if (!(id in kept)) return
    delete kept[id]
    writeAtomic(path.join(folder, OPENED), JSON.stringify(kept))
  }

  // open all (user, 2026-10-16): after a window reload the Claude tabs are back but each loads only once shown; this
  // shows each board session's tab here in turn, paced, the one in front at the press last. A session with no tab here
  // is left alone (reopen is its own). The page hears how far it got.
  async openAll(): Promise<void> {
    if (this.openingAll || !this.view) return
    const tabs = claudeTabs()
    const group = vscode.window.tabGroups.activeTabGroup
    const active = group && group.activeTab
    const front = active && tabs.some(tab => tab.label === active.label) ? active.label : null
    const targets = openAllTargets(this.latest, tabs.map(tab => tab.label), front).filter(t => SESSION_ID.test(t.id))
    const say = (done: number): void => this.post({ type: 'openAll', done, total: targets.length })
    if (targets.length && !this.route.ok()) { // j347 M3: a terminal resume beside an unloaded tab = a second copy
      vscode.window.setStatusBarMessage(noOpenCommandAll(this.route.version || ''), 5000)
      this.post({ type: 'openAll', done: 0, total: 0 })
      return
    }
    this.openingAll = true
    try {
      for (let done = 0; done < targets.length; done++) {
        if (done > 0) await new Promise(resolve => setTimeout(resolve, OPEN_ALL_GAP_MS))
        say(done)
        await Promise.resolve(vscode.commands.executeCommand(OPEN_COMMAND, targets[done].id)).catch(() => {})
      }
    } finally {
      this.openingAll = false
    }
    say(targets.length)
  }

  // Bring a session's Claude Code tab forward. Claude Code's own command reveals the tab when the session has one
  // here, but given a session open nowhere in this window it starts a second copy of it: so only a session with a
  // Claude tab of its name in this window is asked for. `quiet`: say nothing when it is not open here.
  openSession(id: string, name: string | null, quiet = false): void {
    if (typeof id !== 'string' || !SESSION_ID.test(id)) return
    if (typeof name !== 'string' || !name) { // no tab title to find it by (board truth §6)
      if (!quiet) vscode.window.setStatusBarMessage(`${id.slice(0, 8)} has no name yet, so its Claude tab cannot be found.`, 5000)
      return
    }
    if (!claudeTabs().some(tab => tabNames(tab.label, name))) {
      if (!quiet) vscode.window.setStatusBarMessage(`${name} is not open in this window.`, 5000)
      return
    }
    if (!this.route.ok()) { // j347 D3: a terminal resume here would start a second copy of the tab's session
      if (!quiet) vscode.window.setStatusBarMessage(noOpenCommand(this.route.version || '', name), 5000)
      return
    }
    void Promise.resolve(vscode.commands.executeCommand(OPEN_COMMAND, id)).catch(() =>
      vscode.window.setStatusBarMessage(`Could not bring ${name} forward.`, 5000))
  }

  // j348 D2: Open on a session with no Claude tab here whose space's first folder (targetFolder) is no folder of this
  // window: a focus ask for the window on that folder (FocusAsks), and VS Code asked to bring that window forward or open
  // one (forceNewWindow: without it this window would be replaced). Else as openSession. One ask at a time: a new click
  // replaces one not yet taken.
  openClicked(id: string, name: string | null): void {
    const folder = this.folder || this.locate()
    const target = folder && typeof id === 'string' && SESSION_ID.test(id) ? targetFolder(this.latest, id, folder) : null
    const roots = (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath)
    if (!folder || !target || typeof name !== 'string' || !name || claudeTabs().some(tab => tabNames(tab.label, name)) ||
      roots.some(root => sameFolder(root, target, process.platform))) {
      this.openSession(id, name)
      return
    }
    if (!fs.existsSync(target)) { // F5: VS Code would open a window on nothing
      vscode.window.setStatusBarMessage(`${target} is gone: open ${name} by hand.`, 5000)
      return
    }
    clearTimeout(this.focusTimer ?? undefined)
    this.focusTimer = null
    const file = path.join(folder, FOCUS_ASK)
    const text = JSON.stringify({ id, folder: target, at: new Date().toISOString() })
    if (!writeAtomic(file, text)) {
      vscode.window.setStatusBarMessage(`Could not ask for ${name}'s window: open it in ${target}.`, 5000)
      return
    }
    // D4: still there, this click's, after FOCUS_ASK_SECONDS: no window took it.
    // This click's ask removed: true when it was still there, untaken and not replaced.
    const withdraw = (): boolean => {
      try {
        if (fs.readFileSync(file, 'utf8') !== text) return false
        fs.unlinkSync(file)
        return true
      } catch {
        return false // taken, or replaced and gone
      }
    }
    const timer = setTimeout(() => {
      this.focusTimer = null
      if (withdraw()) vscode.window.setStatusBarMessage(`No window took ${name}: open it in ${target}.`, 5000)
    }, FOCUS_ASK_SECONDS * 1000)
    this.focusTimer = timer
    void new Promise(resolve => resolve(vscode.commands.executeCommand('vscode.openFolder', vscode.Uri.file(target),
      { forceNewWindow: true }))).catch(() => {
      // F5: no window comes for it: this click's timer and ask go, a newer click's stay.
      if (this.focusTimer === timer) {
        clearTimeout(timer)
        this.focusTimer = null
      }
      withdraw()
      vscode.window.setStatusBarMessage(`Could not open ${target}.`, 5000)
    })
    vscode.window.setStatusBarMessage(`Opening ${name} in its window (${path.basename(target)}).`, 5000)
  }

  // VS Code's theme, for the pages a browser opens: beside the board and any roadmap. A failed write: that tab keeps its own.
  // Only a window holding the board (j348 F6): one that found it above its folder writes nothing there.
  writeTheme(): void {
    const folder = this.locateHeld()
    if (!folder) return
    const kind = vscode.window.activeColorTheme?.kind
    const text = themeScript(vscode.workspace.getConfiguration().get('workbench.colorTheme'), kind === 1 || kind === 4) // Light, HighContrastLight
    for (const target of [folder, path.join(folder, '..', 'roadmap')]) {
      try {
        if (fs.existsSync(target) && (!fs.existsSync(path.join(target, 'theme.js')) || fs.readFileSync(path.join(target, 'theme.js'), 'utf8') !== text))
          fs.writeFileSync(path.join(target, 'theme.js'), text)
      } catch {
        // Read-only or gone: nothing to show it in.
      }
    }
  }

  openInBrowser(): void {
    this.writeTheme()
    const folder = this.folder || this.locate()
    if (!folder) {
      void vscode.window.showInformationMessage(
        'There is no session board yet. The coordinator mod writes it from the session that holds the coordinator role.')
      return
    }
    void vscode.env.openExternal(vscode.Uri.file(path.join(folder, 'index.html')))
  }

  // The page `sessions.py roadmap` writes, in the board's sibling folder.
  openRoadmap(): void {
    this.writeTheme()
    const folder = this.folder || this.locate()
    const page = folder ? path.join(folder, '..', 'roadmap', 'index.html') : null
    if (!page || !fs.existsSync(page)) {
      void vscode.window.showInformationMessage('No roadmap page yet: run sessions.py roadmap.')
      return
    }
    void vscode.env.openExternal(vscode.Uri.file(page))
  }
}

// A file in the board's folder, watched the side bar open or not; no board yet, looked for again every 30 s.
// `instant`: also the folder's change events, where the system gives them, so a change is seen at once, not at the
// next 3 s look (which stays, for a folder that gives none: a network drive, WSL on a Windows disk).
abstract class BoardFile {
  declare locate: () => string | null
  declare name: string
  declare instant: boolean
  declare file: string | null
  declare listener: Listener | null
  declare events: FSWatcher | null
  declare lookAgain: ReturnType<typeof setTimeout> | null

  constructor(locate: () => string | null, name: string, instant = false) {
    this.locate = locate // where the board is now
    this.name = name
    this.instant = instant
    this.file = null
    this.listener = null
    this.events = null
    this.lookAgain = null
  }

  abstract check(): void

  start(): void {
    this.stop()
    const folder = this.locate()
    if (!folder) {
      this.lookAgain = setTimeout(() => this.start(), LOOK_AGAIN_MS)
      return
    }
    this.file = path.join(folder, this.name)
    this.listener = (now, before) => {
      if (now.mtimeMs !== before.mtimeMs) this.check()
    }
    fs.watchFile(this.file, { interval: POLL_MS }, this.listener)
    if (this.instant) this.watchFolder(folder)
    this.check()
  }

  watchFolder(folder: string): void {
    try {
      this.events = fs.watch(folder, (_event, name) => {
        if (!name || name === this.name) this.check()
      })
      this.events.on('error', () => this.stopEvents())
    } catch {
      this.events = null
    }
  }

  stopEvents(): void {
    if (this.events) this.events.close()
    this.events = null
  }

  stop(): void {
    if (this.listener && this.file) fs.unwatchFile(this.file, this.listener)
    this.listener = null
    this.stopEvents()
    clearTimeout(this.lookAgain ?? undefined)
    this.lookAgain = null
  }
}

// The mod's notifications raised as VS Code ones, the side bar open or not: plain information messages, which hide
// by themselves into the bell. Two windows on one board share `notified.json`, so each notice comes once.
class Notices extends BoardFile {
  declare since: number

  constructor(locate: () => string | null) {
    super(locate, 'board-data.js')
    this.since = Date.now() // a notice from before this window opened is old news
  }

  check(): void {
    const mode = vscode.workspace.getConfiguration('claudeBoard').get('notify', 'remote')
    if (!this.file || !notifies(mode, vscode.env.remoteName)) return
    let data
    try {
      data = parseData(fs.readFileSync(this.file, 'utf8'))
    } catch {
      return
    }
    if (!data) return // caught half-written: the next rewrite brings it
    const shared = path.join(path.dirname(this.file), NOTIFIED)
    let shown = 0
    try {
      shown = Number(JSON.parse(fs.readFileSync(shared, 'utf8')).last) || 0
    } catch {
      // No window has raised one yet.
    }
    const { fresh, last } = freshNotices(data.mod.notices, { since: this.since, shown })
    if (last !== shown) writeAtomic(shared, JSON.stringify({ last }))
    for (const notice of fresh.slice(-MOST_RAISED)) void vscode.window.showInformationMessage(noticeMessage(notice))
  }
}

// An ask the mod writes beside the board's data, {id, at}: of two windows on one board only the one whose claim
// succeeds acts on it. A stale ask is claimed and dropped; one caught mid-write is left for its next change.
abstract class BoardAsk extends BoardFile {
  declare board: BoardView

  constructor(locate: () => string | null, name: string, board: BoardView) {
    super(locate, name, true) // a press waits on it (user, 2026-10-16: 3 s felt laggy)
    this.board = board
  }

  // Takes the ask from the other windows; false when another window took it first.
  abstract claim(file: string): boolean

  abstract act(id: string, data: DashboardData, folder: string): void

  // A claimed ask not acted on (stale, no board data): none of this kind says why.
  dropped(_id: string, _folder: string, _why: string): void {}

  check(): void {
    const file = this.file
    if (!file) return // not started: nothing to read
    let text
    try {
      text = fs.readFileSync(file, 'utf8')
    } catch {
      return // none waiting
    }
    const now = Date.now()
    const id = terminalAsk(text, now)
    if (id === undefined) return
    if (!this.claim(file)) return
    if (id) this.open(id, path.dirname(file), true)
    else {
      const stale = droppedAsk(text, now)
      if (stale) this.dropped(stale.id, path.dirname(file), stale.why)
    }
  }

  // The data caught half-written is read again a second later, once.
  open(id: string, folder: string, retry: boolean): void {
    const none = 'No board data could be read in this window: not opened.'
    let data = null
    try {
      data = parseData(fs.readFileSync(path.join(folder, 'board-data.js'), 'utf8'))
    } catch {
      this.dropped(id, folder, none)
      return
    }
    if (data) this.act(id, data, folder)
    else if (retry) setTimeout(() => this.open(id, folder, false), 1000)
    else this.dropped(id, folder, none)
  }
}

// The session pane's Open terminal (user, 2026-10-16): the window that deletes the ask opens that session's terminal
// as term does.
class TerminalAsks extends BoardAsk {
  constructor(locate: () => string | null, board: BoardView) {
    super(locate, TERMINAL_ASK, board)
  }

  claim(file: string): boolean {
    try {
      fs.unlinkSync(file)
      return true
    } catch {
      return false
    }
  }

  act(id: string, data: DashboardData, folder: string): void {
    this.board.terminal(id, data, folder)
  }
}

// The coordinator's reopen (j161): the window that renames reopen.json to reopen.claimed.json reopens the session as
// the Reopen click does, same checks. The rename replaces an earlier claimed file; it fails only when the ask is gone,
// taken by another window. The claimed file stays, opened or refused: Python counts it as the session's held place
// until it registers or the wait lapses, and the mod counts a refused one as a failed attempt.
class ReopenAsks extends BoardAsk {
  constructor(locate: () => string | null, board: BoardView) {
    super(locate, REOPEN_ASK, board)
  }

  claim(file: string): boolean {
    try {
      fs.renameSync(file, path.join(path.dirname(file), REOPEN_CLAIMED))
      return true
    } catch {
      return false
    }
  }

  act(id: string, data: DashboardData, folder: string): void {
    this.board.reopen(id, data, folder, true)
  }

  // j427 review m1: a claimed ask that opens nothing says why, as a refused reopen does.
  dropped(id: string, folder: string, why: string): void {
    this.board.recordRefused(id, folder, why)
  }
}

// The coordinator's close ask (j169 D7, `sessions.py close-ask` writes it): taken only by the window that opened that
// session on a coordinator ask (its `openedHere`) and holds its one Claude tab (closeAllowed on board-data.js, as
// BoardAsk.open reads it: never the side bar's `latest`). Any other window leaves the file alone, so a same-label tab
// elsewhere is never closed. Claim = rename to close.claimed.json, which stays, closed or refused. A stale ask: claimed
// and dropped by the owner window only.
class CloseAsks extends BoardAsk {
  declare terminals: OpenedTerminals

  constructor(locate: () => string | null, board: BoardView, terminals: OpenedTerminals) {
    super(locate, CLOSE_ASK, board)
    this.terminals = terminals
  }

  claim(file: string): boolean {
    try {
      fs.renameSync(file, path.join(path.dirname(file), CLOSE_CLAIMED))
      return true
    } catch {
      return false
    }
  }

  check(retry = true): void {
    const file = this.file
    if (!file) return
    let text
    try {
      text = fs.readFileSync(file, 'utf8')
    } catch {
      return // none waiting
    }
    let asked: unknown = null
    try {
      asked = JSON.parse(text)
    } catch {
      return // caught mid-write: left for its next change
    }
    const id = asked && typeof asked === 'object' && 'id' in asked && typeof asked.id === 'string' ? asked.id : null
    if (id && this.terminals.holds(id)) { // j404 route D: a session opened in a terminal (openrequests.ts); none here: its tab
      void this.terminals.closeAsked(text, id, path.dirname(file), () => this.claim(file))
        .then(taken => { if (!taken) this.tabAsk(file, text, id, retry) }, () => {})
      return
    }
    if (id) this.tabAsk(file, text, id, retry)
  }

  // The ask for a Claude tab this window opened (openedHere).
  tabAsk(file: string, text: string, id: string, retry: boolean): void {
    if (!this.board.openedHere.has(id)) return // not this window's open: another window's, or none
    if (terminalAsk(text, Date.now()) !== id) {
      if (this.claim(file)) vscode.window.setStatusBarMessage('A close ask came too late: not acted on.', 5000)
      return
    }
    const folder = path.dirname(file)
    let data = null
    try {
      data = parseData(fs.readFileSync(path.join(folder, 'board-data.js'), 'utf8'))
    } catch {
      return // no board data: nothing to check against
    }
    if (!data) {
      if (retry) setTimeout(() => this.check(false), 1000) // caught half-written: once more a second later
      return
    }
    const allowed = closeAllowed(data, id, claudeTabs().map(tab => tab.label))
    if (!allowed.ok) return // no tab of it here (or one it cannot tell apart): another window may hold it
    if (this.claim(file)) this.board.closeAsked(id, allowed.name, folder)
  }

  act(): void {
    // check() acts itself: its ownership checks come before the claim.
  }
}

// j348 D3: Open on another window's board (focus.json, BoardView.openClicked): taken only by a window with the ask's
// folder among its workspace folders (sameFolder), while fresh (FOCUS_ASK_SECONDS: a window just opened for it is still
// starting). A window holding the session's tab claims at once; one without waits FOCUS_CLAIM_DEFER_MS and looks again,
// so the tab's window wins (F3). Claim = rename to focus.claimed.json, read back, removed (F2). That window comes
// forward, then brings the session's tab forward, or with none here reopens it as a Reopen click does (state first;
// never recorded as the coordinator's). A stale ask: removed by any window, acted on by none.
class FocusAsks extends BoardAsk {
  declare waits: Set<ReturnType<typeof setTimeout>> // a deferred look or a claim retry, cleared on stop

  constructor(locate: () => string | null, board: BoardView) {
    super(locate, FOCUS_ASK, board)
    this.waits = new Set()
  }

  // Renamed: true; gone (another window took it): false; any other refusal is thrown, for one retry (F4).
  claim(file: string): boolean {
    try {
      fs.renameSync(file, path.join(path.dirname(file), FOCUS_CLAIMED))
      return true
    } catch (error) {
      if (error && typeof error === 'object' && 'code' in error && error.code === 'ENOENT') return false
      throw error
    }
  }

  later(run: () => void, ms: number): void {
    const wait = setTimeout(() => {
      this.waits.delete(wait)
      run()
    }, ms)
    this.waits.add(wait)
  }

  stop(): void {
    super.stop()
    for (const wait of this.waits) clearTimeout(wait)
    this.waits.clear()
  }

  // `waited`: the ask this window deferred on or failed to rename; the same ask still there and fresh is claimed now.
  // `retried`: its rename was refused once already.
  check(waited?: string, retried = false): void {
    const file = this.file
    if (!file) return
    let text
    try {
      text = fs.readFileSync(file, 'utf8')
    } catch {
      return // none waiting
    }
    const ask = focusAsk(text, Date.now())
    if (ask === undefined || ask === null) return // caught mid-write, or late: the asking window's timer removes it
    if (ask === 'expired') {
      try {
        fs.unlinkSync(file)
      } catch {
        // another window removed it first
      }
      return
    }
    const roots = (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath)
    if (!roots.some(root => sameFolder(root, ask.folder, process.platform))) return // another window's
    if (waited !== text && !this.tabHere(ask.id, path.dirname(file))) {
      this.later(() => this.check(text), FOCUS_CLAIM_DEFER_MS)
      return
    }
    try {
      if (!this.claim(file)) return
    } catch {
      if (!retried) this.later(() => this.check(text, true), FOCUS_CLAIM_RETRY_MS)
      return
    }
    // F2: acted on only when the ask renamed is the one read: not one written between the read and the rename.
    const claimed = path.join(path.dirname(file), FOCUS_CLAIMED)
    let taken = null
    try {
      taken = fs.readFileSync(claimed, 'utf8')
    } catch {
      // gone: nothing to compare
    }
    try {
      fs.unlinkSync(claimed) // nothing reads it
    } catch {
      // already gone
    }
    if (taken === text && SESSION_ID.test(ask.id)) this.open(ask.id, path.dirname(file), true)
  }

  // Whether this window holds the session's Claude tab, by its name in the board data; data unreadable: no.
  tabHere(id: string, folder: string): boolean {
    let data = null
    try {
      data = parseData(fs.readFileSync(path.join(folder, 'board-data.js'), 'utf8'))
    } catch {
      return false
    }
    const name = data ? sessionOf(data, id)?.name : undefined
    return !!name && claudeTabs().some(tab => tabNames(tab.label, name))
  }

  act(id: string, data: DashboardData, folder: string): void {
    try {
      void Promise.resolve(vscode.commands.executeCommand('workbench.action.focusWindow')).catch(() => {})
    } catch {
      // coming forward is a nicety: the tab still opens
    }
    const name = sessionOf(data, id)?.name
    if (name && claudeTabs().some(tab => tabNames(tab.label, name))) this.board.openSession(id, name)
    else this.board.reopen(id, data, folder, false)
  }
}

// j209 U2: the Claude tab in front is stamped seen (`seen.json`) on a start, on each window state change, on a tab
// change, and every SEEN_STAMP_MS, only while focused AND active (`focused` = OS foreground only: a window left in front
// is not in use, final review I1; `active` = interacted with lately: VS Code drops it after a short idle). Stamped for
// the one board session owning its label (tabOwner) on the board data this window holds (`latest`: BoardView's, posted
// to its view; review M4: no file read per tab event; none held: board-data.js read); none or two owners: nothing.
// Python's finished_unseen and closeByCoordinator read the stamps. No board folder: nothing written. No presence file
// (j169 rev 3 R4: automation is the same at the PC and away).
class SeenStamp {
  declare locate: () => string | null
  declare latest: () => DashboardData | null
  declare pending: (id: string) => boolean
  declare terminalSession: () => Promise<string | null> // j404: the session the active opened terminal runs
  declare timer: ReturnType<typeof setInterval> | null

  constructor(locate: () => string | null, latest: () => DashboardData | null, pending: (id: string) => boolean,
    terminalSession: () => Promise<string | null>) {
    this.pending = pending
    this.terminalSession = terminalSession
    this.locate = locate
    this.latest = latest
    this.timer = null
  }

  start(): void {
    this.stop()
    this.write(vscode.window.state)
    this.timer = setInterval(() => this.write(vscode.window.state), SEEN_STAMP_MS)
  }

  write(state: vs.WindowState): void {
    if (!state.focused || !state.active) return
    const folder = this.locate()
    if (!folder) return
    this.stampSeen(folder)
  }

  stampSeen(folder: string): void {
    const group = vscode.window.tabGroups.activeTabGroup
    const front = group && group.activeTab
    if (!front || !isClaudeTab(front)) {
      void this.terminalSession().then(id => { if (id) this.stamp(folder, id) }, () => {})
      return
    }
    const id = tabOwner(this.latest() ?? this.readBoard(folder), front.label)
    if (!id || !SESSION_ID.test(id) || this.pending(id)) return
    this.stamp(folder, id)
  }

  stamp(folder: string, id: string): void {
    const file = path.join(folder, SEEN)
    let text: string | null = null
    try {
      text = fs.readFileSync(file, 'utf8')
    } catch {
      text = null // none yet
    }
    writeAtomic(file, seenMerge(text, id, Date.now()))
  }

  // The board view never opened since a reload: no data held, so board-data.js once; unreadable -> null.
  readBoard(folder: string): DashboardData | null {
    try {
      return parseData(fs.readFileSync(path.join(folder, 'board-data.js'), 'utf8'))
    } catch {
      return null
    }
  }

  stop(): void {
    if (this.timer) clearInterval(this.timer)
    this.timer = null
  }
}

// A lost race between two windows costs one notice raised twice; a half-written note is never read. The temporary
// name ends `.tmp`, never `.json`: no reader of `requests/` takes it. False when it could not be written.
const atomicTemp = (file: string): string => `${file}.${process.pid}.tmp`
const writeAtomic = (file: string, text: string): boolean => {
  const temp = atomicTemp(file)
  try {
    fs.writeFileSync(temp, text)
    fs.renameSync(temp, file)
    return true
  } catch {
    return false // read-only or gone: a notice is still raised
  }
}
// j427 review m2: writeAtomic tried once more after REFUSED_RETRY_MS; both failed: its temporary file removed.
const writeAtomicRetried = (file: string, text: string): void => {
  if (writeAtomic(file, text)) return
  setTimeout(() => {
    if (writeAtomic(file, text)) return
    try {
      fs.rmSync(atomicTemp(file), { force: true })
    } catch {
      // Held open: left, as before this retry.
    }
  }, REFUSED_RETRY_MS)
}

// j347 D3: a Claude Code version not seen before: its command list is read, and sessions.py routes re-checks both open
// routes in the background so its record (claude-routes.json) follows the install. Output ignored: restore reads the record.
function followClaudeCode(context: vs.ExtensionContext, route: OpenRoute): void {
  route.refresh()
  const version = route.current()
  if (!version || context.globalState.get(ROUTES_SEEN) === version) return
  void context.globalState.update(ROUTES_SEEN, version)
  const { python, script } = sessionsScript(process.env, process.platform, os.homedir())
  try {
    childProcess.execFile(python, [script, 'routes'], { timeout: STATE_TIMEOUT_MS, windowsHide: true }, () => {})
  } catch {
    // Could not start: restore checks again itself when it runs.
  }
}

// `stopAbove`: VS Code passes none (home); a test passes its own temp folder.
function activate(context: vs.ExtensionContext, stopAbove: string = os.homedir()): void {
  const board = new BoardView(stopAbove)
  followClaudeCode(context, board.route)
  const notices = new Notices(() => board.locateHeld())
  const asks = new TerminalAsks(() => board.locateHeld(), board)
  const reopens = new ReopenAsks(() => board.locateHeld(), board)
  const opens = new OpenRequests({ // j404 route D: `sessions.py open` requests -> a terminal running `launch`
    fs, now: () => Date.now(), locate: () => board.locateHeld(), window: vscode.window, state: context.workspaceState,
    roots: () => (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath), env: process.env,
    platform: process.platform, home: os.homedir(), hasTmux, status: text => vscode.window.setStatusBarMessage(text, 5000),
    recordOpened: (id, folder, at) => board.recordOpened(id, folder, at), forgetOpened: (id, folder) => board.forgetOpened(id, folder),
    exec: runFile, recheck: (id, folder) => board.recheck(id, folder),
  })
  board.reopenTerminal = (id, name, cwd, folder, asked) => opens.reopen(id, name, cwd, folder, asked)
  const closes = new CloseAsks(() => board.locateHeld(), board, opens)
  const focuses = new FocusAsks(() => board.locate(), board)
  const seen = new SeenStamp(() => board.locateHeld(), () => board.latest, id => board.frontPending.has(id),
    () => opens.activeSession())
  notices.start()
  asks.start()
  reopens.start()
  closes.start()
  focuses.start()
  seen.start()
  opens.start(POLL_MS)
  board.writeTheme()
  context.subscriptions.push(
    vscode.window.registerWebviewViewProvider('claudeBoard.view', board),
    vscode.commands.registerCommand('claudeBoard.openInBrowser', () => board.openInBrowser()),
    vscode.commands.registerCommand('claudeBoard.openRoadmap', () => board.openRoadmap()),
    vscode.workspace.onDidChangeConfiguration(e => {
      if (e.affectsConfiguration('workbench.colorTheme')) board.writeTheme()
      if (!e.affectsConfiguration('claudeBoard')) return
      board.show()
      notices.start()
      asks.start()
      reopens.start()
      closes.start()
      focuses.start()
      seen.start()
    }),
    vscode.workspace.onDidChangeWorkspaceFolders(() => {
      board.show()
      notices.start()
      asks.start()
      reopens.start()
      closes.start()
      focuses.start()
      seen.start()
    }),
    // j404 review I3: what moves the focus off an opened terminal (a new front tab: in seen's tab listeners, first).
    vscode.window.onDidChangeActiveTextEditor(() => opens.editorFocused()),
    vscode.window.onDidChangeTextEditorSelection(() => opens.editorFocused()),
    vscode.window.onDidChangeWindowState(state => seen.write(state)),
    vscode.window.tabGroups.onDidChangeTabs(() => { // j209: the tab in front seen
      opens.frontTabChanged(vscode.window.tabGroups.activeTabGroup)
      seen.write(vscode.window.state)
    }),
    vscode.window.tabGroups.onDidChangeTabGroups(() => {
      opens.frontTabChanged(vscode.window.tabGroups.activeTabGroup)
      seen.write(vscode.window.state)
    }),
    vscode.window.onDidOpenTerminal(() => board.postTerminals()),
    vscode.window.onDidCloseTerminal(() => board.postTerminals()),
    vscode.window.onDidCloseTerminal(terminal => void opens.terminalClosed(terminal)),
    vscode.window.onDidChangeActiveTerminal(terminal => { // j404: an opened terminal in front, seen
      opens.terminalFocused(terminal)
      seen.write(vscode.window.state)
    }),
    vscode.extensions.onDidChange(() => followClaudeCode(context, board.route)),
    { dispose: () => board.stop() },
    { dispose: () => { for (const end of [...board.focusBacks]) end() } },
    { dispose: () => notices.stop() },
    { dispose: () => asks.stop() },
    { dispose: () => reopens.stop() },
    { dispose: () => closes.stop() },
    { dispose: () => focuses.stop() },
    { dispose: () => clearTimeout(board.focusTimer ?? undefined) },
    { dispose: () => seen.stop() },
    { dispose: () => opens.stop() },
  )
}

function deactivate(): void {}

module.exports = { activate, deactivate }
