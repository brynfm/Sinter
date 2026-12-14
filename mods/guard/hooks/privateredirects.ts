// G12's redirect files (privatepaths.ts): the parser drops them, so the raw line is scanned. Quoted text, comments and
// heredoc bodies are data, never read (fix 1, M3: a commit message naming a protected file runs); `$(...)` and
// backticks inside double quotes or an unquoted-delimiter heredoc body are code, and so is a heredoc fed to a shell
// (`bash <<EOF`). A nested shell's script
// (`bash -c '...'`, `powershell -Command ...`) is scanned from its parsed command (scriptOf): shell.ts keeps its own
// nesting private (Pi copies it). A `cmd /c` script is read by cmd's rules and as bash, both judged (j509 G2). Pure.
// Past MAX_DEPTH nested regions the scan stops (`tooDeep`: the line is refused).

import { ansiC, endOfAnsiC } from './ansic.ts'
import { cmdName, type Command, type Shell } from './shell.ts'

export type Redirects = { reads: string[]; writes: string[]; tooDeep: boolean }
export type ScriptShell = Shell | 'cmd'

const BACKSLASH = String.fromCharCode(92)
const MAX_DEPTH = 32
// j509 G1: bash breaks words on space, tab, newline and its operators only (NBSP, VT, FF, U+2028 are word characters;
// CR too, on Linux); PowerShell takes every Unicode blank as one. A wider set ends a file early or starts a comment
// bash never sees: the redirect after it hidden.
const BLANK: Record<Shell, RegExp> = { bash: /[ \t]/, powershell: /[^\S\n]/ }
const TARGET_END: Record<Shell, RegExp> = { bash: /[ \t\n;|&<>()]/, powershell: /[\s;|&<>()]/ }
const BASH_SEPARATOR = /[ \t\n;|&()<>]/ // ends a word: the next character starts one
const PS_WORD_START = /[\s;|&()]/ // `#` after one: comment
const WORD_STOP = /[ \t\n;|&<>()'"`$#]/
// j509 G4: the word after `>&` names a descriptor only when all digits (`N-` moves one, `-` closes); any other word is
// a file (`>&2name` writes `2name`).
const DESCRIPTOR = /^(?:\d+-?|-)$/
const CR = String.fromCharCode(13)
const SHELLS = new Set(['bash', 'sh', 'zsh', 'dash', 'ksh', 'pwsh', 'powershell'])
// Words after which the next word is still the program: prefixes and Bash's reserved words.
const PREFIXES = new Set([
  'sudo', 'doas', 'env', 'time', 'nice', 'nohup', 'command', 'exec', 'builtin', '{', '!', 'if', 'then', 'else', 'elif',
  'do', 'while', 'until',
])

// expands: the delimiter holds no quote or backslash, so bash runs the body's `$(...)` and backticks (j509 FR-I1)
type Heredoc = { delimiter: string; strip: boolean; code: boolean; expands: boolean }

// Index of the quote closing a `'...'` from `from`, or the end.
const singleClose = (text: string, from: number): number => {
  const close = text.indexOf("'", from)
  return close < 0 ? text.length : close
}
// PowerShell `'...'`: `''` is a quote.
const psSingleClose = (text: string, from: number): number => {
  let at = from
  for (;;) {
    const close = text.indexOf("'", at)
    if (close < 0) return text.length
    if (text[close + 1] !== "'") return close
    at = close + 2
  }
}
// Bash `$'...'`: backslash escapes; unclosed -> the end, as singleClose.
const ansiClose = (text: string, from: number): number => {
  const close = endOfAnsiC(text, from)
  return close < 0 ? text.length : close
}
// j545: bash drops a backslash-newline (a line continuation) bare and inside `"..."`, never inside `'...'` or `$'...'`.
const LINE_JOIN = BACKSLASH + '\n'
// Past any line continuations from `at`: bash joins them before it reads a word (`$\<NL>'...'` is `$'...'`).
const pastJoins = (text: string, at: number): number => {
  let next = at
  while (text.startsWith(LINE_JOIN, next)) next += 2
  return next
}
// A bash `"..."` body as part of a file name: line continuations dropped, other escapes kept as written.
const joinedLines = (body: string): string => {
  let out = ''
  let at = 0
  while (at < body.length) {
    const pair = body.slice(at, at + 2)
    if (pair === LINE_JOIN) at += 2
    else if (body[at] === BACKSLASH) {
      out += pair
      at += 2
    } else out += body[at++]
  }
  return out
}

// A redirect's file from `from`: blanks skipped, quotes dropped (their text kept), to a blank or operator. Code inside
// (`$(...)`) is scanned and leaves `$` in the word (a word built at run time: unresolved). `until` = the scan's own
// close: a backtick there ends the file, never opens a substitution (`` `cat < file` ``; j509 FR-I1 sibling).
// Bash `$'...'` is decoded, `$"..."` read as `"..."` and line continuations joined, as bash does (j545, j509
// verification V1): the file, the word after `>&` and a heredoc delimiter all come from here.
const targetAt = (
  text: string, from: number, shell: Shell, depth: number, found: Redirects, until = '',
): [string, number] => {
  let at = from
  // j545 I1: blanks and bash line continuations, in any order and number (`> \<NL> file` names `file`)
  for (;;) {
    if (at < text.length && BLANK[shell].test(text[at])) at++
    else if (shell === 'bash' && text.startsWith(LINE_JOIN, at)) at += 2
    else break
  }
  let word = ''
  while (at < text.length && !TARGET_END[shell].test(text[at])) {
    const char = text[at]
    // j545 I2: the quote after a bash `$`, past line continuations (`$\<NL>'...'` decodes as `$'...'`)
    const quoteAt = shell === 'bash' && char === '$' ? pastJoins(text, at + 1) : -1
    const bashQuote = quoteAt < 0 ? '' : text[quoteAt] ?? '' // `'` or `"` after a bash `$`
    if (char === '`' && until === '`') break
    if (bashQuote === "'") {
      const close = ansiClose(text, quoteAt + 1)
      word += ansiC(text.slice(quoteAt + 1, close))
      at = close + 1
    } else if (char === "'") {
      const close = shell === 'bash' ? singleClose(text, at + 1) : psSingleClose(text, at + 1)
      word += text.slice(at + 1, close)
      at = close + 1
    } else if (char === '"' || bashQuote === '"') {
      const open = char === '"' ? at + 1 : quoteAt + 1
      const end = shell === 'bash' ? scanDouble(text, open, depth, found) : scanPsDouble(text, open, depth, found)
      const body = text.slice(open, end - 1)
      word += shell === 'bash' ? joinedLines(body) : body
      at = end
    } else if (char === (shell === 'bash' ? BACKSLASH : '`')) {
      if (text.slice(at, at + 2) !== LINE_JOIN) word += text[at + 1] ?? ''
      at += 2
    } else if (char === '$' && text[at + 1] === '(') {
      word += '$'
      at = shell === 'bash' ? scanBash(text, at + 2, ')', depth + 1, found) : scanPowerShell(text, at + 2, ')', depth + 1, found)
    } else if (char === '`' && shell === 'bash') {
      word += '$'
      at = scanBash(text, at + 1, '`', depth + 1, found)
    } else {
      word += char
      at++
    }
  }
  return [word, at]
}

// `>`, `>>`, `>|`, `&>`, `&>>`, `>& file`, `<`, `<>` at `at`; `>&1`, `>&-`, `<&` copy a descriptor: no file. A word
// after `>&` is read whole, then judged a descriptor or a file.
const redirectAt = (text: string, at: number, shell: Shell, depth: number, found: Redirects, until = ''): number => {
  if (text[at] === '<') {
    if (text[at + 1] === '&') return at + 2
    const both = text[at + 1] === '>'
    const [word, end] = targetAt(text, at + (both ? 2 : 1), shell, depth, found, until)
    if (word !== '') {
      found.reads.push(word)
      if (both) found.writes.push(word)
    }
    return end
  }
  let next = text[at] === '&' ? at + 2 : at + 1
  if (text[next] === '>' || text[next] === '|') next++
  const copy = text[next] === '&'
  const [word, end] = targetAt(text, copy ? next + 1 : next, shell, depth, found, until)
  if (word !== '' && !(copy && DESCRIPTOR.test(word))) found.writes.push(word)
  return end
}

// Past the bodies of the heredocs a line opened, from the line after it; a body fed to a shell is scanned as code.
const pastBodies = (text: string, from: number, heredocs: Heredoc[], depth: number, found: Redirects): number => {
  let at = from
  for (const doc of heredocs) {
    const start = at
    let bodyEnd = text.length
    let after = text.length
    while (at < text.length) {
      const newline = text.indexOf('\n', at)
      const lineEnd = newline < 0 ? text.length : newline
      let line = text.slice(at, lineEnd)
      if (doc.strip) line = line.replace(/^\t+/, '')
      // Exact (bash), or CRs dropped (Git Bash): the earlier end, so no code hides in a body.
      if (line === doc.delimiter || line.split(CR).join('') === doc.delimiter.split(CR).join('')) {
        bodyEnd = at
        after = newline < 0 ? text.length : newline + 1
        break
      }
      at = newline < 0 ? text.length : newline + 1
    }
    if (doc.code) scanBash(text.slice(start, bodyEnd), 0, '', depth + 1, found)
    else if (doc.expands) scanDouble(text.slice(start, bodyEnd), 0, depth + 1, found, '')
    at = after
  }
  return at
}

// Bash text from `from` to `until` (`)` closing a `$(`, a backtick) or the end; the index past it.
const scanBash = (text: string, from: number, until: string, depth: number, found: Redirects): number => {
  if (depth > MAX_DEPTH) {
    found.tooDeep = true
    return text.length
  }
  let at = from
  let parens = 0
  let expect = true // the next plain word is a command's program
  let program = ''
  let wordStart = true // a `#` here starts a comment
  const heredocs: Heredoc[] = []
  while (at < text.length) {
    const char = text[at]
    const next = text[at + 1]
    if (char === until && (until !== ')' || parens === 0)) return at + 1
    const startsWord = wordStart
    // j509 FR-C1: a word starts past an unquoted blank, newline or operator (`<(`, `>(` open a word); a line
    // continuation keeps the start; past anything else (word character, quote, escape, substitution) it is mid-word.
    wordStart = (BASH_SEPARATOR.test(char) && !(next === '(' && (char === '<' || char === '>'))) ||
      (startsWord && char === BACKSLASH && next === '\n')
    const quoteAt = char === '$' ? pastJoins(text, at + 1) : -1 // j545 I2: `$\<NL>'...'` is `$'...'`
    if (char === BACKSLASH) at += 2
    else if (char === "'") at = singleClose(text, at + 1) + 1
    else if (quoteAt >= 0 && text[quoteAt] === "'") at = ansiClose(text, quoteAt + 1) + 1
    else if (char === '"') at = scanDouble(text, at + 1, depth, found)
    else if (char === '`') at = scanBash(text, at + 1, '`', depth + 1, found)
    else if ((char === '$' || char === '<' || char === '>') && next === '(') at = scanBash(text, at + 2, ')', depth + 1, found)
    else if (char === '#' && startsWord) {
      const newline = text.indexOf('\n', at)
      at = newline < 0 ? text.length : newline
    } else if (char === '\n') {
      at = pastBodies(text, at + 1, heredocs, depth, found)
      heredocs.length = 0
      expect = true
    } else if (char === '<' && next === '<') {
      if (text[at + 2] === '<') at = targetAt(text, at + 3, 'bash', depth, found, until)[1] // a here-string's text
      else {
        const strip = text[at + 2] === '-'
        const opener = at + (strip ? 3 : 2)
        const [delimiter, end] = targetAt(text, opener, 'bash', depth, found, until)
        const written = text.slice(opener, end).split(LINE_JOIN).join('') // a line continuation quotes nothing
        const expands = !written.includes("'") && !written.includes('"') && !written.includes(BACKSLASH)
        if (delimiter !== '') heredocs.push({ delimiter, strip, code: SHELLS.has(program), expands })
        at = end
      }
    } else if (char === '>' || char === '<' || (char === '&' && next === '>')) {
      at = redirectAt(text, at, 'bash', depth, found, until)
    } else if (char === ';' || char === '|' || char === '&') {
      expect = true
      at++
    } else if (char === '(' || char === ')') {
      parens += char === '(' ? 1 : -1
      expect = char === '('
      at++
    } else if (BLANK.bash.test(char)) at++
    else {
      // j545: a backslash escapes the next character, as bash reads a word (`ab\'` opens no quote; `a\<NL>` joins the
      // line, so no heredoc body starts there)
      let end = at + 1
      while (end < text.length && !WORD_STOP.test(text[end])) end += text[end] === BACKSLASH ? 2 : 1
      end = Math.min(end, text.length)
      if (expect) {
        const word = text.slice(at, end).split(LINE_JOIN).join('') // `bas\<NL>h` runs `bash`
        if (!word.includes('=')) {
          program = cmdName(word)
          expect = PREFIXES.has(program)
        }
      }
      at = end
    }
  }
  return at
}

// Bash `"..."` from `from`: `$(...)` and backticks are code; the index past the closing quote. A heredoc body read so
// passes `quote` '': no quote ends it.
const scanDouble = (text: string, from: number, depth: number, found: Redirects, quote = '"'): number => {
  let at = from
  while (at < text.length) {
    const char = text[at]
    if (char === quote) return at + 1
    if (char === BACKSLASH) at += 2
    else if (char === '$' && text[at + 1] === '(') at = scanBash(text, at + 2, ')', depth + 1, found)
    else if (char === '`') at = scanBash(text, at + 1, '`', depth + 1, found)
    else at++
  }
  return text.length
}

// PowerShell text: `'...'`, here-strings (`@'`/`@"` to a line starting `'@`/`"@`), comments are data; `"..."` holds code
// only in `$(...)`. `<` is reserved there: read anyway (an over-read).
const scanPowerShell = (text: string, from: number, until: string, depth: number, found: Redirects): number => {
  if (depth > MAX_DEPTH) {
    found.tooDeep = true
    return text.length
  }
  let at = from
  let parens = 0
  while (at < text.length) {
    const char = text[at]
    const next = text[at + 1]
    if (char === until && parens === 0) return at + 1
    if (char === '`') at += 2
    else if (char === '@' && (next === "'" || next === '"') && /^\r?\n/.test(text.slice(at + 2, at + 4))) {
      const close = text.indexOf(`\n${next}@`, at + 2)
      at = close < 0 ? text.length : close + 3
    } else if (char === "'") at = psSingleClose(text, at + 1) + 1
    else if (char === '"') at = scanPsDouble(text, at + 1, depth, found)
    else if (char === '<' && next === '#') {
      const close = text.indexOf('#>', at + 2)
      at = close < 0 ? text.length : close + 2
    } else if (char === '#' && (at === from || PS_WORD_START.test(text[at - 1]))) {
      const newline = text.indexOf('\n', at)
      at = newline < 0 ? text.length : newline
    } else if (char === '(' || char === ')') {
      parens += char === '(' ? 1 : -1
      at++
    } else if (char === '>' || char === '<') at = redirectAt(text, at, 'powershell', depth, found)
    else at++
  }
  return at
}

const scanPsDouble = (text: string, from: number, depth: number, found: Redirects): number => {
  let at = from
  while (at < text.length) {
    const char = text[at]
    if (char === '"' && text[at + 1] === '"') at += 2
    else if (char === '"') return at + 1
    else if (char === '`') at += 2
    else if (char === '$' && text[at + 1] === '(') at = scanPowerShell(text, at + 2, ')', depth + 1, found)
    else at++
  }
  return text.length
}

// ---- cmd.exe's script (`cmd /c ...`; j509 G2), as probed on cmd.exe: `"` toggles a quote (dropped, its text kept);
// `^` outside one keeps the next character as written (`priv^acy.json` opens `privacy.json`); bash's `\` and `'` are
// plain there. A redirect (`>`, `>>`, `<`; `>&`/`<&` + all digits: a handle) takes the file after the blanks before
// it (space, tab, `,`, `;`, `=`, VT), to one of them or `&|<>`; `(` is part of the name, `)` ends it in a block.

const CMD_BLANK = /[ \t,;=\v]/
const CMD_TARGET_END = /[ \t,;=\v\n&|<>]/
const CMD_HANDLE = /^\d+$/
const CMD_SPLITS = /[\s)]+/ // the file also judged split at any JS blank and at `)`: fail closed

// A cmd word from `from` to an unquoted character `ends` holds; the index past it.
const cmdWordAt = (text: string, from: number, ends: RegExp): [string, number] => {
  let at = from
  let word = ''
  let quoted = false
  for (; at < text.length; at++) {
    const char = text[at]
    if (char === '"') quoted = !quoted
    else if (quoted) word += char
    else if (char === '^') word += text[++at] ?? ''
    else if (ends.test(char)) break
    else word += char
  }
  return [word, at]
}

// The redirect file at `at` (a `>` or `<`); the index past it.
const cmdRedirectAt = (text: string, at: number, found: Redirects): number => {
  let next = at + 1
  if (text[at] === '>' && text[next] === '>') next++
  const copy = text[next] === '&'
  if (copy) next++
  while (next < text.length && CMD_BLANK.test(text[next])) next++
  const [word, end] = cmdWordAt(text, next, CMD_TARGET_END)
  if (word !== '' && !(copy && CMD_HANDLE.test(word))) {
    const parts = word.split(CMD_SPLITS).filter(part => part !== '' && part !== word)
    const list = text[at] === '>' ? found.writes : found.reads
    list.push(word, ...parts)
  }
  return end
}

const scanCmd = (text: string, found: Redirects): void => {
  let quoted = false
  let at = 0
  while (at < text.length) {
    const char = text[at]
    if (!quoted && (char === '>' || char === '<')) at = cmdRedirectAt(text, at, found)
    else {
      if (char === '"') quoted = !quoted
      at += !quoted && char === '^' ? 2 : 1
    }
  }
}

// A cmd script's commands (split at `&`, `|`, a line end), each its words as cmd hands them on (quotes dropped, `^`
// applied; privatepaths judges them). Read twice, fail closed: by cmd's rules, and with every `^` and `"` dropped (a
// caret inside quotes, a program's own quoting).
const CMD_WORD_END = /[\s&|<>]/
export const cmdCommands = (text: string): string[][] => {
  const commands: string[][] = []
  for (const script of [text, text.replace(/[\^"]/g, '')]) {
    let words: string[] = []
    let at = 0
    while (at < script.length) {
      const char = script[at]
      if (char === '&' || char === '|' || char === '\n') {
        if (words.length > 0) commands.push(words)
        words = []
        at++
      } else if (CMD_WORD_END.test(char)) at++
      else {
        const [word, end] = cmdWordAt(script, at, CMD_WORD_END)
        if (word !== '') words.push(word)
        at = end
      }
    }
    if (words.length > 0) commands.push(words)
  }
  return commands
}

// Adds the redirect files of `text`, read as `shell`, to `found`.
// Bash read twice when the text holds a CR: as Linux bash (a word character) and as Git Bash (every CR dropped first).
// A cmd script is read by cmd's rules and as bash (shell.ts's reading of it): either one's files.
export const scanScript = (text: string, shell: ScriptShell, found: Redirects): void => {
  if (shell === 'powershell') return void scanPowerShell(text, 0, '', 0, found)
  if (shell === 'cmd') scanCmd(text, found)
  scanBash(text, 0, '', 0, found)
  if (text.includes(CR)) scanBash(text.split(CR).join(''), 0, '', 0, found)
}

export const redirectTargets = (text: string, shell: Shell = 'bash'): Redirects => {
  const found: Redirects = { reads: [], writes: [], tooDeep: false }
  scanScript(text, shell, found)
  return found
}

// ---- A nested shell's script, as shell.ts `nested` reads it (its regexes copied: that file stays untouched).

const SH = new Set(['bash', 'sh', 'zsh', 'dash', 'ksh'])
const SH_SCRIPT = /^-[a-zA-Z]*c[a-zA-Z]*$/
const CMD_SCRIPT = /^\/\/?[ck]$/i
const PS_COMMAND = /^-c(o(m(m(a(n(d)?)?)?)?)?)?$/i
const PS_ENCODED = /^-e(c|n(c(o(d(e(d(c(o(m(m(a(n(d)?)?)?)?)?)?)?)?)?)?)?)?)?$/i
const PS_FILE = /^-(file|f)$/i
const PS_OPTION_VALUES =
  /^-(executionpolicy|ex|ep|windowstyle|w|version|v|inputformat|outputformat|of|configurationname|psconsolefile|workingdirectory|wd)$/i

const decoded = (base64: string): string => {
  try {
    return new TextDecoder('utf-16le').decode(Uint8Array.from(atob(base64), char => char.charCodeAt(0)))
  } catch {
    return ''
  }
}

export const scriptOf = (cmd: Command): { text: string; shell: ScriptShell } | null => {
  const { argv } = cmd
  const name = cmdName(argv[0] ?? '')
  if (SH.has(name)) {
    const flag = argv.findIndex((arg, at) => at > 0 && SH_SCRIPT.test(arg))
    return flag > 0 && flag + 1 < argv.length ? { text: argv[flag + 1], shell: 'bash' } : null
  }
  if (name === 'cmd') {
    const flag = argv.findIndex((arg, at) => at > 0 && CMD_SCRIPT.test(arg))
    return flag > 0 ? { text: argv.slice(flag + 1).join(' '), shell: 'cmd' } : null
  }
  if (name === 'eval' && cmd.shell === 'bash') return { text: argv.slice(1).join(' '), shell: 'bash' }
  if (name === 'powershell' || name === 'pwsh') {
    for (let at = 1; at < argv.length; at++) {
      const arg = argv[at]
      if (PS_COMMAND.test(arg)) return { text: argv.slice(at + 1).join(' '), shell: 'powershell' }
      if (PS_ENCODED.test(arg)) return { text: decoded(argv[at + 1] ?? ''), shell: 'powershell' }
      if (PS_FILE.test(arg)) return null
      if (PS_OPTION_VALUES.test(arg)) at++
      else if (!arg.startsWith('-')) return { text: argv.slice(at).join(' '), shell: 'powershell' }
    }
    return null
  }
  if (cmd.shell === 'powershell' && (name === 'invoke-expression' || name === 'iex')) {
    return { text: argv.slice(1).filter(arg => !/^-command$/i.test(arg)).join(' '), shell: 'powershell' }
  }
  return null
}
