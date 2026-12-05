// CIDE and the chat's font, set once in the user's settings the first time the look runs. A theme alone waits
// for the user to pick it, and `cide.py install` captures the installer's "pick CIDE" line (CIDE j397). Started
// by main.ts, wherever cide.cide runs. Once only: a later choice of the user's stands.
// globalState is empty after the merge into cide.cide: a user value in any look key = already applied (spec D6).
'use strict'

import type * as vs from 'vscode'

const vscode: typeof import('vscode') = require('vscode')

type Setting = { key: string; value: string }

const CHAT_FONT = "'JetBrains Mono', monospace"
const LOOK: readonly Setting[] = [
  { key: 'workbench.colorTheme', value: 'CIDE' },
  { key: 'chat.fontFamily', value: CHAT_FONT }, // the Claude chat reads its fonts only from these two
  { key: 'chat.editor.fontFamily', value: CHAT_FONT },
]
// j33: names before the rename -> now, once. No 'CIDE Dark' entry: on an empty globalState it would move a deliberate
// current 'CIDE Dark' to 'CIDE'.
const RENAMED: Record<string, string> = { 'CIDE Work Light': 'CIDE Light', 'CIDE Work Dark': 'CIDE Dark' }
const RENAME_DONE = 'cide.look.renamed'
const APPLIED = 'cide.look.applied' // global state: true once the look is in this machine's user settings
const CHAT_KEYS = ['chat.fontFamily', 'chat.editor.fontFamily']
const PLAIN_THEMES = ['CIDE Light', 'CIDE Dark']

// The settings still to write: none once applied or when the user holds a value for any look key, else the whole look.
// `userValue`: the user's own (global) value, undefined = none.
const lookUpdates = (applied: boolean, userValue: (key: string) => unknown): Setting[] =>
  applied || LOOK.some(setting => userValue(setting.key) !== undefined) ? [] : [...LOOK]

// j23: a plain theme takes the chat to VS Code's standard font, CIDE brings JetBrains Mono back. `saved`: the user's
// own value; a font they chose themselves stays. undefined = remove the setting.
const chatFontUpdates = (theme: unknown, saved: (key: string) => unknown): { key: string; value: string | undefined }[] => {
  if (typeof theme === 'string' && PLAIN_THEMES.includes(theme))
    return CHAT_KEYS.filter(key => saved(key) === CHAT_FONT).map(key => ({ key, value: undefined }))
  if (theme === 'CIDE')
    return CHAT_KEYS.filter(key => saved(key) === undefined).map(key => ({ key, value: CHAT_FONT }))
  return []
}

const followTheme = async (): Promise<void> => {
  const config = vscode.workspace.getConfiguration()
  const updates = chatFontUpdates(config.get('workbench.colorTheme'), key => config.inspect(key)?.globalValue)
  for (const update of updates) await config.update(update.key, update.value, vscode.ConfigurationTarget.Global)
}

async function activate(context: vs.ExtensionContext): Promise<void> {
  context.subscriptions.push(vscode.window.onDidChangeActiveColorTheme(() => {
    void followTheme().catch(() => {}) // settings that will not write: the font stays, the theme still changed
  }))
  const config = vscode.workspace.getConfiguration()
  if (context.globalState.get<boolean>(RENAME_DONE) !== true) {
    try {
      const renamed = RENAMED[String(config.get('workbench.colorTheme'))]
      if (renamed) await config.update('workbench.colorTheme', renamed, vscode.ConfigurationTarget.Global)
      await context.globalState.update(RENAME_DONE, true)
    } catch {
      // Not remembered: the next start tries again.
    }
  }
  const updates = lookUpdates(context.globalState.get<boolean>(APPLIED) === true,
    key => config.inspect(key)?.globalValue)
  try {
    for (const setting of updates) await config.update(setting.key, setting.value, vscode.ConfigurationTarget.Global)
  } catch (error) {
    // Not remembered: the next start tries again.
    void vscode.window.showWarningMessage(`CIDE look: the user settings could not be written (${
      error instanceof Error ? error.message : String(error)}). Pick "CIDE" (Preferences: Color Theme) and set `
      + `chat.fontFamily and chat.editor.fontFamily to "${CHAT_FONT}" by hand.`)
    return
  }
  await context.globalState.update(APPLIED, true)
  if (updates.length > 0)
    void vscode.window.showInformationMessage('CIDE look on: CIDE, and JetBrains Mono in the Claude chat (a font '
      + 'just installed shows after you restart VS Code). Set only this once: change either as usual.')
}

function deactivate(): void {}

module.exports = { activate, deactivate, lookUpdates, chatFontUpdates, LOOK, APPLIED }
