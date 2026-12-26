// Changing the usage level from the board. A click only asks: VS Code's own modal confirm (no page can click it) starts
// `sinter.py profile --tier <level> --apply` (updateRun.ts). A page message is model-drivable (the page files are
// writable), so it may only name one of LEVELS; the clone, the level installed now and the confirm's words come from
// the install's record and folders, read here, and from nothing the board shows.
'use strict'

import type * as vs from 'vscode'
import type { SinterUpdateApi } from './sinterUpdate'
import type { RunGuard, UpdateRunApi } from './updateRun'

const fs: typeof import('node:fs') = require('node:fs')
const path: typeof import('node:path') = require('node:path')
const { installedClone }: SinterUpdateApi = require('./sinterUpdate.js')
const { ALREADY_RUNNING, NOT_NOW, runSinter }: UpdateRunApi = require('./updateRun.js')

// Twins of sessions_level.py (LEVELS of sinterlib/levels.py too); tests/test_levels.py pins all three and severalFolders.
const LEVELS = ['economy', 'standard', 'full', 'extended'] as const
const ONE_FOLDER = 'Applies to every project on this machine.'
const SEVERAL_FOLDERS = "Applies to every project opened with this Claude folder; other accounts' folders follow at " +
  'their next install.'

const LEVEL_BUTTON = 'Change level'
const LEVEL_TERMINAL = 'Sinter level'
const CONSEQUENCES = 'Rewrites the rules and settings Sinter installed; replaced files are backed up. Installs Sinter as ' +
  'it now stands in its folder. Open sessions keep the old level until restarted.'
const NO_CLONE = 'No Sinter folder is recorded for this Claude folder: run python sinter.py install --harness claude in your Sinter folder.'
const OLDER_CLONE = 'The Sinter folder holds an older version without these usage levels: update Sinter first.'
const NOT_FINISHED = 'The level change did not finish: the Sinter level terminal says why and how to undo.'
const NOT_FINISHED_CLOSED = 'The level change did not finish. To see the level now, run python sinter.py profile in the ' +
  'Sinter folder.' // its terminal is gone
const PROBLEM = ' The install reported a problem: see the Sinter level terminal.'
const PROBLEM_CLOSED = ' The install reported a problem: run python sinter.py install --harness claude in the Sinter folder to see it.'

type Env = Record<string, string | undefined>
type Level = typeof LEVELS[number]

const configFolder = (env: Env, home: string): string => env.CLAUDE_CONFIG_DIR || path.join(home, '.claude') // as installedClone

const commandFor = (level: Level): string => `python sinter.py profile --tier ${level} --apply`

// The level the install recorded; null: no record, unreadable, none in it, or one unknown here.
const installedLevel = (env: Env, home: string): Level | null => {
  try {
    const record = JSON.parse(fs.readFileSync(path.join(configFolder(env, home), 'sinter', 'installed.json'), 'utf8'))
    return LEVELS.find(level => level === record?.level) ?? null
  } catch {
    return null
  }
}

const folderKey = (folder: string): string => {
  let real = path.resolve(folder)
  try {
    real = fs.realpathSync.native(folder)
  } catch {
    // Not there: compared as spelled.
  }
  return process.platform === 'win32' ? real.toLowerCase() : real
}

// Whether this machine has a config folder per account: this one is not ~/.claude, or another holds an install.
const severalFolders = (env: Env, home: string): boolean => {
  if (folderKey(configFolder(env, home)) !== folderKey(path.join(home, '.claude'))) return true
  try {
    return fs.readdirSync(home).some(name => name.startsWith('.claude-') &&
      fs.existsSync(path.join(home, name, 'sinter', 'installed.json')))
  } catch {
    return false
  }
}

// The answer to every level button. The record is read afresh each time. The modal always shows, for the level installed
// now too: the machine list may be ahead of the record, and `profile` settles it.
const levelAsker = (host: { window: Pick<typeof vs.window, 'createTerminal' | 'showInformationMessage' | 'showWarningMessage'> },
  python: () => string, env: Env, home: string, guard: RunGuard): (asked: unknown) => Promise<void> => {
  let asking = false // one confirm at a time: a page posting many never stacks them

  const say = (text: string): void => void host.window.showInformationMessage(text)

  // Done = the record names the level asked for; the exit code alone does not say it.
  const outcome = (level: Level, before: Level | null, code: number | null, closed: boolean): void => {
    if (installedLevel(env, home) !== level) {
      void host.window.showWarningMessage(closed ? NOT_FINISHED_CLOSED : NOT_FINISHED)
      return
    }
    if (code === 0 && before === level) return say(`Sinter's level was already ${level}: nothing changed.`)
    const done = `Sinter's level is now ${level}. New sessions use it; restart the open ones.`
    if (code === 0) say(done)
    else void host.window.showWarningMessage(done + (closed ? PROBLEM_CLOSED : PROBLEM))
  }

  const run = (level: Level, clone: string): void => {
    const before = installedLevel(env, home)
    guard.running = true
    try {
      runSinter(host, python(), clone + '/sinter.py', clone, { terminal: LEVEL_TERMINAL, subject: 'Sinter level change',
        args: ['profile', '--tier', level, '--apply'] }, (code, closed) => {
        guard.running = false
        outcome(level, before, code, closed)
      }).show()
    } catch {
      guard.running = false
      void host.window.showWarningMessage(`Could not open a terminal: run ${commandFor(level)} in the Sinter folder.`)
    }
  }

  return async asked => {
    const level = LEVELS.find(name => name === asked) // LEVELS' own word from here on, never the message's
    if (!level || asking) return
    if (guard.running) return say(ALREADY_RUNNING)
    const clone = installedClone(env, home)
    if (!clone) return say(NO_CLONE)
    if (!fs.existsSync(path.join(clone, 'sinterlib', 'levels.py'))) return say(OLDER_CLONE)
    if (!installedLevel(env, home))
      return say(`No usage level is recorded here yet: run ${commandFor(level)} in the Sinter folder once.`)
    asking = true
    let choice: string | undefined
    try {
      const detail = severalFolders(env, home) ? `${SEVERAL_FOLDERS} ${CONSEQUENCES} Claude folder: ${configFolder(env, home)}`
        : `${ONE_FOLDER} ${CONSEQUENCES}`
      choice = await host.window.showInformationMessage(`Change Sinter's level to ${level}?`, { modal: true, detail },
        NOT_NOW, LEVEL_BUTTON)
    } finally {
      asking = false
    }
    if (choice !== LEVEL_BUTTON) return
    if (guard.running) return say(ALREADY_RUNNING) // an update confirmed meanwhile
    run(level, clone)
  }
}

const api = { LEVELS, ONE_FOLDER, SEVERAL_FOLDERS, installedLevel, levelAsker, severalFolders }
module.exports = api
export type SinterLevelApi = typeof api
