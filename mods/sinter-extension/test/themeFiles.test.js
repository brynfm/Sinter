'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const { selection, publishTheme, script, themeRoots } = require('../themeFiles.js')
const { boardIn, themeScript, editorTheme, knownTheme } = require('../board.js')
const { palette } = require('../themeColors.js')
const { themes, roles, page } = require('../../build/palette.json')
const inks = palette({ themes, roles, page }, require('../../build/theme-template.json').colors)
const fallback = themeScript('Sinter SW')
const theme = { version: 1, id: 'custom-ca1100d0cab005e0', name: 'Field kit', base: 'orbit',
  colors: Object.fromEntries(Object.entries(roles).map(([key, c]) => [key, c.orbit])) }
const custom = root => ({ folder: { root }, view: {
  base: theme.base, selected: theme.id, page: inks.page(theme), editor: inks.editor(theme), image: 'synthetic-photo', themes: [theme],
} })

function project(t) {
  const base = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), 'sinter-test-pages-')))
  t.after(() => fs.rmSync(base, { recursive: true, force: true }))
  const root = path.join(base, 'Quiet')
  const dashboard = boardIn(root)
  const roadmap = path.join(dashboard, '..', 'roadmap')
  const both = [dashboard, roadmap]
  for (const dir of both) {
    fs.mkdirSync(dir, { recursive: true })
    fs.writeFileSync(path.join(dir, 'index.html'), '<!doctype html>')
  }
  return { base, root, dashboard, roadmap, both, state: custom(root) }
}

const target = dir => path.join(dir, 'theme.js')
const load = dir => fs.readFileSync(target(dir), 'utf8')
const verify = (dir, contents) => {
  assert.equal(load(dir), contents)
  assert.deepEqual(fs.readdirSync(dir).sort(), ['index.html', 'theme.js'])
}

test('only a matching dashboard receives the base and page colours, without any other project fields', t => {
  const { base, root, state, dashboard, roadmap } = project(t)
  assert.deepEqual(selection(dashboard, state), { type: 'sinterColors', base: 'orbit', colors: inks.page(theme) })
  assert.equal(selection(roadmap, state), undefined)
  assert.equal(selection(boardIn(base), state), undefined)
  assert.equal(selection(dashboard, custom(path.join(base, 'other', 'Quiet'))), undefined)
  const text = script(dashboard, fallback, state)
  assert.equal(text, themeScript('Sinter Orbit') + 'window.__SINTER_COLORS__ = ' + JSON.stringify(inks.page(theme)) + ';\n')
  for (const value of [root, theme.id, theme.name, state.view.image, '--vscode-']) assert(!text.includes(value))
  const bad = custom(root)
  bad.view.page['--accent'] = '#123456; background:url(x)'
  assert.equal(script(dashboard, fallback, bad), fallback)
  bad.view.base = 'unknown'
  assert.equal(selection(dashboard, bad), undefined)
})

test('browser publication updates both pages and clears the custom selection on follow or a stock choice', t => {
  const { root, state, dashboard, both } = project(t)
  for (const choice of [undefined, state, state]) {
    publishTheme([root], dashboard, fallback, choice)
    for (const dir of both) verify(dir, script(dashboard, fallback, choice))
  }
  const stock = custom(root)
  stock.view = { base: 'light', selected: 'light', page: inks.page('light') }
  publishTheme([root], dashboard, fallback, stock)
  for (const dir of both) verify(dir, themeScript('Sinter Light'))
  publishTheme([root], dashboard, fallback, state)
  publishTheme([root], dashboard, fallback)
  for (const dir of both) verify(dir, fallback)
})

test('no publication through an ancestor, an unrelated setting, a directory link or a linked file', t => {
  const { base, root, state, dashboard, roadmap } = project(t)
  publishTheme([path.join(root, 'part')], dashboard, fallback, state)
  publishTheme([base], dashboard, fallback, state)
  publishTheme([root], roadmap, fallback, state)
  for (const dir of [dashboard, roadmap]) assert(!fs.existsSync(target(dir)))
  const elsewhere = path.join(base, 'outside')
  fs.renameSync(roadmap, elsewhere)
  fs.symlinkSync(elsewhere, roadmap, process.platform === 'win32' ? 'junction' : 'dir')
  fs.writeFileSync(target(elsewhere), fallback)
  fs.linkSync(target(elsewhere), target(dashboard))
  publishTheme([root], dashboard, fallback, state)
  verify(elsewhere, fallback)
  verify(dashboard, fallback)
  assert.equal(fs.statSync(target(dashboard)).nlink, 2)
})

test('a missing page or a user file is left alone, including after read or publish errors', t => {
  const { root, state, dashboard, roadmap } = project(t)
  fs.rmSync(path.join(roadmap, 'index.html'))
  const local = 'window.note = "keep this file";\n'
  fs.writeFileSync(target(dashboard), local)
  publishTheme([root], dashboard, fallback, state)
  verify(dashboard, local)
  assert(!fs.existsSync(target(roadmap)))
  fs.writeFileSync(target(dashboard), fallback)
  const rename = fs.renameSync
  fs.renameSync = function (source, dest, ...args) {
    if (dest === target(dashboard)) throw new Error('synthetic lock')
    return rename(source, dest, ...args)
  }
  try { publishTheme([root], dashboard, fallback, state) }
  finally { fs.renameSync = rename }
  verify(dashboard, fallback)
})

test('neither a virtual path alias nor an unverified remote URI can publish on this machine', t => {
  const { root, dashboard, state, both } = project(t)
  const file = { scheme: 'file', fsPath: root, query: '', fragment: '', authority: '' }
  const context = { extension: { extensionKind: 2 }, extensionUri: { scheme: 'file', authority: '' } }
  function roots(uris, remoteName, isTrusted = true) {
    const workspaceFolders = uris.map(uri => ({ uri }))
    return themeRoots({ workspace: { workspaceFolders, isTrusted }, env: { remoteName } }, context)
  }
  const virtual = { ...file, scheme: 'memfs' }
  for (const changes of [virtual, { authority: 'other' }, { query: 'p' }, { fragment: 'x' }, { scheme: 'git' }]) {
    const denied = roots([{ ...file, ...changes }])
    assert.deepEqual(denied, [])
    publishTheme(denied, dashboard, fallback, state)
  }
  assert.deepEqual(roots([file, virtual]), [])
  assert.deepEqual(roots([file], undefined, false), [])
  assert.deepEqual(roots([file], 'ssh-remote'), [])
  const remote = { ...file, scheme: 'vscode-remote', authority: 'ssh-remote+demo' }
  assert.deepEqual(roots([remote], 'ssh-remote'), [])
  context.extensionUri = { ...remote, authority: 'ssh-remote+other' }
  assert.deepEqual(roots([remote], 'ssh-remote'), [])
  context.extensionUri = remote
  assert.deepEqual(roots([remote], 'ssh-remote'), [root])
  context.extension.extensionKind = 1
  assert.deepEqual(roots([remote], 'ssh-remote'), [])
  for (const dir of both) assert(!fs.existsSync(target(dir)))
  publishTheme(roots([file]), dashboard, fallback, state)
  for (const dir of both) verify(dir, script(dashboard, fallback, state))
})

test('existing unrelated or duplicate keys are never replaced, generated CRLF legacy files can change', t => {
  const { root, dashboard, state, both } = project(t)
  const raw = script(dashboard, fallback, state)
  const colors = JSON.stringify(inks.page(theme))
  assert.deepEqual(Object.keys(JSON.parse(colors)), Object.keys(page))
  assert(raw.includes(colors))
  const other = Object.fromEntries('abcdefghijklmnopqrstuvwxyz'.split('').concat('other').map(k => ['--'+k, '#112233']))
  const duplicate = colors.replace('{', '{"--line":"#110033",')
  for (const foreign of [JSON.stringify(other), duplicate, JSON.stringify(inks.page(theme), null, 1),
    JSON.stringify(Object.fromEntries(Object.entries(inks.page(theme)).reverse()))]) {
    const text = raw.replace(colors, foreign)
    for (const dir of both) fs.writeFileSync(target(dir), text)
    publishTheme([root], dashboard, fallback)
    for (const dir of both) verify(dir, text)
  }
  for (const previous of [raw, themeScript('Sinter Light')]) {
    for (const dir of both) fs.writeFileSync(target(dir), previous.replaceAll('\n', '\r\n'))
    publishTheme([root], dashboard, fallback)
    for (const dir of both) verify(dir, fallback)
  }
})

test('the editor, Studio and browser recognize every built-in theme in the common registry', () => {
  for (const [key, spec] of Object.entries(themes)) {
    assert.equal(knownTheme(key), true)
    const name = key === 'sinter' ? 'Sinter' : 'Sinter ' + spec.label
    assert.equal(editorTheme(name, false), key)
    assert.equal(themeScript(name, true), 'window.__THEME__ = "' + key + '";\n')
  }
  assert.equal(knownTheme('custom-0123456789abcdef'), false)
})
