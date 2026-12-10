// The look, started by main.ts wherever sinter.sinter runs (UI in a remote window included). Three jobs:
// - once: Sinter and JetBrains Mono in the Claude chat, written to the user's settings (a theme alone waits for the user
//   to pick it; `sinter.py install` captures the installer's "pick Sinter" line, CIDE j397). A user value in any look key
//   counts as applied: sinter.sinter's globalState starts empty, even where cide.cide-look ran before (spec D6).
// - once: old theme names to the current ones (j33).
// - once: VS Code's device-follow pair, Sinter dark and Sinter Light light, each key the user left unset (j308 P5).
// - always: the chat font follows the theme (j23).
// A later choice of the user's stands.
'use strict'

import type * as vs from 'vscode'

const vscode: typeof import('vscode') = require('vscode')

type Setting = { key: string; value: string }

const CHAT_FONT = "'JetBrains Mono', monospace"
const LOOK: readonly Setting[] = [
  { key: 'workbench.colorTheme', value: 'Sinter' },
  { key: 'chat.fontFamily', value: CHAT_FONT }, // the Claude chat reads its fonts only from these two
  { key: 'chat.editor.fontFamily', value: CHAT_FONT },
]
// Theme labels before a rename -> now, once (j33, then the product rename). OLD_THEMES are frozen reader labels (MAP
// readers); CURRENT_THEMES is the same list in step, the labels now. A label that maps to itself writes nothing.
const OLD_THEMES: readonly string[] = ['CIDE', 'CIDE Light', 'CIDE Dark', 'CIDE Work Light', 'CIDE Work Dark']
const CURRENT_THEMES: readonly string[] = ['Sinter', 'Sinter Light', 'Sinter Dark', 'Sinter Light', 'Sinter Dark']
const renamedThemes = (olds: readonly string[], currents: readonly string[]): Record<string, string> =>
  Object.fromEntries(olds.map((old, index) => [old, currents[index]]))
const RENAMED: Record<string, string> = renamedThemes(OLD_THEMES, CURRENT_THEMES)
const RENAME_DONE = 'sinter.look.renamed'
const APPLIED = 'sinter.look.applied' // global state: true once the look is in this machine's user settings
// For the user's own window.autoDetectColorScheme switch. Own flag: in LOOK a user value would mark the look applied, and
// APPLIED is already true on machines set up before this.
const PREFERRED: readonly Setting[] = [
  { key: 'workbench.preferredDarkColorTheme', value: 'Sinter' },
  { key: 'workbench.preferredLightColorTheme', value: 'Sinter Light' },
]
const PREFERRED_DONE = 'sinter.look.preferred'
const CHAT_KEYS = ['chat.fontFamily', 'chat.editor.fontFamily']
const PLAIN_THEMES = ['Sinter Light', 'Sinter Dark']

// The settings still to write: none once applied or when the user holds a value for any look key, else the whole look.
// `userValue`: the user's own (global) value, undefined = none.
const lookUpdates = (applied: boolean, userValue: (key: string) => unknown): Setting[] =>
  applied || LOOK.some(setting => userValue(setting.key) !== undefined) ? [] : [...LOOK]

// The pair still to write: none once done, else each key the user holds no value for.
const preferredUpdates = (done: boolean, userValue: (key: string) => unknown): Setting[] =>
  done ? [] : PREFERRED.filter(setting => userValue(setting.key) === undefined)

// j23: a plain theme takes the chat to VS Code's standard font, Sinter brings JetBrains Mono back. `saved`: the user's
// own value; a font they chose themselves stays. undefined = remove the setting.
const chatFontUpdates = (theme: unknown, saved: (key: string) => unknown): { key: string; value: string | undefined }[] => {
  if (typeof theme === 'string' && PLAIN_THEMES.includes(theme))
    return CHAT_KEYS.filter(key => saved(key) === CHAT_FONT).map(key => ({ key, value: undefined }))
  if (theme === 'Sinter')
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
  if (context.globalState.get<boolean>(PREFERRED_DONE) !== true) {
    try {
      for (const setting of preferredUpdates(false, key => config.inspect(key)?.globalValue))
        await config.update(setting.key, setting.value, vscode.ConfigurationTarget.Global)
      await context.globalState.update(PREFERRED_DONE, true)
    } catch {
      // Not remembered: the next start writes what is still unset.
    }
  }
  const updates = lookUpdates(context.globalState.get<boolean>(APPLIED) === true,
    key => config.inspect(key)?.globalValue)
  try {
    for (const setting of updates) await config.update(setting.key, setting.value, vscode.ConfigurationTarget.Global)
  } catch (error) {
    // Not remembered. The first write failed: the next start tries again. A later one failed (the theme written, the
    // chat font not): never retried, as the next start reads that theme as the user's own. The font comes back by
    // the warning's by-hand step, or by picking Sinter in Preferences: Color Theme from another theme (followTheme).
    void vscode.window.showWarningMessage(`Sinter look: the user settings could not be written (${
      error instanceof Error ? error.message : String(error)}). Pick "Sinter" (Preferences: Color Theme) and set `
      + `chat.fontFamily and chat.editor.fontFamily to "${CHAT_FONT}" by hand.`)
    return
  }
  await context.globalState.update(APPLIED, true)
  if (updates.length > 0)
    void vscode.window.showInformationMessage('Sinter look on: Sinter, and JetBrains Mono in the Claude chat (a font '
      + 'just installed shows after you restart VS Code). Set only this once: change either as usual.')
}

function deactivate(): void {}

module.exports = { activate, deactivate, lookUpdates, chatFontUpdates, preferredUpdates, renamedThemes, LOOK, APPLIED,
  PREFERRED, PREFERRED_DONE, RENAMED, OLD_THEMES, CURRENT_THEMES }
