// The dashboard page's logic (coordinator/dashboard/app.js), loaded without a DOM: the file exports its pure parts
// when it finds `module`, and draws nothing when it finds no `document`.
const { test } = require('node:test')
const assert = require('node:assert/strict')
const page = require('../../coordinator/dashboard/app.js')
// The page's source: every part its tsconfig lists, in run order (the build joins them into app.js).
const dashSource = () => {
  const dir = require('node:path').join(__dirname, '..', '..', 'coordinator', 'dashboard')
  const read = name => require('node:fs').readFileSync(require('node:path').join(dir, name), 'utf8')
  return JSON.parse(read('tsconfig.json')).files.map(read).join('\n')
}

const NOW_ISO = () => new Date().toISOString()
const session = over => ({
  name: 'guns', id: 'guns-id', shortId: 'guns', state: 'idle', waitingFor: null, unverified: false, isBusy: false,
  idleMinutes: 5, releasedAt: null, status: null, cleared: null, open: [], waitsOn: null, countsAsWorking: false,
  ...over,
})
const board = (sessions, coordinator = null) => ({
  generatedAt: NOW_ISO(), project: 'C:/Dev/Acme', projectName: 'Acme',
  caller: { name: 'coordinator', id: 'co', isCoordinator: true }, coordinator, day: null, sessions, notRunning: [],
})
const status = over => ({ doing: 'd', next: [], stuck: '', at: NOW_ISO(), ageMinutes: 0, ...over })
const coordinator = over => ({ name: 'coordinator', id: 'co', running: true, state: 'idle', stuck: '', open: [], waitsOn: null, ...over })

test('activity filters compose with search, leave the source alone and keep uncertain or waiting rows under All', () => {
  const b = board([session({ name: 'build', isBusy: true }), session({ name: 'docs' }),
    session({ name: 'waiting', state: 'waiting' }), session({ name: 'unknown', isBusy: true, unverified: true })], coordinator())
  b.notRunning = [{ name: 'gone' }]
  b.piSessions = [{ name: 'pi', seenAt: NOW_ISO(), busy: true }, { name: 'quiet', seenAt: NOW_ISO(), quietSeconds: 40 }]
  b.antigravity = [{ name: 'ag', seenAt: NOW_ISO(), busy: false }, { name: 'missing', seenAt: null }]
  assert.equal(page.byActivity(b, 'all'), b)
  const busy = page.byActivity(b, 'busy'), idle = page.byActivity(b, 'idle')
  assert.deepEqual(busy.sessions.map(s => s.name), ['build'])
  assert.deepEqual(idle.sessions.map(s => s.name), ['docs'])
  assert.equal(busy.coordinator, null)
  assert.equal(idle.coordinator, b.coordinator)
  assert.deepEqual(busy.piSessions.map(s => s.name), ['pi'])
  assert.deepEqual(idle.piSessions, [])
  assert.deepEqual(idle.antigravity.map(s => s.name), ['ag'])
  assert.deepEqual(busy.notRunning, [])
  assert.deepEqual(page.byActivity(page.filterBoard(b, 'docs'), 'busy').sessions, [])
  assert.equal(b.sessions.length, 4)
  assert.equal(b.notRunning.length, 1)
})

test('a new urgency reopens Needs you once even when the ask id stays the same', () => {
  const a = { session: 's', askId: 7, now: false }
  const b = { ...a, askId: 8 }
  const first = page.needChanges(null, [a, b])
  assert.equal(first.arrived.size, 0)
  const urgent = [{ ...a, now: true }, b]
  const promoted = page.needChanges(first.current, urgent)
  assert.deepEqual([...promoted.arrived], ['s#a7'])
  assert.equal(page.needChanges(promoted.current, urgent).arrived.size, 0)
  const cooled = page.needChanges(promoted.current, [a, b])
  assert.equal(cooled.arrived.size, 0)
  assert.deepEqual([...page.needChanges(cooled.current, [...urgent, { ...a, askId: 9 }]).arrived], ['s#a7', 's#a9'])
})

test('coordinator activity follows isBusy over state, falling back on older boards', () => {
  for (const [fields, expected] of [[{ isBusy: true }, 'busy'], [{ state: 'busy', isBusy: false }, 'idle'],
    [{ state: 'busy' }, 'busy'], [{ state: 'waiting' }, 'waiting for you']]) {
    const b = board([], coordinator(fields))
    for (const pick of ['busy', 'idle'])
      assert.equal(page.byActivity(b, pick).coordinator, pick === expected ? b.coordinator : null)
    assert.equal(page.coordinatorEntry(b).state.text, expected)
  }
})

test('graph navigation resolves a folded space from the full board, including unlisted spaces', () => {
  const b = board([session({ id: 'a', space: 'A' }), session({ id: 'b', space: 'unknown' })])
  assert.equal(page.spaceForRow(b, 'a'), undefined)
  b.spaces = [{ name: 'A' }, { name: 'B' }]
  assert.equal(page.spaceForRow(b, 'a'), 'A')
  assert.equal(page.spaceForRow(b, 'b'), 'No space')
  assert.equal(page.spaceForRow(b, 'gone'), undefined)
})

test('roadmapLink: null means no page yet, its title names the command; a stamp or older data opens', () => {
  assert.deepEqual(page.roadmapLink({ roadmapAt: null }), { missing: true, title: 'No roadmap page yet: run sessions.py roadmap' })
  assert.equal(page.roadmapLink({ roadmapAt: '2026-10-31T09:00:00Z' }).missing, false)
  assert.match(page.roadmapLink({ roadmapAt: '2026-10-31T09:00:00Z' }).title, /^Open the roadmap page, written /)
  assert.deepEqual(page.roadmapLink({}), { missing: false, title: 'Open the roadmap page' })
  assert.deepEqual(page.roadmapLink(null), { missing: false, title: 'Open the roadmap page' })
})

test('themeForVsCode: the plain themes by name; another light theme gets the light one, another dark one Sinter', () => {
  assert.equal(page.themeForVsCode('Sinter Light', true), 'light')
  assert.equal(page.themeForVsCode('Sinter Dark', false), 'dark')
  assert.equal(page.themeForVsCode('Sinter', false), 'sinter')
  assert.equal(page.themeForVsCode('Default Light Modern', true), 'light')
  assert.equal(page.themeForVsCode(undefined, false), 'sinter')
})

test('browserTheme: VS Code\'s choice; a pick stands until that choice changes; no VS Code, the pick stands', () => {
  assert.equal(page.browserTheme('light', undefined), 'light')
  assert.equal(page.browserTheme('light', 'dark light'), 'dark')
  assert.equal(page.browserTheme('sinter', 'dark light'), 'sinter')
  assert.equal(page.browserTheme(undefined, 'dark '), 'dark')
  assert.equal(page.browserTheme(undefined, undefined), 'sinter')
  assert.equal(page.browserTheme('odd', 'old-name'), 'sinter')
})

test('Custom uses exactly the page palette and refuses malformed values without invoking getters', () => {
  const keys = Object.keys(require('../../build/palette.json').page)
  const colors = Object.fromEntries(keys.map((key, i) => [key, i % 2 ? '#abcDEF' : '#1122AA00']))
  const missing = { ...colors }
  delete missing['--plot']
  const accessor = Object.defineProperty({ ...colors }, '--text', { get() { assert.fail('read accessor') } })
  const valid = page.pageColors('sw', colors)
  assert.equal(valid.length, keys.length)
  assert.equal(page.pageColors('invalid', colors), null)
  for (const value of [null, [], missing, accessor, Object.create(colors), { ...colors, '--other': '#aabbcc' },
    ...['red', '#abc', '#1234567', '#123456789', '#abcdef\n', 'var(--text)', 'url(x)', 123, ['#abcdef']].map(v => ({ ...colors, '--text': v }))]) {
    assert.equal(page.pageColors('sw', value), null)
  }
  assert.equal(page.browserTheme('sw', 'dark sw', false, true), 'custom')
  assert.equal(page.browserTheme('sw', 'dark custom:sw', false, true), 'dark')
  assert.equal(page.browserTheme('sw', 'dark custom:orbit', false, true), 'custom')
  assert.equal(page.browserTheme('sw', 'custom custom:sw', false, false), 'sw')
})

test('sidebar custom colours survive editor changes until reset, then follow the current editor', () => {
  const colors = Object.fromEntries(Object.keys(require('../../build/palette.json').page).map((key, i) =>
    [key, '#' + i.toString(16).padStart(6, '0')]))
  const values = { '--unrelated': 'keep' }
  const root = { dataset: {}, style: {
    setProperty(key, value) { values[key] = value }, removeProperty(key) { delete values[key] },
  } }
  let editor = 'light'
  const { follow, receive } = page.sidebarTheme(() => editor, page.pagePainter(root))
  follow()
  assert.equal(root.dataset.theme, editor)
  const msg = { type: 'sinterColors', base: 'orbit', colors }
  receive(msg)
  editor = 'dark'
  follow()
  receive({ ...msg, base: 'invalid', colors: null })
  receive({ ...msg, type: 'board', colors: null })
  receive({ ...msg, base: 'light', colors: { ...colors, '--ring': 'bad' } })
  assert.equal(root.dataset.theme, 'orbit')
  assert.deepEqual(values, { '--unrelated': 'keep', ...colors })
  receive({ ...msg, colors: null })
  assert.equal(root.dataset.theme, 'dark')
  assert.deepEqual(values, { '--unrelated': 'keep' })
  editor = 'sw'
  follow()
  assert.equal(root.dataset.theme, 'sw')
})

test('browserTheme with no VS Code choice and no pick follows the device: light on a light device, else Sinter', () => {
  assert.equal(page.browserTheme(undefined, undefined, true), 'light')
  assert.equal(page.browserTheme(undefined, undefined, false), 'sinter')
  assert.equal(page.browserTheme('odd', 'old-name', true), 'light')
  assert.equal(page.browserTheme('sinter', undefined, true), 'sinter') // VS Code's choice wins over the device
  assert.equal(page.browserTheme(undefined, 'dark ', true), 'dark') // so does this browser's pick
})

test('stillChoice: the stored Motion choice stands; none stored, the device decides (reduced motion = still)', () => {
  assert.equal(page.stillChoice(undefined, true), true)
  assert.equal(page.stillChoice(undefined, false), false)
  assert.equal(page.stillChoice(false, true), false)
  assert.equal(page.stillChoice(true, false), true)
})

test('motion: every duration token is 150ms at most, so a transition is a short fade (j308 P8)', () => {
  const css = require('node:fs').readFileSync(require('node:path').join(__dirname, '..', '..', 'coordinator', 'dashboard', 'style.css'), 'utf8')
  const durations = [...css.matchAll(/--(fast|mid|slow): ([0-9]+)ms;/g)].map(([, name, ms]) => [name, Number(ms)])
  assert.deepEqual(durations.map(([name]) => name), ['fast', 'mid', 'slow'])
  assert.deepEqual(durations.filter(([, ms]) => ms > 150), [])
})

test('the board page says it can paint dark or light before its style loads', () => {
  const html = require('node:fs').readFileSync(require('node:path').join(__dirname, '..', '..', 'coordinator', 'dashboard', 'index.html'), 'utf8')
  assert.ok(html.includes('<meta name="color-scheme" content="dark light">'))
})

test("openAllText: open all's progress the short way", () => {
  assert.equal(page.openAllText(null), '')
  assert.equal(page.openAllText({ done: 0, total: 9 }), 'opening 1 of 9')
  assert.equal(page.openAllText({ done: 9, total: 9 }), 'opened 9')
  assert.equal(page.openAllText({ done: 0, total: 0 }), 'no session tabs in this window')
})

test('span says a stretch of minutes the short way', () => {
  assert.equal(page.span(0), 'under 1 min')
  assert.equal(page.span(12), '12 min')
  assert.equal(page.span(180), '3 h')
  assert.equal(page.span(200), '3 h 20 min')
  assert.equal(page.span(1680), '28 h')
  assert.equal(page.span(2880), '2 d')
  assert.equal(page.span(3267), '2 d 6 h')
})

test('needs you: raised Sinter work gets a row of its own, holding no session, each with its own key', () => {
  const b = { ...board([session({ name: 'quiet', id: 'q' })]),
    raised: [{ where: 'one.md', title: 'Fix the hook', at: '2026-10-30T10:00:00Z' }, { where: '#24', title: 'Install fails', at: '' }] }
  const needs = page.needsOf(b)
  assert.deepEqual(needs.map(n => [n.name, n.question, n.term]),
    [['Raised', 'one.md: Fix the hook', null], ['Raised', '#24: Install fails', null]])
  assert.equal(needs[1].age, null)
  assert.notEqual(page.needKey(needs[0]), page.needKey(needs[1]))
  assert.equal(page.needsYou(b.sessions[0]), false)
})

// Fault: an offered session is on no board, or its row's button claims to start it: only VS Code's question may.
test('needs you: an offered session has its own row, whose button only asks VS Code to ask', () => {
  const b = { ...board([]), offers: [{ uuid: 'u-1', name: 'radar', why: 'First task is due', at: NOW_ISO() }] }
  const [need] = page.needsOf(b)
  assert.deepEqual([need.name, need.question, page.needKey(need), page.needCount([need])],
    ['radar', 'new session, start it: First task is due', 'offer#u-1', '1 to start'])
  const { side, posted } = sideBarPage()
  withDom(fakeDom([]), () => {
    const [button] = nodesIn(side.needRow(b, need, new Set()), n => n.attributes?.['data-focus'] === 'offer:u-1')
    button.listeners.click({ stopPropagation() {} })
  })
  assert.deepEqual(posted, [{ type: 'offer', uuid: 'u-1' }])
})

test("needs you: a stuck line or a session waiting, a prompt open now first, then the coordinator's own", () => {
  const b = board([
    session({ name: 'quiet', id: 'q' }),
    session({ name: 'ships', id: 's', state: 'waiting', waitingFor: 'permission', idleMinutes: 2 }),
    session({ name: 'flight', id: 'f', idleMinutes: 30, status: status({ stuck: 'which map?', ageMinutes: 60 }) }),
  ], coordinator({ stuck: 'Robin: pick the order' }))
  const needs = page.needsOf(b)
  assert.deepEqual(needs.map(n => [n.name, Boolean(n.now)]), [['ships', true], ['coordinator', false], ['flight', false]])
  assert.equal(needs[0].question, 'Waiting for permission.')
  assert.equal(needs[1].question, 'Robin: pick the order')
  assert.equal(needs[2].question, 'which map?')
  assert.equal(Math.round(needs[2].age), 60)
})

test('needs you: an ask whose question dialog is open says so after its question', () => {
  const at = new Date(Date.now() - 5 * 60_000).toISOString()
  const b = board([
    session({ name: 'ships', id: 's', asks: [{ id: 1, run: '', why: 'which map?', at, dialog: true }, { id: 2, run: '', why: 'which tile?', at }] }),
  ])
  const needs = page.needsOf(b)
  assert.deepEqual(needs.map(n => n.question), ['which map? (dialog open: answer at the PC)', 'which tile?'])
})

test('needs you: each command a session asks you to run, after its own question, with what a run click carries', () => {
  const at = new Date(Date.now() - 5 * 60_000).toISOString()
  const ask = (id, run, why) => ({ id, run, why, at })
  const b = board([
    session({ name: 'ships', id: 's', state: 'waiting', waitingFor: 'permission', asks: [ask(2, 'git push', 'pushing needs you')] }),
    session({ name: 'quiet', id: 'q', idleMinutes: 30, asks: [ask(1, 'npm ci', 'the network'), ask(3, 'npm test', 'a port')] }),
  ], coordinator({ asks: [ask(4, 'git gc', 'disk')] }))
  const needs = page.needsOf(b)
  assert.deepEqual(needs.map(n => [n.name, n.question]), [['ships', 'Waiting for permission.'], ['coordinator', 'disk'],
    ['ships', 'pushing needs you'], ['quiet', 'the network'], ['quiet', 'a port']])
  assert.deepEqual(needs[2].ask, { id: 2, at, run: 'git push' })
  assert.equal(needs[2].run, 'git push')
  assert.equal(needs[2].session, 's')
  assert.equal(Math.round(needs[2].age), 5)
  assert.equal(needs[1].session, 'co')
  assert.equal(needs[1].id, null) // the coordinator's row opens nothing; its ask still names it for the click
  assert.equal(new Set(needs.map(page.needKey)).size, needs.length)
})

test('needs you (j142): two sessions each holding a1, one answered by relay: only the other shows, its own text', () => {
  const at = new Date(Date.now() - 5 * 60_000).toISOString()
  const b = board([
    session({ name: 'guns', id: 'g', asks: [{ id: 1, run: '', why: 'Which sight first?', at, answered: true }] }),
    session({ name: 'ships', id: 's', asks: [{ id: 1, run: '', why: 'Paint it red?', at }] }),
  ])
  assert.deepEqual(page.needsOf(b).map(n => [n.name, n.session, n.askId, n.question]), [['ships', 's', 1, 'Paint it red?']])
  assert.equal(page.needsYou(b.sessions[0]), false)
  assert.equal(page.needsYou(b.sessions[1]), true)
})

test('needs you (j171): a later ask is marked and says so; a sameAs duplicate names the older ask', () => {
  const at = new Date(Date.now() - 5 * 60_000).toISOString()
  const b = board([
    session({ name: 'guns', id: 'g', asks: [{ id: 1, run: '', why: 'Which sight first?', at, later: true }] }),
    session({ name: 'ships', id: 's', asks: [{ id: 2, run: 'git push', why: 'pushing needs you', at, sameAs: 'flight a4' },
      { id: 3, run: '', why: 'Paint it red?', at }] }),
  ])
  const needs = page.needsOf(b)
  assert.deepEqual(needs.map(n => [n.name, n.askId, page.askMarks(n).suffix, page.askMarks(n).className]), [
    ['guns', 1, ' (when you can)', 'later'], ['ships', 2, ' (same as flight a4)', null], ['ships', 3, '', null]])
})

test('needs you (j171): the summary line names the oldest question, only while asks are open', () => {
  const now = Date.parse('2026-11-24T12:00:00Z')
  const summary = { open: 3, newToday: 1, oldest: { name: 'guns', id: 4, at: '2026-11-24T10:00:00Z' } }
  assert.equal(page.askSummaryText(summary, now), 'Oldest: guns a4, 2 h.')
  assert.equal(page.askSummaryText({ open: 2, newToday: 0, oldest: null }, now), null)
  assert.equal(page.askSummaryText({ open: 0, newToday: 0, oldest: null }, now), null)
  assert.equal(page.askSummaryText(undefined, now), null)
  assert.equal(page.askSummaryText(null, now), null)
})

test('needs you (j385): the nudge line under the Questions line is copied from the board data', () => {
  const nudge = 'Review them: ask --done the answered ones.'
  assert.equal(page.askNudgeText({ open: 5, newToday: 0, oldest: null, nudge }), nudge)
  assert.equal(page.askNudgeText({ open: 4, newToday: 0, oldest: null, nudge: null }), null)
  assert.equal(page.askNudgeText({ open: 4, newToday: 0, oldest: null }), null)
  assert.equal(page.askNudgeText({ open: 0, newToday: 0, oldest: null, nudge }), null)
  assert.equal(page.askNudgeText(undefined), null)
})

test('needs you (j142 review I1): a stuck line sessions.py marks answered asks nothing of the user; unmarked still does', () => {
  const at = new Date(Date.now() - 5 * 60_000).toISOString()
  const asks = [{ id: 1, run: '', why: 'Which sight first?', at, answered: true }]
  const stuck = over => status({ stuck: 'Which sight first?', stuckKind: 'user', ...over })
  assert.equal(page.needsYou(session({ status: stuck({ stuckAnswered: true }), asks })), false)
  assert.equal(page.needsYou(session({ status: stuck({ stuckAnswered: false }), asks })), true)
})

test('needs you (j145): a stuck line naming its answered ask (ask a1) is not listed once sessions.py marks it answered', () => {
  const at = new Date(Date.now() - 5 * 60_000).toISOString()
  const asks = [{ id: 1, run: '', why: 'Which sight first?', at, answered: true }]
  const line = over => board([session({ name: 'guns', id: 'g', asks, status: status({ stuck: 'draft awaits the user (ask a1)', stuckKind: 'user', ...over }) })])
  assert.deepEqual(page.needsOf(line({ stuckAnswered: true })).map(n => n.question), [])
  assert.deepEqual(page.needsOf(line({ stuckAnswered: false })).map(n => n.question), ['draft awaits the user (ask a1)'])
})

test("needs you (j147): the coordinator's own stuck line is not listed once sessions.py marks it answered", () => {
  const line = over => board([session()], coordinator({ stuck: 'Which sight first?', stuckKind: 'user', ...over }))
  assert.deepEqual(page.needsOf(line({ stuckAnswered: true })).map(n => n.question), [])
  assert.deepEqual(page.needsOf(line({ stuckAnswered: false })).map(n => n.question), ['Which sight first?'])
})

test('to run (j142 review M3): an answered ask is not counted; an open command is', () => {
  const at = new Date().toISOString()
  const ask = over => ({ id: 1, run: 'git push', why: 'push', at, ...over })
  assert.deepEqual(page.foldedCounts(session({ asks: [ask({ answered: true })] })), [])
  assert.deepEqual(page.foldedCounts(session({ asks: [ask()] })), ['1 to run'])
  const source = dashSource()
  assert.match(source, /if \(openAsksOf\(s\)\.length\) meta\.push\(h\('span\.warn'/)
})

test("needs you leaves out a stopped coordinator's asks, and data from before asks adds none", () => {
  const at = new Date().toISOString()
  assert.deepEqual(page.needsOf(board([session()], coordinator({ running: false, asks: [{ id: 1, run: 'x', why: 'y', at }] }))), [])
  assert.deepEqual(page.needsOf(board([session({ asks: undefined })])), [])
})

// T2 (the user, 2026-11-04): one session's name, term, age and job once, its items nested under it.
const groupedBoard = () => {
  const ago = minutes => new Date(Date.now() - minutes * 60_000).toISOString()
  return board([
    session({ name: 'dev', id: 'd', asks: [{ id: 1, why: 'which map?', at: ago(30), job: 5 },
      { id: 2, why: 'which port?', at: ago(5), job: 5 }, { id: 3, run: 'git push', why: 'push', at: ago(60), job: 6 }] }),
    session({ name: 'ships', id: 's', status: status({ stuck: 'pick one', ageMinutes: 60 }) }),
  ])
}

test('needGroups: one header per session, its count with reasons, its newest age; a job lead only when items differ', () => {
  const groups = page.needGroups(page.needsOf(groupedBoard()))
  assert.deepEqual(groups.map(g => [g.name, g.term, g.needs.length]), [['dev', 'd', 3], ['ships', 's', 1]])
  assert.equal(page.needCount(groups[0].needs), '2 questions, 1 command')
  assert.equal(Math.round(groups[0].age), 5)
  assert.equal(groups[0].jobsDiffer, true)
  assert.equal(page.needCount(groups[1].needs), '1 stuck')
  const same = page.needGroups(page.needsOf(board([session({ name: 'dev', id: 'd', asks: [
    { id: 1, why: 'a', at: NOW_ISO(), job: 5 }, { id: 2, why: 'b', at: NOW_ISO(), job: 5 }] })])))
  assert.deepEqual([same[0].jobsDiffer, same[0].job], [false, 'j5 at done'])
})

test('needGroups: a single item renders as before, open, no header; raised work groups under its own', () => {
  const b = { ...board([session({ name: 'ships', id: 's', status: status({ stuck: 'pick one' }) })]),
    raised: [{ where: 'one.md', title: 'Fix', at: NOW_ISO() }, { where: '#2', title: 'Fails', at: NOW_ISO() }] }
  const groups = page.needGroups(page.needsOf(b))
  assert.deepEqual(groups.map(g => [g.name, g.needs.length]), [['ships', 1], ['Raised', 2]])
  assert.equal(page.needGroupOpen(groups[0], {}), true)
  const source = require('node:fs').readFileSync(require('node:path').join(__dirname, '..', '..', 'coordinator',
    'dashboard', 'app.js'), 'utf8')
  assert.match(source, /group\.needs\.length === 1 \? needRow\(board, group\.needs\[0\], arrived\)/)
})

test('sorted: sessions idle the same time sort by name, whatever the clock does between two reads (j105)', () => {
  // Each idle time was the clock read anew: a tick between two reads put equal sessions in either order.
  const real = Date.now
  let reads = 0
  Date.now = () => real() + reads++ * 60_000
  try {
    const [dev, ships] = [session({ name: 'dev', id: 'd' }), session({ name: 'ships', id: 's' })]
    assert.deepEqual(page.sorted(board([dev, ships])).map(s => s.name), ['dev', 'ships'])
    assert.deepEqual(page.sorted(board([ships, dev])).map(s => s.name), ['dev', 'ships'])
    const longer = session({ name: 'alpha', id: 'a', idleMinutes: 9 })
    assert.deepEqual(page.sorted(board([longer, ships, dev])).map(s => s.name), ['dev', 'ships', 'alpha'])
    assert.deepEqual(page.sorted(board([session({ name: 'none', id: 'n', idleMinutes: null }), dev])).map(s => s.name), ['dev', 'none'])
  } finally {
    Date.now = real
  }
})

test('needGroupOpen: open by default up to three items or when one waits now; a toggle flips it, kept per group', () => {
  const [dev] = page.needGroups(page.needsOf(groupedBoard()))
  assert.equal(page.needGroupOpen(dev, {}), true)
  const four = { ...dev, needs: [...dev.needs, dev.needs[0]] }
  assert.equal(page.needGroupOpen(four, {}), false)
  assert.equal(page.needGroupOpen({ ...four, now: true }, {}), true)
  const shut = page.needGroupToggled({}, dev)
  assert.deepEqual(shut, { d: { open: false, now: [] } })
  assert.equal(page.needGroupOpen(dev, shut), false)
  assert.equal(page.needGroupOpen(dev, page.needGroupToggled(shut, dev)), true)
  const source = require('node:fs').readFileSync(require('node:path').join(__dirname, '..', '..', 'coordinator',
    'dashboard', 'app.js'), 'utf8')
  assert.match(source, /h\('button\.ctl\.fold\.need-toggle', \{ type: 'button', 'aria-expanded': String\(open\)/)
})

test('needChoicesKept: a drawing with no board yet (a reload, a missed read) keeps every saved choice', () => {
  const b = groupedBoard()
  const groups = page.needGroups(page.needsOf(b))
  const saved = page.needGroupToggled({}, groups[0])
  const afterReload = page.needChoicesKept(saved, page.needGroups([]), null)
  assert.deepEqual(afterReload, saved)
  assert.deepEqual(page.needChoicesKept(afterReload, groups, b), saved)
  const source = require('node:fs').readFileSync(require('node:path').join(__dirname, '..', '..', 'coordinator',
    'dashboard', 'app.js'), 'utf8')
  assert.match(source, /needChoicesKept\(read, groups, board\)/)
})

test('needChoicesKept: a shut group opens when an ask waiting now comes after; a gone group drops its choice', () => {
  const before = page.needGroups(page.needsOf(groupedBoard()))
  const shut = page.needGroupToggled({ gone: { open: false, now: [] } }, before[0])
  assert.deepEqual(Object.keys(page.needChoicesKept(shut, before, groupedBoard())), ['d'])
  const b = groupedBoard()
  b.sessions[0].asks.push({ id: 4, why: 'now?', at: NOW_ISO(), now: true })
  const after = page.needGroups(page.needsOf(b))
  assert.equal(page.needGroupOpen(after[0], shut), true)
  assert.deepEqual(page.needChoicesKept(shut, after, b), {})
  const shutWhileNow = page.needGroupToggled({}, after[0]) // shut with that ask in view: it holds
  assert.equal(page.needGroupOpen(after[0], shutWhileNow), false)
  assert.deepEqual(Object.keys(page.needChoicesKept(shutWhileNow, after, b)), ['d'])
})

test('needs you: an open group flashes its new item only; a redraw keeps focus on a toggle or an item', () => {
  const source = require('node:fs').readFileSync(require('node:path').join(__dirname, '..', '..', 'coordinator',
    'dashboard', 'app.js'), 'utf8')
  assert.match(source, /\$\{!open && group\.needs\.some\(n => arrived\.has\(needKey\(n\)\)\) \? '\.arrived' : ''\}/)
  assert.match(source, /keepFocus\(document, \(\) => byId\('needs-rows'\), \(\) => renderNeeds\(board, needs, arrived\)\)/)
  assert.match(source, /'data-focus': `need:\$\{needKey\(n\)\}`/)
  assert.match(source, /'data-focus': `group:\$\{group\.key\}`/)
})

test('needs you: an unchecked session waiting may be waiting: kept, never marked now', () => {
  const [n] = page.needsOf(board([session({ name: 'u', id: 'u', unverified: true, state: 'waiting', waitingFor: 'permission' })]))
  assert.equal(n.now, false)
  assert.equal(n.question, 'May be waiting for permission (its process could not be checked).')
  assert.equal(page.needCount([n, n]), '2 waiting')
})

test('an unchecked session is its own kind: never busy in the counts, the graph or the order', () => {
  const b = board([session({ name: 'u', id: 'u', unverified: true, isBusy: true, state: 'busy' }), session({ name: 'e', id: 'e' })])
  assert.equal(page.kindOf(b.sessions[0]), 'unknown')
  assert.deepEqual(page.counts(b), { busy: 0, cleared: 0, queued: 0, empty: 1, unknown: 1 })
  assert.deepEqual(page.readoutWords(b, 0), ['1 no tasks', '1 unknown'])
  assert.notEqual(page.heightOf(b.sessions[0], b), page.heightOf(session({ isBusy: true }), b))
  assert.deepEqual(page.sorted(b).map(s => s.name), ['e', 'u'])
})

test('needs you leaves out a coordinator that is not running, and a quiet board is empty', () => {
  assert.deepEqual(page.needsOf(board([session()], coordinator({ running: false, stuck: 'old' }))), [])
  assert.deepEqual(page.needsOf(board([session()], null)), [])
})

// Robin 2026-10-14: idle was three things; the one with nothing to do is a session he may have neglected.
test('kindOf: working, granted but idle, tasks queued but not granted, no tasks at all', () => {
  const b = board([])
  const granted = { left: 2, count: 3, tasks: '', grantedAt: NOW_ISO() }
  assert.equal(page.kindOf(session({ isBusy: true, state: 'busy', idleMinutes: null }), b), 'busy')
  assert.equal(page.kindOf(session({ cleared: granted }), b), 'cleared')
  assert.equal(page.kindOf(session({ status: status({ next: ['wire the HUD'] }) }), b), 'queued')
  assert.equal(page.kindOf(session({ open: [{ from: 'ships', job: 'a handover' }] }), b), 'queued')
  assert.equal(page.kindOf(session({ waitsOn: { name: 'ships', job: 'an answer' } }), b), 'queued')
  assert.equal(page.kindOf(session({ state: 'waiting', waitingFor: 'permission' }), b), 'queued') // its task waits on you
  assert.equal(page.kindOf(session({ status: status({ stuck: 'which map?' }) }), b), 'queued')
  assert.equal(page.kindOf(session({ cleared: { ...granted, left: 0 } }), b), 'empty') // a used-up grant is no task
  assert.equal(page.kindOf(session({ status: status({ doing: 'Done: the HUD' }) }), b), 'empty') // done is not a task
  assert.equal(page.kindOf(session({ idleMinutes: 9999 }), b), 'empty')
})

test('asleep: idle six hours or more, whatever its kind; drawn as a short row', () => {
  const b = board([])
  assert.equal(page.asleep(session({ idleMinutes: 359 }), b), false)
  assert.equal(page.asleep(session({ idleMinutes: 360 }), b), true)
  assert.equal(page.asleep(session({ isBusy: true, idleMinutes: null }), b), false)
})

test('the readout counts each kind, so a session with nothing to do is never hidden among the idle', () => {
  const b = board([
    session({ name: 'work', id: 'w', isBusy: true, state: 'busy', idleMinutes: null }),
    session({ name: 'held', id: 'h', cleared: { left: 1, count: 1, tasks: '', grantedAt: NOW_ISO() } }),
    session({ name: 'next', id: 'n', status: status({ next: ['x'] }) }),
    session({ name: 'none1', id: 'e1' }),
    session({ name: 'none2', id: 'e2' }),
  ])
  assert.deepEqual(page.counts(b), { busy: 1, cleared: 1, queued: 1, empty: 2, unknown: 0 })
})

test('the graph: busy is full, idle falls with time over three days to a floor of a quarter (j382)', () => {
  const b = board([])
  const h = over => page.heightOf(session(over), b)
  assert.equal(h({ isBusy: true }), 100)
  assert.equal(h({ idleMinutes: 0 }), 94)
  assert.ok(h({ idleMinutes: 1 }) > h({ idleMinutes: 60 }))
  assert.ok(h({ idleMinutes: 60 }) > h({ idleMinutes: 1440 }))
  assert.ok(h({ idleMinutes: 1440 }) > h({ idleMinutes: 2 * 1440 }), 'a day apart still differs')
  assert.equal(h({ idleMinutes: 3 * 1440 }), 25)
  assert.equal(h({ idleMinutes: 99999 }), 25)
  assert.equal(h({ idleMinutes: 99999, status: status({ stuck: 'q' }) }), 25)
  assert.equal(h({ idleMinutes: null }), 25)
  assert.equal(h({ idleMinutes: null, status: status({ stuck: 'q' }) }), 40)
})

test('sorted: busy, needs you, granted, queued, then no tasks; each by idle time', () => {
  const b = board([
    session({ name: 'old', id: 'o', idleMinutes: 900 }),
    session({ name: 'new', id: 'n', idleMinutes: 2 }),
    session({ name: 'next', id: 'x', idleMinutes: 700, status: status({ next: ['x'] }) }),
    session({ name: 'held', id: 'h', idleMinutes: 50, cleared: { left: 1, count: 1, tasks: '', grantedAt: NOW_ISO() } }),
    session({ name: 'asks', id: 'a', idleMinutes: 400, state: 'waiting' }),
    session({ name: 'work', id: 'w', isBusy: true, state: 'busy', idleMinutes: null }),
  ])
  assert.deepEqual(page.sorted(b).map(s => s.name), ['work', 'asks', 'held', 'next', 'new', 'old'])
})

test('changedIds: sessions whose state, work or clearance moved since the last data, and new ones; none at first', () => {
  const before = board([
    session({ id: 'same' }),
    session({ id: 'woke', state: 'idle' }),
    session({ id: 'note', status: status({ doing: 'a' }) }),
  ])
  const after = board([
    session({ id: 'same', idleMinutes: 50 }),
    session({ id: 'woke', state: 'busy', isBusy: true, idleMinutes: null }),
    session({ id: 'note', status: status({ doing: 'b' }) }),
    session({ id: 'new' }),
  ])
  assert.deepEqual([...page.changedIds(null, page.signatures(after))], [])
  assert.deepEqual([...page.changedIds(page.signatures(before), page.signatures(after))].sort(), ['new', 'note', 'woke'])
})

test('merge: new data replaces old; a failed read keeps the last board with its error; a repeat or junk is ignored', () => {
  const first = { board: board([session()]), error: null, mod: { writtenAt: 'a' } }
  assert.equal(page.merge(null, first), first)
  const failed = { board: null, error: 'Could not read the records.', mod: { writtenAt: 'b' } }
  const kept = page.merge(first, failed)
  assert.equal(kept.board, first.board)
  assert.equal(kept.error, 'Could not read the records.')
  assert.equal(page.merge(first, { ...first }), null)
  assert.equal(page.merge(first, { board: null }), null)
  assert.equal(page.merge(first, undefined), null)
})

test('staleness: flagged only after two missed writes and half a minute of slack, from the times the mod gave', () => {
  const written = Date.parse('2026-10-14T01:00:00Z')
  const mod = { writtenAt: new Date(written).toISOString(), nextTickAt: new Date(written + 2 * 60_000).toISOString() }
  assert.deepEqual(page.staleness(mod, written + 4 * 60_000 + 29_000), { stale: false, minutes: 4 })
  assert.deepEqual(page.staleness(mod, written + 4 * 60_000 + 31_000), { stale: true, minutes: 4 })
  assert.deepEqual(page.staleness(mod, written + 11 * 60_000), { stale: true, minutes: 11 })
  // No next write named, or a nonsense one: five minutes, as before.
  assert.equal(page.staleness({ writtenAt: mod.writtenAt, nextTickAt: null }, written + 4 * 60_000 + 59_000).stale, false)
  assert.equal(page.staleness({ writtenAt: mod.writtenAt, nextTickAt: null }, written + 5 * 60_000 + 1_000).stale, true)
  assert.equal(page.staleness({ writtenAt: mod.writtenAt, nextTickAt: mod.writtenAt }, written + 5 * 60_000 + 1_000).stale, true)
  assert.deepEqual(page.staleness(null, written), { stale: true, minutes: null })
})

test("the coordinator's queued work counts as work for its session", () => {
  const queued = [{ id: 7, job: 'Sights', queued: NOW_ISO() }]
  const b = board([session({ name: 'guns', id: 'g', queued }), session({ name: 'ships', id: 's' })])
  assert.equal(page.kindOf(b.sessions[0]), 'queued')
  assert.equal(page.kindOf(b.sessions[1]), 'empty')
})

// ---- Stage B: the header, the controls, the usage budget ----------------------------------------------------------

const DAY_MS = 24 * 3600_000
const T = Date.parse('2026-10-14T12:00:00Z')

test("pace: the week's use against the share of its window gone, on a seven-day week", () => {
  const at = days => new Date(T + days * DAY_MS).toISOString()
  assert.deepEqual(page.pace({ percentUsed: 40, resetsAt: at(3.5) }, T), { used: 40, gone: 50, by: 10, over: false, days: 7 })
  assert.deepEqual(page.pace({ percentUsed: 60, resetsAt: at(3.5) }, T), { used: 60, gone: 50, by: 10, over: true, days: 7 })
  assert.deepEqual(page.pace({ percentUsed: 1, resetsAt: at(7) }, T), { used: 1, gone: 0, by: 1, over: true, days: 7 })
  assert.deepEqual(page.pace({ percentUsed: 30, resetsAt: at(-1) }, T), { used: 30, gone: 100, by: 70, over: false, days: 7 })
  assert.deepEqual(page.pace({ percentUsed: 30, resetsAt: null }, T), { used: 30, gone: null, by: null, over: false, days: 7 })
  assert.equal(page.pace(null, T), null)
})

test('pace on a five-day week counts Monday-Friday time only: a fifth a weekday, still at the weekend (Robin 2026-10-14)', () => {
  // Local times: the window runs Tuesday 13 Oct 22:00 to Tuesday 20 Oct 22:00.
  const local = (d, hour) => new Date(2026, 9, d, hour).getTime()
  const week = { percentUsed: 42, resetsAt: new Date(local(20, 22)).toISOString() }
  const gone = (now, days) => page.pace(week, now, days).gone
  assert.equal(gone(local(14, 23), 5), 21) // 25 weekday hours of 120
  assert.equal(gone(local(14, 23), 7), 15) // 25 hours of 168
  assert.equal(gone(local(17, 12), 5), 62) // Saturday: 74 weekday hours
  assert.equal(gone(local(18, 20), 5), 62) // Sunday evening: no further
  assert.equal(gone(local(19, 6), 5), 67) // Monday 06:00: 80 hours
  assert.equal(gone(local(21, 9), 5), 100) // past the reset
  assert.equal(gone(local(14, 23), 0), 15) // budget off: the whole window
  assert.equal(page.pace(week, local(14, 23), 5).days, 5)
  assert.equal(page.pace(week, local(14, 23), 0).days, 7)
  // A window that starts on a Saturday: nothing gone until Monday.
  const fromSaturday = { percentUsed: 5, resetsAt: new Date(local(24, 10)).toISOString() }
  assert.equal(page.pace(fromSaturday, local(18, 10), 5).gone, 0)
  assert.equal(page.pace(fromSaturday, local(19, 12), 5).gone, 10)
})

test('the work week: what the side bar asked for, else the budget; seven when the board has no budget', () => {
  assert.equal(page.weekDaysOf({ budget: { weekDays: 5 } }, {}), 5)
  assert.equal(page.weekDaysOf({ budget: { weekDays: 5 } }, { weekDays: 7 }), 7)
  assert.equal(page.weekDaysOf({ budget: { weekDays: 0 } }, {}), 0)
  assert.equal(page.weekDaysOf({}, {}), 7)
  assert.equal(page.weekDaysOf(null, {}), 7)
})

test('the day line: open since, paused until with its reason, or no day open; no mode word', () => {
  const since = '2026-10-14T07:00:00Z'
  const open = page.dayLine({ open: true, mode: 'auto', since, closed: null }, T)
  assert.match(open.text, /^Day open since \d\d:\d\d \(5 h\)$/)
  assert.equal(open.warn, false)
  const paused = page.dayLine({ open: true, since, pausedUntil: '2026-10-14T23:00:00Z', pauseReason: 'the budget' }, T)
  assert.match(paused.text, /^Paused until \d\d:\d\d: the budget$/)
  assert.equal(paused.warn, true)
  const lapsed = page.dayLine({ open: true, since, pausedUntil: '2026-10-14T11:00:00Z', pauseReason: 'old' }, T)
  assert.match(lapsed.text, /^Day open since/)
  assert.deepEqual(page.dayLine(null, T), { text: 'No day open', warn: false })
  assert.match(page.dayLine({ open: false, since, closed: '2026-10-14T11:00:00Z' }, T).text, /^No day open \(closed \d\d:\d\d\)$/)
})

test('the day mode shows remote after the mode, or alone with no day open (j631)', () => {
  const open = { open: true, mode: 'auto' }
  assert.match(page.dayModeText({ ...board([]), day: open, remote: true }, 'auto'), /^Day mode: autonomous · remote$/)
  assert.equal(page.dayModeText({ ...board([]), day: open }, 'normal'), 'Day mode: manual')
  assert.equal(page.dayModeText({ ...board([]), day: null, remote: true }, 'auto'), 'Remote: on')
  assert.equal(page.dayModeText({ ...board([]), day: null }, 'auto'), '')
  assert.equal(page.remoteMark({ remote: true }), ' · remote')
  assert.equal(page.remoteMark({}), '')
  assert.match(page.remoteMark({ remote: true, awayAgain: RELAYED_AT }), /^ · remote, away again since \w{3} \d\d:\d\d$/)
})

test('the coordinator line shows only when something is wrong with the coordinator', () => {
  assert.equal(page.coordinatorLine(board([], coordinator())), null)
  assert.equal(page.coordinatorLine(board([], coordinator({ state: 'busy' }))), null)
  assert.deepEqual(page.coordinatorLine(board([], coordinator({ running: false }))), { text: 'Coordinator not running', warn: true })
  assert.deepEqual(page.coordinatorLine(board([], null)), { text: 'No coordinator is set up in this project.', warn: false })
})

test("today's use against its budget, the budget off, or nothing in data from before the budget", () => {
  const budget = over => ({ weekDays: 5, date: '2026-10-14', used: 12.5, last: 40, resetsAt: null, at: null, budget: 20, usedToday: 12.5, ...over })
  assert.deepEqual(page.today(budget()), { text: "0.6 days' worth used", fraction: 0.625, over: false })
  assert.deepEqual(page.today(budget({ usedToday: 22 })), { text: "1.1 days' worth used", fraction: 1, over: true })
  assert.deepEqual(page.today(budget({ weekDays: 0, budget: null, usedToday: 3 })), { text: '3%, budget off', fraction: null, over: false })
  assert.equal(page.today(undefined), null)
})

test('a control step: the limit 1-20, the total 1 or more, and no total set to what started plus five', () => {
  assert.equal(page.stepped('atOnce', 3, 1), 4)
  assert.equal(page.stepped('atOnce', 1, -1), null) // at the edge: no request
  assert.equal(page.stepped('atOnce', 20, 1), null)
  assert.equal(page.stepped('total', 12, -1), 11)
  assert.equal(page.stepped('total', 1, -1), null)
  // j159: the CLI sets any total of 1 or more (seen: 245); the side bar steps on from it, no ceiling of its own
  assert.equal(page.stepped('total', 245, 1), 246)
  assert.equal(page.stepped('total', 245, -1), 244)
  assert.equal(page.stepped('total', null, 0, 7), 12)
  assert.equal(page.stepped('total', null, 0, 241), 246)
})

test("the requests' results show for a minute after the mod applied them", () => {
  const at = s => new Date(T - s * 1000).toISOString()
  const results = [{ id: 'a', ok: true, said: 'Day set.', at: at(90) }, { id: 'b', ok: false, said: 'expired', at: at(30) }]
  assert.deepEqual(page.recentResults(results, T).map(r => r.id), ['b'])
  assert.deepEqual(page.recentResults(undefined, T), [])
})

test("usageAsOf: the usage figures' age, the freshest any session read", () => {
  assert.equal(page.usageAsOf(null), 'read before the mod loaded')
  assert.match(page.usageAsOf(new Date().toISOString()), /^as of \d\d:\d\d$/)
})

// ---- Spaces (spec 2026-10-14-spaces-design §3) --------------------------------------------------------------------

const spaced = (sessions, spaces, notRunning = []) => ({ ...board(sessions), spaces, notRunning })
const space = (name, members = []) => ({ name, purpose: `${name} things.`, sessions: members, folders: [] })

test('spaceGroups: null without spaces, so the kind groups and the Not running list stand', () => {
  assert.equal(page.spaceGroups(board([session()])), null)
  assert.equal(page.spaceGroups(spaced([session()], [])), null)
  assert.equal(page.spaceGroups(null), null)
})

test('spaceGroups: the agreement order, No space last, empty groups dropped, needs counted', () => {
  const b = spaced([
    session({ name: 'ships', id: 's', space: 'Game', state: 'waiting', waitingFor: 'permission' }),
    session({ name: 'guns', id: 'g', space: 'Game' }),
    session({ name: 'sound', id: 'n', space: null }),
  ], [space('World'), space('Game'), space('Tools')])
  const inGame = page.sorted(b).filter(s => s.space === 'Game').map(s => s.name)
  assert.deepEqual(page.spaceGroups(b).map(g => [g.name, g.running.map(s => s.name), g.needs]),
    [['Game', inGame, 1], ['No space', ['sound'], 0]])
})

test('spaceGroups: a closed session sits in its space, one in none under No space', () => {
  const b = spaced([session({ space: 'Game' })], [space('Game'), space('World')], [
    { name: 'UI', id: 'u', open: 1, queued: 0, doing: null, space: 'World' },
    { name: 'old', id: 'o', open: 0, queued: 1, doing: null, space: null },
  ])
  assert.deepEqual(page.spaceGroups(b).map(g => [g.name, g.running.length, g.gone.map(x => x.name)]),
    [['Game', 1, []], ['World', 0, ['UI']], ['No space', 0, ['old']]])
})

test('spaceGroups: a session naming a space the list no longer has goes under No space, never dropped', () => {
  const b = spaced([session({ name: 'guns', space: 'Gone' }), session({ name: 'ships', id: 's', space: 'Game' })],
    [space('Game')])
  assert.deepEqual(page.spaceGroups(b).map(g => [g.name, g.running.map(s => s.name)]),
    [['Game', ['ships']], ['No space', ['guns']]])
})

test("needs you: items carry their session's space, asks included; the coordinator's carry none", () => {
  const at = new Date().toISOString()
  const b = spaced([session({ name: 'ships', id: 's', space: 'Game', state: 'waiting',
    asks: [{ id: 1, run: 'git push', why: 'push', at }] })], [space('Game')])
  b.coordinator = coordinator({ stuck: 'which plan?', asks: [{ id: 2, run: 'git gc', why: 'disk', at }] })
  assert.deepEqual(page.needsOf(b).map(n => [n.name, n.question, n.space]), [
    ['ships', 'Waiting for your answer in its window.', 'Game'], ['coordinator', 'which plan?', null],
    ['coordinator', 'disk', null], ['ships', 'push', 'Game']])
})

test("the needs list's space tag has a class of its own, not the space group's (final review I1)", () => {
  // A bare `.space` rule also styled every `div.group.space`: the groups sat indented and muted.
  const fs = require('node:fs')
  const path = require('node:path')
  const folder = path.join(__dirname, '..', '..', 'coordinator', 'dashboard')
  assert.match(fs.readFileSync(path.join(folder, 'app.js'), 'utf8'), /h\('span\.space-tag'/)
  assert.doesNotMatch(fs.readFileSync(path.join(folder, 'style.css'), 'utf8'), /^\.space\s*\{/m)
})

test('boardView: by activity unless the viewer chose space and the board has spaces (Robin, 2026-10-14)', () => {
  // The space groups split the list in a way Robin found harder to read: activity is the default, space a choice.
  const b = spaced([session({ space: 'Game' })], [space('Game', ['a'])])
  assert.equal(page.boardView(b, undefined), 'activity')
  assert.equal(page.boardView(b, 'activity'), 'activity')
  assert.equal(page.boardView(b, 'space'), 'space')
  assert.equal(page.boardView(b, 'nonsense'), 'activity')
  assert.equal(page.boardView(board([session()]), 'space'), 'activity')
  assert.equal(page.boardView(null, 'space'), 'activity')
})

test('by activity, a session row carries its space as a tag; the view switch is drawn only with spaces', () => {
  const source = require('node:fs').readFileSync(require('node:path').join(__dirname, '..', '..', 'coordinator',
    'dashboard', 'app.js'), 'utf8')
  assert.match(source, /if \(showSpace && s\.space\) meta\.push\(h\('span\.space-tag', \{\}, s\.space\)\)/)
  assert.match(source, /h\('div\.view-switch'/)
})

test('foldKey: one key per project and space', () => {
  const b = board([])
  assert.equal(page.foldKey(b, 'Game'), 'C:/Dev/Acme|Game')
  assert.notEqual(page.foldKey({ ...b, project: 'C:/Work' }, 'Game'), page.foldKey(b, 'Game'))
})

// ---- Board truth (2026-10-14) ----------------------------------------------------------------------------------------

test('needs you: only a stuck line the user must answer; a line from before kinds is theirs', () => {
  const b = board([
    session({ name: 'flight', id: 'f', status: status({ stuck: 'which map?', stuckKind: 'user' }) }),
    session({ name: 'ships', id: 's', status: status({ stuck: 'the gun mounts', stuckKind: 'session', stuckOn: 'guns' }) }),
    session({ name: 'sound', id: 'o', status: status({ stuck: 'the gates are red', stuckKind: 'blocked' }) }),
    session({ name: 'old', id: 'x', status: status({ stuck: 'an old line' }) }),
  ], coordinator({ stuck: 'waiting on guns', stuckKind: 'session' }))
  assert.deepEqual(page.needsOf(b).map(n => n.name), ['flight', 'old'])
  assert.equal(page.needsYou(b.sessions[1]), false)
  assert.equal(page.kindOf(b.sessions[2]), 'queued') // stuck on something: it holds a task
})

test("a stuck line's label says who can unstick it", () => {
  assert.equal(page.stuckLabel(status({ stuck: 'q', stuckKind: 'user' })), 'Stuck: ')
  assert.equal(page.stuckLabel(status({ stuck: 'q' })), 'Stuck: ')
  assert.equal(page.stuckLabel(status({ stuck: 'q', stuckKind: 'session', stuckOn: 'guns' })), 'Waiting on guns: ')
  assert.equal(page.stuckLabel(status({ stuck: 'q', stuckKind: 'blocked' })), 'Blocked: ')
})

test("a status line's age: amber when the session worked past it, muted from two hours", () => {
  const b = board([])
  assert.deepEqual(page.statusAge(status({ ageMinutes: 45, stale: true }), b), { text: 'status 45 min old: may be out of date', warn: true })
  assert.equal(page.statusAge(status({ ageMinutes: 45 }), b), null)
  assert.deepEqual(page.statusAge(status({ ageMinutes: 130 }), b), { text: 'status 2 h 10 min old', warn: false })
  assert.equal(page.statusAge(null, b), null)
})

test('the week line: what is used, and where an even pace would stand by now (Robin 2026-10-14)', () => {
  assert.equal(page.paceText({ used: 39, gone: 15, by: 24, over: true, days: 7 }), '39% used; 1.7 days ahead of even pace')
  assert.equal(page.paceText({ used: 42, gone: 22, by: 20, over: true, days: 5 }), '42% used; 1.0 days ahead of even pace')
  assert.equal(page.paceText({ used: 30, gone: null, by: null, over: false, days: 5 }), '30% used')
})

// j497 D4/D6: the week line's tail names the week, the accounts counted and the advice.
test('weekSuffix: the week, the accounts counted, a switch advised', () => {
  const pace = (gone, days) => ({ used: 30, gone, by: null, over: false, days })
  assert.equal(page.weekSuffix(pace(20, 7), 2, true), ' (7 days, 2 accounts, switch advised)')
  assert.equal(page.weekSuffix(pace(20, 5), 0, false), ' (Mon–Fri)')
  assert.equal(page.weekSuffix(pace(null, 7), 0, false), '')
  assert.equal(page.weekSuffix(pace(null, 7), 2, false), ' (2 accounts)')
})

test('empty Claude tabs: one quiet line with the oldest time; none in older data', () => {
  const at = new Date(2026, 9, 13, 23, 38).toISOString()
  const later = new Date(2026, 9, 14, 8, 5).toISOString()
  const tab = (id, openedAt) => ({ id, shortId: id.slice(0, 8), openedAt })
  assert.equal(page.emptyTabsLine({}), null)
  assert.equal(page.emptyTabsLine({ emptyTabs: [] }), null)
  assert.equal(page.emptyTabsLine({ emptyTabs: [tab('709cc87f-1', at)] }),
    '1 empty Claude tab (nothing typed since 13 Oct 23:38): use or close it in VS Code')
  assert.equal(page.emptyTabsLine({ emptyTabs: [tab('b', later), tab('a', at)] }),
    '2 empty Claude tabs (nothing typed, the oldest since 13 Oct 23:38): use or close them in VS Code')
  assert.equal(page.emptyTabsLine({ emptyTabs: [tab('a', null)] }), '1 empty Claude tab (nothing typed yet): use or close it in VS Code')
})

test("a stuck kind the page does not know (a newer sessions.py) is the user's (final review)", () => {
  const b = board([session({ name: 'ships', id: 's', status: status({ stuck: 'which hull?', stuckKind: 'later' }) })],
    coordinator({ stuck: 'which day?', stuckKind: 'later' }))
  assert.deepEqual(page.needsOf(b).map(n => n.name), ['coordinator', 'ships'])
  assert.equal(page.stuckKind(status({ stuck: 'q', stuckKind: 'later' })), 'user')
  assert.equal(page.stuckKind(status({ stuck: '', stuckKind: 'session' })), '')
})

test("the wait line is left out only when the stuck line says that wait, whatever the waited-on session's name now", () => {
  const stuck = status({ stuck: 'the gun mounts', stuckKind: 'session', stuckOn: 'guns (renamed)' })
  assert.equal(page.waitSaidByStuck(stuck, { name: 'guns', job: 'the gun mounts' }), true)
  assert.equal(page.waitSaidByStuck(stuck, { name: 'guns', job: 'the ammo counter' }), false)
  assert.equal(page.waitSaidByStuck(status({ stuck: 'the gun mounts', stuckKind: 'user' }), { name: 'guns', job: 'the gun mounts' }), false)
  assert.equal(page.waitSaidByStuck(null, { name: 'guns', job: 'x' }), false)
})

test('term stands by a session wherever its name appears, only while it runs (Robin 2026-10-14)', () => {
  const b = { ...board([session({ name: 'flight', id: 'f' })]), notRunning: [{ name: 'ui', id: 'u' }] }
  assert.equal(page.termTarget(b, 'f').name, 'flight')
  assert.equal(page.termTarget(b, 'u'), null)
  assert.equal(page.termTarget(b, null), null)
  assert.equal(page.termTarget(null, 'f'), null)
})

test('term stands by the running coordinator too, on its row in Sessions (j363)', () => {
  assert.deepEqual(page.termTarget(board([], coordinator()), 'co'), { id: 'co', name: 'coordinator' })
  assert.equal(page.termTarget(board([], coordinator({ running: false })), 'co'), null)
  // Outside Claude: its row says who, in what tool and when it was last seen, and offers nothing to click.
  const { side } = sideBarPage()
  const id = 'codex-0a1b2c3d', name = `${id} (planning, Codex)`
  const drawn = over => {
    const b = roleWorld()
    b.coordinator = coordinator({ id, name, state: null, harness: 'codex', lastSeen: '2026-12-23T10:05:00Z', ...over })
    b.roles[0] = roleOf('coordinator', id, [roleMember(id, 'codex', { row: 'chat-9' })])
    b.roles[2].members.pop()
    b.chats = b.chats.filter(c => c.row !== 'co').map(c => (c.row === 'chat-9' ? { ...c, role: 'coordinator', holder: true, member: id } : c))
    const { coordinator: role } = side.roleBoard(b)
    let group
    withDom(fakeDom([]), () => { group = side.roleGroup(role, b, new Set(), false, '') })
    return { b, role, group, buttons: nodesIn(group, n => n.tag === 'button').length }
  }
  const live = drawn()
  assert.deepEqual(live.role.chats.map(c => [c.kind, c.chat.tool]), [['coordinator', 'codex']]) // drawn once
  assert.deepEqual([live.role.members, live.role.first], [[], null])
  assert.equal(live.buttons, 0)
  live.b.codexSessions = [outsideRow(id), outsideRow('codex-0e0e0e0e')]
  assert.equal(side.codexEntries(live.b, '').length, 1) // it has the coordinator's row
  assert.ok(live.group.textContent.includes(name))
  assert.match(live.group.textContent, /last seen \d+ Dec \d\d:\d\d/)
  assert.equal(side.termTarget(live.b, id), null)
  assert.equal(side.coordinatorBar(live.b), null)
  assert.equal(side.coordinatorLine(live.b), null)
  assert.ok(drawn({ lastSeen: null }).group.textContent.includes('never seen'))
  const left = drawn({ running: false })
  assert.equal(left.buttons, 0)
  assert.ok(left.group.textContent.includes('its chat has left') && !left.group.textContent.includes('not running'))
  assert.deepEqual(side.coordinatorLine(left.b), { text: "The coordinator's chat has left", warn: true })
  assert.ok(nodesIn(drawn({ harness: undefined }).group, n => n.tag === 'button').length > 0) // the check can fail
})

test('the coordinator has a row of its own in Sessions, with its state; none without one or filtered out (j363)', () => {
  assert.deepEqual(page.coordinatorEntry(board([], coordinator())), { id: 'co', name: 'coordinator', state: { text: 'idle', tone: '' } })
  assert.deepEqual(page.coordinatorEntry(board([], coordinator({ state: 'busy' }))).state, { text: 'busy', tone: 'on' })
  assert.deepEqual(page.coordinatorEntry(board([], coordinator({ state: 'waiting' }))).state, { text: 'waiting for you', tone: 'warn' })
  assert.deepEqual(page.coordinatorEntry(board([], coordinator({ running: false }))).state, { text: 'not running', tone: 'warn' })
  assert.equal(page.coordinatorEntry(board([])), null)
  assert.equal(page.coordinatorEntry(null), null)
  assert.equal(page.coordinatorEntry(board([], coordinator()), 'guns'), null)
  assert.equal(page.coordinatorEntry(board([], coordinator({ name: 'acme-e9' })), 'COORD').name, 'acme-e9')
})

test("the coordinator's row counts toward nothing: the readout and the groups are the sessions' alone (j363)", () => {
  const b = board([session()], coordinator({ state: 'busy' }))
  assert.deepEqual(page.counts(b), { busy: 0, cleared: 0, queued: 0, empty: 1, unknown: 0 })
  assert.deepEqual(page.sorted(b).map(s => s.id), ['guns-id'])
})


const aJob = over => ({ id: 1, handle: `j${(over && over.id) ?? 1}`, title: 'Fit the gun', text: '', owner: { id: 'guns-id', name: 'guns' },
  stage: 'intake', stageAt: NOW_ISO(), createdAt: NOW_ISO(), plan: null, origin: 'request', from: null, current: false,
  setAside: null, closedAt: null, closedHow: null, closedToday: false, waiting: null, history: [], ...over })
const ago = minutes => new Date(Date.now() - minutes * 60_000).toISOString()
const withJobs = (b, jobs) => ({ ...b, jobs })

test('jobs by stage: furthest stage first, done today last, empty groups hidden; current first, then longest in stage', () => {
  const b = withJobs(board([session()]), [
    aJob({ id: 1, stage: 'build', stageAt: ago(5) }),
    aJob({ id: 2, stage: 'build', stageAt: ago(50) }),
    aJob({ id: 3, stage: 'build', stageAt: ago(1), current: true }),
    aJob({ id: 4, stage: 'gates' }),
    aJob({ id: 5, stage: 'intake' }),
    aJob({ id: 6, stage: 'done', closedAt: ago(10), closedHow: 'done', closedToday: true }),
    aJob({ id: 7, stage: 'plan', closedAt: ago(10), closedHow: 'dropped', closedToday: true }),
  ])
  assert.deepEqual(page.jobsByStage(b).map(g => [g.stage, g.jobs.map(j => j.id)]),
    [['gates', [4]], ['build', [3, 2, 1]], ['intake', [5]], ['done', [6]]])
  // intake drawn folded (R40); done today too (the user 2026-11-12: it took the space)
  assert.deepEqual(page.jobsByStage(b).map(g => g.folded), [false, false, true, true])
})

test('an unknown stage: its own group after intake, never dropped', () => {
  const b = withJobs(board([session()]), [aJob({ id: 1, stage: 'deploy' }), aJob({ id: 2, stage: 'intake' })])
  assert.deepEqual(page.jobsByStage(b).map(g => g.stage), ['intake', 'deploy'])
})

test('jobs by session (j165): fewest open tasks first, ties in the old order (coordinator, Sessions order, owners not running), none open last; each split current, set aside, intake', () => {
  const b = withJobs(board([
    session({ name: 'guns', id: 'g', idleMinutes: 30 }),
    session({ name: 'ships', id: 's', isBusy: true, state: 'busy', idleMinutes: null,
      cleared: { left: 2, count: 3, tasks: 'x', grantedAt: NOW_ISO() } }),
  ], coordinator()), [
    aJob({ id: 1, owner: { id: 'g', name: 'guns' }, current: true, stage: 'build' }),
    aJob({ id: 2, owner: { id: 'g', name: 'guns' }, setAside: ago(5), stage: 'plan' }),
    aJob({ id: 3, owner: { id: 'g', name: 'guns' }, stage: 'build' }), // re-queued: not current, not set aside
    aJob({ id: 4, owner: { id: 'g', name: 'guns' } }),
    aJob({ id: 5, owner: { id: 'gone', name: 'old' } }),
    aJob({ id: 6, owner: { id: 's', name: 'ships' }, closedAt: ago(3), closedHow: 'done', closedToday: true, stage: 'done' }),
    aJob({ id: 7, owner: { id: 'co', name: 'coordinator' }, current: true }),
  ])
  const groups = page.jobsBySession(b)
  // open: coordinator 1, guns 4, old 1, ships 0 (done today only)
  assert.deepEqual(groups.map(g => g.name), ['coordinator', 'old', 'guns', 'ships'])
  const guns = groups[2]
  assert.deepEqual([guns.current, guns.aside, guns.intake].map(list => list.map(j => j.id)), [[1], [2, 3], [4]])
  assert.deepEqual(groups[3].done.map(j => j.id), [6])
  assert.equal(groups[3].cleared.left, 2)
  assert.equal(groups[1].cleared, null)
})

test('jobs by session (j165): open count ascending, a session with none open at the bottom, ties stable, done tasks not counted', () => {
  const mine = (id, name, n, first) => Array.from({ length: n }, (_, i) => aJob({ id: first + i, owner: { id, name } }))
  const done = (id, name, first, n) => Array.from({ length: n }, (_, i) => aJob({ id: first + i, owner: { id, name },
    closedAt: ago(3), closedHow: 'done', closedToday: true, stage: 'done' }))
  const b = withJobs(board([session({ name: 'a', id: 'a' }), session({ name: 'b', id: 'b' }), session({ name: 'c', id: 'c' }),
    session({ name: 'd', id: 'd' }), session({ name: 'e', id: 'e' })]), [
    ...mine('a', 'a', 3, 10), ...mine('b', 'b', 1, 20), ...done('b', 'b', 25, 5), // done tasks do not raise b's count
    ...done('c', 'c', 30, 2), // none open
    ...mine('d', 'd', 1, 40), ...mine('e', 'e', 2, 50)])
  assert.deepEqual(page.jobsBySession(b).map(g => g.name), ['b', 'd', 'e', 'a', 'c'])
  assert.deepEqual(page.jobsBySession(b).map(g => g.current.length + g.folded.length), [1, 1, 2, 3, 0])
})

test('stage dots: filled to the stage, the stage marked; done fills all; an unknown stage fills none', () => {
  assert.deepEqual(page.stageDots('build').map(d => [d.name, d.filled, d.now]), [
    ['intake', true, false], ['spec', true, false], ['plan', true, false], ['build', true, true],
    ['review', false, false], ['gates', false, false], ['done', false, false]])
  assert.ok(page.stageDots('done').every(d => d.filled))
  assert.ok(page.stageDots('deploy').every(d => !d.filled && !d.now))
})

test('progress: the stage, with the plan done of total, ? when the total is unknown', () => {
  assert.equal(page.jobProgress(aJob({ stage: 'build' })), 'build')
  assert.equal(page.jobProgress(aJob({ stage: 'build', plan: { file: 'p.md', task: 4, done: 3, total: 8 } })), 'build 3/8')
  assert.equal(page.jobProgress(aJob({ stage: 'review', plan: { file: 'p.md', task: 4, done: 3, total: null } })), 'review 3/?')
})

test('tags: time in stage, origin, the grant on the current job, set aside, waiting on you in amber, on a session plain', () => {
  const now = Date.now()
  const b = board([session({ name: 'guns', id: 'g', cleared: { left: 2, count: 3, tasks: 'x', grantedAt: NOW_ISO() } })])
  const text = j => page.jobTags(j, b, now).map(t => (t.warn ? `!${t.text}` : t.text))
  assert.deepEqual(text(aJob({ owner: { id: 'g', name: 'guns' }, stage: 'build', stageAt: ago(20), current: true, waiting: 'you' })),
    ['20 min in build', 'your request', 'cleared 2 of 3', '!waiting on you'])
  assert.deepEqual(text(aJob({ origin: 'handover', from: 'ships', stageAt: ago(180), setAside: ago(5), waiting: null })),
    ['3 h in intake', 'from ships', 'set aside'])
  assert.deepEqual(text(aJob({ origin: 'queued', waiting: 'ships', stageAt: ago(0) })), ['under 1 min in intake', 'queued', 'waiting on ships'])
  assert.deepEqual(text(aJob({ origin: 'log', closedAt: ago(120), closedHow: 'dropped', stageAt: ago(120) })), ['dropped 2 h ago', 'log'])
})

test('job facts: a tag beside the stage names each fact seen, a closed job too', () => {
  const b = board([session()])
  const facts = { committed: { count: 3, last: '1a2b3c4' }, pushed: { ref: 'main' }, tested: { result: 'fail', counts: '1 fail' } }
  assert.deepEqual(page.jobTags(aJob({ facts, stageAt: ago(20) }), b).map(t => t.text),
    ['20 min in intake', 'committed 3, last 1a2b3c4 · pushed main · tests fail', 'your request'])
  assert.deepEqual(page.jobTags(aJob({ facts: { committed: { count: 1, last: '1a2b3c4' } }, closedAt: ago(5), closedHow: 'done' }), b)
    .map(t => t.text), ['done 5 min ago', 'committed 1a2b3c4', 'your request'])
})

test('job facts: none seen past intake says no facts yet; at intake, or older data with no facts field, says nothing', () => {
  const b = board([session()])
  assert.deepEqual(page.jobTags(aJob({ facts: {}, stage: 'build', stageAt: ago(20) }), b).map(t => t.text),
    ['20 min in build', 'no facts yet', 'your request'])
  assert.deepEqual(page.jobTags(aJob({ facts: {}, stageAt: ago(20) }), b).map(t => t.text), ['20 min in intake', 'your request'])
  assert.deepEqual(page.jobTags(aJob({ stage: 'build', stageAt: ago(20) }), b).map(t => t.text), ['20 min in build', 'your request'])
})

test('needs you: when it was asked, or that it waits on you now', () => {
  assert.equal(page.needWhenText(false, 120), `asked ${page.span(120)} ago`)
  assert.equal(page.needWhenText(true, 120), 'waiting on you now')
  assert.equal(page.needWhenText(false, null), null)
})

test('job facts: a closed job with none says nothing (it may predate facts)', () => {
  assert.deepEqual(page.jobTags(aJob({ facts: {}, closedAt: ago(5), closedHow: 'done' }), board([session()])).map(t => t.text),
    ['done 5 min ago', 'your request'])
})

test('bad stamps: tags say ? and the order holds', () => {
  const b = board([session()])
  assert.deepEqual(page.jobTags(aJob({ stageAt: null }), b).map(t => t.text), ['? in intake', 'your request'])
  assert.deepEqual(page.jobTags(aJob({ closedAt: 'junk', closedHow: 'done' }), b).map(t => t.text), ['done ? ago', 'your request'])
  const groups = page.jobsByStage(withJobs(b, [aJob({ id: 2, stageAt: 'junk' }), aJob({ id: 1, stageAt: null })]))
  assert.deepEqual(groups[0].jobs.map(j => j.id), [1, 2])
})

test('done today is done and closed today; Earlier is the rest closed, newest first, at most 50', () => {
  const closed = (id, how, minutes, today) => aJob({ id, closedHow: how, closedAt: ago(minutes), closedToday: today, stage: how === 'done' ? 'done' : 'plan' })
  const jobs = [closed(1, 'done', 10, true), closed(2, 'dropped', 20, true), closed(3, 'merged', 30, true),
    ...Array.from({ length: 60 }, (_, n) => closed(100 + n, 'done', 2000 + n, false)), aJob({ id: 9 })]
  const b = withJobs(board([session()]), jobs)
  assert.deepEqual(page.doneToday(b).map(j => j.id), [1])
  const earlier = page.earlierJobs(b)
  assert.equal(earlier.length, 50)
  assert.deepEqual(earlier.slice(0, 3).map(j => j.id), [2, 3, 100])
})

test('needs you names the current job of the session asked, the coordinator too; a wait in its window says waiting once', () => {
  const b = withJobs(board([
    session({ name: 'flight', id: 'f', status: status({ stuck: 'which map?', ageMinutes: 5 }) }),
    session({ name: 'ships', id: 's', state: 'waiting', waitingFor: 'permission' }),
    session({ name: 'turrets', id: 't', state: 'waiting', waitingFor: 'permission' }),
  ], coordinator({ stuck: 'pick the order' })), [
    aJob({ id: 12, owner: { id: 'f', name: 'flight' }, current: true, stage: 'spec', waiting: 'you' }),
    aJob({ id: 13, owner: { id: 'f', name: 'flight' }, stage: 'plan', setAside: ago(1) }),
    aJob({ id: 14, owner: { id: 'co', name: 'coordinator' }, current: true, stage: 'build' }),
    aJob({ id: 15, owner: { id: 't', name: 'turrets' }, current: true, stage: 'build' }),
  ])
  const needs = page.needsOf(b)
  assert.deepEqual(needs.map(n => [n.name, page.needLead(n)]), [
    ['ships', ''], ['turrets', 'j15 at build: '], ['coordinator', 'j14 at build, waiting on you: '],
    ['flight', 'j12 at spec, waiting on you: ']])
})

test("a session's next tasks for its Sessions row: its own order, every one (a task starting with None too: review F2), each with its job's handle", () => {
  assert.deepEqual(page.nextOf(session({ status: status({ next: ['a', 'None of the guns fire', 'b'], nextJobs: [4, 9, 7] }) })),
    [{ text: 'a', handle: 'j4' }, { text: 'None of the guns fire', handle: 'j9' }, { text: 'b', handle: 'j7' }])
  assert.deepEqual(page.nextOf(session({ status: status({ next: ['a'] }) })), [{ text: 'a', handle: '' }])
  assert.deepEqual(page.nextOf(session()), [])
})

test('a board without jobs: no groups, no Earlier, needs carry no job', () => {
  const b = board([session({ name: 'flight', id: 'f', status: status({ stuck: 'which map?' }) })])
  assert.deepEqual([page.jobsByStage(b), page.jobsBySession(b), page.doneToday(b), page.earlierJobs(b)], [[], [], [], []])
  assert.equal(page.needsOf(b)[0].job, null)
})

test('the jobs view (j165): stage only when chosen, else session (the default); session is the left choice', () => {
  assert.equal(page.jobsViewOf('session'), 'session')
  assert.equal(page.jobsViewOf('stage'), 'stage')
  assert.equal(page.jobsViewOf(undefined), 'session')
  assert.equal(page.jobsViewOf('space'), 'session')
  const source = require('node:fs').readFileSync(require('node:path').join(__dirname, '..', '..', 'coordinator',
    'dashboard', 'app.js'), 'utf8')
  assert.match(source, /\['session', 'stage'\]\.map\(choice =>/)
})

test('a kept choice: the side bar keeps it in its state beside the other fields; a browser in storage; refused storage keeps it for the page', () => {
  let state = { folded: ['x'] }
  const vscode = { getState: () => state, setState: s => { state = s } }
  const inBar = page.keptChoice('jobsView', 'claude-board-jobs-view', { vscode, storage: () => null })
  assert.equal(inBar.read(), undefined)
  inBar.write('session')
  assert.deepEqual(state, { folded: ['x'], jobsView: 'session' })
  assert.equal(inBar.read(), 'session')
  const saved = new Map()
  const storage = { getItem: k => (saved.has(k) ? saved.get(k) : null), setItem: (k, v) => saved.set(k, v) }
  const inBrowser = page.keptChoice('jobsView', 'claude-board-jobs-view', { vscode: null, storage: () => storage })
  inBrowser.write('session')
  assert.equal(saved.get('claude-board-jobs-view'), 'session')
  assert.equal(inBrowser.read(), 'session')
  const refused = page.keptChoice('jobsView', 'k', { vscode: null, storage: () => { throw new Error('denied') } })
  refused.write('session')
  assert.equal(refused.read(), 'session')
})

test("a closed session's next tasks come from its notRunning entry, with handles", () => {
  assert.deepEqual(page.nextOf({ name: 'ui', id: 'u', next: ['Plan B', 'C'], nextJobs: [3, 5] }),
    [{ text: 'Plan B', handle: 'j3' }, { text: 'C', handle: 'j5' }])
  assert.deepEqual(page.nextOf({ name: 'ui', id: 'u' }), [])
})

test("by session, only a session's current task shows; the rest fold, set aside first, then intake (the user 2026-10-21)", () => {
  const b = withJobs(board([session({ name: 'guns', id: 'g' }), session({ name: 'ships', id: 's' })]), [
    aJob({ id: 20, owner: { id: 'g', name: 'guns' }, current: true, stage: 'build' }),
    aJob({ id: 21, owner: { id: 'g', name: 'guns' } }),
    aJob({ id: 22, owner: { id: 'g', name: 'guns' }, setAside: ago(5), stage: 'plan' }),
    aJob({ id: 30, owner: { id: 's', name: 'ships' } }),
  ])
  assert.deepEqual(page.jobsBySession(b).map(g => [g.name, g.current.map(j => j.id), g.folded.map(j => j.id)]),
    [['ships', [], [30]], ['guns', [20], [22, 21]]])
})

test('doing carries the current job handle when there is one', () => {
  assert.deepEqual(page.doingOf(status({ doing: 'Fit it', currentJob: 12 })), { text: 'Fit it', handle: 'j12' })
  assert.deepEqual(page.doingOf(status({ doing: 'Fit it' })), { text: 'Fit it', handle: '' })
  assert.equal(page.doingOf(status({ doing: '' })), null)
  assert.equal(page.doingOf(null), null)
})

test('a doing line that starts with its own handle shows it once (j435: "j435 j435 ...", "j4 j4: ...")', () => {
  const at = (doing, currentJob) => page.doingOf(status({ doing, currentJob }))
  assert.deepEqual(at('j435 sessions pane', 435), { text: 'sessions pane', handle: 'j435' })
  assert.deepEqual(at('j4: map design written', 4), { text: 'map design written', handle: 'j4' })
  assert.deepEqual(at('J366 - rates restored', 366), { text: 'rates restored', handle: 'j366' })
  assert.deepEqual(at('j43 another job', 435), { text: 'j43 another job', handle: 'j435' }, 'another handle stays')
  assert.deepEqual(at('j4350 x', 435), { text: 'j4350 x', handle: 'j435' }, 'a longer number is not the handle')
  assert.deepEqual(at('j435', 435), { text: 'j435', handle: 'j435' }, 'nothing but the handle: kept, never blank')
})

test("a job from a session's own next list says so", () => {
  assert.deepEqual(page.jobTags(aJob({ origin: 'next' }), board([])).map(t => t.text).slice(1), ['next list'])
})


// -- j92: the board page pass (Robin 2026-10-15) ---------------------------------------------------------------------

test("the day's tasks: done and running of the total, done solid and running hatched on the meter", () => {
  assert.deepEqual(page.dayTasks({ started: 11, running: 3, total: 12 }),
    { text: '8 done, 3 running of 12', done: 8 / 12, running: 3 / 12, full: false })
  assert.deepEqual(page.dayTasks({ started: 12, running: 0, total: 12 }),
    { text: '12 done, 0 running of 12', done: 1, running: 0, full: true })
  assert.deepEqual(page.dayTasks({ started: 4, running: 1, total: null }),
    { text: '3 done, 1 running, unlimited', done: null, running: null, full: false })
  assert.equal(page.dayTasks({ started: 2, total: 5 }).text, '2 done, 0 running of 5') // a board from before running
})

test("the day's total in the side bar: a number steps down, up or to unlimited; unlimited sets started plus five (j364)", () => {
  assert.deepEqual(page.totalChoices(12, 4).map(c => [c.label, c.payload]),
    [['−', { total: 11 }], ['+', { total: 13 }], ['unlimited', { total: null }]])
  assert.deepEqual(page.totalChoices(1, 0).map(c => c.payload), [null, { total: 2 }, { total: null }])
  assert.deepEqual(page.totalChoices(null, 4).map(c => [c.label, c.payload]), [['set', { total: 9 }]])
  assert.deepEqual(page.totalChoices(245, 241).map(c => c.payload), [{ total: 244 }, { total: 246 }, { total: null }]) // j159
})

test("a folded session row's counts: cleared, open, queued, commands to run", () => {
  assert.deepEqual(page.foldedCounts(session()), [])
  assert.deepEqual(page.foldedCounts(session({
    cleared: { left: 2, count: 3, tasks: 't', grantedAt: NOW_ISO() },
    open: [{ from: 'a', job: 'x' }], queued: [{ id: 4, job: 'y' }], asks: [{ id: 1, run: 'git pull', why: 'w', at: NOW_ISO() }],
  })), ['2 of 3 cleared', '1 open', '1 queued', '1 to run'])
})

// j55: a parked session says so: a count on its folded row, a line in its body; data from before park reads not parked.
test('notes and triage remain information, even without any ready work', () => {
  const info = { notesUnread: 2, toTriage: 3 }
  assert.deepEqual(page.foldedCounts(session(info)), ['2 unread notes', '3 to triage'])
  const b = { ...board([]), closedBars: [{ id: 'closed', work: 0, ready: 0, openMe: false, ...info }] }
  const [bar] = page.closedColumns(b)
  assert.equal(bar.openMe, false)
  assert.equal(bar.text, 'closed, 2 unread notes, 3 to triage')
})

test('dashboard marks a parked session', () => {
  const since = '2026-10-16T07:30:00Z'
  const until = '2026-10-16T12:00:00Z'
  const hhmm = iso => { const d = new Date(iso); return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}` }
  const park = { by: 'coordinator', since, until, reason: 'out of scope today' }
  assert.match(page.parkText(session({ park: { ...park, until: '2026-12-02T11:30:00' } }), since), /until 2026-12-02 11:30/)
  assert.equal(page.parkText(session({ park })), `out of scope today (by coordinator since ${hhmm(since)}, until ${hhmm(until)})`)
  assert.equal(page.parkText(session({ park: { ...park, by: 'self', until: null } })), `out of scope today (by self since ${hhmm(since)})`)
  const { until: _until, ...noUntil } = park // a board that left `until` out: no time, never a bad one
  assert.equal(page.parkText(session({ park: noUntil })), `out of scope today (by coordinator since ${hhmm(since)})`)
  assert.equal(page.parkText(session()), null)
  assert.equal(page.parkText(session({ park: null })), null)
  assert.deepEqual(page.foldedCounts(session({ park, cleared: { left: 1, count: 2, tasks: 't', grantedAt: NOW_ISO() } })),
    ['parked', '1 of 2 cleared'])
  const js = require('node:fs').readFileSync(require('node:path').join(__dirname, '..', '..', 'coordinator', 'dashboard', 'app.js'), 'utf8')
  assert.match(js, /h\('p\.parked'/) // the row's body line
  assert.match(js, /\.parked' : ''/) // the row's class
})

test('the filter keeps the sessions and jobs whose words hold it, any case; an empty filter keeps all', () => {
  const turrets = session({ name: 'turrets', id: 't', status: status({ doing: 'slew rates', next: ['Gun mount'] }) })
  const guns = session({ name: 'guns', id: 'g', space: 'Game', status: status({ doing: 'Fit the TURRET sight' }) })
  const ships = session({ name: 'ships', id: 's', status: status({ doing: 'hulls', next: ['hangar'] }) })
  const job = (id, title, owner, name) => ({ id, handle: `j${id}`, title, owner: { id: owner, name }, stage: 'intake' })
  const b = { ...board([turrets, guns, ships]),
    jobs: [job(1, 'Turret slew', 's', 'ships'), job(2, 'Hull paint', 's', 'ships'), job(3, 'Ammo', 't', 'turrets')],
    notRunning: [{ id: 'f', name: 'flight', doing: 'turret seats', next: [] }, { id: 'x', name: 'terrain', doing: 'grass', next: [] }] }
  const kept = page.filterBoard(b, ' Turret ')
  assert.deepEqual(kept.sessions.map(s => s.name), ['turrets', 'guns'])
  assert.deepEqual(kept.jobs.map(j => j.id), [1, 3]) // its title, or its owner's name
  assert.deepEqual(kept.notRunning.map(g => g.name), ['flight'])
  assert.deepEqual(page.filterBoard(b, 'hangar').sessions.map(s => s.name), ['ships'])
  assert.deepEqual(page.filterBoard(b, 'j2').jobs.map(j => j.id), [2])
  assert.deepEqual(page.filterBoard(b, 'game').sessions.map(s => s.name), ['guns'])
  assert.equal(page.filterBoard(b, '  '), b)
})


// -- j104: the day's mode at the top, its picker at the bottom (Robin 2026-10-15) -------------------------------------

test("the day's mode as a letter at the top: A autonomous, M manual; none with no day open", () => {
  assert.equal(page.modeMark({ open: true, mode: 'auto' }).letter, 'A')
  assert.equal(page.modeMark({ open: true, mode: 'normal' }).letter, 'M')
  assert.match(page.modeMark({ open: true, mode: 'normal' }).title, /^Manual/)
  assert.equal(page.modeMark({ open: false, mode: 'auto' }), null)
  assert.equal(page.modeMark(null), null)
})

test('the picker asks for the mode alone: an unlimited day stays unlimited in autonomous mode (j385)', () => {
  assert.deepEqual(page.modeRequest({ total: 12, started: 3 }, 'auto'), { mode: 'auto' })
  assert.deepEqual(page.modeRequest({ total: null, started: 3 }, 'auto'), { mode: 'auto' })
  assert.deepEqual(page.modeRequest({ total: null, started: 3 }, 'normal'), { mode: 'normal' })
})

test('the board calls its work tasks (Robin 2026-10-16): section, grouping, empty line, filter; the day gauge is Today', () => {
  const fs = require('node:fs')
  const path = require('node:path')
  const dir = path.join(__dirname, '../../coordinator/dashboard')
  const html = fs.readFileSync(path.join(dir, 'index.html'), 'utf8')
  const js = fs.readFileSync(path.join(dir, 'app.js'), 'utf8')
  assert.match(html, /id="jobs-title">Tasks</)
  assert.match(html, /placeholder="Filter sessions and tasks"/)
  for (const said of ["'Tasks', open.length", "'Group tasks by stage'", "'Group tasks by session'", "'No open tasks.'", "h('dt', {}, 'Today')"]) {
    assert.ok(js.includes(said), said)
  }
  assert.doesNotMatch(html + js, /'(Jobs|No open jobs\.)'|>Jobs<|ilter sessions and jobs/)
})

// ---- Projects (projects spec): sessions.py decides the numbers and the state; the page words them ----------------

const aProject = over => ({ id: 1, handle: 'p1', name: 'Secrets management', lead: { id: 'guns-id', name: 'guns' },
  start: '2027-01-01', due: '2027-03-01', dueWhy: 'ISO audit', state: 'on track', percent: 45, done: 14, counted: 31,
  elapsed: 50, daysLeft: 41, closedAt: null, closedHow: null, history: [],
  phases: [{ phase: 'analysis', done: 3, counted: 3 }, { phase: 'design', done: 5, counted: 9 }, { phase: 'build', done: 6, counted: 19 }],
  ...over })

test('projectFacts: counts with the percent, phase counts, state, due with its reason and days', () => {
  const phases = 'analysis 3/3 · design 5/9 · build 6/19'
  assert.deepEqual(page.projectFacts(aProject()), ['14/31 45%', phases, 'on track', 'due 2027-03-01 (ISO audit) · 41 d'])
  assert.deepEqual(page.projectFacts(aProject({ state: 'at risk' })), ['14/31 45%', phases, 'at risk', 'due 2027-03-01 (ISO audit) · 41 d'])
  assert.deepEqual(page.projectFacts(aProject({ state: 'late', daysLeft: -3 })), ['14/31 45%', phases, 'late', 'due 2027-03-01 (ISO audit) · 3 d late'])
  assert.deepEqual(page.projectFacts(aProject({ state: 'at risk', daysLeft: 0 })).at(-1), 'due 2027-03-01 (ISO audit) · due today')
  assert.deepEqual(page.projectFacts(aProject({ state: 'no date', due: null, dueWhy: '', daysLeft: null, elapsed: null })),
    ['14/31 45%', phases, 'no date'])
  assert.deepEqual(page.projectFacts(aProject({ state: 'no tasks yet', percent: null, done: 0, counted: 0, phases: [] })),
    ['no tasks yet', 'due 2027-03-01 (ISO audit) · 41 d'])
  assert.deepEqual(page.projectFacts(aProject({ phases: [{ phase: null, done: 1, counted: 2 }] }))[1], 'on track') // unphased: no phase line
  assert.equal(page.projectFacts(aProject({ phases: [{ phase: 'build', done: 1, counted: 2 }, { phase: null, done: 0, counted: 1 }] }))[1],
    'build 1/2 · other 0/1')
})

test('projectStateClass: at risk and late in amber, the rest plain', () => {
  assert.equal(page.projectStateClass('at risk'), 'warn')
  assert.equal(page.projectStateClass('late'), 'warn')
  for (const state of ['on track', 'no date', 'no tasks yet', 'done', 'dropped']) assert.equal(page.projectStateClass(state), '')
})

test('jobTags: a linked task names its project, a dropped one says so, a held one what it waits on', () => {
  const b = board([session()])
  const project = { handle: 'p1', name: 'Secrets', phase: 'design', closedHow: null }
  const tags = j => page.jobTags(j, b).map(t => t.text)
  assert.deepEqual(tags(aJob({ stageAt: null, project })), ['? in intake', 'your request', 'p1 design'])
  assert.deepEqual(tags(aJob({ stageAt: null, project: { ...project, phase: null, closedHow: 'dropped' } })),
    ['? in intake', 'your request', 'p1 (dropped)'])
  const after = [{ handle: 'j2', open: true, owner: 'ships' }, { handle: 'j3', open: false, owner: 'ships' }]
  assert.deepEqual(tags(aJob({ stageAt: null, project, after, held: true })), ['? in intake', 'your request', 'p1 design', 'held: after j2'])
  assert.deepEqual(tags(aJob({ closedAt: 'junk', closedHow: 'done', project })), ['done ? ago', 'your request', 'p1 design'])
})

test('projectTasks: a project\'s tasks by session, the Sessions order, then owners not running by name', () => {
  const b = withJobs(board([session({ name: 'guns', id: 'g' }), session({ name: 'ships', id: 's', state: 'busy', isBusy: true })]), [
    aJob({ id: 1, owner: { id: 'zed', name: 'zed' }, project: { handle: 'p1', name: 'S', phase: null, closedHow: null } }),
    aJob({ id: 2, owner: { id: 'g', name: 'guns' }, project: { handle: 'p1', name: 'S', phase: 'build', closedHow: null } }),
    aJob({ id: 3, owner: { id: 's', name: 'ships' }, project: { handle: 'p1', name: 'S', phase: 'build', closedHow: null } }),
    aJob({ id: 4, owner: { id: 's', name: 'ships' }, project: { handle: 'p2', name: 'T', phase: null, closedHow: null } }),
    aJob({ id: 5, owner: { id: 's', name: 'ships' } }),
  ])
  const groups = page.projectTasks(b, aProject())
  assert.deepEqual(groups.map(g => g.name), [...page.sorted(b).map(s => s.name), 'zed'])
  assert.deepEqual(Object.fromEntries(groups.map(g => [g.name, g.jobs.map(j => j.id)])), { guns: [2], ships: [3], zed: [1] })
})

test('keepFocus: a redraw gives focus back to the button with the same data-focus (projects final review)', () => {
  const { document: doc, byId: { projects } } = fakeDom(['projects'])
  const draw = () => {
    projects.replaceChildren()
    for (const key of ['project:1', 'project:2']) {
      const button = doc.createElement('button')
      button.setAttribute('data-focus', key)
      projects.append(button)
    }
  }
  draw()
  projects.children[1].focus()
  page.keepFocus(doc, () => projects, draw)
  assert.equal(doc.activeElement, projects.children[1])
  projects.focus()
  page.keepFocus(doc, () => projects, draw)
  assert.equal(doc.activeElement, projects)
  page.keepFocus({ activeElement: null }, () => null, () => {})
})

test('keepFocus: repeated terminal buttons stay in their section and task after reordering', () => {
  const { side, posted } = sideBarPage()
  const dom = fakeDom(['jobs', 'sessions'])
  const { document: doc, byId: { jobs, sessions } } = dom
  const owner = session({ canClose: true })
  const b = board([owner])
  const term = row => nodesIn(row, n => n.className?.split(' ').includes('term'))[0]
  const task = id => side.jobRow({ id, handle: 'j' + id, title: 'Review', owner, stage: 'intake' }, b)
  const redraw = (...ids) => side.keepFocus(doc, () => jobs, () => {
    jobs.replaceChildren()
    for (const id of ids) jobs.append(task(id))
  })
  withDom(dom, () => {
    sessions.append(side.sessionRow(owner, b, new Set()))
    const other = term(sessions)
    other.focus()
    redraw(1, 2)
    assert.equal(doc.activeElement, other)
    term(jobs.children[1]).focus()
    redraw(2, 1)
    assert.equal(doc.activeElement, term(jobs.children[0]))
    redraw(1)
    assert.equal(doc.activeElement, doc.body)
    term(jobs.children[0]).focus()
    redraw(1, 1)
    assert.equal(doc.activeElement, doc.body)
    term(jobs.children[0]).focus()
    side.keepFocus(doc, () => jobs, () => { jobs.replaceChildren(); jobs.append(task(1)); other.focus() })
    assert.equal(doc.activeElement, other)
    assert.deepEqual(posted, [])
  })
})

test('a whole-board update reveals displaced focus only if it was visible before any section moved', () => {
  const { document: doc, byId: { rows } } = fakeDom(['rows'])
  doc.documentElement = { clientHeight: 820 }
  const calls = []
  const button = (top, key) => {
    const el = doc.createElement('button')
    el.setAttribute('data-focus', key)
    el.getBoundingClientRect = () => ({ top, bottom: top + 28 })
    el.scrollIntoView = () => calls.push(top)
    return el
  }
  for (const [start, end] of [[396, 921], [396, -234], [396, 500], [-60, -80], [900, 1000]]) {
    const old = button(start, 'term:s1')
    rows.replaceChildren()
    rows.append(old)
    old.focus()
    page.keepVisibleFocus(doc, () => {
      // Needs you grows before the session section takes its turn.
      old.getBoundingClientRect = () => ({ top: end, bottom: end + 28 })
      page.keepFocus(doc, () => rows, () => { rows.replaceChildren(); rows.append(button(end, 'term:s1')) })
    })
    assert.equal(doc.activeElement, rows.children[0])
  }
  button(396, 'term:s1').focus()
  const other = button(920, 'term:s2')
  page.keepVisibleFocus(doc, () => other.focus())
  assert.equal(doc.activeElement, other)
  assert.deepEqual(calls, [921, -234])
})

test('Close and Reopen retain the same session only while the action remains available', () => {
  const { side, posted } = sideBarPage()
  const dom = fakeDom(['rows'])
  const rows = dom.byId.rows
  const s = session({ canClose: true })
  withDom(dom, () => {
    const redraw = row => side.keepFocus(dom.document, () => rows, () => { rows.replaceChildren(); rows.append(row) })
    const row = () => side.sessionRow(s, board([s]), new Set())
    for (const [name, draw, withdraw] of [['close', row, () => { s.canClose = false; return row() }],
      ['reopen', () => side.goneRow(s), () => side.goneRow({ ...s, id: 'other' })]]) {
      const button = () => nodesIn(rows, n => n.className?.split(' ').includes(name))[0]
      redraw(draw())
      button().focus()
      redraw(draw())
      assert.equal(dom.document.activeElement, button())
      redraw(withdraw())
      assert.equal(dom.document.activeElement, dom.document.body)
    }
    assert.deepEqual(posted, [])
  })
})

test('projectDocsLine: the docs folder first in a project\'s detail; none in older data', () => {
  assert.equal(page.projectDocsLine(aProject({ docs: 'docs/projects/secrets' })), 'Docs: docs/projects/secrets')
  assert.equal(page.projectDocsLine(aProject({ docs: null })), null)
  assert.equal(page.projectDocsLine(aProject()), null) // a board from before schema 6 has no docs field
})


// -- j381: the board fixes (the user 2026-10-20) --------------------------------------------------------------------

test("needs you: every card names whose term it shows, the coordinator's too (j381)", () => {
  const at = new Date().toISOString()
  const b = board([session({ name: 'ships', id: 's', state: 'waiting', asks: [{ id: 1, run: 'x', why: 'y', at }] })],
    coordinator({ stuck: 'pick the order', asks: [{ id: 2, run: 'z', why: 'w', at }] }))
  assert.deepEqual(page.needsOf(b).map(n => [n.name, n.term]),
    [['ships', 's'], ['coordinator', 'co'], ['coordinator', 'co'], ['ships', 's']])
})

test('the graph: the running coordinator has a bar of its own, first, drawn as a session is; counted in nothing (j381)', () => {
  const busy = board([session()], coordinator({ isBusy: true, idleMinutes: null }))
  assert.deepEqual(page.coordinatorBar(busy), { id: 'co', name: 'coordinator', height: 100, busy: true, needs: false, fill: null, cold: false })
  const idle = board([session({ idleMinutes: 30 })], coordinator({ isBusy: false, idleMinutes: 30 }))
  assert.equal(page.coordinatorBar(idle).height, page.heightOf(idle.sessions[0], idle))
  assert.equal(page.coordinatorBar(board([], coordinator({ idleMinutes: 30, stuck: 'pick' }))).needs, true)
  assert.equal(page.coordinatorBar(board([], coordinator({ running: false, idleMinutes: 30 }))), null)
  assert.equal(page.coordinatorBar(board([], null)), null)
  assert.deepEqual(page.counts(busy), { busy: 0, cleared: 0, queued: 0, empty: 1, unknown: 0 })
})

test("a 'no tasks' bar or row takes no message styling: the message class is .nothing, never the kind's .empty (j381)", () => {
  const fs = require('node:fs')
  const path = require('node:path')
  const css = fs.readFileSync(path.join(__dirname, '..', '..', 'coordinator', 'dashboard', 'style.css'), 'utf8')
  const selectors = css.replace(/\/\*[\s\S]*?\*\//g, '').match(/[^{}]+(?=\{)/g).flatMap(s => s.split(',')).map(s => s.trim())
  assert.deepEqual(selectors.filter(s => /\.empty(?![-\w])/.test(s) && !/\.(bar|row)\.empty/.test(s)), [])
})


// -- j382: the graph redesign (the user 2026-10-20) ----------------------------------------------------------------

test('the graph: a column fills with the context used against the size a session compacts at; null when either is unknown (j382)', () => {
  assert.equal(page.fillOf(100000, 400000), 25)
  assert.equal(page.fillOf(0, 400000), 0)
  assert.equal(page.fillOf(399000, 400000), 100)
  assert.equal(page.fillOf(500000, 400000), 100, 'past the cap is full, never over')
  assert.equal(page.fillOf(1000, 400000), 1, 'any context shows')
  assert.equal(page.fillOf(null, 400000), null)
  assert.equal(page.fillOf(undefined, 400000), null)
  assert.equal(page.fillOf(1000, null), null)
  assert.equal(page.fillOf(1000, undefined), null)
  assert.equal(page.fillOf(1000, 0), null)
})

test("the graph: a session's column carries its fill and its cold cache (j382)", () => {
  const b = { ...board([]), contextCap: 400000 }
  assert.deepEqual(page.columnOf(session({ context: 200000, cold: true }), b), { height: page.heightOf(session(), b), fill: 50, cold: true })
  assert.deepEqual(page.columnOf(session({ context: null }), b), { height: page.heightOf(session(), b), fill: null, cold: false })
  assert.equal(page.columnOf(session({ context: 200000 }), board([])).fill, null, 'no cap: a solid column, as before')
})

test("the coordinator's column fills and cools as a session's does (j382)", () => {
  const b = { ...board([], coordinator({ isBusy: true, context: 100000, cold: false })), contextCap: 400000 }
  assert.equal(page.coordinatorBar(b).fill, 25)
  const cold = { ...board([], coordinator({ idleMinutes: 600, context: 100000, cold: true })), contextCap: 400000 }
  assert.equal(page.coordinatorBar(cold).cold, true)
})

test('a context size reads against the cap when the board knows it (j382)', () => {
  const at = over => page.stateText(session({ idleMinutes: 5, ...over }), { ...board([]), contextCap: 400000 }).text
  assert.match(at({ context: 120000 }), /120k of 400k context$/)
  assert.match(page.stateText(session({ context: 120000 }), board([])).text, /· 120k context$/)
})

test('stateText: a process that could not be checked shows unknown, never a busy or idle guess (T2)', () => {
  for (const over of [{ isBusy: true, state: 'busy' }, { state: 'waiting' }, { idleMinutes: 5 }]) {
    const st = page.stateText(session({ unverified: true, context: 120000, ...over }), board([]))
    assert.deepEqual([st.text, st.tone], ['unknown · 120k context', ''])
  }
})

// -- j406: the cold line (the user 2026-10-20: how close each cache is to going cold) --------------------------------

const inMinutes = m => new Date(Date.now() + m * 60000).toISOString()

test('the graph: above the cold line a column is warm, its height over the line the warm time left, linear (j406)', () => {
  const b = { ...board([]), warmMinutes: 55 }
  const h = over => page.heightOf(session({ idleMinutes: 0, ...over }), b)
  assert.equal(h({ warmUntil: inMinutes(55) }), 94, 'the whole warm window left: the idle top')
  assert.ok(h({ warmUntil: inMinutes(1) }) > page.GRAPH_COLD, 'a minute left: still over the line')
  const full = h({ warmUntil: inMinutes(55) }), half = h({ warmUntil: inMinutes(27.5) }), none = page.GRAPH_COLD
  assert.ok(Math.abs((full - half) - (half - none)) <= 1, 'linear: half the time left is half the height over the line')
  assert.ok(h({ warmUntil: inMinutes(-5) }) < page.GRAPH_COLD, 'lapsed: under the line')
})

test('the graph: under the cold line a column stands where its idle time put it before j406 (j406)', () => {
  const b = { ...board([]), warmMinutes: 55 }
  const h = over => page.heightOf(session(over), b)
  assert.equal(h({ idleMinutes: 1440 }), 34, 'a day idle: where the j382 scale put it')
  assert.equal(h({ idleMinutes: 3 * 1440 }), 25)
  assert.equal(h({ idleMinutes: 1440, warmUntil: inMinutes(-(1440 - 55)) }), h({ idleMinutes: 1440 }),
    'a lapsed warmUntil reads as the time since the last request, on the same scale')
  assert.ok(h({ idleMinutes: 30 }) > page.GRAPH_COLD, 'no warmUntil (cheap or not known): within the window, over the line')
  assert.equal(page.heightOf(session({ isBusy: true, warmUntil: inMinutes(-90) }), b), 100)
})

test("the coordinator's column stands on the same cold line (j406)", () => {
  const b = { ...board([session({ idleMinutes: 10, warmUntil: inMinutes(45) })], coordinator({ idleMinutes: 10, warmUntil: inMinutes(45) })), warmMinutes: 55 }
  assert.equal(page.coordinatorBar(b).height, page.heightOf(b.sessions[0], b))
  assert.ok(page.coordinatorBar(b).height > page.GRAPH_COLD)
})

test('the readout says when a warm cache goes cold (j406)', () => {
  const text = page.stateText(session({ idleMinutes: 5, warmUntil: inMinutes(23.2) }), board([])).text
  assert.match(text, /· cold in 23 min \(\d\d:\d\d\)/)
  assert.match(page.stateText(session({ cold: true }), board([])).text, /· cold(?! in)/)
})

test('the page draws the cold line where the script puts it, not at a number of its own (j406)', () => {
  const fs = require('node:fs')
  const path = require('node:path')
  const dir = path.join(__dirname, '..', '..', 'coordinator', 'dashboard')
  assert.match(fs.readFileSync(path.join(dir, 'index.html'), 'utf8'), /id="bars"[^>]*>\s*<i class="graph-cold"/)
  assert.match(fs.readFileSync(path.join(dir, 'style.css'), 'utf8'), /\.graph-cold \{[^}]*bottom: calc\([^;]*var\(--cold\)/)
})


test("needs you: every card opens its session, the coordinator's too (j389)", () => {
  const at = new Date().toISOString()
  const b = board([session({ name: 'ships', id: 's', state: 'waiting', asks: [{ id: 1, run: 'x', why: 'y', at }] })],
    coordinator({ stuck: 'pick the order', asks: [{ id: 2, run: 'z', why: 'w', at }] }))
  assert.deepEqual(page.needsOf(b).map(n => page.needOpens(b, n)), [
    { id: 's', name: 'ships' }, { id: 'co', name: 'coordinator' }, { id: 'co', name: 'coordinator' }, { id: 's', name: 'ships' }])
  assert.equal(page.needOpens(b, { ...page.needsOf(b)[0], term: null }), null)
  assert.equal(page.needOpens(b, { ...page.needsOf(b)[0], term: 'gone' }), null)
})

// ---- Accounts (j276 D5, D8): per-account pace, the combined week, the rows and their choices ------------------------

const account = over => ({
  key: 'thu-1000', anchor: 381600, state: 'tracked', name: 'Ultra', plan: 'ultra', size: 20, sevenDay: null,
  fiveHour: null, at: NOW_ISO(), active: true, inUse: false, advice: null, prompt: false, promptSince: null, ...over,
})
const weekAt = days => new Date(T + days * DAY_MS).toISOString()

test('accountPace advances a past reset by whole weeks', () => {
  const open = { percentUsed: 40, resetsAt: weekAt(3.5) }
  assert.deepEqual(page.accountPace(account({ sevenDay: open }), T, 7), page.pace(open, T, 7))
  // Ended a day ago: the window now resets in six days, nothing used in it.
  assert.deepEqual(page.accountPace(account({ sevenDay: { percentUsed: 30, resetsAt: weekAt(-1) } }), T, 7),
    { used: 0, gone: 14, by: 14, over: false, days: 7 })
  // Ended 8.75 days ago: two whole weeks on, it resets in 5.25 days.
  assert.deepEqual(page.accountPace(account({ sevenDay: { percentUsed: 90, resetsAt: weekAt(-8.75) } }), T, 7),
    { used: 0, gone: 25, by: 25, over: false, days: 7 })
  assert.equal(page.accountPace(account({ sevenDay: null }), T, 7), null)
})

test('combinedPace weights by size', () => {
  const big = account({ size: 20, sevenDay: { percentUsed: 10, resetsAt: weekAt(3.5) } }) // gone 50
  const small = account({ key: 'mon-0900', anchor: 32400, size: 5, sevenDay: { percentUsed: 20, resetsAt: weekAt(7) } }) // gone 0
  assert.deepEqual(page.combinedPace([big, small], T, 7), { used: 12, gone: 40, by: 28, over: false, days: 7 })
})

test('weekView: a row per tracked account even when the week cannot combine them; the Week line as before', () => {
  const open = { percentUsed: 40, resetsAt: weekAt(3.5) }
  const one = account({ sevenDay: open })
  const idle = account({ key: 'mon-0900', anchor: 32400, name: 'Max', plan: 'max', size: 5, active: false,
    sevenDay: { percentUsed: 10, resetsAt: weekAt(2) } })
  const seen = account({ key: 'sat-0900', anchor: 1, state: 'seen', name: null, plan: null, size: null, prompt: true })
  // One tracked: its own Week line, and its row, so its plan can be set in the side bar.
  assert.deepEqual(page.weekView([one, seen], null, T, 7), { week: page.accountPace(one, T, 7), counted: 0, rows: [one] })
  // Two tracked, one unheard from for weeks: nothing to combine, the active one's Week line, a row each.
  assert.deepEqual(page.weekView([one, idle], null, T, 7), { week: page.accountPace(one, T, 7), counted: 0, rows: [one, idle] })
  const both = [one, { ...idle, active: true }]
  assert.deepEqual(page.weekView(both, null, T, 7), { week: page.combinedPace(both, T, 7), counted: 2, rows: both })
  // None tracked: the newest reading's week, no rows.
  assert.deepEqual(page.weekView([seen], open, T, 7), { week: page.pace(open, T, 7), counted: 0, rows: [] })
})

test('combinedPace is null with one account', () => {
  const one = account({ sevenDay: { percentUsed: 10, resetsAt: weekAt(3.5) } })
  assert.equal(page.combinedPace([one], T, 7), null)
  assert.equal(page.combinedPace([], T, 7), null)
  // A prompted (untracked) account or one with no size never makes a second.
  const seen = account({ key: 'mon-0900', anchor: 32400, state: 'seen', name: null, plan: null, size: null, prompt: true,
    sevenDay: { percentUsed: 50, resetsAt: weekAt(2) } })
  assert.equal(page.combinedPace([one, seen], T, 7), null)
  assert.equal(page.combinedPace([one, account({ anchor: 32400, size: null, sevenDay: seen.sevenDay })], T, 7), null)
})

test('combinedPace skips an inactive account', () => {
  const big = account({ size: 20, sevenDay: { percentUsed: 10, resetsAt: weekAt(3.5) } })
  const small = account({ anchor: 32400, size: 5, sevenDay: { percentUsed: 20, resetsAt: weekAt(7) } })
  const idle = account({ anchor: 100, size: 20, active: false, sevenDay: { percentUsed: 99, resetsAt: weekAt(1) } })
  assert.deepEqual(page.combinedPace([big, idle, small], T, 7), page.combinedPace([big, small], T, 7))
  assert.equal(page.combinedPace([big, idle], T, 7), null)
})

test('gaugeFableText: the board verdict shows with no tracked account in use, marker included (j116 M6)', () => {
  const guard = { verdict: 'opus', state: 'over', percentUsed: 85, share: 80, shareSource: 'setting', readAt: NOW_ISO(),
    resetsAt: weekAt(2), unattended: false, reason: 'over' }
  assert.equal(page.gaugeFableText([], guard, T), 'Fable 85% (share 80%) -> opus')
  assert.equal(page.gaugeFableText([account({ state: 'seen', inUse: true })], guard, T), 'Fable 85% (share 80%) -> opus')
  assert.equal(page.gaugeFableText([account({ inUse: false })], guard, T), 'Fable 85% (share 80%) -> opus')
  assert.equal(page.gaugeFableText([account({ inUse: true })], guard, T), null) // its row carries it
  assert.equal(page.gaugeFableText([], null, T), null)
  assert.equal(page.gaugeFableText([], undefined, T), null)
})

test('gaugeFableText adds "ahead of even pace" when the board says so, never the verdict (j108 owner change)', () => {
  const guard = { verdict: 'fable', state: 'under', percentUsed: 60, share: 80, shareSource: 'setting', readAt: NOW_ISO(),
    resetsAt: weekAt(3), unattended: false, reason: 'under', aheadOfPace: true }
  assert.equal(page.gaugeFableText([], guard, T), 'Fable 60% (share 80%), ahead of even pace')
  assert.equal(page.gaugeFableText([], { ...guard, aheadOfPace: false }, T), 'Fable 60% (share 80%)')
  assert.equal(page.gaugeFableText([], { ...guard, aheadOfPace: undefined }, T), 'Fable 60% (share 80%)') // an older board
  assert.equal(page.gaugeFableText([], { ...guard, verdict: 'opus', state: 'over', percentUsed: 85 }, T),
    'Fable 85% (share 80%) -> opus, ahead of even pace')
})

test('fableMarkView: the key session marker, amber when it went down to opus (j108 D3)', () => {
  assert.deepEqual(page.fableMarkView('Fable (key)'), { text: 'Fable (key)', warn: false })
  assert.deepEqual(page.fableMarkView('Fable -> opus (share)'), { text: 'Fable -> opus (share)', warn: true })
  assert.deepEqual(page.fableMarkView('Fable -> opus (pace)'), { text: 'Fable -> opus (pace)', warn: true })
  assert.equal(page.fableMarkView(null), null)
  assert.equal(page.fableMarkView(undefined), null)
  assert.equal(page.fableMarkView(''), null)
})

test('the key marker sits in a session row\'s meta after its space tag, and in the coordinator row before its terminal control (j108 final L4)', () => {
  const source = require('node:fs').readFileSync(require('node:path').join(__dirname, '..', '..', 'coordinator',
    'dashboard', 'app.js'), 'utf8')
  assert.match(source, /meta\.push\(h\('span\.space-tag', \{\}, s\.space\)\)\s*const fableMark = fableMarkSpan\(s\.fableMark\)\s*if \(fableMark\) meta\.push\(fableMark\)/)
  assert.match(source, /co\.state\.text\),\s*\.\.\.queueInfo\(board\.coordinator\)\.map\(text => h\('span\.counts', \{\}, text\)\),\s*fableMarkSpan\(board\.coordinator && board\.coordinator\.fableMark\), termControl\(board, co\.id\)/)
})

test("accountRowText for one tracked account reads like the Week text plus the reset; advice is not in it", () => {
  // Local times: the window runs Thursday 8 Oct 10:00 to Thursday 15 Oct 10:00; now Wednesday 14 Oct 12:00.
  const local = (d, hour, minute = 0) => new Date(2026, 9, d, hour, minute).getTime()
  const now = local(14, 12)
  const sevenDay = { percentUsed: 40, resetsAt: new Date(local(15, 10)).toISOString() }
  const fiveHour = { percentUsed: 12, resetsAt: new Date(local(14, 15)).toISOString() }
  const at = new Date(local(14, 11, 30)).toISOString()
  assert.equal(page.accountRowText(account({ plan: 'max', sevenDay, fiveHour, at, inUse: true }), now, 7),
    '40% used; 3.3 days behind even pace; resets Thu 10:00; 5 h 12%; in use')
  // j74: Ultra has no five-hour limit: no 5 h figure, whatever the reading holds.
  assert.equal(page.accountRowText(account({ plan: 'ultra', sevenDay, fiveHour, at, inUse: true }), now, 7),
    '40% used; 3.3 days behind even pace; resets Thu 10:00; in use')
  assert.equal(page.accountRowText(account({ sevenDay, at }), now, 7), '40% used; 3.3 days behind even pace; resets Thu 10:00; as of 11:30')
  // j74: the Fable weekly window beside the week, when read; one already reset reads 0.
  const fable = { percentUsed: 15, resetsAt: new Date(local(17, 8)).toISOString() }
  assert.equal(page.accountRowText(account({ plan: 'ultra', sevenDay, fable, at, inUse: true }), now, 7),
    '40% used; 3.3 days behind even pace; resets Thu 10:00; Fable 15%; in use')
  assert.equal(page.accountRowText(account({ plan: 'ultra', sevenDay, fable: { percentUsed: 70, resetsAt: new Date(local(14, 9)).toISOString() }, at, inUse: true }), now, 7),
    '40% used; 3.3 days behind even pace; resets Thu 10:00; Fable 0%; in use')
  assert.equal(page.accountRowText(account({ plan: 'ultra', sevenDay, fable: null, at, inUse: true }), now, 7),
    '40% used; 3.3 days behind even pace; resets Thu 10:00; in use')
  // j116 D8: the board's Fable verdict on the account in use: share, -> opus past it, no window, share unreadable.
  const guard = { verdict: 'fable', state: 'under', percentUsed: 15, share: 80, shareSource: 'setting', readAt: at,
    resetsAt: fable.resetsAt, unattended: false, reason: 'under' }
  const fableRow = g => page.accountRowText(account({ plan: 'ultra', sevenDay, fable, at, inUse: true }), now, 7, null, g)
  assert.equal(fableRow(guard), '40% used; 3.3 days behind even pace; resets Thu 10:00; Fable 15% (share 80%); in use')
  assert.equal(fableRow({ ...guard, verdict: 'opus', state: 'over', percentUsed: 85 }),
    '40% used; 3.3 days behind even pace; resets Thu 10:00; Fable 85% (share 80%) -> opus; in use')
  assert.equal(fableRow({ ...guard, state: 'unknown', percentUsed: null, reason: 'probed: no Fable window' }),
    '40% used; 3.3 days behind even pace; resets Thu 10:00; no Fable window; in use')
  // j116 M10: the setting named, as sessions_fable.py words it: absent -> not set, garbage -> unreadable.
  assert.equal(fableRow({ ...guard, shareSource: 'default' }),
    '40% used; 3.3 days behind even pace; resets Thu 10:00; Fable 15% (SINTER_FABLE_SHARE not set: 80); in use')
  assert.equal(fableRow({ ...guard, shareSource: 'unreadable' }),
    '40% used; 3.3 days behind even pace; resets Thu 10:00; Fable 15% (SINTER_FABLE_SHARE unreadable: 80); in use')
  assert.equal(page.accountRowText(account({ plan: 'ultra', sevenDay, fable, at }), now, 7, null, guard),
    '40% used; 3.3 days behind even pace; resets Thu 10:00; Fable 15%; as of 11:30') // not in use: its reading alone
  assert.equal(page.accountRowText(account({ sevenDay, at, advice: { kind: 'switch', text: 'switch to Ultra: it resets first' } }), now, 7),
    '40% used; 3.3 days behind even pace; resets Thu 10:00; as of 11:30')
  // A five-hour window already over reads 0.
  assert.equal(page.accountRowText(account({ plan: 'max', sevenDay, fiveHour: { percentUsed: 80, resetsAt: new Date(local(14, 9)).toISOString() }, at, inUse: true }), now, 7),
    '40% used; 3.3 days behind even pace; resets Thu 10:00; 5 h 0%; in use')
  // A reading from an earlier day says which.
  assert.equal(page.accountRowText(account({ sevenDay, at: new Date(local(12, 9, 5)).toISOString() }), now, 7),
    '40% used; 3.3 days behind even pace; resets Thu 10:00; as of Mon 09:05')
})

// The report of 2026-10-22 20:22Z (j497 worked example): a 20x at 63% resetting Tue, a 5x at 1% in use.
const REPORT_NOW = Date.parse('2026-10-22T20:22:00Z')
const reportAccounts = () => [
  account({ key: 'tue-1800', anchor: 1, name: 'Gmail', size: 20, sevenDay: { percentUsed: 63, resetsAt: '2026-10-27T18:00:00Z' } }),
  account({ key: 'thu-1500', anchor: 2, name: 'iCloud', plan: 'max', size: 5, inUse: true, sevenDay: { percentUsed: 1, resetsAt: '2026-10-29T15:00:00Z' } }),
]
const poolOf = accounts => accounts.reduce((sum, a) => sum + a.size, 0)

test('accountRowText in pool days: the report rows, and they add up to the Week line', () => {
  const accounts = reportAccounts()
  const pool = poolOf(accounts)
  const [gmail, icloud] = accounts.map(a => page.accountRowText(a, REPORT_NOW, 7, pool))
  assert.match(gmail, /^63% used; 1\.8 days ahead of even pace; resets /)
  assert.match(icloud, /^1% used; on even pace; resets /)
  const week = page.combinedPace(accounts, REPORT_NOW, 7)
  assert.match(page.paceText(week), /; 1\.8 days ahead of even pace$/)
  // Each row's days: (u - g) / 100 x size / (pool / W); summed, within rounding of the Week line's.
  const days = a => { const p = page.accountPace(a, REPORT_NOW, 7); return (p.used - p.gone) / 100 * a.size / (pool / 7) }
  const week7 = (week.used - week.gone) * 7 / 100
  assert.ok(Math.abs(accounts.reduce((sum, a) => sum + days(a), 0) - week7) <= 0.04)
  // Without a pool a row is paced on its own size: the 20x alone, 2.3 days ahead.
  assert.match(page.accountRowText(accounts[0], REPORT_NOW, 7), /^63% used; 2\.3 days ahead of even pace; /)
})

test("a fresh account added to the report lowers the Week line's days ahead", () => {
  const [gmail, icloud] = reportAccounts()
  const fresh = account({ key: 'new-0000', anchor: 3, size: 5, sevenDay: { percentUsed: 0, resetsAt: new Date(REPORT_NOW + 7 * DAY_MS).toISOString() } })
  const days = accounts => { const p = page.combinedPace(accounts, REPORT_NOW, 7); return (p.used - p.gone) * 7 / 100 }
  assert.ok(days([gmail, icloud, fresh]) < days([gmail, icloud]))
})

test('accountChoices for a prompted account offers track, moved, not now, never', () => {
  const tracked = [account({ name: 'Work', anchor: 381600 }), account({ name: 'Home', anchor: 32400, plan: 'max', size: 5 })]
  const prompted = account({ key: 'sun-0001', anchor: 60, state: 'seen', name: null, plan: null, size: null, prompt: true })
  const choices = page.accountChoices(prompted, tracked)
  const tracks = ['track: Pro', 'track: Max', 'track: Ultra', 'track: Teams Standard', 'track: Teams Premium']
  assert.deepEqual(choices.map(c => c.label), [...tracks, 'moved: Work', 'moved: Home', 'not now', 'never'])
  assert.deepEqual(choices.map(c => c.payload), [
    ...['pro', 'max', 'ultra', 'teams-standard', 'teams-premium'].map(plan => ({ account: { action: 'track', anchor: 60, plan } })),
    { account: { action: 'moved', anchor: 60, into: 381600 } },
    { account: { action: 'moved', anchor: 60, into: 32400 } }, { account: { action: 'notNow', anchor: 60 } },
    { account: { action: 'never', anchor: 60 } }])
  for (const c of choices) assert.ok(c.title.length > 0, c.label)
  // No account tracked yet: nothing to have moved.
  assert.deepEqual(page.accountChoices(prompted, []).map(c => c.label), [...tracks, 'not now', 'never'])
})

test('accountChoices for a tracked account offers its plan, Teams seats included (the user, 2026-10-22)', () => {
  const home = account({ name: 'Home', anchor: 32400, plan: 'max', size: 5 })
  const choices = page.accountChoices(home, [home])
  assert.deepEqual(choices.map(c => c.label), ['Pro', 'Max', 'Ultra', 'Teams Standard', 'Teams Premium'])
  const set = plan => ({ account: { action: 'set', anchor: 32400, plan } })
  assert.deepEqual(choices.map(c => c.payload), [set('pro'), null, set('ultra'), set('teams-standard'), set('teams-premium')])
  assert.deepEqual(choices.map(c => c.pressed), [false, true, false, false, false])
})

// j74: a board from an older sessions.py may still carry the old keys (max5x, max20x): read as Max, Ultra.
test('accountChoices presses Ultra for a stored old Max 20x key', () => {
  const old = account({ name: null, anchor: 32400, plan: 'max20x', size: 20 })
  assert.deepEqual(page.accountChoices(old, [old]).map(c => c.pressed), [false, false, true, false, false])
})

test('accountChoices names a moved-from account with an old plan key by its new label', () => {
  const prompted = account({ key: 'sun-0001', anchor: 60, state: 'seen', name: null, plan: null, size: null, prompt: true })
  const moved = page.accountChoices(prompted, [account({ name: null, plan: 'max5x' })]).map(c => c.label)
  assert.ok(moved.includes('moved: Max'), moved.join(' '))
})

// j74: the top's 5 h figure is the account in use's: none when its plan has no five-hour limit (Ultra).
test('fiveHourShown: no five-hour figure while an Ultra account is in use', () => {
  const five = { percentUsed: 95, resetsAt: null }
  assert.equal(page.fiveHourShown([account({ plan: 'ultra', inUse: true })], five), null)
  assert.equal(page.fiveHourShown([account({ plan: 'max20x', inUse: true })], five), null)
  assert.equal(page.fiveHourShown([account({ plan: 'max', inUse: true })], five), five)
  assert.equal(page.fiveHourShown([account({ plan: 'ultra', inUse: false })], five), five)  // none in use: as read
  assert.equal(page.fiveHourShown([], five), five)
  assert.equal(page.fiveHourShown([account({ plan: 'ultra', inUse: true })], null), null)
})

test('renderAccounts marks the switch target and appends the advice; the pace control says what the pace does (j497 D6)', () => {
  const fs = require('node:fs')
  const path = require('node:path')
  const js = fs.readFileSync(path.join(__dirname, '..', '..', 'coordinator', 'dashboard', 'app.js'), 'utf8')
  const accounts = js.slice(js.indexOf('const renderAccounts'))
  assert.match(accounts, /`→ \$\{/)
  assert.match(accounts, /advice\.text/)
  assert.match(accounts, /span\.muted/)
  assert.match(js, /places scale with the pace the allowance left can keep until the resets/)
  assert.doesNotMatch(js, /one place more per step/)
  assert.match(js, /weekSuffix\(weekPace, counted, advised\)/)
})

test('accountsNote: the top says a new account waits below, else nothing (the user, 2026-10-22)', () => {
  assert.equal(page.accountsNote([account({})]), null)
  assert.equal(page.accountsNote([account({}), account({ key: 'sun-0001', anchor: 60, state: 'seen', prompt: true })]),
    'New account: track it under Accounts below')
})

test('accounts and their plans sit with the settings at the bottom; the top shows usage (the user, 2026-10-22)', () => {
  const fs = require('node:fs')
  const path = require('node:path')
  const dir = path.join(__dirname, '..', '..', 'coordinator', 'dashboard')
  const html = fs.readFileSync(path.join(dir, 'index.html'), 'utf8')
  const at = id => html.indexOf(`id="${id}"`)
  assert.ok(at('side') < at('open-all') && at('open-all') < at('accounts'))
  assert.ok(at('sessions') < at('gone-title') && at('gone-title') < at('side')) // j105 D9: Not running is about sessions
  const js = fs.readFileSync(path.join(dir, 'app.js'), 'utf8')
  const gauges = js.slice(js.indexOf('const renderGauges'), js.indexOf("fill(byId('gauges')"))
  assert.doesNotMatch(gauges, /accountRowText|accountChoices/)
  const accounts = js.slice(js.indexOf('const renderAccounts'))
  assert.match(accounts, /byId\('accounts'\)[\s\S]*accountRowText[\s\S]*accountChoices[\s\S]*fill\(el, out\)/)
  assert.match(js, /renderAccounts\(accounts, accountRows, now, weekDays, /)
})

// Running agents (the user, 2026-10-22): one box per agent under its session's bar, at most ten; the readout says how many.
test('agentBoxes: a box per running agent, at most ten; none for none, a bad count or a board from before', () => {
  assert.deepEqual([undefined, null, 0, -1, 1, 3, 10, 14].map(page.agentBoxes), [0, 0, 0, 0, 1, 3, 10, 10])
})

test('agentsText: the count in words, nothing for none', () => {
  assert.deepEqual([undefined, 0, 1, 2, 14].map(page.agentsText), ['', '', '1 agent running', '2 agents running', '14 agents running'])
})

test("agentsTotal: every running session's agents and the coordinator's while it runs", () => {
  const b = board([session({ id: 'a', agents: 2 }), session({ id: 'b' }), session({ id: 'c', agents: 3 })], coordinator({ agents: 1 }))
  assert.equal(page.agentsTotal(b), 6)
  assert.equal(page.agentsTotal({ ...b, coordinator: coordinator({ agents: 4, running: false }) }), 5)
})

test('the agents strip sits under the graph box, always, a column per bar in the same order (the user, 2026-10-22)', () => {
  const fs = require('node:fs')
  const path = require('node:path')
  const dir = path.join(__dirname, '..', '..', 'coordinator', 'dashboard')
  const html = fs.readFileSync(path.join(dir, 'index.html'), 'utf8')
  const at = id => html.indexOf(`id="${id}"`)
  assert.ok(at('bars') > 0 && at('bars') < at('agents-strip') && at('agents-strip') < at('readout'))
  assert.doesNotMatch(html.slice(html.indexOf('id="agents-strip"'), html.indexOf('id="readout"')), /\shidden[\s>=]/)
  const js = fs.readFileSync(path.join(dir, 'app.js'), 'utf8')
  const graph = js.slice(js.indexOf('const renderGraph'), js.indexOf('const point'))
  assert.match(graph, /agentColOf\(co\.id[\s\S]*agentColOf\(s\.id/)
  const css = fs.readFileSync(path.join(dir, 'style.css'), 'utf8')
  assert.match(css, /\.graph-agents \{[^}]*height: \d+px/)
})

// The user, 2026-10-22: a Total row heads the Accounts list; the plan buttons wrap whole in a narrow side bar.
test('accountsTotalText: the week across the tracked accounts, weighted by size; nothing under two', () => {
  const big = account({ size: 20, sevenDay: { percentUsed: 10, resetsAt: weekAt(3.5) } }) // gone 50
  const small = account({ key: 'mon-0900', anchor: 32400, size: 5, sevenDay: { percentUsed: 20, resetsAt: weekAt(7) } }) // gone 0
  assert.equal(page.accountsTotalText([big, small], T, 7), '12% used; 2.0 days behind even pace; 2 accounts')
  assert.equal(page.accountsTotalText([big], T, 7), null)
})

test('the Total row comes first in the Accounts list, and a plan button never breaks inside its label', () => {
  const fs = require('node:fs')
  const path = require('node:path')
  const dir = path.join(__dirname, '..', '..', 'coordinator', 'dashboard')
  const js = fs.readFileSync(path.join(dir, 'app.js'), 'utf8')
  const accounts = js.slice(js.indexOf('const renderAccounts'))
  assert.match(accounts, /accountsTotalText\([\s\S]*'Total'[\s\S]*for \(const account of rows\)/)
  const css = fs.readFileSync(path.join(dir, 'style.css'), 'utf8')
  assert.match(css, /\.ctls \{[^}]*flex-wrap: wrap/)
  assert.ok(ruleOf(css, '.ctl, .toggle, .theme-switch button').includes('white-space: nowrap'))
})

// j440: one case table for the week's pace, shared with sessions.py's copy (skills/sessions/tests/test_pace.py), so
// the places sessions.py moves by the pace and the Week line the side bar draws never disagree.
const PACE_CASES = require('../../../skills/sessions/tests/pace_cases.json')
const tracked = (item, now) => ({ key: 'k', anchor: 1, state: 'tracked', name: null, plan: null, size: item.size,
  sevenDay: item.sevenDay, fiveHour: null, at: new Date(now).toISOString(), active: true, inUse: false, advice: null,
  prompt: false, promptSince: null })

for (const c of PACE_CASES.windows)
  test(`pace matches the shared table: ${c.name}`, () => {
    const p = page.pace(c.sevenDay, Date.parse(c.now), c.weekDays)
    assert.deepEqual({ used: p.used, gone: p.gone }, { used: c.used, gone: c.gone })
  })

for (const c of PACE_CASES.combined)
  test(`combinedPace matches the shared table: ${c.name}`, () => {
    const now = Date.parse(c.now)
    const p = page.combinedPace(c.accounts.map(a => tracked(a, now)), now, c.weekDays)
    assert.deepEqual({ used: p.used, gone: p.gone }, { used: c.used, gone: c.gone })
  })

for (const c of PACE_CASES.days)
  test(`daysText matches the shared table: ${c.name}`, () => {
    assert.equal(page.daysText((c.used - c.gone) * c.weekDays / 100), c.text)
  })

test("placesOf: the day's number, moved by the week's pace while it is on, and why (j440)", () => {
  const day = { open: true, mode: 'normal', since: '', closed: null, atOnce: 3, total: null, working: 1, started: 0 }
  assert.deepEqual(page.placesOf(day, {}), { base: 3, limit: 3, pace: false, note: null })
  const paced = { ...day, pace: true, atOnceNow: 4, paceNote: '3 + 1: 12 points under even pace' }
  assert.deepEqual(page.placesOf(paced, {}), { base: 3, limit: 4, pace: true, note: '3 + 1: 12 points under even pace' })
  assert.deepEqual(page.placesOf(paced, { atOnce: 2 }), { base: 2, limit: 3, pace: true, note: '3 + 1: 12 points under even pace' })
  assert.deepEqual(page.placesOf(paced, { pace: false }), { base: 3, limit: 3, pace: false, note: null })
  assert.deepEqual(page.placesOf(day, { pace: true }), { base: 3, limit: 3, pace: true, note: null }) // asked, not yet moved
  assert.deepEqual(page.placesOf({ ...paced, atOnceNow: 1, paceNote: 'over' }, { atOnce: 1 }).limit, 1) // never under one
})

// j441, j444: what a session asks of you is kept until it marks it done; a question needs no command; a prompt waiting on
// your reply now is told apart from something still owed, and comes first.
test('needs you: a question ask is a card with no command, under the job it was asked in, after what waits on you now', () => {
  const at = new Date(Date.now() - 90 * 60_000).toISOString()
  const b = withJobs(board([
    session({ name: 'animations', id: 'an', asks: [{ id: 1, run: '', why: 'Keep the Mocap clip?', at, job: 391 }] }),
    session({ name: 'flight', id: 'f', asks: [{ id: 2, run: '', why: 'Which map?', at, turn: true, now: true }] }),
  ]), [aJob({ id: 400, owner: { id: 'an', name: 'animations' }, current: true, stage: 'build' })])
  const needs = page.needsOf(b)
  assert.deepEqual(needs.map(n => [n.name, n.question, Boolean(n.now), Boolean(n.ask)]), [
    ['flight', 'Which map?', true, false], ['animations', 'Keep the Mocap clip?', false, false]])
  assert.equal(page.needLead(needs[1]), 'j391 at done, waiting on you: ') // its own job, closed, not the current j400
  assert.equal(Math.round(needs[1].age), 90)
  assert.equal(new Set(needs.map(page.needKey)).size, 2)
})

test('needs you: a stuck line an ask already holds is one card, not two', () => {
  const at = new Date().toISOString()
  const b = board([session({ name: 'flight', id: 'f', status: status({ stuck: 'which map?' }),
    asks: [{ id: 1, run: '', why: 'which map?', at }] })])
  assert.deepEqual(page.needsOf(b).map(n => [n.question, n.askId]), [['which map?', 1]])
})

// j443: one ask per action. A coordinator's ask for a command a session already asks for is that session's to show:
// the board shows it once, on the session's card (asks recorded before sessions.py refused the copy).
test("needs you: a coordinator's ask for a command a session already asks for is shown once, on the session's card", () => {
  const at = new Date().toISOString()
  const b = board([session({ name: 'ships', id: 's', asks: [{ id: 1, run: 'git  push origin main', why: 'push', at }] })],
    coordinator({ asks: [{ id: 2, run: 'Git push origin main', why: 'push it', at }, { id: 3, run: 'git push origin dev', why: 'dev', at }] }))
  assert.deepEqual(page.needsOf(b).map(n => [n.name, n.run]), [['coordinator', 'git push origin dev'], ['ships', 'git  push origin main']])
})

// ---- Tokens (j743): the token view's summary from board --json, as the page shows it ---------------------------------

const TOKENS = require('../../coordinator/tests/fixtures/tokens.json')
const TOKENS_FOOTNOTE = "This machine's transcripts. Input includes cache reads; output includes thinking. Not recorded: " +
  'compaction requests (shown apart, estimated) and small helper requests. Task mix, model and effort differ week to ' +
  'week: markers show when things changed, not what each change saved.'

test('tokenCount: a token count the short way, three figures', () => {
  assert.equal(page.tokenCount(0), '0')
  assert.equal(page.tokenCount(950), '950')
  assert.equal(page.tokenCount(123528), '124 k')
  assert.equal(page.tokenCount(44790651), '44.8 M')
  assert.equal(page.tokenCount(6571383261), '6.57 B')
})

test('tokens: the ratio first, as input per output token, with input, output and input per call (estimated)', () => {
  const view = page.tokensView(TOKENS)
  assert.equal(view.headline, '147 input tokens per output token this week')
  assert.equal(view.detail, '6.57 B input · 44.8 M output · ≈124 k input per call (median), ≈306 k (p90)')
  assert.equal(view.compactions, '113 compactions: ≈40.1 M input to their requests, an estimate outside the ratio')
  assert.equal(view.footnote, TOKENS_FOOTNOTE)
  assert.ok(view.footnote.includes('Input includes cache reads; output includes thinking.'))
  assert.ok(view.footnote.includes('markers show when things changed, not what each change saved.'))
})

test('tokens: the weekly ratio oldest first, a tick on each week with a marker, its changes in the title', () => {
  const view = page.tokensView(TOKENS)
  assert.deepEqual(view.spark.map(p => p.label), TOKENS.weeks.map(w => w.label).reverse())
  assert.equal(view.spark.filter(p => p.tick).length, TOKENS.weeks.filter(w => w.markers.length > 0).length)
  assert.equal(view.spark.filter(p => p.tick).length, 7)
  const w41 = view.spark.find(p => p.label === '2026-W41')
  assert.equal(w41.title,
    '2026-W41: 415 input per output, 19128 calls; compact window 1M -> 500k; first seen: claude-haiku-5-5')
  const w44 = view.spark[view.spark.length - 1]
  assert.ok(w44.title.startsWith('2026-W44 (so far): 147 input per output, 44509 calls; review rounds (j698)'))
  assert.equal(view.spark.find(p => p.label === '2026-W40').tick, false)
  assert.equal(Math.max(...view.spark.map(p => p.height)), 1) // the tallest week fills the line
})

test('tokens: a week with too few calls neither sets the sparkline scale nor is scaled: a dimmed stub, said so', () => {
  const view = page.tokensView(TOKENS)
  const w34 = view.spark.find(p => p.label === '2026-W34') // 20 calls, ratio 587: the tallest ratio in the fixture
  assert.equal(w34.few, true)
  assert.equal(w34.title, '2026-W34: only 20 calls: too few to compare')
  const counted = view.spark.filter(p => !p.few)
  assert.equal(counted.length, 11)
  assert.equal(Math.max(...counted.map(p => p.height)), 1)
  assert.equal(view.spark.find(p => p.label === '2026-W33').height, 1) // ratio 423 on 1,200 calls: the tallest counted
  assert.ok(w34.height > 0 && w34.height < 0.5) // a fixed stub, not 587 / 423
  assert.equal(view.spark.find(p => p.label === '2026-W41').height.toFixed(3), (414.6236658863834 / 422.86522273168214).toFixed(3))
  const fewOnly = page.tokensView({ ...TOKENS, weeks: [{ ...TOKENS.weeks[10] }] })
  assert.equal(fewOnly.spark[0].few, true)
})

test('tokens: the cache bar this week, every key with its share; the top five content categories', () => {
  const view = page.tokensView(TOKENS)
  assert.deepEqual(view.cache.map(c => c.key), ['read', 'new', 'rewrite cold', 'rewrite other', 'uncached',
    'rewrite after thinking drop'])
  assert.equal(view.cacheText, 'This week: read 97.5% · new 2.0% · rewrite cold 0.5% · rewrite other <0.1% · ' +
    'uncached <0.1% · rewrite after thinking drop <0.1%')
  assert.equal(view.contentTitle, 'Content this week (estimate: split by size)')
  assert.deepEqual(view.categories.map(c => c.text), ['output kept ≈1.68 B (≈25.6%)', 'system and tools ≈1.04 B (≈15.9%)',
    'tool:Read ≈936 M (≈14.2%)', 'tool:Bash ≈799 M (≈12.2%)', 'instructions ≈708 M (≈10.8%)'])
  assert.equal(view.categories[1].title, 'The remainder: input not tied to a recorded entry (system prompt and tool schemas)')
  assert.deepEqual(view.categories.filter(c => c.title).map(c => c.text.split(' ≈')[0]), ['system and tools'])
})

test('tokens: the scan time with its date and its age, in local time', () => {
  const at = new Date(2026, 9, 29, 11, 2)
  assert.equal(page.scannedText(at.toISOString(), at.getTime() + 3 * 60 * 60_000), 'Scanned 2026-10-29 11:02 (3 h ago)')
  assert.equal(page.scannedText(at.toISOString(), at.getTime()), 'Scanned 2026-10-29 11:02 (under 1 min ago)')
  assert.equal(page.scannedText(null, at.getTime()), '')
})

test('tokens: unexplained input and skipped lines are shown, not hidden', () => {
  const view = page.tokensView(TOKENS)
  assert.equal(view.unexplained, '-0.07% of all stored input')
  assert.equal(view.skipped, 'attachment:plan_mode_exit (2 lines)')
  assert.equal(page.tokensView({ ...TOKENS, skipped: [] }).skipped, 'none')
  assert.equal(page.tokensView({ ...TOKENS, unexplainedShare: null }).unexplained, 'not known yet')
})

test('tokens: every negative category shows, signed, in one item after the top five (final review I1)', () => {
  const thisWeek = [...TOKENS.categories.thisWeek, { name: 'unexplained', tokens: -46000000 },
    { name: 'model change', tokens: -98600000 }, { name: 'thinking dropped', tokens: -270000000 }]
  const view = page.tokensView({ ...TOKENS, categories: { thisWeek, lastWeek: [] } })
  assert.equal(view.categories.length, 6)
  assert.equal(view.categories[4].text, 'instructions ≈708 M (≈10.8%)') // the top five are positives
  assert.equal(view.categories[5].text,
    'less: thinking dropped ≈-270 M (≈-4.1%) · model change ≈-98.6 M (≈-1.5%) · unexplained ≈-46 M (≈-0.7%)')
  assert.ok(view.categories[5].title.includes('thinking dropped'))
  const few = page.tokensView({ ...TOKENS, categories: { thisWeek: [{ name: 'prompt', tokens: 10 },
    { name: 'thinking dropped', tokens: -2 }], lastWeek: [] } })
  assert.deepEqual(few.categories.map(c => c.text.split(' ≈')[0]), ['prompt', 'less: thinking dropped'])
  assert.deepEqual(page.tokensView(TOKENS).categories.filter(c => c.text.startsWith('less')), []) // none: no line
})

test('tokens: a share too small to show keeps its sign (final review M6)', () => {
  assert.equal(page.tokensView({ ...TOKENS, unexplainedShare: -0.00004 }).unexplained, '>-0.01% of all stored input')
  assert.equal(page.tokensView({ ...TOKENS, unexplainedShare: 0.00004 }).unexplained, '<0.01% of all stored input')
})

test('tokens: transcripts counted under an older definition are said, none in older data (final review M4)', () => {
  assert.equal(page.tokensView(TOKENS).older, null)
  assert.equal(page.tokensView({ ...TOKENS, olderDefinition: 0 }).older, null)
  assert.equal(page.tokensView({ ...TOKENS, olderDefinition: 1 }).older,
    '1 transcript counted under an older definition (its file is gone).')
  assert.equal(page.tokensView({ ...TOKENS, olderDefinition: 12 }).older,
    '12 transcripts counted under an older definition (their files are gone).')
})

test('tokens: hours waiting on tests this week and last, as wall time; none without runs or in old data (j752)', () => {
  assert.equal(page.tokensView(TOKENS).tests, null) // older data: no test fields
  const tested = (now, last) => ({ ...TOKENS, testLongMinutes: 3,
    weeks: [{ ...TOKENS.weeks[0], ...now }, { ...TOKENS.weeks[1], ...last }, ...TOKENS.weeks.slice(2)] })
  const zero = { testHours: 0, testRuns: 0, testRunsLong: 0, testBackground: 0 }
  assert.equal(page.tokensView(tested(zero, zero)).tests, null)
  const view = page.tokensView(tested({ testHours: 3.42, testRuns: 40, testRunsLong: 6, testBackground: 2 },
    { ...zero, testHours: 5.06, testRuns: 70 }))
  assert.equal(view.tests.text, 'waiting on tests (wall): 3.4 h this week, 5.1 h last week')
  assert.equal(view.tests.title, 'Wall time from each test command to its result: includes lock waits and permission ' +
    'prompts. Overlapping or parallel runs add their waits together. This week: 40 runs, 6 over 3 min, ' +
    '2 started in the background (not timed).')
  assert.equal(page.tokensView(tested(zero, { ...zero, testHours: 1, testRuns: 2 })).tests.text,
    'waiting on tests (wall): 0.0 h this week, 1.0 h last week')
})

test('tokens: nothing without a summary; a week with no output yet says so', () => {
  assert.equal(page.tokensView(undefined), null)
  assert.equal(page.tokensView(null), null)
  assert.equal(page.tokensView({ ...TOKENS, weeks: [] }), null)
  const quiet = { ...TOKENS.weeks[0], ratio: null, output: 0, input: 0, calls: 0, inputPerCallMedian: null,
    inputPerCallP90: null, compactions: 0, compactionPre: 0 }
  const view = page.tokensView({ ...TOKENS, weeks: [quiet, ...TOKENS.weeks.slice(1)], cache: [],
    categories: { thisWeek: [], lastWeek: [] } })
  assert.equal(view.headline, 'No output yet this week')
  assert.equal(view.detail, '0 input · 0 output')
  assert.equal(view.compactions, null)
  assert.deepEqual(view.categories, [])
  assert.equal(view.cacheText, '')
})

// A DOM just big enough for renderTokens: elements by id, children, attributes, text.
const fakeDom = ids => {
  const parents = new WeakMap()
  class FakeNode {}
  class FakeText extends FakeNode { constructor(text) { super(); this.textContent = text } }
  class FakeElement extends FakeNode {
    constructor(tag) { super(); this.tag = tag; this.children = []; this.attributes = {}; this.hidden = false; this.className = ''
      this.style = { setProperty: () => {} }; this.classList = { toggle: () => {} } }
    setAttribute(key, value) { this.attributes[key] = value }
    addEventListener(kind, run) { (this.listeners ??= {})[kind] = run }
    append(child) { this.children.push(child); parents.set(child, this) }
    removeChild(child) {
      if (child.contains(doc.activeElement)) doc.activeElement = doc.body
      this.children.splice(this.children.indexOf(child), 1)
    }
    before(...nodes) { const list = parents.get(this).children; list.splice(list.indexOf(this), 0, ...nodes) }
    after(...nodes) { const list = parents.get(this).children; list.splice(list.indexOf(this) + 1, 0, ...nodes) }
    getBoundingClientRect() { return { top: 10, bottom: 30 } }
    replaceChildren() {
      if (doc.activeElement !== this && this.contains(doc.activeElement)) doc.activeElement = doc.body
      this.children = []
    }
    getAttribute(key) { return this.attributes[key] ?? null }
    contains(node) { return nodesIn(this, n => n === node).length > 0 }
    querySelectorAll(selector) {
      assert.equal(selector, '[data-focus]')
      return nodesIn(this, n => n.attributes?.['data-focus'] !== undefined)
    }
    closest(selector) {
      if (selector === 'dd') return this.tag === 'dd' ? this : parents.get(this)?.closest(selector)
      assert.equal(selector, '[data-focus-row]')
      return this.getAttribute('data-focus-row') !== null ? this : parents.get(this)?.closest(selector)
    }
    focus() { doc.activeElement = this }
    get textContent() { return this.children.map(c => c.textContent).join('') }
  }
  const byId = Object.fromEntries(ids.map(id => [id, new FakeElement('dl')]))
  const doc = { body: new FakeElement('body'), documentElement: { clientHeight: 820 },
    getElementById: id => byId[id] ?? null, createElement: tag => new FakeElement(tag),
    createTextNode: text => new FakeText(text) }
  return { Node: FakeNode, document: doc, byId }
}
const withDom = (dom, run) => {
  const saved = { Node: globalThis.Node, document: globalThis.document }
  Object.assign(globalThis, { Node: dom.Node, document: dom.document })
  try { run() } finally { Object.assign(globalThis, saved) }
}

test('renderTokens: drawn from the block, hidden with its title when the block is absent or null', () => {
  const dom = fakeDom(['tokens', 'tokens-title'])
  withDom(dom, () => {
    page.renderTokens(board([]))
    assert.equal(dom.byId.tokens.hidden, true)
    assert.equal(dom.byId['tokens-title'].hidden, true)
    assert.equal(dom.byId.tokens.children.length, 0)
    page.renderTokens({ ...board([]), tokens: TOKENS })
    assert.equal(dom.byId.tokens.hidden, false)
    assert.equal(dom.byId['tokens-title'].hidden, false)
    // The ratio and its weeks show; the rest waits behind More detail (the user 2026-11-12), a click opens, another shuts.
    const text = () => dom.byId.tokens.textContent
    assert.ok(text().includes('147 input tokens per output token this week'))
    assert.ok(text().includes('More detail'))
    assert.ok(!text().includes('Content this week (estimate: split by size)'))
    assert.ok(!text().includes(TOKENS_FOOTNOTE))
    const find = node => node.attributes && node.attributes['data-focus'] === 'fold:tokens' ? node
      : (node.children || []).map(find).find(Boolean)
    find(dom.byId.tokens).listeners.click({ stopPropagation() {} })
    assert.ok(text().includes('Content this week (estimate: split by size)'))
    assert.ok(text().includes(TOKENS_FOOTNOTE))
    find(dom.byId.tokens).listeners.click({ stopPropagation() {} })
    assert.ok(!text().includes(TOKENS_FOOTNOTE))
    page.renderTokens({ ...board([]), tokens: TOKENS })
    page.renderTokens({ ...board([]), tokens: null })
    assert.equal(dom.byId.tokens.hidden, true)
    assert.equal(dom.byId.tokens.children.length, 0)
  })
})

test('renderTokens: an older page without #tokens draws nothing and throws nothing', () => {
  const dom = fakeDom([])
  withDom(dom, () => assert.doesNotThrow(() => page.renderTokens({ ...board([]), tokens: TOKENS })))
})

// j377 G10: answers the coordinator relayed for you, kept on the board until you have seen them.
const RELAYED_AT = new Date(2026, 11, 8, 21, 5).toISOString() // a Tuesday, 21:05 local
const relayed = over => ({ session: 'guns', sessionId: 'guns-id', ask: 1, question: 'Which one?', words: 'B, yes.\nThen C.',
  recorder: 'terrain', at: RELAYED_AT, ...over })

test('relayedText gives one line per relayed answer, words collapsed', () => {
  const line = page.relayedText(relayed())
  assert.equal(line, 'guns a1: "B, yes. Then C." (terrain, Tue 21:05)')
  assert.ok(!line.includes('\n'))
  assert.ok(page.relayedText(relayed({ recorder: null })).includes('(recorder unknown, '))
  assert.ok(page.relayedText(relayed({ at: 'x' })).endsWith(', x)')) // unparseable time: shown as given (T8-m4)
})

test('the board lists relayed answers under Needs you and hides the list when none', () => {
  const dom = fakeDom(['needs-relayed'])
  const list = dom.byId['needs-relayed']
  withDom(dom, () => {
    page.renderRelayed({ ...board([]), relayedAnswers: [relayed()] })
    assert.equal(list.hidden, false)
    assert.equal(list.children.length, 2)
    assert.equal(list.children[0].textContent, 'Relayed answers')
    assert.equal(list.children[1].textContent, page.relayedText(relayed()))
    page.renderRelayed({ ...board([]), relayedAnswers: [] })
    assert.equal(list.hidden, true)
    assert.equal(list.children.length, 0)
    page.renderRelayed({ ...board([]), relayedAnswers: [relayed()] })
    page.renderRelayed(board([]))
    assert.equal(list.hidden, true)
    page.renderRelayed(null)
    assert.equal(list.hidden, true)
  })
})

// The fault: a choice the user never made drawn under their own relayed words.
test('what was decided for the user stands under its own head, before the relayed answers', () => {
  const dom = fakeDom(['needs-relayed'])
  const decided = { session: 'guns', sessionId: 'guns-id', ask: 2, question: 'Which\nsight?', option: 'The <b>scope</b>', reason: 'x',
    state: 'not read', at: RELAYED_AT }
  withDom(dom, () => page.renderRelayed({ ...board([]), decidedAnswers: [decided], relayedAnswers: [relayed()],
    decidedSince: { since: RELAYED_AT, count: 3, taste: 1 } }))
  assert.deepEqual(dom.byId['needs-relayed'].children.map(row => row.textContent), [
    'Decided for you since Tue 21:05: 3, taste 1: digest', 'Decided for you',
    'guns a2: Which sight? -> The <b>scope</b> (not read, Tue 21:05)', 'Relayed answers', page.relayedText(relayed())])
})

// The fault: days of decisions push the rest of the side bar down.
test('decided rows past the board\'s cap are counted, the newest drawn', () => {
  const dom = fakeDom(['needs-relayed'])
  const rows = [1, 2, 3].map(ask => ({ session: 'guns', sessionId: 'g', ask, question: 'Q', option: 'O', reason: 'x',
    state: 'read', at: RELAYED_AT }))
  const drawn = over => {
    withDom(dom, () => page.renderRelayed({ ...board([]), decidedAnswers: rows, ...over }))
    return dom.byId['needs-relayed'].children.map(row => row.textContent.split(':')[0])
  }
  assert.deepEqual(drawn({ decidedMost: 2 }), ['Decided for you', 'guns a2', 'guns a3', '+1 more'])
  assert.deepEqual(drawn({}), ['Decided for you', 'guns a1', 'guns a2', 'guns a3']) // older data
})

test('relayed answers: markup in the words shows as literal text, never as elements', () => {
  const dom = fakeDom(['needs-relayed'])
  const words = '<img src=x onerror="alert(1)"><b>yes</b>'
  withDom(dom, () => page.renderRelayed({ ...board([]), relayedAnswers: [relayed({ words, recorder: '<i>co</i>' })] }))
  const row = dom.byId['needs-relayed'].children[1]
  assert.ok(row.textContent.includes(`"${words}"`))
  assert.ok(row.textContent.includes('(<i>co</i>, '))
  assert.ok(row.children.length > 0 && row.children.every(child => child.tag === undefined), 'text nodes only')
})

test('relayed answers: an older page without #needs-relayed draws nothing and throws nothing', () => {
  withDom(fakeDom([]), () => assert.doesNotThrow(() => page.renderRelayed({ ...board([]), relayedAnswers: [relayed()] })))
})

// The top of the board (the user, 2026-10-30): short counts, no legend, the places' count alone, usage on one line.
const USAGE_RESET = new Date(Date.UTC(2026, 9, 30, 22, 0)).toISOString()

test('the usage line: 5 h, today, week, in that order, each its number alone; what it means goes in its title', () => {
  const pace = { used: 39.6, gone: 15, by: 24, over: true, days: 7 }
  const items = page.usageItems({ percentUsed: 12.4, resetsAt: USAGE_RESET }, { usedToday: 10, budget: 16, weekDays: 7 }, pace, 2, false)
  assert.deepEqual(items.map(i => [i.label, i.value]), [['5h', 12], ['Today', 63], ['Week', 40]])
  assert.match(items[0].title, /^5 h: 12\.4%, resets \d\d:\d\d$/)
  assert.equal(items[1].title, "Today: 0.6 days' worth used")
  assert.equal(items[2].title, 'Week: 39.6% used; 1.7 days ahead of even pace (7 days, 2 accounts)')
  assert.deepEqual(items.map(i => i.warn), [false, false, true])
  assert.equal(items[2].mark, 0.15)
})

test('the usage line: what is unknown is left out, a day over its budget warns, a budget off still shows the use', () => {
  assert.deepEqual(page.usageItems(null, null, null, 0, false), [])
  const over = page.usageItems(null, { usedToday: 22, budget: 16, weekDays: 7 }, null, 0, false)
  assert.deepEqual([over[0].value, over[0].fraction, over[0].warn], [138, 1, true])
  const off = page.usageItems(null, { usedToday: 3, budget: null, weekDays: 0 }, null, 0, false)
  assert.deepEqual([off[0].value, off[0].fraction, off[0].title], [3, 0.03, 'Today: 3%, budget off'])
  assert.equal(page.usageItems({ percentUsed: 90, resetsAt: null }, null, null, 0, false)[0].warn, true)
  assert.equal(page.usageItems(null, null, { used: 5, gone: null, by: null, over: false, days: 7 }, 0, true)[0].warn, true)
})

test('the readout at rest: the kinds in short words, a kind with none left out, no legend among them', () => {
  const b = board([
    session({ name: 'work', id: 'w', isBusy: true, state: 'busy', idleMinutes: null, agents: 2 }),
    session({ name: 'held', id: 'h', cleared: { left: 1, count: 1, tasks: '', grantedAt: NOW_ISO() } }),
    session({ name: 'next', id: 'n', status: status({ next: ['x'] }) }),
    session({ name: 'none', id: 'e' }),
  ])
  assert.deepEqual(page.readoutWords(b, 3), ['1 busy', '3 need you', '1 cleared', '1 queued', '1 no tasks', '2 agents'])
  assert.deepEqual(page.readoutWords(board([session({ name: 'work', id: 'w', isBusy: true, state: 'busy', idleMinutes: null })]), 1),
    ['1 busy', '1 needs you'])
  assert.deepEqual(page.readoutWords(board([]), 0), [])
})

test('the graph says who holds a place: why, for the readout and the Places title; none for a session without one', () => {
  assert.equal(page.placeWhy(session({ place: 'busy' })), 'holds a place: busy')
  assert.match(page.placeWhy(session({ place: 'spoken', spokenAt: NOW_ISO() })), /^holds a place: you spoke \d\d:\d\d$/)
  assert.equal(page.placeWhy(session({})), '')
})

test('the top of the page carries no legend and no holder names; the details have their own Usage section below', () => {
  const fs = require('node:fs')
  const path = require('node:path')
  const dir = path.join(__dirname, '..', '..', 'coordinator', 'dashboard')
  const js = dashSource()
  const html = fs.readFileSync(path.join(dir, 'index.html'), 'utf8')
  const rest = js.slice(js.indexOf('const legend ='), js.indexOf('// ---- Needs you'))
  assert.doesNotMatch(rest, /h\('span\.what'[^)]*legend/)
  assert.match(rest, /out\.title = legend/)
  const gauges = js.slice(js.indexOf('const renderGauges'), js.indexOf("fill(byId('gauges')"))
  assert.doesNotMatch(gauges, /paceText|\.resetsAt|used\.text/)
  assert.ok(html.indexOf('id="usage"') > html.indexOf('id="side"') && html.indexOf('id="usage"') < html.indexOf('id="accounts"'))
})

test("needs you (j649): an overdue handover is the coordinator's, no Needs you item; its job's tag warns", () => {
  const item = over => ({ kind: 'handover', session: 'g', name: 'guns', jobs: [7], what: 'fit', since: NOW_ISO(), hours: 48,
    overdue: true, needsYou: false, answered: false, ...over })
  const asks = [{ id: 1, why: 'which barrel?', at: NOW_ISO() }]
  // Older data still says needsYou: true; the page lists it no more.
  for (const stuck of [[item({})], [item({ overdue: undefined, needsYou: true })]]) {
    const b = { ...board([session({ name: 'guns', id: 'g', asks })]), stuck }
    const needs = page.needsOf(b)
    assert.deepEqual(needs.map(n => n.question), ['which barrel?'])
    assert.equal(page.needCount(page.needGroups(needs)[0].needs), '1 question')
  }
  const b = { ...board([session({ name: 'guns', id: 'g' })]), stuck: [item({}), item({ jobs: [8], overdue: false })] }
  const tags = id => page.jobTags(aJob({ id, owner: { id: 'g', name: 'guns' }, stageAt: ago(0) }), b).filter(t => t.text === 'unpicked 48h')
  assert.deepEqual([tags(7), tags(8)].map(found => found.map(t => Boolean(t.warn))), [[true], [false]])
})

// ---- j105 T2: the board's structure and style (design 2026-11-12, D1-D10, D13-D15) ------------------------------

const dashFile = name => require('node:fs').readFileSync(
  require('node:path').join(__dirname, '..', '..', 'coordinator', 'dashboard', name), 'utf8')
const idAt = (html, id) => html.indexOf(`id="${id}"`)
const inOrder = (html, ids) => ids.every((id, i) => idAt(html, id) > (i ? idAt(html, ids[i - 1]) : 0))
// The stylesheet without its comments: a rule named in a comment is not a rule.
const rulesOf = css => css.split('/*').map((part, i) => (i ? part.slice(part.indexOf('*/') + 2) : part)).join('')

test('the board reads head, needs you, sessions, tasks, usage and system, top to bottom (j105 D1)', () => {
  const html = dashFile('index.html')
  assert.ok(inOrder(html, ['head', 'live', 'needs', 'sessions', 'jobs', 'side', 'foot']))
  // The header keeps what the owner acts on (D7); a warning line of its own under the coordinator's (D8).
  assert.ok(inOrder(html, ['head', 'project', 'roadmap', 'clock', 'stale-row', 'coordinator', 'trouble', 'day', 'gauges', 'filter', 'beat', 'needs']))
  // The running-sessions graph: a full-width band of its own under the header, above Needs you (the user, 2026-11-13, j127).
  assert.ok(inOrder(html, ['beat', 'live', 'graph', 'bars', 'agents-strip', 'readout', 'needs']))
  // Not running as a fold at the foot of Sessions (D9); projects under Tasks (D10).
  assert.ok(inOrder(html, ['sessions', 'groups', 'gone-box', 'gone-title', 'gone', 'jobs']))
  assert.ok(inOrder(html, ['jobs', 'jobs-title', 'jobs-body', 'projects', 'projects-title', 'projects-rows', 'side']))
  assert.equal(idAt(html, 'side-title'), -1, 'no Heartbeat heading')
  assert.ok(html.includes('<details class="fold" id="gone-box" hidden>'))
  assert.ok(html.includes('<summary id="gone-title">'))
})

test('usage and tokens show; the maintenance facts sit in one System fold, shut until opened (j105 D5)', () => {
  const html = dashFile('index.html')
  assert.ok(inOrder(html, ['side', 'usage-title', 'usage', 'tokens-title', 'tokens', 'system', 'system-title', 'mod', 'tests',
    'log-box', 'motion', 'work-week', 'day-mode', 'open-all', 'theme-row', 'accounts-title', 'accounts', 'foot']))
  const start = html.indexOf('<details class="fold" id="system">')
  assert.ok(start > idAt(html, 'tokens'), 'System is a fold, with no open attribute')
  const fold = html.slice(start, html.indexOf('</section>', start))
  for (const id of ['mod', 'tests', 'log-box', 'motion', 'accounts']) assert.ok(fold.includes(`id="${id}"`), id)
  assert.ok(fold.trimEnd().endsWith('</details>'), 'the fold closes the section')
  assert.ok(html.includes('<summary id="system-title">System</summary>'))
})

test('default workspace sections have no boxes or corner brackets and reserve the amber edge for Needs you', () => {
  const [base, skins] = dashFile('style.css').split('/* skins:begin')
  assert.ok(skins.includes('.label::after') && skins.includes(':root:is([data-theme='))
  const css = rulesOf(base)
  const html = dashFile('index.html')
  assert.ok(!css.includes('.win'), 'no window box rule')
  assert.ok(!html.includes('class="win'), 'no window box')
  assert.ok(!css.includes('--bracket'), 'no bracket sizes')
  assert.equal(/[.]w-[a-z]+[^\s{},]*::(before|after)/.test(css), false, 'no corner bracket on a section')
  assert.ok(!css.includes('text-transform: uppercase'))
  assert.ok(!css.includes('letter-spacing'))
  assert.equal(/[.]label::after/.test(css), false, 'no rule trailing a label')
  assert.ok(!css.includes('var(--window)'), 'the window ground went with the boxes')
  const needs = ruleOf(css, '.w-needs.has-items')
  assert.ok(needs.includes('border-inline-start: 3px solid var(--amber)'))
  assert.ok(needs.includes('background: color-mix(in srgb, var(--amber) 8%, var(--workspace-panel))'))
  assert.ok(ruleOf(css, '.w-needs .row-top > .state').includes('white-space: normal'))
  assert.ok(ruleOf(css, '.w-needs .row::before').includes('content: none'))
  assert.equal(/:is[(][[]data-theme/.test(css), false, 'no per-theme override block: the type is the same in every theme')
})

test('workspace puts questions before the graph and moves tasks to a third column on wide screens', () => {
  const css = rulesOf(dashFile('style.css'))
  assert.match(css, /grid-template-areas: "head" "needs" "live" "sessions" "jobs" "side" "foot"/)
  const wide = css.slice(css.indexOf('@media (min-width: 760px)'))
  assert.match(wide, /"head head"\s+"needs sessions"\s+"live sessions"\s+"side sessions"\s+". sessions"\s+". jobs"\s+"foot foot"/)
  assert.match(wide, /grid-template-columns: minmax[(]300px, 31%[)] minmax[(]0, 1fr[)]/)
  const desktop = wide.slice(wide.indexOf('@media (min-width: 1210px)'))
  assert.match(desktop, /"head head head"\s+"needs sessions jobs"\s+"live sessions jobs"\s+"side sessions jobs"/)
  assert.match(desktop, /grid-template-columns: minmax[(]320px, 26%[)] minmax[(]0, 1fr[)] minmax[(]300px, 25%[)]/)
  assert.ok(ruleOf(css, '.w-sessions').includes('container-type: inline-size'))
  assert.ok(ruleOf(css, '.w-sessions .row-name + .row-top > :is(.state, .counts)').includes('overflow-wrap: anywhere'))
  assert.ok(css.includes('@container (min-width: 540px)'))
  assert.equal(/[.]graph-box [{][^}]*height/.test(wide), false, 'the graph is one height at every width')
  assert.match(css, /[.]graph-box [{][^}]*height: 88px/)
  assert.equal(/[.]graph-box [{][^}]*border:/.test(css), false, 'the graph is unframed')
})

test('Not running wraps unbroken names before they can cover Reopen or the next column', () => {
  const css = dashFile('style.css')
  const name = ruleOf(css, '.gone .name')
  assert.ok(name.includes('white-space: normal;') && name.includes('overflow-wrap: anywhere;'), name)
  assert.ok(ruleOf(css, '.ctl, .toggle, .theme-switch button').includes('white-space: nowrap;'))
})

test('folds and long text: a closed task title takes two lines, an asleep row wraps its state, a summary takes focus', () => {
  const css = rulesOf(dashFile('style.css'))
  assert.match(css, /[.]job-title[[]aria-expanded="false". [{][^}]*-webkit-line-clamp: 2/)
  // A folded session row shows three whole lines, margins and mixed font sizes included (j308 I-1): a line clamp,
  // never a height that cuts a line through.
  const folded = ruleOf(dashFile('style.css'), '.row.folded .row-body')
  assert.ok(folded.includes('-webkit-line-clamp: 3;') && folded.includes('display: -webkit-box;') && !folded.includes('max-height'), folded)
  assert.match(css, /[.]row-top[.]wraps > [.]state [{][^}]*white-space: normal/)
  const focus = ruleOf(css, '.board :is(input, button, summary, a, [tabindex]):focus-visible')
  assert.ok(focus.includes('outline: 2px solid var(--accent)') && focus.includes('outline-offset: 2px'))
  assert.ok(ruleOf(css, '.board .bar:focus-visible').includes('outline-offset: -2px'))
  assert.ok(css.includes('@media (forced-colors: active)') && css.includes('@media (prefers-reduced-motion: reduce)'))
  // Inside the fold a test flag is bold text: amber is the owner's colour alone (D4).
  assert.match(css, /#tests [.]warn [{] color: var[(]--text[)]; font-weight: var[(]--bold[)]/)
  // The ghost grey marks, it never colours text (D22).
  for (const rule of ['.steps li::before', '.log-lines time', '.filter::placeholder'])
    assert.equal(css.slice(css.indexOf(rule + ' {')).split('}')[0].includes('--ghost'), false, rule)
})

test('troubleLines: a wake hold and a board error, one line each, for the header (j105 D8)', () => {
  const now = Date.parse('2026-11-12T10:00:00Z')
  const mod = over => ({ writtenAt: new Date(now).toISOString(), holdUntil: null, ...over })
  assert.deepEqual(page.troubleLines(null, null, now), [])
  assert.deepEqual(page.troubleLines(mod({}), null, now), [])
  assert.deepEqual(page.troubleLines(mod({ holdUntil: new Date(now - 60_000).toISOString() }), null, now), [], 'a hold that passed')
  const held = page.troubleLines(mod({ holdUntil: new Date(now + 3600_000).toISOString() }), 'board --json exited 2', now)
  assert.equal(held.length, 2)
  assert.match(held[0], /^Wakes held until [0-9][0-9]:[0-9][0-9], usage limit$/)
  assert.equal(held[1], 'Board: board --json exited 2')
  assert.deepEqual(page.troubleLines(null, 'no JSON', now), ['Board: no JSON'])
})

test('goneMark: a closed session whose conversation file is gone gets a quiet marker and no reopen (j157)', () => {
  assert.deepEqual(page.goneMark({ id: 'u1', name: 'ui', transcriptGone: true }), {
    text: 'transcript gone',
    title: 'Its conversation file is gone: sessions.py recover-prompt u1 rebuilds a starting prompt, or forget it.' })
  assert.equal(page.goneMark({ id: 'u', name: 'ui' }), null)
  assert.equal(page.goneMark({ id: 'u', name: 'ui', transcriptGone: false }), null)
  assert.equal(page.goneMark({ id: 'abcdef123456', name: null, transcriptGone: true }).title.includes('recover-prompt abcdef123456 '), true)
  const js = dashSource()
  const row = js.slice(js.indexOf('const goneRow'), js.indexOf('const spaceGroup = ('))
  assert.ok(row.includes('goneMark(g)'), 'the row asks goneMark')
  assert.ok(row.includes("h('span.dim'") || row.includes("h('span.muted'"), 'quiet style, no new colour')
  assert.ok(row.includes('vscode && !mark'), 'a gone one offers no reopen')
})

test('goneSummary: the Not running fold says how many, and how many of them hold work; nothing for none (j105 D8, D9)', () => {
  assert.equal(page.goneSummary(3, 0), 'Not running 3')
  assert.equal(page.goneSummary(1, 0), 'Not running 1')
  assert.equal(page.goneSummary(0, 0), '')
  // Open or queued work is listed inside the fold: the shut fold's summary says it is there.
  assert.equal(page.goneSummary(3, 2), 'Not running 3, 2 hold work')
  assert.equal(page.goneSummary(3, 1), 'Not running 3, 1 holds work')
  const js = dashSource()
  assert.ok(js.includes('goneSummary(gone.length - unstarted, gone.filter(g => g.open || g.queued).length, unstarted)'))
})

// j404 Task 5: sessions the coordinator opened nest under the session that opened them.
const family = () => [
  { id: 'a', name: 'lead', parent: null, opened: null },
  { id: 'b', name: 'other', parent: null, opened: null },
  { id: 'c', name: 'kid', parent: 'a', opened: 'running' },
  { id: 'd', name: 'grandkid', parent: 'c', opened: 'opening' },
  { id: 'e', name: 'orphan', parent: 'co', opened: 'running' }, // the coordinator is the header, not a row
]

test('renders a child row under its parent', () => {
  const rows = page.nestRows(family())
  assert.deepEqual(rows.map(r => [r.item.id, r.depth, r.root.id]),
    [['a', 0, 'a'], ['c', 1, 'a'], ['d', 2, 'a'], ['b', 0, 'b'], ['e', 0, 'e']])
  // Closed sessions nest the same way.
  assert.deepEqual(page.nestRows([{ id: 'x', parent: 'p', opened: 'running' }, { id: 'p', parent: null, opened: null }])
    .map(r => [r.item.id, r.depth]), [['p', 0], ['x', 1]])
  assert.equal(page.nestedClass(0), '')
  assert.equal(page.nestedClass(1), '.nested.depth-1')
  assert.equal(page.nestedClass(9), '.nested.depth-4')
  const js = dashSource()
  assert.ok(js.includes('groupNested(list, group.kind)'), 'the kind groups draw the nested order')
  assert.ok(js.includes('nestRows(gone)') || js.includes('nestRows(board.notRunning'), 'the Not running list too')
  assert.ok(js.includes('nestedClass(depth)'), 'a row takes its depth class')
  assert.match(require('node:fs').readFileSync(require('node:path').join(__dirname, '..', '..', 'coordinator', 'dashboard', 'style.css'), 'utf8'),
    /\.nested\.depth-1/)
})

test('renders did not start at top level', () => {
  const rows = page.nestRows([
    { id: 'a', parent: null, opened: null },
    { id: 'c', parent: 'a', opened: 'did not start' },
    { id: 'b', parent: null, opened: null },
  ])
  assert.deepEqual(rows.map(r => [r.item.id, r.depth]), [['a', 0], ['c', 0], ['b', 0]])
  // A cycle of parents never loops or drops a row.
  const loop = page.nestRows([{ id: 'x', parent: 'y', opened: 'running' }, { id: 'y', parent: 'x', opened: 'running' }])
  assert.deepEqual(loop.map(r => r.item.id).sort(), ['x', 'y'])
  // A row that is its own parent is a top row, drawn once (review M2).
  assert.deepEqual(page.nestRows([{ id: 's', parent: 's', opened: 'running' }]).map(r => [r.item.id, r.depth]), [['s', 0]])
})

test('groupNested: a child of another kind stays with its root and is counted there (review M1)', () => {
  const root = session({ id: 'r', name: 'root', isBusy: true, state: 'busy', idleMinutes: null })
  const kid = session({ id: 'k', name: 'kid', parent: 'r', opened: 'running' }) // idle, no work: kind empty
  const b = board([root, kid])
  assert.equal(page.kindOf(kid, b), 'empty')
  assert.deepEqual(page.groupNested([root, kid], 'busy').map(r => [r.item.id, r.depth]), [['r', 0], ['k', 1]])
  assert.deepEqual(page.groupNested([root, kid], 'empty'), [])
})

test('spaceRows: a running child of a gone parent nests under it in the space group (review I1)', () => {
  const group = { name: 'Game', purpose: '', needs: 0,
    running: [session({ id: 'k', name: 'kid', parent: 'p', opened: 'running' }), session({ id: 'o', name: 'other', parent: null })],
    gone: [{ id: 'p', name: 'parent', open: 1, doing: null, parent: null, opened: null }] }
  assert.deepEqual(page.spaceRows(group).map(r => [r.item.id, r.depth, r.running]),
    [['o', 0, true], ['p', 0, false], ['k', 1, true]])
})

test('otherParent: the parent name when the parent sits in the other list, else null (review I1)', () => {
  const up = { id: 'u', name: 'up', parent: null, opened: null }
  const down = { id: 'd', name: null, parent: null, opened: null }
  const b = { sessions: [session({ id: 'a', name: 'alive', parent: 'd' }), session({ id: 'a2', name: 'alive2', parent: 'a' }),
    session({ id: 'a3', name: 'lost', parent: 'zz' }), session({ id: 'a4', name: 'self', parent: 'a4' }), session({ id: 'u2', name: 'x', parent: 'u' })],
  notRunning: [{ ...down, id: 'abcdef123456' }, up, { id: 'g1', name: 'gone kid', open: 0, doing: null, parent: 'a', opened: 'running' },
    { id: 'g2', name: 'never', open: 0, doing: null, parent: 'a', opened: 'did not start' }] }
  const alive = b.sessions[0]
  assert.equal(page.otherParent({ ...alive, parent: 'abcdef123456' }, b), 'abcdef12', 'a nameless parent: its short id')
  assert.equal(page.otherParent(b.sessions[4], b), 'up', 'a running child, parent closed')
  assert.equal(page.otherParent(b.notRunning[2], b), 'alive', 'a closed child, parent running')
  assert.equal(page.otherParent(b.sessions[1], b), null, 'parent in the same list')
  assert.equal(page.otherParent(b.sessions[2], b), null, 'parent missing (the coordinator)')
  assert.equal(page.otherParent(b.sessions[3], b), null, 'its own parent')
  assert.equal(page.otherParent(b.notRunning[3], b), null, 'did not start: never under anyone')
  assert.equal(page.otherParent(session({ id: 'n' }), b), null, 'no parent')
})

test('goneRow through h(): the nested class is one combined class string, the under marker shows (review M3)', () => {
  const dom = fakeDom([])
  withDom(dom, () => {
    const kid = { id: 'c', name: 'kid', open: 0, doing: null, parent: 'p', opened: 'running' }
    assert.equal(page.goneRow(kid, 'li.row.gone', 2).className, 'row gone nested depth-2')
    assert.equal(page.goneRow(kid, 'li', 1).className, 'nested depth-1')
    assert.equal(page.goneRow(kid, 'li', 0).className, '')
    assert.ok(page.goneRow(kid, 'li', 0, 'parent').textContent.includes('under parent'))
    assert.ok(!page.goneRow(kid, 'li', 0).textContent.includes('under'))
  })
})

test('sessionRow through h(): the under marker shows in the row, folded or asleep, and only when given (T5-RR-m1)', () => {
  const dom = fakeDom([])
  withDom(dom, () => {
    const asleepKid = session({ id: 'k1', name: 'kid', state: 'idle', idleMinutes: 600 })
    const awake = session({ id: 'k2', name: 'kid2', state: 'working', isBusy: true, idleMinutes: 0 })
    for (const s of [asleepKid, awake]) {
      const b = board([s])
      assert.ok(page.sessionRow(s, b, new Set(), false, 1, 'parent').textContent.includes(' under parent'), `${s.id} shows it`)
      assert.ok(!page.sessionRow(s, b, new Set(), false, 1, null).textContent.includes('under'), `${s.id} none without`)
      assert.ok(page.sessionRow(s, b, new Set(), false, 1, null).className.includes('nested depth-1'), `${s.id} nested class`)
    }
  })
})

// Spec G4: a session titled like a shell command never rides inside a printed command; an odd id gives a placeholder.
test('goneMark: its commands name the session by its id, never by its name', () => {
  const id = '5061669f-b8b8-4b80-be10-20554cbb8a6c'
  const names = ['x" & calc & "', '$(calc)', '`calc`', 'calc' + String.fromCharCode(10) + '$(calc)',
    'x' + String.fromCharCode(0x2018) + '; calc; ' + String.fromCharCode(0x2019)]
  for (const name of names) {
    const lost = page.goneMark({ id, name, transcriptGone: true })
    const unstarted = page.goneMark({ id, name, opened: 'did not start' })
    assert.ok(lost.title.includes(`sessions.py recover-prompt ${id} `), lost.title)
    assert.equal(unstarted.forget, `forget ${id}`)
    const pieces = name.split(String.fromCharCode(10)).join(' ').split(' ').filter(piece => piece && piece !== '"')
    for (const text of [lost.title, unstarted.forget, unstarted.title]) for (const piece of pieces) assert.ok(!text.includes(piece), `${piece} in ${text}`)
  }
  assert.equal(page.goneMark({ id: 'x;calc', name: 'w', opened: 'did not start' }).forget, 'forget <its id>')
})

test('a did-not-start row has no reopen button and says forget ID', () => {
  const mark = page.goneMark({ id: 'u1', name: 'kid', opened: 'did not start' })
  assert.equal(mark.text, 'did not start')
  assert.equal(mark.forget, 'forget u1')
  assert.equal(page.goneMark({ id: 'abcdef123456', name: null, opened: 'did not start' }).forget, 'forget abcdef123456')
  assert.equal(page.goneMark({ id: 'u1', name: 'kid', opened: 'running' }), null)
  const js = dashSource()
  const row = js.slice(js.indexOf('const goneRow'), js.indexOf('const spaceGroup = ('))
  assert.ok(row.includes('vscode && !mark'), 'a mark hides reopen')
  assert.ok(row.includes('mark.forget'), 'the row says the forget')
})

test('not-running summary counts did-not-start apart', () => {
  assert.equal(page.goneSummary(2, 0, 1), 'Not running 2, 1 did not start')
  assert.equal(page.goneSummary(0, 0, 3), 'Not running, 3 did not start')
  assert.equal(page.goneSummary(2, 1, 1), 'Not running 2, 1 did not start, 1 holds work')
  assert.equal(page.goneSummary(0, 0, 0), '')
  const js = dashSource()
  assert.ok(js.includes("g.opened === 'did not start'"), 'the page splits them out')
})

test('projectRowFacts: the counts beside the name, the other facts under it, never "no date" (j105 D10)', () => {
  const phases = 'analysis 3/3 · design 5/9 · build 6/19'
  assert.deepEqual(page.projectRowFacts(aProject()), { counts: '14/31 45%', meta: [phases, 'on track', 'due 2027-03-01 (ISO audit) · 41 d'] })
  assert.deepEqual(page.projectRowFacts(aProject({ state: 'no date', due: null, dueWhy: '', daysLeft: null, elapsed: null })),
    { counts: '14/31 45%', meta: [phases] })
  assert.deepEqual(page.projectRowFacts(aProject({ state: 'no date', due: null, daysLeft: null, phases: [] })), { counts: '14/31 45%', meta: [] })
  // Nothing counted: no counts fact, so every fact stays under the name.
  assert.deepEqual(page.projectRowFacts(aProject({ state: 'no tasks yet', percent: null, done: 0, counted: 0, phases: [] })),
    { counts: '', meta: ['no tasks yet', 'due 2027-03-01 (ISO audit) · 41 d'] })
  assert.equal(page.projectLeadLine(aProject()), 'Lead: guns')
  assert.equal(page.projectLeadLine(aProject({ lead: null })), 'No lead')
})

test('systemTitle: the fold says when the tests line inside it carries a flag or a failed run (j105 D5)', () => {
  const tests = over => ({ root: 'C:/x', updated: '2026-11-12', budgetMinutes: 12, checked: null,
    lastFull: { at: '2026-11-12T08:00:00Z', minutes: 11.2, passed: true },
    flags: { overBudget: [], slower: [], fellBack: 0, fellBackTop: [], checkDue: false }, ...over })
  const flags = over => ({ ...tests({}).flags, ...over })
  assert.equal(page.systemTitle(null), 'System')
  assert.equal(page.systemTitle(undefined), 'System')
  assert.equal(page.systemTitle(tests({})), 'System')
  assert.equal(page.systemTitle(tests({ lastFull: null })), 'System')
  assert.equal(page.systemTitle(tests({ lastFull: { at: '2026-11-12T08:00:00Z', minutes: 11.2, passed: false } })), 'System, tests flagged')
  for (const flagged of [{ overBudget: ['full'] }, { slower: ['root'] }, { fellBack: 2 }, { checkDue: true }])
    assert.equal(page.systemTitle(tests({ flags: flags(flagged) })), 'System, tests flagged', JSON.stringify(flagged))
})

test('systemOpens: the fold opens itself once, when the header starts pointing at an account below', () => {
  const note = 'New account: track it under Accounts below'
  assert.equal(page.systemOpens(null, note), true)
  assert.equal(page.systemOpens(note, note), false, 'shut by the viewer, it stays shut')
  assert.equal(page.systemOpens(note, null), false, 'never closes itself')
  assert.equal(page.systemOpens(null, null), false)
})

test('footLines: nothing while the data is fresh; the alarm and what to check when it is stale or missing', () => {
  assert.equal(page.footLines(true, false, 1), null)
  assert.equal(page.footLines(false, true, null), null, 'no data at all: the notice above says it')
  const stale = page.footLines(true, true, 7)
  assert.equal(stale.flag, 'No update for 7 min')
  assert.match(stale.text, /^The coordinator mod writes this at least every two minutes/)
  assert.equal(page.footLines(true, true, null).flag, 'No data yet')
  const css = rulesOf(dashFile('style.css'))
  assert.match(css, /[.]w-foot:empty [{] display: none/)
  // Who keeps the page while the coordinator is outside Claude: by the page's roles, not by who wrote the file.
  const js = dashFile('app.js')
  const from = js.indexOf('const outsideHolder ='), end = js.indexOf('\n}\n', js.indexOf('const outsideKeeps =')) + 3
  assert.ok(from > 0 && end > from)
  const keeps = new Function(`${js.slice(from, end)}; return outsideKeeps`)()
  const held = (harness, more) => ({ roles: [{ role: 'mods', holder: { harness: 'pi', label: 'x' } },
    { role: 'coordinator', holder: harness && { harness, harnessLabel: 'Codex', label: 'Planner' } }], ...more })
  for (const b of [null, {}, { roles: null }, held(null), held('claude')]) assert.equal(keeps(b), null)
  assert.equal(keeps(held('codex')), 'Planner coordinates from Codex. An open Claude chat or a VS Code window on this project brings this page up to date.')
  assert.equal(keeps(held('codex', { noMachineId: true })),
    'Planner coordinates from Codex. This machine has no machine id, so nothing brings this page up to date by itself.')
  const live = js.slice(js.indexOf('const live ='), js.indexOf('const render ='))
  assert.match(live, /if [(]foot && keeps[)] foot[.]text = keeps/)
  assert.match(live, /byId[(]'stale-flag'[)][.]title = keeps [|][|] MISSED_TWO/)
  const waits = new Function(`${js.slice(from, js.indexOf('\n}\n', js.indexOf('const pendingText =')) + 3)}; return pendingText`)()
  assert.deepEqual([null, held('claude'), held('codex'), held('codex', { noMachineId: true })].map(waits), ['pending: waiting for the coordinator mod',
    'pending: waiting for the coordinator mod', 'pending: applied within about 2 minutes',
    'not applied while Planner coordinates from Codex: this machine has no machine id'])
  assert.match(js, /'dd[.]warn', [{][}], pendingText[(]board[)]/)
  assert.match(js, /No data yet[.] '[)],\s+"The coordinator's Claude chat writes this page; while another tool coordinates, any open Claude chat does[.]"/)
})

test('iconColours: the tab icon draws in the page tokens of the theme showing; a token that reads empty: no icon yet, never a colour of its own', () => {
  const tokens = { '--scrim': ' #f1f4f6', '--accent': '#00538b ', '--amber': '#7c5000', '--red': '#ac1a1c' }
  assert.deepEqual(page.iconColours(name => tokens[name]),
    { ground: '#f1f4f6', mark: '#00538b', needs: '#7c5000', stale: '#ac1a1c' })
  assert.equal(page.iconColours(() => ''), null)
  assert.equal(page.iconColours(name => (name === '--amber' ? ' ' : tokens[name])), null)
  assert.equal(page.iconColours(name => (name === '--red' ? undefined : tokens[name])), null)
  const js = dashSource()
  const draw = js.slice(js.indexOf('const setIcon'), js.indexOf('// ---- Rendering'))
  // No stylesheet yet: nothing drawn and the state not kept, so the next tick draws it.
  assert.ok(draw.indexOf('if (!colours) return') > 0 && draw.indexOf('if (!colours) return') < draw.indexOf('iconState = state'))
  assert.match(draw, /iconColours[(]name => getComputedStyle[(]document[.]documentElement[)][.]getPropertyValue[(]name[)][)]/)
  assert.equal(/fillStyle = '#/.test(draw), false, 'no hand copy of a colour where the icon is drawn')
})

test('the theme switch sits in the System fold on a browser page; older pages keep it by the roadmap link', () => {
  const js = dashSource()
  const mount = js.slice(js.indexOf('// ---- Theme (j23)'), js.indexOf('// ---- Motion switch'))
  assert.match(mount, /getElementById[(]'theme-row'[)]/)
  assert.match(mount, /byId[(]'roadmap'[)][.]after[(]box[)]/)
})

test('the page draws the header warnings, the folds and the project row from the helpers (j105 T2)', () => {
  const js = dashSource()
  const side = js.slice(js.indexOf('const renderSide'), js.indexOf('// ---- Live parts'))
  assert.equal(side.includes('Every registered session is running'), false)
  assert.equal(side.includes('Wakes held'), false, 'a warning never sits behind the fold')
  assert.match(side, /goneSummary[(]/)
  assert.match(side, /systemTitle[(]/)
  assert.match(js, /troubleLines[(]data [?] data[.]mod : null, data [?] data[.]error : null, Date[.]now[(][)][)]/)
  const row = js.slice(js.indexOf('const projectRow ='), js.indexOf('const renderProjects'))
  assert.match(row, /projectRowFacts[(]p[)]/)
  assert.equal(row.includes('lead ${'), false)
  const detail = js.slice(js.indexOf('const projectDetail'), js.indexOf('const projectRow ='))
  assert.ok(detail.indexOf('projectLeadLine(p)') > 0 && detail.indexOf('projectLeadLine(p)') < detail.indexOf('projectDocsLine(p)'))
  // The render path, not only the helpers (T2 review M4): the footer in `live`, the fold opening in `renderGauges`.
  const live = js.slice(js.indexOf('const live ='), js.indexOf('const render ='))
  assert.match(live, /footLines[(]Boolean[(]data[)], stale, minutes[)]/)
  assert.match(live, /fill[(]byId[(]'foot'[)], foot [?]/)
  const gauges = js.slice(js.indexOf('const renderGauges'), js.indexOf('const systemOpens'))
  assert.match(gauges, /systemOpens[(]accountsNoteShown, note[)][)] system[.]setAttribute[(]'open', ''[)]/)
})

// Every selector of the stylesheet's rules, at-rules included.
const selectorsOf = css => [...rulesOf(css).matchAll(/([^{}]+)[{]/g)].flatMap(m => m[1].split(',')).map(s => s.trim())

test('a fold rule names its details element, so it never styles a fold toggle button (j105 T2 review I1)', () => {
  const folds = selectorsOf(dashFile('style.css')).filter(s => /[.]fold(?![a-z-])/.test(s))
  assert.ok(folds.some(s => s === 'details.fold'), 'the fold has its rule')
  for (const s of folds)
    assert.ok(/details[.]fold(?![a-z-])/.test(s) || /[.]ctl[.]fold(?![a-z-])/.test(s), `"${s}" would match button.fold`)
})

test('a failed read says its error once, in the header warnings line (j105 T2 review M1)', () => {
  const js = dashSource()
  const notice = js.slice(js.indexOf('const renderNotice'), js.indexOf('// New data against the last'))
  assert.equal(notice.includes('The last read failed'), false, 'with a board showing, #trouble alone says it')
  assert.equal(/, data[.]error[)]/.test(notice), false, 'the notice never repeats the error text')
  assert.match(notice, /The board could not be read[.]/)
  assert.deepEqual(page.troubleLines(null, 'no JSON', 0), ['Board: no JSON'])
})

test('a page with no data keeps the System fold, so a browser tab keeps its theme switch (j105 T2 review M2)', () => {
  const css = rulesOf(dashFile('style.css'))
  const hidden = selectorsOf(dashFile('style.css')).filter(s => s.startsWith('.board.no-data'))
  assert.equal(hidden.includes('.board.no-data .w-side'), false)
  for (const id of ['usage-title', 'usage', 'tokens-title', 'tokens']) assert.ok(hidden.includes(`.board.no-data #${id}`), id)
  assert.equal(hidden.some(s => /system|theme/.test(s)), false)
  assert.match(css, /[.]board[.]no-data #tokens [{] display: none; [}]/)
})

test('the wide header: the gauges span every row and a last row takes their extra height, so no gap opens between the lines (j105 T2 review M3)', () => {
  const css = rulesOf(dashFile('style.css'))
  const wide = css.slice(css.indexOf('@media (min-width: 760px)'))
  assert.match(wide, /[.]w-head [{][^}]*grid-template-rows: repeat[(]7, auto[)] 1fr/)
  assert.match(wide, /[.]w-head > [.]gauges [{][^}]*grid-row: 1 [/] -1/)
  // Seven lines at most sit in the first column: the name row, the stale flag, the Sinter update, the coordinator, the
  // warnings, the day, the machine (j497).
  const html = dashFile('index.html')
  const head = html.slice(html.indexOf('id="head"'), html.indexOf('id="gauges"'))
  assert.equal((head.match(/class="(head-top|stale-row|head-line)"/g) || []).length, 7)
  assert.ok(inOrder(html, ['day', 'machine', 'gauges']))
})

// ---- j105 T3: controls without brackets, the copy of design 1.5 (D11, D12) ------------------------------------------

// A top-level rule's text, by its whole selector.
const ruleOf = (css, selector) => {
  const rule = rulesOf(css).split('}').map(text => text.trim()).find(text => text.startsWith(`${selector} {`))
  assert.ok(rule, `no rule for ${selector}`)
  return rule
}

test('no control label is bracketed: the script, the page and the stylesheet hold no "[label]" text (j105 D11)', () => {
  // A quoted text that is all one bracket: '[term]', `[${choice}]`. Not '[]' (JSON) nor a '[data-...]' selector.
  const bracketed = dashSource().split(/['`]/).filter(part => part.length > 2 && part.startsWith('[') && part.endsWith(']')
    && !part.startsWith('[data-'))
  assert.deepEqual(bracketed, [])
  // Nor one put together: '[' + choice + ']'.
  const joined = /['"`]\[['"`] *\+|\+ *['"`]\]['"`]/
  assert.ok(joined.test("h('button', {}, '[' + choice + ']')") && joined.test('label + "]"'), 'the rule catches a joined label')
  assert.equal(joined.test("const both = ['[', x, ']'].length + [1][0] + '[data-x]'"), false, 'a list or a selector is no label')
  assert.deepEqual(dashSource().split(/\n/).filter(line => joined.test(line)), [])
  assert.equal(dashFile('index.html').includes('>['), false)
  assert.equal(rulesOf(dashFile('style.css')).includes('content: "['), false)
})

test('foldMark: a fold toggle shows + shut and the minus sign open, on all six toggles (j105 D11)', () => {
  assert.equal(page.foldMark(false), '+')
  assert.equal(page.foldMark(true).codePointAt(0), 0x2212)
  assert.equal(page.foldMark(true).length, 1)
  const js = dashSource()
  assert.equal(js.split('foldMark(').length - 1, 6, 'tokens detail, need group, task group, session row, space, standby chat')
  assert.equal(js.split("'aria-expanded'").length - 1 >= 6, true, 'each still says its state')
})

test('stageTitle: a task group title in sentence case; the done group says Done today (j105 1.5)', () => {
  assert.deepEqual(['gates', 'review', 'build', 'plan', 'spec', 'intake', 'done', 'deploy', ''].map(page.stageTitle),
    ['Gates', 'Review', 'Build', 'Plan', 'Spec', 'Intake', 'Done today', 'Deploy', ''])
  const js = dashSource()
  const groups = js.slice(js.indexOf('const stageGroups'), js.indexOf('const renderJobs'))
  assert.equal(groups.split('stageTitle(g.stage)').length - 1, 2, 'the folded group and the open one')
  assert.ok(groups.includes("'Queued', g.folded"))
  assert.ok(groups.includes("'Done today', g.done"))
  assert.equal(groups.includes("'done today'") || groups.includes("'queued'"), false)
})

test('needCount: what waits by kind, without a total before it (j105 D12)', () => {
  const ask = { askId: 1 }
  assert.equal(page.needCount([ask, ask]), '2 questions')
  assert.equal(page.needCount([ask, { ask: {} }, { ask: {} }]), '1 question, 2 commands')
})

test('the copy: Roadmap, Motion, the filter and the controls by their plain words (j105 1.5)', () => {
  const html = dashFile('index.html')
  assert.ok(html.includes('id="roadmap" href="../roadmap/index.html">Roadmap</a>'))
  assert.ok(html.includes('id="motion" type="button" aria-pressed="true">Motion</button>'))
  assert.ok(html.includes('placeholder="Filter sessions and tasks"'))
  assert.ok(html.includes('<summary>Mod log</summary>'))
  const js = dashSource()
  assert.ok(js.includes("roadmap.textContent = 'Roadmap'"))
  assert.ok(js.includes("textContent = 'Run sessions.py roadmap'"))
  // Motion says its state by aria-pressed alone.
  const motion = js.slice(js.indexOf('const showStill'), js.indexOf('still = readStill()'))
  assert.ok(motion.includes("button.textContent = 'Motion'"))
  assert.ok(motion.includes("button.setAttribute('aria-pressed', String(!still))"))
  for (const label of ["}, 'term')", "}, 'reopen')", "}, 'open all')", "control('pace', ", "control('manual', ", "control('autonomous', ",
    "[5, '5 d', ", "[7, '7 d', ", "[0, 'off', ", '}, choice)'])
    assert.ok(js.includes(label), label)
  assert.equal(js.split('}, choice)').length - 1, 2, 'the task view switch and the session view switch')
  // What a control says on hover, and what it asks for, stay.
  for (const kept of ["title: 'Lower the total'", "control('+', 'Raise the limit'", "'Group tasks by stage'", "payload: { total: null }",
    "vscode.postMessage({ type: 'openAll' })", "vscode.postMessage({ type: 'reopen', id: g.id })"])
    assert.ok(js.includes(kept), kept)
})

test('controls are outlined pills: muted, accent when pressed, half strength when disabled; ghost never colours text (j105 D11, D22)', () => {
  const css = dashFile('style.css')
  const ctl = ruleOf(css, '.ctl, .toggle, .theme-switch button')
  for (const part of ['border: 1px solid var(--outline)', 'border-radius: 3px', 'padding: var(--space-1) var(--space-2)', 'font: 400 13px/1.4 var(--font)', 'white-space: nowrap',
    'color: var(--text-muted)'])
    assert.ok(ctl.includes(part), part)
  assert.ok(ruleOf(css, '.ctls').includes('flex-wrap: wrap'))
  assert.ok(ruleOf(css, '.ctl:enabled:hover, .theme-switch button:hover').includes('color: var(--text)'))
  const pressed = ruleOf(css, '.ctl[aria-pressed="true"], .theme-switch button[aria-pressed="true"]')
  assert.ok(pressed.includes('color: var(--accent)') && pressed.includes('border-color: var(--accent)'), pressed)
  const disabled = ruleOf(css, '.ctl:disabled')
  assert.ok(disabled.includes('color: var(--text-muted)') && disabled.includes('opacity: .5'), disabled)
  // The chosen plan is pressed and disabled (no payload): it keeps full strength and the accent.
  const chosen = ruleOf(css, '.ctl[aria-pressed="true"]:disabled')
  assert.ok(chosen.includes('opacity: 1') && chosen.includes('color: var(--accent)'), chosen)
  // A hovered pressed pill keeps its accent text.
  assert.ok(ruleOf(css, '.ctl[aria-pressed="true"]:enabled:hover').includes('color: var(--accent)'))
  assert.ok(pressed.includes('background: var(--tint-accent)'))
  assert.ok(ruleOf(css, '.ctl.term.open, .ctl.term.open:hover').includes('background: var(--accent)'), 'an open terminal stays the filled chip')
  // The view switches press like every control: no look of their own.
  assert.equal(rulesOf(css).includes('.view-switch .ctl[aria-pressed'), false)
  // Motion: the same pill; pressed is its on state.
  const on = ruleOf(css, '.toggle[aria-pressed="true"]')
  assert.ok(on.includes('color: var(--accent)') && on.includes('border-color: var(--accent)'), on)
  // The mod log opens by the summary's own marker, in the summary's colour.
  assert.equal(rulesOf(css).includes('.log summary::before'), false)
  assert.equal(rulesOf(css).includes('details-marker'), false)
  assert.equal(ruleOf(css, '.log summary').includes('list-style'), false)
  // The ghost grey marks (bars, dots, rails); no text colour reads it.
  assert.deepEqual(rulesOf(css).match(/[^-]color: var[(]--ghost[)]/g) || [], [])
})

// j161: every closed session's bar on the graph, dimmed after the running ones (the project keeps its size when
// tabs close); open-me ones marked; the running ones and the coordinator never twice.
test('closedColumns: closedBars drawn dimmed after the running ones, open-me marked, none twice, older data none', () => {
  const bars = [
    { id: 'ui-id', name: 'ui', space: null, work: 0, ready: 0, openMe: false },
    { id: 'ships-id', name: 'ships', space: 'fleet', work: 2, ready: 2, openMe: true },
    { id: 'held-id', name: 'held', space: null, work: 3, ready: 0, openMe: false },
    { id: 'guns-id', name: 'guns', space: null, work: 0, ready: 0, openMe: false },
    { id: 'co', name: 'coordinator', space: null, work: 0, ready: 0, openMe: false },
  ]
  const b = { ...board([session()], coordinator({ running: true })), closedBars: bars }
  // a closed coordinator's bar stays (only a running one is drawn apart)
  const shut = { ...board([], coordinator({ running: false })), closedBars: [{ ...bars[4], openMe: true, ready: 1, work: 1, coordinator: true }] }
  assert.deepEqual(page.closedColumns(shut).map(c => c.id), ['co'])
  const columns = page.closedColumns(b)
  assert.deepEqual(columns.map(c => c.id), ['ui-id', 'ships-id', 'held-id'])
  assert.ok(columns.every(c => /\bclosed\b/.test(c.className) && /\bcold\b/.test(c.className)))
  assert.ok(columns.every(c => c.height === page.GRAPH_FLOOR))
  assert.deepEqual(columns.map(c => /\bopen-me\b/.test(c.className)), [false, true, false])
  assert.deepEqual(columns.map(c => c.text), ['closed, nothing queued', 'closed, 2 ready: open me', 'closed, 3 held'])
  assert.deepEqual(page.closedColumns(board([session()])), [])
  assert.deepEqual(page.closedColumns(null), [])
})

test('closedColumns: a lost session (transcript gone) is drawn apart, says lost, never open-me', () => {
  const bars = [
    { id: 'kept-id', name: 'kept', space: null, work: 0, ready: 0, openMe: false },
    { id: 'lost-id', name: null, space: null, work: 0, ready: 0, openMe: false, transcriptGone: true },
  ]
  const columns = page.closedColumns({ ...board([session()]), closedBars: bars })
  assert.deepEqual(columns.map(c => /\blost\b/.test(c.className)), [false, true])
  assert.equal(columns[1].text, 'lost: its conversation is gone; recover or forget')
  assert.ok(!/\bopen-me\b/.test(columns[1].className))
})

test('needsOf: an open-me closed session is in Needs you with its line; held-only and gone ones are not', () => {
  const gone = { open: 0, doing: null }
  const b = { ...board([session()]), notRunning: [
    { ...gone, id: 'ships-id', name: 'ships', space: 'fleet', openMe: true, work: 2, ready: 2 },
    { ...gone, id: 'held-id', name: 'held', openMe: false, work: 3, ready: 0 },
    { ...gone, id: 'lost-id', name: 'lost', openMe: false, work: 1, ready: 1, transcriptGone: true },
    { ...gone, id: 'co-old', name: 'coordinator', openMe: true, work: 1, ready: 1, coordinator: true },
  ] }
  const needs = page.needsOf(b)
  assert.equal(needs.length, 1)
  const [n] = needs
  assert.equal(n.closed, 'ships-id')
  assert.equal(n.question, 'open me: ships, 2 ready')
  assert.equal(n.name, 'ships')
  assert.equal(n.space, 'fleet')
  assert.equal(n.term, null)
  assert.equal(page.needKey(n), 'closed#ships-id')
  assert.equal(page.needCount(needs), '1 to open')
  assert.equal(page.openMeText({ id: 'abcdef1234', name: null, ready: 1 }), 'open me: (no name) abcdef12, 1 ready')
})

test('openMeText: the top job, as the text board prints it, cut at the board line width', () => {
  const g = { id: 'ships-id', name: 'ships', ready: 2, top: 'j12', topTitle: 'the panel' }
  assert.equal(page.openMeText(g), 'open me: ships, 2 ready (top: j12 the panel)')
  const long = page.openMeText({ ...g, topTitle: 'x'.repeat(200) }, 120)
  assert.equal(page.openMeText({ ...g, topTitle: 'x'.repeat(200) }).length, 'open me: ships, 2 ready (top: j12 )'.length + 200)  // no lineMax: uncut
  assert.equal(long.length, 120)
  assert.ok(long.endsWith('...'))
  const b = { ...board([session()]), notRunning: [{ open: 0, doing: null, id: 'ships-id', name: 'ships', openMe: true, work: 2, ready: 2, top: 'j12', topTitle: 'the panel' }] }
  assert.equal(page.needsOf(b)[0].question, 'open me: ships, 2 ready (top: j12 the panel)')
  assert.equal(page.needsOf({ ...b, lineMax: 20 })[0].question, 'open me: ships, 2...')  // the board's own width, from its JSON
})

test('canCloseMark: a running row with canClose shows a quiet can close; ready count beside the folded counts', () => {
  const mark = page.canCloseMark(session({ canClose: true }))
  assert.equal(mark.text, 'can close')
  assert.match(mark.title, /close its tab/)
  assert.equal(page.canCloseMark(session({ canClose: false })), null)
  assert.equal(page.canCloseMark(session()), null)
  assert.deepEqual(page.foldedCounts(session({ ready: 2, work: 3 })), ['2 ready'])
  assert.deepEqual(page.foldedCounts(session({ ready: 0, work: 3 })), [])
})

test('unseenMark: a quiet not seen only on a row sessions.py marks finishedUnseen (j209)', () => {
  assert.deepEqual(page.unseenMark(session({ finishedUnseen: true })),
    { text: 'not seen', title: 'Finished while you were away: open its tab to mark it seen.' })
  assert.equal(page.unseenMark(session({ finishedUnseen: false })), null)
  assert.equal(page.unseenMark(session()), null)
})

test('closeControl: in VS Code a canClose row gets a close button; the browser page only the quiet mark (j161 Part 3)', () => {
  const button = page.closeControl(session({ canClose: true }), true)
  assert.equal(button.kind, 'button')
  assert.equal(button.text, 'close')
  assert.match(button.title, /Close its Claude tab/)
  assert.equal(page.closeControl(session({ canClose: false }), true), null)
  assert.equal(page.closeControl(session(), true), null)
  const browser = page.closeControl(session({ canClose: true }), false)
  assert.deepEqual(browser, { kind: 'mark', ...page.canCloseMark(session({ canClose: true })) })
  assert.equal(page.closeControl(session({ canClose: false }), false), null)
  const js = dashSource()
  const span = js.slice(js.indexOf('const canCloseSpan'), js.indexOf('const sessionRow = ('))
  assert.ok(span.includes('closeControl(s, Boolean(vscode))'), 'gated on VS Code, as reopen')
  assert.ok(span.includes("vscode?.postMessage({ type: 'close', id: s.id })"), 'posts close with the row id')
})

test('openMeText: a reopen that did not start twice today reads as the text board prints it (j161 Part 2)', () => {
  const g = { id: 'ships-id', name: 'ships', ready: 2, top: 'j12', topTitle: 'the panel', reopenFailed: true }
  assert.equal(page.openMeText(g), 'opened ships, it did not start')
  assert.equal(page.openMeText({ ...g, reopenFailed: undefined }), 'open me: ships, 2 ready (top: j12 the panel)')
})

test('openMeText: the reason a reopen did not start follows it, from the first refusal, cut at lineMax (j427)', () => {
  const g = { id: 'ships-id', name: 'ships', ready: 2, top: 'j12', topTitle: 'the panel' }
  const why = 'ships is open in this window already.'
  assert.equal(page.openMeText({ ...g, reopenFailed: true, reopenWhy: why }), `opened ships, it did not start: ${why}`)
  assert.equal(page.openMeText({ ...g, reopenWhy: why }), `opened ships, it did not start: ${why}`)
  assert.equal(page.openMeText({ ...g, reopenWhy: why }, 30), 'opened ships, it did not st...')
  assert.equal(page.openMeText({ ...g, reopenFailed: true }), 'opened ships, it did not start')
  assert.equal(page.openMeText({ ...g, reopenWhy: '' }), 'open me: ships, 2 ready (top: j12 the panel)')
})

// Ledger 1b m4: the render paths around closed sessions. The page draws only with a document, and these parts are
// not exported (`vscode` is fixed when the page loads), so they are pinned in the source as canCloseSpan's gate is.
const between = (text, from, to) => {
  const start = text.indexOf(from)
  assert.ok(start >= 0, `${from} is in the page's source`)
  const end = text.indexOf(to, start + from.length)
  assert.ok(end > start, `${to} follows ${from}`)
  return text.slice(start, end)
}

test('closed columns: a click on one drawn closed now reopens it (side bar), any other column opens its session', () => {
  const ts = dashSource()
  assert.ok(between(ts, 'const barOf = ', 'bars.set(id, bar)')
    .includes('onclick: () => (closedIds.has(id) ? reopenSession(id) : openSession(id, name))'))
  // the set is the columns closedColumns draws this time: cleared, then filled from them only
  const drawn = between(ts, 'closedIds.clear()', 'renderReadout(board)')
  assert.match(drawn, /^closedIds\.clear\(\)\s+for \(const c of closedColumns\(board\)\) \{/)
  assert.ok(drawn.includes('closedIds.add(c.id)'))
  assert.equal(ts.split('closedIds.add(').length - 1, 1, 'nothing else marks a column closed')
  assert.ok(between(ts, 'const reopenSession = ', '\n}').includes("if (vscode) vscode.postMessage({ type: 'reopen', id })"),
    'the browser page has nothing to reopen with')
})

test('reopenLine: the Needs you reopen button only in the side bar and only on an open-me entry; it posts that id', () => {
  const ts = dashSource()
  const line = between(ts, 'const reopenLine = ', '\n}')
  assert.ok(line.includes('const id = n.closed'))
  assert.match(line, /return vscode && id\s+\? h\('button\.ctl\.reopen'/)
  assert.ok(line.includes("vscode.postMessage({ type: 'reopen', id })"))
  assert.match(line, /: null$/)
  assert.equal(ts.split('reopenLine(n)').length - 1, 2, 'a single need and a grouped one both carry it')
})

test('canCloseSpan: on both row shapes (asleep and awake), after the state and before the terminal control', () => {
  const ts = dashSource()
  const row = between(ts, 'const sessionRow = (', 'const status = s.status')
  // j209: the not seen mark sits between the state and the close control
  assert.equal(row.split('state, unseenSpan(s), canCloseSpan(s), termControl(board, s.id)').length - 1, 1, 'asleep row')
  assert.match(row, /state, unseenSpan\(s\),\s+canCloseSpan\(s\),\s+termControl\(board, s\.id\)\)\]/, 'awake row')
})

test('closed readout: a pointed closed column reads its own text, open-me as a warning, the click hint only in the side bar', () => {
  const ts = dashSource()
  const readout = between(ts, 'const renderReadout = ', 'const s = pointed && board.sessions.find(x => x.id === pointed)')
  const closed = between(readout, 'const closed = pointed ? closedColumns(board).find(c => c.id === pointed) : null', 'cursor(),')
  assert.ok(closed.includes("h(`span${closed.openMe ? '.warn' : '.dim'}`, {}, closed.text)"))
  assert.ok(readout.includes("vscode ? h('span.what', {}, 'Click to reopen it.') : null"))
  // the text it reads is the column's own, the same closedColumns gives the graph
  const b = { ...board([session()]), closedBars: [{ id: 'ships-id', name: 'ships', space: null, work: 2, ready: 2, openMe: true }] }
  assert.deepEqual(page.closedColumns(b).map(c => [c.openMe, c.text]), [[true, 'closed, 2 ready: open me']])
})

// j190 review M2: the page's parts are global scripts, where TypeScript's noUnusedLocals is silent: a top-level name
// with no use besides its declaration is dead code.
test('every top-level name in the page parts is used somewhere', () => {
  const code = dashSource().split('\n').filter(line => !line.trim().startsWith('//'))
    .map(line => line.split(' // ')[0]).join('\n')
  const names = [...code.matchAll(/^(?:const|let|function) ([A-Za-z_$][A-Za-z0-9_$]*)/gm)].map(match => match[1])
  const counts = new Map()
  for (const word of code.split(/[^A-Za-z0-9_$]+/)) counts.set(word, (counts.get(word) || 0) + 1)
  assert.ok(names.length > 300, `${names.length} top-level names`)
  assert.deepEqual(names.filter(name => counts.get(name) < 2), [])
})

const agRow = over => ({
  name: 'Gem', id: 'ag-1111-2222', status: '(outside, unverified) "porting"', seenAt: '2026-11-30T09:00:00Z', busy: false,
  quietSeconds: null, open: 0, place: null, ...over,
})

test('antigravity block renders: one row per state, busy, quiet and never seen, the status as the board quoted it', () => {
  const b = { ...board([]), antigravity: [
    agRow({ name: 'Busy', id: 'ag-b', busy: true, open: 2 }),
    agRow({ name: 'Quiet', id: 'ag-q', quietSeconds: 5400, status: null }),
    agRow({ name: 'Fresh', id: 'ag-n', seenAt: null }),
  ] }
  const rows = page.agEntries(b, '')
  assert.deepEqual(rows.map(r => [r.name, r.state.text, r.open, r.place]),
    [['Busy', 'busy', 2, ''], ['Quiet', 'quiet 1 h 30 min', 0, ''], ['Fresh', 'never seen', 0, '']])
  assert.equal(rows[0].status, '(outside, unverified) "porting"') // quoted once by the board: never again
  assert.equal(rows[1].status, 'No status.')
  assert.equal(page.agEntries(b, 'qui').length, 1)
  assert.deepEqual(b.sessions, [])
})

test('place holders title names an AG holder, after the sessions that hold one', () => {
  const b = { ...board([session({ name: 'guns', id: 'g', place: 'busy' })]), antigravity: [agRow({ place: 'cleared' }), agRow({ name: 'Idle', id: 'ag-i' })] }
  assert.equal(page.placeHolders(b), 'guns: busy\nGem (Antigravity): cleared')
})

test('antigravity block has no control: no button, link, input, listener or focus mark (j215 B4-M1)', () => {
  const dom = fakeDom([])
  withDom(dom, () => {
    const control = n => ['button', 'a', 'input', 'select', 'textarea'].includes(n.tag) || Boolean(n.listeners)
      || Object.keys(n.attributes || {}).some(key => key.startsWith('data-') || ['href', 'tabindex', 'role'].includes(key))
    assert.ok(control(dom.document.createElement('button'))) // the check can fail
    const b = { ...board([]), antigravity: [agRow({ place: 'cleared', open: 1 }), agRow({ name: 'Quiet', id: 'ag-q', quietSeconds: 60 })] }
    const all = node => [node, ...(node.children || []).flatMap(all)]
    const nodes = all(page.agBlock(b, ''))
    assert.ok(nodes.length > 5 && nodes[0].textContent.includes('Gem') && nodes[0].textContent.includes('Quiet'))
    assert.deepEqual(nodes.filter(control), [])
  })
})

test('antigravity row: missing quietSeconds or a bad seenAt reads never seen, never NaN (j215 B4-M3)', () => {
  const b = { ...board([]), antigravity: [
    agRow({ name: 'NoQuiet', quietSeconds: undefined }),
    agRow({ name: 'BadSeen', seenAt: 'not a moment' }),
    agRow({ name: 'NoSeen', seenAt: undefined, quietSeconds: undefined }),
  ] }
  const rows = page.agEntries(b, '')
  assert.deepEqual(rows.map(r => [r.name, r.state.text, r.title]),
    [['NoQuiet', 'idle', rows[0].title], ['BadSeen', 'never seen', 'Never seen'], ['NoSeen', 'never seen', 'Never seen']])
  assert.ok(rows[0].title.startsWith('Seen ') && !rows[0].title.includes('NaN'))
  assert.ok(rows.every(r => !r.state.text.includes('NaN') && !r.title.includes('NaN')))
})

test('board without antigravity renders as before', () => {
  const b = board([session({ name: 'guns', id: 'g', place: 'busy' })])
  assert.deepEqual(page.agEntries(b, ''), [])
  assert.equal(page.placeHolders(b), 'guns: busy')
  assert.equal(page.placeHolders(board([])), '')
  assert.equal(page.agBlock(b, ''), null)
})

const piRow = over => agRow({ name: 'Piper', id: 'pi-1111-2222', model: '(outside, unverified) "gpt-x"', costToday: 1.5, noExtension: false, ...over })

test('j381 Pi block renders: rows with name, state, status, model and cost today under the label Pi', () => {
  const b = { ...board([]), piSessions: [
    piRow({ busy: true, open: 1 }),
    piRow({ name: 'Cold', id: 'pi-c', seenAt: null, model: null, costToday: null, status: null }),
    piRow({ name: 'Free', id: 'pi-f', costToday: 0, noExtension: true }),
  ] }
  const rows = page.piEntries(b, '')
  assert.deepEqual(rows.map(r => [r.name, r.state.text, r.model, r.cost, r.noExtension]),
    [['Piper', 'busy', '(outside, unverified) "gpt-x"', '1.50 USD today', false], ['Cold', 'never seen', '', '', false],
      ['Free', 'idle', '(outside, unverified) "gpt-x"', '0.00 USD today', true]])
  assert.equal(rows[0].status, '(outside, unverified) "porting"')
  assert.equal(rows[1].status, 'No status.')
  assert.equal(page.piEntries(b, 'cold').length, 1)
  const dom = fakeDom([])
  withDom(dom, () => {
    const block = page.piBlock(b, '')
    const text = block.textContent
    assert.ok(text.includes('Pi') && !text.includes('Antigravity') && text.includes('Piper') && text.includes('1.50 USD today')
      && text.includes('gpt-x') && text.includes('(no extension: restart Pi)'))
    assert.equal(page.agBlock(b, ''), null) // the Antigravity group never takes the Pi rows
  })
})

test('j381 Pi block has no control (G12 is a later job)', () => {
  const dom = fakeDom([])
  withDom(dom, () => {
    const control = n => ['button', 'a', 'input', 'select', 'textarea'].includes(n.tag) || Boolean(n.listeners)
      || Object.keys(n.attributes || {}).some(key => key.startsWith('data-') || ['href', 'tabindex', 'role'].includes(key))
    const all = node => [node, ...(node.children || []).flatMap(all)]
    const nodes = all(page.piBlock({ ...board([]), piSessions: [piRow({ place: 'cleared' }), piRow({ name: 'Q', id: 'pi-q', quietSeconds: 60 })] }, ''))
    assert.ok(nodes.length > 5)
    assert.deepEqual(nodes.filter(control), [])
  })
})

test('j381 place holders title names a Pi holder, after the sessions and the Antigravity chats', () => {
  const b = { ...board([session({ name: 'guns', id: 'g', place: 'busy' })]), antigravity: [agRow({ place: 'cleared' })],
    piSessions: [piRow({ place: 'busy' }), piRow({ name: 'Idle', id: 'pi-i' })] }
  assert.equal(page.placeHolders(b), 'guns: busy\nGem (Antigravity): cleared\nPiper (Pi): busy')
  assert.equal(page.placeHolders({ ...board([]), piSessions: [piRow({ place: 'x' })] }), 'Piper (Pi): x')
})

test('j381 board without piSessions renders as before: no Pi rows, no throw', () => {
  const b = board([session({ name: 'guns', id: 'g', place: 'busy' })])
  assert.deepEqual(page.piEntries(b, ''), [])
  assert.equal(page.piBlock(b, ''), null)
  assert.equal(page.piBlock(null, ''), null)
  assert.equal(page.placeHolders(b), 'guns: busy')
  assert.deepEqual(page.piEntries({ ...b, piSessions: null }, ''), [])
})

test('j774 place holders title names a Codex chat holding a task, last; none without codexPlaces', () => {
  const since = '2026-12-19T09:05:00Z'
  const local = new Date(Date.parse(since))
  const clock = `${String(local.getHours()).padStart(2, '0')}:${String(local.getMinutes()).padStart(2, '0')}`
  const b = { ...board([session({ name: 'guns', id: 'g', place: 'busy' })]), piSessions: [piRow({ place: 'busy' })],
    codexPlaces: [{ chat: 'codex-0a1b2c3d', label: 'Reviewer', task: 'm12', since, more: 1 },
      { chat: 'codex-0a1b2c3e', label: 'Auditor', task: 'm15', since: 'not a moment', more: 0 }] }
  assert.equal(page.placeHolders(b),
    `guns: busy\nPiper (Pi): busy\nReviewer (Codex): task m12 since ${clock} +1 more\nAuditor (Codex): task m15`)
  assert.equal(page.placeHolders(board([session({ name: 'guns', id: 'g', place: 'busy' })])), 'guns: busy')
})

const codexRow = over => ({ name: 'chat, gpt', id: 'codex-0a1b2c3d', status: 'holder of reviewer', seenAt: null,
  busy: false, quietSeconds: null, open: 0, place: null, holder: true, ...over })

test('j637 Codex group renders: one item -> group Codex, its label, never seen', () => {
  const b = { ...board([]), codexSessions: [codexRow()] }
  const rows = page.codexEntries(b, '')
  assert.deepEqual(rows.map(r => [r.name, r.state.text, r.status]), [['chat, gpt', 'never seen', 'holder of reviewer']])
  withDom(fakeDom([]), () => {
    const text = page.codexBlock(b, '').textContent
    assert.ok(text.includes('Codex') && text.includes('chat, gpt') && text.includes('never seen') && !text.includes('Pi'))
    assert.equal(page.piBlock(b, ''), null) // the Pi group never takes the Codex rows
  })
})

test('j637 Codex group filters as Pi: the search box, and busy or idle keep no never-seen row', () => {
  const b = { ...board([]), codexSessions: [codexRow(), codexRow({ name: 'other', id: 'codex-99999999', status: 'member of docs' })] }
  assert.deepEqual(page.codexEntries(b, 'docs').map(r => r.name), ['other'])
  assert.deepEqual(page.byActivity(b, 'busy').codexSessions, [])
  assert.deepEqual(page.byActivity(b, 'idle').codexSessions, [])
  assert.equal(page.byActivity(b, 'all').codexSessions.length, 2)
})

test('j637 codex group absent without codexSessions', () => {
  const b = board([session({ name: 'guns', id: 'g' })])
  assert.deepEqual(page.codexEntries(b, ''), [])
  assert.equal(page.codexBlock(b, ''), null)
  assert.equal(page.codexBlock(null, ''), null)
  assert.deepEqual(page.codexEntries({ ...b, codexSessions: null }, ''), [])
})

test('final review M4: a route D session (terminalTab) reopens as its terminal tab; each Reopen title says which', () => {
  assert.equal(page.reopenTitle(true), 'Open its terminal tab again (sessions.py launch), if it runs nowhere')
  assert.equal(page.reopenTitle(undefined), 'Open it in a Claude tab, if it runs nowhere')
  const js = dashSource()
  assert.ok(between(js, 'const goneRow', 'const spaceGroup = (').includes('title: reopenTitle(g.terminalTab)'))
  assert.ok(between(js, 'const reopenLine', '\n}').includes('title: reopenTitle(n.closedTerminal)'))
  const gone = { open: 0, doing: null, openMe: true, work: 1, ready: 1 }
  const [tab, plain] = page.needsOf({ ...board([]), notRunning: [{ ...gone, id: 'tab-id', name: 'scout', terminalTab: true },
    { ...gone, id: 'plain-id', name: 'ships' }] })
  assert.equal(tab.closedTerminal, true)
  assert.equal('closedTerminal' in plain, false)
})

// ---- Pi spend and its Set cap control (j417) -------------------------------------------------------------------

const PI = { running: [], doneToday: 0, failedToday: 0, spend: [
  { provider: 'anthropic', usd: 18.5, budget: 20, workersUsd: 2, sessionsUsd: 16.5, level: 'wind-down' },
  { provider: 'google', usd: 1, budget: null, workersUsd: 1, sessionsUsd: 0, level: 'none' }] }
const PI_IDS = ['pi-spend', 'pi-title', 'gauges', 'usage', 'usage-title', 'accounts', 'accounts-title', 'tokens', 'tokens-title', 'work-week', 'day-mode']
const nodesIn = (node, pick) => [...(pick(node) ? [node] : []), ...(node.children || []).flatMap(c => nodesIn(c, pick))]
// app.js loaded afresh as the side bar loads it: a webview API whose posts the test reads.
const sideBarPage = () => {
  const posted = []
  const file = require.resolve('../../coordinator/dashboard/app.js')
  const saved = require.cache[file]
  delete require.cache[file]
  globalThis.acquireVsCodeApi = () => ({ postMessage: m => posted.push(m), getState: () => undefined, setState: () => {} })
  try { return { side: require(file), posted } } finally { delete globalThis.acquireVsCodeApi; require.cache[file] = saved }
}

// One item of each kind sessions.py makes, one this page does not know, and two with no row here: a closed chat's
// question and an outside chat's.
const needsBoard = (over = {}) => {
  const at = new Date(Date.now() - 5 * 60_000).toISOString()
  const own = { name: 'maps', id: 'm', why: 'Which map?', run: '', at, later: false, gone: false }
  const items = [
    { kind: 'ask', atPc: true, session: 's', ask: 2, now: true }, { kind: 'prompt', atPc: true, session: 'g', unverified: true },
    { kind: 'open', atPc: true, session: 'd', own: { ...own, id: 'd' } }, { kind: 'offer', atPc: true, offer: 'u-1' },
    { kind: 'ask', atPc: false, session: 's', ask: 1, also: ['maps', 'docs'] }, { kind: 'stuck', atPc: false, session: 'g' },
    { kind: 'ask', atPc: false, session: 'm', ask: 7, own }, { kind: 'survey', atPc: false, session: 's', text: 'Rate the week' },
    { kind: 'stuck', atPc: false, session: 'pi-1', own: { ...own, name: 'scout', id: 'pi-1', why: '(outside, unverified) "Which <b>trail</b>?"', at: '', outside: true } }]
  return { ...board([
    session({ name: 'ships', id: 's', asks: [{ id: 1, run: '', why: 'Paint it red?', at }, { id: 2, run: '', why: 'Which dock?', at, dialog: true }] }),
    session({ name: 'guns', id: 'g', state: 'waiting', unverified: true, waitingFor: 'permission', status: status({ stuck: 'Which sight?' }) })]),
    notRunning: [{ id: 'm', name: 'maps' }, { id: 'd', name: 'docs', openMe: true, ready: 2 }],
    offers: [{ uuid: 'u-1', name: 'radar', why: 'the radar work', at }],
    needs: { count: items.length, questions: 5, atPc: 4, items }, ...over }
}
const NEEDS_IDS = ['needs', 'needs-rows', 'needs-title', 'needs-summary', 'needs-relayed', 'reports-box', 'reports-title', 'reports-rows']
const drawNeeds = (b, from = page) => {
  const dom = fakeDom(NEEDS_IDS)
  withDom(dom, () => from.renderNeeds(b, from.needsOf(b), new Set()))
  const rows = nodesIn(dom.byId['needs-rows'], n => /(^| )need-item( |$)/.test(n.className ?? '')
    || (/(^| )row needs( |$)/.test(n.className ?? '') && !n.className.includes('need-group')))
  return { ...dom.byId, rows, text: dom.byId['needs-rows'].textContent }
}

test('needs you: every item is a row, an unknown kind too, and the number is the data’s own', () => {
  const b = needsBoard()
  const { rows, text, 'needs-title': title } = drawNeeds(b)
  assert.equal(rows.length, b.needs.count)
  assert.equal(title.textContent, 'Needs you 9')
  assert.equal(page.boardNeedsCount(b), 9)
  assert.ok(text.indexOf('At the PC 4') === 0 && text.indexOf('Questions 5') > 0, 'the part with something waiting now is first')
  for (const words of ['Which dock? (dialog open: answer at the PC)', 'waiting on you now', 'May be waiting for permission', 'open me: docs, 2 ready',
    'new session, start it: the radar work', 'also asked by maps, docs', 'Which sight?', 'Which map?', 'Rate the week', 'scout', '(outside, unverified) "Which <b>trail</b>?"'])
    assert.ok(text.includes(words), words)
  const outside = rows.find(n => n.textContent.includes('trail'))
  assert.deepEqual(nodesIn(outside, n => ['b', 'button'].includes(n.tag)), [], 'its words are text, and nothing opens or reopens it')
  assert.ok(!outside.textContent.includes('reopened') && !outside.textContent.includes('ago'))
  assert.equal(outside.textContent.split('(outside, unverified)').length, 2, 'its mark once')
  const keys = page.needsOf(b).map(page.needKey)
  assert.equal(new Set(keys).size, keys.length)
  const groups = page.needGroups(page.needsOf(b)).map(g => g.key)
  assert.equal(new Set(groups).size, groups.length)
  const questions = { ...b, needs: { count: 1, questions: 1, atPc: 0, items: [b.needs.items[4]] } }
  assert.ok(drawNeeds(questions).text.startsWith('Questions 1') && !drawNeeds(questions).text.includes('At the PC'), 'an empty part is not drawn')
})

test('needs you: a closed chat’s question offers Reopen, or says its chat cannot come back; its command is never typed', () => {
  const { side, posted } = sideBarPage()
  const [item] = needsBoard().needs.items.filter(i => i.session === 'm')
  const drawn = (own, notRunning) => drawNeeds(needsBoard({ notRunning, needs: { count: 1, questions: 1, atPc: 0,
    items: [{ ...item, own: { ...item.own, ...own } }] } }), side)
  const buttons = d => nodesIn(d['needs-rows'], n => n.tag === 'button')
  const open = drawn({ run: 'git push' }, [{ id: 'm', name: 'maps' }])
  assert.deepEqual(buttons(open).map(n => n.textContent), ['reopen'])
  assert.ok(open.text.includes('git push'))
  buttons(open)[0].listeners.click({ stopPropagation() {} })
  assert.deepEqual(posted, [{ type: 'reopen', id: 'm' }])
  const gone = drawn({ gone: true }, [{ id: 'm', name: 'maps', transcriptGone: true }])
  assert.deepEqual(buttons(gone), [])
  assert.ok(gone.text.includes('Which map?') && gone.text.includes('its chat cannot be reopened'))
})

test('needs you: reports sit in a fold of their own while somebody coordinates, else in one row', () => {
  const raised = [{ where: 'one.md', title: 'Fix the hook', at: '' }]
  const seated = drawNeeds(needsBoard({ raised, reports: { raised: 1, undelivered: 2 } }))
  assert.equal(seated['reports-box'].hidden, false)
  assert.equal(seated['reports-title'].textContent, 'Reports for the coordinator 3')
  assert.deepEqual(seated['reports-rows'].children.map(n => n.textContent),
    ['one.md: Fix the hook', '2 undelivered messages between chats in the last day'])
  assert.equal(seated.rows.length, 9)
  assert.equal(drawNeeds(needsBoard({ reports: { raised: 0, undelivered: 0 } }))['reports-box'].hidden, true)
  const alone = drawNeeds(needsBoard({ raised, needs: { count: 1, questions: 1, atPc: 0,
    items: [{ kind: 'reports', atPc: false, text: '1 report about Sinter: ask any chat to go through it.' }] } }))
  assert.equal(alone['reports-box'].hidden, true)
  assert.equal(alone.rows.length, 1)
  assert.ok(alone.text.includes('1 report about Sinter') && !alone.text.includes('Fix the hook'))
})

test('needs you: older data draws every row, no part and no number', () => {
  const { needs, ...older } = needsBoard({ raised: [{ where: 'one.md', title: 'Fix the hook', at: '' }] })
  const { rows, text, 'needs-title': title } = drawNeeds(older)
  assert.equal(rows.length, 7) // two asks, a prompt, a stuck line, a chat to open, an offer and a report
  assert.equal(title.textContent, 'Needs you')
  assert.equal(page.boardNeedsCount(older), 0)
  assert.ok(!text.includes('Questions') && text.includes('Fix the hook') && text.includes('Paint it red?'))
})

test('only the same coordinator can regain focus on a waiting question, alone or grouped', () => {
  const { side, posted } = sideBarPage()
  const dom = fakeDom(['needs'])
  const rows = dom.byId.needs
  withDom(dom, () => {
    for (const grouped of [false, true]) {
      const draw = id => side.keepFocus(dom.document, () => rows, () => {
        const asks = grouped ? [{ id: 1, why: 'Review', at: NOW_ISO() }] : []
        const b = board([], coordinator({ id, state: 'waiting', asks }))
        const needs = side.needsOf(b)
        assert.equal(needs.length, grouped ? 2 : 1)
        rows.replaceChildren()
        rows.append(grouped ? side.needGroupRow(b, side.needGroups(needs)[0], new Set(), true)
          : side.needRow(b, needs[0], new Set()))
      })
      const waiting = () => nodesIn(rows, n => n.attributes?.['data-focus'] === 'need:coordinator#now')[0]
      draw('lead-1')
      waiting().focus()
      draw('lead-1')
      assert.equal(dom.document.activeElement, waiting())
      draw('lead-2')
      assert.equal(dom.document.activeElement, dom.document.body)
    }
    assert.deepEqual(posted, [])
  })
})

test('Run focus follows only the exact request and never stores commands in attributes or posts on redraw', () => {
  const { side, posted } = sideBarPage()
  const dom = fakeDom(['needs'])
  const into = dom.byId.needs
  const run = 'sample command with spaces'
  const ask = { id: 8, at: '2026-11-01T10:00:00Z', run }
  withDom(dom, () => {
    const draw = (session, request) => {
      into.replaceChildren()
      into.append(side.runLine({ session, ask: request, run: request.run }))
    }
    for (const [session, request, same] of [['s1', { ...ask }, true], ['s2', ask, false],
      ['s1', { ...ask, id: 9 }, false], ['s1', { ...ask, at: '2026-11-01T10:01:00Z' }, false],
      ['s1', { ...ask, run: run + ' ' }, false]]) {
      draw('s1', ask)
      assert.equal(JSON.stringify(into.children[0].attributes).includes(run), false)
      into.children[0].focus()
      side.keepFocus(dom.document, () => into, () => draw(session, request))
      assert.equal(dom.document.activeElement, same ? into.children[0] : dom.document.body)
    }
    assert.deepEqual(posted, [])
  })
})

test('renderPiSpend: a row per provider, its total, cap and level; a browser page has no control; no Pi, no section', () => {
  const dom = fakeDom(PI_IDS)
  withDom(dom, () => {
    page.renderPiSpend({ ...board([]), pi: PI })
    const text = dom.byId['pi-spend'].textContent
    assert.ok(text.includes('anthropic') && text.includes('$18.50 of $20.00') && text.includes('wind-down'), text)
    assert.ok(text.includes('google') && text.includes('$1.00') && !text.includes('$1.00 of'), text)
    assert.equal(dom.byId['pi-spend'].hidden, false)
    assert.equal(dom.byId['pi-title'].hidden, false)
    assert.deepEqual(nodesIn(dom.byId['pi-spend'], n => n.tag === 'button' || n.tag === 'input'), [])
    page.renderPiSpend({ ...board([]), pi: null })
    assert.equal(dom.byId['pi-spend'].hidden, true)
    assert.equal(dom.byId['pi-title'].hidden, true)
    assert.equal(dom.byId['pi-spend'].children.length, 0)
  })
})

const piPlan = over => ({ provider: 'openai', tokens5h: 1234, tokens7d: 1234567, cacheRead5h: 5600,
  cacheRead7d: 8901234, workerRuns7d: 2, out: null, ...over })

test('renderPiSpend: diagnostic replaces stale spend, plans and actions with wrapping plain text', () => {
  const { side, posted } = sideBarPage()
  const dom = fakeDom(PI_IDS)
  withDom(dom, () => {
    const title = dom.byId['pi-title']
    const list = dom.byId['pi-spend']
    const draw = pi => side.renderPiSpend({ ...board([]), pi })
    const box = () => nodesIn(list, n => n.tag === 'input')[0]
    draw(PI)
    box().value = '31'
    box().listeners.input()
    const warning = 'Resolve <b>openai-codex</b> & retry before dispatch.'
    const budgets = ['anthropic: monthly 25.00 USD, turns 40', 'long'.repeat(30) + ': <em>0</em> fix rounds']
    draw({ ...PI, spend: [{ ...PI.spend[0], budget: 31 }], plan: [piPlan()], diagnostic: { warning, budgets } })
    assert.equal(title.textContent, 'Pi configuration')
    assert.ok(!title.hidden && !list.hidden)
    const details = list.children.filter(n => n.tag === 'dd')
    assert.deepEqual(details.map(n => n.textContent), [warning, ...budgets])
    assert.ok(details[0].className.includes('warn'))
    for (const detail of details) {
      assert.ok(detail.className.split(' ').includes('usage'))
      assert.equal(detail.style.overflowWrap, 'anywhere')
    }
    assert.ok(list.children.filter(n => n.tag === 'dt').every(n => n.className === 'wide'))
    assert.deepEqual(nodesIn(list, n => ['button', 'input', 'meter', 'a', 'b', 'em'].includes(n.tag)), [])
    assert.doesNotMatch(list.textContent, /\$|wind-down|Set cap|ChatGPT|tokens|typed into/)
    draw(PI)
    assert.equal(title.textContent, 'Pi spend this month')
    assert.equal(box().attributes.value, '31')
    assert.ok(!list.textContent.includes(warning) && list.textContent.includes('$18.50 of $20.00'))
    assert.deepEqual(posted, [])
  })
})

test('renderPiSpend: diagnostic without other limits survives refusal and clears on a missing summary', () => {
  const { side, posted } = sideBarPage()
  const dom = fakeDom(PI_IDS)
  withDom(dom, () => {
    const title = dom.byId['pi-title']
    const list = dom.byId['pi-spend']
    const draw = pi => side.renderPiSpend({ ...board([]), pi })
    draw(PI)
    const [box] = nodesIn(list, n => n.tag === 'input')
    box.value = '24'
    box.listeners.input()
    nodesIn(list, n => n.tag === 'button')[0].listeners.click()
    const warning = 'Resolve the reserved local name before dispatch.'
    const diagnostic = { ...PI, spend: [], diagnostic: { warning, budgets: [] } }
    draw(diagnostic)
    side.piCapRefused('anthropic')
    assert.ok(!list.hidden && !title.hidden && list.textContent.includes(warning))
    assert.doesNotMatch(list.textContent, /USD|\$|Set cap|typed into|Configured limits/)
    assert.deepEqual(nodesIn(list, n => ['button', 'input'].includes(n.tag)), [])
    draw(PI)
    assert.equal(nodesIn(list, n => n.tag === 'input')[0].attributes.value, '24')
    assert.doesNotMatch(list.textContent, /typed into/)
    draw(diagnostic)
    draw(null)
    assert.ok(list.hidden && title.hidden)
    assert.equal(list.textContent, '')
    assert.deepEqual(posted, [{ type: 'setCap', provider: 'anthropic', usd: 24 }])
  })
})

for (const [kind, diagnostic] of Object.entries({
  empty: {}, array: [], number: 7, null: null, undefined: undefined, string: 'hidden',
  missingWarning: { budgets: ['hidden'] }, blankWarning: { warning: '  ', budgets: ['hidden'] },
  wrongWarning: { warning: 4, budgets: [] }, missingLimits: { warning: 'hidden' },
  wrongLimits: { warning: 'hidden', budgets: 'not a list' },
  blankLimit: { warning: 'hidden', budgets: ['hidden', '\t'] },
  wrongLimit: { warning: 'hidden', budgets: ['hidden', { value: 'hidden' }] },
})) {
  test(`renderPiSpend: damaged diagnostic (${kind}) hides stale actions until a normal publication`, () => {
    const { side, posted } = sideBarPage()
    const dom = fakeDom(PI_IDS)
    withDom(dom, () => {
      const list = dom.byId['pi-spend']
      const title = dom.byId['pi-title']
      const draw = pi => side.renderPiSpend({ ...board([]), pi })
      draw(PI)
      const [box] = nodesIn(list, n => n.tag === 'input')
      box.value = '31'
      box.listeners.input()
      const stale = { ...PI, spend: [{ ...PI.spend[0], budget: 31 }], plan: [piPlan()], diagnostic }
      assert.doesNotThrow(() => draw(stale))
      assert.ok(!title.hidden && !list.hidden)
      assert.equal(title.textContent, 'Pi configuration')
      assert.deepEqual(list.children.map(n => n.textContent), ['Configuration unavailable', 'Unreadable Pi diagnostic.'])
      assert.deepEqual(nodesIn(list, n => ['button', 'input', 'meter', 'a'].includes(n.tag)), [])
      draw(PI)
      assert.equal(title.textContent, 'Pi spend this month')
      assert.ok(list.textContent.includes('$18.50 of $20.00'))
      assert.equal(nodesIn(list, n => n.tag === 'input')[0].attributes.value, '31')
      assert.deepEqual(posted, [])
    })
  })
}

test('renderPiSpend: plan-only rows pair each window with cache reads, no money, meter or controls', () => {
  const { side, posted } = sideBarPage()
  const dom = fakeDom(PI_IDS)
  withDom(dom, () => {
    const plan = [piPlan(), piPlan({ provider: 'openai-codex', tokens5h: 0, cacheRead5h: 0, workerRuns7d: 1 })]
    side.renderPiSpend({ ...board([]), pi: { ...PI, spend: [], plan } })
    const list = dom.byId['pi-spend']
    assert.equal(list.hidden, false)
    assert.equal(dom.byId['pi-title'].hidden, false)
    assert.equal(dom.byId['pi-title'].textContent, 'Pi plan use')
    assert.deepEqual(list.children.map(n => n.tag), ['dt', 'dd', 'dt', 'dd'])
    const [first, firstUse, second, secondUse] = list.children
    assert.equal(first.textContent, 'ChatGPT plan (openai)')
    assert.equal(second.textContent, 'ChatGPT plan (openai-codex)')
    assert.ok(firstUse.textContent.includes('5 h · 1,234 tokens, 5,600 cache reads'))
    assert.ok(firstUse.textContent.includes('7 d · 1,234,567 tokens, 8,901,234 cache reads'))
    assert.ok(firstUse.textContent.includes('2 worker runs in 7 d'))
    assert.ok(secondUse.textContent.includes('5 h · 0 tokens, 0 cache reads'))
    assert.ok(secondUse.textContent.includes('1 worker run in 7 d'))
    assert.doesNotMatch(list.textContent, /[$%]|USD|quota|remaining|cap|monthly|out until/i)
    assert.deepEqual(nodesIn(list, n => ['button', 'input', 'meter'].includes(n.tag) || /meter|warn/.test(n.className)), [])
    assert.deepEqual(posted, [])
  })
})

test('renderPiSpend: a plan that is not a list draws no plan rows and keeps the spend rows (F-M8)', () => {
  for (const plan of [{}, 'x', 5, { provider: 'openai' }]) {
    const dom = fakeDom(PI_IDS)
    withDom(dom, () => {
      page.renderPiSpend({ ...board([]), pi: { ...PI, plan } })
      const list = dom.byId['pi-spend']
      assert.equal(dom.byId['pi-title'].textContent, 'Pi spend this month', JSON.stringify(plan))
      assert.ok(list.textContent.includes('$18.50 of $20.00'))
      assert.doesNotMatch(list.textContent, /ChatGPT plan/)
    })
  }
})

test('renderPiSpend: plan limit warnings use the reported UTC reset or the provider-specific manual clear', () => {
  const dom = fakeDom(PI_IDS)
  withDom(dom, () => {
    const since = '2026-12-12T21:00:00Z'
    const plan = [piPlan({ out: { since, until: '2026-12-13T02:30:00Z' } }),
      piPlan({ provider: 'openai-codex', out: { since, until: null } })]
    page.renderPiSpend({ ...board([]), pi: { ...PI, spend: [], plan } })
    const warned = nodesIn(dom.byId['pi-spend'], n => n.tag === 'dd' && n.className.split(' ').includes('warn'))
    assert.equal(warned.length, 2)
    assert.match(warned[0].textContent, /out until 2026-12-13 02:30:00 UTC/)
    assert.doesNotMatch(warned[0].textContent, /plan-clear/)
    assert.match(warned[1].textContent, /out until cleared/)
    assert.match(warned[1].textContent, /After access returns, run this Sinter command/)
    assert.deepEqual(nodesIn(warned[1], n => n.tag === 'code').map(n => n.textContent),
      ['sessions.py pi models plan-clear openai-codex'])
    assert.doesNotMatch(warned[0].textContent, /after access returns|sessions\.py/i)
    assert.doesNotMatch(warned[1].textContent, /UTC/)
  })
})

test('renderPiSpend: long plan labels and numbers span both grid columns beside a working API cap', () => {
  const { side, posted } = sideBarPage()
  const dom = fakeDom(PI_IDS)
  withDom(dom, () => {
    const plan = [piPlan({ provider: 'openai-codex', tokens7d: 987654321012345, workerRuns7d: 1000 })]
    side.renderPiSpend({ ...board([]), pi: { ...PI, plan } })
    const list = dom.byId['pi-spend']
    const [label, usage] = list.children.slice(-2)
    assert.equal(label.textContent, 'ChatGPT plan (openai-codex)')
    assert.equal(label.className, 'wide')
    assert.equal(usage.className, 'usage')
    const css = dashFile('style.css')
    for (const selector of ['.gauges dt.wide', '.gauges .usage'])
      assert.match(ruleOf(css, selector), /grid-column: 1 \/ -1/)
    assert.equal(usage.style.overflowWrap, 'anywhere')
    assert.ok(usage.textContent.includes('987,654,321,012,345 tokens'))
    assert.ok(usage.textContent.includes('1,000 worker runs in 7 d'))
    assert.doesNotMatch(usage.textContent, /[$%]|USD|cap/i)
    assert.equal(nodesIn(list, n => n.tag === 'button').length, 1)
    const [input] = nodesIn(list, n => n.tag === 'input')
    assert.equal(input.attributes['data-focus'], 'pi-cap:anthropic')
    input.value = '23.5'
    input.listeners.input()
    nodesIn(list, n => n.tag === 'button')[0].listeners.click()
    assert.deepEqual(posted, [{ type: 'setCap', provider: 'anthropic', usd: 23.5 }])
    assert.ok(list.textContent.includes('ChatGPT plan (openai-codex)'))
  })
})

test('renderPiSpend: no plan key restores the old heading, API layout and cap draft after a mixed board', () => {
  const { side } = sideBarPage()
  const dom = fakeDom(PI_IDS)
  withDom(dom, () => {
    const draw = pi => side.renderPiSpend({ ...board([]), pi })
    const title = dom.byId['pi-title']
    const list = dom.byId['pi-spend']
    draw({ ...PI, plan: [piPlan()] })
    assert.equal(title.textContent, 'Pi plan use and monthly API spend')
    const input = () => nodesIn(list, n => n.tag === 'input')[0]
    input().value = '31'
    input().listeners.input()
    for (const legacy of [PI, { ...PI, plan: [] }]) {
      draw(legacy)
      assert.equal(title.textContent, 'Pi spend this month')
      assert.deepEqual(list.children.map(n => [n.tag, n.className]), [['dt', ''], ['dd', 'warn'], ['dt', ''], ['dd', '']])
      assert.ok(list.textContent.includes('$18.50 of $20.00'))
      assert.equal(input().attributes.value, '31')
    }
    draw({ ...PI, spend: [], plan: [] })
    assert.ok(list.hidden && title.hidden)
  })
})

test('renderPiSpend: a diagnostic cannot acknowledge the focused draft on blur', () => {
  const { side, posted } = sideBarPage()
  const dom = fakeDom(PI_IDS)
  withDom(dom, () => {
    const draw = pi => side.renderPiSpend({ ...board([]), pi })
    const input = () => nodesIn(dom.byId['pi-spend'], n => n.tag === 'input')[0]
    draw(PI)
    const box = input()
    box.focus()
    box.value = '31'
    box.listeners.input()
    draw({ ...PI, spend: [{ ...PI.spend[0], budget: 31 }], diagnostic: null })
    box.listeners.blur()
    assert.equal(input(), undefined)
    draw(PI)
    assert.equal(input().attributes.value, '31')
    assert.deepEqual(posted, [])
  })
})

test('renderPiSpend: changing plan rows preserves an active API cap editor', () => {
  const { side, posted } = sideBarPage()
  const dom = fakeDom(PI_IDS)
  withDom(dom, () => {
    const input = () => nodesIn(dom.byId['pi-spend'], n => n.tag === 'input')[0]
    side.renderPiSpend({ ...board([]), pi: PI })
    const box = input()
    box.focus()
    box.value = ''
    box.listeners.input()
    for (const plan of [[piPlan()], [piPlan(), piPlan({ provider: 'openai-codex' })], []]) {
      side.renderPiSpend({ ...board([]), pi: { ...PI, plan, spend: [...PI.spend].reverse() } })
      assert.equal(input(), box)
      assert.equal(dom.document.activeElement, box)
      assert.equal(box.value, '')
    }
    assert.deepEqual(posted, [])
  })
})

test('renderPiSpend: an older page without #pi-spend draws nothing and throws nothing', () => {
  withDom(fakeDom([]), () => assert.doesNotThrow(() => page.renderPiSpend({ ...board([]), pi: PI })))
})

const TYPED = 'typed into the Sinter: set cap terminal: press Enter to apply'

test('Set cap (j438): in the side bar on capped rows only; Save posts setCap with the number, never a request; the row says where it went', () => {
  const { side, posted } = sideBarPage()
  const dom = fakeDom(PI_IDS)
  withDom(dom, () => {
    side.renderPiSpend({ ...board([]), pi: PI })
    const saves = nodesIn(dom.byId['pi-spend'], n => n.tag === 'button')
    assert.equal(saves.length, 1) // anthropic's: google has no cap
    assert.match(saves[0].attributes.title, /sessions\.py pi models budget anthropic --monthly-usd/)
    assert.ok(saves[0].attributes.title.includes(TYPED), saves[0].attributes.title)
    const inputs = nodesIn(dom.byId['pi-spend'], n => n.tag === 'input')
    assert.equal(inputs.length, 1)
    assert.equal(inputs[0].attributes.value, '20')
    inputs[0].value = '25.5'
    saves[0].listeners.click({ stopPropagation() {} })
    assert.deepEqual(posted, [{ type: 'setCap', provider: 'anthropic', usd: 25.5 }])
    const text = dom.byId['pi-spend'].textContent
    assert.ok(text.includes(TYPED), text)
    assert.ok(!text.includes('asked'), text) // nothing waits on a request file
    // Not a number: nothing is posted.
    const again = nodesIn(dom.byId['pi-spend'], n => n.tag === 'input')[0]
    again.value = 'lots'
    nodesIn(dom.byId['pi-spend'], n => n.tag === 'button')[0].listeners.click({ stopPropagation() {} })
    assert.equal(posted.length, 1)
  })
})

// Fix M2: the page checks as capCommand does before it says typed; the extension's capRefused drops the hint.
test('Set cap: a value capCommand refuses gets no typed hint; capRefused clears one', () => {
  const { side, posted } = sideBarPage()
  const dom = fakeDom(PI_IDS)
  const save = value => {
    const box = nodesIn(dom.byId['pi-spend'], n => n.tag === 'input')[0]
    box.value = value
    nodesIn(dom.byId['pi-spend'], n => n.tag === 'button')[0].listeners.click({ stopPropagation() {} })
  }
  withDom(dom, () => {
    side.renderPiSpend({ ...board([]), pi: PI })
    for (const value of ['1.005', '-1', String(side.PI_CAP_USD_MOST + 0.01)]) {
      save(value)
      assert.ok(!dom.byId['pi-spend'].textContent.includes(TYPED), value)
    }
    assert.equal(posted.length, 3) // posted all the same: the extension's warning names the value
    save('25.5')
    assert.ok(dom.byId['pi-spend'].textContent.includes(TYPED))
    side.piCapRefused('anthropic')
    assert.ok(!dom.byId['pi-spend'].textContent.includes(TYPED))
  })
})

test("the page's CAP_USD_MOST copy is board.ts's (fix M2)", () => {
  const { side } = sideBarPage()
  assert.equal(side.PI_CAP_USD_MOST, require('../board.js').CAP_USD_MOST)
})

// j417 review M3, M4: a typed box keeps its text through Save and redraws (another provider's too) until the board
// shows that cap; j438: only the saved provider's row says where the command went, until then.
test('Set cap keeps focus through save, reorder and refusal without posting again or losing the draft', () => {
  const { side, posted } = sideBarPage()
  const dom = fakeDom(PI_IDS)
  const current = { ...board([]), pi: PI }
  const control = key => nodesIn(dom.byId['pi-spend'], n => n.attributes?.['data-focus'] === key)[0]
  const input = () => control('pi-cap:anthropic')
  const save = () => control('pi-save:anthropic')
  withDom(dom, () => {
    side.renderPiSpend(current)
    input().value = '25.5'
    input().listeners.input({})
    save().focus()
    save().listeners.click({ stopPropagation() {} })
    assert.equal(dom.document.activeElement, save())
    side.renderPiSpend({ ...current, pi: { ...PI, spend: [...PI.spend].reverse() } })
    assert.equal(dom.document.activeElement, save())
    input().focus()
    side.piCapRefused('anthropic')
    assert.equal(dom.document.activeElement, input())
    assert.equal(input().attributes.value, '25.5')
    side.renderPiSpend({ ...current, pi: null })
    assert.equal(dom.document.activeElement, dom.document.body)
    assert.deepEqual(posted, [{ type: 'setCap', provider: 'anthropic', usd: 25.5 }])
  })
})

test('Set cap refreshes an untouched editor and submits the latest cap, including zero', () => {
  const { side, posted } = sideBarPage()
  const dom = fakeDom(PI_IDS)
  const spend = dom.byId['pi-spend']
  const draw = budget => side.renderPiSpend({ ...board([]), pi: { ...PI, spend: [{ ...PI.spend[0], budget }] } })
  withDom(dom, () => {
    draw(30)
    for (const amount of [0, 83.75]) {
      const editor = nodesIn(spend, n => n.tag === 'input')[0]
      editor.value = editor.attributes.value
      editor.focus()
      draw(amount)
      assert.equal(dom.document.activeElement, editor)
      assert.equal(editor.value, String(amount))
      assert.deepEqual(posted, [])
      const save = nodesIn(spend, n => n.tag === 'button')[0]
      save.focus()
      save.listeners.click()
      assert.deepEqual(posted.splice(0), [{ type: 'setCap', provider: 'anthropic', usd: amount }])
    }
  })
})

test('Set cap treats input equal to the current budget as an edit until blur', () => {
  const { side, posted } = sideBarPage()
  const dom = fakeDom(PI_IDS)
  const draw = budget => side.renderPiSpend({ ...board([]), pi: { ...PI, spend: [{ ...PI.spend[0], budget }] } })
  withDom(dom, () => {
    draw(12)
    const editor = nodesIn(dom.byId['pi-spend'], n => n.tag === 'input')[0]
    editor.focus()
    editor.value = '12' // the native editor also reports this for a partial decimal
    editor.listeners.input()
    draw(12)
    draw(0)
    assert.equal(editor.value, '12')
    draw(12)
    editor.listeners.blur()
    editor.focus()
    draw(0)
    assert.equal(editor.value, '0')
    assert.deepEqual(posted, [])
  })
})

test('Set cap never detaches a focused number editor, even as figures and provider order change', () => {
  const { side, posted } = sideBarPage()
  const dom = fakeDom(PI_IDS)
  const spend = dom.byId['pi-spend']
  const draw = rows => side.renderPiSpend({ ...board([]), pi: { ...PI, spend: rows } })
  const input = () => nodesIn(spend, n => n.attributes?.['data-focus'] === 'pi-cap:anthropic')[0]
  withDom(dom, () => {
    draw(PI.spend)
    const editor = input()
    editor.focus()
    // A partial sign has an empty value. Reading it back cannot recreate the native edit.
    editor.value = ''
    editor.listeners.input({})
    const updated = PI.spend.map(r => r.provider === 'anthropic' ? { ...r, usd: 19, level: 'warn' } : r).reverse()
    draw(updated)
    assert.equal(input(), editor)
    assert.equal(dom.document.activeElement, editor)
    assert.equal(editor.value, '')
    assert.equal(editor.closest('dd').className, 'warn')
    assert.match(editor.closest('dd').textContent, /19\.00/)
    draw([...updated, ...updated])
    assert.equal(dom.document.activeElement, dom.document.body)
    assert.deepEqual(posted, [])
  })
})

test('Set cap: only the saved row says typed; drafts stay until the board shows the cap', () => {
  const { side, posted } = sideBarPage()
  const dom = fakeDom(PI_IDS)
  const two = { ...PI, spend: [...PI.spend, { provider: 'openai', usd: 3, budget: 10, workersUsd: 3, sessionsUsd: 0, level: 'ok' }] }
  const rowText = provider => { const kids = dom.byId['pi-spend'].children
    return kids[kids.findIndex(k => k.textContent === provider) + 1].textContent }
  const boxOf = provider => nodesIn(dom.byId['pi-spend'], n => n.tag === 'input')
    .find(n => n.attributes['data-focus'] === `pi-cap:${provider}`)
  withDom(dom, () => {
    side.renderPiSpend({ ...board([]), pi: two })
    boxOf('openai').value = '12'
    boxOf('openai').listeners.input({})
    boxOf('anthropic').value = '25.5'
    boxOf('anthropic').listeners.input({})
    nodesIn(dom.byId['pi-spend'], n => n.tag === 'button')[0].listeners.click({ stopPropagation() {} })
    assert.deepEqual(posted, [{ type: 'setCap', provider: 'anthropic', usd: 25.5 }])
    side.renderPiSpend({ ...board([]), pi: two })
    assert.ok(rowText('anthropic').includes(TYPED), rowText('anthropic'))
    assert.ok(!rowText('openai').includes('typed'), rowText('openai'))
    assert.ok(!rowText('google').includes('typed'), rowText('google'))
    assert.equal(boxOf('anthropic').attributes.value, '25.5') // M4: not the old cap while the user decides
    assert.equal(boxOf('openai').attributes.value, '12') // M3: another provider's typing kept
    const applied = { ...two, spend: two.spend.map(r => r.provider === 'anthropic' ? { ...r, budget: 25.5 } : r) }
    side.renderPiSpend({ ...board([]), pi: applied })
    assert.ok(!rowText('anthropic').includes('typed'), rowText('anthropic')) // the board shows it: applied
    side.renderPiSpend({ ...board([]), pi: two }) // the draft went once the board showed 25.5
    assert.equal(boxOf('anthropic').attributes.value, '20')
  })
})

// j475: a session's background tasks (a run_in_background shell, a Monitor) under it, like its agents.
const BG_NOW = Date.parse('2026-12-11T20:00:00Z')
const bgAt = minutes => new Date(BG_NOW - minutes * 60_000).toISOString()
const bgLine = over => ({ what: 'full test tier', kind: 'shell', state: 'running', since: bgAt(12), endedAt: null, ...over })

test('backgroundLineText: running says kind, what and how long; ended says how, how long it ran and when', () => {
  assert.deepEqual(page.backgroundLineText(bgLine(), BG_NOW), { text: 'shell: full test tier · 12 min', tone: 'on' })
  assert.deepEqual(page.backgroundLineText(bgLine({ kind: 'monitor', what: 'deploy log', since: bgAt(0) }), BG_NOW),
    { text: 'monitor: deploy log · under 1 min', tone: 'on' })
  assert.deepEqual(page.backgroundLineText(bgLine({ state: 'failed', since: bgAt(30), endedAt: bgAt(4) }), BG_NOW),
    { text: 'failed: full test tier · ran 26 min · 4 min ago', tone: 'warn' })
  for (const state of ['done', 'stopped', 'ended'])
    assert.deepEqual(page.backgroundLineText(bgLine({ state, since: bgAt(30), endedAt: bgAt(4) }), BG_NOW),
      { text: `${state}: full test tier · ran 26 min · 4 min ago`, tone: 'dim' })
  assert.deepEqual(page.backgroundLineText(bgLine({ since: 'nonsense' }), BG_NOW), { text: 'shell: full test tier', tone: 'on' })
})

test('sessionRow: its background lines lead the body, folded or open; none in data from before j475', () => {
  const dom = fakeDom([])
  withDom(dom, () => {
    const s = session({ id: 'bg1', name: 'ships', isBusy: true, idleMinutes: null, status: status({ doing: 'waits on its tests' }),
      background: [bgLine({ since: new Date(Date.now() - 12 * 60_000).toISOString() }),
        bgLine({ what: 'lint', state: 'failed', since: new Date(Date.now() - 9 * 60_000).toISOString(), endedAt: new Date(Date.now() - 2 * 60_000).toISOString() })],
      backgroundRunning: 1 })
    const text = page.sessionRow(s, board([s]), new Set()).textContent
    assert.ok(text.includes('shell: full test tier · 12 min'), text)
    assert.ok(text.includes('failed: lint · ran 7 min · 2 min ago'), text)
    assert.ok(text.indexOf('full test tier') < text.indexOf('waits on its tests'), 'before its doing line')
    const old = session({ id: 'bg2', name: 'guns', isBusy: true, idleMinutes: null })
    assert.ok(!page.sessionRow(old, board([old]), new Set()).textContent.includes('shell:'))
  })
})

test('backgroundBoxes: a hollow box per running background task, at most ten; none for none or older data', () => {
  assert.deepEqual([undefined, null, 0, -1, 1, 3, 14].map(page.backgroundBoxes), [0, 0, 0, 0, 1, 3, 10])
})

// ---- Sinter update: the board's line, and in the side bar a button that asks the extension (it confirms) ---------

const UPDATE = { class: 'forward', incoming: 3, line: 'Sinter update available: 3 new (python sinter.py update)' }

test('the Sinter update line sits in the header, above the coordinator line', () => {
  assert.ok(inOrder(dashFile('index.html'), ['head', 'stale-row', 'sinter-update', 'coordinator']))
})

test('renderSinterUpdate in the side bar: line and an Update Sinter button only when the board has one; the click posts updateSinter alone', () => {
  const { side, posted } = sideBarPage()
  const dom = fakeDom(['sinter-update'])
  const el = dom.byId['sinter-update']
  withDom(dom, () => {
    for (const shown of [null, undefined]) {
      side.renderSinterUpdate({ ...board([]), sinter_update: shown })
      assert.equal(el.hidden, true)
      assert.equal(el.children.length, 0)
    }
    side.renderSinterUpdate(null)
    assert.equal(el.hidden, true)
    side.renderSinterUpdate({ ...board([]), sinter_update: UPDATE })
    assert.equal(el.hidden, false)
    assert.ok(el.textContent.includes(UPDATE.line), el.textContent)
    const buttons = nodesIn(el, n => n.tag === 'button')
    assert.equal(buttons.length, 1)
    assert.equal(buttons[0].textContent, 'Update Sinter')
    buttons[0].listeners.click({ stopPropagation() {} })
    assert.deepEqual(posted, [{ type: 'updateSinter' }])
    side.renderSinterUpdate({ ...board([]), sinter_update: null })
    assert.equal(el.hidden, true)
    assert.equal(nodesIn(el, n => n.tag === 'button').length, 0)
  })
})

test('renderSinterUpdate in a browser: the line, no button; an older page without the element draws nothing', () => {
  const dom = fakeDom(['sinter-update'])
  withDom(dom, () => {
    page.renderSinterUpdate({ ...board([]), sinter_update: UPDATE })
    assert.equal(dom.byId['sinter-update'].hidden, false)
    assert.ok(dom.byId['sinter-update'].textContent.includes(UPDATE.line))
    assert.equal(nodesIn(dom.byId['sinter-update'], n => n.tag === 'button').length, 0)
  })
  withDom(fakeDom([]), () => assert.doesNotThrow(() => page.renderSinterUpdate({ ...board([]), sinter_update: UPDATE })))
})

// j529 D4, T13: the Roles block, read-only, from the golden fixture. Labels come from sessions: text nodes only.
const rolesFixture = () => JSON.parse(require('node:fs').readFileSync(
  require('node:path').join(__dirname, '..', '..', 'coordinator', 'tests', 'fixtures', 'roles-board.json'), 'utf8')).board
const rolesBoard = over => ({ ...board([]), ...rolesFixture(), ...over })
const rolesNodes = node => [node, ...(node.children || []).flatMap(rolesNodes)]
const rolesDrawn = (b, container) => {
  const dom = fakeDom([])
  const box = container || dom.document.createElement('div')
  withDom(dom, () => page.renderRoles(box, b))
  return box
}
const rolesLines = box => box.children[1].children.map(li => [li.children[0].textContent, li.children[1].children.map(m => m.textContent)])
// Local weekday and clock, as the page writes a moment not today.
const rolesWhen = iso => {
  const d = new Date(iso), two = n => String(n).padStart(2, '0')
  const clock = `${two(d.getHours())}:${two(d.getMinutes())}`
  return d.toDateString() === new Date().toDateString() ? clock : `${['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'][d.getDay()]} ${clock}`
}

test('test_roles_block_lists_held_vacant_reserved_gone_legacy', () => {
  const box = rolesDrawn(rolesBoard())
  const when = rolesWhen('2026-12-14T11:00:00Z')
  assert.equal(box.hidden, false)
  assert.equal(box.children[0].textContent, 'Roles')
  assert.deepEqual(rolesLines(box), [
    ['builder: waiting for guns', ['takes over next: guns (holds reviewer)', 'x (Claude Code): unknown', 'x (Codex): picker']],
    ['coordinator: coordinator (before roles) (Claude Code), held', ['x (Claude Code): running', 'member: weapons $(x) (holds tester)']],
    ['planner: nobody holds it', ['member: weapons (holds tester)', 'x (Antigravity): none']],
    [`reviewer: guns (Claude Code), since ${when}, held, 2 open jobs`,
      ['guns (Claude Code): running', 'standby: lost (Claude Code), closed, 1 job of its own', 'x (Codex): picker', 'x (Pi): picker']],
    [`tester: weapons (Claude Code), since ${when}, holder-gone`,
      ['guns (Claude Code): running, left', 'weapons (Claude Code): resume', 'lost (Claude Code): recover']],
    [`writer: ghost-1, since ${when}, held`, []],
  ])
})

test('test_labels_are_text_nodes', () => {
  const roles = rolesFixture().roles
  const markup = '<img src=x onerror="alert(1)">'
  const reviewer = roles.find(r => r.role === 'reviewer')
  const changed = roles.map(r => r !== reviewer ? r : { ...r, holder: { ...r.holder, label: markup },
    members: r.members.map((m, i) => i === 1 ? { ...m, chatName: 'two\nlines' } : { ...m, chatName: null }) })
  const box = rolesDrawn(rolesBoard({ roles: changed }))
  const nodes = rolesNodes(box)
  assert.deepEqual([...new Set(nodes.filter(n => n.tag).map(n => n.tag))].sort(), ['div', 'h2', 'li', 'ul'])
  assert.ok(box.textContent.includes(`reviewer: ${markup} (Claude Code), since `))
  assert.ok(box.textContent.includes('standby: two lines (Claude Code), closed'))
  assert.ok(box.textContent.includes('member: weapons $(x) (holds tester)')) // the fixture's own newline label
  const texts = nodes.filter(n => !n.tag)
  assert.ok(texts.length > 0 && texts.every(n => !n.textContent.includes('\n')), 'every label on one line')
})

test('test_no_roles_key_renders_nothing', () => {
  const box = rolesDrawn(rolesBoard())
  assert.ok(box.children.length > 0)
  rolesDrawn(board([]), box)
  assert.equal(box.children.length, 0)
  assert.equal(box.hidden, true)
  rolesDrawn(null, box)
  assert.equal(box.children.length, 0)
  assert.equal(box.hidden, true)
})

test('test_unknown_roles_version_renders_nothing', () => {
  for (const over of [{ rolesVersion: 2 }, { rolesVersion: undefined }, { rolesVersion: '1' }, { roles: 'x' }]) {
    const box = rolesDrawn(rolesBoard())
    rolesDrawn(rolesBoard(over), box)
    assert.equal(box.children.length, 0, JSON.stringify(over))
    assert.equal(box.hidden, true)
  }
})

test('test_no_control_in_the_block', () => {
  const dom = fakeDom([])
  const control = n => ['button', 'a', 'input', 'select', 'textarea'].includes(n.tag) || Boolean(n.listeners)
    || Object.keys(n.attributes || {}).some(key => key.startsWith('data-') || ['href', 'tabindex', 'role', 'onclick'].includes(key))
  assert.ok(control(dom.document.createElement('button'))) // the check can fail
  const nodes = rolesNodes(rolesDrawn(rolesBoard()))
  assert.ok(nodes.length > 20)
  assert.deepEqual(nodes.filter(control), [])
})

// j614 S6 T3 (n63): the Sessions list by role. Chats join their board rows by `row`, their role members by `member`.
const roleMember = (member, harness, over) => ({ member, harness, label: member, joinedAt: '2026-12-14T10:00:00Z',
  leftAt: null, tag: harness === 'pi' ? 'pi' : null, chat: { harness, label: harness, mode: 'running' }, continue: null,
  row: null, state: 'idle', ...over })
const roleOf = (role, holder, members) => ({ role, revision: 1, since: null, reservedFor: null,
  state: holder ? 'held' : 'vacant', members,
  holder: holder ? { member: holder, harness: 'claude', harnessLabel: 'Claude Code', label: holder, legacy: false } : null })
const chatOf = (row, tool, role, over) => ({ row, tool, role, holder: false, open: true, busy: false, member: null, ...over })
const outsideRow = (id, over) => ({ name: id, id, status: null, seenAt: NOW_ISO(), busy: false, quietSeconds: null, open: 0,
  place: null, ...over })
const roleWorld = () => {
  const b = board([session({ name: 'calm', id: 'calm-id' }), session({ name: 'forge', id: 'forge-id', isBusy: true }),
    session({ name: 'free', id: 'free-id' })], coordinator())
  b.piSessions = [outsideRow('pi-1', { busy: true, role: null }), outsideRow('pi-2', { role: null })]
  b.antigravity = [outsideRow('ag-1')]
  b.codexSessions = [outsideRow('codex-0a1b2c3d', { seenAt: null, holder: false })]
  b.rolesVersion = 1
  b.roles = [
    roleOf('coordinator', '1', [roleMember('1', 'claude')]),
    roleOf('planner', null, [roleMember('pi-1', 'pi', { row: 'pi-1', state: 'busy' }), roleMember('5', 'claude', { state: 'closed' })]),
    roleOf('reviewer', '2', [roleMember('2', 'claude'), roleMember('3', 'claude', { state: 'closed' }),
      roleMember('codex-0a1b2c3d', 'codex', { row: 'chat-9', state: 'quiet' })]),
    roleOf('tester', null, []),
    roleOf('writer', '4', [roleMember('4', 'claude', { state: 'busy' })]),
  ]
  b.chats = [chatOf('co', 'claude', 'coordinator', { holder: true, member: '1' }),
    chatOf('calm-id', 'claude', 'reviewer', { holder: true, member: '2' }),
    chatOf('forge-id', 'claude', 'writer', { holder: true, busy: true, member: '4' }),
    chatOf('free-id', 'claude', null), chatOf('pi-1', 'pi', 'planner', { busy: true, member: 'pi-1' }),
    chatOf('pi-2', 'pi', null), chatOf('ag-1', 'antigravity', null),
    chatOf('chat-9', 'codex', 'reviewer', { member: 'codex-0a1b2c3d' }), chatOf('chat-7', 'codex', null)]
  return b
}

test('rows are roles ordered by state group', () => {
  const byRole = page.roleBoard(roleWorld())
  assert.deepEqual(byRole.coordinator.chats.map(c => [c.kind, c.chat.row]), [['coordinator', 'co']])
  assert.deepEqual(byRole.coordinator.members, []) // its holder is the coordinator's own row
  // planner: vacant, its best member busy; writer: holder busy (a tie keeps the board's order); reviewer: holder idle
  assert.deepEqual(byRole.roles.map(r => r.role.role), ['planner', 'writer', 'reviewer', 'tester'])
  assert.deepEqual(byRole.roles.map(r => r.title), ['planner: vacant, 2 members', 'writer: Claude Code, forge, busy',
    'reviewer: Claude Code, calm, idle', 'tester: vacant, 0 members'])
  const reviewer = byRole.roles[2]
  assert.deepEqual(reviewer.chats.map(c => [c.kind, c.chat.row]), [['session', 'calm-id'], ['codex', 'chat-9']])
  assert.deepEqual(reviewer.members.map(m => page.roleMemberLine(m)), ['3 (claude): running, closed'])
  assert.deepEqual(byRole.roles[0].chats.map(c => c.name), ['pi-1'])
  assert.equal(page.roleBoard({ ...roleWorld(), chats: undefined }), null) // older data: drawn as before
})

// Roles whose work moves with the seat: terrain and water held by one chat, terrain with two standby chats and a member
// that holds maps; docs held by nobody, sounds waiting for a chat.
const movedRoles = () => {
  const names = { 10: 'hills', 11: 'old hills', 12: 'first hills', 13: 'atlas' }
  const chat = (id, over) => roleMember(id, 'claude', { label: `joined ${id}`, chat: { harness: 'claude', label: 'Claude Code', mode: 'running' },
    chatName: names[id], standby: false, ownJobs: 0, ...over })
  const role = (name, holder, members, over) => ({ ...roleOf(name, holder, members), openJobs: 3, sharedWith: [],
    shownAs: holder ? null : 'nobody holds it', ...over })
  const b = board([session({ name: 'hills', id: 'hills-id', isBusy: true }), session({ name: 'old hills', id: 'old-id' }),
    session({ name: 'atlas', id: 'atlas-id' })])
  b.rolesVersion = 1
  b.roles = [
    role('docs', null, [chat('12', { state: 'closed', standby: true })]),
    role('maps', '13', [chat('13')], { openJobs: 1 }),
    role('sounds', null, [], { state: 'reserved', reservedFor: '13', shownAs: 'waiting for atlas', openJobs: 0 }),
    role('terrain', '10', [chat('11', { standby: true, ownJobs: 2 }), chat('12', { state: 'closed', standby: true, ownJobs: 1 }),
      chat('13'), chat('10', { state: 'busy' })], { sharedWith: ['water'] }),
    role('water', '10', [chat('10', { state: 'busy' })], { sharedWith: ['terrain'] }),
  ]
  b.chats = [chatOf('old-id', 'claude', 'terrain', { member: '11' }), chatOf('hills-id', 'claude', 'terrain', { holder: true, busy: true, member: '10' }),
    chatOf('atlas-id', 'claude', 'maps', { holder: true, member: '13' })]
  return b
}

test('a role is drawn once with its jobs, its holder in full and a line per standby chat; older data as before', () => {
  const b = movedRoles()
  const groupOf = (r, from, query) => {
    let group
    withDom(fakeDom([]), () => { group = page.roleGroup(r, from, new Set(), false, query) })
    return group
  }
  const drawn = (from, query = '') => Object.fromEntries(page.roleBoard(from).roles.map(r => {
    const group = groupOf(r, from, query)
    return [r.role.role, { title: r.title, group, lines: nodesIn(group, n => n.tag === 'li' && !/\brow\b/.test(n.className || ''))
      .map(n => n.textContent), rows: nodesIn(group, n => n.attributes && /^row-/.test(n.attributes.id || '')).map(n => n.attributes.id) }]
  }))
  const now = drawn(b)
  assert.deepEqual(Object.values(now).map(r => r.title).sort(), ['docs: nobody holds it, 3 open jobs',
    'maps: Claude Code, atlas, idle, 1 open job', 'sounds: waiting for atlas',
    'terrain: Claude Code, hills, busy, 3 open jobs, shared with water',
    'water: Claude Code, hills, busy, 3 open jobs, shared with terrain'])
  assert.deepEqual([now.water.rows, now.water.lines], [[], ['member: hills (holds terrain)']])
  assert.deepEqual([now.terrain.rows, now.terrain.lines], [['row-hills-id'], ['+ standby: old hills (Claude Code), running, 2 jobs of its own',
    'standby: first hills (Claude Code), closed, 1 job of its own', 'member: atlas (holds maps)']])
  const [fold] = nodesIn(now.terrain.group, n => n.tag === 'button' && /^standby/.test(n.attributes['data-focus']))
  assert.deepEqual([fold.attributes['aria-expanded'], fold.attributes['data-focus']], ['false', 'standby-fold:terrain:11'])
  assert.deepEqual(drawn(b, 'hills').terrain.rows, ['row-hills-id', 'row-old-id']) // a filter's match is never behind the fold
  const busy = { exports: {} }, source = dashFile('app.js')
  const filtered = source.replace(/(let activityFilter\s*= )'all'/, "$1'busy'")
  assert.notEqual(filtered, source)
  new Function('module', filtered)(busy)
  let working
  withDom(fakeDom([]), () => { working = busy.exports.roleGroup(page.roleBoard(b).roles.find(r => r.role.role === 'terrain'), b, new Set(), false, '') })
  assert.ok(nodesIn(working, n => n.attributes && n.attributes.id === 'row-old-id').length, 'nor one by activity')
  const kept = movedRoles()
  kept.roles.find(r => r.role === 'docs').reservedFor = '12'
  assert.deepEqual(drawn(kept).docs.lines, ['takes over next: first hills (Claude Code), closed'])

  const older = movedRoles()
  for (const role of older.roles) {
    for (const key of ['openJobs', 'sharedWith', 'shownAs']) delete role[key]
    for (const m of role.members) for (const key of ['chatName', 'standby', 'ownJobs']) delete m[key]
  }
  const before = drawn(older)
  assert.deepEqual(Object.values(before).map(r => r.title).sort(), ['docs: vacant, 1 member', 'maps: Claude Code, atlas, idle',
    'sounds: reserved for 13', 'terrain: Claude Code, hills, busy', 'water: Claude Code, 10, busy'])
  assert.deepEqual([before.terrain.rows, before.terrain.lines], [['row-hills-id', 'row-old-id'],
    ['joined 12 (Claude Code): running, closed', 'joined 13 (Claude Code): running, idle']])
  assert.deepEqual([before.water.rows, before.water.lines], [[], ['joined 10 (Claude Code): running, busy']])
})

test('chats with no role are listed under No role by tool', () => {
  const b = roleWorld()
  const byRole = page.roleBoard(b)
  const rest = byRole.noRole
  assert.equal(rest.coordinator, null) // drawn in its role
  assert.deepEqual(rest.sessions.map(s => s.id), ['free-id'])
  assert.deepEqual(rest.antigravity.map(r => r.id), ['ag-1'])
  assert.deepEqual(rest.piSessions.map(r => r.id), ['pi-2'])
  assert.deepEqual(rest.codexSessions.map(r => r.id), ['chat-7'])
  // every chat once: in its role's rows or under No role
  const inRoles = [byRole.coordinator, ...byRole.roles].flatMap(r => r.chats.map(c => c.chat.row))
  const loose = [...rest.sessions, ...rest.antigravity, ...rest.piSessions, ...rest.codexSessions].map(r => r.id)
  assert.deepEqual([...inRoles, ...loose].sort(), b.chats.map(c => c.row).sort())
})

test('a gone Pi chat is never under Working, whatever its own row says (FR1)', () => {
  const b = roleWorld() // pi-1's piSessions row still says busy
  b.chats = b.chats.map(c => c.row === 'pi-1' ? { ...c, open: false } : c)
  b.roles[1].members[0].state = 'closed'
  const byRole = page.roleBoard(b)
  const planner = byRole.roles.find(r => r.role.role === 'planner')
  assert.ok(planner.rank > 0)
  assert.equal(planner.chats[0].outside.busy, false)
  assert.deepEqual(byRole.roles.map(r => r.role.role), ['writer', 'reviewer', 'planner', 'tester'])
})

// ---- The usage level: the marker beside the clock and the Level row under Accounts -----------------------------------

const LEVEL = { name: 'full', number: 3, names: ['economy', 'standard', 'full', 'extended'], suggested: 'economy',
  hint: 'Your largest tracked plan is Pro: economy fits it.', scope: 'Applies to every project on this machine.' }
const NO_LEVEL = { ...LEVEL, name: null, number: null, suggested: null, hint: null }

test('the level marker: L and the number, L– with none recorded or read, hidden in older data; full words in label and title', () => {
  assert.ok(inOrder(dashFile('index.html'), ['project', 'roadmap', 'level', 'clock']))
  const dom = fakeDom(['level'])
  const el = dom.byId.level
  withDom(dom, () => {
    const drawn = level => { page.renderLevelMark(level); return [el.hidden, el.textContent, el.attributes['aria-label'], el.title] }
    assert.deepEqual(drawn(LEVEL), [false, 'L3', 'Usage level: full, 3 of 4. Show it under Accounts.', 'Usage level: full, 3 of 4. ' +
      'Applies to every project on this machine. Sessions started before a change keep the old level until restarted.'])
    assert.deepEqual(drawn(NO_LEVEL).slice(0, 3), [false, 'L–', 'Usage level: not recorded. Show it under Accounts.'])
    assert.deepEqual(drawn(null).slice(0, 2), [false, 'L–'])
    assert.equal(drawn(undefined)[0], true)
  })
  withDom(fakeDom([]), () => assert.doesNotThrow(() => page.renderLevelMark(LEVEL))) // an older index.html
})

test('the level marker opens the System fold at Accounts', () => {
  const dom = fakeDom(['level', 'system', 'accounts'])
  let shown = 0
  dom.byId.accounts.scrollIntoView = () => { shown++ }
  withDom(dom, () => {
    page.renderLevelMark(LEVEL)
    dom.byId.level.onclick()
    assert.deepEqual([dom.byId.system.attributes.open, shown], ['', 1])
  })
})

const drawAccounts = (side, dom, level) => side.renderAccounts([], [], Date.now(), 7, null, level)
const buttonsOf = dom => nodesIn(dom.byId.accounts, n => n.tag === 'button')

test('the Level row leads Accounts with no account tracked; its buttons post setLevel alone, keep posts its request', () => {
  const { side, posted } = sideBarPage()
  const dom = fakeDom(['accounts', 'accounts-title', 'gauges', 'work-week', 'day-mode'])
  withDom(dom, () => {
    side.extensionSetsLevel({ type: 'board' }) // an extension from before levels, still in this window
    drawAccounts(side, dom, LEVEL)
    assert.equal(dom.byId.accounts.textContent, 'Levelfull' + LEVEL.scope + 'Reload this window to change it here.' + LEVEL.hint + 'keep full')
    assert.deepEqual(buttonsOf(dom).map(b => b.textContent), ['keep full'])
    side.extensionSetsLevel({ type: 'board', setsLevel: true })
    drawAccounts(side, dom, LEVEL)
    assert.deepEqual([dom.byId.accounts.hidden, dom.byId['accounts-title'].hidden, dom.byId.accounts.children[0].textContent], [false, false, 'Level'])
    const [text] = dom.byId.accounts.children.slice(1).map(n => n.textContent)
    assert.equal(text, 'fulleconomystandardfullextended' + LEVEL.scope + LEVEL.hint + 'keep full')
    assert.deepEqual(buttonsOf(dom).map(b => [b.textContent, b.attributes['aria-pressed']]), [['economy', 'false'],
      ['standard', 'false'], ['full', 'true'], ['extended', 'false'], ['keep full', undefined]])
    for (const button of buttonsOf(dom).slice(0, 4)) button.listeners.click()
    assert.deepEqual(posted, LEVEL.names.map(level => ({ type: 'setLevel', level })))
    buttonsOf(dom)[1].focus()
    drawAccounts(side, dom, LEVEL)
    assert.equal(dom.document.activeElement, buttonsOf(dom)[1], 'a redraw keeps the keyboard on its level')
    posted.length = 0
    buttonsOf(dom)[4].listeners.click()
    assert.deepEqual(posted, [{ type: 'request', levelKeep: true }])
    drawAccounts(side, dom, LEVEL)
    assert.deepEqual([buttonsOf(dom)[4].attributes.disabled, buttonsOf(dom)[4].listeners], ['', undefined], 'kept once while it waits')
    drawAccounts(side, dom, { ...LEVEL, hint: null })
    assert.equal(buttonsOf(dom).length, 4)
    drawAccounts(side, dom, NO_LEVEL)
    assert.ok(buttonsOf(dom).every(b => b.attributes['aria-pressed'] === 'false'))
    drawAccounts(side, dom, null)
    assert.deepEqual([dom.byId.accounts.textContent, buttonsOf(dom).length], ['Levelcould not be read', 0])
    drawAccounts(side, dom, undefined) // an older sessions.py: Accounts as before
    assert.equal(dom.byId.accounts.hidden, true)
  })
})

test('a browser page shows the level and its hint as text, no button', () => {
  const dom = fakeDom(['accounts', 'accounts-title'])
  withDom(dom, () => {
    drawAccounts(page, dom, LEVEL)
    assert.equal(dom.byId.accounts.textContent, 'Levelfull' + LEVEL.scope + LEVEL.hint)
    assert.equal(buttonsOf(dom).length, 0)
  })
})

test('an account row ends with the level in force for it, none with several Claude folders', () => {
  const row = level => page.accountRowText(account({ sevenDay: { percentUsed: 40, resetsAt: null }, at: null, inUse: true, level }), Date.now(), 7)
  assert.equal(row('full'), '40% used; in use; usage level full')
  for (const level of [null, undefined]) assert.equal(row(level), '40% used; in use')
})
