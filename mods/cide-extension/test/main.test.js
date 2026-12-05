// main.js, the package's one entry, against stand-ins for `vscode`, the board (extension.js) and the look (look.js):
// the board where it can run, then the look; as UI in a remote window the look only, and the board's view hidden.
'use strict'

const { test, beforeEach } = require('node:test')
const assert = require('node:assert/strict')
const Module = require('node:module')

const UI = 1 // vscode.ExtensionKind.UI
const WORKSPACE = 2 // vscode.ExtensionKind.Workspace
const fake = { remoteName: undefined }
const calls = []
const contextKeys = []
const vscode = {
  env: { get remoteName() { return fake.remoteName } },
  commands: { executeCommand: (...args) => { contextKeys.push(args); return Promise.resolve() } },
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
stub('../extension.js', { activate: () => { calls.push('board') }, deactivate() {} })
stub('../look.js', { activate: () => { calls.push('look'); return Promise.resolve() }, deactivate() {} })
const main = require('../main.js')

beforeEach(() => {
  fake.remoteName = undefined
  calls.length = 0
  contextKeys.length = 0
})

test('the board runs in a local window and on the remote host, never as UI in a remote window', () => {
  assert.equal(main.boardRunsHere(UI, undefined), true) // local window: UI, no remote
  assert.equal(main.boardRunsHere(WORKSPACE, 'ssh-remote'), true) // runs on the remote host
  assert.equal(main.boardRunsHere(UI, 'ssh-remote'), false) // remote host lacks CIDE: runs here as UI
  assert.equal(main.boardRunsHere(undefined, 'wsl'), true) // kind unknown: as before
})

test('a local window starts the board, then the look', async () => {
  await main.activate({ extension: { extensionKind: UI }, subscriptions: [] })
  assert.deepEqual(calls, ['board', 'look'])
  assert.deepEqual(contextKeys, [])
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
  assert.deepEqual(contextKeys, [['setContext', 'cide.boardElsewhere', true]])
})
