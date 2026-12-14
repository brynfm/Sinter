import type { On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

// j509 (final-review fix pass): a brace group past the spelling bounds is judged as written, collapsed to `*`. Bash's
// `*` skips dot names, brace expansion does not (`{.env,x}` names `.env`): the collapsed text is judged with the dot
// skip off. End to end through tool.call; harness as bracequotes.test.ts. Fake paths only.
const IS_POSIX_HOST = !/^file:[/][/][/][A-Za-z]:/.test(import.meta.url)
const BACKSLASH = String.fromCharCode(92)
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
const GUARD_LIST = JSON.stringify({ marked: [`${ACME}/docs/.env`], writeProtected: [] })
// Folder names fs.list gives (a wildcard's folder); any other folder: not listed.
const LISTINGS: Record<string, string[]> = {
  [ACME]: ['docs', 'README.md'],
  [`${ACME}/docs`]: ['.env', 'README.md'],
}

const world = (on: On) => {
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
  on('tool.call', { tool: 'Bash' }, () => ({ deny: 'reached the tool' }))
}

type Caller = { tool: { call: (e: never) => Promise<unknown> } }
// The names of the lines G12 did not refuse.
const unrefused = async ($: Caller, lines: (readonly [string, string])[]): Promise<string[]> => {
  const passed: string[] = []
  for (const [what, command] of lines) {
    const result = (await $.tool.call({ tool: 'Bash', command } as never)) as { deny?: string }
    if (!(result.deny ?? '').includes('guard G1')) passed.push(what)
  }
  return passed
}
// More alternatives than braces.ts SPELLINGS_MAX (1024): braceSpellings gives up, the word is judged collapsed.
const MANY = Array.from({ length: 1100 }, (_, at) => `a${at}`).join(',')

test('a group past the spelling bounds: its collapsed `*` meets dot names (bash spells them)', async ($, on) => {
  world(on)
  const passed = await unrefused($, [
    ['dot name as one alternative', `cat docs/{.env,${MANY}}`],
    ['dot alternative, name after the group', `cat docs/{.,${MANY}}env`],
    ['dot and letter, rest after the group', `cat docs/{.e,${MANY}}nv`],
  ])
  expect(passed).toEqual([])
})

test('a group within the bounds keeps the dot skip; a plain star still skips dot names', async ($, on) => {
  world(on)
  const passed = await unrefused($, [
    ['two alternatives, no dot', 'cat docs/{a,b}'],
    ['plain star', 'cat docs/*'],
  ])
  expect(passed).toEqual(['two alternatives, no dot', 'plain star'])
})
