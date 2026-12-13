// Generated from machine.ts by mods/build/build.mts: edit the .ts and rebuild.
// Explicit foreground readings only. Nothing is kept after the panel closes.
'use strict'






function machine(v           , context                     , client         ,
    current                             , render        ) {
  let panel                             , active
  let identity
  function dispose() {
    active?.abort()
    panel?.dispose()
    panel = active = identity = undefined
  }

  function show(bound        , project        ) {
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
    let samples            = [], revision = 0
    const post = () => {
      if (valid()) void next.webview.postMessage({
        kind: 'machine', revision: ++revision, warming: false, samples,
      }).then(undefined, () => undefined)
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
      } finally {
        if (active === guard) active = undefined
      }
      post()
    }
    const handler = next.webview.onDidReceiveMessage((input         ) => {
      if (!valid() || active || !input || typeof input !== 'object' || Array.isArray(input)) return
      const msg = input
      const count = Object.keys(msg).length
      if (msg.kind === 'ready' && count === 1) return revision ? post() : void refresh()
      if (msg.kind !== 'refresh' || count !== 2 || !revision) return
      // VS Code can drop a post to a hidden webview. Redeliver the cached
      // reading on its next click rather than leaving Refresh out of sync.
      if (msg.revision !== revision) {
        if (typeof msg.revision === 'number' && Number.isSafeInteger(msg.revision) &&
            msg.revision > 0 && msg.revision < revision) post()
        return
      }
      void refresh()
    })
    next.onDidDispose(() => {
      handler.dispose()
      samples = []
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


module.exports = { machine }
