// What every shell or program terminal of the extension is made with.
'use strict'

type Env = Record<string, string | null | undefined>

// Windows: cmd takes a program typed by its bare name from the current folder before PATH, and that folder is the project's,
// where any chat can write a `python.bat`. This variable stops it, for what the terminal starts too: `.\python.bat` still runs.
const NO_FOLDER_PROGRAMS = { NoDefaultCurrentDirectoryInExePath: '1' }

const withoutFolderPrograms = <Options extends { name?: string; env?: Env }>(options: Options): Options & { env: Env } =>
  ({ ...options, env: { ...options.env, ...NO_FOLDER_PROGRAMS } })

const api = { withoutFolderPrograms }
export type TerminalEnvApi = typeof api
module.exports = api
