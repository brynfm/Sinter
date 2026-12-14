import type { On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

// j509 (final-review fix pass): G12's one exemption, `sessions.py privacy ...` (privacyverb.ts). FR-M4: a `~` or
// variable spelling of the script is never exempt; its refusal says how to run it. End to end through tool.call;
// harness as bracequotes.test.ts. Fake paths only.
const IS_POSIX_HOST = !/^file:[/][/][/][A-Za-z]:/.test(import.meta.url)
const BACKSLASH = String.fromCharCode(92)
const SEP = IS_POSIX_HOST ? '/' : BACKSLASH // the engine's own separator
const ACME = IS_POSIX_HOST ? '/dev/Acme' : 'C:/Dev/Acme'
const ROBIN_HOME = IS_POSIX_HOST ? '/users/Robin' : 'C:/Users/Robin'
const DISK = new Map<string, 'file' | 'dir'>([
  [`${ACME}/.git`, 'dir'],
  [`${ACME}/.claude/rules/sessions.md`, 'file'],
])
const slashes = (path: string) => path.split(BACKSLASH).join('/')

const CONFIG = `${ROBIN_HOME}/cfg`
const CONFIG_ENV = { CLAUDE_CONFIG_DIR: CONFIG.split('/').join(SEP) }
const INSTALLED = `${CONFIG}/skills/sessions/sessions.py`
const GUARD_LIST = JSON.stringify({ marked: [`${ACME}/data/salary.xlsx`], writeProtected: [] })

const world = (on: On) => {
  mock.env(on, { USERPROFILE: ROBIN_HOME.split('/').join(SEP), ...CONFIG_ENV })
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
  on('tool.call', { tool: 'Bash' }, () => ({ deny: 'reached the tool' }))
}

type Caller = { tool: { call: (e: never) => Promise<unknown> } }
// The text the call was refused with ('' when it reached the tool).
const refusal = async ($: Caller, command: string): Promise<string> => {
  const result = (await $.tool.call({ tool: 'Bash', command } as never)) as { deny?: string }
  const text = result.deny ?? ''
  return text.includes('guard G1') ? text : ''
}
const HINT = 'literal installed path'

test('FR-M4: a `~` or variable spelling of sessions.py privacy is refused with the way to run it', async ($, on) => {
  world(on)
  for (const command of [
    'python "$HOME/.claude/skills/sessions/sessions.py" privacy mark data/salary.xlsx',
    'python ~/.claude/skills/sessions/sessions.py privacy confirm data/salary.xlsx',
    'python3 "${HOME}/cfg/skills/sessions/sessions.py" privacy mark data/salary.xlsx',
  ]) {
    const text = await refusal($, command)
    expect(text).toContain('guard G12')
    expect(text).toContain(HINT)
    expect(text).toContain(`\`${INSTALLED}\``)
  }
})

test('FR-M4: other refusals carry no hint; the literal installed path still runs', async ($, on) => {
  world(on)
  for (const command of [
    'python ./evil/sessions.py privacy mark data/salary.xlsx',
    'cat data/salary.xlsx',
    'cat ~/x "$HOME" data/salary.xlsx',
  ]) {
    const text = await refusal($, command)
    expect(text).toContain('guard G12')
    expect(text).not.toContain(HINT)
  }
  expect(await refusal($, `python ${INSTALLED} privacy mark data/salary.xlsx`)).toBe('')
})

// FR-M5: the guard knows no session git top or project folder (its Options: shell, fold, listings, config), so a
// repo's `skills/sessions/skill/sessions.py` is no longer exempt; any tree could end so.
const ELSEWHERE = IS_POSIX_HOST ? '/tmp/x' : 'C:/tmp/x'
test('FR-M5: a repo sessions.py is not exempt, in another tree or in the session folder', async ($, on) => {
  world(on)
  for (const command of [
    `python ${ELSEWHERE}/skills/sessions/skill/sessions.py privacy ${ACME}/data/salary.xlsx`,
    'python skills/sessions/skill/sessions.py privacy mark data/salary.xlsx',
    `python ${ACME}/skills/sessions/skill/sessions.py privacy confirm data/salary.xlsx`,
  ]) {
    expect(await refusal($, command)).toContain('guard G12')
  }
  expect(await refusal($, `python ${INSTALLED} privacy confirm data/salary.xlsx`)).toBe('')
})
