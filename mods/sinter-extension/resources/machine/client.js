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
    if (revision >= 0 && samples.length) host.postMessage({ kind: watching ? 'stop' : 'watch', revision })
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
