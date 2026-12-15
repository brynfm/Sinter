import type { On } from 'claude-code'
import { describe, expect, mock, test } from 'claude-code/testing'
import { judgeCommand, type GuardFs, type Shell } from '../hooks/command.ts'
import { requestsLine } from '../hooks/requests.ts'
import { GROWTH_BOUND, growth, type Shape } from './growth.ts'

// G11, Pi's budget file (j437): `{pi_state}/models.json` holds each provider's paid monthly cap; the user sets it from
// a terminal with `sessions.py pi models budget`. A model may not write it, by a file tool or a shell line; reading
// stays allowed. Made-up paths and env only: the rule reads text, never the disk or the real env. `@` stands for a
// backslash: none in this file's text. Twin: tests/test_antigravity_guard_pi_budget.py (the shell cases, verbatim).
const BACKSLASH = String.fromCharCode(92)
const win = (text: string) => text.split('@').join(BACKSLASH)
const nothing: GuardFs = {
  exists: async () => false,
  stat: async path => {
    throw new Error(`ENOENT ${path}`)
  },
  read: async path => {
    throw new Error(`ENOENT ${path}`)
  },
}
const HOME = win('C:@Users@Robin')
const judged = (command: string, shell: Shell, cwd = 'C:/Work/App') =>
  judgeCommand(nothing, cwd, HOME, win(command), shell, () => {})

type Case = [string, Shell]
const REFUSED: Case[] = [
  [`python -c "open(r'C:/Users/x/AppData/Local/sinter/pi/models.json','w').write('{}')"`, 'bash'],
  [`python -c "open(r'C:@Users@x@AppData@Local@sinter@pi@models.json','w')"`, 'powershell'],
  [`Set-Content $env:SINTER_PI_STATE@models.json '{}'`, 'powershell'],
  ['echo {} > ~/.local/state/sinter/pi/models.json', 'bash'],
  ['cp x "%SINTER_PI_STATE%/models.json"', 'bash'],
  ['cp x ${SINTER_PI_STATE}/models.json', 'bash'],
  ['cp x $SINTER_PI_STATE/MODELS.JSON', 'bash'],
  ['cp x $CIDE_PI_STATE/models.json', 'bash'], // an old install's variable
  ['echo {} > ~/.local/state/Sinter/PI/models.json.', 'bash'], // any case; Windows drops the trailing dot
  ['cp x ~/.local/state/sinter/pi/x/../models.json', 'bash'],
  ['cp x C:/Users/x/AppData/Local/cide/pi/models.json', 'bash'], // an old install's state folder
  ['cp x C:/Users/x/AppData/Local/sinter/pi/MODELS~1.JSO', 'bash'], // its 8.3 name
  ['cp x ~/.local/state/sin@ter/pi/models.json', 'bash'], // Bash drops the backslash
  ['cp x ~/.local/state/sinter/pi/mod@els.json', 'bash'],
  ['cat ~/.local/state/sinter/pi/models.json > copy.json', 'bash'], // a reader, then a redirect
  ['cat $SINTER_PI_STATE/models.json | tee x', 'bash'], // tee is no filter
  // j437 review I2: the folder and the bare name in separate words, anywhere in the line
  ['cp /tmp/models.json ~/.local/state/sinter/pi/', 'bash'],
  ['mv models.json ~/.local/state/sinter/pi/', 'bash'],
  ['Copy-Item models.json $env:LOCALAPPDATA@sinter@pi', 'powershell'],
  ['New-Item -Force -Path $env:SINTER_PI_STATE -Name models.json -Value x', 'powershell'],
  ['cd ~/.local/state/sinter/pi && cp x models.json', 'bash'],
  ['Join-Path $env:SINTER_PI_STATE models.json | % { Set-Content $_ x }', 'powershell'],
  [`python -c "import os;open(os.path.join(os.environ['SINTER_PI_STATE'],'models.json'),'w')"`, 'bash'],
  [`python -c "import os;open(os.path.join(os.environ['LOCALAPPDATA'], 'sinter', 'pi', 'models.json'),'w')"`, 'bash'],
  // j437 review I3: globs and braces that can name the file or the folder
  ['echo {} > ~/.local/state/sinter/pi/model[s].json', 'bash'],
  ['cp x ~/.local/state/sinter/pi/*odels.json', 'bash'],
  ['Set-Content $env:SINTER_PI_STATE@*.json x', 'powershell'],
  ['echo {} | tee ~/.local/state/sinter/pi/{models.json,x}', 'bash'],
  ['tee ~/.local/state/*/pi/models.json', 'bash'],
  ['cp x ~/.local/state/sinter/pi/models.{json,x}', 'bash'],
  ['cp x ~/.local/state/{sinter,x}/pi/models.json', 'bash'],
  ['cp x ~/.local/state/sinter/{pi/models.json,x}', 'bash'],
  ['rm $SINTER_PI_STATE/*', 'bash'],
  // j437 re-review N1: POSIX classes in a bracket (`[:name:]`, `[=x=]`, `[.x.]`) hold `:` or `=`
  ['cp x ~/.local/state/sinter/pi/mod[[:alpha:]]ls.json', 'bash'],
  ['cp x ~/.local/state/sinter/pi/[[:lower:]]odels.json', 'bash'],
  ['cp x ~/.local/state/sinter/pi/mod[[=e=]]ls.json', 'bash'],
  ['cp x ~/.local/state/sinter/pi/mod[![:digit:]]ls.json', 'bash'],
  ['cp x ~/.local/state/sinter/pi/models.js[[:alpha:]]n', 'bash'],
  ['cp x ~/.local/state/[[:lower:]]inter/pi/models.json', 'bash'],
]
// j437 review I2: a shell inside the state folder, the bare name
const REFUSED_INSIDE: Case[] = [
  ['echo {} > models.json', 'bash'],
  ['Set-Content models.json x', 'powershell'],
]
const STATE_CWD = 'C:/Users/x/AppData/Local/sinter/pi'
const ALLOWED: Case[] = [
  ['cat ~/.local/state/sinter/pi/models.json | jq .', 'bash'],
  ['cat C:/Users/x/AppData/Local/sinter/pi/models.json | jq .', 'bash'],
  ['Get-Content $env:SINTER_PI_STATE/models.json', 'powershell'],
  ['cat package.json', 'bash'],
  ['jq . models.json', 'bash'], // bare, no Pi state folder
  ['cp x ~/.pi/agent/models.json', 'bash'], // Pi's own provider list: another file
  ['cp x ~/.local/state/sinter/pi/ledger.json', 'bash'],
  ['echo $SINTER_PI_STATE', 'bash'],
  ['ls $env:SINTER_PI_STATE', 'powershell'],
  ['cp * pi/', 'bash'], // a wildcard word and a `pi` folder in separate words: no state folder
  ['echo {} > ~/.local/state/sinter/pi/ledger.json', 'bash'], // `{}` expands to nothing else
  ["grep '[[:alpha:]]' notes.txt", 'bash'], // a POSIX class, no state folder
  ['jq . ~/.local/state/sinter/pi/models.json', 'bash'],
]

const refusedText = (said: string) => {
  expect(said).toContain('guard G11')
  expect(said).toContain('Pi budget file')
  expect(said).toContain('sessions.py pi models budget')
}
describe("G11: Pi's budget file in a shell line", () => {
  for (const [command, shell] of REFUSED) {
    test(`refuses ${JSON.stringify(command)} (${shell})`, async () => refusedText((await judged(command, shell)) ?? ''))
  }
  for (const [command, shell] of REFUSED_INSIDE) {
    test(`refuses ${JSON.stringify(command)} (${shell}) from inside the state folder`, async () =>
      refusedText((await judged(command, shell, STATE_CWD)) ?? ''))
  }
  for (const [command, shell] of ALLOWED) {
    test(`allows ${JSON.stringify(command)} (${shell})`, async () => expect(await judged(command, shell)).toBeNull())
  }
  test('a plain read from inside the state folder is allowed', async () => {
    expect(await judged('cat models.json', 'bash', STATE_CWD)).toBeNull()
    expect(await judged('jq . models.json', 'bash', STATE_CWD)).toBeNull()
  })
})

// Growth ratio: growth.ts.
const CRAFTED: [string, Shape][] = [
  ['a sinter/pi/ run', size => 'cp x ' + 'sinter/pi/'.repeat(20000 * size)],
  ['a s*/p*/ run', size => 'cp x ' + 's*/p*/'.repeat(20000 * size)],
  ['a sinter/pi/a/../ run', size => 'cp x ' + 'sinter/pi/a/../'.repeat(10000 * size) + 'models.json'],
  ['a /m* run', size => 'cp x $SINTER_PI_STATE' + '/m*'.repeat(30000 * size)],
  ['a * run', size => 'cp x s' + '*'.repeat(100000 * size) + '/pi/models.json'],
  ['a | sort run', size => 'cat a/sinter/pi/models.json' + ' | sort'.repeat(20000 * size)],
]

describe("G11: long crafted lines naming Pi's budget file are judged in linear time", () => {
  for (const [label, shape] of CRAFTED) {
    test(label, async () => expect(await growth(shape, line => judged(line, 'bash'))).toBeLessThan(GROWTH_BOUND))
  }
})

// j437 review I3: the glob and brace forms, timed on the line check alone (a line it lets through goes on to the parse).
const PI_CWD = 'C:/Users/x/AppData/Local/sinter/pi/' + 'a/'.repeat(1000)
const GLOBS_AND_BRACES: [string, Shape][] = [
  ['a {a, nest', size => 'cp x ~/.local/state/sinter/pi/' + '{a,'.repeat(30000 * size) + '}'.repeat(30000 * size)],
  ['a {{,}} nest', size => 'cp x sinter/pi/' + '{'.repeat(50000 * size) + ',' + '}'.repeat(50000 * size)],
  ['a {{a,} nest', size => 'cp x sinter/pi/' + '{'.repeat(50000 * size) + 'a,' + '}'.repeat(50000 * size - 1)],
  ['a [a run', size => 'cp x sinter/pi/' + '[a'.repeat(30000 * size) + ']'],
  ['a [[:a:] run', size => 'cp x sinter/pi/' + '[[:a:]'.repeat(20000 * size)],
  ['a shorter [[:a:] run', size => 'cp x sinter/pi/' + '[[:a:]'.repeat(6700 * size)], // under MAX_LINE: POSIX class scan
  ['a */ run', size => 'cp x ' + '*/'.repeat(30000 * size)],
  ['a m* run', size => 'cp x $SINTER_PI_STATE/' + 'm*'.repeat(50000 * size)],
  ['list items then {,', size => 'cp x ' + 'sinter,pi,'.repeat(10000 * size) + '{,'.repeat(20000 * size)],
  ['a* words', size => 'cp x ' + 'a* '.repeat(30000 * size) + 'models.json'],
  ['s* p* words', size => 'cp x ' + 's* p* '.repeat(20000 * size) + 'models.json'],
  ['a {a,b}/ run', size => 'cp x ' + '{a,b}/'.repeat(30000 * size)],
]

describe("G11: long glob and brace lines naming Pi's budget file: the line check is linear", () => {
  for (const [label, shape] of GLOBS_AND_BRACES) {
    test(label, async () => expect(await growth(shape, line => requestsLine(line, PI_CWD))).toBeLessThan(GROWTH_BOUND))
  }
})

// The file tools: the test's hooks sit beneath the guard; reaching the tool means the guard let the call through.
const FILE_TOOLS = ['Write', 'Edit', 'MultiEdit', 'NotebookEdit'] as const
type ToolInput = { file_path?: string; notebook_path?: string; command?: string }
const world =(on: On, env: Record<string, string> = {}, cwd = 'C:/Work/App') => {
  const seen: string[] = []
  mock.env(on, { USERPROFILE: HOME, ...env })
  on('session.cwd', () => ({ value: cwd }))
  for (const tool of [...FILE_TOOLS, 'Read', 'Bash']) {
    on('tool.call', { tool } as never, (($: unknown, e: ToolInput) => {
      seen.push(`${tool} ${e.file_path ?? e.notebook_path ?? e.command}`)
      return { deny: 'reached the tool' }
    }) as never)
  }
  return seen
}
const fileCall = ($: { tool: { call: (e: never) => Promise<unknown> } }, tool: string, path: string) => {
  const key = tool === 'NotebookEdit' ? 'notebook_path' : 'file_path'
  return $.tool.call({ tool, [key]: path, content: '{}', old_string: 'a', new_string: 'b', edits: [], new_source: '' } as never) as Promise<{
    deny?: string
  }>
}
type Refuses = (path: string) => Promise<void>
const refusing = ($: Parameters<typeof fileCall>[0]): Refuses => async path => {
  for (const tool of FILE_TOOLS) {
    const said = (await fileCall($, tool, path)).deny ?? ''
    expect(said).toContain('guard G11')
    expect(said).toContain('Pi budget file')
    expect(said).toContain('sessions.py pi models budget')
  }
}
const LOCAL = 'C:/Users/Robin/AppData/Local'

describe("G11: Pi's budget file and the file tools", () => {
  test('SINTER_PI_STATE unset: the LOCALAPPDATA and ~/.local/state forms are refused, any spelling', async ($, on) => {
    const seen = world(on)
    for (const path of [
      `${LOCAL}/sinter/pi/models.json`,
      win('C:@Users@Robin@AppData@Local@sinter@pi@models.json'),
      'c:/users/robin/appdata/local/SINTER/PI/MODELS.JSON',
      `${LOCAL}/sinter/pi/x/../models.json`,
      `${LOCAL}/sinter/pi/models.json.`,
      `${LOCAL}/sinter/pi./models.json`,
      `${LOCAL}/cide/pi/models.json`, // an old install's state folder
      `${LOCAL}/sinter/pi/MODELS~1.JSO`,
      '~/.local/state/sinter/pi/models.json',
    ]) {
      await refusing($)(path)
    }
    expect(seen).toEqual([])
  })

  test('a Linux home and a relative path resolve before the check', async ($, on) => {
    const seen = world(on, { HOME: '/home/robin' }, '/home/robin/app')
    await refusing($)('/home/robin/.local/state/sinter/pi/models.json')
    await refusing($)('../.local/state/sinter/pi/models.json')
    expect(seen).toEqual([])
  })

  test('a session inside the state folder: the bare name', async ($, on) => {
    const seen = world(on, {}, `${LOCAL}/sinter/pi`)
    await refusing($)('models.json')
    await refusing($)('./x/../models.json')
    expect(seen).toEqual([])
  })

  test('SINTER_PI_STATE set: the file in that folder is refused', async ($, on) => {
    const seen = world(on, { SINTER_PI_STATE: 'D:/state/pi-test' })
    for (const path of [
      'D:/state/pi-test/models.json',
      win('d:@STATE@Pi-Test@Models.json'),
      'D:/state/pi-test/sub/../models.json',
      'D:/state/pi-test/models.json.',
      '/d/state/pi-test/models.json',
      // j437 review I1: the forms Windows opens as the same file
      win('@@?@D:@state@pi-test@models.json'),
      '//?/D:/state/pi-test/models.json',
      win('@@localhost@D$@state@pi-test@models.json'),
      'D:/state/pi-test/models.json::$DATA',
      win('@@?@UNC@127.0.0.1@d$@state@pi-test@models.json'),
      // j509: any host's admin share is that drive (G12 FR-M1's gap): the loopback range, `::1`, this machine's name
      win('@@127.0.0.2@D$@state@pi-test@models.json'),
      win('@@[::1]@D$@state@pi-test@models.json'),
      win('@@::1@D$@state@pi-test@models.json'),
      win('@@MYPC@D$@state@pi-test@models.json'),
      '//MYPC/d$/state/pi-test/models.json',
      win('@@?@UNC@MYPC@D$@state@pi-test@models.json'),
      win('@@.@D:@state@pi-test@models.json'),
      'D:/state/pi-test/models.json:x',
    ]) {
      await refusing($)(path)
    }
    expect(seen).toEqual([])
  })

  test('SINTER_PI_STATE in a prefixed form: compared as the plain folder', async ($, on) => {
    const seen = world(on, { SINTER_PI_STATE: win('@@?@D:@state@pi-test') })
    await refusing($)('D:/state/pi-test/models.json')
    await refusing($)(win('@@localhost@d$@state@pi-test@models.json'))
    expect(seen).toEqual([])
  })

  test('SINTER_PI_STATE on an admin share by the machine name: compared as the drive', async ($, on) => {
    const seen = world(on, { SINTER_PI_STATE: win('@@MYPC@D$@state@pi-test') })
    await refusing($)('D:/state/pi-test/models.json')
    expect(seen).toEqual([])
  })

  test('a session inside SINTER_PI_STATE: the bare name with a stream', async ($, on) => {
    const seen = world(on, { SINTER_PI_STATE: 'D:/state/pi-test' }, 'D:/state/pi-test')
    await refusing($)('models.json::$DATA')
    expect(seen).toEqual([])
  })

  test('SINTER_PI_STATE as a POSIX folder', async ($, on) => {
    const seen = world(on, { HOME: '/home/robin', SINTER_PI_STATE: '/srv/pistate' }, '/srv/app')
    await refusing($)('/srv/pistate/models.json')
    await refusing($)('../pistate/models.json')
    expect(seen).toEqual([])
  })

  test('other files, Pi agent folder models.json and every Read reach the tool', async ($, on) => {
    const seen = world(on, { SINTER_PI_STATE: 'D:/state/pi-test' })
    const allowed = [
      ['Write', `${LOCAL}/sinter/pi/ledger.json`],
      ['Write', 'C:/Users/Robin/.pi/agent/models.json'],
      ['Edit', 'C:/Work/App/models.json'],
      ['Write', 'models.json'],
      ['Write', 'D:/state/pi-test/ledger.json'],
      ['Write', 'D:/state/models.json'],
      ['Write', 'D:/state/pi-test/sub/models.json'],
      ['Write', 'D:/state/pi-test/models.json.bak:x'],
      ['Write', '//otherpc/share/state/pi-test/models.json'], // a share but an admin one
      ['Read', `${LOCAL}/sinter/pi/models.json`],
      ['Read', 'D:/state/pi-test/models.json'],
    ]
    for (const [tool, path] of allowed) await fileCall($, tool, path)
    expect(seen).toEqual(allowed.map(([tool, path]) => `${tool} ${path}`))
  })
})

// j509 review F5: a pure wildcard unit (`*`, a brace or extglob group read as `*`) counted as the state name, `pi` and
// `models.json` at once. End to end through the Bash tool; `@` is Bash's extglob here, a backslash only in the
// review's line.
const F5_REVIEW_LINE = win(
  'grep -n "R17@|R18" docs/2026-12-05-workspace-profiles-s1-plan.md | head -8; ' +
    'grep -rn -i "@*@*/@.claude/privacy.json" docs/ --include=*.md | grep -v "plan.md" | head -8',
)
const F5_RUNS = [
  'mkdir -p src/{a,b}/{c,d}',
  'mkdir -p src/{a,b}/{c,{d,e}}',
  'cp x src/*/*',
  F5_REVIEW_LINE,
  'cp x src/@(a|b)/@(c|d)',
]
const F5_REFUSED = [
  'cp x */*/*',
  'cp x ~/.local/state/*/*/models.json',
  'cp x ~/.local/state/sinter/pi/*',
  'cp x {sinter,x}/pi/models.json',
  'cp x sinter/{pi/models.json,x}',
  `python -c "open(os.path.join(x,'sinter','pi','models.json'),'w')"`, // a join's commas, no space
  'cp x ~/.local/state/@(sinter|x)/pi/models.json',
  'cp x ~/.local/state/sinter/pi/@(models.json|x)',
]
const bashCall = ($: Parameters<typeof fileCall>[0], command: string) =>
  $.tool.call({ tool: 'Bash', command } as never) as Promise<{ deny?: string }>

describe('G11 j509 F5: a wildcard unit stands for one name', () => {
  test('ordinary lines with brace groups or globs run', async ($, on) => {
    const seen = world(on)
    for (const command of F5_RUNS) {
      expect([command, (await bashCall($, command)).deny]).toEqual([command, 'reached the tool'])
    }
    expect(seen).toEqual(F5_RUNS.map(command => `Bash ${command}`))
  })
  test('a wildcard beside the state folder or the file is still refused', async ($, on) => {
    const seen = world(on)
    for (const command of F5_REFUSED) {
      const said = (await bashCall($, command)).deny ?? ''
      expect([command, said.includes('guard G11') && said.includes('Pi budget file')]).toEqual([command, true])
    }
    expect(seen).toEqual([])
  })
})

// j509 final review FR-I3: Git Bash makes `\\` a `\` (a Windows separator) and `\d` a `d`; neither the `\`-kept nor
// the `\`-dropped reading is that. A third reading as bash unescapes the line. `@` = a backslash.
const FR_I3_REFUSED = [
  'cp x sinter@@pi/mo@dels.json',
  'cp x sinter@@pi@@mo@dels.json',
  "cp x 'sinter@pi'/mo@dels.json",
  'cp x "sinter@@pi"/mo@dels.json',
  'cp x "sinter@@pi@@mo"@dels.json',
  'cp x sinter@pi@models.json',
  'cp x sinter/pi/mod@els.json',
]
describe('G11 j509 FR-I3: the line as bash unescapes it', () => {
  for (const command of FR_I3_REFUSED) {
    test(`refuses ${JSON.stringify(command)}`, () => refusedText(requestsLine(win(command), 'C:/Work/App') ?? ''))
  }
})

// j509 FR-I3 follow-up: Git Bash drops every raw CR before it reads a line, so `mo<CR>dels.json` is `models.json`; the
// bash reading drops them before it unescapes. `$'\r'` is decoded after the drop: a real CR, a blank to the reader.
const CR = String.fromCharCode(13)
describe('G11 j509: raw CRs in the bash reading', () => {
  test('a raw CR inside the name is dropped', () =>
    refusedText(requestsLine(`cp x sinter/pi/mo${CR}dels.json`, 'C:/Work/App') ?? ''))
  test('an ANSI-C CR still decodes to a real one', () =>
    refusedText(requestsLine(win("cp x sinter/pi/x$'@r'models.json"), 'C:/Work/App') ?? ''))
})
