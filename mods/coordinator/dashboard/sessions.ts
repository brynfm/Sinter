// Board page part: the Sessions section.
// Parts share one scope: the build joins them, in tsconfig.json `files` order, into app.js (one classic script).

// ---- Sessions ----------------------------------------------------------------------------------------------------

let terminalIds = new Set<string>() // sessions with a terminal open in this window, as the extension reports them

// The running session or coordinator a term beside this id would open; null for a closed one or none.
const termTarget = (board: Board | null | undefined, id: string | null): { id: string; name: string } | null => {
  if (!board || !id) return null
  const s = board.sessions.find(x => x.id === id)
  if (s) return { id: s.id, name: nameOf(s) }
  const co = board.coordinator
  return co && co.running && co.id === id && !isOutsideClaude(co) ? { id: co.id, name: co.name || 'coordinator' } : null
}

// The side bar's term, beside a running session's name wherever it appears (user, 2026-10-14: no scrolling to
// Sessions): the extension brings the session's Claude tab forward and opens or shows its terminal in its project
// folder. Accent-filled while that terminal is open. Inside a clickable row, the click stays the button's.
const termControl = (board: Board | null | undefined, id: string | null): HTMLElement | null => {
  const s = vscode ? termTarget(board, id) : null
  if (!s) return null
  const open = terminalIds.has(s.id)
  return h(`button.ctl.term${open ? '.open' : ''}`, { type: 'button', 'data-focus': `term:${s.id}`,
    title: open ? `Show ${s.name} and its terminal` : `Show ${s.name} and open a terminal in its project folder`,
    onclick: e => { e.stopPropagation(); vscode?.postMessage({ type: 'terminal', id: s.id }) },
    onkeydown: e => e.stopPropagation() }, 'term')
}
// The coordinator's row (j363, the user 2026-10-20: they run commands in its window): first in Sessions, in a group of its
// own, counted in nothing (sessions.py leaves it out of `sessions` and of the day's working). Null with no coordinator
// or when the filter leaves it out.
const coordinatorBusy = (co: BoardCoordinator): boolean => co.isBusy ?? (co.state === 'busy')
// Outside Claude nobody can look into the chat: when it was last seen; `running` false says it has left.
const outsideSeatState = (co: BoardCoordinator): { text: string; tone: string } => {
  const seen = ms(co.lastSeen)
  return !co.running ? { text: 'its chat has left', tone: 'warn' }
    : { text: Number.isFinite(seen) ? `last seen ${dateClockOf(seen)}` : 'never seen', tone: '' }
}
const coordinatorEntry = (board: Board | null | undefined, query = ''): { id: string; name: string; state: { text: string; tone: string } } | null => {
  const co = board && board.coordinator
  if (!co) return null
  const name = co.name || 'coordinator'
  const q = String(query || '').trim().toLowerCase()
  if (q && !name.toLowerCase().includes(q) && !'coordinator'.includes(q)) return null
  const state = isOutsideClaude(co) ? outsideSeatState(co)
    : !co.running ? { text: 'not running', tone: 'warn' }
    : co.state === 'waiting' ? { text: 'waiting for you', tone: 'warn' }
      : coordinatorBusy(co) ? { text: 'busy', tone: 'on' } : { text: co.state === 'busy' ? 'idle' : co.state || 'idle', tone: '' }
  return { id: co.id, name, state }
}
// The coordinator's own row, alone (its group's or its role's).
const coordinatorItem = (board: Board, query: string): HTMLElement | null => {
  const co = coordinatorEntry(board, query)
  if (!co) return null
  return h('li.row.coordinator', { id: `row-${co.id}` },
    h('div.row-top.wraps', {}, sessionLink(isOutsideClaude(board.coordinator) ? null : co.id, co.name),
      h(`span.state${co.state.tone ? `.${co.state.tone}` : ''}`, {}, co.state.text),
      ...queueInfo(board.coordinator).map(text => h('span.counts', {}, text)),
      fableMarkSpan(board.coordinator && board.coordinator.fableMark), termControl(board, co.id)))
}
const coordinatorRow = (board: Board, query: string): HTMLElement | null => {
  const item = coordinatorItem(board, query)
  if (!item) return null
  return h('div.group.honorary', {},
    h('h3.group-title', { title: "Never counted toward the day's sessions at once" }, 'Coordinator'),
    h('ul.group-rows', {}, item))
}

// ---- Antigravity chats, Pi sessions, Codex members (board --json `antigravity[]`, `piSessions[]`, `codexSessions[]`):
// shown, never acted on; a place they hold comes from sessions.py (placeHolders), never counted here.

// Who holds a place, one `name: why` line each: the sessions, then the Antigravity chats, then the Pi sessions, then
// the Codex chats with an open task (j774; never a clickable id).
const codexPlaceText = (r: CodexPlace): string => {
  const since = ms(r.since)
  return `${r.label} (Codex): task ${r.task}${Number.isFinite(since) ? ` since ${clockOf(since)}` : ''}${r.more > 0 ? ` +${r.more} more` : ''}`
}
const placeHolders = (board: Board): string => [
  ...board.sessions.filter(s => s.place).map(s => `${nameOf(s)}: ${placeWhy(s).replace(/^holds a place: /, '')}`),
  ...(board.antigravity || []).filter(r => r.place).map(r => `${r.name} (Antigravity): ${r.place}`),
  ...(board.piSessions || []).filter(r => r.place).map(r => `${r.name} (Pi): ${r.place}`),
  ...(board.codexPlaces || []).map(codexPlaceText),
].join('\n')

// One row per chat the filter keeps. state: quiet <age> (set by quietSeconds) over never seen over busy or idle; the
// status is the board's own quoted text, shown as it came. A missing quietSeconds or a missing or bad seenAt reads
// as not quiet / never seen, never NaN (j215 B4-M3).
type AgEntry = { name: string; id: string; state: { text: string; tone: string }; status: string; open: number; place: string; title: string }
const outsideKept = <R extends AgBoardRow>(rows: R[] | null | undefined, query: string): R[] => {
  const q = String(query || '').trim().toLowerCase()
  return (rows || []).filter(r => !q || r.name.toLowerCase().includes(q) || (r.status || '').toLowerCase().includes(q))
}
const outsideEntry = (r: AgBoardRow): AgEntry => {
  const seen = ms(r.seenAt)
  const quiet = Number.isFinite(r.quietSeconds) ? r.quietSeconds as number : null
  return { name: r.name, id: r.id,
    state: quiet !== null ? { text: `quiet ${span(quiet / 60)}`, tone: 'warn' }
      : !Number.isFinite(seen) ? { text: 'never seen', tone: '' } : { text: r.busy ? 'busy' : 'idle', tone: r.busy ? 'on' : '' },
    status: r.status || 'No status.', open: r.open, place: r.place ? `holds a place: ${r.place}` : '',
    title: Number.isFinite(seen) ? `Seen ${clockOf(seen)}` : 'Never seen' }
}
const agEntries = (board: Board | null | undefined, query: string): AgEntry[] => outsideKept(board && board.antigravity, query).map(outsideEntry)

// A Pi session's row (j381): an Antigravity row's fields + the model as the board quoted it, today's cost in USD ('' when
// the state keeps none) and the no-extension mark (Pi spec D5), as the text board shows them.
type PiEntry = AgEntry & { model: string; cost: string; noExtension: boolean }
const NO_EXTENSION_TEXT = '(no extension: restart Pi)'
const piEntry = (r: PiBoardRow): PiEntry => ({ ...outsideEntry(r), model: r.model || '',
  cost: Number.isFinite(r.costToday) ? `${(r.costToday as number).toFixed(2)} USD today` : '', noExtension: Boolean(r.noExtension) })
const piEntries = (board: Board | null | undefined, query: string): PiEntry[] =>
  outsideKept(board && board.piSessions, query).map(piEntry)

// One outside row: its name is plain text, no open, term or other control.
type OutsideShown = AgEntry & { model?: string; cost?: string; noExtension?: boolean }
const outsideItem = (kind: string, r: OutsideShown): HTMLElement => h(`li.row.${kind}`, {},
  h('div.row-top.wraps', {}, h('span.name', {}, r.name), h(`span.state${r.state.tone ? `.${r.state.tone}` : ''}`, { title: r.title }, r.state.text),
    r.noExtension ? h('span.state.warn', {}, NO_EXTENSION_TEXT) : null,
    r.open ? h('span.dim', {}, `${r.open} open`) : null, r.place ? h('span.dim', {}, r.place) : null,
    r.model ? h('span.dim', {}, `model ${r.model}`) : null, r.cost ? h('span.dim', {}, r.cost) : null),
  h('div.muted', {}, r.status))
// A group of outside rows.
const outsideGroup = (title: string, kind: string, rows: OutsideShown[]): HTMLElement | null => {
  if (!rows.length) return null
  return h('div.group', {},
    h('h3.group-title', {}, `${title} `, h('span.count', {}, String(rows.length))),
    h('ul.group-rows', {}, rows.map(r => outsideItem(kind, r))))
}
// The Antigravity group; null when the board has none.
const agBlock = (board: Board | null | undefined, query: string): HTMLElement | null => outsideGroup('Antigravity', 'antigravity', agEntries(board, query))
// The Pi group, under it (j381); null when the board has none or is older data without `piSessions`.
const piBlock = (board: Board | null | undefined, query: string): HTMLElement | null => outsideGroup('Pi', 'pi', piEntries(board, query))
// The Codex group, under Pi's (j636 S1d): role members, the shared state (never seen until Codex has hooks); null when
// the board has none or is older data without `codexSessions`. The one that coordinates has the coordinator's row.
const codexEntries = (board: Board | null | undefined, query: string): AgEntry[] => {
  const lead = board && isOutsideClaude(board.coordinator) ? board.coordinator?.id : null
  return outsideKept(board && board.codexSessions?.filter(row => row.id !== lead), query).map(outsideEntry)
}
const codexBlock = (board: Board | null | undefined, query: string): HTMLElement | null => outsideGroup('Codex', 'codex', codexEntries(board, query))

// A name and its term as one item of the row, so the row lays out as it did with the name alone.
const withTerm = (name: HTMLElement, term: HTMLElement | null): HTMLElement => (term ? h('span.who', {}, name, term) : name)

// The status line's age on a row: amber when the session worked past it (`stale`, board truth §4), muted from two
// hours otherwise.
const statusAge = (status: BoardStatus | null, board: Board): { text: string; warn: boolean } | null => {
  const age = status ? since(status.ageMinutes, board) : null
  if (age === null || !status) return null
  if (status.stale) return { text: `status ${span(age)} old: may be out of date`, warn: true }
  return age >= 120 ? { text: `status ${span(age)} old`, warn: false } : null
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const dateClockOf = (t: number): string => `${new Date(t).getDate()} ${MONTHS[new Date(t).getMonth()]} ${clockOf(t)}`

// Claude tabs never typed into (board truth §6): no rows, one quiet line; null when none.
const emptyTabsLine = (board: Board | null | undefined): string | null => {
  const tabs = (board && board.emptyTabs) || []
  if (!tabs.length) return null
  const one = tabs.length === 1
  const oldest = Math.min(...tabs.map(t => ms(t.openedAt)).filter(Number.isFinite))
  const when = !Number.isFinite(oldest) ? ' yet' : one ? ` since ${dateClockOf(oldest)}` : `, the oldest since ${dateClockOf(oldest)}`
  return `${tabs.length} empty Claude tab${one ? '' : 's'} (nothing typed${when}): use or close ${one ? 'it' : 'them'} in VS Code`
}

// j55: a parked session's line (as the board's text row): why, by whom, since, until. null: not parked (absent in
// data from an older sessions.py, or null).
const parkText = (s: BoardSession, at?: string): string | null => {
  const park = s.park
  if (park == null) return null
  const end = park.until ? new Date(park.until) : null
  const date = end && Number.isFinite(end.getTime()) && end.toDateString() !== new Date(at ?? park.since).toDateString()
    ? `${end.getFullYear()}-${pad(end.getMonth() + 1)}-${pad(end.getDate())} ` : ''
  const until = park.until != null ? `, until ${date}${clockOf(ms(park.until))}` : ''
  return `${park.reason} (by ${park.by} since ${clockOf(ms(park.since))}${until})`
}

// A folded session row's counts, on its top line (j92): parked, its grant, requests, queued work, commands to run.
const foldedCounts = (s: BoardSession): string[] => [
  ...(s.park != null ? ['parked'] : []),
  ...(s.cleared ? [`${s.cleared.left} of ${s.cleared.count} cleared`] : []),
  ...(s.open && s.open.length ? [`${s.open.length} open`] : []),
  ...(s.queued && s.queued.length ? [`${s.queued.length} queued`] : []),
  ...(openAsksOf(s).length ? [`${openAsksOf(s).length} to run`] : []), // review M3: answered: not the user's
  ...(s.ready ? [`${s.ready} ready`] : []), // j161: work advance could grant now (sessions.py counts it)
  ...queueInfo(s),
]
// j161: running, nothing queued, idle long enough (sessions.py canClose; no TS copy of its rule): a quiet mark.
const canCloseMark = (s: BoardSession): { text: string; title: string } | null => s.canClose
  ? { text: 'can close', title: 'Nothing queued and idle a while: you may close its tab; it stays on the graph.' } : null
// j161 Part 3: in VS Code a close button (the extension checks again, then closes its one Claude tab); a browser has
// no tab to close: the mark only.
const closeControl = (s: BoardSession, inVsCode: boolean): { kind: 'button' | 'mark'; text: string; title: string } | null => {
  const mark = canCloseMark(s)
  if (!mark) return null
  return inVsCode
    ? { kind: 'button', text: 'close', title: 'Close its Claude tab: nothing queued and idle a while (checked again first); it stays on the graph.' }
    : { kind: 'mark', ...mark }
}
// j209 U5: finished while the user was not watching (sessions.py finishedUnseen; no TS copy of its rule): a quiet mark.
const unseenMark = (s: BoardSession): { text: string; title: string } | null => s.finishedUnseen
  ? { text: 'not seen', title: 'Finished while you were away: open its tab to mark it seen.' } : null
const unseenSpan = (s: BoardSession): HTMLElement | null => {
  const mark = unseenMark(s)
  return mark ? h('span.dim', { title: mark.title }, mark.text) : null
}
const canCloseSpan = (s: BoardSession): HTMLElement | null => {
  const control = closeControl(s, Boolean(vscode))
  if (!control) return null
  return control.kind === 'button'
    ? h('button.ctl.close', { type: 'button', 'data-focus': `close:${s.id}`, title: control.title,
      onclick: e => { e.stopPropagation(); vscode?.postMessage({ type: 'close', id: s.id }) },
      onkeydown: e => e.stopPropagation() }, control.text)
    : h('span.dim', { title: control.title }, control.text)
}

// `showSpace`: the activity view on a board with spaces tags each row with its space, first on the meta line: beside
// the name it cost the name its last letters at side-bar width. A one-line asleep row carries none.
// j404: a session the coordinator opened (`parent`) lists right after its parent, indented by depth. Rows nest within
// one list: a parent not in it (the coordinator is the header, a filter dropped it) leaves the child at top level, and
// a did-not-start row is never a child. `root`: the top row of its family, whose kind or space places the family.
type NestItem = { id: string; parent?: string | null; opened?: string | null }
type NestedRow<T> = { item: T; depth: number; root: T }
const nestRows = <T extends NestItem>(items: T[]): NestedRow<T>[] => {
  const listed = new Set(items.map(i => i.id))
  const nests = (i: T): boolean => Boolean(i.parent) && i.opened !== 'did not start' && i.parent !== i.id && listed.has(i.parent as string)
  const kids = new Map<string, T[]>()
  for (const i of items) if (nests(i)) kids.set(i.parent as string, [...(kids.get(i.parent as string) ?? []), i])
  const out: NestedRow<T>[] = []
  const seen = new Set<string>()
  const walk = (i: T, depth: number, root: T): void => {
    if (seen.has(i.id)) return
    seen.add(i.id)
    out.push({ item: i, depth, root })
    for (const kid of kids.get(i.id) ?? []) walk(kid, depth + 1, root)
  }
  for (const i of items) if (!nests(i)) walk(i, 0, i)
  for (const i of items) walk(i, 0, i) // a cycle of parents: no root above it, still drawn
  return out
}
// The kind group's rows: every family whose top row is of `kind`, a child under its parent even when its own kind differs.
const groupNested = (list: BoardSession[], kind: Kind): NestedRow<BoardSession>[] => nestRows(list).filter(r => kindOf(r.root) === kind)
// The space group's rows, running and closed together: a child nests under its parent whether or not the parent runs.
const spaceRows = (g: SpaceGroup): { item: BoardSession | BoardGone; depth: number; running: boolean }[] => {
  const runningIds = new Set(g.running.map(s => s.id))
  return nestRows<BoardSession | BoardGone>([...g.running, ...g.gone]).map(r => ({ item: r.item, depth: r.depth, running: runningIds.has(r.item.id) }))
}
// The parent's name when the parent's row is in the other list (running vs closed), so the child cannot nest under
// it: its row says `under <name>`. Null for no parent, one in the same list or missing (the coordinator), itself, or a
// did-not-start row (never under anyone).
const otherParent = (item: { id: string; parent?: string | null; opened?: string | null }, board: { sessions: BoardSession[]; notRunning?: BoardGone[] }): string | null => {
  if (!item.parent || item.parent === item.id || item.opened === 'did not start') return null
  const running = board.sessions.some(s => s.id === item.id)
  const [other, same] = running ? [board.notRunning ?? [], board.sessions] : [board.sessions, board.notRunning ?? []]
  const parent = other.find(p => p.id === item.parent)
  if (!parent || same.some(p => p.id === item.parent)) return null
  return parent.name || String(parent.id).slice(0, 8)
}
const underMark = (under: string | null): HTMLElement | null => under ? h('span.dim', { title: 'The session that opened it is listed apart' }, ` under ${under}`) : null
// The row's class suffix for its depth (style.css `.nested.depth-N`); none at top level.
const nestedClass = (depth: number): string => depth > 0 ? `.nested.depth-${Math.min(depth, 4)}` : ''

const sessionRow = (s: BoardSession, board: Board, changed: Set<string>, showSpace = false, depth = 0, under: string | null = null): HTMLElement => {
  const kind = kindOf(s)
  const st = stateText(s, board)
  const sleeping = asleep(s, board) && !needsYou(s)
  const folded = !sleeping && !openRows.has(s.id)
  const park = parkText(s, board.generatedAt)
  const classes = `li.row.${kind}${sleeping ? '.asleep' : ''}${needsYou(s) ? '.needs' : ''}${changed.has(s.id) ? '.changed' : ''}${folded ? '.folded' : ''}${park !== null ? '.parked' : ''}${nestedClass(depth)}`
  const state = h(`span.state${st.tone ? `.${st.tone}` : ''}`, { title: s.unverified ? 'Its process could not be checked' : null }, st.text)
  // The name is never cut (j373, user 2026-10-20: at side-bar width it went first): its own line, the controls below;
  // an asleep row stays one line while it fits and wraps the rest below the name when it does not.
  if (sleeping)
    return h(classes, { id: `row-${s.id}`, title: s.status ? s.status.doing : '' },
      h('div.row-top.wraps', {}, sessionLink(s.id, nameOf(s), s.name), underMark(under),
        park !== null ? h('span.counts', { title: park }, 'parked') : null,
        ...queueInfo(s).map(text => h('span.counts', {}, text)),
        state, unseenSpan(s), canCloseSpan(s), termControl(board, s.id)))
  const counts = folded ? foldedCounts(s) : []
  const fold = h('button.ctl.fold', { type: 'button', 'aria-expanded': String(!folded), 'data-focus': `session-fold:${s.id}`,
    title: folded ? 'Show all of it' : 'Fold it to a few lines', onclick: e => { e.stopPropagation(); toggleRow(s.id) } },
    foldMark(!folded))
  const top = [h('div.row-name', {}, sessionLink(s.id, nameOf(s), s.name), underMark(under)),
    h('div.row-top', {}, fold, counts.length ? h('span.counts', {}, counts.join(' · ')) : null, state, unseenSpan(s),
      canCloseSpan(s), termControl(board, s.id))]

  const status = s.status
  const meta: (string | HTMLElement)[] = []
  if (showSpace && s.space) meta.push(h('span.space-tag', {}, s.space))
  const fableMark = fableMarkSpan(s.fableMark)
  if (fableMark) meta.push(fableMark)
  if (s.cleared) {
    const pips: HTMLElement[] = []
    for (let i = 0; i < Math.min(s.cleared.count, 12); i++) pips.push(h(`i.pip${i < s.cleared.left ? '.left' : ''}`))
    meta.push(h('span', { title: s.cleared.tasks || null }, h('span.pips', { 'aria-hidden': 'true' }, pips),
      `${s.cleared.left} of ${s.cleared.count} cleared`, stuckMark(stuckOf(board, s.id, 'cleared'))))
  }
  if (s.open && s.open.length)
    meta.push(h('span', { title: s.open.map(r => `${r.from}: ${r.job}`).join('\n') }, `${s.open.length} open`,
      stuckMark(stuckOf(board, s.id, 'handover'))))
  if (s.queued && s.queued.length)
    meta.push(h('span', { title: s.queued.map(q => `j${q.id}: ${q.job}`).join('\n') }, `${s.queued.length} queued`))
  if (openAsksOf(s).length) meta.push(h('span.warn', { title: openAsksOf(s).map(a => a.run).join('\n') }, `${openAsksOf(s).length} to run`)) // review M3
  if (s.ready) meta.push(`${s.ready} ready`)
  meta.push(...queueInfo(s))
  if (s.waitsOn && !waitSaidByStuck(status, s.waitsOn))
    meta.push(h('span', { title: s.waitsOn.job }, `waits on ${s.waitsOn.name}`, stuckMark(stuckOf(board, s.id, 'wait')))) // else the stuck line says it
  if (s.releasedAt) meta.push(`released ${clockOf(ms(s.releasedAt))}`)
  const age = statusAge(status, board)
  if (age) meta.push(age.warn ? h('span.warn', {}, age.text) : age.text)

  // A click on the row, not on its buttons, folds or unfolds it.
  const onclick = (e: UiEvent): void => { if (!(e.target.closest && e.target.closest('button, a, input'))) toggleRow(s.id) }
  return h(classes, { id: `row-${s.id}`, onclick }, ...top,
    h('div.row-body', {},
      park !== null ? h('p.parked', {}, h('span.dim', {}, 'Parked: '), park) : null,
      ...(s.background || []).map(line => { // j475: what it waits on while it looks idle
        const shown = backgroundLineText(line, Date.now())
        return h(`p.bg.${shown.tone}`, { title: `Background ${line.kind}: ${line.what}` }, shown.text)
      }),
      s.state === 'waiting' ? h('p.question', {}, h('span.dim', {}, 'Waiting for: '), s.waitingFor || 'your answer in its window') : null,
      status && status.stuck ? h('p.question', {}, h('span.dim', {}, stuckLabel(status)), status.stuck) : null,
      doingOf(status) ? h('p.doing', {}, ...withHandle(doingOf(status))) : null,
      nextOf(s).length ? h('ol.steps', {}, nextOf(s).map(taskItem)) : null),
    !folded && meta.length ? h('div.meta', {}, meta) : null)
}

// The filter box's text (j92): Jobs and Sessions draw the board filterBoard leaves; Esc clears it.
let filterText = ''

type ActivityFilter = 'all' | 'busy' | 'idle'
let activityFilter: ActivityFilter = 'all'

// Use the same signals as the running graph. Unknown processes, quiet workers
// and sessions waiting for a reply remain reachable under All.
const byActivity = (board: Board, pick: ActivityFilter): Board => {
  if (pick === 'all') return board
  const co = board.coordinator
  const chats = (board as Board & { chats?: BoardChat[] }).chats // Codex chats in no role have no codexSessions row
  const outside = (row: AgBoardRow): boolean => Number.isFinite(ms(row.seenAt)) &&
    !Number.isFinite(row.quietSeconds) && Boolean(row.busy) === (pick === 'busy')
  return { ...board,
    coordinator: co?.running && !isOutsideClaude(co) && co.state !== 'waiting' && coordinatorBusy(co) === (pick === 'busy') ? co : null,
    sessions: board.sessions.filter(s => !s.unverified && s.state !== 'waiting' && busyNow(s) === (pick === 'busy')),
    antigravity: board.antigravity?.filter(outside),
    piSessions: board.piSessions?.filter(outside),
    codexSessions: board.codexSessions?.filter(outside),
    ...(chats ? { chats: chats.filter(c => c.tool !== 'codex' || (c.open && Number.isFinite(ms(c.seenAt ?? null)) // FR4
      && Boolean(c.busy) === (pick === 'busy'))) } : {}),
    notRunning: [] } as Board
}

// Sessions under their spaces, in the agreement's order, then those in none (a session whose space is not listed
// goes there too, never dropped); null when the board has no spaces: the kind groups and #gone stand as before.
const spaceGroups = (board: Board | null | undefined): SpaceGroup[] | null => {
  const spaces = (board && board.spaces) || []
  if (!board || !spaces.length) return null
  const list = sorted(board)
  const gone = (board && board.notRunning) || []
  const named = new Set(spaces.map(sp => sp.name))
  const group = (name: string, purpose: string, holds: (space: string | null | undefined) => boolean): SpaceGroup => {
    const running = list.filter(s => holds(s.space))
    return { name, purpose, running, gone: gone.filter(g => holds(g.space)), needs: running.filter(needsYou).length }
  }
  return [...spaces.map(sp => group(sp.name, sp.purpose, space => space === sp.name)),
    group('No space', '', space => !space || !named.has(space))].filter(g => g.running.length || g.gone.length)
}

// How the Sessions list is drawn: by activity (the kind groups) unless the viewer chose space and the board has
// spaces. User, 2026-10-14: space groups split the list in a way that read worse, so activity is the default.
const boardView = (board: Board | null | undefined, chosen: unknown): 'space' | 'activity' => chosen === 'space' && spaceGroups(board) ? 'space' : 'activity'

// A viewer's choice kept across reloads: in the side bar the webview's own state (`field`, beside the others), in a
// browser its storage (`key`); for this page's life alone when storage is refused (a private window).
const keptChoice = (field: string, key: string,
  host: { vscode: VsCodeApi | null; storage: () => Storage } = { vscode, storage: () => localStorage }): Kept => {
  let here: string | undefined
  return {
    read: () => {
      try {
        // The webview's saved state or the browser's storage: strings this page wrote.
        return (host.vscode ? (host.vscode.getState() || {})[field] as string | undefined : host.storage().getItem(key)) || here
      } catch {
        return here
      }
    },
    write: (value: string): void => {
      here = value
      try {
        if (host.vscode) host.vscode.setState({ ...(host.vscode.getState() || {}), [field]: value })
        else host.storage().setItem(key, value)
      } catch {
        // Storage refused: `here` keeps the choice until the page closes.
      }
    },
  }
}
const sessionsView = keptChoice('view', 'claude-board-view')
const jobsView = keptChoice('jobsView', 'claude-board-jobs-view')
const projectsOpenKept = keptChoice('projectsOpen', 'claude-board-projects-open')

// Session rows a viewer unfolded (j92, user 2026-10-15: rows fold to a few lines by default), kept like the views;
// read once a drawing. Ids of sessions gone from the board drop at the next toggle.
const openRowsKept = keptChoice('openRows', 'claude-board-open-rows')
const readOpenRows = (): Set<string> => {
  try {
    return new Set(JSON.parse(openRowsKept.read() || '[]'))
  } catch {
    return new Set()
  }
}
let openRows = new Set<string>()
const toggleRow = (id: string): void => {
  const board = data && data.board
  const open = new Set([...readOpenRows()].filter(x => board && board.sessions.some(s => s.id === x)))
  if (open.has(id)) open.delete(id)
  else open.add(id)
  openRowsKept.write(JSON.stringify([...open]))
  renderSessions(board, new Set())
}

// Needs-you groups a viewer opened or shut (T2), kept like the rows; keys of groups gone drop at the next toggle.
const needsOpenKept = keptChoice('needsOpen', 'claude-board-needs-open')
const readNeedsOpen = (): Record<string, NeedChoice> => {
  try {
    const chosen: unknown = JSON.parse(needsOpenKept.read() || '{}')
    if (!chosen || typeof chosen !== 'object') return {}
    // Only well-formed choices: storage this page wrote, an older shape dropped.
    return Object.fromEntries(Object.entries(chosen as Record<string, Partial<NeedChoice> | null>)
      .filter(([, c]) => c && typeof c.open === 'boolean' && Array.isArray(c.now))) as Record<string, NeedChoice>
  } catch {
    return {}
  }
}
const writeNeedsOpen = (chosen: Record<string, NeedChoice>): void => needsOpenKept.write(JSON.stringify(chosen))
const toggleNeedGroup = (group: NeedGroup): void => {
  const board = data && data.board
  const needs = board ? needsOf(board) : []
  writeNeedsOpen(needGroupToggled(readNeedsOpen(), group))
  keepFocus(document, () => byId('needs-rows'), () => renderNeeds(board || null, needs, new Set()))
}

// A folded space, per viewer: the side bar's own state, the browser's storage. DOM-side, so untested; foldKey is.
const FOLD_KEY = 'claude-board-folded'
const foldKey = (board: Board, name: string): string => `${board.project}|${name}`
const readFolded = (): Set<string> => {
  try {
    return new Set(vscode ? (vscode.getState() || {}).folded || [] : JSON.parse(localStorage.getItem(FOLD_KEY) || '[]'))
  } catch {
    return new Set()
  }
}
const writeFolded = (folded: Set<string>): void => {
  try {
    if (vscode) vscode.setState({ ...(vscode.getState() || {}), folded: [...folded] })
    else localStorage.setItem(FOLD_KEY, JSON.stringify([...folded]))
  } catch {
    // Storage refused (a private window): folding still works until the page closes.
  }
}

// A closed session: its name, reopen in the side bar, what it holds. `tag` is plain `li` in the Not running list
// (its markup as before spaces), `li.row.gone` inside a space.
// The Not running fold's summary (j105 D9); none closed: no text, and the fold is hidden. `holding`: how many hold
// open or queued work, so the shut fold says what waits inside it (D8).
// `didNotStart` (j404): opened sessions that never started count apart, not in `count`.
const goneSummary = (count: number, holding: number, didNotStart = 0): string => {
  if (count <= 0 && didNotStart <= 0) return ''
  return [count > 0 ? `Not running ${count}` : 'Not running', didNotStart > 0 ? `${didNotStart} did not start` : '',
    holding > 0 ? `${holding} ${holding === 1 ? 'holds' : 'hold'} work` : ''].filter(Boolean).join(', ')
}
// A closed session whose transcript is gone (j157): nothing to reopen; the marker says why and the way out.
// j404: an opened session that did not start has no conversation to reopen: it says so and what clears it (`forget`).
// Spec G4: its commands name it by its full id (no resolver pools here to shorten it safely), never by its name.
const goneCommandId = (id: unknown): string => /^[0-9A-Za-z][0-9A-Za-z-]*$/.test(String(id)) ? String(id) : '<its id>'
const goneMark = (g: BoardGone): { text: string; title: string; forget?: string } | null => g.opened === 'did not start'
  ? { text: 'did not start', forget: `forget ${goneCommandId(g.id)}`,
      title: 'It never started. The row stays until it is forgotten: sessions.py forget.' }
  : g.transcriptGone
  ? { text: 'transcript gone',
      title: `Its conversation file is gone: sessions.py recover-prompt ${goneCommandId(g.id)} rebuilds a starting prompt, or forget it.` }
  : null
const goneRow = (g: BoardGone, tag = 'li', depth = 0, under: string | null = null): HTMLElement => { const mark = goneMark(g); return h(`${tag}${nestedClass(depth)}`, {}, h('span.name', {}, g.name || `(no name) ${String(g.id).slice(0, 8)}`), underMark(under),
  mark ? h('span.dim', { title: mark.title }, ` ${mark.text} `) : null,
  mark && mark.forget ? h('span.dim', { title: mark.title }, `${mark.forget} `) : null,
  vscode && !mark ? h('button.ctl.reopen', { type: 'button', 'data-focus': `reopen:${g.id}`, title: reopenTitle(g.terminalTab),
    onclick: () => vscode.postMessage({ type: 'reopen', id: g.id }) }, 'reopen') : null,
  g.open ? h('span.warn', {}, `${g.open} open `) : null,
  g.queued ? h('span.warn', {}, `${g.queued} queued `) : null,
  ...queueInfo(g).map(text => h('span.dim', {}, text + ' ')),
  ...withHandle(doingOf({ doing: g.doing, currentJob: g.currentJob })),
  nextOf(g).length ? h('ol.steps', {}, nextOf(g).map(taskItem)) : null) }

const spaceGroup = (g: SpaceGroup, board: Board, changed: Set<string>): HTMLElement => {
  const key = foldKey(board, g.name)
  const open = !readFolded().has(key)
  const toggle = () => {
    const folded = readFolded()
    if (open) folded.add(key)
    else folded.delete(key)
    writeFolded(folded)
    renderSessions(data && data.board, new Set())
  }
  return h('div.group.space', { 'data-focus-row': key },
    h('h3.group-title', { title: g.purpose || '' },
      h('button.ctl.fold', { type: 'button', 'aria-expanded': String(open), title: open ? 'Fold this space' : 'Unfold this space',
        'data-focus': `space-fold:${key}`, onclick: toggle }, foldMark(open)), ' ', g.name, ' ', h('span.count', {}, String(g.running.length)),
      g.needs ? h('span.warn', {}, ` ${g.needs} need${g.needs === 1 ? 's' : ''} you`) : null),
    open ? h('ul.group-rows', {}, spaceRows(g).map(r => r.running
      ? sessionRow(r.item as BoardSession, board, changed, false, r.depth, r.depth ? null : otherParent(r.item, board))
      : goneRow(r.item as BoardGone, 'li.row.gone', r.depth, r.depth ? null : otherParent(r.item, board)))) : null)
}

// The two views as a pair of switches; drawn only when the board has spaces.
const viewSwitch = (view: string): HTMLElement => h('div.view-switch', {}, 'Group by ',
  ['activity', 'space'].map(choice => h('button.ctl', { type: 'button', 'aria-pressed': String(view === choice),
    'data-focus': `session-view:${choice}`,
    title: choice === 'activity' ? 'Group sessions by what they are doing' : 'Group sessions by space',
    onclick: () => {
      sessionsView.write(choice)
      renderSessions(data && data.board, new Set())
      renderSide(data && data.board)
    } }, choice)))

// The Sessions list, and the Roles block above it only while the list is not drawn by role (j614 S6 T3).
let roleRowsDrawn = false
const renderSessions = (whole: Board | null | undefined, changed: Set<string>): void => {
  keepFocus(document, () => byId('groups'), () => drawSessions(whole, changed))
  const rolesBox = document.getElementById('roles') // absent in a page from before j529
  if (rolesBox) renderRoles(rolesBox, roleRowsDrawn ? null : whole || null)
}

// Today's kind groups (Working, Granted, ...) over a board's sessions.
const kindGroups = (board: Board, changed: Set<string>, showSpace: boolean, whole?: Board): HTMLElement[] => {
  const list = sorted(board)
  const listed = new Set(list.map(s => s.id))
  const under = (s: BoardSession): string | null => otherParent(s, board) ?? (whole ? parentName(s, whole, listed) : null)
  const out: HTMLElement[] = []
  for (const group of GROUPS) {
    const members = groupNested(list, group.kind)
    if (!members.length) continue
    out.push(h('div.group', {},
      h('h3.group-title', {}, group.title, ' ', h('span.count', {}, String(members.length))),
      h('ul.group-rows', {}, members.map(r => sessionRow(r.item, board, changed, showSpace, r.depth, r.depth ? null : under(r.item))))))
  }
  return out
}

// No role (T3): the chats in no role, by tool: Claude's in today's kind groups, then Antigravity, Pi, Codex.
const noRoleBlock = (rest: Board, changed: Set<string>, showSpace: boolean, query: string, whole: Board): HTMLElement[] => {
  const parts = [...kindGroups(rest, changed, showSpace, whole), agBlock(rest, query), piBlock(rest, query), codexBlock(rest, query)]
    .filter((part): part is HTMLElement => Boolean(part))
  return parts.length ? [h('h3.group-title.no-role', {}, 'No role'), ...parts] : []
}

const drawSessions = (whole: Board | null | undefined, changed: Set<string>): void => {
  const groups = byId('groups')
  roleRowsDrawn = false
  if (!whole) return fill(groups)
  openRows = readOpenRows()
  const matches = filterBoard(whole, filterText)
  if (!matches) return fill(groups)
  const board = byActivity(matches, activityFilter)
  byId('sessions').classList.toggle('filtered', activityFilter !== 'all')
  const none = activityFilter !== 'all' ? `No matching ${activityFilter} sessions.`
    : filterText.trim() ? `Nothing here matches "${filterText.trim()}".` : 'No session is running.'
  const bySpace = spaceGroups(board)
  const view = boardView(board, sessionsView.read())
  const switcher = bySpace ? viewSwitch(view) : null
  const tabs = activityFilter === 'all' ? emptyTabsLine(board) : null
  const quiet = tabs ? h('p.muted.empty-tabs', {}, tabs) : null
  const co = coordinatorRow(board, filterText)
  const ag = agBlock(board, filterText)
  const pi = piBlock(board, filterText)
  const codex = codexBlock(board, filterText)
  const empty = co || ag || pi || codex ? null : h('p.nothing', {}, none)
  if (view === 'space' && bySpace)
    return fill(groups, switcher, co, bySpace.length ? bySpace.map(g => spaceGroup(g, board, changed)) : empty, ag, pi, codex, quiet)
  const byRole = roleBoard(board, filterText)
  if (byRole) { // T3: the coordinator, the roles by state group, then No role; a narrowed list drops roles it emptied
    roleRowsDrawn = true
    const narrowed = activityFilter !== 'all' || Boolean(filterText.trim())
    const rows = [byRole.coordinator, ...byRole.roles].filter((r): r is RoleRow => r !== null
      && (!narrowed || r.chats.length > 0 || r.standby.some(s => s.chat)))
    const lead = byRole.coordinator ? null : co
    const rest = noRoleBlock(byRole.noRole, changed, Boolean(bySpace), filterText, board)
    return fill(groups, switcher, lead, rows.map(r => roleGroup(r, board, changed, Boolean(bySpace), filterText)),
      lead || rows.length || rest.length ? rest : h('p.nothing', {}, none), quiet)
  }
  const out = kindGroups(board, changed, Boolean(bySpace))
  fill(groups, switcher, co, out.length ? out : empty, ag, pi, codex, quiet)
}

// What a session is doing, as one string: a change in it flashes the row when new data comes.
const signatures = (board: Board): Map<string, string> =>
  new Map(board.sessions.map(s => [s.id, JSON.stringify([s.state, s.isBusy, s.status && s.status.doing,
    s.status && s.status.stuck, s.cleared && s.cleared.left])]))

// Sessions new or changed since `before`; none when there is no before (the first data shows no flashes).
const changedIds = (before: Map<string, string> | null, after: Map<string, string>): Set<string> =>
  new Set(before ? [...after].filter(([id, sig]) => before.get(id) !== sig).map(([id]) => id) : [])

// In the VS Code side bar a session opens its own tab (the extension checks it is open in this window first); on
// the full page, where no click can reach VS Code safely, it shows the session's row.
const openSession = (id: string, name: string | null): void => {
  if (vscode) vscode.postMessage({ type: 'open', id, name })
  else showRow(id)
}
// A closed column's click (j161): the side bar reopens it (the extension checks it runs nowhere); the page has no row.
const reopenSession = (id: string): void => {
  if (vscode) vscode.postMessage({ type: 'reopen', id })
}

// `name`: what a click posts, the session's own name (null when it has none: the side bar then says why, board
// truth §6); `label`: what the link shows.
const sessionLink = (id: string | null, label: string, name: string | null = label): HTMLElement =>
  id ? h('button.name.link', { type: 'button', 'data-focus': `session-name:${id}`, title: vscode ? `Open ${label}` : label, onclick: () => openSession(id, name) }, label)
    : h('span.name', {}, label)

const spaceForRow = (board: Board, id: string): string | undefined =>
  spaceGroups(board)?.find(group => group.running.some(s => s.id === id))?.name

const showRow = (id: string): void => {
  // The graph always shows every running session. Reveal its target when a
  // filter would otherwise make a browser click look like it did nothing.
  if (!byId(`row-${id}`) && activityFilter !== 'all') {
    document.querySelector<HTMLButtonElement>('#activity-filter button')?.click()
  }
  if (!byId(`row-${id}`) && filterText) {
    const field = byId('filter') as HTMLInputElement
    field.value = ''
    field.dispatchEvent(new Event('input'))
  }
  const board = data?.board
  if (!byId(`row-${id}`) && board && sessionsView.read() === 'space') {
    const name = spaceForRow(board, id)
    const folded = readFolded()
    if (name !== undefined && folded.delete(foldKey(board, name))) {
      writeFolded(folded)
      renderSessions(board, new Set())
    }
  }
  if (!byId(`row-${id}`) && board && roleRowsDrawn && openStandbyOf(board, id)) renderSessions(board, new Set())
  const row = byId(`row-${id}`)
  if (!row) return
  row.querySelector<HTMLButtonElement>('button.name')?.focus({ preventScroll: true })
  row.scrollIntoView({ behavior: still ? 'auto' : 'smooth', block: 'center' })
  row.classList.remove('unflash')
  row.classList.add('flash')
  setTimeout(() => { row.classList.remove('flash'); row.classList.add('unflash') }, 600)
}
