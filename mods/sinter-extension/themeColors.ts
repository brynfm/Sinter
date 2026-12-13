// Studio v1. Only the packaged registry and editor template supply variable names.
const { types }: typeof import('node:util') = require('node:util')

type Colors = Record<string, string>
type Theme = { version: 1; id: string; name: string; base: string; colors: Colors }
type Palette = {
  validate(value: unknown): Theme
  collection(value: unknown): Theme[]
  restore(value: unknown): { themes: Theme[]; originalNames: ReadonlyMap<string, string> }
  save(current: unknown, value: unknown): Theme[]
  page(value: unknown): Colors
  editor(value: unknown): Colors
}
type Ink = (colors: Colors) => string
type Fields = Record<string, unknown>

function check(ok: unknown): asserts ok {
  if (!ok) throw new Error('Invalid theme data')
}

// Inspect descriptors before touching any value. No object coercion, proxy traps or getters.
function field(obj: object, key: string): unknown {
  const d = Object.getOwnPropertyDescriptor(obj, key)
  check(d?.enumerable && Object.hasOwn(d, 'value'))
  return d.value
}

function record(value: unknown, keys?: string[]): Fields {
  check(value !== null && typeof value === 'object' && !types.isProxy(value) && !Array.isArray(value))
  const proto = Object.getPrototypeOf(value)
  check(proto === Object.prototype || proto === null)
  const own = Reflect.ownKeys(value)
  check(!keys || own.length === keys.length)
  const result: Fields = Object.create(null)
  for (const key of keys ?? own) {
    check(typeof key === 'string')
    result[key] = field(value, key)
  }
  return result
}

function rgb(value: unknown): string {
  check(typeof value === 'string' && /^#[0-9a-fA-F]{6}$/.test(value))
  return value
}

function luminance(hex: string): number {
  return [.2126, .7152, .0722].reduce((sum, weight, i) => {
    const s = parseInt(hex.slice(1 + 2 * i, 3 + 2 * i), 16) / 255
    return sum + weight * (s <= .04045 ? s / 12.92 : ((s + .055) / 1.055) ** 2.4)
  }, .05)
}

// The same 63 unrounded comparisons as Studio and the single-theme exporter.
const pairs = [
  ['strong text muted', 'ground chrome raised hover select onfill', 4.5],
  ['accent amber green violet teal red', 'ground chrome raised', 4.5],
  ['onfill', 'accent accentbright amber red', 4.5],
  ['active complete queued urgent', 'ground chrome plot', 3],
  ['amber text strong muted', 'pendingwash attentionwash', 4.5],
  ['accent', 'onfill', 4.5],
  ['strong', 'plot', 4.5],
  ['disabled', 'chrome', 4.5],
] as const

function contrast(colors: Colors): void {
  const light = Object.fromEntries(Object.entries(colors).map(([k, v]) => [k, luminance(v)]))
  for (const [fore, back, minimum] of pairs) {
    for (const a of fore.split(' ')) for (const b of back.split(' ')) {
      check(Math.max(light[a], light[b]) / Math.min(light[a], light[b]) >= minimum)
    }
  }
}

function nameKey(name: string): string {
  return name.toLowerCase().replace(/ +/g, ' ')
}

function palette(registry: unknown, editorColors: unknown): Palette {
  const data = record(registry, ['themes', 'roles', 'page'])
  const themes = record(data.themes)
  const bases = Object.keys(themes)
  const roles = record(data.roles)
  const names = Object.keys(roles)
  const page = record(data.page)
  check(bases.length && names.length === 33 && Object.keys(page).length === 27)
  const reserved = new Set<string>()
  const builtins = new Map<string, Colors>()
  const pages = new Map<string, [string, Ink][]>()

  function role(key: unknown, suffix = ''): Ink {
    check(typeof key === 'string' && Object.hasOwn(roles, key))
    return colors => colors[key] + suffix
  }

  function pageInk(spec: unknown, base: string): Ink {
    if (typeof spec === 'string') return role(spec)
    const entry = record(spec)
    const selected = Object.hasOwn(entry, base) ? record(entry, bases)[base] : entry
    if (typeof selected === 'string') return role(selected)
    const { role: key, alpha } = record(selected, ['role', 'alpha'])
    check(typeof alpha === 'number' && alpha >= 0 && alpha <= 1)
    return role(key, Math.round(255 * alpha).toString(16).padStart(2, '0'))
  }

  for (const base of bases) {
    const { label } = record(themes[base])
    check(/^[a-z][a-z0-9]*$/.test(base) && typeof label === 'string')
    reserved.add(nameKey(label))
    if (base !== 'sinter') reserved.add(nameKey('Sinter ' + label))
    const colors = Object.fromEntries(names.map(key => [key, rgb(record(roles[key], bases)[base])]))
    contrast(colors)
    builtins.set(base, colors)
    pages.set(base, Object.entries(page).map(([key, spec]) => {
      check(/^--(?!(?:font|bold|type|space|vscode)\b)[a-z]+(?:-[a-z]+)*$/.test(key))
      return [key, pageInk(spec, base)]
    }))
  }

  const editor: [string, Ink][] = Object.entries(record(editorColors)).map(([key, spec]) => {
    check(/^[a-zA-Z][a-zA-Z0-9]*(?:\.[a-zA-Z][a-zA-Z0-9]*)*$/.test(key) && typeof spec === 'string')
    const token = '--vscode-' + key.replaceAll('.', '-')
    if (/^#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?$/.test(spec)) return [token, () => spec]
    const match = /^\{([a-z]+)\}([0-9a-fA-F]{2})?$/.exec(spec)
    check(match)
    return [token, role(match[1], match[2])]
  })
  check(editor.length)

  function checkedTheme(value: unknown, stored: boolean): Theme {
    const t = record(value, ['version', 'id', 'base', 'name', 'colors'])
    const { version, id, base, name } = t
    check(version === 1 && typeof id === 'string' && /^custom-[0-9a-f]{16}$/.test(id))
    check(typeof base === 'string' && builtins.has(base))
    check(typeof name === 'string' && /^[A-Za-z0-9](?:[A-Za-z0-9 -]{0,38}[A-Za-z0-9-])?$/.test(name))
    // Only older copies can predate these two names. Imports and edits always use validate.
    const legacy = stored && /^(sinter )?(light|dark) side$/.test(nameKey(name)) &&
      ['sinter', 'light', 'dark', 'orbit', 'sw'].includes(base)
    check(legacy || !reserved.has(nameKey(name)))
    const raw = record(t.colors, names)
    const colors = Object.fromEntries(names.map(k => [k, rgb(raw[k])]))
    contrast(colors)
    return { version, id, base, name, colors }
  }

  function validate(value: unknown): Theme { return checkedTheme(value, false) }

  function collection(value: unknown, stored = false): Theme[] {
    check(!types.isProxy(value) && Array.isArray(value) && Object.getPrototypeOf(value) === Array.prototype)
    check(value.length <= 32 && Reflect.ownKeys(value).length === value.length + 1)
    const rows = Array.from({ length: value.length }, (_, i) => checkedTheme(field(value, String(i)), stored))
    check(new Set(rows.map(t => t.id)).size === rows.length)
    check(new Set(rows.map(t => nameKey(t.name))).size === rows.length)
    return rows
  }

  // A new built-in must never mask a user's copy, image or active ID. Use an unambiguous display
  // name for an older copy and keep the stored spelling untouched until the user saves that copy.
  function restore(value: unknown) {
    const themes = collection(value, true)
    const used = new Set(themes.map(t => nameKey(t.name)))
    const originalNames = new Map<string, string>()
    for (const theme of themes) {
      if (!reserved.has(nameKey(theme.name))) continue
      originalNames.set(theme.id, theme.name)
      const stem = 'Personal ' + theme.name.replace(/ +/g, ' ')
      let label = stem
      for (let n = 2; used.has(nameKey(label)) || reserved.has(nameKey(label)); n++) label = stem + ' ' + n
      theme.name = label
      used.add(nameKey(label))
    }
    return { themes, originalNames }
  }

  function save(current: unknown, value: unknown): Theme[] {
    const rows = collection(current)
    const next = validate(value)
    const index = rows.findIndex(t => t.id === next.id)
    check(index >= 0 || rows.length < 32)
    check(!rows.some((t, i) => i !== index && nameKey(t.name) === nameKey(next.name)))
    rows[index < 0 ? rows.length : index] = next
    return rows
  }

  function resolve(value: unknown, target: 'page' | 'editor'): Colors {
    const { base, colors } = typeof value === 'string' ? { base: value, colors: builtins.get(value) } : validate(value)
    const map = target === 'editor' ? editor : pages.get(base)
    check(colors && map)
    return Object.fromEntries(map.map(([key, ink]) => [key, ink(colors)]))
  }

  return { validate, collection, restore, save, page: v => resolve(v, 'page'), editor: v => resolve(v, 'editor') }
}

export type { Theme, Palette }
export type ThemeColorsApi = { palette: typeof palette }
module.exports = { palette }
