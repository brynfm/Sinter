// The build's pure parts and its cache (spec docs/2026-10-17-side-bar-typescript-design.md D2, D3, D7).
import { createHash } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import type * as TS from 'typescript'

export type LockPackage = { name: string; version: string; tarball: string; integrity: string }

// ESM syntax in a CommonJS file under verbatimModuleSyntax: TS1286/1287 (export), TS1295 (value import). Exempt in
// pulled-in files only (coordinator/hooks/*.ts are ESM-shaped for the plugin engine); own files keep the guard.
const MODULE_SYNTAX_CODES = new Set([1286, 1287, 1295])
const STALE_TEMP_MS = 60 * 60 * 1000 // a cache temp folder this old was left by a killed build, not a running one
const DOWNLOAD_MS = 60_000

export const HEADER = (sourceName: string): string =>
  `// Generated from ${sourceName} by mods/build/build.mts: edit the .ts and rebuild.`

// sha256 hex of the text with CRLF as LF: a CRLF checkout hashes the same as the committed LF text.
export const hashText = (text: string): string =>
  createHash('sha256').update(text.replace(/\r\n/g, '\n'), 'utf8').digest('hex')

// Output = the stripped source line for line, under the header. Stripping blanks type text to spaces; only the
// trailing spaces it left go, so whitespace the source itself ends a line with (a template literal's) stays.
export const stripEmit = (source: string, sourceName: string, strip: (code: string) => string): string => {
  const text = source.replace(/\r\n/g, '\n')
  const sourceLines = text.split('\n')
  const strippedLines = strip(text).split('\n')
  if (strippedLines.length !== sourceLines.length) throw new Error(`${sourceName}: stripping changed the line count`)
  const lines = strippedLines.map((line, i) => {
    const sourceLine = sourceLines[i] ?? ''
    return line.trimEnd() + sourceLine.slice(sourceLine.trimEnd().length)
  })
  return [HEADER(sourceName), ...lines].join('\n')
}

// One classic script from a page's parts (stripEmit outputs, in run order): index.html and every copy list keep one
// file. Each part's lines, its header dropped, inside one strict IIFE: the parts share one scope, as the type check's
// global script files do, and the page's own globals stay untouched.
// No semicolons in house style: a part whose first code line starts with one of CONTINUES would run on from the line
// before it ('use strict' or the previous part) into one statement. TS parses each part alone, so it never sees that.
const CONTINUES = ['(', '[', '`', '+', '-', '/']
export const joinParts = (parts: { name: string; text: string }[]): string => {
  for (const part of parts) {
    const first = part.text.split('\n').slice(1).map(line => line.trim())
      .find(line => line !== '' && !line.startsWith('//') && !line.startsWith('/*') && !line.startsWith('*'))
    if (first && CONTINUES.includes(first[0]))
      throw new Error(`${part.name}: its first code line starts with ${first[0]}: it would continue the statement before it`)
  }
  return [HEADER(parts.map(part => part.name).join(', ')), '(() => {', "'use strict'",
    ...parts.flatMap(part => part.text.split('\n').slice(1)), '})()', ''].join('\n')
}

export const checkIntegrity = (bytes: Uint8Array, integrity: string): boolean => {
  if (!integrity.startsWith('sha512-')) return false
  return createHash('sha512').update(bytes).digest('base64') === integrity.slice('sha512-'.length)
}

export const cacheDir = (home: string, lockText: string): string =>
  path.join(home, '.cache', 'sinter-build', hashText(lockText).slice(0, 12))

// npm tarballs hold one top folder whose name varies (`package`, `node v20.19`, `vscode`): drop it. Run from the
// tarball's folder with relative names, so no drive-letter path reaches GNU tar (it reads `C:` as a host).
export const extractTgz = (tgz: string, into: string): void => {
  const folder = path.dirname(tgz)
  const target = path.relative(folder, into).split(path.sep).join('/')
  execFileSync('tar', ['-xzf', path.basename(tgz), '--strip-components=1', '-C', target], { cwd: folder, stdio: 'pipe' })
}

const packageFolder = (dir: string, name: string): string => path.join(dir, 'node_modules', ...name.split('/'))

const hasVersion = (folder: string, version: string): boolean => {
  try {
    const manifest: unknown = JSON.parse(fs.readFileSync(path.join(folder, 'package.json'), 'utf8'))
    return typeof manifest === 'object' && manifest !== null && 'version' in manifest && manifest.version === version
  } catch {
    return false
  }
}

// Each locked package not yet in `dir`: download, check its sha512, extract, rename into place. A temp folder per
// package, removed whatever happens; a rename lost to another build of the same lock is fine if that one is whole.
export const ensureCache = async (
  lock: LockPackage[],
  dir: string,
  fetcher: (url: string) => Promise<Uint8Array>,
  extract: (tgz: string, into: string) => void,
): Promise<void> => {
  if (fs.existsSync(dir))
    for (const name of fs.readdirSync(dir).filter(entry => entry.startsWith('.tmp-'))) {
      const folder = path.join(dir, name)
      if (Date.now() - fs.statSync(folder).mtimeMs > STALE_TEMP_MS) fs.rmSync(folder, { recursive: true, force: true })
    }
  for (const pkg of lock) {
    const target = packageFolder(dir, pkg.name)
    if (hasVersion(target, pkg.version)) continue
    fs.mkdirSync(dir, { recursive: true })
    const temp = fs.mkdtempSync(path.join(dir, '.tmp-'))
    try {
      const bytes = await fetcher(pkg.tarball)
      if (!checkIntegrity(bytes, pkg.integrity)) throw new Error(`integrity mismatch for ${pkg.tarball}`)
      const tgz = path.join(temp, 'pkg.tgz')
      fs.writeFileSync(tgz, bytes)
      const unpacked = path.join(temp, 'pkg')
      fs.mkdirSync(unpacked)
      extract(tgz, unpacked)
      fs.mkdirSync(path.dirname(target), { recursive: true })
      try {
        fs.renameSync(unpacked, target)
      } catch (error) {
        if (!hasVersion(target, pkg.version)) throw error
      }
    } catch (error) {
      throw new Error(`${pkg.name}@${pkg.version}: ${error instanceof Error ? error.message : String(error)}`)
    } finally {
      fs.rmSync(temp, { recursive: true, force: true })
    }
  }
}

export const ownFolderDiagnostic = (code: number, file: string, programFolder: string): boolean => {
  if (!MODULE_SYNTAX_CODES.has(code)) return true
  const relative = path.relative(path.resolve(programFolder), path.resolve(file))
  return relative !== '' && !relative.startsWith('..') && !path.isAbsolute(relative)
}

// A root file that holds only types (interfaces, aliases, type imports and exports, declarations) emits nothing.
export const typeOnly = (ts: typeof TS, file: TS.SourceFile): boolean =>
  file.statements.every(statement =>
    ts.isInterfaceDeclaration(statement) || ts.isTypeAliasDeclaration(statement) ||
    (ts.isExportDeclaration(statement) && statement.isTypeOnly) || // `export type { }`
    (ts.isImportDeclaration(statement) && statement.importClause !== undefined && // `import type`: flag on the clause
      ts.isTypeOnlyImportOrExportDeclaration(statement.importClause)) ||
    (ts.canHaveModifiers(statement) &&
      (ts.getModifiers(statement) ?? []).some(modifier => modifier.kind === ts.SyntaxKind.DeclareKeyword)))

// A tarball from the registry; a registry that never answers fails after `timeoutMs`, never hangs the build.
export const download = async (
  url: string,
  fetchImpl: (url: string, init: { signal: AbortSignal }) => Promise<Response> = fetch,
  timeoutMs = DOWNLOAD_MS,
): Promise<Uint8Array> => {
  const response = await fetchImpl(url, { signal: AbortSignal.timeout(timeoutMs) })
  if (!response.ok) throw new Error(`HTTP ${response.status} for ${url}`)
  return new Uint8Array(await response.arrayBuffer())
}

export type ManifestEntry = { output: string; sha256: string; inputs: Record<string, string> }

// built.json: outputs and their inputs by code point (`<`), so every machine writes the same bytes.
export const manifestText = (entries: ManifestEntry[]): string => {
  const byCodePoint = (a: string, b: string): number => (a < b ? -1 : a > b ? 1 : 0)
  const outputs: Record<string, { sha256: string; inputs: Record<string, string> }> = {}
  for (const entry of [...entries].sort((a, b) => byCodePoint(a.output, b.output))) {
    const inputs: Record<string, string> = {}
    for (const name of Object.keys(entry.inputs).sort(byCodePoint)) inputs[name] = entry.inputs[name] ?? ''
    outputs[entry.output] = { sha256: entry.sha256, inputs }
  }
  return `${JSON.stringify({ outputs }, null, 2)}\n`
}

// Outputs the last build wrote that this one does not: their source was deleted or renamed.
export const orphans = (previous: string[], current: string[]): string[] => previous.filter(name => !current.includes(name))

// Written whole (a temp file renamed over it), and only when the text changed, so an unchanged output keeps its time.
export const writeIfChanged = (file: string, text: string): void => {
  let old: string | null = null
  try {
    old = fs.readFileSync(file, 'utf8')
  } catch {
    // Not written yet.
  }
  if (old === text) return
  const temp = `${file}.${process.pid}.tmp`
  fs.writeFileSync(temp, text)
  fs.renameSync(temp, file)
}
