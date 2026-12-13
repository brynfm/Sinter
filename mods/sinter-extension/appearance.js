// Generated from appearance.ts by mods/build/build.mts: edit the .ts and rebuild.
// Project-local visual preferences. Keep IDs, names and images out of generated board files.
'use strict'






const crypto                               = require('node:crypto')
const fs                           = require('node:fs')
const path                             = require('node:path')
const { bind }             = require('./workspaceRuntime.js')
const { palette }                 = require('./themeColors.js')
const { validThumbnail }                = require('./projectArtHost.js')









const { editorTheme, knownTheme }           = require('./board.js')
const exact = (input         , fields          )                                   =>
  !!input && typeof input === 'object' && !Array.isArray(input) &&
  Object.keys(input).length === fields.length && fields.every(k => Object.hasOwn(input, k))
const cancelled = new Error('Theme removal cancelled')
const fresh = () => crypto.randomBytes(24).toString('hex')
function ensure(ok         )             {
  if (!ok) throw new Error('Visual preferences unavailable')
}

function packaged(extension        )          {
  const json = (name        ) => JSON.parse(fs.readFileSync(path.join(extension, 'resources', 'studio', name), 'utf8'))
  const { themes, roles, page } = json('palette.json')
  return palette({ themes, roles, page }, json('theme-template.json').colors)
}

function editorBase(host      )         {
  const name = host.workspace.getConfiguration().get('workbench.colorTheme', '')
  const kind = host.window.activeColorTheme?.kind
  return editorTheme(name, kind === 1 || kind === 4)
}

function createAppearance(host      , context                     , load = packaged, source         = bind) {
  let inks                     , busy = false, closed = false
  const listeners = new Set            ()
  const empty = fresh()
  // A board refresh can fire many times per second. Check an identical encoded image only once.
  let checkedImage                = null

  function read()                    {
    if (closed) return
    const folder = source(host)
    if (!folder) return
    const key = 'sinter.appearance.v1.' + crypto.createHash('sha256')
      .update(JSON.stringify([folder.root, folder.stamp])).digest('hex')
    const raw          = context.workspaceState.get(key) ?? { revision: empty, selected: null, themes: [], image: null }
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

  function current(before        )                    {
    try {
      const value = read()
      if (!before || (value?.key === before.key && value.folder.folder === before.folder.folder)) return value
    } catch { /* Invalid or unavailable storage cannot supply colours, an image or a write target. */ }
    return
  }

  async function change(before       , message         )                {
    ensure(!closed && !busy)
    const original = current(before)
    ensure(original && inks && original.view.revision === before.view.revision)
    const { view, key } = original
    ensure(message && typeof message === 'object' && !Array.isArray(message))
    const input = message
    ensure(input.revision === view.revision)
    const next        = { revision: fresh(), themes: view.themes, selected: view.selected, image: view.image }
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
          ? { ...t, name: original.originalNames.get(t.id)  } : t)
      }
      await context.workspaceState.update(key, next)
      ensure(current(before)?.view.revision === next.revision)
      for (const notify of listeners) {
        try { notify() } catch { /* A closed tab cannot block the next listener. */ }
      }
    } finally { busy = false }
  }

  function subscribe(callback            ) {
    listeners.add(callback)
    return { dispose() { listeners.delete(callback) } }
  }

  return { current, change, subscribe, dispose() { closed = true; checkedImage = null; listeners.clear() } }
}

const services = new WeakMap                                 ()
function appearance(host      , context                     )             {
  let service = services.get(context)
  if (!service) {
    service = createAppearance(host, context)
    services.set(context, service)
    context.subscriptions.push(service)
  }
  return service
}


module.exports = { appearance, createAppearance, packaged, cancelled }
