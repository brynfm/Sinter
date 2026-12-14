// Where Sinter's views sit (j528): the board page in an editor tab, VS Code's own move picker for the board and the
// chats list, and a reset of both. VS Code has no API to read or set a view's place: moves go through its picker
// (workbench.action.moveFocusedView, given the view id), and VS Code remembers the place.
'use strict'

import type * as vs from 'vscode'

const path: typeof import('node:path') = require('node:path')

type Vscode = typeof import('vscode')

// A live host of the board page: the side bar view or the editor tab. Both have these two members.
type BoardHost = { readonly webview: vs.Webview; readonly onDidDispose: vs.Event<void> }

const BOARD_TAB = 'sinter.board' // the tab's viewType; package.json activates on onWebviewPanel:sinter.board
const MOVE_REFUSED = 'Sinter could not move that view here.'
const RESET_REFUSED = 'Sinter could not reset its view places.'
const STATUS_MS = 5000

// The packed icons beside this file (resources/), for the tab's title.
const tabIcon = (vscode: Vscode): { light: vs.Uri; dark: vs.Uri } => ({
  light: vscode.Uri.file(path.join(__dirname, 'resources', 'necks-light.svg')),
  dark: vscode.Uri.file(path.join(__dirname, 'resources', 'necks-dark.svg')),
})

// The board page in an editor tab. The board fills the page and answers its messages (`attach`); the tab only exists.
// Options at creation are the panel's own (kept while hidden); the board sets the webview's, as for the side bar view.
// Never closed on deactivation: a reload disposes the extension first, and a closed tab is not saved to restore.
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
    this.adopt(this.vscode.window.createWebviewPanel(BOARD_TAB, 'Sinter · Board', this.vscode.ViewColumn.Active,
      { retainContextWhenHidden: true }))
  }

  // A tab made here or restored by VS Code after a window reload; a second one while one is live is closed.
  adopt(panel: vs.WebviewPanel): void {
    if (this.panel) {
      panel.dispose()
      return
    }
    this.panel = panel
    panel.iconPath = tabIcon(this.vscode)
    panel.onDidDispose(() => {
      if (this.panel === panel) this.panel = null
    })
    this.attach(panel)
  }

  // VS Code hands a tab open before the reload back through this.
  restoring(): vs.Disposable {
    return this.vscode.window.registerWebviewPanelSerializer(BOARD_TAB, {
      deserializeWebviewPanel: async panel => this.adopt(panel),
    })
  }
}

// Where the board does not run (a remote window's UI side, the old board package): a restored board tab is closed.
const closeRestoredBoardTabs = (vscode: Vscode, context: vs.ExtensionContext): void => {
  context.subscriptions.push(vscode.window.registerWebviewPanelSerializer(BOARD_TAB, {
    deserializeWebviewPanel: async panel => panel.dispose(),
  }))
}

// Each command with its arguments in turn; the first refused or throwing one ends the run (unless keepGoing) with one
// status line, never a throw.
const runInTurn = async (vscode: Vscode, calls: [string, ...unknown[]][], keepGoing: boolean, refusal: string): Promise<void> => {
  let refused = false
  for (const call of calls) {
    try {
      await vscode.commands.executeCommand(...call)
    } catch {
      refused = true
      if (!keepGoing) break
    }
  }
  if (refused) vscode.window.setStatusBarMessage(refusal, STATUS_MS)
}

// Registered by main.ts whether the board runs here or not: the chats list moves either way. The picker gets the view
// id: a webview view can lose the focused-view context before the picker command arrives.
const registerViewPlaces = (vscode: Vscode, context: vs.ExtensionContext): void => {
  const move = (view: string) => () =>
    runInTurn(vscode, [[`${view}.focus`], ['workbench.action.moveFocusedView', view]], false, MOVE_REFUSED)
  context.subscriptions.push(
    vscode.commands.registerCommand('sinter.board.move', move('claudeBoard.view')),
    vscode.commands.registerCommand('sinter.sessions.move', move('sinter.sessions')),
    // Both views back to where package.json puts them; one refused still lets the other go back.
    vscode.commands.registerCommand('sinter.views.reset', () => runInTurn(vscode,
      [['claudeBoard.view.resetViewLocation'], ['sinter.sessions.resetViewLocation']], true, RESET_REFUSED)),
  )
}

const api = { BoardTab, closeRestoredBoardTabs, registerViewPlaces }
module.exports = api
export type ViewPlacesApi = typeof api
export type { BoardHost }
