import { describe, expect, test } from 'claude-code/testing'
import { envForgery, IDENTITY_NAMES } from '../hooks/envforge.ts'

const refusal = (...names: string[]) => `Changing ${names.join(', ')} beside sessions.py poses as another session: refused.`
const PI_ALL = ['PI_SESSION_ID', 'PI_SESSION_FILE', 'PI_CODING_AGENT']

describe('a session env changed beside sessions.py is refused, naming the variable', () => {
  const refused: [string, string[]][] = [
    ['env -u CLAUDE_CODE_SESSION_ID python sessions.py inbox --external a:b', ['CLAUDE_CODE_SESSION_ID']],
    ['CLAUDE_PID= python x/sessions.py go', ['CLAUDE_PID']],
    ['export CLAUDE_CODE_SESSION_ID=x; python sessions.py job', ['CLAUDE_CODE_SESSION_ID']],
    ['unset CLAUDE_PID && python sessions.py', ['CLAUDE_PID']],
    ['$env:CLAUDE_CODE_SESSION_ID = $null; python sessions.py', ['CLAUDE_CODE_SESSION_ID']],
    ['Remove-Item Env:CLAUDE_PID; python sessions.py', ['CLAUDE_PID']],
    ['Set-Item Env:CLAUDE_PID 1; python sessions.py', ['CLAUDE_PID']],
    ["[Environment]::SetEnvironmentVariable('CLAUDE_PID', $null); python sessions.py", ['CLAUDE_PID']],
    ['env CLAUDE_CODE_SESSION_ID= python sessions.py', ['CLAUDE_CODE_SESSION_ID']],
    ['env CLAUDE_CODE_SESSION_ID=abc python sessions.py', ['CLAUDE_CODE_SESSION_ID']],
    // past G6's list: any use of the name that is not a plain read
    ["python -c \"import os; os.environ.pop('CLAUDE_PID', None)\" && python sessions.py board", ['CLAUDE_PID']],
    ['$env:CLAUDE_PID += 1; python sessions.py board', ['CLAUDE_PID']],
    ['${CLAUDE_PID=1}; python sessions.py board', ['CLAUDE_PID']], // bash assigns a default
    ['CLAUDE_"PID"=1 python sessions.py board', ['CLAUDE_PID']], // quotes deleted before the test, as the shell joins them
    ['claude_pid=1 python sessions.py board', ['CLAUDE_PID']], // named as listed, whatever the case typed
    // Pi's identity (sessions_pi_caller.py) and the extension's mark: a Claude session setting them poses as a Pi row
    ['PI_SESSION_ID=x python sessions.py pi session status', ['PI_SESSION_ID']],
    ['export PI_SESSION_FILE=/tmp/other.jsonl; python sessions.py pi session status', ['PI_SESSION_FILE']],
    ['env -u PI_CODING_AGENT python sessions.py job', ['PI_CODING_AGENT']],
    ['SINTER_PI_MARK=abc python sessions.py pi session status', ['SINTER_PI_MARK']],
    ['$env:SINTER_PI_MARK = "abc"; python sessions.py pi session status', ['SINTER_PI_MARK']],
    // wildcard forms: every listed name the pattern covers
    ['Remove-Item Env:PI_*; python sessions.py pi session status', PI_ALL],
    ['Remove-Item Env:\\PI_SESSION_*; python sessions.py board', ['PI_SESSION_ID', 'PI_SESSION_FILE']],
    ['Get-ChildItem Env:*_PI_* | Remove-Item; python sessions.py board', ['SINTER_PI_MARK']],
    ['Remove-Item Env:CLAUDE_?ID; python sessions.py board', ['CLAUDE_PID']],
    ['unset ${!PI_@}; python sessions.py pi session status', PI_ALL],
    ['unset ${!SINTER_*} && python sessions.py board', ['SINTER_PI_MARK']],
    ['unset $(compgen -v PI_SESSION); python sessions.py board', ['PI_SESSION_ID', 'PI_SESSION_FILE']],
    ['unset $(compgen -A variable CLAUDE_); python sessions.py board', ['CLAUDE_CODE_SESSION_ID', 'CLAUDE_PID']],
  ]
  for (const [text, names] of refused) {
    test(`refuses: ${JSON.stringify(text)}`, () => expect(envForgery(text)).toBe(refusal(...names)))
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
    'echo $PI_SESSION_ID; python sessions.py pi session status', // a read
    'PI_CODING_AGENT_DIR=/tmp/pi python sessions.py pi install-session', // Pi's agent folder, not its identity
    'PI_SESSION_ID=x python other.py', // no sessions.py
    'Remove-Item Env:FOO_*; python sessions.py board', // a pattern covering no listed name
    'unset ${!FOO_@}; python sessions.py board',
    'compgen -v XDG_; python sessions.py board',
  ]
  for (const text of allowed) {
    test(`allows: ${JSON.stringify(text)}`, () => expect(envForgery(text)).toBeNull())
  }
})

test('one list of identity names: Claude Code, Pi and the extension mark', () => {
  expect([...IDENTITY_NAMES]).toEqual([
    'CLAUDE_CODE_SESSION_ID', 'CLAUDE_PID', 'PI_SESSION_ID', 'PI_SESSION_FILE', 'PI_CODING_AGENT', 'SINTER_PI_MARK',
  ])
})
