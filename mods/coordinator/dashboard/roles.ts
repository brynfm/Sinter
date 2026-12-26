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

// A chat's name now; else the label it joined with (older data, or no name to show).
const chatNameOf = (member: RoleMember): string => shown(member.chatName, shown(member.label, member.member))

// `3 open jobs`, `3 open jobs, shared with rivers` (one list for two roles); '' for none, no count, and older data.
const roleJobsText = (role: RoleLine): string => {
  const count = role.openJobs
  if (!Number.isSafeInteger(count) || (count as number) <= 0) return ''
  const others = Array.isArray(role.sharedWith) ? role.sharedWith.filter(name => typeof name === 'string' && ROLE_ID.test(name)) : []
  return `${count} open job${count === 1 ? '' : 's'}${others.length ? `, shared with ${others.join(' and ')}` : ''}`
}
// sessions.py's own words for a role without a holder; '' when held, for a role with powers, and in older data.
const noHolderText = (role: RoleLine): string =>
  role.holder || typeof role.shownAs !== 'string' ? '' : shown(role.shownAs, '')

// The role's line: `<role>: <holder label> (<harness label>), since <time>, <state>`, or `nobody holds it` / `waiting for
// <chat>` (older data: `vacant` / `reserved for <label>`); then its open jobs.
const roleLineText = (role: RoleLine, now: number): string => {
  const jobs = roleJobsText(role), noHolder = noHolderText(role)
  if (noHolder) return `${role.role}: ${[noHolder, jobs].filter(Boolean).join(', ')}`
  if (role.state === 'vacant' || (!role.holder && role.state !== 'reserved')) return `${role.role}: vacant`
  if (role.state === 'reserved') {
    const member = (role.members || []).find(m => m && m.member === role.reservedFor)
    const id = role.reservedFor && ROLE_ID.test(role.reservedFor) ? role.reservedFor : 'a member'
    return `${role.role}: reserved for ${member ? shown(member.label, member.member) : id}`
  }
  const holder = role.holder as RoleHolder
  const harness = holder.harnessLabel && shown(holder.harnessLabel, holder.harness || '')
  const held = holder.member ? (role.members || []).find(m => m && m.member === holder.member) : undefined
  const parts = [`${shown(held?.chatName, shown(holder.label, holder.member || role.role))}${harness ? ` (${harness})` : ''}`]
  const since = roleSinceText(role.since, now)
  if (since) parts.push(`since ${since}`)
  parts.push(role.state)
  if (jobs) parts.push(jobs)
  return `${role.role}: ${parts.join(', ')}`
}

// A member's line: `<label> (<harness label>): <chat mode>`, `, left` once it left.
const roleMemberText = (member: RoleMember): string => {
  const harness = shown(member.chat?.label, member.chat?.harness || member.harness || '')
  const mode = member.chat?.mode || 'unknown'
  return `${chatNameOf(member)}${harness ? ` (${harness})` : ''}: ${mode}${member.leftAt ? ', left' : ''}`
}

// The chat an unheld role is kept for; never one in older data, whose lines stay as they were.
const isAwaited = (member: RoleMemberChat, role?: RoleLine): boolean => Boolean(role && !role.holder
  && role.reservedFor === member.member && typeof member.standby === 'boolean' && !member.leftAt)
const AWAITED = 'takes over next'

// A standby chat's line: `standby: <name> (<harness label>), running, 2 jobs of its own`; `lead` for the awaited one.
const standbyText = (member: RoleMemberChat, lead = 'standby'): string => {
  const harness = shown(member.chat?.label, member.chat?.harness || member.harness || '')
  const mode = member.chat?.mode, state = member.state
  const chat = state === 'closed' ? 'closed' : mode === 'running' || state === 'busy' || state === 'idle' ? 'running'
    : state === 'quiet' ? 'quiet' : mode === 'resume' || mode === 'recover' ? 'closed' : 'unknown'
  const own = Number.isSafeInteger(member.ownJobs) ? member.ownJobs as number : 0
  return [`${lead}: ${chatNameOf(member)}${harness ? ` (${harness})` : ''}`, chat,
    own > 0 ? `${own} job${own === 1 ? '' : 's'} of its own` : ''].filter(Boolean).join(', ')
}

// A member drawn as a line: a standby chat's; `member: <name> (holds <role>)` for one whose place is another role; else
// as roleMemberText, with its state. Older data has no `standby` mark: always the last.
const roleMemberLine = (member: RoleMemberChat, role?: RoleLine, roles: RoleLine[] = []): string => {
  const awaited = isAwaited(member, role)
  if (typeof member.standby === 'boolean' && !member.leftAt) {
    const held = roles.filter(other => other.role !== role?.role && other.holder && !other.holder.legacy
      && other.holder.member === member.member).map(other => other.role)
    if (held.length) return `${awaited ? AWAITED : 'member'}: ${chatNameOf(member)} (holds ${held.join(' and ')})`
    if (member.standby) return standbyText(member, awaited ? AWAITED : undefined)
  }
  return `${awaited ? `${AWAITED}: ` : ''}${roleMemberText(member)}${member.state ? `, ${member.state}` : ''}`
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
      .map(member => h('li', {}, roleMemberLine({ ...member, state: undefined }, role, roles))))))))
  container.hidden = false
}

// ---- Role rows (j614 S6 T3, n63): the Sessions list by role ------------------------------------------------------
// The coordinator's role first; then one row per role by its holder's state group (GROUPS order), a vacant role by
// its best member's; each with its chats' own rows (joined from sessions[], antigravity[], piSessions[],
// codexSessions[] by `chats[].row`; a Codex chat through its member's `row`), holder first, a line per standby chat with
// its row folded behind it, and its other members as lines; then No role: the chats in none, by tool. Null for older
// data (no chats[] or no roles): the page draws as before.

const COORDINATOR_ROLE = 'coordinator'
// A member state's GROUPS place: busy -> Working, idle -> No tasks, quiet -> Unknown; closed, then none, after all.
const stateRank = (state: string | null | undefined): number =>
  state === 'busy' ? 0 : state === 'idle' ? 3 : state === 'quiet' ? 4 : state === 'closed' ? GROUPS.length : GROUPS.length + 1
const outsideRank = (r: AgBoardRow): number =>
  !Number.isFinite(ms(r.seenAt)) || Number.isFinite(r.quietSeconds) ? 4 : r.busy ? 0 : 3
const groupRank = (kind: Kind): number => GROUPS.findIndex(group => group.kind === kind)

const chatsOf = (board: Board): BoardChat[] | null => {
  const chats = (board as Board & { chats?: unknown }).chats
  if (!Array.isArray(chats)) return null
  return (chats as Partial<BoardChat>[]).filter((chat): chat is BoardChat =>
    Boolean(chat) && typeof chat.row === 'string' && typeof chat.tool === 'string')
}

// A Codex chat in no role has no codexSessions[] row: drawn from its chat alone, named by its row.
const codexChatRow = (chat: BoardChat): CodexBoardRow => ({ name: chat.row, id: chat.row, status: null,
  seenAt: chat.seenAt ?? null, busy: chat.busy, quietSeconds: null, open: 0, place: null, holder: false })

const roleTitle = (role: RoleLine, holder: RoleChat | undefined, held: RoleMemberChat | undefined,
  current: number, now: number): string => {
  if (noHolderText(role) || role.state === 'reserved' || (role.holder && role.holder.legacy)) return roleLineText(role, now)
  if (!role.holder || role.state === 'vacant') return `${role.role}: vacant, ${current} member${current === 1 ? '' : 's'}`
  const tool = role.holder.harnessLabel ? shown(role.holder.harnessLabel, role.holder.harness || '') : ''
  const name = shown(held?.chatName, holder ? holder.name : shown(role.holder.label, role.holder.member || role.role))
  const state = held?.state || (role.state === 'holder-gone' ? 'closed' : 'unknown')
  return `${role.role}: ${[tool, name, state, role.state === 'holder-gone' ? 'holder gone' : '', roleJobsText(role)].filter(Boolean).join(', ')}`
}

const roleRowOf = (role: RoleLine, chats: RoleChat[], now: number): RoleRow => {
  const members = (role.members || []).filter(m => m && typeof m.member === 'string' && ROLE_ID.test(m.member)) as RoleMemberChat[]
  const holderId = role.holder && !role.holder.legacy ? role.holder.member : null
  const held = holderId ? members.find(m => m.member === holderId) : undefined
  const holder = chats.find(c => c.chat.holder)
  const current = members.filter(m => !m.leftAt)
  const rank = holder ? holder.rank : held ? stateRank(held.state)
    : Math.min(stateRank(null), ...chats.map(c => c.rank), ...current.map(m => stateRank(m.state)))
  const rows = new Set(chats.map(c => c.chat.row)), joined = new Set(chats.map(c => c.chat.member).filter(Boolean))
  const waiting = current.filter(m => m.standby === true && m.member !== holderId)
  const isWaiting = (id: string | null | undefined): boolean => waiting.some(m => m.member === id)
  const apart = members.filter(m => !joined.has(m.member) && !(typeof m.row === 'string' && rows.has(m.row)) && !isWaiting(m.member))
  const first = apart.find(m => m === held && typeof m.standby === 'boolean') || null
  return { role, title: roleTitle(role, holder, held, current.length, now), rank, first,
    chats: chats.filter(c => !isWaiting(c.chat.member)),
    standby: waiting.map(m => ({ key: `${role.role}:${m.member}`, name: chatNameOf(m),
      text: standbyText(m, isAwaited(m, role) ? AWAITED : undefined),
      chat: chats.find(c => c.chat.member === m.member) || null })),
    members: apart.filter(m => m !== first) }
}

const roleBoard = (board: Board, query = ''): RoleBoard | null => {
  const roles = rolesOf(board)
  const chats = chatsOf(board)
  if (!roles || !roles.length || !chats) return null
  const named = new Set(roles.map(r => r.role))
  const codexOf = new Map<string, string>()
  for (const role of roles) for (const m of (role.members || []) as RoleMemberChat[])
    if (m && m.harness === 'codex' && typeof m.row === 'string') codexOf.set(m.row, m.member)
  const outside: Record<string, AgBoardRow[]> = { antigravity: outsideKept(board.antigravity, query),
    pi: outsideKept(board.piSessions, query), codex: outsideKept(board.codexSessions, query) }
  const co = coordinatorEntry(board, query) && board.coordinator ? board.coordinator : null
  const join = (chat: BoardChat): RoleChat | null => {
    if (chat.tool === 'claude') {
      const session = board.sessions.find(s => s.id === chat.row)
      return session ? { chat, kind: 'session', session, name: nameOf(session), rank: groupRank(kindOf(session)) } : null
    }
    const id = chat.tool === 'codex' ? chat.member ?? codexOf.get(chat.row) ?? chat.row : chat.row
    const row = (outside[chat.tool] || []).find(r => r.id === id)
    if (!row) return null
    // FR1: busy and open from the read model (chats[]), never the tool's own row alone: a gone chat is never busy
    const shown = { ...row, busy: chat.open && chat.busy, seenAt: row.seenAt ?? chat.seenAt ?? null }
    return { chat, kind: chat.tool as RoleChat['kind'], outside: shown, name: row.name,
      rank: !chat.open ? GROUPS.length : chat.busy ? 0 : outsideRank(shown) }
  }
  // FR2: a chat's role from roles[] (a role write refreshes them alone): the member it is (`member`, or a member's
  // `row`), the role whose seat it holds first, else its first role.
  const placeOf = (chat: BoardChat): { role: string; holder: boolean; member: string } | null => {
    let found: { role: string; holder: boolean; member: string } | null = null
    for (const role of roles) for (const m of (role.members || []) as RoleMemberChat[]) {
      if (!m || m.leftAt || !((chat.member && m.member === chat.member) || (typeof m.row === 'string' && m.row === chat.row))) continue
      const holder = Boolean(role.holder && !role.holder.legacy && role.holder.member === m.member)
      if (!found || (holder && !found.holder)) found = { role: role.role, holder, member: m.member }
    }
    return found
  }
  const drawn = new Map<string, RoleChat[]>()
  for (const chat of chats) {
    const place = placeOf(chat)
    if (!place || (co && (chat.row === co.id || place.member === co.id))) continue // co.id outside Claude: the member's
    const found = join({ ...chat, ...place })
    if (found) drawn.set(place.role, [...(drawn.get(place.role) || []), found])
  }
  if (co && named.has(COORDINATOR_ROLE)) // the coordinator's row heads its role, running or not
    drawn.set(COORDINATOR_ROLE, [{ chat: { row: co.id, tool: co.harness || 'claude', role: COORDINATOR_ROLE, holder: true, open: co.running,
      busy: coordinatorBusy(co), member: isOutsideClaude(co) ? co.id : chats.find(c => c.row === co.id)?.member ?? null }, kind: 'coordinator',
      name: co.name || 'coordinator', rank: 0 },
    ...(drawn.get(COORDINATOR_ROLE) || []).map(c => ({ ...c, chat: { ...c.chat, holder: false } }))])
  const now = Date.now()
  const rows = roles.map(role => roleRowOf(role, [...(drawn.get(role.role) || [])]
    .sort((a, b) => Number(b.chat.holder) - Number(a.chat.holder)), now))
  const placed = [...drawn.values()].flat()
  const taken = (kind: RoleChat['kind']): Set<string> =>
    new Set(placed.filter(c => c.kind === kind).map(c => (c.kind === 'session' ? c.session?.id : c.outside?.id) || ''))
  const members = new Set(roles.flatMap(role => (role.members || []).map(m => m && m.member)))
  const codexLeft = (board.codexSessions || []).filter(r => !members.has(r.id))
  const codexLoose = chats.filter(c => c.tool === 'codex' && !placeOf(c)
    && !codexLeft.some(r => r.id === (c.member ?? codexOf.get(c.row) ?? c.row))).map(codexChatRow)
  const sessions = taken('session'), ag = taken('antigravity'), pi = taken('pi')
  return {
    coordinator: rows.find(r => r.role.role === COORDINATOR_ROLE) || null,
    roles: rows.filter(r => r.role.role !== COORDINATOR_ROLE).map((r, at) => ({ r, at }))
      .sort((a, b) => a.r.rank - b.r.rank || a.at - b.at).map(x => x.r),
    noRole: { ...board, coordinator: named.has(COORDINATOR_ROLE) ? null : board.coordinator,
      sessions: board.sessions.filter(s => !sessions.has(s.id)),
      antigravity: board.antigravity?.filter(r => !ag.has(r.id)),
      piSessions: board.piSessions?.filter(r => !pi.has(r.id)),
      codexSessions: [...codexLeft, ...codexLoose] },
  }
}

// FR6: the `under <name>` mark for a session whose parent is drawn elsewhere (another role row, No role, closed);
// null when its parent is in `near` (it nests there), missing (the coordinator) or itself.
const parentName = (s: BoardSession, board: Board, near: Set<string>): string | null => {
  if (!s.parent || s.parent === s.id || near.has(s.parent)) return null
  const parent = [...board.sessions, ...(board.notRunning || [])].find(p => p.id === s.parent)
  return parent ? nameOf(parent as BoardSession) : null
}

const roleChatItem = (c: RoleChat, board: Board, changed: Set<string>, showSpace: boolean, query: string): HTMLElement | null =>
  c.kind === 'session' ? sessionRow(c.session as BoardSession, board, changed, showSpace, 0,
    parentName(c.session as BoardSession, board, new Set()))
    : c.kind === 'coordinator' ? coordinatorItem(board, query)
      : outsideItem(c.kind, c.kind === 'pi' ? piEntry(c.outside as PiBoardRow) : outsideEntry(c.outside as AgBoardRow))

const openStandby = new Set<string>() // standby lines the viewer opened, by RoleStandby.key
const toggleStandby = (key: string): void => {
  if (!openStandby.delete(key)) openStandby.add(key)
  renderSessions(data && data.board, new Set())
}
// Opens the standby line that `id`'s row is folded behind; false: none is.
const openStandbyOf = (board: Board, id: string): boolean => {
  const byRole = roleBoard(board)
  const line = byRole && [byRole.coordinator, ...byRole.roles].flatMap(r => r?.standby || []).find(s => s.chat?.chat.row === id)
  if (!line) return false
  openStandby.add(line.key)
  return true
}
const standbyItem = (s: RoleStandby, board: Board, changed: Set<string>, showSpace: boolean, query: string): HTMLElement => {
  if (!s.chat) return h('li', {}, h('div.standby.muted', {}, s.text))
  // A filter's matches, by text or by activity, are never behind a fold
  const open = openStandby.has(s.key) || query.trim() !== '' || activityFilter !== 'all'
  return h('li', {},
    h('div.standby.muted', {}, h('button.ctl.fold', { type: 'button', 'aria-expanded': String(open), 'data-focus': `standby-fold:${s.key}`,
      title: open ? `Fold ${s.name} to one line` : `Show all of ${s.name}`, onclick: () => toggleStandby(s.key) }, foldMark(open)), ' ', s.text),
    open ? h('ul.group-rows', {}, roleChatItem(s.chat, board, changed, showSpace, query)) : null)
}

const roleGroup = (r: RoleRow, board: Board, changed: Set<string>, showSpace: boolean, query: string): HTMLElement => {
  const lines = (members: RoleMemberChat[]): HTMLElement | null => members.length
    ? h('ul.relayed.muted', {}, members.map(m => h('li', {}, roleMemberLine(m, r.role, rolesOf(board) || [])))) : null
  return h(`div.group.role${r.role.role === COORDINATOR_ROLE ? '.honorary' : ''}`, {},
    h('h3.group-title', {}, r.title),
    lines(r.first ? [r.first] : []),
    r.chats.length ? h('ul.group-rows', {}, r.chats.map(c => roleChatItem(c, board, changed, showSpace, query))) : null,
    r.standby.length ? h('ul.group-rows', {}, r.standby.map(s => standbyItem(s, board, changed, showSpace, query))) : null,
    lines(r.members))
}
