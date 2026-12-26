// A window on an older extension than the installed one: says so, once per version, and reloads only on the press.
const { test, beforeEach, afterEach } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { startOlderWindow, RELOAD, LATER } = require('../olderWindow.js')

const ID = 'sinter.sinter-board'
const QUESTION = "This window still runs Sinter's extension 1.15.2; 1.15.9 is installed. Until you reload the window, " +
  'questions and buttons from Sinter may be missing. Chats at work in this window are interrupted by a reload.'
const settle = () => new Promise(resolve => setImmediate(resolve))

let folder, asked, ran, item, click, window, older, start
const installed = version => fs.writeFileSync(path.join(folder, 'extensions.json'),
  JSON.stringify([{ identifier: { id: 'other.one' }, version: '9.0.0' }, { identifier: { id: 'Sinter.Sinter-Board' }, version }]))

beforeEach(() => {
  folder = fs.mkdtempSync(path.join(os.tmpdir(), 'older-window-'))
  asked = [] // {text, buttons, press}
  ran = []
  item = { visible: false, show() { this.visible = true }, hide() { this.visible = false }, dispose() {} }
  window = {
    state: { focused: true },
    createStatusBarItem: () => item,
    showInformationMessage: (text, ...buttons) => new Promise(press => asked.push({ text, buttons, press })),
  }
  start = () => startOlderWindow({
    window, StatusBarAlignment: { Left: 1 },
    commands: { registerCommand: (id, run) => { click = run; return { dispose() {} } }, executeCommand: async name => { ran.push(name) } },
  }, { extensionPath: path.join(folder, 'sinter.sinter-board-1.15.2'), extension: { id: ID, packageJSON: { version: '1.15.2' } } })
  older = start()
})
afterEach(() => fs.rmSync(folder, { recursive: true, force: true }))

// Fault: after an install the window says nothing, and the user waits for a question that never comes.
test('an older window shows the item and asks once it has the focus', () => {
  installed('1.15.9')
  window.state.focused = false
  older.look()
  assert.deepEqual([item.visible, item.tooltip, asked.length], [true, QUESTION, 0])
  window.state.focused = true
  older.look()
  assert.deepEqual(asked.map(a => [a.text, a.buttons]), [[QUESTION, [RELOAD, LATER]]])
})

// Fault: a window that is up to date nags, or one that a reload did not help asks for a reload again and again.
test('quiet on the same version and on a difference from before the start, later installs too', () => {
  installed('1.15.2')
  older.look()
  assert.deepEqual([item.visible, asked.length], [false, 0])
  installed('1.15.9')
  older = start()
  older.look()
  click()
  assert.deepEqual([item.visible, asked.length], [false, 0])
  installed('1.16.0')
  older.look()
  assert.deepEqual([item.visible, asked.length], [false, 0])
})

// Fault: the question comes back at every look; or a later install is never mentioned; or the item's click does nothing.
test('one question per installed version; a click on the item asks again', () => {
  installed('1.15.9')
  older.look()
  older.look()
  assert.equal(asked.length, 1)
  installed('1.16.0')
  older.look()
  assert.equal(asked.length, 2)
  click()
  assert.equal(asked.length, 3)
})

// Fault: a reload without the press ends the chats at work in the window.
test('only Reload window reloads', async () => {
  installed('1.15.9')
  older.look()
  click()
  asked[0].press(LATER)
  asked[1].press(undefined)
  await settle()
  assert.deepEqual(ran, [])
  click()
  asked[2].press(RELOAD)
  await settle()
  assert.deepEqual(ran, ['workbench.action.reloadWindow'])
})

// Fault: a registry missing, half-written or in another shape breaks the side bar, or its text gets into the question.
test('a registry that cannot be read says nothing', () => {
  older.look()
  for (const text of ['', '[{', 'null', '{}', '[null, 3, {"identifier": null}]', '[{"identifier": {"id": "other.one"}, "version": "2.0.0"}]',
    ...[3, null, '', 'press [here](command:x)', '1.2.3\n'].map(version => JSON.stringify([{ identifier: { id: ID }, version }]))]) {
    fs.writeFileSync(path.join(folder, 'extensions.json'), text)
    older.look()
    assert.deepEqual([item.visible, asked.length], [false, 0], text)
  }
  click()
  assert.equal(asked.length, 0)
})
