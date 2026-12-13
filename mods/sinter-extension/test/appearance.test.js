'use strict'

const test = require('node:test')
const assert = require('node:assert/strict')
const { crc32, deflateSync } = require('node:zlib')
const { createAppearance } = require('../appearance.js')
const { surfaces, decorate, rules } = require('../themeSurfaces.js')
const { palette } = require('../themeColors.js')
const { themes, roles, page } = require('../../build/palette.json')
const inks = palette({ themes, roles, page }, require('../../build/theme-template.json').colors)
const theme = {
  version: 1, id: 'custom-0123456789abcdef', name: 'Local cyan', base: 'orbit',
  colors: Object.fromEntries(Object.entries(roles).map(([role, values]) => [role, values.orbit])),
}
const remove = { kind: 'remove', id: theme.id }
const save = { kind: 'save', theme }
const use = { kind: 'use', id: 'dark' }

// A blank 192px RGBA thumbnail. Flip only the IDAT checksum for a near-valid negative control.
function thumbnail(bad = false) {
  const data = Buffer.concat([Buffer.from('IDAT'), deflateSync(Buffer.alloc(192 * 769))])
  const png = Buffer.alloc(data.length + 53)
  png.write('89504e470d0a1a0a0000000d49484452000000c0000000c0080600000052dc6c07', 'hex')
  png.writeUInt32BE(data.length - 4, 33)
  png.set(data, 37)
  png.writeUInt32BE(crc32(data), png.length - 16)
  if (bad) png[png.length - 16] ^= 1
  png.write('0000000049454e44ae426082', png.length - 12, 'hex')
  return 'data:image/png;base64,' + png.toString('base64')
}

function fixture(t) {
  const settings = [], store = new Map()
  const f = { source: { folder: {}, root: '/fiction/one', stamp: 'first' }, store,
    editor: 'Sinter Light', dialogs: [], writes: [], notices: 0 }
  const host = {
    workspace: { getConfiguration: () => ({
      get: key => key === 'workbench.colorTheme' ? f.editor : undefined,
      update: (...args) => settings.push(args),
    }) },
    window: { showWarningMessage: async (...args) => { f.dialogs.push(args); return f.answer } },
  }
  const workspaceState = {
    get: key => structuredClone(store.get(key)),
    update: async (key, value) => {
      f.writes.push(key)
      store.set(key, structuredClone(value))
      return f.commit
    },
  }
  const service = createAppearance(host, { workspaceState }, () => inks, () => f.source)
  f.service = service
  f.read = service.current
  f.change = (message, before = f.read()) => service.change(before, { revision: before.view.revision, ...message })
  f.listener = service.subscribe(() => f.notices++)
  t.after(() => { service.dispose(); assert.deepEqual(settings, []) })
  return f
}

test('new built-ins keep older copies, active IDs and art without renaming data on an unrelated write', async t => {
  for (const name of ['Light Side', 'Sinter Light Side', 'DARK   SIDE', 'Sinter Dark Side']) {
    const f = fixture(t), key = f.read().key
    const image = thumbnail()
    const old = { ...theme, name }
    const occupied = { ...theme, id:'custom-1111111111111111', name:'Personal ' + name.replace(/ +/g, ' ') }
    f.store.set(key, { revision:'1'.repeat(48), image, selected:old.id, themes:[old, occupied] })
    const recovered = f.read().view
    assert.equal(recovered.active, old.id)
    assert.equal(recovered.base, old.base)
    assert.equal(recovered.image, image)
    assert.equal(recovered.themes[0].name, occupied.name + ' 2')
    assert.deepEqual(recovered.page, inks.page(theme))
    assert.deepEqual(f.writes, [])
    assert.throws(() => inks.validate(old))
    assert.throws(() => inks.collection([old]))
    await assert.rejects(f.change({kind:'save', theme:old}))
    await f.change({kind:'use',id:'lightside'})
    assert.equal(f.read().view.active, 'lightside')
    assert.deepEqual(f.store.get(key).themes, [old,occupied])
    await f.change({kind:'use',id:old.id})
    assert.equal(f.read().view.active, old.id)
    await f.change({kind:'save',theme:{...old, name:'Frost'}})
    assert.equal(f.store.get(key).themes[0].name,'Frost')
    assert.equal(f.read().view.image,image)
  }
})

test('storage recovery still rejects invalid or conflicting copies and older reserved names', t => {
  for (const bad of [{...theme,name:'SW'}, {...theme,name:'Light Side',base:'lightside'},
    {...theme,name:'Dark Side',colors:{...theme.colors,text:'invalid'}}]) {
    assert.throws(()=>inks.restore([bad]))
  }
  assert.throws(()=>inks.restore([{...theme,name:'Light Side'},
    {...theme,id:'custom-1111111111111111',name:'LIGHT   SIDE'}]))
})

test('separate roots and replacement stamps isolate copies, images and pending edits', async t => {
  const f = fixture(t), first = f.source
  const image = thumbnail()
  await f.change(save)
  await f.change({ kind: 'image', image })
  const saved = f.read()
  assert.equal(saved.view.image, image)
  assert.deepEqual(saved.view.themes, [theme])
  for (const next of [{ ...first, root: '/fiction/two', folder: {} }, { ...first, stamp: 'second' }]) {
    f.source = next
    const other = f.read()
    assert.notEqual(other.key, saved.key)
    assert.deepEqual([other.view.selected, other.view.themes, other.view.image], [null, [], null])
    await f.change(use)
  }
  assert.equal(f.store.size, 3)
  for (const next of [undefined, { ...first, folder: {} }]) {
    f.source = next
    assert.equal(f.read(saved), undefined)
    await assert.rejects(f.change(use, saved))
  }
  f.source = first
  assert.deepEqual(f.read(), saved)
  assert.equal(f.writes.length, 4)
})

test('activate, follow the editor and delete only a confirmed local copy', async t => {
  const f = fixture(t)
  assert.equal(f.read().view.active, 'light')
  await f.change(save)
  const { active, base, page, editor } = f.read().view
  assert.deepEqual([active, base, page, editor], [theme.id, 'orbit', inks.page(theme), inks.editor(theme)])
  await f.change(use)
  assert.equal(f.read().view.active, 'dark')
  await f.change({ kind: 'follow' })
  f.editor = 'Sinter SW'
  assert.equal(f.read().view.active, 'sw')
  await f.change({ kind: 'use', id: theme.id })
  const before = f.read()
  await assert.rejects(f.change(remove))
  assert.equal(f.dialogs[0][1].modal, true)
  assert.ok(f.dialogs[0][0].includes(theme.name))
  assert.equal(f.dialogs[0][2], 'Delete Copy')
  assert.deepEqual(f.read(), before)
  f.answer = 'Delete Copy'
  await f.change(remove)
  const view = f.read().view
  assert.deepEqual([view.themes, view.selected, view.active, view.page, view.editor], [[], null, 'sw', null, null])
  assert.equal(f.writes.length, 5)
  assert.equal(f.notices, 5)
})

test('stale messages, old snapshots and overlapping edits cannot win a pending confirmation', async t => {
  const f = fixture(t), empty = f.read()
  await f.change(save)
  const saved = f.read()
  assert.notEqual(saved.view.revision, empty.view.revision)
  await assert.rejects(f.change({ ...use, revision: empty.view.revision }))
  await assert.rejects(f.change({ ...use, revision: saved.view.revision }, empty))
  const modal = Promise.withResolvers()
  f.answer = modal.promise
  const pending = f.change(remove)
  assert.equal(f.dialogs.length, 1)
  await assert.rejects(f.change(use))
  const newer = { ...f.store.get(saved.key), revision: empty.view.revision, selected: 'light' }
  f.store.set(saved.key, newer)
  modal.resolve('Delete Copy')
  await assert.rejects(pending)
  assert.deepEqual(f.store.get(saved.key), newer)
  assert.equal(f.writes.length, 1)
  assert.equal(f.notices, 1)
  await f.change(use)
})

test('a late storage completion cannot report success in a replacement project', async t => {
  const f = fixture(t), first = f.read(), gate = Promise.withResolvers()
  f.commit = gate.promise
  const pending = f.change(save)
  assert.equal(f.read().view.active, theme.id)
  f.commit = undefined
  await assert.rejects(f.change(use))
  f.source = { ...f.source, stamp: 'replacement' }
  gate.resolve()
  await assert.rejects(pending)
  assert.deepEqual(f.writes, [first.key])
  assert.equal(f.read().view.selected, null)
  assert.equal(f.notices, 0)
})

test('recheck the binding and disposal after confirmation, before any write', async t => {
  for (const close of [false, true]) {
    const f = fixture(t)
    await f.change(save)
    const before = f.read()
    f.answer = 'Delete Copy'
    const pending = f.change(remove)
    if (close) f.service.dispose()
    else f.source = { ...f.source, folder: {} }
    await assert.rejects(pending)
    assert.equal(f.read(before), undefined)
    await assert.rejects(f.change(use, before))
    assert.equal(f.writes.length, 1)
    assert.equal(f.notices, 1)
  }
})

test('invalid messages and damaged storage never supply colours, thumbnails or write targets', async t => {
  const f = fixture(t), before = f.read()
  const bad = { ...theme, colors: { ...theme.colors, accent: 'red' } }, image = thumbnail(true)
  for (const input of [{ kind: 'save', theme: bad }, { kind: 'image', image }, { ...use, extra: true },
    { kind: 'use', id: theme.id }, { kind: 'remove', id: 'dark' }]) await assert.rejects(f.change(input))
  for (const damage of [{ image }, { themes: [bad] }, { selected: theme.id }, { revision: '' }, { extra: 1 }]) {
    f.store.set(before.key, { revision: before.view.revision, themes: [], selected: null, image: null, ...damage })
    assert.equal(f.read(), undefined)
    await assert.rejects(f.change(use, before))
  }
  assert.deepEqual([f.writes, f.dialogs, f.notices], [[], [], 0])
})

test('panel decoration and refresh expose only validated colour rules and clear on follow', async t => {
  const nonce = 'a'.repeat(48)
  const html = '<head><meta content="default-src \'none\'; style-src vscode; script-src \'nonce-' + nonce + '\'"></head>'
  assert.throws(() => decorate('<head></head>', null))
  assert.throws(() => rules({ '--bad': '#ffffff' }))
  assert.throws(() => rules({ '--vscode-test': '#112233;other' }))
  const f = fixture(t), messages = []
  const panels = surfaces(f.service, () => html)
  const web = { postMessage: async msg => { messages.push(msg); return true } }
  f.service.subscribe(panels.refresh)
  await f.change(save)
  await f.change({ kind: 'image', image: thumbnail() })
  const css = rules(inks.editor(theme)), painted = panels.paint({}, web, {})
  assert.ok(css.includes('--vscode-selection-background:'))
  assert.ok(painted.includes("style-src 'nonce-" + nonce + "'"))
  assert.ok(painted.includes('<style id="sinterPalette" nonce="' + nonce + '">:root{' + css + '}</style>'))
  for (const value of [theme.name, theme.id, 'data:image']) assert.ok(!painted.includes(value))
  panels.refresh()
  f.listener.dispose()
  await f.change({ kind: 'follow' })
  panels.clear()
  await f.change(use)
  assert.deepEqual(messages, [{ kind: 'sinterPalette', rules: css }, { kind: 'sinterPalette', rules: '' }])
  assert.equal(f.notices, 2)
})
