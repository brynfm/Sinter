// build.mts end to end on a small tree in a temp folder: the own-folder filter, the any scan, the arguments, the
// orphans, on this system's paths. Uses the cache a build filled; skipped without it. Run as lib.test.mts is.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { cacheDir } from './lib.mts'

const BUILD = path.dirname(fileURLToPath(import.meta.url))
const MODS = path.dirname(BUILD)
const lockText = fs.readFileSync(path.join(BUILD, 'lock.json'), 'utf8')
const cached = fs.existsSync(path.join(cacheDir(os.homedir(), lockText), 'node_modules', 'typescript', 'lib', 'typescript.js'))
const skip = cached ? false : 'no TypeScript cache: run mods/build/build.mts once'

const CLEAN = "import type { B } from '../coordinator/hooks/board'\nexport type X = B\nconst x: number = 1\nmodule.exports = { x }\n"
const HOOKS = 'export const value = 1\nexport type B = string\n'

// The build, the side bar's real tsconfig and `files` (relative path -> text) in a fresh temp folder.
const tree = (files: Record<string, string>): string => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'sinter-build-tree-'))
  fs.mkdirSync(path.join(root, 'build'))
  for (const name of ['build.mts', 'lib.mts', 'lock.json']) fs.copyFileSync(path.join(BUILD, name), path.join(root, 'build', name))
  fs.mkdirSync(path.join(root, 'sinter-extension'))
  fs.copyFileSync(path.join(MODS, 'sinter-extension', 'tsconfig.json'), path.join(root, 'sinter-extension', 'tsconfig.json'))
  for (const [name, text] of Object.entries(files)) {
    fs.mkdirSync(path.dirname(path.join(root, name)), { recursive: true })
    fs.writeFileSync(path.join(root, name), text)
  }
  return root
}
const run = (root: string, ...args: string[]): { status: number | null; out: string } => {
  const result = spawnSync(process.execPath, [path.join(root, 'build', 'build.mts'), ...args], { encoding: 'utf8', env: process.env })
  return { status: result.status, out: `${result.stdout}${result.stderr}` }
}
const inTree = (files: Record<string, string>, check: (root: string) => void): void => {
  const root = tree(files)
  try {
    check(root)
  } finally {
    fs.rmSync(root, { recursive: true, force: true })
  }
}

test('a clean tree checks clean', { skip }, () => {
  inTree({ 'sinter-extension/x.ts': CLEAN, 'coordinator/hooks/board.ts': HOOKS }, root => {
    const { status, out } = run(root, '--check')
    assert.equal(status, 0, out)
  })
})

test('a pulled-in file may import and export values; it imports with .ts as the hooks do', { skip }, () => {
  inTree({
    'sinter-extension/x.ts': CLEAN,
    'coordinator/hooks/board.ts': "import { j } from './jobs.ts'\nexport const value = j\nexport type B = string\n",
    'coordinator/hooks/jobs.ts': 'export const j = 1\n',
  }, root => {
    const { status, out } = run(root, '--check')
    assert.equal(status, 0, out)
  })
})

test('an own file exporting a value fails, and nothing is written', { skip }, () => {
  inTree({ 'sinter-extension/x.ts': `${CLEAN}export const y = 2\n`, 'coordinator/hooks/board.ts': HOOKS }, root => {
    const { status, out } = run(root)
    assert.equal(status, 1)
    assert.match(out, /sinter-extension\/x\.ts:\d+:\d+ TS1287/)
    assert.ok(!fs.existsSync(path.join(root, 'sinter-extension', 'x.js')))
    assert.ok(!fs.existsSync(path.join(root, 'build', 'built.json')))
  })
})

test('an any in an own file fails, named by file and line', { skip }, () => {
  inTree({ 'sinter-extension/x.ts': `${CLEAN}const z: any = 1\nmodule.exports.z = z\n`, 'coordinator/hooks/board.ts': HOOKS }, root => {
    const { status, out } = run(root, '--check')
    assert.equal(status, 1)
    assert.match(out, /no any: sinter-extension\/x\.ts:5/)
  })
})

test('an unknown argument is refused, never taken as a full build', { skip }, () => {
  inTree({ 'sinter-extension/x.ts': CLEAN, 'coordinator/hooks/board.ts': HOOKS }, root => {
    const { status, out } = run(root, '--chekc')
    assert.equal(status, 1)
    assert.match(out, /unknown argument: --chekc/)
    assert.ok(!fs.existsSync(path.join(root, 'sinter-extension', 'x.js')))
  })
})

test('a renamed source leaves no orphan output', { skip }, () => {
  inTree({ 'sinter-extension/x.ts': CLEAN, 'coordinator/hooks/board.ts': HOOKS }, root => {
    assert.equal(run(root).status, 0)
    assert.ok(fs.existsSync(path.join(root, 'sinter-extension', 'x.js')))
    fs.renameSync(path.join(root, 'sinter-extension', 'x.ts'), path.join(root, 'sinter-extension', 'y.ts'))
    const { status, out } = run(root)
    assert.equal(status, 0, out)
    assert.ok(!fs.existsSync(path.join(root, 'sinter-extension', 'x.js')))
    assert.ok(fs.existsSync(path.join(root, 'sinter-extension', 'y.js')))
    const manifest = JSON.parse(fs.readFileSync(path.join(root, 'build', 'built.json'), 'utf8')) as { outputs: Record<string, unknown> }
    assert.deepEqual(Object.keys(manifest.outputs), ['sinter-extension/y.js'])
  })
})
