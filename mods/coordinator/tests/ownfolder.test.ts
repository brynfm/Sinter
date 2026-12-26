import { expect, test } from 'claude-code/testing'
import type { EngineInterface } from 'claude-code'
import { addToLog, clearOldLogs, MOD_LOG_LINES } from '../hooks/modlog.ts'
import { writeOwn } from '../hooks/ownfolder.ts'

const ROLES = 'C:/Dev/Acme/.claude/session-roles'

function disk({ links = [], broken = [], real }: { links?: string[]; broken?: string[]; real?: string } = {}) {
  const calls: string[] = []
  const fs = {
    stat: async (path: string) => {
      if (broken.includes(path)) throw new Error('EACCES')
      if (path.endsWith('/requests')) throw new Error('ENOENT')
      return { isLink: links.includes(path), realPath: links.includes(path) ? real : path }
    },
    exists: async () => true,
    write: async (path: string, _text: string, options?: { ifVersion?: number }) => {
      calls.push(`${options?.ifVersion === 0 ? 'new' : 'over'} ${path.replace(/\.[a-z0-9]+\.tmp$/, ' temporary')}`)
      return { isSet: true }
    },
    rename: async (_from: string, to: string) => void calls.push(`name ${to}`),
  }
  return { $: { fs } as unknown as EngineInterface, calls }
}

// Fault: a linked folder, or a linked file under the name, takes the mod's files out of the project.
test('a file goes below session-roles only through folders of its own, as a new file', async () => {
  const own = disk({ links: [ROLES], real: 'C:\\Dev\\Acme\\.sinter\\state' })
  await writeOwn(own.$, `${ROLES}/dashboard/requests/a.json`, '')
  expect(own.calls).toEqual([`new ${ROLES}/dashboard/requests/a.json temporary`, `name ${ROLES}/dashboard/requests/a.json`])
  const refused = [
    { linked: `${ROLES}/dashboard`, ...disk({ links: [`${ROLES}/dashboard`] }) },
    { linked: `${ROLES}/dashboard`, ...disk({ broken: [`${ROLES}/dashboard`] }) },
    { linked: ROLES, ...disk({ links: [ROLES], real: 'C:\\Dev\\Acme2' }) },
    { linked: ROLES, ...disk({ links: [ROLES], real: 'C:\\Dev\\Acme' }) },
    { linked: ROLES, ...disk({ links: [ROLES] }) }, // it leads nowhere
    { linked: 'C:/Dev/Acme/.claude', ...disk({ links: ['C:/Dev/Acme/.claude'], real: 'D:\\x' }) },
  ]
  for (const { $, calls, linked } of refused) {
    let said = ''
    await writeOwn($, `${ROLES}/dashboard/board-data.js`, '').catch(error => (said = String(error)))
    expect(said).toContain(`${linked} `)
    expect(calls).toEqual([])
  }
})

// Fault: the log grows without end, a file that cannot be looked at is replaced by the new lines, a planted link's
// text is copied into it, or a live chat's file is cleared.
test('a chat log keeps its newest lines, never reads a link and only old logs are cleared', async () => {
  const DAY = 24 * 60 * 60_000
  const files = new Map<string, string>()
  const removed: string[] = []
  let linked = false
  let broken = false
  let unnamed = ''
  const $ = { fs: {
    stat: async (path: string) => {
      if (broken && path.endsWith('.log')) throw new Error('EBUSY')
      if (path.endsWith('.log') && !files.has(path)) throw new Error('ENOENT')
      return { isLink: linked && path.endsWith('.log'), realPath: path }
    },
    exists: async (path: string) => files.has(path),
    read: async (path: string) => files.get(path)!,
    write: async (_path: string, text: string) => {
      unnamed = text
      return { isSet: true }
    },
    rename: async (_from: string, to: string) => void files.set(to, unnamed),
    list: async () => [['old.log', 1], ['new.log', 8 * DAY], ['notes.md', 1]].map(([name, mtimeMs]) => ({ name, mtimeMs, kind: 'file' })),
    remove: async (path: string) => void removed.push(path),
  } } as unknown as EngineInterface
  const folder = `${ROLES}/mod-log`
  for (let at = 0; at <= MOD_LOG_LINES; at++) await addToLog($, folder, 'a-1', [`t${at} line ${at}`])
  await addToLog($, folder, 'a-1', ['t900 same\n  twice', 't901 same twice', 't902 same twice'])
  const lines = files.get(`${folder}/a-1.log`)!.trim().split('\n')
  expect(lines.length).toBe(MOD_LOG_LINES)
  expect(lines.slice(-2)).toEqual([`t${MOD_LOG_LINES} line ${MOD_LOG_LINES}`, 't900 same twice (x3, last t902)'])
  broken = true
  let said = ''
  await addToLog($, folder, 'a-1', ['t902 lost']).catch(error => (said = String(error)))
  expect(said).toContain('cannot be looked at')
  expect(files.get(`${folder}/a-1.log`)!.trim().split('\n')).toEqual(lines)
  broken = false
  linked = true
  await addToLog($, folder, 'a-1', ['t903 alone'])
  expect(files.get(`${folder}/a-1.log`)).toBe('t903 alone\n')
  await clearOldLogs($, folder, 9 * DAY)
  expect(removed).toEqual([`${folder}/old.log`])
})
