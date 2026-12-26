// Roles in the Workspace (spec D5): validated board roles, the "Roles" tree group and the lines Continue a Role copies.
// Two copies per member: the command (fixed templates + closed literals + validated ids + the script path rule, spec D3;
// never board free text) for a terminal, and the role's note prompt for the chat. Never both in one copy.
'use strict'

import type * as vs from 'vscode'
import type { BoardApi } from './board'
const os: typeof import('node:os') = require('node:os')
const { sessionsScript }: BoardApi = require('./board.js')

// Copies of projection.py's enums and caps (spec D2/D5).
const STATES = ['held', 'holder-gone', 'vacant', 'reserved'] as const
const HOWS = ['holds', 'claim', 'owner-takeover', 'setup', 'none'] as const
const ACTIONS = ['command', 'prompt'] as const
const CHAT_MODES = ['running', 'resume', 'recover', 'picker', 'none', 'unknown'] as const
const CHAT_STATES = ['busy', 'idle', 'quiet', 'closed'] as const // j614 S6 T3: a member's chat, in board order
const ROLES_VERSION = 1, ROLES_MAX = 64, ROLE_MEMBERS_MAX = 128, ROLE_LABEL_MAX = 200
type How = typeof HOWS[number]
type Member = {
  member: string; harness: string; label: string; joinedAt: string; leftAt: string | null
  chat: { harness: string; label: string; mode: typeof CHAT_MODES[number] }; tag: string | null; continue: How | null
  state?: typeof CHAT_STATES[number] // T3; absent in older data or when off the list (never drops a role)
  chatName?: string | null; standby?: boolean; ownJobs?: number // absent: older data, or a wrong type, dropped alone
}
type Holder = { member: string | null; harness: string | null; harnessLabel: string | null; label: string; legacy: boolean }
type RoleLine = {
  role: string; revision: number; since: string | null; reservedFor: string | null; state: typeof STATES[number]
  holder: Holder | null; members: Member[]
  openJobs?: number | null; sharedWith?: string[]; shownAs?: string | null // absent as the member's
}
type TreeNode = {
  id: string; label: string; description?: string; icon: string; expanded?: boolean; children?: TreeNode[]
  copy?: { role: string; member: string; action: typeof ACTIONS[number] }
}
type RolePage = { at: string; roles: RoleLine[]; prompts: string[]; blocked?: string } | null

const ID = /^[0-9A-Za-z][0-9A-Za-z-]*$/
const PRIVATE = /[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}|(?:^|[\W_])(?:[a-z]:|\.{1,2}|~)?[\\/]\S|:\/\//i
const SCRIPT = /^[0-9A-Za-z _.:/~-]+$/
const BACKSLASH = String.fromCharCode(92)
const PYTHONS = ['python', 'python3']
const NO_LINES = '# no lines: the sessions script path holds characters a pasted command cannot carry'
const CANNOT = 'this harness cannot hold a role yet', CANNOT_HOLD = '# ' + CANNOT
const NO_ROLES = 'No roles to show. Publish the board to list them (sessions.py board --publish).'
const COPIED = { command: 'Command copied. Paste in a terminal.', prompt: 'Prompt copied. Paste in the chat.' }
const NO_PROMPT = 'No prompt copied: this role has no handoff note that makes one. Refresh the handoffs.'
const HERE = "# in a terminal in this project's folder:"

function check(ok: unknown): asserts ok {
  if (!ok) throw new Error('invalid role data')
}
const object = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)
const id = (v: unknown): v is string => typeof v === 'string' && ID.test(v)
const code = (v: unknown): string => { check(id(v)); return v }
const among = <T>(list: readonly T[], v: unknown): v is T => (list as readonly unknown[]).includes(v)
const optional = <T>(v: unknown, read: (v: unknown) => T): T | null => v === null || v === undefined ? null : read(v)
const attempt = <T>(read: () => T): T | undefined => { try { return read() } catch { return undefined } }
function time(v: unknown): string {
  check(typeof v === 'string' && /^[0-9T:.+Z-]{16,40}$/.test(v) && /(?:Z|[+-]\d\d:?\d\d)$/.test(v) && Number.isFinite(Date.parse(v)))
  return v
}
// projection.py _role_label: overlong, empty or path-like -> the fallback id; controls -> spaces.
function label(v: unknown, fallback: string): string {
  check(typeof v === 'string')
  if (v.length > ROLE_LABEL_MAX) return fallback
  const clean = v.normalize('NFC').replace(/[\p{C}\p{Zl}\p{Zp}]/gu, ' ').replace(/[\p{Mn}\p{Me}]/gu, '')
    .split(/\s+/).filter(Boolean).join(' ').normalize('NFC')
  return clean && !PRIVATE.test(clean) ? clean : fallback
}

// projection.py `_count`, `_words`: undefined for a wrong type, so that the field alone is dropped.
const count = (v: unknown): number | undefined => Number.isSafeInteger(v) && Number(v) >= 0 ? Number(v) : undefined
const words = (v: unknown): string | null | undefined =>
  v === null ? null : typeof v === 'string' ? label(v, '') || undefined : undefined
const present = <T extends object>(fields: T): Partial<T> =>
  Object.fromEntries(Object.entries(fields).filter(([, v]) => v !== undefined)) as Partial<T>

// projection.py's rule: a bad id drops that member or role alone; any other fault throws and drops every role.
function member(v: unknown): Member {
  check(object(v) && id(v.member) && object(v.chat))
  const chat = v.chat, how = v.continue ?? null
  check(among(CHAT_MODES, chat.mode) && (how === null || among(HOWS, how)))
  const harness = code(chat.harness)
  return { member: v.member, harness: code(v.harness), label: label(v.label, v.member), joinedAt: time(v.joinedAt),
    leftAt: optional(v.leftAt, time), chat: { harness, label: label(chat.label, harness), mode: chat.mode },
    tag: optional(v.tag, code), continue: how, ...(among(CHAT_STATES, v.state) ? { state: v.state } : {}),
    ...present({ chatName: words(v.chatName), standby: typeof v.standby === 'boolean' ? v.standby : undefined, ownJobs: count(v.ownJobs) }) }
}

function role(v: unknown): RoleLine {
  check(object(v) && id(v.role) && among(STATES, v.state) && Number.isSafeInteger(v.revision) && Number(v.revision) >= 0)
  check(Array.isArray(v.members) && v.members.length <= ROLE_MEMBERS_MAX && v.members.every(object))
  const members: Member[] = [], seen = new Set<string>()
  for (const row of v.members as Record<string, unknown>[]) {
    if (!id(row.member)) continue
    check(!seen.has(row.member))
    seen.add(row.member)
    members.push(member(row))
  }
  const h = v.holder ?? null, name = v.role, reserved = id(v.reservedFor) ? v.reservedFor : null
  const holder = h === null ? null : (() => {
    check(object(h) && typeof h.legacy === 'boolean')
    const who = optional(h.member, code), harness = optional(h.harness, code)
    return { member: who, harness, harnessLabel: optional(h.harnessLabel, x => label(x, harness || '')),
      label: label(h.label, who || name), legacy: h.legacy }
  })()
  const shared = Array.isArray(v.sharedWith) && v.sharedWith.length <= ROLES_MAX && v.sharedWith.every(id) ? v.sharedWith : undefined
  // a reservedFor id off the rule is dropped alone (spec D2), as projection.py
  return { role: name, revision: Number(v.revision), since: optional(v.since, time), reservedFor: reserved,
    state: v.state, holder, members,
    ...present({ openJobs: v.openJobs === null ? null : count(v.openJobs), sharedWith: shared, shownAs: words(v.shownAs) }) }
}

// Validated copy of board.roles, else undefined (the board stands). Unknown keys never survive.
function parseRoles(board: unknown): RoleLine[] | undefined {
  if (!object(board) || board.rolesVersion !== ROLES_VERSION || !Array.isArray(board.roles) ||
    board.roles.length > ROLES_MAX || !board.roles.every(object)) return undefined
  const rows = board.roles as Record<string, unknown>[], seen = new Set<string>()
  return attempt(() => rows.filter(row => id(row.role)).map(row => {
    check(!seen.has(row.role as string))
    seen.add(row.role as string)
    return role(row)
  }))
}

function lines(how: How, role: string, member: string, run: string): string[] {
  const resume = [HERE, run + ' resume ' + role + ':' + member]
  if (how === 'holds') return resume
  if (how === 'claim') return [...resume, '# then say in that chat:', 'Run: ' + run + ' role claim ' + role]
  if (how === 'owner-takeover') return [...resume, '# the owner runs, in the same folder:',
    run + ' role claim ' + role + ' --takeover --to ' + member]
  if (how === 'setup') return ["# in a terminal in this project's folder, set the coordinator up first:",
    run + ' setup --coordinator --dry-run']
  return [CANNOT_HOLD]
}

const entryOf = (roles: RoleLine[] | undefined, role: unknown, member: unknown): Member | undefined =>
  Array.isArray(roles) && id(role) && id(member)
    ? roles.find(r => r.role === role)?.members.find(m => m.member === member && among(HOWS, m.continue)) : undefined
// sessions_harness._quote_path: empty, a leading dash (read as an option) or a trailing backslash are refused first.
const usable = (script: string): boolean =>
  !script.startsWith('-') && !script.endsWith(BACKSLASH) && SCRIPT.test(script.replace(/\\/g, '/'))

// The command only, as Python's text_lines: undefined (no entry or continue), CANNOT_HOLD for `none` before any path
// check, NO_LINES when the path fails the rule. A note prompt never joins it.
function copyText(roles: RoleLine[] | undefined, role: string, member: string, python: string, script: string): string | undefined {
  const entry = entryOf(roles, role, member)
  if (!entry?.continue || !PYTHONS.includes(python)) return undefined
  if (entry.continue === 'none') return CANNOT_HOLD
  if (!usable(script)) return NO_LINES
  return lines(entry.continue, role, member, python + ' "' + script.replace(/\\/g, '/') + '"').join('\n')
}

const installed = () => sessionsScript(process.env, process.platform, os.homedir())
const blocked = (): string | undefined => usable(installed().script) ? undefined : NO_LINES
const display = (s: string): string => s.replace(/\$\(/g, '＄(')
const when = (at: string): string => new Date(at).toISOString().slice(0, 16).replace('T', ' ') + ' UTC'

// The board page's words (roles.ts there): the chat's name now, else its label; the role's open jobs, '' for none or no count.
const nameOf = (m: Member): string => m.chatName || m.label
const jobsText = (r: RoleLine): string => !r.openJobs ? ''
  : r.openJobs + ' open job' + (r.openJobs === 1 ? '' : 's') + (r.sharedWith?.length ? ', shared with ' + r.sharedWith.join(' and ') : '')

function summary(r: RoleLine): string {
  if (!r.holder && r.shownAs) return [r.shownAs, jobsText(r)].filter(Boolean).join(', ')
  if (r.state === 'vacant') return 'vacant'
  if (r.state === 'reserved') return r.reservedFor
    ? 'reserved for ' + (r.members.find(m => m.member === r.reservedFor)?.label || r.reservedFor) : 'reserved'
  const h = r.holder, held = h?.member ? r.members.find(m => m.member === h.member) : undefined
  return [h && (held?.chatName || h.label) + (h.harnessLabel ? ' (' + h.harnessLabel + ')' : ''), held && 'chat ' + held.chat.mode,
    held?.state, r.since && 'since ' + when(r.since), r.state, jobsText(r)].filter(Boolean).join(', ')
}

// A role's state group (T3, as projection.py `_role_rank`): its holder's chat state; vacant -> its best current
// member's; none known -> last. Sorting by it keeps the board's order among equals.
function roleRank(r: RoleLine): number {
  const held = r.holder?.member ? r.members.find(m => m.member === r.holder?.member) : undefined
  const states = held ? [held.state] : r.members.filter(m => !m.leftAt).map(m => m.state)
  return Math.min(CHAT_STATES.length, ...states.map(s => s ? CHAT_STATES.indexOf(s) : CHAT_STATES.length))
}
const byRank = (roles: RoleLine[]): RoleLine[] => roles.map((r, at) => ({ r, at, rank: roleRank(r) }))
  .sort((a, b) => a.rank - b.rank || a.at - b.at).map(x => x.r)

// Per member: the command entry (disabled by `reason`; a `none` member's says it cannot hold, no copy) and, when the
// role's note builds a prompt, the prompt entry.
function roleTree(roles: RoleLine[] | undefined, prompts: string[], reason = blocked()): TreeNode[] {
  if (!roles) return [{ id: 'roles', label: NO_ROLES, icon: 'info' }]
  return [{ id: 'roles', label: 'Roles', icon: 'organization', expanded: true, description: String(roles.length),
    children: byRank(roles).map(r => ({ id: 'role-' + r.role, label: r.role, description: display(summary(r)), icon: 'person',
      children: r.members.filter(m => m.continue).flatMap(m => {
        const at = 'role-' + r.role + ':' + m.member, chat = nameOf(m) + ' (' + m.chat.label + ')'
        const command: TreeNode = m.continue === 'none' ? { id: at, label: display(chat), icon: 'circle-slash', description: CANNOT }
          : { id: at, label: display('Continue in ' + chat), icon: reason ? 'circle-slash' : 'terminal',
            description: (m.standby ? 'standby, ' : '') + (reason || m.chat.mode),
            ...(reason ? {} : { copy: { role: r.role, member: m.member, action: 'command' } }) }
        return prompts.includes(r.role) ? [command, { id: at + ':prompt', label: display('Prompt for ' + chat), icon: 'comment',
          description: 'paste in the chat', copy: { role: r.role, member: m.member, action: 'prompt' } }] : [command]
      }) })) }]
}

// Roles whose handoff note builds a prompt now; a note that throws (folder name, changed note) offers none.
const prompts = <T extends { slug: string }>(roles: RoleLine[] | undefined, notes: T[], build: (note: T) => string): string[] =>
  (roles || []).filter(r => notes.some(n => n.slug === r.role && !!attempt(() => build(n)))).map(r => r.role)

// What the page draws: the published board's roles and age (local mode too), the prompt roles, the disabled reason.
function rolePage(board: { at: string; roles?: RoleLine[] } | null | undefined, offered: string[]): RolePage {
  const reason = blocked()
  return board?.roles ? { at: board.at, roles: board.roles, prompts: offered, ...(reason ? { blocked: reason } : {}) } : null
}

// Slugs whose role is on the board continue through the Roles section; the note list keeps the rest.
const noteOnly = <T extends { slug: string }>(notes: T[], roles?: RoleLine[]): T[] =>
  notes.filter(n => !roles?.some(r => r.role === n.slug))

// Clipboard only, written once: no terminal, no process. Ids and action come from the page; the text from this host.
async function copyRole(v: typeof vs, roles: RoleLine[] | undefined, role: unknown, member: unknown, action: unknown,
  prompt: () => string | undefined): Promise<boolean> {
  const entry = entryOf(roles, role, member)
  if (!entry || !among(ACTIONS, action) || (action === 'command' && entry.continue === 'none')) return false
  let text: string | undefined
  if (action === 'prompt') {
    text = attempt(prompt)
    if (!text) {
      void v.window.showInformationMessage(NO_PROMPT)
      return false
    }
  } else {
    const { python, script } = installed()
    text = blocked() ? undefined : copyText(roles, role as string, member as string, python, script)
    if (!text || text === NO_LINES) return false
  }
  await v.env.clipboard.writeText(text)
  void v.window.showInformationMessage(COPIED[action])
  return true
}

const api = { parseRoles, copyText, roleTree, prompts, rolePage, noteOnly, copyRole, NO_LINES, NO_ROLES, COPIED, NO_PROMPT }
module.exports = api
export type { RoleLine, TreeNode }
export type RolesApi = typeof api
