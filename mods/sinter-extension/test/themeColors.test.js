'use strict'

const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { palette } = require('../themeColors')
const { themes, roles, page } = require('../../build/palette.json')
const { colors } = require('../../build/theme-template.json')
const registry = { themes, roles, page }
const p = palette(registry, colors)

function copy(base = 'sinter', i = 1) {
  return {
    version: 1, id: 'custom-' + i.toString(16).padStart(16, '0'), name: 'Copy ' + i, base,
    colors: Object.fromEntries(Object.entries(roles).map(([role, values]) => [role, values[base]])),
  }
}

function hex(value) {
  if (value.startsWith('#')) return value
  const [r, g, b, a] = value.match(/[\d.]+/g).map(Number)
  return '#' + [r, g, b, Math.round(a * 255)].map(n => n.toString(16).padStart(2, '0')).join('')
}

test('every base and its copy reproduce the generated page and VS Code colours', () => {
  const css = fs.readFileSync(path.join(__dirname, '../../coordinator/dashboard/style.css'), 'utf8')
  const installed = require('../package.json').contributes.themes
  for (const [base, { label }] of Object.entries(themes)) {
    const selector = base === 'sinter' ? ':root {' : `:root[data-theme="${base}"] {`
    const block = css.split(selector)[1].split('}')[0]
    const expected = {}
    for (const [, key, value] of block.matchAll(/(--[\w-]+): ([^;]+);/g)) {
      if (Object.hasOwn(page, key)) expected[key] = hex(value)
    }
    assert.equal(Object.keys(expected).length, 27)
    const name = base === 'sinter' ? label : 'Sinter ' + label
    const theme = require('../' + installed.find(entry => entry.label === name).path)
    const vars = Object.fromEntries(Object.entries(theme.colors).map(([k, v]) => ['--vscode-' + k.replaceAll('.', '-'), v]))
    for (const value of [base, copy(base)]) {
      assert.deepEqual(p.page(value), expected)
      assert.deepEqual(p.editor(value), vars)
    }
  }
})

test('edits reach only colour variables and retain alpha and base layout', () => {
  const t = copy('orbit')
  t.colors.accent = '#193B72'
  assert.equal(p.page(t)['--accent'], '#193B72')
  assert.equal(p.page(t)['--tint-accent'], t.colors.select)
  assert.equal(p.page(t)['--glow-tint'], '#193B7200')
  assert.equal(p.editor(t)['--vscode-selection-background'], '#193B7240')
  assert.equal(p.editor(t)['--vscode-widget-shadow'], '#00000080')
  assert.notEqual(p.page('orbit')['--accent'], t.colors.accent)
})

test('save is a pure append or exact-ID replacement, including at the limit', () => {
  let list = []
  for (let i = 1; i <= 32; i++) list = p.save(list, copy('light', i))
  const edit = { ...copy('dark', 2), name: 'A'.repeat(39) + '-' }
  const next = p.save(list, edit)
  assert.deepEqual(next, [list[0], edit, ...list.slice(2)])
  next[1].colors.text = next[0].colors.text = 'invalid'
  assert.deepEqual(list[0], copy('light'))
  assert.deepEqual(list[1], copy('light', 2))
  assert.deepEqual(edit.colors, copy('dark').colors)
  assert.throws(() => p.save(list, copy('dark', 33)))
  assert.throws(() => p.collection([...list, copy('dark', 33)]))
  assert.throws(() => p.save(list, { ...edit, name: 'COPY   1' }))
  assert.throws(() => p.save([{ ...edit, version: 0 }], edit))
  assert.throws(() => p.collection([edit, copy('orbit', 2)]))
  assert.throws(() => p.collection([edit, { ...copy(), name: edit.name }]))
})

test('reject stale shapes, built-in edits, extra fields, coercion and CSS input', () => {
  const t = copy()
  for (const name of ['Orbit', 'sINTER', 'Sinter  SW', '  X', 'x ', '-xx', 'x\n', 'Å', 'a'.repeat(41), ['ab']]) {
    assert.throws(() => p.validate({ ...t, name }))
  }
  const { red, ...missing } = t.colors
  for (const change of [
    { version: '1' }, { version: 2 }, { active: true }, { id: 'sinter' }, { id: t.id.toUpperCase() },
    { base: '__proto__' }, { base: ['light'] }, { colors: missing }, { colors: { ...t.colors, '--accent': red } },
    ...['#000', '#00000080', '#123456;', 'var(--x)', ['#000000']].map(ghost => ({ colors: { ...t.colors, ghost } })),
  ]) assert.throws(() => p.save([], { ...t, ...change }))
  for (const bad of [null, 'constructor', 'custom-0000000000000001', 1, false, {}, [], Object.create(t)]) {
    assert.throws(() => p.page(bad))
    assert.throws(() => p.editor(bad))
  }
})

test('enforce Studio contrast for text, marks, washes and on-fill before rendering or saving', () => {
  for (const [fg, bg] of [['text', 'select'], ['teal', 'raised'], ['accentbright', 'onfill'],
    ['queued', 'plot'], ['amber', 'pendingwash'], ['accent', 'onfill'], ['strong', 'plot'], ['disabled', 'chrome']]) {
    const t = copy()
    t.colors[fg] = t.colors[bg]
    assert.throws(() => p.save([], t))
    assert.throws(() => p.collection([t]))
    assert.throws(() => p.page(t))
    assert.throws(() => p.editor(t))
  }
})

test('text and marks straddling their respective thresholds are checked without rounding', () => {
  const t = copy()
  t.colors.chrome = '#0d1012'
  t.colors.plot = t.colors.ground = '#060709'
  for (const [key, fail, pass] of [['queued', '#5f5f5f', '#606060'], ['disabled', '#7a7a7a', '#7b7b7b']]) {
    t.colors[key] = fail
    assert.throws(() => p.validate(t))
    t.colors[key] = pass
    assert.deepEqual(p.validate(t), t)
  }
})

test('no accessors, proxy traps, hidden data, sparse arrays or exotic prototypes', () => {
  let calls = 0
  function trap() { calls++; throw Error('unexpected read') }
  const proxy = value => new Proxy(value, { get: trap, getPrototypeOf: trap, ownKeys: trap })
  const getter = (obj, key) => Object.defineProperty(obj, key, { get: trap, enumerable: true })
  for (const bad of [proxy(copy()), getter(copy(), 'id'), Object.defineProperty(copy(), 'hidden', { value: 1 }),
    { ...copy(), colors: getter(copy().colors, 'text') }, { ...copy(), colors: proxy(copy().colors) },
    { ...copy(), [Symbol()]: 1 }, Object.assign(new Date(), copy())]) assert.throws(() => p.validate(bad))
  for (const bad of [proxy([copy()]), getter([copy()], 0), new Array(1), null, {}, Object.assign([], { extra: 1 })]) {
    assert.throws(() => p.collection(bad))
  }
  assert.equal(calls, 0)
})

test('bad bridge data fails closed and input mutation cannot inject tokens later', () => {
  const r = structuredClone(registry)
  const e = { ...colors }
  const safe = palette(r, e)
  e.focusBorder = 'url(other)'
  r.page['--tint-ghost'].alpha = 2
  r.roles.ground.dark = 'bad'
  assert.deepEqual(safe.page('dark'), p.page('dark'))
  assert.deepEqual(safe.editor('dark'), p.editor('dark'))
  assert.throws(() => palette(registry, e))
  assert.throws(() => palette(registry, { ...colors, 'color;': '{text}' }))
  assert.throws(() => palette(registry, { ...colors, foreground: '{unknown}' }))
  assert.throws(() => palette({ ...registry, page: { ...page, '--accent': { role: 'accent', alpha: 2 } } }, colors))
})
