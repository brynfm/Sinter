// Tests for lib.mts: ELECTRON_RUN_AS_NODE=1 "<VS Code>/Code.exe" --test mods/build/lib.test.mts (or node --test).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { stripTypeScriptTypes } from 'node:module'
import { pathToFileURL } from 'node:url'
import type * as TS from 'typescript'
import {
  HEADER, cacheDir, checkIntegrity, download, ensureCache, extractTgz, hashText, joinParts, manifestText, orphans,
  ownFolderDiagnostic, stripEmit, typeOnly, writeIfChanged, type LockPackage,
} from './lib.mts'

process.removeAllListeners('warning') // stripTypeScriptTypes is experimental: its warning is noise here

const strip = (code: string): string => stripTypeScriptTypes(code, { mode: 'strip' })
const integrityOf = (bytes: Uint8Array): string => `sha512-${createHash('sha512').update(bytes).digest('base64')}`
const tempDir = (): string => fs.mkdtempSync(path.join(os.tmpdir(), 'sinter-build-test-'))

test('stripEmit keeps every line and trims only what stripping left', () => {
  const source = "// c\nconst a: string = 'x'\nconst t = `k  \n  `\ntype T = { n: number }\n"
  const lines = stripEmit(source, 'a.ts', strip).split('\n')
  assert.equal(lines[0], HEADER('a.ts'))
  assert.equal(lines.length, source.split('\n').length + 1)
  assert.ok(!lines.join('\n').includes(': string'))
  assert.equal(lines[3], 'const t = `k  ')
  assert.equal(lines[2], "const a         = 'x'")
  assert.equal(lines[5], '')
})

test('joinParts: the parts in order in one strict IIFE, under one header naming them all', () => {
  const first = stripEmit('const a: number = 1\n', 'a.ts', strip)
  const second = stripEmit('const b = a + 1\n', 'b.ts', strip)
  const body = [...first.split('\n').slice(1), ...second.split('\n').slice(1)] // each part's lines, its header dropped
  const lines = joinParts([{ name: 'a.ts', text: first }, { name: 'b.ts', text: second }]).split('\n')
  assert.deepEqual(lines, [HEADER('a.ts, b.ts'), '(() => {', "'use strict'", ...body, '})()', ''])
  assert.ok(lines.includes('const b = a + 1') && !lines.join('\n').includes(': number'))
})

test('joinParts refuses a part whose first code line would continue the statement before it (no semicolons: ASI)', () => {
  const plain = stripEmit('// a\nconst a = 1\n', 'a.ts', strip)
  for (const line of ['(x)', '[x]', '`x`', '+x', '-x', '/x/.test(y)']) {
    const next = stripEmit(`// b\ntype T = number\n\n${line}\n`, 'b.ts', strip) // comments, types, blanks skipped
    assert.throws(() => joinParts([{ name: 'a.ts', text: plain }, { name: 'b.ts', text: next }]), /^Error: b.ts: /)
  }
  const first = stripEmit('(x)\n', 'b.ts', strip) // the first part follows 'use strict'
  assert.throws(() => joinParts([{ name: 'b.ts', text: first }]), /^Error: b.ts: /)
  const commented = stripEmit('/* c */\nlet c = 2\n', 'c.ts', strip)
  assert.doesNotThrow(() => joinParts([{ name: 'a.ts', text: plain }, { name: 'c.ts', text: commented }]))
})

test('hashText ignores CRLF', () => {
  assert.equal(hashText('a\r\nb'), hashText('a\nb'))
  assert.equal(hashText('a\nb'), createHash('sha256').update('a\nb', 'utf8').digest('hex'))
})

test('checkIntegrity takes only a matching sha512', () => {
  const bytes = Uint8Array.of(1, 2, 3)
  assert.equal(checkIntegrity(bytes, integrityOf(bytes)), true)
  assert.equal(checkIntegrity(Uint8Array.of(1, 2, 4), integrityOf(bytes)), false)
  assert.equal(checkIntegrity(bytes, `sha1-${createHash('sha1').update(bytes).digest('base64')}`), false)
})

test('cacheDir is keyed by the lock text', () => {
  assert.equal(cacheDir('/h', 'x'), path.join('/h', '.cache', 'sinter-build', hashText('x').slice(0, 12)))
})

test('extractTgz strips a non-package top folder', () => {
  const dir = tempDir()
  try {
    fs.mkdirSync(path.join(dir, 'node v20.19', 'ts4.8'), { recursive: true })
    fs.writeFileSync(path.join(dir, 'node v20.19', 'package.json'), '{}')
    fs.writeFileSync(path.join(dir, 'node v20.19', 'ts4.8', 'a.d.ts'), '')
    execFileSync('tar', ['-czf', 'pkg.tgz', 'node v20.19'], { cwd: dir })
    const into = path.join(dir, 'pkg')
    fs.mkdirSync(into)
    extractTgz(path.join(dir, 'pkg.tgz'), into)
    assert.ok(fs.existsSync(path.join(into, 'package.json')))
    assert.ok(fs.existsSync(path.join(into, 'ts4.8', 'a.d.ts')))
  } finally {
    fs.rmSync(dir, { recursive: true, force: true })
  }
})

const lockFor = (bytes: Uint8Array): LockPackage[] =>
  [{ name: '@types/x', version: '1.2.3', tarball: 'https://example.invalid/x-1.2.3.tgz', integrity: integrityOf(bytes) }]
const writePackageJson = (_tgz: string, into: string): void => {
  fs.writeFileSync(path.join(into, 'package.json'), JSON.stringify({ name: '@types/x', version: '1.2.3' }))
}

test('ensureCache refuses a tampered download and leaves nothing behind', async () => {
  const dir = tempDir()
  try {
    const lock = lockFor(Uint8Array.of(1))
    await assert.rejects(ensureCache(lock, dir, async () => Uint8Array.of(2), writePackageJson), /@types\/x/)
    assert.ok(!fs.existsSync(path.join(dir, 'node_modules', '@types', 'x')))
    assert.deepEqual(fs.readdirSync(dir).filter(name => name.startsWith('.tmp-')), [])
  } finally {
    fs.rmSync(dir, { recursive: true, force: true })
  }
})

test('ensureCache names the package when the download fails', async () => {
  const dir = tempDir()
  try {
    const failing = async (): Promise<Uint8Array> => { throw new Error('offline') }
    await assert.rejects(ensureCache(lockFor(Uint8Array.of(1)), dir, failing, writePackageJson), /@types\/x/)
    assert.ok(!fs.existsSync(path.join(dir, 'node_modules', '@types', 'x')))
    assert.deepEqual(fs.readdirSync(dir).filter(name => name.startsWith('.tmp-')), [])
  } finally {
    fs.rmSync(dir, { recursive: true, force: true })
  }
})

test('ensureCache fills a scoped package once', async () => {
  const dir = tempDir()
  try {
    const bytes = Uint8Array.of(7, 8, 9)
    let fetches = 0
    const fetcher = async (): Promise<Uint8Array> => { fetches += 1; return bytes }
    await ensureCache(lockFor(bytes), dir, fetcher, writePackageJson)
    assert.ok(fs.existsSync(path.join(dir, 'node_modules', '@types', 'x', 'package.json')))
    await ensureCache(lockFor(bytes), dir, fetcher, writePackageJson)
    assert.equal(fetches, 1)
    assert.deepEqual(fs.readdirSync(dir).filter(name => name.startsWith('.tmp-')), [])
  } finally {
    fs.rmSync(dir, { recursive: true, force: true })
  }
})

test('ownFolderDiagnostic exempts only module-syntax codes in pulled-in files', () => {
  assert.equal(ownFolderDiagnostic(1287, '/m/coordinator/hooks/board.ts', '/m/vscode-board'), false)
  assert.equal(ownFolderDiagnostic(1286, '/m/coordinator/hooks/board.ts', '/m/vscode-board'), false)
  assert.equal(ownFolderDiagnostic(1287, '/m/vscode-board/board.ts', '/m/vscode-board'), true)
  assert.equal(ownFolderDiagnostic(2322, '/m/coordinator/hooks/board.ts', '/m/vscode-board'), true)
  assert.equal(ownFolderDiagnostic(1287, '/m/vscode-board-other/x.ts', '/m/vscode-board'), false)
})

// The build's own TypeScript, from the cache a build fills: skipped on a machine that never ran one.
const cachedTypescript = path.join(cacheDir(os.homedir(), fs.readFileSync(new URL('./lock.json', import.meta.url), 'utf8')),
  'node_modules', 'typescript', 'lib', 'typescript.js')

test('typeOnly: a file of types only emits nothing; any runtime statement emits',
  { skip: fs.existsSync(cachedTypescript) ? false : 'no TypeScript cache: run mods/build/build.mts once' }, async () => {
    const ts = (await import(pathToFileURL(cachedTypescript).href) as { default: typeof TS }).default
    const file = (text: string): TS.SourceFile => ts.createSourceFile('x.ts', text, ts.ScriptTarget.ES2022)
    const types = "import type { A } from './a'\nexport type B = A\ninterface C { n: number }\n" +
      "declare const d: number\nexport type { B as E }\n"
    assert.equal(typeOnly(ts, file(types)), true)
    assert.equal(typeOnly(ts, file(`'use strict'\n${types}`)), false)
    assert.equal(typeOnly(ts, file(`${types}const x = 1\n`)), false)
    assert.equal(typeOnly(ts, file("import { A } from './a'\n")), false)
  })

test('ownFolderDiagnostic exempts a value import in a pulled-in file (TS1295)', () => {
  assert.equal(ownFolderDiagnostic(1295, '/m/coordinator/hooks/board.ts', '/m/vscode-board'), false)
  assert.equal(ownFolderDiagnostic(1295, '/m/vscode-board/board.ts', '/m/vscode-board'), true)
})

test('ensureCache clears temp folders a killed build left, never a running one', async () => {
  const dir = tempDir()
  try {
    const old = path.join(dir, '.tmp-old')
    const fresh = path.join(dir, '.tmp-fresh')
    fs.mkdirSync(old)
    fs.mkdirSync(fresh)
    const twoHoursAgo = (Date.now() - 2 * 60 * 60 * 1000) / 1000
    fs.utimesSync(old, twoHoursAgo, twoHoursAgo)
    await ensureCache([], dir, async () => Uint8Array.of(), writePackageJson)
    assert.ok(!fs.existsSync(old))
    assert.ok(fs.existsSync(fresh))
  } finally {
    fs.rmSync(dir, { recursive: true, force: true })
  }
})

test('manifestText orders outputs and inputs by code point, never by locale', () => {
  const text = manifestText([
    { output: 'b.js', sha256: '2', inputs: { 'b.ts': 'x', 'B.ts': 'y' } },
    { output: 'B.js', sha256: '1', inputs: {} },
    { output: 'a.js', sha256: '3', inputs: {} },
  ])
  const parsed = JSON.parse(text) as { outputs: Record<string, { inputs: Record<string, string> }> }
  assert.deepEqual(Object.keys(parsed.outputs), ['B.js', 'a.js', 'b.js'])
  assert.deepEqual(Object.keys(parsed.outputs['b.js']?.inputs ?? {}), ['B.ts', 'b.ts'])
  assert.ok(text.endsWith('}\n'))
})

test('orphans: outputs the last build wrote that this one does not', () => {
  assert.deepEqual(orphans(['a.js', 'b.js'], ['a.js']), ['b.js'])
  assert.deepEqual(orphans([], ['a.js']), [])
})

test('writeIfChanged writes whole through a temp file and leaves the same text alone', () => {
  const dir = tempDir()
  try {
    const file = path.join(dir, 'x.js')
    writeIfChanged(file, 'one')
    assert.equal(fs.readFileSync(file, 'utf8'), 'one')
    const longAgo = (Date.now() - 60 * 60 * 1000) / 1000
    fs.utimesSync(file, longAgo, longAgo)
    writeIfChanged(file, 'one')
    assert.equal(Math.round(fs.statSync(file).mtimeMs / 1000), Math.round(longAgo))
    writeIfChanged(file, 'two')
    assert.equal(fs.readFileSync(file, 'utf8'), 'two')
    assert.deepEqual(fs.readdirSync(dir), ['x.js'])
  } finally {
    fs.rmSync(dir, { recursive: true, force: true })
  }
})

test('download gives up on a registry that never answers', async () => {
  const never = (_url: string, init: { signal: AbortSignal }): Promise<Response> => new Promise((_resolve, reject) => {
    // A real fetch's socket keeps the event loop alive; AbortSignal.timeout's timer does not (Node unrefs it), so
    // without this the loop empties first and Node cancels the test (j48 Linux CI, Node 22).
    const socket = setTimeout(() => {}, 60_000)
    init.signal.addEventListener('abort', () => {
      clearTimeout(socket)
      reject(new Error('aborted'))
    })
  })
  await assert.rejects(download('https://example.invalid/x.tgz', never, 50))
})

test('download refuses a failed response', async () => {
  const notFound = async (): Promise<Response> => new Response('', { status: 404 })
  await assert.rejects(download('https://example.invalid/x.tgz', notFound, 1000), /HTTP 404/)
})
