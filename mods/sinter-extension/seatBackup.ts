// The backup coordinator in VS Code: the command that picks it, what is said once it took the seat with nobody pressing, and
// one question once the chat before it can answer again. Which chats, whether and why is Sinter's to say (`backup` of
// `sessions.py offer --json`): data, checked field by field, and silence for what is not whole. The pick is the press, through
// seatPress.ts's runner, and stands until the user changes it; no page, request file or argument leads to one. The way back
// is seatPress.ts's own press. Kept apart from `vscode` (all injected).
'use strict'

import type { Offered, OffersApi } from './offers'
import type { Press, Ran, SeatPressApi, Target } from './seatPress'
import type { SeatMoveApi } from './seatMove'

const { oneLine, NOT_NOW }: OffersApi = require('./offers.js')
const { shown, formerNamed, chatNamed, fields }: SeatMoveApi = require('./seatMove.js')
const { parsePress, parseTarget, isNewChat, refusal, clock, OTHER_PROJECT, NO_PROJECT, NOT_KNOWN: PRESS_NOT_KNOWN }: SeatPressApi = require('./seatPress.js')

const COMMAND = 'sinter.seat.backup'
const KEY = /^[0-9a-f]{16}$/
const STATE = /^(?:open|closed|never seen|last seen (?:\d{4}-\d\d-\d\d )?\d\d:\d\d)$/ // sessions_seat_backup.py
const WORDS_MAX = 200
const RESUME = 'codex resume' // sessions_seat_look.py: the only words ever shown as a line to run
const IN_VS_CODE = 'vscode' // sessions_seat_look.py: no such command here
const NONE = 'none'
const NO_BACKUP = 'No backup'
const TITLE = 'A backup that has the seat paces the other chats, and lands and pushes where this project allows it'
const WHO = "Who takes the coordinator's seat by itself when the coordinator cannot answer?"
const NOT_READ = 'Sinter could not read which chats could be the backup. Try again.'
const NO_COORDINATOR = 'This project has no coordinator yet, so it needs no backup.'
const UPDATE = 'This Sinter knows no backup coordinator. Run "Sinter: Update Sinter" first.'
const NOT_HERE = 'Sinter cannot see here that a press in VS Code is yours, so no backup can be picked here: that works on Windows alone.'
const NO_CHAT = 'No chat here can be the backup now: it takes a second chat of this project, in Claude Code or Codex, that builds nothing.'
const TOO_LATE = 'Sinter did not answer in time, and the backup has not changed. Run "Pick the Backup Coordinator" to see where it stands.'
const NOT_KNOWN = 'Sinter did not say clearly what became of your pick. The board shows the backup.'
const MOVE_BACK = 'Move it back'

type Choice = { to: string; label: string; description: string; name: string }
type Now = { to: string; name: string; why: string }
type Listed = { key: string; now: Now | null; choices: Choice[]; error: string }
type Last = { at: string; text: string }
export type SeatBackupHost = {
  folder: () => string | null // the board this window holds now
  read: (folder: string) => Promise<Offered | null> // offers.ts now: queued there, and handed to `look` as well
  canPress: (seatPress: unknown) => boolean // pressAsk.ts canPress, on this machine
  isMoving: () => boolean // the command that moves the seat is under way, or a question or press of pressAsk.ts
  pick: (items: { label: string; description: string }[], title: string, placeHolder: string) => PromiseLike<{ label: string } | undefined>
  run: (words: string[], line: string, folder: string) => Promise<Ran>
  ask: (text: string, ...buttons: string[]) => PromiseLike<string | undefined> // not modal
  press: (press: Press, target: Target, project: string, folder: string) => Promise<void> // seatPress.ts
  tell: (text: string) => void
  declined: () => string[] // said or asked in any window
  decline: (key: string) => void
}

const words = (value: unknown): string => {
  const said = typeof value === 'string' ? oneLine(value).trim() : ''
  return said.length > WORDS_MAX ? '' : said
}

const parseChoice = (value: unknown): Choice | null => {
  const target = parseTarget(value)
  if (!target || isNewChat(target)) return null
  const state = fields(value)?.state
  const seen = typeof state === 'string' && STATE.test(state) ? `, ${state}` : ''
  return { to: target.to, label: target.label, description: `${target.description}${seen}`, name: target.name }
}

const parseList = (value: unknown): Listed | null => {
  const { key, now, choices, error } = fields(value) ?? {}
  if (typeof key !== 'string' || !KEY.test(key) || !Array.isArray(choices)) return null
  const present = now === null ? null : parseTarget(now)
  if (now !== null && !present) return null
  return { key, now: present && { to: present.to, name: present.name, why: words(fields(now)?.why) },
    choices: choices.map(parseChoice).filter(choice => choice !== null), error: words(error) }
}

const parseLast = (value: unknown): Last | null => {
  const last = fields(value)
  const chat = last && chatNamed(last.name, last.tool)
  if (!last || !chat || chat.id !== last.to || typeof last.at !== 'string' || !clock(last.at, new Date())) return null
  const former = formerNamed(last.former)
  const why = former && typeof last.former === 'string' && typeof last.words === 'string' && last.words.startsWith(`${last.former} `)
    ? words(last.words.slice(last.former.length)) : ''
  if (!former || !why) return null
  const open = last.resume === RESUME ? ` To bring its window up, run ${RESUME} in a terminal in this project's folder.`
    : last.resume === IN_VS_CODE ? " To bring its window up, open it from Codex's list in VS Code." : ''
  return { at: last.at, text: `${shown(chat)} coordinates now, your backup: ${shown(former)} ${why}.${open}` }
}

class SeatBackup {
  declare host: SeatBackupHost
  declare isPicking: boolean // the command is under way: no question beside its list

  constructor(host: SeatBackupHost) {
    this.host = host
    this.isPicking = false
  }

  // The command. It takes nothing: whoever runs it, with whatever words, ends at the list.
  async pick(): Promise<void> {
    this.isPicking = true
    try {
      await this.choose()
    } finally {
      this.isPicking = false
    }
  }

  async choose(): Promise<void> {
    const folder = this.host.folder()
    if (!folder) return this.host.tell(NO_PROJECT)
    const now = await this.host.read(folder)
    if (!now) return this.host.tell(NOT_READ)
    if (now.backup === undefined) return this.host.tell(UPDATE)
    if (now.backup === null) return this.host.tell(NO_COORDINATOR)
    if (!this.host.canPress(now.seatPress)) return this.host.tell(NOT_HERE)
    const list = parseList(now.backup)
    if (!list) return this.host.tell(NOT_READ)
    if (!list.choices.length && !list.now && !list.error) return this.host.tell(NO_CHAT)
    const items = [...list.choices.map(({ to, label, description }) => ({ label, description: `${description}${to === list.now?.to ? ', your backup now' : ''}` })),
      { label: NO_BACKUP, description: '' }]
    const picked = await this.host.pick(items, TITLE, `${list.error ? `${list.error} ` : ''}${this.standing(list.now)}${WHO}`)
    const at = items.findIndex(item => item === picked)
    if (at < 0) return
    if (this.host.folder() !== folder) return this.host.tell(OTHER_PROJECT)
    await this.press(list.key, list.choices[at]?.to ?? NONE, folder)
  }

  standing(now: Now | null): string {
    return now ? `Now: ${now.name}${now.why && `, which cannot take the seat: ${now.why}`}. ` : ''
  }

  async press(key: string, to: string, folder: string): Promise<void> {
    const { exit, stdout } = await this.host.run(['role', 'backup', '--pick', to, '--pressed', key], `backup ${key} ${to}`, folder)
    if (exit === null) return this.late(key, to, folder)
    const said = refusal(stdout) || (exit === 2 ? UPDATE : NOT_KNOWN) // 2: the command line itself is unknown
    this.host.tell(said)
  }

  // Out of time says nothing of the pick: read before a word is said.
  async late(key: string, to: string, folder: string): Promise<void> {
    const list = parseList((await this.host.read(folder))?.backup)
    if (list?.key === key) this.host.tell(TOO_LATE)
    else if (list && !list.error && (list.now?.to ?? NONE) === to)
      this.host.tell(list.now ? `${list.now.name} is the backup coordinator now.` : 'This project has no backup coordinator now.')
    else this.host.tell(NOT_KNOWN)
  }

  // Each answer of the script, whoever asked for it. Said with claudeBoard.notify on never too: nobody pressed at that moment.
  look(folder: string, { project, seatPress, backup }: Offered): void {
    if (this.host.folder() !== folder) return
    const last = parseLast(fields(backup)?.last)
    if (!last) return
    const [told, asked] = ['told', 'back'].map(what => `${what} ${last.at} ${project}`)
    const done = this.host.declined()
    if (!done.includes(told)) { // once, over all windows: written down before it is shown
      this.host.decline(told)
      return this.host.tell(last.text)
    }
    if (!done.includes(asked) && !this.host.isMoving()) this.askBack(fields(backup)?.back, seatPress, asked, project, folder)
  }

  // Once per move: the command moves the seat at any time.
  askBack(value: unknown, seatPress: unknown, asked: string, project: string, folder: string): void {
    const back = fields(value)
    const press = back && this.host.canPress(seatPress) ? parsePress(seatPress) : null
    const target = press?.key === back?.key ? press?.targets.find(({ to }) => to === back?.to) : undefined
    if (!press || !target || isNewChat(target)) return
    this.host.decline(asked)
    void Promise.resolve(this.host.ask(`${target.name} can answer again. Move the coordinator's seat back to it?`, MOVE_BACK, NOT_NOW)).then(async answer => {
      if (answer !== MOVE_BACK) return
      if (this.host.folder() !== folder) this.host.tell(OTHER_PROJECT)
      else await this.host.press(press, target, project, folder)
    }).catch(() => this.host.tell(PRESS_NOT_KNOWN))
  }
}

const api = { SeatBackup, COMMAND }
module.exports = api
export type SeatBackupApi = typeof api
