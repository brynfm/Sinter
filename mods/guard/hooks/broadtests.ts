// A broad direct pytest run in a project with a test map is refused and sent to the runner (testing.py): the runner
// reuses passes, records, and lets one heavy run at a time on the machine; a direct run skips all three. Up to
// NAMED_FILES files, `::`, `-k` and the like stay: red-green work on a few tests. No parse of another runner's
// command reaches here (testing.py starts pytest itself). Fails open: a preference, not a safety rule.
// The rule itself: broadpytest.ts (shared with the Pi extension); this file hooks it into Claude's shell tools.
import type { EngineInterface, Register } from 'claude-code'
import { SHELL_TOOLS } from './shell.ts'
import { broadTestsRefusal, mentionsPytest, type TestsDisk } from './broadpytest.ts'

const disk = ($: EngineInterface): TestsDisk => ({
  exists: path => $.fs.exists(path),
  stat: async path => (await $.fs.stat(path)).kind,
  read: path => $.fs.read(path),
})

export const registerBroadTests = (on: Parameters<Register>[0]) => {
  for (const { tool, shells } of SHELL_TOOLS) {
    on('tool.call', { tool }, async ($, e, next) => {
      const command = (e as { command?: unknown }).command
      if (typeof command !== 'string' || !mentionsPytest(command)) return next(e)
      const raw = await $.session.cwd().catch(() => null)
      for (const shell of shells) {
        const deny = await broadTestsRefusal(disk($), raw, command, shell)
        if (deny) return { deny }
      }
      return next(e)
    }).catch(($, e, next) => next(e))
  }
}
