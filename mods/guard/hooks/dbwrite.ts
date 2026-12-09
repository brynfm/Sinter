// G9: a shell command writing the sessions database (<project>/.claude/session-roles/sessions.db) outside sessions.py
// forges other sessions' records (asks, answers, grants): refused. Shell text only; Write/Edit file text = own check.
// Same limit as envforge.ts: a tripwire on the honest path, blind to a name built at run time (a variable, joined
// parts, a script file); sessions.py's own proofs still apply. Without the mod (sandbox sessions) there is no guard.
// Raw text, same matching text as G6 (`visibleText`): continuations joined, a lone `sessions.py ask --run` value cut
// (the handover path stays open), quotes deleted; then lower-cased. Refused when:
// (a) the text names `session-roles` or DB_NAME and holds a WRITES form: `sqlite` (any substring: CLI, module,
//     PowerShell modules), `.execute(`, a `connect(` call (not `disconnect(`), or an SQL write statement
//     (`update x set`, `insert into`, `delete from`), never the bare words (`updates.md`, `git submodule update`);
// (b) the text runs inline Python (INLINE_PYTHON) and imports a sessions module (`import sessions_`,
//     `from sessions_`) and names no sessions.py (a mention exempts: honest path only). A search, commit message or
//     `git log -S` holding the import text runs no Python: passes.
// Accepted false positives (as envforge R38): read-only sqlite inspection (use sessions.py verbs); a commit message or
// grep naming the DB beside an SQL statement or `sqlite` (reword, `git commit -F file`); inline Python dev probes
// importing sessions_ (CLAUDE.md: never import test helpers outside pytest); import text beside any inline Python.
// DB_NAME: skills/sessions/tests/test_guard_db_name.py pins it equal to sessions_store.DB_NAME.

import { visibleText } from './sessionsmode.ts'

export const DB_NAME = 'sessions.db'
export const DB_WRITE = "guard G9: writing the sessions database outside sessions.py forges other sessions' records: refused."

const DB_NAMES = ['session-roles', DB_NAME.toLowerCase()]
const WRITES = [
  /sqlite/,
  /\.execute\(/,
  /(?<![a-z0-9_])connect\(/,
  /\bupdate\s+(?:or\s+[a-z]+\s+)?\S+\s+set\b/,
  /\binsert\s+(?:or\s+[a-z]+\s+)?into\b/,
  /\bdelete\s+from\b/,
]
// `python -c` (options between allowed), `python -` / `python <` (stdin, heredoc), a pipe into python or py; the `py`
// launcher only at a command's start (`rg --type py -c` is a search). Separators `;` `&` `|` newline end a command.
const INLINE_PYTHON = [
  /python[0-9.]*(?:\.exe)?\b[^;&|\n]*?\s(?:-c\b|-(?=\s|$)|<)/,
  /(?:^|[;&|(\n])\s*py(?:\.exe)?\s[^;&|\n]*?(?:-c\b|-(?=\s|$)|<)/,
  /\|\s*(?:\S*?python[0-9.]*(?:\.exe)?|py)(?=\s|$)/,
]
const SESSIONS_IMPORT = /(?:import|from)\s+sessions_/
const SESSIONS_PY = /sessions\.py/

export const dbWrite = (raw: string): string | null => {
  const text = visibleText(raw).toLowerCase()
  if (DB_NAMES.some(name => text.includes(name)) && WRITES.some(form => form.test(text))) return DB_WRITE
  if (SESSIONS_IMPORT.test(text) && INLINE_PYTHON.some(form => form.test(text)) && !SESSIONS_PY.test(text)) return DB_WRITE
  return null
}
