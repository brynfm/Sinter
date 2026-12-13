// The folder each command runs in (design §4.1): path resolution, PowerShell path flags, the cd/pushd/popd walk with
// its carried facts (j441). shell.ts re-exports the names its importers read.

import type { Shell } from './shell.ts'

// An absolute path, or null when it cannot be known here. Windows: forward slashes, upper-case drive, MSYS
// `/c/...` read as a drive. POSIX (`posix`, else a base starting with `/`): `/` rooted, `\` an ordinary character.
// A home or drive variable, typed whole: G5 reads it as that folder; a cd to a home one moves home.
// $X, ${X}, $env:X, ${env:X}, %X%: guard_windows.py HOME_OR_DRIVE_VARIABLE
export const VARIABLE = /^(\$\{?(env:)?(HOME|USERPROFILE|HOMEDRIVE|SYSTEMDRIVE)\}?|%(USERPROFILE|HOMEDRIVE|SYSTEMDRIVE)%)$/i

// Every prefix of -Path, -PSPath, -LiteralPath; ambiguous -p, -l count too: over-refusing is safe (j439 R1).
export const POWERSHELL_PATH = /^-(p(a(t(h)?)?)?|ps(p(a(t(h)?)?)?)?|l(i(t(e(r(a(l(p(a(t(h)?)?)?)?)?)?)?)?)?)?|lp)$/i
// `-Name:value` -> [`-Name`, value]; no colon -> [arg, ''].
export const colonOf = (arg: string): [string, string] => {
  const at = arg.indexOf(':')
  return at < 0 ? [arg, ''] : [arg.slice(0, at), arg.slice(at + 1).trim()]
}
// [value, index past it] of the flag at args[at]: after its colon, else the next word unless that word is a flag
// (then none: j439 N1).
export const flagValue = (args: string[], at: number): [string | null, number] => {
  const value = colonOf(args[at])[1]
  if (value !== '') return [value, at + 1]
  const next = args[at + 1]
  return next !== undefined && !next.startsWith('-') ? [next, at + 2] : [null, at + 1]
}

export const resolvePath = (
  base: string | null,
  path: string,
  home?: string,
  posix = base?.startsWith('/') ?? false,
): string | null => {
  if (/[$`*?]/.test(path)) return null
  if (posix) {
    let p = path
    if (p === '~' || p.startsWith('~/')) {
      if (!home) return null
      p = home + p.slice(1)
    }
    if (!p.startsWith('/')) {
      if (base === null) return null
      p = `${base}/${p}`
    }
    const out: string[] = []
    for (const part of p.split('/')) {
      if (part === '' || part === '.') continue
      if (part === '..') out.pop()
      else out.push(part)
    }
    return '/' + out.join('/')
  }
  let p = path.replace(/\\/g, '/')
  if (p === '~' || p.startsWith('~/')) {
    if (!home) return null
    p = home.replace(/\\/g, '/') + p.slice(1)
  }
  p = p.replace(/^\/cygdrive\/([a-zA-Z])(?=\/|$)/, '$1:').replace(/^\/([a-zA-Z])(?=\/|$)/, '$1:')
  let parts: string[]
  if (/^[a-zA-Z]:/.test(p)) parts = [p[0].toUpperCase() + ':', ...p.slice(2).split('/')]
  else if (p.startsWith('/')) return null
  else if (base === null) return null
  else parts = [...base.split('/'), ...p.split('/')]
  const out: string[] = []
  for (const part of parts) {
    if (part === '' || part === '.') continue
    if (part === '..') {
      if (out.length > 1) out.pop()
      continue
    }
    out.push(part)
  }
  return out.length === 1 ? out[0] + '/' : out.join('/')
}

// j441: carry facts beside a folder so ordinary relative steps need not read the whole path again.
// claude: the path may hold `claude` (any case; false = it does not), set from each cd's word (G10, claudefiles.ts).
// segments: the path is resolvePath's own output (`resolvePath(x, '.') === x`) with this many segments (posix `/`: 0;
// Windows `X/`: 1), so a relative cd extends it; -1: not known so, the next cd resolves whole. posix: starts with `/`.
export type Folder = {
  path: string | null
  claude: boolean
  segments: number
  posix: boolean
  fileHint?: boolean
  parent?: Folder // Only an already known direct parent. No path copied to build a chain.
}
// j477: every G10 file name contains one of these fragments or a wildcard. Keep the folder test for recursive searches.
export const fileHint = (word = ''): boolean => /creden|histor|\.jso|[*?[]/i.test(word)
const CLAUDE = /claude/i
const holdsClaude = (text: string | undefined): boolean => text !== undefined && CLAUDE.test(text)
export const UNKNOWN: Folder = { path: null, claude: false, segments: -1, posix: false } // a relative word resolves to null
// A path read whole, O(its length): the session's folder, home, a result no longer than its cd word, a first cd.
export const folderAt = (path: string | null, claude = holdsClaude(path ?? undefined)): Folder => {
  if (path === null) return UNKNOWN
  const posix = path.startsWith('/')
  let segments = -1
  if (path !== '' && resolvePath(path, '.') === path) {
    if (posix) segments = path === '/' ? 0 : path.split('/').length - 1
    else segments = path.endsWith('/') ? 1 : path.split('/').length
  }
  return { path, claude, segments, posix, fileHint: fileHint(path) }
}

// The prefix before an appended slash, dropping a root's trailing slash.
const prefixOf = (path: string, posix: boolean, segments: number) =>
  segments === (posix ? 0 : 1) ? path.slice(0, -1) : path

// resolvePath(from.path, path, home) as a Folder. Reuse a known parent on backtracking, else cut at the last slash.
export const stepPath = (from: Folder, path: string, home?: string): Folder => {
  const base = from.path
  const { posix } = from
  const alone = resolvePath(null, path, home, posix)
  if (alone !== null || base === null) return folderAt(alone) // no base read: the result holds only path and home
  const p = posix ? path : path.replace(/\\/g, '/')
  if (/[$`*?]/.test(path) || (!posix && p.startsWith('/'))) return UNKNOWN // resolvePath's null
  if (from.segments < 0 || p === '~' || p.startsWith('~/')) {
    const whole = resolvePath(base, path, home, posix)
    return folderAt(whole, from.claude || holdsClaude(path) || holdsClaude(home))
  }
  let kept = prefixOf(base, posix, from.segments)
  let keptSegments = from.segments
  let anchor: Folder | undefined = from
  const added: string[] = []
  for (const part of p.split('/')) {
    if (part === '' || part === '.') continue
    if (part !== '..') added.push(part)
    else if (added.length > 0) added.pop()
    else if (keptSegments > (posix ? 0 : 1)) { // Windows keeps its first segment (the drive)
      keptSegments--
      anchor = anchor?.parent
      kept = anchor?.path ? prefixOf(anchor.path, posix, keptSegments) : kept.slice(0, kept.lastIndexOf('/'))
    }
  }
  const segments = keptSegments + added.length
  const joined = added.length > 0 ? `${kept}/${added.join('/')}` : kept
  const result = posix ? (segments === 0 ? '/' : joined) : segments === 1 ? `${joined}/` : joined
  const parent = added.length === 1 ? anchor : added.length === 0 ? anchor?.parent : undefined
  const hint = from.fileHint !== false || fileHint(path)
  return { path: result, claude: from.claude || holdsClaude(path), segments, posix, parent, fileHint: hint }
}

export const CD: Record<Shell, Set<string>> = {
  bash: new Set(['cd', 'pushd', 'popd']),
  powershell: new Set(['cd', 'chdir', 'sl', 'set-location', 'pushd', 'push-location', 'popd', 'pop-location']),
}

export const changeDir = (
  name: string,
  argv: string[],
  shell: Shell,
  dir: Folder,
  home: string | undefined,
  pushed: Folder[],
): Folder => {
  if (name === 'popd' || name === 'pop-location') return pushed.pop() ?? UNKNOWN
  const args: string[] = []
  for (let i = 1; i < argv.length; i++) {
    const a = argv[i]
    if (shell === 'powershell' && /^-pas(s(t(h(r(u)?)?)?)?)?$/i.test(a)) continue // -PassThru, any prefix past -pa
    if (shell === 'powershell' && a.startsWith('-') && POWERSHELL_PATH.test(colonOf(a)[0])) {
      const [value, next] = flagValue(argv, i) // `-Path:X` too (j439 R1)
      if (value !== null) args.push(value)
      i = next - 1
      continue
    }
    if (shell === 'powershell' && /^-stackname$/i.test(a)) i++
    else if (shell === 'bash' && /^(-[LPe@]+|--)$/.test(a)) continue
    // cmd's `cd /d X` (a cmd /c program is read as Bash): /d switches drive too, never the target (j396 M5)
    else if (shell === 'bash' && /^\/d$/i.test(a) && i + 1 < argv.length) continue
    else args.push(a)
  }
  if (name === 'pushd' || name === 'push-location') pushed.push(dir)
  if (args.length === 0) {
    if (shell === 'powershell') return dir
    if (name === 'pushd' || !home) return UNKNOWN
    return folderAt(resolvePath(null, home, undefined, home.startsWith('/')))
  }
  const variable = args[0].replace(/\\/g, '/').replace(/\/+$/, '')
  if (VARIABLE.test(variable)) {
    // $HOME, ${HOME}, %USERPROFILE%: home; a drive variable: unknown (j439 M5, as guard_windows.py)
    if (home === undefined || !/HOME\}?$|USERPROFILE/i.test(variable)) return UNKNOWN
    return folderAt(resolvePath(null, home, undefined, home.startsWith('/')))
  }
  if (/^\/+$/.test(args[0])) return folderAt('/') // Git Bash's root: resolvePath takes `/`-rooted paths as unknown on Windows
  return args[0] === '-' ? UNKNOWN : stepPath(dir, args[0], home)
}
