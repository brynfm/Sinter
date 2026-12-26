import { describe, expect, test } from 'claude-code/testing'
import { parse } from '../hooks/shell.ts'
import { gitDirs, hookSkippingPushes, isFable, judge, OWNER_SWITCH_LINE, type JudgeExtra } from '../hooks/rules.ts'

const CWD = 'C:/Dev/Acme'
const HOME = 'C:/Users/Robin'

type Where = {
  shell?: 'bash' | 'powershell'
  sessions?: boolean | ((dir: string) => boolean | undefined)
  kinds?: Record<string, 'file' | 'dir'> // what is on disk, by absolute path; anything else is unknown
  linux?: boolean // run from /home/robin/proj, home /home/robin
  extra?: JudgeExtra // j296: the shared HEAD, the owner's typed commands
}

const verdict = (text: string, where: Where = {}) => {
  const sessions = where.sessions ?? true
  const at = typeof sessions === 'function' ? sessions : () => sessions
  const place = where.linux ? { cwd: '/home/robin/proj', home: '/home/robin' } : { cwd: CWD, home: HOME }
  return judge(parse(text, where.shell ?? 'bash', place), at, path => where.kinds?.[path], where.extra)
}
// why (j761): the reason right after the refused command, then the agreement line (rules.ts g4Plumbing).
const blocked = (rule: string, texts: string[], where: Where = {}, why?: string) => {
  for (const text of texts) {
    const got = verdict(text, where)
    if (got === null || !got.includes(`guard ${rule}`)) throw new Error(`expected ${rule} to block: ${text}\ngot: ${got}`)
    if (why !== undefined && !got.includes(`\` ${why}. ${OWNER_SWITCH_LINE} `)) throw new Error(`expected: ${why}\ngot: ${got}`)
  }
}
const allowed = (texts: string[], where: Where = {}) => {
  for (const text of texts) {
    const got = verdict(text, where)
    if (got !== null) throw new Error(`expected allowed: ${text}\ngot: ${got}`)
  }
}

describe('G1 python with no program', () => {
  test('blocks every interpreter started with no program', () => {
    blocked('G1', [
      'python', 'python3', 'python3.13', 'pythonw', 'pypy3', 'py', 'py -3', 'py -3.13', 'python -u', 'python -X utf8',
      'python -i', 'python -', 'python -i f.py',
      'C:/Users/Robin/AppData/Local/Programs/Python/Python313/python.exe',
      'timeout 10 python', 'bash -c python', 'cmd /c python', 'echo $(python)',
    ])
  })

  test('blocks it in PowerShell too, here-string argument included', () => {
    blocked('G1', [
      'python', '& "C:\\Python313\\python.exe"', 'python - @"\nprint(1)\n"@', 'Start-Process python -NoNewWindow',
      '$v = python', 'powershell -Command python',
    ], { shell: 'powershell' })
  })

  test('blocks it in an unquoted heredoc body and in a redirect target', () => {
    blocked('G1', ['cat <<EOF > n.md\nnote $(python)\nEOF', 'echo x > "$(python)"'])
    blocked('G2', ['cat <<EOF\n$(git add -A)\nEOF', 'echo x > "$(git add -A)"'])
  })

  test('blocks it in every project, set up for /sessions or not', () => {
    blocked('G1', ['python'], { sessions: false })
  })

  test('allows a program, a module, code, or a stdin that is redirected', () => {
    allowed([
      'python f.py', 'python -c "print(1)"', 'python -m pytest -q', "python - <<'EOF'\nprint(1)\nEOF",
      'cat f | python -', 'python - < f.py', 'python -i < f.py', 'python -V', 'python --version', 'python -h',
      'py -3 f.py', 'py -0', 'py --list', 'python -u f.py', 'python -X utf8 f.py', 'python -ccode', 'python -mpytest',
      'python3 -I -c x', 'python -- f.py', 'python -W ignore f.py', 'echo python', 'pip install x', 'pytest -q',
    ])
    allowed(['Start-Process python -ArgumentList "f.py"', "'print(1)' | python -", 'python -c "print(1)"'], {
      shell: 'powershell',
    })
  })

  // A PowerShell argument in `( ... )`: the words after it stay with the command it belongs to (refusal sample
  // 2026-12-05, docs/evidence/guard-refusals-2026-12-17.md); the commands inside it are still judged.
  test('a PowerShell word after a ( ... ) argument is no command of its own', () => {
    allowed([
      "Test-Path (Join-Path (Split-Path $py) 'pythonw.exe')",
      "\"p: \" + (Test-Path (Join-Path (Split-Path $py) 'pythonw.exe'))",
      "Join-Path (Split-Path $py) 'python.exe'",
    ], { shell: 'powershell' })
    blocked('G1', ['Write-Output (python)', 'Write-Output (Split-Path $p) (python)', '(python)', 'if (python) { 1 }'], {
      shell: 'powershell',
    })
  })
})

describe('G2 sweeping add', () => {
  test('blocks every sweeping form', () => {
    blocked('G2', [
      'git add -A', 'git add --all', 'git add -u', 'git add --update', 'git add .', 'git add "."', "git add '*'",
      'git add :/', 'git add -- .', 'git add -vA', 'git -C /c/Dev/Acme add -A', 'git -c core.x=1 add -A',
      'git --no-pager add .', 'git add ./', 'git add :(top)',
    ])
    blocked('G2', ['git add -A'], { shell: 'powershell' })
  })

  test('allows named files, a pathspec file, intent-to-add and dry runs', () => {
    allowed(['git add a.txt b/c.txt', 'git add --pathspec-from-file=f', 'git add -N new.txt', 'git add -An'])
  })

  test('allows -A and -u limited to named paths, which stage only those (Fable review M9)', () => {
    allowed(['git add -u a.txt', 'git add -A docs/x.md', 'git add -u -- a b', 'git add --all -- a'])
    blocked('G2', ['git add -u .', 'git add -A -- .', 'git add -u :/'])
  })

  test('applies only in projects set up for /sessions', () => {
    allowed(['git add -A'], { sessions: false })
  })
})

describe('G3 commit without paths', () => {
  test('blocks a commit that would take the whole index or every change', () => {
    blocked('G3', [
      'git commit -m x', 'git commit -am x', 'git commit -a -m x -- f', 'git commit --all -m x -- f',
      'git commit --amend -m x -- f', 'git commit -m x -- .', 'git commit -m x :/', 'git commit -i -m x -- f',
      "git commit -F - <<'EOF'\nmsg\nEOF", 'git -c user.name=x commit -m x',
    ])
  })

  test('allows a commit by pathspec in every message form', () => {
    allowed([
      'git commit -m x -- a b', 'git commit -F msg.txt -- a', 'git commit -m "x" a.txt', 'git commit -mx -- a',
      'git commit --message=x -- a', 'git commit --pathspec-from-file=f -m x', 'git commit --dry-run',
      'git commit-tree T -p P -F m', 'git commit -m "git add -A was wrong" -- a',
      'git commit -m "$(cat <<\'EOF\'\nSkills cut (fewer tokens)\n\ngit add -A\nEOF\n)" -- a b',
      "git commit -q -F - -- a.md <<'EOF'\nFix (the thing)\nEOF",
    ])
    allowed(["git commit -m @'\nFix (the thing)\n'@ -- a"], { shell: 'powershell' })
  })

  test('applies only in projects set up for /sessions', () => {
    allowed(['git commit -am x'], { sessions: false })
  })

  test('blocks a folder as a pathspec: it commits every change under it, other sessions\' edits included (I7)', () => {
    const kinds = { 'C:/Dev/Acme/Plugins': 'dir', 'C:/Dev/Acme/Plugins/a.cpp': 'file' } as const
    blocked('G3', ['git commit -m x -- Plugins', 'git commit -m x -- Plugins/a.cpp Plugins/'], { kinds })
    blocked('G3', ['cd /c/Dev && git -C Acme commit -m x -- Plugins'], { kinds })
    allowed(['git commit -m x -- Plugins/a.cpp', 'git commit -m x -- Plugins/new.cpp'], { kinds })
  })
})

describe('G4 destroying others work', () => {
  test('blocks restores, resets, stashes, cleans and branch moves', () => {
    blocked('G4', [
      'git checkout -- a', 'git checkout HEAD -- a', 'git checkout .', 'git checkout main', 'git checkout -b x',
      'git switch main', 'git restore a', 'git restore -W --staged a', 'git reset --hard', 'git reset --keep HEAD~1',
      'git reset --soft HEAD~1', 'git reset', 'git reset HEAD~1', 'git stash', 'git stash push', 'git stash save x',
      'git stash drop', 'git stash clear', 'git clean -fdx', 'git clean -f', 'git rebase main', 'git merge x',
      'git pull',
    ])
  })

  test('a worktree is removed by the command that takes its links away first, in any repository', () => {
    const typed = ['git worktree remove x', 'git -C ../y worktree remove --force x', 'git worktree remove -f -f "x y"']
    for (const sessions of [true, false]) blocked('G4', typed, { sessions })
    const extra = { sessions: 'python "/s/sessions.py"' }
    const told = [['../x', 'C:/Dev/x'], ['"a b"', '"C:/Dev/Acme/a b"'], ['$TREE', '<path>'], ['"a;b"', '<path>'],
      ['', '<path>'], ['-- -x', '<path>']] as const
    for (const [given, word] of told) {
      const said = verdict(`git worktree remove -f ${given}`, { extra }) ?? ''
      expect(said).toContain(`Run \`python "/s/sessions.py" worktrees --remove ${word}\`:`)
    }
    expect(verdict('git --git-dir=../y/.git worktree remove x', { extra })).toContain('--remove <path>`')
    expect(verdict('git worktree remove x') ?? '').not.toContain('sessions.py')
    allowed(['git worktree list', 'git worktree add remove', 'git worktree remove -h', 'git worktree unlock remove'])
  })

  test('allows unstaging, looking, and stashing named paths', () => {
    allowed([
      'git checkout', 'git restore --staged a', 'git restore -S a', 'git reset -- a', 'git reset HEAD a',
      'git stash list', 'git stash show', 'git stash pop', 'git stash push -- a b', 'git clean -n', 'git clean -fn',
      'git merge-base a b', 'git checkout --help', 'git status', 'git diff -- a', 'git log --oneline -3',
    ])
  })

  test('a fast-forward-only merge of one branch is allowed: git refuses to overwrite uncommitted and ignored files', () => {
    allowed([
      'git merge --ff-only --no-overwrite-ignore ci-linux', 'git merge -q --no-overwrite-ignore --ff-only feature/park',
    ])
    blocked('G4', [
      'git merge --ff-only ci-linux', 'git merge --ff-only --no-overwrite-ignore --overwrite-ignore x',
      'git merge --no-overwrite-ignore x', 'git merge --ff-only --no-overwrite-ignore', 'git merge --ff x', 'git merge --abort',
      'git pull --ff-only --no-overwrite-ignore',
      'git merge --ff-only --no-overwrite-ignore a b', 'git merge --ff-only --no-overwrite-ignore --no-ff x',
      'git merge --squash --ff-only --no-overwrite-ignore x', 'git merge --ff-only --no-overwrite-ignore -s ours x',
      'git merge --ff-only --no-overwrite-ignore -X theirs x', 'git merge --ff-only --no-overwrite-ignore -- x',
      'git merge --ff-only --no-overwrite-ignore --autostash x',
    ])
    expect(verdict('git merge x') ?? '').toContain('git merge --ff-only --no-overwrite-ignore <branch>')
  })

  test('a reset naming one word unstages it when the word is a path on disk, else moves the branch (M9)', () => {
    const kinds = { 'C:/Dev/Acme/docs': 'dir', 'C:/Dev/Acme/README': 'file' } as const
    allowed(['git reset docs', 'git reset README', 'git reset -q docs'], { kinds })
    blocked('G4', ['git reset main', 'git reset docs'], {})
  })

  test('blocks a stash, reset or unstage whose pathspec sweeps the whole tree (Fable review C1, I6)', () => {
    blocked('G4', [
      'git stash push -- .', 'git stash push .', 'git stash -- .', 'git stash push -- :/', "git stash push -- '*'",
      'git stash push -u -- .', 'git stash push --include-untracked .',
      'git reset -- .', 'git reset .', 'git reset HEAD -- .', 'git reset -q HEAD .', 'git restore --staged .',
      'git restore -S -- :/',
    ])
  })

  test('PowerShell stop-parsing --% hides nothing from the rules (Fable review C2)', () => {
    blocked('G2', ['git --% add .', 'git --% add -A'], { shell: 'powershell' })
    blocked('G3', ['git --% commit -m "x"', 'git --% commit -am x'], { shell: 'powershell' })
    blocked('G4', ['git --% checkout -- f', 'git --% stash'], { shell: 'powershell' })
    allowed(['git --% log --format=%H', 'git --% commit -m "x" -- a.txt'], { shell: 'powershell' })
  })

  test('a pathspec that climbs to the working folder or above sweeps like . (Fable review I7)', () => {
    blocked('G3', ['git commit -m x -- ../Acme', 'git commit -m x -- ..', 'cd Plugins && git commit -m x -- ..'])
    blocked('G2', ['git add ../Acme'])
    blocked('G4', ['git stash push -- ..', 'git reset -- ../Acme'])
    allowed(['git commit -m x -- ../Acme/a.txt', 'cd Plugins && git commit -m x -- ../docs/a.md'])
  })

  test("names the project's own shared-file rule, touch, and undoing your own edit; no one project's paths", () => {
    const text = verdict('git checkout HEAD -- a') ?? ''
    expect(text).toContain('.claude/rules/sessions.md')
    expect(text).toContain('this repository or a folder above it') // j228 review W11: a workspace's inner repositories hold none
    expect(text).not.toContain('Acme')
    expect(text).toContain('touch')
    expect(text).toContain('git diff -- <path>')
  })
})

describe('where a command runs', () => {
  const acmeOnly = (dir: string) => dir.startsWith('C:/Dev/Acme')

  test('a cd or -C into another repository is judged there', () => {
    allowed(['cd /c/Dev/ClaudeSessions && git commit -am x', 'git -C /c/Dev/ClaudeSessions add -A'], {
      sessions: acmeOnly,
    })
    blocked('G2', ['cd /c/Dev/ClaudeSessions && cd ../Acme && git add -A'], { sessions: acmeOnly })
  })

  // D-F1: a directory the command does not spell out (a variable, `cd -`, `popd` on an empty stack) is judged as the
  // session's own; only literal sweeps judge there, since paths under an unknown folder cannot be read.
  const atCwd = (dir: string) => dir === CWD
  const unreadable = {
    G2: ['cd $X && git add -A', 'cd "$(git rev-parse --show-toplevel)" && git add -A', 'cd -; git add .', 'popd; git add -A'],
    G3: ['git -C "$R" commit -am x', 'cd $X && git commit -m x'],
    G4: ['cd -; git reset --hard', 'git -C $R stash'],
  }
  test("a directory the command hides is judged as the session's project: the git rules stay on", () => {
    for (const [rule, texts] of Object.entries(unreadable)) blocked(rule, texts, { sessions: atCwd })
    blocked('G2', ['Set-Location $repo; git add .', 'Pop-Location; git add -A'], { shell: 'powershell', sessions: atCwd })
    expect(verdict('cd $X && git add -A', { sessions: atCwd })).toContain("judged as this session's project")
    expect(verdict('git add -A', { sessions: atCwd })).not.toContain("judged as this session's project")
  })

  test('there, files named by path still pass', () => {
    allowed(['cd $X && git add src/a.ts', 'git -C "$R" commit -m x -- src/a.ts', 'cd $X && git status', 'cd - && git log'], {
      sessions: atCwd,
    })
  })

  test("the session's own folder outside a /sessions project, or not known, leaves them off", () => {
    for (const texts of Object.values(unreadable)) allowed(texts, { sessions: (dir: string) => dir === 'C:/Dev/Other' })
    allowed(['cd $X && git add -A'], { sessions: () => undefined })
    allowed(['git add -A'], { sessions: () => undefined })
    expect(judge(parse('cd $X && git add -A', 'bash', { cwd: null, home: HOME }), () => true)).toBeNull()
  })

  test('gitDirs lists each directory a git command runs in, the session folder for one it cannot read', () => {
    const parsed = parse('git status; git -C /c/Dev/x add a; cd $Y && git add b', 'bash', { cwd: CWD, home: HOME })
    expect(gitDirs(parsed)).toEqual([CWD, 'C:/Dev/x'])
    expect(gitDirs(parse('git -C /c/Dev/x status; cd $Y && git add b', 'bash', { cwd: CWD, home: HOME }))).toEqual([
      'C:/Dev/x',
      CWD,
    ])
  })
})

// Final N4: a push that skips the hooks (the pre-push scan, an autonomous project's only secret check, D11).
describe('hookSkippingPushes: the directories of pushes that skip the hooks', () => {
  const dirs = (text: string, shell: 'bash' | 'powershell' = 'bash') => hookSkippingPushes(parse(text, shell, { cwd: CWD, home: HOME }))
  const skipping = [
    'git push --no-verify',
    'git push origin main --no-verify',
    'git push --no-verif origin main', // git takes a long option's unique prefix
    'git push --no-ver',
    'git -c core.hooksPath=/dev/null push',
    'git -c core.hookspath= push origin main',
    'git -c CORE.HOOKSPATH=x push',
    'git -c core.hooksPath push', // bare key = true: no hooks folder
    'git --config-env core.hooksPath=EMPTY push',
    'git --config-env=core.hooksPath=EMPTY push',
    'git -c user.name=x -c core.hooksPath=nul push',
    'cd /c/Dev/Acme && git push --no-verify',
    'git status; git push --no-verify',
    'cd $X && git push --no-verify', // D-F1: a folder the command hides is the session's own
    'git -C "$R" push --no-ver',
    'git push --no-verify && cat <<EOF\nnever closed', // an uncertain parse is judged on what it read
  ]
  for (const text of skipping) test(`skips: ${JSON.stringify(text)}`, () => expect(dirs(text)).toEqual([CWD]))
  test('PowerShell too', () => expect(dirs('git push --no-verify origin main', 'powershell')).toEqual([CWD]))
  test('the directory is the one the push runs in', () => {
    expect(dirs('git -C /c/Dev/x push --no-verify')).toEqual(['C:/Dev/x'])
  })
  const kept = [
    'git push',
    'git push origin main',
    'git push --verify',
    'git push --no-thin',
    'git -c user.name=x push',
    'git -c core.hooksPathX=1 push',
    'git commit --no-verify -m x', // a commit's hooks are not the push scan
    'git -c core.hooksPath=x commit -m y',
    'echo git push --no-verify',
    'git log --grep=--no-verify',
  ]
  for (const text of kept) test(`keeps the hooks: ${JSON.stringify(text)}`, () => expect(dirs(text)).toEqual([]))
})

describe('text that is not a command', () => {
  test('comments, messages and heredoc bodies naming forbidden commands', () => {
    allowed([
      '# git add -A\necho hi', 'echo "git add -A"', "cat <<'EOF' > notes.md\ngit add -A\npython\nEOF",
      'grep -n "git checkout --" CLAUDE.md',
    ])
  })

  // Bash runs the lines before a parse error and a command whose heredoc never closes (warning only), so an uncertain
  // parse is judged on the commands it read; text a quote or heredoc swallowed is never read as commands.
  test('an uncertain parse is judged on the commands it read', () => {
    blocked('G2', ['git add -A\necho "unclosed', 'git add -A && cat <<EOF\nnever closed', 'git add . && git commit -F - <<EOF\nmsg'])
    blocked('G1', ['python\necho "unclosed'])
    allowed(['echo "git add -A', "echo 'git add -A", 'cat <<EOF\ngit add -A\npython', 'git commit -F - -- a.ts <<EOF\nmsg'])
  })
})

// D-F8: a heredoc word with a dash or dot, and a PowerShell here-string right after `=`, parse for certain.
describe('heredoc and here-string spellings', () => {
  test('a heredoc word with a dash closes, so the sweep before it is read', () => {
    blocked('G2', ['git add -A && git commit -F - <<END-MSG\nfix: x\nEND-MSG'])
    blocked('G3', ['git commit -F - <<END-MSG\nfix: x\nEND-MSG'])
    allowed(['git add a.ts && git commit -F - -- a.ts <<END-MSG\ngit add -A was wrong\nEND-MSG\necho done'])
  })

  test('a here-string after = keeps its body out of the commands', () => {
    allowed(['$m=@"\nsay "it" and git add -A\n"@\ngit commit -m $m -- a.ts'], { shell: 'powershell' })
    blocked('G2', ['$m=@"\nmsg\n"@\ngit add -A'], { shell: 'powershell' })
  })

  // M1: each case fails with only its own D-F8 change reverted (old word class: `END` never closes and swallows the
  // last line; old here-string condition: an odd quote in the body folds the body into one word).
  test('a dashed heredoc word closes before the line after it', () => {
    blocked('G2', ['git commit -F - -- a.ts <<END-MSG\nmsg\nEND-MSG\ngit add -A'])
  })

  test('a here-string after = with an odd quote in its body stays out of the commands', () => {
    allowed(['$m=@"\nsay "x\ngit add -A\n"@\ngit commit -m $m -- a.ts'], { shell: 'powershell' })
  })
})

// M2/M6/M7: `<<` that is a shift or text is no heredoc, so the line after it is still read.
describe('<< that is no heredoc', () => {
  test('a shift inside $(( )) or (( )) is skipped', () => {
    blocked('G2', ['echo $((1<<20))\ngit add -A', '((x = 1<<20))\ngit add -A', 'echo $((1+(2)<<3))\ngit add -A'])
  })

  test('a shift inside python -c "..." does not swallow the lines after it', () => {
    blocked('G2', ['python -c "print(1<<20)"\ngit add -A', 'python -c "print(1 << 2)"\ngit add -A', 'echo "a <<EOF b"\ngit add -A'])
    blocked('G1', ['python -c "print(1<<20)"\npython'])
  })

  test('a heredoc inside "$(...)" still closes and hides its body', () => {
    allowed([
      'git commit -m "$(cat <<\'EOF\'\ngit add -A\nEOF\n)" -- a.ts',
      'git commit -m "$(cat <<EOF\npython\nEOF\n)" -- a.ts',
    ])
    blocked('G2', ['git commit -m "$(cat <<\'EOF\'\nmsg\nEOF\n)" -- a.ts\ngit add -A'])
  })

  test('common safe forms with parentheses, shifts and heredocs still pass', () => {
    allowed([
      'git status', 'git add src/a.ts && git commit -m "fix (a) <<b" -- src/a.ts', 'echo $((1<<2))', 'python -c "print(1<<2)"',
      'x=$(( (1+2) << 3 ))\ngit status', 'for i in 1 2; do echo $((i<<1)); done', '(cd a && make)\ngit log -1',
      'cat <<EOF > n.md\ngit add -A\npython\nEOF', 'git commit -m "$(cat <<\'EOF\'\nmsg (x)\nEOF\n)" -- a.ts', '[ -f x ] && git status',
      'uv run pytest -q', 'uv --directory x run pytest', 'out=$(git diff -- a.ts)\necho "$out"',
    ])
  })

  test('an unclosed (( on a line does not turn heredoc detection off', () => {
    allowed(['((cd a && make) || true) && cat <<EOF > notes.md\npython\nEOF', 'echo "see ((x" && cat <<EOF > n.md\ngit add -A\nEOF'])
    blocked('G2', ['((cd a && make) || true) && cat <<EOF > notes.md\nmsg\nEOF\ngit add -A'])
  })
})

// D-F6: launch prefixes the guard unwraps.
describe('launch prefixes', () => {
  test('a runner or sudo before python with no program is G1', () => {
    blocked('G1', [
      'uv run python', 'uv run --with rich python', 'uv run --python 3.12 python', 'poetry run python', 'pipenv run python',
      'pdm run python', 'hatch run python', 'rye run python', 'conda run -n x python', 'conda run --prefix ./env python',
      'mamba run -n x python', 'sudo python', 'sudo -u bob python3', 'doas python',
    ])
    blocked('G1', ['uv run python', 'conda run -n x python', 'sudo python'], { shell: 'powershell' })
  })

  test('a global option of the runner before run still unwraps (M5)', () => {
    blocked('G1', [
      'uv --directory x run python', 'uv --project x run python', 'uv --directory=x run python', 'uv -q run python',
      'uv --directory x run --with rich python', 'poetry -C x run python', 'hatch -e dev run python', 'hatch run -e dev python',
      'pdm -p x run python', 'conda -n x run python',
    ])
    blocked('G1', ['uv --directory x run python'], { shell: 'powershell' })
    allowed(['uv --directory x run pytest', 'uv --directory x pip install x', 'poetry -C x run pytest', 'hatch -e dev run pytest', 'uv --version'])
  })

  test('a runner with a program passes', () => {
    allowed([
      'uv run python -c "x"', 'uv run python f.py', 'uv run pytest -q', 'uv pip install x', 'uv sync', 'poetry install',
      'poetry run pytest', 'conda run -n x python f.py', 'pipenv run python -m pytest', 'sudo apt-get install -y git',
      'uv run', 'sudo -i',
    ])
  })

  test('eval and sudo before git are read', () => {
    blocked('G2', ['eval "git add -A"', "eval 'git add .'", 'eval git add -A', 'sudo git add -A'])
    blocked('G3', ['sudo git commit -am x', 'sudo -u bob git commit -am x', 'doas git commit -am x'])
    blocked('G3', ['sudo git commit -am x'], { shell: 'powershell' })
    allowed(['eval "git add a.ts"', 'eval "$(ssh-agent -s)"', 'sudo git status'])
  })
})

// D-F7: git forms that sweep or discard.
describe('more git forms that sweep or discard', () => {
  test('git rm of the tree or recursive is G4', () => {
    blocked('G4', ['git rm -r .', 'git rm -rf src', 'git rm -r --cached build', 'git rm .', 'git rm --cached ./*', 'git rm -r :/'])
    allowed(['git rm a.txt', 'git rm --cached a.txt', 'git rm -n -r .', 'git rm --dry-run -r src'])
  })

  test('checkout-index forced or of the whole index is G4; an export elsewhere passes', () => {
    blocked('G4', [
      'git checkout-index -f -a', 'git checkout-index -a', 'git checkout-index --all --force', 'git checkout-index -fa',
      'git checkout-index -f -- a.txt', 'git checkout-index -a -f --prefix=./', 'git checkout-index -a --prefix=$X/',
    ])
    allowed(['git checkout-index -- a.txt', 'git checkout-index -u -- a.txt', 'git checkout-index -a -f --prefix=export/'])
  })

  test('bisect moves HEAD: G4; reading its log passes', () => {
    blocked('G4', ['git bisect start', 'git bisect good', 'git bisect bad HEAD~3', 'git bisect reset', 'git bisect run make'])
    allowed(['git bisect log', 'git bisect view', 'git bisect visualize', 'git bisect help', 'git bisect terms', 'git bisect'])
  })

  test('the tree spelled with a trailing wildcard sweeps', () => {
    blocked('G2', ['git add ./*', 'git add .\\\\*', 'git add "./*"', 'git add **', 'git add "**/*"', "git add '*.*'", 'git add ../*'], {})
    blocked('G2', ['git add .\\*', 'git add ./**'], { shell: 'powershell' })
    blocked('G4', ['git stash push -- ./*', 'git reset -- "**/*"'])
    allowed(['git add src/*', 'git add "src/*.ts"', 'git add ./src/a.ts'])
  })

  test('a wildcard pathspec in a commit is refused like a folder', () => {
    blocked('G3', ["git commit -m x -- 'src/*'", 'git commit -m x -- "*.ts"', "git commit -m x -- 'a?.txt'", "git commit -m x -- 'f[12].ts'"])
    allowed(['git commit -m "fix [x]? *now*" -- a.ts'])
    expect(verdict("git commit -m x -- 'src/*'")).toContain('wildcard')
  })

  test('a literal bracket path that is a file on disk is no wildcard (M4)', () => {
    const kinds = { 'C:/Dev/Acme/app/[id]/page.tsx': 'file', 'C:/Dev/Acme/app/[slug].tsx': 'file' } as const
    allowed(["git commit -m x -- 'app/[id]/page.tsx'", "git commit -m x -- 'app/[slug].tsx' a.ts"], { kinds })
    blocked('G3', ["git commit -m x -- 'app/[id]/page.tsx'"]) // unknown on disk: read as a class
    blocked('G3', ["git commit -m x -- 'app/[id]/*.tsx'"], { kinds }) // a `*` is always a wildcard
  })
})

describe('the shared-file commit recipe', () => {
  test('both of its calls pass', () => {
    const calls = [
      [
        'cd /c/Dev/Acme',
        'p=docs/playtest-queue.md',
        'd="Saved/SharedCommit/$CLAUDE_PID"',
        'c="$d/$(printf \'%s\' "$p" | tr / _)"',
        'mkdir -p "$d"',
        'git rev-parse "HEAD:$p" > "$c.base"',
        'git cat-file blob "HEAD:$p" > "$c.orig"',
        'cp "$c.orig" "$c"',
        'echo "$c"',
      ].join('\n'),
      [
        'set -euo pipefail',
        'cd /c/Dev/Acme',
        'D="Saved/SharedCommit/$CLAUDE_PID"',
        'PATHS=(docs/playtest-queue.md)',
        'COPIES=("$D/docs_playtest-queue.md")',
        'MSG="$D/msg.txt"',
        'OLD=$(git rev-parse HEAD)',
        'for i in "${!PATHS[@]}"; do',
        '  p=${PATHS[$i]}; c=${COPIES[$i]}',
        '  # The shared index must hold HEAD\'s version of this path, or exactly this commit\'s: the last loop rewrites it.',
        '  staged=$(git ls-files -s -- "$p" | cut -d\' \' -f2)',
        '  headblob=$(git rev-parse -q --verify "$OLD:$p" || true)',
        '  [ "$staged" = "$headblob" ] || [ "$staged" = "$(git hash-object --path="$p" "$c")" ] || { echo "STOP: $p is staged by someone else"; exit 1; }',
        '  if [ -f "$c.base" ]; then',
        '    [ "$headblob" = "$(cat "$c.base")" ] || { echo "STOP: $p changed in HEAD since the copy was taken - take a new copy"; exit 1; }',
        '  fi',
        'done',
        'IDX="$(git rev-parse --absolute-git-dir)/index-shared-commit-$$"',
        'export GIT_INDEX_FILE="$IDX"',
        'git read-tree "$OLD"',
        'for i in "${!PATHS[@]}"; do',
        '  p=${PATHS[$i]}; c=${COPIES[$i]}',
        '  mode=$(git ls-tree "$OLD" -- "$p" | cut -d\' \' -f1)',
        '  git update-index --add --cacheinfo "${mode:-100644},$(git hash-object -w --path="$p" "$c"),$p"',
        'done',
        'TREE=$(git write-tree)',
        'unset GIT_INDEX_FILE',
        'rm -f "$IDX"',
        'NEW=$(git commit-tree "$TREE" -p "$OLD" -F "$MSG")',
        'git update-ref -m "commit (shared-file): $(head -1 "$MSG")" "$(git symbolic-ref HEAD)" "$NEW" "$OLD"',
        'for p in "${PATHS[@]}"; do',
        '  git update-index --add --cacheinfo "$(git ls-tree "$NEW" -- "$p" | cut -d\' \' -f1),$(git rev-parse "$NEW:$p"),$p"',
        'done',
        'git log --oneline -1',
      ].join('\n'),
    ]
    allowed(calls)
    // j296 D3: with the shared HEAD read, its `read-tree` under a private index and its old-value `update-ref` pass
    allowed(calls, { extra: { sharedHead: () => 'refs/heads/main' } })
  })
})

// j761: the shared tree's HEAD as command.ts reads it (refs.ts SharedHead). WORKTREE: an agent's linked worktree of
// the same repository (its own tree not shared, the refs still are). Parity: tests/test_codex_guard_git.py, which
// also compares each reason (the 4th argument of blocked) with Codex's.
const SHARED: Where = { extra: { sharedHead: () => 'refs/heads/main' } }
const WORKTREE: Where = { sessions: false, extra: { sharedHead: () => 'refs/heads/main' } }
const UNREAD: Where = { extra: { sharedHead: () => null } }
const DETACHED: Where = { extra: { sharedHead: () => 'a'.repeat(40) } }
const OFF: Where = {} // no shared tree set up for /sessions (a scratch repo): the ref rules off
const RENAMES = 'renames the shared branch; git points the shared HEAD at the new name, under every session in the shared tree'
const WRITES_FILES = 'writes the files in the shared tree from another tree (`-u`)'
const DELETES = 'deletes HEAD or the shared branch'
const POINTS = 'points the shared HEAD at another branch'
const DELETES_HEAD = 'deletes HEAD'

describe('G4 shared branch', () => {
  test('j761: renaming the shared branch or HEAD refused, from the shared tree and from a worktree', () => {
    blocked('G4', [
      'git branch -m main renamed', 'git branch -M main renamed', 'git branch --move main renamed',
      'git branch --mo main renamed', 'git branch -f -m main renamed', 'git branch -fM main renamed',
      'git branch -m Main renamed', 'git branch -m HEAD renamed', 'git branch -m "$B" renamed',
      'git branch -m -- main renamed', 'git -C C:/Dev/Acme branch -M main renamed',
    ], SHARED, RENAMES)
    blocked('G4', ['git branch -m main renamed', 'git branch -M "$(git branch --show-current)" x'], WORKTREE, RENAMES)
  })

  test('j761: one word renames the current branch: refused in the shared tree, a worktree renames its own', () => {
    blocked('G4', ['git branch -m renamed', 'git branch -M renamed', 'git branch --move renamed'], SHARED, RENAMES)
    allowed(['git branch -m renamed', 'git branch -M renamed'], WORKTREE)
  })

  test('j761 review F2: the value of --sort and --format (or a unique prefix) is no branch name', () => {
    blocked('G4', [
      'git branch -m --sort refname main renamed', 'git branch -m --format x main renamed',
      'git branch -m --so refname main renamed', 'git branch -m --form x main renamed',
      'git branch -m --sort refname renamed',
    ], SHARED, RENAMES)
    blocked('G4', ['git branch -m --sort refname main renamed'], WORKTREE, RENAMES)
    allowed(['git branch -m --sort refname other renamed', 'git branch -m --sort=refname other renamed',
      'git branch -m --format=x other renamed'], SHARED)
  })

  test('j761: another branch, copies, and the forms git refuses itself stay allowed', () => {
    allowed([
      'git branch -m other renamed', 'git branch -M other renamed', 'git branch -f other HEAD~1',
      'git branch -D other', 'git branch -c main copied', 'git branch -C main copied', 'git branch x',
      'git branch', 'git branch --list', 'git branch -u origin/main', 'git branch -um', 'git branch -m',
      'git branch -f main HEAD~1', 'git branch -D main', 'git branch -d main', 'git branch -M other main',
      'git branch -h',
    ], SHARED)
    allowed(['git branch -m main renamed', 'git branch -m renamed'], OFF)
  })

  test('j761: HEAD unreadable: any branch may be it; detached: only HEAD itself', () => {
    blocked('G4', ['git branch -m other renamed', 'git branch -m renamed'], UNREAD, RENAMES)
    allowed(['git branch -c other copied'], UNREAD)
    blocked('G4', ['git branch -m HEAD renamed'], DETACHED, RENAMES)
    allowed(['git branch -m main renamed', 'git branch -m renamed'], DETACHED)
  })

  test('j761: read-tree flags may come clustered', () => {
    blocked('G4', ['git read-tree -mu a b', 'GIT_INDEX_FILE=x git read-tree -mu a b', 'git read-tree -um a b'], SHARED,
      WRITES_FILES)
    allowed(['git read-tree -mn a b', 'git read-tree -nmu a b'], SHARED) // Codex refuses -m under a private index too
  })

  test('j761 review F1: read-tree options in order: a value word, --no-dry-run and -- end no dry run', () => {
    blocked('G4', [
      'git read-tree -n --no-dry-run --reset -u main', 'git read-tree --reset -u --index-o -n main',
      'git read-tree --reset -u --index-output -n main', 'git read-tree --reset -u --index-output --dry-run main',
      'git read-tree --reset -u --prefix -n main', 'git read-tree --reset -u --exclude-per-directory -n main',
      'git read-tree --reset -u main -- -n', 'git read-tree -n --no-dry --reset -u main',
      'git read-tree --dry-run --bogus --reset -u main',
    ], SHARED, WRITES_FILES)
    allowed(['git read-tree --no-dry-run -n --reset -u main', 'git read-tree --reset -u --index-output=x -n main',
      'git read-tree --dry-ru --reset -u main'], SHARED)
  })

  test('j761 review F4: a short cluster is read letter by letter, m taking a value', () => {
    blocked('G4', ['git update-ref -dm x refs/heads/main'], SHARED, DELETES)
    blocked('G4', ['git update-ref -dm x refs/heads/main'], WORKTREE, DELETES)
    blocked('G4', ['git symbolic-ref -qm x HEAD refs/heads/other'], SHARED, POINTS)
    blocked('G4', ['git symbolic-ref -dm x HEAD', 'git symbolic-ref -qdm x HEAD'], SHARED, DELETES_HEAD)
    allowed(['git symbolic-ref -qm x HEAD', 'git update-ref -qm x refs/heads/main a b'], SHARED)
  })
})

describe('on Linux', () => {
  const project = (dir: string) => dir === '/home/robin/proj' || dir.startsWith('/home/robin/proj/')

  test('the git rules apply in the project, following cd, -C and ~', () => {
    blocked('G2', ['git add -A', 'cd sub && git add -A', 'git add ..', 'git -C /home/robin/proj add .', 'cd ~/proj && git add -A'], {
      linux: true,
      sessions: project,
    })
  })

  test('and stay off outside it', () => {
    allowed(['cd /tmp && git add -A', 'git -C /srv/other add -A', 'cd /c/Dev && git add -A'], { linux: true, sessions: project })
  })

  test('a folder as a commit pathspec is refused there too', () => {
    blocked('G3', ['git commit -m x -- src'], { linux: true, sessions: project, kinds: { '/home/robin/proj/src': 'dir' } })
  })
})

describe('G8 claude from a tool call without an explicit non-Fable model (j116 D6)', () => {
  // M3: one Fable rule in all four predicates; the same rows as skills/sessions/tests/test_fable.py FABLE_ROWS.
  test('isFable: trimmed, any case, a trailing [..] dropped; fable, fable-..., or holding claude-fable', () => {
    const table: [string, boolean][] = [
      ['fable', true], ['Fable', true], [' FABLE ', true], ['fable[1m]', true], ['fable-5-2', true], ['Fable-5-2[1m]', true],
      ['claude-fable-5', true], ['CLAUDE-FABLE-5-2[1m]', true], ['us.anthropic.claude-fable-5-v1', true],
      ['fables', false], ['fable5', false], ['fable_x', false], ['fable.x', false], ['xfable', false], ['not-fable', false],
      ['fable[[1m]', true], ['fable[]', true], ['fable[1][2]', false], ['fable]', false], [']', false],
      ['fable[1m]x', false], ['opus', false], ['claude-opus-5-5', false], ['inherit', false], ['', false],
    ]
    for (const [model, fable] of table) expect([model, isFable(model)]).toEqual([model, fable])
  })

  test('a model holding a long run of [ is read in time', () => {
    const start = performance.now()
    for (const end of ['x', ']x]']) expect(isFable(`claude-opus-4${'['.repeat(130000)}${end}`)).toBe(false)
    expect(performance.now() - start).toBeLessThan(2000) // read once per `[`: over 10 s
  })

  test('blocks no --model, a Fable --model, or one that cannot be read', () => {
    blocked('G8', [
      'claude -p "hi"', 'claude --print "hi"', 'claude -p --model fable x', 'claude -p --model=fable x',
      'claude -p --model claude-fable-5-2 x', "claude -p --model 'Fable[1m]' x", 'claude -p --model "FABLE" x',
      'claude -p --model=claude-fable-5-2[1m] x', 'claude --model opus --model fable -p x', 'claude -p --model= x',
      'claude -p --model $MODEL x', 'claude -cp hi', 'claude -p --model opus --fallback-model fable x',
      'claude.exe -p x', 'claude.cmd -p x', '/c/Users/Robin/.local/bin/claude -p x',
      'C:/Users/Robin/.local/bin/claude.exe -p --model fable x',
    ])
  })

  test('blocks it without -p too: a tool call has no terminal, so every claude run is headless (review I2)', () => {
    blocked('G8', [
      'claude', 'claude "hi"', 'claude --model fable', 'claude --model fable "hi"', 'echo x | claude', 'claude < f.txt',
      'claude -c', 'claude --resume abc "go on"', 'claude --bg "x"', 'claude config',
    ])
    blocked('G8', ['claude', '& claude "hi"', 'claude.exe --model fable "hi"'], { shell: 'powershell' })
  })

  test('blocks an alias it cannot prove is not Fable, default and best included (review I1)', () => {
    blocked('G8', [
      'claude -p --model default x', 'claude -p --model best x', 'claude --model Default x', 'claude --model gizmo x',
      'claude --model=best[1m] x',
    ])
  })

  test('blocks when any --model or --fallback-model value is Fable, whichever wins (review M7)', () => {
    blocked('G8', [
      'claude -p --model fable --model opus x', 'claude -p --model opus --fallback-model sonnet,fable x',
      'claude -p --fallback-model=claude-fable-5-2 --model opus x',
    ])
  })

  test('blocks it through wrappers the parser unwraps', () => {
    blocked('G8', [
      'bash -c "claude -p hi"', 'env FOO=1 claude -p hi', 'timeout 60 claude -p hi', 'echo x | claude -p',
      'cd sub && claude -p hi', 'sudo claude -p hi', 'nohup claude -p --model fable x',
    ])
  })

  test('blocks a model given only by the env, or a Fable model the env sets beside --model', () => {
    blocked('G8', [
      'ANTHROPIC_MODEL=fable claude -p hi', 'ANTHROPIC_MODEL=opus claude -p hi',
      'CLAUDE_CODE_SUBAGENT_MODEL=fable claude -p --model opus x',
      'env CLAUDE_CODE_SUBAGENT_MODEL=claude-fable-5-2 claude -p --model opus x',
      'export ANTHROPIC_DEFAULT_OPUS_MODEL=claude-fable-5-2 && claude -p --model opus x',
      'CLAUDE_CODE_SUBAGENT_MODEL=fable bash -c "claude -p --model opus x"',
    ])
    blocked('G8', [
      "$env:CLAUDE_CODE_SUBAGENT_MODEL = 'fable'; claude -p --model opus hi",
      "$env:ANTHROPIC_DEFAULT_OPUS_MODEL='claude-fable-5-2'; claude -p --model opus hi",
    ], { shell: 'powershell' })
  })

  test('env names are read in any case, as Windows does (review M4)', () => {
    blocked('G8', [
      "$env:claude_code_subagent_model = 'fable'; claude -p --model opus hi",
      "$env:Anthropic_Default_Opus_Model='claude-fable-5-2'; claude --model opus hi",
    ], { shell: 'powershell' })
  })

  test('blocks it in PowerShell spellings', () => {
    blocked('G8', [
      'claude.exe -p hi', '& claude -p hi', "& 'C:/Users/Robin/.local/bin/claude.exe' -p --model fable hi",
      'claude -p --model=fable hi', 'claude --print --model "Fable[1m]" hi', 'powershell -Command "claude -p hi"',
      'claude -p --% --model fable hi',
    ], { shell: 'powershell' })
  })

  test('blocks it in every project, set up for /sessions or not', () => {
    blocked('G8', ['claude -p hi'], { sessions: false })
    blocked('G8', ['claude -p hi'], { shell: 'powershell', sessions: false })
  })

  test('the refusal names the cost, why every run here is headless, and the fix; an env model says pass --model', () => {
    const message = verdict('claude -p hi') ?? ''
    expect(message).toContain(
      'guard G8: headless claude bills usage credits without asking when it runs Fable (a tool call has no terminal, ' +
        'so any claude run here is headless',
    )
    expect(message).toContain('Pass an explicit non-Fable model: --model opus.')
    expect(message).not.toContain('(-p)')
    expect(verdict('ANTHROPIC_MODEL=opus claude -p hi') ?? '').toContain('pass --model')
  })

  const fine = [
    'claude --help', 'claude -h', 'claude -p --model opus "x"', 'claude -p --model=opus x', "claude -p --model 'sonnet[1m]' x",
    'claude --print --model claude-opus-4-7 x', 'claude --model opus "x"', 'claude --model haiku', 'claude --model opusplan x',
    "claude --model 'opus[1m]' x", 'claude --model us.anthropic.claude-sonnet-4-6-v1 x', 'claude --version', 'claude -v',
    'claude -p --help', 'claude plugin test .', 'claude plugin validate .', 'claude plugins list', 'claude mcp list',
    'claude update', 'claude upgrade', 'claude doctor', 'claude agents', 'claude stop abc', 'claude kill abc',
    'claude logs abc', 'claude auth', 'claude auto-mode', 'claude setup-token', 'claude install stable',
    'echo "claude -p"', "grep -- '--print' file", 'git log --grep claude', 'git commit -m "run claude -p" -- a.md',
    'claude mcp add x -- npx -p pkg', 'ANTHROPIC_MODEL=opus claude -p --model opus x',
    'claude -p --model opus --fallback-model sonnet x', 'claude -p --model opus --fallback-model sonnet,haiku x',
    'claude -p --model opus "write about fable"', "claude -p --model opus -- '--model fable'",
    'CLAUDE_CODE_SUBAGENT_MODEL=sonnet claude -p --model opus x',
    'ANTHROPIC_MODEL=fable echo hi; claude -p --model opus x',
  ]
  test('allows subcommands, help, an explicit non-Fable model, and text that only names it', () => {
    allowed(fine)
    allowed(fine, { shell: 'powershell' })
    allowed(['claude.exe -p --model opus hi', '& claude -p --model opus hi', 'Write-Output "claude -p"'], { shell: 'powershell' })
  })

  test("a prefix assignment reaches only its own command and what that command starts (review M3)", () => {
    allowed(['CLAUDE_CODE_SUBAGENT_MODEL=fable echo hi; claude -p --model opus x', 'X=1 claude -p --model opus x'])
  })
})
