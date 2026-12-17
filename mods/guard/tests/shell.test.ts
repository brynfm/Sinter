import { describe, expect, test } from 'claude-code/testing'
import { fileHint, parse, resolvePath } from '../hooks/shell.ts'

const CWD = 'C:/Dev/Acme'
const HOME = 'C:/Users/Robin'
const bash = (text: string) => parse(text, 'bash', { cwd: CWD, home: HOME })
const ps = (text: string) => parse(text, 'powershell', { cwd: CWD, home: HOME })
const argvs = (text: string, shell: 'bash' | 'powershell' = 'bash') =>
  (shell === 'bash' ? bash(text) : ps(text)).commands.map(c => c.argv)

describe('bash', () => {
  test('splits on every separator', () => {
    expect(argvs('a 1; b 2 && c || d | e & f\ng')).toEqual([['a', '1'], ['b', '2'], ['c'], ['d'], ['e'], ['f'], ['g']])
  })

  test('a pipe redirects the next command stdin only', () => {
    expect(bash('a | b; c').commands.map(c => c.stdin)).toEqual([false, true, false])
  })

  test('quotes group words and are removed', () => {
    expect(argvs(`git add "." 'a b' c\\ d`)).toEqual([['git', 'add', '.', 'a b', 'c d']])
  })

  test('separators inside quotes are text', () => {
    expect(argvs('echo "a; b && c | d"')).toEqual([['echo', 'a; b && c | d']])
  })

  test('a heredoc body is never parsed and redirects stdin', () => {
    const parsed = bash("cat <<'EOF' > f.txt\ngit add -A\nEOF\necho done")
    expect(parsed.commands.map(c => c.argv)).toEqual([['cat'], ['echo', 'done']])
    expect(parsed.commands[0].stdin).toBe(true)
  })

  test('the heredoc commit form keeps its pathspec when the message holds a paren', () => {
    const text = 'git commit -q -F - -- a.md b.md <<\'EOF\'\nFix (the thing)\n\ngit add -A is banned\nEOF\ngit log --oneline -1'
    expect(argvs(text)).toEqual([['git', 'commit', '-q', '-F', '-', '--', 'a.md', 'b.md'], ['git', 'log', '--oneline', '-1']])
  })

  test('a heredoc inside $(...) with ) in its body keeps the rest of the line', () => {
    const text = 'git commit -m "$(cat <<\'EOF\'\nSkills cut (fewer tokens)\nEOF\n)" -- a b'
    const commands = bash(text).commands
    expect(commands.map(c => c.argv[0])).toContain('cat')
    const commit = commands.find(c => c.argv[1] === 'commit')
    expect(commit?.argv.slice(-3)).toEqual(['--', 'a', 'b'])
    expect(bash(text).uncertain).toBe(false)
  })

  test('a <<- heredoc ends at an indented terminator', () => {
    expect(argvs('cat <<-EOF\n\tpython\n\tEOF\necho x')).toEqual([['cat'], ['echo', 'x']])
  })

  test('command substitutions are commands', () => {
    expect(argvs('x=$(python)')).toContainEqual(['python'])
    expect(argvs('echo "$(git add -A)"')).toContainEqual(['git', 'add', '-A'])
    expect(argvs('echo `python`')).toContainEqual(['python'])
    expect(argvs('diff <(git show HEAD:a) a')).toContainEqual(['git', 'show', 'HEAD:a'])
  })

  test('an unquoted heredoc body and a redirect target run their substitutions', () => {
    expect(argvs('cat <<EOF > n.md\nnote $(python)\nEOF')).toContainEqual(['python'])
    expect(argvs('cat <<EOF\n$(git add -A)\nEOF')).toContainEqual(['git', 'add', '-A'])
    expect(argvs('echo x > "$(python)"')).toContainEqual(['python'])
    expect(argvs('echo x > $(git add -A)')).toContainEqual(['git', 'add', '-A'])
  })

  test('arithmetic is not a command', () => {
    expect(argvs('echo $((1 + 2))')).toEqual([['echo', '$((1 + 2))']])
  })

  test('comments are skipped, a # inside a word is not a comment', () => {
    expect(argvs('# git add -A\necho a#b # tail')).toEqual([['echo', 'a#b']])
  })

  test('prefixes before the command word are skipped', () => {
    expect(argvs('FOO=1 env BAR=2 timeout 10 nice -n 5 nohup time python')).toEqual([['python']])
    expect(argvs('command exec xargs -0 python')).toEqual([['python']])
  })

  test('the assignments a prefix sets are kept as the command env, absent when none (j116 G8)', () => {
    expect(bash('FOO=1 env BAR=2 sudo BAZ=3 python f.py').commands[0].env).toEqual(['FOO=1', 'BAR=2', 'BAZ=3'])
    expect(bash('python f.py').commands[0]).not.toHaveProperty('env')
    expect(ps("$env:FOO = 'x'").commands[0].env).toEqual(['FOO=x'])
    expect(ps('$v = python').commands[0]).not.toHaveProperty('env')
  })

  test('shell keywords lead into the command, for loops are not commands', () => {
    expect(argvs('if git add -A; then echo; fi')).toEqual([['git', 'add', '-A'], ['echo']])
    expect(argvs('for i in a b; do echo $i; done')).toEqual([['echo', '$i']])
  })

  test('array assignments and parameter expansions stay words', () => {
    expect(argvs('PATHS=(a b.md); COPIES=("$D/x"); echo "${!PATHS[@]}" ${m:-100644}')).toEqual([
      ['echo', '${!PATHS[@]}', '${m:-100644}'],
    ])
  })

  test('brace groups run their commands', () => {
    expect(argvs('[ a ] || { echo "STOP"; exit 1; }')).toEqual([['[', 'a', ']'], ['echo', 'STOP'], ['exit', '1']])
  })

  test('cd sets the directory for later commands in the same call', () => {
    const commands = bash('git status && cd /c/Dev/ClaudeSessions && git status').commands
    expect(commands.map(c => c.dir)).toEqual([CWD, CWD, 'C:/Dev/ClaudeSessions'])
  })

  test('cd resolves relative paths and ..', () => {
    const commands = bash('cd Saved/x && cd .. && pwd').commands
    expect(commands[2].dir).toBe('C:/Dev/Acme/Saved')
  })

  test('cd to a variable makes the directory unknown', () => {
    expect(bash('cd $X && git add -A').commands[1].dir).toBeNull()
  })

  test('a subshell keeps its cd to itself', () => {
    const commands = bash('(cd /c/x && a); b').commands
    expect(commands.map(c => [c.argv[0], c.dir])).toEqual([['cd', CWD], ['a', 'C:/x'], ['b', CWD]])
  })

  test('stdin redirections', () => {
    expect(bash('python - < f.py').commands[0].stdin).toBe(true)
    expect(bash('python - <<< "print(1)"').commands[0].stdin).toBe(true)
    expect(bash('python f.py > out.txt 2>&1').commands[0]).toMatchObject({ argv: ['python', 'f.py'], stdin: false })
  })

  test('nested shells are parsed', () => {
    expect(argvs('bash -c "python"')).toContainEqual(['python'])
    expect(argvs('sh -lc \'git add -A\'')).toContainEqual(['git', 'add', '-A'])
    expect(argvs('cmd /c python')).toContainEqual(['python'])
    expect(argvs('powershell -NoProfile -Command "python"')).toContainEqual(['python'])
  })

  test('an unbalanced quote or an unterminated heredoc is uncertain', () => {
    expect(bash('echo "abc').uncertain).toBe(true)
    expect(bash('cat <<EOF\nabc').uncertain).toBe(true)
    expect(bash('echo $(a').uncertain).toBe(true)
    expect(bash('echo fine').uncertain).toBe(false)
  })
})

describe('powershell', () => {
  test('a here-string is one argument, its body never parsed', () => {
    expect(argvs('python - @"\nprint(1)\ngit add -A\n"@', 'powershell')).toEqual([['python', '-', 'print(1)\ngit add -A']])
    expect(argvs("git commit -m @'\ngit add -A was wrong\n'@ -- a", 'powershell')).toEqual([
      ['git', 'commit', '-m', 'git add -A was wrong', '--', 'a'],
    ])
  })

  test('script blocks and parentheses separate commands', () => {
    const got = argvs('if ($?) { git add -A }; Get-Date', 'powershell')
    expect(got).toContainEqual(['git', 'add', '-A'])
    expect(got).toContainEqual(['Get-Date'])
  })

  test('backtick escapes and doubled single quotes', () => {
    expect(argvs('echo a`;b', 'powershell')).toEqual([['echo', 'a;b']])
    expect(argvs("echo 'it''s'", 'powershell')).toEqual([['echo', "it's"]])
  })

  test('the call operator is skipped', () => {
    expect(argvs("& 'C:\\Python313\\python.exe'", 'powershell')).toEqual([['C:\\Python313\\python.exe']])
  })

  test('Set-Location sets the directory', () => {
    const commands = ps('Set-Location C:\\Dev\\ClaudeSessions; git status').commands
    expect(commands[1].dir).toBe('C:/Dev/ClaudeSessions')
  })

  test('Start-Process runs its file with its argument list', () => {
    expect(argvs('Start-Process python -ArgumentList "-c","print(1)" -NoNewWindow', 'powershell')).toContainEqual([
      'python', '-c', 'print(1)',
    ])
    expect(argvs('Start-Process -FilePath python -Wait', 'powershell')).toContainEqual(['python'])
  })

  test('Invoke-Expression is parsed', () => {
    expect(argvs('iex "python"', 'powershell')).toContainEqual(['python'])
  })

  test('an assignment from a command runs the command', () => {
    expect(argvs('$v = python', 'powershell')).toContainEqual(['python'])
  })

  test('comments and block comments are skipped', () => {
    expect(argvs('# x\n<# git add -A #>\nGet-Date', 'powershell')).toEqual([['Get-Date']])
  })

  test('subexpressions inside strings are commands', () => {
    expect(argvs('Write-Host "$(python)"', 'powershell')).toContainEqual(['python'])
  })

  test('a pipe redirects stdin', () => {
    expect(ps("'print(1)' | python -").commands[1].stdin).toBe(true)
  })

  test('a Bash heredoc in PowerShell is uncertain: PowerShell refuses `<` before anything runs', () => {
    expect(ps("python - <<'PY'\nprint(1)\nPY").uncertain).toBe(true)
  })
})

describe('resolvePath', () => {
  test('MSYS drive paths, backslashes, home, relative and ..', () => {
    expect(resolvePath(CWD, '/c/Dev/x', HOME)).toBe('C:/Dev/x')
    expect(resolvePath(CWD, 'C:\\Dev\\x\\', HOME)).toBe('C:/Dev/x')
    expect(resolvePath(CWD, '~/.claude', HOME)).toBe('C:/Users/Robin/.claude')
    expect(resolvePath(CWD, 'Saved/../Scripts', HOME)).toBe('C:/Dev/Acme/Scripts')
    expect(resolvePath(CWD, 'c:/dev/x', HOME)).toBe('C:/dev/x')
  })

  test('a path holding a variable cannot be resolved', () => {
    expect(resolvePath(CWD, '$X/y', HOME)).toBeNull()
    expect(resolvePath(CWD, '~/x', undefined)).toBeNull()
  })

  test('on Linux: an absolute path stays as it is, /c is a folder not a drive, and .. stops at /', () => {
    expect(resolvePath(null, '/home/robin/proj', undefined, true)).toBe('/home/robin/proj')
    expect(resolvePath('/home/robin/proj', '../other')).toBe('/home/robin/other')
    expect(resolvePath('/home/robin/proj', '/c/x')).toBe('/c/x')
    expect(resolvePath('/home/robin/proj', '~/x', '/home/robin')).toBe('/home/robin/x')
    expect(resolvePath('/home/robin', '../../..')).toBe('/')
    expect(resolvePath('/home/robin/proj', 'a\\b')).toBe('/home/robin/proj/a\\b')
  })
})

// j441: a cd from a folder already resolved extends it (shell.ts stepPath); each command's folder must stay what
// resolvePath gives for the whole walk, and dirHoldsClaude true wherever the folder holds `claude` (any case).
test('j477: backtracking through drive and POSIX roots preserves paths and file hints', () => {
  const steps = ['child', '..', '../..', 'a/b', 'c', '../d', '..', '.', 'e/f/../g', '../..', 'history.jsonl', 'x', '..']
  const line = steps.map(part => `cd ${part}; ls`).join('; ')
  for (const cwd of ['C:/', '/', CWD, '/home/r/.claude']) {
    for (const shell of ['bash', 'powershell'] as const) {
      let path: string | null = cwd
      const rows = parse(line, shell, { cwd, home: HOME }).commands.filter(cmd => cmd.argv[0] === 'ls')
      expect(rows.length).toBe(steps.length)
      for (const [index, step] of steps.entries()) {
        const cmd = rows[index]
        if (!cmd) throw new Error(`missing command ${index}`)
        path = resolvePath(path, step, HOME)
        expect(cmd.dir).toBe(path)
        if (path && fileHint(path)) expect(cmd.dirFileHint).toBe(true)
      }
    }
  }
})

test('cd walk (j441): each folder as resolvePath gives it; the claude fact never misses', () => {
  const words = ['a', 'a/b', '..', '../..', 'a/../b', '.', './x', 'x//y', 'C:/z', '/c/q', '/abs', '~', '~/k', '~x', 'x.', '...', '.Claude', 'claude~1/..', 'D:']
  let seed = 7
  const next = () => (seed = (seed * 1103515245 + 12345) % 2147483648)
  for (const cwd of ['C:/Work/App', 'C:/', '/home/r', '/', 'C:/Users/r/.claude']) {
    for (const shell of ['bash', 'powershell'] as const) {
      for (let round = 0; round < 40; round++) {
        const steps = Array.from({ length: 6 }, () => words[next() % words.length])
        const parsed = parse(steps.map(word => `cd ${word}; ls`).join('; '), shell, { cwd, home: HOME })
        let expected: string | null = cwd
        for (const cmd of parsed.commands) {
          expect(cmd.dir).toBe(expected)
          if (/claude/i.test(cmd.dir ?? '')) expect(cmd.dirHoldsClaude).toBe(true)
          if (cmd.argv[0] === 'cd') expected = resolvePath(expected, cmd.argv[1] ?? '', HOME)
        }
      }
    }
  }
})
