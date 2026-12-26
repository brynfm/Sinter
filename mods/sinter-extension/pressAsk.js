// Generated from pressAsk.ts by mods/build/build.mts: edit the .ts and rebuild.
// Two questions whose button is the user's own yes: a Codex chat that waits to join the project's messages, and a landing
// that changes files which guard Sinter while the coordinator runs outside Claude. What is asked is Sinter's to say (`joins`
// and `landings` of `sessions.py offer --json`); the press goes back with the hash of what was shown, through seatPress.ts's
// runner, and the script checks all of it again. One question at a time in a window, after the coordinator's seat; one that
// is left open holds the next back for a while only. Kept apart from `vscode` (all injected).
'use strict'





const { oneLine, NOT_NOW }            = require('./offers.js')
const { quoted, fields, QUOTES }              = require('./seatMove.js')
const { refusal, canProve, clock, OTHER_PROJECT, UNPROVEN_EXIT }               = require('./seatPress.js')

const MESSAGE_MAX = 1000 // VS Code cuts a longer notification (MAX_MESSAGE_LENGTH): behind a cut no yes may stand
const NAMED_MAX = 3 // of the files that are not the user's alone
const HOLD_MS = 5 * 60_000 // a question nobody answers ends behind the bell, for days if need be: the next comes after this
const UNANSWERED_MAX = 3 // of ours in a window: a chat cannot pile them up
const CODEX_ID = /^codex-[0-9a-f]{8}$/
const HASH = /^[0-9a-f]{64}$/
const COMMIT = /^(?:[0-9a-f]{40}|[0-9a-f]{64})$/
const BRANCH = /^[a-z0-9][a-z0-9-]{0,60}$/ // sessions_land_worktree.py NAME, and no word it could take for an option

const [LET_IN, LET_LAND, SHOW_FILES, NO] = ['Let in', 'Let it land', 'Show the files', 'No']
const CODE_WORKS = 'The code that chat shows still lets it in.'
const OPENED = 'You opened it in this folder.'
const NOT_SEEN_OPENED = 'Sinter cannot see that you opened it: it may be a chat another program started.'
const BY_CODE = `Sinter cannot see here that a press in VS Code is yours. ${CODE_WORKS}`
const UPDATE = 'This Sinter does not know that press, so nothing changed. Run "Sinter: Update Sinter" first.'
const TOO_LATE = 'Sinter did not answer in time, and nothing changed.'
const NOT_CLEAR = 'Sinter did not say clearly what became of your press.'
























// Whether a yes here could count: on Windows a press that Sinter's own reading could not prove gets no button.
const canPress = (seatPress         , platform        )          =>
  canProve(seatPress, platform) && fields(seatPress)?.provable !== false

const isText = (value         )                  => typeof value === 'string'
const isStamp = (value         )                  => clock(value, new Date()) !== ''
const listOf = (value         )            => (Array.isArray(value) ? value : [])

const joinAsked = (value         , isProvable         )                  => {
  const { id, label, hash, opened, at } = fields(value) ?? {}
  if (!isText(id) || !CODEX_ID.test(id) || !isText(label) || !isText(hash) || !HASH.test(hash) || !isStamp(at)) return null
  const called = oneLine(label).trim()
  return { key: `join ${id} ${hash} ${at}`, yes: isProvable ? LET_IN : '', no: isProvable ? NO : NOT_NOW, files: [], wayOut: CODE_WORKS,
    text: `Let Codex chat ${id} into this project's messages? ${isProvable ? '' : `${BY_CODE} `}${opened === true ? OPENED : NOT_SEEN_OPENED} ` +
      (called ? `It calls itself ${quoted(called)}.` : 'It gives no name that can be shown.'),
    press: isYes => (isYes ? [['msg', 'admit', '--pressed', id, hash], `admit ${id} ${hash}`]
      : [['msg', 'admit', '--no', id, hash, '--pressed'], `refuse ${id} ${hash}`]),
    // The script's own first line holds the label bare; its last one says whether that chat was woken.
    done: (isYes, stdout) => (isYes ? `Codex chat ${id} is in this project's messages now. ${refusal(stdout.trim().split('\n').at(-1) ?? '')}`.trim()
      : `Codex chat ${id} is not let in. For a while VS Code asks about no Codex chat; a code still lets one in.`) }
}

// A name that reads as more than one, or as our words, stands in quotes; one that cannot stand whole takes no yes.
const isWhole = (path        )          => oneLine(path) === path && path.search(QUOTES) < 0
const named = (path        )         => (/[^\p{L}\p{N}_./@+~-]/u.test(path) ? `"${path}"` : path)
const guards = (count        )         => (count === 1 ? '1 file that guards Sinter' : `${count} files that guard Sinter`)

// Every file that is the user's alone, or that sessions load from now on, is named, whole, or the text is null: no yes then.
const landingText = (branch        , own          , others          , loaded          , before        , from        )                => {
  const yours = own.length ? ` Yours alone to change: ${own.map(named).join(', ')}.` : ''
  const now = loaded.length ? ` From then on every chat loads ${loaded.map(named).join(', ')}: your yes covers the whole text.` : ''
  for (let count = Math.min(NAMED_MAX, others.length); count >= 0; count--) {
    const more = others.length - count
    const names = count ? `: ${others.slice(0, count).map(named).join(', ')}${more ? ` and ${more} more` : ''}` : ''
    const rest = others.length ? ` It ${own.length ? 'also ' : ''}changes ${guards(others.length)}${names}.` : ''
    const text = `${before}Let ${branch} land on main?${yours}${now}${rest}${from}`
    if (text.length <= MESSAGE_MAX) return text
  }
  return null
}

const landingAsked = (value         )                  => {
  const { branch, sha, by, files, own, loaded = [], hash, plain, at, noAt } = fields(value) ?? {}
  if (!isText(branch) || !BRANCH.test(branch) || !isText(sha) || !COMMIT.test(sha) || !isText(hash) || !HASH.test(hash) || !isText(by) || !isStamp(at)
    || !Array.isArray(files) || !files.length || !files.every(isText) || !Array.isArray(own) || !own.every(path => files.includes(path))
    || !Array.isArray(loaded) || !loaded.every(isText)) return null
  const others = files.filter(path => !own.includes(path))
  const author = oneLine(by).trim()
  const chat = author ? quoted(author) : 'The chat that asked'
  const from = author ? ` Asked by ${chat}.` : ''
  const refusedAt = clock(noAt, new Date())
  const before = refusedAt && `You said no to an earlier commit of it at ${refusedAt}. `
  const text = plain === true && [...files, ...loaded].every(isWhole) ? landingText(branch, own, others, loaded, before, from) : null
  const yours = own.length ? `, ${own.length} of them yours alone to change` : ''
  const allow = ['land', '--allow', branch, sha, hash], shown = `${branch} ${sha} ${hash}`
  return { key: `land ${shown} ${at}`, yes: text ? LET_LAND : '', no: NO, wayOut: '',
    text: text ?? `${before}${branch} asks to land on main. It changes ${guards(files.length)}${yours}. They cannot all be named here whole, so VS Code ` +
      `cannot take your yes: this landing waits for a Claude coordinator.${from}`,
    files: [...own, ...others].map(path => ({ label: oneLine(path).replace(/\$\(/g, '$ ('), description: own.includes(path) ? 'yours alone to change' : '' })),
    press: isYes => (isYes ? [[...allow, '--pressed'], `land ${shown}`] : [[...allow, '--no', '--pressed'], `no-land ${shown}`]),
    done: (isYes, stdout) => (isYes ? `${chat} can land it now. It is not told by itself: tell it, or it sees your answer when it next looks at its questions.`
      : refusal(stdout) || `${branch} does not land.`) }
}

// What holds the next question back: a question for HOLD_MS from when it was shown, a press of ours until it ends.


class PressAsk {


                             // of ours, still to be answered or closed
                          // a question waits for the end of those


  constructor(host              ) {
    this.host = host
    this.holds = new Set()
    this.unanswered = 0
    this.isHeld = this.disposed = false
  }

  hold(isOurs         , isPress = false)             {
    const hold       = { isOurs, timer: null }
    const end = ()       => {
      clearTimeout(hold.timer ?? undefined)
      if (this.holds.delete(hold) && isOurs) this.isHeld = true // the seat's question may have waited, and says so to nobody
    }
    this.holds.add(hold)
    if (!isPress) {
      hold.timer = setTimeout(() => {
        end()
        this.turn()
      }, HOLD_MS)
      hold.timer.unref?.() // never holds a process open (tests)
    }
    return end
  }

  // Another part's question: ours waits.
  counted                        (ask                                                    )                                                 {
    return (...args) => {
      const end = this.hold(false)
      const asked = new Promise                    (resolve => resolve(ask(...args)))
      const over = ()       => {
        end()
        this.turn()
      }
      asked.then(over, over)
      return asked
    }
  }

  // One of ours holds the seat's question back too.
  get isAsking()          {
    return [...this.holds].some(({ isOurs }) => isOurs)
  }

  isUp()          {
    return this.holds.size > 0 || this.host.isMoving()
  }

  // What was up holds no longer: what waited behind it is read anew, never asked from an old answer.
  turn()       {
    const folder = this.host.folder()
    if (this.disposed || !this.isHeld || this.isUp() || !folder) return
    this.isHeld = false
    void this.host.read(folder).catch(() => {})
  }

  waiting({ project, seatPress, joins, landings }         )             {
    const isProvable = this.host.canPress(seatPress)
    return [...listOf(joins).map(each => joinAsked(each, isProvable)), ...(isProvable ? listOf(landings).map(landingAsked) : [])]
      .filter(question => question !== null).map(question => ({ ...question, key: `${question.key} ${project}` }))
  }

  // Each answer of the script, whoever asked for it, after the seat's own part had it.
  look(folder        , offered         )       {
    if (this.disposed || this.host.folder() !== folder) return
    const asked = this.host.declined()
    const next = this.waiting(offered).find(({ key }) => !asked.includes(key))
    if (next && (this.isUp() || this.unanswered >= UNANSWERED_MAX)) this.isHeld = true
    else if (next) void this.ask(next, folder)
  }

  // Once, over all windows: written down before it is shown.
  async ask(question          , folder        )                {
    let end = this.hold(true)
    const holdOn = (isPress         )       => {
      const before = end
      end = this.hold(true, isPress)
      before()
    }
    try {
      this.host.decline(question.key)
      const isYes = await this.answer(question, () => holdOn(false))
      if (isYes === null) return
      holdOn(true)
      await this.press(question, isYes, folder)
    } catch {
      this.host.tell(NOT_CLEAR)
    } finally {
      end()
      this.isHeld = true // one of ours less, held or not till now
      this.turn()
    }
  }

  // null: closed, or [Not now].
  async answer({ text, yes, no, files }          , shownAgain            )                          {
    let answer
    this.unanswered++
    try {
      do {
        if (answer === SHOW_FILES) {
          await this.host.list(files, `${files.length === 1 ? 'The file' : `The ${files.length} files`} of this landing that guard${files.length === 1 ? 's' : ''} Sinter`)
          shownAgain()
        }
        answer = await this.host.ask(text, ...(yes ? [yes] : []), ...(files.length ? [SHOW_FILES] : []), no)
      } while (answer === SHOW_FILES)
    } finally {
      this.unanswered--
    }
    return yes !== '' && answer === yes ? true : answer === NO ? false : null
  }

  async press(question          , isYes         , folder        )                {
    if (this.host.folder() !== folder) return this.host.tell(OTHER_PROJECT)
    const { exit, stdout } = await this.host.run(...question.press(isYes), folder)
    this.host.tell(exit === 0 ? question.done(isYes, stdout) : await this.refused(question, exit, stdout, folder))
  }

  // Nothing here says that something changed.
  async refused({ key, wayOut }          , exit               , stdout        , folder        )                  {
    const withWay = (words        )         => `${words} ${wayOut}`.trim()
    if (exit === null) { // out of time says nothing of the press: the question that still waits does
      const now = await this.host.read(folder)
      return now && this.waiting(now).some(each => each.key === key) ? withWay(TOO_LATE) : NOT_CLEAR
    }
    if (exit === 2) return withWay(UPDATE)
    const words = refusal(stdout) || NOT_CLEAR
    return exit === UNPROVEN_EXIT ? withWay(words) : words
  }

  dispose()       {
    this.disposed = true
    for (const { timer } of this.holds) clearTimeout(timer ?? undefined)
  }
}

const api = { PressAsk, canPress, MESSAGE_MAX, HOLD_MS }
module.exports = api

