// Own-tree hold (j497 T7): while this session's own processes burn more CPU threads than its limit, its next
// background shell call (`run_in_background: true`) is refused; a foreground call never is. Verdict: the session's own
// file (`<places>/own/<session id>.json`, sessions_own_load.py) when its look is under MIN_ELAPSED old, as busy itself
// reuses it, else `sessions.py busy --own --json` (diffs a look up to 120 s old, else samples 1 s in the call). Longer
// trust would carry a not-over past later starts, or an over past the processes' end (review F1). Fails open: any error, timeout, unreadable or missing file, or no verdict -> allowed.
// Blind spot: a foreground call that later moves to the background (past its timeout, drivesearch.ts:3) is not seen.
// Not a Pi copy (pi_guard_copies.py ROOTS): Codex and Pi hold through `busy` and testing.py only.
import type { EngineInterface, On } from 'claude-code'
import { SHELL_TOOLS } from './shell.ts'

export const OWN_TRUST_SECONDS = 5 // copy of sessions_own_load.MIN_ELAPSED (test_own_load_guard_copies.py)
const BUSY_TIMEOUT_MS = 5_000
const MACHINE_BUSY = 75 // busy's exit while over; 0 otherwise
const ADVICE = ' Run it in the foreground once they finish.'
const FALLBACK_LINE = "Held: this session's own processes are over their limit." // as testing.py own_hold
const SAFE_ID = /^[A-Za-z0-9_-]+$/ // a session id that names a file in the own folder, nothing above it

export type OwnVerdict = { over: boolean | null; line: string | null }

// The pure rule: a background shell call while over -> the refusal; anything else -> null.
export const ownLoadRefusal = (background: boolean, over: boolean | null, line: string | null): string | null =>
  background && over === true ? `${line || FALLBACK_LINE}${ADVICE}` : null

// sessions_own_load.HELD without names (never stored) and without the limit (not in the file).
const heldLine = (threads: number | null) =>
  `Held: this session's own processes use ${threads === null ? 'more' : threads.toFixed(1)} threads (over their ` +
  'limit). Wait for them to finish. Processes started detached (start /b, a double fork) are not counted.'

// The own file's verdict when its look is 0..OWN_TRUST_SECONDS old (strictly under, as update_own) and holds one.
export const fileVerdict = (text: string, nowSeconds: number): OwnVerdict | null => {
  try {
    const data = JSON.parse(text) as { at?: unknown; over?: unknown; threads?: unknown }
    if (typeof data.at !== 'number' || typeof data.over !== 'boolean') return null
    const age = nowSeconds - data.at
    if (!(age >= 0 && age < OWN_TRUST_SECONDS)) return null
    const threads = typeof data.threads === 'number' ? data.threads : null
    return { over: data.over, line: data.over ? heldLine(threads) : null }
  } catch {
    return null
  }
}

// `busy --own --json` output: {over, threads, limit, line}; anything else -> null.
export const busyVerdict = (exitCode: number, stdout: string): OwnVerdict | null => {
  if (exitCode !== 0 && exitCode !== MACHINE_BUSY) return null
  try {
    const data = JSON.parse(stdout) as { over?: unknown; line?: unknown }
    if (typeof data.over !== 'boolean') return null
    return { over: data.over, line: typeof data.line === 'string' ? data.line : null }
  } catch {
    return null
  }
}

const slashes = (path: string) => path.replace(/\\/g, '/')
// The kit takes only literal variable names (validate), so each read names its own.
const quiet = async (value: Promise<string | undefined>) => (await value.catch(() => undefined)) || ''

// The /sessions skill's rules (worktrees.ts): python by OS; the script under CLAUDE_CONFIG_DIR, else ~/.claude.
const homeFolder = async ($: EngineInterface) =>
  slashes((await quiet($.env.get('USERPROFILE'))) || (await quiet($.env.get('HOME'))))
const isWindows = async ($: EngineInterface) => (await quiet($.env.get('OS'))) === 'Windows_NT'
const sessionsScript = async ($: EngineInterface) => {
  const config = (await quiet($.env.get('CLAUDE_CONFIG_DIR'))) || `${await homeFolder($)}/.claude`
  return `${slashes(config)}/skills/sessions/sessions.py`
}

// Copy of sessions_machine.places_dir: SINTER_PLACES_DIR, else local state (test_own_load_guard_copies.py).
const placesDir = async ($: EngineInterface) => {
  const override = await quiet($.env.get('SINTER_PLACES_DIR'))
  if (override) return slashes(override)
  const home = await homeFolder($)
  if (!(await isWindows($))) return `${home}/.local/state/sinter/places`
  return `${slashes((await quiet($.env.get('LOCALAPPDATA'))) || `${home}/AppData/Local`)}/sinter/places`
}

const fromFile = async ($: EngineInterface, id: string): Promise<OwnVerdict | null> => {
  if (!SAFE_ID.test(id)) return null
  try {
    const text = await $.fs.read(`${await placesDir($)}/own/${id}.json`)
    return fileVerdict(text, (await $.clock.now()) / 1000)
  } catch {
    return null
  }
}

const fromBusy = async ($: EngineInterface, id: string): Promise<OwnVerdict | null> => {
  try {
    const ran = await $.process.run(
      [(await isWindows($)) ? 'python' : 'python3', await sessionsScript($), 'busy', '--own', '--json'],
      {
        cwd: await $.session.root(),
        env: { CLAUDE_CODE_SESSION_ID: id, SINTER_CALLER: 'mod' },
        timeoutMs: BUSY_TIMEOUT_MS,
      },
    )
    return busyVerdict(ran.exitCode, ran.stdout)
  } catch {
    return null
  }
}

// The session's verdict: a file look under OWN_TRUST_SECONDS old, else busy's; null = none (allowed).
const ownVerdict = async ($: EngineInterface): Promise<OwnVerdict | null> => {
  try {
    const id = await $.session.id()
    return (await fromFile($, id)) ?? (await fromBusy($, id))
  } catch {
    return null
  }
}

export const registerOwnLoad = (on: On) => {
  for (const { tool } of SHELL_TOOLS) {
    on('tool.call', { tool }, async ($, e, next) => {
      const background = (e as { run_in_background?: unknown }).run_in_background === true
      if (!background) return next(e)
      const found = await ownVerdict($)
      const deny = ownLoadRefusal(background, found?.over ?? null, found?.line ?? null)
      return deny ? { deny } : next(e)
    }).catch(($, e, next) => next(e))
  }
}
