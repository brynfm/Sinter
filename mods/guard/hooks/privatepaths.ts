// G12 (j248 S1 T20; plan R14; Rulings F0, F1, F8): a shell command naming a path the user marked private, or writing
// a file that holds the marks, is refused. sessions.py writes the list (sessions_trust_floor.write_guard_paths):
// `<CLAUDE_CONFIG_DIR or ~/.claude>/sinter/guard-paths.json` `{marked, writeProtected}`, absolute `/` globs. register.ts
// reads it and calls this on the parser's output once judgeCommand let the command through (command.ts and its Pi
// copies untouched: Pi's G12 is S2). No list, or an empty one: off. Pure: no disk, no `$`.
// Coverage (as outside_hook_privacy.matches): a path is covered when it or a folder above it matches an entry; `*` and
// `?` within a name, `[...]` classes (`!` or `^` negates), `**` any names. A drive path folds case (Windows), every path
// on macOS (`fold`, register.ts), and a drive path's names drop trailing dots and blanks, as Windows does.
// Each simple command is judged on its own (parse: `bash -c`, `$(...)` too): its words past the program, and the pieces
// a quote, bracket, `=`, `@` or blank splits a word into (`python -c "open('x')"`), an option's attached value
// (`-ofile`), resolved in its folder and, as a `cd` may fail, in the session's (fix 1, M2). A command running
// `sessions.py privacy ...` is exempt when it is the installed or a repo's sessions.py (privacyverb.ts); its neighbours
// are not.
// - marked: a word naming a covered path, whatever the program.
// - writeProtected: a word naming a covered path, unless the program only reads (READERS, git's GIT_READS) and the
//   word is no option's value; a delete or move (DESTROYERS) of a folder holding one.
// - Redirects (privateredirects.ts): files outside quotes, comments and heredoc bodies, and in nested shell scripts;
//   each resolved in every folder the line runs in.
// - A `cmd /c` script's words as cmd hands them on (`^` dropped; j509), judged as `cmd`'s own.
// - A wildcard in a word's last name (fix 1, I3): when it could meet an entry, the folder's names are needed; the
//   judgement answers `{ list }`, register.ts lists those folders and judges again with `listings`. Refused only when
//   a listed name the wildcard matches is covered (Bash's `*` skips dot names), or the folder could not be listed or
//   holds over LIST_MAX names.
// Linear (fix 1, I2): each folder's match states are worked out once (Spot), a word walks only its own names. Bounds
// fail closed (TOO_MANY): folders summed per line, redirect files x folders, wildcard folders listed, glob work.
// A name past 255 characters or a path past 32767 exists on no disk: unjudged.
// A line holding a CR is judged again with every CR dropped (Git Bash drops them; j509).
// A bash word is judged also in each spelling its brace groups make (braces.ts; j509 G3).
// Best effort (spec D3 Reach): a word built at run time (`$X/...`), a wildcard before the last name (`**`), a recursive
// search, words in a heredoc body, an 8.3 name, a copy into a folder holding a guarded file pass.

import { cmdName, parse, resolvePath, type Command, type Parsed, type Shell } from './shell.ts'
import { WILDCARD } from './claudefiles.ts'
import { cmdCommands, redirectTargets, scanScript, scriptOf } from './privateredirects.ts'
import { braceSpellings, literalReadings } from './braces.ts'
import { privacyHint, privacyVerb } from './privacyverb.ts'

export { redirectTargets } from './privateredirects.ts'
export type GuardPaths = { marked: string[]; writeProtected: string[] }
export type Listing = readonly string[] | null // a folder's entry names; null: it could not be listed
export type Wanted = { list: string[] } // folders whose names the judgement needs
// config: the Claude config folder, absolute (configDirOf): its skills/sessions/sessions.py is exempt.
export type Options = { shell: Shell; fold?: boolean; listings?: ReadonlyMap<string, Listing>; config?: string | null }

export const LIST_MAX = 10_000
const MAX_NAME_CHARS = 255 // NTFS, ext4, APFS: no longer name
const MAX_PATH_CHARS = 32_767 // Windows' longest path; Linux PATH_MAX is 4096
const MAX_FOLDER_CHARS = 200_000 // each command's folder, summed over a line
const MAX_PAIR_CHARS = 200_000 // relative redirect files x the line's folders, in characters, when there are several
const MAX_LISTED = 32 // folders listed for wildcard words, per line
const MAX_GLOB_WORK = 4_000_000 // wildcard x listed name characters matched, per line
const MAX_BRACE_CHARS = 200_000 // brace expansion spellings, per line (braces.ts)
const READINGS_MAX = 8 // a word's brace characters whose every quoting is judged (2^8 readings; FR-I2)
const UNQUOTED_LINE = /^[^'"\\`$]*$/ // no character of the line quoted, escaped or substituted

const SHOWN_MAX = 200
const shown = (text: string) => (text.length > SHOWN_MAX ? `${text.slice(0, SHOWN_MAX)}...` : text)
export const markedRefusal = (word: string): string =>
  `guard G12: \`${shown(word)}\` names a path marked private (a project's .claude/privacy.json): Claude reads no ` +
  'marked file, by shell or file tool. Only the user lowers or removes a mark, from their own terminal; nothing to work around.'
export const protectedRefusal = (word: string): string =>
  `guard G12: \`${shown(word)}\` writes a file that holds privacy marks (a project's .claude/privacy.json or ` +
  ".sinter-project, Sinter's guard list, high-water or Pi handoff state): only sessions.py writes them " +
  '(`sessions.py privacy mark` adds a mark); nothing to work around.'
export const expandedRefusal = (word: string, name: string, marked: boolean): string =>
  `guard G12: the wildcard in \`${shown(word)}\` matches \`${shown(name)}\`, ` +
  (marked ? 'a path marked private (a project\'s .claude/privacy.json)' : 'which holds privacy marks (only sessions.py writes them)') +
  '. Name the files you need instead, leaving that one out; only the user lowers or removes a mark.'
export const unlistedRefusal = (word: string): string =>
  `guard G12: the wildcard in \`${shown(word)}\` could match a path marked private and its folder could not be listed ` +
  `(or holds over ${LIST_MAX} names) to check: name the files you need instead of a wildcard.`
export const unpairedRefusal = (word: string): string =>
  `guard G12: \`${shown(word)}\` has too many braces and commas to tell how bash pairs them on a line with quotes, ` +
  'escapes or substitutions: write the names out, or split the brace group.'
export const TOO_MANY =
  'guard G12: this line has too many folders, redirects, wildcard folders or wildcard matches to check for marked paths; split it into shorter commands.'

class Refused {
  readonly reason: string
  constructor(reason: string) {
    this.reason = reason
  }
}

// ---- The list's file and shape.

const GUARD_PATHS = 'sinter/guard-paths.json'
const TRAILING_SLASHES = /\/+$/
const absolute = (raw: string, home?: string) =>
  resolvePath(null, raw, home, (raw.startsWith('~') ? (home ?? '') : raw).startsWith('/'))

// Ruling F8: `<CLAUDE_CONFIG_DIR or home/.claude>`, no trailing `/`, from raw values as the host gives them; null: no
// home either.
export const configDirOf = (config: string | null | undefined, home: string | null | undefined): string | null => {
  const at = home ? absolute(home) : null
  const root = (config ? absolute(config, at ?? undefined) : null) ?? (at === null ? null : `${at.replace(TRAILING_SLASHES, '')}/.claude`)
  return root === null ? null : root.replace(TRAILING_SLASHES, '')
}

// The guard list: `<config>/sinter/guard-paths.json`.
export const guardPathsFile = (config: string | null | undefined, home: string | null | undefined): string | null => {
  const root = configDirOf(config, home)
  return root === null ? null : `${root}/${GUARD_PATHS}`
}

// The list's two arrays, strings only, and the fields that are no array (read as empty; review F3: register.ts logs
// them); null: no JSON object (register.ts: off, logged).
export const guardListOf = (text: string): { paths: GuardPaths; odd: string[] } | null => {
  let data: unknown
  try {
    data = JSON.parse(text)
  } catch {
    return null
  }
  if (typeof data !== 'object' || data === null || Array.isArray(data)) return null
  const fields = data as Record<string, unknown>
  const strings = (value: unknown) =>
    Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string' && item !== '') : []
  const odd = (['marked', 'writeProtected'] as const).filter(name => !Array.isArray(fields[name]))
  return { paths: { marked: strings(fields.marked), writeProtected: strings(fields.writeProtected) }, odd }
}
export const guardPathsOf = (text: string): GuardPaths | null => guardListOf(text)?.paths ?? null

// ---- Names as tokens: a character test, or `*` (any run of characters).

type CharTest = { test: (char: string) => boolean; char?: string }
type Token = CharTest | '*'
const ANY_NAMES = '**'
type Name = Token[] | typeof ANY_NAMES
const ANY_CHAR: CharTest = { test: () => true }
const literal = (char: string): CharTest => ({ test: other => other === char, char })

// `[...]` with a `]` at least two on (outside_hook_privacy._segment_regex); ranges by code point.
const classOf = (inner: string): CharTest => {
  const negated = inner[0] === '!' || inner[0] === '^'
  const body = negated ? inner.slice(1) : inner
  const members: [string, string][] = []
  for (let at = 0; at < body.length; at++) {
    if (body[at + 1] === '-' && at + 2 < body.length) {
      members.push([body[at], body[at + 2]])
      at += 2
    } else members.push([body[at], body[at]])
  }
  return { test: char => negated !== members.some(([low, high]) => char >= low && char <= high) }
}

const globTokens = (name: string): Token[] => {
  const out: Token[] = []
  for (let at = 0; at < name.length; at++) {
    const char = name[at]
    const close = char === '[' ? name.indexOf(']', at + 2) : -1
    if (char === '*') {
      if (out[out.length - 1] !== '*') out.push('*')
    } else if (char === '?') out.push(ANY_CHAR)
    else if (close > 0) {
      out.push(classOf(name.slice(at + 1, close)))
      at = close
    } else out.push(literal(char))
  }
  return out
}
const literalTokens = (name: string): Token[] => [...name].map(literal)

// Two characters one string can hold at once: a literal against the other's test; two classes are taken to meet.
const compatible = (a: CharTest, b: CharTest) =>
  a.char !== undefined ? b.test(a.char) : b.char !== undefined ? a.test(b.char) : true

// Can one name match both token lists? meets[i][j]: the tails a[i..] and b[j..] can.
const meet = (a: Token[], b: Token[]): boolean => {
  if (!a.includes('*') && !b.includes('*')) {
    // No star: one character each, in step (most names: literal against literal).
    return a.length === b.length && a.every((x, at) => compatible(x as CharTest, b[at] as CharTest))
  }
  const width = b.length + 1
  const meets = new Uint8Array((a.length + 1) * width)
  for (let i = a.length; i >= 0; i--) {
    for (let j = b.length; j >= 0; j--) {
      const x = a[i]
      const y = b[j]
      let can: boolean
      if (i === a.length && j === b.length) can = true
      else if (x === '*' || y === '*') {
        can =
          (x === '*' && meets[(i + 1) * width + j] === 1) || // a's star holds nothing
          (y === '*' && meets[i * width + j + 1] === 1) || // b's star holds nothing
          (x === '*' && y !== undefined && y !== '*' && meets[i * width + j + 1] === 1) || // a's star holds b's char
          (y === '*' && x !== undefined && x !== '*' && meets[(i + 1) * width + j] === 1) // b's star holds a's char
      } else can = x !== undefined && y !== undefined && compatible(x, y) && meets[(i + 1) * width + j + 1] === 1
      meets[i * width + j] = can ? 1 : 0
    }
  }
  return meets[0] === 1
}

// ---- Entries as one matcher: a state is the entry positions still open after a path's names, and the kinds of
// entry already matched (a folder above matched: all below is covered).

const MARKED = 1
const GUARDED = 2
type State = { live: number[]; hits: number }
type Machine = { names: Name[][]; kinds: number[]; entry: number[]; index: number[]; start: State }

const DRIVE = /^[a-z]:(?:\/|$)/i
const DRIVE_PREFIX = /^[a-z]:/i
const TRAILING_DOTS = /[. ]+$/
const BACKSLASH = String.fromCharCode(92)

// Bash's `{a,b}`, `{1..3}` read as a wildcard: the outermost `{...}` holding a `,` or `..` at any depth becomes `*`
// whole (j509 G3: collapsing only the inner group left `{salary.xlsx,*}` literal, naming nothing). Linear: braces
// paired by one stack, marks counted by prefix (fix 2, N1: the regex it replaces backtracked quadratically on `{,,,`
// with no `}`); an unpaired `{` stays literal. Runs before the path length bound: `data/{salary.xlsx,<40 000 x>}`
// names `data/salary.xlsx`.
const bracesAsWildcards = (word: string): string => {
  if (!word.includes('{')) return word
  const closeOf = new Map<number, number>()
  const opens: number[] = []
  const marks = [0] // marks[at]: the `,` and `..` starting before `at`
  for (let at = 0; at < word.length; at++) {
    const char = word[at]
    if (char === '{') opens.push(at)
    else if (char === '}' && opens.length > 0) closeOf.set(opens.pop() as number, at)
    marks.push(marks[at] + (char === ',' || (char === '.' && word[at + 1] === '.') ? 1 : 0))
  }
  let out = ''
  for (let at = 0; at < word.length; at++) {
    const close = word[at] === '{' ? closeOf.get(at) : undefined
    if (close !== undefined && marks[close] > marks[at + 1]) {
      out += '*'
      at = close
    } else out += word[at]
  }
  return out
}

const stripSlashes = (path: string) => {
  let end = path.length
  while (end > 0 && path[end - 1] === '/') end--
  return path.slice(0, end)
}
// A path's name as matched: folded (drive path, or `fold`); a drive path's trailing dots and blanks dropped.
const nameOf = (raw: string, index: number, fold: boolean, windows: boolean): string => {
  const name = fold ? raw.toLowerCase() : raw
  if (!windows || index === 0) return name
  const plain = name.replace(TRAILING_DOTS, '')
  return plain === '' ? name : plain
}

const entryOf = (text: string, fold: boolean): Name[] => {
  const path = DRIVE.test(text) || fold ? text.toLowerCase() : text
  return stripSlashes(path).split('/').map(name => (name === ANY_NAMES ? ANY_NAMES : globTokens(name)))
}

// Adds `first` and, past a `**` that is not an entry's last name (it may hold no name), the position after it.
const open = (machine: Machine, seen: Set<number>, live: number[], first: number) => {
  for (let id = first; !seen.has(id); id++) {
    seen.add(id)
    live.push(id)
    const names = machine.names[machine.entry[id]]
    const at = machine.index[id]
    if (names[at] !== ANY_NAMES || at === names.length - 1) break
  }
}

const machineOf = (paths: GuardPaths, fold: boolean): Machine => {
  const machine: Machine = { names: [], kinds: [], entry: [], index: [], start: { live: [], hits: 0 } }
  const firsts: number[] = []
  for (const [list, kind] of [[paths.marked, MARKED], [paths.writeProtected, GUARDED]] as const) {
    for (const text of list) {
      const names = entryOf(text, fold)
      firsts.push(machine.entry.length)
      for (const at of names.keys()) {
        machine.entry.push(machine.names.length)
        machine.index.push(at)
      }
      machine.names.push(names)
      machine.kinds.push(kind)
    }
  }
  const seen = new Set<number>()
  for (const first of firsts) open(machine, seen, machine.start.live, first)
  return machine
}

// The state after one more name.
const step = (machine: Machine, state: State, tokens: Token[]): State => {
  if (state.live.length === 0) return state
  let hits = state.hits
  const live: number[] = []
  const seen = new Set<number>()
  for (const id of state.live) {
    const which = machine.entry[id]
    const names = machine.names[which]
    const at = machine.index[id]
    const name = names[at]
    const last = at === names.length - 1
    if (name === ANY_NAMES) {
      if (last) hits |= machine.kinds[which]
      else open(machine, seen, live, id)
    } else if (meet(name, tokens)) {
      if (last) hits |= machine.kinds[which]
      else open(machine, seen, live, id + 1)
    }
  }
  return { live, hits }
}

type Mode = { guard: boolean; destroys: boolean } // guard: writeProtected applies; destroys: a folder holding one too
// 'marked', 'guarded' or null for the path a state ends.
const coverOf = (machine: Machine, state: State, mode: Mode): 'marked' | 'guarded' | null => {
  if (state.hits & MARKED) return 'marked'
  if (!mode.guard) return null
  if (state.hits & GUARDED) return 'guarded'
  return mode.destroys && state.live.some(id => machine.kinds[machine.entry[id]] === GUARDED) ? 'guarded' : null
}

// ---- Folders: each one's states once per line, one per depth (a word's `..` goes back up).

type Spot = { path: string; posix: boolean; windows: boolean; states: State[]; cuts: number[]; folders: Map<string, string> }
type Context = {
  machine: Machine
  home?: string
  posix: boolean
  fold: boolean
  listings?: ReadonlyMap<string, Listing>
  wanted: Set<string>
  spots: Map<string, Spot | null>
  folderChars: number
  globWork: number
  braceChars: number
  plain: boolean // UNQUOTED_LINE: no reading but the plain one (FR-I2)
  covered: Map<string, Covered[]> // per listed folder and its state: names stepped once per line
  expanded: Map<string, Walked> // per folder, last name and mode: one walk for a repeated wildcard word
}

const spotOf = (context: Context, dir: string | null): Spot | null => {
  if (dir === null || dir.length > MAX_PATH_CHARS) return null
  context.folderChars += dir.length
  if (context.folderChars > MAX_FOLDER_CHARS) throw new Refused(TOO_MANY)
  let spot = context.spots.get(dir)
  if (spot === undefined) {
    spot = spotFrom(context, dir)
    context.spots.set(dir, spot)
  }
  return spot
}

// null: a name past MAX_NAME_CHARS (on no disk).
const spotFrom = (context: Context, dir: string): Spot | null => {
  const posix = dir.startsWith('/')
  const windows = DRIVE.test(dir)
  const path = stripSlashes(dir)
  const states = [context.machine.start]
  const cuts = [0]
  for (let at = 0, index = 0; ; index++) {
    const slash = path.indexOf('/', at)
    const end = slash < 0 ? path.length : slash
    if (end - at > MAX_NAME_CHARS) return null
    const name = nameOf(path.slice(at, end), index, windows || context.fold, windows)
    states.push(step(context.machine, states[states.length - 1], literalTokens(name)))
    cuts.push(end)
    if (slash < 0) break
    at = slash + 1
  }
  return { path, posix, windows, states, cuts, folders: new Map() }
}

// The folder `depth` names deep, as the disk takes it.
const folderAt = (spot: Spot, depth: number): string =>
  depth > 1 ? spot.path.slice(0, spot.cuts[depth]) : spot.posix ? '/' : `${spot.path.slice(0, spot.cuts[1])}/`

// ---- A word as a route: the state its folder part starts from, its own names, its last name.

type Route = {
  start: State
  folder: string[] // names to walk before the last, matched form
  last: string | null // null: the word names its start folder (`.`, `..`)
  glob: boolean // the last name holds a wildcard
  literalToo: boolean // ...only `[`: Bash passes the word as it stands when nothing matches
  absolute: boolean // the same in every folder
  fold: boolean
  windows: boolean
  where: () => string // the last name's folder, as the disk takes it (a wildcard's listing)
}

const tooLong = (name: string, glob: boolean) =>
  glob ? globTokens(name).filter(token => token !== '*').length > MAX_NAME_CHARS : name.length > MAX_NAME_CHARS

const absoluteRoute = (context: Context, word: string, posix: boolean): Route | null => {
  const cut = word.lastIndexOf('/')
  const lastPart = word.slice(cut + 1)
  const glob = WILDCARD.test(lastPart)
  // resolvePath reads `*`, `?` as unknown: a wildcard last name goes back on after its folder (claudefiles.resolved).
  const base = resolvePath(null, glob ? word.slice(0, cut + 1) : word, context.home, posix)
  if (base === null) return null
  const full = glob ? `${stripSlashes(base)}/${lastPart}` : base
  if (full.length > MAX_PATH_CHARS) return null
  const raw = stripSlashes(full).split('/')
  if (raw.some((name, at) => tooLong(name, glob && at === raw.length - 1))) return null
  const windows = DRIVE.test(full)
  const fold = windows || context.fold
  const names = raw.map((name, at) => nameOf(name, at, fold, windows))
  const folder = raw.slice(0, -1).join('/')
  return {
    start: context.machine.start,
    folder: names.slice(0, -1),
    last: names[names.length - 1],
    glob,
    literalToo: glob && !/[*?]/.test(lastPart),
    absolute: true,
    fold,
    windows,
    where: () => (raw.length > 2 ? folder : `${folder}/`),
  }
}

const routeOf = (context: Context, spot: Spot | null, raw: string): Route | null => {
  const word = bracesAsWildcards(raw)
  if (word.length > MAX_PATH_CHARS) return null
  const posix = spot?.posix ?? context.posix
  const slashed = posix ? word : word.split(BACKSLASH).join('/')
  if (slashed === '~' || slashed.startsWith('~/') || slashed.startsWith('/') || (!posix && DRIVE_PREFIX.test(slashed))) {
    return absoluteRoute(context, slashed, posix)
  }
  if (spot === null || /[$`]/.test(slashed)) return null
  const parts = slashed.split('/')
  const own: string[] = []
  let ups = 0
  for (const [at, part] of parts.entries()) {
    if (at < parts.length - 1 && /[*?]/.test(part)) return null // a wildcard before the last name
    if (part === '' || part === '.') continue
    if (part === '..') {
      if (own.length > 0) own.pop()
      else ups++
    } else own.push(part)
  }
  const lastPart = parts[parts.length - 1]
  const glob = WILDCARD.test(lastPart)
  if (own.some((name, at) => tooLong(name, glob && at === own.length - 1))) return null
  const depth = Math.max(1, spot.states.length - 1 - ups)
  const fold = spot.windows || context.fold
  const names = own.map((name, at) => nameOf(name, depth + at, fold, spot.windows))
  return {
    start: spot.states[depth],
    folder: names.slice(0, -1),
    last: names.length > 0 ? names[names.length - 1] : null,
    glob,
    literalToo: glob && !/[*?]/.test(lastPart),
    absolute: false,
    fold,
    windows: spot.windows,
    where: () => {
      const key = `${depth}/${own.slice(0, -1).join('/')}`
      let folder = spot.folders.get(key)
      if (folder === undefined) {
        const base = folderAt(spot, depth)
        folder = own.length > 1 ? `${stripSlashes(base)}/${own.slice(0, -1).join('/')}` : base
        spot.folders.set(key, folder)
      }
      return folder
    },
  }
}

// ---- Judging a route.

const refusalOf = (kind: 'marked' | 'guarded' | null, word: string): string | null =>
  kind === 'marked' ? markedRefusal(word) : kind === 'guarded' ? protectedRefusal(word) : null

// A listed name some mode covers, in listing order. kind: MARKED, GUARDED, or HOLDING (a folder holding a guarded
// entry: a destroying mode's alone).
const HOLDING = 4
type Covered = { entry: string; tokens: Token[]; dot: boolean; kind: number }
// A wildcard word's walk: its answer and the glob work it cost, charged again on every repeat.
type Walked = { found: Covered | null; work: number }

// A folder's covered names, each stepped once per line from `state` (review N2: each wildcard word re-stepped the
// whole listing, 800 words x 10k names = 9 s). Bounded: MAX_LISTED folders x LIST_MAX names.
const coveredOf = (context: Context, route: Route, state: State, listing: readonly string[], key: string): Covered[] => {
  const known = context.covered.get(key)
  if (known !== undefined) return known
  const { machine } = context
  const covered: Covered[] = []
  for (const entry of listing) {
    if (entry === '.' || entry === '..') continue
    const tokens = literalTokens(nameOf(entry, 1, route.fold, route.windows))
    const after = step(machine, state, tokens)
    const kind =
      after.hits & MARKED ? MARKED
      : after.hits & GUARDED ? GUARDED
      : after.live.some(id => machine.kinds[machine.entry[id]] === GUARDED) ? HOLDING
      : 0
    if (kind !== 0) covered.push({ entry, tokens, dot: entry.startsWith('.'), kind })
  }
  context.covered.set(key, covered)
  return covered
}

// A wildcard that could meet an entry: its folder's names decide (skipsDots: Bash's `*` and `?` skip a leading dot).
// Every name walked is metered, a cached repeat at its first walk's cost (bound trips as if re-walked: j325);
// past MAX_GLOB_WORK the line is refused whole.
const expansionRefusal = (context: Context, route: Route, state: State, tokens: Token[], word: string, mode: Mode, skipsDots: boolean) => {
  const folder = route.where()
  if (context.listings === undefined) {
    context.wanted.add(folder)
    if (context.wanted.size > MAX_LISTED) throw new Refused(TOO_MANY)
    return null
  }
  const listing = context.listings.get(folder) ?? null
  if (listing === null || listing.length > LIST_MAX) return unlistedRefusal(word)
  const skips = skipsDots && !(route.last ?? '').startsWith('.')
  // The state is part of the key: the names' kinds follow from it, not from the folder's text alone.
  const key = `${folder}\0${route.fold}\0${route.windows}\0${state.hits}\0${state.live.join(',')}`
  const asked = `${key}\0${route.last}\0${mode.guard}\0${mode.destroys}\0${skips}`
  let walked = context.expanded.get(asked)
  if (walked === undefined) {
    walked = { found: null, work: 0 }
    for (const covered of coveredOf(context, route, state, listing, key)) {
      const applies =
        !(skips && covered.dot) &&
        (covered.kind === MARKED || (mode.guard && (covered.kind === GUARDED || mode.destroys)))
      const cost = applies ? tokens.length * covered.tokens.length : 1
      walked.work += cost
      context.globWork += cost
      if (context.globWork > MAX_GLOB_WORK) throw new Refused(TOO_MANY)
      if (applies && meet(tokens, covered.tokens)) {
        walked.found = covered
        break
      }
    }
    context.expanded.set(asked, walked)
  } else {
    context.globWork += walked.work
    if (context.globWork > MAX_GLOB_WORK) throw new Refused(TOO_MANY)
  }
  const { found } = walked
  return found === null ? null : expandedRefusal(word, found.entry, found.kind === MARKED)
}

const judgeRoute = (context: Context, route: Route, word: string, mode: Mode, skipsDots: boolean): string | null => {
  const { machine } = context
  let state = route.start
  for (const name of route.folder) {
    if (state.live.length === 0) break
    state = step(machine, state, literalTokens(name))
  }
  if (route.last === null) return refusalOf(coverOf(machine, state, mode), word)
  if (!route.glob || route.literalToo) {
    const refusal = refusalOf(coverOf(machine, step(machine, state, literalTokens(route.last)), mode), word)
    if (refusal || !route.glob) return refusal
  }
  const tokens = globTokens(route.last)
  if (coverOf(machine, step(machine, state, tokens), mode) === null) return null
  return expansionRefusal(context, route, state, tokens, word, mode, skipsDots)
}

// ---- The rule.

const PIECE_STOPS = /[\s'"`;|&<>(),={}@]+/
const OPTION_VALUE = /[=:]/
const OUTPUT_FLAG = /^(?:-o|-O|--output|--out)$/
const SEPARATOR = /[/\\]/
// Programs that only read or name a file: none has an option that writes one.
const READERS = new Set([
  'cat', 'head', 'tail', 'wc', 'ls', 'stat', 'grep', 'egrep', 'fgrep', 'rg', 'diff', 'cmp', 'md5sum', 'sha1sum',
  'sha256sum', 'jq', 'echo', 'printf', 'test', '[', 'realpath', 'readlink', 'dirname', 'basename', 'cd', 'pushd',
  'get-content', 'gc', 'type', 'get-item', 'gi', 'get-childitem', 'gci', 'dir', 'test-path', 'get-filehash',
  'select-string', 'sls', 'findstr', 'resolve-path', 'rvpa', 'set-location', 'sl', 'push-location', 'write-output',
  'write-host', 'more', 'get-acl',
])
const GIT_READS = new Set(['add', 'commit', 'diff', 'log', 'show', 'status', 'blame', 'ls-files', 'check-ignore', 'grep'])
const DESTROYERS = new Set([
  'rm', 'rmdir', 'unlink', 'shred', 'mv', 'remove-item', 'ri', 'del', 'erase', 'rd', 'move-item', 'mi', 'move',
  'rename-item', 'ren', 'rni',
])
const GIT_MOVES = new Set(['rm', 'mv'])

// git's verb: the first word past its options (`-C <dir>`, `-c <name=value>` take the next word).
const gitVerb = (argv: string[]): string => {
  for (let at = 1; at < argv.length; at++) {
    if (argv[at] === '-C' || argv[at] === '-c') at++
    else if (!argv[at].startsWith('-')) return argv[at]
  }
  return ''
}

// The texts a word names a path by: the word and its pieces; an option's value after `=`/`:` (counted as written) and
// a short option's attached value (`-fFILE`, `-o.x`; fix 1, M1: written only as the word before says).
const piecesOf = (word: string, before: string | undefined): { texts: string[]; written: boolean } => {
  let written = before !== undefined && OUTPUT_FLAG.test(before)
  let values = [word]
  if (word.startsWith('-')) {
    values = []
    const cut = word.search(OPTION_VALUE)
    if (cut >= 0) {
      values.push(word.slice(cut + 1))
      written = true
    }
    if (!word.startsWith('--') && word.length > 2) values.push(word.slice(2))
  }
  const texts = new Set<string>()
  for (const text of values) {
    if (text !== '') texts.add(text)
    for (const piece of text.split(PIECE_STOPS)) if (piece !== '' && !piece.startsWith('-')) texts.add(piece)
  }
  return { texts: [...texts], written }
}

// j509 G3: a bash word as written (a group read as a wildcard) and in each spelling brace expansion makes (braces.ts).
// Past a bound: TOO_MANY when a group comes before a `/` or `\` (a folder name: its wildcard goes unjudged); else the
// word as written alone, `collapsed`: its `*` judged with the dot skip off (bash spells `{.env,x}` -> `.env`).
// FR-I2: a line holding a quote, backslash or `$`/backtick substitution may have quoted brace characters in a word:
// every reading of which are literal is judged (literalReadings); over READINGS_MAX brace characters -> refused.
const spellingsOf = (context: Context, word: string, bash: boolean): { spellings: string[]; collapsed: boolean } => {
  if (!bash || !word.includes('{')) return { spellings: [word], collapsed: false }
  const readings = context.plain || !word.includes('}') ? [new Set<number>()] : literalReadings(word, READINGS_MAX)
  if (readings === null) throw new Refused(unpairedRefusal(word))
  const texts = new Set([word])
  for (const literal of readings) {
    const spellings = braceSpellings(word, MAX_BRACE_CHARS - context.braceChars, literal)
    if (spellings === null) {
      if (readings.length > 1 || SEPARATOR.test(word.slice(word.indexOf('{')))) throw new Refused(TOO_MANY)
      return { spellings: [word], collapsed: true }
    }
    for (const spelling of spellings) context.braceChars += spelling.length
    for (const spelling of spellings) texts.add(spelling)
  }
  return { spellings: [...texts], collapsed: false }
}

const wordsRefusal = (context: Context, argv: string[], reads: boolean, destroys: boolean, spots: (Spot | null)[], bash: boolean) => {
  for (const [index, word] of argv.entries()) {
    if (index === 0 && !SEPARATOR.test(word)) continue
    const { spellings, collapsed } = spellingsOf(context, word, bash)
    for (const spelling of spellings) {
      const { texts, written } = piecesOf(spelling, argv[index - 1])
      const mode = { guard: !reads || written, destroys }
      for (const text of texts) {
        for (const spot of spots) {
          const route = routeOf(context, spot, text)
          if (route === null) continue
          const refusal = judgeRoute(context, route, word, mode, bash && !collapsed)
          if (refusal) return refusal
          if (route.absolute) break
        }
      }
    }
  }
  return null
}

// j509 (caret): shell.ts reads a cmd script as bash, where `^` is a plain character; cmd drops it. The script's words
// as cmd hands them on (cmdCommands) are judged as the `cmd` command's own (no reader); a command naming a destroyer
// anywhere (`rd/s/q` too) also guards folders holding a protected file.
const CMD_MARKS = /^[@(]+/
const destroyerIn = (words: string[]) =>
  words.some(word => {
    const bare = word.replace(CMD_MARKS, '')
    return DESTROYERS.has(cmdName(bare)) || DESTROYERS.has(bare.split('/')[0].toLowerCase())
  })

const commandRefusal = (context: Context, cmd: Command, own: Spot | null, session: Spot | null): string | null => {
  const program = cmdName(cmd.argv[0] ?? '')
  const verb = program === 'git' ? gitVerb(cmd.argv) : ''
  const reads = READERS.has(program) || GIT_READS.has(verb)
  const destroys = DESTROYERS.has(program) || GIT_MOVES.has(verb)
  const spots = session !== null && session !== own ? [own, session] : [own]
  const refusal = wordsRefusal(context, cmd.argv, reads, destroys, spots, cmd.shell === 'bash')
  const script = refusal === null ? scriptOf(cmd) : null
  if (script === null || script.shell !== 'cmd') return refusal
  for (const words of cmdCommands(script.text)) {
    const found = wordsRefusal(context, ['cmd', ...words], false, destroyerIn(words), spots, false)
    if (found) return found
  }
  return null
}

// Each redirect file (read or written, once) in every folder the line runs in.
const redirectRefusal = (context: Context, commands: Command[], command: string, shell: Shell, spots: (Spot | null)[]) => {
  const found = redirectTargets(command, shell)
  for (const cmd of commands) {
    const script = scriptOf(cmd)
    if (script !== null) scanScript(script.text, script.shell, found)
  }
  if (found.tooDeep) return TOO_MANY
  const targets = new Map<string, boolean>()
  for (const word of found.reads) targets.set(word, false)
  for (const word of found.writes) targets.set(word, true)
  const known = [...new Set(spots.filter(spot => spot !== null))]
  const folders = known.length > 0 ? known : [null]
  let pairs = 0
  for (const [word, written] of targets) {
    for (const spot of folders) {
      const route = routeOf(context, spot, word)
      if (route === null) continue
      if (!route.absolute && folders.length > 1 && (pairs += word.length) > MAX_PAIR_CHARS) return TOO_MANY
      const refusal = judgeRoute(context, route, `${written ? '>' : '<'} ${word}`, { guard: written, destroys: false }, shell === 'bash')
      if (refusal) return refusal
      if (route.absolute) break
    }
  }
  return null
}

// j509 (CR): Git Bash drops every CR from its input; shell.ts reads one as a line break (`cat data/sal<CR>ary.xlsx`:
// two commands). A line holding one is parsed again with them dropped, both judged (any shell: fail closed).
const CR = String.fromCharCode(13)
const commandsOf = (parsed: Parsed, command: string, shell: Shell): Command[] => {
  if (!command.includes(CR)) return parsed.commands
  const where = { cwd: parsed.fallbackDir, home: parsed.home }
  return [...parsed.commands, ...parse(command.split(CR).join(''), shell, where).commands]
}

// G12's refusal for a parsed line, or null; `{ list }` when wildcards need folders listed (no `listings` given: a
// folder missing from `listings` could not be listed). `command`: the raw line the parse read (redirect files).
export function judgePrivatePaths(parsed: Parsed, command: string, paths: GuardPaths, options: Options & { listings: ReadonlyMap<string, Listing> }): string | null
export function judgePrivatePaths(parsed: Parsed, command: string, paths: GuardPaths, options: Options): string | null | Wanted
export function judgePrivatePaths(parsed: Parsed, command: string, paths: GuardPaths, options: Options): string | null | Wanted {
  const fold = options.fold ?? false
  const machine = machineOf(paths, fold)
  if (machine.names.length === 0) return null
  const context: Context = {
    machine,
    home: parsed.home,
    posix: (parsed.fallbackDir ?? parsed.home ?? '').startsWith('/'),
    fold,
    listings: options.listings,
    wanted: new Set(),
    spots: new Map(),
    folderChars: 0,
    globWork: 0,
    braceChars: 0,
    plain: UNQUOTED_LINE.test(command),
    covered: new Map(),
    expanded: new Map(),
  }
  try {
    const commands = commandsOf(parsed, command, options.shell)
    const session = spotOf(context, parsed.fallbackDir)
    const spots = commands.map(cmd => spotOf(context, cmd.dir))
    const trusted = { home: parsed.home, posix: context.posix, fold, config: options.config }
    for (const [at, cmd] of commands.entries()) {
      if (privacyVerb(cmd, trusted)) continue
      const refusal = commandRefusal(context, cmd, spots[at], session)
      if (refusal) return refusal + privacyHint(cmd, trusted)
    }
    const refusal = redirectRefusal(context, commands, command, options.shell, [session, ...spots])
    if (refusal) return refusal
  } catch (error) {
    if (error instanceof Refused) return error.reason
    throw error
  }
  return context.wanted.size > 0 ? { list: [...context.wanted] } : null
}

// The file tools (privatewrites.ts, review F2): whether an absolute `/` path, each name literal, is covered by a
// writeProtected entry (marks left out: a write names no mark's content).
export const protectedPath = (path: string, paths: GuardPaths, fold = false): boolean => {
  const machine = machineOf({ marked: [], writeProtected: paths.writeProtected }, fold)
  if (machine.names.length === 0 || path.length > MAX_PATH_CHARS) return false
  const context: Context = { machine, posix: path.startsWith('/'), fold, wanted: new Set(), spots: new Map(), folderChars: 0, globWork: 0, braceChars: 0, plain: true, covered: new Map(), expanded: new Map() }
  const spot = spotFrom(context, path)
  return spot !== null && (spot.states[spot.states.length - 1].hits & GUARDED) !== 0
}
