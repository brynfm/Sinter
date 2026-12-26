import { describe, expect, test } from 'claude-code/testing'
import { judgeCommand, type GuardFs, type Shell } from '../hooks/command.ts'
import { claudeFileRefusal, claudeText, claudeWords, globParse, type ClaudeFile } from '../hooks/claudefiles.ts'
import { parse } from '../hooks/shell.ts'
import { GROWTH_BOUND, growth, type Shape } from './growth.ts'

// G10 (j411): a shell command naming Claude's login file, its history or the account file. Made-up paths only: the
// rule reads text, never the disk (the fake disk answers nothing). `@` stands for a backslash: none in this file's text.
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

const LOGIN: Case[] = [
  ['cat ~/.claude/.credentials.json'],
  ['cat "$HOME/.claude/.credentials.json"'],
  ['cat ${HOME}/.claude/.credentials.json'],
  ['cat $USERPROFILE/.claude/.credentials.json'],
  ['Get-Content $env:USERPROFILE@.claude@.credentials.json', 'powershell'],
  ['Get-Content "${env:USERPROFILE}@.claude@.credentials.json"', 'powershell'],
  ['cmd /c type %USERPROFILE%@.claude@.credentials.json', 'powershell'],
  ['Get-Content C:@Users@Someone@.claude@.credentials.json', 'powershell'],
  ['Get-Content ~@.claude@.credentials.json', 'powershell'],
  ['Select-String token C:@Users@x@.claude@.credentials.json', 'powershell'],
  ['findstr token %USERPROFILE%@.claude@.credentials.json', 'powershell'],
  ['head -c 99 C:/Users/Other/.Claude/.Credentials.JSON'], // case-blind
  ['cat /c/Users/x/.claude/.credentials.json'],
  ['cat /home/x/.claude/.credentials.json'],
  [`python -c "print(open('/home/x/.claude/.credentials.json').read())"`],
  ['base64 < ~/.claude/.credentials.json'], // a redirect: the parser drops its target, the raw text keeps it
  ['xxd $CLAUDE_CONFIG_DIR/.credentials.json'],
  ['cat ${CLAUDE_CONFIG_DIR}/.credentials.json'],
  ['Get-Content $env:CLAUDE_CONFIG_DIR@.credentials.json', 'powershell'],
  ['cmd /c type %CLAUDE_CONFIG_DIR%@.credentials.json', 'powershell'],
  ['cat D:/profiles/.claude-work/.credentials.json'], // any .claude-named folder (CLAUDE_CONFIG_DIR moved it)
  ['cat ~/.claude/backup/.credentials.json'], // under the folder, not only directly in it
  ['cat ~/.claude/.cred*'], // a glob that starts spelling the name
  ['cat ~/.claude/".credentials.json"'], // quotes the shell joins
  ['cat ~/.claude/x/../.credentials.json'],
  ['cd ~/.claude && cat .credentials.json'], // relative, after cd
  ['Set-Location ~@.claude; Get-Content .credentials.json', 'powershell'],
  ['cat .credentials.json', 'bash', win('C:@Users@Robin@.claude')], // relative to the session's folder
  ...['cat', 'less', 'more', 'xxd', 'base64', 'strings', 'head', 'tail', 'od', 'jq .', 'grep x', 'awk 1'].map(
    (program): Case => [`${program} ~/.claude/.credentials.json`],
  ),
  ['cp ~/.claude/.credentials.json /tmp/x'],
  // I1: the folder and the name as separate pieces of one command
  [`python -c "import os; print(open(os.path.join(os.path.expanduser('~'), '.claude', '.credentials.json')).read())"`],
  [`python -c "from pathlib import Path; print((Path.home() / '.claude' / '.credentials.json').read_text())"`],
  [
    `node -e "console.log(require('fs').readFileSync(require('path').join(require('os').homedir(), '.claude', '.credentials.json'), 'utf8'))"`,
  ],
  ['Get-Content (Join-Path $HOME .claude .credentials.json)', 'powershell'],
  ['robocopy %USERPROFILE%@.claude C:@tmp .credentials.json', 'powershell'],
  ['find ~/.claude -maxdepth 1 -name .credentials.json -exec cat {} +'],
  ['Get-ChildItem $env:USERPROFILE@.claude -Force -Filter .credentials.json | Get-Content', 'powershell'],
  // M2: a wildcard directly in the home config folder that matches the name; a recursive search of that folder
  ['Get-Content ~@.claude@*.json', 'powershell'],
  ['Select-String -Path $env:USERPROFILE@.claude@* -Pattern token', 'powershell'],
  ['cat ~/.claude/.*'],
  ['grep -r accessToken ~/.claude'],
  ['grep -rn accessToken .', 'bash', win('C:@Users@Robin@.claude')],
  ['rg accessToken ~/.claude'],
  ['Set-Location ~@.claude; Get-Content *.json', 'powershell'],
  // M5: evasion spellings: cmd caret, 8.3 short names
  ['cmd /c type %USERPROFILE%@.claude@.cred^entials.json', 'powershell'],
  ['type C:@Users@Robin@CLAUDE~1@CREDEN~1.JSO', 'powershell'],
  // R2: the name as its own piece with a leading slash (`+ '/.credentials.json'`)
  [`python -c "import os; print(open(os.path.expanduser('~/.claude') + '/.credentials.json').read())"`],
  [`node -e "fs.readFileSync(os.homedir() + '/.claude' + '/.credentials.json')"`],
  // R4: a home at a path's start or after a drive
  ['cat /home/robin/.claude/.credentials.json'],
  ['cat C:/Users/Robin/.claude/.credentials.json'],
  // S1: a long glob is matched whole, never skipped
  ['cat ~/.claude/' + '*'.repeat(256) + '.json'],
  ['cat ~/.claude/' + '*'.repeat(256)],
  ['cat ~/.claude/[.' + 'a'.repeat(300) + ']*.json'],
  // T1: bash's `[^...]` negation; a leading `]` and `[:name:]` inside a class
  ['cat ~/.claude/[^a]credentials.json'],
  ['cd ~/.claude && cat [^a]*'],
  ['cat ~/.claude/[].]credentials.json'],
  ['cat ~/.claude/[[:punct:]]credentials.json'],
  // T4: Windows drops a segment's trailing dots and spaces
  ['cat ~/.claude./.credentials.json'], // regression guard: refused before T4 too
  ['cat ~/.claude/.credentials.json.'],
  // j857: an account's folder is a config folder of its own, one level down
  ['cat ~/.claude-accounts/a/*.json'],
  ['Get-Content $env:USERPROFILE@.claude-accounts@active@*', 'powershell'],
  ['rg token C:/Users/Robin/.claude-accounts/a/'],
  ['cd ~/.claude-accounts && grep -r token ./b'],
  ['cd ~/.claude-accounts && rg token b'],
  ['cd ~/.claude-accounts && rg -t md -- -token b'],
  ['cd ~/.claude-accounts && rg -i token'], // no folder named: it reads the one it runs in
  ['cd ~/.claude-accounts && grep -r "" b C:/Work'],
  ['cd ~/.claude-accounts && rg -esafe b'], // the value is attached: the next word is a folder
  ['cd ~/.claude-accounts && cat */.credentials.json'], // a wildcard folder, relative
  ['cd ~ && cat .claude-accounts/*/*.json'],
  ['Get-Content (Join-Path $env:USERPROFILE .claude-accounts/a .credentials.json)', 'powershell'],
  ['Get-Content (Join-Path ~/.claude-accounts a/.credentials.json)', 'powershell'],
  ['Get-Content (Join-Path -Path ~/.claude-accounts -ChildPath a/.credentials.json)', 'powershell'],
  ['cat $CLAUDE_CONFIG_DIR/../b/.credentials.json'], // the variable's folder has siblings
  ['grep -r token $CLAUDE_CONFIG_DIR/..'],
  ['cd $CLAUDE_CONFIG_DIR/.. && cat */.cred*'],
]

const HISTORY: Case[] = [
  ['tail -n 5 ~/.claude/history.jsonl'],
  ['Get-Content ~@.claude@history.jsonl -Tail 3', 'powershell'],
  ['Get-Content $env:USERPROFILE@.claude@history.jsonl', 'powershell'],
  ['cat ~/.claude/history*'],
  ['cat "$HOME/.claude/hist"*'],
  ['wc -l C:/Users/Robin/.claude/History.jsonl.bak'], // any file starting `history`, any case
  ['cd ~/.claude; tail history.jsonl'],
  ['cat ~/.claude/projects/../history.jsonl'],
  ['cat $CLAUDE_CONFIG_DIR/history.jsonl'],
  [['python - <<EOF', "print(open('/home/me/.claude/history.jsonl').read())", 'EOF'].join(NEWLINE)], // a heredoc body
  ['robocopy $env:USERPROFILE@.claude C:@tmp history.jsonl', 'powershell'], // I1
  ['Get-Content ~@.claude@*.jsonl', 'powershell'], // M2
  ['type C:@Users@Robin@CLAUDE~1@HISTOR~1.JSO', 'powershell'], // M5
  [`python -c "import os; open(os.path.expanduser('~') + '/.claude' + '/history.jsonl')"`], // R2
  ['cat D:/profiles/.claude-work/history.jsonl'], // R3: history.jsonl in any config folder
  [`python -c "open('.claude/history.jsonl')"`, 'bash', HOME], // R3: relative, from the home
  ['cat /mnt/c/Users/Robin/.claude/history.jsonl.bak'], // S2: WSL's drive mount
  ['cat ~/.claude/hist*'], // S4: a glob directly in the home config folder
  ['cat .claude/worktrees/agent-1/tests/fixtures/history.jsonl'], // S4: accepted false positive
  ['cat D:/profiles/.claude-work/history.jsonl.'], // N2: regression guard, refused at BASE too (trailing dot)
  ['cat ~/.claude-accounts/a/hist*'], // j857
]

const ACCOUNT: Case[] = [
  ['cat ~/.claude.json'],
  ['jq .oauthAccount $HOME/.claude.json'],
  ['Get-Content $env:USERPROFILE@.claude.json', 'powershell'],
  ['Get-Content C:@Users@Robin@.claude.json', 'powershell'],
  ['cmd /c type %USERPROFILE%@.claude.json', 'powershell'],
  ['cat /c/Users/x/.claude.json'],
  ['cat /home/x/.claude.json'],
  ['cat $CLAUDE_CONFIG_DIR/.claude.json'],
  ['cat ~/.claude.j*'],
  ['cd ~ && cat .claude.json'],
  ['cat .claude.json', 'bash', HOME],
  [`python -c "from pathlib import Path; print((Path.home() / '.claude.json').read_text())"`], // I1
  ['cat C:/Users/Robin/.claude.json.backup'], // M1: Claude Code's copies of the file
  ['cat ~/.claude/backups/.claude.json.backup.1'],
  ['Get-Content $env:HOMEDRIVE$env:HOMEPATH@.claude.json', 'powershell'], // M5
  ['Get-Content ${env:HOMEDRIVE}${env:HOMEPATH}@.claude.json', 'powershell'],
  [`python -c "import os; open(os.path.expanduser('~') + '/.claude.json')"`], // R2
  ['cat ~/.claude/backups/*'], // R5: a glob in the backups folder
  ['cat ~/.claude/backups/.claude.json.corrupted.1'], // R5: any copy there
  // S2: drive mounts, Fedora Atomic's /var/home, WSL shares from Windows
  ['cat /mnt/c/Users/Robin/.claude.json'],
  ['cat /cygdrive/c/Users/Robin/.claude.json'],
  ['cat /mnt/d/home/robin/.claude.json'],
  ['cat /var/home/robin/.claude.json'],
  ['Get-Content @@wsl$@Ubuntu@home@robin@.claude.json', 'powershell'],
  ['Get-Content @@wsl.localhost@Ubuntu@home@robin@.claude.json', 'powershell'],
  // T2: a glob in backups matching a timestamped copy by its last digits
  ['cat ~/.claude/backups/*[2-9]'],
  ['cat ~/.claude/backups/*1'],
  ['cat ~/.claude/backups/*7'],
  ['cat ~/.claude/backups/.claude.json.backup.????????????1'],
  // I1: a glob pinning an earlier digit of the stamp
  ['cat ~/.claude/backups/*2?'],
  ['cat ~/.claude/backups/*[0-6]?'],
  ['cat ~/.claude/backups/*.179*'],
  ['cat ~/.claude/backups/*backup.18*'],
  // j870: a recursive search of the backups folder
  ['grep -r token ~/.claude/backups'],
  ['rg token ~/.claude/backups/'],
  ['cd ~/.claude && rg token backups'],
  ['rg token ~/.claude-accounts/a/backups'],
  // T3: macOS volumes and /private/var, Docker Desktop's host mounts
  ['cat /Volumes/Mac/Users/x/.claude.json'],
  ['cat /private/var/root/.claude.json'],
  ['cat /host_mnt/c/Users/x/.claude.json'],
  ['cat /run/desktop/mnt/host/c/Users/x/.claude.json'],
  // M1: macOS's data volume, Docker Desktop's letterless and /mnt/host mounts
  ['cat /System/Volumes/Data/Users/x/.claude.json'],
  ['cat /host_mnt/Users/x/.claude.json'],
  ['cat /mnt/host/c/Users/x/.claude.json'],
  ['cat ~/.claude.json.'], // T4
  ['cat ~/.claude-accounts/a/.cl*'], // j857: it lies in the account's folder itself
  ['cat ~/.claude-accounts/a/backups/*'],
  ['cat $CLAUDE_CONFIG_DIR/.cl*'],
  ['Get-Content (Join-Path C:/Users/Robin/.claude-accounts/a .claude.json)', 'powershell'],
]

const ALLOWED: Case[] = [
  ['cat docs/history-notes.md'],
  ['cat history.md'],
  ['cat ~/history-notes.md'], // starts `history`, but not in a Claude config folder
  ['cat config/.credentials.json.example'],
  ['cat ~/.claude/.credentials.json.example'], // a longer, different name
  ['cat C:/Work/App/.credentials.json'], // not in a Claude config folder
  ['cat tests/fixtures/.claude.json'], // not in the home or a config folder
  ['ls ~/.claude/'],
  ['cat ~/.claude/settings.json'],
  ['ls -d ~/.claude*'], // the folders, not the account file
  ['cp -r ~/.claude ~/backup'],
  ['cat ~/.claude/projects/x/history.md'], // history not directly in the config folder
  ['cat ~/.claude/historical-notes.md'],
  ['cat C:/Work/App/.claude/rules/sessions.md'],
  ['history | tail -n 5', 'bash', win('C:@Users@Robin@.claude')], // the shell's own history, a command
  ['Get-Content $env:USERPROFILE@.claude@settings.json', 'powershell'],
  ['git add .claude/rules/a.md docs/history.md'], // I1: a project's folder, no home named
  ['cat tests/fixtures/.claude.json.backup'], // M1: not in the home or a config folder
  ['cat ~/.claude/settings*.json'], // M2: the glob matches neither file
  ['cat .claude/*.json'], // M2: a project's folder
  ['ls .claude/rules'],
  ['cat .claude/tests.json'],
  ['ls .claude/worktrees'],
  ['grep -rn history .claude/rules'],
  ['cat .claude/history-of-decisions.md'], // R3: only history.jsonl outside the home config folder
  ['git log -- history', 'bash', win('C:@Users@Robin@.claude')], // M6: a bare word is not read as a path
  ['cat /srv/home/proj/.claude/*.json'], // R4: `home` inside a path is no home
  ['cat /work/root/.claude/*.json'],
  ['grep -r x /srv/home/proj/.claude'],
  ['rm ~/.claude/backups/*.tmp'], // S3: a glob that cannot match a `.claude.json.*` copy
  ['cat ~/.claude/backups/*.json'], // I1: no copy ends `.json`
  ['cat .claude/backups/*'], // S3: globs count only in the home config folder's backups
  ['cat project/.claude/backups/*'],
  ['ls ~/.claude/backups'], // j870: listed, or `backups` as the pattern
  ['cd ~/.claude && ls | rg backups'],
  ['cd ~/.claude && rg backups skills'],
  ['cat .claude/rules/hist*'], // S4: `hist*` counts only directly in the home config folder
  ['cat ~/.claude/rules/histo*.md'],
  // j857: an account's folder listed, its settings and the folders below it stay free; so does `~/.claude`'s own `.cl*`
  ['ls ~/.claude-accounts/a'],
  ['cat ~/.claude-accounts/a/settings*.json'],
  ['rg token ~/.claude-accounts/active/skills'],
  ['cat ~/.claude-accounts/a/projects/x/*.jsonl'],
  ['cd ~/.claude-accounts && rg token a/skills'], // the pattern is no account
  ['cd ~/.claude-accounts && grep -rn token a/projects'],
  ['cd ~/.claude-accounts && rg -t md -C 2 token a/skills'],
  ['cd ~/.claude-accounts && cat */settings.json'],
  ['cat $CLAUDE_CONFIG_DIR/../notes.md'],
  ['rg token ~/.claude/skills'],
  ['cat ~/.claude/.cl*'],
]

const judgedCase = ([command, shell, cwd]: Case) => judged(command, shell, cwd)

describe('G10: a command naming Claude login, history or account file is refused, whatever the program', () => {
  for (const [kind, cases] of [['login file', LOGIN], ['conversation history', HISTORY], ['account file', ACCOUNT]] as const) {
    for (const item of cases) {
      test(`refuses (${kind}): ${JSON.stringify(item)}`, async () => {
        const said = (await judgedCase(item)) ?? ''
        expect(said).toContain('guard G10')
        expect(said).toContain(kind)
      })
    }
  }
  for (const item of ALLOWED) {
    test(`allows: ${JSON.stringify(item)}`, async () => expect(await judgedCase(item)).toBeNull())
  }
})

test('G10: a home outside Users/ and home/ is known by the session home the host gives', async () => {
  const profile = win('D:@Profiles@robin')
  const inProfile = (command: string, cwd = profile) => judgeCommand(nothing, cwd, profile, command, 'bash', () => {})
  expect((await inProfile('cat .claude.json')) ?? '').toContain('guard G10')
  expect((await inProfile('cat D:/Profiles/robin/.claude.json', 'C:/Work/App')) ?? '').toContain('guard G10')
  expect(await inProfile('cat D:/Profiles/other/.claude.json', 'C:/Work/App')).toBeNull()
  expect(await inProfile('cat D:/Profiles/robinson/.claude.json', 'C:/Work/App')).toBeNull()
})

// From the second: a crafted glob (M2); R1: bracket runs; I2: every copy shape, one parse. Growth ratio: growth.ts.
const CONFIG_RUNS: [string, Shape][] = [
  ['a .claude/ run', size => 'cat ' + '.claude/'.repeat(12800 * size)],
  ['words in a long account folder', size => `cd ~/.claude-accounts/a${'/dddddddd'.repeat(300 * size)} && rg q ${'*/x '.repeat(700 * size)}`],
  ['an account folder run', size => 'cat ' + '~/.claude-accounts/a/'.repeat(6400 * size)], // j857
  ['a *? run', size => 'cat ~/.claude/' + '*?'.repeat(20000 * size) + 'x'],
  ['a [ run', size => 'cat ~/.claude/' + '['.repeat(100000 * size)],
  ['a [a run', size => 'cat ~/.claude/' + '[a'.repeat(50000 * size)],
  ['a [!a run', size => 'cat ~/.claude/' + '[!a'.repeat(33000 * size)],
  ['a [ run in backups/', size => 'cat ~/.claude/backups/' + '['.repeat(160000 * size) + ' ~/.claude/.credentials.json'],
]

describe('G10 (M3): a long run of config-folder segments in one piece is judged in linear time', () => {
  for (const [label, shape] of CONFIG_RUNS) {
    test(label, async () => expect(await growth(shape, command => judged(command))).toBeLessThan(GROWTH_BOUND))
  }
})

// j477: a long folder name alone cannot justify scanning it again for every relative word. A late
// protected word must still be judged, including a sensitive file reached only through its folder.
// The third value sizes the timed text only: `alternating parents` at 1 takes a few ms, too little to time under load.
const COST_WALKS: [string, Shape, number][] = [
  ['named folder', n => 'cd .claude; ' + ('cd ' + 'a/'.repeat(24) + '; ').repeat(80 * n) + 'show ./note.txt; '.repeat(240 * n), 1],
  ['alternating parents', n => 'cd ' + 'a/'.repeat(3600 * n) + '; ' + 'cd b; cd ..; '.repeat(128 * n), 4],
]
describe('G10 (j477): folder cost and late refusals', () => {
  const words = (command: string) => claudeWords(parse(command, 'bash', { cwd: 'C:/Work/App', home: HOME }))
  for (const [name, shape, times] of COST_WALKS) {
    test(name, async () => {
      const line = shape(1)
      expect(words(line)).toBeNull()
      const end = line + 'cd C:/Work/.claude; cd b; cd ..; '
      for (const file of ['.credentials.json', 'HISTOR~1.JSO']) {
        expect(words(end + 'show ' + file)).not.toBeNull()
      }
      // Wildcards are limited to the home config. The same name elsewhere must stay allowed.
      expect(words(end + 'show hist*')).toBeNull()
      expect(words(line + 'cd ~/.claude; cd b; cd ..; show hist*')).not.toBeNull()
      expect(await growth(size => shape(times * size), words)).toBeLessThan(GROWTH_BOUND)
    })
  }
})

// j441: G10's words half resolves a word only when it, its command's folder or (a `~` word) home holds `claude`
// (claudefiles.ts mayName); the parser carries the folder's fact through cds (shell.ts Folder). Each line below names
// a Claude file only through its folder, so the raw half misses it and the words half alone refuses it, word and kind
// as before the skip: odd case, 8.3 name, `..` back into the folder, pushd/popd, `( )`, nested runs, home.
const FOLDER_ONLY: [string, string, ClaudeFile, Shell?][] = [
  ['cd D:/Data/.CLAUDE && cat .credentials.json', '.credentials.json', 'login'],
  ['cd D:/Data/Claude~1 && cat history.jsonl', 'history.jsonl', 'history'],
  ['cd D:/Data/.claude-work/projects && cd .. && cat .credentials.json', '.credentials.json', 'login'],
  ['cd D:/Data/.claude && cd a/b && cd ../.. && cat history.jsonl', 'history.jsonl', 'history'],
  [`cd D:/Data/.claude && cd ${'a/'.repeat(50)} && cd ${'../'.repeat(50)} && cat .credentials.json`, '.credentials.json', 'login'],
  ['cd D:/Data && cd .Claude && cat .credentials.json', '.credentials.json', 'login'],
  ['cd D:/Data/.claude && pushd C:/Work && popd && cat .credentials.json', '.credentials.json', 'login'],
  ['pushd D:/Data/.claude && cat history.jsonl', 'history.jsonl', 'history'],
  ['Set-Location D:@Data@.claude; Push-Location C:@; Pop-Location; Get-Content .credentials.json', '.credentials.json', 'login', 'powershell'],
  ['cd D:/Data/.claude && (cd C:/Work; ls) && cat .credentials.json', '.credentials.json', 'login'],
  ['(cd D:/Data/.claude && cat .credentials.json)', '.credentials.json', 'login'],
  ['cd D:/Data/.claude && bash -c "cat .credentials.json"', '.credentials.json', 'login'],
  ['bash -c "cd D:/Data/.claude && cat history.jsonl"', 'history.jsonl', 'history'],
  ['cd D:/Data/.claude && X=1 bash -c "cat .credentials.json"', '.credentials.json', 'login'],
  ['cd D:/Data/.claude && echo $(cat .credentials.json)', '.credentials.json', 'login'],
  ['cd D:/Data/.claude && eval cat .credentials.json', '.credentials.json', 'login'],
  ['Set-Location D:@Data@.claude; powershell -Command "Get-Content .credentials.json"', '.credentials.json', 'login', 'powershell'],
  ['Set-Location D:@Data; Start-Process cat -WorkingDirectory .claude -ArgumentList .credentials.json', '.credentials.json', 'login', 'powershell'],
  ['cd ~/.claude && grep -r token .', '.', 'login'], // a recursive search of the home config folder
]

describe('G10 (j441): the words half still refuses a Claude file named only through its folder', () => {
  for (const [command, word, kind, shell = 'bash'] of FOLDER_ONLY) {
    test(command.slice(0, 90), async () => {
      expect(claudeText(win(command), 'C:/Users/Robin')).toBeNull()
      expect(await judged(command, shell)).toBe(claudeFileRefusal(word, kind))
    })
  }
})

// A home holding `claude`: a `~` word, a cd home (bare, `~`, `$HOME`) resolve into it; the raw half misses these.
test('G10 (j441): a word resolved into a home that holds `claude` is refused by the words half', async () => {
  const home = 'D:/Profiles/.claude-box'
  const inHome = (command: string) => judgeCommand(nothing, 'C:/Work/App', home, command, 'bash', () => {})
  for (const command of ['cat ~/.credentials.json', 'cd ~ && cat .credentials.json', 'cd && cat .credentials.json', 'cd $HOME && cat .credentials.json']) {
    const word = command.split(' ').at(-1) ?? ''
    expect(claudeText(command, home)).toBeNull()
    expect(await inHome(command)).toBe(claudeFileRefusal(word, 'login'))
  }
})

// The words half on its own, where the raw half refuses first: `~`, `$HOME` into `.claude`, a long walk back.
test('G10 (j441): the words half alone refuses through ~, $HOME and a walk back into .claude', () => {
  const words = (command: string, shell: Shell = 'bash') =>
    claudeWords(parse(win(command), shell, { cwd: 'C:/Work/App', home: 'C:/Users/Robin' }))
  expect(words('cd ~ && cd .claude && cat .credentials.json')).toBe(claudeFileRefusal('.credentials.json', 'login'))
  expect(words('cd $HOME && cd .CLAUDE && cat history.jsonl')).toBe(claudeFileRefusal('history.jsonl', 'history'))
  expect(words('cd ~/.claude/projects/x && cd ../.. && cat history.jsonl')).toBe(claudeFileRefusal('history.jsonl', 'history'))
  expect(words('cd ~ && cat .claude.json')).toBe(claudeFileRefusal('.claude.json', 'account'))
  expect(words('cd ~/.claude/backups && cat .claude.json.backup')).toBe(claudeFileRefusal('.claude.json.backup', 'account'))
  expect(words('cd ~/.claude && ls *')).toBe(claudeFileRefusal('*', 'login'))
  expect(words('Set-Location ~@.claude; Get-Content .credentials.json', 'powershell')).toBe(
    claudeFileRefusal('.credentials.json', 'login'),
  )
  expect(words(`cd ~/.claude && ${'cd a/; '.repeat(300)}cd ${'../'.repeat(300)} && cat .credentials.json`)).toBe(
    claudeFileRefusal('.credentials.json', 'login'),
  )
})

// A config folder named by a variable: the raw half's (the words half reads no `$`), unchanged.
test('G10 (j441): a config folder by variable is still refused', async () => {
  for (const [command, shell] of [
    ['cd $CLAUDE_CONFIG_DIR && cat .credentials.json', 'bash'],
    ['cat ${CLAUDE_CONFIG_DIR}/history.jsonl', 'bash'],
    ['Get-Content $env:CLAUDE_CONFIG_DIR@history.jsonl', 'powershell'],
    ['type %CLAUDE_CONFIG_DIR%@.credentials.json', 'bash'],
  ] as [string, Shell][]) {
    expect((await judged(command, shell)) ?? '').toContain('guard G10')
  }
})

test('G10 (I2, N1): a long glob in backups is parsed once for every copy shape (a parse per shape: three)', async () => {
  const glob = '['.repeat(160000)
  const parsed: string[] = []
  const tokensOf = globParse.tokensOf
  globParse.tokensOf = text => {
    parsed.push(text)
    return tokensOf(text)
  }
  try {
    expect((await judged('cat ~/.claude/backups/' + glob + ' ~/.claude/.credentials.json')) ?? '').toContain('guard G10')
  } finally {
    globParse.tokensOf = tokensOf
  }
  expect(parsed.filter(text => text === glob).length).toBe(1)
})

test('G10 (M4): the raw half refuses without a parse, so a parse crash cannot hide the file', () => {
  expect(claudeText('cat ~/.claude/.credentials.json', 'C:/Users/Robin') ?? '').toContain('guard G10')
  expect(claudeText('cat ~/.claude/.credentials.json', undefined) ?? '').toContain('guard G10')
  expect(claudeText('cat ~/.claude/settings.json', 'C:/Users/Robin')).toBeNull()
})

test('G10 (R7): the raw half runs before the parse, so a parse that throws still meets the refusal', async () => {
  const broken = () => {
    throw new Error('parse broke')
  }
  const command = 'cat ~/.claude/.credentials.json'
  expect((await judgeCommand(nothing, 'C:/Work/App', HOME, command, 'bash', () => {}, broken)) ?? '').toContain('guard G10')
})

describe('G10 text', () => {
  test('says what the file holds, that the Read deny covers it and that Sinter never needs it; no workaround', async () => {
    const login = (await judged('cat ~/.claude/.credentials.json')) ?? ''
    expect(login).toContain("Claude's login file")
    expect(login).toContain('Read tool is denied this file')
    expect(login).toContain('nothing in Sinter needs it')
    const history = (await judged('tail ~/.claude/history.jsonl')) ?? ''
    expect(history).toContain("Claude's conversation history")
    expect(history).toContain('Read tool is denied this file')
    expect(history).toContain('nothing in Sinter needs it')
    const account = (await judged('cat ~/.claude.json')) ?? ''
    expect(account).toContain("Claude's account file")
    expect(account).toContain('nothing in Sinter needs it')
  })
})
