// Project sessions in Explorer, an editor overview and native terminal tabs.
// Only locally created terminal handles can be focused, labelled or stopped.
// The published board is a separate list. Its display keys never launch anything.
'use strict'

import type * as vs from 'vscode'
import type { Runtime, RuntimeApi, Folder, Status, Snapshot, Row, Launch, Tool } from './workspaceRuntime'
import type { GalleryApi } from './gallery'
import type { ConnectionsApi } from './connections'
import type { MachineApi } from './machine'
import type { ProjectApi } from './projectPicker'
import type { AppearanceApi } from './appearance'
import type { StudioApi } from './themeStudio'
import type { SurfacesApi } from './themeSurfaces'
import type { Brief, BriefApi } from './roleBriefs'
import type { Clock, RefreshPacingApi } from './refreshPacing'
const fs: typeof import('node:fs') = require('node:fs')
const path: typeof import('node:path') = require('node:path')
const crypto: typeof import('node:crypto') = require('node:crypto')
const { names, tools, runtime, failureText, unavailableText }: RuntimeApi = require('./workspaceRuntime.js')
const { gallery }: GalleryApi = require('./gallery.js')
const { connections }: ConnectionsApi = require('./connections.js')
const { machine }: MachineApi = require('./machine.js')
const { projectPicker }: ProjectApi = require('./projectPicker.js')
const { appearance }: AppearanceApi = require('./appearance.js')
const { studio }: StudioApi = require('./themeStudio.js')
const { surfaces }: SurfacesApi = require('./themeSurfaces.js')
const briefs: BriefApi = require('./roleBriefs.js')
const { pacing }: RefreshPacingApi = require('./refreshPacing.js')

type Host = typeof vs
type RoleScope = { folder: Folder; project: string; board: Snapshot; panel: vs.WebviewPanel; revision: number }
type RoleService = {
  read(folder: Folder, project: string, board: Snapshot): object | undefined
  handover(snapshot: object, seat: object, target: object): boolean | Promise<boolean>
  reviewPolicy(snapshot: object, seat: object, policy: 'manual' | 'suggest' | 'automatic'): boolean | Promise<boolean>
}
const { RoleHost }: {
  RoleHost: new (window: Host['window'], service: RoleService | undefined, scope: () => RoleScope | undefined) =>
    { reset(): void; view(): object | undefined; review(input: unknown): Promise<boolean> }
} = require('./roleControls.js')
type Live = { id: number; label: string; name: string; original: string; terminal: vs.Terminal; board?: 'saved' | 'live' }
type Entry = {
  id: string; label: string; description?: string; icon: string; context?: string
  children?: Entry[]; live?: Live; row?: Row; brief?: Brief; action?: string; expanded?: boolean
}
const prefix = 'sinter.workspace.'
const message = 'Open one trusted local project folder on Windows to use Sinter Workspace.'
const failed = 'Cannot read this workspace. Check the project folder and the local Python installation.'
const display = (s: string): string => s.replace(/\$\(/g, '＄(')
const normal = (name: string) => name.normalize('NFKC').trim().toLowerCase().replace(/\s+/gu, ' ')
const safeLabel = (s: string): boolean =>
  s.trim().length > 0 && s.length <= 48 && !/[\p{C}\p{Zl}\p{Zp}[\]<>]/u.test(s) && !s.includes('$(')

// Reserve literal labels before numbering duplicates. Row order can change on a board refresh.
function numbered(rows: Row[]): Map<string, string> {
  const labels = new Map<string, string>(), used = new Set<string>()
  const buckets = new Map<string, Row[]>()
  for (const row of rows) {
    const id = normal(display(row.title))
    used.add(id)
    if (!buckets.has(id)) buckets.set(id, [])
    buckets.get(id)?.push(row)
  }
  for (const group of buckets.values()) {
    group.sort((a, b) => a.key < b.key ? -1 : a.key > b.key ? 1 : 0)
    group.forEach((row, index) => {
      const base = display(row.title)
      let label = base
      if (group.length > 1) {
        const numbered = base + ' (' + (index + 1) + ' of ' + group.length + ')'
        label = numbered
        for (let i = 1; used.has(normal(label)); i++) label = i + '. ' + numbered
      }
      used.add(normal(label))
      labels.set(row.key, label)
    })
  }
  return labels
}

type OwnerInfo = Record<string, { label: string; summary: string; work: boolean }>

// Only the validated local snapshot can supply these links. Work is independent of whether a chat is running.
function ownerInfo(board: Snapshot): OwnerInfo {
  const jobs = new Map<string, number>(), needs = new Map<string, number>()
  for (const key of Object.values(board.jobOwners)) jobs.set(key, (jobs.get(key) || 0) + 1)
  for (const request of board.needs) {
    const key = request.key.slice(0, request.key.lastIndexOf(':'))
    needs.set(key, (needs.get(key) || 0) + 1)
  }
  const anonymous = board.sessions.filter(s => s.title === 'Session').map(s => s.key).sort()
  const aliases = new Map(anonymous.map((key, i) => [key, 'Owner ' + (i + 1)]))
  const names = numbered(board.sessions.map(s => ({ ...s, title: aliases.get(s.key) || s.title })))
  const result: OwnerInfo = Object.create(null)
  for (const row of board.sessions) {
    const count = jobs.get(row.key) || 0, requests = needs.get(row.key) || 0
    const lines = [count ? count + (count === 1 ? ' open job' : ' open jobs') : '',
      requests ? requests + (requests === 1 ? ' request' : ' requests') : '', row.detail].filter(Boolean)
    result[row.key] = {
      label: names.get(row.key) || display(row.title),
      summary: lines.join(' · ') || 'No visible work', work: lines.length > 0,
    }
  }
  return result
}

function tree(board: Snapshot | null, live: Live[], error: string, owners?: OwnerInfo): Entry[] {
  const database = !!owners
  const items: Entry[] = [
    { id: 'home', label: 'Open Workspace', icon: 'layout', action: 'open' },
    { id: 'new', label: 'Start a chat in a terminal', icon: 'add', action: 'new' },
    { id: 'resume', label: 'Continue a past chat in a terminal…', icon: 'history', action: 'resume' },
    { id: 'studio', label: 'Theme Studio', icon: 'symbol-color', action: 'studio' },
  ]
  if (live.length) items.push({
    id: 'running', label: 'Open in this window', description: String(live.length), icon: 'terminal', expanded: true,
    children: live.map(t => ({
      id: 'terminal-' + t.id, label: t.label, description: t.name, context: 'sinter.live', live: t,
      icon: t.board ? 'list-tree' : 'terminal',
    })),
  })
  if (!board) {
    items.push({ id: 'none', label: error || 'No verified board here', icon: 'info', action: 'refresh' })
    return items
  }
  const labels = owners ? new Map<string, string>() : numbered(board.sessions)
  for (const [field, title, icon] of [
    ['needs', database ? 'Recorded requests' : 'Needs you', 'bell'],
    ['sessions', database ? 'Owners with work' : 'Published roles', 'organization'],
    ['jobs', 'Open jobs', 'tasklist'],
  ] as const) {
    const rows = board[field]
    const group: Entry = {
      id: field, label: title, icon, expanded: field === (database ? 'jobs' : 'sessions'),
      description: String(rows.length), children: rows.map(row => ({
        id: row.key, row, label: owners?.[row.key]?.label || labels.get(row.key) || row.ref + '  ' + display(row.title),
        description: owners?.[row.key]?.summary || display(row.source + ' · ' + row.state), context: 'sinter.' + field,
        icon: field === 'sessions' ? (row.state === 'Busy' ? 'pulse' : 'comment') : field === 'needs' ? 'question' : 'circle-outline',
      })),
    }
    if (field === 'sessions' && owners && group.children) {
      const other = group.children.filter(child => !owners[child.id].work)
      group.children = group.children.filter(child => owners[child.id].work)
      group.description = String(group.children.length)
      items.push(group)
      if (other.length) items.push({ id: 'other', label: 'Other records', icon: 'archive', expanded: false,
        children: other, description: String(other.length) })
    } else items.push(group)
  }
  return items
}

// Use packaged assets only. Folder-supplied HTML and the board's JavaScript never enter this panel.
function markup(v: Host, web: vs.Webview, assets: vs.Uri, style = 'workspace.css'): string {
  const url = (name: string) => web.asWebviewUri(v.Uri.joinPath(assets, name)).toString()
  const tokens: Record<string, string> = {
    nonce: crypto.randomBytes(24).toString('hex'), styleUri: url(style),
    scriptUri: url('client.js'), artUri: style === 'workspace.css' ? url('projectArt.js') : '', cspSource: web.cspSource,
  }
  const html = fs.readFileSync(v.Uri.joinPath(assets, 'index.html').fsPath, 'utf8')
  return html.replace(/\{\{(nonce|styleUri|scriptUri|artUri|cspSource)\}\}/g, (_, key: string) => tokens[key])
}

// A role row's title and source -> true: one chat matched, the board brings its tab forward or says why not; false: no
// match, this host says where to open it (j526).
type ChatOpener = (title: string, source: string) => boolean

function mount(v: Host, context: vs.ExtensionContext, client: Runtime, roleService?: RoleService,
  openChat?: ChatOpener, clock?: Clock): void {
  const subscriptions = context.subscriptions
  const changes = new v.EventEmitter<Entry | undefined>()
  let folder: Folder | undefined, status: Status | undefined, token: string | undefined
  // Policy requests have no target key. Separate the revision ranges of different panels.
  let revision = roleService ? crypto.randomInt(1, 2 ** 47) : 0, readNumber = 0, next = 0, closed = false, choosing = false
  let failure = '', roots: Entry[] = []
  let live: Live[] = []
  let watcher: vs.FileSystemWatcher | undefined, noteWatcher: vs.FileSystemWatcher | undefined
  let pending: Promise<void> | undefined, read: AbortController | undefined
  let editor: vs.WebviewPanel | undefined, selected: string | undefined, panelReady = false
  const readPacing = pacing(() => view.visible || !!editor?.visible, () => { if (!closed) void refresh() }, clock)
  let owners: OwnerInfo | undefined
  let handoffs: Brief[] = [], note: { item: Brief; text: string } | undefined
  let briefNotice = ''
  let pageBoard: Snapshot | null = null // the board last posted to the page: a chat request names one of its roles
  function loadHandoffs(bound?: Folder): void {
    handoffs = []
    briefNotice = ''
    if (bound?.stamp) {
      try { handoffs = briefs.catalog(bound) }
      catch { briefNotice = 'Handoffs unavailable. Check the local folder and refresh.' }
    }
    if (!handoffs.some(row => row.slug === note?.item.slug && row.key === note.item.key &&
        row.relative === note.item.relative && row.root === note.item.root)) {
      if (bound && note) briefNotice = 'This handoff changed. Choose the role again.'
      note = undefined
    }
  }
  function recheckHandoffs(): void {
    if (!status || !current(folder)) return
    const before = handoffs, previousNotice = briefNotice, reviewed = note
    loadHandoffs(folder)
    if (reviewed === note && before.length === handoffs.length && before.every((old, i) =>
      old.relative === handoffs[i].relative && old.key === handoffs[i].key && old.root === handoffs[i].root)) {
      // Preserve the tree entries that are still clickable after a no-op recheck.
      handoffs = before
      if (!briefNotice) briefNotice = previousNotice
      if (briefNotice === previousNotice) return
    }
    publish()
  }

  let preferSaved = false
  const isLocal = () => !!status?.local && (!preferSaved || !status.board)
  const activeBoard = () => (isLocal() ? status?.local : status?.board) || null
  const unavailable = () => !!status?.linked && !status.local
  const current = (bound: Folder | undefined): bound is Folder =>
    !closed && bound !== undefined && folder === bound && client.current(bound)
  const preferences = appearance(v, context)
  const theme = surfaces(preferences, markup)
  const settings = studio(v, context, preferences, theme.paint)
  const comparison = gallery(v, context, current, theme.paint)
  const setup = connections(v, context, client, current, theme.paint)
  const monitor = machine(v, context, client, current, theme.paint)
  const starter = projectPicker(v, context, theme.paint)
  const forProject = () => {
    const state = preferences.current()
    if (state && current(folder) && state.folder.folder === folder.folder && state.folder.stamp === folder.stamp &&
        state.folder.root === folder.root) return state
    return undefined
  }
  const roles = new RoleHost(v.window, roleService, () => {
    if (!editor || !panelReady || pending || readPacing.waiting() || !current(folder) || !status?.board ||
        isLocal() || unavailable() || token !== status.project) return
    return { folder, project: status.project, board: status.board, panel: editor, revision }
  })
  async function showMachine(): Promise<void> {
    const bound = folder
    if (await ready() && current(bound) && status) monitor.show(bound, status.project)
  }
  async function showConnections(): Promise<void> {
    const bound = folder
    if (await ready() && current(bound) && status) setup.show(bound, status.project)
  }
  async function compare(): Promise<void> {
    if (current(folder)) await comparison.show(folder)
    else void v.window.showWarningMessage(message)
  }
  const present = (handle: Live) => current(folder) && live.includes(handle) &&
    v.window.terminals.includes(handle.terminal) && handle.terminal.exitStatus === undefined
  const knows = (entry: Entry) => current(folder) && roots.some(item => item === entry || item.children?.includes(entry))

  const provider: vs.TreeDataProvider<Entry> = {
    onDidChangeTreeData: changes.event,
    getChildren(entry) {
      if (!current(folder)) return []
      if (!entry) return roots
      return knows(entry) ? entry.children || [] : []
    },
    getTreeItem(entry) {
      if (!knows(entry)) return new v.TreeItem('Unavailable')
      const collapsible = v.TreeItemCollapsibleState
      const item = new v.TreeItem(entry.label, entry.children?.length
        ? (entry.expanded ? collapsible.Expanded : collapsible.Collapsed) : collapsible.None)
      item.id = entry.id
      item.description = entry.description
      item.contextValue = entry.context
      item.iconPath = new v.ThemeIcon(entry.icon)
      const row = entry.row
      if (row) item.tooltip = [entry.label, entry.description, row.detail, activeBoard()?.at].filter(Boolean).join('\n')
      if (!entry.children) {
        item.command = entry.action
          ? { title: entry.label, command: prefix + entry.action }
          : { title: 'Open', command: prefix + 'select', arguments: [entry] }
      }
      return item
    },
  }
  const view = v.window.createTreeView('sinter.sessions', { treeDataProvider: provider, showCollapseAll: true })

  // A 192px image can outweigh the board. Send it once per webview and appearance revision.
  let sentArt: string | undefined
  function send(roleError = ''): void {
    if (!editor || !panelReady || !current(folder)) return
    const snapshot = status ? {
      version: 1, tools: status.tools, resume: status.resume, board: activeBoard(), live: isLocal(),
      ...(isLocal() && owners ? { owners } : {}), toggle: !!status.local && !!status.board, published: !!status.board,
      unavailable: unavailable(), notice: unavailable() ? unavailableText(status) : '', // one text with view.message
    } : null
    const active = v.window.activeTerminal
    const panel = editor, at = revision
    const roleControls = roles.view()
    const choice = forProject()?.view
    const finish = choice?.selected ? choice.base : ''
    const art = choice && { revision: choice.revision, image: choice.image,
      accent: choice.editor?.['--vscode-textLink-foreground'] }
    if (roleService && (editor !== panel || revision !== at || !current(folder))) return
    pageBoard = snapshot?.board ?? null
    void editor.webview.postMessage({
      kind: 'state', revision, folder: path.basename(folder.root), status: snapshot, error: failure || roleError, select: selected,
      ...(roleControls ? { roleControls } : {}),
      ...(status ? { handoffs: {
        entries: handoffs.map(({ slug, label }) => ({ slug, label })), apps: briefs.providers(v),
        active: note && { slug: note.item.slug, text: note.text }, notice: briefNotice,
      } } : {}),
      finish,
      ...(art && art.revision === sentArt ? {} : { art: art ?? null }),
      terminals: live.filter(present).map(t => ({ id: t.id, label: t.label, name: t.name, active: t.terminal === active })),
    }).then(sent => {
      if (sent && editor === panel) sentArt = art?.revision
    }, () => undefined)
    selected = undefined
  }

  function publish(): void {
    revision++
    const board = activeBoard()
    owners = current(folder) && board && isLocal() ? ownerInfo(board) : undefined
    roots = current(folder) ? tree(board, live, failure || (status ? '' : 'Checking tools…'), owners) : []
    if (roots.length && status) {
      const apps = briefs.providers(v), links: Entry[] = []
      if (handoffs.length) links.push({
        id: 'handoffs', label: 'Continue a role', icon: 'book', description: String(handoffs.length), expanded: true,
        children: handoffs.map(brief => ({id: 'brief-' + brief.slug, label: brief.label, icon: 'note', brief})),
      })
      if (apps.claude) links.push({ id: 'claude', label: 'Claude sessions', icon: 'comment-discussion', action: 'claude' })
      roots.splice(1, 0, ...links)
      if (handoffs.length) for (const root of roots) if (root.id === 'jobs' || root.id === 'sessions') root.expanded = false
    }
    view.description = current(folder)
      ? path.basename(folder.root) + (isLocal() ? ' · Local jobs' : status?.board ? ' · Saved board' : '') : undefined
    view.message = !roots.length ? message : unavailable() ? unavailableText(status) : undefined
    changes.fire(undefined)
    send()
  }

  function detach(): void {
    roles.reset()
    loadHandoffs()
    readNumber++
    comparison.dispose()
    setup.dispose()
    monitor.dispose()
    starter.dispose()
    settings.dispose()
    theme.clear()
    preferSaved = false
    panelReady = false
    read?.abort()
    read = pending = undefined
    readPacing.stop()
    watcher?.dispose()
    noteWatcher?.dispose()
    watcher = noteWatcher = undefined
    folder = status = token = selected = undefined
    // Do not end an interactive shell because the folder or trust changed.
    live = []
    editor?.dispose()
    editor = undefined
    roots = []
    owners = undefined
    failure = ''
  }

  function refresh(): Promise<void> {
    roles.reset()
    readPacing.started()
    readNumber++
    const bound = folder
    if (!current(bound)) {
      detach()
      publish()
      return Promise.resolve()
    }
    read?.abort()
    const guard = new AbortController()
    read = guard
    const nextRead = client.read(bound, guard.signal, token).then(data => {
      if (guard.signal.aborted || read !== guard) return
      if (!current(bound) || token && token !== data.project) throw new Error()
      token = data.project
      const wasLocal = isLocal()
      status = data
      loadHandoffs(bound)
      if (wasLocal !== isLocal()) selected = undefined
      failure = ''
    }).catch(error => {
      if (guard.signal.aborted || read !== guard) return
      status = undefined
      failure = failureText(error, failed)
      loadHandoffs()
      selected = undefined
    }).finally(() => {
      if (read !== guard) return
      read = pending = undefined
      if (!current(bound)) detach()
      publish()
    })
    pending = nextRead
    return nextRead
  }

  const changed = () => { roles.reset(); readPacing.changed() } // the role frame may no longer match the files

  function connect(): void {
    detach()
    folder = client.bind()
    if (folder) {
      watcher = v.workspace.createFileSystemWatcher(new v.RelativePattern(folder.folder,
        '.claude/session-roles/{dashboard/board-data.js,sessions.db,sessions.db-journal,sessions.db-wal,sessions.db-shm}'))
      watcher.onDidChange(changed)
      watcher.onDidCreate(changed)
      watcher.onDidDelete(changed)
      // Invalidating a handoff needs neither a new database read nor a chat wake.
      noteWatcher = v.workspace.createFileSystemWatcher(new v.RelativePattern(folder.folder,
        '{temp/sinter-resume/*.md,Saved/SinterResume/*.md}'))
      noteWatcher.onDidChange(recheckHandoffs)
      noteWatcher.onDidCreate(recheckHandoffs)
      noteWatcher.onDidDelete(recheckHandoffs)
      if (view.visible) void refresh() // detach() closed the editor
      else readPacing.changed() // hidden: marks stale only
    }
    publish()
  }

  async function ready(): Promise<boolean> {
    if (!current(folder)) {
      void v.window.showWarningMessage(message)
      return false
    }
    if (readPacing.isStale()) await refresh() // a change came while hidden, after any read in flight began
    else if (pending || !status) await (pending || refresh())
    if (!status || pending || !current(folder)) {
      void v.window.showWarningMessage(failure || message)
      return false
    }
    return true
  }

  function start(request: Launch): void {
    if (!current(folder) || !status) return
    const board = request.tool === 'board' ? request.source ?? 'saved' : undefined
    if (board) {
      const prior = live.find(t => t.board === board && present(t))
      if (prior) return prior.terminal.show()
    }
    const id = ++next
    const name = request.tool === 'board' ? (board === 'live' ? 'Local jobs' : 'Terminal board') : names[request.tool]
    const original = name + (board ? '' : ' ' + id)
    let label = original
    for (let i = 2; live.some(t => normal(t.label) === normal(label)); i++) label = original + ' · ' + i
    const options = client.terminal(folder, status, request, 'Sinter · ' + original)
    const terminal = v.window.createTerminal(options)
    live.push({ terminal, name, label, original, id, board })
    terminal.show()
    publish()
  }

  async function choose(resume: boolean): Promise<void> {
    if (choosing) return
    choosing = true
    try {
      if (!await ready() || !current(folder) || !status) return
      const bound = folder
      const choices = tools.filter(t => status?.tools[t] && (!resume || status.resume.includes(t))).map((tool: Tool) => ({
        label: names[tool], description: display(path.basename(bound.root)), tool,
      }))
      if (!choices.length) {
        void v.window.showWarningMessage('No supported tools found. Check the installation and refresh Sinter.')
        return
      }
      const choice = await v.window.showQuickPick(choices, {
        title: (resume ? 'Continue a past chat in a terminal' : 'Start a chat in a terminal') + ' · ' + display(bound.root),
        placeHolder: resume
          ? 'Choose a tool, then select the chat in its terminal. Check the project. Role ownership stays unchanged.'
          : 'Choose a tool to start in this folder. Joining a Sinter role is separate.',
      })
      if (!choice || !choices.includes(choice) || !current(bound)) return
      // Recheck the project and executable after the asynchronous picker.
      const check = refresh(), at = readNumber
      await check
      if (!current(bound) || readNumber !== at || pending || !status?.tools[choice.tool] ||
          resume && !status.resume.includes(choice.tool)) {
        void v.window.showWarningMessage('That chat tool is no longer available here.')
        return
      }
      start({ tool: choice.tool, resume })
    } finally { choosing = false }
  }

  async function terminalBoard(): Promise<void> {
    const bound = folder
    const requested = status ? isLocal() : undefined
    if (!await ready() || !current(bound)) return
    if (requested !== undefined && requested !== isLocal()) {
      void v.window.showWarningMessage('The board source changed. Check the current view before opening the terminal.')
      return
    }
    if (!activeBoard()) {
      void v.window.showWarningMessage('No verified board in this project yet.')
      return
    }
    start({ tool: 'board', view: isLocal() ? 'jobs' : 'sessions', source: isLocal() ? 'live' : 'saved' })
  }

  function side(): void {
    if (!current(folder) || !status?.board) return
    const setting = v.workspace.getConfiguration('claudeBoard').get('dashboardFolder', '')
    const where = path.join(folder.root, '.claude', 'session-roles', 'dashboard')
    if (setting.trim() && path.normalize(setting.trim()).toLowerCase() !== where.toLowerCase()
      || !fs.existsSync(path.join(where, 'index.html'))) {
      void v.window.showWarningMessage('The secondary board is missing here or configured for a different folder.')
      return
    }
    void v.commands.executeCommand('claudeBoard.view.focus')
  }

  function select(entry?: Entry): void | Promise<void> {
    if (!entry || !knows(entry)) return
    if (entry.live && present(entry.live)) entry.live.terminal.show()
    if (entry.brief) return viewBrief(entry.brief)
    if (entry.row) open(entry.row.key)
  }

  async function find(): Promise<void> {
    if (!await ready() || !current(folder)) return
    const items = roots.flatMap(item => item.children || []).map(entry => ({
      label: entry.label, description: entry.description, detail: entry.row ? display(entry.row.detail) : undefined, entry,
    }))
    if (!items.length) {
      void v.window.showInformationMessage('No chats, roles, jobs or requests to search in this project yet.')
      return
    }
    const choice = await v.window.showQuickPick(items, {
      title: 'Find in Sinter', placeHolder: 'Chat, role, job, request, tool or status', matchOnDescription: true, matchOnDetail: true,
    })
    if (choice && items.includes(choice)) select(choice.entry)
  }

  async function change(entry: Entry | undefined, stop: boolean): Promise<void> {
    const item = entry?.live
    if (!entry || !item || !knows(entry) || !present(item)) return
    if (stop) {
      const heading = item.label === item.original ? item.label : item.label + ' (' + item.original + ')'
      const decision = await v.window.showWarningMessage('End ' + heading + '?', {
        modal: true, detail: 'This closes its terminal and may interrupt work. It cannot close a Sinter job or release a registered role.',
      }, 'End terminal')
      if (decision === 'End terminal' && present(item)) item.terminal.dispose()
    } else {
      const valid = (value: string) => safeLabel(value) && !live.some(t =>
        t !== item && normal(t.label) === normal(value))
      const label = await v.window.showInputBox({
        value: item.label, title: 'Label this terminal in Sinter', prompt: 'Applies only to the chat list in this window.',
        validateInput: s => valid(s) ? undefined : 'Use a unique short name without brackets or control characters.',
      })
      if (label && valid(label) && present(item)) {
        item.label = label.trim()
        publish()
      }
    }
  }

  async function viewBrief(item: Brief): Promise<void> {
    const bound = folder, panel = editor
    if (!current(bound) || !status || !handoffs.includes(item)) return
    const refreshInProgress = pending
    if (refreshInProgress) {
      // A sidebar reveal can trigger a refresh just before the user clicks a role.
      await refreshInProgress
      if (!current(bound) || editor !== panel || pending || !status) return
      const same = handoffs.find(row => row.slug === item.slug && row.root === item.root &&
        row.relative === item.relative && row.key === item.key)
      if (!same) {
        void v.window.showInformationMessage('The handoff changed. Choose the role again.')
        return
      }
      item = same
    }
    note = undefined
    try {
      note = { item, text: briefs.readBrief(bound, item) }
      briefNotice = ''
    } catch { briefNotice = 'This handoff is unavailable or changed. Refresh before continuing.' }
    open('handoffs', true)
  }

  async function copyBrief(slug: unknown): Promise<void> {
    const bound = folder, reviewed = note
    if (!current(bound) || !status || pending || !reviewed || reviewed.item.slug !== slug) return
    try {
      if (briefs.readBrief(bound, reviewed.item) !== reviewed.text) throw new Error()
      const prompt = briefs.resumePrompt(bound, reviewed.item)
      if (!current(bound) || reviewed !== note) return
      await v.env.clipboard.writeText(prompt)
      if (!current(bound) || reviewed !== note) return
      briefNotice = 'Prompt copied. Choose the right project and chat, then paste it. Nothing was sent.'
    } catch {
      if (!current(bound) || reviewed !== note) return
      note = undefined
      briefNotice = 'Could not copy the prompt. Check the folder and refresh the handoff.'
    }
    revision++
    send()
  }

  async function nativeView(tool: unknown): Promise<void> {
    if (!current(folder) || !status || pending || tool !== 'claude') return
    try { await briefs.openNative(v, tool) } catch {
      if (!closed) void v.window.showWarningMessage('Cannot show that view. Check the extension in this VS Code profile.')
    }
  }

  function receive(panel: vs.WebviewPanel, input: unknown): void {
    if (editor !== panel || !current(folder) || !input || typeof input !== 'object' || Array.isArray(input)) return
    const msg = input as Record<string, unknown>
    if (msg.kind === 'image') {
      const state = forProject()
      if (!state || !panelReady) return
      void preferences.change(state, msg).catch(() => {
        if (editor === panel) send('The image could not be saved. Check this project and try again.')
      })
      return
    }
    if (msg.kind === 'roleHandoff' || msg.kind === 'rolePolicy') {
      // A change dropped the role frame; this click fails, a read now (no gap) makes the next one work.
      if (panel.visible && readPacing.waiting()) void refresh()
      void roles.review(input).then(ok => {
        if (!editor || !panelReady || !current(folder)) return
        // A different panel may have opened while the old review kept controls unavailable.
        revision++
        send(ok || editor !== panel ? '' : 'Role review unavailable. Check the current session and try again.')
      }).catch(problem)
      return
    }
    if (msg.kind === 'ready') {
      sentArt = undefined
      if (panelReady && roleService) { roles.reset(); revision++ }
      panelReady = true
      return send()
    }
    if (msg.revision !== revision) return send()
    if (msg.kind === 'readBrief' || msg.kind === 'copyBrief' || msg.kind === 'nativeView') {
      if (!panelReady || !panel.active || !panel.visible || Object.keys(msg).length !== 3) return
      if (pending && msg.kind !== 'readBrief') {
        void v.window.showInformationMessage('Sinter is refreshing this project. Try again when it finishes.')
        return
      }
      if (msg.kind === 'nativeView') void nativeView(msg.tool)
      else if (msg.kind === 'copyBrief') void copyBrief(msg.slug)
      else {
        const item = handoffs.find(row => row.slug === msg.slug)
        if (item) void viewBrief(item).catch(problem)
      }
      return
    }
    switch (msg.kind) {
      case 'new': case 'resume': void choose(msg.kind === 'resume').catch(problem); break
      case 'refresh': void refresh(); break
      case 'board': side(); break
      case 'terminal': void terminalBoard().catch(problem); break
      case 'gallery': void compare().catch(problem); break
      case 'starter': if (Object.keys(msg).length === 2) starter.show(); break
      case 'studio': if (panelReady && forProject() && Object.keys(msg).length === 2) settings.show(); break
      case 'machine': if (Object.keys(msg).length === 2) void showMachine().catch(problem); break
      case 'connections': void showConnections().catch(problem); break
      case 'switch':
        if (status?.local && status.board) {
          preferSaved = !preferSaved
          selected = undefined
          publish()
        }
        break
      case 'focus': {
        const target = live.find(t => t.id === msg.id)
        if (target && present(target)) target.terminal.show()
        break
      }
      case 'chat': {
        // Requests are answered in the asking chat. The page names a role row; it never holds a session id.
        if (Object.keys(msg).length !== 3 || typeof msg.key !== 'string') break
        const row = pageBoard?.sessions.find(item => item.key === msg.key)
        if (row && !openChat?.(row.title, row.source))
          v.window.setStatusBarMessage(row.title + ': open its chat in ' + row.source + '.', 5000)
        break
      }
    }
  }

  function open(key?: string, justReviewed = false): void {
    if (!current(folder)) {
      void v.window.showWarningMessage(message)
      return
    }
    if (!justReviewed) recheckHandoffs()
    selected = key
    revision++
    if (!editor) {
      panelReady = false
      const assets = v.Uri.joinPath(context.extensionUri, 'resources', 'workspace')
      const project = path.basename(folder.root)
      const title = normal(project) === 'sinter' ? 'Sinter Workspace' : 'Sinter Workspace · ' + display(project)
      const panel = v.window.createWebviewPanel('sinter.workspace', title,
        v.ViewColumn.One, {
          enableScripts: true, enableCommandUris: false, enableForms: false, localResourceRoots: [assets],
          retainContextWhenHidden: true,
        })
      editor = panel
      const subscription = panel.webview.onDidReceiveMessage((input: unknown) => receive(panel, input))
      const visible = panel.onDidChangeViewState(() => {
        if (editor === panel && panel.visible) readPacing.shown(!status && !pending)
        if (editor === panel && panel.visible && panel.active) recheckHandoffs()
      })
      panel.onDidDispose(() => {
        subscription.dispose()
        visible.dispose()
        if (editor === panel) {
          roles.reset()
          editor = undefined
          note = undefined
          briefNotice = ''
          selected = undefined
          panelReady = false
        }
      })
      try {
        panel.webview.html = theme.paint(v, panel.webview, assets)
      } catch (e) {
        panel.dispose()
        throw e
      }
    } else {
      editor.reveal(v.ViewColumn.One)
      send()
    }
    readPacing.shown(!status && !pending)
  }

  function problem(error?: unknown): void {
    if (!closed) void v.window.showWarningMessage(failureText(error, 'Sinter could not open that view or terminal. Check the folder and refresh.'))
  }
  function register(command: string, perform: (entry?: Entry) => unknown): void {
    subscriptions.push(v.commands.registerCommand(prefix + command, async (entry?: Entry) => {
      try { await perform(entry) } catch (error) { problem(error) }
    }))
  }
  register('open', () => open())
  register('continue', async () => {
    if (await ready()) open('handoffs')
  })
  register('claude', async () => { if (await ready()) await nativeView('claude') })
  register('new', () => choose(false))
  register('resume', () => choose(true))
  register('refresh', () => refresh())
  register('project', starter.show)
  register('studio', settings.show)
  subscriptions.push(preferences.subscribe(() => { theme.refresh(); send() }))
  register('board', terminalBoard)
  register('gallery', compare)
  register('connections', showConnections)
  register('machine', showMachine)
  register('find', find)
  register('select', select)
  register('end', entry => change(entry, true))
  register('rename', entry => change(entry, false))
  subscriptions.push(changes, view,
    view.onDidChangeVisibility(e => { if (e.visible && current(folder)) readPacing.shown(!status && !pending) }),
    v.workspace.onDidChangeWorkspaceFolders(connect),
    v.workspace.onDidGrantWorkspaceTrust(connect),
    v.window.onDidChangeWindowState(state => { if (state.focused && folder) changed() }),
    v.window.onDidChangeActiveTerminal(() => { if (editor) send() }),
    v.window.onDidCloseTerminal(terminal => {
      const ended = live.find(t => t.terminal === terminal)
      if (!ended) return
      live = live.filter(t => t !== ended)
      publish()
      const code = terminal.exitStatus?.code
      if (code === 2 || code === 126) void v.window.showWarningMessage(ended.name + ' stopped. Check the project and tool installation.')
    }),
    { dispose: () => { closed = true; detach() } })
  connect()
}

function activate(v: Host, context: vs.ExtensionContext, openChat?: ChatOpener): void {
  if (process.platform === 'win32' && v.env.remoteName === undefined)
    mount(v, context, runtime(v, context.extensionPath), undefined, openChat)
}

export type { ChatOpener }
export type WorkspaceApi = { activate: typeof activate }
module.exports = { activate, mount, numbered, markup, ownerInfo }
