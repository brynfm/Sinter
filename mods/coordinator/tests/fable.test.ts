import { expect, test } from 'claude-code/testing'
import {
  FABLE_AGAIN, FABLE_NEAR_BAND, FABLE_NEAR_MS, FABLE_VERDICT_STALE_MS, agentIdOf, fableFor, fableOutcome, fableReadEvery, heldVerdict,
  isFable, opusFor, opusLine, parseVerdict, presenceOf, telling, upRewrite,
} from '../hooks/fable.ts'

const UNDER = {
  verdict: 'fable', state: 'under', percentUsed: 40, share: 80, shareSource: 'setting', readAt: '2026-10-13T19:50:00Z',
  resetsAt: '2026-10-17T08:00:00Z', unattended: false, reason: 'Fable week 40% under share 80%',
} as const
const OVER = { ...UNDER, verdict: 'opus', state: 'over', percentUsed: 85.25, reason: 'Fable week 85% at or over share 80%' } as const
const RESET = Date.parse(UNDER.resetsAt)

// M3: one Fable rule in all four predicates; the same rows as skills/sessions/tests/test_fable.py FABLE_ROWS.
test('isFable: trimmed, any case, a trailing [..] dropped; fable, fable-..., or holding claude-fable', () => {
  const table: [unknown, boolean][] = [
    ['fable', true], ['Fable', true], [' FABLE ', true], ['fable[1m]', true], ['fable-5-2', true], ['Fable-5-2[1m]', true],
    ['claude-fable-5', true], ['CLAUDE-FABLE-5-2[1m]', true], ['us.anthropic.claude-fable-5-v1', true],
    ['fables', false], ['fable5', false], ['fable_x', false], ['fable.x', false], ['xfable', false], ['not-fable', false],
    ['fable[1m]x', false], ['opus', false], ['claude-opus-5-5', false], ['inherit', false], ['', false],
    [undefined, false], [null, false], [42, false],
  ]
  for (const [model, fable] of table) expect([model, isFable(model)]).toEqual([model, fable])
})

test('opusFor keeps a context suffix: fable[1m] -> opus[1m], else opus (M2)', () => {
  expect(opusFor('fable[1m]')).toBe('opus[1m]')
  expect(opusFor('claude-fable-5-2[1M]')).toBe('opus[1m]')
  expect(opusFor('fable')).toBe('opus')
  expect(opusFor('claude-fable-5-2')).toBe('opus')
  expect(opusFor(undefined)).toBe('opus')
})

test('presenceOf: no surface = headless; a terminal, the VS Code panel or the desktop app = attended; else unattended', () => {
  expect(presenceOf([], false)).toBe('headless') // a plain -p run, an SDK host drawing nowhere (C1)
  expect(presenceOf([], true)).toBe('headless')
  expect(presenceOf(['vscode'], false)).toBe('attended') // the panel: an SDK process, isInteractive false (I1)
  expect(presenceOf(['terminal'], false)).toBe('attended')
  expect(presenceOf(['desktop'], false)).toBe('attended')
  expect(presenceOf(['terminal', 'mobile'], false)).toBe('attended')
  expect(presenceOf(['mobile'], false)).toBe('unattended') // Remote Control only (M13)
  expect(presenceOf(['vscode'], true)).toBe('unattended') // an autonomous project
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

test("fableOutcome: sessions.py's verdict; none (it failed) is unknown: attended Fable, unattended opus; headless opus always", () => {
  expect(fableOutcome(parseVerdict(JSON.stringify(UNDER)), 'attended')).toBe('fable')
  expect(fableOutcome(parseVerdict(JSON.stringify(OVER)), 'attended')).toBe('opus')
  expect(fableOutcome(null, 'attended')).toBe('fable')
  expect(fableOutcome(null, 'unattended')).toBe('opus')
  expect(fableOutcome(parseVerdict(JSON.stringify(UNDER)), 'headless')).toBe('opus') // C1: whatever the reading
  expect(fableOutcome(null, 'headless')).toBe('opus')
})

test('heldVerdict (I2): a failed run keeps opus until its reset, fable at most FABLE_VERDICT_STALE_MS, then none', () => {
  const over = parseVerdict(JSON.stringify(OVER))!
  const under = parseVerdict(JSON.stringify(UNDER))!
  const at = RESET - 3 * 3_600_000
  expect(heldVerdict(null, at)).toBeNull()
  expect(heldVerdict({ verdict: over, at }, RESET - 1)).toBe(over) // hours later, still before the reset
  expect(heldVerdict({ verdict: over, at }, RESET)).toBeNull() // the reset came: unknown
  expect(heldVerdict({ verdict: { ...over, share: 0, resetsAt: null }, at }, at + 86_400_000)?.verdict).toBe('opus') // share 0: for good
  expect(heldVerdict({ verdict: { ...over, resetsAt: null }, at }, at + FABLE_VERDICT_STALE_MS)?.verdict).toBe('opus')
  expect(heldVerdict({ verdict: { ...over, resetsAt: null }, at }, at + FABLE_VERDICT_STALE_MS + 1)).toBeNull()
  expect(heldVerdict({ verdict: under, at }, at + FABLE_VERDICT_STALE_MS)).toBe(under)
  expect(heldVerdict({ verdict: under, at }, at + FABLE_VERDICT_STALE_MS + 1)).toBeNull()
  expect(FABLE_VERDICT_STALE_MS).toBe(10 * 60_000)
})

test('opusLine names the setting and the share in force; no reading says why; headless says so', () => {
  expect(opusLine(parseVerdict(JSON.stringify(OVER)))).toBe('Fable -> opus: Fable week 85.3% >= share 80% (SINTER_FABLE_SHARE)')
  expect(opusLine(parseVerdict(JSON.stringify({ ...OVER, state: 'unknown', percentUsed: null, reason: 'share 0: opus always' }))))
    .toBe('Fable -> opus: share 0: opus always (SINTER_FABLE_SHARE)')
  expect(opusLine(null)).toBe('Fable -> opus: no Fable verdict (sessions.py fable failed) in an unattended session (SINTER_FABLE_SHARE)')
  expect(opusLine(null, 'headless')).toBe("Fable -> opus: headless session, no one to answer Claude Code's credit prompt")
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

test('telling keys on the reset rounded to the hour: a jittered stamp per probe is the same reset (M1)', () => {
  const at = (resetsAt: string) => parseVerdict(JSON.stringify({ ...OVER, resetsAt }))
  const first = telling(null, 'opus', at('2026-10-17T07:59:59.848611Z'), RESET - 3_600_000)
  expect(first.line).not.toBeNull()
  expect(telling(first.told, 'opus', at('2026-10-17T08:00:00.055388Z'), RESET - 1_800_000).line).toBeNull()
  expect(telling(first.told, 'opus', at('2026-10-24T08:00:00.1Z'), RESET + 1000).line).not.toBeNull() // a new week
})

test('telling a headless session: once, and no Fable back to promise', () => {
  const first = telling(null, 'opus', null, RESET, 'headless')
  expect(first.line).toBe(opusLine(null, 'headless'))
  expect(telling(first.told, 'opus', null, RESET + 1, 'headless').line).toBeNull()
  expect(telling(first.told, 'opus', null, RESET + 86_400_000, 'headless').line).toBeNull()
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

test('fableReadEvery: a session holding its main loop on Fable reads every FABLE_NEAR_MS, whatever the share distance (j108 final I1)', () => {
  const normal = 30 * 60_000
  expect(fableReadEvery({ ...UNDER, percentUsed: 10 } as never, normal, true)).toBe(FABLE_NEAR_MS)
  expect(fableReadEvery({ ...UNDER, percentUsed: 95 } as never, normal, true)).toBe(FABLE_NEAR_MS)
  expect(fableReadEvery(null, normal, true)).toBe(FABLE_NEAR_MS)
  expect(fableReadEvery({ ...UNDER, percentUsed: 10 } as never, normal, false)).toBe(normal)
})

// j108: a key session's verdict in an autonomous project (sessions.py fable --json, D2).
const KEY_FABLE = { ...UNDER, unattended: true, cause: null, key: true, mainLoop: 'fable' } as const
const KEY_SHARE = { ...OVER, unattended: true, cause: 'share', key: true, mainLoop: 'opus' } as const
const KEY_DROPPED = { ...KEY_FABLE, key: false, mainLoop: 'opus' } as const // mode attended again, or the key flag off

test('fableFor keeps a context suffix: opus[1m] -> fable[1m], else fable', () => {
  expect(fableFor('opus')).toBe('fable')
  expect(fableFor('opus[1m]')).toBe('fable[1m]')
  expect(fableFor('claude-opus-5-5[1M]')).toBe('fable[1m]')
  expect(fableFor('sonnet')).toBe('fable')
  expect(fableFor(undefined)).toBe('fable')
})

test("parseVerdict reads the verdict's cause, key and main loop; an older sessions.py's verdict has none", () => {
  expect(parseVerdict(JSON.stringify(KEY_FABLE))).toEqual(KEY_FABLE)
  expect(parseVerdict(JSON.stringify(KEY_SHARE))).toEqual(KEY_SHARE)
  for (const cause of ['zero', 'headless', 'unknown'] as const)
    expect(parseVerdict(JSON.stringify({ ...KEY_SHARE, cause }))?.cause).toBe(cause)
  // Absent (an older sessions.py): left out, read as no cause, not key, main loop opus.
  const older = parseVerdict(JSON.stringify(UNDER))!
  expect(['cause' in older, 'key' in older, 'mainLoop' in older]).toEqual([false, false, false])
  // Present but no value this mod knows: no cause, not key, main loop opus.
  expect(parseVerdict(JSON.stringify({ ...KEY_SHARE, cause: 'later' }))?.cause).toBeNull()
  expect(parseVerdict(JSON.stringify({ ...KEY_SHARE, cause: 'pace' }))?.cause).toBeNull() // owner change: no pace cause
  expect(parseVerdict(JSON.stringify({ ...KEY_FABLE, key: 'yes' }))?.key).toBe(false)
  expect(parseVerdict(JSON.stringify({ ...KEY_FABLE, mainLoop: 'haiku' }))?.mainLoop).toBe('opus')
})

test('upRewrite: a turn is held on Fable only when the main loop is; a held turn ends only when the main loop is opus with no cause', () => {
  const read = (verdict: object) => parseVerdict(JSON.stringify(verdict))
  // Not holding: the verdict's main loop decides; none, or an older sessions.py's, never holds.
  expect(upRewrite('opus[1m]', read(KEY_FABLE), false)).toBe('fable[1m]')
  expect(upRewrite('opus', read(KEY_SHARE), false)).toBeNull()
  expect(upRewrite('opus', read(KEY_DROPPED), false)).toBeNull()
  expect(upRewrite('opus', null, false)).toBeNull()
  expect(upRewrite('opus', read(UNDER), false)).toBeNull()
  // Holding: Fable on, j116's guard takes a step down on any cause; mode attended or key off ends the hold.
  expect(upRewrite('opus[1m]', read(KEY_FABLE), true)).toBe('fable[1m]')
  expect(upRewrite('opus[1m]', read(KEY_SHARE), true)).toBe('fable[1m]')
  expect(upRewrite('opus[1m]', null, true)).toBe('fable[1m]') // the run failed, nothing held: j116's unattended rule
  expect(upRewrite('opus[1m]', read(KEY_DROPPED), true)).toBeNull()
  expect(upRewrite('opus[1m]', read(UNDER), true)).toBeNull() // an older sessions.py now: main loop opus, no cause
})

test('telling in an autonomous project: each cause told once per reset, the line ending with it', () => {
  const share = parseVerdict(JSON.stringify(KEY_SHARE))
  const unknown = parseVerdict(JSON.stringify({ ...KEY_SHARE, state: 'unknown', percentUsed: null, cause: 'unknown',
    reason: 'no Fable reading' }))
  const first = telling(null, 'opus', unknown, RESET - 2000, 'unattended', true)
  expect(first.line).toBe(`${opusLine(unknown, 'unattended')} [unknown]`)
  const second = telling(first.told, 'opus', share, RESET - 1000, 'unattended', true)
  expect(second.line).toBe(`${opusLine(share, 'unattended')} [share]`)
  expect(second.line?.endsWith(' [share]')).toBe(true)
  expect(telling(second.told, 'opus', share, RESET - 500, 'unattended', true)).toEqual({ line: null, told: second.told })
  // Fable back after the reset: j116's line.
  expect(telling(second.told, 'fable', parseVerdict(JSON.stringify(KEY_FABLE)), RESET + 1000, 'unattended', true))
    .toEqual({ line: FABLE_AGAIN, told: null })
})

test('telling with no cause, or not in an autonomous project, is j116 telling byte for byte (I3)', () => {
  const share = parseVerdict(JSON.stringify(KEY_SHARE))
  const over = parseVerdict(JSON.stringify(OVER)) // an older sessions.py: no cause
  for (const [verdict, presence, autonomous] of [
    [over, 'unattended', true], [null, 'unattended', true],
    [{ ...share!, cause: null }, 'unattended', true], [null, 'headless', true],
  ] as const) {
    expect(telling(null, 'opus', verdict, RESET - 1000, presence, autonomous))
      .toEqual(telling(null, 'opus', verdict, RESET - 1000, presence))
  }
  // A cause outside an autonomous project: j116's key and line, no cause on either (M-3: literal, not self-compared).
  for (const presence of ['attended', 'unattended'] as const) {
    expect(telling(null, 'opus', share, RESET - 1000, presence, false)).toEqual({
      line: 'Fable -> opus: Fable week 85.3% >= share 80% (SINTER_FABLE_SHARE)',
      told: { key: '2026-10-17T08:00:00.000Z', resetsAt: RESET },
    })
  }
})

test("agentIdOf reads an Agent call's record, finished or launched", () => {
  expect(agentIdOf({ result: { status: 'completed', agentId: 'a1' }, text: '' })).toBe('a1')
  expect(agentIdOf({ result: { status: 'async_launched', agentId: 'a2' } })).toBe('a2')
  expect(agentIdOf({ deny: 'no' })).toBeNull()
  expect(agentIdOf({ result: 'text' })).toBeNull()
  expect(agentIdOf(null)).toBeNull()
})
