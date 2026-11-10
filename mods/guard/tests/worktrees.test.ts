import type { On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

// A project with agent worktrees: the Agent tool answers, and `sessions.py worktrees --brief` prints `brief` (a list:
// one per run, in turn). `runs` lists each command the guard ran, `agents` each Agent call that reached the tool.
type World = { folder?: boolean; brief?: string | string[]; exitCode?: number; runFails?: boolean }

// A Windows-style path is relative on a POSIX engine (the fs hook would see it under the mod's folder), so the fixtures take the
// host's own absolute spelling: `C:/Dev/...` beside Windows, `/dev/...` elsewhere.
const IS_POSIX_HOST = !/^file:\/\/\/[A-Za-z]:/.test(import.meta.url)
const BACKSLASH = String.fromCharCode(92)
const SEP = IS_POSIX_HOST ? '/' : BACKSLASH
const ROOT = IS_POSIX_HOST ? '/dev/RustApp' : 'C:/Dev/RustApp'
const ROBIN_HOME = IS_POSIX_HOST ? '/users/Robin' : 'C:/Users/Robin'

const LINE = 'Agent worktrees here: 3 (2 removable now). Once ...: python sessions.py worktrees --clean'

const world = (on: On, { folder = true, brief = LINE, exitCode = 0, runFails = false }: World = {}) => {
  const runs: { argv: readonly string[]; cwd?: string }[] = []
  const agents: string[] = []
  const briefs = Array.isArray(brief) ? [...brief] : null
  mock.env(on, { USERPROFILE: ROBIN_HOME.split('/').join(SEP), OS: 'Windows_NT' })
  on('session.root', () => ({ value: ROOT.split('/').join(SEP) }))
  on('fs.exists', ($, e) => ({ value: folder && e.path.split(BACKSLASH).join('/') === `${ROOT}/.claude/worktrees` }))
  on('process.run', ($, e) => {
    runs.push({ argv: e.argv, cwd: e.init?.cwd })
    if (runFails) return { deny: 'cannot start' }
    const text = briefs ? (briefs.shift() ?? '') : brief
    return { value: { exitCode, stdout: text + '\n', stderr: '' } as never }
  })
  on('tool.call', { tool: 'Agent' }, ($, e) => {
    agents.push((e as { description: string }).description)
    return { result: { agentId: 'a1' } as never }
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
