// The look's one-time apply against a stand-in for the `vscode` module: Sinter and the chat's font set once, in
// the user's own settings, and never again once applied (CIDE j397).
const { test, beforeEach } = require('node:test')
const assert = require('node:assert/strict')
const Module = require('node:module')

const GLOBAL = 1 // vscode.ConfigurationTarget.Global
const fake = { settings: {}, writes: [], info: [], warnings: [], failOn: null }
const vscode = {
  ConfigurationTarget: { Global: GLOBAL, Workspace: 2, WorkspaceFolder: 3 },
  workspace: {
    getConfiguration: () => ({
      get: key => fake.settings[key],
      inspect: key => ({ globalValue: fake.settings[key] }),
      update: (key, value, target) => {
        if (key === fake.failOn) return Promise.reject(new Error('settings.json does not parse'))
        fake.writes.push([key, value, target])
        fake.settings[key] = value
        return Promise.resolve()
      },
    }),
  },
  window: {
    onDidChangeActiveColorTheme: listener => { fake.themeListener = listener; return { dispose() {} } },
    showInformationMessage: text => { fake.info.push(text); return Promise.resolve(undefined) },
    showWarningMessage: text => { fake.warnings.push(text); return Promise.resolve(undefined) },
  },
}
const resolve = Module._resolveFilename
Module._resolveFilename = function (request, ...rest) {
  return request === 'vscode' ? 'vscode' : resolve.call(this, request, ...rest)
}
require.cache.vscode = { id: 'vscode', filename: 'vscode', loaded: true, exports: vscode }
const look = require('../look.js')

// An extension context's global state, as VS Code keeps it across windows and restarts. The device-follow pair counts
// as written already unless `preferred` is false: the tests about it say so; the rest see only what they test.
const context = (state = {}, preferred = true) => {
  if (preferred && !(look.PREFERRED_DONE in state)) state[look.PREFERRED_DONE] = true
  return contextOf(state)
}
const contextOf = state => ({
  state,
  subscriptions: [],
  globalState: { get: key => state[key], update: (key, value) => { state[key] = value; return Promise.resolve() } },
})
const FONT = "'JetBrains Mono', monospace"

beforeEach(() => Object.assign(fake, { settings: {}, writes: [], info: [], warnings: [], failOn: null }))

test('a plain theme removes the chat font the look set; a font the user chose stays', () => {
  const saved = { 'chat.fontFamily': FONT, 'chat.editor.fontFamily': 'Arial' }
  assert.deepEqual(look.chatFontUpdates('Sinter Light', key => saved[key]),
    [{ key: 'chat.fontFamily', value: undefined }])
})

test('Sinter brings the chat font back only where nothing is set; another theme touches nothing', () => {
  const saved = { 'chat.editor.fontFamily': 'Arial' }
  assert.deepEqual(look.chatFontUpdates('Sinter', key => saved[key]), [{ key: 'chat.fontFamily', value: FONT }])
  assert.deepEqual(look.chatFontUpdates('Default Dark Modern', () => FONT), [])
})

test('changing to a plain theme updates the settings, through the theme event', async () => {
  await look.activate(context({ [look.APPLIED]: true }))
  fake.settings = { 'workbench.colorTheme': 'Sinter Dark', 'chat.fontFamily': FONT, 'chat.editor.fontFamily': FONT }
  fake.themeListener()
  await new Promise(resolve => setImmediate(resolve))
  assert.deepEqual(fake.writes, [['chat.fontFamily', undefined, GLOBAL], ['chat.editor.fontFamily', undefined, GLOBAL]])
})

// The two labels before the first rename, paired from the table (so the loop holds across the product rename).
const WORK = [3, 4].map(index => [look.OLD_THEMES[index], look.CURRENT_THEMES[index]])
for (const [was, now] of WORK) {
  test(`the rename moves ${was} to ${now}, once: a later choice of the current dark theme stands`, async () => {
    const state = { [look.APPLIED]: true }
    fake.settings = { 'workbench.colorTheme': was }
    await look.activate(context(state))
    assert.equal(fake.settings['workbench.colorTheme'], now)
    const dark = look.CURRENT_THEMES[2]
    fake.settings['workbench.colorTheme'] = dark
    await look.activate(context(state))
    assert.equal(fake.settings['workbench.colorTheme'], dark)
  })
}

test('the look is Sinter and JetBrains Mono in the two settings the Claude chat reads', () => {
  assert.deepEqual(look.LOOK, [
    { key: 'workbench.colorTheme', value: 'Sinter' },
    { key: 'chat.fontFamily', value: FONT },
    { key: 'chat.editor.fontFamily', value: FONT },
  ])
})

test('not yet applied, nothing set by the user: the whole look', () => {
  assert.deepEqual(look.lookUpdates(false, () => undefined), look.LOOK)
})

test('a theme the user set counts as applied', () => {
  assert.deepEqual(look.lookUpdates(false, key => ({ 'workbench.colorTheme': 'Default Dark Modern' })[key]), [])
})

test('a chat font the user set counts as applied', () => {
  assert.deepEqual(look.lookUpdates(false, key => ({ 'chat.editor.fontFamily': 'Arial' })[key]), [])
})

test("first start after the merge leaves the user's theme: nothing written, no message, remembered", async () => {
  const merged = context()
  fake.settings = { 'workbench.colorTheme': 'Solarized Light' }
  await look.activate(merged)
  assert.deepEqual(fake.writes, [])
  assert.deepEqual(fake.info, [])
  assert.equal(merged.state[look.APPLIED], true)
})

test("a user on Sinter Dark keeps it on the merged extension's first start", async () => {
  fake.settings = { 'workbench.colorTheme': 'Sinter Dark' }
  await look.activate(context())
  assert.equal(fake.settings['workbench.colorTheme'], 'Sinter Dark')
  assert.deepEqual(fake.writes, [])
})

test('applied once: nothing, whatever the settings say now', () => {
  assert.deepEqual(look.lookUpdates(true, () => 'Solarized Light'), [])
})

test('the first start writes the look to the user settings, remembers it and says so once', async () => {
  const first = context()
  await look.activate(first)
  assert.deepEqual(fake.writes, look.LOOK.map(setting => [setting.key, setting.value, GLOBAL]))
  assert.equal(first.state[look.APPLIED], true)
  assert.equal(fake.info.length, 1)
  assert.match(fake.info[0], /Sinter/)
  assert.match(fake.info[0], /restart/)
})

test('a later start leaves a theme the user picked since', async () => {
  const later = context({ [look.APPLIED]: true })
  fake.settings['workbench.colorTheme'] = 'Solarized Light'
  await look.activate(later)
  assert.deepEqual(fake.writes, [])
  assert.deepEqual(fake.info, [])
  assert.equal(fake.settings['workbench.colorTheme'], 'Solarized Light')
})

test('a look already set by hand is only remembered: no write, no message', async () => {
  const set = context()
  for (const setting of look.LOOK) fake.settings[setting.key] = setting.value
  await look.activate(set)
  assert.deepEqual(fake.writes, [])
  assert.deepEqual(fake.info, [])
  assert.equal(set.state[look.APPLIED], true)
})

test('a write that fails names the manual step and tries again next start', async () => {
  const failing = context()
  fake.failOn = 'workbench.colorTheme'
  await look.activate(failing)
  assert.equal(failing.state[look.APPLIED], undefined)
  assert.equal(fake.warnings.length, 1)
  assert.match(fake.warnings[0], /settings\.json does not parse/)
  assert.match(fake.warnings[0], /Preferences: Color Theme/)
  assert.deepEqual(fake.info, [])
})

test('old theme labels pair with the current ones, step for step', () => {
  assert.deepEqual(look.renamedThemes(['OldOne', 'OldOne Light'], ['NewOne', 'NewOne Light']),
    { 'OldOne': 'NewOne', 'OldOne Light': 'NewOne Light' })
  assert.equal(look.OLD_THEMES.length, look.CURRENT_THEMES.length)
})

test('maps an old theme label once', async () => {
  Object.assign(look.RENAMED, look.renamedThemes(['OldOne Dark'], ['NewOne Dark']))
  try {
    const state = { [look.APPLIED]: true }
    fake.settings = { 'workbench.colorTheme': 'OldOne Dark' }
    await look.activate(context(state))
    assert.equal(fake.settings['workbench.colorTheme'], 'NewOne Dark')
    assert.deepEqual(fake.writes, [['workbench.colorTheme', 'NewOne Dark', GLOBAL]])
    fake.settings['workbench.colorTheme'] = 'OldOne Dark' // a later choice of the user's
    await look.activate(context(state))
    assert.equal(fake.settings['workbench.colorTheme'], 'OldOne Dark')
  } finally {
    delete look.RENAMED['OldOne Dark']
  }
})

test('a label that maps to itself writes nothing', async () => {
  Object.assign(look.RENAMED, look.renamedThemes(['SameOne'], ['SameOne']))
  try {
    fake.settings = { 'workbench.colorTheme': 'SameOne' }
    await look.activate(context({ [look.APPLIED]: true }))
    assert.deepEqual(fake.writes, [])
  } finally {
    delete look.RENAMED.SameOne
  }
})

// j308 (theme review P5): VS Code's device-follow pair, Sinter for dark and Sinter Light for light, so the user's own
// window.autoDetectColorScheme switch lands on Sinter. Once, under its own flag: never in LOOK, never APPLIED.
const PAIR = [['workbench.preferredDarkColorTheme', 'Sinter'], ['workbench.preferredLightColorTheme', 'Sinter Light']]

test('the device-follow pair is its own: not in LOOK, its flag is not APPLIED', () => {
  assert.deepEqual(look.PREFERRED.map(setting => [setting.key, setting.value]), PAIR)
  assert.equal(look.LOOK.some(setting => PAIR.some(([key]) => key === setting.key)), false)
  assert.notEqual(look.PREFERRED_DONE, look.APPLIED)
})

test('preferredUpdates: each key the user holds no value for, none once done', () => {
  assert.deepEqual(look.preferredUpdates(false, () => undefined), look.PREFERRED)
  assert.deepEqual(look.preferredUpdates(false, key => ({ 'workbench.preferredDarkColorTheme': 'Monokai' })[key]),
    [look.PREFERRED[1]])
  assert.deepEqual(look.preferredUpdates(true, () => undefined), [])
})

test('a machine with the look applied before this gets the pair once; a later start writes nothing', async () => {
  const state = { [look.APPLIED]: true }
  await look.activate(context(state, false))
  assert.deepEqual(fake.writes, PAIR.map(([key, value]) => [key, value, GLOBAL]))
  assert.equal(state[look.PREFERRED_DONE], true)
  assert.deepEqual(fake.info, [])
  fake.writes = []
  delete fake.settings['workbench.preferredLightColorTheme'] // the user cleared it since
  await look.activate(context(state, false))
  assert.deepEqual(fake.writes, [])
})

test("the user's own preferred theme stays: only the unset one is written", async () => {
  fake.settings = { 'workbench.preferredDarkColorTheme': 'Monokai' }
  const state = { [look.APPLIED]: true }
  await look.activate(context(state, false))
  assert.deepEqual(fake.writes, [['workbench.preferredLightColorTheme', 'Sinter Light', GLOBAL]])
  assert.equal(fake.settings['workbench.preferredDarkColorTheme'], 'Monokai')
})

test('a pair write that fails is not remembered: the next start tries again', async () => {
  const state = { [look.APPLIED]: true }
  fake.failOn = 'workbench.preferredLightColorTheme'
  await look.activate(context(state, false))
  assert.equal(state[look.PREFERRED_DONE], undefined)
  fake.failOn = null
  await look.activate(context(state, false))
  assert.equal(fake.settings['workbench.preferredLightColorTheme'], 'Sinter Light')
  assert.equal(state[look.PREFERRED_DONE], true)
})
