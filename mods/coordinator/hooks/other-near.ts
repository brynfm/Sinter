// j707: a Codex account near its limit (board `otherTools`, sessions_other_usage.py): one notice per account and
// window. Indication only: nothing here feeds holds, wakes held for usage, or switch advice.

import type { BoardOtherTool } from './board.ts'

export type OtherNear = { who: string; key: string; sig: string; title: string; text: string }

const MINUTE_MS = 60_000
const LABELS = { codex: 'Codex', antigravity: 'Antigravity' } as const

// `oneLine` folds a name to one capped line (decide.ts headerName): a hand-entered name never forges a prompt line.
export const otherNear = (tools: BoardOtherTool[], dayClock: (ms: number) => string,
  oneLine: (name: string) => string): OtherNear[] => {
  const out: OtherNear[] = []
  for (const t of tools) {
    const live = t.near ? t.windows.filter(w => w.percentUsed !== null) : []
    const window = live.sort((a, b) => (b.percentUsed ?? 0) - (a.percentUsed ?? 0))[0]
    if (!window || window.percentUsed === null) continue
    const reset = window.resetsAt ? Date.parse(window.resetsAt) : NaN
    const who = oneLine(`${LABELS[t.tool] ?? 'Tool'}${t.name ? ` ${t.name}` : ''}`) + ` (${oneLine(t.key)})`
    const text = `${who} is near its ${oneLine(window.label)} limit: ${Math.round(window.percentUsed)}%` +
      `${Number.isFinite(reset) ? `, resets ${dayClock(reset)}` : ''}; indication only: nothing stops`
    out.push({ who, key: `othernear:${t.key}`, sig: `${window.label}:${Number.isFinite(reset) ? Math.round(reset / MINUTE_MS) : ''}`,
      title: 'Near a usage limit', text })
  }
  return out
}
