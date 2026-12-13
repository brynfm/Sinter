'use strict'

;(() => {
  const registry = JSON.parse(decodeURIComponent(document.querySelector('meta[name="sinter-palette"]').content))
  const host = typeof acquireVsCodeApi === 'function' ? acquireVsCodeApi() : null
  const $ = id => document.getElementById(id)
  const entries = Object.entries
  const keys = Object.keys
  const roles = keys(registry.roles)
  const bases = keys(registry.themes)
  const groups = [
    ['Essentials', 'ground chrome strong text muted accent onfill'],
    ['Status', 'amber red green violet teal'],
    ['Task marks', 'active complete queued urgent'],
    ['Surfaces', 'raised hover select line outline ghost disabled'],
    ['Chart and tints', 'plot ring pendingwash attentionwash'],
    ['Bright colours', 'accentbright amberbright redbright greenbright violetbright tealbright']
  ]
  const labels = {
    ground:'Background',chrome:'Side panel',strong:'Heading',text:'Text',muted:'Secondary',accent:'Accent',onfill:'Button text',
    amber:'Question',red:'Error',green:'Success',violet:'Violet',teal:'Teal',active:'In progress',complete:'Complete',queued:'Queued',
    urgent:'Urgent',raised:'Raised',hover:'Hover',select:'Selection',line:'Divider',outline:'Outline',ghost:'Faint mark',
    disabled:'Disabled',plot:'Chart',ring:'Rings',pendingwash:'Pending tint',attentionwash:'Urgent tint'
  }
  for (const r of roles) if (r.endsWith('bright')) labels[r] = 'Bright ' + r.slice(0, -6)
  const palette = base => Object.fromEntries(roles.map(k => [k, registry.roles[k][base]]))
  const builtins = new Map(bases.map(base => [base, Object.freeze({
    base, id: base, name: registry.themes[base].label, colors: Object.freeze(palette(base))
  })]))
  const clone = t => ({ ...t, colors:{...t.colors} })
  const saved = new Map()
  const drafts = new Map()
  const controls = new Map()
  const original = new Map()
  // Keep incomplete hex edits separate from the last colour safe to paint.
  const incomplete = new Map()
  let current = 'sinter', active = '', follow = false, revision = null, pending = null
  const hex = /^#[0-9a-fA-F]{6}$/
  const nameOK = s => typeof s === 'string' && /^[A-Za-z0-9][A-Za-z0-9 -]{0,39}$/.test(s) && s === s.trim()
  const exact = (v, fields) => v && typeof v === 'object' && !Array.isArray(v) &&
    keys(v).length === fields.length && fields.every(k => Object.hasOwn(v, k))
  const valid = t => exact(t, ['version','id','name','base','colors']) && t.version === 1 &&
    typeof t.id === 'string' && /^custom-[a-f0-9]{16}$/.test(t.id) && nameOK(t.name) &&
    bases.includes(t.base) && exact(t.colors, roles) && roles.every(k => typeof t.colors[k] === 'string' && hex.test(t.colors[k]))
  const nameKey = s => s.trim().toLowerCase().replace(/ +/g,' ')
  const theme = () => builtins.get(current) || drafts.get(current)
  const reserved = new Set(Array.from(builtins.values()).flatMap(t => t.id === 'sinter'
    ? [nameKey(t.name)] : [nameKey(t.name), nameKey('Sinter ' + t.name)]))
  const taken = (s, except) => reserved.has(nameKey(s)) || [saved, drafts].some(map =>
    Array.from(map.values()).some(t => t.id !== except && nameKey(t.name) === nameKey(s)))
  function node(tag, text, cls) {
    const el = document.createElement(tag)
    if (text) el.textContent = text
    if (cls) el.className = cls
    return el
  }
  const say = text => { $('notice').textContent = text }
  const rgb = color => [1,3,5].map(i => parseInt(color.slice(i,i+2),16))
  function luminance(color) {
    return rgb(color).reduce((sum,v,i) => {
      const s = v/255
      return sum + [.2126,.7152,.0722][i] * (s <= .04045 ? s/12.92 : ((s+.055)/1.055)**2.4)
    }, .05)
  }
  const pairs = []
  function pair(foregrounds, backgrounds, limit = 4.5) {
    for (const a of foregrounds.split(' ')) for (const b of backgrounds.split(' ')) pairs.push([a,b,limit])
  }
  pair('strong text muted','ground chrome raised hover select onfill')
  pair('accent amber green violet teal red','ground chrome raised')
  pair('onfill','accent accentbright amber red')
  pair('active complete queued urgent','ground chrome plot',3)
  pair('amber text strong muted','pendingwash attentionwash')
  pair('accent','onfill')
  pair('strong','plot')
  pair('disabled','chrome')
  function contrast(colors) {
    const lum = Object.fromEntries(roles.map(k => [k,luminance(colors[k])]))
    return pairs.map(([a,b,limit]) => {
      const ratio = Math.max(lum[a],lum[b]) / Math.min(lum[a],lum[b])
      return {a,b,ratio,limit,pass:ratio>=limit}
    })
  }
  function paint(t) {
    const preview = $('preview')
    const {base, colors} = t
    preview.dataset.theme = base
    for (const [token, spec] of entries(registry.page)) {
      const value = spec[base] || spec
      const color = typeof value === 'string' ? colors[value] : 'rgba(' + rgb(colors[value.role]).join(', ') + ', ' + value.alpha + ')'
      preview.style.setProperty(token, color)
    }
    for (const [token, role] of entries(registry.editor)) {
      $('workspace').style.setProperty(token, colors[role])
    }
    preview.style.setProperty('--font', registry.type.stacks[registry.type.body[base]])
    preview.style.setProperty('--bold', registry.type.bold[base])
  }
  function checks(t, editable) {
    const all = contrast(t.colors)
    const failed = all.filter(pair => !pair.pass).sort((x,y) => x.ratio - y.ratio)
    $('fix').hidden = !editable || !failed.length
    $('result').className = failed.length ? 'warning' : 'pass'
    $('result').textContent = failed.length ? failed.length + ' below target' : all.length + ' pairs pass'
    const list = $('checks')
    list.replaceChildren()
    const show = failed.length ? failed.slice(0,3) : [all[6], all.find(p => p.a === 'onfill'), all.find(p => p.a === 'active')]
    for (const {a,b,ratio,pass} of show) {
      const row = node('div', null, 'ratio')
      const example = node('span', a === 'active' || a === 'complete' || a === 'queued' || a === 'urgent' ? '●' : 'Aa')
      example.setAttribute('aria-hidden','true')
      example.style.color = t.colors[a]
      example.style.backgroundColor = t.colors[b]
      const name = node(!pass && editable ? 'button' : 'span', labels[a] + ' on ' + labels[b].toLowerCase())
      if (!pass && editable) name.onclick = () => {
        const field = controls.get(a).field
        field.closest('details').open = true
        field.focus()
        field.select()
      }
      row.append(example, name, node('b', (Math.floor(ratio*100)/100).toFixed(2) + ' ∶ 1'))
      list.append(row)
    }
    return !failed.length
  }
  function options() {
    const copies = $('copies')
    const first = node('option', drafts.size ? 'Choose a copy' : 'No copies yet')
    first.value = ''
    first.disabled = true
    copies.replaceChildren(first)
    for (const t of drafts.values()) {
      const suffix = dirty(t) ? ' · Unsaved' : !follow && active === t.id ? ' · Active' : ''
      const opt = node('option', (t.name || 'Untitled') + suffix)
      opt.value = t.id
      copies.append(opt)
    }
    copies.value = drafts.has(current) ? current : ''
    copies.disabled = !drafts.size || !!pending
  }
  const same = (a,b) => !!b && a.name === b.name && a.base === b.base && roles.every(k => a.colors[k] === b.colors[k])
  const dirty = t => incomplete.has(t.id) || !same(t, saved.get(t.id))
  function refresh() {
    const t = theme(), edit = drafts.has(current)
    paint(t)
    const pass = checks(t, edit)
    const badName = !edit ? '' : !nameOK(t.name) ? 'Use 1–40 letters, digits, spaces or hyphens. Start with a letter or digit.' :
      taken(t.name, current) ? 'Choose a different name.' : ''
    const unfinished = incomplete.has(current)
    $('name-note').textContent = badName || (unfinished ? 'Complete each colour with # and six hexadecimal digits.' : '')
    $('name').setAttribute('aria-invalid', String(!!badName))
    const changed = edit && dirty(t)
    const locked = !host || revision === null || !!pending
    const ready = edit && !badName && !unfinished && pass && !pending
    $('use').hidden = changed
    $('use').disabled = locked || changed || (!follow && active === current) || (edit && !ready)
    $('save').hidden = !changed
    $('save').disabled = locked || !changed || !ready || !valid(t)
    $('follow').setAttribute('aria-pressed',String(follow))
    $('follow').disabled = locked || follow
    $('remove').hidden = !saved.has(current) || changed
    $('remove').disabled = locked || $('remove').hidden
    $('export').disabled = !ready
    $('reset').disabled = !edit || !!pending || (!unfinished && same(t, original.get(current)))
    $('copy').disabled = !!pending || unfinished
    $('blank').disabled = $('import').disabled = !!pending
    $('name').disabled = !!pending
    $('groups').disabled = !edit || !!pending
    for (const btn of $('library').children) {
      btn.setAttribute('aria-pressed', String(btn.value === current))
      btn.disabled = !!pending
    }
    options()
  }
  function choose(id) {
    if (pending || (!builtins.has(id) && !drafts.has(id))) return
    current = id
    const t = theme(), edit = drafts.has(id)
    $('edit-title').textContent = edit ? 'Edit palette' : t.name
    $('base').textContent = edit ? 'Based on ' + builtins.get(t.base).name : 'Built-in'
    $('rename').hidden = !edit
    $('locked').hidden = edit
    $('name').value = t.name
    for (const [k,{field,picker}] of controls) {
      picker.value = t.colors[k]
      field.value = incomplete.get(id)?.get(k) ?? t.colors[k]
      flag(field)
    }
    say('')
    refresh()
  }
  function flag(field) {
    const ok = hex.test(field.value)
    field.setAttribute('aria-invalid',String(!ok))
    field.setCustomValidity(ok ? '' : 'Enter # and six hexadecimal digits.')
    return ok
  }
  function add(base, colors, name) {
    if (drafts.size >= 32) return say('This collection has reached 32 copies.')
    const bytes = crypto.getRandomValues(new Uint8Array(8))
    const id = 'custom-' + Array.from(bytes,n=>n.toString(16).padStart(2,'0')).join('')
    const stem = name.slice(0,34).trim()
    for (let i=2; taken(name); i++) name = stem + ' ' + i
    const t = {version:1, id, name, base, colors:{...colors}}
    drafts.set(id,t)
    original.set(id,clone(t))
    choose(id)
    $('name').focus()
    $('name').select()
  }
  function build() {
    for (const [base,t] of builtins) {
      const btn = node('button')
      btn.value = base
      const sample = node('span',null,'sample')
      sample.style.backgroundColor = t.colors.chrome
      for (const k of ['strong','accent','complete','queued','urgent']) {
        const chip = node('i')
        chip.style.backgroundColor = t.colors[k]
        sample.append(chip)
      }
      btn.append(sample,node('span',t.name))
      btn.onclick = () => choose(base)
      $('library').append(btn)
    }
    for (const [title,fields] of groups) {
      const panel = node('details')
      panel.open = !controls.size
      panel.append(node('summary', title))
      for (const k of fields.split(' ')) {
        const row = node('div',null,'swatch')
        const picker = node('input'), field = node('input'), label = node('label',labels[k])
        picker.type = 'color'
        picker.id = 'picker-' + k
        picker.setAttribute('aria-label', 'Choose ' + labels[k].toLowerCase())
        field.id = 'value-' + k
        label.htmlFor = field.id
        field.spellcheck = false
        field.autocomplete = 'off'
        field.maxLength = 7
        field.setAttribute('aria-describedby','color-help')
        picker.oninput = () => { field.value = picker.value; field.oninput() }
        field.oninput = () => {
          if (!drafts.has(current) || pending) return
          say('')
          if (flag(field)) {
            theme().colors[k] = picker.value = field.value.toLowerCase()
            const fields = incomplete.get(current)
            fields?.delete(k)
            if (!fields?.size) incomplete.delete(current)
          } else {
            if (!incomplete.has(current)) incomplete.set(current,new Map())
            incomplete.get(current).set(k,field.value)
          }
          refresh()
        }
        controls.set(k,{field,picker})
        row.append(picker,label,field)
        panel.append(row)
      }
      $('groups').append(panel)
    }
    for (const btn of $('views').children) btn.onclick = () => {
      for (const item of $('views').children) {
        item.setAttribute('aria-pressed',String(item===btn))
        $(item.getAttribute('aria-controls')).hidden = item!==btn
      }
    }
  }
  function receive({data}) {
    const sent = pending
    function restoreFocus() {
      if (!sent) return
      const button = $(sent.kind)
      if (document.activeElement !== document.body && document.activeElement !== button) return
      if (sent.kind === 'remove' && !saved.has(sent.id)) {
        ($('copies').disabled ? $('copy') : $('copies')).focus()
      } else if (!button.disabled && !button.hidden) button.focus()
      else $('active').focus()
    }
    function problem() {
      const loading = revision === null
      pending = null
      refresh()
      if (loading) $('active').textContent = 'Project theme unavailable'
      say(loading ? 'Could not load project themes.' : 'Could not update the project theme. Your edits are still here.')
      restoreFocus()
    }
    if (data?.kind === 'cancel' && pending) {
      pending = null
      refresh()
      say('')
      restoreFocus()
      return
    }
    if (data?.kind === 'error') return problem()
    if (data?.kind !== 'state') return
    const {themes, active: next, revision: rev, follow: following} = data
    if (typeof rev !== 'string' || !rev || typeof following !== 'boolean' ||
        !Array.isArray(themes) || themes.length > 32 || !themes.every(valid)) return problem()
    const incoming = new Map(themes.map(t => [t.id,t]))
    const names = [...reserved, ...themes.map(t => nameKey(t.name))]
    const applied = builtins.get(next) || incoming.get(next)
    if (new Set(names).size !== names.length || incoming.size !== themes.length ||
        (!applied && !(following && next === ''))) return problem()
    // A declined removal can return the unchanged state, including its revision.
    if (!pending && rev === revision && next === active && follow === following) return
    const first = revision === null
    const accepted = sent?.kind === 'save' && same(sent.theme, incoming.get(sent.theme.id))
    const tracking = current === active && !pending && (!drafts.has(current) || !dirty(theme()))
    pending = null
    revision = rev
    active = next
    follow = following
    $('active').textContent = follow ? 'Following editor' + (applied ? ' · ' + applied.name : '') : 'Project theme · ' + applied.name
    for (const [id,t] of drafts) {
      if (!dirty(t) || (accepted && id === sent.theme.id)) {
        drafts.delete(id)
        original.delete(id)
      }
    }
    saved.clear()
    for (const [id,t] of incoming) {
      saved.set(id,clone(t))
      original.set(id,clone(t))
      if (!drafts.has(id)) drafts.set(id,clone(t))
    }
    const showActive = (first && !drafts.has(current)) || tracking || (sent?.kind === 'follow' && follow) ||
      (!drafts.has(current) && !builtins.has(current))
    choose(showActive ? active || 'sinter' : current)
    if (sent?.kind === 'save') say(accepted ? 'Theme saved.' : 'The collection changed. Review your edits before saving again.')
    if (sent?.kind === 'remove' && !incoming.has(sent.id)) say('Copy deleted.')
    restoreFocus()
  }
  $('copies').onchange = e => choose(e.target.value)
  function jump(id) {
    $(id).focus({preventScroll:true})
    $(id).scrollIntoView({block:'start'})
  }
  $('show-palette').onclick = () => jump('edit-title')
  $('show-preview').onclick = () => jump('preview-title')
  $('fix').onclick = () => $('checks').querySelector('button')?.focus()
  $('copy').onclick = () => {
    const t = theme()
    add(t.base,t.colors,(nameOK(t.name) ? t.name.slice(0,34).trim() : 'Theme') + ' copy')
  }
  $('blank').onclick = () => {
    const neutral = palette('light')
    for (const k of roles) {
      const [r,g,b] = rgb(neutral[k])
      const grey = Math.round(.21*r+.72*g+.07*b).toString(16).padStart(2,'0')
      neutral[k] = '#' + grey.repeat(3)
    }
    add('light',neutral,'Untitled')
  }
  $('name').oninput = e => {
    if (drafts.has(current) && !pending) {
      theme().name = e.target.value
      say('')
      refresh()
    }
  }
  $('reset').onclick = () => {
    if (pending || !drafts.has(current)) return
    incomplete.delete(current)
    drafts.set(current,clone(original.get(current)))
    choose(current)
    say('Edits reset.')
  }
  function request(kind) {
    if (!host || revision === null || pending || $(kind).hidden || $(kind).disabled) return
    const message = {kind,revision}
    if (kind === 'save') {
      const t = theme()
      if (!drafts.has(current) || !dirty(t) || incomplete.has(current) || !valid(t) ||
          taken(t.name,current) || contrast(t.colors).some(p => !p.pass)) return
      message.theme = clone(t)
    } else if (kind !== 'follow') {
      if (!builtins.has(current) && (!saved.has(current) || dirty(theme()))) return
      if (kind === 'remove' && !saved.has(current)) return
      message.id = current
    }
    pending = message
    refresh()
    say(kind === 'remove' ? '' : 'Updating project theme…')
    host.postMessage(message)
  }
  for (const kind of ['save','use','follow','remove']) $(kind).onclick = () => request(kind)

  // Imported values are data only. No arbitrary strings become styles or file names.
  const dialog = $('transfer')
  function transfer(importing) {
    if (pending || (!importing && $('export').disabled)) return
    $('dialog-title').textContent = importing ? 'Import theme' : 'Export theme'
    $('file-help').textContent = importing ? 'Paste a Sinter palette. Import creates a new copy.' : 'Copy this JSON to keep or share your palette.'
    $('file-error').textContent = ''
    $('json').readOnly = !importing
    $('json').value = importing ? '' : JSON.stringify(theme(),null,2)
    $('load').hidden = !importing
    dialog.showModal()
    $('json').focus()
    $('json').select()
  }
  $('close').onclick = () => dialog.close()
  $('import').onclick = () => transfer(true)
  $('export').onclick = () => transfer(false)
  $('load').onclick = () => {
    const text = $('json').value
    try {
      // Neither keys nor values admit a colon or escapes, so this also rejects duplicate keys.
      if (text.length>4096 || /[^\x09\x0a\x0d\x20-\x7e]|\\/.test(text) || text.split(':').length !== roles.length+6) throw Error()
      const t = JSON.parse(text)
      if (!valid(t)) throw Error()
      dialog.close()
      add(t.base,t.colors,t.name)
    } catch {
      $('file-error').textContent = 'Use a version 1 Sinter palette with a valid name and all 33 colours. Limit 4 KiB.'
    }
  }
  build()
  choose(current)
  if (host) {
    window.addEventListener('message',receive)
    host.postMessage({kind:'ready'})
  }
})()
