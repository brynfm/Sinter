// Project-local visual preferences. Keep IDs, names and images out of generated board files.
'use strict'
import type * as vs from 'vscode'
import type { Folder, RuntimeApi } from './workspaceRuntime'
import type { BoardApi } from './board'
import type { ProjectArtApi } from './projectArtHost'
import type { Theme, Palette, ThemeColorsApi } from './themeColors'

const crypto: typeof import('node:crypto') = require('node:crypto')
const fs: typeof import('node:fs') = require('node:fs')
const path: typeof import('node:path') = require('node:path')
const { bind }: RuntimeApi = require('./workspaceRuntime.js')
const { palette }: ThemeColorsApi = require('./themeColors.js')
const { validThumbnail }: ProjectArtApi = require('./projectArtHost.js')

type Host = typeof vs
type Colors = Record<string, string>
type Saved = { revision: string; themes: Theme[]; selected: string | null; image: string | null }
type View = Saved & { active: string; base: string; page: Colors | null; editor: Colors | null }
type State = { key: string; folder: Folder; view: View; originalNames: ReadonlyMap<string, string> }
type Appearance = ReturnType<typeof createAppearance>
type Source = (host: Host) => Folder | undefined

const { editorTheme, knownTheme }: BoardApi = require('./board.js')
const exact = (input: unknown, fields: string[]): input is Record<string, unknown> =>
  !!input && typeof input === 'object' && !Array.isArray(input) &&
  Object.keys(input).length === fields.length && fields.every(k => Object.hasOwn(input, k))
const cancelled = new Error('Theme removal cancelled')
const fresh = () => crypto.randomBytes(24).toString('hex')
function ensure(ok: unknown): asserts ok {
  if (!ok) throw new Error('Visual preferences unavailable')
}

function packaged(extension: string): Palette {
  const json = (name: string) => JSON.parse(fs.readFileSync(path.join(extension, 'resources', 'studio', name), 'utf8'))
  const { themes, roles, page } = json('palette.json')
  return palette({ themes, roles, page }, json('theme-template.json').colors)
}

function editorBase(host: Host): string {
  const name = host.workspace.getConfiguration().get('workbench.colorTheme', '')
  const kind = host.window.activeColorTheme?.kind
  return editorTheme(name, kind === 1 || kind === 4)
}

function createAppearance(host: Host, context: vs.ExtensionContext, load = packaged, source: Source = bind) {
  let inks: Palette | undefined, busy = false, closed = false
  const listeners = new Set<() => void>()
  const empty = fresh()
  // A board refresh can fire many times per second. Check an identical encoded image only once.
  let checkedImage: string | null = null

  function read(): State | undefined {
    if (closed) return
    const folder = source(host)
    if (!folder) return
    const key = 'sinter.appearance.v1.' + crypto.createHash('sha256')
      .update(JSON.stringify([folder.root, folder.stamp])).digest('hex')
    const raw: unknown = context.workspaceState.get(key) ?? { revision: empty, selected: null, themes: [], image: null }
    ensure(exact(raw, ['revision', 'themes', 'selected', 'image']))
    const { revision, selected, image } = raw
    ensure(typeof revision === 'string' && /^[a-f0-9]{48}$/.test(revision))
    ensure(image === null || (typeof image === 'string' && (image === checkedImage || validThumbnail(image))))
    checkedImage = image
    inks ??= load(context.extensionPath)
    const { themes, originalNames } = inks.restore(raw.themes)
    const theme = themes.find(t => t.id === selected)
    ensure(selected === null || (typeof selected === 'string' && (!!theme || knownTheme(selected))))
    const active = selected ?? editorBase(host)
    const base = theme?.base ?? active
    const page = selected === null ? null : inks.page(theme ?? selected)
    const editor = selected === null ? null : inks.editor(theme ?? selected)
    return { key, folder, originalNames, view: { revision, selected, active, base, themes, image, page, editor } }
  }

  function current(before?: State): State | undefined {
    try {
      const value = read()
      if (!before || (value?.key === before.key && value.folder.folder === before.folder.folder)) return value
    } catch { /* Invalid or unavailable storage cannot supply colours, an image or a write target. */ }
    return
  }

  async function change(before: State, message: unknown): Promise<void> {
    ensure(!closed && !busy)
    const original = current(before)
    ensure(original && inks && original.view.revision === before.view.revision)
    const { view, key } = original
    ensure(message && typeof message === 'object' && !Array.isArray(message))
    const input = message as Record<string, unknown>
    ensure(input.revision === view.revision)
    const next: Saved = { revision: fresh(), themes: view.themes, selected: view.selected, image: view.image }
    busy = true
    try {
      switch (input.kind) {
        case 'image':
          ensure(exact(input, ['kind', 'revision', 'image']))
          ensure(input.image === null || (typeof input.image === 'string' && validThumbnail(input.image)))
          next.image = input.image
          break
        case 'save': {
          ensure(exact(input, ['kind', 'revision', 'theme']))
          const item = inks.validate(input.theme)
          next.themes = inks.save(view.themes, item)
          next.selected = item.id
          break
        }
        case 'use':
          ensure(exact(input, ['kind', 'revision', 'id']) && typeof input.id === 'string')
          ensure(knownTheme(input.id) || view.themes.some(t => t.id === input.id))
          next.selected = input.id
          break
        case 'follow':
          ensure(exact(input, ['kind', 'revision']))
          next.selected = null
          break
        case 'remove': {
          ensure(exact(input, ['kind', 'revision', 'id']))
          const item = view.themes.find(t => t.id === input.id)
          ensure(item)
          const answer = await host.window.showWarningMessage('Delete the local copy “' + item.name + '”?',
            { modal: true, detail: 'This removes this project’s copy. Exported files stay unchanged.' }, 'Delete Copy')
          if (answer !== 'Delete Copy') throw cancelled
          next.themes = view.themes.filter(t => t.id !== input.id)
          if (view.selected === input.id) next.selected = null
          break
        }
        default: throw new Error('Unsupported appearance action')
      }
      ensure(current(before)?.view.revision === view.revision)
      if (original.originalNames.size) {
        const edited = input.kind === 'save' ? next.selected : null
        next.themes = next.themes.map(t => t.id !== edited && original.originalNames.has(t.id)
          ? { ...t, name: original.originalNames.get(t.id)! } : t)
      }
      await context.workspaceState.update(key, next)
      ensure(current(before)?.view.revision === next.revision)
      for (const notify of listeners) {
        try { notify() } catch { /* A closed tab cannot block the next listener. */ }
      }
    } finally { busy = false }
  }

  function subscribe(callback: () => void) {
    listeners.add(callback)
    return { dispose() { listeners.delete(callback) } }
  }

  return { current, change, subscribe, dispose() { closed = true; checkedImage = null; listeners.clear() } }
}

const services = new WeakMap<vs.ExtensionContext, Appearance>()
function appearance(host: Host, context: vs.ExtensionContext): Appearance {
  let service = services.get(context)
  if (!service) {
    service = createAppearance(host, context)
    services.set(context, service)
    context.subscriptions.push(service)
  }
  return service
}
export type { View, Appearance, State }
export type AppearanceApi = { appearance: typeof appearance; cancelled: Error }
module.exports = { appearance, createAppearance, packaged, cancelled }
