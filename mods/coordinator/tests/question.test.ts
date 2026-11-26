import { expect, test } from 'claude-code/testing'
import { fromThePerson, questionOf, toolQuestion, typedByPerson } from '../hooks/question.ts'

test("a turn's last paragraph that puts a question gives its last question", () => {
  expect(questionOf('Built and committed.\n\nWhich do you want first, A or B?')).toBe('Which do you want first, A or B?')
  expect(questionOf('I built it. Shall I install it? It takes a minute.')).toBe('Shall I install it?')
  expect(questionOf('**Does the plan capture what you want?**\n')).toBe('Does the plan capture what you want?')
  expect(questionOf('Two open points:\n- Should the bots strafe?\n- Should they\n  crouch?')).toBe('Should they crouch?')
  expect(questionOf('Want me to run it?\n\n```\npython x.py --ok?\n```')).toBe('Want me to run it?')
})

test('a question earlier in the answer, a link or no text at all asks nothing', () => {
  expect(questionOf('Which first? I took A.\n\nAll built and committed.')).toBe(null)
  expect(questionOf('See https://example.com/a?b=1 for the docs.')).toBe(null)
  expect(questionOf('')).toBe(null)
  expect(questionOf('```\nwhy?\n```')).toBe(null)
})

test("a person's own prompt answers; another session's, a plugin's or a meta prompt does not", () => {
  for (const kind of ['composer', 'sdk', 'bridge', 'unclassified']) expect(fromThePerson({ origin: { kind } })).toBe(true)
  for (const kind of ['peer', 'peer-send-message', 'plugin', 'task-notification', 'scheduled-trigger', 'coordinator'])
    expect(fromThePerson({ origin: { kind } })).toBe(false)
  expect(fromThePerson({ origin: { kind: 'unclassified' }, isMeta: true })).toBe(false)
  expect(fromThePerson({})).toBe(false)
})

// j631 D1: only a prompt typed at the PC ends remote; the phone's (bridge) and the engine's own never do.
test("a prompt typed at the PC is typed; the phone's, an auto-continuation or a meta prompt is not", () => {
  for (const kind of ['composer', 'sdk']) {
    expect(typedByPerson({ origin: { kind } }, [])).toBe(true)
    expect(typedByPerson({ origin: { kind } }, ['vscode', 'terminal'])).toBe(true)
  }
  for (const kind of ['bridge', 'auto-continuation', 'unclassified', 'peer', 'plugin'])
    expect(typedByPerson({ origin: { kind } }, ['vscode'])).toBe(false)
  expect(typedByPerson({ origin: { kind: 'composer' }, isMeta: true }, [])).toBe(false)
  expect(typedByPerson({}, [])).toBe(false)
})

// j197: a phone attached through Remote Control may have sent a `sdk` prompt (VS Code's host submits both so).
test('with a phone attached no prompt is typed, whatever its origin', () => {
  for (const kind of ['composer', 'sdk', 'bridge']) {
    expect(typedByPerson({ origin: { kind } }, ['vscode', 'mobile'])).toBe(false)
    expect(typedByPerson({ origin: { kind } }, ['mobile'])).toBe(false)
  }
})

test("the question dialog's first question, with how many more; a subagent's or another tool's call has none", () => {
  const ask = (questions: unknown, agentId?: string) => toolQuestion({ tool: 'AskUserQuestion', questions, agentId })
  expect(ask([{ question: 'Which map?' }])).toBe('Which map?')
  expect(ask([{ question: 'Which  map?\n' }, { question: 'Which mode?' }, { question: 'Bots?' }])).toBe('Which map? (and 2 more)')
  expect(ask([{ question: 'Which map?' }], 'a1')).toBe(null)
  expect(ask([])).toBe(null)
  expect(ask('nonsense')).toBe(null)
  expect(toolQuestion({ tool: 'Bash', command: 'ls' } as never)).toBe(null)
})
