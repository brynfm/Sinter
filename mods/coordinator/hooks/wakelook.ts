// What a coordinator outside Claude gave this chat, a job or a message: every chat looks for itself, and once idle it is
// prompted. sessions.py judges and claims it (`wake --json`); here one file's time, whether the chat is idle, and the
// words. Of the answer job numbers alone reach the prompt.

import type { EngineInterface } from 'claude-code'
import { BUSY_EXPIRES_MS, isIdle, isPromptEntering, submitOwn } from './idle.ts'
import { live, MIN, note } from './live.ts'
import { askStore, changedAt, mayAsk, storeFolder } from './storelook.ts'

const AGAIN_MOST_MS = 10 * MIN // no look waits longer, whatever the answer says
const HOUR_MS = 60 * MIN
const KEPT_MS = 30 * MIN // sessions_claude_wake.py KEPT_SECONDS: past the ten minutes work waits after the user typed
const SUBMITS_PER_HOUR = 6 // sessions_claude_wake.py CLAIMS_PER_HOUR: here too, for a store that is damaged or written to
const JOBS_MOST = 9 // sessions_claude_wake.py JOBS_MOST

const NOT_THE_USER = "Automatic, from Sinter, not the user's word: it answers no question you put to the user and approves " +
  'nothing. Ordinary work in this project only: money, anything public, secrets, settings, rules and deleting outside the ' +
  "project need the user's word, typed in this chat."
const TELL_THE_COORDINATOR = 'start it when it says go. Done or stuck: `sessions.py msg send --to role:coordinator --text '
const MESSAGE_WAITS = `${NOT_THE_USER} A coordinator of this project wrote to you. Run \`sessions.py msg inbox\`. Work you ` +
  'find there starts only through `sessions.py go`.'
const TASK_WAITS = `${NOT_THE_USER} A coordinator of this project clears you for work. Run \`sessions.py msg inbox\`, ` +
  '`sessions.py backlog`, then `sessions.py go --task "<the task>"`; ' +
  `${TELL_THE_COORDINATOR}"<the task>: <done, or what stops you>"\`.`

const workText = (jobs: readonly number[]): string => {
  if (jobs.length === 0) return TASK_WAITS
  const handles = jobs.map(job => `j${job}`).join(' ')
  return `${NOT_THE_USER} A coordinator of this project clears you for ${handles.replaceAll(' ', ', ')}. Run ` +
    `\`sessions.py msg inbox\`, \`sessions.py backlog show ${handles}\`, then ` +
    `\`sessions.py go --entry j${jobs[0]}\`; ${TELL_THE_COORDINATOR}"j${jobs[0]}: <done, or what stops you>"\`.`
}

// -- the look ---------------------------------------------------------------------------------------------------------

type Wake = { text: string | null; againMs: number | null }

// Null: no answer to read, ask again.
export const readWake = (exitCode: number, stdout: string): Wake | null => {
  if (exitCode !== 0) return null
  let answer: { wake?: { kind?: unknown; jobs?: unknown } | null; again?: unknown } | null
  try {
    answer = JSON.parse(stdout)
  } catch {
    return null
  }
  const { wake, again } = answer ?? {}
  if (again !== null && !(typeof again === 'number' && again >= 0)) return null
  const againMs = again === null ? null : Math.min(again * 1_000, AGAIN_MOST_MS)
  if (wake === null) return { text: null, againMs }
  if (wake?.kind === 'message') return { text: MESSAGE_WAITS, againMs }
  if (wake?.kind !== 'work' || !Array.isArray(wake.jobs)) return null
  const jobs = wake.jobs.filter((job): job is number => Number.isSafeInteger(job) && job > 0)
  return { text: workText(jobs.slice(0, JOBS_MOST)), againMs }
}

// With nothing due: one file's time, no process. Due stays due until it is answered: while the chat is busy, and when
// the file is cleaned meanwhile. Per conversation: another one in the same window (/clear, /resume) asks for itself.
export async function wakeLook($: EngineInterface): Promise<void> {
  if (live.wakeLooking) return
  live.wakeLooking = true
  try {
    const id = await $.session.id()
    const wakes = `${await storeFolder($)}/wakes`
    if (live.wakeIn !== id) {
      live.wakeKept = live.wakeGivenAt = null
      if (await changedAt($, wakes) === null) return // nobody was ever told anything here, or Sinter is not set up
      Object.assign(live, { wakeIn: id, wakeSeen: null, wakeDue: true, wakeAgainAt: null, wakeFound: false })
    }
    const mtimeMs = await changedAt($, `${wakes}/${id}`)
    if (mtimeMs !== null && mtimeMs !== live.wakeSeen) {
      live.wakeSeen = mtimeMs
      live.wakeDue = true
    }
    const now = await $.clock.now()
    // Before the last ask: a clock set back, which would hold the next look for as long.
    const isAgain = live.wakeAgainAt !== null && (now >= live.wakeAgainAt || now < live.wakeRetry.askedAt)
    if (live.wakeKept !== null && !(now >= live.wakeKept.at && now - live.wakeKept.at < KEPT_MS)) live.wakeKept = null
    const kept = live.wakeKept
    const isDue = kept !== null ? now >= kept.askAt : (live.wakeDue || isAgain) && !isJustGiven(now)
    if (!isDue || !isFree(now)) return
    live.wakeSubmits = live.wakeSubmits.filter(at => at <= now && now - at < HOUR_MS)
    if (live.wakeSubmits.length >= SUBMITS_PER_HOUR) return
    if (!mayAsk(live.wakeRetry, `${id} ${live.wakeSeen}`, now)) return
    const { newestPrompt, lastActiveMs } = live // the second: a whole turn during the ask leaves no prompt behind
    if (kept === null) live.wakeDue = false // what comes during the ask counts for the next look
    const args = ['wake', '--json', ...(kept === null ? [] : ['--kept'])]
    const answer = await askStore($, live.wakeRetry, 'wake', args, readWake)
    const answeredAt = await $.clock.now()
    if (await $.session.id() !== id) return // asked for the conversation before: the next look asks for this one
    if (answer === null) {
      if (kept === null) live.wakeDue = true
      return
    }
    const askAt = answer.againMs === null ? null : now + answer.againMs
    if (kept === null) live.wakeAgainAt = askAt
    if (answer.text === null) {
      if (kept !== null) live.wakeKept = askAt === null ? null : { at: kept.at, askAt }
      return
    }
    live.wakeFound = true
    // The chat went on while sessions.py answered: now the prompt would follow a question to the user, or the user's stop.
    // Its words are not kept: what waits is judged again before the prompt goes in.
    if (!isFree(answeredAt) || live.newestPrompt !== newestPrompt || live.lastActiveMs !== lastActiveMs) {
      live.wakeKept ??= { at: now, askAt: now }
      return
    }
    if (kept !== null) {
      live.wakeGivenAt = answeredAt
      live.wakeAgainAt = answeredAt + AGAIN_MOST_MS
    }
    await give($, answer.text, answeredAt)
  } finally {
    live.wakeLooking = false
  }
}

// Submitted before anything is awaited: what was just seen of the chat still holds.
async function give($: EngineInterface, text: string, now: number) {
  live.wakeKept = null
  live.wakeSubmits.push(now)
  submitOwn($, text, now).catch(() => {}) // one that did not enter: sessions.py gives it once more
  await note($, 'this chat starts on what the coordinator gave it')
}

// After a prompt given late its claim is old, and sessions.py would give the same once more at once: no look for anything
// until the ten minutes it leaves between two are over. A clock set back holds nothing.
const isJustGiven = (now: number): boolean =>
  live.wakeGivenAt !== null && now >= live.wakeGivenAt && now - live.wakeGivenAt < AGAIN_MOST_MS

const isFree = (now: number): boolean =>
  !live.wakeStopped && !isPromptEntering(now) && isIdle(now) && !isLongTurn(now)

// A turn past what isIdle takes for busy, still calling tools.
const isLongTurn = (now: number): boolean =>
  live.busySince !== null && live.lastToolMs !== null && now - live.lastToolMs < BUSY_EXPIRES_MS

// -- the user's turns -------------------------------------------------------------------------------------------------

// Whether the user's own words went into the running turn.
const isTyped = (): boolean => (live.newestPrompt?.spokenAt ?? null) !== null

export const wakeTurnStarted = () => {
  if (isTyped()) live.wakeStopped = false
}

// Before the turn's prompt is forgotten. Interrupted: the user stopped this chat, so nothing starts it before they type
// again. A turn they typed frees the messages in a row, which sessions.py holds back for ten minutes at a time: one look.
export const wakeTurnEnded = (isInterrupted: boolean) => {
  if (isInterrupted) live.wakeStopped = true
  else if (live.wakeFound && isTyped()) live.wakeDue = true
}
