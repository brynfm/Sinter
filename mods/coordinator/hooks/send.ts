// Warm and cold messaging (spec docs/2026-10-17-warm-cold-messaging-design.md, D5): a model's message to a session
// that has gone cold is filed in its queue instead of sent, because a message to a session idle past the prompt
// cache's life re-writes its whole context. register.ts asks `sessions.py reach` and files with `sessions.py queue`;
// this file reads their answers and words the refusal. Pure.

// `reach --json`: may the message go (`allow`), and who is the receiver, how cold. `why`: the rule that answered.
// `handBack`: the sender holds open work from the receiver, so the message answers it (absent from an older script: no).
export type Reach = {
  allow: boolean
  id: string | null
  name: string | null
  cold: boolean
  idleMinutes: number | null
  context: number | null
  why: string
  handBack: boolean
  standby?: string // its role moved on: the line the queue refuses its work with (absent from an older script)
}

const JOB_LINE_MAX = 200 // sessions.py LINE_MAX: a job is one line of at most this many characters
const FOLLOW_UP = 'follow up: ' // what a hand-back to a cold session is filed as (spec D3), not a new request

const orNull = <T>(value: unknown, kind: 'string' | 'number'): T | null | undefined =>
  value === null ? null : typeof value === kind ? (value as T) : undefined

// The verdict, or null when there is none to act on (an exit code, a refusal printed as {"error"}, a field of the wrong
// kind, a denial naming no one to file for): the caller delivers the message.
export const parseReach = (exitCode: number, stdout: string): Reach | null => {
  if (exitCode !== 0) return null
  let parsed: unknown
  try {
    parsed = JSON.parse(stdout.trim())
  } catch {
    return null
  }
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) return null
  const r = parsed as Record<string, unknown>
  const id = orNull<string>(r.id, 'string')
  const name = orNull<string>(r.name, 'string')
  const idleMinutes = orNull<number>(r.idleMinutes, 'number')
  const context = orNull<number>(r.context, 'number')
  const handBack = r.handBack === undefined ? false : r.handBack
  if (typeof r.allow !== 'boolean' || typeof r.cold !== 'boolean' || typeof r.why !== 'string' || typeof handBack !== 'boolean') return null
  if (id === undefined || name === undefined || idleMinutes === undefined || context === undefined) return null
  if (!r.allow && id === null) return null
  return { allow: r.allow, id, name, cold: r.cold, idleMinutes, context, why: r.why, handBack,
    ...(typeof r.standby === 'string' && r.standby !== '' ? { standby: r.standby } : {}) }
}

// The queued job's line: the message's first line that has anything on it, whitespace as one space, cut by whole
// characters to what a job line takes. A hand-back (`followUp`) reads "follow up: " first, within the same cut. Null
// for a message with no words.
export const jobLine = (text: string, followUp = false): string | null => {
  const first = text
    .split(/\r?\n/)
    .map(line => line.replace(/\s+/g, ' ').trim())
    .find(line => line !== '')
  if (first === undefined) return null
  const line = followUp ? `${FOLLOW_UP}${first}` : first
  const letters = [...line]
  return letters.length <= JOB_LINE_MAX ? line : `${letters.slice(0, JOB_LINE_MAX - 3).join('').trimEnd()}...`
}

// The refusal for a message the queue did not file for a chat on standby: sent live it would start the work there.
// A question to the chat itself (the skill's form for a cold chat) or an answer to work it gave: null, it goes live.
export const standbyRefusal = (reach: Reach, job: string): string | null =>
  reach.standby !== undefined && !reach.handBack && /^(?:work(?!: *question\b)|note|into j[0-9]+):/i.test(job)
    ? `Not sent, not filed: ${reach.standby} A question to that chat itself: resend starting with Work: Question from <you>.` : null

type Filing = { kind: 'job' | 'note'; id: number } | { kind: 'refused'; id: null }
const NO_LABEL = 'Not filed: no label. Resend starting with Work:, Note: or Into j<N>: (or pass --work, --note, --into j<N>).'

// Only this exact refusal prevents live delivery. Exit 2 also covers busy and unrelated refusals.
export const filedNumber = (exitCode: number, stdout: string): Filing | null => {
  if (exitCode === 2 && stdout.split(/\r?\n/).includes(NO_LABEL)) return { kind: 'refused', id: null }
  if (exitCode !== 0) return null
  const found = /^(?:Queued for .+? as j([1-9]\d*)|Filed for .+? as note n([1-9]\d*)(?: on j[1-9]\d*)?): /m.exec(stdout)
  if (!found) return null
  const id = Number(found[1] ?? found[2])
  return Number.isSafeInteger(id) ? { kind: found[1] ? 'job' : 'note', id } : null
}

export const FILED_TEXT_MAX = 8000 // sessions.py TEXT_MAX: a queued job keeps this much of a message

export const MERGED = 'merged into ' // reach's `why` for a merged source's tab or retired name (j219 R23): sessions_reach.py

// What the model reads as the send's result: nothing was sent, where the message is, how to wait for the answer, and
// when the queue kept only the start of a long message (`textLength`). A retired name's no says the merge, not cold
// (j219 P8): the target may be warm, the name is what refused.
const jobRefusal = (reach: Reach, job: number, textLength: number): string => {
  const facts = [
    reach.idleMinutes === null ? '' : `idle ${reach.idleMinutes} min`,
    reach.context === null ? '' : `${Math.round(reach.context / 1000)}k context`,
  ].filter(fact => fact !== '')
  const why = reach.why.startsWith(MERGED)
    ? `that session is ${reach.why}`
    : `${reach.name ?? 'that session'} is cold${facts.length > 0 ? ` (${facts.join(', ')})` : ''}`
  return (
    `${why}: not sent; filed as j${job} in its queue. ` +
    `Need the result? sessions.py wait --on ${(reach.id ?? '').slice(0, 8)} --job "<the job, one line>" ` +
    `--then "<what you will do with the answer>"; the coordinator decides when to wake it.` +
    (textLength > FILED_TEXT_MAX ? ` Only its first ${FILED_TEXT_MAX} characters were filed: file the rest with sessions.py queue.` : '')
  )
}

export const coldRefusal = (reach: Reach, filing: Filing, textLength = 0, stdout = ''): string => {
  if (filing.kind === 'refused') return 'Not sent, not filed: no label. Resend starting with Work:, Note: or Into j<N>:'
  const ref = (filing.kind === 'note' ? 'n' : 'j') + filing.id
  const result = filing.kind === 'note'
    ? 'not sent; filed for ' + (reach.name ?? 'that session') + ' as note ' + ref +
      ', not a job. If it is work: sessions.py relabel ' + ref + ' --work.'
    : jobRefusal(reach, filing.id, textLength)
  // Keep the filing warnings, never the message body or unrelated decision output.
  const warnings = stdout.split(/\r?\n/).filter(line =>
    line.startsWith('Filed as ' + (filing.kind === 'note' ? 'note ' : 'work ') + ref + '; ') ||
    line.startsWith(ref + ' may repeat j'))
  return [result, ...warnings].join('\n')
}
