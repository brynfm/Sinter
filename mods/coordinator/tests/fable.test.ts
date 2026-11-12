import { expect, test } from 'claude-code/testing'
import {
  FABLE_AGAIN, FABLE_NEAR_BAND, FABLE_NEAR_MS, agentIdOf, fableOutcome, fableReadEvery, isFable, opusLine, parseVerdict, telling,
} from '../hooks/fable.ts'

const UNDER = {
  verdict: 'fable', state: 'under', percentUsed: 40, share: 80, shareSource: 'setting', readAt: '2026-10-13T19:50:00Z',
  resetsAt: '2026-10-17T08:00:00Z', unattended: false, reason: 'Fable week 40% under share 80%',
} as const
const OVER = { ...UNDER, verdict: 'opus', state: 'over', percentUsed: 85.25, reason: 'Fable week 85% at or over share 80%' } as const
const RESET = Date.parse(UNDER.resetsAt)

test('isFable: the alias, any case, any suffix; an id holding claude-fable; nothing else', () => {
  const table: [unknown, boolean][] = [
    ['fable', true], ['Fable', true], ['FABLE', true], ['fable[1m]', true], [' fable ', true],
    ['claude-fable-5-2', true], ['claude-fable-5-2[1m]', true], ['CLAUDE-FABLE-5-2', true], ['us.anthropic.claude-fable-5-2-v1:0', true],
    ['opus', false], ['claude-opus-4-1', false], ['sonnet', false], ['inherit', false], ['fabled', false], ['not-fable', false],
    ['', false], [undefined, false], [null, false], [42, false],
  ]
  for (const [model, fable] of table) expect([model, isFable(model)]).toEqual([model, fable])
})

test("parseVerdict reads sessions.py fable --json's last line; anything else is no verdict", () => {
  expect(parseVerdict(`noise\n${JSON.stringify(OVER)}\n`)).toEqual(OVER)
  expect(parseVerdict(JSON.stringify({ ...UNDER, percentUsed: null, readAt: null, resetsAt: null, state: 'unknown' })))
    .toEqual({ ...UNDER, percentUsed: null, readAt: null, resetsAt: null, state: 'unknown' })
  expect(parseVerdict('')).toBeNull()
  expect(parseVerdict('Fable: opus (over)')).toBeNull()
  expect(parseVerdict(JSON.stringify({ ...UNDER, verdict: 'haiku' }))).toBeNull()
  expect(parseVerdict(JSON.stringify({ ...UNDER, share: 'eighty' }))).toBeNull()
  expect(parseVerdict('[1, 2]')).toBeNull()
})

test("fableOutcome: sessions.py's verdict; none (it failed) is unknown: attended Fable, unattended opus", () => {
  expect(fableOutcome(parseVerdict(JSON.stringify(UNDER)), false)).toBe('fable')
  expect(fableOutcome(parseVerdict(JSON.stringify(OVER)), false)).toBe('opus')
  expect(fableOutcome(null, false)).toBe('fable')
  expect(fableOutcome(null, true)).toBe('opus')
})

test('opusLine names the setting and the share in force; no reading says why', () => {
  expect(opusLine(parseVerdict(JSON.stringify(OVER)))).toBe('Fable -> opus: Fable week 85.3% >= share 80% (CIDE_FABLE_SHARE)')
  expect(opusLine(parseVerdict(JSON.stringify({ ...OVER, state: 'unknown', percentUsed: null, reason: 'share 0: opus always' }))))
    .toBe('Fable -> opus: share 0: opus always (CIDE_FABLE_SHARE)')
  expect(opusLine(null)).toBe('Fable -> opus: no Fable verdict (sessions.py fable failed) in an unattended session (CIDE_FABLE_SHARE)')
})

test('telling: once per reset; Fable back after that reset is told once; a flip before it says nothing', () => {
  const over = parseVerdict(JSON.stringify(OVER))
  const first = telling(null, 'opus', over, RESET - 1000)
  expect(first.line).toBe(opusLine(over))
  expect(telling(first.told, 'opus', over, RESET - 500)).toEqual({ line: null, told: first.told })
  // Fable again before the reset passed (a verdict that failed once, say): no line, still told.
  expect(telling(first.told, 'fable', null, RESET - 100)).toEqual({ line: null, told: first.told })
  expect(telling(first.told, 'fable', parseVerdict(JSON.stringify(UNDER)), RESET + 1000)).toEqual({ line: FABLE_AGAIN, told: null })
  // A new week past the share again is told again.
  const next = parseVerdict(JSON.stringify({ ...OVER, resetsAt: '2026-10-24T08:00:00Z' }))
  expect(telling(first.told, 'opus', next, RESET + 1000).line).toBe(opusLine(next))
  // Opus with no reset to wait for (no verdict): told once; Fable back says nothing (no reset was promised).
  const blind = telling(null, 'opus', null, RESET)
  expect(blind.line).toBe(opusLine(null))
  expect(telling(blind.told, 'opus', null, RESET + 1).line).toBeNull()
  expect(telling(blind.told, 'fable', null, RESET + 2).line).toBeNull()
  expect(telling(null, 'fable', null, RESET).line).toBeNull()
})

test('fableReadEvery: every FABLE_NEAR_MS just under the share, else the normal period', () => {
  const normal = 30 * 60_000
  const at = (percentUsed: number | null, share = 80) => fableReadEvery({ ...UNDER, percentUsed, share } as never, normal)
  expect(at(80 - FABLE_NEAR_BAND)).toBe(FABLE_NEAR_MS)
  expect(at(79.9)).toBe(FABLE_NEAR_MS)
  expect(at(80 - FABLE_NEAR_BAND - 0.1)).toBe(normal)
  expect(at(80)).toBe(normal) // at or over: the verdict holds opus until the reset
  expect(at(95)).toBe(normal)
  expect(at(null)).toBe(normal)
  expect(fableReadEvery(null, normal)).toBe(normal)
  expect(fableReadEvery(undefined, normal)).toBe(normal)
  expect(FABLE_NEAR_MS).toBe(5 * 60_000)
  expect(FABLE_NEAR_BAND).toBe(15)
})

test("agentIdOf reads an Agent call's record, finished or launched", () => {
  expect(agentIdOf({ result: { status: 'completed', agentId: 'a1' }, text: '' })).toBe('a1')
  expect(agentIdOf({ result: { status: 'async_launched', agentId: 'a2' } })).toBe('a2')
  expect(agentIdOf({ deny: 'no' })).toBeNull()
  expect(agentIdOf({ result: 'text' })).toBeNull()
  expect(agentIdOf(null)).toBeNull()
})
