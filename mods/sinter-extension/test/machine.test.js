'use strict'

const {test} = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const {machineArgs, parseReading, capacityArgs, parseCapacity} = require('../workspaceRuntime.js')
const {machine} = require('../machine.js')
const project = 'b'.repeat(64)
const sample = {t: 1893456000, cpu: 14.5, totalMiB: 8192, freeMiB: 512}

test('only a project binding goes to the sampler and four measurements come back', () => {
  assert.deepEqual(machineArgs(project), ['machine', '--bound', project])
  for (const token of ['', 'x', project + '0', '../other', '--help']) assert.throws(() => machineArgs(token))
  for (const change of [{}, {cpu: 0, freeMiB: 0}, {cpu: null}, {cpu: 100, freeMiB: null, totalMiB: null}]) {
    const row = {...sample, ...change}
    assert.deepEqual(parseReading(JSON.stringify(row)), row)
  }
  for (const change of [{host: 'local'}, {id: 'x'}, {t: false}, {t: 0}, {t: 253402300800}, {t: 1.5},
    {cpu: '1'}, {cpu: -1}, {cpu: true}, {cpu: 101}, {cpu: undefined}, {freeMiB: 9000}, {totalMiB: '8192'},
    {totalMiB: 0}, {freeMiB: -1}, {freeMiB: 1.1}, {totalMiB: 2 ** 31}, {totalMiB: null}, {freeMiB: null}]) {
    assert.throws(() => parseReading(JSON.stringify({...sample, ...change})))
  }
  for (const raw of ['{}', '[]', 'null', '{', '5', '']) assert.throws(() => parseReading(raw))
})

const turn = () => new Promise(resolve => setImmediate(resolve))
function fixture() {
  const folder = {root: 'fixture'}
  const f = {panels: [], messages: [], calls: [], valid: true, row: sample}
  f.env = {}
  const api = {ViewColumn: {One: 1}, Uri: {joinPath: (...items) => path.join(...items)}, env: f.env,
    window: {createWebviewPanel(id, title, col, options) {
      assert.equal(id, 'sinter.machine')
      assert.equal(col, 1)
      assert(!options.enableForms && !options.enableCommandUris)
      assert.deepEqual(options.localResourceRoots, [path.join('base', 'resources', 'machine')])
      const p = {revealed: 0, end: false, reveal() {this.revealed++}, visible: true,
        onDidChangeViewState(fn) { p.view = fn; return {dispose() { p.view = undefined }} },
        webview: {
          postMessage: async msg => {
            if (f.loss === 'reject') throw new Error('gone')
            if (f.loss === 'false') return false
            f.messages.push(msg)
            return true
          },
          onDidReceiveMessage(fn) { p.handle = fn; return {dispose() { p.end = true }} },
        },
        onDidDispose(fn) {p.dispose = fn},
      }
      f.panels.push(p)
      return p
    }}}
  f.checks = []
  const client = {capacity: async (bound, signal, pin) => {
    assert.equal(bound, folder)
    assert.equal(pin, project)
    f.checks.push(signal)
    if (f.failCheck) throw new Error('private details')
    return f.checkResult ?? inventory
  }, machine: async (bound, signal, pin) => {
    assert.equal(bound, folder)
    assert.equal(pin, project)
    f.calls.push(signal)
    if (f.error) throw new Error('private details')
    return f.row
  }}
  const manager = machine(api, {extensionUri: 'base'}, client, b => f.valid && b === folder, () => '<main>')
  f.show = () => manager.show(folder, project)
  f.close = () => manager.dispose()
  f.send = async data => {f.panels.at(-1).handle(data); await turn()}
  f.ready = () => f.send({kind: 'ready'})
  f.refresh = () => f.send({kind: 'refresh', revision: f.messages.at(-1).revision})
  return f
}

test('one foreground sample on open, then only current explicit refreshes', async () => {
  const f = fixture()
  f.show()
  f.show()
  assert.equal(f.panels.length, 1)
  assert.equal(f.panels[0].revealed, 1)
  for (const input of [null, [], 'ready', {kind: 'ready', extra: 1}, {kind: 'refresh', revision: 0}]) await f.send(input)
  assert.equal(f.calls.length, 0)
  await f.ready()
  assert.deepEqual(f.messages, [{kind: 'machine', revision: 1, warming: false, samples: [sample]}])
  for (const input of [{kind: 'ready'}, {kind: 'refresh', revision: 1}, {kind: 'refresh', revision: 2, command: 'x'},
    {kind: 'refresh'}, {kind: 'refresh', revision: '2'}]) await f.send(input)
  assert.equal(f.calls.length, 1)
  await f.refresh()
  assert.equal(f.calls.length, 2)
  assert.deepEqual(f.messages.at(-1).samples, [sample])
})

test('recover a missed response on the next click without duplicating the sample', async () => {
  for (const mode of ['reject', 'false']) {
    const f = fixture()
    f.show()
    await f.ready()
    f.loss = mode
    f.row = {...sample, t: sample.t + 1}
    await f.refresh()
    assert.equal(f.messages.length, 1)
    f.loss = undefined
    await f.refresh()
    assert.equal(f.calls.length, 2)
    assert.deepEqual(f.messages.at(-1).samples, [sample, f.row])
    await f.refresh()
    assert.equal(f.calls.length, 3)
  }
})

test('60 readings, no duplicates, clock changes cannot leave future data and errors reveal nothing', async () => {
  const f = fixture()
  f.show()
  await f.ready()
  for (let i = 1; i <= 65; i++) {
    f.row = {...sample, t: sample.t + i}
    await f.refresh()
  }
  const last = f.messages.at(-1)
  assert.equal(last.samples.length, 60)
  assert.equal(last.samples[0].t, sample.t + 6)
  f.row = {...sample, cpu: 0}
  await f.refresh()
  assert.deepEqual(f.messages.at(-1).samples, [f.row])
  f.error = true
  await f.refresh()
  assert.deepEqual(f.messages.at(-1), {kind: 'machine', revision: 68, warming: false, samples: []})
  f.error = false
  await f.refresh()
  assert.deepEqual(f.messages.at(-1).samples, [f.row])
})

test('changing folders or closing cancels the sample and reopening starts empty', async () => {
  const f = fixture()
  f.env.remoteName = 'remote'
  f.show()
  assert.equal(f.panels.length, 0)
  delete f.env.remoteName
  f.show()
  let resolve
  f.row = new Promise(done => {resolve = done})
  await f.ready()
  await f.ready()
  assert.equal(f.calls.length, 1)
  f.close()
  assert(f.panels[0].end && f.calls[0].aborted)
  f.row = {...sample, t: sample.t + 1}
  f.show()
  await f.ready()
  resolve(sample)
  await turn()
  assert.equal(f.messages.length, 1)
  assert.deepEqual(f.messages[0].samples, [f.row])
  f.row = new Promise(done => {resolve = done})
  await f.refresh()
  f.valid = false
  resolve(sample)
  await turn()
  assert.equal(f.messages.length, 1)
  assert.equal(f.panels.at(-1).end, true)
  await f.refresh()
  assert.equal(f.calls.length, 3)
})

test('a stale local binding cannot leave a visible panel behind on the next request', async () => {
  const f = fixture()
  f.show()
  await f.ready()
  f.valid = false
  await f.refresh()
  assert.equal(f.panels.at(-1).end, true)
  assert.equal(f.calls.length, 1)
})

function clock(t) {
  t.mock.timers.enable({apis: ['setTimeout', 'Date'], now: 1000})
  return async ms => { t.mock.timers.tick(ms); await turn() }
}

test('watch needs an explicit current request and stops within ten minutes without catch-up', async t => {
  const tick = clock(t)
  const f = fixture()
  f.show()
  await f.ready()
  const start = {kind: 'watch', revision: 1}
  for (const bad of [{...start, revision: 0}, {...start, delay: 1}, {...start, revision: '1'}]) await f.send(bad)
  await tick(600000)
  assert.equal(f.calls.length, 1)
  await f.send(start)
  assert.equal(f.messages.at(-1).remaining, 40)
  await f.send(start)
  await f.refresh()
  assert.equal(f.calls.length, 1)
  await tick(14999)
  assert.equal(f.calls.length, 1)
  f.row = {...sample, t: sample.t+15}
  await tick(1)
  assert.equal(f.messages.at(-1).remaining, 39)
  assert.equal(f.messages.at(-1).samples.length, 2)
  await tick(610000)
  assert.equal(f.messages.at(-1).remaining, undefined)
  assert.equal(f.calls.length, 2)
  f.close()
})

test('watch never overlaps, stale stop can cancel an active read, no late reply', async t => {
  const tick = clock(t)
  const f = fixture()
  f.show()
  await f.ready()
  await f.send({kind:'watch',revision:1})
  await tick(15000)
  let release
  f.row = new Promise(done => {release=done})
  await tick(15000)
  await tick(45000)
  assert.equal(f.calls.length,3)
  await f.send({kind:'stop',revision:2})
  assert(f.calls.at(-1).aborted)
  assert.equal(f.messages.at(-1).remaining,undefined)
  const count=f.messages.length
  release({...sample,t:sample.t+99})
  await tick(50000)
  assert.equal(f.messages.length,count)
  assert.equal(f.calls.length,3)
  f.close()
})

test('hide, disposal, sampler error and trust loss cancel a watch permanently', async t => {
  const tick = clock(t)
  for (const end of ['hide','close','error','binding','remote']) {
    const f = fixture()
    f.show()
    await f.ready()
    const p = f.panels[0]
    await f.send({kind:'watch', revision:1})
    if(end==='hide'){
      p.visible = false
      p.view()
      await f.send({kind:'watch',revision:f.messages.at(-1).revision})
      p.visible = true
      p.view()
    } else if(end==='close') f.close()
    else if(end==='error') f.error = true
    else if(end==='binding') f.valid = false
    else f.env.remoteName='remote'
    await tick(15000)
    await tick(15000)
    assert.equal(f.calls.length,end==='error'?2:1)
    if(end==='error'||end==='hide') assert.equal(f.messages.at(-1).remaining,undefined)
    else assert(p.end)
    f.close()
  }
})

test('lost frames stop watching and a stale Stop button can restore the UI', async t => {
  const tick = clock(t)
  for (const mode of ['reject', 'false']) {
    const f = fixture()
    f.show()
    await f.ready()
    await f.send({kind: 'watch', revision: 1})
    f.loss = mode
    await tick(15000)
    await tick(15000)
    assert.equal(f.calls.length, 2)
    assert.equal(f.messages.at(-1).remaining, 40)
    f.loss = undefined
    await f.send({kind: 'stop', revision: 2})
    assert.equal(f.messages.at(-1).remaining, undefined)
    assert.equal(f.messages.at(-1).revision, 4)
    assert.equal(f.calls.length, 2)
    f.close()
  }
})

test('normal watch stops on the deadline and retains recent samples for comparison', async t => {
  const tick = clock(t)
  const f = fixture()
  f.show()
  await f.ready()
  await f.send({kind:'watch',revision:1})
  for(let i=1;i<=41;i++){
    f.row={...sample,t:sample.t+i*15}
    await tick(15000)
  }
  assert.equal(f.calls.length,40)
  assert.equal(f.messages.at(-1).samples.length,40)
  assert.equal(f.messages.at(-1).remaining,undefined)
  f.close()
})

const inventory = {
  ramMiB: 16384, freeMiB: 4096, commitFreeMiB: 24576, diskMiB: 512000, diskFreeMiB: 452000,
  memory: 'dedicated', capacityMiB: 8192, gpus: [{vendor: 'nvidia', totalMiB: 8192, freeMiB: null}], fit: 'unmeasured',
}

test('capacity accepts only the fixed, nonidentifying hardware report', () => {
  assert.deepEqual(capacityArgs(project), ['capacity', '--bound', project])
  for (const token of ['', 'x', project + '0', '../other', '--help']) assert.throws(() => capacityArgs(token))
  const read = delta => parseCapacity(JSON.stringify({...inventory, ...delta}))
  const gpu = inventory.gpus[0]
  const empty = {memory: 'unknown', capacityMiB: null}
  for (const delta of [{}, {gpus: [gpu, gpu]}, {gpus: [], ...empty}, {gpus: null, ...empty},
    {memory: 'unified', capacityMiB: inventory.ramMiB, gpus: []},
    {gpus: [gpu, {vendor: 'other', totalMiB: null, freeMiB: null}]},
    {ramMiB: null, freeMiB: null, diskMiB: null, diskFreeMiB: null, commitFreeMiB: null},
    {freeMiB: 0, diskFreeMiB: 0, commitFreeMiB: 0, gpus: [{...gpu, freeMiB: 0}]}]) {
    assert.deepEqual(read(delta), {...inventory, ...delta})
  }
  for (const delta of [{name: 'private'}, {freeMiB: 999999}, {ramMiB: -1}, {ramMiB: null},
    {ramMiB: 2 ** 40 + 1}, {freeMiB: 2.5}, {commitFreeMiB: true}, {diskFreeMiB: 1000000}, {diskMiB: 0},
    {diskFreeMiB: undefined}, {capacityMiB: 0}, {fit: 'yes'}, {memory: 'unified'}, {memory: 'unknown'},
    {memory: 'other'}, {gpus: 'unknown'}, {gpus: null}, {gpus: []}, {gpus: [null]}, {gpus: Array(17).fill(gpu)},
    {gpus: [gpu, gpu], capacityMiB: 16384}, {gpus: [{...gpu, serial: 'id'}]}, {gpus: [{...gpu, vendor: 'host'}]},
    {gpus: [{...gpu, freeMiB: 99999}]}, {gpus: [{...gpu, freeMiB: -2}]},
    {gpus: [{vendor: 'other', totalMiB: null, freeMiB: 0}], ...empty}]) {
    assert.throws(() => read(delta))
  }
  for (const raw of ['{}', '[]', 'null', '{', '5', '']) assert.throws(() => parseCapacity(raw))
})

test('capacity only on an explicit current request, kept apart from readings', async () => {
  const f = fixture()
  f.show()
  const ask = revision => f.send({kind: 'capacity', revision})
  await ask(0)
  await f.ready()
  assert.equal('capacity' in f.messages.at(-1), false)
  await f.send({kind: 'capacity', revision: 1, args: 'extra'})
  await ask(99)
  assert.equal(f.checks.length, 0)
  await ask(1)
  assert.deepEqual(f.messages.at(-1).capacity, inventory)
  assert.equal(f.calls.length, 1)
  assert.equal(f.messages.at(-1).samples.length, 1)
  await f.refresh()
  assert.deepEqual(f.messages.at(-1).capacity, inventory)
  assert.equal(f.checks.length, 1)
  await ask(1)
  assert.equal(f.checks.length, 1)
  f.failCheck = true
  await ask(f.messages.at(-1).revision)
  assert.equal(f.messages.at(-1).capacity, null)
  assert.equal(f.messages.at(-1).samples.length, 1)
  assert(!JSON.stringify(f.messages).includes('private'))
  f.close()
  f.show()
  await f.ready()
  assert.equal('capacity' in f.messages.at(-1), false)
})

test('watch, hidden panels and suspended bindings cannot trigger capacity checks', async t => {
  clock(t)
  const f = fixture()
  f.show()
  await f.ready()
  await f.send({kind: 'watch', revision: 1})
  await f.send({kind: 'capacity', revision: f.messages.at(-1).revision})
  await f.send({kind: 'stop', revision: 1})
  f.panels[0].visible = false
  f.panels[0].view()
  await f.send({kind: 'capacity', revision: f.messages.at(-1).revision})
  f.panels[0].visible = true
  f.valid = false
  await f.send({kind: 'capacity', revision: f.messages.at(-1).revision})
  assert.equal(f.checks.length, 0)
})

test('late capacity results stay discarded after hide, disposal and project changes', async () => {
  for (const outcome of ['hide', 'close', 'switch']) {
    const f = fixture()
    f.show()
    await f.ready()
    f.checkResult = new Promise(resolve => { f.accept = resolve })
    await f.send({kind: 'capacity', revision: 1})
    await f.send({kind: 'capacity', revision: 1})
    assert.equal(f.checks.length, 1)
    if (outcome === 'hide') {
      f.panels[0].visible = false
      f.panels[0].view()
    } else if (outcome === 'close') f.close()
    else f.valid = false
    f.accept(inventory)
    await turn()
    if (outcome !== 'switch') assert(f.checks[0].aborted)
    assert(f.messages.every(row => !('capacity' in row)))
  }
})

test('revealing the panel releases a hidden or interrupted request without sampling again', async () => {
  for (const early of [true, false]) {
    const f = fixture()
    f.show()
    await f.ready()
    const p = f.panels[0]
    f.checkResult = new Promise(resolve => { f.accept = resolve })
    if (early) await f.send({kind: 'capacity', revision: 1})
    f.loss = 'false'
    p.visible = false
    p.view()
    if (!early) await f.send({kind: 'capacity', revision: 1})
    assert.equal(f.messages.length, 1)
    f.loss = undefined
    p.visible = true
    p.view()
    await turn()
    assert.equal(f.messages.length, 2)
    assert(f.messages.at(-1).revision > 1)
    assert.equal(f.checks.length, Number(early))
    assert.equal(f.calls.length, 1)
    f.accept(inventory)
    await turn()
    assert(!('capacity' in f.messages.at(-1)))
    await f.send({kind: 'capacity', revision: f.messages.at(-1).revision})
    assert.deepEqual(f.messages.at(-1).capacity, inventory)
    f.close()
  }
})
