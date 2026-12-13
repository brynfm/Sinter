'use strict'

const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const read = file => fs.readFileSync(path.join(__dirname, '../resources/gallery', file), 'utf8')
const html = read('index.html')
const source = read('client.js')

// Synthetic signature fixtures for the DOM stub. Actual decoding belongs to the browser.
const png = { label: 'Hill.png', src: 'data:image/png;base64,iVBORw0KGgo=' }
const jpeg = { label: 'Bay.jpg', src: 'data:image/jpeg;base64,/9j/AAAA' }

function page(decode = () => Promise.resolve()) {
  const handlers = {}, sent = [], loads = []
  const document = {}
  class Element {
    children = []
    classList = { toggle() {} }
    append(...nodes) { this.children.push(...nodes) }
    replaceChildren(...nodes) { this.children = nodes }
    setAttribute(key, value) { this[key] = value }
    focus() { document.activeElement = this }
    decode() { loads.push(this.src); return decode(this.src) }
  }
  const nodes = new Map([...html.matchAll(/ id="([^"]+)"/g)].map(m => [m[1], new Element()]))
  const get = id => nodes.get(id)
  document.getElementById = get
  document.querySelector = () => new Element()
  document.createElement = () => new Element()
  vm.runInNewContext(source, {
    window: { addEventListener(type, fn) { handlers[type] = fn } }, document,
    acquireVsCodeApi: () => ({ postMessage: m => sent.push(structuredClone(m)) }),
  })
  return {
    sent, loads, get, figures: get('stage'),
    send: images => handlers.message({ data: { kind: 'images', images } }),
    key: (key, extra) => handlers.keydown({ key, preventDefault() {}, ...extra }),
  }
}

test('gallery permits nonce script, host stylesheet and embedded image data only', () => {
  assert.match(html, /default-src 'none'; style-src {{cspSource}}; script-src 'nonce-{{nonce}}'; img-src data:; base-uri 'none'; form-action 'none'/)
  assert.match(html, /<script nonce="{{nonce}}" src="{{scriptUri}}" defer><\/script>/)
  assert.match(html, /<link rel="stylesheet" href="{{styleUri}}">/)
  assert(!/<(?:a|iframe|form|input|style)\b|\son\w+=|\sstyle=/.test(html))
  assert(!/innerHTML|outerHTML|insertAdjacentHTML|\.href\b|eval\(|fetch\(/.test(source))
  assert(!/url\(|@import/.test(read('gallery.css')))
})

test('pair and single views are local, keyboard accessible and send only ready', async () => {
  const { send, sent, figures, key, get } = page()
  await send([png, jpeg])
  assert.equal(figures.children.length, 2)
  key('1')
  assert.deepEqual(figures.children.map(f => f.hidden), [false, true])
  key('2', { ctrlKey: true })
  assert.equal(figures.children[1].hidden, true)
  key('2')
  assert.deepEqual(figures.children.map(f => f.hidden), [true, false])
  key('z')
  assert.equal(get('actual')['aria-pressed'], 'true')
  key('Escape')
  assert.equal(get('fit')['aria-pressed'], 'true')
  assert.deepEqual(figures.children.map(f => f.hidden), [false, false])
  await send([{ ...png, label: 'folder/<img onerror=bad>.png' }])
  assert.equal(get('views').hidden, true)
  key('2')
  assert.equal(figures.children.length, 1)
  assert.equal(figures.children[0].children[0].children[0].textContent, '<img onerror=bad>.png')
  assert.deepEqual(sent, [{ kind: 'ready' }])
})

test('invalid batches never enter the image decoder or retain earlier images', async () => {
  const { send, loads, figures } = page()
  await send([png])
  for (const values of [null, [], [png, jpeg, png], [png, null], [new Array(2)], new Array(1),
    ...['file:///no', 'https://invalid.example/', 'data:image/svg+xml;base64,AAAA',
      'data:image/jpeg;base64,iVBORw0KGgo=', png.src + '#x', png.src + '\n'].map(src => [png, { ...jpeg, src }])]) {
    await send(values)
    assert.equal(figures.children.length, 0)
    assert.equal(figures.hidden, true)
  }
  assert.deepEqual(loads, [png.src])
})

test('late decode and failure cannot overwrite a newer selection or reveal error text', async () => {
  let finish
  const { send, figures, get } = page(src => src === png.src
    ? new Promise(resolve => { finish = resolve }) : Promise.reject(new Error('private failure')))
  const old = send([png])
  await send([jpeg])
  finish()
  await old
  assert.equal(figures.hidden, true)
  assert.equal(figures.children.length, 0)
  assert(!get('notice').textContent.includes('private failure'))
})
