// Board page part: the Tokens section.
// Parts share one scope: the build joins them, in tsconfig.json `files` order, into app.js (one classic script).

// ---- Tokens (j743): the token view's summary (sessions.py tokens), under the accounts ---------------------------
// The user, 2026-10-29: never biased, never overstating a saving. The ratio is input per output token, never cost; a
// marker says when something changed, never what it saved; an estimate carries ≈; unexplained and skipped show.
const TOKENS_FOOTNOTE = "This machine's transcripts. Input includes cache reads; output includes thinking. " +
  'Not recorded: compaction requests (shown apart, estimated) and small helper requests. ' +
  'Task mix, model and effort differ week to week: markers show when things changed, not what each change saved.'
const TOKENS_CATEGORIES = 5
const TOKENS_SKIPPED_SHOWN = 5
// A week under this many calls is too few to compare: it neither sets the sparkline's scale nor is scaled by it
// (fixture W34: 20 calls at ratio 587 squeezed every real week).
const SPARK_MIN_CALLS = 100
const SPARK_STUB = 0.15 // a too-few week's fixed height
const CONTENT_TITLE = 'Content this week (estimate: split by size)' // categories split a step's exact input by size
const REMAINDER_TITLE = 'The remainder: input not tied to a recorded entry (system prompt and tool schemas)'
// Every negative category, signed, after the top rows (final review I1): without it the positives overstate what the
// context still carries (dropped thinking was counted in output kept).
const LESS_TITLE = 'Input that left the context: thinking dropped, a model family reading it in fewer tokens, ' +
  'and shrinks the transcript does not explain'
// Hours waiting on tests (j752 D8): shell test commands from start to result, as the text view says.
const TESTS_TITLE = 'Wall time from each test command to its result: includes lock waits and permission prompts. ' +
  'Overlapping or parallel runs add their waits together.'
const TOKEN_UNITS: [string, number][] = [['k', 1e3], ['M', 1e6], ['B', 1e9]]

// Three figures: 950, 124 k, 44.8 M, 6.57 B.
const tokenCount = (n: number): string => {
  if (Math.abs(n) < 999.5) return String(Math.round(n))
  for (const [unit, scale] of TOKEN_UNITS) {
    const figures = Number((n / scale).toPrecision(3))
    if (Math.abs(figures) < 1000 || unit === 'B') return `${figures} ${unit}`
  }
  return String(n)
}
const ratioText = (ratio: number): string => (ratio >= 10 ? String(Math.round(ratio)) : ratio.toFixed(1))
// A share (0-1) as a percent; one under half the last digit shown reads `<0.1%` (`>-0.1%` below zero: its sign
// kept), never a rounded 0. The text view's _share_percent does the same.
const shareText = (share: number, digits = 1): string => {
  const value = share * 100
  const least = 10 ** -digits
  if (value !== 0 && Math.abs(value) < least / 2) return value > 0 ? `<${least}%` : `>-${least}%`
  return `${value.toFixed(digits)}%`
}
const olderText = (count: number): string => (count === 1
  ? '1 transcript counted under an older definition (its file is gone).'
  : `${count} transcripts counted under an older definition (their files are gone).`)

// The section's words and shapes from the summary; null without one (before the first scan, or older data).
const tokensView = (tokens: TokensSummary | null | undefined): TokensView | null => {
  if (!tokens || !tokens.weeks || tokens.weeks.length === 0) return null
  const week = tokens.weeks[0]
  const median = week.inputPerCallMedian
  const p90 = week.inputPerCallP90
  const perCall = median === null ? ''
    : ` · ≈${tokenCount(median)} input per call (median)${p90 === null ? '' : `, ≈${tokenCount(p90)} (p90)`}`
  const one = week.compactions === 1
  const compacted = `${week.compactions} compaction${one ? '' : 's'}: ≈${tokenCount(week.compactionPre)} input to ` +
    `${one ? 'its request' : 'their requests'}, an estimate outside the ratio`
  const top = Math.max(0, ...tokens.weeks.filter(w => w.calls >= SPARK_MIN_CALLS).map(w => w.ratio ?? 0))
  const spark = [...tokens.weeks].reverse().map(w => {
    const few = w.calls < SPARK_MIN_CALLS
    const ratio = few ? `only ${w.calls} calls: too few to compare`
      : `${w.ratio === null ? 'no output' : `${ratioText(w.ratio)} input per output`}, ${w.calls} calls`
    return { label: w.label, soFar: w.soFar, tick: w.markers.length > 0, few,
      height: few ? SPARK_STUB : top > 0 && w.ratio !== null ? w.ratio / top : 0,
      title: [`${w.label}${w.soFar ? ' (so far)' : ''}: ${ratio}`, ...w.markers].join('; ') }
  })
  const cacheTotal = tokens.cache.reduce((sum, c) => sum + Math.max(0, c.tokens), 0)
  const cache = tokens.cache.map(c => ({ key: c.key, tokens: c.tokens,
    share: cacheTotal > 0 ? c.tokens / cacheTotal : 0 }))
  const skipped = tokens.skipped.slice(0, TOKENS_SKIPPED_SHOWN)
    .map(s => `${s.kind} (${s.count} line${s.count === 1 ? '' : 's'})`)
  const more = tokens.skipped.length - skipped.length
  const unexplained = tokens.unexplainedShare
  const categoryText = (c: { name: string; tokens: number }): string =>
    `${c.name} ≈${tokenCount(c.tokens)}${week.input > 0 ? ` (≈${shareText(c.tokens / week.input)})` : ''}`
  const positives = tokens.categories.thisWeek.filter(c => c.tokens > 0)
  const negatives = tokens.categories.thisWeek.filter(c => c.tokens < 0).sort((a, b) => a.tokens - b.tokens)
  const prior = tokens.weeks.length > 1 ? tokens.weeks[1] : null
  const tested = [week, prior].some(w => w !== null && ((w.testRuns ?? 0) > 0 || (w.testBackground ?? 0) > 0))
  const tests = !tested ? null : {
    text: `waiting on tests (wall): ${(week.testHours ?? 0).toFixed(1)} h this week, ` +
      `${(prior?.testHours ?? 0).toFixed(1)} h last week`,
    title: `${TESTS_TITLE} This week: ${week.testRuns ?? 0} runs, ${week.testRunsLong ?? 0} over ` +
      `${tokens.testLongMinutes ?? '?'} min, ` +
      `${week.testBackground ?? 0} started in the background (not timed).` }
  return {
    headline: week.ratio === null ? 'No output yet this week'
      : `${ratioText(week.ratio)} input tokens per output token this week`,
    detail: `${tokenCount(week.input)} input · ${tokenCount(week.output)} output${perCall}`,
    compactions: week.compactions > 0 ? compacted : null,
    tests,
    spark,
    cache,
    cacheText: cache.length ? `This week: ${cache.map(c => `${c.key} ${shareText(c.share)}`).join(' · ')}` : '',
    contentTitle: CONTENT_TITLE,
    categories: [...positives.slice(0, TOKENS_CATEGORIES).map(c => ({ text: categoryText(c),
      title: c.name === 'system and tools' ? REMAINDER_TITLE : null })),
    ...(negatives.length ? [{ text: `less: ${negatives.map(categoryText).join(' · ')}`, title: LESS_TITLE }] : [])],
    unexplained: unexplained === null ? 'not known yet' : `${shareText(unexplained, 2)} of all stored input`,
    older: tokens.olderDefinition ? olderText(tokens.olderDefinition) : null,
    skipped: skipped.length === 0 ? 'none' : skipped.join(', ') + (more > 0 ? `, and ${more} more kinds` : ''),
    lastUpdate: tokens.lastUpdate,
    footnote: TOKENS_FOOTNOTE,
  }
}

// The weekly ratio, oldest left, each week's height against the tallest; a tick over a week with a marker. A week's
// changes are its title, read on hover: when things changed, never a before and after.
const sparkline = (points: SparkPoint[]): HTMLElement =>
  h('span.spark', { role: 'img', 'aria-label': 'Input per output token by week, oldest first; a tick: a change' },
    points.map(p => h(`i${p.soFar ? '.so-far' : ''}${p.few ? '.few' : ''}`,
      { title: p.title, style: { '--v': trackPercent(p.height) } },
      p.tick ? h('b') : null)))

// This week's cache use, one segment per kind (read, new, re-written ...), each its share wide.
const cacheBar = (cache: TokensView['cache']): HTMLElement =>
  h('i.meter.stack', {}, cache.map(c => h(`i.c-${c.key.replace(/ /g, '-')}`,
    { title: `${c.key} ${tokenCount(c.tokens)} (${shareText(c.share)})`, style: { '--v': trackPercent(c.share) } })))

// The last scan, local date and time and its age: a stalled scan (busy machine) shows under "this week".
const scannedText = (lastUpdate: string | null, now: number): string => {
  const t = ms(lastUpdate)
  if (!Number.isFinite(t)) return ''
  const d = new Date(t)
  return `Scanned ${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${clockOf(t)} ` +
    `(${span((now - t) / MIN)} ago)`
}

// The ratio and its weeks show; the rest folds behind More detail (the user 2026-11-12: the block took the space).
// Open or shut for the page's life; a re-draw keeps it.
let tokensOpen = false
let tokensBoard: Board | null | undefined = null // the board last drawn, for the fold's own re-draw
const renderTokens = (board: Board | null | undefined): void => {
  tokensBoard = board
  const el = byId('tokens')
  if (!el) return // an index.html from before the token view
  const view = tokensView(board && board.tokens)
  el.hidden = view === null
  const title = byId('tokens-title')
  if (title) title.hidden = el.hidden
  if (!view) return fill(el)
  const scanned = scannedText(view.lastUpdate, Date.now())
  const footnote = (scanned ? `${scanned}. ` : '') + view.footnote
  const categories = view.categories.map(c => h('li', { title: c.title }, c.text))
  fill(el,
    h('dt', {}, 'Ratio'), h('dd', {}, view.headline),
    h('dt', {}, 'Weeks'), h('dd', {}, sparkline(view.spark)),
    h('dt', {}), h('dd', {}, h('button.ctl.fold', { type: 'button', 'aria-expanded': String(tokensOpen),
      'data-focus': 'fold:tokens', onclick: () => { tokensOpen = !tokensOpen
        keepFocus(document, () => byId('tokens'), () => renderTokens(tokensBoard)) } },
      foldMark(tokensOpen)), ' More detail'),
    ...(tokensOpen ? tokenDetail(view, footnote, categories) : []))
}

// Under More detail: the counts, cache, content, compactions, tests, unexplained, skipped and the footnote.
const tokenDetail = (view: TokensView, footnote: string, categories: HTMLElement[]): Child[] => [
    h('dt', {}), h('dd', {}, view.detail),
    h('dt', {}, 'Cache'), h('dd', {}, cacheBar(view.cache), view.cacheText),
    // The content row's title spans both columns: a long label in the label column would widen every row.
    categories.length ? [h('dt.wide', {}, view.contentTitle), h('dt', {}), h('dd', {}, h('ol.token-rows', {}, categories))]
      : null,
    view.compactions ? [h('dt', {}, 'Compacted'), h('dd', {}, view.compactions)] : null,
    view.tests ? [h('dt', {}, 'Tests'), h('dd', { title: view.tests.title }, view.tests.text)] : null,
    h('dt', {}, 'Unexplained'), h('dd', {}, view.unexplained),
    view.older ? [h('dt', {}), h('dd', {}, view.older)] : null,
    h('dt', {}, 'Skipped'), h('dd', {}, view.skipped),
    h('dt', {}), h('dd.muted', {}, footnote)]

// The account's current seven-day window: a reset already past moves on by whole weeks, nothing used in it yet.
const currentWeek = (account: BoardAccount, now: number): Usage | null => {
  const week = account.sevenDay
  if (!week) return null
  const reset = ms(week.resetsAt)
  if (!Number.isFinite(reset) || reset > now) return week
  const weeks = Math.floor((now - reset) / WEEK_MS) + 1
  return { percentUsed: 0, resetsAt: new Date(reset + weeks * WEEK_MS).toISOString() }
}

// `pace()` on the account's current window.
const accountPace = (account: BoardAccount, now: number, weekDays: number): Pace | null =>
  pace(currentWeek(account, now), now, weekDays)

// The accounts the combined week counts (D5): tracked, active, with a size and a seven-day reading.
const combinedAccounts = (accounts: BoardAccount[]): BoardAccount[] =>
  accounts.filter(a => a.state === 'tracked' && a.active && a.size !== null && a.size > 0 && a.sevenDay !== null)

// The week across accounts (D5): use and time gone, each weighted by size; null under two accounts. Time gone is
// unknown when any account's reset is.
const combinedPace = (accounts: BoardAccount[], now: number, weekDays: number): Pace | null => {
  const counted = combinedAccounts(accounts)
  if (counted.length < 2) return null
  const paces = counted.map(a => ({ size: a.size ?? 0, pace: accountPace(a, now, weekDays) }))
  const total = paces.reduce((sum, p) => sum + p.size, 0)
  const used = paces.reduce((sum, p) => sum + p.size * (p.pace ? p.pace.used : 0), 0) / total
  const days = weekDays === 5 ? 5 : 7
  if (paces.some(p => !p.pace || p.pace.gone === null)) return { used, gone: null, by: null, over: false, days }
  const gone = Math.round(paces.reduce((sum, p) => sum + p.size * (p.pace?.gone ?? 0), 0) / total)
  return { used, gone, by: Math.round(Math.abs(used - gone)), over: used > gone, days }
}

// The pool the account rows are measured in (j497 D4): the counted accounts' sizes, when two or more count.
const poolOf = (accounts: BoardAccount[]): number | null => {
  const counted = combinedAccounts(accounts)
  return counted.length < 2 ? null : counted.reduce((sum, a) => sum + (a.size ?? 0), 0)
}

// The Week line and the account rows under it (D8): two or more counted, the combined week; else one tracked and
// active, its own; else the newest reading's. A row for each tracked account, even when the week cannot combine
// them (one idle for weeks, or the only one), so its plan can always be set here (D4).
const weekView = (accounts: BoardAccount[], sevenDay: Usage | null | undefined, now: number, weekDays: number):
  { week: Pace | null; counted: number; rows: BoardAccount[] } => {
  const tracked = accounts.filter(a => a.state === 'tracked')
  const combined = combinedPace(accounts, now, weekDays)
  const active = tracked.filter(a => a.active)
  const week = combined ?? (active.length === 1 ? accountPace(active[0], now, weekDays) : pace(sevenDay, now, weekDays))
  return { week, counted: combined ? combinedAccounts(accounts).length : 0, rows: tracked }
}

// One account's row (D8): its use, its own even pace, its reset, its five hours, in use or when it was read, advice.
// The Accounts list's Total row: the combined week (D5), as the Week line counts it; null under two counted.
const accountsTotalText = (accounts: BoardAccount[], now: number, weekDays: number): string | null => {
  const p = combinedPace(accounts, now, weekDays)
  if (!p) return null
  return [`${percent(p.used)} used`, ...(p.gone === null ? [] : [daysText((p.used - p.gone) * p.days / 100)]),
    `${combinedAccounts(accounts).length} accounts`].join('; ')
}

// `pool`: the counted accounts' total size, so rows are in days of the pool's even pace and add up to the Week line
// (j497 D4); null: the account's own days. Advice is not here: renderAccounts adds it.
// j116 D8: the account in use's Fable part from the board's verdict (`fableGuard`): its share, `-> opus` past it, no
// window, a share unreadable. No verdict (an older sessions.py): the reading alone, as before.
const fableText = (fable: Usage | null | undefined, guard: FableGuard | null, now: number): string | null => {
  const opus = guard && guard.verdict === 'opus' ? ' -> opus' : ''
  // Probed, no window: unknown, no percent, a read time (task A's board).
  if (guard && guard.state === 'unknown' && guard.percentUsed === null && guard.readAt !== null) return `no Fable window${opus}`
  const used = guard ? guard.percentUsed : fable ? fable.percentUsed : null
  const resetsAt = guard ? guard.resetsAt : fable ? fable.resetsAt : null
  const head = used === null ? 'Fable' : `Fable ${percent(ms(resetsAt) <= now ? 0 : used)}`
  if (!guard) return used === null ? null : head
  // sessions_fable.py's wording: the setting named, what it fell back to
  const share = guard.shareSource === 'setting' ? `share ${guard.share}%`
    : `SINTER_FABLE_SHARE ${guard.shareSource === 'default' ? 'not set' : 'unreadable'}: ${guard.share}`
  // j108 owner change: the pace note is an indication from the board (sessions_fable.ahead_of_even_pace), no verdict reads it
  return `${head} (${share})${opus}${guard.aheadOfPace ? ', ahead of even pace' : ''}`
}

// j108 D3: a key session's Fable marker on its row; warn when it went down to opus. null: no marker (not key, attended).
const fableMarkView = (mark: string | null | undefined): { text: string; warn: boolean } | null =>
  mark ? { text: mark, warn: mark.includes('-> opus') } : null
const fableMarkSpan = (mark: string | null | undefined): HTMLElement | null => {
  const view = fableMarkView(mark)
  return view ? h(`span${view.warn ? '.warn' : ''}`, {}, view.text) : null
}

// j116 M6: the Fable line in the gauges when no tracked account is in use (its row carries the text otherwise), so the
// `-> opus` marker shows on a machine without tracked accounts. No verdict (an older board): none.
const gaugeFableText = (accounts: BoardAccount[], guard: FableGuard | null | undefined, now: number): string | null =>
  guard && !accounts.some(a => a.inUse && a.state === 'tracked') ? fableText(null, guard, now) : null

const accountRowText = (account: BoardAccount, now: number, weekDays: number, pool: number | null = null,
  guard: FableGuard | null = null): string => {
  const parts: string[] = []
  const p = accountPace(account, now, weekDays)
  const week = currentWeek(account, now)
  if (p) {
    const share = pool && account.size ? account.size / pool : 1 // its size in the pool
    parts.push(`${percent(p.used)} used`, ...(p.gone === null ? [] : [daysText((p.used - p.gone) * p.days / 100 * share)]))
  }
  const reset = ms(week && week.resetsAt)
  if (Number.isFinite(reset)) parts.push(`resets ${dayClockOf(reset)}`)
  const fable = fableText(account.fable, account.inUse ? guard : null, now) // j74: the Fable weekly window, once read
  if (fable) parts.push(fable)
  const five = account.fiveHour
  if (five && hasFiveHour(account)) parts.push(`5 h ${percent(ms(five.resetsAt) <= now ? 0 : five.percentUsed)}`)
  const at = ms(account.at)
  if (account.inUse) parts.push('in use')
  else if (Number.isFinite(at))
    parts.push(`as of ${new Date(at).toDateString() === new Date(now).toDateString() ? clockOf(at) : dayClockOf(at)}`)
  return parts.join('; ')
}

// An account's buttons, in the `totalChoices` pattern. Prompted (D3): track it on a plan, it is a tracked account whose
// reset moved, not now, never. Tracked: its plan, the current one pressed.
type Choice = { label: string; title: string; payload: RequestPayload | null; pressed?: boolean }
const asking = (account: AccountRequest): RequestPayload => ({ account })
const accountChoices = (account: BoardAccount, tracked: BoardAccount[]): Choice[] => {
  const anchor = account.anchor
  if (account.state === 'tracked')
    return PLAN_KEYS.map(plan => ({
      label: PLAN_LABELS[plan], title: `Its plan is ${PLAN_LABELS[plan]}: sets its size unless set by hand`,
      payload: planOf(account) === plan ? null : asking({ action: 'set', anchor, plan }), pressed: planOf(account) === plan }))
  const nameOfAccount = (a: BoardAccount): string => {
    const plan = PLAN_KEYS.find(key => key === planOf(a))
    return a.name || (plan ? PLAN_LABELS[plan] : a.key)
  }
  return [
    ...PLAN_KEYS.map(plan => ({ label: `track: ${PLAN_LABELS[plan]}`, title: `Track this account on the ${PLAN_LABELS[plan]} plan`,
      payload: asking({ action: 'track', anchor, plan }) })),
    ...tracked.map(into => ({ label: `moved: ${nameOfAccount(into)}`, title: `This is ${nameOfAccount(into)}, whose weekly reset moved`,
      payload: asking({ action: 'moved', anchor, into: into.anchor }) })),
    { label: 'not now', title: 'Ask again when this account is switched to next', payload: asking({ action: 'notNow', anchor }) },
    { label: 'never', title: 'Never ask about this account (sessions.py account can undo it)', payload: asking({ action: 'never', anchor }) },
  ]
}

// The day as one line (spec B5): no mode word; a pause, until its time, in amber.
const dayLine = (day: BoardDay | null | undefined, now: number): { text: string; warn: boolean } => {
  if (!day || !day.open)
    return { text: day && day.closed ? `No day open (closed ${clockOf(ms(day.closed))})` : 'No day open', warn: false }
  const until = ms(day.pausedUntil)
  if (Number.isFinite(until) && until > now)
    return { text: `Paused until ${clockOf(until)}: ${day.pauseReason || 'no reason given'}`, warn: true }
  const open = (now - ms(day.since)) / MIN
  return { text: `Day open since ${clockOf(ms(day.since))}${Number.isFinite(open) ? ` (${span(open)})` : ''}`, warn: false }
}

// The project's test status (testing.py, j752 D7): one line, its last full run, budget and age, then the runner's
// flag words marked as warnings; a failed full run marked FAIL. None with no record.
const testsLine = (tests: TestsStatus | null | undefined, now: number): Child[] | null => {
  if (!tests) return null
  const full = tests.lastFull
  const age = full ? (now - ms(full.at)) / MIN : NaN
  const budget = tests.budgetMinutes != null ? ` (budget ${tests.budgetMinutes})` : ''
  const out: Child[] = [full ? `tests: full ${full.minutes} min` : 'tests: no full run']
  if (full && !full.passed) out.push(' ', h('span.warn', {}, 'FAIL'))
  out.push(budget + (Number.isFinite(age) ? `, ${span(age)} ago` : ''))
  for (const flag of testFlags(tests)) out.push(' · ', h('span.warn', {}, flag))
  return out
}
const testFlags = (tests: TestsStatus): string[] => {
  const f = tests.flags
  return [f.overBudget.length ? 'OVER BUDGET' : '', f.slower.length ? `SLOWER ${f.slower.join(' ')}` : '',
    f.fellBack ? `FELL BACK ${f.fellBack}` : '', f.checkDue ? 'CHECK DUE' : ''].filter(Boolean)
}
// The System fold's summary (j105 D5): the tests line is inside it, so the summary says when that line is flagged.
const systemTitle = (tests: TestsStatus | null | undefined): string =>
  `System${tests && ((tests.lastFull && !tests.lastFull.passed) || testFlags(tests).length) ? ', tests flagged' : ''}`
// The header's warnings (j105 D8), a line each: wakes held by a usage limit, the board's last read failed.
const troubleLines = (mod: Pick<ModState, 'holdUntil'> | null | undefined, error: string | null | undefined, now: number): string[] => {
  const hold = mod ? ms(mod.holdUntil) : NaN
  return [Number.isFinite(hold) && hold > now ? `Wakes held until ${clockOf(hold)}, usage limit` : '', error ? `Board: ${error}` : '']
    .filter(Boolean)
}

const testsTitle = (tests: TestsStatus): string => [
  `Record for ${tests.root}, updated ${tests.updated}`,
  tests.lastFull
    ? `Last full run ${tests.lastFull.at}: ${tests.lastFull.passed ? 'PASS' : 'FAIL'}`
    : 'No full run yet',
  tests.flags.overBudget.length ? `Over budget: ${tests.flags.overBudget.join(', ')}` : '',
  tests.flags.fellBackTop.length ? `Fell back most: ${tests.flags.fellBackTop.join(', ')}` : '',
  `Last check: ${tests.checked ?? 'never'}`,
].filter(Boolean).join('\n')

// The day's mode at the top (j104, user 2026-10-15): one letter, the words on hover; none with no day open.
// The day's places (j440): the number set (`base`, a click's ask shown at once), and with the week's pace on, the
// places now, moved as sessions.py moved them (`atOnceNow`) and why; a −/+ ask keeps the move until the board's
// next data.
const placesOf = (day: BoardDay, asked: RequestPayload): { base: number; limit: number; pace: boolean; note: string | null } => {
  const base = asked.atOnce ?? day.atOnce
  const pace = asked.pace ?? day.pace ?? false
  if (!pace || asked.pace === true && !day.pace) return { base, limit: base, pace, note: null }
  const moved = (day.atOnceNow ?? day.atOnce) - day.atOnce
  return { base, limit: Math.max(1, base + moved), pace, note: day.paceNote ?? null }
}

const modeMark = (day: BoardDay | null | undefined): { letter: string; title: string } | null => (!day || !day.open ? null : day.mode === 'auto'
  ? { letter: 'A', title: "Autonomous: the coordinator hands out the day's work by itself, up to the total" }
  : { letter: 'M', title: 'Manual: the coordinator hands out work when you say' })
// The picker's request: autonomous needs a total (sessions.py refuses one without); none set, what started plus
// five, as the total's own [set] does.
const modeRequest = (day: BoardDay, mode: 'auto' | 'normal'): RequestPayload =>
  mode === 'auto' && (day.total === null || day.total === undefined)
    ? { mode, total: stepped('total', null, 0, day.started) } : { mode }

// The day's tasks (j92, user 2026-10-15: "started 10 of 12" read as ten at work): today's starts as done and
// running (a working session on today's start), of the total; the meter's two parts, null with no total.
const dayTasks = (day: BoardDay): { text: string; done: number | null; running: number | null; full: boolean } => {
  const running = Math.max(0, Math.min(day.started, day.running || 0))
  const done = day.started - running
  if (!day.total) return { text: `${done} done, ${running} running, unlimited`, done: null, running: null, full: false }
  return { text: `${done} done, ${running} running of ${day.total}`, done: Math.min(1, done / day.total),
    running: Math.min(1, running / day.total), full: day.started >= day.total }
}

// The coordinator's line, only when something is wrong with it: its questions are in Needs you.
const coordinatorLine = (board: Board): { text: string; warn: boolean } | null => {
  const co = board.coordinator
  if (!co) return { text: 'No coordinator is set up in this project.', warn: false }
  return co.running ? null : { text: 'Coordinator not running', warn: true }
}

// Today's use against its share of the week (sessions.py's ledger); null in data from before the budget.
const today = (budget: BoardBudget | null | undefined): { text: string; fraction: number | null; over: boolean } | null => {
  if (!budget) return null
  const used = budget.usedToday
  if (budget.budget === null || !budget.weekDays) return { text: `${percent(used)}, budget off`, fraction: null, over: false }
  return { text: `${(used / budget.budget).toFixed(1)} days' worth used`, fraction: Math.min(1, used / budget.budget), over: used >= budget.budget }
}

// A control's next value: the limit 1-20, the total 1 or more (sessions.py's own bounds; j159: no ceiling, the CLI
// has none), null past an edge (no request). No total yet: what started plus five.
const BOUNDS = { atOnce: [1, 20], total: [1, Infinity] }
const stepped = (kind: 'atOnce' | 'total', value: number | null | undefined, delta: number, started = 0): number | null => {
  const [low, high] = BOUNDS[kind]
  if (value === null || value === undefined) return Math.min(high, Math.max(low, started + 5))
  const next = value + delta
  return next < low || next > high ? null : next
}

// What the coordinator mod said of the side bar's requests in the last minute.
const recentResults = (results: RequestResult[] | null | undefined, now: number): RequestResult[] => (Array.isArray(results) ? results : []).filter(r => now - ms(r.at) < MIN)

// Stale once two writes the mod promised are missed, plus half a minute of slack (user, 2026-10-14: flag missed
// updates, not one late one). The promise is its own: next write minus this one; five minutes when it names none.
const staleness = (mod: ModState | null | undefined, now: number): { stale: boolean; minutes: number | null } => {
  const written = mod ? ms(mod.writtenAt) : NaN
  if (!Number.isFinite(written)) return { stale: true, minutes: null }
  const next = ms(mod?.nextTickAt)
  const after = Number.isFinite(next) && next > written ? 2 * (next - written) + STALE_SLACK_MS : STALE_MS
  return { stale: now - written > after, minutes: Math.floor((now - written) / MIN) }
}
