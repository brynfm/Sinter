import type { On } from 'claude-code'
import { describe, expect, test } from 'claude-code/testing'
import { broadPytest } from '../hooks/broadtests.ts'

const argv = (line: string) => line.split(' ')

describe('broad direct pytest runs (j566)', () => {
  for (const line of [
    'pytest',
    'pytest -q',
    'python -m pytest tests',
    'python -m pytest tests/ -q -n 4',
    'python3.13 -I -m pytest -q -p no:cacheprovider',
    'uv run pytest skills/a/tests',
    'pytest a.py b.py c.py d.py',
    'pytest tests/*.py',
    'python -mpytest tests',
    'python -Im pytest',
    'coverage run -m pytest tests',
    'uvx pytest',
    'pytest --capture no tests',
    'python -m pytest -n 4 tests -m slow',
  ])
    test(`refused: ${line}`, () => expect(broadPytest(argv(line))).not.toBeNull())
  for (const line of [
    'pytest tests/test_a.py',
    'python -m pytest tests/test_a.py tests/test_b.py tests/test_c.py -q -n 4',
    'pytest tests -k parser',
    'pytest tests/test_a.py::test_one',
    'python -m pytest --collect-only tests',
    'pytest --lf',
    'python -m pytest tests/test_a.py --basetemp temp/x --ignore tests/test_b.py',
    'python run.py -m pytest_like tests',
    'python testing.py run --since HEAD',
    'grep pytest tests',
    'pytest --capture no tests/test_a.py',
    'pytest -r fE --numprocesses 4 tests/test_a.py',
    'pytest -qn 4 tests/test_a.py',
    'pytest -vk parser',
    'pytest -V',
    'pytest --setup-plan tests',
    'pytest $T',
  ])
    test(`allowed: ${line}`, () => expect(broadPytest(argv(line))).toBeNull())
})

const ROOT = !/^file:\/\/\/[A-Za-z]:/.test(import.meta.url) ? '/dev' : 'C:/Dev'
const MAPS: Record<string, string> = {
  [`${ROOT}/Mapped/.claude/tests.json`]: '{"targets": [{"command": ["{python}", "-m", "pytest", "tests"]}]}',
  [`${ROOT}/Cargo/.claude/tests.json`]: '{"targets": [{"command": ["cargo", "test"]}]}',
}
const world = (on: On, cwd: string) => {
  on('fs.read', (_, e) => {
    const path = e.path.replace(/\\/g, '/')
    const key = Object.keys(MAPS).find(name => path.endsWith(name))
    return key === undefined ? { deny: 'ENOENT' } : { value: MAPS[key] as string }
  })
  on('fs.exists', (_, e) => ({ value: e.path.replace(/\\/g, '/').endsWith('/Mapped/inner/.git') }))
  on('fs.stat', () => ({ deny: 'ENOENT' }))
  on('session.cwd', () => ({ value: cwd }))
  on('tool.call', { tool: 'Bash' }, () => ({ deny: 'reached the tool' }))
}
const bash = async (on: On, $: { tool: { call: (e: never) => unknown } }, cwd: string, command: string) => {
  world(on, cwd)
  return ((await $.tool.call({ tool: 'Bash', command } as never)) as { deny?: string }).deny
}

test('a broad run in a mapped project is refused with the runner named', async ($, on) => {
  expect(await bash(on, $, `${ROOT}/Mapped`, 'python -m pytest tests -q')).toContain('testing.py" run --since')
})
test('a subfolder of a mapped project and a cd into it are refused', async ($, on) => {
  expect(await bash(on, $, ROOT, 'cd Mapped/sub && timeout 500 python -m pytest 2>&1 | tail -3')).toContain('test runner')
})
test('a named file in a mapped project runs', async ($, on) => {
  expect(await bash(on, $, `${ROOT}/Mapped`, 'python -m pytest tests/test_a.py -q > out.txt 2>&1')).toBe('reached the tool')
})
test('a project with no map, or a map without pytest, is left alone', async ($, on) => {
  expect(await bash(on, $, `${ROOT}/Cargo`, 'pytest')).toBe('reached the tool')
  expect(((await $.tool.call({ tool: 'Bash', command: `cd ${ROOT}/Plain && pytest` })) as { deny?: string }).deny).toBe('reached the tool')
})

test('what pytest is pointed at decides, not the folder the command runs in', async ($, on) => {
  expect(await bash(on, $, `${ROOT}/Mapped`, `python -m pytest "${ROOT}/Scratch/probe tests"`)).toBe('reached the tool')
  const there = (await $.tool.call({ tool: 'Bash', command: `cd ${ROOT}/Scratch && pytest ${ROOT}/Mapped/tests` })) as { deny?: string }
  expect(there.deny).toContain('test runner')
})
test('a repository with no map inside a mapped one is left alone', async ($, on) => {
  expect(await bash(on, $, `${ROOT}/Mapped/inner`, 'pytest')).toBe('reached the tool')
})
