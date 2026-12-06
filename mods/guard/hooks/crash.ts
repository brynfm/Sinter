// j112: what the guard does when its own check fails on a shell command: a throw, or a timeout (HookBudget counts
// only the hook's own code, never its waits on `$` or `next`: a timeout is a runaway check, never a slow disk). Either
// way the command went unjudged: it is refused (fail closed). Disk errors inside the check stay fail open piece by
// piece (register.ts `judgeCommand`).
// Breaker: per tool, once CRASHES_BEFORE_OPEN different commands fail in a row with no whole dispatch judged between,
// the guard lets that tool's commands through until one is judged again: a guard broken for every command never
// locks a session out of the shell it needs to fix it. A retried command never counts twice, so a retry cannot beat
// the refusal. Every failure is logged either way.
// Known limit (j112 review M4): the streak lives in the mod's worker; a command that kills the worker starts it again
// at zero, so that one command stays refused.
// `onFailure: "block"` is for settings hooks: command, HTTP (2.1.295), `mcp_tool` (2.1.328); without it a Code Mode
// PreToolUse error no longer refuses (2.1.329). A mod's equivalent is its `.catch` (shellCatch). Sinter's settings hooks
// (settings/shared.json) stay fail open: none guards; the AskUserQuestion one only reroutes a dialog (j135).

export const CRASHES_BEFORE_OPEN = 3

export const CRASHED =
  'guard: its check failed on this command (a crash or a runaway check), so the command did not run (the error is ' +
  'in ~/.claude/mods/guard-errors.log). Do not retry it unchanged: split it into simpler commands. If different ' +
  'commands keep being refused this way, the guard is broken: raise it for Sinter.'

export type CrashStreak = {
  failed: (command: string) => string | null // the refusal, or null to let the command through
  judged: () => void // a whole dispatch was judged with no failure
}

export const crashStreak = (): CrashStreak => {
  const crashed = new Set<string>()
  return {
    failed: command => {
      if (crashed.size < CRASHES_BEFORE_OPEN) crashed.add(command)
      return crashed.size < CRASHES_BEFORE_OPEN ? CRASHED : null
    },
    judged: () => crashed.clear(),
  }
}

export type Streaks = (tool: string) => CrashStreak

export const crashStreaks = (): Streaks => {
  const byTool = new Map<string, CrashStreak>()
  return tool => {
    let streak = byTool.get(tool)
    if (!streak) byTool.set(tool, (streak = crashStreak()))
    return streak
  }
}

type Failed = { readonly called: boolean }

// A shell tool's `.catch` (register.ts logs the failure first): the hook threw outside `judgeCommand` or overran its
// budget. Once the tool was reached (`called`) nothing is refused after the fact.
export const shellCatch = <E, R>(tool: string, streaks: Streaks, e: E, next: ((e: E) => R) & Failed): R | { deny: string } => {
  if (next.called) return next(e)
  const deny = streaks(tool).failed(commandOf(e))
  return deny ? { deny } : next(e)
}

export const commandOf = (e: unknown): string => {
  const raw = (e as { command?: unknown } | null | undefined)?.command
  return typeof raw === 'string' ? raw : ''
}
