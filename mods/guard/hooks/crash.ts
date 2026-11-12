// j112: what the guard does when its own check fails on a shell command. A throw = a bug in the check: the command
// went unjudged, so it is refused (fail closed). A timeout (HookBudget: a slow or dead disk) lets it through: slowness
// is no sign of a bad command. Disk errors inside the check stay fail open piece by piece (register.ts `verdict`).
// After CRASHES_BEFORE_OPEN throws in a row the guard opens until a command is judged again, so a guard broken for
// every command never locks a session out of the shell it needs to fix it. Every failure is logged either way.
// `onFailure: "block"` (2.1.295) is for settings command hooks; a mod's equivalent is its `.catch` (register.ts).

export const CRASHES_BEFORE_OPEN = 3

export const CRASHED =
  'guard: its check crashed on this command, so the command did not run (the error is in ' +
  '~/.claude/mods/guard-errors.log). Split it into simpler commands. If every command is refused this way, the guard ' +
  `is broken: it lets commands through after ${CRASHES_BEFORE_OPEN} crashes in a row; raise it for CIDE.`

export type CrashStreak = {
  failed: (kind: 'throw' | 'timeout') => string | null // the refusal, or null to let the command through
  judged: () => void
}

export const crashStreak = (): CrashStreak => {
  let throws = 0
  return {
    failed: kind => {
      if (kind !== 'throw') return null
      throws++
      return throws < CRASHES_BEFORE_OPEN ? CRASHED : null
    },
    judged: () => {
      throws = 0
    },
  }
}
