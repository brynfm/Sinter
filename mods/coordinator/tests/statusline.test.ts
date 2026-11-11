import { expect, test } from 'claude-code/testing'
import { refreshesStatusLine } from '../hooks/statusline.ts'

test("the session's own sessions.py call, in either shell, reads its line again", () => {
  expect(refreshesStatusLine({ tool: 'Bash', command: 'python C:/Users/Robin/.claude/skills/sessions/sessions.py go --task x' })).toBe(true)
  expect(refreshesStatusLine({ tool: 'PowerShell', command: 'python sessions.py status --doing y' })).toBe(true)
})

test("another command, another tool or a subagent's call does not", () => {
  expect(refreshesStatusLine({ tool: 'Bash', command: 'git status' })).toBe(false)
  expect(refreshesStatusLine({ tool: 'Read', file_path: 'sessions.py' } as never)).toBe(false)
  expect(refreshesStatusLine({ tool: 'Bash', command: 'python sessions.py status', agentId: 'a1' })).toBe(false)
})

test("the Monitor tool's command is a shell command too (M8)", () => {
  expect(refreshesStatusLine({ tool: 'Monitor', command: 'python sessions.py status --doing y' })).toBe(true)
  expect(refreshesStatusLine({ tool: 'Monitor', command: 'git status' })).toBe(false)
})
