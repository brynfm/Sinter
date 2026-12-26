// When this chat is idle, by what the mod has seen of its turns, and the prompts the mod gives its own chat.

import type { EngineInterface } from 'claude-code'
import { agentsRunning } from './agents.ts'
import { live, MIN } from './live.ts'

export const BUSY_EXPIRES_MS = 30 * MIN // a turn with no end seen (a background agent's) stops counting as busy

// No turn, no question open to the user, no tool call of any loop in flight, no agent at work: a prompt given meanwhile
// would queue, and enter at the turn's end.
export const isIdle = (now: number): boolean =>
  (live.busySince === null || now - live.busySince >= BUSY_EXPIRES_MS) && live.asked === null
  && live.toolsInFlight === 0 && agentsRunning(live.agents, now) === 0

// Either way of the clock: `now` may be read a moment before the prompt was given.
export const isPromptEntering = (now: number): boolean =>
  live.promptsEntering.some(({ at }) => Math.abs(now - at) < BUSY_EXPIRES_MS)

// One prompt of the mod's own, counted until it entered or was dropped, or for BUSY_EXPIRES_MS: one that never says would
// hold back every wake of this window. A submit that throws at once is no prompt.
export function submitOwn($: EngineInterface, text: string, now: number): ReturnType<typeof $.prompt.submit> {
  const submitted = $.prompt.submit({ text })
  const entering = { at: now }
  live.promptsEntering.push(entering)
  const settled = () => {
    live.promptsEntering = live.promptsEntering.filter(each => each !== entering)
  }
  submitted.then(settled, settled)
  return submitted
}
