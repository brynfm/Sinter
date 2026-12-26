// The guard's rules (design §4.2). G1, python with no program, G5, a search over a whole drive (drivesearch.ts),
// and G8, claude without an explicit non-Fable model, apply everywhere. G2-G4, the git rules, apply only in a project
// set up for /sessions, where several sessions share one working tree, never in a throwaway repository under the
// system temp folder (command.ts inScratchRepo). Pure: the caller says which directories
// belong to such a project (`sessionsAt`; undefined = not known, rules off) and what an absolute path is on disk
// (`kindOf`; undefined = not known or not there).

import { cmdName, resolvePath, type Command, type Parsed, type Shell } from './shell.ts'
import { driveSearch } from './drivesearch.ts'
import { privateIndex, readTreeRule, REF_SUBS, refRule, type IndexLine, type SharedHead } from './refs.ts'

export type SessionsAt = (dir: string) => boolean | undefined
export type KindOf = (path: string) => 'file' | 'dir' | 'other' | undefined
// j296 D1: git commands the owner typed in this window (gitKey), each lifts one G4 refusal; a match lands in `used`,
// which the caller consumes only once the whole call is allowed (judge runs several times per call).
export type OwnerTyped = { keys: ReadonlySet<string>; used: Set<string> }
// sharedHead (D3): the shared tree's HEAD for a folder (refs.ts SharedHead); absent = the ref rules off.
// sessions: how a chat starts the /sessions script on this machine; absent = not there.
export type JudgeExtra = { sharedHead?: (dir: string) => SharedHead; owner?: OwnerTyped; sessions?: string }

export const judge = (
  parsed: Parsed,
  sessionsAt: SessionsAt,
  kindOf: KindOf = () => undefined,
  extra: JudgeExtra = {},
): string | null => {
  // An uncertain parse is judged too: what was read is what the shell runs (shell.ts header).
  const lineEnv = new Map<string, string>() // G8: model variables set so far in this call, by name
  const lineIndex: IndexLine = { set: false } // D3: GIT_INDEX_FILE exported so far in this call
  for (const cmd of parsed.commands) {
    const tooWide = driveSearch(cmd, parsed.home)
    if (tooWide) return tooWide
    const env = modelEnv(cmd, lineEnv)
    const ownIndex = privateIndex(cmd, lineIndex)
    for (const name of commandNames(cmd.argv[0], cmd.shell)) {
      if (CLAUDE.test(name)) {
        const refused = headlessClaude(cmd, env)
        if (refused) return refused
        continue
      }
      if (PYTHON.test(name)) {
        const refused = python(name, cmd)
        if (refused) return refused
        continue
      }
      if (name !== 'git') continue
      // D-F1: a folder the command hides is judged as the session's; path questions keep it unknown, so only literal
      // sweeps (`-A`, `.`, no paths, `--hard`) refuse there. j668: the reading before first, then its expansion readings.
      for (const git of gitReadings(cmd, parsed.home)) {
        const gone = worktreeRemove(git, extra.sessions)
        if (gone && !extra.owner?.keys.has(gitKey(git))) return gone
        if (gone) extra.owner?.used.add(gitKey(git))
        const project = git.dir ?? parsed.fallbackDir
        if (project === null) continue
        // D3: refs are shared by every worktree, so the ref rules ask the shared tree, not the caller's worktree
        const refused = REF_SUBS.includes(git.sub)
          ? plumbing(git, extra.sharedHead?.(project), sessionsAt(project) === true)
          : sessionsAt(project) === true ? gitRule(git.sub, git.args, git.dir, kindOf, ownIndex) : null
        if (!refused) continue
        const key = gitKey(git)
        if (refused.startsWith('guard G4') && extra.owner?.keys.has(key)) {
          extra.owner.used.add(key)
          continue
        }
        const hidden = git.dir === null ? " (Directory not readable from the command: judged as this session's project.)" : ''
        return `${refused}${hidden} Another repository? Put \`cd <dir> &&\` or \`git -C <dir>\` in the same command.`
      }
    }
  }
  return null
}

// j667: a command word an expansion starts names what follows it (`$(true)python`, `${x}python` run python when it
// expands to nothing): the text after its last `)`, `}` or backtick, judged besides the name itself (only adds refusals).
// M4: only a word that starts with one (`x$(true)python` runs xpython). The git rules (gitDirs, G7) read it too.
// j668 RR-M2 (Bash only; PowerShell reads `${GIT:-git}` as a variable's name): also the name the word's text gives with
// its expansions empty (`git${x}`, `g${x}it`) or taking their defaults (`${GIT:-/usr/bin/git}`, `${1:-git}`), and the
// last word of a lookup bash runs as the command (`$(command -v git)`, `$(type -P git)`, backticks too).
export const commandNames = (word: string, shell: Shell = 'bash'): string[] => {
  const name = cmdName(word)
  const names = [name]
  if (name[0] === '$' || name[0] === '`') {
    const last = Math.max(name.lastIndexOf(')'), name.lastIndexOf('}'), name.lastIndexOf('`'))
    if (last >= 0) names.push(name.slice(last + 1))
  }
  if (shell !== 'bash' || !/[$`]/.test(word)) return names
  for (const text of [expansionText(word, false), expansionText(word, true), lookedUp(word)]) {
    const more = text ? cmdName(text) : ''
    if (more && !names.includes(more)) names.push(more)
  }
  return names
}

// j668 RR-M2: the last word of a word that is one whole `$(...)` or backtick lookup (`$(command -v -- git)` -> `git`).
const LOOKUP = /^(?:\$\(([^()`$]*)\)|`([^`$]*)`)$/
const lookedUp = (word: string): string => {
  const inner = LOOKUP.exec(word)
  if (!inner) return ''
  const words = (inner[1] ?? inner[2]).trim().split(/[ \t]+/)
  return words[words.length - 1].replace(/["']/g, '')
}

// j668 RR-M2: a word's text with its expansions empty (`stash${x}` -> `stash`, `--no-veri${x}fy` -> `--no-verify`), or
// (defaults) with each `${NAME:-word}` (`-`, `=`, `+`; `:` or not) giving its word, quotes dropped (one holding an
// expansion gives nothing). Expansions `$NAME`, `$1`, `$?` and the like, `${...}`, `$(...)`, backticks; one never closed
// drops the rest. Linear.
const DEFAULT_HEAD = /^\$\{(?:[A-Za-z_][A-Za-z0-9_]*|[0-9]+):?[-=+]/
const expansionText = (word: string, defaults: boolean): string => {
  let text = ''
  let i = 0
  while (i < word.length) {
    const c = word[i]
    const n = word[i + 1] ?? ''
    if (c === '`') {
      const end = word.indexOf('`', i + 1)
      i = end < 0 ? word.length : end + 1
    } else if (c === '$' && (n === '{' || n === '(')) {
      const close = n === '{' ? '}' : ')'
      let depth = 0
      let k = i + 1
      for (; k < word.length; k++) {
        if (word[k] === n) depth++
        else if (word[k] === close && --depth === 0) break
      }
      if (defaults && n === '{' && k < word.length) {
        const head = DEFAULT_HEAD.exec(word.slice(i, k))
        const value = head ? word.slice(i + head[0].length, k).replace(/["']/g, '') : ''
        if (!/[$`{}]/.test(value)) text += value
      }
      i = k + 1
    } else if (c === '$' && /[A-Za-z_]/.test(n)) {
      i += 2
      while (i < word.length && /[A-Za-z0-9_]/.test(word[i])) i++
    } else if (c === '$' && /[0-9@*#?$!-]/.test(n)) i += 2
    else {
      text += c
      i++
    }
  }
  return text
}

// j668 RR-M2: a git command read as git runs it: the reading before, then (when a word holds an expansion) each word as
// its expansion text (empty expansions; Bash: their defaults too). A word that is only expansions keeps its own text
// among the arguments (`git add "$f"` stays a path) and is skipped where the subcommand stands (`git ${x} add -A` ->
// `git add -A`). Only adds refusals: the reading before is judged first.
const gitReadings = (cmd: Command, home?: string): Git[] => {
  const first = splitGit(cmd, home)
  const readings = first === null ? [] : [first]
  if (!cmd.argv.some(word => /[$`]/.test(word))) return readings
  for (const defaults of cmd.shell === 'bash' ? [false, true] : [false]) {
    const argv = cmd.argv.map((word, i) => {
      if (i === 0 || !/[$`]/.test(word)) return word
      const text = expansionText(word, defaults)
      // a folder then an expansion (`./$f`, `src/$f`, `.\$f`) names a file in it: kept as written (j668 R1 I1)
      return text === '' || /[\\/]$/.test(text) ? word : text
    })
    const empty = (word: string) => /[$`]/.test(word) && expansionText(word, defaults) === ''
    const git = splitGit({ ...cmd, argv }, home, empty)
    if (git !== null && !readings.some(seen => sameGit(seen, git))) readings.push(git)
  }
  return readings
}
const sameGit = (a: Git, b: Git) =>
  a.dir === b.dir && a.sub === b.sub && a.args.join('\0') === b.args.join('\0') && a.configs.join('\0') === b.configs.join('\0')

// The directories the call's git commands run in, each once; one the command hides is the session's (D-F1).
export const gitDirs = (parsed: Parsed): string[] => {
  const dirs: string[] = []
  for (const cmd of parsed.commands) {
    if (!commandNames(cmd.argv[0], cmd.shell).includes('git')) continue
    for (const git of gitReadings(cmd, parsed.home)) {
      const dir = git.dir ?? parsed.fallbackDir
      if (dir && !dirs.includes(dir)) dirs.push(dir)
    }
  }
  return dirs
}

// Whether one of the commands before a `cd` to `dir`, which is not there, may make that folder: then what follows runs
// in it. Commands that make no folder of a name among their words:
const MAKES_NONE = new Set(['cd', 'chdir', 'sl', 'set-location', 'pushd', 'push-location', 'popd', 'pop-location', 'echo',
  'printf', 'write-host', 'write-output', 'ls', 'dir', 'test', '[', '[[', 'test-path', 'rm', 'rmdir', 'rd', 'del', 'remove-item',
  'cat', 'head', 'tail', 'grep', 'rg', 'sed', 'wc', 'export', 'get-content', 'get-childitem', 'select-string'])
const GIT_MAKES = new Set(['clone', 'init', 'submodule', 'worktree add'])
// Folders of any name: `tar` and `7z` only when they unpack.
const unpacks = (name: string, a: readonly string[]): boolean =>
  name === 'unzip' || name === 'expand-archive' || (name === '7z' && /^[xe]$/i.test(a[1] ?? '')) ||
  (name === 'tar' && (/^[a-z]*x/.test(a[1] ?? '') || a.some(word => /^(-[a-z]*x|--(extract|get)$)/.test(word))))
const holdsName = (word: string, name: string): boolean => {
  for (let at = word.indexOf(name); at >= 0; at = word.indexOf(name, at + 1))
    if (!/[\p{L}\p{N}]/u.test((word[at - 1] ?? '') + (word[at + name.length] ?? ''))) return true
  return false
}
export const mayMake = (before: readonly Command[], dir: string, home: string | undefined): boolean => {
  const last = dir.slice(dir.lastIndexOf('/') + 1).toLowerCase()
  return before.some(cmd => {
    const name = cmdName(cmd.argv[0])
    if (unpacks(name, cmd.argv)) return true
    if (last === '' || MAKES_NONE.has(name) || !cmd.argv.slice(1).some(word => holdsName(word.toLowerCase(), last))) return false
    if (name !== 'git') return true
    const git = splitGit(cmd, home)
    return git !== null && (GIT_MAKES.has(git.sub) || GIT_MAKES.has(`${git.sub} ${git.args[0]}`))
  })
}

// D3: the directories of the call's ref commands (refs.ts REF_SUBS), each once: where the shared HEAD is read.
export const refDirs = (parsed: Parsed): string[] => {
  const dirs: string[] = []
  for (const cmd of parsed.commands) {
    if (!commandNames(cmd.argv[0], cmd.shell).includes('git')) continue
    for (const git of gitReadings(cmd, parsed.home)) {
      const dir = git.dir ?? parsed.fallbackDir
      if (REF_SUBS.includes(git.sub) && dir && !dirs.includes(dir)) dirs.push(dir)
    }
  }
  return dirs
}

// D1: one git command as compared with what the owner typed: its folder resolved (`-C`, `cd`), subcommand, words.
const gitKey = (git: Git) => JSON.stringify([git.dir, git.sub, git.args, git.configs])
// The keys of a typed text's git commands, as read (no expansion readings). typed.ts picks which lines count.
export const typedGitKeys = (parsed: Parsed): string[] =>
  parsed.commands.flatMap(cmd => {
    const git = cmdName(cmd.argv[0]) === 'git' ? splitGit(cmd, parsed.home) : null
    return git === null ? [] : [gitKey(git)]
  })

// ---- G1: an interpreter with no program opens Python's interactive prompt, which a tool call cannot answer.

const PYTHON = /^((python|pypy)[\d.]*w?|py)$/
const PY_FLAGS = new Set('bBdEOPqsSuvxI')

const python = (name: string, cmd: Command): string | null => {
  const a = cmd.argv
  let i = 1
  if (name === 'py') {
    if (a.slice(1).some(x => x === '-0' || x === '-0p' || x === '--list' || x === '--list-paths')) return null
    while (i < a.length && (/^-\d/.test(a[i]) || a[i].startsWith('-V:'))) i++
  }
  let program = false
  let interactive = false
  scan: for (; i < a.length; i++) {
    const x = a[i]
    if (x === '-') break
    if (x === '--') {
      program = i + 1 < a.length
      break
    }
    if (x.startsWith('--')) {
      if (/^--(version|help(-env|-xoptions|-all)?)$/.test(x)) return null
      if (x === '--check-hash-based-pycs') {
        i++
        continue
      }
      return null
    }
    if (x.startsWith('-') && x.length > 1) {
      for (let k = 1; k < x.length; k++) {
        const letter = x[k]
        if (letter === 'c' || letter === 'm') {
          program = true
          break scan
        }
        if (letter === 'W' || letter === 'X') {
          if (k === x.length - 1) i++
          break
        }
        if (letter === 'h' || letter === 'V' || letter === '?') return null
        if (letter === 'i') interactive = true
        else if (!PY_FLAGS.has(letter)) return null
      }
      continue
    }
    program = true
    break
  }
  if (cmd.stdin || (program && !interactive)) return null
  return (
    `guard G1: \`${a.join(' ').slice(0, 60)}\` starts Python with ${program ? 'its interactive prompt (-i)' : 'no program'}. ` +
    "A tool call has no console, so Python's prompt prints errors without end (one such call wrote 266 GB, " +
    '2026-09-30). Give it a program: `python -c "..."`, `python -m <module>`, a script file, or in Bash a heredoc ' +
    "on stdin (`python - <<'EOF'`). In PowerShell a here-string is an argument, not stdin."
  )
}

// ---- G8 (j116 D6): headless claude bills usage credits without asking when it runs Fable, and with no --model it
// runs the default model, which can be Fable. A tool call has no terminal, so every run of claude's main command
// here is headless, `-p` or not (review I2, checked live 2026-11-12): each needs an explicit non-Fable --model.

const CLAUDE = /^claude(\.cmd|\.ps1|\.bat)?$/
// Variables that choose a model: the main one, subagents', and what an alias (`--model opus`) resolves to. Any case:
// Windows env names are case-insensitive.
const MODEL_ENV = /^(ANTHROPIC_MODEL|CLAUDE_CODE_SUBAGENT_MODEL|ANTHROPIC_DEFAULT_[A-Z]+_MODEL)$/i
// `claude --help` Commands (2026-11-12), aliases included: these call no model of the session's choosing.
const CLAUDE_SUBCOMMANDS = new Set([
  'agents', 'attach', 'auth', 'auto-mode', 'doctor', 'gateway', 'import', 'install', 'logs', 'mcp', 'plugin', 'plugins',
  'purge', 'respawn', 'rm', 'setup-token', 'stop', 'kill', 'ultrareview', 'update', 'upgrade',
])
// Aliases and ids provably not Fable; any other alias (`default`, `best`, unknown) can resolve to Fable (review I1).
const NOT_FABLE_ALIAS = /^(opus|sonnet|haiku|opusplan)(\[[^\]]*\])?$/
const NOT_FABLE_ID = /claude-(opus|sonnet|haiku)/

// j116 M3, one rule in all four predicates (sessions_fable.py is_fable, sinter-notice.py is_fable, coordinator fable.ts
// isFable): trimmed, lowercase, a trailing `[...]` dropped; then `fable`, `fable-...`, or holding `claude-fable`.
export const isFable = (model: string): boolean => {
  const name = model.trim().toLowerCase()
  // by index: a pattern reads a long run of `[` once per `[`
  const at = name.endsWith(']') ? name.indexOf('[', name.lastIndexOf(']', name.length - 2) + 1) : -1
  const m = at < 0 ? name : name.slice(0, at)
  return m === 'fable' || m.startsWith('fable-') || m.includes('claude-fable')
}

const provenNotFable = (model: string): boolean => {
  const m = model.trim().toLowerCase()
  return !isFable(m) && (NOT_FABLE_ALIAS.test(m) || NOT_FABLE_ID.test(m))
}

const putModelEnv = (env: Map<string, string>, words: readonly string[]) => {
  for (const word of words) {
    const at = word.indexOf('=')
    if (at > 0 && MODEL_ENV.test(word.slice(0, at))) env.set(word.slice(0, at).toUpperCase(), word.slice(at + 1))
  }
}

// The model variables this command sees. `export`/`declare`/`typeset` and PowerShell `$env:X = v` last for the rest
// of the call (into lineEnv); a bash prefix (`X=v cmd`) reaches only its own command (review M3), whose children
// shell.ts gives it.
const modelEnv = (cmd: Command, lineEnv: Map<string, string>): Map<string, string> => {
  const first = cmd.argv[0]
  if (['export', 'declare', 'typeset'].includes(first)) putModelEnv(lineEnv, cmd.argv.slice(1))
  else if (/^\$env:/i.test(first)) putModelEnv(lineEnv, [first.slice(5)]) // PowerShell `$env:X='v'`, one word
  if (cmd.shell === 'powershell') putModelEnv(lineEnv, cmd.env ?? [])
  const own = new Map(lineEnv)
  if (cmd.shell === 'bash') putModelEnv(own, cmd.env ?? [])
  return own
}

const headlessClaude = (cmd: Command, env: Map<string, string>): string | null => {
  const a = cmd.argv
  if (CLAUDE_SUBCOMMANDS.has(a[1] ?? '')) return null
  const models: string[] = []
  const fallbacks: string[] = []
  for (let i = 1; i < a.length; i++) {
    const x = a[i]
    if (x === '--') break
    if (/^(-h|--help|-v|--version)$/.test(x)) return null
    const attached = /^--(model|fallback-model)=(.*)$/.exec(x)
    let flag: string | null = null
    let value = ''
    if (attached) [flag, value] = [attached[1], attached[2]]
    else if (x === '--model' || x === '--fallback-model') [flag, value] = [x.slice(2), a[++i] ?? '']
    if (flag === 'model' && value.trim() !== '') models.push(value)
    else if (flag === 'fallback-model') fallbacks.push(...value.split(',')) // a comma list, tried in order
  }
  // M7: any Fable value refuses, whichever of several the CLI takes.
  const fableModel = models.find(isFable)
  const fableFallback = fallbacks.find(isFable)
  const envFable = [...env].find(([, value]) => isFable(value))
  const unreadable = models.find(m => /[$`]/.test(m))
  const unproven = models.find(m => !provenNotFable(m))
  let why: string | null = null
  if (fableModel !== undefined) why = `--model ${fableModel} is Fable`
  else if (fableFallback !== undefined) why = `--fallback-model ${fableFallback} is Fable`
  else if (models.length === 0)
    why = envFable
      ? `${envFable[0]}=${envFable[1]} in the env is Fable; pass --model`
      : env.size > 0 ? 'a model set in the env is not checked here; pass --model' : 'no --model'
  else if (unreadable !== undefined) why = `--model ${unreadable} is not readable before it runs; pass a literal model`
  else if (unproven !== undefined)
    why = `--model ${unproven} can resolve to Fable (default and best name the default model); name opus, sonnet or haiku`
  else if (envFable) why = `${envFable[0]}=${envFable[1]} in the env is Fable`
  if (why === null) return null
  return (
    'guard G8: headless claude bills usage credits without asking when it runs Fable (a tool call has no terminal, ' +
    'so any claude run here is headless; the default model can be Fable). Pass an explicit non-Fable model: ' +
    `--model opus. Here: ${why}.`
  )
}

// ---- Git: global options before the subcommand, then the subcommand's own options.

// configs: `-c` and `--config-env` values; namesFolder: `dir` may be a git folder, no base for a path
type Git = { dir: string | null; sub: string; args: string[]; configs: string[]; namesFolder?: boolean }

const GIT_FLAGS = new Set([
  '--no-pager', '-p', '--paginate', '-P', '--literal-pathspecs', '--glob-pathspecs', '--noglob-pathspecs',
  '--icase-pathspecs', '--bare', '--no-replace-objects', '--no-optional-locks', '--no-lazy-fetch', '--no-advice',
  '--exec-path', '--html-path', '--man-path', '--info-path',
])

// skip (j668 gitReadings): a word read past where the subcommand would stand
const splitGit = (cmd: Command, home?: string, skip?: (word: string) => boolean): Git | null => {
  const a = cmd.argv
  let dir = cmd.dir
  const configs: string[] = []
  let namesFolder = false
  let i = 1
  while (i < a.length) {
    const x = a[i]
    const attached = /^--(git-dir|work-tree)=(.*)$/.exec(x)
    if (x === '-C' || x === '--git-dir' || x === '--work-tree') {
      dir = resolvePath(dir, a[i + 1] ?? '', home)
      namesFolder ||= x !== '-C'
      i += 2
    } else if (attached) {
      namesFolder = true
      dir = resolvePath(dir, attached[2], home)
      i++
    } else if (x === '-c' || x === '--config-env') {
      configs.push(a[i + 1] ?? '')
      i += 2
    } else if (x === '--namespace') i += 2
    else if (x.startsWith('--config-env=')) {
      configs.push(x.slice('--config-env='.length))
      i++
    } else if (/^--(namespace|exec-path|super-prefix)=/.test(x) || GIT_FLAGS.has(x)) i++
    else if (skip?.(x)) i++
    else break
  }
  if (i >= a.length || a[i].startsWith('-')) return null
  return { dir, sub: a[i], args: a.slice(i + 1), configs, namesFolder }
}

// ---- G7 (final N4): a push that skips the hooks: `--no-verify` (or a prefix git takes for it, from `--no-ver`), or
// `core.hooksPath` set by `-c` or `--config-env`. Pure: the caller reads each directory's AGENTS.md and
// CLAUDE.md (command.ts autonomousProject).

const NO_VERIFY = '--no-verify'
const HOOKS_PATH = /^core\.hookspath(=|$)/i

// The directories of the call's pushes that skip the hooks, each once; one the command hides is the session's (D-F1).
export const hookSkippingPushes = (parsed: Parsed): string[] => {
  const dirs: string[] = []
  for (const cmd of parsed.commands) {
    if (!commandNames(cmd.argv[0], cmd.shell).includes('git')) continue
    for (const git of gitReadings(cmd, parsed.home)) {
      const dir = git.dir ?? parsed.fallbackDir
      if (git.sub !== 'push' || dir === null) continue
      const skips = git.args.some(x => x.length >= 8 && NO_VERIFY.startsWith(x)) || git.configs.some(c => HOOKS_PATH.test(c))
      if (skips && !dirs.includes(dir)) dirs.push(dir)
    }
  }
  return dirs
}

type Opts = { flags: Set<string>; paths: string[]; dashDash: boolean }

// A subcommand's options and paths: short clusters expanded (`-am` = `-a -m`); `shortValues` and `longValues`
// name the options whose value is the next word (or, for a short one, the rest of its cluster).
const options = (args: string[], shortValues: string, longValues: string[]): Opts => {
  const flags = new Set<string>()
  const paths: string[] = []
  for (let i = 0; i < args.length; i++) {
    const x = args[i]
    if (x === '--') {
      paths.push(...args.slice(i + 1))
      return { flags, paths, dashDash: true }
    }
    if (x.startsWith('--')) {
      const eq = x.indexOf('=')
      const name = eq < 0 ? x : x.slice(0, eq)
      flags.add(name)
      if (eq < 0 && longValues.includes(name)) i++
    } else if (x.startsWith('-') && x.length > 1) {
      for (let k = 1; k < x.length; k++) {
        flags.add('-' + x[k])
        if (shortValues.includes(x[k])) {
          if (k === x.length - 1) i++
          break
        }
      }
    } else paths.push(x)
  }
  return { flags, paths, dashDash: false }
}

const has = (o: Opts, ...names: string[]) => names.some(n => o.flags.has(n))
const SWEEP = new Set(['.', './', '.\\', '*', '**', '**/*', '*.*', ':', ':/', ':/*', ':/.', ':(top)', ':(top).', ':(top)*'])
// A trailing `/*`, `/**` or `\*` names what is in the folder before it: `./*` is `.` (D-F7).
const bare = (path: string) => path.replace(/(?:[\\/]\*\*?)+$/, '') || path

// A path naming the working folder or a folder above it (`..`, `../MyProject`, its absolute path) takes in the
// whole folder, like `.`.
const climbs = (path: string, dir: string | null): boolean => {
  const to = resolvePath(dir, path)
  if (to === null || dir === null) return false
  const target = to.toLowerCase().replace(/\/$/, '')
  const here = dir.toLowerCase().replace(/\/$/, '')
  return here === target || here.startsWith(target + '/')
}

const sweeping = (o: Opts, dir: string | null) => o.paths.find(p => SWEEP.has(bare(p)) || climbs(bare(p), dir))

const kindAt = (kindOf: KindOf, dir: string | null, path: string) => {
  const to = resolvePath(dir, path)
  return to === null ? undefined : kindOf(to.replace(/\/$/, ''))
}

const gitRule = (sub: string, args: string[], dir: string | null, kindOf: KindOf, ownIndex: boolean): string | null => {
  if (args.includes('-h') || args.includes('--help')) return null
  switch (sub) {
    case 'add':
      return add(args, dir)
    case 'commit':
      return commit(args, dir, kindOf)
    case 'checkout': {
      const rest = args.filter(x => !['-q', '--quiet', '--progress', '--no-progress'].includes(x))
      if (rest.length === 0) return null
      return args.includes('--') ? g4('checkout', args) : g4('checkout', args) + SWITCH_ROUTE
    }
    case 'read-tree': {
      const why = readTreeRule(args, ownIndex)
      return why === null ? null : g4Plumbing(sub, args, why)
    }
    case 'restore': {
      const o = options(args, 's', ['--source', '--pathspec-from-file'])
      // Unstaging your own files is fine; unstaging the whole tree drops other sessions' staged new files.
      return has(o, '-S', '--staged') && !has(o, '-W', '--worktree') && !sweeping(o, dir) ? null : g4('restore', args)
    }
    case 'reset':
      return reset(args, dir, kindOf)
    case 'stash':
      return stash(args, dir)
    case 'clean': {
      const o = options(args, 'e', ['--exclude'])
      return has(o, '-f', '--force') && !has(o, '-n', '--dry-run') ? g4('clean', args) : null
    }
    case 'merge':
      return merge(args)
    case 'switch':
      return g4(sub, args) + SWITCH_ROUTE
    case 'rebase':
    case 'pull':
      return g4(sub, args)
    case 'rm': {
      // D-F7: deletes and stages; recursive or the whole tree takes other sessions' files.
      const o = options(args, '', ['--pathspec-from-file'])
      if (has(o, '-n', '--dry-run')) return null
      return has(o, '-r') || sweeping(o, dir) ? g4('rm', args) : null
    }
    case 'checkout-index': {
      // D-F7: `-f` overwrites unstaged edits, `-a` writes every file. An export to another folder leaves the tree alone.
      const o = options(args, '', [])
      if (!has(o, '-f', '--force', '-a', '--all')) return null
      const prefix = args.find(x => x.startsWith('--prefix='))?.slice('--prefix='.length)
      if (prefix && resolvePath(dir, prefix) !== null && !climbs(prefix, dir)) return null
      return g4('checkout-index', args)
    }
    case 'bisect':
      // D-F7: every step moves HEAD under the other sessions; reading the log does not.
      return args.length === 0 || ['log', 'view', 'visualize', 'help', 'terms'].includes(args[0]) ? null : g4('bisect', args)
    default:
      return null
  }
}

// ---- G2

const add = (args: string[], dir: string | null): string | null => {
  const o = options(args, '', ['--chmod', '--pathspec-from-file'])
  if (has(o, '-n', '--dry-run')) return null
  // -A / -u with paths stage only under those paths (M9); with none, the whole tree.
  const flag = o.paths.length > 0 ? undefined : ['-A', '--all', '--no-ignore-removal', '-u', '--update'].find(f => o.flags.has(f))
  const what = flag ?? sweeping(o, dir)
  if (what === undefined) return null
  return (
    `guard G2: \`git add ${what}\` stages every change in the shared working tree, other sessions' work included. ` +
    'Stage only your own new files, by name (`git add <file>...`), then commit by pathspec ' +
    '(`git commit -m "..." -- <paths>`).'
  )
}

// ---- G3

const COMMIT_LONG_VALUES = [
  '--message', '--file', '--reuse-message', '--reedit-message', '--fixup', '--squash', '--author', '--date',
  '--cleanup', '--trailer', '--template', '--pathspec-from-file',
]

const commit = (args: string[], dir: string | null, kindOf: KindOf): string | null => {
  const o = options(args, 'mFCct', COMMIT_LONG_VALUES)
  if (has(o, '--dry-run')) return null
  // D-F7: matches files in any folder, unknown on disk. `[` is a class only when the path is not a file on disk (M4:
  // `app/[id]/page.tsx`; git matches a pathspec literally as well as by glob).
  const wildcard = o.paths.find(p => /[*?]/.test(p) || (p.includes('[') && kindAt(kindOf, dir, p) !== 'file'))
  const folder = wildcard ?? o.paths.find(p => kindAt(kindOf, dir, p) === 'dir')
  let why: string | null = null
  if (has(o, '-a', '--all')) why = 'takes every tracked change in the shared tree (`-a`)'
  else if (has(o, '--amend')) why = "rewrites the last commit, which may be another session's (`--amend`)"
  else if (has(o, '-i', '--include', '--interactive', '-p', '--patch')) why = 'takes the shared index as well as your paths'
  else if (sweeping(o, dir)) why = `names the whole tree as its pathspec (\`${sweeping(o, dir)}\`)`
  else if (o.paths.length === 0 && !has(o, '--pathspec-from-file'))
    why = "names no paths, so it takes the whole shared index, other sessions' staged files included"
  else if (folder !== undefined)
    why = `names a ${folder === wildcard ? 'wildcard' : 'folder'} (\`${folder}\`), which takes every change ${folder === wildcard ? 'it matches' : 'under it'}, other sessions' edits included; name your files`
  if (why === null) return null
  return `guard G3: this \`git commit\` ${why}. Commit by pathspec: \`git commit -m "..." -- <your paths>\` (or \`-F <file> -- <paths>\`).`
}

// ---- G4

// D4: the no-mod path's line, in the sessions agreement (skills/sessions/skill/agreement.md) word for word: one
// source, a sessions test compares them. One line, so the test can read it here.
export const OWNER_SWITCH_LINE = 'Branch switch, `update-ref` without an old value, `symbolic-ref HEAD`, `read-tree` on the shared index: only the owner at the PC, after the coordinator has every session commit or park.'
// D1: how the owner lifts a G4 refusal (register.ts, typed.ts).
const OWNER_TYPES = 'If the owner wants this, they type the exact command at the prompt of this session in the terminal CLI (the VS Code panel does not count), or run it in their own terminal.'
const g4Head = (sub: string, args: string[]) => `guard G4: \`git ${[sub, ...args].join(' ').slice(0, 60)}\``

const g4 = (sub: string, args: string[]): string =>
  `${g4Head(sub, args)} can overwrite or discard other sessions' uncommitted ` +
  'work in the shared tree, or move the branch under them. To commit a file another session is also editing, follow ' +
  "this project's rule for shared files (the .claude/rules/sessions.md of this repository or a folder above it). " +
  'To undo your own edit, read `git diff -- <path>` and reverse only your lines with the Edit tool. To make a ' +
  `build recompile a file, \`touch\` it. To unstage your own file, \`git restore --staged <path>\`. ${OWNER_TYPES}`

// In any repository, a throwaway one too: what a junction or mount leads to lies outside it.
const removedTree = (git: Git): string | null => {
  if (git.sub !== 'worktree' || git.args.includes('-h') || git.args.includes('--help')) return null
  const [verb, tree] = git.args.filter(word => !word.startsWith('-'))
  return verb === 'remove' ? (tree ?? '') : null
}
const BARE_PATH = /^[\p{L}\p{N}_./:+-]+$/u
const QUOTED_PATH = /^[\p{L}\p{N}_./:+\-' (),=@#&]+$/u // as it is inside double quotes, in every shell
const worktreeRemove = (git: Git, sessions: string | undefined): string | null => {
  const tree = removedTree(git)
  if (tree === null) return null
  const why = `${g4Head(git.sub, git.args)} can delete files outside the tree: git goes through a junction or a mount in it.`
  if (sessions === undefined) return `${why} Look for one first and take it away, never what it leads to. ${OWNER_TYPES}`
  const path = tree === '' || git.args.includes('--') || git.namesFolder ? '' : (resolvePath(git.dir, tree) ?? '')
  const word = BARE_PATH.test(path) ? path : QUOTED_PATH.test(path) ? `"${path}"` : '<path>'
  return (
    `${why} Run \`${sessions} worktrees --remove ${word}\`: it takes the links away first and keeps a tree with ` +
    `uncommitted changes. ${OWNER_TYPES}`
  )
}
export const removesWorktree = (parsed: Parsed): boolean =>
  parsed.commands.some(cmd => gitReadings(cmd, parsed.home).some(git => removedTree(git) !== null))

// D2: a branch switch's coordinated route. The old-value form is allowed to sessions (refs.ts).
const SWITCH_ROUTE =
  ` ${OWNER_SWITCH_LINE} Coordinated route: (1) the coordinator has every session in this tree commit or park; ` +
  '`git diff --cached --quiet` (nothing staged). (2) Same content, new history (orphan, re-root): check ' +
  '`git rev-parse <old>^{tree}` equals `git rev-parse <new>^{tree}`, then `git update-ref refs/heads/<b> <new> <old>` ' +
  'alone; index and files stay valid, no `read-tree`. (3) Different content: all other sessions idle; the owner runs ' +
  '`git switch <b>`.'

// D3: `update-ref`, `symbolic-ref`, `read-tree`; j761: `branch -m/-M` (refs.ts says why). callerShared: the caller's
// own tree is the shared one.
const g4Plumbing = (sub: string, args: string[], why: string): string =>
  `${g4Head(sub, args)} ${why}. ${OWNER_SWITCH_LINE} ${OWNER_TYPES}`
const plumbing = (git: Git, head: SharedHead, callerShared: boolean): string | null => {
  if (git.args.includes('-h') || git.args.includes('--help')) return null
  const why = refRule(git.sub, git.args, head, callerShared)
  return why === null ? null : g4Plumbing(git.sub, git.args, why)
}

// `--ff-only` of one branch only moves the branch forward; git refuses when a file it would change has uncommitted
// edits, and with `--no-overwrite-ignore` when an ignored file is in the way: without it that file goes without a word.
// Any other flag (strategy, squash, autostash, abort) is G4.
const mergeQuiet = new Set(['--ff-only', '--no-overwrite-ignore', '-q', '--quiet', '-v', '--verbose', '--stat', '-n', '--no-stat', '--progress',
  '--no-progress'])
const MERGE_ROUTE =
  ' A fast-forward merge of one branch is allowed: `git merge --ff-only --no-overwrite-ignore <branch>`; without the ' +
  'second option git replaces ignored files. Two cases git still does not refuse: a submodule that becomes a file, and a ' +
  'file staged but never committed in a folder that becomes a file. For those land the branch with `sessions.py land`.'
const merge = (args: string[]): string | null => {
  const refs = args.filter(x => !x.startsWith('-'))
  const flags = args.filter(x => x.startsWith('-'))
  const keepsFiles = flags.includes('--ff-only') && flags.includes('--no-overwrite-ignore')
  if (keepsFiles && flags.every(f => mergeQuiet.has(f)) && refs.length === 1) return null
  return g4('merge', args) + MERGE_ROUTE
}

const looksLikeRef = (x: string) => /[~^@]/.test(x) || /^[0-9a-f]{7,40}$/i.test(x) || !/[./\\]/.test(x)

// `git reset <word>` moves the branch when the word is a commit, unstages when it is a path; git refuses the
// ambiguous case, so a word on disk is a path (M9).
const reset = (args: string[], dir: string | null, kindOf: KindOf): string | null => {
  const o = options(args, '', ['--pathspec-from-file'])
  if (has(o, '--hard', '--merge', '--keep', '--soft')) return g4('reset', args)
  if (has(o, '--pathspec-from-file')) return null
  if (o.paths.length === 0 || sweeping(o, dir)) return g4('reset', args)
  const [word] = o.paths
  if (o.paths.length === 1 && !o.dashDash && looksLikeRef(word) && kindAt(kindOf, dir, word) === undefined)
    return g4('reset', args)
  return null
}

const stash = (args: string[], dir: string | null): string | null => {
  const named = args.length > 0 && !args[0].startsWith('-')
  const sub = named ? args[0] : 'push'
  if (['list', 'show', 'pop', 'apply', 'branch', 'create', 'store'].includes(sub)) return null
  if (sub === 'push') {
    const o = options(named ? args.slice(1) : args, 'm', ['--message', '--pathspec-from-file'])
    if ((o.paths.length > 0 && !sweeping(o, dir)) || has(o, '--pathspec-from-file')) return null
  }
  return g4('stash', args)
}
