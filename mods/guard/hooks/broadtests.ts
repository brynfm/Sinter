// A broad direct pytest run in a project with a test map is refused and sent to the runner (testing.py): the runner
// reuses passes, records, and lets one heavy run at a time on the machine; a direct run skips all three. Up to
// NAMED_FILES files, `::`, `-k` and the like stay: red-green work on a few tests. No parse of another runner's
// command reaches here (testing.py starts pytest itself). Fails open: a preference, not a safety rule.
import type { EngineInterface, Register } from 'claude-code'
import { cmdName, parse, SHELL_TOOLS, type Command } from './shell.ts'
import { absolute } from './command.ts'

export const NAMED_FILES = 3
// pytest options whose value is the next word; short ones also end a bundle (`-qn 4`).
const VALUED = new Set(['-c', '-m', '-n', '-o', '-p', '-r', '-W', '--basetemp', '--capture', '--color', '--confcutdir',
  '--cov', '--cov-report', '--deselect', '--dist', '--durations', '--ignore', '--ignore-glob', '--import-mode',
  '--junit-prefix', '--junitxml', '--log-cli-level', '--log-file', '--log-format', '--log-level', '--maxfail',
  '--maxprocesses', '--numprocesses', '--override-ini', '--pythonwarnings', '--rootdir', '--tb', '--timeout',
  '--tx', '--verbosity'])
const BUNDLE_VALUED = /^-[A-Za-z]+[cmnoprW]$/
// `-k` (bundled too) picks tests; the rest run none, or only what failed last.
const NARROW = /^(-[A-Za-z]*k.*|--co|--collect-only|--collectonly|--lf|--last-failed|-V|--version|-h|--help|--fixtures|--markers|--setup-plan|--setup-only|--cache-show.*)$/

// The words after `pytest`, or null: not a pytest run.
const pytestWords = (argv: string[]): string[] | null => {
  const head = cmdName(argv[0] ?? '')
  if (head === 'pytest' || head === 'py.test') return argv.slice(1)
  if (/^(python[0-9.]*w?|py|coverage)$/.test(head)) {
    for (let at = 1; at < argv.length; at++) {
      const word = argv[at] as string
      if (/^-[A-Za-z]*mpytest$/.test(word)) return argv.slice(at + 1)
      if (/^-[A-Za-z]*m$/.test(word) && argv[at + 1] === 'pytest') return argv.slice(at + 2)
    }
    return null
  }
  if (head === 'uvx') return pytestWords(argv.slice(1))
  if ((head === 'uv' || head === 'poetry') && argv[1] === 'run') return pytestWords(argv.slice(2))
  return null
}

// The paths a broad run names ([] : none, it runs from its own folder), or null: not broad. A word held in a variable
// cannot be read: not judged. A wildcard is broad: the shell may expand it to a whole folder.
export const broadPytest = (argv: string[]): string[] | null => {
  const words = pytestWords(argv)
  if (words === null) return null
  const named: string[] = []
  for (let at = 0; at < words.length; at++) {
    const word = words[at] as string
    if (NARROW.test(word) || word.includes('::') || word.includes('$')) return null
    if (VALUED.has(word) || BUNDLE_VALUED.test(word)) at++
    else if (/^[0-9]*>>?$/.test(word)) at++ // a redirect's target
    else if (!word.startsWith('-') && !/^[0-9]*[<>]/.test(word)) named.push(word)
  }
  const files = named.length > 0 && named.length <= NAMED_FILES && named.every(word => /\.py$/.test(word) && !/[*?[]/.test(word))
  return files ? null : named
}

export const refusal = (): string =>
  'guard: a broad pytest run goes through the test runner, which reuses passed runs, records them and waits for a ' +
  'free machine. Run `python "$HOME/.claude/skills/testing/testing.py" run --since <BASE>` (what your change ' +
  'affects), `... run --target <name>` or `... run --one <target> <test>` (names in .claude/tests.json). Direct pytest stays for up to ' +
  `${NAMED_FILES} named test files, \`file::test\` or \`-k\`.`

// Is `dir`, or a folder above it up to its repository's root, a project whose test map runs pytest?
const mapped = async ($: EngineInterface, dir: string): Promise<boolean> => {
  let folder = dir.replace(/[\\/]+$/, '')
  while (folder) {
    const text = await $.fs.read(`${folder}/.claude/tests.json`).catch(() => null)
    if (typeof text === 'string') return text.includes('"pytest"')
    if (await $.fs.exists(`${folder}/.git`).catch(() => false)) return false
    const up = folder.replace(/[\\/][^\\/]*$/, '')
    if (up === folder) return false
    folder = up
  }
  return false
}

// The folder asked about: what pytest is pointed at; nothing named, the command's own.
const judge = async ($: EngineInterface, commands: Command[]): Promise<string | null> => {
  for (const one of commands) {
    const named = broadPytest(one.argv)
    if (named === null || one.dir === null) continue
    const folders = named.length === 0 ? [one.dir] : named.map(word => absolute(word) ?? `${one.dir}/${word}`)
    for (const folder of folders) if (await mapped($, folder)) return refusal()
  }
  return null
}

export const registerBroadTests = (on: Parameters<Register>[0]) => {
  for (const { tool, shells } of SHELL_TOOLS) {
    on('tool.call', { tool }, async ($, e, next) => {
      const command = (e as { command?: unknown }).command
      if (typeof command !== 'string' || !/pytest|py\.test/.test(command)) return next(e)
      const raw = await $.session.cwd().catch(() => null)
      const cwd = raw ? (absolute(raw) ?? null) : null
      for (const shell of shells) {
        const parsed = parse(command, shell, { cwd })
        if (parsed.uncertain) continue
        const deny = await judge($, parsed.commands)
        if (deny) return { deny }
      }
      return next(e)
    }).catch(($, e, next) => next(e))
  }
}
