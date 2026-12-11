// j58 T8, j363 D3: a command that changes an identity variable beside sessions.py poses as another session (the
// cross-harness inbox trusts them to name the caller): refused, naming the variable. IDENTITY_NAMES is the one list:
// Claude Code's session pair, Pi's identity (sessions_pi_caller.py reads them; a Python test holds them to this list)
// and the Pi extension's mark. A Claude session setting a Pi name would pose as a Pi row, so all apply everywhere.
// Wider than G6's ENV_TRICKS (sessionsmode.ts): any use of a name other than a plain read counts (`os.environ.pop`,
// `+=`, `${NAME=x}`), so G6 runs first and keeps its own text where it matches; this catches the rest.
// Wildcard forms count for every listed name they cover: a PowerShell `env:` path with `*`, `?` or `[...]`
// (`Remove-Item Env:PI_*`), bash's `${!PREFIX@}` / `${!PREFIX*}`, `compgen -v PREFIX`.
// A PowerShell read (`$env:NAME`, `${env:NAME}`) passes this check alone, but G6 refuses any `env:CLAUDE_...` beside
// sessions.py first: in the guard such a read is refused too (G6's text). Tests here cover this check alone.
// Same limit as G6: a tripwire on the honest path, blind to a name built at run time (a variable, `python -c`
// joining parts, a script file, `compgen -v` with no prefix); sessions.py's own refusals still apply.
// Raw text, not `judge`: the shell parser drops assignments. Same matching text as G6 (`visibleText`): continuations
// joined, a lone `sessions.py ask --run` value cut (the handover path stays open), quotes deleted.
// Read = `$NAME`, `${NAME}`, `$env:NAME`, `${env:NAME}` not followed by `=` or `+=` (`==` is a comparison).
// Accepted false positive (R38): any text holding sessions.py and a bare name (a grep, a commit message) is refused:
// reword or split the command.
// Without the mod (sandbox sessions load no mods) there is no guard; sessions.py's own refusals (outside verbs refused
// when CLAUDE_CODE_SESSION_ID is set) still apply.

import { visibleText } from './sessionsmode.ts'

export const IDENTITY_NAMES = [
  'CLAUDE_CODE_SESSION_ID', 'CLAUDE_PID', 'PI_SESSION_ID', 'PI_SESSION_FILE', 'PI_CODING_AGENT', 'SINTER_PI_MARK',
] as const

export const envForged = (names: readonly string[]): string =>
  `Changing ${names.join(', ')} beside sessions.py poses as another session: refused.`

const SESSIONS_PY = /sessions\.py/i
const NAME = new RegExp(String.raw`(?<!\w)(?:${IDENTITY_NAMES.join('|')})(?!\w)`, 'gi')
const READ_BEFORE = /(?:\$|\$\{|\$env:|\$\{env:)$/i
const ASSIGN_AFTER = /^\s*\+?=(?!=)/
// Wildcard forms (header): each gives a pattern over names, tested against every listed name.
const ENV_WILDCARD = /(?<!\w)env:\/?([\w*?[\]]*[*?[][\w*?[\]]*)/gi
const INDIRECT = /\$\{!(\w*)[@*]\}/g
const COMPGEN = /\bcompgen\s+(?:-\S+\s+)*(?:(?:variable|export)\s+)?([A-Za-z_]\w*)/gi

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

// A PowerShell wildcard as a whole-name test: `*` any run, `?` one character, `[...]` a class (an open `[` literal).
const globTest = (glob: string): RegExp => {
  const parts = glob.match(/\[[^\]]*\]|[\s\S]/g) ?? []
  const body = parts
    .map(part => (part === '*' ? '.*' : part === '?' ? '.' : part.length > 1 ? part : part.replace(/[[\]]/g, '\\$&')))
    .join('')
  return new RegExp(`^${body}$`, 'i')
}

export const envForgery = (raw: string): string | null => {
  const text = visibleText(raw)
  if (!SESSIONS_PY.test(text)) return null
  const hit = new Set<string>()
  const listed = (found: string) => IDENTITY_NAMES.find(name => name === found.toUpperCase())
  for (const match of text.matchAll(NAME)) {
    if (!isRead(text, match.index, match.index + match[0].length)) hit.add(listed(match[0]) ?? match[0])
  }
  for (const [, glob] of text.matchAll(ENV_WILDCARD)) {
    const test = globTest(glob)
    for (const name of IDENTITY_NAMES) if (test.test(name)) hit.add(name)
  }
  for (const [, prefix] of [...text.matchAll(INDIRECT), ...text.matchAll(COMPGEN)]) {
    for (const name of IDENTITY_NAMES) if (name.startsWith(prefix.toUpperCase())) hit.add(name)
  }
  return hit.size === 0 ? null : envForged(IDENTITY_NAMES.filter(name => hit.has(name)))
}
