// The coordinator's seat moved by the user's press in VS Code, not by its holder: the command, the pick, the question after
// it (where no press can be proved: a terminal with the line for the user's typed code), the press itself, which
// seatAsk.ts's question ends in too, and the runner that lets Sinter see a press itself (sessions_press.py: this extension's own child, and a line on its
// standard input, which a file that names a program cannot write). offers.ts's starts go through the same runner. No page of
// the board, request file or argument leads to a press; a task that runs VS Code's commands could. What the script says is
// data, checked field by field; what is not whole gives no pick. Kept apart from `vscode` (all injected).
'use strict'

import type { BoardApi } from './board'
import type { Offer, Offered, OffersApi } from './offers'
import type { Chat, SeatMoveApi } from './seatMove'

const childProcess: typeof import('node:child_process') = require('node:child_process') // through the module: a test's stand-in is seen
const os: typeof import('node:os') = require('node:os')
const { oneLine, isOffer, SESSION_ID }: OffersApi = require('./offers.js')
const { sessionsScript }: BoardApi = require('./board.js')
const { chatNamed, newChat, formerNamed, shown, quoted, fields, LET_IN }: SeatMoveApi = require('./seatMove.js')

const PRESS_TIMEOUT_MS = 60_000
const UNPROVEN_EXIT = 3 // sessions_seat_press.py
const WORDS_MAX = 900 // a refusal with the way out and a long folder in it still fits
const KEY = /^[0-9a-f]{16}$/
const NEW_CHATS: Record<string, string> = { 'new-codex': 'codex', 'new-claude': 'claude' } // sessions_seat_handover.py NEW
const NEVER_CONFIRMED = ', never confirmed' // sessions_seat_press.py

const COMMAND = 'sinter.seat.move'
const CLAIM = ['role', 'claim', 'coordinator', '--takeover', '--to']
const NOT_SEEN = 'Sinter cannot see here that a press in VS Code is yours.'
const UPDATE = 'This Sinter does not know how to move the coordinator\'s seat from VS Code. Run "Sinter: Update Sinter" first.'
const NO_PROJECT = "This window shows no project with Sinter's sessions, so there is no coordinator's seat to move."
const NOT_READ = "Sinter could not read who holds the coordinator's seat. Try again."
const NO_SEAT = "Sinter finds no coordinator here whose seat could move: this project has none yet, or Sinter cannot tell which chat it is."
const NO_CHAT = "No chat can take the coordinator's seat now. A tool at its usage limit is left out."
const WHO = "Who takes the coordinator's seat?"
const KEEPS = ' The coordinator keeps it until that chat has it.'
const NOBODY_HOLDS = "Nobody holds the coordinator's seat"
const MOVE = 'Move the seat'
const OTHER_PROJECT = 'This window shows another project now. Nothing changed.'
const NOT_UP = 'No terminal came up, so the new chat did not start. The seat stays where it is. VS Code asks again in about a minute.'
const NOT_KNOWN = "Sinter did not say clearly what became of your press. The board shows who holds the coordinator's seat."
const TOO_LATE = 'Sinter did not answer in time, and the seat has not moved. Run "Move the Coordinator\'s Seat" to see where it stands.'
const NO_START = 'Sinter did not answer in time, so nothing started.'
const NOT_STARTED = 'Sinter could not write down your press, so nothing started.'

export type Ran = { exit: number | null; stdout: string } // exit null: out of time, or the program did not start
export type Program = { python: string; script: string; cwd: string }
// tab: a closed Claude chat's own label; full: its name with how it was let in; button: no label, which could pass for our
// words; note: what the question says of it instead
export type Target = { to: string; tab: string; label: string; description: string; name: string; full: string; button: string; note: string }
// holder null: nobody; named: with ", never confirmed" where that is so
export type Press = { key: string; holder: Chat | null; named: string; seen: string; targets: Target[]; provable: boolean }
export type SeatPressHost = {
  folder: () => string | null // the board this window holds now
  read: (folder: string) => Promise<Offered | null> // offers.ts now; null: it failed
  pick: (items: { label: string; description: string }[], title: string, placeHolder: string) => PromiseLike<{ label: string } | undefined>
  confirm: (text: string, button: string) => PromiseLike<string | undefined> // Windows' own dialog
  run: (words: string[], line: string, folder: string) => Promise<Ran>
  start: (offer: Offer, project: string, folder: string) => Promise<boolean> // offers.ts startPressed
  open: (id: string, label: string, folder: string) => void // reopen.ts openForSeat
  type: (line: string, folder: string) => void // into a new terminal there, never run; throws where none comes up
  tell: (text: string) => void
}

// The words at any exit, since a refusal is on stdout too. `line` proves this one press.
const runPress = (program: () => Program, words: string[], line: string, env: NodeJS.ProcessEnv): Promise<Ran> =>
  new Promise(resolve => {
    try {
      const { python, script, cwd } = program() // throws where no Python is found
      const child = childProcess.execFile(python, [script, ...words], { cwd, timeout: PRESS_TIMEOUT_MS, windowsHide: true, env },
        (error, stdout) => {
          const code = error ? error.code : 0
          resolve({ exit: typeof code === 'number' && !error?.killed ? code : null, stdout: String(stdout || '') })
        })
      child.stdin?.on('error', () => {}) // it ended without reading: its own words say why
      child.stdin?.end(`${line}\n`)
    } catch {
      resolve({ exit: null, stdout: '' })
    }
  })

// Whether a start goes through the proof. On Windows always, whatever the answer says of it: a refusal brings its reason and
// the way out. Undefined: a Sinter older than the proof.
const canProve = (seatPress: unknown, platform: string): boolean =>
  platform === 'win32' ? seatPress !== undefined : fields(seatPress)?.provable === true

const cut = (words: string): string => (words.length > WORDS_MAX ? `${words.slice(0, WORDS_MAX - 1)}…` : words)
const refusal = (stdout: string): string => cut(oneLine(stdout).trim())

const terminalLine = (words: string, env: NodeJS.ProcessEnv, platform: string, home: string): string => {
  const { python, script } = sessionsScript(env, platform, home)
  return `${python} "${script.replaceAll('\\', '/')}" ${words}`
}

// A start's press written down (`offer --pressed`): null, else why not. The line for the user's own terminal only where the
// press alone was not seen, or no answer came: an offer that is over refuses that line too.
const proveStart = async (offer: Offer, project: string, env: NodeJS.ProcessEnv, platform: string, home: string,
  run: (words: string[], line: string) => Promise<Ran>): Promise<string | null> => {
  const { exit, stdout } = await run(['offer', '--pressed', offer.uuid], `start ${offer.uuid}`)
  if (exit === 0) return null
  const why = refusal(stdout) || (exit === null ? NO_START : NOT_STARTED)
  if (exit !== UNPROVEN_EXIT && exit !== null) return why
  const line = terminalLine(`launch ${offer.letsIn ? '--lets-in ' : ''}--offer ${offer.uuid}`, env, platform, home)
  return `${why} You can start it in your own terminal, opened in ${project}: ${line}`
}

// An icon's code in a chat's label would draw one.
const plain = (text: string): string => text.replace(/\$\(/g, '$ (')

const parseTarget = (value: unknown): Target | null => {
  const { to, name, tool, letIn } = fields(value) ?? {}
  if (typeof to !== 'string' || typeof tool !== 'string') return null
  if (Object.hasOwn(NEW_CHATS, to)) {
    const isNew = NEW_CHATS[to] === tool && letIn === null && newChat(name, tool)
    const label = String(name).replace(/^a n/, 'N')
    return isNew ? { to, tab: '', label, description: '', name: String(name), full: String(name), button: label, note: '' } : null
  }
  const chat = chatNamed(name, tool)
  if (!chat || chat.id !== to) return null
  const isKnown = typeof letIn === 'string' && Object.hasOwn(LET_IN, letIn)
  if (!isKnown && letIn !== null) return null
  const how = tool === 'claude' ? '' : isKnown ? LET_IN[letIn as string] : ', how it was let in is not known'
  const named = shown(chat)
  return { to, tab: chat.label, label: to, description: plain(`${named.slice(to.length + 2, -1)}${how}`), name: named,
    full: `${named.slice(0, -1)}${how})`, button: `${tool === 'claude' ? 'Claude' : 'Codex'} chat ${to}`,
    note: chat.label ? `${to} is ${quoted(chat.label)}${how}` : how && `${to}${how}` }
}

const isNewChat = ({ to }: Target): boolean => Object.hasOwn(NEW_CHATS, to)
const stays = ({ holder, named }: Press): string => (holder ? `${named} keeps it` : 'Nobody holds it')

const clock = (value: unknown, now: Date): string => {
  const at = typeof value === 'string' && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d/.test(value) ? new Date(value) : null
  if (!at || Number.isNaN(at.getTime())) return ''
  const two = (part: number): string => String(part).padStart(2, '0')
  const time = `${two(at.getHours())}:${two(at.getMinutes())}`
  return at.toDateString() === now.toDateString() ? time : `${at.getFullYear()}-${two(at.getMonth() + 1)}-${two(at.getDate())} ${time}`
}

const parsePress = (value: unknown, now = new Date()): Press | null => {
  const press = fields(value)
  if (!press || typeof press.key !== 'string' || !KEY.test(press.key) || typeof press.provable !== 'boolean'
    || typeof press.holder !== 'string' || !Array.isArray(press.targets)) return null
  const isConfirmed = !press.holder.endsWith(NEVER_CONFIRMED)
  const holder = formerNamed(isConfirmed ? press.holder : press.holder.slice(0, -NEVER_CONFIRMED.length))
  if (holder === undefined) return null
  return { key: press.key, holder, seen: clock(press.seen, now),
    named: holder ? `${shown(holder)}${isConfirmed ? '' : NEVER_CONFIRMED}` : NOBODY_HOLDS,
    targets: press.targets.map(parseTarget).filter(target => target !== null), provable: press.provable }
}

type Answer = { start: Offer } | { open: string } | Record<string, never>
const parseAnswer = (stdout: string): Answer | null => {
  try {
    const answer = fields(JSON.parse(stdout))
    if (!answer) return null
    if ('start' in answer) return isOffer(answer.start) && answer.start.seat === true ? { start: answer.start } : null
    if ('open' in answer) return typeof answer.open === 'string' && SESSION_ID.test(answer.open) ? { open: answer.open } : null
    return Object.keys(answer).length === 0 ? {} : null
  } catch {
    return null
  }
}

class SeatPress {
  declare host: SeatPressHost
  declare isMoving: boolean // the command is under way: no question beside its pick list

  constructor(host: SeatPressHost) {
    this.host = host
    this.isMoving = false
  }

  // The command. It takes nothing: whoever runs it, with whatever words, ends at the pick and the question after it.
  async move(): Promise<void> {
    this.isMoving = true
    try {
      await this.choose()
    } finally {
      this.isMoving = false
    }
  }

  async choose(): Promise<void> {
    const folder = this.host.folder()
    if (!folder) return this.host.tell(NO_PROJECT)
    const now = await this.host.read(folder)
    if (!now) return this.host.tell(NOT_READ)
    if (now.seatPress === null) return this.host.tell(NO_SEAT)
    if (fields(now.seatPress)?.error === true) return this.host.tell(NOT_READ)
    const press = parsePress(now.seatPress)
    // A Sinter that knows no `silent` refuses the line for the typed code too.
    if (!press || (!press.provable && fields(now.seatPress)?.silent === undefined)) return this.host.tell(UPDATE)
    if (!press.targets.length) return this.host.tell(NO_CHAT)
    const items = press.targets.map(({ label, description }) => ({ label, description }))
    const picked = await this.host.pick(items, `${press.named}${press.seen && `, last seen ${press.seen}`}`,
      `${WHO}${press.holder ? KEEPS : ''}`)
    const target = press.targets[picked ? items.findIndex(item => item === picked) : -1]
    if (!target) return
    if (this.host.folder() !== folder) return this.host.tell(OTHER_PROJECT)
    if (!press.provable) return this.typed(target, now.project)
    // It catches a wrong row, and this command run by a file: a project's task can run a command and accept a pick list, and
    // no command found answers Windows' own dialog.
    const text = `Give the coordinator's seat to ${target.full}? ${stays(press)} until that chat has it.`
    if (await this.host.confirm(text, MOVE) !== MOVE) return
    if (this.host.folder() !== folder) return this.host.tell(OTHER_PROJECT)
    await this.press(press, target, now.project, folder)
  }

  // The way where no press can be proved: the user types a code at a console, so this only writes the line.
  typed(target: Target, project: string): void {
    const line = terminalLine(`${CLAIM.join(' ')} ${target.to}`, process.env, process.platform, os.homedir())
    // By its id: its own label never stands beside a line to run.
    let said = `${NOT_SEEN} A terminal is open. Its line moves the coordinator's seat to ${target.button.replace(/^New /, 'a new ')}: ` +
      'press Enter there and type the code it shows. Nothing changes before that.'
    try {
      this.host.type(line, project)
    } catch {
      said = `${NOT_SEEN} No terminal came up either, so nothing changed. Run this in your own terminal, opened in ${project}: ${line}`
    }
    this.host.tell(said)
  }

  // `because`: seatAsk.ts's question was about that; the script moves nothing once it no longer holds.
  async press(press: Press, target: Target, project: string, folder: string, because = ''): Promise<void> {
    const { key } = press
    const { exit, stdout } = await this.host.run([...CLAIM, target.to, '--pressed', key, ...(because ? ['--because', because] : [])],
      `seat ${key} ${target.to}`, folder)
    const until = because === 'left' ? 'Nobody coordinates' : stays(press)
    const offered = `The coordinator's seat is offered to ${target.name}. ${until} until that chat takes it.`
    if (exit === null) return this.late(key, target, folder, offered)
    if (exit !== 0) return this.host.tell(refusal(stdout) || (exit === 2 ? UPDATE : NOT_KNOWN)) // 2: the command line itself is unknown
    const answer = parseAnswer(stdout)
    if (!answer) return this.host.tell(NOT_KNOWN)
    if ('start' in answer && !await this.host.start(answer.start, project, folder)) return this.host.tell(NOT_UP)
    if ('open' in answer) this.host.open(answer.open, target.tab, folder)
    this.host.tell(offered)
  }

  // Out of time says nothing of the seat: read before a word is said.
  async late(key: string, target: Target, folder: string, offered: string): Promise<void> {
    const now = await this.host.read(folder)
    const open = fields(fields(now?.seat)?.open)
    const isOffered = open?.pressed === true && open.to === (isNewChat(target) ? null : target.to)
    this.host.tell(parsePress(now?.seatPress)?.key === key ? TOO_LATE : isOffered ? offered : NOT_KNOWN)
  }
}

const api = { SeatPress, runPress, proveStart, canProve, parsePress, parseTarget, clock, isNewChat, refusal, UNPROVEN_EXIT, COMMAND, NO_PROJECT, OTHER_PROJECT, NOT_KNOWN }
module.exports = api
export type SeatPressApi = typeof api
