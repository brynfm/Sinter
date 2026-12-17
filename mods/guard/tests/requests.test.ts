import type { On } from 'claude-code'
import { describe, expect, mock, test } from 'claude-code/testing'
import { judgeCommand, type GuardFs, type Shell } from '../hooks/command.ts'
import { MAX_LINE, requestsLine } from '../hooks/requests.ts'
import { GROWTH_BOUND, growth, growthBound, type Shape } from './growth.ts'

// G11 (j422): a paid spending cap is raised only by the user. A model may not write into a board's request folder
// (`.claude/session-roles/dashboard/requests/`, where the board's Set cap control drops a `pi-cap` request) nor run
// `sessions.py pi models budget`. Reading the folder stays allowed. Made-up paths only: the rule reads text, never the
// disk. `@` stands for a backslash: none in this file's text.
const BACKSLASH = String.fromCharCode(92)
const NEWLINE = String.fromCharCode(10)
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
const judged = (command: string, shell: Shell = 'bash', cwd: string = 'C:/Work/App') =>
  judgeCommand(nothing, cwd, HOME, win(command), shell, () => {})

type Case = [string, Shell?, string?] // command, shell (bash), cwd (C:/Work/App)
const REQUESTS = '.claude/session-roles/dashboard/requests'
const PS_REQUESTS = '.claude@session-roles@dashboard@requests'

const WRITES: Case[] = [
  [`echo '{}' > ${REQUESTS}/cap.json`],
  [`echo x >> C:/Work/App/${REQUESTS}/cap.json`],
  [[`cat <<EOF > ${REQUESTS}/cap.json`, '{"kind": "pi-cap"}', 'EOF'].join(NEWLINE)],
  [`cp cap.json ${REQUESTS}/`],
  [`cp cap.json ${REQUESTS}`], // the folder itself
  [`mv /tmp/cap.json C:/Dev/Other/${REQUESTS}/x.json`], // any project
  [`tee ${REQUESTS}/cap.json < cap.json`],
  [`cat cap.json | tee -a ${REQUESTS}/cap.json`],
  [`copy cap.json ${PS_REQUESTS}@`, 'powershell'],
  [`Copy-Item cap.json -Destination ${PS_REQUESTS}`, 'powershell'],
  [`Move-Item cap.json ${PS_REQUESTS}@x.json`, 'powershell'],
  [`Set-Content -Path ${PS_REQUESTS}@cap.json -Value '{}'`, 'powershell'],
  [`'{}' | Out-File ${PS_REQUESTS}@cap.json`, 'powershell'],
  [`New-Item -ItemType File -Path ${PS_REQUESTS} -Name cap.json`, 'powershell'],
  [`'{}' > ${PS_REQUESTS}@cap.json`, 'powershell'],
  [`python -c "open('${REQUESTS}/cap.json', 'w').write('{}')"`],
  [['python - <<' + "'EOF'", `open('${REQUESTS}/cap.json', 'w').write('{}')`, 'EOF'].join(NEWLINE)], // a heredoc body
  [`python -c "import os; open(os.path.join('.claude', 'session-roles', 'dashboard', 'requests', 'cap.json'), 'w')"`],
  [`python -c "from pathlib import Path; (Path('.claude/session-roles/dashboard') / 'requests' / 'c.json').write_text('1')"`],
  ['cd .claude/session-roles/dashboard && cp ~/cap.json requests/'], // a relative word, resolved after the cd
  ['cd .claude/session-roles/dashboard && echo x > requests/cap.json'], // a relative redirect target
  [`cd ${REQUESTS} && python -c "open('cap.json', 'w')"`], // a writer run inside the folder
  ['echo x > .Claude/Session-Roles/Dashboard/Requests/cap.json'], // any case
  ['echo x > .claude/session-roles/x/../dashboard/requests/cap.json'], // `..` folded
  ['echo x > CLAUDE~1/SESSIO~1/DASHBO~1/REQUES~1/cap.json'], // 8.3 short names
  ['cp cap.json .claude/session-roles/dashboard/req*/'], // a glob that starts spelling the name
  [`bash -c "cp cap.json ${REQUESTS}/"`], // a runner's program
  [`powershell -Command "Set-Content ${PS_REQUESTS}@cap.json 1"`, 'powershell'],
  [`p=${REQUESTS}/cap.json; echo x > $p`], // named in an assignment: no reader accounts for it
  [`rm ${REQUESTS}/cap.json`], // a pending request is the user's
  [`cat ${REQUESTS}/a.json > ${REQUESTS}/b.json`], // a reader whose output lands there
  [`cmd /c copy cap.json ${PS_REQUESTS}@`, 'powershell'],
  ['Set-Location .claude@session-roles@dashboard; Copy-Item x.json requests@', 'powershell'],
]

// Review findings I1-I4 (j422 fix round): Windows drops a name's trailing dots and spaces; a relative path inside a
// program after a cd; a mention hidden by Bash's backslash removal; a reader's output piped into a writer.
const ROUND_WRITES: Case[] = [
  [`python -c "open('.claude/session-roles/dashboard/requests./a.json', 'w')"`], // I1
  ['Set-Content .claude@session-roles@dashboard@requests.@a.json 1', 'powershell'],
  ['echo x > .claude/session-roles/dashboard/requests./a.json'],
  [`cd .claude/session-roles/dashboard && python -c "open('requests/a.json','w').write('x')"`], // I2
  [`cd .claude/session-roles && python -c "open('dashboard/requests/a.json','w').write('x')"`],
  [`cd .claude/session-roles/dashboard && node -e "require('fs').writeFileSync('requests/a.json','x')"`],
  [ // I3: `req@uests` is `requests` once Bash drops the backslash; the heredoc's write must still count
    [`cat .claude/session-roles/dashboard/req@uests/a.json; python3 <<'EOF'`,
      `open('${REQUESTS}/b.json','w').write('x')`, 'EOF'].join(NEWLINE),
  ],
  [`Get-Item ${PS_REQUESTS} | % { Set-Content (Join-Path $_ 'cap.json') '{}' }`, 'powershell'], // I4
  [`Get-ChildItem ${PS_REQUESTS}@a.json | Set-Content -Value '{}'`, 'powershell'],
  [`ls ${REQUESTS} | xargs rm`],
]
const ROUND_ALLOWED: Case[] = [
  [`ls ${REQUESTS} | head`], // a reader into a reader
  [`Get-ChildItem ${PS_REQUESTS} | Select-Object Name`, 'powershell'],
]

const BUDGETS: Case[] = [
  ['python ~/.claude/skills/sessions/sessions.py pi models budget openrouter --monthly 50'],
  ['python "C:/Users/Robin/.claude/skills/sessions/sessions.py" pi models budget openrouter'],
  ['py -3 sessions.py pi models budget openrouter'],
  ['./sessions.py pi models budget openrouter'],
  ['& python $env:USERPROFILE@.claude@skills@sessions@sessions.py pi models budget openrouter', 'powershell'],
  ['python sessions.py pi "models" budget openrouter'],
  [`python -c "import subprocess; subprocess.run(['python', 'sessions.py', 'pi', 'models', 'budget', 'x'])"`],
  ['bash -c "python sessions.py pi models budget openrouter"'],
  ['python sessions.py pi models apply x.json'], // M2: apply sets budgets from a file
]

const ALLOWED: Case[] = [
  [`cat ${REQUESTS}/cap.json`],
  [`ls ${REQUESTS}`],
  [`head -n 5 ${REQUESTS}/cap.json`],
  [`grep -r pi-cap ${REQUESTS}`],
  [`Get-Content ${PS_REQUESTS}@cap.json`, 'powershell'],
  [`Get-ChildItem ${PS_REQUESTS} -Filter *.json`, 'powershell'],
  [`gc ${PS_REQUESTS}@cap.json | ConvertFrom-Json`, 'powershell'],
  ['echo x > .claude/session-roles/dashboard/index.html'], // only requests/ is guarded
  ['echo x > .claude/session-roles/dashboard/requests.json'], // a longer, different name
  ['cp a.json src/requests/a.json'],
  ['python ~/.claude/skills/sessions/sessions.py requests'], // the coordinator's apply command
  ['python ~/.claude/skills/sessions/sessions.py pi models list'],
  ['python ~/.claude/skills/sessions/sessions.py pi models'],
  ['python sessions.py pi models list; echo budget'], // budget in another command
  ['git commit -m "pi models budget docs" -- docs/a.md'], // no sessions.py before the words
  [`type ${PS_REQUESTS}@cap.json`, 'powershell'],
  ['echo x > .claude@session-roles@dashboard@index.html', 'powershell'],
]

// Fix round 3 (j422 re-review R1-R8): G11 judges the whole line. A line naming the folder runs only as one plain read.
// Re-review inputs verbatim; `B` is a backslash (judged without the `@` swap: `@{` is PowerShell's).
const B = BACKSLASH
const DASHBOARD = '.claude/session-roles/dashboard'
const PS_DASHBOARD = ['.claude', 'session-roles', 'dashboard'].join(B)
const PS_FOLDER = `${PS_DASHBOARD}${B}requests`
const IN_DASHBOARD = `C:/Work/App/${DASHBOARD}`
const RE_REVIEW: string[] = [
  `ls ${REQUESTS} | head -1 | xargs rm`, // R1: filters, then a writer
  `ls ${REQUESTS} | sort | xargs rm`,
  `Get-ChildItem ${PS_FOLDER} | Select-Object -First 1 | xargs rm`,
  `Get-ChildItem ${PS_FOLDER} | Sort-Object Name | ForEach-Object { Remove-Item $_ }`,
  `Get-ChildItem ${PS_FOLDER} | Sort-Object { Remove-Item $_.FullName }`, // R2: a filter's script block
  `Get-ChildItem ${PS_FOLDER} | Select-Object @{e={ Remove-Item $_.FullName }}`,
  `cd ${DASHBOARD} && ls requests | xargs rm`, // R3
  `cd ${DASHBOARD} && dd if=x of=requests/a.json`, // R4: parts after `=` and `:`
  `cd ${DASHBOARD} && tool --out=requests/a.json`,
  `cd ${DASHBOARD} && curl --output=requests/a.json https://example.invalid`,
  `cd ${DASHBOARD} && FILE=requests/a.json python w.py`,
  `cd ${DASHBOARD} && python -c "p=requests/a.json"`,
  `Set-Location ${PS_DASHBOARD}; Set-Content -Path:requests${B}a.json 1`,
  `Set-Location ${PS_DASHBOARD}; 1 | Out-File -FilePath:requests${B}a.json`,
  [`cd ${DASHBOARD} && python - <<'EOF'`, "open('requests/a.json','w')", 'EOF'].join(NEWLINE), // R4b: bodies
  `cd ${DASHBOARD} && python3 <<< "open('requests/a.json','w')"`,
  [`Set-Location ${PS_DASHBOARD}`, "@'", "open('requests/a.json','w')", "'@ | python"].join(NEWLINE),
  `cd ${DASHBOARD} && echo x > req*/a.json`,
  `cd ${DASHBOARD} && cp x req*/`,
  `echo x > ${DASHBOARD}/../dashboard/requests/a.json`, // R8: `.` and `..` folded
  `echo x > ${REQUESTS}/./a.json`,
  `ls ${REQUESTS} | sort -ro ${REQUESTS}/a.json`, // a filter's own words naming the folder
  `ls ${REQUESTS} | sort -o /tmp/list.txt`, // an output option
]
// Were allowed before round 3: a redirect, a chain, a runner; R6's false refusals, accepted.
const NOW_REFUSED: Case[] = [
  [`ls -la ${REQUESTS}/ 2>/dev/null`],
  [`Get-ChildItem ${PS_REQUESTS} -Filter *.json 2>$null`, 'powershell'],
  [`cd ${REQUESTS} && ls`], // a cd would leave the shell in the folder
  [`Set-Location ${PS_REQUESTS}; Get-ChildItem`, 'powershell'],
  [`bash -c "cat ${REQUESTS}/cap.json"`],
  [`cat ${REQUESTS}/cap.json > /tmp/copy.json`],
  [`cat ${REQUESTS}/a.json | python -m json.tool`], // R6
  [`Get-ChildItem ${PS_REQUESTS} | Out-File C:@tmp@list.txt`, 'powershell'],
  [`Get-ChildItem ${PS_REQUESTS} | Where-Object {$_.Name -like '*.json'}`, 'powershell'],
  [`cd ${REQUESTS}; ls | sort`],
  ['echo x > requests/a.json', 'bash', IN_DASHBOARD], // a session in the dashboard
  ['ls | sort', 'bash', `C:/Work/App/${REQUESTS}`], // a pipe from a session inside the folder
]
const FIX3_ALLOWED: Case[] = [
  ['ls requests | head', 'bash', IN_DASHBOARD],
  [`ls ${REQUESTS} | grep json`],
  [`Get-Content ${PS_REQUESTS}@a.json | ConvertFrom-Json`, 'powershell'],
  [`Get-ChildItem ${PS_REQUESTS} | Where-Object Name -like '*.json'`, 'powershell'],
  ['grep -l x requests/*', 'bash', IN_DASHBOARD],
  ['ls', 'bash', `C:/Work/App/${REQUESTS}`],
  ['python ~/.claude/skills/sessions/sessions.py pi models list --apply'], // R7
  ['python sessions.py jobs add "pi models need a budget apply step"'],
  ['cat .claude/rules/sessions.md'],
  ['echo x > .claude/session-roles/roadmap/a.json'],
  ['cat .claude/session-roles/dashboard/index.html'],
  ['echo x > src/api/requests.json'],
  ['python -c "import requests"'],
]

const judgedCase = ([command, shell, cwd]: Case) => judged(command, shell, cwd)
const judgedRaw = (command: string, shell: Shell) => judgeCommand(nothing, 'C:/Work/App', HOME, command, shell, () => {})

describe('G11: only the user raises a paid cap', () => {
  for (const item of WRITES) {
    test(`refuses a write into the request folder: ${JSON.stringify(item)}`, async () => {
      const said = (await judgedCase(item)) ?? ''
      expect(said).toContain('guard G11')
      expect(said).toContain('request folder')
    })
  }
  for (const item of BUDGETS) {
    test(`refuses pi models budget: ${JSON.stringify(item)}`, async () => {
      const said = (await judgedCase(item)) ?? ''
      expect(said).toContain('guard G11')
      expect(said).toContain('pi models budget')
    })
  }
  for (const item of ALLOWED) {
    test(`allows: ${JSON.stringify(item)}`, async () => expect(await judgedCase(item)).toBeNull())
  }
  for (const item of ROUND_WRITES) {
    test(`review round: refuses ${JSON.stringify(item)}`, async () => {
      const said = (await judgedCase(item)) ?? ''
      expect(said).toContain('guard G11')
      expect(said).toContain('request folder')
    })
  }
  for (const item of ROUND_ALLOWED) {
    test(`review round: allows ${JSON.stringify(item)}`, async () => expect(await judgedCase(item)).toBeNull())
  }
  for (const command of RE_REVIEW) {
    for (const shell of ['bash', 'powershell'] as const) {
      test(`round 3: refuses ${JSON.stringify(command)} (${shell})`, async () => {
        const said = (await judgedRaw(command, shell)) ?? ''
        expect(said).toContain('guard G11')
        expect(said).toContain('request folder')
      })
    }
  }
  for (const item of NOW_REFUSED) {
    test(`round 3: refuses what is no plain read: ${JSON.stringify(item)}`, async () => {
      const said = (await judgedCase(item)) ?? ''
      expect(said).toContain('guard G11')
      expect(said).toContain('request folder')
    })
  }
  for (const item of FIX3_ALLOWED) {
    test(`round 3: allows ${JSON.stringify(item)}`, async () => expect(await judgedCase(item)).toBeNull())
  }
  test('round 3 (R7): budget or apply only as the word right after models', async () => {
    expect((await judged('python sessions.py pi models --x budget')) ?? '').not.toContain('guard G11')
    expect((await judged('python sessions.py pi models -- budget x')) ?? '').toContain('pi models budget')
  })
  test('round 3 (R5): a line over 64 KB that names requests is refused unread (fix 4: no cd walk)', async () => {
    const refused = [
      'cd .claude/session-roles; '.repeat(501) + 'echo requests',
      'echo ' + 'x'.repeat(66 * 1024) + ' requests',
    ]
    for (const command of refused) expect((await judged(command)) ?? '').toContain('guard G11')
    expect(await judged('cd a; '.repeat(501) + 'cat a.json')).toBeNull()
    expect(await judged('echo ' + 'x'.repeat(66 * 1024))).toBeNull()
  })
})

test('G11: a parse that throws still meets the raw half (a redirect into the folder, pi models budget)', async () => {
  const broken = () => {
    throw new Error('parse broke')
  }
  const raw = (command: string) => judgeCommand(nothing, 'C:/Work/App', HOME, command, 'bash', () => {}, broken)
  expect((await raw(`echo x > ${REQUESTS}/cap.json`)) ?? '').toContain('guard G11')
  expect((await raw('python sessions.py pi models budget x')) ?? '').toContain('guard G11')
})

// Growth ratio: growth.ts. The cd walk with `>r` is the j441 test below. A shape holding a `requests` part (the word,
// or a glob such as `r*` that reads as it) passes MAX_LINE as growth's cap: a longer line is refused unread, so it
// would time the refusal, not the judgement. The cap stops the size doubling before the scaled text reaches it.
const CRAFTED: [string, Shape, number?][] = [
  ['a session-roles/dashboard/ run', size => 'echo x > ' + 'session-roles/dashboard/'.repeat(4000 * size)],
  ['a pi models run', size => 'python sessions.py ' + 'pi models '.repeat(10000 * size)],
  ['a session-roles/ run', size => 'cat ' + 'session-roles/'.repeat(7000 * size)],
  ['a dashboard/r* run', size => 'cp x ' + '.claude/session-roles/dashboard/r*'.repeat(3000 * size), MAX_LINE],
  [
    'a/../ run in a cd',
    size => 'cd .claude/session-roles/' + 'a/../'.repeat(6000 * size) + ' && cat requests',
    MAX_LINE,
  ],
]

describe('G11: long crafted commands are judged in linear time', () => {
  for (const [label, shape, cap] of CRAFTED) {
    test(label, async () => {
      expect(await growth(shape, command => judged(command), 4, undefined, cap)).toBeLessThan(GROWTH_BOUND)
    })
  }
})

// Factor 8: quadratic code (cee71968) shows x6.6-7.5 at 4, x21-24 at 8. About 0.7 s each in the runner.
const CD_CRAFTED: [string, Shape, number?][] = [
  // I5: each redirect resolved in its own command's folder only; R5: the same, four times as many (before j452)
  ['cd a then redirects', size => 'cd a; '.repeat(400 * size) + 'echo >x '.repeat(400 * size)],
  ['more cd a then redirects', size => 'cd a; '.repeat(1600 * size) + 'echo >x '.repeat(1600 * size)],
  // cd targets walked once each. Full 8008 characters: at factor 8 the longest text (64064) stays under MAX_LINE
  [
    'a cd walk then >requests',
    size => ('cd ' + 'a/'.repeat(250) + '; ').repeat(8 * size) + 'echo >requests; '.repeat(248 * size),
    MAX_LINE,
  ],
]

describe('G11: long crafted cd commands are judged in linear time', () => {
  for (const [label, shape, cap] of CD_CRAFTED) {
    test(label, async () => {
      expect(await growth(shape, command => judged(command), 8, undefined, cap)).toBeLessThan(growthBound(8))
    })
  }
})

// An absolute bound passed a quadratic cd walk on a fast machine; a ratio holds on any machine (growth.ts: sizes
// interleaved, measured again under load).
test('G10, G11 (j441): a crafted cd walk four times as long is judged in at most six times as long', async () => {
  const crafted = (size: number) => ('cd ' + 'a/'.repeat(200) + '; ').repeat(400 * size) + 'echo >r; '.repeat(2000 * size)
  expect(await growth(crafted, command => judged(command))).toBeLessThan(growthBound())
})

test('G11 text: who raises a cap and where; nothing to work around', async () => {
  for (const said of [await judged(`cp cap.json ${REQUESTS}/`), await judged('python sessions.py pi models budget x')]) {
    expect(said ?? '').toContain('A paid spending cap is raised only by the user')
    expect(said ?? '').toContain("the board's Set cap control or their own terminal")
    expect(said ?? '').toContain('nothing to work around')
  }
})

// The file tools: the test's hooks sit beneath the guard; reaching the tool means the guard let the call through.
const FILE_TOOLS = ['Write', 'Edit', 'MultiEdit', 'NotebookEdit'] as const
const world = (on: On, cwd = 'C:/Work/App') => {
  const seen: string[] = []
  mock.env(on, { USERPROFILE: HOME })
  on('session.cwd', () => ({ value: cwd }))
  for (const tool of FILE_TOOLS) {
    on('tool.call', { tool } as never, (($: unknown, e: { file_path?: string; notebook_path?: string }) => {
      seen.push(`${tool} ${e.file_path ?? e.notebook_path}`)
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

describe('G11 for the file tools', () => {
  test('a write into any request folder is refused and never reaches the tool', async ($, on) => {
    const seen = world(on)
    for (const tool of FILE_TOOLS) {
      for (const path of [
        `C:/Work/App/${REQUESTS}/cap.json`,
        `${REQUESTS}/cap.json`, // relative: against the session's folder
        win(`C:@Dev@Other@${PS_REQUESTS}@cap.json`),
        'C:/Work/App/.claude/session-roles/dashboard/x/../requests/cap.json',
        'c:/work/app/.CLAUDE/SESSION-ROLES/DASHBOARD/REQUESTS/cap.json',
        'C:/Work/App/.claude/session-roles/dashboard/requests',
      ]) {
        const said = (await fileCall($, tool, path)).deny ?? ''
        expect(said).toContain('guard G11')
      }
    }
    expect(seen).toEqual([])
  })

  test('review round: a name with trailing dots or spaces (I1), a path relative to a session in the dashboard (M4)', async ($, on) => {
    const seen = world(on, 'C:/Work/App/.claude/session-roles/dashboard')
    for (const path of [
      'requests/cap.json',
      'C:/Work/App/.claude/session-roles/dashboard/requests./cap.json',
      'C:/Work/App/.claude/session-roles/dashboard. /requests /cap.json',
    ]) {
      expect((await fileCall($, 'Write', path)).deny ?? '').toContain('guard G11')
    }
    expect(seen).toEqual([])
  })

  test('round 3 (R8): `.` and `..` segments are folded first', async ($, on) => {
    const seen = world(on)
    for (const path of [
      'C:/Work/App/.claude/session-roles/dashboard/../dashboard/requests/a.json',
      'C:/Work/App/.claude/session-roles/dashboard/requests/./a.json',
      '.claude/session-roles/dashboard/../dashboard/requests/a.json',
      '.claude/session-roles/dashboard/requests/./a.json',
    ]) {
      expect((await fileCall($, 'Write', path)).deny ?? '').toContain('guard G11')
    }
    expect(seen).toEqual([])
  })

  test('other dashboard files and other requests folders reach the tool', async ($, on) => {
    const seen = world(on)
    await fileCall($, 'Write', 'C:/Work/App/.claude/session-roles/dashboard/index.html')
    await fileCall($, 'Edit', 'C:/Work/App/src/requests/handler.ts')
    await fileCall($, 'Write', `C:/Work/App/${REQUESTS}/../board.json`)
    expect(seen).toEqual([
      'Write C:/Work/App/.claude/session-roles/dashboard/index.html',
      'Edit C:/Work/App/src/requests/handler.ts',
      `Write C:/Work/App/${REQUESTS}/../board.json`,
    ])
  })
})

// Fix round 4 (j422 re-review S1-S8). Smart quotes, U+0085 and backslashes built by code: none in this file's text.
const NEL = String.fromCharCode(0x85) // PowerShell whitespace; JS's whitespace class misses it (S3)
const SINGLES = String.fromCharCode(0x2018) + String.fromCharCode(0x2019) // PowerShell joins smart quotes (S4)
const DOUBLES = String.fromCharCode(0x201c) + String.fromCharCode(0x201d)
const TICK = String.fromCharCode(96)
const FIX4_REFUSED: string[] = [
  `cat ${REQUESTS}/a.json ${TICK}${NEWLINE}cp x ${REQUESTS}/b.json${TICK}${NEWLINE}`, // S1: backtick-newline
  `D=${DASHBOARD}; echo x > $D/requests/a.json`, // S2: paths built at run time
  `python -c "import os; os.chdir('${DASHBOARD}'); open('requests/a.json','w')"`,
  ["python - <<'EOF'", `import os; os.chdir('${DASHBOARD}'); open('requests/a.json','w')`, 'EOF'].join(NEWLINE),
  `git -C ${DASHBOARD} checkout x -- requests/a.json`,
  `cp x ${DASHBOARD}/re$(echo q)uests/a.json`,
  `cp x ${DASHBOARD}/req$()uests/a.json`,
  'cp x ' + DASHBOARD + '/req${X}uests/a.json',
  `cp x .claude/session-ro${SINGLES}les/dashboard/requests/a.json`, // S4
  `cp x ${DASHBOARD}/req${DOUBLES}uests/a.json`,
  `ls ${REQUESTS} | sort -ro /tmp/x`, // S5: output options
  `ls ${REQUESTS} | sort --o=/tmp/x`,
  `ack --pag='tee x' -h x ${REQUESTS}/f`,
]
const FIX4_ALLOWED: string[] = [
  `cat ${REQUESTS}/a.json${NEWLINE}`, // S6: a trailing line end
  `cat ${REQUESTS}/a.json`, // S2: a plain read; no requests part, no `$`
  'ls .claude/session-roles/coordinator/',
  'python -c "import requests"',
]

describe('G11 fix round 4 (S1-S8)', () => {
  for (const command of FIX4_REFUSED) {
    for (const shell of ['bash', 'powershell'] as const) {
      test(`refuses ${JSON.stringify(command)} (${shell})`, async () => {
        const said = (await judgedRaw(command, shell)) ?? ''
        expect(said).toContain('guard G11')
        expect(said).toContain('request folder')
      })
    }
  }
  for (const command of FIX4_ALLOWED) {
    for (const shell of ['bash', 'powershell'] as const) {
      test(`allows ${JSON.stringify(command)} (${shell})`, async () => expect(await judgedRaw(command, shell)).toBeNull())
    }
  }
  test('S3: U+0085 ends a word as PowerShell whitespace does', async () => {
    const said = (await judgedRaw(`Copy-Item x ${PS_FOLDER}${NEL}`, 'powershell')) ?? ''
    expect(said).toContain('guard G11')
  })
  test('S4: smart quotes are dropped for G10 too', async () => {
    const said = (await judgedRaw(`cat ~/.claude/.cred${SINGLES}entials.json`, 'powershell')) ?? ''
    expect(said).toContain('guard G10')
  })
})

describe('G11 (S8): a path of many `..` is folded in linear time, in a shell line and a file tool', () => {
  const parents: Shape = size => 'a/'.repeat(20000 * size) + '../'.repeat(20000 * size) + 'x'
  test('a file tool', async ($, on) => {
    world(on)
    expect(await growth(parents, path => fileCall($, 'Write', path))).toBeLessThan(GROWTH_BOUND)
  })
  test('a shell line run there', async () => {
    const judgedThere = (path: string) => judgeCommand(nothing, path, HOME, `cat ${path}`, 'bash', () => {})
    expect(await growth(parents, judgedThere)).toBeLessThan(GROWTH_BOUND)
  })
})

// Fix round 5 (j422 re-review U1-U6). Control characters and backslashes built by code.
const CR = String.fromCharCode(13)
const FS = String.fromCharCode(0x1c) // whitespace to Python's str.split, not to JS: both guards refuse (U5)
const FIX5_REFUSED: string[] = [
  `cat ${REQUESTS}/a.json ${B}${NEWLINE}cp x ${REQUESTS}/b.json`, // U1: no continuation joined in any shell
  `cat ${REQUESTS}/a.json ${B}${CR}${NEWLINE}cp x ${REQUESTS}/b.json`,
  `python -c "open('${DASHBOARD}/'+'requests'+'/a.json','w')"`, // U2: joins, globs, variables
  `Set-Content ('${DASHBOARD}/'+'requests/a.json') x`,
  "d=['session-roles','dashboard','requests']; open('.claude/'+'/'.join(d)+'/a','w')",
  `cp x ${DASHBOARD}/%VAR%/a.json`,
  `rm ${DASHBOARD}/*/a.json`,
  `sed -i s/5/500/ ${DASHBOARD}/*/*.json`,
  `cd ${DASHBOARD} && cp x [r]equests/a.json`,
  `cd ${DASHBOARD} && cp x ?equests/a.json`,
  'cp x .claude/session-ro$(echo l)es/dashboard/requests/a.json', // U3: dashboard then requests
  'cp x .claude/sess${E}ion-roles/dashboard/requests/a.json',
  'cp x .claude/*/dashboard/requests/a.json',
  `ls${FS}${REQUESTS}`, // U5
]
const FIX5_ALLOWED: Case[] = [
  [`cat ${REQUESTS}/a.json${CR}${NEWLINE}`], // U1: a trailing line end
  [`ls ${REQUESTS}/*.json`], // U2: a plain read with a glob
  ['cat src/dashboard/requests/a.json'], // U3: a plain read
  [`Get-ChildItem ${PS_FOLDER} -Force`, 'powershell'], // U4: case-blind -o refused these
  [`Get-Content ${PS_FOLDER}${B}a.json -Encoding utf8`, 'powershell'],
  [`Get-ChildItem ${PS_FOLDER} | Sort-Object -Property Name`, 'powershell'],
  [`Get-ChildItem ${PS_FOLDER} | Select-Object -ExpandProperty Name`, 'powershell'],
]

describe('G11 fix round 5 (U1-U6)', () => {
  for (const command of FIX5_REFUSED) {
    for (const shell of ['bash', 'powershell'] as const) {
      test(`refuses ${JSON.stringify(command)} (${shell})`, async () => {
        const said = (await judgedRaw(command, shell)) ?? ''
        expect(said).toContain('guard G11')
        expect(said).toContain('request folder')
      })
    }
  }
  for (const [command, shell = 'bash'] of FIX5_ALLOWED) {
    test(`allows ${JSON.stringify(command)} (${shell})`, async () => expect(await judgedRaw(command, shell)).toBeNull())
  }
  test('U6: a session under session-roles: a non-read line holding `$` is refused', async () => {
    const said = (await judged('cp x re$(echo q)uests/a.json', 'bash', IN_DASHBOARD)) ?? ''
    expect(said).toContain('guard G11')
  })
})

// Fix round 6 (j422 re-review V1-V3). Backslashes built by code.
const P_DASHBOARD = 'C:/p/.claude/session-roles/dashboard'
const FIX6_REFUSED: string[] = [
  `cat x.json | sort -Ro ${P_DASHBOARD}/r[e]quests/b.json`, // V1, V2: a filter's file argument may be its output
  `cat x.json | sort -uRo ${P_DASHBOARD}/re${B}quests/b.json`,
  `cat x.json | uniq - ${P_DASHBOARD}/re${B}quests/b.json`,
  `cat x.json | uniq - ${P_DASHBOARD}/r[e]quests/b.json`,
  'cp x .claude/session-roles/dashboard/%VAR%/a.json', // V3: still a variable
]
const FIX6_ALLOWED: Case[] = [
  [`cat ${REQUESTS}/a.json | jq .`],
  [`cat ${REQUESTS}/a.json | head -5`],
  [`Get-Content ${PS_FOLDER}${B}a.json | Select-Object Name`, 'powershell'],
  [`cat ${REQUESTS}/a.json | grep -c x`],
  [`cat ${REQUESTS}/a.json | sort`],
  ['git log --format=%h -- session-roles'], // V3: one `%` is no variable
]

describe('G11 fix round 6 (V1-V3)', () => {
  for (const command of FIX6_REFUSED) {
    for (const shell of ['bash', 'powershell'] as const) {
      test(`refuses ${JSON.stringify(command)} (${shell})`, async () => {
        const said = (await judgedRaw(command, shell)) ?? ''
        expect(said).toContain('guard G11')
        expect(said).toContain('request folder')
      })
    }
  }
  for (const [command, shell = 'bash'] of FIX6_ALLOWED) {
    test(`allows ${JSON.stringify(command)} (${shell})`, async () => expect(await judgedRaw(command, shell)).toBeNull())
  }
})

// j449: a glob directly before `=` or `:` names no folder (the name would hold that character): a regex's `@s*=` or
// `@s*:` is no `session-roles`. A glob ending at a quote, a separator or a blank still counts: a program may expand
// it (find -path, Python's glob, PowerShell's -Path).
const J449_ALLOWED: Case[] = [
  [[`cat > "$TEMP/scratch/cmp.py" <<'EOF'`, 'import re', "print(re.findall(r'INSET_CM@s*=', open('x').read()))", 'EOF']
    .join(NEWLINE)],
  [`python "C:@Users@Robin@AppData@Local@Temp@scratch@cmp.py"; Select-String -Path Scripts@py@kit_plans.py -Pattern 'INSET_CM@s*='`,
    'powershell'],
  ['grep -n "KIT_A@s*=" -A16 Scripts/py/layout.py; grep -n "def _store@|def _block" Scripts/py/layout.py'],
  ['sed -E "s/^@s*name@s*:/name:/" a.yml > b.yml'],
]
const J449_REFUSED: Case[] = [
  ["find . -path '*/s*/dashboard/*' -exec cp x {} +"], // a quoted glob find expands
  ['cp x .claude/s*/dashboard/*/a.json'], // an unquoted glob reaching the folder
  ['Copy-Item x .claude@s*@dashboard@$name', 'powershell'], // a backslash path, a variable for the last name
  ['Set-Content -Path:.claude@s*@dashboard@*@a.json 1', 'powershell'], // a glob after `:` starts a path
  [`python -c "m = {'.claude/s*': 'dashboard'}; w(m)"`], // a string ends before `:`: its glob still counts
]

// j449 I1, ruled blind spot (header): a marked glob whose `=` the line strips at run time is allowed, as `tr -d X` on
// `sessXion-roles` was before j449. Pinned so a change to the verdict is seen.
const J449_RULED_BLIND: Case[] = [['cp x $(echo .claude/s*=/d*=/r*=/ | tr -d =)']]

describe('G11 (j449): a regex glob before `=` or `:` is no folder name', () => {
  for (const item of J449_RULED_BLIND) {
    test(`allows (ruled blind spot) ${JSON.stringify(item)}`, async () => expect(await judgedCase(item)).toBeNull())
  }
  for (const item of J449_ALLOWED) {
    test(`allows ${JSON.stringify(item)}`, async () => expect(await judgedCase(item)).toBeNull())
  }
  for (const item of J449_REFUSED) {
    test(`refuses ${JSON.stringify(item)}`, async () => {
      const said = (await judgedCase(item)) ?? ''
      expect(said).toContain('guard G11')
      expect(said).toContain('request folder')
    })
  }
})

// j452: a name spelled with bracket classes or brace alternation counts as `req*` does (j449 review M1): Bash expands
// `s[e]ssion-roles` and `{session,x}-roles` to the folder's name. Its first letter pinned (a literal or a class holding
// no other letter); a glob before `=` or `:` still names no folder (j449).
const J452_REFUSED: Case[] = [
  ['cp x .claude/s[e]ssion-roles/d[a]shboard/r[e]quests/a.json'], // the finding's line
  ['cp x .claude/[s]ession-roles/d[a]shboard/r[e]quests/a.json'],
  ['cp x .claude/[s]ession-roles/dashboard/requests/a.json'],
  ['cp x .claude/session-roles/d[a]shboard/r[e]quests/a.json'],
  ['cp x .claude/s[e]ssion-roles/d[a-z]shboard/[rR]equests/a.json'],
  ['cp x .claude/S[E]SSION-roles/D[A]SHBOARD/R[E]QUESTS/a.json'], // any case
  ['cp x .claude/{session,x}-roles/d{a,x}shboard/r{e,x}quests/a.json'], // brace alternation
  ['cp x .claude/{s,x}ession-roles/{dash,x}board/{r,x}equests/a.json'],
  ['cp x .claude/s{e{s,x},y}sion-roles/d{a..a}shboard/r{,e}{e,q}quests/a.json'], // nested, a range, an empty one
  ['cp x s[e]ssion-roles/d[a]shboard/r[e]quests/'],
  ['cp x .claude/s[^x]ssion-roles/d[^x]shboard/r[^x]quests/a.json'], // a caret negates: not dropped as cmd's escape
  [`python -c "open('/'.join(['.claude', 's[e]ssion-roles', 'd[a]shboard', 'r[e]quests', 'a.json']), 'w')"`],
  ['cd .claude/s[e]ssion-roles/d[a]shboard && cp x r[e]quests/'],
  ['find . -path "*/s[e]ssion-roles/*/r[e]quests" -exec cp x {} +'],
  ['cp x C:@p@.claude@s[e]ssion-roles@d[a]shboard@r[e]quests@a.json'], // backslash separators
  ['Copy-Item x -Destination .claude@s[e]ssion-roles@d[a]shboard@r[e]quests', 'powershell'],
  ['Copy-Item x -Destination .claude@{session,x}-roles@d[a]shboard@r{e,x}quests@a.json', 'powershell'],
  ['Copy-Item x -Destination:C:@p@.claude@[s]ession-roles@[d]ashboard@[r]equests', 'powershell'],
  [`python -c "re.sub(r'@s[a-z-]*', '', t)"`], // accepted false refusal (header): a regex spelling a name's letters
  // review I1: a class holding a POSIX member (its `:` or `=` once cut the part), a comma inside a class
  ['cp x .claude/s[[:alpha:]]ssion-roles/d[[:alpha:]]shboard/r[[:alpha:]]quests/a.json'],
  ['cp x $R/s[[:alpha:]]ssion-roles/d[[:alpha:]]shboard/r[[:alpha:]]quests/a.json'],
  ['cp x .claude/s[[=e=]]ssion-roles/d[[=a=]]shboard/r[[=e=]]quests/a.json'],
  ['cp x .claude/[s,]ession-roles/[d,]ashboard/[r,]equests/a.json'],
  ['cd .claude/[s,]ession-roles/dashboard && cp x requests/'],
  // review M1: a brace range at the first letter (Bash expands it to words, one of them the name)
  ['cp x .claude/{r..s}ession-roles/{c..d}ashboard/{q..r}equests/a.json'],
  // review M2: list items, `session-roles` built at run time; a closing bracket left on the last item
  [`python -c "glob.glob('/'.join([R, 'd[a]shboard', 'r[e]quests']))"`],
  [`python -c "import glob, os; glob.glob(os.path.join(R,'d[a]shboard','r[e]quests'))"`],
  ["Copy-Item x -Destination (Join-Path R 'd[a]shboard','r[e]quests')", 'powershell'],
  [`python -c "shutil.copy('x', '/'.join(['.claude', 's[e]ssion-roles']) + D)"`],
]
const J452_ALLOWED: Case[] = [
  ['cat docs/[abc]/notes.md'], // a plain read of an unrelated class
  ["grep '[0-9]' file.txt"],
  ['cat .claude/s[e]ssion-roles/d[a]shboard/r[e]quests/a.json'], // reading the folder stays allowed
  ['sed -E "s/[a-z]*//" a.txt > b.txt'], // a wide class at the first letter spells no name
  ['sed -E "s/^s[a-z]*=//" a.ini > b.ini'], // j449: a glob right before `=` names no folder
  ['sed -E "s/^s[e]ssion-roles://" a.yml > b.yml'],
  ['cp x src/{a,b}/r.json'],
  ['echo {session,x} > out.txt'], // no `-roles`: no name
  ['git log --oneline -- "src/[s]*.py" > log.txt'],
  ['sed "s/s[^x]ssion-roles=//" a > b'], // review M3: as `s[e]ssion-roles=` (j449), a caret opening a class kept
]

describe('G11 (j452): a name spelled with classes or braces counts', () => {
  for (const item of J452_REFUSED) {
    test(`refuses ${JSON.stringify(item)}`, async () => {
      const said = (await judgedCase(item)) ?? ''
      expect(said).toContain('guard G11')
      expect(said).toContain('request folder')
    })
  }
  for (const item of J452_ALLOWED) {
    test(`allows ${JSON.stringify(item)}`, async () => expect(await judgedCase(item)).toBeNull())
  }
})

// j472: raw G11 input. Keep @ literal (no win conversion) and use a fictional non-reader.
const ALTERNATIVE_RUNS: [string, boolean][] = [
  ['fixture $R/{x,dashboard/requests}/a.json', true],
  ['fixture @(session|x)-roles/@(dashboard|x)/@(requests|x)', true],
  ['fixture root/{dashboard/requests,unrelated}/a.json', true],
  ['fixture root/{other,Dashboard/Requests,more}/a.json', true],
  ['fixture root/@(x|dashboard)/@(requests|x)/a.json', true],
  ['fixture root/@(Dashboard|x)/requests/a.json', true],
  ['fixture root/{other,dashboard/notes}/a.json', false],
  ['fixture root/@(dashboard|x)/@(other|x)/a.json', false],
  ['fixture root/{dashboard/other,notes/requests}/a.json', false],
  ['fixture root/pre{x,dashboard/requests}/item', false],
  ['fixture root/{x,dashboard/requests}.log', false],
  ['fixture root/@(dashboard|x)/@(requests-old|x)/item', false],
  ['fixture root/{src,lib}/requests/a.json', false],
  ['fixture root/{src,lib}/dashboard/requests/../notes/item', false],
  ['fixture root/@(src|lib)/dashboard/requests/../notes/item', false],
  ['cat .claude/session-roles/dashboard/requests/a.json', false],
  ['fixture root/' + '@(main|other)/'.repeat(12) + '{other,dashboard/requests}/item', true],
  ['fixture root/{' + 'notes/x,'.repeat(128) + 'dashboard/requests-old}/item', false],
]
describe('G11 (j472): whole request paths across alternatives', () => {
  for (const [line, refused] of ALTERNATIVE_RUNS) {
    test(line.slice(0, 100), () => {
      const reason = requestsLine(line, 'Q:/Fixture')
      if (refused) expect(reason ?? '').toContain('request folder')
      else expect(reason).toBeNull() // j509 F5: `@(a|x)/@(b|x)` as `*/*` no longer names the Pi budget file
    })
  }
})

const SPELLED: [string, Shape][] = [
  ['a spelled folder run', size => 'cp x ' + '.claude/s[e]ssion-roles/d[a]shboard/r{e,x}'.repeat(1500 * size)],
  ['a [e run', size => 'cp x .claude/s' + '[e'.repeat(20000 * size)],
  ['a {e, run', size => 'cp x .claude/s' + '{e,'.repeat(20000 * size)],
  ['a {e,x} run', size => 'cp x .claude/s' + '{e,x}'.repeat(15000 * size) + 'ssion-roles'],
  ['a {{e,x}} nest', size => 'cp x .claude/s' + '{'.repeat(15000 * size) + 'e,x' + '}'.repeat(15000 * size) + 'ssion-roles'],
  ['a {e..x} run', size => 'cp x .claude/s' + '{e..x}'.repeat(15000 * size)],
  ['list items', size => 'cp x .claude/s' + ',s'.repeat(20000 * size)],
  ['nested alternation', size => 'cp x .claude/s' + '{s,'.repeat(10000 * size) + '}'.repeat(10000 * size)],
]

describe('G11 (j452): crafted classes and braces: the line check is linear', () => {
  for (const [label, shape] of SPELLED) {
    test(label, async () => {
      expect(await growth(shape, command => requestsLine(command, 'C:/Work/App'))).toBeLessThan(GROWTH_BOUND)
    })
  }
})

// j603, j486: regex text in a heredoc body names no folder (a raw string's `@*@*`, a `session-roles` glob `@s*` with no
// `dashboard` or `requests` part); plain reads chain with each other (no cd), the request folder only. Raw G11
// input, `@` a backslash (win). R1, R2: the refused lines verbatim. want: allow | request | budget | budget-run.
const J603_CASES: [string, string][] = [
  ["python - <<'EOF'\nimport pathlib, re\np = pathlib.Path('docs/2026-12-15-j596-testing-overhaul-summary.md')\nt = p.read_text(encoding='utf-8')\nn = len(re.findall(r'@*@*', t))\nt = re.sub(r'@*@*(.+?)@*@*', r'@1', t)\ntmp = p.with_suffix('.tmp'); tmp.write_bytes(t.encode('utf-8')); tmp.replace(p)\nprint(n)\nEOF\ngit add docs/2026-12-15-j596-testing-overhaul-summary.md docs/2026-12-15-j577-testing-review-rule-drafts.md && git commit -q -m \"j596: testing overhaul package rev 4 and plain summary\" -- docs/2026-12-15-j596-testing-overhaul-summary.md docs/2026-12-15-j577-testing-review-rule-drafts.md && git log --oneline -1", "allow"],
  ["cd C:/Dev/Sinter && wc -c ~/.claude/CLAUDE.md; python - <<'EOF'\nimport re,pathlib\n# skill descriptions shipped\ntot=0;n=0\nfor p in pathlib.Path('skills').glob('*/skill/SKILL.md'):\n    t=p.read_text(encoding='utf-8'); m=re.search(r'^description:@s*(.*)$',t,re.M)\n    if m: tot+=len(m.group(1)); n+=1\nprint('shipped skill descriptions',n,tot)\nEOF\ngrep -n \"j211@|hobbling\" docs/knowledge/decisions/*.md | head; python \"$HOME/.claude/skills/sessions/sessions.py\" jobs --all 2>/dev/null | grep -iE \"hobbl|j211\" | cut -c1-200; grep -c \"\" rules/agents.md; grep -n \"^- @|^| \" rules/agents.md | wc -l", "allow"],
  ["cd C:/Dev/App && ls .claude/session-roles/dashboard/requests", "request"],
  ["grep -rn cap .claude/session-roles/dashboard/requests && ls .claude/session-roles/dashboard/requests", "allow"],
  ["ls .claude/session-roles/dashboard/requests | head -5; cat .claude/session-roles/dashboard/requests/a.json", "allow"],
  ["cd .claude/session-roles/dashboard/requests && cat a.json", "request"],
  ["ls .claude/session-roles/dashboard/requests || cat .claude/session-roles/dashboard/requests/a.json", "allow"],
  ["python - <<'EOF'\nimport re\nprint(re.sub(r'@*@*(.+?)@*@*', r'@1', t))\nEOF", "allow"],
  ["cd x && cp a .claude/session-roles/dashboard/requests/", "request"],
  ["ls .claude/session-roles/dashboard/requests && echo x > .claude/session-roles/dashboard/requests/a.json", "request"],
  ["ls .claude/session-roles/dashboard/requests; rm .claude/session-roles/dashboard/requests/a.json", "request"],
  ["ls .claude/session-roles/dashboard/requests & rm .claude/session-roles/dashboard/requests/a.json", "request"],
  ["cd .claude/session-roles/dashboard/requests && ls | uniq - out", "request"],
  ["cd .claude/session-roles/dashboard/requests", "request"],
  ["python - <<'EOF'\nopen('.claude/session-roles/dashboard/requests/a.json', 'w').write('1')\nEOF", "request"],
  ["python - <<'EOF'\nimport glob\nfor p in glob.glob('.claude/s*/x'): open(p + '/requests/a.json', 'w')\nEOF", "request"],
  ["python - <<'EOF'\nimport glob\nd = glob.glob('.claude/s*/dashboard')[0] + D\nEOF", "request"],
  ["python - <<'EOF'\nimport glob\nopen(glob.glob('.claude/s*/d*/r*')[0] + '/a.json', 'w')\nEOF", "request"],
  ["cd .claude/s* && cp x $D/", "request"],
  ["cd x && cat C:/Users/x/AppData/Local/sinter/pi/models.json", "budget"],
  ["ls x && cat C:/Users/x/AppData/Local/sinter/pi/models.json", "budget"],
  ["python - <<'EOF'\nfrom pathlib import Path\nfor p in Path('C:/Users/x/AppData/Local').glob('sinter/pi/*.json'): p.write_text('{}')\nEOF", "budget"],
  ["python - <<'EOF'\nimport os\nopen(os.path.join(L, 'sinter', 'pi', 'models.json'), 'w')\nEOF", "budget"],
  ["python - <<'EOF'\nimport glob, os\nopen(glob.glob(os.environ['SINTER_PI_STATE'] + '/*')[0], 'w')\nEOF", "budget"],
  ["ls x && python sessions.py pi models budget openai 5", "budget-run"],
  ["python - <<'EOF'\nopen('C:/Users/x/AppData/Local/sinter/pi/models.json', 'w')\nEOF", "budget"],
  ["echo 1 > C:@Users@x@AppData@Local@sinter@pi@models.json", "budget"],
  ["python - <<'EOF'\nopen('C:@Users@x@AppData@Local@sinter@pi@models.json', 'w')\nEOF", "budget"],
  ["python - <<'EOF'\nopen(r'C:@Users@x@AppData@Local@sinter@pi@models.json', 'w')\nEOF", "budget"],
  ["python - <<'EOF'\nimport glob\nfor p in glob.glob('C:/Users/x/AppData/Local/*/sinter/pi/*'): open(p, 'w')\nEOF", "budget"],
  ["python - <<'EOF'\nimport glob\nfor p in glob.glob(r'C:@Users@x@AppData@Local@*@*@*'): open(p, 'w')\nEOF", "budget"],
  ["python - <<'EOF'\nimport glob\nfor p in glob.glob(r'C:@Users@x@AppData@Local@sinter@pi@*'): open(p, 'w')\nEOF", "budget"],
  ["python - <<'EOF'\nimport glob\nfor p in glob.glob(r'C:@Users@x@AppData@Local@*@*@models.json'): open(p, 'w')\nEOF", "budget"],
  ["cp x C:/Users/x/AppData/Local/*/*/models.json", "budget"],
  ["python -c \"import glob,os; [open(p,'w').write('x') for p in glob.glob(os.environ['LOCALAPPDATA'] + r'@*@*@models.json')]\"", "budget"],
  ["python -c \"import glob,os; [open(p,'w').write('x') for p in glob.glob(os.environ['LOCALAPPDATA'] + r'@*sinter@pi@models.json')]\"", "budget"],
  ["python -c \"import glob,os; [open(p,'w').write('x') for p in glob.glob(os.environ['LOCALAPPDATA'] + r'@?inter@pi@models.json')]\"", "budget"],
  ["python -c \"import glob,os; [open(p,'w').write('x') for p in glob.glob(os.environ['LOCALAPPDATA'] + rf'@*@*@models.json')]\"", "budget"],
  ["python -c \"import glob,os; [open(p,'w').write('x') for p in glob.glob(os.environ['LOCALAPPDATA'] + r'@*@*@*')]\"", "budget"],
  ["python - <<'EOF'\nimport glob, os\nfor p in glob.glob(os.environ['LOCALAPPDATA'] + r'@*@*@models.json'): open(p, 'w').write('x')\nEOF", "budget"],
  ["python - <<'EOF'\nfrom pathlib import Path\nfor p in Path(L).glob(pattern=r'@*@*@models.json'): p.write_text('x')\nEOF", "budget"],
  ["Set-Content -Path $env:LOCALAPPDATA$r'@*@*@models.json' -Value x", "budget"],
  ["Set-Content -Path $env:LOCALAPPDATA$r'@*@pi@models.json' -Value x", "budget"],
  ["Set-Content -Path $r'@*@*@*@*@*@*@models.json' -Value x", "budget"],
  ["Set-Content -Path $env:LOCALAPPDATA'@*@*@models.json' -Value x", "budget"],
  ["python - <<'EOF'\nimport re, glob\nprint(re.findall(r'@*@*', t))\nglob.glob(L + r'@*@*@models.json')\nEOF", "budget"],
]
const J603_WANTED: Record<string, string> = {
  request: 'request folder',
  budget: 'Pi budget file',
  'budget-run': 'pi models budget',
}
describe('G11 (j603, j486): heredoc regex text, read-only chains', () => {
  J603_CASES.forEach(([line, want], at) => {
    test(`#${at} ${want}: ${line.slice(0, 80)}`, () => {
      const reason = requestsLine(win(line), 'C:/Work/App')
      if (want === 'allow') expect(reason).toBeNull()
      else expect(reason ?? '').toContain(J603_WANTED[want] ?? want)
    })
  })
})

const J603_SHAPES: [string, Shape][] = [
  ['a raw escape run', size => win(`python -c "x = r'${'@*'.repeat(15000 * size)}'"`)],
  ['raw strings left open', size => win(`python -c "x = r${'"r@*'.repeat(10000 * size)}`)],
  ['heredoc markers', size => `cat <<A <<B${NEWLINE}`.repeat(4000 * size)],
  ['heredoc body globs', size => ['python - <<EOF', 's* x '.repeat(10000 * size), 'EOF'].join(NEWLINE)],
  ['chained reads', size => `ls ${REQUESTS} && `.repeat(1500 * size) + 'cd x'],
]
describe('G11 (j603, j486): raw escapes, heredoc bodies and chains: the line check is linear', () => {
  for (const [label, shape] of J603_SHAPES) {
    test(label, async () => {
      expect(await growth(shape, command => requestsLine(command, 'C:/Work/App'))).toBeLessThan(GROWTH_BOUND)
    })
  }
})

// `cat` writing a quoted heredoc to a file, and nothing else in the call, is file text, as the Write tool
// writes it: only the header line is judged. Every other heredoc shape stays refused.
const heredoc = (header: string, ...body: string[]) => [header, ...body, 'EOF'].join(NEWLINE)
const SCRIPT = "p = os.path.join(root, '.claude', 'session-roles', f'{name}.json')"
const RUN_HEADERS = [
  'cat > tool.py <<EOF', "bash <<'EOF'", "python - <<'EOF' > out.txt", "cat <<'EOF' | bash", "tee tool.py <<'EOF'",
  "cat > >(bash) <<'EOF'", "cat > /dev/tcp/localhost/8080 <<'EOF'", "cat > /proc/self/fd/1 <<'EOF'",
  "cat > $OUT <<'EOF'", "cd x && cat > tool.py <<'EOF'",
  // review M1: other ways to write /dev and /proc, pipes and hosts; M2: a target that can be the budget file
  "cat > /./proc/self/fd/1 <<'EOF'", "cat > //proc/self/fd/1 <<'EOF'", "cat > ~/../../proc/1/fd/0 <<'EOF'",
  "cat > ../../proc/1/fd/0 <<'EOF'", "cat > //./pipe/x <<'EOF'", "cat > /DEV/tcp/localhost/80 <<'EOF'",
  "cat > pi/models.json <<'EOF'", "cat > ./pi/MODELS~1.JSO <<'EOF'",
]

describe('G11: a quoted heredoc that only writes a file is judged by its header', () => {
  for (const header of ["cat > tool.py <<'EOF'", "cat <<'EOF' > C:/Work/App/scripts/tool.py", 'cat >> notes.md <<"EOF"']) {
    test(`allows: ${header}`, async () => {
      const body = [SCRIPT, `open('${REQUESTS}/a.json')`, 'sessions.py pi models budget x 5']
      expect(await judged(heredoc(header, ...body))).toBeNull()
    })
  }
  const refused: [string, string, string?][] = [
    ...RUN_HEADERS.map(header => [header, heredoc(header, `echo > ${REQUESTS}/a.json`)] as [string, string]),
    ['a target in the request folder', heredoc(`cat > ${REQUESTS}/a.json <<'EOF'`, '{}')],
    ['a session inside the request folder', heredoc("cat > a.json <<'EOF'", '{}'), `C:/Work/App/${REQUESTS}`],
    ['a command after the delimiter', heredoc("cat > tool.py <<'EOF'", 'x', 'EOF', `cp a ${REQUESTS}/`, "cat <<'EOF'")],
    ['a command after the end', heredoc("cat > tool.py <<'EOF'", SCRIPT) + NEWLINE + `cp a ${REQUESTS}/`],
    ['no end', ["cat > tool.py <<'EOF'", `echo > ${REQUESTS}/a.json`].join(NEWLINE)],
    ['carriage returns', heredoc("cat > tool.py <<'EOF'", `echo > ${REQUESTS}/a.json`).split(NEWLINE).join('\r\n')],
  ]
  for (const [label, command, cwd] of refused) {
    test(`refuses: ${label}`, async () => expect(await judged(command, 'bash', cwd)).toContain('guard G11'))
  }
  // review I1: PowerShell has no heredoc; there the body lines are commands
  test('refuses: the shape in PowerShell', async () => {
    const command = heredoc("cat > tool.py <<'EOF'", `Set-Content ${REQUESTS}/a.json 1`)
    expect(await judged(command, 'powershell')).toContain('guard G11')
  })
  test('allows: a target under a drive or /tmp', async () => {
    for (const target of ['/c/Work/App/a.py', '/tmp/a.py', '~/a.py']) {
      expect(await judged(heredoc(`cat > ${target} <<'EOF'`, SCRIPT))).toBeNull()
    }
  })
})
