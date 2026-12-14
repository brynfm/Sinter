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

const codeExe = () => [process.env.SINTER_SMOKE_CODE,
  path.join(process.env.LOCALAPPDATA || '', 'Programs', 'Microsoft VS Code', 'Code.exe'),
  path.join(process.env.ProgramFiles || '', 'Microsoft VS Code', 'Code.exe')].find(p => p && fs.existsSync(p))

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

const targets = async port => (await fetch(`http://127.0.0.1:${port}/json/list`)).json()

async function boardText(port) {
  for (const target of await targets(port)) {
    if (!target.url.startsWith('vscode-webview:') || !target.webSocketDebuggerUrl) continue
    const reply = await call(target.webSocketDebuggerUrl, 'Runtime.evaluate', { returnByValue: true,
      expression: `document.querySelector('iframe')?.contentDocument?.body?.innerText || ''` }).catch(() => null)
    const text = reply?.result?.value
    if (text && text.includes(MARKER)) return text
  }
  return null
}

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
  assert.ok(exe, 'CANNOT RUN: VS Code not found (SINTER_SMOKE_CODE: the path of Code.exe)')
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

  const development = pack(base)
  const child = childProcess.spawn(exe, [fixture(base), `--extensionDevelopmentPath=${development}`,
    `--extensionTestsPath=${path.join(__dirname, 'suite.js')}`, `--user-data-dir=${user}`,
    `--extensions-dir=${folder('extensions')}`, '--disable-extensions', '--disable-workspace-trust',
    '--skip-welcome', '--skip-release-notes', '--disable-updates', '--remote-debugging-port=0'], { env })
  let output = ''
  for (const stream of [child.stdout, child.stderr]) stream.on('data', d => { output = (output + d).slice(-20_000) })
  let code = null
  const exited = new Promise(resolve => child.on('close', c => { code = c ?? -1; resolve() }))
  t.after(async () => {
    fs.writeFileSync(path.join(flags, 'done'), '')
    if (code === null) {
      // Only the process tree this test started.
      const timer = setTimeout(() => childProcess.spawnSync('taskkill', ['/pid', String(child.pid), '/t', '/f']), 15_000)
      await exited
      clearTimeout(timer)
    }
    fs.rmSync(base, { recursive: true, force: true, maxRetries: 10, retryDelay: 500 })
  })
  const ended = () => code !== null
  const failed = () => fs.existsSync(path.join(flags, 'failed')) && fs.readFileSync(path.join(flags, 'failed'), 'utf8')

  await until('the suite', () => fs.existsSync(path.join(flags, 'ready')) || failed(), ended)
    .catch(error => { throw new Error(`${error.message}\n${output}`) })
  assert.ok(!failed(), failed() || '')

  const portFile = path.join(user, 'DevToolsActivePort')
  const port = await until('the debugging port', () => fs.existsSync(portFile) && fs.readFileSync(portFile, 'utf8').split('\n')[0], ended)
  await until('the board page to show its session', () => boardText(port), ended)

  const window = (await targets(port)).find(x => x.type === 'page' && x.webSocketDebuggerUrl)
  const shot = await call(window.webSocketDebuggerUrl, 'Page.captureScreenshot', { format: 'png' })
  const shots = process.env.SINTER_SMOKE_SHOTS || path.join(ROOT, 'temp', 'smoke')
  fs.mkdirSync(shots, { recursive: true })
  fs.writeFileSync(path.join(shots, 'window.png'), Buffer.from(shot.data, 'base64'))

  fs.writeFileSync(path.join(flags, 'done'), '')
  await exited
  assert.equal(code, 0, output)
})
