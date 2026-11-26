import { describe, expect, test } from 'claude-code/testing'
import { envForgery } from '../hooks/envforge.ts'

const REFUSAL = 'Changing CLAUDE_CODE_SESSION_ID or CLAUDE_PID beside sessions.py poses as another session: refused.'

describe('a session env changed beside sessions.py is refused', () => {
  const refused = [
    'env -u CLAUDE_CODE_SESSION_ID python sessions.py inbox --external a:b',
    'CLAUDE_PID= python x/sessions.py go',
    'export CLAUDE_CODE_SESSION_ID=x; python sessions.py job',
    'unset CLAUDE_PID && python sessions.py',
    '$env:CLAUDE_CODE_SESSION_ID = $null; python sessions.py',
    'Remove-Item Env:CLAUDE_PID; python sessions.py',
    'Set-Item Env:CLAUDE_PID 1; python sessions.py',
    "[Environment]::SetEnvironmentVariable('CLAUDE_PID', $null); python sessions.py",
    'env CLAUDE_CODE_SESSION_ID= python sessions.py',
    'env CLAUDE_CODE_SESSION_ID=abc python sessions.py',
    // past G6's list: any use of the name that is not a plain read
    "python -c \"import os; os.environ.pop('CLAUDE_PID', None)\" && python sessions.py board",
    '$env:CLAUDE_PID += 1; python sessions.py board',
    '${CLAUDE_PID=1}; python sessions.py board', // bash assigns a default
    'CLAUDE_"PID"=1 python sessions.py board', // quotes deleted before the test, as the shell joins them
  ]
  for (const text of refused) {
    test(`refuses: ${JSON.stringify(text)}`, () => expect(envForgery(text)).toBe(REFUSAL))
  }

  const allowed = [
    'python sessions.py backlog',
    'echo $CLAUDE_PID; python sessions.py backlog',
    'echo ${CLAUDE_PID}',
    'echo ${CLAUDE_PID}; python sessions.py backlog', // R38: a read beside sessions.py
    'env -u FOO python sessions.py',
    'echo $env:CLAUDE_CODE_SESSION_ID; python sessions.py board', // this check only: G6 (first) refuses env:NAME
    'echo "${env:CLAUDE_PID}" && python sessions.py board', // same: refused in the guard by G6
    'CLAUDE_PID=1 python other.py',
    'MY_CLAUDE_PID=1 python sessions.py board',
    "python sessions.py ask --run 'CLAUDE_PID= python sessions.py board' --why x", // the handover path: the value is not run
  ]
  for (const text of allowed) {
    test(`allows: ${JSON.stringify(text)}`, () => expect(envForgery(text)).toBeNull())
  }
})
