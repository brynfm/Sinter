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

// A group's active tab, that group's column and the tab's index there.
type Front = { tab: vs.Tab; column: number; index: number; unique: boolean }
const activeOf = (group: vs.TabGroup | undefined): Front | null => {
  const tab = group && group.activeTab
  if (!group || !tab) return null
  const unique = !group.tabs.some(other => other !== tab && sameTab(other, tab))
  return { tab, column: group.viewColumn, index: group.tabs.indexOf(tab), unique }
}
const frontTab = (): Front | null => activeOf(vscode.window.tabGroups.activeTabGroup)
// Taken before a coordinator open: the tab in front (`front`) and every group's active tab (`shown`): the opened tab
// may land in a group beside the focused one and cover that group's (final review M1). Null: no tab in front.
type Before = { front: Front; shown: Front[] }
const beforeOpen = (): Before | null => {
  const front = frontTab()
  if (!front) return null
  const shown = vscode.window.tabGroups.all.map(activeOf).filter((tab): tab is Front => tab !== null)
  return { front, shown }
}

// What a tab shows, for matching it after VS Code replaced its object (a group added or removed): a file, both sides of a
// diff, a webview's type; '' for kinds with none (a terminal editor): matched by unique label then.
const tabKey = (tab: vs.Tab): string => {
  const input: unknown = tab.input
  if (!input || typeof input !== 'object') return ''
  if ('original' in input && 'modified' in input) return `diff:${String(input.original)}|${String(input.modified)}`
  if ('uri' in input) return `uri:${String(input.uri)}`
  if ('viewType' in input) return `view:${String(input.viewType)}`
  return ''
}
const sameTab = (a: vs.Tab, b: vs.Tab): boolean => a === b || (a.label === b.label && tabKey(a) === tabKey(b))

// A stored index can now hold another conversation. Require the same object or one unique replacement.
const indexNow = (tabs: readonly vs.Tab[], before: Front): number => {
  const same = tabs.indexOf(before.tab)
  if (same >= 0) return same
  if (!before.unique) return -1
  const matches = tabs.flatMap((tab, i) => sameTab(tab, before.tab) ? [i] : [])
  return matches.length === 1 ? matches[0] : -1
}
// The recorded tab's index now in the group of its column; -1 when that group or the tab is gone.
const beforeIndex = (before: Front): number => {
  const group = vscode.window.tabGroups.all.find(g => g.viewColumn === before.column)
  return group ? indexNow(group.tabs, before) : -1
}
// The tab in front is still the recorded one: the tab putBack would give the front back to.
const isBefore = (now: Front, before: Front): boolean => now.column === before.column && beforeIndex(before) === now.index

// The opened tab is in front: workbench.action.openEditorAtIndex (the active group's editor at that index; any tab kind,
// webviews too). Landed in another group: that group's earlier active tab first (M1; same matching), then the previous
// group focused, its tab last, so the focus ends where it was. Both commands checked in the installed VS Code's
// workbench (2026-12-06). The previous tab gone, or its group past the eighth: left as it is.
const putBack = async (before: Before, opened: (tab: vs.Tab) => boolean, current: () => boolean): Promise<void> => {
  const now = frontTab()
  if (!now || !opened(now.tab)) return
  if (beforeIndex(before.front) < 0) return
  if (now.column !== before.front.column) {
    const ordinal = GROUP_ORDINALS[before.front.column - 1]
    if (!ordinal) return
    const covered = before.shown.find(shown => shown.column === now.column)
    const coveredIndex = covered ? beforeIndex(covered) : -1
    if (covered) {
      if (coveredIndex < 0) return
      await vscode.commands.executeCommand('workbench.action.openEditorAtIndex', coveredIndex)
      if (!current()) return
      const front = frontTab()
      if (!front || !isBefore(front, covered) || beforeIndex(before.front) < 0) return
    }
    await vscode.commands.executeCommand(`workbench.action.focus${ordinal}EditorGroup`)
  }
  if (!current()) return
  const group = vscode.window.tabGroups.activeTabGroup
  if (group.viewColumn !== before.front.column) return
  const index = indexNow(group.tabs, before.front)
  if (index < 0) return
  await vscode.commands.executeCommand('workbench.action.openEditorAtIndex', index)
}

// j433: the one tab `wanted` matches made the active editor of its group, that group focused (VS Code has no tab reveal
// API): putBack's route. 'gone': no tab or more than one matches now, nothing run. 'unreachable' (review M1): its group
// past the eighth, nothing run; or the focus command focused a group without it (a floating window's: the commands may
// follow the main grid), so openEditorAtIndex never runs there (it would show, and start, another tab). 'missed':
// another tab in front after the commands (moved meanwhile). 'shown': it is its group's active tab, that group in front.
type Brought = 'shown' | 'gone' | 'unreachable' | 'missed'
const bringToFront = async (wanted: (tab: vs.Tab) => boolean): Promise<Brought> => {
  const found = vscode.window.tabGroups.all.flatMap(group =>
    group.tabs.flatMap((tab, index) => (wanted(tab) ? [{ column: group.viewColumn, index }] : [])))
  if (found.length !== 1) return 'gone'
  const { column, index } = found[0]
  const ordinal = GROUP_ORDINALS[column - 1]
  if (!ordinal) return 'unreachable'
  await vscode.commands.executeCommand(`workbench.action.focus${ordinal}EditorGroup`)
  const focused = vscode.window.tabGroups.activeTabGroup
  if (!focused || focused.viewColumn !== column || !focused.tabs.some(wanted)) return 'unreachable'
  const there = focused.tabs[index]
  if (!there || !wanted(there)) return 'missed'
  await vscode.commands.executeCommand('workbench.action.openEditorAtIndex', index)
  const now = frontTab()
  return now && now.column === column && wanted(now.tab) ? 'shown' : 'missed'
}

// After editor.open resolved: looks now and on each tab event. VS Code reports a tab opened into an existing group in two
// events, present behind the front, then in front (T6 re-review N1). The opened tab (`opened`) in front -> put back once
// (`before` null: nothing to give back); another tab in front, neither `before` nor opened (the user moved) -> stop;
// `before` or no tab in front -> wait, at most PUT_BACK_WAIT_MS. `done` runs once, at the end of each path (SeenStamp
// waits on it). `ends`: the caller's pending waits, each its end function while it waits (run on deactivate).
const putBackAfterOpen = (before: Before | null, opened: (tab: vs.Tab) => boolean, done: () => void,
  ends: Set<() => void>, current: () => boolean): void => {
  let state: 'waiting' | 'putting' | 'over' = 'waiting'
  const listeners: vs.Disposable[] = []
  const finish = (): void => {
    if (state === 'over') return
    state = 'over'
    ends.delete(finish)
    clearTimeout(timer)
    for (const listener of listeners) listener.dispose()
    done()
  }
  ends.add(finish)
  const timer = setTimeout(finish, PUT_BACK_WAIT_MS)
  timer.unref() // never holds a process open (tests)
  const look = (): void => {
    if (state !== 'waiting') return
    if (!current()) return finish()
    const now = frontTab()
    if (!now) return
    if (opened(now.tab)) {
      if (!before) return finish()
      state = 'putting'
      void putBack(before, opened, () => state === 'putting' && current()).catch(() => {}).finally(finish)
    } else if (!before || !isBefore(now, before.front)) finish()
  }
  listeners.push(vscode.window.tabGroups.onDidChangeTabs(look), vscode.window.tabGroups.onDidChangeTabGroups(look))
  look()
}

const api = { beforeOpen, putBackAfterOpen, bringToFront, PUT_BACK_WAIT_MS }
module.exports = api
export type FocusBackApi = typeof api
export type { Before, Front, Brought }
