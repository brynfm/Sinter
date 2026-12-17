// Where a bracket, quote or backtick opened in shell text closes (both shells; shell.ts's tokenizers read with these),
// and a heredoc body requoted as one `"..."` word (j509 FR-I1). Split from shell.ts (size). Pure but for a memo of
// where each `${` closes.
// bash52 (j591): bash 5.2's own rules for `${...}` and `$$`; false = the reading before them (the guard judges both,
// command.ts judgeCommand).

import { endOfAnsiC } from './ansic.ts'
import type { Shell } from './shell.ts'

// Index of the bracket that closes the one before `i`, or -1. RR-C1: flag off = BASE's pair (closeOfBase <->
// endOfDoubleBase: BASE's text and frames, so the same nesting depth before a stack overflow); bash52 its own pair.
export const closeOf = (s: string, i: number, open: string, close: string, shell: Shell, bash52 = false): number =>
  bash52 && shell === 'bash' ? scan52(s, i, open, close, null) : closeOfBase(s, i, open, close, shell)

// Index of the `"` that ends a double-quoted string opened before `i`, or -1.
export const endOfDouble = (s: string, i: number, shell: Shell, bash52 = false): number =>
  bash52 && shell === 'bash' ? endOfDouble52(s, i) : endOfDoubleBase(s, i, shell)

const closeOfBase = (s: string, i: number, open: string, close: string, shell: Shell): number => {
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
      const j = endOfDoubleBase(s, i + 1, shell)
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

const endOfDoubleBase = (s: string, i: number, shell: Shell): number => {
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
      const j = closeOfBase(s, i + 2, '(', ')', shell)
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

// j667: words of shell code bash 5.2 parses whole (`$(...)`, `<(...)`): where a comment starts, and which `)` ends a
// case pattern (`$(case x in x) ;; esac)` closes at the last `)`). One per substitution level; `cases` = open `case`s.
// A word is known at its first char (a keyword is followed by a word's end): no per-char text kept (speed).
export type CodeWords = { cases: number; command: boolean; inWord: boolean }
export const codeWords = (): CodeWords => ({ cases: 0, command: true, inWord: false })
// by char code: 1 ends a word (a blank, a redirection), 2 ends one and a command follows (a separator)
const BOUNDARY = new Uint8Array(128)
for (const c of ' \t<>') BOUNDARY[c.charCodeAt(0)] = 1
for (const c of ';&|()\n') BOUNDARY[c.charCodeAt(0)] = 2
const KEYWORDS = ['then', 'do', 'else', 'elif', 'if', 'while', 'until', '!', '{', 'time', 'case', 'esac']
const KEYWORD_FIRST = new Set(KEYWORDS.map(k => k[0]))

// Set by shell.ts parse for its j667 reading only (a parse runs whole, synchronously); the reading without it scans
// as j591 left it.
let codeReading = false
export const setCodeReading = (on: boolean): boolean => {
  const was = codeReading
  codeReading = on
  return was
}

// Code is read for words only where it can matter: a text with a `#` or a `case` (the same text is scanned often).
// An equal text in another string (heredocs.ts reads the source, the tokenizer its copy) is kept: the next compare
// is the same string's (fast); else every compare reads both whole.
const codeMemo = { text: '', code: false }
export const holdsCode = (s: string): boolean => {
  if (codeMemo.text !== s) codeMemo.code = s.includes('#') || s.includes('case')
  codeMemo.text = s
  return codeMemo.code
}

const startWord = (w: CodeWords, s: string, i: number): void => {
  w.inWord = true
  let keyword: string | null = null
  if (KEYWORD_FIRST.has(s[i]))
    for (const k of KEYWORDS)
      if (s.startsWith(k, i) && (i + k.length >= s.length || BOUNDARY[s.charCodeAt(i + k.length)] > 0)) keyword = k
  if (keyword === 'case' && w.command) w.cases++
  else if (keyword === 'esac' && w.cases > 0 && w.command) w.cases-- // M3: `echo esac` closes none
  w.command = w.command && keyword !== null && keyword !== 'case' && keyword !== 'esac'
}

// The char at `i` read plainly (outside quotes and expansions); true: a `#` that starts a comment (to the newline).
export const plainChar = (w: CodeWords, s: string, i: number): boolean => {
  const kind = BOUNDARY[s.charCodeAt(i)]
  if (kind) {
    w.inWord = false
    if (kind === 2) w.command = true
  } else if (!w.inWord) {
    if (s[i] === '#') return true
    startWord(w, s, i)
  }
  return false
}

// A separator outside the text read (a newline between segments, a subshell's `)`).
export const separator = (w: CodeWords): void => {
  w.inWord = false
  w.command = true
}

// A quote, escape or expansion read whole: inside a word, never a keyword.
export const quotedPart = (w: CodeWords): void => {
  if (w.inWord) return
  w.inWord = true
  w.command = false
}

// bash52 closeOf (Bash only); `ends` given: also records where each level nested inside closes (-1: never), keyed by
// its `{`.
const scan52 = (s: string, i: number, open: string, close: string, ends: Map<number, number> | null): number => {
  // `${...}`: only a nested `${` opens a level (a plain `{` is text: bash closes at the first `}`), and a `$(` inside is
  // a whole command substitution, its own `}` and quotes included
  const brace = open === '{'
  const nested: number[] = []
  // j667: a `(` scan reads code (comments, case patterns): one CodeWords per level, the scan's own first
  const levels: CodeWords[] | null = brace || !codeReading || !holdsCode(s) ? null : [codeWords()]
  const fail = () => {
    if (ends) for (const at of nested) ends.set(at, -1)
    return -1
  }
  while (i < s.length) {
    const c = s[i]
    const words = levels ? levels[levels.length - 1] : null
    if (words) {
      // a backslash-newline is removed before words are read (M2): it leaves the word as it was
      if (c === '\\' ? s[i + 1] !== '\n' : c === '$' || c === "'" || c === '"' || c === '`') quotedPart(words)
      else if (c === '\\' || (c === '(' && s[i - 1] === '$')) {
        // `$(`: inside the word its `$` began; a continuation
      } else if (plainChar(words, s, i)) {
        const newline = s.indexOf('\n', i)
        if (newline < 0) return fail()
        i = newline
        continue
      }
    }
    if (c === '\\') {
      i += 2
      continue
    }
    if (c === '$') {
      if (s[i + 1] === '$') {
        i += 2 // the pid: `$${` is no `${`
        continue
      }
      if (brace && s[i + 1] === '{') {
        nested.push(i + 1)
        i += 2
        continue
      }
      if (brace && s[i + 1] === '(') {
        const j = scan52(s, i + 2, '(', ')', null)
        if (j < 0) return fail()
        i = j + 1
        continue
      }
      if (s[i + 1] === '{') {
        const j = braceEnd(s, i)
        if (j < 0) return fail()
        i = j + 1
        continue
      }
    }
    if (c === "'" || (c === '$' && s[i + 1] === "'")) {
      const j = c === "'" ? s.indexOf("'", i + 1) : endOfAnsiC(s, i + 2) // j510: `$'...'` escapes its quote
      if (j < 0) return fail()
      i = j + 1
      continue
    }
    if (c === '"') {
      const j = endOfDouble52(s, i + 1)
      if (j < 0) return fail()
      i = j + 1
      continue
    }
    if (c === '`') {
      const j = endOfBacktick(s, i + 1)
      if (j < 0) return fail()
      i = j + 1
      continue
    }
    if (c === open && !brace) {
      nested.push(i)
      levels?.push(codeWords())
    } else if (c === close) {
      if (words && words.cases > 0) {
        i++ // a case pattern's `)`
        continue
      }
      if (nested.length === 0) return i
      const at = nested.pop()!
      if (ends) ends.set(at, i)
      if (levels) {
        levels.pop()
        const outer = levels[levels.length - 1]
        if (s[at - 1] === '$') quotedPart(outer)
        else separator(outer)
      }
    }
    i++
  }
  return fail()
}

// j667 (heredocs.ts): where the `(` at `i` closes (closeOf bash52 from i + 1), -1: never. A scan records every `(` it
// passes (a fresh scan from one reads alike: same jumps, a fresh level), so a run of `$((` reads in linear time.
export const parenCloser = () => {
  let text = ''
  let ends = new Map<number, number>()
  return (s: string, i: number): number => {
    if (s !== text) {
      text = s
      ends = new Map()
    }
    let end = ends.get(i)
    if (end === undefined) {
      end = scan52(s, i + 1, '(', ')', ends)
      ends.set(i, end)
    }
    return end
  }
}

// Where each `${` of a text closes, keyed by its `{`: a text re-read (readDouble after endOfDouble) scans each once.
const braceEnds = { text: '', code: false, ends: new Map<number, number>() }
const MAX_BRACE_DEPTH = 64
let braceDepth = 0 // `${` scans open now (one nests in a quote or substitution of another)

// bash52: index of the `}` closing the `${` at `i` (its own bracket: `(`, `)`, `((` inside are plain; a quoted `}`
// does not close it), or -1. One that never closes fails the whole read (bash stops there too: a syntax error); the
// reading before bash52 is judged as well, so failing here hides nothing it refused.
const braceEnd = (s: string, i: number): number => {
  if (braceEnds.text !== s || braceEnds.code !== codeReading) {
    braceEnds.code = codeReading
    braceEnds.ends = new Map()
  }
  braceEnds.text = s // an equal text in another string: kept (holdsCode)
  let end = braceEnds.ends.get(i + 1)
  if (end === undefined) {
    if (braceDepth >= MAX_BRACE_DEPTH) return -1 // nested past reason: never a stack overflow
    braceDepth++
    try {
      end = scan52(s, i + 2, '{', '}', braceEnds.ends)
    } finally {
      braceDepth--
    }
    braceEnds.ends.set(i + 1, end)
  }
  return end
}

// bash52 endOfDouble (Bash only): `$$` and `${...}` read whole as well.
const endOfDouble52 = (s: string, i: number): number => {
  while (i < s.length) {
    const c = s[i]
    if (c === '\\') {
      i += 2
      continue
    }
    if (c === '"') return i
    if (c === '$' && s[i + 1] === '$') {
      i += 2
      continue
    }
    if (c === '$' && s[i + 1] === '{') {
      const j = braceEnd(s, i)
      if (j < 0) return -1
      i = j + 1
      continue
    }
    if (c === '$' && s[i + 1] === '(') {
      const j = scan52(s, i + 2, '(', ')', null)
      if (j < 0) return -1
      i = j + 1
      continue
    }
    if (c === '`') {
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
// newline. The body as one `"..."` word the tokenizer reads alike: each plain `"` escaped; bash52: each `${` as `$\{`
// (bash never reads a body for quotes or braces: no brace reading may pair a body `'` with the command line). whole
// false: a substitution never closes (bash stops there, having run the ones before it); the word holds the text before it.
export const requoted = (body: string, bash52 = false): { word: string; whole: boolean } => {
  let word = ''
  let at = 0
  while (at < body.length) {
    const char = body[at]
    let end = at + 1
    if (char === '\\') end = at + 2
    else if (char === '$' && body[at + 1] === '(') end = closeOf(body, at + 2, '(', ')', 'bash', bash52) + 1
    else if (char === '`') end = endOfBacktick(body, at + 1) + 1
    if (end === 0) return { word: `"${word}"`, whole: false }
    if (bash52 && char === '$' && body[at + 1] === '{') word += '$\\'
    else word += char === '"' ? '\\"' : body.slice(at, end)
    at = end
  }
  return { word: `"${word}"`, whole: true }
}
