// j404 route D, the extension side: `sessions.py open` writes `open-<uuid>.json` in the board folder; the window whose
// workspace holds its cwd claims it by rename and opens a terminal running `sessions.py launch <uuid>`. A stand-in host:
// no real terminal, claude, console or home folder; every file in a temp folder.
const { test, beforeEach, afterEach } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { OpenRequests, OPEN_WAIT_SECONDS, OPEN_DROPPED_ENV } = require('../openrequests.js')

const UUID = '5061669f-b8b8-4b80-be10-20554cbb8a6c'
const NOW = Date.parse('2026-12-09T10:00:00.000Z')
const UNMARKED = OPEN_DROPPED_ENV.flatMap(name => ['-u', name]) // a tmux server born in a chat holds its markers
const PYTHON = 'C:\\Python313\\python.exe'
const tick = () => new Promise(r => setImmediate(r))

let temp, home, project, folder, host, made, recorded, ran, said, forgotten
beforeEach(() => {
  temp = fs.mkdtempSync(path.join(os.tmpdir(), 'open-requests-'))
  home = path.join(temp, 'home')
  project = path.join(temp, 'acme')
  folder = path.join(project, '.claude', 'session-roles', 'dashboard')
  fs.mkdirSync(home)
  fs.mkdirSync(folder, { recursive: true })
  made = []
  recorded = []
  ran = []
  said = []
  forgotten = []
  const kept = new Map()
  host = {
    fs,
    now: () => NOW,
    locate: () => folder,
    roots: () => [project],
    env: { PATH: 'bin' },
    platform: 'win32',
    home,
    python: () => (host.platform === 'win32' ? PYTHON : 'python3'),
    hasTmux: () => false,
    pid: 4242, // what the next terminal's processId resolves to
    window: {
      terminals: [],
      activeTerminal: undefined,
      state: { focused: false, active: true },
      createTerminal: options => {
        if (host.beforeCreate) host.beforeCreate(options)
        const terminal = { name: options.name, processId: Promise.resolve(host.pid), disposed: 0, dispose() { this.disposed++ },
          shown: [], show(preserveFocus) { this.shown.push(preserveFocus) } }
        made.push(options)
        host.window.terminals.push(terminal)
        return terminal
      },
    },
    state: { get: key => kept.get(key), update: (key, value) => { kept.set(key, value); return Promise.resolve() } },
    recordOpened: (id, where, at) => recorded.push([id, where, at]),
    forgetOpened: (id, where) => forgotten.push([id, where]),
    status: text => said.push(text),
    exec: (file, args) => { ran.push([file, args, made.length && host.window.terminals.map(t => t.disposed)]); return Promise.resolve(true) },
    recheck: () => Promise.resolve(host.marked), // the fresh board's closeByCoordinator for the row; null: unreadable
    marked: true,
  }
})
afterEach(() => fs.rmSync(temp, { recursive: true, force: true }))

const requestFile = (uuid = UUID) => path.join(folder, `open-${uuid}.json`)
const marker = (ending, uuid = UUID) => path.join(folder, `open-${uuid}.${ending}`)
const writeRequest = (fields = {}, uuid = UUID) => fs.writeFileSync(requestFile(uuid), JSON.stringify({
  uuid, name: 'weapons', cwd: project, at: new Date(NOW - 2_000).toISOString(), env: { CLAUDECODE: null }, ...fields,
}))
const script = (config = path.join(home, '.claude')) => path.join(config, 'skills', 'sessions', 'sessions.py')

test('the copies hold the Python values (sources: sessions_open.py, sessions_launch.py)', () => {
  assert.equal(OPEN_WAIT_SECONDS, 30)
  assert.deepEqual([...OPEN_DROPPED_ENV], ['CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_CODE_SESSION_ID', 'CLAUDE_PID',
    'CLAUDE_CODE_MESSAGING_SOCKET', 'CLAUDE_CODE_MESSAGING_TOKEN', 'SINTER_CALLER', 'PI_CODING_AGENT', 'PI_SESSION_ID',
    'SINTER_PI_MARK', 'SINTER_PI_PID', 'AI_AGENT', 'CODEX_THREAD_ID', 'CODEX_SESSION_ID'])
})

test('ignores a request outside its workspace', () => {
  host.roots = () => [path.join(temp, 'elsewhere')]
  writeRequest()
  new OpenRequests(host).check()
  assert.deepEqual(made, [])
  assert.ok(fs.existsSync(requestFile())) // left for the window whose workspace holds it
  host.roots = () => [project]
  writeRequest({ cwd: path.join(temp, 'acme-two') }) // a sibling sharing the prefix is not inside
  new OpenRequests(host).check()
  assert.deepEqual(made, [])
  writeRequest({ cwd: 'acme' }) // relative: never inside
  new OpenRequests(host).check()
  assert.deepEqual(made, [])
})

test('ignores a request with a bad uuid', () => {
  const other = '73239255-5541-4fe5-a139-c1bcc509206e'
  writeRequest({ uuid: other }) // the body names another session than its file
  fs.writeFileSync(path.join(folder, 'open-not-a-uuid.json'), JSON.stringify({ uuid: 'not-a-uuid', name: 'x', cwd: project,
    at: new Date(NOW).toISOString(), env: {} }))
  fs.writeFileSync(path.join(folder, 'open-terminal.json'), JSON.stringify({ id: UUID, at: new Date(NOW).toISOString() }))
  new OpenRequests(host).check()
  assert.deepEqual(made, [])
  assert.ok(fs.existsSync(requestFile()))
  assert.ok(fs.existsSync(path.join(folder, 'open-not-a-uuid.json')))
  assert.ok(fs.existsSync(path.join(folder, 'open-terminal.json'))) // the pane's Open terminal ask: not this one's
})

test('ignores argv and unknown env keys in a request', () => {
  const work = path.join(home, '.claude-work')
  writeRequest({
    argv: ['cmd', '/c', 'evil'], shellPath: 'evil', shellArgs: ['evil'],
    env: { CLAUDECODE: null, CLAUDE_PID: null, CLAUDE_CODE_SESSION_ID: 'set, not dropped', PATH: null, EVIL: 'yes',
      ANTHROPIC_MODEL: null, CLAUDE_CONFIG_DIR: work },
  })
  new OpenRequests(host).check()
  assert.equal(made.length, 1)
  assert.equal(made[0].shellPath, PYTHON)
  assert.deepEqual(made[0].shellArgs, [script(work), 'launch', UUID])
  assert.deepEqual(made[0].env, { CLAUDECODE: null, CLAUDE_PID: null, CLAUDE_CONFIG_DIR: work, NoDefaultCurrentDirectoryInExePath: '1' })
})

test('a CLAUDE_CONFIG_DIR other than its own or ~/.claude-<name> is ignored', () => {
  host.env = { CLAUDE_CONFIG_DIR: path.join(home, 'accounts', 'mine') }
  writeRequest({ env: { CLAUDE_CONFIG_DIR: path.join(temp, 'stranger') } })
  new OpenRequests(host).check()
  assert.deepEqual(made[0].env, { NoDefaultCurrentDirectoryInExePath: '1' })
  assert.deepEqual(made[0].shellArgs, [script(path.join(home, 'accounts', 'mine')), 'launch', UUID])
  const second = '73239255-5541-4fe5-a139-c1bcc509206e'
  writeRequest({ env: { CLAUDE_CONFIG_DIR: path.join(home, 'accounts', 'mine') } }, second)
  const dots = '0e0a6b62-1f0c-4d8f-9b4e-3c5d7a9e1b2f'
  writeRequest({ env: { CLAUDE_CONFIG_DIR: path.join(home, '.claude-..') } }, dots)
  new OpenRequests(host).check()
  const noPrograms = { NoDefaultCurrentDirectoryInExePath: '1' }
  const envs = Object.fromEntries(made.map(m => [m.shellArgs[m.shellArgs.length - 1], m.env])) // listing order varies
  assert.deepEqual(envs, { [UUID]: noPrograms, [dots]: noPrograms,
    [second]: { CLAUDE_CONFIG_DIR: path.join(home, 'accounts', 'mine'), ...noPrograms } })
  host.env = {} // none set: its own is ~/.claude; ~/.claude-<name> is taken
  const third = 'aa0a6b62-1f0c-4d8f-9b4e-3c5d7a9e1b2f'
  writeRequest({ env: { CLAUDE_CONFIG_DIR: path.join(home, '.claude-work') } }, third)
  new OpenRequests(host).check()
  assert.deepEqual(made[made.length - 1].env, { CLAUDE_CONFIG_DIR: path.join(home, '.claude-work'), NoDefaultCurrentDirectoryInExePath: '1' })
})

test('ignores a request older than OPEN_WAIT_SECONDS', () => {
  writeRequest({ at: new Date(NOW - OPEN_WAIT_SECONDS * 1000 - 1).toISOString() })
  new OpenRequests(host).check()
  assert.deepEqual(made, [])
  assert.ok(fs.existsSync(requestFile())) // Python withdraws its own
  writeRequest({ at: new Date(NOW + 60_000).toISOString() }) // from the future: a clock off, not this request's
  new OpenRequests(host).check()
  assert.deepEqual(made, [])
  writeRequest({ at: 'yesterday' })
  new OpenRequests(host).check()
  assert.deepEqual(made, [])
  writeRequest({ at: new Date(NOW - OPEN_WAIT_SECONDS * 1000 + 1000).toISOString() })
  new OpenRequests(host).check()
  assert.equal(made.length, 1)
})

test('claims by rename before creating the terminal', () => {
  writeRequest()
  let seen = null
  host.beforeCreate = () => {
    seen = { request: fs.existsSync(requestFile()), claim: fs.existsSync(marker('claimed')) }
  }
  new OpenRequests(host).check()
  assert.deepEqual(seen, { request: false, claim: true })
})

// Fault: a link a chat leaves at the answer's temporary name has VS Code write over a file of the user's.
test('an answer is never written through a link that waits at its temporary name', () => {
  const users = path.join(folder, 'users.txt')
  fs.writeFileSync(users, 'mine')
  fs.linkSync(users, `${marker('failed')}.${process.pid}.tmp`)
  new OpenRequests(host).answer(folder, UUID, 'failed', 'no terminal')
  assert.equal(fs.readFileSync(users, 'utf8'), 'mine')
  assert.equal(fs.readFileSync(marker('failed'), 'utf8'), 'no terminal')
})

test('a request another window claimed or Python withdrew first opens nothing', () => {
  writeRequest()
  const requests = new OpenRequests(host)
  const rename = host.fs.renameSync
  host.fs = { ...fs, renameSync: () => { throw Object.assign(new Error('gone'), { code: 'ENOENT' }) } }
  requests.check()
  host.fs = { ...fs, renameSync: rename }
  assert.deepEqual(made, [])
})

test('builds the launch argv itself', () => {
  writeRequest()
  new OpenRequests(host).check()
  assert.deepEqual(made, [{ name: 'Claude: weapons (opened)', cwd: project, shellPath: PYTHON,
    shellArgs: [script(), 'launch', UUID], env: { CLAUDECODE: null, NoDefaultCurrentDirectoryInExePath: '1' } }])
})

test('wraps the launch in tmux when tmux exists', () => {
  host.platform = 'linux'
  host.hasTmux = () => true
  writeRequest()
  new OpenRequests(host).check()
  assert.equal(made[0].shellPath, 'tmux')
  // Review I2: tmux gives a new session its server's env, never the client's: CLAUDE_CONFIG_DIR set or unset by `env`.
  assert.deepEqual(made[0].shellArgs, ['new-session', '-A', '-s', 'acme-weapons-5061669f', '-c', project,
    'env', ...UNMARKED, '-u', 'CLAUDE_CONFIG_DIR', 'python3', script(), 'launch', UUID])
  const work = path.join(home, '.claude-work')
  writeRequest({ env: { CLAUDECODE: null, CLAUDE_CONFIG_DIR: work } }, 'bb0a6b62-1f0c-4d8f-9b4e-3c5d7a9e1b2f')
  new OpenRequests(host).check()
  assert.deepEqual(made[1].shellArgs, ['new-session', '-A', '-s', 'acme-weapons-bb0a6b62', '-c', project,
    'env', ...UNMARKED, `CLAUDE_CONFIG_DIR=${work}`, 'python3', script(work), 'launch', 'bb0a6b62-1f0c-4d8f-9b4e-3c5d7a9e1b2f'])
  made.splice(1, 1)
  host.hasTmux = () => false // none there: plain, ending with VS Code
  writeRequest({}, '73239255-5541-4fe5-a139-c1bcc509206e')
  new OpenRequests(host).check()
  assert.equal(made[1].shellPath, 'python3')
  host.platform = 'win32' // never on Windows
  host.hasTmux = () => true
  writeRequest({}, '0e0a6b62-1f0c-4d8f-9b4e-3c5d7a9e1b2f')
  new OpenRequests(host).check()
  assert.equal(made[2].shellPath, PYTHON)
})

test('tmux takes the folder from the terminal, never as text it would expand', () => {
  host.platform = 'linux'
  host.hasTmux = () => true
  const odd = path.join(project, 'x#(touch mark)')
  fs.mkdirSync(odd)
  writeRequest({ cwd: odd })
  new OpenRequests(host).check()
  assert.equal(made[0].cwd, odd)
  assert.ok(!made[0].shellArgs.join(' ').includes('#'))
})

test('a CLAUDE_CONFIG_DIR is used as the path that was checked', () => {
  writeRequest({ env: { CLAUDE_CONFIG_DIR: `${home}${path.sep}link${path.sep}..${path.sep}.claude-work` } })
  new OpenRequests(host).check()
  assert.deepEqual(made[0].env, { CLAUDE_CONFIG_DIR: path.join(home, '.claude-work'), NoDefaultCurrentDirectoryInExePath: '1' })
})

test('terminal name does not end in [id]', () => {
  writeRequest({ name: 'weapons [5061669f]' })
  new OpenRequests(host).check()
  assert.equal(made[0].name, 'Claude: weapons [5061669f] (opened)')
  assert.ok(!made[0].name.endsWith(' [5061669f]'))
  assert.ok(!made[0].name.endsWith(']'))
})

test('writes started and records opened after processId', async () => {
  let resolvePid
  host.window.createTerminal = options => {
    made.push(options)
    const terminal = { name: options.name, processId: new Promise(r => { resolvePid = r }), dispose() {} }
    host.window.terminals.push(terminal)
    return terminal
  }
  writeRequest()
  new OpenRequests(host).check()
  await tick()
  assert.equal(fs.existsSync(marker('started')), false)
  assert.deepEqual(recorded, [])
  resolvePid(4242)
  await tick()
  await tick()
  assert.equal(fs.readFileSync(marker('started'), 'utf8'), '4242')
  assert.deepEqual(recorded, [[UUID, folder, NOW]])
  assert.deepEqual(host.state.get('sinter.openedTerminals'), { 4242: { id: UUID, name: 'Claude: weapons (opened)' } })
  assert.equal(fs.existsSync(marker('claimed')), false)
  assert.equal(fs.existsSync(marker('failed')), false)
})

test('writes failed when processId is undefined', async () => {
  host.pid = undefined
  writeRequest()
  new OpenRequests(host).check()
  await tick()
  await tick()
  assert.ok(fs.existsSync(marker('failed')))
  assert.equal(fs.existsSync(marker('started')), false)
  assert.equal(fs.existsSync(marker('claimed')), false)
  assert.deepEqual(recorded, [])
  assert.equal(host.state.get('sinter.openedTerminals'), undefined)
})

test('writes failed when the terminal cannot be made', async () => {
  host.window.createTerminal = () => { throw new Error('no terminal') }
  writeRequest()
  new OpenRequests(host).check()
  await tick()
  assert.ok(fs.existsSync(marker('failed')))
  assert.equal(fs.existsSync(marker('claimed')), false)
})

test('a closed opened terminal leaves the map', async () => {
  writeRequest()
  const requests = new OpenRequests(host)
  requests.check()
  await tick()
  await tick()
  assert.deepEqual(host.state.get('sinter.openedTerminals'), { 4242: { id: UUID, name: 'Claude: weapons (opened)' } })
  await requests.terminalClosed(host.window.terminals[0])
  assert.deepEqual(host.state.get('sinter.openedTerminals'), {})
})

// ---- fix round 1 (task-6-review.md) ---------------------------------------------------------------------------------

const closeText = (at = new Date(NOW - 1_000).toISOString()) => JSON.stringify({ id: UUID, at })
const openOne = async () => {
  writeRequest()
  const requests = new OpenRequests(host)
  requests.check()
  await tick()
  await tick()
  return requests
}

test('review I1: a coordinator close of a tmux-wrapped terminal kills its tmux session, then disposes it', async () => {
  host.platform = 'linux'
  host.hasTmux = () => true
  const requests = await openOne()
  assert.deepEqual(host.state.get('sinter.openedTerminals'),
    { 4242: { id: UUID, name: 'Claude: weapons (opened)', tmux: 'acme-weapons-5061669f' } })
  assert.equal(await requests.closeAsked(closeText(), UUID, folder, () => true), true)
  assert.deepEqual(ran, [['tmux', ['kill-session', '-t', 'acme-weapons-5061669f'], [0]]]) // before dispose
  assert.equal(host.window.terminals[0].disposed, 1)
  assert.deepEqual(host.state.get('sinter.openedTerminals'), {})
})

test('T6-RR-m4: a failed tmux kill keeps the terminal and its map entry, says so, and answers false', async () => {
  host.platform = 'linux'
  host.hasTmux = () => true
  const requests = await openOne()
  const entry = { id: UUID, name: 'Claude: weapons (opened)', tmux: 'acme-weapons-5061669f' }
  host.exec = (file, args) => { ran.push([file, args]); return Promise.resolve(false) } // childProcess stand-in: kill fails
  said.length = 0
  assert.equal(await requests.closeAsked(closeText(), UUID, folder, () => true), false)
  assert.deepEqual(ran, [['tmux', ['kill-session', '-t', 'acme-weapons-5061669f']]])
  assert.equal(host.window.terminals[0].disposed, 0)
  assert.deepEqual(host.state.get('sinter.openedTerminals'), { 4242: entry })
  assert.deepEqual(forgotten, [])
  assert.deepEqual(said, ['Could not stop Claude: weapons (opened): not closed.'])
})

test('review I1: a plain opened terminal runs no tmux on close', async () => {
  const requests = await openOne()
  assert.deepEqual(host.state.get('sinter.openedTerminals'), { 4242: { id: UUID, name: 'Claude: weapons (opened)' } })
  await requests.closeAsked(closeText(), UUID, folder, () => true)
  assert.deepEqual(ran, [])
  assert.equal(host.window.terminals[0].disposed, 1)
})

test('review I4: a close the fresh board no longer marks auto close, or cannot read, closes nothing', async () => {
  const requests = await openOne()
  let checked = null
  host.recheck = (id, where) => { checked = [id, where, host.claimedNow]; return Promise.resolve(host.marked) }
  host.marked = false
  const claim = () => { host.claimedNow = true; return true }
  assert.equal(await requests.closeAsked(closeText(), UUID, folder, claim), true)
  assert.deepEqual(checked, [UUID, folder, true]) // after the claim
  assert.equal(host.window.terminals[0].disposed, 0)
  assert.deepEqual(said, ['Claude: weapons (opened) is no longer marked auto close: not closed.'])
  host.marked = null
  await requests.closeAsked(closeText(), UUID, folder, claim)
  assert.equal(host.window.terminals[0].disposed, 0)
  assert.equal(said[1], 'Could not check Claude: weapons (opened): not closed.')
  assert.deepEqual(forgotten, [])
})

test('review M1: a rejected workspaceState save still writes started and records opened', async () => {
  host.state.update = () => Promise.reject(new Error('state locked'))
  writeRequest()
  new OpenRequests(host).check()
  await tick()
  await tick()
  await tick()
  assert.equal(fs.readFileSync(marker('started'), 'utf8'), '4242')
  assert.deepEqual(recorded, [[UUID, folder, NOW]])
  assert.equal(fs.existsSync(marker('claimed')), false)
})

test('review M2: closeAsked answers false when no terminal of the id is here, and claims nothing', async () => {
  const requests = await openOne()
  host.window.terminals.length = 0 // ended unseen: its map entry stays
  let claimed = 0
  assert.equal(await requests.closeAsked(closeText(), UUID, folder, () => { claimed++; return true }), false)
  assert.equal(claimed, 0)
})

test('reopen of a closed route D session: its launch terminal, no request file, recorded opened when asked (review I2)', async () => {
  assert.equal(await new OpenRequests(host).reopen(UUID, 'weapons', project, folder, true), true)
  assert.equal(made.length, 1)
  assert.deepEqual([made[0].shellPath, ...made[0].shellArgs], [PYTHON, script(), 'launch', UUID])
  assert.equal(made[0].name, 'Claude: weapons (opened)')
  assert.equal(made[0].env.CLAUDECODE, null)
  assert.deepEqual(fs.readdirSync(folder), []) // no request, no marker
  assert.deepEqual(recorded.map(([id, where]) => [id, where]), [[UUID, folder]])
  assert.ok(new OpenRequests(host).holds(UUID)) // mapped: seen stamps and the coordinator's close reach it
  host.pid = undefined
  assert.equal(await new OpenRequests(host).reopen(UUID, 'weapons', project, folder, false), false)
  assert.deepEqual(said, ["Could not open weapons's terminal."])
})

test('final review I1: the launch terminal shows, focus kept, on a request and on a reopen; a failed show still runs', async () => {
  await openOne()
  assert.deepEqual(host.window.terminals[0].shown, [true]) // a first-run prompt (folder trust) never waits unseen
  await new OpenRequests(host).reopen(UUID, 'weapons', project, folder, false)
  assert.deepEqual(host.window.terminals[1].shown, [true])
  const made = host.window.createTerminal
  host.window.createTerminal = options => Object.assign(made(options), { show() { throw new Error('no panel') } })
  fs.rmSync(marker('started'))
  await openOne()
  assert.equal(fs.readFileSync(marker('started'), 'utf8'), '4242')
})

// ---- final review I2: a revived terminal (full quit + restart) runs under a new process id ----------------------------

const NAME = 'Claude: weapons (opened)'
const OTHER = 'bb0a6b62-1f0c-4d8f-9b4e-3c5d7a9e1b2f'
const revived = (pid, shellArgs, name = NAME) => ({ name, processId: Promise.resolve(pid), dispose() {},
  ...(shellArgs === undefined ? {} : { creationOptions: { name, shellPath: 'python', shellArgs } }) })
const tmuxArgs = id => ['new-session', '-A', '-s', 'acme-weapons-5061669f', '-c', project, 'env', ...UNMARKED, '-u', 'CLAUDE_CONFIG_DIR',
  'python3', script(), 'launch', id]

test('final review I2: a revived opened terminal is re-keyed by its launch argv and name: close and seen reach it', async () => {
  await host.state.update('sinter.openedTerminals', { 4242: { id: UUID, name: NAME } })
  const terminal = revived(5151, [script(), 'launch', UUID])
  host.window.terminals.push(terminal)
  const requests = new OpenRequests(host)
  assert.equal(await requests.terminalOf(UUID), terminal)
  assert.deepEqual(host.state.get('sinter.openedTerminals'), { 5151: { id: UUID, name: NAME } }) // the old id gone
  host.window.activeTerminal = terminal
  requests.terminalFocused(terminal)
  assert.equal(await requests.activeSession(), UUID)
})

test('final review I2: tmux argv (launch after env ...) rebinds; with no creationOptions, the one entry of its name does', async () => {
  const tmuxEntry = { id: UUID, name: NAME, tmux: 'acme-weapons-5061669f' }
  await host.state.update('sinter.openedTerminals', { 4242: tmuxEntry })
  const wrapped = revived(5151, tmuxArgs(UUID))
  host.window.terminals.push(wrapped)
  assert.equal(await new OpenRequests(host).sessionOf(wrapped), UUID)
  assert.deepEqual(host.state.get('sinter.openedTerminals'), { 5151: tmuxEntry })
  host.window.terminals.length = 0
  await host.state.update('sinter.openedTerminals', { 4242: { id: UUID, name: NAME } })
  const bare = revived(6161) // VS Code gave no creationOptions
  host.window.terminals.push(bare)
  assert.equal(await new OpenRequests(host).sessionOf(bare), UUID)
  assert.deepEqual(host.state.get('sinter.openedTerminals'), { 6161: { id: UUID, name: NAME } })
})

test('final review I2: a stranger never rebinds and the map stays', async () => {
  const kept = { 4242: { id: UUID, name: NAME } }
  await host.state.update('sinter.openedTerminals', kept)
  const requests = new OpenRequests(host)
  for (const stranger of [
    revived(5151, [script(), 'launch', OTHER]), // its name, another session's argv
    revived(5152, ['-NoLogo']), // its name, an argv naming no launch
    revived(5153, [script(), 'launch', UUID], 'Claude: ships (opened)'), // its argv, another name
    revived(4242, undefined, 'pwsh'), // the old process id came round again, another name
  ]) {
    host.window.terminals.length = 0
    host.window.terminals.push(stranger)
    assert.equal(await requests.sessionOf(stranger), null, `${stranger.name} ${stranger.creationOptions?.shellArgs}`)
  }
  host.window.terminals.length = 0
  const original = revived(4242, [script(), 'launch', UUID])
  const second = revived(5154, [script(), 'launch', UUID])
  host.window.terminals.push(original, second) // the old id's terminal still runs: never taken from it
  assert.equal(await requests.sessionOf(second), null)
  assert.equal(await requests.sessionOf(original), UUID)
  assert.deepEqual(host.state.get('sinter.openedTerminals'), kept)
  await host.state.update('sinter.openedTerminals', { 4242: { id: UUID, name: NAME }, 4343: { id: OTHER, name: NAME } })
  host.window.terminals.length = 0
  const bare = revived(6161) // no creationOptions and two sessions under its name: neither
  host.window.terminals.push(bare)
  assert.equal(await requests.sessionOf(bare), null)
})

test('a reused pid and name cannot redirect a close to another launch', async () => {
  const kept = { 4242: { id: UUID, name: NAME } }
  await host.state.update('sinter.openedTerminals', kept)
  const stranger = revived(4242, [script(), 'launch', OTHER])
  let disposed = 0, claims = 0
  stranger.dispose = () => { disposed++ }
  host.window.terminals.push(stranger)
  const requests = new OpenRequests(host)
  const taken = await requests.closeAsked(closeText(), UUID, folder, () => { claims++; return true })
  assert.deepEqual({ taken, claims, disposed }, { taken: false, claims: 0, disposed: 0 })
  assert.equal(await requests.sessionOf(stranger), null)
  assert.deepEqual(host.state.get('sinter.openedTerminals'), kept)
  assert.deepEqual(forgotten, [])
  assert.deepEqual(ran, [])
})

test('a name, stale pid or launch suffix alone never authorizes close or cleanup', async () => {
  const kept = { 4242: { id: UUID, name: NAME } }
  await host.state.update('sinter.openedTerminals', kept)
  const requests = new OpenRequests(host)
  const options = { cwd: project, shellPath: 'python', shellArgs: [script(), 'launch', UUID] }
  for (const creationOptions of [
    undefined, {}, { ...options, shellArgs: ['-NoLogo'] },
    { ...options, shellPath: 'other' }, { ...options, cwd: path.dirname(project) },
    { ...options, shellArgs: [path.join(project, 'sessions.py'), 'launch', UUID] },
    { ...options, shellArgs: [script(), 'launch', OTHER] },
    { ...options, shellArgs: [script(), 'launch', UUID].join(' ') },
  ]) {
    for (const pid of [4242, 5151]) {
      const stranger = { ...revived(pid), creationOptions, dispose: assert.fail }
      host.window.terminals = [stranger]
      assert.equal(await requests.closeAsked(closeText(), UUID, folder, assert.fail), false)
      await requests.terminalClosed(stranger)
      assert.deepEqual(host.state.get('sinter.openedTerminals'), kept)
    }
  }
  assert.deepEqual(ran, [])
  assert.deepEqual(forgotten, [])
})

test('a verified launch restored with a new pid can still close', async () => {
  for (const shellPath of [PYTHON, 'D:\\Python314\\python.exe', 'python']) { // PATH changed since; an older version's terminal
    await host.state.update('sinter.openedTerminals', { 4242: { id: UUID, name: NAME } })
    const target = revived(5151, [script(), 'launch', UUID])
    Object.assign(target.creationOptions, { cwd: project, shellPath })
    let disposed = 0
    target.dispose = () => { disposed++ }
    host.window.terminals = [target]
    assert.equal(await new OpenRequests(host).closeAsked(closeText(), UUID, folder, () => true), true)
    assert.equal(disposed, 1, shellPath)
    assert.deepEqual(host.state.get('sinter.openedTerminals'), {})
  }
})

test('a reused pid during the board check cannot close a replacement or erase its mapping', async () => {
  const requests = await openOne()
  const original = host.window.terminals[0]
  const kept = { 4242: { id: OTHER, name: NAME } }
  host.recheck = async () => { await host.state.update('sinter.openedTerminals', kept); return true }
  assert.equal(await requests.closeAsked(closeText(), UUID, folder, () => true), true)
  assert.equal(original.disposed, 0)
  await requests.terminalClosed(original)
  assert.deepEqual(host.state.get('sinter.openedTerminals'), kept)
  assert.deepEqual(forgotten, [])
})

test('a terminal removed, exited, refocused, retargeted or expired during the board check stays open', async () => {
  host.platform = 'linux'
  host.hasTmux = () => true
  const requests = await openOne()
  const target = host.window.terminals[0]
  const kept = host.state.get('sinter.openedTerminals')
  for (const change of [
    () => { host.window.terminals = [] },
    () => { target.processId = Promise.resolve(9001) },
    () => { target.exitStatus = { code: 0 } },
    () => { host.window.activeTerminal = target; host.window.state.focused = true },
    () => { target.creationOptions = { shellArgs: tmuxArgs(OTHER) } },
    () => { host.now = () => NOW + 60_000 },
    () => host.state.update('sinter.openedTerminals', { 4242: { ...kept[4242], tmux: 'some-other-target' } }),
  ]) {
    host.window.terminals = [target]
    target.processId = Promise.resolve(4242)
    host.window.activeTerminal = undefined
    host.now = () => NOW
    delete target.exitStatus
    delete target.creationOptions
    host.recheck = async () => { await change(); return true }
    assert.equal(await requests.closeAsked(closeText(), UUID, folder, () => true), true)
    assert.equal(target.disposed, 0)
    assert.deepEqual(ran, [])
    assert.deepEqual(forgotten, [])
  }
})

test('a mapping replaced while tmux returns is preserved', async () => {
  host.platform = 'linux'
  host.hasTmux = () => true
  const requests = await openOne()
  const kept = { 4242: { id: OTHER, name: NAME } }
  host.exec = async () => { await host.state.update('sinter.openedTerminals', kept); return true }
  assert.equal(await requests.closeAsked(closeText(), UUID, folder, () => true), true)
  assert.equal(host.window.terminals[0].disposed, 0)
  assert.deepEqual(host.state.get('sinter.openedTerminals'), kept)
  assert.deepEqual(forgotten, [])
})

test('a restored tmux launch needs the matching target, script and workspace', async () => {
  host.platform = 'linux'
  const original = { 4242: { id: UUID, name: NAME, tmux: 'acme-weapons-5061669f' } }
  await host.state.update('sinter.openedTerminals', original)
  const target = revived(4242, tmuxArgs(UUID))
  Object.assign(target.creationOptions, { cwd: project, shellPath: 'tmux' })
  host.window.terminals.push(target)
  const requests = new OpenRequests(host)
  for (const [index, word] of [[3, 'some-other-target'], [5, path.dirname(project)], [10, 'foreign.py']]) {
    const args = tmuxArgs(UUID)
    args[index] = word
    target.creationOptions.shellArgs = args
    assert.equal(await requests.closeAsked(closeText(), UUID, folder, assert.fail), false)
    assert.deepEqual(host.state.get('sinter.openedTerminals'), original)
  }
  target.creationOptions.shellArgs = tmuxArgs(UUID)
  assert.equal(await requests.closeAsked(closeText(), UUID, folder, () => true), true)
  assert.deepEqual(ran.map(([file, args]) => [file, args]), [['tmux', ['kill-session', '-t', original[4242].tmux]]])
  assert.deepEqual(host.state.get('sinter.openedTerminals'), {})
})

test('after its tmux session is killed, a terminal focused, exited or expired meanwhile is still closed and forgotten', async () => {
  host.platform = 'linux'
  host.hasTmux = () => true
  const requests = await openOne()
  const target = host.window.terminals[0]
  host.exec = async (file, args) => {
    ran.push([file, args])
    host.window.activeTerminal = target // the user clicks into it while tmux ends
    host.window.state.focused = true
    target.exitStatus = { code: 0 } // its tmux client ends with the session
    host.now = () => NOW + 60_000 // the ask is past its freshness by now
    return true
  }
  said.length = 0
  assert.equal(await requests.closeAsked(closeText(), UUID, folder, () => true), true)
  assert.deepEqual(ran, [['tmux', ['kill-session', '-t', 'acme-weapons-5061669f']]])
  assert.equal(target.disposed, 1)
  assert.deepEqual(host.state.get('sinter.openedTerminals'), {})
  assert.deepEqual(forgotten, [[UUID, folder]])
  assert.deepEqual(said, ['Closed Claude: weapons (opened), as the coordinator asked.'])
})

test('after its tmux session is killed, a terminal now running another process is left open and mapped', async () => {
  host.platform = 'linux'
  host.hasTmux = () => true
  const requests = await openOne()
  const target = host.window.terminals[0]
  const kept = host.state.get('sinter.openedTerminals')
  host.exec = async () => { target.processId = Promise.resolve(9001); return true }
  assert.equal(await requests.closeAsked(closeText(), UUID, folder, () => true), true)
  assert.equal(target.disposed, 0)
  assert.deepEqual(host.state.get('sinter.openedTerminals'), kept)
  assert.deepEqual(forgotten, [])
})

test('after its tmux session is killed, a terminal whose map entry is gone or whose pid cannot be read is still closed', async () => {
  host.platform = 'linux'
  host.hasTmux = () => true
  const requests = await openOne()
  const target = host.window.terminals[0]
  host.exec = async () => {
    await host.state.update('sinter.openedTerminals', {}) // the terminal closed with tmux: its entry already forgotten
    target.processId = { then(_resolve, reject) { reject(new Error('exited')) } }
    return true
  }
  said.length = 0
  assert.equal(await requests.closeAsked(closeText(), UUID, folder, () => true), true)
  assert.equal(target.disposed, 1)
  assert.deepEqual(host.state.get('sinter.openedTerminals'), {})
  assert.deepEqual(forgotten, [[UUID, folder]])
  assert.deepEqual(said, ['Closed Claude: weapons (opened), as the coordinator asked.'])
})

// Fault: Start runs the session on another account than the coordinator's, or the coordinator may later close it by itself.
test('an offer starts on its own account, as the user\'s terminal, and never quietly on another', async () => {
  const offer = { uuid: UUID, name: 'radar', why: 'due', model: 'opus', config: path.join(home, '.claude-work') }
  assert.equal(await new OpenRequests(host).startOffer(offer, project, folder), true)
  assert.deepEqual([made[0].shellArgs, made[0].cwd], [[script(offer.config), 'launch', '--offer', UUID], project])
  assert.deepEqual(made[0].env, { ...Object.fromEntries(OPEN_DROPPED_ENV.map(name => [name, null])),
    CLAUDE_CONFIG_DIR: offer.config, NoDefaultCurrentDirectoryInExePath: '1' })
  assert.deepEqual([recorded, forgotten], [[], [[UUID, folder]]])
  assert.equal(await new OpenRequests(host).startOffer({ ...offer, config: path.join(temp, 'planted') }, project, folder), false)
  assert.equal(made.length, 1)
  assert.match(said[0], /account folder .*planted/)
  host.env.CLAUDE_CONFIG_DIR = path.join(home, '.claude-other') // this window's own: a default-account offer never runs on it
  await new OpenRequests(host).startOffer({ ...offer, config: '' }, project, folder)
  assert.deepEqual([made[1].env.CLAUDE_CONFIG_DIR, made[1].shellArgs[0]], [null, script()])
  await new OpenRequests(host).startOffer({ ...offer, config: '', model: null, harness: 'Pi', adds: 'pi:radar' }, project, folder)
  assert.deepEqual(made.map(m => m.name), ['Claude: radar (opened)', 'Claude: radar (opened)', 'Pi: radar (opened)'])
  assert.deepEqual([made[2].shellArgs, made[2].env], [[script(), 'launch', '--offer', UUID], made[1].env])
  // The coordinator's seat for a new chat: the same press, in the project's main folder.
  await new OpenRequests(host).startOffer({ ...offer, name: 'chat 4f2a', config: '', model: null, harness: 'Codex', adds: '' }, project, folder)
  assert.deepEqual([made[3].name, made[3].cwd, made[3].shellArgs, made[3].env], ['Codex: chat 4f2a (opened)', project, made[2].shellArgs, made[1].env])
  // Only a question that said so hands on that the chat joins without a code.
  for (const letsIn of [true, false])
    await new OpenRequests(host).startOffer({ ...offer, config: '', model: null, harness: 'Codex', adds: '', letsIn }, project, folder)
  assert.deepEqual(made.slice(4).map(m => m.shellArgs), [[script(), 'launch', '--lets-in', '--offer', UUID], made[2].shellArgs])
  // A press that was written down: its line asks for that note, tmux or not.
  host.hasTmux = () => true
  for (const [platform, letsIn] of [['win32', false], ['win32', true], ['linux', true]]) {
    host.platform = platform
    await new OpenRequests(host).startOffer({ ...offer, config: '', model: null, harness: 'Codex', adds: '', letsIn }, project, folder, true)
    const words = ['launch', '--pressed', ...(letsIn ? ['--lets-in'] : []), '--offer', UUID]
    assert.deepEqual(made.at(-1).shellArgs.slice(-words.length), words)
    assert.equal(made.at(-1).shellPath === 'tmux', platform === 'linux')
  }
})

// Fault: a file in the board folder, which any chat can write, starts an offered session with no press.
test('no request file and no reopen carries the press; a revived Start terminal is still ours', async () => {
  writeRequest({ pressed: true, proved: true, letsIn: true, args: ['--pressed', '--lets-in', '--offer'] })
  const requests = new OpenRequests(host)
  requests.check()
  await requests.reopen(UUID, 'weapons', project, folder, true)
  assert.deepEqual(made.map(m => m.shellArgs), [[script(), 'launch', UUID], [script(), 'launch', UUID]])
  for (const [isOurs, ...words] of [[true, '--offer'], [true, '--lets-in', '--offer'], [true, '--pressed', '--offer'],
    [true, '--pressed', '--lets-in', '--offer'], [false, '--lets-in', '--pressed', '--offer'], [false, '--pressed']]) {
    await host.state.update('sinter.openedTerminals', { 4242: { id: UUID, name: NAME } })
    const terminal = revived(5151, [script(), 'launch', ...words, UUID])
    host.window.terminals = [terminal]
    assert.equal(await new OpenRequests(host).sessionOf(terminal), isOurs ? UUID : null, words.join())
  }
})
