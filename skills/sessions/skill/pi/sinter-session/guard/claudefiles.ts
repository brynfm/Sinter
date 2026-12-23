// G10 (j411): a shell command naming Claude's login file (`.credentials.json` in a Claude config folder, any depth),
// its history (a file starting `history` directly in the home config folder; `history.jsonl` and its 8.3 name in a
// config folder, any depth) or the account file (`.claude.json` and its `.backup*` copies, in the home or in a config
// folder at any depth; a `.claude.json.*` copy in a config folder's `backups`, or a glob in the home config folder's
// `backups` that matches such a copy whole). Machines deny the Read tool the first two
// (machines/*.json permissions.deny); a shell command (`cat`, `Get-Content`, `python -c open(...)`, `< file`) still
// read them. Naming the file is enough, whatever the program: a program list misses one. Acts in every project. Pure.
// harness/antigravity/guard_claudefiles.py ports it: same matching, same text.
// Config folder: any folder named `.claude*` (CLAUDE_CONFIG_DIR may move it: `.claude-work`), its 8.3 name `claude~1`,
// or the variable itself (`$CLAUDE_CONFIG_DIR`, `${...}`, `$env:`, `%...%`). Home config folder: one directly in a
// home, or the variable. Home: `~`, `$HOME`, `$USERPROFILE`, `$HOMEPATH`, `$env:`/`${env:}` forms, `%USERPROFILE%`,
// `%HOMEPATH%`, `/Users/<name>`, `/home/<name>`, `/root` at a path's start (or after a drive, `=`, `/c`, `/mnt/c`,
// `/cygdrive/c`, `/host_mnt/c`, `/host_mnt`, `/mnt/host/c`, `/run/desktop/mnt/host/c`, `/var`, `/private/var`,
// `/Volumes/<disk>`, `/System/Volumes/Data`,
// `\\wsl$\<distro>`, `\\wsl.localhost\<distro>`), the session's own home. Either slash, any
// case.
// A glob counts when it starts spelling the name (`.cred*`, `hist*`; from `.claude.` on for the account file, so
// `~/.claude*` still lists the folders), and, directly in the home config folder, when it matches the login or history
// file whole (`*.json`, `.*`: PowerShell's `*` matches a dotfile). A longer, different name is not the file
// (`.credentials.json.example`; `history-notes.md` outside the home config folder). 8.3 names count (`CREDEN~1.JSO`).
// Read three ways. Raw text in pieces (continuations joined; quotes, backticks, cmd's `^` deleted; cut at blanks and
// `;|&<>(),`): a redirect target, a `python -c` program, a heredoc body count; no parse needed (claudeText). Across
// those pieces (a leading slash dropped: `+ '/.claude'`): a home config folder in one piece (or a home form and a bare
// `.claude*` piece) and the bare login or history name in another (`Join-Path $HOME .claude .credentials.json`); a home
// form and a bare `.claude.json`. Each
// command's words past its program, resolved against the folder it runs in (`cd ~/.claude && cat history.jsonl`); a
// bare word (no dot or slash: `git log -- history`) is no path; a recursive search (grep -r, rg, ag, ack, findstr /s,
// Select-String -Recurse) of the home config folder names the login file (claudeWords). `.` and `..` folded first, a
// segment's trailing dots and spaces dropped (Windows does); each path read by every name it may open (names.ts).
// Accepted false positives: a commit message or search pattern holding such a path: reword it; a glob in
// the home config folder matching the file (`ls ~/.claude/*.json`, `cd ~/.claude && ls *`): list the folder instead;
// `history.jsonl` in any `.claude*` folder, a test fixture too (`.claude/worktrees/x/tests/fixtures/history.jsonl`).
// Blind to a name built at run time (a variable, a script file), to a config folder not named `.claude*` typed as its
// plain path, to a recursive search from inside the config folder naming no folder (`cd ~/.claude && rg x`), to
// recursive readers outside the grep family (`find ~/.claude -exec cat`, `| xargs cat`, `gci ~\.claude | gc`,
// `tar cf - ~/.claude`, `git grep`, `grep -d recurse`), to home globs reading the account file (`Get-Content ~\*.json`,
// `cat ~/.c*`), to bash's brace form (`{.credentials.json,x}`), to a config folder
// and the history name joined with no home named (`open('.claude' + '/history.jsonl')`). The raw half
// cuts a quoted home path holding a space (`"/home/robin smith/.claude.json"`); the words half refuses it on POSIX hosts.

import { bashSpelling } from './ansic.ts'
import { isAscii, namesOn, opened } from './names.ts'
import { cmdName, fileHint, resolvePath, type Command, type Parsed } from './shell.ts'

export type ClaudeFile = 'login' | 'history' | 'account'

const WHAT: Record<ClaudeFile, string> = {
  login: "Claude's login file, which holds the account's sign-in token. The Read tool is denied this file on every Sinter machine and this guard refuses the shell the same way; nothing in Sinter needs it.",
  history: "Claude's conversation history. The Read tool is denied this file on every Sinter machine and this guard refuses the shell the same way; nothing in Sinter needs it.",
  account: "Claude's account file, which holds the account and MCP server settings, keys among them. This guard keeps it out of reach like the login file; nothing in Sinter needs it.",
}

export const claudeFileRefusal = (shown: string, kind: ClaudeFile): string =>
  `guard G10: \`${shown}\` names ${WHAT[kind]}`

export const CONTINUATION = /(?:\\|`)\r?\n/g
export const HIDDEN = /['"`^\u2018-\u201f]/g // quotes (smart: PowerShell's), backticks, caret (`.cred^entials`)
export const PIECE_STOPS = /[\s;|&<>(),]+/
const CARET_CLASS = /\[\^/g
const SEP = String.raw`[/\\]+`
const SEGMENT = String.raw`[^/\\]+`
const END = String.raw`(?![^/\\])` // the name ends its segment
const LAST = String.raw`(?![^/\\]*[/\\])` // no folder follows: a file
const FOLDER = String.raw`(?:\.claude[\w.\-]*|claude~\d+)` // a config folder's name; its 8.3 short name
const CONFIG_VARIABLE = String.raw`(?:\$\{?(?:env:)?CLAUDE_CONFIG_DIR\}?|%CLAUDE_CONFIG_DIR%)`
// R4: `/srv/home/x` is no home. S2: a drive or share may come first (`/mnt/c`, `/cygdrive/c`, `/var`, `\\wsl$\x`).
// T3, M1: macOS `/Volumes/<disk>`, `/System/Volumes/Data`, `/private/var`; Docker Desktop's `/host_mnt/c`, `/host_mnt`,
// `/mnt/host/c`, `/run/desktop/mnt/host/c`.
const DRIVE_OR_SHARE = [
  String.raw`[/\\](?:(?:run[/\\]desktop[/\\])?mnt[/\\](?:host[/\\])?|cygdrive[/\\]|host_mnt[/\\])?[a-z](?=[/\\])`,
  String.raw`[/\\](?:private[/\\])?var(?=[/\\])`,
  String.raw`[/\\]host_mnt(?=[/\\])`,
  String.raw`[/\\]system[/\\]volumes[/\\]data(?=[/\\])`,
  String.raw`[/\\]volumes[/\\][^/\\]+`,
  String.raw`[/\\]{2}wsl(?:\$|\.localhost)[/\\][^/\\]+`,
].join('|')
const PATH_START = String.raw`(?:^|[=:])(?:${DRIVE_OR_SHARE})?`
const HOME = [
  String.raw`(?<![\w.\-~])~[\w.\-]*`,
  String.raw`\$\{?(?:env:)?(?:HOME|USERPROFILE|HOMEPATH)\}?`,
  '%(?:USERPROFILE|HOMEPATH)%',
  String.raw`${PATH_START}[/\\](?:users|home)${SEP}${SEGMENT}`,
  String.raw`${PATH_START}[/\\]root`,
].join('|')
const FOLD_TOKEN = /([^/\\]+)[/\\]*/g // a segment and the separators after it

const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
// `name`'s prefixes from `shortest` characters on, each before a wildcard: a glob that starts spelling the name.
const spelled = (name: string, shortest: number): string => {
  const prefixes: string[] = []
  for (let length = name.length; length >= shortest; length--) prefixes.push(escape(name.slice(0, length)))
  return String.raw`(?:${prefixes.join('|')})[*?\[]`
}

const CREDENTIALS = String.raw`(?:(?:\.credentials\.json|creden~\d+(?:\.jso\w?)?)${END}|${spelled('.credentials.json', 2)}${LAST})`
const ACCOUNT = String.raw`(?:(?:\.claude\.json(?:\.backup[\w.\-]*)?|claude~\d+\.jso\w?)${END}|${spelled('.claude.json.backup', 8)}${LAST})`
const HISTORY = String.raw`(?:history|histor~\d+|${spelled('history', 1)})${LAST}`
const HISTORY_FILE = String.raw`(?:history\.jsonl|histor~\d+(?:\.jso\w?)?)${END}` // S4: no glob outside the home one
// M3: names found by one scan each, the folder looked for once in the text before the last: linear in the piece.
const LOGIN_NAME = new RegExp(String.raw`[/\\]${CREDENTIALS}`, 'gi')
const ACCOUNT_NAME = new RegExp(String.raw`[/\\]${ACCOUNT}`, 'gi')
const HISTORY_NAME = new RegExp(String.raw`[/\\]${HISTORY_FILE}`, 'gi') // R3: any config folder, home or not
const CONFIG_THEN_SEP = new RegExp(String.raw`(?:(?<![\w.\-])${FOLDER}|${CONFIG_VARIABLE})[/\\]`, 'i')
const BACKUPS = new RegExp(String.raw`(?:(?<![\w.\-])${FOLDER}|${CONFIG_VARIABLE})[/\\]+backups[/\\]*$`, 'i')
const ACCOUNT_COPY = /^\.claude\.json\./i
// S3: the copies Claude Code writes in `backups`; a glob there counts when it matches one whole (`*`, not `*.tmp`).
// I1: their shapes, the stamp (Date.now(): 13 digits) as ANY_DIGIT positions: a glob position fits one when it accepts
// a digit (`*2?`, `*.179*`).
const ANY_DIGIT = String.fromCharCode(0) // no glob holds it
const STAMP = ANY_DIGIT.repeat(13)
const ACCOUNT_COPIES = ['.claude.json.backup', `.claude.json.backup.${STAMP}`, `.claude.json.corrupted.${STAMP}`]
// Bare pieces (no separator) for the across-pieces read.
const BARE_FOLDER = new RegExp(String.raw`^${FOLDER}[/\\]*$`, 'i')
const BARE_LOGIN = new RegExp(`^${CREDENTIALS}`, 'i')
const BARE_HISTORY = new RegExp(String.raw`^(?:(?:history\.jsonl|histor~\d+(?:\.jso\w?)?)${END}|${spelled('history', 4)})`, 'i')
const BARE_ACCOUNT = new RegExp(String.raw`^\.claude\.json(?:\.backup[\w.\-]*)?${END}`, 'i')
const HOME_WORD = new RegExp(
  String.raw`(?<![\w.\-~])~(?![\w.\-~])|\$\{?(?:env:)?(?:HOME|USERPROFILE|HOMEPATH)\}?|%(?:USERPROFILE|HOMEPATH)%|expanduser|Path\.home|homedir|GetFolderPath`,
  'i',
)
const WILDCARD = /[*?[]/
const SEPARATOR = /[/\\]/
const LEADING_SEPARATORS = /^[/\\]+/
const BARE_WORD = /^[\w-]+$/ // no dot or slash: a verb or a filter (`git log -- history`), not read as a path (M6)

type HomePatterns = { account: RegExp; backups: RegExp; history: RegExp; root: RegExp }
const homes = new Map<string, HomePatterns>() // by home: a long command tests many pieces
const homePatterns = (home = ''): HomePatterns => {
  const known = homes.get(home)
  if (known) return known
  const parts = home.split(/[/\\]+/).filter(part => part !== '')
  const own = parts.length > 0 ? String.raw`|(?<![^/\\:])${parts.map(escape).join(SEP)}` : ''
  const homeConfig = String.raw`(?:(?:${HOME}${own})${SEP}${FOLDER}|${CONFIG_VARIABLE})`
  const made = {
    account: new RegExp(String.raw`(?:${HOME}${own})${SEP}${ACCOUNT}`, 'i'),
    backups: new RegExp(String.raw`${homeConfig}${SEP}backups[/\\]*$`, 'i'),
    history: new RegExp(String.raw`${homeConfig}${SEP}${HISTORY}`, 'i'),
    root: new RegExp(String.raw`${homeConfig}[/\\]*$`, 'i'),
  }
  homes.set(home, made)
  return made
}

// Windows drops a name's trailing dots and spaces (`.claude./x`). By hand: a regex end anchor is quadratic.
const trimmedEnd = (part: string): string => {
  let end = part.length
  while (end > 0 && (part[end - 1] === '.' || part[end - 1] === ' ')) end--
  return part.slice(0, end)
}

// `.` and `..` segments folded by a stack in one pass, separators kept: linear (S8: a crafted `a/../` run). T4: a
// segment holding more than dots and spaces loses its trailing ones, as Windows does (`.credentials.json.`).
export const folded = (path: string): string => {
  const lead = LEADING_SEPARATORS.exec(path)?.[0] ?? ''
  const kept: string[] = [] // each a segment with its trailing separators
  const names: string[] = []
  for (const [whole, raw = ''] of path.slice(lead.length).matchAll(FOLD_TOKEN)) {
    const trimmed = trimmedEnd(raw)
    const name = trimmed === '' ? raw : trimmed
    const token = name + whole.slice(raw.length)
    if (name === '.') continue
    if (name === '..' && names.length > 0 && names[names.length - 1] !== '..') {
      names.pop()
      kept.pop()
      continue
    }
    names.push(name)
    kept.push(token)
  }
  return lead + kept.join('')
}

// Every reading of `path` (names.ts), folded.
const readAs = (path: string): string[] => [...new Set(opened(path).map(folded))]

// `name` (global, starting at a separator) under a config folder at any depth.
const underConfig = (name: RegExp, text: string): boolean => {
  let at = -1
  for (const match of text.matchAll(name)) at = match.index ?? at
  return at >= 0 && CONFIG_THEN_SEP.test(text.slice(0, at + 1))
}

// One whole-name wildcard test, case-blind: `*` any run, `?` one character, `[...]` a class (`[!...]`, `[^...]`
// negated; a leading `]` a member; `[:name:]`, `[.x.]`, `[=x=]` members), the rest literal. Two pointers, no regex: a
// crafted glob cannot backtrack. M4: a multi-character `[.name.]`/`[=name=]` and an unknown `[:name:]` match any
// character: only false refusals.
type GlobToken = '*' | ((char: string) => boolean)
const MEMBER_MARKS = ':.=' // `[:name:]`, `[.x.]`, `[=x=]`
// S1, T1: where a class whose members start at each index ends (-1: none), by one pass from the right: linear.
export const classEnds = (glob: string): Int32Array => {
  const size = glob.length
  const marks = new Map<string, Int32Array>() // per mark: the nearest `X]` at or after each index
  for (const mark of MEMBER_MARKS) {
    if (!glob.includes(`[${mark}`)) continue // I2: most globs hold no member mark
    const nearest = new Int32Array(size + 2).fill(-1)
    for (let at = size - 2; at >= 0; at--) {
      nearest[at] = glob[at] === mark && glob[at + 1] === ']' ? at : (nearest[at + 1] ?? -1)
    }
    marks.set(mark, nearest)
  }
  const ends = new Int32Array(size + 1).fill(-1)
  for (let at = size - 1; at >= 0; at--) {
    const shut = glob[at] === '[' ? (marks.get(glob.charAt(at + 1))?.[at + 2] ?? -1) : -1 // a `[:name:]` member's own `:]`
    ends[at] = glob[at] === ']' ? at : ((shut >= 0 ? ends[shut + 2] : ends[at + 1]) ?? -1)
  }
  return ends
}
// `*+` -> `*`; a `[` with no class end is literal.
const globParts = (glob: string): string[] => {
  const parts: string[] = []
  let ends: Int32Array | undefined // built at the first `[`: most globs hold none
  for (let at = 0; at < glob.length; ) {
    const char = glob.charAt(at)
    if (char === '[') {
      ends ??= classEnds(glob)
      let first = at + 1
      if (glob[first] === '!' || glob[first] === '^') first++
      if (glob[first] === ']') first++
      const close = (first < glob.length ? ends[first] : -1) ?? -1
      if (close >= 0) {
        parts.push(glob.slice(at, close + 1))
        at = close + 1
        continue
      }
    }
    if (char !== '*' || parts[parts.length - 1] !== '*') parts.push(char)
    at++
  }
  return parts
}
// A named class asked of a lowercase name's character (the names held are ASCII); an unknown name matches any.
const NAMED_CLASSES = new Map<string, RegExp>([
  ['alpha', /[a-z]/],
  ['upper', /[a-z]/],
  ['lower', /[a-z]/],
  ['alnum', /[a-z0-9]/],
  ['word', /[a-z0-9_]/],
  ['digit', /[0-9]/],
  ['xdigit', /[0-9a-f]/],
  ['punct', /[!-/:-@[-`{-~]/],
  ['graph', /[!-~]/],
  ['print', /[ -~]/],
  ['space', /\s/],
  ['blank', /[ \t]/],
  ['cntrl', /[\x00-\x1f\x7f]/],
])
type ClassMember = (char: string) => boolean
// A class's members in one pass; each mark's `X]` found once and kept, so a `[:` run costs O(n).
const classMembers = (set: string): ClassMember[] => {
  const members: ClassMember[] = []
  const found = new Map<string, number>() // per mark: the last `X]` found (-1: none left)
  for (let index = 0; index < set.length; ) {
    const mark = set[index + 1]
    if (set[index] === '[' && mark !== undefined && MEMBER_MARKS.includes(mark)) {
      let shut = found.get(mark)
      if (shut === undefined || (shut >= 0 && shut < index + 2)) shut = set.indexOf(`${mark}]`, index + 2)
      found.set(mark, shut)
      if (shut >= 0) {
        const name = set.slice(index + 2, shut)
        const named = NAMED_CLASSES.get(name)
        if (mark !== ':') members.push(char => name.length !== 1 || char === name)
        else members.push(named ? char => named.test(char) : () => true)
        index = shut + 2
        continue
      }
    }
    const low = set.charAt(index)
    if (set[index + 1] === '-' && index + 2 < set.length) {
      const high = set.charAt(index + 2)
      members.push(char => low <= char && char <= high)
      index += 3
    } else {
      members.push(char => char === low)
      index++
    }
  }
  return members
}
const globToken = (part: string): GlobToken => {
  if (part === '*') return '*'
  if (part === '?') return () => true
  if (part.length === 1) return char => char === part
  const inner = part.slice(1, -1)
  const negated = inner[0] === '!' || inner[0] === '^'
  const members = classMembers(negated ? inner.slice(1) : inner)
  const known = new Map<string, boolean>() // a long class is read once per character asked
  return char => {
    const answer = known.get(char)
    if (answer !== undefined) return answer
    const hit = members.some(member => member(char))
    known.set(char, hit !== negated)
    return hit !== negated
  }
}
const DIGITS = [...'0123456789']
// A glob position against a name's character; ANY_DIGIT fits a position accepting any digit (I1).
const fits = (token: (char: string) => boolean, char: string): boolean =>
  char === ANY_DIGIT ? DIGITS.some(digit => token(digit)) : token(char)
// N1: the parse behind one property, so a test can count the parses (claudefiles.test.ts I2); nothing else sets it.
export const globParse = { tokensOf: (glob: string): GlobToken[] => globParts(glob.toLowerCase()).map(globToken) }
const tokensMatch = (tokens: readonly GlobToken[], name: string): boolean => {
  const text = name.toLowerCase()
  let token = 0
  let at = 0
  let star = -1
  let starAt = 0
  while (at < text.length) {
    const current = tokens[token]
    if (current === '*') {
      star = token++
      starAt = at
    } else if (current !== undefined && fits(current, text.charAt(at))) {
      token++
      at++
    } else if (star >= 0) {
      token = star + 1
      at = ++starAt
    } else return false
  }
  while (tokens[token] === '*') token++
  return token === tokens.length
}
// I2: the glob parsed once for every name.
const globMatchesAny = (glob: string, names: readonly string[]): boolean => {
  const tokens = globParse.tokensOf(glob)
  return names.some(name => tokensMatch(tokens, name))
}

// M2: a wildcard segment directly in the home config folder matching the login or history file whole.
const globbed = (text: string, patterns: HomePatterns): ClaudeFile | null => {
  const cut = Math.max(text.lastIndexOf('/'), text.lastIndexOf('\\'))
  const segment = text.slice(cut + 1)
  if (cut < 0 || !WILDCARD.test(segment) || !patterns.root.test(text.slice(0, cut + 1))) return null
  const tokens = globParse.tokensOf(segment)
  if (tokensMatch(tokens, '.credentials.json')) return 'login'
  return tokensMatch(tokens, 'history.jsonl') ? 'history' : null
}

// R5, S3: a `.claude.json.*` copy (`.backup*`, `.corrupted*`) in a config folder's `backups`; a glob matching one whole
// in the home config folder's `backups`.
const backedUp = (text: string, patterns: HomePatterns): boolean => {
  const cut = Math.max(text.lastIndexOf('/'), text.lastIndexOf('\\'))
  const segment = text.slice(cut + 1)
  const folder = text.slice(0, cut + 1)
  if (cut < 0) return false
  if (WILDCARD.test(segment)) {
    return patterns.backups.test(folder) && globMatchesAny(segment, ACCOUNT_COPIES)
  }
  return ACCOUNT_COPY.test(segment) && BACKUPS.test(folder)
}

// Which Claude file `path` names, if any; `home`: the session's home folder (its account file).
export const claudeFile = (path: string, home?: string): ClaudeFile | null => {
  for (const text of readAs(path)) {
    const kind = namedFile(text, home)
    if (kind) return kind
  }
  return null
}

const namedFile = (text: string, home?: string): ClaudeFile | null => {
  const patterns = homePatterns(home)
  if (underConfig(LOGIN_NAME, text)) return 'login'
  if (patterns.history.test(text) || underConfig(HISTORY_NAME, text)) return 'history'
  if (patterns.account.test(text) || underConfig(ACCOUNT_NAME, text) || backedUp(text, patterns)) return 'account'
  return globbed(text, patterns)
}

// G10's raw half (M4): needs no parse, so judgeCommand runs it before one. `home`: the session's, as a folder. j510: the
// text as written, then bash's spelling (CRs dropped, `$'...'` decoded: ansic.ts); either naming the file refuses.
export const claudeText = (raw: string, home?: string): string | null => {
  const spelled = bashSpelling(raw)
  return textRefusal(raw, home) ?? (spelled === raw ? null : textRefusal(spelled, home))
}

const textRefusal = (raw: string, home?: string): string | null => {
  // T1: bash's `[^...]` class kept as `[!...]` before the caret goes
  const visible = raw.replace(CONTINUATION, '').replace(CARET_CLASS, '[!').replace(HIDDEN, '')
  const pieces = visible.split(PIECE_STOPS).filter(piece => piece !== '')
  for (const piece of pieces) {
    const kind = claudeFile(piece, home)
    if (kind) return claudeFileRefusal(piece, kind)
  }
  // I1: the folder and the name in separate pieces (`Join-Path $HOME .claude .credentials.json`).
  const plain = pieces.flatMap(readAs)
  const homeNamed = HOME_WORD.test(visible)
  const { root } = homePatterns(home)
  // R2: one leading separator run dropped first (`'~/.claude' + '/.credentials.json'`).
  const names = plain.map(piece => piece.replace(LEADING_SEPARATORS, ''))
  const configNamed = plain.some(
    (piece, index) => root.test(piece) || (homeNamed && BARE_FOLDER.test(names[index])),
  )
  for (const [index, name] of names.entries()) {
    if (SEPARATOR.test(name)) continue
    const piece = plain[index]
    if (configNamed && BARE_LOGIN.test(name)) return claudeFileRefusal(piece, 'login')
    if (configNamed && BARE_HISTORY.test(name)) return claudeFileRefusal(piece, 'history')
    if (homeNamed && BARE_ACCOUNT.test(name)) return claudeFileRefusal(piece, 'account')
  }
  return null
}

// `word` as an absolute path, a wildcard in its last segment kept (`*.json` in the folder it runs in); null: unknown.
export const resolved = (dir: string | null, typed: string, home?: string): string | null => {
  const drive = namesOn() && /^[/\\]/.test(typed) ? (/^[a-z]:/i.exec(dir ?? '')?.[0] ?? '') : '' // `/x`: on its drive
  const word = /^[/\\](?:cygdrive[/\\])?[a-z](?:[/\\]|$)/i.test(typed) ? typed : drive + typed // `/c/x` names one
  const cut = Math.max(word.lastIndexOf('/'), word.lastIndexOf('\\'))
  const last = word.slice(cut + 1)
  if (!WILDCARD.test(last)) return resolvePath(dir, word, home)
  const folder = resolvePath(dir, cut < 0 ? '.' : word.slice(0, cut + 1), home)
  return folder === null ? null : `${folder.replace(/[/\\]+$/, '')}/${last}`
}

// M2: a recursive search reads every file under its folder. Value: the recursive flag; null = always recursive.
const GREP_RECURSIVE = /^(?:-[a-zA-Z]*[rR][a-zA-Z]*|--(?:dereference-)?recursive|--directories=recurse)$/
const RECURSIVE_SEARCHES = new Map<string, RegExp | null>([
  ['grep', GREP_RECURSIVE],
  ['egrep', GREP_RECURSIVE],
  ['fgrep', GREP_RECURSIVE],
  ['zgrep', GREP_RECURSIVE],
  ['rg', null],
  ['ag', null],
  ['ack', null],
  ['select-string', /^-recurse$/i],
  ['sls', /^-recurse$/i],
  ['findstr', /^[/-]s$/i],
])
// j441: every pattern above that claudeFile, root and backups match holds `claude` (FOLDER, CONFIG_VARIABLE, ACCOUNT's
// `.claude.` on, ACCOUNT_COPY), and folded and resolvePath keep a separator between the segments they join, so
// `claude` in their output stands whole in one input. A word resolved against its command's folder joins the folder,
// the word and, for a `~` word, home: when none holds `claude`, it names no Claude file and is not resolved (a long
// cd walk is not resolved again per word). Pinned by claudefiles.test.ts (j441).
const CLAUDE = /claude/i
const odd = (word: string): boolean => namesOn() && !isAscii(word) // its ANSI spelling may name one
const mayName = (cmd: Command, word: string, home?: string): boolean =>
  cmd.dirHoldsClaude !== false ||
  CLAUDE.test(word) ||
  (word.startsWith('~') && home !== undefined && CLAUDE.test(home)) ||
  odd(word)

const searchedRoot = (cmd: Command, home?: string): string | undefined => {
  const program = cmdName(cmd.argv[0] ?? '')
  if (!RECURSIVE_SEARCHES.has(program)) return undefined
  const flag = RECURSIVE_SEARCHES.get(program)
  const words = cmd.argv.slice(1)
  if (flag && !words.some(word => flag.test(word))) return undefined
  const { root } = homePatterns(home)
  return words.find(word => {
    if (!mayName(cmd, word, home)) return false
    const full = opened(word).map(reading => resolved(cmd.dir, reading, home))
    return [word, ...full].some(path => path !== null && readAs(path).some(text => root.test(text)))
  })
}

// The readings of `word`, and of each part a `;` or `,` cuts (curl's `@file;type=x`).
const wordReadings = (word: string): Set<string> => {
  const parts = namesOn() ? word.split(/[;,]/) : []
  return new Set([word, ...(parts.length > 1 ? parts : [])].filter(part => part !== '').flatMap(opened))
}

const wordKind = (dir: string | null, word: string, home?: string): ClaudeFile | null => {
  for (const reading of wordReadings(word)) {
    const full = BARE_WORD.test(reading) ? null : resolved(dir, reading, home)
    const kind = full === null ? null : claudeFile(full, home)
    if (kind) return kind
  }
  return null
}

const REDIRECTED = /[<>][&|]?[ \t]*((?:'[^']*'|"[^"]*"|[^\s;|&<>()'"])+)/g
const TARGET_NAMED = /creden|histor|\.claude|claude~/i
const TARGETS_MOST = 64 // each is resolved against every folder of the line

// The targets of a line's redirections (every parse drops them from the words) that may name a G10 file, the ones
// holding part of its name first, then TARGETS_MOST wildcards (a program's `-> list[str]` is one here).
const redirectTargets = (raw: string): string[] => {
  const found = [...new Set([...raw.matchAll(REDIRECTED)].map(([, target = '']) => target.replace(/['"]/g, '')))]
  const named = new Set(found.filter(target => opened(target).some(name => TARGET_NAMED.test(name))))
  return [...named, ...found.filter(target => WILDCARD.test(target) && !named.has(target)).slice(0, TARGETS_MOST)]
}

// G10's words half: each command's words past its program, and the line's redirect targets (cmd's `more < ..\x`), each
// resolved against the folder it runs in. Too many targets: refused unread.
export const claudeWords = (parsed: Parsed, raw = ''): string | null => {
  const targets = namesOn() ? redirectTargets(raw) : []
  if (targets.length > 2 * TARGETS_MOST) return claudeFileRefusal(targets[0], 'login')
  const seen = new Set<string | null>() // folders the targets were resolved against
  for (const cmd of parsed.commands) {
    const searched = searchedRoot(cmd, parsed.home)
    if (searched !== undefined) return claudeFileRefusal(searched, 'login')
    for (const word of cmd.argv.slice(1)) {
      if (BARE_WORD.test(word) || !mayName(cmd, word, parsed.home)) continue
      // j477: the same segment argument applies to file fragments. A recursive root was checked separately above.
      const homeHinted = word.startsWith('~') && fileHint(parsed.home)
      if (cmd.dirFileHint === false && !odd(word) && !fileHint(word) && !homeHinted) continue
      const kind = wordKind(cmd.dir, word, parsed.home)
      if (kind) return claudeFileRefusal(word, kind)
    }
    if (targets.length === 0 || seen.has(cmd.dir)) continue // hashing a long folder per command costs
    seen.add(cmd.dir)
    for (const target of targets) {
      const kind = BARE_WORD.test(target) ? null : wordKind(cmd.dir, target, parsed.home)
      if (kind) return claudeFileRefusal(target, kind)
    }
  }
  return null
}
