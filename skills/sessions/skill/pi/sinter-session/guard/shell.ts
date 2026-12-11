// The guard's shell parser (design §4.1): splits a Bash or PowerShell command line into the simple commands it
// runs, each with its words, whether its stdin is redirected, and the directory it runs in. Pure, no `$`.
// Anything it cannot read for certain (an unbalanced quote or bracket, an unterminated heredoc) sets
// `uncertain`; the guard still judges the commands read (D-F8: Bash runs the lines before a parse error, and a
// command whose heredoc never closes). Text a quote or heredoc swallowed is never read as commands.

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
}
// fallbackDir: the session's folder, where a command whose folder cannot be read is judged (D-F1).
export type Parsed = { commands: Command[]; uncertain: boolean; home?: string; fallbackDir: string | null }

// The engine's tools that run a shell command, with the shells each may use (D-F11: claude-code.d.ts
// BuiltinToolInputs; Monitor's `command` is a "Shell command or script", its shell not stated: read as both).
export const SHELL_TOOLS: readonly { tool: 'Bash' | 'PowerShell' | 'Monitor'; shells: readonly Shell[] }[] = [
  { tool: 'Bash', shells: ['bash'] },
  { tool: 'PowerShell', shells: ['powershell'] },
  { tool: 'Monitor', shells: ['bash', 'powershell'] },
]
export type Where = { cwd: string | null; home?: string }

type Word = { v: string; subs: string[] }
type Tok = { t: 'w'; w: Word } | { t: 'op'; v: string }
type State = { uncertain: boolean; depth: number }

const MAX_DEPTH = 8
// What a stripped heredoc leaves behind: `<<` and a target no later pass reads as a heredoc again.
const HEREDOC_MARK = '<< \u0001'

export const parse = (text: string, shell: Shell, where: Where): Parsed => {
  const st: State = { uncertain: false, depth: 0 }
  const commands = run(text, shell, folderAt(where.cwd), where.home, false, st)
  return { commands, uncertain: st.uncertain, home: where.home, fallbackDir: where.cwd }
}

// The command word as the rules compare it: basename, lower case, `.exe` dropped.
export const cmdName = (word: string): string =>
  word.replace(/^.*[\\/]/, '').toLowerCase().replace(/\.exe$/, '')

// An absolute path, or null when it cannot be known here. Windows: forward slashes, upper-case drive, MSYS
// `/c/...` read as a drive. POSIX (`posix`, else a base starting with `/`): `/` rooted, `\` an ordinary character.
// A home or drive variable, typed whole: G5 reads it as that folder; a cd to a home one moves home.
// $X, ${X}, $env:X, ${env:X}, %X%: guard_windows.py HOME_OR_DRIVE_VARIABLE
export const VARIABLE = /^(\$\{?(env:)?(HOME|USERPROFILE|HOMEDRIVE|SYSTEMDRIVE)\}?|%(USERPROFILE|HOMEDRIVE|SYSTEMDRIVE)%)$/i

// Every prefix of -Path, -PSPath, -LiteralPath; ambiguous -p, -l count too: over-refusing is safe (j439 R1).
export const POWERSHELL_PATH = /^-(p(a(t(h)?)?)?|ps(p(a(t(h)?)?)?)?|l(i(t(e(r(a(l(p(a(t(h)?)?)?)?)?)?)?)?)?)?|lp)$/i
// `-Name:value` -> [`-Name`, value]; no colon -> [arg, ''].
export const colonOf = (arg: string): [string, string] => {
  const at = arg.indexOf(':')
  return at < 0 ? [arg, ''] : [arg.slice(0, at), arg.slice(at + 1).trim()]
}
// [value, index past it] of the flag at args[at]: after its colon, else the next word unless that word is a flag
// (then none: j439 N1).
export const flagValue = (args: string[], at: number): [string | null, number] => {
  const value = colonOf(args[at])[1]
  if (value !== '') return [value, at + 1]
  const next = args[at + 1]
  return next !== undefined && !next.startsWith('-') ? [next, at + 2] : [null, at + 1]
}

export const resolvePath = (
  base: string | null,
  path: string,
  home?: string,
  posix = base?.startsWith('/') ?? false,
): string | null => {
  if (/[$`*?]/.test(path)) return null
  if (posix) {
    let p = path
    if (p === '~' || p.startsWith('~/')) {
      if (!home) return null
      p = home + p.slice(1)
    }
    if (!p.startsWith('/')) {
      if (base === null) return null
      p = `${base}/${p}`
    }
    const out: string[] = []
    for (const part of p.split('/')) {
      if (part === '' || part === '.') continue
      if (part === '..') out.pop()
      else out.push(part)
    }
    return '/' + out.join('/')
  }
  let p = path.replace(/\\/g, '/')
  if (p === '~' || p.startsWith('~/')) {
    if (!home) return null
    p = home.replace(/\\/g, '/') + p.slice(1)
  }
  p = p.replace(/^\/cygdrive\/([a-zA-Z])(?=\/|$)/, '$1:').replace(/^\/([a-zA-Z])(?=\/|$)/, '$1:')
  let parts: string[]
  if (/^[a-zA-Z]:/.test(p)) parts = [p[0].toUpperCase() + ':', ...p.slice(2).split('/')]
  else if (p.startsWith('/')) return null
  else if (base === null) return null
  else parts = [...base.split('/'), ...p.split('/')]
  const out: string[] = []
  for (const part of parts) {
    if (part === '' || part === '.') continue
    if (part === '..') {
      if (out.length > 1) out.pop()
      continue
    }
    out.push(part)
  }
  return out.length === 1 ? out[0] + '/' : out.join('/')
}

// j441: the folder a command runs in, with facts carried beside it so a long walk of cds stays linear: no step reads
// the whole folder again (a long one is built by joins, which an engine may keep unflattened until read).
// claude: the path may hold `claude` (any case; false = it does not), set from each cd's word (G10, claudefiles.ts).
// segments: the path is resolvePath's own output (`resolvePath(x, '.') === x`) with this many segments (posix `/`: 0;
// Windows `X/`: 1), so a relative cd extends it; -1: not known so, the next cd resolves whole. posix: starts with `/`.
type Folder = { path: string | null; claude: boolean; segments: number; posix: boolean }
const CLAUDE = /claude/i
const holdsClaude = (text: string | undefined): boolean => text !== undefined && CLAUDE.test(text)
const UNKNOWN: Folder = { path: null, claude: false, segments: -1, posix: false } // a relative word resolves to null
// A path read whole, O(its length): the session's folder, home, a result no longer than its cd word, a first cd.
const folderAt = (path: string | null, claude = holdsClaude(path ?? undefined)): Folder => {
  if (path === null) return UNKNOWN
  const posix = path.startsWith('/')
  let segments = -1
  if (path !== '' && resolvePath(path, '.') === path) {
    if (posix) segments = path === '/' ? 0 : path.split('/').length - 1
    else segments = path.endsWith('/') ? 1 : path.split('/').length
  }
  return { path, claude, segments, posix }
}

// resolvePath(from.path, path, home) as a Folder; O(path) for a relative path from a formed folder: its segments kept,
// the cd's own walked and appended, a `..` past them cut at the folder's last slash (that one reads the folder).
const stepPath = (from: Folder, path: string, home?: string): Folder => {
  const base = from.path
  const { posix } = from
  const alone = resolvePath(null, path, home, posix)
  if (alone !== null || base === null) return folderAt(alone) // no base read: the result holds only path and home
  const p = posix ? path : path.replace(/\\/g, '/')
  if (/[$`*?]/.test(path) || (!posix && p.startsWith('/'))) return UNKNOWN // resolvePath's null
  if (from.segments < 0 || p === '~' || p.startsWith('~/')) {
    const whole = resolvePath(base, path, home, posix)
    return folderAt(whole, from.claude || holdsClaude(path) || holdsClaude(home))
  }
  let kept = posix && from.segments === 0 ? '' : !posix && from.segments === 1 ? base.slice(0, -1) : base
  let keptSegments = from.segments
  const added: string[] = []
  for (const part of p.split('/')) {
    if (part === '' || part === '.') continue
    if (part !== '..') added.push(part)
    else if (added.length > 0) added.pop()
    else if (keptSegments > (posix ? 0 : 1)) { // Windows keeps its first segment (the drive)
      kept = kept.slice(0, kept.lastIndexOf('/'))
      keptSegments--
    }
  }
  const segments = keptSegments + added.length
  const joined = added.length > 0 ? `${kept}/${added.join('/')}` : kept
  const result = posix ? (segments === 0 ? '/' : joined) : segments === 1 ? `${joined}/` : joined
  return { path: result, claude: from.claude || holdsClaude(path), segments, posix }
}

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
    const src = text.replace(/\r\n?/g, '\n')
    const toks = shell === 'bash' ? tokenizeBash(stripHeredocs(src, st), st) : tokenizePs(src, st)
    return build(toks, shell, cwd, home, stdin, st)
  } finally {
    st.depth--
  }
}

// ---- Bash heredocs: bodies out first, over the whole text, so no later pass reads them (design §4.1 step 1).

const HEREDOC = /<<(-?)[ \t]*(?:'([^'\n]*)'|"([^"\n]*)"|\\?([^\s;&|<>()'"\\\u0001]+))/g // unquoted word: what bash reads as one (`END-MSG`, D-F8), never HEREDOC_MARK

type HeredocOp = { start: number; end: number; strip: boolean; word: string }

const heredocOps = (line: string): HeredocOp[] => {
  // `<<` is text inside single quotes, inside double quotes (M6: `python -c "print(1<<20)"`) and inside `((...))`
  // or `$((...))` (a shift). Inside `$(...)` it counts again, whatever quotes surround the `$(`: a substitution
  // opens a fresh quote state (`"$(cat <<EOF`). An arithmetic `((` that never closes on the line is a subshell or
  // text (M7), not a skip.
  const quoted: boolean[] = []
  let single = false
  let double = false
  const subs: { savedDouble: boolean; depth: number }[] = [] // open `$(`
  const opens: { start: number; depth: number }[] = [] // open `((` / `$((`
  const shifts: [number, number][] = [] // closed arithmetic spans
  for (let i = 0; i < line.length; i++) {
    quoted[i] = single || double
    const c = line[i]
    const arithmetic = opens.length > 0 ? opens[opens.length - 1] : undefined
    if (c === '\\' && !single) {
      quoted[i + 1] = single || double
      i++
    } else if (single) {
      if (c === "'") single = false
    } else if (c === '$' && line[i + 1] === '(' && line[i + 2] === '(') {
      opens.push({ start: i, depth: 0 })
      i += 2
    } else if (c === '(' && line[i + 1] === '(' && !double && !arithmetic) {
      opens.push({ start: i, depth: 0 })
      i++
    } else if (arithmetic && !double && c === '(') arithmetic.depth++
    else if (arithmetic && !double && c === ')') {
      if (arithmetic.depth > 0) arithmetic.depth--
      else if (line[i + 1] === ')') {
        shifts.push([arithmetic.start, i + 1])
        opens.pop()
        i++
      }
    } else if (c === '$' && line[i + 1] === '(') {
      subs.push({ savedDouble: double, depth: 0 })
      double = false
      i++
    } else if (subs.length > 0 && !double && c === '(') subs[subs.length - 1].depth++
    else if (subs.length > 0 && !double && c === ')') {
      const top = subs[subs.length - 1]
      if (top.depth > 0) top.depth--
      else double = subs.pop()!.savedDouble
    } else if (c === "'" && !double) single = true
    else if (c === '"') double = !double
  }
  for (const [from, to] of shifts) for (let i = from; i <= to; i++) quoted[i] = true
  const found: HeredocOp[] = []
  for (const m of line.matchAll(HEREDOC)) {
    const at = m.index ?? 0
    if (quoted[at] || line[at - 1] === '<' || line[at + 2] === '<') continue
    found.push({ start: at, end: at + m[0].length, strip: m[1] === '-', word: m[2] ?? m[3] ?? m[4] ?? '' })
  }
  return found
}

const stripHeredocs = (text: string, st: State): string => {
  const lines = text.split('\n')
  const out: string[] = []
  let i = 0
  while (i < lines.length) {
    const line = lines[i++]
    const ops = heredocOps(line)
    if (ops.length === 0) {
      out.push(line)
      continue
    }
    let kept = ''
    let from = 0
    for (const op of ops) {
      kept += line.slice(from, op.start) + HEREDOC_MARK
      from = op.end
    }
    out.push(kept + line.slice(from))
    for (const op of ops) {
      let closed = false
      while (i < lines.length) {
        const body = lines[i++]
        if ((op.strip ? body.replace(/^\t+/, '') : body).replace(/[ \t]+$/, '') === op.word) {
          closed = true
          break
        }
      }
      if (!closed) st.uncertain = true
    }
  }
  return out.join('\n')
}

// ---- Bracket matching shared by both shells: index of the bracket that closes the one before `i`, or -1.

const closeOf = (s: string, i: number, open: string, close: string, shell: Shell): number => {
  let depth = 1
  while (i < s.length) {
    const c = s[i]
    if ((shell === 'bash' && c === '\\') || (shell === 'powershell' && c === '`')) {
      i += 2
      continue
    }
    if (c === "'") {
      const j = s.indexOf("'", i + 1)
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
const endOfDouble = (s: string, i: number, shell: Shell): number => {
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

const endOfBacktick = (s: string, i: number): number => {
  while (i < s.length) {
    if (s[i] === '\\') i += 2
    else if (s[i] === '`') return i
    else i++
  }
  return -1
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
  const end = endOfDouble(s, i, shell)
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
    } else if (c === '$' && s[j + 1] === '(') {
      const k = closeOf(s, j + 2, '(', ')', shell)
      subs.push(s.slice(j + 2, k))
      add(s.slice(j, k + 1))
      j = k + 1
    } else if (shell === 'bash' && c === '`') {
      const k = endOfBacktick(s, j + 1)
      subs.push(s.slice(j + 1, k))
      add(s.slice(j, k + 1))
      j = k + 1
    } else {
      add(c)
      j++
    }
  }
  return end + 1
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
  // Text up to the bracket closing the one before `from` joins the word whole; -1 marks the parse uncertain.
  const bracketed = (at: number, from: number, open: string, close: string, sub: boolean): number => {
    const j = closeOf(s, from, open, close, 'bash')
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
      let j = i + 2
      while (j < s.length && s[j] !== "'") j += s[j] === '\\' ? 2 : 1
      if (j >= s.length) st.uncertain = true
      add(s.slice(i + 2, j).replace(/\\(.)/g, '$1'))
      i = j + 1
    } else if (c === '"') {
      i = readDouble(s, i + 1, 'bash', add, subs, st)
    } else if (c === '$' && n === '(' && s[i + 2] === '(') {
      const j = closeOf(s, i + 3, '(', ')', 'bash')
      if (j < 0 || s[j + 1] !== ')') {
        st.uncertain = true
        add(s.slice(i))
        i = s.length
      } else {
        add(s.slice(i, j + 2))
        i = j + 2
      }
    } else if (c === '$' && n === '(') {
      i = bracketed(i, i + 2, '(', ')', true)
    } else if (c === '$' && n === '{') {
      i = bracketed(i, i + 2, '{', '}', false)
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
  const scopes: Folder[] = []
  const pushed: Folder[] = []
  let words: Word[] = []
  let pipedIn = stdinIn
  let redirectedIn = false
  let target: string | null = null

  const finish = () => {
    const ws = words
    const stdin = pipedIn || redirectedIn
    words = []
    redirectedIn = false
    target = null
    for (const w of ws) for (const body of w.subs) out.push(...run(body, shell, dir, home, false, st))
    const env: string[] = []
    const argv = normalize(
      ws.map(w => w.v),
      shell,
      env,
    )
    if (argv.length === 0) return
    const at = { dir: dir.path, dirHoldsClaude: dir.claude }
    out.push(env.length > 0 ? { argv, stdin, ...at, shell, env } : { argv, stdin, ...at, shell })
    const name = cmdName(argv[0])
    if (CD[shell].has(name)) dir = changeDir(name, argv, shell, dir, home, pushed)
    // A prefix's assignments reach what the command starts (`X=1 bash -c "..."`).
    else for (const child of nested(name, argv, shell, dir, home, stdin, st))
      out.push(env.length > 0 ? { ...child, env: [...env, ...(child.env ?? [])] } : child)
  }

  for (const tok of toks) {
    if (tok.t === 'w') {
      if (target === null) words.push(tok.w)
      else {
        if (target === '<' || target === '<<' || target === '<<<') redirectedIn = true
        target = null
      }
      continue
    }
    if (REDIRECTS.has(tok.v)) {
      target = tok.v
      continue
    }
    finish()
    pipedIn = tok.v === '|'
    if (tok.v === '(' && shell === 'bash') scopes.push(dir)
    else if (tok.v === ')' && shell === 'bash' && scopes.length > 0) dir = scopes.pop() ?? UNKNOWN
  }
  finish()
  return out
}

const CD: Record<Shell, Set<string>> = {
  bash: new Set(['cd', 'pushd', 'popd']),
  powershell: new Set(['cd', 'chdir', 'sl', 'set-location', 'pushd', 'push-location', 'popd', 'pop-location']),
}

const changeDir = (
  name: string,
  argv: string[],
  shell: Shell,
  dir: Folder,
  home: string | undefined,
  pushed: Folder[],
): Folder => {
  if (name === 'popd' || name === 'pop-location') return pushed.pop() ?? UNKNOWN
  const args: string[] = []
  for (let i = 1; i < argv.length; i++) {
    const a = argv[i]
    if (shell === 'powershell' && /^-pas(s(t(h(r(u)?)?)?)?)?$/i.test(a)) continue // -PassThru, any prefix past -pa
    if (shell === 'powershell' && a.startsWith('-') && POWERSHELL_PATH.test(colonOf(a)[0])) {
      const [value, next] = flagValue(argv, i) // `-Path:X` too (j439 R1)
      if (value !== null) args.push(value)
      i = next - 1
      continue
    }
    if (shell === 'powershell' && /^-stackname$/i.test(a)) i++
    else if (shell === 'bash' && /^(-[LPe@]+|--)$/.test(a)) continue
    // cmd's `cd /d X` (a cmd /c program is read as Bash): /d switches drive too, never the target (j396 M5)
    else if (shell === 'bash' && /^\/d$/i.test(a) && i + 1 < argv.length) continue
    else args.push(a)
  }
  if (name === 'pushd' || name === 'push-location') pushed.push(dir)
  if (args.length === 0) {
    if (shell === 'powershell') return dir
    if (name === 'pushd' || !home) return UNKNOWN
    return folderAt(resolvePath(null, home, undefined, home.startsWith('/')))
  }
  const variable = args[0].replace(/\\/g, '/').replace(/\/+$/, '')
  if (VARIABLE.test(variable)) {
    // $HOME, ${HOME}, %USERPROFILE%: home; a drive variable: unknown (j439 M5, as guard_windows.py)
    if (home === undefined || !/HOME\}?$|USERPROFILE/i.test(variable)) return UNKNOWN
    return folderAt(resolvePath(null, home, undefined, home.startsWith('/')))
  }
  if (/^\/+$/.test(args[0])) return folderAt('/') // Git Bash's root: resolvePath takes `/`-rooted paths as unknown on Windows
  return args[0] === '-' ? UNKNOWN : stepPath(dir, args[0], home)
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
    const at = { dir: workDir.path, dirHoldsClaude: workDir.claude }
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
