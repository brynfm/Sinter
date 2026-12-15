// The panel's sentence for an unavailable local database view: fixed text chosen by the core's closed-set
// codes (start.py status `linkState`, `localReason`). Core text never reaches the panel.
'use strict'

import type { Status } from './workspaceRuntime'

const RETRY = 'Local database unavailable. Refresh to retry.'
const BROKEN_LINK = 'Project link is broken. Set up the project again, then refresh.'
const REASONS = {
  'row-bound': 'Too many open jobs and asks to show here. Use the board in a terminal.',
  'no-session-here': 'No session has run in this folder yet. Start one, then refresh.',
} as const

function unavailableText(status: Status | undefined): string {
  if (status?.linkState === 'broken') return BROKEN_LINK
  const reason = status?.localReason
  return reason && Object.hasOwn(REASONS, reason) ? REASONS[reason] : RETRY
}

const api = { unavailableText }
module.exports = api
export type WorkspaceReasonsApi = typeof api
