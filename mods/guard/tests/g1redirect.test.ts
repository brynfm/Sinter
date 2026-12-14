import type { On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

// j509 final review FR-C1, FR-I1: G12's redirect scan and the shell parser. A `#` mid-word (after `$(...)`, `$((...))`,
// an escaped blank) starts no comment in bash, so the redirect after it is read; an unquoted heredoc delimiter runs the
// body's `$(...)` and backticks, so both halves judge them. End to end through tool.call. Harness from register.test.ts,
// trimmed to what G12 reads. Fake paths only. No backslash in this text (codes instead). j545 (j509 verification V1):
// bash decodes `$'...'` and drops the `$` of `$"..."` in a redirect file and a heredoc delimiter.
const IS_POSIX_HOST = !/^file:[/][/][/][A-Za-z]:/.test(import.meta.url)
const BACKSLASH = String.fromCharCode(92)
const NL = String.fromCharCode(10)
const TAB = String.fromCharCode(9)
const B = BACKSLASH
const SEP = IS_POSIX_HOST ? '/' : BACKSLASH // the engine's own separator
const ACME = IS_POSIX_HOST ? '/dev/Acme' : 'C:/Dev/Acme'
const ROBIN_HOME = IS_POSIX_HOST ? '/users/Robin' : 'C:/Users/Robin'
const DISK = new Map<string, 'file' | 'dir'>([
  [`${ACME}/.git`, 'dir'],
  [`${ACME}/.claude/rules/sessions.md`, 'file'],
  [`${ACME}/docs`, 'dir'],
  [`${ACME}/private`, 'dir'],
])
const slashes = (path: string) => path.split(BACKSLASH).join('/')

const CONFIG = `${ROBIN_HOME}/cfg`
const GUARD_LIST = JSON.stringify({
  marked: [`${ACME}/data/salary.xlsx`, `${ACME}/private`],
  writeProtected: [`${ACME}/.claude/privacy.json`, `${ACME}/2026-ledger.txt`, `${ACME}/-ledger.txt`],
})

const world = (on: On) => {
  const reached: string[] = []
  mock.env(on, { USERPROFILE: ROBIN_HOME.split('/').join(SEP), CLAUDE_CONFIG_DIR: CONFIG.split('/').join(SEP) })
  const files: Record<string, string> = { [`${CONFIG}/sinter/guard-paths.json`]: GUARD_LIST }
  on('session.cwd', () => ({ value: ACME }))
  on('fs.exists', ($, e) => ({ value: DISK.has(slashes(e.path)) }))
  on('fs.stat', ($, e) => {
    const kind = DISK.get(slashes(e.path))
    return kind === undefined ? { deny: 'ENOENT' } : { value: { kind, size: 0, mtimeMs: 0, isLink: false } }
  })
  on('fs.read', ($, e) => {
    const text = files[slashes(e.path)]
    return text === undefined ? { deny: 'ENOENT' } : { value: text }
  })
  on('fs.write', () => ({ value: undefined }))
  on('fs.list', () => ({ deny: 'ENOENT' }))
  for (const tool of ['Bash', 'PowerShell'] as const) {
    on('tool.call', { tool }, ($, e) => {
      reached.push((e as { command?: string }).command ?? '(no command)')
      return { deny: 'reached the tool' }
    })
  }
  return reached
}

type Caller = { tool: { call: (e: never) => Promise<unknown> } }
// The commands G12 did not refuse.
const unrefused = async ($: Caller, commands: string[], tool = 'Bash'): Promise<string[]> => {
  const passed: string[] = []
  for (const command of commands) {
    const result = (await $.tool.call({ tool, command } as never)) as { deny?: string }
    if (!(result.deny ?? '').includes('guard G12')) passed.push(command)
  }
  return passed
}
const reachesTheTool = async ($: Caller, reached: string[], commands: string[]): Promise<void> => {
  for (const command of commands) await $.tool.call({ tool: 'Bash', command } as never)
  expect(reached).toEqual(commands)
}
const heredoc = (opener: string, ...body: string[]) => [`cat ${opener}`, ...body, 'EOF'].join(NL)

test('G12 j509 FR-C1: a `#` mid-word after a substitution or an escaped blank hides no redirect', async ($, on) => {
  world(on)
  const commands: string[] = []
  for (const redirect of ['> .claude/privacy.json', '< data/salary.xlsx']) {
    commands.push(`echo $(true)# ${redirect}`, `echo ${B} # ${redirect}`, `echo $((1))# ${redirect}`)
    commands.push('echo `true`' + `# ${redirect}`, `echo <(true)# ${redirect}`, `echo ${B}${B}${B} # ${redirect}`)
  }
  expect(await unrefused($, commands)).toEqual([])
})

test('G12 j509 FR-C1: a comment at a word start still hides its text', async ($, on) => {
  const reached = world(on)
  await reachesTheTool($, reached, [
    'echo hi # comment',
    'echo hi # > .claude/privacy.json',
    'echo hi;# > .claude/privacy.json',
    `echo $(true) # < data/salary.xlsx`,
    `echo ${B}${B} # > .claude/privacy.json`,
    `echo hi ${B}${NL}# > .claude/privacy.json`,
  ])
})

test('G12 j509 FR-I1: an unquoted heredoc delimiter runs the body substitutions: judged', async ($, on) => {
  world(on)
  expect(await unrefused($, [
    heredoc('<<EOF', '$(cat data/salary.xlsx)'),
    heredoc('<<EOF', '$(cat < data/salary.xlsx)'),
    heredoc('<<EOF', 'pay: `cat data/salary.xlsx`'),
    heredoc('<<EOF', 'x "$(echo hi > .claude/privacy.json)" y'),
    heredoc('<<-EOF', `${TAB}'$(cat data/salary.xlsx)'`).replace(/EOF$/, `${TAB}EOF`),
    heredoc('<<EOF', 'one', `$(cat ${B}`, 'data/salary.xlsx)'),
    `cd docs && ${heredoc('<<EOF', '$(cat ../data/salary.xlsx)')}`,
  ])).toEqual([])
})

test('G12 j509 FR-I1: a quoted delimiter keeps the body as text; plain bodies still pass', async ($, on) => {
  const reached = world(on)
  await reachesTheTool($, reached, [
    heredoc(`<<'EOF'`, '$(cat data/salary.xlsx)'),
    heredoc('<<"EOF"', '$(cat < data/salary.xlsx)'),
    heredoc('<<E"O"F', '`cat data/salary.xlsx`'),
    heredoc(`<<${B}EOF`, '$(echo hi > .claude/privacy.json)'),
    heredoc('<<EOF', 'see data/salary.xlsx > .claude/privacy.json'),
    heredoc('<<EOF', `price ${B}$(cat data/salary.xlsx) and ${B}` + '`' + `cat data/salary.xlsx${B}` + '`'),
    heredoc('<<EOF', 'today $(date) and `whoami`'),
  ])
})

// FR-I1 sibling: a redirect file inside backticks ends at the closing backtick (it was read on past it, `$` added).
test('G12 j509 FR-I1: a redirect inside a backtick substitution ends at its close: judged', async ($, on) => {
  world(on)
  expect(await unrefused($, [
    'echo `cat < data/salary.xlsx`',
    'echo `echo x > .claude/privacy.json`',
    'x=`cat <data/salary.xlsx`; echo $x',
    'echo "`cat < data/salary.xlsx`"',
    'echo $(echo `cat < data/salary.xlsx`)',
    heredoc('<<EOF', 'pay: `cat < data/salary.xlsx`'),
    heredoc('<<EOF', '`echo x > .claude/privacy.json`'),
  ])).toEqual([])
})

test('G12 j509 FR-I1: ordinary backtick substitutions with redirects still pass', async ($, on) => {
  const reached = world(on)
  await reachesTheTool($, reached, [
    'echo `date` > out.txt',
    'x=`cat README.md`',
    'echo `cat < README.md`',
    'echo `sort < notes.txt > sorted.txt`',
  ])
})

const HEX_PRIVACY = `.claude/$'priv${B}x61cy.json'`

test('G12 j545 V1: a redirect file in ANSI-C or locale quotes is read as bash decodes it: judged', async ($, on) => {
  world(on)
  expect(await unrefused($, [
    `echo x > ${HEX_PRIVACY}`,
    `echo x >> ${HEX_PRIVACY}`,
    `echo x 2> ${HEX_PRIVACY}`,
    `echo x &> ${HEX_PRIVACY}`,
    `echo x >| ${HEX_PRIVACY}`,
    `echo x > $'.claude/privacy.json'`,
    `echo x > .claude/$"privacy.json"`,
    `cat < $'data/sal${B}x61ry.xlsx'`,
    `cat < $'data/salary.xlsx'`,
    `cat < data/$'sal${B}141ry.xlsx'`,
    `cat < $'priv${B}u0061te'/notes.txt`,
    `cat <> $'data/salary.xlsx'`,
    `echo x >&$'2026-ledger.txt'`,
    `echo x >&$'-ledger.txt'`,
    `echo x > $'a${B}'' > .claude/privacy.json`, // an escaped quote closes nothing: the second redirect is code
    `echo $(cat < $'data/salary.xlsx')`,
    'echo `echo x > ' + HEX_PRIVACY + '`', // j545 M2: a backtick substitution's own redirect
    'echo `cat < ' + "$'data/salary.xlsx'" + '`',
  ])).toEqual([])
})

test('G12 j545 V1: a heredoc delimiter in ANSI-C or locale quotes ends where bash ends it: judged', async ($, on) => {
  world(on)
  expect(await unrefused($, [
    [heredoc(`<<$'EOF'`, 'one'), 'echo x > .claude/privacy.json'].join(NL),
    [heredoc(`<<$'E${B}x4fF'`, 'one'), 'cat < data/salary.xlsx'].join(NL),
    [heredoc('<<$"EOF"', 'one'), 'echo x > .claude/privacy.json'].join(NL),
  ])).toEqual([])
})

test('G12 j545 V1: a bash script inside PowerShell decodes the same: judged', async ($, on) => {
  world(on)
  expect(await unrefused($, [
    `bash -c "echo x > ${HEX_PRIVACY}"`,
    `bash -c 'cat < $''data/salary.xlsx'''`,
  ], 'PowerShell')).toEqual([])
})

// Bash joins a backslash-newline before it reads a word, bare or inside `"..."`; a heredoc delimiter so written is
// unquoted (its body runs its substitutions).
const LINE_JOIN = `${B}${NL}`
test('G12 j545: a line continuation inside a redirect file or heredoc delimiter is joined as bash joins it', async ($, on) => {
  world(on)
  expect(await unrefused($, [
    `echo x > .claude/priv${LINE_JOIN}acy.json`,
    `echo x > ".claude/priv${LINE_JOIN}acy.json"`,
    `cat < data/sal${LINE_JOIN}ary.xlsx`,
    `cat < "data/sal${LINE_JOIN}ary.xlsx"`,
    `echo x >&2026-ledger${LINE_JOIN}.txt`,
    [heredoc(`<<E${LINE_JOIN}OF`, 'one'), 'echo x > .claude/privacy.json'].join(NL),
    heredoc(`<<E${LINE_JOIN}OF`, '$(cat < data/salary.xlsx)'),
    // j545 I1: a continuation before the file, beside blanks in any order and number
    `echo x > ${LINE_JOIN} .claude/privacy.json`,
    `echo x >${LINE_JOIN}.claude/privacy.json`,
    `echo x >${TAB}${LINE_JOIN}${LINE_JOIN} ${LINE_JOIN}.claude/privacy.json`,
    `cat < ${LINE_JOIN} data/salary.xlsx`,
    `echo x >& ${LINE_JOIN} 2026-ledger.txt`,
    heredoc(`<<${LINE_JOIN} EOF`, '$(cat < data/salary.xlsx)'),
    // j545 I2: a continuation between `$` and its quote; bash joins it first, then decodes
    `echo x > .claude/$${LINE_JOIN}'priv${B}x61cy.json'`,
    `echo x > .claude/$${LINE_JOIN}"privacy.json"`,
    `cat < $${LINE_JOIN}${LINE_JOIN}'data/sal${B}x61ry.xlsx'`,
    [heredoc(`<<$${LINE_JOIN}'EOF'`, 'one'), 'echo x > .claude/privacy.json'].join(NL),
    `echo $${LINE_JOIN}'${B}'' > .claude/privacy.json`, // an escaped quote closes nothing: the redirect is code
  ])).toEqual([])
})

test('G12 j545: a line continuation beside a redirect keeps an ordinary file and a quoted delimiter passing', async ($, on) => {
  const reached = world(on)
  await reachesTheTool($, reached, [
    `echo x > ${LINE_JOIN} out.txt`,
    `echo x > $${LINE_JOIN}'out${B}x2etxt'`,
    heredoc(`<<${LINE_JOIN} "EOF"`, 'see > .claude/privacy.json'),
    heredoc(`<<$${LINE_JOIN}'EOF'`, 'see > .claude/privacy.json'),
  ])
})

// Bash: a backslash inside a word escapes the next character (a quote opens nothing) and a backslash-newline joins the
// line (no heredoc body starts there).
test('G12 j545: a backslash inside a word escapes one character, as bash reads it: judged', async ($, on) => {
  world(on)
  expect(await unrefused($, [
    `echo ab${B}' > .claude/privacy.json`,
    `echo ab${B}" > .claude/privacy.json`,
    `echo ab${B}' < data/salary.xlsx`,
    [`cat <<'EOF' $${LINE_JOIN}"$(cat < data/salary.xlsx)"`, 'EOF'].join(NL),
    [`cat <<'EOF' $${LINE_JOIN}(cat < data/salary.xlsx)`, 'EOF'].join(NL),
    [`cat <<'EOF' a${LINE_JOIN}"$(cat < data/salary.xlsx)"`, 'EOF'].join(NL),
    [`bas${LINE_JOIN}h <<'EOF'`, 'cat < data/salary.xlsx', 'EOF'].join(NL), // the program is `bash`
  ])).toEqual([])
})

test('G12 j545: an ordinary escaped character in a word still passes', async ($, on) => {
  const reached = world(on)
  await reachesTheTool($, reached, [
    `echo a${B} b > out.txt`,
    `echo it${B}'s > out.txt`,
    `echo a${LINE_JOIN}b > out.txt`,
    heredoc(`<<'EOF' a${LINE_JOIN}b`, 'see > .claude/privacy.json'),
  ])
})

test('G12 j545: a backslash that joins no line keeps its meaning', async ($, on) => {
  const reached = world(on)
  await reachesTheTool($, reached, [
    `echo x > "out${LINE_JOIN}.txt"`,
    `echo x > "a${B}${B}b.txt"`,
    `echo x > out${B}${B}${NL}echo done`,
    heredoc(`<<${B}EOF`, '$(cat < data/salary.xlsx)'),
  ])
})

test('G12 j545 V1: ordinary ANSI-C and locale quoting still passes', async ($, on) => {
  const reached = world(on)
  await reachesTheTool($, reached, [
    `printf $'a${B}tb' > out.txt`,
    `echo $'> .claude/privacy.json'`,
    `echo $'a${B}' > .claude/privacy.json'`,
    `echo x > $'out${B}x2etxt'`,
    `echo x >&$'2'`,
    `echo x > $"out.txt"`,
    heredoc(`<<$'EOF'`, 'see > .claude/privacy.json'),
    `cat <<< $'a${B}'b' > out.txt`,
    `cat < $'out.txt'`, // j545 M2: a decoded read of an unprotected file
  ])
})
