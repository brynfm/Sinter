// G11 (j422): only the user raises a paid spending cap. The board's Set cap control writes a request file into
// `<project>/.claude/session-roles/dashboard/requests/` (the sinter extension; `sessions.py requests` applies it, a
// `pi-cap` one raising a Pi provider's paid cap); `sessions.py pi models budget` sets that cap from a terminal (it
// refuses a session itself: `_terminal_only`; this is the second lock). Acts in every project. Pure: text in, no parse,
// no disk. harness/antigravity/guard.py ports the shell half: same lists, same texts.
// The folder: the names `session-roles`, `dashboard`, `requests` in a row (any case; an 8.3 short name; a glob that
// starts spelling the name, `req*`; trailing dots and spaces dropped, as Windows does; `.` and `..` folded).
// File tools (requestsFile): a path into any project's request folder, raw or against the session's folder.
// Shell (requestsLine): the whole line (round 3: judging each command kept missing forms; G11 is a backstop, false
// refusals of rare reads accepted). A line mentions the folder when:
// - its text, heredoc and here-string bodies too, holds the three names in a row, in a word or across words
//   (`os.path.join('.claude', 'session-roles', 'dashboard', 'requests')`); `\` a separator, then dropped (Bash's
//   escape, `req\uests`);
// - or the session's folder or a cd target (after a NAVIGATION word; each walked once, in turn) lies at or under a
//   `session-roles` folder, and a word part (PARTS) is `requests` or a glob spelling it (`cd dashboard && cp x req*/`);
// - or the session's folder lies inside the request folder;
// - or the line is over MAX_LINE or MAX_CD_TARGETS and holds such a word part (the cost cap: refused unread).
// A mentioning line runs only as one plain read: one reader (READERS) whose words are paths and flags, piped only into
// FILTERS; no BREAKS character anywhere (a chain, redirect, heredoc, substitution, script block, second line); no
// OUTPUT_OPTION; no filter word naming `requests`; no pipe from a session inside the folder.
// Budget: `sessions.py` (any path), then `pi`, `models` and at once `budget` or `apply` (sets budgets from a file), in
// one command.
// Accepted false refusals: any other command naming the folder (awk, sed, tee, xargs, `python -m json.tool`,
// ForEach-Object, Out-File, a `2>/dev/null`, a cd before the read), a commit message or search naming it, a job text
// holding `sessions.py pi models budget`. Blind to a path built at run time (a variable, a script file), a glob that
// does not start spelling a name (`*/requests`), a budget's words built at run time.

import { cmdName, resolvePath } from './shell.ts'
import { CONTINUATION, HIDDEN, PIECE_STOPS, WILDCARD, folded, globMatches } from './claudefiles.ts'

const CAP_TAIL = "A paid spending cap is raised only by the user, from the board's Set cap control or their own terminal; nothing to work around."
const REQUEST_FOLDER_TEXT = "writes into a board's request folder (.claude/session-roles/dashboard/requests/), where a Set cap request raises a paid spending cap."
const REQUEST_LINE_TEXT = "names a board's request folder (.claude/session-roles/dashboard/requests/) other than in one plain read (one reader such as cat, ls or Get-Content, piped only into filters, no redirect or chain); a Set cap request there raises a paid spending cap."
const BUDGET_TEXT = "runs `sessions.py pi models budget` or `pi models apply`, which set a paid spending cap."

export const requestsRefusal = (shown: string): string => `guard G11: \`${shown}\` ${REQUEST_FOLDER_TEXT} ${CAP_TAIL}`
const budgetRefusal = (shown: string): string => `guard G11: \`${shown}\` ${BUDGET_TEXT} ${CAP_TAIL}`
const SHOWN_MAX = 200
const LINE_BREAK = /\r?\n/
const lineRefusal = (raw: string): string => {
  const first = raw.trim().split(LINE_BREAK)[0]
  const shown = first.length > SHOWN_MAX ? `${first.slice(0, SHOWN_MAX)}...` : first
  return `guard G11: \`${shown}\` ${REQUEST_LINE_TEXT} ${CAP_TAIL}`
}

// The folder's last three names, each with its 8.3 short name.
type Name = readonly [string, RegExp]
const ROLES_NAME: Name = ['session-roles', /^sessio~\d+$/]
const REQUESTS_NAME: Name = ['requests', /^reques~\d+$/]
const NAMES: readonly Name[] = [ROLES_NAME, ['dashboard', /^dashbo~\d+$/], REQUESTS_NAME]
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

// The file tools: `path` raw, then resolved against the session's folder. cwd, home: folders (command.ts folder).
export const requestsFile = (cwd: string | null, home: string | undefined, path: string): string | null =>
  inFolder(path) || inFolder(resolvePath(cwd, path, home)) ? requestsRefusal(path) : null

// `sessions.py` then `pi`, `models` and at once `budget` or `apply`, in one command. Linear: words trimmed by hand.
const COMMAND_STOPS = /[;|&\r\n]+/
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
    let wanted = -1 // -1: no sessions.py yet; 0: wants `pi`; 1: wants `models`; 2: the next word decides
    for (const word of line.split(PIECE_STOPS)) {
      const bare = trimmed(word)
      if (bare === '') continue // `--`, a lone mark: argparse reads on
      if (wanted < 0) {
        if (sessionsScript(bare)) wanted = 0
      } else if (wanted === 2) {
        if (bare === 'budget' || bare === 'apply') return budgetRefusal(line.trim())
        wanted = bare === 'pi' ? 1 : 0 // any other word resets (R7: `pi models list --apply`)
      } else if (bare === (wanted === 0 ? 'pi' : 'models')) wanted++
    }
  }
  return null
}

const MAX_LINE = 64 * 1024
const MAX_CD_TARGETS = 500
const BACKSLASHES = /\\/g

// A word's segments onto `into`, `.` and `..` folded within the word by a stack: linear (folded's passes are not).
const pushSegments = (word: string, into: string[]): void => {
  const start = into.length
  for (const raw of word.split(PATH_STOPS)) {
    if (raw === '..') {
      if (into.length > start) into.pop()
      continue
    }
    const part = trimmedEnd(raw) // `.` leaves nothing
    if (part !== '') into.push(part)
  }
}
const holdsRun = (visible: string): boolean => {
  const segments: string[] = []
  for (const word of visible.split(PIECE_STOPS)) pushSegments(word, segments)
  return mentionEnds(segments).length > 0
}
// Where a program's text or an option would end a path: `of=requests/a`, `-Path:requests\a`, `open('requests/a')`.
const PARTS = /[\s'"`=:/\\(),;|&<>{}]+/
const holdsRequestsPart = (text: string): boolean => text.split(PARTS).some(part => named(trimmedEnd(part), REQUESTS_NAME))

const NAVIGATION = new Set(['cd', 'chdir', 'pushd', 'popd', 'sl', 'set-location', 'push-location', 'pop-location'])
const WORDS_KEPT = /([\s;|&<>(),{}]+)/ // words and the stops between them
const COMMAND_END = /[;|&(){}\r\n]/
const ROOTED = /^(?:[/\\~$]|[a-z]:)/i
const SEPARATORS = /[/\\]+/
type Place = { segments: string[]; roles: number } // roles: how many segments are named session-roles
const enter = (place: Place, path: string): void => {
  if (ROOTED.test(path)) {
    place.segments = []
    place.roles = 0
  }
  for (const raw of path.split(SEPARATORS)) {
    if (raw === '..') {
      const gone = place.segments.pop()
      if (gone !== undefined && named(gone, ROLES_NAME)) place.roles--
      continue
    }
    const part = trimmedEnd(raw)
    if (part === '') continue
    place.segments.push(part)
    if (named(part, ROLES_NAME)) place.roles++
  }
}
// Whether the session's folder or a cd target lies at or under a `session-roles` folder; null: over MAX_CD_TARGETS.
// Every word after a NAVIGATION word up to the command's end is a target, walked in turn (`-Path:x` gives x).
const visitsRoles = (visible: string, cwd: string | null): boolean | null => {
  const place: Place = { segments: [], roles: 0 }
  if (cwd !== null) enter(place, cwd)
  let visited = place.roles > 0
  let targets = 0
  let navigating = false
  const parts = visible.split(WORDS_KEPT)
  for (let at = 0; at < parts.length; at += 2) {
    if (at > 0 && COMMAND_END.test(parts[at - 1])) navigating = false
    const word = parts[at]
    if (word === '') continue
    if (!navigating) {
      navigating = NAVIGATION.has(cmdName(word))
      continue
    }
    const colon = word.indexOf(':')
    if (word.startsWith('-') && colon < 0) continue
    if (++targets > MAX_CD_TARGETS) return null
    enter(place, word.startsWith('-') ? word.slice(colon + 1) : word)
    visited ||= place.roles > 0
  }
  return visited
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
// Programs that only shape what a pipe hands them; with no script block (BREAKS) or output option none writes.
const FILTERS = new Set([
  'sort', 'uniq', 'sort-object', 'select-object', 'select', 'format-table', 'ft', 'format-list', 'fl', 'format-wide',
  'fw', 'measure-object', 'measure', 'convertfrom-json', 'out-string', 'where-object', 'where', '?', 'cut', 'tr', 'nl',
  'rev', 'fold', 'column', 'wc', 'head', 'tail', 'jq', 'grep', 'egrep', 'fgrep', 'findstr', 'select-string', 'sls',
])
const BREAKS = /[;&<>`(){}\r\n]/
const OUTPUT_OPTION = /^(?:-o|--(?:out|log-file|pager|pre))/i
const BLANKS = /\s+/
// One reader piped only into filters. joined: continuations joined, quotes kept.
const plainRead = (joined: string, insideFolder: boolean): boolean => {
  if (BREAKS.test(joined)) return false
  const stages = joined.replace(HIDDEN, '').split('|')
  if (insideFolder && stages.length > 1) return false
  return stages.every((stage, at) => {
    const [first, ...words] = stage.trim().split(BLANKS)
    const program = cmdName(first)
    if (program === '' || words.some(word => OUTPUT_OPTION.test(word))) return false
    return at === 0 ? reads(program, words) : FILTERS.has(program) && !words.some(holdsRequestsPart)
  })
}

// G11 for a shell line (header): needs no parse, so judgeCommand runs it before one. cwd: the session's folder
// (command.ts folder), null when unknown.
export const requestsLine = (raw: string, cwd: string | null): string | null => {
  const joined = raw.replace(CONTINUATION, '')
  const visible = joined.replace(HIDDEN, '')
  const budget = budgetRun(visible)
  if (budget) return budget
  const unslashed = visible.replace(BACKSLASHES, '')
  const requestsPart = holdsRequestsPart(visible) || holdsRequestsPart(unslashed)
  if (requestsPart && raw.length > MAX_LINE) return lineRefusal(raw)
  const insideFolder = inFolder(cwd)
  let mentioned = insideFolder || holdsRun(visible) || holdsRun(unslashed)
  if (!mentioned && requestsPart) {
    const slashed = visitsRoles(visible, cwd)
    const escaped = slashed === null ? null : visitsRoles(unslashed, cwd)
    if (slashed === null || escaped === null) return lineRefusal(raw)
    mentioned = slashed || escaped
  }
  return mentioned && !plainRead(joined, insideFolder) ? lineRefusal(raw) : null
}
