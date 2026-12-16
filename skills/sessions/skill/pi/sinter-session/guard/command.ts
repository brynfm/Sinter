// The command check, pure but for the disk it is handed (j363 D1): what a shell command, a search or a file tool call is
// refused for, from the raw text, the session's folder and home as the host gives them (a Windows `c:\x` too). One
// rule source: register.ts calls it for Claude Code's tools; the Pi extension runs byte-equal copies of this file and
// its imports (skills/sessions/skill/pi/sinter-session/guard/, pi_guard_copies.py in the sessions tests refreshes them).
// Imports only ./*.ts: the copies run where no mod kit is.
// Each disk lookup fails open on its own: a project lookup's error goes to onError and turns the git rules off for
// that folder, never the python rule. A throw anywhere else is a bug in the check: it reaches the caller (crash.ts).

import { parse, resolvePath, type Shell } from './shell.ts'
import { gitDirs, hookSkippingPushes, judge, type KindOf } from './rules.ts'
import { driveTool } from './drivesearch.ts'
import { sessionsMode } from './sessionsmode.ts'
import { envForgery } from './envforge.ts'
import { dbWrite, dbWriteFile, inSinterSource } from './dbwrite.ts'
import { claudeText, claudeWords } from './claudefiles.ts'
import { budgetFile, requestsFile, requestsLine } from './requests.ts'

export { gitDirs } from './rules.ts'
export { PI_STATE_ENV } from './requests.ts'
export { parse, type Command, type Parsed, type Shell } from './shell.ts'

export type FileKind = NonNullable<ReturnType<KindOf>>
// The disk as the check reads it; each call may throw (a path that cannot be read).
export type GuardFs = {
  exists: (path: string) => Promise<boolean>
  stat: (path: string) => Promise<FileKind>
  read: (path: string) => Promise<string>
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
const sessionsProject = async (fs: GuardFs, dir: string): Promise<boolean> => {
  const hit = known.get(dir)
  if (hit && Date.now() - hit.at < CACHE_MS) return hit.value
  let value = false
  let repo: string | undefined
  for (let d: string | undefined = dir; d !== undefined; d = parent(d)) {
    const git = join(d, '.git')
    if (await fs.exists(git)) {
      repo = (await fs.stat(git)) === 'dir' || (await sharedGitFile(fs, git)) ? d : undefined
      if (repo !== undefined) value = await fs.exists(join(d, AGREEMENT))
      break
    }
  }
  if (repo !== undefined && !value) {
    for (let d = parent(repo); d !== undefined && !value; d = parent(d)) value = await fs.exists(join(d, AGREEMENT))
  }
  known.set(dir, { at: Date.now(), value })
  return value
}

// G7 (final N4): the autonomous section's heading (sessions skill `HEADING`), a line of its own outside a ``` or ~~~
// fence, in CLAUDE.md at the root of the repository holding `dir` (the first folder up holding `.git`, a linked
// worktree's own too). No repository or no readable file: false, the push goes through.
const AUTONOMOUS_HEADING = '## Decisions: autonomous project'
const AUTONOMOUS_PUSH =
  'guard G7: this project is autonomous (its CLAUDE.md holds `## Decisions: autonomous project`): its pushes run ' +
  "unattended and the pre-push scan is their only secret check. Push without --no-verify or core.hooksPath."

const autonomousProject = async (fs: GuardFs, dir: string): Promise<boolean> => {
  try {
    for (let d = dir; ; ) {
      if (await fs.exists(join(d, '.git'))) {
        let fence = ''
        for (const line of (await fs.read(join(d, 'CLAUDE.md'))).split('\n')) {
          const bare = line.replace(/\s+$/, '')
          const marker = /^ {0,3}(```|~~~)/.exec(bare)?.[1] ?? ''
          if (fence !== '' || marker !== '') fence = fence === '' ? marker : marker === fence ? '' : fence
          else if (bare === AUTONOMOUS_HEADING) return true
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
): Promise<string | null> => {
  const switched = sessionsMode(command) // G6: raw text, needs no parse or disk
  if (switched) return switched
  const forged = envForgery(command) // j58 T8: raw text too; after G6, so G6 keeps its own text where it matches
  if (forged) return forged
  const written = dbWrite(command) // G9: raw text too; after G6 and envforge, so each keeps its own text
  if (written) return written
  const named = claudeText(command, folder(home)) // G10 raw half: before the parse, so a parse crash cannot hide it
  if (named) return named
  const capped = requestsLine(command, folder(cwd) ?? null, shell) // G11: the whole line, before the parse too
  if (capped) return capped
  const report = async (error: unknown) => {
    try {
      await onError(error)
    } catch {
      // Reporting is a courtesy: it never turns a lookup's fail-open into a refusal.
    }
  }
  const parsed = parseCommand(command, shell, { cwd: folder(cwd) ?? null, home: folder(home) })
  const worded = claudeWords(parsed) // G10 words half: each command's resolved words, no disk
  if (worded) return worded
  for (const dir of hookSkippingPushes(parsed)) if (await autonomousProject(fs, dir)) return AUTONOMOUS_PUSH
  const projects = new Map<string, boolean>()
  for (const dir of gitDirs(parsed)) {
    try {
      projects.set(dir, await sessionsProject(fs, dir))
    } catch (error) {
      await report(error)
    }
  }
  const sessionsAt = (dir: string) => projects.get(dir)
  // The rules ask what paths are (folder or file); each pass answers the paths the last one asked, until a
  // pass asks nothing new. A path that cannot be read stays unknown.
  const kinds = new Map<string, ReturnType<KindOf>>()
  for (let pass = 0; pass < 4; pass++) {
    const asked: string[] = []
    const deny = judge(parsed, sessionsAt, path => {
      if (!kinds.has(path)) asked.push(path)
      return kinds.get(path)
    })
    if (asked.length === 0) return deny
    for (const path of asked) kinds.set(path, await fs.stat(path).catch(() => undefined))
  }
  return judge(parsed, sessionsAt, path => kinds.get(path))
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

// G11 for the file tools (Write, Edit, MultiEdit, NotebookEdit): a write into a board's request folder or to Pi's
// budget file. piState: PI_STATE_ENV's value in the host's env. Fails open on any error, as judgeWalk.
export const judgeWrite = (
  cwd: string | null,
  home: string | undefined,
  path: string,
  piState?: string | null,
): string | null => {
  try {
    const at = folder(cwd) ?? null
    return requestsFile(at, folder(home), path) ?? budgetFile(at, folder(home), path, piState)
  } catch {
    return null
  }
}

// G9's file form for the file tools (Write, Edit, MultiEdit, NotebookEdit; Pi's write, edit): the refusal when one of
// the texts the call puts in the file writes the sessions database outside Sinter source (dbwrite.ts), else null. Each
// text judged alone. cwd, home: raw, as the host gives them; a relative path is read from cwd. A path that cannot be
// resolved (a variable, no folder; a UNC, \\?\ or \\wsl$ path, which resolvePath reads as none) is not Sinter source:
// its hit is refused even inside a checkout (tripwire grade; honest Sinter work sits on a local drive). exists is asked
// only on a hit; its error throws: the caller fails open (a guard error never blocks a write).
export const judgeFileText = async (
  exists: (path: string) => Promise<boolean>,
  cwd: string | null,
  home: string | undefined,
  path: string,
  texts: readonly string[],
): Promise<string | null> => {
  const isSinterSource = async (raw: string) => {
    const at = folder(cwd) ?? null
    const resolved = resolvePath(at, raw, folder(home), (at ?? raw).startsWith('/'))
    return resolved !== null && (await inSinterSource(resolved, exists))
  }
  for (const text of texts) {
    const deny = await dbWriteFile(path, text, isSinterSource)
    if (deny) return deny
  }
  return null
}
