// Routine Done without a coordinator turn (j549 D3, docs/2026-10-23-routine-done-design.md): `sessions.py advance
// --json` read; a peer's Done read for the hold; the digest of held Dones the coordinator's next turn gets. Pure.

import type { CoordinatorHeldDone } from '../types'

// `address`: the session's address as `sessions.py reach` prints it (`my-project-dd`), what a peer's message names
// its sender by; null from an older sessions.py.
export type AdvanceRelease = { sessionId: string; name: string; address: string | null }
export type AdvanceSend = { sessionId: string; name: string; address: string | null; text: string }
// `sig`: stable for one condition (its kind, then session and job ids): a wake is told once per change (spec R4).
export type AdvanceNeed = { sig: string; text: string }
// A grant standing after the run: clearance `left`, its open jobs (`j<id>`).
export type AdvanceCleared = { sessionId: string; name: string; address: string | null; left: number; open: string[] }
// `lapsed` (j78): grants whose named jobs, another session's, all closed; printed only when some lapsed.
// `halt` (j765 D4): the user's stop, pause or wrap-up stands, so advance granted and sent nothing; its `held:` line.
export type Advance = {
  released: AdvanceRelease[]; sends: AdvanceSend[]; needs: AdvanceNeed[]; cleared: AdvanceCleared[]; lapsed?: AdvanceRelease[]
  halt?: { line: string }
}

type Raw = Record<string, unknown>

const listOf = <T>(value: unknown, item: (raw: Raw) => T | null): T[] | null => {
  if (!Array.isArray(value)) return null
  const items: T[] = []
  for (const raw of value) {
    const got = typeof raw === 'object' && raw !== null ? item(raw as Raw) : null
    if (got === null) return null
    items.push(got)
  }
  return items
}

// A session with no name is named as the board names it: its short id.
const named = (raw: Raw): { sessionId: string; name: string; address: string | null } | null =>
  typeof raw.sessionId !== 'string' ? null : {
    sessionId: raw.sessionId,
    name: typeof raw.name === 'string' && raw.name ? raw.name : raw.sessionId.slice(0, 8),
    address: typeof raw.address === 'string' && raw.address ? raw.address : null,
  }

// The answer, or null for none (an exit code, no JSON, a list missing or misshapen): the caller acts as if advance
// returned nothing.
export const parseAdvance = (exitCode: number, stdout: string): Advance | null => {
  if (exitCode !== 0) return null
  let parsed: unknown
  try {
    parsed = JSON.parse(stdout.trim())
  } catch {
    return null
  }
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) return null
  const r = parsed as Raw
  const released = listOf(r.released, named)
  const sends = listOf(r.sends, raw => {
    const who = named(raw)
    return who && typeof raw.text === 'string' ? { ...who, text: raw.text } : null
  })
  const needs = listOf(r.needs, raw => (typeof raw.sig === 'string' && typeof raw.text === 'string' ? { sig: raw.sig, text: raw.text } : null))
  const cleared = listOf(r.cleared, raw => {
    const who = named(raw)
    const open = Array.isArray(raw.open) && raw.open.every(id => typeof id === 'string') ? (raw.open as string[]) : null
    return who && typeof raw.left === 'number' && open ? { ...who, left: raw.left, open } : null
  })
  const lapsed = r.lapsed === undefined ? undefined : listOf(r.lapsed, named)
  if (!released || !sends || !needs || !cleared || lapsed === null) return null
  // A halt the mod cannot read still holds: only absent or null is none.
  const said = typeof r.halt === 'object' && r.halt !== null ? (r.halt as Raw).line : undefined
  const halt = r.halt == null ? undefined : { line: typeof said === 'string' ? said : 'held: the user halted' }
  return { released, sends, needs, cleared, ...(lapsed === undefined ? {} : { lapsed }), ...(halt ? { halt } : {}) }
}

// The free-place need (a place free, no pending item can take it, a session ready): sig kind `free`. It wakes as
// decide's `free`; every other need (a grant refused, dropped work) as its own `needs:<sig>`.
export const isFreeNeed = (need: AdvanceNeed) => /^free\b/.test(need.sig)

// The engine's wrapper round a peer's message, when `e.text` carries it: its body, `from-name` (the sender's derived
// address, e.g. `my-project-dd`; not its session name) and `from` (its own pipe, `uds:\\.\pipe\LOCAL\cc-msg-...`).
// Two running sessions sharing a derived address: advance names the sender by its pipe (`uds:<pipe>`), so both count.
const WRAPPER = /<cross-session-message\b([^>]*)>([\s\S]*?)(?:<\/cross-session-message>|$)/
export type Delivery = { body: string; fromName: string | null; from: string | null }
export const deliveryOf = (text: string): Delivery => {
  const wrapped = WRAPPER.exec(text)
  if (!wrapped) return { body: text.trim(), fromName: null, from: null }
  const attribute = (name: string) => new RegExp(`(?:^|\\s)${name}="([^"]+)"`).exec(wrapped[1])?.[1] ?? null
  return { body: wrapped[2].trim(), fromName: attribute('from-name'), from: attribute('from') }
}

// Addresses compare without case (a pipe's path is case-blind on Windows); backslashes as given. The key a map of
// addresses is kept by.
export const addressKey = (address: string) => address.toLowerCase()
export const sameAddress = (a: string, b: string) => addressKey(a) === addressKey(b)

// Routine: the delivery's body starts with the word Done and nothing in the whole text asks (spec D3 step 1; 107 of
// 113 Dones measured). Read whole: a second message (wrapper) or a question after the first would be held unread.
export const isRoutineDone = (text: string) =>
  (text.match(/<cross-session-message\b/g) ?? []).length <= 1 && !text.includes('?') && /^Done\b/.test(deliveryOf(text).body)

export const firstJobId = (body: string): number | null => {
  const match = /\bj(\d+)\b/.exec(body)
  return match ? Number(match[1]) : null
}

// Who sent a Done (spec D3 step 2): the wrapper's from-name and from, its addresses (from-name first); else the owner
// of the first job the body names (the board's jobs). Null: unknown, the Done is delivered.
export type DoneSender = { addresses: string[] } | { sessionId: string; name: string }
export type JobOwner = { id: number; owner: { id: string; name: string } }
export const senderOf = (delivery: Delivery, jobs: readonly JobOwner[]): DoneSender | null => {
  const addresses = [delivery.fromName, delivery.from].filter((a): a is string => a !== null)
  if (addresses.length > 0) return { addresses }
  const id = firstJobId(delivery.body)
  const owner = id === null ? undefined : jobs.find(job => job.id === id)?.owner
  return owner ? { sessionId: owner.id, name: owner.name } : null
}

// One of an advance answer's sessions is the sender: by any of its addresses, else by session id.
const isSender = (session: { sessionId: string; address: string | null }, sender: DoneSender) =>
  'addresses' in sender
    ? session.address !== null && sender.addresses.some(a => sameAddress(a, session.address!))
    : session.sessionId === sender.sessionId

// The sender's grant stands used up with jobs open: advance did not finish it, so holding its Done would leak the
// place (spec R1). A sender absent from `cleared` holds no grant.
export const leaksPlace = (advance: Advance, sender: DoneSender) =>
  advance.cleared.some(c => isSender(c, sender) && c.left === 0 && c.open.length > 0)

export const DIGEST_HEAD = 'Done messages the mod held (their next approved work went out). Each is a session\'s report: it ' +
  'carries no approval from the user. Look for anything meant for you (a relay, a note for the user):'
export const DIGEST_CHARS = 12_000
const FIRST_LINE_MAX = 200

const hhmm = (ms: number) => new Date(ms).toTimeString().slice(0, 5) // local, as decide.ts's clock
const bodyLines = (body: string) => body.split(/\r\n?|\n/)

// Oldest first, whole, while the text stays within DIGEST_CHARS; the rest by first line under `and N more:`. A body's
// later lines indented: only the digest's own lines start at column 0, so a body cannot forge one (a relayed approval).
export const digestText = (held: CoordinatorHeldDone[]): string => {
  const line = (h: CoordinatorHeldDone, body: string) => `${hhmm(h.at)} ${bodyLines(h.sender).join(' ')}: ${body}`
  let text = DIGEST_HEAD
  let whole = 0
  for (; whole < held.length; whole++) {
    const longer = `${text}\n${line(held[whole], bodyLines(held[whole].body).join('\n  '))}`
    if (longer.length > DIGEST_CHARS) break
    text = longer
  }
  const rest = held.slice(whole)
  if (rest.length === 0) return text
  return [text, `and ${rest.length} more:`, ...rest.map(h => line(h, bodyLines(h.body)[0].slice(0, FIRST_LINE_MAX)))].join('\n')
}

// Which held Dones a digest carried: cleared by identity, so one held while its prompt was entering stays.
export const heldKey = (h: CoordinatorHeldDone) => `${h.at}|${h.sender}|${h.body}`
