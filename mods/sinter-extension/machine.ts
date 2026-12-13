// One reading by default. An explicit watch stops on hide and never runs after close.
'use strict'

import type * as vs from 'vscode'
import type { Runtime, Folder, Reading, Capacity } from './workspaceRuntime'

type Render = (host: typeof vs, web: vs.Webview, assets: vs.Uri, style: string) => string

function machine(v: typeof vs, context: vs.ExtensionContext, client: Runtime,
    current: (folder: Folder) => boolean, render: Render) {
  let panel: vs.WebviewPanel | undefined, active: AbortController | undefined
  let identity: string | undefined
  function dispose() {
    active?.abort()
    panel?.dispose()
    panel = active = identity = undefined
  }

  function show(bound: Folder, project: string) {
    if (!current(bound) || v.env.remoteName !== undefined) return
    if (panel && identity === project) return panel.reveal(v.ViewColumn.One)
    dispose()
    const assets = v.Uri.joinPath(context.extensionUri, 'resources', 'machine')
    const next = v.window.createWebviewPanel('sinter.machine', 'Sinter · Machine', v.ViewColumn.One, {
      enableScripts: true, enableForms: false, enableCommandUris: false, localResourceRoots: [assets],
      retainContextWhenHidden: true,
    })
    panel = next
    identity = project
    const valid = () => {
      if (panel !== next) return false
      if (current(bound) && identity === project && v.env.remoteName === undefined) return true
      dispose()
      return false
    }
    let samples: Reading[] = [], revision = 0
    let capacity: Capacity | null | undefined
    let inspecting = false
    let watch: { start: number; remaining: number; timer?: ReturnType<typeof setTimeout> } | undefined
    function stop() {
      if (!watch) return
      if (watch.timer) clearTimeout(watch.timer)
      watch = undefined
      active?.abort()
      active = undefined
    }
    const post = () => {
      if (!valid()) return
      const run = watch
      const lost = () => {
        if (panel === next && run && watch === run) stop()
      }
      // A lost update must not leave a timer running behind a stale view.
      try {
        void next.webview.postMessage({
          kind: 'machine', revision: ++revision, warming: false, samples,
          ...(run ? { remaining: run.remaining } : {}),
          ...(capacity !== undefined ? { capacity } : {}),
        }).then(ok => { if (!ok) lost() }, lost)
      } catch {
        lost()
      }
    }
    // Serialize readings. Never fill a missed interval or let a delayed timer restart sampling.
    function schedule() {
      const run = watch
      if (!run) return
      const elapsed = Date.now() - run.start
      if (!next.visible || elapsed < 0 || elapsed >= 600_000 || !run.remaining) {
        stop()
        return
      }
      run.timer = setTimeout(() => {
        if (watch !== run || !valid()) return
        const age = Date.now() - run.start
        if (!next.visible || age < elapsed || age >= 600_000 || active) {
          stop()
          post()
          return
        }
        run.remaining--
        void refresh()
      }, Math.min(15_000, 600_000 - elapsed))
    }
    async function refresh() {
      const guard = new AbortController()
      active = guard
      try {
        const row = await client.machine(bound, guard.signal, project)
        if (active !== guard || !valid()) return
        // Two reads may share a second. A clock reset invalidates later samples.
        samples = [...samples.filter(s => s.t < row.t).slice(-59), row]
      } catch {
        if (active !== guard || !valid()) return
        samples = []
        stop()
      } finally {
        if (active === guard) active = undefined
      }
      schedule()
      post()
    }
    async function inspect() {
      const guard = new AbortController()
      active = guard
      inspecting = true
      try {
        const result = await client.capacity(bound, guard.signal, project)
        if (active !== guard || !valid()) return
        capacity = result
      } catch {
        if (active !== guard || !valid()) return
        capacity = null
      } finally {
        if (active === guard) {
          active = undefined
          inspecting = false
        }
      }
      post()
    }
    let hidden = !next.visible
    const visibility = next.onDidChangeViewState(() => {
      if (panel !== next) return
      if (next.visible) {
        // A message sent while hidden may be lost. Restore controls without a new reading.
        const returning = hidden
        hidden = false
        if (returning && revision && !active) post()
        return
      }
      hidden = true
      if (!watch && !inspecting) return
      if (inspecting) {
        active?.abort()
        active = undefined
        inspecting = false
      }
      stop()
      post()
    })
    const handler = next.webview.onDidReceiveMessage((input: unknown) => {
      if (!valid() || !input || typeof input !== 'object' || Array.isArray(input)) return
      const msg = input as Record<string, unknown>
      const count = Object.keys(msg).length
      if (msg.kind === 'stop' && count === 2 && typeof msg.revision === 'number' &&
          Number.isSafeInteger(msg.revision) && msg.revision > 0 && msg.revision <= revision) {
        stop()
        post()
        return
      }
      if (active) return
      if (msg.kind === 'ready' && count === 1) return revision ? post() : void refresh()
      if ((msg.kind !== 'refresh' && msg.kind !== 'watch' && msg.kind !== 'capacity') || count !== 2 || !revision) return
      // VS Code can drop a post to a hidden webview. Redeliver the cached
      // reading on its next click rather than leaving Refresh out of sync.
      if (msg.revision !== revision) {
        if (typeof msg.revision === 'number' && Number.isSafeInteger(msg.revision) &&
            msg.revision > 0 && msg.revision < revision) post()
        return
      }
      if (watch) return post()
      if (msg.kind === 'capacity') {
        if (next.visible) void inspect()
        return
      }
      if (msg.kind === 'watch') {
        if (!next.visible || !samples.length) return
        watch = { start: Date.now(), remaining: 40 }
        schedule()
        post()
        return
      }
      void refresh()
    })
    next.onDidDispose(() => {
      if (panel === next) stop()
      else if (watch?.timer) clearTimeout(watch.timer)
      visibility.dispose()
      handler.dispose()
      samples = []
      capacity = undefined
      if (panel === next) {
        active?.abort()
        panel = active = identity = undefined
      }
    })
    try {
      next.webview.html = render(v, next.webview, assets, 'machine.css')
    } catch (error) {
      next.dispose()
      throw error
    }
  }
  return { show, dispose }
}

export type MachineApi = { machine: typeof machine }
module.exports = { machine }
