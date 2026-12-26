import { describe, expect, test } from 'claude-code/testing'
import { isRunning, parsePrograms, psNames, tasklistNames, toastCommand } from '../hooks/toast.ts'

describe('toastCommand', () => {
  test('Windows: runs the plugin toast script hidden, the words in the environment where no quoting can break them', () => {
    const got = toastCommand('C:/Dev/ClaudeMods/coordinator', { title: 'ships needs you', text: 'which "map"? & why' }, 'windows')
    expect(got?.argv).toEqual([
      'powershell', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden',
      '-File', 'C:/Dev/ClaudeMods/coordinator/scripts/toast.ps1',
    ])
    expect(got?.env).toEqual({ CLAUDE_TOAST_TITLE: 'ships needs you', CLAUDE_TOAST_TEXT: 'which "map"? & why' })
  })

  test('Windows: the notification goes away by itself: only its words reach the script', () => {
    expect(Object.keys(toastCommand('r', { title: 't', text: 'x' }, 'windows')?.env ?? {}).sort()).toEqual([
      'CLAUDE_TOAST_TEXT', 'CLAUDE_TOAST_TITLE',
    ])
  })

  test('Linux: notify-send at normal urgency, so it goes away by itself; the words as arguments, after --', () => {
    expect(toastCommand('r', { title: '-t', text: 'x' }, 'linux')?.argv).toEqual(['notify-send', '--', '-t', 'x'])
  })

  test('macOS: osascript reads the words from its arguments, never from its script', () => {
    const argv = toastCommand('r', { title: '-e "b"', text: 'c' }, 'mac')?.argv ?? []
    expect(argv[0]).toBe('osascript')
    expect(argv.slice(-3)).toEqual(['--', '-e "b"', 'c'])
    expect(argv.slice(0, -2).join(' ')).not.toContain('"b"')
  })

  test('elsewhere: no command', () => {
    expect(toastCommand('r', { title: 't', text: 'x' }, 'other')).toBeNull()
  })
})

describe('heavy programs', () => {
  test('parsePrograms reads a comma list; a trailing * matches any name it starts', () => {
    expect(parsePrograms(' Blender, Resolve-* ,, ')).toEqual([
      { name: 'blender', prefix: false },
      { name: 'resolve-', prefix: true },
    ])
    expect(parsePrograms('')).toEqual([])
  })

  test('process names from tasklist (Windows) and ps (elsewhere), .exe dropped', () => {
    expect(tasklistNames('"explorer.exe","1"\r\n"Blender.exe","2","Console"\r\n')).toEqual(['explorer', 'Blender'])
    expect(psNames('systemd\n/usr/bin/steam\nhl2_linux\n')).toEqual(['systemd', 'steam', 'hl2_linux'])
  })

  test('isRunning: an exact name, or a prefix; a near name is not one', () => {
    const programs = parsePrograms('Blender, Resolve-*')
    expect(isRunning(['explorer', 'Blender'], programs)).toBe(true)
    expect(isRunning(['Resolve-Studio'], programs)).toBe(true)
    expect(isRunning(['BlenderLauncher', 'Code'], programs)).toBe(false)
    expect(isRunning(['Blender'], [])).toBe(false)
  })
})
