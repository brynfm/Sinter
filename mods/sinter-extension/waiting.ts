// The board view's waiting page (no board found yet), kept apart from `vscode` so it can be tested with plain Node.
// j387 R15: it names each failed `sessions.py ready --json` item and its fix, shown as text (never run; a fix needs a Claude session, not a bare terminal); a window
// on a folder above projects shows its one set-up child, or lists several with "open the project's folder".
'use strict'

const path: typeof import('node:path') = require('node:path')

// `sessions.py ready --json` (skills/sessions/skill/sessions_ready.py): fixed keys, values as its docstring lists.
export type Ready = { coordinator: string; page: string; roles: Record<string, string>; fixes: string[] }
// What the page shows: `folder` where the board will be (null: the usual place); `ready` the answer for `project`
// (null: none, unreadable or failed: today's note alone); `children` set-up projects below this folder (2+: listed).
export type Waiting = {
  folder: string | null
  ready?: Ready | null
  project?: string | null
  script?: string | null
  children?: string[]
}
type Failed = { item: string; fix: string | null }

const AGREEMENT = ['.claude', 'rules', 'sessions.md'] // sessions_base AGREEMENT: a project set up for sessions
const BOARD_PAGE = ['.claude', 'session-roles', 'dashboard', 'index.html'] // sessions_base board_page
const IN_WORKTREE = /(^|[\\/])\.claude[\\/]worktrees([\\/]|$)/i // board.ts: an agent worktree is never searched

const MAX_CHILD_NAMES = 300 // names probed per searched folder: two existsSync each

const isStrings = (value: unknown): value is string[] => Array.isArray(value) && value.every(v => typeof v === 'string')

// The ready answer, or null when the text is not one (a crash, a timeout's part, a future shape).
const parseReady = (text: string | null | undefined): Ready | null => {
  let value: unknown
  try {
    value = JSON.parse(String(text))
  } catch {
    return null
  }
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const { coordinator, page, roles, fixes } = value as Record<string, unknown>
  if (typeof coordinator !== 'string' || typeof page !== 'string' || !isStrings(fixes)) return null
  if (!roles || typeof roles !== 'object' || Array.isArray(roles)) return null
  if (!Object.values(roles).every(state => typeof state === 'string')) return null
  return { coordinator, page, roles: roles as Record<string, string>, fixes }
}

// The failed items in ready's order (coordinator, page, then each missing role but the coordinator's, which the
// coordinator item covers), each paired with its fix: sessions_ready lists `fixes` in that same order, one per item.
// Counts that differ (a changed shape): items without fixes, and `rest` holds every fix.
const failedItems = (ready: Ready): { items: Failed[]; rest: string[] } => {
  const items: string[] = []
  if (ready.coordinator !== 'running' && ready.coordinator !== 'declined') items.push(`coordinator: ${ready.coordinator}`)
  if (ready.page === 'missing') items.push('board page: missing')
  for (const [role, state] of Object.entries(ready.roles))
    if (state === 'missing' && role !== 'coordinator') items.push(`role ${role}: missing`)
  const paired = items.length === ready.fixes.length
  return { items: items.map((item, i) => ({ item, fix: paired ? ready.fixes[i] : null })), rest: paired ? [] : ready.fixes }
}

// Immediate child folders set up for sessions (agreement or board page), sorted; none from an agent worktree. Only a
// root that is no project itself (no agreement) is searched: a window on a folder above projects (R15). At most `limit`
// names per root are probed (sorted order): this runs on the extension host every look, a huge folder must not stall it.
const setUpChildren = (roots: string[], list: (folder: string) => string[], exists: (file: string) => boolean,
  limit: number = MAX_CHILD_NAMES): string[] => {
  const found: string[] = []
  for (const root of roots) {
    if (IN_WORKTREE.test(root) || exists(path.join(root, ...AGREEMENT))) continue
    let names: string[]
    try {
      names = list(root)
    } catch {
      continue // unreadable: nothing found there
    }
    for (const name of [...names].sort().slice(0, limit)) {
      if (name.startsWith('.')) continue
      const child = path.join(root, name)
      if (exists(path.join(child, ...AGREEMENT)) || exists(path.join(child, ...BOARD_PAGE))) found.push(child)
    }
  }
  return found
}

const HTML_ENTITIES: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }
const escapeHtml = (text: string): string => String(text).replace(/[&<>"]/g, c => HTML_ENTITIES[c])

// A fix: a command in a copyable code span (an `in <board>: ` prefix kept as text), else a plain sentence.
const BOARD_PREFIX = /^in (.+?): (sessions\.py\b.*)$/
const fixHtml = (fix: string): string => {
  const prefixed = BOARD_PREFIX.exec(fix)
  if (prefixed) return `in <code>${escapeHtml(prefixed[1])}</code>: <code class="fix">${escapeHtml(prefixed[2])}</code>`
  if (/^sessions\.py\b/.test(fix)) return `<code class="fix">${escapeHtml(fix)}</code>`
  return escapeHtml(fix)
}

const LOOK_AGAIN = 'This view looks again every 30 seconds.'

const noBoardNote = (folder: string | null): string => `<p><b>No session board yet.</b> The coordinator writes it into
<code>${escapeHtml(folder || '.claude/session-roles/dashboard')}</code> in this workspace: its mod, or
<code>sessions.py board --publish --loop</code> run in the session that holds the coordinator role. ${LOOK_AGAIN}</p>`

const childrenNote = (children: string[]): string => `<p><b>No session board in this folder.</b> It holds several
projects set up for sessions. Open the project's folder to see its board:</p>
<ul>${children.map(child => `<li><code>${escapeHtml(child)}</code></li>`).join('')}</ul>`

const readyNote = (ready: Ready, project: string | null, script: string | null): string => {
  const { items, rest } = failedItems(ready)
  if (!items.length && !rest.length) return ''
  const where = project ? ` for <code>${escapeHtml(project)}</code>` : ''
  const rows = items.map(({ item, fix }) => `<li>${escapeHtml(item)}${fix ? `<br>fix: ${fixHtml(fix)}` : ''}</li>`)
  const fixes = rest.length ? `<p>Fixes:</p><ul>${rest.map(fix => `<li>${fixHtml(fix)}</li>`).join('')}</ul>` : ''
  const named = script ? ` <code>sessions.py</code> is <code>${escapeHtml(script)}</code>.` : ''
  return `<p>Setup check (<code>sessions.py ready</code>)${where}: not ready.</p>
<ul>${rows.join('')}</ul>${fixes}
<p class="hint">Run each fix in a Claude session in this project (a role's fix in that role's own session): <code>register</code> needs a Claude Code session, a bare terminal cannot do it.${named}</p>`
}

// No board folder yet, so no style.css to load: the board's tokens are written into the style below by
// mods/build/make_themes.py (the palette, at build time), a rule per theme as VS Code marks the body. The note
// itself is the page's `.notice`. Never a colour typed here.
const waitingHtml = (waiting: Waiting): string => {
  const children = waiting.children || []
  const body = children.length > 1 ? childrenNote(children)
    : noBoardNote(waiting.folder) + (waiting.ready ? readyNote(waiting.ready, waiting.project ?? null, waiting.script ?? null) : '')
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<style>
/* tokens:begin (generated: make_themes.py) */
body {
  --mark-active: #8abee7;
  --mark-complete: #c5a9e6;
  --mark-queued: #f6cf6d;
  --mark-urgent: #fb7668;
  --scrim: #0d1012;
  --raised: #13161a;
  --track: #1c2024;
  --hover: #253542;
  --line: #1f2225;
  --outline: #31363b;
  --text: #f2f4f5;
  --text-dim: #cbced2;
  --text-muted: #999fa6;
  --ghost: #5e646a;
  --accent: #8abee7;
  --success: #8fd4a1;
  --amber: #f6cf6d;
  --red: #fb7668;
  --tint-accent: rgba(138, 190, 231, 0.14);
  --tint-amber: rgba(246, 207, 109, 0.14);
  --tint-ghost: rgba(153, 159, 166, 0.25);
  --tint-shine: rgba(242, 244, 245, 0.3);
  --on-fill: #060709;
  --glow-tint: rgba(138, 190, 231, 0.5);
  --tint-success: rgba(143, 212, 161, 0.14);
  --plot: #060709;
  --ring: #31363b;
  --font: "JetBrains Mono", "Cascadia Mono", Consolas, ui-monospace, monospace;
  --bold: 700;
  --font-mono: "JetBrains Mono", "Cascadia Mono", Consolas, ui-monospace, monospace;
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-5: 24px;
  --space-6: 32px;
  color-scheme: dark;
}
body.vscode-light {
  --mark-active: #00538b;
  --mark-complete: #5e3594;
  --mark-queued: #7c5000;
  --mark-urgent: #ac1a1c;
  --scrim: #f1f4f6;
  --raised: #ffffff;
  --track: #e4e8ec;
  --hover: #c9dcec;
  --line: #dbdee2;
  --outline: #bfc5ca;
  --text: #101418;
  --text-dim: #292e34;
  --text-muted: #545c64;
  --ghost: #80878e;
  --accent: #00538b;
  --success: #15632f;
  --amber: #7c5000;
  --red: #ac1a1c;
  --tint-accent: rgba(0, 83, 139, 0.14);
  --tint-amber: rgba(124, 80, 0, 0.14);
  --tint-ghost: rgba(84, 92, 100, 0.25);
  --tint-shine: rgba(16, 20, 24, 0.3);
  --on-fill: #ffffff;
  --glow-tint: rgba(0, 83, 139, 0);
  --tint-success: rgba(21, 99, 47, 0.14);
  --plot: #ffffff;
  --ring: #bfc5ca;
  --font: "Segoe UI", system-ui, -apple-system, "Helvetica Neue", Arial, sans-serif;
  --bold: 600;
  --font-mono: "JetBrains Mono", "Cascadia Mono", Consolas, ui-monospace, monospace;
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-5: 24px;
  --space-6: 32px;
  color-scheme: light;
}
body[data-vscode-theme-name="Sinter Dark"] {
  --mark-active: #8dc5f1;
  --mark-complete: #cfb2f3;
  --mark-queued: #f7cb65;
  --mark-urgent: #ff948a;
  --scrim: #1d2228;
  --raised: #242a30;
  --track: #2c323a;
  --hover: #334759;
  --line: #2e3339;
  --outline: #414950;
  --text: #f5f7f9;
  --text-dim: #d7dbe0;
  --text-muted: #adb5be;
  --ghost: #6e757e;
  --accent: #8dc5f1;
  --success: #8fdca4;
  --amber: #f7cb65;
  --red: #ff948a;
  --tint-accent: rgba(141, 197, 241, 0.14);
  --tint-amber: rgba(247, 203, 101, 0.14);
  --tint-ghost: rgba(173, 181, 190, 0.25);
  --tint-shine: rgba(245, 247, 249, 0.3);
  --on-fill: #151a1f;
  --glow-tint: rgba(141, 197, 241, 0.5);
  --tint-success: rgba(143, 220, 164, 0.14);
  --plot: #151a1f;
  --ring: #414950;
  --font: "Segoe UI", system-ui, -apple-system, "Helvetica Neue", Arial, sans-serif;
  --bold: 600;
  --font-mono: "JetBrains Mono", "Cascadia Mono", Consolas, ui-monospace, monospace;
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-5: 24px;
  --space-6: 32px;
  color-scheme: dark;
}
body[data-vscode-theme-name="Sinter Orbit"] {
  --mark-active: #3d63c9;
  --mark-complete: #8e5cc7;
  --mark-queued: #b96000;
  --mark-urgent: #c8502f;
  --scrim: #f6f1ea;
  --raised: #fffdf9;
  --track: #e2d8cc;
  --hover: #e5ebff;
  --line: #e2d8cc;
  --outline: #c9bcae;
  --text: #1a1420;
  --text-dim: #342b3c;
  --text-muted: #5e5468;
  --ghost: #81738b;
  --accent: #254aa5;
  --success: #674098;
  --amber: #874704;
  --red: #a0351c;
  --tint-accent: #e5ebff;
  --tint-amber: #ffedcd;
  --tint-ghost: rgba(94, 84, 104, 0.25);
  --tint-shine: rgba(26, 20, 32, 0.3);
  --on-fill: #fffdf9;
  --glow-tint: rgba(37, 74, 165, 0);
  --tint-success: #f0e7fc;
  --plot: #f6f1ea;
  --ring: #c9bcae;
  --font: "Segoe UI", system-ui, -apple-system, "Helvetica Neue", Arial, sans-serif;
  --bold: 600;
  --font-mono: "JetBrains Mono", "Cascadia Mono", Consolas, ui-monospace, monospace;
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-5: 24px;
  --space-6: 32px;
  color-scheme: light;
}
body[data-vscode-theme-name="Sinter SW"] {
  --mark-active: #ffb651;
  --mark-complete: #70d8ff;
  --mark-queued: #88a4c4;
  --mark-urgent: #ff8663;
  --scrim: #070e1a;
  --raised: #101e30;
  --track: #283e54;
  --hover: #38291d;
  --line: #283e54;
  --outline: #49637b;
  --text: #fff2db;
  --text-dim: #d9e0e4;
  --text-muted: #b3c4d8;
  --ghost: #8799ae;
  --accent: #ffc477;
  --success: #9ee5ff;
  --amber: #c6def6;
  --red: #ffac89;
  --tint-accent: #38291d;
  --tint-amber: #172941;
  --tint-ghost: rgba(179, 196, 216, 0.25);
  --tint-shine: rgba(255, 242, 219, 0.3);
  --on-fill: #101e30;
  --glow-tint: rgba(255, 196, 119, 0.5);
  --tint-success: #112c42;
  --plot: #081725;
  --ring: #549ec5;
  --font: "Segoe UI", system-ui, -apple-system, "Helvetica Neue", Arial, sans-serif;
  --bold: 600;
  --font-mono: "JetBrains Mono", "Cascadia Mono", Consolas, ui-monospace, monospace;
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-5: 24px;
  --space-6: 32px;
  color-scheme: dark;
}
body[data-vscode-theme-name="Sinter Light Side"] {
  --mark-active: #ffb346;
  --mark-complete: #7ee5ff;
  --mark-queued: #bcb29f;
  --mark-urgent: #ff6746;
  --scrim: #26282a;
  --raised: #303234;
  --track: #474747;
  --hover: #482e1d;
  --line: #474747;
  --outline: #8e8a80;
  --text: #fff5de;
  --text-dim: #ded7c6;
  --text-muted: #c3bfb2;
  --ghost: #989589;
  --accent: #ffb346;
  --success: #99eaff;
  --amber: #ffda94;
  --red: #ff9c77;
  --tint-accent: #482e1d;
  --tint-amber: #433421;
  --tint-ghost: rgba(195, 191, 178, 0.25);
  --tint-shine: rgba(255, 245, 222, 0.3);
  --on-fill: #171819;
  --glow-tint: rgba(255, 179, 70, 0.5);
  --tint-success: #193746;
  --plot: #061b26;
  --ring: #4ca1bd;
  --font: "Segoe UI", system-ui, -apple-system, "Helvetica Neue", Arial, sans-serif;
  --bold: 600;
  --font-mono: "JetBrains Mono", "Cascadia Mono", Consolas, ui-monospace, monospace;
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-5: 24px;
  --space-6: 32px;
  color-scheme: dark;
}
body[data-vscode-theme-name="Sinter Dark Side"] {
  --mark-active: #ff514a;
  --mark-complete: #b4e8ff;
  --mark-queued: #959daf;
  --mark-urgent: #ff9466;
  --scrim: #090a0c;
  --raised: #171a20;
  --track: #343943;
  --hover: #40191e;
  --line: #343943;
  --outline: #707780;
  --text: #f2f5ff;
  --text-dim: #dce1ed;
  --text-muted: #bfc5d1;
  --ghost: #828a9b;
  --accent: #ff7067;
  --success: #c9efff;
  --amber: #ffd496;
  --red: #ff9985;
  --tint-accent: #40191e;
  --tint-amber: #392c20;
  --tint-ghost: rgba(191, 197, 209, 0.25);
  --tint-shine: rgba(242, 245, 255, 0.3);
  --on-fill: #0b0d10;
  --glow-tint: rgba(255, 112, 103, 0.5);
  --tint-success: #152c3c;
  --plot: #0b101b;
  --ring: #6a9caf;
  --font: "Segoe UI", system-ui, -apple-system, "Helvetica Neue", Arial, sans-serif;
  --bold: 600;
  --font-mono: "JetBrains Mono", "Cascadia Mono", Consolas, ui-monospace, monospace;
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-5: 24px;
  --space-6: 32px;
  color-scheme: dark;
}
/* tokens:end */
  body { background: var(--scrim); color: var(--text-dim); margin: 0; font: 12px/1.45 var(--font); padding: 12px; }
  .note { border: 1px solid var(--outline); border-left: 3px solid var(--amber); padding: 10px 12px; }
  p { margin: 0 0 8px; }
  p:last-child { margin-bottom: 0; }
  ul { margin: 0 0 8px; padding-left: 18px; }
  li { margin-bottom: 4px; }
  b { color: var(--text); font-weight: var(--bold); }
  code { color: var(--text-muted); font-family: inherit; overflow-wrap: anywhere; }
  code.fix { color: var(--text); user-select: all; }
  .hint { color: var(--text-muted); }
</style></head>
<body><div class="note">${body}</div></body></html>`
}

const api = { parseReady, failedItems, setUpChildren, waitingHtml, escapeHtml }
module.exports = api
export type WaitingApi = typeof api
