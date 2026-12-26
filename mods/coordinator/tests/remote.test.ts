import { expect, test } from 'claude-code/testing'
import { answersByAgent } from '../hooks/remote.ts'
import { SESSIONS_TOOL } from '../hooks/sessionstool.ts'

const RECORD = 'python sessions.py ask --for guns --answer a3 --text "A, please"'
const ARGS = ['ask', '--for', 'guns', '--answer', 'a3', '--text', 'A']
const shell = (command: unknown, agentId?: string, tool = 'Bash') => answersByAgent({ tool, command, agentId })

test("a subagent's command that records the user's answer is caught, in a shell or the sessions tool", () => {
  expect(shell(RECORD, 'a1')).toBe(true)
  expect(shell('python sessions.py ask --for guns --answer=a3 --text=A', 'a1', 'PowerShell')).toBe(true)
  expect(shell('python sessions.py ask --for guns --ans a3 --tex A', 'a1')).toBe(true) // argparse takes a prefix
  expect(answersByAgent({ tool: SESSIONS_TOOL, args: ARGS, agentId: 'a1' })).toBe(true)
})

test("the main loop's, a read of its own answer, another ask or another tool's call is not", () => {
  expect(shell(RECORD)).toBe(false)
  expect(answersByAgent({ tool: SESSIONS_TOOL, args: ARGS })).toBe(false)
  expect(shell('python sessions.py ask --answer a3', 'a1')).toBe(false)
  expect(shell('python sessions.py ask --why "which map?"', 'a1')).toBe(false)
  expect(shell(RECORD, 'a1', 'Read')).toBe(false)
  expect(shell(42, 'a1')).toBe(false)
})

// The fault: an agent of the coordinator's picks for the user, under the coordinator's own identity.
test("a subagent's decision for the user is caught too, the main loop's and the reading of one are not", () => {
  const decide = 'python sessions.py ask --for guns --decide a3 --option 2 --why "it fits"'
  expect(shell(decide, 'a1')).toBe(true)
  expect(shell(decide.replace('--decide a3', '--decide=a3'), 'a1', 'PowerShell')).toBe(true)
  expect(answersByAgent({ tool: SESSIONS_TOOL, args: ['ask', '--for', 'guns', '--decide', 'a3', '--option', '2'], agentId: 'a1' })).toBe(true)
  expect(shell(decide)).toBe(false)
  expect(shell('python sessions.py ask --decision a3', 'a1')).toBe(false)
})

test("a subagent's answer recorded through Monitor is caught too (M8)", () => {
  expect(shell(RECORD, 'a1', 'Monitor')).toBe(true)
  expect(shell(RECORD, undefined, 'Monitor')).toBe(false)
})
