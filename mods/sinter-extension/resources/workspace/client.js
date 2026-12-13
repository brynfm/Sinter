'use strict'

;(() => {
  const host = acquireVsCodeApi()
  const $ = id => document.getElementById(id)
  const sections = { sessions: 'roles', jobs: 'jobs', needs: 'requests' }
  const tools = { pi: 'Pi', claude: 'Claude Code', codex: 'Codex', agy: 'Antigravity' }
  const narrow = matchMedia('(max-width: 699px)')
  const input = $('query')
  const results = $('results')
  const detail = $('detail')
  let revision = 0
  let board, folder, selected
  let local = false
  let revealRevision = 0
  let section = 'sessions'
  let trail = []
  let visible = []
  let selection
  const rows = new Map()
  const labels = new Map()

  function element(tag, text, cls) {
    const node = document.createElement(tag)
    if (cls) node.className = cls
    if (text) node.textContent = text
    return node
  }

  // Only these fixed paths are used. Display text never enters markup or commands.
  const paths = {
    gallery: 'M3 4h18v16H3z M3 17l5-5 4 4 4-6 5 7 M8 8h1',
    connections: 'M9 3v5m6-5v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4',
    machine: 'M2 4h20v14H2z M8 21h8 M12 18v3 M5 12h3l2-5 4 8 2-4h3',
    board: 'M3 4h18v16H3z M14 4v16',
    terminal: 'M3 4h18v16H3z M6 9l3 3-3 3 M12 15h5',
    refresh: 'M20 10a8 8 0 1 0-1 7 M20 4v6h-6',
    new: 'M12 4v16 M4 12h16',
    resume: 'M4 10a8 8 0 1 1 1 7 M4 4v6h6 M12 8v5l3 2',
    search: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0 M15 15l6 6',
    arrow: 'M9 6l6 6-6 6',
    back: 'M10 5l-7 7 7 7 M3 12h18',
    sessions: 'M14 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M3 20v-1a5 5 0 0 1 5-5h4a5 5 0 0 1 5 5v1 M17 5a4 4 0 0 1 0 6 M19 14q3 1 3 6',
    jobs: 'M9 5h11 M9 12h11 M9 19h11 M3 5h1 M3 12h1 M3 19h1',
    needs: 'M21 11a9 8 0 0 1-9 8l-3-.3L4 21l1-5a9 8 0 1 1 16-5 M12 7v5 M12 15v.1'
  }
  function icon(name) {
    const ns = 'http://www.w3.org/2000/svg'
    const svg = document.createElementNS(ns, 'svg')
    const path = document.createElementNS(ns, 'path')
    svg.setAttribute('viewBox', '0 0 24 24')
    svg.setAttribute('aria-hidden', 'true')
    path.setAttribute('d', paths[name])
    svg.append(path)
    return svg
  }
  input.before(icon('search'))
  for (const kind of ['new', 'resume', 'refresh', 'terminal', 'board', 'gallery', 'connections', 'machine']) {
    $(kind).prepend(icon(kind))
    $(kind).onclick = () => {
      if (revision && !$(kind).disabled) host.postMessage({ kind, revision })
    }
  }

  function terminals(data) {
    const { status } = data
    const open = $('terminals')
    const active = open.contains(document.activeElement)
    const scroll = open.scrollLeft
    const buttons = data.terminals.map(t => {
      const button = element('button')
      button.append(icon('terminal'), element('bdi', t.label || t.name))
      if (t.name && !t.label.startsWith(t.name)) button.append(element('bdi', t.name, 'muted'))
      if (t.active) button.setAttribute('aria-current', 'true')
      button.title = 'Focus ' + [t.name, t.label].filter(Boolean).join(' · ')
      button.onclick = () => {
        if (data.revision === revision && Number.isSafeInteger(t.id))
          host.postMessage({ kind: 'focus', revision, id: t.id })
      }
      return button
    })
    open.replaceChildren(...buttons)
    open.hidden = !buttons.length
    open.scrollLeft = scroll
    const names = Object.keys(tools).filter(k => status?.tools[k])
    $('new').disabled = !names.length
    $('resume').disabled = !names.some(k => status.resume.includes(k))
    $('board').disabled = status?.published === false
    $('gallery').disabled = false
    $('machine').disabled = false
    $('connections').disabled = !status
    $('refresh').disabled = false
    $('terminal').disabled = !board
    $('tools').textContent = !status ? 'Tool availability unknown.' : names.length
      ? (buttons.length ? 'Available' : 'No terminals open') + ' · ' + names.map(k => tools[k]).join(' · ')
      : 'No chat tools available.'
    if (active) (buttons[data.terminals.findIndex(t => t.active)] || buttons[0] || $('refresh')).focus()
  }

  // Number duplicate titles in the Explorer's stable key order, reserving literal names.
  function labelSessions(sessions) {
    const normal = s => s.normalize('NFKC').trim().toLowerCase().replace(/\s+/gu, ' ')
    const used = new Set(sessions.map(s => normal(s.title)))
    const groups = new Map()
    for (const s of sessions) {
      const id = normal(s.title)
      if (!groups.has(id)) groups.set(id, [])
      groups.get(id).push(s)
    }
    for (const group of groups.values()) {
      if (group.length < 2) continue
      group.sort((a, b) => a.key < b.key ? -1 : a.key > b.key ? 1 : 0)
      group.forEach((s, i) => {
        const base = s.title + ' (' + (i + 1) + ' of ' + group.length + ')'
        let label = base
        for (let n = 1; used.has(normal(label)); n++) label = n + '. ' + base
        labels.set(s.key, label)
        used.add(normal(label))
      })
    }
  }

  const nameOf = row => labels.get(row.key) || row.title
  const owner = job => board.jobOwners[job.key]
  const requester = need => need.key.slice(0, need.key.lastIndexOf(':'))
  const blocked = need => board.requestJobs[need.key]

  // The requesting session and a blocked job's owner can be different.
  function related(row) {
    if (section === 'sessions') return [
      ['Requests', board.needs.filter(n => requester(n) === row.key)],
      ['Open jobs', board.jobs.filter(j => owner(j) === row.key)]
    ]
    if (section === 'jobs') return [
      ['Owner', [rows.get(owner(row))].filter(Boolean)],
      ['Requests', board.needs.filter(n => blocked(n) === row.key)]
    ]
    return [
      ['Requested by', [rows.get(requester(row))].filter(Boolean)],
      ['Blocks', [rows.get(blocked(row))].filter(Boolean)]
    ]
  }

  function item(row, linked) {
    const button = element('button', '', linked ? 'linked' : 'item')
    const line = element('span', '', 'identity')
    if (row.ref) line.append(element('span', row.ref, 'ref'))
    line.append(element('bdi', nameOf(row)))
    if (!linked) button.tabIndex = -1
    const meta = element('span', [row.source, row.state].filter(Boolean).join(' · '), 'muted')
    const text = element('span', '', 'row-text')
    text.append(line, meta)
    button.append(text, icon('arrow'))
    button.onclick = () => {
      if (rows.get(row.key) !== row) return
      if (linked) {
        trail.push({ section, selected, query: input.value, scroll: results.scrollTop })
        if (trail.length > 32) trail.shift()
        selectRow(row)
      } else {
        selected = row.key
        inspect(true)
      }
    }
    return button
  }

  function back() {
    const last = trail.pop()
    if (last) {
      section = last.section
      selected = last.selected
      input.value = last.query
      browse()
      results.scrollTop = last.scroll
    }
    $('snapshot').classList.remove('reading')
    ;(selection || input).focus()
  }

  function inspect(read) {
    if (selection) {
      selection.removeAttribute('aria-current')
      selection.tabIndex = -1
    }
    const index = visible.findIndex(row => row.key === selected)
    selection = results.children[index]
    const row = visible[index]
    detail.replaceChildren()
    detail.hidden = !row
    if (!row) {
      $('snapshot').classList.remove('reading')
      return
    }
    selection.setAttribute('aria-current', 'true')
    selection.tabIndex = 0
    const top = element('div', '', 'detail-head')
    const button = element('button', trail.length ? 'Back' : 'Results', trail.length ? 'back' : 'back mobile')
    button.prepend(icon('back'))
    button.onclick = back
    top.append(button, element('span', [row.ref, row.source, row.state].filter(Boolean).join(' · '), 'kicker'))
    const title = element('h3', nameOf(row))
    title.id = 'detail-title'
    detail.setAttribute('aria-labelledby', title.id)
    detail.append(top, title)
    if (row.detail) detail.append(element('p', row.detail, 'description'))
    for (const [label, group] of related(row)) {
      if (!group.length) continue
      detail.append(element('h4', label))
      for (const target of group) detail.append(item(target, true))
    }
    if (read) {
      $('snapshot').classList.add('reading')
      detail.scrollTop = 0
      detail.focus()
    }
  }

  function browse() {
    const query = input.value.trim().toLowerCase()
    for (const key of Object.keys(sections)) {
      $(key).setAttribute('aria-pressed', String(section === key))
      $(key).querySelector('span').textContent = key === 'needs' ? board.open : board[key].length
    }
    input.placeholder = 'Filter ' + sections[section]
    const items = board[section]
    visible = items.filter(r => !query || [nameOf(r), r.source, r.state, r.ref, r.detail].some(s => s.toLowerCase().includes(query)))
    if (!visible.some(r => r.key === selected)) selected = visible[0]?.key
    results.replaceChildren(...visible.map(row => item(row, false)))
    if (!visible.length) results.append(element('p', query ? 'No matches.' : 'No saved items here.', 'empty'))
    const counts = []
    if (query) counts.push(visible.length + ' of ' + items.length + ' shown')
    if (section === 'needs' && board.open !== items.length) {
      counts.push(board.open + ' open at publication · ' + items.length + ' listed')
    }
    $('matches').textContent = counts.join(' · ')
    inspect(false)
  }

  function selectRow(row) {
    section = Object.keys(sections).find(key => board[key].includes(row))
    input.value = ''
    selected = row.key
    browse()
    selection.scrollIntoView({ block: 'nearest' })
    inspect(true)
  }

  function resetTrail() {
    trail = []
    $('snapshot').classList.remove('reading')
  }
  for (const key of Object.keys(sections)) {
    $(key).prepend(icon(key))
    $(key).onclick = () => {
      resetTrail()
      if (section !== key) {
        selected = undefined
        input.value = ''
        section = key
      }
      browse()
      results.scrollTop = 0
    }
  }
  input.oninput = () => {
    resetTrail()
    browse()
    results.scrollTop = 0
  }
  input.onkeydown = e => {
    if (!selection || !['ArrowDown', 'Enter'].includes(e.key)) return
    e.preventDefault()
    if (e.key === 'Enter') inspect(true)
    else selection.focus()
  }
  results.onkeydown = e => {
    const index = visible.findIndex((_, i) => results.children[i] === e.target)
    if (index < 0) return
    const next = { ArrowUp: index - 1, ArrowDown: index + 1, Home: 0, End: visible.length - 1 }[e.key]
    if (!Number.isInteger(next)) return
    e.preventDefault()
    const row = visible[Math.max(0, Math.min(next, visible.length - 1))]
    selected = row.key
    inspect(false)
    selection.focus()
    detail.scrollTop = 0
  }
  document.addEventListener('keydown', e => {
    if (!board || e.altKey || e.ctrlKey || e.metaKey || e.isComposing) return
    if (e.key === 'Escape' && (trail.length || detail.contains(e.target) || (narrow.matches && $('snapshot').classList.contains('reading')))) {
      e.preventDefault()
      back()
    } else if (e.key === '/' && e.target !== input) {
      e.preventDefault()
      resetTrail()
      input.focus()
      input.select()
    }
  })

  // Only the publication age changes between snapshots. Never poll a board or a terminal.
  function age() {
    const hours = board ? Math.floor((Date.now() - Date.parse(board.at)) / 3600000) : 0
    const days = Math.floor(hours / 24)
    const parts = []
    if (days > 0) parts.push(days + 'd')
    if (hours % 24 > 0) parts.push((hours % 24) + 'h')
    const label = parts.length ? parts.join(' ') + ' ago' : ''
    const node = $('age')
    if (node.textContent !== label) node.textContent = label
    node.hidden = !label
  }
  setInterval(age, 60000)

  $('switch').onclick = () => {
    if (!$('switch').hidden && revision) host.postMessage({ kind: 'switch', revision })
  }

  function update(data) {
    if (data?.kind !== 'state' || !Number.isSafeInteger(data.revision) || data.revision < 1 || data.revision < revision) return
    const focusList = results.contains(document.activeElement)
    const focusDetail = detail.contains(document.activeElement)
    const scroll = results.scrollTop
    const offset = detail.scrollTop
    revision = data.revision
    const changed = folder !== data.folder || local !== !!data.status?.live
    folder = data.folder
    board = data.status?.board
    local = !!data.status?.live
    $('heading').textContent = local ? 'Local database' : 'Saved board'
    $('switch').hidden = !data.status?.toggle
    $('switch').textContent = local ? 'View saved board' : 'View local jobs'
    sections.sessions = local ? 'owners' : 'roles'
    $('role-label').textContent = local ? 'Owners' : 'Roles'
    $('request-label').textContent = local ? 'Requests' : 'Needs you'
    $('notice').hidden = !data.status?.unavailable
    $('notice').textContent = !data.status?.unavailable ? '' :
      'Local database unavailable. Refresh to retry. Check the project link if this continues.'
    $('hint').textContent = local ? 'Stored owners can be offline. Requests are counted individually.' :
      'Different chats can share a role name.'
    age()
    $('project').textContent = folder || board?.name || 'Workspace'
    $('error').hidden = !data.error
    $('error').textContent = data.error || ''
    terminals(data)
    rows.clear()
    labels.clear()
    $('snapshot').hidden = !board
    $('empty').hidden = !!board
    if (changed || !board) {
      resetTrail()
      section = local ? 'jobs' : 'sessions'
      input.value = ''
      selected = undefined
    }
    if (!board) {
      $('matches').textContent = ''
      for (const key of Object.keys(sections)) $(key).querySelector('span').textContent = ''
      $('published').textContent = data.status ? 'No saved board' : 'Unavailable'
      $('empty').textContent = data.status ? 'Saved roles, jobs and requests will appear here after publication.' : 'Refresh to check this workspace again.'
      results.replaceChildren()
      detail.replaceChildren()
      visible = []
      selection = undefined
      return
    }
    const stamp = new Date(board.at).toISOString().slice(0, 16).replace('T', ' ')
    $('published').textContent = (local ? 'Read ' : 'Published ') + stamp + ' UTC'
    for (const key of Object.keys(sections)) for (const row of board[key]) rows.set(row.key, row)
    labelSessions(board.sessions)
    $('needs').classList.toggle('attention', board.open > 0 || board.needs.length > 0)
    // Each explicit Explorer reveal carries a fresh revision, even for the same row.
    if (revision > revealRevision && rows.has(data.select)) {
      revealRevision = revision
      resetTrail()
      selectRow(rows.get(data.select))
      return
    }
    if (!rows.has(selected)) resetTrail()
    browse()
    if (changed) return
    results.scrollTop = scroll
    detail.scrollTop = offset
    if (focusList) (selection || input).focus({ preventScroll: true })
    if (focusDetail) (selection ? detail : input).focus({ preventScroll: true })
  }
  window.addEventListener('message', e => update(e.data))
  host.postMessage({ kind: 'ready' })
})()
