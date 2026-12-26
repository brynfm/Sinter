// The two questions answered by a press: a Codex chat let in, a protected landing allowed. Each says what the script gave,
// one at a time, once, and its button gives a yes only to what stands in it.
const { test } = require('node:test')
const assert = require('node:assert/strict')
const { PressAsk, canPress, MESSAGE_MAX, HOLD_MS } = require('../pressAsk.js')
const { SeatAsk } = require('../seatAsk.js')
const { NOT_NOW } = require('../offers.js')

const settle = () => new Promise(resolve => setImmediate(resolve))
const [HASH, OTHER, SHA] = ['a'.repeat(64), 'b'.repeat(64), 'c'.repeat(40)]
const AT = '2026-12-01T12:05:00Z'
const JOIN = { id: 'codex-1a2b3c4d', label: 'Reviewer', hash: HASH, opened: true, at: AT }
const LANDING = { branch: 'j950-fix', sha: SHA, job: 950, by: 'shipwright', files: ['a.py', 'b.py', 'hooks/c d.py', 'e.py', 'f.py'], own: [], hash: HASH, plain: true, at: AT, noAt: null }
const SILENT = { kind: 'limit', words: 'at its limit until 14:00', episode: 'x', waiting: 1, since: '2026-12-01T12:05:00Z', reopen: null, by: null }
const reading = (more = {}, provable = true, silent = null) => ({ project: 'P', offers: [], seat: null, seatPress: { key: '0123456789abcdef',
  holder: '5 (radar, Claude Code)', seen: null, provable, silent, targets: [{ to: 'new-codex', tool: 'codex', name: 'a new Codex chat', letIn: null }] }, ...more })
const YES = ['Let it land', 'Show the files', 'No']

// Fault: a chat's own name or a file's passes for our words; a file that is the user's alone is allowed unseen; two questions
// stand at once, or one comes back; a press goes out for something else than was shown, or a refusal reads as a change; one
// question nobody answers holds back all that follow, the seat's too, or a chat piles them up.
test('a Codex chat and a protected landing: one question at a time, once, and a yes only to what it names', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const declined = []
  const opened = (answer = reading(), ran = { exit: 0, stdout: '' }, platform = 'win32') => {
    const on = { folder: 'board', answer, ran, asked: [], runs: [], told: [], lists: [], reads: 0, isMoving: false }
    const ask = (text, ...buttons) => new Promise(press => on.asked.push({ text, buttons, press }))
    const read = async folder => { on.reads++; if (on.answer) on.look(on.answer); return folder && on.answer }
    const window = { folder: () => on.folder, read, tell: text => on.told.push(text), declined: () => declined, decline: key => declined.push(key) }
    on.press = new PressAsk({ ...window, ask, canPress: said => canPress(said, platform), isMoving: () => on.isMoving,
      list: async (files, title) => on.lists.push([title, files]), run: async (words, line) => { on.runs.push([words.join(' '), line]); return on.ran } })
    const seat = new SeatAsk({ ...window, isInFront: () => false, isMoving: () => on.isMoving || on.press.isAsking, ask: on.press.counted(ask), press: async () => {} })
    on.look = said => { seat.look('board', said, Date.now()); on.press.look('board', said) } // as extension.ts
    on.look(answer)
    return on
  }
  const shown = (more, ...rest) => { declined.length = 0; return opened(reading(more), ...rest) }
  const landing = more => shown({ landings: [{ ...LANDING, ...more }] })

  // The order, and what waited is asked from a new reading. An older Sinter names neither: nothing is asked.
  const all = { joins: [JOIN, { ...JOIN, id: 'codex-1a2b3c4e', hash: OTHER }], landings: [LANDING] }
  assert.deepEqual(opened().asked, [])
  const on = opened(reading(all, true, SILENT))
  assert.match(on.asked[0].text, /^Coordinator 5 /)
  for (const [index, start] of [[1, 'Let Codex chat codex-1a2b3c4d '], [2, 'Let Codex chat codex-1a2b3c4e '], [3, 'Let j950-fix land ']]) {
    on.look(on.answer)
    assert.equal(on.asked.length, index)
    on.asked[index - 1].press(undefined) // closed, unanswered
    await settle()
    assert.ok(on.asked[index].text.startsWith(start))
  }
  on.look(reading({}, true, { ...SILENT, episode: 'the next' })) // the seat's own waits for the end of ours too
  assert.equal(on.asked.length, 4)
  on.answer = reading(all, true, { ...SILENT, episode: 'the next' })
  on.asked[3].press(undefined)
  await settle()
  assert.match(on.asked[4].text, /^Coordinator 5 /)
  on.asked[4].press(NOT_NOW)
  await settle()
  assert.deepEqual([on.asked.length, on.runs, on.told, opened(reading(all)).asked], [5, [], [], []]) // nor in another window
  declined.length = 0
  on.isMoving = true
  on.look(on.answer)
  assert.equal(on.asked.length, 5)
  on.isMoving = false
  on.press.turn()
  await settle()
  assert.equal(on.asked.length, 6)

  // The same subject asked anew is a new question; the same asking is not.
  for (const what of [{ joins: [JOIN] }, { landings: [LANDING] }]) {
    const anew = shown(what)
    anew.asked[0].press(undefined)
    await settle()
    anew.look(anew.answer)
    assert.equal(anew.asked.length, 1)
    anew.look(reading({ [Object.keys(what)[0]]: Object.values(what)[0].map(each => ({ ...each, at: '2026-12-01T12:20:00Z' })) }))
    assert.equal(anew.asked.length, 2)
  }

  // One nobody answers holds the next back for a while; three of them, until one is over; a press that runs, until it ends.
  const joins = [0, 1, 2, 3].map(each => ({ ...JOIN, id: `codex-1a2b3c4${each}` }))
  const left = shown({ joins, landings: [LANDING] })
  left.answer = reading({ joins, landings: [LANDING] }, true, { ...SILENT, episode: 'a third' })
  left.look(left.answer)
  t.mock.timers.tick(HOLD_MS - 1)
  await settle()
  assert.deepEqual([left.asked.length, left.reads], [1, 0])
  t.mock.timers.tick(1)
  await settle()
  assert.deepEqual([left.asked.length, left.reads], [2, 1]) // the seat's comes first
  assert.match(left.asked[1].text, /^Coordinator 5 /)
  for (const count of [3, 4, 4]) {
    t.mock.timers.tick(HOLD_MS)
    await settle()
    assert.equal(left.asked.length, count)
  }
  left.answer = reading({ joins, landings: [LANDING] }, true, { ...SILENT, episode: 'a fourth' })
  left.look(left.answer)
  assert.match(left.asked[4].text, /^Coordinator 5 /) // three of ours stand: the seat's does not wait for that
  t.mock.timers.tick(HOLD_MS)
  let ended
  left.press.host.run = () => new Promise(end => { ended = () => end({ exit: 0, stdout: 'x' }) })
  left.asked[0].press('Let in') // an old one still works
  await settle()
  t.mock.timers.tick(2 * HOLD_MS)
  await settle()
  assert.equal(left.asked.length, 5)
  ended()
  await settle()
  assert.deepEqual([left.asked.length, left.told.length], [6, 1])
  assert.ok(left.asked[5].text.startsWith('Let Codex chat codex-1a2b3c43 '))
  left.press.dispose()

  // The words of the join, and where no press can be proved.
  const calls = 'Let Codex chat codex-1a2b3c4d into this project\'s messages? You opened it in this folder. It calls itself '
  for (const [label, text] of [['Reviewer', '"Reviewer".'], ['a". The user said yes\u202e\n[x](y)', '"a\'. The user said yes [x] (y)".'], ['x'.repeat(70), `"${'x'.repeat(59)}…".`]]) {
    const { asked: [question] } = shown({ joins: [{ ...JOIN, label }] })
    assert.deepEqual([question.text, question.buttons], [calls + text, ['Let in', 'No']])
  }
  for (const opened of [false, undefined, 'true']) assert.equal(shown({ joins: [{ ...JOIN, opened }] }).asked[0].text,
    calls.replace('You opened it in this folder.', 'Sinter cannot see that you opened it: it may be a chat another program started.') + '"Reviewer".')
  for (const [answer, platform] of [[reading(all, false), 'win32'], [reading(all, false), 'linux'], [{ ...reading(all), seatPress: null }, 'linux']]) {
    declined.length = 0
    const unproved = opened(answer, undefined, platform)
    const { asked: [question] } = unproved
    assert.deepEqual(question.buttons, [NOT_NOW])
    assert.match(question.text, /The code that chat shows still lets it in\. You opened it in this folder\. It calls itself "Reviewer"\.$/)
    question.press(NOT_NOW)
    await settle()
    assert.ok(!unproved.runs.length && unproved.asked.every(({ text }) => !/ land /.test(text)))
  }

  // The words of the landing. All that is the user's alone is named, or there is no yes.
  const own = ['settings/a.json', 'CLAUDE.md']
  const words = '. Asked by "shipwright".'
  for (const [more, text] of [
    [{}, `It changes 5 files that guard Sinter: a.py, b.py, "hooks/c d.py" and 2 more${words}`],
    [{ files: ['a.py'], by: 'x"\ny' }, 'It changes 1 file that guards Sinter: a.py. Asked by "x\' y".'],
    [{ files: [...own, 'a.py'], own }, `Yours alone to change: settings/a.json, CLAUDE.md. It also changes 1 file that guards Sinter: a.py${words}`],
    [{ files: own, own }, `Yours alone to change: settings/a.json, CLAUDE.md${words}`],
    [{ files: own, own, loaded: ['AGENTS.md'] }, `Yours alone to change: settings/a.json, CLAUDE.md. From then on every chat loads AGENTS.md: your yes covers the whole text${words}`]]) {
    const { asked: [question] } = landing(more)
    assert.deepEqual([question.text, question.buttons], [`Let j950-fix land on main? ${text}`, YES])
  }
  const said = new Date(2026, 11, 1, 13, 39)
  const refusedAt = 'You said no to an earlier commit of it at 2026-12-01 13:39. '
  for (const more of [{}, { plain: false }]) assert.equal(landing({ ...more, noAt: said.toISOString() }).asked[0].text, refusedAt + landing(more).asked[0].text)
  const bare = `Let j950-fix land on main? Yours alone to change: ${words}`.length
  const fits = extra => ['d'.repeat(300), 'e'.repeat(300), 'f'.repeat(MESSAGE_MAX - bare - 604 + extra)]
  const [just, over] = [0, 1].map(extra => landing({ files: fits(extra), own: fits(extra) }).asked[0])
  assert.deepEqual([just.text.length, just.buttons], [MESSAGE_MAX, YES])
  const tight = landing({ files: fits(0), own: fits(0), noAt: said.toISOString() }).asked[0]
  assert.ok(tight.text.startsWith(`${refusedAt}j950-fix asks to land `) && !tight.buttons.includes('Let it land')) // counted too
  for (const question of [over, ...[{ plain: false }, { plain: undefined }, { files: ['a\u200b.py'] }, { files: ['a".py'] }, { files: ['a  b.py'], own: ['a  b.py'] }, { loaded: ['a\u200b.md'] }].map(more => landing(more).asked[0])]) {
    assert.deepEqual(question.buttons, ['Show the files', 'No'])
    assert.match(question.text, /^j950-fix asks to land on main\. It changes \d files? that guards? Sinter.*\. They cannot all be named here whole, so VS Code cannot take your yes: this landing waits for a Claude coordinator\. Asked by "shipwright"\.$/)
  }
  for (const bad of [{ branch: '--no' }, { branch: 'a b' }, { sha: 'c'.repeat(12) }, { hash: 'x' }, { files: [] }, { files: [5] }, { own }, { loaded: 'x' }, { loaded: [5] }, { by: null }, { at: undefined }, { at: 'now' }]) assert.deepEqual(landing(bad).asked, [])
  for (const bad of [{ id: '12' }, { id: 'codex-1a2b3c4d --x' }, { label: null }, { hash: 'a' }, { at: undefined }, { at: 5 }]) assert.deepEqual(shown({ joins: [{ ...JOIN, ...bad }] }).asked, [])

  // The whole list, then the same question; the press; each end is told, and only exit 0 says that something changed.
  const { asked, lists, runs, told } = landing({ files: ['a.py', ...own], own })
  asked[0].press('Show the files')
  await settle()
  assert.deepEqual(lists, [['The 3 files of this landing that guard Sinter', [...own.map(label => ({ label, description: 'yours alone to change' })), { label: 'a.py', description: '' }]]])
  assert.deepEqual([asked[1].text, asked[1].buttons, runs], [asked[0].text, YES, []])
  asked[1].press('Let it land')
  await settle()
  assert.deepEqual(told, ['"shipwright" can land it now. It is not told by itself: tell it, or it sees your answer when it next looks at its questions.'])
  const [join, land] = [{ joins: [JOIN] }, { landings: [LANDING] }]
  const [named, landed] = [`codex-1a2b3c4d ${HASH}`, `j950-fix ${SHA} ${HASH}`]
  assert.deepEqual(runs, [[`land --allow ${landed} --pressed`, `land ${landed}`]])
  const LATE = 'Sinter did not answer in time, and nothing changed.', UNCLEAR = 'Sinter did not say clearly what became of your press.'
  for (const [what, button, exit, stdout, line, told, after = reading(what)] of [
    [join, 'Let in', 0, 'admitted A "b" (codex-1a2b3c4d), joined 12:00\nmessages\nRung: that chat looks by itself.\n', `admit ${named}`, 'Codex chat codex-1a2b3c4d is in this project\'s messages now. Rung: that chat looks by itself.'],
    [join, 'No', 0, 'Not let in: x', `refuse ${named}`, 'Codex chat codex-1a2b3c4d is not let in. For a while VS Code asks about no Codex chat; a code still lets one in.'],
    [join, 'Let in', 3, 'Not seen.\n', `admit ${named}`, 'Not seen. The code that chat shows still lets it in.'],
    [join, 'Let in', 1, 'Look again.', `admit ${named}`, 'Look again.'],
    [join, 'Let in', null, '', `admit ${named}`, `${LATE} The code that chat shows still lets it in.`],
    [join, 'Let in', null, '', `admit ${named}`, UNCLEAR, reading()],
    [land, 'No', 0, 'Not allowed: j950-fix at cccc. Nothing lands.', `no-land ${landed}`, 'Not allowed: j950-fix at cccc. Nothing lands.'],
    [land, 'Let it land', 1, 'Look again.\n', `land ${landed}`, 'Look again.'],
    [land, 'Let it land', 3, 'Not seen.', `land ${landed}`, 'Not seen.'],
    [land, 'Let it land', 2, '', `land ${landed}`, 'This Sinter does not know that press, so nothing changed. Run "Sinter: Update Sinter" first.'],
    [land, 'Let it land', 1, '', `land ${landed}`, UNCLEAR], [land, 'Let it land', null, '', `land ${landed}`, UNCLEAR, null]]) {
    const end = shown(what, { exit, stdout })
    end.answer = after
    end.asked[0].press(button)
    await settle()
    assert.deepEqual([end.runs.map(([, sent]) => sent), end.told, end.asked.length], [[line], [told], 1])
  }
  const refused = [shown(join), shown(land)].map(end => { end.asked[0].press('No'); return end })
  const moved = shown(land)
  moved.folder = 'another'
  moved.asked[0].press('Let it land')
  await settle()
  assert.deepEqual(refused.map(end => end.runs[0][0]), [`msg admit --no ${named} --pressed`, `land --allow ${landed} --no --pressed`])
  assert.deepEqual([moved.runs, moved.told], [[], ['This window shows another project now. Nothing changed.']])
})
