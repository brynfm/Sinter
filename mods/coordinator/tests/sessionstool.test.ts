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

test('what the mod and hooks run, or no list of words, is refused', () => {
  expect(sessionsCall({ args: ['usage'] })).toHaveProperty('refuse')
  expect(sessionsCall({ args: ['asked', 'Which?'] })).toHaveProperty('refuse')
  for (const args of ['status', [1], ['x\0'], Array(41).fill('a'), undefined]) expect(sessionsCall({ args })).toHaveProperty('refuse')
})

test('the model reads the output, the errors and an exit code other than 0', () => {
  expect(sessionsText({ exitCode: 0, stdout: 'Status saved.\n', stderr: '' })).toBe('Status saved.')
  expect(sessionsText({ exitCode: 3, stdout: 'Stop: paused.\n', stderr: '' })).toBe('Stop: paused.\n(exit 3)')
  expect(sessionsText({ exitCode: 2, stdout: '', stderr: 'Refused: x\n' })).toBe('Refused: x\n(exit 2)')
  expect(sessionsText({ exitCode: 0, stdout: '', stderr: '' })).toBe('(no output)')
})
