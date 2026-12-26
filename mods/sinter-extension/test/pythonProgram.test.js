// The fault caught: Python not started by its full path from PATH.
const { test } = require('node:test')
const assert = require('node:assert/strict')
const childProcess = require('node:child_process')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { pythonProgram } = require('../pythonProgram.js')

const HOME = 'C:\\Users\\ann'
const PROJECT = 'C:\\Users\\ann\\code\\acme'
const PYTHON = 'C:\\Users\\ann\\Programs\\Python313'
const EVERYWHERE = () => true
const LINKS = { 'X:\\': PROJECT, 'C:\\link': PROJECT } // a mapped drive, a junction
const real = folder => LINKS[folder] || folder

test("the full path comes from PATH's absolute folders, open project folders left out", () => {
  const found = (PATH, folders = [PROJECT]) => pythonProgram({ Path: PATH }, 'win32', HOME, folders, EVERYWHERE, real)
  for (const skipped of ['', '.', 'bin', 'C:bin', '\\code\\acme', PROJECT, `${PROJECT}\\.venv\\Scripts`, `"${PROJECT}"`,
    'c:/users/ANN/code/acme', `${PYTHON}\\..\\..\\code\\acme`, 'X:\\', 'C:\\link'])
    assert.equal(found(`${skipped};${PYTHON}`), `${PYTHON}\\python.exe`, skipped)
  for (const opened of ['X:\\', 'C:\\link']) assert.equal(found(`${PROJECT};${PYTHON}`, [opened]), `${PYTHON}\\python.exe`, opened)
  assert.equal(found(`${PROJECT}-tools`), `${PROJECT}-tools\\python.exe`) // a sibling sharing the prefix is outside
  assert.throws(() => found(PROJECT), /Python was not found on PATH/)
  assert.throws(() => pythonProgram({}, 'win32', HOME, []), /Python was not found on PATH/)
  for (const wide of ['C:\\', HOME]) assert.equal(found(PYTHON, [wide]), `${PYTHON}\\python.exe`, wide) // no project
  assert.equal(found('D:\\Py', ['D:\\']), 'D:\\Py\\python.exe')
  assert.equal(pythonProgram({ PATH: '/usr/bin' }, 'linux', '/home/ann', ['/home/ann/acme']), 'python3')
})

test('the installed Python starts by its full path, whatever the working folder holds', { skip: process.platform !== 'win32' }, () => {
  const project = fs.mkdtempSync(path.join(os.tmpdir(), 'python-path-'))
  const SEARCH = 'NoDefaultCurrentDirectoryInExePath' // read from the starting process, not the child's env
  const kept = process.env[SEARCH]
  try {
    fs.copyFileSync(path.join(process.env.SystemRoot, 'System32', 'whoami.exe'), path.join(project, 'python.exe'))
    delete process.env[SEARCH]
    const python = pythonProgram({ PATH: `${project};${process.env.PATH}` }, 'win32', os.homedir(), [project])
    assert.equal(childProcess.execFileSync(python, ['-c', 'print("installed")'], { cwd: project, encoding: 'utf8' }).trim(), 'installed')
  } finally {
    if (kept !== undefined) process.env[SEARCH] = kept
    fs.rmSync(project, { recursive: true, force: true })
  }
})
