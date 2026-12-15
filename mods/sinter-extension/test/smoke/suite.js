// Runs inside VS Code's extension host (launch.test.js starts it): activation, registrations, commands.
// Then runs each command the launcher asks for, which reads the pages from outside: a command that fails inside
// the extension still resolves here. Ends by itself at HOLD_MS, should the launcher die.
'use strict'
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vscode = require('vscode')

const HOLD_MS = 180_000

const pause = ms => new Promise(resolve => setTimeout(resolve, ms))

exports.run = async () => {
  const flags = process.env.SINTER_SMOKE_FLAGS
  try {
    const extension = vscode.extensions.getExtension('sinter.sinter')
    assert.ok(extension, 'sinter.sinter is not loaded')
    await extension.activate()
    const registered = new Set(await vscode.commands.getCommands(true))
    const { contributes } = extension.packageJSON
    const views = Object.values(contributes.views).flat()
    const missing = [...contributes.commands.map(c => c.command), ...views.map(v => v.id + '.focus')]
      .filter(id => !registered.has(id))
    assert.deepEqual(missing, [], 'not registered')
    // j528: VS Code's own commands the Move and Reset commands run.
    const moves = ['workbench.action.moveFocusedView', 'claudeBoard.view.resetViewLocation', 'sinter.sessions.resetViewLocation']
    assert.deepEqual(moves.filter(id => !registered.has(id)), [], 'VS Code commands missing')
    await vscode.commands.executeCommand('sinter.sessions.focus')
    await vscode.commands.executeCommand('claudeBoard.view.focus')
    fs.writeFileSync(path.join(flags, 'ready'), '')
  } catch (error) {
    fs.writeFileSync(path.join(flags, 'failed'), String(error.stack || error))
    throw error
  }
  const request = path.join(flags, 'run')
  const stop = Date.now() + HOLD_MS
  while (!fs.existsSync(path.join(flags, 'done'))) {
    assert.ok(Date.now() < stop && fs.existsSync(flags), 'the launcher is gone')
    if (fs.existsSync(request)) {
      const id = fs.readFileSync(request, 'utf8')
      fs.rmSync(request)
      await vscode.commands.executeCommand(id)
    }
    await pause(100)
  }
}
