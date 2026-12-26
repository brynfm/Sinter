// The side bar's webview protocol (spec D5): what the extension posts to the board page, and the page to it. Types
// only: the page (coordinator/dashboard/*.ts) and the extension both check against these.
import type { BoardAsk, DashboardData } from '../coordinator/hooks/board'

export type ExtensionMessage =
  | { type: 'sinterColors'; base: string; colors: Record<string, string> | null }
  | { type: 'board'; data: DashboardData; setsLevel: true } // setsLevel: this extension answers setLevel
  | { type: 'pending'; count: number } // request files waiting for the coordinator mod
  | { type: 'openAll'; done: number; total: number } // open all's progress
  | { type: 'terminals'; ids: string[] } // sessions with a terminal open
  | { type: 'capRefused'; provider: string } // j438 fix M2: Set cap typed nothing for this provider

// A control's click (the day's limit and total, its mode, the budget's week, an account, the level hint kept): the
// fields `requestBody` takes.
export type RequestPayload = {
  atOnce?: number
  total?: number | null
  weekDays?: number
  mode?: 'auto' | 'normal'
  pace?: boolean // j440: the places at once follow the week's pace
  account?: AccountRequest // alone in its request
  levelKeep?: true // alone in its request: silences the level hint, changes no level
}

// An account answer or change (j276 D3), as `sessions.py requests` applies it: `anchor` names the account (seconds into
// the week of its weekly reset); `into`, for `moved`, the tracked account whose reset moved.
export type AccountRequest = {
  action: 'track' | 'set' | 'moved' | 'notNow' | 'never' | 'reset' | 'retire'
  anchor: number
  plan?: 'pro' | 'max' | 'ultra' | 'teams-standard' | 'teams-premium'
  size?: number
  name?: string
  into?: number
}

export type PageMessage =
  | { type: 'ready' }
  | { type: 'open'; id: string; name: string | null }
  | ({ type: 'request' } & RequestPayload)
  | { type: 'terminal'; id: string }
  | { type: 'run'; session: string; ask: Pick<BoardAsk, 'id' | 'at' | 'run'> }
  | { type: 'reopen'; id: string }
  | { type: 'offer'; uuid: string } // raises VS Code's own Start question again; only its button starts the session
  | { type: 'close'; id: string } // j161: a canClose row's Claude tab; the extension checks again before it closes
  | { type: 'openAll' }
  | { type: 'setCap'; provider: string; usd: number } // j438: types `pi models budget` into a terminal, unrun
  | { type: 'updateSinter' } // asks VS Code's modal confirm; only its button runs `sinter.py update --apply`
  | { type: 'setLevel'; level: string } // asks VS Code's modal confirm; only its button runs `sinter.py profile --tier`
