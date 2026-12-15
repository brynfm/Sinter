'use strict'
const assert = require('node:assert/strict')
const { test } = require('node:test')
const path = require('node:path')
const fs = require('node:fs')
const { prepare, projectPicker, valid, args, environment, contained, safeName, reviewedFolder } = require('../projectPicker.js')

const pick = { kind: 'plan', template: 'website', name: 'oak', coordinator: 'codex', revision: 'rev' }
const card = { id: 'website', label: 'Website', organization: false, status: 'suggested' }
const parent = 'C:\\Ideas and sketches'
const token = 'a'.repeat(64)
const action = { template: pick.template, name: pick.name, coordinator: pick.coordinator, parent }
const plan = { action: 'plan', template: card, coordinator: 'codex', token, folder: parent + '\\oak',
  file: 'SINTER-START.md', brief: '# One Coordinator\n\nPlan roles, do not start them.\n' }
const created = { ...plan, action: 'created', prompt: 'Survey this folder.' }
const file = fsPath => ({ fsPath, scheme: 'file', authority: '', query: '', fragment: '' })

test('only a valid pick at the current revision can ask for the native dialog', () => {
  assert(valid(pick, 'rev'))
  assert(valid({ ...pick, name: '', coordinator: 'choose' }, 'rev'))
  for (const changes of [{ kind: 'create' }, { parent }, { token }, { revision: '' }, { revision: 'old' },
    { name: 'oak\n' }, { name: 'nul' }, { name: 'café' }, { template: '../bad' }, { template: '-I' },
    { coordinator: '--shell' }, { coordinator: 'python' }, { template: 'x'.repeat(100) }])
    assert(!valid({ ...pick, ...changes }, 'rev'))
  for (const name of ['1', 'aux', 'LPT2', 'con', 'com5', 'a'.repeat(256), '..', 'a.', '\u202eb', 7])
    assert(!safeName(name))
  assert(safeName('oak22'))
  assert(contained('C:\\Work', 'c:\\work\\sub'))
  assert(!contained('C:\\Work', 'C:\\Work2\\sub'))
  assert(!contained('C:\\Work', 'D:\\Work\\sub'))
})

test('isolated project command has no shell, credential or arbitrary argument channel', () => {
  assert.deepEqual(environment({ CLAUDE_CONFIG_DIR: 'outer', SINTER_ORG_STACKS: 'catalog',
    GITHUB_TOKEN: 'fictional', PATH: 'search', PYTHONPATH: 'fake', TEST: 'test' }, 'home'),
    { HOME: 'home', USERPROFILE: 'home', CLAUDE_CONFIG_DIR: 'outer', SINTER_ORG_STACKS: 'catalog' })
  const argv = args('trusted.py', { ...action, action: 'plan', token, extra: '--shell' })
  assert.deepEqual(argv, ['-I', '-B', '-S', '-X', 'utf8', 'trusted.py', 'website', '--name', 'oak',
    '--parent', parent, '--coordinator', 'codex', '--json'])
  assert.deepEqual(args('trusted.py', { ...action, action: 'create', token }), [...argv, '--apply', token])
  assert.throws(() => args('trusted.py', { ...action, action: 'create', token: 'yes' }))
  for (const bad of ['\\\\remote\\share', '\\\\?\\C:\\work', 'C:\\data:stream', '..', '.',
    'C:\\work\\..\\other', 'C:\\work\u202e', 'file:///tmp'])
    assert.throws(() => args('trusted.py', { ...action, action: 'plan', parent: bad }))
})

function fixture(selected = card) {
  const f = {
    alive: true, files: [file(parent)], input: 'oak', answers: ['Create Project'], calls: [], messages: [],
    requests: [], opened: [], notes: [], afterCreate: undefined, next: plan, result: created, choice: pick,
    folder: { root: 'C:\\Active' }, identity: path => path,
  }
  const v = {
    Uri: { file },
    window: {
      showOpenDialog: async options => { f.calls.push(options); return f.files },
      showInputBox: async options => { f.calls.push(options); return f.input },
      showWarningMessage: async (...fields) => { f.calls.push(fields); return f.answers.shift() },
      showInformationMessage: async (...fields) => { f.notes.push(fields); return f.answers.shift() },
    },
    commands: { executeCommand: async (...args) => f.opened.push(args) },
  }
  f.verify = (note, id, brief) => {
    assert.equal(note, path.win32.join(plan.folder, plan.file))
    assert.equal(brief, plan.brief)
  }
  f.run = () => prepare(v, () => f.alive, f.folder, f.choice, selected, async request => {
    f.requests.push(request)
    if (request.action === 'plan') return f.next
    f.afterCreate?.()
    if (f.result instanceof Error) throw f.result
    return f.result
  }, msg => f.messages.push(msg), (...args) => f.identity(...args), (...args) => f.verify(...args))
  return f
}

// Run the packaged client against the actual tool options and the existing stand-in review dialog.
function pickerClient() {
  const here = path.join(__dirname, '../resources/project')
  const html = fs.readFileSync(path.join(here, 'index.html'), 'utf8')
  const node = () => ({
    children: [], value: '', previousElementSibling: {}, parentElement: {},
    setAttribute() {}, focus() {}, querySelector() { return null },
    append(...items) { this.children.push(...items) }, replaceChildren(...items) { this.children = items },
    addEventListener(type, handler) { this[type] = handler },
  })
  const fields = Object.fromEntries([...html.matchAll(/ id="([^"]+)"/g)].map(m => [m[1], node()]))
  const select = html.match(/<select id="tool"[^>]*>([\s\S]*?)<\/select>/)[1]
  const options = [...select.matchAll(/<option([^>]*)>([^<]+)<\/option>/g)].map(([, attrs, textContent]) =>
    ({ value: attrs.match(/value="([^"]+)"/)[1], selected: /\bselected\b/.test(attrs), textContent }))
  fields.tool.value = (options.find(o => o.selected) || options[0]).value
  Object.defineProperty(fields.tool, 'selectedOptions', { get: () => options.filter(o => o.value === fields.tool.value) })
  const messages = [], window = node()
  require('node:vm').runInNewContext(fs.readFileSync(path.join(here, 'client.js'), 'utf8'), {
    document: { getElementById: id => fields[id], createElement: node, createElementNS: node },
    window, matchMedia: node, acquireVsCodeApi: () => ({ postMessage: m => messages.push(structuredClone(m)) }),
  })
  assert.deepEqual(messages.shift(), { kind: 'ready' })
  return { fields, messages, send: data => window.message({ data }) }
}

test('Game starts at Choose later and submits the visible choice across template switches', async () => {
  const game = { ...card, id: 'game', label: 'Game', group: 'Game', stack: '', focus: '', first: '', roles: [], skills: [] }
  const website = { ...game, ...card, group: 'Web' }
  const core = ['Coordinator', 'Security', 'Backup', 'Tests']
  for (const [steps, target, choice] of [
    [[], game, 'choose'], [[website], website, 'choose'],
    [['codex', website, game], game, 'codex'], [['codex', website, 'choose', game], game, 'choose'],
  ]) {
    const { fields, messages, send } = pickerClient()
    const templates = [website, game]
    send({ kind: 'state', revision: 'rev', core, review: core.slice(1).map(role => ({ role, when: 'Later' })),
      skills: [], warning: '', templates })
    const select = card => fields.choices.children[templates.indexOf(card)].click()
    select(game)
    assert.equal(fields.title.textContent, 'Game')
    assert.equal(fields.tool.selectedOptions[0].textContent, 'Choose later')
    assert.equal(fields.tool.value, 'choose')
    fields.name.value = 'oak'
    for (const step of steps) {
      if (typeof step === 'string') {
        fields.tool.value = step
        fields.tool.change?.()
      } else select(step)
    }
    assert.equal(fields.title.textContent, target.label)
    assert.equal(fields.tool.value, choice)
    assert.equal(fields.next.disabled, false)
    fields.next.click()
    assert.deepEqual(messages, [{ ...pick, template: target.id, coordinator: choice }])
    const f = fixture(target)
    f.choice = messages[0]
    f.next = { ...plan, template: target, coordinator: choice }
    f.result = { ...created, template: target, coordinator: choice }
    assert.equal(await f.run(), true)
    assert.deepEqual(f.requests.map(r => [r.action, r.template, r.coordinator]),
      [['plan', target.id, choice], ['create', target.id, choice]])
    send(f.messages[0])
    assert.equal(fields.instruction.textContent, choice === 'choose'
      ? 'Open one Coordinator chat for this project.' : 'Open one Coordinator chat in Codex for this project.')
  }
})

test('review, native confirmation and opening a new window are three distinct decisions', async () => {
  const f = fixture()
  f.choice = { ...pick, name: '' }
  f.answers = ['Read Starter Note', 'Create Project', 'Open in New Window']
  assert.equal(await f.run(), true)
  assert.equal(f.calls[0].canSelectFiles, false)
  assert.equal(f.calls[0].canSelectMany, false)
  assert(f.calls[1].validateInput('bad name'))
  assert.equal(f.calls[1].validateInput('oak'), undefined)
  assert(f.calls[2][1].modal && f.calls[2][1].detail.includes(plan.folder))
  assert(f.calls[3][1].modal && f.calls[3][1].detail.includes(plan.brief))
  assert.deepEqual(f.requests, [{ ...action, action: 'plan' }, { ...action, action: 'create', token }])
  assert.deepEqual(f.messages, [{ kind: 'created', name: 'oak', prompt: created.prompt }])
  assert.deepEqual(f.opened, [['vscode.openFolder', file(plan.folder), { forceNewWindow: true }]])
})

test('folder cancellation, wrong workspace, changed selection and access loss stop before writes', async () => {
  for (const change of [
    f => { f.files = undefined }, f => { f.files = [] }, f => { f.files = [{ ...file(parent), authority: 'host' }] },
    f => { f.files = [file('C:\\Active\\builder')] }, f => { f.input = undefined; f.choice = { ...pick, name: '' } },
    f => { f.answers = ['Read Starter Note', undefined] }, f => { f.answers = [] },
    f => { f.next = { ...plan, template: { ...card, organization: true } } },
    f => { f.next = { ...plan, folder: 'D:\\elsewhere' } }, f => { f.next = { ...plan, token: 'not a plan' } },
    f => { f.next = { ...plan, coordinator: 'pi' } }, f => { f.next = { ...plan, brief: 'a\u202eb' } },
    f => { let n = 0; f.identity = () => String(n++) }, f => { f.identity = () => { f.alive = false; return 1 } },
  ]) {
    const f = fixture()
    change(f)
    assert.equal(await f.run(), false)
    assert(!f.requests.some(request => request.action === 'create'))
    assert.deepEqual(f.opened, [])
  }
})

test('after a partial result there is no retry or leak of a native error', async () => {
  const f = fixture()
  f.result = new Error('untrusted error details')
  assert.equal(await f.run(), false)
  assert.equal(f.requests.length, 2)
  assert.match(f.messages[0].text, /Check the chosen folder/)
  assert(!f.messages[0].text.includes('untrusted'))
  assert(!f.opened.length)
  const late = fixture()
  late.afterCreate = () => { late.alive = false }
  late.answers.push('Open in New Window')
  assert.equal(await late.run(), true)
  assert(!late.opened.length && !late.messages.length && late.notes.length === 1)
})

test('project panel excludes remote, untrusted and ambiguous windows without calling a planner', () => {
  for (const [trust, remote, folders, workspaceFile] of [[false, undefined], [true, 'ssh'], [true, undefined, [{}, {}]],
    [true, undefined, [], {}]]) {
    let denied = 0
    const v = { workspace: { isTrusted: trust, workspaceFolders: folders, workspaceFile },
      env: { remoteName: remote }, window: { showInformationMessage: () => denied++ } }
    projectPicker(v, {}, () => assert.fail(), () => assert.fail()).show()
    assert.equal(denied, 1)
  }
})

test('packaged form has no trusted command, external resource or folder argument', () => {
  const here = path.join(__dirname, '../resources/project')
  const html = fs.readFileSync(path.join(here, 'index.html'), 'utf8')
  const client = fs.readFileSync(path.join(here, 'client.js'), 'utf8')
  assert.match(html, /default-src 'none'.*script-src 'nonce-\{\{nonce\}\}'/)
  assert(!/<(?:iframe|form|a|style)\b|\son\w+=|\sstyle=/.test(html))
  assert(!/innerHTML|outerHTML|insertAdjacentHTML|\bfetch\(|localStorage|\.open\(/.test(client))
  assert.equal((client.match(/host\.postMessage\(/g) || []).length, 2)
  assert.match(client, /\{kind: 'plan', revision: data\.revision, template: chosen\.id, name: el\('name'\)\.value, coordinator\}/)
})

test('opening is refused if other files appear or the note changes in place', async t => {
  const base = fs.mkdtempSync(path.join(require('node:os').tmpdir(), 'sinter-review-'))
  const note = path.join(base, 'SINTER-START.md'), extra = path.join(base, 'other.txt')
  t.after(() => {
    if (fs.existsSync(extra)) fs.unlinkSync(extra)
    fs.unlinkSync(note)
    fs.rmdirSync(base)
  })
  fs.writeFileSync(note, plan.brief, { flag: 'wx' })
  const st = fs.statSync(note, { bigint: true }), id = [st.dev, st.ino, st.birthtimeNs].join(':') + '/parent'
  reviewedFolder(note, id, plan.brief)
  assert.throws(() => reviewedFolder(note, 'stale', plan.brief))
  fs.writeFileSync(note, plan.brief.replace('Plan', 'Open'))
  assert.throws(() => reviewedFolder(note, id, plan.brief))
  fs.writeFileSync(note, plan.brief)
  fs.writeFileSync(extra, '', { flag: 'wx' })
  assert.throws(() => reviewedFolder(note, id, plan.brief))
  const f = fixture()
  f.answers = ['Create Project', 'Open in New Window']
  f.verify = () => { throw new Error('no longer matches') }
  assert.equal(await f.run(), true)
  assert.equal(f.requests.filter(r => r.action === 'create').length, 1)
  assert.equal(f.opened.length, 0)
  assert.match(f.calls.at(-1)[0], /Check the folder/)
})

test('a hidden or failed picker response is recovered on reveal, without replaying creation', async () => {
  const tick = () => new Promise(resolve => setImmediate(resolve))
  const delivered = [], requests = [], answers = ['Create Project']
  let receive, visible, reject = true, dialogs = 0
  const panel = {
    visible: false, reveal() { this.visible = true; visible() }, dispose() {},
    onDidDispose() {}, onDidChangeViewState(callback) { visible = callback },
    webview: {
      onDidReceiveMessage(callback) { receive = callback },
      async postMessage(message) {
        if (reject) { reject = false; return false }
        delivered.push(message)
        return true
      },
    },
  }
  const v = {
    workspace: { isTrusted: true }, env: {}, Uri: { joinPath: path.join }, ViewColumn: { One: 1 },
    window: { createWebviewPanel() { return panel }, showOpenDialog: async () => [file(parent)],
      showWarningMessage: async () => { dialogs++; panel.visible = false; return answers.shift() },
      showInformationMessage: async () => undefined },
  }
  const ui = projectPicker(v, { extensionUri: 'extension' }, () => '', async request => {
    requests.push(request.action)
    return request.action === 'list' ? { action: 'list', templates: [card] } :
      request.action === 'plan' ? plan : created
  }, value => value)
  ui.show()
  receive({ kind: 'ready' })
  await tick()
  assert.deepEqual(delivered, [])
  ui.show()
  await tick()
  assert.deepEqual(delivered, [])
  ui.show()
  await tick()
  assert.equal(delivered[0].kind, 'state')
  receive({ ...pick, revision: delivered[0].revision })
  await tick()
  assert.equal(delivered.length, 1)
  ui.show()
  await tick()
  assert.equal(delivered[1].kind, 'created')
  visible()
  await tick()
  assert.equal(delivered.length, 2)
  assert.deepEqual(requests, ['list', 'plan', 'create'])
  assert.equal(dialogs, 1)
  ui.dispose()
})

test('a missing Python is named in the picker; other planner failures keep their messages', async () => {
  const { pythonMissing } = require('../workspaceRuntime.js')
  const tick = () => new Promise(resolve => setImmediate(resolve))
  const delivered = []
  let receive, failure = new Error(pythonMissing)
  const panel = {
    visible: true, reveal() {}, dispose() {}, onDidDispose() {}, onDidChangeViewState() {},
    webview: { onDidReceiveMessage(callback) { receive = callback }, async postMessage(message) { delivered.push(message); return true } },
  }
  const v = { workspace: { isTrusted: true }, env: {}, Uri: { joinPath: path.join }, ViewColumn: { One: 1 },
    window: { createWebviewPanel() { return panel } } }
  const ui = projectPicker(v, { extensionUri: 'extension' }, () => '', async () => { throw failure }, value => value)
  ui.show()
  receive({ kind: 'ready' })
  await tick()
  assert.deepEqual(delivered, [{ kind: 'error', text: pythonMissing }])
  failure = new Error('Project action unavailable')
  receive({ kind: 'ready' })
  await tick()
  assert(delivered[1].text.startsWith('The project planner is unavailable.'))
  ui.dispose()
  const f = fixture()
  f.next = { then(_resolve, reject) { reject(new Error(pythonMissing)) } }
  assert.equal(await f.run(), false)
  assert.deepEqual(f.messages, [{ kind: 'error', text: pythonMissing }])
  const g = fixture()
  g.next = { then(_resolve, reject) { reject(new Error('Project action unavailable')) } }
  assert.equal(await g.run(), false)
  assert(g.messages[0].text.startsWith('Choose a new code name'))
})

test('the planner refuses a Python inside the open project folder', { skip: process.platform !== 'win32' }, async t => {
  const { installed } = require('../projectPicker.js')
  // Canonical base: a short (8.3) or linked TEMP would fail the real stamp check on the accepted half.
  const base = fs.realpathSync.native(fs.mkdtempSync(path.join(require('node:os').tmpdir(), 'sinter-python-')))
  t.after(() => fs.rmSync(base, { recursive: true, force: true }))
  const project = path.join(base, 'project'), elsewhere = path.join(base, 'elsewhere'), extension = path.join(base, 'extension')
  const starter = path.join(extension, 'workspace', 'starters', 'new-project')
  for (const dir of [project, elsewhere, starter]) fs.mkdirSync(dir, { recursive: true })
  for (const file of [path.join(project, 'python.exe'), path.join(elsewhere, 'python.exe'), path.join(starter, 'project_templates.py')])
    fs.writeFileSync(file, '', { flag: 'wx' })
  const started = []
  t.mock.method(require('node:child_process'), 'execFile', (file, argv, options, callback) => {
    started.push(file)
    callback(null, JSON.stringify({ action: 'list', templates: [] }), '')
  })
  const bound = () => ({ root: project })
  await assert.rejects(installed(extension, bound, () => path.join(project, 'python.exe'))({ action: 'list' }))
  assert.deepEqual(started, [])
  assert.deepEqual(await installed(extension, bound, () => path.join(elsewhere, 'python.exe'))({ action: 'list' }),
    { action: 'list', templates: [] })
  assert.deepEqual(started, [path.join(elsewhere, 'python.exe')])
})
