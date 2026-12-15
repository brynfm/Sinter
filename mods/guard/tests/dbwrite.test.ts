import { describe, expect, test } from 'claude-code/testing'
import { DB_WRITE_FILE, SOURCE_FOLDERS, dbWrite, dbWriteFile, inSinterSource, listPhrase } from '../hooks/dbwrite.ts'
import { growth, growthBound } from './growth.ts'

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
    'sqlite3 .claude/session-roles/sessions.db < forge.sql', // shell text keeps the sqlite word (the sqlite3 CLI)
    // (b) each way to run inline Python
    'python3 -I -c "import sessions_store"',
    'py -3 -c "from sessions_store import DB_NAME"',
    'python -X utf8 -c "from sessions_handover import run_ask"',
    ["python - <<'EOF'", 'import sessions_store', 'EOF'].join(NEWLINE),
    'echo import sessions_store | python',
    ['C:', 'Python313', 'python.exe -c "import sessions_store"'].join(BACKSLASH),
    // (b) combined short flags, a value with no space, the windowed interpreter
    'python -Ic "import sessions_store"',
    'python -Bc "import sessions_store"',
    'python -c"import sessions_store"',
    'pythonw -c "import sessions_store"',
    'py -3 -Ic "import sessions_store"',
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

  // T7-N2: the inline Python forms bound their gaps; one long line stays linear (was seconds at 200 KB, quadratic).
  // A growth ratio, not a time limit (j538): full size 200 KB, the scaled line four times its own size.
  const long = (unit: string) => (size: number) => 'import sessions_store ' + unit.repeat(Math.ceil((200_000 * size) / unit.length))
  for (const unit of ['python3.12.1.1 -q ', 'python ', '|  python3.1.1.1.1']) {
    test(`a long line of ${JSON.stringify(unit)} is judged in linear time`, async () => {
      expect(await growth(long(unit), dbWrite)).toBeLessThan(growthBound())
    })
  }
})

// Write/Edit file text meets clause (a) only; a Sinter checkout's own source folders are exempt.
const FILE_REFUSAL =
  "guard G9: writing the sessions database outside sessions.py forges other sessions' records: refused. " +
  "File text naming it beside a write is allowed only in a Sinter checkout's skills, tests, hooks, sinterlib, mods or docs folder."
const FORGE = ["import sqlite3", "db = sqlite3.connect('/tmp/x/.claude/session-roles/sessions.db')",
  "db.execute('INSERT INTO asks VALUES (1)')"].join(NEWLINE)

describe('file text writing the sessions database is refused outside Sinter source', () => {
  test('a forging file in a non-Sinter folder is refused', async () => {
    expect(await dbWriteFile('/tmp/x/forge.py', FORGE, async () => false)).toBe(FILE_REFUSAL)
  })
  test('an SQL statement alone beside the name, no sqlite word, is refused', async () => {
    expect(await dbWriteFile('/tmp/x/notes.sql', '-- sessions.db' + NEWLINE + 'INSERT INTO asks VALUES (1);', async () => false))
      .toBe(FILE_REFUSAL)
  })
  test('the same file in Sinter source is allowed', async () => {
    expect(await dbWriteFile('/tmp/sinter/skills/sessions/skill/x.py', FORGE, async () => true)).toBeNull()
  })
  test('a file holding only the import is allowed; the import clause stays on shell text', async () => {
    let asked = false
    const result = await dbWriteFile('/tmp/x/probe.py', 'import sessions_store' + NEWLINE, async () => (asked = true))
    expect(result).toBeNull()
    expect(asked).toBe(false) // no disk walk for text that names no write
  })
  test('the refusal names its folders from SOURCE_FOLDERS, never a copy', () => {
    expect(listPhrase(['skills', 'mods'])).toBe('skills or mods')
    expect(listPhrase(['a', 'b', 'c'])).toBe('a, b or c')
    expect(DB_WRITE_FILE).toContain(`checkout's ${listPhrase(SOURCE_FOLDERS)} folder.`)
  })
  test('the name beside a bare write word is allowed', async () => {
    expect(await dbWriteFile('/tmp/x/notes.md', 'sessions.db: insert order fixed', async () => false)).toBeNull()
  })
  test('prose naming the database beside the word sqlite is allowed: handoff, memory, review notes', async () => {
    expect(await dbWriteFile('/tmp/x/handoff.md', 'sessions.db is a sqlite file', async () => false)).toBeNull()
  })
  test('a one-line sqlite3 forge is refused: the call and SQL shapes, not the word', async () => {
    const forge = "sqlite3.connect('sessions.db').execute('INSERT INTO asks VALUES (1)')"
    expect(await dbWriteFile('/tmp/x/forge.py', forge, async () => false)).toBe(FILE_REFUSAL)
  })
})

describe('a Sinter source path: nearest folder up holding sinter.py, then skills|tests|hooks|sinterlib|mods|docs', () => {
  const disk = (...files: string[]) => async (path: string) => files.includes(path)
  const checkout = disk('C:/Tmp/Checkout/sinter.py', '/tmp/checkout/sinter.py', 'C:/Tmp/Checkout/skills/inner/sinter.py')
  const cases: [string, boolean][] = [
    ['C:/Tmp/Checkout/skills/sessions/skill/x.py', true],
    ['C:/Tmp/Checkout/tests/test_x.py', true],
    ['C:/Tmp/Checkout/hooks/x.py', true],
    ['C:/Tmp/Checkout/sinterlib/x.py', true],
    ['C:/Tmp/Checkout/Skills/x.py', true], // Windows: folder names fold case
    ['/tmp/checkout/skills/x.py', true],
    ['/tmp/checkout/Skills/x.py', false], // POSIX: case kept
    ['C:/Tmp/Checkout/docs/x.md', true], // a361: specs and evidence quote write commands
    ['C:/Tmp/Checkout/mods/guard/hooks/x.ts', true], // a361: the guard's own tests name the database
    ['C:/Tmp/Checkout/temp/mods/x.ts', false], // only the first folder below the root counts
    ['C:/Tmp/Checkout/temp/skills/x.py', false],
    ['C:/Tmp/Checkout/skills', false], // a file named skills at the root, no folder
    ['C:/Tmp/Checkout/sinter.py', false],
    ['C:/Tmp/Checkout/skills/inner/temp/x.py', false], // the nearest sinter.py is the root
    ['C:/Tmp/Checkout/skills/inner/tests/x.py', true],
    ['C:/Tmp/Other/skills/x.py', false], // no sinter.py above
  ]
  for (const [path, expected] of cases) {
    test(`${path}: ${expected}`, async () => expect(await inSinterSource(path, checkout)).toBe(expected))
  }
  test('a disk error is thrown to the caller, which fails open', async () => {
    const failing = async () => {
      throw new Error('disk unavailable')
    }
    let thrown = false
    await inSinterSource('C:/Tmp/Checkout/skills/x.py', failing).catch(() => (thrown = true))
    expect(thrown).toBe(true)
  })
})
