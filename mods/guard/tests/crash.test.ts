import { expect, test } from 'claude-code/testing'
import { CRASHED, CRASHES_BEFORE_OPEN, crashStreak } from '../hooks/crash.ts'
import { parse } from '../hooks/shell.ts'
import { gitDirs, hookSkippingPushes, judge } from '../hooks/rules.ts'

// A crash now refuses the command (crash.ts), so the pure check must not crash on odd text: random shell soup, fixed
// seed. j112 ran 240,000 of these and found none.
test('random shell text never crashes the parse or the rules', () => {
  const backslash = String.fromCharCode(92)
  const parts = ['git', 'add', 'commit', '-m', 'x', '--', '.', '-A', 'python', 'reset', '--hard', 'push', '--no-verify',
    '-C', '"', "'", '$(', ')', '`', '(', '{', '}', ';', '&&', '||', '|', '>', '<', backslash, '\n', 'cd', '/c/Dev',
    `C:${backslash}Dev`, '..', '*', '$HOME', '~', 'find', '/', '-c', "@'", "'@", '<<EOF', 'EOF', '#', 'x=1', 'env',
    'checkout', 'restore', 'clean', '-fdx', '%', '^', ',', '${', '"$(', 'bash -c', 'pwsh -c', 'cmd /c', '&', '\t']
  let seed = 7
  const pick = () => {
    seed = (seed * 1103515245 + 12345) % 2147483648
    return seed
  }
  for (let round = 0; round < 3000; round++) {
    let text = ''
    for (let word = pick() % 30; word >= 0; word--) text += parts[pick() % parts.length] + (pick() % 3 ? ' ' : '')
    for (const shell of ['bash', 'powershell'] as const) {
      const parsed = parse(text, shell, { cwd: 'C:/Dev/Acme', home: 'C:/Users/Robin' })
      gitDirs(parsed)
      hookSkippingPushes(parsed)
      judge(parsed, () => true, () => 'dir')
    }
  }
})

test('a check that throws refuses the command it could not judge', () => {
  const streak = crashStreak()
  expect(streak.failed('throw')).toBe(CRASHED)
})

test('a timeout lets the command through: a slow disk is not a bad command', () => {
  const streak = crashStreak()
  expect(streak.failed('timeout')).toBeNull()
  expect(streak.failed('throw')).toBe(CRASHED) // a timeout does not count toward the streak
})

test('after CRASHES_BEFORE_OPEN throws in a row the guard opens, so a broken guard never locks the shell out', () => {
  const streak = crashStreak()
  for (let crash = 1; crash < CRASHES_BEFORE_OPEN; crash++) expect(streak.failed('throw')).toBe(CRASHED)
  expect(streak.failed('throw')).toBeNull()
  expect(streak.failed('throw')).toBeNull()
})

test('a command judged without a crash ends the streak', () => {
  const streak = crashStreak()
  for (let crash = 1; crash < CRASHES_BEFORE_OPEN; crash++) streak.failed('throw')
  streak.judged()
  expect(streak.failed('throw')).toBe(CRASHED)
})

test('the refusal says what happened and what to do', () => {
  expect(CRASHED).toContain('guard')
  expect(CRASHED).toContain('guard-errors.log')
  expect(CRASHED).toContain('simpler')
})
