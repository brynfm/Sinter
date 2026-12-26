// What the looks beside the project's store share (seatmove.ts, wakelook.ts): a file's time there, and the question to
// sessions.py it starts, asked again when it failed.

import type { EngineInterface } from 'claude-code'
import { live, MIN, note } from './live.ts'
import { projectRoot, readPid, runSessions } from './run.ts'

const LOOK_TIMEOUT_MS = 15_000
// Failed asks in a row, about an offer's whole life: past them one ask per SLOW_RETRY_MS, or a store that stays broken
// starts a process in every chat at every look.
const QUICK_RETRIES = 60
const SLOW_RETRY_MS = 10 * MIN

// `stamp`: what the failures in a row are counted for.
export type Retry = { stamp: string | null; failures: number; askedAt: number }

export async function storeFolder($: EngineInterface): Promise<string> {
  return live.seatFolder ?? `${await projectRoot($)}/.claude/session-roles`
}

export async function changedAt($: EngineInterface, path: string): Promise<number | null> {
  return $.fs.stat(path).then(stat => stat.mtimeMs, () => null)
}

// A new stamp starts the quick retries over. Below 0: a clock set back, which holds nothing.
export const mayAsk = (retry: Retry, stamp: string | null, now: number): boolean => {
  if (stamp !== retry.stamp) retry.failures = 0
  retry.stamp = stamp
  const since = now - retry.askedAt
  if (retry.failures >= QUICK_RETRIES && since >= 0 && since < SLOW_RETRY_MS) return false
  retry.askedAt = now
  return true
}

// Null: no answer that `read` can read; the first in a row is noted.
export async function askStore<Answer>(
  $: EngineInterface, retry: Retry, what: string, args: string[],
  read: (exitCode: number, stdout: string) => Answer | null,
): Promise<Answer | null> {
  let why: string
  try {
    await readPid($)
    const ran = await runSessions($, args, LOOK_TIMEOUT_MS)
    const answer = read(ran.exitCode, ran.stdout)
    if (answer !== null) {
      retry.failures = 0
      return answer
    }
    why = `exit ${ran.exitCode}: ${(ran.stderr + ran.stdout).trim()}`
  } catch (error) {
    why = String(error)
  }
  if (retry.failures === 0) await note($, `${what} look failed, asked again: ${why.slice(0, 160)}`)
  retry.failures += 1
  return null
}
