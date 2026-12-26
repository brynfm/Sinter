// The command check, pure but for the disk it is handed (j363 D1): what a shell command or a search is refused for,
// from the raw text, the session's folder and home as the host gives them (a Windows `c:\x` too). One rule source:
// register.ts calls it for Claude Code's tools; the Pi extension runs byte-equal copies of this file and its imports
// (skills/sessions/skill/pi/sinter-session/guard/, pi_guard_copies.py in the sessions tests refreshes them).
// Imports only ./*.ts: the copies run where no mod kit is.
// Each disk lookup fails open on its own: a project lookup's error goes to onError and turns the git rules off for
// that folder, never the python rule. A throw anywhere else is a bug in the check: it reaches the caller (crash.ts).

import { parse, resolvePath, type Parsed, type Reading, type Shell, type Where } from './shell.ts'
import {
  gitDirs, hookSkippingPushes, judge, mayMake, removesWorktree, refDirs, type KindOf, type OwnerTyped,
} from './rules.ts'
import type { SharedHead } from './refs.ts'
import { typedKeys } from './typed.ts'
import { driveTool } from './drivesearch.ts'
import { claudeText, claudeWords } from './claudefiles.ts'
import { toolText, toolWords } from './toolfiles.ts'
import { byNames, lineNamed } from './names.ts'

export { gitDirs } from './rules.ts'
export { parse, type Command, type Parsed, type Shell } from './shell.ts'

export type FileKind = NonNullable<ReturnType<KindOf>>
// The disk as the check reads it; each call may throw (a path that cannot be read). temp: the system temp folder, raw
// as the host gives it; real: where a folder lands (links, 8.3 names resolved), throws when it cannot say. Either
// absent or null: no repository counts as scratch (scratchTemp). sessions: how a chat starts the /sessions script here.
export type GuardFs = {
  exists: (path: string) => Promise<boolean>
  stat: (path: string) => Promise<FileKind>
  read: (path: string) => Promise<string>
  temp?: string | null
  real?: (path: string) => Promise<string>
  sessions?: () => Promise<string | undefined>
}

const CACHE_MS = 60_000
const known = new Map<string, { at: number; value: boolean }>()

const join = (dir: string, name: string) => (dir.endsWith('/') ? dir + name : `${dir}/${name}`)

// Whether `dir` lies in a shared tree set up for /sessions: the first folder up holding `.git` holds the agreement
// `sessions.py setup` writes, or (j228) a folder above that repository does: a workspace's inner repositories hold
// none, yet its sessions share their trees. Any style counts: stricter is safe. Outside any repository: false (git
// refuses there anyway). A `.git` file: its `gitdir:` line decides (sharedGitFile).
const AGREEMENT = '.claude/rules/sessions.md'
// A `.git` file's first line `gitdir: <path>`: a `/worktrees/` segment = linked worktree, one agent's own copy, not the
// shared tree: false (M12b; checked first, a submodule's worktree names both). A `/modules/` segment = git submodule,
// shared like a `.git` folder (j234). Anything else: false. An unreadable file throws: the caller logs, fails open.
// Both segments count only after the path's last `.git` segment (W18): a folder named `worktrees` above the
// superproject says nothing. No `.git` segment: the whole path.
const BACKSLASH = String.fromCharCode(92)
const segment = (name: string) => new RegExp(`(^|/)${name}(/|$)`)
const afterLastGit = (gitdir: string) => {
  const parts = gitdir.split('/')
  return parts.slice(parts.lastIndexOf('.git') + 1).join('/')
}
const sharedGitFile = async (fs: GuardFs, path: string): Promise<boolean> => {
  const first = (await fs.read(path)).split('\n')[0]
  const written = /^gitdir:\s*(.+?)\s*$/.exec(first)?.[1].split(BACKSLASH).join('/') // Windows may write `..\.git\modules\x`
  if (written === undefined) return false
  const gitdir = afterLastGit(written)
  if (segment('worktrees').test(gitdir)) return false
  return segment('modules').test(gitdir)
}
const parent = (d: string) => {
  const up = d.replace(/\/[^/]*$/, '')
  return up === d || up === '' ? undefined : up
}
// Whether `repo`, a repository's root, lies under the system temp folder `temp` (both absolute, `/` separated): a
// throwaway repository (a session's scratchpad, a test's), never a project tree, so G2-G4 leave it alone. A drive
// path compares in any case, as Windows reads it. No temp folder, or a root: false.
const trimmed = (path: string) => (path.endsWith('/') ? path.slice(0, -1) : path)
const isRoot = (path: string) => /^([A-Za-z]:)?$/.test(trimmed(path))
export const inScratchRepo = (repo: string, temp: string | undefined): boolean => {
  if (temp === undefined || isRoot(temp)) return false
  const drive = /^[A-Za-z]:/.test(temp)
  const [inside, root] = drive ? [repo.toLowerCase(), temp.toLowerCase()] : [repo, temp]
  const base = trimmed(root)
  return inside === base || inside.startsWith(`${base}/`)
}
// Where `raw` lands, absolute and `/` separated; undefined when unknown (no real, a throw, a spelling absolute()
// cannot read).
const landed = async (fs: GuardFs, raw: string): Promise<string | undefined> => {
  if (fs.real === undefined) return undefined
  try {
    return folder(await fs.real(raw))
  } catch {
    return undefined
  }
}
// The temp folder G2-G4 may leave repositories alone under, where it lands; undefined (every rule on) when unknown, a
// drive or file system root, or home or a folder above it: those hold projects. Home: the raw one and where it lands.
const scratchTemp = async (fs: GuardFs, home: string | undefined): Promise<string | undefined> => {
  const raw = folder(fs.temp)
  if (raw === undefined || home === undefined) return undefined
  const temp = await landed(fs, raw)
  const homes = [home, await landed(fs, home)]
  if (temp === undefined || isRoot(temp) || homes.some(at => at === undefined || inScratchRepo(at, temp))) return undefined
  return temp
}
// A command that names its git folder or work tree (flag, either form; variable, any shell): the folder judged may not
// be the one git writes, so no repository counts as scratch for it (Codex's guard judges every target instead).
const NAMES_GIT_FOLDER = /--git-dir|--work-tree|\bGIT_DIR\b|\bGIT_WORK_TREE\b/
// The repository root `repo` is scratch where both it and temp land (temp from scratchTemp; undefined: no).
const scratchRepo = async (fs: GuardFs, repo: string, temp: string | undefined): Promise<boolean> => {
  if (temp === undefined) return false
  const real = await landed(fs, repo)
  return real !== undefined && inScratchRepo(real, temp)
}
const sessionsProject = async (fs: GuardFs, dir: string, temp: string | undefined): Promise<boolean> => {
  const key = `${temp ?? ''}\u0000${dir}`
  const hit = known.get(key)
  if (hit && Date.now() - hit.at < CACHE_MS) return hit.value
  let value = false
  let repo: string | undefined
  for (let d: string | undefined = dir; d !== undefined; d = parent(d)) {
    const git = join(d, '.git')
    if (await fs.exists(git)) {
      const scratch = await scratchRepo(fs, d, temp)
      repo = !scratch && ((await fs.stat(git)) === 'dir' || (await sharedGitFile(fs, git))) ? d : undefined
      if (repo !== undefined) value = await fs.exists(join(d, AGREEMENT))
      break
    }
  }
  if (repo !== undefined && !value) {
    for (let d = parent(repo); d !== undefined && !value; d = parent(d)) value = await fs.exists(join(d, AGREEMENT))
  }
  known.set(key, { at: Date.now(), value })
  return value
}

// j296 D3: refs are shared by every worktree of a repository. The HEAD of the shared tree holding `dir` (refs.ts
// SharedHead): the first folder up holding `.git`; a linked worktree's `.git` file leads to the tree whose `.git`
// folder holds it, a submodule's to its own folder under `.git/modules/`. A submodule's own worktree, a bare
// repository's, or a tree not set up for /sessions (scratch included): undefined, the ref rules off. A lookup that
// throws reaches the caller (logged, rules off); a HEAD it cannot read, or reftable's placeholder: null, refused.
const sharedHead = async (fs: GuardFs, dir: string, temp: string | undefined): Promise<SharedHead> => {
  for (let d: string | undefined = dir; d !== undefined; d = parent(d)) {
    const git = join(d, '.git')
    if (!(await fs.exists(git))) continue
    let common = git
    let tree = d
    if ((await fs.stat(git)) !== 'dir') {
      const first = (await fs.read(git)).split('\n')[0]
      const written = /^gitdir:\s*(.+?)\s*$/.exec(first)?.[1].split(BACKSLASH).join('/')
      const gitdir = written === undefined ? null : resolvePath(d, written)
      if (gitdir === null) return undefined
      const after = afterLastGit(gitdir)
      if (segment('modules').test(after)) {
        if (segment('worktrees').test(after)) return undefined
        common = gitdir
      } else if (segment('worktrees').test(after)) {
        const parts = gitdir.split('/')
        const at = parts.lastIndexOf('.git')
        if (at < 1) return undefined
        common = parts.slice(0, at + 1).join('/')
        tree = parts.slice(0, at).join('/')
      } else return undefined
    }
    if (!(await sessionsProject(fs, tree, temp))) return undefined
    try {
      const head = (await fs.read(join(common, 'HEAD'))).split('\n')[0].trim()
      const ref = /^ref:\s*(\S+)$/.exec(head)?.[1]
      if (ref !== undefined) return ref === 'refs/heads/.invalid' ? null : ref
      return /^[0-9a-f]{40}([0-9a-f]{24})?$/i.test(head) ? head.toLowerCase() : null
    } catch {
      return null
    }
  }
  return undefined
}

// G7 (final N4): the autonomous section's heading (sessions skill `HEADING`), a line of its own outside a ``` or ~~~
// fence, in AGENTS.md or CLAUDE.md at the root of the repository holding `dir` (the first folder up holding `.git`, a
// linked worktree's own too). Either file holding it counts; one absent or unreadable, the other still decides. No
// repository or neither file readable: false, the push goes through.
const AUTONOMOUS_HEADING = '## Decisions: autonomous project'
const INSTRUCTION_FILES = ['AGENTS.md', 'CLAUDE.md']
const AUTONOMOUS_PUSH =
  'guard G7: this project is autonomous (its AGENTS.md or CLAUDE.md holds `## Decisions: autonomous project`): its ' +
  'pushes run unattended and the pre-push scan is their only secret check. Push without --no-verify or core.hooksPath.'

const holdsAutonomousHeading = (text: string): boolean => {
  let fence = ''
  for (const line of text.split('\n')) {
    const bare = line.replace(/\s+$/, '')
    const marker = /^ {0,3}(```|~~~)/.exec(bare)?.[1] ?? ''
    if (fence !== '' || marker !== '') fence = fence === '' ? marker : marker === fence ? '' : fence
    else if (bare === AUTONOMOUS_HEADING) return true
  }
  return false
}

const autonomousProject = async (fs: GuardFs, dir: string): Promise<boolean> => {
  try {
    for (let d = dir; ; ) {
      if (await fs.exists(join(d, '.git'))) {
        for (const name of INSTRUCTION_FILES) {
          try {
            if (holdsAutonomousHeading(await fs.read(join(d, name)))) return true
          } catch {
            // absent or unreadable: the other file still decides
          }
        }
        return false
      }
      const up = d.replace(/\/[^/]*$/, '')
      if (up === d || up === '') return false
      d = up
    }
  } catch {
    return false
  }
}

// A folder the host reports: Windows gives a drive path (either slash), Linux and macOS a `/` rooted one.
export const absolute = (raw: string) => resolvePath(null, raw, undefined, raw.startsWith('/'))
const folder = (raw: string | null | undefined): string | undefined =>
  typeof raw === 'string' && raw !== '' ? (absolute(raw) ?? undefined) : undefined

// j296 D1: the owner's last typed prompt (memory only, register.ts), the keys earlier calls consumed, and where this
// call's matches land; the caller consumes them only once it allows the call.
export type Owner = { text: string; consumed: ReadonlySet<string>; used: Set<string> }


// A shell command's refusal, or null to let it run. cwd, home: raw, as the host gives them (null/undefined: unknown).
// onError hears each disk lookup that failed open; its own failure changes nothing. parseCommand: a test's seam (R7).
export const judgeCommand = async (
  fs: GuardFs,
  cwd: string | null,
  home: string | undefined,
  command: string,
  shell: Shell,
  onError: (error: unknown) => void | Promise<void>,
  parseCommand: typeof parse = parse,
  readings: Readings = 'both',
  owner?: Owner,
): Promise<string | null> => {
  // G10's and G11's raw halves: before the parse, so a parse crash cannot hide a file
  const named = claudeText(command, folder(home))
  if (named) return named
  const report = async (error: unknown) => {
    try {
      await onError(error)
    } catch {
      // Reporting is a courtesy: it never turns a lookup's fail-open into a refusal.
    }
  }
  const tool = await alone(() => toolText(command, folder(home), folder(cwd)), report)
  if (tool) return tool
  // j591 net: Bash is read twice, as before and by bash 5.2's rules (shell.ts parse bash52); each misreads shapes the
  // other reads right, so both are judged, the reading before first (its refusal text wins).
  const where = { cwd: folder(cwd) ?? null, home: folder(home) }
  const typed: OwnerTyped | undefined = owner && {
    keys: new Set(typedKeys(owner.text, shell, where).filter(key => !owner.consumed.has(key))),
    used: owner.used,
  }
  const projects = new Map<string, boolean | undefined>() // shared: each folder looked up (and a failure logged) once
  const absent = new Map<string, boolean>()
  const heads = new Map<string, SharedHead>() // D3: each folder's shared HEAD, read once per call
  // j667: the bash52 reading twice, as j591 left it and with the j667 rules, so neither loses what the other refuses;
  // j668: a fourth, the j667 reading plus the j668 rules (shell.ts), judged last (only adds refusals)
  const passes: Reading[] = shell === 'bash' ? [false, true, 'j667', 'j668'] : [false]
  const read: { bash52: Reading; parsed: Parsed }[] = []
  for (const bash52 of passes) {
    if (readings !== 'both' && (bash52 !== false) !== (readings === 'bash52')) continue
    const judged = async () => {
      const parsed = parseCommand(command, shell, where, bash52)
      read.push({ bash52, parsed })
      const seen = { projects, heads, typed }
      const deny = await judgeParsed(fs, parsed, command, home, report, seen)
      if (deny) return deny
      for (const skips of /[&|]/.test(command) ? [false, true] : [false]) {
        const again = (fails: NonNullable<Where['fails']>) => parseCommand(command, shell, { ...where, fails, skips }, bash52)
        const stayed = await afterFailedCds(fs, parsed, again, absent, report)
        const there = stayed && (await judgeFolders(fs, stayed.parsed, command, home, report, seen))
        const why = skips
          ? 'A `cd` before it may not run, or runs in a shell of its own: then'
          : `${stayed?.gone} is not there: after a failed \`cd\``
        if (there) return `${there} (${why} the command runs where the shell was.)`
      }
      return null
    }
    if (!bash52) {
      const deny = await judged()
      if (deny) return deny
      continue
    }
    // RR-C1: the bash52 reading only adds refusals. Its throw (a bug, a stack overflow on deep nesting) drops it, the
    // reading before stands: never the crash refusal, whose streak opens the breaker (crash.ts).
    try {
      const deny = await judged()
      if (deny) return deny
    } catch {
      // dropped, unlogged: not a crash
    }
  }
  // G10 again, by every name Windows may open for a path and with the line's redirect targets, then G11: last and each
  // on its own time, so they only add refusals; one not done in its time refuses too.
  const parsedAgain = new Map<Reading, Parsed>()
  const rule = (text: (line: string) => string | null, words: (parsed: Parsed, line: string) => string | null) => () => {
    const line = lineNamed(command)
    const deny = text(line)
    if (deny) return deny
    for (const { bash52, parsed } of read) {
      const again = line === command ? parsed : (parsedAgain.get(bash52) ?? parseCommand(line, shell, where, bash52))
      parsedAgain.set(bash52, again)
      const said = words(again, line)
      if (said) return said
    }
    return null
  }
  return byNames(
    rule(line => claudeText(line, folder(home)), claudeWords),
    rule(line => toolText(line, folder(home), folder(cwd)), toolWords),
  )
}

// Which Bash readings judgeCommand judges: both (the one before bash52 first), or one (register.ts Monitor: every
// shell's reading before bash52 first, RR-M1). A shell with no bash52 reading has none to judge under 'bash52'.
export type Readings = 'both' | 'before' | 'bash52'

// One of G11's judgements: a bug in it, reported, costs that one alone, never another rule's verdict.
const alone = async (judged: () => string | null, report: (error: unknown) => Promise<void>): Promise<string | null> => {
  try {
    return judged()
  } catch (error) {
    await report(error)
    return null
  }
}

// The same reading with each `cd` to a folder that is not there read as failed (with Where.skips one that may not run as
// not run), so what follows runs where the shell was; null: no such `cd` before a git command. absent: each folder of the
// call looked up once, over all readings.
const PASSES = 4 // a folder named from one that was not there is looked up in the next
const afterFailedCds = async (
  fs: GuardFs,
  first: Parsed,
  again: (fails: NonNullable<Where['fails']>) => Parsed,
  absent: Map<string, boolean>,
  report: (error: unknown) => Promise<void>,
): Promise<{ parsed: Parsed; gone?: string } | null> => {
  let parsed = first
  if (parsed.fallbackDir === null || gitDirs(parsed).length === 0) return null
  if (parsed.commands.every(cmd => cmd.dir === parsed.fallbackDir)) return null
  const isAbsent = async (dir: string) => !(await fs.exists(dir)) || (await fs.stat(dir)) === 'file'
  let gone: string | undefined
  for (let pass = 0; pass < PASSES; pass++) {
    let found = false
    for (const dir of new Set(parsed.commands.map(cmd => cmd.dir))) {
      if (dir === null || dir === parsed.fallbackDir) continue
      if (!absent.has(dir)) absent.set(dir, await isAbsent(dir).catch(async error => (await report(error), false)))
      if (absent.get(dir) && pass === 0) gone ??= dir
      found ||= absent.get(dir) === true
    }
    if (!found && pass > 0) break
    const read = again((dir, before) => absent.get(dir) === true && !mayMake(before, dir, first.home))
    const isSame = read.commands.every((cmd, at) => cmd.dir === parsed.commands[at]?.dir)
    parsed = read
    if (isSame) break
  }
  return parsed.commands.every((cmd, at) => cmd.dir === first.commands[at]?.dir) ? null : { parsed, gone }
}

// One reading of a shell command: its refusal, or null.
const judgeParsed = async (
  fs: GuardFs,
  parsed: Parsed,
  command: string,
  home: string | undefined,
  report: (error: unknown) => Promise<void>,
  // projects: undefined = the lookup failed. heads: SharedHead per folder (a failed lookup: undefined, rules off).
  seen: Seen,
): Promise<string | null> => {
  const worded = claudeWords(parsed) // G10 words half: each command's resolved words, no disk
  if (worded) return worded
  const tool = await alone(() => toolWords(parsed, command), report) // G11 words half
  if (tool) return tool
  return judgeFolders(fs, parsed, command, home, report, seen)
}

type Seen = { projects: Map<string, boolean | undefined>; heads: Map<string, SharedHead>; typed?: OwnerTyped }

// The rules that ask the disk where each command runs.
const judgeFolders = async (
  fs: GuardFs,
  parsed: Parsed,
  command: string,
  home: string | undefined,
  report: (error: unknown) => Promise<void>,
  { projects, heads, typed }: Seen,
): Promise<string | null> => {
  for (const dir of hookSkippingPushes(parsed)) if (await autonomousProject(fs, dir)) return AUTONOMOUS_PUSH
  const dirs = gitDirs(parsed).filter(dir => !projects.has(dir))
  const refs = refDirs(parsed).filter(dir => !heads.has(dir))
  const temp = dirs.length + refs.length === 0 || NAMES_GIT_FOLDER.test(command) ? undefined : await scratchTemp(fs, folder(home))
  for (const dir of dirs) {
    try {
      projects.set(dir, await sessionsProject(fs, dir, temp))
    } catch (error) {
      projects.set(dir, undefined)
      await report(error)
    }
  }
  for (const dir of refs) {
    try {
      heads.set(dir, await sharedHead(fs, dir, temp))
    } catch (error) {
      heads.set(dir, undefined)
      await report(error)
    }
  }
  const sessionsAt = (dir: string) => projects.get(dir)
  const sessions = removesWorktree(parsed) ? await fs.sessions?.().catch(() => undefined) : undefined
  const extra = { sharedHead: (dir: string) => heads.get(dir), owner: typed, sessions }
  // The rules ask what paths are (folder or file); each pass answers the paths the last one asked, until a
  // pass asks nothing new. A path that cannot be read stays unknown.
  const kinds = new Map<string, ReturnType<KindOf>>()
  for (let pass = 0; pass < 4; pass++) {
    const asked: string[] = []
    const deny = judge(parsed, sessionsAt, path => {
      if (!kinds.has(path)) asked.push(path)
      return kinds.get(path)
    }, extra)
    if (asked.length === 0) return deny
    for (const path of asked) kinds.set(path, await fs.stat(path).catch(() => undefined))
  }
  return judge(parsed, sessionsAt, path => kinds.get(path), extra)
}

// G5 for the search tools (Glob, Grep; Pi's find, grep). Fails open on any error, a crash too: a search the check
// could not judge runs (j112 kept the crash refusal to shell commands).
export const judgeWalk = (
  cwd: string | null,
  home: string | undefined,
  tool: string,
  path?: string,
  pattern?: string,
): string | null => {
  try {
    return driveTool(tool, path, pattern, folder(cwd) ?? null, folder(home))
  } catch {
    return null
  }
}

