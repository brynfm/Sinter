// The coordinator's seat on its way: what a window says of it, how long it reads, and the one question that opens a chat.
const { test, beforeEach } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { SeatMove, READ_AGAIN_MS, OPEN_IT } = require('../seatMove.js')
const { SeatPress, runPress } = require('../seatPress.js')
const { SeatAsk, READ_EVERY_MS } = require('../seatAsk.js')
const { NOT_NOW } = require('../offers.js')

const CHAT = '5061669f-b8b8-4b80-be10-20554cbb8a6c'
const settle = () => new Promise(resolve => setImmediate(resolve))
const stamp = ms => new Date(ms).toISOString().replace(/\.\d+Z$/, '+0000')
const START = Date.parse('2026-12-24T09:00:00Z')
const MINUTE = 60_000
const offered = (more = {}) => ({ last: null, open: { to: '5', tool: 'claude', name: '5 (radar, Claude Code)', at: stamp(START),
  ends: stamp(START + 10 * MINUTE), by: 'codex-0a1b2c3d (Planner, Codex)', closedClaude: CHAT, ...more } })
const over = (more = {}) => ({ open: null, last: { to: 'codex-0a1b2c3d', tool: 'codex', name: 'codex-0a1b2c3d (Planner, Codex)',
  letIn: 'code', by: '3 (terrain, Claude Code)', at: stamp(START), why: null, holds: true, ...more } })

// An offer to a chat that is not there yet, as sessions_seat_move_lines.py says it.
const NEW_CODEX = { to: null, tool: 'codex', name: 'a new Codex chat' }
const NEW_CLAUDE = { to: null, tool: 'claude', name: 'a new Claude chat' }

const look = (move, seat) => move.look('board', seat, Date.now())
let slow, folder, answer, reads, told, asked, opened, said, declined, notify, windows
beforeEach(t => {
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'], now: START })
  ;[slow, folder, answer, reads, notify] = [null, 'board', undefined, 0, true]
  ;[told, asked, opened, said, declined, windows] = [[], [], [], [], [], []]
})
const windowOpened = () => {
  const move = new SeatMove({
    folder: () => folder,
    read: async from => { // as offers.ts seatNow: the answer goes to `look` too
      reads++
      const began = Date.now()
      const said = answer // the script reads the clock at its start
      if (slow) await slow
      if (said !== undefined) move.look(from, said, began)
      return said
    },
    says: () => notify,
    tell: text => told.push(text),
    ask: (text, ...buttons) => new Promise(press => asked.push({ text, buttons, press })),
    open: (...words) => opened.push(words),
    status: text => said.push(text),
    declined: () => declined,
    decline: key => declined.push(key),
  })
  windows.push(move)
  return move
}
const sentence = seat => {
  told.length = 0
  look(windowOpened(), seat)
  return told[0]
}

// Fault: a label chosen by a chat passes for the extension's own words, or a damaged answer makes half a sentence.
test('the sentences, and silence for all that is not whole', () => {
  assert.equal(sentence(over()), 'The coordinator is now codex-0a1b2c3d ("Planner", Codex), let in by a code, handed over by 3 ("terrain", Claude Code).')
  assert.equal(sentence(over({ letIn: 'trust', name: 'codex-0a1b2c3d (Codex)', by: '3 (Claude Code)' })),
    "The coordinator is now codex-0a1b2c3d (Codex), let in by the folder's trust switch, handed over by 3 (Claude Code).")
  assert.equal(sentence(over({ letIn: 'press', pressed: true })),
    'The coordinator is now codex-0a1b2c3d ("Planner", Codex), by your press; it was let in by your press. Before: 3 ("terrain", Claude Code).')
  const claude = { to: '5', tool: 'claude', name: '5 (radar, Claude Code)', letIn: null, by: 'codex-0a1b2c3d (Planner, Codex)' }
  assert.equal(sentence(over(claude)), 'The coordinator is now 5 ("radar", Claude Code), handed over by codex-0a1b2c3d ("Planner", Codex).')
  assert.equal(sentence(over({ ...claude, why: 'nobody took it in time' })),
    'The coordinator\'s seat stayed with codex-0a1b2c3d ("Planner", Codex): nobody took it in time.')
  assert.equal(sentence(over({ letIn: 'start' })),
    'The coordinator is now codex-0a1b2c3d ("Planner", Codex), started by your press, handed over by 3 ("terrain", Claude Code).')
  assert.equal(sentence(over({ ...claude, letIn: 'start' })),
    'The coordinator is now 5 ("radar", Claude Code), started by your press, handed over by codex-0a1b2c3d ("Planner", Codex).')
  for (const fresh of [NEW_CODEX, NEW_CLAUDE])
    assert.equal(sentence(over({ ...fresh, letIn: null, why: 'the new chat was closed before it took the seat' })),
      'The coordinator\'s seat stayed with 3 ("terrain", Claude Code): the new chat was closed before it took the seat.')
  for (const [move, words] of [ // by the user's press in VS Code
    [{ ...claude }, '5 ("radar", Claude Code), by your press. Before: codex-0a1b2c3d ("Planner", Codex).'],
    [{ letIn: 'start' }, 'codex-0a1b2c3d ("Planner", Codex), by your press. Before: 3 ("terrain", Claude Code).'],
    [{}, 'codex-0a1b2c3d ("Planner", Codex), by your press; it was let in by a code. Before: 3 ("terrain", Claude Code).'],
    [{ letIn: 'trust' }, 'codex-0a1b2c3d ("Planner", Codex), by your press; it was let in by the folder\'s trust switch. Before: 3 ("terrain", Claude Code).'],
  ]) assert.equal(sentence(over({ ...move, pressed: true })), `The coordinator is now ${words}`)
  const byCode = { pressed: true, typed: true } // the user's code in a terminal; and a seat nobody held
  for (const [move, words] of [
    [byCode, 'codex-0a1b2c3d ("Planner", Codex), by your typed code; it was let in by a code. Before: 3 ("terrain", Claude Code).'],
    [{ ...byCode, letIn: 'start', by: 'nobody' }, 'codex-0a1b2c3d ("Planner", Codex), by your typed code. Nobody held the seat before.'],
    [{ ...claude, pressed: true, by: 'nobody' }, '5 ("radar", Claude Code), by your press. Nobody held the seat before.'],
  ]) assert.equal(sentence(over({ ...move })), `The coordinator is now ${words}`)
  assert.equal(sentence(over({ ...claude, pressed: true, by: 'nobody', why: 'nobody took it in time' })),
    "The coordinator's seat is still empty: nobody took it in time.")
  assert.equal(sentence(over({ pressed: false })), sentence(over()))
  for (const why of [null, 'the coordinator answers again']) // seatBackup.js says that one
    assert.equal(sentence(over({ backup: true, pressed: false, why })), undefined)
  assert.equal(sentence(over({ letIn: 'trust', name: 'codex-0a1b2c3d (x", Codex), let in by a \u201dcode\u201d, handed over by 3 ("me\n[y](command:z)\u202e, Codex)' })),
    'The coordinator is now codex-0a1b2c3d ("x\', Codex), let in by a \'code\', handed over by 3 (\'me [y] (…", Codex), ' +
    'let in by the folder\'s trust switch, handed over by 3 ("terrain", Claude Code).')
  assert.match(sentence(over({ name: 'codex-0a1b2c3d (a\n[y](command:z)\u202e, Codex)' })), /\("a \[y\] \(command:z\)", Codex\)/)
  for (const bad of [{ to: '5' }, { to: 'codex-0a1b2c3d\n' }, { tool: 'pi' }, { tool: 'constructor' }, { name: 'codex-0a1b2c3d' }, { name: 7 },
    { name: 'codex-0a1b2c3d (Planner, Pi)' }, { by: '' }, { by: '--resume (x, Claude Code)' }, { by: null }, { at: 'now' }, { at: null },
    { at: stamp(START).replace('+0000', 'Z') }, { letIn: null }, { letIn: 'toString' }, { letIn: 1 }, { why: '' }, { why: 4 }, { why: undefined },
    { why: 'x'.repeat(201) }, { pressed: 'yes' }, { pressed: null }, { by: 'nobody' }, { typed: true }, { pressed: true, typed: 1 }, { backup: 1 }, { holds: false }, { holds: undefined }, { ...claude, letIn: 'code' }, { ...claude, letIn: 'trust' },
    { ...claude, letIn: 'press' }, NEW_CODEX, { ...NEW_CLAUDE, letIn: null }, { ...NEW_CLAUDE, letIn: 'start' }, { to: null },
    { ...NEW_CODEX, letIn: null, why: 'gone', name: 'a new Claude chat' }, { ...NEW_CODEX, letIn: null, why: 'gone', to: '' }])
    assert.equal(sentence(over(bad)), undefined, JSON.stringify(bad))
  for (const bad of [undefined, null, 'x', [], {}, { open: 1, last: [] }]) assert.equal(sentence(bad), undefined)
})

// Fault: a window repeats itself at each reading, tells of a move from before it opened, or keeps a trusted chat to itself.
test('once per move; old news only when it was seen open here; the setting, but for the trust switch', t => {
  const early = windowOpened()
  look(early, offered({ closedClaude: null }))
  t.mock.timers.tick(MINUTE)
  const late = windowOpened()
  const done = over({ to: '5', tool: 'claude', name: '5 (radar, Claude Code)', letIn: null })
  look(late, done)
  assert.deepEqual(told, [])
  look(early, done)
  look(early, done)
  assert.equal(told.length, 1)
  look(late, over({ at: stamp(START + MINUTE) }))
  assert.equal(told.length, 2)
  notify = false
  look(late, over({ at: stamp(START + 2 * MINUTE) }))
  look(late, over({ at: stamp(START + 3 * MINUTE), letIn: 'trust', why: 'nobody took it in time' }))
  assert.equal(told.length, 2)
  look(late, over({ at: stamp(START + 4 * MINUTE), letIn: 'trust' }))
  assert.match(told[2], /trust switch/)
  folder = 'another'
  look(late, over({ at: stamp(START + 5 * MINUTE), letIn: 'trust' }))
  assert.equal(told.length, 3)
  folder = 'board' // the taker's row merged into another since: the same move
  look(late, over({ at: stamp(START + 4 * MINUTE), letIn: 'trust', to: 'codex-99999999', name: 'codex-99999999 (Codex)' }))
  assert.equal(told.length, 3)
})

// Fault: a window starts Python for ever, or stops before it has heard the end.
test('it reads every 10 s while an offer is open, until a read begun after its end has answered, and no longer', async t => {
  const pass = async steps => {
    for (let step = 0; step < steps; step++) {
      t.mock.timers.tick(READ_AGAIN_MS)
      await settle()
    }
  }
  let move = windowOpened()
  look(move, over())
  await pass(3)
  assert.equal(reads, 0)
  answer = offered({ closedClaude: null, at: stamp(Date.now()), ends: stamp(Date.now() + 45_000) })
  look(move, answer)
  look(move, answer)
  await pass(2)
  assert.equal(reads, 2) // two looks, one timer
  answer = undefined // a failed read is no end: two more before it, the one after it and three further tries
  await pass(20)
  assert.equal(reads, 8)
  reads = 0
  move.unread('board') // the nudge's own read failed: one more, no loop
  move.unread('board')
  await pass(5)
  assert.equal(reads, 1)
  told.length = 0
  answer = offered({ closedClaude: null, at: stamp(Date.now()), ends: stamp(Date.now() + 11_000) })
  look(move, answer)
  let answered
  slow = new Promise(resolve => { answered = resolve })
  t.mock.timers.tick(READ_AGAIN_MS) // begun before the end, answered after it: still open
  t.mock.timers.tick(5000)
  answered()
  await settle()
  assert.deepEqual([reads, told], [2, []])
  slow = null
  answer = over({ at: answer.open.at, why: 'nobody took it in time' })
  await pass(3)
  assert.deepEqual([reads, told.length], [3, 1])
  for (const [fresh, isRead] of [[NEW_CODEX, true], [NEW_CLAUDE, true], [{ ...NEW_CODEX, name: 'a new chat' }, false],
    [{ ...NEW_CODEX, tool: 'claude' }, false]]) { // to a chat not there yet: read on until it has the seat, and said
    reads = told.length = 0
    const id = fresh.tool === 'claude' ? '8' : 'codex-0000bbbb'
    answer = offered({ ...fresh, at: stamp(Date.now()), ends: stamp(Date.now() + 10 * MINUTE) }) // no question, whatever it says is closed
    move = windowOpened()
    look(move, answer)
    await pass(2)
    answer = over({ to: id, tool: fresh.tool, name: `${id} (${fresh.tool === 'claude' ? 'Claude Code' : 'Codex'})`, letIn: 'start', at: answer.open.at })
    await pass(3)
    assert.deepEqual([reads, told.length, asked.length], isRead ? [3, 1, 0] : [0, 0, 0], JSON.stringify(fresh))
  }
  move = windowOpened()
  reads = 5
  answer = offered({ closedClaude: null, at: stamp(Date.now()), ends: stamp(Date.now() + 10 * MINUTE) })
  look(move, answer)
  answer = over() // taken
  await pass(20)
  assert.equal(reads, 6)
  const stopped = [() => { folder = 'another' }, () => move.dispose()]
  for (const stop of stopped) {
    folder = 'board'
    move = windowOpened()
    look(move, offered({ closedClaude: null, ends: stamp(Date.now() + 10 * MINUTE) }))
    stop()
    await pass(3)
  }
  folder = 'board'
  look(windowOpened(), offered({ closedClaude: null, ends: stamp(Date.now() + 48 * 60 * MINUTE) }))
  await pass(3)
  assert.equal(reads, 6)
})

// Fault: a chat opens without a press, by an id that is none, or for an offer that is over; a declined question comes back.
test('one question for a closed chat; only the press opens it, while the offer still names it', async t => {
  answer = offered()
  const press = async (button, ...now) => {
    asked.length = declined.length = 0
    look(windowOpened(), offered())
    if (now.length) [answer] = now
    asked[0].press(button)
    await settle()
    await settle()
  }
  look(windowOpened(), offered({ backup: true, pressed: false }))
  assert.equal(asked.pop().text, 'Your backup 5 ("radar") is to take the coordinator\'s seat, and it is closed. Open it?')
  const move = windowOpened()
  look(move, answer)
  look(move, answer)
  assert.deepEqual(asked.map(({ text, buttons }) => [text, buttons]), [[
    'codex-0a1b2c3d ("Planner", Codex) hands the coordinator\'s seat to 5 ("radar"), which is closed. Open it?', [OPEN_IT, NOT_NOW]]])
  assert.deepEqual([opened, told], [[], []])
  await press(NOT_NOW)
  look(windowOpened(), answer) // another window, or this one reloaded
  assert.equal(asked.length, 1)
  look(windowOpened(), offered({ at: stamp(START + 1000) })) // the next offer
  assert.equal(asked.length, 2)
  const pressed = windowOpened() // by the user's press: the window of that press opens it, so none asks for a minute
  look(pressed, offered({ pressed: true, at: stamp(START + 2000) }))
  assert.equal(asked.length, 2)
  t.mock.timers.setTime(START + 2000 + MINUTE)
  look(pressed, offered({ pressed: true, at: stamp(START + 2000) }))
  assert.equal(asked.at(-1).text, 'You chose 5 ("radar") for the coordinator\'s seat, and it is closed. Open it?')
  t.mock.timers.setTime(START)
  await press(undefined)
  assert.deepEqual([opened, said], [[], []])
  await press(OPEN_IT)
  assert.deepEqual([opened.splice(0), said], [[[CHAT, 'radar', 'board']], []])
  for (const gone of [null, over(), offered({ closedClaude: null }), offered({ closedClaude: CHAT.replace('5', '6') }),
    offered({ at: stamp(START + 1000) }), offered({ closedClaude: '--resume' })]) {
    said.length = 0
    await press(OPEN_IT, gone)
    assert.match(said[0], /^5 was not opened: it runs already, or/, JSON.stringify(gone))
  }
  answer = offered()
  asked.length = said.length = 0
  look(move, offered({ at: stamp(START + 2000) }))
  answer = undefined // the read at the press failed: asked again by the next reading
  asked[0].press(OPEN_IT)
  await settle()
  await settle()
  assert.match(said[0], /could not be read\. If that chat is closed, open it by hand: it takes the seat by itself\.$/)
  look(move, offered({ at: stamp(START + 2000) }))
  assert.deepEqual([asked.length, opened], [2, []])
  answer = offered({ at: stamp(START + 2000) })
  asked[1].press(OPEN_IT)
  folder = 'another'
  await settle()
  await settle()
  assert.match(said[1], /another project now/)
  folder = 'board'
  asked.length = 0
  for (const closedClaude of [null, 5, '--resume', `${CHAT}\n`, `${CHAT} x`]) look(windowOpened(), offered({ closedClaude }))
  look(windowOpened(), offered({ to: 'codex-0a1b2c3d', tool: 'codex', name: 'codex-0a1b2c3d (Codex)' }))
  assert.deepEqual([asked, opened], [[], []])
})

// Fault: the seat moves with no pick of the user's own, or by words nobody checked; or a press that failed is told as done.
test('the command ends in the pick alone, and each answer to the press is acted on or told', async () => {
  const KEY = '0123456789abcdef'
  const target = (to, tool, name, letIn = null) => ({ to, tool, name, letIn })
  const press = (more = {}) => ({ key: KEY, holder: '5 (radar, Claude Code)', seen: null, provable: true, silent: null, targets: [
    target('12', 'claude', '12 (dev $(check), Claude Code)'), target('codex-1a2b3c4d', 'codex', 'codex-1a2b3c4d (Codex)', 'trust'),
    target('new-codex', 'codex', 'a new Codex chat')], ...more })
  const start = { uuid: CHAT, name: 'chat 5061', why: 'x', model: 'opus', config: '', by: 'coordinator', seat: true, at: 'x' }
  const offeredTo = to => ({ open: { pressed: true, to } })
  const said = (exit, answer) => ({ exit, stdout: typeof answer === 'string' ? answer : JSON.stringify(answer) })
  const command = async (index, { ran = said(0, {}), readings = [{ seatPress: press() }], isUp = true, moves = false, answer = 'Move the seat', leaves = false } = {}, words = []) => {
    const done = { shown: [], asked: [], runs: [], started: [], opened: [], told: [], typed: [] }
    let isHere = true
    await new SeatPress({
      folder: () => (isHere ? 'board' : 'another'),
      read: async () => {
        const reading = readings.length > 1 ? readings.shift() : readings[0]
        return reading && { project: 'P', offers: [], ...reading }
      },
      pick: async (items, title, holder) => { done.shown.push([title, items]); done.holder = holder; isHere = !moves; return items[index] },
      confirm: async (...question) => { done.asked.push(question); isHere = !leaves; return answer },
      run: async (args, line) => { done.runs.push([args.join(' '), line]); return ran },
      start: async (offer, project) => { done.started.push([offer.uuid, project]); return isUp },
      open: (...args) => done.opened.push(args), tell: text => done.told.push(text),
      type: (...line) => { if (!isUp) throw new Error('no terminal'); done.typed.push(line) },
    }).move(...words)
    return done
  }
  const none = await command(-1, {}, ['--to', '12', { key: KEY }])
  assert.deepEqual([none.asked, none.runs, none.told], [[], [], []])
  // The pick alone moves nothing: a project's task can accept a pick list.
  for (const answer of [null, 'Cancel', '']) {
    const { asked, runs, told } = await command(1, { answer })
    assert.deepEqual([asked, runs, told], [[["Give the coordinator's seat to codex-1a2b3c4d (Codex, let in by the folder's trust switch)? " +
      '5 ("radar", Claude Code) keeps it until that chat has it.', 'Move the seat']], [], []])
  }
  assert.match((await command(2, { answer: '' })).asked[0][0], /^Give the coordinator's seat to a new Codex chat\? /)
  assert.deepEqual(none.shown, [['5 ("radar", Claude Code)', [{ label: '12', description: '"dev $ (check)", Claude Code' },
    { label: 'codex-1a2b3c4d', description: "Codex, let in by the folder's trust switch" }, { label: 'New Codex chat', description: '' }]]])
  const claim = to => [[`role claim coordinator --takeover --to ${to} --pressed ${KEY}`, `seat ${KEY} ${to}`]]
  const keeps = name => [`The coordinator's seat is offered to ${name}. 5 ("radar", Claude Code) keeps it until that chat takes it.`]
  const DEV = '12 ("dev $(check)", Claude Code)'
  for (const [index, ran, wanted, isUp] of [
    [1, said(0, {}), { told: keeps('codex-1a2b3c4d (Codex)') }],
    [2, said(0, { start }), { started: [[CHAT, 'P']], told: keeps('a new Codex chat') }],
    [2, said(0, { start }), { started: [[CHAT, 'P']], told: /^No terminal came up/ }, false],
    [0, said(0, { open: CHAT }), { opened: [[CHAT, 'dev $(check)', 'board']], told: keeps(DEV) }],
    [0, said(0, { open: '--resume' }), { told: /did not say clearly/ }],
    [2, said(0, { start: { ...start, seat: undefined } }), { told: /did not say clearly/ }],
    [0, said(0, 'no JSON'), { told: /did not say clearly/ }],
    [0, said(1, 'Not proven:\n[why](command:x)\u202e. Nothing changed.'), { told: ['Not proven: [why] (command:x). Nothing changed.'] }],
    [0, said(2, ''), { told: /Update Sinter/ }],
  ]) {
    const done = await command(index, { ran, isUp })
    const label = `${index} ${ran.stdout}`
    assert.deepEqual(done.runs, claim(['12', 'codex-1a2b3c4d', 'new-codex'][index]), label)
    assert.deepEqual([done.started, done.opened, done.told.length], [wanted.started ?? [], wanted.opened ?? [], 1], label)
    if (Array.isArray(wanted.told)) assert.deepEqual(done.told, wanted.told, label)
    else assert.match(done.told[0], wanted.told, label)
  }
  const late = [said(null, ''), 'fedcba9876543210']
  for (const [reading, words] of [ // out of time: what the seat says then, and nothing before
    [{ seatPress: press() }, /has not moved/], [{ seatPress: press({ key: late[1] }), seat: offeredTo('12') }, /offered to 12/],
    [{ seatPress: press({ key: late[1] }), seat: offeredTo('13') }, /did not say clearly/], [null, /did not say clearly/]])
    assert.match((await command(0, { ran: late[0], readings: [{ seatPress: press() }, reading] })).told.join(), words)
  for (const [index, seatPress, words] of [ // nothing to press, or nothing that could prove it
    [0, null, /no coordinator/], [0, { error: true }, /could not read/], [0, undefined, /Update Sinter/], [0, press({ key: 'x' }), /Update Sinter/], [0, press({ holder: 'you' }), /Update Sinter/],
    [0, press({ provable: undefined }), /Update Sinter/], [0, press({ provable: false, silent: undefined }), /Update Sinter/], [0, press({ targets: [] }), /No chat can take/],
    [0, press({ targets: [target('12', 'codex', '12 (dev, Codex)'), target('12', 'claude', '13 (dev, Claude Code)'),
      target('codex-1a2b3c4d', 'codex', 'codex-1a2b3c4d (Codex)', 'magic'), target('new-codex', 'claude', 'a new Claude chat')] }), /No chat can take/],
    ]) {
    const done = await command(index, { readings: [{ seatPress }] })
    assert.match(done.told.join(), words)
    assert.deepEqual([done.asked, done.runs, done.typed], [[], [], []])
  }
  // No press can be proved: the line for the user's typed code, in a terminal and never run.
  for (const [index, to, name] of [[0, '12', 'Claude chat 12'], [1, 'codex-1a2b3c4d', 'Codex chat codex-1a2b3c4d'], [2, 'new-codex', 'a new Codex chat']])
    for (const isUp of [true, false]) {
      const done = await command(index, { readings: [{ seatPress: press({ provable: false }) }], isUp })
      assert.deepEqual([done.asked, done.runs, done.told.length, done.typed.length], [[], [], 1, isUp ? 1 : 0])
      const line = isUp ? done.typed[0][0] : done.told[0].split('opened in P: ')[1]
      assert.match(line, new RegExp(`^python3? "[^"\\\\]*/sessions\\.py" role claim coordinator --takeover --to ${to}$`))
      assert.ok(!done.told[0].includes('dev')) // a label beside a line to run
      if (isUp) assert.ok(done.typed[0][1] === 'P' && done.told[0].includes(`the coordinator's seat to ${name}: press Enter there and type the code`))
    }
  const vacant = await command(1, { readings: [{ seatPress: press({ holder: 'nobody' }) }] })
  assert.deepEqual([vacant.shown[0][0], vacant.holder], ["Nobody holds the coordinator's seat", "Who takes the coordinator's seat?"])
  assert.match(vacant.asked[0][0], /\? Nobody holds it until that chat has it\.$/)
  assert.deepEqual(vacant.told, ["The coordinator's seat is offered to codex-1a2b3c4d (Codex). Nobody holds it until that chat takes it."])
  for (const [when, questions] of [[{ moves: true }, 0], [{ leaves: true }, 1]]) {
    const moved = await command(0, when)
    assert.deepEqual([moved.asked.length, moved.runs, moved.told], [questions, [], ['This window shows another project now. Nothing changed.']])
  }
  const seen = await command(-1, { readings: [{ seatPress: press({ holder: '5 (Claude Code), never confirmed', seen: '2026-12-01T12:05:00Z' }) }] })
  assert.match(seen.shown[0][0], /^5 \(Claude Code\), never confirmed, last seen 2026-1[12]-\d\d \d\d:05$/)
  // The real child: its words at exit 1, the line whole and ended; one that never reads it breaks nothing.
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'seat-press-'))
  try {
    const script = path.join(folder, 'say.js')
    fs.writeFileSync(script, `if (process.argv[2] === 'deaf') process.exit(3)
let line = ''; process.stdin.on('data', part => { line += part }).on('end', () => { process.stdout.write(JSON.stringify(line)); process.exitCode = 1 })`)
    const run = (word, python = process.execPath) => runPress(() => ({ python, script, cwd: folder }), [word], 'seat x 12', process.env)
    assert.deepEqual(await run('read'), { exit: 1, stdout: '"seat x 12\\n"' })
    assert.deepEqual(await run('deaf'), { exit: 3, stdout: '' })
    assert.deepEqual(await run('read', path.join(folder, 'none')), { exit: null, stdout: '' })
  } finally {
    fs.rmSync(folder, { recursive: true, force: true })
  }
})

// What `offer --json` says while the coordinator cannot answer and somebody waits.
const LIMIT = { kind: 'limit', words: 'at its limit until 14:00', episode: '2026-12-24T14:00:00Z', waiting: 2, since: '2026-12-01T12:05:00Z', reopen: null }
const CLOSED = { ...LIMIT, kind: 'closed', words: 'its chat is closed', episode: null, waiting: 1, reopen: CHAT }
const LEFT = { ...LIMIT, kind: 'left', words: 'chat 12 shut it out', episode: null, by: '12' }
const EMPTY = { ...CLOSED, kind: 'empty', words: 'nobody holds it', reopen: null }
const reading = (silent, more = {}, seat = null) => ({ project: 'P', offers: [], seat, seatPress: { key: '0123456789abcdef', holder: '5 (radar, Claude Code)',
  seen: null, provable: true, silent, targets: [{ to: '12', tool: 'claude', name: '12 (dev [x](y), Claude Code)', letIn: null },
    { to: 'codex-1a2b3c4d', tool: 'codex', name: 'codex-1a2b3c4d (Codex)', letIn: 'trust' }, { to: 'codex-1a2b3c4e', tool: 'codex', name: 'codex-1a2b3c4e (a "b", Codex)', letIn: 'code' },
    { to: 'new-codex', tool: 'codex', name: 'a new Codex chat', letIn: null }], ...more } })

// Fault: the user is asked again and again, or in every window; a label passes for our words; a button moves the seat for a
// reason that is none; an empty seat, or a coordinator whose chat can be opened, is not told as such.
test('VS Code asks once whether the seat moves, its button is the press, and nothing else asks', async t => {
  const runs = [], isUnder = { command: false }
  const asker = () => {
    const press = new SeatPress({ folder: () => folder, run: async words => { runs.push(words.join(' ')); return { exit: 0, stdout: '{}' } }, tell: text => told.push(text) })
    const ask = new SeatAsk({ folder: () => folder, isInFront: () => false, read: async () => null, isMoving: () => isUnder.command,
      ask: (text, ...buttons) => new Promise(answered => asked.push({ text, buttons, press: answered })), press: (...order) => press.press(...order),
      open: (...words) => opened.push(words), tell: text => told.push(text), declined: () => declined, decline: key => declined.push(key) })
    return said => ask.look('board', said, Date.now())
  }
  const first = asker()
  isUnder.command = true
  first(reading(LIMIT))
  isUnder.command = false
  first(reading(LIMIT, {}, { open: { to: null } }))
  first(reading(null))
  first(reading(CLOSED)) // a window just opened may still bring that chat up
  assert.deepEqual([asked, declined], [[], []])
  first(reading(LIMIT))
  first(reading(LIMIT))
  asker()(reading(LIMIT)) // another window, or this one reloaded
  assert.equal(asked.length, 1)
  const { text, buttons } = asked[0]
  assert.match(text.replace(/2026-1[12]-\d\d \d\d:05/, 'THEN'), new RegExp('^' + [
    'Coordinator 5 ("radar", Claude Code) cannot answer: at its limit until 14:00. 2 chats have been waiting for it since THEN. Move the seat? ',
    'The coordinator keeps the seat until the new chat has it. 12 is "dev [x] (y)"; codex-1a2b3c4d, let in by the folder\'s trust switch. ',
    'More chats: the command "Move the Coordinator\'s Seat".'].join('').replace(/[()?.[\]]/g, '\\$&') + '$'))
  assert.deepEqual(buttons, ['Claude chat 12', 'Codex chat codex-1a2b3c4d', 'New Codex chat', NOT_NOW]) // the new chat keeps its place
  asked[0].press('Codex chat codex-1a2b3c4d') // no dialog after it
  await settle()
  assert.deepEqual([runs, told], [['role claim coordinator --takeover --to codex-1a2b3c4d --pressed 0123456789abcdef --because limit'],
    ['The coordinator\'s seat is offered to codex-1a2b3c4d (Codex). 5 ("radar", Claude Code) keeps it until that chat takes it.']])
  first(reading({ ...LIMIT, episode: '2026-12-24T19:00:00Z' })) // the next limit
  first(reading(LIMIT, { key: 'fedcba9876543210' })) // the seat has changed since
  assert.equal(asked.length, 3)
  for (const answer of [NOT_NOW, undefined]) asked[answer ? 1 : 2].press(answer)
  t.mock.timers.setTime(START + 5 * MINUTE)
  first(reading(CLOSED))
  assert.deepEqual(asked[3].buttons, ['Open 5', 'Claude chat 12', 'New Codex chat', NOT_NOW])
  assert.match(asked[3].text, /its chat is closed\. 1 chat has been waiting for it since /)
  asked[3].press('Open 5')
  first(reading({ ...CLOSED, episode: 'x' }, { provable: false })) // no button that could not work; the text names the way
  assert.deepEqual(asked[4].buttons, ['Open 5', NOT_NOW])
  assert.match(asked[4].text, / Move the seat\? The command "Move the Coordinator's Seat" opens a terminal with the line for it, and you type a code there\.$/)
  first(reading({ ...CLOSED, episode: 'y' }, { targets: [] }))
  assert.deepEqual(asked[5].buttons, ['Open 5', NOT_NOW])
  first(reading({ ...LIMIT, episode: 'y' }, { targets: [] })) // nothing to press
  asked[5].press('Open 5')
  folder = 'another'
  await settle()
  folder = 'board'
  assert.deepEqual([opened, runs.length, told.splice(1)], [[], 1, ['This window shows another project now. Nothing changed.', 'This window shows another project now. Nothing changed.']])
  first(reading({ ...CLOSED, episode: 'z' }))
  asked[6].press('Open 5')
  await settle()
  assert.deepEqual(opened, [[CHAT, 'radar', 'board']])
  // An empty seat, from its question to its last sentence.
  first(reading(EMPTY, { holder: 'nobody' }))
  assert.match(asked[7].text, /^The coordinator's seat is empty: nobody holds it\. 1 chat has been waiting for a coordinator since [^?]*\. Move the seat\? 12 is /)
  asked[7].press('Claude chat 12')
  await settle()
  assert.match(runs[1], / --to 12 --pressed 0123456789abcdef --because empty$/)
  assert.match(told.pop(), /^The coordinator's seat is offered to 12 \(.*\)\. Nobody holds it until that chat takes it\.$/)
  look(windowOpened(), over({ to: '12', tool: 'claude', name: '12 (dev, Claude Code)', letIn: null, by: 'nobody', pressed: true, at: stamp(Date.now()) }))
  assert.equal(told.pop(), 'The coordinator is now 12 ("dev", Claude Code), by your press. Nobody held the seat before.')
  for (const bad of [{ kind: 'x' }, { kind: 'empty' }, { words: '' }, { words: 'x'.repeat(201) }, { episode: 5 }, { waiting: 0 }, { waiting: '2' }, { since: null }, { since: 'now' }])
    first(reading({ ...LIMIT, episode: 'bad', ...bad }))
  first(reading({ ...LIMIT, episode: 'bad' }, { holder: 'nobody' }))
  first(reading({ ...LIMIT, episode: 'bad' }, { key: 'x' }))
  assert.equal(asked.length, 8)
  // Shut out: no button, and no word but who did it, for the chat that did; the list of the command keeps it.
  for (const bad of [{ by: undefined }, { by: 12 }, { by: 'chat 12' }]) first(reading({ ...LEFT, ...bad }))
  first(reading(LEFT, { targets: reading(null).seatPress.targets.slice(0, 1) })) // nobody else
  assert.equal(asked.length, 8)
  const waited = / 2 chats have been waiting for it since [^.]*\./
  first(reading(LEFT))
  assert.deepEqual(asked[8].buttons, ['Codex chat codex-1a2b3c4d', 'Codex chat codex-1a2b3c4e', 'New Codex chat', NOT_NOW])
  assert.equal(asked[8].text.replace(waited, ''), 'Coordinator 5 ("radar", Claude Code) cannot answer: chat 12 shut it out. Move the seat? ' +
    'Nobody coordinates until then. codex-1a2b3c4d, let in by the folder\'s trust switch; codex-1a2b3c4e is "a \'b\'", let in by a code. ' +
    'More chats: the command "Move the Coordinator\'s Seat".')
  asked[8].press('New Codex chat')
  await settle()
  assert.match(runs[2], / --to new-codex --pressed 0123456789abcdef --because left$/)
  assert.equal(told.pop(), "The coordinator's seat is offered to a new Codex chat. Nobody coordinates until that chat takes it.")
  const few = { targets: reading(null).seatPress.targets.slice(2) }
  first(reading({ ...LEFT, words: 'the user shut it out', episode: 'by you', by: 'user' }, few))
  assert.match(asked[9].text, / cannot answer: you shut it out\. .* let in by a code\.$/)
  first(reading({ ...LEFT, words: 'its chat has left', episode: 'by itself', by: null }, few))
  assert.match(asked[10].text, / cannot answer: its chat has left\. /)
  // The user's backup: when it comes, beside its own offer too; once more when what was said to come cannot.
  const at = minutes => stamp(Date.now() + minutes * MINUTE).replace('+0000', 'Z')
  const comes = { ...CLOSED, episode: 'b', backupAt: at(10), why: null }, broken = { ...comes, backupAt: null, why: 'its chat is closed: open it' }
  const own = { open: { to: '12', backup: true, pressed: false } }
  first(reading(comes, {}, { open: { ...own.open, backup: undefined } })) // the user's own, or the holder's
  assert.equal(asked.length, 11)
  first(reading(comes, {}, own))
  assert.match(asked[11].text, / since [^.]*\. Your backup takes over at about \d\d:\d\d\. Move the seat\? The coordinator keeps the seat /)
  assert.deepEqual(asked[11].buttons.slice(0, 2), ['Open 5', 'Claude chat 12'])
  first(reading({ ...comes, backupAt: at(-1) }, {}, own))
  first(reading({ ...broken, why: null }))
  assert.equal(asked.length, 12)
  for (const _ of [1, 2]) asker()(reading(broken, {}, own)) // a window just opened waits, as for each closed chat
  assert.equal(asked.length, 12)
  for (const _ of [1, 2]) first(reading(broken))
  first(reading(comes))
  assert.equal(asked.length, 13)
  assert.match(asked[12].text, /\. Your backup cannot take over now: its chat is closed: open it\. Move the seat\? /)
  for (const [more, said] of [[{ backupAt: at(-1) }, ' Your backup is asked to take over.'], [{ why: 'x'.repeat(201) }, ''], [{ backupAt: 'soon' }, '']]) {
    first(reading({ ...LIMIT, episode: JSON.stringify(more), ...more }, {}, own))
    assert.ok(asked.at(-1).text.replace(/ since [^.]*\./, '').includes(` waiting for it${said} Move the seat?`), said)
  }
  first(reading({ ...comes, episode: 'no other' }, { targets: [] }, own)) // the backup can, so not "no other chat can"
  assert.match(asked.at(-1).text, / Your backup takes over at about \d\d:\d\d\. Open the coordinator's chat\?$/)
})

// Fault: a window in the back, or one that shows no board, starts Python; or one failed reading ends them all.
test('the slow reading: every five minutes in front, at once when the window comes back later than that', async t => {
  let isInFront = true
  let behind = 0, backup = null
  const pass = minutes => t.mock.timers.tick(minutes * MINUTE)
  const ask = new SeatAsk({ folder: () => folder, isInFront: () => isInFront, isMoving: () => false, declined: () => [],
    readBehind: () => { behind++; return behind === 2 ? Promise.reject(new Error('failed')) : Promise.resolve({ backup }) },
    read: () => { reads++; return reads % 2 ? Promise.reject(new Error('failed')) : Promise.resolve(null) } })
  ask.turn()
  ask.turn()
  const counts = []
  const after = (minutes, change = () => {}) => { change(); pass(minutes); counts.push(reads) }
  after(4)
  after(1) // the first; it fails, and the next comes all the same
  after(5)
  after(4, () => ask.look('board', { project: 'P', offers: [], seat: null, seatPress: null }, Date.now())) // somebody else's reading counts
  after(1)
  after(20, () => { isInFront = false; ask.turn() })
  after(0, () => { isInFront = true; ask.turn(); ask.turn() })
  after(20, () => { folder = null })
  after(5, () => { folder = 'board' })
  after(4, () => { t.mock.timers.setTime(Date.now() - 60 * MINUTE); ask.turn() }) // the clock set back by an hour
  // In the back, once an answer named a backup; no longer once one names none, or the window shows another board.
  const inBack = []
  const back = async (minutes, change = () => {}) => {
    change()
    for (let minute = 0; minute < minutes; minute++) { pass(1); await settle() }
    inBack.push([behind, reads])
  }
  const answer = now => () => { backup = { now }; ask.look('board', { project: 'P', offers: [], seat: null, seatPress: null, backup }, Date.now()) }
  await back(20, () => { isInFront = false; answer(null)() })
  await back(4, answer({ to: '1' }))
  await back(1)
  await back(10) // one fails, and the next comes all the same
  await back(0, () => { isInFront = true; ask.turn() }) // what the back read was told to nobody: read again at once
  await back(20, () => { isInFront = false; ask.turn(); folder = 'other' })
  folder = 'board'
  await back(10, () => { answer({ to: '1' })(); backup = { now: null, error: 'x' } }) // not read is not none picked
  await back(20, () => { backup = { now: null } })
  await back(5, () => { answer({ to: '1' })(); ask.dispose() })
  assert.deepEqual(inBack, [[0, 6], [0, 6], [1, 6], [3, 6], [3, 7], [3, 7], [5, 7], [6, 7], [6, 7]])
  assert.deepEqual([counts, READ_EVERY_MS], [[0, 1, 2, 2, 3, 3, 4, 4, 5, 6], 5 * MINUTE])
})
