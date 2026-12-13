// The studio edits visual data in the active project. It cannot choose files or invoke commands.
'use strict'
import type * as vs from 'vscode'
import type { Appearance, State, AppearanceApi } from './appearance'
const { cancelled }: AppearanceApi = require('./appearance.js')
type Host = typeof vs
type Render = (host: Host, web: vs.Webview, assets: vs.Uri, style: string) => string

// The studio preview and the host read the same two files that build the shipped themes.
function registry(assets: string) {
  const fs: typeof import('node:fs') = require('node:fs')
  const path: typeof import('node:path') = require('node:path')
  const read = (name: string) => JSON.parse(fs.readFileSync(path.join(assets, name), 'utf8'))
  const { themes, roles, page, type } = read('palette.json')
  const { colors } = read('theme-template.json')
  const preview = [
    'focusBorder', 'descriptionForeground', 'widget.border', 'textLink.foreground',
    'button.background', 'button.foreground', 'list.activeSelectionBackground', 'list.activeSelectionForeground',
    'sideBar.background', 'editor.background', 'editor.foreground',
  ]
  const editor = Object.fromEntries(preview.map(token => {
    const role = typeof colors[token] === 'string' && /^\{([a-z]+)\}$/.exec(colors[token])?.[1]
    if (!role || !Object.hasOwn(roles, role)) throw new Error('Invalid preview colour')
    return ['--vscode-' + token.replaceAll('.', '-'), role]
  }))
  return encodeURIComponent(JSON.stringify({ themes, roles, page, type, editor }))
}

function studio(host: Host, context: vs.ExtensionContext, service: Appearance, render: Render) {
  let panel: vs.WebviewPanel | undefined
  function dispose() {
    const previous = panel
    panel = undefined
    previous?.dispose()
  }
  function show() {
    const project = service.current()
    if (!project) {
      void host.window.showInformationMessage('Open a trusted local project with the installed Sinter workspace to use Theme Studio.')
      return
    }
    if (panel) return panel.reveal(host.ViewColumn.One)
    const assets = host.Uri.joinPath(context.extensionUri, 'resources', 'studio')
    const next = host.window.createWebviewPanel('sinter.studio', 'Sinter · Theme Studio', host.ViewColumn.One, {
      localResourceRoots: [assets], enableScripts: true, enableCommandUris: false, enableForms: false,
      retainContextWhenHidden: true,
    })
    panel = next
    let busy = false, ready = false, pending = false, sending = false
    let failure: 'cancel' | 'error' | undefined
    const current = () => panel === next ? service.current(project) : undefined
    function message(state: State) {
      const { themes, active, selected, revision } = state.view
      return { kind: 'state', themes, active, revision, follow: selected === null }
    }
    async function deliver() {
      if (sending || !ready || !pending || !next.visible || panel !== next) return
      const state = current()
      if (!state) return dispose()
      pending = false
      sending = true
      const outcome = failure
      let received = false
      try {
        received = await next.webview.postMessage(outcome ? { kind: outcome } : message(state))
        if (received && outcome && failure === outcome) { failure = undefined; pending = true }
      } catch { /* Retry on reveal. */ }
      finally {
        sending = false
        if (pending) void deliver()
        else if (!received) pending = true
      }
    }
    function publish() {
      pending = true
      void deliver()
    }
    async function receive(input: unknown) {
      if (panel !== next || busy) return
      const state = current()
      if (!state) return dispose()
      if (!input || typeof input !== 'object' || Array.isArray(input)) return
      const data = input as Record<string, unknown>
      if (data.kind === 'ready' && Object.keys(data).length === 1) {
        ready = true
        failure = undefined
        return publish()
      }
      if (!ready) return
      busy = true
      try {
        if (!['save', 'use', 'follow', 'remove'].some(k => k === data.kind)) throw new Error()
        await service.change(state, input)
        failure = undefined
      } catch (error) { failure = error === cancelled ? 'cancel' : 'error' }
      finally {
        busy = false
        publish()
      }
    }
    const changes = service.subscribe(() => { if (!busy) publish() })
    const editor = host.window.onDidChangeActiveColorTheme(() => { if (!busy) publish() })
    next.onDidDispose(() => {
      editor.dispose()
      changes.dispose()
      if (panel === next) panel = undefined
    })
    next.onDidChangeViewState(() => { void deliver() })
    next.webview.onDidReceiveMessage(input => { void receive(input) })
    try {
      const values = registry(assets.fsPath)
      next.webview.html = render(host, next.webview, assets, 'studio.css').replace('{{registry}}', () => values)
    } catch {
      dispose()
      void host.window.showWarningMessage('Theme Studio could not load its installed palette. Check the Sinter extension.')
    }
  }
  return { show, dispose }
}

export type StudioApi = { studio: typeof studio }
module.exports = { studio, registry }
