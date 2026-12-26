import { describe, expect, test } from 'claude-code/testing'
import { judgeCommand, type GuardFs, type Shell } from '../hooks/command.ts'
import { parse } from '../hooks/shell.ts'
import { toolFileRefusal, toolSearchRefusal, toolText, toolWords } from '../hooks/toolfiles.ts'
import { GROWTH_BOUND, growth, type Shape } from './growth.ts'
import cases from './toolfiles_cases.ts'

// G11. Made-up paths, judged as text: the fake disk answers nothing. tests/test_toolfiles.py runs the same cases on the
// Python guards and holds the two tables equal.
const absent = async (path: string): Promise<never> => {
  throw new Error(`ENOENT ${path}`)
}
const nothing: GuardFs = { exists: async () => false, stat: absent, read: absent }
const HOME = 'C:/Users/Robin'
const WORK = 'C:/Work/App'

// What the refusal says after the text it shows: `Codex login`, `Pi chat records`, `Gemini CLI search`.
const told = (wanted: string): string => {
  const [, tool = '', what = ''] = /^(.*?) (login|chat records|search)$/.exec(wanted) ?? []
  const text = what === 'search' ? toolSearchRefusal('', tool) : toolFileRefusal('', tool, what === 'login' ? 'login' : 'records')
  return text.slice(text.indexOf('``') + 2)
}

describe('G11: another tool\'s login and chat records', () => {
  test('each case is refused with its tool and kind, or runs', async () => {
    for (const [command, wanted, cwd, shell] of cases as [string, string | null, string?, Shell?][]) {
      const said = await judgeCommand(nothing, cwd ?? WORK, HOME, command, shell ?? 'bash', () => {})
      if (wanted === null) expect([command, said]).toEqual([command, null])
      else expect([command, said?.startsWith('guard G11: ') && said.endsWith(told(wanted))]).toEqual([command, true])
    }
  })
})

const where = { cwd: WORK, home: HOME }
const judged = (command: string) => toolText(command, HOME, WORK) ?? toolWords(parse(command, 'bash', where), command)
const RUNS: [string, Shape][] = [
  ['a folder run', size => 'cat ' + '~/.codex/'.repeat(12800 * size)],
  ['a glob run', size => 'cat ~/.codex/' + '*?'.repeat(40000 * size) + 'x'],
  ['pieces that could join', size => 'cat $CODEX_HOME ' + Array.from({ length: 8000 * size }, (_, at) => `a${at}/auth.json `).join('')],
  ['a walk of cds inside a folder', size => 'cd ~/.codex; ' + 'cd a; show b; '.repeat(1600 * size)],
]
describe('G11: a long command is judged in linear time', () => {
  for (const [label, shape] of RUNS) {
    test(label, async () => expect(await growth(shape, judged)).toBeLessThan(GROWTH_BOUND))
  }
})
