// Board page part: the graph of running sessions.
// Parts share one scope: the build joins them, in tsconfig.json `files` order, into app.js (one classic script).

// ---- The graph ---------------------------------------------------------------------------------------------------

const bars = new Map<string, HTMLElement>() // session id -> its column
const closedIds = new Set<string>() // the columns drawn as closed now: a click reopens (side bar) rather than opens
const drawnBoxes = new WeakMap<HTMLElement, string>() // a column's boxes as drawn: agents+background (j475)
const agentCols = new Map<string, HTMLElement>() // session id -> its agents' column, in the strip under the graph

// Why a session holds one of the day's places: the capped columns' meaning, and the readout's words for one.
const placeWhy = (s: BoardSession): string =>
  !s.place ? '' : `holds a place: ${s.place === 'spoken' ? `you spoke ${clockOf(ms(s.spokenAt))}` : s.place}`

const describe = (s: BoardSession, board: Board): { st: { text: string; tone: string }; what: string } => {
  const st = stateText(s, board)
  const what = s.status && s.status.stuck ? `${stuckLabel(s.status)}${s.status.stuck}` : s.status ? s.status.doing : ''
  return { st, what }
}

// A column, made once per id and kept, so a moved one keeps its transition.
const barOf = (id: string, name: string | null): HTMLElement => {
  let bar = bars.get(id)
  if (!bar) {
    bar = h('button.bar', {
      type: 'button',
      role: 'listitem',
      onmouseenter: () => point(id),
      onfocus: () => point(id),
      onmouseleave: () => point(null),
      onblur: () => point(null),
      onclick: () => (closedIds.has(id) ? reopenSession(id) : openSession(id, name)),
    })
    bars.set(id, bar)
  }
  return bar
}

const columnClasses = (c: { fill: number | null; cold: boolean }): string => `${c.fill !== null ? ' filled' : ''}${c.cold ? ' cold' : ''}`
const setColumn = (bar: HTMLElement, c: { height: number; fill: number | null }): void => {
  bar.style.setProperty('--h', `${c.height}%`)
  if (c.fill === null) bar.style.removeProperty('--fill')
  else bar.style.setProperty('--fill', `${c.fill}%`)
}

// Its agents' column under the bar: pointing or clicking it does what the bar does.
const agentColOf = (id: string, name: string | null): HTMLElement => {
  let col = agentCols.get(id)
  if (!col) {
    col = h('span.agent-col', {
      onmouseenter: () => point(id),
      onmouseleave: () => point(null),
      onclick: () => openSession(id, name),
    })
    agentCols.set(id, col)
  }
  return col
}
const setAgents = (col: HTMLElement, id: string, count: number | undefined, coordinator: boolean, background = 0): HTMLElement => {
  col.className = `agent-col${coordinator ? ' coordinator' : ''}${pointed === id ? ' pointed' : ''}`
  const boxes = agentBoxes(count)
  const hollow = Math.min(backgroundBoxes(background), AGENT_BOXES_MOST - boxes) // j475: its background tasks, after
  if (drawnBoxes.get(col) !== `${boxes}+${hollow}`) {
    drawnBoxes.set(col, `${boxes}+${hollow}`)
    col.replaceChildren(...Array.from({ length: boxes }, () => h('i')), ...Array.from({ length: hollow }, () => h('i.bg')))
  }
  return col
}

const renderGraph = (board: Board | null, needs: Need[]): void => {
  const box = byId('bars')
  box.style.setProperty('--cold', String(GRAPH_COLD / 100)) // the cold line's height: style.css .graph-cold
  const strip = document.getElementById('agents-strip') // an older index.html has none
  const list = board ? sorted(board) : []
  const seen = new Set<string>()
  const co = coordinatorBar(board)
  if (co) {
    seen.add(co.id)
    const bar = barOf(co.id, co.name)
    const agents = board && board.coordinator ? board.coordinator.agents : 0
    bar.className = `bar coordinator${co.busy ? ' busy' : ''}${co.needs ? ' needs' : ''}${columnClasses(co)}${pointed === co.id ? ' pointed' : ''}`
    setColumn(bar, co)
    bar.setAttribute('aria-label', `${co.name}, the coordinator, counted in nothing${agents ? `, ${agentsText(agents)}` : ''}`)
    box.append(bar)
    if (strip) strip.append(setAgents(agentColOf(co.id, co.name), co.id, agents, true, board && board.coordinator ? board.coordinator.backgroundRunning : 0))
  }
  if (board) list.forEach((s, index) => {
    seen.add(s.id)
    const bar = barOf(s.id, s.name)
    const column = columnOf(s, board)
    bar.className = `bar ${kindOf(s)}${needsYou(s) ? ' needs' : ''}${s.place ? ' holds' : ''}${columnClasses(column)}${pointed === s.id ? ' pointed' : ''}`
    setColumn(bar, column)
    bar.style.setProperty('--phase', `${-((index * 0.37) % 2.4).toFixed(2)}s`) // busy columns shimmer out of step
    if (!rendered && !still) bar.style.transitionDelay = `${index * 22}ms`
    const { st, what } = describe(s, board)
    bar.setAttribute('aria-label', `${nameOf(s)}, ${st.text}${s.place ? `, ${placeWhy(s)}` : ''}${s.agents ? `, ${agentsText(s.agents)}` : ''}${what ? `, ${what}` : ''}`)
    box.append(bar) // in order; an existing column moves and keeps its transition
    if (strip) strip.append(setAgents(agentColOf(s.id, s.name), s.id, s.agents, false, s.backgroundRunning))
  })
  // A closed bar carries the reopen click for a row with a session file. A stale-opening row with a file has started,
  // so that click is right; a did-not-start row has no file and never reaches closedColumns (j404 review M4).
  closedIds.clear()
  for (const c of closedColumns(board)) {
    seen.add(c.id)
    closedIds.add(c.id)
    const bar = barOf(c.id, c.name)
    bar.className = `${c.className}${pointed === c.id ? ' pointed' : ''}`
    setColumn(bar, { height: c.height, fill: null })
    bar.setAttribute('aria-label', `${c.name || String(c.id).slice(0, 8)}, ${c.text}`)
    box.append(bar)
    if (strip) strip.append(setAgents(agentColOf(c.id, c.name), c.id, 0, false)) // empty: keeps the strip in step
  }
  for (const [id, bar] of bars) if (!seen.has(id)) { bar.remove(); bars.delete(id) }
  for (const [id, col] of agentCols) if (!seen.has(id)) { col.remove(); agentCols.delete(id) }
  renderReadout(board, needs)
}

const point = (id: string | null): void => {
  pointed = id
  for (const [key, bar] of bars) bar.classList.toggle('pointed', key === id)
  for (const [key, col] of agentCols) col.classList.toggle('pointed', key === id)
  renderReadout(data && data.board, null)
}

// A terminal cursor: blinks while the mod writes on time, solid red when its data is stale (CSS, `.board.stale`).
const cursor = () => h('i.cursor', { 'aria-hidden': 'true' })

// The readout at rest (the user, 2026-10-30): how many of each kind, in the fewest words.
const readoutWords = (board: Board, needs: number): string[] => {
  const kinds = counts(board)
  const agents = agentsTotal(board)
  return [...(kinds.busy ? [`${kinds.busy} busy`] : []), ...(needs ? [`${needs} need${needs === 1 ? 's' : ''} you`] : []),
    ...(kinds.cleared ? [`${kinds.cleared} cleared`] : []), ...(kinds.queued ? [`${kinds.queued} queued`] : []),
    ...(kinds.empty ? [`${kinds.empty} no tasks`] : []), ...(kinds.unknown ? [`${kinds.unknown} unknown`] : []), ...(agents ? [`${agents} agent${agents === 1 ? '' : 's'}`] : [])]
}

const renderReadout = (board: Board | null | undefined, needsList: Need[] | null): void => {
  const out = byId('readout')
  out.title = ''
  if (!board) return fill(out)
  const agentsNote = (count: number | undefined) => count ? [' · ', h('span.on', {}, agentsText(count))] : []
  const co = pointed ? coordinatorBar(board) : null
  if (co && co.id === pointed && board.coordinator)
    return fill(out, h('b', {}, co.name), '  ', h(`span${co.needs ? '.warn' : co.busy ? '.on' : ''}`, {},
      coordinatorEntry(board)?.state.text || ''), ...agentsNote(board.coordinator.agents), cursor(),
      h('span.what', {}, 'The coordinator: counted in nothing.'))
  const closed = pointed ? closedColumns(board).find(c => c.id === pointed) : null
  if (closed)
    return fill(out, h('b', {}, closed.name || String(closed.id).slice(0, 8)), '  ', h(`span${closed.openMe ? '.warn' : '.dim'}`, {}, closed.text),
      cursor(), vscode ? h('span.what', {}, 'Click to reopen it.') : null)
  const s = pointed && board.sessions.find(x => x.id === pointed)
  if (s) {
    const { st, what } = describe(s, board)
    return fill(out, h('b', {}, nameOf(s)), '  ', h(`span${st.tone ? `.${st.tone}` : ''}`, {}, st.text),
      ...agentsNote(s.agents), s.place ? ` · ${placeWhy(s)}` : null, cursor(), what ? h('span.what', {}, what) : null)
  }
  const needs = needsList ? needsCount(needsList) : boardNeedsCount(board)
  const parts = readoutWords(board, needs).map(word => (/ needs? you$/.test(word) ? h('span.warn', {}, word)
    : / no tasks$/.test(word) ? h('span.empty-count', {}, word) : / agents?$/.test(word) ? h('span.on', {}, word) : word))
  // What the graph's marks mean: its title, never on show (the user, 2026-10-30).
  const legend = `Taller: worked more recently · over the dashed line: cache warm, the height over it the time left${board.contextCap ? ` · fill: context used of ${Math.round(board.contextCap / 1000)}k` : ''}` +
    ` · bright cap: holds a place · dim: cold cache · short dim columns at the end: closed sessions, amber ones to open · boxes under the line: agents running. ${vscode ? 'Click a column to open its session.' : 'Point at a column for its session.'}`
  out.title = legend
  fill(out, h('b', {}, String(board.sessions.length)), parts.flatMap(p => [' · ', p]), cursor())
}
