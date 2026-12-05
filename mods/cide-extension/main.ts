// The package's one entry (cide.cide): the session board (extension.ts) where it can run, then the look (look.ts).
// Installed as ["workspace","ui"]: it runs where Claude Code runs. A remote window whose host lacks CIDE runs it here
// as UI: theme and chat font only, the board's view and commands hidden (spec D6; S2 note
// docs/knowledge/vscode-remote-window-theme-and-settings-from-workspace-host-extension.md).
'use strict'

import type * as vs from 'vscode'

const vscode: typeof import('vscode') = require('vscode')

type Part = { activate(context: vs.ExtensionContext): void | Promise<void>; deactivate(): void }

const board: Part = require('./extension.js')
const look: Part = require('./look.js')

const UI = 1 // vscode.ExtensionKind.UI, as a number: the tests run without the vscode module's enum

// As UI in a remote window the board would read this machine's files, not the remote host's where Claude Code runs.
// Kind unknown (older VS Code): runs, as before the merge.
const boardRunsHere = (kind: number | undefined, remoteName: string | undefined): boolean =>
  !(remoteName && kind === UI)

async function activate(context: vs.ExtensionContext): Promise<void> {
  if (boardRunsHere(context.extension?.extensionKind, vscode.env.remoteName)) board.activate(context)
  else void vscode.commands.executeCommand('setContext', 'cide.boardElsewhere', true)
  await look.activate(context)
}

function deactivate(): void {}

module.exports = { activate, deactivate, boardRunsHere }
