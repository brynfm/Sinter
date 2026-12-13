'use strict'

const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const read = name => fs.readFileSync(path.join(__dirname, '../resources/connections', name), 'utf8')
const html = read('index.html')
const script = read('client.js')

function state(revision = 1) {
  const entries = ['pi', 'claude', 'codex', 'agy'].map((id, i) => ({
    id, name: id, installed: i !== 3, supported: i !== 2, wanted: i === 3, scope: 'Example only',
    access: ['unknown', 'configured', 'verified', 'unavailable'][i],
    steps: ['Review the sample.'], notes: '<img onerror=bad> & "text"',
  }))
  return { kind: 'connections', revision, project: 'Test <folder>', selected: 'github', entries }
}

function client() {
  class Node {
    children = []
    get childElementCount() { return this.children.length }
    setAttribute(k, v) { this[k] = v }
    removeAttribute(k) { delete this[k] }
    append(...values) { this.children.push(...values) }
    replaceChildren(...values) { this.children = values }
    contains(node) { return this === node || this.children.some(c => c.contains(node)) }
    focus() { document.activeElement = this }
    closest() { return null }
    find(id) { return this.id === id ? this : this.children.map(c => c.find(id)).find(Boolean) }
  }
  const ids = new Map([...html.matchAll(/ id="([^"]+)"/g)].map(m => [m[1], new Node()]))
  const get = id => ids.get(id) || ids.get('rows').find(id)
  const document = { getElementById: get, createElement: () => new Node() }
  const sent = []
  let receive
  vm.runInNewContext(script, {
    document, window: { addEventListener(type, cb) { if (type === 'message') receive = cb } },
    acquireVsCodeApi: () => ({ postMessage: msg => sent.push(structuredClone(msg)) }),
  })
  return { sent, get, document, send: data => receive({ data }) }
}

test('local assets and native host only, no page credentials, URL or configuration entry', () => {
  assert.match(html, /default-src 'none'; style-src {{cspSource}}; script-src 'nonce-{{nonce}}'; base-uri 'none'; form-action 'none'/)
  assert.match(html, /<script nonce="{{nonce}}" src="{{scriptUri}}" defer><\/script>/)
  assert.match(html, /<link rel="stylesheet" href="{{styleUri}}">/)
  assert(!/<(?:a|iframe|form|input|textarea|style)\b|\son\w+=|\sstyle=/.test(html))
  assert(!/innerHTML|outerHTML|insertAdjacentHTML|\.href\b|\.src\b|eval\(|fetch\(|localStorage|sessionStorage/.test(script))
  assert(!/url\(|@import/.test(read('connections.css')))
})

test('inspection is local and access stays independent from setup preferences', () => {
  const { sent, send, get } = client()
  send(state())
  assert.equal(get('project').textContent, 'Test <folder>')
  assert.equal(get('want-agy')['aria-pressed'], 'true')
  assert.equal(get('want-codex')['aria-pressed'], 'false')
  assert.deepEqual(get('rows').children.map(n => n.children[0].children[2].children[1].textContent),
    ['Unknown', 'Configured', 'Verified', 'Unavailable'])
  get('expand-pi').onclick()
  assert.equal(get('steps-pi').hidden, false)
  assert.equal(get('steps-pi').children[0].textContent, '<img onerror=bad> & "text"')
  get('github').onclick()
  assert.deepEqual(sent, [{ kind: 'ready' }])
  get('guide-pi').onclick()
  assert.deepEqual(sent.at(-1), { kind: 'guide', revision: 1, tool: 'pi' })
})

test('only a current row can submit one tool preference and host acknowledgement sets the label', () => {
  const { sent, send, get, document } = client()
  send(state())
  const old = get('want-pi')
  old.focus()
  old.onclick()
  old.onclick()
  get('guide-pi').onclick()
  get('drive').onclick()
  assert.equal(old['aria-pressed'], 'false')
  assert.deepEqual(sent, [{ kind: 'ready' }, { kind: 'toggle', tool: 'pi', revision: 1 }])
  const next = state(2)
  next.entries[0].wanted = true
  send(next)
  send(state(1))
  old.onclick()
  assert.equal(document.activeElement, get('want-pi'))
  assert.equal(get('want-pi')['aria-pressed'], 'true')
  assert.equal(sent.length, 2)
  get('want-pi').onclick()
  assert.deepEqual(sent.at(-1), { kind: 'toggle', tool: 'pi', revision: 2 })
})

test('service keyboard navigation moves focus only, changing service clears steps, refresh carries no user text', () => {
  const { sent, send, get, document } = client()
  send(state())
  get('expand-claude').onclick()
  get('github').onkeydown({ key: 'ArrowLeft', preventDefault() {} })
  assert.equal(document.activeElement, get('custom'))
  assert.equal(sent.length, 1)
  get('custom').onclick()
  send({ ...state(2), selected: 'custom' })
  assert.equal(get('steps-claude').hidden, true)
  get('refresh').onclick()
  assert.deepEqual(sent.slice(1), [
    { kind: 'select', revision: 1, service: 'custom' }, { kind: 'refresh', revision: 2 },
  ])
})

test('invalid data and stale callbacks cannot control a new project', () => {
  for (const change of [
    d => { d.entries.pop() }, d => { d.entries[1].id = 'pi' }, d => { d.entries[0].id = 'other' },
    d => { d.entries[0].access = 'signed in' }, d => { d.entries[0].steps = [1] },
    d => { d.entries[0].wanted = 1 }, d => { d.selected = 'constructor' },
  ]) {
    const { send, get, sent } = client()
    send(state())
    const trigger = get('want-pi').onclick
    const bad = state(3)
    change(bad)
    send(bad)
    send(state(2))
    trigger()
    assert(get('matrix').hidden)
    assert.equal(get('rows').childElementCount, 0)
    assert.equal(sent.length, 1)
  }
})
