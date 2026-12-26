'use strict'
const test = require('node:test')
const assert = require('node:assert')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { writeAtomic } = require('../atomic.js')
const { takeReopenLock } = require('../board.js')

// Fault: a linked folder below session-roles takes the side bar's writes and deletes out of the project.
test('nothing is written or deleted through a linked folder', t => {
  const top = fs.mkdtempSync(path.join(os.tmpdir(), 'own-folder-'))
  t.after(() => fs.rmSync(top, { recursive: true, force: true }))
  const board = path.join(top, 'p', '.claude', 'session-roles', 'dashboard')
  const away = path.join(top, 'elsewhere')
  fs.mkdirSync(path.join(away, 'x'), { recursive: true })
  fs.mkdirSync(board, { recursive: true })
  fs.writeFileSync(path.join(away, 'x', '1-2.lock'), '')
  fs.symlinkSync(away, path.join(board, 'requests'), 'junction')
  fs.symlinkSync(away, path.join(board, 'reopening'), 'junction')
  assert.equal(writeAtomic(path.join(board, 'requests', 'a.json'), '{}'), false)
  assert.equal(takeReopenLock(fs, board, 'x', Date.now(), 7), 'taken')
  assert.deepEqual(fs.readdirSync(away), ['x'])
  assert.deepEqual(fs.readdirSync(path.join(away, 'x')), ['1-2.lock'])
  assert.equal(writeAtomic(path.join(board, 'a.json'), '{}'), true)
})

// Fault: a project comes with its whole state folder linked to a folder of the user's; inside the project it may be.
test('the state folder may link inside the project, never out of it', t => {
  const top = fs.mkdtempSync(path.join(os.tmpdir(), 'own-folder-'))
  t.after(() => fs.rmSync(top, { recursive: true, force: true }))
  const away = path.join(top, 'elsewhere')
  fs.mkdirSync(away)
  for (const [name, target, taken] of [['p', away, false], ['q', path.join(top, 'q', '.sinter'), true]]) {
    const roles = path.join(top, name, '.claude', 'session-roles')
    fs.mkdirSync(path.dirname(roles), { recursive: true })
    fs.mkdirSync(target, { recursive: true })
    fs.symlinkSync(target, roles, 'junction')
    assert.equal(writeAtomic(path.join(roles, 'a.json'), '{}'), taken)
  }
  assert.deepEqual(fs.readdirSync(away), [])
})
