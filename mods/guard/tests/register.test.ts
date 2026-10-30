import type { On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

// A disk with two repositories: Acme, set up for /sessions, and ClaudeSessions, not. Acme has
// a linked worktree, an agent's own copy: its `.git` is a file, and the tracked agreement is checked out there too.
const DISK = new Map<string, 'file' | 'dir'>([
  ['C:/Dev/Acme/.git', 'dir'],
  ['C:/Dev/Acme/.claude/rules/sessions.md', 'file'],
  ['C:/Dev/Acme/Plugins', 'dir'],
  ['C:/Dev/Acme/docs', 'dir'],
  ['C:/Dev/Acme/.worktrees/agent/.git', 'file'],
  ['C:/Dev/Acme/.worktrees/agent/.claude/rules/sessions.md', 'file'],
  ['C:/Dev/ClaudeSessions/.git', 'dir'],
  ['/home/robin/proj/.git', 'dir'],
  ['/home/robin/proj/.claude/rules/sessions.md', 'file'],
])

type World = { cwd?: string; diskFails?: boolean; linux?: boolean }

// The engine hands these hooks Windows paths (backslashes); the fake disk compares forward-slash ones.
const slashes = (path: string) => path.replace(/\\/g, '/')

// The test's hooks sit beneath the guard: the engine's nouns it reads, and the tool itself. Reaching the tool
// means the guard let the call through; `seen` lists those calls, `writes` what the guard wrote to disk.
const world = (on: On, { linux = false, cwd = linux ? '/home/robin/proj' : 'C:/Dev/Acme', diskFails = false }: World = {}) => {
  const seen: string[] = []
  const writes: { path: string; text: string }[] = []
  mock.env(on, linux ? { HOME: '/home/robin' } : { USERPROFILE: 'C:\\Users\\Robin' })
  // The kit, run on Windows, puts this machine's drive before a `/` rooted path (`C:\home\...`); a Linux engine
  // does not, so the Linux world takes the drive off again.
  const onDisk = (path: string) => (linux ? slashes(path).replace(/^[A-Za-z]:/, '') : slashes(path))
  on('session.cwd', () => ({ value: cwd }))
  on('fs.exists', ($, e) => {
    if (diskFails) return { deny: 'disk unavailable' }
    return { value: DISK.has(onDisk(e.path)) }
  })
  on('fs.stat', ($, e) => {
    const kind = DISK.get(onDisk(e.path))
    if (diskFails || kind === undefined) return { deny: 'ENOENT' }
    return { value: { kind, size: 0, mtimeMs: 0, isLink: false } }
  })
  on('fs.write', ($, e) => {
    writes.push({ path: slashes(e.path), text: e.text })
    return { value: undefined }
  })
  for (const tool of ['Bash', 'PowerShell'] as const) {
    on('tool.call', { tool }, ($, e) => {
      seen.push((e as { command: string }).command)
      return { deny: 'reached the tool' }
    })
  }
  return { seen, writes }
}

test('refuses python with no program in a Bash call, naming the rule', async ($, on) => {
  const { seen } = world(on)
  const result = await $.tool.call({ tool: 'Bash', command: 'python' })
  expect(seen).toEqual([])
  expect(result.deny).toContain('guard G1')
})

test('refuses python with no program in a PowerShell call', async ($, on) => {
  const { seen } = world(on)
  const result = await $.tool.call({ tool: 'PowerShell', command: 'python - @"\nprint(1)\n"@' })
  expect(seen).toEqual([])
  expect(result.deny).toContain('guard G1')
})

test('lets an ordinary command through', async ($, on) => {
  const { seen } = world(on)
  await $.tool.call({ tool: 'Bash', command: 'python -c "print(1)"' })
  expect(seen).toEqual(['python -c "print(1)"'])
})

test('applies the git rules in a repository set up for /sessions, from a folder inside it', async ($, on) => {
  const { seen } = world(on, { cwd: 'c:\\Dev\\Acme\\Saved\\x' })
  const result = await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  expect(seen).toEqual([])
  expect(result.deny).toContain('guard G2')
})

test('leaves the git rules off in a repository not set up for /sessions', async ($, on) => {
  const { seen } = world(on)
  await $.tool.call({ tool: 'Bash', command: 'git -C /c/Dev/ClaudeSessions add -A' })
  await $.tool.call({ tool: 'PowerShell', command: 'Set-Location C:\\Dev\\ClaudeSessions; git commit -am x' })
  expect(seen).toEqual(['git -C /c/Dev/ClaudeSessions add -A', 'Set-Location C:\\Dev\\ClaudeSessions; git commit -am x'])
})

test('leaves the git rules off outside any repository', async ($, on) => {
  const { seen } = world(on, { cwd: 'C:/Temp' })
  await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  expect(seen).toEqual(['git add -A'])
})

test('fails open when the disk cannot be read, and logs it; the python rule still holds', async ($, on) => {
  const { seen, writes } = world(on, { diskFails: true })
  await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  expect(seen).toEqual(['git add -A'])
  expect(writes.map(w => w.path)).toEqual(['C:/Users/Robin/.claude/mods/guard-errors.log'])
  expect(writes[0].text).toContain('disk unavailable')
  const result = await $.tool.call({ tool: 'Bash', command: 'python' })
  expect(result.deny).toContain('guard G1')
})

test('reads the disk for paths: a folder as a commit pathspec is refused, a reset naming a folder unstages it', async ($, on) => {
  const { seen } = world(on)
  const folder = await $.tool.call({ tool: 'Bash', command: 'git commit -m x -- Plugins' })
  await $.tool.call({ tool: 'Bash', command: 'git reset docs' })
  await $.tool.call({ tool: 'PowerShell', command: 'git commit -m x -- Plugins/new.cpp' })
  expect(folder.deny).toContain('guard G3')
  expect(seen).toEqual(['git reset docs', 'git commit -m x -- Plugins/new.cpp'])
})

test('a reset that passes once the disk is read does not hide a later folder commit in the same call', async ($, on) => {
  const { seen } = world(on)
  const result = await $.tool.call({ tool: 'Bash', command: 'git reset docs && git commit -m x -- Plugins' })
  expect(seen).toEqual([])
  expect(result.deny).toContain('guard G3')
})

test("in a linked worktree, an agent's own copy (its .git a file), the git rules are off", async ($, on) => {
  const { seen } = world(on, { cwd: 'C:/Dev/Acme/.worktrees/agent' })
  await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  expect(seen).toEqual(['git add -A'])
})

test('on Linux, the engine reporting a / rooted folder: the git rules apply in a /sessions project', async ($, on) => {
  const { seen } = world(on, { linux: true })
  const result = await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  await $.tool.call({ tool: 'Bash', command: 'cd /tmp && git add -A' })
  expect(result.deny).toContain('guard G2')
  expect(seen).toEqual(['cd /tmp && git add -A'])
})
