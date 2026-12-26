// G5: a recursive search over a whole drive or home folder (CIDE #23, 2026-10-30). Three Git Bash `find /` runs hunting
// Sinter files outlived their agents for 3-4 h and held ~30M handles; every test on the machine ran 6x slower. A tool
// call past its timeout moves to the background and keeps running, so nothing ever ends such a search. Acts in every
// project: the cost is the machine's. Pure. What it cannot read (a variable, a script's own walk) it lets through.
// Blind spots (j439): a command built at run time (`iex $text`, `& $name`, `bash -c "$cmd"`), an alias or function
// set in a profile (`function ff { gci -r C:/ }`), PowerShell splatting (`gci @options`): read as no search. A link to
// a drive or home, a cd to a share or a device path: not followed (no disk here).

import { cmdName, colonOf, flagValue, POWERSHELL_PATH, resolvePath, VARIABLE, type Command } from './shell.ts'

// A drive typed as its administrative share (`//localhost/C$/x`) or a device path (`//?/C:/x`)
const SHARE_DRIVE = /^\/\/[^/]+\/([a-zA-Z])\$(?=\/|$)/
const DEVICE_DRIVE = /^\/\/[?.]\/(?=[a-zA-Z]:)/
const HOMES_LINK = /^([a-z]:)\/documents and settings(?=\/|$)/ // on every Windows, to Users

const MAX_DEPTH = 3 // `find / -maxdepth 2`: a bounded look at the top of a drive stays allowed

// Whether `path` names a drive, the filesystem's root, a home folder or the folder holding the homes. shell
// 'powershell' on Windows reads `/d` as the folder `\d` on the cwd's drive; else (Git Bash) as drive D: (j396 M3).
export const drivePath = (path: string, dir: string | null, home?: string, shell?: Command['shell']): boolean => {
  if (path === '') return false
  // Cut from the first segment holding a wildcard: `C:\*.sln`, `C:\Users\*\x` search from `C:/`, `C:/Users/` (D-F9).
  const text = path
    .replace(/\\/g, '/')
    .replace(DEVICE_DRIVE, '')
    .replace(SHARE_DRIVE, '$1:')
    .replace(/\/[^/]*[*?].*$/, '/')
  if (VARIABLE.test(text.replace(/\/+$/, ''))) return true
  if (/^\/+$/.test(text) || (shell !== 'powershell' && /^\/mnt\/[a-zA-Z]\/*$/.test(text))) return true
  const posix = dir?.startsWith('/') ?? false
  let typed = text
  if (shell === 'powershell' && !posix && /^\/[^/]/.test(text)) {
    const drive = /^[a-zA-Z]:/.exec(dir ?? '')?.[0]
    if (drive === undefined) return false
    typed = drive + text
  }
  const full = resolvePath(dir, typed, home, posix)
  if (full === null) return false
  const same = (value: string) => {
    const clean = value.replace(/\\/g, '/').replace(/\/+$/, '')
    return posix ? clean : clean.toLowerCase().replace(HOMES_LINK, '$1/users')
  }
  const target = same(full)
  if (target === '' || /^[a-z]:$/.test(target)) return true
  if (!home) return false
  const homeFolder = same(home)
  return target === homeFolder || target === homeFolder.replace(/\/[^/]*$/, '')
}

const flags = (args: string[]) => args.filter(a => a.startsWith('-'))
const words = (args: string[]) => args.filter(a => !a.startsWith('-'))
const orHere = (roots: string[]) => (roots.length > 0 ? roots : ['.'])
const bounded = (args: string[], flag: RegExp) => {
  const at = args.findIndex(a => flag.test(a))
  return at >= 0 && Number(args[at + 1]) <= MAX_DEPTH
}
// The number after a depth flag, after its colon (`-Depth:9`, j439 M1) or past a blank one (`-Depth: 9`); NaN when
// absent. Unreadable (`5kb`, none) = past any bound: fails closed (j439 (a)).
const depthOf = (args: string[], flag: RegExp) => {
  const at = args.findIndex(a => flag.test(a))
  if (at < 0) return NaN
  const value = flagValue(args, at)[0]
  const depth = value === null || value.trim() === '' ? NaN : Number(value)
  return Number.isNaN(depth) ? Infinity : depth
}
// Git Bash's ls/dir recursion: -R alone or combined (-lR, -1R), --recursive down to --rec (j439 review M3).
const POSIX_RECURSIVE = /^(-[a-zA-Z0-9]*R|--rec(u(r(s(i(v(e)?)?)?)?)?)?$)/
// cmd takes switches glued (`/s/b` = `/s /b`); `/?` anywhere asks for help: no root (j396 M2, M4; j439 M2).
const GLUED = /^(\/\/?[a-z?](:[^/]*)?){2,}$/i
const CMD_SWITCH = /^\/\/?[a-z?](:.*)?$/i
const HELP = /^\/\/?\?$/
// tree/where split glued text only into their own switches: Git Bash's `tree /c/d` is a path (j439 M3).
const KNOWN_SWITCHES: Record<string, string> = { tree: 'fa?', where: 'rqft?' }
const cmdSwitches = (args: string[], known?: string) =>
  args.flatMap(a => {
    const parts = GLUED.test(a) ? (a.match(/\/\/?[^/]+/g) ?? [a]) : [a]
    return known === undefined || parts.every(part => known.includes(part.replace(/^\/+/, '').charAt(0).toLowerCase()))
      ? parts
      : [a]
  })
const helpOnly = (args: string[]) => args.some(a => HELP.test(a))

const findRoots = (args: string[]): string[] | null => {
  if (bounded(args, /^-maxdepth$/)) return null
  let i = 0
  while (i < args.length && /^-([HLP]|O\d*|D)$/.test(args[i])) i += args[i] === '-D' ? 2 : 1
  const roots: string[] = []
  for (; i < args.length && !/^[-(!]/.test(args[i]); i++) roots.push(args[i])
  return orHere(roots)
}

const POWERSHELL_VALUE = /^-(filter|include|exclude|attributes|depth|de|dep|dept|fi|in|ex|at)$/i
const RECURSE = /^-r(e(c(u(r(s(e)?)?)?)?)?)?(:\$true)?$/i // -Recurse:$true too
const ABSOLUTE = /^([a-zA-Z]:|[\/\\~$%])/ // drive, root, home or a variable: its meaning needs no cwd
const DEPTH = /^-de(p(t(h)?)?)?(:.*)?$/i // `-Depth:N` too (j439 M1)

const listRoots = (name: string, typed: string[], shell: Command['shell']): string[] | null => {
  const args = name === 'dir' ? cmdSwitches(typed) : typed
  const depth = depthOf(args, DEPTH) // -Depth past the bound recurses without -Recurse (j396 M2)
  const recursive = depth > MAX_DEPTH || args.some(a => RECURSE.test(a))
  const posixRecursive = args.some(a => POSIX_RECURSIVE.test(a))
  // `/?` is help only when no other reading recurses: a value in PowerShell, a path in Git Bash (j439 I1)
  if (name === 'dir' && helpOnly(args) && !recursive && !posixRecursive) return null
  if (name === 'dir' && args.some(a => /^\/\/?s$/i.test(a))) return orHere(args.filter(a => !CMD_SWITCH.test(a)))
  if (shell === 'powershell') {
    if (!recursive || depth <= MAX_DEPTH) return null
    const roots: string[] = []
    const values: string[] = [] // a flag's value typed absolute, also a root (j439 R2: `-Filter "-in" C:/`)
    for (let i = 0; i < args.length; ) {
      const flag = args[i].startsWith('-') ? colonOf(args[i])[0] : ''
      if (POWERSHELL_PATH.test(flag) || POWERSHELL_VALUE.test(flag)) {
        const [value, next] = flagValue(args, i) // `-Path:X` too (review M1)
        if (POWERSHELL_PATH.test(flag) && value !== null) roots.push(value)
        else if (value !== null && ABSOLUTE.test(value)) values.push(value)
        i = next
      } else {
        if (!args[i].startsWith('-')) roots.push(args[i])
        i++
      }
    }
    return [...orHere(roots), ...values]
  }
  return posixRecursive ? orHere(words(args)) : null
}

// Words past the pattern: the first word is the pattern unless a flag gave it (or, for ripgrep, there is none).
const pastPattern = (args: string[], named: RegExp) => {
  const all = words(args)
  return orHere(flags(args).some(a => named.test(a)) ? all : all.slice(1))
}

// The folders a command searches through recursively, as typed; null when it is no recursive search.
const searchRoots = (cmd: Command): string[] | null => {
  const name = cmdName(cmd.argv[0])
  const args = cmd.argv.slice(1)
  switch (name) {
    case 'find': // PowerShell's `find` is Windows' text search of named files, where `/c` means count
      return cmd.shell === 'powershell' ? null : findRoots(args)
    case 'ls':
    case 'dir':
    case 'gci':
    case 'get-childitem':
      return listRoots(name, args, cmd.shell)
    case 'grep':
    case 'egrep':
    case 'fgrep':
    case 'zgrep':
      return args.some(a => /^-[a-zA-Z]*[rR]/.test(a) || /^--(dereference-)?recursive$/.test(a))
        ? pastPattern(args, /^(-[a-zA-Z]*[ef]|--regexp(=.*)?|--file(=.*)?)$/)
        : null
    case 'rg':
    case 'ag':
    case 'ack':
    case 'fd':
    case 'fdfind':
      return pastPattern(args, /^(-e|-f|--regexp(=.*)?|--file(=.*)?|--files)$/)
    case 'du':
      return orHere(words(args))
    case 'tree': {
      const switched = cmdSwitches(args, KNOWN_SWITCHES.tree)
      return helpOnly(switched) ? null : orHere(words(switched).filter(a => !/^\/[fa?]$/i.test(a)))
    }
    case 'where': {
      const switched = cmdSwitches(args, KNOWN_SWITCHES.where)
      if (helpOnly(switched)) return null
      const at = switched.findIndex(a => /^\/\/?r$/i.test(a))
      const root = at < 0 ? undefined : switched.slice(at + 1).find(a => !a.startsWith('/')) // past switches (j439 (c))
      return root === undefined ? null : [root]
    }
    default:
      return null
  }
}

const refusal = (shown: string) =>
  `Refused by the guard mod (guard G5): \`${shown}\` searches a whole drive or home folder. It can run for hours, ` +
  'slows every session on this machine, and keeps running after the agent that started it is gone (CIDE #23). ' +
  'Search the folder the file is in, with Glob or Grep. Where things are: a skill: its base directory, printed ' +
  'when it loads (installed ones: `~/.claude/skills/<name>`). A plugin: ' +
  '`~/.claude/plugins/cache/<marketplace>/<plugin>/<version>`. A plan\'s SDD workspace: ' +
  '`<repo>/.superpowers/sdd/<plan>`. Mod API types (`claude-code.d.ts`, which also declares `claude-code/testing`): ' +
  '`$TEMP/claude/bundled-skills/<version>/<hash>/plugin-authoring/types`, or load the plugin-authoring skill.'

export const driveSearch = (cmd: Command, home?: string): string | null => {
  const root = searchRoots(cmd)?.find(path => drivePath(path, cmd.dir, home, cmd.shell))
  return root === undefined ? null : refusal(`${cmdName(cmd.argv[0])} ${root}`)
}

// Glob and Grep run a real walk too. `pattern` is Glob's: absolute, it names where the walk starts.
export const driveTool = (
  tool: string,
  path: string | undefined,
  pattern: string | undefined,
  dir: string | null,
  home?: string,
): string | null => {
  const start = pattern?.replace(/\\/g, '/').match(/^(?:[a-zA-Z]:)?\/[^*?[{]*/)?.[0].replace(/[^/]*$/, '')
  const root = path ?? start ?? '.'
  return drivePath(root, dir, home) ? refusal(`${tool} ${root}`) : null
}
