// The user picks images in a native dialog. Only a bounded raster and its
// basename enter the gallery. Webview messages cannot select or read files.
'use strict'

import type * as vs from 'vscode'
import type { Folder } from './workspaceRuntime'
const fs: typeof import('node:fs') = require('node:fs')
const path: typeof import('node:path') = require('node:path')
const limit = 16 * 1024 * 1024
type Image = { label: string; src: string }
type Render = (host: typeof vs, web: vs.Webview, assets: vs.Uri, style: string) => string

function check(valid: unknown): asserts valid {
  if (!valid) throw new Error('Unsupported image')
}

function dimensions(width: number, height: number): void {
  check(width > 0 && height > 0 && width <= 16384 && height <= 16384 && width * height <= 32_000_000)
}

// Preflight dimensions before giving the image to Chromium. The browser
// still decodes the raster and handles corruption. Ignore misleading suffixes.
function mime(data: Buffer, extension: string): string {
  if (extension === '.png') {
    check(data.length >= 45 && data.subarray(0, 8).equals(Buffer.from('89504e470d0a1a0a', 'hex')))
    check(data.readUInt32BE(8) === 13 && data.readUInt32BE(12) === 0x49484452)
    dimensions(data.readUInt32BE(16), data.readUInt32BE(20))
    let pixels = false
    for (let i = 8, steps = 0; i + 12 <= data.length && steps < 65536; steps++) {
      const size = data.readUInt32BE(i), kind = data.readUInt32BE(i + 4)
      i += 12 + size
      check(i <= data.length && kind !== 0x6163544c) // exclude animated PNG
      if (kind === 0x49444154) pixels = true
      if (kind === 0x49454e44) {
        check(size === 0 && i === data.length && pixels)
        return 'image/png'
      }
    }
  } else {
    check(['.jpeg', '.jpg'].includes(extension) && data.length >= 12 && data.readUInt16BE(0) === 0xffd8)
    let frame = false
    for (let i = 2, steps = 0; i + 4 <= data.length && steps < 65536; steps++) {
      check(data[i] === 0xff)
      while (data[i] === 0xff) i++
      const kind = data[i++], size = data.readUInt16BE(i)
      check(size >= 2 && i + size <= data.length)
      if ([0xc0, 0xc1, 0xc2].includes(kind)) {
        check(!frame && size >= 8)
        dimensions(data.readUInt16BE(i + 5), data.readUInt16BE(i + 3))
        frame = true
      }
      if (kind === 0xda) {
        check(frame)
        return 'image/jpeg'
      }
      i += size
    }
  }
  throw new Error('Incomplete image')
}

function fingerprint(st: import('node:fs').BigIntStats): string {
  check(st.isFile() && st.ino > 0n && st.nlink === 1n && st.size > 0n && st.size <= BigInt(limit))
  return [st.dev, st.ino, st.birthtimeNs, st.mtimeNs, st.size].join(':')
}

function verify(root: string, file: string): string {
  check(path.isAbsolute(file) && file === path.normalize(file))
  const relative = path.relative(root, file)
  check(relative && !path.isAbsolute(relative) && /\.(png|jpg|jpeg)$/i.test(relative))
  const parts = relative.split(path.sep)
  check(parts.length <= 64 && parts.every(p => p && !p.startsWith('.') && !/[. ]$|[:\p{C}\p{Zl}\p{Zp}]/u.test(p)))
  let folder = root
  for (const part of parts.slice(0, -1)) {
    folder = path.join(folder, part)
    check(fs.lstatSync(folder).isDirectory())
  }
  check(path.relative(fs.realpathSync.native(file), file) === '')
  return fingerprint(fs.lstatSync(file, { bigint: true }))
}

async function images(root: string, files: vs.Uri[]): Promise<Image[]> {
  check(files.length === 1 || files.length === 2)
  const seen = new Set<string>(), result: Image[] = []
  const pins = files.map(uri => {
    check(uri.scheme === 'file' && !uri.authority && !uri.query && !uri.fragment)
    const file = uri.fsPath, expected = verify(root, file)
    check(!seen.has(expected))
    seen.add(expected)
    return { file, expected }
  })
  for (const { file, expected } of pins) {
    const handle = await fs.promises.open(file, 'r')
    try {
      const before = await handle.stat({ bigint: true })
      check(fingerprint(before) === expected)
      const bytes = Buffer.alloc(Number(before.size))
      let offset = 0
      while (offset < bytes.length) {
        const { bytesRead } = await handle.read(bytes, offset, bytes.length - offset, offset)
        check(bytesRead > 0)
        offset += bytesRead
      }
      check(fingerprint(await handle.stat({ bigint: true })) === expected && verify(root, file) === expected)
      const type = mime(bytes, path.extname(file).toLowerCase())
      result.push({ label: path.basename(file), src: 'data:' + type + ';base64,' + bytes.toString('base64') })
    } finally { await handle.close() }
  }
  // Both selections must still describe the same comparison after the last read.
  for (const { file, expected } of pins) check(verify(root, file) === expected)
  return result
}

function gallery(v: typeof vs, context: vs.ExtensionContext, current: (folder: Folder) => boolean, render: Render) {
  let panel: vs.WebviewPanel | undefined, selection: Image[] = []
  let selecting = false, ready = false, generation = 0
  const deliver = (target: vs.WebviewPanel) => {
    if (panel === target && ready) {
      void target.webview.postMessage({ kind: 'images', images: selection }).then(undefined, () => undefined)
    }
  }
  function dispose(): void {
    generation++
    ready = false
    selection = []
    panel?.dispose()
    panel = undefined
  }
  async function show(binding: Folder): Promise<void> {
    if (selecting || !current(binding)) return
    const id = generation, valid = () => generation === id && current(binding)
    selecting = true
    try {
      const paths = await v.window.showOpenDialog({
        title: 'Choose one image or two to compare in this project',
        openLabel: 'View in Sinter', canSelectMany: true, canSelectFiles: true, canSelectFolders: false,
        filters: { Images: ['png', 'jpg', 'jpeg'] }, defaultUri: binding.folder.uri,
      })
      if (!paths?.length || !valid()) return
      const result = await images(binding.root, paths)
      if (!valid()) return
      if (!panel) {
        const assets = v.Uri.joinPath(context.extensionUri, 'resources', 'gallery')
        const next = v.window.createWebviewPanel('sinter.gallery', 'Sinter · Images', v.ViewColumn.One, {
          enableScripts: true, enableCommandUris: false, enableForms: false, localResourceRoots: [assets],
          retainContextWhenHidden: true,
        })
        panel = next
        const received = next.webview.onDidReceiveMessage((msg: unknown) => {
          if (ready || next !== panel || !current(binding) || !msg || typeof msg !== 'object' ||
              (msg as { kind?: unknown }).kind !== 'ready') return
          ready = true
          deliver(next)
        })
        next.onDidDispose(() => {
          received.dispose()
          if (panel === next) {
            generation++
            ready = false
            selection = []
            panel = undefined
          }
        })
        selection = result
        try { next.webview.html = render(v, next.webview, assets, 'gallery.css') }
        catch (error) { next.dispose(); throw error }
      } else {
        selection = result
        panel.reveal(v.ViewColumn.One)
        deliver(panel)
      }
    } catch {
      if (valid()) void v.window.showWarningMessage(
        'Choose one or two local PNG or JPEG images in this project. Each can be up to 16 MiB and 32 megapixels. Links and hidden folders are excluded.')
    } finally { selecting = false }
  }
  return { show, dispose }
}

export type GalleryApi = { gallery: typeof gallery }
module.exports = { images, gallery, mime }
