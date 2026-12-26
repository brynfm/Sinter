// The tick's sessions.py work in one start (`sessions.py tick --json`): the day roll, the board, advance and the
// coordinator's line, each part as its own command would have answered. Runs in the rollTheDay step's slot; the board
// read and the line at the tick's end take their parts from it. An installed sessions.py without `tick`: noted once,
// then this load runs the separate commands.

import type { EngineInterface } from 'claude-code'
import { live, note } from './live.ts'
import { ADVANCE_TIMEOUT_MS, advanceRead, advanceSent, movesPlaces } from './routinedone.ts'
import { type Ran, runSessions } from './run.ts'
import { type LineReading, paneWanted } from './sessionview.ts'
import { rollTheDay, takeRoll, type Tick } from './steps.ts'

// The tick holds the advance chain (it runs advance), so a Done's advance waits behind the whole run: given up at
// advance's own limit, a Done waits no longer than behind the tick's advance alone before. A working tick ends in
// seconds; past this the run counts as failed: a failed board read, the next tick tries again.
const TICK_TIMEOUT_MS = ADVANCE_TIMEOUT_MS
const MISSING = "invalid choice: 'tick'" // argparse's words, exit 2: the installed sessions.py is older than the mod
const MISSING_NOTE = 'sessions.py has no tick (older than the mod: run sinter.py install --harness claude): separate commands this load'

// A tick taken in. `board` always: a whole run that failed is a failed board read (`failed`).
export type Cycle = { roll?: Ran; board: Ran; advance?: Ran; line: LineReading; failed: boolean }

type Part = { exit: number; data?: unknown; error?: string }
const PART_NAMES = ['roll', 'board', 'advance', 'here', 'pane']

const isPart = (value: unknown): value is Part => {
  if (typeof value !== 'object' || value === null) return false
  const part = value as Part
  return Number.isInteger(part.exit) && (part.exit === 0 ? 'data' in part : typeof part.error === 'string')
}

// A part as its own command prints it (sessions.py _main): data as JSON, plain `here` its line or nothing; a
// failure's words as `{"error": ...}`, plain `here` as text.
const runOf = (part: Part, json: boolean): Ran => {
  if (part.exit !== 0) return { exitCode: part.exit, stdout: json ? JSON.stringify({ error: part.error }) : `${part.error}\n`, stderr: '' }
  if (json) return { exitCode: 0, stdout: `${JSON.stringify(part.data)}\n`, stderr: '' }
  return { exitCode: 0, stdout: typeof part.data === 'string' ? `${part.data}\n` : '', stderr: '' }
}

const failedCycle = (why: string, number: number): Cycle =>
  ({ board: { exitCode: 1, stdout: JSON.stringify({ error: why }), stderr: '' }, line: { number }, failed: true })

// `tick --json`'s run, or why it gave none, as a Cycle. `number`: the line reading's (live.lineReads as the run returned).
export const cycleOf = (ran: Ran | string, number: number): Cycle => {
  if (typeof ran === 'string') return failedCycle(ran, number)
  if (ran.exitCode !== 0) {
    const said = (ran.stderr.trim() || ran.stdout.trim()).split('\n').at(-1)?.trim().slice(0, 200) ?? ''
    return failedCycle(`tick --json exit ${ran.exitCode}${said ? `: ${said}` : ''}`, number)
  }
  let answer: unknown
  try {
    answer = JSON.parse(ran.stdout)
  } catch {
    return failedCycle(`tick --json printed no JSON: ${ran.stdout.trim().slice(0, 200)}`, number)
  }
  const parts = typeof answer === 'object' && answer !== null && !Array.isArray(answer) ? answer as Record<string, unknown> : null
  if (!parts || !isPart(parts.board) || PART_NAMES.some(name => name in parts && !isPart(parts[name])))
    return failedCycle('tick --json printed something that is not its answer', number)
  const part = (name: string, json: boolean) => {
    const found = parts[name]
    return isPart(found) ? runOf(found, json) : undefined
  }
  return {
    roll: part('roll', true), board: runOf(parts.board, true), advance: part('advance', true),
    line: { number, here: part('here', false), pane: part('pane', true) }, failed: false,
  }
}

// One `sessions.py tick --json`, given up after TICK_TIMEOUT_MS. A string: why it gave no run.
function tickOnce($: EngineInterface, pane: boolean): Promise<Ran | string> {
  return new Promise(resolve => {
    const timer = $.clock.after(TICK_TIMEOUT_MS, () => resolve('tick --json timed out'))
    runSessions($, pane ? ['tick', '--json', '--pane'] : ['tick', '--json'], TICK_TIMEOUT_MS).then(ran => {
      timer.cancel()
      resolve(ran)
    }, error => {
      timer.cancel()
      resolve(`tick --json failed: ${String(error).slice(0, 160)}`)
    })
  })
}

// In the advance chain: no other advance runs, so the board this tick reads saw every earlier one, and placeChanges
// is taken before this tick's own advance counts (a reopen after its own grant stays stale, review I1). Counted as
// advancePlan counts; a whole run that failed may have advanced (unknown): counted; no advance part: nothing. Null:
// no `tick` here.
async function tickTaken($: EngineInterface, tick: Tick, pane: boolean): Promise<Cycle | null> {
  tick.placeChanges = live.placeChanges
  const ran = await tickOnce($, pane)
  if (typeof ran !== 'string' && ran.exitCode === 2 && ran.stderr.includes(MISSING)) return null
  // Numbered as the run returns: its `here` part runs last, so a line run begun meanwhile read before it (review cut 1 F2).
  const cycle = cycleOf(ran, ++live.lineReads)
  if (cycle.advance ? movesPlaces(advanceRead(cycle.advance).advance) : cycle.failed) live.placeChanges++
  return cycle
}

// The rollTheDay step's slot. --pane only for a coordinator whose pane is placed and not hidden (only it gets the part);
// that state unreadable: no --pane, the cycle goes on (review cut 1 F3).
// The advance part acted on here, before any later step: its grants are in the database, so they go out whatever
// becomes of the tick (a step failing, the tick given up, the role gone), and no later than the board read sent them.
export async function runCycle($: EngineInterface, tick: Tick): Promise<number | undefined> {
  if (live.tickMissing) return rollTheDay($, tick)
  const pane = live.dashboard !== null && (await paneWanted($).catch(() => false))
  const run = live.advanceChain.then(() => tickTaken($, tick, pane))
  live.advanceChain = run.then(() => {}, () => {}) // no value: the chain would hold a second whole board (live.page has one)
  const cycle = await run
  if (cycle === null) {
    live.tickMissing = true
    await note($, MISSING_NOTE)
    return rollTheDay($, tick)
  }
  tick.cycle = cycle
  if (cycle.roll) await takeRoll($, cycle.roll).catch(error => note($, `day roll failed: ${String(error).slice(0, 160)}`))
  if (cycle.advance) tick.advance = await advanceSent($, advanceRead(cycle.advance))
  return undefined
}
