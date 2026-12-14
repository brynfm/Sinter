// Where Sinter's views sit (j528): the board page in an editor tab, VS Code's own move picker for the board and the
// chats list, and a reset of both. VS Code has no API to read or set a view's place: moves go through its picker
// (focus the view, then workbench.action.moveFocusedView), and VS Code remembers the place.
'use strict'

import type * as vs from 'vscode'

type Vscode = typeof import('vscode')

// A live host of the board page: the side bar view or the editor tab. Both have these two members.
type BoardHost = { readonly webview: vs.Webview; readonly onDidDispose: vs.Event<void> }

const MOVE_REFUSED = 'Sinter could not move that view here.'
const STATUS_MS = 5000

// The board page in an editor tab. The board fills the page and answers its messages (`attach`); the tab only exists.
// Options at creation are the panel's own (kept while hidden); the board sets the webview's, as for the side bar view.
class BoardTab {
  declare vscode: Vscode
  declare attach: (host: BoardHost) => void
  declare panel: vs.WebviewPanel | null

  constructor(vscode: Vscode, attach: (host: BoardHost) => void) {
    this.vscode = vscode
    this.attach = attach
    this.panel = null
  }

  // A second open brings the same tab forward.
  open(): void {
    if (this.panel) {
      this.panel.reveal()
      return
    }
    const panel = this.vscode.window.createWebviewPanel('sinter.board', 'Sinter · Board', this.vscode.ViewColumn.Active,
      { retainContextWhenHidden: true })
    this.panel = panel
    panel.onDidDispose(() => {
      if (this.panel === panel) this.panel = null
    })
    this.attach(panel)
  }
}

// Each command is run in turn; the first refused or throwing one ends the run with one status line, never a throw.
const runInTurn = async (vscode: Vscode, commands: string[], keepGoing: boolean): Promise<void> => {
  let refused = false
  for (const command of commands) {
    try {
      await vscode.commands.executeCommand(command)
    } catch {
      refused = true
      if (!keepGoing) break
    }
  }
  if (refused) vscode.window.setStatusBarMessage(MOVE_REFUSED, STATUS_MS)
}

// Registered by main.ts whether the board runs here or not: the chats list moves either way.
const registerViewPlaces = (vscode: Vscode, context: vs.ExtensionContext): void => {
  const move = (view: string) => () => runInTurn(vscode, [`${view}.focus`, 'workbench.action.moveFocusedView'], false)
  context.subscriptions.push(
    vscode.commands.registerCommand('sinter.board.move', move('claudeBoard.view')),
    vscode.commands.registerCommand('sinter.sessions.move', move('sinter.sessions')),
    // Both views back to where package.json puts them; one refused still lets the other go back.
    vscode.commands.registerCommand('sinter.views.reset', () =>
      runInTurn(vscode, ['claudeBoard.view.resetViewLocation', 'sinter.sessions.resetViewLocation'], true)),
  )
}

const api = { BoardTab, registerViewPlaces }
module.exports = api
export type ViewPlacesApi = typeof api
export type { BoardHost }
