// Focus back after a coordinator open (j169 rev 3 R5): Claude Code's editor.open has no keep-focus option (j161 4b),
// so the tab in front before the open is recorded, and once the opened session's tab reaches the front it is given back.
// Claude Code 2.1.337 resolves editor.open before VS Code reports the new tab when a Claude group already exists (T6
// review I1): the tab is waited for on tab events, bounded by PUT_BACK_WAIT_MS.
'use strict'

import type * as vs from 'vscode'

const vscode: typeof import('vscode') = require('vscode')

// Long enough for the tab event (ms after the open); short, so a late put-back never follows a click on the new tab.
const PUT_BACK_WAIT_MS = 5_000
// workbench.action.focus<N>EditorGroup: VS Code has these eight; N = viewColumn (both grid order).
const GROUP_ORDINALS = ['First', 'Second', 'Third', 'Fourth', 'Fifth', 'Sixth', 'Seventh', 'Eighth']

// The tab in front, its group's column and its index there, taken before a coordinator open.
type Front = { tab: vs.Tab; column: number; index: number }
const frontTab = (): Front | null => {
  const group = vscode.window.tabGroups.activeTabGroup
  const tab = group && group.activeTab
  return tab ? { tab, column: group.viewColumn, index: group.tabs.indexOf(tab) } : null
}

// What a tab shows, for matching it after VS Code replaced its object (a group added or removed): a file, both sides of a
// diff, a webview's type; '' for kinds with none (a terminal editor): matched by label and recorded index then.
const tabKey = (tab: vs.Tab): string => {
  const input: unknown = tab.input
  if (!input || typeof input !== 'object') return ''
  if ('original' in input && 'modified' in input) return `diff:${String(input.original)}|${String(input.modified)}`
  if ('uri' in input) return `uri:${String(input.uri)}`
  if ('viewType' in input) return `view:${String(input.viewType)}`
  return ''
}
const sameTab = (a: vs.Tab, b: vs.Tab): boolean => a === b || (a.label === b.label && tabKey(a) === tabKey(b))

// The recorded tab's index in its group now: the same object, else the tab at the recorded index when it matches
// (two same-labelled keyless tabs), else the first match; -1 when gone.
const indexNow = (tabs: readonly vs.Tab[], before: Front): number => {
  const same = tabs.indexOf(before.tab)
  if (same >= 0) return same
  const there = tabs[before.index]
  if (there && sameTab(there, before.tab)) return before.index
  return tabs.findIndex(tab => sameTab(tab, before.tab))
}

// The opened tab is in front: its group focused first when another, then workbench.action.openEditorAtIndex (the
// active group's editor at that index; any tab kind, webviews too). Both commands checked in the installed VS Code's
// workbench (2026-12-06). The previous tab gone, or its group past the eighth: left as it is.
const putBack = async (before: Front, opened: (tab: vs.Tab) => boolean): Promise<void> => {
  const now = frontTab()
  if (!now || !opened(now.tab)) return
  const group = vscode.window.tabGroups.all.find(g => g.viewColumn === before.column)
  const index = group ? indexNow(group.tabs, before) : -1
  if (index < 0) return
  if (now.column !== before.column) {
    const ordinal = GROUP_ORDINALS[before.column - 1]
    if (!ordinal) return
    await vscode.commands.executeCommand(`workbench.action.focus${ordinal}EditorGroup`)
  }
  await vscode.commands.executeCommand('workbench.action.openEditorAtIndex', index)
}

// After editor.open resolved: looks now and on each tab event. The opened tab (`opened`) in front -> put back once
// (`before` null: nothing to give back); seen but not in front (the user or Claude Code kept the front elsewhere) ->
// stop; neither within PUT_BACK_WAIT_MS -> stop. `done` runs once, at the end of each path (SeenStamp waits on it).
const putBackAfterOpen = (before: Front | null, opened: (tab: vs.Tab) => boolean, done: () => void): void => {
  let state: 'waiting' | 'putting' | 'over' = 'waiting'
  const listeners: vs.Disposable[] = []
  const finish = (): void => {
    if (state === 'over') return
    state = 'over'
    clearTimeout(timer)
    for (const listener of listeners) listener.dispose()
    done()
  }
  const timer = setTimeout(finish, PUT_BACK_WAIT_MS)
  timer.unref() // never holds a process open (tests)
  const look = (): void => {
    if (state !== 'waiting') return
    const now = frontTab()
    if (now && opened(now.tab)) {
      if (!before) return finish()
      state = 'putting'
      void putBack(before, opened).catch(() => {}).finally(finish) // best effort: the open itself took
    } else if (vscode.window.tabGroups.all.some(group => group.tabs.some(opened))) finish()
  }
  listeners.push(vscode.window.tabGroups.onDidChangeTabs(look), vscode.window.tabGroups.onDidChangeTabGroups(look))
  look()
}

const api = { frontTab, putBackAfterOpen, PUT_BACK_WAIT_MS }
module.exports = api
export type FocusBackApi = typeof api
export type { Front }
