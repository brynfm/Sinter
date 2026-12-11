// G6: `sessions.py mode` is the user's switch (j68, autonomous project mode), `sessions.py restore` the terminal's too
// (D8), and a session's sessions.py call keeps the session's own CLAUDE_CODE_SESSION_ID and CLAUDE_PID (spec D1's env
// half: a stripped or set env makes a call the terminal's, or another session's: the coordinator's answers stand for
// the user in an autonomous project). A tripwire on the honest path, not the control: the control is the environment
// check in sessions.py (`CLAUDE_CODE_SESSION_ID`, `_terminal_caller`). It cannot stop a shell that builds the words at
// run time (`S=sessions.py; python $S mode ...`, a glob, `python -c`, a copied or written script): those still meet
// the env check. Acts in every project. Reads the call's raw text, not the parsed commands: a wrapper, an alias or a
// quoted `bash -c` still shows the words. Showing the mode needs no Bash call (the board shows it), so `mode` alone is
// refused too. `sessions.py --help` and every other verb stay allowed.
//
// Matching: line continuations (backslash or backtick + newline) are joined, the `--run` value of a lone
// `sessions.py ask` is cut out (below), quote characters, backslashes and backticks are deleted (the shell joins
// `"mode"`, `m""ode`; bash reads `mo\de`, PowerShell `mo`de`, as `mode`), then tested, case-insensitive (Windows
// paths): /sessions.py (mode|restore)/; or `sessions.py` anywhere with one of ENV_TRICKS.
//
// The handover path stays open: `sessions.py ask --run "<command>"` stores the command for the user. The value is cut
// only when a quote-aware scan of the whole command finds exactly one `sessions.py ask` and nothing that could run
// or change the quote state: quotes balanced; outside quotes no `;` `&` `|` newline backtick or `$(`; inside double
// quotes no `$` or backtick; no backslash before a quote; the value one quoted token (`--run "x"`, `--run='x'`).
// Anything else: no cut, the words stay in the text, refused.

const SESSIONS_MODE = /sessions\.py[\s,]+(mode|restore)(\s|,|$)/i // `,`: a Start-Process argument list (D-F10)
const SESSIONS_PY = /sessions\.py/i
const ASK_VERB = /sessions\.py\s+ask(\s|$)/gi
const CONTINUATION = /(?:\\|`)\r?\n/g
const NAME = '(?:CLAUDE_CODE_SESSION_ID|CLAUDE_PID)'
// Set or unset, in bash, cmd or PowerShell: `NAME=` `NAME+=` (also `export`, `set`, `env NAME=`), `env -u NAME`
// `--unset[=]NAME`, `unset ... NAME`, `$env:NAME` `${env:NAME}` `Remove-Item Env:NAME`,
// `[Environment]::SetEnvironmentVariable('NAME'`; or a whole env dropped: `env -i`, `env -`, `--ignore-environment`.
const ENV_TRICKS = [
  new RegExp(String.raw`(?<!\w)${NAME}\+?=`, 'i'),
  new RegExp(String.raw`(?:-u\s*|--unset[=\s]\s*)${NAME}(?!\w)`, 'i'),
  new RegExp(String.raw`\bunset\b[^;&|\n]*?(?<!\w)${NAME}(?!\w)`, 'i'),
  new RegExp(String.raw`(?<!\w)env:${NAME}(?!\w)`, 'i'),
  new RegExp(String.raw`SetEnvironmentVariable\s*\(\s*${NAME}(?!\w)`, 'i'),
  /(?<![\w-])env\s+(?:(?:-\S*|\w+=\S*)\s+)*?(?:-i|-|--ignore-environment)(?=\s|$)/i,
  /-UseNewEnvironment\b/i, // D-F10: Start-Process with a fresh env
  /(?<!\w)env:\\?CLAUDE\w*[*?]/i, // D-F10: `Remove-Item env:CLAUDE*`
]

export const TERMINAL_ONLY = 'Run it in your own terminal; a session hands it over with sessions.py ask --run "<command>".'
export const ENV_KEPT = 'A session runs sessions.py with its own CLAUDE_CODE_SESSION_ID and CLAUDE_PID: no set, unset or emptied env beside it.'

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

// The text as matched (header, Matching): continuations joined, a lone ask's --run value cut, quotes deleted.
export const visibleText = (text: string): string => cutAskRunValue(text.replace(CONTINUATION, '')).replace(/['"\\`]/g, '')

export const sessionsMode = (text: string): string | null => {
  const visible = visibleText(text)
  if (SESSIONS_MODE.test(visible)) return `guard G6: ${TERMINAL_ONLY}`
  if (SESSIONS_PY.test(visible) && ENV_TRICKS.some(trick => trick.test(visible))) return `guard G6: ${ENV_KEPT} ${TERMINAL_ONLY}`
  return null
}
