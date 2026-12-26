import type { On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

// A disk with two repositories: Acme, set up for /sessions, and ClaudeSessions, not. Acme has
// a linked worktree, an agent's own copy: its `.git` is a file, and the tracked agreement is checked out there too.
//
// A Windows-style path is relative on a POSIX engine (the fs hooks would see it under the mod's folder), so the Windows world
// takes the host's own absolute spelling: `C:/Dev/...` beside Windows, `/dev/...` elsewhere. The backslash and drive-letter
// spellings the guard must read (`c:\Dev\Acme`, `/c/Dev/x`) are kept on Windows hosts only.
const IS_POSIX_HOST = !/^file:\/\/\/[A-Za-z]:/.test(import.meta.url)
const BACKSLASH = String.fromCharCode(92)
const SEP = IS_POSIX_HOST ? '/' : BACKSLASH // the engine's own separator
const ACME = IS_POSIX_HOST ? '/dev/Acme' : 'C:/Dev/Acme'
const OTHER = IS_POSIX_HOST ? '/dev/ClaudeSessions' : 'C:/Dev/ClaudeSessions' // a repository not set up for /sessions
// A workspace: a parent repository holding the agreement, with inner repositories that hold none (j228). LONE: an
// inner repository with no agreement anywhere above.
const WORKSPACE = IS_POSIX_HOST ? '/dev/Workspace' : 'C:/Dev/Workspace'
const LONE = IS_POSIX_HOST ? '/dev/Loose' : 'C:/Dev/Loose'
const ROBIN_HOME = IS_POSIX_HOST ? '/users/Robin' : 'C:/Users/Robin'
// j234 review W18: a superproject under a folder named `worktrees`, its submodule's gitdir absolute.
const UNDER = IS_POSIX_HOST ? '/worktrees/Super' : 'C:/worktrees/Super'
// The system temp folder, and a throwaway repository in it that holds the agreement too (a copied project).
const TEMP = IS_POSIX_HOST ? '/scratch/robin' : `${ROBIN_HOME}/AppData/Local/Temp`
const SCRATCH = `${TEMP}/scratchpad/repo`
const DISK = new Map<string, 'file' | 'dir'>([
  [`${ROBIN_HOME}/.claude/skills/sessions/sessions.py`, 'file'],
  [`${ACME}/.git`, 'dir'],
  [`${ACME}/.claude/rules/sessions.md`, 'file'],
  [`${ACME}/Plugins`, 'dir'],
  [`${ACME}/docs`, 'dir'],
  [`${ACME}/.worktrees/agent/.git`, 'file'],
  [`${ACME}/.worktrees/agent/.claude/rules/sessions.md`, 'file'],
  [`${OTHER}/.git`, 'dir'],
  [`${WORKSPACE}/.git`, 'dir'],
  [`${WORKSPACE}/.claude/rules/sessions.md`, 'file'],
  [`${WORKSPACE}/Inner/.git`, 'dir'],
  [`${WORKSPACE}/Inner/src`, 'dir'],
  [`${WORKSPACE}/Inner/.claude/worktrees/agent/.git`, 'file'],
  [`${LONE}/Inner/.git`, 'dir'],
  // j234: inner repositories whose `.git` is a file; GIT_FILES holds each one's text.
  [`${WORKSPACE}/Sub/.git`, 'file'],
  [`${WORKSPACE}/Sub/src`, 'dir'],
  [`${WORKSPACE}/SubWin/.git`, 'file'],
  [`${WORKSPACE}/Tree/.git`, 'file'],
  [`${WORKSPACE}/SubTree/.git`, 'file'],
  [`${WORKSPACE}/Junk/.git`, 'file'],
  [`${WORKSPACE}/Unread/.git`, 'file'],
  [`${LONE}/Sub/.git`, 'file'],
  [`${LONE}/Sub/.claude/rules/sessions.md`, 'file'],
  [`${LONE}/Bare/.git`, 'file'],
  [`${UNDER}/.git`, 'dir'],
  [`${UNDER}/.claude/rules/sessions.md`, 'file'],
  [`${UNDER}/Lib/.git`, 'file'],
  ['/home/robin/proj/.git', 'dir'],
  ['/home/robin/proj/.claude/rules/sessions.md', 'file'],
  [`${SCRATCH}/.git`, 'dir'],
  [`${SCRATCH}/.claude/rules/sessions.md`, 'file'],
])

// What each `.git` file says (j234). A submodule's names its folder under the parent's `.git/modules/`, a linked
// worktree's one under `.git/worktrees/` (a submodule's own worktree: both). `${WORKSPACE}/Unread/.git` has none: unreadable.
const GIT_FILES: Record<string, string> = {
  [`${ACME}/.worktrees/agent/.git`]: `gitdir: ${ACME}/.git/worktrees/agent\n`,
  [`${WORKSPACE}/Inner/.claude/worktrees/agent/.git`]: `gitdir: ${WORKSPACE}/Inner/.git/worktrees/agent\n`,
  [`${WORKSPACE}/Sub/.git`]: 'gitdir: ../.git/modules/sub\n',
  [`${WORKSPACE}/SubWin/.git`]: ['gitdir: ..', '.git', 'modules', 'SubWin\r\n'].join(BACKSLASH),
  [`${WORKSPACE}/Tree/.git`]: 'gitdir: C:/w/.git/worktrees/agent-1\n',
  [`${WORKSPACE}/SubTree/.git`]: `gitdir: ${WORKSPACE}/.git/modules/sub/worktrees/a\n`,
  [`${WORKSPACE}/Junk/.git`]: 'not a gitdir line\ngitdir: ../.git/modules/junk\n',
  [`${LONE}/Sub/.git`]: 'gitdir: ../.git/modules/Sub\n',
  [`${LONE}/Bare/.git`]: 'gitdir: ../.git/modules/Bare\n',
  [`${UNDER}/Lib/.git`]: `gitdir: ${UNDER}/.git/modules/Lib\n`,
}

// texts: files fs.read finds, by path, beside GIT_FILES. failsAbove: fs.exists fails for paths outside that folder only. env: variables beside the home one.
type World = {
  cwd?: string
  diskFails?: boolean
  env?: Record<string, string>
  failsAbove?: string
  linux?: boolean
  texts?: Record<string, string>
}

// The engine hands these hooks Windows paths (backslashes); the fake disk compares forward-slash ones.
const slashes = (path: string) => path.split(BACKSLASH).join('/')

// The test's hooks sit beneath the guard: the engine's nouns it reads, and the tool itself. Reaching the tool
// means the guard let the call through; `seen` lists those calls, `writes` what the guard wrote to disk.
const world = (on: On, { linux = false, cwd = linux ? '/home/robin/proj' : ACME, diskFails = false, env, failsAbove, texts }: World = {}) => {
  const seen: string[] = []
  const writes: { path: string; text: string }[] = []
  mock.env(on, { ...(linux ? { HOME: '/home/robin' } : { USERPROFILE: ROBIN_HOME.split('/').join(SEP) }), ...env })
  // The kit, run on Windows, puts this machine's drive before a `/` rooted path (`C:\home\...`); a Linux engine
  // does not, so the Linux world takes the drive off again.
  const onDisk = (path: string) => (linux ? slashes(path).replace(/^[A-Za-z]:/, '') : slashes(path))
  on('session.cwd', () => ({ value: cwd }))
  on('fs.exists', ($, e) => {
    if (diskFails) return { deny: 'disk unavailable' }
    if (failsAbove !== undefined && !onDisk(e.path).startsWith(`${failsAbove}/`)) return { deny: 'disk unavailable above' }
    const path = onDisk(e.path)
    return { value: path === '/tmp' || DISK.has(path) || [...DISK.keys()].some(known => known.startsWith(`${path}/`)) }
  })
  on('fs.stat', ($, e) => {
    // Where a path lands (the scratch check asks of temp, home and a repository): itself, no link on this disk.
    if (e.resolve && !diskFails) return { value: { kind: 'dir', size: 0, mtimeMs: 0, isLink: false, realPath: e.path } }
    const kind = DISK.get(onDisk(e.path))
    if (diskFails || kind === undefined) return { deny: 'ENOENT' }
    return { value: { kind, size: 0, mtimeMs: 0, isLink: false } }
  })
  const files = { ...GIT_FILES, ...texts }
  on('fs.read', ($, e) => {
    const text = files[onDisk(e.path)]
    return text === undefined ? { deny: 'ENOENT' } : { value: text }
  })
  on('fs.write', ($, e) => {
    writes.push({ path: slashes(e.path), text: e.text })
    return { value: undefined }
  })
  for (const tool of ['Bash', 'PowerShell', 'Monitor'] as const) {
    on('tool.call', { tool }, ($, e) => {
      seen.push((e as { command?: string }).command ?? '(no command)')
      return { deny: 'reached the tool' }
    })
  }
  return { seen, writes }
}

test('a refused worktree removal hands over the whole command', async ($, on) => {
  world(on)
  const got = (await $.tool.call({ tool: 'Bash', command: 'git worktree remove ../x' } as never)) as { deny?: string }
  expect(got.deny).toContain(`"${ROBIN_HOME}/.claude/skills/sessions/sessions.py" worktrees --remove `)
})

test('a machine without the /sessions skill: the refused worktree removal names no script', async ($, on) => {
  world(on, { env: { CLAUDE_CONFIG_DIR: `${ACME}/none` } })
  const got = (await $.tool.call({ tool: 'Bash', command: 'git worktree remove ../x' } as never)) as { deny?: string }
  expect(got.deny).toContain('guard G4')
  expect(got.deny).not.toContain('sessions.py')
})

// D-F11: the engine's Monitor tool runs a shell command too (claude-code.d.ts BuiltinToolInputs.Monitor.command).
test('a Monitor command meets the same rules, read as Bash and as PowerShell', async ($, on) => {
  const { seen } = world(on)
  const call = (command?: string) =>
    $.tool.call({ tool: 'Monitor', description: 'watch', timeout_ms: 1000, ...(command === undefined ? {} : { command }) } as never)
  const swept = (await call('git add -A')) as { deny?: string }
  const python = (await call('until python; do sleep 1; done')) as { deny?: string }
  const powershell = (await call('Set-Location $repo; git add .')) as { deny?: string }
  await call('until [ -f done.txt ]; do sleep 5; done')
  await call()
  expect(swept.deny).toContain('guard G2')
  expect(python.deny).toContain('guard G1')
  expect(powershell.deny).toContain('guard G2')
  expect(seen).toEqual(['until [ -f done.txt ]; do sleep 5; done', '(no command)'])
})

// M9: Monitor is read as both shells; when one reading is certain and the other is not, only the certain one counts.
test('a Monitor Bash heredoc body is not read as PowerShell commands; a sweep before it still is', async ($, on) => {
  const { seen } = world(on)
  const call = (command: string) =>
    $.tool.call({ tool: 'Monitor', description: 'watch', timeout_ms: 1000, command } as never) as Promise<{ deny?: string }>
  const heredoc = await call("cat > x.sh <<'EOF'\ngit add -A\nEOF")
  const unclosed = await call('git add -A\necho "x')
  const swept = await call("git add -A && cat > x.sh <<'EOF'\nmsg\nEOF")
  expect(heredoc.deny).toBe('reached the tool')
  expect(unclosed.deny).toContain('guard G2')
  expect(swept.deny).toContain('guard G2')
  expect(seen).toEqual(["cat > x.sh <<'EOF'\ngit add -A\nEOF"])
})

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
  // On Windows the folder is spelled as a user types it: lower-case drive, backslashes.
  const { seen } = world(on, { cwd: IS_POSIX_HOST ? `${ACME}/Saved/x` : ['c:', 'Dev', 'Acme', 'Saved', 'x'].join(BACKSLASH) })
  const result = await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  expect(seen).toEqual([])
  expect(result.deny).toContain('guard G2')
})

test('leaves the git rules off in a repository not set up for /sessions', async ($, on) => {
  const { seen } = world(on)
  const bash = `git -C ${IS_POSIX_HOST ? OTHER : '/c/Dev/ClaudeSessions'} add -A`
  const powershell = `Set-Location ${OTHER.split('/').join(SEP)}; git commit -am x`
  await $.tool.call({ tool: 'Bash', command: bash })
  await $.tool.call({ tool: 'PowerShell', command: powershell })
  expect(seen).toEqual([bash, powershell])
})

// The temp folder from the engine's env (TEMP on Windows, TMPDIR on a `/` rooted home): a repository under it is
// throwaway, so G2-G4 leave it alone; with no such variable the agreement in it turns them on.
test('leaves the git rules off in a repository under the temp folder', async ($, on) => {
  const temp = TEMP.split('/').join(SEP)
  const { seen } = world(on, { cwd: SCRATCH, env: { TEMP: temp, TMPDIR: temp } })
  await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  await $.tool.call({ tool: 'PowerShell', command: 'git commit -am x' })
  expect(seen).toEqual(['git add -A', 'git commit -am x'])
})

test('with no temp folder known, a repository there keeps the git rules', async ($, on) => {
  const { seen } = world(on, { cwd: SCRATCH })
  const result = await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  expect(result.deny).toContain('guard G2')
  expect(seen).toEqual([])
})

test('leaves the git rules off outside any repository', async ($, on) => {
  const { seen } = world(on, { cwd: IS_POSIX_HOST ? '/tmp/none' : 'C:/Temp' })
  await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  expect(seen).toEqual(['git add -A'])
})

test('fails open when the disk cannot be read, and logs it; the python rule still holds', async ($, on) => {
  const { seen, writes } = world(on, { diskFails: true })
  await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  expect(seen).toEqual(['git add -A'])
  expect(writes.map(w => w.path)).toEqual([`${ROBIN_HOME}/.claude/mods/guard-errors.log`])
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
  const { seen } = world(on, { cwd: `${ACME}/.worktrees/agent` })
  await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  expect(seen).toEqual(['git add -A'])
})

// j228: sessions of a workspace work inside its inner repositories, which hold no agreement of their own.
test('in an inner repository of a workspace, the agreement above turns the git rules on', async ($, on) => {
  const { seen } = world(on, { cwd: `${WORKSPACE}/Inner/src` })
  const swept = await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  const pathless = await $.tool.call({ tool: 'PowerShell', command: 'git commit -am x' })
  await $.tool.call({ tool: 'Bash', command: 'git commit -m x -- src/new.ts' })
  expect(swept.deny).toContain('guard G2')
  expect(pathless.deny).toContain('guard G')
  expect(seen).toEqual(['git commit -m x -- src/new.ts'])
})

test('an inner repository with no agreement anywhere above keeps the git rules off', async ($, on) => {
  const { seen } = world(on, { cwd: `${LONE}/Inner` })
  await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  expect(seen).toEqual(['git add -A'])
})

test("a linked worktree of a workspace's inner repository keeps the git rules off", async ($, on) => {
  const { seen } = world(on, { cwd: `${WORKSPACE}/Inner/.claude/worktrees/agent` })
  await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  expect(seen).toEqual(['git add -A'])
})

// j234: a git submodule's `.git` is a file too; its gitdir line, not the file, tells it from an agent's own copy.
test("a submodule of a workspace (its .git file names .git/modules/) takes the agreement above", async ($, on) => {
  const { seen } = world(on, { cwd: `${WORKSPACE}/Sub/src` })
  const swept = await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  const backslashed = await $.tool.call({ tool: 'Bash', command: `git -C ${WORKSPACE}/SubWin add -A` })
  expect(swept.deny).toContain('guard G2')
  expect(backslashed.deny).toContain('guard G2')
  expect(seen).toEqual([])
})

test('a submodule holding its own agreement applies the git rules; one with none above keeps them off', async ($, on) => {
  const { seen } = world(on, { cwd: `${LONE}/Sub` })
  const own = await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  await $.tool.call({ tool: 'Bash', command: `git -C ${LONE}/Bare add -A` })
  expect(own.deny).toContain('guard G2')
  expect(seen).toEqual([`git -C ${LONE}/Bare add -A`])
})

test("a .git file naming .git/worktrees/, a submodule's own worktree included, or no gitdir line keeps the rules off", async ($, on) => {
  const { seen } = world(on, { cwd: WORKSPACE })
  const commands = ['Tree', 'SubTree', 'Junk'].map(name => `git -C ${WORKSPACE}/${name} add -A`)
  for (const command of commands) await $.tool.call({ tool: 'Bash', command })
  expect(seen).toEqual(commands)
})

// W18: only the part of the gitdir after its last `.git` segment names worktrees/ or modules/: a folder of that name
// above the superproject says nothing.
test('a submodule of a superproject under a folder named worktrees applies the git rules', async ($, on) => {
  const { seen } = world(on, { cwd: `${UNDER}/Lib` })
  const swept = await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  expect(swept.deny).toContain('guard G2')
  expect(seen).toEqual([])
})

test('a .git file it cannot read lets the command through, and logs it', async ($, on) => {
  const { seen, writes } = world(on, { cwd: `${WORKSPACE}/Unread` })
  await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  expect(seen).toEqual(['git add -A'])
  expect(writes.map(w => w.path)).toEqual([`${ROBIN_HOME}/.claude/mods/guard-errors.log`])
})

// j228 review W13: the walk past an inner repository reads folders above it; a disk failing only there fails open too.
test('a disk failing only above an inner repository lets the command through, and logs it', async ($, on) => {
  const { seen, writes } = world(on, { cwd: `${WORKSPACE}/Inner/src`, failsAbove: `${WORKSPACE}/Inner` })
  await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  expect(seen).toEqual(['git add -A'])
  expect(writes.map(w => w.path)).toEqual([`${ROBIN_HOME}/.claude/mods/guard-errors.log`])
  expect(writes[0].text).toContain('disk unavailable above')
})

test('a workspace repository with its own agreement still applies the git rules', async ($, on) => {
  const { seen } = world(on, { cwd: WORKSPACE })
  const result = await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  expect(seen).toEqual([])
  expect(result.deny).toContain('guard G2')
})

test('on Linux, the engine reporting a / rooted folder: the git rules apply in a /sessions project', async ($, on) => {
  const { seen } = world(on, { linux: true })
  const result = await $.tool.call({ tool: 'Bash', command: 'git add -A' })
  await $.tool.call({ tool: 'Bash', command: 'cd /tmp && git add -A' })
  expect(result.deny).toContain('guard G2')
  expect(seen).toEqual(['cd /tmp && git add -A'])
})

// Final N4: in a project whose CLAUDE.md holds the autonomous section, pushes run unattended and the pre-push scan is
// their only secret check (D11): a push that skips the hooks is refused, in any repository.
const AUTONOMOUS = '# Acme\n\n## Decisions: autonomous project\n\nThe lead decides.\n'

test('an autonomous project refuses a push that skips the hooks; a plain push goes through', async ($, on) => {
  const { seen } = world(on, { texts: { [`${ACME}/CLAUDE.md`]: AUTONOMOUS } })
  const skipped = await $.tool.call({ tool: 'Bash', command: 'git push --no-verify origin main' })
  const pathed = await $.tool.call({ tool: 'PowerShell', command: 'git -c core.hooksPath=nul push' })
  await $.tool.call({ tool: 'Bash', command: 'git push origin main' })
  expect(skipped.deny).toContain('guard G7')
  expect(pathed.deny).toContain('guard G7')
  expect(seen).toEqual(['git push origin main'])
})

test('the section is read at the root of the repository the push runs in, from a folder inside it or by -C', async ($, on) => {
  const { seen } = world(on, { cwd: `${ACME}/Plugins`, texts: { [`${ACME}/CLAUDE.md`]: AUTONOMOUS } })
  const inside = await $.tool.call({ tool: 'Bash', command: 'git push --no-verify' })
  const other = `git -C ${IS_POSIX_HOST ? OTHER : '/c/Dev/ClaudeSessions'} push --no-verify`
  await $.tool.call({ tool: 'Bash', command: other })
  expect(inside.deny).toContain('guard G7')
  expect(seen).toEqual([other]) // ClaudeSessions has no CLAUDE.md here: unreadable = allowed
})

test('in a repository not set up for /sessions, or a linked worktree, the section still refuses it', async ($, on) => {
  const { seen } = world(on, { texts: { [`${OTHER}/CLAUDE.md`]: AUTONOMOUS, [`${ACME}/.worktrees/agent/CLAUDE.md`]: AUTONOMOUS } })
  const other = await $.tool.call({ tool: 'Bash', command: `git -C ${IS_POSIX_HOST ? OTHER : '/c/Dev/ClaudeSessions'} push --no-verify` })
  const worktree = await $.tool.call({ tool: 'Bash', command: `cd ${ACME}/.worktrees/agent && git push --no-verify` })
  expect(other.deny).toContain('guard G7')
  expect(worktree.deny).toContain('guard G7')
  expect(seen).toEqual([])
})

const attended = [
  ['no section', '# Acme\n\n## Decisions\n\nThe user decides.\n'],
  ['the heading only quoted in a fence', '# Acme\n\n```\n## Decisions: autonomous project\n```\n'],
  ['the words inside a line', 'See `## Decisions: autonomous project` in the docs.\n'],
] as const
for (const [how, text] of attended) {
  test(`a CLAUDE.md with ${how}: the push skipping hooks goes through`, async ($, on) => {
    const { seen } = world(on, { texts: { [`${ACME}/CLAUDE.md`]: text } })
    await $.tool.call({ tool: 'Bash', command: 'git push --no-verify' })
    expect(seen).toEqual(['git push --no-verify'])
  })
}

test('no CLAUDE.md, or none readable: the push skipping hooks goes through', async ($, on) => {
  const { seen } = world(on, { texts: {} })
  await $.tool.call({ tool: 'Bash', command: 'git push --no-verify' })
  expect(seen).toEqual(['git push --no-verify'])
})

test('a CRLF CLAUDE.md with trailing spaces on the heading still counts', async ($, on) => {
  const { seen } = world(on, { texts: { [`${ACME}/CLAUDE.md`]: '# Acme\r\n\r\n## Decisions: autonomous project  \r\n\r\nx\r\n' } })
  const result = await $.tool.call({ tool: 'Bash', command: 'git push --no-verify' })
  expect(result.deny).toContain('guard G7')
  expect(seen).toEqual([])
})


// j510 (review P1): bash decodes `$'...'` (ANSI-C quoting) and reads `$"..."` as its text; Git Bash drops every CR
// before it reads a line. G10 judges the name bash opens, by the raw half and by the words half (a relative walk into
// the config folder names no home: only the words half knows it). No backslash in this text: `@` stands for one.
const CR = String.fromCharCode(13)
const NL = String.fromCharCode(10)
const bashText = (text: string) => text.split('@').join(BACKSLASH)
const WALK = `../../${ROBIN_HOME.split('/').slice(1).join('/')}/.claude` // from ACME to the home config folder
const lines = (...parts: string[]) => parts.join(NL)
test('G10 j510 P1: a login file named through ANSI-C or locale quotes is refused', async ($, on) => {
  const { seen } = world(on)
  const commands = [
    "cd ~/.claude; cat $'@x2ecredentials.json'",
    "cat ~/.claude/$'@x2e'cr$'@x65'dentials.json",
    `cd ${WALK} && cat $'@x2ecredentials.json'`,
    `cd ${WALK} && cat $'@056credentials.json'`,
    `cd ${WALK} && cat $'@u002ecredentials.json'`,
    'cd ~/.claude; cat $".credentials.json"',
    `cd ${WALK} && cat $".credentials.json"`,
    `cd ${WALK}; echo $(cat $'@x2ecredentials.json' $'@'')`, // a quote bash escapes ends no substitution
    lines("echo $'@'' x '<<EOF'", `cd ${WALK}`, 'cat .credentials.json', 'EOF'), // nor starts a heredoc
    lines("cat <<$'E@x4fF'", 'body', 'EOF', `cd ${WALK}`, 'cat .credentials.json'), // the delimiter decoded
    lines('cat <<E"O"F', 'body', 'EOF', `cd ${WALK}`, 'cat .credentials.json'), // quotes removed from it
  ]
  const passed: string[] = []
  for (const command of commands) {
    const result = (await $.tool.call({ tool: 'Bash', command: bashText(command) })) as { deny?: string }
    if (!(result.deny ?? '').includes('guard G10')) passed.push(command)
  }
  expect(passed).toEqual([])
  expect(seen).toEqual([])
})

test('G10 j510: a CR that Git Bash drops cannot split the login file name', async ($, on) => {
  const { seen } = world(on)
  const commands = [
    `cat ~/.claude/.cred${CR}entials.json`,
    `cd ${WALK} && cat .cred${CR}entials.json`,
    `cd ${WALK} && cat .cred@${CR}entials.json`,
    `cd ${WALK}${CR}${NL}cat .credentials.json${CR}${NL}`,
  ]
  const passed: string[] = []
  for (const command of commands) {
    const result = (await $.tool.call({ tool: 'Bash', command: bashText(command) })) as { deny?: string }
    if (!(result.deny ?? '').includes('guard G10')) passed.push(JSON.stringify(command))
  }
  expect(passed).toEqual([])
  expect(seen).toEqual([])
})

test('G10 j510: ordinary ANSI-C quotes, locale quotes and CRLF text still reach the tool', async ($, on) => {
  const { seen } = world(on)
  const commands = [
    "echo $'hello@n'",
    "printf $'a@tb'",
    'echo $"hello"',
    `cat > notes.txt <<'EOF'${CR}${NL}line one${CR}${NL}EOF${CR}${NL}`,
    `ls${CR}${NL}echo done${CR}${NL}`,
  ].map(bashText)
  for (const command of commands) await $.tool.call({ tool: 'Bash', command })
  expect(seen).toEqual(commands)
})
