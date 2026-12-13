// The webview receives only concrete editor colours. No preference names, custom IDs or image data.
'use strict'
import type * as vs from 'vscode'
import type { Appearance } from './appearance'

type Render = (host: typeof vs, web: vs.Webview, assets: vs.Uri, style?: string) => string
type Colors = Record<string, string> | null

function rules(colors: Colors): string {
  if (!colors) return ''
  const pairs = Object.entries(colors)
  if (pairs.length > 512 || !pairs.every(([k, value]) => /^--vscode-[A-Za-z0-9-]+$/.test(k) &&
      /^#[0-9a-f]{6}([0-9a-f]{2})?$/i.test(value))) throw new Error('Invalid editor colours')
  return pairs.map(([k, value]) => k + ':' + value + '!important').join(';')
}

// This listener is the same for every panel. No user data enters executable text.
const receiver = `window.addEventListener('message', ({data}) => {
  if (data?.kind !== 'sinterPalette' || typeof data.rules !== 'string' || data.rules.length > 65536) return
  if (data.rules && !data.rules.split(';').every(v => /^--vscode-[A-Za-z0-9-]+:#[0-9a-f]{6}([0-9a-f]{2})?!important$/i.test(v))) return
  document.getElementById('sinterPalette').textContent = ':root{' + data.rules + '}'
})`

function decorate(html: string, colors: Colors) {
  const nonce = html.match(/script-src 'nonce-([a-f0-9]{48})'/)?.[1]
  if (!nonce || !html.includes(' style-src ') || !html.includes('</head>')) throw new Error('Missing panel nonce')
  const style = '<style id="sinterPalette" nonce="' + nonce + '">:root{' + rules(colors) + '}</style>'
  const script = '<script nonce="' + nonce + '">' + receiver + '</script>'
  return html.replace(' style-src ', " style-src 'nonce-" + nonce + "' ").replace('</head>', style + script + '</head>')
}

function surfaces(appearance: Appearance, render: Render) {
  const panels = new Set<WeakRef<vs.Webview>>()
  const paint: Render = (v, web, assets, style) => {
    const html = render(v, web, assets, style)
    const state = appearance.current()
    if (!state) return html
    panels.add(new WeakRef(web))
    return decorate(html, state.view.editor)
  }
  const refresh = () => {
    const state = appearance.current()
    const message = { kind: 'sinterPalette', rules: rules(state?.view.editor ?? null) }
    for (const ref of panels) {
      const panel = ref.deref()
      if (!panel) { panels.delete(ref); continue }
      try {
        void panel.postMessage(message).then(undefined, () => { panels.delete(ref) })
      } catch { panels.delete(ref) }
    }
  }
  return { paint, refresh, clear: () => panels.clear() }
}

export type SurfacesApi = { surfaces: typeof surfaces }
module.exports = { surfaces, decorate, rules }
