// What this session shows of itself (pane.ts holds the logic): the line above its chat box, the session pane opening
// and refreshing, both hidden while screen share is on, and the pane's Open terminal.

import type { EngineInterface } from 'claude-code'
import type { Here } from './board.ts'
import { changedFor, listStamps, pidsOf } from './changes.ts'
import { live, note } from './live.ts'
import { PANE, PANE_TITLE, paneReadError, parseHere, TERMINAL_ASK } from './pane.ts'
import { writeOwn } from './ownfolder.ts'
import { configFolder, projectRoot, type Ran, readPid, runSessions, STATUS_LINE_TIMEOUT_MS } from './run.ts'
import { onFromText, readText, screenShareOn } from './screenshareflag.ts'

const PANE_REFRESH_MS = 2 * 60_000 // while the pane is open: ages move, and another session's change may not reach here
const PANE_STALE_MS = 5 * 60_000 // a timed read skipped as unchanged comes by then: its ages move (owner's cap)
const SCREEN_SHARE_POLL_MS = 2_000 // screen-share's own poll: turned on, the line and pane hide as its rows do
const SCREEN_SHARE_LOST_MS = 3 * SCREEN_SHARE_POLL_MS // an armed look this overdue was refused (M1): armed again
export const SCREEN_SHARE_HIDDEN = 'Screen share on: details hidden'
const TERMINAL_ASK_WAIT_MS = 10_000 // the extension looks every 3 s: an ask still there 10 s on was taken by none
const PANE_OPENED_KEY = 'paneOpened' // the conversations whose pane opened by itself: never again, a reload included
const PANE_OPENED_KEPT = 100
const TICK_LINE_FRESH_MS = 60_000 // the coordinator's line drawn from a tick this recently: a trigger reads none itself
const TICK_LINE_DUE_MS = 35_000 // nor with the next tick this near (register.ts CHANGE_GAP_MS, plus a beat's delay)

async function paneIsPlaced($: EngineInterface) {
  return (await $.ui.panes()).some(open => open.id === PANE && open.isPlaced)
}

// The tick's --pane: the pane placed and screen share off (D-F5: nothing read for a pane it would hide).
export async function paneWanted($: EngineInterface) {
  return (await paneIsPlaced($)) && !(await screenShareOn($))
}

// A tick's reading of the line (cycle.ts): `here` and `pane` (`here --json`) as those runs would answer; missing: not
// read. `number`: live.lineReads as the tick's run returned.
export type LineReading = { number: number; here?: Ran; pane?: Ran }

// The last tick whose reading the line drew: its number (live.tick), when, the conversation, whether the pane drew from it.
let tickLine: { tick: number; at: number; session: string; pane: boolean } | null = null

// Whether a tick draws the coordinator's line, so a trigger needs no run. Not when the last one drew none (it acted,
// or failed), in a new conversation, for a pane it did not read, nor with no line up (screen share just off).
async function tickDraws($: EngineInterface, pane: boolean): Promise<boolean> {
  if (live.dashboard === null || !live.lineShown || tickLine === null || (pane && !tickLine.pane)) return false
  if (tickLine.tick !== (live.tickRunning ? live.tick - 1 : live.tick) || tickLine.session !== await $.session.id()) return false
  const now = await $.clock.now()
  return now - tickLine.at < TICK_LINE_FRESH_MS || (live.dueAt !== null && Math.abs(live.dueAt - now) <= TICK_LINE_DUE_MS)
}

// The session's own line above its chat box (user 2026-10-15): `sessions.py here` prints it (job, clearance, next;
// the coordinator's day), nothing outside a /sessions project. Off the hook's path, one run at a time; asked for
// during a run, once more after it. An empty answer or a failed run clears the line. `given`: a tick's reading, drawn
// in place of a run when it holds what the pane's state needs; dropped when a run is under way (the run after it
// reads anew) or a reading begun after it was drawn already. None given: no run while a tick draws the line (tickDraws).
export function refreshStatusLine($: EngineInterface, given?: LineReading) {
  const ended = live.tick // with `given`: the tick that read it, ending now
  if (live.statusLineRunning) {
    live.statusLineAgain = true
    return
  }
  live.statusLineRunning = true
  $.clock.after(0, async () => {
    try {
      let reading = given
      do {
        live.statusLineAgain = false
        const taken = reading
        reading = undefined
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
        if (taken && taken.number < live.lineDrawn) continue
        await readPid($)
        const pane = await paneIsPlaced($)
        live.paneShown = pane
        const tick = taken?.here?.exitCode === 0 && (!pane || taken.pane) ? taken : undefined
        if (!taken && (await tickDraws($, pane))) continue
        const number = tick ? tick.number : ++live.lineReads
        if (pane && !tick) await stampPaneRead($)
        const ran = tick ? (pane ? tick.pane : tick.here) : await runSessions($, pane ? ['here', '--json'] : ['here'], STATUS_LINE_TIMEOUT_MS)
        const here = pane && ran ? await paneData($, ran) : undefined
        // the pane keeps its data under a warning; the line comes from plain `here`
        const plain = !pane ? ran : here !== undefined ? undefined : tick ? tick.here : await runSessions($, ['here'], STATUS_LINE_TIMEOUT_MS)
        live.lineDrawn = number
        await drawLine($, pane, here, plain)
        if (tick) tickLine = { tick: ended, at: await $.clock.now(), session: await $.session.id(), pane: here !== undefined }
      } while (live.statusLineAgain)
    } catch (error) {
      await note($, `status line failed: ${String(error).slice(0, 160)}`).catch(() => {})
    } finally {
      live.statusLineRunning = false
    }
  })
}

// A `here --json` answer kept for the pane; undefined when it gave none (why noted once per change).
async function paneData($: EngineInterface, ran: Ran) {
  const here = ran.exitCode === 0 ? parseHere(ran.stdout) : undefined
  if (here !== undefined) {
    live.here = here
    live.paneError = null
    return here
  }
  const error = paneReadError(ran)
  if (error !== live.paneError) await note($, `pane: ${error}`)
  live.paneError = error
  live.paneStamps = null // the next timed read tries again
  return undefined
}

// The line drawn from the pane's data, else from plain `here`'s first line; hidden while screen share is on.
async function drawLine($: EngineInterface, pane: boolean, here: Here | null | undefined, plain: Ran | undefined) {
  live.screenShare = await screenShareOn($) // j88 N2: the run above can take seconds; the flag may have flipped in it
  if (pane) $.ui.invalidate('ui.render')
  const line = here !== undefined ? here?.line ?? '' : plain?.exitCode === 0 ? plain.stdout.split('\n')[0].trim() : ''
  live.lineShown = !live.screenShare && line !== ''
  $.ui.status(live.lineShown ? line : undefined)
  await pollScreenShare($) // drawn now: looks while there is something to hide
  if (pane) await schedulePaneRead($)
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
    } else if (tickLine !== null && live.dashboard === null) { // the seat is gone: no tick draws its line any more
      tickLine = null
      refreshStatusLine($)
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
  await writeOwn($, file, ask)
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

// While the pane is open, a read every two minutes, skipped while the database and this project's session files are as
// listed when the last read began (changes.ts), yet never more than PANE_STALE_MS after it: the timer is the sooner of
// the two. The first read after it closed schedules none. The coordinator reads its line with every board already.
async function schedulePaneRead($: EngineInterface) {
  const now = await $.clock.now()
  if (live.paneTimer || live.dashboard !== null) return
  live.paneTimer = true
  const age = live.paneReadAt === null ? 0 : now - live.paneReadAt
  $.clock.after(Math.max(0, Math.min(PANE_REFRESH_MS, PANE_STALE_MS - age)), async () => {
    live.paneTimer = false
    if (await paneUnchanged($)) await schedulePaneRead($).catch(() => refreshStatusLine($))
    else refreshStatusLine($)
  })
}

async function paneStamps($: EngineInterface) {
  return listStamps($, `${await projectRoot($)}/.claude/session-roles`, `${await configFolder($)}/sessions`)
}

// As an own pane read begins (a tick's is the coordinator's): a change during the read shows at the next timed one.
async function stampPaneRead($: EngineInterface) {
  if (live.dashboard !== null) return
  live.paneReadAt = await $.clock.now()
  live.paneStamps = await paneStamps($).catch(() => null)
}

// The timed read may be skipped: the pane still placed, its last read begun under PANE_STALE_MS ago, and nothing it
// shows changed since (the last answer's `pids`). Unknown (unlistable, a failed read or look): read.
async function paneUnchanged($: EngineInterface) {
  try {
    const before = live.paneStamps
    if (before === null || live.paneReadAt === null || live.dashboard !== null) return false
    if ((await $.clock.now()) - live.paneReadAt >= PANE_STALE_MS || !(await paneIsPlaced($))) return false
    const after = await paneStamps($)
    return after !== null && !changedFor(before, after, pidsOf(live.here?.pids))
  } catch {
    return false
  }
}
