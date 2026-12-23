// A sinter.py run the person confirmed (Update Sinter, a level change): an extension Pseudoterminal that spawns python
// with argv (no shell, no command line), streams its output, stays open after the exit and owns the exit code. A
// shellPath terminal can close on its exit and take the output with it; this one stays until the person closes it.
'use strict'

import type * as vs from 'vscode'

const childProcess: typeof import('node:child_process') = require('node:child_process') // through the module: a test's stand-in is seen
const { StringDecoder }: typeof import('node:string_decoder') = require('node:string_decoder')

const UPDATE: SinterRun = { terminal: 'Sinter update', subject: 'Sinter update', args: ['update', '--apply'] }
const RELOAD = 'Reload Window'
// Neutral on 0: update --apply exits 0 also when nothing moved (update_move.py).
const FINISHED = 'Sinter update finished. Reload this window to use it; in Claude Code sessions run /reload-plugins.'
const NOT_FINISHED = 'Sinter update did not finish: the Sinter update terminal says why and how to undo.'
const NOT_FINISHED_CLOSED = 'Sinter update did not finish. Undo: python sinter.py rollback --apply.' // its terminal is gone

type RunHost = {
  window: Pick<typeof vs.window, 'createTerminal' | 'showInformationMessage' | 'showWarningMessage'>
  commands: Pick<typeof vs.commands, 'executeCommand'>
}
// `args`: after the script. `subject`: what the terminal's last line says ended.
type SinterRun = { terminal: string; subject: string; args: readonly string[] }
// One run at a time in this window, update and level change alike: both hold this object.
type RunGuard = { running: boolean }
// Every confirm's first button: VS Code makes the first one the default, so an Enter typed as it appears runs nothing.
const NOT_NOW = 'Not now'
const ALREADY_RUNNING = 'A Sinter update or level change is already running: see its terminal.'

const terminalText = (text: string): string => text.replace(/\r?\n/g, '\r\n') // a terminal needs CR LF

// Opens the terminal; the run starts in the clone when VS Code opens it. `ended` runs once, at the exit or a failed
// start (code null). `closed`: the person closed the terminal first; the run goes on, as it does when the
// window closes (then with nobody left to say how it ended).
const runSinter = (host: Pick<RunHost, 'window'>, python: string, script: string, clone: string, run: SinterRun,
  ended: (code: number | null, closed: boolean) => void): vs.Terminal => {
  let listeners: Array<(data: string) => void> = []
  const write = (text: string): void => { for (const listener of listeners) listener(terminalText(text)) }
  let closed = false
  let done = false
  const finish = (code: number | null, problem: string): void => {
    if (done) return
    done = true
    write(`${problem}\n${run.subject} ended (exit code ${code === null ? 'none' : code}). You can close this terminal.\n`)
    ended(code, closed)
  }
  const start = (): void => {
    try {
      // stdin closed: nothing in the run can wait on input this terminal never sends. UTF-8 both streams: sinter.py
      // reconfigures stdout only, and Windows pipes stderr in the ANSI code page (the decoders read UTF-8).
      // Detached: Windows ends an attached child with its window, half way through writing the install.
      const child = childProcess.spawn(python, [script, ...run.args], { cwd: clone, windowsHide: true, detached: true,
        stdio: ['ignore', 'pipe', 'pipe'], env: { ...process.env, PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8' } })
      for (const stream of [child.stdout, child.stderr]) {
        const decoder = new StringDecoder('utf8') // a character split across two chunks stays whole
        stream?.on('data', (chunk: Buffer) => write(decoder.write(chunk)))
      }
      child.on('error', error => finish(null, `Could not start ${python}: ${error.message}`))
      child.on('close', code => finish(code, ''))
    } catch (error) {
      finish(null, `Could not start ${python}: ${error instanceof Error ? error.message : String(error)}`)
    }
  }
  const pty: vs.Pseudoterminal = {
    onDidWrite: listener => {
      listeners.push(listener)
      return { dispose: () => { listeners = listeners.filter(other => other !== listener) } }
    },
    open: () => start(),
    close: () => { closed = true },
  }
  return host.window.createTerminal({ name: run.terminal, pty })
}

// `ended` first, then the outcome: exit 0 -> the reload offer, else the warning, which names the undo itself once the
// terminal is gone.
const runUpdate = (host: RunHost, python: string, script: string, clone: string, ended: () => void): vs.Terminal =>
  runSinter(host, python, script, clone, UPDATE, (code, closed) => {
    ended()
    if (code === 0) {
      void Promise.resolve(host.window.showInformationMessage(FINISHED, RELOAD)).then(choice => {
        if (choice === RELOAD) void host.commands.executeCommand('workbench.action.reloadWindow')
      })
    } else void host.window.showWarningMessage(closed ? NOT_FINISHED_CLOSED : NOT_FINISHED)
  })

const api = { runSinter, runUpdate, ALREADY_RUNNING, NOT_NOW, FINISHED, NOT_FINISHED, NOT_FINISHED_CLOSED, RELOAD }
module.exports = api
export type UpdateRunApi = typeof api
export type { RunGuard }
