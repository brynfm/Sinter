// Board page part: Needs you.
// Parts share one scope: the build joins them, in tsconfig.json `files` order, into app.js (one classic script).

// ---- Needs you ---------------------------------------------------------------------------------------------------

// Each thing a session asks of you (j441): a command to run, or a question or decision, kept until the session marks it
// done whatever turns come between (j444); `now`, a prompt waiting on your reply now, not only something owed. `term`
// is the session it shows and opens (the coordinator's too: needOpens); `id` a session's own, none for the
// coordinator; `session` and `ask` are what a run click carries.
const needsOf = (board: Board): Need[] => {
  const out: Need[] = []
  const asked = (holder: BoardSession | BoardCoordinator, id: string | null, name: string, space: string | null = null): Need[] => openAsksOf(holder).map(a => {
    const age = (Date.now() - ms(a.at)) / MIN
    const need: Need = { id, session: holder.id, term: holder.id, name, space, question: a.dialog ? `${a.why} (dialog open: answer at the PC)` : a.why, askId: a.id,
      age: Number.isFinite(age) ? Math.max(0, age) : null, job: askJobOf(board, a, holder.id), now: Boolean(a.now),
      ...(a.later ? { later: true } : {}), ...(a.sameAs ? { sameAs: a.sameAs } : {}) }
    return a.run ? { ...need, run: a.run, ask: { id: a.id, at: a.at, run: a.run } } : need
  })
  // A stuck line on you (from before asks held them), unless an ask holds that question; Claude Code's own prompt open.
  const question = (who: Asker, id: string | null, name: string, space: string | null): Need[] => {
    const stuck = stuckKind(who) === 'user' && !who.stuckAnswered ? who.stuck : '' // j145: an answered line waits on its session
    const found: Need[] = []
    if (stuck && !asksOf(who).some(a => a.why === stuck))
      found.push({ id, term: who.id, name, space, question: stuck, age: who.age, job: currentJobOf(board, who.id) })
    // T2: an unchecked process's prompt may be open: kept, said so, never `now` (its row says unknown).
    const waits = who.waitingFor ? ` for ${who.waitingFor}` : ' for your answer in its window'
    if (who.state === 'waiting')
      found.push({ id, term: who.id, name, space, question: who.unverified ? `May be waiting${waits} (its process could not be checked).` : `Waiting${waits}.`,
        age: null, job: currentJobOf(board, who.id), now: !who.unverified, waiting: true })
    return found
  }
  const co = board.coordinator
  // j443: one ask per action, the session's first: a coordinator's ask for a command a session asks for is not shown.
  const command = (run: string): string => run.split(/\s+/).filter(Boolean).join(' ').toLowerCase()
  const sessionRuns = new Set(board.sessions.flatMap(s => asksOf(s)).filter(a => a.run).map(a => command(a.run)))
  if (co && co.running)
    out.push(...question({ id: co.id, state: co.state, stuck: co.stuck, stuckKind: co.stuckKind, stuckAnswered: co.stuckAnswered, age: null, asks: co.asks }, null, co.name, null),
      ...asked(co, null, co.name).filter(n => !n.run || !sessionRuns.has(command(n.run))))
  for (const s of sorted(board)) {
    const who: Asker = { id: s.id, state: s.state, stuck: s.status ? s.status.stuck : '', stuckKind: s.status?.stuckKind, stuckAnswered: s.status?.stuckAnswered,
      age: s.status ? since(s.status.ageMinutes, board) : null, asks: s.asks, waitingFor: s.waitingFor, unverified: s.unverified }
    out.push(...question(who, s.id, nameOf(s), s.space || null), ...asked(s, s.id, nameOf(s), s.space || null))
  }
  // Work nobody picked up past twice its age (j42 T3): yours to chase, under the running session that holds it (a
  // closed one's, as its asks, only on the text board).
  for (const w of board.stuck ?? []) {
    const s = board.sessions.find(x => x.id === w.session)
    if (!w.needsYou || !(s || (co && co.id === w.session))) continue
    const age = (Date.now() - ms(w.since)) / MIN
    out.push({ id: s ? s.id : null, term: w.session, name: w.name,
      space: s?.space || null, question: stuckQuestion(w), age: Number.isFinite(age) ? Math.max(0, age) : null, job: null,
      stuck: `${w.kind}:${w.session}:${w.jobs.join(',')}` })
  }
  // j161: a closed session with ready work (openMe: sessions.py says so) is yours to open; never the coordinator's.
  for (const g of board.notRunning ?? [])
    if (g.openMe && !g.coordinator && !g.transcriptGone)
      out.push({ id: null, term: null, name: g.name || `(no name) ${String(g.id).slice(0, 8)}`, space: g.space || null,
        question: openMeText(g, board.lineMax), age: null, job: null, closed: g.id,
        ...(g.terminalTab === true ? { closedTerminal: true } : {}) })
  // Sinter work raised from anywhere: yours to take up or drop, no session holds it (j1). A file's or an issue's title.
  for (const r of board.raised ?? []) {
    const age = (Date.now() - ms(r.at)) / MIN
    out.push({ id: null, term: null, name: 'Raised', space: null, question: `${r.where}: ${r.title}`, raised: r.where,
      age: Number.isFinite(age) ? Math.max(0, age) : null, job: null })
  }
  return [...out.filter(n => n.now), ...out.filter(n => !n.now)] // what waits on your reply now, first
}

// The text board's open-me line (sessions_workload.open_me_text), its top job when the JSON names one, cut at the
// board's line width (`lineMax` from the board JSON) as format_board's _cut does: lineMax - 3 characters and `...`.
// No lineMax (older data): uncut. reopenFailed (j161 Part 2): the mod's 2nd reopen today did not start; reopenWhy
// (j427): the extension's reason, from the first refusal: both as sessions_workload.reopen_failed_text.
const openMeText = (g: { id: string; name: string | null; ready?: number; top?: string; topTitle?: string;
                         notesUnread?: number; toTriage?: number; reopenFailed?: boolean; reopenWhy?: string }, lineMax?: number): string => {
  const name = g.name || `(no name) ${String(g.id).slice(0, 8)}`
  const line = g.reopenFailed || g.reopenWhy ? `opened ${name}, it did not start` + (g.reopenWhy ? `: ${g.reopenWhy}` : '')
    : [`open me: ${name}, ${g.ready || 0} ready`, ...queueInfo(g)].join(', ') + (g.top ? ` (top: ${g.top} ${g.topTitle || ''})` : '')
  return lineMax === undefined || line.length <= lineMax ? line : `${line.slice(0, lineMax - 3)}...`
}

// Stuck work (j42 T3): its age mark on a line, its Needs you question, the item for a session's grant, handover or wait.
const unpickedText = (w: BoardStuck): string => w.answered ? 'answered: run wait --done'
  : `${w.kind === 'wait' ? 'unanswered' : 'unpicked'} ${w.hours}h`
const stuckQuestion = (w: BoardStuck): string => w.kind === 'cleared' ? `Cleared ${w.what}, nothing started: ${unpickedText(w)}.`
  : w.kind === 'wait' ? `Waits on ${w.what}: ${unpickedText(w)}.` : `Handover j${w.jobs[0]} (${w.what}): ${unpickedText(w)}.`
const stuckOf = (board: Board, session: string, kind: BoardStuck['kind']): BoardStuck[] =>
  (board.stuck ?? []).filter(w => w.session === session && w.kind === kind)
const stuckMark = (items: BoardStuck[]): HTMLElement | null => {
  const oldest = items.reduce<BoardStuck | null>((top, w) => (!top || w.hours > top.hours ? w : top), null)
  return oldest ? h('span.warn', {}, `, ${unpickedText(oldest)}`) : null
}

// The job an ask was asked in (a decision can outlive it), else the holder's current one.
const askJobOf = (board: Board, a: BoardAsk, holder: string): JobRef | null => {
  if (a.job === null || a.job === undefined) return currentJobOf(board, holder)
  const job = (board.jobs || []).find(j => j.id === a.job)
  return { handle: `j${a.job}`, stage: job ? job.stage : 'done' }
}

const needKey = (n: Need): string => n.raised ? `raised#${n.raised}` : n.stuck ? `stuck#${n.stuck}` : n.closed ? `closed#${n.closed}`
  : `${n.session || n.id || 'coordinator'}${n.askId !== undefined ? `#a${n.askId}` : n.now || n.waiting ? '#now' : ''}`

// A command to run: in the side bar a button that types it, unrun, into its session's terminal (the extension checks
// it against its own latest data first); on the browser page the command alone, to copy.
const isCommand = (n: Need): n is CommandNeed => Boolean(n.ask)
// Keep the exact action off HTML attributes. A reissued ask must never inherit the old Run focus.
const runIdentity = new WeakMap<Element, string>()
const runLine = (n: CommandNeed): HTMLElement => {
  if (!vscode) return h('p.run', {}, h('code', {}, n.run))
  const button = h('button.run', { type: 'button', 'data-focus': 'run', title: 'Type it into its terminal, unrun: read it there, then press Enter',
    onclick: e => { e.stopPropagation(); vscode.postMessage({ type: 'run', session: n.session, ask: n.ask }) },
    onkeydown: e => e.stopPropagation() }, h('code', {}, n.run))
  runIdentity.set(button, JSON.stringify([n.session, n.ask.id, n.ask.at, n.ask.run]))
  return button
}
// An open-me closed session's Reopen (j161), in the side bar only, as the Not running fold's (goneRow).
const reopenLine = (n: Need): HTMLElement | null => {
  const id = n.closed
  return vscode && id
    ? h('button.ctl.reopen', { type: 'button', 'data-focus': `reopen:${id}`, title: reopenTitle(n.closedTerminal),
        onclick: e => { e.stopPropagation(); vscode.postMessage({ type: 'reopen', id }) },
        onkeydown: e => e.stopPropagation() }, 'reopen')
    : null
}

// What a card opens on a click (j389): the session its term shows, the coordinator included, as its bar does; the
// session's own name, as a bar passes it. Null when that session is not running.
const needOpens = (board: Board | null | undefined, n: Need): { id: string; name: string | null } | null => {
  const target = termTarget(board, n.term)
  if (!board || !target) return null
  const s = board.sessions.find(x => x.id === target.id)
  return { id: target.id, name: s ? s.name : target.name }
}

// T2 (the user, 2026-11-04: one session's name, term, age and job typed once, not on each item): needs grouped by
// holder in needsOf's order, so coordinator first and `now` first still hold; raised work under its own header.
const needGroups = (needs: Need[]): NeedGroup[] => {
  const groups = new Map<string, NeedGroup>()
  for (const n of needs) {
    const key = n.raised ? 'raised' : n.term || n.session || n.id || n.name
    let group = groups.get(key)
    if (!group) groups.set(key, group = { key, name: n.name, term: n.term, space: n.space, needs: [], now: false, age: null, job: '', jobsDiffer: false })
    group.needs.push(n)
    group.now = group.now || Boolean(n.now)
    if (n.age !== null && (group.age === null || n.age < group.age)) group.age = n.age
  }
  const jobOf = (n: Need): string => (n.job ? `${n.job.handle} at ${n.job.stage}` : '')
  for (const group of groups.values()) {
    group.jobsDiffer = group.needs.some(n => jobOf(n) !== jobOf(group.needs[0]))
    group.job = group.jobsDiffer ? '' : jobOf(group.needs[0])
  }
  return [...groups.values()]
}

// A header's count with its reasons, "3: 2 questions, 1 command": a prompt open now, an ask, a command to run, a
// stuck line on you, raised work.
const NEED_KINDS: [string, string, string][] = [['waiting', 'waiting', 'waiting'], ['question', 'question', 'questions'],
  ['command', 'command', 'commands'], ['stuck', 'stuck', 'stuck'], ['raised', 'raised', 'raised'], ['open', 'to open', 'to open']]
const needKind = (n: Need): string => n.raised ? 'raised' : n.closed ? 'open' : isCommand(n) ? 'command' : n.askId !== undefined ? 'question'
  : n.waiting ? 'waiting' : 'stuck'
const needCount = (needs: Need[]): string => NEED_KINDS.map(([kind, one, more]) => {
  const count = needs.filter(n => needKind(n) === kind).length
  return count ? `${count} ${count === 1 ? one : more}` : ''
}).filter(Boolean).join(', ')

// A viewer's choice for a group: open or shut, and the keys of its items waiting now when made. Default: open up to
// NEED_GROUP_OPEN_MOST items or when one waits now. A shut choice gives way to an item waiting now that came after it
// (T2 review: a shut group hid an urgent ask; `.board.still` stops the flash, so opening is the signal).
const NEED_GROUP_OPEN_MOST = 3
const nowKeys = (group: NeedGroup): string[] => group.needs.filter(n => n.now).map(needKey)
const needGroupOpen = (group: NeedGroup, chosen: Record<string, NeedChoice>): boolean => {
  const choice = chosen[group.key]
  const overtaken = choice && !choice.open && nowKeys(group).some(key => !choice.now.includes(key))
  return choice && !overtaken ? choice.open : group.now || group.needs.length <= NEED_GROUP_OPEN_MOST
}
const needGroupToggled = (chosen: Record<string, NeedChoice>, group: NeedGroup): Record<string, NeedChoice> =>
  ({ ...chosen, [group.key]: { open: !needGroupOpen(group, chosen), now: nowKeys(group) } })
// The choices still standing: of groups on show, not overtaken by an item waiting now. No board yet (startup, a
// missed read): all kept, so a reload never wipes them.
const needChoicesKept = (chosen: Record<string, NeedChoice>, groups: NeedGroup[], board: Board | null | undefined): Record<string, NeedChoice> =>
  !board ? chosen : Object.fromEntries(groups.filter(g => chosen[g.key] && needGroupOpen(g, chosen) === chosen[g.key].open).map(g => [g.key, chosen[g.key]]))

// When it was asked (stuck work: how long it is stuck), or that it waits on you now.
const needWhenText = (now: boolean | undefined, age: number | null, stuck: boolean): string | null =>
  now ? 'waiting on you now' : age === null ? null : stuck ? `stuck ${span(age)}` : `asked ${span(age)} ago`
const needWhen = (now: boolean | undefined, age: number | null, stuck = false): HTMLElement | null => {
  const text = needWhenText(now, age, stuck)
  return text === null ? null : h(now ? 'span.state.now' : 'span.state', {}, text)
}

// j171 D2, D3: a `later` ask (work goes on without it) is muted and says so; a `sameAs` one names the older ask it
// repeats. Neither mark: no class, no suffix.
const askMarks = (n: Need): { className: string | null; suffix: string } => ({
  className: n.later ? 'later' : null,
  suffix: `${n.later ? ' (when you can)' : ''}${n.sameAs ? ` (same as ${n.sameAs})` : ''}`,
})
// The title's count: a `sameAs` duplicate is shown, never counted (its older ask is).
const needsCount = (needs: Need[]): number => needs.filter(n => !n.sameAs).length
// j171 M1: the readout and the window title count as the Needs you title does.
const boardNeedsCount = (board: Board | null | undefined): number => (board ? needsCount(needsOf(board)) : 0)
// j171 D4: the line under the title from the board's askSummary; null when absent (older sessions.py) or none open.
const askSummaryText = (summary: Board['askSummary'] | null | undefined, now: number): string | null => {
  if (!summary || !(summary.open > 0)) return null
  // j171 M4: the text board's Questions line, word for word; the page's own age format.
  const head = `Questions: ${summary.open} open (${summary.newToday} new today)`
  const oldest = summary.oldest
  if (!oldest) return `${head}.`
  const age = (now - ms(oldest.at)) / MIN
  return `${head}; oldest ${oldest.name} a${oldest.id}${Number.isFinite(age) ? `, ${span(age)}` : ''}.`
}
// j385: the text board's nudge line under the Questions line, copied as sessions.py writes it (its thresholds live
// there); null when none or no asks open.
const askNudgeText = (summary: Board['askSummary'] | null | undefined): string | null =>
  summary && summary.open > 0 && summary.nudge ? summary.nudge : null

// One need as a row of its own: a group of one, as before T2.
const needRow = (board: Board | null, n: Need, arrived: Set<string>): HTMLElement => {
  const opens = needOpens(board, n)
  const marks = askMarks(n)
  return h(`li.row.needs${arrived.has(needKey(n)) ? '.arrived' : ''}${opens ? '.link' : ''}${marks.className ? `.${marks.className}` : ''}`, { tabindex: opens ? '0' : null,
    'data-focus': `need:${needKey(n)}`, 'data-focus-row': opens?.id, onclick: opens ? () => openSession(opens.id, opens.name) : null,
    onkeydown: opens ? e => { if (e.key === 'Enter') openSession(opens.id, opens.name) } : null },
    h('div.row-name', {}, h('span.name', {}, n.name)),
    h('div.row-top', { 'data-focus-row': `need:${needKey(n)}` }, termControl(board, n.term), n.space ? h('span.space-tag', {}, n.space) : null, needWhen(n.now, n.age, Boolean(n.stuck))),
    h('p.question', {}, n.job ? h('span.muted', {}, needLead(n)) : null, n.question + marks.suffix),
    isCommand(n) ? runLine(n) : null, reopenLine(n))
}

// A group's header (name, term, space, newest age, count and reasons, a shared job) and, open, its items with only
// what differs: the question, its job when the items' jobs differ, a `now` mark, the run button. A header click or
// its +/− toggles; an item's click opens its session, as a row's does.
const needGroupRow = (board: Board | null, group: NeedGroup, arrived: Set<string>, open: boolean): HTMLElement => {
  const opens = needOpens(board, group.needs[0])
  const toggle = (): void => toggleNeedGroup(group)
  const items = open ? h('ul.need-items', {}, group.needs.map(n => h(`li.need-item${arrived.has(needKey(n)) ? '.arrived' : ''}${opens ? '.link' : ''}${askMarks(n).className ? `.${askMarks(n).className}` : ''}`,
    { tabindex: opens ? '0' : null, 'data-focus': `need:${needKey(n)}`, 'data-focus-row': opens?.id,
      onclick: opens ? () => openSession(opens.id, opens.name) : null,
      onkeydown: opens ? e => { if (e.key === 'Enter') openSession(opens.id, opens.name) } : null },
    h('p.question', {}, n.now && !group.needs.every(x => x.now) ? h('span.state.now', {}, 'now: ') : null,
      group.jobsDiffer && n.job ? h('span.muted', {}, needLead(n)) : null, n.question + askMarks(n).suffix),
    isCommand(n) ? runLine(n) : null, reopenLine(n)))) : null
  // Open, the new item flashes, not the whole group.
  return h(`li.row.needs.need-group${!open && group.needs.some(n => arrived.has(needKey(n))) ? '.arrived' : ''}${open ? '' : '.folded'}`, {},
    h('div.need-head', { onclick: toggle },
      h('div.row-name', {}, h('span.name', {}, group.name)),
      h('div.row-top', { 'data-focus-row': `group:${group.key}` }, h('button.ctl.fold.need-toggle', { type: 'button', 'aria-expanded': String(open), 'data-focus': `group:${group.key}`,
        title: open ? 'Fold its items away' : 'Show its items', onclick: e => { e.stopPropagation(); toggle() } }, foldMark(open)),
        termControl(board, group.term), group.space ? h('span.space-tag', {}, group.space) : null,
        h('span.counts', {}, needCount(group.needs)), needWhen(group.now, group.age, group.needs.every(n => Boolean(n.stuck))),
        group.job ? h('span.muted', {}, group.job) : null)),
    items)
}

// j377 G10: one relayed answer as the text board writes it (sessions_relayed.relay_line, uncut): words on one line,
// the relay's local day and time.
const relayedText = (item: BoardRelayed): string => {
  const moment = new Date(ms(item.at))
  const when = Number.isFinite(moment.getTime())
    ? `${['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'][moment.getDay()]} ${pad(moment.getHours())}:${pad(moment.getMinutes())}`
    : item.at
  const words = item.words.split(/\s+/).filter(Boolean).join(' ')
  return `${item.session} a${item.ask}: "${words}" (${item.recorder ?? 'recorder unknown'}, ${when})`
}

// The relayed answers under Needs you, for the user to spot one never given; hidden when none. Text nodes only (h):
// words and names come from other sessions.
const renderRelayed = (board: Board | null): void => {
  const list = byId('needs-relayed') as HTMLElement | null // absent in a page from before j377
  if (!list) return
  const items = board?.relayedAnswers ?? []
  fill(list, items.length ? [h('li.relayed-head', {}, 'Relayed answers'), ...items.map(item => h('li', {}, relayedText(item)))] : [])
  list.hidden = items.length === 0
}

const renderNeeds = (board: Board | null, needs: Need[], arrived: Set<string>): void => {
  const box = byId('needs')
  box.classList.toggle('has-items', needs.length > 0)
  const count = needsCount(needs)
  const toggle = document.getElementById('needs-toggle')
  if (toggle) {
    toggle.hidden = !count
    const rows = byId('needs-rows')
    const expand = (open: boolean): void => {
      rows.hidden = !open
      toggle.setAttribute('aria-expanded', String(open))
      toggle.textContent = open ? 'Collapse' : 'Show all'
    }
    expand(!rows.hidden || !count || arrived.size > 0)
    toggle.onclick = () => expand(Boolean(rows.hidden))
  }
  fill(byId('needs-title'), 'Needs you', count ? h('span.count', {}, ` ${count}`) : null)
  const summary = byId('needs-summary') as HTMLElement | null // absent in a page from before j171
  if (summary) {
    const line = askSummaryText(board?.askSummary, Date.now())
    const nudge = line === null ? null : askNudgeText(board?.askSummary)
    fill(summary, line ?? '', nudge ? h('br') : null, nudge)
    summary.hidden = line === null
  }
  renderRelayed(board)
  const groups = needGroups(needs)
  const read = readNeedsOpen()
  const chosen = needChoicesKept(read, groups, board)
  // A previously urgent item may have cooled and become urgent again since the fold.
  for (const group of groups)
    if (chosen[group.key]?.open === false && nowKeys(group).some(key => arrived.has(key))) delete chosen[group.key]
  if (Object.keys(chosen).length !== Object.keys(read).length) writeNeedsOpen(chosen)
  const rows = groups.map(group =>
    group.needs.length === 1 ? needRow(board, group.needs[0], arrived) : needGroupRow(board, group, arrived, needGroupOpen(group, chosen)))
  fill(byId('needs-rows'), rows.length ? rows : h('li.nothing', {}, board ? 'Nothing needs you.' : ''))
}
