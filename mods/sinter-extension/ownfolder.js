// Generated from ownfolder.ts by mods/build/build.mts: edit the .ts and rebuild.
// Sinter's folders below a project's session-roles are its own, never links; session-roles itself may link to another
// place in the project.
'use strict'

const fs                           = require('node:fs')
const path                             = require('node:path')

const ROLES = /[\\/]\.claude[\\/]session-roles(?=[\\/]|$)/gi

const isMissing = (error         )          =>
  Boolean(error && typeof error === 'object' && 'code' in error && error.code === 'ENOENT')

const staysInProject = (roles        )          => {
  const above = path.dirname(roles)
  for (const part of [above, roles]) {
    try {
      if (!fs.lstatSync(part).isSymbolicLink()) continue
    } catch (error) {
      return isMissing(error)
    }
    try {
      const way = path.relative(fs.realpathSync(path.dirname(above)), fs.realpathSync(part))
      if (way === '' || way.split(path.sep)[0] === '..' || path.isAbsolute(way)) return false
    } catch {
      return false
    }
  }
  return true
}

// True too for a folder that lies elsewhere, or is not there yet.
const isOwnFolder = (folder        )          => {
  const last = [...folder.matchAll(ROLES)].pop()
  if (!last) return true
  let part = folder.slice(0, last.index + last[0].length)
  if (!staysInProject(part)) return false
  for (const name of folder.slice(part.length).split(/[\\/]/).filter(Boolean)) {
    part = path.join(part, name)
    try {
      if (fs.lstatSync(part).isSymbolicLink()) return false
    } catch (error) {
      if (!isMissing(error)) return false
    }
  }
  return true
}

const api = { isOwnFolder }
module.exports = api

