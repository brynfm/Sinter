'use strict'

const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const read = file => fs.readFileSync(path.join(__dirname, '../resources/workspace', file), 'utf8')
const html = read('index.html')
const source = read('client.js')

test('workspace loads only local host assets with the host nonce', () => {
  assert.match(html, /default-src 'none'; style-src \{\{cspSource\}\}; script-src 'nonce-\{\{nonce\}\}'/)
  assert.match(html, /<script nonce="{{nonce}}" src="{{scriptUri}}" defer><\/script>/)
  assert.match(html, /<link rel="stylesheet" href="{{styleUri}}">/)
  assert(!/<(?:iframe|form|a|style)\b|\son\w+=|\sstyle=/.test(html))
  assert(!/innerHTML|outerHTML|insertAdjacentHTML|\.href\b|\.src\b|eval\(/.test(source))
})

// A small DOM surface for the host contract. No terminal or VS Code activation.
function client() {
  let now = Date.parse('2026-12-10T14:30:30Z')
  let tick
  class Node {
    children = []
    value = ''
    classList = { toggle() {}, remove() {}, add() {} }
    setAttribute() {}
    removeAttribute() {}
    scrollIntoView() {}
    focus() {}
    prepend() {}
    before() {}
    append(...children) { this.children.push(...children) }
    contains() { return false }
    replaceChildren(...children) { this.children = children }
    querySelector() { return this.count ||= {} }
  }
  const ids = new Map([...html.matchAll(/ id="([^"]+)"/g)].map(m => [m[1], new Node()]))
  const get = id => ids.get(id)
  const messages = []
  let receive
  vm.runInNewContext(source, {
    Date: class extends Date { static now() { return now } },
    setInterval(fn) { tick = fn },
    acquireVsCodeApi: () => ({ postMessage: m => messages.push(structuredClone(m)) }),
    window: { addEventListener(type, handler) { if (type === 'message') receive = handler } },
    document: { getElementById: get, createElementNS: () => new Node(), createElement: () => new Node(), addEventListener() {} },
    matchMedia: () => ({ matches: false }),
  })
  return { get, messages, send: data => receive({ data }), advance(minutes) { now += minutes * 60000; tick() } }
}

function saved() {
  const role = (key, title) => ({ key, title, ref: '', source: 'Pi', state: 'Idle', detail: '' })
  const board = {
    version: 1, name: 'Coast', at: '2026-12-10T14:30:30Z', open: 0,
    sessions: [role('s' + '1'.repeat(24), 'Design'), role('s' + '2'.repeat(24), 'Design')],
    jobs: [], needs: [], jobOwners: {}, requestJobs: {},
  }
  return { kind: 'state', revision: 1, folder: 'Coast', terminals: [], error: '',
    status: { version: 1, tools: { pi: true }, resume: ['pi'], board } }
}

test('saved roles stay distinct from chat commands and repeated Explorer selections work', () => {
  assert.match(html, />Roles </)
  assert.match(html, />New chat</)
  assert.match(html, />Resume chat</)
  assert.match(html, />Open terminals</)
  const { get, send } = client()
  const state = saved()
  const select = state.status.board.sessions[1].key
  const title = () => get('detail').children[1].textContent
  send({ ...state, select })
  assert.equal(title(), 'Design (2 of 2)')
  assert.equal(get('query').placeholder, 'Filter roles')
  get('results').children[0].onclick()
  assert.equal(title(), 'Design (1 of 2)')
  send({ ...state, select }) // duplicate delivery
  assert.equal(title(), 'Design (1 of 2)')
  send({ ...state, select, revision: 2 }) // explicit second click on the same role
  assert.equal(title(), 'Design (2 of 2)')
  get('query').value = '1 of 2'
  get('query').oninput()
  send({ ...state, revision: 3 })
  assert.equal(title(), 'Design (1 of 2)')
  send({ ...state, select, revision: 4 })
  assert.equal(get('query').value, '')
  assert.equal(title(), 'Design (2 of 2)')
})

test('live rows are labelled at read time and fallback never presents a saved publication as live', () => {
  const { get, send, messages } = client()
  const state = saved()
  send({ ...state, status:{...state.status, live:true, toggle:true} })
  assert.equal(get('heading').textContent, 'Local database')
  assert.equal(get('switch').hidden, false)
  assert.match(get('published').textContent, /Read /)
  get('switch').onclick()
  assert.equal(messages.at(-1).kind,'switch')
  send({ ...state, revision:2, status:{...state.status, live:false, unavailable:true, toggle:false} })
  assert.equal(get('heading').textContent, 'Saved board')
  assert.equal(get('switch').hidden,true)
  assert.match(get('published').textContent, /Published /)
  assert.equal(get('notice').hidden,false)
})

test('publication age updates in place, retains UTC and clears on loss of the saved board', () => {
  const { get, send, advance } = client()
  const state = saved()
  send(state)
  assert.match(get('published').textContent, /2026-12-10 14:30 UTC/)
  advance(59)
  assert.equal(get('age').hidden, true)
  advance(2)
  assert.equal(get('age').textContent, '1h ago')
  assert.equal(get('age').hidden, false)
  advance(1440)
  assert.equal(get('age').textContent, '1d 1h ago')
  send({ ...state, revision: 2, status: null })
  advance(60)
  assert.equal(get('age').hidden, true)
  assert.equal(get('published').textContent, 'Unavailable')
})

test('Machine is explicit and sends only the latest revision, even without a saved board', () => {
  const { get, send, messages } = client()
  const state = saved()
  get('machine').onclick()
  send(state)
  send({ ...state, revision: 8, status: { ...state.status, board: null } })
  send({ ...state, revision: 3 })
  assert.deepEqual(messages, [{ kind: 'ready' }])
  assert.equal(get('machine').disabled, false)
  get('machine').onclick()
  assert.deepEqual(messages.slice(1), [{ kind: 'machine', revision: 8 }])
})

test('session choices stay native without a board and stale terminals cannot focus', () => {
  const { get, messages, send } = client()
  assert.deepEqual(messages, [{ kind: 'ready' }])
  const status = { version: 1, tools: { claude: true, pi: false, codex: false, agy: false }, resume: ['claude'], board: null }
  const state = { kind: 'state', revision: 2, folder: 'Coast', status, terminals: [
    { id: 7, label: '<img> sample', name: 'Claude Code', active: false },
  ], error: '' }
  send(state)
  const first = get('terminals').children[0]
  first.onclick()
  for (const id of ['new', 'resume', 'board', 'refresh', 'terminal']) get(id).onclick()
  send({ ...state, revision: 3, terminals: [], status: { ...status, resume: [] } })
  send(state)
  first.onclick()
  get('resume').onclick()
  get('new').onclick()
  assert.deepEqual(messages.slice(1), [
    { kind: 'focus', revision: 2, id: 7 },
    { kind: 'new', revision: 2 }, { kind: 'resume', revision: 2 },
    { kind: 'board', revision: 2 }, { kind: 'refresh', revision: 2 },
    { kind: 'new', revision: 3 },
  ])
})
