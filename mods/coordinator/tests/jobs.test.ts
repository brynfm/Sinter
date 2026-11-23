import { expect, test } from 'claude-code/testing'
import { answered, commandEvent, committedJob, compileGates, factEvent, finishReachedAt, skillName, toolEvent, withResult } from '../hooks/jobs.ts'

test('a skill or command is named without its plugin', () => {
  expect(skillName('superpowers:writing-plans')).toBe('writing-plans')
  expect(skillName('brainstorming')).toBe('brainstorming')
})

test("a subagent's call is never an event", () => {
  expect(toolEvent({ tool: 'Skill', skill: 'brainstorming', agentId: 'a1' }, [])).toBe(null)
  expect(toolEvent({ tool: 'Bash', command: 'task-start plan.md 1', agentId: 'a1' }, [])).toBe(null)
})

test('a mapped skill is an event; another skill or tool is not', () => {
  expect(toolEvent({ tool: 'Skill', skill: 'superpowers:requesting-code-review' }, [])).toEqual({
    kind: 'skill', skill: 'superpowers:requesting-code-review', args: '',
  })
  expect(toolEvent({ tool: 'Skill', skill: 'frontend-design:frontend-design' }, [])).toBe(null)
  expect(toolEvent({ tool: 'Read', file_path: 'task-start' } as never, [])).toBe(null)
})

test('a typed command is the same event as the Skill call; one a plugin ran is none', () => {
  const event = { kind: 'skill', skill: 'superpowers:brainstorming', args: 'x' }
  expect(commandEvent({ command: 'superpowers:brainstorming', args: 'x', origin: { kind: 'composer' } })).toEqual(event)
  expect(toolEvent({ tool: 'Skill', skill: 'superpowers:brainstorming', args: 'x' }, [])).toEqual(event)
  expect(commandEvent({ command: 'superpowers:brainstorming', args: 'x', origin: { kind: 'plugin' } })).toBe(null)
  expect(commandEvent({ command: 'compact', args: '', origin: { kind: 'composer' } })).toBe(null)
  expect(commandEvent({ command: 'superpowers:brainstorming', args: 'x' })).toEqual(event) // no origin: not a plugin's (R16)
})

test('a shell command is an event when it names a plan script or meets a gate pattern', () => {
  const { gates } = compileGates(['Scripts[\\\\/]netcheck\\.ps1\\b'])
  expect(toolEvent({ tool: 'Bash', command: 'git status' }, gates)).toBe(null)
  expect(toolEvent({ tool: 'Bash', command: 'bash x/task-done p.md 3 b -- t' }, gates)).toEqual({
    kind: 'shell', command: 'bash x/task-done p.md 3 b -- t',
  })
  expect(toolEvent({ tool: 'PowerShell', command: 'Scripts\\netcheck.ps1' }, gates)).toEqual({
    kind: 'shell', command: 'Scripts\\netcheck.ps1',
  })
})

test('a gate pattern JavaScript cannot read is named and left out', () => {
  const { gates, bad } = compileGates(['ok\\b', '(?P<x>a)', 7])
  expect(gates.length).toBe(1)
  expect(bad).toEqual(['(?P<x>a)'])
})

test('a call is answered unless refused or failed', () => {
  expect(answered({})).toBe(true)
  expect(answered({ deny: 'no' })).toBe(false)
  expect(answered({ isError: true })).toBe(false)
})

test("task-done's event carries the last 2 KB of its answer; another shell event none", () => {
  const long = `${'x'.repeat(3000)}\nledger: Task 3: complete`
  const done = withResult({ kind: 'shell', command: 'task-done p.md 3 b -- t' }, long)
  expect(done.kind === 'shell' && done.resultText?.length).toBe(2048)
  expect(done.kind === 'shell' && done.resultText?.endsWith('ledger: Task 3: complete')).toBe(true)
  expect(withResult({ kind: 'shell', command: 'task-start p.md 3' }, long)).toEqual({ kind: 'shell', command: 'task-start p.md 3' })
})

test("a fact command is a facts-only event, a subagent's or a failed one too; one denied or another command none", () => {
  expect(factEvent({ tool: 'Bash', command: 'git commit -m x', agentId: 'a1' }, {})).toEqual({
    kind: 'shell', command: 'git commit -m x', factsOnly: true,
  })
  expect(factEvent({ tool: 'PowerShell', command: 'python testing.py run --since b' }, { isError: true })).toEqual({
    kind: 'shell', command: 'python testing.py run --since b', factsOnly: true,
  })
  expect(factEvent({ tool: 'Bash', command: 'git push origin main' }, { deny: 'no' })).toBe(null)
  expect(factEvent({ tool: 'Bash', command: 'git status' }, {})).toBe(null)
  expect(factEvent({ tool: 'Read', command: 'git commit' } as never, {})).toBe(null)
})

test("a fact command's event carries its answer's head and tail: a commit line comes first, a total line last", () => {
  const long = `[main 1a2b3c4] x\n${'y'.repeat(20_000)}\ntotal 1.0 s: 1 pass, 0 reused; flags: none`
  const event = withResult({ kind: 'shell', command: 'git commit -m x && python testing.py run', factsOnly: true }, long)
  expect(event.kind === 'shell' && event.resultText?.startsWith('[main 1a2b3c4] x')).toBe(true)
  expect(event.kind === 'shell' && event.resultText?.endsWith('flags: none')).toBe(true)
  expect(event.kind === 'shell' && (event.resultText?.length ?? 0) <= 8193).toBe(true)
})

test('only git commit or push and testing.py run as commands are fact commands', () => {
  for (const command of ['git -C repo commit -m x', 'cd x && git push origin main', 'python skills/testing/skill/testing.py run --since b > f 2>&1',
    'git add a; git commit -F msg.txt'])
    expect(factEvent({ tool: 'Bash', command }, {})).not.toBe(null)
  for (const command of ['cat .git/hooks/commit-msg', 'git status; cat commit.md', 'python testing.py status --json', 'grep testing.py run.md',
    'git log --grep push'])
    expect(factEvent({ tool: 'Bash', command }, {})).toBe(null)
})

test("a fact command's event carries when the call started; another event none", () => {
  const event = withResult({ kind: 'shell', command: 'python testing.py run', factsOnly: true }, '', 1_700_000_000_000)
  expect(event.kind === 'shell' && event.startedAt).toBe(1_700_000_000_000)
  expect(withResult({ kind: 'shell', command: 'task-start p.md 3' }, '', 5)).toEqual({ kind: 'shell', command: 'task-start p.md 3' })
})

test("the Monitor tool's command counts as a shell command (M8)", () => {
  const { gates } = compileGates(['Scripts[\\\\/]netcheck\\.ps1\\b'])
  expect(toolEvent({ tool: 'Monitor', command: 'bash x/task-done p.md 3 b -- t' }, [])).toEqual({ kind: 'shell', command: 'bash x/task-done p.md 3 b -- t' })
  expect(toolEvent({ tool: 'Monitor', command: 'git status' }, gates)).toBe(null)
  expect(toolEvent({ tool: 'Monitor', command: 'Scripts\\netcheck.ps1' }, gates)).toEqual({ kind: 'shell', command: 'Scripts\\netcheck.ps1' })
  expect(factEvent({ tool: 'Monitor', command: 'git commit -m x' }, {})).toEqual({ kind: 'shell', command: 'git commit -m x', factsOnly: true })
  expect(factEvent({ tool: 'Monitor', command: 'git commit -m x' }, { deny: 'no' })).toBe(null)
})

test('a git commit whose subject ends (jN) names its hash and job; anything else none', () => {
  const answer = (line: string) => [line, ' 1 file changed'].join(String.fromCharCode(10))
  expect(committedJob('git commit -m "Fix (j7)"', answer('[main abc1234] Fix (j7)'))).toEqual({ hash: 'abc1234', job: 7 })
  expect(committedJob('git -C x commit -q -m "a (j12)"', answer('[main (root-commit) 0123abcd] a (j12)'))).toEqual({ hash: '0123abcd', job: 12 })
  expect(committedJob('git commit -m "Fix"', answer('[main abc1234] Fix'))).toBe(null)
  expect(committedJob('git commit -m "Fix (j7) more"', answer('[main abc1234] Fix (j7) more'))).toBe(null)
  expect(committedJob('git push', answer('[main abc1234] Fix (j7)'))).toBe(null)
  expect(committedJob('echo git commit', answer('[main abc1234] Fix (j7)'))).toBe(null)
  expect(committedJob('git commit -m "Fix (j7)"', 'nothing to commit, working tree clean')).toBe(null)
})

test("a job's finish: when it last reached review or gates and stayed; none while at another stage", () => {
  const row = (stage: string, at: string) => ({ stage, at, by: 'mod', note: '' })
  expect(finishReachedAt({ stage: 'gates', history: [row('build', '2026-10-13T18:00:00Z'), row('review', '2026-10-13T19:00:00Z'), row('gates', '2026-10-13T19:30:00Z')] }))
    .toBe(Date.parse('2026-10-13T19:00:00Z'))
  expect(finishReachedAt({ stage: 'review', history: [row('review', '2026-10-13T18:00:00Z'), row('build', '2026-10-13T18:30:00Z'), row('review', '2026-10-13T19:00:00Z')] }))
    .toBe(Date.parse('2026-10-13T19:00:00Z'))
  expect(finishReachedAt({ stage: 'build', history: [row('review', '2026-10-13T18:00:00Z'), row('build', '2026-10-13T18:30:00Z')] })).toBe(null)
})
