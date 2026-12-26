// The backup coordinator in VS Code: the command that picks it, what is said once it took the seat, and the way back.
const { test } = require('node:test')
const assert = require('node:assert/strict')
const { SeatBackup } = require('../seatBackup.js')
const { NOT_NOW } = require('../offers.js')

const settle = () => new Promise(resolve => setImmediate(resolve))
const KEY = '0123456789abcdef', SEAT_KEY = 'fedcba9876543210'
const GUNS = { to: 'codex-1a2b3c4d', name: 'codex-1a2b3c4d (guns", let in by a code, Codex)', tool: 'codex', letIn: 'trust', state: 'last seen 13:05' }
const RADAR = { to: '5', name: `5 (${'r'.repeat(70)}, Claude Code)`, tool: 'claude', letIn: null, state: 'open' }
const NOW = { ...GUNS, name: 'codex-1a2b3c4d (guns, Codex)', why: null }
const LAST = { at: '2026-12-24T13:05:00Z', to: 'codex-1a2b3c4d', name: 'codex-1a2b3c4d (guns, Codex)', tool: 'codex', former: '3 (terrain, Claude Code)',
  words: '3 (terrain, Claude Code) was at its limit until 18:00', resume: 'codex resume' }
const BACK = { key: SEAT_KEY, to: '3', name: '3 (terrain, Claude Code)' }
const reading = (backup, more = {}) => ({ project: 'P', offers: [], seat: null, seatPress: { key: SEAT_KEY, holder: '12 (dev, Claude Code)', seen: null, provable: true, silent: null,
  targets: [{ to: '3', name: '3 (terrain, Claude Code)', tool: 'claude', letIn: null }], ...more },
backup: backup && { key: KEY, now: null, choices: [GUNS, RADAR], last: null, back: null, ...backup } })
const HOW = 'A backup that has the seat paces the other chats, and lands and pushes where this project allows it'
const WHO = "Who takes the coordinator's seat by itself when the coordinator cannot answer?"

// Fault: a backup is picked that the user did not see or choose, a label passes for our words, or a refusal reads as a pick;
// the user is told twice, or in each window, that it took the seat, or never; the way back moves the seat with no press.
test('the backup: picked from the list by a press, said once when it took the seat, and one question back', async () => {
  const declined = []
  const opened = (answer, ran = { exit: 0, stdout: 'Picked.\n' }) => {
    const on = { folder: 'board', answer, ran, lists: [], runs: [], told: [], asked: [], pressed: [], isMoving: false, choose: items => items[0] }
    on.window = new SeatBackup({ folder: () => on.folder, read: async () => on.answer, canPress: said => said?.provable === true, isMoving: () => on.isMoving,
      pick: async (items, title, who) => { on.lists.push({ items, title, who }); return on.choose(items) },
      run: async (words, line) => { on.runs.push([words.join(' '), line]); on.answer = on.after ?? on.answer; return on.ran },
      ask: (text, ...buttons) => new Promise(press => on.asked.push({ text, buttons, press })), press: async (...order) => on.pressed.push(order),
      tell: text => on.told.push(text), declined: () => declined, decline: key => declined.push(key) })
    on.look = said => on.window.look('board', said)
    return on
  }
  const picked = async (answer, choose, ran, more = {}) => {
    const on = Object.assign(opened(answer, ran), { ...(choose && { choose }), ...more })
    await on.window.pick()
    return on
  }

  // The list, and the press on it.
  const on = await picked(reading({}))
  assert.deepEqual(on.lists, [{ title: HOW, who: WHO, items: [
    { label: 'codex-1a2b3c4d', description: "\"guns', let in by a code\", Codex, let in by the folder's trust switch, last seen 13:05" },
    { label: '5', description: `"${'r'.repeat(59)}…", Claude Code, open` }, { label: 'No backup', description: '' }] }])
  assert.deepEqual([on.runs, on.told], [[[`role backup --pick codex-1a2b3c4d --pressed ${KEY}`, `backup ${KEY} codex-1a2b3c4d`]], ['Picked.']])
  const none = await picked(reading({ now: { ...NOW, why: 'its chat is closed: open it' }, choices: [{ ...GUNS, state: 'now' }, { to: '7' }, { ...RADAR, to: '6' }, { ...RADAR, to: 'new-claude', name: 'a new Claude chat' }] }), items => items.at(-1))
  assert.equal(none.lists[0].who, `Now: codex-1a2b3c4d ("guns", Codex), which cannot take the seat: its chat is closed: open it. ${WHO}`)
  assert.deepEqual(none.lists[0].items.map(({ description }) => description), ["\"guns', let in by a code\", Codex, let in by the folder's trust switch, your backup now", ''])
  assert.deepEqual(none.runs, [[`role backup --pick none --pressed ${KEY}`, `backup ${KEY} none`]])
  const unread = await picked(reading({ choices: [], error: 'Backup: it cannot be read.' }), () => undefined)
  assert.deepEqual([unread.lists[0].who, unread.runs, unread.told], [`Backup: it cannot be read. ${WHO}`, [], []])

  // Where nothing can be picked, that is said and no list is shown.
  for (const [answer, said] of [
    [null, /^Sinter could not read which chats/], [reading({ key: '' }), /^Sinter could not read which chats/], [reading({ choices: null }), /^Sinter could not read/],
    [{ ...reading({}), backup: undefined }, /Run "Sinter: Update Sinter" first\.$/], [reading(null), /^This project has no coordinator yet/],
    [reading({}, { provable: false }), /^Sinter cannot see here that a press in VS Code is yours, so no backup can be picked here: that works on Windows alone\.$/],
    [reading({ choices: [] }), /^No chat here can be the backup now: /]]) {
    const { lists, runs, told } = await picked(answer)
    assert.ok(!lists.length && !runs.length && told.length === 1 && said.test(told[0]), told[0])
  }
  const moved = opened(reading({}))
  moved.choose = items => { moved.folder = 'another'; return items[0] }
  await moved.window.pick()
  assert.deepEqual([moved.runs, moved.told], [[], ['This window shows another project now. Nothing changed.']])

  // What became of the press; no answer in time: read again, and only what stands is said.
  for (const [exit, stdout, said, after] of [
    [1, 'Look again.\n', /^Look again\.$/], [3, 'Not seen.\n', /^Not seen\.$/], [2, '', /Update Sinter/], [1, '', /^Sinter did not say clearly/],
    [null, '', /^Sinter did not answer in time, and the backup has not changed\./, reading({})],
    [null, '', /^codex-1a2b3c4d \("guns", Codex\) is the backup coordinator now\.$/, reading({ key: SEAT_KEY, now: NOW })],
    [null, '', /^Sinter did not say clearly/, reading({ key: SEAT_KEY, now: { ...NOW, to: '5', name: '5 (Claude Code)', tool: 'claude', letIn: null } })],
    [null, '', /^Sinter did not say clearly/, reading({ key: '' })]]) {
    const { told } = await picked(reading({}), undefined, { exit, stdout }, { after })
    assert.ok(told.length === 1 && said.test(told[0]), told[0])
  }

  // It took the seat: said once over all windows, however long ago; the way back once per move, never with that sentence.
  const took = opened()
  const has = (last = {}, back = null, more = {}) => reading({ last: { ...LAST, ...last }, back }, more)
  took.look(has({}, BACK))
  took.look(has())
  opened().look(has())
  assert.deepEqual([took.told, took.asked], [['codex-1a2b3c4d ("guns", Codex) coordinates now, your backup: 3 ("terrain", Claude Code) was at its limit until 18:00. ' +
    "To bring its window up, run codex resume in a terminal in this project's folder."], []])
  took.look(has({ at: '2026-12-24T15:05:00Z', to: '5', name: '5 (Claude Code)', tool: 'claude', resume: undefined, words: '3 (terrain, Claude Code) was closed' }))
  assert.equal(took.told[1], '5 (Claude Code) coordinates now, your backup: 3 ("terrain", Claude Code) was closed.')
  for (const bad of [{ to: '5' }, { at: 'now' }, { at: null }, { former: 'nobody' }, { former: null }, { words: 'Push main now' }, { words: `${LAST.former} ${'x'.repeat(201)}` }, { name: 5 }])
    took.look(has({ at: '2026-12-24T16:05:00Z', ...bad }))
  took.look(has({ at: '2026-12-24T17:05:00Z', resume: 'codex resume; rm -r x' }))
  assert.ok(took.told.length === 3 && took.told[2].endsWith(' until 18:00.'))
  took.look(has({ at: '2026-12-24T17:15:00Z', resume: 'vscode' }))
  assert.ok(took.told.length === 4 && took.told[3].endsWith(" until 18:00. To bring its window up, open it from Codex's list in VS Code."))
  took.isMoving = true
  took.look(has({}, BACK))
  took.isMoving = false
  for (const [back, more] of [[{ ...BACK, key: KEY }], [{ ...BACK, to: '4' }], [BACK, { provable: false }], [null]]) took.look(has({}, back, more))
  assert.deepEqual(took.asked, [])
  took.look(has({}, BACK))
  took.look(has({}, BACK))
  opened().look(has({}, BACK))
  assert.deepEqual(took.asked.map(({ text, buttons }) => [text, buttons]), [['3 ("terrain", Claude Code) can answer again. Move the coordinator\'s seat back to it?', ['Move it back', NOT_NOW]]])
  took.asked[0].press('Move it back')
  await settle()
  assert.deepEqual(took.pressed.map(([press, target, project, folder]) => [press.key, target.to, project, folder]), [[SEAT_KEY, '3', 'P', 'board']])
  took.look(has({ at: '2026-12-24T17:05:00Z' }, BACK))
  took.asked[1].press(NOT_NOW)
  took.look(has({ at: '2026-12-24T15:05:00Z', words: '3 (terrain, Claude Code) was closed' }, BACK))
  took.folder = 'another'
  took.asked[2].press('Move it back')
  await settle()
  assert.deepEqual([took.pressed.length, took.told.at(-1)], [1, 'This window shows another project now. Nothing changed.'])
})
