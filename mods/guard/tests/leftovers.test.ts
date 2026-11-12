import type { On } from 'claude-code'
import { expect, test } from 'claude-code/testing'

// The engine's side: Bash and PowerShell answer with a background task when `command` says so, TaskStop records the
// ids it was asked to stop (`gone` lists ids it answers with an error, as a finished task does).
const world = (on: On, gone: string[] = []) => {
  const stopped: string[] = []
  for (const tool of ['Bash', 'PowerShell'] as const) {
    on('tool.call', { tool }, ($, e) => {
      const task = /^background (\S+)/.exec((e as { command: string }).command)?.[1]
      return { result: (task ? { backgroundTaskId: task } : { stdout: 'done' }) as never }
    })
  }
  // Monitor answers `{ taskId }` for its watch (claude-code.d.ts BuiltinToolInputs.Monitor).
  on('tool.call', { tool: 'Monitor' }, ($, e) => {
    const task = /^watch (\S+)/.exec((e as { command: string }).command)?.[1]
    return { result: (task ? { taskId: task, timeoutMs: 1000 } : { taskId: 'unused' }) as never }
  })
  on('tool.call', { tool: 'TaskStop' as never }, ($, e) => {
    const id = (e as unknown as { task_id: string }).task_id
    if (gone.includes(id)) return { deny: `No task found with ID: ${id}` }
    stopped.push(id)
    return { result: { task_id: id } as never }
  })
  on('tool.call', { tool: 'SubagentHandback' as never }, ($, e) => {
    const refused = (e as unknown as { message: string }).message === 'refuse me'
    return refused ? { deny: 'not now' } : { result: 'delivered' as never }
  })
  on('turn.complete', () => ({ text: '' }))
  return stopped
}

type Call = { tool: 'Bash' | 'PowerShell' | 'Monitor'; command: string; agentId?: string }
const run = ($: never, command: string, agentId?: string, tool: Call['tool'] = 'Bash') =>
  ($ as { tool: { call: (input: Call) => Promise<unknown> } }).tool.call({ tool, command, agentId })
const handBack = ($: never, agentId: string, message = 'my report') =>
  ($ as { tool: { call: (input: unknown) => Promise<{ deny?: string; result?: unknown }> } }).tool.call({
    tool: 'SubagentHandback',
    message,
    agentId,
  })
const turnDone = (reason: string, agentId?: string) =>
  ({ answer: '', durationMs: 1, isAborted: reason === 'aborted', turnId: 't1', reason, agentId }) as never

test("an agent's hand-back stops the background commands it left, each once", async ($, on) => {
  const stopped = world(on)
  await run($ as never, 'background b1', 'a1')
  await run($ as never, 'background b2', 'a1', 'PowerShell')
  await run($ as never, 'plain', 'a1')
  const result = await handBack($ as never, 'a1')
  expect(result.result).toBe('delivered')
  expect(stopped).toEqual(['b1', 'b2'])
  await handBack($ as never, 'a1')
  expect(stopped).toEqual(['b1', 'b2'])
})

test("another agent's and the main loop's commands stay", async ($, on) => {
  const stopped = world(on)
  await run($ as never, 'background b1', 'a1')
  await run($ as never, 'background b2', 'a2')
  await run($ as never, 'background b3')
  await handBack($ as never, 'a1')
  expect(stopped).toEqual(['b1'])
})

test('a finished task answering an error leaves the hand-back as it was, and the rest still stop', async ($, on) => {
  const stopped = world(on, ['b1'])
  await run($ as never, 'background b1', 'a1')
  await run($ as never, 'background b2', 'a1')
  expect((await handBack($ as never, 'a1')).result).toBe('delivered')
  expect(stopped).toEqual(['b2'])
})

test('a refused hand-back stops nothing: the agent goes on', async ($, on) => {
  const stopped = world(on)
  await run($ as never, 'background b1', 'a1')
  expect((await handBack($ as never, 'a1', 'refuse me')).deny).toBe('not now')
  expect(stopped).toEqual([])
})

test("an agent's turn that answered leaves its commands: it may be waiting on its own test run", async ($, on) => {
  const stopped = world(on)
  await run($ as never, 'background b1', 'a1')
  await $.turn.complete(turnDone('answer', 'a1'))
  expect(stopped).toEqual([])
})

test("an agent's turn that died stops its commands; the main loop's does not", async ($, on) => {
  const stopped = world(on)
  await run($ as never, 'background b1', 'a1')
  await run($ as never, 'background b2', 'a2')
  await run($ as never, 'background b3')
  await $.turn.complete(turnDone('aborted', 'a1'))
  await $.turn.complete(turnDone('error', 'a2'))
  await $.turn.complete(turnDone('aborted'))
  expect(stopped).toEqual(['b1', 'b2'])
})

test("an agent's Monitor watch is stopped at its hand-back; the main loop's stays (M2)", async ($, on) => {
  const stopped = world(on)
  await run($ as never, 'watch t1', 'a1', 'Monitor')
  await run($ as never, 'background b1', 'a1')
  await run($ as never, 'watch t3', undefined, 'Monitor')
  await handBack($ as never, 'a1')
  expect(stopped).toEqual(['t1', 'b1'])
})
