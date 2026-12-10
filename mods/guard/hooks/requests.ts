// G11 (j422): only the user raises a paid spending cap. The board's Set cap control writes a request file into
// `<project>/.claude/session-roles/dashboard/requests/` (the sinter extension; `sessions.py requests` applies it, a
// `pi-cap` one raising a Pi provider's paid cap); `sessions.py pi models budget` sets that cap from a terminal (it
// refuses a session itself: `_terminal_only`; this is the second lock). Refused: a model's write into any project's
// request folder (the file tools: requestsFile) and a shell command that writes there or runs `pi models budget`.
// Reading the folder stays allowed. Acts in every project. Pure. harness/antigravity/guard.py ports the shell half.
// The folder: the names `session-roles`, `dashboard`, `requests` in a row (any case; an 8.3 short name; a glob that
// starts spelling the name, `req*`), `.` and `..` folded first; a path splits at `/`, `\`, `=`, `:`.
// A shell command, in G10's pieces (continuations joined; quotes, backticks, cmd's `^` deleted; cut at blanks and
// `;|&<>(),`), is read three ways:
// - raw, before the parse (requestsText): a redirect whose target names the folder; `sessions.py` (any path) followed
//   in one command (up to `;`, `|`, `&` or a line end) by the words `pi`, `models`, `budget` in that order.
// - accounting (requestsWords): each mention of the folder in the raw text, across pieces too
//   (`os.path.join('.claude', 'session-roles', 'dashboard', 'requests')`), must be a word of a reading command
//   (READERS) or a cd. Anything else naming it refuses: a writer's word, a `python -c` program, a heredoc body, an
//   assignment, text the parse could not read. A runner's program (`bash -c`, `powershell -Command`) is judged as
//   its own commands.
// - words (requestsWords): each command's words resolved against the folder it runs in (`cd dashboard && cp x
//   requests/`); any command but a reader run inside the folder; a redirect target resolved against each folder the
//   line runs in.
// Accepted false positives: a commit message or search pattern holding the path; a copy out of the folder (`cp`);
// a runner started inside the folder; three such names in a row in any text.
// Blind to a path built at run time (a variable, a script file), to a reader's output piped to a writer (`ls requests
// | xargs rm`), to a glob that does not start spelling a name (`*/requests`, `**`), to a budget's words built at run
// time.

import { cmdName, resolvePath, type Parsed } from './shell.ts'
import { CONTINUATION, HIDDEN, PIECE_STOPS, WILDCARD, folded, globMatches, resolved } from './claudefiles.ts'

const CAP_TAIL = "A paid spending cap is raised only by the user, from the board's Set cap control or their own terminal; nothing to work around."
const REQUEST_FOLDER_TEXT = "writes into a board's request folder (.claude/session-roles/dashboard/requests/), where a Set cap request raises a paid spending cap."
const BUDGET_TEXT = "runs `sessions.py pi models budget`, which sets a paid spending cap."

export const requestsRefusal = (shown: string): string => `guard G11: \`${shown}\` ${REQUEST_FOLDER_TEXT} ${CAP_TAIL}`
const budgetRefusal = (shown: string): string => `guard G11: \`${shown}\` ${BUDGET_TEXT} ${CAP_TAIL}`

// The folder's last three names, each with its 8.3 short name.
const NAMES: readonly (readonly [string, RegExp])[] = [
  ['session-roles', /^sessio~\d+$/],
  ['dashboard', /^dashbo~\d+$/],
  ['requests', /^reques~\d+$/],
]
const PATH_STOPS = /[/\\=:]+/
const named = (segment: string, [name, short]: readonly [string, RegExp]): boolean => {
  const lower = segment.toLowerCase()
  if (lower === name || short.test(lower)) return true
  return WILDCARD.test(lower) && lower[0] === name[0] && globMatches(lower, name)
}
const segmentsOf = (text: string): string[] => folded(text).split(PATH_STOPS).filter(part => part !== '')
// Where each run of the three names ends in `segments`.
const mentionEnds = (segments: readonly string[]): number[] => {
  const ends: number[] = []
  for (let at = 0; at + NAMES.length <= segments.length; at++) {
    if (NAMES.every((name, offset) => named(segments[at + offset], name))) ends.push(at + NAMES.length - 1)
  }
  return ends
}
const inFolder = (path: string | null): boolean => path !== null && mentionEnds(segmentsOf(path)).length > 0

// The file tools: `path` raw, then resolved against the session's folder. cwd, home: folders (command.ts folder).
export const requestsFile = (cwd: string | null, home: string | undefined, path: string): string | null =>
  inFolder(path) || inFolder(resolvePath(cwd, path, home)) ? requestsRefusal(path) : null

type Piece = { text: string; redirected: boolean } // redirected: the stop before it holds `>`
const STOPS_KEPT = new RegExp(`(${PIECE_STOPS.source})`)
const visibleOf = (raw: string): string => raw.replace(CONTINUATION, '').replace(HIDDEN, '')
const piecesOf = (visible: string): Piece[] => {
  const parts = visible.split(STOPS_KEPT) // piece, stop, piece, ...
  const pieces: Piece[] = []
  for (let at = 0; at < parts.length; at += 2) {
    if (parts[at] !== '') pieces.push({ text: parts[at], redirected: at > 0 && parts[at - 1].includes('>') })
  }
  return pieces
}

// `pi models budget` after `sessions.py`, in one command. Linear: words trimmed by hand, one pass per command.
const COMMAND_STOPS = /[;|&\r\n]+/
const BUDGET_WORDS = ['pi', 'models', 'budget']
const WORD_CHAR = /\w/
const trimmed = (word: string): string => {
  let start = 0
  let end = word.length
  while (start < end && !WORD_CHAR.test(word[start])) start++
  while (end > start && !WORD_CHAR.test(word[end - 1])) end--
  return word.slice(start, end).toLowerCase()
}
const SESSIONS_SHORT = /(?:^|[/\\])sessio~\d+\.py$/
const sessionsScript = (word: string): boolean => {
  if (!word.endsWith('sessions.py')) return SESSIONS_SHORT.test(word)
  const before = word.length - 'sessions.py'.length
  return before === 0 || word[before - 1] === '/' || word[before - 1] === '\\'
}
const budgetRun = (visible: string): string | null => {
  for (const line of visible.split(COMMAND_STOPS)) {
    let wanted = -1 // -1: no sessions.py yet; then the index of the next budget word
    for (const word of line.split(PIECE_STOPS)) {
      const bare = trimmed(word)
      if (wanted < 0) {
        if (sessionsScript(bare)) wanted = 0
      } else if (bare === BUDGET_WORDS[wanted] && ++wanted === BUDGET_WORDS.length) return budgetRefusal(line.trim())
    }
  }
  return null
}

// G11's raw half: needs no parse, so judgeCommand runs it before one.
export const requestsText = (raw: string): string | null => {
  const visible = visibleOf(raw)
  const budget = budgetRun(visible)
  if (budget) return budget
  for (const piece of piecesOf(visible)) if (piece.redirected && inFolder(piece.text)) return requestsRefusal(piece.text)
  return null
}

// Programs that only read or list what they are named; `find` without an action, `rg` without a preprocessor.
const READERS = new Set([
  'cat', 'head', 'tail', 'less', 'more', 'ls', 'dir', 'wc', 'stat', 'du', 'grep', 'egrep', 'fgrep', 'zgrep', 'ag',
  'ack', 'jq', 'diff', 'cmp', 'md5sum', 'sha1sum', 'sha256sum', 'type', 'findstr', 'get-content', 'gc',
  'get-childitem', 'gci', 'get-item', 'gi', 'test-path', 'select-string', 'sls', 'get-filehash', 'format-hex',
])
const FIND_ACTIONS = /^-(?:exec|execdir|ok|okdir|delete|fprint0?|fprintf|fls)$/
const reads = (program: string, words: readonly string[]): boolean => {
  if (program === 'find') return !words.some(word => FIND_ACTIONS.test(word))
  if (program === 'rg') return !words.some(word => word.startsWith('--pre'))
  return READERS.has(program)
}
const NAVIGATION = new Set(['cd', 'chdir', 'pushd', 'popd', 'sl', 'set-location', 'push-location', 'pop-location'])
// Their programs come back as commands of their own (shell.ts nested); their own words neither count nor refuse.
const RUNNERS = new Set([
  'bash', 'sh', 'zsh', 'dash', 'ksh', 'cmd', 'eval', 'powershell', 'pwsh', 'invoke-expression', 'iex',
  'start-process', 'saps', 'start',
])

// G11's words half: the parse's commands, each mention accounted for by a reader.
export const requestsWords = (raw: string, parsed: Parsed): string | null => {
  const pieces = piecesOf(visibleOf(raw))
  const owners: number[] = []
  const segments: string[] = []
  pieces.forEach((piece, index) => {
    for (const segment of segmentsOf(piece.text)) {
      segments.push(segment)
      owners.push(index)
    }
  })
  const mentioned = mentionEnds(segments).map(end => pieces[owners[end]].text)
  const folders = new Set<string>(parsed.fallbackDir === null ? [] : [parsed.fallbackDir])
  let accounted = 0
  for (const cmd of parsed.commands) {
    if (cmd.dir !== null) folders.add(cmd.dir)
    const program = cmdName(cmd.argv[0] ?? '')
    const words = cmd.argv.slice(1)
    if (NAVIGATION.has(program) || reads(program, words)) {
      accounted += mentionEnds(words.flatMap(segmentsOf)).length
      continue
    }
    if (inFolder(cmd.dir)) return requestsRefusal(cmd.argv.join(' '))
    if (RUNNERS.has(program)) continue
    for (const word of words) {
      if (inFolder(word) || inFolder(resolved(cmd.dir, word, parsed.home))) return requestsRefusal(word)
    }
  }
  for (const piece of pieces) {
    if (!piece.redirected) continue
    for (const folder of folders) if (inFolder(resolved(folder, piece.text, parsed.home))) return requestsRefusal(piece.text)
  }
  return mentioned.length > accounted ? requestsRefusal(mentioned[0]) : null
}
