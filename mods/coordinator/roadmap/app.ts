// The roadmap page: static, opened as a file. Data: `window.__ROADMAP__`, set by roadmap-data.js, which `sessions.py
// roadmap` writes (skills/sessions/skill/sessions_roadmap.py, roadmap_data). Database text is untrusted: textContent
// only. Future = counts and order, never a predicted date. Colour: style.css's tokens alone, so a theme change redraws
// nothing (j105 D25).

type RoadmapJob = { id: number; title: string; stage: string; closed: string | null
  planDone: number | null; planTotal: number | null; model: string | null; effort: string | null; waitsOn: number[] }
// `id` null: the jobs linked to no project, last; the page names that group.
type RoadmapGroup = { id: number | null; name: string | null; rank: number | null; due: string | null
  dateState: string | null; closedHow: string | null; open: number; done: number; jobs: RoadmapJob[] }
type RoadmapSession = { name: string; doing: string; next: string; stuck: string; stuckOn: string | null; agents: number }
// In the data, not drawn (j105 D24, the board's): sessions, sessionCount, agentsTotal, stuckTotal, needsYou, waits.
type RoadmapData = { name: string; generatedAt: string; overview: string | null; sessionCount: number
  agentsTotal: number; stuckTotal: number; sessions: RoadmapSession[]; needsYou: number; waits: number; days: Record<string, number>
  groups: RoadmapGroup[]; olderProjects: number }
type Sorted = { done: RoadmapJob[]; now: RoadmapJob[]; next: RoadmapJob[] }
type Fold = { shown: number; word: string }

interface Window { __ROADMAP__?: RoadmapData; __THEME__?: string } // set by roadmap-data.js; theme.js, VS Code's choice

(() => {
  'use strict'

  const PROJECT_WORD = 'project' // every "project" the page says: a later rename changes this line only
  const DATE_WARNINGS = ['late', 'at risk'] // sessions_projects.date_check's states worth a reader's eye
  const DONE_FOLD: Fold = { shown: 3, word: 'earlier' }
  const NEXT_FOLD: Fold = { shown: 5, word: 'more' }
  const DAYS_SHOWN = 56
  const WIDE = '(min-width: 720px)' // style.css's breakpoint: three columns from here, so Done opens

  const counted = (count: number, word: string): string => `${count} ${word}${count === 1 ? '' : 's'}`

  const byId = (id: string): HTMLElement => {
    const found = document.getElementById(id)
    if (!found) throw new Error(`index.html has no #${id}`)
    return found
  }
  const groupName = (group: RoadmapGroup): string => group.name ?? `No ${PROJECT_WORD}`
  const element = <Tag extends keyof HTMLElementTagNameMap>(tag: Tag, className: string, text?: string): HTMLElementTagNameMap[Tag] => {
    const made = document.createElement(tag)
    if (className) made.className = className
    if (text !== undefined) made.textContent = text
    return made
  }
  const isMoving = (job: RoadmapJob): boolean => !job.closed && job.stage !== 'intake'

  // Done newest first (the data gives oldest first; same day: the later one first), now and next in data order.
  const sorted = (jobs: RoadmapJob[]): Sorted => ({
    done: jobs.filter(job => job.closed).reverse().sort((one, other) => (other.closed ?? '').localeCompare(one.closed ?? '')),
    now: jobs.filter(isMoving),
    next: jobs.filter(job => !job.closed && !isMoving(job)),
  })
  const countsText = (jobs: Sorted): string => `${jobs.done.length} done, ${jobs.now.length} now, ${jobs.next.length} next`

  const nowFacts = (job: RoadmapJob): string => {
    const plan = job.planTotal !== null ? `, plan ${job.planDone ?? 0} of ${job.planTotal}` : ''
    const level = job.model ? `, hardest agent ${[job.model, job.effort].filter(Boolean).join(' ')}` : ''
    const waits = job.waitsOn.length ? `, waits on ${job.waitsOn.map(id => `j${id}`).join(', ')}` : ''
    return job.stage + plan + level + waits
  }

  // A segment per kind, as wide as its count; a block per task in progress. The `#whole` sentence is its legend.
  const track = (jobs: Sorted): HTMLElement => {
    const total = jobs.done.length + jobs.now.length + jobs.next.length
    const line = element('div', total ? 'track' : 'track empty')
    line.setAttribute('role', 'img')
    line.setAttribute('aria-label', countsText(jobs))
    for (const kind of ['done', 'now', 'next'] as const) {
      const count = jobs[kind].length
      if (!count) continue
      const part = element('i', kind)
      part.style.flexGrow = String(count)
      if (kind === 'now') for (let task = 0; task < count; task++) part.append(element('b', ''))
      line.append(part)
    }
    return line
  }

  // The title wraps, clamped to two lines by style.css; the text is whole for a reader that speaks it. The tooltip
  // is for a pointer, and only while the clamp cuts: as an attribute at all times it was the same text said twice.
  const titled = (job: RoadmapJob): HTMLElement => {
    const title = element('span', 'title', job.title)
    title.addEventListener('mouseenter', () => {
      title.title = title.scrollHeight > title.clientHeight ? job.title : ''
    })
    return title
  }
  const item = (...parts: HTMLElement[]): HTMLElement => {
    const made = element('li', 'item')
    made.append(...parts)
    return made
  }
  const doneItem = (job: RoadmapJob): HTMLElement => item(element('span', 'when', job.closed ?? ''), titled(job))
  const nowItem = (job: RoadmapJob): HTMLElement =>
    item(element('span', 'handle', `j${job.id}`), titled(job), element('span', 'facts', nowFacts(job)))
  const nextItem = (job: RoadmapJob): HTMLElement => item(element('span', 'handle', `j${job.id}`), titled(job))

  // `fold`: that many shown, the rest under "N <word>"; an `ol` numbers on under its fold.
  const listed = (box: HTMLElement, tag: 'ul' | 'ol', items: HTMLElement[], none: string, fold?: Fold): void => {
    if (!items.length) {
      box.append(element('p', 'empty', none))
      return
    }
    const shown = fold ? fold.shown : items.length
    const list = element(tag, 'items')
    list.append(...items.slice(0, shown))
    box.append(list)
    if (!fold || items.length <= shown) return
    const rest = element(tag, 'items')
    if (tag === 'ol') rest.setAttribute('start', String(shown + 1))
    rest.append(...items.slice(shown))
    const more = element('details', 'more')
    more.append(element('summary', '', `${items.length - shown} ${fold.word}`), rest)
    box.append(more)
  }

  // Done columns: a fold, closed while the columns stack, open beside the others. No width query: closed. A query
  // that cannot tell of a change (an old Safari has only addListener): as the width stood when the page was drawn.
  const wide = typeof window.matchMedia === 'function' ? window.matchMedia(WIDE) : null
  const doneColumns: HTMLDetailsElement[] = []
  wide?.addEventListener?.('change', () => {
    for (const column of doneColumns) column.open = wide.matches
  })

  // Document order = the reading order at every width: Now, Next, Done. style.css puts Done first for the eye when
  // wide (past, present, queued); the tab order stays the document's (design D30).
  const columns = (jobs: Sorted): HTMLElement => {
    const box = element('div', 'columns')
    const now = element('div', 'column now')
    now.append(element('h3', 'label', 'Now'))
    listed(now, 'ul', jobs.now.map(nowItem), 'Nothing in progress.')
    const next = element('div', 'column next')
    next.append(element('h3', 'label', 'Next'))
    listed(next, 'ol', jobs.next.map(nextItem), 'Nothing queued.', NEXT_FOLD)
    const done = element('details', 'column done')
    const label = element('summary', 'label', 'Done ')
    label.append(element('span', 'count', String(jobs.done.length)))
    done.append(label)
    listed(done, 'ul', jobs.done.map(doneItem), 'Nothing finished yet.', DONE_FOLD)
    done.open = wide?.matches ?? false
    doneColumns.push(done)
    box.append(now, next, done)
    return box
  }

  const project = (group: RoadmapGroup): HTMLElement => {
    const jobs = sorted(group.jobs)
    const box = element('section', 'project')
    const head = element('div', 'project-head')
    head.append(element('h2', 'name', groupName(group)),
      element('span', 'count', `${group.done} of ${group.done + group.open} done`))
    if (group.due) head.append(element('span', 'due', `due ${group.due}`))
    if (group.dateState !== null && DATE_WARNINGS.includes(group.dateState)) head.append(element('span', 'date-state', group.dateState))
    box.append(head, track(jobs), columns(jobs))
    return box
  }

  // A closed project: one line; its fold holds what it finished, and its columns when tasks are still open in it.
  const closedProject = (group: RoadmapGroup): HTMLElement => {
    const jobs = sorted(group.jobs)
    const open = jobs.now.length + jobs.next.length
    const box = element('details', 'closed-project')
    const line = element('summary', '')
    line.append(element('span', 'name', groupName(group)),
      element('span', 'how', group.closedHow === 'done' ? 'finished' : group.closedHow ?? ''),
      element('span', 'count', `${group.done} done`))
    if (open) line.append(element('span', 'open', `${open} still open`))
    box.append(line)
    if (open) box.append(columns(jobs))
    else listed(box, 'ul', jobs.done.map(doneItem), 'Nothing finished yet.')
    return box
  }

  const drawFinished = (closed: RoadmapGroup[]): void => {
    const box = byId('finished')
    box.textContent = ''
    if (!closed.length) return
    box.append(element('h2', 'label', `Finished ${PROJECT_WORD}s`))
    for (const group of closed) box.append(closedProject(group))
  }

  // A bar per day, the last DAYS_SHOWN up to the newest day in the data; a day's height is its share of the busiest.
  const drawDays = (data: RoadmapData): void => {
    const box = byId('days'), span = `last ${DAYS_SHOWN / 7} weeks`
    const section = document.getElementById('per-day') // hidden in index.html until there is data; an older one has no id
    if (section) section.hidden = false
    byId('dayslabel').textContent = `Finished per day, ${span}`
    box.setAttribute('aria-label', `Tasks finished per day, ${span}`) // role img: the scale line below says the rest
    box.textContent = ''
    const dates = Object.keys(data.days)
      .filter(key => /^\d{4}-\d{2}-\d{2}$/.test(key) && !Number.isNaN(Date.parse(key + 'T00:00:00Z'))).sort()
    if (!dates.length) {
      byId('scale').textContent = 'Nothing finished yet.'
      return
    }
    const newest = Date.parse(dates[dates.length - 1] + 'T00:00:00Z')
    const keys: string[] = []
    for (let back = DAYS_SHOWN - 1; back >= 0; back--) {
      const day = new Date(newest)
      day.setUTCDate(day.getUTCDate() - back)
      keys.push(day.toISOString().slice(0, 10))
    }
    const most = Math.max(...keys.map(key => data.days[key] || 0))
    for (const key of keys) {
      const finished = data.days[key] || 0
      const bar = element('i', finished ? 'day some' : 'day')
      if (finished) bar.style.height = `${Math.round(100 * finished / most)}%`
      bar.title = `${key}: ${finished} finished`
      box.append(bar)
    }
    byId('scale').textContent = `${keys[0]} to ${keys[keys.length - 1]}. Busiest day: ${counted(most, 'task')}.`
  }

  const HEADING = /^#{1,6}\s+/
  const overviewLines = (overview: string | null): string[] =>
    (overview ?? '').replace(/^\uFEFF/, '').split(/\r?\n/).map(line => line.trimEnd())

  // Local time: `generatedAt` is a UTC stamp; text no Date reads shows as it is.
  const localTime = (stamp: string): string => {
    const moment = new Date(stamp)
    if (Number.isNaN(moment.getTime())) return stamp
    const two = (value: number): string => String(value).padStart(2, '0')
    return `${moment.getFullYear()}-${two(moment.getMonth() + 1)}-${two(moment.getDate())} ${two(moment.getHours())}:${two(moment.getMinutes())}`
  }

  // j23: the page's theme, this browser's choice.
  const THEME_KEY = 'sinter-theme'
  const THEMES = [['sinter', 'Sinter'], ['light', 'Light'], ['dark', 'Dark']]
  // j33: VS Code's choice, unless this browser picked another while that choice stood (`<picked> <VS Code's then>`).
  // Neither: the device (j308 P5), light on a light one, else Sinter.
  const savedTheme = (): string => {
    const known = (name: string | undefined): boolean => THEMES.some(([key]) => key === name)
    let saved = ''
    try {
      saved = localStorage.getItem(THEME_KEY) ?? ''
    } catch {
      // Storage refused (a private window): this page's life only.
    }
    const [picked, when = ''] = saved.split(' ')
    if (known(picked) && when === (window.__THEME__ ?? '')) return picked
    if (known(window.__THEME__)) return window.__THEME__ as string
    const deviceLight = typeof window.matchMedia === 'function' && window.matchMedia('(prefers-color-scheme: light)').matches
    return deviceLight ? 'light' : 'sinter'
  }
  const themeSwitch = (chosen: string, picked: (name: string) => void): HTMLElement => {
    const box = element('span', 'theme-switch')
    box.setAttribute('role', 'group')
    box.setAttribute('aria-label', 'Theme')
    for (const [name, label] of THEMES) {
      const button = element('button', '', label)
      button.type = 'button'
      button.setAttribute('aria-pressed', String(name === chosen))
      button.addEventListener('click', () => {
        for (const other of Array.from(box.children)) other.setAttribute('aria-pressed', String(other === button))
        picked(name)
      })
      box.append(button)
    }
    return box
  }

  const draw = (data: RoadmapData): void => {
    document.title = `${data.name} roadmap`
    byId('title').textContent = data.name
    byId('summary').textContent = overviewLines(data.overview).find(line => line && !HEADING.test(line)) ?? ''
    byId('generated').textContent = `As of ${localTime(data.generatedAt)}`
    const whole = byId('whole'), projects = byId('projects')
    whole.textContent = ''
    projects.textContent = ''
    if (data.groups.length) {
      const all = sorted(data.groups.flatMap(group => group.jobs))
      const older = data.olderProjects > 0 ? `, ${data.olderProjects} older ${PROJECT_WORD}${data.olderProjects === 1 ? '' : 's'} not shown` : ''
      whole.append(track(all), element('p', 'whole-count', countsText(all) + older))
      for (const group of data.groups) if (!group.closedHow) projects.append(project(group))
    } else {
      projects.append(element('p', 'empty', 'No tasks yet.'))
    }
    drawFinished(data.groups.filter(group => group.closedHow))
    drawDays(data)
  }

  const startTheme = savedTheme()
  document.documentElement.dataset.theme = startTheme
  byId('generated').after(themeSwitch(startTheme, name => {
    try {
      localStorage.setItem(THEME_KEY, `${name} ${window.__THEME__ ?? ''}`)
    } catch {
      // Storage refused: this page's life only.
    }
    document.documentElement.dataset.theme = name
  }))
  if (window.__ROADMAP__) draw(window.__ROADMAP__)
  else byId('summary').textContent = 'No data beside this page: run sessions.py roadmap.'
})()
