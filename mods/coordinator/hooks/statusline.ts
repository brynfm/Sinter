// The session's own line above its chat box (user 2026-10-15): which calls read it again. Pure; sessionview.ts runs
// `sessions.py here` and hands its line to $.ui.status.

import { isShellTool } from './sessionstool.ts'

type Call = { tool: string; command?: unknown; agentId?: string }

// The main loop's own sessions.py call (status, go, job, wait, backlog...) may change its job, list or stuck line.
export const refreshesStatusLine = (e: Call) =>
  e.agentId === undefined && isShellTool(e.tool) && typeof e.command === 'string'
  && e.command.includes('sessions.py')
