import { describe, expect, test } from 'claude-code/testing'
import { judgeCommand, judgeFileText, judgeWalk, type GuardFs } from '../hooks/command.ts'

// command.ts alone, as the Pi extension calls it: a fake disk, raw folders as the host hands them. Its folders differ
// from register.test.ts's: the project lookup's cache (60 s) is the module's own.
const BACKSLASH = String.fromCharCode(92)
const windows = (path: string) => path.split('/').join(BACKSLASH)
const PROJECT = 'C:/Work/Acme' // set up for /sessions
const BROKEN = 'C:/Work/Broken' // every lookup throws
const DISK = new Map<string, 'file' | 'dir'>([
  [`${PROJECT}/.git`, 'dir'],
  [`${PROJECT}/.claude/rules/sessions.md`, 'file'],
  [`${PROJECT}/src`, 'dir'],
])

const LOST = new Error('disk unavailable')
const fakeFs = (): GuardFs => ({
  exists: async path => {
    if (path.startsWith(BROKEN)) throw LOST
    return DISK.has(path)
  },
  stat: async path => {
    const kind = DISK.get(path)
    if (kind === undefined) throw new Error(`ENOENT ${path}`)
    return kind
  },
  read: async path => {
    throw new Error(`ENOENT ${path}`)
  },
})

const judged = (command: string, cwd: string | null, onError: (error: unknown) => void = () => {}) =>
  judgeCommand(fakeFs(), cwd, windows('C:/Users/Robin'), command, 'bash', onError)

describe('judgeCommand', () => {
  test('a raw Windows cwd (backslashes, lower-case drive) still turns the git rules G2-G4 on', async () => {
    const raw = 'c' + windows(`${PROJECT.slice(1)}/src`)
    expect(await judged('git add -A', raw)).toContain('guard G2')
    expect(await judged('git commit -m x', raw)).toContain('guard G3')
    expect(await judged('git checkout .', raw)).toContain('guard G4')
    expect(await judged('git status', raw)).toBeNull()
  })

  test('a lookup that throws goes to onError and fails open; the python rule still holds', async () => {
    const errors: unknown[] = []
    expect(await judged('git add -A', windows(BROKEN), error => errors.push(error))).toBeNull()
    expect(errors).toContain(LOST)
    expect(await judged('python', windows(BROKEN), error => errors.push(error))).toContain('guard G1')
  })

  test('an onError that throws leaves the verdict alone', async () => {
    const throwing = () => {
      throw new Error('log broken')
    }
    expect(await judged('git add -A', windows(BROKEN), throwing)).toBeNull()
  })

  test('no cwd: the git rules are off, the python rule holds', async () => {
    expect(await judged('git add -A', null)).toBeNull()
    expect(await judged('python', null)).toContain('guard G1')
  })
})

describe('judgeWalk', () => {
  test('a search over the raw home folder is refused (G5); one inside the project runs', () => {
    expect(judgeWalk(windows(PROJECT), windows('C:/Users/Robin'), 'Grep', windows('C:/Users/Robin'))).toContain('guard G5')
    expect(judgeWalk(windows(PROJECT), windows('C:/Users/Robin'), 'Glob', undefined, 'C:/**/*.ts')).toContain('guard G5')
    expect(judgeWalk(windows(PROJECT), windows('C:/Users/Robin'), 'Grep', 'src')).toBeNull()
  })
})

// G9's file form as both hosts call it (register.ts fileVerdict, Pi's write and edit): a Sinter checkout (sinter.py at
// its root) on a fake disk, raw folders as the host hands them.
const CHECKOUT = 'C:/Work/Sinter'
const FORGE = ['import sqlite3', "sqlite3.connect('.claude/session-roles/sessions.db').execute('DELETE FROM grants')"].join(String.fromCharCode(10))
const checkout = async (path: string) => path === `${CHECKOUT}/sinter.py`
const fileText = (cwd: string | null, path: string, texts: string[], exists = checkout) =>
  judgeFileText(exists, cwd, undefined, path, texts)

describe('judgeFileText', () => {
  test('a text writing the sessions database is refused outside Sinter source, allowed in its source folders', async () => {
    expect(await fileText(windows(PROJECT), `${PROJECT}/forge.py`, [FORGE])).toContain('guard G9')
    expect(await fileText(windows(PROJECT), `${CHECKOUT}/temp/x.py`, [FORGE])).toContain('guard G9')
    expect(await fileText(windows(PROJECT), `${CHECKOUT}/skills/x.py`, [FORGE])).toBeNull()
    expect(await fileText(windows(PROJECT), windows(`${CHECKOUT}/tests/x.py`), [FORGE])).toBeNull()
  })

  test('a relative path is read from the raw cwd; a .. out of the source folder is not exempt; no cwd: not source', async () => {
    const raw = 'c' + windows(CHECKOUT.slice(1))
    expect(await fileText(raw, 'skills/x.py', [FORGE])).toBeNull()
    expect(await fileText(raw, 'skills/../temp/x.py', [FORGE])).toContain('guard G9')
    expect(await fileText(null, 'skills/x.py', [FORGE])).toContain('guard G9')
  })

  test('each text is judged: one forging text among plain ones refuses; none, or plain ones, pass', async () => {
    expect(await fileText(windows(PROJECT), `${PROJECT}/x.py`, ['plain', FORGE])).toContain('guard G9')
    expect(await fileText(windows(PROJECT), `${PROJECT}/x.py`, ['plain', 'sessions.db is a sqlite file'])).toBeNull()
    expect(await fileText(windows(PROJECT), `${PROJECT}/x.py`, [])).toBeNull()
  })

  test('the disk is asked only on a hit; a disk error throws, for the caller to fail open', async () => {
    let asked = false
    const watched = async () => (asked = true)
    expect(await fileText(windows(PROJECT), `${CHECKOUT}/skills/x.py`, ['plain'], watched)).toBeNull()
    expect(asked).toBe(false)
    let thrown: unknown
    const failing = async (): Promise<boolean> => {
      throw LOST
    }
    await fileText(windows(PROJECT), `${CHECKOUT}/skills/x.py`, [FORGE], failing).catch(error => (thrown = error))
    expect(thrown).toBe(LOST)
  })
})
