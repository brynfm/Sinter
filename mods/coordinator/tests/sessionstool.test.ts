import { expect, test } from 'claude-code/testing'
import { sessionsCall, sessionsText } from '../hooks/sessionstool.ts'

test('the words go to the script as given, no shell between: quotes and apostrophes stay whole', () => {
  expect(sessionsCall({ args: ['status', '--doing', `Robin's "box reflex" $HOME`] })).toEqual({
    args: ['status', '--doing', `Robin's "box reflex" $HOME`],
  })
  expect(sessionsCall({ args: [] })).toEqual({ args: [] })
})

test("a handover's text goes on standard input, for backlog add and queue only", () => {
  expect(sessionsCall({ args: ['backlog', 'add', '--from', 'ab12cd34', '--job', 'Fit the gun'], text: 'All of it.' })).toEqual({
    args: ['backlog', 'add', '--from', 'ab12cd34', '--job', 'Fit the gun', '--text-file', '-'],
    stdin: 'All of it.',
  })
  expect(sessionsCall({ args: ['queue', 'guns', '--job', 'x'], text: 't' })).toEqual({
    args: ['queue', 'guns', '--job', 'x', '--text-file', '-'],
    stdin: 't',
  })
  expect(sessionsCall({ args: ['status', '--doing', 'x'], text: 't' })).toEqual({ refuse: 'text goes with `backlog add` or `queue` only.' })
  expect(sessionsCall({ args: ['backlog', 'add', '--text-file', 'm.md'], text: 't' })).toHaveProperty('refuse')
  expect(sessionsCall({ args: ['queue'], text: 3 })).toHaveProperty('refuse')
})

test('a subagent reads, and nothing else', () => {
  for (const args of [[], ['board'], ['jobs'], ['here'], ['backlog'], ['job'], ['all'], ['check']])
    expect(sessionsCall({ args, agentId: 'a1' })).toEqual({ args })
  for (const args of [['status', '--doing', 'x'], ['go', '--task', 'x'], ['backlog', 'done', 'j3'], ['job', 'done'], ['wait', '--done']])
    expect((sessionsCall({ args, agentId: 'a1' }) as { refuse: string }).refuse).toContain('from a subagent is refused')
})

test('sessions tool lets a subagent read park and grants', () => {
  for (const args of [['park'], ['grants']]) expect(sessionsCall({ args, agentId: 'a1' })).toEqual({ args })
})

// j55 review focus 2: a subagent carries the session's identity; a park write from it is refused here.
test('sessions tool refuses a subagent park --off and park x --reason y', () => {
  for (const args of [['park', '--off'], ['park', 'x', '--reason', 'y'], ['park', '--reason', 'y'], ['park', 'x', '--off']])
    expect((sessionsCall({ args, agentId: 'a1' }) as { refuse: string }).refuse).toContain('from a subagent is refused')
})

test('sessions tool refuses --text with text', () => {
  for (const flag of [['--text', 'x'], ['--text=x'], ['--text-file', 'm.md'], ['--text-file=m.md']])
    expect(sessionsCall({ args: ['queue', 'guns', '--job', 'x', ...flag], text: 't' })).toHaveProperty('refuse')
  expect((sessionsCall({ args: ['queue', 'guns', '--text', 'x'], text: 't' }) as { refuse: string }).refuse)
    .toBe('Give the message as text or as --text, not both.')
  expect((sessionsCall({ args: ['queue', 'guns', '--text-file=m.md'], text: 't' }) as { refuse: string }).refuse)
    .toBe('Give the message as text or as --text-file, not both.')
})

test('what the mod and hooks run, or no list of words, is refused', () => {
  expect(sessionsCall({ args: ['usage'] })).toHaveProperty('refuse')
  expect(sessionsCall({ args: ['asked', 'Which?'] })).toHaveProperty('refuse')
  // j68: the mod rolls an autonomous day; the coordinator's other day commands stay its own.
  expect(sessionsCall({ args: ['day', 'roll', '--json'] })).toEqual({
    refuse: 'sessions.py day roll is run by the coordinator mod and the hooks, never by a session.',
  })
  expect(sessionsCall({ args: ['day', 'close'] })).toEqual({ args: ['day', 'close'] })
  for (const args of ['status', [1], ['x\0'], Array(41).fill('a'), undefined]) expect(sessionsCall({ args })).toHaveProperty('refuse')
})

test('the model reads the output, the errors and an exit code other than 0', () => {
  expect(sessionsText({ exitCode: 0, stdout: 'Status saved.\n', stderr: '' })).toBe('Status saved.')
  expect(sessionsText({ exitCode: 3, stdout: 'Stop: paused.\n', stderr: '' })).toBe('Stop: paused.\n(exit 3)')
  expect(sessionsText({ exitCode: 2, stdout: '', stderr: 'Refused: x\n' })).toBe('Refused: x\n(exit 2)')
  expect(sessionsText({ exitCode: 0, stdout: '', stderr: '' })).toBe('(no output)')
})
