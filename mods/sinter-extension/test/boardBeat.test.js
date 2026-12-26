// The window's timer while a chat outside Claude coordinates: when it starts the beat, and when never.
const { test } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const { BoardBeat, beatCall, pendingCount, withoutMarks, OLD_MS, AGAIN_MS, READ_AGAIN_MS, LAPSES_MS } = require('../boardBeat.js')

const settle = () => new Promise(resolve => setImmediate(resolve))
const data = harness => `window.__BOARD__ = ${JSON.stringify({ mod: {}, board: { roles: [{ role: 'mods', holder: { harness: 'pi' } },
  { role: 'coordinator', holder: harness && { harness, label: 'x' } }] } })}`

// Fault: a Claude coordinator's window starts a Python every half minute, a page that cannot be written the same, or a press
// made while a beat runs is left lying.
test('the beat runs for an old page of a coordinator outside Claude alone, and for each press', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'], now: 1_000_000_000 })
  let changedAt = Date.now() - OLD_MS, harness = 'codex', end = null, isWritten = true, refusals = 0
  const ran = []
  const beat = new BoardBeat({ folder: () => 'B', changedAt: () => changedAt,
    read: () => { if (refusals-- > 0) throw new Error('EBUSY'); return data(harness) },
    run: folder => { ran.push(folder); if (isWritten) changedAt = Date.now(); return new Promise(resolve => { end = resolve }) } })
  const runs = async (look, more = 0) => {
    const before = ran.length
    void look()
    for (let i = 0; i <= more; i++) { end?.(); await settle() }
    return ran.length - before
  }
  const look = () => beat.look()
  for (const [holder, age, expected] of [['claude', OLD_MS * 9, 0], [null, OLD_MS * 9, 0], ['codex', OLD_MS - 1, 0], ['codex', OLD_MS, 1],
    ['codex', -OLD_MS, 1], ['pi', OLD_MS, 1]]) {
    harness = holder
    changedAt = Date.now() - age
    assert.equal(await runs(look), expected, `${holder} ${age}`)
  }
  isWritten = false
  changedAt = Date.now() - OLD_MS
  assert.deepEqual([await runs(look), await runs(look)], [1, 0], 'the file stayed old')
  t.mock.timers.tick(AGAIN_MS - 1)
  assert.equal(await runs(look), 0)
  t.mock.timers.tick(1)
  assert.deepEqual([await runs(look), await runs(look)], [1, 0])
  changedAt += 1
  assert.equal(await runs(look), 1, 'the file changed')
  isWritten = false
  changedAt = Date.now() - OLD_MS
  assert.deepEqual([await runs(() => beat.pressed('B')), await runs(look)], [1, 1], 'a press whose page was not written')
  isWritten = true
  for (const [times, expected] of [[1, 1], [2, 0]]) {
    refusals = times
    assert.equal(await runs(() => beat.pressed('B')), 0, 'the page is being replaced')
    assert.equal(await runs(() => t.mock.timers.tick(READ_AGAIN_MS)), expected, `refused ${times}`)
  }
  changedAt = Date.now()
  assert.equal(await runs(() => { beat.pressed('B'); beat.pressed('B'); beat.pressed('A') }, 2), 2, 'one at a time, the last press after it')
  assert.equal(ran.at(-1), 'A')
  harness = 'claude'
  assert.equal(await runs(() => beat.pressed('B')), 0)
  harness = 'codex'
  beat.dispose()
  assert.equal(await runs(() => beat.pressed('B')), 0)
  const shop = path.resolve('dev', 'shop'), shown = path.join(shop, '.claude', 'session-roles', 'dashboard')
  for (const [held, more] of [[shown, ['--window']], [shown + path.sep, ['--window']], [null, []], [path.join(shop, 'client', '.claude', 'session-roles', 'dashboard'), []]])
    assert.deepEqual(beatCall(shown, held), { cwd: shop, words: ['beat', '--json', ...more] })
  const now = Date.now(), names = [`${now}-aaaa.json`, `${now - LAPSES_MS}-bbbb.json`, `${now - LAPSES_MS - 1}-cccc.json`, `${now}-dddd.json.1.tmp`]
  assert.equal(pendingCount(names, null, now), 2)
  assert.equal(pendingCount(names, [{ id: `${now}-aaaa` }], now), 1)
  assert.deepEqual(withoutMarks({ PATH: 'p', CLAUDE_CONFIG_DIR: 'c', CODEX_HOME: 'h', claudecode: '1', CODEX_SANDBOX_X: '1', Antigravity_a: '1' }),
    { PATH: 'p', CLAUDE_CONFIG_DIR: 'c', CODEX_HOME: 'h' })
})
