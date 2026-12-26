// What the mod noted (live.ts note), kept past a reload: one file per chat, `session-roles/mod-log/<session id>.log`.
// A chat rewrites its own file whole; one file for all would lose the lines of two chats writing at once. One chat open
// in two windows can still lose a line so: accepted, a lock costs more than a note.
import type { EngineInterface } from 'claude-code'
import { lookAt, refuseLinks, writeOwn } from './ownfolder.ts'

export const MOD_LOG_LINES = 200 // the newest kept
const KEPT_MS = 7 * 24 * 60 * 60_000 // a chat's file last written longer ago goes
const LOG_NAME = /^[\w-]+\.log(\.\w+\.tmp)?$/ // and what a broken-off write left
const KEPT_LINE = /^(\S+) (.*?)(?: \(x(\d+), last \S+\))?$/

// `<time> <text>` lines added; one that says what the line before says is counted there, with its time.
export function withLines(kept: string[], added: string[]): string[] {
  const lines = [...kept]
  for (const each of added) {
    const line = each.replace(/\s+/g, ' ').trim()
    const at = line.split(' ', 1)[0]
    const text = line.slice(at.length + 1)
    const [, first, said, times] = KEPT_LINE.exec(lines.at(-1) ?? '') ?? []
    if (said === text) lines[lines.length - 1] = `${first} ${text} (x${Number(times ?? 1) + 1}, last ${at})`
    else lines.push(line)
  }
  return lines.slice(-MOD_LOG_LINES)
}

export async function addToLog($: EngineInterface, folder: string, id: string, lines: string[]) {
  const path = `${folder}/${id.replace(/[^\w-]/g, '')}.log`
  await refuseLinks($, path)
  const there = await lookAt($, path)
  // A link is not read, or its target's text would land in the project; one that cannot be read keeps its lines (a throw).
  const kept = there && !there.isLink ? (await $.fs.read(path)).split('\n').filter(line => line !== '') : []
  await writeOwn($, path, `${withLines(kept, lines).join('\n')}\n`)
}

export async function clearOldLogs($: EngineInterface, folder: string, now: number) {
  await refuseLinks($, `${folder}/any`)
  for (const entry of await $.fs.list(folder)) {
    if (entry.kind !== 'file' || !LOG_NAME.test(entry.name) || now - entry.mtimeMs <= KEPT_MS) continue
    await $.fs.remove(`${folder}/${entry.name}`).catch(() => {}) // another chat cleared it, or a later day does
  }
}
