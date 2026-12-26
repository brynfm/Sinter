// The runtime owns discovery and process creation. This adapter never shells out or
// treats a display row, file name or VS Code setting as a harness argument.
'use strict'

import type { RoleLine, RolesApi } from './workspaceRoles'
import type * as vs from 'vscode'
import type { WorkspaceReasonsApi } from './workspaceReasons'
const fs: typeof import('node:fs') = require('node:fs')
const path: typeof import('node:path') = require('node:path')
const child: typeof import('node:child_process') = require('node:child_process')
// Re-exported beside parse: the panel's sentence for the status fields parse keeps (workspace.ts is at its size line).
const { unavailableText }: WorkspaceReasonsApi = require('./workspaceReasons.js')
const { parseRoles }: RolesApi = require('./workspaceRoles.js')

const names = { pi: 'Pi', claude: 'Claude Code', codex: 'Codex', agy: 'Antigravity' } as const
type Tool = keyof typeof names
const tools = Object.keys(names) as Tool[]
const services = ['github', 'drive', 'custom'] as const
type Service = typeof services[number]
type Reading = { t: number; cpu: number | null; freeMiB: number | null; totalMiB: number | null }
type Adapter = { vendor: 'nvidia' | 'amd' | 'intel' | 'apple' | 'other'; totalMiB: number | null; freeMiB: number | null }
type Capacity = {
  ramMiB: number | null; freeMiB: number | null; commitFreeMiB: number | null
  diskMiB: number | null; diskFreeMiB: number | null
  memory: 'dedicated' | 'unified' | 'unknown'; capacityMiB: number | null
  gpus: Adapter[] | null; fit: 'unmeasured'
}
type Change = { tool: Tool; etag: string }
type Connection = {
  id: Tool; name: string; installed: boolean; supported: boolean; scope: string
  steps: string[]; notes: string; access: 'unknown'; wanted: boolean
}
type Connections = { project: string; etag: string; service: Service; entries: Connection[] }
type Row = { key: string; title: string; ref: string; state: string; source: string; detail: string }
type Snapshot = {
  version: 1; name: string; at: string; open: number; sessions: Row[]; needs: Row[]; jobs: Row[]
  requestJobs: Record<string, string>; jobOwners: Record<string, string>; roles?: RoleLine[]
}
// Every value start.py status can send: link state, and the live read's closed-set refusal code.
const linkStates = ['none', 'ok', 'broken'] as const
const localReasons = ['row-bound', 'no-session-here'] as const
type Status = {
  version: 1; project: string; board: Snapshot | null; tools: Record<Tool, boolean>; resume: Tool[]
  linked?: boolean; local?: Snapshot | null
  linkState?: typeof linkStates[number]; localReason?: typeof localReasons[number] | null
}
type Folder = { folder: vs.WorkspaceFolder; root: string; stamp: string }
type Launch = { tool: Tool; resume: boolean } |
  { tool: 'board'; view: 'sessions' | 'jobs' | 'needs'; source?: 'saved' | 'live' }
type Runtime = {
  bind(): Folder | undefined
  current(binding: Folder): boolean
  read(binding: Folder, signal: AbortSignal, expected?: string): Promise<Status>
  machine(binding: Folder, signal: AbortSignal, project: string): Promise<Reading>
  capacity(binding: Folder, signal: AbortSignal, project: string): Promise<Capacity>
  connections(binding: Folder, signal: AbortSignal, project: string, service: Service, change?: Change): Promise<Connections>
  terminal(binding: Folder, snapshot: Status, request: Launch, title: string): vs.TerminalOptions
}

function expect(ok: unknown): asserts ok {
  if (!ok) throw new Error('Workspace unavailable')
}

const object = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null && !Array.isArray(value)
const safe = (value: unknown, length: number): value is string =>
  typeof value === 'string' && value.length <= length && !/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u.test(value)

const records = (value: unknown, kind: 'sessions' | 'jobs' | 'needs'): Row[] => {
  expect(Array.isArray(value) && value.length <= 2048)
  const seen = new Set<string>()
  for (const row of value as unknown[]) {
    expect(object(row) && safe(row.key, 54) && safe(row.ref, 19) && safe(row.source, 200) && safe(row.title, 512) &&
      safe(row.detail, 1600) && safe(row.state, 160) && !seen.has(row.key))
    if (kind === 'sessions') expect(/^s[\da-f]{24}$/.test(row.key) && row.ref === '')
    if (kind === 'jobs') expect(/^j[1-9]\d*$/.test(row.ref) && row.key === row.ref)
    // An outside chat's question has no ask number: an empty ref, its key ends in `:stuck` (projection.py).
    if (kind === 'needs') expect(/^(a[1-9]\d*)?$/.test(row.ref) && /^s[\da-f]{24}:(a[1-9]\d*|stuck)$/.test(row.key) && row.key.endsWith(':' + (row.ref || 'stuck')))
    seen.add(row.key)
  }
  return value as Row[]
}

const parse = (raw: string): Status => {
  const data: unknown = JSON.parse(raw)
  expect(object(data) && data.version === 1 && typeof data.project === 'string' && /^[a-f0-9]{64}$/.test(data.project))
  const available = data.tools
  expect(object(available) && Object.keys(available).length === tools.length && tools.every(k => typeof available[k] === 'boolean'))
  expect(Array.isArray(data.resume) && data.resume.every(k => tools.includes(k) && k !== 'agy' && available[k] === true))
  expect(data.linked === undefined || typeof data.linked === 'boolean')
  expect(data.local === undefined || data.local === null || data.linked === true)
  for (const board of [data.board, data.local === undefined ? null : data.local]) {
    if (board === null) continue
    expect(object(board) && board.version === 1 && safe(board.name, 200) && safe(board.at, 50) &&
      Number.isFinite(Date.parse(board.at)) && Number.isSafeInteger(board.open) && Number(board.open) >= 0)
    const sessions = new Set(records(board.sessions, 'sessions').map(s => s.key))
    const jobs = new Set(records(board.jobs, 'jobs').map(j => j.key))
    const needs = new Set(records(board.needs, 'needs').map(n => n.key))
    for (const n of needs) expect(sessions.has(n.split(':')[0]))
    expect(object(board.requestJobs) && object(board.jobOwners))
    for (const [key, ref] of Object.entries(board.requestJobs)) expect(needs.has(key) && typeof ref === 'string' && jobs.has(ref))
    for (const [key, session] of Object.entries(board.jobOwners)) expect(jobs.has(key) && typeof session === 'string' && sessions.has(session))
    const roles = parseRoles(board) // own scope: invalid roles drop, the board stands
    if (roles) board.roles = roles
    else delete board.roles
  }
  // An older or newer core never breaks the panel: an unknown value reads as absent, not an error.
  if (!(linkStates as readonly unknown[]).includes(data.linkState)) delete data.linkState
  if (data.localReason !== null && !(localReasons as readonly unknown[]).includes(data.localReason)) delete data.localReason
  return data as Status
}

// File identity stays local to this process. Never use a display name, the
// board's configured location or another workspace's parent as a launch root.
const stamp = (target: string, file = false): string => {
  expect(process.platform === 'win32' && /^[a-zA-Z]:\\/.test(target) && path.normalize(target) === target &&
    !/[\p{Cc}\p{Cf}]/u.test(target) && !target.slice(2).includes(':'))
  let p = target
  const parts = []
  for (;;) {
    const st = fs.lstatSync(p, { bigint: true })
    expect((file && p === target ? st.isFile() && st.nlink === 1n : st.isDirectory()) &&
      st.ino > 0n && !st.isSymbolicLink() && fs.realpathSync.native(p).toLowerCase() === p.toLowerCase())
    parts.push([st.dev, st.ino, st.birthtimeNs].join(':'))
    if (path.dirname(p) === p) break
    p = path.dirname(p)
  }
  return parts.join('/')
}

// Python that starts the packaged runtime and planner: only python.org's installer folders (per user, then all
// users), then its install manager's; the first place holding a usable one wins, newest 3.NN (NN >= 13) there,
// only builds this host runs (its own architecture first), and only a file the stamp check accepts. Never PATH,
// the py launcher or a project file.
const pythonMissing = 'Python 3.13 or newer was not found. Install it from python.org, then try again.'
const pythonUnusable = 'Python was found but cannot be used from this location (linked or redirected folder).'
type PythonFiles = { list(folder: string): string[]; check(file: string): void }
const pythonFiles: PythonFiles = { list: folder => fs.readdirSync(folder), check: file => { stamp(file, true) } }
type PythonFolder = { minor: number; arch: string }
// Installer: Python3NN (x64), Python3NN-32, Python3NN-arm64. Install manager: pythoncore-3.NN-64|32|arm64.
const installerFolder = (name: string): PythonFolder | undefined => {
  const match = /^Python3(\d{2})(-32|-arm64)?$/.exec(name)
  return match ? { minor: Number(match[1]), arch: match[2] === '-32' ? 'ia32' : match[2] === '-arm64' ? 'arm64' : 'x64' } : undefined
}
const managerFolder = (name: string): PythonFolder | undefined => {
  const match = /^pythoncore-3\.(\d{2})-(64|32|arm64)$/.exec(name)
  return match ? { minor: Number(match[1]), arch: match[2] === '64' ? 'x64' : match[2] === '32' ? 'ia32' : 'arm64' } : undefined
}

function findPython(env: NodeJS.ProcessEnv = process.env, files: PythonFiles = pythonFiles,
    arch: string = process.arch): { python: string } | { reason: string } {
  const roots: [string | undefined, string[], typeof installerFolder][] = [
    [env.LOCALAPPDATA, ['Programs', 'Python'], installerFolder], [env.ProgramFiles, [], installerFolder],
    [env.LOCALAPPDATA, ['Python'], managerFolder],
  ]
  // Builds this host runs, best first: x64 never runs arm64; ia32 only 32-bit; arm64 emulates x64, then 32-bit.
  const runnable = ({ x64: ['x64', 'ia32'], arm64: ['arm64', 'x64', 'ia32'], ia32: ['ia32'] } as Record<string, string[]>)[arch] ?? [arch]
  let refused = false // a python.exe existed but failed the stamp check
  for (const [base, below, layout] of roots) {
    if (typeof base !== 'string' || !/^[a-zA-Z]:\\[^\\]/.test(base) || path.win32.normalize(base) !== base) continue
    const folder = path.win32.join(base, ...below)
    let names: string[]
    try { names = files.list(folder) } catch { continue }
    const versions = names.flatMap(name => {
      const found = layout(name)
      return found && found.minor >= 13 && runnable.includes(found.arch) ? [{ name, ...found }] : []
    }).sort((a, b) => b.minor - a.minor || runnable.indexOf(a.arch) - runnable.indexOf(b.arch))
    for (const { name } of versions) {
      const python = path.win32.join(folder, name, 'python.exe')
      try { files.check(python) } catch (error) {
        const code = (error as NodeJS.ErrnoException)?.code
        if (code !== 'ENOENT' && code !== 'ENOTDIR') refused = true
        continue
      }
      return { python }
    }
  }
  return { reason: refused ? pythonUnusable : pythonMissing }
}

const startPython = (): string => {
  const found = findPython()
  if ('reason' in found) throw new Error(found.reason)
  return found.python
}

// A start file lies outside the open project: no project file runs as the runtime, the planner or their Python.
const outside = (root: string, target: string): boolean => {
  const rel = path.relative(root, target)
  return path.isAbsolute(rel) || rel.startsWith('..' + path.sep)
}

// The text a surface shows for a failed start: the missing or unusable Python by name, else its own general message.
const failureText = (error: unknown, general: string): string =>
  error instanceof Error && (error.message === pythonMissing || error.message === pythonUnusable) ? error.message : general

function bind(v: typeof vs): Folder | undefined {
  try {
    const ws = v.workspace
    if (!ws.isTrusted || v.env.remoteName !== undefined || ws.workspaceFile || ws.workspaceFolders?.length !== 1) return
    const folder = ws.workspaceFolders[0], uri = folder.uri, root = uri.fsPath
    if (uri.scheme !== 'file' || uri.authority || uri.query || uri.fragment || path.dirname(root) === root) return
    return { folder, root, stamp: stamp(root) }
  } catch { return }
}

const args = (request: Launch, status: Status): string[] => {
  expect(/^[a-f0-9]{64}$/.test(status.project))
  let head: string[]
  if (request.tool === 'board') {
    const source = request.source ?? 'saved'
    expect(source === 'live' ? status.linked && status.local : source === 'saved' && status.board)
    expect(['sessions', 'needs', 'jobs'].includes(request.view))
    head = ['board', '--view', request.view, '--source', source]
  } else {
    expect(tools.includes(request.tool) && status.tools[request.tool] && typeof request.resume === 'boolean')
    expect(!request.resume || status.resume.includes(request.tool))
    head = ['launch', request.tool, ...(request.resume ? ['--resume'] : [])]
  }
  return [...head, '--bound', status.project]
}

function machineArgs(project: string) {
  expect(/^[a-f0-9]{64}$/.test(project))
  return ['machine', '--bound', project]
}

function parseReading(raw: string): Reading {
  const row: unknown = JSON.parse(raw)
  expect(object(row) && Object.keys(row).length === 4)
  const { t, cpu, freeMiB, totalMiB } = row
  const integer = (n: unknown, min: number, max: number): n is number =>
    typeof n === 'number' && Number.isSafeInteger(n) && n >= min && n <= max
  expect(integer(t, 1, 253402300799))
  expect(cpu === null || (typeof cpu === 'number' && cpu >= 0 && cpu <= 100))
  expect((totalMiB === null && freeMiB === null) ||
    (integer(totalMiB, 1, 2 ** 30) && integer(freeMiB, 0, totalMiB)))
  return { t, cpu, freeMiB, totalMiB }
}

function capacityArgs(project: string) {
  expect(/^[a-f0-9]{64}$/.test(project))
  return ['capacity', '--bound', project]
}

// This is a separate, one-shot call. Neither Watch nor opening Machine requests it.
function parseCapacity(raw: string): Capacity {
  const data: unknown = JSON.parse(raw)
  expect(object(data) && Object.keys(data).length === 9)
  const { ramMiB, freeMiB, commitFreeMiB, diskMiB, diskFreeMiB, memory, capacityMiB, gpus, fit } = data
  function mib(n: unknown, min: number, max = 2 ** 40): asserts n is number | null {
    expect(n === null || (typeof n === 'number' && Number.isSafeInteger(n) && n >= min && n <= max))
  }
  mib(ramMiB, 1)
  mib(freeMiB, 0, ramMiB ?? -1)
  mib(commitFreeMiB, 0)
  mib(diskMiB, 1)
  mib(diskFreeMiB, 0, diskMiB ?? -1)
  mib(capacityMiB, 1)
  expect(memory === 'dedicated' || memory === 'unified' || memory === 'unknown')
  expect((memory === 'unknown') === (capacityMiB === null))
  expect(memory !== 'unified' || capacityMiB === ramMiB)
  expect(fit === 'unmeasured')
  expect(gpus === null || (Array.isArray(gpus) && gpus.length <= 16))
  const cards = gpus === null ? null : gpus.map((entry: unknown): Adapter => {
    expect(object(entry) && Object.keys(entry).length === 3)
    const { vendor, totalMiB, freeMiB } = entry
    expect(vendor === 'nvidia' || vendor === 'amd' || vendor === 'intel' || vendor === 'apple' || vendor === 'other')
    mib(totalMiB, 1)
    mib(freeMiB, 0, totalMiB ?? -1)
    return { vendor, totalMiB, freeMiB }
  })
  if (memory === 'dedicated') {
    expect(cards && cards.length > 0)
    const preferred = cards.filter(card => card.vendor === 'nvidia')
    const sizes = (preferred.length ? preferred : cards).map(card => card.totalMiB ?? 0)
    expect(!sizes.includes(0) && capacityMiB === Math.max(...sizes))
  }
  return { ramMiB, freeMiB, commitFreeMiB, diskMiB, diskFreeMiB, memory, capacityMiB, gpus: cards, fit }
}

function connectionArgs(project: string, service: Service, change?: Change): string[] {
  expect(/^[a-f0-9]{64}$/.test(project) && services.includes(service))
  const request = ['connections', '--bound', project, '--json', '--service', service]
  if (change) {
    expect(tools.includes(change.tool) && /^[a-f0-9]{64}$/.test(change.etag))
    request.push('--toggle', change.tool, '--etag', change.etag)
  }
  return request
}

function parseConnections(raw: string, project: string, service: Service): Connections {
  const data: unknown = JSON.parse(raw)
  expect(object(data) && data.project === project && data.service === service &&
    typeof data.etag === 'string' && /^[a-f0-9]{64}$/.test(data.etag))
  expect(Array.isArray(data.entries) && data.entries.length === tools.length)
  const seen = new Set<string>()
  for (const entry of data.entries as unknown[]) {
    expect(object(entry) && Object.keys(entry).length === 9 && typeof entry.id === 'string' &&
      tools.includes(entry.id as Tool) && !seen.has(entry.id))
    seen.add(entry.id)
    expect(typeof entry.installed === 'boolean' && typeof entry.supported === 'boolean' &&
      entry.access === 'unknown' && typeof entry.wanted === 'boolean')
    expect(safe(entry.name, 48) && safe(entry.scope, 320) && safe(entry.notes, 768))
    expect(Array.isArray(entry.steps) && entry.steps.length > 0 && entry.steps.length <= 8 &&
      entry.steps.every(step => safe(step, 512)))
  }
  return data as Connections
}

function runtime(v: typeof vs, extension: string): Runtime {
  const current = (binding: Folder): boolean => {
    const now = bind(v)
    return now?.folder === binding.folder && now.root === binding.root && now.stamp === binding.stamp
  }
  const command = (binding: Folder) => {
    expect(current(binding))
    const python = startPython()
    const script = path.join(extension, 'workspace', 'start.py')
    for (const target of [python, script]) {
      stamp(target, true)
      expect(outside(binding.root, target))
    }
    return { python, prefix: ['-I', '-B', '-S', script] }
  }
  const invoke = async (binding: Folder, signal: AbortSignal, request: string[], maxBuffer: number) => {
    const { python, prefix } = command(binding)
    expect(!signal.aborted)
    const output = await new Promise<string>((resolve, reject) => {
      child.execFile(python, [...prefix, ...request], {
        cwd: binding.root, signal, shell: false, windowsHide: true, encoding: 'utf8', timeout: 12000, maxBuffer,
        env: { SystemRoot: process.env.SystemRoot, WINDIR: process.env.WINDIR },
      }, (error, stdout, stderr) => {
        if (error || stderr) reject(new Error('Cannot load this workspace'))
        else resolve(stdout)
      })
    })
    expect(!signal.aborted && current(binding))
    return output
  }
  return {
    bind: () => bind(v), current,
    async machine(binding, signal, project) {
      return parseReading(await invoke(binding, signal, machineArgs(project), 512))
    },
    async capacity(binding, signal, project) {
      return parseCapacity(await invoke(binding, signal, capacityArgs(project), 4096))
    },
    async connections(binding, signal, project, service, change) {
      const raw = await invoke(binding, signal, connectionArgs(project, service, change), 65536)
      return parseConnections(raw, project, service)
    },
    async read(binding, signal, expected) {
      if (expected !== undefined) expect(/^[a-f0-9]{64}$/.test(expected))
      const request = ['status', ...(expected ? ['--bound', expected] : [])]
      const output = await invoke(binding, signal, request, 16 * 1024 * 1024)
      const data = parse(output)
      expect(expected === undefined || data.project === expected)
      return data
    },
    terminal(binding, snapshot, request, title) {
      const { python, prefix } = command(binding)
      return {
        name: title, cwd: binding.folder.uri, shellPath: python, shellArgs: [...prefix, ...args(request, snapshot)],
        location: { viewColumn: v.ViewColumn.One, preserveFocus: false }, isTransient: true,
        iconPath: new v.ThemeIcon(request.tool === 'board' ? 'list-tree' : 'terminal'),
      }
    },
  }
}

export type { Tool, Row, Snapshot, Status, Folder, Runtime, Launch, Service, Connections, Change, Reading, Capacity }
export type RuntimeApi = {
  bind: typeof bind; stamp: typeof stamp; runtime: typeof runtime; tools: typeof tools; names: typeof names; services: typeof services
  findPython: typeof findPython; startPython: typeof startPython; failureText: typeof failureText; pythonMissing: typeof pythonMissing
  pythonUnusable: typeof pythonUnusable; outside: typeof outside; unavailableText: typeof unavailableText
}
module.exports = {
  names, tools, runtime, parse, args, bind, stamp, services, connectionArgs, parseConnections, machineArgs, parseReading,
  capacityArgs, parseCapacity, findPython, startPython, failureText, pythonMissing, pythonUnusable, outside, unavailableText,
}
