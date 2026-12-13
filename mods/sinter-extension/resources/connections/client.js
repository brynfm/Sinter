'use strict'

;(() => {
  const host = acquireVsCodeApi()
  const $ = id => document.getElementById(id)
  const services = { github: 'GitHub', drive: 'Google Drive', custom: 'Custom' }
  const tools = { pi: 'Pi', claude: 'Claude Code', codex: 'Codex', agy: 'Antigravity' }
  const access = { unknown: 'Unknown', configured: 'Configured', verified: 'Verified', unavailable: 'Unavailable' }
  const choices = Object.keys(services)
  const ids = Object.keys(tools)
  const expanded = new Set()
  let current
  let revision = -1
  let waiting = false

  const text = value => typeof value === 'string'
  function valid(data) {
    if (!text(data.project) || !choices.includes(data.selected) ||
        !Array.isArray(data.entries) || data.entries.length !== ids.length) return false
    const seen = new Set()
    for (const entry of data.entries) {
      if (!ids.includes(entry?.id) || seen.has(entry.id) ||
          ![entry.installed, entry.supported, entry.wanted].every(v => typeof v === 'boolean') ||
          ![entry.name, entry.scope, entry.notes].every(text) ||
          !Array.isArray(entry.steps) || !Array.from(entry.steps).every(text) ||
          !Object.keys(access).includes(entry.access)) return false
      seen.add(entry.id)
    }
    return true
  }

  function node(tag, cls, value) {
    const el = document.createElement(tag)
    if (cls) el.className = cls
    if (value) el.textContent = value
    return el
  }

  function action(label, id, run) {
    const button = node('button', '', label)
    button.id = id
    button.onclick = run
    return button
  }

  function announce(message) {
    $('notice').textContent = message
    $('notice').hidden = !message
  }

  // Only the host can confirm a preference change. Refresh stays available for recovery.
  function pending(message) {
    waiting = true
    $('matrix').setAttribute('aria-busy', 'true')
    for (const key of choices) $(key).setAttribute('aria-disabled', 'true')
    for (const id of ids) {
      $('want-' + id).setAttribute('aria-disabled', 'true')
      $('guide-' + id).setAttribute('aria-disabled', 'true')
    }
    announce(message)
  }

  function toolRow(entry, snapshot) {
    const { id, wanted } = entry
    const name = entry.name.trim() || tools[id]
    const article = node('article')
    const row = node('div', 'row')
    const tool = node('div', 'tool')
    const title = node('h2', '', name)
    title.id = 'tool-' + id
    article.setAttribute('aria-labelledby', title.id)
    tool.append(title, node('span', 'muted', entry.installed ? 'CLI detected' : 'Not detected'))
    const support = node('div', 'support', entry.supported ? 'MCP supported' : 'Check support')
    const status = node('div', 'status ' + entry.access)
    status.append(node('span', 'field', 'Access'), node('span', '', access[entry.access]))
    const toggle = action(wanted ? 'On list' : 'Add to list', 'want-' + id, () => {
      if (waiting || current !== snapshot) return
      pending('Updating the setup list…')
      host.postMessage({ kind: 'toggle', revision: snapshot.revision, tool: id })
    })
    toggle.className = 'want'
    toggle.setAttribute('aria-pressed', String(wanted))
    toggle.setAttribute('aria-describedby', 'plan')
    toggle.setAttribute('aria-label', toggle.textContent + ' · ' + name + ' · ' + services[snapshot.selected])
    toggle.title = wanted ? 'Remove from setup list' : 'Add to setup list'
    toggle.setAttribute('aria-description', toggle.title)

    const panel = node('div', 'details')
    panel.id = 'steps-' + id
    panel.setAttribute('role', 'region')
    panel.setAttribute('aria-label', 'Setup steps for ' + name)
    const button = action('Scope & steps', 'expand-' + id, () => {
      if (current !== snapshot) return
      if (expanded.has(id)) expanded.delete(id)
      else expanded.add(id)
      disclose()
    })
    button.className = 'disclose'
    button.setAttribute('aria-controls', panel.id)
    button.setAttribute('aria-label', 'Scope & steps for ' + name)
    function disclose() {
      panel.hidden = !expanded.has(id)
      button.setAttribute('aria-expanded', String(!panel.hidden))
    }
    disclose()
    row.append(tool, support, status, toggle, button)

    if (entry.notes.trim()) panel.append(node('p', '', entry.notes))
    const scope = node('p', 'scope')
    scope.append(node('strong', '', 'Scope'), node('span', '', entry.scope.trim() || 'Unknown'))
    panel.append(scope)
    const list = node('ol')
    for (const step of entry.steps) if (step.trim()) list.append(node('li', '', step))
    if (list.childElementCount) panel.append(list)
    else if (!entry.notes.trim()) panel.append(node('p', '', 'No setup steps supplied.'))
    const guide = action('Official guide', 'guide-' + id, () => {
      if (!waiting && current === snapshot) host.postMessage({ kind: 'guide', revision: snapshot.revision, tool: id })
    })
    guide.className = 'guide'
    guide.setAttribute('aria-label', 'Official guide for ' + name + ' (opens externally)')
    guide.title = 'Open the official guide in your browser'
    panel.append(guide)
    article.append(row, panel)
    return article
  }

  choices.forEach((service, i) => {
    const button = $(service)
    button.onclick = () => {
      if (!current || waiting || current.selected === service) return
      pending('Loading ' + services[service] + '…')
      host.postMessage({ kind: 'select', revision: current.revision, service })
    }
    // Browsing the choices never requests a change. Enter or Space activates one.
    button.onkeydown = e => {
      if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return
      const index = { ArrowLeft: i - 1, ArrowRight: i + 1, Home: 0, End: choices.length - 1 }[e.key]
      if (!Number.isInteger(index)) return
      e.preventDefault()
      $(choices[(index + choices.length) % choices.length]).focus()
    }
  })
  $('refresh').onclick = () => {
    if (!current) return
    pending('Refreshing project details…')
    host.postMessage({ kind: 'refresh', revision: current.revision })
  }

  function update(data) {
    if (data?.kind !== 'connections' || !Number.isSafeInteger(data.revision) || data.revision < revision || data.revision < 0) return
    revision = data.revision
    if (!valid(data)) {
      announce('Connection details unavailable. Reopen Connections to try again.')
      $('rows').replaceChildren()
      $('matrix').hidden = $('key').hidden = true
      for (const key of choices) {
        $(key).disabled = true
        $(key).removeAttribute('aria-pressed')
      }
      $('project').textContent = 'Current project'
      $('refresh').disabled = true
      current = undefined
      expanded.clear()
      return
    }
    const focus = $('rows').contains(document.activeElement) ? document.activeElement.id : ''
    if (current?.selected !== data.selected || current?.project !== data.project) expanded.clear()
    current = data
    waiting = false
    $('project').textContent = data.project || 'Current project'
    $('refresh').disabled = false
    for (const key of choices) {
      $(key).disabled = false
      $(key).removeAttribute('aria-disabled')
      $(key).setAttribute('aria-pressed', String(key === data.selected))
    }
    $('matrix').setAttribute('aria-label', services[data.selected] + ' tools')
    $('matrix').setAttribute('aria-busy', 'false')
    $('rows').replaceChildren(...data.entries.map(entry => toolRow(entry, data)))
    $('matrix').hidden = $('key').hidden = false
    announce('')
    if (focus) {
      const replacement = $(focus)
      const target = replacement?.closest('[hidden]') ? $(data.selected) : replacement
      target?.focus({ preventScroll: true })
    }
  }

  window.addEventListener('message', e => update(e.data))
  host.postMessage({ kind: 'ready' })
})()
