// Raising one desktop notification (toast.ts builds the command), for the tick's notices and the remote switch.

import type { EngineInterface } from 'claude-code'
import type { Toast } from './decide.ts'
import { live, note } from './live.ts'
import { toastCommand } from './toast.ts'

// Linux with no desktop (a server reached over SSH): notify-send has nowhere to show.
export async function headless($: EngineInterface) {
  return live.platform === 'linux' && !(await $.env.get('DISPLAY')) && !(await $.env.get('WAYLAND_DISPLAY'))
}

// One toast, every caller's (MODS.md lists this one notification command). A failure is a note, never a throw: one
// failed notification must not stop the rest of the tick, the wake and the page still go out.
export async function showToast($: EngineInterface, toast: Toast) {
  const command = toastCommand($.plugin.root, toast, live.platform ?? 'other')
  if (command === null) {
    await note($, `no notifier on this system: ${toast.title}`)
    return
  }
  try {
    const ran = await $.process.run(command.argv, { env: command.env, timeoutMs: 20_000 })
    await note($, `notified: ${toast.title}${ran.exitCode === 0 ? '' : ` (failed, exit ${ran.exitCode})`}`)
  } catch (error) {
    await note($, `notify failed: ${toast.title}: ${String(error).slice(0, 120)}`)
  }
}
