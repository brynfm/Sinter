// The guard (design §4): refuses shell commands (SHELL_TOOLS: Bash, PowerShell, Monitor) that break the shared-tree
// rules, and a search tool's walk over a whole drive. The judgement is command.ts (pure, given a disk; the Pi extension
// runs copies of it); this file wires it to the engine: the session's folder, home, the temp folder, the disk, the
// error log. A disk it cannot read lets the command through; a crash in its own check refuses the command (crash.ts,
// j112). Either leaves a line in the error log.

import type { EngineInterface, Register } from 'claude-code'
import { parse, SHELL_TOOLS, type Shell } from './shell.ts'
import { absolute, judgeCommand, judgeWalk, type GuardFs, type Owner, type Readings } from './command.ts'
import { consume, ownerState, ownerTurnEnded, registerOwner, TYPED_TAKEN } from './owner.ts'
import { registerCap } from './cap.ts'
import { registerWorktrees, sessionsCommand } from './worktrees.ts'
import { registerLeftovers } from './leftovers.ts'
import { registerBroadTests } from './broadtests.ts'
import { registerOwnLoad } from './ownload.ts'
import { commandOf, crashStreaks, shellCatch } from './crash.ts'

const LOG_LINES = 50
const streaks = crashStreaks()
const CRASH = Symbol('the check failed') // judgeCommand threw: the reading went unjudged (crash.ts)

// The engine's disk as command.ts reads it; temp: the system temp folder, where G2-G4 leave repositories alone; real:
// where a folder lands (the engine's resolving stat), so a link or an 8.3 name compares as what it is.
const guardFs = ($: EngineInterface, temp: string | null): GuardFs => ({
  exists: path => $.fs.exists(path),
  stat: async path => (await $.fs.stat(path)).kind,
  read: path => $.fs.read(path),
  temp,
  real: async path => {
    const landed = (await $.fs.stat(path, { resolve: true })).realPath
    if (landed === undefined) throw new Error(`no real path: ${path}`)
    return landed
  },
  sessions: () => sessionsCommand($),
})

// The system temp folder as Node's os.tmpdir() finds it: TEMP or TMP on Windows, TMPDIR else, `/tmp` on a host whose
// home is `/` rooted. Unreadable: null, no repository counts as scratch. The kit takes only literal variable names.
const tempFolder = async ($: EngineInterface, home: string | undefined): Promise<string | null> => {
  const read = (value: Promise<string | undefined>) => value.catch(() => undefined)
  if (home !== undefined && home.startsWith('/')) return (await read($.env.get('TMPDIR'))) || '/tmp'
  return (await read($.env.get('TEMP'))) || (await read($.env.get('TMP'))) || null
}

const rawHome = async ($: EngineInterface): Promise<string | undefined> =>
  (await $.env.get('USERPROFILE')) ?? (await $.env.get('HOME')) ?? undefined

const home = async ($: EngineInterface): Promise<string | undefined> => {
  const raw = await rawHome($)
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

// The session's folder as the engine gives it; unreadable: null (the git rules off), logged.
const sessionCwd = async ($: EngineInterface, command: string): Promise<string | null> => {
  try {
    return await $.session.cwd()
  } catch (error) {
    await log($, command, error)
    return null
  }
}

// Each disk piece fails open on its own (command.ts): no directory or no disk turns the git rules off, never the
// python rule. A throw anywhere else is a bug in the check: CRASH, and the dispatch refuses the command (crash.ts).
const verdict = async (
  $: EngineInterface,
  command: string,
  shell: Shell,
  readings: Readings,
  owner: Owner | undefined,
): Promise<string | null | typeof CRASH> => {
  try {
    const cwd = await sessionCwd($, command)
    const where = await rawHome($).catch(() => undefined)
    const fs = guardFs($, await tempFolder($, where))
    return await judgeCommand(fs, cwd, where, command, shell, error => log($, command, error), undefined, readings, owner)
  } catch (error) {
    await log($, command, error)
    return CRASH
  }
}

// G5 for the search tools (command.ts judgeWalk). Fails open on any error, the folder's read too.
const walkVerdict = async ($: EngineInterface, tool: string, path?: string, pattern?: string): Promise<string | null> => {
  try {
    return judgeWalk(await $.session.cwd(), await rawHome($).catch(() => undefined), tool, path, pattern)
  } catch {
    return null
  }
}

export const register: Register = (on, options) => {
  // `agentContextCap`'s default lives in plugin.json: the engine fills it in when unset and refuses to load
  // a non-number, so the fallback only guards a host that passes no options (CIDE #2).
  registerCap(on, typeof options.agentContextCap === 'number' ? options.agentContextCap : 0)
  registerWorktrees(on)
  registerLeftovers(on, ownerTurnEnded)
  registerBroadTests(on)
  registerOwnLoad(on)
  registerOwner(on)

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
      // heredoc body is not PowerShell commands); none certain -> every reading is judged. Certainty from the reading
      // before bash52 (j591); verdict judges both Bash readings (judgeCommand).
      const certain = shells.filter(shell => !parse(command, shell, { cwd: null }).uncertain)
      const picked = certain.length > 0 ? certain : shells
      // RR-M1: two shells -> each shell's reading before bash52 first, then the bash52 one, so a refusal BASE gave
      // keeps its text
      const passes: [Shell, Readings][] = picked.length === 1 ? [[picked[0], 'both']] : []
      for (const readings of picked.length > 1 ? (['before', 'bash52'] as const) : []) {
        for (const shell of picked) if (readings === 'before' || shell === 'bash') passes.push([shell, readings])
      }
      // j296 D1: the owner's typed commands lift G4 for the main loop's calls only; what this call matched is taken
      // once the whole call is allowed, never per reading.
      const typed = e.agentId === undefined ? ownerState.typed : null
      const used = new Set<string>()
      const owner = typed === null ? undefined : { text: typed.text, consumed: typed.consumed, used }
      // j112: one failed reading makes the whole dispatch a failure; only a dispatch judged whole ends the streak.
      for (const [shell, readings] of passes) {
        const deny = await verdict($, command, shell, readings, owner)
        if (deny === CRASH) {
          const refusal = streaks(tool).failed(command)
          return refusal ? { deny: refusal } : next(e)
        }
        if (deny) {
          streaks(tool).judged()
          return { deny }
        }
      }
      streaks(tool).judged()
      if (!consume(typed, used)) return { deny: TYPED_TAKEN }
      return next(e)
    }).catch(async ($, e, next) => {
      await log($, commandOf(e), next.error.message ?? next.error.kind)
      return shellCatch(tool, streaks, e, next)
    })
  }
}
