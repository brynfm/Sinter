// Board page part: Tasks (jobs) and Projects, pure and drawn.
// Parts share one scope: the build joins them, in tsconfig.json `files` order, into app.js (one classic script).

// ---- Jobs (pure) -------------------------------------------------------------------------------------------------

// A job moves intake -> done (sessions.py STAGES); the board groups open ones furthest first (spec stage 3).
const STAGES = ['intake', 'spec', 'plan', 'build', 'review', 'gates', 'done']
const STAGE_GROUPS = ['gates', 'review', 'build', 'plan', 'spec', 'intake']
const EARLIER_MAX = 50
const ORIGIN_WORDS: Record<string, string> = { request: 'your request', queued: 'queued', log: 'log', next: 'next list' }

const jobsOf = (board: Board | null | undefined): BoardJob[] => (board && Array.isArray(board.jobs) ? board.jobs : [])
const openJobs = (board: Board | null | undefined): BoardJob[] => jobsOf(board).filter(j => !j.closedAt)
// A stamp's milliseconds, unreadable ones last (sorting) and said as ? (tags).
const msOr = (iso: string | null, fallback: number): number => { const t = ms(iso); return Number.isFinite(t) ? t : fallback }
// Current first, then longest in its stage, then by handle.
const jobOrder = (a: BoardJob, b: BoardJob): number => Number(Boolean(b.current)) - Number(Boolean(a.current)) ||
  msOr(a.stageAt, Infinity) - msOr(b.stageAt, Infinity) || a.id - b.id
const newestClosed = (a: BoardJob, b: BoardJob): number => msOr(b.closedAt, -Infinity) - msOr(a.closedAt, -Infinity) || b.id - a.id
const isDoneToday = (j: BoardJob): boolean => Boolean(j.closedAt) && j.closedToday && j.closedHow === 'done'

const doneToday = (board: Board | null | undefined): BoardJob[] => jobsOf(board).filter(isDoneToday).sort(newestClosed)
// The rest closed: earlier days, and today's dropped and merged (tagged so); newest first.
const earlierJobs = (board: Board | null | undefined): BoardJob[] => jobsOf(board).filter(j => j.closedAt && !isDoneToday(j)).sort(newestClosed).slice(0, EARLIER_MAX)

// By stage. A stage this page does not know (a newer sessions.py) gets a group of its own after intake. Intake is
// drawn folded (R40: a project imported ~40 of them); done today too (the user 2026-11-12: it took the space).
const jobsByStage = (board: Board | null | undefined): { stage: string; jobs: BoardJob[]; folded: boolean }[] => {
  const open = openJobs(board)
  const stages = [...STAGE_GROUPS, ...new Set(open.map(j => j.stage).filter(s => !STAGE_GROUPS.includes(s)))]
  return [...stages.map(stage => ({ stage, jobs: open.filter(j => j.stage === stage).sort(jobOrder), folded: stage === 'intake' })),
    { stage: 'done', jobs: doneToday(board), folded: true }].filter(g => g.jobs.length)
}

// By session: the coordinator, then sessions in the Sessions order, then owners not running (by name). Set aside:
// not current and either set aside or past intake (a re-queued job keeps its stage, R38).
// These jobs' owners as [id, name]: the coordinator, then sessions in the Sessions order, then owners not running
// (by name).
const ownersOf = (board: Board, jobs: BoardJob[]): [string, string][] => {
  const order = [...(board.coordinator ? [board.coordinator.id] : []), ...sorted(board).map(s => s.id)]
  const rank = (id: string): number => { const at = order.indexOf(id); return at < 0 ? order.length : at }
  const owners = new Map<string, string>()
  for (const j of jobs) if (!owners.has(j.owner.id)) owners.set(j.owner.id, j.owner.name)
  return [...owners].sort(([a, an], [b, bn]) => rank(a) - rank(b) || String(an).localeCompare(String(bn)))
}

// By session: only the current task shows; the rest fold, set aside or past intake first, then intake (the user
// 2026-10-21: a long list under every session buried the board). Order (the user 2026-11-24): fewest open tasks
// first, ties in ownersOf order (stable sort), sessions with none open (done today only) last; done not counted.
const jobsBySession = (board: Board) => {
  const open = openJobs(board)
  const done = doneToday(board)
  const openCount = (id: string): number => open.filter(j => j.owner.id === id).length
  const rank = (id: string): number => openCount(id) || Infinity
  return ownersOf(board, [...open, ...done])
    .sort(([a], [b]) => (rank(a) === rank(b) ? 0 : rank(a) < rank(b) ? -1 : 1))
    .map(([id, name]) => {
      const mine = open.filter(j => j.owner.id === id)
      const session = board.sessions.find(s => s.id === id)
      const aside = mine.filter(j => !j.current && (j.setAside || j.stage !== 'intake')).sort(jobOrder)
      const intake = mine.filter(j => !j.current && !j.setAside && j.stage === 'intake').sort(jobOrder)
      return { id, name, cleared: session ? session.cleared : null,
        current: mine.filter(j => j.current), aside, intake, folded: [...aside, ...intake],
        done: done.filter(j => j.owner.id === id) }
    })
}

const stageDots = (stage: string): { name: string; filled: boolean; now: boolean }[] => {
  const at = STAGES.indexOf(stage)
  return STAGES.map((name, i) => ({ name, filled: at >= 0 && i <= at, now: i === at }))
}

const jobProgress = (j: BoardJob): string => (j.plan ? `${j.stage} ${j.plan.done || 0}/${j.plan.total ?? '?'}` : j.stage)

// A job's facts as one tag (sessions_jobs.fact_tags words them the same): only what its session's calls showed;
// {} says so on an open job past intake (a closed one may predate facts; intake has none to show); older data with no
// field: no tag.
const jobFacts = (j: BoardJob): Tag | null => {
  const f = j.facts
  if (!f) return null
  const words: string[] = []
  if (f.committed) words.push(f.committed.count === 1 ? `committed ${f.committed.last}` : `committed ${f.committed.count}, last ${f.committed.last}`)
  if (f.pushed) words.push(`pushed ${f.pushed.ref}`)
  if (f.tested) words.push(`tests ${f.tested.result}`)
  return words.length ? { text: words.join(' · ') } : j.closedAt || j.stage === 'intake' ? null : { text: 'no facts yet' }
}

// After the dots: time in stage (closed: how and when), its facts, origin, its project (`p1 design`, `p1 (dropped)`: projects
// spec P5), held and on what, the owner's grant (current job only), set aside, a wait. `warn`: drawn amber, it needs
// you.
const jobTags = (j: BoardJob, board: Board, now = Date.now()): Tag[] => {
  const ago = (iso: string | null): string => { const t = ms(iso); return Number.isFinite(t) ? span((now - t) / MIN) : '?' }
  const facts = jobFacts(j)
  const tags: Tag[] = [{ text: j.closedAt ? `${j.closedHow} ${ago(j.closedAt)} ago` : `${ago(j.stageAt)} in ${j.stage}` },
    ...(facts ? [facts] : []), { text: ORIGIN_WORDS[j.origin] || `from ${j.from || 'another session'}` }]
  if (j.project)
    tags.push({ text: `${j.project.handle}${j.project.closedHow ? ` (${j.project.closedHow})` : ''}${j.project.phase ? ` ${j.project.phase}` : ''}` })
  if (j.closedAt) return tags
  const waitsOn = (j.after || []).filter(a => a.open).map(a => a.handle)
  if (j.held && waitsOn.length) tags.push({ text: `held: after ${waitsOn.join(', ')}` })
  const s = j.current ? board.sessions.find(x => x.id === j.owner.id) : null
  if (s && holdsClearance(s)) tags.push({ text: `cleared ${s.cleared.left} of ${s.cleared.count}` })
  if (!j.current && j.setAside) tags.push({ text: 'set aside' })
  const stuck = (board.stuck ?? []).find(w => w.session === j.owner.id && w.jobs.includes(j.id))
  if (stuck) tags.push({ text: unpickedText(stuck), warn: stuck.needsYou })
  if (j.waiting) tags.push({ text: `waiting on ${j.waiting}`, warn: j.waiting === 'you' })
  return tags
}

const currentJobOf = (board: Board, id: string | null): JobRef | null => {
  const j = id ? openJobs(board).find(x => x.current && x.owner.id === id) : null
  return j ? { handle: j.handle, stage: j.stage } : null
}
// The words before a Needs you question that name the session's current job (J35); a question that already says
// it waits ("Waiting for permission.") gets the job alone (review P7).
const needLead = (n: Need): string => (!n.job ? '' : /^(may be )?waiting\b/i.test(n.question || '') ? `${n.job.handle} at ${n.job.stage}: `
  : `${n.job.handle} at ${n.job.stage}, waiting on you: `)

// ---- Projects (pure) --------------------------------------------------------------------------------------------

const projectsOf = (board: Board | null | undefined): BoardProject[] => (board && Array.isArray(board.projects) ? board.projects : [])
// After a project's name: done of counted with the percent, its phases' counts (unphased: other), its state, the
// due date with why and the days left. sessions.py decided each (projects spec); a missing one is left out.
const projectFacts = (p: BoardProject): string[] => {
  const facts: string[] = []
  if (Number.isInteger(p.percent)) facts.push(`${p.done}/${p.counted} ${p.percent}%`)
  const phases = p.phases || []
  if (phases.some(x => x.phase !== null)) facts.push(phases.map(x => `${x.phase ?? 'other'} ${x.done}/${x.counted}`).join(' · '))
  facts.push(p.state)
  if (p.due) {
    const left = p.daysLeft
    const days = left === null || !Number.isInteger(left) ? '' : left === 0 ? ' · due today' : left > 0 ? ` · ${left} d` : ` · ${-left} d late`
    facts.push(`due ${p.due}${p.dueWhy ? ` (${p.dueWhy})` : ''}${days}`)
  }
  return facts
}
// A project's row (j105 D10): its counts beside the name, the other facts under it; "no date" says nothing.
// Nothing counted: no counts fact, every fact stays under the name.
const projectRowFacts = (p: BoardProject): { counts: string; meta: string[] } => {
  const facts = projectFacts(p).filter(f => f !== 'no date')
  const counted = Number.isInteger(p.percent)
  return { counts: counted ? facts[0] : '', meta: counted ? facts.slice(1) : facts }
}
// First in a project's detail: who leads it.
const projectLeadLine = (p: BoardProject): string => (p.lead ? `Lead: ${p.lead.name}` : 'No lead')
// A project's documents folder (analysis and design spec), after the lead in its detail; null when unset or in a
// board from before schema 6.
const projectDocsLine = (p: BoardProject | null | undefined): string | null => (p && p.docs ? `Docs: ${p.docs}` : null)
// Amber is the page's attention colour (R39): at risk and late. No red.
const projectStateClass = (state: string): string => (state === 'at risk' || state === 'late' ? 'warn' : '')
// A project's tasks on the board, by session in the Tasks order; each session's by handle.
const projectTasks = (board: Board, p: BoardProject): { id: string; name: string; jobs: BoardJob[] }[] => {
  const mine = jobsOf(board).filter(j => j.project && j.project.handle === p.handle)
  return ownersOf(board, mine).map(([id, name]) => ({ id, name, jobs: mine.filter(j => j.owner.id === id).sort((a, b) => a.id - b.id) }))
}

// By session is the default (the user 2026-11-24); a viewer's kept 'stage' wins.
const jobsViewOf = (chosen: unknown): 'session' | 'stage' => (chosen === 'stage' ? 'stage' : 'session')

// A session's own next tasks (R41), a closed one's from its `notRunning` entry (board truth §8); every one (user:
// hidden ones read as lost). Each with its job's handle (stage 4: `nextJobs`, aligned with `next`). Notes never
// reach the page: sessions.py leaves them off the list (a task starting with None stays: review F2).
const nextOf = (s: NextHolder): Item[] => {
  const lines = (s.status ? s.status.next : s.next) || []
  const ids = (s.status ? s.status.nextJobs : s.nextJobs) || []
  return lines.map((text, i) => ({ text, handle: Number.isInteger(ids[i]) ? `j${ids[i]}` : '' }))
}
// The filter box (j92): the sessions, closed sessions and jobs whose own words hold the text, any case; the board
// itself for an empty filter. A session: its name, space, lines, next tasks, open and queued jobs. A job: its
// title, handle or owner's name. Needs you and the header read the whole board.
const filterBoard = (board: Board | null | undefined, query: string): Board | null | undefined => {
  const q = String(query || '').trim().toLowerCase()
  if (!q || !board) return board
  const has = (...words: unknown[]): boolean => words.some(w => typeof w === 'string' && w.toLowerCase().includes(q))
  const keepSession = (s: BoardSession): boolean => has(nameOf(s), s.space, s.status && s.status.doing, s.status && s.status.stuck,
    ...nextOf(s).map(n => n.text), ...(s.open || []).map(r => r.job), ...(s.queued || []).map(x => x.job))
  return { ...board,
    sessions: board.sessions.filter(keepSession),
    notRunning: (board.notRunning || []).filter(g => has(g.name, g.space, g.doing, ...nextOf(g).map(n => n.text))),
    jobs: jobsOf(board).filter(j => has(j.title, j.handle, j.owner && j.owner.name)) }
}

// What a session says it is doing, with its current job's handle (R48), or null.
// A doing line that opens with its own handle ("j435 ...", "j4: ...") drops it: the handle span says it (j435).
const doingOf = (status: { doing: string | null; currentJob?: number | null } | null | undefined): Item | null => {
  if (!status || !status.doing) return null
  if (!Number.isInteger(status.currentJob)) return { text: status.doing, handle: '' }
  const handle = `j${status.currentJob}`
  const rest = status.doing.replace(new RegExp(`^${handle}(?!\\d)\\s*[:\\-]?\\s*`, 'i'), '')
  return { text: rest || status.doing, handle }
}
// A task with its handle first (a next task, a doing line); none for null.
const withHandle = (item: Item | null): Child[] => (item ? [item.handle ? h('span.handle', {}, item.handle) : null,
  item.handle ? ' ' : null, item.text] : [])
const taskItem = (item: Item): HTMLElement => h('li', {}, ...withHandle(item))

// ---- Jobs (drawn) ------------------------------------------------------------------------------------------------

const expanded = new Set<number>() // job ids opened by a click, for this page's life
const unfolded = new Set<string>() // folded parts the viewer opened: 'earlier', 'stage:intake', 'intake:<owner id>',
// 'done:<owner id>'
// Only the section that owned focus may restore it. One session can appear in several
// task rows, and the same control can appear under different spaces. Never guess by position.
const focusRow = (node: Element): string | null | undefined => node.closest('[data-focus-row]')?.getAttribute('data-focus-row')
const focusMatch = (active: Element | null) => {
  const key = active?.getAttribute('data-focus')
  if (!active || !key) return null
  const row = focusRow(active)
  const run = runIdentity.get(active)
  return (node: Element): boolean => node.getAttribute('data-focus') === key && focusRow(node) === row && runIdentity.get(node) === run
}
const keepFocus = (doc: Document, box: () => HTMLElement | null, draw: () => void): void => {
  const active = doc.activeElement
  if (!active || !box()?.contains(active)) return draw()
  const match = focusMatch(active)
  if (!match) return draw()
  draw()
  const into = box()
  if (!into || (doc.activeElement && doc.activeElement !== active && doc.activeElement !== doc.body)) return
  const matches = [...into.querySelectorAll<HTMLElement>('[data-focus]')].filter(match)
  if (matches.length === 1) matches[0].focus({ preventScroll: true })
}

// A preceding section can move the control before its own section redraws. Check
// both ends of the whole update, leaving a reader who scrolled away in place.
const keepVisibleFocus = (doc: Document, draw: () => void): void => {
  const active = doc.activeElement
  const match = focusMatch(active)
  if (!active || !match) return draw()
  const before = active.getBoundingClientRect()
  const height = doc.documentElement.clientHeight
  draw()
  const next = doc.activeElement
  if (before.bottom <= 0 || before.top >= height || !next || !match(next)) return
  const after = next.getBoundingClientRect()
  if (after.top < Math.min(0, before.top) || after.bottom > Math.max(height, before.bottom))
    next.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' })
}
const redrawJobs = (): void => keepFocus(document, () => byId('jobs-body'), () => renderJobs(data && data.board))
const toggleIn = <T,>(set: Set<T>, key: T): void => {
  if (set.has(key)) set.delete(key)
  else set.add(key)
  redrawJobs()
}
// A click on a name or a detail stays there: it must not fold the row.
const keep = (e: Event): void => e.stopPropagation()

const dotsOf = (stage: string): HTMLElement => h('span.dots', { role: 'img', 'aria-label': `stage ${stage}` },
  stageDots(stage).map(d => h(`i.dot${d.filled ? '.filled' : ''}${d.now ? '.now' : ''}`, { title: d.name })))

const ownerOf = (j: BoardJob, board: Board): HTMLElement => {
  const s = board.sessions.find(x => x.id === j.owner.id)
  // sessionLink does not stop its click: the span keeps it from folding the row (review P10 checked).
  return withTerm(h('span.owner', { onclick: keep },
    s ? sessionLink(s.id, j.owner.name, s.name) : h('span.name', {}, j.owner.name)), termControl(board, j.owner.id))
}

const jobDetail = (j: BoardJob): HTMLElement => h('div.job-detail', { onclick: keep },
  j.text ? h('p.job-text', {}, j.text) : null,
  j.plan ? h('p.dim', {}, `plan ${j.plan.file}${j.plan.task ? `, task ${j.plan.task}` : ''}`) : null,
  h('ol.history', {}, (j.history || []).map(x => h('li', {},
    h('span.muted', {}, `${Number.isFinite(ms(x.at)) ? dateClockOf(ms(x.at)) : '?'} `),
    x.stage, h('span.muted', {}, ` by ${x.by}`), x.note ? ` ${x.note}` : ''))))

// One job. The row toggles its text and history; the title is the keyboard's way to it.
const jobRow = (j: BoardJob, board: Board, showOwner = true): HTMLElement => {
  const open = expanded.has(j.id)
  const tone = j.closedAt ? '.closed' : j.waiting === 'you' ? '.needs' : j.current ? '.current'
    : j.setAside ? '.aside' : j.stage === 'intake' ? '.intake' : ''
  return h(`li.row.job${tone}`, { onclick: () => toggleIn(expanded, j.id) },
    h('div.row-top', { 'data-focus-row': `job:${j.id}` }, h('span.handle', {}, j.handle), showOwner ? ownerOf(j, board) : null,
      h('span.state', {}, jobProgress(j))),
    h('button.job-title', { type: 'button', 'data-focus': `job:${j.id}`, 'aria-expanded': String(open), title: open ? 'Hide its text and history' : 'Show its text and history',
      onclick: e => { keep(e); toggleIn(expanded, j.id) } }, j.title || '(no title)'),
    h('div.meta', {}, dotsOf(j.stage), jobTags(j, board).map(t => h(t.warn ? 'span.warn' : 'span', {}, t.text))),
    open ? jobDetail(j) : null)
}

// A stage as a task group's title: sentence case; the done group holds today's only.
const stageTitle = (stage: string): string => (stage === 'done' ? 'Done today' : stage.charAt(0).toUpperCase() + stage.slice(1))

const foldedJobs = (key: string, title: string, jobs: BoardJob[], board: Board, showOwner = true): HTMLElement => {
  const open = unfolded.has(key) || filterText.trim() !== '' // a filter's matches are never behind a fold
  return h('div.group.job-fold', {},
    h('h3.group-title', {}, h('button.ctl.fold', { type: 'button', 'aria-expanded': String(open),
      'data-focus': `fold:${key}`, onclick: () => toggleIn(unfolded, key) }, foldMark(open)), ' ', title, ' ', h('span.count', {}, String(jobs.length))),
    open ? h('ul.job-rows', {}, jobs.map(j => jobRow(j, board, showOwner))) : null)
}

const stageGroups = (board: Board): HTMLElement[] => jobsByStage(board).map(g => g.folded ? foldedJobs(`stage:${g.stage}`, stageTitle(g.stage), g.jobs, board)
  : h('div.group.job-group', {},
    h('h3.group-title', {}, stageTitle(g.stage), ' ', h('span.count', {}, String(g.jobs.length))),
    h('ul.job-rows', {}, g.jobs.map(j => jobRow(j, board)))))

const sessionGroups = (board: Board): HTMLElement[] => jobsBySession(board).map(g => {
  const s = board.sessions.find(x => x.id === g.id)
  return h('div.group.job-group', {},
    h('h3.group-title', { 'data-focus-row': `owner:${g.id}` }, withTerm(s ? sessionLink(s.id, g.name, s.name) : h('span.name', {}, g.name), termControl(board, g.id)),
      ' ', h('span.count', {}, String(g.current.length + g.aside.length + g.intake.length)),
      g.cleared && g.cleared.left > 0 ? h('span', {}, ` cleared ${g.cleared.left} of ${g.cleared.count}`) : null),
    g.current.length ? h('ul.job-rows', {}, g.current.map(j => jobRow(j, board, false))) : null,
    g.folded.length ? foldedJobs(`queued:${g.id}`, 'Queued', g.folded, board, false) : null,
    g.done.length ? foldedJobs(`done:${g.id}`, 'Done today', g.done, board, false) : null)
})

const renderJobs = (whole: Board | null | undefined): void => {
  const body = byId('jobs-body')
  if (!body) return // an older index.html, for the one poll while the mod copies the page's files (install)
  const board = filterBoard(whole, filterText)
  const open = openJobs(board)
  fill(byId('jobs-title'), 'Tasks', open.length ? h('span.count', {}, ` ${open.length}`) : null)
  if (!board) return fill(body)
  const view = jobsViewOf(jobsView.read())
  const switcher = h('div.view-switch', {}, 'Group by ', ['session', 'stage'].map(choice => h('button.ctl', {
    type: 'button', 'aria-pressed': String(view === choice),
    title: choice === 'stage' ? 'Group tasks by stage' : 'Group tasks by session',
    'data-focus': `view:${choice}`, onclick: () => { jobsView.write(choice); redrawJobs() } }, choice)))
  const groups = view === 'session' ? sessionGroups(board) : stageGroups(board)
  const earlier = earlierJobs(board)
  fill(body, switcher, groups.length ? h('div.job-groups', {}, groups) : h('p.nothing', {}, 'No open tasks.'),
    earlier.length ? foldedJobs('earlier', 'Earlier', earlier, board) : null)
}

// ---- Projects (drawn) ------------------------------------------------------------------------------------------

// Projects a viewer opened, kept like the session rows (projectsOpenKept); ids gone from the board drop at the next
// toggle.
const readProjectsOpen = (): Set<number> => {
  try {
    return new Set(JSON.parse(projectsOpenKept.read() || '[]'))
  } catch {
    return new Set()
  }
}
const toggleProject = (id: number): void => {
  const board = data && data.board
  const open = new Set([...readProjectsOpen()].filter(x => projectsOf(board).some(p => p.id === x)))
  if (open.has(id)) open.delete(id)
  else open.add(id)
  projectsOpenKept.write(JSON.stringify([...open]))
  keepFocus(document, () => byId('projects-rows'), () => renderProjects(board))
}

const projectTaskRow = (j: BoardJob, board: Board): HTMLElement => h(`li.row.job${j.closedAt ? '.closed' : ''}`, {},
  h('div.row-top', {}, h('span.handle', {}, j.handle), h('span.name', {}, j.title || '(no title)'), h('span.state', {}, jobProgress(j))),
  h('div.meta', {}, jobTags(j, board).map(t => h(t.warn ? 'span.warn' : 'span', {}, t.text))))

// An open project: its tasks by session, held ones tagged, then its history.
const projectDetail = (p: BoardProject, board: Board): HTMLElement => h('div.job-detail', { onclick: keep },
  h('div.muted', {}, projectLeadLine(p)),
  projectDocsLine(p) ? h('div.muted', {}, projectDocsLine(p)) : null,
  projectTasks(board, p).map(g => h('div.group', {}, h('h3.group-title', {}, g.name, ' ', h('span.count', {}, String(g.jobs.length))),
    h('ul.job-rows', {}, g.jobs.map(j => projectTaskRow(j, board))))),
  (p.history || []).length ? h('ol.history', {}, p.history.map(x => h('li', {},
    h('span.muted', {}, `${Number.isFinite(ms(x.at)) ? dateClockOf(ms(x.at)) : '?'} `), x.change, h('span.muted', {}, ` by ${x.by}`)))) : null)

const projectRow = (p: BoardProject, board: Board): HTMLElement => {
  const open = readProjectsOpen().has(p.id)
  const tone = projectStateClass(p.state)
  const { counts, meta } = projectRowFacts(p)
  return h(`li.row.project${p.closedAt ? '.closed' : ''}`, { onclick: () => toggleProject(p.id) },
    h('div.row-top', {}, h('span.handle', {}, p.handle),
      h('button.job-title', { type: 'button', 'data-focus': `project:${p.id}`, 'aria-expanded': String(open),
        title: open ? 'Hide its tasks and history' : 'Show its tasks and history',
        onclick: e => { keep(e); toggleProject(p.id) } }, p.name),
      counts ? h('span.state', {}, counts) : null),
    meta.length ? h('div.meta', {}, meta.map(f => h(f === p.state && tone ? `span.${tone}` : 'span', {}, f))) : null,
    open ? projectDetail(p, board) : null)
}

// Under Tasks, in its section (j105 D10); shown only when the board has a project (projects spec: no project,
// nothing new).
const renderProjects = (board: Board | null | undefined): void => {
  const box = byId('projects')
  if (!box) return // an older index.html, for the one poll while the mod copies the page's files
  const list = projectsOf(board)
  box.hidden = list.length === 0
  fill(byId('projects-title'), 'Projects', list.length ? h('span.count', {}, ` ${list.length}`) : null)
  fill(byId('projects-rows'), board ? list.map(p => projectRow(p, board)) : [])
}
