// The board folder's files watched the side bar open or not: the mod's notices, and the asks the mod, the session pane
// and other windows write (terminal, reopen, close, focus), each taken by one window and acted on by the board view.
'use strict'

import type { FSWatcher, Stats } from 'node:fs'
import type { DashboardData } from '../coordinator/hooks/board'
import type { BoardApi } from './board'
import type { OffersApi } from './offers'
import type { OpenRequestsApi } from './openrequests'
import type { AtomicApi } from './atomic'
import type { RouteApi } from './route'
import type { ReopenApi } from './reopen'
import type { BoardView } from './extension'

const vscode: typeof import('vscode') = require('vscode')
const fs: typeof import('node:fs') = require('node:fs')
const crypto: typeof import('node:crypto') = require('node:crypto')
const path: typeof import('node:path') = require('node:path')
const {
  parseData, freshNotices, noticeMessage, notifies, sessionOf, tabNames, closeAllowed, terminalAsk, droppedAsk,
  sameFolder, focusAsk, REOPEN_LOCKS,
}: BoardApi = require('./board.js')
const { writeAtomic }: AtomicApi = require('./atomic.js')
const { SESSION_ID, claudeTabs }: RouteApi = require('./route.js')
const { REOPEN_CLAIMED }: ReopenApi = require('./reopen.js')
const { isOwnFolder }: import('./ownfolder.ts').OwnFolderApi = require('./ownfolder.js')
type OpenedTerminals = InstanceType<OpenRequestsApi['OpenRequests']>

type Listener = (now: Stats, before: Stats) => void

const LOOK_AGAIN_MS = 30_000 // no board yet: look for one this often
const POLL_MS = 3_000 // how often the data and page files are checked for a change
const NOTIFIED = 'notified.json' // beside board-data.js: the last notice any window on this board raised
const TERMINAL_ASK = 'open-terminal.json' // beside board-data.js: the session pane's Open terminal (coordinator/hooks/pane.ts)
const REOPEN_ASK = 'reopen.json' // beside board-data.js: the coordinator asks a closed session reopened (pane.ts REOPEN_ASK)
// j169: names from sessions_base (CLOSE_FILE, CLOSE_CLAIMED_FILE), beside board-data.js.
const CLOSE_ASK = 'close.json' // {id, at}: sessions.py close-ask asks a coordinator-opened idle session's tab closed
const CLOSE_CLAIMED = 'close.claimed.json' // the close ask, renamed by the window that took it
const OFFERS_NUDGE = 'offers.stamp' // sessions.py offer rewrites it (NUDGE_FILE): a session waits for the user's Start
const FOCUS_ASK = 'focus.json' // {id, folder, at} (j348): Open on a session another window holds; FocusAsks takes it
const FOCUS_CLAIMED = 'focus.claimed.json' // the focus ask, renamed by the window that took it, read back, removed
const FOCUS_CLAIM_DEFER_MS = 1000 // j348 F3: a window without the session's tab waits this long, so one with it wins
const FOCUS_CLAIM_RETRY_MS = 500 // j348 F4: a refused rename (a lock, a scanner; not gone) is tried once more after this
const TAKEN = /^taken-[0-9a-f]{32}$/ // in REOPEN_LOCKS: one reopen ask as one window took it
const TAKEN_KEEP_MS = 10 * 60_000 // far past an ask's 30 s: no window can still hold that ask
const MOST_RAISED = 3 // at once; the mod already sums a crowd into one
// A close claim holds its `.close-<uuid>.tmp` for milliseconds; one older was left by a window stopped mid-claim.
const CLOSE_TEMP_HOLD_MS = 10_000
const CLOSE_TEMP_MAX_BYTES = 64 * 1024 // a close ask is a few hundred bytes; a larger temp is never read, only removed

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

// Offered sessions (offers.ts): the nudge only says look; what it holds is never read. No nudge file: none ever offered.
class OfferNudge extends BoardFile {
  declare offers: InstanceType<OffersApi['Offers']>

  constructor(locate: () => string | null, offers: InstanceType<OffersApi['Offers']>) {
    super(locate, OFFERS_NUDGE, true)
    this.offers = offers
  }

  check(): void {
    if (this.file && fs.existsSync(this.file)) void this.offers.look(path.dirname(this.file))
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
  abstract claim(file: string, text: string): boolean

  abstract act(id: string, data: DashboardData, folder: string, text: string): void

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
    if (!this.claim(file, text)) return
    if (id) this.open(id, path.dirname(file), true, text)
    else {
      const stale = droppedAsk(text, now)
      if (stale) this.dropped(stale.id, path.dirname(file), stale.why)
    }
  }

  // The data caught half-written is read again a second later, once.
  open(id: string, folder: string, retry: boolean, text: string): void {
    if (this.name === REOPEN_ASK && this.board.claimText(folder) !== text) return
    const none = 'No board data could be read in this window: not opened.'
    let data = null
    try {
      data = parseData(fs.readFileSync(path.join(folder, 'board-data.js'), 'utf8'))
    } catch {
      this.dropped(id, folder, none)
      return
    }
    if (data) this.act(id, data, folder, text)
    else if (retry) {
      const token = this.name === REOPEN_ASK ? this.board.automatic(id, folder) : null
      setTimeout(() => { if (!token || token.current()) this.open(id, folder, false, text) }, 1000)
    }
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
// the Reopen click does, same checks. The rename replaces an earlier claimed file. On Windows it can succeed in two
// windows at the same moment (each holds the file open before either moves it), so a mark made by exclusive create
// decides first. The claimed file stays, opened or refused: Python counts it as the session's held place
// until it registers or the wait lapses, and the mod counts a refused one as a failed attempt.
class ReopenAsks extends BoardAsk {
  constructor(locate: () => string | null, board: BoardView) {
    super(locate, REOPEN_ASK, board)
  }

  claim(file: string, text: string): boolean {
    if (this.locate() !== path.dirname(file)) return false
    const mark = this.mark(file, text)
    if (mark === null) return false
    try {
      fs.renameSync(file, path.join(path.dirname(file), REOPEN_CLAIMED))
      return true
    } catch {
      if (mark) fs.rmSync(mark, { force: true })
      return false
    }
  }

  // The mark of this ask, by its text and the file's time: its path once made here, null when another window made it or
  // the ask is gone, '' when none can be made (the rename alone decides then).
  mark(file: string, text: string): string | null {
    const marks = path.join(path.dirname(file), REOPEN_LOCKS)
    let written: number
    try {
      written = fs.statSync(file).mtimeMs
    } catch {
      return null
    }
    if (!isOwnFolder(marks)) return ''
    const mark = path.join(marks, `taken-${crypto.createHash('sha256').update(`${written} ${text}`).digest('hex').slice(0, 32)}`)
    try {
      fs.mkdirSync(marks, { recursive: true })
    } catch {
      // The create below says: a file in the folder's place answers EEXIST here, which is no other window's mark.
    }
    try {
      fs.writeFileSync(mark, '', { flag: 'wx' })
    } catch (error) {
      return (error as NodeJS.ErrnoException).code === 'EEXIST' ? null : ''
    }
    this.sweep(marks)
    return mark
  }

  sweep(marks: string): void {
    try {
      for (const name of fs.readdirSync(marks)) {
        const old = path.join(marks, name)
        if (TAKEN.test(name) && Date.now() - fs.lstatSync(old).mtimeMs > TAKEN_KEEP_MS) fs.unlinkSync(old)
      }
    } catch { /* another window swept it first: the next ask looks again */ }
  }

  act(id: string, data: DashboardData, folder: string, text: string): void {
    this.board.reopen(id, data, folder, true, text)
  }

  // j427 review m1: a claimed ask that opens nothing says why, as a refused reopen does.
  dropped(id: string, folder: string, why: string): void {
    this.board.recordRefused(id, folder, why)
  }
}

type FailedClose = { file: string; text: string; current: () => boolean; timer?: ReturnType<typeof setTimeout> }

// The coordinator's close ask (j169 D7, `sessions.py close-ask` writes it): taken only by the window that opened that
// session on a coordinator ask (its `openedHere`) and holds its one Claude tab (closeAllowed on board-data.js, as
// BoardAsk.open reads it: never the side bar's `latest`). Any other window leaves the file alone, so a same-label tab
// elsewhere is never closed. Claim = rename to close.claimed.json, which stays, closed or refused. A stale ask: claimed
// and dropped by the owner window only.
class CloseAsks extends BoardAsk {
  declare terminals: OpenedTerminals
  declare failed?: FailedClose
  declare now: () => number

  constructor(locate: () => string | null, board: BoardView, terminals: OpenedTerminals, now: () => number = Date.now) {
    super(locate, CLOSE_ASK, board)
    this.terminals = terminals
    this.now = now
  }

  start(): void {
    const folder = this.locate()
    if (folder) this.sweep(folder)
    super.start()
  }

  // claim()'s temp files past CLOSE_TEMP_HOLD_MS, aged by the claim time in the name; a name without one (an older
  // build) by the later of mtime and ctime, as a rename may keep mtime. Put back as close.json when none waits
  // (exclusive create: a newer ask is never replaced), else removed. One past CLOSE_TEMP_MAX_BYTES: removed unread.
  sweep(folder: string): void {
    let names: string[]
    try { names = fs.readdirSync(folder) } catch { return }
    for (const name of names) {
      const match = /^\.close-(?:(\d{1,15})-)?[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.tmp$/.exec(name)
      if (!match) continue
      const taken = path.join(folder, name)
      try {
        const info = fs.lstatSync(taken)
        const claimed = match[1] ? Number(match[1]) : Math.max(info.mtimeMs, info.ctimeMs)
        if (!info.isFile() || this.now() - claimed < CLOSE_TEMP_HOLD_MS) continue
        if (info.size > CLOSE_TEMP_MAX_BYTES) { fs.unlinkSync(taken); continue }
        const payload = fs.readFileSync(taken)
        try {
          fs.writeFileSync(path.join(folder, CLOSE_ASK), payload, { flag: 'wx' })
        } catch (error) {
          if ((error as NodeJS.ErrnoException).code !== 'EEXIST') continue // keep the only copy on IO failure
        }
        fs.unlinkSync(taken)
      } catch { /* another window swept it first, or it is locked: the next start looks again */ }
    }
  }

  stop(): void {
    super.stop()
    this.file = null
    // start() also calls stop() on a routine watcher refresh. Keep the same owner's retry bound.
    if (this.failed && !this.failed.current()) {
      clearTimeout(this.failed.timer)
      this.failed = undefined
    }
  }

  // Restoring close.json wakes both watchers. Suppress that payload before restoring, including
  // checks already waiting on a terminal PID. Only the one delayed retry may try it again.
  blocked(file: string, text: string, retry?: FailedClose): boolean {
    const failed = this.failed
    if (retry) return failed !== retry || file !== retry.file || text !== retry.text || !retry.current()
    return !!failed && failed.file === file && failed.text === text && failed.current()
  }

  claim(file: string, text: string, current?: () => boolean, retry?: FailedClose): boolean {
    const folder = path.dirname(file)
    if (path.basename(file) !== CLOSE_ASK || this.locate() !== folder) return false
    if (!current || !current() || this.blocked(file, text, retry)) return false
    const taken = path.join(folder, `.close-${this.now()}-${crypto.randomUUID()}.tmp`) // claim time: the sweep's age
    try {
      // Only publish a verified claim. A replacement may race the rename even after the last PID check.
      if (fs.readFileSync(file, 'utf8') !== text) return false
      fs.renameSync(file, taken)
    } catch {
      return false
    }
    let payload: Buffer
    try {
      if (!fs.lstatSync(taken).isFile()) return false
      payload = fs.readFileSync(taken)
    } catch {
      return false // leave unreadable data untouched
    }
    if (payload.equals(Buffer.from(text))) {
      try {
        fs.renameSync(taken, path.join(folder, CLOSE_CLAIMED))
        clearTimeout(this.failed?.timer)
        this.failed = undefined
        return true
      } catch {
        if (!retry) {
          clearTimeout(this.failed?.timer)
          const failed: FailedClose = { file, text, current }
          this.failed = failed
          failed.timer = setTimeout(() => {
            if (this.file === file && this.failed === failed && current()) this.check(failed)
          }, 500)
          failed.timer.unref?.()
        }
      }
    }
    if (!current()) return false
    // Exclusive creation also works on disks without hard links. Readers ignore an incomplete JSON write.
    try {
      fs.writeFileSync(file, payload, { flag: 'wx' })
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== 'EEXIST') return false // retain the only copy on IO failure
    }
    try { fs.unlinkSync(taken) } catch { /* the request is restored or superseded */ }
    return false
  }

  check(retry?: FailedClose): void {
    const file = this.file
    if (!file) return
    let text
    try {
      text = fs.readFileSync(file, 'utf8')
    } catch {
      return // none waiting
    }
    if (this.blocked(file, text, retry)) return
    let asked: unknown = null
    try {
      asked = JSON.parse(text)
    } catch {
      return // caught mid-write: left for its next change
    }
    const id = asked && typeof asked === 'object' && 'id' in asked && typeof asked.id === 'string' ? asked.id : null
    if (!id) return
    const terminal = this.terminals.holds(id)
    if (!terminal && !this.board.openedHere.has(id)) return
    const folder = path.dirname(file)
    const { current } = this.board.automatic(id, folder)
    if (!current()) return
    const claim = () => this.claim(file, text, current, retry)
    if (terminal) { // j404 route D: a session opened in a terminal (openrequests.ts); none here: its tab
      void this.terminals.closeAsked(text, id, folder, claim, current)
        .then(taken => { if (!taken && current()) this.tabAsk(file, text, id, claim) }, () => {})
      return
    }
    this.tabAsk(file, text, id, claim)
  }

  // The ask for a Claude tab this window opened (openedHere).
  tabAsk(file: string, text: string, id: string, claim: () => boolean, retry = true): void {
    if (!this.board.openedHere.has(id)) return // not this window's open: another window's, or none
    if (terminalAsk(text, Date.now()) !== id) {
      if (claim()) vscode.window.setStatusBarMessage('A close ask came too late: not acted on.', 5000)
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
      if (retry) {
        const { current } = this.board.automatic(id, folder)
        setTimeout(() => { if (current()) this.tabAsk(file, text, id, claim, false) }, 1000)
      }
      return
    }
    const allowed = closeAllowed(data, id, claudeTabs().map(tab => tab.label))
    if (!allowed.ok) return // no tab of it here (or one it cannot tell apart): another window may hold it
    if (claim()) this.board.closeAsked(id, allowed.name, folder)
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
    if (taken === text && SESSION_ID.test(ask.id)) this.open(ask.id, path.dirname(file), true, text)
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

const api = { LOOK_AGAIN_MS, POLL_MS, FOCUS_ASK, CLOSE_TEMP_HOLD_MS, CLOSE_TEMP_MAX_BYTES, Notices, OfferNudge, TerminalAsks, ReopenAsks, CloseAsks, FocusAsks }
module.exports = api
export type AsksApi = typeof api
export type { Listener }
