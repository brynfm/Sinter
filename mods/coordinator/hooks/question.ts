// j54: a question this session puts to the person reaches the board's Needs you (user 2026-10-15). Pure;
// register.ts runs `sessions.py asked` with what these find.

// A prompt the person wrote answers a question; another session's, a plugin's or a timer's does not. VS Code's chat
// panel reaches the engine as `sdk`; a non-meta `unclassified` counts: a question cleared early costs less than one
// left on the board.
const PERSON_KINDS = ['composer', 'sdk', 'bridge', 'auto-continuation', 'slack-ping', 'unclassified']
export const fromThePerson = (e: { origin?: { kind: string }; isMeta?: true }) =>
  e.isMeta !== true && PERSON_KINDS.includes(e.origin?.kind ?? '')

// j631 D1: a prompt typed at the PC (the terminal, VS Code's panel), which ends remote; the phone's (`bridge`) and the
// engine's own never do. A headless `claude -p` run is screened in sessions.py.
export const typedByPerson = (e: { origin?: { kind: string }; isMeta?: true }) =>
  e.isMeta !== true && ['composer', 'sdk'].includes(e.origin?.kind ?? '')

// The question a turn's last words put, or null: the last sentence ending in '?' in its last paragraph, code left
// out. A question earlier in the answer, answered by what follows it, waits on no one.
export const questionOf = (answer: string): string | null => {
  const paragraphs = answer.replace(/```[\s\S]*?(?:```|$)/g, '\n\n').split(/\n\s*\n/).map(p => p.trim()).filter(Boolean)
  const last = paragraphs.at(-1)
  if (last === undefined) return null
  const plain = last.split('\n').map(line => line.replace(/^\s*(?:[-*+>]|\d+[.)])\s+/, '')).join(' ')
    .replace(/\*\*|__|`/g, '').replace(/\s+/g, ' ').trim()
  return plain.split(/(?<=[.!?]["')\]]?)\s+/).filter(sentence => /\?["')\]]?$/.test(sentence)).at(-1) ?? null
}

// An AskUserQuestion call's first question, with how many more; null for a subagent's call or another tool's.
export const toolQuestion = (e: { tool: string; questions?: unknown; agentId?: string }): string | null => {
  if (e.agentId !== undefined || e.tool !== 'AskUserQuestion' || !Array.isArray(e.questions)) return null
  const first = e.questions[0] as { question?: unknown } | undefined
  const text = typeof first?.question === 'string' ? first.question.replace(/\s+/g, ' ').trim() : ''
  if (!text) return null
  return e.questions.length > 1 ? `${text} (and ${e.questions.length - 1} more)` : text
}
