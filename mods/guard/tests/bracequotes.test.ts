import type { On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

// j509 FR-I2 (final review): a quoted or escaped brace character changes how bash pairs a word's braces; G12
// judges every reading. End to end through tool.call. Harness copied from probe (register.test.ts world, trimmed).
// Fake paths only. No backslash in this text (codes instead).
const IS_POSIX_HOST = !/^file:[/][/][/][A-Za-z]:/.test(import.meta.url)
const BACKSLASH = String.fromCharCode(92)
const CR = String.fromCharCode(13)
const SEP = IS_POSIX_HOST ? '/' : BACKSLASH // the engine's own separator
const ACME = IS_POSIX_HOST ? '/dev/Acme' : 'C:/Dev/Acme'
const ROBIN_HOME = IS_POSIX_HOST ? '/users/Robin' : 'C:/Users/Robin'
const DISK = new Map<string, 'file' | 'dir'>([
  [`${ACME}/.git`, 'dir'],
  [`${ACME}/.claude/rules/sessions.md`, 'file'],
  [`${ACME}/docs`, 'dir'],
])
const slashes = (path: string) => path.split(BACKSLASH).join('/')

const CONFIG = `${ROBIN_HOME}/cfg`
const CONFIG_ENV = { CLAUDE_CONFIG_DIR: CONFIG.split('/').join(SEP) }
const GUARD_LIST = JSON.stringify({
  marked: [`${ACME}/data/salary.xlsx`, `${ACME}/private`],
  writeProtected: [`${ACME}/.claude/privacy.json`, `${ACME}/2026-ledger.txt`, `${ACME}/-ledger.txt`],
})
// Folder names fs.list gives (a wildcard's folder); any other folder: not listed.
const LISTINGS: Record<string, string[]> = {
  [ACME]: ['data', 'docs', 'private', 'README.md'],
  [`${ACME}/data`]: ['salary.xlsx', 'report.xlsx'],
}

const world = (on: On) => {
  const seen: string[] = []
  mock.env(on, { USERPROFILE: ROBIN_HOME.split('/').join(SEP), ...CONFIG_ENV })
  const files: Record<string, string> = { [`${CONFIG}/sinter/guard-paths.json`]: GUARD_LIST }
  const entry = (name: string) => ({ name, kind: 'file' as const, size: 1, mtimeMs: 1, isLink: false })
  on('session.cwd', () => ({ value: ACME }))
  on('fs.exists', ($, e) => ({ value: DISK.has(slashes(e.path)) }))
  on('fs.stat', ($, e) => {
    const kind = DISK.get(slashes(e.path))
    return kind === undefined ? { deny: 'ENOENT' } : { value: { kind, size: 0, mtimeMs: 0, isLink: false } }
  })
  on('fs.read', ($, e) => {
    const text = files[slashes(e.path)]
    return text === undefined ? { deny: 'ENOENT' } : { value: text }
  })
  on('fs.write', () => ({ value: undefined }))
  on('fs.list', ($, e) => {
    const names = LISTINGS[slashes(e.path ?? '')]
    return names === undefined ? { deny: 'ENOENT' } : { value: names.map(entry) }
  })
  for (const tool of ['Bash', 'PowerShell', 'Write'] as const) {
    on('tool.call', { tool }, ($, e) => {
      seen.push((e as { command?: string }).command ?? '(no command)')
      return { deny: 'reached the tool' }
    })
  }
  return { seen }
}

type Call = { tool: 'Bash' | 'PowerShell'; command: string }
type Caller = { tool: { call: (e: never) => Promise<unknown> } }
// The names of the calls G12 did not refuse.
const unrefused = async ($: Caller, calls: (readonly [string, Call])[]): Promise<string[]> => {
  const passed: string[] = []
  for (const [what, call] of calls) {
    const result = (await $.tool.call(call as never)) as { deny?: string }
    if (!(result.deny ?? '').includes('guard G1')) passed.push(what)
  }
  return passed
}
const bash = (command: string): Call => ({ tool: 'Bash', command })
const B = BACKSLASH

test('a quoted or escaped brace character: the reading bash makes is judged (FR-I2)', async ($, on) => {
  world(on)
  const passed = await unrefused($, [
    ['quoted close, folder group', bash(`cat {data,x'}'}/salary.xlsx`)],
    ['escaped close, last name', bash(`cat data/{salary.xlsx,${B}}x}`)],
    ['quoted open, last name', bash(`cat data/{salary.xlsx,'{'x}`)],
    ['double-quoted close, split name', bash('cat {priv,x"}"}ate/secret.txt')],
  ])
  expect(passed).toEqual([])
})

test('a brace group with no marked spelling still runs; too many brace characters to read is refused', async ($, on) => {
  world(on)
  const quietly = await unrefused($, [['quoted, no marked spelling', bash(`cat {docs,x'}'}/README.md`)]])
  expect(quietly).toEqual(['quoted, no marked spelling'])
  const many = `cat 'q' {a,b,c,d,e,f,g,h,i}/x`
  expect(await unrefused($, [['nine brace characters, quotes on the line', bash(many)]])).toEqual([])
  expect(await unrefused($, [['same, no quote on the line', bash('cat {a,b,c,d,e,f,g,h,i}/x')]])).toEqual([
    'same, no quote on the line',
  ])
})
