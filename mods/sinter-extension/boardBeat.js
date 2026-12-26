// Generated from boardBeat.ts by mods/build/build.mts: edit the .ts and rebuild.
// While a chat outside Claude coordinates, no coordinator mod writes the board: this window runs Sinter's beat instead
// (`sessions.py beat --window`, sessions_beat.py), which asks the seat and what is due again. Under a Claude coordinator
// nothing is started: its mod writes the page a little over 2 minutes apart, so the file's age alone would not tell.
// Kept apart from `vscode` (all injected).
'use strict'



const path                             = require('node:path')
const { parseData }           = require('./board.js')

const LOOK_EVERY_MS = 30_000
const OLD_MS = 2 * 60_000
const AGAIN_MS = 5 * 60_000 // a run that left the file as it was: another place's seat, or a folder that cannot be written
const READ_AGAIN_MS = 1000 // a page file that is just being replaced can refuse a read on Windows
const LAPSES_MS = 10 * 60_000 // a request's life: sessions_usage.py REQUEST_MAX_AGE
const DATA = 'board-data.js'
// Copy; source skills/sessions/skill/sessions_beat.py CALLER_MARKS, CALLER_MARKS_START (a Python test pins it). VS Code may
// have been started from a chat's shell, whose marks would have the beat refused.
const DROPPED_ENV = ['AI_AGENT', 'CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_CODE_SESSION_ID', 'CLAUDE_PID',
  'CODEX_SESSION_ID', 'CODEX_THREAD_ID', 'CODEX_TOOL_CALL_ID', 'PI_CODING_AGENT', 'PI_SESSION_ID', 'SINTER_PI_MARK', 'SINTER_PI_PID']
const DROPPED_START = ['ANTIGRAVITY_', 'CODEX_SANDBOX']









const withoutMarks = (env     )      => Object.fromEntries(Object.entries(env).filter(([name]) => {
  const upper = name.toUpperCase()
  return !DROPPED_ENV.includes(upper) && !DROPPED_START.some(start => upper.startsWith(start))
}))

// The page's roles say who coordinates: they are written anew with every move of the seat.
const isOutsideClaude = (text               )          => {
  const roles = text === null ? null : parseData(text)?.board?.roles
  const holder = Array.isArray(roles) ? roles.find(line => line?.role === 'coordinator')?.holder : null
  return !!holder && typeof holder.harness === 'string' && holder.harness !== '' && holder.harness !== 'claude'
}

// Where and how the beat runs for a board: in its project, three folders above it, whatever folder the window is on. A window
// that does not hold the board never looks for a closed chat to open, so it offers none: the try would be lost.
const beatCall = (folder        , held               )                                   => ({
  cwd: path.join(folder, '..', '..', '..'),
  words: ['beat', '--json', ...(held !== null && path.relative(folder, held) === '' ? ['--window'] : [])],
})

// How many of the files in the requests folder still wait: neither answered on the page nor past their life, as one that
// nobody applies here (the coordinator is at home in another place) may never be deleted. The name begins with its time.
const pendingCount = (names                   , replies         , now        )         => {
  const answered = new Set((Array.isArray(replies) ? replies : []).map(reply => `${reply?.id}.json`))
  return names.filter(name => /^\d{1,16}-[0-9a-f]{4}\.json$/.test(name) && !answered.has(name)
    && now - parseInt(name, 10) <= LAPSES_MS).length
}

class BoardBeat {



                                   // a press that came while a beat ran: that one may have looked at the requests already



  constructor(host               ) {
    this.host = host
    this.timer = null
    this.isRunning = this.disposed = false
    this.pressedIn = this.unchanged = null
  }

  start()       {
    clearTimeout(this.timer ?? undefined)
    if (this.disposed) return
    void this.look()
    this.timer = setTimeout(() => this.start(), LOOK_EVERY_MS)
    this.timer.unref?.() // never holds a process open (tests)
  }

  // A request was just written beside the board shown here, which another window may hold: the beat applies it whatever the
  // page's age.
  pressed(folder        )       {
    void this.look(folder)
  }

  async look(pressedIn                = null, isAgain = false)                {
    if (this.disposed) return
    if (this.isRunning) {
      this.pressedIn = pressedIn ?? this.pressedIn
      return
    }
    const folder = pressedIn ?? this.host.folder()
    if (!folder) return
    const file = path.join(folder, DATA)
    let changedAt
    try {
      changedAt = this.host.changedAt(file)
      if (changedAt === null || !(pressedIn || this.isDue(folder, changedAt)) || !isOutsideClaude(this.host.read(file))) return
    } catch {
      if (!isAgain) setTimeout(() => void this.look(pressedIn, true), READ_AGAIN_MS).unref?.()
      return
    }
    this.isRunning = true
    try {
      await this.host.run(folder)
    } catch {
      // the next look decides again
    } finally {
      this.isRunning = false
    }
    // After a press the next look is not held back: its reply still has to reach the page.
    this.unchanged = !pressedIn && this.isStill(file, changedAt) ? { folder, changedAt, at: Date.now() } : null
    const next = this.pressedIn
    this.pressedIn = null
    if (next) await this.look(next)
  }

  isStill(file        , changedAt        )          {
    try {
      return this.host.changedAt(file) === changedAt
    } catch {
      return false // being replaced
    }
  }

  // Ages without their sign: the clock of a network folder, or this one set back, may stand on either side.
  isDue(folder        , changedAt        )          {
    const now = Date.now(), last = this.unchanged
    if (Math.abs(now - changedAt) < OLD_MS) return false
    return !last || last.folder !== folder || last.changedAt !== changedAt || Math.abs(now - last.at) >= AGAIN_MS
  }

  dispose()       {
    this.disposed = true
    clearTimeout(this.timer ?? undefined)
  }
}

const api = { BoardBeat, beatCall, pendingCount, withoutMarks, isOutsideClaude, LOOK_EVERY_MS, OLD_MS, AGAIN_MS, READ_AGAIN_MS, LAPSES_MS }
module.exports = api

