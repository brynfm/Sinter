// Sinter's files below a project's session-roles go only into folders of its own, and never through a file already
// there. A project can bring a link along, and a chat in a sandbox can make one: this mod, outside it, would then write
// elsewhere. session-roles itself may link to another place in the project (setup --state-dir).
import type { EngineInterface } from 'claude-code'

const ROLES = '/.claude/session-roles/'
const RENAME_RETRY_MS = 200 // Windows refuses it while another program reads the file

// Null: not there. A look that fails for any other reason throws: what is there is not known.
export async function lookAt($: EngineInterface, path: string) {
  try {
    return await $.fs.stat(path)
  } catch (error) {
    if (/ENOENT|no such/i.test(String(error)) || !(await $.fs.exists(path))) return null
    throw new Error(`${path} cannot be looked at, so nothing is written there`)
  }
}

// No folder there yet: the write makes it. A declaration: the engine follows `$` past an import into nothing else.
async function isLink($: EngineInterface, folder: string) {
  return (await lookAt($, folder))?.isLink ?? false
}

async function refuseOutside($: EngineInterface, folder: string, project: string) {
  if (!(await isLink($, folder))) return
  const real = (await $.fs.stat(folder, { resolve: true })).realPath?.replaceAll('\\', '/') // none: it leads nowhere
  const top = (await $.fs.stat(project, { resolve: true })).realPath?.replaceAll('\\', '/').replace(/\/$/, '')
  if (real === undefined || top === undefined || !real.startsWith(`${top}/`)) throw new Error(`${folder} is a link that leaves the project: remove the link`)
}

// Throws when a folder on the way to `path`, a file below session-roles, is a link that may lead elsewhere.
export async function refuseLinks($: EngineInterface, path: string) {
  const start = path.replaceAll('\\', '/').lastIndexOf(ROLES)
  if (start < 0) return
  const project = path.slice(0, start)
  let folder = path.slice(0, start + ROLES.length - 1)
  for (const top of [`${project}/.claude`, folder]) await refuseOutside($, top, project)
  for (const name of path.slice(start + ROLES.length).split(/[\\/]/).slice(0, -1)) {
    folder = `${folder}/${name}`
    if (await isLink($, folder)) throw new Error(`${folder} is a link: Sinter writes only into a folder of its own there; remove the link`)
  }
}

export async function writeOwn($: EngineInterface, path: string, text: string) {
  await refuseLinks($, path)
  const temp = `${path}.${Math.random().toString(36).slice(2)}.tmp`
  try {
    if (!(await $.fs.write(temp, text, { ifVersion: 0 })).isSet) throw new Error(`${temp} is there already`)
    await $.fs.rename(temp, path).catch(async () => {
      await $.clock.sleep(RENAME_RETRY_MS)
      await $.fs.rename(temp, path)
    })
  } catch (error) {
    await $.fs.remove(temp).catch(() => {})
    throw error
  }
}
