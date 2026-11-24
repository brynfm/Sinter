import { expect, test } from 'claude-code/testing'
import { CRASHED, CRASHES_BEFORE_OPEN, crashStreak, crashStreaks, shellCatch } from '../hooks/crash.ts'
import { parse } from '../hooks/shell.ts'
import { gitDirs, hookSkippingPushes, judge } from '../hooks/rules.ts'

test('a command the check failed on is refused', () => {
  expect(crashStreak().failed('git status')).toBe(CRASHED)
})

test('after CRASHES_BEFORE_OPEN different commands fail in a row the guard opens, so it never locks the shell out', () => {
  const streak = crashStreak()
  for (let crash = 1; crash < CRASHES_BEFORE_OPEN; crash++) expect(streak.failed(`command ${crash}`)).toBe(CRASHED)
  expect(streak.failed('one more')).toBeNull()
  expect(streak.failed('and another')).toBeNull()
})

test('retrying the same command never counts twice, so a retry cannot beat the refusal', () => {
  const streak = crashStreak()
  for (let retry = 0; retry < CRASHES_BEFORE_OPEN + 2; retry++) expect(streak.failed('same text')).toBe(CRASHED)
})

test('a whole dispatch judged without a failure ends the streak', () => {
  const streak = crashStreak()
  for (let crash = 1; crash < CRASHES_BEFORE_OPEN; crash++) streak.failed(`command ${crash}`)
  streak.judged()
  expect(streak.failed('next')).toBe(CRASHED)
})

test('each tool keeps its own streak: commands judged on one tool never keep refusing on another', () => {
  const streaks = crashStreaks()
  for (let crash = 1; crash < CRASHES_BEFORE_OPEN; crash++) streaks('PowerShell').failed(`ps ${crash}`)
  streaks('Bash').judged()
  expect(streaks('PowerShell').failed('ps last')).toBeNull()
  expect(streaks('Bash').failed('bash one')).toBe(CRASHED)
})

test('the refusal says what happened and what to do', () => {
  for (const words of ['guard', 'guard-errors.log', 'simpler', 'Do not retry it unchanged']) expect(CRASHED).toContain(words)
})

// shellCatch: the `.catch` of a shell tool's hook, driven with a stand-in `next` (register.ts logs before it).
const failedNext = (called = false) => Object.assign((input: { command: string }) => `ran ${input.command}`, { called })

test('a throw or a timeout in the hook refuses the command', () => {
  expect(shellCatch('Bash', crashStreaks(), { command: 'git add x' }, failedNext())).toEqual({ deny: CRASHED })
})

test('an input with no command, even none at all, is still refused, never a crash of the catch itself', () => {
  for (const input of [null, undefined, {}, { command: 5 }]) {
    expect(shellCatch('Bash', crashStreaks(), input, failedNext())).toEqual({ deny: CRASHED })
  }
})

test('once the tool was reached nothing is refused after the fact', () => {
  expect(shellCatch('Bash', crashStreaks(), { command: 'git add x' }, failedNext(true))).toBe('ran git add x')
})

test('the hook path opens after CRASHES_BEFORE_OPEN different commands, like the check path', () => {
  const streaks = crashStreaks()
  for (let crash = 1; crash < CRASHES_BEFORE_OPEN; crash++) {
    expect(shellCatch('Bash', streaks, { command: `c${crash}` }, failedNext())).toEqual({ deny: CRASHED })
  }
  expect(shellCatch('Bash', streaks, { command: 'last' }, failedNext())).toBe('ran last')
})

// A failure refuses the command, so the pure check must not crash on odd text: random shell soup, fixed seed, both
// answers to "set up for /sessions" and every path kind. j112 ran 240,000 of these and found none.
test('random shell text never crashes the parse or the rules', () => {
  const backslash = String.fromCharCode(92)
  const parts = ['git', 'add', 'commit', '-m', 'x', '--', '.', '-A', 'python', 'reset', '--hard', 'push', '--no-verify',
    '-C', '"', "'", '$(', ')', '`', '(', '{', '}', ';', '&&', '||', '|', '>', '<', backslash, '\n', 'cd', '/c/Dev',
    `C:${backslash}Dev`, '..', '*', '$HOME', '~', 'find', '/', '-c', "@'", "'@", '<<EOF', 'EOF', '#', 'x=1', 'env',
    'checkout', 'restore', 'clean', '-fdx', '%', '^', ',', '${', '"$(', 'bash -c', 'pwsh -c', 'cmd /c', '&', '\t']
  const kinds = ['dir', 'file', undefined] as const
  let seed = 7
  const pick = () => {
    seed = (seed * 1103515245 + 12345) % 2147483648
    return seed
  }
  for (let round = 0; round < 3000; round++) {
    let text = ''
    for (let word = pick() % 30; word >= 0; word--) text += parts[pick() % parts.length] + (pick() % 3 ? ' ' : '')
    const sessions = pick() % 2 === 0
    const kind = kinds[pick() % kinds.length]
    for (const shell of ['bash', 'powershell'] as const) {
      const parsed = parse(text, shell, { cwd: 'C:/Dev/Acme', home: 'C:/Users/Robin' })
      gitDirs(parsed)
      hookSkippingPushes(parsed)
      judge(parsed, () => sessions, () => kind)
    }
  }
})

// The engine's HookBudget.ms per dispatch (mods/docs/2026-10-13-mods-design.md): past it the hook times out and the
// command is refused unjudged (crash.ts).
const HOOK_BUDGET_MS = 10_000
// Half the budget: still far inside it; a shared CI runner's slow wall clock (linux, 2036 ms against the old 2000) passes.
const JUDGE_BOUND_MS = HOOK_BUDGET_MS / 2

test('a long command is judged quickly, far inside the hook budget', () => {
  const long = Array.from({ length: 2000 }, (_, at) => `git add f${at}.txt && cd d${at} || echo "$(pwd)"`).join('; ')
  const started = performance.now()
  for (const shell of ['bash', 'powershell'] as const) judge(parse(long, shell, { cwd: 'C:/Dev/Acme' }), () => true)
  expect(performance.now() - started).toBeLessThan(JUDGE_BOUND_MS)
})
