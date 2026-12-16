// Generated from sinterUpdate.ts by mods/build/build.mts: edit the .ts and rebuild.
// Sinter update from VS Code: the background check (`sinter.py update --check`, which writes the cache the board's
// update line reads) and the board's Update Sinter button, which runs nothing until VS Code's own confirm is clicked.
'use strict'




const fs                           = require('node:fs')
const path                             = require('node:path')
const childProcess                                      = require('node:child_process') // through the module: a test's stand-in is seen

const UPDATE_CHECK_MS = 6 * 3600_000
// Under the interval: a tick never finds the last check's cache still fresh and skips (it would then check every 12 h).
const CHECK_MAX_AGE_HOURS = 5
const UPDATE_TERMINAL = 'Sinter update'
const UPDATE_BUTTON = 'Update Sinter'




const sinterScript = (clone        )         => clone + '/sinter.py'

// The clone `sinter.py install` recorded (<config>/sinter/installed.json, key sinter): an absolute folder holding
// sinter.py, else null. A relative or dash-led value would reach python's argv or the cwd; none is used.
const installedClone = (env     , home        )                => {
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
// lock. No clone: nothing started.
const checkForUpdate = (python        , clone               )       => {
  if (!clone) return
  try {
    const child = childProcess.spawn(python, [sinterScript(clone), 'update', '--check', '--max-age-hours',
      String(CHECK_MAX_AGE_HOURS)], { cwd: clone, detached: true, stdio: 'ignore', windowsHide: true })
    child.on('error', () => {}) // no python: the next check tries again
    child.unref()
  } catch {
    // Could not start: the next check tries again.
  }
}

// The check now and every 6 h, the record and python read afresh each time; dispose stops the timer.
const startUpdateChecks = (python              , env     , home        )                      => {
  const run = ()       => checkForUpdate(python(), installedClone(env, home))
  run()
  const timer = setInterval(run, UPDATE_CHECK_MS)
  timer.unref?.() // never keeps a host (or a test) alive
  return { dispose: () => clearInterval(timer) }
}

// The terminal that runs the update in the clone, where the person sees its output and any refusal.
const updateTerminalOptions = (python        , clone        ) => ({
  name: UPDATE_TERMINAL, cwd: clone, shellPath: python, shellArgs: [sinterScript(clone), 'update', '--apply'],
})

const updateRunning = (window              )          =>
  window.terminals.some(terminal => terminal.name === UPDATE_TERMINAL && terminal.exitStatus === undefined)

// The page's updateSinter message: a page is model-drivable, so it only asks. Shown only while the extension's own
// latest board data holds an update; VS Code's modal confirm (no page can click it) shows that line, and only its
// Update Sinter button opens the terminal. A click while that terminal still runs is ignored: one update at a time.
const askToUpdate = async (window              , latest                      , python        , env     ,
  home        )                => {
  const update = latest && latest.board ? latest.board.sinter_update : null
  if (!update || typeof update.line !== 'string' || updateRunning(window)) return
  const clone = installedClone(env, home)
  if (!clone) {
    void window.showInformationMessage('No Sinter clone found: run sinter.py install.')
    return
  }
  const choice = await window.showInformationMessage(update.line, { modal: true }, UPDATE_BUTTON)
  if (choice !== UPDATE_BUTTON || updateRunning(window)) return
  try {
    window.createTerminal(updateTerminalOptions(python, clone)).show()
  } catch {
    void window.showWarningMessage('Could not open a terminal: run python sinter.py update --apply in the Sinter folder.')
  }
}

const api = { installedClone, startUpdateChecks, askToUpdate }
module.exports = api

