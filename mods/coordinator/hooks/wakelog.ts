// Why each heartbeat wake fired: one JSON line `{at, keys, held}` per wake in `session-roles/wakes.jsonl`, read by
// the evidence script that counts wakes by reason. Key heads only: never names, ids or text. A failed write is
// noted; the wake goes on.
import type { EngineInterface } from 'claude-code'
import { live, note } from './live.ts'
import { writeOwn } from './ownfolder.ts'

export const WAKE_LOG_LINES = 2_000 // past it, the newest half is kept

// A reason key's head: the text before its first `:`; `needs` keeps its sig's kind (`needs:refused`).
export function keyHead(key: string): string {
  const [head, kind] = key.split(':')
  return head === 'needs' && kind ? `${head}:${kind}` : head
}

export async function logWake($: EngineInterface, at: number, keys: string[], held: number): Promise<void> {
  if (!live.roles) return
  const path = `${live.roles}/wakes.jsonl`
  try {
    let lines: string[] = []
    try {
      lines = (await $.fs.read(path)).split('\n').filter(line => line !== '')
    } catch {
      lines = [] // none yet
    }
    lines.push(JSON.stringify({ at, keys: keys.map(keyHead), held }))
    if (lines.length > WAKE_LOG_LINES) lines = lines.slice(-WAKE_LOG_LINES / 2)
    await writeOwn($, path, `${lines.join('\n')}\n`)
  } catch (error) {
    await note($, `wake log not written: ${String(error).slice(0, 160)}`).catch(() => {})
  }
}
