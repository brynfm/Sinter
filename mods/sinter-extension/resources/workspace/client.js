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
  let roleControls, controlView
  let reviewRevision = 0
  let board, folder, selected
  let local = false
  let owners, showOthers = false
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
    starter: 'M3 6h7l2 2h9v12H3z M9 14h6m-3-3v6',
    studio: 'M12 3a9 9 0 1 0 0 18c2 0 2-2 1-3.5S13 14 15 14h2c7 0 4-11-5-11z M6 11h1 M9 7h1 M14 7h1 M17 10h1',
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
  for (const kind of ['new', 'resume', 'refresh', 'terminal', 'board', 'gallery', 'connections', 'machine', 'starter', 'studio']) {
    $(kind).prepend(icon(kind))
    $(kind).onclick = () => {
      if (revision && !$(kind).disabled) host.postMessage({ kind, revision })
    }
  }

  const art = globalThis.SinterProjectArt
  let visualKey, savedImage, submitted, wait
  function imageStatus(text) {
    $('art-status').textContent = text
    $('art-status').hidden = !text
  }
  function toggleImages(show) {
    $('art-tools').hidden = !show
    $('project-mark').setAttribute('aria-expanded', String(show))
    if (show) $('image-add').focus()
    else $('project-mark').focus()
  }
  function saving(disabled) {
    $('image-add').disabled = disabled
    $('image-reset').disabled = disabled || !savedImage
  }
  function showImage(state) {
    const ok = !!art && typeof state?.revision === 'string' && /^[a-f0-9]{48}$/.test(state.revision)
    $('project-mark').hidden = $('studio').hidden = !ok
    if (!ok) {
      if (wait !== undefined) clearTimeout(wait)
      if (submitted !== undefined) imageStatus('The project changed. Try choosing the image again.')
      visualKey = savedImage = submitted = undefined
      $('art-tools').hidden = true
      $('project-art').removeAttribute?.('src')
      return
    }
    if (visualKey === state.revision) return
    visualKey = state.revision
    savedImage = typeof state.image === 'string' && state.image.length <= 218554 &&
      /^data:image\/png;base64,[A-Za-z0-9+/]+={0,2}$/.test(state.image) ? state.image : null
    $('project-art').setAttribute('src', savedImage || art.badge(folder, state.accent))
    if (submitted !== undefined) {
      clearTimeout(wait)
      const ok = submitted === savedImage
      imageStatus(ok ? (savedImage ? 'Project image saved here.' : 'Using the generated icon.') :
        'The project changed. Try choosing the image again.')
      submitted = undefined
    }
    saving(false)
  }
  function sendImage(key, image) {
    if (key !== visualKey || !key || submitted !== undefined) {
      saving(false)
      return imageStatus('The project changed. Try choosing the image again.')
    }
    saving(true)
    submitted = image
    host.postMessage({ kind: 'image', revision: key, image })
    wait = setTimeout(() => {
      if (key === visualKey && submitted !== undefined) {
        submitted = undefined
        saving(false)
        imageStatus('Could not confirm the change. Refresh to check the image.')
      }
    }, 5000)
  }
  $('project-mark').onclick = () => toggleImages($('art-tools').hidden)
  $('image-close').onclick = () => toggleImages(false)
  $('image-add').onclick = () => $('image-input').click()
  $('image-reset').onclick = () => sendImage(visualKey, null)
  $('image-input').onchange = async event => {
    const file = event.target.files?.[0]
    event.target.value = ''
    const key = visualKey
    if (!file || !key || submitted !== undefined) return
    saving(true)
    imageStatus('Preparing a small square image…')
    try { sendImage(key, await art.thumbnail(file)) }
    catch {
      saving(false)
      imageStatus('Choose a still PNG or JPEG up to 4 MiB, 8192 pixels per side and 16 megapixels.')
    }
  }

  // A handoff is a reference to work, separate from chat identity and job ownership.
  const roleList = $('brief-list'), sheet = $('brief-sheet')
  let surface = '', hasNotes = false, priorText, priorRoles, priorSlug
  function area(where) {
    surface = hasNotes ? where : ''
    $('handoffs').hidden = surface !== 'roles'
    $('work-view').hidden = !!surface && surface !== 'work'
    $('terminal-view').hidden = !!surface && surface !== 'terminals'
    for (const key of ['roles','work','terminals']) {
      $('show-' + key).setAttribute('aria-pressed', String(key === surface))
    }
    if (surface !== 'roles') $('brief-notice').hidden = true
    else $('brief-notice').hidden = !$('brief-notice').textContent
  }
  for (const key of ['roles','work','terminals']) $('show-' + key).onclick = () => area(key)
  function showNative(tool) {
    if (!$('go-' + tool).hidden) host.postMessage({ kind: 'nativeView', tool, revision })
  }
  $('go-claude').onclick = () => showNative('claude')
  roleList.onkeydown = e => {
    const items = [...roleList.children], i = items.indexOf(e.target)
    const target = { ArrowUp: i-1, ArrowDown: i+1, Home: 0, End: items.length - 1 }[e.key]
    if (i < 0 || !Number.isInteger(target)) return
    e.preventDefault()
    items[Math.max(0,Math.min(target,items.length-1))].focus()
  }

  // Deliberately display plain text. Neither file links nor requests become executable markup.
  function briefContent(note) {
    const container = $('brief-text')
    container.replaceChildren()
    if (!note) {
      const steps = [
        'Choose a role to see its latest handoff and links to open work.',
        'Copy the short prompt. It points to one local note and leaves ownership alone.',
        'Open your chat tool, check the project, then paste into the original chat or a new one.'
      ]
      steps.forEach((line, i) => {
        const row = element('p', '', 'step')
        row.append(element('b', String(i+1)), element('span', line))
        container.append(row)
      })
      return
    }
    const paragraphs = note.replace(/^(#{1,4} .*)$/gm, '\n\n$1\n\n')
    for (const part of paragraphs.split(/\n[ \t]*\n/)) {
      const block = part.trim()
      if (!block) continue
      const section = /^#{1,4} /.test(block)
      const displayText = block.replace(/^#{1,4} /,'').replace(/^- /gm,'• ')
      container.append(element(section ? 'h3' : 'p', displayText, block.startsWith('# ') ? 'caption' : ''))
    }
  }

  function showHandoffs(data, changedFolder) {
    const value = data.handoffs
    const entries = value?.entries || []
    const selected = entries.find(item => item.slug === value?.active?.slug)
    const active = selected && value.active
    const first = !hasNotes || changedFolder
    hasNotes = !!entries.length
    $('resume-nav').hidden = !hasNotes && !value?.apps.claude
    $('destinations').hidden = !hasNotes
    $('go-claude').hidden = !value?.apps.claude
    const empty = !hasNotes && data.select === 'handoffs' && value
    $('brief-notice').textContent = value?.notice || (empty
      ? 'No local role handoffs in this folder. Use your chat tool to find an existing chat, or refresh after adding notes.'
      : '')
    const count = entries.length
    $('brief-count').textContent = count + (count === 1 ? ' role' : ' roles')
    $('show-terminals').textContent = 'Terminals' + (data.terminals.length ? ' · ' + data.terminals.length : '')
    let next = first || !surface ? 'roles' : surface
    if (data.select === 'handoffs') next = 'roles'
    else if (data.select) next = 'work'
    area(next)
    if (!hasNotes) $('brief-notice').hidden = !$('brief-notice').textContent
    const signature = JSON.stringify(entries)
    if (signature !== priorRoles || changedFolder) {
      priorRoles = signature
      roleList.replaceChildren(...entries.map(item => {
        const button = element('button', item.label)
        button.append(icon('arrow'))
        button.onclick = () => {
          if (data.revision <= revision && [...roleList.children].includes(button))
            host.postMessage({ kind: 'readBrief', slug: item.slug, revision })
        }
        return button
      }))
    }
    entries.forEach((row, i) => roleList.children[i].setAttribute('aria-pressed',String(row.slug === active?.slug)))
    $('brief-title').textContent = selected?.label || 'Continue a role'
    $('copy-brief').disabled = !active
    $('copy-brief').hidden = !active
    $('copy-brief').onclick = () => {
      if (active && data.revision === revision) host.postMessage({kind:'copyBrief', slug:active.slug, revision})
    }
    $('brief-explain').textContent = active
      ? 'Copy the prompt. Open your chat tool, confirm the project and paste into the right chat.'
      : 'Bring the last checks, decisions and next step into the chat you choose.'
    if (active?.text !== priorText || active?.slug !== priorSlug || changedFolder || !hasNotes || first) {
      priorText = active?.text
      priorSlug = active?.slug
      if (hasNotes) briefContent(priorText)
      else $('brief-text').replaceChildren()
      sheet.scrollTop = 0
    }
    const readAt = board && new Date(board.at).toISOString().slice(0, 16).replace('T', ' ') + ' UTC'
    const requests = board?.needs.length || 0
    $('brief-source').textContent = !hasNotes ? '' : local && board
      ? 'Local jobs · ' + board.jobs.length + ' open · ' + requests + (requests === 1 ? ' request' : ' requests') + ' · Read ' + readAt
      : board ? 'Saved board · Published ' + readAt + ' · No live job links'
      : 'No job data available. Refresh to check again.'
    const mentioned = new Set(active?.text.match(/\bj[1-9]\d{0,7}\b/g) || [])
    const jobs = local && board ? board.jobs.filter(job=>mentioned.has(job.ref)) : []
    $('brief-jobs').hidden = !jobs.length
    $('brief-jobs').replaceChildren()
    if (jobs.length) {
      $('brief-jobs').append(element('span','Open jobs mentioned','muted'))
      for (const job of jobs.slice(0,8)) {
        const item = element('button',job.ref)
        item.title = job.title
        item.onclick = () => {
          if (data.revision !== revision || !local || !board?.jobs.includes(job)) return
          area('work')
          resetTrail()
          selectRow(job)
        }
        $('brief-jobs').append(item)
      }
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
    $('starter').disabled = false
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

  const nameOf = row => owners?.[row.key]?.label || labels.get(row.key) || row.title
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

  // Linked items can belong to a different section. Only use the host's exact links.
  function attribution(row, inDetail = false) {
    if (!row.ref) return row.source
    const job = row.ref.startsWith('j')
    const target = rows.get(job ? owner(row) : requester(row))
    if (target && inDetail) return '' // Already shown as a link under Owner or Requested by.
    if (target) return (job ? 'Owner · ' : 'From ') + nameOf(target)
    return [job ? 'No owner link' : 'No sender link', row.source].filter(Boolean).join(' · ')
  }

  function item(row, linked) {
    const button = element('button', '', linked ? 'linked' : 'item')
    const line = element('span', '', 'identity')
    if (row.ref) line.append(element('span', row.ref, 'ref'))
    line.append(element('bdi', nameOf(row)))
    if (!linked) button.tabIndex = -1
    const meta = element('span', owners?.[row.key]?.summary ||
      [attribution(row), row.state].filter(Boolean).join(' · '), 'muted')
    const text = element('span', '', 'row-text')
    text.append(line, meta)
    button.append(text, icon('arrow'))
    button.onclick = () => {
      if (rows.get(row.key) !== row) return
      if (linked) {
        trail.push({ section, selected, showOthers, query: input.value, scroll: results.scrollTop })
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
      showOthers = last.showOthers
      input.value = last.query
      browse()
      results.scrollTop = last.scroll
    }
    $('snapshot').classList.remove('reading')
    ;(selection || input).focus()
  }

  const policies = {
    manual: ['Manual', 'The owner confirms each handoff.'],
    suggest: ['Suggest', 'Suggestions wait for owner confirmation.'],
    automatic: ['Automatic', 'Only approved sessions can take over after the current writer hands off.']
  }

  // The host supplies a separate verified projection for this revision. Never infer a
  // binding from the saved board, terminal labels, job links or the tool name.
  function bindingFor(key) {
    const map = roleControls?.byRow
    if (roleControls?.version !== 1 || !map || !Object.hasOwn(map, key)) return
    const b = map[key]
    if (!b || typeof b.policy !== 'string' || !Object.hasOwn(policies, b.policy) ||
        typeof b.canChangePolicy !== 'boolean' || typeof b.canHandoff !== 'boolean' ||
        !Array.isArray(b.alternatives) || b.alternatives.length > 8) return
    const keys = new Set()
    const names = new Set()
    const plain = (s, max) => typeof s === 'string' && s.length <= max && s.trim() && !/[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/u.test(s)
    for (const session of [b.active, ...b.alternatives]) {
      if (session?.kind !== 'session' || typeof session.key !== 'string' ||
          !/^v[a-z0-9]{12,32}$/.test(session.key) || !plain(session.label, 80)) return
      const name = session.label.normalize('NFKC').trim().toLowerCase().replace(/\s+/gu, ' ')
      if (keys.has(session.key) || names.has(name)) return
      keys.add(session.key)
      names.add(name)
    }
    if (b.alternatives.some(s => !plain(s.reason, 160) || typeof s.approved !== 'boolean')) return
    if (b.suggested !== undefined && (b.policy !== 'suggest' || !b.alternatives.some(s => s.key === b.suggested))) return
    if (b.policy === 'automatic' && !b.alternatives.some(s => s.approved)) return
    return b
  }

  function roleControl(row) {
    const binding = bindingFor(row.key)
    if (!binding) return element('p', 'Role control unavailable. A saved record alone cannot verify the active session.', 'role-note muted')
    const view = element('section', '', 'role-control')
    controlView = view
    const version = 1
    const at = revision
    const buttons = []
    function review(text, intent, label = text) {
      const button = element('button', text, 'role-action')
      button.setAttribute('aria-label', label)
      button.disabled = reviewRevision === at
      buttons.push(button)
      button.onclick = () => {
        if (view !== controlView || revision !== at || reviewRevision === at) return
        reviewRevision = at
        for (const action of buttons) action.disabled = true
        host.postMessage({ ...intent, version, revision: at, row: row.key })
      }
      return button
    }

    const heading = element('h4', 'Role control')
    heading.id = 'control-title'
    view.setAttribute('aria-labelledby', heading.id)
    const active = element('div', '', 'role-active')
    active.append(element('span', 'Active session', 'muted'), element('strong', binding.active.label))
    view.append(heading, active, element('p', 'One session holds the role. Temporary helpers stay separate.', 'muted'))

    const [name, help] = policies[binding.policy]
    const policy = element(binding.canChangePolicy ? 'details' : 'div', '', 'policy')
    const summary = element(binding.canChangePolicy ? 'summary' : 'div')
    summary.append(element('strong', 'Policy · ' + name), element('span', help, 'muted'))
    policy.append(summary)
    if (binding.canChangePolicy) {
      policy.append(element('p', 'The owner confirms policy changes in VS Code.', 'muted'))
      const approved = binding.alternatives.filter(s => s.approved).map(s => s.label)
      for (const [key, [title, note]] of Object.entries(policies)) {
        if (key === binding.policy || (key === 'automatic' && !approved.length)) continue
        const choice = element('div', '', 'role-choice')
        const description = element('div', note)
        if (key === 'automatic') description.append(element('p', 'Approved · ' + approved.join(', '), 'muted'))
        description.id = 'policy-' + key
        const action = review('Review ' + title, { kind: 'rolePolicy', policy: key })
        action.setAttribute('aria-describedby', description.id)
        choice.append(description, action)
        policy.append(choice)
      }
    }
    view.append(policy)
    const alternatives = binding.alternatives
    const more = element('details', '', 'more-sessions')
    const fold = binding.suggested ? alternatives.length - 1 : Math.max(0, alternatives.length - 2)
    more.append(element('summary', 'Other sessions (' + fold + ')'))
    for (const [index, session] of alternatives.entries()) {
      const choice = element('div', '', 'role-choice')
      const info = element('div')
      const tag = binding.policy === 'automatic' ? (session.approved ? 'Approved' : 'Outside list')
        : session.key === binding.suggested ? 'Suggested' : 'Alternative'
      const reason = element('p', session.reason, 'muted')
      reason.id = 'session-reason-' + index
      info.append(element('span', tag, 'role-tag'), element('bdi', session.label), reason)
      choice.append(info)
      if (binding.policy !== 'automatic' && binding.canHandoff) {
        const action = review('Review handoff', { kind: 'roleHandoff', target: session.key }, 'Review handoff to ' + session.label)
        action.setAttribute('aria-describedby', reason.id)
        choice.append(action)
      }
      const show = binding.suggested ? session.key === binding.suggested : index < 2
      if (show) view.append(choice)
      else more.append(choice)
    }
    if (fold) view.append(more)
    return view
  }

  // Requests are answered in the asking chat, never here. The host opens it from the row key alone.
  function chatButton(target) {
    const button = element('button', 'Open ' + nameOf(target) + "'s chat", 'chat-action')
    button.onclick = () => {
      if (rows.get(target.key) === target) host.postMessage({ kind: 'chat', revision, key: target.key })
    }
    return button
  }

  function inspect(read) {
    controlView = undefined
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
    const role = !local && section === 'sessions'
    const caption = role ? 'Project role' : [row.ref, attribution(row, true), row.state].filter(Boolean).join(' · ')
    const kicker = element('span', caption, 'kicker')
    if (role) kicker.prepend(icon('sessions'))
    top.append(button, kicker)
    const title = element('h3', nameOf(row))
    title.id = 'detail-title'
    detail.setAttribute('aria-labelledby', title.id)
    detail.append(top, title)
    if (role) {
      const facts = element('dl', '', 'role-facts')
      for (const [label, value] of [['Saved tool', row.source], ['Saved state', row.state]]) {
        if (!value) continue
        const pair = element('div')
        pair.append(element('dt', label), element('dd', value))
        facts.append(pair)
      }
      detail.append(facts)
    }
    if (owners?.[row.key]) {
      const help = owners[row.key].work ? 'This is a stored owner. A live chat is not confirmed.' :
        'No open jobs, requests or unread notes are linked to this record.'
      detail.append(element('p', help + ' Resuming a chat leaves ownership unchanged.', 'description'))
    }
    if (row.detail) detail.append(element('p', row.detail, 'description'))
    if (section === 'needs') {
      const asker = rows.get(requester(row))
      const where = asker ? 'Answer in ' + nameOf(asker) + "'s chat." : 'Answer in the chat that asked.'
      detail.append(element('p', where + ' Nothing is answered on this page.', 'description'))
      if (asker) detail.append(chatButton(asker))
    }
    if (role) detail.append(roleControl(row))
    for (const [label, group] of related(row)) {
      if (!group.length) continue
      if (section === 'sessions' && label === 'Requests') detail.append(chatButton(row))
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
    const other = owners ? board.sessions.filter(row => owners[row.key]?.work === false) : []
    const filtering = section === 'sessions' && other.length > 0
    const hide = filtering && !query && !showOthers
    $('other').hidden = !filtering || !!query
    $('other').textContent = (showOthers ? 'Hide ' : 'Show ') + other.length +
      (other.length === 1 ? ' other record' : ' other records')
    $('other').setAttribute('aria-pressed', String(showOthers))
    for (const key of Object.keys(sections)) {
      $(key).setAttribute('aria-pressed', String(section === key))
      const shown = key === 'sessions' && !showOthers && !(filtering && query) ? board.sessions.length - other.length : board[key].length
      $(key).querySelector('span').textContent = key === 'needs' ? board.open : shown
    }
    input.placeholder = 'Filter ' + sections[section]
    const items = filtering ? [...board.sessions.filter(row => owners[row.key]?.work !== false), ...other] : board[section]
    visible = items.filter(r => !(hide && owners[r.key]?.work === false) && (!query ||
      [nameOf(r), r.source, r.state, r.ref, r.detail, owners?.[r.key]?.summary || '', attribution(r)]
        .some(s => s.toLowerCase().includes(query))))
    if (!visible.some(r => r.key === selected)) selected = visible[0]?.key
    results.replaceChildren(...visible.map(row => item(row, false)))
    if (!visible.length) results.append(element('p', query ? 'No matches.' :
      hide ? 'No owners with visible work. Show other records to see all owners.' : 'No saved items here.', 'empty'))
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
    if (owners?.[row.key]?.work === false) showOthers = true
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
  $('other').onclick = () => {
    if (!owners || section !== 'sessions' || input.value.trim()) return
    resetTrail()
    showOthers = !showOthers
    browse()
    results.scrollTop = 0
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
    if ($('work-view').hidden || !board || e.altKey || e.ctrlKey || e.metaKey || e.isComposing) return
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
    // Only packaged base IDs can opt into a finish. An explicit standard base suppresses the editor skin.
    const root = document.documentElement
    if (data.finish === 'lightside' || data.finish === 'darkside') root.setAttribute('data-theme', data.finish)
    else if (data.finish) root.setAttribute('data-theme', 'standard')
    else root.removeAttribute('data-theme')
    controlView = undefined
    roleControls = data.roleControls
    const changedFolder = folder !== data.folder
    const changed = changedFolder || local !== !!data.status?.live
    folder = data.folder
    board = data.status?.board
    local = !!data.status?.live
    owners = local ? data.status.owners : undefined
    if (changed || !board) showOthers = false
    $('heading').textContent = local ? 'Local database' : 'Saved board'
    $('switch').hidden = !data.status?.toggle
    $('switch').textContent = local ? 'View saved board' : 'View local jobs'
    sections.sessions = local ? 'owners' : 'roles'
    $('role-label').textContent = local ? 'Owners' : 'Roles'
    $('request-label').textContent = local ? 'Requests' : 'Needs you'
    $('notice').hidden = !data.status?.unavailable
    // The host's fixed sentence (same as the view message), as text; an older host sends none.
    const notice = data.status?.notice
    $('notice').textContent = !data.status?.unavailable ? '' : typeof notice === 'string' && notice && notice.length <= 200 ? notice :
      'Local database unavailable. Refresh to retry. Check the project link if this continues.'
    $('hint').textContent = local ? 'Owners show recorded work. Handoffs do not reassign jobs.' :
      'Roles can span chats and tools. Matching names stay separate.'
    age()
    $('project').textContent = folder || board?.name || 'Workspace'
    if (Object.hasOwn(data, 'art')) showImage(data.art)
    $('error').hidden = !data.error
    $('error').textContent = data.error || ''
    showHandoffs(data, changedFolder)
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
    if (!owners) labelSessions(board.sessions)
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
