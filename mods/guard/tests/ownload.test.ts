import type { On } from 'claude-code'
import { describe, expect, mock, test } from 'claude-code/testing'
import { ownLoadRefusal } from '../hooks/ownload.ts'

// A session whose own file says `file` (undefined: unreadable) and whose `busy --own --json` prints `busy`
// (undefined: the run fails). `runs`: each command the guard ran. Nothing reaches the real disk or process list.
const ROOT = !/^file:\/\/\/[A-Za-z]:/.test(import.meta.url) ? '/dev' : 'C:/Dev'
const NOW = Date.parse('2026-12-19T12:00:00Z')
const OWN = `${ROOT}/places/own/s1.json`
const slashed = (path: string) => path.split(String.fromCharCode(92)).join('/')
const ADVICE = ' Run it in the foreground once they finish.'
const NAMED = "Held: this session's own processes use 9 threads (limit 4): cargo.exe. Wait for them to finish."

type World = { file?: object; busy?: object }
const world = (on: On, { file, busy }: World) => {
  const runs: string[][] = []
  mock.env(on, { SINTER_PLACES_DIR: `${ROOT}/places`, USERPROFILE: `${ROOT}/home`, OS: 'Windows_NT' })
  mock.clock(on, { now: NOW })
  on('session.id', () => ({ value: 's1' }))
  on('session.root', () => ({ value: `${ROOT}/App` }))
  on('session.cwd', () => ({ value: `${ROOT}/App` }))
  on('fs.exists', () => ({ value: false }))
  on('fs.stat', () => ({ deny: 'ENOENT' }))
  on('fs.read', (_, e) => (file !== undefined && slashed(e.path) === OWN ? { value: JSON.stringify(file) } : { deny: 'ENOENT' }))
  on('process.run', (_, e) => {
    runs.push([...e.argv])
    if (busy === undefined) return { deny: 'cannot start' }
    return { value: { exitCode: (busy as { over?: unknown }).over ? 75 : 0, stdout: JSON.stringify(busy), stderr: '' } as never }
  })
  on('tool.call', { tool: 'Bash' }, () => ({ deny: 'reached the tool' }))
  return runs
}
type Call = { tool: { call: (e: never) => unknown } }
const bash = async ($: Call, background: boolean) =>
  ((await $.tool.call({ tool: 'Bash', command: 'cargo build', run_in_background: background } as never)) as { deny?: string }).deny

const at = (secondsAgo: number) => NOW / 1000 - secondsAgo
const OVER = { at: at(2), cpu: {}, threads: 9.24, over: true } // under MIN_ELAPSED: trusted

describe('own-tree hold on background shell calls (j497 T7)', () => {
  test('background + fresh file over -> refused, busy not run', async ($, on) => {
    const runs = world(on, { file: OVER })
    const deny = await bash($, true)
    expect(deny).toContain("Held: this session's own processes use 9.2 threads")
    expect(deny).toContain(ADVICE)
    expect(runs).toEqual([])
  })
  test('foreground + over -> passes, nothing read or run', async ($, on) => {
    const runs = world(on, { file: OVER, busy: { over: true, line: NAMED } })
    expect(await bash($, false)).toBe('reached the tool')
    expect(runs).toEqual([])
  })
  test('stale file -> busy --own consulted; its over and named line decide', async ($, on) => {
    const runs = world(on, { file: { ...OVER, at: at(600) }, busy: { over: true, threads: 9, limit: 4, line: NAMED } })
    expect(await bash($, true)).toBe(NAMED + ADVICE)
    expect(runs.length).toBe(1)
    expect(runs[0].slice(2)).toEqual(['busy', '--own', '--json'])
    expect(slashed(runs[0][1] ?? '')).toBe(`${ROOT}/home/.claude/skills/sessions/sessions.py`)
  })
  test('review F1: a not-over file 30 s old is not trusted; busy over -> refused', async ($, on) => {
    const runs = world(on, { file: { ...OVER, at: at(30), over: false }, busy: { over: true, line: NAMED } })
    expect(await bash($, true)).toBe(NAMED + ADVICE)
    expect(runs.length).toBe(1)
  })
  test('review F1: an over file 30 s old is not trusted; busy not over -> passes', async ($, on) => {
    world(on, { file: { ...OVER, at: at(30) }, busy: { over: false, line: null } })
    expect(await bash($, true)).toBe('reached the tool')
  })
  test('stale file, busy not over -> passes', async ($, on) => {
    world(on, { file: { ...OVER, at: at(600) }, busy: { over: false, threads: 1, limit: 4, line: null } })
    expect(await bash($, true)).toBe('reached the tool')
  })
  test('unreadable file and busy failing -> passes', async ($, on) => {
    const runs = world(on, {})
    expect(await bash($, true)).toBe('reached the tool')
    expect(runs.length).toBe(1)
  })
  test('fresh file without a verdict, busy over null -> passes', async ($, on) => {
    world(on, { file: { at: at(1), cpu: {}, threads: null, over: null }, busy: { over: null, line: null } })
    expect(await bash($, true)).toBe('reached the tool')
  })
})

test('the pure rule refuses only a background call while over', () => {
  expect(ownLoadRefusal(true, true, 'Held: x.')).toBe('Held: x.' + ADVICE)
  expect(ownLoadRefusal(false, true, 'Held: x.')).toBe(null)
  expect(ownLoadRefusal(true, false, null)).toBe(null)
  expect(ownLoadRefusal(true, null, null)).toBe(null)
})
