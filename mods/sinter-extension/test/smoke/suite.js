// Runs inside VS Code's extension host (launch.test.js starts it): activation, registrations, commands.
// Then holds the window open while the launcher reads the board page from outside.
'use strict'
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vscode = require('vscode')

const RUN_COMMANDS = ['sinter.workspace.refresh', 'sinter.workspace.studio', 'sinter.workspace.machine',
  'sinter.workspace.connections']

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
    for (const id of RUN_COMMANDS) await vscode.commands.executeCommand(id)
    await vscode.commands.executeCommand('sinter.sessions.focus')
    await vscode.commands.executeCommand('claudeBoard.view.focus')
    fs.writeFileSync(path.join(flags, 'ready'), '')
  } catch (error) {
    fs.writeFileSync(path.join(flags, 'failed'), String(error.stack || error))
    throw error
  }
  while (!fs.existsSync(path.join(flags, 'done'))) await new Promise(resolve => setTimeout(resolve, 100))
}
