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
    // final I1: a backslash inside a word does not hide it (bash drops it: `mo\de` = `mode`)
    String.raw`env -u CLAUDE_CODE_SESSION_ID python sessions.py mo\de autonomous`,
    String.raw`python sessions.py mo\de autonomous`,
    String.raw`python sessions.py \mode attended`,
    String.raw`python sessions\.py mode attended`,
    'python sessions.py mo`de autonomous', // PowerShell drops a backtick the same way
    // final I1: restore is the terminal's too (D8)
    'python sessions.py restore',
    'python sessions.py restore --at-logon',
    'env -u CLAUDE_CODE_SESSION_ID python sessions.py restore',
    String.raw`python sessions.py res\tore`,
    'python sessions.py "restore"',
    // final I1, spec D1's env half: CLAUDE_CODE_SESSION_ID or CLAUDE_PID set or unset beside sessions.py, or env -i
    'CLAUDE_CODE_SESSION_ID=0a1b2c3d-0000-4000-8000-00000000c0de python sessions.py ask --answer 3 --text yes',
    'CLAUDE_CODE_SESSION_ID= python sessions.py board',
    'CLAUDE_CODE_SESSION_ID="" python sessions.py board',
    'CLAUDE_PID=1 python sessions.py status --doing x',
    'export CLAUDE_CODE_SESSION_ID=x; python sessions.py board',
    'set CLAUDE_PID=1 && python sessions.py board',
    'CLAUDE_PID+=1 python sessions.py board',
    'env CLAUDE_PID=1 python sessions.py board',
    'env -u CLAUDE_CODE_SESSION_ID python sessions.py board',
    'env -u CLAUDE_PID python sessions.py board',
    'env -uCLAUDE_PID python sessions.py board',
    'env --unset=CLAUDE_PID python sessions.py board',
    'env --unset CLAUDE_CODE_SESSION_ID python sessions.py board',
    'unset CLAUDE_CODE_SESSION_ID && python sessions.py board',
    'unset -v CLAUDE_PID; python sessions.py board',
    'unset FOO CLAUDE_PID; python sessions.py board',
    "$env:CLAUDE_CODE_SESSION_ID = 'x'; python sessions.py ask --answer 3",
    '$env:CLAUDE_PID=$null; python sessions.py board',
    '$Env:claude_pid = 1; python sessions.py board',
    '${env:CLAUDE_PID} = 1; python sessions.py board',
    'Remove-Item Env:CLAUDE_CODE_SESSION_ID; python sessions.py board',
    String.raw`Remove-Item Env:\CLAUDE_PID; python sessions.py board`,
    'Remove-Item -Path env:CLAUDE_PID; python sessions.py board',
    "[Environment]::SetEnvironmentVariable('CLAUDE_CODE_SESSION_ID', 'x'); python sessions.py board",
    `[System.Environment]::SetEnvironmentVariable("CLAUDE_PID", $null, 'Process'); python sessions.py board`,
    'env -i python sessions.py board',
    'env -i PATH=/usr/bin python3 sessions.py board',
    'env - python sessions.py board',
    'env --ignore-environment python sessions.py board',
    'env -0 -i python sessions.py board',
    'bash -c "CLAUDE_PID=1 python sessions.py board"',
    String.raw`CLAUDE_P\ID=1 python sessions.py board`,
    'CLAUDE_PID=1 python \\\nsessions.py board',
    // the env half also reads beside a lone ask: only the --run value is cut
    'CLAUDE_CODE_SESSION_ID=x python sessions.py ask --run "python sessions.py board" --why x',
    // D-F10: an argument list, a new environment, a wildcard env name
    String.raw`Start-Process python -ArgumentList 'C:\x\sessions.py','mode','autonomous'`,
    `Start-Process python -ArgumentList 'sessions.py', 'restore'`,
    String.raw`Start-Process python -ArgumentList 'C:\x\sessions.py','board' -UseNewEnvironment`,
    'Remove-Item env:CLAUDE*; python sessions.py board',
    String.raw`Remove-Item Env:\CLAUDE_?ID; python sessions.py board`,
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
    // final I1: the env names alone, or beside no sessions.py, or read without a change, pass
    'python sessions.py restores',
    'python sessions.py board --restore',
    'rg CLAUDE_PID skills/sessions/skill/sessions.py',
    'echo $CLAUDE_CODE_SESSION_ID && python sessions.py board',
    'CLAUDE_PID=1 python other.py',
    'env -u CLAUDE_PID python other.py',
    'MY_CLAUDE_PID=1 python sessions.py board',
    'env -u PATH python sessions.py board',
    'env -iffy python sessions.py board',
    'python sessions.py ask --run "env -u CLAUDE_CODE_SESSION_ID python sessions.py restore" --why "after the restart"', // the handover path
    "python sessions.py ask --run 'CLAUDE_PID= python sessions.py board' --why x",
    String.raw`python C:\Dev\Sinter\skills\sessions\skill\sessions.py board`,
    `Start-Process python -ArgumentList 'sessions.py','board'`,
    `Start-Process python -ArgumentList 'other.py' -UseNewEnvironment`,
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
  on('session.cwd', () => ({ value: 'C:/Dev/Sinter' }))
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
