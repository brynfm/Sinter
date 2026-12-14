// Generated from main.ts by mods/build/build.mts: edit the .ts and rebuild.
// The package's one entry (sinter.sinter): the session board (extension.ts) where it can run, then the look (look.ts).
// Installed as ["workspace","ui"]: it runs where Claude Code runs. A remote window whose host lacks Sinter runs it here
// as UI: theme and chat font only, the board's view and commands hidden (spec D6; S2 note
// docs/knowledge/vscode-remote-window-theme-and-settings-from-workspace-host-extension.md).
'use strict'





const vscode                          = require('vscode')


// The board's activate returns the Workspace's chat opener (j526).


const board            = require('./extension.js')
const look       = require('./look.js')
const sessions               = require('./workspace.js')
const { registerViewPlaces, closeRestoredBoardTabs }                = require('./viewPlaces.js')

const UI = 1 // vscode.ExtensionKind.UI, as a number: the tests run without the vscode module's enum

// As UI in a remote window the board would read this machine's files, not the remote host's where Claude Code runs.
// Kind unknown (older VS Code): runs, as before the merge.
const boardRunsHere = (kind                    , remoteName                    )          =>
  !(remoteName && kind === UI)

// Old board package still here (window not reloaded since the swap, or a remote host still holding it): it owns the
// same view container and view ids, so this one starts no board and sets no context key; the look still runs.
const OLD_BOARD = 'cide.claude-board'

// No board here: undefined, and the Workspace only says where each chat is; a board tab restored by a reload closes.
function startBoard(context                     )                         {
  if (vscode.extensions.getExtension(OLD_BOARD)) {
    closeRestoredBoardTabs(vscode, context)
    return undefined
  }
  if (!boardRunsHere(context.extension?.extensionKind, vscode.env.remoteName)) {
    void vscode.commands.executeCommand('setContext', 'sinter.boardElsewhere', true)
    closeRestoredBoardTabs(vscode, context)
    return undefined
  }
  try {
    return board.activate(context)
  } catch (error) {
    console.error('Sinter: the session board did not start', error) // the look runs anyway
    return undefined
  }
}

async function activate(context                     )                {
  registerViewPlaces(vscode, context) // the chats list moves even where the board does not run
  const openChat = startBoard(context)
  try {
    sessions.activate(vscode, context, openChat)
  } catch {
    console.error('Sinter: the workspace could not start. The session board remains available.')
  }
  await look.activate(context)
}

function deactivate()       {}

module.exports = { activate, deactivate, boardRunsHere }
