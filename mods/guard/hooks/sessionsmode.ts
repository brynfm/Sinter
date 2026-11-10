// G6: `sessions.py mode` is the user's switch (j68, autonomous project mode). A tripwire on the honest path, not the
// control: the control is the environment check in sessions.py (`CLAUDE_CODE_SESSION_ID`, `_terminal_caller`). This
// catches a session that reaches for the switch, also with a stripped env. It cannot stop a shell that builds the words
// at run time (`S=sessions.py; python $S mode ...`, a glob, `python -c`, a copied or written script): those still meet
// the env check. Acts in every project. Reads the call's raw text, not the parsed commands: a wrapper, an alias or a
// quoted `bash -c` still shows the words. Showing the mode needs no Bash call (the board shows it), so `mode` alone is
// refused too. `sessions.py --help` and every other verb stay allowed.
//
// Matching: line continuations (backslash or backtick + newline) are joined, the `--run` value of a lone
// `sessions.py ask` is cut out (below), quote characters are deleted (the shell joins `"mode"`, `m""ode`), then
// /sessions.py mode/ is tested, case-insensitive (Windows paths).
//
// The handover path stays open: `sessions.py ask --run "<command>"` stores the command for the user. The value is cut
// only when a quote-aware scan of the whole command finds exactly one `sessions.py ask` and nothing that could run
// or change the quote state: quotes balanced; outside quotes no `;` `&` `|` newline backtick or `$(`; inside double
// quotes no `$` or backtick; no backslash before a quote; the value one quoted token (`--run "x"`, `--run='x'`).
// Anything else: no cut, the words stay in the text, refused.

const SESSIONS_MODE = /sessions\.py\s+mode(\s|$)/i
const ASK_VERB = /sessions\.py\s+ask(\s|$)/gi
const CONTINUATION = /(?:\\|`)\r?\n/g

export const TERMINAL_ONLY = 'Run it in your own terminal; a session hands it over with sessions.py ask --run "<command>".'

const cutAskRunValue = (text: string): string => {
  if ((text.match(ASK_VERB) ?? []).length !== 1) return text
  let out = ''
  let quote = ''
  let runValueAt = -1 // index where a --run value would start
  let cutFrom = -1 // out length before the open --run value
  for (let i = 0; i < text.length; i++) {
    const c = text[i]
    if (quote === '') {
      if (/[;&|\r\n`]/.test(c) || (c === '$' && text[i + 1] === '(')) return text
      if (c === '\\' && /['"]/.test(text[i + 1] ?? '')) return text
      if (c === '"' || c === "'") {
        quote = c
        if (i === runValueAt) cutFrom = out.length
        out += c
        continue
      }
      if (text.startsWith('--run', i) && (i === 0 || /\s/.test(text[i - 1])) && /[ \t=]/.test(text[i + 5] ?? '')) {
        let j = i + 5
        if (text[j] === '=') j++
        else while (text[j] === ' ' || text[j] === '\t') j++
        out += text.slice(i, j)
        runValueAt = j
        i = j - 1
        continue
      }
      out += c
    } else {
      if (c === '\\' && /['"]/.test(text[i + 1] ?? '')) return text
      if (quote === '"' && (c === '$' || c === '`')) return text
      if (c === quote) {
        quote = ''
        if (cutFrom >= 0) {
          if (i + 1 < text.length && !/\s/.test(text[i + 1])) return text
          out = out.slice(0, cutFrom)
          cutFrom = -1
          continue
        }
      }
      out += c
    }
  }
  return quote === '' ? out : text
}

export const sessionsMode = (text: string): string | null => {
  const visible = cutAskRunValue(text.replace(CONTINUATION, '')).replace(/['"]/g, '')
  return SESSIONS_MODE.test(visible) ? `guard G6: ${TERMINAL_ONLY}` : null
}
