'use strict'

const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const { crc32, deflateSync, inflateSync } = require('node:zlib')
const api = require('../resources/workspace/projectArt.js')
const { validThumbnail } = require('../projectArtHost.js')
const source = fs.readFileSync(require.resolve('../resources/workspace/projectArt.js'), 'utf8')
const prefix = 'data:image/png;base64,'
const url = bytes => prefix + bytes.toString('base64')
const sig = Buffer.from('89504e470d0a1a0a', 'hex')
const privateTag = Buffer.from('Exif\0\0synthetic-only-hidden')
const size = 192 * 769

function chunk(name, bytes = Buffer.alloc(0)) {
  const result = Buffer.alloc(12 + bytes.length)
  result.writeUInt32BE(bytes.length)
  result.write(name, 4, 'ascii')
  result.set(bytes, 8)
  result.writeUInt32BE(crc32(result.subarray(4, -4)), result.length - 4)
  return result
}

function png(w = 192, h = 192, extra = [], compressed = deflateSync(Buffer.alloc(size))) {
  const header = Buffer.alloc(13)
  header.writeUInt32BE(w)
  header.writeUInt32BE(h, 4)
  header.set([8, 6], 8)
  return Buffer.concat([sig, chunk('IHDR', header), ...extra, chunk('IDAT', compressed), chunk('IEND')])
}

function segment(marker, body) {
  const start = Buffer.from([255, marker, 0, 0])
  start.writeUInt16BE(body.length + 2, 2)
  return Buffer.concat([start, body])
}

// One constant grayscale JPEG block with a synthetic APP1 segment.
function jpeg(w, h, extra = []) {
  const frame = Buffer.from([8, h >> 8, h & 255, w >> 8, w & 255, 1, 1, 17, 0])
  const table = Buffer.alloc(18)
  table[1] = 1
  const ac = Buffer.from(table)
  ac[0] = 16
  return Buffer.concat([Buffer.from([255, 216]), segment(0xe1, privateTag),
    segment(0xdb, Buffer.concat([Buffer.from([0]), Buffer.alloc(64, 1)])),
    segment(0xc0, frame), ...extra, segment(0xc4, Buffer.concat([table, ac])),
    segment(0xda, Buffer.from([1, 1, 0, 0, 63, 0])), Buffer.from([63, 255, 217])])
}

function web(width, height, pixels = new Uint8ClampedArray(192 * 192 * 4)) {
  const log = { decode: 0, closed: 0 }
  const canvas = {
    getContext(type) {
      assert.equal(type, '2d')
      assert.deepEqual([this.width, this.height], [192, 192])
      return {
        drawImage(bitmap, ...args) { log.crop = args },
        getImageData(...args) {
          assert.deepEqual(args, [0, 0, 192, 192])
          return { data: pixels }
        },
      }
    },
  }
  const ctx = {
    Blob, CompressionStream, Response, btoa,
    document: { createElement(name) { assert.equal(name, 'canvas'); return canvas } },
    async createImageBitmap(file) {
      log.decode++
      assert.ok(file instanceof Blob)
      return { width, height, close() { log.closed++ } }
    },
  }
  vm.runInNewContext(source, ctx, { codeGeneration: { strings: false, wasm: false } })
  return { ...ctx.SinterProjectArt, log }
}

test('CommonJS and browser badges use only a fixed palette value and a single letter or geometry', () => {
  const client = web()
  assert.deepEqual(Object.keys(api), ['badge', 'thumbnail'])
  for (const [name, colour] of [['  Alpha', '#12AbCd'], ['<image onload="evil">', '#abc" style="url(x)'],
    ['雪', 'red'], [null, undefined], ['7', '#ffffff\n']]) {
    const data = api.badge(name, colour)
    assert.equal(data, client.badge(name, colour))
    assert.ok(data.startsWith('data:image/svg+xml,'))
    const svg = decodeURIComponent(data.split(',')[1])
    assert.doesNotMatch(svg, /onload|<image|href|script|style=|<path|url\(|evil|Alpha/)
    assert.ok(svg.length < 700)
    if (name === '  Alpha') assert.match(svg, /fill="#12AbCd".*>A<\/text>/)
    if (name === '雪') assert.match(svg, /<circle /)
    assert.equal(validThumbnail(data), false)
  }
})

test('PNG pixels are cropped, re-encoded without EXIF or text, and round-trip through the host', async () => {
  const pixels = new Uint8ClampedArray(192 * 192 * 4)
  let seed = 31
  for (let i = 0; i < pixels.length; i++) {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
    pixels[i] = seed >>> 24
  }
  const c = web(480, 240, pixels)
  const source = png(480, 240, [chunk('eXIf', privateTag), chunk('tEXt', privateTag)],
    deflateSync(Buffer.alloc(240 * (1 + 480 * 4))))
  const result = await c.thumbnail(new Blob([source], { type: 'image/png' }))
  assert.deepEqual(c.log, { decode: 1, closed: 1, crop: [120, 0, 240, 240, 0, 0, 192, 192] })
  assert.ok(validThumbnail(result))
  const bytes = Buffer.from(result.slice(prefix.length), 'base64')
  assert.equal(bytes.includes(privateTag), false)
  const raw = inflateSync(bytes.subarray(41, -16))
  assert.equal(raw.length, size)
  for (let y = 0; y < 192; y++) {
    assert.equal(raw[y * 769], 0)
    assert.deepEqual(raw.subarray(y * 769 + 1, (y + 1) * 769), Buffer.from(pixels.subarray(y * 768, (y + 1) * 768)))
  }
})

test('JPEG uses oriented bitmap dimensions and discards the APP1 payload', async () => {
  const c = web(4, 8)
  const data = await c.thumbnail(new Blob([jpeg(8, 4)], { type: 'image/jpeg' }))
  assert.ok(validThumbnail(data))
  assert.deepEqual(c.log.crop, [0, 2, 4, 4, 0, 0, 192, 192])
  assert.equal(Buffer.from(data.slice(prefix.length), 'base64').includes(privateTag), false)
})

test('reject spoofed types, animation, malformed frames and excessive images before decode', async () => {
  const c = web(1, 1)
  const svg = '<svg onload="hidden"/>'
  for (const [bytes, type] of [[svg, 'image/svg+xml'], [svg, 'image/png'], [svg, 'image/jpeg'],
    [png(), 'image/jpeg'], [jpeg(8, 8), 'image/png'], [png(), ''], [Buffer.alloc(0)],
    [png(0, 3)], [png(8193, 1)], [png(4097, 4096)], [png(1, 1, [chunk('acTL')])],
    [png(1, 1, [chunk('IHDR')])], [png().subarray(0, 24)], [Buffer.concat([png(), privateTag])],
    [jpeg(1, 0), 'image/jpeg'], [jpeg(1, 8193), 'image/jpeg'], [jpeg(5000, 5000), 'image/jpeg'],
    [jpeg(1, 1, [segment(0xc0, Buffer.alloc(9))]), 'image/jpeg'],
    [jpeg(1, 1).subarray(0, -2), 'image/jpeg'], [Buffer.alloc(4194305)]]) {
    await assert.rejects(c.thumbnail(new Blob([bytes], { type: type ?? 'image/png' })), /^Error: Choose a still PNG/)
  }
  await assert.rejects(c.thumbnail({ type: 'image/png', size: 42 }), /Choose a still/)
  assert.equal(c.log.decode, 0)
})

test('exact 4 MiB boundary and post-decode mismatch cleanup', async () => {
  const c = web(2, 2)
  const bytes = png(1, 1, [chunk('tEXt', Buffer.alloc(4194304 - png(1, 1).length - 12))])
  assert.equal(bytes.length, 4194304)
  await assert.rejects(c.thumbnail(new Blob([bytes], { type: 'image/png' })), /Choose a still/)
  assert.deepEqual(c.log, { decode: 1, closed: 1 })
})

test('host requires canonical bounded PNG, validated checksums and complete zero-filter scanlines', () => {
  const good = png()
  assert.ok(validThumbnail(url(good)))
  const corrupt = Buffer.from(good)
  corrupt[corrupt.length - 13] ^= 1
  const filtered = Buffer.alloc(size)
  filtered[769] = 1
  for (const compressed of [Buffer.alloc(0), deflateSync(Buffer.alloc(size - 1)), deflateSync(Buffer.alloc(size + 1)),
    deflateSync(filtered), Buffer.concat([deflateSync(Buffer.alloc(size)), privateTag])]) {
    assert.equal(validThumbnail(url(png(192, 192, [], compressed))), false)
  }
  for (const data of [null, {}, 'data:image/jpeg;base64,AA==', url(jpeg(8, 4)), url(png(193, 192)), url(corrupt),
    url(png(192, 192, [chunk('eXIf', privateTag)])), url(Buffer.concat([good, privateTag])),
    url(good) + '\n', url(good) + '=', prefix + 'A'.repeat(230000)]) assert.equal(validThumbnail(data), false)
})
