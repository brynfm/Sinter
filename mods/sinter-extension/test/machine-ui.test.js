'use strict'

const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const read = name => fs.readFileSync(path.join(__dirname, '../resources/machine', name), 'utf8')
const html = read('index.html')
const script = read('client.js')

function page() {
  class Node {
    children = []
    classList = { toggle() {} }
    setAttribute(k, v) { this[k] = v }
    append(...nodes) { this.children.push(...nodes) }
    replaceChildren(...nodes) { this.children = nodes }
  }
  const nodes = new Map([...html.matchAll(/ id="([^"]+)"/g)].map(m => [m[1], new Node()]))
  const get = id => nodes.get(id)
  const sent = []
  let handler
  vm.runInNewContext(script, {
    document: { getElementById: get, createElement: () => new Node(), createElementNS: () => new Node() },
    window: { addEventListener(type, cb) { if (type === 'message') handler = cb } },
    acquireVsCodeApi: () => ({ postMessage: m => sent.push(structuredClone(m)) }),
  })
  return { sent, get, send: (samples, revision = 1, warming = false, remaining = undefined, extras = {}) =>
    handler({ data: { kind: 'machine', samples, warming, revision, remaining, ...extras } }) }
}
const row = { t: 172800, cpu: 35.5, totalMiB: 32768, freeMiB: 10240 }

test('strict local markup, no polling, files, commands or dynamic HTML', () => {
  assert.match(html, /default-src 'none'; style-src {{cspSource}}; script-src 'nonce-{{nonce}}'; base-uri 'none'; form-action 'none'/)
  assert.match(html, /<script nonce="{{nonce}}" src="{{scriptUri}}" defer><\/script>/)
  assert.match(html, /<link rel="stylesheet" href="{{styleUri}}">/)
  assert(!/<(?:a|iframe|form|style)\b|\son\w+=|\sstyle=/.test(html))
  assert(!/innerHTML|outerHTML|insertAdjacentHTML|fetch\(|\.href|setInterval|setTimeout|localStorage|sessionStorage/.test(script))
  assert(!/@import|url\(/.test(read('machine.css')))
})

test('Refresh can retry a lost first reply without requesting a second reading', () => {
  const { sent, get } = page()
  assert.equal(get('refresh').disabled, false)
  get('refresh').onclick()
  assert.deepEqual(sent, [{kind: 'ready'}, {kind: 'ready'}])
})

test('latest reading, history selection and explicit refresh only', () => {
  const { sent, get, send } = page()
  send([row, { ...row, t: 172830, cpu: 100, freeMiB: 0 }])
  assert.equal(get('stamp').textContent, 'Last reading · 1970-01-03 00:00:30 UTC')
  assert.equal(get('cpu-value').textContent, '100%')
  assert.equal(get('ram-value').textContent, '0 MiB')
  assert.equal(get('ram-note').textContent, '32 GiB total')
  get('cursor').value = '0'
  get('cursor').oninput()
  get('ram').onclick()
  assert.equal(get('high').textContent, '32 GiB')
  assert.match(get('cursor')['aria-valuetext'], /35.5%, 10 GiB available of 32 GiB/)
  assert.equal(get('cpu-value').textContent, '100%')
  assert.deepEqual(sent, [{ kind: 'ready' }])
  get('refresh').onclick()
  assert.deepEqual(sent[1], { kind: 'refresh', revision: 1 })
})

test('warm-up requires an explicit host flag, missing metrics differ from zero', () => {
  const { get, send } = page()
  send([{ ...row, cpu: null }], 1, true)
  assert.equal(get('cpu-value').textContent, 'Warming up')
  assert.equal(get('ram-value').textContent, '10 GiB')
  assert.equal(get('plot').hidden, true)
  send([{ ...row, cpu: 0, totalMiB: null, freeMiB: null }], 2)
  assert.equal(get('cpu-value').textContent, '0%')
  assert.equal(get('ram-value').textContent, 'Unavailable')
  send([{ ...row, cpu: null }, { ...row, t: 172860, cpu: null }], 3)
  assert.equal(get('cpu-value').textContent, 'Unavailable')
  assert(get('plot').hidden)
  get('ram').onclick()
  assert(!get('plot').hidden)
})

test('empty and invalid responses clear the chart and reject stale messages', () => {
  const { get, send } = page()
  send([row], 2)
  send([], 3)
  send([row], 2)
  assert(get('metrics').hidden && get('history').hidden)
  assert.match(get('stamp').textContent, /No readings/)
  assert.equal(get('refresh').disabled, false)
  const bad = [null, [row, row], [row, { ...row, t: 1 }], new Array(61).fill(row),
    ...[{ t: 0 }, { cpu: Infinity }, { cpu: '100' }, { cpu: -1 }, { cpu: 100.1 }, { totalMiB: null },
      { totalMiB: 0 }, { freeMiB: 32769 }, { freeMiB: -1 }, { label: 'unexpected' }].map(d => [{ ...row, ...d }])]
  bad.forEach((batch, i) => {
    send(batch, i + 4)
    assert(get('metrics').hidden && get('history').hidden)
    assert.match(get('stamp').textContent, /unavailable/)
  })
})

test('watch is opt-in, follows the current host state and keeps a selected history point', () => {
  const {sent,get,send}=page()
  const second={...row,t:row.t+15}
  const third={...row,t:row.t+30}
  send([row])
  get('watch').onclick()
  assert.deepEqual(sent[1],{kind:'watch',revision:1})
  send([row,second],2,false,39)
  assert.equal(get('watch')['aria-pressed'],'true')
  assert.equal(get('refresh').disabled,true)
  get('cursor').value='0'
  get('cursor').oninput()
  send([row,second,third],3,false,38)
  assert.equal(get('cursor').value,'0')
  get('watch').onclick()
  assert.deepEqual(sent[2],{kind:'stop',revision:3})
  send([row,second,third],4)
  assert.equal(get('watch')['aria-pressed'],'false')
  assert.equal(get('refresh').disabled,false)
  send([row],5,false,1000)
  assert.equal(get('watch').disabled,true)
  assert.equal(get('metrics').hidden,true)
})

const capacity = {
  ramMiB: 16384, freeMiB: 1024, commitFreeMiB: 40960, diskMiB: 409600, diskFreeMiB: 102400,
  gpus: [{vendor: 'nvidia', totalMiB: 8192, freeMiB: null}, {vendor: 'intel', totalMiB: null, freeMiB: null}],
  memory: 'dedicated', capacityMiB: 8192, fit: 'unmeasured',
}

test('a snapshot is a separate explicit request and never tracks Watch or Refresh', () => {
  const {get, sent, send} = page()
  const button = get('capacity')
  button.onclick()
  assert.deepEqual(sent, [{kind: 'ready'}])
  send([row], 1)
  button.onclick()
  button.onclick()
  assert.deepEqual(sent.slice(1), [{kind: 'capacity', revision: 1}])
  assert(button.disabled)
  send([row], 2, false, undefined, {capacity})
  assert(!button.disabled && !get('capacity-result').hidden)
  const summary = id => get(id).children.map(n => n.textContent).join(' / ')
  assert.match(summary('system'), /1 GiB free of 16 GiB.*40 GiB available.*100 GiB free of 400 GiB/)
  assert.match(summary('graphics'), /8 GiB dedicated.*NVIDIA GPU.*8 GiB total.*Intel GPU.*Unknown/)
  assert.match(get('capacity-status').textContent, /fit is unmeasured/i)
  assert.equal(get('ram-value').textContent, '10 GiB')
  get('watch').onclick()
  send([row], 3, false, 40, {capacity: null})
  button.onclick()
  assert(button.disabled)
  assert(!get('capacity-result').hidden)
  get('watch').onclick()
  send([row], 4, false, undefined, {capacity})
  get('refresh').onclick()
  assert.deepEqual(sent.slice(2).map(m => m.kind), ['watch', 'stop', 'refresh'])
  assert(!button.disabled)
})

test('capacity shows unified, unknown and absent separately, then clears stale details on failure', () => {
  const {get, send} = page()
  const unknown = {...capacity, memory: 'unknown', capacityMiB: null}
  const summary = () => get('graphics').children.map(n => n.textContent).join(' / ')
  send([row], 1, false, undefined, {capacity: {...capacity, memory: 'unified', capacityMiB: 16384, gpus: []}})
  assert.match(summary(), /16 GiB shared RAM/)
  send([row], 2, false, undefined, {capacity: {...unknown, gpus: []}})
  assert.match(summary(), /None reported/)
  send([row], 3, false, undefined, {capacity: {...unknown, gpus: null}})
  assert.match(summary(), /Unknown/)
  send([row], 4, false, undefined, {capacity: null})
  send([row], 3, false, undefined, {capacity})
  assert(get('capacity-result').hidden)
  assert.match(get('capacity-status').textContent, /unavailable/)
  assert.equal(summary(), '')
  assert(!get('metrics').hidden)
})

test('malformed capacity never replaces CPU or discloses anything from the payload', () => {
  const {get, send} = page()
  const changes = [{name: 'machine'}, {fit: 'yes'}, {ramMiB: -1}, {diskFreeMiB: 999999},
    {commitFreeMiB: 2 ** 40 + 1}, {capacityMiB: null}, {capacityMiB: 4096}, {memory: 'unified'},
    {gpus: null}, {gpus: []}, {gpus: [null]}, {gpus: Array(17).fill(capacity.gpus[0])},
    {gpus: [{...capacity.gpus[0], vendor: 'constructor'}]}, {gpus: [{...capacity.gpus[0], serial: 'identifier'}]}]
  changes.forEach((delta, i) => {
    send([row], i + 1, false, undefined, {capacity: {...capacity, ...delta}})
    assert(get('capacity-result').hidden)
    assert.equal(get('graphics').children.length, 0)
    assert.equal(get('system').children.length, 0)
    assert(!get('metrics').hidden)
  })
})
