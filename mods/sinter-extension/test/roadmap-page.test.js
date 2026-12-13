'use strict'
// The roadmap page's drawing (mods/coordinator/roadmap/app.js) on a small fake DOM: what a reader and a keyboard get.
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

const SOURCE = fs.readFileSync(path.join(__dirname, '..', '..', 'coordinator', 'roadmap', 'app.js'), 'utf8')

class FakeElement {
  constructor(tag) {
    this.tag = tag
    this.clientWidth = 410
    this.attributes = {}
    this.children = []
    this.listeners = {}
    this.className = ''
    this.title = ''
    this.ownText = ''
    this.style = { setProperty() {} }
  }

  set textContent(value) {
    this.ownText = String(value)
    this.children = []
  }

  get textContent() {
    return this.ownText + this.children.map(child => (typeof child === 'string' ? child : child.textContent)).join('')
  }

  append(...items) { this.children.push(...items) }
  appendChild(item) { this.children.push(item) }
  after(item) { this.next = item }
  focus() { this.focused = true }
  setAttribute(key, value) { this.attributes[key] = String(value) }
  getAttribute(key) { return this.attributes[key] ?? null }
  addEventListener(kind, listener) { this.listeners[kind] = listener }

  all(test) {
    const found = []
    for (const child of this.children) {
      if (typeof child === 'string') continue
      if (test(child)) found.push(child)
      found.push(...child.all(test))
    }
    return found
  }
}

// `wide`: what the page's width query answers; left out, the browser has no such query (an old one, this harness).
// `silent`: its width query answers but cannot tell of a change (an old Safari: no addEventListener on it).
// `light`: what the device's colour-scheme query answers (left out: dark, or no query at all).
const draw = (data, theme, wide, silent = false, light, options = {}) => {
  const ids = {}
  const values = {}
  const media = silent ? { matches: wide } : { matches: wide, addEventListener(kind, listener) { media.changed = listener } }
  const document = {
    getElementById: id => (ids[id] ??= new FakeElement('div')),
    createElement: tag => new FakeElement(tag),
    createElementNS: (_, tag) => new FakeElement(tag),
    title: '',
    documentElement: { dataset: {}, values, style: {
      setProperty(key, value) { values[key] = value }, removeProperty(key) { delete values[key] },
    } },
  }
  const matchMedia = query => query.includes('prefers-color-scheme') ? { matches: light === true }
    : query.includes('max-width') ? { matches: !wide } : media
  const window = { __ROADMAP__: data, __THEME__: theme, ...(wide === undefined && light === undefined ? {} : { matchMedia }) }
  const context = vm.createContext({ window, document, localStorage: options.storage })
  // Match a classic theme.js object in the same realm as the page.
  if (options.colors) window.__SINTER_COLORS__ = vm.runInContext('JSON.parse(input)', Object.assign(context, { input: JSON.stringify(options.colors) }))
  vm.runInContext(SOURCE, context)
  Object.defineProperty(ids, 'root', { value: document.documentElement })
  Object.defineProperty(ids, 'media', { value: media })
  Object.defineProperty(ids, 'document', { value: document })
  return ids
}

const job = (id, over = {}) => ({ id, title: `Task ${id}`, stage: 'intake', closed: null, planDone: null, planTotal: null,
  model: null, effort: null, waitsOn: [], ...over })
const done = (id, day, over = {}) => job(id, { stage: 'build', closed: day, ...over })
const moving = (id, over = {}) => job(id, { stage: 'build', ...over })
const group = (id, over = {}) => ({ id, name: `Project ${id}`, rank: null, due: null, dateState: 'no date', closedHow: null,
  open: 0, done: 0, jobs: [], ...over })
const page = (over = {}) => ({ name: 'Acme', generatedAt: '2026-10-31T10:00:00Z', overview: null, sessionCount: 0,
  agentsTotal: 0, stuckTotal: 0, sessions: [], needsYou: 0, waits: 0, days: {}, groups: [], olderProjects: 0, ...over })

const classed = (root, name) => root.all(item => item.className.split(' ').includes(name))
const tagged = (root, tag) => root.all(item => item.tag === tag)
const texts = items => items.map(item => item.textContent)
const projects = ids => classed(ids.projects, 'project')
const column = (project, name) => classed(project, 'column').find(item => item.className.split(' ').includes(name))
// The tasks a column shows before any fold, and the ones under its fold.
const shown = box => box.children.filter(item => typeof item !== 'string' && item.className === 'items').flatMap(list => list.children)
const fold = box => classed(box, 'more')[0]
const segments = track => track.children.map(item => [item.className, item.style.flexGrow])

const switchTo = (ids, name) => tagged(ids.views, 'button').find(tab => tab.textContent === name).listeners.click()

test('the map groups crowded arcs, carries the selected task to the timeline and keeps the original list', () => {
  const tasks = [moving(11), ...[12, 13, 14, 15, 16].map(id => job(id)), done(17, '2026-11-02')]
  const ids = draw(page({ groups: [group(1, { jobs: tasks, open: 6, done: 1 })] }), undefined, true)
  assert.deepEqual(texts(tagged(ids.views, 'button')), ['Map', 'Links', 'Timeline', 'List'])
  const nodes = classed(ids.explore, 'node')
  assert.equal(nodes.length, 3)
  assert.equal(nodes[1].getAttribute('aria-pressed'), 'true')
  assert.equal(nodes[2].textContent, '5')
  nodes[2].listeners.click()
  const detail = classed(ids.explore, 'detail')[0]
  const tasksInArc = classed(detail, 'task-link')
  assert.equal(tasksInArc.length, 5)
  tasksInArc[3].listeners.click()
  assert.equal(tagged(detail, 'h3')[0].textContent, 'Task 15')
  switchTo(ids, 'Timeline')
  const chosen = classed(classed(ids.explore, 'canvas')[0], 'task-link').filter(row => row.getAttribute('aria-pressed') === 'true')
  assert.equal(chosen.length, 1)
  assert.match(chosen[0].textContent, /Task 15/)
  switchTo(ids, 'List')
  assert.equal(ids.explore.hidden, true)
  assert.equal(ids.projects.hidden, false)
  assert.equal(projects(ids).length, 1)
})

test('a narrow timeline separates open work from newest-first dates, with no invented links', () => {
  const tasks = [job(1), moving(2), done(3, '2026-10-01'), done(4, '2026-12-04')]
  const ids = draw(page({ groups: [group(1, { jobs: tasks })] }), undefined, false)
  const periods = classed(ids.explore, 'period')
  assert.deepEqual(periods.map(row => row.children[0].textContent), ['In progress 1', 'Queued 1', '2026-12-04 1', '2026-10-01 1'])
  assert.equal(periods[3].open, false)
  const picker = classed(ids.explore, 'picker')[0]
  picker.value = '3'
  picker.listeners.change()
  assert.equal(periods[3].open, true)
  switchTo(ids, 'Links')
  assert.equal(classed(ids.explore, 'edge').length, 0)
  assert.match(ids.explore.textContent, /No open dependencies/)
})

test('links run from prerequisite to dependent, including cycles and missing targets as plain text', () => {
  const ids = draw(page({ groups: [group(1, { jobs: [moving(1, { waitsOn: [2, 99] }),
    job(2, { title: '<script>job</script>', waitsOn: [1] })] })] }), undefined, true)
  switchTo(ids, 'Links')
  const edges = classed(ids.explore, 'edge')
  assert.equal(edges.length, 3)
  assert.deepEqual(texts(classed(edges[0], 'task-title')), ['<script>job</script>', 'Task 1'])
  assert.match(edges[1].textContent, /j99 · outside this snapshot/)
  assert.equal(tagged(ids.explore, 'script').length, 0)
  const detail = classed(ids.explore, 'detail')[0]
  assert.deepEqual(texts(tagged(detail, 'h4')), ['Depends on', 'Leads to'])
  classed(edges[0], 'task-link')[0].listeners.click()
  assert.equal(tagged(detail, 'h3')[0].textContent, '<script>job</script>')
})

test('selecting a job on another map page brings its sector and only that page’s count into view', () => {
  const groups = Array.from({ length: 6 }, (_, i) => group(i, { open: 1, jobs: [job(i)] }))
  const ids = draw(page({ groups }), undefined, true)
  const picker = classed(ids.explore, 'picker')[0]
  assert.equal(classed(ids.explore, 'sector').length, 5)
  picker.value = '5'
  picker.listeners.change()
  assert.equal(classed(ids.explore, 'sector').length, 1)
  assert.match(classed(ids.explore, 'sector')[0].textContent, /Project 5/)
  assert.equal(classed(ids.explore, 'centre')[0].textContent, '1open here')
  assert.equal(classed(ids.explore, 'node')[0].getAttribute('aria-pressed'), 'true')
})

test('missing waitsOn on queued and active work leaves the map, facts and Links usable', () => {
  const jobs = [moving(1, { waitsOn: null }), job(2, { waitsOn: undefined })]
  const ids = draw(page({ groups: [group(1, { jobs })] }), undefined, true)
  assert.equal(classed(ids.explore, 'node').length, 2)
  classed(ids.explore, 'node')[1].listeners.click()
  assert.match(classed(ids.explore, 'detail')[0].textContent, /Task 2/)
  switchTo(ids, 'Links')
  assert.equal(classed(ids.explore, 'edge').length, 0)
  assert.match(ids.explore.textContent, /No open dependencies/)
})

test('compact plots batch by ring and return focus to a dependency on the replacement page', () => {
  const groups = Array.from({ length: 6 }, (_, i) => group(i, { open: 2, jobs: [
    moving(2 * i + 1, { waitsOn: i ? [] : [12] }), moving(2 * i + 2)] }))
  const ids = draw(page({ groups }), undefined, false)
  ids.document.createElement = tag => {
    const el = new FakeElement(tag)
    el.clientWidth = 280
    if (tag === 'dialog') {
      el.showModal = () => {}
      el.remove = () => {}
    }
    return el
  }
  switchTo(ids, 'Map')
  const dots = classed(ids.explore, 'node')
  assert.deepEqual(texts(dots), ['2', '2', '2', '2', '2'])
  dots[0].listeners.click()
  const dialog = tagged(ids.explore, 'dialog')[0]
  const links = classed(dialog, 'task-link')
  assert.deepEqual(texts(classed(dialog, 'task-title')), ['Task 12', 'Task 1', 'Task 2'])
  links[0].listeners.click()
  dialog.listeners.close()
  const replacement = classed(ids.explore, 'node')
  assert.equal(replacement.length, 1)
  assert.equal(replacement[0].getAttribute('aria-pressed'), 'true')
  assert.equal(replacement[0].focused, true)
})

test('dense progress tracks keep exact segment weights without a minimum width per task', () => {
  const jobs = [done(1, '2026-12-05'), ...Array.from({ length: 98 }, (_, i) => moving(i + 2)), job(100)]
  const ids = draw(page({ groups: [group(1, { jobs })] }))
  for (const track of [ids.whole.children[0], classed(ids.projects, 'track')[0]]) {
    assert.deepEqual(segments(track), [['done', '1'], ['now', '98'], ['next', '1']])
    assert.equal(track.children[1].children.length, 0)
    assert.equal(track.getAttribute('aria-label'), '1 done, 98 now, 1 next')
  }
})

test('the header says the name, the first plain line of the overview and when the data was read', () => {
  const ids = draw(page({ overview: '# Acme\n\nShips anvils.\nMore.', generatedAt: 'soon' }))
  assert.equal(ids.title.textContent, 'Acme')
  assert.equal(ids.summary.textContent, 'Ships anvils.')
  assert.equal(ids.generated.textContent, 'As of soon')
  assert.equal(ids.document.title, 'Acme roadmap')
})

test('#whole counts done, now and next across every group and draws them as one track', () => {
  const ids = draw(page({ groups: [
    group(1, { jobs: [done(1, '2026-10-01'), done(2, '2026-10-02'), moving(3), job(4)] }),
    group(2, { closedHow: 'done', jobs: [done(5, '2026-09-01')] }),
    group(null, { name: null, jobs: [job(6, { stage: 'spec' }), job(7), job(8)] })] }))
  const [track, sentence, totals] = ids.whole.children
  assert.deepEqual(totals.children.map(item => item.children.map(n => n.textContent)),
    [['3', 'Complete'], ['2', 'In progress'], ['3', 'Queued']])
  assert.equal(sentence.textContent, '3 done, 2 now, 3 next')
  assert.equal(track.getAttribute('aria-label'), '3 done, 2 now, 3 next')
  assert.deepEqual(segments(track), [['done', '3'], ['now', '2'], ['next', '3']])
})

test('#whole says how many older projects are left out', () => {
  const one = draw(page({ olderProjects: 1, groups: [group(1, { jobs: [job(1)] })] }))
  assert.equal(classed(one.whole, 'older')[0].textContent, '1 older project not shown')
  assert.equal(one.whole.children[1].textContent, '0 done, 0 now, 1 next, 1 older project not shown')
  const two = draw(page({ olderProjects: 2, groups: [group(1, { jobs: [job(1)] })] }))
  assert.equal(two.whole.children[1].textContent, '0 done, 0 now, 1 next, 2 older projects not shown')
})

test('a project track: a segment per kind that has tasks, grown by its count, a block per task in progress', () => {
  const ids = draw(page({ groups: [
    group(1, { jobs: [done(1, '2026-10-01'), moving(2), moving(3), job(4), job(5), job(6)] }),
    group(2, { jobs: [job(7)] }),
    group(3)] }))
  const [mixed, queued, empty] = projects(ids).map(project => classed(project, 'track')[0])
  assert.equal(mixed.getAttribute('role'), 'img')
  assert.equal(mixed.getAttribute('aria-label'), '1 done, 2 now, 3 next')
  assert.deepEqual(segments(mixed), [['done', '1'], ['now', '2'], ['next', '3']])
  assert.equal(mixed.children[1].children.length, 2)
  assert.deepEqual(segments(queued), [['next', '1']])
  assert.equal(empty.className, 'track empty')
  assert.deepEqual(empty.children, [])
  assert.equal(empty.getAttribute('aria-label'), '0 done, 0 now, 0 next')
})

test('a project head says its name and how much is done, from the data\'s own counts', () => {
  const ids = draw(page({ groups: [group(1, { open: 1, done: 11 }), group(null, { name: null, open: 2, done: 0 })] }))
  const heads = projects(ids).map(project => classed(project, 'project-head')[0])
  assert.deepEqual(heads.map(head => tagged(head, 'h2')[0].textContent), ['Project 1', 'No project'])
  assert.deepEqual(heads.map(head => classed(head, 'count')[0].textContent), ['11 of 12 done', '0 of 2 done'])
})

test('a late or at-risk date is said beside the due date, marked date-state; no other state is shown', () => {
  const ids = draw(page({ groups: [group(1, { dateState: 'late', due: '2026-10-02' }), group(2, { dateState: 'at risk' }),
    group(3, { dateState: 'on track', due: '2027-03-01' }), group(4, { dateState: 'no date' }), group(5, { dateState: 'no tasks yet' })] }))
  const heads = projects(ids).map(project => classed(project, 'project-head')[0])
  assert.deepEqual(heads.map(head => texts(classed(head, 'date-state'))), [['late'], ['at risk'], [], [], []])
  assert.deepEqual(heads.map(head => texts(classed(head, 'due'))), [['due 2026-10-02'], [], ['due 2027-03-01'], [], []])
  assert.equal(heads[3].textContent, 'Project 40 of 0 done')
})

test('Now holds the open tasks past intake, each in its own project, whatever their number', () => {
  const many = [1, 2, 3, 4, 5, 6, 7].map(id => moving(id))
  const ids = draw(page({ groups: [
    group(1, { jobs: [done(20, '2026-10-01'), ...many, job(21)] }),
    group(null, { name: null, jobs: [job(30, { stage: 'spec' }), job(31)] })] }))
  const [first, loose] = projects(ids).map(project => column(project, 'now'))
  assert.deepEqual(shown(first).map(item => classed(item, 'handle')[0].textContent), ['j1', 'j2', 'j3', 'j4', 'j5', 'j6', 'j7'])
  assert.equal(fold(first), undefined)
  assert.deepEqual(shown(loose).map(item => classed(item, 'handle')[0].textContent), ['j30'])
  assert.equal(tagged(first, 'h3')[0].textContent, 'Now')
})

test('a task in progress says its stage, plan, hardest agent and what it waits on', () => {
  const ids = draw(page({ groups: [group(1, { jobs: [
    moving(1, { planDone: 7, planTotal: 10, model: 'opus', effort: 'xhigh', waitsOn: [71, 5] }),
    moving(2, { stage: 'spec', model: 'fable' }),
    moving(3, { planDone: null, planTotal: 4 }),
    moving(4, { stage: 'review' })] })] }))
  const facts = shown(column(projects(ids)[0], 'now')).map(item => classed(item, 'facts')[0].textContent)
  assert.deepEqual(facts, ['build, plan 7 of 10, hardest agent opus xhigh, waits on j71, j5', 'spec, hardest agent fable',
    'build, plan 0 of 4', 'review'])
})

test('Next is a numbered list in data order: five shown, the rest under "N more", numbered on from six', () => {
  const ids = draw(page({ groups: [group(1, { jobs: [9, 3, 7, 1, 8, 2, 6].map(id => job(id)) }), group(2, { jobs: [job(40)] })] }))
  const [long, short] = projects(ids).map(project => column(project, 'next'))
  const [first] = long.children.filter(item => item.className === 'items')
  assert.equal(first.tag, 'ol')
  assert.deepEqual(shown(long).map(item => item.textContent), ['j9Task 9', 'j3Task 3', 'j7Task 7', 'j1Task 1', 'j8Task 8'])
  const more = fold(long)
  assert.equal(more.tag, 'details')
  assert.equal(tagged(more, 'summary')[0].textContent, '2 more')
  const [rest] = tagged(more, 'ol')
  assert.equal(rest.getAttribute('start'), '6')
  assert.deepEqual(texts(rest.children), ['j2Task 2', 'j6Task 6'])
  assert.equal(fold(short), undefined)
  assert.equal(shown(short).length, 1)
})

test('Done is newest first: three shown with their dates, the rest under "N earlier"', () => {
  const ids = draw(page({ groups: [group(1, { jobs: [done(1, '2026-10-01'), done(2, '2026-10-02'), done(3, '2026-10-02'),
    done(4, '2026-10-05'), done(5, '2026-10-07'), job(6)] }), group(2, { jobs: [done(8, '2026-10-01')] })] }))
  const [long, short] = projects(ids).map(project => column(project, 'done'))
  assert.equal(long.tag, 'details')
  assert.equal(tagged(long, 'summary')[0].textContent, 'Done 5')
  assert.deepEqual(shown(long).map(item => item.textContent), ['2026-10-07Task 5', '2026-10-05Task 4', '2026-10-02Task 3'])
  assert.deepEqual(shown(long).map(item => classed(item, 'when')[0].textContent), ['2026-10-07', '2026-10-05', '2026-10-02'])
  const earlier = fold(long)
  assert.equal(tagged(earlier, 'summary')[0].textContent, '2 earlier')
  assert.deepEqual(texts(tagged(earlier, 'ul')[0].children), ['2026-10-02Task 2', '2026-10-01Task 1'])
  assert.equal(fold(short), undefined)
  assert.equal(tagged(short, 'summary')[0].textContent, 'Done 1')
})

test('the columns come Now, Next, Done; Done is folded on a narrow page, open on a wide one, and follows the width', () => {
  const data = page({ groups: [group(1, { jobs: [done(1, '2026-10-01'), moving(2), job(3)] })] })
  const order = ids => classed(projects(ids)[0], 'column').map(item => item.className)
  const narrow = draw(data, undefined, false)
  assert.deepEqual(order(narrow), ['column now', 'column next', 'column done'])
  assert.equal(column(projects(narrow)[0], 'done').open, false)
  const wide = draw(data, undefined, true)
  assert.equal(column(projects(wide)[0], 'done').open, true)
  wide.media.matches = false
  wide.media.changed()
  assert.equal(column(projects(wide)[0], 'done').open, false)
  assert.equal(column(projects(draw(data))[0], 'done').open, false)
  // A width query that cannot tell of a change: the page still draws, Done as the width stands.
  assert.equal(column(projects(draw(data, undefined, true, true))[0], 'done').open, true)
  assert.equal(column(projects(draw(data, undefined, false, true))[0], 'done').open, false)
})

test('a title is whole in the text; the tooltip repeats it only under a pointer, and only while the page clamps it', () => {
  const long = 'A title long enough that the old timeline cut it to two lines of twenty characters each'
  const ids = draw(page({ groups: [group(1, { jobs: [done(1, '2026-10-01', { title: long }), moving(2, { title: long }), job(3, { title: long })] })] }))
  const titles = classed(projects(ids)[0], 'title')
  assert.equal(titles.length, 3)
  // No title attribute as drawn: a screen reader would say the text twice.
  assert.deepEqual(titles.map(item => [item.textContent, item.title]), [[long, ''], [long, ''], [long, '']])
  const [title] = titles
  Object.assign(title, { scrollHeight: 60, clientHeight: 40 }) // clamped: taller than its two lines
  title.listeners.mouseenter()
  assert.equal(title.title, long)
  Object.assign(title, { scrollHeight: 40, clientHeight: 40 }) // the page grew wider: all of it shows
  title.listeners.mouseenter()
  assert.equal(title.title, '')
})

test('an empty column says so', () => {
  const ids = draw(page({ groups: [group(1)] }))
  const [project] = projects(ids)
  assert.deepEqual(['now', 'next', 'done'].map(name => texts(classed(column(project, name), 'empty'))),
    [['Nothing in progress.'], ['Nothing queued.'], ['Nothing finished yet.']])
})

test('a closed project is under Finished with how it ended and its done tasks, never among the open ones', () => {
  const ids = draw(page({ groups: [
    group(1, { closedHow: 'done', done: 2, jobs: [done(1, '2026-10-01'), done(2, '2026-10-03')] }),
    group(2, { jobs: [job(3)] }),
    group(3, { closedHow: 'dropped', done: 0 })] }))
  assert.deepEqual(projects(ids).map(project => tagged(project, 'h2')[0].textContent), ['Project 2'])
  assert.equal(tagged(ids.finished, 'h2')[0].textContent, 'Finished projects')
  const closed = classed(ids.finished, 'closed-project')
  assert.deepEqual(closed.map(item => item.tag), ['details', 'details'])
  assert.deepEqual(closed.map(item => texts(tagged(item, 'summary')[0].children)), [['Project 1', 'finished', '2 done'], ['Project 3', 'dropped', '0 done']])
  assert.deepEqual(texts(tagged(closed[0], 'li')), ['2026-10-03Task 2', '2026-10-01Task 1'])
  assert.deepEqual(texts(classed(closed[1], 'empty')), ['Nothing finished yet.'])
})

test('a closed project that still holds open tasks says so and shows them: no counted task is left off the page', () => {
  const ids = draw(page({ groups: [group(1, { closedHow: 'dropped', done: 1, jobs: [done(1, '2026-10-01'), moving(2), job(3)] })] }))
  const [closed] = classed(ids.finished, 'closed-project')
  assert.deepEqual(texts(tagged(closed, 'summary')[0].children), ['Project 1', 'dropped', '1 done', '2 still open'])
  assert.deepEqual(texts(classed(closed, 'handle')), ['j2', 'j3'])
  assert.equal(ids.whole.children[1].textContent, '1 done, 1 now, 1 next')
})

test('no closed project: the Finished section stays empty', () => {
  const ids = draw(page({ groups: [group(1)] }))
  assert.deepEqual(ids.finished.children, [])
})

test('a page without groups says there are no tasks yet, and draws no track', () => {
  const ids = draw(page())
  assert.equal(ids.projects.textContent, 'No tasks yet.')
  assert.deepEqual(ids.whole.children, [])
})

test('no data beside the page: the summary says how to make it', () => {
  const ids = draw(undefined)
  assert.equal(ids.summary.textContent, 'No data beside this page: run sessions.py roadmap.')
  // Finished per day has nothing to say: the section stays hidden as index.html has it, no empty heading under a rule.
  assert.notEqual(ids['per-day']?.hidden, false)
  const html = fs.readFileSync(path.join(__dirname, '..', '..', 'coordinator', 'roadmap', 'index.html'), 'utf8')
  assert.ok(html.includes('<section class="per-day" id="per-day" hidden>'))
  assert.equal(draw(page())['per-day'].hidden, false, 'with data, even none finished, the section shows')
})

test('finished per day: a bar for each of the 56 days up to the newest, as high as its share of the busiest', () => {
  const ids = draw(page({ days: { '2026-10-31': 4, '2026-10-30': 1, '2026-10-01': 2, '2026-08-01': 9, junk: 3 } }))
  const bars = ids.days.children
  assert.equal(bars.length, 56)
  assert.equal(bars[0].title, '2026-09-06: 0 finished')
  assert.equal(bars[55].title, '2026-10-31: 4 finished')
  assert.equal(bars[54].title, '2026-10-30: 1 finished')
  assert.deepEqual([bars[55], bars[54], bars[25], bars[53]].map(bar => [bar.className, bar.style.height]),
    [['day some', '100%'], ['day some', '25%'], ['day some', '50%'], ['day', undefined]])
  assert.equal(ids.scale.textContent, '2026-09-06 to 2026-10-31. Busiest day: 4 tasks.')
  assert.equal(ids.dayslabel.textContent, 'Finished per day, last 8 weeks')
  assert.equal(ids.days.getAttribute('aria-label'), 'Tasks finished per day, last 8 weeks')
})

test('a day that is no date draws nothing and breaks nothing', () => {
  const ids = draw(page({ days: { '2026-13-45': 3, '2026-10-31': 1 } }))
  assert.equal(ids.days.children.length, 56)
  assert.equal(ids.scale.textContent, '2026-09-06 to 2026-10-31. Busiest day: 1 task.')
})

test('nothing finished: no bars, and the scale says so', () => {
  const ids = draw(page())
  assert.deepEqual(ids.days.children, [])
  assert.equal(ids.scale.textContent, 'Nothing finished yet.')
})

test('the theme switch starts on Sinter; a choice sets the page theme and marks its button, and redraws nothing', () => {
  const ids = draw(page({ groups: [group(1, { jobs: [job(1)] })] }))
  assert.equal(ids.root.dataset.theme, 'sinter')
  const themes = Object.entries(require('../../build/palette.json').themes)
  const buttons = ids.generated.next.children
  assert.deepEqual(buttons.map(button => button.textContent), themes.map(([, spec]) => spec.label))
  const before = projects(ids)[0]
  for (const [i, [key]] of themes.entries()) {
    buttons[i].listeners.click()
    assert.equal(ids.root.dataset.theme, key)
    assert.deepEqual(buttons.map(button => button.getAttribute('aria-pressed')), themes.map((_, j) => String(i === j)))
    assert.equal(projects(ids)[0], before)
  }
})

test('Custom preserves the base layout, scopes choices and clears all overrides on built-in selection', () => {
  const palette = require('../../build/palette.json')
  const colors = Object.fromEntries(Object.keys(palette.page).map((key, i) => [key, i % 2 ? '#11aAbb' : '#12345680']))
  let saved = 'light orbit'
  const storage = { getItem: key => key === 'sinter-theme' ? saved : null,
    setItem(key, value) { if (key === 'sinter-theme') saved = value } }
  const show = map => draw(page(), 'orbit', undefined, false, undefined, { colors: map, storage })
  const ids = show(colors)
  const buttons = ids.generated.next.children
  const custom = buttons.at(-1)
  assert.equal(custom.textContent, 'Custom')
  assert.equal(custom.getAttribute('aria-pressed'), 'true')
  assert.equal(ids.root.dataset.theme, 'orbit')
  assert.deepEqual(ids.root.values, colors)
  for (const [i, key] of Object.keys(palette.themes).entries()) {
    buttons[i].listeners.click()
    assert.equal(ids.root.dataset.theme, key)
    assert.deepEqual(ids.root.values, {})
    assert.equal(custom.getAttribute('aria-pressed'), 'false')
    assert.equal(show(colors).root.dataset.theme, key)
    assert.deepEqual(show(colors).root.values, {})
    custom.listeners.click()
    assert.deepEqual(ids.root.values, colors)
  }
  for (const bad of [null, {}, { ...colors, '--plot': 'url(x)' }, { ...colors, extra: '#123456' }]) {
    const reset = show(bad)
    assert.deepEqual(reset.root.values, {})
    assert.equal(reset.root.dataset.theme, 'orbit')
    assert.equal(reset.generated.next.children.length, Object.keys(palette.themes).length)
  }
})

test('no VS Code choice and no pick: the page follows the device, light on a light one, else Sinter', () => {
  assert.equal(draw(page(), undefined, undefined, false, true).root.dataset.theme, 'light')
  assert.equal(draw(page(), undefined, true, false, false).root.dataset.theme, 'sinter')
  assert.equal(draw(page(), 'dark', undefined, false, true).root.dataset.theme, 'dark') // VS Code's choice wins
})

test('the page opens in VS Code\'s theme, from theme.js', () => {
  const ids = draw(page(), 'light')
  assert.equal(ids.root.dataset.theme, 'light')
  assert.equal(ids.generated.next.children[1].getAttribute('aria-pressed'), 'true')
})

test('the page writes no colour and no tab stop of its own: tokens colour it, summaries and the switch take the keyboard', () => {
  const ids = draw(page({ groups: [group(1, { jobs: [done(1, '2026-10-01'), moving(2), job(3)] })], days: { '2026-10-01': 1 } }))
  const made = [ids.whole, ids.projects, ids.finished, ids.days].flatMap(box => box.all(() => true))
  assert.ok(made.length > 20)
  assert.deepEqual(made.filter(item => item.getAttribute('tabindex') !== null || 'background' in item.style || 'color' in item.style), [])
})
