// Sinter update from VS Code (j759): the daily background check (`sinter.py update --check`, which writes the cache), the
// notice read from that cache (`sinter.py update --notice`: files only), a status bar item and a rare toast while one
// waits. Never automatic: the status item, the toast and the board's button only ask; VS Code's own modal confirm (no
// page can click it) starts the run (updateRun.ts).
'use strict'

import type * as vs from 'vscode'
import type { BoardSinterUpdate } from '../coordinator/hooks/board'
import type { RunGuard, UpdateRunApi } from './updateRun'

const fs: typeof import('node:fs') = require('node:fs')
const path: typeof import('node:path') = require('node:path')
const childProcess: typeof import('node:child_process') = require('node:child_process') // through the module: a test's stand-in is seen
const { ALREADY_RUNNING, NOT_NOW, runUpdate }: UpdateRunApi = require('./updateRun.js')

// Once a day (owner: check rarely). CHECK_MAX_AGE_HOURS = sinterlib/update_check.py DAILY_MAX_AGE_HOURS (pinned by
// test/extension.test.js); under the interval, so a tick never finds the last check's cache still fresh and skips.
const UPDATE_CHECK_MS = 24 * 3600_000
const CHECK_MAX_AGE_HOURS = 23
// The toast: at most once per notice target and at most once per TOAST_MIN_DAYS.
const TOAST_MIN_DAYS = 7
const DAY_MS = 24 * 3600_000
const TOAST_KEY = 'sinter.updateToast' // globalState, shared by every window: { target, at } of the last toast
const NOTICE_TIMEOUT_MS = 15_000 // `update --notice` reads files only; the time is python's start on a loaded machine
const UPDATE_BUTTON = 'Update Sinter'
const UP_TO_DATE = 'Sinter is up to date.' // a click with nothing waiting: an answer, never the modal (D2)
const UPDATE_COMMAND = 'claudeBoard.updateSinter' // the status item's click
const STATUS_TEXT = '$(cloud-download) Sinter update'

type Env = Record<string, string | undefined>
type Notice = BoardSinterUpdate
type UpdateHost = Pick<typeof vs, 'window' | 'commands' | 'StatusBarAlignment'>
type ToastState = Pick<vs.Memento, 'get' | 'update'>

const sinterScript = (clone: string): string => clone + '/sinter.py'

// The clone `sinter.py install` recorded (<config>/sinter/installed.json, key sinter): an absolute folder holding
// sinter.py, else null. A relative or dash-led value would reach python's argv or the cwd; none is used.
const installedClone = (env: Env, home: string): string | null => {
  try {
    const config = env.CLAUDE_CONFIG_DIR || path.join(home, '.claude') // as board.ts sessionsScript
    const record = JSON.parse(fs.readFileSync(path.join(config, 'sinter', 'installed.json'), 'utf8'))
    const clone = record && typeof record.sinter === 'string' ? record.sinter : ''
    return path.isAbsolute(clone) && fs.existsSync(sinterScript(clone)) ? clone : null
  } catch {
    return null
  }
}

// Detached, no window, output dropped; update --check skips work while its cache is fresh or another check holds its
// lock. `checked` runs when it exits. No clone: nothing started.
const checkForUpdate = (python: () => string, clone: string | null, checked: () => void): void => {
  if (!clone) return
  try {
    const child = childProcess.spawn(python(), [sinterScript(clone), 'update', '--check', '--max-age-hours',
      String(CHECK_MAX_AGE_HOURS)], { cwd: clone, detached: true, stdio: 'ignore', windowsHide: true })
    child.on('error', () => {}) // no python: the next check tries again
    child.on('exit', checked)
    child.unref()
  } catch {
    // Could not start: the next check tries again.
  }
}

const asNotice = (value: unknown): Notice | null => {
  const notice = value as Partial<Notice> | null
  return notice && typeof notice === 'object' && (notice.class === 'forward' || notice.class === 'replaced') &&
    typeof notice.target === 'string' && typeof notice.line === 'string' && typeof notice.title === 'string' &&
    typeof notice.detail === 'string' ? notice as Notice : null
}

// `update --notice` in the clone: the waiting update, else null (no python, a timeout, other text: as none waiting).
const readNotice = (python: () => string, clone: string): Promise<Notice | null> => new Promise(resolve => {
  try {
    childProcess.execFile(python(), [sinterScript(clone), 'update', '--notice'],
      { cwd: clone, timeout: NOTICE_TIMEOUT_MS, windowsHide: true }, (error, stdout) => {
        if (error) return resolve(null)
        try {
          resolve(asNotice(JSON.parse(String(stdout))))
        } catch {
          resolve(null)
        }
      })
  } catch {
    resolve(null)
  }
})

// The status item, the toast, the check now and once a day; `ask` = every Update Sinter click (status item, toast,
// board button). `python` and the record are read afresh each time; `guard`: shared with the level change. dispose
// stops the timer and removes the item.
const startSinterUpdates = (host: UpdateHost, state: ToastState, python: () => string, env: Env, home: string,
  guard: RunGuard, now: () => number = Date.now): { ask(): Promise<void>; dispose(): void } => {
  const item = host.window.createStatusBarItem('sinter.update', host.StatusBarAlignment.Left)
  item.name = 'Sinter update'
  item.text = STATUS_TEXT
  item.command = UPDATE_COMMAND
  let disposed = false

  const show = (notice: Notice | null): void => {
    if (disposed) return
    if (!notice) return item.hide()
    item.tooltip = notice.title
    item.show()
  }

  // Once per target and once per TOAST_MIN_DAYS. The key is written before the toast shows: another window reads it.
  const toast = async (notice: Notice): Promise<void> => {
    const last = state.get<{ target?: unknown; at?: unknown }>(TOAST_KEY)
    const at = now()
    if (last && (last.target === notice.target || (typeof last.at === 'number' && at - last.at < TOAST_MIN_DAYS * DAY_MS)))
      return
    await state.update(TOAST_KEY, { target: notice.target, at })
    const choice = await host.window.showInformationMessage(notice.title, UPDATE_BUTTON)
    if (choice === UPDATE_BUTTON) await ask()
  }

  // The notice afresh: the item follows it; `offer`: the toast may show (at start and after a check, never after a run).
  const refresh = async (offer: boolean): Promise<void> => {
    const clone = installedClone(env, home)
    const notice = clone ? await readNotice(python, clone) : null
    show(notice)
    if (notice && offer && !disposed && !guard.running) await toast(notice)
  }

  const sayRunning = (): void => void host.window.showInformationMessage(ALREADY_RUNNING)

  // The notice from a fresh `--notice` run, never from board data: none (a stale item, a hand `git pull` since) -> no
  // modal, item hidden. One run at a time: a click while one runs only says so.
  const ask = async (): Promise<void> => {
    if (guard.running) return sayRunning()
    const clone = installedClone(env, home)
    if (!clone) {
      show(null)
      void host.window.showInformationMessage('No Sinter clone found: run sinter.py install --harness claude.')
      return
    }
    const notice = await readNotice(python, clone)
    show(notice)
    if (!notice) {
      void host.window.showInformationMessage(UP_TO_DATE)
      return
    }
    if (guard.running) return sayRunning()
    const choice = await host.window.showInformationMessage(notice.title, { modal: true, detail: notice.detail },
      NOT_NOW, UPDATE_BUTTON)
    if (choice !== UPDATE_BUTTON) return
    if (guard.running) return sayRunning()
    guard.running = true
    try {
      runUpdate(host, python(), sinterScript(clone), clone, () => {
        guard.running = false
        void refresh(false) // --notice only, no recheck: the moved HEAD hides it
      }).show()
    } catch {
      guard.running = false
      void host.window.showWarningMessage('Could not open a terminal: run python sinter.py update --apply in the Sinter folder.')
    }
  }

  const check = (): void => checkForUpdate(python, installedClone(env, home), () => void refresh(true))
  void refresh(true)
  check()
  const timer = setInterval(check, UPDATE_CHECK_MS)
  timer.unref?.() // never keeps a host (or a test) alive
  const command = host.commands.registerCommand(UPDATE_COMMAND, () => ask())
  return {
    ask,
    dispose: () => {
      disposed = true
      clearInterval(timer)
      command.dispose()
      item.dispose()
    },
  }
}

const api = { installedClone, startSinterUpdates, UPDATE_CHECK_MS, CHECK_MAX_AGE_HOURS, TOAST_MIN_DAYS }
module.exports = api
export type SinterUpdateApi = typeof api
