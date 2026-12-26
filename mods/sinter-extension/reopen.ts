// A closed session started again from the board: a Reopen click or the coordinator's ask, checked, locked across
// windows, opened in a Claude tab or a terminal; why one did not start; the opens the coordinator asked for (opened.json).
'use strict'

import type { DashboardData } from '../coordinator/hooks/board'
import type { BoardApi } from './board'
import type * as vs from 'vscode'
import type { FocusBackApi, Brought } from './focusback'
import type { AtomicApi } from './atomic'
import type { RouteApi } from './route'
import type { PythonProgramApi } from './pythonProgram'
import type { TerminalEnvApi } from './terminalEnv'

const vscode: typeof import('vscode') = require('vscode')
const fs: typeof import('node:fs') = require('node:fs')
const path: typeof import('node:path') = require('node:path')
const os: typeof import('node:os') = require('node:os')
const childProcess: typeof import('node:child_process') = require('node:child_process') // called through the module, so a test's stand-in is seen
const {
  projectFolder, tabNames, sessionsScript, reopenAllowed, reopenRefused, BY_HAND, ANOTHERS_TAB, restoredDidNotStart, resumeTerminalName,
  REOPEN_HOLD_MS, takeReopenLock, dropReopenLock, claimedRefusal,
}: BoardApi = require('./board.js')
const { beforeOpen, putBackAfterOpen, bringToFront }: FocusBackApi = require('./focusback.js')
const { writeAtomic, writeAtomicRetried }: AtomicApi = require('./atomic.js')
const { SESSION_ID, OPEN_COMMAND, OpenRoute, isClaudeTab, claudeTabs }: RouteApi = require('./route.js')
const { pythonProgram }: PythonProgramApi = require('./pythonProgram.js')
const { withoutFolderPrograms }: TerminalEnvApi = require('./terminalEnv.js')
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

// Every start's Python; throws when none is found.
const pythonNow = (): string => pythonProgram(process.env, process.platform, os.homedir(),
  (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath))

type AskState = (answer: (said: string) => void) => void
type Start = { current: () => boolean; cancel?: () => void; claim?: string }
type Automatic = { current: () => boolean; closing?: boolean; start?: Start }
// `unopened` ends why it was not opened where nothing says it runs, `opened` is said once it was started.
type Allowed = { name: string; terminal?: true; restored?: string; unopened?: string; opened?: string }
const errorText = (error: unknown): string => (error instanceof Error ? error.message : String(error))
// j445: an asked start still not running after the hold (checkStarted)
const tabDidNotStart = (name: string): string =>
  `${name} had not started ${START_CHECK_SECONDS} s after its open: look at its tab.`
const terminalDidNotStart = (name: string): string =>
  `${name} had not started ${START_CHECK_SECONDS} s after its terminal opened: look at that terminal.`

// BoardView's reopen half (extension.ts: BoardView extends it): the state a start of a closed session keeps, the
// start itself, why one did not start, and opened.json.
abstract class Reopener {
  declare folder: string | null // the board shown: BoardView sets it, reopen defaults to it
  declare latest: DashboardData | null // the data last posted in: BoardView sets it, reopen defaults to it
  declare route: OpenRoute
  declare reopening: Map<string, number>
  declare reopenTerminal: ((id: string, name: string, cwd: string, folder: string, asked: boolean) => Promise<boolean>) | null
  declare openedHere: Set<string>
  declare automaticChecks: Map<string, Automatic>
  abstract automaticFolder(): string | null
  declare closing: Set<string>
  declare frontPending: Set<string> // coordinator opens whose focus back is pending (focusback.ts): SeenStamp skips them
  declare focusBacks: Set<() => void> // those waits' and start checks' end functions, run on deactivate

  constructor() {
    this.route = new OpenRoute()
    this.reopening = new Map() // session id -> until when another reopen of it is ignored (ms)
    this.reopenTerminal = null // j404 review I2: OpenRequests.reopen, set once it exists
    // Session ids this window opened on the coordinator's ask (j169 D7): only these may it close on a close ask. Gone on
    // reload, as the processes it opened are.
    this.openedHere = new Set()
    this.automaticChecks = new Map()
    this.closing = new Set() // session ids whose close is being checked: a second click waits for the first
    this.frontPending = new Set()
    this.focusBacks = new Set()
  }

  // One token per session while the window holds the same board and the same ownership of that session.
  // A late reply cannot act or clear a newer check, even when the same path is attached again.
  automatic(id: string, folder: string): Automatic {
    if (this.automaticFolder() !== folder) return { current: () => false }
    const existing = this.automaticChecks.get(id)
    if (existing) return existing
    const token: Automatic = {
      current: () => this.automaticFolder() === folder && this.automaticChecks.get(id) === token,
    }
    this.automaticChecks.set(id, token)
    return token
  }

  cancelAutomatic(id: string, ownStartFolder?: string): void {
    const token = this.automaticChecks.get(id)
    if (token?.closing) this.closing.delete(id)
    this.automaticChecks.delete(id)
    // Recording this very start changes ownership for closes, but its own verification must still run.
    if (token?.start && ownStartFolder) this.automatic(id, ownStartFolder).start = token.start
    else if (token) this.endStart(id, token)
  }

  endStart(id: string, token: Automatic): void {
    if (!token.start) return
    token.start.cancel?.()
    delete token.start
    this.frontPending.delete(id)
    if (this.reopening.get(id) === Infinity) this.reopening.delete(id)
  }

  // A session id can be reused across many claims. Bind all callbacks to this attempt, even after
  // the hold expires. Only this attempt may release its pending markers or explain its refusal.
  beginStart(id: string, folder: string, token: Automatic, claim?: string): Start {
    const start: Start = { claim, current: () => {
      if (this.automaticFolder() !== folder) return false
      const active = this.automaticChecks.get(id)
      if (!active || active.start !== start) return false
      if (claim === undefined || this.claimText(folder) === claim) return true
      this.endStart(id, active)
      return false
    } }
    token.start = start
    return start
  }

  // A closed session's conversation in a Claude tab (spec D3): only one the latest board lists as not running, and only
  // when `sessions.py state` says not running at that moment (S5): Claude Code starts a second copy of a running one.
  // Its Claude tab here (j433, restored after a restart): revived, never opened again. One check at a time per session.
  // The coordinator's ask (ReopenAsks) brings its own data and folder: the side bar may be closed. Claude Code's
  // editor.open has no way to keep the focus where it is (j161 4b: it never passes preserveFocus). `asked`: the
  // coordinator's ask, whose open, once it resolves, is recorded as coordinator-opened (j169 D3) and gives the front back
  // to the tab that held it (rev 3 R5: putBack); a click keeps the new tab in front (the user asked for it). j445: an
  // asked one that starts nothing says why on every path (a bad id, a throw, no answer), by its claim.
  reopen(id: string, data: DashboardData | null = this.latest, folder: string | null = this.folder, asked = false,
    claim?: string): void {
    if (!folder) return
    if (typeof id !== 'string' || !SESSION_ID.test(id)) {
      if (asked && typeof id === 'string') this.notStarted(id, folder, true, 'The ask names no session id: not opened.')
      return
    }
    let name = id.slice(0, 8)
    const token = asked ? this.automatic(id, folder) : null
    if (token && !token.current()) return
    try {
      const allowed = reopenAllowed(data, id, claudeTabs().map(tab => tab.label))
      if (allowed.ok) name = allowed.name
      if ((this.reopening.get(id) || 0) > Date.now()) {
        // j427 review m1: this window checks or just started it; an ask says why, a click's second press stays quiet
        if (asked) this.notStarted(id, folder, true,
          allowed.ok ? `${allowed.name} is being opened in this window already.` : allowed.why, claim)
        return
      }
      if (!allowed.ok) {
        this.notStarted(id, folder, asked, allowed.why, claim)
        return
      }
      this.startIfClosed(id, allowed, folder, asked, token, claim)
    } catch (error) {
      this.notStarted(id, folder, asked, `Could not check whether ${name} is running: ${errorText(error)}`, claim)
    }
  }

  // The closed Claude chat the coordinator's seat goes to, on the user's press alone (seatMove.ts). No board data is
  // asked: under a holder outside Claude nobody keeps it fresh. So only a tab with the whole label is taken for the
  // chat's: a shortened one could be another's, and bringing that forward would start or blame the wrong chat. No label
  // (held back): an old tab of this chat cannot be told here, and shown later it starts a second copy; the user is told.
  openForSeat(id: string, label: string, folder: string): void {
    if (!SESSION_ID.test(id)) return
    const name = label || id.slice(0, 8)
    const here = claudeTabs().map(tab => tab.label)
    const tabs = label ? here.filter(tab => tabNames(tab, label)) : []
    if ((this.reopening.get(id) || 0) > Date.now()) this.notStarted(id, folder, false, `${name} is being opened in this window already.`)
    else if (tabs.length > 1)
      this.notStarted(id, folder, false, `More than one Claude tab here could be ${name}: bring its tab to the front by hand.`)
    else if (tabs.length && tabs[0] !== label) this.notStarted(id, folder, false, `${name}${ANOTHERS_TAB}`)
    else {
      const allowed: Allowed = { name, unopened: ` If that chat is closed, ${BY_HAND}` }
      if (tabs.length) allowed.restored = tabs[0]
      if (!label && here.length) allowed.opened = `Opened ${name}. If an older tab of this chat was here already, close that one.`
      this.startIfClosed(id, allowed, folder, false, null)
    }
  }

  // startReopen, only once `sessions.py state` says not running.
  startIfClosed(id: string, allowed: Allowed, folder: string, asked: boolean, token: Automatic | null, claim?: string): void {
    const { name } = allowed
    let checking = false // this call holds `reopening` for its state check
    try {
      const python = pythonNow()
      const { script } = sessionsScript(process.env, process.platform, os.homedir())
      const roots = (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath)
      const options = { cwd: projectFolder(folder, roots), timeout: STATE_TIMEOUT_MS, windowsHide: true, env: { ...process.env, SINTER_CALLER: 'mod' } }
      const previous = this.automaticChecks.get(id)
      if (previous) this.endStart(id, previous)
      const start = token && this.beginStart(id, folder, token, claim)
      this.reopening.set(id, Infinity)
      checking = true
      childProcess.execFile(python, [script, 'state', id], options, (error, stdout) => {
        if (start && !start.current()) return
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
          reopenRefused(allowed.name, allowed.terminal === true, said, allowed.restored !== undefined)
            + (said === 'running' ? '' : allowed.unopened ?? ''))
      })
    } catch (error) {
      // j445: a throw before state answered (a spawn refused at once): nothing started; this call's hold freed
      if (checking) this.reopening.delete(id)
      this.notStarted(id, folder, asked,
        `Could not check whether ${name} is running: ${errorText(error)}${allowed.unopened ? `.${allowed.unopened}` : ''}`, claim)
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
      if (allowed.opened) vscode.window.setStatusBarMessage(allowed.opened, 10_000)
    } catch (error) {
      failed()
      this.reopening.delete(id)
      this.frontPending.delete(id)
      this.notStarted(id, folder, asked, `Could not open ${allowed.name}: ${errorText(error)}${allowed.unopened ? `.${allowed.unopened}` : ''}`)
    }
  }

  // j404 review I2: route D's session as its launch terminal (OpenRequests.reopen). None made, or no opener: said, lock
  // freed. j445: one made, asked: checked after the hold, as a revive is.
  openTerminalTab(id: string, name: string, cwd: string, folder: string, asked: boolean, askState: AskState,
    failed: () => void): void {
    const start = asked && this.automaticChecks.get(id)?.start
    this.reopening.set(id, Date.now() + REOPEN_HOLD_MS)
    const opener = this.reopenTerminal
    const cancel = asked ? this.checkStarted(id, name, folder, true, askState, {
      notRunning: () => this.notStarted(id, folder, true, terminalDidNotStart(name)),
      cannotTell: `Could not tell whether ${name} started after its terminal opened.`,
    }) : () => {}
    void new Promise<boolean>(resolve => resolve(opener ? opener(id, name, cwd, folder, asked) : false))
      .then(started => started, () => false)
      .then(started => {
        if (started || (start && !start.current())) return
        cancel()
        failed()
        if (start) this.recordRefused(id, folder, `Could not open ${name}'s terminal.`, start.claim)
      })
  }

  // j445: an asked start checked once the hold is over (START_CHECK_MS), as j433's revive: `state` again. Not running ->
  // `notRunning`; else `started` (its lock lapses), and cannot tell (no answer, other text) also, when asked, why; this
  // window stopping first (deactivate runs focusBacks): asked, why. Answers its cancel: a start that failed says why itself.
  checkStarted(id: string, name: string, folder: string, asked: boolean, askState: AskState,
    then: { notRunning: () => void; started?: () => void; cannotTell: string }): () => void {
    const start = asked && this.automaticChecks.get(id)?.start
    let over = false
    const cancel = (): void => {
      over = true
      clearTimeout(timer)
      this.focusBacks.delete(stop)
      if (start) delete start.cancel
    }
    const stop = (): void => {
      if (over) return
      cancel()
      if (start && start.current())
        this.recordRefused(id, folder, `This window closed before it could check that ${name} started.`, start.claim)
    }
    const timer = setTimeout(() => {
      if (over || (start && !start.current())) return cancel()
      askState(said => {
        if (over || (start && !start.current())) return cancel()
        cancel()
        if (said === 'not running') {
          then.notRunning()
          const active = this.automaticChecks.get(id)
          if (start && active?.start === start) this.endStart(id, active)
          return
        }
        then.started?.()
        if (said !== 'running' && start) this.recordRefused(id, folder, then.cannotTell, start.claim)
      })
    }, START_CHECK_MS)
    timer.unref?.() // never holds a process open (tests)
    this.focusBacks.add(stop)
    if (start) start.cancel = cancel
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
    const start = asked && this.automaticChecks.get(id)?.start
    this.reopening.set(id, Infinity)
    const before = asked ? beforeOpen() : null
    let over = false // said why already: a later bringing forward changes nothing
    let pendingFreed = false // frontPending freed once: a later ask's own entry is never dropped by this one's late end
    const freePending = (): void => {
      if (pendingFreed || (start && !start.current())) return
      pendingFreed = true
      this.frontPending.delete(id)
    }
    const notRevived = (why: string): void => {
      if (over || (start && !start.current())) return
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
    const revived = (tab: vs.Tab): boolean => isClaudeTab(tab) && tab.label === label && (!start || start.current())
    void new Promise<Brought>(resolve => resolve(bringToFront(revived))).then(brought => {
      if (over || (start && !start.current())) return
      if (brought === 'gone') return notRevived(`${name}'s tab closed or moved meanwhile: not opened; reopen it again.`)
      if (brought === 'unreachable')
        return notRevived(`${name}'s tab is in a group the keyboard commands cannot reach: bring it to the front by hand.`)
      if (brought === 'missed') return notRevived(`Could not bring ${name}'s tab to the front: bring it to the front by hand.`)
      this.forgetOpened(id, folder, asked)
      if (start) putBackAfterOpen(before, revived, freePending, this.focusBacks, start.current)
    }, error => notRevived(`Could not bring ${name}'s tab to the front: ${errorText(error)}`))
  }

  // j427: a reopen that did not start says why on the status bar; the coordinator's ask (`asked`) also in
  // reopen.refused.json, which Python's board shows (reopenWhy). A click's: the status bar only.
  notStarted(id: string, folder: string, asked: boolean, why: string,
    claim = this.automaticChecks.get(id)?.start?.claim): void {
    vscode.window.setStatusBarMessage(why, 5000)
    if (asked) this.recordRefused(id, folder, why, claim)
  }

  // Why, by the claimed ask's id and at, while the claim still names this id (a later ask's is left alone). Review m2:
  // its own file, never the claim. Accepted: two windows' refusals race; the later write wins, and Python shows it only
  // while it matches the claim.
  claimText(folder: string): string | undefined {
    try {
      return fs.readFileSync(path.join(folder, REOPEN_CLAIMED), 'utf8')
    } catch {
      return // gone: nothing holds the place to say why on
    }
  }

  recordRefused(id: string, folder: string, why: string, expected?: string): void {
    const text = this.claimText(folder)
    if (text === undefined || (expected !== undefined && expected !== text)) return
    const refused = claimedRefusal(text, id, why, Date.now())
    if (refused === null) return
    const token = this.automatic(id, folder)
    writeAtomicRetried(path.join(folder, REOPEN_REFUSED), refused, () => token.current() && this.claimText(folder) === text)
  }

  // reopen's open by Claude Code's command, after state said not running; `failed` frees its lock. j445: an asked one
  // checked after the hold (an open that never resolves too); its frontPending dropped then if the open never resolved.
  openInTab(id: string, name: string, folder: string, asked: boolean, failed: () => void, askState: AskState): void {
    const start = asked && this.automaticChecks.get(id)?.start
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
      if (start && !start.current()) return
      if (start) {
        try {
          this.recordOpened(id, folder, openedAt, true)
        } catch {
          // Final review M4: not expected (writeAtomic answers false); the wait below still runs and clears frontPending.
        }
        // R5 focus back (focusback.ts). By name, not tabOwner: the data lists it closed; reopenAllowed saw no Claude
        // tab of that name here, so one now is this open's.
        putBackAfterOpen(before, tab => isClaudeTab(tab) && Boolean(name) && tabNames(tab.label, name),
          () => { if (start.current()) this.frontPending.delete(id) }, this.focusBacks, start.current)
      } else this.forgetOpened(id, folder) // reopened by hand: the user's, never auto-closed (review M2)
    }, error => {
      settled = true
      if (start && !start.current()) return
      cancel()
      failed()
      this.frontPending.delete(id)
      vscode.window.setStatusBarMessage(`Could not open ${name}.`, 5000)
      if (start) this.recordRefused(id, folder, `Could not open ${name}: ${errorText(error)}`, start.claim)
    })
  }

  // j347 D3: Claude Code has no open command: the conversation resumes in a terminal of its own, in the project folder,
  // after state said not running. No tab, so never in opened.json (the close path closes Claude tabs only; an older
  // entry goes) and no focus back. The guard test (test_no_headless_model_call RESUME_TERMINAL) allows this one line.
  // `failed` frees its lock; `asked`: the coordinator's ask, whose failure says why (j427 review m1), and (j445) checked
  // after the hold once its terminal is made.
  resumeInTerminal(id: string, name: string | null, folder: string, asked: boolean, failed: () => void,
    askState: AskState): void {
    this.forgetOpened(id, folder, asked)
    const roots = (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath)
    const session = { id, name, shortId: id.slice(0, 8) }
    const shown = name || session.shortId
    try {
      const terminal = vscode.window.createTerminal(withoutFolderPrograms({ name: resumeTerminalName(session), cwd: projectFolder(folder, roots) }))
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
  recordOpened(id: string, folder: string, openedAt: number, ownStart = false): void {
    this.cancelAutomatic(id, ownStart ? folder : undefined)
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
  forgetOpened(id: string, folder: string, ownStart = false): void {
    this.cancelAutomatic(id, ownStart ? folder : undefined)
    this.openedHere.delete(id)
    const kept = this.openedEntries(folder, Date.now())
    if (!(id in kept)) return
    delete kept[id]
    writeAtomic(path.join(folder, OPENED), JSON.stringify(kept))
  }
}

const api = { REOPEN_CLAIMED, STATE_TIMEOUT_MS, Reopener, pythonNow }
module.exports = api
export type ReopenApi = typeof api
