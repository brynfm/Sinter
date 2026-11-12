// The guard (design §4): refuses shell commands (SHELL_TOOLS: Bash, PowerShell, Monitor) that break the shared-tree
// rules. Parsing and judging are pure (shell.ts, rules.ts); this file reads the session's directory and which repositories are set
// up for /sessions. A disk it cannot read lets the command through; a crash in its own check refuses the command
// (crash.ts, j112). Either leaves a line in the error log.

import type { EngineInterface, Register } from 'claude-code'
import { parse, resolvePath, SHELL_TOOLS, type Shell } from './shell.ts'
import { gitDirs, hookSkippingPushes, judge, type KindOf } from './rules.ts'
import { registerCap } from './cap.ts'
import { registerWorktrees } from './worktrees.ts'
import { driveTool } from './drivesearch.ts'
import { sessionsMode } from './sessionsmode.ts'
import { registerLeftovers } from './leftovers.ts'
import { crashStreak } from './crash.ts'

const CACHE_MS = 60_000
const LOG_LINES = 50
const known = new Map<string, { at: number; value: boolean }>()
const streak = crashStreak()

const join = (dir: string, name: string) => (dir.endsWith('/') ? dir + name : `${dir}/${name}`)

// Whether `dir` lies in a repository set up for /sessions: the first folder up holding `.git` also holds the
// agreement `sessions.py setup` writes. Outside any repository: false (git refuses there anyway). A `.git` file =
// linked worktree, one agent's own copy, not the shared tree: false (Fable review M12b).
const sessionsProject = async ($: EngineInterface, dir: string): Promise<boolean> => {
  const hit = known.get(dir)
  if (hit && Date.now() - hit.at < CACHE_MS) return hit.value
  let value = false
  for (let d = dir; ; ) {
    if (await $.fs.exists(join(d, '.git'))) {
      const git = await $.fs.stat(join(d, '.git'))
      value = git.kind === 'dir' && (await $.fs.exists(join(d, '.claude/rules/sessions.md')))
      break
    }
    const up = d.replace(/\/[^/]*$/, '')
    if (up === d || up === '') break
    d = up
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

const autonomousProject = async ($: EngineInterface, dir: string): Promise<boolean> => {
  try {
    for (let d = dir; ; ) {
      if (await $.fs.exists(join(d, '.git'))) {
        let fence = ''
        for (const line of (await $.fs.read(join(d, 'CLAUDE.md'))).split('\n')) {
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

// A folder the engine reports: Windows gives a drive path, Linux and macOS a `/` rooted one.
const absolute = (raw: string) => resolvePath(null, raw, undefined, raw.startsWith('/'))

const home = async ($: EngineInterface): Promise<string | undefined> => {
  const raw = (await $.env.get('USERPROFILE')) ?? (await $.env.get('HOME'))
  return raw ? (absolute(raw) ?? undefined) : undefined
}

const log = async ($: EngineInterface, command: string, error: unknown) => {
  try {
    const dir = await home($)
    if (!dir) return
    const path = `${dir}/.claude/mods/guard-errors.log`
    let old: string[] = []
    try {
      old = (await $.fs.read(path)).split('\n').filter(Boolean)
    } catch {
      // No log yet.
    }
    const line = `${new Date().toISOString()} ${String(error).slice(0, 200)} | ${command.slice(0, 200).replace(/\s+/g, ' ')}`
    await $.fs.write(path, [...old, line].slice(-LOG_LINES).join('\n') + '\n')
  } catch {
    // The log is a courtesy: a failure to write it must not turn into a refusal.
  }
}

// Each disk piece fails open on its own: no directory or no disk turns the git rules off, never the python rule.
// A throw anywhere else is a bug in the check: the command is refused (crash.ts).
const verdict = async ($: EngineInterface, command: string, shell: Shell): Promise<string | null> => {
  try {
    const deny = await judgeCommand($, command, shell)
    streak.judged()
    return deny
  } catch (error) {
    await log($, command, error)
    return streak.failed('throw')
  }
}

const judgeCommand = async ($: EngineInterface, command: string, shell: Shell): Promise<string | null> => {
  const switched = sessionsMode(command) // G6: raw text, needs no parse or disk
  if (switched) return switched
  let cwd: string | null = null
  try {
    cwd = absolute(await $.session.cwd())
  } catch (error) {
    await log($, command, error)
  }
  const parsed = parse(command, shell, { cwd, home: await home($).catch(() => undefined) })
  for (const dir of hookSkippingPushes(parsed)) if (await autonomousProject($, dir)) return AUTONOMOUS_PUSH
  const projects = new Map<string, boolean>()
  for (const dir of gitDirs(parsed)) {
    try {
      projects.set(dir, await sessionsProject($, dir))
    } catch (error) {
      await log($, command, error)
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
    for (const path of asked) kinds.set(path, (await $.fs.stat(path).catch(() => undefined))?.kind)
  }
  return judge(parsed, sessionsAt, path => kinds.get(path))
}

// G5 for the search tools. Fails open on any error, a crash too: a search the check could not judge runs (j112 kept
// the crash refusal to shell commands).
const walkVerdict = async ($: EngineInterface, tool: string, path?: string, pattern?: string): Promise<string | null> => {
  try {
    const cwd = absolute(await $.session.cwd())
    return driveTool(tool, path, pattern, cwd, await home($).catch(() => undefined))
  } catch {
    return null
  }
}

export const register: Register = (on, options) => {
  // `agentContextCap`'s default lives in plugin.json: the engine fills it in when unset and refuses to load
  // a non-number, so the fallback only guards a host that passes no options (CIDE #2).
  registerCap(on, typeof options.agentContextCap === 'number' ? options.agentContextCap : 0)
  registerWorktrees(on)
  registerLeftovers(on)

  on('tool.call', { tool: 'Glob' }, async ($, e, next) => {
    const deny = await walkVerdict($, 'Glob', e.path, e.pattern)
    return deny ? { deny } : next(e)
  }).catch(($, e, next) => next(e))

  on('tool.call', { tool: 'Grep' }, async ($, e, next) => {
    const deny = await walkVerdict($, 'Grep', e.path, undefined)
    return deny ? { deny } : next(e)
  }).catch(($, e, next) => next(e))

  // Every tool that runs a shell command (SHELL_TOOLS, D-F11); one whose shell is not stated is read as each.
  for (const { tool, shells } of SHELL_TOOLS) {
    on('tool.call', { tool }, async ($, e, next) => {
      const command = (e as { command?: unknown }).command
      if (typeof command !== 'string') return next(e)
      // M9: a tool read as two shells judges only the shells that read the text for certain, when some do (a Bash
      // heredoc body is not PowerShell commands); none certain -> every reading is judged.
      const certain = shells.filter(shell => !parse(command, shell, { cwd: null }).uncertain)
      for (const shell of certain.length > 0 ? certain : shells) {
        const deny = await verdict($, command, shell)
        if (deny) return { deny }
      }
      return next(e)
    }).catch(async ($, e, next) => {
      // The check threw outside `verdict` or overran its budget (crash.ts): a throw refuses, a timeout passes.
      // Once the tool was reached (`called`) nothing is refused after the fact.
      if (next.called) return next(e)
      const deny = streak.failed(next.error.kind)
      const command = (e as { command?: unknown }).command
      await log($, typeof command === 'string' ? command : '', next.error.message ?? next.error.kind)
      return deny ? { deny } : next(e)
    })
  }
}
