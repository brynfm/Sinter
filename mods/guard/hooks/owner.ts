// j296 D1: the owner's typed prompt, which lifts a G4 refusal for a git command typed in it exactly (typed.ts,
// rules.ts). Counts only a prompt the owner typed at this PC: `composer` (the person's Enter, as the engine stamps
// it), not meta, no slash command or skill, and every attached surface a PC's (none: headless; the phone's: remote).
// Stricter than the coordinator's typedByPerson, which takes `sdk` and an empty roster. Its text stays in memory only,
// never logged or written; the next prompt and the main loop's turn end clear it.

import type { On } from 'claude-code'

const AT_PC: readonly string[] = ['terminal', 'vscode', 'desktop']

type Prompt = { origin?: { kind: string }; isMeta?: true; command?: unknown }
export const typedAtPc = (prompt: Prompt, surfaces: readonly unknown[]): boolean =>
  prompt.origin?.kind === 'composer' && prompt.isMeta !== true && prompt.command === undefined &&
  surfaces.length > 0 && surfaces.every(surface => typeof surface === 'string' && AT_PC.includes(surface))

// The prompt's text and the git commands calls took from it (keys, rules.ts gitKey): each once.
export type Typed = { text: string; consumed: Set<string> }
export const ownerState: { typed: Typed | null } = { typed: null }

export const registerOwner = (on: On) => {
  on('prompt.submit', async ($, e, next) => {
    ownerState.typed = null
    let surfaces: readonly unknown[] = []
    try {
      surfaces = await $.session.surfaces()
    } catch {
      // An unreadable roster: not known to be at the PC.
    }
    if (typedAtPc(e, surfaces)) ownerState.typed = { text: e.text, consumed: new Set() }
    return next(e)
  }).catch(($, e, next) => {
    ownerState.typed = null
    return next(e)
  })
}

// The main loop's turn ended (leftovers.ts holds the one `turn.complete` hook).
export const ownerTurnEnded = (agentId: string | undefined) => {
  if (agentId === undefined) ownerState.typed = null
}

// After a call was allowed: take the typed commands it used. False when another call took one meanwhile, or a new
// prompt replaced the one judged: the call is then refused. Synchronous, so two calls cannot both take one.
export const consume = (typed: Typed | null, used: ReadonlySet<string>): boolean => {
  if (used.size === 0) return true
  if (typed === null || typed !== ownerState.typed || [...used].some(key => typed.consumed.has(key))) return false
  for (const key of used) typed.consumed.add(key)
  return true
}

export const TYPED_TAKEN =
  "guard G4: the owner's typed command was used already, or a newer prompt replaced it. If the owner wants this, " +
  'they type the exact command again at the prompt of this session in the terminal CLI (the VS Code panel does not count), or run it in their own terminal.'
