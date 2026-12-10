// Board page part: the header, the side bar's controls, the accounts' weeks.
// Parts share one scope: the build joins them, in tsconfig.json `files` order, into app.js (one classic script).

// ---- Header ------------------------------------------------------------------------------------------------------

// j23: the theme the board wears in the side bar. Another light theme gets the light plain theme, else Sinter's.
const THEMES = [['sinter', 'Sinter'], ['light', 'Light'], ['dark', 'Dark']]
const themeForVsCode = (name: string | undefined, light: boolean): string =>
  name === 'Sinter Light' ? 'light' : name === 'Sinter Dark' ? 'dark' : light ? 'light' : 'sinter'

// j33: a browser tab's theme. VS Code's choice, unless this browser picked another while that choice stood (`saved`:
// `<picked> <VS Code's theme then>`). No VS Code here: the pick stands. Neither: the device (j308 P5), light on a light
// one (`deviceLight`), else Sinter.
const browserTheme = (follow: string | undefined, saved: string | undefined, deviceLight = false): string => {
  const known = (name: string | undefined): boolean => THEMES.some(([key]) => key === name)
  const [picked, when = ''] = (saved ?? '').split(' ')
  if (known(picked) && when === (follow ?? '')) return picked
  return known(follow) ? follow as string : deviceLight ? 'light' : 'sinter'
}

// j308 P8: the Motion switch. The user's stored choice stands; none stored, the device's reduced-motion ask decides.
const stillChoice = (stored: boolean | undefined, deviceReduced: boolean): boolean => stored ?? deviceReduced

// The header's Roadmap link. `missing`: no page yet, the click says so. No board or older data: unknown, it just opens.
const roadmapLink = (board: Pick<Board, 'roadmapAt'> | null): { missing: boolean; title: string } => {
  if (board && board.roadmapAt === null) return { missing: true, title: ROADMAP_MISSING }
  if (!board || !board.roadmapAt) return { missing: false, title: 'Open the roadmap page' }
  return { missing: false, title: `Open the roadmap page, written ${new Date(board.roadmapAt).toLocaleString()}` }
}

const renderHeader = (board: Board | null, needs: Need[]): void => {
  byId('project').textContent = board ? board.projectName : 'Session board'

  const roadmap = byId('roadmap')
  const roadmapState = roadmapLink(board)
  roadmap.title = roadmapState.title
  if (!roadmapState.missing) roadmap.textContent = 'Roadmap' // a page has come since a click said to run it

  const coLine = byId('coordinator')
  const co = board ? coordinatorLine(board) : null
  coLine.hidden = !co
  fill(coLine, co ? h(`span${co.warn ? '.warn' : ''}`, {}, co.text) : null)

  const dayEl = byId('day')
  const day = board ? dayLine(board.day, Date.now()) : null
  const mark = board ? modeMark(board.day) : null
  dayEl.hidden = !day
  fill(dayEl, mark ? h(`span.mode${mark.letter === 'A' ? '.auto' : ''}`, { title: mark.title }, mark.letter) : null,
    day ? h(`span${day.warn ? '.warn' : ''}`, {}, day.text) : null)

  // A warning never sits behind a closed fold (j105 D8): the wake hold and a failed read, here, not under System.
  const troubleEl = document.getElementById('trouble') // an older index.html has none
  if (troubleEl) {
    const trouble = troubleLines(data ? data.mod : null, data ? data.error : null, Date.now())
    troubleEl.hidden = trouble.length === 0
    fill(troubleEl, trouble.flatMap((line, i) => [i ? h('br') : null, h('span.warn', {}, line)]))
  }

  // In the System fold (j105 D5): the testing role's line, not the owner's.
  const testsEl = byId('tests')
  const tests = board ? testsLine(board.tests, Date.now()) : null
  testsEl.hidden = !tests
  fill(testsEl, tests)
  testsEl.title = board && board.tests ? testsTitle(board.tests) : ''

  renderGauges(board)
  renderGraph(board, needs)
}

const trackPercent = (fraction: number): string => `${Math.round(Math.min(1, Math.max(0, fraction)) * 100)}%`
// `mark`: a fraction where a tick stands on the track (the week's even pace).
const meter = (fraction: number, warn: boolean, mark: number | null = null, mini = false): HTMLElement =>
  h(`i.meter${mini ? '.mini' : ''}${warn ? '.warn' : ''}`, {}, h('i', { style: { '--v': trackPercent(fraction) } }),
    mark === null ? null : h('b', { style: { '--m': trackPercent(mark) } }))

// Done solid, running hatched after it (dayTasks).
const splitMeter = (done: number | null, running: number | null, warn: boolean): HTMLElement =>
  h(`i.meter.split${warn ? '.warn' : ''}`, {}, h('i', { style: { '--v': trackPercent(done ?? 0) } }),
    h('i.run', { style: { '--v': trackPercent(running ?? 0) } }))

// ---- Controls (the side bar only: a browser page cannot reach the extension, so it shows values alone) -------------

let pending = 0 // requests waiting for the coordinator mod, as the extension counts them
let asked: RequestPayload = {} // what this side bar last asked for, by key, shown until none wait

const ask = (payload: RequestPayload): void => {
  Object.assign(asked, payload)
  vscode?.postMessage({ type: 'request', ...payload })
  renderGauges(data && data.board)
}

// A fold toggle's text (j105 D11): plus shut, the minus sign (U+2212) open; its state is aria-expanded.
const foldMark = (open: boolean): string => (open ? '−' : '+')
// An outlined button posting one request; disabled past an edge (`payload` null). Nothing on the browser page.
const control = (label: string, title: string, payload: RequestPayload | null, pressed?: boolean): HTMLElement | null =>
  vscode
    ? h('button.ctl', { type: 'button', title, disabled: payload === null, 'aria-pressed': pressed === undefined ? null : String(pressed),
        onclick: payload === null ? null : () => ask(payload) }, label)
    : null
const step = (key: 'atOnce' | 'total', value: number | null, delta: number, started?: number): RequestPayload | null => {
  const next = stepped(key, value, delta, started)
  return next === null ? null : { [key]: next }
}
const controls = (...buttons: (HTMLElement | null)[]): HTMLElement | null => (vscode ? h('span.ctls', {}, buttons) : null)
// The day's total in the side bar (j364, the user 2026-10-20): a number or unlimited, each chosen by a click; never unset.
const totalChoices = (total: number | null, started: number): { label: string; title: string; payload: RequestPayload | null }[] =>
  total
    ? [{ label: '−', title: 'Lower the total', payload: step('total', total, -1) },
      { label: '+', title: 'Raise the total', payload: step('total', total, 1) },
      { label: 'unlimited', title: 'No total: the day may start any number of tasks', payload: { total: null } }]
    : [{ label: 'set', title: 'Set a total: what started plus five', payload: step('total', null, 0, started) }]

const renderGauges = (board: Board | null | undefined): void => {
  const rows: HTMLElement[] = []
  const now = Date.now()
  const day = board && board.day
  if (day && day.open) {
    const { base, limit, pace, note } = placesOf(day, asked)
    const slots: HTMLElement[] = []
    const full = Math.min(day.working, limit)
    for (let i = 0; i < limit; i++) slots.push(h(`i.slot${i < full ? '.full' : ''}`))
    if (day.working > limit) {
      slots.push(h('i.slot.gap'))
      for (let i = limit; i < Math.min(day.working, limit + 8); i++) slots.push(h('i.slot.over'))
    }
    // j289: places held, not "working" (the readout's busy count). Who holds each: the graph's capped columns, and
    // this row's title (the user, 2026-10-30: never in its text).
    const holders = placeHolders(board)
    rows.push(h('dt', {}, 'Places'), h('dd', { title: holders || null }, h('span.slots', { 'aria-hidden': 'true' }, slots),
      `${day.working} of ${limit}${note ? ` (${note})` : ''}`,
      controls(control('−', 'Lower the limit', step('atOnce', base, -1)), control('+', 'Raise the limit', step('atOnce', base, 1)),
        control('pace', "Follow the week's pace: places scale with the pace the allowance left can keep until the resets",
          { pace: !pace }, pace))))
    const total = 'total' in asked ? asked.total ?? null : day.total
    const tasks = dayTasks({ ...day, total })
    rows.push(h('dt', {}, 'Tasks'), h('dd', {},
      total ? splitMeter(tasks.done, tasks.running, tasks.full) : null,
      tasks.text,
      controls(...totalChoices(total, day.started).map(c => control(c.label, c.title, c.payload)))))
  }
  const budget = board && board.budget
  const weekDays = weekDaysOf(board, asked)
  const usage = data && data.usage
  const accounts = (board && board.accounts) || []
  const { week: weekPace, counted, rows: accountRows } = weekView(accounts, usage && usage.sevenDay, now, weekDays)
  const advised = accounts.some(a => a.advice?.kind === 'switch') // j497 D6: the Week line carries the hint
  const five = fiveHourShown(accounts, usage && usage.fiveHour)
  const items = usageItems(five, budget, weekPace, counted, advised)
  if (items.length > 0)
    rows.push(h('dd.usage', {}, items.map(i => h(`span.use${i.warn ? '.warn' : ''}`, { title: i.title }, h('span.use-name', {}, i.label),
      meter(i.fraction, i.warn, i.mark, true), `${i.value}%`)),
    usage && (usage.fiveHour || usage.sevenDay) ? h('span.as-of', { title: usageAsOf(usage.readAt) }, Number.isFinite(ms(usage.readAt)) ? clockOf(ms(usage.readAt)) : '?') : null))
  const note = accountsNote(accounts)
  if (note) rows.push(h('dt', {}, 'Account'), h('dd.warn', {}, note))
  const system = document.getElementById('system') // an older index.html has none
  if (system && systemOpens(accountsNoteShown, note)) system.setAttribute('open', '')
  accountsNoteShown = note
  if (vscode && pending > 0) rows.push(h('dt', {}), h('dd.warn', {}, 'pending: waiting for the coordinator mod'))
  for (const r of recentResults(data && data.mod && data.mod.requests, now))
    rows.push(h('dt', {}), h(`dd${r.ok ? '.muted' : '.warn'}`, {}, r.said))
  const fableLine = gaugeFableText(accounts, board && board.fableGuard, now)
  if (fableLine) rows.push(h('dt', {}, 'Fable'), h(`dd${board && board.fableGuard && board.fableGuard.verdict === 'opus' ? '.warn' : ''}`, {}, fableLine))
  fill(byId('gauges'), rows)
  renderUsage(budget, five, weekPace, counted, advised)
  renderAccounts(accounts, accountRows, now, weekDays, (board && board.fableGuard) || null)
  renderTokens(board)
  keepFocus(document, () => document.getElementById('pi-spend'), () => renderPiSpend(board))
  renderWorkWeek(budget, weekDays)
  renderDayMode(board)
}

// The work week in force: what this side bar asked for while it waits, else the budget's; seven with no budget.
const weekDaysOf = (board: Board | null | undefined, asked: RequestPayload): number =>
  asked.weekDays ?? (board && board.budget ? board.budget.weekDays : 7)

// The work week (user 2026-10-14): one setting at the bottom, by the Motion switch, for the daily budget's share and
// the Week line's even pace. Shown when the board carries a budget; the browser page shows the value alone.
const WORK_WEEKS: [number, string, string][] = [[5, '5 d', 'Monday to Friday: a fifth of the week a day; even pace counts weekdays only'],
  [7, '7 d', 'Every day: a seventh of the week a day; even pace over all seven days'],
  [0, 'off', 'No daily budget; even pace over all seven days']]
// The day's mode, by the work week at the bottom (j104): a pair of switches in the side bar, the word on a page.
// Remote on (j631): " · remote" after the mode; with no day open the line is "Remote: on" alone.
const remoteMark = (board: Board | null | undefined): string => board && board.remote ? ' · remote' : ''
const dayModeText = (board: Board | null | undefined, mode: string | undefined): string => {
  const day = board && board.day
  if (!(day && day.open)) return board && board.remote ? 'Remote: on' : ''
  return `Day mode: ${mode === 'auto' ? 'autonomous' : 'manual'}${remoteMark(board)}`
}
const renderDayMode = (board: Board | null | undefined): void => {
  const el = byId('day-mode')
  if (!el) return
  const day = board && board.day
  const text = dayModeText(board, day ? asked.mode ?? day.mode : undefined)
  el.hidden = !text
  if (el.hidden) return fill(el)
  if (!day || !day.open) return fill(el, text)
  const mode = asked.mode ?? day.mode
  if (!vscode) return fill(el, text)
  fill(el, 'Day mode', controls(control('manual', 'The coordinator hands out work when you say', modeRequest(day, 'normal'), mode !== 'auto'),
    control('autonomous', "The coordinator hands out the day's work by itself, up to the total",
      modeRequest(day, 'auto'), mode === 'auto')), remoteMark(board))
}

// open all (side bar only): every session tab in this window shown in turn, so each loads after a reload. The
// extension says how far it got; pressed again while it runs, nothing happens.
const openAllText = (progress: Progress | null): string => !progress ? ''
  : progress.total === 0 ? 'no session tabs in this window'
    : progress.done < progress.total ? `opening ${progress.done + 1} of ${progress.total}` : `opened ${progress.total}`
let openAllProgress: Progress | null = null
const renderOpenAll = (): void => {
  const el = byId('open-all')
  if (!el || !vscode) return
  el.hidden = false
  const running = Boolean(openAllProgress && openAllProgress.done < openAllProgress.total)
  fill(el, 'Sessions', h('span.ctls', {}, h('button.ctl', { type: 'button', disabled: running,
    title: 'Show every session tab in this window in turn, so each loads (after a reload)',
    onclick: () => vscode.postMessage({ type: 'openAll' }) }, 'open all')),
  openAllProgress ? h('span.muted', {}, ` ${openAllText(openAllProgress)}`) : null)
}

// Usage in full, by the accounts (the user, 2026-10-30): the top keeps one line of numbers, usageItems.
const renderUsage = (budget: BoardBudget | null | undefined, five: Usage | null | undefined, weekPace: Pace | null,
  counted: number, advised: boolean): void => {
  const el = document.getElementById('usage') // an older index.html has none
  if (!el) return
  const out: HTMLElement[] = []
  const used = today(budget)
  if (used)
    out.push(h('dt', {}, 'Today'), h(`dd${used.over ? '.warn' : ''}`, {},
      used.fraction === null ? null : meter(used.fraction, used.over), used.text))
  if (weekPace)
    out.push(h('dt', {}, 'Week'), h(`dd${weekPace.over || advised ? '.warn' : ''}`, {},
      meter(weekPace.used / 100, weekPace.over, weekPace.gone === null ? null : weekPace.gone / 100),
      paceText(weekPace) + weekSuffix(weekPace, counted, advised)))
  if (five) {
    const warn = five.percentUsed >= FIVE_HOUR_WARN
    const reset = ms(five.resetsAt)
    out.push(h('dt', {}, '5 h'), h(`dd${warn ? '.warn' : ''}`, {}, meter(five.percentUsed / 100, warn),
      percent(five.percentUsed), Number.isFinite(reset) ? `, resets ${clockOf(reset)}` : ''))
  }
  el.hidden = out.length === 0
  const title = document.getElementById('usage-title')
  if (title) title.hidden = el.hidden
  fill(el, out)
}

const renderWorkWeek = (budget: BoardBudget | null | undefined, weekDays: number): void => {
  const el = byId('work-week')
  if (!el) return
  el.hidden = !budget
  fill(el, budget ? ['Work week', vscode
    ? controls(...WORK_WEEKS.map(([n, label, title]) => control(label, title, { weekDays: n }, weekDays === n)))
    : `: ${weekDays === 5 ? 'Mon–Fri' : weekDays === 7 ? '7 days' : 'off'}`] : null)
}

// The usage figures are the freshest any session read (each session's mod writes its reading; the coordinator's own
// is as old as its last turn).
const usageAsOf = (readAt: string | null): string => {
  const t = ms(readAt)
  return Number.isFinite(t) ? `as of ${clockOf(t)}` : 'read before the mod loaded'
}

const percent = (n: number): string => `${Math.round(n * 10) / 10}%`
const FIVE_HOUR_WARN = 90
// The top's usage line (the user, 2026-10-30): 5 h, today, week, each a small bar and its number; what the number
// means is its title, and Usage below. Today against its share of the week; past that the bar stays full.
const usageItems = (five: Usage | null | undefined, budget: BoardBudget | null | undefined, week: Pace | null, counted: number,
  advised: boolean): { label: string; value: number; fraction: number; warn: boolean; mark: number | null; title: string }[] => {
  const items = []
  if (five) {
    const reset = ms(five.resetsAt)
    items.push({ label: '5h', value: Math.round(five.percentUsed), fraction: five.percentUsed / 100, warn: five.percentUsed >= FIVE_HOUR_WARN,
      mark: null, title: `5 h: ${percent(five.percentUsed)}${Number.isFinite(reset) ? `, resets ${clockOf(reset)}` : ''}` })
  }
  const used = today(budget)
  if (budget && used) {
    const share = used.fraction === null ? budget.usedToday : (budget.usedToday / (budget.budget as number)) * 100
    items.push({ label: 'Today', value: Math.round(share), fraction: used.fraction ?? budget.usedToday / 100, warn: used.over, mark: null,
      title: `Today: ${used.text}` })
  }
  if (week)
    items.push({ label: 'Week', value: Math.round(week.used), fraction: week.used / 100, warn: week.over || advised,
      mark: week.gone === null ? null : week.gone / 100, title: `Week: ${paceText(week)}${weekSuffix(week, counted, advised)}` })
  return items
}
const DAY_MS = 24 * 60 * MIN
const WEEK_MS = 7 * DAY_MS

// Monday-Friday time between two instants, by local day.
const weekdayMs = (from: number, to: number): number => {
  let total = 0
  for (let t = from; t < to;) {
    const d = new Date(t)
    const end = Math.min(to, new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1).getTime())
    if (d.getDay() % 6 !== 0) total += end - t
    t = end
  }
  return total
}

// The week's use against the share of its seven-day window gone (spec S17): `by` how many points apart, `over` when
// the use runs ahead of the time, `days` the week it is paced on. A five-day work week (user 2026-10-14) counts
// Monday-Friday time only: any seven days hold exactly five weekdays, so even pace climbs a fifth a weekday and stands
// still at the weekend. Seven, or the budget off: the whole window. With no reset time: the use alone.
const pace = (sevenDay: Usage | null | undefined, now: number, weekDays = 7): Pace | null => {
  if (!sevenDay) return null
  const used = sevenDay.percentUsed
  const days = weekDays === 5 ? 5 : 7
  const reset = ms(sevenDay.resetsAt)
  if (!Number.isFinite(reset)) return { used, gone: null, by: null, over: false, days }
  const start = reset - WEEK_MS
  const spent = days === 5 ? weekdayMs(start, Math.min(now, reset)) : now - start
  const gone = Math.round(Math.min(100, Math.max(0, (spent / (days * DAY_MS)) * 100)))
  return { used, gone, by: Math.round(Math.abs(used - gone)), over: used > gone, days }
}

// Days of even pace (j497 D4): ahead or behind, to a tenth; under a twentieth of a day is even. Shared table: pace_cases.json `days`.
const daysText = (days: number): string => {
  const tenths = Math.round(Math.abs(days) * 10)
  return tenths === 0 ? 'on even pace' : `${(tenths / 10).toFixed(1)} days ${days > 0 ? 'ahead of' : 'behind'} even pace`
}

// The week line (user 2026-10-14): what is used, and how far ahead of or behind an even pace, in days of the week.
const paceText = (p: Pace): string =>
  `${percent(p.used)} used${p.gone === null ? '' : `; ${daysText((p.used - p.gone) * p.days / 100)}`}`

// The week line's tail (j497 D6): which week, the accounts counted, a switch advised; none with nothing to say.
const weekSuffix = (p: Pace, counted: number, advised: boolean): string => {
  const parts = [...(p.gone === null ? [] : [p.days === 5 ? 'Mon–Fri' : '7 days']),
    ...(counted > 0 ? [`${counted} accounts`] : []), ...(advised ? ['switch advised'] : [])]
  return parts.length > 0 ? ` (${parts.join(', ')})` : ''
}

// ---- Accounts (j276): each tracked account's week, and the week across them (spec D5, D8) -------------------------

const PLAN_LABELS: Record<NonNullable<AccountRequest['plan']>, string> = { pro: 'Pro', max: 'Max', ultra: 'Ultra',
  'teams-standard': 'Teams Standard', 'teams-premium': 'Teams Premium' }
const PLAN_KEYS = ['pro', 'max', 'ultra', 'teams-standard', 'teams-premium'] as const
// j74: an older sessions.py's board may carry the old keys (sessions_base.py OLD_PLANS).
const OLD_PLANS: Record<string, string> = { max5x: 'max', max20x: 'ultra' }
const planOf = (a: BoardAccount): string | null => (a.plan ? OLD_PLANS[a.plan] ?? a.plan : null)
// Ultra has weekly limits only (sessions_base.py FIVE_HOUR_PLANS): no five-hour figure for it.
const hasFiveHour = (a: BoardAccount): boolean => planOf(a) !== 'ultra'
// The top's five-hour reading, unless the account in use has no five-hour limit.
const fiveHourShown = (accounts: BoardAccount[], five: Usage | null | undefined): Usage | null => {
  const using = accounts.find(a => a.inUse && a.state === 'tracked')
  return five && !(using && !hasFiveHour(using)) ? five : null
}

// The top's one line about accounts (the user, 2026-10-22: the top shows usage; accounts and plans sit below, with
// the settings): an account the board does not track waits there.
// The System fold opens itself when that note appears (it says "below"), once: shut by the viewer it stays shut,
// and nothing closes it (j105).
const systemOpens = (before: string | null, now: string | null): boolean => before === null && now !== null
let accountsNoteShown: string | null = null
const accountsNote = (accounts: BoardAccount[]): string | null =>
  accounts.some(a => a.prompt) ? 'New account: track it under Accounts below' : null

// The Accounts list at the bottom: each tracked account's week and plan, then any account the board does not track
// yet, with its choices (D3, D8). Hidden with none.
const renderAccounts = (accounts: BoardAccount[], rows: BoardAccount[], now: number, weekDays: number,
  guard: FableGuard | null): void => {
  const el = byId('accounts')
  if (!el) return
  const tracked = accounts.filter(a => a.state === 'tracked')
  const out: HTMLElement[] = []
  const total = accountsTotalText(accounts, now, weekDays) // the user, 2026-10-22: the list opens with its total
  const pool = poolOf(accounts)
  const combined = combinedPace(accounts, now, weekDays)
  if (total && combined)
    out.push(h('dt', {}, 'Total'), h('dd', {}, meter(combined.used / 100, false, combined.gone === null ? null : combined.gone / 100), total))
  for (const account of rows) {
    const p = accountPace(account, now, weekDays)
    const advice = account.advice
    const warn = advice?.kind === 'switch' // the target: marked, warn, the reason last (j497 D6)
    const name = account.name || account.key
    out.push(h('dt', {}, warn ? `→ ${name}` : name), h(`dd${warn ? '.warn' : account.active ? '' : '.muted'}`, {},
      p ? meter(p.used / 100, warn, p.gone === null ? null : p.gone / 100) : null,
      accountRowText(account, now, weekDays, pool, guard) + (warn && advice ? `; ${advice.text}` : ''),
      advice?.kind === 'next' ? h('span.muted', {}, `; ${advice.text}`) : null,
      controls(...accountChoices(account, tracked).map(c => control(c.label, c.title, c.payload, c.pressed)))))
  }
  for (const account of accounts.filter(a => a.prompt)) {
    const reset = ms(currentWeek(account, now)?.resetsAt)
    out.push(h('dt', {}, 'Account'), h('dd.warn', {},
      `Untracked account${Number.isFinite(reset) ? ` (week resets ${dayClockOf(reset)})` : ''}`,
      controls(...accountChoices(account, tracked).map(c => control(c.label, c.title, c.payload, c.pressed)))))
  }
  el.hidden = out.length === 0
  const title = byId('accounts-title')
  if (title) title.hidden = el.hidden
  fill(el, out)
}
const WEEKDAY_NAMES = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const dayClockOf = (t: number): string => `${WEEKDAY_NAMES[new Date(t).getDay()]} ${clockOf(t)}`
