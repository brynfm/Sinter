// Board page part: the Roles block (j529 D4), read-only. Who holds each role, and each member's chat.
// Parts share one scope: the build joins them, in tsconfig.json `files` order, into app.js (one classic script).
// Labels come from sessions: text nodes only (h, fill), whitespace collapsed to one line; no control in the block.

const ROLES_VERSION = 1 // the board's `rolesVersion` this page reads; any other -> no block
const ROLE_ID = /^[0-9A-Za-z][0-9A-Za-z-]*$/ // spec D2 id rule: a role or member failing it is dropped alone

const oneLine = (text: string): string => text.split(/\s+/).filter(Boolean).join(' ')
// As projection.py `_line`: a label holding a path, URL or conversation id shows as the fallback id.
const PATH_LIKE = /[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}|(?:^|[\W_])(?:[a-z]:|\.{1,2}|~)?[\\/]\S|:\/\//i
const shown = (text: string | null | undefined, fallback: string): string => {
  const clean = oneLine(text || '')
  return clean && !PATH_LIKE.test(clean) ? clean : fallback
}

// The board's roles when this page can read them; else null (no key, other version, not a list).
const rolesOf = (board: Board | null | undefined): RoleLine[] | null => {
  if (!board || board.rolesVersion !== ROLES_VERSION || !Array.isArray(board.roles)) return null
  return board.roles.filter(role => role && typeof role.role === 'string' && ROLE_ID.test(role.role))
}

// `since` the short way: a clock today, weekday and clock before; null when unreadable.
const roleSinceText = (iso: string | null, now: number): string | null => {
  const at = ms(iso)
  if (!Number.isFinite(at)) return null
  return new Date(at).toDateString() === new Date(now).toDateString() ? clockOf(at) : dayClockOf(at)
}

// The role's line: `<role>: <holder label> (<harness label>), since <time>, <state>`, or `vacant` / `reserved for <label>`.
const roleLineText = (role: RoleLine, now: number): string => {
  if (role.state === 'vacant' || (!role.holder && role.state !== 'reserved')) return `${role.role}: vacant`
  if (role.state === 'reserved') {
    const member = (role.members || []).find(m => m && m.member === role.reservedFor)
    const id = role.reservedFor && ROLE_ID.test(role.reservedFor) ? role.reservedFor : 'a member'
    return `${role.role}: reserved for ${member ? shown(member.label, member.member) : id}`
  }
  const holder = role.holder as RoleHolder
  const harness = holder.harnessLabel && shown(holder.harnessLabel, holder.harness || '')
  const parts = [`${shown(holder.label, holder.member || role.role)}${harness ? ` (${harness})` : ''}`]
  const since = roleSinceText(role.since, now)
  if (since) parts.push(`since ${since}`)
  parts.push(role.state)
  return `${role.role}: ${parts.join(', ')}`
}

// A member's line: `<label> (<harness label>): <chat mode>`, `, left` once it left.
const roleMemberText = (member: RoleMember): string => {
  const harness = shown(member.chat?.label, member.chat?.harness || member.harness || '')
  const mode = member.chat?.mode || 'unknown'
  return `${shown(member.label, member.member)}${harness ? ` (${harness})` : ''}: ${mode}${member.leftAt ? ', left' : ''}`
}

const renderRoles = (container: HTMLElement, board: Board | null): void => {
  const roles = rolesOf(board)
  if (!roles || !roles.length) {
    fill(container)
    container.hidden = true
    return
  }
  const now = Date.now()
  fill(container, h('h2.label', {}, 'Roles'), h('ul.relayed', {}, roles.map(role => h('li', {},
    roleLineText(role, now),
    h('ul.relayed.muted', {}, (role.members || [])
      .filter(member => member && typeof member.member === 'string' && ROLE_ID.test(member.member))
      .map(member => h('li', {}, roleMemberText(member))))))))
  container.hidden = false
}
