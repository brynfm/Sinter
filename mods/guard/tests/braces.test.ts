import { expect, test } from 'claude-code/testing'
import { braceSpellings, SPELLINGS_MAX } from '../hooks/braces.ts'

// j509 G3: spellings as bash 5.2 made them (probed with eval + printf, Git Bash, 2026-12-14).
test('braces.ts: spellings as bash 5.2 makes them', () => {
  const cases: [string, string[]][] = [
    ['x{a{b,c}}y', ['x{ab}y', 'x{ac}y']],
    ['{x{a..b}}y', ['{xa}y', '{xb}y']],
    ['a{b}c{d,e}', ['a{b}cd', 'a{b}ce']],
    ['{a,b}{c', ['a{c', 'b{c']],
    ['{a,b}}', ['a}', 'b}']],
    ['{{a,b}', ['{a', '{b']],
    ['{a..c}{1..2}', ['a1', 'a2', 'b1', 'b2', 'c1', 'c2']],
    ['{a,{b,c}}', ['a', 'b', 'c']],
    ['{a..e..2}', ['a', 'c', 'e']],
    ['{01..3}', ['01', '02', '03']],
    ['{-2..1}', ['-2', '-1', '0', '1']],
    ['{1..3..-1}', ['1', '2', '3']],
    ['{3..1}', ['3', '2', '1']],
    ['{}', ['{}']],
    ['x{}y{a,b}', ['x{}ya', 'x{}yb']],
    ['${x}{a,b}', ['${x}a', '${x}b']],
    ['{a..b', ['{a..b']],
    ['./{data,{x,y}}/salary.xlsx', ['./data/salary.xlsx', './x/salary.xlsx', './y/salary.xlsx']],
    ['plain', ['plain']],
  ]
  for (const [word, spellings] of cases) expect([word, braceSpellings(word, 10_000)]).toEqual([word, spellings])
})

test('braces.ts: past a bound -> null', () => {
  expect(braceSpellings('{a,b}'.repeat(10), 1_000_000)?.length).toBe(SPELLINGS_MAX)
  expect(braceSpellings('{a,b}'.repeat(11), 1_000_000)).toBeNull()
  expect(braceSpellings('{1..1025}', 1_000_000)).toBeNull()
  expect(braceSpellings('{1..99999999999999999999}', 1_000_000)).toBeNull()
  expect(braceSpellings('{a,b}/salary.xlsx', 20)).toBeNull()
  expect(braceSpellings(`${'{a,'.repeat(100)}b${'}'.repeat(100)}`, 1_000_000)).toBeNull()
})
