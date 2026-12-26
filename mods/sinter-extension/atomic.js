// Generated from atomic.ts by mods/build/build.mts: edit the .ts and rebuild.
// A board file written whole: a temporary name, then renamed, so no reader takes half of one.
'use strict'

const fs                           = require('node:fs')
const path                             = require('node:path')
const { isOwnFolder }                                        = require('./ownfolder.js')

const REFUSED_RETRY_MS = 200 // a write refused (Python reading the file, on Windows) is tried once more after this

// A lost race between two windows costs one notice raised twice; a half-written note is never read. The temporary
// name ends `.tmp`, never `.json`: no reader of `requests/` takes it. False when it could not be written.
const atomicTemp = (file        )         => `${file}.${process.pid}.tmp`
const writeAtomic = (file        , text        )          => {
  const temp = atomicTemp(file)
  if (!isOwnFolder(path.dirname(file))) return false
  try {
    fs.rmSync(temp, { force: true }) // a stopped write's; 'wx': a link put there since is not followed
    fs.writeFileSync(temp, text, { flag: 'wx' })
    fs.renameSync(temp, file)
    return true
  } catch {
    return false // read-only or gone: a notice is still raised
  }
}
// j427 review m2: writeAtomic tried once more after REFUSED_RETRY_MS; both failed: its temporary file removed.
const writeAtomicRetried = (file        , text        , current               )       => {
  if (writeAtomic(file, text)) return
  setTimeout(() => {
    if (!current()) return // a later claim may own both the destination and the temporary name now
    if (writeAtomic(file, text)) return
    try {
      fs.rmSync(atomicTemp(file), { force: true })
    } catch {
      // Held open: left, as before this retry.
    }
  }, REFUSED_RETRY_MS)
}

const api = { writeAtomic, writeAtomicRetried }
module.exports = api

