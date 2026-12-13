// Allow only project-local setup preferences and a fixed, user-opened documentation list.
'use strict'

import type * as vs from 'vscode'
import type { Runtime, RuntimeApi, Folder, Service, Tool, Connections, Change } from './workspaceRuntime'
const path: typeof import('node:path') = require('node:path')
const { services, tools }: RuntimeApi = require('./workspaceRuntime.js')
type Render = (host: typeof vs, web: vs.Webview, assets: vs.Uri, style: string) => string

const github = 'https://github.com/github/github-mcp-server/blob/main/docs/remote-server.md'
const drive = 'https://developers.google.com/workspace/drive/api/guides/configure-mcp-server'
const plugins = 'https://learn.chatgpt.com/docs/plugins'
const guides: Record<Service, Record<Tool, string>> = {
  github: {
    codex: plugins, agy: github, pi: github,
    claude: 'https://github.com/github/github-mcp-server/blob/main/docs/installation-guides/install-claude.md',
  },
  drive: { codex: plugins, agy: drive, pi: drive, claude: drive },
  custom: {
    codex: 'https://developers.openai.com/codex/mcp/', agy: 'https://antigravity.google/docs/mcp/?tab=cli',
    pi: 'https://docs.pi.dev/latest/mcp', claude: 'https://code.claude.com/docs/en/mcp',
  },
}

function connections(v: typeof vs, context: vs.ExtensionContext, client: Runtime,
    current: (folder: Folder) => boolean, render: Render) {
  let panel: vs.WebviewPanel | undefined, active: AbortController | undefined
  let identity: string | undefined, revision = 0, unavailable = false
  function dispose() {
    active?.abort()
    panel?.dispose()
    panel = active = identity = undefined
  }

  function show(bound: Folder, project: string) {
    if (!current(bound)) return
    if (panel && identity === project && !unavailable) return panel.reveal(v.ViewColumn.One)
    dispose()
    unavailable = false
    const assets = v.Uri.joinPath(context.extensionUri, 'resources', 'connections')
    const next = v.window.createWebviewPanel('sinter.connections', 'Sinter · Connections', v.ViewColumn.One, {
      enableScripts: true, enableForms: false, enableCommandUris: false, localResourceRoots: [assets],
      retainContextWhenHidden: true,
    })
    panel = next
    identity = project
    const valid = () => panel === next && current(bound) && identity === project
    let latest: Connections | undefined
    const post = () => {
      if (!valid()) return
      void next.webview.postMessage({
        kind: 'connections', revision: ++revision, project: path.basename(bound.root),
        selected: latest?.service, entries: latest?.entries,
      }).then(undefined, () => undefined)
    }
    async function load(service: Service, change?: Change) {
      if (!valid() || active) return
      const guard = new AbortController()
      active = guard
      try {
        const data = await client.connections(bound, guard.signal, project, service, change)
        if (!valid() || active !== guard) return
        latest = data
        post()
      } catch {
        if (!valid() || active !== guard) return
        latest = undefined
        unavailable = true
        // A lost acknowledgement must never cause another write.
        void v.window.showWarningMessage(change
          ? 'Setup list update could not be confirmed. Reopen Connections to check the current list.'
          : 'Cannot load this project’s setup list. Reopen Connections to retry.')
        post()
      } finally {
        if (active === guard) active = undefined
      }
    }

    const handler = next.webview.onDidReceiveMessage((input: unknown) => {
      if (!valid() || active || !input || typeof input !== 'object' || Array.isArray(input)) return
      const msg = input as Record<string, unknown>
      const count = Object.keys(msg).length
      if (msg.kind === 'ready' && count === 1) return void load(latest?.service ?? 'github')
      if (!latest) return
      if (msg.revision !== revision) return post()
      if (msg.kind === 'refresh' && count === 2) return void load(latest.service)
      if (count !== 3) return
      if (msg.kind === 'select' && services.includes(msg.service as Service)) return void load(msg.service as Service)
      const tool = msg.tool as Tool
      if (!tools.includes(tool)) return
      if (msg.kind === 'toggle') return void load(latest.service, { tool, etag: latest.etag })
      if (msg.kind === 'guide') {
        const failed = () => { if (valid()) void v.window.showWarningMessage('Could not open the official guide.') }
        void v.env.openExternal(v.Uri.parse(guides[latest.service][tool])).then(ok => { if (!ok) failed() }, failed)
      }
    })
    next.onDidDispose(() => {
      handler.dispose()
      if (panel === next) {
        active?.abort()
        panel = active = identity = undefined
      }
    })
    try {
      next.webview.html = render(v, next.webview, assets, 'connections.css')
    } catch (error) {
      next.dispose()
      throw error
    }
  }
  return { show, dispose }
}

export type ConnectionsApi = { connections: typeof connections }
module.exports = { connections }
