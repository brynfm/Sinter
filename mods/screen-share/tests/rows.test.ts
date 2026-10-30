import { expect, test } from 'claude-code/testing'
import { hiddenQuestions, redactQuestions, resultText, toolLine } from '../hooks/rows.ts'

// Invented addresses at an invented company.
const ASKED = [
  { question: 'Send to which address?', header: 'To', multiSelect: false, options: [
    { label: 'robin@northwind.example', description: 'Work' }, { label: 'sam@northwind.example', description: 'Home' },
    { label: 'kim@northwind.example', description: 'Other' }] },
  { question: 'Copy robin@northwind.example?', header: 'Copy', multiSelect: false, options: [
    { label: 'Yes', description: 'a' }, { label: 'No', description: 'b' }] },
  { question: 'Copy sam@northwind.example?', header: 'Copy', multiSelect: true, options: [
    { label: 'Yes', description: 'a' }, { label: '[email] 2', description: 'b' }] },
]
const emails = (text: string) => text.replace(/\S+@northwind\.example/g, '[email]')

test('AskUserQuestion: a collision the redaction made gets a number, so labels and questions stay unique (I1)', () => {
  const asked = redactQuestions(ASKED, emails) as typeof ASKED
  expect(asked[0].options.map(option => option.label)).toEqual(['[email]', '[email] 2', '[email] 3'])
  expect(asked.map(question => question.question)).toEqual(['Send to which address?', 'Copy [email]?',
    'Copy [email]? 2'])
  expect(asked[2].options.map(option => option.label)).toEqual(['Yes', '[email] 2'])
  expect(asked[0].options.map(option => option.description)).toEqual(['Work', 'Home', 'Other'])
  expect(asked[2].multiSelect).toBe(true)
})

test('AskUserQuestion: the [hidden] fallback numbers every question and option label (I1)', () => {
  const hidden = hiddenQuestions(ASKED) as typeof ASKED
  expect(hidden.map(question => question.question)).toEqual(['[hidden 1]', '[hidden 2]', '[hidden 3]'])
  expect(hidden[0].options.map(option => option.label)).toEqual(['[hidden 1]', '[hidden 2]', '[hidden 3]'])
  expect(hidden[1].header).toBe('[hidden]')
  expect(hidden[1].options[0].description).toBe('[hidden]')
  expect(hidden[2].multiSelect).toBe(true)
  expect(JSON.stringify(hidden)).not.toMatch(/northwind|Yes|Copy|Send/)
  expect(hiddenQuestions(null)).toBeNull()
  expect(hiddenQuestions([null, 'x'])).toEqual([null, '[hidden]'])
})

test('ToolResult: each line cut at 500 characters after it is redacted, so no value is split unhidden (M11)', () => {
  const hide = (text: string) => text.replace(/robin\.vale@northwind\.example/g, '[email]')
  const stdout = `${'a '.repeat(248)}robin.vale@northwind.example\n${'x'.repeat(2_000)}\nshort`
  const [first, second, third] = resultText('Bash', { stdout, stderr: '' }, hide).split('\n')
  expect(first).toBe(`${'a '.repeat(248)}[ema …`)
  expect(second).toBe(`${'x'.repeat(500)} …`)
  expect(third).toBe('short')
})

test('ToolResult: a lone carriage return counts as a line break, as redaction draws it', () => {
  const stdout = Array.from({ length: 25 }, (_, i) => `line ${i}`).join('\r')
  const text = resultText('Bash', { stdout, stderr: '' }, value => value.replace(/\r/g, '\n'))
  expect(text.split('\n')).toHaveLength(21)
  expect(text).toEndWith('… 5 more lines')
})

test('ToolResult: Grep files_with_matches with empty content shows its file names (final M10)', () => {
  expect(resultText('Grep', { mode: 'files_with_matches', content: '', filenames: ['a.ts', 'b.ts'] }, x => x))
    .toBe('a.ts\nb.ts')
})

test('ToolUse: a known input key comes before the first string field (final M11)', () => {
  expect(toolLine('Bash', { description: 'List files', command: 'ls -la' }, x => x)).toBe('Bash: ls -la')
  expect(toolLine('Read', { limit: 5, file_path: 'a.ts' }, x => x)).toBe('Read: a.ts')
  expect(toolLine('Other', { note: 'first', extra: 'second' }, x => x)).toBe('Other: first')
})

test('ToolUse: the line cut at 500 characters after it is redacted, as a result line is (final M15)', () => {
  const hide = (text: string) => text.replace(/robin\.vale@northwind\.example/g, '[email]')
  expect(toolLine('Bash', { command: `${'a '.repeat(248)}robin.vale@northwind.example` }, hide))
    .toBe(`Bash: ${'a '.repeat(248)}[ema …`)
  expect(toolLine('Bash', { command: `${'x'.repeat(30_000)}\nnext` }, x => x)).toBe(`Bash: ${'x'.repeat(500)} …`)
})
