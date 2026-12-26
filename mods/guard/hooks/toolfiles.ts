// G11: a shell command naming the login or the chat records of another tool on this machine (Codex, Pi, Gemini CLI,
// Antigravity). TOOLS holds each tool's folder, the variables that move it and its names; harness/antigravity/
// guard_toolfiles.py holds the same table and matching, a test keeps the two tables equal. Pure: no disk.
// A name counts at its exact place below a tool's folder, the folder directly in a home (`~`, `$HOME` and its other
// forms, the session's own home, `/Users/<x>`, `/home/<x>`, `/root`) or named by its variable. So a project's own
// `.codex/` is free, and a worktree below `~/.codex/worktrees` too. Any case, either slash, `.` and `..` folded, 8.3
// names, every spelling names.ts knows. A typed wildcard counts when it matches a name, or a sample of a name that
// holds a wildcard itself, whole.
// Read: the raw text in pieces; folder and login name in separate pieces (`Join-Path $HOME .codex auth.json`), never a
// record's, whose names are ordinary words; each command's words and redirect targets from the folder it runs in, bare
// words too; a recursive search (claudefiles.ts RECURSIVE_SEARCHES) of a folder that has such names below it.
// Accepted false positives: a commit message or search pattern holding such a path; `ls ~/.codex/*`.
// A record's folder and name in one piece count beside a home named by itself (`Path.home() / '.codex/history.jsonl'`),
// so a project's own `.codex/history.jsonl` on a line that also names the home alone (`ls ~`) is refused too.
// Blind, as G10: a name built at run time (`'{}/.codex/auth.json'.format(h)`; `d=~/.codex; cat $d/history.jsonl`), a
// moved folder typed as its plain path, bash's brace form (`{a,b}`) outside a command's own words, a recursive reader
// outside the grep family (`find ~/.codex -exec cat`, `tar cf - ~/.codex`, `cp -r`, a mount of the folder itself;
// `git grep --no-index`), a cd inside another system's shell (`wsl -e bash -c "cd ~/.codex && ..."`).

import { bashSpelling } from './ansic.ts'
import {
  ANY_DIGIT, BARE_WORD, CARET_CLASS, claudeFile, claudeFileRefusal, claudeWords, CONTINUATION, EMPTY_WORD, globParse, HIDDEN, notFolders, PIECE_STOPS,
  RECURSIVE_SEARCHES, REDIRECTED, TARGETS_MOST, tokensMatch, trimmedEnd, WILDCARD, wordReadings, type GlobToken,
} from './claudefiles.ts'
import { CD } from './folders.ts'
import { byNames, isAscii, namesOn, opened } from './names.ts'
import { cmdName, resolvePath, type Command, type Parsed } from './shell.ts'

// folders: below a home. moved: a variable and the place below a home it stands for. login, records: below each folder;
// a last `/`: a folder, everything in it counts; `<any>`: any one name; `*` in a name: samples holds real ones.
type Tool = {
  tool: string
  folders: string[]
  moved: Record<string, string>
  login: string[]
  records: string[]
  samples: Record<string, string[]>
}
// JSON, so that the Python test can read it.
export const TOOLS: readonly Tool[] = [
  {
    "tool": "Codex",
    "folders": [".codex"],
    "moved": {"CODEX_HOME": ".codex", "CODEX_SQLITE_HOME": ".codex"},
    "login": ["auth.json", ".credentials.json", ".sandbox-secrets/"],
    "records": ["history.jsonl", "sessions/", "archived_sessions/", "*.sqlite*"],
    "samples": {"*.sqlite*": ["state_5.sqlite", "logs_2.sqlite-wal", "memories_1.sqlite-shm"]}
  },
  {
    "tool": "Pi",
    "folders": [".pi/agent"],
    "moved": {"PI_CODING_AGENT_DIR": ".pi/agent", "PI_CODING_AGENT_SESSION_DIR": ".pi/agent/sessions"},
    "login": ["auth.json"],
    "records": ["sessions/", "pi-debug.log"],
    "samples": {}
  },
  {
    "tool": "Gemini CLI",
    "folders": [".gemini"],
    "moved": {"GEMINI_CLI_HOME": ""},
    "login": ["oauth_creds.json", "mcp-oauth-tokens.json", "a2a-oauth-tokens.json", "google_accounts.json"],
    "records": ["tmp/<any>/chats/", "tmp/<any>/shell_history"],
    "samples": {}
  },
  {
    "tool": "Antigravity",
    "folders": [".gemini/antigravity", ".gemini/antigravity-cli", ".gemini/antigravity-ide"],
    "moved": {},
    "login": ["antigravity-oauth-token", "plugin_data/<any>/token.json"],
    "records": ["conversations/", "brain/", "conversation_summaries.db*"],
    "samples": {"conversation_summaries.db*": ["conversation_summaries.db", "conversation_summaries.db-wal"]}
  }
]

type Kind = 'login' | 'records'
type Name = { written: string; around: string[]; asked: string[]; stem: string; ending: string }
type Listed = { tool: string; kind: Kind; path: Name[]; folder: boolean }

const ANY = '<any>'
// asked: what a typed wildcard is matched against, a sample's digits standing for any. stem, ending: of the 8.3 name.
const nameOf = (written: string, samples: string[] = [written]): Name => {
  const [, first = '', last = ''] = /^\.?(.*?)(?:\.([^.]*))?$/.exec(written) ?? []
  return {
    written,
    around: written.split('*'),
    asked: samples.map(sample => (sample === written ? sample : sample.replace(/\d/g, ANY_DIGIT))),
    stem: first.replaceAll('.', ''),
    ending: last.replaceAll('*', '').slice(0, 3),
  }
}
const LISTED: readonly Listed[] = TOOLS.flatMap(({ tool, folders, login, records, samples }) =>
  folders.flatMap(folder =>
    [...login.map(name => ['login', name] as const), ...records.map(name => ['records', name] as const)].map(([kind, name]) => ({
      tool,
      kind,
      path: `${folder}/${name}`.split('/').filter(part => part !== '').map(part => nameOf(part, samples[part])),
      folder: name.endsWith('/'),
    })),
  ),
)
const LOGINS = LISTED.filter(({ kind }) => kind === 'login')
const DEEPEST = Math.max(...LISTED.map(({ path }) => path.length))
const LOGIN_WORDS = new Set(LOGINS.flatMap(({ path }) => path.map(name => name.written)))
const FRAGMENTS = LISTED.flatMap(({ path }) => path.map(({ stem, ending }) => (stem === '*' ? ending : stem.slice(0, 5))))
const TARGET_NAMED = new RegExp([...new Set(FRAGMENTS)].filter(part => /^[\w-]{3,}$/.test(part)).join('|'), 'i')

// The quick filter: text holding none of these names no tool's folder. A wildcard may.
const TOOL_NAMED = /codex|gemini|\.pi|pi~|PI_CODING_AGENT|[*?[]/i
const worthReading = (text: string): boolean => TOOL_NAMED.test(text) || (namesOn() && !isAscii(text))

const SHOWN_MOST = 200
const quoted = (text: string): string => (text.length > SHOWN_MOST ? `${text.slice(0, SHOWN_MOST)}...` : text)
const WHAT: Record<Kind, string> = { login: 'login', records: 'chat records' }
export const toolFileRefusal = (shown: string, tool: string, kind: Kind): string =>
  `guard G11: \`${quoted(shown)}\` names ${tool}'s ${WHAT[kind]}. No Sinter work needs them, so no command reads, searches or changes them.`
export const toolSearchRefusal = (shown: string, tool: string): string =>
  `guard G11: \`${quoted(shown)}\` is searched with everything below it, ${tool}'s login or chat records among it. No Sinter work needs those: search a named subfolder that holds none of them.`
const refusal = (shown: string, { tool, kind }: Listed): string => toolFileRefusal(shown, tool, kind)

// ---- one segment against one name

type Segment = { text: string; glob: boolean; names: (name: Name) => boolean }
const SHORT = /^(.{1,6})~(\d+)(?:\.(.{1,4}))?$/ // an 8.3 name
const isShort = (text: string, { stem, ending }: Name): boolean => {
  const [, start, digits = '', end] = SHORT.exec(text) ?? []
  if (start === undefined) return false
  if (end === undefined ? stem === '*' : ending === '' || !end.startsWith(ending)) return false
  return stem === '*' || start === stem.slice(0, 7 - digits.length)
}
const spelledWhole = (text: string, { written, around }: Name): boolean => {
  if (around.length === 1) return text === written
  let at = 0 // each listed wildcard name ends in `*`
  for (const [index, part] of around.entries()) {
    const found = text.indexOf(part, at)
    if (found < 0 || (index === 0 && found > 0)) return false
    at = found + part.length
  }
  return true
}
const segmentOf = (text: string): Segment => {
  const glob = WILDCARD.test(text)
  let tokens: GlobToken[] | undefined
  const names = (name: Name): boolean => {
    if (name.written === ANY || spelledWhole(text, name) || isShort(text, name)) return true
    if (!glob) return false
    const read = (tokens ??= globParse.tokensOf(text))
    return name.asked.some(asked => tokensMatch(read, asked))
  }
  return { text, glob, names }
}

// ---- where a path leads

// names: the first segments from the root, lower case; depth: how many there are in all. anchored: the root is known.
// also: a second place below the home its variable may stand for.
type Place = { names: string[]; depth: number; anchored: boolean; also?: string }
const KEPT_MOST = 32 // segments kept: a home and the deepest name fit
const HOME_PLACES: Record<string, string> = {
  HOME: '', USERPROFILE: '', HOMEPATH: '', APPDATA: 'appdata/roaming', LOCALAPPDATA: 'appdata/local',
}
const DRIVES = ['HOMEDRIVE', 'SYSTEMDRIVE'] // a drive's letter: the root after it
const MOVED = new Map(TOOLS.flatMap(({ moved, folders }) => Object.entries(moved).map(([name, place]) => [name, [place, folders[0]]] as const)))
const VARIABLES = [...DRIVES, ...Object.keys(HOME_PLACES), ...MOVED.keys()].join('|') // ASKED takes the first that fits
const SIGN = /[~$%]/
const SHARE = /^(?:wsl|[a-z])?\$$/i
const TILDE = /(?:^|[^\w.\-~]|:-)~[\w.\-]*$/
const VARIABLE = new RegExp(String.raw`(?:\$\{?(?:env:)?(${VARIABLES})(?:\}|:?[-=?+][^{}$]*\}|)|%(${VARIABLES})%)\+?$`, 'i')
const HERE_A_HOME = ['users', '~'] // `~` as a path: `..` and a name lead to another's home

const homePlace = (below: string, also?: string): Place => {
  const names = [...HERE_A_HOME, ...below.split('/').filter(name => name !== '')]
  return { names, depth: names.length, anchored: true, also }
}
const variablePlace = (name: string): Place => {
  if (DRIVES.includes(name)) return { ...NOWHERE, anchored: true }
  const [place, folder] = MOVED.get(name) ?? [HOME_PLACES[name] ?? '']
  return homePlace(place, place === '' ? folder : undefined)
}
// The place a segment stands for by itself: a home, a drive or a tool's variable at its end.
const startOf = (segment: string): Place | null => {
  if (!SIGN.test(segment)) return null
  if (TILDE.test(segment)) return homePlace('')
  const found = VARIABLE.exec(segment)
  return found ? variablePlace((found[1] ?? found[2] ?? '').toUpperCase()) : null
}

// `path` followed from `from` (null: from a folder not known). One step a segment, whatever the length. A segment
// ending in `:`, `=` or `@` (a drive, `x=/home/a`) puts the root after it. passed: takes each place a `:` ends.
const NOWHERE: Place = { names: [], depth: 0, anchored: false }
const MOUNT_MODE = /:(?:ro|rw|z)$/i
const DRIVE = /^[a-z]:$/i
const walk = (path: string, from: Place | null, passed?: Place[]): Place => {
  const segments = path.replace(MOUNT_MODE, '').split(/[/\\]+/)
  const start = segments[0] === '' && segments.length > 1 ? { ...NOWHERE, anchored: true } : (from ?? NOWHERE)
  let { depth, anchored, also } = start
  let names = [...start.names]
  for (const [at, segment] of segments.entries()) {
    if (segment === '' || segment === '.') continue
    if (segment === '..') {
      if (depth > 0) depth--
      if (names.length > depth) names.pop()
      continue
    }
    const home = startOf(segment)
    if (home) {
      ;({ depth, anchored, also } = home)
      names = [...home.names]
    } else if (':=@'.includes(segment.charAt(segment.length - 1))) {
      if (passed && segment.endsWith(':') && names.length > 0 && names.length < KEPT_MOST && !(at === 0 && DRIVE.test(segment))) {
        const name = segment.slice(0, segment.indexOf(':')) // `auth.json:C:`
        passed.push({ names: [...names, (trimmedEnd(name) || name).toLowerCase()], depth: depth + 1, anchored, also })
      }
      names = []
      depth = 0
      anchored = true
      also = undefined
    } else {
      // `${CODEX_HOME:-~/.codex}`: the brace closes the variable
      let name = segment.endsWith('}') && !segment.includes('{') ? segment.slice(0, -1) : segment
      if (name.endsWith('$') && !SHARE.test(name)) name = name.slice(0, -1) // `auth.json$(true)`, cut at the bracket
      if (depth < KEPT_MOST) names.push((trimmedEnd(name) || name).toLowerCase())
      depth++
    }
  }
  return { names, depth, anchored, also }
}
// Where `path` leads, then each place it names before a `:` (`-v ~/a:/b`).
const placesOf = (path: string, from: Place | null): [Place, ...Place[]] => {
  const passed: Place[] = []
  return [walk(path, from, passed), ...passed]
}

// A drive or share before the root's own folders (claudefiles.ts DRIVE_OR_SHARE).
const MOUNT = String.raw`(?:(?:(?:run/desktop/)?mnt/(?:host/)?|cygdrive/|host_mnt/)?[a-z]/|(?:private/)?var/|host_mnt/|system/volumes/data/|volumes/[^/]+/|wsl(?:\$|\.localhost)/[^/]+/)`
const MOUNTED = new RegExp(`^${MOUNT}`)
const A_HOME = new RegExp(String.raw`^${MOUNT}?(?:(?:users|home|documents and settings|docume~\d+)/[^/]+|root)/`)
const homes = new Map<string, string>() // by the session's home: its place
const ownHome = (home: string): string => {
  const known = homes.get(home)
  if (known !== undefined) return known
  const text = walk(home, null).names.map(name => `${name}/`).join('').replace(MOUNTED, '')
  homes.set(home, text)
  return text
}

// What a place is called below each home it may lie in; none: it lies in no home.
const belowHomes = (place: Place, home = ''): string[][] => {
  if (!place.anchored) return []
  const text = place.names.map(name => `${name}/`).join('')
  const own = ownHome(home)
  const starts = [A_HOME.exec(text)?.[0].length]
  if (own !== '') for (const at of [0, MOUNTED.exec(text)?.[0].length ?? 0]) if (text.startsWith(own, at)) starts.push(at + own.length)
  const found = [...new Set(starts)].flatMap(at => (at === undefined ? [] : [text.slice(at).split('/').slice(0, -1)]))
  return place.also === undefined ? found : [...found, ...found.map(names => [...(place.also ?? '').split('/'), ...names])]
}

// `*` in a home: no dot folder to bash, a tool's folder to PowerShell. Counts when what follows is typed out.
const STAR_LED = /^[*?]/
const listedAt = (below: string[]): Listed | undefined => {
  const typed = below.slice(0, DEEPEST).map(segmentOf)
  return LISTED.find(
    ({ path, folder }) =>
      (below.length === path.length || (folder && below.length > path.length)) &&
      path.every((name, index) => typed[index].names(name)) &&
      !(STAR_LED.test(below[0]) && typed.slice(1, path.length).some(({ glob }) => glob)),
  )
}
// The first of `names` that lies below the folder itself: what a recursive search of the folder reads.
const onTheWay = (below: string[], names: readonly Listed[]): Listed | undefined => {
  if (below.length >= DEEPEST || STAR_LED.test(below[0] ?? '')) return undefined
  const typed = below.map(segmentOf)
  return names.find(({ path }) => below.length < path.length && typed.every((segment, index) => segment.names(path[index])))
}

const listedIn = (place: Place, home?: string): Listed | undefined => {
  for (const below of belowHomes(place, home)) {
    const named = listedAt(below)
    if (named) return named
  }
  return undefined
}

// The folder commands run in, followed from the last two asked (a line may hold two at once, Held): a long walk of cds
// is never read again from its start.
// Past FOLDER_MOST a folder is one not known: no system opens a path that long, and each command would copy it.
const FOLDER_MOST = 4096
type Asked = { dir: string; place: Place }
let asked: Asked[] = [] // the last one first
const stepped = (dir: string, { dir: before, place }: Asked): Place | null => {
  if (dir === before) return place
  // no separator left at the start: the rest would be read as a path from the root
  if (dir.startsWith(before) && /[/\\]/.test(dir.charAt(before.length))) return walk(dir.slice(before.length).replace(/^[/\\]+/, ''), place)
  if (dir === '' || !before.startsWith(`${dir}/`) || /(?:^|[/\\])\.{1,2}(?=[/\\]|$)|[~$%:=@]/.test(before.slice(dir.length))) return null
  const depth = place.depth - before.slice(dir.length).split(/[/\\]+/).filter(part => part !== '').length
  return { ...place, depth, names: place.names.slice(0, depth) }
}
const folderPlace = (dir: string): Place => {
  if (dir.length > FOLDER_MOST) return NOWHERE
  for (const [at, one] of asked.entries()) {
    const place = stepped(dir, one)
    if (!place) continue
    asked = [{ dir, place }, ...asked.filter((_, index) => index !== at)]
    return place
  }
  const place = walk(dir, null)
  asked = [{ dir, place }, ...asked.slice(0, 1)]
  return place
}

// ---- the raw text

const HOME_ASKED = /expanduser|Path\.home|homedir|GetFolderPath/i
const ASKED = new RegExp(String.raw`(?:environ|process\.env|getenv)\W{0,2}(?:get\W{1,2})?(${VARIABLES})`, 'gi')

// Every login's parts named across the pieces: `roots` = folders below a home named by a piece of their own, `parts` =
// the relative pieces.
const joinedLogin = (roots: string[][], parts: ReadonlyMap<string, { names: string[]; piece: string }>): [string, Listed] | null => {
  if (roots.length === 0 || parts.size === 0) return null
  const read = [...parts.values()].map(({ names, piece }) => ({ typed: names.map(segmentOf), piece }))
  const rooted = roots.map(root => root.map(segmentOf))
  for (const login of LOGINS) {
    const { path } = login
    const reached = new Set(
      rooted.filter(root => root.length < path.length && root.every((segment, index) => segment.names(path[index]))).map(root => root.length),
    )
    if (reached.size === 0) continue
    let shown = ''
    for (let at = 0; at < path.length; at++) {
      if (!reached.has(at)) continue
      if (path[at].written === ANY) reached.add(at + 1)
      for (const { typed, piece } of read) {
        if (at + typed.length > path.length || !typed.every((segment, index) => segment.names(path[at + index]))) continue
        reached.add(at + typed.length)
        if (at + typed.length === path.length) shown = piece
      }
    }
    if (reached.has(path.length)) return [shown, login]
  }
  return null
}

const textRefusal = (raw: string, home: string | undefined, here: string[][]): string | null => {
  const visible = raw.replace(CONTINUATION, '').replace(CARET_CLASS, '[!').replace(HIDDEN, '')
  if (!here.some(below => below.length > 0) && !worthReading(visible)) return null
  const roots = [...here]
  if (HOME_ASKED.test(visible)) roots.push([])
  for (const [, name = ''] of visible.matchAll(ASKED)) roots.push(...belowHomes(variablePlace(name.toUpperCase()), home))
  const parts = new Map<string, { names: string[]; piece: string }>()
  let homeless: [string, Listed] | null = null // the first piece naming a listed file from its tool's folder on
  for (const piece of new Set(visible.split(PIECE_STOPS))) {
    if (piece === '') continue
    for (const reading of opened(piece)) {
      const [place, ...passed] = placesOf(reading, null)
      for (const cut of passed) {
        const named = listedIn(cut, home)
        if (named) return refusal(piece, named)
      }
      const below = belowHomes(place, home)
      for (const names of below) {
        const named = listedAt(names)
        if (named) return refusal(piece, named)
        if (names.length === 0 || onTheWay(names, LOGINS)) roots.push(names)
      }
      const { names, depth } = place
      if (below.length > 0 || depth === 0) continue
      const relative = /^$|[$%{}+]/.test(names[0]) ? names.slice(1) : names // `$folder/auth.json`, `f'{home}/.pi/...`
      if (!homeless && !STAR_LED.test(relative[0] ?? '') && worthReading(reading)) {
        const named = listedAt(relative)
        if (named) homeless = [piece, named]
      }
      const ending = names[names.length - 1]
      if (depth > DEEPEST + 1 || (!LOGIN_WORDS.has(ending) && !ending.includes('~'))) continue
      if (relative.length > 0 && !relative.some(name => WILDCARD.test(name))) parts.set(relative.join('/'), { names: relative, piece })
    }
  }
  const joined = joinedLogin(roots, parts) ?? (roots.some(root => root.length === 0) ? homeless : null)
  return joined && refusal(...joined)
}

// G11's raw half: the text as written, then as bash spells it; either refuses. No parse needed. cwd: the folder the
// line starts in, which names a tool's folder as a piece would.
export const toolText = (raw: string, home?: string, cwd?: string | null): string | null => {
  const here = cwd ? belowHomes(folderPlace(cwd), home).filter(below => below.length === 0 || onTheWay(below, LOGINS)) : []
  const spelled = bashSpelling(raw)
  return textRefusal(raw, home, here) ?? (spelled === raw ? null : textRefusal(spelled, home, here))
}

// ---- each command's words

const inTool = (place: Place | null, home?: string): boolean =>
  place !== null && belowHomes(place, home).some(([top]) => top !== undefined && LISTED.some(({ path }) => segmentOf(top).names(path[0])))

type Folder = { place: Place | null; tool: boolean; near: boolean } // near: a listed name can lie below it without `..`
const folderOf = (dir: string | null, home?: string): Folder => {
  const place = dir === null ? null : folderPlace(dir)
  const tool = inTool(place, home)
  const near = tool && place !== null && belowHomes(place, home).some(below => onTheWay(below, LISTED) || listedAt(below))
  return { place, tool, near }
}
const mayName = ({ tool, near }: Folder, word: string): boolean => near || worthReading(word) || (tool && word.includes('..'))

// `{a,b}` written out as bash does, a sequence `{1..3}` as `*`; the word itself first. Each group is `*` past
// BRACES_MOST words or `left`, the characters the line may still grow by, and one past LEVELS_MOST levels deep.
const BRACES_MOST = 64
const LEVELS_MOST = 8
const GROWTH_MOST = 65536
type Left = { chars: number }
const GROUP = /\{([^{}]*)\}/
const choicesOf = (group: string): string[] => (group.includes(',') ? group.split(',') : [group.includes('..') ? '*' : group])
const writtenOut = (parts: readonly string[][], each: boolean): string[] => {
  let made = ['']
  let run = ''
  for (const choices of parts) {
    if (choices.length === 1) run += choices[0]
    else if (!each) run += '*'
    else {
      made = made.flatMap(start => choices.map(choice => start + run + choice))
      run = ''
    }
  }
  return made.map(start => start + run)
}
const expansions = (word: string, left: Left): string[] => {
  if (!word.includes('{') || !/,|\.\./.test(word)) return [word]
  let out = [word]
  for (let level = 0; level < LEVELS_MOST; level++) {
    const cut = out.map(item => item.split(GROUP).map((part, at) => (at % 2 === 0 ? [part] : choicesOf(part))))
    if (cut.every(parts => parts.length === 1)) return [...new Set([word, ...out])]
    const count = cut.reduce((sum, parts) => sum + parts.reduce((product, { length }) => product * length, 1), 0)
    const each = count <= BRACES_MOST && count * word.length <= left.chars
    if (each) left.chars -= count * word.length
    out = [...new Set(cut.flatMap(parts => writtenOut(parts, each)))]
  }
  return [word, ...out.map(item => (item.includes('}') ? `${item.slice(0, item.indexOf('{'))}*${item.slice(item.lastIndexOf('}') + 1)}` : item))]
}

const wordNames = (folder: Folder, word: string, left: Left, home?: string): Listed | undefined => {
  for (const spelled of expansions(word, left)) {
    if (!mayName(folder, spelled)) continue
    for (const reading of wordReadings(spelled)) {
      for (const place of placesOf(reading, folder.place)) {
        const named = listedIn(place, home)
        if (named) return named
      }
    }
  }
  return undefined
}

// Where a search's words are options, their values and its pattern; undefined: no search of the grep family. A folder
// added at the end: notFolders keeps a pattern with no folder after it, G11 judges the folder it runs in instead.
const searchSkips = (cmd: Command, emptyDropped: boolean): Set<number> | undefined => {
  const program = cmdName(cmd.argv[0] ?? '')
  return RECURSIVE_SEARCHES.has(program) ? notFolders(program, [...cmd.argv.slice(1), '.'], emptyDropped) : undefined
}
const BY_ACTION = /^(?:-\w*d|--di\w*)[= ]?recurse$/ // grep's `-d recurse`, one word or two
const isRecursive = ([program, ...words]: readonly string[]): boolean => {
  const flag = RECURSIVE_SEARCHES.get(cmdName(program))
  if (!flag) return true
  const grep = flag.test('-r')
  return words.some((word, at) => flag.test(word) || (grep && word.startsWith('-') && [word, `${word} ${words[at + 1]}`].some(said => BY_ACTION.test(said))))
}
const searchedFolder = (cmd: Command, folder: Folder, skips: Set<number>, left: Left, home?: string): string | null => {
  if (!isRecursive(cmd.argv)) return null
  const folders = cmd.argv.slice(1).filter((word, index) => word !== '--' && !skips.has(index))
  for (const word of folders.length > 0 ? folders : ['.']) {
    for (const spelled of expansions(word, left)) {
      if (!folder.tool && !worthReading(spelled)) continue
      for (const reading of wordReadings(spelled)) {
        for (const below of belowHomes(walk(reading, folder.place), home)) {
          const reached = below.length > 0 ? (onTheWay(below, LISTED) ?? listedAt(below)) : undefined
          if (reached) return toolSearchRefusal(word === '.' ? cmd.argv.join(' ') : word, reached.tool)
        }
      }
    }
  }
  return null
}

// The folder a cd leads to that the parser leaves unknown (`cd $CODEX_HOME`), and relative cds after it. beside: the
// parser names another folder (it follows no `builtin cd`, and PowerShell 7's bare `cd` goes home), so both are judged.
type Held = { dir: string; beside: boolean }
const HELD_MOST = 2048
const HOMING = new Set(['cd', 'chdir', 'sl', 'set-location'])
const heldAfter = ({ argv: typed, dir, shell }: Command, held: Held | null): Held | null => {
  const wrapped = cmdName(typed[0] ?? '') === 'builtin'
  const [program = '', ...words] = wrapped ? typed.slice(typed[1] === '--' ? 2 : 1) : typed
  const name = cmdName(program)
  if (!CD.bash.has(name) && !CD.powershell.has(name)) return held
  if (HOMING.has(name) && words.every(word => /^-[LPe@-]+$/.test(word))) return { dir: '~', beside: wrapped || shell === 'powershell' }
  const target = words.map(word => word.replace(/^-\w+:/, '')).find(word => !/^(?:-|\/d$)/i.test(word))
  if (target === undefined || target.length > HELD_MOST) return null
  // a path from the root: from a Windows folder the parser knows none
  if (/^[/\\]/.test(target) || startOf(target.split(/[/\\]/, 1)[0])) return { dir: target, beside: wrapped }
  if (/^[a-z]:/i.test(target)) return wrapped ? { dir: target, beside: true } : null
  const from = held?.dir ?? (wrapped ? dir : null)
  if (from === null || /[$%`]/.test(target) || from.length + target.length > HELD_MOST) return null
  return { dir: `${from}/${target}`, beside: wrapped || held?.beside === true }
}
const foldersAt = (dir: string | null, held: Held | null): (string | null)[] =>
  dir !== null && held?.beside ? [dir, held.dir] : [dir ?? held?.dir ?? null]

// The targets of the line's redirections (every parse drops them from the words) that may hold a listed name, the
// ones with part of one first (a program's `-> list[str]` is a wildcard here).
const redirectTargets = (raw: string): string[] => {
  const found = [...new Set([...raw.matchAll(REDIRECTED)].map(([, target = '']) => target.replace(/['"]/g, '')))]
  const named = new Set(found.filter(target => TARGET_NAMED.test(target)))
  return [...named, ...found.filter(target => !named.has(target) && worthReading(target))]
}

// A loop's word list is judged from each folder held in the line, the parser not saying which one the loop runs in: the
// last one and LISTED_FROM_MOST others of the first HELD_KEPT_MOST, those in a tool's folder before the rest. A list in
// a folder past them runs; the last one always counts.
const LISTED_FROM_MOST = 4
const HELD_KEPT_MOST = 64

// G11's words half: each command's words past its program, a loop's word list, and the line's redirect targets, from the
// folder it runs in.
export const toolWords = (parsed: Parsed, raw = ''): string | null => {
  const { home } = parsed
  const emptyDropped = EMPTY_WORD.test(raw)
  const targets = namesOn() ? redirectTargets(raw) : []
  const left: Left = { chars: GROWTH_MOST }
  const seen = new Set<string>() // places the targets were read from
  const kept: { dir: string | null; folder: Folder }[] = [] // by its place in foldersAt: a folder is read when it changes
  const foldersOf = (dirs: (string | null)[]): Folder[] =>
    dirs.map((dir, slot) => {
      const { [slot]: last } = kept
      if (last && dir?.length === last.dir?.length && (dir === last.dir || (dir ?? '').length > FOLDER_MOST)) return last.folder
      return (kept[slot] = { dir, folder: folderOf(dir, home) }).folder
    })
  const wordsNamed = (folder: Folder, words: readonly string[], skips?: Set<number>): string | null => {
    for (const [index, word] of words.entries()) {
      if (skips?.has(index) && BARE_WORD.test(word)) continue // `rg sessions docs`: the pattern
      const named = wordNames(folder, word, left, home)
      if (named) return refusal(word, named)
    }
    return null
  }
  const targetNamed = (folder: Folder): string | null => {
    const key = `${folder.place?.names.join('/')}:${folder.place?.depth}`
    if (seen.has(key)) return null
    seen.add(key)
    if (folder.tool && targets.length > 2 * TARGETS_MOST) return toolFileRefusal(targets[0], 'another tool', 'login') // unread
    return wordsNamed(folder, targets.slice(0, 2 * TARGETS_MOST))
  }
  let held: Held | null = null
  const lists = parsed.lists ?? []
  const ledTo = new Map<string, Held>() // by folder
  for (const cmd of parsed.commands) {
    const skips = searchSkips(cmd, emptyDropped)
    for (const folder of foldersOf(foldersAt(cmd.dir, held))) {
      const said =
        (skips && searchedFolder(cmd, folder, skips, left, home)) ??
        wordsNamed(folder, cmd.argv.slice(1), skips) ??
        (targets.length > 0 ? targetNamed(folder) : null)
      if (said) return said
    }
    held = heldAfter(cmd, held)
    if (held && lists.length > 0 && ledTo.size < HELD_KEPT_MOST) ledTo.set(`${held.beside} ${held.dir}`, held)
  }
  const listNamed = (dirsOf: (dir: string | null) => (string | null)[]): string | null => {
    for (const { words, dir } of lists) {
      for (const folder of foldersOf(dirsOf(dir))) {
        const said = wordsNamed(folder, words)
        if (said) return said
      }
    }
    return null
  }
  let said = listNamed(dir => foldersAt(dir, held))
  if (said || ledTo.size === 0) return said
  const others = [...ledTo.values()].filter(one => one !== held).map(one => ({ ...one, inTool: folderOf(one.dir, home).tool }))
  const first = others.sort((one, other) => Number(other.inTool) - Number(one.inTool)).slice(0, LISTED_FROM_MOST)
  for (const { dir: led, beside } of first) said ??= listNamed(dir => (dir === null || beside ? [led] : []))
  return said
}

// ---- a file tool's path

const GLOB_FROM_ROOT = /^(?:[/\\]|[a-z]:)/i
// G10 and G11 for a file tool that is no shell (Pi's read, ls, write, edit; grep and find: glob, which names files below
// path, '' for none): the path judged as a command's word is, a search as a recursive one, as written and then by the
// names it may open. path: from the root or a home. Throws on its own bug.
export const toolPath = (path: string, home?: string, glob?: string): string | null => {
  const own = home ? (resolvePath(null, home, undefined, home.startsWith('/')) ?? undefined) : undefined
  // `/x`: below the search to grep, the root's to find; `!`: left out by grep, no name
  const asked = glob === undefined || /^!?$|^!/.test(glob) ? [] : [`${path}/${glob}`, ...(GLOB_FROM_ROOT.test(glob) ? [glob] : [])]
  const words = [path, ...asked.flatMap(word => expansions(word, { chars: GROWTH_MOST }))]
  const at = { stdin: false, dir: path.startsWith('/') ? '/' : null, shell: 'bash' as const }
  const search = glob === undefined ? [] : [{ argv: ['rg', 'x', path], ...at }]
  const parsed: Parsed = { commands: [...search, { argv: ['cat', ...words], ...at }], uncertain: false, home: own, fallbackDir: null }
  const claude = (): string | null => {
    for (const word of words) {
      for (const reading of wordReadings(word)) {
        const kind = claudeFile(reading, own)
        if (kind) return claudeFileRefusal(word, kind)
      }
    }
    return claudeWords(parsed)
  }
  const tool = (): string | null => toolWords(parsed)
  return claude() ?? tool() ?? byNames(claude, tool)
}
