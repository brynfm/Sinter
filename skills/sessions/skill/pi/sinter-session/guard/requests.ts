// G11 (j422): only the user raises a paid spending cap. The board writes its other requests (day limits, accounts)
// into `<project>/.claude/session-roles/dashboard/requests/` (`sessions.py requests` applies them); since j438 a
// `pi-cap` request is refused there and Set cap types `sessions.py pi models budget` unrun into a terminal, which
// refuses a session itself (`_terminal_only`): the user's Enter applies it. This rule is the backstop. Acts in every
// project. Pure: text in, no parse,
// no disk. harness/antigravity/guard_requests.py ports the shell half: same lists, same texts.
// The folder: the names `session-roles`, `dashboard`, `requests` in a row (any case; an 8.3 short name; a glob that
// starts spelling the name, `req*`; in a shell line, j452, a name spelled with classes or braces, `s[e]ssion-roles`,
// `[rR]equests`, `r{e,x}quests`, `[s,]ession`, `s[[:alpha:]]ssion` (a POSIX member class as `?`), list items, its first
// letter a literal, a class holding no other letter or a brace range holding it, `{r..s}ession` (spells); either unless
// right before `=` or `:`, j449: a regex's `\s*=`; trailing dots and spaces dropped, as Windows does; `.` and `..`
// folded).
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
//   in a heredoc body (heredocSplit) a `session-roles` part holding `*` or `?` (a regex's `\s*`) counts only when the
//   line holds a `dashboard` or `requests` part;
// - or the session's folder lies inside the request folder;
// - or the line is over MAX_LINE and holds a `requests` part (the cost cap: refused unread).
// A mentioning line runs only as plain reads (readOnlyChain): commands cut at `&&`, `||`, `;`, each a plain read (no
// cd: a persisted cd would move later calls into the folder). A plain read: one reader (READERS) whose words are paths and flags, piped only
// into FILTERS; no BREAKS character once the ends are trimmed (a redirect, heredoc, substitution, script block, second
// line, any continuation, any backtick, a lone `&`); no OUTPUT_OPTION (`-o` in a lower-case flag cluster, `-O*`,
// `--o*`, `--l*`, `--pa*`, `--pr*`); no filter word holding a path (PATH_WORD: a filter reads stdin, so a path is a
// file argument, and any may be its output: `sort -Ro`, `uniq - out`) or naming `requests`; no pipe from a session
// inside the folder.
// Budget: `sessions.py` (any path), then `pi`, `models` and at once `budget` or `apply` (sets budgets from a file), in
// one command.
// a heredoc body that `cat` only writes to a file is not part of the line (fileTextHeader).
// Accepted false refusals: any other command naming the folder (awk, sed, tee, xargs, ag, ack, `python -m json.tool`,
// ForEach-Object, Out-File, a cd or Set-Location before the read), any line but plain reads holding
// `dashboard` then `requests`
// (`src/dashboard/requests/`, a commit message saying so), a `2>&1` or `2>/dev/null`, a continued line, `grep -o`,
// `ls -o`, `grep --line-number`, `-OutVariable`, lower-case PowerShell options (`-force`, `-encoding`), a filter
// with a path (`| grep -f pats/x.txt`) or a word holding `requests`, any line but a plain read naming
// `session-roles` with a RUN_TIME form, a job text holding `sessions.py pi models budget`, a regex glob starting a
// name's letter before a separator, quote or blank (`\s*)`, `'\s*'`, `\d*\r*`) in any line but plain reads (in a
// heredoc body, a `session-roles` glob only beside a `dashboard` or `requests` part): a
// program may expand a quoted glob (`find -path '*/s*/dashboard/*'`, Python's glob, PowerShell's -Path); j452: the
// same with a class or brace after the letter (`\s[a-z-]*'`, `s{e,x}*`), a caret opening a class read as negation.
// Blind spot, ruled (U1-U6 re-review): paths built at run time beyond these forms (string joins naming no
// `session-roles`, a variable holding the whole path, a script file), a budget's words built at run time, a glob
// right before `=` or `:` that the line strips at run time (j449 I1: `cp x $(echo .claude/s*=/d*=/r*=/ | tr -d =)`,
// `${q%=}`; as `tr -d X` on `sessXion-roles` before j449); j452: a name's first letter as `?` or a class holding other
// letters (`?equests`, `[a-z]equests`) or a POSIX member class (`[[=s=]]ession-roles`); a list's first item with its
// opening bracket left on (`['s[e]ssion-roles'`). j472 additionally checks literal dashboard/requests runs across
// brace alternatives and simple @(a|b) groups (alternativeRun). No general shell expansion. Review part 2 G5: the
// whole line judged again with Bash's extglob groups as braces (extglobAsBraces); `@(`, `!(` are RUN_TIME; an 8.3 name
// spelled with classes or braces counts (`{dashbo~1,x}`). Ruled: `!(x)` at a name's first letter (as `*`, above).
// Since j438 no request file sets a cap: the folder clauses guard no money path. Blind spot: a heredoc body's
// `session-roles` glob with the rest of the path built at run time (`glob('.claude/s*')[0] + x`); heredoc bodies are
// found by text: any `<<WORD` text (`echo '<<X'`) and shell-fed heredocs (`bash <<'EOF'`) count as bodies.
// Pi's budget file (j437): `{pi_state}/models.json` holds each provider's paid monthly cap. {pi_state}: env
// SINTER_PI_STATE, else %LOCALAPPDATA%/sinter/pi (Windows), else ~/.local/state/sinter/pi (outside_hook_core.py
// pi_state_dir); an old install's `cide` folder counts too. Pi's own models.json in its agent folder
// (PI_CODING_AGENT_DIR, `pi local setup`'s provider list) is another file: not guarded.
// - File tools (budgetFile): a path, raw or against the session's folder, whose segments hold `sinter` or `cide`, `pi`,
//   `models.json` in a row (any case, 8.3 name `models~1.jso`, trailing dots, `.` and `..` folded: as the request
//   folder), or that is `models.json` directly in the folder PI_STATE_ENV names (the caller reads it). Path and folder
//   first as plain paths (plainPath): `\\?\`, `\\?\UNC\`, `//?/`, `\\.\` dropped; any host's admin share (`\\host\D$\`)
//   as `D:\`; a stream after the last name (`:x`, `::$DATA`) dropped.
// - Shell (requestsLine, namesBudgetFile): the whole line, as the request folder: a line but a plain read is refused
//   when it holds a unit that can be `models.json` and names the state folder, anywhere. Units: its own word split
//   (`[ ] { } ,` kept), a class holding a POSIX member (`[[:alpha:]]`, `[[=e=]]`) as `?` (posixClassesAsAny),
//   segments as pushSegments, taken two ways: whole with Bash's brace groups (`{a,b}`, `{a..b}`) as
//   `*`, and cut at `[ ] { } ,` (a list, a join's commas). A unit can be a name: the name, its 8.3 name, any glob
//   matching it (claudefiles.ts globMatcher: `*`, `?`, classes). The folder: `sinter` or `cide` then `pi` (one word;
//   across words both plain names, a join's string parts); SINTER_PI_STATE or CIDE_PI_STATE anywhere
//   (`$X`, `${X}`, `%X%`, `$env:X`, `os.environ['X']`); a session's folder inside a `sinter/pi` or `cide/pi` folder.
//   The run judged per reading (`\` kept; dropped; as bash unescapes, FR-I3: raw CRs dropped as Git Bash
//   does, then `\\` a `\`, quotes followed, ansic.ts unquoted), counted only with a unit that can be
//   `models.json` elsewhere in it (j509 F5: a wildcard stands for one name; `src/{a,b}/{c,d}`, `src/*/*` run).
//   First a regex call's raw string (rawEscapesRead): in `re.<fn>(r'...'` a `\` before a regex metachar at the
//   literal's start or right after another such escape is no separator (`re.sub(r'\*\*(.+?)\*\*', ...)`); any other
//   `\`, and every `\` of any other literal (`base + r'\*\*\x'`, PowerShell `$r'...'`), stays one. Only this half.
// Accepted false refusals: any line but a plain read naming a `sinter/pi` folder (or `*/pi`, `{a,b}/pi`) and
// `models.json` or another unit that can be it (`*`, a brace group with a comma): a project's own path (`code
// src/sinter/pi/models.json`), a commit message saying so, a write of another file there with `*.json`; the same from
// a session inside such a folder.
// Blind to: a raw string literal written directly in a regex call, `re.<fn>(r'\*\*...'`, whose text is later used
// as a path (`glob(re.compile(r'\*\*\*').pattern)`); paths built at run time (a variable holding the path, a script file, names a pipe hands on: `gci $X |
// Remove-Item`); a shell line naming a moved {pi_state} by its plain path (the file tools know it); a `**` standing for
// the folders (`~/.local/**/models.json`); the 8.3 name of a long-named SINTER_PI_STATE folder (`D:/state/PI-TES~1`);
// a folder only the old CIDE_PI_STATE names, to the file tools (no mod reads an old name:
// tests/test_sinter_data_dir.py); deleting or moving the whole state folder (`rm -rf <state>`, `Remove-Item -Recurse`,
// `mv <state> x`, `ls | xargs rm` from inside it).

import { unquoted } from './ansic.ts'
import { cmdName, resolvePath } from './shell.ts'
import {
  CONTINUATION,
  HIDDEN,
  WILDCARD,
  classEnds,
  folded,
  globMatcher,
  globMatches,
  globParse,
  trimmedEnd,
} from './claudefiles.ts'

const CAP_TAIL = "A paid spending cap is raised only by the user, from the board's Set cap control or their own terminal; nothing to work around."
const REQUEST_FOLDER_TEXT = "writes into a board's request folder (.claude/session-roles/dashboard/requests/), where a Set cap request raises a paid spending cap."
const REQUEST_LINE_TEXT = "names a board's request folder (.claude/session-roles/dashboard/requests/) other than in plain reads (readers such as cat, ls or Get-Content, piped only into filters, chained only with each other; no redirect or cd); a Set cap request there raises a paid spending cap."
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
const DASHBOARD_NAME: Name = ['dashboard', /^dashbo~\d+$/]
const NAMES: readonly Name[] = [ROLES_NAME, DASHBOARD_NAME, REQUESTS_NAME]
const PATH_STOPS = /[/\\=:]+/

// j452: a name spelled with classes or braces (`s[e]ssion-roles`, `[rR]equests`, `r{e,x}quests`; header). Matched on the
// set of the name's positions reached (bits), each brace alternative from its group's start set: never expanded, linear.
// The first letter pinned: a literal or a class holding no other letter (`[a-z]equests` is no name, as `?equests`); a
// `*` there matches only empty. Called on a lowercase part.
type GlobToken = ReturnType<typeof globParse.tokensOf>[number]
const SPELLING = /[[{]/
const LETTERS = [...'abcdefghijklmnopqrstuvwxyz']
const pins = (token: (char: string) => boolean, letter: string): boolean =>
  LETTERS.every(other => token(other) === (other === letter))
// pinned false: a brace range at the first letter (review M1: Bash expands it to words, `{r..s}ession-roles`).
const advanced = (states: number, token: GlobToken, name: string, pinned = true): number => {
  if (token === '*') {
    const later = states & ~1
    return later === 0 ? states : (states & 1) | ((1 << (name.length + 1)) - (later & -later))
  }
  let next = 0
  for (let at = 0; at < name.length; at++) {
    if ((states & (1 << at)) === 0 || !token(name.charAt(at))) continue
    if (at > 0 || !pinned || pins(token, name.charAt(0))) next |= 1 << (at + 1)
  }
  return next
}
// Bash's braces: each `{` paired by one stack; a pair with a comma of its own alternates (OPEN, COMMA, CLOSE), one
// holding `..` is a range (`{a..e}`: a class) or else `*` (ANY: matches more, never less); any other brace is literal.
// A comma outside every pair ends a list item (SPLIT: `'a', 's[e]ssion-roles'` once quotes are dropped).
const LITERAL = 0
const OPEN = 1
const COMMA = 2
const CLOSE = 3
const RANGE = 4
const ANY = 5
const SPLIT = 6
// classes (review I1): `{ } ,` inside a closed class (as globParse reads it) are members, literal (`[s,]ession-roles`).
const inClasses = (part: string): Uint8Array => {
  const inside = new Uint8Array(part.length)
  const ends = classEnds(part)
  for (let at = part.indexOf('['); at >= 0; at = part.indexOf('[', at)) {
    let first = at + 1
    if (part[first] === '!' || part[first] === '^') first++
    if (part[first] === ']') first++
    const close = first < part.length ? (ends[first] ?? -1) : -1
    if (close < 0) at++
    else {
      inside.fill(1, at, close + 1)
      at = close + 1
    }
  }
  return inside
}
const braceRoles = (part: string, classes = false): [Uint8Array, Int32Array] => {
  const inside = classes ? inClasses(part) : null
  const roles = new Uint8Array(part.length)
  const closeAt = new Int32Array(part.length).fill(-1)
  const owner = new Int32Array(part.length).fill(-1) // a comma's group
  const commas = new Int32Array(part.length) // a group's own commas
  const dots = new Int32Array(part.length + 1) // `..` starting before each index
  const opened: number[] = []
  for (let at = 0; at < part.length; at++) {
    const char = part.charAt(at)
    const open = opened.length > 0 ? (opened[opened.length - 1] ?? -1) : -1
    if (inside !== null && inside[at] === 1) {
      // a class member: no brace role
    } else if (char === '{') opened.push(at)
    else if (char === '}' && open >= 0) closeAt[opened.pop() ?? 0] = at
    else if (char === ',' && open >= 0) {
      owner[at] = open
      commas[open] = (commas[open] ?? 0) + 1
    }
    dots[at + 1] = (dots[at] ?? 0) + (char === '.' && part.charAt(at + 1) === '.' ? 1 : 0)
  }
  for (let at = 0; at < part.length; at++) {
    const close = closeAt[at] ?? -1
    const group = owner[at] ?? -1
    if (group >= 0 && (closeAt[group] ?? -1) >= 0) roles[at] = COMMA
    else if (part.charAt(at) === ',' && (inside === null || inside[at] === 0)) roles[at] = SPLIT // no pair encloses it (a pair never holds an unpaired `{`)
    if (close < 0) continue
    if ((commas[at] ?? 0) > 0) {
      roles[at] = OPEN
      roles[close] = CLOSE
    } else if ((dots[close - 1] ?? 0) > (dots[at + 1] ?? 0)) {
      roles[at] = close === at + 5 && part.charAt(at + 2) === '.' && part.charAt(at + 3) === '.' ? RANGE : ANY
    }
  }
  return [roles, closeAt]
}
const rangeToken = (from: string, to: string): GlobToken => {
  const [low, high] = from <= to ? [from, to] : [to, from]
  return char => low <= char && char <= high
}
const BRACE_MARKS = /[{},]/
const spells = (part: string, name: string): boolean => {
  if (!part.includes(name.charAt(0)) && !part.includes('..')) return false // a pinned first letter is written out or a range
  if (spellsBy(part, name, braceRoles(part))) return true
  return part.includes('[') && BRACE_MARKS.test(part) && spellsBy(part, name, braceRoles(part, true)) // I1: and as members
}
const spellsBy = (part: string, name: string, [roles, closeAt]: [Uint8Array, Int32Array]): boolean => {
  const frames: number[] = [] // per open group: its start set, then the set its finished alternatives reach
  const whole = 1 << name.length
  let states = 1
  let runStart = 0
  const run = (end: number): void => {
    if (end <= runStart || states === 0) return
    for (const token of globParse.tokensOf(part.slice(runStart, end))) {
      states = advanced(states, token, name)
      if (states === 0) return
    }
  }
  for (let at = 0; at < part.length; at++) {
    const role = roles[at] ?? LITERAL
    if (role === LITERAL) continue
    run(at)
    if (role === SPLIT) {
      if ((states & whole) !== 0) return true
      states = 1 // frames are empty here
    } else if (role === OPEN) frames.push(states, 0)
    else if (role === COMMA) {
      frames[frames.length - 1] = (frames[frames.length - 1] ?? 0) | states
      states = frames[frames.length - 2] ?? 0
    } else if (role === CLOSE) {
      states |= frames.pop() ?? 0
      frames.pop()
    } else {
      const close = closeAt[at] ?? at
      const range = role === RANGE
      states = advanced(states, range ? rangeToken(part.charAt(at + 1), part.charAt(at + 4)) : '*', name, !range)
      at = close
    }
    runStart = at + 1
  }
  run(part.length)
  return (states & whole) !== 0
}

// G5: an 8.3 name spelled with classes or braces (`{dashbo~1,x}`), any `~digits` read as `~1`.
const SHORT_TAIL = /~\d+/g
const spellsShort = (lower: string, name: string, short: RegExp): boolean => {
  const shortName = `${name.slice(0, 6)}~1`
  return lower.includes('~') && short.test(shortName) && spells(lower.replace(SHORT_TAIL, '~1'), shortName)
}
// `spelled` (j452): a segment holding a class or brace may spell the name.
const named = (segment: string, [name, short]: Name, spelled = false): boolean => {
  const lower = segment.toLowerCase()
  if (lower === name || short.test(lower)) return true
  if (spelled && SPELLING.test(lower) && (spells(lower, name) || spellsShort(lower, name, short))) return true
  return WILDCARD.test(lower) && lower[0] === name[0] && globMatches(lower, name)
}
const segmentsOf = (text: string): string[] =>
  folded(text)
    .split(PATH_STOPS)
    .map(trimmedEnd)
    .filter(part => part !== '')
// Where each run of `names` (the three by default) ends in `segments`.
const mentionEnds = (segments: readonly string[], names: readonly Name[] = NAMES, spelled = false): number[] => {
  const ends: number[] = []
  for (let at = 0; at + names.length <= segments.length; at++) {
    if (names.every((name, offset) => named(segments[at + offset], name, spelled))) ends.push(at + names.length - 1)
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

export const MAX_LINE = 64 * 1024
const BACKSLASHES = /\\/g
// A path built at run time: a variable, a substitution, a brace, a join, a glob, a cmd `%VAR%` (V3: a lone `%` is not),
// an extglob group (G5; `?(` `*(` `+(` hold a glob character already).
const RUN_TIME = /[$`{+*?[]|[@!]\(|%[^%\s]+%/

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
const SPELLED_PIECE_STOPS = /[\s\u0085;|&<>()+]+/ // j452: PIECE_STOPS but `,` and brackets: a class, braces kept whole
// Review M2: a word's list items, cut at commas outside brace pairs (SPLIT), a trailing unpaired `]` dropped: the
// last item of `[R,'d[a]shboard','r[e]quests']` once quotes are dropped.
const ITEM_MARKS = /[,\]]/
const countOf = (text: string, char: string): number => text.split(char).length - 1
const listItems = (word: string): string[] => {
  const items: string[] = []
  const roles = word.includes(',') ? braceRoles(word)[0] : null
  let start = 0
  const push = (end: number): void => {
    const item = word.slice(start, end)
    items.push(item.endsWith(']') && countOf(item, ']') > countOf(item, '[') ? item.slice(0, -1) : item)
    start = end + 1
  }
  for (let at = 0; roles !== null && at < word.length; at++) if (roles[at] === SPLIT) push(at)
  push(word.length)
  return items
}
const holdsRun = (visible: string, spelled = false): boolean => {
  const segments: string[] = []
  for (const word of visible.split(spelled ? SPELLED_PIECE_STOPS : PIECE_STOPS)) pushSegments(word, segments)
  if (mentionEnds(segments, DASHBOARD_REQUESTS, spelled).length > 0) return true
  if (!spelled || !ITEM_MARKS.test(visible)) return false
  const items: string[] = [] // M2: again as list items (`os.path.join(R,'d[a]shboard','r[e]quests')`)
  for (const word of visible.split(SPELLED_PIECE_STOPS)) for (const item of listItems(word)) pushSegments(item, items)
  return mentionEnds(items, DASHBOARD_REQUESTS, true).length > 0
}
// j472: read simple extglob choices as braces. Carry positions in one fixed path, merging complete alternatives
// as in spellsBy. A separator can start a fresh run. Never join two arms, expand combinations or recurse.
const CHOICE = /@\(([^(){}\s\u0085;,&<>]+)\)/g
// Leave a literal path with unrelated choices elsewhere to the existing dot-folding pass.
const CHOSEN_NAME = /\{[^{}]*(?:dashboard|requests)/
const RUN = 'dashboard/requests'
const RUN_END = 1 << RUN.length
const RUN_SLASH = 1 << RUN.indexOf('/')
// Bit i in the mask for a letter is set when it occurs at position i. Bit zero starts a segment.
const RUN_MASKS = new Map<string, number>()
for (let i = 0; i < RUN.length; i++) {
  const letter = RUN.charAt(i)
  RUN_MASKS.set(letter, (RUN_MASKS.get(letter) ?? 0) | (1 << i))
}
const alternativeRun = (visible: string): boolean => {
  if (!visible.includes('{') && !visible.includes('@(')) return false
  const text = visible.toLowerCase()
  if (!text.includes('dashboard') || !text.includes('requests')) return false
  const normalized = text.replace(CHOICE, (all, group: string) =>
    group.includes('|') ? `{${group.replace(/\|/g, ',')}}` : all)
  for (const word of normalized.split(SPELLED_PIECE_STOPS)) {
    if (!word.includes(',') || !word.includes('dashboard') || !word.includes('requests') || !CHOSEN_NAME.test(word)) continue
    const roles = braceRoles(word)[0]
    if (!roles.includes(OPEN)) continue
    const frames: number[] = []
    let states = 1
    for (let at = 0; at < word.length; at++) {
      const char = word.charAt(at)
      if (roles[at] === OPEN) frames.push(states, 0)
      else if (roles[at] === COMMA) {
        frames[frames.length - 1] = (frames[frames.length - 1] ?? 0) | states
        states = frames[frames.length - 2] ?? 0
      } else if (roles[at] === CLOSE) {
        states |= frames.pop() ?? 0
        frames.pop()
      } else if (char === '/' || char === '\\') {
        if (states & RUN_END) return true
        states = 1 | ((states & RUN_SLASH) << 1) | (states & (RUN_SLASH << 1))
      } else {
        states = char === '=' || char === ':' ? 1 : (states & (RUN_MASKS.get(char) ?? 0)) << 1
      }
    }
    if (states & RUN_END) return true
  }
  return false
}
// Review part 2 G5: Bash's extglob groups as braces, nested ones too, in one pass: `@(a|b)` -> `{a,b}` (one arm: `a`),
// `?(a|b)` -> `{,a,b}`, `+(a|b)` -> `{a,b}*` (one arm: `a*`), `*(a|b)` -> `{,a,b}*`, `!(a|b)` -> `*`: each the same or
// more. Any other `(` kept with its `|` and `)`; an unclosed group left as written. Linear: each piece written once,
// an `!` group's dropped once.
const EXTGLOB = '?*+@!'
type Group = { kind: string; at: number; bars: number[] } // kind '': a plain `(`; at: its opening piece
const closeGroup = (pieces: string[], { kind, at, bars }: Group): void => {
  if (kind === '!') {
    pieces.length = at
    pieces.push('*')
    return
  }
  const optional = kind === '?' || kind === '*'
  const braced = optional || bars.length > 0
  for (const bar of bars) pieces[bar] = ','
  pieces[at] = optional ? '{,' : braced ? '{' : ''
  pieces.push((braced ? '}' : '') + (kind === '+' || kind === '*' ? '*' : ''))
}
const extglobAsBraces = (text: string): string => {
  if (!text.includes('(')) return text
  const pieces: string[] = []
  const groups: Group[] = []
  for (let at = 0; at < text.length; at++) {
    const char = text.charAt(at)
    const group = groups[groups.length - 1]
    if (char === '(' || (EXTGLOB.includes(char) && text.charAt(at + 1) === '(')) {
      const kind = char === '(' ? '' : char
      groups.push({ kind, at: pieces.length, bars: [] })
      pieces.push(kind === '' ? '(' : `${kind}(`)
      if (kind !== '') at++
    } else if (char === '|' && group !== undefined && group.kind !== '') {
      group.bars.push(pieces.length)
      pieces.push(char)
    } else if (char === ')' && group !== undefined) {
      groups.pop()
      if (group.kind === '') pieces.push(char)
      else closeGroup(pieces, group)
    } else pieces.push(char)
  }
  return pieces.join('')
}

// Where a program's text or an option would end a path: `of=requests/a`, `-Path:requests\a`, `open('requests/a')`.
const PARTS = /[\s\u0085'"`=:/\\(),;|&<>{}+[\]]+/
// `plain`: a part holding `*` or `?` (a glob such as a regex's `\s*`) is no name.
const GLOB_PART = /[*?]/
const nameIn = (part: string, name: Name, spelled: boolean, plain: boolean): boolean =>
  !(plain && GLOB_PART.test(part)) && named(trimmedEnd(part), name, spelled)
const holdsPart = (text: string, name: Name, plain = false): boolean =>
  text.split(PARTS).some(part => nameIn(part, name, false, plain))
// j452: parts keeping `[ ] { } ,` whole; one holding a glob, class or brace may name it (named: classes, braces, a `?`
// from posixClassesAsAny), whole or as list items (M2: a closing bracket left on the last).
const SPELLED_PARTS = /[\s\u0085'"`=:/\\();|&<>+]+/
const spelledPartNames = (part: string, name: Name, plain: boolean): boolean =>
  nameIn(part, name, true, plain) ||
  (ITEM_MARKS.test(part) && listItems(part).some(item => item !== part && nameIn(item, name, true, plain)))
const holdsSpelledPart = (text: string, name: Name, plain = false): boolean =>
  SPELLED_GLOB_CHAR.test(text) &&
  text.split(SPELLED_PARTS).some(part => SPELLED_GLOB_CHAR.test(part) && spelledPartNames(part, name, plain))
// Bash heredoc bodies, by lines, as [outside, bodies]: a `<<` or `<<-` (not `<<<`) and its word (quotes hidden by then,
// a leading `\` dropped); a body ends at a line whose trimmed text is the word. Unterminated: no body (all outside).
// Pure text: a `<<` inside a quote reads as a marker too; a body only narrows the `session-roles` glob (lineVerdict).
const HEREDOC_WORD = /(?<!<)<<(?!<)-?[ \t]*\\?([A-Za-z0-9_][A-Za-z0-9_.-]*)/g
const heredocSplit = (text: string): [string, string] => {
  if (!text.includes('<<')) return [text, '']
  const lines = text.split('\n')
  const inBody = new Uint8Array(lines.length)
  let words: string[] = []
  let start = 0
  lines.forEach((line, at) => {
    if (words.length === 0) {
      words = [...line.matchAll(HEREDOC_WORD)].map(match => match[1] ?? '')
      start = at + 1
    } else if (line.trim() === words[0]) {
      inBody.fill(1, start, at)
      words.shift()
      start = at + 1
    }
  })
  const outside: string[] = []
  const bodies: string[] = []
  lines.forEach((line, at) => (inBody[at] === 1 ? bodies : outside).push(line))
  return [outside.join('\n'), bodies.join('\n')]
}
// j449: a glob right before `=` or `:` names no folder: the name would hold that character (a regex's `\s*=`, `\s*:`).
// Marked on the text with quotes kept, so a string ending there (`{'.claude/s*': x}`) still counts. The mark leads, so
// `named` turns the part down on its first character, unparsed. Linear: one split, skipped without both kinds.
const NAME_ENDS = /([\s\u0085'"`=:/\\(),;|&<>{}+[\]^\u2018-\u201f]+)/ // PARTS, the caret, smart quotes; captured
const GLOB_CHAR = /[*?]/ // `[` is a stop: a piece holds no class
// j452: the same on parts keeping `[ ] { } ,` whole, for a glob, class or brace (`s[e]ssion-roles=`).
const SPELLED_NAME_ENDS = /((?:[\s\u0085'"`=:/\\();|&<>+\u2018-\u201f]|(?<!\[)\^)+)/ // M3: a caret opening a class kept
const SPELLED_GLOB_CHAR = /[*?[{]/
const SPELLED_HIDDEN = /['"`\u2018-\u201f]|(?<!\[)\^/g // HIDDEN but a caret opening a class: Bash's negation (`[^x]`)
const NAME_END_CHAR = /[=:]/
const NOT_A_NAME = '\u0000'
const globsBeforeStopsMarked = (joined: string, ends = NAME_ENDS, glob = GLOB_CHAR): string => {
  if (!glob.test(joined) || !NAME_END_CHAR.test(joined)) return joined
  const pieces = joined.split(ends)
  for (let at = 0; at + 1 < pieces.length; at += 2) {
    const stop = pieces[at + 1]?.charAt(0)
    if ((stop === '=' || stop === ':') && glob.test(pieces[at] ?? '')) pieces[at] = NOT_A_NAME + pieces[at]
  }
  return pieces.join('')
}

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
  return !BREAKS.test(trimmedLine) && pipelineReads(trimmedLine.replace(HIDDEN, ''), insideFolder)
}
// Plain reads chained (the request folder only): commands cut at `&&`, `||`, `;`, each a plain read; no other BREAKS
// character, no lone `&`. No cd: a persisted cd would move later calls into the folder.
const CHAIN_BREAKS = /[<>`(){}\r\n]/
const CHAIN_STOPS = /&&|\|\||;/
const readOnlyChain = (raw: string, insideFolder: boolean): boolean => {
  const trimmedLine = raw.trim()
  if (CHAIN_BREAKS.test(trimmedLine)) return false
  const commands = trimmedLine.replace(HIDDEN, '').split(CHAIN_STOPS)
  if (commands.some(command => command.includes('&'))) return false
  return commands.every(command => pipelineReads(command, insideFolder))
}
const pipelineReads = (line: string, insideFolder: boolean): boolean => {
  const stages = line.split('|')
  if (insideFolder && stages.length > 1) return false
  return stages.every((stage, at) => {
    const [first, ...words] = stage.trim().split(BLANKS)
    const program = cmdName(first)
    if (program === '' || words.some(word => OUTPUT_OPTION.test(word))) return false
    if (at === 0) return reads(program, words)
    return (
      FILTERS.has(program) &&
      !words.some(
        word => PATH_WORD.test(word) || holdsPart(word, REQUESTS_NAME) || holdsSpelledPart(word, REQUESTS_NAME),
      )
    )
  })
}

// Pi's budget file (header). `pi` and the state folders have no 8.3 name: NO_SHORT never matches.
const NO_SHORT = /(?!)/
const MODELS_NAME: Name = ['models.json', /^models~\d+\.jso$/]
const PI_NAME: Name = ['pi', NO_SHORT]
const STATE_NAMES: readonly Name[] = [['sinter', NO_SHORT], ['cide', NO_SHORT]]
const BUDGET_ROWS: readonly (readonly Name[])[] = STATE_NAMES.map(state => [state, PI_NAME, MODELS_NAME])
const STATE_ROWS: readonly (readonly Name[])[] = STATE_NAMES.map(state => [state, PI_NAME])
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
// I1: a path as the plain one Windows opens: a `\\?\`, `\\?\UNC\`, `//?/` or `\\.\` prefix dropped (`\\?\UNC\` a
// share); any host's admin share (`\\host\D$\`) as `D:\` (j509, G12 FR-M1's gap: the loopback range, `::1`,
// this machine's name; no host list to miss one; another machine's: a false refusal only); an NTFS stream after
// the last name (`:x`, `::$DATA`) dropped.
const DEVICE_PREFIX = /^[/\\]{2}[?.][/\\]/
const UNC_PREFIX = /^unc[/\\]/i
const ADMIN_SHARE = /^[/\\]{2}[^/\\]+[/\\]([a-z])\$(?=[/\\]|$)/i
const DRIVE = /^[a-z]:/i
const plainPath = (path: string): string => {
  let text = path
  const device = DEVICE_PREFIX.exec(text)
  if (device) {
    text = text.slice(device[0].length)
    const unc = UNC_PREFIX.exec(text)
    if (unc) text = `//${text.slice(unc[0].length)}`
  }
  text = text.replace(ADMIN_SHARE, '$1:')
  const nameAt = Math.max(text.lastIndexOf('/'), text.lastIndexOf('\\')) + 1
  const stream = text.indexOf(':', nameAt === 0 && DRIVE.test(text) ? 2 : nameAt)
  return stream >= 0 ? text.slice(0, stream) : text
}

// The file tools: `path` raw and resolved against the session's folder; `state`: PI_STATE_ENV's value (unset: null,
// undefined or empty, as pi_state_dir).
export const budgetFile = (
  cwd: string | null,
  home: string | undefined,
  path: string,
  state: string | null | undefined,
): string | null => {
  const plainForms = (raw: string): string[] =>
    [raw, resolvePath(cwd, raw, home)].filter(given).map(form => plainPath(form))
  const forms = plainForms(plainPath(path)).map(segmentsOf)
  const folders = given(state) ? plainForms(plainPath(state)).map(segmentsOf) : []
  const hit = forms.some(form => holdsBudgetRow(form) || folders.some(folder => inStateFolder(form, folder)))
  return hit ? budgetFileRefusal(path) : null
}
// The shell half (header). Its own word split: `[ ] { } ,` kept, so classes and braces survive.
const BUDGET_WORD_STOPS = /[\s\u0085;|&<>()+]+/
const MAYBE_MODELS = /models|[*?[{]/i // no unit can be `models.json` without one: most lines skip the units
const LIST_STOPS = /[[\]{},]+/
// N1: each bracket class holding a POSIX member (`[:name:]`, `[=x=]`, `[.x.]`), negated or not, as `?`, before
// `:`/`=` cut the word (a class matches one character: may only add refusals). An unclosed class stays as is.
// Linear: a member's end from one backward table per kind; a failed scan marks its plain positions, so a later scan
// reaching one fails at once (from a plain position every scan goes on alike).
const MEMBER_KINDS = ':=.'
const posixClassesAsAny = (word: string): string => {
  if (!word.includes('[')) return word
  const length = word.length
  const memberEnds = [...MEMBER_KINDS].map(kind => {
    const next = new Int32Array(length + 1).fill(-1) // first `kind]` at or after each index
    for (let at = length - 2; at >= 0; at--)
      next[at] = word.charAt(at) === kind && word.charAt(at + 1) === ']' ? at : (next[at + 1] ?? -1)
    return next
  })
  const failed = new Uint8Array(length)
  // End (after `]`) of the class opening at `start` and whether it holds a member; -1 when unclosed.
  const classEnd = (start: number): [number, boolean] => {
    let at = start + 1
    if (word.charAt(at) === '!' || word.charAt(at) === '^') at++
    if (word.charAt(at) === ']') at++
    let member = false
    const visited: number[] = []
    while (at < length && failed[at] === 0) {
      visited.push(at)
      const char = word.charAt(at)
      if (char === ']') return [at + 1, member]
      const kind = char === '[' && at + 1 < length ? MEMBER_KINDS.indexOf(word.charAt(at + 1)) : -1
      const close = kind >= 0 ? (memberEnds[kind]?.[at + 2] ?? -1) : -1
      if (close >= 0) {
        member = true
        at = close + 2
      } else at++
    }
    for (const position of visited) failed[position] = 1
    return [-1, false]
  }
  const kept: string[] = []
  let at = 0
  while (at < length) {
    const [end, member] = word.charAt(at) === '[' ? classEnd(at) : [-1, false]
    if (end < 0) kept.push(word.charAt(at++))
    else {
      kept.push(member ? '?' : word.slice(at, end))
      at = end
    }
  }
  return kept.join('')
}
// Bash's brace expansion: each outermost `{...}` holding `,` or `..` as `*`, a glob matching every name it makes.
// Linear: the pairs by one stack, the marks by a running count.
const bracesAsStar = (segment: string): string => {
  if (!segment.includes('{')) return segment
  const closeAt = new Int32Array(segment.length).fill(-1)
  const marks = new Int32Array(segment.length + 1) // `,` or `..` starting before each index
  const opened: number[] = []
  for (let at = 0; at < segment.length; at++) {
    const char = segment.charAt(at)
    const open = char === '}' ? opened.pop() : undefined
    if (char === '{') opened.push(at)
    else if (open !== undefined) closeAt[open] = at
    const mark = char === ',' || (char === '.' && segment.charAt(at + 1) === '.')
    marks[at + 1] = (marks[at] ?? 0) + (mark ? 1 : 0)
  }
  const kept: string[] = []
  for (let at = 0; at < segment.length; at++) {
    const close = closeAt[at] ?? -1
    if (close >= 0 && (marks[close] ?? 0) > (marks[at + 1] ?? 0)) {
      kept.push('*')
      at = close
    } else kept.push(segment.charAt(at))
  }
  return kept.join('')
}
// A unit and the names it can be: the name, its 8.3 name, or a glob that can match it (one parse: globMatcher).
// `segment`: its segment's place in the reading; a whole unit and its pieces share one.
type Unit = {
  readonly word: number
  readonly segment: number
  readonly wild: boolean
  readonly state: boolean
  readonly pi: boolean
  readonly models: boolean
}
const unitOf = (text: string, word: number, segment: number): Unit => {
  const lower = text.toLowerCase()
  const wild = WILDCARD.test(lower)
  const matches = wild ? globMatcher(lower) : null
  const can = ([name, short]: Name): boolean => lower === name || short.test(lower) || (matches?.(name) ?? false)
  return { word, segment, wild, state: STATE_NAMES.some(can), pi: can(PI_NAME), models: can(MODELS_NAME) }
}
// A reading's units two ways, `.` and `..` folded within each word: each segment whole, braces as `*` (`model[s].json`,
// `models.{json,x}`), and each segment cut at `[ ] { } ,` (`{models.json,x}`, `os.environ[X],models.json`).
const unitsOf = (visible: string): [Unit[], Unit[]] => {
  const whole: Unit[] = []
  const pieces: Unit[] = []
  visible.split(BUDGET_WORD_STOPS).forEach((text, word) => {
    const segments: string[] = []
    pushSegments(posixClassesAsAny(text), segments)
    for (const segment of segments) {
      const place = whole.length
      whole.push(unitOf(bracesAsStar(segment), word, place))
      for (const piece of segment.split(LIST_STOPS)) {
        const part = trimmedEnd(piece)
        if (part !== '') pieces.push(unitOf(part, word, place))
      }
    }
  })
  return [whole, pieces]
}
// A list's units that can be `models.json`: in all, and per segment.
type ModelsCount = { readonly all: number; readonly bySegment: Int32Array }
const modelsCount = (units: readonly Unit[], segments: number): ModelsCount => {
  const bySegment = new Int32Array(segments)
  for (const unit of units) if (unit.models) bySegment[unit.segment] = (bySegment[unit.segment] ?? 0) + 1
  return { all: bySegment.reduce((sum, count) => sum + count, 0), bySegment }
}
// F5: `sinter` or `cide` then `pi` (in one word, or across words when both are plain names: `'sinter', 'pi'`), and a
// unit that can be `models.json` elsewhere in the reading: another unit of the run's list, or one of the other list in
// neither of the run's segments. A wildcard (`*`, a brace group) stands for one name: `src/{a,b}/{c,d}` runs. Linear.
const listRun = (units: readonly Unit[], own: ModelsCount, other: ModelsCount): boolean => {
  const otherIn = (segment: number): number => other.bySegment[segment] ?? 0
  return units.some((unit, at) => {
    const next = units[at + 1]
    if (next === undefined || !unit.state || !next.pi || (next.word !== unit.word && (unit.wild || next.wild)))
      return false
    const ownLeft = own.all - Number(unit.models) - Number(next.models)
    const otherLeft = other.all - otherIn(unit.segment) - (next.segment === unit.segment ? 0 : otherIn(next.segment))
    return ownLeft > 0 || otherLeft > 0
  })
}
const namesStateRun = ([whole, pieces]: readonly [Unit[], Unit[]]): boolean => {
  const wholeCount = modelsCount(whole, whole.length)
  const piecesCount = modelsCount(pieces, whole.length)
  return listRun(whole, wholeCount, piecesCount) || listRun(pieces, piecesCount, wholeCount)
}
// A line naming the budget file: a unit that can be `models.json` and the state folder (a run, judged per reading,
// `\` kept, dropped or as bash unescapes; PI_STATE_ENV or the session's folder in a state folder: anywhere). Linear.
const namesBudgetFile = (visible: string, unslashed: string, bash: string, cwd: string | null): boolean => {
  const texts = [...new Set([visible, unslashed, bash])]
  if (!texts.some(text => MAYBE_MODELS.test(text))) return false
  const readings = texts.map(unitsOf)
  if (!readings.some(reading => reading.some(units => units.some(unit => unit.models)))) return false
  if (PI_STATE_WORD.test(visible) || readings.some(namesStateRun)) return true
  return cwd !== null && STATE_ROWS.some(row => mentionEnds(segmentsOf(cwd), row).length > 0)
}

// A regex call's raw string (`re.sub(r'\*\*', ...)`, any `re.<fn>(`, blanks allowed): a `\` before a regex metachar,
// at the literal's start or right after another such escape, is no separator: the pair reads as ESCAPED, no name, no
// wildcard. Any other `\` stays a separator, and every `\` of any other literal (`base + r'\*\*\x'`, `$r'\*'`,
// `glob(pattern=r'\*')`). Linear: one scan, each literal once.
const RAW_OPEN = /(?<![A-Za-z0-9_.])re\.[A-Za-z_]+\([ \t]*(?:[bBfF]?[rR]|[rR][bBfF])(?=['"])/g
const REGEX_META = '*.+?()[]{}|^$\\'
const ESCAPED = '\u0001'
const rawEscapesRead = (text: string): string => {
  if (!text.includes('\\')) return text
  const kept: string[] = []
  let from = 0
  RAW_OPEN.lastIndex = 0
  for (let open = RAW_OPEN.exec(text); open !== null; open = RAW_OPEN.exec(text)) {
    const quoteAt = open.index + open[0].length
    const quote = text.charAt(quoteAt)
    const closing = text.startsWith(quote.repeat(3), quoteAt) ? quote.repeat(3) : quote
    const body: string[] = []
    let at = quoteAt + closing.length
    let leading = true // at the literal's start or right after an escape
    while (at < text.length && !text.startsWith(closing, at) && (closing.length === 3 || text.charAt(at) !== '\n')) {
      const char = text.charAt(at)
      const next = text.charAt(at + 1)
      if (char === '\\' && next !== '' && leading && REGEX_META.includes(next)) body.push(ESCAPED)
      else body.push(char === '\\' ? char + next : char)
      leading = char === '\\' && leading && next !== '' && REGEX_META.includes(next)
      at += char === '\\' ? 2 : 1
    }
    if (!text.startsWith(closing, at)) continue // unterminated: read as is
    kept.push(text.slice(from, quoteAt + closing.length), body.join(''))
    from = at
    RAW_OPEN.lastIndex = at + closing.length
  }
  kept.push(text.slice(from))
  return kept.join('')
}

// j452: names spelled with classes or braces, on parts keeping them whole, marked as j449's; review I1: again with each
// class holding a POSIX member as `?` (posixClassesAsAny), whose `:` or `=` would cut the part (`s[[:alpha:]]ssion`).
const spelledReadings = (joined: string): string[] => {
  const texts: string[] = []
  const posix = posixClassesAsAny(joined)
  for (const source of posix === joined ? [joined] : [joined, posix]) {
    const text = globsBeforeStopsMarked(source, SPELLED_NAME_ENDS, SPELLED_GLOB_CHAR).replace(SPELLED_HIDDEN, '')
    const unslashed = text.replace(BACKSLASHES, '')
    texts.push(text, ...(unslashed === text ? [] : [unslashed]))
  }
  return texts
}

// `cat` writing a quoted heredoc to a plain file path, and nothing else in the call, puts file text where
// the Write tool could (which judges the path only): the header line alone is then judged, so a target or a session in
// the folder is still refused. Anything else comes back whole, and every call of another shell (PowerShell has no
// heredoc: the body lines are commands). DATA_TARGET takes no `$`, `(`, quote or backslash; no `..`, `//` or `/./` and
// no root but a drive, /tmp or `~/` (so no /dev, /proc, pipe or host); nothing holding `models` (the budget file,
// which a relative path from its folder would write unnamed).
const DATA_TARGET = String.raw`>{1,2}[ \t]*(?![-&])(?![^ \t<]*(?:\.\.|//|/\./|[Mm][Oo][Dd][Ee][Ll][Ss]))` +
  String.raw`(?:[A-Za-z]:/|/[A-Za-z]/|/tmp/|~/)?(?![/~])[A-Za-z0-9_./:~-]+`
const DATA_MARK = String.raw`<<[ \t]*(['"])(?<end>\w+)\1`
const DATA_HEADERS = [
  new RegExp(String.raw`^[ \t]*cat[ \t]+${DATA_MARK}[ \t]*${DATA_TARGET}[ \t]*$`),
  new RegExp(String.raw`^[ \t]*cat[ \t]*${DATA_TARGET}[ \t]*<<[ \t]*(['"])(?<end>\w+)\1[ \t]*$`),
]
const fileTextHeader = (command: string): string => {
  if (command.includes('\r')) return command
  const lines = command.replace(/\n+$/, '').split('\n')
  const header = lines[0] ?? ''
  const end = DATA_HEADERS.map(pattern => pattern.exec(header)?.groups?.['end']).find(found => found !== undefined)
  // the first line that is the delimiter ends the heredoc: it must be the call's last
  return end !== undefined && lines.indexOf(end, 1) === lines.length - 1 ? header : command
}

// G11 for a shell line (header): needs no parse, so judgeCommand runs it before one. cwd: the session's folder
// (command.ts folder), null when unknown. G5: again with extglob groups as braces; only adds refusals. The budget half
// reads raw strings' regex escapes first (rawEscapesRead), then the groups: an escaped `\*(` opens none.
export const requestsLine = (command: string, cwd: string | null, shell?: 'bash' | 'powershell'): string | null => {
  const raw = shell === 'bash' ? fileTextHeader(command) : command
  const escaped = rawEscapesRead(raw)
  const said = lineVerdict(raw, raw, escaped, cwd)
  if (said !== null) return said
  const braced = extglobAsBraces(raw)
  const bracedEscaped = extglobAsBraces(escaped)
  return braced === raw && bracedEscaped === escaped ? null : lineVerdict(raw, braced, bracedEscaped, cwd)
}
// `text`: the line as read (raw, or extglobAsBraces's); `budgetText`: the same for the budget half. The refusal shows
// `raw` and plain reads judge it.
const lineVerdict = (raw: string, text: string, budgetText: string, cwd: string | null): string | null => {
  const joined = text.replace(CONTINUATION, '')
  const visible = joined.replace(HIDDEN, '')
  const budget = budgetRun(visible)
  if (budget) return budget
  const unslashed = visible.replace(BACKSLASHES, '')
  const budgetJoined = budgetText === text ? joined : budgetText.replace(CONTINUATION, '')
  const budgetVisible = budgetJoined === joined ? visible : budgetJoined.replace(HIDDEN, '')
  const budgetNamed = namesBudgetFile(
    budgetVisible,
    budgetVisible.replace(BACKSLASHES, ''),
    unquoted(budgetJoined.split('\r').join('')),
    cwd,
  )
  if (budgetNamed && !plainRead(raw, false)) return budgetFileLineRefusal(raw)
  const marked = globsBeforeStopsMarked(joined) // the folder's clauses (j449)
  const names = marked === joined ? visible : marked.replace(HIDDEN, '')
  const namesUnslashed = marked === joined ? unslashed : names.replace(BACKSLASHES, '')
  const spelledTexts = SPELLING.test(visible) ? spelledReadings(joined) : []
  const spelledPart = (name: Name): boolean => spelledTexts.some(text => holdsSpelledPart(text, name))
  const requestsPart =
    holdsPart(names, REQUESTS_NAME) || holdsPart(namesUnslashed, REQUESTS_NAME) || spelledPart(REQUESTS_NAME)
  if (requestsPart && raw.length > MAX_LINE) return lineRefusal(raw)
  const insideFolder = inFolder(cwd)
  // In a heredoc body a `session-roles` glob (a regex's `\s*`) counts only with a `dashboard` or `requests` part.
  const firmRoles = (text: string, spelled: boolean): boolean => {
    const [outside, bodies] = heredocSplit(text)
    const holds = spelled ? holdsSpelledPart : holdsPart
    return holds(outside, ROLES_NAME) || holds(bodies, ROLES_NAME, true)
  }
  const roles =
    firmRoles(names, false) ||
    firmRoles(namesUnslashed, false) ||
    spelledTexts.some(text => firmRoles(text, true)) ||
    (cwd !== null && segmentsOf(cwd).some(segment => named(segment, ROLES_NAME))) ||
    ((holdsPart(names, ROLES_NAME) || holdsPart(namesUnslashed, ROLES_NAME) || spelledPart(ROLES_NAME)) &&
      (requestsPart ||
        holdsPart(names, DASHBOARD_NAME) ||
        holdsPart(namesUnslashed, DASHBOARD_NAME) ||
        spelledPart(DASHBOARD_NAME)))
  const mentioned =
    insideFolder ||
    holdsRun(names) ||
    holdsRun(namesUnslashed) ||
    spelledTexts.some(text => holdsRun(text, true)) ||
    (roles && (requestsPart || RUN_TIME.test(raw))) ||
    alternativeRun(names)
  return mentioned && !readOnlyChain(raw, insideFolder) ? lineRefusal(raw) : null
}
