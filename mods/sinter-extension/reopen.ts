// A closed session started again from the board: a Reopen click or the coordinator's ask, checked, locked across
// windows, opened in a Claude tab or a terminal; why one did not start; the opens the coordinator asked for (opened.json).
'use strict'

import type { DashboardData } from '../coordinator/hooks/board'
import type { BoardApi } from './board'
import type * as vs from 'vscode'
import type { FocusBackApi, Brought } from './focusback'
import type { AtomicApi } from './atomic'
import type { RouteApi } from './route'

const vscode: typeof import('vscode') = require('vscode')
const fs: typeof import('node:fs') = require('node:fs')
const path: typeof import('node:path') = require('node:path')
const os: typeof import('node:os') = require('node:os')
const childProcess: typeof import('node:child_process') = require('node:child_process') // called through the module, so a test's stand-in is seen
const {
  projectFolder, tabNames, sessionsScript, reopenAllowed, reopenRefused, restoredDidNotStart, resumeTerminalName,
  REOPEN_HOLD_MS, takeReopenLock, dropReopenLock, claimedRefusal,
}: BoardApi = require('./board.js')
const { beforeOpen, putBackAfterOpen, bringToFront }: FocusBackApi = require('./focusback.js')
const { writeAtomic, writeAtomicRetried }: AtomicApi = require('./atomic.js')
const { SESSION_ID, OPEN_COMMAND, OpenRoute, isClaudeTab, claudeTabs }: RouteApi = require('./route.js')
type OpenRoute = InstanceType<RouteApi['OpenRoute']>

const REOPEN_CLAIMED = 'reopen.claimed.json' // the ask, renamed by the window that took it: Python still holds its place (R21)
const REOPEN_REFUSED = 'reopen.refused.json' // j427 review m2: why the claimed ask did not start (board.ts claimedRefusal)
// j169: a name from sessions_base (OPENED_FILE), beside board-data.js.
const OPENED = 'opened.json' // {id: openedAt ms}: sessions the coordinator's reopen ask opened; Python's closeByCoordinator reads it
const OPENED_KEEP_MS = 7 * 24 * 3_600_000 // older entries are pruned on each write
const STATE_TIMEOUT_MS = 15_000 // sessions.py state reads the records and the files: seconds at most
// j433: a revived tab's session asked about again after the reopen hold; j445: an asked start by any route too
const START_CHECK_MS = REOPEN_HOLD_MS
const START_CHECK_SECONDS = Math.round(START_CHECK_MS / 1000)

type AskState = (answer: (said: string) => void) => void
type Allowed = { name: string; terminal?: true; restored?: string }
const errorText = (error: unknown): string => (error instanceof Error ? error.message : String(error))
// j445: an asked start still not running after the hold (checkStarted)
const tabDidNotStart = (name: string): string =>
  `${name} had not started ${START_CHECK_SECONDS} s after its open: look at its tab.`
const terminalDidNotStart = (name: string): string =>
  `${name} had not started ${START_CHECK_SECONDS} s after its terminal opened: look at that terminal.`

// BoardView's reopen half (extension.ts: BoardView extends it): the state a start of a closed session keeps, the
// start itself, why one did not start, and opened.json.
class Reopener {
  declare folder: string | null // the board shown: BoardView sets it, reopen defaults to it
  declare latest: DashboardData | null // the data last posted in: BoardView sets it, reopen defaults to it
  declare route: OpenRoute
  declare reopening: Map<string, number>
  declare reopenTerminal: ((id: string, name: string, cwd: string, folder: string, asked: boolean) => Promise<boolean>) | null
  declare openedHere: Set<string>
  declare frontPending: Set<string> // coordinator opens whose focus back is pending (focusback.ts): SeenStamp skips them
  declare focusBacks: Set<() => void> // those waits' and start checks' end functions, run on deactivate

  constructor() {
    this.route = new OpenRoute()
    this.reopening = new Map() // session id -> until when another reopen of it is ignored (ms)
    this.reopenTerminal = null // j404 review I2: OpenRequests.reopen, set once it exists
    // Session ids this window opened on the coordinator's ask (j169 D7): only these may it close on a close ask. Gone on
    // reload, as the processes it opened are.
    this.openedHere = new Set()
    this.frontPending = new Set()
    this.focusBacks = new Set()
  }

  // A closed session's conversation in a Claude tab (spec D3): only one the latest board lists as not running, and only
  // when `sessions.py state` says not running at that moment (S5): Claude Code starts a second copy of a running one.
  // Its Claude tab here (j433, restored after a restart): revived, never opened again. One check at a time per session.
  // The coordinator's ask (ReopenAsks) brings its own data and folder: the side bar may be closed. Claude Code's
  // editor.open has no way to keep the focus where it is (j161 4b: it never passes preserveFocus). `asked`: the
  // coordinator's ask, whose open, once it resolves, is recorded as coordinator-opened (j169 D3) and gives the front back
  // to the tab that held it (rev 3 R5: putBack); a click keeps the new tab in front (the user asked for it). j445: an
  // asked one that starts nothing says why on every path (a bad id, a throw, no answer), by its claim.
  reopen(id: string, data: DashboardData | null = this.latest, folder: string | null = this.folder, asked = false): void {
    if (!folder) return
    if (typeof id !== 'string' || !SESSION_ID.test(id)) {
      if (asked && typeof id === 'string') this.notStarted(id, folder, true, 'The ask names no session id: not opened.')
      return
    }
    let name = id.slice(0, 8)
    let checking = false // this call holds `reopening` for its state check
    try {
      const allowed = reopenAllowed(data, id, claudeTabs().map(tab => tab.label))
      if (allowed.ok) name = allowed.name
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
      checking = true
      childProcess.execFile(python, [script, 'state', id], options, (error, stdout) => {
        const said = String(stdout || '').trim()
        if (!error && said === 'not running') {
          // j445: asked again after a start; a spawn refused at once is a cannot tell
          const askState: AskState = answer => {
            try {
              childProcess.execFile(python, [script, 'state', id], options, (stateError, stateOut) =>
                answer(stateError ? '' : String(stateOut || '').trim()))
            } catch {
              answer('')
            }
          }
          this.startReopen(id, allowed, folder, options.cwd, asked, askState)
          return
        }
        this.reopening.delete(id)
        this.notStarted(id, folder, asked,
          reopenRefused(allowed.name, allowed.terminal === true, said, allowed.restored !== undefined))
      })
    } catch (error) {
      // j445: a throw before state answered (a spawn refused at once): nothing started; this call's hold freed
      if (checking) this.reopening.delete(id)
      this.notStarted(id, folder, asked, `Could not check whether ${name} is running: ${errorText(error)}`)
    }
  }

  // After state said not running: one start across windows (j365, board.ts), then the route's own. j445: a throw on the
  // way starts nothing (each route's start is its last step): said, its lock and hold freed.
  startReopen(id: string, allowed: Allowed, folder: string, cwd: string, asked: boolean, askState: AskState): void {
    let failed = (): void => {}
    try {
      const lockAt = Date.now()
      if (takeReopenLock(fs, folder, id, lockAt, process.pid) === 'held') {
        this.reopening.delete(id)
        this.notStarted(id, folder, asked, `${allowed.name} is being opened in another window.`)
        return
      }
      failed = () => dropReopenLock(fs, folder, id, lockAt, process.pid) // review m3: free it at once
      if (allowed.restored !== undefined) this.revive(id, allowed.name, allowed.restored, folder, asked, askState, failed)
      else if (allowed.terminal) this.openTerminalTab(id, allowed.name, cwd, folder, asked, askState, failed)
      else if (this.route.ok()) this.openInTab(id, allowed.name, folder, asked, failed, askState)
      else {
        this.reopening.set(id, Date.now() + REOPEN_HOLD_MS)
        this.resumeInTerminal(id, allowed.name, folder, asked, failed, askState)
      }
    } catch (error) {
      failed()
      this.reopening.delete(id)
      this.frontPending.delete(id)
      this.notStarted(id, folder, asked, `Could not open ${allowed.name}: ${errorText(error)}`)
    }
  }

  // j404 review I2: route D's session as its launch terminal (OpenRequests.reopen). None made, or no opener: said, lock
  // freed. j445: one made, asked: checked after the hold, as a revive is.
  openTerminalTab(id: string, name: string, cwd: string, folder: string, asked: boolean, askState: AskState,
    failed: () => void): void {
    this.reopening.set(id, Date.now() + REOPEN_HOLD_MS)
    const opener = this.reopenTerminal
    const cancel = asked ? this.checkStarted(id, name, folder, true, askState, {
      notRunning: () => this.notStarted(id, folder, true, terminalDidNotStart(name)),
      cannotTell: `Could not tell whether ${name} started after its terminal opened.`,
    }) : () => {}
    void new Promise<boolean>(resolve => resolve(opener ? opener(id, name, cwd, folder, asked) : false))
      .then(started => started, () => false)
      .then(started => {
        if (started) return
        cancel()
        failed()
        if (asked) this.recordRefused(id, folder, `Could not open ${name}'s terminal.`)
      })
  }

  // j445: an asked start checked once the hold is over (START_CHECK_MS), as j433's revive: `state` again. Not running ->
  // `notRunning`; else `started` (its lock lapses), and cannot tell (no answer, other text) also, when asked, why; this
  // window stopping first (deactivate runs focusBacks): asked, why. Answers its cancel: a start that failed says why itself.
  checkStarted(id: string, name: string, folder: string, asked: boolean, askState: AskState,
    then: { notRunning: () => void; started?: () => void; cannotTell: string }): () => void {
    let over = false
    const cancel = (): void => {
      over = true
      clearTimeout(timer)
      this.focusBacks.delete(stop)
    }
    const stop = (): void => {
      if (over) return
      cancel()
      if (asked) this.recordRefused(id, folder, `This window closed before it could check that ${name} started.`)
    }
    const timer = setTimeout(() => {
      cancel()
      askState(said => {
        if (said === 'not running') return then.notRunning()
        then.started?.()
        if (said !== 'running' && asked) this.recordRefused(id, folder, then.cannotTell)
      })
    }, START_CHECK_MS)
    timer.unref?.() // never holds a process open (tests)
    this.focusBacks.add(stop)
    return cancel
  }

  // j433: a Claude tab Claude Code restored after a VS Code restart, its session not running: shown, Claude Code resumes
  // the conversation in it. Brought to the front (focusback.ts bringToFront), never opened again (a second copy) nor
  // closed (j169: never auto-close the user's tab). Not brought (review M1): said why, its lock freed, nothing else.
  // `asked` (review I1): the front given back as openInTab's (rev 3 R5), by putBackAfterOpen once bringToFront's commands
  // resolved with the tab in front (openInTab's signal: its open resolved, the tab in front), and not stamped seen
  // meanwhile (frontPending); a click keeps it in front. checkStarted from the start (j445: a bringing forward that never
  // resolves is checked too): still not running -> said (an asked one in reopen.refused.json too), its lock freed. Out
  // of opened.json, as a click's: whose tab it was is unknown, so the coordinator never closes it.
  revive(id: string, name: string, label: string, folder: string, asked: boolean, askState: AskState,
    failed: () => void): void {
    this.reopening.set(id, Infinity)
    const before = asked ? beforeOpen() : null
    let over = false // said why already: a later bringing forward changes nothing
    let pendingFreed = false // frontPending freed once: a later ask's own entry is never dropped by this one's late end
    const freePending = (): void => {
      if (pendingFreed) return
      pendingFreed = true
      this.frontPending.delete(id)
    }
    const notRevived = (why: string): void => {
      if (over) return
      over = true
      cancel()
      failed()
      this.reopening.delete(id)
      freePending()
      this.notStarted(id, folder, asked, why)
    }
    const cancel = this.checkStarted(id, name, folder, asked, askState, {
      notRunning: () => notRevived(restoredDidNotStart(name)),
      started: () => { // review M1: this end of the check frees frontPending too (a late front still puts the focus back)
        if (!over) this.reopening.delete(id)
        freePending()
      },
      cannotTell: `Could not tell whether ${name}'s restored tab started.`,
    })
    if (asked) this.frontPending.add(id)
    const revived = (tab: vs.Tab): boolean => isClaudeTab(tab) && tab.label === label
    void new Promise<Brought>(resolve => resolve(bringToFront(revived))).then(brought => {
      if (over) return
      if (brought === 'gone') return notRevived(`${name}'s tab closed or moved meanwhile: not opened; reopen it again.`)
      if (brought === 'unreachable')
        return notRevived(`${name}'s tab is in a group the keyboard commands cannot reach: bring it to the front by hand.`)
      if (brought === 'missed') return notRevived(`Could not bring ${name}'s tab to the front: bring it to the front by hand.`)
      this.forgetOpened(id, folder)
      if (asked) putBackAfterOpen(before, revived, freePending, this.focusBacks)
    }, error => notRevived(`Could not bring ${name}'s tab to the front: ${errorText(error)}`))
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

  // reopen's open by Claude Code's command, after state said not running; `failed` frees its lock. j445: an asked one
  // checked after the hold (an open that never resolves too); its frontPending dropped then if the open never resolved.
  openInTab(id: string, name: string, folder: string, asked: boolean, failed: () => void, askState: AskState): void {
    const openedAt = Date.now() // before editor.open: a late resolve must not pass the start of the run it made
    this.reopening.set(id, openedAt + REOPEN_HOLD_MS)
    const before = asked ? beforeOpen() : null
    if (asked) this.frontPending.add(id) // m1: not stamped seen while its tab passes the front
    let settled = false
    const unsettled = (): void => {
      if (!settled) this.frontPending.delete(id)
    }
    const cancel = asked ? this.checkStarted(id, name, folder, true, askState, {
      notRunning: () => {
        unsettled()
        this.notStarted(id, folder, true, tabDidNotStart(name))
      },
      started: unsettled,
      cannotTell: `Could not tell whether ${name} started after its open.`,
    }) : () => {}
    // In a promise: a synchronous throw is a failed open too (T6 re-review M2).
    void new Promise(resolve => resolve(vscode.commands.executeCommand(OPEN_COMMAND, id))).then(() => {
      settled = true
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
      settled = true
      cancel()
      failed()
      this.frontPending.delete(id)
      vscode.window.setStatusBarMessage(`Could not open ${name}.`, 5000)
      if (asked) this.recordRefused(id, folder, `Could not open ${name}: ${errorText(error)}`)
    })
  }

  // j347 D3: Claude Code has no open command: the conversation resumes in a terminal of its own, in the project folder,
  // after state said not running. No tab, so never in opened.json (the close path closes Claude tabs only; an older
  // entry goes) and no focus back. The guard test (test_no_headless_model_call RESUME_TERMINAL) allows this one line.
  // `failed` frees its lock; `asked`: the coordinator's ask, whose failure says why (j427 review m1), and (j445) checked
  // after the hold once its terminal is made.
  resumeInTerminal(id: string, name: string | null, folder: string, asked: boolean, failed: () => void,
    askState: AskState): void {
    this.forgetOpened(id, folder)
    const roots = (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath)
    const session = { id, name, shortId: id.slice(0, 8) }
    const shown = name || session.shortId
    try {
      const terminal = vscode.window.createTerminal({ name: resumeTerminalName(session), cwd: projectFolder(folder, roots) })
      terminal.show()
      terminal.sendText('claude --resume ' + id)
    } catch (error) {
      failed()
      this.reopening.delete(id) // as a failed tab open: the next click tries again
      vscode.window.setStatusBarMessage(`Could not open ${shown}.`, 5000)
      if (asked) this.recordRefused(id, folder, `Could not open ${shown} in a terminal: ${errorText(error)}`)
      return
    }
    if (asked) this.checkStarted(id, shown, folder, true, askState, {
      notRunning: () => this.notStarted(id, folder, true, terminalDidNotStart(shown)),
      cannotTell: `Could not tell whether ${shown} started after its terminal opened.`,
    })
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

  // A session no longer the coordinator's to close (closed by its ask, or reopened by hand): out of this window's set
  // and opened.json.
  forgetOpened(id: string, folder: string): void {
    this.openedHere.delete(id)
    const kept = this.openedEntries(folder, Date.now())
    if (!(id in kept)) return
    delete kept[id]
    writeAtomic(path.join(folder, OPENED), JSON.stringify(kept))
  }
}

const api = { REOPEN_CLAIMED, STATE_TIMEOUT_MS, Reopener }
module.exports = api
export type ReopenApi = typeof api
