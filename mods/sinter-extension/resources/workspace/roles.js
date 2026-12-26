'use strict'

// Roles section (spec D5): every published role with its holder; per member with a Continue entry, Copy command (a
// member whose harness cannot hold a role: a muted line instead) and, when the role's note builds one, Copy prompt.
// Text nodes only. A click posts the role, member and action ids; the host
// builds the copied text from its own snapshot.
;(() => {
  const none = 'No roles to show. Publish the board to list them (sessions.py board --publish).'
  const cannot = 'this harness cannot hold a role yet'
  function element(tag, text, cls) {
    const node = document.createElement(tag)
    if (cls) node.className = cls
    if (text) node.textContent = text
    return node
  }
  const when = at => new Date(at).toISOString().slice(0, 16).replace('T', ' ') + ' UTC'
  // As workspaceRoles.ts: the chat's name now, else its label; the role's open jobs, '' for none or no count.
  const nameOf = m => m.chatName || m.label
  const jobsText = role => !role.openJobs ? ''
    : role.openJobs + ' open job' + (role.openJobs === 1 ? '' : 's') + (role.sharedWith?.length ? ', shared with ' + role.sharedWith.join(' and ') : '')
  function summary(role) {
    if (!role.holder && role.shownAs) return [role.shownAs, jobsText(role)].filter(Boolean).join(', ')
    if (role.state === 'vacant') return 'vacant'
    if (role.state === 'reserved') return role.reservedFor
      ? 'reserved for ' + (role.members.find(m => m.member === role.reservedFor)?.label || role.reservedFor) : 'reserved'
    const h = role.holder, held = h?.member ? role.members.find(m => m.member === h.member) : undefined, mode = held?.chat.mode
    return [h && (held?.chatName || h.label) + (h.harnessLabel ? ' (' + h.harnessLabel + ')' : ''), mode && 'chat ' + mode,
      role.since && 'since ' + when(role.since), role.state, jobsText(role)].filter(Boolean).join(', ')
  }

  // The age line ticks once a minute while the page is visible; hidden, gone or unloaded -> no timer.
  let timer, age
  function tick() {
    clearInterval(timer)
    timer = undefined
    if (!age || document.visibilityState === 'hidden') return
    const draw = () => {
      age.node.textContent = 'as of ' + Math.max(0, Math.floor((Date.now() - Date.parse(age.at)) / 60000)) + ' min ago'
    }
    draw()
    timer = setInterval(draw, 60000)
  }
  document.addEventListener('visibilitychange', tick)
  window.addEventListener('pagehide', () => clearInterval(timer))

  function button(text, title, disabled, send) {
    const node = element('button', text, 'role-action')
    node.disabled = disabled
    node.title = title
    node.onclick = () => { if (!node.disabled) send() }
    return node
  }
  function show(page, post) {
    const box = document.getElementById('roles-view')
    if (!box) return
    age = undefined
    if (!page || !Array.isArray(page.roles)) {
      tick()
      return box.replaceChildren(element('p', none, 'muted'))
    }
    const head = element('div', '', 'line'), stamp = element('span', '', 'muted')
    head.append(element('h2', 'Roles'), stamp)
    age = { node: stamp, at: page.at }
    tick()
    const prompts = Array.isArray(page.prompts) ? page.prompts : []
    const blocks = page.roles.map(role => {
      const block = element('div', '', 'role-choice')
      const title = element('p')
      title.append(element('span', role.role, 'role-tag'), element('span', summary(role)))
      block.append(title)
      for (const m of role.members) {
        if (!m.continue) continue
        if (m.continue === 'none') block.append(element('span', nameOf(m) + ' (' + m.chat.label + ')'), element('span', cannot, 'muted'))
        else block.append(element('span', 'Continue in ' + nameOf(m) + ' (' + m.chat.label + ')'),
          button('Copy command', page.blocked || "Copy the command for a terminal in this project's folder. Nothing is run.",
            !!page.blocked, () => post(role.role, m.member, 'command')))
        if (prompts.includes(role.role)) block.append(button('Copy prompt',
          "Copy this role's handoff prompt to paste in the chat. Nothing is sent.", false, () => post(role.role, m.member, 'prompt')))
        if (m.continue !== 'none') block.append(element('span', (m.standby ? 'standby, ' : '') + m.chat.mode, 'muted'))
      }
      return block
    })
    box.replaceChildren(head, ...blocks, ...(page.blocked ? [element('p', page.blocked, 'muted')] : []))
  }
  globalThis.SinterRoles = { show }
})()
