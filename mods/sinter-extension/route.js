// Generated from route.ts by mods/build/build.mts: edit the .ts and rebuild.
// Claude Code in this window: its session tabs, a session's id, and whether its open command (the route every board
// open takes) still exists in the installed version.
'use strict'




const vscode                          = require('vscode')
const { openGoneWarning, contributesCommand }           = require('./board.js')

const SESSION_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const CLAUDE_PANEL = /claudeVSCodePanel$/ // Claude Code's session tabs (VS Code reports `mainThreadWebview-<type>`)
const OPEN_COMMAND = 'claude-vscode.editor.open' // Claude Code's undocumented open route (j347 route A)
const CLAUDE_CODE = 'anthropic.claude-code'

// j347 D3: whether Claude Code still has the open command, per version. getCommands (registered commands) asked once
// Claude Code runs (it starts onStartupFinished); until that answer lands, its package.json's contributed commands say
// (sessions_routes reads the same). No Claude Code = has it (today's behaviour). Synchronous: reopen opens right after state.
class OpenRoute {


                                // the version whose list is being read
                              // versions this window warned of
  constructor() {
    this.version = null
    this.available = null
    this.asking = null
    this.warned = new Set()
  }

  installed()                                    {
    return vscode.extensions.getExtension(CLAUDE_CODE)
  }

  current()                {
    const found = this.installed()
    const version = found && found.packageJSON && found.packageJSON.version
    return typeof version === 'string' ? version : null
  }

  refresh()       {
    const version = this.current()
    if (version !== this.version) {
      this.version = version
      this.available = null
    }
    const found = this.installed()
    if (!version || !found || !found.isActive || this.available !== null || this.asking === version) return
    this.asking = version
    void Promise.resolve(vscode.commands.getCommands(true)).then(list => {
      if (this.asking === version) this.asking = null
      if (this.version !== version) return
      this.available = list.includes(OPEN_COMMAND)
      if (!this.available) this.warn(version)
    }, () => {
      if (this.asking === version) this.asking = null
    })
  }

  warn(version        )       {
    if (this.warned.has(version)) return
    this.warned.add(version)
    void vscode.window.showWarningMessage(openGoneWarning(version))
  }

  ok()          {
    this.refresh()
    if (this.available !== null) return this.available
    const found = this.installed()
    if (!found || !this.version || contributesCommand(found.packageJSON, OPEN_COMMAND)) return true
    this.warn(this.version)
    return false
  }
}

// A Claude Code session tab; Claude Code's session tabs in this window.
const isClaudeTab = (tab        )          =>
  tab.input instanceof vscode.TabInputWebview && CLAUDE_PANEL.test(tab.input.viewType)
const claudeTabs = ()           => vscode.window.tabGroups.all.flatMap(group => group.tabs).filter(isClaudeTab)

const api = { SESSION_ID, OPEN_COMMAND, OpenRoute, isClaudeTab, claudeTabs }
module.exports = api

