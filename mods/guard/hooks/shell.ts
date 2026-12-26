// The guard's shell parser (design §4.1): splits a Bash or PowerShell command line into the simple commands it
// runs, each with its words, whether its stdin is redirected, and the directory it runs in. Pure, no `$`.
// Anything it cannot read for certain (an unbalanced quote or bracket, an unterminated heredoc) sets
// `uncertain`; the guard still judges the commands read (D-F8: Bash runs the lines before a parse error, and a
// command whose heredoc never closes). Text a quote or heredoc swallowed is never read as commands.

import { ansiC, endOfAnsiC } from './ansic.ts'
import { closeOf, endOfBacktick, endOfDouble, parenCloser, setCodeReading } from './brackets.ts'
import { stripHeredocs } from './heredocs.ts'
import { CD, changeDir, folderAt, stepPath, UNKNOWN, type Folder } from './folders.ts'
// Importers read these from shell.ts; they live in folders.ts.
export { colonOf, fileHint, flagValue, POWERSHELL_PATH, resolvePath, VARIABLE } from './folders.ts'

export type Shell = 'bash' | 'powershell'
// env: the `NAME=value` assignments the command's own prefix sets (`X=1 cmd`, `env X=1 cmd`, PowerShell `$env:X = 1`);
// present only when there are any.
// dirHoldsClaude (j441): false = `dir` holds no `claude` in any case, so G10 resolves no word naming none
// (claudefiles.ts claudeWords); absent = unknown, read as true.
export type Command = {
  argv: string[]
  stdin: boolean
  dir: string | null
  shell: Shell
  env?: string[]
  dirHoldsClaude?: boolean
  dirFileHint?: boolean // false excludes G10 file fragments and wildcards in dir
}
// fallbackDir: the session's folder, where a command whose folder cannot be read is judged (D-F1).
// lists: the words a `for` or `select` goes through, which are no command, and the folder they are read in.
export type Parsed = {
  commands: Command[]
  uncertain: boolean
  home?: string
  fallbackDir: string | null
  lists?: WordList[]
}
export type WordList = { words: string[]; dir: string | null }

// The engine's tools that run a shell command, with the shells each may use (D-F11: claude-code.d.ts
// BuiltinToolInputs; Monitor's `command` is a "Shell command or script", its shell not stated: read as both).
export const SHELL_TOOLS: readonly { tool: 'Bash' | 'PowerShell' | 'Monitor'; shells: readonly Shell[] }[] = [
  { tool: 'Bash', shells: ['bash'] },
  { tool: 'PowerShell', shells: ['powershell'] },
  { tool: 'Monitor', shells: ['bash', 'powershell'] },
]
// fails: whether a `cd` to `dir` fails, given the call's commands before it; absent = every `cd` works.
// skips: a `cd` that may not run (`test ... && cd x`), or runs in a shell of its own (a pipe, `&`), leaves the shell where
// it was once its chain is over.
export type Where = {
  cwd: string | null
  home?: string
  fails?: (dir: string, before: readonly Command[]) => boolean
  skips?: boolean
}

type Word = { v: string; subs: string[] }
type Tok = { t: 'w'; w: Word } | { t: 'op'; v: string }
// bash52 (j591): read Bash by bash 5.2's own rules for `${...}`, `$$` and heredocs (brackets.ts, heredocs.ts); false =
// the reading before them. Each misreads some shapes the other reads right: the guard judges both (judgeCommand).
// j667: bash52 'j667' = that reading plus the j667 rules (heredocs.ts, brackets.ts CodeWords, innerSubs); true = without
// them, as j591 left it, so each reading only adds refusals (command.ts judges all three).
// j668: bash52 'j668' = the j667 reading plus the j668 rules (heredocs.ts RR-M1 joins; an unclosed `$(`/`<(` read as
// a subshell's `(`; memoised `(` scans); 'j667' stays as j667 left it (command.ts judges all four).
type State = { uncertain: boolean; depth: number; bash52: boolean; j667: boolean; j668: boolean; lists: WordList[]; before: Command[]; fails?: Where['fails']; skips?: boolean }

const MAX_DEPTH = 8

export type Reading = boolean | 'j667' | 'j668'

export const parse = (text: string, shell: Shell, where: Where, bash52: Reading = false): Parsed => {
  const st: State = {
    uncertain: false,
    depth: 0,
    bash52: bash52 !== false,
    j667: bash52 === 'j667' || bash52 === 'j668',
    j668: bash52 === 'j668',
    lists: [],
    before: [],
    fails: where.fails,
    skips: where.skips,
  }
  const was = setCodeReading(st.j667)
  let commands: Command[]
  try {
    commands = run(text, shell, folderAt(where.cwd), where.home, false, st)
  } finally {
    setCodeReading(was)
  }
  const parsed: Parsed = { commands, uncertain: st.uncertain, home: where.home, fallbackDir: where.cwd }
  return st.lists.length > 0 ? { ...parsed, lists: st.lists } : parsed
}

// The command word as the rules compare it: basename, lower case, `.exe` dropped.
export const cmdName = (word: string): string =>
  word.replace(/^.*[\\/]/, '').toLowerCase().replace(/\.exe$/, '')

const run = (
  text: string,
  shell: Shell,
  cwd: Folder,
  home: string | undefined,
  stdin: boolean,
  st: State,
): Command[] => {
  if (st.depth >= MAX_DEPTH) {
    st.uncertain = true
    return []
  }
  st.depth++
  try {
    // j510: Git Bash drops every CR (ansic.ts); PowerShell ends a line at one
    const src = shell === 'bash' ? text.split('\r').join('') : text.replace(/\r\n?/g, '\n')
    const toks = shell === 'bash' ? tokenizeBash(stripHeredocs(src, st), st) : tokenizePs(src, st)
    return build(toks, shell, cwd, home, stdin, st)
  } finally {
    st.depth--
  }
}

// Reads a double-quoted string whose opening quote is before `i`; returns the index after its closing quote.
const readDouble = (
  s: string,
  i: number,
  shell: Shell,
  add: (x: string) => void,
  subs: string[],
  st: State,
): number => {
  const end = endOfDouble(s, i, shell, st.bash52)
  if (end < 0) {
    st.uncertain = true
    add(s.slice(i))
    return s.length
  }
  let j = i
  while (j < end) {
    const c = s[j]
    if (shell === 'bash' && c === '\\') {
      const n = s[j + 1]
      if (n !== '\n') add('$`"\\'.includes(n) ? n : c + n)
      j += 2
    } else if (shell === 'powershell' && (c === '`' || c === '"')) {
      add(s[j + 1])
      j += 2
    } else if (st.bash52 && shell === 'bash' && c === '$' && s[j + 1] === '$') {
      add('$$')
      j += 2
    } else if ((c === '$' && s[j + 1] === '(') || (shell === 'bash' && c === '`')) {
      const from = c === '`' ? j + 1 : j + 2
      const k = c === '`' ? endOfBacktick(s, from) : closeOf(s, from, '(', ')', shell, st.bash52)
      if (k < 0 || k >= end) {
        // only inside a `${...}` endOfDouble passed whole, where a `'` hides the close: plain text
        add(c)
        j++
      } else {
        subs.push(s.slice(from, k))
        add(s.slice(j, k + 1))
        j = k + 1
      }
    } else {
      add(c)
      j++
    }
  }
  return end + 1
}

// j667 bash52: the `$(...)` and backticks inside an unquoted `${...}` or `$((...))` (text `from` to `to`) run too
// (`echo ${x:-$(python)}`): collected into subs. Quotes as scan52 reads them there.
const innerSubs = (s: string, from: number, to: number, subs: string[], st: State): void => {
  let i = from
  while (i < to) {
    const c = s[i]
    let end = i + 1
    if (c === '\\' || (c === '$' && s[i + 1] === '$')) end = i + 2
    else if (c === "'") end = s.indexOf("'", i + 1) + 1
    else if (c === '$' && s[i + 1] === "'") end = endOfAnsiC(s, i + 2) + 1
    else if (c === '"') end = readDouble(s, i + 1, 'bash', () => {}, subs, st)
    else if (c === '`' || (c === '$' && s[i + 1] === '(' && s[i + 2] !== '(')) {
      const open = c === '`' ? i + 1 : i + 2
      const k = c === '`' ? endOfBacktick(s, open) : closeOf(s, open, '(', ')', 'bash', true)
      if (k >= 0 && k < to) subs.push(s.slice(open, k))
      end = k + 1
    }
    if (end <= i) return // never closes here: bash stops reading (the bracket around was read whole)
    i = end
  }
}

// ---- Bash tokens.

const ASSIGN_HEAD = /^[A-Za-z_][A-Za-z0-9_]*(\[[^\]]*\])?\+?=$/

const tokenizeBash = (s: string, st: State): Tok[] => {
  const toks: Tok[] = []
  let word: string | null = null
  let subs: string[] = []
  const add = (x: string) => {
    word = (word ?? '') + x
  }
  const end = () => {
    if (word !== null) toks.push({ t: 'w', w: { v: word, subs } })
    word = null
    subs = []
  }
  const op = (v: string) => {
    end()
    toks.push({ t: 'op', v })
  }
  const redirect = (v: string) => {
    if (word !== null && /^\d+$/.test(word)) word = null
    op(v)
  }
  // j668: `(` scans memoised (runs of unclosed `$(` / `$((` read in linear time); every other reading scans as before
  const closer = st.j668 ? parenCloser() : null
  // Text up to the bracket closing the one before `from` joins the word whole; -1 marks the parse uncertain.
  const bracketed = (at: number, from: number, open: string, close: string, sub: boolean): number => {
    const j = closer && open === '(' ? closer(s, from - 1) : closeOf(s, from, open, close, 'bash', st.bash52)
    if (j < 0 && sub && closer) {
      // j668: a `$(` or `<(` never closed: its `(` read as a subshell's, so the text after it is still read
      st.uncertain = true
      add(s.slice(at, from - 1))
      op('(')
      return from
    }
    if (j < 0) {
      st.uncertain = true
      add(s.slice(at))
      return s.length
    }
    if (sub) subs.push(s.slice(from, j))
    add(s.slice(at, j + 1))
    return j + 1
  }
  let i = 0
  while (i < s.length) {
    const c = s[i]
    const n = s[i + 1]
    if (c === ' ' || c === '\t') {
      end()
      i++
    } else if (c === '\n') {
      op(';')
      i++
    } else if (c === '\\') {
      if (n !== '\n') add(n ?? '\\')
      i += 2
    } else if (c === '#' && word === null) {
      const nl = s.indexOf('\n', i)
      i = nl < 0 ? s.length : nl
    } else if (c === "'") {
      const j = s.indexOf("'", i + 1)
      if (j < 0) st.uncertain = true
      add(s.slice(i + 1, j < 0 ? s.length : j))
      i = j < 0 ? s.length : j + 1
    } else if (c === '$' && n === "'") {
      const j = endOfAnsiC(s, i + 2)
      if (j < 0) st.uncertain = true
      add(ansiC(s.slice(i + 2, j < 0 ? s.length : j))) // j510: decoded as bash does
      i = j < 0 ? s.length : j + 1
    } else if (st.bash52 && c === '$' && n === '$') {
      add('$$') // the pid: `$${` is not `${`
      i += 2
    } else if (c === '"' || (c === '$' && n === '"')) {
      i = readDouble(s, i + (c === '"' ? 1 : 2), 'bash', add, subs, st) // `$"..."`: its text (ansic.ts)
    } else if (c === '$' && n === '(' && s[i + 2] === '(') {
      const j = closer ? closer(s, i + 2) : closeOf(s, i + 3, '(', ')', 'bash', st.bash52)
      if (st.j667 && (j < 0 || s[j + 1] !== ')')) {
        i = bracketed(i, i + 2, '(', ')', true) // j667: bash reads a `$((` that closes no `))` as `$( (`
      } else if (j < 0 || s[j + 1] !== ')') {
        st.uncertain = true
        add(s.slice(i))
        i = s.length
      } else {
        if (st.j667) innerSubs(s, i + 3, j, subs, st)
        add(s.slice(i, j + 2))
        i = j + 2
      }
    } else if (c === '$' && n === '(') {
      i = bracketed(i, i + 2, '(', ')', true)
    } else if (c === '$' && n === '{') {
      const at = i
      i = bracketed(i, i + 2, '{', '}', false)
      if (st.j667 && s[i - 1] === '}') innerSubs(s, at + 2, i - 1, subs, st)
    } else if (c === '`') {
      const j = endOfBacktick(s, i + 1)
      if (j < 0) {
        st.uncertain = true
        add(s.slice(i))
        i = s.length
      } else {
        subs.push(s.slice(i + 1, j))
        add(s.slice(i, j + 1))
        i = j + 1
      }
    } else if ((c === '<' || c === '>') && n === '(' && word === null) {
      i = bracketed(i, i + 2, '(', ')', true)
    } else if (c === '(' && word !== null && ASSIGN_HEAD.test(word)) {
      i = bracketed(i, i + 1, '(', ')', false)
    } else if (c === ';') {
      op(';')
      i += n === ';' ? 2 : 1
    } else if (c === '&') {
      if (n === '&') {
        op('&&')
        i += 2
      } else if (n === '>') {
        redirect('>')
        i += s[i + 2] === '>' ? 3 : 2
      } else {
        op('&')
        i++
      }
    } else if (c === '|') {
      op(n === '|' ? '||' : '|')
      i += n === '|' || n === '&' ? 2 : 1
    } else if (c === '(' || c === ')') {
      op(c)
      i++
    } else if (c === '<') {
      if (n === '<' && s[i + 2] === '<') {
        redirect('<<<')
        i += 3
      } else if (n === '<') {
        redirect('<<')
        i += s[i + 2] === '-' ? 3 : 2
      } else if (n === '&') {
        redirect('<&')
        i += 2
      } else {
        redirect('<')
        i += n === '>' ? 2 : 1
      }
    } else if (c === '>') {
      redirect(n === '&' ? '>&' : '>')
      i += n === '>' || n === '&' || n === '|' ? 2 : 1
    } else {
      add(c)
      i++
    }
  }
  end()
  return toks
}

// ---- PowerShell tokens.

const tokenizePs = (s: string, st: State): Tok[] => {
  const toks: Tok[] = []
  let word: string | null = null
  let subs: string[] = []
  const add = (x: string) => {
    word = (word ?? '') + x
  }
  const end = () => {
    if (word !== null) toks.push({ t: 'w', w: { v: word, subs } })
    word = null
    subs = []
  }
  const op = (v: string) => {
    end()
    toks.push({ t: 'op', v })
  }
  const lone = (v: string) => {
    end()
    toks.push({ t: 'w', w: { v, subs: [] } })
  }
  let i = 0
  while (i < s.length) {
    const c = s[i]
    const n = s[i + 1]
    if (c === ' ' || c === '\t') {
      end()
      i++
    } else if (c === '\n') {
      op(';')
      i++
    } else if (c === '`') {
      if (n !== '\n') add(n ?? '`')
      i += 2
    } else if (c === '<' && n === '#') {
      const j = s.indexOf('#>', i + 2)
      if (j < 0) st.uncertain = true
      i = j < 0 ? s.length : j + 2
    } else if (c === '#' && word === null) {
      const nl = s.indexOf('\n', i)
      i = nl < 0 ? s.length : nl
    } else if (c === '@' && (n === "'" || n === '"') && (word === null || /[=(,]$/.test(word)) && /^[ \t]*\n/.test(s.slice(i + 2))) {
      const open = s.indexOf('\n', i + 2)
      const close = s.indexOf('\n' + n + '@', open)
      if (close < 0) st.uncertain = true
      add(s.slice(open + 1, close < 0 ? s.length : close))
      i = close < 0 ? s.length : close + 3
    } else if (c === "'") {
      let j = i + 1
      let v = ''
      for (;;) {
        const k = s.indexOf("'", j)
        if (k < 0) {
          st.uncertain = true
          v += s.slice(j)
          j = s.length
          break
        }
        v += s.slice(j, k)
        j = k + 1
        if (s[j] !== "'") break
        v += "'"
        j++
      }
      add(v)
      i = j
    } else if (c === '"') {
      i = readDouble(s, i + 1, 'powershell', add, subs, st)
    } else if ((c === '$' || c === '@') && n === '(') {
      const j = closeOf(s, i + 2, '(', ')', 'powershell')
      if (j < 0) {
        st.uncertain = true
        add(s.slice(i))
        i = s.length
      } else {
        subs.push(s.slice(i + 2, j))
        add(s.slice(i, j + 1))
        i = j + 1
      }
    } else if (c === '$' && n === '{') {
      const j = s.indexOf('}', i + 2)
      add(s.slice(i, j < 0 ? s.length : j + 1))
      i = j < 0 ? s.length : j + 1
    } else if (c === '(' && (word !== null || toks.at(-1)?.t === 'w')) {
      // An argument's `( ... )`, as `$( ... )`: its commands run; the words after it stay with this command
      // (`Join-Path (Split-Path $p) 'python.exe'` runs no python).
      const j = closeOf(s, i + 1, '(', ')', 'powershell')
      if (j < 0) {
        st.uncertain = true
        add(s.slice(i))
        i = s.length
      } else {
        subs.push(s.slice(i + 1, j))
        add(s.slice(i, j + 1))
        i = j + 1
      }
    } else if (c === ';' || c === '(' || c === ')' || c === '{' || c === '}') {
      op(';')
      i++
    } else if (c === '|') {
      op(n === '|' ? '||' : '|')
      i += n === '|' ? 2 : 1
    } else if (c === '&' && n === '&') {
      op('&&')
      i += 2
    } else if (c === ',') {
      lone(',')
      i++
    } else if (c === '>') {
      if (word !== null && /^(\d+|\*)$/.test(word)) word = null
      op('>')
      i += n === '>' ? 2 : 1
      if (s[i] === '&') {
        let j = i + 1
        while (/\d/.test(s[j] ?? '')) j++
        lone(s.slice(i, j))
        i = j
      }
    } else if (c === '<') {
      // PowerShell has no input redirection: `<` is a parse error, so nothing in the call runs.
      st.uncertain = true
      op('<')
      i++
    } else {
      add(c)
      i++
    }
  }
  end()
  return toks
}

// ---- Commands from tokens.

const REDIRECTS = new Set(['<', '<<', '<<<', '>', '<&', '>&'])
const CHAIN_ENDS = new Set([';', '||', '&', ')'])
const GOES_ON = new Set(['&&', '||', '|']) // a newline after one of these ends nothing
// Commands whose failure is an answer, not a mishap: what follows with `&&` is often skipped.
const ASKS = new Set(['test', '[', '[[', 'false', 'grep', 'rg', 'diff', 'cmp', 'which', 'pgrep'])

const build = (
  toks: Tok[],
  shell: Shell,
  cwd: Folder,
  home: string | undefined,
  stdinIn: boolean,
  st: State,
): Command[] => {
  const out: Command[] = []
  let dir = cwd
  const scopes: { dir: Folder; stays: Folder | null; errexit: boolean; listDir: Folder }[] = []
  const pushed: Folder[] = []
  let words: Word[] = []
  let pipedIn = stdinIn
  let redirectedIn = false
  let target: string | null = null
  let targetSubs: string[] = [] // j509 FR-I1: a redirect word's substitutions run too (a heredoc mark: its body's)
  let stays: Folder | null = null // after `cd gone &&`: where the shell is once that chain, which does not run, is over
  let orElse: { dir: Folder; braces: boolean } | null = null // after `cd gone ||`: an `exit` there means the `cd` worked
  let errexit = false // `set -e`: a failed `cd` that no operator follows ends the call
  let last = '' // the operator before the words being read
  let joiner = '' // the operator before this command
  let maySkip = false // whether this command runs hangs on an answer (ASKS) before it in its chain
  let ran = '' // the command read last; '' after a keyword (`if test ...`: its `then` is the shell's matter)
  let listDir = dir // where its list of commands began: `list &` runs in a shell of its own

  const finish = (after = '') => {
    const ws = words
    const subs = [...ws.flatMap(w => w.subs), ...targetSubs]
    const stdin = pipedIn || redirectedIn
    words = []
    targetSubs = []
    redirectedIn = false
    target = null
    for (const body of subs) out.push(...run(body, shell, dir, home, false, st))
    const env: string[] = []
    if (orElse && ws[0]?.v === '{') orElse.braces = true
    if (ws[0]?.v === '{') {
      listDir = dir
      maySkip = false // the group is skipped or run whole
    }
    ran = ''
    if (['}', 'fi', 'else', 'elif'].includes(ws[0]?.v)) orElse = null
    const argv = normalize(
      ws.map(w => w.v),
      shell,
      env,
    )
    if (argv.length === 0) {
      const loop = shell === 'bash' ? ws.findIndex(w => w.v === 'for' || w.v === 'select') : -1
      if (loop >= 0 && ws[loop + 2]?.v === 'in') st.lists.push({ words: ws.slice(loop + 3).map(w => w.v), dir: dir.path })
      return
    }
    const at = { dir: dir.path, dirHoldsClaude: dir.claude, dirFileHint: dir.fileHint }
    const command: Command = env.length > 0 ? { argv, stdin, ...at, shell, env } : { argv, stdin, ...at, shell }
    out.push(command)
    const name = cmdName(argv[0])
    if (orElse && (name === 'exit' || name === 'return')) dir = orElse.dir
    if (!orElse?.braces || name === 'exit' || name === 'return') orElse = null
    if (CD[shell].has(name)) {
      const next = changeDir(name, argv, shell, dir, home, pushed)
      const inPipe = st.skips === true && shell === 'bash' && ws[0].v !== '{' && (after === '|' || joiner === '|')
      const isSkipped = st.skips === true && maySkip
      if (next.path === null || next.path === dir.path || !(inPipe || isSkipped || st.fails?.(next.path, st.before))) dir = next
      else if (inPipe) {
        if (name === 'pushd') pushed.pop()
      } else if (isSkipped && !st.fails?.(next.path, st.before)) {
        stays ??= dir
        dir = next
      } else {
        if (name === 'pushd' || name === 'push-location') pushed.pop()
        const turned = shell === 'bash' && ws.slice(0, 2).some(w => w.v === '!') // `! cd gone` succeeds
        const tested = turned || ws[0].v === 'if' || ws[0].v === 'while' || ws[0].v === 'until'
        if (after === '||' && !turned) orElse = { dir: next, braces: false }
        else if (turned && ws[0].v === 'if' && after === ';') orElse = { dir: next, braces: true }
        else if (errexit && !tested && (after === ';' || after === ')' || after === '')) dir = next
        else if (after === '&&' && !turned) {
          stays ??= dir
          dir = next
        }
      }
    }
    // A prefix's assignments reach what the command starts (`X=1 bash -c "..."`).
    else for (const child of nested(name, argv, shell, dir, home, stdin, st))
      out.push(env.length > 0 ? { ...child, env: [...env, ...(child.env ?? [])] } : child)
    if (name === 'set' && shell === 'bash')
      for (const [k, word] of argv.entries())
        if (word === 'errexit') errexit = argv[k - 1][0] === '-'
        else if (/^[-+][a-zA-Z]*e/.test(word)) errexit = word[0] === '-'
    st.before.push(command)
    if (ws[0].v !== 'if' && ws[0].v !== 'elif' && ws[0].v !== 'while' && ws[0].v !== 'until')
      ran = ws.at(-1)?.v === ']]' ? '[[' : name
  }

  for (const tok of toks) {
    if (tok.t === 'w') {
      last = ''
      if (target === null) words.push(tok.w)
      else {
        if (target === '<' || target === '<<' || target === '<<<') redirectedIn = true
        targetSubs.push(...tok.w.subs)
        target = null
      }
      continue
    }
    if (REDIRECTS.has(tok.v)) {
      target = tok.v
      continue
    }
    if (tok.v === ';' && words.length === 0 && target === null && GOES_ON.has(last)) continue
    finish(tok.v)
    if (tok.v === '&&') maySkip ||= ASKS.has(ran)
    else if (tok.v !== '|') maySkip = false
    last = joiner = tok.v
    if (stays && CHAIN_ENDS.has(tok.v)) {
      if (tok.v === '||') orElse = { dir, braces: false }
      dir = stays
      stays = null
    }
    if (tok.v === '&' && shell === 'bash' && st.skips) dir = listDir
    const outer = listDir
    if (tok.v !== '&&' && tok.v !== '||' && tok.v !== '|') listDir = dir
    pipedIn = tok.v === '|'
    if (shell !== 'bash') continue
    if (tok.v === '(') {
      scopes.push({ dir, stays, errexit, listDir: outer })
      stays = null
    } else if (tok.v === ')' && scopes.length > 0) ({ dir, stays, errexit, listDir } = scopes.pop() ?? { dir: UNKNOWN, stays: null, errexit, listDir })
  }
  finish()
  return out
}


// ---- Words before the command word that are not the command: keywords, assignments, launch prefixes.

const BASH_KEYWORDS = new Set(['if', 'then', 'else', 'elif', 'fi', 'do', 'done', 'while', 'until', '!', '{', '}'])
const BASH_DROP = new Set(['for', 'select', 'case', 'esac', 'function'])
const PS_KEYWORDS = new Set(['if', 'elseif', 'else', 'foreach', 'for', 'while', 'do', 'until', 'switch', 'try', 'catch', 'finally'])
const ASSIGN = /^[A-Za-z_][A-Za-z0-9_]*(\[[^\]]*\])?\+?=/

// Index of the first word past a prefix's own options; `values` names the options that take the next word.
const pastOptions = (a: string[], values: RegExp): number => {
  let i = 1
  while (i < a.length && a[i].startsWith('-')) i += values.test(a[i]) ? 2 : 1
  return i
}

// `<runner> run [options] <command>`: the options that take the next word, by runner.
const RUNNERS: Record<string, RegExp> = {
  uv: /^(-[pCfP]|--(with|with-editable|with-requirements|python|env-file|extra|no-extra|group|no-group|only-group|package|directory|project|index|default-index|index-url|extra-index-url|find-links|config-file|config-setting|cache-dir|color|resolution|prerelease|exclude-newer|index-strategy|keyring-provider|link-mode|python-preference|refresh-package|reinstall-package|upgrade-package|no-binary-package|no-build-package|allow-insecure-host))$/,
  poetry: /^(-[CP]|--(directory|project))$/,
  pipenv: /^$/,
  pdm: /^(-p|--(project|venv))$/,
  hatch: /^(-e|--env|--data-dir|--cache-dir|--config)$/,
  rye: /^--pyproject$/,
  conda: /^(-[np]|--(name|prefix|cwd))$/,
  mamba: /^(-[np]|--(name|prefix|cwd))$/,
  micromamba: /^(-[np]|--(name|prefix|cwd))$/,
}
const SUDO_VALUES = /^(-[ugChpDrtUT]|--(user|group|close-from|host|prompt|chdir|role|type|other-user|command-timeout))$/

// The words a launch prefix runs, or null when `a` starts with none. Assignments it skips go to `env`.
const launcher = (a: string[], env: string[]): string[] | null => {
  const name = cmdName(a[0])
  if (name === 'sudo' || name === 'doas') {
    const rest = a.slice(pastOptions(a, SUDO_VALUES))
    let i = 0
    while (i < rest.length && ASSIGN.test(rest[i])) env.push(rest[i++])
    return rest.slice(i)
  }
  const values = Object.hasOwn(RUNNERS, name) ? RUNNERS[name] : undefined
  if (values === undefined) return null
  const run = pastOptions(a, values) // M5: the runner's own options may come before `run` (`uv --directory x run python`)
  if (a[run] !== 'run') return null
  return a.slice(run).slice(pastOptions(a.slice(run), values))
}

// `env` collects the assignments dropped on the way (Command.env).
const normalize = (argv: string[], shell: Shell, env: string[] = []): string[] => {
  // PowerShell's stop-parsing `--%` hands the rest of the line to the program as it stands: drop the marker so the
  // rules see the arguments (Fable review C2).
  let a = shell === 'powershell' ? argv.filter(word => word !== '--%') : argv.slice()
  while (a.length > 0) {
    const first = a[0]
    const launched = launcher(a, env) // D-F6: sudo and the Python runners, real programs in either shell
    if (launched !== null) {
      a = launched
      continue
    }
    if (shell === 'powershell') {
      if (first === '&' || first === '.') a = a.slice(1)
      else if (/^\$[\w:]+$/.test(first) && /^[-+*/%]?=$/.test(a[1] ?? '')) {
        if (/^\$env:/i.test(first) && a[1] === '=') env.push(`${first.slice(5)}=${a[2] ?? ''}`)
        a = a.slice(2)
      }
      else if (PS_KEYWORDS.has(first.toLowerCase())) a = a.slice(1)
      else return a
      continue
    }
    const name = cmdName(first)
    if (ASSIGN.test(first)) {
      env.push(first)
      a = a.slice(1)
    } else if (BASH_KEYWORDS.has(first)) a = a.slice(1)
    else if (BASH_DROP.has(first)) return []
    else if (name === 'env') {
      let i = 1
      while (i < a.length && (a[i].startsWith('-') || ASSIGN.test(a[i]))) {
        if (ASSIGN.test(a[i])) env.push(a[i])
        i += a[i] === '-u' ? 2 : 1
      }
      a = a.slice(i)
    } else if (name === 'command') {
      if (a[1] === '-v' || a[1] === '-V') return []
      a = a.slice(a[1] === '-p' ? 2 : 1)
    } else if (name === 'exec') a = a.slice(pastOptions(a, /^-a$/))
    else if (name === 'time' || name === 'nohup' || name === 'winpty' || name === 'stdbuf') a = a.slice(pastOptions(a, /^$/))
    else if (name === 'timeout') a = a.slice(pastOptions(a, /^-[sk]$/) + 1)
    else if (name === 'nice') a = a.slice(pastOptions(a, /^-n$/))
    else if (name === 'xargs') a = a.slice(pastOptions(a, /^-[adEILnPs]$/))
    else return a
  }
  return a
}

// ---- Commands that run another command line: shells, launchers, Invoke-Expression, Start-Process.

const PS_OPTION_VALUES =
  /^-(executionpolicy|ex|ep|windowstyle|w|version|v|inputformat|outputformat|of|configurationname|psconsolefile|workingdirectory|wd)$/i
const PS_COMMAND = /^-c(o(m(m(a(n(d)?)?)?)?)?)?$/i
const PS_ENCODED = /^-e(c|n(c(o(d(e(d(c(o(m(m(a(n(d)?)?)?)?)?)?)?)?)?)?)?)?)?$/i
const START_VALUES = new Set([
  '-filepath', '-argumentlist', '-args', '-workingdirectory', '-credential', '-verb', '-windowstyle',
  '-redirectstandardinput', '-redirectstandardoutput', '-redirectstandarderror', '-environment',
])
const START_SWITCHES = new Set(['-wait', '-passthru', '-nonewwindow', '-usenewenvironment', '-loaduserprofile'])
const isStartParam = (a: string) => START_VALUES.has(a.toLowerCase()) || START_SWITCHES.has(a.toLowerCase())

const nested = (
  name: string,
  argv: string[],
  shell: Shell,
  dir: Folder,
  home: string | undefined,
  stdin: boolean,
  st: State,
): Command[] => {
  if (['bash', 'sh', 'zsh', 'dash', 'ksh'].includes(name)) {
    const k = argv.findIndex((a, i) => i > 0 && /^-[a-zA-Z]*c[a-zA-Z]*$/.test(a))
    return k > 0 && k + 1 < argv.length ? run(argv[k + 1], 'bash', dir, home, stdin, st) : []
  }
  if (name === 'cmd') {
    // cmd has no backslash escape: doubled, the Bash reading keeps each one (`C:\*.py`, D-F9).
    const k = argv.findIndex((a, i) => i > 0 && /^\/\/?[ck]$/i.test(a))
    return k > 0 ? run(argv.slice(k + 1).join(' ').replace(/\\/g, '\\\\'), 'bash', dir, home, stdin, st) : []
  }
  if (name === 'eval' && shell === 'bash') return run(argv.slice(1).join(' '), 'bash', dir, home, stdin, st) // D-F6
  if (name === 'powershell' || name === 'pwsh') {
    for (let i = 1; i < argv.length; i++) {
      const a = argv[i]
      if (PS_COMMAND.test(a)) return run(argv.slice(i + 1).join(' '), 'powershell', dir, home, stdin, st)
      if (PS_ENCODED.test(a)) return run(decodeUtf16(argv[i + 1] ?? '', st), 'powershell', dir, home, stdin, st)
      if (/^-(file|f)$/i.test(a)) return []
      if (PS_OPTION_VALUES.test(a)) i++
      else if (!a.startsWith('-')) return run(argv.slice(i).join(' '), 'powershell', dir, home, stdin, st)
    }
    return []
  }
  if (shell !== 'powershell') return []
  if (name === 'invoke-expression' || name === 'iex') {
    const body = argv.slice(1).filter(a => !/^-command$/i.test(a))
    return body.length > 0 ? run(body.join(' '), 'powershell', dir, home, false, st) : []
  }
  if (name === 'start-process' || name === 'saps' || name === 'start') {
    let file: string | null = null
    const args: string[] = []
    let workDir = dir
    let redirected = false
    for (let i = 1; i < argv.length; i++) {
      const a = argv[i]
      const lower = a.toLowerCase()
      if (a === ',' || START_SWITCHES.has(lower)) continue
      if (lower === '-argumentlist' || lower === '-args') {
        while (i + 1 < argv.length && !isStartParam(argv[i + 1])) {
          i++
          if (argv[i] !== ',') args.push(...argv[i].split(/\s+/).filter(Boolean))
        }
      } else if (START_VALUES.has(lower)) {
        const value = argv[++i] ?? ''
        if (lower === '-filepath') file = value
        if (lower === '-workingdirectory') workDir = stepPath(dir, value, home)
        if (lower === '-redirectstandardinput') redirected = true
      } else if (file === null) file = a
      else args.push(...a.split(/\s+/).filter(Boolean))
    }
    const at = { dir: workDir.path, dirHoldsClaude: workDir.claude, dirFileHint: workDir.fileHint }
    return file === null ? [] : [{ argv: [file, ...args], stdin: redirected, ...at, shell }]
  }
  return []
}

const decodeUtf16 = (b64: string, st: State): string => {
  try {
    const bytes = Uint8Array.from(atob(b64), ch => ch.charCodeAt(0))
    return new TextDecoder('utf-16le').decode(bytes)
  } catch {
    st.uncertain = true
    return ''
  }
}
