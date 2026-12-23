// Generated from updateRun.ts by mods/build/build.mts: edit the .ts and rebuild.
// A sinter.py run the person confirmed (Update Sinter, a level change): an extension Pseudoterminal that spawns python
// with argv (no shell, no command line), streams its output, stays open after the exit and owns the exit code. A
// shellPath terminal can close on its exit and take the output with it; this one stays until the person closes it.
'use strict'



const childProcess                                      = require('node:child_process') // through the module: a test's stand-in is seen
const { StringDecoder }                                       = require('node:string_decoder')

const UPDATE            = { terminal: 'Sinter update', subject: 'Sinter update', args: ['update', '--apply'] }
const RELOAD = 'Reload Window'
// Neutral on 0: update --apply exits 0 also when nothing moved (update_move.py).
const FINISHED = 'Sinter update finished. Reload this window to use it; in Claude Code sessions run /reload-plugins.'
const NOT_FINISHED = 'Sinter update did not finish: the Sinter update terminal says why and how to undo.'
const NOT_FINISHED_CLOSED = 'Sinter update did not finish. Undo: python sinter.py rollback --apply.' // its terminal is gone





// `args`: after the script. `subject`: what the terminal's last line says ended.

// One run at a time in this window, update and level change alike: both hold this object.

// Every confirm's first button: VS Code makes the first one the default, so an Enter typed as it appears runs nothing.
const NOT_NOW = 'Not now'
const ALREADY_RUNNING = 'A Sinter update or level change is already running: see its terminal.'

const terminalText = (text        )         => text.replace(/\r?\n/g, '\r\n') // a terminal needs CR LF

// Opens the terminal; the run starts in the clone when VS Code opens it. `ended` runs once, at the exit or a failed
// start (code null). `closed`: the person closed the terminal first; the run goes on, as it does when the
// window closes (then with nobody left to say how it ended).
const runSinter = (host                         , python        , script        , clone        , run           ,
  ended                                                )              => {
  let listeners                                = []
  const write = (text        )       => { for (const listener of listeners) listener(terminalText(text)) }
  let closed = false
  let done = false
  const finish = (code               , problem        )       => {
    if (done) return
    done = true
    write(`${problem}\n${run.subject} ended (exit code ${code === null ? 'none' : code}). You can close this terminal.\n`)
    ended(code, closed)
  }
  const start = ()       => {
    try {
      // stdin closed: nothing in the run can wait on input this terminal never sends. UTF-8 both streams: sinter.py
      // reconfigures stdout only, and Windows pipes stderr in the ANSI code page (the decoders read UTF-8).
      // Detached: Windows ends an attached child with its window, half way through writing the install.
      const child = childProcess.spawn(python, [script, ...run.args], { cwd: clone, windowsHide: true, detached: true,
        stdio: ['ignore', 'pipe', 'pipe'], env: { ...process.env, PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8' } })
      for (const stream of [child.stdout, child.stderr]) {
        const decoder = new StringDecoder('utf8') // a character split across two chunks stays whole
        stream?.on('data', (chunk        ) => write(decoder.write(chunk)))
      }
      child.on('error', error => finish(null, `Could not start ${python}: ${error.message}`))
      child.on('close', code => finish(code, ''))
    } catch (error) {
      finish(null, `Could not start ${python}: ${error instanceof Error ? error.message : String(error)}`)
    }
  }
  const pty                    = {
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
const runUpdate = (host         , python        , script        , clone        , ended            )              =>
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


