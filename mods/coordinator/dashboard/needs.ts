// Board page part: Needs you.
// Parts share one scope: the build joins them, in tsconfig.json `files` order, into app.js (one classic script).

// ---- Needs you ---------------------------------------------------------------------------------------------------

// Each thing a session asks of you (j441): a command to run, or a question or decision, kept until the session marks it
// done whatever turns come between (j444); `now`, a prompt waiting on your reply now, not only something owed. `term`
// is the session it shows and opens (the coordinator's too: needOpens); `id` a session's own, none for the
// coordinator; `session` and `ask` are what a run click carries.
// The words of a question this page's data does not hold: the row stays, the chat knows.
const WORDS_MISSING = 'Its words are not in this data: ask the chat.'
const agoMinutes = (at: string): number | null => {
  const age = (Date.now() - ms(at)) / MIN
  return Number.isFinite(age) ? Math.max(0, age) : null
}
const askQuestion = (a: BoardAsk): string => a.dialog ? `${a.why} (dialog open: answer at the PC)` : a.why
const promptQuestion = (waitingFor: string | null | undefined, unverified: boolean | undefined): string => {
  const waits = waitingFor ? ` for ${waitingFor}` : ' for your answer in its window'
  return unverified ? `May be waiting${waits} (its process could not be checked).` : `Waiting${waits}.`
}

// What waits on you: sessions.py's one list, in its order, each item drawn from the row it names. An item whose row,
// words or kind this page lacks is drawn all the same: a dropped one is a question nobody sees.
const needsOf = (board: Board): Need[] => board.needs ? board.needs.items.map(item => needOf(board, item)) : olderNeeds(board)

const needOf = (board: Board, item: BoardNeed): Need => {
  const id = item.session ?? null
  const session = board.sessions.find(s => s.id === id)
  const coordinator = board.coordinator && board.coordinator.id === id ? board.coordinator : null
  const closed = session || coordinator?.running ? undefined : (board.notRunning ?? []).find(g => g.id === id)
  const own = item.own
  const need: Need = { id: session ? session.id : null, term: id, space: session?.space || closed?.space || null,
    name: session ? nameOf(session) : own?.name || coordinator?.name || closed?.name || (id ? id.slice(0, 8) : 'Sinter'),
    question: item.text || own?.why || WORDS_MISSING, age: null, job: null, atPc: item.atPc,
    ...(item.now ? { now: true } : {}), ...(item.also?.length ? { also: item.also } : {}) }
  const isGone = Boolean(own?.gone || closed?.transcriptGone)
  const reopen = closed && !isGone ? { closed: closed.id, ...(closed.terminalTab === true ? { closedTerminal: true } : {}) } : {}
  switch (item.kind) {
    case 'ask': {
      const held = asksOf(session ?? coordinator ?? {}).find(a => a.id === item.ask)
      const ask: BoardAsk | null = held ?? (own && item.ask !== undefined ? { ...own, id: item.ask } : null)
      const away = !session && !coordinator?.running
      return { ...need, session: id ?? undefined, askId: item.ask, ...(away ? { away, ...reopen } : {}), ...(isGone ? { gone: true } : {}),
        ...(ask ? { question: askQuestion(ask), age: agoMinutes(ask.at), job: id ? askJobOf(board, ask, id) : null } : {}),
        ...(ask?.later ? { later: true } : {}), ...(ask?.run ? { run: ask.run, ask: { id: ask.id, at: ask.at, run: ask.run } } : {}) }
    }
    case 'stuck':
      if (own?.outside) // its words come marked as outside text; `session`: its own key, and nothing here opens it
        return { ...need, session: id ?? undefined, question: own.why, job: currentJobOf(board, id), age: agoMinutes(own.at) }
      return { ...need, question: session?.status?.stuck || coordinator?.stuck || need.question, job: currentJobOf(board, id),
        age: session?.status ? since(session.status.ageMinutes, board) : null }
    case 'prompt':
      return { ...need, question: promptQuestion(session?.waitingFor, item.unverified), job: currentJobOf(board, id), waiting: true }
    case 'open':
      return { ...need, term: null, question: closed ? openMeText(closed, board.lineMax) : need.question, ...reopen, closed: id ?? undefined }
    case 'offer': {
      const offer = (board.offers ?? []).find(o => o.uuid === item.offer)
      return { ...need, offer: item.offer, ...(offer
        ? { name: offer.name, question: `new session, start it: ${offer.why}`, age: agoMinutes(offer.at) } : {}) }
    }
    case 'reports':
      return { ...need, name: 'Reports', other: item.kind }
    default:
      return { ...need, other: item.kind }
  }
}

// The same rows from data written before the list: built from each row's own fields. Never counted.
const olderNeeds = (board: Board): Need[] => {
  const out: Need[] = []
  const asked = (holder: BoardSession | BoardCoordinator, id: string | null, name: string, space: string | null = null): Need[] => openAsksOf(holder).map(a => {
    const need: Need = { id, session: holder.id, term: holder.id, name, space, question: askQuestion(a), askId: a.id,
      age: agoMinutes(a.at), job: askJobOf(board, a, holder.id), now: Boolean(a.now),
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
    if (who.state === 'waiting')
      found.push({ id, term: who.id, name, space, question: promptQuestion(who.waitingFor, who.unverified),
        age: null, job: currentJobOf(board, who.id), now: !who.unverified, waiting: true })
    return found
  }
  const co = board.coordinator
  // j443: one ask per action, the session's first: a coordinator's ask for a command a session asks for is not shown.
  const command = (run: string): string => run.split(/\s+/).filter(Boolean).join(' ').toLowerCase()
  const sessionRuns = new Set(board.sessions.flatMap(s => asksOf(s)).filter(a => a.run).map(a => command(a.run)))
  if (co && co.running && !isOutsideClaude(co))
    out.push(...question({ id: co.id, state: co.state, stuck: co.stuck, stuckKind: co.stuckKind, stuckAnswered: co.stuckAnswered, age: null, asks: co.asks }, null, co.name, null),
      ...asked(co, null, co.name).filter(n => !n.run || !sessionRuns.has(command(n.run))))
  for (const s of sorted(board)) {
    const who: Asker = { id: s.id, state: s.state, stuck: s.status ? s.status.stuck : '', stuckKind: s.status?.stuckKind, stuckAnswered: s.status?.stuckAnswered,
      age: s.status ? since(s.status.ageMinutes, board) : null, asks: s.asks, waitingFor: s.waitingFor, unverified: s.unverified }
    out.push(...question(who, s.id, nameOf(s), s.space || null), ...asked(s, s.id, nameOf(s), s.space || null))
  }
  // Stuck work, overdue too, is the coordinator's to take back or drop, never listed here (j649).
  // j161: a closed session with ready work (openMe: sessions.py says so) is yours to open; never the coordinator's.
  for (const g of board.notRunning ?? [])
    if (g.openMe && !g.coordinator && !g.transcriptGone)
      out.push({ id: null, term: null, name: g.name || `(no name) ${String(g.id).slice(0, 8)}`, space: g.space || null,
        question: openMeText(g, board.lineMax), age: null, job: null, closed: g.id,
        ...(g.terminalTab === true ? { closedTerminal: true } : {}) })
  // A session offered, not started yet: VS Code's question starts it, never this page (a chat can write the page's files).
  for (const o of board.offers ?? [])
    out.push({ id: null, term: null, name: o.name, space: null, question: `new session, start it: ${o.why}`, offer: o.uuid,
      age: agoMinutes(o.at), job: null })
  // Sinter work raised from anywhere: yours to take up or drop, no session holds it (j1). A file's or an issue's title.
  for (const r of board.raised ?? [])
    out.push({ id: null, term: null, name: 'Raised', space: null, question: `${r.where}: ${r.title}`, raised: r.where,
      age: agoMinutes(r.at), job: null })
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

// Stuck work (j42 T3): its age mark on a line, the item for a session's grant, handover or wait.
const unpickedText = (w: BoardStuck): string => w.answered ? 'answered: run wait --done'
  : `${w.kind === 'wait' ? 'unanswered' : 'unpicked'} ${w.hours}h`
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

// A closed session's question keeps its own key: its Reopen's `closed` names the session, not the row.
const needKey = (n: Need): string => n.offer ? `offer#${n.offer}` : n.raised ? `raised#${n.raised}`
  : n.closed && n.askId === undefined ? `closed#${n.closed}`
  : n.other === 'reports' ? 'reports' : n.other ? `${n.other}#${n.term || ''}#${n.question}`
  : `${n.session || n.id || 'coordinator'}${n.askId !== undefined ? `#a${n.askId}` : n.now || n.waiting ? '#now' : ''}`

// A command to run: in the side bar a button that types it, unrun, into its session's terminal (the extension checks
// it against its own latest data first); on the browser page the command alone, to copy.
const isCommand = (n: Need): n is CommandNeed => Boolean(n.ask)
// Keep the exact action off HTML attributes. A reissued ask must never inherit the old Run focus.
const runIdentity = new WeakMap<Element, string>()
const runLine = (n: CommandNeed): HTMLElement => {
  if (!vscode || n.away) return h('p.run', {}, h('code', {}, n.run))
  const button = h('button.run', { type: 'button', 'data-focus': 'run', title: 'Type it into its terminal, unrun: read it there, then press Enter',
    onclick: e => { e.stopPropagation(); vscode.postMessage({ type: 'run', session: n.session, ask: n.ask }) },
    onkeydown: e => e.stopPropagation() }, h('code', {}, n.run))
  runIdentity.set(button, JSON.stringify([n.session, n.ask.id, n.ask.at, n.ask.run]))
  return button
}
// A closed session's Reopen, in the side bar only, as the Not running fold's (goneRow). Its focus key names the row: one
// session can have several.
const reopenLine = (n: Need): HTMLElement | null => {
  const id = n.closed
  return vscode && id
    ? h('button.ctl.reopen', { type: 'button', 'data-focus': `reopen:${needKey(n)}`, title: reopenTitle(n.closedTerminal),
        onclick: e => { e.stopPropagation(); vscode.postMessage({ type: 'reopen', id }) },
        onkeydown: e => e.stopPropagation() }, 'reopen')
    : null
}

// An offered session's button, in the side bar only: VS Code asks its question again.
const offerLine = (n: Need): HTMLElement | null => {
  const uuid = n.offer
  return vscode && uuid
    ? h('button.ctl.reopen', { type: 'button', 'data-focus': `offer:${uuid}`, title: 'VS Code asks you once more: Start or Not now',
        onclick: e => { e.stopPropagation(); vscode.postMessage({ type: 'offer', uuid }) },
        onkeydown: e => e.stopPropagation() }, 'start…')
    : null
}

// Who else asks the same, and that a closed session cannot come back for its answer.
const needNotes = (n: Need): (HTMLElement | null)[] => [
  n.also ? h('p.need-note', {}, `also asked by ${n.also.join(', ')}`) : null,
  n.gone ? h('p.need-note', {}, 'its chat cannot be reopened') : null,
]

// What a card opens on a click (j389): the session its term shows, the coordinator included, as its bar does; the
// session's own name, as a bar passes it. Null when that session is not running.
const needOpens = (board: Board | null | undefined, n: Need): { id: string; name: string | null } | null => {
  const target = termTarget(board, n.term)
  if (!board || !target) return null
  const s = board.sessions.find(x => x.id === target.id)
  return { id: target.id, name: s ? s.name : target.name }
}

// T2 (the user, 2026-11-04: one session's name, term, age and job typed once, not on each item): needs grouped by
// holder in needsOf's order, so coordinator first and `now` first still hold; raised work under its own header. A holder
// with something in both parts has a group in each; the PC part's key says so, so a group shut there never hides a
// question.
const needGroups = (needs: Need[]): NeedGroup[] => {
  const groups = new Map<string, NeedGroup>()
  for (const n of needs) {
    const key = `${n.raised ? 'raised' : n.term || n.session || n.id || n.closed || n.name}${n.atPc ? '#pc' : ''}`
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

// The two parts in the items' order, which puts what waits now first; an empty one is not there. None in older data.
const needParts = (groups: NeedGroup[]): NeedPart[] => {
  const parts = new Map<string, NeedPart>()
  for (const group of groups) {
    const { atPc } = group.needs[0]
    if (atPc === undefined) return []
    const title = atPc ? 'At the PC' : 'Questions'
    const part = parts.get(title) ?? { title, count: 0, groups: [] }
    part.count += group.needs.length
    part.groups.push(group)
    parts.set(title, part)
  }
  return [...parts.values()]
}

// A header's count with its reasons, "3: 2 questions, 1 command": a prompt open now, an ask, a command to run, a
// stuck line on you, raised work.
const NEED_KINDS: [string, string, string][] = [['waiting', 'waiting', 'waiting'], ['question', 'question', 'questions'],
  ['command', 'command', 'commands'], ['stuck', 'stuck', 'stuck'], ['raised', 'raised', 'raised'], ['open', 'to open', 'to open'],
  ['offer', 'to start', 'to start'], ['other', 'other', 'other']]
const needKind = (n: Need): string => n.offer ? 'offer' : n.raised ? 'raised' : n.other ? 'other' : isCommand(n) ? 'command'
  : n.askId !== undefined ? 'question' : n.closed ? 'open'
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

// When it was asked, or that it waits on you now.
const needWhenText = (now: boolean | undefined, age: number | null): string | null =>
  now ? 'waiting on you now' : age === null ? null : `asked ${span(age)} ago`
const needWhen = (now: boolean | undefined, age: number | null): HTMLElement | null => {
  const text = needWhenText(now, age)
  return text === null ? null : h(now ? 'span.state.now' : 'span.state', {}, text)
}

// j171 D2, D3: a `later` ask (work goes on without it) is muted and says so; a `sameAs` one names the older ask it
// repeats. Neither mark: no class, no suffix.
const askMarks = (n: Need): { className: string | null; suffix: string } => ({
  className: n.later ? 'later' : null,
  suffix: `${n.later ? ' (when you can)' : ''}${n.sameAs ? ` (same as ${n.sameAs})` : ''}`,
})
// The one number (title, readout, window title): sessions.py's, never a count of rows. 0 in older data: no number.
const boardNeedsCount = (board: Board | null | undefined): number => board?.needs?.count ?? 0
// The line under the title: the oldest question, no number; null when none is open or the data is from before it.
const askSummaryText = (summary: Board['askSummary'] | null | undefined, now: number): string | null => {
  const oldest = summary && summary.open > 0 ? summary.oldest : null
  if (!oldest) return null
  const age = (now - ms(oldest.at)) / MIN
  return `Oldest: ${oldest.name} a${oldest.id}${Number.isFinite(age) ? `, ${span(age)}` : ''}.`
}
// The text board's nudge line under its count, copied as sessions.py writes it (its thresholds live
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
    h('div.row-top', { 'data-focus-row': `need:${needKey(n)}` }, termControl(board, n.term), n.space ? h('span.space-tag', {}, n.space) : null, needWhen(n.now, n.age)),
    h('p.question', {}, n.job ? h('span.muted', {}, needLead(n)) : null, n.question + marks.suffix),
    ...needNotes(n), isCommand(n) ? runLine(n) : null, reopenLine(n), offerLine(n))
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
    ...needNotes(n), isCommand(n) ? runLine(n) : null, reopenLine(n), offerLine(n)))) : null
  // Open, the new item flashes, not the whole group.
  return h(`li.row.needs.need-group${!open && group.needs.some(n => arrived.has(needKey(n))) ? '.arrived' : ''}${open ? '' : '.folded'}`, {},
    h('div.need-head', { onclick: toggle },
      h('div.row-name', {}, h('span.name', {}, group.name)),
      h('div.row-top', { 'data-focus-row': `group:${group.key}` }, h('button.ctl.fold.need-toggle', { type: 'button', 'aria-expanded': String(open), 'data-focus': `group:${group.key}`,
        title: open ? 'Fold its items away' : 'Show its items', onclick: e => { e.stopPropagation(); toggle() } }, foldMark(open)),
        termControl(board, group.term), group.space ? h('span.space-tag', {}, group.space) : null,
        h('span.counts', {}, needCount(group.needs)), needWhen(group.now, group.age),
        group.job ? h('span.muted', {}, group.job) : null)),
    items)
}

// j377 G10: one relayed answer as the text board writes it (sessions_relayed.relay_line, uncut): words on one line,
// the relay's local day and time.
const relayedWhen = (at: string): string => {
  const moment = new Date(ms(at))
  return Number.isFinite(moment.getTime())
    ? `${['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'][moment.getDay()]} ${pad(moment.getHours())}:${pad(moment.getMinutes())}`
    : at
}
const onOneLine = (text: string): string => text.split(/\s+/).filter(Boolean).join(' ')
const relayedText = (item: BoardRelayed): string =>
  `${item.session} a${item.ask}: "${onOneLine(item.words)}" (${item.recorder ?? 'recorder unknown'}, ${relayedWhen(item.at)})`

// The same for what the coordinator decided for the user (sessions_relayed.decided_row).
const decidedText = (item: BoardDecided): string =>
  `${item.session} a${item.ask}: ${onOneLine(item.question)} -> ${onOneLine(item.option)} (${item.state}, ${relayedWhen(item.at)})`

// The text board's one line for every decision no digest has shown (sessions_digest.Unshown.line).
const decidedSinceText = (found: NonNullable<Board['decidedSince']>): string =>
  `Decided for you since ${relayedWhen(found.since)}: ${found.count}, taste ${found.taste}: digest`

// Under Needs you: what was decided for the user, then the relayed answers, for the user to spot one never given, each
// under its own head; hidden when none. Decided rows past the board's cap are counted: days of them would push the rest
// of the side bar down. Text nodes only (h): words and names come from other sessions.
const renderRelayed = (board: Board | null): void => {
  const list = byId('needs-relayed') as HTMLElement | null // absent in a page from before j377
  if (!list) return
  const block = (head: string, lines: string[]): HTMLElement[] =>
    lines.length ? [h('li.relayed-head', {}, head), ...lines.map(line => h('li', {}, line))] : []
  const decided = board?.decidedAnswers ?? []
  const more = Math.max(0, decided.length - (board?.decidedMost ?? decided.length))
  const rows = [
    ...(board?.decidedSince ? [h('li', {}, decidedSinceText(board.decidedSince))] : []),
    ...block('Decided for you', [...decided.slice(more).map(decidedText), ...(more ? [`+${more} more`] : [])]),
    ...block('Relayed answers', (board?.relayedAnswers ?? []).map(relayedText)),
  ]
  fill(list, rows)
  list.hidden = rows.length === 0
}

const renderNeeds = (board: Board | null, needs: Need[], arrived: Set<string>): void => {
  const box = byId('needs')
  box.classList.toggle('has-items', needs.length > 0)
  const count = boardNeedsCount(board)
  const toggle = document.getElementById('needs-toggle')
  if (toggle) {
    toggle.hidden = !needs.length
    const rows = byId('needs-rows')
    const expand = (open: boolean): void => {
      rows.hidden = !open
      toggle.setAttribute('aria-expanded', String(open))
      toggle.textContent = open ? 'Collapse' : 'Show all'
    }
    expand(!rows.hidden || !needs.length || arrived.size > 0)
    toggle.onclick = () => expand(Boolean(rows.hidden))
  }
  fill(byId('needs-title'), 'Needs you', count ? h('span.count', {}, ` ${count}`) : null)
  const summary = byId('needs-summary') as HTMLElement | null // absent in a page from before j171
  if (summary) {
    const line = askSummaryText(board?.askSummary, Date.now())
    const nudge = askNudgeText(board?.askSummary)
    fill(summary, line, line && nudge ? h('br') : null, nudge)
    summary.hidden = !line && !nudge
  }
  renderRelayed(board)
  const groups = needGroups(needs)
  const read = readNeedsOpen()
  const chosen = needChoicesKept(read, groups, board)
  // A previously urgent item may have cooled and become urgent again since the fold.
  for (const group of groups)
    if (chosen[group.key]?.open === false && nowKeys(group).some(key => arrived.has(key))) delete chosen[group.key]
  if (Object.keys(chosen).length !== Object.keys(read).length) writeNeedsOpen(chosen)
  const row = (group: NeedGroup): HTMLElement =>
    group.needs.length === 1 ? needRow(board, group.needs[0], arrived) : needGroupRow(board, group, arrived, needGroupOpen(group, chosen))
  const parts = needParts(groups)
  const rows = parts.length ? parts.map(part => h('li.needs-part', {},
    h('h3.group-title', {}, part.title, ' ', h('span.count', {}, String(part.count))), h('ul.rows', {}, part.groups.map(row)))) : groups.map(row)
  fill(byId('needs-rows'), rows.length ? rows : h('li.nothing', {}, board ? 'Nothing needs you.' : ''))
  renderReports(board)
}

// The reports fold below Needs you: whoever coordinates takes these up, never the user, so nothing in it is amber or
// flashes. Titles are text from anywhere: text nodes only (h).
const renderReports = (board: Board | null): void => {
  const box = document.getElementById('reports-box') // an older index.html has none
  if (!box) return
  const reports = board?.reports
  const count = reports ? reports.raised + reports.undelivered : 0
  box.hidden = !count
  fill(byId('reports-title'), count ? `Reports for the coordinator ${count}` : null)
  const undelivered = reports?.undelivered ?? 0
  fill(byId('reports-rows'), count ? (board?.raised ?? []).map(r => {
    const age = agoMinutes(r.at)
    return h('li', {}, `${r.where}: ${r.title}`, age === null ? null : h('span.dim', {}, ` raised ${span(age)} ago`))
  }) : null, undelivered
    ? h('li', {}, `${undelivered} undelivered message${undelivered === 1 ? '' : 's'} between chats in the last day`) : null)
}
