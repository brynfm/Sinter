// j509 G3 (review part 2): bash brace expansion for G12, bounded. A group in a folder name (`{data,x}/salary.xlsx`)
// reads as a wildcard before the last name, which G12 cannot judge; the spellings bash makes can be judged.
// As bash 5.2 (probed): braces paired by one stack (`${` opens no group); a group whose own level holds a `,` gives
// each part, a sequence `{x..y[..step]}` (integers, or single letters) each item; any other group stays literal, its
// inner groups still expanded (`{x{a,b}}` -> `{xa}` `{xb}`); an unpaired `{` stays literal.
// Quotes are gone from the parser's words: a quoted group is expanded too (fail closed); quoted brace characters
// change bash's pairing: every reading judged (literalReadings, FR-I2).
// Bounds: SPELLINGS_MAX spellings, `budget` characters summed, NEST_MAX levels; past one -> null (caller decides).
// Linear in the word plus the output: pairs found once, each spelling built once.

export const SPELLINGS_MAX = 1024
const NEST_MAX = 64
const SEQUENCE_MAX_CHARS = 64 // a sequence's inside; longer: no sequence (bash's numbers overflow far sooner)
const NUMBER_SEQUENCE = /^([-+]?\d+)\.\.([-+]?\d+)(?:\.\.([-+]?\d+))?$/
const LETTER_SEQUENCE = /^([A-Za-z])\.\.([A-Za-z])(?:\.\.([-+]?\d+))?$/

class OverBound {}

type Structure = { closeOf: Map<number, number>; commasOf: Map<number, number[]> }

// literal: positions bash reads as plain text (a quoted or escaped `{`, `}`, `,`; FR-I2), none paired or cut at.
const structureOf = (word: string, literal: ReadonlySet<number>): Structure => {
  const closeOf = new Map<number, number>()
  const commasOf = new Map<number, number[]>()
  const opens: number[] = []
  for (let at = 0; at < word.length; at++) {
    const char = literal.has(at) ? '' : word[at]
    if (char === '{') opens.push(at)
    else if (char === '}' && opens.length > 0) closeOf.set(opens.pop() as number, at)
    else if (char === ',' && opens.length > 0) {
      const open = opens[opens.length - 1]
      const commas = commasOf.get(open)
      if (commas === undefined) commasOf.set(open, [at])
      else commas.push(at)
    }
  }
  return { closeOf, commasOf }
}

// A sequence's items, or null (no sequence: the group stays literal).
const sequenceOf = (inside: string): string[] | null => {
  if (inside.length > SEQUENCE_MAX_CHARS) return null
  const numbers = NUMBER_SEQUENCE.exec(inside)
  const letters = numbers === null ? LETTER_SEQUENCE.exec(inside) : null
  const found = numbers ?? letters
  if (found === null) return null
  const step = Math.abs(Number(found[3] ?? '1')) || 1
  const from = numbers ? Number(found[1]) : found[1].charCodeAt(0)
  const to = numbers ? Number(found[2]) : found[2].charCodeAt(0)
  if (!Number.isSafeInteger(from) || !Number.isSafeInteger(to) || !Number.isSafeInteger(step)) throw new OverBound()
  if (Math.floor(Math.abs(to - from) / step) + 1 > SPELLINGS_MAX) throw new OverBound()
  const padded = numbers !== null && [found[1], found[2]].some(end => /^[-+]?0\d/.test(end))
  const width = padded ? Math.max(found[1].length, found[2].length) : 0
  const items: string[] = []
  const direction = to >= from ? 1 : -1
  for (let value = from; direction > 0 ? value <= to : value >= to; value += direction * step) {
    if (numbers === null) items.push(String.fromCharCode(value))
    else {
      const digits = String(Math.abs(value)).padStart(width - (value < 0 ? 1 : 0), '0')
      items.push(value < 0 ? `-${digits}` : digits)
    }
  }
  return items
}

// The spellings of word[start, end): every group inside lies wholly within it.
const spell = (word: string, structure: Structure, start: number, end: number, budget: number, depth: number): string[] => {
  if (depth > NEST_MAX) throw new OverBound()
  let spellings = ['']
  let chars = 0
  let run = start // the literal text not yet appended
  const append = (texts: string[]) => {
    const next: string[] = []
    if (spellings.length * texts.length > SPELLINGS_MAX) throw new OverBound()
    for (const head of spellings) for (const tail of texts) next.push(head + tail)
    chars = next.reduce((sum, text) => sum + text.length, 0)
    if (chars > budget) throw new OverBound()
    spellings = next
  }
  for (let at = start; at < end; at++) {
    const close = word[at] === '{' && (at === 0 || word[at - 1] !== '$') ? structure.closeOf.get(at) : undefined
    if (close === undefined || close >= end) continue
    const commas = structure.commasOf.get(at)
    let items: string[] | null = null
    if (commas !== undefined) {
      items = []
      let from = at + 1
      for (const cut of [...commas, close]) {
        for (const part of spell(word, structure, from, cut, budget, depth + 1)) items.push(part)
        if (items.length > SPELLINGS_MAX) throw new OverBound()
        from = cut + 1
      }
    } else if (!word.slice(at + 1, close).includes('{')) items = sequenceOf(word.slice(at + 1, close))
    if (items === null) continue // literal group: its `{` and `}` kept, inner groups met as the walk goes on
    append([word.slice(run, at)])
    append(items)
    run = close + 1
    at = close
  }
  append([word.slice(run, end)])
  return spellings
}

// The words bash makes of `word` by brace expansion (the word itself when it has no group); null: past a bound.
export const braceSpellings = (word: string, budget: number, literal: ReadonlySet<number> = new Set()): string[] | null => {
  if (!word.includes('{')) return [word]
  try {
    return spell(word, structureOf(word, literal), 0, word.length, budget, 0)
  } catch (error) {
    if (error instanceof OverBound) return null
    throw error
  }
}

// FR-I2: the parser's words have lost their quotes, and a quoted or escaped `{`, `}`, `,` is plain text to bash, which
// pairs the rest (probed, bash 5.2: `{data,x'}'}` -> `data`, `x}`). Each set of the word's brace characters that could
// be literal, as position sets (the empty one first); null: over `max` brace characters (2^max sets).
export const literalReadings = (word: string, max: number): ReadonlySet<number>[] | null => {
  const marks: number[] = []
  for (let at = 0; at < word.length; at++) if ('{},'.includes(word[at])) marks.push(at)
  if (marks.length > max) return null
  const readings: ReadonlySet<number>[] = []
  for (let subset = 0; subset < 1 << marks.length; subset++) {
    readings.push(new Set(marks.filter((_, bit) => (subset >> bit) & 1)))
  }
  return readings
}
