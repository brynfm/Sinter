// Type-checks the side bar, the board page and this build with pinned TypeScript, then writes each source's .js by
// stripping its types (spec docs/2026-10-17-side-bar-typescript-design.md). Run from anywhere:
//   Windows: ELECTRON_RUN_AS_NODE=1 "<VS Code>/Code.exe" mods/build/build.mts [--check]
//   Linux:   ELECTRON_RUN_AS_NODE=1 /usr/share/code/code mods/build/build.mts [--check]
//   or any Node >= 22.18: node mods/build/build.mts [--check]
// --check: type-check only, write nothing. Any diagnostic: exit 1, nothing written. Any other argument: refused.
// An output whose source is gone (deleted, renamed) is removed with it.
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import * as nodeModule from 'node:module'
import { fileURLToPath, pathToFileURL } from 'node:url'
import type * as TS from 'typescript'
import {
  cacheDir, download, ensureCache, extractTgz, hashText, joinParts, manifestText, orphans, ownFolderDiagnostic, stripEmit,
  typeOnly, writeIfChanged, type LockPackage,
} from './lib.mts'

type Ts = typeof TS
type Output = { path: string; text: string; inputs: string[] }
type Checked = { problems: string[]; outputs: Output[] }

const BUILD = path.dirname(fileURLToPath(import.meta.url))
const MODS = path.dirname(BUILD)
const BUILD_CONFIG = 'build/tsconfig.json'
const EMITTING = ['cide-extension/tsconfig.json', 'coordinator/dashboard/tsconfig.json', 'coordinator/roadmap/tsconfig.json', 'cide-look/tsconfig.json']
const PROGRAMS = [BUILD_CONFIG, ...EMITTING]
// A program of classic-script parts -> the one file its page loads (joinParts); parts in its tsconfig `files` order.
const JOINED: Record<string, string> = { 'coordinator/dashboard/tsconfig.json': 'app.js' }
const BUILD_INPUTS = ['build/lock.json', 'build/build.mts', 'build/lib.mts']
const MANIFEST = 'build/built.json'

const fromMods = (file: string): string => path.relative(MODS, path.resolve(file)).split(path.sep).join('/')
const isUnder = (folder: string, file: string): boolean => {
  const relative = path.relative(folder, path.resolve(file))
  return relative !== '' && !relative.startsWith('..') && !path.isAbsolute(relative)
}

const GENERATED = '// Generated from ' // an output's first line: only such a file is ever removed as an orphan

const describe = (ts: Ts, diagnostic: TS.Diagnostic): string => {
  const message = ts.flattenDiagnosticMessageText(diagnostic.messageText, '\n')
  if (!diagnostic.file || diagnostic.start === undefined) return `TS${diagnostic.code} ${message}`
  const { line, character } = diagnostic.file.getLineAndCharacterOfPosition(diagnostic.start)
  return `${fromMods(diagnostic.file.fileName)}:${line + 1}:${character + 1} TS${diagnostic.code} ${message}`
}

// `any` written in an own file: a problem whatever the compiler options say (spec D6).
const anyKeywords = (ts: Ts, file: TS.SourceFile): string[] => {
  const found: string[] = []
  const visit = (node: TS.Node): void => {
    if (node.kind === ts.SyntaxKind.AnyKeyword) {
      const { line } = file.getLineAndCharacterOfPosition(node.getStart(file))
      found.push(`no any: ${fromMods(file.fileName)}:${line + 1}`)
    }
    ts.forEachChild(node, visit)
  }
  visit(file)
  return found
}

const check = (ts: Ts, config: string, cache: string, strip: (code: string) => string): Checked => {
  const configPath = path.join(MODS, config)
  const folder = path.dirname(configPath)
  const read = ts.readConfigFile(configPath, ts.sys.readFile)
  if (read.error) return { problems: [describe(ts, read.error)], outputs: [] }
  const parsed = ts.parseJsonConfigFileContent(read.config, ts.sys, folder, undefined, configPath)
  const options: TS.CompilerOptions = { ...parsed.options, typeRoots: [path.join(cache, 'node_modules', '@types')] }
  if (config === BUILD_CONFIG)
    options.paths = { typescript: [path.join(cache, 'node_modules', 'typescript', 'lib', 'typescript.d.ts')] }
  const program = ts.createProgram({ rootNames: parsed.fileNames, options })
  const ours = program.getSourceFiles().filter(file =>
    !program.isSourceFileDefaultLibrary(file) && !isUnder(cache, file.fileName))
  const diagnostics = [
    ...parsed.errors, ...program.getOptionsDiagnostics(), ...program.getGlobalDiagnostics(),
    ...ours.flatMap(file => [...program.getSyntacticDiagnostics(file), ...program.getSemanticDiagnostics(file)]),
  ].filter(diagnostic => !diagnostic.file || ownFolderDiagnostic(diagnostic.code, diagnostic.file.fileName, folder))
  const problems = [
    ...diagnostics.map(diagnostic => describe(ts, diagnostic)),
    ...ours.filter(file => !file.isDeclarationFile && isUnder(folder, file.fileName))
      .flatMap(file => anyKeywords(ts, file)),
  ]
  if (problems.length > 0 || !EMITTING.includes(config)) return { problems, outputs: [] }
  const inputs = [...ours.map(file => fromMods(file.fileName)), config, ...BUILD_INPUTS]
  const outputs: Output[] = []
  const joined = JOINED[config]
  const parts: { name: string; text: string }[] = []
  for (const root of parsed.fileNames) {
    const file = program.getSourceFile(root)
    if (!file || typeOnly(ts, file)) continue
    try {
      const text = stripEmit(fs.readFileSync(root, 'utf8'), path.basename(root), strip)
      if (joined) parts.push({ name: path.basename(root), text })
      else outputs.push({ path: root.replace(/\.ts$/, '.js'), text, inputs })
    } catch (error) {
      problems.push(`${fromMods(root)}: ${error instanceof Error ? error.message : String(error)}`)
    }
  }
  if (joined && parts.length > 0) {
    try {
      outputs.push({ path: path.join(folder, joined), text: joinParts(parts), inputs })
    } catch (error) {
      problems.push(`${config}: ${error instanceof Error ? error.message : String(error)}`)
    }
  }
  return { problems, outputs }
}

// The outputs the last build recorded; none when there is no manifest or it does not parse.
const previousOutputs = (): string[] => {
  try {
    return Object.keys((JSON.parse(fs.readFileSync(path.join(MODS, MANIFEST), 'utf8')) as { outputs: object }).outputs)
  } catch {
    return []
  }
}

const isGenerated = (file: string): boolean => {
  try {
    return fs.readFileSync(file, 'utf8').startsWith(GENERATED)
  } catch {
    return false
  }
}

const main = async (argv: string[]): Promise<number> => {
  const unknown = argv.filter(arg => arg !== '--check')
  if (unknown.length > 0) {
    console.error(`unknown argument: ${unknown.join(' ')} (the only one is --check)`)
    return 1
  }
  process.removeAllListeners('warning') // stripTypeScriptTypes is experimental: its warning is noise
  if (typeof nodeModule.stripTypeScriptTypes !== 'function') {
    console.error('mods/build/build.mts needs Node >= 22.18 (node:module stripTypeScriptTypes)')
    return 1
  }
  const strip = (code: string): string => nodeModule.stripTypeScriptTypes(code, { mode: 'strip' })
  const lockText = fs.readFileSync(path.join(BUILD, 'lock.json'), 'utf8')
  const lock = (JSON.parse(lockText) as { packages: LockPackage[] }).packages // our own file, shape fixed by spec
  const cache = cacheDir(os.homedir(), lockText)
  try {
    await ensureCache(lock, cache, download, extractTgz)
  } catch (error) {
    console.error(`cache ${cache}: ${error instanceof Error ? error.message : String(error)}`)
    return 1
  }
  const typescriptJs = pathToFileURL(path.join(cache, 'node_modules', 'typescript', 'lib', 'typescript.js')).href
  const ts = (await import(typescriptJs) as { default: Ts }).default // CommonJS module: its exports are `default`
  const results = PROGRAMS.filter(config => fs.existsSync(path.join(MODS, config)))
    .map(config => check(ts, config, cache, strip))
  const problems = results.flatMap(result => result.problems)
  for (const problem of problems) console.error(problem)
  if (problems.length > 0) {
    console.error(`${problems.length} problem(s): nothing written.`)
    return 1
  }
  if (argv.includes('--check')) {
    console.log(`typescript ${ts.version}: no problems.`)
    return 0
  }
  const outputs = results.flatMap(result => result.outputs)
  for (const output of outputs) writeIfChanged(output.path, output.text)
  for (const orphan of orphans(previousOutputs(), outputs.map(output => fromMods(output.path)))) {
    const file = path.join(MODS, orphan)
    if (!isGenerated(file)) continue
    fs.rmSync(file)
    console.log(`removed ${orphan}: its source is gone`)
  }
  writeIfChanged(path.join(MODS, MANIFEST), manifestText(outputs.map(output => ({
    output: fromMods(output.path),
    sha256: hashText(output.text),
    inputs: Object.fromEntries([...new Set(output.inputs)]
      .map(input => [input, hashText(fs.readFileSync(path.join(MODS, input), 'utf8'))])),
  }))))
  console.log(`typescript ${ts.version}: no problems; ${outputs.length} output(s): ${outputs.map(o => fromMods(o.path)).join(', ') || 'none'}.`)
  return 0
}

process.exitCode = await main(process.argv.slice(2))
