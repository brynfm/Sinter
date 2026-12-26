// The coordinator cannot answer and somebody waits for it: VS Code asks by itself whether its seat moves. When to ask is
// Sinter's to say (`seatPress.silent` of `sessions.py offer --json`, sessions_seat_silent.py), and nothing else brings this
// question. Its button is the press, with no dialog after it; seatPress.ts makes the move, whose script checks the seat and
// the reason again. Here too: the window's own slow reading of that answer. Kept apart from `vscode` (all injected).
'use strict'

import type { Offered, OffersApi } from './offers'
import type { Press, SeatPressApi, Target } from './seatPress'
import type { SeatMoveApi } from './seatMove'

const { oneLine, SESSION_ID, NOT_NOW }: OffersApi = require('./offers.js')
const { shown, fields }: SeatMoveApi = require('./seatMove.js')
const { parsePress, clock, isNewChat, OTHER_PROJECT, NOT_KNOWN }: SeatPressApi = require('./seatPress.js')

const READ_EVERY_MS = 5 * 60_000 // each reading starts a Python; the reasons are counted in minutes
const SETTLE_MS = 5 * 60_000 // a window just opened may still bring the coordinator's own tab up
const BUTTONS_MAX = 3 // beside Not now; the command lists every chat
const WORDS_MAX = 200
const KINDS = ['empty', 'left', 'closed', 'limit', 'silent'] // sessions_seat_silent.py KINDS
const BY_CODE = 'Move the seat? The command "Move the Coordinator\'s Seat" opens a terminal with the line for it, and you type a code there.'
const MORE = 'More chats: the command "Move the Coordinator\'s Seat".'
const USER = 'user' // sessions_seat_silent.py

// by: who shut the coordinator out, a Claude chat's id or USER; backup: what is known of the user's backup, a sentence or '';
// isComing: that sentence says that it comes
type Silent = { kind: string; words: string; episode: string; waiting: number; since: string; reopen: string | null; by: string | null
  backup: string; isComing: boolean }
export type SeatAskHost = {
  folder: () => string | null // the board this window holds now
  isInFront: () => boolean
  read: (folder: string) => Promise<unknown> // offers.ts now: queued there, and handed to `look` as well
  readBehind: (folder: string) => Promise<Offered | null> // offers.ts nowBehind: queued there, handed to nobody
  isMoving: () => boolean // the command is under way (seatPress.ts), or a question or press of pressAsk.ts holds this one back
  ask: (text: string, ...buttons: string[]) => PromiseLike<string | undefined> // a warning, not modal
  press: (press: Press, target: Target, project: string, folder: string, because: string) => Promise<void> // seatPress.ts
  open: (id: string, label: string, folder: string) => void // reopen.ts openForSeat
  tell: (text: string) => void
  declined: () => string[] // asked in any window
  decline: (key: string) => void
}

// A time gone by: it was asked to take over and has not yet.
const backupText = (at: unknown, why: unknown): string => {
  const time = clock(at, new Date())
  if (time) return Date.parse(String(at)) > Date.now() ? `Your backup takes over at about ${time}.` : 'Your backup is asked to take over.'
  const said = typeof why === 'string' ? oneLine(why).trim() : ''
  return said && said.length <= WORDS_MAX ? `Your backup cannot take over now: ${said}.` : ''
}

const parseSilent = (value: unknown, isHeld: boolean): Silent | null => {
  const { kind, words, episode, waiting, since, reopen, by, backupAt, why } = fields(value) ?? {}
  if (typeof kind !== 'string' || !KINDS.includes(kind) || (kind === 'empty') === isHeld || typeof words !== 'string'
    || !(episode === null || typeof episode === 'string') || !Number.isInteger(waiting) || Number(waiting) < 1) return null
  const isLeft = kind === 'left'
  if (isLeft && by !== null && by !== USER && !(typeof by === 'string' && /^\d+$/.test(by))) return null
  const [said, from] = [oneLine(words).trim(), clock(since, new Date())]
  if (!said || said.length > WORDS_MAX || !from) return null
  return { kind, words: isLeft && by === USER ? 'you shut it out' : said, episode: episode ?? '', waiting: Number(waiting), since: from,
    by: isLeft && typeof by === 'string' ? by : null, backup: backupText(backupAt, why), isComing: clock(backupAt, new Date()) !== '',
    reopen: kind === 'closed' && typeof reopen === 'string' && SESSION_ID.test(reopen) ? reopen : null }
}

// `offered`: the chats with a button; `others`: how many could take the seat.
const questionText = ({ holder, provable, targets }: Press, { kind, words, waiting, since, backup, isComing }: Silent, offered: Target[], others: number): string => {
  const why = holder ? `Coordinator ${shown(holder)} cannot answer: ${words}.` : `The coordinator's seat is empty: ${words}.`
  const wait = `${waiting === 1 ? '1 chat has' : `${waiting} chats have`} been waiting for ${holder ? 'it' : 'a coordinator'} since ${since}.${backup && ` ${backup}`}`
  if (!others) return `${why} ${wait} ${isComing ? 'Open the coordinator\'s chat?' : 'No other chat can take the seat now. Open it?'}`
  if (!provable) return `${why} ${wait} ${BY_CODE}`
  const notes = offered.map(({ note }) => note).filter(note => note).join('; ')
  const until = !holder ? '' : kind === 'left' ? ' Nobody coordinates until then.' : ' The coordinator keeps the seat until the new chat has it.'
  return `${why} ${wait} Move the seat?${until}${notes && ` ${notes}.`}${offered.length < targets.length ? ` ${MORE}` : ''}`
}

class SeatAsk {
  declare host: SeatAskHost
  declare since: number
  declare readAt: number // when the newest reading began whose answer was handed on, whoever asked for it
  declare behindAt: number // when the newest of all began: one in the back is handed to nobody
  declare backedIn: string | null // the folder whose last answer named a backup
  declare timer: ReturnType<typeof setTimeout> | null
  declare disposed: boolean

  constructor(host: SeatAskHost) {
    this.host = host
    this.since = this.readAt = this.behindAt = Date.now()
    this.backedIn = null
    this.timer = null
    this.disposed = false
  }

  // The window came to the front or left it, or a reading is behind us. A window in the back reads only where a backup is
  // picked, as each reading starts Sinter's look for it, which may be the only one. Nothing is asked or said from there: the
  // window reads again once it is in front.
  turn(): void {
    clearTimeout(this.timer ?? undefined)
    this.timer = null
    if (this.disposed) return
    const isInFront = this.host.isInFront()
    if (!isInFront && (this.backedIn === null || this.backedIn !== this.host.folder())) return
    const now = Date.now()
    let last = isInFront ? this.readAt : this.behindAt
    if (Math.abs(now - last) >= READ_EVERY_MS) { // set back, the clock may stand far before the last reading
      last = this.behindAt = now // a reading that fails is tried again no sooner
      if (isInFront) this.readAt = now
      const folder = this.host.folder()
      if (folder) void (isInFront ? this.host.read(folder) : this.readBehind(folder)).catch(() => {})
    }
    this.timer = setTimeout(() => this.turn(), Math.min(READ_EVERY_MS, last + READ_EVERY_MS - now))
    this.timer.unref?.() // never holds a process open (tests)
  }

  async readBehind(folder: string): Promise<void> {
    const offered = await this.host.readBehind(folder)
    if (offered) this.noteBackup(folder, offered)
  }

  noteBackup(folder: string, { backup }: Offered): void {
    if (fields(backup)?.error) return // a pick that could not be read is not "none picked"
    this.backedIn = fields(fields(backup)?.now) ? folder : null
  }

  // Each answer of the script that is handed on, whoever asked for it.
  look(folder: string, offered: Offered, began: number): void {
    if (this.disposed || this.host.folder() !== folder) return
    const { project, seat, seatPress } = offered
    this.readAt = this.behindAt = began
    this.noteBackup(folder, offered)
    this.turn()
    // The user is at it, or a chat is on its way to the seat. Beside the backup's own offer Sinter says when to ask.
    const open = fields(fields(seat)?.open)
    if (this.host.isMoving() || (open && open.backup !== true)) return
    const press = parsePress(seatPress)
    const silent = press && parseSilent(fields(seatPress)?.silent, press.holder !== null)
    if (!press || !silent || (silent.kind === 'closed' && Date.now() < this.since + SETTLE_MS)) return
    // No button for the chat that shut the coordinator out: two commands of its own would else bring it the seat.
    const others = press.targets.filter(({ to }) => to !== silent.by)
    if (others.length || silent.reopen) this.ask(press, silent, others, project, folder)
  }

  // Once, over all windows: written down before it is shown.
  ask(press: Press, silent: Silent, targets: Target[], project: string, folder: string): void {
    const { key, holder, provable } = press
    const asked = [silent.kind, silent.episode, key, project].join(' ') // two empty seats can have one key
    const promised = `${asked} backup` // that question said the backup comes: once more when it cannot
    const before = this.host.declined()
    const isBroken = before.includes(promised) && silent.backup !== '' && !silent.isComing
    if (before.includes(isBroken ? `${asked} no backup` : asked)) return
    this.host.decline(isBroken ? `${asked} no backup` : asked)
    if (silent.isComing) this.host.decline(promised)
    const open = silent.reopen && holder ? [`Open ${holder.id}`] : []
    const first = targets.slice(0, BUTTONS_MAX - open.length), fresh = targets.find(isNewChat)
    if (fresh && !first.includes(fresh)) first.splice(-1, 1, fresh) // the chats that held it may all be closed for good
    const offered = provable ? first : [] // no button that could not work
    const text = questionText(press, silent, offered, targets.length)
    void Promise.resolve(this.host.ask(text, ...open, ...offered.map(({ button }) => button), NOT_NOW)).then(async answer => {
      const target = offered.find(({ button }) => button === answer)
      if (!target && (answer === undefined || answer !== open[0])) return
      if (this.host.folder() !== folder) this.host.tell(OTHER_PROJECT)
      else if (target) await this.host.press(press, target, project, folder, silent.kind)
      else this.host.open(silent.reopen ?? '', holder?.label ?? '', folder)
    }).catch(() => this.host.tell(NOT_KNOWN))
  }

  dispose(): void {
    this.disposed = true
    this.turn()
  }
}

const api = { SeatAsk, READ_EVERY_MS }
module.exports = api
export type SeatAskApi = typeof api
