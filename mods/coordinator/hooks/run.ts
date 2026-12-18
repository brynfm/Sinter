// How the coordinator mod runs sessions.py as this session: the project root, the platform's python, Claude Code's
// process id, the config folder; the run timeouts its callers share.

import type { EngineInterface } from 'claude-code'
import { live, slashes } from './live.ts'
import type { Platform } from './toast.ts'

export const EVENT_TIMEOUT_MS = 6_000 // above the database's 5 s busy wait: a lock wait is no failure (R29)
export const STATUS_LINE_TIMEOUT_MS = 20_000 // tests/register-phone.test.ts reads it

// What a run's readers take: a real run, or a tick's part as its own command would have answered (cycle.ts).
export type Ran = { exitCode: number; stdout: string; stderr: string }

// The project root, never the working directory: a shell `cd` moves the latter (2026-10-14: the coordinator's
// `cd .claude/session-roles` stopped the board for good).
export async function projectRoot($: EngineInterface) {
  return slashes(await $.session.root())
}

// Windows names itself in OS; elsewhere `uname -s` says Linux or Darwin.
async function platformOf($: EngineInterface): Promise<Platform> {
  if ((await $.env.get('OS')) === 'Windows_NT') return 'windows'
  const ran = await $.process.run(['uname', '-s'], { timeoutMs: 15_000 })
  const name = ran.stdout.trim()
  return name === 'Linux' ? 'linux' : name === 'Darwin' ? 'mac' : 'other'
}

// The /sessions skill's own rule: `python` on Windows, `python3` elsewhere.
export const python = () => (live.platform === 'windows' ? 'python' : 'python3')

// sessions.py tells sessions apart by Claude Code's process id, which a mod's child does not inherit: the
// child's parent is the engine, so a python child's getppid() is it (probe, 2026-10-13). Read once, by the first
// tick, measure or event: a reading or call before the first tick needs it too (R32).
export async function readPid($: EngineInterface) {
  if (live.platform === null) live.platform = await platformOf($)
  if (live.pid === null) {
    const ran = await $.process.run([python(), '-c', 'import os;print(os.getppid())'], { timeoutMs: 15_000 })
    live.pid = ran.stdout.trim() || null
  }
}

export async function configFolder($: EngineInterface) {
  const home = slashes((await $.env.get('USERPROFILE')) ?? (await $.env.get('HOME')) ?? '')
  return slashes((await $.env.get('CLAUDE_CONFIG_DIR')) || `${home}/.claude`)
}

// Where the /sessions installer puts the skill: CLAUDE_CONFIG_DIR, else ~/.claude.
export async function sessionsScript($: EngineInterface) {
  return `${await configFolder($)}/skills/sessions/sessions.py`
}

// sessions.py run as this session: its id and Claude Code's process id say who asks (the coordinator's commands
// refuse anyone else). `caller`: the call log's SINTER_CALLER (sessions_calls.py); tool = the model's own call.
export async function runSessions($: EngineInterface, args: string[], timeoutMs = 60_000, stdin?: string,
  caller: 'tool' | 'mod' = 'mod') {
  const env: Record<string, string> = { CLAUDE_CODE_SESSION_ID: await $.session.id(), SINTER_CALLER: caller }
  if (live.pid) env.CLAUDE_PID = live.pid
  return $.process.run([python(), await sessionsScript($), ...args], {
    cwd: await projectRoot($),
    env,
    timeoutMs,
    ...(stdin === undefined ? {} : { stdin }),
  })
}
