// The session board in VS Code's secondary side bar: the coordinator mod's page (coordinator/dashboard), shown in a
// webview from the project's `.claude/session-roles/dashboard`, with its data posted in whenever the mod rewrites
// board-data.js. A mod cannot draw in VS Code; this small extension is the drawing surface. In a remote window it
// also raises the mod's notifications, which the system would show on the remote machine.
'use strict'

import type * as vs from 'vscode'
import type { DashboardData } from '../coordinator/hooks/board'
import type { AskRef, BoardApi, SessionRef } from './board'
import type { ExtensionMessage, PageMessage } from './messages'
import type { OffersApi } from './offers'
import type { SeatMoveApi } from './seatMove'
import type { SeatPressApi } from './seatPress'
import type { SeatAskApi } from './seatAsk'
import type { BoardBeatApi } from './boardBeat'
import type { PressAskApi } from './pressAsk'
import type { SeatBackupApi } from './seatBackup'
import type { OlderWindowApi } from './olderWindow'
import type { ArchiveSettingApi } from './archiveSetting'
import type { OpenRequestsApi } from './openrequests'
import type { Ready, Waiting, WaitingApi } from './waiting'
import type { AsksApi, Listener } from './asks'
import type { AtomicApi } from './atomic'
import type { AppearanceApi, Appearance } from './appearance'
import type { PageThemeApi } from './themeFiles'
import type { ReopenApi } from './reopen'
import type { RouteApi } from './route'
import type { SeenApi } from './seen'
import type { SinterLevelApi } from './sinterLevel'
import type { SinterUpdateApi } from './sinterUpdate'
import type { TerminalEnvApi } from './terminalEnv'
import type { BoardHost, ViewPlacesApi } from './viewPlaces'

const vscode: typeof import('vscode') = require('vscode')
const fs: typeof import('node:fs') = require('node:fs')
const path: typeof import('node:path') = require('node:path')
const { isOwnFolder }: import('./ownfolder.ts').OwnFolderApi = require('./ownfolder.js')
const crypto: typeof import('node:crypto') = require('node:crypto')
const os: typeof import('node:os') = require('node:os')
const childProcess: typeof import('node:child_process') = require('node:child_process') // called through the module, so a test's stand-in is seen
const {
  parseData, pageHtml, themeScript, findFolder, requestBody, requestName, terminalFor, sessionOf, askMatches, printable,
  projectFolder, tabNames, sessionsScript, closeAllowed, terminalOptions, openAllTargets, clearLineKeys, noOpenCommand,
  noOpenCommandAll, targetFolder, sameFolder, FOCUS_ASK_SECONDS, findFolderAbove, boardIn, freshBoard, autoCloseMarked,
  capCommand, capWarning, CAP_TERMINAL, chatOpener,
}: BoardApi = require('./board.js')
const { parseReady, setUpChildren, waitingHtml }: WaitingApi = require('./waiting.js')
const { Offers, recordAsked }: OffersApi = require('./offers.js')
const { SeatMove }: SeatMoveApi = require('./seatMove.js')
const { SeatPress, runPress, proveStart, canProve, COMMAND: MOVE_SEAT }: SeatPressApi = require('./seatPress.js')
const { SeatAsk }: SeatAskApi = require('./seatAsk.js')
const { BoardBeat, beatCall, pendingCount, withoutMarks }: BoardBeatApi = require('./boardBeat.js')
const { PressAsk, canPress }: PressAskApi = require('./pressAsk.js')
const { SeatBackup, COMMAND: PICK_BACKUP }: SeatBackupApi = require('./seatBackup.js')
const { startOlderWindow }: OlderWindowApi = require('./olderWindow.js')
const { archiveQuestion }: ArchiveSettingApi = require('./archiveSetting.js')
const { OpenRequests, runFile, OPEN_DROPPED_ENV }: OpenRequestsApi = require('./openrequests.js')
const {
  LOOK_AGAIN_MS, POLL_MS, FOCUS_ASK, Notices, OfferNudge, TerminalAsks, ReopenAsks, CloseAsks, FocusAsks,
}: AsksApi = require('./asks.js')
const { writeAtomic }: AtomicApi = require('./atomic.js')
const { BoardTab }: ViewPlacesApi = require('./viewPlaces.js')
const { appearance }: AppearanceApi = require('./appearance.js')
const { publishTheme, selection, themeRoots }: PageThemeApi = require('./themeFiles.js')
const { STATE_TIMEOUT_MS, Reopener, pythonNow }: ReopenApi = require('./reopen.js')
const { SESSION_ID, OPEN_COMMAND, claudeTabs }: RouteApi = require('./route.js')
const { SeenStamp }: SeenApi = require('./seen.js')
const { installedClone, startSinterUpdates }: SinterUpdateApi = require('./sinterUpdate.js')
const { levelAsker }: SinterLevelApi = require('./sinterLevel.js')
const { withoutFolderPrograms }: TerminalEnvApi = require('./terminalEnv.js')
type OpenRoute = InstanceType<RouteApi['OpenRoute']>

const PAGE_FILES = ['index.html', 'style.css', 'app.js']
const BEAT_TIMEOUT_MS = 75_000 // sessions.py beat ends itself after 60 s, never in the middle of a write of the store
const COUNT_AGAIN_MS = 60_000
const READY_TIMEOUT_MS = 15_000 // sessions.py ready --json reads the same, once per look while no board is found
const READY_GAP_START_MS = 60_000 // the same answer twice running: the next ask waits this long, then doubles to the cap
const READY_GAP_MAX_MS = 300_000
// Close's fresh sessions.py board --json (final review M-d): 0.3 s, 84 kB measured 2026-11-24; can take seconds (git
// lookups up to 5 s per idle review job), far past state's.
const CLOSE_CHECK_TIMEOUT_MS = 60_000
const DECLINED_OFFERS = 'sinter.declinedOffers' // globalState: uuids answered Not now
const DECLINED_SEAT_MOVES = 'sinter.declinedSeatMoves' // globalState: seatMove.ts keys answered Not now
const ASKED_SEAT = 'sinter.askedSeat' // globalState: seatAsk.ts questions shown, in any window
const ASKED_PRESSES = 'sinter.askedPresses' // globalState: pressAsk.ts's, the same way
const TOLD_BACKUP = 'sinter.toldBackup' // globalState: seatBackup.ts's moves said and asked back, the same way
const DECLINED_KEPT = 50
const BOARD_JSON_MAX = 64 * 1024 * 1024 // sessions.py board --json: 84 kB measured 2026-11-24; execFile's default is 1 MB
const OPEN_ALL_GAP_MS = 1_000 // open all: between two tabs, so each shown loads before the next takes the front
const ROUTES_SEEN = 'sinter.routesCheckedFor' // globalState: the Claude Code version sessions.py routes last ran for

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

class BoardView extends Reopener implements vs.WebviewViewProvider {
  declare hosts: BoardHost[] // j528: the side bar view and the editor tab show the same page
  declare folder: string | null
  declare watched: [string, Listener][]
  declare countAgain: ReturnType<typeof setTimeout> | null
  declare lookAgain: ReturnType<typeof setTimeout> | null
  declare latest: DashboardData | null
  declare held: { folder: string; project: string } | null
  declare disposed: boolean
  declare openingAll: boolean
  declare focusTimer: ReturnType<typeof setTimeout> | null // j348 D4: this window's focus ask, until taken or lapsed
  declare stopAbove: string // j348 F1: the walk-up for a board stops below this folder (home)
  declare readyAsk: number // j387 R15: the latest ready run; an older one's answer is dropped
  declare lastReady: { project: string; ready: Ready | null } | null // the last answer: the next look starts from it
  declare readyInFlight: string | null // the project a ready run is going for: no second run starts for it (5a m3)
  declare readyAfter: number // no new ask for lastReady's project before this time (ms): the answer keeps being the same
  declare readyGap: number // the wait that set readyAfter (0: none)

  declare preferences: Appearance
  declare painted: boolean
  declare publicationRoots: () => string[]
  declare updateSinter: () => void // the page's Update Sinter button: activate sets it (sinterUpdate.ts ask)
  declare askLevel: (level: unknown) => void // the page's level buttons: activate sets it (sinterLevel.ts)
  declare askOffer: (uuid: string, folder: string) => void // an offered session's button: activate sets it (offers.ts)
  declare requested: (folder: string) => void // a request was written: activate sets it (boardBeat.ts)

  constructor(stopAbove: string, preferences: Appearance, roots: () => string[]) {
    super()
    this.preferences = preferences
    this.publicationRoots = roots
    this.updateSinter = () => {}
    this.askLevel = () => {}
    this.askOffer = () => {}
    this.requested = () => {}
    this.painted = false
    this.stopAbove = stopAbove
    this.readyAsk = 0
    this.lastReady = null
    this.readyInFlight = null
    this.readyAfter = 0
    this.readyGap = 0
    this.hosts = []
    this.folder = null
    this.watched = []
    this.lookAgain = null
    this.latest = null // the last data posted in: a run click is checked against it (S12)
    this.held = null
    this.disposed = false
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

  // The side bar can close or reload without detaching the board. Only a change of holder, project
  // or extension lifetime ends an automatic request. Consult the current roots again at each reply.
  automaticFolder(removed: readonly vs.WorkspaceFolder[] = []): string | null {
    const located = this.disposed ? null : this.locateHeld()
    const folder = located && path.join(located, '.') // like the ask file's dirname, even with a trailing separator
    const project = folder && projectFolder(folder, (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath))
    const old = this.held
    if (old && folder && project && sameFolder(folder, old.folder, process.platform)
      && sameFolder(project, old.project, process.platform)
      && !removed.some(f => sameFolder(f.uri.fsPath, old.project, process.platform))) return old.folder
    if (old) {
      for (const id of this.automaticChecks.keys()) this.cancelAutomatic(id)
      this.openedHere.clear()
    }
    this.held = folder && project ? { folder, project } : null
    return folder
  }

  // The first live host; null: no page shown, nothing polled.
  get view(): BoardHost | null {
    return this.hosts[0] || null
  }

  // Every message to the page goes through here, to each host: the protocol is messages.ts.
  post(message: ExtensionMessage): void {
    for (const host of this.hosts) void host.webview.postMessage(message)
  }

  resolveWebviewView(view: vs.WebviewView): void {
    this.attach(view)
  }

  // One handler for every host; polling stops with the last host. A later host gets the shown page alone: a repaint
  // would reload the others.
  attach(host: BoardHost): void {
    const first = !this.hosts.length
    this.hosts.push(host)
    host.onDidDispose(() => {
      this.hosts = this.hosts.filter(other => other !== host)
      if (!this.hosts.length) this.stop()
    })
    // The page asks for the data once it has loaded, including after the view was hidden and shown again.
    host.webview.onDidReceiveMessage((received: unknown) => {
      const message = received as PageMessage | null | undefined // webview content: each handler checks what it uses
      if (message && message.type === 'ready') {
        this.send(true)
        this.paintSidebar()
      }
      if (message && message.type === 'open') this.openClicked(message.id, message.name)
      if (message && message.type === 'request') this.request(message)
      if (message && message.type === 'terminal') this.terminal(message.id)
      if (message && message.type === 'run') this.run(message.session, message.ask)
      if (message && message.type === 'reopen') this.reopen(message.id)
      if (message && message.type === 'close') this.close(message.id)
      if (message && message.type === 'openAll') void this.openAll()
      if (message && message.type === 'setCap') this.setCap(message.provider, message.usd)
      if (message && message.type === 'updateSinter') this.updateSinter()
      if (message && message.type === 'setLevel') this.askLevel(message.level)
      if (message && message.type === 'offer' && this.folder) this.askOffer(message.uuid, this.folder)
    })
    if (first || !this.folder) this.show()
    else this.paintPage(host.webview, this.folder)
  }

  show(): void {
    if (!this.view) return
    this.stop()
    const roots = (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath)
    const found = this.locate()
    // R15: a window on a folder above projects: its one set-up child's board, or the list of several.
    const children = this.searchChildren(roots, found)
    const picked = found || (children.length === 1 ? boardIn(children[0]) : null)
    const folder = picked && isOwnFolder(picked) ? picked : null // a linked one is no board of Sinter's
    if (!folder || !fs.existsSync(path.join(folder, 'index.html'))) {
      this.folder = null
      for (const host of this.hosts) host.webview.options = { enableScripts: false }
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
    for (const host of this.hosts) this.paintPage(host.webview, folder)
    this.watch(path.join(folder, 'board-data.js'), () => this.send(true))
    // The mod copies a new page in when it loads: show the new one.
    for (const file of PAGE_FILES) this.watch(path.join(folder, file), () => this.show())
    // A board shown from the one set-up child below: a second child, or a board of the folder's own, changes the look.
    if (!found) this.lookAgain = setTimeout(() => this.recheckChild(children[0]), LOOK_AGAIN_MS)
  }

  // The board page in one host, its files from that webview's own URIs.
  paintPage(webview: vs.Webview, folder: string): void {
    const root = vscode.Uri.file(folder)
    // The bundled fonts sit beside the page (style.css: ../roadmap/fonts): outside the roots the webview refuses them.
    webview.options = { enableScripts: true, localResourceRoots: [root, vscode.Uri.file(path.join(folder, '..', 'roadmap', 'fonts'))] }
    webview.html = pageHtml(fs.readFileSync(path.join(folder, 'index.html'), 'utf8'), {
      styleUri: webview.asWebviewUri(vscode.Uri.joinPath(root, 'style.css')).toString(),
      scriptUri: webview.asWebviewUri(vscode.Uri.joinPath(root, 'app.js')).toString(),
      cspSource: webview.cspSource,
      nonce: crypto.randomBytes(16).toString('hex'),
    })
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
    for (const host of this.hosts) if (host.webview.html !== html) host.webview.html = html
  }

  // j387 R15: `sessions.py ready --json` in the project, the failed items and fixes put on the waiting page. Exit 1 =
  // not ready, its answer read the same; any other failure (no Python, a timeout, other text): today's note alone.
  // 5a m3: no second run while one is going for the project; while the answer stays the same, asks come further apart.
  askReady(project: string, waiting: Waiting): void {
    if (this.readyInFlight === project) return
    if (this.lastReady && this.lastReady.project === project && Date.now() < this.readyAfter) return
    const ask = ++this.readyAsk
    this.readyInFlight = project
    const { script } = sessionsScript(process.env, process.platform, os.homedir())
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
      childProcess.execFile(pythonNow(), [script, 'ready', '--json'], { cwd: project, timeout: READY_TIMEOUT_MS, windowsHide: true, env: { ...process.env, SINTER_CALLER: 'mod' } },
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
    clearTimeout(this.countAgain ?? undefined)
    this.lookAgain = this.countAgain = null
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
      this.post({ type: 'board', data, setsLevel: true })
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
    terminal.show(true) // j440: no focus, so a re-posted click (a model driving the page) never takes the user's Enter
    terminal.sendText(clearLineKeys(process.platform, shellOf(terminal)) + ask.run, false)
    this.postTerminals()
  }

  // Set cap (j438): `pi models budget` typed into the Sinter: set cap terminal, never run (sendText's Enter off), so a
  // model driving the page can only type a command the user sees. Shown without the focus (fix I1): the user's next
  // Enter stays where they type. Each valid one replaces the line, in a new terminal if that one was closed. Bad values:
  // a warning naming them, nothing typed, and the page hears capRefused.
  setCap(provider: unknown, usd: unknown): void {
    if (!this.folder) return
    const { python, script } = sessionsScript(process.env, process.platform, os.homedir())
    const command = capCommand(provider, usd, python, script, process.platform)
    if (command === null) {
      void vscode.window.showWarningMessage(capWarning(provider, usd))
      this.post({ type: 'capRefused', provider: typeof provider === 'string' ? provider : '' })
      return
    }
    const roots = (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath)
    const terminal = vscode.window.terminals.find(t => t.name === CAP_TERMINAL) ||
      vscode.window.createTerminal(withoutFolderPrograms({ name: CAP_TERMINAL, cwd: projectFolder(this.folder, roots) }))
    terminal.show(true)
    terminal.sendText(clearLineKeys(process.platform, shellOf(terminal)) + command, false)
  }

  // A control's click (the day's limit and total, the budget's week): a request file in the board's `requests`
  // folder, which the coordinator mod gives to `sessions.py requests` within ten seconds; while a chat outside Claude
  // coordinates, a beat applies it. Written whole (a temporary
  // name, then renamed), so neither reads half of one.
  request(message: PageMessage): void {
    if (!this.view || !this.folder) return
    const now = Date.now()
    const body = requestBody(message, now)
    if (!body) return
    const folder = path.join(this.folder, 'requests')
    try {
      if (isOwnFolder(folder)) fs.mkdirSync(folder, { recursive: true })
    } catch {
      // writeAtomic says so below.
    }
    if (!writeAtomic(path.join(folder, requestName(now)), JSON.stringify(body)))
      vscode.window.setStatusBarMessage('Could not write the request: the board folder is read-only or gone.', 5000)
    else this.requested(this.folder)
    this.postPending()
  }

  // How many requests wait to be applied: the page says so under its controls while any do. Counted again
  // while any do: one that nobody applies lapses with no new data to say so.
  postPending(): void {
    if (!this.view || !this.folder) return
    clearTimeout(this.countAgain ?? undefined)
    let count = 0
    try {
      count = pendingCount(fs.readdirSync(path.join(this.folder, 'requests')), this.latest?.mod?.requests, Date.now())
    } catch {
      // No folder: none ever written.
    }
    this.post({ type: 'pending', count })
    this.countAgain = count > 0 ? setTimeout(() => this.postPending(), COUNT_AGAIN_MS) : null
    this.countAgain?.unref?.() // never holds a process open (tests)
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
    const token = auto ? this.automatic(id, folder) : null
    if (token && !token.current()) return
    // Ledger 5 c1: the id leaves `closing` on every path, a synchronous execFile throw too: else Close is dead until reload.
    this.closing.add(id)
    if (token) token.closing = true
    let asked = false
    try {
      this.askBoard(folder, stdout => {
        if (token && !token.current()) return
        try {
          this.closeChecked(id, name, stdout, auto ? folder : null, token?.current)
        } finally {
          if (token) token.closing = false
          this.closing.delete(id)
        }
      })
      asked = true
    } catch {
      vscode.window.setStatusBarMessage(`Could not check ${name}: not closed.`, 5000)
    } finally {
      if (!asked) {
        if (token) token.closing = false
        this.closing.delete(id)
      }
    }
  }

  // The fresh `sessions.py board --json` the closes read (stdout; null: it failed), or `words`' answer. Throws as execFile does.
  askBoard(folder: string, done: (stdout: string | null) => void, words = ['board', '--json']): void {
    const { script } = sessionsScript(process.env, process.platform, os.homedir())
    const roots = (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath)
    const options = { cwd: projectFolder(folder, roots), timeout: CLOSE_CHECK_TIMEOUT_MS, windowsHide: true, maxBuffer: BOARD_JSON_MAX,
      env: { ...process.env, SINTER_CALLER: 'mod' } }
    childProcess.execFile(pythonNow(), [script, ...words], options, (error, stdout) => done(error ? null : String(stdout || '')))
  }

  // A press only Sinter's own check can take: `line` goes to that run alone (seatPress.ts).
  pressed(words: string[], line: string, folder: string): ReturnType<typeof runPress> {
    const { script } = sessionsScript(process.env, process.platform, os.homedir())
    const cwd = projectFolder(folder, (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath))
    return runPress(() => ({ python: pythonNow(), script, cwd }), words, line, { ...process.env, SINTER_CALLER: 'mod' })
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
  closeChecked(id: string, name: string, stdout: string | null, askFolder: string | null = null,
    current?: () => boolean): void {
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
      if (current && !current()) return
      if (closed === false) {
        vscode.window.setStatusBarMessage(`Could not close ${again.name}.`, 5000)
        return
      }
      if (askFolder) this.forgetOpened(id, askFolder)
      vscode.window.setStatusBarMessage(askFolder ? `Closed ${again.name} (coordinator).` : `Closed ${again.name}.`, 5000)
    }, () => vscode.window.setStatusBarMessage(`Could not close ${again.name}.`, 5000))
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

  // Project themes override the sidebar only in the window holding this exact dashboard.
  // A browser receives the same fixed colour values. Never send the saved theme or project art.
  paintSidebar(): void {
    const folder = this.folder
    const choice = folder && vscode.workspace.isTrusted && this.locateHeld() === folder &&
      selection(folder, this.preferences.current())
    if (choice) this.post(choice)
    else if (this.painted) this.post({ type: 'sinterColors', base: 'sinter', colors: null })
    this.painted = !!choice
  }

  writeTheme(): void {
    this.paintSidebar()
    const roots = this.publicationRoots()
    if (!roots.length) return
    const folder = this.locateHeld()
    if (!folder) return
    const kind = vscode.window.activeColorTheme?.kind
    const text = themeScript(vscode.workspace.getConfiguration().get('workbench.colorTheme'), kind === 1 || kind === 4)
    publishTheme(roots, folder, text, this.preferences.current())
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

  // guide/index.html in the clone that `sinter.py install` recorded (<config>/sinter/installed.json, key sinter).
  openGuide(): void {
    const clone = installedClone(process.env, os.homedir())
    const page = clone ? path.join(clone, 'guide', 'index.html') : null
    if (!page || !fs.existsSync(page)) {
      void vscode.window.showInformationMessage('No Sinter guide found: run sinter.py install --harness claude.')
      return
    }
    void vscode.env.openExternal(vscode.Uri.file(page))
  }
}

// j347 D3: a Claude Code version not seen before: its command list is read, and sessions.py routes re-checks both open
// routes in the background so its record (claude-routes.json) follows the install. Output ignored: restore reads the record.
function followClaudeCode(context: vs.ExtensionContext, route: OpenRoute): void {
  route.refresh()
  const version = route.current()
  if (!version || context.globalState.get(ROUTES_SEEN) === version) return
  void context.globalState.update(ROUTES_SEEN, version)
  const { script } = sessionsScript(process.env, process.platform, os.homedir())
  try {
    childProcess.execFile(pythonNow(), [script, 'routes'], { timeout: STATE_TIMEOUT_MS, windowsHide: true, env: { ...process.env, SINTER_CALLER: 'mod' } }, () => {})
  } catch {
    // Could not start: restore checks again itself when it runs.
  }
}

// `stopAbove`: VS Code passes none (home); a test passes its own temp folder. Returns the Workspace's chat opener (j526).
function activate(context: vs.ExtensionContext, stopAbove: string = os.homedir()): ReturnType<typeof chatOpener> {
  const preferences = appearance(vscode, context)
  const board = new BoardView(stopAbove, preferences, () => themeRoots(vscode, context))
  const tab = new BoardTab(vscode, host => board.attach(host))
  followClaudeCode(context, board.route)
  const notices = new Notices(() => board.locateHeld())
  const asks = new TerminalAsks(() => board.locateHeld(), board)
  const reopens = new ReopenAsks(() => board.automaticFolder(), board)
  const opens = new OpenRequests({ // j404 route D: `sessions.py open` requests -> a terminal running `launch`
    fs, now: () => Date.now(), locate: () => board.locateHeld(), window: vscode.window, state: context.workspaceState,
    roots: () => (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath), env: process.env,
    platform: process.platform, home: os.homedir(), python: pythonNow, hasTmux, status: text => vscode.window.setStatusBarMessage(text, 5000),
    recordOpened: (id, folder, at, ownStart) => board.recordOpened(id, folder, at, ownStart),
    forgetOpened: (id, folder) => board.forgetOpened(id, folder),
    exec: runFile, recheck: (id, folder) => board.recheck(id, folder),
  })
  const guard = { running: false } // one sinter.py run at a time: update or level change
  const updates = startSinterUpdates(vscode, context.globalState, pythonNow, process.env, os.homedir(), guard) // check daily
  board.updateSinter = () => void updates.ask()
  const askLevel = levelAsker(vscode, pythonNow, process.env, os.homedir(), guard)
  board.askLevel = level => void askLevel(level)
  board.reopenTerminal = (id, name, cwd, folder, asked) =>
    opens.reopen(id, name, cwd, folder, asked, asked ? board.automatic(id, folder).start?.current : undefined)
  const declinedIn = (kept: string) => ({
    declined: () => context.globalState.get<string[]>(kept, []),
    decline: (key: string) => void context.globalState.update(kept,
      [...context.globalState.get<string[]>(kept, []).filter(each => each !== key), key].slice(-DECLINED_KEPT)),
  })
  const heldFolder = () => {
    const held = board.locateHeld()
    return held && path.join(held, '.') // as the nudge file's dirname, even with a trailing separator
  }
  const inform = (text: string, ...buttons: string[]) => vscode.window.showInformationMessage(text, ...buttons)
  const pressAsk: InstanceType<PressAskApi['PressAsk']> = new PressAsk({
    folder: heldFolder, read: folder => offers.now(folder), canPress: seatPress => canPress(seatPress, process.platform),
    isMoving: () => seatPress.isMoving || seatBackup.isPicking, ask: inform,
    list: (files, title) => vscode.window.showQuickPick(files, { title }),
    run: (words, line, folder) => board.pressed(words, line, folder),
    tell: text => void inform(text),
    ...declinedIn(ASKED_PRESSES),
  })
  const offers = new Offers({
    read: folder => new Promise(resolve => board.askBoard(folder, resolve, ['offer', '--json'])),
    ask: pressAsk.counted(inform),
    asked: recordAsked,
    start: (offer, project, folder, proved) => opens.startOffer(offer, project, folder, proved),
    canProve: seatPress => canProve(seatPress, process.platform),
    prove: (offer, project, folder) => proveStart(offer, project, process.env, process.platform, os.homedir(),
      (words, line) => board.pressed(words, line, folder)),
    tell: text => void vscode.window.showInformationMessage(text),
    status: text => vscode.window.setStatusBarMessage(text, 5000),
    otherAccount: config => opens.otherAccount(config),
    ...declinedIn(DECLINED_OFFERS),
    seat: (folder, offered, began) => {
      seatMove.look(folder, offered.seat, began)
      seatAsk.look(folder, offered, began)
      seatBackup.look(folder, offered)
      pressAsk.look(folder, offered) // last: the seat's question comes first
    },
    unread: folder => seatMove.unread(folder),
  })
  const seatMove = new SeatMove({
    folder: heldFolder,
    read: folder => offers.seatNow(folder),
    // Nothing else says it on a local machine: only `never` stops it.
    says: () => vscode.workspace.getConfiguration('claudeBoard').get<string>('notify', 'remote') !== 'never',
    tell: text => void vscode.window.showInformationMessage(text),
    ask: pressAsk.counted(inform),
    open: (id, label, folder) => board.openForSeat(id, label, folder),
    status: text => vscode.window.setStatusBarMessage(text, 5000),
    ...declinedIn(DECLINED_SEAT_MOVES),
  })
  const seatPress = new SeatPress({
    folder: heldFolder, read: folder => offers.now(folder),
    pick: (items, title, placeHolder) => vscode.window.showQuickPick(items, { title, placeHolder, matchOnDescription: true }),
    confirm: (text, button) => vscode.window.showWarningMessage(text, { modal: true }, button),
    run: (words, line, folder) => board.pressed(words, line, folder),
    start: (offer, project, folder) => offers.startPressed(offer, project, folder),
    open: (id, label, folder) => board.openForSeat(id, label, folder),
    type: (line, cwd) => {
      const terminal = vscode.window.createTerminal(withoutFolderPrograms({ name: 'Sinter: move the seat', cwd,
        env: Object.fromEntries(OPEN_DROPPED_ENV.map(marker => [marker, null])) })) // a chat's marks: the line would be refused as that chat's
      terminal.show(true)
      terminal.sendText(line, false)
    },
    tell: text => void vscode.window.showInformationMessage(text),
  })
  const seatAsk = new SeatAsk({
    folder: heldFolder, read: folder => offers.now(folder), readBehind: folder => offers.nowBehind(folder),
    isInFront: () => vscode.window.state.focused,
    isMoving: () => seatPress.isMoving || seatBackup.isPicking || pressAsk.isAsking,
    ask: pressAsk.counted((text: string, ...buttons: string[]) => vscode.window.showWarningMessage(text, ...buttons)),
    press: (...order) => seatPress.press(...order),
    open: (id, label, folder) => board.openForSeat(id, label, folder),
    tell: text => void vscode.window.showInformationMessage(text),
    ...declinedIn(ASKED_SEAT),
  })
  const seatBackup: InstanceType<SeatBackupApi['SeatBackup']> = new SeatBackup({
    folder: heldFolder, read: folder => offers.now(folder), canPress: seatPress => canPress(seatPress, process.platform),
    isMoving: () => seatPress.isMoving || pressAsk.isAsking,
    pick: (items, title, placeHolder) => vscode.window.showQuickPick(items, { title, placeHolder, matchOnDescription: true }),
    run: (words, line, folder) => board.pressed(words, line, folder),
    ask: pressAsk.counted(inform),
    press: (...order) => seatPress.press(...order),
    tell: text => void inform(text),
    ...declinedIn(TOLD_BACKUP),
  })
  board.askOffer = (uuid, folder) => void offers.again(uuid, folder)
  const boardBeat = new BoardBeat({
    folder: heldFolder,
    changedAt: file => fs.statSync(file, { throwIfNoEntry: false })?.mtimeMs ?? null,
    read: file => fs.readFileSync(file, 'utf8'),
    run: folder => new Promise(resolve => {
      const { script } = sessionsScript(process.env, process.platform, os.homedir())
      const { cwd, words } = beatCall(folder, heldFolder())
      childProcess.execFile(pythonNow(), [script, ...words], { cwd, timeout: BEAT_TIMEOUT_MS, windowsHide: true,
        env: { ...withoutMarks(process.env), SINTER_CALLER: 'mod' } }, () => resolve())
    }),
  })
  board.requested = folder => boardBeat.pressed(folder)
  const nudges = new OfferNudge(() => board.locateHeld(), offers)
  const closes = new CloseAsks(() => board.automaticFolder(), board, opens)
  const focuses = new FocusAsks(() => board.locate(), board)
  const older = startOlderWindow(vscode, context)
  const archiving = archiveQuestion(vscode, context.globalState, () => board.locateHeld() !== null)
  const seen = new SeenStamp(() => board.locateHeld(), () => board.latest, id => board.frontPending.has(id),
    () => opens.activeSession(), () => older.look())
  notices.start()
  asks.start()
  reopens.start()
  closes.start()
  focuses.start()
  seen.start()
  opens.start(POLL_MS)
  nudges.start()
  seatAsk.turn()
  boardBeat.start()
  archiving.look()
  board.writeTheme()
  context.subscriptions.push(
    updates, // Sinter update: status item, toast, the check now and once a day
    older,
    seatMove,
    seatAsk,
    boardBeat,
    pressAsk,
    preferences.subscribe(() => board.writeTheme()),
    vscode.window.registerWebviewViewProvider('claudeBoard.view', board),
    vscode.commands.registerCommand('claudeBoard.openInBrowser', () => board.openInBrowser()),
    vscode.commands.registerCommand('claudeBoard.openInEditor', () => tab.open()),
    tab.restoring(), // the tab itself is not disposed here: a reload would drop it before VS Code saves it
    vscode.commands.registerCommand('claudeBoard.openRoadmap', () => board.openRoadmap()),
    vscode.commands.registerCommand('claudeBoard.openGuide', () => board.openGuide()),
    vscode.commands.registerCommand(MOVE_SEAT, () => seatPress.move().finally(() => pressAsk.turn())), // arguments dropped: another extension can run it too
    vscode.commands.registerCommand(PICK_BACKUP, () => seatBackup.pick().finally(() => pressAsk.turn())), // the same
    vscode.workspace.onDidChangeConfiguration(e => {
      if (e.affectsConfiguration('workbench.colorTheme')) board.writeTheme()
      if (!e.affectsConfiguration('claudeBoard')) return
      board.show()
      board.writeTheme()
      notices.start()
      asks.start()
      reopens.start()
      closes.start()
      focuses.start()
      seen.start()
      nudges.start()
    }),
    vscode.workspace.onDidChangeWorkspaceFolders(event => {
      board.automaticFolder(event?.removed)
      board.show()
      board.writeTheme()
      notices.start()
      asks.start()
      reopens.start()
      closes.start()
      focuses.start()
      seen.start()
      nudges.start()
    }),
    // j404 review I3: what moves the focus off an opened terminal (a new front tab: in seen's tab listeners, first).
    vscode.window.onDidChangeActiveTextEditor(() => opens.editorFocused()),
    vscode.window.onDidChangeTextEditorSelection(() => opens.editorFocused()),
    vscode.window.onDidChangeWindowState(state => {
      seen.write(state)
      seatAsk.turn()
      if (!state.focused) return
      older.look()
      archiving.look()
    }),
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
    { dispose: () => {
      for (const end of [...board.focusBacks]) end()
      board.disposed = true
      board.automaticFolder()
      board.stop()
    } },
    { dispose: () => notices.stop() },
    { dispose: () => asks.stop() },
    { dispose: () => reopens.stop() },
    { dispose: () => closes.stop() },
    { dispose: () => focuses.stop() },
    { dispose: () => clearTimeout(board.focusTimer ?? undefined) },
    { dispose: () => seen.stop() },
    { dispose: () => opens.stop() },
    { dispose: () => nudges.stop() },
  )
  return chatOpener(board)
}

function deactivate(): void {}

export type { BoardView }
module.exports = { activate, deactivate }
