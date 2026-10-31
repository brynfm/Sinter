// The roadmap page: static, opened as a file. Data: `window.__ROADMAP__`, set by roadmap-data.js, which `sessions.py
// roadmap` writes (skills/sessions/skill/sessions_roadmap.py, roadmap_data). Database text is untrusted: textContent and
// SVG text only. Future = counts and order, never a predicted date.

type RoadmapJob = { id: number; title: string; stage: string; closed: string | null
  planDone: number | null; planTotal: number | null; model: string | null; effort: string | null; waitsOn: number[] }
// `id` null: the jobs linked to no project, last; the page names that group.
type RoadmapGroup = { id: number | null; name: string | null; rank: number | null; due: string | null
  dateState: string | null; closedHow: string | null; open: number; done: number; jobs: RoadmapJob[] }
type RoadmapSession = { name: string; doing: string; next: string; stuck: string; stuckOn: string | null; agents: number }
type RoadmapData = { name: string; generatedAt: string; overview: string | null; sessionCount: number
  agentsTotal: number; stuckTotal: number; sessions: RoadmapSession[]; needsYou: number; waits: number; days: Record<string, number>
  groups: RoadmapGroup[]; olderProjects: number }
type Attributes = Record<string, string | number>

interface Window { __ROADMAP__?: RoadmapData; __THEME__?: string } // set by roadmap-data.js; theme.js, VS Code's choice

(() => {
  'use strict'

  const PROJECT_WORD = 'project' // every "project" the page says: a later rename changes this line only
  const HUES: Record<string, string[]> = {
    cide: ['#ff7a3d', '#ff4f5e', '#ffc24b', '#3fb6ff', '#37d6c4', '#b48cff'],
    'light': ['#c2410c', '#be123c', '#a16207', '#0369a1', '#0f766e', '#6d28d9'],
    'dark': ['#f0883e', '#f778ba', '#d29922', '#58a6ff', '#39c5bb', '#a371f7'],
  }
  const huesNow = (): string[] => HUES[document.documentElement.dataset.theme ?? 'cide'] ?? HUES.cide
  const NONE = '#7d8799'
  const NS = 'http://www.w3.org/2000/svg'
  const DATE_WARNINGS = ['late', 'at risk'] // sessions_projects.date_check's states worth a reader's eye

  const capitalised = (text: string): string => text.charAt(0).toUpperCase() + text.slice(1)
  const counted = (count: number, word: string): string => `${count} ${word}${count === 1 ? '' : 's'}`
  const shortened = (text: string, most: number): string => text.length > most ? text.slice(0, most - 1) + '…' : text

  const byId = (id: string): HTMLElement => {
    const found = document.getElementById(id)
    if (!found) throw new Error(`index.html has no #${id}`)
    return found
  }
  const groupName = (group: RoadmapGroup): string => group.name ?? `No ${PROJECT_WORD}`
  const hue = (group: RoadmapGroup, index: number): string => group.id === null ? NONE : huesNow()[index % huesNow().length]
  const make = (name: string, attributes: Attributes, parent?: Element): SVGElement => {
    const made = document.createElementNS(NS, name) as SVGElement
    for (const key of Object.keys(attributes)) made.setAttribute(key, String(attributes[key]))
    if (parent) parent.appendChild(made)
    return made
  }
  const svgText = (parent: Element, attributes: Attributes, text: string | number): void => {
    make('text', attributes, parent).textContent = String(text)
  }
  const element = <Tag extends keyof HTMLElementTagNameMap>(tag: Tag, className: string, text?: string): HTMLElementTagNameMap[Tag] => {
    const made = document.createElement(tag)
    if (className) made.className = className
    if (text !== undefined) made.textContent = text
    return made
  }
  const isMoving = (job: RoadmapJob): boolean => !job.closed && job.stage !== 'intake'

  const pickedStatus = (job: RoadmapJob): string => {
    const state = job.closed ? 'done ' + job.closed : job.stage
    const plan = job.planTotal !== null ? `, plan ${job.planDone ?? 0} of ${job.planTotal}` : ''
    const waits = job.waitsOn.length ? `, waits on ${job.waitsOn.map(id => `j${id}`).join(', ')}` : ''
    const level = job.model ? `, hardest agent ${[job.model, job.effort].filter(Boolean).join(' ')}` : ''
    return state + plan + level + waits
  }

  const drawRadial = (data: RoadmapData): void => {
    const box = byId('radial')
    box.textContent = ''
    const inner = 60, limit = 300, minAngle = .34, between = .05
    const groups = data.groups
    const total = groups.reduce((sum, group) => sum + group.jobs.length, 0)
    const room = Math.PI * 2 - groups.length * between
    const raw = groups.map(group => Math.max(minAngle, total ? group.jobs.length * room / total : 0))
    const fit = raw.length ? room / raw.reduce((sum, angle) => sum + angle, 0) : 1
    // Largest dot spacing at which every slice fits: few tasks draw large, many draw fine. The view then crops to the dots.
    const ringsFor = (count: number, span: number, gap: number): number => {
      let held = 0, rings = 0
      while (held < count) held += Math.max(1, Math.floor(span * (inner + rings++ * gap) / gap))
      return rings
    }
    const reach = (index: number, gap: number): number =>
      inner + (ringsFor(groups[index].jobs.length, raw[index] * fit, gap) - 1) * gap
    let spacing = 44
    while (spacing > 6 && groups.some((_, index) => reach(index, spacing) > limit)) spacing--
    const outer = Math.max(inner, ...groups.map((_, index) => reach(index, spacing))) // inner: no groups, no Infinity
    // Widest label: 26 characters of 13-unit mono from the outer ring + 26.
    const halfX = outer + 240, halfY = outer + 44
    const svg = make('svg', { viewBox: `${-halfX} ${-halfY} ${halfX * 2} ${halfY * 2}`, role: 'group',
      'aria-label': `Tasks by ${PROJECT_WORD}` }, box)
    for (const radius of [inner - 14, outer + 14]) make('circle', { cx: 0, cy: 0, r: radius, style: 'fill:none;stroke:var(--outline)' }, svg)
    let angle = -Math.PI / 2
    groups.forEach((group, groupIndex) => {
      const span = raw[groupIndex] * fit, color = hue(group, groupIndex)
      // Dots fill arcs from the centre out: done first, so open work sits on the outer edge.
      const perRing = (radius: number): number => Math.max(1, Math.floor(span * radius / spacing))
      let index = 0
      for (let ring = 0; index < group.jobs.length; ring++) {
        const radius = inner + ring * spacing, inRing = perRing(radius), count = Math.min(inRing, group.jobs.length - index)
        for (let place = 0; place < count; place++, index++) {
          const job = group.jobs[index], at = angle + span * (place + .5) / inRing
          const x = radius * Math.cos(at), y = radius * Math.sin(at), moving = isMoving(job)
          const dot = make('circle', job.closed
            ? { cx: x, cy: y, r: spacing * .17, fill: color, opacity: .38 }
            : { cx: x, cy: y, r: spacing * (moving ? .3 : .24), ...(moving ? { fill: color } : { style: 'fill:var(--window)' }), stroke: color, 'stroke-width': Math.max(1.2, spacing * .05) }, svg)
          dot.setAttribute('class', 'dot' + (moving ? ' pulse' : ''))
          // A keyboard stops at moving tasks only; the rest read from their Ahead row.
          if (moving) dot.setAttribute('tabindex', '0')
          dot.setAttribute('role', 'img')
          dot.setAttribute('aria-label', `j${job.id} ${job.title}, ${pickedStatus(job)}`)
          const pick = (): void => {
            const picked = byId('picked')
            picked.textContent = ''
            picked.append(element('b', '', `j${job.id} `), job.title, ` (${pickedStatus(job)})`)
          }
          dot.addEventListener('click', pick)
          dot.addEventListener('focus', pick)
        }
      }
      const middle = angle + span / 2, labelRadius = outer + 26, cosine = Math.cos(middle)
      svgText(svg, { x: labelRadius * cosine, y: labelRadius * Math.sin(middle),
        'text-anchor': cosine > .25 ? 'start' : cosine < -.25 ? 'end' : 'middle', 'font-size': 13, style: `fill:${color}` },
      shortened(groupName(group), 26))
      angle += span + between
    })
    const open = groups.reduce((sum, group) => sum + group.jobs.filter(job => !job.closed).length, 0)
    svgText(svg, { x: 0, y: 4, 'text-anchor': 'middle', 'font-size': 30, 'font-weight': 700, style: 'fill:var(--text)' }, open)
    svgText(svg, { x: 0, y: 24, 'text-anchor': 'middle', 'font-size': 12 }, 'open')
    const older = data.olderProjects > 0 ? `, ${data.olderProjects} older ${PROJECT_WORD}${data.olderProjects === 1 ? '' : 's'} not shown` : ''
    byId('mapcount').textContent = counted(total, 'task') + older
  }

  const drawNow = (data: RoadmapData): void => {
    const box = byId('now')
    box.textContent = ''
    byId('nowcount').textContent = `${data.sessionCount} running`
    const tally = byId('tally')
    tally.textContent = ''
    const moving = data.groups.reduce((sum, group) => sum + group.jobs.filter(isMoving).length, 0)
    const count = (word: string, value: number, warn: boolean): void => {
      const held = element('span', '', word + ' ')
      held.append(element('b', warn ? 'warn' : '', String(value)))
      tally.append(held)
    }
    count('In progress', moving, false)
    count('Agents', data.agentsTotal, false)
    count('Stuck', data.stuckTotal, data.stuckTotal > 0)
    count('Needs you', data.needsYou, data.needsYou > 0)
    count('Waits', data.waits, false)
    for (const session of data.sessions) {
      const row = element('div', 'who')
      const name = element('b', '', session.name)
      name.title = session.name
      row.append(name, element('span', '', session.doing || 'Idle'))
      if (session.agents > 0) row.append(element('span', 'agents', counted(session.agents, 'agent')))
      if (session.stuck) row.append(element('span', 'stuck', 'Stuck: ' + session.stuck))
      else if (session.next) row.append(element('span', 'next', 'Next: ' + session.next))
      box.append(row)
    }
    if (!data.sessions.length) box.append(element('p', 'empty', 'No session has written a status line yet.'))
  }

  const drawAhead = (data: RoadmapData): void => {
    const box = byId('ahead')
    box.textContent = ''
    data.groups.forEach((group, groupIndex) => {
      if (group.closedHow) return // on the map and timeline still; groupIndex keeps its hue the same there
      const open = group.jobs.filter(job => !job.closed), color = hue(group, groupIndex)
      const warning = group.dateState !== null && DATE_WARNINGS.includes(group.dateState) ? group.dateState : null
      const numbers = `${group.open} open, ${group.done} done`
      const item = element('li', 'row')
      // Focus: the whole name, and the open tasks in the picked line, which no longer take a stop each on the map.
      item.setAttribute('tabindex', '0')
      item.setAttribute('aria-label', [groupName(group), warning, group.due && `due ${group.due}`, numbers].filter(Boolean).join(', '))
      item.addEventListener('focus', () => {
        const picked = byId('picked')
        picked.textContent = ''
        picked.append(element('b', '', `${groupName(group)}: `),
          open.map(job => `j${job.id} ${job.title}`).join(', ') || 'nothing open')
      })
      item.style.setProperty('--c', color)
      const swatch = element('i', '')
      swatch.style.background = color
      const head = element('span', 'head')
      const name = element('span', 'name', groupName(group))
      name.title = groupName(group)
      head.append(name)
      if (group.due) head.append(element('span', 'due', `due ${group.due}`))
      if (warning) head.append(element('span', 'state', warning))
      const cells = element('div', 'cells')
      for (const job of open.slice(0, 120)) cells.append(element('b', isMoving(job) ? 'moving' : 'open'))
      item.append(swatch, head, element('span', 'num', numbers), cells)
      box.append(item)
    })
    if (!data.groups.some(group => !group.closedHow)) box.append(element('li', 'empty', 'Nothing ahead yet.'))
  }

  // At most two lines of 20 characters; whitespace of any kind breaks words, so a newline in a title draws as a space.
  const wrapTitle = (title: string): string[] => {
    const lines = ['']
    for (const word of title.split(/\s+/).filter(Boolean)) {
      const last = lines.length - 1, joined = (lines[last] + ' ' + word).trim()
      if (joined.length > 20 && lines[last] && last === 0) lines.push(word)
      else lines[last] = joined
    }
    return lines.map(line => shortened(line, 20))
  }

  const drawTimeline = (data: RoadmapData): void => {
    const box = byId('transit')
    box.textContent = ''
    if (!data.groups.length) {
      box.append(element('p', 'empty', 'No tasks yet.'))
      return
    }
    const STEP = 150, ROW = 92, TOP = 40, LEFT = 200, DONE = 4, OPEN = 3
    const nowX = LEFT + 40 + STEP * DONE
    const width = nowX + STEP * (OPEN + 1) + 40, height = TOP + data.groups.length * ROW + 10
    const svg = make('svg', { width, height, viewBox: `0 0 ${width} ${height}`, role: 'img',
      'aria-label': `Done and open tasks by ${PROJECT_WORD}` }, box)
    make('line', { x1: nowX, x2: nowX, y1: 22, y2: height, style: 'stroke:var(--accent);stroke-width:1.5' }, svg)
    svgText(svg, { x: nowX, y: 14, 'text-anchor': 'middle', 'font-size': 12, 'font-weight': 700, style: 'fill:var(--text)' }, 'TODAY')
    const stop = (x: number, y: number, job: RoadmapJob, color: string, past: boolean): void => {
      make('circle', past ? { cx: x, cy: y, r: 6, fill: color } : { cx: x, cy: y, r: 6, style: 'fill:var(--window)', stroke: color, 'stroke-width': 2.5 }, svg)
      wrapTitle(job.title).forEach((line, index, all) =>
        svgText(svg, { x, y: y - 14 - (all.length - 1 - index) * 13, 'text-anchor': 'middle', 'font-size': 11, style: 'fill:var(--text-dim)' }, line))
      svgText(svg, { x, y: y + 20, 'text-anchor': 'middle', 'font-size': 10, style: 'fill:var(--text-muted)' }, past ? job.closed ?? '' : job.stage)
    }
    data.groups.forEach((group, groupIndex) => {
      const y = TOP + ROW * groupIndex + 52, color = hue(group, groupIndex)
      const done = group.jobs.filter(job => job.closed).slice(-DONE), open = group.jobs.filter(job => !job.closed)
      const shown = open.slice(0, OPEN)
      svgText(svg, { x: 4, y: y + 4, 'font-size': 12, 'font-weight': 700, style: `fill:${color}` }, shortened(groupName(group), 24))
      if (done.length) make('line', { x1: nowX - STEP * done.length, x2: nowX, y1: y, y2: y, stroke: color, 'stroke-width': 4 }, svg)
      if (open.length) make('line', { x1: nowX, x2: nowX + STEP * shown.length, y1: y, y2: y, stroke: color, 'stroke-width': 4, 'stroke-dasharray': '1 8', 'stroke-linecap': 'round' }, svg)
      done.forEach((job, index) => stop(nowX - STEP * (done.length - index), y, job, color, true))
      shown.forEach((job, index) => stop(nowX + STEP * (index + 1) - 40, y, job, color, false))
      if (open.length > OPEN) svgText(svg, { x: nowX + STEP * OPEN + 10, y: y + 4, 'font-size': 12, style: `fill:${color}` }, `+${open.length - OPEN} more`)
    })
  }

  const drawDays = (data: RoadmapData): void => {
    byId('dayslabel').textContent = `Tasks finished each day, all ${PROJECT_WORD}s`
    const box = byId('weeks')
    box.textContent = ''
    const dates = Object.keys(data.days).filter(key => /^\d{4}-\d{2}-\d{2}$/.test(key)).sort()
    if (!dates.length) {
      byId('scale').textContent = 'Nothing finished yet.'
      return
    }
    const start = new Date(dates[0] + 'T00:00:00Z')
    start.setUTCDate(start.getUTCDate() - start.getUTCDay())
    const end = new Date(dates[dates.length - 1] + 'T00:00:00Z'), most = Math.max(...dates.map(key => data.days[key]))
    for (const day = new Date(start); day <= end; day.setUTCDate(day.getUTCDate() + 1)) {
      const key = day.toISOString().slice(0, 10), finished = data.days[key] || 0, cell = element('b', '')
      if (finished) {
        cell.style.background = huesNow()[0]
        cell.style.opacity = String(.25 + .75 * finished / most)
      }
      cell.title = `${key}: ${finished} finished`
      box.append(cell)
    }
    byId('scale').textContent = `${dates[0]} to ${dates[dates.length - 1]}. Busiest day: ${counted(most, 'task')}.`
  }

  const HEADING = /^#{1,6}\s+/
  const overviewLines = (overview: string | null): string[] =>
    (overview ?? '').replace(/^﻿/, '').split(/\r?\n/).map(line => line.trimEnd())

  // Local time: `generatedAt` is a UTC stamp; text no Date reads shows as it is.
  const localTime = (stamp: string): string => {
    const moment = new Date(stamp)
    if (Number.isNaN(moment.getTime())) return stamp
    const two = (value: number): string => String(value).padStart(2, '0')
    return `${moment.getFullYear()}-${two(moment.getMonth() + 1)}-${two(moment.getDate())} ${two(moment.getHours())}:${two(moment.getMinutes())}`
  }

  // j23: the page's theme, this browser's choice; redraws, since the data hues are chosen per theme.
  const THEME_KEY = 'cide-theme'
  const THEMES = [['cide', 'CIDE'], ['light', 'Light'], ['dark', 'Dark']]
  // j33: VS Code's choice, unless this browser picked another while that choice stood (`<picked> <VS Code's then>`).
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
    return known(window.__THEME__) ? window.__THEME__ as string : 'cide'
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
    byId('generated').textContent = `Generated ${localTime(data.generatedAt)}`
    byId('maplabel').textContent = `${capitalised(PROJECT_WORD)} map`
    byId('picked').textContent = `Each dot is a task, each slice a ${PROJECT_WORD}. Bright rings are open, dim dots are done. Select a dot to read it.`
    drawRadial(data)
    drawNow(data)
    drawAhead(data)
    drawTimeline(data)
    drawDays(data)
  }

  const showTheme = (name: string): void => {
    document.documentElement.dataset.theme = name
    if (window.__ROADMAP__) draw(window.__ROADMAP__)
  }
  const startTheme = savedTheme()
  document.documentElement.dataset.theme = startTheme
  byId('generated').after(themeSwitch(startTheme, name => {
    try {
      localStorage.setItem(THEME_KEY, `${name} ${window.__THEME__ ?? ''}`)
    } catch {
      // Storage refused: this page's life only.
    }
    showTheme(name)
  }))
  if (window.__ROADMAP__) draw(window.__ROADMAP__)
  else byId('summary').textContent = 'No data beside this page: run sessions.py roadmap.'
})()
