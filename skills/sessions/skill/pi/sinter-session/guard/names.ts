// The names a path as written may open: Windows opens one file by many spellings, a guard matching text must know them.
// harness/antigravity/guard_names.py ports it (same readings, same order), tests/windows_names.ts holds the cases of
// both. Measured on Windows 11, NTFS. Every reading is one more beside the path as written, never instead of it: it
// only adds refusals. Linear in the path. The names are off (each path only as written) but inside withNames, which the
// guard calls last, with a time limit, after its verdict on the line as written: so no reading here can cost a refusal.
// Blind to a cd to a drive's current folder (`cd C:x`), to curl's `{a,b}`, to a cd from the drive's root
// (`cd /Users/x`: folders.ts leaves that folder unknown), to a path a program's own text puts together.

// What a program strips before the path: `-Path:x`, `-T//host/x`, `/G:x`, `if=x`, `file:`, PowerShell's provider,
// curl's `@x`, `any name=@ x`, `any name@x`, cmd's `copy a+x` (these three open no wildcard: `s/ +.*//` is a pattern).
// `(?![ \t])`: a run of blanks is given back at once, never blank by blank
const LEAD =
  /^(?:[-\u2013-\u2015]+\w[\w-]*?(?:[:=]|(?=[@.~$%/\\]))|\/\w+:|file:|(?:[\w.]+[/\\])?filesystem::|(?:[^=]*?=[@<][ \t]*(?![ \t])|[^@=]*@[ \t]*(?![ \t])|[^+]*\+)(?=[^*?[{]*$)|[\w.-]*=)/i
const FLAGS = /^[-\u2013-\u2015]\w{1,3}(?=[^])/ // one-letter flags, the value joined: `-sTname`
const PATH_MOST = 131072 // Linux hands a program no longer word, Windows none over 32,767
const STARTS_MOST = 16 // `-Fx=@file:` gives half as many
const URL_END = /[?#][^]*/ // of a `file:` address
const HERE = /^(?:\$\{?(?:env:)?PWD\}?|%CD%|~\+)(?=[/\\])/i // the folder the command runs in
// On a whole line, before a parse cuts it: that folder asked of a command; cmd's own verb joined to its path
const HERE_ASKED = /(?:\$\(\s*(?:pwd(?:\s+-[a-z])?|gl|\(?get-location\)?(?:\.path)?|\$pwd(?:\.path)?)\s*\)|`pwd`|%cd:~[-\d,]*%)(?=["']?[/\\])/gi
const ASKS_MOST = 256 // a parse's time grows with their square, and a changed line may bring in ones that quotes hid
const VERB_JOINED = /(?<![\w./\\-])(?:type|copy|move|ren|rename|del|erase|cd|chdir|pushd)(?="|\.\.?[/\\])/gi
// Past ASKS_MOST: a name in the quotes (JSON's `"type": "x"` has none)
const VERB_PATH = /(?<![\w./\\-])(?:type|copy|move|ren|rename|del|erase|cd|chdir|pushd)(?="[\w.~$%*/\\-][^"\n]*"|\.\.?[/\\])/i
const QUOTES = /['"]/g // inside a word: curl's `x=@"name"`
const OTHER_ROOT = /^(?:[/\\]{2}|[/\\]\?\?[/\\]|[/\\]proc[/\\])/i // a share, a device path, Git Bash's /proc
const DISK = /^([a-z])(?::[. ]*|\$[^]*)$/i // there: `C:`, the administrative share `C$`
const HOMES_LINK = /^(?:documents and settings|docume~\d+)$/i // on every Windows, to Users
const HOMES = /^(?:users|home|documents and settings|docume~\d+)$/i
const VARIABLE = /^\$\{?env:\w+\}?/i // its colon starts no stream
const SEPARATORS = /[/\\]+/
// Programs reading their arguments in the ANSI code page (findstr, sort, tar) get the nearest ASCII character: NFKD
// gives most, this table the rest that Windows' code pages 125x, 874, 932-950, 437, 850-866 map to a path's character.
const NEAREST: Record<string, string> = {
  '-': '\xad\u2010\u2011\u2012\u2013\u2014\u2015\u2194\u2212\u2213\u2500\u2502\u250c\u2518\u252c' +
    '\u2534\u2550\u2552\u2554\u255b\u255c\u255d\u2564\u2565\u2566\u2567\u2568\u2569\u2580\u2588' +
    '\u2591\u2592\u2593\u25ac',
  '.': '\u2026', '/': '\xb4\u2044\u2215', '0': '\u0660\u2081\u25cb\u25d9\u263c', '1': '\xbc\xbd\u0661',
  '2': '\u0662', '3': '\xbe\u0663', '4': '\u0664', '5': '\u0665', '6': '\u0666', '7': '\u0667', '8': '\u0668\u221e',
  '9': '\u0669\u2078', ':': '\u0589\u2236', '\\': '\u20a9\u2216', '_': '\xaf\u02cd\u0331\u0332\u2017\u2584\u30fc',
  'a': '\xc6\xe6\u03b1', 'b': '\u0180', 'c': '\xa2\xa9', 'd': '\xd0\xf0\u0110\u0111\u0189\u03b4\u266a\u266b',
  'e': '\u03b5\u2107\u212e', 'f': '\u0191\u0192\u03a6\u03c6', 'g': '\u01e4\u01e5\u0261\u0393',
  'h': '\u0126\u0127\u04bb', 'i': '\u0131\u0197', 'l': '\xa3\u0141\u0142\u019a\u20a4\u221f\u2514\u2558\u2559\u255a',
  'n': '\u2229', 'o': '\xd8\xf8\u0152\u0153\u019f\u03a9\u20dd\u2126\u2205\u263a\u263b\u3007',
  'p': '\u03c0\u20a7\u2118', 'r': '\xae', 's': '\xdf\u01a9\u03a3\u03c3\u2211',
  't': '\xde\xfe\u0166\u0167\u01ab\u01ae\u0398\u03c4\u2122', 'u': '\xb5\u03bc', 'v': '\u2193\u221a\u2713',
  'x': '\xd7', 'y': '\xa5', 'z': '\u01b6', '~': '\u02dc\u0303\u223c\u2248',
}
const pairs = Object.entries(NEAREST).flatMap(([plain, chars]) => [...chars].map(char => [char, plain] as const))
const ANSI = new Map(pairs)
const ASCII = /^[\0-\x7f]*$/
export const isAscii = (text: string): boolean => ASCII.test(text)

let on = false
let until = 0 // performance.now() after which opened() throws
let spent = false // opened() threw, whoever caught it
let unread = false // a part was past PATH_MOST or ASKS_MOST
const NAMES_MS = 1000 // one rule's time for the names a line's paths may open
// The answer once it is up: what was not read may name a file no line may open.
export const TIME_TEXT =
  'guard: the time for checking this line ran out before the check was done, so it did not run. Split it into shorter ' +
  'commands; write a long file with the file tool. A short line refused this way: the computer is busy, try again.'
export const SIZE_TEXT =
  `guard: this line holds more than the guard reads (a word over ${PATH_MOST} characters, or over ${ASKS_MOST} command ` +
  'substitutions and a path beside $(pwd) or a joined command), so it did not run. Split it into shorter commands; ' +
  'write a long text with the file tool.'
export const namesOn = (): boolean => on
// `run`'s refusal (synchronous) with the names on, for `ms`: TIME_TEXT once they are up, SIZE_TEXT where a part was not
// read, null on a bug in a reading. The one way to turn them on: off is the state everywhere else.
export const withNames = (ms: number, run: () => string | null): string | null => {
  on = true
  spent = unread = false
  until = performance.now() + ms
  let said: string | null = null
  try {
    said = run()
  } catch {
    // a bug: the verdict on the line as written stands
  } finally {
    on = false
  }
  return said ?? (spent ? TIME_TEXT : unread ? SIZE_TEXT : null)
}
// Each rule with the names on, on its own time: a rule's own refusal before another's TIME_TEXT or SIZE_TEXT.
export const byNames = (...rules: (() => string | null)[]): string | null => {
  let late: string | null = null
  for (const rule of rules) {
    const said = withNames(NAMES_MS, rule)
    if (said && said !== TIME_TEXT && said !== SIZE_TEXT) return said
    late ??= said
  }
  return late
}

// `command` with the folder it runs in as `.` where it asks for it (`$(pwd)/x`), and cmd's verbs cut from a path joined
// to them (`type..\x`). Names off or past ASKS_MOST: `command`.
export const lineNamed = (command: string): string => {
  if (!on) return command
  if (command.split(/\$\(|`/).length <= ASKS_MOST + 1) return command.replace(HERE_ASKED, '.').replace(VERB_JOINED, '$& ')
  if (command.search(HERE_ASKED) >= 0 || VERB_PATH.test(command)) unread = true
  return command
}

// `text` as a program reading ANSI arguments gets it: each character's nearest ASCII one, where there is one.
export const ansiText = (text: string): string => {
  if (isAscii(text)) return text
  let out = ''
  for (const written of text) {
    const char = ANSI.get(written) ?? written
    if (isAscii(char)) {
      out += char
      continue
    }
    const plain = [...char.normalize('NFKD').replace(/\p{M}/gu, '')].map(part => ANSI.get(part) ?? part).join('')
    out += plain !== '' && isAscii(plain) ? plain : char
  }
  return out
}

// The name one segment opens: a stream suffix cut, trailing dots and blanks dropped (`.` and `..` stay). By hand: a
// regex end anchor is quadratic.
const segmentName = (segment: string): string => {
  const kept = VARIABLE.exec(segment)?.[0].length ?? 0
  const colon = segment.indexOf(':', kept)
  const name = colon < 0 ? segment : segment.slice(0, colon)
  let end = name.length
  while (end > 0 && (name[end - 1] === '.' || name[end - 1] === ' ')) end--
  return name.slice(0, end) || name
}

const joined = (root: string, segments: string[]): string =>
  root +
  segments
    .map(segmentName)
    .filter(name => name !== '')
    .map(name => (HOMES_LINK.test(name) ? 'Users' : name))
    .join('/')

// `name` with every folder a `..` leaves again dropped, `.` too: such a folder need not exist, and may be spelled
// like a variable (`a%/../x`).
const stepped = (name: string): string => {
  const lead = /^(?:[a-z]:)?\//i.exec(name)?.[0] ?? ''
  const kept: string[] = []
  for (const part of name.slice(lead.length).split('/')) {
    if (part === '..' && kept.length > 0 && kept[kept.length - 1] !== '..') kept.pop()
    else if (part !== '.' && !(part === '..' && lead !== '')) kept.push(part)
  }
  return lead + kept.join('/')
}

const unquoted = (text: string): string => {
  try {
    return decodeURIComponent(text)
  } catch {
    return text
  }
}

// The readings of `path` by Windows' own rules, `/` between segments.
const windowsNames = (path: string): string[] => {
  const segments = path.split(SEPARATORS)
  if (OTHER_ROOT.test(path)) {
    const disk = segments.findIndex(segment => DISK.test(segment))
    const homes = segments.findIndex(segment => HOMES.test(segmentName(segment)))
    const onDisk = disk < 0 ? [] : [joined(`${segments[disk][0]}:/`, segments.slice(disk + 1))]
    return [...onDisk, homes < 0 ? joined('/', segments) : joined('C:/', segments.slice(homes))]
  }
  if (/^[a-z]:/i.test(path)) {
    const rest = path.slice(2).split(SEPARATORS)
    const absolute = joined(`${path.slice(0, 2)}/`, rest)
    return rest[0] === '' ? [absolute] : [joined('', rest), absolute] // `C:x`: x in the drive's current folder
  }
  return [joined(/^[/\\]/.test(path) ? '/' : '', segments)]
}

// Every reading of `path`, itself first: what a program strips before it dropped, its ANSI spelling, each as Windows
// opens it. A relative reading is relative to the folder the command runs in. Names off or past PATH_MOST:
// `path` alone.
export const opened = (path: string): string[] => {
  if (!on) return [path]
  if (path.length > PATH_MOST) {
    unread = true
    return [path]
  }
  if (performance.now() > until) {
    spent = true
    throw new Error('names: time spent')
  }
  const starts = [...new Set([path, path.replace(QUOTES, '')])]
  for (const start of starts) {
    if (starts.length >= STARTS_MOST) break
    const lead = LEAD.exec(start)?.[0]
    const flags = FLAGS.exec(start)?.[0].length ?? 0
    const found = lead === undefined ? [] : [start.slice(lead.length)]
    if (lead?.toLowerCase() === 'file:') found.push(unquoted(start.slice(lead.length).replace(URL_END, '')))
    for (let at = 2; at <= flags; at++) found.push(start.slice(at))
    if (HERE.test(start)) found.push(start.replace(HERE, '.'))
    for (const rest of found) if (rest !== '' && !starts.includes(rest)) starts.push(rest)
  }
  const all = [...starts, ...starts.filter(start => !isAscii(start)).map(ansiText)]
  const names = all.flatMap(windowsNames)
  return [...new Set([...all, ...names, ...names.map(stepped)])].filter(name => name !== '')
}
