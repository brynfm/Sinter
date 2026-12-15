// A broad direct pytest run in a project with a test map is refused and sent to the runner (testing.py): the runner
// reuses passes, records, and lets one heavy run at a time on the machine; a direct run skips all three. Up to
// NAMED_FILES files, `::`, `-k` and the like stay: red-green work on a few tests. No parse of another runner's
// command reaches here (testing.py starts pytest itself). Fails open: a preference, not a safety rule.
import type { EngineInterface, Register } from 'claude-code'
import { cmdName, parse, SHELL_TOOLS, type Command } from './shell.ts'
import { absolute } from './command.ts'

export const NAMED_FILES = 3
// pytest options whose value is the next word.
const VALUED = new Set(['-c', '-m', '-n', '-o', '-p', '-W', '--basetemp', '--deselect', '--dist', '--ignore',
  '--ignore-glob', '--junitxml', '--maxfail', '--rootdir', '--tb', '--timeout', '--durations', '--cov'])
const NARROW = /^(-k.*|--co|--collect-only|--lf|--last-failed|--version|-h|--help|--fixtures|--markers)$/

// The words after `pytest`, or null: not a pytest run.
const pytestWords = (argv: string[]): string[] | null => {
  const head = cmdName(argv[0] ?? '')
  if (head === 'pytest' || head === 'py.test') return argv.slice(1)
  if (/^(python[0-9.]*w?|py)$/.test(head)) {
    const at = argv.findIndex((word, index) => word === '-m' && argv[index + 1] === 'pytest')
    return at < 0 ? null : argv.slice(at + 2)
  }
  if ((head === 'uv' || head === 'poetry') && argv[1] === 'run') return pytestWords(argv.slice(2))
  return null
}

export const broadPytest = (argv: string[]): boolean => {
  const words = pytestWords(argv)
  if (words === null) return false
  const named: string[] = []
  for (let at = 0; at < words.length; at++) {
    const word = words[at] as string
    if (NARROW.test(word) || word.includes('::')) return false
    if (VALUED.has(word)) at++
    else if (!word.startsWith('-') && !/^[0-9]*[<>]/.test(word)) named.push(word)
    else if (/^[0-9]*>>?$/.test(word)) at++ // a redirect's target
  }
  return named.length === 0 || named.length > NAMED_FILES || named.some(word => !/\.py$/.test(word))
}

export const refusal = (): string =>
  'guard: a broad pytest run goes through the test runner, which reuses passed runs, records them and waits for a ' +
  'free machine. Run `python ~/.claude/skills/testing/testing.py run --since <BASE>` (what your change affects) or ' +
  '`... run --target <name>` (names in .claude/tests.json). Direct pytest stays for up to ' +
  `${NAMED_FILES} named test files, \`file::test\` or \`-k\`.`

// Is `dir`, or a folder above it, a project whose test map runs pytest?
const mapped = async ($: EngineInterface, dir: string): Promise<boolean> => {
  let folder = dir.replace(/[\\/]+$/, '')
  while (folder) {
    const text = await $.fs.read(`${folder}/.claude/tests.json`).catch(() => null)
    if (typeof text === 'string') return text.includes('"pytest"')
    const up = folder.replace(/[\\/][^\\/]*$/, '')
    if (up === folder) return false
    folder = up
  }
  return false
}

const judge = async ($: EngineInterface, command: string, commands: Command[]): Promise<string | null> => {
  for (const one of commands) {
    if (one.dir !== null && broadPytest(one.argv) && (await mapped($, one.dir))) return refusal()
  }
  return null
}

export const registerBroadTests = (on: Parameters<Register>[0]) => {
  for (const { tool, shells } of SHELL_TOOLS) {
    on('tool.call', { tool }, async ($, e, next) => {
      const command = (e as { command?: unknown }).command
      if (typeof command !== 'string' || !command.includes('pytest')) return next(e)
      const raw = await $.session.cwd().catch(() => null)
      const cwd = raw ? (absolute(raw) ?? null) : null
      for (const shell of shells) {
        const parsed = parse(command, shell, { cwd })
        if (parsed.uncertain) continue
        const deny = await judge($, command, parsed.commands)
        if (deny) return { deny }
      }
      return next(e)
    }).catch(($, e, next) => next(e))
  }
}
