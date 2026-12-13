// The roadmap page: static, opened as a file. Data: `window.__ROADMAP__`, set by roadmap-data.js, which `sessions.py
// roadmap` writes (skills/sessions/skill/sessions_roadmap.py, roadmap_data). Database text is untrusted: textContent
// only. Future = counts and order, never a predicted date. Colour: style.css's tokens alone, so a theme change redraws
// nothing (j105 D25).

type RoadmapJob = { id: number; title: string; stage: string; closed: string | null
  planDone: number | null; planTotal: number | null; model: string | null; effort: string | null; waitsOn?: number[] }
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

interface Window { __ROADMAP__?: RoadmapData; __THEME__?: string; __SINTER_COLORS__?: unknown } // roadmap-data.js and theme.js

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
  const dependencies = (job: RoadmapJob): number[] => Array.isArray(job.waitsOn) ? job.waitsOn : []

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
    const ids = dependencies(job)
    const waits = ids.length ? `, waits on ${ids.map(id => `j${id}`).join(', ')}` : ''
    return job.stage + plan + level + waits
  }

  // Preserve the proportions and exact counts. Dense tracks use one solid segment for work in progress.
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
      if (kind === 'now' && count <= 32) for (let task = 0; task < count; task++) part.append(element('b', ''))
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
  const THEMES = [["sinter", "Sinter", "Sinter"], ["light", "Light", "Sinter Light"], ["dark", "Dark", "Sinter Dark"], ["orbit", "Orbit", "Sinter Orbit"], ["sw", "SW", "Sinter SW"], ["lightside", "Light Side", "Sinter Light Side"], ["darkside", "Dark Side", "Sinter Dark Side"]] // Generated by make_themes.py
  // The two standalone pages share the fixed page keys in build/palette.json. Never pass a payload key to CSS.
  const PAGE_COLORS = [
    '--mark-active', '--mark-complete', '--mark-queued', '--mark-urgent', '--scrim', '--raised', '--track', '--hover',
    '--line', '--outline', '--text', '--text-dim', '--text-muted', '--ghost', '--accent', '--success', '--amber', '--red',
    '--tint-accent', '--tint-amber', '--tint-ghost', '--tint-shine', '--on-fill', '--glow-tint', '--tint-success', '--plot', '--ring',
  ]
  const knownTheme = (value: unknown): value is string => THEMES.some(([key]) => key === value)
  const pageColors = (base: unknown, input: unknown): string[] | null => {
    if (!knownTheme(base) || !input || typeof input !== 'object' || Array.isArray(input)) return null
    const proto = Object.getPrototypeOf(input)
    if ((proto !== Object.prototype && proto !== null) || Reflect.ownKeys(input).length !== PAGE_COLORS.length) return null
    const colors: string[] = []
    for (const key of PAGE_COLORS) {
      const value: unknown = Object.getOwnPropertyDescriptor(input, key)?.value
      if (typeof value !== 'string' || !/^#[\da-f]{6}(?:[\da-f]{2})?$/i.test(value)) return null
      colors.push(value)
    }
    return colors
  }
  const pagePainter = (root: HTMLElement) => {
    let applied = false
    return (base: string, colors: string[] | null): void => {
      root.dataset.theme = base // keep the base layout, type and motion
      if (colors) PAGE_COLORS.forEach((key, i) => root.style.setProperty(key, colors[i]))
      else if (applied) PAGE_COLORS.forEach(key => root.style.removeProperty(key))
      applied = !!colors
    }
  }
  // Scope a local choice to the publication's base and whether it has a palette. No colours in storage.
  const themeScope = (base: string | undefined, custom: boolean): string =>
    knownTheme(base) ? (custom ? `custom:${base}` : base) : ''
  const base = window.__THEME__
  const colors = pageColors(base, window.__SINTER_COLORS__)
  const scope = themeScope(base, !!colors)
  const paint = pagePainter(document.documentElement)
  const showTheme = (name: string): void => {
    if (name === 'custom' && base) paint(base, colors)
    else paint(name, null)
  }
  // j33: VS Code's choice, unless this browser picked another while that choice stood.
  // Neither: the device (j308 P5), light on a light one, else Sinter.
  const savedTheme = (): string => {
    let saved = ''
    try {
      saved = localStorage.getItem(THEME_KEY) ?? ''
    } catch {
      // Storage refused (a private window): this page's life only.
    }
    const [picked, when = ''] = saved.split(' ')
    if (knownTheme(picked) && when === scope) return picked
    if (colors) return 'custom'
    if (knownTheme(base)) return base
    const deviceLight = typeof window.matchMedia === 'function' && window.matchMedia('(prefers-color-scheme: light)').matches
    return deviceLight ? 'light' : 'sinter'
  }
  const themeSwitch = (chosen: string, picked: (name: string) => void): HTMLElement => {
    const box = element('span', 'theme-switch')
    box.setAttribute('role', 'group')
    box.setAttribute('aria-label', 'Theme')
    const choices = colors ? [...THEMES, ['custom', 'Custom']] : THEMES
    for (const [name, label] of choices) {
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

  type Phase = keyof Sorted
  const phases: Phase[] = ['done', 'now', 'next']
  const phaseOf = (job: RoadmapJob): Phase => job.closed ? 'done' : isMoving(job) ? 'now' : 'next'
  const button = (style: string, text: string, action: () => void): HTMLButtonElement => {
    const node = element('button', style, text)
    node.type = 'button'
    node.addEventListener('click', action)
    return node
  }

  // Five fixed sectors leave room for project labels. A crowded arc gets one count
  // opening the whole bucket, so the hit targets never shrink as the backlog grows.
  const sectors = 5
  const rings = { done: 21, now: 33, next: 45 }
  const place = (node: HTMLElement, angle: number, radius: number): void => {
    node.style.setProperty('--x', (50 + Math.sin(angle) * radius) + '%')
    node.style.setProperty('--y', (50 - Math.cos(angle) * radius) + '%')
  }
  // At 320px the 8% buttons have room for a 24px target even on the diagonal.
  // Smaller plots give each project one button per ring, with the full list in the inspector.
  const compactPlot = (plot: HTMLElement): boolean => plot.clientWidth < 320
  const orbit = (canvas: HTMLElement, groups: RoadmapGroup[], pick: (jobs: RoadmapJob[]) => HTMLButtonElement): HTMLElement => {
    const map = element('div', 'map')
    const plot = element('div', 'plot')
    const key = element('div', 'map-key')
    map.append(plot, key)
    canvas.append(map)
    const compact = compactPlot(plot)
    if (compact) plot.className += ' compact'
    const open = groups.reduce((sum, group) => sum + group.open, 0)
    const centre = element('div', 'centre')
    centre.append(element('strong', '', String(open)), element('span', '', 'open here'))
    plot.append(centre)
    for (const phase of phases) {
      const ring = element('span', 'orbit')
      ring.style.width = (rings[phase] * 2) + '%'
      plot.append(ring)
    }
    groups.forEach((group, index) => {
      const angle = index * 2 * Math.PI / sectors
      const name = element('p', 'sector sector-' + index)
      name.title = groupName(group)
      name.append(element('b', 'sector-number', String(index + 1)), element('strong', '', groupName(group)),
        element('span', 'meta', group.done + ' / ' + group.jobs.length + ' done'))
      key.append(name)
      const number = element('span', 'sector-number', String(index + 1))
      place(number, angle, 56)
      plot.append(number)
      const divider = element('span', 'divider')
      divider.style.transform = 'rotate(' + (index + 0.5) / sectors + 'turn)'
      plot.append(divider)
      const buckets = sorted(group.jobs)
      phases.forEach((phase, row) => {
        const jobs = buckets[phase]
        const dots = jobs.length > (compact ? 1 : row + 2) ? [jobs] : jobs.map(job => [job])
        dots.forEach((batch, i) => {
          const dot = pick(batch)
          const offset = (i - (dots.length - 1) / 2) * 12 / rings[phase]
          place(dot, angle + offset, rings[phase])
          plot.append(dot)
        })
      })
    })
    return plot
  }

  const explore = (data: RoadmapData): void => {
    const views = document.getElementById('views'), panel = document.getElementById('explore')
    if (!views || !panel) return // older page
    const groups = data.groups.filter(group => group.jobs.length)
      .sort((a, b) => Number(!a.open) - Number(!b.open))
    if (!groups.length) return
    const jobs = groups.flatMap(group => group.jobs)
    const byNumber = new Map(jobs.map(job => [job.id, job]))
    const owners = new Map(groups.flatMap(group => group.jobs.map(job => [job.id, group] as const)))
    const owner = (job: RoadmapJob): RoadmapGroup => owners.get(job.id)!
    const all = sorted(jobs)
    const edges = jobs.flatMap(job => dependencies(job).map(id => ({ id, job })))
    const modes = ['Map', 'Links', 'Timeline', 'List'] as const
    type View = typeof modes[number]
    let mode: View = wide?.matches ? 'Map' : 'Timeline'
    let selected = all.now[0] ?? all.next[0] ?? all.done[0]
    const pageOf = (job: RoadmapJob): number => Math.floor(groups.indexOf(owner(job)) / sectors)
    let page = pageOf(selected)
    const canvas = element('div', 'canvas')
    const inspector = element('aside', 'inspector')
    const picker = element('select', 'picker')
    picker.setAttribute('aria-label', 'Inspect task')
    for (const group of groups) {
      const section = element('optgroup', '')
      section.label = groupName(group)
      for (const job of group.jobs) {
        const option = element('option', '', 'j' + job.id + ' · ' + job.title)
        option.value = String(job.id)
        section.append(option)
      }
      picker.append(section)
    }
    const detail = element('div', 'detail')
    detail.setAttribute('aria-live', 'polite')
    inspector.append(element('span', 'hint', 'Inspect task'), picker, detail)
    panel.append(canvas, inspector)
    views.hidden = false

    // Update the inspector in place. Clicking a node keeps keyboard focus on the
    // graph, and choosing a task in another view follows it back to its sector.
    const marks = new Map<HTMLButtonElement, RoadmapJob[]>()
    const focusMark = (job: RoadmapJob): void => {
      for (const [mark, tasks] of marks) if (tasks.includes(job)) return mark.focus()
    }
    const periods = new Map<number, HTMLDetailsElement>()
    const choose = (job: RoadmapJob, batch?: RoadmapJob[]): void => {
      const oldPage = page
      selected = job
      page = pageOf(job)
      if (mode === 'Map' && oldPage !== page) paint()
      const period = periods.get(job.id)
      if (period) period.open = true
      for (const [mark, tasks] of marks) mark.setAttribute('aria-pressed', String(tasks.includes(job)))
      picker.value = String(job.id)
      detail.textContent = ''
      detail.append(element('p', 'meta', groupName(owner(job))), element('h3', '', job.title),
        element('p', 'meta', 'j' + job.id + ' · ' + (job.closed ? 'Done ' + job.closed : nowFacts(job))))
      if (!job.closed && job.planTotal) {
        const meter = element('progress', 'plan')
        meter.setAttribute('aria-label', 'Plan steps')
        meter.max = job.planTotal
        meter.value = job.planDone ?? 0
        detail.append(meter)
      }
      const related = (label: string, ids: number[], keep?: RoadmapJob[]): void => {
        if (!ids.length) return
        detail.append(element('h4', '', label))
        for (const id of ids) {
          const task = byNumber.get(id)
          if (!task) detail.append(element('p', 'hint', 'j' + id + ' · outside this snapshot'))
          else {
            const link = taskButton(task, () => {
              choose(task, keep)
              picker.focus()
            })
            link.setAttribute('aria-pressed', String(task === job))
            detail.append(link)
          }
        }
      }
      related('Depends on', dependencies(job))
      related('Leads to', edges.filter(edge => edge.id === job.id).map(edge => edge.job.id))
      if (batch && batch.length > 1) related('Tasks in this group', batch.map(task => task.id), batch)
    }
    picker.addEventListener('change', () => {
      const job = byNumber.get(Number(picker.value))
      if (job) choose(job)
    })
    const taskButton = (job: RoadmapJob, action: () => void): HTMLButtonElement => {
      const link = button('task-link', '', action)
      link.append(element('span', 'symbol ' + phaseOf(job), job.closed ? '✓' : isMoving(job) ? '●' : '○'),
        element('span', 'meta', 'j' + job.id), element('span', 'task-title', job.title))
      return link
    }
    // On a phone the inspector might be a hundred rows below the tapped task.
    // Borrow the same inspector for a dialog and return focus to that task on close.
    const inspect = (job: RoadmapJob, batch?: RoadmapJob[]): void => {
      choose(job, batch)
      inspector.scrollTop = 0
      if (!window.matchMedia?.('(max-width: 899px)').matches) return
      const dialog = element('dialog', 'sheet')
      if (!dialog.showModal) return picker.focus()
      dialog.setAttribute('aria-label', 'Task details')
      dialog.append(button('dismiss', 'Close', () => dialog.close()), inspector)
      dialog.addEventListener('close', () => {
        panel.append(inspector)
        dialog.remove()
        // Following a dependency can replace the entire map, including the opener.
        if (mode === 'Map') focusMark(selected)
      })
      panel.append(dialog)
      dialog.showModal()
    }
    const row = (job: RoadmapJob): HTMLElement => {
      const link = taskButton(job, () => inspect(job))
      link.append(element('span', 'group-tag', groupName(owner(job))))
      marks.set(link, [job])
      return link
    }

    const resize = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(([entry]) => {
      const plot = entry.target as HTMLElement
      if (!plot.isConnected || compactPlot(plot) === plot.classList.contains('compact')) return
      const active = document.activeElement
      const tasks = active instanceof HTMLButtonElement ? marks.get(active) : undefined
      const nav = active?.closest('.map-nav') ? active.className : null
      paint()
      if (tasks) focusMark(tasks.includes(selected) ? selected : tasks[0])
      if (nav) canvas.querySelector<HTMLButtonElement>('.map-nav .' + nav)?.focus()
    })
    const drawMap = (): void => {
      const start = page * sectors
      const slice = groups.slice(start, start + sectors)
      if (groups.length > sectors) {
        const nav = element('div', 'map-nav')
        const move = (delta: number): void => {
          page += delta
          const set = sorted(groups[page * sectors].jobs)
          paint()
          choose(set.now[0] ?? set.next[0] ?? set.done[0])
          const target = canvas.querySelector<HTMLButtonElement>(delta > 0 ? '.map-nav .next' : '.map-nav .prev')
          if (target?.disabled) canvas.querySelector<HTMLButtonElement>('.map-nav button:enabled')?.focus()
          else target?.focus()
        }
        const prev = button('prev', 'Previous', () => move(-1))
        const next = button('next', 'Next', () => move(1))
        prev.disabled = !start
        next.disabled = start + sectors >= groups.length
        nav.append(prev, element('span', 'meta', 'Projects ' + (start + 1) + '–' + (start + slice.length) + ' of ' + groups.length), next)
        canvas.append(nav)
      }
      const plot = orbit(canvas, slice, batch => {
        const job = batch[0], phase = phaseOf(job)
        const dot = button('node ' + phase + (batch.length >= 100 ? ' large-count' : ''),
          batch.length > 1 ? String(batch.length) : job.closed ? '✓' : isMoving(job) ? '●' : '',
          () => inspect(batch.includes(selected) ? selected : job, batch))
        dot.title = groupName(owner(job)) + ' · ' + phase + ' · ' +
          (batch.length > 1 ? counted(batch.length, 'task') : 'j' + job.id + ' ' + job.title)
        dot.setAttribute('aria-label', dot.title)
        marks.set(dot, batch)
        return dot
      })
      resize?.observe(plot)
      canvas.append(element('p', 'hint', 'The rings show done, in progress and queued from the centre out. Select a numbered dot to see its tasks.'))
    }

    const timeline = (): void => {
      const buckets = new Map<string, RoadmapJob[]>([['In progress', all.now], ['Queued', all.next]])
      for (const job of all.done) {
        const date = job.closed!
        if (!buckets.has(date)) buckets.set(date, [])
        buckets.get(date)!.push(job)
      }
      for (const [label, tasks] of buckets) {
        if (!tasks.length) continue
        const block = element('details', 'period ' + phaseOf(tasks[0]))
        block.open = !tasks[0].closed || tasks.includes(selected) || tasks[0] === all.done[0]
        for (const job of tasks) periods.set(job.id, block)
        const head = element('summary', '', label + ' ')
        head.append(element('span', 'meta', String(tasks.length)))
        block.append(head, ...tasks.map(row))
        canvas.append(block)
      }
    }
    const links = (): void => {
      if (!edges.length) {
        canvas.append(element('p', 'hint', 'No open dependencies recorded in this snapshot.'))
        if (all.now.length) canvas.append(element('h3', '', 'In progress'), ...all.now.map(row))
        return
      }
      canvas.append(element('p', 'hint', 'Each arrow points from a prerequisite to the task waiting on it.'))
      for (const { id, job } of edges) {
        const edge = element('div', 'edge')
        const before = byNumber.get(id)
        edge.append(before ? row(before) : element('span', 'meta', 'j' + id + ' · outside this snapshot'),
          element('span', 'arrow', '→'), row(job))
        canvas.append(edge)
      }
    }

    const paint = (): void => {
      const list = mode === 'List'
      byId('projects').hidden = byId('finished').hidden = !list
      panel.hidden = list
      resize?.disconnect()
      canvas.textContent = ''
      marks.clear()
      periods.clear()
      if (list) return
      const heading = element('div', 'view-head')
      heading.append(element('h2', '', mode === 'Map' ? 'Tasks by project' : mode === 'Links' ? 'Dependencies' : 'Work timeline'))
      const legend = element('div', 'legend')
      for (const phase of phases) {
        legend.append(element('span', 'symbol ' + phase, phase === 'done' ? '✓' : phase === 'now' ? '●' : '○'),
          element('span', '', phase === 'done' ? 'Done' : phase === 'now' ? 'Now' : 'Next'))
      }
      heading.append(legend)
      canvas.append(heading)
      if (mode === 'Map') drawMap()
      if (mode === 'Links') links()
      if (mode === 'Timeline') timeline()
      for (const [mark, tasks] of marks) mark.setAttribute('aria-pressed', String(tasks.includes(selected)))
    }
    for (const name of modes) {
      const tab = button('', name, () => {
        mode = name
        for (const other of Array.from(views.children)) other.setAttribute('aria-pressed', String(other === tab))
        paint()
      })
      tab.setAttribute('aria-pressed', String(mode === name))
      views.append(tab)
    }
    paint()
    choose(selected)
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
      const older = data.olderProjects > 0 ? `${data.olderProjects} older ${PROJECT_WORD}${data.olderProjects === 1 ? '' : 's'} not shown` : ''
      const sentence = element('p', 'whole-count')
      sentence.append(element('span', 'phase-summary', countsText(all) + (older ? ', ' : '')))
      if (older) sentence.append(element('span', 'older', older))
      const totals = element('div', 'phase-counts')
      const labels = { done: 'Complete', now: 'In progress', next: 'Queued' }
      for (const phase of phases) {
        const count = element('div', phase)
        count.append(element('strong', '', String(all[phase].length)), element('span', '', labels[phase]))
        totals.append(count)
      }
      whole.append(track(all), sentence, totals)
      for (const group of data.groups) if (!group.closedHow) projects.append(project(group))
    } else {
      projects.append(element('p', 'empty', 'No tasks yet.'))
    }
    drawFinished(data.groups.filter(group => group.closedHow))
    drawDays(data)
    explore(data)
  }

  const startTheme = savedTheme()
  showTheme(startTheme)
  byId('generated').after(themeSwitch(startTheme, name => {
    try {
      localStorage.setItem(THEME_KEY, `${name} ${scope}`)
    } catch {
      // Storage refused: this page's life only.
    }
    showTheme(name)
  }))
  if (window.__ROADMAP__) draw(window.__ROADMAP__)
  else byId('summary').textContent = 'No data beside this page: run sessions.py roadmap.'
})()
