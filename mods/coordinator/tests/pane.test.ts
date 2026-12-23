import { expect, test } from 'claude-code/testing'

import type { BoardJob, Here } from '../hooks/board.ts'
import { CLOSED_GROUP, clock, deskLines, paneLines, planBar, since } from '../hooks/pane.ts'

const AT = '2026-10-16T08:00:00Z'

const job = (id: number, over: Partial<BoardJob> = {}): BoardJob => ({
  id, handle: `j${id}`, title: `Job ${id}`, text: '', owner: { id: 'guns-id', name: 'guns' }, stage: 'intake',
  stageAt: '2026-10-16T07:30:00Z', createdAt: '2026-10-16T07:00:00Z', plan: null, origin: 'next', from: null,
  current: false, setAside: null, closedAt: null, closedHow: null, closedToday: false, waiting: null,
  history: [{ stage: 'intake', at: '2026-10-16T07:00:00Z', by: 'command', note: 'new' }], ...over,
})

const here = (over: Partial<Here> = {}): Here => ({
  at: AT, line: 'j2 build 3/7 · next j3', name: 'guns', isCoordinator: false,
  session: {
    name: 'guns', id: 'guns-id', shortId: 'guns', state: 'idle', waitingFor: null, unverified: false, isBusy: false,
    idleMinutes: 4, releasedAt: null, cleared: { left: 2, count: 3, tasks: 'attachments 5-7', grantedAt: AT },
    status: { doing: 'Attachments task 5', next: ['Fit the gun', 'Free text task'], nextJobs: [3, 0], currentJob: 2,
      stuck: 'Which optic?', at: AT, ageMinutes: 1, stuckKind: 'user', stuckOn: 'user' },
    open: [], waitsOn: null, countsAsWorking: true,
  },
  coordinator: null,
  jobs: [
    job(2, { title: 'Attachments', stage: 'build', current: true, plan: { file: 'docs/plan.md', task: 5, done: 3, total: 7 },
      history: [{ stage: 'intake', at: '2026-10-16T06:00:00Z', by: 'command', note: 'new' },
        { stage: 'build', at: '2026-10-16T07:30:00Z', by: 'mod', note: 'executing-plans' }] }),
    job(3, { title: 'Fit the gun' }),
    job(4, { title: 'Hull fit', origin: 'handover', from: 'ships' }),
    job(5, { title: 'Sights', origin: 'queued' }),
    job(6, { title: 'Old idea', setAside: '2026-10-15T20:00:00Z', stage: 'spec' }),
    job(7, { title: 'Guard', closedAt: '2026-10-16T07:50:00Z', closedHow: 'done', closedToday: true, stage: 'done' }),
  ],
  day: null,
  ...over,
})

const texts = (lines: { text: string }[]) => lines.map(line => line.text)

test('a session whose process could not be checked reads unknown, never its record\'s busy', () => {
  const unchecked = here({ session: { ...here().session!, isBusy: true, state: 'busy', idleMinutes: null, unverified: true } })
  expect(texts(paneLines(unchecked, new Set()))[0]).toBe('guns · unknown')
})

test('before the first answer the pane says it fills in', () => {
  expect(texts(paneLines(null, new Set()))).toEqual(["No session data yet: this fills in after the session's next turn."])
})

test('a session: its state, clearance, doing, the question for the user, then each job once in its section', () => {
  const lines = paneLines(here(), new Set())
  expect(texts(lines)).toEqual([
    'guns · idle 4 min',
    'Cleared 2 of 3: attachments 5-7',
    'Doing: Attachments task 5',
    'Waiting on you: Which optic?',
    '', 'Agents', 'None this conversation',
    '', 'Current task',
    '+ j2 build 3/7 · 30 min · Attachments',
    '  Plan ▓▓▓▓░░░░░░ 3/7 tasks · build',
    `  intake ${clock('2026-10-16T06:00:00Z')} > build ${clock('2026-10-16T07:30:00Z')}`,
    '', 'Next',
    '+ j3 intake · 30 min · Fit the gun',
    '  Free text task',
    '', 'Requests',
    '+ j4 intake · 30 min · from ships · Hull fit',
    '', 'Queued by the coordinator',
    '+ j5 intake · 30 min · Sights',
    '', 'Other open tasks',
    '+ j6 spec · 30 min · Old idea',
    '', '+ Closed today (1)',
    '', `Updated ${clock(AT)}`,
  ])
  expect(lines.find(line => line.text.startsWith('Waiting on you'))?.tone).toBe('warning')
  expect(lines.filter(line => line.tone === 'heading').length).toBe(8)
  expect(lines.filter(line => line.job !== undefined).map(line => line.job)).toEqual([2, 3, 4, 5, 6, CLOSED_GROUP])
})

// j55: a parked session says so under its heading, in the warning colour: who parked it, since, until, why.
test('pane marks a parked session', () => {
  const park = { by: 'coordinator' as const, since: '2026-10-16T07:30:00Z', until: '2026-10-16T12:00:00Z', reason: 'out of scope today' }
  const lines = paneLines(here({ session: { ...here().session!, park } }), new Set())
  const later = { ...park, until: '2026-12-02T11:30:00' }
  expect(texts(paneLines(here({ session: { ...here().session!, park: later } }), new Set()))[1]).toContain('until 2026-12-02 11:30')
  const text = `Parked: out of scope today (by coordinator since ${clock(park.since)}, until ${clock(park.until)})`
  expect(texts(lines).slice(0, 2)).toEqual(['guns · idle 4 min', text])
  expect(lines[1].tone).toBe('warning')
  const self = paneLines(here({ session: { ...here().session!, park: { ...park, by: 'self', until: null } } }), new Set())
  expect(texts(self)[1]).toBe(`Parked: out of scope today (by self since ${clock(park.since)})`)
  const { until: _until, ...noUntil } = park // a board that left `until` out: no time, never a bad one
  const missing = paneLines(here({ session: { ...here().session!, park: noUntil as typeof park } }), new Set())
  expect(texts(missing)[1]).toBe(`Parked: out of scope today (by coordinator since ${clock(park.since)})`)
  expect(texts(paneLines(here({ session: { ...here().session!, park: null } }), new Set()))[1]).toBe('Cleared 2 of 3: attachments 5-7')
})

// j445: the closed group starts as one row with a count, as the board's Earlier; opened, each closed task collapsed;
// a task opened in it shows its detail.
test('the closed group opens to its tasks, each collapsed, and a task in it opens to its detail', () => {
  const closed = (id: number, title: string) => job(id, { title, closedAt: '2026-10-16T07:50:00Z', closedHow: 'done' })
  const data = here({ jobs: [closed(7, 'Guard'), closed(8, 'Sights')] })
  const group = paneLines(data, new Set([CLOSED_GROUP]))
  const at = texts(group).indexOf('- Closed today (2)')
  expect(texts(group).slice(at, at + 3)).toEqual(['- Closed today (2)', `+ j7 done · ${clock('2026-10-16T07:50:00Z')} · Guard`,
    `+ j8 done · ${clock('2026-10-16T07:50:00Z')} · Sights`])
  expect(group[at]).toEqual({ text: '- Closed today (2)', tone: 'heading', job: CLOSED_GROUP, head: '- Closed today (2)' })
  const task = texts(paneLines(data, new Set([CLOSED_GROUP, 8])))
  expect(task).toContain(`- j8 done · ${clock('2026-10-16T07:50:00Z')} · Sights`)
  expect(task).toContain('  Sights')
  expect(texts(paneLines(data, new Set([8])))).not.toContain('  Sights') // the group closed hides its tasks, opened or not
})

test('the history line collapses rows repeating a stage, the first kept; a stage returned to shows again', () => {
  const step = (stage: string, hour: string) => ({ stage, at: `2026-10-16T${hour}:00:00Z`, by: 'command', note: '' })
  const lines = paneLines(here({ jobs: [job(2, { current: true, stage: 'build', history: [
    step('intake', '01'), step('build', '02'), step('build', '03'), step('build', '04'), step('review', '05'), step('build', '06'),
  ] })] }), new Set())
  const at = (hour: string) => clock(`2026-10-16T${hour}:00:00Z`)
  expect(texts(lines)).toContain(`  intake ${at('01')} > build ${at('02')} > review ${at('05')} > build ${at('06')}`)
})

test('an opened job row shows its whole title, origin, plan, each stage with who moved it, and its text, cut long', () => {
  const text = Array.from({ length: 17 }, (_, index) => `line ${index + 1}`).join('\n')
  const data = here({ jobs: [job(4, { title: 'Hull fit', origin: 'handover', from: 'ships', text,
    plan: { file: 'docs/hull.md', task: null, done: 0, total: null } })] })
  const lines = texts(paneLines(data, new Set([4])))
  const start = lines.indexOf('- j4 intake · 30 min · from ships · Hull fit')
  expect(lines.slice(start + 1, start + 6)).toEqual([
    '  Hull fit', '  from ships (handover)', '  plan docs/hull.md', `  ${clock('2026-10-16T07:00:00Z')} intake (command: new)`,
    '  line 1',
  ])
  expect(lines).toContain('  line 15')
  expect(lines).not.toContain('  line 16')
  expect(lines).toContain('  ... 2 more lines: sessions.py job j4')
})

test('the coordinator: its day in place of a row, its own stuck line, a pause in the warning colour', () => {
  const day = { open: true, mode: 'auto' as const, since: AT, closed: null, atOnce: 3, total: 12, working: 3, started: 11, running: 3 }
  const coordinator = { name: 'coordinator', id: 'co', running: true, state: 'idle', stuck: 'Which map first?',
    stuckKind: 'user' as const, open: [], waitsOn: null }
  const lines = paneLines(here({ isCoordinator: true, name: 'coordinator', session: null, coordinator, jobs: [], day }), new Set())
  expect(texts(lines).slice(0, 3)).toEqual(['coordinator · idle', 'Day (auto): 8 done, 3 running of 12',
    'Waiting on you: Which map first?'])
  const paused = paneLines(here({ day: { ...day, pausedUntil: '2026-10-16T09:00:00Z', pauseReason: 'usage' } }), new Set())
  expect(paused[1]).toEqual({ text: `Day (auto): 8 done, 3 running of 12 · paused until ${clock('2026-10-16T09:00:00Z')} (usage)`,
    tone: 'warning', wrap: true })
  const unlimited = paneLines(here({ day: { ...day, mode: 'normal' as const, total: null } }), new Set())
  expect(unlimited[1].text).toBe('Day (normal): 8 done, 3 running, unlimited') // j364
})

test('the heading ends with the usage level; L– with none recorded or read, nothing in older data', () => {
  const level = { name: 'full', number: 3, names: ['economy', 'standard', 'full', 'extended'], suggested: null, hint: null, scope: 'x' }
  const heading = (over: Partial<Here>) => paneLines(here(over), new Set())[0].text
  expect([heading({ level }), heading({ level: { ...level, name: null, number: null } }), heading({ level: null }), heading({})])
    .toEqual(['guns · idle 4 min · L3', 'guns · idle 4 min · L–', 'guns · idle 4 min · L–', 'guns · idle 4 min'])
})

test('a job waiting on someone says so in the warning colour', () => {
  const lines = paneLines(here({ jobs: [job(2, { current: true, waiting: 'you' })] }), new Set())
  expect(lines.find(line => line.job === 2)).toEqual({ text: '+ j2 intake · 30 min · waiting on you · Job 2', tone: 'warning', job: 2,
    head: '+ j2 intake · 30 min' })
})

test('ages read minutes, then hours, then days; a bad stamp reads nothing', () => {
  expect([since(AT, AT), since('2026-10-16T05:00:00Z', AT), since('2026-10-13T08:00:00Z', AT), since('x', AT)])
    .toEqual(['0 min', '3 h', '3 d', ''])
  expect(clock('nonsense')).toBe('')
})


test('a coordinator session named otherwise says it is the coordinator', () => {
  const coordinator = { name: 'boss', id: 'co', running: true, state: 'busy', stuck: '', open: [], waitsOn: null }
  const lines = paneLines(here({ isCoordinator: true, name: 'boss', session: null, coordinator, jobs: [] }), new Set())
  expect(lines[0].text).toBe('boss (coordinator) · busy')
})

test('a read that failed: a warning first, the last data kept below it', () => {
  const lines = paneLines(here(), new Set(), 'here --json exit 2')
  expect(lines[0]).toEqual({ text: 'Not updated: here --json exit 2', tone: 'warning', wrap: true })
  expect(lines[1].text).toBe('guns · idle 4 min')
  expect(texts(paneLines(null, new Set(), 'here --json exit 2'))).toEqual(['Not updated: here --json exit 2'])
})

test('a job row names its project and says held; a dropped project says so', () => {
  const project = { handle: 'p1', name: 'Secrets', phase: 'build', closedHow: null }
  const lines = texts(paneLines(here({ jobs: [job(5, { title: 'Title', project, held: true }),
    job(6, { title: 'Other', project: { ...project, closedHow: 'dropped' } })] }), new Set()))
  expect(lines).toContain('+ j5 intake · 30 min · p1 · held · Title')
  expect(lines).toContain('+ j6 intake · 30 min · p1 (dropped) · Other')
})

// j775 D2: the helper desk. A row per running agent, the conversation's total, under the session's heading block.
const MIN = 60_000
const row = (over: object = {}) => ({ id: 'a1', description: 'Build T2', elapsedMs: 12 * MIN, context: 142_000,
  cost: 1_300_000, ...over })

test('the helper desk: a row per running agent, then the total, after the heading block and before the jobs', () => {
  const lines = paneLines(here(), new Set(), null, { rows: [row()], agents: 3, cost: 2_000_000 })
  const at = texts(lines).indexOf('Agents')
  expect(texts(lines).slice(at - 2, at + 5)).toEqual(['Waiting on you: Which optic?', '', 'Agents',
    'Build T2 · 12 min · 142k context · cost 1.3M', '3 agents this conversation · cost 2.0M', '', 'Current task'])
  expect(lines[at]).toEqual({ text: 'Agents', tone: 'heading' })
  expect(lines[at + 1]).toEqual({ text: 'Build T2 · 12 min · 142k context · cost 1.3M', tone: 'plain', wrap: true })
  expect(lines[at + 2].tone).toBe('dim')
  expect(lines[at + 2].wrap).toBe(true) // j22: a narrow pane cuts neither
})

test('a desk row shows what is known of model and effort, nothing for the rest', () => {
  const shown = (over: object) => texts(deskLines({ rows: [row(over)], agents: 1, cost: 0 }))[2]
  expect(shown({ model: 'opus', effort: 'xhigh' })).toBe('Build T2 · opus xhigh · 12 min · 142k context · cost 1.3M')
  expect(shown({ model: 'sonnet' })).toBe('Build T2 · sonnet · 12 min · 142k context · cost 1.3M')
  expect(shown({ effort: 'high' })).toBe('Build T2 · high · 12 min · 142k context · cost 1.3M')
  expect(shown({})).toBe('Build T2 · 12 min · 142k context · cost 1.3M')
})

test('desk rows: h and min past an hour, k under 1M, one agent, a row before its first step or description', () => {
  expect(texts(deskLines({ rows: [row({ description: 'Review T1', elapsedMs: 75 * MIN, context: 9_600, cost: 999_000 }),
    row({ description: '', elapsedMs: 59 * MIN + 59_000, context: null, cost: 0 })], agents: 1, cost: 5_400 })))
    .toEqual(['', 'Agents', 'Review T1 · 1 h 15 min · 10k context · cost 999k', 'agent · 59 min · cost 0k',
      '1 agent this conversation · cost 5k'])
})

test('the Agents section is always there: none yet says so; one that ran shows its total alone', () => {
  expect(texts(deskLines(null))).toEqual(['', 'Agents', 'None this conversation'])
  expect(texts(paneLines(here(), new Set(), null, { rows: [], agents: 0, cost: 0 })).includes('None this conversation')).toBe(true)
  expect(texts(deskLines({ rows: [], agents: 2, cost: 40_000 })))
    .toEqual(['', 'Agents', '2 agents this conversation · cost 40k'])
})

test('the plan bar: 10 cells, filled by whole tenths, clamped; only the current job with a total has one', () => {
  expect([planBar(0, 7), planBar(3, 7), planBar(6, 7), planBar(7, 7), planBar(9, 7)]).toEqual([
    '░░░░░░░░░░', '▓▓▓▓░░░░░░', '▓▓▓▓▓▓▓▓░░', '▓▓▓▓▓▓▓▓▓▓', '▓▓▓▓▓▓▓▓▓▓'])
  const noTotal = here({ jobs: [job(2, { current: true, plan: { file: 'docs/p.md', task: 1, done: 0, total: null } }),
    job(3, { plan: { file: 'docs/q.md', task: 1, done: 1, total: 4 } })] })
  expect(texts(paneLines(noTotal, new Set())).some(text => text.includes('Plan '))).toBe(false)
})

// j145: a stuck line an answered ask stands for waits on the session, never on the person.
test('an answered stuck line reads Answered, not Waiting on you, in the session pane and the coordinator pane', () => {
  const base = here()
  const answered = { ...base, session: { ...base.session!, status: { ...base.session!.status!, stuckAnswered: true } } }
  const own = texts(paneLines(answered, new Set()))
  expect(own).toContain('Answered: Which optic?')
  expect(own.some(text => text.startsWith('Waiting on you'))).toBe(false)
  const coordinator = { name: 'coordinator', id: 'co', running: true, state: 'idle', stuck: 'Which map first?',
    stuckKind: 'user' as const, stuckAnswered: true, open: [], waitsOn: null }
  const lead = texts(paneLines(here({ isCoordinator: true, name: 'coordinator', session: null, coordinator, jobs: [] }), new Set()))
  expect(lead).toContain('Answered: Which map first?')
  expect(lead.some(text => text.startsWith('Waiting on you'))).toBe(false)
})
