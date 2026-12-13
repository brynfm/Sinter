'use strict'

;(() => {
  const SIDE = 192
  const MAX_BYTES = 4 * 1024 * 1024
  const PNG = [137, 80, 78, 71, 13, 10, 26, 10]

  function badge(name, colour) {
    const bg = typeof colour === 'string' && /^#[0-9a-f]{6}$/i.test(colour) ? colour : '#335475'
    const letter = typeof name === 'string' && name.slice(0, 128).match(/[a-z0-9]/i)
    const [r, g, b] = bg.slice(1).match(/../g).map(pair => {
      const v = parseInt(pair, 16) / 255
      return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4
    })
    const ink = 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.179 ? '#000' : '#fff'
    const mark = letter
      ? `<text x="96" y="137" text-anchor="middle" font-family="sans-serif" font-weight="700" font-size="116">${letter[0].toUpperCase()}</text>`
      : '<polygon points="96,38 154,96 96,154 38,96"/><circle cx="96" cy="96" r="22" fill="' + bg + '"/>'
    const svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 192 192" width="192" height="192">' +
      `<rect width="192" height="192" rx="44" fill="${bg}"/><g fill="${ink}">` +
      '<polygon opacity=".16" points="145,17 175,47 145,77 115,47"/>' +
      '<polygon opacity=".16" points="47,115 77,145 47,175 17,145"/>' + mark + '</g></svg>'
    return 'data:image/svg+xml,' + encodeURIComponent(svg)
  }

  function check(ok) {
    if (!ok) throw new Error('Invalid image')
  }

  function dimensions(w, h) {
    check(w > 0 && h > 0 && w <= 8192 && h <= 8192 && w * h <= 16777216)
    return [w, h]
  }

  function pngSize(bytes, view) {
    check(PNG.every((n, i) => bytes[i] === n))
    let size, pixels = false
    for (let p = 8, count = 0; p + 12 <= bytes.length && ++count <= 1024;) {
      const length = view.getUint32(p)
      const type = String.fromCharCode(...bytes.subarray(p + 4, p + 8))
      check(length <= bytes.length - p - 12 && type !== 'acTL' && type !== 'fcTL' && type !== 'fdAT')
      if (p === 8) {
        check(type === 'IHDR' && length === 13)
        size = dimensions(view.getUint32(p + 8), view.getUint32(p + 12))
      } else if (type === 'IEND') {
        check(pixels && length === 0 && p + 12 === bytes.length)
        return size
      } else {
        check(type !== 'IHDR')
        if (type === 'IDAT' && length) pixels = true
      }
      p += length + 12
    }
    throw new Error('Incomplete PNG')
  }

  // One baseline, extended sequential or progressive frame. Check every marker, including
  // later scans, so a second frame or a deferred height cannot bypass the pixel limit.
  function jpegSize(bytes, view) {
    check(view.getUint16(0) === 0xffd8)
    let size, scan = false
    for (let p = 2, count = 0; p < bytes.length && ++count <= 1024;) {
      check(bytes[p++] === 255)
      while (bytes[p] === 255) p++
      const marker = bytes[p++]
      if (marker === 0xd9) {
        check(scan && p === bytes.length)
        return size
      }
      const n = view.getUint16(p)
      check(n >= 2 && p + n <= bytes.length)
      if ([0xc0, 0xc1, 0xc2].includes(marker)) {
        check(!size && n >= 11 && n === 8 + 3 * bytes[p + 7])
        size = dimensions(view.getUint16(p + 5), view.getUint16(p + 3))
      } else if (marker === 0xda) {
        check(size && n >= 8 && n === 6 + 2 * bytes[p + 2])
        scan = true
        p += n
        while (p < bytes.length) {
          if (bytes[p++] !== 255) continue
          while (bytes[p] === 255) p++
          if (bytes[p] === 0 || (bytes[p] >= 0xd0 && bytes[p] <= 0xd7)) p++
          else { p--; break }
        }
        continue
      } else {
        check((marker >= 0xe0 && marker <= 0xef) || [0xc4, 0xdb, 0xdd, 0xfe].includes(marker))
      }
      p += n
    }
    throw new Error('Incomplete JPEG')
  }

  function chunk(type, data) {
    const part = new Uint8Array(12 + data.length)
    const view = new DataView(part.buffer)
    view.setUint32(0, data.length)
    part.set(Array.from(type, ch => ch.charCodeAt(0)), 4)
    part.set(data, 8)
    let crc = -1
    for (let i = 4; i < part.length - 4; i++) {
      crc ^= part[i]
      for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0)
    }
    view.setUint32(part.length - 4, ~crc)
    return part
  }

  // Encode only freshly rendered pixels. No source chunks or canvas metadata.
  async function png(pixels) {
    const stride = SIDE * 4
    check(pixels.length === SIDE * stride)
    const rows = new Uint8Array(SIDE * (stride + 1)) // one zero filter byte per row
    for (let y = 0; y < SIDE; y++) rows.set(pixels.subarray(y * stride, (y + 1) * stride), y * (stride + 1) + 1)
    const compressed = new Blob([rows]).stream().pipeThrough(new CompressionStream('deflate'))
    const data = new Uint8Array(await new Response(compressed).arrayBuffer())
    check(data.length > 0 && data.length <= 160 * 1024)
    const header = [0, 0, 0, SIDE, 0, 0, 0, SIDE, 8, 6, 0, 0, 0]
    const file = new Blob([new Uint8Array(PNG), chunk('IHDR', header), chunk('IDAT', data), chunk('IEND', [])])
    const bytes = new Uint8Array(await file.arrayBuffer())
    let raw = ''
    for (let i = 0; i < bytes.length; i += 8192) raw += String.fromCharCode(...bytes.subarray(i, i + 8192))
    return 'data:image/png;base64,' + btoa(raw)
  }

  async function thumbnail(file) {
    try {
      check(file instanceof Blob && file.size > 0 && file.size <= MAX_BYTES)
      const type = file.type
      check(type === 'image/png' || type === 'image/jpeg')
      const bytes = new Uint8Array(await file.arrayBuffer())
      check(bytes.length === file.size && bytes.length <= MAX_BYTES)
      const view = new DataView(bytes.buffer)
      const [w, h] = type === 'image/png' ? pngSize(bytes, view) : jpegSize(bytes, view)
      const bitmap = await createImageBitmap(new Blob([bytes], { type }))
      try {
        const { width, height } = bitmap // image orientation can swap the axes
        check((width === w && height === h) || (width === h && height === w))
        const side = Math.min(width, height)
        const canvas = document.createElement('canvas')
        canvas.width = canvas.height = SIDE
        const context = canvas.getContext('2d')
        context.imageSmoothingQuality = 'high'
        context.drawImage(bitmap, (width - side) / 2, (height - side) / 2, side, side, 0, 0, SIDE, SIDE)
        return await png(context.getImageData(0, 0, SIDE, SIDE).data)
      } finally {
        bitmap.close()
      }
    } catch {
      throw new Error('Choose a still PNG or JPEG up to 4 MiB, 8192 pixels per side and 16 megapixels.')
    }
  }

  const api = Object.freeze({ badge, thumbnail })
  if (typeof module !== 'undefined' && module.exports) module.exports = api
  else globalThis.SinterProjectArt = api
})()
