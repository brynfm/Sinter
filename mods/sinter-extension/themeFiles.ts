// A browser can read only the chosen base and 27 concrete board colours.
// Write beside a held dashboard and its own roadmap. Leave any unrecognised file intact.
'use strict'
import type * as vs from 'vscode'
import type { State } from './appearance'
import type { BoardApi } from './board'
import type { ExtensionMessage } from './messages'
const crypto: typeof import('node:crypto') = require('node:crypto')
const fs: typeof import('node:fs') = require('node:fs')
const path: typeof import('node:path') = require('node:path')
const { boardIn, sameFolder, knownTheme: known }: BoardApi = require('./board.js')

type Message = Extract<ExtensionMessage, { type: 'sinterColors' }>
const equal = (a: string, b: string) => sameFolder(a, b, process.platform)
// Checked against build/palette.json in themeFiles.test.js. Old files must match the exact generated order too.
const pageKeys = [
  '--mark-active', '--mark-complete', '--mark-queued', '--mark-urgent', '--scrim', '--raised', '--track',
  '--hover', '--line', '--outline', '--text', '--text-dim', '--text-muted', '--ghost',
  '--accent', '--success', '--amber', '--red', '--tint-accent', '--tint-amber', '--tint-ghost',
  '--tint-shine', '--on-fill', '--glow-tint', '--tint-success', '--plot', '--ring',
]
const simple = (colors: Record<string, string>) => colors && typeof colors === 'object' && !Array.isArray(colors) &&
  Object.keys(colors).length === pageKeys.length && pageKeys.every(key =>
    Object.hasOwn(colors, key) && typeof colors[key] === 'string' && /^#[a-f0-9]{6}(?:[a-f0-9]{2})?$/i.test(colors[key]))
const encode = (colors: Record<string, string>) => JSON.stringify(Object.fromEntries(pageKeys.map(k => [k, colors[k]])))

// An identical fsPath on a virtual host cannot grant access to the local project.
// A remote window must itself be running on the same workspace scheme and authority.
function themeRoots(host: typeof vs, context: vs.ExtensionContext): string[] {
  if (!host.workspace.isTrusted) return []
  const roots = host.workspace.workspaceFolders ?? []
  const remote = host.env.remoteName !== undefined
  const here = context.extensionUri
  const valid = ({ uri }: vs.WorkspaceFolder) => {
    if (uri.query || uri.fragment || !path.isAbsolute(uri.fsPath) || path.normalize(uri.fsPath) !== uri.fsPath) return false
    if (!remote) return uri.scheme === 'file' && !uri.authority && !/^[\\/]{2}/.test(uri.fsPath)
    return context.extension?.extensionKind === 2 && uri.scheme === 'vscode-remote' && !!uri.authority &&
      here?.scheme === uri.scheme && here.authority === uri.authority
  }
  return roots.every(valid) ? roots.map(r => r.uri.fsPath) : []
}

// No association by name or the containing repository. A parent or neighbour never inherits art or colours.
function selection(folder: string, state?: State): Message | undefined {
  if (!state || !equal(folder, boardIn(state.folder.root))) return
  try { if (!safeDirectory(state.folder.root, boardIn(state.folder.root))) return } catch { return }
  const { base, page } = state.view
  if (!page || !known(base) || !simple(page)) return
  return { type: 'sinterColors', base, colors: page }
}

function script(folder: string, fallback: string, state?: State): string {
  const message = selection(folder, state)
  if (!message) return fallback
  const theme = 'window.__THEME__ = "' + message.base + '";\n'
  if (state?.view.selected === message.base) return theme
  return theme + 'window.__SINTER_COLORS__ = ' + encode(message.colors!) + ';\n'
}

function safeDirectory(root: string, dir: string): boolean {
  if (!path.isAbsolute(root) || path.dirname(root) === root) return false
  for (let p = dir; ; p = path.dirname(p)) {
    const info = fs.lstatSync(p)
    if (info.isSymbolicLink() || !info.isDirectory() || !equal(fs.realpathSync.native(p), p)) return false
    if (equal(p, root)) break
    if (p === path.dirname(p)) return false
  }
  const page = fs.lstatSync(path.join(dir, 'index.html'))
  return page.isFile() && page.nlink === 1 && !page.isSymbolicLink()
}

function previous(file: string): string | undefined {
  const info = fs.lstatSync(file, { throwIfNoEntry: false })
  if (!info) return
  if (!info.isFile() || info.isSymbolicLink() || info.nlink !== 1 || info.size > 4096) throw new Error()
  const last = fs.readFileSync(file, 'utf8')
  const match = /^window\.__THEME__ = "([a-z][a-z0-9]*)";\r?\n(?:window\.__SINTER_COLORS__ = (\{[^\r\n]+\});\r?\n)?$/.exec(last)
  if (!match || !known(match[1]) || match[0] !== last) throw new Error()
  if (match[2]) {
    const colors = JSON.parse(match[2])
    if (!simple(colors) || encode(colors) !== match[2]) throw new Error()
  }
  return last
}

function publishTheme(roots: string[], folder: string, fallback: string, state?: State) {
  const root = roots.find(r => equal(boardIn(r), folder))
  if (!root) return
  try { if (!safeDirectory(root, boardIn(root))) return } catch { return }
  const text = script(folder, fallback, state)
  const board = boardIn(root)
  for (const dir of [board, path.join(board, '..', 'roadmap')]) {
    const file = path.join(dir, 'theme.js')
    let temp: string | undefined
    try {
      if (!safeDirectory(root, dir)) continue
      const old = previous(file)
      if (old === text) continue
      const name = path.join(dir, '.theme-' + crypto.randomUUID() + '.tmp')
      const fd = fs.openSync(name, 'wx', 0o600)
      temp = name
      try { fs.writeFileSync(fd, text) } finally { fs.closeSync(fd) }
      if (!safeDirectory(root, dir) || previous(file) !== old) continue
      if (old === undefined) fs.linkSync(name, file)
      else { fs.renameSync(name, file); temp = undefined }
    } catch { /* Optional publication. A read-only, missing or changed page keeps its last theme. */ }
    finally {
      if (temp) {
        try { fs.unlinkSync(temp) } catch { /* Another window or a locked directory. */ }
      }
    }
  }
}

export type PageThemeApi = { themeRoots: typeof themeRoots; selection: typeof selection; publishTheme: typeof publishTheme }
module.exports = { themeRoots, selection, publishTheme, script }
