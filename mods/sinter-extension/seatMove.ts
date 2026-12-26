// The coordinator's seat on its way to another chat, there or not yet started: said once per window, and one question when
// the chat it goes to is a closed Claude chat (a new chat's own question is offers.ts's). `sessions.py offer --json` says it all (offers.ts reads it): data, checked field by field, and
// silence for what is not whole. The press here opens a chat, never moves the seat (seatPress.ts does). Kept apart from `vscode` (all injected).
'use strict'

import type { BoardApi } from './board'
import type { OffersApi } from './offers'

const { oneLine, SESSION_ID, NOT_NOW }: OffersApi = require('./offers.js')
const { BY_HAND }: BoardApi = require('./board.js')

const READ_AGAIN_MS = 10_000 // a take touches no nudge file: read while an offer is open
const OPEN_FOR_MAX_MS = 3600_000 // far past an offer's life (sessions_seat_move.py): damaged data reads no longer than this
const OPEN_IT = 'Open it'
const PRESS_OPENS_MS = 60_000 // the window of the press opens that chat at once: so long none asks (sessions_seat_start.py PRESS_SECONDS)
const LATE_TRIES = 3 // further reads while those after the offer's end fail
const LABEL_MAX = 60
const WHY_MAX = 200
const QUOTES = /["\u00ab\u00bb\u201c-\u201f\u2033\uff02]/g

// harness_table.json's labels, each tool's chat ids, the words for one that is not there yet (sessions_seat_move.py
// NEW_CHAT), and how such a chat can have come in (LET_IN).
const TOOLS: Record<string, { label: string; id: RegExp; fresh: string; letIn: string[] }> = {
  claude: { label: 'Claude Code', id: /^[1-9]\d{0,9}$/, fresh: 'a new Claude chat', letIn: ['start'] },
  codex: { label: 'Codex', id: /^codex-[0-9a-f]{8}$/, fresh: 'a new Codex chat', letIn: ['code', 'trust', 'start', 'press'] },
}
const LET_IN: Record<string, string> = {
  code: ', let in by a code', trust: ", let in by the folder's trust switch", start: ', started by your press',
  press: ', let in by your press',
}

export type Chat = { id: string; label: string; tool: string } // id '': a new chat, until it has taken the seat
// `pressed`: the user moved it, not the holder; `typed`: by a code typed in a terminal, else by a press in VS Code;
// `backup`: neither, the user's backup takes it by itself. `by` null: nobody held it.
type Open = { key: string; // the offer's time alone: a merge of rows renames its chats
  to: Chat; by: Chat | null; at: number; pressed: boolean; typed: boolean; backup: boolean; ends: number; closedClaude: string | null }
type Last = { key: string; to: Chat; by: Chat | null; at: number; pressed: boolean; typed: boolean; letIn: string | null; why: string | null }
type Seat = { open: Open | null; last: Last | null }
export type SeatMoveHost = {
  folder: () => string | null // the board this window holds now
  read: (folder: string) => Promise<unknown> // offers.ts seatNow: queued there, and handed to `look` as well
  says: () => boolean // false: claudeBoard.notify is never
  tell: (text: string) => void
  ask: (text: string, ...buttons: string[]) => PromiseLike<string | undefined>
  open: (id: string, label: string, folder: string) => void // reopen.ts openForSeat
  status: (text: string) => void
  declined: () => string[] // answered Not now in any window
  decline: (key: string) => void
}

const fields = (value: unknown): Record<string, unknown> | null =>
  value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : null

// sessions_seat.py seat_name: `<id> (<label>, <tool>)`, or `<id> (<tool>)` where the label is held back.
const toolOf = (tool: unknown) => (typeof tool === 'string' && Object.hasOwn(TOOLS, tool) ? TOOLS[tool] : null)
const chatNamed = (name: unknown, tool: unknown): Chat | null => {
  const known = toolOf(tool)
  if (!known || typeof name !== 'string' || !name.endsWith(')')) return null
  const at = name.indexOf(' (')
  const id = name.slice(0, at)
  if (at < 0 || !known.id.test(id)) return null
  const inside = name.slice(at + 2, -1)
  if (inside === known.label) return { id, label: '', tool: known.label }
  return inside.endsWith(`, ${known.label}`)
    ? { id, label: oneLine(inside.slice(0, -known.label.length - 2)).trim(), tool: known.label } : null
}
const newChat = (name: unknown, tool: unknown): Chat | null => {
  const known = toolOf(tool)
  return known && name === known.fresh ? { id: '', label: '', tool: known.label } : null
}
const NOBODY = 'nobody' // sessions_seat_move.py
// Who had the seat; null: nobody; undefined: that cannot be told.
const formerNamed = (name: unknown): Chat | null | undefined =>
  name === NOBODY ? null : chatNamed(name, 'claude') || chatNamed(name, 'codex') || undefined

// `2026-01-31T09:30:00+0100`, as sessions_seat_move.py stamps it.
const moment = (value: unknown): number | null => {
  const parts = typeof value === 'string' ? /^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)([+-]\d\d)(\d\d)$/.exec(value) : null
  const at = parts ? Date.parse(`${parts[1]}${parts[2]}:${parts[3]}`) : NaN
  return Number.isNaN(at) ? null : at
}

const chatsOf = (move: Record<string, unknown>): Pick<Open, 'key' | 'to' | 'by' | 'at' | 'pressed' | 'typed' | 'backup'> | null => {
  const { pressed = false, typed = false, backup = false } = move // an older Sinter says nothing of these
  if (typeof pressed !== 'boolean' || typeof typed !== 'boolean' || typeof backup !== 'boolean' || (typed && !pressed) || (backup && pressed)) return null
  const to = move.to === null ? newChat(move.name, move.tool) : chatNamed(move.name, move.tool)
  const by = formerNamed(move.by)
  if (by === undefined || (by === null && !pressed)) return null // nobody hands nothing over
  const at = moment(move.at)
  return to && at !== null && to.id === (move.to ?? '') ? { key: String(at), to, by, at, pressed, typed, backup } : null
}

const parseOpen = (value: unknown): Open | null => {
  const move = fields(value)
  const chats = move && chatsOf(move)
  const ends = move && moment(move.ends)
  if (!move || !chats || ends === null) return null
  const closed = move.tool === 'claude' && chats.to.id && typeof move.closedClaude === 'string' && SESSION_ID.test(move.closedClaude)
  return { ...chats, ends, closedClaude: closed ? move.closedClaude as string : null }
}

// Not said: a move whose sentence is true no longer (`holds`), that hides how a chat outside Claude was let in, or that
// names no chat which took the seat; nor the backup's: seatBackup.ts says that one, and one it did not take changed nothing.
const parseLast = (value: unknown): Last | null => {
  const move = fields(value)
  const chats = move && chatsOf(move)
  if (!move || !chats || chats.backup || move.holds !== true) return null
  const why = typeof move.why === 'string' ? oneLine(move.why).trim() : null
  if (move.why !== null && (!why || why.length > WHY_MAX)) return null
  const letIn = typeof move.letIn === 'string' && toolOf(move.tool)?.letIn.includes(move.letIn) ? move.letIn : null
  if (move.letIn !== letIn || (why === null && (!chats.to.id || (letIn === null && move.tool !== 'claude')))) return null
  return { ...chats, letIn, why }
}

const parseSeat = (value: unknown): Seat | null => {
  const seat = fields(value)
  return seat && { open: parseOpen(seat.open), last: parseLast(seat.last) }
}

// The id first, the label quoted and with no quote of its own: a chosen label cannot pass for our words.
const quoted = (label: string): string =>
  `"${(label.length > LABEL_MAX ? `${label.slice(0, LABEL_MAX - 1)}…` : label).replace(QUOTES, "'")}"`
const shown = ({ id, label, tool }: Chat): string => (label ? `${id} (${quoted(label)}, ${tool})` : `${id} (${tool})`)

// A press that started the chat too is said once.
const byUser = (typed: boolean, letIn: string | null): string =>
  `by your ${typed ? 'typed code' : 'press'}${letIn && letIn !== 'start' ? `; it was${LET_IN[letIn].slice(1)}` : ''}`
const lastText = ({ to, by, pressed, typed, letIn, why }: Last): string =>
  why !== null ? `The coordinator's seat ${by ? `stayed with ${shown(by)}` : 'is still empty'}: ${why}.`
    : pressed || !by ? `The coordinator is now ${shown(to)}, ${byUser(typed, letIn)}. ${by ? `Before: ${shown(by)}.` : 'Nobody held the seat before.'}`
    : `The coordinator is now ${shown(to)}${letIn ? LET_IN[letIn] : ''}, handed over by ${shown(by)}.`
const openText = ({ to, by, pressed, backup }: Open): string => {
  const chat = to.label ? `${to.id} (${quoted(to.label)})` : to.id
  if (backup) return `Your backup ${chat} is to take the coordinator's seat, and it is closed. Open it?`
  return pressed || !by ? `You chose ${chat} for the coordinator's seat, and it is closed. Open it?`
    : `${shown(by)} hands the coordinator's seat to ${chat}, which is closed. Open it?`
}

class SeatMove {
  declare host: SeatMoveHost
  declare since: number
  declare seen: Set<string> // offers this window saw open: their end is news, however old the offer
  declare said: Set<string>
  declare asked: Set<string>
  declare folder: string | null
  declare until: number // the open offer's end, until a read begun after it has answered; 0: none
  declare failed: number // reads in a row, begun after the end, that failed
  declare timer: ReturnType<typeof setTimeout> | null
  declare disposed: boolean

  constructor(host: SeatMoveHost) {
    this.host = host
    this.since = Math.floor(Date.now() / 1000) * 1000 // the stamps hold whole seconds
    this.seen = new Set()
    this.said = new Set()
    this.asked = new Set()
    this.folder = null
    this.until = 0
    this.failed = 0
    this.timer = null
    this.disposed = false
  }

  // Each answer of the script, whoever asked for it. `began`: when its read did. One begun before the offer's end may
  // answer after it and still say open, so it is never the last.
  look(folder: string, value: unknown, began: number): void {
    if (this.disposed || this.host.folder() !== folder) return
    const seat = parseSeat(value)
    this.folder = folder
    this.until = seat?.open && began < seat.open.ends && seat.open.ends < Date.now() + OPEN_FOR_MAX_MS ? seat.open.ends : 0
    this.failed = 0
    this.arm()
    if (seat?.open) {
      this.seen.add(seat.open.key)
      this.ask(seat.open, folder)
    } else if (seat?.last) this.say(seat.last)
  }

  // The nudge's own read failed, and a take makes no nudge: one more, or this window hears nothing of the move.
  unread(folder: string): void {
    if (this.disposed || this.timer || this.host.folder() !== folder) return
    this.folder = folder
    this.readLater()
  }

  arm(): void {
    clearTimeout(this.timer ?? undefined)
    this.timer = null
    if (!this.disposed && this.until) this.readLater()
  }

  // The one timer.
  readLater(): void {
    this.timer = setTimeout(() => {
      this.timer = null
      const { folder } = this
      if (!folder || this.host.folder() !== folder) return
      const began = Date.now()
      void this.host.read(folder).then(seat => {
        if (seat !== undefined || this.timer || !this.until) return // `look` took it, or no offer is known
        if (began < this.until || ++this.failed <= LATE_TRIES) this.arm()
      }, () => {})
    }, READ_AGAIN_MS)
    this.timer.unref?.() // never holds a process open (tests)
  }

  // An offer made before this window opened and never seen open here is old news. The trust switch: the user may never
  // have looked at that chat, so it is said with claudeBoard.notify on never, too.
  say(last: Last): void {
    if (this.said.has(last.key) || (last.at < this.since && !this.seen.has(last.key))) return
    this.said.add(last.key)
    if (this.host.says() || (last.why === null && last.letIn === 'trust')) this.host.tell(lastText(last))
  }

  ask(open: Open, folder: string): void {
    const { closedClaude, to } = open
    if (!closedClaude || this.asked.has(open.key) || (open.pressed && Date.now() < open.at + PRESS_OPENS_MS)) return
    this.asked.add(open.key)
    const answered = `${open.key} ${closedClaude}` // row numbers repeat across projects, conversations do not
    if (this.host.declined().includes(answered)) return
    void Promise.resolve(this.host.ask(openText(open), OPEN_IT, NOT_NOW)).then(async answer => {
      if (answer === NOT_NOW) this.host.decline(answered)
      if (answer !== OPEN_IT) return
      const said = await this.host.read(folder)
      if (this.disposed) return
      const now = parseSeat(said)?.open
      if (Date.now() >= open.ends || (said !== undefined && (now?.key !== open.key || now.closedClaude !== closedClaude)))
        this.host.status(`${to.id} was not opened: it runs already, or the offer of the seat to it is over.`)
      else if (said === undefined) {
        this.asked.delete(open.key) // the next reading asks again
        this.host.status(`${to.id} was not opened: the offer of the seat could not be read. If that chat is closed, ${BY_HAND}`)
      } else if (this.host.folder() !== folder)
        this.host.status(`${to.id} was not opened: this window shows another project now. In its own project, ${BY_HAND}`)
      else this.host.open(closedClaude, to.label, folder)
    }).catch(() => this.host.status(`Could not open ${to.id}.`))
  }

  dispose(): void {
    this.disposed = true
    this.arm()
  }
}

const api = { SeatMove, chatNamed, newChat, formerNamed, shown, quoted, fields, LET_IN, QUOTES, READ_AGAIN_MS, OPEN_IT }
module.exports = api
export type SeatMoveApi = typeof api
