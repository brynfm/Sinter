'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const { studio } = require('../themeStudio.js')
const { surfaces } = require('../themeSurfaces.js')
const { createAppearance } = require('../appearance.js')
const { markup } = require('../workspace.js')
const inks = require('../../build/palette.json')
const tick = () => new Promise(resolve => setImmediate(resolve))

function fixture(t) {
  const root = fs.realpathSync.native(fs.mkdtempSync(path.join(os.tmpdir(), 'sinter-test-studio-')))
  t.after(() => fs.rmSync(root, { recursive: true, force: true }))
  const dir = path.join(root, 'resources', 'studio')
  fs.mkdirSync(dir, { recursive: true })
  for (const name of ['index.html', 'studio.css', 'client.js']) {
    fs.copyFileSync(path.join(__dirname, '../resources/studio', name), path.join(dir, name))
  }
  for (const name of ['palette.json', 'theme-template.json']) {
    fs.copyFileSync(path.join(__dirname, '../../build', name), path.join(dir, name))
  }
  const f = { dir, messages: [], writes: [], panels: 0, reveals: 0, closes: 0, warnings: 0, editor: 'Sinter',
    scope: { folder: {}, root: '/demo', stamp: 'one' } }
  const uri = fsPath => ({ fsPath })
  const context = {
    extensionUri: uri(root), extensionPath: root,
    workspaceState: {
      get: key => structuredClone(f.writes.findLast(x => x.key === key)?.data),
      update: async (key, data) => { f.writes.push({ key, data: structuredClone(data) }) },
    },
  }
  const host = {
    Uri: { joinPath: (base, ...names) => uri(path.join(base.fsPath, ...names)) }, ViewColumn: { One: 1 },
    workspace: { getConfiguration: () => ({ get: () => f.editor }) },
    window: {
      showInformationMessage: () => { f.information = true },
      showWarningMessage: (...args) => { f.warnings++; return f.response },
      onDidChangeActiveColorTheme: fn => { f.changed = fn; return { dispose() { f.changed = null } } },
      createWebviewPanel(id, title, column, options) {
        f.panels++
        assert.equal(id, 'sinter.studio')
        assert.deepEqual(options.localResourceRoots, [uri(dir)])
        assert.equal(options.enableCommandUris, false)
        assert.equal(options.enableForms, false)
        return f.panel = {
          visible: true, onDidDispose: fn => { f.closed = fn }, onDidChangeViewState: fn => { f.visible = fn },
          dispose() { f.closes++; f.closed() }, reveal() { f.reveals++ },
          webview: {
            cspSource: 'vscode-resource:', asWebviewUri: u => 'vscode-resource:/' + path.basename(u.fsPath),
            onDidReceiveMessage: fn => { f.send = fn },
            postMessage: async data => { f.messages.push(structuredClone(data)); return f.delivery ?? true },
          },
        }
      },
    },
  }
  const service = createAppearance(host, context, undefined, () => f.scope)
  const view = surfaces(service, markup)
  const panel = studio(host, context, service, view.paint)
  t.after(() => { panel.dispose(); view.clear(); service.dispose() })
  f.show = panel.show
  f.state = () => service.current()?.view
  f.last = () => f.messages.at(-1)
  f.act = async value => { f.send({ revision: f.state().revision, ...value }); await tick() }
  return f
}

test('the editor loads the same theme and token registry, one local panel and no executable user data', async t => {
  const f = fixture(t)
  f.show()
  f.show()
  assert.deepEqual([f.panels, f.reveals], [1, 1])
  const html = f.panel.webview.html
  assert.doesNotMatch(html, /\{\{|unsafe-inline|data:image|command:/)
  const nonce = html.match(/script-src 'nonce-([a-f0-9]{48})'/)[1]
  assert(html.includes('style-src \'nonce-' + nonce + '\' vscode-resource:'))
  assert(html.includes('<script nonce="' + nonce + '" src="vscode-resource:/client.js" defer>'))
  const values = JSON.parse(decodeURIComponent(html.match(/name="sinter-palette" content="([^"]+)"/)[1]))
  for (const k of ['themes', 'roles', 'page', 'type']) assert.deepEqual(values[k], inks[k])
  assert.equal(values.editor['--vscode-widget-border'], 'outline')
  assert.equal(values.editor['--vscode-button-background'], 'accent')
  await f.act({ kind: 'use', id: 'orbit' })
  assert.deepEqual([f.writes, f.messages], [[], []])
  f.send({ kind: 'ready' })
  await tick()
  assert.deepEqual(f.last(), { kind: 'state', themes: [], revision: f.state().revision, active: 'sinter', follow: true })
  f.editor = 'Sinter SW'
  f.changed()
  await tick()
  assert.equal(f.last().active, 'sw')
  const rev = f.last().revision
  await f.act({ kind: 'use', id: 'light' })
  assert.equal(f.last().active, 'light')
  assert.equal(f.last().follow, false)
  await f.act({ kind: 'follow', revision: rev })
  assert.equal(f.messages.at(-2).kind, 'error')
  assert.equal(f.last().active, 'light')
  await f.act({ kind: 'image', image: null })
  assert.equal(f.messages.at(-2).kind, 'error')
  assert.equal(f.writes.length, 1)
  await f.act({ kind: 'follow' })
  assert.equal(f.last().active, 'sw')
  assert.equal(f.writes.length, 2)
})

test('removal cancellation is distinct from errors and cannot delete a copy', async t => {
  const f = fixture(t)
  f.show()
  f.send({ kind: 'ready' })
  await tick()
  const theme = { version: 1, id: 'custom-0123456789abcdef', name: 'Field study', base: 'sinter',
    colors: Object.fromEntries(Object.entries(inks.roles).map(([k, c]) => [k, c.sinter])) }
  await f.act({ kind: 'save', theme })
  assert.equal(f.last().active, theme.id)
  await f.act({ kind: 'remove', id: theme.id })
  assert.equal(f.messages.at(-2).kind, 'cancel')
  assert.equal(f.last().active, theme.id)
  assert.equal(f.writes.length, 1)
  f.response = 'Delete Copy'
  await f.act({ kind: 'remove', id: theme.id })
  assert.equal(f.warnings, 2)
  assert.equal(f.last().follow, true)
  assert.deepEqual(f.last().themes, [])
})

test('hidden and undelivered messages wait for reveal, detached projects discard stale edits', async t => {
  const f = fixture(t)
  f.show()
  f.panel.visible = false
  f.send({ kind: 'ready' })
  assert.equal(f.messages.length, 0)
  f.delivery = false
  f.panel.visible = true
  f.visible()
  await tick()
  assert.equal(f.messages.length, 1)
  f.delivery = true
  f.visible()
  await tick()
  assert.equal(f.messages.length, 2)
  f.scope = { ...f.scope, stamp: 'replacement' }
  await f.act({ kind: 'use', id: 'sw' })
  assert.deepEqual([f.writes, f.closes, f.changed], [[], 1, null])
})

test('a missing preview registry closes the failed panel without making a selection', t => {
  const f = fixture(t)
  assert(f.state()) // load the host colours, then simulate a missing file when rendering the preview
  fs.unlinkSync(path.join(f.dir, 'theme-template.json'))
  f.show()
  assert.deepEqual([f.writes, f.closes, f.warnings], [[], 1, 1])
})

test('no registered studio panel if the installed palette is missing at startup', t => {
  const f = fixture(t)
  fs.unlinkSync(path.join(f.dir, 'palette.json'))
  f.show()
  assert.deepEqual([f.writes, f.panels, f.information], [[], 0, true])
})
