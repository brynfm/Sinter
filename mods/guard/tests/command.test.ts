import { describe, expect, test } from 'claude-code/testing'
import { judgeCommand, judgeWalk, parse, type GuardFs } from '../hooks/command.ts'
import { GROWTH_BOUND, growth, type Shape } from './growth.ts'

// command.ts alone, as the Pi extension calls it: a fake disk, raw folders as the host hands them. Its folders differ
// from register.test.ts's: the project lookup's cache (60 s) is the module's own.
const BACKSLASH = String.fromCharCode(92)
const windows = (path: string) => path.split('/').join(BACKSLASH)
const PROJECT = 'C:/Work/Acme' // set up for /sessions
const BROKEN = 'C:/Work/Broken' // every lookup throws
// The system temp folder and a throwaway repository in it that holds the agreement too (a copied project); BOX: a
// repository set up for /sessions whose own folder holds the temp folder BOX_TEMP.
const TEMP = 'C:/Users/Robin/AppData/Local/Temp'
const SCRATCH = `${TEMP}/scratchpad/repo`
const BOX = 'C:/Box'
const BOX_TEMP = `${BOX}/tmp`
// Where a folder lands (GuardFs.real; any other: itself). LINK: a junction under temp to the project; SHORT_TEMP: the
// temp folder's 8.3 spelling.
const LINK = `${TEMP}/proj`
const SHORT_TEMP = 'C:/Users/ROBINS~1/AppData/Local/Temp'
const LANDS: Record<string, string> = { [LINK]: PROJECT, [SHORT_TEMP]: TEMP }
const DISK = new Map<string, 'file' | 'dir'>([
  [`${PROJECT}/.git`, 'dir'],
  [`${PROJECT}/.claude/rules/sessions.md`, 'file'],
  [`${PROJECT}/src`, 'dir'],
  [`${SCRATCH}/.git`, 'dir'],
  [`${SCRATCH}/.claude/rules/sessions.md`, 'file'],
  [`${BOX}/.git`, 'dir'],
  [`${BOX}/.claude/rules/sessions.md`, 'file'],
  ['C:/Work/Lane2/.git', 'file'],
  [`${LINK}/.git`, 'dir'],
  [`${LINK}/.claude/rules/sessions.md`, 'file'],
])

const LOST = new Error('disk unavailable')
const landsAt = async (path: string) => LANDS[path.split(BACKSLASH).join('/')] ?? path
const fakeFs = (temp: string | null = windows(TEMP), real: GuardFs['real'] = landsAt): GuardFs => ({
  temp,
  real,
  exists: async path => {
    if (path.startsWith(BROKEN)) throw LOST
    return DISK.has(path) || [...DISK.keys()].some(known => known.startsWith(`${path}/`))
  },
  stat: async path => {
    const kind = DISK.get(path)
    if (kind === undefined && [...DISK.keys()].some(known => known.startsWith(`${path}/`))) return 'dir'
    if (kind === undefined) throw new Error(`ENOENT ${path}`)
    return kind
  },
  read: async path => {
    if (path === 'C:/Work/Lane2/.git') return `gitdir: ${PROJECT}/.git/worktrees/Lane2`
    throw new Error(`ENOENT ${path}`)
  },
})

const judged = (command: string, cwd: string | null, onError: (error: unknown) => void = () => {}) =>
  judgeCommand(fakeFs(), cwd, windows('C:/Users/Robin'), command, 'bash', onError)

describe('judgeCommand', () => {
  test('a raw Windows cwd (backslashes, lower-case drive) still turns the git rules G2-G4 on', async () => {
    const raw = 'c' + windows(`${PROJECT.slice(1)}/src`)
    expect(await judged('git add -A', raw)).toContain('guard G2')
    expect(await judged('git commit -m x', raw)).toContain('guard G3')
    expect(await judged('git checkout .', raw)).toContain('guard G4')
    expect(await judged('git status', raw)).toBeNull()
  })

  test('a lookup that throws goes to onError and fails open; the python rule still holds', async () => {
    const errors: unknown[] = []
    expect(await judged('git add -A', windows(BROKEN), error => errors.push(error))).toBeNull()
    expect(errors).toContain(LOST)
    expect(await judged('python', windows(BROKEN), error => errors.push(error))).toContain('guard G1')
  })

  test('an onError that throws leaves the verdict alone', async () => {
    const throwing = () => {
      throw new Error('log broken')
    }
    expect(await judged('git add -A', windows(BROKEN), throwing)).toBeNull()
  })

  test('no cwd: the git rules are off, the python rule holds', async () => {
    expect(await judged('git add -A', null)).toBeNull()
    expect(await judged('python', null)).toContain('guard G1')
  })

  // j591: shapes bash runs that a reader once swallowed (a heredoc inside `$(`, `${...}` as its own bracket, `$$`,
  // heredoc delimiters compared as bash does): refused by the bash 5.2 readings alone (j591's and j667's) and by the
  // guard (every reading); the controls beside them run under each. j667 rows: the j667 reading alone and the guard.
  test('bash text a heredoc, `${...}` or `$$` once hid is read as bash runs it', async () => {
    const cwd = windows('C:/Users/Robin/work')
    const alone = (command: string, reading: true | 'j667' | 'j668') =>
      judgeCommand(fakeFs(), cwd, windows('C:/Users/Robin'), command, 'bash', () => {}, (text, shell, where) =>
        parse(text, shell, where, reading),
      )
    const read = '; cat .credentials.json'
    const commit = 'git commit -m "$(cat <<' + "'EOF'" + '\nmsg\nEOF)"'
    const refused591 = [
      commit + ' && python',
      commit + ' && cd ../.claude && cat .credentials.json',
      'x=$(cat <<EOF\nhi\nEOF)\ncd ../.claude' + read,
      'cd ../.claude; echo $(cat <<A <<B\na\nA )\ncd /tmp\nB\ncat .credentials.json',
      'echo "$(echo ${x:-(})"; python',
      'echo $(echo ${x:-(} ) ; cd ../.claude ; echo ${y:-)} ; cat .credentials.json',
      "bash -c 'echo $(echo ${x:-(} ) ; cd / ; echo ${y:-)} ; find . -name x'",
      'echo $(echo ${x:-"}"(} ) ; cd ../.claude ; echo ${y:-"}")} ; cat .credentials.json',
      'echo $(echo ${x:-((} ) ; cd ../.claude ; case x in x) ;; esac' + read,
      'cd ../.claude; echo $${ ; (cd /tmp)' + read,
      'cat <<EOF\nx\nE' + BACKSLASH + '\nOF\ncd ../.claude' + read + '\nEOF',
      'cat <<-EOF\nx\nE' + BACKSLASH + '\nOF\ncd ../.claude' + read + '\nEOF',
      'cat <<$(x)\n$(x)\ncd ../.claude' + read + '\n$',
      "cat <<EOF\nEOF \nit's\nEOF\ncd ../.claude" + read,
      // `${` closes at the first `}` outside quotes and substitutions; a heredoc body is never read for braces
      'echo "${x:-{}"; python; echo "}"',
      'echo "$(echo ${x:-{})"; python; echo "}"',
      'echo ${x:-{}; python; echo }',
      'cat <<EOF\n${x:-{}\nEOF\npython ; echo "}"',
      'echo "${x:-$(echo } ' + "'" + '")}' + "'" + ' )}" ; python',
      "cat <<EOF ; python ; echo 'a}'\n${x:-'}\nEOF",
      'cat <<EOF\n${x:-$(python)}\nEOF',
    ]
    // j667: a `$(` or `<(` opened on an earlier line, `$(...)` inside `${...}` or `$((...))`, comments, backticks,
    // quotes over lines, case patterns inside `$(...)`, a command word after an expansion; a `$((` bash reads as
    // `$( (`, a backtick open over lines, a shift inside `$((` over lines
    const refused667 = [
      'x=$(\ncat <<EOF\nhi\nEOF)\npython\nEOF\n)',
      'body=$(\n  cat <<' + "'EOF'" + '\nhi\nEOF)\npython\nEOF\n)',
      'cat <(cat <<EOF\nhi\nEOF) ; python\nEOF',
      'echo ${x:-$(python)}',
      'echo $(( $(python) + 1 ))',
      'echo $((echo hi); python)',
      'echo hi # see <<EOF\npython\nEOF',
      "echo 'x\n<<x' ; python ; echo 'y'",
      'echo `<<x`; python',
      '$(true)python',
      'x=$(case a in a) cat <<EOF\nhi\nEOF ;; esac)\npython\nEOF',
      '(cd ../.claude; echo $(case x in x) ;; esac); cat .credentials.json)',
      'echo $(echo hi # it' + "'" + 's\n) ; python',
      'echo $((echo a) ; cat <<EOF\nhi\nEOF)\npython\nEOF',
      'x=$((cd /tmp) ; cat <<EOF\nhi\nEOF)\ncd ../.claude' + read + '\nEOF',
      'x=`\ncat <<EOF\nhi\n` ; python\nEOF',
      'echo `\ncat <<x` ; python\nx\n',
      'x=1; echo $((1 <<x +\n2))\npython\nx',
    ]
    // j668 (its own reading, after j667's): a backslash-newline between `$`, `<` or `>` and `(` (bash drops it first);
    // a `$(` or `<(` never closed (its `(` a subshell's, the text after it read)
    const refused668 = [
      'x=$' + BACKSLASH + '\n(\ncat <<EOF\nhi\nEOF)\npython\nEOF\n)',
      'x=$' + BACKSLASH + '\n' + BACKSLASH + '\n(\ncat <<EOF\nhi\nEOF)\npython\nEOF\n)',
      'cat <' + BACKSLASH + '\n(cat <<EOF\nhi\nEOF) ; python\nEOF',
      'echo $(python',
      'echo <(python',
      'x=$(( $(python',
    ]
    const refusing = (reading: true | 'j667' | 'j668') => async (command: string) => {
      expect([command, await judged(command, cwd)]).toEqual([command, expect.stringContaining('guard G')])
      expect([command, reading, await alone(command, reading)]).toEqual([command, reading, expect.stringContaining('guard G')])
    }
    for (const command of refused591) for (const reading of [true, 'j667'] as const) await refusing(reading)(command)
    for (const command of refused667) await refusing('j667')(command)
    for (const command of refused668) await refusing('j668')(command)
    // j668 review T1 C4: shapes the j667 reading refuses alone (bash runs nothing here): every reading before j668's
    // stays as it was, so the guard still refuses them
    for (const command of ['$(()x||case x in x) ;; esac; python', '$($' + BACKSLASH + '\n{(py;<<E\nE)})'])
      expect([command, await judged(command, cwd)]).toEqual([command, expect.stringContaining('guard G1')])
    const allowed = [
      commit + ' && git status',
      'x=$(echo ${v//(/})\nls',
      'echo ${x:-"}"}; ls',
      'echo "${var:-default (none)}"',
      'echo $${x}; ls',
      "cat <<'EOF'\nE" + BACKSLASH + '\nOF\ncd ../.claude' + read + '\nEOF\nls',
      'echo "${JSON:-{}}"; ls',
      'echo "${a:-"${b:-c}"}"',
      'echo "${x:-$(date)}"',
      'cat > f.txt <<EOF\nname: ${NAME:-x}\nEOF',
      'body=$(\ncat <<' + "'EOF'" + '\nmsg\nEOF\n)\ngit commit -m "$body"',
      'git commit -m "$(\ncat <<EOF\nhi\nEOF)\npython\nEOF\n)"',
      'echo ${x//a/b} ${x:-$(date)}; diff <(ls a) <(ls b)',
      'x=$(case a in (a) echo y ;; esac); echo $x',
      'echo $(echo hi # it' + "'" + 's\n); ls',
      'echo `cat <<x\nhi\nx\n`; ls',
      'echo $(( (1+2)*3 ))\ncat <<EOF\nhi\nEOF\nls',
      'echo $((echo a); echo b)\nx=$(date)\ncat <<EOF\nEOF) is text\npython\nEOF',
      'ls ' + BACKSLASH + '\n# don' + "'" + 't\ncat <<EOF\npython\nEOF',
      'x$(true)python',
      'echo $' + BACKSLASH + '\nHOME',
      'echo "$' + BACKSLASH + '\n(date)"; ls',
    ]
    for (const command of allowed) {
      expect([command, await judged(command, cwd)]).toEqual([command, null])
      for (const reading of [true, 'j667', 'j668'] as const)
        expect([command, reading, await alone(command, reading)]).toEqual([command, reading, null])
    }
  })

  // RR-C1: a throw from a bash52 reading (a bug, a stack overflow on deep nesting) is dropped, never a crash (register.ts
  // counts those; three in a row open the breaker): the reading before still refuses. One fixed depth stands for deep
  // nesting (the stepping search for the overflow depth ran near its time limit).
  test('a bash52 reading that throws leaves the verdict to the reading before', async () => {
    const cwd = windows('C:/Users/Robin/work')
    const home = windows('C:/Users/Robin')
    const errors: unknown[] = []
    const nest = (depth: number) => 'echo ' + '"$(echo '.repeat(depth) + ')"'.repeat(depth)
    let thrown = 0
    const overflowing: typeof parse = (text, shell, where, bash52 = false) => {
      if (bash52) {
        thrown++
        throw new RangeError('Maximum call stack size exceeded')
      }
      return parse(text, shell, where)
    }
    // I2: the reading before allows it, so the bash52 readings run and throw: the verdict stays the reading before's
    const allowedBefore = nest(3) + '; ls'
    expect(await judgeCommand(fakeFs(), cwd, home, allowedBefore, 'bash', error => errors.push(error), overflowing)).toBeNull()
    expect(thrown).toBe(3) // bash52, j667, j668
    for (const tail of ['; python', '; python3', '; python -i']) {
      for (const [command, reader] of [[nest(3) + tail, overflowing], [nest(2000) + tail, parse]] as const) {
        const deny = await judgeCommand(fakeFs(), cwd, home, command, 'bash', error => errors.push(error), reader)
        expect([tail, deny]).toEqual([tail, expect.stringContaining('guard G1')])
      }
    }
    expect(errors).toEqual([])
  })
})

// j668 review T1 I1: runs of `$((` / `$(` that never close, read on by the j668 reading: every `(` scan memoised.
const PAREN_RUNS: [string, Shape][] = [
  ['a $(( run', size => '$(('.repeat(8000 * size)],
  ['a $(( $( run', size => '$(( $( '.repeat(4000 * size)],
]

describe('unclosed `$((` and `$(` runs are judged in linear time', () => {
  const cwd = windows('C:/Users/Robin/work')
  for (const [label, shape] of PAREN_RUNS) {
    test(label, async () => expect(await growth(shape, command => judged(command, cwd))).toBeLessThan(GROWTH_BOUND))
  }
})

// G2-G4 leave a throwaway repository alone: one whose folder lies under the system temp folder (GuardFs.temp).
describe('scratch repositories', () => {
  const inTemp = (command: string, cwd: string | null, temp: string | null = windows(TEMP)) =>
    judgeCommand(fakeFs(temp), cwd, windows('C:/Users/Robin'), command, 'bash', () => {})
  // j667 (I1): a command word an expansion starts is git to the folder lookup too
  const SWEEPS: [string, string][] = [
    ['G2', 'git add -A'],
    ['G3', 'git commit -m x'],
    ['G4', 'git checkout .'],
    ['G2', '$(true)git add -A'],
    // j668 RR-M2: git words joined to an expansion bash runs as git's
    ['G4', 'git stash${x}'],
    ['G4', 'git stash${x//a/b}'],
    ['G4', 'git ${x}stash'],
    ['G2', '${GIT:-git} add -A'],
    ['G2', '$(command -v git) add -A'],
    // j668 review T1 I2: an expansion inside or after the command word, an empty word before the subcommand, a default
    // subcommand, an argument joined to an expansion, a default holding a path, a lookup's last word
    ['G2', 'git${x} add -A'],
    ['G2', 'g${x}it add -A'],
    ['G2', 'git$(true) add -A'],
    ['G2', 'git ${x} add -A'],
    ['G4', 'git $x stash'],
    ['G4', 'git ${SUB:-stash}'],
    ['G2', 'git add .${x}'],
    ['G2', 'git add ${x}-A'],
    ['G2', '${GIT:-/usr/bin/git} add -A'],
    ['G2', '${GIT:-g}it add -A'],
    ['G2', '${1:-git} add -A'],
    ['G2', '$(command -v -- git) add -A'],
    ['G2', '$(type -P git) add -A'],
    ['G2', '$(command -v /usr/bin/git) add -A'],
  ]

  test('G2, G3, G4 refuse in a project tree and allow in a repository under the temp folder', async () => {
    const BS = String.fromCharCode(92)
    for (const [rule, sweep] of SWEEPS) {
      expect([sweep, await inTemp(sweep, windows(PROJECT))]).toEqual([sweep, expect.stringContaining(`guard ${rule}`)])
      expect([sweep, await inTemp(sweep, windows(SCRATCH))]).toEqual([sweep, null])
      expect([sweep, await inTemp(sweep, 'c' + windows(`${SCRATCH.slice(1)}/sub`), 'c' + windows(TEMP.slice(1)))]).toEqual([sweep, null])
    }
    for (const safe of ['git status', '${GIT:-git} status', 'git stash list', '"$GIT" status', '$(command -v git) status',
      'git ${x}status', 'git stash${x} list', 'git add "$f"', 'git commit -m "$msg" -- "$f"', 'git -C "$repo" status',
      // R1 I1: a folder then an expansion names a file in it
      'git add "./$f"', 'git add ./$f', 'git rm ./"$f"', 'git commit src/$f -m x'])
      expect([safe, await inTemp(safe, windows(PROJECT))]).toEqual([safe, null])
    // T1 M2: PowerShell reads `${GIT:-git}` as one variable's name: no git there
    for (const safe of ['${GIT:-git} add -A', '$(command -v git) add -A', 'git add .' + BS + '$f']) {
      const verdict = await judgeCommand(fakeFs(), windows(PROJECT), windows('C:/Users/Robin'), safe, 'powershell', () => {})
      expect([safe, verdict]).toEqual([safe, null])
    }
  })

  test('G7: a push that skips the hooks in an autonomous project, its command word after an expansion too', async () => {
    const claudeFile = `${PROJECT}/CLAUDE.md`
    const read = async (path: string) => {
      if (path.split(BACKSLASH).join('/') === claudeFile) return '# P\n## Decisions: autonomous project\n'
      throw new Error(`ENOENT ${path}`)
    }
    const autonomous = { ...fakeFs(), read }
    const pushes = ['git push --no-verify', '$(true)git push --no-verify', 'git push${x} --no-verify', '${GIT:-git} push --no-verify',
      'git push --no-verify${x}', 'git push --no-veri${x}fy', 'git $x push --no-verify']
    for (const push of pushes) {
      const deny = await judgeCommand(autonomous, windows(PROJECT), windows('C:/Users/Robin'), push, 'bash', () => {})
      expect([push, deny]).toEqual([push, expect.stringContaining('guard G7')])
    }
  })

  test('G7 reads AGENTS.md and CLAUDE.md: the heading outside a fence in either counts, one unreadable or not', async () => {
    const HEADING = '# P\n## Decisions: autonomous project\n'
    const FENCED = '# P\n```\n## Decisions: autonomous project\n```\n'
    const UNREADABLE = new Error('EACCES')
    const agents = `${PROJECT}/AGENTS.md`
    const claude = `${PROJECT}/CLAUDE.md`
    const pushIn = (files: Record<string, string | Error>) => {
      const read = async (path: string) => {
        const held = files[path.split(BACKSLASH).join('/')]
        if (held === undefined) throw new Error(`ENOENT ${path}`)
        if (held instanceof Error) throw held
        return held
      }
      return judgeCommand({ ...fakeFs(), read }, windows(PROJECT), windows('C:/Users/Robin'), 'git push --no-verify', 'bash', () => {})
    }
    expect(await pushIn({ [agents]: HEADING })).toContain('guard G7')
    expect(await pushIn({ [agents]: HEADING, [claude]: '# P\n' })).toContain('guard G7')
    expect(await pushIn({ [agents]: UNREADABLE, [claude]: HEADING })).toContain('guard G7')
    expect(await pushIn({ [agents]: FENCED, [claude]: '# P\n' })).toBeNull()
    expect(await pushIn({ [agents]: FENCED })).toBeNull()
    expect(await pushIn({ [agents]: UNREADABLE, [claude]: UNREADABLE })).toBeNull()
  })

  test('a cd or git -C target is judged where it points', async () => {
    expect(await inTemp(`cd ${SCRATCH} && git add -A`, windows(PROJECT))).toBeNull()
    expect(await inTemp(`git -C ${SCRATCH} commit -m x`, windows(PROJECT))).toBeNull()
    expect(await inTemp(`cd ${PROJECT} && git add -A`, windows(SCRATCH))).toContain('guard G2')
    expect(await inTemp(`git -C ${PROJECT} checkout .`, windows(SCRATCH))).toContain('guard G4')
  })

  test('a cd to a folder that is not there: judged where the shell stays, unless the call may make it', async () => {
    const LANE = 'C:/Work/Acme-lane'
    const LANE_ROOT = 'C:/Work/Lane2' // a linked worktree
    for (const refused of [`cd ${LANE} && git status --short | head; git checkout -q -b new start && git log -1`, // j926: a real one
      `cd ${LANE}; git checkout -b new start`, `cd ${LANE}\ngit switch -c acme-lane`,
      `cd ${LANE} && make; git reset --hard`, `cd ${LANE} || true; git stash`, `cd ${LANE} || { echo no; }; test -f x || exit 1; git stash`, `cd ${TEMP}/gone; git add -A`,
      `rm -rf ${LANE}; cd ${LANE}; git stash`, `git worktree list; cd ${LANE}; git checkout -b acme-lane`,
      `cd ${LANE}; git update-ref -d refs/heads/main`, `cd ${LANE}; git -C src add -A`, `cd C:/Work/Lane2/.git; git stash`,
      `cd ${LANE}; git checkout -b nb start; python t.py ${LANE}`, `cat ${LANE}/x.txt; cd ${LANE}; git stash`,
      `git worktree unlock ${LANE}; cd ${LANE}; git stash`, `npm run lane:build; cd ../ane; git stash`,
      `cd src; cd ../../gone; cd ..; git add -A`,
      // a bracket inside a chain; `set -e` where a failed cd does not end the call; `!`; an archive made
      `cd ${LANE} && (make); git stash`, `cd ${LANE} && ((n++)); git stash`, `cd ${LANE} && f() { :; }; git stash`,
      `cd ${LANE} && (npm ci && npm test)\ngit stash`, `cd ${LANE} && (cd sub && make); git stash`, `cd ${LANE} && > f; git stash`,
      `set -e; cd ${LANE} || true; git stash`, `set -e; set +e; cd ${LANE}; git stash`, `(set -e; true); cd ${LANE}; git stash`,
      `bash -c "set -e; make"; cd ${LANE}; git stash`, `set -e; cd ${LANE} && make; git stash`,
      `! cd ${LANE} && git stash`, `if ! cd ${LANE}; then echo no; fi; git stash`, `tar czf b.tgz src; cd ${LANE}; git stash`]) {
      const said = await inTemp(refused, windows(PROJECT))
      expect([refused, said]).toEqual([refused, expect.stringMatching(/guard G[234]/)])
      expect(said).toContain('is not there')
    }
    for (const safe of [`git worktree add -b x ${LANE} && cd ${LANE} && git checkout -b y`, `mkdir ${LANE}; cd ${LANE}; git add -A`,
      `cd .. && git clone https://example.invalid/acme-lane.git && cd acme-lane && git switch -c x`, `cd ${LANE}; git status`,
      // git does not run after the failed cd, or not in the shell's folder
      `cd ${LANE} && git reset --hard`, `cd ${LANE} || exit 1; git add -A`, `cd ${LANE} || { echo no; exit 1; }; git add -A`,
      `cd ${LANE} && make || exit 1; git add -A`, `set -e\ncd ${LANE}\ngit add -A`, `python make.py; git -C ${LANE} add -A`,
      `cd ${TEMP}; tar xzf p.tgz; cd proj-1.0; git init -q; git add -A`,
      // an operator at a line's end goes on
      `cd ${LANE} &&\ngit add -A`, `python make.py && cd ${LANE} && # new\ngit init &&\ngit add -A`, `cd ${LANE} ||\n  exit 1\ngit add -A`,
      `(cd ${LANE} && git add -A)`, `if ! cd ${LANE}; then echo no; exit 1; fi; git add -A`, `set -o errexit; cd ${LANE}; git add -A`])
      expect([safe, await inTemp(safe, windows(PROJECT))]).toEqual([safe, null])
    // a `cd` that may not run, or runs in a shell of its own: its folder is there
    const THERE = LANE_ROOT
    for (const refused of [`test -f x && cd ${THERE}; git stash`, `[ -f x ] && echo a && cd ${THERE} && make; git stash`,
      `[[ -f x || -f y ]] && cd ${THERE}; git stash`, `cd ${THERE} && (make) & git stash`, `(test -f x && cd ${THERE}; git stash)`,
      `cd ${THERE} | cat; git stash`, `echo x | cd ${THERE}; git stash`, `cd ${THERE} && make & git stash`]) {
      const said = await inTemp(refused, windows(PROJECT))
      expect([refused, said]).toEqual([refused, expect.stringMatching(/guard G4.*may not run/s)])
    }
    for (const safe of [`test -f x && cd ${THERE} && git stash`, `make && cd ${THERE}; git stash`, `[ -d ${THERE} ] && cd ${THERE} || exit 1; git stash`,
      `test -d ${THERE} || mkdir ${THERE} && cd ${THERE}; git stash`, `test -f x && make; cd ${THERE}; git stash`, `make & cd ${THERE}; git stash`,
      `(cd ${THERE} && make) & cd ${THERE}; git stash`, `git log | head; cd ${THERE}; git stash`, `test -f x && cd ${THERE}; git status`,
      `grep a b; D=1 && cd ${THERE}; git stash`, `[ -d ${THERE} ] && { cd ${THERE}; git stash; }`, `if [ -d ${THERE} ] && cd ${THERE}; then git stash; fi`,
      `[ -d x ] && cd x || cd ${THERE}; git stash`, `echo x | { cd ${THERE} && git stash; }`, `cd ${THERE} && { make & }; git stash`])
      expect([safe, await inTemp(safe, windows(PROJECT))]).toEqual([safe, null])
    // from a tree of its own, by way of the shared one
    expect(await inTemp(`cd ${LANE}; git add -A`, windows(LANE_ROOT))).toBe(null)
    expect(await inTemp(`cd ${PROJECT}/src; cd ${LANE}; git add -A`, windows(LANE_ROOT))).toContain('guard G2')
  })

  test('no temp folder known, or a repository whose root holds the temp folder: the rules apply', async () => {
    expect(await inTemp('git add -A', windows(`${SCRATCH}/x`), null)).toContain('guard G2')
    expect(await inTemp('git commit -m x', windows(`${BOX_TEMP}/x`), windows(BOX_TEMP))).toContain('guard G3')
    expect(await inTemp('git add -A', windows(`${TEMP}-other/x`), windows(TEMP))).toBeNull() // no repository there
  })

  test('a temp folder that is a drive or file system root, home, or above home exempts nothing', async () => {
    for (const temp of ['C:' + BACKSLASH, 'C:/', 'c:', '/', windows('C:/Users/Robin'), 'C:/Users/Robin/', windows('C:/Users')]) {
      expect([temp, await inTemp('git add -A', windows(PROJECT), temp)]).toEqual([temp, expect.stringContaining('guard G2')])
      expect([temp, await inTemp('git add -A', windows(SCRATCH), temp)]).toEqual([temp, expect.stringContaining('guard G2')])
    }
  })

  test('temp and repository compare where they land: a link out of temp keeps the rules, an 8.3 temp matches', async () => {
    const judgedWith = (command: string, cwd: string, temp: string, real?: GuardFs['real']) =>
      judgeCommand(fakeFs(temp, real), cwd, windows('C:/Users/Robin'), command, 'bash', () => {})
    expect(await judgedWith('git add -A', windows(LINK), windows(TEMP))).toContain('guard G2')
    expect(await judgedWith(`git -C ${LINK} add -A`, windows(PROJECT), windows(TEMP))).toContain('guard G2')
    expect(await judgedWith('git add -A', windows(SCRATCH), windows(SHORT_TEMP))).toBeNull()
    const lost = async () => {
      throw LOST
    }
    expect(await judgedWith('git add -A', windows(SCRATCH), windows(TEMP), lost)).toContain('guard G2')
    const noReal = { ...fakeFs(), real: undefined }
    expect(await judgeCommand(noReal, windows(SCRATCH), windows('C:/Users/Robin'), 'git add -A', 'bash', () => {})).toContain('guard G2')
  })

  test('a command naming another git dir or work tree, by flag or variable, gets no exemption', async () => {
    for (const command of [
      `git --git-dir=${PROJECT}/.git --work-tree=${SCRATCH} add -A`,
      `git --git-dir ${SCRATCH}/.git add -A`,
      `git --work-tree ${SCRATCH} add -A`,
      `GIT_DIR=${PROJECT}/.git git add -A`,
      `export GIT_WORK_TREE=${PROJECT}; git add -A`,
    ]) expect([command, await inTemp(command, windows(SCRATCH))]).toEqual([command, expect.stringContaining('guard G2')])
    expect(await inTemp('$env:GIT_DIR = "x"; git add -A', windows(SCRATCH))).toContain('guard G2')
  })
})

describe('judgeWalk', () => {
  test('a search over the raw home folder is refused (G5); one inside the project runs', () => {
    expect(judgeWalk(windows(PROJECT), windows('C:/Users/Robin'), 'Grep', windows('C:/Users/Robin'))).toContain('guard G5')
    expect(judgeWalk(windows(PROJECT), windows('C:/Users/Robin'), 'Glob', undefined, 'C:/**/*.ts')).toContain('guard G5')
    expect(judgeWalk(windows(PROJECT), windows('C:/Users/Robin'), 'Grep', 'src')).toBeNull()
  })
})
