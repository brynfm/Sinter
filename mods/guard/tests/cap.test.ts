import type { On } from 'claude-code'
import { expect, test } from 'claude-code/testing'

// The engine's side of a subagent's life, as the cap reads it: the spawn names the agent, each model step reports
// usage (input + cache read + cache write + output = the context the next request carries), and its tool calls
// reach a Grep that answers. `reached` lists the calls the cap let through.
const world = (on: On) => {
  const reached: string[] = []
  let context = 0
  on('agent.spawn', () => ({ model: 'opus', agentId: 'a1' }))
  on('turn.step', async function* ($, e) {
    return {
      turnId: e.turnId,
      index: e.index,
      answer: '',
      toolUses: [],
      stopReason: 'tool_use' as const,
      usage: { input_tokens: 10, cache_read_input_tokens: context - 1010, cache_creation_input_tokens: 500, output_tokens: 500, model: 'opus' },
    }
  })
  on('tool.call', { tool: 'Grep' }, ($, e) => {
    reached.push(e.pattern)
    return { result: { mode: 'files_with_matches', filenames: [], numFiles: 0 } as never }
  })
  return { reached, setContext: (tokens: number) => (context = tokens) }
}

const SPAWN = { tool_use_id: 'u1', description: 'build', subagentType: 'general-purpose', provider: { plugin: 'engine', tier: 'core' }, parentModel: 'opus', background: true, fork: false } as const

// The manifest default (plugin.json userConfig agentContextCap), in thousand tokens: every test of the default cap
// reads it here, so a new default changes this line only. NEAR: past the 80% warn line, under the cap.
const DEFAULT_CAP = 300
const NEAR = DEFAULT_CAP - 40
const k = (thousands: number) => thousands * 1000
const told = (thousands: number) => `${thousands}k of your ${DEFAULT_CAP}k context cap`

// One model step of agent `agentId` (main when undefined) at `tokens` of context, read to its end.
const step = async ($: Parameters<Parameters<typeof test>[1]>[0], agentId: string | undefined, tokens: number, setContext: (n: number) => void) => {
  setContext(tokens)
  const stream = $.turn.step({ turnId: 't', index: 0, model: 'opus', messageCount: 2, ...(agentId ? { agentId } : {}) })
  for await (const _ of stream) {
    // Nothing streams from the fake: only the result matters.
  }
  return stream.result
}

const grep = ($: Parameters<Parameters<typeof test>[1]>[0], pattern: string, agentId?: string) =>
  $.tool.call({ tool: 'Grep', pattern, ...(agentId ? { agentId } : {}) } as never) as Promise<{ deny?: string; context?: readonly string[] }>

test('an agent under its warn line hears nothing', async ($, on) => {
  const { reached, setContext } = world(on)
  await $.agent.spawn({ ...SPAWN, prompt: 'Build task 1.' })
  await step($, 'a1', 150_000, setContext)
  const result = await grep($, 'x', 'a1')
  expect(reached).toEqual(['x'])
  expect(result.context ?? []).toEqual([])
})

test('an agent past 80% of the default cap is told its context once', async ($, on) => {
  const { reached, setContext } = world(on)
  await $.agent.spawn({ ...SPAWN, prompt: 'Build task 1.' })
  await step($, 'a1', k(NEAR), setContext)
  const first = await grep($, 'x', 'a1')
  const second = await grep($, 'y', 'a1')
  expect(reached).toEqual(['x', 'y'])
  expect(first.context?.join('\n')).toContain(told(NEAR))
  expect(second.context ?? []).toEqual([])
})

test('an agent at its cap has every tool call refused, with what to do instead', async ($, on) => {
  const { reached, setContext } = world(on)
  await $.agent.spawn({ ...SPAWN, prompt: 'Build task 1.' })
  await step($, 'a1', k(DEFAULT_CAP + 1), setContext)
  const result = await grep($, 'x', 'a1')
  expect(reached).toEqual([])
  expect(result.deny).toContain(told(DEFAULT_CAP + 1))
  expect(result.deny).toContain('deliver your report now')
})

test("past its cap an agent's leftover commands can still be stopped (CIDE #23)", async ($, on) => {
  const { setContext } = world(on)
  on('tool.call', { tool: 'TaskStop' as never }, () => ({ result: 'stopped' as never }))
  await $.agent.spawn({ ...SPAWN, prompt: 'Build task 1.' })
  await step($, 'a1', k(DEFAULT_CAP + 50), setContext)
  const result = (await $.tool.call({ tool: 'TaskStop', task_id: 'b1', agentId: 'a1' } as never)) as { deny?: string }
  expect(result.deny).toBeUndefined()
})

// Live check 2026-10-18 (agent a14702235e137ec71): refusing the hand-back lost the report it was told to send.
test('an agent past its cap can still deliver its report', async ($, on) => {
  const { setContext } = world(on)
  const delivered: string[] = []
  on('tool.call', { tool: 'SubagentHandback' as never }, ($, e) => {
    delivered.push((e as unknown as { message: string }).message)
    return { result: 'delivered' as never }
  })
  await $.agent.spawn({ ...SPAWN, prompt: 'Build task 1.' })
  await step($, 'a1', k(DEFAULT_CAP + 50), setContext)
  const result = (await $.tool.call({ tool: 'SubagentHandback', message: 'my report', agentId: 'a1' } as never)) as { deny?: string }
  expect(result.deny).toBeUndefined()
  expect(delivered).toEqual(['my report'])
})

test('a brief sets its own cap with a "Context cap: Nk" line', async ($, on) => {
  const { reached, setContext } = world(on)
  await $.agent.spawn({ ...SPAWN, prompt: 'Build task 1.\nContext cap: 400k\nRead only BSFoo.cpp.' })
  await step($, 'a1', 300_000, setContext)
  const quiet = await grep($, 'x', 'a1')
  await step($, 'a1', 330_000, setContext)
  const warned = await grep($, 'y', 'a1')
  expect(reached).toEqual(['x', 'y'])
  expect(quiet.context ?? []).toEqual([])
  expect(warned.context?.join('\n')).toContain('330k of your 400k context cap')
})

test('a resumed agent keeps its cap unless the resume names a new one', async ($, on) => {
  const { reached, setContext } = world(on)
  await $.agent.spawn({ ...SPAWN, prompt: 'Context cap: 300k' })
  await $.agent.spawn({ ...SPAWN, prompt: 'Carry on.', resume: { agentId: 'a1' } })
  await step($, 'a1', 260_000, setContext)
  await grep($, 'x', 'a1')
  await $.agent.spawn({ ...SPAWN, prompt: 'Finish the commit. Context cap: 250k', resume: { agentId: 'a1' } })
  const refused = await grep($, 'y', 'a1')
  expect(reached).toEqual(['x'])
  expect(refused.deny).toContain('260k of your 250k context cap')
})

test('the cap option sets the default', { options: { agentContextCap: 100 } }, async ($, on) => {
  const { reached, setContext } = world(on)
  await $.agent.spawn({ ...SPAWN, prompt: 'Build.' })
  await step($, 'a1', 101_000, setContext)
  const result = await grep($, 'x', 'a1')
  expect(reached).toEqual([])
  expect(result.deny).toContain('101k of your 100k context cap')
})

// CIDE #2: `claude plugin install` leaves the option unset; the engine fills in plugin.json's default.
// (`plugin configure --values-stdin` stores "300" as the number; a stored string would stop the module loading.)
test('an unset cap option is the manifest default', async ($, on) => {
  const { reached, setContext } = world(on)
  await $.agent.spawn({ ...SPAWN, prompt: 'Build.' })
  await step($, 'a1', k(DEFAULT_CAP + 1), setContext)
  const result = await grep($, 'x', 'a1')
  expect(reached).toEqual([])
  expect(result.deny).toContain(told(DEFAULT_CAP + 1))
})

test('a cap of 0 refuses nothing', { options: { agentContextCap: 0 } }, async ($, on) => {
  const { reached, setContext } = world(on)
  await $.agent.spawn({ ...SPAWN, prompt: 'Build.' })
  await step($, 'a1', 900_000, setContext)
  const result = await grep($, 'x', 'a1')
  expect(reached).toEqual(['x'])
  expect(result.context ?? []).toEqual([])
})

// The engine's own forks (memory, compaction) carry agent ids no spawn named, and start at the session's whole context.
test('a loop whose spawn the guard never saw is not capped', async ($, on) => {
  const { reached, setContext } = world(on)
  await step($, 'b7', 380_000, setContext)
  const result = await grep($, 'x', 'b7')
  expect(reached).toEqual(['x'])
  expect(result.context ?? []).toEqual([])
})

test("a fork is not capped: it starts with its parent's whole context", async ($, on) => {
  const { reached, setContext } = world(on)
  await $.agent.spawn({ ...SPAWN, subagentType: 'fork', fork: true, prompt: 'Look into X.' })
  await step($, 'a1', 380_000, setContext)
  await grep($, 'x', 'a1')
  expect(reached).toEqual(['x'])
})

test('an agent with no model step yet is let through', async ($, on) => {
  const { reached } = world(on)
  await $.agent.spawn({ ...SPAWN, prompt: 'Build.' })
  await grep($, 'x', 'a1')
  expect(reached).toEqual(['x'])
})

test('the main loop is never capped', async ($, on) => {
  const { reached, setContext } = world(on)
  await step($, undefined, 380_000, setContext)
  const result = await grep($, 'x')
  expect(reached).toEqual(['x'])
  expect(result.context ?? []).toEqual([])
})

test('an agent that compacted below its warn line is warned again on the way back up', async ($, on) => {
  const { setContext } = world(on)
  await $.agent.spawn({ ...SPAWN, prompt: 'Build.' })
  await step($, 'a1', k(NEAR), setContext)
  await grep($, 'x', 'a1')
  await step($, 'a1', 60_000, setContext)
  await grep($, 'y', 'a1')
  await step($, 'a1', k(NEAR + 10), setContext)
  const again = await grep($, 'z', 'a1')
  expect(again.context?.join('\n')).toContain(told(NEAR + 10))
})

// The main loop's compaction warning: autoCompactWindow (tokens) is read from the settings, the one source.
const withWindow = (on: On, window: number | undefined) => on('settings.read', () => ({ value: (window === undefined ? {} : { autoCompactWindow: window }) as never }))

test('the main loop is told once, at 90% of the compact window, to rewrite handoff.md', async ($, on) => {
  const { reached, setContext } = world(on)
  withWindow(on, 400_000)
  await step($, undefined, 359_000, setContext)
  const quiet = await grep($, 'x')
  await step($, undefined, 361_000, setContext)
  const warned = await grep($, 'y')
  const again = await grep($, 'z')
  expect(reached).toEqual(['x', 'y', 'z'])
  expect(quiet.context ?? []).toEqual([])
  expect(warned.context?.join('\n')).toBe(
    'Context 361k of the 400k compact window: auto compaction is near. Rewrite handoff.md now (Compacting rule), so the post-compact note is current.',
  )
  expect(again.context ?? []).toEqual([])
})

test('the main loop is told again on the climb after a compaction', async ($, on) => {
  const { setContext } = world(on)
  withWindow(on, 400_000)
  await step($, undefined, 370_000, setContext)
  await grep($, 'x')
  await step($, undefined, 40_000, setContext)
  const low = await grep($, 'y')
  await step($, undefined, 365_000, setContext)
  const again = await grep($, 'z')
  expect(low.context ?? []).toEqual([])
  expect(again.context?.join('\n')).toContain('Context 365k of the 400k compact window')
})

test('the main loop is never refused, whatever its context', async ($, on) => {
  const { reached, setContext } = world(on)
  withWindow(on, 400_000)
  await step($, undefined, 900_000, setContext)
  const result = await grep($, 'x')
  expect(reached).toEqual(['x'])
  expect(result.deny).toBeUndefined()
})

test('with no autoCompactWindow set the main loop is not warned', async ($, on) => {
  const { reached, setContext } = world(on)
  withWindow(on, undefined)
  await step($, undefined, 900_000, setContext)
  const result = await grep($, 'x')
  expect(reached).toEqual(['x'])
  expect(result.context ?? []).toEqual([])
})

test('calls made at once in one step get one note between them, main loop and agent alike', async ($, on) => {
  const { setContext } = world(on)
  withWindow(on, 400_000)
  await step($, undefined, 361_000, setContext)
  const main = await Promise.all([grep($, 'x'), grep($, 'y')])
  await $.agent.spawn({ ...SPAWN, prompt: 'Build.' })
  await step($, 'a1', k(NEAR), setContext)
  const agent = await Promise.all([grep($, 'x', 'a1'), grep($, 'y', 'a1')])
  expect(main.filter(result => (result.context ?? []).length > 0).length).toBe(1)
  expect(agent.filter(result => (result.context ?? []).length > 0).length).toBe(1)
})

test('a call refused elsewhere carries no note: the next call gets it', async ($, on) => {
  const { setContext } = world(on)
  withWindow(on, 400_000)
  on('tool.call', { tool: 'Glob' }, () => ({ deny: 'not here' }))
  const glob = (agentId?: string) => $.tool.call({ tool: 'Glob', pattern: '*', ...(agentId ? { agentId } : {}) } as never) as Promise<{ deny?: string }>
  await step($, undefined, 361_000, setContext)
  expect((await glob()).deny).toBe('not here')
  expect((await grep($, 'x')).context?.join('\n')).toContain('Context 361k of the 400k compact window')
  await $.agent.spawn({ ...SPAWN, prompt: 'Build.' })
  await step($, 'a1', k(NEAR), setContext)
  expect((await glob('a1')).deny).toBe('not here')
  expect((await grep($, 'y', 'a1')).context?.join('\n')).toContain(told(NEAR))
})

test('the compact window is read once a session: the engine reads it only at start', async ($, on) => {
  const { setContext } = world(on)
  let reads = 0
  on('settings.read', () => {
    reads += 1
    return { value: { autoCompactWindow: 400_000 } as never }
  })
  for (const tokens of [200_000, 359_000, 361_000, 40_000, 365_000]) {
    await step($, undefined, tokens, setContext)
    await grep($, `at ${tokens}`)
  }
  expect(reads).toBe(1)
})

test('a subagent is not warned by the main loop rule', async ($, on) => {
  const { setContext } = world(on)
  withWindow(on, 400_000)
  await $.agent.spawn({ ...SPAWN, prompt: 'Context cap: 900k' })
  await step($, 'a1', 380_000, setContext)
  const result = await grep($, 'x', 'a1')
  expect(result.context ?? []).toEqual([])
})
