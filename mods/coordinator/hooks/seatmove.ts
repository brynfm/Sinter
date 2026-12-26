// The coordinator's seat moves between open chats (`sessions.py role release coordinator --to`). Here: every chat's look
// for an offer to it, its look for the user's backup, what the old holder is told once another chat has the seat, and the
// refusal of a move nobody asked for.
// Nothing sessions.py answers reaches the offered chat's prompt: its text is a constant.

import type { EngineInterface } from 'claude-code'
import { submitOwn } from './idle.ts'
import { live, MIN, note, slashes } from './live.ts'
import { readPid, runSessions } from './run.ts'
import { isShellTool, SESSIONS_TOOL } from './sessionstool.ts'
import { askStore, changedAt, mayAsk, storeFolder } from './storelook.ts'

export const SEAT_LOOK_SECONDS = 10

// The look for the backup coordinator: its mark is younger than BACKUP_MARK_MS while some chat looks.
const BACKUP_EVERY_MS = 5 * MIN
const BACKUP_MARK_MS = 4 * MIN
const BACKUP_TIMEOUT_MS = 60_000 // it may ring a chat outside Claude, which takes seconds

// By the holder, or for the user's backup: true for both.
export const SEAT_OFFERED = "This project's coordinator's seat is offered to you. Run `sessions.py role claim coordinator`, " +
  'then `sessions.py msg inbox`.'
// By the user's press in VS Code or typed code: a chat told before never to take the seat back must know whose act this is.
export const SEAT_MOVED_HERE = "The user moves the coordinator's seat to this chat. Run `sessions.py role claim coordinator`, " +
  'then `sessions.py msg inbox`.'

export const SEAT_WAKE = 'You coordinate this project, another chat waits for you, and you gave no sign for long. Run ' +
  '`sessions.py msg inbox` now. If you do nothing, the seat goes to the backup coordinator the user picked.'

// Every step in the coordinator's place runs only after a board naming this session its coordinator (the
// tick stops at readTheBoard otherwise; sessions.py refuses advance and grant to any other caller). The seat gone since
// the last read: said once, a note and the next prompt's context, until the seat is back. The mod claims nothing back.
export const SEAT_GONE = 'The coordinator mod: the board does not name this session the coordinator now, so the mod ' +
  "grants, sends and wakes nothing in the coordinator's place. `sessions.py board` or the sessions tool names who " +
  'holds the seat; the mod claims nothing back.'

// -- the look ---------------------------------------------------------------------------------------------------------

// `how`: this chat handed it over, the user moved it, or the user's backup took it by itself, for `kind`.
type Handed = { id: string; at: string; how: 'holder' | 'user' | 'backup'; kind: string }
type SeatMove = { made: string | null; isByUser: boolean; handed: Handed | null; wake: string | null }

const BY_USER = ['press', 'typed'] // sessions_seat_move.py BY_USER
const KINDS = ['closed', 'limit', 'silent'] // sessions_seat_silent.py KINDS
const WOKEN_AT = /^[\d:TZ.+-]{16,40}$/ // it tells one wake from the next, nothing more
const HANDED_AT = /^(?:\d{4}-\d\d-\d\d )?\d\d:\d\d$/ // the day stands before it once that is past

// Null: no look was made, ask again. `handed` goes into a prompt's context: a chat id's and a clock's shape alone.
export const readSeatMove = (exitCode: number, stdout: string): SeatMove | null => {
  if (exitCode !== 0) return null
  let answer: {
    mine?: unknown; made?: unknown; by?: unknown; wake?: unknown
    handed?: { id?: unknown; at?: unknown; by?: unknown; because?: unknown } | null
  } | null
  try {
    answer = JSON.parse(stdout)
  } catch {
    return null
  }
  if (typeof answer?.mine !== 'boolean' || (answer.mine && typeof answer.made !== 'string')) return null
  const { id, at, by, because } = answer.handed ?? {}
  const isHanded = typeof id === 'string' && /^[\w-]{1,64}$/.test(id) && typeof at === 'string' && HANDED_AT.test(at)
  const how = BY_USER.includes(String(by)) ? 'user' : by === 'backup' ? 'backup' : 'holder'
  const kind = KINDS.find(each => each === because) ?? ''
  return {
    made: answer.mine ? answer.made as string : null,
    isByUser: BY_USER.includes(String(answer.by)),
    handed: isHanded ? { id, at, how, kind } : null,
    wake: typeof answer.wake === 'string' && WOKEN_AT.test(answer.wake) ? answer.wake : null,
  }
}

const handedText = ({ id, at, how, kind }: Handed): string =>
  how === 'user' ? `The user moved the coordinator's seat to ${id} at ${at}: that chat coordinates now, not this one.`
    : how === 'backup' ? `The coordinator's seat went to ${id} at ${at}, the user's backup, because this chat did not answer` +
      `${kind && ` (${kind})`}. It coordinates now, not this chat. Do not take it back: the user can.`
      : `You handed the seat to ${id}; it has it since ${at}.`

// One file's time; a process only when that changed, or seatCheck asks. The stamp counts as seen only after a readable
// answer. Per conversation: another one in the same window (/clear, /resume) asks for itself.
export async function seatLook($: EngineInterface): Promise<void> {
  if (live.seatLooking) return
  live.seatLooking = true
  try {
    const id = await $.session.id()
    const mtimeMs = await changedAt($, `${await storeFolder($)}/seat.stamp`)
    const stamp = mtimeMs === null ? null : `${id} ${mtimeMs}`
    const isAsked = live.seatAsk
    if (!isAsked && (stamp === null || stamp === live.seatStamp)) return
    if (!mayAsk(live.seatRetry, stamp, await $.clock.now())) return
    const answer = await askStore($, live.seatRetry, 'seat', ['role', 'seat-move', '--json'], readSeatMove)
    if (answer === null) return
    if (await $.session.id() !== id) return // asked for the conversation before: the next look asks for this one
    live.seatStamp = stamp
    if (isAsked) live.seatAsk = false
    // A chat closed or silent when its seat was moved never saw it go: its own look says it, once.
    const { handed } = answer
    const move = handed && `${handed.how} ${handed.id} ${handed.at.slice(-5)}` // without the day, which comes in overnight
    const isTold = handed !== null && handed.how !== 'holder' && live.seatMovedTold === move
    if (isTold && live.seatNotice === SEAT_GONE) live.seatNotice = null
    if (handed && !isTold && (live.seatNotice === SEAT_GONE || handed.how !== 'holder')) {
      live.seatNotice = handedText(handed)
      live.seatMovedTold = move
    }
    if (answer.made !== null) {
      live.seatNotice = live.seatNoticeIn = null // that the seat went elsewhere: past, and it would stand beside the offer
      await offer($, answer.made, answer.isByUser)
    }
    if (answer.wake !== null) await wake($, answer.wake)
  } finally {
    live.seatLooking = false
  }
}

// One prompt per offer. Refused: the next look asks again.
async function offer($: EngineInterface, made: string, isByUser: boolean) {
  if (live.seatTold === made) return
  live.seatTold = made
  await note($, 'the seat is offered to this chat')
  submit($, isByUser ? SEAT_MOVED_HERE : SEAT_OFFERED, await $.clock.now(), () => {
    if (live.seatTold !== made) return
    live.seatTold = null
    live.seatStamp = null
  })
}

// One prompt per wake of a coordinator that gave no sign for long, before the user's backup gets its seat.
async function wake($: EngineInterface, woken: string) {
  if (live.seatWoken === woken) return
  live.seatWoken = woken
  await note($, 'this chat is asked for a sign, or the seat goes to the backup')
  submit($, SEAT_WAKE, await $.clock.now(), () => {
    if (live.seatWoken !== woken) return
    live.seatWoken = null
    live.seatStamp = null
  })
}

// Not awaited: it enters once the session is idle.
function submit($: EngineInterface, text: string, now: number, refused: () => void) {
  submitOwn($, text, now).then(result => {
    if (result.drop !== undefined) refused()
  }, refused)
}

// -- the look for the user's backup -----------------------------------------------------------------------------------

// Asks no model, so it runs in a chat at its limit too. The mark beside the store alone says whether a backup is picked
// and when any chat last looked: no mark, no process. A case that settles is looked at again by this same chat at the
// time sessions.py names, whatever the mark's age.
export async function backupLook($: EngineInterface): Promise<void> {
  if (live.backupLooking) return
  live.backupLooking = true
  try {
    const now = await $.clock.now()
    live.backupLookAt ??= now + apart(await $.session.id())
    if (now < live.backupLookAt) return
    const isAgain = live.backupAgain
    live.backupLookAt = now + BACKUP_EVERY_MS
    live.backupAgain = false
    const markedAt = await changedAt($, `${await storeFolder($)}/backup.stamp`)
    if (markedAt === null) return
    const age = now - markedAt // below 0: a clock set back, or a mark somebody touched
    if (!isAgain && age >= 0 && age <= BACKUP_MARK_MS) return
    await readPid($)
    const ran = await runSessions($, ['role', 'backup', '--look', 'mod', '--json'], BACKUP_TIMEOUT_MS)
    if (ran.exitCode !== 0) throw new Error(`exit ${ran.exitCode}: ${(ran.stderr + ran.stdout).trim()}`)
    const { again } = JSON.parse(ran.stdout) as { again?: unknown }
    if (typeof again !== 'number' || !(again > 0)) return
    live.backupAgain = true
    live.backupLookAt = now + Math.min(again * 1_000, BACKUP_EVERY_MS)
  } finally {
    live.backupLooking = false
  }
}

// Chats opened in one moment, as after a window's reload, would look in one moment each time, before any mark is new.
const apart = (id: string): number =>
  [...id].reduce((sum, letter) => (sum * 31 + letter.charCodeAt(0)) % 24, 0) * SEAT_LOOK_SECONDS * 1_000

// After each board read. An offer to a chat outside Claude writes no stamp, so the old holder asks unprompted.
export async function seatCheck($: EngineInterface, project: string, wasCoordinator: boolean) {
  live.seatFolder = `${slashes(project)}/.claude/session-roles` // a chat in a worktree: its own folder has no store
  if (live.dashboard) live.seatNotice = null
  if (live.dashboard || !wasCoordinator) return
  live.seatNotice ??= SEAT_GONE // one that waits already says more
  live.seatAsk = true
  await seatLook($).catch(() => {})
  await note($, live.seatNotice ?? SEAT_GONE)
}

// A turn ended: a notice that went in with one the API refused was read by nobody (a chat at its limit), so it waits on.
export const seatNoticeRead = (isRefused: boolean) => {
  if (isRefused) live.seatNotice ??= live.seatNoticeIn
  live.seatNoticeIn = null
}

// -- what never moves the seat ----------------------------------------------------------------------------------------

export const SEAT_AGENT_DENY = "Only this chat's own conversation hands over or takes the coordinator's seat, never an " +
  'agent: tell your caller.'
export const SEAT_WORD_DENY = "The coordinator's seat moves only on the user's word in this chat, and this turn holds " +
  'none from the last minutes: ask the user to say it now, in plain words.'
// Asked by the model it would claim what waits, and the prompt that starts the chat would never come.
export const WAKE_DENY = "`sessions.py wake` is the coordinator mod's own question and would use up what is meant to start " +
  'this chat: read `sessions.py msg inbox` instead.'

type Prompt = { text: string; turnId?: string; origin?: { kind: string }; isMeta?: true; command?: unknown }
type Call = { tool: string; agentId?: string; command?: unknown; args?: unknown }

// The user's own words: narrower than question.ts's fromThePerson, whose kinds hold unnamed senders.
const SPOKEN_KINDS = ['composer', 'sdk', 'bridge']
const isSpoken = (e: Prompt) => e.isMeta !== true && SPOKEN_KINDS.includes(e.origin?.kind ?? '')

// A coordinator gets peers' messages all the time: one after the user's word refuses nothing, but the bound keeps a long
// turn the user began from carrying a peer's wish.
const SPOKEN_MINUTES = 10
const TYPED_OVER_KEPT = 10
const TYPED_OVER_MINUTES = 60 // one the running turn took in starts none: a later prompt in its words is not the user's

// Every prompt of register.ts goes in through here: the newest is kept until its turn's end, one that did not enter is
// not. The engine shows this mod none of its own prompts: their turns find none. A prompt typed over a running turn is
// seen here alone, though it may start the next turn: its text waits for that turn's start. So does a slash command's,
// which counts from there alone: most start no turn, so nothing would drop them before the next one, whoever's it is.
export async function enterPrompt<Entering extends Prompt, Result extends { drop?: string }>(
  $: EngineInterface, e: Entering, next: (e: Entering) => Promise<Result>,
): Promise<Result> {
  const now = await $.clock.now().catch(() => null)
  const before = live.newestPrompt
  const isCommand = e.command !== undefined
  const spoken = isSpoken(e) && !isCommand
  const seen = { isSpoken: spoken, spokenAt: spoken ? now : before?.spokenAt ?? null }
  live.newestPrompt = seen
  const mayStartLater = isSpoken(e) && (isCommand || e.turnId !== undefined) && e.text.trim() !== ''
  const typedOver = mayStartLater && now !== null ? { text: e.text, at: now } : null
  if (typedOver !== null) live.typedOver = [...live.typedOver, typedOver].slice(-TYPED_OVER_KEPT)
  let hasEntered = false
  try {
    const result = await next(e)
    hasEntered = result.drop === undefined
    return result
  } finally {
    if (!hasEntered && live.newestPrompt === seen) live.newestPrompt = before
    if (!hasEntered) live.typedOver = live.typedOver.filter(kept => kept !== typedOver)
  }
}

// A main turn starts, by a prompt typed over the one before or not. More may follow the typed text, as a line of its own.
export const turnStarted = (text: string, now: number) => {
  live.typedOver = live.typedOver.filter(kept => now - kept.at <= TYPED_OVER_MINUTES * MIN)
  const typed = live.typedOver.find(kept => text === kept.text) ??
    live.typedOver.find(kept => text.startsWith(kept.text) && /^\s/.test(text.slice(kept.text.length)))
  if (typed === undefined) return
  live.typedOver = live.typedOver.filter(kept => kept !== typed)
  live.newestPrompt = { isSpoken: true, spokenAt: now }
}

const FLAGS = ['--takeover', '--dry-run', '--unfinished'] // `role claim` and `role release`: the options with no value
const isFlag = (word: string) => word.length > 2 && FLAGS.some(flag => flag.startsWith(word)) // argparse takes a prefix

type SeatVerb = 'wake' | 'release' | 'claim' // the strictest first
const STRICTEST: readonly SeatVerb[] = ['wake', 'release', 'claim']

// `release` or `claim` where the words after `sessions.py` do that to the coordinator's role; `wake`, the mod's own.
const verbOf = (words: readonly string[]): SeatVerb | null => {
  const [role, verb, ...rest] = words
  if (role === 'wake') return role
  if (role !== 'role' || (verb !== 'release' && verb !== 'claim')) return null
  for (let at = 0; at < rest.length; at++) {
    const word = rest[at]!
    if (!word.startsWith('-')) return word === 'coordinator' ? verb : null
    if (!word.includes('=') && !isFlag(word)) at++ // its value, which may name the role in a note
  }
  return null
}

const WORD = /(?:"(?:\\"|`"|[^"])*"|'[^']*'|[^\s"';|&()<>])+|[\n;|&()<>]/g
const isScript = (word: string) => /(^|[\\/=])sessions\.py$/.test(word) || /^[$%]/.test(word) // `$S`: a path kept in a variable
const RUNS_TEXT = /^(?:-\w*c|-command|\/c|eval)$/i // `bash -lc "..."`, `powershell -Command "..."`, `cmd /c "..."`

const verbInCommand = (command: string, isInner = false): SeatVerb | null => {
  const raw = command.replace(/[\\`]\r?\n/g, ' ').match(WORD) ?? []
  const words = raw.map(word => word.replace(/["'`]/g, ''))
  const found: (SeatVerb | null)[] = []
  for (let at = 0; at < words.length; at++) {
    if (isScript(words[at]!)) {
      const end = words.findIndex((word, later) => later > at && /^[\n;|&()<>]$/.test(word))
      found.push(verbOf(words.slice(at + 1, end < 0 ? undefined : end)))
    } else if (!isInner && RUNS_TEXT.test(words[at]!) && /^["']/.test(raw[at + 1] ?? '')) {
      found.push(verbInCommand(raw[at + 1]!.slice(1, -1).replace(/[\\`]"/g, '"'), true))
    }
  }
  return STRICTEST.find(verb => found.includes(verb)) ?? null
}

// A match on the command's words, as remote.ts's: it stops a slip, not a determined caller.
export const seatVerb = (e: Call): SeatVerb | null => {
  if (isShellTool(e.tool) && typeof e.command === 'string') return verbInCommand(e.command)
  if (e.tool === SESSIONS_TOOL && Array.isArray(e.args)) return verbOf(e.args.map(String))
  return null
}

export async function seatRefusal($: EngineInterface, e: Call): Promise<string | null> {
  const verb = seatVerb(e)
  if (verb === null) return null
  if (verb === 'wake') return WAKE_DENY
  if (e.agentId !== undefined) return SEAT_AGENT_DENY
  if (verb === 'claim' || live.newestPrompt?.isSpoken) return null
  const spokenAt = live.newestPrompt?.spokenAt ?? null
  const now = await $.clock.now().catch(() => null)
  return spokenAt !== null && now !== null && now - spokenAt <= SPOKEN_MINUTES * MIN ? null : SEAT_WORD_DENY
}
