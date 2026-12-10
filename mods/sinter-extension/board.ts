// The side bar's pure parts, kept apart from `vscode` so they can be tested with plain Node.
'use strict'

import type { Board, BoardAsk, BoardCoordinator, BoardGone, BoardSession, DashboardData, Notice } from '../coordinator/hooks/board'
import type { AccountRequest, RequestPayload } from './messages'

const crypto: typeof import('node:crypto') = require('node:crypto')
const path: typeof import('node:path') = require('node:path')
const os: typeof import('node:os') = require('node:os')

// A session as a terminal names it.
export type SessionRef = { id: string; name: string | null; shortId: string }
// A session's ask as the page last drew it: a run click carries it back.
export type AskRef = Pick<BoardAsk, 'id' | 'at' | 'run'>
// A control's click as the request file holds it (`sessions.py requests` reads it); `at`: ms, this side's clock.
export type RequestBody = { at: number } & RequestPayload
export type TerminalOptions = { name: string; cwd: string; shellPath?: string; shellArgs?: string[] }
type Named = (BoardCoordinator | BoardSession | BoardGone) & { name: string }

// The data file the coordinator mod writes, `window.__BOARD__ = {...};`, as an object; null for a file caught
// half-written or anything that is not the board's data.
const parseData = (text: string): DashboardData | null => {
  const start = text.indexOf('{')
  const end = text.lastIndexOf('}')
  if (start < 0 || end < start) return null
  try {
    const data: unknown = JSON.parse(text.slice(start, end + 1))
    return data && typeof data === 'object' && 'mod' in data && data.mod && typeof data.mod === 'object'
      ? data as DashboardData // the mod's own file: its shape is board.ts's, held by the board contract test
      : null
  } catch {
    return null
  }
}

// The page's index.html made fit for a webview: its stylesheet and script from the webview's own URIs, the script
// allowed by nonce and nothing else, the data script dropped (the extension posts the data in).
const pageHtml = (html: string, { styleUri, scriptUri, cspSource, nonce }:
  { styleUri: string; scriptUri: string; cspSource: string; nonce: string }): string => {
  const csp = [
    "default-src 'none'",
    `script-src 'nonce-${nonce}'`,
    `style-src ${cspSource}`,
    `font-src ${cspSource}`, // D-F16: the font is local; no third party
    `img-src ${cspSource} data:`,
  ].join('; ')
  return html
    .replace(/<head>/, `<head>\n<meta http-equiv="Content-Security-Policy" content="${csp}">`)
    .replace(/<script src="board-data\.js"[^>]*><\/script>\n?/, '')
    .replace(/<script src="theme\.js"[^>]*><\/script>\n?/, '') // the side bar reads VS Code's theme itself
    .replace('href="style.css"', `href="${styleUri}"`)
    .replace('<script src="app.js"></script>', `<script nonce="${nonce}" src="${scriptUri}"></script>`)
}

// j33: what a browser tab of the board or roadmap loads, so it shows VS Code's theme. Another light theme: the light one.
const themeScript = (name: unknown, light: boolean): string => {
  const theme = name === 'Sinter Light' ? 'light' : name === 'Sinter Dark' ? 'dark' : name !== 'Sinter' && light ? 'light' : 'sinter'
  return `window.__THEME__ = "${theme}";\n`
}

// Where the board is: the setting, else `.claude/session-roles/dashboard` in the first workspace folder that has
// one, else null.
const boardIn = (folder: string): string => path.join(folder, '.claude', 'session-roles', 'dashboard')
// A folder as compared: resolved, lower case where disks are case-blind by default (Windows, macOS).
const folderKey = (folder: string, platform: string): string =>
  (platform === 'win32' || platform === 'darwin' ? path.resolve(folder).toLowerCase() : path.resolve(folder))
const findFolder = (workspacePaths: string[], setting: string | undefined, exists: (file: string) => boolean): string | null => {
  if (setting && setting.trim()) return setting.trim()
  for (const root of workspacePaths)
    if (exists(path.join(boardIn(root), 'index.html'))) return boardIn(root)
  return null
}

// j348 C1: the board in the nearest folder above a workspace folder: a window on a space folder inside the project
// shows the project's one board and takes its focus asks, nothing else. None from an agent worktree
// (`.claude/worktrees/`): it would see the main board. F1: the climb stops below `stop` (home): never home, a folder
// above it, nor a drive root. F8: a nearer board (one inside a space folder) hides the project's from that window: its
// focus asks go untaken and time out.
const IN_WORKTREE = /(^|[\\/])\.claude[\\/]worktrees([\\/]|$)/i
const findFolderAbove = (workspacePaths: string[], exists: (file: string) => boolean, stop: string = os.homedir(),
  platform: string = process.platform): string | null => {
  const stopKey = folderKey(stop, platform)
  const atOrAboveStop = (folder: string): boolean => {
    const key = folderKey(folder, platform)
    return stopKey === key || stopKey.startsWith(key.endsWith(path.sep) ? key : key + path.sep)
  }
  for (const root of workspacePaths) {
    if (IN_WORKTREE.test(root)) continue
    for (let up = path.dirname(root); path.dirname(up) !== up && !atOrAboveStop(up); up = path.dirname(up))
      if (exists(path.join(boardIn(up), 'index.html'))) return boardIn(up)
  }
  return null
}

// j348 D1: the folder a session's tab lives in: the first folder of its space (board `spaces`, the row's `space`),
// resolved against the project three up from the board (sessions.py reads `project / folder`); null when it has no
// space or its space no folders.
const targetFolder = (data: DashboardData | null | undefined, id: string, board: string): string | null => {
  const b = data && data.board
  if (!b) return null
  const rows: { id: string; space?: string | null }[] = [...(b.sessions || []), ...(b.notRunning || []), ...(b.closedBars || [])]
  const row = rows.find(r => r && r.id === id)
  const space = row && row.space ? (b.spaces || []).find(s => s && s.name === row.space) : undefined
  const first = space && Array.isArray(space.folders) ? space.folders[0] : undefined
  return typeof first === 'string' && first.trim() ? path.resolve(path.join(board, '..', '..', '..'), first.trim()) : null
}

// j348 D2/D3: two paths name one folder: normalised, case ignored on Windows and macOS (F7: disks case-blind by
// default there). A multi-root window matches by its folders one at a time; VS Code's openFolder never picks it (D5).
const sameFolder = (a: string, b: string, platform: string): boolean => folderKey(a, platform) === folderKey(b, platform)

// j348 focus.json, {id, folder, at}: its id and folder while younger than FOCUS_ASK_SECONDS (a new window's start fits;
// 5 s of clock skew allowed); 'expired' when not an ask or past twice that (C5: any window removes it; the asking
// window's own timer removes it at FOCUS_ASK_SECONDS); else null; undefined when not JSON (caught mid-write).
const FOCUS_ASK_SECONDS = 60
const focusAsk = (text: string, now: number): { id: string; folder: string } | 'expired' | null | undefined => {
  let ask: unknown
  try {
    ask = JSON.parse(text)
  } catch {
    return undefined
  }
  if (!ask || typeof ask !== 'object') return 'expired'
  const { id, folder, at } = ask as Record<string, unknown>
  if (typeof id !== 'string' || typeof folder !== 'string' || !folder || typeof at !== 'string') return 'expired'
  const when = Date.parse(at)
  if (!(when > now - 2 * FOCUS_ASK_SECONDS * 1000)) return 'expired'
  return when > now - FOCUS_ASK_SECONDS * 1000 && when < now + 5_000 ? { id, folder } : null
}

// The mod's notices this window has not raised: numbered after the last raised here or in another window (`shown`),
// and none from before this window opened (`since`, ms): an old notice is old news. A count that went back (the
// mod's store was reset) starts over, by time alone.
const freshNotices = (notices: unknown, { since, shown }: { since: number; shown: number }): { fresh: Notice[]; last: number } => {
  const valid = (Array.isArray(notices) ? notices : []).filter((n: unknown): n is Notice =>
    Boolean(n) && typeof n === 'object' && n !== null && 'id' in n && Number.isInteger(n.id) && 'at' in n && typeof n.at === 'string')
  if (valid.length === 0) return { fresh: [], last: shown }
  const newest = Math.max(...valid.map(n => n.id))
  const after = newest < shown ? 0 : shown
  const fresh = valid.filter(n => n.id > after && Date.parse(n.at) >= since).sort((a, b) => a.id - b.id)
  return { fresh, last: newest }
}

// A notification renders `[label](command:...)` as a link that runs the command on click. Notice text is session text:
// `] (` reads the same and links nothing.
const noticeMessage = (notice: { title: string; text: string }): string => `${notice.title}: ${notice.text}`.replace(/\]\(/g, '] (')

// Whether this window raises the notices: by default only a remote one, where the system's own notifications
// show on the remote machine (setting `claudeBoard.notify`: remote, always, never).
const notifies = (mode: string | undefined, remoteName: string | undefined): boolean =>
  (mode === 'always' ? true : mode === 'never' ? false : Boolean(remoteName))

const whole = (value: unknown, low: number, high: number): value is number =>
  Number.isInteger(value) && typeof value === 'number' && value >= low && value <= high
const oneOf = <T,>(values: readonly T[], value: unknown): value is T => {
  const list: readonly unknown[] = values
  return list.includes(value)
}

const ACCOUNT_ACTIONS = ['track', 'set', 'moved', 'notNow', 'never', 'reset', 'retire'] as const
const ACCOUNT_PLANS = ['pro', 'max', 'ultra', 'teams-standard', 'teams-premium'] as const // sessions_base.py PLAN_SIZES
const OLD_PLANS: Record<string, string> = { max5x: 'max', max20x: 'ultra' } // sessions_base.py OLD_PLANS (j74 rename)
const WEEK_SECONDS = 7 * 24 * 3600
const ACCOUNT_NAME_MAX = 40 // sessions_accounts.py NAME_MAX

// An account request's fields, checked as `sessions.py requests` checks them; only those fields kept. Null when any is
// out of range: an anchor or `into` is a whole second of the week, a size above 0 and at most 100.
const accountRequest = (value: unknown): AccountRequest | null => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const fields: Record<string, unknown> = { ...value }
  if (!oneOf(ACCOUNT_ACTIONS, fields.action) || !whole(fields.anchor, 0, WEEK_SECONDS - 1)) return null
  const request: AccountRequest = { action: fields.action, anchor: fields.anchor }
  if ('plan' in fields) {
    const plan = typeof fields.plan === 'string' ? OLD_PLANS[fields.plan] ?? fields.plan : fields.plan
    if (!oneOf(ACCOUNT_PLANS, plan)) return null
    request.plan = plan
  }
  if ('size' in fields) {
    const size = fields.size
    if (typeof size !== 'number' || !Number.isFinite(size) || size <= 0 || size > 100) return null
    request.size = size
  }
  if ('name' in fields) {
    const name = fields.name
    if (typeof name !== 'string' || name.trim().length === 0 || name.trim().length > ACCOUNT_NAME_MAX) return null
    request.name = name
  }
  if ('into' in fields) {
    if (!whole(fields.into, 0, WEEK_SECONDS - 1)) return null
    request.into = fields.into
  }
  return request
}

// A control's click as the request file holds it (`sessions.py requests` reads it): the day's limit (1-20), its total
// (1 or more, or null for none), its mode (auto or normal, j104), the usage budget's week (5, 7, or 0 for off), with
// the time from this side's clock; or an account request alone (j276). Null for anything else, a `kind` too (j438: the
// Pi cap is Set cap's typed command now, capCommand): nothing is written.
const requestBody = (message: unknown, now: number): RequestBody | null => {
  if (!message || typeof message !== 'object' || !('type' in message) || message.type !== 'request') return null
  const body: RequestBody = { at: now }
  if ('account' in message) {
    const account = accountRequest(message.account)
    const others = Object.keys(message).filter(key => key !== 'type' && key !== 'account' && key !== 'at')
    if (account === null || others.length > 0) return null
    body.account = account
    return body
  }
  if ('kind' in message) return null
  if ('atOnce' in message) {
    if (!whole(message.atOnce, 1, 20)) return null
    body.atOnce = message.atOnce
  }
  if ('total' in message) {
    if (message.total !== null && !(whole(message.total, 1, Infinity) && Number.isSafeInteger(message.total))) return null // j164: 1e300 is no count
    body.total = message.total
  }
  if ('weekDays' in message) {
    if (!oneOf([0, 5, 7], message.weekDays)) return null
    body.weekDays = message.weekDays
  }
  if ('mode' in message) {
    if (!oneOf(['auto', 'normal'] as const, message.mode)) return null
    body.mode = message.mode
  }
  if ('pace' in message) {
    if (typeof message.pace !== 'boolean') return null
    body.pace = message.pace
  }
  return Object.keys(body).length > 1 ? body : null
}

// `<ms>-<4 hex>.json`: sorted by name is oldest first, and two clicks in one millisecond do not collide.
const requestName = (now: number): string => `${now}-${crypto.randomBytes(2).toString('hex')}.json`

// A session's terminal (spec S11): `<name> [<short id>]`, unnamed `[<short id>]`. Found by the bracketed id at the end,
// so a renamed session keeps its terminal and two names sharing a prefix never share one.
const terminalName = (session: SessionRef): string =>
  (session.name ? `${session.name} [${session.shortId}]` : `[${session.shortId}]`)
const terminalFor = <T extends { name: string }>(terminals: readonly T[] | null | undefined, shortId: string | null | undefined): T | null =>
  (shortId && (terminals || []).find(t => t.name === `[${shortId}]` || t.name.endsWith(` [${shortId}]`))) || null

// j347 D3: Claude Code dropped its open command, so a session resumes in a terminal of this name. Never ending
// ` [<short id>]`: terminalFor would take it for the session's own terminal and type Run clicks into that claude.
const resumeTerminalName = (session: SessionRef): string => `Claude: ${session.name || session.shortId} (resumed)`
const openGoneWarning = (version: string): string =>
  `Claude Code ${version} dropped the command Sinter opens sessions with: sessions open in a terminal instead.`
const noOpenCommand = (version: string, name: string): string =>
  `Claude Code ${version} has no open command: ${name} cannot be brought forward.`
const noOpenCommandAll = (version: string): string => `Claude Code ${version} has no open command: open the tabs by hand.`
// An extension's package.json lists `command` among its contributed commands (j347 I1: known before it runs).
const contributesCommand = (packageJSON: unknown, command: string): boolean => {
  const contributes = packageJSON && typeof packageJSON === 'object' ? (packageJSON as { contributes?: unknown }).contributes : null
  const commands = contributes && typeof contributes === 'object' ? (contributes as { commands?: unknown }).commands : null
  return Array.isArray(commands) && commands.some(c => Boolean(c) && typeof c === 'object' && (c as { command?: unknown }).command === command)
}

// A session's tmux session (Linux, user 2026-10-15): project and session name, so `tmux ls` reads plainly; keyed on the
// name, which a /clear keeps and the id does not. Letters, digits, _ and - only: tmux turns . and : into _, and a space
// makes `tmux attach -t` awkward.
const tmuxPart = (text: string | null | undefined): string =>
  String(text || '').toLowerCase().replace(/[^a-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '')
const tmuxName = (project: string | null, session: SessionRef): string =>
  `${tmuxPart(project) || 'claude'}-${tmuxPart(session.name) || session.shortId}`

// What a session's terminal is made with. With tmux: attached to its tmux session (`-A`), made in the project folder the
// first time, so the shell, its variables and logins outlive the terminal, the window and VS Code. Else a plain shell.
const terminalOptions = (session: SessionRef, project: string | null, cwd: string, tmux: boolean): TerminalOptions => {
  const options = { name: terminalName(session), cwd }
  if (!tmux) return options
  return { ...options, shellPath: 'tmux', shellArgs: ['new-session', '-A', '-s', tmuxName(project, session), ...(cwd ? ['-c', cwd] : [])] }
}

// A running session or the coordinator on the board's data, as a terminal names it; null when absent.
const sessionOf = (data: DashboardData | null | undefined, id: unknown): SessionRef | null => {
  const board = data && data.board
  if (!board || typeof id !== 'string') return null
  const found = (board.sessions || []).find(s => s.id === id) || (board.coordinator && board.coordinator.id === id ? board.coordinator : null)
  return found
    ? { id: found.id, name: found.name || null, shortId: ('shortId' in found && found.shortId) || found.id.slice(0, 8) }
    : null
}

// A run click types only what the latest data still holds (S12): the session when it has an ask equal in id, time and
// command, else null (the ask was done or replaced since the page drew it).
const askMatches = (data: DashboardData | null | undefined, id: unknown, ask: AskRef | null | undefined): SessionRef | null => {
  const session = sessionOf(data, id)
  const board = data && data.board
  if (!session || !ask || !board) return null
  const holder = (board.sessions || []).find(s => s.id === id) || board.coordinator
  const same = (a: BoardAsk): boolean => a && a.id === ask.id && a.at === ask.at && a.run === ask.run
  return holder && Array.isArray(holder.asks) && holder.asks.some(same) ? session : null
}

// A command fit to type into a terminal (S13, as sessions.py ask): 1-1000 printable ASCII characters, not all spaces.
const printable = (run: unknown): run is string =>
  typeof run === 'string' && run.length <= 1000 && run.trim() !== '' && /^[\x20-\x7e]+$/.test(run)

// j442: keys that empty the line a terminal's shell is editing, typed before a command, never Enter. A Windows console
// (PSReadLine's Windows mode, cmd): Ctrl+End, Ctrl+Home, each deleting one side of the cursor. A readline shell (bash,
// zsh, fish; PSReadLine's Emacs mode, pwsh's default off Windows; any shell inside tmux): Ctrl+E, Ctrl+U. Measured
// through ConPTY on PowerShell 5.1, cmd and Git Bash. `shell`: a name or path; unknown on Windows = PowerShell.
const READLINE_SHELL = /^(bash|gitbash|zsh|fish|sh|dash|ksh|wsl|tmux)$/
const clearLineKeys = (platform: string, shell: string | null | undefined): string => {
  const name = (String(shell || '').toLowerCase().split(/[\\/]/).pop() || '').replace(/\.exe$/, '').replace(/\s+/g, '')
  return platform !== 'win32' || READLINE_SHELL.test(name) ? '\x05\x15' : '\x1b[1;5F\x1b[1;5H'
}

// The folder a session's terminal opens in: the workspace folder holding the board (the deepest), else three folders up
// from it (`<project>/.claude/session-roles/dashboard`).
const projectFolder = (board: string, roots: string[]): string => {
  const inside = (root: string): boolean => {
    const relative = path.relative(root, board)
    return relative !== '' && !relative.startsWith('..') && !path.isAbsolute(relative)
  }
  const holders = roots.filter(inside).sort((a, b) => b.length - a.length)
  return holders.length ? holders[0] : path.join(board, '..', '..', '..')
}

// A tab's label names a session: the same text, or Claude Code's shortened form of it ending in an ellipsis.
const tabNames = (label: string, name: string): boolean =>
  label === name || (label.endsWith('…') && label.length > 1 && name.startsWith(label.slice(0, -1)))

// The installed /sessions script and the Python that runs it, for `sessions.py state` (S5).
const sessionsScript = (env: Record<string, string | undefined>, platform: string, home: string): { python: string; script: string } => ({
  python: platform === 'win32' ? 'python' : 'python3',
  script: path.join(env.CLAUDE_CONFIG_DIR || path.join(home, '.claude'), 'skills', 'sessions', 'sessions.py'),
})

// Set cap (j438): `pi models budget` typed into this terminal unrun; only the user's Enter applies it. A page message
// is model-drivable (the page files are writable), so nothing here runs a command or writes a request.
const CAP_TERMINAL = 'Sinter: set cap'
// Copy of sessions_pi_models.py CAP_USD_MOST (source; a Python test pins this one).
const CAP_USD_MOST = 10000
const CAP_PROVIDER = /^[a-z0-9][a-z0-9._-]*$/
// What each quoting cannot hold: win32 double quotes (PowerShell, cmd, Git Bash all read them; `$` and backtick expand
// in PowerShell and bash, `%` and `!` in cmd, PowerShell reads U+2018-U+201F as quotes); elsewhere POSIX single quotes
// (backslash escapes in fish; pwsh reads U+2018-U+201B as single quotes). Control characters anywhere.
const CAP_UNQUOTABLE: Record<'win32' | 'posix', RegExp> = {
  win32: /["$`%!\u2018-\u201f\x00-\x1f\x7f]/, posix: /['\\\u2018-\u201b\x00-\x1f\x7f]/ }
// Set cap's same command again within this long types nothing (fix I1: a page posting in a loop types once).
const CAP_REPEAT_MS = 10_000

// The exact text Set cap types, or null: a provider name, 0 to CAP_USD_MOST USD in whole cents (float noise allowed),
// printed with two decimals; python a bare word; the script path quoted for the platform's shells.
const capCommand = (provider: unknown, usd: unknown, python: string, script: string, platform: string): string | null => {
  if (typeof provider !== 'string' || !CAP_PROVIDER.test(provider)) return null
  if (typeof usd !== 'number' || !(usd >= 0 && usd <= CAP_USD_MOST)) return null // NaN fails both
  if (Math.abs(usd * 100 - Math.round(usd * 100)) > 1e-6) return null
  if (!/^[A-Za-z0-9._-]+$/.test(python) || script === '') return null
  const windows = platform === 'win32'
  if (CAP_UNQUOTABLE[windows ? 'win32' : 'posix'].test(script)) return null
  const quoted = windows ? `"${script}"` : `'${script}'`
  return `${python} ${quoted} pi models budget ${provider} --monthly-usd ${usd.toFixed(2)}`
}

// Set cap's warning when capCommand refuses: the values as given, the provider cut short.
const capWarning = (provider: unknown, usd: unknown): string =>
  `Set cap typed nothing: provider ${JSON.stringify(String(provider).slice(0, 40))}, ${String(usd).slice(0, 40)} USD. ` +
  `It takes a provider name and 0 to ${CAP_USD_MOST} USD in cents.`

// j404: an opened session (`sessions.py open`) that never registered (sessions_nesting.py DID_NOT_START): no
// conversation to open, so never reopened nor opened by open all.
const DID_NOT_START = 'did not start'
const didNotStart = (s: object): boolean => 'opened' in s && s.opened === DID_NOT_START

// A reopen click (spec D3), before `state` is asked: the session must be on the latest board as not running. j161: a
// closed session with no work is only in closedBars (the graph's), so it is looked up there too. j433: a Claude tab of its
// name here (`labels`) is one Claude Code restored after a VS Code restart, not started until shown: `restored`, its
// label, for the reopen to bring to the front once state says not running (a new open would start a second copy). One
// such tab only, and one no other named session could own: else refused, as the wrong session would start.
const reopenAllowed = (data: DashboardData | null | undefined, id: string, labels: string[]):
  { ok: false; why: string } | { ok: true; name: string; terminal?: true; restored?: string } => {
  const board = data && data.board
  const closed = board && Array.isArray(board.notRunning) ? board.notRunning : []
  const bars = board && Array.isArray(board.closedBars) ? board.closedBars : []
  const gone = closed.find(g => g && g.id === id)
  const entry = gone || bars.find(c => c && c.id === id)
  if (!entry) return { ok: false, why: 'That session is not on the board as closed: look again.' }
  const name = entry.name
  if (gone && gone.transcriptGone)
    return { ok: false, why: `Its conversation file is gone: sessions.py recover-prompt "${name || id.slice(0, 8)}" rebuilds a starting prompt, or forget it.` }
  if (gone && gone.opened === DID_NOT_START)
    return { ok: false, why: `${name || id.slice(0, 8)} did not start: nothing to reopen; sessions.py forget "${name || id.slice(0, 8)}" clears it.` }
  // Ledger 4a M1: the mod's reopen skips it too (decide.ts runningNamed); before the tab check, whose tab is the twin's.
  const running = board && Array.isArray(board.sessions) ? board.sessions : []
  if (name && running.some(s => s && s.id !== id && s.name === name))
    return { ok: false, why: `${name}: a running session has the same name; adopt or forget the old one.` }
  const mine = name ? labels.filter(label => tabNames(label, name)) : []
  // j404 review I2: route D's session (board `terminalTab`) reopens as its launch terminal, never a Claude tab (a copy).
  // Review M3: so a Claude tab of its name here is never revived: refused, as before j433.
  const terminal = 'terminalTab' in entry && entry.terminalTab === true
  if (terminal && mine.length > 0) return { ok: false, why: `${name} is open in this window already.` }
  if (mine.length > 1) return { ok: false, why: `More than one Claude tab here could be ${name}: bring its tab to the front by hand.` }
  if (name && mine.length === 1) {
    const others = [board ? board.coordinator : null, ...running, ...closed, ...bars]
      .map(other => (other && other.id !== id ? other.name : null)).filter((other): other is string => typeof other === 'string' && other !== '')
    if (others.some(other => tabNames(mine[0], other)))
      return { ok: false, why: `${name}'s tab could be another session's: bring it to the front by hand.` }
    return { ok: true, name, restored: mine[0] }
  }
  if (terminal) return { ok: true, name: entry.name || id.slice(0, 8), terminal: true }
  return { ok: true, name: entry.name || id.slice(0, 8) }
}

// A reopen's status line when `sessions.py state` said other than not running; `terminal`: route D's session;
// `restored`: its Claude tab is here (j433), so a running one runs in it.
const reopenRefused = (name: string, terminal: boolean, said: string, restored = false): string =>
  said !== 'running' ? `Could not tell whether ${name} is running: not opened.`
    : restored ? `${name} is open in this window already.`
    : terminal ? `${name} runs in its terminal tab: open it there.` : `${name} is running somewhere: not opened here.`
// j433: a revived tab's session still not running after the wait (reopen.ts revive).
const restoredDidNotStart = (name: string): string => `${name}'s restored tab did not start: close it, then reopen ${name}.`

// j365: one reopen of a session at a time across windows (a click here, the coordinator's ask taken by another, both
// past `state`). Review I1: each take makes its own `<board folder>/reopening/<id>/<at ms>-<pid>.lock` (exclusive
// create; at and pid in the name, so none is read half-written), then lists the folder: another pid's lock under
// REOPEN_HOLD_MS from now (the name's at, else the file's mtime; ahead of now counts up to the hold too) -> its own
// removed, held. Two at once may both back off: nothing opens, the next ask or click tries again. Another's lock inside
// the hold is never removed (an unlink after a look could take one written meanwhile); past the hold, anyone's goes,
// and this process's older own (its `reopening` map guards this window). A started reopen leaves its lock to lapse; a
// failed one drops it (dropReopenLock). No lock can be written (folder read-only or gone): taken, the reopen goes on as
// before the lock. 1fcb6638's single `reopening/<id>.lock`: ignored, removed.
const REOPEN_HOLD_MS = 30_000 // after a reopen, its session's record may lag its tab: no second one meanwhile
const REOPEN_LOCKS = 'reopening'
const LOCK_NAME = /^(\d+)-(\d+)\.lock$/
type LockFs = Pick<typeof import('node:fs'), 'mkdirSync' | 'openSync' | 'writeSync' | 'closeSync' | 'readdirSync' | 'statSync' | 'unlinkSync'>
const lockName = (at: number, pid: number): string => `${at}-${pid}.lock`
const takeReopenLock = (fs: LockFs, folder: string, id: string, now: number, pid: number): 'taken' | 'held' => {
  const locks = path.join(folder, REOPEN_LOCKS, id)
  const own = lockName(now, pid)
  try {
    fs.mkdirSync(locks, { recursive: true })
  } catch {
    // The create below says.
  }
  try {
    const handle = fs.openSync(path.join(locks, own), 'wx')
    try {
      fs.writeSync(handle, JSON.stringify({ pid, at: now }))
    } finally {
      fs.closeSync(handle)
    }
  } catch (error) {
    if (!(error && typeof error === 'object' && 'code' in error && error.code === 'EEXIST')) return 'taken'
    // EEXIST: this process's own, made this same ms: the list says.
  }
  let names: string[] = []
  try {
    names = fs.readdirSync(locks)
  } catch {
    // Its own was just made there: a list that fails is read as no other.
  }
  let held = false
  for (const name of names) {
    if (name === own) continue
    const lock = lockOf(fs, path.join(locks, name), name)
    if (lock === null) continue // gone meanwhile
    if (lock.pid !== pid && Math.abs(now - lock.at) < REOPEN_HOLD_MS) held = true
    else removeQuietly(fs, path.join(locks, name))
  }
  if (held) removeQuietly(fs, path.join(locks, own))
  removeQuietly(fs, path.join(folder, REOPEN_LOCKS, `${id}.lock`))
  return held ? 'held' : 'taken'
}
// A lock's {at, pid} by its name; a name that does not parse: its mtime, no pid. Null when gone.
const lockOf = (fs: LockFs, file: string, name: string): { at: number; pid: number | null } | null => {
  const parsed = LOCK_NAME.exec(name)
  if (parsed) return { at: Number(parsed[1]), pid: Number(parsed[2]) }
  try {
    return { at: fs.statSync(file).mtimeMs, pid: null }
  } catch {
    return null
  }
}
const removeQuietly = (fs: Pick<LockFs, 'unlinkSync'>, file: string): void => {
  try {
    fs.unlinkSync(file)
  } catch {
    // Gone meanwhile, or held open: it lapses.
  }
}
// Review m3: a start known to have failed frees its session at once: this process's lock of that take removed.
const dropReopenLock = (fs: Pick<LockFs, 'unlinkSync'>, folder: string, id: string, at: number, pid: number): void =>
  removeQuietly(fs, path.join(folder, REOPEN_LOCKS, id, lockName(at, pid)))

// j427: reopen.refused.json's text when the coordinator's asked reopen did not start: the claim's id and at (that ask),
// its reason on one line, its moment ({id, at, refused, refusedAt}; sessions_reopen.reopen_refused shows it while the
// claim is that ask). Review m2: the claim itself is never rewritten. Null when the claim is unreadable or another
// session's (a later ask's).
const REFUSED_MAX = 300
const claimedRefusal = (text: string, id: string, why: string, now: number): string | null => {
  let claim: unknown = null
  try {
    claim = JSON.parse(text)
  } catch {
    return null
  }
  if (!claim || typeof claim !== 'object' || (claim as Record<string, unknown>).id !== id) return null
  const refused = why.split(/\s+/).filter(Boolean).join(' ').slice(0, REFUSED_MAX)
  return JSON.stringify({ id, at: (claim as Record<string, unknown>).at, refused, refusedAt: new Date(now).toISOString() })
}

// A close's fresh `sessions.py board --json` output (null: the run failed) as the board; null when unreadable.
const freshBoard = (stdout: string | null): Board | null => {
  if (stdout === null) return null
  try {
    const board: unknown = JSON.parse(stdout)
    return board && typeof board === 'object' ? board as Board : null
  } catch {
    return null
  }
}
// A coordinator close (j169 D7; j404 review I4, an opened terminal's too): the fresh row is still marked closeByCoordinator.
const autoCloseMarked = (board: Board, id: string): boolean =>
  (board.sessions || []).some(s => Boolean(s) && s.id === id && s.closeByCoordinator === true)

// A close click (j161 Part 3): the session must be running on `data` with canClose (sessions.py's rule: idle a while,
// nothing queued), never the coordinator, and exactly one Claude tab here (`labels`) could be it, a label no other named
// session (coordinator, running, closed) could own: else the wrong tab might close. `label`: the tab to close.
const closeAllowed = (data: { board: Board | null } | null | undefined, id: string, labels: string[]):
  { ok: false; why: string } | { ok: true; name: string; label: string } => {
  const board = data && data.board
  if (board && board.coordinator && board.coordinator.id === id) return { ok: false, why: 'The coordinator is never closed from here.' }
  const session = board ? (board.sessions || []).find(s => s && s.id === id) : undefined
  if (!board || !session) return { ok: false, why: 'That session is not on the board as running: look again.' }
  const name = session.name
  if (!name) return { ok: false, why: `${id.slice(0, 8)} has no name yet, so its Claude tab cannot be found.` }
  if (session.canClose !== true) return { ok: false, why: `${name} has work or was busy lately: not closed.` }
  const mine = labels.filter(label => tabNames(label, name))
  if (mine.length === 0) return { ok: false, why: `${name} is not open in this window.` }
  if (mine.length > 1) return { ok: false, why: `More than one Claude tab here could be ${name}: close it by hand.` }
  const label = mine[0]
  const co = board.coordinator
  if (co && co.name && tabNames(label, co.name)) return { ok: false, why: `${name}'s tab could be the coordinator's: close it by hand.` }
  const others = [...(board.sessions || []), ...(board.notRunning || []), ...(board.closedBars || [])]
    .map(o => (o && o.id !== id ? o.name : null)).filter((n): n is string => typeof n === 'string' && n !== '')
  if (others.some(other => tabNames(label, other)))
    return { ok: false, why: `${name}'s tab could be another session's: close it by hand.` }
  return { ok: true, name, label }
}

// The session pane's Open terminal (`open-terminal.json`, the coordinator mod's): its session id while fresh (written in
// the last 30 s; 5 s of clock skew allowed); null when stale or not an ask; undefined when not JSON, as when caught
// mid-write: left for its next change.
const ASK_FRESH_MS = 30_000
const terminalAsk = (text: string, now: number): string | null | undefined => {
  let ask: unknown
  try {
    ask = JSON.parse(text)
  } catch {
    return undefined
  }
  if (!ask || typeof ask !== 'object' || !('id' in ask) || typeof ask.id !== 'string' || !('at' in ask) ||
    typeof ask.at !== 'string') return null
  const at = Date.parse(ask.at)
  return at > now - ASK_FRESH_MS && at < now + 5_000 ? ask.id : null
}
// j427 review m1: why terminalAsk dropped an ask (null for it): its id and the reason; null when it names no session.
const droppedAsk = (text: string, now: number): { id: string; why: string } | null => {
  let ask: unknown
  try {
    ask = JSON.parse(text)
  } catch {
    return null
  }
  if (!ask || typeof ask !== 'object' || !('id' in ask) || typeof ask.id !== 'string' || !ask.id) return null
  const at = 'at' in ask && typeof ask.at === 'string' ? Date.parse(ask.at) : NaN
  if (Number.isNaN(at)) return { id: ask.id, why: 'The ask had no readable time: not opened.' }
  const seconds = Math.abs(now - at) / 1000
  const span = seconds < 120 ? `${Math.round(seconds)} s` : `${Math.round(seconds / 60)} min`
  return {
    id: ask.id,
    why: at < now ? `The ask was ${span} old when this window saw it (fresh: under ${ASK_FRESH_MS / 1000} s): not opened.`
      : `The ask was ${span} ahead of this window's clock: not opened.`,
  }
}

// The board's named sessions, coordinator first, then running, then (`closed`) closed ones, each id once.
const namedSessions = (board: Board, closed = true): Named[] => {
  const seen = new Set<string>()
  return [...(board.coordinator ? [board.coordinator] : []), ...(board.sessions || []),
    ...(closed ? board.notRunning || [] : [])]
    .filter((s): s is Named =>
      Boolean(s && typeof s.id === 'string' && typeof s.name === 'string' && s.name && !seen.has(s.id) && seen.add(s.id)))
}

// A tab label is a session's: its name, or a cut-short label no other named session matches.
const owns = (all: Named[], label: string, s: { name: string }): boolean =>
  label === s.name || (tabNames(label, s.name) && all.filter(o => tabNames(label, o.name)).length === 1)

// open all: the board's sessions with a Claude tab in this window, coordinator first, then running, then closed,
// each once; `front`, the label of the tab in front at the press, last, so it ends in front again. A cut-short label
// (`guns…`) two sessions could own opens neither: Claude Code given a session with no tab here starts a second copy.
const openAllTargets = (data: DashboardData | null | undefined, labels: string[], front: string | null): { id: string; name: string }[] => {
  const board = data && data.board
  if (!board) return []
  const all = namedSessions(board)
  const targets = all.filter(s => !didNotStart(s) && labels.some(label => owns(all, label, s))).map(s => ({ id: s.id, name: s.name }))
  const last = front === null ? -1 : targets.findIndex(t => owns(all, front, t))
  return last < 0 ? targets : [...targets.slice(0, last), ...targets.slice(last + 1), targets[last]]
}

// j209: the id of the one running board session (coordinator included) a Claude tab's label belongs to (the `owns`
// rule above, over running ones: a tab in front is a running session's, review M3); null when none or more than one
// (two of one name) could: a wrong stamp would hide a finished session.
const tabOwner = (data: DashboardData | null | undefined, label: string): string | null => {
  const board = data && data.board
  if (!board) return null
  const all = namedSessions(board, false)
  const owners = all.filter(s => owns(all, label, s))
  return owners.length === 1 ? owners[0].id : null
}

// j209 U1: seen.json's new text with `id` stamped `now` (ms): the entries there kept, those over SEEN_KEEP_MS old or
// not a stamp dropped; missing or unreadable (`text` null, not an object) = none. Mirrors sessions_seen.write_seen.
const SEEN_KEEP_MS = 30 * 24 * 3_600_000 // sessions_base SEEN_KEEP_DAYS
const seenMerge = (text: string | null, id: string, now: number): string => {
  let old: unknown = null
  try {
    old = text === null ? null : JSON.parse(text)
  } catch {
    old = null
  }
  const entries: Record<string, string> = {}
  if (old && typeof old === 'object' && !Array.isArray(old))
    for (const [key, value] of Object.entries(old))
      if (typeof value === 'string' && Date.parse(value) >= now - SEEN_KEEP_MS) entries[key] = value
  entries[id] = new Date(now).toISOString()
  return JSON.stringify(entries)
}

const api = {
  parseData, pageHtml, themeScript, findFolder, freshNotices, noticeMessage, notifies, requestBody, requestName, terminalName, terminalFor, sessionOf,
  askMatches, printable, projectFolder, tabNames, sessionsScript, reopenAllowed, reopenRefused, restoredDidNotStart, closeAllowed, tmuxName, terminalOptions,
  terminalAsk, droppedAsk, openAllTargets, tabOwner, seenMerge, clearLineKeys, resumeTerminalName, openGoneWarning, noOpenCommand,
  noOpenCommandAll, contributesCommand, targetFolder, sameFolder, focusAsk, FOCUS_ASK_SECONDS, findFolderAbove, boardIn,
  freshBoard, autoCloseMarked, REOPEN_HOLD_MS, takeReopenLock, dropReopenLock, claimedRefusal, capCommand, capWarning,
  CAP_USD_MOST, CAP_TERMINAL, CAP_REPEAT_MS,
}
module.exports = api
export type BoardApi = typeof api
