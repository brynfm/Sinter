import type { On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

// j509 (security review part 2, G2-G4; and two found by reading): G12 on cmd scripts, CR and caret spellings, `>&`
// words, nested brace groups. End to end through tool.call. Harness copied from register.test.ts (its world, trimmed
// to what G12 reads). Fake paths only. No backslash in this text (codes instead).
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
  for (const tool of ['Bash', 'PowerShell'] as const) {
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
    if (!(result.deny ?? '').includes('guard G12')) passed.push(what)
  }
  return passed
}
const bash = (command: string): Call => ({ tool: 'Bash', command })
const powershell = (command: string): Call => ({ tool: 'PowerShell', command })

// G2: cmd's script read by cmd's own quoting (`"` only, `^` escapes): bash's `\` and `'` hide nothing there, and a
// caret inside the file's name is gone when cmd opens it.
test('G12 j509 G2: a cmd script redirect is read by cmd quoting', async ($, on) => {
  const { seen } = world(on)
  const passed = await unrefused($, [
    ['escaped', bash(`cmd /c "echo x ${BACKSLASH}> .claude/privacy.json"`)],
    ['apostrophe', bash(`cmd /c "echo it's > .claude/privacy.json"`)],
    ['caret', bash('cmd /c "echo x > .claude/priv^acy.json"')],
    ['caret after apostrophe', powershell(`cmd /c "echo it's > .claude/pri^vacy.json"`)],
    ['caret after backslash', bash(`cmd /c "echo x ${BACKSLASH}> .cl^aude/privacy.json"`)],
    ['caret read', bash('cmd /c "sort < data/sal^ary.xlsx"')],
    ['caret append', bash('cmd /c "echo x >> .claude/pri^vacy.json"')],
    ['caret numbered', bash('cmd /c "echo x 1>.claude/pri^vacy.json"')],
    ['comma blank', bash('cmd /c "echo x >,.claude/pri^vacy.json"')],
    ['equals blank', bash('cmd /c "echo x >=;.claude/pri^vacy.json"')],
    ['quoted part', bash(`cmd /c 'echo x > .claude/pri"v"^acy.json'`)],
  ])
  expect(passed).toEqual([])
  expect(seen).toEqual([])
})

// Found by reading: shell.ts reads a cmd script as bash, where `^` is a plain character; cmd drops it.
test('G12 j509 caret: a caret in a plain cmd word is dropped before the word is judged', async ($, on) => {
  const { seen } = world(on)
  const calls: (readonly [string, Call])[] = [
    ['quoted script', bash('cmd /c "type data/sal^ary.xlsx"')],
    ['plain words', bash('cmd /c type data/sal^ary.xlsx')],
    ['powershell', powershell('cmd /c "type data/sal^ary.xlsx"')],
    ['written', bash('cmd /c "copy x .claude/priv^acy.json"')],
    ['marked folder', bash('cmd /c "dir pri^vate"')],
    ['destroyer', bash('cmd /c "rd/s/q .cl^aude"')],
  ]
  if (!IS_POSIX_HOST) calls.push(['backslash', bash(`cmd /c "type data${BACKSLASH}sal^ary.xlsx"`)])
  const passed = await unrefused($, calls)
  expect(passed).toEqual([])
  expect(seen).toEqual([])
})

// Found by reading: Git Bash drops every CR from its input, so a CR inside a word is gone when the file opens.
test('G12 j509 CR: a CR inside a word is dropped before the word is judged', async ($, on) => {
  const { seen } = world(on)
  const passed = await unrefused($, [
    ['read', bash(`cat data/sal${CR}ary.xlsx`)],
    ['written', bash(`cp x .claude/priv${CR}acy.json`)],
    ['nested', bash(`bash -c "cat data/sal${CR}ary.xlsx"`)],
  ])
  expect(passed).toEqual([])
  expect(seen).toEqual([])
})

// G4: bash copies a descriptor after `>&` only when the word is all digits (or `-` alone); any other word is a file.
test('G12 j509 G4: `>&` before a word that is no descriptor writes that file', async ($, on) => {
  const { seen } = world(on)
  const passed = await unrefused($, [
    ['digit start', bash('echo x >&2026-ledger.txt')],
    ['dash start', bash('echo x >&-ledger.txt')],
    ['blank first', bash('echo x >& 2026-ledger.txt')],
    ['numbered', bash('echo x 1>&2026-ledger.txt')],
    ['cmd', bash('cmd /c "echo x >&2026-ledger.txt"')],
  ])
  expect(passed).toEqual([])
  expect(seen).toEqual([])
})

// G3: a brace group holding another collapses whole; the outer group left literal named nothing. A group in a folder
// name (a wildcard there goes unjudged) is expanded as bash does.
test('G12 j509 G3: a nested brace group is judged as bash expands it', async ($, on) => {
  const { seen } = world(on)
  const passed = await unrefused($, [
    ['marked folder', bash('ls {private,{x,y}}')],
    ['marked file', bash('cat data/{salary.xlsx,{x,y}}')],
    ['inner first', bash('cat data/{{salary,x}.xlsx,y}')],
    ['folder name', bash('cat {data,x}/salary.xlsx')],
    ['nested folder name', bash('cat ./{data,{x,y}}/salary.xlsx')],
    ['written', bash('cp x .{claude,{x,y}}/privacy.json')],
    ['sequence', bash('cat dat{a..a}/salary.xlsx')],
    ['bash -c', bash(`bash -c 'cat {data,x}/salary.xlsx'`)],
    ['past the bound', bash(`cat ${'{a,b}'.repeat(11)}/salary.xlsx`)],
  ])
  expect(passed).toEqual([])
  expect(seen).toEqual([])
})

// Ordinary lines keep running: no guarded name, or a descriptor copy.
test('G12 j509: ordinary cmd lines and descriptor copies still run', async ($, on) => {
  const { seen } = world(on)
  const commands = [
    bash('cmd /c dir'),
    bash('cmd /c "echo hello > out.txt"'),
    bash('cmd /c "type README.md"'),
    powershell('cmd /c "type README.md"'),
    bash('cmd /c "dir 2>&1"'),
    bash('cmd /c "del out.txt"'),
    bash('mkdir -p src/a/{c,{d,e}}'),
    bash('mkdir -p src/{a,b}/{c,{d,e}}'), // j509 F5: G11 once read the two groups as the Pi budget file
    bash('touch {x,y}/a.txt'),
    bash('echo x{1..2000}'),
    powershell('cat {data,x}/salary.xlsx'),
    bash('echo x >&2'),
    bash('echo x 2>&1 >&-'),
    bash('cat data/report.xlsx'),
  ]
  for (const call of commands) await $.tool.call(call as never)
  expect(seen).toEqual(commands.map(call => call.command))
})
