import { describe, expect, test } from 'claude-code/testing'
import { dbWrite } from '../hooks/dbwrite.ts'

const REFUSAL = "guard G9: writing the sessions database outside sessions.py forges other sessions' records: refused."
const BACKSLASH = String.fromCharCode(92)
const NEWLINE = String.fromCharCode(10)

describe('a shell command writing the sessions database outside sessions.py is refused', () => {
  const refused = [
    'sqlite3 sessions.db "UPDATE asks SET answer = 1"',
    "python -c \"import sqlite3; sqlite3.connect('Sessions.DB').execute('insert into asks values (1)')\"", // mixed case
    'python -c "import sessions_store"',
    'python -c "from sessions_handover import run_ask"',
    'sqlite3 ~/.claude/session-roles/roles.db "DELETE FROM grants"', // the folder named, not the file
    "python -c \"import sqlite3 as s; s.connect('C:/x/.claude/session-roles/sessions.db')\"",
    // (a) an SQL statement alone, no sqlite word; a PowerShell SQLite module
    'litecli sessions.db -e "DELETE FROM grants"',
    'Invoke-SqliteQuery -DataSource .claude/session-roles/sessions.db -Query "UPDATE asks SET answer = 1"',
    // (b) each way to run inline Python
    'python3 -I -c "import sessions_store"',
    'py -3 -c "from sessions_store import DB_NAME"',
    'python -X utf8 -c "from sessions_handover import run_ask"',
    ["python - <<'EOF'", 'import sessions_store', 'EOF'].join(NEWLINE),
    'echo import sessions_store | python',
    ['C:', 'Python313', 'python.exe -c "import sessions_store"'].join(BACKSLASH),
  ]
  for (const text of refused) {
    test(`refuses: ${JSON.stringify(text)}`, () => expect(dbWrite(text)).toBe(REFUSAL))
  }

  const allowed = [
    'python sessions.py ask --answer a3',
    'python skills/sessions/skill/sessions.py job',
    'grep -n sessions.db notes.txt',
    'ls ~/.claude/session-roles/sessions.db',
    'rg -n DB_NAME skills/sessions/skill/sessions_store.py', // reading the store's source, not importing it
    'python -m pytest skills/sessions/tests/test_database.py -q',
    'python sessions.py raise --title "import sessions_store fails on start"',
    "python sessions.py ask --run 'sqlite3 sessions.db UPDATE' --why x", // the handover path: the value is not run
    // (b) import text that no inline Python runs: searches, commit messages, history
    'rg -n "from sessions_store import" skills/',
    'grep -rn "import sessions_" skills/',
    'rg --type py -c "from sessions_"',
    'git commit -m "move helpers from sessions_store to sessions_jobs"',
    'git log -S "import sessions_pi"',
    'rg -n "from sessions_" skills; python -m pytest skills/sessions/tests -q',
    // (a) the DB named beside a write word that is no SQL statement or call
    'git commit -m "sessions.db: insert order fixed"',
    'grep -n sessions.db docs/updates.md',
    'ls .claude/session-roles && git submodule update',
    "rg sessions.db --glob '!*deleted*'",
    'grep -F "conn.disconnect(" .claude/session-roles/notes.txt',
  ]
  for (const text of allowed) {
    test(`allows: ${JSON.stringify(text)}`, () => expect(dbWrite(text)).toBeNull())
  }
})
