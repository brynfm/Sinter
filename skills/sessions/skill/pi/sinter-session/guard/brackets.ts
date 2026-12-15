// Where a bracket, quote or backtick opened in shell text closes (both shells; shell.ts's tokenizers read with these),
// and a heredoc body requoted as one `"..."` word (j509 FR-I1). Split from shell.ts (size). Pure.

import { endOfAnsiC } from './ansic.ts'
import type { Shell } from './shell.ts'

// Index of the bracket that closes the one before `i`, or -1.
export const closeOf = (s: string, i: number, open: string, close: string, shell: Shell): number => {
  let depth = 1
  while (i < s.length) {
    const c = s[i]
    if ((shell === 'bash' && c === '\\') || (shell === 'powershell' && c === '`')) {
      i += 2
      continue
    }
    if (c === "'" || (shell === 'bash' && c === '$' && s[i + 1] === "'")) {
      const j = c === "'" ? s.indexOf("'", i + 1) : endOfAnsiC(s, i + 2) // j510: `$'...'` escapes its quote
      if (j < 0) return -1
      i = j + 1
      continue
    }
    if (c === '"') {
      const j = endOfDouble(s, i + 1, shell)
      if (j < 0) return -1
      i = j + 1
      continue
    }
    if (shell === 'bash' && c === '`') {
      const j = endOfBacktick(s, i + 1)
      if (j < 0) return -1
      i = j + 1
      continue
    }
    if (c === open) depth++
    else if (c === close && --depth === 0) return i
    i++
  }
  return -1
}

// Index of the `"` that ends a double-quoted string opened before `i`, or -1.
export const endOfDouble = (s: string, i: number, shell: Shell): number => {
  while (i < s.length) {
    const c = s[i]
    if ((shell === 'bash' && c === '\\') || (shell === 'powershell' && c === '`')) {
      i += 2
      continue
    }
    if (shell === 'powershell' && c === '"' && s[i + 1] === '"') {
      i += 2
      continue
    }
    if (c === '"') return i
    if (c === '$' && s[i + 1] === '(') {
      const j = closeOf(s, i + 2, '(', ')', shell)
      if (j < 0) return -1
      i = j + 1
      continue
    }
    if (shell === 'bash' && c === '`') {
      const j = endOfBacktick(s, i + 1)
      if (j < 0) return -1
      i = j + 1
      continue
    }
    i++
  }
  return -1
}

export const endOfBacktick = (s: string, i: number): number => {
  while (i < s.length) {
    if (s[i] === '\\') i += 2
    else if (s[i] === '`') return i
    else i++
  }
  return -1
}

// j509 FR-I1: a heredoc body (its lines, each ending in a newline) under a delimiter with no quote or backslash expands
// as `"..."` text does: `$(...)` and backticks run, `"` and `'` are plain, `\` escapes only `$`, a backtick, `\` and a
// newline. The body as one `"..."` word the tokenizer reads alike: each plain `"` escaped. whole false: a substitution
// never closes (bash stops there, having run the ones before it); the word holds the text before it.
export const requoted = (body: string): { word: string; whole: boolean } => {
  let word = ''
  let at = 0
  while (at < body.length) {
    const char = body[at]
    let end = at + 1
    if (char === '\\') end = at + 2
    else if (char === '$' && body[at + 1] === '(') end = closeOf(body, at + 2, '(', ')', 'bash') + 1
    else if (char === '`') end = endOfBacktick(body, at + 1) + 1
    if (end === 0) return { word: `"${word}"`, whole: false }
    word += char === '"' ? '\\"' : body.slice(at, end)
    at = end
  }
  return { word: `"${word}"`, whole: true }
}
