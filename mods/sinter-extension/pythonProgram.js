// Generated from pythonProgram.ts by mods/build/build.mts: edit the .ts and rebuild.
// The Python the extension starts: python.exe's full path, taken from PATH.
'use strict'

const fs                           = require('node:fs')
const path                             = require('node:path')



const ABSOLUTE = /^(?:[a-zA-Z]:[\\/]|[\\/]{2}[^\\/])/ // a drive's or a share's; `\folder` and `C:folder` hang on the current one
const NOT_FOUND = 'Python was not found on PATH.'

// lstat: the Microsoft Store's python.exe is a link that stat may not follow, yet it starts.
const isThere = (file        )          => {
  try {
    return !fs.lstatSync(file).isDirectory()
  } catch {
    return false
  }
}

// One spelling for a folder reached through a link or a mapped drive; one that cannot be read keeps its own.
const realFolder = (folder        )         => {
  try {
    return fs.realpathSync.native(folder)
  } catch {
    return folder
  }
}

const isInside = (outer        , inner        )          => {
  const relative = path.win32.relative(outer.toLowerCase(), inner.toLowerCase())
  return relative === '' || (relative !== '..' && !relative.startsWith('..\\') && !path.win32.isAbsolute(relative))
}

// Windows: the first python.exe in PATH's absolute folders, open project folders left out; throws when there is none. A
// whole drive or a folder holding the home folder is not a project: Python is often installed below it. Elsewhere: python3.
const pythonProgram = (env     , platform        , home        , openFolders          ,
  exists                            = isThere, real                             = realFolder)         => {
  if (platform !== 'win32') return 'python3'
  const projects = openFolders.flatMap(folder => [folder, real(folder)])
    .filter(folder => path.win32.relative(path.win32.parse(folder).root, folder) !== '' && !isInside(folder, home) &&
      !isInside(folder, real(home)))
  const isOpen = (folder        )          => projects.some(project => isInside(project, folder))
  const name = Object.keys(env).find(key => key.toUpperCase() === 'PATH')
  for (const entry of ((name && env[name]) || '').split(';')) {
    const folder = entry.trim().replace(/^"(.*)"$/, '$1')
    if (!ABSOLUTE.test(folder)) continue
    const file = path.win32.join(folder, 'python.exe')
    if (!isOpen(folder) && exists(file) && !isOpen(real(folder))) return file
  }
  throw new Error(NOT_FOUND)
}

const api = { pythonProgram }

module.exports = api
