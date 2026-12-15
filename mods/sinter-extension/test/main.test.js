// main.js, the package's one entry, against stand-ins for `vscode`, the board (extension.js) and the look (look.js):
// the board where it can run, then the look; as UI in a remote window the look only, and the board's view hidden.
'use strict'

const { test, beforeEach } = require('node:test')
const assert = require('node:assert/strict')
const Module = require('node:module')

const UI = 1 // vscode.ExtensionKind.UI
const WORKSPACE = 2 // vscode.ExtensionKind.Workspace
const fake = { remoteName: undefined, installed: [], boardThrows: false, refuse: null, throws: null }
const calls = []
const contextKeys = []
const registered = new Map() // j528: the view place commands main registers
const statuses = []
const serializers = new Map() // j528: restored board tabs where the board does not run
const vscode = {
  env: { get remoteName() { return fake.remoteName } },
  commands: {
    executeCommand: (...args) => {
      contextKeys.push(args)
      if (args[0] === fake.throws) throw new Error('no such command')
      return args[0] === fake.refuse ? Promise.reject(new Error('refused')) : Promise.resolve()
    },
    registerCommand: (id, run) => { registered.set(id, run); return { dispose() {} } },
  },
  window: {
    setStatusBarMessage: text => { statuses.push(text); return { dispose() {} } },
    registerWebviewPanelSerializer: (viewType, serializer) => { serializers.set(viewType, serializer); return { dispose() {} } },
  },
  extensions: { getExtension: (id) => (fake.installed.includes(id) ? { id } : undefined) },
}
const resolve = Module._resolveFilename
Module._resolveFilename = function (request, ...rest) {
  return request === 'vscode' ? 'vscode' : resolve.call(this, request, ...rest)
}
require.cache.vscode = { id: 'vscode', filename: 'vscode', loaded: true, exports: vscode }
const stub = (file, exports) => {
  const filename = require.resolve(file)
  require.cache[filename] = { id: filename, filename, loaded: true, exports }
}
const openChat = () => true // the board's chat opener: handed to the workspace as is
stub('../extension.js', {
  activate: () => {
    calls.push('board')
    if (fake.boardThrows) throw new Error('board failed')
    return openChat
  },
  deactivate() {},
})
stub('../look.js', { activate: () => { calls.push('look'); return Promise.resolve() }, deactivate() {} })
const sessions = []
stub('../workspace.js', { activate: (v, context, opener) => sessions.push({v, context, opener}) })
const main = require('../main.js')

beforeEach(() => {
  fake.remoteName = undefined
  fake.installed = []
  fake.boardThrows = false
  fake.refuse = null
  fake.throws = null
  registered.clear()
  serializers.clear()
  statuses.length = 0
  calls.length = 0
  contextKeys.length = 0
  sessions.length = 0
})

test('the board runs in a local window and on the remote host, never as UI in a remote window', () => {
  assert.equal(main.boardRunsHere(UI, undefined), true) // local window: UI, no remote
  assert.equal(main.boardRunsHere(WORKSPACE, 'ssh-remote'), true) // runs on the remote host
  assert.equal(main.boardRunsHere(UI, 'ssh-remote'), false) // remote host lacks Sinter: runs here as UI
  assert.equal(main.boardRunsHere(undefined, 'wsl'), true) // kind unknown: as before
})

test('a local window starts the board, then the look', async () => {
  await main.activate({ extension: { extensionKind: UI }, subscriptions: [] })
  assert.deepEqual(calls, ['board', 'look'])
  assert.equal(sessions.length, 1)
  assert.equal(sessions[0].v, vscode)
  assert.equal(sessions[0].opener, openChat)
  assert.deepEqual(contextKeys, [])
})

test('no board here: the workspace gets no chat opener', async () => {
  fake.remoteName = 'ssh-remote'
  await main.activate({ extension: { extensionKind: UI }, subscriptions: [] })
  fake.remoteName = undefined
  fake.installed = ['cide.claude-board']
  await main.activate({ extension: { extensionKind: UI }, subscriptions: [] })
  fake.installed = []
  fake.boardThrows = true
  const error = console.error
  console.error = () => {}
  try {
    await main.activate({ extension: { extensionKind: UI }, subscriptions: [] })
  } finally {
    console.error = error
  }
  assert.deepEqual(sessions.map(s => s.opener), [undefined, undefined, undefined])
})

test('on the remote host: the board, then the look', async () => {
  fake.remoteName = 'ssh-remote'
  await main.activate({ extension: { extensionKind: WORKSPACE }, subscriptions: [] })
  assert.deepEqual(calls, ['board', 'look'])
  assert.deepEqual(contextKeys, [])
})

test('as UI in a remote window: the look only, and the board view hidden', async () => {
  fake.remoteName = 'ssh-remote'
  await main.activate({ extension: { extensionKind: UI }, subscriptions: [] })
  assert.deepEqual(calls, ['look'])
  assert.deepEqual(contextKeys, [['setContext', 'sinter.boardElsewhere', true]])
})

test('the old cide.claude-board still present (no reload yet, or a remote host): no board, no context key, the look', async () => {
  fake.installed = ['cide.claude-board']
  await main.activate({ extension: { extensionKind: UI }, subscriptions: [] })
  assert.deepEqual(calls, ['look'])
  assert.deepEqual(contextKeys, [])
  fake.remoteName = 'ssh-remote'
  calls.length = 0
  await main.activate({ extension: { extensionKind: UI }, subscriptions: [] })
  assert.deepEqual(calls, ['look'])
  assert.deepEqual(contextKeys, [])
})

test('the board failing to start still runs the look', async () => {
  fake.boardThrows = true
  const logged = []
  const error = console.error
  console.error = (...args) => { logged.push(args) }
  try {
    await main.activate({ extension: { extensionKind: UI }, subscriptions: [] })
  } finally {
    console.error = error
  }
  assert.deepEqual(calls, ['board', 'look'])
  assert.equal(logged.length, 1)
})

// j528: VS Code's own move picker for the board and the chats list, and a reset of both places; even with no board here.
const MOVED = 'Sinter could not move that view here.'
const RESET = 'Sinter could not reset its view places.'
const local = () => main.activate({ extension: { extensionKind: UI }, subscriptions: [] })

test('the move and reset commands are registered, the board running here or not', async () => {
  fake.remoteName = 'ssh-remote'
  const context = { extension: { extensionKind: UI }, subscriptions: [] }
  await main.activate(context)
  assert.deepEqual([...registered.keys()].sort(), ['sinter.board.move', 'sinter.sessions.move', 'sinter.views.reset'])
  assert.ok(context.subscriptions.length >= 3)
})

test("a move focuses its view, then opens VS Code's move picker; reset puts both views back", async () => {
  await local()
  contextKeys.length = 0
  await registered.get('sinter.board.move')()
  await registered.get('sinter.sessions.move')()
  await registered.get('sinter.views.reset')()
  assert.deepEqual(contextKeys, [['claudeBoard.view.focus'], ['workbench.action.moveFocusedView', 'claudeBoard.view'],
    ['sinter.sessions.focus'], ['workbench.action.moveFocusedView', 'sinter.sessions'],
    ['claudeBoard.view.resetViewLocation'], ['sinter.sessions.resetViewLocation']])
  assert.deepEqual(statuses, [])
})

test('a refused move or reset: one status line, no throw; a refused focus opens no picker', async () => {
  await local()
  const cases = [
    ['sinter.board.move', 'workbench.action.moveFocusedView',
      [['claudeBoard.view.focus'], ['workbench.action.moveFocusedView', 'claudeBoard.view']], MOVED],
    ['sinter.sessions.move', 'sinter.sessions.focus', [['sinter.sessions.focus']], MOVED],
    ['sinter.views.reset', 'claudeBoard.view.resetViewLocation',
      [['claudeBoard.view.resetViewLocation'], ['sinter.sessions.resetViewLocation']], RESET],
  ]
  for (const [command, refused, ran, said] of cases) {
    for (const way of ['refuse', 'throws']) {
      fake.refuse = way === 'refuse' ? refused : null
      fake.throws = way === 'throws' ? refused : null
      contextKeys.length = 0
      statuses.length = 0
      await registered.get(command)()
      assert.deepEqual(contextKeys, ran, `${command} ${way}`)
      assert.deepEqual(statuses, [said], `${command} ${way}`)
    }
  }
})

test('no board here: a board tab restored after a reload is closed; with the board here, main leaves it to the board', async () => {
  const restore = async () => {
    let disposed = 0
    await serializers.get('sinter.board').deserializeWebviewPanel({ dispose: () => { disposed++ } }, undefined)
    return disposed
  }
  fake.remoteName = 'ssh-remote'
  await main.activate({ extension: { extensionKind: UI }, subscriptions: [] })
  assert.equal(await restore(), 1)
  serializers.clear()
  fake.remoteName = undefined
  fake.installed = ['cide.claude-board']
  await main.activate({ extension: { extensionKind: UI }, subscriptions: [] })
  assert.equal(await restore(), 1)
  serializers.clear()
  fake.installed = []
  await local()
  assert.equal(serializers.size, 0)
})
