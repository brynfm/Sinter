// The look, started by main.ts wherever cide.cide runs (UI in a remote window included). Three jobs:
// - once: CIDE and JetBrains Mono in the Claude chat, written to the user's settings (a theme alone waits for the user
//   to pick it; `cide.py install` captures the installer's "pick CIDE" line, CIDE j397). A user value in any look key
//   counts as applied: cide.cide's globalState starts empty, even where cide.cide-look ran before (spec D6).
// - once: old theme names to the current ones (j33).
// - always: the chat font follows the theme (j23).
// A later choice of the user's stands.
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
// Theme labels before a rename -> now, once (j33, then the product rename). OLD_THEMES are frozen reader labels (MAP
// readers); CURRENT_THEMES is the same list in step, the labels now. A label that maps to itself writes nothing.
const OLD_THEMES: readonly string[] = ['CIDE', 'CIDE Light', 'CIDE Dark', 'CIDE Work Light', 'CIDE Work Dark']
const CURRENT_THEMES: readonly string[] = ['CIDE', 'CIDE Light', 'CIDE Dark', 'CIDE Light', 'CIDE Dark']
const renamedThemes = (olds: readonly string[], currents: readonly string[]): Record<string, string> =>
  Object.fromEntries(olds.map((old, index) => [old, currents[index]]))
const RENAMED: Record<string, string> = renamedThemes(OLD_THEMES, CURRENT_THEMES)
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
      const theme = String(config.get('workbench.colorTheme'))
      const renamed = Object.hasOwn(RENAMED, theme) ? RENAMED[theme] : undefined
      if (renamed && renamed !== theme) await config.update('workbench.colorTheme', renamed, vscode.ConfigurationTarget.Global)
      await context.globalState.update(RENAME_DONE, true)
    } catch {
      // Not remembered: the next start renames again while the old name is set.
    }
  }
  const updates = lookUpdates(context.globalState.get<boolean>(APPLIED) === true,
    key => config.inspect(key)?.globalValue)
  try {
    for (const setting of updates) await config.update(setting.key, setting.value, vscode.ConfigurationTarget.Global)
  } catch (error) {
    // Not remembered. The first write failed: the next start tries again. A later one failed (the theme written, the
    // chat font not): never retried, as the next start reads that theme as the user's own. The font comes back by
    // the warning's by-hand step, or by picking CIDE in Preferences: Color Theme from another theme (followTheme).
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

module.exports = { activate, deactivate, lookUpdates, chatFontUpdates, renamedThemes, LOOK, APPLIED, RENAMED, OLD_THEMES,
  CURRENT_THEMES }
