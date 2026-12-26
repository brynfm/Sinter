// Which session the user is looking at: the Claude tab in front, stamped in seen.json for Python's rules.
'use strict'

import type * as vs from 'vscode'
import type { DashboardData } from '../coordinator/hooks/board'
import type { BoardApi } from './board'
import type { AtomicApi } from './atomic'
import type { RouteApi } from './route'

const vscode: typeof import('vscode') = require('vscode')
const fs: typeof import('node:fs') = require('node:fs')
const path: typeof import('node:path') = require('node:path')
const { parseData, tabOwner, seenMerge }: BoardApi = require('./board.js')
const { writeAtomic }: AtomicApi = require('./atomic.js')
const { SESSION_ID, isClaudeTab }: RouteApi = require('./route.js')

const SEEN = 'seen.json' // {id: ISO} (j209): the Claude tab in front while focused and active; Python's finished-not-seen and closeByCoordinator rules read it
const SEEN_STAMP_MS = 60_000 // re-stamped this often while focused and active: well inside sessions_base USER_QUIET_MINUTES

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
  declare eachMinute: () => void // other work on this timer, focused or not (olderWindow.ts)
  declare timer: ReturnType<typeof setInterval> | null

  constructor(locate: () => string | null, latest: () => DashboardData | null, pending: (id: string) => boolean,
    terminalSession: () => Promise<string | null>, eachMinute: () => void) {
    this.eachMinute = eachMinute
    this.pending = pending
    this.terminalSession = terminalSession
    this.locate = locate
    this.latest = latest
    this.timer = null
  }

  start(): void {
    this.stop()
    this.write(vscode.window.state)
    this.timer = setInterval(() => {
      this.write(vscode.window.state)
      this.eachMinute()
    }, SEEN_STAMP_MS)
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

const api = { SeenStamp }
module.exports = api
export type SeenApi = typeof api
