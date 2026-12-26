// The one question about Claude Code's archiving of quiet chats: asked once, and the setting written only on the press.
const { test, beforeEach } = require('node:test')
const assert = require('node:assert/strict')
const { archiveQuestion, KEEP, LEAVE } = require('../archiveSetting.js')

const QUESTION = 'Claude Code archives a chat after 14 quiet days, also a role that is only paused. Keep them all in the list? ' +
  'Never archive turns this off in Claude Code, for all your projects.'
const DONE = "Done: Claude Code no longer archives quiet chats. To change it back, search for claudeCode.archiveInactiveSessions in VS Code's Settings."
const FAILED = "Could not change the setting. To do it yourself, search for claudeCode.archiveInactiveSessions in VS Code's Settings and choose Never."
const settle = () => new Promise(resolve => setImmediate(resolve))

let values, effective, failing, focused, board, told, asked, written, kept, windowStarted
beforeEach(() => {
  values = { key: 'claudeCode.archiveInactiveSessions', defaultValue: 14 }
  effective = undefined // what get() returns when no value above is it: a policy's
  failing = false
  focused = true
  board = true
  told = []
  asked = [] // {text, buttons, press}
  written = []
  kept = new Map()
  const host = {
    ConfigurationTarget: { Global: 1 },
    workspace: { getConfiguration: section => ({
      inspect: key => (section === 'claudeCode' && key === 'archiveInactiveSessions' ? values : undefined),
      get: () => effective ?? values?.globalValue ?? values?.defaultValue,
      update: async (...args) => { if (failing) throw new Error('read-only'); written.push([section, ...args]) },
    }) },
    window: {
      get state() { return { focused } },
      showInformationMessage: (text, ...buttons) => {
        if (!buttons.length) { told.push(text); return Promise.resolve() }
        return new Promise(press => asked.push({ text, buttons, press }))
      },
      showWarningMessage: text => { told.push(text); return Promise.resolve() },
    },
  }
  const state = { get: key => kept.get(key), update: async (key, value) => { kept.set(key, value) } }
  windowStarted = () => archiveQuestion(host, state, () => board)
})

// Fault: the user's Claude Code setting changes without the press, or a failed write reads as done.
test('only Never archive writes the setting, and it says what came of it', async () => {
  const press = async button => {
    windowStarted().look()
    asked.at(-1).press(button)
    await settle()
  }
  await press(undefined)
  assert.deepEqual([asked[0].text, asked[0].buttons, written, told], [QUESTION, [KEEP, LEAVE], [], []])
  failing = true
  await press(KEEP)
  assert.deepEqual([written, told], [[], [FAILED]])
  failing = false
  await press(KEEP)
  assert.deepEqual([written, told], [[['claudeCode', 'archiveInactiveSessions', 0, 1]], [FAILED, DONE]])
})

// Fault: a value the user, a project or a policy chose is talked away.
test('a value somebody chose is never asked about', () => {
  const plain = values
  for (const chosen of [{ globalValue: 7 }, { globalValue: 14 }, { globalValue: 0 }, { workspaceValue: 2 }, { workspaceFolderValue: 1 }]) {
    values = { ...plain, ...chosen }
    windowStarted().look()
  }
  values = plain
  effective = 7
  windowStarted().look()
  assert.deepEqual(asked, [])
})

// Fault: an answered question comes back; a closed one never does, or comes back in the same window.
test('asked again only when closed without an answer, and then by the next window', async () => {
  let window = windowStarted()
  window.look()
  asked[0].press(undefined)
  await settle()
  window.look()
  assert.equal(asked.length, 1)
  window = windowStarted()
  window.look()
  windowStarted().look() // another window's copy of the open question
  assert.equal(asked.length, 3)
  asked[1].press(LEAVE)
  await settle()
  asked[2].press(KEEP) // the copy still stands there: answered already
  await settle()
  windowStarted().look()
  assert.deepEqual([asked.length, written, told], [3, [], []])
})

// Fault: a question about a setting this Claude Code does not have, or in a window that is no Sinter project or not in front.
test('no setting, no board or no focus: nothing asked', () => {
  const plain = values
  for (const missing of [undefined, { key: 'x' }, { defaultValue: 0 }, { defaultValue: 'never' }]) {
    values = missing
    windowStarted().look()
  }
  values = plain
  const window = windowStarted()
  board = false
  window.look()
  board = true
  focused = false
  window.look()
  assert.deepEqual(asked, [])
  focused = true
  window.look()
  assert.equal(asked.length, 1)
})
