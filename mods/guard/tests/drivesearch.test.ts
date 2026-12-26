import type { On } from 'claude-code'
import { describe, expect, mock, test } from 'claude-code/testing'
import { parse, type Shell } from '../hooks/shell.ts'
import { judge } from '../hooks/rules.ts'
import { drivePath } from '../hooks/drivesearch.ts'

// G5 acts in every project: `sessionsAt` answers false, as outside any /sessions project.
const verdict = (text: string, shell: Shell = 'bash', linux = false) =>
  judge(parse(text, shell, linux ? { cwd: '/home/robin/proj', home: '/home/robin' } : { cwd: 'C:/Dev/Sinter', home: 'C:/Users/Robin' }), () => false)

describe('G5 a search over a whole drive or home folder', () => {
  const refusedBash = [
    'find / -name sdd-workspace* -not -path */node_modules/*', // the three of CIDE #23
    'find / -name claude-code.d.ts -path *plugin-authoring*',
    'find / -name testing.d.ts -path *claude-code*',
    'find /c -name x',
    'find /C/ -name x',
    'find C:/ -name x',
    'find "C:\\\\" -name x',
    'find /* -name x',
    'find /cygdrive/c -type f',
    'find /mnt/c -type f',
    'find ~ -name x',
    'find "$HOME" -name x',
    'find ${USERPROFILE} -name x',
    'find /c/Users -name x',
    'find -L / -name x',
    'find . /c -name x',
    'cd / && find . -name x',
    'cd C:/ && find -name x',
    'cd /c && rg foo',
    'timeout 60 find / -name x',
    'bash -c "find / -name x"',
    'ls -R /',
    'ls -laR C:/',
    'ls --recursive /c',
    'grep -r foo /',
    'grep -rn foo /c/',
    'grep --recursive foo ~',
    'rg foo /',
    'rg --files /',
    'rg -e foo /c',
    'fd x /',
    'du -sh /c/*',
    'tree /',
    'cmd //c dir //s //b C:\\\\',
    'where //r C:\\\\ x',
    'grep -r foo //localhost/C$/Users/Robin', // j870
    'rg foo "/c/Documents and Settings/Robin"',
  ]
  for (const text of refusedBash) {
    test(`bash refuses: ${text}`, () => {
      const said = verdict(text)
      expect(said).toContain('guard G5')
      expect(said).toContain('Glob')
    })
  }

  const refusedPowerShell = [
    'Get-ChildItem -Recurse C:\\',
    'gci -r C:\\ -Filter x.txt',
    'gci -Path C:\\ -Recurse',
    'gci -LiteralPath C:/ -Recurse',
    'dir C:\\ -Recurse',
    'ls -Recurse $env:USERPROFILE',
    'ls -r /',
    'where.exe /r C:\\ x',
    'Set-Location C:\\; gci -Recurse',
    'cmd /c dir /s /b C:\\',
    'bash -c "find / -name x"',
    'Get-ChildItem C:\\*.sln -Recurse', // D-F9: a wildcard in the root
    'gci -r C:\\Users\\*\\x',
    'cmd /c dir /s C:\\*.py',
    'gci -r \\\\localhost\\C$\\Users\\Robin', // j870: the home's other spellings
    'gci -r \\\\?\\C:\\Users\\Robin',
    'gci -r "C:\\Documents and Settings\\Robin"',
  ]
  for (const text of refusedPowerShell) {
    test(`PowerShell refuses: ${text}`, () => expect(verdict(text, 'powershell')).toContain('guard G5'))
  }

  for (const text of ['find / -name x', 'find /home -name x', 'find ~ -name x', 'find /mnt/c -name x', 'ls -R /', 'grep -r foo /']) {
    test(`Linux refuses: ${text}`, () => expect(verdict(text, 'bash', true)).toContain('guard G5'))
  }

  const allowedBash = [
    'find . -name x',
    'find -name x',
    'find /c/Dev/Sinter -name x',
    'find C:/Dev -name x',
    'find ~/.claude -name x',
    'find "$HOME/.claude" -name x',
    'find ../other -name x',
    'find / -maxdepth 2 -name x', // bounded: a look at the top of the drive
    'ls /',
    'ls -la /c',
    'ls -r /', // bash: -r is reverse
    'ls -R .',
    'grep foo /etc/hosts',
    'grep foo /',
    'grep -r / src', // / is the pattern
    'rg / src',
    'rg foo',
    'rg -g "*.ts" foo src',
    'fd / src',
    'du -sh ~/.cache',
    'where python',
    'cat /',
    'git log --grep / -- .',
  ]
  for (const text of allowedBash) {
    test(`bash allows: ${text}`, () => expect(verdict(text)).toBeNull())
  }

  const allowedPowerShell = [
    'Get-ChildItem C:\\',
    'gci -Recurse',
    'gci -Recurse C:\\Dev',
    'gci -Recurse -Depth 2 C:\\',
    'dir /b C:\\',
    'find /c "text" notes.txt', // Windows find: a text search of one file, /c = count
    'where python',
    'where.exe python',
    'Get-ChildItem src\\*.ts -Recurse',
    'gci -r *.ts',
    'gci -r \\\\localhost\\C$\\Dev\\Sinter', // j870
    'gci -r \\\\server\\share',
    'gci -r "C:\\Documents and Settings\\Robin\\src"',
  ]
  for (const text of allowedPowerShell) {
    test(`PowerShell allows: ${text}`, () => expect(verdict(text, 'powershell')).toBeNull())
  }

  for (const text of ['find /etc -name x', 'find /home/robin/proj -name x', 'find ~/src -name x', 'ls -R .']) {
    test(`Linux allows: ${text}`, () => expect(verdict(text, 'bash', true)).toBeNull())
  }

  test('the refusal names the command and where to look instead', () => {
    const said = verdict('find /c -name claude-code.d.ts') ?? ''
    expect(said).toContain('`find /c`')
    expect(said).toContain('plugins/cache')
    expect(said).toContain('.superpowers/sdd')
    expect(said).toContain('claude-code.d.ts')
    expect(said).toContain('bundled-skills')
  })

  test('an uncertain parse is judged on what it read; text a quote swallowed is not a command', () => {
    expect(verdict('find / -name x\necho "unclosed')).toContain('guard G5')
    expect(verdict('echo "find / -name x')).toBeNull()
  })
})

describe('drivePath', () => {
  const at = (path: string, linux = false) =>
    linux ? drivePath(path, '/home/robin/proj', '/home/robin') : drivePath(path, 'C:/Dev/Sinter', 'C:/Users/Robin')
  for (const path of ['/', '//', 'C:', 'c:\\', 'C:/', 'D:/', '/d', '/cygdrive/d', '/mnt/d', '~', 'C:/Users/Robin', 'c:/users/robin/', 'C:/Users', '../../..', '$env:SystemDrive', '%USERPROFILE%', 'C:/*', '/*']) {
    test(`whole: ${path}`, () => expect(at(path)).toBe(true))
  }
  for (const path of ['', '.', 'src', 'C:/Dev', '/c/Dev', '~/.claude', 'C:/Users/Robin/.claude', 'C:/Users/Other', '$TEMP', '$HOME/x']) {
    test(`not whole: ${path}`, () => expect(at(path)).toBe(false))
  }
  for (const path of ['/', '/home', '~', '/home/robin', '/home/robin/', '$HOME', '/mnt/c']) {
    test(`Linux whole: ${path}`, () => expect(at(path, true)).toBe(true))
  }
  for (const path of ['/etc', '/home/other', '/home/robin/proj', '.', '/usr/share']) {
    test(`Linux not whole: ${path}`, () => expect(at(path, true)).toBe(false))
  }
})

// The test's hooks sit beneath the guard: reaching the tool means the guard let the call through.
const world = (on: On) => {
  const seen: string[] = []
  mock.env(on, { USERPROFILE: 'C:\\Users\\Robin' })
  on('session.cwd', () => ({ value: 'C:/Dev/Sinter' }))
  on('tool.call', { tool: 'Glob' }, ($, e) => {
    seen.push(e.pattern)
    return { result: { filenames: [], numFiles: 0, truncated: false, durationMs: 0 } as never }
  })
  on('tool.call', { tool: 'Grep' }, ($, e) => {
    seen.push(e.pattern)
    return { result: { mode: 'files_with_matches', filenames: [], numFiles: 0 } as never }
  })
  return seen
}

describe('Glob and Grep from a whole drive', () => {
  test('Glob on a drive is refused and never reaches the tool', async ($, on) => {
    const seen = world(on)
    const result = await $.tool.call({ tool: 'Glob', pattern: '**/x.ts', path: 'C:\\' })
    expect(result.deny).toContain('guard G5')
    expect(seen).toEqual([])
  })

  test('a Glob pattern that starts at a drive is refused', async ($, on) => {
    const seen = world(on)
    expect((await $.tool.call({ tool: 'Glob', pattern: 'C:/**/x.ts' })).deny).toContain('guard G5')
    expect((await $.tool.call({ tool: 'Glob', pattern: '/**/x.ts' })).deny).toContain('guard G5')
    expect(seen).toEqual([])
  })

  test('Grep on the home folder is refused', async ($, on) => {
    const seen = world(on)
    expect((await $.tool.call({ tool: 'Grep', pattern: 'x', path: 'C:/Users/Robin' })).deny).toContain('guard G5')
    expect(seen).toEqual([])
  })

  test('a folder, a relative pattern or no path goes through', async ($, on) => {
    const seen = world(on)
    expect((await $.tool.call({ tool: 'Glob', pattern: '**/x.ts' })).deny).toBeUndefined()
    expect((await $.tool.call({ tool: 'Glob', pattern: '**/y.ts', path: 'C:/Dev/Sinter' })).deny).toBeUndefined()
    expect((await $.tool.call({ tool: 'Glob', pattern: 'C:/Dev/**/z.ts' })).deny).toBeUndefined()
    expect((await $.tool.call({ tool: 'Grep', pattern: 'g' })).deny).toBeUndefined()
    expect((await $.tool.call({ tool: 'Grep', pattern: 'h', path: 'C:/Users/Robin/.claude' })).deny).toBeUndefined()
    expect(seen).toEqual(['**/x.ts', '**/y.ts', 'C:/Dev/**/z.ts', 'g', 'h'])
  })
})

// j396: review Minors 2-5 of j391, shared with the Antigravity guard (tests/test_antigravity_guard_windows.py).
describe('G5 j396: depth alone, -Recurse:$true, glued switches, /d by dialect, /? help, cd in a runner', () => {
  const atHome = (text: string, shell: Shell = 'powershell') =>
    judge(parse(text, shell, { cwd: 'C:/Users/Robin', home: 'C:/Users/Robin' }), () => false)

  const refused = ['gci -Depth 50 C:/', 'Get-ChildItem -Depth 4 C:/', 'gci -Recurse:$true C:/', 'gci -r:$TRUE C:/',
    'cmd /c dir /s/b C:/', 'cmd /c "dir /b/s C:/"', 'cmd /c "cd /d C:/ && dir /s"', 'bash -c "cd /c && find . -name x"']
  for (const text of refused) test(`PowerShell refuses: ${text}`, () => expect(verdict(text, 'powershell')).toContain('guard G5'))

  const allowed = ['gci -Depth 2 C:/', 'gci -Depth 3 C:/', 'gci -Recurse:$false C:/', 'gci -r /d', 'Get-ChildItem -Recurse /c',
    'gci -r /cygdrive/d', 'tree /?', 'tree C:/Dev /?', 'dir /s /?', 'cmd /c dir /s/?', 'cmd /c "tree /?"', 'where.exe /r /?',
    'cmd /c dir /s/b C:/Dev']
  for (const text of allowed) test(`PowerShell allows: ${text}`, () => expect(verdict(text, 'powershell')).toBeNull())

  for (const text of ['ls -R /c', 'ls -R /d/', 'grep -r x /d']) {
    test(`Git Bash refuses: ${text}`, () => expect(verdict(text)).toContain('guard G5'))
  }
  for (const text of ['tree /?', 'dir /s/?']) test(`bash allows: ${text}`, () => expect(verdict(text)).toBeNull())

  for (const text of ['cmd /c "cd /d C:/Dev && dir /s"', 'cmd /c "cd /D C:/Dev && dir /s ."', 'bash -c "cd proj && grep -r x ."',
    'powershell -Command "cd C:/Dev; gci -r"']) {
    test(`a runner's cd is followed, home cwd allows: ${text}`, () => expect(atHome(text)).toBeNull())
  }

  test('drivePath reads /d by dialect', () => {
    expect(drivePath('/d', 'C:/Dev/Sinter', 'C:/Users/Robin')).toBe(true)
    expect(drivePath('/d', 'C:/Dev/Sinter', 'C:/Users/Robin', 'bash')).toBe(true)
    expect(drivePath('/d', 'C:/Dev/Sinter', 'C:/Users/Robin', 'powershell')).toBe(false)
    expect(drivePath('/d/..', 'C:/Dev/Sinter', 'C:/Users/Robin', 'powershell')).toBe(true)
    expect(drivePath('/', 'C:/Dev/Sinter', 'C:/Users/Robin', 'powershell')).toBe(true)
    expect(drivePath('/d', '/home/robin', '/home/robin', 'powershell')).toBe(false)
  })
})

// j439: review Minors 1-3, 5 of j396, shared with the Antigravity guard (tests/test_antigravity_guard_windows.py).
describe('G5 j439: -Depth:N, /? at home, Git Bash tree paths, cd to a home variable', () => {
  const atHome = (text: string, shell: Shell = 'powershell') =>
    judge(parse(text, shell, { cwd: 'C:/Users/Robin', home: 'C:/Users/Robin' }), () => false)

  for (const text of ['gci -Depth:50 C:\\', 'gci -depth:50 C:/', 'gci -De:9 C:/', 'gci -DEPT:4 C:/']) {
    test(`PowerShell refuses: ${text}`, () => expect(verdict(text, 'powershell')).toContain('guard G5'))
  }
  for (const text of ['gci -Depth:2 C:\\', 'gci -dep:3 C:/', 'gci -Recurse -Depth:1 C:/']) {
    test(`PowerShell allows: ${text}`, () => expect(verdict(text, 'powershell')).toBeNull())
  }

  for (const shell of ['powershell', 'bash'] as Shell[]) {
    for (const text of ['tree /?', 'dir /s /?', 'dir /s/?', 'where /r /?', 'tree /f /?']) {
      test(`${shell} at home allows help: ${text}`, () => expect(atHome(text, shell)).toBeNull())
    }
    for (const text of ['tree', 'dir /s']) {
      test(`${shell} at home still refuses: ${text}`, () => expect(atHome(text, shell)).toContain('guard G5'))
    }
  }

  for (const text of ['tree /c/d', 'tree /f/a /c/d']) test(`Git Bash allows: ${text}`, () => expect(verdict(text)).toBeNull())
  test('PowerShell reads tree /c/d as a folder', () => expect(verdict('tree /c/d', 'powershell')).toBeNull())

  for (const text of ['bash -c "cd ${HOME} && find . -name x"', 'bash -c "cd $HOME && find . -name x"',
    'cmd /c "cd %USERPROFILE% && dir /s"', 'cd $env:USERPROFILE; gci -r']) {
    test(`a cd to a home variable is home: ${text}`, () => expect(verdict(text, 'powershell')).toContain('guard G5'))
  }
  test('a cd to a drive variable is unknown', () => expect(verdict('cd $env:SystemDrive; gci -r', 'powershell')).toBeNull())
})

// j439 review round: I1-I2, M1-M4 (tests/test_antigravity_guard_windows.py, test_g5_review_round_*).
describe('G5 j439 review: /? beside recursion, -Depth: N, -Path:X, ${env:X}, ls -1R, known-letter split', () => {
  const atHome = (text: string, shell: Shell = 'powershell') =>
    judge(parse(text, shell, { cwd: 'C:/Users/Robin', home: 'C:/Users/Robin' }), () => false)

  const refused = ['dir -Recurse C:\\ /?', 'dir -r C:\\ -Include /?', 'gci -Depth: 50 C:\\', 'gci -Recurse -Path:C:\\',
    'gci -Recurse -LiteralPath:C:\\', 'gci -Depth:50 -Path:C:\\', 'gci -Recurse -Path: C:\\', 'gci -r -lp:C:\\',
    'cd ${env:HOME}; gci -r', 'gci -r ${env:USERPROFILE}', 'where /q/r C:\\ x']
  for (const text of refused) test(`PowerShell refuses: ${text}`, () => expect(verdict(text, 'powershell')).toContain('guard G5'))

  const allowed = ['gci -Depth: 2 C:\\', 'gci -Recurse -Path:C:\\Dev', 'gci -Recurse -Path: C:\\Dev']
  for (const text of allowed) test(`PowerShell allows: ${text}`, () => expect(verdict(text, 'powershell')).toBeNull())

  for (const text of ['dir -R /c /?', 'ls -1R /c', 'ls --recur /c', 'ls --rec /c', 'dir --recursive /c']) {
    test(`Git Bash refuses: ${text}`, () => expect(verdict(text)).toContain('guard G5'))
  }
  for (const text of ['ls -1 /c', 'dir -l /c']) test(`Git Bash allows: ${text}`, () => expect(verdict(text)).toBeNull())

  test('tree /f/a at home splits into its own switches and walks home', () => expect(atHome('tree /f/a')).toContain('guard G5'))
  for (const text of ['dir /s /?', 'dir /s/?']) test(`help at home still allowed: ${text}`, () => expect(atHome(text)).toBeNull())
})

// j439 re-review: R1, N1, unreadable Depth, comma lists, where's root (test_antigravity_guard_windows.py, test_g5_re_review_*).
describe('G5 j439 re-review: path prefixes with a colon, blank colon before a flag, unreadable Depth, where root', () => {
  const atHome = (text: string) => judge(parse(text, 'powershell', { cwd: 'C:/Users/Robin', home: 'C:/Users/Robin' }), () => false)

  const refused = ['gci -pa:C:\\ -r', 'gci -pat:C:\\ -Recurse', 'gci -li:C:\\ -r', 'gci -ps:C:\\ -r', 'gci -literalp:C:\\ -r',
    'gci -PsPa:C:\\ -r', 'Set-Location -Path:C:\\; gci -r', 'Set-Location -li:C:\\; gci -r', 'cd -pa: C:\\; gci -r',
    'gci -Depth 0x32 C:\\', 'gci -Depth:5kb C:\\', 'gci -Recurse -Depth x C:\\',
    'gci -r C:\\,C:\\Dev', 'gci -r -Path:C:\\,C:\\Dev', 'gci -r C:\\Dev,C:\\', 'gci -r -Path C:\\Dev,C:\\',
    'where /r/q C:\\ x', 'where /r /q C:\\ x']
  for (const text of refused) test(`PowerShell refuses: ${text}`, () => expect(verdict(text, 'powershell')).toContain('guard G5'))

  for (const text of ['gci -Path: -r', 'gci -r -Path:', 'gci -r -Filter: -Depth:9']) {
    test(`a blank colon before a flag takes no value, home is the root: ${text}`, () => expect(atHome(text)).toContain('guard G5'))
  }

  for (const text of ['where /q x', 'gci -pa:C:\\Dev -r', 'gci -Depth:2 C:\\', 'gci -r C:\\Dev,C:\\Dev\\src']) {
    test(`PowerShell allows: ${text}`, () => expect(verdict(text, 'powershell')).toBeNull())
  }
  for (const text of ['Set-Location -Path:C:\\Dev; gci -r', 'Set-Location -pa: C:\\Dev; gci -r']) {
    test(`Set-Location with a colon path moves the cwd: ${text}`, () => expect(atHome(text)).toBeNull())
  }
})

// j439 re-review 3: R2, N2, N3 (test_antigravity_guard_windows.py, test_g5_re_review_3_*).
describe('G5 j439 re-review 3: a value that is a drive, blank values before flags, PassThru prefixes', () => {
  const refused = ['gci -Recurse -Filter C:\\ .', 'gci -r -Filter "-in" C:\\', "gci -r -Include '-ex' C:\\", 'gci -r -Filter: "-de" C:\\',
    'gci -Include -x -r C:\\', 'gci -Filter -r C:\\', 'gci -lp -ex C:\\ -r', 'Set-Location -pass C:\\; gci -r',
    'Set-Location -StackName s C:\\; gci -r']
  for (const text of refused) test(`PowerShell refuses: ${text}`, () => expect(verdict(text, 'powershell')).toContain('guard G5'))
  for (const text of ['gci -r -Filter /x', 'gci -r -Exclude src']) {
    test(`a value never replaces the cwd root: ${text}`, () =>
      expect(judge(parse(text, 'powershell', { cwd: 'C:/Users/Robin', home: 'C:/Users/Robin' }), () => false)).toContain('guard G5'))
  }
})
