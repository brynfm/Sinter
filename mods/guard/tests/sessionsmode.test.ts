import type { On } from 'claude-code'
import { describe, expect, mock, test } from 'claude-code/testing'
import { sessionsMode, TERMINAL_ONLY } from '../hooks/sessionsmode.ts'

describe('G6 sessions.py mode is the terminal\'s', () => {
  const refused = [
    'python sessions.py mode autonomous',
    'python x/sessions.py mode attended',
    'python sessions.py mode',
    'python ~/.claude/skills/sessions/sessions.py mode autonomous --share 40 --start 07:30',
    'python3 /home/robin/.claude/skills/sessions/sessions.py   mode attended',
    'cd /tmp && python sessions.py mode',
    'python sessions.py mode\n',
    'bash -c "python sessions.py mode autonomous"',
    'CLAUDE_CODE_SESSION_ID= python sessions.py mode autonomous',
    'env -u CLAUDE_CODE_SESSION_ID python sessions.py mode autonomous',
    'python sessions.py\tmode attended',
    // the carve-out's safety net: whatever can run, or follows the one ask, is read
    "python sessions.py ask --run 'x'; python sessions.py mode autonomous",
    'python sessions.py ask --run "x" && python sessions.py mode autonomous',
    'python sessions.py ask --run "x" | python sessions.py mode autonomous',
    'python sessions.py ask --run "x" & python sessions.py mode autonomous',
    'python sessions.py ask --run "x"\npython sessions.py mode autonomous',
    'python sessions.py ask --run "$(python sessions.py mode autonomous)" --why x',
    "python sessions.py ask --run 'x' --why $(python sessions.py mode autonomous)",
    "python sessions.py ask --run 'x' --why `python sessions.py mode autonomous`",
    'python sessions.py ask --run python sessions.py mode autonomous',
    'python sessions.py ask --run "python \\"sessions.py mode autonomous\\"" --why x',
    // quote parity must not hide a real command (I1)
    `echo '--run "'; python sessions.py mode autonomous; echo '"'`,
    `python sessions.py ask --why "a --run '" ; python sessions.py mode autonomous; echo 'b'`,
    `echo '--run '; python sessions.py mode autonomous; echo ' --run '`,
    "python sessions.py ask --run 'x' --run 'y'; python sessions.py mode attended",
    'python sessions.py ask --run "unterminated python sessions.py mode autonomous',
    // quotes, continuations and case do not hide the words (I3)
    'python "sessions.py" mode autonomous',
    "python 'sessions.py' mode autonomous",
    'python sessions.py "mode" autonomous',
    "python 'sessions.py' 'mode' attended",
    'python sessions.py m""ode autonomous',
    'python SESSIONS.PY MODE autonomous',
    String.raw`python C:\Users\X\.claude\skills\sessions\Sessions.py Mode attended`,
    'python sessions.py \\\nmode autonomous',
    'python sessions.py \\\r\nmode autonomous',
    'python sessions.py `\nmode autonomous',
    'python sessions.py `\r\nmode autonomous',
  ]
  for (const text of refused) {
    test(`refuses: ${JSON.stringify(text)}`, () => {
      const said = sessionsMode(text)
      expect(said).toContain('guard G6')
      expect(said).toContain(TERMINAL_ONLY)
    })
  }

  const allowed = [
    'python sessions.py --help',
    'python sessions.py',
    'python sessions.py board',
    'python sessions.py go --task "mode switch"',
    'python sessions.py ask --run "python sessions.py_x"',
    'python sessions.py modes',
    'python sessions.py status --doing "mode"',
    'echo mode',
    "python sessions.py ask --run 'python sessions.py mode autonomous'",
    "python sessions.py ask --why 'switch it' --run 'python sessions.py mode attended' --detail x",
    String.raw`python sessions.py ask --run "python C:\Dev\sessions.py mode autonomous --share 40" --why x`,
    'python sessions.py ask --why "the mode switch"',
    'python "sessions.py" modes',
    'python sessions.py "model"',
    'python sessions.py ask --run "python sessions.py mode autonomous --share 40" --why "switch the mode"', // the handover path
    "python sessions.py ask --run 'python x/sessions.py mode attended' --why x",
    'python sessions.py ask --run="python sessions.py mode attended" --why x',
    'cat sessions.py',
    'rg "mode" sessions.py',
  ]
  for (const text of allowed) {
    test(`allows: ${JSON.stringify(text)}`, () => expect(sessionsMode(text)).toBeNull())
  }

  test('the reason is the terminal-only text', () => {
    expect(TERMINAL_ONLY).toBe('Run it in your own terminal; a session hands it over with sessions.py ask --run "<command>".')
  })
})

// The test's hooks sit beneath the guard: reaching the tool means the guard let the call through.
const world = (on: On) => {
  const seen: string[] = []
  mock.env(on, { USERPROFILE: 'C:\Users\Robin' })
  on('session.cwd', () => ({ value: 'C:/Dev/CIDE' }))
  for (const tool of ['Bash', 'PowerShell'] as const) {
    on('tool.call', { tool }, ($, e) => {
      seen.push((e as { command: string }).command)
      return { deny: 'reached the tool' }
    })
  }
  return seen
}

describe('Bash and PowerShell calls', () => {
  test('Bash: the switch is refused and never reaches the tool', async ($, on) => {
    const seen = world(on)
    const result = await $.tool.call({ tool: 'Bash', command: 'python sessions.py mode autonomous' })
    expect(result.deny).toContain(TERMINAL_ONLY)
    expect(seen).toEqual([])
  })

  test('PowerShell: the switch is refused, shown or not', async ($, on) => {
    const seen = world(on)
    expect((await $.tool.call({ tool: 'PowerShell', command: 'python x/sessions.py mode attended' })).deny).toContain(TERMINAL_ONLY)
    expect((await $.tool.call({ tool: 'PowerShell', command: 'python sessions.py mode' })).deny).toContain(TERMINAL_ONLY)
    expect(seen).toEqual([])
  })

  test('other sessions.py verbs and --help go through', async ($, on) => {
    const seen = world(on)
    await $.tool.call({ tool: 'Bash', command: 'python sessions.py --help' })
    await $.tool.call({ tool: 'PowerShell', command: 'python sessions.py board' })
    expect(seen).toEqual(['python sessions.py --help', 'python sessions.py board'])
  })
})
