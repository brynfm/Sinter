// The screen-share switch's flag file, read alike by screen-share and the coordinator (D-F5). Each plugin installs
// alone, so neither imports the other's file: mods/coordinator/hooks/screenshareflag.ts is a byte-identical copy
// (tests/test_mods_shared.py). Edit the screen-share one, then copy it over. A function taking $ is a declaration: the
// engine follows $ past an import only into one.

import type { EngineInterface } from 'claude-code'

export const slashes = (path: string) => path.replace(/\\/g, '/')

// Where Claude Code keeps `.claude`: USERPROFILE on Windows (OS names it), HOME elsewhere. A USERPROFILE passed into
// Linux or WSL is not this host's home: as a Windows path it is relative here, and the flag would land per project.
export async function homeFolder($: EngineInterface): Promise<string | undefined> {
  const windows = (await $.env.get('OS')) === 'Windows_NT'
  const home = windows ? (await $.env.get('USERPROFILE')) || (await $.env.get('HOME')) : await $.env.get('HOME')
  return home || undefined
}

export const STATE_NAME = 'sinter' // the product's state folder under <config dir>
export const OLD_STATE_NAME = 'cide' // reader: an old install's folder, used until its state is moved
export const MIGRATED_MARK = '.migrated' // in the new folder: the state move finished

// `name` under `parent` once it holds installed.json or MIGRATED_MARK, else an old install's `old` while that folder
// exists, else `name` (a fresh machine). Same rule as state_dir in the Python scripts (tests/test_sinter_data_dir.py),
// except the old name counts when it exists as a file too: $.fs has no stat (Python needs a folder).
export async function stateDir($: EngineInterface, parent: string, name = STATE_NAME, old = OLD_STATE_NAME): Promise<string> {
  for (const mark of ['installed.json', MIGRATED_MARK]) {
    if (await $.fs.exists(`${parent}/${name}/${mark}`).catch(() => false)) return `${parent}/${name}`
  }
  return (await $.fs.exists(`${parent}/${old}`).catch(() => false)) ? `${parent}/${old}` : `${parent}/${name}`
}
// (No env twin of this: $.env.get takes a literal variable name, so a mod reads each name it needs by itself.)

// A folder named from the root (`/x`, `C:/x`, `\\server`); anything else resolves per working folder.
const absolute = (path: string) => /^(\/|[A-Za-z]:\/)/.test(slashes(path))

// `<config dir>/<state folder>/screen-share.json`: CLAUDE_CONFIG_DIR, else the home folder's `.claude`. A relative folder gives
// no location (fails closed): its flag would land per project, unseen by the other sessions.
export async function flagPath($: EngineInterface): Promise<string | null> {
  const config = await $.env.get('CLAUDE_CONFIG_DIR')
  const home = await homeFolder($)
  const dir = config || (home ? `${home}/.claude` : '')
  return dir && absolute(dir) ? `${await stateDir($, slashes(dir).replace(/\/$/, ''))}/screen-share.json` : null
}

// The file's text; null when missing; undefined when it cannot be read, or no folder says where it is (fails closed).
export async function readText($: EngineInterface): Promise<string | null | undefined> {
  const path = await flagPath($)
  if (!path) return undefined
  try {
    return await $.fs.read(path) as string
  } catch {
    return (await $.fs.exists(path).catch(() => true)) ? undefined : null
  }
}

export const parse = (text: string): boolean | undefined => {
  try {
    const on = (JSON.parse(text) as { on?: unknown })?.on
    return typeof on === 'boolean' ? on : undefined
  } catch {
    return undefined
  }
}

// Missing = off (the default); unreadable, unlocated or broken = on (fails closed).
export const onFromText = (text: string | null | undefined): boolean =>
  text === null ? false : (text === undefined ? undefined : parse(text)) ?? true

// The switch as the file says now.
export async function screenShareOn($: EngineInterface): Promise<boolean> {
  return onFromText(await readText($).catch(() => undefined))
}
