// G12 for the file tools (j509, codex-period review F2): register.ts FILE_TOOLS (Write, Edit, MultiEdit, NotebookEdit).
// - The guard's own list (`sinter/guard-paths.json`, its 8.3 form too): refused always, the list missing, empty or
//   unreadable included (a wiped list turns G12 off; on sandbox machines no settings deny covers it, plan R18).
// - A writeProtected entry of the list (privacy.json, .sinter-project, high-water, Pi handoffs): refused.
// The target as the disk opens it: relative -> the session's folder, `~` -> home; `.`/`..` resolved; Windows: either
// slash, a `\\?\`/`\\.\` prefix and this machine's admin share (`\\localhost\C$\`) read as the drive, an NTFS stream
// (`::$DATA`) and trailing dots and blanks dropped. Pure: no disk, no `$`.

import { protectedPath, protectedRefusal, type GuardPaths } from './privatepaths.ts'

const BACKSLASH = String.fromCharCode(92)
const DRIVE = /^[a-z]:/i
const DEVICE_PREFIX = /^\/\/[?.]\//
const LOCAL_SHARE = /^\/\/(?:localhost|127\.0\.0\.1)\/([a-z])\$(?=\/|$)/i
const TRAILING = /[. ]+$/
const LIST_NAME = /^(?:guard-paths\.json|gu[^.~/]{0,5}~\d+\.jso)$/i // 8.3: GUARD-~1.JSO, hashed GU1A2B~1.JSO

// The absolute `/` path the call writes; null: no folder for a relative path, or a share of another machine.
export const targetOf = (path: string, cwd: string | null, home: string | undefined): string | null => {
  const windows = [path, cwd ?? '', home ?? ''].some(text => DRIVE.test(text) || text.startsWith(BACKSLASH))
  const slashed = (text: string) => (windows ? text.split(BACKSLASH).join('/') : text)
  let text = slashed(path).replace(DEVICE_PREFIX, '').replace(LOCAL_SHARE, '$1:')
  if (text === '~' || text.startsWith('~/')) {
    if (!home) return null
    text = slashed(home) + text.slice(1)
  }
  if (windows && DRIVE.test(text) && text[2] !== '/') text = text.slice(2) // `C:x`: the drive's own folder, read as cwd's
  if (!text.startsWith('/') && !(windows && DRIVE.test(text))) {
    if (!cwd) return null
    text = `${slashed(cwd)}/${text}`
  }
  if (windows && text.startsWith('//')) return null
  if (windows && text.startsWith('/')) text = DRIVE.test(cwd ?? '') ? `${(cwd ?? '').slice(0, 2)}${text}` : `C:${text}` // the drive's root
  const names: string[] = []
  for (const [at, raw] of text.split('/').entries()) {
    let name = windows && !(at === 0 && DRIVE.test(raw)) ? raw.split(':')[0] : raw
    if (windows && name !== '.' && name !== '..') name = name.replace(TRAILING, '')
    if (name === '' || name === '.') continue
    if (name === '..') {
      if (names.length > (windows ? 1 : 0)) names.pop()
    } else names.push(name)
  }
  return windows ? (names.length === 1 ? `${names[0]}/` : names.join('/')) : `/${names.join('/')}`
}

// The refusal for a file tool writing `path`, or null. paths: the guard list (null: missing or unreadable).
export const judgePrivateWrite = (
  path: string,
  cwd: string | null,
  home: string | undefined,
  paths: GuardPaths | null,
  fold: boolean,
): string | null => {
  const target = targetOf(path, cwd, home)
  if (target === null) return null
  const names = target.split('/')
  const list = names.length >= 2 && names[names.length - 2].toLowerCase() === 'sinter' && LIST_NAME.test(names[names.length - 1])
  return list || (paths !== null && protectedPath(target, paths, fold)) ? protectedRefusal(path) : null
}
