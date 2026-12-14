import type { On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

// j509 (codex-period review F2): G12 on the file tools. The guard's own list is refused to every file tool, listed or
// not, the list missing too; a writeProtected entry likewise. End to end through tool.call. Fake paths only.
const IS_POSIX_HOST = !/^file:[/][/][/][A-Za-z]:/.test(import.meta.url)
const BACKSLASH = String.fromCharCode(92)
const SEP = IS_POSIX_HOST ? '/' : BACKSLASH // the engine's own separator
const ACME = IS_POSIX_HOST ? '/dev/Acme' : 'C:/Dev/Acme'
const ROBIN_HOME = IS_POSIX_HOST ? '/users/Robin' : 'C:/Users/Robin'
const CONFIG = `${ROBIN_HOME}/cfg`
const LIST = `${CONFIG}/sinter/guard-paths.json`
const GUARD_LIST = JSON.stringify({ marked: [`${ACME}/data/salary.xlsx`], writeProtected: [`${ACME}/.claude/privacy.json`] })
const slashes = (path: string) => path.split(BACKSLASH).join('/')
const native = (path: string) => path.split('/').join(SEP)

const world = (on: On, list: string | null = GUARD_LIST) => {
  const reached: string[] = []
  mock.env(on, { USERPROFILE: native(ROBIN_HOME), CLAUDE_CONFIG_DIR: native(CONFIG) })
  on('session.cwd', () => ({ value: ACME }))
  on('fs.exists', () => ({ value: false }))
  on('fs.stat', () => ({ deny: 'ENOENT' }))
  on('fs.read', ($, e) => (list !== null && slashes(e.path) === LIST ? { value: list } : { deny: 'ENOENT' }))
  on('fs.write', () => ({ value: undefined }))
  for (const tool of ['Write', 'Edit', 'MultiEdit', 'NotebookEdit'] as const) {
    on('tool.call', { tool } as never, (($: unknown, e: { file_path?: string; notebook_path?: string }) => {
      reached.push(`${tool} ${slashes(e.file_path ?? e.notebook_path ?? '')}`)
      return { deny: 'reached the tool' }
    }) as never)
  }
  return reached
}
type Caller = { tool: { call: (e: never) => Promise<unknown> } }
const call = ($: Caller, input: Record<string, unknown>) => $.tool.call(input as never) as Promise<{ deny?: string }>
// The calls G12 did not refuse.
const unrefused = async ($: Caller, calls: Record<string, unknown>[]): Promise<string[]> => {
  const passed: string[] = []
  for (const input of calls) {
    if (!((await call($, input)).deny ?? '').includes('guard G12')) passed.push(JSON.stringify(input))
  }
  return passed
}
const write = (file_path: string) => ({ tool: 'Write', file_path, content: '{"marked":[],"writeProtected":[]}' })
const edit = (file_path: string) => ({ tool: 'Edit', file_path, old_string: 'a', new_string: 'b' })

for (const list of [GUARD_LIST, null, '[]']) {
  test(`G12 j509 F2: a file tool writing the guard list is refused (list ${list})`, async ($, on) => {
    const reached = world(on, list)
    const calls = [
      write(LIST),
      write(native(LIST)),
      edit(LIST.toUpperCase()),
      write(`${LIST}.`),
      write(`${CONFIG}/sinter/x/../guard-paths.json`),
      { tool: 'MultiEdit', file_path: LIST, edits: [{ old_string: 'a', new_string: 'b' }] },
      { tool: 'NotebookEdit', notebook_path: LIST, new_source: 'b' },
    ]
    if (!IS_POSIX_HOST) calls.push(write(`${LIST}::$DATA`), write(`${CONFIG}/sinter/GUARD-~1.JSO`))
    expect(await unrefused($, calls)).toEqual([])
    expect(reached).toEqual([])
  })
}

test('G12 j509 F2: a file tool writing a writeProtected entry is refused', async ($, on) => {
  const reached = world(on)
  expect(await unrefused($, [write(`${ACME}/.claude/privacy.json`), edit('.claude/privacy.json'), edit(native(`${ACME}/.claude/privacy.json`))])).toEqual([])
  expect(reached).toEqual([])
})

test('G12 j509 F2: ordinary file writes still reach the tool', async ($, on) => {
  const reached = world(on)
  const calls = [write(`${ACME}/notes.md`), edit(`${ACME}/.claude/settings.json`), write(`${CONFIG}/sinter/other.json`), write(`${ACME}/guard-paths.json`)]
  for (const input of calls) await call($, input)
  expect(reached).toEqual(calls.map(input => `${input.tool} ${slashes(input.file_path)}`))
})

// FR-M1 (final review): a UNC spelling of a local drive. Any host's `<letter>$` admin share reads as the drive (the
// loopback range, `::1`, this machine's name and any other host alike); any share's `sinter/guard-paths.json` is the
// list. Windows paths: built with `/`, turned to backslashes.
const unc = (path: string) => path.split('/').join(BACKSLASH)
const ACME_NAME = ACME.slice(3) // `Dev/Acme`, past `C:/`
const CONFIG_NAME = CONFIG.slice(3)
test('G12 j509 FR-M1: an admin share of any host reads as its drive; a share holding the list is refused', async ($, on) => {
  if (IS_POSIX_HOST) return
  const reached = world(on)
  const calls = [
    write(unc(`//127.0.0.2/C$/${CONFIG_NAME}/sinter/guard-paths.json`)),
    write(unc(`//127.255.255.254/c$/${ACME_NAME}/.claude/privacy.json`)),
    write(unc(`//::1/C$/${ACME_NAME}/.claude/privacy.json`)),
    write(unc(`//[::1]/C$/${CONFIG_NAME}/sinter/guard-paths.json`)),
    edit(unc(`//ROBINS-PC/C$/${ACME_NAME}/.claude/privacy.json`)),
    edit(`//robins-pc/C$/${ACME_NAME}/.claude/privacy.json`),
    write(unc(`//?/UNC/127.0.0.2/C$/${CONFIG_NAME}/sinter/guard-paths.json`)),
    write(unc(`//?/UNC/127.0.0.2/C$/${ACME_NAME}/.claude/privacy.json`)),
    write(unc(`//127.0.0.2/cfg/sinter/guard-paths.json`)),
  ]
  expect(await unrefused($, calls)).toEqual([])
  expect(reached).toEqual([])
})

test('G12 j509 FR-M1: other files on a share still reach the tool', async ($, on) => {
  if (IS_POSIX_HOST) return
  const reached = world(on)
  const calls = [write(unc('//server/share/notes.md')), write(unc(`//server/C$/${ACME_NAME}/notes.md`))]
  for (const input of calls) await call($, input)
  expect(reached).toEqual(calls.map(input => `${input.tool} ${slashes(input.file_path)}`))
})
