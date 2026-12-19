// Smoke test of the packed extension in a real VS Code: activation, views, commands, the board page drawn.
// Its own user data, extensions and home folders, so nothing reaches this machine's profile. A window shows while it
// runs. The board page is read over the debugging port: the extension host cannot see into a webview.
// Screenshot: SINTER_SMOKE_SHOTS, else temp/smoke/ at the checkout root.
'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const childProcess = require('node:child_process')

const EXTENSION = path.resolve(__dirname, '..', '..')
const ROOT = path.resolve(EXTENSION, '..', '..')
const DASHBOARD = path.join(ROOT, 'mods', 'coordinator', 'dashboard')
const MARKER = 'smoke-session-marker'
const LIMIT_MS = 60_000
// Each command and words its page must show. NOT covered: workspace data (chats, jobs) and the Machine and
// Connections pages, which need it: the extension runs Python from a fixed place under the home folder, and this
// test's home is empty.
const PANELS = [['sinter.workspace.studio', 'Theme Studio']]
const ASK_AGAIN_MS = 4_000 // a command's effect not seen for this long: run it again
const SIDEBAR = 'Start a chat in a terminal' // workspace.ts tree item `new`, drawn by the chats view's provider
const PROBLEM = 'Sinter could not open' // workspace.ts: what a command that failed shows

const codeExe = () => [process.env.SINTER_SMOKE_CODE,
  path.join(process.env.LOCALAPPDATA || '', 'Programs', 'Microsoft VS Code', 'Code.exe'),
  path.join(process.env.ProgramFiles || '', 'Microsoft VS Code', 'Code.exe')].find(p => p && fs.existsSync(p))

const UPDATE_PENDING = /checkInnoSetupMutex: vscode-updating still held/
const pause = ms => new Promise(resolve => setTimeout(resolve, ms))

async function until(what, probe, ended) {
  const stop = Date.now() + LIMIT_MS
  for (;;) {
    const value = await probe()
    if (value) return value
    if (ended()) throw new Error(`VS Code ended before ${what}`)
    if (Date.now() > stop) throw new Error(`timed out waiting for ${what}`)
    await pause(200)
  }
}

// One call on a debugging target: Chrome DevTools Protocol over Node's own WebSocket.
function call(url, method, params) {
  return new Promise((resolve, reject) => {
    const socket = new WebSocket(url)
    const timer = setTimeout(() => { socket.close(); reject(new Error(`${method}: no answer`)) }, 10_000)
    socket.onopen = () => socket.send(JSON.stringify({ id: 1, method, params }))
    socket.onerror = () => { clearTimeout(timer); reject(new Error(`${method}: socket error`)) }
    socket.onmessage = event => {
      const message = JSON.parse(event.data)
      if (message.id !== 1) return
      clearTimeout(timer)
      socket.close()
      if (message.error) reject(new Error(message.error.message))
      else resolve(message.result)
    }
  })
}

const targets = async port =>
  (await fetch(`http://127.0.0.1:${port}/json/list`, { signal: AbortSignal.timeout(5_000) })).json()

const evaluate = async (target, expression) =>
  (await call(target.webSocketDebuggerUrl, 'Runtime.evaluate', { returnByValue: true, expression })).result?.value || ''

const workbench = async port => (await targets(port)).find(x => x.type === 'page' && x.webSocketDebuggerUrl)

// The text of each webview page that holds `words`. A page not yet ready answers nothing.
async function webviewTexts(port, words) {
  const texts = []
  for (const target of await targets(port)) {
    if (!target.url.startsWith('vscode-webview:') || !target.webSocketDebuggerUrl) continue
    const text = await evaluate(target, `document.querySelector('iframe')?.contentDocument?.body?.innerText || ''`)
      .catch(() => '')
    if (text.includes(words)) texts.push(text)
  }
  return texts
}
const webviewText = async (port, words) => (await webviewTexts(port, words))[0] || null

function fixture(base) {
  const project = path.join(base, 'project')
  const board = path.join(project, '.claude', 'session-roles', 'dashboard')
  fs.mkdirSync(board, { recursive: true })
  for (const name of ['index.html', 'style.css', 'app.js']) fs.copyFileSync(path.join(DASHBOARD, name), path.join(board, name))
  const at = new Date().toISOString()
  const session = { name: MARKER, id: 's1', running: true, state: 'idle', stuck: '', open: [], waitsOn: null, ready: 0,
    status: { doing: 'smoke', next: [], stuck: '', at, ageMinutes: 0 } }
  const data = { mod: { writtenAt: at, nextTickAt: null }, board: { generatedAt: at, project, projectName: 'Smoke',
    caller: { name: 'coordinator', id: 'co', isCoordinator: true }, coordinator: null, day: null,
    sessions: [session], notRunning: [] } }
  fs.writeFileSync(path.join(board, 'board-data.js'), `window.__BOARD__ = ${JSON.stringify(data)};\n`)
  return project
}

function pack(base) {
  const vsix = path.join(base, 'sinter.vsix')
  const unpacked = path.join(base, 'unpacked')
  const run = args => {
    const result = childProcess.spawnSync('python', args, { encoding: 'utf8' })
    assert.equal(result.status, 0, result.stderr || String(result.error))
  }
  run([path.join(EXTENSION, 'install.py'), '--vsix', vsix])
  run(['-m', 'zipfile', '-e', vsix, unpacked])
  return path.join(unpacked, 'extension')
}

test('the packed extension starts in VS Code and draws the board', { timeout: 2 * LIMIT_MS + 60_000 }, async t => {
  if (process.platform !== 'win32') return t.skip('the workspace views are Windows only')
  const exe = codeExe()
  assert.ok(exe, 'VS Code not found (SINTER_SMOKE_CODE: the path of Code.exe)')
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'sinter-smoke-'))
  const folder = name => { const p = path.join(base, name); fs.mkdirSync(p, { recursive: true }); return p }
  const flags = folder('flags')
  const user = folder('user')
  fs.mkdirSync(path.join(user, 'User'))
  fs.writeFileSync(path.join(user, 'User', 'settings.json'), JSON.stringify({ 'telemetry.telemetryLevel': 'off',
    'update.mode': 'none', 'extensions.autoUpdate': false, 'window.restoreWindows': 'none' }))

  // A clean environment: a VS Code terminal's variables would turn Code.exe into plain Node or reach the open window.
  const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !/^(VSCODE_|ELECTRON_|CLAUDE)/i.test(k)))
  const home = folder('home')
  Object.assign(env, { HOME: home, USERPROFILE: home, APPDATA: folder('appdata'), LOCALAPPDATA: folder('local'),
    CLAUDE_CONFIG_DIR: path.join(home, '.claude'), SINTER_SMOKE_FLAGS: flags })

  let child = null
  let code = null
  let exited = null
  t.after(async () => {
    if (child && code === null) {
      fs.writeFileSync(path.join(flags, 'done'), '')
      // Only the process tree this test started.
      const timer = setTimeout(() => childProcess.spawnSync('taskkill', ['/pid', String(child.pid), '/t', '/f']), 15_000)
      await exited
      clearTimeout(timer)
    }
    fs.rmSync(base, { recursive: true, force: true, maxRetries: 10, retryDelay: 500 })
  })
  const shots = process.env.SINTER_SMOKE_SHOTS || path.join(ROOT, 'temp', 'smoke')
  const picture = path.join(shots, 'window.png')
  fs.rmSync(picture, { force: true }) // a failed run must not leave the last one's picture
  const development = pack(base)
  child = childProcess.spawn(exe, [fixture(base), `--extensionDevelopmentPath=${development}`,
    `--extensionTestsPath=${path.join(__dirname, 'suite.js')}`, `--user-data-dir=${user}`,
    `--extensions-dir=${folder('extensions')}`, '--disable-extensions', '--disable-workspace-trust',
    '--skip-welcome', '--skip-release-notes', '--disable-updates', '--disable-renderer-backgrounding',
    '--disable-background-timer-throttling', '--disable-backgrounding-occluded-windows', '--remote-debugging-port=0'], { env })
  let output = ''
  for (const stream of [child.stdout, child.stderr]) stream.on('data', d => { output = (output + d).slice(-20_000) })
  exited = new Promise(resolve => child.on('exit', c => {
    code = c ?? -1
    // A staged VS Code update holds its mutex until the user restarts VS Code: this machine cannot run the smoke now.
    if (UPDATE_PENDING.test(output)) console.log('SINTER-TESTS CANNOT RUN: VS Code update pending: restart VS Code')
    resolve()
  }))
  const ended = () => code !== null
  const failed = () => fs.existsSync(path.join(flags, 'failed')) && fs.readFileSync(path.join(flags, 'failed'), 'utf8')

  await until('the suite', () => fs.existsSync(path.join(flags, 'ready')) || failed(), ended)
    .catch(error => { throw new Error(`${error.message}\n${output}`) })
  assert.ok(!failed(), failed() || '')

  const portFile = path.join(user, 'DevToolsActivePort')
  const port = await until('the debugging port', () => fs.existsSync(portFile) && fs.readFileSync(portFile, 'utf8').split('\n')[0], ended)
  await until('the board page to show its session', () => webviewText(port, MARKER), ended)
  const page = () => evaluate(window, 'document.body.innerText')
  const window = await workbench(port)
  // VS Code's own start can put the Explorer back after the first focus: ask again until the view shows.
  await until('the chats view to draw', async () => {
    if ((await page()).includes(SIDEBAR)) return true
    fs.writeFileSync(path.join(flags, 'run'), 'sinter.sessions.focus')
    await pause(800)
  }, ended)
  for (const [command, words] of PANELS) {
    fs.writeFileSync(path.join(flags, 'run'), command)
    await until(`${command} to draw "${words}"`, async () => {
      assert.ok(!(await page()).includes(PROBLEM), `${command}: the extension reports it could not open`)
      return webviewText(port, words)
    }, ended)
  }

  // j528: the board in an editor tab, a second live page beside the side bar's.
  fs.writeFileSync(path.join(flags, 'run'), 'claudeBoard.openInEditor')
  await until('the board in an editor tab', async () => (await webviewTexts(port, MARKER)).length >= 2, ended)

  // j528: each Move command opens VS Code's move picker, titled with its view's name; closing it moves nothing.
  const picker = () => evaluate(window, `(() => {
    const widget = document.querySelector('.quick-input-widget')
    if (!widget || widget.style.display === 'none') return ''
    return (widget.querySelector('.quick-input-title')?.innerText || '') + ' | ' + widget.innerText
  })()`)
  for (const [command, name] of [['sinter.board.move', 'Board'], ['sinter.sessions.move', 'Chats and roles']]) {
    // The picker closes when focus moves, and on a loaded machine the view may not hold it yet: ask again.
    let seen = ''
    let asked = 0
    await until(`${command} to open the move picker naming "${name}"`, async () => {
      seen = await picker()
      if (seen.split(' | ')[0].includes(name)) return true
      if (Date.now() - asked > ASK_AGAIN_MS) {
        fs.writeFileSync(path.join(flags, 'run'), command)
        asked = Date.now()
      }
    }, ended).catch(error => { throw new Error(`${error.message}; the picker showed: ${seen || 'nothing'}`) })
    fs.writeFileSync(path.join(flags, 'run'), 'workbench.action.closeQuickOpen')
    await until(`${command}: the move picker to close`, async () => !(await picker()), ended)
  }

  const shot = await call(window.webSocketDebuggerUrl, 'Page.captureScreenshot', { format: 'png' })
  fs.mkdirSync(shots, { recursive: true })
  fs.writeFileSync(picture, Buffer.from(shot.data, 'base64'))

  fs.writeFileSync(path.join(flags, 'done'), '')
  await exited
  assert.equal(code, 0, output)
})
