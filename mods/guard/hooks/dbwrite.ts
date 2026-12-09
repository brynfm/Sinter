// G9: a shell command writing the sessions database (<project>/.claude/session-roles/sessions.db) outside sessions.py
// forges other sessions' records (asks, answers, grants): refused. Shell text only; Write/Edit file text = own check.
// Same limit as envforge.ts: a tripwire on the honest path, blind to a name built at run time (a variable, joined
// parts, a script file); sessions.py's own proofs still apply. Without the mod (sandbox sessions) there is no guard.
// Raw text, same matching text as G6 (`visibleText`): continuations joined, a lone `sessions.py ask --run` value cut
// (the handover path stays open), quotes deleted. Case-insensitive throughout. Refused when:
// (a) the text names `session-roles` or DB_NAME and holds a write word (WRITE_WORDS; substrings: `sqlite3` counts);
// (b) the text imports a sessions module (`import sessions_`, `from sessions_`) and runs no sessions.py.
// Accepted false positives (as envforge R38): a commit message or grep naming the DB beside a write word (reword,
// `git commit -F file`); read-only sqlite inspection (use sessions.py verbs); dev probes `python -c "import sessions_"`.
// DB_NAME: skills/sessions/tests/test_guard_db_name.py pins it equal to sessions_store.DB_NAME.

import { visibleText } from './sessionsmode.ts'

export const DB_NAME = 'sessions.db'
export const DB_WRITE = "guard G9: writing the sessions database outside sessions.py forges other sessions' records: refused."

const DB_NAMES = ['session-roles', DB_NAME.toLowerCase()]
const WRITE_WORDS = ['sqlite', '.execute(', 'connect(', 'update', 'insert', 'delete']
const SESSIONS_IMPORT = /(?:import|from)\s+sessions_/i
const SESSIONS_PY = /sessions\.py/i

export const dbWrite = (raw: string): string | null => {
  const text = visibleText(raw).toLowerCase()
  if (DB_NAMES.some(name => text.includes(name)) && WRITE_WORDS.some(word => text.includes(word))) return DB_WRITE
  if (SESSIONS_IMPORT.test(text) && !SESSIONS_PY.test(text)) return DB_WRITE
  return null
}
