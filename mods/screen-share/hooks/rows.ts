// The rows drawn while screen share is on (design D4, C1-C2): pure. Own trees' text, and leaf-for-leaf rewrites.

type Redact = (text: string) => string

const MAX_LINES = 20
const MAX_LINE = 500 // M11: a line's characters, cut after redaction (a cut before could split a value unhidden)
const HEADER_MAX = 12 // AskUserQuestion `header`: the tool's schema says max 12

const isRecord = (value: unknown): value is Record<string, unknown> => value !== null && typeof value === 'object'

// Same keys, types and array lengths; only strings change (a rewrite that breaks the schema draws the original).
export const redactLeaves = (value: unknown, redact: Redact): unknown => {
  if (typeof value === 'string') return redact(value)
  if (Array.isArray(value)) return value.map(item => redactLeaves(item, redact))
  if (isRecord(value)) {
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, redactLeaves(item, redact)]))
  }
  return value
}

// The tool's schema wants question texts unique, and option labels unique within a question, else the original
// dialog is drawn (I1): a collision the redaction made (two emails -> `[email]`) gets ` 2`, ` 3`.
const unique = (texts: readonly string[]): string[] => {
  const seen = new Set<string>()
  return texts.map(text => {
    let out = text
    for (let n = 2; seen.has(out); n += 1) out = `${text} ${n}`
    seen.add(out)
    return out
  })
}

// Each question's text and option labels through `label` (text, index), then made unique.
const relabel = (questions: readonly unknown[], label: (text: string, index: number) => string): unknown[] => {
  const texts = unique(questions.map((question, i) => (isRecord(question) && typeof question.question === 'string'
    ? label(question.question, i) : '')))
  return questions.map((question, i) => {
    if (!isRecord(question)) return question
    const out: Record<string, unknown> = { ...question }
    if (typeof out.question === 'string') out.question = texts[i]
    if (Array.isArray(out.options)) {
      const options: unknown[] = out.options
      const labels = unique(options.map((option, j) => (isRecord(option) && typeof option.label === 'string'
        ? label(option.label, j) : '')))
      out.options = options.map((option, j) => (isRecord(option) && typeof option.label === 'string'
        ? { ...option, label: labels[j] } : option))
    }
    return out
  })
}

export const redactQuestions = (questions: readonly unknown[], redact: Redact): unknown[] =>
  relabel(questions.map(question => {
    const out = redactLeaves(question, redact) as Record<string, unknown>
    const header = (question as { header?: unknown }).header
    if (typeof header === 'string' && typeof out.header === 'string' && header.length <= HEADER_MAX) {
      out.header = out.header.slice(0, HEADER_MAX)
    }
    return out
  }), text => text)

// A hook's error while on (C2): every string `[hidden]`, each question and option label numbered (I1).
export const hiddenQuestions = (questions: unknown): unknown => {
  const all = redactLeaves(questions, () => '[hidden]')
  return Array.isArray(all) ? relabel(all, (_, index) => `[hidden ${index + 1}]`) : all
}

// Every string under a value, in order.
const strings = (value: unknown): string[] => {
  if (typeof value === 'string') return [value]
  if (Array.isArray(value)) return value.flatMap(strings)
  if (isRecord(value)) return Object.values(value).flatMap(strings)
  return []
}

// A line past MAX_LINE characters, cut (never inside a surrogate pair) and marked.
const cut = (line: string) => {
  if (line.length <= MAX_LINE) return line
  const end = /[\uD800-\uDBFF]/.test(line[MAX_LINE - 1]) ? MAX_LINE - 1 : MAX_LINE
  return `${line.slice(0, end)} …`
}

// Final M11: the field saying what the call does comes first (the model may send `description` before `command`).
const KNOWN_KEYS = ['command', 'file_path', 'pattern', 'url', 'prompt']
const isString = (value: unknown): value is string => typeof value === 'string'

// `<tool>: <a known field, else the input's first string field, redacted, one line, cut at 500 (final M15)>`; no
// string field: the tool alone.
export const toolLine = (tool: string, input: unknown, redact: Redact): string => {
  const first = isRecord(input)
    ? KNOWN_KEYS.map(key => input[key]).find(isString) ?? Object.values(input).find(isString) : undefined
  if (first === undefined) return redact(tool)
  const lines = redact(first).split('\n')
  const shown = cut(lines[0])
  return `${redact(tool)}: ${shown}${lines.length > 1 && shown === lines[0] ? ' …' : ''}`
}

// The fields a tool's output may carry; each tool's pick reads its own.
type ToolOutput = {
  stdout?: string
  stderr?: string
  type?: string
  file?: { content?: string }
  structuredPatch?: { lines?: string[] }[]
  content?: unknown
  filenames?: string[]
  result?: string
  newTodos?: { status?: string; content?: string }[]
}

// What a tool's result shows; any other tool: every string in it.
const PICK: Record<string, (output: ToolOutput) => unknown> = {
  Bash: o => [o.stdout, o.stderr],
  PowerShell: o => [o.stdout, o.stderr],
  Read: o => (o.type === 'text' ? o.file?.content : `[${o.type}]`),
  Edit: o => (o.structuredPatch ?? []).flatMap(hunk => hunk.lines ?? []),
  Write: o => o.content,
  Grep: o => o.content || o.filenames, // final M10: files_with_matches carries `content: ''`
  Glob: o => o.filenames,
  Agent: o => (Array.isArray(o.content) ? o.content.map((block: { text?: string }) => block.text) : o.content),
  WebFetch: o => o.result,
  TodoWrite: o => (o.newTodos ?? []).map(todo => `${todo.status}: ${todo.content}`),
}

// At most 20 lines, redacted whole (a key block running past the cut still hides), each cut to 500 characters, then
// `… <n> more lines`. A lone CR breaks a line, as redaction draws it.
export const resultText = (tool: string, output: unknown, redact: Redact): string => {
  const pick = isRecord(output) && !Array.isArray(output) ? PICK[tool] : undefined
  const lines = strings(pick ? pick(output as ToolOutput) : output).filter(Boolean).join('\n').split(/\r\n|\r|\n/)
  if (lines.length === 1 && lines[0] === '') return '(no output)'
  const shown = redact(lines.slice(0, MAX_LINES).join('\n')).split('\n').map(cut).join('\n')
  const more = lines.length - MAX_LINES
  return more > 0 ? `${shown}\n… ${more} more lines` : shown
}

// Counts by tool in first-seen order (`Read 3 · Grep 2`): no input text.
export const groupLine = (calls: readonly { tool: string }[], redact: Redact): string => {
  const counts = new Map<string, number>()
  for (const call of calls) counts.set(call.tool, (counts.get(call.tool) ?? 0) + 1)
  return [...counts].map(([tool, count]) => `${redact(tool)} ${count}`).join(' · ')
}
