// A broad direct pytest run in a project with a test map is refused and sent to the runner (testing.py): the runner
// reuses passes, records, and lets one heavy run at a time on the machine; a direct run skips all three. Up to
// NAMED_FILES files, `::`, `-k` and the like stay: red-green work on a few tests. No parse of another runner's
// command reaches here (testing.py starts pytest itself). Fails open: a preference, not a safety rule.
import type { EngineInterface, Register } from 'claude-code'
import { cmdName, parse, SHELL_TOOLS, type Command } from './shell.ts'
import { absolute } from './command.ts'
import { resolvePath } from './folders.ts'

export const NAMED_FILES = 3
// Options whose value is itself a path or a name a folder could have: skipped. Any other option's value needs no list:
// a word counts as a target only when it is a .py file, a wildcard path or a folder that is there.
const PATH_VALUED = new Set(['-c', '-o', '-p', '--basetemp', '--confcutdir', '--cov', '--deselect', '--html', '--ignore',
  '--ignore-glob', '--junit-xml', '--junitxml', '--log-file', '--rootdir'])
// `-k` (bundled too) picks tests; the rest run none, or only what failed last.
const NARROW = /^(-[qvxs]*k.*|--co|--collect-only|--collectonly|--lf|--last-failed|-V|--version|-h|--help|--fixtures|--markers|--setup-plan|--setup-only|--cache-show.*)$/
const WILD = /[*?[{]/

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

// The words that may name what pytest runs, or null: not pytest, or narrowed to single tests.
export const pytestTargets = (argv: string[]): string[] | null => {
  const words = pytestWords(argv)
  if (words === null) return null
  const found: string[] = []
  for (let at = 0; at < words.length; at++) {
    const word = words[at] as string
    if (NARROW.test(word) || word.includes('::')) return null
    if (PATH_VALUED.has(word) || /^[0-9]*>>?$/.test(word)) at++
    else if (!word.startsWith('-') && !/^[0-9]*[<>]/.test(word)) found.push(word)
  }
  return found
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

// The folders a broad run is pointed at, or null: not broad. A target that cannot be read (a variable, `~`, a path of
// another system) is not judged.
const broadFolders = async ($: EngineInterface, dir: string, words: string[]): Promise<string[] | null> => {
  const at = (word: string) => resolvePath(dir, word)
  const folders: string[] = []
  const files: string[] = []
  for (const word of words) {
    if (WILD.test(word) && /[\\/]|\.py|^test/.test(word)) {
      // The folder before the first wildcard part: a wildcard may stand for all of it.
      const parts = word.split(/[\\/]/)
      const head = parts.slice(0, parts.findIndex(part => WILD.test(part))).join('/')
      const folder = head.includes('$') ? null : at(head || '.')
      if (folder === null) return null
      folders.push(folder)
    } else if (word.includes('$') || word.startsWith('~')) {
      return null
    } else if (/\.py$/.test(word)) {
      const file = at(word)
      if (file === null) return null
      files.push(file)
    } else {
      const folder = at(word)
      if (folder !== null && (await $.fs.stat(folder).catch(() => null))?.kind === 'dir') folders.push(folder)
    }
  }
  if (folders.length === 0 && files.length === 0) return [dir] // nothing named: everything from here
  return folders.length > 0 || files.length > NAMED_FILES ? [...folders, ...files] : null
}

const judge = async ($: EngineInterface, commands: Command[]): Promise<string | null> => {
  for (const one of commands) {
    const words = pytestTargets(one.argv)
    if (words === null || one.dir === null) continue
    for (const folder of (await broadFolders($, one.dir, words)) ?? []) if (await mapped($, folder)) return refusal()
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
        // j591 net: Bash read both ways (shell.ts parse bash52), the reading before first
        for (const bash52 of shell === 'bash' ? [false, true] : [false]) {
          const reading = async () => {
            const parsed = parse(command, shell, { cwd }, bash52)
            return parsed.uncertain ? null : judge($, parsed.commands)
          }
          // RR-C1: a bash52 reading that throws is dropped; the other readings still judge
          const deny = bash52 ? await reading().catch(() => null) : await reading()
          if (deny) return { deny }
        }
      }
      return next(e)
    }).catch(($, e, next) => next(e))
  }
}
