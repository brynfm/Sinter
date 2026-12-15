import type { On } from 'claude-code'
import { describe, expect, test } from 'claude-code/testing'

const ROOT = !/^file:\/\/\/[A-Za-z]:/.test(import.meta.url) ? '/dev' : 'C:/Dev'
const MAPPED = `${ROOT}/Mapped`
const MAPS: Record<string, string> = {
  [`${MAPPED}/.claude/tests.json`]: '{"targets": [{"command": ["{python}", "-m", "pytest", "tests"]}]}',
  [`${ROOT}/Cargo/.claude/tests.json`]: '{"targets": [{"command": ["cargo", "test"]}]}',
}
const FOLDERS = ['/Mapped', '/Mapped/tests', '/Mapped/sub', '/Mapped/temp', '/Scratch/probe'].map(name => ROOT + name)
const slashed = (path: string) => path.replace(/\\/g, '/')

const world = (on: On, cwd: string) => {
  on('fs.read', (_, e) => {
    const key = Object.keys(MAPS).find(name => slashed(e.path).endsWith(name))
    return key === undefined ? { deny: 'ENOENT' } : { value: MAPS[key] as string }
  })
  on('fs.exists', (_, e) => ({ value: slashed(e.path).endsWith('/Mapped/inner/.git') }))
  on('fs.stat', (_, e) =>
    FOLDERS.some(name => slashed(e.path).endsWith(name)) ? { value: { kind: 'dir' } as never } : { deny: 'ENOENT' })
  on('session.cwd', () => ({ value: cwd }))
  on('tool.call', { tool: 'Bash' }, () => ({ deny: 'reached the tool' }))
}
type Call = { tool: { call: (e: never) => unknown } }
const bash = async (on: On, $: Call, command: string, cwd = MAPPED) => {
  world(on, cwd)
  return ((await $.tool.call({ tool: 'Bash', command } as never)) as { deny?: string }).deny
}

const REFUSED = [
  'pytest',
  'pytest -q',
  'python -m pytest tests',
  'python -m pytest tests/ -q -n 4',
  'python3.13 -I -m pytest -q -p no:cacheprovider',
  'uv run pytest tests',
  'uvx pytest',
  'coverage run -m pytest tests',
  'python -mpytest tests',
  'python -Im pytest',
  'pytest a.py b.py c.py d.py',
  'pytest tests/*.py',
  'pytest tests/test_{a,b,c,d,e}.py',
  'python -m pytest -n 4 tests -m slow',
  'pytest --capture no tests',
  'python -m pytest tests -q --basetemp="$T/bt"',
  'cd sub && timeout 500 python -m pytest 2>&1 | tail -3',
  `pytest ${MAPPED}/tests`,
  'pytest sub/../tests',
]
const ALLOWED = [
  'pytest tests/test_a.py',
  'python -m pytest tests/test_a.py tests/test_b.py tests/test_c.py -q -n 4',
  'python -m pytest tests/test_a.py -q > out.txt 2>&1',
  'pytest tests -k parser',
  'pytest -vk parser',
  'pytest tests/test_a.py::test_one',
  'python -m pytest --collect-only tests',
  'pytest -V',
  'pytest --setup-plan tests',
  'pytest --lf',
  'pytest $T',
  'pytest -nauto tests/test_a.py',
  'python -m pytest -Werror tests/test_a.py',
  'pytest -mintegration tests/test_a.py',
  'pytest -r fE --numprocesses 4 --capture no tests/test_a.py',
  'pytest tests/test_a.py --junit-xml out.xml --count 20 --timeout-method thread --reruns 2 --html report.html',
  'pytest tests/test_a.py --show-capture no --durations-min 1.0 --asyncio-mode auto',
  'python -m pytest tests/test_a.py --basetemp temp --ignore tests',
  'python -m pytest ~/probe -q',
  'python -m pytest ../Scratch/probe -q',
  `python -m pytest ${ROOT}/Scratch/probe/test_*.py -q`,
  `python -m pytest "${ROOT}/Scratch/probe"`,
  'python run.py -m pytest_like tests',
  'python testing.py run --since HEAD',
  'grep pytest tests',
]

describe('broad direct pytest runs in a mapped project (j566)', () => {
  for (const line of REFUSED)
    test(`refused: ${line}`, async ($, on) => expect(await bash(on, $, line)).toContain('testing.py" run --since'))
  for (const line of ALLOWED)
    test(`allowed: ${line}`, async ($, on) => expect(await bash(on, $, line)).toBe('reached the tool'))
})

test('what pytest is pointed at decides, not the folder the command runs in', async ($, on) => {
  expect(await bash(on, $, `pytest ${MAPPED}/tests`, `${ROOT}/Scratch`)).toContain('test runner')
})
test('a project with no map, a map without pytest, or a repository of its own inside one is left alone', async ($, on) => {
  expect(await bash(on, $, 'pytest', `${ROOT}/Cargo`)).toBe('reached the tool')
  for (const command of [`cd ${ROOT}/Plain && pytest`, `cd ${MAPPED}/inner && pytest`])
    expect(((await $.tool.call({ tool: 'Bash', command })) as { deny?: string }).deny).toBe('reached the tool')
})
