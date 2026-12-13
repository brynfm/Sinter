'use strict'

;(() => {
  const host = acquireVsCodeApi()
  const $ = id => document.getElementById(id)
  const cursor = $('cursor')
  let revision = -1
  let samples = []
  let metric = 'cpu'
  let warming = false
  let watching = false
  let marker, bars
  const int = (x, min, max) => Number.isSafeInteger(x) && x >= min && x <= max

  function valid(data) {
    if (data.remaining !== undefined && !int(data.remaining, 1, 40)) return false
    if (typeof data.warming !== 'boolean' || !Array.isArray(data.samples) || data.samples.length > 60) return false
    let last = 0
    for (const row of data.samples) {
      if (!row || Object.keys(row).length !== 4 || !int(row.t, last + 1, 253402300799)) return false
      if (row.cpu !== null && !(Number.isFinite(row.cpu) && row.cpu >= 0 && row.cpu <= 100)) return false
      if (!(row.totalMiB === null && row.freeMiB === null) &&
          !(int(row.totalMiB, 1, 1 << 30) && int(row.freeMiB, 0, row.totalMiB))) return false
      last = row.t
    }
    return !data.warming || data.samples.at(-1)?.cpu === null
  }

  const time = t => new Date(t * 1000).toISOString().slice(0, 19).replace('T', ' ') + ' UTC'
  const memory = n => n < 1024 ? n + ' MiB' : Number((n / 1024).toFixed(1)) + ' GiB'
  const percent = n => n === 0 ? '0%' : n < 0.1 ? '<0.1%' : Number(n.toFixed(1)) + '%'
  const cpu = row => row.cpu !== null ? percent(row.cpu) :
    warming && row === samples.at(-1) ? 'Warming up' : 'Unavailable'
  const ram = row => row.freeMiB === null ? 'Unavailable' : memory(row.freeMiB)
  const value = row => metric === 'cpu' ? row.cpu : row.freeMiB

  const capacity = $('capacity')
  const vendors = { nvidia: 'NVIDIA', amd: 'AMD', intel: 'Intel', apple: 'Apple', other: 'Other' }
  const fields = ['ramMiB', 'freeMiB', 'commitFreeMiB', 'diskMiB', 'diskFreeMiB', 'memory', 'capacityMiB', 'gpus', 'fit']
  const exact = (x, keys) => x !== null && typeof x === 'object' && !Array.isArray(x) &&
    Object.keys(x).length === keys.length && keys.every(k => Object.hasOwn(x, k))
  const pair = (total, free) => (total === null || int(total, 1, 2 ** 40)) &&
    (free === null || (total !== null && int(free, 0, total)))

  function validCapacity(c) {
    if (!exact(c, fields) || c.fit !== 'unmeasured' || !pair(c.ramMiB, c.freeMiB) ||
        !pair(c.diskMiB, c.diskFreeMiB) || !(c.commitFreeMiB === null || int(c.commitFreeMiB, 0, 2 ** 40))) return false
    if (!['unknown', 'unified', 'dedicated'].includes(c.memory) || !pair(c.capacityMiB, null) ||
        (c.memory === 'unknown') !== (c.capacityMiB === null) ||
        (c.memory === 'unified' && c.capacityMiB !== c.ramMiB)) return false
    if (c.gpus === null) return c.memory !== 'dedicated'
    if (!Array.isArray(c.gpus) || c.gpus.length > 16) return false
    for (const card of c.gpus) {
      if (!exact(card, ['vendor', 'totalMiB', 'freeMiB']) || typeof card.vendor !== 'string' ||
          !Object.hasOwn(vendors, card.vendor) || !pair(card.totalMiB, card.freeMiB)) return false
    }
    if (c.memory === 'dedicated') {
      const cards = c.gpus.filter(card => card.vendor === 'nvidia')
      const pool = cards.length ? cards : c.gpus
      if (!pool.length || pool.some(card => card.totalMiB === null) ||
          Math.max(...pool.map(card => card.totalMiB)) !== c.capacityMiB) return false
    }
    return true
  }

  const amount = (total, free) => total === null ? 'Unknown' : free === null
    ? memory(total) + ' total' : memory(free) + ' free of ' + memory(total)

  function fact(group, label, value) {
    const term = document.createElement('dt')
    const description = document.createElement('dd')
    term.textContent = label
    description.textContent = value
    $(group).append(term, description)
  }

  // Keep the one-time snapshot separate from the history and its timestamps.
  let snapshotStatus = 'Check memory, graphics and system disk space once.'
  function snapshot(c) {
    $('system').replaceChildren()
    $('graphics').replaceChildren()
    $('capacity-result').hidden = !validCapacity(c)
    if ($('capacity-result').hidden) {
      snapshotStatus = 'Hardware snapshot unavailable. Try again.'
      return
    }
    snapshotStatus = 'Model fit is unmeasured. Check again to update these figures.'
    fact('system', 'Physical RAM', amount(c.ramMiB, c.freeMiB))
    if (c.commitFreeMiB !== null) fact('system', 'Windows commit', memory(c.commitFreeMiB) + ' available')
    fact('system', 'System disk', amount(c.diskMiB, c.diskFreeMiB))
    if (c.memory === 'unified') fact('graphics', 'Unified memory', memory(c.capacityMiB) + ' shared RAM')
    else if (c.memory === 'dedicated') fact('graphics', 'GPU capacity', memory(c.capacityMiB) + ' dedicated')
    else fact('graphics', 'Graphics memory', 'Unknown')
    if (!c.gpus?.length) fact('graphics', 'GPUs', c.gpus === null ? 'Unknown' : 'None reported')
    else for (const card of c.gpus)
      fact('graphics', vendors[card.vendor] + ' GPU', amount(card.totalMiB, card.freeMiB))
  }

  function rect(cls, x, y, w, h) {
    const r = document.createElementNS('http://www.w3.org/2000/svg', 'rect')
    for (const [key, n] of Object.entries({ x, y, width: w, height: h })) r.setAttribute(key, String(n))
    r.setAttribute('class', cls)
    $('bars').append(r)
    return r
  }

  function inspect() {
    const index = Number(cursor.value)
    const row = samples[index]
    if (!row || $('plot').hidden) return
    bars.forEach((bar, i) => bar.classList.toggle('selected', i === index))
    marker.setAttribute('x', String((index + .5) * 1000 / samples.length - 4))
    const stamp = time(row.t)
    const load = 'CPU ' + cpu(row)
    const free = row.freeMiB === null ? 'RAM unavailable' : ram(row) + ' available of ' + memory(row.totalMiB)
    $('when').textContent = stamp
    $('load').textContent = load
    $('available').textContent = free
    cursor.setAttribute('aria-valuetext', [stamp, load, free].join(', '))
  }

  function chart() {
    const processor = metric === 'cpu'
    const n = samples.length
    $('cpu').setAttribute('aria-pressed', String(processor))
    $('ram').setAttribute('aria-pressed', String(!processor))
    $('title').textContent = processor ? 'CPU use' : 'Available RAM'
    const first = time(samples[0].t)
    const last = time(samples[n - 1].t)
    const windowText = first.slice(0, 10) === last.slice(0, 10)
      ? first.slice(11, 19) + '–' + last.slice(11)
      : first.slice(0, 10) + '–' + last.slice(0, 10) + ' UTC'
    $('count').textContent = n === 1 ? '1 reading' : n + ' readings · ' + windowText
    const validRows = samples.filter(row => value(row) !== null)
    $('bars').replaceChildren()
    $('plot').hidden = n < 2 || !validRows.length
    if ($('plot').hidden) {
      $('hint').textContent = n < 2 ? 'Refresh for another reading to compare.' : 'No readings for this metric yet.'
      return
    }
    $('hint').textContent = 'One column per reading, even when times vary. Select a column or use the arrow keys.' +
      (validRows.length < n ? ' Dashes mark missing values.' : '')
    const max = processor ? 100 : Math.max(...validRows.map(row => row.totalMiB))
    $('high').textContent = processor ? '100%' : memory(max)
    $('low').textContent = '0'
    const step = 1000 / n
    const width = Math.min(64, step * .76)
    for (const y of [1, 48, 95, 142, 189]) {
      const line = document.createElementNS('http://www.w3.org/2000/svg', 'path')
      line.setAttribute('class', 'grid')
      line.setAttribute('d', 'M0 ' + y + 'H1000')
      $('bars').append(line)
    }
    bars = samples.map((row, i) => {
      const x = (i + .5) * step
      const reading = value(row)
      if (reading === null) return rect('missing', x - width / 3, 167, width * 2 / 3, 3)
      const h = reading === 0 ? 0 : Math.max(1, reading / max * 188)
      return rect('sample', x - width / 2, 189 - h, width, h)
    })
    marker = rect('marker', 0, 193, 8, 7)
    inspect()
  }

  function update(data) {
    if (data?.kind !== 'machine' || !Number.isSafeInteger(data.revision) || data.revision <= revision) return
    revision = data.revision
    const ok = valid(data)
    // Preserve an older reading while inspecting it. Follow the latest by default.
    const selected = Number(cursor.value)
    const held = selected < samples.length - 1 ? samples[selected]?.t : undefined
    samples = ok ? data.samples : []
    warming = ok && data.warming
    const last = samples.at(-1)
    watching = !!last && data.remaining !== undefined
    if (data.remaining === undefined && Object.hasOwn(data, 'capacity')) snapshot(data.capacity)
    capacity.disabled = revision < 1 || data.remaining !== undefined
    const status = watching ? 'Stop watching to check hardware.' +
      ($('capacity-result').hidden ? '' : ' The snapshot stays fixed. Model fit is unmeasured.') : snapshotStatus
    if ($('capacity-status').textContent !== status) $('capacity-status').textContent = status
    $('watch').textContent = watching ? 'Stop watching' : 'Watch 10 min'
    $('watch').setAttribute('aria-pressed', String(watching))
    $('watch').disabled = !last
    $('refresh').disabled = watching
    $('metrics').hidden = $('history').hidden = !last
    if (!last) {
      $('stamp').textContent = ok ? 'No readings yet. Refresh to try again.' : 'Reading unavailable. Refresh to try again.'
      $('bars').replaceChildren()
      for (const id of ['cpu-value', 'ram-value', 'cpu-note', 'ram-note', 'when', 'load', 'available', 'count']) $(id).textContent = ''
      cursor.setAttribute('aria-valuetext', '')
      marker = bars = undefined
      return
    }
    $('stamp').textContent = (watching ? 'Watching every 15 seconds · ' : 'Last reading · ') + time(last.t)
    $('cpu-value').textContent = cpu(last)
    $('cpu-value').classList.toggle('note', last.cpu === null)
    $('cpu-note').textContent = warming ? 'Refresh in a moment' : 'System-wide'
    $('ram-value').textContent = ram(last)
    $('ram-value').classList.toggle('note', last.freeMiB === null)
    $('ram-note').textContent = last.totalMiB === null ? 'Physical memory' : memory(last.totalMiB) + ' total'
    cursor.max = String(samples.length - 1)
    const index = samples.findIndex(row => row.t === held)
    cursor.value = index < 0 ? cursor.max : String(index)
    chart()
  }

  for (const key of ['cpu', 'ram']) $(key).onclick = () => { metric = key; chart() }
  cursor.oninput = inspect
  // Select the nearest bar, including at the edges. Keep native range keyboard controls.
  function point(event) {
    const bounds = cursor.getBoundingClientRect()
    cursor.value = String(Math.floor(samples.length * (event.clientX - bounds.left) / bounds.width))
    inspect()
  }
  cursor.onpointerdown = e => {
    if (e.button !== 0) return
    e.preventDefault()
    cursor.focus()
    cursor.setPointerCapture(e.pointerId)
    point(e)
  }
  cursor.onpointermove = e => { if (cursor.hasPointerCapture(e.pointerId)) point(e) }
  $('watch').onclick = () => {
    if (revision >= 0 && samples.length) {
      capacity.disabled = true
      host.postMessage({ kind: watching ? 'stop' : 'watch', revision })
    }
  }
  capacity.onclick = () => {
    if (capacity.disabled || watching || revision < 1) return
    capacity.disabled = true
    $('capacity-status').textContent = 'Checking hardware…'
    host.postMessage({ kind: 'capacity', revision })
  }
  $('refresh').onclick = () => {
    if (watching) return
    if (revision >= 0) host.postMessage({ kind: 'refresh', revision })
    else host.postMessage({ kind: 'ready' })
  }
  window.addEventListener('message', e => update(e.data))
  $('refresh').disabled = false
  host.postMessage({ kind: 'ready' })
})()
