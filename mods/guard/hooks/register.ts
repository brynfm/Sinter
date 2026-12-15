// The guard (design §4): refuses shell commands (SHELL_TOOLS: Bash, PowerShell, Monitor) that break the shared-tree
// rules, a file tool's write into a board's request folder or to Pi's budget file (G11, requests.ts), and a file tool's
// text that writes the sessions database (G9 file form, dbwrite.ts). The judgement is command.ts (pure, given a disk; the Pi extension runs copies of it); this file wires it to
// the engine: the session's folder, home, the disk, the error log. A disk it cannot read lets the command through; a
// crash in its own check refuses the command (crash.ts, j112). Either leaves a line in the error log.

import type { EngineInterface, Register } from 'claude-code'
import { parse, SHELL_TOOLS, type Shell } from './shell.ts'
import { absolute, judgeCommand, judgeFileText, judgeWalk, judgeWrite, type GuardFs } from './command.ts'
import { registerCap } from './cap.ts'
import { registerWorktrees } from './worktrees.ts'
import { registerLeftovers } from './leftovers.ts'
import { registerBroadTests } from './broadtests.ts'
import { commandOf, crashStreaks, shellCatch } from './crash.ts'
import { configDirOf, guardListOf, guardPathsFile, judgePrivatePaths, type GuardPaths, type Listing } from './privatepaths.ts'
import { judgePrivateWrite } from './privatewrites.ts'

const LOG_LINES = 50
const streaks = crashStreaks()
const CRASH = Symbol('the check failed') // judgeCommand threw: the reading went unjudged (crash.ts)

// The engine's disk as command.ts reads it.
const guardFs = ($: EngineInterface): GuardFs => ({
  exists: path => $.fs.exists(path),
  stat: async path => (await $.fs.stat(path)).kind,
  read: path => $.fs.read(path),
})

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

// A folder's entry names for G12's wildcard words; null: unreadable.
const listing = async ($: EngineInterface, folder: string): Promise<Listing> => {
  try {
    const entries: unknown = await $.fs.list(folder)
    if (!Array.isArray(entries)) return null
    return entries.flatMap(entry => (typeof entry?.name === 'string' ? [entry.name as string] : []))
  } catch {
    return null
  }
}

// G12's list (privatepaths.ts, Ruling F8): `<CLAUDE_CONFIG_DIR or ~/.claude>/sinter/guard-paths.json`, sessions.py
// writes it; paths null: off. Review F3: off (missing, unreadable, no JSON object) or a field no array (read as empty)
// is logged once per session (`noted`: the lines logged; fix 1, M7: the log keeps LOG_LINES).
const guardList = async (
  $: EngineInterface,
  where: string | undefined,
  noted: Set<string>,
  command: string,
): Promise<{ config: string | null; paths: GuardPaths | null }> => {
  const configEnv = await $.env.get('CLAUDE_CONFIG_DIR').catch(() => undefined)
  const file = guardPathsFile(configEnv, where)
  const note = async (problem: string): Promise<null> => {
    const line = `guard G12: ${file} ${problem}`
    if (!noted.has(line)) {
      noted.add(line)
      await log($, command, line)
    }
    return null
  }
  const config = configDirOf(configEnv, where)
  if (file === null) return { config, paths: null } // no home: no log either
  const text = await $.fs.read(file).catch(() => null)
  if (typeof text !== 'string') return { config, paths: await note('missing or unreadable; G12 off') }
  const list = guardListOf(text)
  if (list === null) return { config, paths: await note('holds no JSON object; G12 off') }
  if (list.odd.length > 0) await note(`${list.odd.map(name => `${name} is not an array`).join(', ')}; read as empty`)
  return { config, paths: list.paths }
}

// G12 for the shell (privatepaths.ts). A wildcard that could meet a mark: its folders listed, judged again. macOS
// folds case (fix 1, M6). A throw in the judgement itself reaches verdict's CRASH.
const privateVerdict = async ($: EngineInterface, cwd: string | null, where: string | undefined, command: string, shell: Shell, noted: Set<string>) => {
  const { config, paths } = await guardList($, where, noted, command)
  if (paths === null || paths.marked.length + paths.writeProtected.length === 0) return null
  const at = (raw: string | null | undefined) => (raw ? (absolute(raw) ?? undefined) : undefined)
  const parsed = parse(command, shell, { cwd: at(cwd) ?? null, home: at(where) })
  const fold = (await $.session.info().catch(() => undefined))?.platform === 'macos'
  const first = judgePrivatePaths(parsed, command, paths, { shell, fold, config })
  if (first === null || typeof first === 'string') return first
  const listings = new Map<string, Listing>()
  for (const folder of first.list) listings.set(folder, await listing($, folder))
  return judgePrivatePaths(parsed, command, paths, { shell, fold, config, listings })
}

// Each disk piece fails open on its own (command.ts): no directory or no disk turns the git rules off, never the
// python rule. A throw anywhere else is a bug in the check: CRASH, and the dispatch refuses the command (crash.ts).
const verdict = async ($: EngineInterface, command: string, shell: Shell, noted: Set<string>): Promise<string | null | typeof CRASH> => {
  try {
    const cwd = await sessionCwd($, command)
    const where = await rawHome($).catch(() => undefined)
    const judged = await judgeCommand(guardFs($), cwd, where, command, shell, error => log($, command, error))
    return judged ?? (await privateVerdict($, cwd, where, command, shell, noted))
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

// Each `key` of the objects in a list (MultiEdit's edits[].new_string); not a list: none.
const listed = (items: unknown, key: string): unknown[] =>
  Array.isArray(items) ? items.map(item => (typeof item === 'object' && item !== null ? (item as Record<string, unknown>)[key] : null)) : []

// G11 for the file tools (command.ts judgeWrite). Fails open on any error, the folder's read too. texts: what G9's file
// form reads, the text each call puts in the file.
const FILE_TOOLS = [
  { tool: 'Write', key: 'file_path', texts: (fields: Record<string, unknown>) => [fields.content] },
  { tool: 'Edit', key: 'file_path', texts: (fields: Record<string, unknown>) => [fields.new_string] },
  { tool: 'MultiEdit', key: 'file_path', texts: (fields: Record<string, unknown>) => listed(fields.edits, 'new_string') },
  { tool: 'NotebookEdit', key: 'notebook_path', texts: (fields: Record<string, unknown>) => [fields.new_source] },
] as const
const writeVerdict = async ($: EngineInterface, path: string): Promise<string | null> => {
  try {
    const cwd = await $.session.cwd().catch(() => null)
    // command.ts PI_STATE_ENV, spelled out: the kit takes only a literal name (it lists the variables a module reads).
    const piState = await $.env.get('SINTER_PI_STATE').catch(() => undefined)
    return judgeWrite(cwd, await rawHome($).catch(() => undefined), path, piState)
  } catch {
    return null
  }
}

// G12 for the file tools (privatewrites.ts, review F2): the guard list's own file refused whatever the list holds; its
// writeProtected entries when it reads. Fails open on any other error.
const privateWriteVerdict = async ($: EngineInterface, path: string, noted: Set<string>): Promise<string | null> => {
  try {
    const where = await rawHome($).catch(() => undefined)
    const { paths } = await guardList($, where, noted, path)
    const fold = (await $.session.info().catch(() => undefined))?.platform === 'macos'
    return judgePrivateWrite(path, await $.session.cwd().catch(() => null), where, paths, fold)
  } catch {
    return null
  }
}

// G9's file form (command.ts judgeFileText, as Pi's write and edit): the texts a file tool puts in a file; one not a
// string is skipped. Fails open on any error, the folder's read too (logged): a guard error never blocks a write.
const fileVerdict = async ($: EngineInterface, filePath: unknown, texts: unknown[]): Promise<string | null> => {
  const strings = texts.filter((text): text is string => typeof text === 'string')
  if (typeof filePath !== 'string' || strings.length === 0) return null
  try {
    const exists = (candidate: string) => $.fs.exists(candidate)
    return await judgeFileText(exists, await $.session.cwd(), await rawHome($).catch(() => undefined), filePath, strings)
  } catch (error) {
    await log($, filePath, error)
    return null
  }
}

export const register: Register = (on, options) => {
  // `agentContextCap`'s default lives in plugin.json: the engine fills it in when unset and refuses to load
  // a non-number, so the fallback only guards a host that passes no options (CIDE #2).
  registerCap(on, typeof options.agentContextCap === 'number' ? options.agentContextCap : 0)
  registerWorktrees(on)
  registerLeftovers(on)
  registerBroadTests(on)
  const noted = new Set<string>() // G12's list problems logged this session (guardList)

  on('tool.call', { tool: 'Glob' }, async ($, e, next) => {
    const deny = await walkVerdict($, 'Glob', e.path, e.pattern)
    return deny ? { deny } : next(e)
  }).catch(($, e, next) => next(e))

  on('tool.call', { tool: 'Grep' }, async ($, e, next) => {
    const deny = await walkVerdict($, 'Grep', e.path, undefined)
    return deny ? { deny } : next(e)
  }).catch(($, e, next) => next(e))

  for (const { tool, key, texts } of FILE_TOOLS) {
    on('tool.call', { tool }, async ($, e, next) => {
      const fields = e as Record<string, unknown>
      const path = fields[key]
      const written = typeof path === 'string' ? ((await writeVerdict($, path)) ?? (await privateWriteVerdict($, path, noted))) : null
      const deny = written ?? (await fileVerdict($, path, texts(fields)))
      return deny ? { deny } : next(e)
    }).catch(($, e, next) => next(e))
  }

  // Every tool that runs a shell command (SHELL_TOOLS, D-F11); one whose shell is not stated is read as each.
  for (const { tool, shells } of SHELL_TOOLS) {
    on('tool.call', { tool }, async ($, e, next) => {
      const command = (e as { command?: unknown }).command
      if (typeof command !== 'string') return next(e)
      // M9: a tool read as two shells judges only the shells that read the text for certain, when some do (a Bash
      // heredoc body is not PowerShell commands); none certain -> every reading is judged.
      const certain = shells.filter(shell => !parse(command, shell, { cwd: null }).uncertain)
      // j112: one failed reading makes the whole dispatch a failure; only a dispatch judged whole ends the streak.
      for (const shell of certain.length > 0 ? certain : shells) {
        const deny = await verdict($, command, shell, noted)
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
      return next(e)
    }).catch(async ($, e, next) => {
      await log($, commandOf(e), next.error.message ?? next.error.kind)
      return shellCatch(tool, streaks, e, next)
    })
  }
}
