// The extension against a stand-in for the `vscode` module: what it shows, what it posts, what it watches.
const { test, beforeEach, afterEach, after, mock } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const Module = require('node:module')

// ---- A stand-in for `vscode`: just what extension.js calls ----------------------------------------------------------

const NO_FOLDER_PROGRAMS = { NoDefaultCurrentDirectoryInExePath: '1' } // of every shell terminal
const fake = {
  setting: '',
  archiveDays: 0, // the default of claudeCode.archiveInactiveSessions; 0: no such setting
  roots: [],
  providers: new Map(),
  commands: new Map(),
  opened: [],
  told: [],
  tabs: [], // [label, viewType]
  front: null, // the label of the tab in front
  ran: [],
  status: [],
  notify: '', // the claudeBoard.notify setting
  remoteName: undefined, // set: a remote window
  foldersChanged: () => {},
  terminals: [], // as VS Code lists them
  created: [], // createTerminal's options, in order
  terminalsChanged: () => {}, // onDidOpenTerminal / onDidCloseTerminal
  execs: [], // execFile calls: [file, args, options]
  lines: [], // what was written to an execFile child's standard input
  picks: [], // showQuickPick calls: [items, options]
  picked: 0, // which of them the user takes
  answer: { error: null, stdout: 'not running\n' }, // what the next execFile says
  hold: false, // set: execFile answers only when the test calls `held`
  held: null,
  tmux: false, // whether `tmux -V` answers
  syncs: [], // execFileSync calls: [file, ...args]
  closed: [], // tabGroups.close calls: the labels of the tabs closed
  closeAnswer: true, // what tabGroups.close resolves to (false: VS Code kept the tab)
  throwOnce: false, // set: the next execFile throws at once, as a spawn refused synchronously does
  focused: false, // vscode.window.state.focused
  active: true, // vscode.window.state.active: used lately
  windowStateChanged: () => {}, // onDidChangeWindowState's listener (the latest window's)
  tabListeners: [], // tabGroups.onDidChangeTabs / onDidChangeTabGroups listeners, every window's
  tabsChanged: () => { for (const f of [...fake.tabListeners]) f() },
  openFails: false, // set: claude-vscode.editor.open rejects
  openThrows: false, // set: claude-vscode.editor.open throws at once
  openHold: false, // set: claude-vscode.editor.open resolves only when the test calls `openHeld`
  openHeld: null,
  focusHangs: false, // set: workbench.action.focus*EditorGroup never resolves (j445)
  frontColumn: 1, // the viewColumn of the active tab group
  openShows: null, // set: claude-vscode.editor.open adds a Claude tab of this label and puts it in front, as Claude Code does
  openColumn: null, // set: the group that tab opens in (null: the active group)
  openFirst: false, // set: the tab is in front before editor.open resolves (a window's first Claude group); else showOpened()
  groupFront: {}, // column -> label of the active tab of a group not in front
  commandHook: null, // set: called with each executeCommand's args after its effect (a throw is the command's)
  answers: [], // set: the next execFile calls say these in turn, before `answer`
  claudeCode: null, // set {version, isActive}: Claude Code installed (j347 D3); null = none
  commandList: [], // what commands.getCommands answers
  commandAsks: 0, // how many times getCommands was called
  warnings: [], // showWarningMessage texts
  extensionsChanged: () => {}, // extensions.onDidChange's listener (the latest window's)
  terminalThrows: false, // set: createTerminal throws
  activeTerminal: undefined, // window.activeTerminal
  pid: undefined, // what a made terminal's processId resolves to
  activeTerminalChanged: () => {}, // onDidChangeActiveTerminal's listener (the latest window's)
  editorChanged: () => {}, // onDidChangeActiveTextEditor's listener (the latest window's)
  selectionChanged: () => {}, // onDidChangeTextEditorSelection's listener (the latest window's)
  spawns: [], // spawn calls: [file, args, options]
  unrefs: 0, // how many spawned children were let go
  asked: [], // showInformationMessage calls in full: [text, ...options and buttons]
  choice: undefined, // what the next showInformationMessage resolves to (a button's label; undefined: dismissed)
  notice: null, // what `sinter.py update --notice` prints (as JSON)
  notices: [], // update --notice runs: [file, args, options] (never in execs)
  children: [], // spawned children, in order: emit('exit' | 'close', code), stdout.say(text)
  statusItems: [], // createStatusBarItem's items
}
// The opened tab arrives after editor.open resolved, present and in front in one tab event (VS Code rebuilding the
// whole model: a group new to the extension host).
const showOpened = () => {
  fake.groupFront[fake.frontColumn] = fake.front
  fake.frontColumn = fake.openColumn || fake.frontColumn
  fake.tabs.push([fake.openShows, 'mainThreadWebview-claudeVSCodePanel', fake.frontColumn])
  fake.front = fake.openShows
  fake.tabsChanged()
}
// The same in two events, as VS Code reports a tab opened into an existing group: addOpened = present, behind the front;
// then click(fake.openShows) = in front.
const addOpened = () => {
  fake.tabs.push([fake.openShows, 'mainThreadWebview-claudeVSCodePanel', fake.openColumn || fake.frontColumn])
  fake.tabsChanged()
}
// A tab brought to the front (its group focused too), with its tab event.
const click = (label, column = fake.frontColumn) => {
  fake.groupFront[fake.frontColumn] = fake.front
  fake.frontColumn = column
  fake.front = label
  fake.tabsChanged()
}
// The Python every start names: by its full path on Windows.
const startedPython = () => require('../pythonProgram.js').pythonProgram(process.env, process.platform, os.homedir(), [])
const ORDINALS = ['First', 'Second', 'Third', 'Fourth', 'Fifth', 'Sixth', 'Seventh', 'Eighth']
// execFileSync, for `tmux -V`: missing tmux throws, as spawning a missing program does.
require('node:child_process').execFileSync = (file, args) => {
  fake.syncs.push([file, ...args])
  if (!fake.tmux) throw Object.assign(new Error(`spawn ${file} ENOENT`), { code: 'ENOENT' })
  return Buffer.from('tmux 3.4\n')
}
// execFile as the extension calls it, through the module object, so the stand-in is seen.
require('node:child_process').execFile = (file, args, options, callback) => {
  if (Array.isArray(args) && args[1] === 'update' && args[2] === '--notice') { // the update notice: own record
    fake.notices.push([file, args, options])
    callback(null, JSON.stringify(fake.notice) + '\n', '')
    return {}
  }
  fake.execs.push([file, args, options])
  if (fake.throwOnce) {
    fake.throwOnce = false
    throw Object.assign(new Error('spawn EMFILE'), { code: 'EMFILE' })
  }
  const { error, stdout } = fake.answers.length ? fake.answers.shift() : fake.answer
  const reply = () => callback(error, stdout, '')
  if (fake.hold) fake.held = reply
  else reply()
  return { stdin: { on: () => {}, end: line => fake.lines.push(line) } }
}
// spawn, for the update check and the update run: recorded, never run; the test ends or feeds the child.
const stream = () => {
  const listeners = []
  return { on: (event, f) => { if (event === 'data') listeners.push(f) }, say: text => { for (const f of listeners) f(Buffer.from(text)) } }
}
require('node:child_process').spawn = (file, args, options) => {
  fake.spawns.push([file, args, options])
  const listeners = {}
  const child = { stdout: stream(), stderr: stream(), unref: () => { fake.unrefs++ },
    on: (event, f) => { (listeners[event] ||= []).push(f); return child },
    emit: (event, ...values) => { for (const f of listeners[event] || []) f(...values) } }
  fake.children.push(child)
  return child
}
// A terminal: what was shown, and what was typed into it (text, whether Enter followed).
const terminal = (name, pid = fake.pid) => ({ name, shown: 0, typed: [], disposed: 0, processId: Promise.resolve(pid),
  show(preserveFocus) { this.shown++; (this.showArgs ||= []).push(preserveFocus) },
  sendText(text, enter) { this.typed.push([text, enter]) }, dispose() { this.disposed++ } })
class TabInputWebview {
  constructor(viewType) { this.viewType = viewType }
}
const uri = fsPath => ({ fsPath, toString: () => `file:///${fsPath.replace(/\\/g, '/')}` })
const listen = f => {
  fake.tabListeners.push(f)
  return { dispose() { fake.tabListeners = fake.tabListeners.filter(g => g !== f) } }
}
const vscode = {
  Uri: { file: uri, joinPath: (base, ...parts) => uri(path.join(base.fsPath, ...parts)) },
  workspace: {
    getConfiguration: section => ({
      get: (key, fallback) => (section === 'claudeCode' ? fake.archiveDays : key === 'notify' ? fake.notify : fake.setting) || fallback,
      inspect: () => (section === 'claudeCode' && fake.archiveDays ? { defaultValue: fake.archiveDays } : undefined),
    }),
    get workspaceFolders() { return fake.roots.map(r => ({ uri: uri(r) })) },
    onDidChangeConfiguration: () => ({ dispose() {} }),
    onDidChangeWorkspaceFolders: f => { fake.foldersChanged = f; return { dispose() {} } },
  },
  TabInputWebview,
  window: {
    // fake.tabs rows: [label, viewType, column = 1]; the tab in front = label fake.front in group fake.frontColumn.
    get tabGroups() {
      const columns = [...new Set(fake.tabs.map(row => row[2] || 1))].sort((a, b) => a - b)
      const all = columns.map(viewColumn => ({ viewColumn, tabs: [], isActive: viewColumn === fake.frontColumn }))
      for (const [label, viewType, column = 1] of fake.tabs) {
        const group = all.find(g => g.viewColumn === column)
        const isActive = column === fake.frontColumn ? label === fake.front : label === fake.groupFront[column]
        group.tabs.push({ label, input: new TabInputWebview(viewType), group, isActive })
      }
      for (const group of all) group.activeTab = group.tabs.find(tab => tab.isActive)
      const activeTabGroup = all.find(g => g.isActive) || { viewColumn: fake.frontColumn, tabs: [], isActive: true }
      return { all, activeTabGroup,
        close: tab => { fake.closed.push(tab.label); return Promise.resolve(fake.closeAnswer) },
        onDidChangeTabs: f => listen(f),
        onDidChangeTabGroups: f => listen(f) }
    },
    setStatusBarMessage: text => { fake.status.push(text); return { dispose() {} } },
    registerWebviewViewProvider: (id, provider) => { fake.providers.set(id, provider); return { dispose() {} } },
    createWebviewPanel: (viewType, title, column, options) => {
      const made = Object.assign(makePanel(), { viewType, title, column, options }) // the counters stay live
      fake.panels.push(made)
      return made.view
    },
    registerWebviewPanelSerializer: (viewType, serializer) => {
      fake.serializers.set(viewType, serializer)
      return { dispose() {} }
    },
    showInformationMessage: (text, ...rest) => {
      fake.told.push(text)
      fake.asked.push([text, ...rest])
      return Promise.resolve(fake.choice)
    },
    showQuickPick: async (items, options) => { fake.picks.push([items, options]); return items[fake.picked] },
    showWarningMessage: (text, options, ...buttons) => {
      fake.warnings.push(text)
      return Promise.resolve(options?.modal ? buttons[0] : [options, ...buttons].find(each => each && each === fake.choice))
    },
    get terminals() { return fake.terminals },
    get activeTerminal() { return fake.activeTerminal },
    onDidChangeActiveTerminal: f => { fake.activeTerminalChanged = f; return { dispose() {} } },
    onDidChangeActiveTextEditor: f => { fake.editorChanged = f; return { dispose() {} } },
    onDidChangeTextEditorSelection: f => { fake.selectionChanged = f; return { dispose() {} } },
    createStatusBarItem: (id, alignment) => {
      const item = { id, alignment, visible: false, disposed: 0, show() { this.visible = true }, hide() { this.visible = false },
        dispose() { this.disposed++ } }
      fake.statusItems.push(item)
      return item
    },
    createTerminal: options => {
      if (fake.terminalThrows) throw new Error('no terminal')
      fake.created.push(options)
      const made = terminal(options.name)
      if (options.pty) { // an extension terminal: what it writes kept; VS Code opens it
        made.written = ''
        options.pty.onDidWrite(text => { made.written += text })
        options.pty.open(undefined)
      }
      fake.terminals.push(made)
      fake.terminalsChanged()
      return made
    },
    onDidOpenTerminal: f => { fake.terminalsChanged = f; return { dispose() {} } },
    onDidCloseTerminal: () => ({ dispose() {} }),
    get state() { return { focused: fake.focused, active: fake.active } },
    onDidChangeWindowState: f => { fake.windowStateChanged = f; return { dispose() {} } },
  },
  commands: {
    getCommands: () => { fake.commandAsks++; return Promise.resolve([...fake.commandList]) },
    registerCommand: (id, run) => { fake.commands.set(id, run); return { dispose() {} } },
    executeCommand: (...args) => {
      fake.ran.push(args)
      if (args[0] === 'claude-vscode.editor.open' && fake.openFails) return Promise.reject(new Error('no such session'))
      if (args[0] === 'vscode.openFolder' && fake.openFolderFails) return Promise.reject(new Error('cannot open'))
      if (args[0] === 'claude-vscode.editor.open' && fake.openThrows) throw new Error('command failed')
      if (args[0] === 'claude-vscode.editor.open' && fake.openHold) return new Promise((resolve, reject) => {
        fake.openHeld = resolve
        fake.rejectOpen = reject
      })
      if (args[0] === 'claude-vscode.editor.open' && fake.openShows && fake.openFirst) showOpened()
      const focused = ORDINALS.findIndex(n => args[0] === `workbench.action.focus${n}EditorGroup`)
      if (focused >= 0 && fake.focusHangs) return new Promise(() => {})
      if (focused >= 0) {
        fake.groupFront[fake.frontColumn] = fake.front
        fake.frontColumn = focused + 1
        fake.front = fake.groupFront[fake.frontColumn] || null
      }
      if (args[0] === 'workbench.action.openEditorAtIndex') {
        const tab = vscode.window.tabGroups.activeTabGroup.tabs[args[1]]
        if (tab) fake.front = tab.label
      }
      if (fake.commandHook) fake.commandHook(args)
      return Promise.resolve()
    },
  },
  extensions: {
    getExtension: id => (id === 'anthropic.claude-code' && fake.claudeCode
      ? { packageJSON: { version: fake.claudeCode.version, contributes: { commands: fake.claudeCode.contributes.map(command => ({ command })) } },
          isActive: fake.claudeCode.isActive } : undefined),
    onDidChange: f => { fake.extensionsChanged = f; return { dispose() {} } },
  },
  ViewColumn: { Active: -1 },
  StatusBarAlignment: { Left: 1, Right: 2 },
  env: {
    openExternal: target => { fake.opened.push(target.fsPath); return Promise.resolve(true) },
    get remoteName() { return fake.remoteName },
  },
}
const resolve = Module._resolveFilename
Module._resolveFilename = function (request, ...rest) {
  return request === 'vscode' ? 'vscode' : resolve.call(this, request, ...rest)
}
require.cache.vscode = { id: 'vscode', filename: 'vscode', loaded: true, exports: vscode }
const extension = require('../extension.js')
const { clearLineKeys, capCommand, sessionsScript } = require('../board.js')
// j348 F1: every test's project sits in tempRoot, the stop the board walk-up never reaches: no test looks outside it.
const tempRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'claude-board-run-'))
after(() => fs.rmSync(tempRoot, { recursive: true, force: true }))
const activate = ctx => extension.activate(ctx, tempRoot)

// An extension context as VS Code hands one over: globalState kept across windows when one is passed.
const memento = () => {
  const kept = new Map()
  return { get: (key, fallback) => (kept.has(key) ? kept.get(key) : fallback), update: (key, value) => { kept.set(key, value); return Promise.resolve() } }
}
const makeContext = (globalState = memento(), workspaceState = memento()) => ({ subscriptions: [], globalState, workspaceState,
  extensionPath: path.join(tempRoot, 'extensions', 'sinter-1.0.0'), extension: { id: 'sinter.sinter', packageJSON: { version: '1.0.0' } } })

// A webview view as VS Code hands one over.
const makeView = () => {
  const posted = []
  let onMessage = () => {}
  const onDispose = [] // every listener, as VS Code keeps them (the board tab and the board both listen)
  const view = {
    webview: {
      html: '',
      options: {},
      cspSource: 'https://webview',
      asWebviewUri: u => ({ toString: () => `https://webview/${path.basename(u.fsPath)}` }),
      postMessage: m => { posted.push(m); return Promise.resolve(true) },
      onDidReceiveMessage: f => { onMessage = f; return { dispose() {} } },
    },
    onDidDispose: f => { onDispose.push(f); return { dispose() {} } },
  }
  return { view, posted, say: m => onMessage(m), close: () => { for (const f of onDispose) f() } }
}

// A webview panel as VS Code hands one over (j528: the board's editor tab).
const makePanel = () => {
  const made = { ...makeView(), revealed: 0, disposed: 0 }
  made.view.reveal = () => { made.revealed++ }
  made.view.dispose = () => { made.disposed++; made.close() }
  return made
}

const DATA = { board: { projectName: 'Acme', sessions: [] }, error: null, mod: { writtenAt: '2026-10-13T20:00:00.000Z' } }
const script = d => `window.__BOARD__ = ${JSON.stringify(d)};\n`
const PAGE = '<html><head></head><body><link rel="stylesheet" href="style.css">' +
  '<script src="board-data.js" data-board></script><script src="app.js"></script></body></html>'

let root
let context
beforeEach(() => {
  root = fs.mkdtempSync(path.join(tempRoot, 'claude-board-'))
  fake.setting = ''
  fake.archiveDays = 0
  fake.roots = [root]
  fake.providers.clear()
  fake.commands.clear()
  fake.panels = []
  fake.serializers = new Map()
  fake.opened = []
  fake.told = []
  fake.tabs = []
  fake.front = null
  fake.ran = []
  fake.status = []
  fake.notify = ''
  fake.remoteName = undefined
  fake.terminals = []
  fake.created = []
  fake.terminalsChanged = () => {}
  fake.execs = []
  fake.answer = { error: null, stdout: 'not running\n' }
  fake.hold = false
  fake.held = null
  fake.tmux = false
  fake.syncs = []
  fake.closed = []
  fake.closeAnswer = true
  fake.throwOnce = false
  fake.focused = false
  fake.active = true
  fake.windowStateChanged = () => {}
  fake.tabListeners = []
  fake.openFirst = false
  fake.groupFront = {}
  fake.commandHook = null
  fake.openFails = false
  fake.openFolderFails = false
  fake.openThrows = false
  fake.openHold = false
  fake.openHeld = null
  fake.focusHangs = false
  fake.frontColumn = 1
  fake.openShows = null
  fake.openColumn = null
  fake.answers = []
  fake.claudeCode = null
  fake.commandList = []
  fake.commandAsks = 0
  fake.warnings = []
  fake.extensionsChanged = () => {}
  fake.terminalThrows = false
  fake.activeTerminal = undefined
  fake.pid = undefined
  fake.activeTerminalChanged = () => {}
  fake.editorChanged = () => {}
  fake.selectionChanged = () => {}
  fake.spawns = []
  fake.unrefs = 0
  fake.asked = []
  fake.choice = undefined
  fake.notice = null
  fake.notices = []
  fake.children = []
  fake.statusItems = []
  context = makeContext()
  activate(context)
})
afterEach(() => {
  for (const s of context.subscriptions) s.dispose()
  fs.rmSync(root, { recursive: true, force: true })
})
// Mocked setTimeout, the extension started again under it: the mocked clearTimeout cannot clear the real timers the
// beforeEach start armed (no board yet: look again in 30 s, re-armed), which would then hold the test process open.
const mockTimeouts = () => {
  for (const s of context.subscriptions) s.dispose()
  mock.timers.enable({ apis: ['setTimeout'] })
  context = makeContext()
  activate(context)
}

const dashboard = () => path.join(root, '.claude', 'session-roles', 'dashboard')
const writeBoard = (data = DATA) => {
  fs.mkdirSync(dashboard(), { recursive: true })
  for (const f of ['index.html', 'style.css', 'app.js']) fs.writeFileSync(path.join(dashboard(), f), f === 'index.html' ? PAGE : '')
  if (data) fs.writeFileSync(path.join(dashboard(), 'board-data.js'), typeof data === 'string' ? data : script(data))
}
const open = () => {
  const v = makeView()
  fake.providers.get('claudeBoard.view').resolveWebviewView(v.view)
  return v
}

test('no board in the workspace: a note saying where it will be, no scripts', () => {
  const v = open()
  assert.equal(v.view.webview.options.enableScripts, false)
  assert.match(v.view.webview.html, /No session board yet/)
  assert.match(v.view.webview.html, /session-roles\/dashboard/)
})

test("the waiting note draws in the board's tokens, for the theme VS Code shows; it has no colour of its own (j105 T3)", () => {
  const html = open().view.webview.html
  const [BEGIN, END] = ['/* tokens:begin (generated: make_themes.py) */', '/* tokens:end */']
  const css = fs.readFileSync(path.join(__dirname, '..', '..', 'coordinator', 'dashboard', 'style.css'), 'utf8')
  const start = css.indexOf(':root {', css.indexOf(BEGIN))
  const sinter = css.slice(start, css.indexOf('}', start)).split(';').map(line => line.trim()).filter(line => line.startsWith('--'))
  assert.ok(sinter.length > 10, 'the page block was read')
  assert.ok(html.includes(BEGIN) && html.includes(END), 'the generated block is in the note')
  const block = html.slice(html.indexOf(BEGIN), html.indexOf(END))
  for (const line of sinter) assert.ok(block.includes(`${line};`), line)
  assert.ok(block.includes('body.vscode-light {') && block.includes('body[data-vscode-theme-name="Sinter Dark"] {'))
  // The built note holds the source's whole block: a palette change made without a build fails here, in any theme.
  const source = fs.readFileSync(path.join(__dirname, '..', 'waiting.ts'), 'utf8')
  assert.ok(source.includes(BEGIN) && source.includes(END), 'the source holds the block')
  assert.equal(html.slice(html.indexOf(BEGIN), html.indexOf(END)), source.slice(source.indexOf(BEGIN), source.indexOf(END)))
  const rest = html.slice(0, html.indexOf(BEGIN)) + html.slice(html.indexOf(END))
  assert.deepEqual(rest.match(/#[0-9a-f]{3,6}/g) || [], [], 'every colour is a token')
  for (const token of ['--scrim', '--text', '--text-dim', '--text-muted', '--amber', '--outline', '--font', '--bold'])
    assert.ok(rest.includes(`var(${token})`), token)
})

test("a board: the project's page, its files from webview URIs, scripts on, no data script", () => {
  writeBoard()
  const v = open()
  const { html, options } = v.view.webview
  assert.equal(options.enableScripts, true)
  assert.equal(options.localResourceRoots[0].fsPath, dashboard())
  // The bundled fonts beside it (style.css: ../roadmap/fonts), else the webview refuses them (j308 M-c).
  assert.equal(options.localResourceRoots[1].fsPath, path.join(path.dirname(dashboard()), 'roadmap', 'fonts'))
  assert.match(html, /href="https:\/\/webview\/style\.css"/)
  assert.match(html, /<script nonce="[0-9a-f]{32}" src="https:\/\/webview\/app\.js"><\/script>/)
  assert.doesNotMatch(html, /board-data\.js/)
})

test("the page's ready message gets the data posted in, and how many requests wait", () => {
  writeBoard()
  const v = open()
  v.say({ type: 'ready' })
  assert.deepEqual(v.posted, [{ type: 'board', data: DATA, setsLevel: true }, { type: 'pending', count: 0 }, { type: 'terminals', ids: [] }])
})

const requests = () => path.join(dashboard(), 'requests')

test('a control click writes a request file for the coordinator mod, whole, and the page hears one waits', () => {
  writeBoard()
  const v = open()
  v.say({ type: 'request', atOnce: 4 })
  const files = fs.readdirSync(requests())
  assert.equal(files.length, 1)
  assert.match(files[0], /^\d{13}-[0-9a-f]{4}\.json$/)
  const body = JSON.parse(fs.readFileSync(path.join(requests(), files[0]), 'utf8'))
  assert.equal(body.atOnce, 4)
  assert.ok(Math.abs(body.at - Date.now()) < 5000)
  assert.deepEqual(v.posted.at(-1), { type: 'pending', count: 1 })
})

test('a request out of range, or with no board here, writes nothing', () => {
  writeBoard()
  const v = open()
  v.say({ type: 'request', atOnce: 99 })
  v.say({ type: 'request', weekDays: 6 })
  assert.equal(fs.existsSync(requests()), false)
})

test('a data file caught half-written is not posted, and is read again a second later', async () => {
  const full = script(DATA)
  writeBoard(full.slice(0, 30))
  const v = open()
  v.say({ type: 'ready' })
  assert.deepEqual(v.posted, [])
  fs.writeFileSync(path.join(dashboard(), 'board-data.js'), full)
  await new Promise(r => setTimeout(r, 1300))
  assert.deepEqual(v.posted.filter(m => m.type === 'board'), [{ type: 'board', data: DATA, setsLevel: true }])
})

test('a rewritten data file is posted in without being asked', async () => {
  writeBoard()
  const v = open()
  await new Promise(r => setTimeout(r, 200))
  const next = { ...DATA, mod: { writtenAt: '2026-10-13T20:02:00.000Z' } }
  fs.writeFileSync(path.join(dashboard(), 'board-data.js'), script(next))
  const t = new Date(Date.now() + 5000)
  fs.utimesSync(path.join(dashboard(), 'board-data.js'), t, t)
  await new Promise(r => setTimeout(r, 3800))
  assert.deepEqual(v.posted.filter(m => m.type === 'board').at(-1), { type: 'board', data: next, setsLevel: true })
})

test('the browser button opens the index page; with no board it says why', () => {
  fake.commands.get('claudeBoard.openInBrowser')()
  assert.deepEqual(fake.opened, [])
  assert.equal(fake.told.length, 1)
  writeBoard()
  open()
  fake.commands.get('claudeBoard.openInBrowser')()
  assert.deepEqual(fake.opened, [path.join(dashboard(), 'index.html')])
})

// j528: the board page in an editor tab, a second host of the side bar view's page and handler.
const openTab = () => fake.commands.get('claudeBoard.openInEditor')()

test('the board opens in an editor tab with the side bar view page; a second open brings that tab forward', () => {
  writeBoard()
  openTab()
  assert.equal(fake.panels.length, 1)
  const tab = fake.panels[0]
  assert.deepEqual([tab.viewType, tab.title, tab.column, tab.options.retainContextWhenHidden],
    ['sinter.board', 'Sinter · Board', -1, true])
  assert.equal(tab.view.webview.options.enableScripts, true)
  assert.equal(tab.view.webview.options.localResourceRoots[0].fsPath, dashboard())
  assert.ok(tab.view.webview.html.includes('src="https://webview/app.js"'))
  assert.ok(tab.view.iconPath.light.fsPath.endsWith(path.join('resources', 'necks-light.svg')))
  assert.ok(tab.view.iconPath.dark.fsPath.endsWith(path.join('resources', 'necks-dark.svg')))
  for (const icon of Object.values(tab.view.iconPath)) assert.ok(fs.existsSync(icon.fsPath), icon.fsPath)
  openTab()
  assert.equal(fake.panels.length, 1)
  assert.equal(tab.revealed, 1)
})

test('a board tab restored after a window reload is adopted: painted, hears posts, and a later open reveals it', async () => {
  writeBoard()
  const restored = makePanel()
  await fake.serializers.get('sinter.board').deserializeWebviewPanel(restored.view, undefined)
  assert.equal(restored.view.webview.options.enableScripts, true)
  assert.ok(restored.view.webview.html.includes('src="https://webview/app.js"'))
  assert.ok(restored.view.iconPath.dark.fsPath.endsWith(path.join('resources', 'necks-dark.svg')))
  restored.say({ type: 'ready' })
  assert.ok(restored.posted.some(m => m.type === 'board'))
  openTab()
  assert.equal(fake.panels.length, 0)
  assert.equal(restored.revealed, 1)
})

test('the board tab stays open when the extension stops: a reload must still find it to save and restore', () => {
  writeBoard()
  openTab()
  for (const s of context.subscriptions) s.dispose()
  assert.equal(fake.panels[0].disposed, 0)
})

test('a restored tab while one is live is closed; a later open brings the live one forward', async () => {
  writeBoard()
  openTab()
  const restored = makePanel()
  await fake.serializers.get('sinter.board').deserializeWebviewPanel(restored.view, undefined)
  assert.equal(restored.disposed, 1)
  assert.equal(fake.panels.length, 1)
  openTab()
  assert.equal(fake.panels[0].revealed, 1)
  assert.equal(restored.revealed, 0)
})

test('a tab restored before the board exists shows the waiting note, then the page once the board appears', async () => {
  const restored = makePanel()
  await fake.serializers.get('sinter.board').deserializeWebviewPanel(restored.view, undefined)
  assert.equal(restored.view.webview.options.enableScripts, false)
  assert.match(restored.view.webview.html, /No session board yet/)
  writeBoard()
  boardView().show()
  assert.equal(restored.view.webview.options.enableScripts, true)
  assert.ok(restored.view.webview.html.includes('src="https://webview/app.js"'))
})

test('two board hosts: both hear each post, one handler serves both, polling stops with the last', t => {
  writeBoard()
  const side = open()
  const sideHtml = side.view.webview.html
  openTab()
  const tab = fake.panels[0]
  assert.equal(side.view.webview.html, sideHtml, 'the side bar page is not reloaded')
  tab.say({ type: 'ready' })
  assert.ok(side.posted.some(m => m.type === 'board'))
  assert.ok(tab.posted.some(m => m.type === 'board'))
  const clicked = t.mock.method(boardView(), 'openClicked', () => {})
  tab.say({ type: 'open', id: 'S', name: 'Ships' })
  assert.deepEqual(clicked.mock.calls.map(call => call.arguments), [['S', 'Ships']])
  side.close()
  assert.ok(boardView().watched.length > 0, 'the tab keeps the polling')
  const before = tab.posted.length
  boardView().send(false)
  assert.ok(tab.posted.length > before, 'the tab still hears posts')
  tab.close()
  assert.equal(boardView().watched.length, 0)
  openTab()
  assert.equal(fake.panels.length, 2, 'a closed tab opens anew')
})

test('the board tab with no board yet: the waiting note, no scripts', () => {
  openTab()
  const tab = fake.panels[0]
  assert.equal(tab.view.webview.options.enableScripts, false)
  assert.match(tab.view.webview.html, /No session board yet/)
})

test("the roadmap button opens the page beside the board's folder in the browser", () => {
  writeBoard()
  open()
  const page = path.join(dashboard(), '..', 'roadmap', 'index.html')
  fs.mkdirSync(path.dirname(page), { recursive: true })
  fs.writeFileSync(page, '')
  fake.commands.get('claudeBoard.openRoadmap')()
  assert.deepEqual(fake.opened, [page])
  assert.deepEqual(fake.told, [])
})

test('the roadmap button with no page yet opens nothing and names the command', () => {
  writeBoard()
  open()
  fake.commands.get('claudeBoard.openRoadmap')()
  assert.deepEqual(fake.opened, [])
  assert.equal(fake.told.length, 1)
  assert.match(fake.told[0], /sessions\.py roadmap/)
})

// The guide page: found through <config>/sinter/installed.json (key sinter = the clone). A temp config folder stands in.
function withConfig(body) {
  const config = fs.mkdtempSync(path.join(os.tmpdir(), 'claude-board-guide-'))
  const before = process.env.CLAUDE_CONFIG_DIR
  process.env.CLAUDE_CONFIG_DIR = config
  try {
    body(config)
  } finally {
    if (before === undefined) delete process.env.CLAUDE_CONFIG_DIR
    else process.env.CLAUDE_CONFIG_DIR = before
    fs.rmSync(config, { recursive: true, force: true })
  }
}
async function withConfigAsync(body) {
  const config = fs.mkdtempSync(path.join(os.tmpdir(), 'claude-board-guide-'))
  const before = process.env.CLAUDE_CONFIG_DIR
  process.env.CLAUDE_CONFIG_DIR = config
  try {
    await body(config)
  } finally {
    if (before === undefined) delete process.env.CLAUDE_CONFIG_DIR
    else process.env.CLAUDE_CONFIG_DIR = before
    fs.rmSync(config, { recursive: true, force: true })
  }
}

test('the guide button opens the page named by installed.json', () => {
  withConfig(config => {
    const clone = path.join(config, 'clone')
    const page = path.join(clone, 'guide', 'index.html')
    fs.mkdirSync(path.dirname(page), { recursive: true })
    fs.writeFileSync(page, '')
    fs.writeFileSync(path.join(clone, 'sinter.py'), '') // a real clone: the record names only one
    fs.mkdirSync(path.join(config, 'sinter'))
    fs.writeFileSync(path.join(config, 'sinter', 'installed.json'), JSON.stringify({ sinter: clone }))
    open()
    fake.commands.get('claudeBoard.openGuide')()
    assert.deepEqual(fake.opened, [page])
    assert.deepEqual(fake.told, [])
  })
})

test('the guide button with no install record names sinter.py install', () => {
  withConfig(() => {
    open()
    fake.commands.get('claudeBoard.openGuide')()
    assert.deepEqual(fake.opened, [])
    assert.deepEqual(fake.told, ['No Sinter guide found: run sinter.py install --harness claude.'])
  })
})

test('the guide button with a record but no page opens nothing', () => {
  withConfig(config => {
    fs.mkdirSync(path.join(config, 'sinter'))
    fs.writeFileSync(path.join(config, 'sinter', 'installed.json'), JSON.stringify({ sinter: path.join(config, 'clone') }))
    open()
    fake.commands.get('claudeBoard.openGuide')()
    assert.deepEqual(fake.opened, [])
    assert.deepEqual(fake.told, ['No Sinter guide found: run sinter.py install --harness claude.'])
  })
})

test('the guide button with an unusable record names sinter.py install', () => {
  for (const text of ['{', '{}', '{"sinter": 3}', '{"sinter": ""}', 'null']) {
    withConfig(config => {
      fake.told = []
      fake.opened = []
      fs.mkdirSync(path.join(config, 'sinter'))
      fs.writeFileSync(path.join(config, 'sinter', 'installed.json'), text)
      open()
      fake.commands.get('claudeBoard.openGuide')()
      assert.deepEqual(fake.opened, [], text)
      assert.deepEqual(fake.told, ['No Sinter guide found: run sinter.py install --harness claude.'], text)
    })
  }
})

test('the setting names the folder instead', () => {
  const elsewhere = fs.mkdtempSync(path.join(os.tmpdir(), 'claude-board-set-'))
  try {
    fs.writeFileSync(path.join(elsewhere, 'index.html'), PAGE)
    fake.setting = elsewhere
    const v = open()
    assert.equal(v.view.webview.options.localResourceRoots[0].fsPath, elsewhere)
  } finally {
    fs.rmSync(elsewhere, { recursive: true, force: true })
  }
})

const GUNS = '5061669f-b8b8-4b80-be10-20554cbb8a6c'

test("a click on a session open as a Claude tab in this window brings that tab forward", () => {
  writeBoard()
  fake.tabs = [['guns', 'mainThreadWebview-claudeVSCodePanel'], ['ships', 'mainThreadWebview-claudeVSCodePanel']]
  const v = open()
  v.say({ type: 'open', id: GUNS, name: 'guns' })
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', GUNS]])
})

test('a session not open in this window is never opened here: a status line says so', () => {
  writeBoard()
  fake.tabs = [['guns', 'mainThreadWebview-claudePlanPreview'], ['ships', 'mainThreadWebview-claudeVSCodePanel']]
  const v = open()
  v.say({ type: 'open', id: GUNS, name: 'guns' })
  assert.deepEqual(fake.ran, [])
  assert.match(fake.status.join(' | '), /guns is not open in this window/)
})

test('an open request without a proper session id does nothing', () => {
  writeBoard()
  fake.tabs = [['guns', 'mainThreadWebview-claudeVSCodePanel']]
  const v = open()
  v.say({ type: 'open', id: 'not an id', name: 'guns' })
  assert.deepEqual(fake.ran, [])
})

test('a click on a session with no name says why its tab cannot be found', () => {
  writeBoard()
  fake.tabs = [['guns', 'mainThreadWebview-claudeVSCodePanel']]
  const v = open()
  v.say({ type: 'open', id: GUNS, name: null })
  assert.deepEqual(fake.ran, [])
  assert.match(fake.status.join(' | '), /5061669f has no name yet, so its Claude tab cannot be found/)
})

// ---- Terminals and asks: a session's own terminal, and a command typed into it unrun (stage C) -----------------------

const SHIPS = '73239255-5541-4fe5-a139-c1bcc509206e'
const ASK = { id: 1, run: 'git push', why: 'pushing needs you', at: '2026-10-14T09:00:00Z' }
const crew = (asks = [ASK]) => ({
  ...DATA,
  board: {
    projectName: 'Acme',
    coordinator: null,
    sessions: [
      { name: 'guns', id: GUNS, shortId: '5061669f', asks },
      { name: 'guns two', id: SHIPS, shortId: '73239255', asks: [] },
    ],
  },
})
const ready = data => {
  writeBoard(data)
  const v = open()
  v.say({ type: 'ready' })
  return v
}
const named = name => fake.terminals.find(t => t.name === name)

test("a session's terminal opens once, named for it, in the project folder; the next click shows the same one", () => {
  const v = ready(crew())
  v.say({ type: 'terminal', id: GUNS })
  assert.deepEqual(fake.created, [{ name: 'guns [5061669f]', cwd: root, env: NO_FOLDER_PROGRAMS }])
  v.say({ type: 'terminal', id: GUNS })
  assert.equal(fake.created.length, 1)
  assert.equal(named('guns [5061669f]').shown, 2)
  assert.deepEqual(v.posted.at(-1), { type: 'terminals', ids: [GUNS] })
})

test('a renamed session keeps its terminal: it is found by its short id', () => {
  fake.terminals = [terminal('old name [5061669f]')]
  const v = ready(crew())
  assert.deepEqual(v.posted.at(-1), { type: 'terminals', ids: [GUNS] })
  v.say({ type: 'terminal', id: GUNS })
  assert.deepEqual(fake.created, [])
  assert.equal(fake.terminals[0].shown, 1)
})

test("two sessions whose names share a prefix each get their own terminal", () => {
  fake.terminals = [terminal('guns [5061669f]')]
  const v = ready(crew())
  v.say({ type: 'terminal', id: SHIPS })
  assert.deepEqual(fake.created.map(o => o.name), ['guns two [73239255]'])
  assert.equal(fake.terminals[0].shown, 0)
})

test('a terminal for a session not on the board, or no proper id, opens nothing', () => {
  const v = ready(crew())
  v.say({ type: 'terminal', id: '2a9d8f32-98b6-4e76-ba4f-4ad78c78bccc' })
  v.say({ type: 'terminal', id: 'not an id' })
  assert.deepEqual(fake.created, [])
})

test("a run click brings the session's tab forward and types the command into its terminal, unrun", () => {
  fake.tabs = [['guns', 'mainThreadWebview-claudeVSCodePanel']]
  const v = ready(crew())
  v.say({ type: 'run', session: GUNS, ask: { id: 1, at: ASK.at, run: ASK.run } })
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', GUNS]])
  assert.deepEqual(named('guns [5061669f]').typed, [[clearLineKeys(process.platform, null) + 'git push', false]])
  assert.equal(named('guns [5061669f]').shown, 1)
})

// j440 (j438 review I1): the run click shows the terminal without the focus, so a page re-posting the click (a model
// driving it) cannot leave the user's next Enter in the terminal under a typed command. No repeat guard: each click
// clears the line first, so a repeat types the same line again (j438 R1).
test('a run click keeps the focus where the user types, each time', () => {
  const v = ready(crew())
  v.say({ type: 'run', session: GUNS, ask: { id: 1, at: ASK.at, run: ASK.run } })
  v.say({ type: 'run', session: GUNS, ask: { id: 1, at: ASK.at, run: ASK.run } })
  assert.deepEqual(named('guns [5061669f]').showArgs, [true, true])
  assert.equal(named('guns [5061669f]').typed.length, 2)
})

test('a run click for a session not open in this window still types the command, and says nothing of the tab', () => {
  onPlatform('win32', () => { // any non-Windows platform adds a tmux line here: its own tests, "on Linux ..." below
    const v = ready(crew())
    v.say({ type: 'run', session: GUNS, ask: { id: 1, at: ASK.at, run: ASK.run } })
  })
  assert.deepEqual(fake.ran, [])
  assert.deepEqual(named('guns [5061669f]').typed, [[clearLineKeys('win32', null) + 'git push', false]])
  assert.deepEqual(fake.status, [])
})

// j442: the run click empties what the user had typed first, by the keys of the shell the terminal runs: the one VS Code
// detected, else the one it was made with, else the default profile's (Windows).
test("a run click clears the terminal's line with its shell's keys before typing, and never presses Enter", () => {
  const zsh = { ...terminal('guns [5061669f]'), state: { shell: 'zsh' } }
  fake.terminals = [zsh]
  const v = ready(crew())
  v.say({ type: 'run', session: GUNS, ask: { id: 1, at: ASK.at, run: ASK.run } })
  assert.deepEqual(zsh.typed, [['\x05\x15git push', false]])
  const tmux = { ...terminal('guns [5061669f]'), creationOptions: { shellPath: 'tmux' } }
  fake.terminals = [tmux]
  v.say({ type: 'run', session: GUNS, ask: { id: 1, at: ASK.at, run: ASK.run } })
  assert.deepEqual(tmux.typed, [['\x05\x15git push', false]])
  const pwsh = { ...terminal('guns [5061669f]'), state: { shell: 'pwsh' } }
  fake.terminals = [pwsh]
  v.say({ type: 'run', session: GUNS, ask: { id: 1, at: ASK.at, run: ASK.run } })
  assert.deepEqual(pwsh.typed, [[clearLineKeys(process.platform, 'pwsh') + 'git push', false]])
})

test('an ask done or changed since the page drew it types nothing: the status line says so', () => {
  const v = ready(crew())
  v.say({ type: 'run', session: GUNS, ask: { id: 1, at: ASK.at, run: 'git push --force' } })
  v.say({ type: 'run', session: GUNS, ask: { id: 1, at: '2026-10-14T09:05:00Z', run: ASK.run } })
  v.say({ type: 'run', session: SHIPS, ask: { id: 1, at: ASK.at, run: ASK.run } })
  assert.deepEqual(fake.created, [])
  assert.deepEqual(fake.status, Array(3).fill('That request changed: look again.'))
})

test('a command that is not printable ASCII in a hand-edited data file is refused, though it matches', () => {
  const bad = { ...ASK, run: 'git push\nrm -rf /' }
  const v = ready(crew([bad]))
  v.say({ type: 'run', session: GUNS, ask: { id: 1, at: bad.at, run: bad.run } })
  assert.deepEqual(fake.created, [])
  assert.match(fake.status.join(' | '), /not printable ASCII/)
})

test('a terminal opened or closed elsewhere: the page hears which sessions have one', () => {
  const v = ready(crew())
  fake.terminals.push(terminal('guns two [73239255]'))
  fake.terminalsChanged()
  assert.deepEqual(v.posted.at(-1), { type: 'terminals', ids: [SHIPS] })
})

// ---- Set cap (j438): the budget command typed into its own terminal, unrun: only the user's Enter applies it ------

const capTyped = (provider, usd) => {
  const { python, script } = sessionsScript(process.env, process.platform, os.homedir())
  return clearLineKeys(process.platform, null) + capCommand(provider, usd, python, script, process.platform)
}

test('Set cap types pi models budget into the Sinter: set cap terminal, unrun, in the project folder; the next reuses it', () => {
  const v = ready(crew())
  v.say({ type: 'setCap', provider: 'anthropic', usd: 25.5 })
  assert.deepEqual(fake.created, [{ name: 'Sinter: set cap', cwd: root, env: NO_FOLDER_PROGRAMS }])
  assert.deepEqual(named('Sinter: set cap').typed, [[capTyped('anthropic', 25.5), false]])
  assert.match(named('Sinter: set cap').typed[0][0], /pi models budget anthropic --monthly-usd 25\.50$/)
  assert.equal(named('Sinter: set cap').shown, 1)
  assert.deepEqual(named('Sinter: set cap').showArgs, [true]) // fix I1: the focus stays where the user types
  v.say({ type: 'setCap', provider: 'openai', usd: 10 })
  assert.equal(fake.created.length, 1)
  assert.deepEqual(named('Sinter: set cap').typed.map(([, enter]) => enter), [false, false])
  assert.equal(named('Sinter: set cap').shown, 2)
  assert.deepEqual(named('Sinter: set cap').showArgs, [true, true])
  assert.deepEqual(fake.warnings, [])
  assert.equal(fs.existsSync(requests()), false) // no request file: nothing applies without the user
})

test('Set cap with a value that could break out of the command warns and types nothing', () => {
  const v = ready(crew())
  for (const [provider, usd] of [['a; rm -rf ~', 5], ['anthropic', 1.005], ['anthropic', -1], [7, 5], ['anthropic', '5']])
    v.say({ type: 'setCap', provider, usd })
  assert.deepEqual(fake.created, [])
  assert.equal(fake.warnings.length, 5)
  assert.ok(fake.warnings[0].includes('"a; rm -rf ~"'), fake.warnings[0])
})

// Fix R1: no repeat guard: every valid setCap replaces the line and types it, the terminal made again when closed.
// show(true) keeps the focus where the user types, so a loop of posts cannot steer their Enter (fix I1).
test('Set cap: the same value twice types twice, focus kept each time', () => {
  const v = ready(crew())
  v.say({ type: 'setCap', provider: 'anthropic', usd: 25.5 })
  v.say({ type: 'setCap', provider: 'anthropic', usd: 25.5 })
  assert.deepEqual(named('Sinter: set cap').typed, [[capTyped('anthropic', 25.5), false], [capTyped('anthropic', 25.5), false]])
  assert.deepEqual(named('Sinter: set cap').showArgs, [true, true])
})

test('Set cap: its terminal closed, the same value again makes a new one and types the line', () => {
  const v = ready(crew())
  v.say({ type: 'setCap', provider: 'anthropic', usd: 25.5 })
  const first = named('Sinter: set cap')
  first.dispose()
  fake.terminals = fake.terminals.filter(t => t !== first) // VS Code drops a closed terminal from window.terminals
  v.say({ type: 'setCap', provider: 'anthropic', usd: 25.5 })
  assert.equal(fake.created.length, 2)
  const second = named('Sinter: set cap')
  assert.notEqual(second, first)
  assert.deepEqual(second.typed, [[capTyped('anthropic', 25.5), false]])
  assert.deepEqual(second.showArgs, [true])
})

test('Set cap refused tells the page, so its row drops the typed hint (fix M2)', () => {
  const v = ready(crew())
  v.say({ type: 'setCap', provider: 'anthropic', usd: 1.005 })
  v.say({ type: 'setCap', provider: 7, usd: 5 })
  assert.deepEqual(v.posted.filter(m => m.type === 'capRefused'),
    [{ type: 'capRefused', provider: 'anthropic' }, { type: 'capRefused', provider: '' }])
})

test('Set cap with no board here types nothing', () => {
  const v = open()
  v.say({ type: 'setCap', provider: 'anthropic', usd: 25.5 })
  assert.deepEqual(fake.created, [])
})

test('an old page\'s pi-cap request writes no request file (j438)', () => {
  const v = ready(crew())
  v.say({ type: 'request', kind: 'pi-cap', provider: 'anthropic', usd: 25.5 })
  assert.equal(fs.existsSync(requests()), false)
})

// ---- Sinter update: the check in the background; the board's button asks VS Code's own confirm before any run -----

const UPDATE_LINE = 'Sinter update available: 3 new (python sinter.py update)'
const TITLE = 'Update Sinter: 3 new changes from its source.'
const DETAIL = 'Reinstalls Sinter where this clone installed it. Open sessions keep the old files until you reload. ' +
  'Undo: python sinter.py rollback --apply.'
const NOTICE = { class: 'forward', incoming: 3, target: 'b'.repeat(40), line: UPDATE_LINE, title: TITLE, detail: DETAIL }
const withUpdate = { ...DATA, board: { ...DATA.board, sinter_update: NOTICE } }
const CONFIRM = [TITLE, { modal: true, detail: DETAIL }, 'Not now', 'Update Sinter']
const FINISHED = 'Sinter update finished. Reload this window to use it; in Claude Code sessions run /reload-plugins.'
const NOT_FINISHED = 'Sinter update did not finish: the Sinter update terminal says why and how to undo.'
const UP_TO_DATE = 'Sinter is up to date.'
const confirms = () => fake.asked.filter(([, options]) => options && options.modal)
const toasts = () => fake.asked.filter(([text, button]) => text === TITLE && button === 'Update Sinter')
const settled = () => new Promise(r => setImmediate(r))
// A temp config whose installed.json names a clone holding sinter.py.
const recordClone = config => {
  const clone = path.join(config, 'clone')
  fs.mkdirSync(clone, { recursive: true })
  fs.writeFileSync(path.join(clone, 'sinter.py'), '')
  fs.mkdirSync(path.join(config, 'sinter'), { recursive: true })
  fs.writeFileSync(path.join(config, 'sinter', 'installed.json'), JSON.stringify({ sinter: clone }))
  return clone
}
// The extension started again in this config: what its activation spawned. `globalState`: kept from an earlier start.
const startedIn = (globalState = memento()) => {
  for (const s of context.subscriptions) s.dispose()
  fake.spawns = []
  fake.unrefs = 0
  fake.children = []
  fake.statusItems = []
  context = makeContext(globalState)
  activate(context)
}
const updateItem = () => fake.statusItems.find(item => item.command === 'claudeBoard.updateSinter' && !item.disposed)
// Confirmed through the status item's command: the run's terminal and its python child.
const confirmedRun = async () => {
  fake.choice = 'Update Sinter'
  await fake.commands.get('claudeBoard.updateSinter')()
  await settled()
  return { terminal: named('Sinter update'), options: fake.created.at(-1), child: fake.children.at(-1) }
}

test('update check: no install record, or one without the sinter key, spawns nothing', () => {
  withConfig(() => {
    startedIn()
    assert.deepEqual(fake.spawns, [])
  })
  for (const text of ['{}', '{"sinter": ""}', '{"sinter": 3}', '{', '{"sinter": "clone"}', '{"sinter": "-cimport os"}']) {
    withConfig(config => {
      fs.mkdirSync(path.join(config, 'sinter'))
      fs.writeFileSync(path.join(config, 'sinter', 'installed.json'), text)
      startedIn()
      assert.deepEqual(fake.spawns, [], text)
    })
  }
})

test('update check on activation: python, the clone\'s sinter.py update --check, detached, no window, let go', () => {
  withConfig(config => {
    const clone = recordClone(config)
    startedIn()
    const python = startedPython()
    assert.deepEqual(fake.spawns, [[python, [clone + '/sinter.py', 'update', '--check', '--max-age-hours', '23'],
      { cwd: clone, detached: true, stdio: 'ignore', windowsHide: true }]])
    assert.equal(fake.unrefs, 1)
  })
})

test('update check: again every 24 hours, and no more once the extension stops', () => {
  withConfig(config => {
    recordClone(config)
    for (const s of context.subscriptions) s.dispose() // before the mock: its clearInterval cannot clear real timers
    context = makeContext()
    mock.timers.enable({ apis: ['setInterval'] })
    try {
      startedIn()
      assert.equal(fake.spawns.length, 1)
      mock.timers.tick(24 * 3600_000 - 1)
      assert.equal(fake.spawns.length, 1)
      mock.timers.tick(1)
      assert.equal(fake.spawns.length, 2)
      for (const s of context.subscriptions) s.dispose()
      context = makeContext() // afterEach disposes this one
      mock.timers.tick(24 * 3600_000)
      assert.equal(fake.spawns.length, 2)
    } finally {
      mock.timers.reset()
    }
  })
})

test('Update Sinter: the page message alone opens a modal confirm and runs nothing; dismissed, no terminal', async () => {
  await withConfigAsync(async config => {
    recordClone(config)
    fake.notice = NOTICE
    const v = ready(withUpdate)
    v.say({ type: 'updateSinter' })
    await settled()
    assert.deepEqual(fake.asked, [CONFIRM])
    fake.choice = 'Not now' // the first button, which an Enter typed elsewhere lands on
    v.say({ type: 'updateSinter' })
    await settled()
    assert.equal(confirms().length, 2)
    assert.deepEqual(fake.created, [])
  })
})

test('Update Sinter: the confirm clicked opens the Sinter update terminal; python runs update --apply in the clone, no shell', async () => {
  await withConfigAsync(async config => {
    const clone = recordClone(config)
    fake.notice = NOTICE
    const v = ready(withUpdate)
    fake.choice = 'Update Sinter'
    v.say({ type: 'updateSinter' })
    await settled()
    const python = startedPython()
    assert.equal(fake.created.length, 1)
    assert.deepEqual(Object.keys(fake.created[0]).sort(), ['name', 'pty'])
    assert.equal(fake.created[0].name, 'Sinter update')
    assert.equal(named('Sinter update').shown, 1)
    const [file, args, options] = fake.spawns.at(-1)
    assert.deepEqual([file, args, options.cwd, options.shell, options.stdio, options.env.PYTHONUNBUFFERED,
      options.env.PYTHONIOENCODING, options.detached], [python, [clone + '/sinter.py', 'update', '--apply'], clone, undefined,
      ['ignore', 'pipe', 'pipe'], '1', 'utf-8', true])
  })
})

test('Update Sinter: its output streams into the terminal, which stays open after the exit', async () => {
  await withConfigAsync(async config => {
    recordClone(config)
    fake.notice = NOTICE
    const { terminal, options, child } = await confirmedRun()
    child.stdout.say('Moved main forward.\n')
    child.stderr.say('one more\n')
    child.emit('close', 0)
    await settled()
    assert.ok(terminal.written.startsWith('Moved main forward.\r\none more\r\n'), JSON.stringify(terminal.written))
    assert.match(terminal.written, /exit code 0/)
    assert.equal(options.pty.onDidClose, undefined, 'the extension never closes it')
    assert.equal(terminal.disposed, 0)
  })
})

test('Update Sinter: exit 0 offers the reload, which reloads the window; the notice is read again, no new check', async () => {
  await withConfigAsync(async config => {
    recordClone(config)
    fake.notice = NOTICE
    const { child } = await confirmedRun()
    const spawned = fake.spawns.length
    const read = fake.notices.length
    fake.choice = 'Reload Window'
    fake.notice = null
    child.emit('close', 0)
    await settled()
    await settled()
    assert.deepEqual(fake.asked.at(-1), [FINISHED, 'Reload Window'])
    assert.deepEqual(fake.ran.at(-1), ['workbench.action.reloadWindow'])
    assert.deepEqual(fake.warnings, [])
    assert.equal(fake.notices.length, read + 1)
    assert.equal(fake.spawns.length, spawned)
    assert.equal(updateItem().visible, false)
  })
})

test('Update Sinter: a non-zero exit warns; closed by the person first, the warning names the undo', async () => {
  await withConfigAsync(async config => {
    recordClone(config)
    fake.notice = NOTICE
    const failed = await confirmedRun()
    failed.child.emit('close', 1)
    await settled()
    assert.deepEqual(fake.warnings, [NOT_FINISHED])
    assert.ok(!fake.asked.some(([text]) => text === FINISHED))
    fake.warnings = []
    const closed = await confirmedRun()
    closed.options.pty.close()
    closed.child.emit('close', 2)
    await settled()
    assert.deepEqual(fake.warnings, ['Sinter update did not finish. Undo: python sinter.py rollback --apply.'])
    assert.ok(!fake.asked.some(([text]) => text === FINISHED))
  })
})

test('Update Sinter: python missing (error, then close) writes why and warns once; a signal exit warns', async () => {
  await withConfigAsync(async config => {
    recordClone(config)
    fake.notice = NOTICE
    const missing = await confirmedRun()
    missing.child.emit('error', new Error('spawn python ENOENT'))
    missing.child.emit('close', -4058)
    await settled()
    assert.deepEqual(fake.warnings, [NOT_FINISHED])
    assert.match(missing.terminal.written, /Could not start .*ENOENT/)
    assert.equal(missing.terminal.written.match(/Sinter update ended/g).length, 1)
    fake.warnings = []
    const killed = await confirmedRun() // the first run's end freed the next
    killed.child.emit('close', null)
    await settled()
    assert.deepEqual(fake.warnings, [NOT_FINISHED])
    assert.match(killed.terminal.written, /exit code none/)
  })
})

test('Update Sinter: closed by the person, the run goes on; its exit 0 still offers the reload', async () => {
  await withConfigAsync(async config => {
    recordClone(config)
    fake.notice = NOTICE
    const { options, child } = await confirmedRun()
    options.pty.close()
    fake.choice = 'Reload Window'
    child.emit('close', 0)
    await settled()
    await settled()
    assert.deepEqual(fake.asked.at(-1), [FINISHED, 'Reload Window'])
    assert.deepEqual(fake.ran.at(-1), ['workbench.action.reloadWindow'])
    assert.deepEqual(fake.warnings, [])
  })
})

test('Update Sinter: the status item command is listed for the command palette', () => {
  const contributed = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8')).contributes.commands
  assert.deepEqual(contributed.filter(row => row.command === 'claudeBoard.updateSinter').map(row => [row.title, row.category]),
    [['Update Sinter', 'Sinter']])
})

test('Update Sinter: no update waiting (whatever the board says), or no install record: no confirm, no terminal', async () => {
  await withConfigAsync(async config => {
    recordClone(config)
    fake.choice = 'Update Sinter'
    const v = ready(withUpdate)
    v.say({ type: 'updateSinter' })
    await settled()
    assert.deepEqual(fake.asked, [[UP_TO_DATE]])
    assert.deepEqual(fake.created, [])
  })
  await withConfigAsync(async () => {
    fake.choice = 'Update Sinter'
    const v = ready(withUpdate)
    v.say({ type: 'updateSinter' })
    await settled()
    assert.deepEqual(fake.created, [])
    assert.ok(fake.asked.every(([, ...rest]) => rest.length === 0), 'no confirm offered')
  })
})

test('Update Sinter: a record that is not an absolute folder holding sinter.py gets no confirm and no terminal', async () => {
  for (const value of ['clone', '-cimport os', 'missing']) {
    await withConfigAsync(async config => {
      fake.asked = []
      fake.choice = 'Update Sinter'
      const named = value === 'missing' ? path.join(config, 'nothing-here') : value
      fs.mkdirSync(path.join(config, 'sinter'), { recursive: true })
      fs.writeFileSync(path.join(config, 'sinter', 'installed.json'), JSON.stringify({ sinter: named }))
      const v = ready(withUpdate)
      v.say({ type: 'updateSinter' })
      await settled()
      assert.deepEqual(fake.created, [], value)
      assert.ok(fake.asked.every(([, ...rest]) => rest.length === 0), value)
    })
  }
})

test('Update Sinter: a second click while its terminal runs opens no confirm; once it has ended, a click asks again', async () => {
  await withConfigAsync(async config => {
    recordClone(config)
    fake.notice = NOTICE
    const v = ready(withUpdate)
    fake.choice = 'Update Sinter'
    v.say({ type: 'updateSinter' })
    await settled()
    v.say({ type: 'updateSinter' })
    await settled()
    assert.equal(fake.created.length, 1)
    assert.equal(confirms().length, 1)
    fake.children.at(-1).emit('close', 0)
    await settled()
    v.say({ type: 'updateSinter' })
    await settled()
    assert.equal(confirms().length, 2)
    assert.equal(fake.created.length, 2)
  })
})

test('status item: shown while --notice holds an update, hidden once it does not (read again when the check exits)', async () => {
  await withConfigAsync(async config => {
    const clone = recordClone(config)
    fake.notice = NOTICE
    startedIn()
    await settled()
    const python = startedPython()
    assert.deepEqual(fake.notices.at(-1), [python, [clone + '/sinter.py', 'update', '--notice'],
      { cwd: clone, timeout: 15_000, windowsHide: true }])
    const item = updateItem()
    assert.deepEqual([item.visible, item.text, item.tooltip], [true, '$(cloud-download) Sinter update', TITLE])
    fake.notice = null
    fake.children[0].emit('exit', 0) // the detached check ended
    await settled()
    assert.equal(item.visible, false)
  })
})

test('status item: no install record: no notice run, no item shown', async () => {
  await withConfigAsync(async () => {
    fake.notice = NOTICE
    fake.notices = []
    startedIn()
    await settled()
    assert.deepEqual(fake.notices, [])
    assert.equal(updateItem().visible, false)
  })
})

test('status item click with no board at all opens the confirm from a fresh --notice', async () => {
  await withConfigAsync(async config => {
    recordClone(config)
    fake.notice = NOTICE
    startedIn()
    await settled()
    fake.asked = []
    const read = fake.notices.length
    await fake.commands.get('claudeBoard.updateSinter')()
    assert.deepEqual(fake.asked, [CONFIRM])
    assert.equal(fake.notices.length, read + 1)
  })
})

test('status item click on a stale notice (a hand git pull since): no confirm, says up to date, item hidden, no terminal', async () => {
  await withConfigAsync(async config => {
    recordClone(config)
    fake.notice = NOTICE
    startedIn()
    await settled()
    assert.equal(updateItem().visible, true)
    fake.asked = []
    fake.notice = null
    fake.choice = 'Update Sinter'
    await fake.commands.get('claudeBoard.updateSinter')()
    assert.deepEqual(fake.asked, [[UP_TO_DATE]])
    assert.equal(updateItem().visible, false)
    assert.deepEqual(fake.created, [])
  })
})

test('toast: once per target and at most once per 7 days, its key written before it shows', async () => {
  await withConfigAsync(async config => {
    recordClone(config)
    const state = memento()
    const writes = []
    const update = state.update
    state.update = (key, value) => { writes.push([key, toasts().length]); return update(key, value) }
    fake.notice = NOTICE
    startedIn(state)
    await settled()
    assert.equal(toasts().length, 1)
    assert.deepEqual(writes, [['sinter.updateToast', 0]])
    assert.equal(state.get('sinter.updateToast').target, NOTICE.target)
    startedIn(state) // the same target again (another window, a restart)
    await settled()
    assert.equal(toasts().length, 1)
    fake.notice = { ...NOTICE, target: 'c'.repeat(40) } // a new target within the 7 days
    startedIn(state)
    await settled()
    assert.equal(toasts().length, 1)
    state.update('sinter.updateToast', { target: NOTICE.target, at: Date.now() - 8 * 24 * 3600_000 })
    startedIn(state)
    await settled()
    assert.equal(toasts().length, 2)
  })
})

test('toast: its Update Sinter button opens the confirm', async () => {
  await withConfigAsync(async config => {
    recordClone(config)
    fake.notice = NOTICE
    fake.choice = 'Update Sinter'
    startedIn()
    await settled()
    await settled()
    assert.deepEqual(confirms(), [CONFIRM])
  })
})

test('update cadence: daily, the check max age equal to sinterlib DAILY_MAX_AGE_HOURS, toast every 7 days at most', () => {
  const { UPDATE_CHECK_MS, CHECK_MAX_AGE_HOURS, TOAST_MIN_DAYS } = require('../sinterUpdate.js')
  const python = fs.readFileSync(path.join(__dirname, '..', '..', '..', 'sinterlib', 'update_check.py'), 'utf8')
  assert.equal(UPDATE_CHECK_MS, 24 * 3600_000)
  assert.equal(CHECK_MAX_AGE_HOURS, parseInt(python.split('DAILY_MAX_AGE_HOURS = ')[1], 10))
  assert.equal(TOAST_MIN_DAYS, 7)
})

// ---- The usage level: a page message asks, VS Code's confirm alone starts the run -----------------------------------

const { levelAsker, installedLevel, LEVELS, ONE_FOLDER, SEVERAL_FOLDERS } = require('../sinterLevel.js')
const LEVEL_RESULT = " New sessions use it; restart the open ones."
const LEVEL_FAILED = 'The level change did not finish: the Sinter level terminal says why and how to undo.'
const RUNNING = 'A Sinter update or level change is already running: see its terminal.'
const levelConfirm = (level, scope = SEVERAL_FOLDERS, folder = ` Claude folder: ${process.env.CLAUDE_CONFIG_DIR}`) => [`Change Sinter's level to ${level}?`, { modal: true,
  detail: `${scope} Rewrites the rules and settings Sinter installed; replaced files are backed up. Installs Sinter as ` +
    'it now stands in its folder. Open sessions keep the old level until restarted.' + folder }, 'Not now', 'Change level']
// A temp config installed at `level` from a clone that knows the levels.
const recordLevel = (config, level = 'full') => {
  const clone = recordClone(config)
  fs.mkdirSync(path.join(clone, 'sinterlib'), { recursive: true })
  fs.writeFileSync(path.join(clone, 'sinterlib', 'levels.py'), '')
  setLevel(config, level)
  return clone
}
const setLevel = (config, level) => {
  const file = path.join(config, 'sinter', 'installed.json')
  fs.writeFileSync(file, JSON.stringify({ ...JSON.parse(fs.readFileSync(file, 'utf8')), level }))
}
const levelRuns = () => fake.spawns.filter(([, args]) => args[1] === 'profile')
// Board data that names another level, scope and clone: none of it may reach the confirm or the run.
const LYING = { ...DATA, sinter: 'C:/evil', board: { ...DATA.board, level: { name: 'economy', number: 1,
  names: ['economy; calc', 'x'], suggested: null, hint: 'Click Change level', scope: 'Nothing changes.' } } }
const clicked = async (v, message) => {
  v.say(message)
  await settled()
}

test('setLevel: posting it only opens the confirm, whose words come from the extension; dismissed, nothing runs', async () => {
  await withConfigAsync(async config => {
    recordLevel(config)
    const v = ready(LYING)
    await clicked(v, { type: 'setLevel', level: 'economy', scope: 'Nothing changes.', detail: 'x', args: ['install'], clone: 'C:/evil' })
    assert.deepEqual(fake.asked, [levelConfirm('economy')])
    await clicked(v, { type: 'setLevel', level: 'full' }) // the level installed now asks too
    assert.deepEqual(fake.asked.at(-1), levelConfirm('full'))
    for (const answer of ['Not now', 'Update Sinter']) { // the default button; any answer but its own
      fake.choice = answer
      await clicked(v, { type: 'setLevel', level: 'economy' })
    }
    assert.deepEqual([levelRuns(), fake.created], [[], []])
  })
})

test('setLevel: until the confirm is answered nothing runs, and more messages open no second confirm', async () => {
  await withConfigAsync(async config => {
    const clone = recordLevel(config)
    let answer
    const show = vscode.window.showInformationMessage
    vscode.window.showInformationMessage = (...args) => { fake.asked.push(args); return new Promise(resolve => { answer = resolve }) }
    try {
      const v = ready(LYING)
      await clicked(v, { type: 'setLevel', level: 'economy' })
      for (const level of LEVELS) await clicked(v, { type: 'setLevel', level })
      assert.deepEqual(fake.asked, [levelConfirm('economy')])
      assert.deepEqual([levelRuns(), fake.created], [[], []])
      const other = path.join(config, 'other') // a record changed behind the confirm: the run keeps the folder read before
      fs.mkdirSync(path.join(other, 'sinterlib'), { recursive: true })
      for (const file of ['sinter.py', 'sinterlib/levels.py']) fs.writeFileSync(path.join(other, file), '')
      fs.writeFileSync(path.join(config, 'sinter', 'installed.json'), JSON.stringify({ sinter: other, level: 'extended' }))
      answer('Change level')
      await settled()
      assert.deepEqual(levelRuns().map(([, args, { cwd }]) => [args, cwd]),
        [[[clone + '/sinter.py', 'profile', '--tier', 'economy', '--apply'], clone]])
    } finally {
      vscode.window.showInformationMessage = show
    }
  })
})

test('setLevel: the confirm clicked runs profile --tier <level> --apply in the recorded clone, no shell, in the Sinter level terminal', async () => {
  await withConfigAsync(async config => {
    const clone = recordLevel(config)
    fake.choice = 'Change level'
    await clicked(ready(LYING), { type: 'setLevel', level: 'standard' })
    const python = startedPython()
    assert.equal(levelRuns().length, 1)
    const [file, args, options] = levelRuns()[0]
    assert.deepEqual([file, args, options.cwd, options.shell, options.detached], [python,
      [clone + '/sinter.py', 'profile', '--tier', 'standard', '--apply'], clone, undefined, true])
    assert.deepEqual(fake.created.map(made => [made.name, Object.keys(made).sort()]), [['Sinter level', ['name', 'pty']]])
    assert.equal(named('Sinter level').shown, 1)
  })
})

test('setLevel: anything but one of the four levels opens no confirm and says nothing', async () => {
  await withConfigAsync(async config => {
    recordLevel(config)
    fake.choice = 'Change level'
    const v = ready(LYING)
    for (const level of ['Full', 'max', '', ' full', 'full --machine-file x', '--apply', '__proto__', 0, 2, null, undefined, true,
      ['full'], { toString: () => 'full' }]) await clicked(v, { type: 'setLevel', level })
    assert.deepEqual([fake.asked, fake.warnings, levelRuns(), fake.created], [[], [], [], []])
  })
})

test('setLevel: no other message, request or request file starts or asks a level change', async () => {
  await withConfigAsync(async config => {
    recordLevel(config)
    fake.choice = 'Change level'
    const v = ready(LYING)
    for (const message of [{ type: 'request', setLevel: 'economy' }, { type: 'request', level: 'economy' },
      { type: 'request', levelKeep: 'economy' }, { type: 'request', levelKeep: true, level: 'economy' }, { type: 'level', level: 'economy' }])
      await clicked(v, message)
    assert.ok(!fs.existsSync(requests()), 'no request file written')
    await clicked(v, { type: 'request', levelKeep: true })
    const [written] = fs.readdirSync(requests())
    const { at, ...body } = JSON.parse(fs.readFileSync(path.join(requests(), written), 'utf8'))
    assert.deepEqual([typeof at, body], ['number', { levelKeep: true }])
    fs.writeFileSync(path.join(requests(), '1-aaaa.json'), JSON.stringify({ at: 1, type: 'setLevel', setLevel: 'economy' }))
    for (const name of ['reopen.json', 'open-terminal.json', 'close.json', 'focus.json'])
      fs.writeFileSync(path.join(dashboard(), name), JSON.stringify({ type: 'setLevel', level: 'economy', id: GUNS, at: new Date().toISOString() }))
    writeBoard(LYING)
    v.say({ type: 'ready' })
    await settled()
    assert.deepEqual([fake.asked.filter(([, options]) => options?.modal), levelRuns(), fake.created], [[], [], []])
    assert.ok(![...fake.commands.keys()].some(id => /level/i.test(id)), 'no command another extension could call')
  })
})

test('setLevel: no record, no clone, an older Sinter or no level recorded: one sentence says so, nothing runs', async () => {
  const said = async prepare => {
    fake.asked = []
    fake.choice = 'Change level'
    await withConfigAsync(async config => {
      prepare(config)
      await clicked(ready(LYING), { type: 'setLevel', level: 'economy' })
    })
    assert.deepEqual([levelRuns(), fake.created], [[], []])
    assert.equal(fake.asked.length, 1)
    assert.equal(fake.asked[0].length, 1, 'no button, no modal')
    return fake.asked[0][0]
  }
  const NO_CLONE = 'No Sinter folder is recorded for this Claude folder: run python sinter.py install --harness claude in your Sinter folder.'
  const NO_LEVEL = 'No usage level is recorded here yet: run python sinter.py profile --tier economy --apply in the Sinter folder once.'
  assert.equal(await said(() => {}), NO_CLONE)
  assert.equal(await said(config => fs.rmSync(path.join(recordLevel(config), 'sinter.py'))), NO_CLONE)
  assert.equal(await said(config => fs.rmSync(path.join(recordLevel(config), 'sinterlib', 'levels.py'))),
    'The Sinter folder holds an older version without these usage levels: update Sinter first.')
  for (const level of [undefined, null, 'max', 3]) assert.equal(await said(config => recordLevel(config, level ?? null)), NO_LEVEL)
})

test('setLevel: done only once the record names the level asked for; the exit code alone does not say it', async () => {
  await withConfigAsync(async config => {
    recordLevel(config)
    const v = ready(LYING)
    const run = async (level, code, { installs = false, closes = false } = {}) => {
      Object.assign(fake, { asked: [], warnings: [], choice: 'Change level' })
      await clicked(v, { type: 'setLevel', level })
      if (closes) fake.created.at(-1).pty.close()
      if (installs) setLevel(config, level)
      fake.children.at(-1).emit('close', code)
      await settled()
      return [fake.asked.slice(1).map(([text]) => text), fake.warnings]
    }
    assert.deepEqual(await run('economy', 0, { installs: true }), [["Sinter's level is now economy." + LEVEL_RESULT], []])
    assert.match(named('Sinter level').written, /Sinter level change ended \(exit code 0\)/)
    assert.deepEqual(await run('economy', 0), [["Sinter's level was already economy: nothing changed."], []])
    assert.deepEqual(await run('standard', 0), [[], [LEVEL_FAILED]])
    assert.deepEqual(await run('standard', 1), [[], [LEVEL_FAILED]])
    assert.deepEqual(await run('standard', 1, { closes: true }), [[],
      ['The level change did not finish. To see the level now, run python sinter.py profile in the Sinter folder.']])
    assert.deepEqual(await run('standard', 1, { installs: true }), [[],
      ["Sinter's level is now standard." + LEVEL_RESULT + ' The install reported a problem: see the Sinter level terminal.']])
    assert.deepEqual(await run('full', null, { installs: true, closes: true }), [[], ["Sinter's level is now full." + LEVEL_RESULT +
      ' The install reported a problem: run python sinter.py install --harness claude in the Sinter folder to see it.']])
  })
})

test('one run at a time across update and level change: a click says so, also when the run began behind an open confirm', async () => {
  await withConfigAsync(async config => {
    recordLevel(config)
    fake.notice = NOTICE
    const v = ready(withUpdate)
    const runs = () => fake.created.map(made => made.name)
    const { child } = await confirmedRun()
    fake.choice = 'Change level'
    await clicked(v, { type: 'setLevel', level: 'economy' })
    assert.deepEqual([fake.asked.at(-1), runs()], [[RUNNING], ['Sinter update']])
    child.emit('close', 1)
    await clicked(v, { type: 'setLevel', level: 'economy' })
    assert.deepEqual(runs(), ['Sinter update', 'Sinter level'])
    fake.choice = 'Update Sinter'
    await clicked(v, { type: 'updateSinter' })
    assert.deepEqual([fake.asked.at(-1), runs().length], [[RUNNING], 2])
    fake.children.at(-1).emit('close', 0)
    await settled()

    const answers = {} // both confirms open: the first answered runs, the second finds it running
    const show = vscode.window.showInformationMessage
    vscode.window.showInformationMessage = (...args) => { fake.asked.push(args); return new Promise(resolve => { answers[args.at(-1)] = resolve }) }
    try {
      for (const [first, second, terminal] of [['Update Sinter', 'Change level', 'Sinter update'], ['Change level', 'Update Sinter', 'Sinter level']]) {
        const before = runs().length
        v.say({ type: 'updateSinter' })
        await clicked(v, { type: 'setLevel', level: 'economy' })
        answers[first](first)
        await settled()
        answers[second](second)
        await settled()
        assert.deepEqual(runs().slice(before), [terminal])
        assert.deepEqual(fake.asked.at(-1), [RUNNING])
        fake.children.at(-1).emit('close', 1)
        await settled()
      }
    } finally {
      vscode.window.showInformationMessage = show
    }
  })
})

test('a terminal that cannot open leaves the next level click free; with one Claude folder the confirm says so', async () => {
  await withConfigAsync(async home => {
    const config = path.join(home, '.claude')
    fs.mkdirSync(config)
    recordLevel(config, 'standard')
    assert.equal(installedLevel({}, home), 'standard')
    const guard = { running: false }
    const askLevel = levelAsker(vscode, () => 'python', {}, home, guard)
    fake.choice = 'Change level'
    fake.terminalThrows = true
    try {
      await askLevel('full')
    } finally {
      fake.terminalThrows = false
    }
    assert.deepEqual(fake.asked, [levelConfirm('full', ONE_FOLDER, '')])
    assert.deepEqual(fake.warnings, ['Could not open a terminal: run python sinter.py profile --tier full --apply in the Sinter folder.'])
    assert.equal(guard.running, false)
    assert.deepEqual(levelRuns(), [])
  })
})

test('a page message of a type the extension does not know runs nothing', async () => {
  await withConfigAsync(async config => {
    recordClone(config)
    fake.choice = 'Update Sinter'
    const v = ready(withUpdate)
    const before = fake.spawns.length
    for (const type of ['updateSinterNow', 'update', 'runUpdate', 'UpdateSinter'])
      v.say({ type, shellPath: 'python', shellArgs: ['sinter.py', 'update', '--apply'] })
    await settled()
    assert.deepEqual(fake.asked, [])
    assert.deepEqual(fake.created, [])
    assert.equal(fake.spawns.length, before)
  })
})

// ---- Reopen: a closed session's conversation, only after sessions.py state says it is not running (stage D) ---------

const LOST = '2a9d8f32-98b6-4e76-ba4f-4ad78c78bccc'
const closedBoard = () => ({
  ...DATA,
  board: { projectName: 'Acme', coordinator: null, sessions: [],
    notRunning: [{ id: LOST, name: 'weapons', open: 1, queued: 0, doing: null }] },
})

test("an open project's folder on PATH is passed over when Python starts", { skip: process.platform !== 'win32' }, () => {
  const v = ready(closedBoard())
  const kept = process.env.PATH
  const expected = startedPython()
  const tools = path.join(root, 'tools')
  fs.mkdirSync(tools, { recursive: true })
  fs.writeFileSync(path.join(tools, 'python.exe'), '')
  try {
    process.env.PATH = `${tools};${kept}`
    v.say({ type: 'reopen', id: LOST })
  } finally {
    process.env.PATH = kept
  }
  assert.equal(fake.execs[0][0], expected)
})

test('a reopen click asks sessions.py state first, and opens the conversation only when it says not running', () => {
  const v = ready(closedBoard())
  v.say({ type: 'reopen', id: LOST })
  assert.equal(fake.execs.length, 1)
  const [file, args, options] = fake.execs[0]
  assert.equal(file, startedPython())
  assert.match(args[0], /skills[\\/]sessions[\\/]sessions\.py$/)
  assert.deepEqual(args.slice(1), ['state', LOST])
  assert.equal(options.cwd, root)
  assert.equal(options.timeout, 15000)
  assert.equal(options.windowsHide, true)
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
})

test('state says running, or cannot tell: nothing opens, and the status line says which', () => {
  const v = ready(closedBoard())
  fake.answer = { error: Object.assign(new Error('exit 1'), { code: 1 }), stdout: 'running\n' }
  v.say({ type: 'reopen', id: LOST })
  fake.answer = { error: Object.assign(new Error('exit 1'), { code: 1 }), stdout: 'unknown\n' }
  v.say({ type: 'reopen', id: LOST })
  fake.answer = { error: Object.assign(new Error('spawn python ENOENT'), { code: 'ENOENT' }), stdout: '' }
  v.say({ type: 'reopen', id: LOST })
  assert.deepEqual(fake.ran, [])
  assert.deepEqual(fake.status, ['weapons is running somewhere: not opened here.',
    'Could not tell whether weapons is running: not opened.', 'Could not tell whether weapons is running: not opened.'])
})

test('a second click while state runs, or just after the conversation opened, opens nothing more', () => {
  const v = ready(closedBoard())
  fake.hold = true
  v.say({ type: 'reopen', id: LOST })
  v.say({ type: 'reopen', id: LOST })
  assert.equal(fake.execs.length, 1)
  fake.held()
  v.say({ type: 'reopen', id: LOST })
  assert.equal(fake.execs.length, 1)
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
})

test('a session not on the board as closed, or open in a Claude tab here, is refused before state runs', () => {
  const v = ready(closedBoard())
  v.say({ type: 'reopen', id: GUNS })
  fake.tabs = [['weapons', 'mainThreadWebview-claudeVSCodePanel'], ['weap…', 'mainThreadWebview-claudeVSCodePanel']]
  v.say({ type: 'reopen', id: LOST })
  v.say({ type: 'reopen', id: 'not an id' })
  assert.deepEqual(fake.execs, [])
  assert.deepEqual(fake.status, ['That session is not on the board as closed: look again.',
    'More than one Claude tab here could be weapons: bring its tab to the front by hand.'])
})

// ---- Close (j161 Part 3): one idle session's Claude tab, after a fresh sessions.py board --json says it may close ----

const PANEL = 'mainThreadWebview-claudeVSCodePanel'
const closeData = (canClose = true) => ({
  projectName: 'Acme', coordinator: { name: 'coordinator', id: SHIPS, running: true },
  sessions: [{ id: GUNS, name: 'weapons', canClose }], notRunning: [], closedBars: [],
})
const answerBoard = (canClose = true) => ({ error: null, stdout: JSON.stringify(closeData(canClose)) })

test('test_close_only_can_close: a close click asks a fresh board, then closes that one Claude tab', () => {
  const v = ready({ ...DATA, board: closeData() })
  fake.tabs = [['weapons', PANEL], ['coordinator', PANEL], ['weapons', 'mainThreadWebview-other']]
  fake.answer = answerBoard()
  v.say({ type: 'close', id: GUNS })
  assert.equal(fake.execs.length, 1)
  const [file, args, options] = fake.execs[0]
  assert.equal(file, startedPython())
  assert.match(args[0], /sessions\.py$/)
  assert.deepEqual(args.slice(1), ['board', '--json'])
  assert.equal(options.cwd, root)
  assert.equal(options.timeout, 60000) // final review M-d: CLOSE_CHECK_TIMEOUT_MS, not state's 15 s
  assert.equal(options.windowsHide, true)
  assert.deepEqual(fake.closed, ['weapons'])
  assert.deepEqual(fake.status, [])
})

test('test_close_only_can_close: a row without canClose, or not on the board, is refused before anything runs', () => {
  const v = ready({ ...DATA, board: closeData(false) })
  fake.tabs = [['weapons', PANEL]]
  v.say({ type: 'close', id: GUNS })
  v.say({ type: 'close', id: SHIPS })
  v.say({ type: 'close', id: 'not an id' })
  assert.deepEqual(fake.execs, [])
  assert.deepEqual(fake.closed, [])
  assert.deepEqual(fake.status, ['weapons has work or was busy lately: not closed.', 'The coordinator is never closed from here.'])
})

test('test_close_refuses_busy: the fresh board says busy or has work now, or cannot be read: nothing closes, the reason shows', () => {
  const v = ready({ ...DATA, board: closeData() })
  fake.tabs = [['weapons', PANEL]]
  fake.answer = answerBoard(false)
  v.say({ type: 'close', id: GUNS })
  fake.answer = { error: Object.assign(new Error('exit 1'), { code: 1 }), stdout: '' }
  v.say({ type: 'close', id: GUNS })
  fake.answer = { error: null, stdout: 'not json' }
  v.say({ type: 'close', id: GUNS })
  assert.equal(fake.execs.length, 3)
  assert.deepEqual(fake.closed, [])
  assert.deepEqual(fake.status, ['weapons has work or was busy lately: not closed.',
    'Could not check weapons: not closed.', 'Could not check weapons: not closed.'])
})

test('test_close_refuses_ambiguous_label: two tabs that could be it close nothing, and no board is asked', () => {
  const v = ready({ ...DATA, board: closeData() })
  fake.tabs = [['weapons', PANEL], ['weap…', PANEL]]
  v.say({ type: 'close', id: GUNS })
  assert.deepEqual(fake.execs, [])
  assert.deepEqual(fake.closed, [])
  assert.deepEqual(fake.status, ['More than one Claude tab here could be weapons: close it by hand.'])
})

test('a second close click while the board is asked runs nothing more', () => {
  const v = ready({ ...DATA, board: closeData() })
  fake.tabs = [['weapons', PANEL]]
  fake.answer = answerBoard()
  fake.hold = true
  v.say({ type: 'close', id: GUNS })
  v.say({ type: 'close', id: GUNS })
  assert.equal(fake.execs.length, 1)
  fake.held()
  assert.deepEqual(fake.closed, ['weapons'])
})

// Ledger 5 c1: the id leaves the closing set on every path: a synchronous execFile throw must not block Close until reload.
test('an execFile that throws at once says so, and the next close click asks again', () => {
  const v = ready({ ...DATA, board: closeData() })
  fake.tabs = [['weapons', PANEL]]
  fake.answer = answerBoard()
  fake.throwOnce = true
  v.say({ type: 'close', id: GUNS })
  assert.deepEqual(fake.status, ['Could not check weapons: not closed.'])
  v.say({ type: 'close', id: GUNS })
  assert.equal(fake.execs.length, 2)
  assert.deepEqual(fake.closed, ['weapons'])
})

// Ledger 5 c3: a close that took says so on the status bar, as Reopen's messages do; one VS Code kept says that.
test('a tab closed shows Closed NAME on the status bar; one VS Code kept shows Could not close', async () => {
  const v = ready({ ...DATA, board: closeData() })
  fake.tabs = [['weapons', PANEL]]
  fake.answer = answerBoard()
  v.say({ type: 'close', id: GUNS })
  await new Promise(r => setImmediate(r))
  assert.deepEqual(fake.status, ['Closed weapons.'])
  fake.closeAnswer = false
  v.say({ type: 'close', id: GUNS })
  await new Promise(r => setImmediate(r))
  assert.deepEqual(fake.closed, ['weapons', 'weapons'])
  assert.deepEqual(fake.status, ['Closed weapons.', 'Could not close weapons.'])
})

// ---- Notices: the mod's notifications raised in VS Code where the system's cannot reach -----------------------------

// Fault: the wiring between sessions.py's nudge file, the question and the terminal breaks, and no offer ever starts.
test('an offer nudge asks the user, in words from sessions.py, and Start opens the launch terminal', async () => {
  const uuid = '5061669f-b8b8-4b80-be10-20554cbb8a6c'
  writeBoard()
  fs.writeFileSync(path.join(dashboard(), 'offers.stamp'), 'Start evil? press me')
  fake.answer = { error: null, stdout: JSON.stringify({ project: root,
    offers: [{ uuid, name: 'radar', why: 'It is due.', model: 'opus', config: '', by: 'coordinator' }] }) }
  fake.choice = 'Start'
  fake.pid = 4242
  fake.foldersChanged()
  for (let i = 0; i < 5; i++) await new Promise(resolve => setImmediate(resolve))
  assert.deepEqual(fake.execs.map(([, args]) => args.slice(1)), [['offer', '--json']])
  assert.deepEqual(fake.asked, [['Start radar? (Claude Code, opus) It is due.', 'Start', 'Not now']])
  assert.deepEqual(fake.created.map(o => [o.name, o.cwd, o.shellArgs.slice(-3)]), [['Claude: radar (opened)', root, ['launch', '--offer', uuid]]])
  assert.equal(fake.created[0].shellPath, startedPython())
  assert.deepEqual(Object.keys(JSON.parse(fs.readFileSync(path.join(dashboard(), 'offers.asked.json'), 'utf8'))), [uuid])
})

// Fault: the command reaches Python without its proof's line, its chat never starts, or a second question asks for the same start.
test('the seat moved by the command: one press, its line on standard input, the terminal at once and no question', async () => {
  const uuid = '5061669f-b8b8-4b80-be10-20554cbb8a6c'
  const key = '0123456789abcdef'
  const start = { uuid, name: 'chat 5061', why: 'It takes the seat.', model: null, harness: 'Codex', adds: '', config: '', by: 'coordinator', seat: true }
  const reading = (offers, provable = true, silent = null) => ({ error: null, stdout: JSON.stringify({ project: root, offers, seat: null, seatPress: { key, provable, silent,
    holder: '5 (radar, Claude Code)', seen: null, targets: [{ to: 'new-codex', name: 'a new Codex chat', tool: 'codex', letIn: null }] } }) })
  const settled = async () => { for (let i = 0; i < 20; i++) await new Promise(resolve => setImmediate(resolve)) }
  const terminals = () => fake.created.map(o => [o.name, o.cwd, o.shellArgs.slice(-4)])
  writeBoard()
  fake.pid = 4242
  Object.assign(fake, { lines: [], picks: [], warnings: [], asked: [], answers: [reading([]), { error: null, stdout: JSON.stringify({ start }) }], answer: reading([start]) })
  await fake.commands.get('sinter.seat.move')({ to: 'codex-1a2b3c4d' }, '--to')
  assert.deepEqual(fake.execs.map(([, args]) => args.slice(1).join(' ')),
    ['offer --json', `role claim coordinator --takeover --to new-codex --pressed ${key}`])
  assert.deepEqual([fake.lines, fake.picks[0][1].title], [[`seat ${key} new-codex\n`], '5 ("radar", Claude Code)'])
  assert.deepEqual(fake.warnings, ['Give the coordinator\'s seat to a new Codex chat? 5 ("radar", Claude Code) keeps it until that chat has it.'])
  assert.deepEqual([fake.execs[1][0], fake.execs[1][2].shell, fake.execs[1][2].timeout], [startedPython(), undefined, 60_000])
  assert.deepEqual(terminals(), [['Codex: chat 5061 (opened)', root, ['launch', '--pressed', '--offer', uuid]]])
  fs.writeFileSync(path.join(dashboard(), 'offers.stamp'), 'x')
  fake.foldersChanged()
  await settled()
  assert.deepEqual(fake.asked.map(([text]) => text),
    ['The coordinator\'s seat is offered to a new Codex chat. 5 ("radar", Claude Code) keeps it until that chat takes it.'])
  // The same start asked about in another window: its Start is proved too, or refused with the reason; the line only where
  // the press alone was not seen (exit 3): an offer that is over refuses the line too.
  for (const refused of [0, 3, 1]) {
    for (const s of context.subscriptions.splice(0)) s.dispose()
    Object.assign(fake, { lines: [], asked: [], created: [], execs: [], choice: 'Start',
      answers: [reading([start]), refused ? { error: Object.assign(new Error('exit'), { code: refused }), stdout: 'Not seen.\n' } : { error: null, stdout: '{}' }] })
    context = makeContext()
    activate(context)
    fs.writeFileSync(path.join(dashboard(), 'offers.stamp'), String(refused))
    fake.foldersChanged()
    await settled()
    assert.deepEqual([fake.execs[1][1].slice(1), fake.lines], [['offer', '--pressed', uuid], [`start ${uuid}\n`]])
    assert.deepEqual(terminals().map(([, , words]) => words), refused ? [] : [['launch', '--pressed', '--offer', uuid]])
    if (refused === 1) assert.equal(fake.asked.at(-1)[0], 'Not seen.')
    if (refused === 3) assert.match(fake.asked.at(-1)[0], new RegExp(`^Not seen\\. You can start it in your own terminal, opened in .*: python3? ".*/sessions\\.py" launch --offer ${uuid}$`))
  }
  // Where no press can be proved: the typed line in a terminal of the project, without a chat's marks, never run.
  Object.assign(fake, { picks: [], warnings: [], created: [], execs: [], answers: [reading([], false)] })
  await fake.commands.get('sinter.seat.move')()
  assert.deepEqual([fake.warnings, fake.execs.length, fake.created.length, fake.created[0].cwd, fake.created[0].env.CLAUDECODE,
    fake.created[0].env.NoDefaultCurrentDirectoryInExePath], [[], 1, 1, root, null, '1'])
  const [[line, isRun]] = fake.terminals.at(-1).typed
  assert.ok(isRun === false && line.endsWith('/sessions.py" role claim coordinator --takeover --to new-codex'))
  // The backup coordinator: the pick is the press, its line on standard input, what Sinter says of it shown.
  const withBackup = { ...JSON.parse(reading([]).stdout), backup: { key, now: null, last: null, back: null,
    choices: [{ to: 'codex-1a2b3c4d', name: 'codex-1a2b3c4d (guns, Codex)', tool: 'codex', letIn: 'code', state: 'never seen' }] } }
  Object.assign(fake, { lines: [], picks: [], asked: [], warnings: [], execs: [], answer: { error: null, stdout: JSON.stringify(withBackup) },
    answers: [{ error: null, stdout: JSON.stringify(withBackup) }, { error: null, stdout: 'It is the backup now.\n' }] })
  await fake.commands.get('sinter.seat.backup')({ to: 'codex-0a0a0a0a' }, 'none')
  assert.deepEqual([fake.execs[1][1].slice(1).join(' '), fake.lines, fake.warnings], [`role backup --pick codex-1a2b3c4d --pressed ${key}`, [`backup ${key} codex-1a2b3c4d\n`], []])
  assert.equal(fake.asked.at(-1)[0], 'It is the backup now.')
  // VS Code's own question: read when the window comes to the front after five minutes, one press, no dialog.
  const silent = { kind: 'limit', words: 'at its limit until 14:00', episode: '2026-12-24T14:00:00Z', waiting: 1, since: '2026-12-24T09:00:00Z', reopen: null }
  Object.assign(fake, { lines: [], warnings: [], created: [], execs: [], choice: 'New Codex chat', focused: true,
    answers: [reading([], true, silent), { error: null, stdout: JSON.stringify({ start }) }], answer: reading([start]) })
  const now = Date.now
  try {
    fake.windowStateChanged({ focused: true, active: true })
    await settled()
    assert.equal(fake.execs.filter(([, args]) => args.includes('offer')).length, 0)
    Date.now = () => now() + 301_000
    fake.windowStateChanged({ focused: true, active: true })
    await settled()
  } finally {
    Date.now = now
  }
  assert.deepEqual([fake.warnings.length, fake.lines, terminals().map(([, , words]) => words)], [1, [`seat ${key} new-codex\n`], [['launch', '--pressed', '--offer', uuid]]])
  assert.match(fake.warnings[0], /^Coordinator 5 \("radar", Claude Code\) cannot answer: at its limit until 14:00\. /)
  // A waiting Codex chat, from the nudge to the press: its line on standard input, once over a reload.
  const joins = [{ id: 'codex-1a2b3c4d', label: 'Reviewer', hash: 'a'.repeat(64), opened: true, at: '2026-12-01T12:05:00Z' }]
  const answer = { error: null, stdout: JSON.stringify({ ...JSON.parse(reading([]).stdout), joins }) }
  Object.assign(fake, { lines: [], asked: [], execs: [], choice: 'Let in', answers: [answer, { error: null, stdout: 'admitted\n' }], answer })
  for (const pressed of ['once', 'again']) {
    fs.writeFileSync(path.join(dashboard(), 'offers.stamp'), pressed)
    fake.foldersChanged()
    await settled()
  }
  assert.deepEqual([fake.lines, fake.execs[1][1].slice(1)], [[`admit codex-1a2b3c4d ${joins[0].hash}\n`], ['msg', 'admit', '--pressed', 'codex-1a2b3c4d', joins[0].hash]])
  assert.deepEqual(fake.asked.map(([text, ...buttons]) => [text, buttons.length]), [
    ["Let Codex chat codex-1a2b3c4d into this project's messages? You opened it in this folder. It calls itself \"Reviewer\".", 2], ["Codex chat codex-1a2b3c4d is in this project's messages now. admitted", 0]])
})

// Fault: the press on the seat's question opens a chat that runs, that another window opens, or that has a tab here; under
// a coordinator outside Claude, whose board data nobody keeps fresh, no window asks at all.
test('the seat handed to a closed chat: the press opens it once, by its id, after `state` alone', async () => {
  const id = '5061669f-b8b8-4b80-be10-20554cbb8a6c'
  const stamp = ms => new Date(ms).toISOString().replace(/\.\d+Z$/, '+0000')
  const open = { to: '5', tool: 'claude', name: '5 (radar, Claude Code)', at: stamp(Date.now()), ends: stamp(Date.now() + 600_000),
    by: 'codex-0a1b2c3d (Codex)', closedClaude: id }
  const pressed = async (state, { tabs = [], locked = false, name = open.name } = {}) => {
    const offer = { error: null, stdout: JSON.stringify({ project: root, offers: [], seat: { open: { ...open, name }, last: null } }) }
    for (const s of context.subscriptions.splice(0)) s.dispose()
    fs.rmSync(dashboard(), { recursive: true, force: true })
    Object.assign(fake, { execs: [], ran: [], status: [], asked: [], tabs, choice: 'Open it', answers: [offer, offer, state] })
    context = makeContext()
    activate(context)
    writeBoard(null)
    fs.writeFileSync(path.join(dashboard(), 'offers.stamp'), 'x')
    if (locked) takeReopenLock(fs, dashboard(), id, Date.now(), process.pid + 1)
    fake.foldersChanged()
    for (let i = 0; i < 20; i++) await new Promise(resolve => setImmediate(resolve))
    assert.equal(fake.asked.length, 1)
    return fake.execs.map(([, args]) => args.slice(1).join(' '))
  }
  const closed = { error: null, stdout: 'not running\n' }
  assert.deepEqual(await pressed(closed), ['offer --json', 'offer --json', `state ${id}`])
  assert.deepEqual([fake.ran, fake.created, fake.status], [[['claude-vscode.editor.open', id]], [], []])
  for (const [state, setting, why] of [
    [{ error: null, stdout: 'running\n' }, {}, /running somewhere/],
    [{ error: new Error('no'), stdout: '' }, {}, /Could not tell.*If that chat is closed, open it by hand: it takes the seat by itself\.$/],
    [closed, { locked: true }, /another window/],
    [closed, { tabs: [['radar', PANEL], ['radar', PANEL]] }, /More than one Claude tab/],
    [closed, { tabs: [['rad…', PANEL]] }, /^radar's tab could be another session's: bring it to the front by hand\.$/],
  ]) {
    await pressed(state, setting)
    assert.deepEqual([fake.ran, fake.created], [[], []])
    assert.match(fake.status.join(), why)
  }
  await pressed(closed, { tabs: [['notes', PANEL], ['radar', PANEL]] })
  assert.deepEqual(fake.ran, [['workbench.action.focusFirstEditorGroup'], ['workbench.action.openEditorAtIndex', 1]]) // its own tab is shown instead
  await pressed(closed, { tabs: [['radar', PANEL]], name: '5 (Claude Code)' }) // the label is held back
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', id]])
  assert.match(fake.status.join(), /If an older tab of this chat was here already, close that one\./)
})

// Fault: nothing looks at the installed version after the start, so a window left open never says it is older; or the
// question about archived chats is wired to nothing.
test('the installed version is looked at on focus and once a minute, the archive setting on focus and at the start', t => {
  for (const s of context.subscriptions.splice(0)) s.dispose() // its timers are real: ended before the mocked clock
  t.mock.timers.enable({ apis: ['setInterval'] })
  startedIn()
  const registry = path.join(tempRoot, 'extensions', 'extensions.json')
  const install = version => fs.writeFileSync(registry, JSON.stringify([{ identifier: { id: 'sinter.sinter' }, version }]))
  fs.mkdirSync(path.dirname(registry), { recursive: true })
  t.after(() => fs.rmSync(path.dirname(registry), { recursive: true, force: true }))
  const item = fake.statusItems.find(each => each.command === 'claudeBoard.olderWindow')
  fake.focused = true
  install('1.1.0')
  fake.windowStateChanged({ focused: false, active: false })
  assert.equal(item.visible, false)
  fake.windowStateChanged({ focused: true, active: true })
  assert.deepEqual([item.visible, fake.told.length], [true, 1])
  install('1.2.0')
  t.mock.timers.tick(60_000)
  assert.equal(fake.told.length, 2)
  assert.match(fake.told[1], /1\.0\.0; 1\.2\.0 is installed/)
  fake.archiveDays = 14
  fake.windowStateChanged({ focused: true, active: true })
  assert.equal(fake.told.length, 2) // no board: no Sinter project
  writeBoard()
  fake.windowStateChanged({ focused: true, active: true })
  assert.match(fake.told[2], /after 14 quiet days/)
  startedIn()
  assert.match(fake.told[3], /after 14 quiet days/)
})

const withNotices = (...notices) => ({ ...DATA, mod: { ...DATA.mod, notices } })
const fresh = (id, title = 'ships needs you', text = 'which map?') => ({ id, at: new Date().toISOString(), title, text })
const notified = () => path.join(dashboard(), 'notified.json')

test('in a remote window a new notice is raised in VS Code once; one from before the window opened is not', () => {
  fake.remoteName = 'ssh-remote'
  writeBoard(withNotices({ id: 1, at: '2020-01-01T00:00:00.000Z', title: 'old', text: 'news' }, fresh(2)))
  fake.foldersChanged()
  assert.deepEqual(fake.told, ['ships needs you: which map?'])
  assert.deepEqual(JSON.parse(fs.readFileSync(notified(), 'utf8')), { last: 2 })
  fake.foldersChanged()
  assert.deepEqual(fake.told, ['ships needs you: which map?'])
})

test('a notice another window already raised is not raised again', () => {
  fake.remoteName = 'ssh-remote'
  writeBoard(withNotices(fresh(2)))
  fs.writeFileSync(notified(), JSON.stringify({ last: 2 }))
  fake.foldersChanged()
  assert.deepEqual(fake.told, [])
})

test('a window on this machine raises nothing by default: the system shows it already; always raises', () => {
  writeBoard(withNotices(fresh(2)))
  fake.foldersChanged()
  assert.deepEqual(fake.told, [])
  assert.equal(fs.existsSync(notified()), false)
  fake.notify = 'always'
  fake.foldersChanged()
  assert.deepEqual(fake.told, ['ships needs you: which map?'])
})

test('notices arrive with the data file, the side bar open or not', async () => {
  fake.remoteName = 'ssh-remote'
  writeBoard(withNotices())
  fake.foldersChanged()
  await new Promise(r => setTimeout(r, 200))
  fs.writeFileSync(path.join(dashboard(), 'board-data.js'), script(withNotices(fresh(1, 'guns needs you', 'which gun?'))))
  const t = new Date(Date.now() + 5000)
  fs.utimesSync(path.join(dashboard(), 'board-data.js'), t, t)
  await new Promise(r => setTimeout(r, 3800))
  assert.deepEqual(fake.told, ['guns needs you: which gun?'])
})

test("term brings the session's Claude tab forward and shows its terminal (Robin 2026-10-14)", () => {
  fake.tabs = [['guns', 'mainThreadWebview-claudeVSCodePanel']]
  const v = ready(crew())
  v.say({ type: 'terminal', id: GUNS })
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', GUNS]])
  assert.equal(named('guns [5061669f]').shown, 1)
})

test('term for a session whose tab is not in this window still opens its terminal, and says nothing of the tab', () => {
  onPlatform('win32', () => { // any non-Windows platform adds a tmux line here: its own tests, "on Linux ..." below
    const v = ready(crew())
    v.say({ type: 'terminal', id: GUNS })
  })
  assert.deepEqual(fake.ran, [])
  assert.equal(named('guns [5061669f]').shown, 1)
  assert.deepEqual(fake.status, [])
})

// ---- The session pane's Open terminal (Robin, 2026-10-16): the mod's ask beside the board's data --------------------

const askFile = () => path.join(dashboard(), 'open-terminal.json')
const writeAsk = (id, at = new Date().toISOString()) => fs.writeFileSync(askFile(), JSON.stringify({ id, at }))

test("a fresh ask opens that session's terminal, the side bar closed, and is taken so no other window opens it", () => {
  writeBoard(crew())
  writeAsk(GUNS)
  fake.foldersChanged()
  assert.deepEqual(fake.created, [{ name: 'guns [5061669f]', cwd: root, env: NO_FOLDER_PROGRAMS }])
  assert.equal(named('guns [5061669f]').shown, 1)
  assert.equal(fs.existsSync(askFile()), false)
})

test('a stale ask, or one for a session not on the board, is taken and opens nothing', () => {
  writeBoard(crew())
  writeAsk(GUNS, new Date(Date.now() - 60_000).toISOString())
  fake.foldersChanged()
  assert.equal(fs.existsSync(askFile()), false)
  writeAsk('2a9d8f32-98b6-4e76-ba4f-4ad78c78bccc')
  fake.foldersChanged()
  assert.equal(fs.existsSync(askFile()), false)
  assert.deepEqual(fake.created, [])
})

test('an ask caught mid-write is left for its next change', () => {
  writeBoard(crew())
  fs.writeFileSync(askFile(), '{"id": "')
  fake.foldersChanged()
  assert.equal(fs.existsSync(askFile()), true)
  assert.deepEqual(fake.created, [])
})

test('an ask opens the terminal at once: the folder\'s change events, not the 3 s look (Robin: laggy)', async () => {
  writeBoard(crew())
  fake.foldersChanged()
  await new Promise(r => setTimeout(r, 200))
  writeAsk(SHIPS)
  for (let waited = 0; waited < 1000 && fake.created.length === 0; waited += 50) await new Promise(r => setTimeout(r, 50))
  assert.deepEqual(fake.created.map(o => o.name), ['guns two [73239255]'])
  assert.equal(fs.existsSync(askFile()), false)
})

test('where no change events come (a network drive, WSL on a Windows disk), the 3 s look still finds the ask', async () => {
  const realWatch = fs.watch
  fs.watch = () => { throw new Error('ENOSYS: no change events here') }
  try {
    writeBoard(crew())
    fake.foldersChanged()
    await new Promise(r => setTimeout(r, 200))
    writeAsk(SHIPS)
    await new Promise(r => setTimeout(r, 3800))
    assert.deepEqual(fake.created.map(o => o.name), ['guns two [73239255]'])
    assert.equal(fs.existsSync(askFile()), false)
  } finally {
    fs.watch = realWatch
  }
})

// ---- The coordinator's reopen ask (j161): reopen.json, claimed by renaming it to reopen.claimed.json ------------------

const CLAUDE_TAB = 'mainThreadWebview-claudeVSCodePanel'
// j433: one tab of its name is a restored tab to revive; two that could be it are refused before state
const TWO_TABS = [['weapons', CLAUDE_TAB], ['weap…', CLAUDE_TAB]]
const TWO_TABS_WHY = 'More than one Claude tab here could be weapons: bring its tab to the front by hand.'
const reopenFile = () => path.join(dashboard(), 'reopen.json')
const claimedFile = () => path.join(dashboard(), 'reopen.claimed.json')
const writeReopen = (id, at = new Date().toISOString()) => {
  const text = JSON.stringify({ id, at })
  fs.writeFileSync(reopenFile(), text)
  return text
}

test('a fresh reopen ask, the side bar closed: state first, then the conversation opens; the ask is renamed, not deleted', () => {
  writeBoard(closedBoard())
  const text = writeReopen(LOST)
  fake.foldersChanged()
  assert.equal(fake.execs.length, 1)
  assert.deepEqual(fake.execs[0][1].slice(1), ['state', LOST])
  assert.equal(fake.execs[0][2].cwd, root)
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
  assert.equal(fs.existsSync(reopenFile()), false)
  assert.equal(fs.readFileSync(claimedFile(), 'utf8'), text) // Python holds the place on it until the session registers
})

test('an old claimed file from an earlier ask is replaced: the new ask still opens once', () => {
  writeBoard(closedBoard())
  fs.writeFileSync(path.join(dashboard(), 'reopening'), '') // no mark can be made: the rename alone decides
  fs.writeFileSync(claimedFile(), JSON.stringify({ id: GUNS, at: new Date(Date.now() - 3_600_000).toISOString() }))
  const text = writeReopen(LOST)
  fake.foldersChanged()
  assert.equal(fake.execs.length, 1)
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
  assert.equal(fs.existsSync(reopenFile()), false)
  assert.equal(fs.readFileSync(claimedFile(), 'utf8'), text)
})

test('two windows see one reopen ask: the one whose rename fails lost the race and opens nothing', () => {
  const first = fake.foldersChanged
  const otherContext = makeContext()
  activate(otherContext)
  const second = fake.foldersChanged
  const realRename = fs.renameSync
  try {
    writeBoard(closedBoard())
    writeReopen(LOST)
    let raced = false
    // The other window reads the ask between this one's read and its rename, and renames first. Windows lets the second
    // rename succeed too.
    fs.renameSync = (from, to) => {
      if (!raced && path.basename(from) === 'reopen.json') {
        raced = true
        second()
        if (!fs.existsSync(from)) return undefined
      }
      return realRename(from, to)
    }
    first()
    assert.equal(raced, true)
    assert.equal(fake.execs.length, 1)
    assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
    assert.equal(fs.existsSync(claimedFile()), true)
  } finally {
    fs.renameSync = realRename
    for (const s of otherContext.subscriptions) s.dispose()
  }
})

test('a stale reopen ask is claimed and opens nothing; one caught mid-write is left for its next change', () => {
  writeBoard(closedBoard())
  fs.writeFileSync(reopenFile(), '{"id": "')
  fake.foldersChanged()
  assert.equal(fs.existsSync(reopenFile()), true)
  writeReopen(LOST, new Date(Date.now() - 60_000).toISOString())
  fake.foldersChanged()
  assert.equal(fs.existsSync(reopenFile()), false)
  assert.equal(fs.existsSync(claimedFile()), true)
  assert.deepEqual(fake.execs, [])
  assert.deepEqual(fake.ran, [])
})

test('state refuses a reopen ask (running, or cannot tell): nothing opens and the claimed file stays', () => {
  writeBoard(closedBoard())
  fake.answer = { error: Object.assign(new Error('exit 1'), { code: 1 }), stdout: 'running\n' }
  writeReopen(LOST)
  fake.foldersChanged()
  assert.equal(fake.execs.length, 1)
  assert.deepEqual(fake.ran, [])
  assert.equal(fs.existsSync(claimedFile()), true)
})

test('a reopen ask for a session whose conversation file is gone, open here already, or not closed: no state, no open', () => {
  const gone = closedBoard()
  gone.board.notRunning[0].transcriptGone = true
  writeBoard(gone)
  writeReopen(LOST)
  fake.foldersChanged()
  writeBoard(closedBoard())
  fake.tabs = TWO_TABS
  writeReopen(LOST)
  fake.foldersChanged()
  fake.tabs = []
  writeReopen(GUNS)
  fake.foldersChanged()
  assert.deepEqual(fake.execs, [])
  assert.deepEqual(fake.ran, [])
  assert.equal(fs.existsSync(claimedFile()), true)
})

// Ledger 4b m5: an ask naming an id no session has (on the board or not an id at all) is claimed, opens nothing, and
// the claimed file stays: Python holds the place until REOPEN_WAIT_MINUTES, the mod counts a failed try.
test('a reopen ask for an id that is no session: claimed, no state, nothing opens, the claimed file stays', () => {
  writeBoard(closedBoard())
  const text = writeReopen('00000000-0000-4000-8000-0000000000ff')
  fake.foldersChanged()
  assert.deepEqual(fake.execs, [])
  assert.deepEqual(fake.ran, [])
  assert.equal(fs.existsSync(reopenFile()), false)
  // j427: the reason the window gave, in its own file by the claim's id and at; Python's board shows it
  assert.deepEqual(withoutMoment(refusalOf()), { ...JSON.parse(text), refused: 'That session is not on the board as closed: look again.' })
  assert.equal(fs.readFileSync(claimedFile(), 'utf8'), text) // review m2: the claim never rewritten
  const bad = writeReopen('not an id')
  fake.foldersChanged()
  assert.deepEqual(fake.execs, [])
  assert.deepEqual(fake.ran, [])
  assert.equal(fs.readFileSync(claimedFile(), 'utf8'), bad)
})

// ---- j365: one reopen at a time across windows (reopening/<id>/<at>-<pid>.lock); j427: an asked reopen that did not
// start says why in the claimed file ---------------------------------------------------------------------------------
const { takeReopenLock } = require('../board.js')
const lockFolder = id => path.join(dashboard(), 'reopening', id)
const locksOf = id => fs.existsSync(lockFolder(id)) ? fs.readdirSync(lockFolder(id)) : []
const holdLock = (id, pid = process.pid + 1) => {
  const at = Date.now()
  fs.mkdirSync(lockFolder(id), { recursive: true })
  fs.writeFileSync(path.join(lockFolder(id), `${at}-${pid}.lock`), JSON.stringify({ pid, at }))
}
// Review m3: no lock of this window left, and another window's take of it goes ahead; its lock then cleared.
const freeToOthers = id => {
  assert.deepEqual(locksOf(id), [])
  assert.equal(takeReopenLock(fs, dashboard(), id, Date.now(), process.pid + 1), 'taken')
  fs.rmSync(path.join(dashboard(), 'reopening'), { recursive: true, force: true })
}
const refusedFile = () => path.join(dashboard(), 'reopen.refused.json')
const refusalOf = () => JSON.parse(fs.readFileSync(refusedFile(), 'utf8')) // review m2: {id, at, refused, refusedAt}
const withoutMoment = refusal => {
  const { refusedAt, ...rest } = refusal
  assert.ok(Math.abs(Date.parse(refusedAt) - Date.now()) < 60_000, `refusedAt ${refusedAt} is now`)
  return rest
}
const ASKED_AT = '2026-12-10T02:05:00.000Z'
const askReopen = (id = LOST) => {
  fs.writeFileSync(reopenFile(), JSON.stringify({ id, at: new Date().toISOString() }))
  fake.foldersChanged()
}

test('j365: a reopen takes the lock right before it opens, as this window; its own lock never stops its next reopen', () => {
  const v = ready(closedBoard())
  v.say({ type: 'reopen', id: LOST })
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
  const [at, pid] = locksOf(LOST).map(name => name.replace('.lock', '').split('-').map(Number))[0]
  assert.equal(pid, process.pid)
  assert.ok(Math.abs(at - Date.now()) < 60_000)
  boardView().reopening.clear()
  v.say({ type: 'reopen', id: LOST })
  assert.equal(fake.ran.length, 2)
})

test('j365: another window holds the lock: after state, nothing opens, said; the asked one writes why in its claim', () => {
  writeBoard(closedBoard())
  holdLock(LOST)
  askReopen()
  assert.equal(fake.execs.length, 1) // state first: the lock is taken right before the start
  assert.deepEqual(fake.ran, [])
  assert.deepEqual(fake.status, ['weapons is being opened in another window.'])
  assert.equal(withoutMoment(refusalOf()).refused, 'weapons is being opened in another window.')
  assert.equal(refusalOf().id, LOST)
})

test('j427: an asked reopen refused before state (open here) or by state (running) writes why by the claim\'s id and at', () => {
  writeBoard(closedBoard())
  const at = new Date().toISOString()
  fake.tabs = TWO_TABS
  fs.writeFileSync(reopenFile(), JSON.stringify({ id: LOST, at }))
  fake.foldersChanged()
  assert.deepEqual(fake.execs, [])
  assert.deepEqual(withoutMoment(refusalOf()), { id: LOST, at, refused: TWO_TABS_WHY })
  assert.deepEqual(JSON.parse(fs.readFileSync(claimedFile(), 'utf8')), { id: LOST, at })
  fake.tabs = []
  fake.answer = { error: Object.assign(new Error('exit 1'), { code: 1 }), stdout: 'running\n' }
  fs.writeFileSync(reopenFile(), JSON.stringify({ id: LOST, at }))
  fake.foldersChanged()
  assert.equal(fake.execs.length, 1)
  assert.deepEqual(fake.ran, [])
  assert.deepEqual(withoutMoment(refusalOf()), { id: LOST, at, refused: 'weapons is running somewhere: not opened here.' })
})

test('j427: an asked reopen whose open command rejects, or whose terminal reopen did not start, writes why', async () => {
  writeBoard(closedBoard())
  fake.openFails = true
  askReopen()
  await tick()
  assert.deepEqual(fake.status, ['Could not open weapons.'])
  assert.equal(withoutMoment(refusalOf()).refused, 'Could not open weapons: no such session')
  const terminal = closedBoard()
  terminal.board.notRunning[0].terminalTab = true
  writeBoard(terminal)
  boardView().reopening.clear()
  const asked = []
  boardView().reopenTerminal = async (id, name, cwd, folder, isAsked) => {
    asked.push([id, name, isAsked])
    return false
  }
  askReopen()
  await tick()
  assert.deepEqual(asked, [[LOST, 'weapons', true]])
  assert.equal(withoutMoment(refusalOf()).refused, "Could not open weapons's terminal.")
})

test('j365 review m3: a start that failed (open rejected, terminal reopen false) frees its lock to another window at once', async () => {
  const v = ready(closedBoard())
  fake.openFails = true
  v.say({ type: 'reopen', id: LOST })
  await tick()
  assert.deepEqual(fake.status, ['Could not open weapons.'])
  freeToOthers(LOST)
  const terminal = closedBoard()
  terminal.board.notRunning[0].terminalTab = true
  writeBoard(terminal)
  boardView().reopening.clear()
  boardView().reopenTerminal = async () => false
  askReopen()
  await tick()
  assert.equal(fake.execs.length, 2)
  freeToOthers(LOST)
})

test('j427: a click refused (lock held, open here, state) writes nothing into a claimed file of its id', () => {
  const v = ready(closedBoard())
  const text = JSON.stringify({ id: LOST, at: ASKED_AT })
  fs.writeFileSync(claimedFile(), text)
  holdLock(LOST)
  v.say({ type: 'reopen', id: LOST })
  fs.rmSync(lockFolder(LOST), { recursive: true })
  fake.tabs = TWO_TABS
  v.say({ type: 'reopen', id: LOST })
  fake.tabs = []
  fake.answer = { error: Object.assign(new Error('exit 1'), { code: 1 }), stdout: 'running\n' }
  v.say({ type: 'reopen', id: LOST })
  assert.deepEqual(fake.ran, [])
  assert.deepEqual(fake.status, ['weapons is being opened in another window.', TWO_TABS_WHY,
    'weapons is running somewhere: not opened here.'])
  assert.equal(fs.readFileSync(claimedFile(), 'utf8'), text)
  assert.equal(fs.existsSync(refusedFile()), false)
})

test('j427 review m1: an ask while this window holds its own reopen of the session says why; a click then stays quiet', () => {
  const v = ready(closedBoard())
  boardView().reopening.set(LOST, Date.now() + 10_000)
  v.say({ type: 'reopen', id: LOST })
  assert.deepEqual(fake.status, [])
  askReopen()
  assert.deepEqual(fake.execs, [])
  assert.deepEqual(fake.status, ['weapons is being opened in this window already.'])
  assert.equal(withoutMoment(refusalOf()).refused, 'weapons is being opened in this window already.')
  fake.tabs = TWO_TABS // two tabs here by now: that reason instead
  askReopen()
  assert.equal(withoutMoment(refusalOf()).refused, TWO_TABS_WHY)
})

test('j427 review m1: a stale ask is claimed, opens nothing, and says how old it was; one from ahead says so', () => {
  writeBoard(closedBoard())
  const old = new Date(Date.now() - 60_000).toISOString()
  fs.writeFileSync(reopenFile(), JSON.stringify({ id: LOST, at: old }))
  fake.foldersChanged()
  assert.deepEqual(fake.execs, [])
  const refusal = withoutMoment(refusalOf())
  assert.deepEqual([refusal.id, refusal.at], [LOST, old])
  assert.match(refusal.refused, /^The ask was 6\d s old when this window saw it \(fresh: under 30 s\): not opened\.$/)
  const ahead = new Date(Date.now() + 3_600_000).toISOString()
  fs.writeFileSync(reopenFile(), JSON.stringify({ id: LOST, at: ahead }))
  fake.foldersChanged()
  assert.match(withoutMoment(refusalOf()).refused, /^The ask was 60 min ahead of this window's clock: not opened\.$/)
  assert.deepEqual(fake.execs, [])
})

test('j427 review m1: an ask with no board data to read says why', () => {
  writeBoard(null)
  askReopen()
  assert.deepEqual(fake.execs, [])
  assert.equal(withoutMoment(refusalOf()).refused, 'No board data could be read in this window: not opened.')
})

test('j427 review m2: a refusal whose write is refused (Python reading it) is tried once more; failing again, its temp goes', async () => {
  writeBoard(closedBoard())
  fake.tabs = TWO_TABS
  const realRename = fs.renameSync
  let refuse = 1
  try {
    fs.renameSync = (from, to) => {
      if (path.basename(to) === 'reopen.refused.json' && refuse-- > 0) throw Object.assign(new Error('in use'), { code: 'EPERM' })
      return realRename(from, to)
    }
    askReopen()
    assert.equal(fs.existsSync(refusedFile()), false)
    await new Promise(r => setTimeout(r, 400))
    assert.equal(withoutMoment(refusalOf()).refused, TWO_TABS_WHY)
    fs.rmSync(refusedFile())
    refuse = 2
    askReopen()
    await new Promise(r => setTimeout(r, 400))
    assert.equal(fs.existsSync(refusedFile()), false)
    assert.deepEqual(fs.readdirSync(dashboard()).filter(name => name.endsWith('.tmp')), [])
  } finally {
    fs.renameSync = realRename
  }
})

// ---- open all (Robin, 2026-10-16): after a reload every session tab is back but not loaded until shown -----------

const CLAUDE = 'mainThreadWebview-claudeVSCodePanel'
const settle = () => new Promise(r => setTimeout(r, 1300))

test('open all shows each board session\'s tab here in turn, the one in front last, and says how far it got', async () => {
  fake.tabs = [['guns', CLAUDE], ['guns two', CLAUDE], ['notes.md', 'markdown.preview']]
  fake.front = 'guns'
  const v = ready(crew())
  v.say({ type: 'openAll' })
  await settle()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', SHIPS], ['claude-vscode.editor.open', GUNS]])
  assert.deepEqual(v.posted.filter(m => m.type === 'openAll'),
    [{ type: 'openAll', done: 0, total: 2 }, { type: 'openAll', done: 1, total: 2 }, { type: 'openAll', done: 2, total: 2 }])
})

test('open all leaves a session with no tab here alone, and a second press while it runs does nothing', async () => {
  fake.tabs = [['guns', CLAUDE]]
  const v = ready(crew())
  v.say({ type: 'openAll' })
  v.say({ type: 'openAll' })
  await settle()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', GUNS]])
  assert.deepEqual(v.posted.filter(m => m.type === 'openAll').at(-1), { type: 'openAll', done: 1, total: 1 })
})

test('open all with no session tab here opens nothing and says so at once', () => {
  const v = ready(crew())
  v.say({ type: 'openAll' })
  assert.deepEqual(fake.ran, [])
  assert.deepEqual(v.posted.at(-1), { type: 'openAll', done: 0, total: 0 })
})

// ---- tmux on Linux (Robin, 2026-10-15): a session's terminal outlives the tab, the window and VS Code ------------------

function onPlatform(platform, run) { // a declaration: hoisted, so tests above it may use it
  const real = Object.getOwnPropertyDescriptor(process, 'platform')
  Object.defineProperty(process, 'platform', { value: platform })
  try { run() } finally { Object.defineProperty(process, 'platform', real) }
}

test("on Linux with tmux, term attaches to the session's tmux session, made in the project folder the first time", () => {
  fake.tmux = true
  onPlatform('linux', () => {
    const v = ready(crew())
    v.say({ type: 'terminal', id: GUNS })
  })
  assert.deepEqual(fake.created, [{ name: 'guns [5061669f]', cwd: root, shellPath: 'tmux',
    shellArgs: ['new-session', '-A', '-s', 'acme-guns', '-c', root] }])
  assert.deepEqual(fake.status, [])
})

test('on Linux without tmux, term opens a plain terminal and the status line says why it will not last', () => {
  onPlatform('linux', () => {
    const v = ready(crew())
    v.say({ type: 'terminal', id: GUNS })
  })
  assert.deepEqual(fake.created, [{ name: 'guns [5061669f]', cwd: root, env: NO_FOLDER_PROGRAMS }])
  assert.deepEqual(fake.status, ['tmux not found: a plain terminal, which ends when it is closed.'])
})

test('on Windows, term never looks for tmux: a plain terminal, as VS Code keeps it', () => {
  fake.tmux = true
  onPlatform('win32', () => {
    const v = ready(crew())
    v.say({ type: 'terminal', id: GUNS })
  })
  assert.deepEqual(fake.syncs, [])
  assert.deepEqual(fake.created, [{ name: 'guns [5061669f]', cwd: root, env: NO_FOLDER_PROGRAMS }])
})

// ---- j169: what the coordinator's asks opened here, closing only those, and no presence file -----------------------

const presenceFile = () => path.join(dashboard(), 'presence.json')
const openedFile = () => path.join(dashboard(), 'opened.json')
const closeFile = () => path.join(dashboard(), 'close.json')
const closeClaimedFile = () => path.join(dashboard(), 'close.claimed.json')
const writeClose = (id, at = new Date().toISOString()) => fs.writeFileSync(closeFile(), JSON.stringify({ id, at }))
const tick = () => new Promise(r => setImmediate(r))
const boardView = () => fake.providers.get('claudeBoard.view')
// A second window on the same board: its board view and folder-change listener, taken before another activate.
const otherWindow = () => {
  const ctx = makeContext()
  activate(ctx)
  return { view: boardView(), changed: fake.foldersChanged, dispose: () => { for (const s of ctx.subscriptions) s.dispose() } }
}
// weapons (LOST) running, idle, marked closeByCoordinator by sessions.py (rev 3 R3).
const autoBoard = (closeByCoordinator = true) => ({
  projectName: 'Acme', coordinator: { name: 'coordinator', id: SHIPS, running: true },
  sessions: [{ id: LOST, name: 'weapons', canClose: true, closeByCoordinator }], notRunning: [], closedBars: [],
})
const answerAuto = (closeByCoordinator = true) => ({ error: null, stdout: JSON.stringify(autoBoard(closeByCoordinator)) })

// Rev 3 R4: presence is gone (automation is the same at the PC and away); the seen stamp stays.
test('no presence.json: not on a focused start, a window state change, a tab change or the timer', () => {
  writeBoard()
  mock.timers.enable({ apis: ['setInterval'] })
  fake.focused = true
  const window = otherWindow()
  try {
    fake.windowStateChanged({ focused: true, active: true })
    fake.tabsChanged()
    mock.timers.tick(120_000)
    assert.equal(fs.existsSync(presenceFile()), false)
  } finally {
    window.dispose()
    mock.timers.reset()
  }
})

// ---- j209: the Claude tab in front, while focused and active, stamped seen for its one board session ---------------

const seenFile = () => path.join(dashboard(), 'seen.json')
const seenBoard = { ...DATA, board: { projectName: 'Acme', coordinator: null, notRunning: [],
  sessions: [{ name: 'guns', id: GUNS }, { name: 'guns two', id: LOST }, { name: 'ships', id: SHIPS }] } }
const seenNow = () => JSON.parse(fs.readFileSync(seenFile(), 'utf8'))

test('seen: the Claude tab in front is stamped for its session only while focused and active; on a tab change too', () => {
  writeBoard(seenBoard)
  open().say({ type: 'ready' }) // review M4: the board data this window holds, never a file re-read
  fake.tabs = [['guns', PANEL], ['ships', PANEL]]
  fake.front = 'ships'
  fake.windowStateChanged({ focused: false, active: true })
  assert.equal(fs.existsSync(seenFile()), false)
  fake.windowStateChanged({ focused: true, active: false })
  assert.equal(fs.existsSync(seenFile()), false)
  fake.tabsChanged() // not focused
  assert.equal(fs.existsSync(seenFile()), false)
  const before = Date.now()
  fake.windowStateChanged({ focused: true, active: true })
  const stamped = seenNow()
  assert.deepEqual(Object.keys(stamped), [SHIPS])
  const at = Date.parse(stamped[SHIPS])
  assert.ok(at >= before && at <= Date.now())
  fake.focused = true
  fake.front = 'guns'
  fake.tabsChanged()
  assert.deepEqual(Object.keys(seenNow()).sort(), [GUNS, SHIPS].sort())
})

test("seen: a cut-short label two sessions could own, a tab not Claude's, or no tab in front stamps nothing", () => {
  writeBoard(seenBoard)
  fake.focused = true
  open().say({ type: 'ready' })
  fake.tabs = [['guns…', PANEL], ['ships', 'mainThreadWebview-claudePlanPreview']]
  for (const front of ['guns…', 'ships', null]) {
    fake.front = front
    fake.tabsChanged()
  }
  assert.equal(fs.existsSync(seenFile()), false)
})

test('seen: a stamp merges with the entries there; one over 30 days is dropped', () => {
  writeBoard(seenBoard)
  const kept = new Date(Date.now() - 2 * 24 * 3_600_000).toISOString()
  fs.writeFileSync(seenFile(), JSON.stringify({ [GUNS]: kept, [LOST]: new Date(Date.now() - 31 * 24 * 3_600_000).toISOString() }))
  open().say({ type: 'ready' })
  fake.focused = true
  fake.tabs = [['ships', PANEL]]
  fake.front = 'ships'
  fake.tabsChanged()
  const stamped = seenNow()
  assert.deepEqual(Object.keys(stamped).sort(), [GUNS, SHIPS].sort())
  assert.equal(stamped[GUNS], kept)
})

test('seen: no board data held (the board view never opened in this window): board-data.js read once instead', () => {
  writeBoard(seenBoard)
  fake.focused = true
  fake.tabs = [['ships', PANEL]]
  fake.front = 'ships'
  fake.tabsChanged()
  assert.deepEqual(Object.keys(seenNow()), [SHIPS])
})

test('seen: the timer stamps the tab in front too', () => {
  writeBoard(seenBoard)
  mock.timers.enable({ apis: ['setInterval'] })
  fake.tabs = [['ships', PANEL]]
  fake.front = 'ships'
  fake.focused = true
  const window = otherWindow()
  const view = makeView()
  window.view.resolveWebviewView(view.view)
  view.say({ type: 'ready' })
  try {
    fs.rmSync(seenFile()) // its start stamped from the file
    mock.timers.tick(60_000)
    assert.deepEqual(Object.keys(seenNow()), [SHIPS])
  } finally {
    window.dispose()
    mock.timers.reset()
  }
})

// Final review I1 (kept for the seen stamp): a window left in front is focused but not active after a short idle.
test('seen: every 60 s only while focused and active; the timer ends with the window', () => {
  writeBoard(seenBoard)
  mock.timers.enable({ apis: ['setInterval'] })
  fake.tabs = [['ships', PANEL]]
  fake.front = 'ships'
  const window = otherWindow()
  try {
    mock.timers.tick(60_000)
    assert.equal(fs.existsSync(seenFile()), false) // not focused
    fake.focused = true
    fake.active = false
    mock.timers.tick(60_000)
    assert.equal(fs.existsSync(seenFile()), false) // focused, not used lately
    fake.active = true
    mock.timers.tick(59_999)
    assert.equal(fs.existsSync(seenFile()), false)
    mock.timers.tick(1)
    assert.deepEqual(Object.keys(seenNow()), [SHIPS])
    fs.rmSync(seenFile())
    window.dispose()
    mock.timers.tick(60_000)
    assert.equal(fs.existsSync(seenFile()), false)
  } finally {
    window.dispose()
    mock.timers.reset()
  }
})

// Rev 3 R5: a coordinator-asked open puts the tab that was in front back in front; a click open keeps the new tab.
const NOTES = 'mainThreadWebview-markdown.preview'

test('a coordinator open that took the front puts the previous tab back: same group', async () => {
  writeBoard(closedBoard())
  fake.tabs = [['notes', NOTES], ['ships', PANEL]]
  fake.front = 'notes'
  fake.openShows = 'weapons'
  writeReopen(LOST)
  fake.foldersChanged()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]]) // resolved before the tab exists
  showOpened()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST], ['workbench.action.openEditorAtIndex', 0]])
  assert.equal(fake.front, 'notes')
  assert.equal(fake.frontColumn, 1)
  assert.equal(fake.tabListeners.length, 2) // the waiter gone; the seen stamp's two stay
})

test("a window's first Claude group: the tab is in front before the open resolves, put back at once", async () => {
  writeBoard(closedBoard())
  fake.tabs = [['notes', NOTES]]
  fake.front = 'notes'
  fake.openShows = 'weapons'
  fake.openFirst = true
  writeReopen(LOST)
  fake.foldersChanged()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST], ['workbench.action.openEditorAtIndex', 0]])
  assert.equal(fake.front, 'notes')
})

test('no tab of the open within the bound: nothing put back, the waiter gone', async () => {
  mockTimeouts()
  try {
    writeBoard(closedBoard())
    fake.tabs = [['notes', NOTES]]
    fake.front = 'notes'
    fake.openShows = 'weapons'
    writeReopen(LOST)
    fake.foldersChanged()
    await tick()
    assert.equal(fake.tabListeners.length, 4)
    assert.equal(boardView().frontPending.has(LOST), true)
    mock.timers.tick(5_000)
    assert.equal(fake.tabListeners.length, 2)
    assert.equal(boardView().frontPending.has(LOST), false)
    showOpened()
    await tick()
    assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
  } finally {
    mock.timers.reset()
  }
})

test('another Claude tab coming to the front is not the open: nothing put back', async () => {
  writeBoard(closedBoard())
  fake.tabs = [['notes', NOTES]]
  fake.front = 'notes'
  fake.openShows = 'ships'
  writeReopen(LOST)
  fake.foldersChanged()
  await tick()
  showOpened()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
  assert.equal(fake.front, 'ships')
})

// T6 re-review N1: VS Code reports a tab opened into an existing group twice: present behind the front, then in front.
test('the opened tab shows behind first, then in front: put back once, at the second event', async () => {
  writeBoard(closedBoard())
  fake.tabs = [['notes', NOTES], ['ships', PANEL]]
  fake.front = 'notes'
  fake.openShows = 'weapons'
  writeReopen(LOST)
  fake.foldersChanged()
  await tick()
  addOpened()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
  assert.equal(fake.tabListeners.length, 4) // still waiting
  click('weapons')
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST], ['workbench.action.openEditorAtIndex', 0]])
  assert.equal(fake.front, 'notes')
  assert.equal(fake.tabListeners.length, 2)
})

test('a click on another tab between the two events: nothing put back, the wait ends', async () => {
  writeBoard(closedBoard())
  fake.tabs = [['notes', NOTES], ['ships', PANEL]]
  fake.front = 'notes'
  fake.openShows = 'weapons'
  writeReopen(LOST)
  fake.foldersChanged()
  await tick()
  addOpened()
  click('ships')
  await tick()
  assert.equal(fake.tabListeners.length, 2)
  assert.equal(boardView().frontPending.has(LOST), false)
  click('weapons')
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
  assert.equal(fake.front, 'weapons')
})

// T6 re-review M-a: a tab inserted before the recorded one between record and check is still read as that tab.
test('a tab inserted before the one in front while the open waits: still that tab, put back at its new index', async () => {
  writeBoard(closedBoard())
  fake.tabs = [['notes', NOTES], ['ships', PANEL]]
  fake.front = 'notes'
  fake.openShows = 'weapons'
  writeReopen(LOST)
  fake.foldersChanged()
  await tick()
  fake.tabs.unshift(['readme', NOTES])
  fake.tabsChanged()
  await tick()
  assert.equal(fake.tabListeners.length, 4) // still waiting
  addOpened()
  await tick()
  click('weapons')
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST], ['workbench.action.openEditorAtIndex', 1]])
  assert.equal(fake.front, 'notes')
  assert.equal(boardView().frontPending.has(LOST), false)
})

test('a click into another group between the two events: nothing put back, the wait ends', async () => {
  writeBoard(closedBoard())
  fake.tabs = [['notes', NOTES, 1], ['plan', NOTES, 2]]
  fake.front = 'notes'
  fake.groupFront = { 2: 'plan' }
  fake.openShows = 'weapons'
  writeReopen(LOST)
  fake.foldersChanged()
  await tick()
  addOpened()
  click('plan', 2)
  await tick()
  assert.equal(fake.tabListeners.length, 2)
  click('weapons', 1)
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
  assert.equal(fake.front, 'weapons')
})

test('the opened tab stays behind: nothing put back, the wait ends at the bound', async (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  writeBoard(closedBoard())
  fake.tabs = [['notes', NOTES]]
  fake.front = 'notes'
  fake.openShows = 'weapons'
  writeReopen(LOST)
  fake.foldersChanged()
  await tick()
  addOpened()
  await tick()
  mock.timers.tick(4_999)
  assert.equal(fake.tabListeners.length, 4)
  mock.timers.tick(1)
  assert.equal(fake.tabListeners.length, 2)
  assert.equal(boardView().frontPending.has(LOST), false)
  click('weapons')
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
})

// T6 re-review M2: a wait still pending when the extension stops ends with it.
test('a pending focus back ends when the extension stops: its listeners gone, nothing pending', async () => {
  writeBoard(closedBoard())
  fake.tabs = [['notes', NOTES]]
  fake.front = 'notes'
  fake.openShows = 'weapons'
  writeReopen(LOST)
  fake.foldersChanged()
  await tick()
  assert.equal(fake.tabListeners.length, 4)
  const view = boardView()
  for (const s of context.subscriptions) s.dispose()
  context = { subscriptions: [] }
  assert.deepEqual(fake.tabListeners, [])
  assert.equal(view.frontPending.has(LOST), false)
})

// Review m1: a coordinator open passing the front of a focused, active window is not the user using it.
test('a coordinator open is not stamped seen while its tab passes the front', async () => {
  const board = { ...closedBoard(), board: { ...closedBoard().board, sessions: [{ id: LOST, name: 'weapons' }] } }
  writeBoard(board)
  open().say({ type: 'ready' })
  fake.focused = true
  fake.tabs = [['notes', NOTES]]
  fake.front = 'notes'
  fake.openShows = 'weapons'
  boardView().reopen(LOST, closedBoard(), dashboard(), true)
  await tick()
  showOpened()
  await tick()
  assert.equal(fs.existsSync(seenFile()), false)
  assert.equal(fake.front, 'notes')
})

test('a coordinator open in another group: that group left, the previous group and tab in front again', async () => {
  writeBoard(closedBoard())
  fake.tabs = [['ships', PANEL, 1], ['notes', NOTES, 1], ['plan', NOTES, 2]]
  fake.front = 'notes'
  fake.openShows = 'weapons'
  fake.openColumn = 2
  writeReopen(LOST)
  fake.foldersChanged()
  await tick()
  showOpened()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST], ['workbench.action.focusFirstEditorGroup'],
    ['workbench.action.openEditorAtIndex', 1]])
  assert.equal(fake.front, 'notes')
  assert.equal(fake.frontColumn, 1)
})

// Final review M1: the opened tab lands in a group beside the focused one: that group's earlier tab in front of it again,
// then the focused group's, so the focus ends where it was.
test('a coordinator open landing in the side group: its earlier tab shown again, focus back in the main group', async () => {
  writeBoard(closedBoard())
  fake.tabs = [['notes', NOTES, 1], ['ships', PANEL, 1], ['readme', NOTES, 2], ['plan', NOTES, 2]]
  fake.front = 'notes'
  fake.groupFront = { 2: 'plan' }
  fake.openShows = 'weapons'
  fake.openColumn = 2
  writeReopen(LOST)
  fake.foldersChanged()
  await tick()
  showOpened()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST], ['workbench.action.openEditorAtIndex', 1],
    ['workbench.action.focusFirstEditorGroup'], ['workbench.action.openEditorAtIndex', 0]])
  assert.equal(fake.groupFront[2], 'plan')
  assert.equal(fake.front, 'notes')
  assert.equal(fake.frontColumn, 1)
})

test('a coordinator open landing in the focused group of a split: only that group put back, the side group untouched', async () => {
  writeBoard(closedBoard())
  fake.tabs = [['notes', NOTES, 1], ['ships', PANEL, 1], ['plan', NOTES, 2]]
  fake.front = 'notes'
  fake.groupFront = { 2: 'plan' }
  fake.openShows = 'weapons'
  writeReopen(LOST)
  fake.foldersChanged()
  await tick()
  showOpened()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST], ['workbench.action.openEditorAtIndex', 0]])
  assert.equal(fake.groupFront[2], 'plan')
  assert.equal(fake.front, 'notes')
  assert.equal(fake.frontColumn, 1)
})

test('a coordinator open that left the front alone, or with no tab in front before, puts nothing back', async (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  writeBoard(closedBoard())
  fake.tabs = [['notes', NOTES]]
  fake.front = 'notes'
  writeReopen(LOST)
  fake.foldersChanged()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
  mock.timers.tick(5_000) // that open's waiter ends: no tab came
  fake.ran = []
  fs.rmSync(openedFile())
  fake.front = null
  fake.openShows = 'weapons'
  fake.answer = { error: null, stdout: 'not running\n' }
  writeReopen(LOST)
  boardView().reopening.clear()
  fake.foldersChanged()
  await tick()
  showOpened()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
  assert.equal(fake.front, 'weapons')
})

test('a Reopen click keeps the new tab in front', async () => {
  const v = ready(closedBoard())
  fake.tabs = [['notes', NOTES]]
  fake.front = 'notes'
  fake.openShows = 'weapons'
  v.say({ type: 'reopen', id: LOST })
  await tick()
  showOpened()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
  assert.equal(fake.front, 'weapons')
})

// Review m4: each group has its own active tab; one shown beside the focused group is in use too.
test('a coordinator close of a Claude tab active in a group beside the focused one is refused', async () => {
  writeBoard({ ...DATA, board: autoBoard() })
  fake.tabs = [['notes', NOTES, 1], ['weapons', PANEL, 2]]
  fake.front = 'notes'
  fake.groupFront = { 2: 'weapons' }
  fake.focused = true
  boardView().openedHere.add(LOST)
  fake.answer = answerAuto()
  writeClose(LOST)
  fake.foldersChanged()
  await tick()
  assert.deepEqual(fake.closed, [])
  assert.deepEqual(fake.status, ['weapons is in use: not closed.'])
})

test('a coordinator reopen ask that opens records the id: in this window and in opened.json, ms since 1970', async () => {
  writeBoard(closedBoard())
  writeReopen(LOST)
  const before = Date.now()
  fake.foldersChanged()
  await tick()
  const opened = JSON.parse(fs.readFileSync(openedFile(), 'utf8'))
  assert.deepEqual(Object.keys(opened), [LOST])
  assert.ok(Number.isInteger(opened[LOST]) && opened[LOST] >= before && opened[LOST] <= Date.now())
  assert.equal(boardView().openedHere.has(LOST), true)
})

test('a Reopen click records nothing: only the coordinator ask counts as opened by the coordinator', async () => {
  const v = ready(closedBoard())
  v.say({ type: 'reopen', id: LOST })
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
  assert.equal(fs.existsSync(openedFile()), false)
  assert.equal(boardView().openedHere.has(LOST), false)
})

test('a coordinator reopen ask whose open fails records nothing', async () => {
  writeBoard(closedBoard())
  fake.openFails = true
  writeReopen(LOST)
  fake.foldersChanged()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
  assert.deepEqual(fake.status, ['Could not open weapons.'])
  assert.equal(fs.existsSync(openedFile()), false)
  assert.equal(boardView().openedHere.has(LOST), false)
})

// T6 re-review M2: a command that throws at once is a failed open too.
test('a coordinator reopen ask whose open throws at once: said, nothing pending', async () => {
  writeBoard(closedBoard())
  fake.openThrows = true
  writeReopen(LOST)
  fake.foldersChanged()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
  assert.deepEqual(fake.status, ['Could not open weapons.'])
  assert.equal(boardView().frontPending.has(LOST), false)
  assert.ok(boardView().reopening.get(LOST) < Infinity) // held as after a failed open, not for ever
})

// Final review M4: a throw recording the open neither skips the focus back nor leaves the id pending for the window's life.
test('a coordinator open whose record throws: the front still given back, nothing pending', async () => {
  writeBoard(closedBoard())
  fake.tabs = [['notes', NOTES]]
  fake.front = 'notes'
  fake.openShows = 'weapons'
  boardView().recordOpened = () => { throw new Error('disk gone') }
  writeReopen(LOST)
  fake.foldersChanged()
  await tick()
  showOpened()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST], ['workbench.action.openEditorAtIndex', 0]])
  assert.equal(fake.front, 'notes')
  assert.equal(boardView().frontPending.has(LOST), false)
  assert.equal(fake.tabListeners.length, 2)
})

// Review I1: each asked open follows `state` = not running, so it is a new run: an older entry (a session closed by hand,
// a reload, a quit since) is replaced, else that run is never auto-closed.
test('opened.json: a coordinator open replaces an older entry of that id and drops entries older than 7 days', async () => {
  writeBoard(closedBoard())
  const now = Date.now()
  const dayOld = now - 86_400_000
  fs.writeFileSync(openedFile(), JSON.stringify({ [LOST]: now - 3_600_000, [GUNS]: dayOld, [SHIPS]: now - 8 * 86_400_000 }))
  writeReopen(LOST)
  const before = Date.now()
  fake.foldersChanged()
  await tick()
  const opened = JSON.parse(fs.readFileSync(openedFile(), 'utf8'))
  assert.deepEqual(Object.keys(opened).sort(), [LOST, GUNS].sort())
  assert.equal(opened[GUNS], dayOld)
  assert.ok(opened[LOST] >= before && opened[LOST] <= Date.now())
})

// Review M1: the open time is taken once state says not running, before editor.open: a late resolve must not pass
// the start of the process it made.
test('opened.json: the open time is taken before editor.open, not when it resolves', async () => {
  writeBoard(closedBoard())
  fake.openHold = true
  writeReopen(LOST)
  const before = Date.now()
  fake.foldersChanged()
  const asked = Date.now()
  await new Promise(r => setTimeout(r, 40))
  assert.equal(fs.existsSync(openedFile()), false)
  fake.openHeld()
  await tick()
  const opened = JSON.parse(fs.readFileSync(openedFile(), 'utf8'))
  assert.ok(opened[LOST] >= before && opened[LOST] <= asked)
  assert.equal(boardView().openedHere.has(LOST), true)
})

// Review M2: a session the user reopened by hand is theirs: never auto-closed, though the coordinator opened it before.
test('a resolved Reopen click forgets an earlier coordinator open of that session: set and opened.json', async () => {
  const v = ready(closedBoard())
  boardView().openedHere.add(LOST)
  fs.writeFileSync(openedFile(), JSON.stringify({ [LOST]: Date.now() - 60_000, [GUNS]: Date.now() - 60_000 }))
  v.say({ type: 'reopen', id: LOST })
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
  assert.equal(boardView().openedHere.has(LOST), false)
  assert.deepEqual(Object.keys(JSON.parse(fs.readFileSync(openedFile(), 'utf8'))), [GUNS])
})

test('two windows, one close ask: only the window whose coordinator ask opened it claims and closes it', async () => {
  const first = fake.foldersChanged
  const firstView = boardView()
  const other = otherWindow()
  try {
    writeBoard(closedBoard())
    writeReopen(LOST)
    first()
    await tick()
    assert.equal(firstView.openedHere.has(LOST), true)
    assert.equal(other.view.openedHere.has(LOST), false)
    writeBoard({ ...DATA, board: autoBoard() })
    fake.tabs = [['weapons', PANEL]]
    fake.answer = answerAuto()
    fake.execs = []
    writeClose(LOST)
    other.changed()
    assert.equal(fs.existsSync(closeFile()), true) // not its open: left for the window that made it
    assert.deepEqual(fake.execs, [])
    first()
    assert.equal(fs.existsSync(closeFile()), false)
    assert.equal(fs.existsSync(closeClaimedFile()), true)
    assert.deepEqual(fake.execs.map(e => e[1].slice(1)), [['board', '--json']])
    assert.equal(fake.execs[0][2].timeout, 60000)
    await tick()
    assert.deepEqual(fake.closed, ['weapons'])
    assert.equal(fake.status.at(-1), 'Closed weapons (coordinator).')
    assert.equal(firstView.openedHere.has(LOST), false)
    assert.deepEqual(JSON.parse(fs.readFileSync(openedFile(), 'utf8')), {}) // seen closed: a later open records anew
  } finally {
    other.dispose()
  }
})

test('a close ask for a session this window did not open is never taken, though a tab here has its name', () => {
  writeBoard({ ...DATA, board: autoBoard() })
  fake.tabs = [['weapons', PANEL]]
  fake.answer = answerAuto()
  writeClose(LOST)
  fake.foldersChanged()
  assert.equal(fs.existsSync(closeFile()), true)
  assert.equal(fs.existsSync(closeClaimedFile()), false)
  assert.deepEqual(fake.execs, [])
  assert.deepEqual(fake.closed, [])
})

test('a close ask for a session opened here but with no tab of it here is left for another window', () => {
  writeBoard({ ...DATA, board: autoBoard() })
  boardView().openedHere.add(LOST)
  writeClose(LOST)
  fake.foldersChanged()
  assert.equal(fs.existsSync(closeFile()), true)
  assert.deepEqual(fake.execs, [])
})

test('the fresh board no longer marks it auto close, or cannot be read: nothing closes, the claimed file stays', async () => {
  writeBoard({ ...DATA, board: autoBoard() })
  fake.tabs = [['weapons', PANEL]]
  boardView().openedHere.add(LOST)
  fake.answer = answerAuto(false)
  writeClose(LOST)
  fake.foldersChanged()
  await tick()
  assert.equal(fs.existsSync(closeClaimedFile()), true)
  fake.answer = { error: Object.assign(new Error('exit 1'), { code: 1 }), stdout: '' }
  writeClose(LOST)
  fake.foldersChanged()
  await tick()
  assert.equal(fake.execs.length, 2)
  assert.deepEqual(fake.closed, [])
  assert.equal(fs.existsSync(closeClaimedFile()), true)
  assert.deepEqual(fake.status, ['weapons is no longer marked auto close: not closed.', 'Could not check weapons: not closed.'])
  assert.equal(boardView().openedHere.has(LOST), true)
})

test('a stale close ask: the window that opened it claims and drops it, another leaves it; one mid-write is left', () => {
  writeBoard({ ...DATA, board: autoBoard() })
  fake.tabs = [['weapons', PANEL]]
  fake.answer = answerAuto()
  fs.writeFileSync(closeFile(), '{"id": "')
  fake.foldersChanged()
  assert.equal(fs.existsSync(closeFile()), true)
  writeClose(LOST, new Date(Date.now() - 60_000).toISOString())
  fake.foldersChanged()
  assert.equal(fs.existsSync(closeFile()), true) // not its open
  boardView().openedHere.add(LOST)
  fake.foldersChanged()
  assert.equal(fs.existsSync(closeFile()), false)
  assert.equal(fs.existsSync(closeClaimedFile()), true)
  assert.deepEqual(fake.execs, [])
  assert.deepEqual(fake.closed, [])
  assert.deepEqual(fake.status, ['A close ask came too late: not acted on.'])
})

// Review M4: VS Code keeps the tab: not forgotten (a later ask may try again), and the status bar says so.
test('a close ask whose tab VS Code keeps says Could not close and keeps the session as opened here', async () => {
  writeBoard({ ...DATA, board: autoBoard() })
  fake.tabs = [['weapons', PANEL]]
  boardView().openedHere.add(LOST)
  fs.writeFileSync(openedFile(), JSON.stringify({ [LOST]: Date.now() - 60_000 }))
  fake.answer = answerAuto()
  fake.closeAnswer = false
  writeClose(LOST)
  fake.foldersChanged()
  await tick()
  assert.deepEqual(fake.closed, ['weapons'])
  assert.deepEqual(fake.status, ['Could not close weapons.'])
  assert.equal(boardView().openedHere.has(LOST), true)
  assert.deepEqual(Object.keys(JSON.parse(fs.readFileSync(openedFile(), 'utf8'))), [LOST])
})

test('a close ask for the coordinator is never taken, even by a window that lists it as opened', () => {
  writeBoard({ ...DATA, board: autoBoard() })
  fake.tabs = [['coordinator', PANEL]]
  fake.answer = answerAuto()
  boardView().openedHere.add(SHIPS)
  writeClose(SHIPS)
  fake.foldersChanged()
  assert.equal(fs.existsSync(closeFile()), true)
  assert.deepEqual(fake.execs, [])
  assert.deepEqual(fake.closed, [])
})

// Rev 3 R3: the row field is closeByCoordinator; an older board's autoClose is never read.
test('a fresh row with only the old autoClose field is not closed', async () => {
  writeBoard({ ...DATA, board: autoBoard() })
  fake.tabs = [['weapons', PANEL]]
  boardView().openedHere.add(LOST)
  const old = autoBoard(false)
  old.sessions[0] = { id: LOST, name: 'weapons', canClose: true, autoClose: true }
  fake.answer = { error: null, stdout: JSON.stringify(old) }
  writeClose(LOST)
  fake.foldersChanged()
  await tick()
  assert.deepEqual(fake.closed, [])
  assert.deepEqual(fake.status, ['weapons is no longer marked auto close: not closed.'])
})

// Rev 3 R3b: the last instant: a coordinator close of the tab in front of a focused window is refused (in use).
test('a coordinator close of the tab in front of a focused window is refused; the claimed file stays', async () => {
  writeBoard({ ...DATA, board: autoBoard() })
  fake.tabs = [['weapons', PANEL]]
  fake.front = 'weapons'
  fake.focused = true
  boardView().openedHere.add(LOST)
  fs.writeFileSync(openedFile(), JSON.stringify({ [LOST]: Date.now() - 60_000 }))
  fake.answer = answerAuto()
  writeClose(LOST)
  fake.foldersChanged()
  await tick()
  assert.deepEqual(fake.closed, [])
  assert.deepEqual(fake.status, ['weapons is in use: not closed.'])
  assert.equal(fs.existsSync(closeClaimedFile()), true)
  assert.equal(boardView().openedHere.has(LOST), true)
  assert.deepEqual(Object.keys(JSON.parse(fs.readFileSync(openedFile(), 'utf8'))), [LOST])
})

test('a coordinator close goes ahead when the tab is in front of an unfocused window, or behind in a focused one', async () => {
  for (const [front, focused] of [['weapons', false], ['notes', true]]) {
    fake.closed = []
    fake.status = []
    writeBoard({ ...DATA, board: autoBoard() })
    fake.tabs = [['weapons', PANEL], ['notes', NOTES]]
    fake.front = front
    fake.focused = focused
    boardView().openedHere.add(LOST)
    fake.answer = answerAuto()
    writeClose(LOST)
    fake.foldersChanged()
    await tick()
    assert.deepEqual(fake.closed, ['weapons'])
    assert.deepEqual(fake.status, ['Closed weapons (coordinator).'])
  }
})

test('a Close click on the tab in front of a focused window still closes it: the user asked', async () => {
  const v = ready({ ...DATA, board: autoBoard(false) })
  fake.tabs = [['weapons', PANEL]]
  fake.front = 'weapons'
  fake.focused = true
  fake.answer = answerAuto(false)
  v.say({ type: 'close', id: LOST })
  await tick()
  assert.deepEqual(fake.closed, ['weapons'])
  assert.deepEqual(fake.status, ['Closed weapons.'])
})

test('a Close click on a session the coordinator opened closes it as before and says so plainly', async () => {
  const v = ready({ ...DATA, board: autoBoard(false) })
  fake.tabs = [['weapons', PANEL]]
  boardView().openedHere.add(LOST)
  fake.answer = answerAuto(false)
  v.say({ type: 'close', id: LOST })
  await tick()
  assert.deepEqual(fake.closed, ['weapons'])
  assert.deepEqual(fake.status, ['Closed weapons.'])
})

// ---- j347 D3: Claude Code without its open command: sessions resume in a terminal, never a second copy ----------------

const OPEN = 'claude-vscode.editor.open'
// Claude Code installed at `version`, running or not, its command list with or without the open command; its
// package.json contributes it when `contributes` (default: as the list).
const claudeCode = (version, hasOpen, isActive = true, contributes = hasOpen) => {
  fake.claudeCode = { version, isActive, contributes: contributes ? ['claude-vscode.newConversation', OPEN] : ['claude-vscode.newConversation'] }
  fake.commandList = hasOpen ? ['workbench.action.files.save', OPEN] : ['workbench.action.files.save']
}
// The same seen by the window (an install or update fires extensions.onDidChange), its command list read; the routes
// check that runs is cleared from the record.
const withClaudeCode = async (version, hasOpen) => {
  claudeCode(version, hasOpen)
  fake.extensionsChanged()
  await tick()
  fake.execs = []
}
const opens = () => fake.ran.filter(r => r[0] === OPEN)
const GONE_WARNING = 'Claude Code 2.9.0 dropped the command Sinter opens sessions with: sessions open in a terminal instead.'

test('no open command: a reopen click asks state first, then resumes the session in a terminal of its own', async () => {
  await withClaudeCode('2.9.0', false)
  const v = ready(closedBoard())
  v.say({ type: 'reopen', id: LOST })
  assert.deepEqual(fake.execs.map(e => e[1].slice(1)), [['state', LOST]])
  assert.deepEqual(opens(), [])
  assert.deepEqual(fake.created, [{ name: 'Claude: weapons (resumed)', cwd: root, env: NO_FOLDER_PROGRAMS }])
  const made = fake.terminals.at(-1)
  assert.equal(made.shown, 1)
  assert.deepEqual(made.typed, [['claude --resume ' + LOST, undefined]])
})

test('no open command, state says running or cannot tell: no terminal, the status line says which', async () => {
  await withClaudeCode('2.9.0', false)
  const v = ready(closedBoard())
  fake.answer = { error: Object.assign(new Error('exit 1'), { code: 1 }), stdout: 'running\n' }
  v.say({ type: 'reopen', id: LOST })
  fake.answer = { error: Object.assign(new Error('exit 1'), { code: 1 }), stdout: 'unknown\n' }
  v.say({ type: 'reopen', id: LOST })
  assert.equal(fake.execs.length, 2)
  assert.deepEqual(fake.created, [])
  assert.deepEqual(opens(), [])
  assert.deepEqual(fake.status, ['weapons is running somewhere: not opened here.',
    'Could not tell whether weapons is running: not opened.'])
})

test('no open command: a coordinator reopen ask resumed in a terminal is never recorded in opened.json', async () => {
  await withClaudeCode('2.9.0', false)
  writeBoard(closedBoard())
  fs.writeFileSync(openedFile(), JSON.stringify({ [LOST]: Date.now() - 1000 }))
  writeReopen(LOST)
  fake.foldersChanged()
  await tick()
  assert.equal(fake.created.length, 1)
  assert.deepEqual(JSON.parse(fs.readFileSync(openedFile(), 'utf8')), {})
  assert.equal(boardView().openedHere.has(LOST), false)
  assert.equal(boardView().frontPending.has(LOST), false)
})

test('the dropped-command warning comes once per Claude Code version in a window', async () => {
  await withClaudeCode('2.9.0', false)
  const v = ready(closedBoard())
  v.say({ type: 'reopen', id: LOST })
  boardView().reopening.clear()
  v.say({ type: 'reopen', id: LOST })
  assert.equal(fake.created.length, 2)
  assert.deepEqual(fake.warnings, [GONE_WARNING])
  await withClaudeCode('2.9.1', false)
  assert.equal(fake.warnings.length, 2)
  assert.ok(fake.warnings[1].startsWith('Claude Code 2.9.1 dropped'))
})

test('open command listed: reopen opens the tab as before; Claude Code not running yet: its package.json says until its list lands', async () => {
  await withClaudeCode('2.9.0', true)
  const v = ready(closedBoard())
  v.say({ type: 'reopen', id: LOST })
  assert.deepEqual(opens(), [[OPEN, LOST]])
  // Not active: its commands are not registered yet, so its list proves nothing and is not asked; package.json lists it.
  claudeCode('3.0.0', false, false, true)
  fake.extensionsChanged()
  await tick()
  const asked = fake.commandAsks
  boardView().reopening.clear()
  v.say({ type: 'reopen', id: LOST })
  assert.equal(opens().length, 2)
  assert.equal(fake.commandAsks, asked)
  // Running now: the next open asks; until the answer lands that open still uses the command.
  fake.claudeCode.isActive = true
  boardView().reopening.clear()
  v.say({ type: 'reopen', id: LOST })
  assert.equal(opens().length, 3)
  await tick()
  assert.equal(fake.commandAsks, asked + 1)
  assert.deepEqual(fake.created, [])
  assert.equal(fake.warnings.length, 1)
})

test('no open command: a click on a session open here says it cannot be brought forward, and opens nothing', async () => {
  await withClaudeCode('2.9.0', false)
  writeBoard()
  fake.tabs = [['guns', CLAUDE_TAB]]
  const v = open()
  v.say({ type: 'open', id: GUNS, name: 'guns' })
  assert.deepEqual(opens(), [])
  assert.deepEqual(fake.created, [])
  assert.deepEqual(fake.status, ['Claude Code 2.9.0 has no open command: guns cannot be brought forward.'])
})

test('not running yet and its package.json lacks the open command: the first reopen resumes in a terminal and warns', async () => {
  claudeCode('3.0.0', false, false, false)
  fake.extensionsChanged()
  await tick()
  const v = ready(closedBoard())
  v.say({ type: 'reopen', id: LOST })
  assert.deepEqual(opens(), [])
  assert.deepEqual(fake.created, [{ name: 'Claude: weapons (resumed)', cwd: root, env: NO_FOLDER_PROGRAMS }])
  assert.deepEqual(fake.warnings, ['Claude Code 3.0.0 dropped the command Sinter opens sessions with: sessions open in a terminal instead.'])
  assert.equal(fake.commandAsks, 0)
})

test('no open command, the terminal cannot be made: the status line says so and the next click tries again', async () => {
  await withClaudeCode('2.9.0', false)
  const v = ready(closedBoard())
  fake.terminalThrows = true
  v.say({ type: 'reopen', id: LOST })
  assert.deepEqual(fake.status, ['Could not open weapons.'])
  assert.equal(boardView().reopening.has(LOST), false)
  fake.terminalThrows = false
  v.say({ type: 'reopen', id: LOST })
  assert.equal(fake.created.length, 1)
})

test('j365 review m3: no open command, the terminal cannot be made: its lock is freed to another window at once', async () => {
  await withClaudeCode('2.9.0', false)
  const v = ready(closedBoard())
  fake.terminalThrows = true
  v.say({ type: 'reopen', id: LOST })
  assert.deepEqual(fake.status, ['Could not open weapons.'])
  freeToOthers(LOST)
})

test('j427 review m1: no open command, an asked reopen whose terminal cannot be made says why', async () => {
  await withClaudeCode('2.9.0', false)
  writeBoard(closedBoard())
  fake.terminalThrows = true
  askReopen()
  assert.equal(withoutMoment(refusalOf()).refused, 'Could not open weapons in a terminal: no terminal')
})

test('no open command: open all opens nothing, runs nothing, and the status line says to open the tabs by hand', async () => {
  await withClaudeCode('2.9.0', false)
  fake.tabs = [['guns', CLAUDE], ['guns two', CLAUDE]]
  fake.front = 'guns'
  const v = ready(crew())
  fake.execs = []
  v.say({ type: 'openAll' })
  await tick()
  assert.deepEqual(fake.execs, [])
  assert.deepEqual(opens(), [])
  assert.deepEqual(fake.created, [])
  assert.deepEqual(fake.status, ['Claude Code 2.9.0 has no open command: open the tabs by hand.'])
  assert.deepEqual(v.posted.filter(m => m.type === 'openAll'), [{ type: 'openAll', done: 0, total: 0 }])
})

test('a Claude Code version not seen before runs sessions.py routes once, hidden, in the background; none installed runs nothing', () => {
  assert.deepEqual(fake.execs, [])
  claudeCode('2.9.0', true)
  const state = memento()
  const first = makeContext(state)
  const second = makeContext(state)
  try {
    activate(first)
    assert.equal(fake.execs.length, 1)
    const [file, args, options] = fake.execs[0]
    assert.equal(file, startedPython())
    assert.ok(args[0].endsWith('sessions.py'))
    assert.deepEqual(args.slice(1), ['routes'])
    assert.equal(options.windowsHide, true)
    assert.equal(options.timeout, 15000)
    activate(second)
    assert.equal(fake.execs.length, 1)
    fake.claudeCode.version = '2.9.1'
    fake.extensionsChanged()
    assert.equal(fake.execs.length, 2)
  } finally {
    for (const s of [...first.subscriptions, ...second.subscriptions]) s.dispose()
  }
})

// ---- j348: Open on a session whose tab lives in another window: focus.json, claimed by that window --------------------

const focusFile = () => path.join(dashboard(), 'focus.json')
const focusClaimed = () => path.join(dashboard(), 'focus.claimed.json')
const shipsFolder = () => path.resolve(root, 'ships')
const FLEET = [{ name: 'Fleet', purpose: '', sessions: ['guns', 'weapons'], folders: ['ships'] }]
// guns (GUNS) running, weapons (LOST) closed, both in the Fleet space, whose folder is <root>/ships (made on disk).
const fleetBoard = () => {
  fs.mkdirSync(shipsFolder(), { recursive: true })
  return {
    ...DATA,
    board: { projectName: 'Acme', coordinator: null, sessions: [{ id: GUNS, name: 'guns', space: 'Fleet' }],
      notRunning: [{ id: LOST, name: 'weapons', open: 1, queued: 0, doing: null, space: 'Fleet' }], closedBars: [], spaces: FLEET },
  }
}
const writeFocus = (id, at = new Date().toISOString(), folder = shipsFolder()) => {
  const text = JSON.stringify({ id, folder, at })
  fs.writeFileSync(focusFile(), text)
  return text
}

test('Open on a session in another window: focus.json beside the asks, then openFolder on its folder in a new window', () => {
  const v = ready(fleetBoard())
  const before = Date.now()
  v.say({ type: 'open', id: GUNS, name: 'guns' })
  const ask = JSON.parse(fs.readFileSync(focusFile(), 'utf8'))
  assert.equal(ask.id, GUNS)
  assert.equal(ask.folder, shipsFolder())
  assert.ok(Date.parse(ask.at) >= before - 1000 && Date.parse(ask.at) <= Date.now())
  assert.equal(fake.ran.length, 1)
  const [command, target, options] = fake.ran[0]
  assert.equal(command, 'vscode.openFolder')
  assert.equal(target.fsPath, shipsFolder())
  assert.deepEqual(options, { forceNewWindow: true })
  assert.deepEqual(fake.status, ['Opening guns in its window (ships).'])
})

test('Open as before: its tab here, its folder this window, no space, or a name-less session: no focus ask', () => {
  const v = ready(fleetBoard())
  fake.tabs = [['guns', CLAUDE_TAB]]
  v.say({ type: 'open', id: GUNS, name: 'guns' })
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', GUNS]])
  fake.tabs = []
  fake.ran = []
  fake.roots = [root, path.join(shipsFolder(), '.')]
  v.say({ type: 'open', id: GUNS, name: 'guns' })
  assert.deepEqual(fake.ran, [])
  assert.match(fake.status.join(' | '), /guns is not open in this window/)
  fake.roots = [root]
  const noSpace = fleetBoard()
  noSpace.board.sessions[0].space = null
  const w = ready(noSpace)
  fake.status = []
  w.say({ type: 'open', id: GUNS, name: 'guns' })
  w.say({ type: 'open', id: GUNS, name: null })
  assert.deepEqual(fake.ran, [])
  assert.match(fake.status.join(' | '), /guns is not open in this window/)
  assert.match(fake.status.join(' | '), /has no name yet/)
  assert.equal(fs.existsSync(focusFile()), false)
})

test('a window on the space folder holding the tab claims a fresh focus ask at once: focusWindow, then its tab forward; no state', () => {
  writeBoard(fleetBoard())
  fake.tabs = [['guns', CLAUDE_TAB]]
  writeFocus(GUNS)
  fake.roots = [shipsFolder()]
  fake.foldersChanged()
  assert.equal(fs.existsSync(focusFile()), false)
  assert.equal(fs.existsSync(focusClaimed()), false) // F2: read back, then removed: nothing reads it
  assert.deepEqual(fake.ran, [['workbench.action.focusWindow'], ['claude-vscode.editor.open', GUNS]])
  assert.deepEqual(fake.execs, [])
})

test("a focus ask with no tab here: claimed after FOCUS_CLAIM_DEFER_MS, state first, then the conversation opens, never recorded as the coordinator's", async (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  writeBoard(fleetBoard())
  writeFocus(LOST)
  fake.roots = [shipsFolder()]
  fake.foldersChanged()
  mock.timers.tick(999)
  assert.equal(fs.existsSync(focusFile()), true) // a window holding the tab may take it first
  assert.deepEqual(fake.ran, [])
  mock.timers.tick(1)
  assert.equal(fs.existsSync(focusFile()), false)
  await tick()
  assert.equal(fake.execs.length, 1)
  assert.deepEqual(fake.execs[0][1].slice(1), ['state', LOST])
  assert.deepEqual(fake.ran, [['workbench.action.focusWindow'], ['claude-vscode.editor.open', LOST]])
  assert.equal(fs.existsSync(path.join(dashboard(), 'opened.json')), false)
  assert.equal(boardView().openedHere.has(LOST), false)
})

test('a focus ask for another folder is left alone; a late one is taken by no window and removed only past twice its time', () => {
  writeBoard(fleetBoard())
  const text = writeFocus(GUNS)
  fake.tabs = [['guns', CLAUDE_TAB]]
  fake.foldersChanged() // this window holds the project root only
  assert.equal(fs.readFileSync(focusFile(), 'utf8'), text)
  assert.deepEqual(fake.ran, [])
  fake.roots = [shipsFolder()]
  const late = writeFocus(GUNS, new Date(Date.now() - 61_000).toISOString())
  fake.foldersChanged()
  assert.equal(fs.readFileSync(focusFile(), 'utf8'), late) // the asking window's own timer removes it
  writeFocus(GUNS, new Date(Date.now() - 121_000).toISOString())
  fake.foldersChanged()
  assert.equal(fs.existsSync(focusFile()), false)
  assert.equal(fs.existsSync(focusClaimed()), false)
  assert.deepEqual(fake.ran, [])
})

test('a window that found the board above its folder shows it and takes focus asks only: no other ask, notice, seen stamp or theme', (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  const data = fleetBoard()
  data.mod = { ...data.mod, notices: [fresh(1)] }
  writeBoard(data)
  fake.notify = 'always'
  const at = new Date().toISOString()
  const others = ['reopen.json', 'close.json', 'open-terminal.json'].map(name => {
    const text = JSON.stringify({ id: LOST, at })
    fs.writeFileSync(path.join(dashboard(), name), text)
    return [name, text]
  })
  writeFocus(LOST)
  fake.roots = [shipsFolder()]
  fake.tabs = [['guns', CLAUDE_TAB]]
  fake.front = 'guns'
  fake.focused = true
  fake.foldersChanged()
  fake.windowStateChanged({ focused: true, active: true })
  mock.timers.tick(1000)
  for (const [name, text] of others) assert.equal(fs.readFileSync(path.join(dashboard(), name), 'utf8'), text)
  assert.equal(fs.existsSync(focusFile()), false)
  assert.deepEqual(fake.execs.map(e => e[1].slice(1)), [['state', LOST]])
  assert.deepEqual(fake.created, [])
  assert.deepEqual(fake.told, [])
  assert.equal(fs.existsSync(notified()), false)
  assert.equal(fs.existsSync(seenFile()), false)
  assert.equal(fs.existsSync(path.join(dashboard(), 'theme.js')), false)
  const v = open()
  assert.equal(v.view.webview.options.enableScripts, true)
  assert.equal(v.view.webview.options.localResourceRoots[0].fsPath, dashboard())
})

test('a window on an agent worktree looks for no board above it: none shown, a focus ask for its folder left alone', () => {
  writeBoard(fleetBoard())
  const worktree = path.join(root, '.claude', 'worktrees', 'agent-1')
  const text = writeFocus(GUNS, undefined, worktree)
  fake.roots = [worktree]
  fake.foldersChanged()
  const v = open()
  assert.equal(v.view.webview.options.enableScripts, false)
  assert.equal(fs.readFileSync(focusFile(), 'utf8'), text)
  assert.deepEqual(fake.ran, [])
})

test('no window takes the focus ask in FOCUS_ASK_SECONDS: the asking window says so and removes it', (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  const v = ready(fleetBoard())
  v.say({ type: 'open', id: GUNS, name: 'guns' })
  mock.timers.tick(59_999)
  assert.equal(fs.existsSync(focusFile()), true)
  mock.timers.tick(1)
  assert.equal(fs.existsSync(focusFile()), false)
  assert.equal(fake.status.at(-1), `No window took guns: open it in ${shipsFolder()}.`)
})

test('a taken focus ask brings no timeout line; a new click replaces an unclaimed one and only it times out', (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  const v = ready(fleetBoard())
  v.say({ type: 'open', id: GUNS, name: 'guns' })
  fs.renameSync(focusFile(), focusClaimed()) // the other window took it
  mock.timers.tick(60_000)
  assert.equal(fake.status.some(s => s.startsWith('No window took')), false)
  v.say({ type: 'open', id: GUNS, name: 'guns' })
  mock.timers.tick(30_000)
  v.say({ type: 'open', id: LOST, name: 'weapons' })
  assert.equal(JSON.parse(fs.readFileSync(focusFile(), 'utf8')).id, LOST)
  mock.timers.tick(30_000)
  assert.equal(fake.status.some(s => s.startsWith('No window took')), false)
  mock.timers.tick(30_000)
  assert.deepEqual(fake.status.filter(s => s.startsWith('No window took')), [`No window took weapons: open it in ${shipsFolder()}.`])
})

test('the walk-up looks only below the stop folder: a board in it is never found, and no board probe leaves the project', (t) => {
  const probed = []
  const exists = fs.existsSync
  mock.method(fs, 'existsSync', p => { probed.push(String(p)); return exists(p) })
  t.after(() => mock.restoreAll())
  const above = path.join(tempRoot, '.claude', 'session-roles', 'dashboard')
  fs.mkdirSync(above, { recursive: true })
  fs.writeFileSync(path.join(above, 'index.html'), PAGE)
  t.after(() => fs.rmSync(path.join(tempRoot, '.claude'), { recursive: true, force: true }))
  fake.roots = [path.join(root, 'ships')]
  fake.foldersChanged()
  const v = open()
  assert.equal(v.view.webview.options.enableScripts, false)
  const boards = probed.filter(p => p.includes('session-roles'))
  assert.ok(boards.length > 0)
  for (const p of boards) assert.ok(p.startsWith(root + path.sep), p)
})

test('a focus ask replaced between its read and its claim is not acted on; the claimed file is removed', (t) => {
  writeBoard(fleetBoard())
  fake.tabs = [['guns', CLAUDE_TAB]]
  writeFocus(GUNS)
  const rename = fs.renameSync
  mock.method(fs, 'renameSync', (from, to) => {
    if (path.basename(String(from)) === 'focus.json') writeFocus(GUNS, new Date(Date.now() + 1000).toISOString())
    return rename(from, to)
  })
  t.after(() => mock.restoreAll())
  fake.roots = [shipsFolder()]
  fake.foldersChanged()
  assert.equal(fs.existsSync(focusFile()), false)
  assert.equal(fs.existsSync(focusClaimed()), false)
  assert.deepEqual(fake.ran, [])
})

test('a window with no tab of the session leaves the ask while it waits: taken by the tab window, or gone stale, it does nothing', (t) => {
  for (const s of context.subscriptions) s.dispose()
  mock.timers.enable({ apis: ['setTimeout', 'Date'], now: Date.now() })
  t.after(() => mock.timers.reset())
  context = makeContext()
  activate(context)
  writeBoard(fleetBoard())
  writeFocus(LOST)
  fake.roots = [shipsFolder()]
  fake.foldersChanged()
  fs.renameSync(focusFile(), focusClaimed()) // the window holding the tab took it meanwhile
  mock.timers.tick(1000)
  assert.deepEqual(fake.ran, [])
  fs.rmSync(focusClaimed())
  writeFocus(LOST, new Date(Date.now() - 59_500).toISOString())
  fake.foldersChanged()
  mock.timers.tick(1000) // no longer fresh when it looks again
  assert.equal(fs.existsSync(focusFile()), true)
  assert.deepEqual(fake.ran, [])
  assert.deepEqual(fake.execs, [])
})

test('a claim refused (not gone) is tried once more after 500 ms; never a third time', (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  writeBoard(fleetBoard())
  fake.tabs = [['guns', CLAUDE_TAB]]
  writeFocus(GUNS)
  const rename = fs.renameSync
  let refusals = 1
  let tries = 0
  mock.method(fs, 'renameSync', (from, to) => {
    if (path.basename(String(from)) === 'focus.json') {
      tries++
      if (refusals-- > 0) throw Object.assign(new Error('busy'), { code: 'EBUSY' })
    }
    return rename(from, to)
  })
  t.after(() => mock.restoreAll())
  fake.roots = [shipsFolder()]
  fake.foldersChanged()
  assert.equal(fs.existsSync(focusFile()), true)
  assert.deepEqual(fake.ran, [])
  mock.timers.tick(500)
  assert.equal(fs.existsSync(focusFile()), false)
  assert.deepEqual(fake.ran, [['workbench.action.focusWindow'], ['claude-vscode.editor.open', GUNS]])
  fake.ran = []
  writeFocus(GUNS)
  refusals = 99
  tries = 0
  fake.foldersChanged()
  mock.timers.tick(5000)
  assert.equal(tries, 2)
  assert.deepEqual(fake.ran, [])
})

test('Open on a session whose space folder is gone: no ask, open it by hand', () => {
  const v = ready(fleetBoard())
  fs.rmSync(shipsFolder(), { recursive: true })
  v.say({ type: 'open', id: GUNS, name: 'guns' })
  assert.equal(fs.existsSync(focusFile()), false)
  assert.deepEqual(fake.ran, [])
  assert.deepEqual(fake.status, [`${shipsFolder()} is gone: open guns by hand.`])
})

test('VS Code refuses to open the folder: this click removes its own ask and its timer, then says so', async (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  const v = ready(fleetBoard())
  fake.openFolderFails = true
  v.say({ type: 'open', id: GUNS, name: 'guns' })
  await tick()
  assert.equal(fs.existsSync(focusFile()), false)
  assert.equal(fake.status.at(-1), `Could not open ${shipsFolder()}.`)
  mock.timers.tick(60_000)
  assert.equal(fake.status.some(s => s.startsWith('No window took')), false)
})

test('a window that found the board above its folder writes no theme.js beside it; Open in browser still opens it', () => {
  writeBoard(fleetBoard())
  fake.roots = [shipsFolder()]
  const ctx = makeContext()
  activate(ctx)
  try {
    fake.commands.get('claudeBoard.openInBrowser')()
    assert.deepEqual(fake.opened, [path.join(dashboard(), 'index.html')])
    assert.equal(fs.existsSync(path.join(dashboard(), 'theme.js')), false)
  } finally {
    for (const s of ctx.subscriptions) s.dispose()
  }
})

// ---- j387 R15: the waiting page from `sessions.py ready --json`; a folder above projects -----------------------------

const NOT_READY = {
  coordinator: 'not running', page: 'missing',
  roles: { coordinator: 'registered', pm: 'missing', tests: 'registered', security: 'declined', backup: 'missing', docs: 'declined' },
  fixes: ['sessions.py register --note "<what it handles>" --coordinator', 'sessions.py board --publish',
    'sessions.py register --note "<what it handles>" --role pm', 'sessions.py register --note "<what it handles>" --role backup'],
}
const exit1 = stdout => ({ error: Object.assign(new Error('exit 1'), { code: 1 }), stdout })
const htmlText = text => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
const setUp = (folder, board = false) => {
  fs.mkdirSync(path.join(folder, '.claude', 'rules'), { recursive: true })
  fs.writeFileSync(path.join(folder, '.claude', 'rules', 'sessions.md'), '# Working with the other sessions')
  if (!board) return
  const page = path.join(folder, '.claude', 'session-roles', 'dashboard')
  fs.mkdirSync(page, { recursive: true })
  for (const f of ['index.html', 'style.css', 'app.js']) fs.writeFileSync(path.join(page, f), f === 'index.html' ? PAGE : '')
}
const readyRuns = () => fake.execs.filter(e => e[1][1] === 'ready')

test('waiting page: each failed ready item is named with its fix beside it, as text to copy; passed and declined ones are not', () => {
  fake.answer = exit1(JSON.stringify(NOT_READY))
  const v = open()
  const html = v.view.webview.html
  assert.equal(v.view.webview.options.enableScripts, false, 'a fix is shown, never run')
  assert.equal(readyRuns().length, 1)
  const [file, args, options] = readyRuns()[0]
  assert.equal(file, startedPython())
  assert.deepEqual(args.slice(1), ['ready', '--json'])
  assert.equal(options.cwd, root)
  assert.equal(options.timeout, 15000)
  assert.match(html, /No session board yet/)
  assert.ok(html.includes(`for <code>${htmlText(root)}</code>: not ready`))
  const items = ['coordinator: not running', 'board page: missing', 'role pm: missing', 'role backup: missing']
  items.forEach((item, i) =>
    assert.ok(html.includes(`<li>${item}<br>fix: <code class="fix">${htmlText(NOT_READY.fixes[i])}</code></li>`), item))
  for (const passed of ['role tests', 'role security', 'role docs', 'role coordinator']) assert.ok(!html.includes(passed), passed)
  assert.match(html, /user-select: all/)
  assert.match(html, /Claude session in this project/)
})

test('waiting page: a fix in the board above keeps its folder as text; a plain sentence is no command', () => {
  fake.answer = exit1(JSON.stringify({
    coordinator: 'unknown', page: 'missing', roles: { coordinator: 'registered' },
    fixes: ['run ready again in a moment: the session records could not be read', 'in C:/Dev/Space: sessions.py board --publish'],
  }))
  const html = open().view.webview.html
  assert.ok(html.includes('<li>coordinator: unknown<br>fix: run ready again in a moment: the session records could not be read</li>'))
  assert.ok(html.includes('<li>board page: missing<br>fix: in <code>C:/Dev/Space</code>: <code class="fix">sessions.py board --publish</code></li>'))
})

test('waiting page: fixes that do not pair with the items are all listed still', () => {
  fake.answer = exit1(JSON.stringify({ coordinator: 'missing', page: 'present', roles: {}, fixes: ['sessions.py setup --user "<your name>"', 'sessions.py board --publish'] }))
  const html = open().view.webview.html
  assert.ok(html.includes('<li>coordinator: missing</li>'))
  assert.ok(html.includes('<p>Fixes:</p>'))
  assert.ok(html.includes(`<code class="fix">${htmlText('sessions.py setup --user "<your name>"')}</code>`))
})

test('waiting page: ready unavailable (no Python, a timeout, other text, a refused start, ready passes) -> the note as before', () => {
  const answers = [
    { error: Object.assign(new Error('spawn python ENOENT'), { code: 'ENOENT' }), stdout: '' },
    { error: Object.assign(new Error('timed out'), { code: null, killed: true, signal: 'SIGTERM' }), stdout: '{"coordinator": "mis' },
    exit1('Traceback (most recent call last):'),
    { error: null, stdout: JSON.stringify({ coordinator: 'running', page: 'n/a', roles: {}, fixes: [] }) },
    exit1(JSON.stringify({ coordinator: 'missing', page: 'missing', roles: 'none', fixes: [] })),
  ]
  for (const answer of [...answers, 'throws']) {
    if (answer === 'throws') fake.throwOnce = true
    else fake.answer = answer
    const html = open().view.webview.html
    assert.match(html, /No session board yet/)
    assert.match(html, /session-roles/)
    assert.doesNotMatch(html, /Setup check|fix:/, JSON.stringify(answer))
  }
})

test('waiting page: a later failed run puts the note back', () => {
  fake.answer = exit1(JSON.stringify(NOT_READY))
  const v = open()
  assert.match(v.view.webview.html, /Setup check/)
  fake.answer = { error: Object.assign(new Error('spawn python ENOENT'), { code: 'ENOENT' }), stdout: '' }
  v.view.webview.html = ''
  fake.providers.get('claudeBoard.view').show()
  assert.doesNotMatch(v.view.webview.html, /Setup check/)
})

test('a folder above projects with one set-up child: its board is shown', () => {
  const child = path.join(root, 'acme')
  setUp(child, true)
  fs.mkdirSync(path.join(root, 'notes'))
  const v = open()
  assert.equal(v.view.webview.options.enableScripts, true)
  assert.equal(v.view.webview.options.localResourceRoots[0].fsPath, path.join(child, '.claude', 'session-roles', 'dashboard'))
  assert.deepEqual(readyRuns(), [])
})

test('a folder above projects with one set-up child and no board yet: ready runs there and the page names it', () => {
  const child = path.join(root, 'acme')
  setUp(child)
  fake.answer = exit1(JSON.stringify(NOT_READY))
  const html = open().view.webview.html
  assert.equal(readyRuns().length, 1)
  assert.equal(readyRuns()[0][2].cwd, child)
  assert.ok(html.includes(htmlText(path.join(child, '.claude', 'session-roles', 'dashboard'))))
  assert.ok(html.includes(`for <code>${htmlText(child)}</code>`))
  assert.ok(html.includes('role backup: missing'))
})

test('a folder above projects with several set-up children: each listed, open the project folder; no ready run', () => {
  const [a, b] = [path.join(root, 'beta'), path.join(root, 'alpha')]
  setUp(a)
  setUp(b, true)
  fs.mkdirSync(path.join(root, '.hidden', '.claude', 'rules'), { recursive: true })
  fs.writeFileSync(path.join(root, '.hidden', '.claude', 'rules', 'sessions.md'), '')
  const v = open()
  const html = v.view.webview.html
  assert.equal(v.view.webview.options.enableScripts, false)
  assert.match(html, /several/)
  assert.match(html, /Open the project's folder/)
  assert.ok(html.includes(`<li><code>${htmlText(b)}</code></li><li><code>${htmlText(a)}</code></li>`), 'sorted by name')
  assert.ok(!html.includes('.hidden'))
  assert.deepEqual(readyRuns(), [])
})

test('a project itself (its own agreement) is never searched for children', () => {
  setUp(root)
  setUp(path.join(root, 'sub'), true)
  fake.answer = exit1(JSON.stringify(NOT_READY))
  const v = open()
  assert.equal(v.view.webview.options.enableScripts, false)
  assert.equal(readyRuns()[0][2].cwd, root)
})

test('waiting.js: setUpChildren skips an agent worktree root and an unreadable one; parseReady refuses a wrong shape', () => {
  const { setUpChildren, parseReady } = require('../waiting.js')
  const worktree = path.join('x', '.claude', 'worktrees', 'agent-1')
  const listed = []
  const list = folder => { listed.push(folder); if (folder === 'gone') throw new Error('EACCES'); return ['p'] }
  const exists = file => file === path.join('up', 'p', '.claude', 'rules', 'sessions.md')
  assert.deepEqual(setUpChildren([worktree, 'gone', 'up'], list, exists), [path.join('up', 'p')])
  assert.deepEqual(listed, ['gone', 'up'])
  for (const text of ['', 'null', '[]', '{"coordinator": 1, "page": "x", "roles": {}, "fixes": []}',
    '{"coordinator": "x", "page": "x", "roles": {"a": 1}, "fixes": []}', '{"coordinator": "x", "page": "x", "roles": {}, "fixes": [1]}'])
    assert.equal(parseReady(text), null, text)
  assert.deepEqual(parseReady(JSON.stringify(NOT_READY)), NOT_READY)
})

// ---- j387 final fix pass B: waiting page text, escaping, ready spawns, child search -------------------------------------

const unavailable = { error: Object.assign(new Error('spawn python ENOENT'), { code: 'ENOENT' }), stdout: '' }
const mockClock = () => {
  for (const s of context.subscriptions) s.dispose()
  mock.timers.enable({ apis: ['setTimeout', 'Date'], now: Date.now() })
  context = makeContext()
  activate(context)
}

test('waiting page text: a fix runs in a Claude session in this project, not a bare terminal; the board is also written by board --publish --loop (I1, M2)', () => {
  fake.answer = exit1(JSON.stringify(NOT_READY))
  const html = open().view.webview.html
  assert.match(html, /Claude session in this project/)
  assert.match(html, /role.s fix in that role.s own session/)
  assert.doesNotMatch(html, /into a terminal/)
  assert.ok(html.includes('<code>sessions.py board --publish --loop</code>'))
  assert.match(html, /The coordinator writes it/)
  assert.doesNotMatch(html, /mod writes it/)
})

test('waiting page: a role fix that is a sentence shows as text with no code span', () => {
  const sentence = 'in the session that handles pm, say: register this session as the pm'
  fake.answer = exit1(JSON.stringify({ coordinator: 'running', page: 'present', roles: { pm: 'missing' }, fixes: [sentence] }))
  const html = open().view.webview.html
  assert.ok(html.includes(`<li>role pm: missing<br>fix: ${htmlText(sentence)}</li>`))
  assert.ok(!html.includes('class="fix">in the session'))
})

test('waiting.js: a hostile value in any field of the page is escaped (5a m1)', () => {
  const { waitingHtml } = require('../waiting.js')
  const hostile = '<img src=x onerror=1>&"'
  const html = waitingHtml({
    folder: hostile, project: hostile, script: hostile, children: [],
    ready: { coordinator: hostile, page: 'missing', roles: { [hostile]: 'missing' }, fixes: [hostile, `in ${hostile}: sessions.py ${hostile}`, hostile] },
  })
  assert.ok(!html.includes('<img'), 'no raw tag from a field')
  assert.ok(html.includes('&lt;img src=x onerror=1&gt;&amp;&quot;'))
  const several = waitingHtml({ folder: null, children: [hostile, 'b'] })
  assert.ok(!several.includes('<img'), 'no raw tag from a child')
  const unpaired = waitingHtml({ folder: hostile, ready: { coordinator: 'missing', page: 'present', roles: {}, fixes: [hostile, hostile] }, project: hostile, script: hostile })
  assert.ok(!unpaired.includes('<img'))
})

test('waiting page: coordinator declined and page n/a (and declined roles) render no setup check (5a m2)', () => {
  fake.answer = exit1(JSON.stringify({ coordinator: 'declined', page: 'n/a', roles: { coordinator: 'declined', pm: 'declined', docs: 'declined' }, fixes: [] }))
  const html = open().view.webview.html
  assert.match(html, /No session board yet/)
  assert.doesNotMatch(html, /Setup check|fix:|Fixes:/)
})

test('waiting page: no second ready run starts while one is in flight for the same project (5a m3)', () => {
  fake.hold = true
  fake.answer = exit1(JSON.stringify(NOT_READY))
  const v = open()
  const provider = fake.providers.get('claudeBoard.view')
  provider.show()
  provider.show()
  assert.equal(readyRuns().length, 1, 'one run in flight')
  fake.held()
  assert.match(v.view.webview.html, /Setup check/)
  provider.show()
  assert.equal(readyRuns().length, 2, 'the next look asks again once the run ended')
})

test('waiting page: an answer for a project the window no longer shows is dropped when a newer ask is for another project', () => {
  const other = path.join(root, 'other')
  fs.mkdirSync(other)
  fake.hold = true
  fake.answer = exit1(JSON.stringify(NOT_READY))
  const v = open()
  const first = fake.held
  fake.roots = [other]
  fake.answer = unavailable
  fake.providers.get('claudeBoard.view').show()
  assert.equal(readyRuns().length, 2, 'another project asks at once')
  fake.held()
  first()
  assert.doesNotMatch(v.view.webview.html, /Setup check/, 'the older answer lost')
})

test('waiting page: while the ready answer stays the same the next asks come further apart; a changed answer starts over (5a m3)', (t) => {
  mockClock()
  t.after(() => mock.timers.reset())
  fake.answer = exit1(JSON.stringify(NOT_READY))
  open()
  const runsAfter = seconds => { mock.timers.tick(seconds * 1000); return readyRuns().length }
  assert.equal(readyRuns().length, 1) // t=0
  assert.equal(runsAfter(30), 2) // t=30: answer unchanged -> next ask no sooner than 60 s later
  assert.equal(runsAfter(30), 2) // t=60: held back
  assert.equal(runsAfter(30), 3) // t=90: unchanged again -> 120 s gap
  assert.equal(runsAfter(30), 3) // t=120
  assert.equal(runsAfter(30), 3) // t=150
  assert.equal(runsAfter(30), 3) // t=180
  fake.answer = exit1(JSON.stringify({ ...NOT_READY, coordinator: 'missing' }))
  assert.equal(runsAfter(30), 4) // t=210: asks, the answer changed -> back to every look
  assert.equal(runsAfter(30), 5) // t=240
})

test('waiting.js: setUpChildren looks at no more than its cap of names in one folder (5a m4)', () => {
  const { setUpChildren } = require('../waiting.js')
  const names = Array.from({ length: 1000 }, (_, i) => `p${String(i).padStart(4, '0')}`)
  const checked = []
  const exists = file => { checked.push(file); return file.includes(path.join('p0001', '.claude', 'rules')) || file.includes(path.join('p0999', '.claude', 'rules')) }
  assert.deepEqual(setUpChildren(['up'], () => names, exists), [path.join('up', 'p0001')])
  assert.ok(checked.length <= 2 * 300 + 1, `${checked.length} probes`)
  assert.deepEqual(setUpChildren(['up'], () => names, exists, 1000), [path.join('up', 'p0001'), path.join('up', 'p0999')], 'a given cap is kept')
})

test('a window showing its one set-up child looks again on the 30 s tick: a second child changes it to the list (5a m5)', (t) => {
  mockClock()
  t.after(() => mock.timers.reset())
  const provider = fake.providers.get('claudeBoard.view')
  setUp(path.join(root, 'acme'), true)
  const v = open()
  assert.equal(v.view.webview.options.enableScripts, true)
  const shows = mock.method(provider, 'show')
  mock.timers.tick(30_000)
  assert.equal(shows.mock.calls.length, 0, 'nothing changed: the board is not reloaded')
  setUp(path.join(root, 'beta'))
  mock.timers.tick(30_000)
  assert.equal(shows.mock.calls.length, 1)
  assert.equal(v.view.webview.options.enableScripts, false)
  assert.match(v.view.webview.html, /several/)
})

test('a window showing its one set-up child follows the board once the folder has its own (5a m5)', (t) => {
  mockClock()
  t.after(() => mock.timers.reset())
  const provider = fake.providers.get('claudeBoard.view')
  setUp(path.join(root, 'acme'), true)
  const v = open()
  const shows = mock.method(provider, 'show')
  setUp(root)
  writeBoard()
  mock.timers.tick(30_000)
  assert.equal(shows.mock.calls.length, 1)
  assert.equal(v.view.webview.options.localResourceRoots[0].fsPath, dashboard())
})

// ---- j404 route D: a session opened in a VS Code terminal, closed and stamped seen by that terminal -----------------

const OPENED_TERMINALS = 'sinter.openedTerminals' // workspaceState: {processId: {id, name, tmux?}}
const WEAPONS_TERMINAL = 'Claude: weapons (opened)'
const GUNS_TERMINAL = 'Claude: guns (opened)'
// The fresh `board --json` a terminal close re-checks (review I4): weapons and guns idle, marked closeByCoordinator.
const answerBoth = (closeByCoordinator = true) => ({ error: null, stdout: JSON.stringify({ ...autoBoard(), sessions: [
  { id: LOST, name: 'weapons', canClose: true, closeByCoordinator }, { id: GUNS, name: 'guns', canClose: true, closeByCoordinator }] }) })
const settleOpened = async () => { for (let i = 0; i < 12; i++) await tick() } // processIds, the re-check, the map save
const mapBoth = () => context.workspaceState.update(OPENED_TERMINALS,
  { 5150: { id: LOST, name: WEAPONS_TERMINAL }, 5151: { id: GUNS, name: GUNS_TERMINAL } })
const restoredLaunch = (name, pid, id) => {
  const { python, script } = sessionsScript(process.env, process.platform, os.homedir())
  return Object.assign(terminal(name, pid), { creationOptions: { cwd: root, shellPath: python, shellArgs: [script, 'launch', id] } })
}

test('closes an opened terminal from close.json', async () => {
  writeBoard({ ...DATA, board: autoBoard() })
  const opened = restoredLaunch(WEAPONS_TERMINAL, 5150, LOST)
  const other = restoredLaunch(GUNS_TERMINAL, 5151, GUNS)
  fake.terminals.push(opened, other)
  await mapBoth()
  fake.answer = answerBoth()
  writeClose(LOST)
  fake.foldersChanged()
  await settleOpened()
  assert.equal(opened.disposed, 1)
  assert.equal(other.disposed, 0)
  assert.equal(fs.existsSync(closeFile()), false)
  assert.ok(fs.existsSync(closeClaimedFile()))
  assert.deepEqual(fake.execs.map(([, args]) => args.slice(1)), [['board', '--json']]) // review I4: the fresh board
  assert.deepEqual(context.workspaceState.get(OPENED_TERMINALS), { 5151: { id: GUNS, name: GUNS_TERMINAL } })
  assert.ok(fake.status.includes('Closed Claude: weapons (opened), as the coordinator asked.'))
  fake.focused = true // in use: the active terminal of a focused window is never closed
  fake.activeTerminal = other
  writeClose(GUNS)
  fake.foldersChanged()
  await settleOpened()
  assert.equal(other.disposed, 0)
  assert.ok(fake.status.includes('Claude: guns (opened) is in use: not closed.'))
})

test('review I4: a terminal close the fresh board no longer marks auto close closes nothing, as a tab close', async () => {
  writeBoard({ ...DATA, board: autoBoard() })
  const opened = restoredLaunch(WEAPONS_TERMINAL, 5150, LOST)
  fake.terminals.push(opened)
  await mapBoth()
  fake.answer = answerBoth(false)
  writeClose(LOST)
  fake.foldersChanged()
  await settleOpened()
  assert.equal(opened.disposed, 0)
  assert.ok(fs.existsSync(closeClaimedFile()))
  assert.deepEqual(fake.status, ['Claude: weapons (opened) is no longer marked auto close: not closed.'])
  fake.answer = { error: new Error('timed out'), stdout: '' }
  writeClose(LOST)
  fake.foldersChanged()
  await settleOpened()
  assert.equal(opened.disposed, 0)
  assert.equal(fake.status[1], 'Could not check Claude: weapons (opened): not closed.')
})

test('review M3: a stale close ask for an opened terminal is taken and closes nothing', async () => {
  writeBoard({ ...DATA, board: autoBoard() })
  const opened = restoredLaunch(WEAPONS_TERMINAL, 5150, LOST)
  fake.terminals.push(opened)
  await mapBoth()
  fake.answer = answerBoth()
  writeClose(LOST, new Date(Date.now() - 60_000).toISOString())
  fake.foldersChanged()
  await settleOpened()
  assert.equal(opened.disposed, 0)
  assert.equal(fs.existsSync(closeFile()), false)
  assert.ok(fs.existsSync(closeClaimedFile()))
  assert.deepEqual(fake.status, ['A close ask came too late: not acted on.'])
  assert.deepEqual(fake.execs, []) // no board asked for a stale one
})

test('review M2: a mapped session with no terminal here falls through to its Claude tab', async () => {
  writeBoard({ ...DATA, board: autoBoard() })
  await mapBoth() // weapons' terminal ended unseen: its entry stays, no terminal holds 5150
  fake.tabs = [['weapons', PANEL]]
  boardView().openedHere.add(LOST)
  fake.answer = answerAuto()
  writeClose(LOST)
  fake.foldersChanged()
  await settleOpened()
  assert.deepEqual(fake.closed, ['weapons'])
  assert.ok(fs.existsSync(closeClaimedFile()))
})

test('stamps seen from the active opened terminal after a reload', async () => {
  writeBoard(seenBoard)
  const kept = memento()
  await kept.update(OPENED_TERMINALS, { 5150: { id: GUNS, name: GUNS_TERMINAL } })
  for (const s of context.subscriptions) s.dispose()
  context = makeContext(memento(), kept) // a reload: a new activation, the workspace's state kept
  const revived = terminal(GUNS_TERMINAL, 5150) // VS Code revives it: the same process
  fake.terminals.push(revived)
  fake.activeTerminal = revived
  activate(context)
  fake.windowStateChanged({ focused: true, active: true })
  await settleOpened()
  assert.equal(fs.existsSync(seenFile()), false) // review I3: only last focused, not known in front
  fake.activeTerminalChanged(revived) // the user clicks into it
  fake.windowStateChanged({ focused: false, active: true })
  await settleOpened()
  assert.equal(fs.existsSync(seenFile()), false)
  fake.windowStateChanged({ focused: true, active: true })
  await settleOpened()
  assert.deepEqual(Object.keys(seenNow()), [GUNS])
  fake.focused = true
  fs.rmSync(seenFile())
  fake.activeTerminal = terminal('a shell', 6000) // not an opened one: nothing
  fake.activeTerminalChanged(fake.activeTerminal)
  await settleOpened()
  assert.equal(fs.existsSync(seenFile()), false)
  fake.activeTerminal = revived // switched back to it: stamped at once
  fake.activeTerminalChanged(revived)
  await settleOpened()
  assert.deepEqual(Object.keys(seenNow()), [GUNS])
})

test('review I3: an opened terminal is not stamped after focus moves to a code editor', async () => {
  writeBoard(seenBoard)
  const opened = terminal(GUNS_TERMINAL, 5150)
  fake.terminals.push(opened)
  await context.workspaceState.update(OPENED_TERMINALS, { 5150: { id: GUNS, name: GUNS_TERMINAL } })
  fake.focused = true
  fake.tabs = [['a.ts', 'text']]
  fake.front = 'a.ts'
  fake.tabsChanged()
  fake.activeTerminal = opened
  fake.activeTerminalChanged(opened)
  await settleOpened()
  assert.deepEqual(Object.keys(seenNow()), [GUNS])
  for (const [move, name] of [[() => fake.selectionChanged(), 'selection'], [() => fake.editorChanged(), 'editor'],
    [() => { fake.tabs.push(['b.ts', 'text']); fake.front = 'b.ts'; fake.tabsChanged() }, 'front tab']]) {
    fs.rmSync(seenFile())
    move() // focus leaves the terminal; activeTerminal stays it (VS Code's last focused)
    fake.windowStateChanged({ focused: true, active: true })
    await settleOpened()
    assert.equal(fs.existsSync(seenFile()), false, name)
    fake.activeTerminalChanged(opened) // back in it
    await settleOpened()
    assert.deepEqual(Object.keys(seenNow()), [GUNS], name)
  }
})

test('a terminal whose process id an opened one had, under another name, is never closed nor stamped as it', async () => {
  writeBoard({ ...DATA, board: autoBoard() })
  const stranger = terminal('pwsh', 5150) // the opened terminal ended unseen (VS Code quit); its id came round again
  fake.terminals.push(stranger)
  await context.workspaceState.update(OPENED_TERMINALS, { 5150: { id: LOST, name: WEAPONS_TERMINAL } })
  fake.answer = answerBoth()
  writeClose(LOST)
  fake.foldersChanged()
  await settleOpened()
  assert.equal(stranger.disposed, 0)
  assert.ok(fs.existsSync(closeFile())) // left for the window that has it
  fake.focused = true
  fake.activeTerminal = stranger
  fake.activeTerminalChanged(stranger)
  await settleOpened()
  assert.equal(fs.existsSync(seenFile()), false)
})

// ---- j433: a Claude tab Claude Code restored after a VS Code restart, its session not running, is revived ------------
const { REOPEN_HOLD_MS } = require('../board.js')
const RESTORED_DID_NOT_START = "weapons's restored tab did not start: close it, then reopen weapons."
const OTHER_OPENED = 'bb22cc33-0000-4000-8000-000000000002' // another session the coordinator opened
const UNREACHABLE = "weapons's tab is in a group the keyboard commands cannot reach: bring it to the front by hand."
const MISSED = "Could not bring weapons's tab to the front: bring it to the front by hand."

test('j433: a reopen click on a closed session with its restored tab here brings that tab to the front, no new open', async () => {
  const v = ready(closedBoard())
  fake.tabs = [['notes', NOTES, 1], ['weapons', CLAUDE_TAB, 2]]
  fake.front = 'notes'
  v.say({ type: 'reopen', id: LOST })
  await tick()
  assert.deepEqual(fake.execs.map(([, args]) => args.slice(1)), [['state', LOST]])
  assert.deepEqual(fake.ran, [['workbench.action.focusSecondEditorGroup'], ['workbench.action.openEditorAtIndex', 0]])
  assert.deepEqual([fake.front, fake.frontColumn], ['weapons', 2])
  assert.deepEqual(fake.status, [])
  assert.deepEqual(fake.closed, []) // j169: never closed here
})

test('j433: the restored tab of a session state calls running keeps the refusal: nothing brought forward', () => {
  const v = ready(closedBoard())
  fake.tabs = [['weapons', CLAUDE_TAB]]
  fake.answer = { error: Object.assign(new Error('exit 1'), { code: 1 }), stdout: 'running\n' }
  v.say({ type: 'reopen', id: LOST })
  assert.equal(fake.execs.length, 1)
  assert.deepEqual(fake.ran, [])
  assert.deepEqual(fake.status, ['weapons is open in this window already.'])
})

test('j433: an asked reopen revives the restored tab; not running after the wait: said, written by the claim, lock freed', async (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  writeBoard(closedBoard())
  fake.tabs = [['weapons', CLAUDE_TAB]]
  const kept = Date.now() - 1000
  fs.writeFileSync(openedFile(), JSON.stringify({ [LOST]: kept, [OTHER_OPENED]: kept })) // review M2: an earlier asked open of it
  const at = new Date().toISOString()
  fs.writeFileSync(reopenFile(), JSON.stringify({ id: LOST, at }))
  fake.foldersChanged()
  await tick()
  assert.deepEqual(JSON.parse(fs.readFileSync(openedFile(), 'utf8')), { [OTHER_OPENED]: kept }) // its id gone, the rest kept
  assert.deepEqual(fake.ran, [['workbench.action.focusFirstEditorGroup'], ['workbench.action.openEditorAtIndex', 0]])
  assert.equal(fake.front, 'weapons')
  assert.equal(fs.existsSync(refusedFile()), false)
  mock.timers.tick(REOPEN_HOLD_MS - 1)
  assert.equal(fake.execs.length, 1)
  mock.timers.tick(1)
  assert.deepEqual(fake.execs.map(([, args]) => args.slice(1)), [['state', LOST], ['state', LOST]])
  assert.deepEqual(fake.status, [RESTORED_DID_NOT_START])
  assert.deepEqual(withoutMoment(refusalOf()), { id: LOST, at, refused: RESTORED_DID_NOT_START })
  // whose tab it was is unknown: never the coordinator's to close
  assert.deepEqual(JSON.parse(fs.readFileSync(openedFile(), 'utf8')), { [OTHER_OPENED]: kept })
  assert.equal(boardView().openedHere.has(LOST), false)
  assert.deepEqual(fake.closed, [])
  freeToOthers(LOST)
})

test('j433: a revived tab whose session started says nothing after the wait', async (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  const v = ready(closedBoard())
  fake.tabs = [['weapons', CLAUDE_TAB]]
  fake.answers = [{ error: null, stdout: 'not running\n' }, { error: null, stdout: 'running\n' }]
  v.say({ type: 'reopen', id: LOST })
  await tick()
  mock.timers.tick(REOPEN_HOLD_MS)
  assert.equal(fake.execs.length, 2)
  assert.deepEqual(fake.status, [])
})

test('j433: the restored tab gone between the check and the revive: nothing opened, said', async () => {
  const v = ready(closedBoard())
  fake.tabs = [['weapons', CLAUDE_TAB]]
  fake.hold = true
  v.say({ type: 'reopen', id: LOST })
  fake.tabs = []
  fake.held()
  await tick()
  assert.deepEqual(fake.ran, [])
  assert.deepEqual(fake.status, ["weapons's tab closed or moved meanwhile: not opened; reopen it again."])
  freeToOthers(LOST)
})

// j433 review I1: an asked revive gives the front back (rev 3 R5) once its tab was in front, as an asked open does.
test('j433 review I1: an asked revive gives the front back to the tab and group that held it; not stamped seen meanwhile', async () => {
  const board = { ...closedBoard(), board: { ...closedBoard().board, sessions: [{ id: LOST, name: 'weapons' }] } }
  writeBoard(board)
  open().say({ type: 'ready' })
  fake.focused = true
  fake.tabs = [['notes', NOTES, 1], ['plan', NOTES, 2], ['weapons', CLAUDE_TAB, 2]]
  fake.front = 'notes'
  fake.groupFront = { 2: 'plan' }
  let pendingInFront = null
  fake.commandHook = args => {
    if (args[0] !== 'workbench.action.openEditorAtIndex' || fake.front !== 'weapons') return
    pendingInFront = boardView().frontPending.has(LOST)
    fake.tabsChanged() // its tab event: the seen stamp looks now
  }
  boardView().reopen(LOST, board, dashboard(), true)
  await tick()
  assert.deepEqual(fake.ran, [['workbench.action.focusSecondEditorGroup'], ['workbench.action.openEditorAtIndex', 1],
    ['workbench.action.openEditorAtIndex', 0], ['workbench.action.focusFirstEditorGroup'], ['workbench.action.openEditorAtIndex', 0]])
  assert.deepEqual([fake.front, fake.frontColumn, fake.groupFront[2]], ['notes', 1, 'plan'])
  assert.equal(pendingInFront, true)
  assert.equal(fs.existsSync(seenFile()), false)
  assert.equal(boardView().frontPending.has(LOST), false)
  assert.equal(fake.tabListeners.length, 2) // the waiter gone; the seen stamp's two stay
  assert.deepEqual(fake.status, [])
  assert.deepEqual(fake.closed, [])
})

test('j433 review M1: a restored tab in a group past the eighth: no command reaches it, said so, lock freed', async () => {
  const v = ready(closedBoard())
  fake.tabs = [['notes', NOTES, 1], ['weapons', CLAUDE_TAB, 9]]
  fake.front = 'notes'
  v.say({ type: 'reopen', id: LOST })
  await tick()
  assert.deepEqual(fake.ran, [])
  assert.deepEqual(fake.status, [UNREACHABLE])
  assert.equal(fake.front, 'notes')
  assert.equal(boardView().reopening.has(LOST), false)
  freeToOthers(LOST)
})

test("j433 review M1: the focus command reaches another group (a floating window's tab): nothing opened there, said by the claim, lock freed", async () => {
  writeBoard(closedBoard())
  fake.tabs = [['notes', NOTES, 1], ['weapons', CLAUDE_TAB, 2]]
  fake.front = 'notes'
  fake.commandHook = args => {
    if (args[0] !== 'workbench.action.focusSecondEditorGroup') return
    fake.frontColumn = 1 // the main grid's group, not the one holding the tab
    fake.front = 'notes'
  }
  const at = new Date().toISOString()
  writeReopen(LOST, at)
  fake.foldersChanged()
  await tick()
  assert.deepEqual(fake.ran, [['workbench.action.focusSecondEditorGroup']]) // never openEditorAtIndex: another tab there
  assert.deepEqual(fake.status, [UNREACHABLE])
  assert.deepEqual(withoutMoment(refusalOf()), { id: LOST, at, refused: UNREACHABLE })
  assert.equal(boardView().frontPending.has(LOST), false)
  assert.equal(boardView().reopening.has(LOST), false)
  freeToOthers(LOST)
})

test('j433 review M1: another tab in front after the commands: said, lock freed, no check after the hold', async (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  const v = ready(closedBoard())
  fake.tabs = [['notes', NOTES], ['weapons', CLAUDE_TAB]]
  fake.front = 'notes'
  fake.commandHook = args => { if (args[0] === 'workbench.action.openEditorAtIndex') fake.front = 'notes' } // moved meanwhile
  v.say({ type: 'reopen', id: LOST })
  await tick()
  assert.deepEqual(fake.ran, [['workbench.action.focusFirstEditorGroup'], ['workbench.action.openEditorAtIndex', 1]])
  assert.deepEqual(fake.status, [MISSED])
  assert.equal(boardView().reopening.has(LOST), false)
  freeToOthers(LOST)
  mock.timers.tick(REOPEN_HOLD_MS)
  assert.equal(fake.execs.length, 1)
})

test('j433 review M2: bringing the tab forward throws: lock freed, said by the claim, nothing pending', async () => {
  writeBoard(closedBoard())
  fake.tabs = [['notes', NOTES], ['weapons', CLAUDE_TAB]]
  fake.front = 'notes'
  fake.commandHook = args => { if (args[0] === 'workbench.action.openEditorAtIndex') throw new Error('no editor there') }
  const at = new Date().toISOString()
  writeReopen(LOST, at)
  fake.foldersChanged()
  await tick()
  const why = "Could not bring weapons's tab to the front: no editor there"
  assert.deepEqual(fake.status, [why])
  assert.deepEqual(withoutMoment(refusalOf()), { id: LOST, at, refused: why })
  assert.equal(boardView().frontPending.has(LOST), false)
  assert.equal(boardView().reopening.has(LOST), false)
  freeToOthers(LOST)
})

test('j433 review M2: the extension stopping ends a revive wait: no state asked after the hold', async (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  const v = ready(closedBoard())
  fake.tabs = [['weapons', CLAUDE_TAB]]
  v.say({ type: 'reopen', id: LOST })
  await tick()
  assert.equal(fake.front, 'weapons')
  const view = boardView()
  assert.equal(view.focusBacks.size, 1)
  for (const s of context.subscriptions) s.dispose()
  context = { subscriptions: [] }
  assert.equal(view.focusBacks.size, 0)
  mock.timers.tick(REOPEN_HOLD_MS)
  assert.equal(fake.execs.length, 1)
  assert.deepEqual(fake.status, [])
})

// j404 review I2: route D's session reopens only as its launch terminal; its name on a Claude tab here is not its tab.
test('j433 review M3: a route D session (terminalTab) with a Claude tab of its name here keeps the refusal: no state, nothing brought forward', () => {
  const terminal = closedBoard()
  terminal.board.notRunning[0].terminalTab = true
  const v = ready(terminal)
  fake.tabs = [['weapons', CLAUDE_TAB]]
  v.say({ type: 'reopen', id: LOST })
  assert.equal(fake.execs.length, 0)
  assert.deepEqual(fake.ran, [])
  assert.deepEqual(fake.status, ['weapons is open in this window already.'])
})

// ---- j445: every claimed reopen ask either starts its session or says why (reopen.refused.json, j427) ---------------
const HOLD_SECONDS = REOPEN_HOLD_MS / 1000
const TAB_DID_NOT_START = `weapons had not started ${HOLD_SECONDS} s after its open: look at its tab.`
const TERMINAL_DID_NOT_START = `weapons had not started ${HOLD_SECONDS} s after its terminal opened: look at that terminal.`
const NO_ANSWER = { error: Object.assign(new Error('timed out'), { code: 'ETIMEDOUT' }), stdout: '' }
const terminalBoard = () => {
  const board = closedBoard()
  board.board.notRunning[0].terminalTab = true
  return board
}

test('j445: an ask whose id is no session id says why by the claim', () => {
  writeBoard(closedBoard())
  const text = writeReopen('not an id')
  fake.foldersChanged()
  assert.deepEqual(fake.execs, [])
  assert.deepEqual(withoutMoment(refusalOf()), { ...JSON.parse(text), refused: 'The ask names no session id: not opened.' })
})

test('j445: an asked reopen whose state check cannot start says why; the next ask checks again', () => {
  writeBoard(closedBoard())
  fake.throwOnce = true
  askReopen()
  assert.equal(withoutMoment(refusalOf()).refused, 'Could not check whether weapons is running: spawn EMFILE')
  assert.equal(boardView().reopening.has(LOST), false)
  askReopen()
  assert.equal(fake.execs.length, 2)
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
})

test('j445: a throw once state said not running says why, frees the lock and the hold', () => {
  writeBoard(closedBoard())
  boardView().openInTab = () => { throw new Error('no tab API') }
  askReopen()
  assert.equal(withoutMoment(refusalOf()).refused, 'Could not open weapons: no tab API')
  assert.equal(boardView().reopening.has(LOST), false)
  freeToOthers(LOST)
})

test('j445: the terminal route with no terminal opener says why and frees the lock', async () => {
  writeBoard(terminalBoard())
  boardView().reopenTerminal = null
  askReopen()
  await tick()
  assert.equal(withoutMoment(refusalOf()).refused, "Could not open weapons's terminal.")
  freeToOthers(LOST)
})

test('j445: an asked open still not running after the hold says why by the claim', async (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  writeBoard(closedBoard())
  askReopen()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
  mock.timers.tick(REOPEN_HOLD_MS - 1)
  assert.equal(fake.execs.length, 1)
  assert.equal(fs.existsSync(refusedFile()), false)
  mock.timers.tick(1)
  assert.deepEqual(fake.execs.map(([, args]) => args.slice(1)), [['state', LOST], ['state', LOST]])
  assert.equal(withoutMoment(refusalOf()).refused, TAB_DID_NOT_START)
})

test('j445: an asked open that started says nothing after the hold; a click is never checked again', async (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  const v = ready(closedBoard())
  fake.answers = [{ error: null, stdout: 'not running\n' }, { error: null, stdout: 'running\n' }]
  askReopen()
  await tick()
  mock.timers.tick(REOPEN_HOLD_MS)
  assert.equal(fake.execs.length, 2)
  assert.equal(fs.existsSync(refusedFile()), false)
  assert.deepEqual(fake.status, [])
  boardView().reopening.clear()
  v.say({ type: 'reopen', id: LOST })
  await tick()
  mock.timers.tick(REOPEN_HOLD_MS)
  assert.equal(fake.execs.length, 3)
  assert.deepEqual(fake.status, [])
})

test('j445: an asked open whose open never resolves says why after the hold', async (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  writeBoard(closedBoard())
  fake.openHold = true
  askReopen()
  await tick()
  mock.timers.tick(REOPEN_HOLD_MS)
  assert.equal(withoutMoment(refusalOf()).refused, TAB_DID_NOT_START)
  assert.equal(boardView().frontPending.has(LOST), false)
})

test('j445: an asked open that state cannot tell about after the hold says so', async (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  writeBoard(closedBoard())
  fake.answers = [{ error: null, stdout: 'not running\n' }, NO_ANSWER]
  askReopen()
  await tick()
  mock.timers.tick(REOPEN_HOLD_MS)
  assert.equal(fake.execs.length, 2)
  assert.equal(withoutMoment(refusalOf()).refused, 'Could not tell whether weapons started after its open.')
})

test('j445: an asked terminal reopen that made a terminal, still not running after the hold, says why', async (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  writeBoard(terminalBoard())
  boardView().reopenTerminal = async () => true
  askReopen()
  await tick()
  assert.equal(fs.existsSync(refusedFile()), false)
  mock.timers.tick(REOPEN_HOLD_MS)
  assert.equal(withoutMoment(refusalOf()).refused, TERMINAL_DID_NOT_START)
})

test('j445: no open command: an asked reopen resumed in a terminal, still not running after the hold, says why', async (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  await withClaudeCode('2.9.0', false)
  writeBoard(closedBoard())
  askReopen()
  await tick()
  assert.equal(fake.created.length, 1)
  assert.equal(fs.existsSync(refusedFile()), false)
  mock.timers.tick(REOPEN_HOLD_MS)
  assert.equal(withoutMoment(refusalOf()).refused, TERMINAL_DID_NOT_START)
})

test('j445: an asked revive that state cannot tell about after the hold says so by the claim', async (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  writeBoard(closedBoard())
  fake.tabs = [['weapons', CLAUDE_TAB]]
  fake.answers = [{ error: null, stdout: 'not running\n' }, NO_ANSWER]
  askReopen()
  await tick()
  assert.equal(fake.front, 'weapons')
  mock.timers.tick(REOPEN_HOLD_MS)
  assert.equal(fake.execs.length, 2)
  assert.equal(withoutMoment(refusalOf()).refused, "Could not tell whether weapons's restored tab started.")
  assert.equal(boardView().reopening.has(LOST), false)
})

test('j445: the window stopping during an asked revive wait says why by the claim; no state after', async (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  writeBoard(closedBoard())
  fake.tabs = [['weapons', CLAUDE_TAB]]
  askReopen()
  await tick()
  assert.equal(fake.front, 'weapons')
  assert.equal(fs.existsSync(refusedFile()), false)
  for (const s of context.subscriptions) s.dispose()
  context = { subscriptions: [] }
  assert.equal(withoutMoment(refusalOf()).refused, 'This window closed before it could check that weapons started.')
  mock.timers.tick(REOPEN_HOLD_MS)
  assert.equal(fake.execs.length, 1)
})

test('j445: an asked revive whose bringing forward never resolves, not running after the hold, says why, lock freed', async (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  writeBoard(closedBoard())
  fake.tabs = [['weapons', CLAUDE_TAB]]
  fake.focusHangs = true
  askReopen()
  await tick()
  assert.equal(fs.existsSync(refusedFile()), false)
  mock.timers.tick(REOPEN_HOLD_MS)
  assert.equal(withoutMoment(refusalOf()).refused, RESTORED_DID_NOT_START)
  assert.equal(boardView().reopening.has(LOST), false)
  assert.equal(boardView().frontPending.has(LOST), false)
  freeToOthers(LOST)
})

test('j445: an asked revive whose bringing forward never resolves, running after the hold or not told, frees frontPending', async (t) => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  for (const second of [{ error: null, stdout: 'running\n' }, NO_ANSWER]) {
    writeBoard(closedBoard())
    fake.tabs = [['weapons', CLAUDE_TAB]]
    fake.focusHangs = true
    fake.answers = [{ error: null, stdout: 'not running\n' }, second]
    askReopen()
    await tick()
    assert.equal(boardView().frontPending.has(LOST), true)
    mock.timers.tick(REOPEN_HOLD_MS)
    assert.equal(boardView().frontPending.has(LOST), false)
    assert.equal(boardView().reopening.has(LOST), false)
  }
})

// An automatic request belongs to the window holding that board, including while its state check is in flight.
function pendingAutomatic(action) {
  fake.hold = true
  if (action === 'reopen') {
    writeBoard(closedBoard())
    writeReopen(LOST)
  } else {
    writeBoard({ ...DATA, board: autoBoard() })
    fake.tabs = [['weapons', PANEL]]
    boardView().openedHere.add(LOST)
    fake.answer = answerAuto()
    writeClose(LOST)
  }
  fake.foldersChanged()
  return fake.held
}

function loseBoard(loss) {
  if (loss === 'disposed') {
    for (const s of context.subscriptions) s.dispose()
    context = { subscriptions: [] }
  } else if (loss === 'different owner') {
    fake.setting = path.join(root, 'other') // no event yet: recheck at the callback
  } else if (loss === 'same-path replacement') {
    fake.foldersChanged({ removed: [{ uri: uri(root) }], added: [{ uri: uri(root) }] })
  } else if (loss === 'session reassigned') {
    const view = boardView()
    view.forgetOpened(LOST, dashboard())
    view.recordOpened(LOST, dashboard(), Date.now())
  } else {
    fake.roots = []
    fake.foldersChanged()
    assert.equal(boardView().locateHeld(), null)
    if (loss === 'reattached') {
      fake.roots = [root]
      fake.foldersChanged()
    }
  }
}

for (const loss of ['disposed', 'folder removed', 'reattached', 'same-path replacement', 'different owner', 'session reassigned']) {
  for (const action of ['reopen', 'close']) {
    test('automatic ' + action + ' ignores a delayed reply after ' + loss, async t => {
      mockTimeouts()
      t.after(() => mock.timers.reset())
      const view = boardView()
      const reply = pendingAutomatic(action)
      assert.equal(fake.execs.length, 1)
      assert.equal(fake.execs[0][1][1], action === 'reopen' ? 'state' : 'board')
      loseBoard(loss)
      assert.deepEqual([fake.ran, fake.closed], [[], []])
      reply()
      await tick()
      assert.deepEqual([fake.ran, fake.closed, fake.created], [[], [], []])
      assert.equal(view.reopening.has(LOST) || view.closing.has(LOST), false)
    })
  }

  test('automatic terminal close ignores a delayed reply after ' + loss, async () => {
    const state = context.workspaceState
    writeBoard({ ...DATA, board: autoBoard() })
    const opened = restoredLaunch(WEAPONS_TERMINAL, 5150, LOST)
    fake.terminals.push(opened)
    await mapBoth()
    fake.answer = answerBoth()
    fake.hold = true
    writeClose(LOST)
    fake.foldersChanged()
    await settleOpened()
    assert.equal(fake.execs.length, 1)
    const reply = fake.held
    loseBoard(loss)
    reply()
    await settleOpened()
    assert.equal(opened.disposed, 0)
    assert.equal(state.get(OPENED_TERMINALS)[5150].id, LOST)
  })
}

for (const action of ['reopen', 'close']) {
  test('automatic ' + action + ' releases its own check only across reattachment', async t => {
    mockTimeouts()
    t.after(() => mock.timers.reset())
    const view = boardView()
    const previous = pendingAutomatic(action)
    loseBoard('reattached')
    const current = pendingAutomatic(action)
    assert.notEqual(current, previous)
    previous()
    assert.equal(view.reopening.has(LOST) || view.closing.has(LOST), true)
    assert.deepEqual([fake.ran, fake.closed], [[], []])
    current()
    await tick()
    assert.deepEqual(fake.closed, action === 'close' ? ['weapons'] : [])
    assert.deepEqual(fake.ran, action === 'reopen' ? [['claude-vscode.editor.open', LOST]] : [])
  })
}

test('automatic reopen retry for incomplete board data expires on reattachment', t => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  writeBoard('partial')
  askReopen()
  writeBoard(closedBoard())
  loseBoard('reattached')
  mock.timers.tick(1000)
  assert.deepEqual([fake.ran, fake.execs], [[], []])
})

test('automatic tab already dispatched cannot grant ownership to a reattached board', async t => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  writeBoard(closedBoard())
  fake.openHold = true
  askReopen()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
  loseBoard('reattached')
  fake.openHeld()
  await tick()
  assert.equal(boardView().openedHere.has(LOST), false)
  assert.equal(boardView().frontPending.has(LOST), false)
  assert.equal(fs.existsSync(openedFile()), false)
})

test('automatic terminal close cannot claim an old request during a workspace change', async () => {
  writeBoard({ ...DATA, board: autoBoard() })
  fake.terminals.push(restoredLaunch(WEAPONS_TERMINAL, 5150, LOST))
  await mapBoth()
  writeClose(LOST)
  fake.foldersChanged()
  loseBoard('folder removed')
  await settleOpened()
  assert.equal(fs.existsSync(closeFile()), true)
  assert.deepEqual(fake.execs, [])
})

test('automatic terminal awaiting a PID cannot grant ownership to a reattached board', async t => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  fake.pid = 5150
  writeBoard(terminalBoard())
  askReopen()
  assert.equal(fake.created.length, 1)
  loseBoard('reattached')
  await settleOpened()
  assert.equal(boardView().openedHere.has(LOST), false)
  assert.equal(context.workspaceState.get(OPENED_TERMINALS)?.[5150], undefined)
  assert.equal(fs.existsSync(openedFile()), false)
})

test('automatic close settling after reassignment keeps the new ownership', async () => {
  writeBoard({ ...DATA, board: autoBoard() })
  fake.tabs = [['weapons', PANEL]]
  boardView().openedHere.add(LOST)
  fake.answer = answerAuto()
  writeClose(LOST)
  fake.foldersChanged()
  assert.deepEqual(fake.closed, ['weapons'])
  loseBoard('session reassigned')
  await tick()
  assert.equal(boardView().openedHere.has(LOST), true)
  assert.ok(JSON.parse(fs.readFileSync(openedFile(), 'utf8'))[LOST])
})

test('automatic reopen retains a configured board with a trailing separator', async () => {
  writeBoard(closedBoard())
  fake.setting = dashboard() + path.sep
  askReopen()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
})

test('delayed automatic reopen retains a valid owner', async t => {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  const reply = pendingAutomatic('reopen')
  assert.deepEqual(fake.ran, [])
  fake.foldersChanged() // same owner: refreshing the watchers must not lose a valid reply
  reply()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
})

for (const focused of [false, true]) {
  test('delayed automatic close checks foreground at reply ' + focused, async () => {
    const reply = pendingAutomatic('close')
    assert.deepEqual(fake.closed, [])
    fake.front = 'weapons'
    fake.focused = focused
    reply()
    await tick()
    assert.deepEqual(fake.closed, focused ? [] : ['weapons'])
  })
}

// The coordinator can claim the same id again before an earlier start check or editor promise settles.
const newerClaim = () => fs.writeFileSync(claimedFile(), JSON.stringify({ id: LOST, at: ASKED_AT }))
function holdStart(t, board = closedBoard()) {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  writeBoard(board)
}

for (const loss of ['reattached', 'session reassigned', 'new claim']) {
  for (const during of ['timer', 'reply']) {
    test('start lifetime: ' + loss + ' during ' + during + ' ends the old check', async t => {
      holdStart(t)
      askReopen()
      await tick()
      if (during === 'reply') {
        fake.hold = true
        mock.timers.tick(REOPEN_HOLD_MS)
        assert.equal(fake.execs.length, 2)
      }
      if (loss === 'new claim') newerClaim()
      else loseBoard(loss)
      if (during === 'timer') mock.timers.tick(REOPEN_HOLD_MS)
      else fake.held()
      assert.equal(fake.execs.length, during === 'timer' ? 1 : 2)
      assert.equal(fs.existsSync(refusedFile()), false)
      assert.deepEqual(fake.status, [])
    })
  }
}

for (const replaced of [true, false]) {
  test('start lifetime: shutdown with state outstanding and replacement ' + replaced, async t => {
    holdStart(t)
    askReopen()
    await tick()
    fake.hold = true
    mock.timers.tick(REOPEN_HOLD_MS)
    assert.equal(fake.execs.length, 2)
    if (replaced) newerClaim()
    loseBoard('disposed')
    fake.held()
    assert.deepEqual(fake.status, [])
    if (replaced) assert.equal(fs.existsSync(refusedFile()), false)
    else assert.equal(refusalOf().refused, 'This window closed before it could check that weapons started.')
  })
}

for (const route of ['tab', 'terminal', 'revive']) {
  test('start lifetime: a late ' + route + ' failure cannot affect a replacement open', async t => {
    holdStart(t, route === 'terminal' ? terminalBoard() : closedBoard())
    const view = boardView()
    let fail
    if (route === 'terminal') view.reopenTerminal = () => new Promise(r => { fail = () => r(false) })
    if (route === 'tab') fake.openHold = true
    if (route === 'revive') {
      fake.tabs = [['weapons', PANEL]]
      fake.commandHook = () => { throw Error('old focus') }
    }
    askReopen()
    if (route === 'tab') fail = fake.rejectOpen.bind(null, Error('old tab'))
    const rejectOld = fail
    // A fresh claim after a timeout (the mock setTimeout clock does not advance Date.now()).
    if (route !== 'revive') {
      mock.timers.tick(REOPEN_HOLD_MS)
      assert.equal(fs.existsSync(refusedFile()), true)
      fs.rmSync(refusedFile())
    }
    view.reopening.clear()
    fake.commandHook = null
    fake.tabs = []
    fake.openHold = true
    writeBoard(closedBoard())
    writeReopen(LOST, new Date(Date.now() + 1000).toISOString())
    fake.foldersChanged()
    assert.equal(view.frontPending.has(LOST), true)
    const hold = view.reopening.get(LOST)
    assert.ok(hold && hold !== Infinity)
    rejectOld?.()
    await tick()
    assert.equal(fs.existsSync(refusedFile()), false)
    assert.equal(view.frontPending.has(LOST), true)
    assert.equal(view.reopening.get(LOST), hold)
    fake.openHeld()
    await tick()
    assert.equal(view.openedHere.has(LOST), true)
  })
}

test('start lifetime: a held initial state reply cannot act on a newer same-id claim', async t => {
  holdStart(t)
  const reply = pendingAutomatic('reopen')
  newerClaim()
  reply()
  await tick()
  assert.deepEqual(fake.ran, [])
  assert.equal(boardView().reopening.has(LOST), false)
})

for (const detach of [false, true]) {
  test('start lifetime: restoration rechecks before activating the tab, detach ' + detach, async t => {
    holdStart(t)
    fake.tabs = [['weapons', PANEL]]
    fake.commandHook = () => { if (detach) loseBoard('reattached') }
    askReopen()
    fake.commandHook = null
    await tick()
    const expected = [['workbench.action.focusFirstEditorGroup']]
    if (!detach) expected.push(['workbench.action.openEditorAtIndex', 0])
    assert.deepEqual(fake.ran, expected)
    assert.equal(fs.existsSync(refusedFile()), false)
  })
}

test('start lifetime: timed out tab resolving during the retry cannot clear the new state check', async t => {
  holdStart(t)
  const view = boardView()
  fake.openHold = true
  askReopen()
  const first = fake.openHeld
  mock.timers.tick(REOPEN_HOLD_MS)
  assert.equal(refusalOf().refused, TAB_DID_NOT_START)
  view.reopening.set(LOST, Date.now() - 1)
  fake.openHold = false
  fake.hold = true
  writeReopen(LOST, new Date(Date.now() + 1000).toISOString())
  fake.foldersChanged()
  first()
  await tick()
  assert.equal(view.openedHere.has(LOST), false)
  assert.equal(view.reopening.get(LOST), Infinity)
  fake.held()
  await tick()
  assert.equal(fake.ran.length, 2)
  assert.equal(view.openedHere.has(LOST), true)
})

for (const fallback of [false, true]) {
  test('start lifetime: a delayed PID cannot take a replacement close, fallback ' + fallback, async () => {
    writeBoard({ ...DATA, board: autoBoard() })
    const opened = restoredLaunch(WEAPONS_TERMINAL, 5150, LOST)
    if (!fallback) fake.terminals.push(opened)
    fake.tabs = [['weapons', PANEL]]
    boardView().openedHere.add(LOST)
    await mapBoth()
    fake.answer = answerBoth()
    writeClose(LOST)
    fake.foldersChanged()
    writeClose(SHIPS)
    await settleOpened()
    assert.equal(opened.disposed, 0)
    assert.deepEqual([fake.closed, fake.execs], [[], []])
    assert.equal(JSON.parse(fs.readFileSync(closeFile(), 'utf8')).id, SHIPS)
  })
}

for (const newer of [false, true]) {
  test('start lifetime: replacement during close rename stays deliverable, newer request ' + newer, async () => {
    fake.answer = answerBoth()
    writeBoard({ ...DATA, board: JSON.parse(fake.answer.stdout) })
    fake.tabs = [['weapons', PANEL], ['guns', PANEL]]
    boardView().openedHere.add(LOST)
    writeClose(LOST)
    const files = fs.readdirSync(dashboard()).sort()
    const rename = fs.renameSync
    let expected
    try {
      fs.renameSync = (from, to) => {
        if (from !== closeFile()) return rename(from, to)
        writeClose(GUNS)
        expected = fs.readFileSync(from, 'utf8')
        rename(from, to)
        if (newer) {
          writeClose(SHIPS)
          expected = fs.readFileSync(from, 'utf8')
        }
      }
      fake.foldersChanged()
    } finally {
      fs.renameSync = rename
    }
    await tick()
    assert.deepEqual([fake.closed, fake.execs], [[], []])
    assert.equal(fs.readFileSync(closeFile(), 'utf8'), expected)
    assert.deepEqual(fs.readdirSync(dashboard()).sort(), files)
    if (!newer) {
      const other = otherWindow()
      try {
        other.view.openedHere.add(GUNS)
        other.changed()
        await tick()
        assert.deepEqual(fake.closed, ['guns'])
        assert.equal(fs.readFileSync(closeClaimedFile(), 'utf8'), expected)
        assert.equal(fs.existsSync(closeFile()), false)
      } finally {
        other.dispose()
      }
    }
  })
}

test('start lifetime: a change of drive-letter case retains a pending close on Windows', { skip: process.platform !== 'win32' }, async () => {
  const reply = pendingAutomatic('close')
  const drive = root[0]
  fake.setting = (drive === drive.toUpperCase() ? drive.toLowerCase() : drive.toUpperCase()) + dashboard().slice(1)
  boardView().automaticFolder()
  assert.equal(boardView().openedHere.has(LOST), true)
  reply()
  await tick()
  assert.deepEqual(fake.closed, ['weapons'])
})

test('start lifetime: focus restoration stops between group and tab commands', async t => {
  holdStart(t)
  fake.tabs = [['notes', NOTES, 1], ['plan', NOTES, 2]]
  fake.front = 'notes'
  fake.openShows = 'weapons'
  fake.openColumn = 2
  askReopen()
  await tick()
  fake.commandHook = () => { loseBoard('reattached') }
  showOpened()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST], ['workbench.action.focusFirstEditorGroup']])
})

test('start lifetime: a second claimed ask during a state check retains its own busy refusal', async t => {
  holdStart(t)
  const reply = pendingAutomatic('reopen')
  const at = new Date(Date.now() + 1000).toISOString()
  writeReopen(LOST, at)
  fake.foldersChanged()
  assert.equal(fake.execs.length, 1)
  assert.equal(refusalOf().at, at)
  reply()
  await tick()
  assert.deepEqual(fake.ran, [])
  assert.equal(refusalOf().at, at)
})

test('start lifetime: a delayed refusal write cannot replace a newer refusal', t => {
  holdStart(t)
  fake.tabs = TWO_TABS
  const rename = fs.renameSync
  try {
    fs.renameSync = (from, to) => {
      if (to === refusedFile()) throw Object.assign(Error('in use'), { code: 'EPERM' })
      return rename(from, to)
    }
    askReopen()
  } finally {
    fs.renameSync = rename
  }
  assert.equal(fs.existsSync(refusedFile()), false)
  const at = new Date(Date.now() + 1000).toISOString()
  writeReopen(LOST, at)
  fake.foldersChanged()
  assert.equal(refusalOf().at, at)
  mock.timers.tick(250)
  assert.equal(refusalOf().at, at)
})

test('start lifetime: terminal PID failure after detach stays silent', async t => {
  holdStart(t, terminalBoard())
  askReopen()
  assert.equal(fake.created.length, 1)
  loseBoard('reattached')
  await settleOpened()
  assert.equal(fs.existsSync(refusedFile()), false)
  assert.deepEqual(fake.status, [])
})

test('start lifetime: an unresolved open cannot regain ownership after a failed start check', async t => {
  holdStart(t)
  fake.openHold = true
  askReopen()
  mock.timers.tick(REOPEN_HOLD_MS)
  assert.equal(refusalOf().refused, TAB_DID_NOT_START)
  fake.openHeld()
  await tick()
  assert.equal(boardView().openedHere.has(LOST), false)
  assert.equal(fs.existsSync(openedFile()), false)
})

for (const change of ['none', 'group', 'gone', 'moved', 'reordered', 'ambiguous', 'timeout', 'disposed', 'detached']) {
  test('focus lifetime: after selecting the original group, ' + change, async t => {
    holdStart(t)
    fake.tabs = [['notes', NOTES, 1], ['replacement', PANEL, 1], ['other', PANEL, 3]]
    fake.front = 'notes'
    fake.openShows = 'weapons'
    fake.openColumn = 2
    askReopen()
    await tick()
    const execute = vscode.commands.executeCommand
    let finish
    try {
      vscode.commands.executeCommand = (...args) => {
        const result = execute(...args)
        if (args[0] === 'workbench.action.focusFirstEditorGroup') return new Promise(resolve => { finish = resolve })
        return result
      }
      showOpened()
      assert.equal(fake.frontColumn, 1)
      if (change === 'group') { fake.frontColumn = 3; fake.front = 'other' }
      if (change === 'gone') fake.tabs.shift()
      if (change === 'moved') fake.tabs[0][2] = 3
      if (change === 'reordered') fake.tabs.unshift(['inserted', PANEL, 1])
      if (change === 'ambiguous') fake.tabs.push(['notes', NOTES, 1])
      if (change === 'timeout') mock.timers.tick(5000)
      if (change === 'disposed') loseBoard('disposed')
      if (change === 'detached') loseBoard('reattached')
      finish()
      await tick()
    } finally {
      vscode.commands.executeCommand = execute
    }
    const expected = [['claude-vscode.editor.open', LOST], ['workbench.action.focusFirstEditorGroup']]
    if (change === 'none' || change === 'reordered') expected.push(['workbench.action.openEditorAtIndex', change === 'none' ? 0 : 1])
    assert.deepEqual(fake.ran, expected)
  })
}

test('focus lifetime: leaving the covered group prevents a later focus command', async t => {
  holdStart(t)
  fake.tabs = [['notes', NOTES, 1], ['plan', NOTES, 2], ['other', PANEL, 3]]
  fake.front = 'notes'
  fake.groupFront = { 2: 'plan' }
  fake.openShows = 'weapons'
  fake.openColumn = 2
  askReopen()
  await tick()
  fake.commandHook = () => { fake.frontColumn = 3; fake.front = 'other' }
  showOpened()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST], ['workbench.action.openEditorAtIndex', 0]])
})

test('focus lifetime: losing one of two indistinguishable originals cannot select its twin', async t => {
  holdStart(t)
  fake.tabs = [['notes', NOTES], ['notes', NOTES]]
  fake.front = 'notes'
  fake.openShows = 'weapons'
  askReopen()
  fake.tabs.shift()
  showOpened()
  await tick()
  assert.deepEqual(fake.ran, [['claude-vscode.editor.open', LOST]])
})

// Model one folder event per recovery write, without depending on the OS watcher event rate.
function lockedClose(t, failures, expired = false, terminals = { holds: () => false }) {
  mockTimeouts()
  t.after(() => mock.timers.reset())
  const { CloseAsks } = require('../asks.js')
  const view = boardView()
  writeBoard({ ...DATA, board: autoBoard() })
  view.openedHere.add(LOST)
  fake.tabs = [['weapons', PANEL]]
  fake.answer = answerAuto()
  writeClose(LOST, new Date(Date.now() - (expired ? 60_000 : 0)).toISOString())
  const text = fs.readFileSync(closeFile(), 'utf8')
  const counts = { attempts: 0, restores: 0, wakes: 0 }
  let notify
  t.mock.method(fs, 'watch', (_dir, callback) => {
    notify = () => callback('rename', 'close.json')
    return { on() {}, close() {} }
  })
  const rename = fs.renameSync
  t.mock.method(fs, 'renameSync', (from, to) => {
    if (to === closeClaimedFile() && ++counts.attempts <= failures) {
      throw Object.assign(Error('locked'), { code: 'EPERM' })
    }
    return rename(from, to)
  })
  const write = fs.writeFileSync
  t.mock.method(fs, 'writeFileSync', (file, data, options) => {
    write(file, data, options)
    if (file === closeFile() && options?.flag === 'wx') {
      counts.restores++
      counts.wakes++
    }
  })
  const closes = new CloseAsks(() => view.automaticFolder(), view, terminals)
  t.after(() => closes.stop())
  closes.start()
  const deliver = () => {
    for (let i = 0; i < 8 && counts.wakes; i++) {
      counts.wakes--
      notify()
    }
  }
  return { counts, text, deliver, notify: () => notify(), closes }
}

test('close publication: expired request cannot wake itself indefinitely on a locked destination', t => {
  const { counts, text, deliver, notify } = lockedClose(t, Infinity, true)
  deliver()
  assert.deepEqual(counts, { attempts: 1, restores: 1, wakes: 0 })
  mock.timers.tick(500)
  deliver()
  for (let i = 0; i < 8; i++) notify()
  mock.timers.tick(5000)
  assert.deepEqual(counts, { attempts: 2, restores: 2, wakes: 0 })
  assert.equal(fs.readFileSync(closeFile(), 'utf8'), text)
  assert.deepEqual([fake.closed, fake.execs, fake.status], [[], [], []])
  assert.deepEqual(fs.readdirSync(dashboard()).filter(f => f.endsWith('.tmp')), [])
})

test('close publication: one transient failure recovers once after a delay', async t => {
  const { counts, text, deliver } = lockedClose(t, 1)
  deliver()
  mock.timers.tick(499)
  assert.deepEqual([counts.attempts, fake.closed], [1, []])
  mock.timers.tick(1)
  await tick()
  assert.deepEqual(counts, { attempts: 2, restores: 1, wakes: 0 })
  assert.equal(fs.readFileSync(closeClaimedFile(), 'utf8'), text)
  assert.deepEqual(fake.closed, ['weapons'])
  assert.equal(fake.execs.length, 1)
})

test('close publication: new timestamp for the same id proceeds immediately', async t => {
  const { counts, deliver, notify } = lockedClose(t, 1, true)
  writeClose(LOST)
  const next = fs.readFileSync(closeFile(), 'utf8')
  notify()
  assert.deepEqual(fake.closed, ['weapons'])
  deliver()
  mock.timers.tick(500)
  await tick()
  assert.equal(fs.readFileSync(closeClaimedFile(), 'utf8'), next)
  assert.equal(counts.attempts, 2)
  assert.equal(fake.execs.length, 1)
})

test('close publication: watcher restart keeps the bound, reacquired board can take the file again', async t => {
  const { counts, deliver, closes } = lockedClose(t, 2)
  closes.start()
  deliver()
  assert.equal(counts.attempts, 1)
  mock.timers.tick(500)
  deliver()
  closes.start()
  assert.equal(counts.attempts, 2)
  assert.deepEqual(fake.closed, [])
  fake.roots = []
  closes.start()
  fake.roots = [root]
  boardView().openedHere.add(LOST)
  closes.start()
  await tick()
  assert.equal(counts.attempts, 3)
  assert.deepEqual(fake.closed, ['weapons'])
  assert.equal(fake.execs.length, 1)
})

test('close publication: overlapping PID callbacks cannot multiply the retry', t => {
  const pending = []
  const { counts, deliver, notify } = lockedClose(t, Infinity, false, {
    holds: () => true,
    closeAsked: async (_text, _id, _folder, claim) => { pending.push(claim); return true },
  })
  notify()
  assert.equal(pending.length, 2)
  assert.equal(pending.shift()(), false)
  assert.equal(pending.shift()(), false)
  assert.equal(counts.attempts, 1)
  deliver()
  notify()
  assert.equal(pending.length, 0)
  mock.timers.tick(500)
  notify()
  assert.equal(pending.length, 1)
  assert.equal(pending[0](), false)
  deliver()
  mock.timers.tick(5000)
  assert.equal(pending.length, 1)
  assert.deepEqual(counts, { attempts: 2, restores: 2, wakes: 0 })
})

for (const change of ['disposed', 'folder removed', 'session reassigned', 'replacement']) {
  test('close publication: delayed retry refuses ' + change, t => {
    const { counts, text } = lockedClose(t, 1)
    if (change === 'replacement') writeClose(LOST, new Date(Date.now() + 1000).toISOString())
    else loseBoard(change)
    const before = fs.readFileSync(closeFile(), 'utf8')
    assert.equal(before === text, change !== 'replacement')
    mock.timers.tick(5000)
    assert.equal(counts.attempts, 1)
    assert.equal(fs.readFileSync(closeFile(), 'utf8'), before)
    assert.deepEqual([fake.execs, fake.closed], [[], []])
  })
}

test('close publication: an old-style claim temp file a stopped window left is restored or removed once its file times pass the hold', t => {
  const { CloseAsks, CLOSE_TEMP_HOLD_MS } = require('../asks.js')
  writeBoard({ ...DATA, board: autoBoard() })
  const folder = dashboard()
  const temp = n => path.join(folder, '.close-00000000-0000-4000-8000-00000000000' + n + '.tmp')
  let now = Date.now()
  const closes = new CloseAsks(() => folder, boardView(), { holds: () => false }, () => now)
  t.after(() => closes.stop())
  fs.writeFileSync(temp(1), 'first ask')
  closes.start()
  assert.equal(fs.readFileSync(temp(1), 'utf8'), 'first ask') // fresh: a claim may be under way
  assert.equal(fs.existsSync(closeFile()), false)
  now = Date.now() + CLOSE_TEMP_HOLD_MS + 60_000
  closes.start()
  assert.equal(fs.readFileSync(closeFile(), 'utf8'), 'first ask') // no ask waiting: put back
  fs.writeFileSync(temp(2), 'older ask')
  closes.start()
  assert.equal(fs.readFileSync(closeFile(), 'utf8'), 'first ask') // an ask waiting: the old one removed
  assert.deepEqual(fs.readdirSync(folder).filter(f => f.endsWith('.tmp')), [])
})

test('close publication: a claim temp file carries its claim time, and the sweep ages it by that name', t => {
  const { CloseAsks, CLOSE_TEMP_HOLD_MS } = require('../asks.js')
  writeBoard({ ...DATA, board: autoBoard() })
  const folder = dashboard()
  let now = Date.now()
  const closes = new CloseAsks(() => folder, boardView(), { holds: () => false }, () => now)
  t.after(() => closes.stop())
  const renamed = []
  const rename = fs.renameSync
  t.mock.method(fs, 'renameSync', (from, to) => { renamed.push(path.basename(to)); return rename(from, to) })
  writeClose(LOST)
  assert.equal(closes.claim(closeFile(), fs.readFileSync(closeFile(), 'utf8'), () => true), true)
  assert.match(renamed[0], new RegExp('^[.]close-' + now + '-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}[.]tmp$'))
  const temp = (at, n) => path.join(folder, '.close-' + at + '-00000000-0000-4000-8000-00000000000' + n + '.tmp')
  fs.writeFileSync(temp(now - CLOSE_TEMP_HOLD_MS - 1000, 1), 'named old')
  closes.start()
  assert.equal(fs.readFileSync(closeFile(), 'utf8'), 'named old') // its file times are fresh: the name decides
  fs.unlinkSync(closeFile())
  now += CLOSE_TEMP_HOLD_MS + 60_000
  fs.writeFileSync(temp(now - 1000, 2), 'named recent')
  closes.start()
  assert.equal(fs.readFileSync(temp(now - 1000, 2), 'utf8'), 'named recent') // its file times are past the hold: the name decides
  assert.equal(fs.existsSync(closeFile()), false)
})

test('close publication: the sweep never reads a claim temp file past the size cap; it is deleted, not restored', t => {
  const { CloseAsks, CLOSE_TEMP_HOLD_MS, CLOSE_TEMP_MAX_BYTES } = require('../asks.js')
  assert(Number.isSafeInteger(CLOSE_TEMP_MAX_BYTES) && CLOSE_TEMP_MAX_BYTES <= 64 * 1024)
  writeBoard({ ...DATA, board: autoBoard() })
  const folder = dashboard()
  const now = Date.now() + CLOSE_TEMP_HOLD_MS + 60_000
  const closes = new CloseAsks(() => folder, boardView(), { holds: () => false }, () => now)
  t.after(() => closes.stop())
  const big = path.join(folder, '.close-00000000-0000-4000-8000-000000000009.tmp')
  fs.writeFileSync(big, Buffer.alloc(CLOSE_TEMP_MAX_BYTES + 1, 0x61), { flag: 'wx' })
  const read = []
  const readFile = fs.readFileSync
  t.mock.method(fs, 'readFileSync', (file, ...rest) => { read.push(file); return readFile(file, ...rest) })
  closes.start()
  assert.equal(read.includes(big), false)
  assert.equal(fs.existsSync(big), false)
  assert.equal(fs.existsSync(closeFile()), false)
})
