// A session offered without a button card (sessions.py offer): VS Code's own question, Start or Not now. A chat can
// write the board's files and so press a button on the page; the page cannot press this one, though a task that runs VS
// Code's commands could. So its words, and what Start
// opens, come only from `sessions.py offer --json`, never from the nudge file or the page. Start opens a terminal
// running `sessions.py launch --offer <uuid>`, words no file makes this extension run, which checks the offer again and starts it once. Kept apart from `vscode` (all
// injected): plain Node tests. A start that leaves a record (`seat`, `letsIn`) is written down first, by a run that sees the
// press itself (seatPress.ts); refused, nothing starts. A question shown is written down (ASKED_FILE), so `sessions.py offer` can say so.
'use strict'

import type { AtomicApi } from './atomic'

const fs: typeof import('node:fs') = require('node:fs')
const path: typeof import('node:path') = require('node:path')
const { writeAtomic }: AtomicApi = require('./atomic.js')

const ASKED_KEPT_MS = 30 * 24 * 3600_000 // sessions_offer.py KEPT_DAYS
const ASKED_FILE = 'offers.asked.json' // {uuid: ISO time}; sessions_offer.py ASKED_FILE reads it: words for a person, no proof
const START = 'Start'
const NOT_NOW = 'Not now'
const TEXT_MAX = 400 // a longer reason is cut: the question must fit a notification
const SESSION_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/

// `harness`: the program's label for a chat outside Claude Code, whose `model` is null; `adds`: the role the press
// lets into the project (`pi:<role>`), '' when none; `letsIn`: the press lets the chat into the project's messages without a code;
// `seat`: the new chat takes the coordinator's seat; `chat`: the coordinator that offers, when it is a Codex chat;
// `role`: the core role the press gives a Claude chat.
export type Offer = {
  uuid: string; name: string; why: string; model: string | null; config: string; by?: unknown; chat?: unknown; role?: unknown; harness?: string; adds?: string
  letsIn?: boolean; seat?: boolean
}
// joins, landings: what pressAsk.ts asks about; undefined in an older Sinter
// backup: seatBackup.ts's; the same
export type Offered = { project: string; offers: Offer[]; seat: unknown; seatPress: unknown; joins?: unknown; landings?: unknown; backup?: unknown }
export type OffersHost = {
  read: (folder: string) => Promise<string | null> // `sessions.py offer --json` of the board's project; null: it failed
  ask: (text: string, ...buttons: string[]) => PromiseLike<string | undefined>
  asked: (folder: string, uuid: string) => void // its question is up
  start: (offer: Offer, project: string, folder: string, proved: boolean) => Promise<unknown>
  canProve: (seatPress: unknown) => boolean // whether a press here can be proved, by the same answer's word (seatPress.ts)
  prove: (offer: Offer, project: string, folder: string) => Promise<string | null> // null: the press is written down; else why not
  tell: (text: string) => void
  status: (text: string) => void
  otherAccount: (config: string) => string // the offer's account folder when it is not this window's; '' when it is
  declined: () => string[] // offers answered Not now in any window: a reload does not ask again, the board's row does
  decline: (uuid: string) => void
  seat: (folder: string, offered: Offered, began: number) => void // the same answer, for seatMove.ts, seatAsk.ts, seatBackup.ts and pressAsk.ts, and when its read began
  unread: (folder: string) => void // a nudge's read failed
}

const HARNESS = /^[A-Za-z]{1,20}$/ // it names a terminal too
const ADDS = /^(?:pi:[a-z0-9-]{1,32})?$/
const CODEX_CHAT = /^codex-[0-9a-f]{8}$/ // sessions_base.py CODEX_CHAT_ID; anything else is left out of the question
const CORE_ROLE = /^[a-z]{1,16}$/ // the same
const isText = (value: unknown): value is string => typeof value === 'string'
// What starts must be clear: a Claude offer has a model and no outside field, an outside one a label, no
// model, and `adds` even when '': without it the question could not say that a role is added.
const startsKnown = ({ model, harness, adds, letsIn }: Record<string, unknown>): boolean =>
  isText(model) ? harness === undefined && adds === undefined && letsIn === undefined
    : model === null && isText(harness) && HARNESS.test(harness) && isText(adds) && ADDS.test(adds)
      && (letsIn === undefined || typeof letsIn === 'boolean')
const isOffer = (value: unknown): value is Offer => {
  if (!value || typeof value !== 'object') return false
  const { uuid, name, why, config, seat } = value as Record<string, unknown>
  return isText(uuid) && SESSION_ID.test(uuid) && isText(name) && name.trim() !== '' && isText(why) && isText(config)
    && (seat === undefined || typeof seat === 'boolean') && startsKnown(value as Record<string, unknown>)
}

const parseOffers = (stdout: string | null): Offered | null => {
  try {
    const { project, offers, seat, seatPress, joins, landings, backup } = JSON.parse(stdout ?? '') as Record<string, unknown>
    if (!isText(project) || !path.isAbsolute(project) || !Array.isArray(offers)) return null
    return { project, offers: offers.filter(isOffer), seat, seatPress, joins, landings, backup }
  } catch {
    return null
  }
}

const NOT_PROVED = 'Sinter cannot prove here that you pressed Start, so this start counts as one from your own terminal.'

// One line, no invisible control but the two joiners words need (one can reverse the rest); `](` broken up: a
// notification turns a markdown link into a clickable one.
const oneLine = (text: string): string => text.replace(/\s+/g, ' ')
  .replace(/(?![\u200c\u200d])[\p{Cc}\p{Cf}]/gu, '').replace(/\]\(/g, '] (')

// The program, what the press lets in and the account stand before the reason, whose own words could pass for them.
const questionText = (offer: Offer, account: string): string => {
  const why = offer.why.length > TEXT_MAX ? `${offer.why.slice(0, TEXT_MAX - 1)}…` : offer.why
  const { by, chat, role } = offer
  const core = offer.model !== null && isText(role) && CORE_ROLE.test(role) ? `, core role: ${role}` : ''
  const offerer = by !== 'coordinator' ? ', offered from a terminal'
    : isText(chat) && CODEX_CHAT.test(chat) ? `, offered as coordinator by Codex chat ${chat}` : ''
  const from = `${account && `, account ${account}`}${offerer}`
  const adds = offer.adds ? `, adds ${offer.adds} to this project` : ''
  const joins = offer.letsIn ? ", joins this project's messages without a code" : ''
  return oneLine(`Start ${offer.name}? (${offer.harness ?? `Claude Code, ${offer.model}`}${core}${adds}${joins}${from}) ${why}`)
}

// An offer pressed and never joined is open again later: its entry stays until it is old. Not written (read-only, no
// board folder): nobody is told, the question stands.
const recordAsked = (folder: string, uuid: string): void => {
  const file = path.join(folder, ASKED_FILE)
  let before: Record<string, unknown> = {}
  try {
    before = Object(JSON.parse(fs.readFileSync(file, 'utf8')))
  } catch {
    // None yet, or damaged: written anew.
  }
  const kept = Object.fromEntries(Object.entries(before).filter(([id, at]) =>
    SESSION_ID.test(id) && Date.now() - Date.parse(String(at)) < ASKED_KEPT_MS))
  writeAtomic(file, JSON.stringify({ ...kept, [uuid]: new Date().toISOString() }))
}

class Offers {
  declare host: OffersHost
  declare asked: Map<string, number> // offer -> its newest question; an older one's answer no longer counts
  declare questions: number
  declare reads: Promise<void>

  constructor(host: OffersHost) {
    this.host = host
    this.asked = new Map()
    this.questions = 0
    this.reads = Promise.resolve()
  }

  // Asks about each open offer this window has not asked about yet; reads queue, so none asks twice.
  look(folder: string): Promise<void> {
    return this.read(folder, offered => this.askNew(offered, folder), () => this.host.unread(folder))
  }

  askNew(offered: Offered, folder: string): void {
    const declined = this.host.declined()
    for (const offer of offered.offers)
      if (!this.asked.has(offer.uuid) && !declined.includes(offer.uuid)) this.ask(offer, offered, folder)
  }

  // The board row's button: the same question again, never a start.
  again(uuid: string, folder: string): Promise<void> {
    return this.read(folder, offered => {
      const offer = offered.offers.find(each => each.uuid === uuid)
      if (offer) this.ask(offer, offered, folder)
      else this.host.status('That session is no longer waiting to be started.')
    }, () => this.host.status('Could not read the offered sessions: try again.'))
  }

  // What the script says of the seat now; undefined: it failed. An offer that shows up with time, with no nudge (a new chat
  // in place of one that did not come), is asked about from here.
  async seatNow(folder: string): Promise<unknown> {
    return (await this.now(folder))?.seat
  }

  // The whole answer; null: it failed.
  async now(folder: string): Promise<Offered | null> {
    let now: Offered | null = null
    await this.read(folder, offered => {
      now = offered
      this.askNew(offered, folder)
    })
    return now
  }

  // The whole answer, for a window in the back: nobody asks or says anything by it. Null: it failed.
  async nowBehind(folder: string): Promise<Offered | null> {
    let now: Offered | null = null
    this.reads = this.reads.then(async () => { now = parseOffers(await this.host.read(folder)) }).catch(() => {})
    await this.reads
    return now
  }

  // The start the user's press on the seat brought (seatPress.ts): no question about it here. Its note is written already.
  async startPressed(offer: Offer, project: string, folder: string): Promise<boolean> {
    this.asked.set(offer.uuid, 0)
    const isUp = await this.host.start(offer, project, folder, true).catch(() => false) !== false
    if (!isUp) this.asked.delete(offer.uuid) // the offer stands: a later reading asks
    return isUp
  }

  async start(offer: Offer, { project, seatPress }: Offered, folder: string): Promise<unknown> {
    const isRecorded = offer.seat === true || offer.letsIn === true
    // Another account's Sinter starts it, which may be older and refuse the word.
    const canProve = isRecorded && !this.host.otherAccount(offer.config) && this.host.canProve(seatPress)
    if (isRecorded && !canProve) this.host.tell(NOT_PROVED)
    const refused = canProve ? await this.host.prove(offer, project, folder) : null
    if (refused === null) return this.host.start(offer, project, folder, canProve)
    this.host.tell(refused)
    // The offer stands: a later reading asks again. Behind the readings begun by now, whose answer is this refusal.
    void this.reads.then(() => { if (this.asked.get(offer.uuid) === 0) this.asked.delete(offer.uuid) })
    return undefined
  }

  read(folder: string, use: (offered: Offered) => void, failed = (): void => {}): Promise<void> {
    this.reads = this.reads.then(async () => {
      const began = Date.now()
      const offered = parseOffers(await this.host.read(folder))
      if (!offered) return failed()
      use(offered)
      this.host.seat(folder, offered, began)
    }).catch(failed)
    return this.reads
  }

  ask(entry: Offer, offered: Offered, folder: string): void {
    const question = ++this.questions
    const account = this.host.otherAccount(entry.config)
    // Another account starts it with its own Sinter, which may be older and refuse the word: question and start both leave the code.
    const offer = account ? { ...entry, letsIn: false } : entry
    this.asked.set(offer.uuid, question)
    void Promise.resolve(this.host.ask(questionText(offer, account), START, NOT_NOW)).then(answer => {
      if (answer === NOT_NOW) this.host.decline(offer.uuid)
      if (answer !== START || this.asked.get(offer.uuid) !== question) return undefined
      this.asked.set(offer.uuid, 0)
      return this.start(offer, offered, folder)
    }).catch(() => this.host.status(`Could not start ${offer.name}.`))
    try {
      this.host.asked(folder, offer.uuid)
    } catch {
      // The question is up; only the note about it is missing.
    }
  }
}

const api = { Offers, isOffer, recordAsked, oneLine, ASKED_FILE, SESSION_ID, START, NOT_NOW }
module.exports = api
export type OffersApi = typeof api
