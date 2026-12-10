// G11 (j422): only the user raises a paid spending cap. The board's Set cap control writes a request file into
// `<project>/.claude/session-roles/dashboard/requests/` (the sinter extension; `sessions.py requests` applies it, a
// `pi-cap` one raising a Pi provider's paid cap); `sessions.py pi models budget` sets that cap from a terminal (it
// refuses a session itself: `_terminal_only`; this is the second lock). Acts in every project. Pure: text in, no parse,
// no disk. harness/antigravity/guard.py ports the shell half: same lists, same texts.
// The folder: the names `session-roles`, `dashboard`, `requests` in a row (any case; an 8.3 short name; a glob that
// starts spelling the name, `req*`; trailing dots and spaces dropped, as Windows does; `.` and `..` folded).
// File tools (requestsFile): a path into any project's request folder, raw or against the session's folder.
// Shell (requestsLine): the whole line (round 3: judging each command kept missing forms; G11 is a backstop, false
// refusals of rare reads accepted). Whitespace includes U+0085 (PowerShell's). A line mentions the folder when:
// - its text, heredoc and here-string bodies too, holds `dashboard` then `requests` in a row, in a word or across
//   words (`os.path.join('.claude', 'session-roles', 'dashboard', 'requests')`; `session-ro$(echo l)es/dashboard/
//   requests`); `\` a separator, then dropped (Bash's escape, `req\uests`); quotes (smart ones too,
//   U+2018-U+201F) and backticks dropped;
// - or it, or the session's folder, holds a `session-roles` part (PARTS), and the line a `requests` part or a glob
//   spelling it (`cd dashboard && cp x req*/`, `os.chdir(...)`, `git -C`) or any RUN_TIME character (`$`, backtick,
//   `{`, `+`, `%`, `*`, `?`, `[`: a path built at run time, `$D/requests`, `'+'requests'`, `%VAR%`, `*/a.json`);
// - or the session's folder lies inside the request folder;
// - or the line is over MAX_LINE and holds a `requests` part (the cost cap: refused unread).
// A mentioning line runs only as one plain read: one reader (READERS) whose words are paths and flags, piped only into
// FILTERS; no BREAKS character once the ends are trimmed (a chain, redirect, heredoc, substitution, script block,
// second line, any continuation, any backtick); no OUTPUT_OPTION (`-o` in a lower-case flag cluster, `-O*`, `--o*`,
// `--l*`, `--pa*`, `--pr*`); no filter word holding a path (PATH_WORD: a filter reads stdin, so a path is a file
// argument, and any may be its output: `sort -Ro`, `uniq - out`) or naming `requests`; no pipe from a session inside
// the folder.
// Budget: `sessions.py` (any path), then `pi`, `models` and at once `budget` or `apply` (sets budgets from a file), in
// one command.
// Accepted false refusals: any other command naming the folder (awk, sed, tee, xargs, ag, ack, `python -m json.tool`,
// ForEach-Object, Out-File, a cd before the read), any line but a plain read holding `dashboard` then `requests`
// (`src/dashboard/requests/`, a commit message saying so), a `2>&1` or `2>/dev/null`, a continued line, `grep -o`,
// `ls -o`, `grep --line-number`, `-OutVariable`, lower-case PowerShell options (`-force`, `-encoding`), a filter
// with a path (`| grep -f pats/x.txt`) or a word holding `requests`, any line but a plain read naming
// `session-roles` with a RUN_TIME form, a job text holding `sessions.py pi models budget`.
// Blind spot, ruled (U1-U6 re-review): paths built at run time beyond these forms (string joins naming no
// `session-roles`, a variable holding the whole path, a script file), a budget's words built at run time. The real
// fix is job j438: the board accepts a cap request only from its own extension.
// Pi's budget file (j437): `{pi_state}/models.json` holds each provider's paid monthly cap. {pi_state}: env
// SINTER_PI_STATE, else %LOCALAPPDATA%/sinter/pi (Windows), else ~/.local/state/sinter/pi (outside_hook_core.py
// pi_state_dir); an old install's `cide` folder counts too. Pi's own models.json in its agent folder
// (PI_CODING_AGENT_DIR, `pi local setup`'s provider list) is another file: not guarded.
// - File tools (budgetFile): a path, raw or against the session's folder, whose segments hold `sinter` or `cide`, `pi`,
//   `models.json` in a row (any case, 8.3 name `models~1.jso`, trailing dots, `.` and `..` folded: as the request
//   folder), or that is `models.json` directly in the folder PI_STATE_ENV names (the caller reads it).
// - Shell (requestsLine, namesBudgetFile): a word (PIECE_STOPS) holding that row (either slash; `\` also dropped,
//   Bash's escape), or `models.json` with SINTER_PI_STATE or the old CIDE_PI_STATE (`$X`, `${X}`, `%X%`, `$env:X`):
//   only as one plain read.
// Blind to: paths built at run time (`os.path.join(os.environ['SINTER_PI_STATE'], 'models.json')`, `$env:X + '/x'`,
// `Join-Path`, a variable holding the path, a script file); a shell line naming a moved {pi_state} by its plain path
// (the file tools know it); the bare name from a shell inside {pi_state} (`cd $X && cp y models.json`); a folder
// only the old CIDE_PI_STATE names, to the file tools (no mod reads an old name: tests/test_sinter_data_dir.py).

import { cmdName, resolvePath } from './shell.ts'
import { CONTINUATION, HIDDEN, WILDCARD, folded, globMatches, trimmedEnd } from './claudefiles.ts'

const CAP_TAIL = "A paid spending cap is raised only by the user, from the board's Set cap control or their own terminal; nothing to work around."
const REQUEST_FOLDER_TEXT = "writes into a board's request folder (.claude/session-roles/dashboard/requests/), where a Set cap request raises a paid spending cap."
const REQUEST_LINE_TEXT = "names a board's request folder (.claude/session-roles/dashboard/requests/) other than in one plain read (one reader such as cat, ls or Get-Content, piped only into filters, no redirect or chain); a Set cap request there raises a paid spending cap."
const BUDGET_TEXT = "runs `sessions.py pi models budget` or `pi models apply`, which set a paid spending cap."
const BUDGET_FILE_TEXT = "writes Sinter's Pi budget file ({pi_state}/models.json), which holds each provider's paid monthly cap."
const BUDGET_FILE_LINE_TEXT = "names Sinter's Pi budget file ({pi_state}/models.json, each provider's paid monthly cap) other than in one plain read (one reader such as cat, ls or Get-Content, piped only into filters, no redirect or chain)."
const PI_CAP_TAIL = "A Pi cap is set from a terminal with `sessions.py pi models budget`, which the user runs; nothing to work around."

export const requestsRefusal = (shown: string): string => `guard G11: \`${shown}\` ${REQUEST_FOLDER_TEXT} ${CAP_TAIL}`
const budgetRefusal = (shown: string): string => `guard G11: \`${shown}\` ${BUDGET_TEXT} ${CAP_TAIL}`
const SHOWN_MAX = 200
const LINE_BREAK = /\r?\n/
const firstLine = (raw: string): string => {
  const first = raw.trim().split(LINE_BREAK)[0]
  return first.length > SHOWN_MAX ? `${first.slice(0, SHOWN_MAX)}...` : first
}
const lineRefusal = (raw: string): string => `guard G11: \`${firstLine(raw)}\` ${REQUEST_LINE_TEXT} ${CAP_TAIL}`
const budgetFileRefusal = (shown: string): string => `guard G11: \`${shown}\` ${BUDGET_FILE_TEXT} ${PI_CAP_TAIL}`
const budgetFileLineRefusal = (raw: string): string =>
  `guard G11: \`${firstLine(raw)}\` ${BUDGET_FILE_LINE_TEXT} ${PI_CAP_TAIL}`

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
const segmentsOf = (text: string): string[] =>
  folded(text)
    .split(PATH_STOPS)
    .map(trimmedEnd)
    .filter(part => part !== '')
// Where each run of `names` (the three by default) ends in `segments`.
const mentionEnds = (segments: readonly string[], names: readonly Name[] = NAMES): number[] => {
  const ends: number[] = []
  for (let at = 0; at + names.length <= segments.length; at++) {
    if (names.every((name, offset) => named(segments[at + offset], name))) ends.push(at + names.length - 1)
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
const BACKSLASHES = /\\/g
// A path built at run time: a variable, a substitution, a brace, a join, a glob, a cmd `%VAR%` (V3: a lone `%` is not).
const RUN_TIME = /[$`{+*?[]|%[^%\s]+%/

// A word's segments onto `into`, `.` and `..` folded within the word by a stack.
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
// claudefiles.ts PIECE_STOPS, U+0085 (S3), a join's `+` and a list's brackets (U2).
const PIECE_STOPS = /[\s\u0085;|&<>(),+[\]]+/
const DASHBOARD_REQUESTS = NAMES.slice(1) // U3: the last two names alone, `session-roles` maybe built at run time
const holdsRun = (visible: string): boolean => {
  const segments: string[] = []
  for (const word of visible.split(PIECE_STOPS)) pushSegments(word, segments)
  return mentionEnds(segments, DASHBOARD_REQUESTS).length > 0
}
// Where a program's text or an option would end a path: `of=requests/a`, `-Path:requests\a`, `open('requests/a')`.
const PARTS = /[\s\u0085'"`=:/\\(),;|&<>{}+[\]]+/
const holdsPart = (text: string, name: Name): boolean => text.split(PARTS).some(part => named(trimmedEnd(part), name))

// Programs that only read or list what they are named; `find` without an action, `rg` without a preprocessor.
const READERS = new Set([
  'cat', 'head', 'tail', 'less', 'more', 'ls', 'dir', 'wc', 'stat', 'du', 'grep', 'egrep', 'fgrep', 'zgrep', 'jq',
  'diff', 'cmp', 'md5sum', 'sha1sum', 'sha256sum', 'type', 'findstr', 'get-content', 'gc', 'get-childitem', 'gci',
  'get-item', 'gi', 'test-path', 'select-string', 'sls', 'get-filehash', 'format-hex',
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
const OUTPUT_OPTION = /^(?:-[a-z]*o|-O|--(?:o|l|pa|pr))/ // -o in a cluster (`-ro`), -Out*, --o=, --pag; not -Force
const BLANKS = /[\s\u0085]+/
const PATH_WORD = /[/\\]|[A-Za-z]:/ // a separator or a drive colon (V1, V2)
// One reader piped only into filters. U1: no continuation joined, whatever the shell: any inner line end refuses.
const plainRead = (raw: string, insideFolder: boolean): boolean => {
  const trimmedLine = raw.trim() // S6: a trailing line end is no second line
  if (BREAKS.test(trimmedLine)) return false
  const stages = trimmedLine.replace(HIDDEN, '').split('|')
  if (insideFolder && stages.length > 1) return false
  return stages.every((stage, at) => {
    const [first, ...words] = stage.trim().split(BLANKS)
    const program = cmdName(first)
    if (program === '' || words.some(word => OUTPUT_OPTION.test(word))) return false
    if (at === 0) return reads(program, words)
    return FILTERS.has(program) && !words.some(word => PATH_WORD.test(word) || holdsPart(word, REQUESTS_NAME))
  })
}

// Pi's budget file (header). `pi` and the state folders have no 8.3 name: NO_SHORT never matches.
const NO_SHORT = /(?!)/
const MODELS_NAME: Name = ['models.json', /^models~\d+\.jso$/]
const PI_NAME: Name = ['pi', NO_SHORT]
const BUDGET_ROWS: readonly (readonly Name[])[] = [
  [['sinter', NO_SHORT], PI_NAME, MODELS_NAME],
  [['cide', NO_SHORT], PI_NAME, MODELS_NAME],
]
// The env value naming {pi_state}; the caller reads it (register.ts: the engine's env; Pi: process.env).
export const PI_STATE_ENV = 'SINTER_PI_STATE'
const PI_STATE_WORD = /(?:SINTER|CIDE)_PI_STATE/i
const holdsBudgetRow = (segments: readonly string[]): boolean =>
  BUDGET_ROWS.some(row => mentionEnds(segments, row).length > 0)
// `models.json` directly in `folder`, compared by segments (either slash, any case, `/c/x` as `C:/x`).
const inStateFolder = (path: readonly string[], folder: readonly string[]): boolean => {
  const name = path[folder.length]
  return (
    path.length === folder.length + 1 &&
    name !== undefined &&
    named(name, MODELS_NAME) &&
    folder.every((part, at) => path[at]?.toLowerCase() === part.toLowerCase())
  )
}

const given = (value: string | null | undefined): value is string => typeof value === 'string' && value !== ''

// The file tools: `path` raw and resolved against the session's folder; `state`: PI_STATE_ENV's value (unset: null,
// undefined or empty, as pi_state_dir).
export const budgetFile = (
  cwd: string | null,
  home: string | undefined,
  path: string,
  state: string | null | undefined,
): string | null => {
  const forms = [path, resolvePath(cwd, path, home)].filter(given).map(segmentsOf)
  const folders = given(state) ? [state, resolvePath(cwd, state, home)].filter(given).map(segmentsOf) : []
  const hit = forms.some(form => holdsBudgetRow(form) || folders.some(folder => inStateFolder(form, folder)))
  return hit ? budgetFileRefusal(path) : null
}
// A shell line's words: one holding the row, or a PI_STATE_ENV name and `models.json`. Linear: a stack per word.
const namesBudgetFile = (visible: string): boolean => {
  for (const word of visible.split(PIECE_STOPS)) {
    const segments: string[] = []
    pushSegments(word, segments)
    if (holdsBudgetRow(segments)) return true
    if (PI_STATE_WORD.test(word) && segments.some(segment => named(segment, MODELS_NAME))) return true
  }
  return false
}

// G11 for a shell line (header): needs no parse, so judgeCommand runs it before one. cwd: the session's folder
// (command.ts folder), null when unknown.
export const requestsLine = (raw: string, cwd: string | null): string | null => {
  const joined = raw.replace(CONTINUATION, '')
  const visible = joined.replace(HIDDEN, '')
  const budget = budgetRun(visible)
  if (budget) return budget
  const unslashed = visible.replace(BACKSLASHES, '')
  if ((namesBudgetFile(visible) || namesBudgetFile(unslashed)) && !plainRead(raw, false)) return budgetFileLineRefusal(raw)
  const requestsPart = holdsPart(visible, REQUESTS_NAME) || holdsPart(unslashed, REQUESTS_NAME)
  if (requestsPart && raw.length > MAX_LINE) return lineRefusal(raw)
  const insideFolder = inFolder(cwd)
  const roles =
    holdsPart(visible, ROLES_NAME) ||
    holdsPart(unslashed, ROLES_NAME) ||
    (cwd !== null && segmentsOf(cwd).some(segment => named(segment, ROLES_NAME)))
  const mentioned =
    insideFolder || holdsRun(visible) || holdsRun(unslashed) || (roles && (requestsPart || RUN_TIME.test(raw)))
  return mentioned && !plainRead(raw, insideFolder) ? lineRefusal(raw) : null
}
