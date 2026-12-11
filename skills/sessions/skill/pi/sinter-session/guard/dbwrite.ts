// G9: a shell command writing the sessions database (<project>/.claude/session-roles/sessions.db) outside sessions.py
// forges other sessions' records (asks, answers, grants): refused. Shell text: dbWrite; a file tool's text: dbWriteFile
// (command.ts judgeFileText, for Claude Code's file tools and Pi's write and edit).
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
// File form (owner 2026-12-05, option b; docs/knowledge decision j260-g9-guard-on-file-edits): clause (a) only, on each
// text a file tool puts in the file (Write, Edit, MultiEdit's edits, NotebookEdit; Pi's write, edit), without the bare `sqlite` word (FILE_WRITES: prose naming the database
// beside it passes); exempt inside a Sinter checkout's own source (inSinterSource). Residual
// accepted: a script written into such a folder, or into a folder whose root someone gave a sinter.py, escapes.

import { visibleText } from './sessionsmode.ts'

export const DB_NAME = 'sessions.db'
export const DB_WRITE = "guard G9: writing the sessions database outside sessions.py forges other sessions' records: refused."
// First folder below a checkout's root (the nearest folder up holding sinter.py) whose files may hold store code.
export const SOURCE_FOLDERS = ['skills', 'tests', 'hooks', 'sinterlib', 'mods', 'docs']
// `a, b or c`: the refusal names the folders from SOURCE_FOLDERS, never a copy that could drift.
export const listPhrase = (names: string[]): string =>
  names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} or ${names[names.length - 1]}`
export const DB_WRITE_FILE =
  `${DB_WRITE} File text naming it beside a write is allowed only in a Sinter checkout's ${listPhrase(SOURCE_FOLDERS)} folder.`
const CHECKOUT_MARK = 'sinter.py'

const DB_NAMES = ['session-roles', DB_NAME.toLowerCase()]
// File text: calls and SQL shapes only; prose (handoff, memory, review notes) names the database beside "sqlite".
const FILE_WRITES = [
  /\.execute\(/,
  /(?<![a-z0-9_])connect\(/,
  /\bupdate\s+(?:or\s+[a-z]+\s+)?\S+\s+set\b/,
  /\binsert\s+(?:or\s+[a-z]+\s+)?into\b/,
  /\bdelete\s+from\b/,
]
// Shell text adds the bare word: the sqlite3 CLI, the module, PowerShell SQLite modules.
const WRITES = [/sqlite/, ...FILE_WRITES]
// `python -c` (options between allowed; `-c` alone, combined `-Ic`, or its value unspaced `-c"..."`), `python -` /
// `python <` (stdin, heredoc), a pipe into python or py; `pythonw` too; the `py` launcher only at a command's start
// (`rg --type py -c` is a search). Separators `;` `&` `|` newline end a command. Each gap stops at 200 characters:
// unbounded, one 200 KB line took seconds (quadratic backtracking).
const INLINE_PYTHON = [
  /python[0-9.]*w?(?:\.exe)?\b[^;&|\n]{0,200}?\s(?:-[a-z]*c|-(?=\s|$)|<)/,
  /(?:^|[;&|(\n])\s*py(?:\.exe)?(?=\s)[^;&|\n]{0,200}?\s(?:-[a-z]*c|-(?=\s|$)|<)/,
  /\|\s*(?:\S{0,200}?python[0-9.]*w?(?:\.exe)?|py)(?=\s|$)/,
]
const SESSIONS_IMPORT = /(?:import|from)\s+sessions_/
const SESSIONS_PY = /sessions\.py/

// Clause (a) on lower-cased visible text.
const namesWrite = (text: string, forms: RegExp[]) =>
  DB_NAMES.some(name => text.includes(name)) && forms.some(form => form.test(text))

export const dbWrite = (raw: string): string | null => {
  const text = visibleText(raw).toLowerCase()
  if (namesWrite(text, WRITES)) return DB_WRITE
  if (SESSIONS_IMPORT.test(text) && INLINE_PYTHON.some(form => form.test(text)) && !SESSIONS_PY.test(text)) return DB_WRITE
  return null
}

// `isSinterSource` runs only when the text matches (a disk walk per hit, none per ordinary edit); it may throw: the
// caller fails open.
export const dbWriteFile = async (
  path: string,
  text: string,
  isSinterSource: (path: string) => Promise<boolean>,
): Promise<string | null> => {
  if (!namesWrite(visibleText(text).toLowerCase(), FILE_WRITES)) return null
  return (await isSinterSource(path)) ? null : DB_WRITE_FILE
}

// `path`: absolute, `/` separated, `..` already resolved (shell.ts resolvePath). The nearest folder up holding
// sinter.py is the checkout root; the path's first folder below it must be a SOURCE_FOLDERS one. A drive path folds
// folder case (Windows file names ignore it); a `/` rooted one keeps it. A disk error throws.
export const inSinterSource = async (path: string, exists: (path: string) => Promise<boolean>): Promise<boolean> => {
  const fold = /^[A-Za-z]:/.test(path)
  for (let root = path.replace(/\/[^/]*$/, ''); root !== '' && root !== path; ) {
    if (await exists(`${root}/${CHECKOUT_MARK}`)) {
      const below = path.slice(root.length + 1).split('/')
      const first = fold ? (below[0] ?? '').toLowerCase() : (below[0] ?? '')
      return below.length > 1 && SOURCE_FOLDERS.includes(first)
    }
    const up = root.replace(/\/[^/]*$/, '')
    if (up === root) break
    root = up
  }
  return false
}
