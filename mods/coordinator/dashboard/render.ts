// Board page part: not running, the live parts (clock, heartbeat, data age), rendering and new data.
// Parts share one scope: the build joins them, in tsconfig.json `files` order, into app.js (one classic script).

// ---- Heartbeat and not running -------------------------------------------------------------------------------------

const renderSide = (board: Board | null | undefined): void => {
  const mod = data && data.mod
  const facts: HTMLElement[] = []
  if (mod) {
    if (mod.lastWake)
      facts.push(h('dt', {}, 'Last wake'), h('dd', {}, clockOf(ms(mod.lastWake.at)), h('br'),
        h('span.muted', {}, mod.lastWake.reasons.join('; '))))
    else facts.push(h('dt', {}, 'Last wake'), h('dd.muted', {}, 'None since the mod loaded.'))
  }
  // The wake hold and a failed read: the header's #trouble (troubleLines), never behind this fold.
  const systemTitleEl = document.getElementById('system-title') // an older index.html has none
  if (systemTitleEl) systemTitleEl.textContent = systemTitle(board && board.tests)
  fill(byId('mod'), h('dt', {}, 'Updated'), h('dd', { id: 'updated' }), h('dt', {}, 'Next beat'),
    h('dd', { id: 'next-beat' }), facts)

  const lines = (mod && mod.log) || []
  fill(byId('log'), lines.length
    ? [...lines].reverse().map(line => {
        const at = line.indexOf(' ')
        const t = ms(line.slice(0, at))
        return h('li', {}, Number.isFinite(t) ? h('time', {}, secondsClockOf(t)) : null, Number.isFinite(t) ? line.slice(at + 1) : line)
      })
    : h('li', {}, 'Nothing logged since the mod loaded.'))
  const summary = byId('log-box').querySelector('summary')
  if (summary) summary.textContent = `Mod log (${lines.length})`

  // In the side bar, reopen opens a closed session's conversation in a Claude tab: the extension asks
  // sessions.py state first, and opens nothing for a session running anywhere. In the space view, each closed
  // session sits in its own space instead (spec §3). A fold at the foot of Sessions, hidden with none (j105 D9).
  const gone = (board && board.notRunning) || []
  const inSpaces = Boolean(board && boardView(board, sessionsView.read()) === 'space')
  const goneBox = document.getElementById('gone-box') // an older index.html has none
  if (goneBox) goneBox.hidden = inSpaces || gone.length === 0
  const unstarted = gone.filter(g => g.opened === 'did not start').length
  byId('gone-title').textContent = goneSummary(gone.length - unstarted, gone.filter(g => g.open || g.queued).length, unstarted)
  keepFocus(document, () => byId('gone'), () => fill(byId('gone'), inSpaces ? [] : nestRows(gone).map(r =>
    goneRow(r.item, 'li', r.depth, r.depth || !board ? null : otherParent(r.item, board)))))
}

// ---- Live parts: the clock, the heartbeat, the data's age -----------------------------------------------------------

// The footer (j105): the alarm and what to check while the data is stale; nothing while it is fresh (the time is
// under System, Updated) or missing (the notice says it).
const footLines = (hasData: boolean, stale: boolean, minutes: number | null): { flag: string; text: string } | null =>
  hasData && stale
    ? { flag: minutes === null ? 'No data yet' : `No update for ${span(minutes)}`,
        text: 'The coordinator mod writes this at least every two minutes from the coordinator’s session. ' +
          'Check that the session is open and the mod is enabled.' }
    : null

const MISSED_TWO = 'The coordinator mod has missed two updates: check that the coordinator session is open and the mod is enabled.'

const live = (): void => {
  const now = Date.now()
  byId('clock').textContent = clockOf(now)
  const mod = data && data.mod
  const written = mod ? ms(mod.writtenAt) : NaN
  const next = mod ? ms(mod.nextTickAt) : NaN
  const { stale, minutes } = staleness(mod, now)
  const beat = byId('beat')
  beat.classList.toggle('stale', Boolean(data) && stale)
  byId('board').classList.toggle('stale', Boolean(data) && stale)
  // The alarm sits under the clock, where the eye goes; the footer below keeps the explanation.
  byId('stale-row').hidden = !(data && stale)
  if (data && stale) byId('stale-flag').textContent = minutes === null ? 'no data' : `no update ${span(minutes)}`
  if (Number.isFinite(written) && Number.isFinite(next) && next > written)
    byId('beat-fill').style.width = `${Math.min(100, ((now - written) / (next - written)) * 100)}%`

  const updated = byId('updated')
  if (updated) updated.textContent = Number.isFinite(written) ? `${secondsClockOf(written)}, ${seconds(now - written)} ago` : 'never'
  const nextBeat = byId('next-beat')
  if (nextBeat) nextBeat.textContent = !Number.isFinite(next) ? 'unknown' : next > now ? `in ${seconds(next - now)}` : 'due now'

  const foot = footLines(Boolean(data), stale, minutes)
  const keeps = outsideKeeps(data && data.board)
  if (foot && keeps) foot.text = keeps
  byId('stale-flag').title = keeps || MISSED_TWO
  fill(byId('foot'), foot ? [h('span.stale', {}, foot.flag), h('br'), foot.text] : null)

  const needs = boardNeedsCount(data && data.board)
  const project = data && data.board ? data.board.projectName : 'Session'
  document.title = needs ? `(${needs}) needs you – ${project}` : `${project} board`
  const isWaiting = Boolean(data && data.board && needsOf(data.board).length) // older data has rows and no number
  setIcon(isWaiting ? 'needs' : data && stale ? 'stale' : 'ok')
}

// The tab icon's colours: the page tokens of the theme showing (`read`: a token's value, any spacing). A token that
// reads empty (no stylesheet yet): null, no icon; the page writes no colour of its own.
const ICON_COLOURS: [key: 'ground' | 'mark' | 'needs' | 'stale', token: string][] =
  [['ground', '--scrim'], ['mark', '--accent'], ['needs', '--amber'], ['stale', '--red']]
const iconColours = (read: (token: string) => string | null | undefined): Record<'ground' | 'mark' | 'needs' | 'stale', string> | null => {
  const out = { ground: '', mark: '', needs: '', stale: '' }
  for (const [key, token] of ICON_COLOURS) out[key] = (read(token) ?? '').trim()
  return Object.values(out).every(Boolean) ? out : null
}

let iconState: string | null = null
const setIcon = (state: 'needs' | 'stale' | 'ok'): void => {
  if (state === iconState || vscode) return
  const colours = iconColours(name => getComputedStyle(document.documentElement).getPropertyValue(name))
  if (!colours) return // the state is not kept: the next tick draws it
  iconState = state
  const c = document.createElement('canvas')
  c.width = c.height = 32
  const g = c.getContext('2d')! // a new canvas always has a 2d context
  g.fillStyle = colours.ground
  g.fillRect(0, 0, 32, 32)
  g.fillStyle = colours.mark
  g.fillRect(3, 3, 12, 3); g.fillRect(3, 3, 3, 12) // top-left bracket
  g.fillRect(17, 26, 12, 3); g.fillRect(26, 17, 3, 12) // bottom-right bracket
  if (state !== 'ok') {
    g.fillStyle = state === 'needs' ? colours.needs : colours.stale
    g.beginPath(); g.arc(21, 11, 7, 0, Math.PI * 2); g.fill()
  }
  let link = document.querySelector('link[rel="icon"]')
  if (!link) { link = h('link', { rel: 'icon' }); document.head.append(link) }
  link.setAttribute('href', c.toDataURL('image/png'))
}

// ---- Rendering ---------------------------------------------------------------------------------------------------

let seenSignatures: Map<string, string> | null = null // at the last new data
let seenNeeds: Map<string, boolean> | null = null

// A prompt can start waiting for a reply without changing its ask ID.
const needChanges = (before: Map<string, boolean> | null, needs: Need[]) => {
  const current = new Map(needs.map(n => [needKey(n), Boolean(n.now)] as const))
  const arrived = new Set<string>()
  if (before) for (const [key, urgent] of current)
    if (!before.has(key) || (urgent && !before.get(key))) arrived.add(key)
  return { current, arrived }
}

// `fresh`: new data, so flash what changed; a re-render of the same data (idle times moving on) flashes nothing.
const render = (fresh?: boolean): void => keepVisibleFocus(document, () => {
  const board = data && data.board
  const root = byId('board')
  root.classList.toggle('no-data', !board)
  const needs = board ? needsOf(board) : []
  let changed = new Set<string>()
  let arrived = new Set<string>()
  if (fresh && board) {
    const now = signatures(board)
    changed = changedIds(seenSignatures, now)
    seenSignatures = now
    const changes = needChanges(seenNeeds, needs)
    arrived = changes.arrived
    seenNeeds = changes.current
  }
  const rise = !rendered && board && !still
  if (rise) root.classList.add('rising')
  renderHeader(board)
  keepFocus(document, () => byId('needs-rows'), () => renderNeeds(board, needs, arrived))
  keepFocus(document, () => byId('projects-rows'), () => renderProjects(board))
  keepFocus(document, () => byId('jobs-body'), () => renderJobs(board))
  renderSessions(board, changed) // the Roles block too: hidden while the list is drawn by role (j614 S6 T3)
  renderSide(board)
  renderNotice(board)
  live()
  if (rise) {
    void root.offsetHeight // lay the empty columns out, so the rise has somewhere to start
    requestAnimationFrame(() => {
      root.classList.remove('rising')
      setTimeout(() => { for (const bar of bars.values()) bar.style.transitionDelay = '' }, 1500)
    })
  }
  if (board) rendered = true
})

const renderNotice = (board: Board | null | undefined): void => {
  const head = byId('head')
  const old = head.querySelector('.notice')
  if (old) old.remove()
  let notice = null
  if (!data)
    notice = h('p.notice', {}, h('b', {}, 'No data yet. '),
      "The coordinator's Claude chat writes this page; while another tool coordinates, any open Claude chat does.")
  // A failed read's error is said once, in #trouble (troubleLines); with the last board still showing, there alone.
  else if (!board && data.error)
    notice = h('p.notice', {}, h('b', {}, 'The board could not be read.'))
  if (notice) head.insertBefore(notice, byId('beat'))
}

// New data against the last: null to ignore it (a repeat, or not the board's data). A failed read keeps the last
// board, so the page never goes blank.
const merge = (prev: BoardData | null, received: unknown): BoardData | null => {
  if (!received || typeof received !== 'object' || !('mod' in received) || !received.mod) return null
  const next = received as BoardData // the mod's data file or the extension's post: board.ts's shape
  if (prev && next.mod.writtenAt === prev.mod.writtenAt) return null
  return !next.board && prev && prev.board ? { ...next, board: prev.board } : next
}

const accept = (next: unknown): void => {
  const merged = merge(data, next)
  if (!merged) return
  data = merged
  receivedAt = Date.now()
  render(true)
}
