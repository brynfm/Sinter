// Agent worktrees (CIDE #22): the Agent tool's `isolation: "worktree"` leaves `.claude/worktrees/agent-*` behind
// once an agent committed, each with its own build folder; nothing removed them (a Rust project 2026-10-28: 22,
// 114 GiB). After an Agent call of the main loop that asked for a worktree, or with such a tree in that folder, or in
// a workspace (its trees sit in its inner repositories), `sessions.py worktrees --brief` judges them (one copy of the
// rules, in Python); its line (nothing unmerged, removable, kept a day, too many) reaches the controller on that
// call's result, once per change. Fails open: a failure adds nothing and the call's own result stands (probe
// 2026-10-28: a throw after `next` returns the tool's result; the tool does not run again).

import type { EngineInterface, On } from 'claude-code'

const slashes = (path: string) => path.replace(/\\/g, '/')

// The /sessions skill's own rule: `python` on Windows, `python3` elsewhere.
async function python($: EngineInterface): Promise<string> {
  return (await $.env.get('OS')) === 'Windows_NT' ? 'python' : 'python3'
}

// Where the Sinter installer puts the skill: CLAUDE_CONFIG_DIR, else ~/.claude.
async function sessionsScript($: EngineInterface): Promise<string> {
  const home = slashes((await $.env.get('USERPROFILE')) ?? (await $.env.get('HOME')) ?? '')
  return `${slashes((await $.env.get('CLAUDE_CONFIG_DIR')) || `${home}/.claude`)}/skills/sessions/sessions.py`
}

// How a chat starts the script, or undefined: this machine has the mod without the skill. Declarations, not arrows: the
// kit follows $ past an import into nothing else.
export async function sessionsCommand($: EngineInterface): Promise<string | undefined> {
  const script = await sessionsScript($)
  return (await $.fs.exists(script)) ? `${await python($)} "${script}"` : undefined
}

// j232 (design D3): a workspace board root, whose agent trees sit in its inner repositories. A loose read: a false hit
// costs one quiet Python run, which decides by the agreement's own parse. Unreadable or absent: not one.
const isWorkspaceRoot = async ($: EngineInterface, root: string): Promise<boolean> => {
  try {
    return /Style:\s*workspace/.test(await $.fs.read(`${root}/.claude/rules/sessions.md`))
  } catch {
    return false
  }
}

const AGENT_PREFIX = 'agent-' // sessions_worktrees.AGENT_PREFIX: the only trees the script judges

// The Agent call's answer waits for the run: none where no agent's tree can be. An unreadable folder may hold one.
const mayHoldAgentTree = async ($: EngineInterface, root: string, isolated: boolean): Promise<boolean> => {
  const folder = `${root}/.claude/worktrees`
  if (!(await $.fs.exists(folder))) return false
  if (isolated) return true
  try {
    return (await $.fs.list(folder)).some(entry => entry.name.startsWith(AGENT_PREFIX))
  } catch {
    return true
  }
}

// The line for the project at `root`, or '' (no agent tree and no workspace, nothing to say, or the script failed).
// `isolated`: the call asked for `isolation: "worktree"`.
export const worktreeLine = async ($: EngineInterface, root: string, isolated: boolean): Promise<string> => {
  if (!(await mayHoldAgentTree($, root, isolated)) && !(await isWorkspaceRoot($, root))) return ''
  const ran = await $.process.run([await python($), await sessionsScript($), 'worktrees', '--brief'], {
    cwd: root,
    env: { SINTER_CALLER: 'mod' },
    timeoutMs: 60_000,
  })
  return ran.exitCode === 0 ? ran.stdout.trim() : ''
}

// j175 (proven 2026-11-25, Claude Code 2.1.330): Claude Code compares the session folder with git's worktree path
// case-sensitively; VS Code opens folders as `c:`, git says `C:`, so every isolation worktree is refused and left
// locked. A refusal whose two paths differ only in case gets this hint; none once Claude Code fixes the compare.
const REFUSAL = /Refusing to use (\S+) as an isolation worktree: git resolves its working tree to (\S+) \(/
// The two paths come from an agent's own text: only one that is a plain path in every shell goes into a command.
const PLAIN = /^[A-Za-z]:(\/[\p{L}\p{N}_.][\p{L}\p{N}_.+-]*)+$/u
export const driveCaseHint = (text: string | undefined): string => {
  const found = REFUSAL.exec(text ?? '')
  if (!found) return ''
  const asked = slashes(found[1] ?? '')
  const resolved = slashes(found[2] ?? '')
  if (asked === resolved || asked.toLowerCase() !== resolved.toLowerCase()) return ''
  if (!PLAIN.test(asked)) return ''
  const name = asked.split('/').pop() ?? ''
  return `Claude Code refused this worktree only because the drive letter case differs (${asked.slice(0, 2)} vs ` +
    `${resolved.slice(0, 2)}): its check is case-sensitive and VS Code opens folders with a lowercase drive. Run this ` +
    'agent without isolation, one builder at a time in the main tree; parallel builders need a session started with ' +
    "an uppercase drive (PowerShell: Set-Location 'C:\\<folder>'; claude). The refused worktree is left locked: " +
    `git worktree unlock "${asked}", then sessions.py worktrees --clean ${name}. (guard mod, j175)`
}

const resultText = (ran: { text?: string; result?: unknown }) =>
  ran.text ?? (typeof ran.result === 'string' ? ran.result : '')

export const registerWorktrees = (on: On) => {
  const told = new Map<string, string>() // project root -> the line last told there

  on('tool.call', { tool: 'Agent' }, async ($, e, next) => {
    const ran = await next(e)
    if (e.agentId !== undefined || ran.deny !== undefined) return ran // the controller's own calls only
    try {
      const hint = driveCaseHint(resultText(ran))
      const hinted = hint ? { ...ran, context: [...(ran.context ?? []), hint] } : ran
      const root = slashes(await $.session.root())
      const line = await worktreeLine($, root, (e as { isolation?: unknown }).isolation === 'worktree')
      const before = told.get(root)
      told.set(root, line) // '' too: a line that comes back after a quiet call is news again
      if (!line || before === line) return hinted
      return { ...hinted, context: [...(hinted.context ?? []), `${line} (guard mod)`] }
    } catch {
      return ran
    }
  }).catch(($, e, next) => next(e))
}
