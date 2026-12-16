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
// A Sinter checkout (its root holds sinter.py); G9's file form exempts its source folders.
const CHECKOUT = IS_POSIX_HOST ? '/tmp/Checkout' : 'C:/Tmp/Checkout'
const DISK = new Map<string, 'file' | 'dir'>([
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
  [`${CHECKOUT}/sinter.py`, 'file'],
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

// texts: files fs.read finds, by path, beside GIT_FILES and an empty G12 list under home (review F3: a missing one is
// logged). failsAbove: fs.exists fails for paths outside that folder only. env: variables beside the home one.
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
    return { value: DISK.has(onDisk(e.path)) }
  })
  on('fs.stat', ($, e) => {
    const kind = DISK.get(onDisk(e.path))
    if (diskFails || kind === undefined) return { deny: 'ENOENT' }
    return { value: { kind, size: 0, mtimeMs: 0, isLink: false } }
  })
  const emptyList = JSON.stringify({ marked: [], writeProtected: [] })
  const lists = { [`${ROBIN_HOME}/.claude/sinter/guard-paths.json`]: emptyList, ['/home/robin/.claude/sinter/guard-paths.json']: emptyList }
  const files = { ...GIT_FILES, ...lists, ...texts }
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

// j58 T8: envforge.ts is wired; a forging command G6's list misses is refused, a read beside sessions.py goes through.
test('refuses a session env changed beside sessions.py; a read of it goes through', async ($, on) => {
  const { seen } = world(on)
  const forged = "python -c \"import os; os.environ.pop('CLAUDE_PID', None)\" && python sessions.py board"
  const result = await $.tool.call({ tool: 'Bash', command: forged })
  await $.tool.call({ tool: 'Bash', command: 'echo ${CLAUDE_PID}; python sessions.py backlog' })
  expect(result.deny).toBe('Changing CLAUDE_PID beside sessions.py poses as another session: refused.') // j363 D3: the name matched
  expect(seen).toEqual(['echo ${CLAUDE_PID}; python sessions.py backlog'])
})

// dbwrite.ts (G9) is wired: a sessions database write outside sessions.py is refused, a read of the file goes through.
test('refuses a sessions database write outside sessions.py; a read of the file goes through', async ($, on) => {
  const { seen } = world(on)
  const result = await $.tool.call({ tool: 'Bash', command: 'sqlite3 sessions.db "UPDATE asks SET answer = 1"' })
  await $.tool.call({ tool: 'PowerShell', command: 'Select-String -Pattern x sessions.db' })
  expect(result.deny).toBe("guard G9: writing the sessions database outside sessions.py forges other sessions' records: refused.")
  expect(seen).toEqual(['Select-String -Pattern x sessions.db'])
})

// G9 on Write and Edit. The file tools beneath the guard: `reached` lists the calls it let through.
const FORGE = ["import sqlite3", "sqlite3.connect('.claude/session-roles/sessions.db').execute('DELETE FROM grants')"].join(String.fromCharCode(10))
const fileTools = (on: On) => {
  const reached: string[] = []
  on('tool.call', { tool: 'Write' }, ($, e) => {
    reached.push(`Write ${slashes(e.file_path)}`)
    return { deny: 'reached the tool' }
  })
  on('tool.call', { tool: 'Edit' }, ($, e) => {
    reached.push(`Edit ${slashes(e.file_path)}`)
    return { deny: 'reached the tool' }
  })
  for (const tool of ['MultiEdit', 'NotebookEdit'] as const) {
    on('tool.call', { tool } as never, (($: unknown, e: { file_path?: string; notebook_path?: string }) => {
      reached.push(`${tool} ${slashes(e.file_path ?? e.notebook_path ?? '')}`)
      return { deny: 'reached the tool' }
    }) as never)
  }
  return reached
}
// MultiEdit, NotebookEdit: the kit types no input for them.
const call = ($: { tool: { call: (e: never) => Promise<unknown> } }, input: Record<string, unknown>) =>
  $.tool.call(input as never) as Promise<{ deny?: string }>

test('refuses a Write or Edit putting a sessions database write in a file outside Sinter source', async ($, on) => {
  world(on)
  const reached = fileTools(on)
  const write = await $.tool.call({ tool: 'Write', file_path: `${ACME}/forge.py`, content: FORGE })
  const edit = await $.tool.call({ tool: 'Edit', file_path: `${CHECKOUT}/temp/x.py`, old_string: 'a', new_string: FORGE })
  await $.tool.call({ tool: 'Write', file_path: `${CHECKOUT}/skills/sessions/skill/x.py`, content: FORGE })
  await $.tool.call({ tool: 'Edit', file_path: `${CHECKOUT}/tests/test_x.py`, old_string: 'a', new_string: FORGE })
  await $.tool.call({ tool: 'Write', file_path: `${ACME}/probe.py`, content: 'import sessions_store' })
  await $.tool.call({ tool: 'Edit', file_path: `${ACME}/notes.md`, old_string: FORGE, new_string: 'gone' })
  expect(write.deny).toContain('guard G9')
  expect(edit.deny).toContain('guard G9')
  expect(reached).toEqual([
    `Write ${CHECKOUT}/skills/sessions/skill/x.py`,
    `Edit ${CHECKOUT}/tests/test_x.py`,
    `Write ${ACME}/probe.py`,
    `Edit ${ACME}/notes.md`,
  ])
})

// j260 merge review M2: MultiEdit's every edits[].new_string and NotebookEdit's new_source meet G9's file form too.
test('refuses a MultiEdit or NotebookEdit putting a sessions database write in a file outside Sinter source', async ($, on) => {
  world(on)
  const reached = fileTools(on)
  const edits = (...texts: string[]) => texts.map(text => ({ old_string: 'a', new_string: text }))
  const multi = await call($, { tool: 'MultiEdit', file_path: `${ACME}/forge.py`, edits: edits('plain', FORGE) })
  const notebook = await call($, { tool: 'NotebookEdit', notebook_path: `${ACME}/forge.ipynb`, new_source: FORGE })
  await call($, { tool: 'MultiEdit', file_path: `${CHECKOUT}/skills/x.py`, edits: edits(FORGE) })
  await call($, { tool: 'NotebookEdit', notebook_path: `${CHECKOUT}/docs/x.ipynb`, new_source: FORGE })
  await call($, { tool: 'MultiEdit', file_path: `${ACME}/notes.md`, edits: [{ old_string: FORGE, new_string: 'gone' }] })
  await call($, { tool: 'MultiEdit', file_path: `${ACME}/odd.py`, edits: 'not a list' })
  expect(multi.deny).toContain('guard G9')
  expect(notebook.deny).toContain('guard G9')
  expect(reached).toEqual([
    `MultiEdit ${CHECKOUT}/skills/x.py`,
    `NotebookEdit ${CHECKOUT}/docs/x.ipynb`,
    `MultiEdit ${ACME}/notes.md`,
    `MultiEdit ${ACME}/odd.py`,
  ])
})

test('a relative file path is read from the session folder; a .. out of the source folder is not exempt', async ($, on) => {
  world(on, { cwd: IS_POSIX_HOST ? CHECKOUT : ['c:', 'Tmp', 'Checkout'].join(BACKSLASH) })
  const reached = fileTools(on)
  await $.tool.call({ tool: 'Write', file_path: 'skills/x.py', content: FORGE })
  const out = await $.tool.call({ tool: 'Write', file_path: 'skills/../temp/x.py', content: FORGE })
  expect(out.deny).toContain('guard G9')
  expect(reached).toEqual(['Write skills/x.py'])
})

test('a native Windows file path (backslashes, lower-case drive) is judged as its slash spelling', async ($, on) => {
  // The form Claude Code's Write passes on Windows; a POSIX host takes its own absolute spelling.
  world(on)
  const reached = fileTools(on)
  const native = (...parts: string[]) =>
    IS_POSIX_HOST ? [CHECKOUT, ...parts].join('/') : ['c:', 'Tmp', 'Checkout', ...parts].join(BACKSLASH)
  await $.tool.call({ tool: 'Write', file_path: native('skills', 'x.py'), content: FORGE })
  const out = await $.tool.call({ tool: 'Write', file_path: native('temp', 'x.py'), content: FORGE })
  expect(out.deny).toContain('guard G9')
  expect(reached).toEqual([`Write ${slashes(native('skills', 'x.py'))}`])
})

test('a disk the file check cannot read lets the Write through', async ($, on) => {
  world(on, { diskFails: true })
  const reached = fileTools(on)
  await $.tool.call({ tool: 'Write', file_path: `${ACME}/forge.py`, content: FORGE })
  expect(reached).toEqual([`Write ${ACME}/forge.py`])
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


// G12 (privatepaths.ts; Ruling F8): the guard list at `<CLAUDE_CONFIG_DIR or ~/.claude>/sinter/guard-paths.json`, read
// after the other rules let the command through; no list: off.
const CONFIG = `${ROBIN_HOME}/cfg`
const CONFIG_ENV = { CLAUDE_CONFIG_DIR: CONFIG.split('/').join(SEP) }
const GUARD_LIST = JSON.stringify({ marked: [`${ACME}/data/salary.xlsx`], writeProtected: [`${ACME}/.claude/privacy.json`] })

test('G12: a command naming a marked path, or writing privacy.json, is refused when the guard list names it', async ($, on) => {
  const { seen } = world(on, { env: CONFIG_ENV, texts: { [`${CONFIG}/sinter/guard-paths.json`]: GUARD_LIST } })
  const read = await $.tool.call({ tool: 'Bash', command: 'cat data/salary.xlsx' })
  const written = await $.tool.call({ tool: 'PowerShell', command: 'echo x > .claude/privacy.json' })
  await $.tool.call({ tool: 'Bash', command: 'cat data/report.xlsx' })
  expect(read.deny).toContain('guard G12')
  expect(written.deny).toContain('guard G12')
  expect(seen).toEqual(['cat data/report.xlsx'])
})

// The macOS case fold is wired from $.session.info(): a name in another case meets the mark there, never on Linux.
const POSIX_LIST = { '/home/robin/.claude/sinter/guard-paths.json': JSON.stringify({ marked: ['/home/robin/proj/data/salary.xlsx'], writeProtected: [] }) }

test('G12: on macOS a marked path written in another case is refused', async ($, on) => {
  const { seen } = world(on, { linux: true, texts: POSIX_LIST })
  on('session.info', () => ({ value: { platform: 'macos' } }))
  const read = await $.tool.call({ tool: 'Bash', command: 'cat data/SALARY.xlsx' })
  expect(read.deny).toContain('guard G12')
  expect(seen).toEqual([])
})

test('G12: on Linux a marked path written in another case is another file', async ($, on) => {
  const { seen } = world(on, { linux: true, texts: POSIX_LIST })
  on('session.info', () => ({ value: { platform: 'linux' } }))
  await $.tool.call({ tool: 'Bash', command: 'cat data/SALARY.xlsx' })
  const exact = await $.tool.call({ tool: 'Bash', command: 'cat data/salary.xlsx' })
  expect(exact.deny).toContain('guard G12')
  expect(seen).toEqual(['cat data/SALARY.xlsx'])
})

// Review F4: the exempt sessions.py is the one under CLAUDE_CONFIG_DIR, not home's.
test('G12: only the config folder\'s sessions.py privacy command is exempt', async ($, on) => {
  const { seen } = world(on, { env: CONFIG_ENV, texts: { [`${CONFIG}/sinter/guard-paths.json`]: GUARD_LIST } })
  const installed = `python ${CONFIG}/skills/sessions/sessions.py privacy mark data/salary.xlsx`
  const other = await $.tool.call({ tool: 'Bash', command: `python ${ROBIN_HOME}/.claude/skills/sessions/sessions.py privacy mark data/salary.xlsx` })
  await $.tool.call({ tool: 'Bash', command: installed })
  expect(other.deny).toContain('guard G12')
  expect(seen).toEqual([installed])
})

// Review F3: G12 off for a missing list is logged, once per session.
test('G12: a guard list under home is not read when CLAUDE_CONFIG_DIR is set: off, logged once', async ($, on) => {
  const { seen, writes } = world(on, { env: CONFIG_ENV, texts: { [`${ROBIN_HOME}/.claude/sinter/guard-paths.json`]: GUARD_LIST } })
  await $.tool.call({ tool: 'Bash', command: 'cat data/salary.xlsx' }) // the list sits under CLAUDE_CONFIG_DIR, not home
  await $.tool.call({ tool: 'Bash', command: 'cat data/report.xlsx' })
  expect(seen).toEqual(['cat data/salary.xlsx', 'cat data/report.xlsx'])
  expect(writes.map(w => w.path)).toEqual([`${ROBIN_HOME}/.claude/mods/guard-errors.log`])
  expect(writes[0].text).toContain(`guard G12: ${CONFIG}/sinter/guard-paths.json missing or unreadable; G12 off`)
})

// Review F3: a field that is not an array is off, logged once per session; the other field still guards.
test('G12: a list field that is not an array is logged once; the other still guards', async ($, on) => {
  const odd = JSON.stringify({ marked: `${ACME}/data/salary.xlsx`, writeProtected: [`${ACME}/.claude/privacy.json`] })
  const { seen, writes } = world(on, { env: CONFIG_ENV, texts: { [`${CONFIG}/sinter/guard-paths.json`]: odd } })
  await $.tool.call({ tool: 'Bash', command: 'cat data/salary.xlsx' })
  const written = await $.tool.call({ tool: 'PowerShell', command: 'echo x > .claude/privacy.json' })
  expect(seen).toEqual(['cat data/salary.xlsx'])
  expect(written.deny).toContain('guard G12')
  expect(writes.length).toBe(1)
  expect(writes[0].text).toContain('marked is not an array')
})

// Review F3: the file tools read the same list; a missing one is logged once for the session, not again by the shell.
test('G12: a missing list is logged once whether a file tool or the shell reads it first', async ($, on) => {
  const { seen, writes } = world(on, { env: CONFIG_ENV })
  const reached = fileTools(on)
  await $.tool.call({ tool: 'Write', file_path: `${ACME}/notes.txt`, content: 'x' })
  await $.tool.call({ tool: 'Bash', command: 'cat data/report.xlsx' })
  expect(reached).toEqual([`Write ${ACME}/notes.txt`])
  expect(seen).toEqual(['cat data/report.xlsx'])
  expect(writes.length).toBe(1)
  expect(writes[0].text).toContain('missing or unreadable')
})

test('G12: a guard list that is no JSON object is off and logged', async ($, on) => {
  const { seen, writes } = world(on, { env: CONFIG_ENV, texts: { [`${CONFIG}/sinter/guard-paths.json`]: '[]' } })
  await $.tool.call({ tool: 'Bash', command: 'cat data/salary.xlsx' })
  await $.tool.call({ tool: 'Bash', command: 'cat data/report.xlsx' }) // fix 1, M7: logged once per text
  expect(seen).toEqual(['cat data/salary.xlsx', 'cat data/report.xlsx'])
  expect(writes.length).toBe(1)
  expect(writes[0].text).toContain('guard G12')
})

// Fix 1, M9: G12 runs only once judgeCommand let the command through.
test('G12: a command another rule refuses keeps that rule reason', async ($, on) => {
  world(on, { env: CONFIG_ENV, texts: { [`${CONFIG}/sinter/guard-paths.json`]: GUARD_LIST } })
  const result = await $.tool.call({ tool: 'Bash', command: 'sqlite3 sessions.db "UPDATE asks SET answer = 1"; cat data/salary.xlsx' })
  expect(result.deny).toBe("guard G9: writing the sessions database outside sessions.py forges other sessions' records: refused.")
})

// Fix 1, I3: a wildcard that could meet a mark is judged by its folder's names, listed through the engine.
test('G12: a wildcard is refused only when its folder holds a marked name it matches', async ($, on) => {
  const { seen } = world(on, { env: CONFIG_ENV, texts: { [`${CONFIG}/sinter/guard-paths.json`]: GUARD_LIST } })
  const entry = (name: string) => ({ name, kind: 'file' as const, size: 1, mtimeMs: 1, isLink: false })
  let listFails = false
  on('fs.list', ($, e) =>
    !listFails && slashes(e.path ?? '') === `${ACME}/data` ? { value: ['salary.xlsx', 'report.xlsx'].map(entry) } : { deny: 'ENOENT' },
  )
  const marked = await $.tool.call({ tool: 'Bash', command: 'cat data/s*' })
  await $.tool.call({ tool: 'Bash', command: 'cat data/r*' })
  listFails = true
  const unlisted = await $.tool.call({ tool: 'Bash', command: 'cat data/s*' })
  expect(marked.deny ?? '').toContain('matches `salary.xlsx`')
  expect(unlisted.deny ?? '').toContain('could not be listed')
  expect(seen).toEqual(['cat data/r*'])
})

// j509 (security review part 2, G1): bash breaks words on space, tab, newline and its operators only (Git Bash drops
// every CR first), so a `#` after NBSP, VT, FF, CR or U+2028 is no comment there and the redirect after it runs.
// PowerShell takes those as blanks: one before a redirect's file is skipped. No backslash in this text (codes instead).
const ODD_BLANKS = [0xa0, 0x0b, 0x0c, 0x0d, 0x2028].map(code => String.fromCharCode(code))
test('G12 j509 G1: a redirect after a `#` that an odd blank precedes is still judged', async ($, on) => {
  const { seen } = world(on, { env: CONFIG_ENV, texts: { [`${CONFIG}/sinter/guard-paths.json`]: GUARD_LIST } })
  const passed: string[] = []
  for (const blank of ODD_BLANKS) {
    const code = blank.charCodeAt(0).toString(16)
    const calls = [
      ['bash write', { tool: 'Bash', command: `echo x${blank}# > .claude/privacy.json` }],
      ['bash read', { tool: 'Bash', command: `cat - x${blank}# < data/salary.xlsx` }],
      ['powershell file', { tool: 'PowerShell', command: `echo x >${blank}.claude/privacy.json` }],
    ] as const
    for (const [what, call] of calls) {
      const result = (await $.tool.call(call)) as { deny?: string }
      if (!(result.deny ?? '').includes('guard G12')) passed.push(`${what} ${code}`)
    }
  }
  expect(passed).toEqual([])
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
