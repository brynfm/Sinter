// j58 T8: a command that changes CLAUDE_CODE_SESSION_ID or CLAUDE_PID beside sessions.py poses as another session
// (the cross-harness inbox trusts them to name the caller): refused. Wider than G6's ENV_TRICKS (sessionsmode.ts):
// any use of either name other than a plain read counts (`os.environ.pop`, `+=`, `${NAME=x}`), so G6 runs first and
// keeps its own text where it matches; this catches the rest.
// A PowerShell read (`$env:NAME`, `${env:NAME}`) passes this check alone, but G6 refuses any `env:NAME` beside
// sessions.py first: in the guard such a read is refused too (G6's text). Tests here cover this check alone.
// Same limit as G6: a tripwire on the honest path, blind to a name built at run time (a variable, `python -c`
// joining parts, a script file); sessions.py's own refusals still apply.
// Raw text, not `judge`: the shell parser drops assignments. Same matching text as G6 (`visibleText`): continuations
// joined, a lone `sessions.py ask --run` value cut (the handover path stays open), quotes deleted.
// Read = `$NAME`, `${NAME}`, `$env:NAME`, `${env:NAME}` not followed by `=` or `+=` (`==` is a comparison).
// Accepted false positive (R38): any text holding sessions.py and a bare name (a grep, a commit message) is refused:
// reword or split the command.
// Without the mod (sandbox sessions load no mods) there is no guard; sessions.py's own refusals (outside verbs refused
// when CLAUDE_CODE_SESSION_ID is set) still apply.

import { visibleText } from './sessionsmode.ts'

export const ENV_FORGED = 'Changing CLAUDE_CODE_SESSION_ID or CLAUDE_PID beside sessions.py poses as another session: refused.'

const SESSIONS_PY = /sessions\.py/i
const NAME = /(?<!\w)(?:CLAUDE_CODE_SESSION_ID|CLAUDE_PID)(?!\w)/gi
const READ_BEFORE = /(?:\$|\$\{|\$env:|\$\{env:)$/i
const ASSIGN_AFTER = /^\s*\+?=(?!=)/

const isRead = (text: string, start: number, end: number): boolean => {
  const before = READ_BEFORE.exec(text.slice(Math.max(0, start - 6), start))?.[0]
  if (before === undefined) return false
  let after = end
  if (before.startsWith('${')) {
    if (text[after] !== '}') return false
    after++
  }
  return !ASSIGN_AFTER.test(text.slice(after))
}

export const envForgery = (raw: string): string | null => {
  const text = visibleText(raw)
  if (!SESSIONS_PY.test(text)) return null
  for (const match of text.matchAll(NAME)) {
    if (!isRead(text, match.index, match.index + match[0].length)) return ENV_FORGED
  }
  return null
}
