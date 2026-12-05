// Generated from main.ts by mods/build/build.mts: edit the .ts and rebuild.
// The package's one entry (cide.cide): the session board (extension.ts) where it can run, then the look (look.ts).
// Installed as ["workspace","ui"]: it runs where Claude Code runs. A remote window whose host lacks CIDE runs it here
// as UI: theme and chat font only, the board's view and commands hidden (spec D6; S2 note
// docs/knowledge/vscode-remote-window-theme-and-settings-from-workspace-host-extension.md).
'use strict'



const vscode                          = require('vscode')



const board       = require('./extension.js')
const look       = require('./look.js')

const UI = 1 // vscode.ExtensionKind.UI, as a number: the tests run without the vscode module's enum

// As UI in a remote window the board would read this machine's files, not the remote host's where Claude Code runs.
// Kind unknown (older VS Code): runs, as before the merge.
const boardRunsHere = (kind                    , remoteName                    )          =>
  !(remoteName && kind === UI)

async function activate(context                     )                {
  if (boardRunsHere(context.extension?.extensionKind, vscode.env.remoteName)) board.activate(context)
  else void vscode.commands.executeCommand('setContext', 'cide.boardElsewhere', true)
  await look.activate(context)
}

function deactivate()       {}

module.exports = { activate, deactivate, boardRunsHere }
