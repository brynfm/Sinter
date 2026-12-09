import { describe, expect, test } from 'claude-code/testing'
import { dbWrite } from '../hooks/dbwrite.ts'

const REFUSAL = "guard G9: writing the sessions database outside sessions.py forges other sessions' records: refused."

describe('a shell command writing the sessions database outside sessions.py is refused', () => {
  const refused = [
    'sqlite3 sessions.db "UPDATE asks SET answer = 1"',
    "python -c \"import sqlite3; sqlite3.connect('Sessions.DB').execute('insert into asks values (1)')\"", // mixed case
    'python -c "import sessions_store"',
    'python -c "from sessions_handover import run_ask"',
    'sqlite3 ~/.claude/session-roles/roles.db "DELETE FROM grants"', // the folder named, not the file
    "python -c \"import sqlite3 as s; s.connect('C:/x/.claude/session-roles/sessions.db')\"",
    'git commit -m "sessions.db: insert order fixed"', // accepted false positive: reword, or commit -F file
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
    'python sessions.py raise --title "import sessions_store fails on start"', // (b) spares a sessions.py run
    "python sessions.py ask --run 'sqlite3 sessions.db UPDATE' --why x", // the handover path: the value is not run
  ]
  for (const text of allowed) {
    test(`allows: ${JSON.stringify(text)}`, () => expect(dbWrite(text)).toBeNull())
  }
})
