// main.js, the package's one entry, against stand-ins for `vscode`, the board (extension.js) and the look (look.js):
// the board where it can run, then the look; as UI in a remote window the look only, and the board's view hidden.
'use strict'

const { test, beforeEach } = require('node:test')
const assert = require('node:assert/strict')
const Module = require('node:module')

const UI = 1 // vscode.ExtensionKind.UI
const WORKSPACE = 2 // vscode.ExtensionKind.Workspace
const fake = { remoteName: undefined, installed: [], boardThrows: false }
const calls = []
const contextKeys = []
const vscode = {
  env: { get remoteName() { return fake.remoteName } },
  commands: { executeCommand: (...args) => { contextKeys.push(args); return Promise.resolve() } },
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
