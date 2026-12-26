// j296: G4's owner-approved switch through the engine: the owner's typed prompt (owner.ts), its one use per command,
// and the shared HEAD read from disk (command.ts sharedHead). Pure rules: g4switch.test.ts.
import type { On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

// Paths in the host's own absolute spelling (register.test.ts explains): `C:/Dev/...` beside Windows, `/dev/...` else.
const IS_POSIX_HOST = !/^file:\/\/\/[A-Za-z]:/.test(import.meta.url)
const BACKSLASH = String.fromCharCode(92)
const SEP = IS_POSIX_HOST ? '/' : BACKSLASH
const ACME = IS_POSIX_HOST ? '/dev/Acme' : 'C:/Dev/Acme'
const HOME = IS_POSIX_HOST ? '/users/Robin' : 'C:/Users/Robin'
const AGENT = `${ACME}/.worktrees/agent` // an agent's linked worktree of the shared tree
const DISK = new Map<string, 'file' | 'dir'>([
  [`${ACME}/.git`, 'dir'],
  [`${ACME}/.claude/rules/sessions.md`, 'file'],
  [`${AGENT}/.git`, 'file'],
  [`${AGENT}/.claude/rules/sessions.md`, 'file'],
])
const slashes = (path: string) => path.split(BACKSLASH).join('/')

type World = { cwd?: string; surfaces: unknown[]; head: string | null; diskFails?: boolean }
const world = (on: On, start: Partial<World> = {}) => {
  const w: World = { surfaces: ['terminal'], head: 'ref: refs/heads/main\n', ...start }
  const seen: string[] = []
  const writes: string[] = []
  mock.env(on, { USERPROFILE: HOME.split('/').join(SEP) })
  on('session.cwd', () => ({ value: w.cwd ?? ACME }))
  on('session.surfaces', () => ({ value: w.surfaces as never }))
  on('fs.exists', ($, e) => (w.diskFails ? { deny: 'disk unavailable' } : { value: DISK.has(slashes(e.path)) }))
  on('fs.stat', ($, e) => {
    if (e.resolve && !w.diskFails) return { value: { kind: 'dir', size: 0, mtimeMs: 0, isLink: false, realPath: e.path } }
    const kind = DISK.get(slashes(e.path))
    if (w.diskFails || kind === undefined) return { deny: 'ENOENT' }
    return { value: { kind, size: 0, mtimeMs: 0, isLink: false } }
  })
  on('fs.read', ($, e) => {
    const path = slashes(e.path)
    if (path === `${AGENT}/.git`) return { value: `gitdir: ${ACME}/.git/worktrees/agent\n` }
    if (path === `${ACME}/.git/HEAD` && w.head !== null) return { value: w.head }
    return { deny: 'ENOENT' }
  })
  on('fs.write', ($, e) => {
    writes.push(e.text)
    return { value: undefined }
  })
  on('prompt.submit', ($, e) => ({ text: e.text }))
  on('turn.complete', () => ({ text: '' }))
  for (const tool of ['Bash', 'PowerShell', 'Monitor'] as const) {
    on('tool.call', { tool }, ($, e) => {
      seen.push((e as { command?: string }).command ?? '(no command)')
      return { deny: 'reached the tool' }
    })
  }
  return { w, seen, writes }
}

type Engine = {
  prompt: { submit: (e: unknown) => Promise<unknown> }
  turn: { complete: (e: unknown) => Promise<unknown> }
  tool: { call: (e: unknown) => Promise<{ deny?: string }> }
}
const typed = ($: unknown, text: string, more: object = {}) =>
  ($ as Engine).prompt.submit({ text, wait: false, origin: { kind: 'composer' }, ...more })
const bash = ($: unknown, command: string, agentId?: string) =>
  ($ as Engine).tool.call({ tool: 'Bash', command, ...(agentId === undefined ? {} : { agentId }) })
const turnDone = ($: unknown, agentId?: string) =>
  ($ as Engine).turn.complete({ answer: '', durationMs: 1, isAborted: false, turnId: 't1', reason: 'answer', agentId })

test('the owner typed the exact command at the PC: it runs once; again, it is refused', async ($, on) => {
  const { seen } = world(on)
  expect((await bash($, 'git checkout main')).deny).toContain('guard G4')
  await typed($, 'git checkout main')
  await bash($, 'git checkout main')
  expect((await bash($, 'git checkout main')).deny).toContain('guard G4')
  expect(seen).toEqual(['git checkout main'])
})

test('a worktree removal the owner typed runs once', async ($, on) => {
  const { seen } = world(on)
  await typed($, 'git worktree remove x')
  await bash($, 'git worktree remove x')
  expect((await bash($, 'git worktree remove x')).deny).toContain('guard G4')
  expect(seen).toEqual(['git worktree remove x'])
})

test('a two-command line: each runs once', async ($, on) => {
  const { seen } = world(on)
  await typed($, 'git checkout main && git reset --hard origin/main')
  await bash($, 'git reset --hard origin/main')
  await bash($, 'git checkout main')
  expect((await bash($, 'git checkout main')).deny).toContain('guard G4')
  expect(seen).toEqual(['git reset --hard origin/main', 'git checkout main'])
})

test('judged several times in one call (Monitor: two shells, Bash readings): used once', async ($, on) => {
  const { seen } = world(on)
  await typed($, 'git checkout main')
  await ($ as Engine).tool.call({ tool: 'Monitor', description: 'switch', timeout_ms: 1000, command: 'git checkout main' })
  expect((await bash($, 'git checkout main')).deny).toContain('guard G4')
  expect(seen).toEqual(['git checkout main'])
})

test('not typed by the owner at this PC: refused', async ($, on) => {
  const { w, seen } = world(on)
  const prompts: [object, unknown[]][] = [
    [{ origin: { kind: 'sdk' } }, ['terminal']],
    [{ origin: { kind: 'plugin', name: 'x' } }, ['terminal']],
    [{ origin: { kind: 'bridge' } }, ['terminal']],
    [{ isMeta: true }, ['terminal']],
    [{ command: { name: 'review', args: '' } }, ['terminal']],
    [{}, ['terminal', 'mobile']],
    [{}, ['web']],
    [{}, []],
  ]
  for (const [more, surfaces] of prompts) {
    w.surfaces = surfaces
    await typed($, 'git checkout main', more)
    const got = await bash($, 'git checkout main')
    if (!got.deny?.includes('guard G4')) throw new Error(`lifted by ${JSON.stringify(more)} on ${surfaces.join(',')}`)
  }
  expect(seen).toEqual([])
})

test("the main loop's turn end clears it; an agent's turn end does not; an agent's call never uses it", async ($, on) => {
  const { seen } = world(on)
  await typed($, 'git checkout main')
  await turnDone($)
  expect((await bash($, 'git checkout main')).deny).toContain('guard G4')
  await typed($, 'git checkout main')
  await turnDone($, 'a1')
  expect((await bash($, 'git checkout main', 'a1')).deny).toContain('guard G4')
  await bash($, 'git checkout main')
  expect(seen).toEqual(['git checkout main'])
})

test("the prompt's text never reaches the error log", async ($, on) => {
  const { writes } = world(on, { diskFails: true })
  await typed($, 'marker-7f3a1c\ngit checkout main')
  await bash($, 'git checkout main')
  expect(writes.length).toBeGreaterThan(0)
  expect(writes.some(text => text.includes('marker-7f3a1c'))).toBe(false)
})

test("refs are shared: from an agent's worktree an update-ref of the shared branch with no old value is refused", async ($, on) => {
  const { seen } = world(on, { cwd: AGENT })
  expect((await bash($, 'git update-ref refs/heads/main abc')).deny).toContain('guard G4')
  await bash($, 'git update-ref refs/heads/main abc def')
  await bash($, 'git update-ref refs/heads/j302 abc')
  await bash($, 'git read-tree main') // the index stays the worktree's own
  expect(seen).toEqual(['git update-ref refs/heads/main abc def', 'git update-ref refs/heads/j302 abc', 'git read-tree main'])
})

test('the shared HEAD unreadable: an update-ref of any branch with no old value is refused', async ($, on) => {
  const { seen } = world(on, { head: null })
  expect((await bash($, 'git update-ref refs/heads/other abc')).deny).toContain('guard G4')
  await bash($, 'git update-ref refs/tags/v1 abc')
  expect(seen).toEqual(['git update-ref refs/tags/v1 abc'])
})
