// Desktop notifications (design §5.2) and whether a heavy program runs, which holds them. Pure. Windows: PowerShell runs the
// plugin's scripts/toast.ps1, the words in the environment so no quoting can break them; Linux: notify-send; macOS:
// osascript, the words as its arguments.

import type { Toast } from './decide.ts'

export type Platform = 'windows' | 'linux' | 'mac' | 'other'

export const toastCommand = (root: string, toast: Toast, platform: Platform): { argv: string[]; env?: Record<string, string> } | null => {
  if (platform === 'windows')
    return {
      argv: [
        'powershell', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden',
        '-File', `${root}/scripts/toast.ps1`,
      ],
      env: { CLAUDE_TOAST_TITLE: toast.title, CLAUDE_TOAST_TEXT: toast.text },
    }
  if (platform === 'linux') return { argv: ['notify-send', '--', toast.title, toast.text] }
  if (platform === 'mac')
    return {
      argv: [
        'osascript', '-e', 'on run argv', '-e', 'display notification (item 2 of argv) with title (item 1 of argv)',
        '-e', 'end run', '--', toast.title, toast.text,
      ],
    }
  return null
}

// The heavy programs that hold notifications while they run (a render, an edit, anything full screen): the
// `heavyPrograms` option, process names without `.exe`, a trailing `*` matching any name it starts.
export type Program = { name: string; prefix: boolean }

export const parsePrograms = (text: string): Program[] =>
  text
    .split(',')
    .map(part => part.trim().toLowerCase())
    .filter(Boolean)
    .map(part => (part.endsWith('*') ? { name: part.slice(0, -1), prefix: true } : { name: part, prefix: false }))

// Process names from `tasklist /FO CSV /NH` (Windows) and from `ps -A -o comm=` (elsewhere).
export const tasklistNames = (csv: string): string[] =>
  csv.split(/\r?\n/).map(line => /^"([^"]+)"/.exec(line)?.[1]?.replace(/\.exe$/i, '')).filter((n): n is string => Boolean(n))

export const psNames = (out: string): string[] =>
  out.split(/\r?\n/).map(line => line.trim().split('/').pop() ?? '').filter(Boolean)

export const isRunning = (names: string[], programs: Program[]): boolean =>
  names.some(raw => {
    const name = raw.toLowerCase()
    return programs.some(p => (p.prefix ? name.startsWith(p.name) : name === p.name))
  })
