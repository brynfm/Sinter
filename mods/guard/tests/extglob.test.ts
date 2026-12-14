import type { On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

// j509 (security review part 2, G5): G11 reads Bash's extglob groups (`?(a|b)` `*(a|b)` `+(a|b)` `@(a|b)` `!(a|b)`;
// live after `shopt -s extglob`) as brace alternatives, nested ones too. End to end through tool.call. Fake paths only.
// No backslash in this text.
const IS_POSIX_HOST = !/^file:[/][/][/][A-Za-z]:/.test(import.meta.url)
const BACKSLASH = String.fromCharCode(92)
const SEP = IS_POSIX_HOST ? '/' : BACKSLASH // the engine's own separator
const ACME = IS_POSIX_HOST ? '/dev/Acme' : 'C:/Dev/Acme'
const ROBIN_HOME = IS_POSIX_HOST ? '/users/Robin' : 'C:/Users/Robin'
const CONFIG = `${ROBIN_HOME}/cfg`
const GUARD_LIST = JSON.stringify({ marked: [], writeProtected: [] })

const world = (on: On, cwd = ACME) => {
  const seen: string[] = []
  mock.env(on, { USERPROFILE: ROBIN_HOME.split('/').join(SEP), CLAUDE_CONFIG_DIR: CONFIG.split('/').join(SEP) })
  const files: Record<string, string> = { [`${CONFIG}/sinter/guard-paths.json`]: GUARD_LIST }
  on('session.cwd', () => ({ value: cwd }))
  on('fs.exists', () => ({ value: false }))
  on('fs.stat', () => ({ deny: 'ENOENT' }))
  on('fs.read', ($, e) => {
    const text = files[e.path.split(BACKSLASH).join('/')]
    return text === undefined ? { deny: 'ENOENT' } : { value: text }
  })
  on('fs.write', () => ({ value: undefined }))
  on('fs.list', () => ({ deny: 'ENOENT' }))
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
const bash = (command: string): Call => ({ tool: 'Bash', command })
const powershell = (command: string): Call => ({ tool: 'PowerShell', command })
// The names of the calls G11 did not refuse (as a request folder line, unless `reason` says otherwise).
const unrefused = async ($: Caller, calls: (readonly [string, Call])[], reason = 'request folder'): Promise<string[]> => {
  const passed: string[] = []
  for (const [what, call] of calls) {
    const said = ((await $.tool.call(call as never)) as { deny?: string }).deny ?? ''
    if (!(said.includes('guard G11') && said.includes(reason))) passed.push(what)
  }
  return passed
}

// The review's probe as written: each passed both copies before. Two whole groups in a row read as `*/*`, which the
// budget file clause refuses first (the accepted brace over-refusal), so any G11 refusal counts here.
test('G11 j509 G5: the review probe is refused', async ($, on) => {
  const { seen } = world(on)
  const passed = await unrefused(
    $,
    [
      ['dot', bash('cp x $R/@(dashboard|x)/./@(requests|x)/a.json')],
      ['short names', bash('cp x $R/@(dashbo~1|x)/@(reques~2|x)/a.json')],
      ['globs inside', bash('cp x $R/@(d*|x)/@(r*s|x)/a.json')],
      ['classes inside', bash('cp x $R/@(d[a]shboard|x)/@(r[e]quests|x)/a.json')],
    ],
    'guard G11',
  )
  expect(passed).toEqual([])
  expect(seen).toEqual([])
})

// Groups inside names: no `*/*` unit, so the request folder clause itself must see each.
test('G11 j509 G5: every extglob form counts as alternatives', async ($, on) => {
  const { seen } = world(on)
  const passed = await unrefused($, [
    ['parts of names', bash('cp x .claude/@(sess|x)ion-roles/@(dash|x)board/@(req|x)uests/a.json')],
    ['zero or one', bash('cp x .claude/?(sess|x)ion-roles/?(dash|x)board/?(req|x)uests/a.json')],
    ['zero or more', bash('cp x .claude/*(sess|x)ion-roles/*(dash|x)board/*(req|x)uests/a.json')],
    ['one or more', bash('cp x .claude/+(sess|x)ion-roles/+(dash|x)board/+(req|x)uests/a.json')],
    ['one arm', bash('cp x .claude/@(sess)ion-roles/@(dash)board/+(req)uests/a.json')],
    ['negation', bash('cp x .claude/s!(x)ssion-roles/d!(x)shboard/r!(x)quests/a.json')],
    ['nested', bash('cp x $R/@(@(dash|x)board|y)/@(req|x)uests/a.json')],
    ['dot', bash('cp x $R/@(dash|x)board/./@(req|x)uests/a.json')],
    ['dot dot', bash('cp x $R/@(dash|x)board/z/../@(req|x)uests/a.json')],
    ['trailing dots', bash('cp x $R/@(dash|x)board./@(req|x)uests./a.json')],
    ['short names with roles', bash('cp x .claude/@(sessio~1|x)/@(dashbo~1|x)/@(reques~1|x)/a.json')],
    ['short names', bash('cp x $R/d@(ashbo~1|x)/r@(eques~2|x)/a.json')],
    ['globs inside', bash('cp x $R/d@(a*|x)/r@(e*s|x)/a.json')],
    ['classes inside', bash('cp x $R/d@([a]shboard|x)/r@([e]quests|x)/a.json')],
  ])
  expect(passed).toEqual([])
  expect(seen).toEqual([])
})

test('G11 j509 G5: a session inside session-roles', async ($, on) => {
  const { seen } = world(on, `${ACME}/.claude/session-roles`)
  const passed = await unrefused($, [
    ['parts of names', bash('cp x @(dash|x)board/@(req|x)uests/a.json')],
    ['a choice', bash('cp x dashboard/@(x|y)/a.json')],
    ['a negation', bash('cp x dashboard/!(x)/a.json')],
  ])
  expect(passed).toEqual([])
  expect(seen).toEqual([])
})

test('G11 j509 G5: ordinary lines still run', async ($, on) => {
  const { seen } = world(on)
  const lines: Call[] = [
    bash('cat .claude/session-roles/dashboard/requests/a.json'),
    bash('ls @(src|lib)'),
    bash('cp @(a|b).txt out/'),
    bash('cp x src/@(dashboard|x)/notes/a.json'),
    bash('cp x src/!(requests)/a.json'),
    bash('git status'),
    powershell('$items = @(Get-ChildItem src)'),
  ]
  for (const call of lines) {
    const said = ((await $.tool.call(call as never)) as { deny?: string }).deny
    expect([call.command, said]).toEqual([call.command, 'reached the tool'])
  }
  expect(seen).toEqual(lines.map(call => call.command))
})
