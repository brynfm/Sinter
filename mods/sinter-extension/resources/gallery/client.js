'use strict'

;(() => {
  const host = acquireVsCodeApi()
  const $ = id => document.getElementById(id)
  const stage = $('stage')
  const footer = document.querySelector('footer')
  const views = ['compare', 'before', 'after']
  let generation = 0
  let panes = []
  let view = 0
  let actual = false
  let position = [0.5, 0.5]

  // The host owns file selection, size bounds and binary checks. Restrict the
  // renderer to the two base64 raster formats, even when the CSP allows data:.
  function valid(file) {
    if (typeof file?.label !== 'string' || typeof file.src !== 'string') return false
    const png = 'data:image/png;base64,'
    const jpeg = 'data:image/jpeg;base64,'
    const prefix = file.src.startsWith(png + 'iVBORw0KGgo') ? png :
      file.src.startsWith(jpeg + '/9j/') ? jpeg : null
    if (!prefix) return false
    const payload = file.src.slice(prefix.length)
    return payload.length % 4 === 0 && /^[A-Za-z0-9+/]+={0,2}$/.test(payload)
  }

  function text(tag, value) {
    const el = document.createElement(tag)
    el.textContent = value
    return el
  }

  function scrollToPosition(pane) {
    const box = pane.box
    if (pane.figure.hidden) return
    box.scrollLeft = position[0] * (box.scrollWidth - box.clientWidth)
    box.scrollTop = position[1] * (box.scrollHeight - box.clientHeight)
    pane.left = box.scrollLeft
    pane.top = box.scrollTop
  }

  function navigation(pane) {
    const { box, img } = pane
    let drag
    box.onscroll = () => {
      if (!actual || pane.figure.hidden || !panes.includes(pane)) return
      // Suppress feedback from scrolling the other image, including rounding.
      if (box.scrollLeft === pane.left && box.scrollTop === pane.top) return
      const w = box.scrollWidth - box.clientWidth
      const h = box.scrollHeight - box.clientHeight
      if (w) position[0] = box.scrollLeft / w
      if (h) position[1] = box.scrollTop / h
      for (const other of panes) if (other !== pane) scrollToPosition(other)
    }
    box.onpointerdown = e => {
      if (!actual || e.button !== 0 || e.pointerType === 'touch' || e.target !== img) return
      drag = { id: e.pointerId, x: e.clientX + box.scrollLeft, y: e.clientY + box.scrollTop }
      box.setPointerCapture(e.pointerId)
    }
    box.onpointermove = e => {
      if (drag?.id !== e.pointerId) return
      box.scrollLeft = drag.x - e.clientX
      box.scrollTop = drag.y - e.clientY
    }
    box.onlostpointercapture = () => { drag = undefined }
    img.onclick = e => {
      if (actual) return
      const scale = Math.min(img.clientWidth / img.naturalWidth, img.clientHeight / img.naturalHeight)
      const dx = (e.offsetX - img.clientWidth / 2) / scale
      const dy = (e.offsetY - img.clientHeight / 2) / scale
      show(view, true)
      box.scrollLeft = (box.scrollWidth - box.clientWidth) / 2 + dx
      box.scrollTop = (box.scrollHeight - box.clientHeight) / 2 + dy
      box.focus({ preventScroll: true })
    }
  }

  async function load(file, index, pair) {
    const img = document.createElement('img')
    const label = file.label.split(/[\\/]/).pop().replace(/[\p{Cc}\p{Cf}]/gu, '').trim() || 'Image'
    const side = pair ? (index === 0 ? 'Before' : 'After') : ''
    img.alt = label
    img.draggable = false
    img.src = file.src
    await img.decode()
    const figure = document.createElement('figure')
    const caption = document.createElement('figcaption')
    const name = text('bdi', label)
    name.title = label
    if (side) caption.append(text('strong', side))
    caption.append(name, text('small', img.naturalWidth + ' × ' + img.naturalHeight))
    const box = document.createElement('div')
    box.className = 'viewport'
    box.tabIndex = 0
    box.setAttribute('role', 'region')
    box.setAttribute('aria-label', [side, label].filter(Boolean).join(' · '))
    box.append(img)
    figure.append(caption, box)
    const pane = { figure, box, img }
    navigation(pane)
    return pane
  }

  function show(next, size) {
    const pair = panes.length === 2
    if (!pair && next !== 0) return
    view = next
    actual = size
    const focused = panes.find(p => p.box === document.activeElement)
    stage.classList.toggle('actual', actual)
    views.forEach((id, i) => $(id).setAttribute('aria-pressed', String(view === i)))
    $('fit').setAttribute('aria-pressed', String(!actual))
    $('actual').setAttribute('aria-pressed', String(actual))
    panes.forEach((p, i) => { p.figure.hidden = view !== 0 && i !== view - 1 })
    for (const p of panes) scrollToPosition(p)
    if (focused?.figure.hidden) panes[view - 1].box.focus({ preventScroll: true })
    $('hint').textContent = !actual ? 'Click an image to inspect at 100%.' :
      pair && !view ? 'Scroll or drag to move both images together.' : 'Scroll or drag to move the image.'
  }

  function reset(message) {
    panes = []
    stage.replaceChildren()
    stage.hidden = footer.hidden = $('views').hidden = $('zoom').hidden = true
    $('notice').hidden = false
    $('notice').textContent = message
  }

  async function receive(data) {
    if (data?.kind !== 'images') return
    const id = ++generation
    const files = data.images
    reset('Loading images…')
    if (!Array.isArray(files) || ![1, 2].includes(files.length) || !Array.from(files).every(valid)) {
      reset('Gallery requires one or two PNG or JPEG images.')
      return
    }
    const pair = files.length === 2
    try {
      const decoded = await Promise.all(files.map((file, i) => load(file, i, pair)))
      if (id !== generation) return
      panes = decoded
      position = [0.5, 0.5]
      stage.replaceChildren(...panes.map(p => p.figure))
      stage.classList.toggle('pair', pair)
      $('notice').hidden = true
      $('views').hidden = $('pair-keys').hidden = !pair
      stage.hidden = footer.hidden = $('zoom').hidden = false
      show(0, false)
    } catch {
      if (id === generation) reset('Could not display the selection. Check that each image opens as a PNG or JPEG.')
    }
  }

  views.forEach((id, i) => { $(id).onclick = () => show(i, actual) })
  $('fit').onclick = () => show(view, false)
  $('actual').onclick = () => show(view, true)
  window.addEventListener('keydown', e => {
    if (!panes.length || e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || e.isComposing || e.repeat) return
    if (e.key === 'Escape') {
      position = [0.5, 0.5]
      show(0, false)
    } else if (e.key === 'z' || e.key === 'Z') show(view, !actual)
    else if (panes.length === 2 && ['0', '1', '2'].includes(e.key)) show(Number(e.key), actual)
    else return
    e.preventDefault()
  })
  window.addEventListener('resize', () => { if (actual) panes.forEach(scrollToPosition) })
  window.addEventListener('message', e => receive(e.data))
  host.postMessage({ kind: 'ready' })
})()
