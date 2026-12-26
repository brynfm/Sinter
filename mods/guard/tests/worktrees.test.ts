import type { On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'
import { driveCaseHint } from '../hooks/worktrees.ts'

// A project with agent worktrees: the Agent tool answers, and `sessions.py worktrees --brief` prints `brief` (a list:
// one per run, in turn). `runs` lists each command the guard ran, `agents` each Agent call that reached the tool.
// entries: the names in the project's `.claude/worktrees`. agreement: the text of `<root>/.claude/rules/sessions.md` (none: unreadable).
type World = { folder?: boolean; entries?: string[]; brief?: string | string[]; exitCode?: number; runFails?: boolean; answer?: string;
  agreement?: string }

// A Windows-style path is relative on a POSIX engine (the fs hook would see it under the mod's folder), so the fixtures take the
// host's own absolute spelling: `C:/Dev/...` beside Windows, `/dev/...` elsewhere.
const IS_POSIX_HOST = !/^file:\/\/\/[A-Za-z]:/.test(import.meta.url)
const BACKSLASH = String.fromCharCode(92)
const SEP = IS_POSIX_HOST ? '/' : BACKSLASH
const ROOT = IS_POSIX_HOST ? '/dev/RustApp' : 'C:/Dev/RustApp'
const ROBIN_HOME = IS_POSIX_HOST ? '/users/Robin' : 'C:/Users/Robin'

const LINE = 'Agent worktrees here: 3 (2 removable now). Once ...: python sessions.py worktrees --clean'

const world = (on: On, { folder = true, entries = ['agent-a1'], brief = LINE, exitCode = 0, runFails = false, answer, agreement }: World = {}) => {
  const runs: { argv: readonly string[]; cwd?: string }[] = []
  const agents: string[] = []
  const briefs = Array.isArray(brief) ? [...brief] : null
  mock.env(on, { USERPROFILE: ROBIN_HOME.split('/').join(SEP), OS: 'Windows_NT' })
  on('session.root', () => ({ value: ROOT.split('/').join(SEP) }))
  on('fs.exists', ($, e) => ({ value: folder && e.path.split(BACKSLASH).join('/') === `${ROOT}/.claude/worktrees` }))
  on('fs.list', ($, e) => e.path.split(BACKSLASH).join('/') === `${ROOT}/.claude/worktrees`
    ? { value: entries.map(name => ({ name, kind: 'directory' as const })) as never }
    : { deny: 'ENOENT' })
  on('fs.read', ($, e) =>
    agreement !== undefined && e.path.split(BACKSLASH).join('/') === `${ROOT}/.claude/rules/sessions.md`
      ? { value: agreement }
      : { deny: 'ENOENT' })
  on('process.run', ($, e) => {
    runs.push({ argv: e.argv, cwd: e.init?.cwd })
    if (runFails) return { deny: 'cannot start' }
    const text = briefs ? (briefs.shift() ?? '') : brief
    return { value: { exitCode, stdout: text + '\n', stderr: '' } as never }
  })
  on('tool.call', { tool: 'Agent' }, ($, e) => {
    agents.push((e as { description: string }).description)
    return { result: (answer ?? { agentId: 'a1' }) as never }
  })
  return { runs, agents }
}

const AGENT = { tool: 'Agent', description: 'build task 1', prompt: 'Do task 1.', subagent_type: 'lean-worker' } as const

test("after the controller's Agent call, the brief line reaches it once", async ($, on) => {
  const { runs, agents } = world(on)
  const first = await $.tool.call(AGENT as never)
  expect(agents).toEqual(['build task 1'])
  expect(runs[0].argv.slice(1)).toEqual([`${ROBIN_HOME}/.claude/skills/sessions/sessions.py`, 'worktrees', '--brief'])
  expect(runs[0].argv[0]).toBe('python')
  expect(runs[0].cwd).toBe(ROOT)
  expect(first.context).toEqual([`${LINE} (guard mod)`])
  const second = await $.tool.call(AGENT as never)
  expect(second.context ?? []).toEqual([]) // the same line is not told twice
  expect(agents.length).toBe(2)
})

test('a line told, then gone for a call, is told again when it comes back', async ($, on) => {
  world(on, { brief: [LINE, '', LINE] })
  expect((await $.tool.call(AGENT as never)).context).toEqual([`${LINE} (guard mod)`])
  expect((await $.tool.call(AGENT as never)).context ?? []).toEqual([])
  expect((await $.tool.call(AGENT as never)).context).toEqual([`${LINE} (guard mod)`])
})

test("a subagent's own Agent call hears nothing", async ($, on) => {
  const { runs } = world(on)
  const result = await $.tool.call({ ...AGENT, agentId: 'a9' } as never)
  expect(runs).toEqual([])
  expect(result.context ?? []).toEqual([])
})

test('no agent folder: no command runs, nothing is added', async ($, on) => {
  const { runs } = world(on, { folder: false })
  const result = await $.tool.call(AGENT as never)
  expect(runs).toEqual([])
  expect(result.context ?? []).toEqual([])
})

// The script skips trees of other kinds.
test("only other trees in the folder: a plain Agent call runs no command, one asking for a worktree does", async ($, on) => {
  const { runs } = world(on, { entries: ['pi-helper', 'push-a'] })
  expect((await $.tool.call(AGENT as never)).context ?? []).toEqual([])
  expect(runs).toEqual([])
  expect((await $.tool.call({ ...AGENT, isolation: 'worktree' } as never)).context).toEqual([`${LINE} (guard mod)`])
  expect(runs.length).toBe(1)
})

// j232 (design D3): a workspace's agent trees sit in its inner repositories, so the workspace root may have no
// `.claude/worktrees`; its agreement's `Style: workspace` line sends the brief run there anyway (Python covers the repos).
const MARK = '<!-- /sessions agreement for: Robin -->'
test('a workspace root without an agent folder still runs the brief and tells its line', async ($, on) => {
  const { runs } = world(on, { folder: false, agreement: `${MARK}\nStyle: workspace\n# Working\n` })
  const result = await $.tool.call(AGENT as never)
  expect(runs.length).toBe(1)
  expect(runs[0].argv.slice(2)).toEqual(['worktrees', '--brief'])
  expect(runs[0].cwd).toBe(ROOT)
  expect(result.context).toEqual([`${LINE} (guard mod)`])
})

test('a per-project agreement and no agent folder: no command runs', async ($, on) => {
  const { runs } = world(on, { folder: false, agreement: `${MARK}\n# Working\n` })
  const result = await $.tool.call(AGENT as never)
  expect(runs).toEqual([])
  expect(result.context ?? []).toEqual([])
})

test('nothing to say or a failing script adds nothing', async ($, on) => {
  world(on, { brief: '' })
  expect((await $.tool.call(AGENT as never)).context ?? []).toEqual([])
})

test('a script that cannot start fails open and the agent runs once', async ($, on) => {
  const { agents } = world(on, { runFails: true })
  const result = await $.tool.call(AGENT as never)
  expect(agents).toEqual(['build task 1'])
  expect(result.context ?? []).toEqual([])
})

test('a non-zero exit adds nothing', async ($, on) => {
  world(on, { exitCode: 2 })
  expect((await $.tool.call(AGENT as never)).context ?? []).toEqual([])
})

// j175 (2026-11-25, Claude Code 2.1.330): a VS Code session's folder is `c:/...`; Claude Code compares it with git's
// `C:/...` case-sensitively and refuses the worktree, leaving it locked.
const WIN = (path: string) => path.split('/').join(BACKSLASH)
const NAME = 'agent-a957d2489582118b0'
const refusal = (asked: string, resolved: string) =>
  `Refusing to use ${WIN(asked)} as an isolation worktree: git resolves its working tree to ${resolved} (a core.worktree ` +
  'redirect, or a checkout discovered above it), so commands run there would write outside the worktree. Remove the redirect, ' +
  "restore the worktree's own .git, or recreate the worktree, then retry."
const CASE_ONLY = refusal(`c:/Dev/App/.claude/worktrees/${NAME}`, `C:/Dev/App/.claude/worktrees/${NAME}`)

test('j175: a refusal that differs only in the drive letter case is explained, with the way out and the cleanup', () => {
  const hint = driveCaseHint(CASE_ONLY)
  expect(hint).toContain('only because the drive letter case differs (c: vs C:)')
  expect(hint).toContain('Run this agent without isolation')
  expect(hint).toContain(`git worktree unlock "c:/Dev/App/.claude/worktrees/${NAME}"`)
  expect(hint).toContain(`worktrees --clean ${NAME}`)
  expect(driveCaseHint(refusal(`c:/Dev/App/.claude/worktrees/${NAME}`, `C:/Dev/Other/.claude/worktrees/${NAME}`))).toBe('')
  for (const name of ['a";id;"', 'a$(id)', 'a`id`', '--all'])
    expect(driveCaseHint(refusal(`c:/Dev/App/${name}`, `C:/Dev/App/${name}`))).toBe('')
  expect(driveCaseHint('Agent finished.')).toBe('')
  expect(driveCaseHint(undefined)).toBe('')
})

test('j175: the refused Agent call carries the hint, before the worktree line', async ($, on) => {
  world(on, { answer: CASE_ONLY })
  const result = await $.tool.call(AGENT as never)
  expect(result.context?.length).toBe(2)
  expect(result.context?.[0]).toContain('only because the drive letter case differs')
  expect(result.context?.[1]).toBe(`${LINE} (guard mod)`)
})
