// What this session shows of itself (pane.ts holds the logic): the line above its chat box, the session pane opening
// and refreshing, both hidden while screen share is on, and the pane's Open terminal.

import type { EngineInterface } from 'claude-code'
import { live, note } from './live.ts'
import { PANE, PANE_TITLE, paneReadError, parseHere, TERMINAL_ASK } from './pane.ts'
import { projectRoot, readPid, runSessions, STATUS_LINE_TIMEOUT_MS } from './run.ts'
import { onFromText, readText, screenShareOn } from './screenshareflag.ts'

const PANE_REFRESH_MS = 2 * 60_000 // while the pane is open: ages move, and another session's change may not reach here
const SCREEN_SHARE_POLL_MS = 2_000 // screen-share's own poll: turned on, the line and pane hide as its rows do
const SCREEN_SHARE_LOST_MS = 3 * SCREEN_SHARE_POLL_MS // an armed look this overdue was refused (M1): armed again
export const SCREEN_SHARE_HIDDEN = 'Screen share on: details hidden'
const TERMINAL_ASK_WAIT_MS = 10_000 // the extension looks every 3 s: an ask still there 10 s on was taken by none
const PANE_OPENED_KEY = 'paneOpened' // the conversations whose pane opened by itself: never again, a reload included
const PANE_OPENED_KEPT = 100

async function paneIsPlaced($: EngineInterface) {
  return (await $.ui.panes()).some(open => open.id === PANE && open.isPlaced)
}

// The session's own line above its chat box (user 2026-10-15): `sessions.py here` prints it (job, clearance, next;
// the coordinator's day), nothing outside a /sessions project. Off the hook's path, one run at a time; asked for
// during a run, once more after it. An empty answer or a failed run clears the line.
export function refreshStatusLine($: EngineInterface) {
  if (live.statusLineRunning) {
    live.statusLineAgain = true
    return
  }
  live.statusLineRunning = true
  $.clock.after(0, async () => {
    try {
      do {
        live.statusLineAgain = false
        if (!(await $.fs.exists(`${await projectRoot($)}/.claude/rules/sessions.md`))) return
        await openPaneUnasked($)
        await pollScreenShare($)
        live.screenShare = await screenShareOn($)
        if (live.screenShare) { // D-F5: the line and the pane hold job titles and requests
          $.ui.status(undefined)
          live.lineShown = false
          $.ui.invalidate('ui.render')
          continue
        }
        await readPid($)
        const pane = await paneIsPlaced($)
        live.paneShown = pane
        let ran = await runSessions($, pane ? ['here', '--json'] : ['here'], STATUS_LINE_TIMEOUT_MS)
        let line = ''
        const here = pane && ran.exitCode === 0 ? parseHere(ran.stdout) : undefined
        if (pane && here !== undefined) {
          live.here = here
          live.paneError = null
          line = here?.line ?? ''
        } else if (pane) { // the pane keeps its data under a warning; the line comes from plain `here`
          const error = paneReadError(ran)
          if (error !== live.paneError) await note($, `pane: ${error}`)
          live.paneError = error
          ran = await runSessions($, ['here'], STATUS_LINE_TIMEOUT_MS)
        }
        live.screenShare = await screenShareOn($) // j88 N2: the run above can take seconds; the flag may have flipped in it
        if (pane) $.ui.invalidate('ui.render')
        if (here === undefined && ran.exitCode === 0) line = ran.stdout.split('\n')[0].trim()
        live.lineShown = !live.screenShare && line !== ''
        $.ui.status(live.lineShown ? line : undefined)
        await pollScreenShare($) // drawn now: looks while there is something to hide
        if (pane) schedulePaneRead($)
      } while (live.statusLineAgain)
    } catch (error) {
      await note($, `status line failed: ${String(error).slice(0, 160)}`).catch(() => {})
    } finally {
      live.statusLineRunning = false
    }
  })
}

// D-F5: a look at the switch every SCREEN_SHARE_POLL_MS while there is something to hide (a line, a pane) or the
// switch is on; a change hides or brings back the line and the pane within a look. Nothing drawn: the looks rest, and
// the next line read or pane draw starts them (a session with no line pays no timer).
export async function pollScreenShare($: EngineInterface) {
  const now = await $.clock.now()
  if (live.screenSharePolled && now - live.screenShareArmedAt <= SCREEN_SHARE_LOST_MS) return
  live.screenSharePolled = armScreenShareLook($, now)
}

// M1: the engine can refuse timers for a period: a refused `after` never fires (or throws). The next line read or pane
// draw past SCREEN_SHARE_LOST_MS arms a new chain; a late look of the old one then ends there.
function armScreenShareLook($: EngineInterface, now: number): boolean {
  const chain = ++live.screenShareChain
  try {
    $.clock.after(SCREEN_SHARE_POLL_MS, () => lookAtScreenShare($, chain))
    live.screenShareArmedAt = now
    return true
  } catch {
    return false
  }
}

async function lookAtScreenShare($: EngineInterface, chain: number) {
  if (chain !== live.screenShareChain) return
  try {
    const on = onFromText(await readText($).catch(() => undefined))
    if (on !== live.screenShare) {
      live.screenShare = on
      if (on) {
        $.ui.status(undefined)
        live.lineShown = false
        $.ui.invalidate('ui.render')
      } else {
        refreshStatusLine($) // its line read starts the looks again
      }
    }
  } finally {
    // j88 N3: the kit gives no close event; a look asks whether the pane is still placed, so a closed one lets the looks rest.
    if (live.paneShown) live.paneShown = await paneIsPlaced($).catch(() => true)
    const drawn = live.screenShare === true || live.lineShown || live.paneShown
    live.screenSharePolled = drawn && armScreenShareLook($, await $.clock.now().catch(() => live.screenShareArmedAt))
  }
}

// The pane's Open terminal (user, 2026-10-16): an ask beside the board's data, which the Sinter extension takes
// and opens the session's terminal as the board's term does. A pane cannot reach VS Code itself (a Link draws only
// https:). Still there 10 s on: no window took it, and the pane says so.
export async function askTerminal($: EngineInterface, id: string) {
  const file = `${await projectRoot($)}/.claude/session-roles/dashboard/${TERMINAL_ASK}`
  const ask = JSON.stringify({ id, at: new Date(await $.clock.now()).toISOString() })
  await $.fs.write(file, ask)
  if (live.terminalNote !== null) {
    live.terminalNote = null
    $.ui.invalidate('ui.render')
  }
  await $.clock.sleep(TERMINAL_ASK_WAIT_MS)
  const left = await $.fs.read(file).catch(() => null)
  if (left !== ask) return // taken, or a later press's
  live.terminalNote = 'Terminal not opened: no VS Code window took the ask. Reload the VS Code window (the Sinter extension, sinter.sinter).'
  $.ui.invalidate('ui.render')
}

// j116: the session pane opens by itself once a conversation, where it docks beside the chat (VS Code alone: a
// terminal drawing the session too would get it inline), unless the option is off. Kept in the store, so closed by
// the person it stays closed, a /reload-plugins included. `/session-pane` opens it anywhere, at any time.
async function openPaneUnasked($: EngineInterface) {
  if (!live.paneOption || live.paneOpened) return
  const surfaces = await $.session.surfaces()
  if (!surfaces.includes('vscode') || surfaces.includes('terminal')) return
  live.paneOpened = true
  const id = await $.session.id()
  const opened = ((await $.store.get(PANE_OPENED_KEY)) as string[] | undefined) ?? []
  if (opened.includes(id)) return
  await $.store.set(PANE_OPENED_KEY, [...opened, id].slice(-PANE_OPENED_KEPT))
  await $.ui.open({ id: PANE, title: PANE_TITLE })
}

// While the pane is open, one read every two minutes; the first read after it closed schedules none. The
// coordinator reads its line with every board already.
function schedulePaneRead($: EngineInterface) {
  if (live.paneTimer || live.dashboard !== null) return
  live.paneTimer = true
  $.clock.after(PANE_REFRESH_MS, () => {
    live.paneTimer = false
    refreshStatusLine($)
  })
}
