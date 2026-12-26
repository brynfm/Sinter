// Claude Code's extension archives a chat left quiet for some days, a paused role's too: it knows no roles. One question,
// answered once for all windows, offers to turn that off. The user's setting is written only on the press.
'use strict'

import type * as vs from 'vscode'

const SECTION = 'claudeCode'
const SETTING = 'archiveInactiveSessions' // days; 0: never
const NEVER = 0
const ANSWERED_KEY = 'sinter.archiveAnswered' // globalState, shared by every window
const KEEP = 'Never archive'
const LEAVE = 'Leave it'
const WHERE = `search for ${SECTION}.${SETTING} in VS Code's Settings`
const DONE = `Done: Claude Code no longer archives quiet chats. To change it back, ${WHERE}.`
const FAILED = `Could not change the setting. To do it yourself, ${WHERE} and choose Never.`

type ArchiveHost = Pick<typeof vs, 'window' | 'workspace' | 'ConfigurationTarget'>

const questionText = (days: number): string =>
  `Claude Code archives a chat after ${days} quiet ${days === 1 ? 'day' : 'days'}, also a role that is only paused. ` +
  'Keep them all in the list? Never archive turns this off in Claude Code, for all your projects.'

// The default days while they apply; null: the user or a policy chose a value, or there is no such setting.
const defaultDays = (host: ArchiveHost): number | null => {
  const config = host.workspace.getConfiguration(SECTION)
  const found = config.inspect<unknown>(SETTING)
  const days = found?.defaultValue
  if (!found || typeof days !== 'number' || !(days > NEVER)) return null
  const chosen = [found.globalValue, found.workspaceValue, found.workspaceFolderValue].some(value => value !== undefined)
  return chosen || config.get(SETTING) !== days ? null : days // inspect() shows no policy's value; get() returns it
}

const archiveQuestion = (host: ArchiveHost, state: Pick<vs.Memento, 'get' | 'update'>, hasBoard: () => boolean): { look(): void } => {
  let asked = false // closed without an answer: the next window start asks again, not this one

  const answer = async (choice: string | undefined): Promise<void> => {
    if ((choice !== KEEP && choice !== LEAVE) || state.get(ANSWERED_KEY)) return // another window's copy was answered
    if (choice === KEEP) {
      try {
        await host.workspace.getConfiguration(SECTION).update(SETTING, NEVER, host.ConfigurationTarget.Global)
      } catch {
        void host.window.showWarningMessage(FAILED)
        return // still to be settled: asked again at the next window start
      }
      void host.window.showInformationMessage(DONE)
    }
    await state.update(ANSWERED_KEY, true)
  }

  return {
    look: () => {
      if (asked || !host.window.state.focused || state.get(ANSWERED_KEY) || !hasBoard()) return
      const days = defaultDays(host)
      if (days === null) return
      asked = true
      void Promise.resolve(host.window.showInformationMessage(questionText(days), KEEP, LEAVE)).then(answer).catch(() => {})
    },
  }
}

const api = { archiveQuestion, KEEP, LEAVE }
module.exports = api
export type ArchiveSettingApi = typeof api
