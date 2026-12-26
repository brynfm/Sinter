// The Start question for an offered session: asked once per window, worded only by sessions.py, started only by Start.
const { test, beforeEach } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { Offers, recordAsked, ASKED_FILE, START, NOT_NOW } = require('../offers.js')
const { canProve } = require('../seatPress.js')

const UUID = '5061669f-b8b8-4b80-be10-20554cbb8a6c'
const PROJECT = path.resolve('/work/acme')
const OFFER = { uuid: UUID, name: 'radar', why: 'First radar task is due.', model: 'opus', config: '', by: 'coordinator' }
// The coordinator's seat for a new chat, as sessions_seat_start.py `offered` writes it.
const SEAT = (more = {}) => ({ uuid: UUID, name: 'chat 5061', model: null, harness: 'Codex', adds: '', config: '', by: 'coordinator',
  why: 'It takes the coordinator\'s seat, held until then by 5 ("Planner").', ...more })
const settle = () => new Promise(resolve => setImmediate(resolve))

let seats, platform, unread, host, asked, started, said, stdout, declined, proofs, refused
beforeEach(() => {
  platform = 'win32'
  seats = [] // what seatMove.ts and seatAsk.ts are handed
  unread = 0 // failed reads of a nudge, for seatMove.ts
  asked = [] // {text, buttons, press}
  started = []
  said = []
  declined = []
  proofs = [] // presses to be proved; `refused`: what the proof answers
  refused = null
  stdout = JSON.stringify({ project: PROJECT, offers: [OFFER] })
  host = {
    read: () => Promise.resolve(stdout),
    ask: (text, ...buttons) => new Promise(press => asked.push({ text, buttons, press })),
    asked: () => {},
    start: (offer, project, _folder, proved) => {
      started.push([offer.uuid, project, ...('letsIn' in offer ? [offer.letsIn] : []), ...(proved ? ['proved'] : [])])
      return Promise.resolve(true)
    },
    canProve: seatPress => canProve(seatPress, platform),
    prove: offer => { proofs.push(offer.uuid); return Promise.resolve(refused) },
    tell: text => said.push(text),
    status: text => said.push(text),
    otherAccount: config => config,
    declined: () => declined,
    decline: uuid => declined.push(uuid),
    seat: (_folder, offered) => seats.push(offered.seat),
    unread: () => { unread++ },
  }
})

// Fault: a dismissed or declined question starts a session, or a nudge asks again and again.
test('asks once, and only Start starts', async () => {
  const offers = new Offers(host)
  await Promise.all([offers.look('board'), offers.look('board')])
  assert.deepEqual(asked.map(a => [a.text, a.buttons]), [
    ['Start radar? (Claude Code, opus) First radar task is due.', [START, NOT_NOW]]])
  asked[0].press(NOT_NOW)
  await settle()
  await offers.look('board')
  await new Offers(host).look('board') // the window reloaded
  assert.deepEqual([asked.length, started], [1, []])
  await offers.again(UUID, 'board')
  asked[1].press(START)
  await settle()
  assert.deepEqual(started, [[UUID, PROJECT]])
  // An entry that shows up with time, with no nudge: the seat's own reading asks, once; one of a window in the back never.
  const later = SEAT({ uuid: 'bb0a6b62-1f0c-4d8f-9b4e-3c5d7a9e1b2f' })
  stdout = JSON.stringify({ project: PROJECT, offers: [OFFER, later], seat: { open: 1 }, backup: { now: { to: '1' } } })
  const handedOn = seats.length
  assert.deepEqual((await offers.nowBehind('board')).backup, { now: { to: '1' } })
  assert.deepEqual([seats.length, asked.length], [handedOn, 2])
  assert.deepEqual([await offers.seatNow('board'), await offers.seatNow('board')], [{ open: 1 }, { open: 1 }])
  assert.deepEqual(seats.slice(-2), [{ open: 1 }, { open: 1 }])
  await offers.look('board')
  assert.equal(asked.length, 3)
  asked[2].press(NOT_NOW)
  await settle()
  await new Offers(host).seatNow('board')
  assert.deepEqual([asked.length, started.length], [3, 1])
})

// Fault: the question left in the bell and the one asked again are both pressed: two terminals for one session.
test('an older question of the same offer no longer starts it', async () => {
  const offers = new Offers(host)
  await offers.look('board')
  await offers.again(UUID, 'board')
  asked[1].press(START)
  await settle()
  asked[0].press(START)
  await settle()
  assert.equal(started.length, 1)
})

// Fault: the board page, which a chat can write, brings up a question for something nobody offered.
test('an id nobody offers, a failed read and damaged data ask nothing', async () => {
  const offers = new Offers(host)
  await offers.again('bb0a6b62-1f0c-4d8f-9b4e-3c5d7a9e1b2f', 'board')
  assert.match(said[0], /no longer waiting/)
  for (const bad of [null, 'x', '[]', JSON.stringify({ project: 'acme', offers: [OFFER] }),
    JSON.stringify({ project: PROJECT, offers: [{ ...OFFER, uuid: '--resume' }, { ...OFFER, name: ' ' }, null] })]) {
    stdout = bad
    await offers.look('board')
  }
  assert.deepEqual([asked, said.length, unread], [[], 1, 4])
  stdout = null
  await offers.again(UUID, 'board')
  assert.match(said[1], /Could not read/)
})

// Fault: a reason written as a link puts a clickable one inside VS Code's own question.
test('the reason is one line with no link', async () => {
  stdout = JSON.stringify({ project: PROJECT, offers: [{ ...OFFER, why: 'see\n[this](command:x) \u202eon' }] })
  await new Offers(host).look('board')
  assert.equal(asked[0].text, 'Start radar? (Claude Code, opus) see [this] (command:x) on')
})

// Fault: words written by a chat that passed as a terminal look like the coordinator's, or the session's account is a surprise.
test('the question says when it came from a terminal, and names another account', async () => {
  stdout = JSON.stringify({ project: PROJECT, offers: [{ ...OFFER, by: 'terminal', config: '/home/me/.claude-work' }] })
  await new Offers(host).look('board')
  assert.match(asked[0].text, /^Start radar\? \(Claude Code, opus, account \/home\/me\/\.claude-work, offered from a terminal\) /)
  // The program and the role it adds stand before the reason, which could imitate them.
  const outside = (extra, why = 'First task. (Pi)') => ({ ...OFFER, why, model: null, harness: 'Pi', adds: '', ...extra })
  const textOf = async offer => {
    asked.length = 0
    stdout = JSON.stringify({ project: PROJECT, offers: [offer] })
    await new Offers(host).look('board')
    return asked[0]?.text
  }
  assert.equal(await textOf(outside({ adds: 'pi:radar' })), 'Start radar? (Pi, adds pi:radar to this project) First task. (Pi)')
  assert.equal(await textOf(outside()), 'Start radar? (Pi) First task. (Pi)')
  assert.equal(await textOf(outside({ harness: 'Codex' })), 'Start radar? (Codex) First task. (Pi)')
  assert.equal(await textOf(outside({ harness: 'Codex', letsIn: false })), 'Start radar? (Codex) First task. (Pi)')
  assert.equal(await textOf(outside({ harness: 'Codex', letsIn: true })),
    'Start radar? (Codex, joins this project\'s messages without a code) First task. (Pi)')
  // Fault: another account's older Sinter refuses the word, and the terminal closes at once.
  for (const [config, account, letsIn] of [['', '', true], ['/home/me/.claude-work', ', account /home/me/.claude-work', false]]) {
    assert.equal(await textOf(outside({ harness: 'Codex', letsIn: true, config })),
      `Start radar? (Codex${letsIn ? ', joins this project\'s messages without a code' : ''}${account}) First task. (Pi)`)
    asked[0].press(START)
    await settle()
    assert.deepEqual(started.pop(), [UUID, PROJECT, letsIn])
  }
  assert.equal(await textOf({ ...OFFER, letsIn: true }), undefined)
  assert.equal(await textOf(outside({ harness: 'Codex', by: 'terminal', config: '/home/me/.claude-work' })),
    'Start radar? (Codex, account /home/me/.claude-work, offered from a terminal) First task. (Pi)')
  assert.equal(await textOf(outside({ config: '/a](b\u202e' }, 'see\n[this](command:x)')), 'Start radar? (Pi, account /a] (b) see [this] (command:x)')
  assert.equal(await textOf(SEAT()), 'Start chat 5061? (Codex) It takes the coordinator\'s seat, held until then by 5 ("Planner").')
  assert.equal(await textOf(SEAT({ model: 'opus', harness: undefined, adds: undefined })),
    'Start chat 5061? (Claude Code, opus) It takes the coordinator\'s seat, held until then by 5 ("Planner").')
  // The coordinator that offers, when it is a Codex chat: named by its id alone, never by words it could have chosen.
  const account = '/home/me/.claude-work'
  for (const [shown, make] of [['Claude Code, opus', extra => ({ ...OFFER, ...extra })],
    ['Pi, adds pi:radar to this project', extra => outside({ adds: 'pi:radar', ...extra }, OFFER.why)],
    ['Codex', extra => outside({ harness: 'Codex', ...extra }, OFFER.why)]]) {
    const asks = (extra, from) => textOf(make(extra)).then(text =>
      assert.equal(text, `Start radar? (${shown}${from}) First radar task is due.`, JSON.stringify(extra)))
    const chat = 'codex-1a2b3c4d'
    const offered = `, offered as coordinator by Codex chat ${chat}`
    await asks({ chat }, offered)
    await asks({ chat, config: account }, `, account ${account}${offered}`)
    await asks({ chat, by: 'terminal' }, ', offered from a terminal')
    for (const other of [undefined, '', null, 7, [chat], 'Planner', 'codex-1a2b3c4d\nStart', 'codex-1a2b3c4d\n', 'codex-1A2B3C4D', 'codex-1a2b3c4', 'pi-1a2b3c4d'])
      await asks({ chat: other }, '')
  }
  // Fault: the user gives a new Claude chat a core role without having read it.
  for (const [more, from] of [[{}, ''], [{ chat: 'codex-1a2b3c4d' }, ', offered as coordinator by Codex chat codex-1a2b3c4d'],
    [{ by: 'terminal' }, ', offered from a terminal']])
    for (const [role, said] of [['tests', ', core role: tests'], ['', ''], [7, ''], ['tests\n', ''], ['Tests', ''], ['pm) x (', ''], ['a'.repeat(17), '']])
      assert.equal(await textOf({ ...OFFER, ...more, role }), `Start radar? (Claude Code, opus${said}${from}) First radar task is due.`, JSON.stringify(role))
  assert.equal(await textOf(outside({ role: 'tests' })), 'Start radar? (Pi) First task. (Pi)')
  for (const bad of [{ adds: 'pi:Radar' }, { adds: 'radar' }, { adds: 'pi:radar) x' }, { adds: 'pi:radar\n' }, { adds: `pi:${'a'.repeat(33)}` },
    { letsIn: 'yes' }, { letsIn: null }, { seat: 'yes' }, { seat: null }, { adds: null }, { adds: undefined }, { harness: '' }, { harness: 'Pi: x' }, { harness: 'Pi\n' }, { harness: undefined }, { model: 'opus' }])
    assert.equal(await textOf(outside(bad)), undefined, JSON.stringify(bad))
})

// Fault: a start that takes the seat or lets a chat in runs on a press nobody proved, silently; or an ordinary start is held up.
test('a start that leaves a record is proved first; refused, nothing starts', async () => {
  const joins = { ...SEAT(), letsIn: true }
  const pressOn = async (offer, seatPress = { provable: true }) => {
    started.length = said.length = proofs.length = asked.length = 0
    stdout = JSON.stringify({ project: PROJECT, offers: [offer], seatPress: seatPress === 'older' ? undefined : seatPress })
    await new Offers(host).look('board')
    asked[0].press(START)
    await settle()
    return [proofs.length, started.length ? started[0].includes('proved') : null, said.length]
  }
  for (const offer of [SEAT({ seat: true }), joins, SEAT({ model: 'opus', harness: undefined, adds: undefined, seat: true })]) {
    refused = null
    assert.deepEqual(await pressOn(offer), [1, true, 0])
    refused = 'no press came with it'
    assert.deepEqual(await pressOn(offer), [1, null, 1])
    assert.deepEqual(said, [refused])
    for (const answer of [{ provable: false }, null, { error: true }]) // Windows: never passed over, whatever is said of it
      assert.deepEqual(await pressOn(offer, answer), [1, null, 1], JSON.stringify(answer))
    for (const [system, answer] of [['win32', 'older'], ['linux', { provable: false }], ['linux', null]]) {
      platform = system
      assert.deepEqual(await pressOn(offer, answer), [0, false, 1]) // cannot be proved here: as before, and said
      assert.match(said[0], /cannot prove here/)
    }
    platform = 'win32'
  }
  // Refused, the offer stands: the next reading asks again, the one under way at the refusal does not.
  assert.deepEqual(await pressOn(joins), [1, null, 1])
  asked.length = 0
  const offers = new Offers(host)
  await offers.look('board')
  let answered
  host.read = () => new Promise(resolve => { answered = resolve })
  const underWay = offers.look('board')
  await settle()
  asked[0].press(START)
  await settle()
  answered(stdout)
  await underWay
  assert.deepEqual([asked.length, started.length], [1, 0])
  host.read = () => Promise.resolve(stdout)
  await offers.look('board')
  assert.equal(asked.length, 2)
  assert.deepEqual(await pressOn(OFFER), [0, false, 0])
  assert.deepEqual(await pressOn({ ...joins, config: '/home/me/.claude-work' }), [0, false, 0]) // it brings its code
  assert.deepEqual(await pressOn(SEAT({ seat: true, config: '/home/me/.claude-work' })), [0, false, 1])
})

// Fault: the coordinator is told no window asked while the question is up, or the note about it stops the question.
test('a question shown is written down for the open offers only; a failed write stops nothing', async () => {
  const other = 'bb0a6b62-1f0c-4d8f-9b4e-3c5d7a9e1b2f'
  const gone = '0e0a6b62-1f0c-4d8f-9b4e-3c5d7a9e1b2f'
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'offers-asked-'))
  const file = path.join(folder, ASKED_FILE)
  const written = () => JSON.parse(fs.readFileSync(file, 'utf8'))
  try {
    host.asked = recordAsked
    const lately = new Date(Date.now() - 3600_000).toISOString()
    fs.writeFileSync(file, JSON.stringify({ [gone]: '2026-01-01T00:00:00.000Z', [other]: lately, [UUID]: 3, x: lately }))
    const offers = new Offers(host)
    await offers.look(folder)
    const first = written()
    assert.deepEqual(Object.keys(first).sort(), [UUID, other].sort())
    assert.equal(first[other], lately) // pressed or not: it may be open again
    assert.ok(Math.abs(Date.now() - Date.parse(first[UUID])) < 60_000)
    fs.writeFileSync(file, '{')
    await offers.again(UUID, folder)
    assert.deepEqual(Object.keys(written()), [UUID])
  } finally {
    fs.rmSync(folder, { recursive: true, force: true })
  }
  host.asked = () => { throw new Error('read-only') }
  await new Offers(host).look('board')
  asked.at(-1).press(START)
  await settle()
  assert.deepEqual([started.length, said], [1, []])
})
