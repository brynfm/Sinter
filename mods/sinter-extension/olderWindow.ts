// A window opened before an install keeps running the older extension until it is reloaded, and VS Code says nothing.
// This window's version against the one in VS Code's own registry: they differ -> a status bar item that stays and one
// notification per installed version. A difference already there at the start is not told: a reload just happened and
// did not help (another VS Code profile keeps its own registry). Only a press on Reload window reloads: that interrupts the chats in the window.
'use strict'

import type * as vs from 'vscode'

const fs: typeof import('node:fs') = require('node:fs')
const path: typeof import('node:path') = require('node:path')

const REGISTRY = 'extensions.json' // beside the extensions' folders; VS Code writes it at each install
const OLDER_COMMAND = 'claudeBoard.olderWindow' // the status item's click
const RELOAD = 'Reload window'
const LATER = 'Later'
const VERSION = /^\d+\.\d+\.\d+[\w.+-]{0,40}$/ // it goes into a notification: nothing else from the file does

type OlderHost = Pick<typeof vs, 'window' | 'commands' | 'StatusBarAlignment'>
type OlderContext = { extensionPath: string; extension: { id: string; packageJSON: { version: string } } }

// The installed version when it is not `own`; null: the same, or nothing readable about it.
const otherInstalled = (id: string, own: string, registry: string | null): string | null => {
  try {
    const entries: unknown = JSON.parse(registry ?? '')
    if (!Array.isArray(entries)) return null
    const found = entries.find(each => String(each?.identifier?.id).toLowerCase() === id.toLowerCase())
    const version: unknown = found?.version
    return typeof version === 'string' && VERSION.test(version) && version !== own ? version : null
  } catch {
    return null
  }
}

const olderText = (own: string, installed: string): string =>
  `This window still runs Sinter's extension ${own}; ${installed} is installed. Until you reload the window, questions ` +
  'and buttons from Sinter may be missing. Chats at work in this window are interrupted by a reload.'

const startOlderWindow = (host: OlderHost, context: OlderContext): { look(): void; dispose(): void } => {
  const { id, packageJSON: { version: own } } = context.extension
  const registry = path.join(path.dirname(context.extensionPath), REGISTRY)
  const item = host.window.createStatusBarItem('sinter.olderWindow', host.StatusBarAlignment.Left)
  item.name = 'Sinter: older version in this window'
  item.text = '$(refresh) Reload window for Sinter'
  item.command = OLDER_COMMAND
  const asked = new Set<string>()

  const read = (): string | null => {
    try {
      return fs.readFileSync(registry, 'utf8')
    } catch {
      return null
    }
  }

  // Older from its very start: the reload did not help (another VS Code profile keeps its own versions), nor will the next.
  const reloadHelps = otherInstalled(id, own, read()) === null

  // The item follows the registry; returns the installed version when it differs.
  const compare = (): string | null => {
    const installed = reloadHelps ? otherInstalled(id, own, read()) : null
    if (installed === null) {
      item.hide()
      return null
    }
    item.tooltip = olderText(own, installed)
    item.show()
    return installed
  }

  const ask = (installed: string): void => {
    asked.add(installed)
    void Promise.resolve(host.window.showInformationMessage(olderText(own, installed), RELOAD, LATER)).then(answer =>
      answer === RELOAD ? host.commands.executeCommand('workbench.action.reloadWindow') : undefined).catch(() => {})
  }

  const command = host.commands.registerCommand(OLDER_COMMAND, () => {
    const installed = compare()
    if (installed !== null) ask(installed)
  })
  return {
    // Out of focus only the item shows: a notification there would be gone before the user looks.
    look: () => {
      const installed = compare()
      if (installed !== null && host.window.state.focused && !asked.has(installed)) ask(installed)
    },
    dispose: () => {
      command.dispose()
      item.dispose()
    },
  }
}

const api = { startOlderWindow, RELOAD, LATER }
module.exports = api
export type OlderWindowApi = typeof api
