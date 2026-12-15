// What the coordinator's beat and the open pane's timed read watch, listed only, never read: the project's sessions
// database (time and size; every session's write lands in it) and each `.json` in Claude Code's own `sessions` folder
// (it rewrites `<pid>.json` as a session goes busy or idle; the database does not change then). That folder is the
// whole machine's: given the board's `pids` (this project's running processes), another project's file changing or
// vanishing counts for nothing; a name not listed before counts once (a session just started is on no board yet).

import type { EngineInterface } from 'claude-code'

// The project's sessions database (sessions.py, stage 1a). Its journal (`sessions.db-journal`) comes and goes inside a
// write; only the database itself is watched.
export const DB_FILE = 'sessions.db'

// One listing: the database's `time:size` (null: none yet) and each session file's, by name. Kept whole, other
// projects' files too, so a change of `pids` between boards neither counts as a change nor hides one.
export type Stamps = { database: string | null; files: Map<string, string> }

type Entry = { name: string; kind: string; mtimeMs: number; size: number }
const stamp = (entry: Entry) => `${entry.mtimeMs}:${entry.size}`

// Null when the roles folder cannot be listed: nothing to compare, the caller reads as before. An unlistable `sessions`
// folder lists no files. A `.key` file is no `.json`.
export async function listStamps($: EngineInterface, roles: string, claudeSessions: string | null): Promise<Stamps | null> {
  let database: string | null
  try {
    const entry = (await $.fs.list(roles)).find(entry => entry.kind === 'file' && entry.name === DB_FILE)
    database = entry ? stamp(entry) : null
  } catch {
    return null
  }
  const files = new Map<string, string>()
  try {
    if (claudeSessions) {
      for (const entry of await $.fs.list(claudeSessions)) {
        if (entry.kind === 'file' && entry.name.endsWith('.json')) files.set(entry.name, stamp(entry))
      }
    }
  } catch {
    // No such folder: the database still counts.
  }
  return { database, files }
}

// A board's `pids` as process ids; null (an older sessions.py, or not ids): every file counts, as before.
export const pidsOf = (value: unknown): number[] | null =>
  Array.isArray(value) && value.every(pid => Number.isSafeInteger(pid)) ? value : null

const pidOf = (name: string) => {
  const match = /^(\d+)\.json$/.exec(name)
  return match ? Number(match[1]) : null
}

// Whether `after` holds a change that counts, compared file by file with `before`: the database's stamp; a name not
// in `before`; a file of `pids` (every file, `pids` null) changed or gone.
export function changedFor(before: Stamps, after: Stamps, pids: readonly number[] | null): boolean {
  if (before.database !== after.database) return true
  const counts = (name: string) => {
    if (pids === null) return true
    const pid = pidOf(name)
    return pid !== null && pids.includes(pid)
  }
  for (const [name, stamped] of after.files) {
    const was = before.files.get(name)
    if (was === undefined || (was !== stamped && counts(name))) return true
  }
  for (const name of before.files.keys()) {
    if (!after.files.has(name) && counts(name)) return true
  }
  return false
}
