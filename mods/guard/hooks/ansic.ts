// Bash's own quoting the guard must read as bash does (j510, review P1). `$'...'` (ANSI-C quoting): bash decodes its
// escapes before the program sees the word, so `$'\x2ecredentials.json'` names `.credentials.json`. `$"..."`: a
// locale-translated string, its text as written when no translation exists. Git Bash drops every CR before it reads a
// line (`.cred<CR>entials.json` is one name); another bash reads a CR as a word character: no word ends at one either way.
// Decoded as bash 5.2 does (probed on msys): `\xHH` 1-2 hex digits, `\uHHHH` 1-4, `\UHHHHHHHH` 1-8, octal 1-3 digits
// (the low byte); `\a \b \e \E \f \n \r \t \v \\ \' \" \?`; `\cX` a control character (`\c?` DEL; `\c\\` and `\c\`
// one character). Kept as written: an unknown escape, `\x`, `\u` or `\U` with no digit, a code point no character
// has, a trailing `\c`. A NUL ends the quoted part only (`$'ab\0cd'ef` is `abef`). A code point past ASCII is read as
// a UTF-8 locale does; a C locale keeps it as written: no ASCII name either way. Pure, linear.
// harness/antigravity/guard_claudefiles.py ports it: same decoding.

const BACKSLASH = String.fromCharCode(92)
const QUOTE = "'"
const SIMPLE = new Map<string, string>([
  ['a', '\u0007'],
  ['b', '\u0008'],
  ['e', '\u001b'],
  ['E', '\u001b'],
  ['f', '\u000c'],
  ['n', '\u000a'],
  ['r', '\u000d'],
  ['t', '\u0009'],
  ['v', '\u000b'],
  [BACKSLASH, BACKSLASH],
  [QUOTE, QUOTE],
  ['"', '"'],
  ['?', '?'],
])
const HEX = /^[0-9a-fA-F]$/
const OCTAL = /^[0-7]$/
const WIDTH = new Map<string, number>([['x', 2], ['u', 4], ['U', 8]])

// Up to `most` characters of `body` from `at` that `digit` accepts.
const digits = (body: string, at: number, most: number, digit: RegExp): string => {
  let end = at
  while (end < body.length && end - at < most && digit.test(body.charAt(end))) end++
  return body.slice(at, end)
}

// The text bash makes of a `$'...'` body (the part between the quotes).
export const ansiC = (body: string): string => {
  let out = ''
  let at = 0
  while (at < body.length) {
    const char = String.fromCodePoint(body.codePointAt(at) ?? 0)
    if (char !== BACKSLASH || at + 1 >= body.length) {
      out += char
      at += char.length
      continue
    }
    const kind = String.fromCodePoint(body.codePointAt(at + 1) ?? 0)
    let code: number | null = null // a character decoded from a number
    let used = 1 + kind.length // the escape's length
    const simple = SIMPLE.get(kind)
    if (simple !== undefined) {
      out += simple
      at += used
      continue
    }
    if (OCTAL.test(kind)) {
      const run = digits(body, at + 1, 3, OCTAL)
      code = parseInt(run, 8) & 0xff
      used = 1 + run.length
    } else if (WIDTH.has(kind)) {
      const run = digits(body, at + 2, WIDTH.get(kind) ?? 0, HEX)
      const value = parseInt(run, 16)
      if (run !== '' && !(value > 0x10ffff || (value >= 0xd800 && value <= 0xdfff))) {
        code = value
        used += run.length
      }
    } else if (kind === 'c' && at + 2 < body.length) {
      const target = String.fromCodePoint(body.codePointAt(at + 2) ?? 0)
      if (target === BACKSLASH) {
        code = 0x1c
        used += body.charAt(at + 3) === BACKSLASH ? 2 : 1
      } else {
        code = target === '?' ? 0x7f : (target.codePointAt(0) ?? 0) & 0x1f
        used += target.length
      }
    }
    if (code === 0) return out // a NUL ends the quoted part
    out += code === null ? body.slice(at, at + used) : String.fromCodePoint(code)
    at += used
  }
  return out
}

// Index of the quote closing a `$'...'` body that starts at `from` (a backslash escapes the next character), or -1.
export const endOfAnsiC = (text: string, from: number): number => {
  for (let at = from; at < text.length; at += text.charAt(at) === BACKSLASH ? 2 : 1) {
    if (text.charAt(at) === QUOTE) return at
  }
  return -1
}

// A heredoc delimiter as bash compares it: quotes removed, `$'...'` decoded, no expansion (`<<E"O"F` waits for `EOF`).
export const unquoted = (word: string): string => {
  let out = ''
  let at = 0
  while (at < word.length) {
    const char = word.charAt(at)
    const next = word.charAt(at + 1)
    if (char === QUOTE || (char === '$' && next === QUOTE)) {
      const end = char === QUOTE ? word.indexOf(QUOTE, at + 1) : endOfAnsiC(word, at + 2)
      const stop = end < 0 ? word.length : end
      const body = word.slice(char === QUOTE ? at + 1 : at + 2, stop)
      out += char === QUOTE ? body : ansiC(body)
      at = stop + 1
    } else if (char === '"' || (char === '$' && next === '"')) {
      at += char === '"' ? 1 : 2
      while (at < word.length && word.charAt(at) !== '"') {
        const pair = word.charAt(at) === BACKSLASH && ['$', '`', '"', BACKSLASH].includes(word.charAt(at + 1))
        out += word.charAt(pair ? at + 1 : at)
        at += pair ? 2 : 1
      }
      at++
    } else {
      out += char === BACKSLASH ? next : char
      at += char === BACKSLASH ? 2 : 1
    }
  }
  return out
}

// G10's raw half reads this spelling too: CRs dropped, each `$'...'` decoded in place (an unclosed one to the end),
// `$"` read as `"`. Quotes are not followed: a `$'` inside other quotes is decoded too, only ever a false refusal.
export const bashSpelling = (text: string): string => {
  const source = text.split('\r').join('')
  let out = ''
  let from = 0
  for (let at = source.indexOf('$'); at >= 0; at = source.indexOf('$', from)) {
    const next = source.charAt(at + 1)
    if (next === QUOTE) {
      const end = endOfAnsiC(source, at + 2)
      out += source.slice(from, at) + ansiC(source.slice(at + 2, end < 0 ? source.length : end))
      from = end < 0 ? source.length : end + 1
    } else {
      out += source.slice(from, next === '"' ? at : at + 1)
      from = at + 1
    }
  }
  return out + source.slice(from)
}
