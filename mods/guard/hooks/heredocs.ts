// Bash heredocs: bodies out first, over the whole text, so no later pass reads them (design §4.1 step 1). Split from
// shell.ts (size). Pure. bash52 (shell.ts State): the j591 rules (`${`, `$$`, delimiter compare, early end in `$(`);
// false = the reading before them.

import { endOfAnsiC, unquoted } from './ansic.ts'
import {
  codeWords,
  endOfBacktick,
  holdsCode,
  parenCloser,
  plainChar,
  quotedPart,
  requoted,
  separator,
  type CodeWords,
} from './brackets.ts'

// What a stripped heredoc leaves behind: `<<` and a target no later pass reads as a heredoc again.
export const HEREDOC_MARK = '<< \u0001'

// The delimiter: a word bash reads as one (`END-MSG`, D-F8), never HEREDOC_MARK; j510: of plain, `'...'`, `"..."`,
// `$'...'`, `$"..."` and `\x` parts (`<<E"O"F` waits for `EOF`); bash52: also a balanced `$(...)` (`<<$(x)` waits for
// `$(x)`); j667 (HEREDOC_J667): also a backtick pair, read whole (its `<<` is part of the word; a lone backtick stays a plain char).
const HEREDOC = /<<(-?)[ \t]*((?:'[^'\n]*'|\$'(?:[^'\\\n]|\\.)*'|\$?"(?:[^"\\\n]|\\.)*"|\\.|[^\s;&|<>()'"\\\u0001])+)/g
const HEREDOC_BASH52 =
  /<<(-?)[ \t]*((?:'[^'\n]*'|\$'(?:[^'\\\n]|\\.)*'|\$?"(?:[^"\\\n]|\\.)*"|\$\((?:[^()\n]|\([^()\n]*\))*\)|\\.|[^\s;&|<>()'"\\\u0001])+)/g
const HEREDOC_J667 =
  /<<(-?)[ \t]*((?:'[^'\n]*'|\$'(?:[^'\\\n]|\\.)*'|\$?"(?:[^"\\\n]|\\.)*"|\$\((?:[^()\n]|\([^()\n]*\))*\)|`(?:[^`\\\n]|\\.)*`|\\.|[^\s;&|<>()'"\\\u0001])+)/g

// inSubstitution: the `<<` sits inside `$(...)`, where bash also ends the body early (stripHeredocs).
type HeredocOp = { start: number; end: number; strip: boolean; word: string; quoted: boolean; inSubstitution: boolean }
// levels (bash52): the code words of each `(` depth inside a substitution, the frame's own first
type Frame = { kind: 'substitution' | 'brace'; savedDouble: boolean; depth: number; levels: CodeWords[] }

// The heredoc operators of one line, indexed in `segment`. A reader reads on in the state its last call left: each
// later call's segment follows the one before after a newline (stripHeredocs: the rest of an early delimiter line;
// RR-I1: segments, never one regrown line, so a chain of early ends reads in linear time). The newline between changes
// no state (a char no branch reads), so reading a segment from its start = reading on past it.
// has (bash52): what the text holds, so a line reads no branch it cannot need (speed): code = words to read (comments,
// case patterns; brackets.ts holdsCode), ticks = a backtick, procs = a `<(` or `>(`.
type Holds = { code: boolean; ticks: boolean; procs: boolean }
const NOTHING: Holds = { code: false, ticks: false, procs: false }
const holds = (text: string, j668 = false): Holds => ({
  code: holdsCode(text),
  ticks: text.includes('`'),
  procs: text.includes('<(') || text.includes('>(') || (j668 && /[<>](?:\\\n)+\(/.test(text)),
})

// j668 (implies j667): also the RR-M1 joins below (`pending`); every other reading reads as before
const lineReader = (bash52: boolean, has: Holds = NOTHING, j667 = false, source = '', j668 = false) => {
  const { code, ticks, procs } = has
  // `<<` is text inside single quotes, inside double quotes (M6: `python -c "print(1<<20)"`) and inside `((...))`
  // or `$((...))` (a shift). Inside `$(...)` it counts again, whatever quotes surround the `$(`: a substitution
  // opens a fresh quote state (`"$(cat <<EOF`). An arithmetic `((` that never closes on the line is a subshell or
  // text (M7), not a skip. bash52: `${...}` is its own bracket: `<<`, `((`, `(`, `)`, a plain `{` inside are plain,
  // quotes nest in it, the first `}` outside them closes it; `$$` is one unit (`$${` is no `${`).
  // j667 bash52: one reader reads every line (stripHeredocs): quotes and substitutions run on across lines; a
  // backtick's text closed on the line is read whole (its `<<` is no heredoc here); a `#` at a word's start comments
  // out the rest of the line; `<(` / `>(` open a substitution; a case pattern's `)` closes none (brackets.ts
  // CodeWords). j667 fix: a `$((` / `((` is arithmetic only where bash's scan of the whole text (`source`) finds `))`
  // (shell.ts tokenizer alike), else `$( (` / `( (`; inside arithmetic `<<` is a shift on every line; a backtick open
  // at a line's end runs on to its close (its `<<` is text); a frame opened inside arithmetic takes its own `(` `)`.
  let single = false
  let double = false
  let tick = false // j667: inside a backtick opened on an earlier line or segment
  const top = codeWords() // code outside any substitution
  let continued = false // the last segment ended in a backslash: its newline is a continuation
  let started = false
  const frames: Frame[] = [] // open `$(` / `${`
  let substitutions = 0 // `$(` frames among them
  // open `((` / `$((`; call: the call that opened it (one opened in an earlier segment spans this one from its start);
  // frames: frames open then (j667: a frame opened since is inside it)
  const opens: { start: number; depth: number; call: number; frames: number }[] = []
  let calls = 0
  // j668 RR-M1: a `$`, `<` or `>` whose line ends in a backslash outside single quotes and comments: bash drops the
  // backslash-newline first, so it reads on with the next line's first char (`$\` + newline + `(` opens `$(`)
  let pending = ''
  const wordsOf = (frame: Frame | undefined): CodeWords => (frame ? frame.levels[frame.levels.length - 1] : top)
  const closer = j667 ? parenCloser() : null // over `source`, memo shared by every call (linear)
  // offset (j667): where the segment starts in `source`; undefined: read it alone
  const read = (line: string, offset?: number): HeredocOp[] => {
    const carried = pending
    pending = ''
    const quoted: boolean[] = []
    const inSubstitution: boolean[] = []
    const call = ++calls
    const shifts: [number, number][] = [] // arithmetic spans closed in this call
    const segmentCloser = j667 && offset === undefined ? parenCloser() : null
    // j667: the `(` at line index `at` and its partner close as `))`
    const arithmeticAt = (at: number): boolean => {
      if (segmentCloser) {
        const end = segmentCloser(line, at)
        return end >= 0 && line[end + 1] === ')'
      }
      const end = closer!(source, offset! + at)
      return end >= 0 && source[end + 1] === ')'
    }
    const innermost = () => {
      const open = opens.length > 0 ? opens[opens.length - 1] : undefined
      return open && (!j667 || open.frames === frames.length) ? open : undefined
    }
    const inCode = (frame: Frame | undefined) =>
      bash52 && !single && !double && !tick && frame?.kind !== 'brace' && innermost() === undefined
    const last = frames[frames.length - 1]
    if (code && started && !continued && inCode(last)) separator(wordsOf(last)) // the newline before
    started = true
    continued = false
    // i = -1 (j668): the carried char, read before the line's first
    for (let i = carried ? -1 : 0; i < line.length; i++) {
      const frame = frames.length > 0 ? frames[frames.length - 1] : undefined
      const brace = frame?.kind === 'brace'
      const arithmetic = innermost()
      const c = i < 0 ? carried : line[i]
      if (i >= 0) {
        quoted[i] = single || double || brace || tick || (j667 && arithmetic !== undefined)
        inSubstitution[i] = substitutions > 0
      }
      if (code && i >= 0 && inCode(frame)) {
        const words = wordsOf(frame)
        // a backslash-newline is removed before words are read (M2): it leaves the word as it was
        if (c === '\\' ? i + 1 < line.length : c === '$' || c === "'" || c === '"' || c === '`') quotedPart(words)
        else if (c === '\\') {
          // the continuation
        } else if (plainChar(words, line, i)) {
          for (let k = i; k < line.length; k++) quoted[k] = true // a comment
          break
        }
      }
      if (c === '\\' && !single) {
        quoted[i + 1] = quoted[i]
        if (i + 1 >= line.length) continued = true
        i++
      } else if (single) {
        if (c === "'") single = false
      } else if (tick) {
        if (c === '`') tick = false
      } else if (ticks && c === '`' && endOfBacktick(line, i + 1) >= 0) {
        const end = endOfBacktick(line, i + 1)
        for (let k = i + 1; k <= end; k++) quoted[k] = true
        i = end
      } else if (j667 && ticks && c === '`') tick = true
      else if (
        j668 &&
        i === line.length - 2 &&
        line[i + 1] === '\\' &&
        (c === '$' || (procs && (c === '<' || c === '>') && !'<>'.includes(line[i - 1]) && inCode(frame)))
      )
        pending = c
      else if (bash52 && c === '$' && line[i + 1] === '$') i++
      else if (c === '$' && line[i + 1] === "'" && !double) {
        const end = endOfAnsiC(line, i + 2) // j510: a backslash escapes its quote (`$'\''`)
        const stop = end < 0 ? line.length - 1 : end
        for (let k = i + 1; k <= stop; k++) quoted[k] = true
        i = stop
      } else if (c === '$' && line[i + 1] === '(' && line[i + 2] === '(' && (!j667 || arithmeticAt(i + 2))) {
        opens.push({ start: i, depth: 0, call, frames: frames.length })
        i += 2
      } else if (
        c === '(' &&
        line[i + 1] === '(' &&
        !double &&
        !arithmetic &&
        !brace &&
        (!j667 || arithmeticAt(i + 1))
      ) {
        opens.push({ start: i, depth: 0, call, frames: frames.length })
        i++
      } else if (arithmetic && !double && c === '(') arithmetic.depth++
      else if (arithmetic && !double && c === ')') {
        if (arithmetic.depth > 0) arithmetic.depth--
        else if (line[i + 1] === ')') {
          shifts.push([arithmetic.call === call ? arithmetic.start : 0, i + 1])
          opens.pop()
          i++
        }
      } else if (
        (c === '$' && (line[i + 1] === '(' || (bash52 && line[i + 1] === '{'))) ||
        (procs && (c === '<' || c === '>') && line[i + 1] === '(' && !'<>'.includes(line[i - 1]) && inCode(frame))
      ) {
        const kind = line[i + 1] === '(' ? 'substitution' : 'brace'
        frames.push({ kind, savedDouble: double, depth: 0, levels: [codeWords()] })
        if (kind === 'substitution') substitutions++
        double = false
        i++
      } else if (frame && !double && !brace && c === '(') {
        frame.depth++
        if (bash52) frame.levels.push(codeWords())
      } else if (frame && !double && c === (brace ? '}' : ')')) {
        if (bash52 && !brace && wordsOf(frame).cases > 0) {
          // a case pattern's `)`
        } else if (frame.depth > 0) {
          frame.depth--
          if (bash52) {
            frame.levels.pop()
            separator(wordsOf(frame))
          }
        } else {
          if (!brace) substitutions--
          double = frames.pop()!.savedDouble
          if (bash52) quotedPart(wordsOf(frames[frames.length - 1]))
        }
      } else if (c === "'" && !double) single = true
      else if (c === '"') double = !double
    }
    if (carried && line === '\\') pending = carried // `$\` + `\` + `(`: one more continuation
    for (const [start, end] of shifts) for (let k = Math.max(start, 0); k <= end; k++) quoted[k] = true
    const found: HeredocOp[] = []
    const pattern = new RegExp((j667 ? HEREDOC_J667 : bash52 ? HEREDOC_BASH52 : HEREDOC).source, 'g')
    for (let m = pattern.exec(line); m; m = pattern.exec(line)) {
      const at = m.index
      if (quoted[at] || line[at - 1] === '<' || line[at + 2] === '<') continue
      const written = m[2] ?? ''
      const textBody = /['"\\]/.test(written) // j509 FR-I1: else the body's substitutions run
      found.push({
        start: at,
        end: at + m[0].length,
        strip: m[1] === '-',
        word: unquoted(written),
        quoted: textBody,
        inSubstitution: inSubstitution[at] ?? false,
      })
    }
    if (found.length > 0) pending = '' // the next lines are its body (stripHeredocs)
    return found
  }
  // joins (j668): the last line read ends in such a backslash-newline (stripHeredocs drops it from the text it returns)
  return Object.assign(read, { joins: (): boolean => pending !== '' })
}

// An odd run of trailing backslashes: the newline after is a continuation.
const continues = (text: string): boolean => {
  let count = 0
  while (count < text.length && text.charCodeAt(text.length - 1 - count) === 92) count++
  return count % 2 === 1
}

export const stripHeredocs = (
  text: string,
  st: { uncertain: boolean; bash52: boolean; j667: boolean; j668?: boolean },
): string => {
  const lines = text.split('\n')
  const out: string[] = []
  let i = 0
  // One body line as bash 5.2 compares it: an unquoted delimiter joins backslash-newline first (`E\` + `OF` is `EOF`).
  // Parts joined once; each part's own trailing backslashes decide (the run before was even once one was dropped).
  const bodyLine = (join: boolean): string => {
    let read = lines[i++]
    if (!join || i >= lines.length || !continues(read)) return read
    const parts = [read.slice(0, -1)]
    while (i < lines.length) {
      read = lines[i++]
      if (i < lines.length && continues(read)) parts.push(read.slice(0, -1))
      else {
        parts.push(read)
        break
      }
    }
    return parts.join('')
  }
  // j667: bash 5.2 reads on across lines
  const shared = st.j667 ? lineReader(true, holds(text, st.j668), true, text, st.j668) : null
  // j667: where each line starts in text (the reader scans `$((` over the whole text)
  const starts: number[] = []
  if (shared) for (let k = 0, at = 0; k < lines.length; at += lines[k].length + 1, k++) starts.push(at)
  // j668: a line the reader joined to the next (lineReader `pending`) loses its backslash-newline here too, so the
  // tokenizer reads `$(` whole; every other reading pushes each line as before
  let glued = false
  const push = st.j668
    ? (written: string) => {
        const joins = shared !== null && shared.joins() && written.endsWith('\\')
        const kept = joins ? written.slice(0, -1) : written
        if (glued) out[out.length - 1] += kept
        else out.push(kept)
        glued = joins
      }
    : (written: string) => {
        out.push(written)
      }
  while (i < lines.length) {
    const line = lines[i++]
    const reader = shared ?? lineReader(st.bash52)
    const segments = [line] // the line, then each early end's rest
    const ops = reader(line, starts[i - 1]).map(op => ({ ...op, segment: 0 }))
    if (ops.length === 0) {
      push(line)
      continue
    }
    const kept: string[] = []
    let at = 0 // segment read up to `from`
    let from = 0
    for (let k = 0; k < ops.length; k++) {
      const op = ops[k]
      let body = ''
      let closed = false
      let rest: string | null = null
      while (i < lines.length) {
        // bash 5.2 compares the joined line exactly (`EOF ` is no delimiter) after dropping leading tabs for `<<-`;
        // the reading before trims trailing blanks and joins nothing
        const read = bodyLine(st.bash52 && !op.quoted)
        const stripped = op.strip ? read.replace(/^\t+/, '') : read
        const compared = st.bash52 ? stripped : stripped.replace(/[ \t]+$/, '')
        if (compared === op.word) {
          closed = true
          break
        }
        // bash52: inside `$(`, bash also ends the body at a line that starts with the delimiter when a `)` follows
        // on it; the rest of that line is shell text
        if (st.bash52 && op.inSubstitution && compared.startsWith(op.word) && compared.includes(')', op.word.length)) {
          closed = true
          rest = compared.slice(op.word.length)
          break
        }
        body += read + '\n'
      }
      if (!closed) st.uncertain = true
      // j509 FR-I1: an unquoted delimiter runs the body's substitutions: they ride the mark (build runs a target's)
      const code = op.quoted ? { word: '', whole: true } : requoted(body, st.bash52)
      if (!code.whole) st.uncertain = true
      // ops come in text order (each rest follows every segment before it): the line with each op replaced
      for (; at < op.segment; at++, from = 0) kept.push(segments[at].slice(from), '\n')
      kept.push(segments[at].slice(from, op.start), HEREDOC_MARK, code.word)
      from = op.end
      if (rest !== null) {
        // the rest reads on after the line's newline; its own heredocs queue behind the line's pending ones (bash's
        // order: their bodies start at the next line)
        segments.push(rest)
        // j667: the rest ends the last body line read; one that spans a joined continuation is read alone
        const restAt = shared ? starts[i - 1] + lines[i - 1].length - rest.length : -1
        const offset = restAt >= 0 && text.startsWith(rest, restAt) ? restAt : undefined
        for (const found of reader(rest, offset)) ops.push({ ...found, segment: segments.length - 1 })
      }
    }
    for (; at < segments.length - 1; at++, from = 0) kept.push(segments[at].slice(from), '\n')
    kept.push(segments[at].slice(from))
    push(kept.join(''))
  }
  return out.join('\n')
}
