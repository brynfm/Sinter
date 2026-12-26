// Run with VS Code's own Node (no Node on this machine):
//   ELECTRON_RUN_AS_NODE=1 "<VS Code>/Code.exe" --test sinter-extension/test/board.test.js sinter-extension/test/extension.test.js
// (name the files: this runner does not take a folder)
const { test } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const {
  parseData, pageHtml, themeScript, findFolder, freshNotices, noticeMessage, notifies, requestBody, requestName, terminalName, terminalFor, sessionOf,
  tmuxName, terminalOptions, terminalAsk, openAllTargets, tabOwner, seenMerge,
  askMatches, printable, projectFolder, sessionsScript, reopenAllowed, reopenRefused, closeAllowed, tabNames, clearLineKeys,
  resumeTerminalName, openGoneWarning, noOpenCommand, noOpenCommandAll, contributesCommand,
  targetFolder, sameFolder, focusAsk, FOCUS_ASK_SECONDS, findFolderAbove, restoredDidNotStart, capCommand, capWarning,
  CAP_USD_MOST, CAP_TERMINAL,
} = require('../board.js')

const data = { board: { projectName: 'Acme', sessions: [] }, error: null, mod: { writtenAt: '2026-10-13T20:00:00.000Z' } }
// The data file exactly as the mod writes it (coordinator/hooks/board.ts, dataScript).
const script = d => `window.__BOARD__ = ${JSON.stringify(d).replace(/<\//g, '<\\/')};\n`

test('parseData reads the data file the mod writes, an escaped </ included', () => {
  const withTag = { ...data, error: 'a </script> in a job' }
  assert.deepEqual(parseData(script(data)), data)
  assert.equal(parseData(script(withTag)).error, 'a </script> in a job')
})

test('parseData gives null for a file caught half-written, empty, or not the board', () => {
  const full = script(data)
  assert.equal(parseData(full.slice(0, full.length - 20)), null)
  assert.equal(parseData(''), null)
  assert.equal(parseData('window.__BOARD__ = 42;'), null)
  assert.equal(parseData('window.__BOARD__ = {"board": null};'), null)
})

const INDEX = [
  '<!doctype html>',
  '<html lang="en">',
  '<head>',
  '<meta charset="utf-8">',
  '<link rel="stylesheet" href="style.css">',
  '</head>',
  '<body>',
  '<main></main>',
  '<script src="board-data.js" data-board></script>',
  '<script src="app.js"></script>',
  '</body>',
  '</html>',
].join('\n')

const page = () =>
  pageHtml(INDEX, { styleUri: 'https://w/style.css', scriptUri: 'https://w/app.js', cspSource: 'https://w', nonce: 'N0nce' })

test('pageHtml points the page at the webview copies of its stylesheet and script', () => {
  const html = page()
  assert.match(html, /<link rel="stylesheet" href="https:\/\/w\/style\.css">/)
  assert.match(html, /<script nonce="N0nce" src="https:\/\/w\/app\.js"><\/script>/)
  assert.doesNotMatch(html, /href="style\.css"/)
})

test('pageHtml drops the data script: the side bar posts the data in', () => {
  assert.doesNotMatch(page(), /board-data\.js/)
})

test('pageHtml adds a content policy: only its own script, its own styles and its own fonts', () => {
  const html = page()
  const csp = /<meta http-equiv="Content-Security-Policy" content="([^"]+)">/.exec(html)
  assert.ok(csp, 'no content policy')
  assert.ok(html.indexOf(csp[0]) < html.indexOf('<link'), 'the policy must come before anything it governs')
  const rules = Object.fromEntries(csp[1].split(';').map(r => r.trim()).filter(Boolean).map(r => {
    const [name, ...values] = r.split(/\s+/)
    return [name, values]
  }))
  assert.deepEqual(rules['default-src'], ["'none'"])
  assert.deepEqual(rules['script-src'], ["'nonce-N0nce'"])
  assert.deepEqual(rules['style-src'], ['https://w'])
  assert.deepEqual(rules['font-src'], ['https://w'])
  assert.deepEqual(rules['img-src'], ['https://w', 'data:'])
  // D-F16: no host but the webview's own.
  const hosts = Object.values(rules).flat().filter(value => /^https?:/.test(value))
  assert.deepEqual([...new Set(hosts)], ['https://w'])
})

test('the board and roadmap pages name no third-party URL: the font is local (D-F16)', () => {
  const fs = require('node:fs')
  const coordinator = path.join(__dirname, '..', '..', 'coordinator')
  for (const file of ['dashboard/index.html', 'dashboard/style.css', 'roadmap/index.html', 'roadmap/style.css']) {
    assert.doesNotMatch(fs.readFileSync(path.join(coordinator, file), 'utf8'), /https?:\/\//, file)
  }
  // local() matches a face's full or PostScript name, never the family (CSS Fonts 4): the bundled files' name table.
  for (const file of ['dashboard/style.css', 'roadmap/style.css']) {
    const style = fs.readFileSync(path.join(coordinator, file), 'utf8')
    assert.match(style, /@font-face \{ font-family: "JetBrains Mono"; src: local\("JetBrains Mono Regular"\), local\("JetBrainsMono-Regular"\), url\([^)]*JetBrainsMono-Regular\.ttf"\); font-weight: 400; \}/, file)
    assert.match(style, /@font-face \{ font-family: "JetBrains Mono"; src: local\("JetBrains Mono Bold"\), local\("JetBrainsMono-Bold"\), url\([^)]*JetBrainsMono-Bold\.ttf"\); font-weight: 700; \}/, file)
    // j308 P6: Inter for reading in dark/light, the same way (installed first, bundled copy second).
    assert.match(style, /@font-face \{ font-family: "Inter"; src: local\("Inter Regular"\), local\("Inter-Regular"\), url\([^)]*Inter-Regular\.ttf"\); font-weight: 400; \}/, file)
    assert.match(style, /@font-face \{ font-family: "Inter"; src: local\("Inter SemiBold"\), local\("Inter-SemiBold"\), url\([^)]*Inter-SemiBold\.ttf"\); font-weight: 600; \}/, file)
  }
})

test("pageHtml fits the coordinator mod's real page: every rewrite finds its line", () => {
  const fs = require('node:fs')
  const real = fs.readFileSync(path.join(__dirname, '..', '..', 'coordinator', 'dashboard', 'index.html'), 'utf8')
  const html = pageHtml(real, { styleUri: 'https://w/style.css', scriptUri: 'https://w/app.js', cspSource: 'https://w', nonce: 'N' })
  assert.match(html, /Content-Security-Policy/)
  assert.match(html, /href="https:\/\/w\/style\.css"/)
  assert.match(html, /<script nonce="N" src="https:\/\/w\/app\.js"><\/script>/)
  assert.doesNotMatch(html, /<script[^>]*board-data\.js/)
  assert.doesNotMatch(html, /<script src=/)
})

test('findFolder: the setting wins when set', () => {
  assert.equal(findFolder(['C:/a'], 'D:/board', () => false), 'D:/board')
})

test('findFolder: the first workspace folder with a board, else none', () => {
  const has = new Set([path.join('C:/b', '.claude', 'session-roles', 'dashboard', 'index.html')])
  const exists = p => has.has(p)
  assert.equal(findFolder(['C:/a', 'C:/b'], '', exists), path.join('C:/b', '.claude', 'session-roles', 'dashboard'))
  assert.equal(findFolder(['C:/a'], '', exists), null)
  assert.equal(findFolder([], '  ', exists), null)
})

const notice = (id, at = '2026-10-13T20:00:00.000Z') => ({ id, at, title: `t${id}`, text: `x${id}` })
const SINCE = Date.parse('2026-10-13T19:59:00.000Z')

test('freshNotices: the ones after the last shown, oldest first, none from before this window opened', () => {
  const notices = [notice(3), notice(1, '2026-10-13T19:00:00.000Z'), notice(2)]
  assert.deepEqual(freshNotices(notices, { since: SINCE, shown: 0 }), { fresh: [notice(2), notice(3)], last: 3 })
  assert.deepEqual(freshNotices(notices, { since: SINCE, shown: 2 }), { fresh: [notice(3)], last: 3 })
  assert.deepEqual(freshNotices(notices, { since: SINCE, shown: 3 }), { fresh: [], last: 3 })
})

test('freshNotices: numbers that went back (the mod lost its count) start over by time alone', () => {
  assert.deepEqual(freshNotices([notice(1), notice(2)], { since: SINCE, shown: 40 }), { fresh: [notice(1), notice(2)], last: 2 })
})

test('freshNotices: no notices, or junk, is nothing new', () => {
  assert.deepEqual(freshNotices(undefined, { since: SINCE, shown: 5 }), { fresh: [], last: 5 })
  assert.deepEqual(freshNotices([{ id: 'x' }, null], { since: SINCE, shown: 5 }), { fresh: [], last: 5 })
})

test('notifies: in a remote window by default; always or never when set so', () => {
  assert.equal(notifies('remote', 'ssh-remote'), true)
  assert.equal(notifies('remote', undefined), false)
  assert.equal(notifies(undefined, 'ssh-remote'), true)
  assert.equal(notifies('always', undefined), true)
  assert.equal(notifies('never', 'ssh-remote'), false)
})

test("requestBody: a control's click as the request file holds it, its time added; anything out of range is nothing", () => {
  const at = 1791316800000
  assert.deepEqual(requestBody({ type: 'request', atOnce: 4 }, at), { at, atOnce: 4 })
  assert.deepEqual(requestBody({ type: 'request', total: null }, at), { at, total: null })
  assert.deepEqual(requestBody({ type: 'request', total: 12, weekDays: 7 }, at), { at, total: 12, weekDays: 7 })
  assert.deepEqual(requestBody({ type: 'request', total: 246 }, at), { at, total: 246 }) // j159: no ceiling the CLI lacks
  for (const bad of [
    { type: 'request' }, { type: 'open', atOnce: 4 }, null, { type: 'request', atOnce: 0 }, { type: 'request', atOnce: 21 },
    { type: 'request', atOnce: 2.5 }, { type: 'request', atOnce: '4' }, { type: 'request', total: 2.5 },
    { type: 'request', total: 0 }, { type: 'request', total: 1e300 }, { type: 'request', weekDays: 6 }, { type: 'request', weekDays: true },
  ]) assert.equal(requestBody(bad, at), null, JSON.stringify(bad))
  // The page never sets the time; the extension's own clock does.
  assert.deepEqual(requestBody({ type: 'request', atOnce: 4, at: 1 }, at), { at, atOnce: 4 })
})

test("requestBody: the day's mode (j104), autonomous with the total it needs; any other word is nothing", () => {
  const at = 1791316800000
  assert.deepEqual(requestBody({ type: 'request', mode: 'auto', total: 8 }, at), { at, mode: 'auto', total: 8 })
  assert.deepEqual(requestBody({ type: 'request', mode: 'normal' }, at), { at, mode: 'normal' })
  for (const mode of ['fast', true, null, 'Auto']) assert.equal(requestBody({ type: 'request', mode }, at), null, String(mode))
})

test('requestBody: a kind field is never a request file (j438: Set cap types a command instead)', () => {
  const at = 1791316800000
  assert.equal(requestBody({ type: 'request', kind: 'pi-cap', provider: 'anthropic', usd: 25.5 }, at), null)
  assert.equal(requestBody({ type: 'request', kind: 'other', provider: 'anthropic', usd: 5 }, at), null)
  assert.equal(requestBody({ type: 'request', kind: 'pi-cap', atOnce: 4 }, at), null)
})

test('capCommand (j438): pi models budget for the terminal, unrun; quoted for the platform; cents printed', () => {
  const win = 'C:\\Users\\Ann Lee\\.claude\\skills\\sessions\\sessions.py'
  const posix = '/home/ann lee/.claude/skills/sessions/sessions.py'
  assert.equal(capCommand('anthropic', 25.5, 'python', win, 'win32'),
    `python "${win}" pi models budget anthropic --monthly-usd 25.50`)
  assert.equal(capCommand('anthropic', 25.5, 'python3', posix, 'linux'),
    `python3 '${posix}' pi models budget anthropic --monthly-usd 25.50`)
  assert.equal(capCommand('open-ai.v2_x', 0, 'python', win, 'win32'),
    `python "${win}" pi models budget open-ai.v2_x --monthly-usd 0.00`)
  assert.equal(capCommand('anthropic', CAP_USD_MOST, 'python', win, 'win32'),
    `python "${win}" pi models budget anthropic --monthly-usd ${CAP_USD_MOST}.00`)
  assert.equal(capCommand('anthropic', 0.1 + 0.2, 'python', win, 'win32'),
    `python "${win}" pi models budget anthropic --monthly-usd 0.30`) // float noise is cents
})

test('capCommand (j438): a provider or usd that could break out of the command, or no cap, is null', () => {
  const win = 'C:\\Users\\Ann\\.claude\\skills\\sessions\\sessions.py'
  const cap = (provider, usd) => capCommand(provider, usd, 'python', win, 'win32')
  for (const provider of ['a;b', 'a b', "a'b", 'a"b', 'a\nb', 'a$(x)', 'a`x`', '-a', '', 'Anthropic', 'a&b', 'a|b', 7, null])
    assert.equal(cap(provider, 5), null, JSON.stringify(provider))
  for (const usd of [NaN, Infinity, -Infinity, -1, CAP_USD_MOST + 0.01, 1.005, 12.345, '5', null, undefined])
    assert.equal(cap('anthropic', usd), null, String(usd))
})

test('capCommand (j438): a python or script path the quoting cannot hold is null', () => {
  const good = 'C:\\Users\\Ann\\.claude\\skills\\sessions\\sessions.py'
  assert.equal(capCommand('anthropic', 5, 'py thon', good, 'win32'), null)
  assert.equal(capCommand('anthropic', 5, 'python;x', good, 'win32'), null)
  for (const bad of ['C:\\a\u201db\\sessions.py', 'C:\\a!b\\sessions.py', 'C:\\a\u2018b\\sessions.py', 'C:\\a"b\\sessions.py', 'C:\\a$b\\sessions.py', 'C:\\a`b\\sessions.py', 'C:\\a%b%\\sessions.py', 'C:\\a\nb\\sessions.py', ''])
    assert.equal(capCommand('anthropic', 5, 'python', bad, 'win32'), null, JSON.stringify(bad))
  for (const bad of ['/home/a\\b/sessions.py', '/home/a\u2019b/sessions.py', "/home/a'b/sessions.py", '/home/a\nb/sessions.py'])
    assert.equal(capCommand('anthropic', 5, 'python3', bad, 'linux'), null, JSON.stringify(bad))
})

test('capWarning (j438): names the values Set cap refused', () => {
  const text = capWarning('a;b', 1.005)
  assert.ok(text.includes('"a;b"') && text.includes('1.005') && text.includes(String(CAP_USD_MOST)), text)
  assert.ok(capWarning('x'.repeat(500), 5).length < 300)
  assert.equal(CAP_TERMINAL, 'Sinter: set cap')
})

test('requestBody accepts a valid account request', () => {
  const at = 1791316800000
  const account = a => requestBody({ type: 'request', account: a }, at)
  for (const plan of ['teams-standard', 'teams-premium'])  // the user, 2026-10-22: Claude Team seats
    assert.deepEqual(account({ action: 'set', anchor: 32400, plan }), { at, account: { action: 'set', anchor: 32400, plan } })
  assert.deepEqual(account({ action: 'track', anchor: 381600, plan: 'max' }),
    { at, account: { action: 'track', anchor: 381600, plan: 'max' } })
  assert.deepEqual(account({ action: 'moved', anchor: 0, into: 604799 }), { at, account: { action: 'moved', anchor: 0, into: 604799 } })
  assert.deepEqual(account({ action: 'set', anchor: 32400, plan: 'ultra', size: 12.5, name: 'Home' }),
    { at, account: { action: 'set', anchor: 32400, plan: 'ultra', size: 12.5, name: 'Home' } })
  for (const action of ['notNow', 'never', 'reset', 'retire'])
    assert.deepEqual(account({ action, anchor: 60 }), { at, account: { action, anchor: 60 } })
  // j74: the old keys (Max 5x, Max 20x before the rename) are read as the new ones, so an old page still works.
  assert.deepEqual(account({ action: 'track', anchor: 381600, plan: 'max5x' }),
    { at, account: { action: 'track', anchor: 381600, plan: 'max' } })
  assert.deepEqual(account({ action: 'set', anchor: 32400, plan: 'max20x' }), { at, account: { action: 'set', anchor: 32400, plan: 'ultra' } })
  // Only the fields the request takes are written.
  assert.deepEqual(account({ action: 'never', anchor: 60, at: 1, extra: 'x' }), { at, account: { action: 'never', anchor: 60 } })
})

test('requestBody refuses a bad action, anchor, plan, size, name, or account mixed with other keys', () => {
  const at = 1791316800000
  const good = { action: 'track', anchor: 381600, plan: 'pro' }
  for (const bad of [
    { ...good, action: 'delete' }, { ...good, action: undefined }, { ...good, action: 'notnow' },
    { ...good, anchor: -1 }, { ...good, anchor: 604800 }, { ...good, anchor: 1.5 }, { ...good, anchor: '60' }, { ...good, anchor: undefined },
    { ...good, plan: 'max10x' }, { ...good, plan: 'Max' }, { ...good, plan: null }, { ...good, size: 0 }, { ...good, size: 101 }, { ...good, size: '5' },
    { ...good, size: NaN }, { ...good, name: '' }, { ...good, name: '   ' }, { ...good, name: 'x'.repeat(41) }, { ...good, name: 5 },
    { ...good, into: 604800 }, { ...good, into: 'x' }, null, 'track', [],
  ]) assert.equal(requestBody({ type: 'request', account: bad }, at), null, JSON.stringify(bad))
  assert.equal(requestBody({ type: 'request', account: good, atOnce: 4 }, at), null)
  assert.equal(requestBody({ type: 'request', account: good, weekDays: 7 }, at), null)
  assert.equal(requestBody({ type: 'request', account: good, mode: 'auto' }, at), null)
})

test('requestBody: the level hint kept is true and alone; it never names a level', () => {
  const at = 1791316800000
  assert.deepEqual(requestBody({ type: 'request', levelKeep: true }, at), { at, levelKeep: true })
  for (const over of [{ levelKeep: false }, { levelKeep: 'full' }, { levelKeep: true, level: 'full' }, { levelKeep: true, pace: true },
    { levelKeep: true, account: { action: 'never', anchor: 60 } }, { setLevel: 'full' }])
    assert.equal(requestBody({ type: 'request', ...over }, at), null, JSON.stringify(over))
})

test('requestName: oldest first by name, as sessions.py reads them, and unique within a millisecond', () => {
  assert.match(requestName(1791316800000), /^1791316800000-[0-9a-f]{4}\.json$/)
  assert.ok(requestName(1791316800000) < requestName(1791316800001))
})

// ---- Terminals and asks (stage C) ------------------------------------------------------------------------------------

const GUNS = '5061669f-b8b8-4b80-be10-20554cbb8a6c'
const CO = '73239255-5541-4fe5-a139-c1bcc509206e'
const ASK = { id: 1, run: 'git push', why: 'pushing needs you', at: '2026-10-14T09:00:00Z' }
const asking = {
  board: {
    sessions: [{ name: 'guns', id: GUNS, shortId: '5061669f', asks: [ASK] }],
    coordinator: { name: 'coordinator', id: CO, asks: [{ ...ASK, id: 2 }] },
  },
  mod: { writtenAt: '2026-10-14T09:01:00Z' },
}

test("terminalName: the session's name and its short id in brackets; an unnamed one the id alone", () => {
  assert.equal(terminalName({ name: 'guns', shortId: '5061669f' }), 'guns [5061669f]')
  assert.equal(terminalName({ name: null, shortId: '5061669f' }), '[5061669f]')
})

test('terminalFor: by the short id at the end, through a rename; never by a shared name, a longer id, or no space', () => {
  const terminals = [{ name: 'pwsh' }, { name: 'guns [aaaa1111]' }, { name: 'guns two [bbbb2222]' }, { name: '[cccc3333]' },
    { name: 'x [aaaa1111x]' }, { name: 'x[dddd4444]' }]
  assert.equal(terminalFor(terminals, 'aaaa1111'), terminals[1])
  assert.equal(terminalFor(terminals, 'bbbb2222'), terminals[2])
  assert.equal(terminalFor(terminals, 'cccc3333'), terminals[3])
  assert.equal(terminalFor(terminals, 'dddd4444'), null)
  assert.equal(terminalFor([{ name: 'renamed [aaaa1111]' }], 'aaaa1111').name, 'renamed [aaaa1111]')
  assert.equal(terminalFor(terminals, ''), null)
  assert.equal(terminalFor(undefined, 'aaaa1111'), null)
})

test('sessionOf: a session or the coordinator on the data, with a short id; null when absent', () => {
  assert.deepEqual(sessionOf(asking, GUNS), { id: GUNS, name: 'guns', shortId: '5061669f' })
  assert.deepEqual(sessionOf(asking, CO), { id: CO, name: 'coordinator', shortId: '73239255' })
  assert.equal(sessionOf(asking, 'nobody'), null)
  assert.equal(sessionOf(null, GUNS), null)
  // A coordinator outside Claude: its id is a role member's, so no terminal, command, tab or chat is ever its own.
  const name = 'codex-0a1b2c3d (guns lead, Codex)'
  const lead = harness => ({ board: { ...asking.board, coordinator: { name, id: 'codex-0a1b2c3d', running: true, harness, asks: [ASK] } } })
  const inCodex = lead('codex')
  assert.equal(sessionOf(inCodex, 'codex-0a1b2c3d'), null)
  assert.equal(askMatches(inCodex, 'codex-0a1b2c3d', ASK), null)
  assert.equal(chatTarget(inCodex, `Coordinator \u00b7 ${name}`, 'Claude Code'), null)
  assert.deepEqual(openAllTargets(inCodex, [name, 'guns'], null).map(t => t.id), [GUNS])
  assert.equal(tabOwner(inCodex, name), null)
  assert.equal(sessionOf(inCodex, GUNS).name, 'guns')
  assert.equal(sessionOf(lead('claude'), 'codex-0a1b2c3d').name, name)
})

test('askMatches: the session only when the latest data holds that ask equal in id, time and command (S12)', () => {
  assert.equal(askMatches(asking, GUNS, { id: 1, at: ASK.at, run: ASK.run }).name, 'guns')
  assert.equal(askMatches(asking, CO, { id: 2, at: ASK.at, run: ASK.run }).name, 'coordinator')
  for (const changed of [{ id: 1, at: ASK.at, run: 'git push --force' }, { id: 1, at: '2026-10-14T09:05:00Z', run: ASK.run },
    { id: 2, at: ASK.at, run: ASK.run }, null, { id: '1', at: ASK.at, run: ASK.run }])
    assert.equal(askMatches(asking, GUNS, changed), null, JSON.stringify(changed))
  assert.equal(askMatches({ board: { sessions: [{ name: 'guns', id: GUNS, shortId: '5061669f' }] } }, GUNS, ASK), null)
  assert.equal(askMatches(null, GUNS, ASK), null)
})

test('printable: 1-1000 printable ASCII characters, as sessions.py ask takes them (S13)', () => {
  assert.equal(printable('Scripts\\gates.ps1 -All'), true)
  assert.equal(printable(' !"#$%&\'()*+,-./09:;<=>?@AZ[\\]^_`az{|}~'), true)
  assert.equal(printable('x'.repeat(1000)), true)
  for (const bad of ['', '   ', 'a\tb', 'a\nb', 'a\rb', 'a\x1bb', 'a\x7fb', 'café', 'a;b', 'x'.repeat(1001), null, 42])
    assert.equal(printable(bad), false, JSON.stringify(bad))
})

test('projectFolder: the workspace folder holding the board, the deepest one; else three folders up from it', () => {
  const root = path.join(path.sep, 'Dev', 'Acme')
  const board = path.join(root, '.claude', 'session-roles', 'dashboard')
  assert.equal(projectFolder(board, [path.join(path.sep, 'Dev', 'Other'), root]), root)
  assert.equal(projectFolder(board, [path.join(path.sep, 'Dev'), root]), root)
  assert.equal(projectFolder(board, [path.join(path.sep, 'Dev', 'AcmeX')]), root)
  assert.equal(projectFolder(board, []), root)
})

// ---- Reopen (stage D) ------------------------------------------------------------------------------------------------

test('sessionsScript: the installed skill under CLAUDE_CONFIG_DIR, else ~/.claude; python, or python3 off Windows', () => {
  const home = path.join(path.sep, 'Users', 'robin')
  assert.deepEqual(sessionsScript({}, 'win32', home),
    { python: 'python', script: path.join(home, '.claude', 'skills', 'sessions', 'sessions.py') })
  assert.deepEqual(sessionsScript({ CLAUDE_CONFIG_DIR: path.join(path.sep, 'cfg') }, 'linux', home),
    { python: 'python3', script: path.join(path.sep, 'cfg', 'skills', 'sessions', 'sessions.py') })
})

test('reopenAllowed: only a session the latest board lists as not running, and not open in a Claude tab here', () => {
  const closed = { board: { sessions: [], notRunning: [{ id: GUNS, name: 'weapons', open: 1, doing: null }] } }
  assert.deepEqual(reopenAllowed(closed, GUNS, []), { ok: true, name: 'weapons' })
  assert.deepEqual(reopenAllowed(closed, GUNS, ['ships']), { ok: true, name: 'weapons' })
  assert.deepEqual(reopenAllowed(closed, GUNS, ['weapons']), { ok: true, name: 'weapons', restored: 'weapons' }) // j433
  assert.deepEqual(reopenAllowed(closed, GUNS, ['weap…', 'weapons']), { ok: false, why: 'More than one Claude tab here could be weapons: bring its tab to the front by hand.' })
  assert.deepEqual(reopenAllowed(closed, CO, []), { ok: false, why: 'That session is not on the board as closed: look again.' })
  assert.deepEqual(reopenAllowed(null, GUNS, []), { ok: false, why: 'That session is not on the board as closed: look again.' })
  const unnamed = { board: { notRunning: [{ id: GUNS, name: null }] } }
  assert.deepEqual(reopenAllowed(unnamed, GUNS, ['anything']), { ok: true, name: '5061669f' })
})

test('reopenAllowed: a session whose conversation file is gone is refused with the recover-prompt way out (j157)', () => {
  const lost = { board: { sessions: [], notRunning: [{ id: GUNS, name: 'weapons', transcriptGone: true }] } }
  assert.deepEqual(reopenAllowed(lost, GUNS, []),
    { ok: false, why: `Its conversation file is gone: sessions.py recover-prompt ${GUNS} rebuilds a starting prompt, or forget it.` })
  const unnamed = { board: { notRunning: [{ id: GUNS, name: null, transcriptGone: true }] } }
  assert.equal(reopenAllowed(unnamed, GUNS, []).ok, false)
  const kept = { board: { notRunning: [{ id: GUNS, name: 'weapons', transcriptGone: false }] } }
  assert.deepEqual(reopenAllowed(kept, GUNS, []), { ok: true, name: 'weapons' })
})

test('reopenAllowed: a closed session only in closedBars (no work, so not in notRunning) reopens too (j161)', () => {
  const bars = { board: { sessions: [], notRunning: [], closedBars: [{ id: GUNS, name: 'weapons', space: null, work: 0, ready: 0, openMe: false }] } }
  assert.deepEqual(reopenAllowed(bars, GUNS, []), { ok: true, name: 'weapons' })
  assert.deepEqual(reopenAllowed(bars, GUNS, ['weapons']), { ok: true, name: 'weapons', restored: 'weapons' }) // j433
  assert.deepEqual(reopenAllowed(bars, CO, []), { ok: false, why: 'That session is not on the board as closed: look again.' })
  const older = { board: { sessions: [], notRunning: [] } }
  assert.equal(reopenAllowed(older, GUNS, []).ok, false)
})

// j404 task 7: a session `sessions.py open` started in a VS Code terminal tab (board `terminalTab`) comes back with
// that tab; a Claude tab would be a second copy of it.
test('reopen skips a vscode-route session: a closed one reopens as its launch terminal, a running one stays', () => {
  const gone = { board: { sessions: [], notRunning: [{ id: GUNS, name: 'weapons', open: 1, doing: null, terminalTab: true }] } }
  assert.deepEqual(reopenAllowed(gone, GUNS, []), { ok: true, name: 'weapons', terminal: true }) // never a Claude tab
  const bars = { board: { sessions: [], notRunning: [], closedBars: [{ id: GUNS, name: 'weapons', space: null, work: 0, ready: 0, openMe: false, terminalTab: true }] } }
  assert.deepEqual(reopenAllowed(bars, GUNS, []), { ok: true, name: 'weapons', terminal: true })
  const inConsole = { board: { sessions: [], notRunning: [{ id: GUNS, name: 'weapons', open: 1, doing: null }] } }
  assert.deepEqual(reopenAllowed(inConsole, GUNS, []), { ok: true, name: 'weapons' })
  assert.equal(reopenRefused('weapons', true, 'running'), 'weapons runs in its terminal tab: open it there.')
  assert.equal(reopenRefused('weapons', false, 'running'), 'weapons is running somewhere: not opened here.')
  assert.equal(reopenRefused('weapons', true, ''), 'Could not tell whether weapons is running: not opened.')
})

// Ledger 4a M1: a closed session sharing a running one's name shows `open me` until adopted or forgotten; the refusal
// names that cause and the way out, before the tab check (the running one's tab would read as "open already").
test('reopenAllowed: a running session of the same name refuses with the cause and the fix', () => {
  const twin = { board: { sessions: [{ id: CO, name: 'weapons' }], notRunning: [{ id: GUNS, name: 'weapons', open: 1, doing: null }] } }
  const why = 'weapons: a running session has the same name; adopt or forget the old one.'
  assert.deepEqual(reopenAllowed(twin, GUNS, []), { ok: false, why })
  assert.deepEqual(reopenAllowed(twin, GUNS, ['weapons']), { ok: false, why })
  const bars = { board: { sessions: [{ id: CO, name: 'weapons' }], notRunning: [], closedBars: [{ id: GUNS, name: 'weapons', space: null, work: 0, ready: 0, openMe: false }] } }
  assert.deepEqual(reopenAllowed(bars, GUNS, []), { ok: false, why })
  const other = { board: { sessions: [{ id: CO, name: 'ships' }], notRunning: [{ id: GUNS, name: 'weapons' }] } }
  assert.deepEqual(reopenAllowed(other, GUNS, []), { ok: true, name: 'weapons' })
  const unnamed = { board: { sessions: [{ id: CO, name: null }], notRunning: [{ id: GUNS, name: null }] } }
  assert.deepEqual(reopenAllowed(unnamed, GUNS, []), { ok: true, name: '5061669f' })
})

// j433: after a VS Code restart Claude Code restores its tabs, named, their sessions not running: the reopen revives that
// tab (`restored`: its label) once state says not running, never a new open. Only one tab no other session could own.
test('reopenAllowed: a Claude tab of its name here is a restored tab to revive; two, or one another session could own, refused', () => {
  const closed = { board: { sessions: [], notRunning: [{ id: GUNS, name: 'weapons', open: 1, doing: null }] } }
  assert.deepEqual(reopenAllowed(closed, GUNS, ['ships', 'weapons']), { ok: true, name: 'weapons', restored: 'weapons' })
  assert.deepEqual(reopenAllowed(closed, GUNS, ['weap…']), { ok: true, name: 'weapons', restored: 'weap…' })
  const bars = { board: { sessions: [], notRunning: [], closedBars: [{ id: GUNS, name: 'weapons', openMe: false }] } }
  assert.deepEqual(reopenAllowed(bars, GUNS, ['weapons']), { ok: true, name: 'weapons', restored: 'weapons' })
  assert.deepEqual(reopenAllowed(closed, GUNS, ['weapons', 'weap…']),
    { ok: false, why: 'More than one Claude tab here could be weapons: bring its tab to the front by hand.' })
  const kin = { board: { sessions: [{ id: CO, name: 'weaponry' }], notRunning: [{ id: GUNS, name: 'weapons' }] } }
  assert.deepEqual(reopenAllowed(kin, GUNS, ['weap…']),
    { ok: false, why: "weapons's tab could be another session's: bring it to the front by hand." })
  assert.deepEqual(reopenAllowed(kin, GUNS, ['weapons']), { ok: true, name: 'weapons', restored: 'weapons' })
  const coordinated = { board: { coordinator: { id: CO, name: 'weapons lead' }, sessions: [], notRunning: [{ id: GUNS, name: 'weapons' }] } }
  assert.equal(reopenAllowed(coordinated, GUNS, ['weapons…']).ok, false)
  // review M3 (j404 review I2): route D's session reopens only as its launch terminal, never a Claude tab: the old refusal
  const terminal = { board: { sessions: [], notRunning: [{ id: GUNS, name: 'weapons', terminalTab: true }] } }
  assert.deepEqual(reopenAllowed(terminal, GUNS, ['weapons']), { ok: false, why: 'weapons is open in this window already.' })
  assert.deepEqual(reopenAllowed(terminal, GUNS, ['weapons', 'weap…']), { ok: false, why: 'weapons is open in this window already.' })
  const terminalBar = { board: { sessions: [], notRunning: [], closedBars: [{ id: GUNS, name: 'weapons', terminalTab: true }] } }
  assert.deepEqual(reopenAllowed(terminalBar, GUNS, ['weap…']), { ok: false, why: 'weapons is open in this window already.' })
  assert.deepEqual(reopenAllowed(terminal, GUNS, ['ships']), { ok: true, name: 'weapons', terminal: true })
  assert.equal(reopenRefused('weapons', false, 'running', true), 'weapons is open in this window already.')
  assert.equal(reopenRefused('weapons', false, '', true), 'Could not tell whether weapons is running: not opened.')
  assert.equal(restoredDidNotStart('weapons'), "weapons's restored tab did not start: close it, then reopen weapons.")
})

// ---- Close (j161 Part 3): one idle session's Claude tab, only when nothing could make it the wrong tab ---------------
const SHIPS = 'aa11bb22-0000-4000-8000-000000000001'
const closeBoard = (over = {}, extra = {}) => ({ board: {
  coordinator: { name: 'coordinator', id: CO, running: true },
  sessions: [{ id: GUNS, name: 'weapons', canClose: true, ...over }, { id: SHIPS, name: 'ships yard', canClose: false }],
  notRunning: [], closedBars: [], ...extra,
} })

test('test_close_only_can_close: closeAllowed takes only a running row with canClose, never the coordinator', () => {
  assert.deepEqual(closeAllowed(closeBoard(), GUNS, ['weapons', 'ships yard']), { ok: true, name: 'weapons', label: 'weapons' })
  assert.deepEqual(closeAllowed(closeBoard(), GUNS, ['weap…']), { ok: true, name: 'weapons', label: 'weap…' })
  assert.deepEqual(closeAllowed(closeBoard({ canClose: false }), GUNS, ['weapons']),
    { ok: false, why: 'weapons has work or was busy lately: not closed.' })
  assert.deepEqual(closeAllowed(closeBoard({ canClose: undefined }), GUNS, ['weapons']).ok, false)
  assert.deepEqual(closeAllowed(closeBoard(), SHIPS, ['ships yard']).ok, false)
  assert.deepEqual(closeAllowed(closeBoard(), CO, ['coordinator']),
    { ok: false, why: 'The coordinator is never closed from here.' })
  assert.deepEqual(closeAllowed(closeBoard(), 'gone-id', ['weapons']),
    { ok: false, why: 'That session is not on the board as running: look again.' })
  assert.deepEqual(closeAllowed(null, GUNS, ['weapons']),
    { ok: false, why: 'That session is not on the board as running: look again.' })
  assert.deepEqual(closeAllowed(closeBoard(), GUNS, ['ships yard']), { ok: false, why: 'weapons is not open in this window.' })
  assert.deepEqual(closeAllowed(closeBoard({ name: null }), GUNS, ['weapons']),
    { ok: false, why: '5061669f has no name yet, so its Claude tab cannot be found.' })
})

test('test_close_refuses_ambiguous_label: a cut label another session could own, or two tabs that could be it, close nothing', () => {
  const twin = { sessions: [{ id: GUNS, name: 'weapons', canClose: true }, { id: SHIPS, name: 'weapons two', canClose: false }] }
  assert.deepEqual(closeAllowed(closeBoard({}, twin), GUNS, ['weap…']),
    { ok: false, why: "weapons's tab could be another session's: close it by hand." })
  assert.deepEqual(closeAllowed(closeBoard({}, twin), GUNS, ['weapons']), { ok: true, name: 'weapons', label: 'weapons' })
  assert.deepEqual(closeAllowed(closeBoard(), GUNS, ['weapons', 'weap…']),
    { ok: false, why: 'More than one Claude tab here could be weapons: close it by hand.' })
  // A closed session's tab may still be open: its name counts too.
  const bar = { closedBars: [{ id: 'old', name: 'weapons old', space: null, work: 0, ready: 0, openMe: false }] }
  assert.equal(closeAllowed(closeBoard({}, bar), GUNS, ['weap…']).ok, false)
  const sameName = { sessions: [{ id: GUNS, name: 'weapons', canClose: true }, { id: SHIPS, name: 'weapons', canClose: false }] }
  assert.equal(closeAllowed(closeBoard({}, sameName), GUNS, ['weapons']).ok, false)
})

test("test_close_refuses_coordinator_label: a tab label the coordinator's name also fits closes nothing", () => {
  const co = { coordinator: { name: 'weapons lead', id: CO, running: true } }
  assert.deepEqual(closeAllowed(closeBoard({}, co), GUNS, ['weap…']),
    { ok: false, why: "weapons's tab could be the coordinator's: close it by hand." })
  const same = { coordinator: { name: 'weapons', id: CO, running: true } }
  assert.deepEqual(closeAllowed(closeBoard({}, same), GUNS, ['weapons']),
    { ok: false, why: "weapons's tab could be the coordinator's: close it by hand." })
  assert.equal(closeAllowed(closeBoard({}, co), GUNS, ['weapons', 'weapons lead']).ok, true)
})

test('tabNames: a tab label names a session, whole or as Claude Code shortens it', () => {
  assert.equal(tabNames('weapons', 'weapons'), true)
  assert.equal(tabNames('weap…', 'weapons'), true)
  assert.equal(tabNames('weapons two', 'weapons'), false)
  assert.equal(tabNames('…', 'weapons'), false)
})

test("tmuxName: project and session name in plain characters, so `tmux ls` reads; the short id when no name is usable", () => {
  assert.equal(tmuxName('Acme', { name: 'flight', shortId: 'b14be18e' }), 'acme-flight')
  assert.equal(tmuxName('Acme', { name: 'gates & perf', shortId: '5fef6f9f' }), 'acme-gates-perf')
  assert.equal(tmuxName('Acme', { name: null, shortId: 'b14be18e' }), 'acme-b14be18e')
  assert.equal(tmuxName('Acme', { name: '???', shortId: 'b14be18e' }), 'acme-b14be18e')
  assert.equal(tmuxName(null, { name: 'v1.2: maps', shortId: 'b14be18e' }), 'claude-v1-2-maps')
})

test("terminalOptions: with tmux, attach to the session's tmux session or make it in the project folder; else a plain shell", () => {
  const s = { name: 'flight', shortId: 'b14be18e' }
  assert.deepEqual(terminalOptions(s, 'Acme', '/home/robin/dev/acme', true), {
    name: 'flight [b14be18e]', cwd: '/home/robin/dev/acme', shellPath: 'tmux',
    shellArgs: ['new-session', '-A', '-s', 'acme-flight', '-c', '/home/robin/dev/acme'],
  })
  assert.deepEqual(terminalOptions(s, 'Acme', '/home/robin/dev/acme', false), {
    name: 'flight [b14be18e]', cwd: '/home/robin/dev/acme', env: { NoDefaultCurrentDirectoryInExePath: '1' } })
  assert.deepEqual(terminalOptions(s, 'Acme', undefined, true).shellArgs, ['new-session', '-A', '-s', 'acme-flight'])
})

test("terminalOptions: tmux gets no text it would expand, neither a folder's nor the board data's", () => {
  const args = terminalOptions({ name: null, shortId: '#(touch mark)' }, 'Acme#(x)', '/dev/a#(touch mark)', true).shellArgs
  assert.deepEqual(args, ['new-session', '-A', '-s', 'acme-x-touch-mark'])
})

test("terminalAsk: a fresh ask gives its session; stale, from the future, or not one gives null; mid-write undefined", () => {
  const now = Date.parse('2026-10-16T09:00:00.000Z')
  const ask = (at, id = 'a1b2') => JSON.stringify({ id, at })
  assert.equal(terminalAsk(ask('2026-10-16T08:59:45.000Z'), now), 'a1b2')
  assert.equal(terminalAsk(ask('2026-10-16T08:59:29.000Z'), now), null)
  assert.equal(terminalAsk(ask('2026-10-16T09:00:06.000Z'), now), null)
  assert.equal(terminalAsk(ask('not a time'), now), null)
  assert.equal(terminalAsk(ask('2026-10-16T08:59:45.000Z', 7), now), null)
  assert.equal(terminalAsk('null', now), null)
  assert.equal(terminalAsk('{"id": "a1b2", "at"', now), undefined)
})

test("terminalAsk reads the coordinator's reopen.json too (j161): toISOString with milliseconds, same 30 s rule", () => {
  const now = Date.parse('2026-10-13T20:00:30.000Z')
  const reopen = at => JSON.stringify({ id: '2a9d8f32-98b6-4e76-ba4f-4ad78c78bccc', at })
  assert.equal(terminalAsk(reopen('2026-10-13T20:00:00.750Z'), now), '2a9d8f32-98b6-4e76-ba4f-4ad78c78bccc')
  assert.equal(terminalAsk(reopen('2026-10-13T20:00:00.000Z'), now), null)
})

test('openAllTargets: board sessions with a tab here, coordinator first, closed ones too, the front tab last', () => {
  const d = { board: {
    coordinator: { name: 'coordinator', id: 'c' },
    sessions: [{ name: 'guns', id: 'g' }, { name: 'ships', id: 's' }, { name: 'elsewhere', id: 'e' }],
    notRunning: [{ name: 'flight', id: 'f' }, { name: null, id: 'n' }],
  } }
  const labels = ['ships', 'guns', 'flight', 'coordinator', 'a file.ts']
  assert.deepEqual(openAllTargets(d, labels, null).map(t => t.id), ['c', 'g', 's', 'f'])
  assert.deepEqual(openAllTargets(d, labels, 'guns').map(t => t.id), ['c', 's', 'f', 'g'])
  assert.deepEqual(openAllTargets(null, labels, null), [])
})

// Spec G4: a session titled like a shell command never rides inside a printed command; an odd id gives a placeholder.
const INJECTED_NAMES = ['x" & calc & "', '$(calc)', '`calc`', 'calc' + String.fromCharCode(10) + '$(calc)',
  'x' + String.fromCharCode(0x2018) + '; calc; ' + String.fromCharCode(0x2019)]
const fragmentsOf = name => name.split(String.fromCharCode(10)).join(' ').split(' ').filter(piece => piece && piece !== '"')
test('reopenAllowed: its commands name a lost or unstarted session by its id, never by its name', () => {
  for (const name of INJECTED_NAMES) {
    const lost = reopenAllowed({ board: { sessions: [], notRunning: [{ id: GUNS, name, transcriptGone: true }] } }, GUNS, []).why
    const unstarted = reopenAllowed({ board: { sessions: [], notRunning: [{ id: GUNS, name, opened: 'did not start' }] } }, GUNS, []).why
    assert.ok(lost.includes(`sessions.py recover-prompt ${GUNS} `), lost)
    assert.ok(unstarted.includes(`sessions.py forget ${GUNS} `), unstarted)
    for (const text of [lost, unstarted]) for (const piece of fragmentsOf(name)) assert.ok(!text.includes(piece), `${piece} in ${text}`)
  }
  const odd = 'x;calc'
  assert.ok(reopenAllowed({ board: { notRunning: [{ id: odd, name: 'w', transcriptGone: true }] } }, odd, []).why
    .includes('sessions.py recover-prompt <its id> '))
})

// j404 Task 4 review I1: an opened session that did not start has no conversation to open: never reopened, never opened.
test('reopenAllowed refuses a did-not-start entry', () => {
  const unstarted = { board: { sessions: [], notRunning: [{ id: GUNS, name: 'weapons', open: 0, doing: null, parent: CO, opened: 'did not start' }] } }
  assert.deepEqual(reopenAllowed(unstarted, GUNS, []),
    { ok: false, why: `It did not start: nothing to reopen; sessions.py forget ${GUNS} clears it.` })
  const started = { board: { sessions: [], notRunning: [{ id: GUNS, name: 'weapons', open: 0, doing: null, parent: CO, opened: 'running' }] } }
  assert.deepEqual(reopenAllowed(started, GUNS, []), { ok: true, name: 'weapons' })
})

test('open all never picks a did-not-start entry', () => {
  const d = { board: {
    sessions: [{ name: 'guns', id: 'g' }],
    notRunning: [{ name: 'flight', id: 'f', opened: 'did not start' }, { name: 'ships', id: 's', opened: 'running' }],
  } }
  assert.deepEqual(openAllTargets(d, ['flight', 'guns', 'ships'], null).map(t => t.id), ['g', 's'])
  assert.deepEqual(openAllTargets(d, ['flight', 'guns'], 'flight').map(t => t.id), ['g'])
})

test('openAllTargets: a cut-short tab label two sessions could own opens neither (a guess could start a second copy)', () => {
  const d = { board: { coordinator: null, sessions: [{ name: 'guns', id: 'g' }, { name: 'guns two', id: 'g2' }, { name: 'ships yard', id: 's' }] } }
  assert.deepEqual(openAllTargets(d, ['guns\u2026', 'ships\u2026'], null).map(t => t.id), ['s'])
  assert.deepEqual(openAllTargets(d, ['guns', 'guns\u2026'], null).map(t => t.id), ['g'])
})

// j209: the tab in front is stamped seen only for the one board session owning its label (openAllTargets' rule).
test('tabOwner: the one board session a tab label names; none for a label two could own, or no board', () => {
  const d = { board: { coordinator: { name: 'coordinator', id: 'c' },
    sessions: [{ name: 'guns', id: 'g' }, { name: 'guns two', id: 'g2' }, { name: 'ships yard', id: 's' }],
    notRunning: [{ name: 'flight', id: 'f' }] } }
  assert.equal(tabOwner(d, 'guns'), 'g')
  assert.equal(tabOwner(d, 'ships\u2026'), 's')
  assert.equal(tabOwner(d, 'guns\u2026'), null)
  assert.equal(tabOwner(d, 'coordinator'), 'c')
  assert.equal(tabOwner(d, 'a file.ts'), null)
  assert.equal(tabOwner(null, 'guns'), null)
  assert.equal(tabOwner({ board: { sessions: [{ name: 'guns', id: 'g' }, { name: 'guns', id: 'h' }] } }, 'guns'), null)
  // review M3: a tab in front is a running session's; a closed one of the same name never makes it ambiguous
  assert.equal(tabOwner(d, 'flight'), null)
  assert.equal(tabOwner({ board: { sessions: [{ name: 'guns', id: 'g' }], notRunning: [{ name: 'guns', id: 'old' }] } }, 'guns'), 'g')
})

test('seenMerge: the id stamped now, the others kept, entries over 30 days or not a stamp dropped (j209)', () => {
  const now = Date.parse('2026-10-06T20:00:00.000Z')
  const day = 24 * 3_600_000
  const old = JSON.stringify({ b: new Date(now - 2 * day).toISOString(), c: new Date(now - 31 * day).toISOString(), d: 5, e: 'soon' })
  assert.deepEqual(JSON.parse(seenMerge(old, 'a', now)), { a: '2026-10-06T20:00:00.000Z', b: '2026-10-04T20:00:00.000Z' })
  for (const text of [null, '{not json', '["a list"]', 'null'])
    assert.deepEqual(JSON.parse(seenMerge(text, 'a', now)), { a: '2026-10-06T20:00:00.000Z' }, String(text))
})

test("requestBody: the day's pace switch is a boolean, else nothing (j440)", () => {
  const at = 1791316800000
  assert.deepEqual(requestBody({ type: 'request', pace: true }, at), { at, pace: true })
  assert.deepEqual(requestBody({ type: 'request', pace: false }, at), { at, pace: false })
  for (const pace of ['on', 1, null]) assert.equal(requestBody({ type: 'request', pace }, at), null, String(pace))
})

// j442: a run click empties the line first, so the command lands clean whatever was typed there; never Enter. The keys
// were measured through ConPTY (PowerShell 5.1, cmd, Git Bash): a half-typed line, cursor mid-line, gone.
test('clearLineKeys: Ctrl+End, Ctrl+Home for a Windows console; Ctrl+E, Ctrl+U for a readline shell, and off Windows', () => {
  const windows = '\x1b[1;5F\x1b[1;5H'
  const readline = '\x05\x15'
  for (const shell of [null, undefined, '', 'pwsh', 'powershell', 'PowerShell', 'cmd', 'Command Prompt',
    'C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe', 'C:\\Program Files\\PowerShell\\7\\pwsh.exe'])
    assert.equal(clearLineKeys('win32', shell), windows, String(shell))
  for (const shell of ['bash', 'gitbash', 'Git Bash', 'C:\\Program Files\\Git\\bin\\bash.exe', 'zsh', 'fish', 'sh', 'wsl',
    'wsl.exe', 'tmux'])
    assert.equal(clearLineKeys('win32', shell), readline, shell)
  for (const [platform, shell] of [['linux', null], ['linux', 'pwsh'], ['linux', 'bash'], ['linux', '/usr/bin/zsh'],
    ['linux', 'tmux'], ['darwin', null], ['darwin', 'zsh']])
    assert.equal(clearLineKeys(platform, shell), readline, `${platform} ${shell}`)
})

test('noticeMessage: a command link in session text stays plain text (security scan F2)', () => {
  const vscodeLink = /\[([^\]]+)\]\(((?:https?:\/\/|command:|file:)[^\)\s]+)(?: (["'])(.+?)(\3))?\)/gi // its parseLinkedText, 1.x
  const message = noticeMessage({ title: 'a [x](command:workbench.action.reloadWindow)', text: 'see [y](https://e.test "t")' })
  assert.equal(message, 'a [x] (command:workbench.action.reloadWindow): see [y] (https://e.test "t")')
  assert.equal(vscodeLink.test(message), false)
})

test('themeScript: the three Sinter themes by name; another light theme is light, another dark one Sinter', () => {
  const theme = (name, light) => themeScript(name, light).match(/"(.*)"/)[1]
  assert.equal(theme('Sinter', false), 'sinter')
  assert.equal(theme('Sinter Light', true), 'light')
  assert.equal(theme('Sinter Dark', false), 'dark')
  assert.equal(theme('Default Light Modern', true), 'light')
  assert.equal(theme('Default Dark Modern', false), 'sinter')
})

test('the side bar leaves out theme.js: it reads VS Code itself', () => {
  const html = pageHtml('<head></head><script src="theme.js"></script><script src="app.js"></script>', { styleUri: 's', scriptUri: 'a', cspSource: 'c', nonce: 'n' })
  assert.ok(!html.includes('theme.js'))
})

test('resumeTerminalName (j347 D3): name or short id, never a name terminalFor takes for the session terminal', () => {
  const session = { id: GUNS, name: 'weapons', shortId: GUNS.slice(0, 8) }
  assert.equal(resumeTerminalName(session), 'Claude: weapons (resumed)')
  assert.equal(resumeTerminalName({ ...session, name: null }), 'Claude: 5061669f (resumed)')
  assert.equal(terminalFor([{ name: resumeTerminalName(session) }], session.shortId), null)
  assert.equal(terminalFor([{ name: resumeTerminalName({ ...session, name: null }) }], session.shortId), null)
})

test('the dropped open command texts name the Claude Code version (j347 D3)', () => {
  assert.equal(openGoneWarning('2.9.0'),
    'Claude Code 2.9.0 dropped the command Sinter opens sessions with: sessions open in a terminal instead.')
  assert.equal(noOpenCommand('2.9.0', 'weapons'), 'Claude Code 2.9.0 has no open command: weapons cannot be brought forward.')
})

test('contributesCommand (j347 I1): package.json lists the command among its contributed commands', () => {
  const pkg = { contributes: { commands: [{ command: 'a.b' }, { command: 'claude-vscode.editor.open' }] } }
  assert.equal(contributesCommand(pkg, 'claude-vscode.editor.open'), true)
  assert.equal(contributesCommand(pkg, 'x.y'), false)
  for (const odd of [null, undefined, {}, { contributes: null }, { contributes: { commands: 'x' } }, { contributes: { commands: [null] } }])
    assert.equal(contributesCommand(odd, 'claude-vscode.editor.open'), false)
  assert.equal(noOpenCommandAll('2.9.0'), 'Claude Code 2.9.0 has no open command: open the tabs by hand.')
})

// ---- j348: a session whose tab lives in another window: its space's folder, the focus ask -----------------------------

test('findFolder never looks above a workspace folder; findFolderAbove finds the nearest board above one, none from an agent worktree', () => {
  const board = root => path.join(root, '.claude', 'session-roles', 'dashboard')
  const has = new Set([path.join(board('C:/p'), 'index.html')])
  const exists = p => has.has(p)
  const home = path.resolve('C:/home/me')
  assert.equal(findFolder([path.join('C:/p', 'ships')], '', exists), null)
  assert.equal(findFolderAbove([path.join('C:/p', 'ships')], exists, home), board('C:/p'))
  assert.equal(findFolderAbove([path.join('C:/p', 'a', 'b')], exists, home), board('C:/p'))
  assert.equal(findFolderAbove(['C:/q'], exists, home), null)
  assert.equal(findFolderAbove([path.join('C:/p', '.claude', 'worktrees', 'agent-1')], exists, home), null)
  assert.equal(findFolderAbove([path.join('C:/p', '.claude', 'worktrees', 'agent-1', 'sub')], exists, home), null)
  assert.equal(findFolderAbove([path.join('C:/p', '.Claude', 'Worktrees', 'agent-1')], exists, home), null)
  assert.equal(findFolderAbove([path.join('C:/p', '.claude', 'worktrees', 'agent-1'), path.join('C:/p', 'ships')], exists, home), board('C:/p'))
})

test('findFolderAbove stops below the stop folder (home) and never looks in it, above it or in a drive root', () => {
  const board = root => path.join(root, '.claude', 'session-roles', 'dashboard')
  const home = path.resolve('C:/home/me')
  const probed = []
  const at = folders => p => {
    probed.push(p)
    return folders.some(f => p === path.join(board(f), 'index.html'))
  }
  const ships = path.join(home, 'proj', 'ships')
  assert.equal(findFolderAbove([ships], at([path.join(home, 'proj')]), home), board(path.join(home, 'proj')))
  probed.length = 0
  assert.equal(findFolderAbove([ships], at([home]), home), null)
  assert.equal(findFolderAbove([ships], at([path.resolve('C:/home')]), home), null)
  assert.equal(findFolderAbove([ships], at([path.resolve('C:/')]), home), null)
  for (const p of probed) assert.ok(p.startsWith(path.join(home, 'proj')), p) // nothing at or above the stop looked at
  assert.equal(findFolderAbove([home], at([path.resolve('C:/home')]), home), null) // a window on the stop itself
  assert.equal(findFolderAbove([path.resolve('C:/home/MY/proj')], at([path.resolve('C:/home/MY')]), path.resolve('C:/home/my'), 'win32'), null)
  probed.length = 0
  assert.equal(findFolderAbove([path.resolve('D:/x/y')], at([path.resolve('D:/')]), home), null) // outside home: drive root never
  assert.equal(probed.some(p => p === path.join(board(path.resolve('D:/')), 'index.html')), false)
  assert.equal(findFolderAbove([path.resolve('D:/x/y')], at([path.resolve('D:/x')]), home), board(path.resolve('D:/x')))
})

const SHIPS_ID = '5061669f-b8b8-4b80-be10-20554cbb8a6c'
const spaced = (row, spaces) => ({ ...data, board: { projectName: 'Acme', sessions: [], notRunning: [], closedBars: [], ...row, spaces } })
const BOARD_AT = path.join('C:/p', '.claude', 'session-roles', 'dashboard')

test('targetFolder: the first folder of the session space, against the project the board sits in', () => {
  const spaces = [{ name: 'Fleet', purpose: '', sessions: ['guns'], folders: ['ships', 'docks'] }]
  const running = spaced({ sessions: [{ id: SHIPS_ID, name: 'guns', space: 'Fleet' }] }, spaces)
  assert.equal(targetFolder(running, SHIPS_ID, BOARD_AT), path.resolve('C:/p', 'ships'))
  const closed = spaced({ notRunning: [{ id: SHIPS_ID, name: 'guns', open: 0, doing: null, space: 'Fleet' }] }, spaces)
  assert.equal(targetFolder(closed, SHIPS_ID, BOARD_AT), path.resolve('C:/p', 'ships'))
  const bar = spaced({ closedBars: [{ id: SHIPS_ID, name: 'guns', space: 'Fleet', work: 0, ready: 0, openMe: false }] }, spaces)
  assert.equal(targetFolder(bar, SHIPS_ID, BOARD_AT), path.resolve('C:/p', 'ships'))
  const absolute = spaced({ sessions: [{ id: SHIPS_ID, name: 'guns', space: 'Fleet' }] },
    [{ name: 'Fleet', purpose: '', sessions: [], folders: [path.resolve('D:/elsewhere')] }])
  assert.equal(targetFolder(absolute, SHIPS_ID, BOARD_AT), path.resolve('D:/elsewhere'))
})

test('targetFolder: no space, an unknown space, no folders, no session or no data: none', () => {
  const spaces = [{ name: 'Fleet', purpose: '', sessions: [], folders: [] }]
  assert.equal(targetFolder(spaced({ sessions: [{ id: SHIPS_ID, name: 'guns', space: null }] }, spaces), SHIPS_ID, BOARD_AT), null)
  assert.equal(targetFolder(spaced({ sessions: [{ id: SHIPS_ID, name: 'guns', space: 'Fleet' }] }, spaces), SHIPS_ID, BOARD_AT), null)
  assert.equal(targetFolder(spaced({ sessions: [{ id: SHIPS_ID, name: 'guns', space: 'Other' }] }, spaces), SHIPS_ID, BOARD_AT), null)
  assert.equal(targetFolder(spaced({ sessions: [{ id: SHIPS_ID, name: 'guns', space: 'Fleet' }] }, undefined), SHIPS_ID, BOARD_AT), null)
  assert.equal(targetFolder(spaced({}, spaces), SHIPS_ID, BOARD_AT), null)
  assert.equal(targetFolder(null, SHIPS_ID, BOARD_AT), null)
})

test('sameFolder: one folder however written; case counts only off Windows and macOS', () => {
  assert.equal(sameFolder(path.join('C:/p', 'ships'), path.join('C:/p', 'x', '..', 'ships'), process.platform), true)
  assert.equal(sameFolder(path.resolve('C:/p/ships'), path.resolve('C:/p/ships') + path.sep, process.platform), true)
  assert.equal(sameFolder(path.resolve('C:/p/Ships'), path.resolve('C:/p/ships'), 'win32'), true)
  assert.equal(sameFolder(path.resolve('C:/p/Ships'), path.resolve('C:/p/ships'), 'linux'), false)
  assert.equal(sameFolder(path.resolve('C:/p/Ships'), path.resolve('C:/p/ships'), 'darwin'), true) // macOS disks: case-blind
  assert.equal(sameFolder(path.resolve('C:/p/ships'), path.resolve('C:/p/docks'), 'win32'), false)
})

test('focusAsk: id and folder while younger than FOCUS_ASK_SECONDS; expired past twice that or not an ask; else null; undefined mid-write', () => {
  const now = Date.parse('2026-12-06T12:00:00.000Z')
  const ask = (at, extra = {}) => JSON.stringify({ id: SHIPS_ID, folder: 'C:/p/ships', at: new Date(at).toISOString(), ...extra })
  assert.equal(FOCUS_ASK_SECONDS, 60)
  assert.deepEqual(focusAsk(ask(now - 59_000), now), { id: SHIPS_ID, folder: 'C:/p/ships' })
  assert.equal(focusAsk(ask(now - 61_000), now), null)
  assert.equal(focusAsk(ask(now - 119_000), now), null)
  assert.equal(focusAsk(ask(now - 121_000), now), 'expired')
  assert.equal(focusAsk(ask(now + 60_000), now), null)
  assert.equal(focusAsk(ask(now, { folder: '' }), now), 'expired')
  assert.equal(focusAsk(ask(now, { folder: 7 }), now), 'expired')
  assert.equal(focusAsk(JSON.stringify({ id: SHIPS_ID, folder: 'C:/p' }), now), 'expired')
  assert.equal(focusAsk('null', now), 'expired')
  assert.equal(focusAsk('{"id": "', now), undefined)
})

// ---- j365: one reopen at a time across windows; j427: an asked reopen that did not start says why --------------------
const lockFs = require('node:fs')
const LOCK_ID = '73239255-5541-4fe5-a139-c1bcc509206e'
const { takeReopenLock, dropReopenLock, claimedRefusal, droppedAsk, REOPEN_HOLD_MS } = require('../board.js')

test('droppedAsk (j427 review m1): why terminalAsk dropped an ask (old, ahead, no time); null when it names no session', () => {
  const now = Date.parse('2026-10-16T09:00:00.000Z')
  const ask = (at, id = 'a1b2') => JSON.stringify({ id, at })
  assert.deepEqual(droppedAsk(ask('2026-10-16T08:59:15.000Z'), now),
    { id: 'a1b2', why: 'The ask was 45 s old when this window saw it (fresh: under 30 s): not opened.' })
  assert.equal(droppedAsk(ask('2026-10-16T07:00:00.000Z'), now).why,
    'The ask was 120 min old when this window saw it (fresh: under 30 s): not opened.')
  assert.equal(droppedAsk(ask('2026-10-16T09:00:06.000Z'), now).why, "The ask was 6 s ahead of this window's clock: not opened.")
  assert.equal(droppedAsk(ask('not a time'), now).why, 'The ask had no readable time: not opened.')
  assert.equal(droppedAsk(JSON.stringify({ id: 'a1b2' }), now).why, 'The ask had no readable time: not opened.')
  assert.equal(droppedAsk(ask('2026-10-16T08:59:15.000Z', 7), now), null)
  assert.equal(droppedAsk(ask('2026-10-16T08:59:15.000Z', ''), now), null)
  assert.equal(droppedAsk('null', now), null)
  assert.equal(droppedAsk('{"id": "', now), null)
})
// Review I1: each window's own lock, reopening/<id>/<at>-<pid>.lock; `lockAt(at, pid)` names one.
const withLockFolder = run => {
  const folder = lockFs.mkdtempSync(path.join(require('node:os').tmpdir(), 'reopen-lock-'))
  try {
    run(folder, (at, pid) => path.join(folder, 'reopening', LOCK_ID, `${at}-${pid}.lock`))
  } finally {
    lockFs.rmSync(folder, { recursive: true, force: true })
  }
}
const locksIn = folder => lockFs.readdirSync(path.join(folder, 'reopening', LOCK_ID)).sort()
const lockOf = file => JSON.parse(lockFs.readFileSync(file, 'utf8'))
const putLock = (file, text = '') => {
  lockFs.mkdirSync(path.dirname(file), { recursive: true })
  lockFs.writeFileSync(file, text)
}

test('takeReopenLock: none yet -> taken, its folder made, its own lock named by at and pid, holding {pid, at}', () =>
  withLockFolder((folder, lockAt) => {
    assert.equal(takeReopenLock(lockFs, folder, LOCK_ID, 1_000, 11), 'taken')
    assert.deepEqual(locksIn(folder), ['1000-11.lock'])
    assert.deepEqual(lockOf(lockAt(1_000, 11)), { pid: 11, at: 1_000 })
  }))

test('takeReopenLock: another window holds a fresh one -> held, its own removed, the other left; this window again -> taken', () =>
  withLockFolder(folder => {
    assert.equal(takeReopenLock(lockFs, folder, LOCK_ID, 1_000, 11), 'taken')
    assert.equal(takeReopenLock(lockFs, folder, LOCK_ID, 1_000 + REOPEN_HOLD_MS - 1, 22), 'held')
    assert.deepEqual(locksIn(folder), ['1000-11.lock'])
    assert.equal(takeReopenLock(lockFs, folder, LOCK_ID, 2_000, 11), 'taken')
    assert.deepEqual(locksIn(folder), ['2000-11.lock']) // its older own goes
  }))

test('takeReopenLock: a lock as old as the hold, or ahead by the hold, is removed and taken; ahead by less holds', () => {
  withLockFolder(folder => {
    assert.equal(takeReopenLock(lockFs, folder, LOCK_ID, 1_000, 11), 'taken')
    assert.equal(takeReopenLock(lockFs, folder, LOCK_ID, 1_000 + REOPEN_HOLD_MS, 22), 'taken')
    assert.deepEqual(locksIn(folder), [`${1_000 + REOPEN_HOLD_MS}-22.lock`])
  })
  withLockFolder((folder, lockAt) => {
    putLock(lockAt(5_000 + REOPEN_HOLD_MS, 33))
    assert.equal(takeReopenLock(lockFs, folder, LOCK_ID, 5_000, 44), 'taken')
    assert.deepEqual(locksIn(folder), ['5000-44.lock'])
  })
  withLockFolder((folder, lockAt) => {
    putLock(lockAt(5_000 + REOPEN_HOLD_MS - 1, 33))
    assert.equal(takeReopenLock(lockFs, folder, LOCK_ID, 5_000, 44), 'held')
    assert.deepEqual(locksIn(folder), [`${5_000 + REOPEN_HOLD_MS - 1}-33.lock`])
  })
})

test('takeReopenLock: a name that does not parse is timed by its mtime: fresh holds, past the hold is removed', () =>
  withLockFolder(folder => {
    const odd = path.join(folder, 'reopening', LOCK_ID, 'odd.lock')
    putLock(odd)
    assert.equal(takeReopenLock(lockFs, folder, LOCK_ID, Date.now(), 44), 'held')
    const old = (Date.now() - 2 * REOPEN_HOLD_MS) / 1000
    lockFs.utimesSync(odd, old, old)
    const now = Date.now()
    assert.equal(takeReopenLock(lockFs, folder, LOCK_ID, now, 44), 'taken')
    assert.deepEqual(locksIn(folder), [`${now}-44.lock`])
  }))

test("takeReopenLock: 1fcb6638's single reopening/<id>.lock is ignored and removed", () => withLockFolder(folder => {
  const single = path.join(folder, 'reopening', `${LOCK_ID}.lock`)
  putLock(single, JSON.stringify({ pid: 22, at: 1_000 }))
  assert.equal(takeReopenLock(lockFs, folder, LOCK_ID, 1_000, 11), 'taken')
  assert.equal(lockFs.existsSync(single), false)
}))

test('takeReopenLock: no lock can be written (its folder a file) -> taken, as before the lock', () => withLockFolder(folder => {
  lockFs.writeFileSync(path.join(folder, 'reopening'), '')
  assert.equal(takeReopenLock(lockFs, folder, LOCK_ID, 1_000, 11), 'taken')
}))

test('takeReopenLock: two windows take at once -> exactly one taken', () => withLockFolder(folder => {
  const results = []
  let raced = false
  // The other window takes whole between this one's mkdir and its create.
  const racing = {
    ...lockFs,
    openSync: (target, flags) => {
      if (!raced) {
        raced = true
        results.push(takeReopenLock(lockFs, folder, LOCK_ID, 1_000, 22))
      }
      return lockFs.openSync(target, flags)
    },
  }
  results.push(takeReopenLock(racing, folder, LOCK_ID, 1_000, 11))
  assert.equal(raced, true)
  assert.deepEqual(results, ['taken', 'held'])
  assert.deepEqual(locksIn(folder), ['1000-22.lock'])
}))

// Review I1 probe: the other window's whole take runs inside this one's first call of `hook` (real fs).
const interleaved = (folder, hook) => {
  const results = []
  let fired = false
  const racing = {
    ...lockFs,
    [hook]: (...args) => {
      if (!fired) {
        fired = true
        results.push(['B', takeReopenLock(lockFs, folder, LOCK_ID, 50_000, 22)])
      }
      return lockFs[hook](...args)
    },
  }
  results.push(['A', takeReopenLock(racing, folder, LOCK_ID, 50_000, 11)])
  assert.equal(fired, true)
  return results
}

test('takeReopenLock (review I1): the other window looks while this one is still writing its new lock -> one taken', () =>
  withLockFolder(folder => {
    assert.deepEqual(interleaved(folder, 'writeSync'), [['B', 'held'], ['A', 'taken']])
    assert.deepEqual(locksIn(folder), ['50000-11.lock'])
  }))

test('takeReopenLock (review I1): two windows clear one stale lock at once -> one taken, its fresh lock never removed', () =>
  withLockFolder((folder, lockAt) => {
    const stale = 50_000 - REOPEN_HOLD_MS - 1
    putLock(path.join(folder, 'reopening', `${LOCK_ID}.lock`), JSON.stringify({ pid: 99, at: stale })) // 1fcb6638's
    putLock(lockAt(stale, 99), JSON.stringify({ pid: 99, at: stale }))
    assert.deepEqual(interleaved(folder, 'unlinkSync'), [['B', 'held'], ['A', 'taken']])
    assert.deepEqual(locksIn(folder), ['50000-11.lock'])
  }))

test('dropReopenLock (review m3): removes only that take of this process; the session is free to another window', () =>
  withLockFolder(folder => {
    assert.equal(takeReopenLock(lockFs, folder, LOCK_ID, 1_000, 11), 'taken')
    dropReopenLock(lockFs, folder, LOCK_ID, 999, 11)
    dropReopenLock(lockFs, folder, LOCK_ID, 1_000, 12)
    assert.deepEqual(locksIn(folder), ['1000-11.lock'])
    dropReopenLock(lockFs, folder, LOCK_ID, 1_000, 11)
    assert.deepEqual(locksIn(folder), [])
    assert.equal(takeReopenLock(lockFs, folder, LOCK_ID, 1_001, 22), 'taken')
  }))

test('claimedRefusal: the claim of that id kept, its reason and moment added on one line; another id or unreadable -> null', () => {
  const at = '2026-12-10T02:05:00.000Z'
  const claim = JSON.stringify({ id: LOCK_ID, at })
  const now = Date.parse('2026-12-10T02:05:03.000Z')
  assert.deepEqual(JSON.parse(claimedRefusal(claim, LOCK_ID, 'tests is open in this window already.', now)),
    { id: LOCK_ID, at, refused: 'tests is open in this window already.', refusedAt: '2026-12-10T02:05:03.000Z' })
  const many = JSON.parse(claimedRefusal(claim, LOCK_ID, '  Could not open tests:\n  no such   command  ', now))
  assert.equal(many.refused, 'Could not open tests: no such command')
  assert.ok(JSON.parse(claimedRefusal(claim, LOCK_ID, 'x'.repeat(1_000), now)).refused.length <= 300)
  assert.equal(claimedRefusal(JSON.stringify({ id: 'other', at }), LOCK_ID, 'why', now), null)
  assert.equal(claimedRefusal('{"id": "', LOCK_ID, 'why', now), null)
  assert.equal(claimedRefusal('null', LOCK_ID, 'why', now), null)
})

const { chatTarget, chatOpener } = require('../board.js')

test('chatTarget: one Claude session or the coordinator by the exact Workspace title, else nothing', () => {
  const sessions = [{ id: 's1', name: 'Review' }, { id: 's2', name: 'Design' }, { id: 's3', name: 'Design' }, { id: 's4', name: null }]
  const latest = { board: { coordinator: { id: 'c1', name: 'Lead' }, sessions } }
  assert.deepEqual(chatTarget(latest, 'Review', 'Claude Code'), { id: 's1', name: 'Review' })
  assert.equal(chatTarget(latest, 'review', 'Claude Code'), null) // exact only
  assert.equal(chatTarget(latest, 'Design', 'Claude Code'), null) // two sessions share it
  assert.equal(chatTarget(latest, 'Session', 'Claude Code'), null) // an unnamed session's fallback title
  assert.equal(chatTarget(latest, 'Gone', 'Claude Code'), null)
  for (const source of ['Pi', 'Codex', 'Antigravity', '']) assert.equal(chatTarget(latest, 'Review', source), null)
  assert.deepEqual(chatTarget(latest, 'Coordinator · Lead', 'Claude Code'), { id: 'c1', name: 'Lead' })
  assert.equal(chatTarget(latest, 'Coordinator · Other', 'Claude Code'), null)
  assert.equal(chatTarget(latest, 'Lead', 'Claude Code'), null) // the coordinator is titled as one
  assert.equal(chatTarget({ board: { coordinator: null, sessions } }, 'Coordinator', 'Claude Code'), null)
  assert.equal(chatTarget({ board: null }, 'Review', 'Claude Code'), null)
  assert.equal(chatTarget(null, 'Review', 'Claude Code'), null)
  assert.equal(chatTarget(latest, '', 'Claude Code'), null)
})

// As projection.py titles the coordinator's row: no name (or one that is its id) -> `Coordinator`; a name that
// casefolds to coordinator -> that name as is; else `Coordinator · <name>`.
test('chatTarget titles the coordinator as the Workspace does', () => {
  const sessions = [{ id: 's1', name: 'Review' }]
  const lead = (name, id = 'c1') => ({ board: { coordinator: { id, name }, sessions } })
  assert.equal(chatTarget(lead('Lead'), 'Coordinator', 'Claude Code'), null)
  assert.deepEqual(chatTarget(lead(null), 'Coordinator', 'Claude Code'), { id: 'c1', name: null })
  assert.deepEqual(chatTarget(lead(''), 'Coordinator', 'Claude Code'), { id: 'c1', name: null })
  assert.deepEqual(chatTarget(lead('Coordinator'), 'Coordinator', 'Claude Code'), { id: 'c1', name: 'Coordinator' })
  assert.deepEqual(chatTarget(lead('coordinator'), 'coordinator', 'Claude Code'), { id: 'c1', name: 'coordinator' })
  assert.equal(chatTarget(lead('coordinator'), 'Coordinator', 'Claude Code'), null)
  assert.deepEqual(chatTarget(lead('COORDINATOR'), 'COORDINATOR', 'Claude Code'), { id: 'c1', name: 'COORDINATOR' })
  assert.equal(chatTarget(lead('coordinator'), 'Coordinator · coordinator', 'Claude Code'), null)
  const id = 'abcdef01-2345-6789-abcd-ef0123456789'
  for (const name of [id, id.slice(0, 8), '0a1b2c3d'])
    assert.deepEqual(chatTarget(lead(name, id), 'Coordinator', 'Claude Code'), { id, name }, name)
  const beside = { board: { coordinator: { id: 'c1', name: 'Lead' }, sessions: [...sessions, { id: 's5', name: 'Coordinator' }] } }
  assert.deepEqual(chatTarget(beside, 'Coordinator', 'Claude Code'), { id: 's5', name: 'Coordinator' })
  const clash = { board: { coordinator: { id: 'c1', name: null }, sessions: [...sessions, { id: 's5', name: 'Coordinator' }] } }
  assert.equal(chatTarget(clash, 'Coordinator', 'Claude Code'), null)
})

// A stand-in BoardView: a resolved side bar view, its latest data, and both of its opens recorded.
const sideBoard = () => {
  const calls = []
  return { calls, view: {}, latest: { board: { coordinator: null, sessions: [{ id: 's1', name: 'Review' }] } },
    openSession: (id, name) => { calls.push(['openSession', id, name]) },
    openClicked: (id, name) => { calls.push(['openClicked', id, name]) } }
}

test('chatOpener only brings an existing tab forward, never the cross-window open', () => {
  const board = sideBoard()
  const open = chatOpener(board)
  assert.equal(open('Review', 'Claude Code'), true)
  assert.deepEqual(board.calls, [['openSession', 's1', 'Review']])
  assert.equal(open('Review', 'Codex'), false)
  assert.equal(open('Design', 'Claude Code'), false)
  board.latest = null
  assert.equal(open('Review', 'Claude Code'), false)
  assert.deepEqual(board.calls, [['openSession', 's1', 'Review']])
})

test('chatOpener treats the board as absent while its side bar view is not resolved', () => {
  const board = sideBoard()
  board.view = null
  const open = chatOpener(board)
  assert.equal(open('Review', 'Claude Code'), false)
  assert.deepEqual(board.calls, [])
  board.view = {}
  assert.equal(open('Review', 'Claude Code'), true)
})
