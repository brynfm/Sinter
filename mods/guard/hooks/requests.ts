// G11 (j422): only the user raises a paid spending cap. The board's Set cap control writes a request file into
// `<project>/.claude/session-roles/dashboard/requests/` (the sinter extension; `sessions.py requests` applies it, a
// `pi-cap` one raising a Pi provider's paid cap); `sessions.py pi models budget` sets that cap from a terminal (it
// refuses a session itself: `_terminal_only`; this is the second lock). Refused: a model's write into any project's
// request folder (the file tools: requestsFile) and a shell command that writes there or runs `pi models budget` (or
// `apply`, which sets budgets from a file).
// Reading the folder stays allowed. Acts in every project. Pure. harness/antigravity/guard.py ports the shell half.
// The folder: the names `session-roles`, `dashboard`, `requests` in a row (any case; an 8.3 short name; a glob that
// starts spelling the name, `req*`; trailing dots and spaces dropped, as Windows does), `.` and `..` folded
// first; a path splits at `/`, `\`, `=`, `:`.
// A shell command, in G10's pieces (continuations joined; quotes, backticks, cmd's `^` deleted; cut at blanks and
// `;|&<>(),`), is read three ways:
// - raw, before the parse (requestsText): a redirect whose target names the folder; `sessions.py` (any path) followed
//   in one command (up to `;`, `|`, `&` or a line end) by the words `pi`, `models`, `budget` or `apply`, in order.
// - accounting (requestsWords): each mention of the folder in the raw text, across pieces too
//   (`os.path.join('.claude', 'session-roles', 'dashboard', 'requests')`), must be a word of a reading command
//   (READERS) or a cd. Anything else naming it refuses: a writer's word, a `python -c` program, a heredoc body, an
//   assignment, text the parse could not read. Counted with `\` a separator and with `\` dropped (Bash's escape,
//   `req\uests`), the larger count. A reader whose output the next command takes on stdin accounts for nothing unless
//   that command reads too (READERS, FILTERS): `ls requests | xargs rm`. A runner's program (`bash -c`, `powershell
//   -Command`) is judged as its own commands.
// - words (requestsWords): each command's words resolved against the folder it runs in (`cd dashboard && cp x
//   requests/`), and each part of a word naming `requests` (a program's text: `python -c "open('requests/a')"`); any
//   command but a reader run inside the folder; each redirect target resolved against its own command's folder (the
//   parse's writes), a raw one also against the session's folder and the last command's.
// Accepted false positives: a commit message or search pattern holding the path; a copy out of the folder (`cp`);
// a runner started inside the folder; three such names in a row in any text; a reader before a command that reads a
// file on stdin (`cat requests/a; python < x.py`).
// Blind to a path built at run time (a variable, a script file, `$_` in a filter's script block: `Select-Object
// @{e={...}}`), to a glob that does not start spelling a name (`*/requests`, `**`), to a budget's words built at run
// time.

import { cmdName, resolvePath, type Command, type Parsed } from './shell.ts'
import { CONTINUATION, HIDDEN, PIECE_STOPS, WILDCARD, folded, globMatches, resolved } from './claudefiles.ts'

const CAP_TAIL = "A paid spending cap is raised only by the user, from the board's Set cap control or their own terminal; nothing to work around."
const REQUEST_FOLDER_TEXT = "writes into a board's request folder (.claude/session-roles/dashboard/requests/), where a Set cap request raises a paid spending cap."
const BUDGET_TEXT = "runs `sessions.py pi models budget` or `pi models apply`, which set a paid spending cap."

export const requestsRefusal = (shown: string): string => `guard G11: \`${shown}\` ${REQUEST_FOLDER_TEXT} ${CAP_TAIL}`
const budgetRefusal = (shown: string): string => `guard G11: \`${shown}\` ${BUDGET_TEXT} ${CAP_TAIL}`

// The folder's last three names, each with its 8.3 short name.
type Name = readonly [string, RegExp]
const REQUESTS_NAME: Name = ['requests', /^reques~\d+$/]
const NAMES: readonly Name[] = [['session-roles', /^sessio~\d+$/], ['dashboard', /^dashbo~\d+$/], REQUESTS_NAME]
const PATH_STOPS = /[/\\=:]+/
const named = (segment: string, [name, short]: Name): boolean => {
  const lower = segment.toLowerCase()
  if (lower === name || short.test(lower)) return true
  return WILDCARD.test(lower) && lower[0] === name[0] && globMatches(lower, name)
}
// Windows drops a name's trailing dots and spaces (`requests./a.json`). By hand: a regex end anchor is quadratic.
const trimmedEnd = (part: string): string => {
  let end = part.length
  while (end > 0 && (part[end - 1] === '.' || part[end - 1] === ' ')) end--
  return part.slice(0, end)
}
const segmentsOf = (text: string): string[] =>
  folded(text)
    .split(PATH_STOPS)
    .map(trimmedEnd)
    .filter(part => part !== '')
// Where each run of the three names ends in `segments`.
const mentionEnds = (segments: readonly string[]): number[] => {
  const ends: number[] = []
  for (let at = 0; at + NAMES.length <= segments.length; at++) {
    if (NAMES.every((name, offset) => named(segments[at + offset], name))) ends.push(at + NAMES.length - 1)
  }
  return ends
}
const inFolder = (path: string | null): boolean => path !== null && mentionEnds(segmentsOf(path)).length > 0
const namesRequests = (text: string): boolean => segmentsOf(text).some(segment => named(segment, REQUESTS_NAME))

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

// `pi models budget` (or `apply`, which sets budgets from a file) after `sessions.py`, in one command. Linear: words
// trimmed by hand, one pass per command.
const COMMAND_STOPS = /[;|&\r\n]+/
const BUDGET_WORDS: readonly (readonly string[])[] = [['pi'], ['models'], ['budget', 'apply']]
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
      } else if (BUDGET_WORDS[wanted].includes(bare) && ++wanted === BUDGET_WORDS.length) return budgetRefusal(line.trim())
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
  'start-process', 'saps', 'start', 'wsl', 'su', 'env',
])
// Programs that only shape what a pipe hands them: a reader feeding one still only reads. Not readers themselves
// (`sort -o file` writes): their own words are judged as a writer's.
const FILTERS = new Set([
  'sort', 'uniq', 'sort-object', 'select-object', 'select', 'format-table', 'ft', 'format-list', 'fl', 'format-wide',
  'fw', 'measure-object', 'measure', 'convertfrom-json', 'out-string',
])
// The next command takes the reader's output on stdin and may write it anywhere (`| xargs rm`, `| % { Set-Content }`).
const feedsWriter = (next: Command | undefined): boolean => {
  if (next === undefined || !next.stdin) return false
  const program = cmdName(next.argv[0] ?? '')
  return !reads(program, next.argv.slice(1)) && !FILTERS.has(program)
}
// A word cut where a program's text would end a path: `python -c "open('requests/a.json')"` gives `requests/a.json`.
const PARTS = /[\s;|&<>(),'"`]+/
// The mentions of the folder in `visible`, each as the piece holding its last name.
const mentionsIn = (visible: string): string[] => {
  const pieces = piecesOf(visible)
  const owners: number[] = []
  const segments: string[] = []
  pieces.forEach((piece, index) => {
    for (const segment of segmentsOf(piece.text)) {
      segments.push(segment)
      owners.push(index)
    }
  })
  return mentionEnds(segments).map(end => pieces[owners[end]].text)
}
const BACKSLASHES = /\\/g

// G11's words half: the parse's commands, each mention accounted for by a reader.
export const requestsWords = (raw: string, parsed: Parsed): string | null => {
  const visible = visibleOf(raw)
  const split = mentionsIn(visible) // `\` a separator (PowerShell, cmd)
  const joined = mentionsIn(visible.replace(BACKSLASHES, '')) // `\` dropped (Bash: `req\uests`)
  const mentioned = joined.length > split.length ? joined : split
  const commands = parsed.commands
  let accounted = 0
  for (const [at, cmd] of commands.entries()) {
    const program = cmdName(cmd.argv[0] ?? '')
    const words = cmd.argv.slice(1)
    if (NAVIGATION.has(program) || reads(program, words)) {
      const piped = !NAVIGATION.has(program) && feedsWriter(commands[at + 1])
      if (!piped) accounted += mentionEnds(words.flatMap(segmentsOf)).length
      continue
    }
    if (inFolder(cmd.dir)) return requestsRefusal(cmd.argv.join(' '))
    if (RUNNERS.has(program)) continue
    for (const word of words) {
      if (inFolder(word) || inFolder(resolved(cmd.dir, word, parsed.home))) return requestsRefusal(word)
      for (const part of word.split(PARTS)) {
        if (part === word || !namesRequests(part)) continue
        if (inFolder(resolved(cmd.dir, part, parsed.home))) return requestsRefusal(word)
      }
    }
  }
  for (const { target, dir } of parsed.writes) {
    if (inFolder(target) || inFolder(resolved(dir, target, parsed.home))) return requestsRefusal(target)
  }
  // What the parse could not place (text it did not read): the session's folder and the last command's.
  const folders = [parsed.fallbackDir, commands.at(-1)?.dir ?? null]
  for (const piece of piecesOf(visible)) {
    if (!piece.redirected) continue
    for (const folder of folders) if (inFolder(resolved(folder, piece.text, parsed.home))) return requestsRefusal(piece.text)
  }
  return mentioned.length > accounted ? requestsRefusal(mentioned[0]) : null
}
