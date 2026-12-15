'use strict'

const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const read = file => fs.readFileSync(path.join(__dirname, '../resources/workspace', file), 'utf8')
const html = read('index.html')
const source = read('client.js')

test('workspace loads only local host assets with the host nonce', () => {
  assert.match(html, /default-src 'none'; style-src \{\{cspSource\}\}; script-src 'nonce-\{\{nonce\}\}'/)
  assert.match(html, /<script nonce="{{nonce}}" src="{{scriptUri}}" defer><\/script>/)
  assert.match(html, /<link rel="stylesheet" href="{{styleUri}}">/)
  assert(!/<(?:iframe|form|a|style)\b|\son\w+=|\sstyle=/.test(html))
  assert(!/innerHTML|outerHTML|insertAdjacentHTML|\.href\b|\.src\b|eval\(/.test(source))
})

test('the header shows the work; tools sit in one foot row; terminal options explain themselves', () => {
  const part = (start, end) => { const at = html.indexOf(start); return html.slice(at, html.indexOf(end, at)) }
  const buttons = text => [...text.matchAll(/<button[^>]* id="([^"]+)"/g)].map(m => m[1])
  assert.deepEqual(buttons(part('<header>', '</header>')), ['project-mark', 'refresh'])
  const foot = part('aria-label="Workspace tools"', '</div>')
  assert.match(foot, /<span class="caption">Tools<\/span>/)
  assert.deepEqual(buttons(foot), ['board', 'terminal', 'machine', 'connections', 'gallery', 'studio', 'starter'])
  for (const gone of ['go-codex', "'codex')", 'apps.codex']) assert(!html.includes(gone) && !source.includes(gone), gone)
  assert.match(html, /id="new"[^>]*title="Start a chat in an editor terminal"[^>]*>Start a chat in a terminal</)
  assert.match(html, /id="resume"[^>]*>Continue a past chat in a terminal…</)
  const help = part('id="terminal-help"', '</p>')
  assert.match(help, /class="muted"/)
  assert(help.endsWith('>These run Claude Code, Codex, Pi or Antigravity in a terminal in this window. ' +
    "A chat in a tool's own panel is started from that panel. Continuing a past chat does not hand over a role."))
})

// A small DOM surface for the host contract. No terminal or VS Code activation.
function client(SinterProjectArt) {
  let now = Date.parse('2026-12-10T14:30:30Z')
  let tick
  class Node {
    children = []
    value = ''
    classList = { toggle() {}, remove() {}, add() {} }
    setAttribute(key, value) { if (key === 'src' || key === 'data-theme') this[key] = value }
    removeAttribute(key) { if (key === 'src' || key === 'data-theme') delete this[key] }
    scrollIntoView() {}
    focus() {}
    prepend() {}
    before() {}
    append(...children) { this.children.push(...children) }
    contains() { return false }
    replaceChildren(...children) { this.children = children }
    querySelector() { return this.count ||= {} }
  }
  const ids = new Map([...html.matchAll(/ id="([^"]+)"/g)].map(m => [m[1], new Node()]))
  ids.set('root', new Node())
  const get = id => ids.get(id)
  get('art-tools').hidden = html.includes('id="art-tools" hidden')
  const messages = []
  let receive
  vm.runInNewContext(source, {
    SinterProjectArt, setTimeout() { return 1 }, clearTimeout() {},
    Date: class extends Date { static now() { return now } },
    setInterval(fn) { tick = fn },
    acquireVsCodeApi: () => ({ postMessage: m => messages.push(structuredClone(m)) }),
    window: { addEventListener(type, handler) { if (type === 'message') receive = handler } },
    document: { documentElement: get('root'), getElementById: get, createElementNS: () => new Node(),
      createElement: tag => Object.assign(new Node(), { tagName: tag }), addEventListener() {} },
    matchMedia: () => ({ matches: false }),
  })
  return { get, messages, send: data => receive({ data }), advance(minutes) { now += minutes * 60000; tick() } }
}

test('the project mark stays through light updates, accepts a thumbnail, and clears when detached', async () => {
  const { get, send, messages } = client({
    badge: root => 'generated-' + root,
    thumbnail: async () => 'data:image/png;base64,QUJD',
  })
  const art = { revision: '1'.repeat(48), image: null }
  send({ ...saved(), art })
  assert.equal(get('studio').hidden, false)
  assert.equal(get('project-art').src, 'generated-Coast')
  get('studio').onclick()
  assert.deepEqual(messages.at(-1), { kind: 'studio', revision: 1 })
  get('project-mark').onclick()
  assert.equal(get('art-tools').hidden, false)
  const target = { value: 'chosen', files: [{}] }
  await get('image-input').onchange({ target })
  assert.equal(target.value, '')
  const image = 'data:image/png;base64,QUJD'
  assert.deepEqual(messages.at(-1), { kind: 'image', revision: art.revision, image })
  const savedArt = { revision: '2'.repeat(48), image }
  send({ ...saved(), art: savedArt })
  assert.equal(get('project-art').src, image)
  assert.equal(get('image-reset').disabled, false)
  send({ ...saved(), revision: 3 })
  assert.equal(get('project-art').src, image)
  get('image-reset').onclick()
  assert.deepEqual(messages.at(-1), { kind: 'image', revision: savedArt.revision, image: null })
  send({ ...saved(), revision: 4, art: null })
  assert.equal(get('studio').hidden, true)
  assert.equal(get('art-tools').hidden, true)
  assert.equal(get('project-art').src, undefined)
})

test('decoding an old image cannot submit it to a newly selected project', async () => {
  let finish
  const { get, send, messages } = client({
    badge: root => 'generated-' + root, thumbnail: () => new Promise(resolve => { finish = resolve }),
  })
  const art = { revision: '1'.repeat(48), image: null }
  send({ ...saved(), art })
  const decoding = get('image-input').onchange({ target: { files: [{}] } })
  send({ ...saved(), revision: 2, art: { ...art, revision: '2'.repeat(48) } })
  finish('data:image/png;base64,QUJD')
  await decoding
  assert.equal(messages.some(m => m.kind === 'image'), false)
  assert.match(get('art-status').textContent, /project changed/i)
})

function saved() {
  const role = (key, title) => ({ key, title, ref: '', source: 'Pi', state: 'Idle', detail: '' })
  const board = {
    version: 1, name: 'Coast', at: '2026-12-10T14:30:30Z', open: 0,
    sessions: [role('s' + '1'.repeat(24), 'Design'), role('s' + '2'.repeat(24), 'Design')],
    jobs: [], needs: [], jobOwners: {}, requestJobs: {},
  }
  return { kind: 'state', revision: 1, folder: 'Coast', terminals: [], error: '',
    status: { version: 1, tools: { pi: true }, resume: ['pi'], board } }
}

test('the workspace follows the editor only when no project finish is selected', () => {
  const {get,send}=client()
  const root=get('root'), state=saved()
  for (const [finish,want] of [['lightside','lightside'],['darkside','darkside'],['sw','standard'],
    ['custom-0000000000000000','standard'],['',''],[undefined,'']]) {
    send({...state,finish})
    assert.equal(root['data-theme'] || '',want)
  }
})

test('owners keep exact job links, show work first and allow search and reveal of other records', () => {
  const {ownerInfo}=require('../workspace.js')
  const {get,send,messages}=client()
  const state=saved()
  const board=state.status.board
  const [first,second]=board.sessions
  first.title=second.title='Session'
  const quiet={...first,key:'s'+'5'.repeat(24),title:'Backup'}
  const note={...first,key:'s'+'6'.repeat(24),title:'Tests',detail:'1 unread note'}
  board.sessions.unshift(quiet,note)
  board.jobs.push({...first,key:'j8',ref:'j8',title:'Choose a colour'})
  board.jobOwners.j8=second.key
  board.needs.push({...first,key:first.key+':a8',ref:'a8',title:'Question'})
  board.open=1
  const local={...state,status:{...state.status,live:true,owners:ownerInfo(board)}}
  const text=n=>[n.textContent,...n.children.map(text)].filter(Boolean).join(' ')
  const results=()=>text(get('results'))
  send(local)
  assert.match(results(),/Owner · Owner 2/)
  assert.equal(get('other').hidden,true)
  get('sessions').onclick()
  assert.equal(get('sessions').count.textContent,3)
  assert.match(results(),/Tests 1 unread note.*Owner 1 1 request.*Owner 2 1 open job/)
  assert.doesNotMatch(results(),/Backup/)
  assert.equal(get('other').textContent,'Show 1 other record')
  get('other').onclick()
  assert.match(results(),/Backup No visible work/)
  assert.equal(get('sessions').count.textContent,4)
  get('other').onclick()
  get('query').value='backup'
  get('query').oninput()
  assert.match(results(),/Backup/)
  assert.equal(get('other').hidden,true)
  get('query').value=''
  get('query').oninput()
  assert.doesNotMatch(results(),/Backup/)
  send({...local,revision:2,select:quiet.key})
  assert.match(text(get('detail')),/Backup.*No open jobs.*ownership unchanged/)
  assert.equal(get('other').textContent,'Hide 1 other record')
  get('resume').onclick()
  assert.deepEqual(messages.at(-1),{kind:'resume',revision:2})
  send({...state,revision:3})
  assert.equal(get('other').hidden,true)
  assert.match(results(),/Backup/)
  send({...local,revision:4})
  get('sessions').onclick()
  assert.doesNotMatch(results(),/Backup/)
})

test('empty owners are recoverable and a new note brings an owner back on refresh', () => {
  const {ownerInfo}=require('../workspace.js')
  const {get,send}=client()
  const state=saved(), board=state.status.board
  const update=revision=>send({...state,revision,status:{...state.status,live:true,owners:ownerInfo(board)}})
  update(1)
  get('sessions').onclick()
  assert.equal(get('other').textContent,'Show 2 other records')
  assert.match(get('results').children[0].textContent,/No owners with visible work/)
  board.sessions[0].detail='2 unread notes'
  update(2)
  assert.equal(get('sessions').count.textContent,1)
  assert.equal(get('other').textContent,'Show 1 other record')
  assert.equal(get('detail').hidden,false)
})

test('saved roles stay distinct from chat commands and repeated Explorer selections work', () => {
  assert.match(html, />Roles </)
  assert.match(html, />Start a chat in a terminal</)
  assert.match(html, />Continue a past chat in a terminal…</)
  assert.match(html, />Open terminals</)
  const { get, send } = client()
  const state = saved()
  const select = state.status.board.sessions[1].key
  const title = () => get('detail').children[1].textContent
  send({ ...state, select })
  assert.equal(title(), 'Design (2 of 2)')
  assert.equal(get('query').placeholder, 'Filter roles')
  get('results').children[0].onclick()
  assert.equal(title(), 'Design (1 of 2)')
  send({ ...state, select }) // duplicate delivery
  assert.equal(title(), 'Design (1 of 2)')
  send({ ...state, select, revision: 2 }) // explicit second click on the same role
  assert.equal(title(), 'Design (2 of 2)')
  get('query').value = '1 of 2'
  get('query').oninput()
  send({ ...state, revision: 3 })
  assert.equal(title(), 'Design (1 of 2)')
  send({ ...state, select, revision: 4 })
  assert.equal(get('query').value, '')
  assert.equal(title(), 'Design (2 of 2)')
})

test('role context and job links use the exact saved row, independent of the open terminal', () => {
  const { get, send, messages } = client()
  const state = saved()
  const board = state.status.board
  const [sender, owner] = board.sessions
  owner.source = 'Claude Code'
  state.terminals = [{ id: 7, label: 'Design', name: 'Codex', active: true }]
  const need = sender.key + ':a8'
  board.needs = [{ key: need, ref: 'a8', title: 'Which scale?', source: 'Design', state: 'Now', detail: '' }]
  board.open = 1
  board.jobs = ['j41', 'j42'].map(key => ({ key, ref: key, title: 'Map', source: 'Design', state: 'Build', detail: '' }))
  board.jobOwners.j41 = owner.key
  board.requestJobs[need] = 'j41'
  const text = node => [node.textContent, ...node.children.map(text)].filter(Boolean).join(' ')
  const detail = () => text(get('detail'))
  const follow = label => get('detail').children.find(n => n.className === 'linked' && text(n).includes(label)).onclick()
  send(state)
  assert.match(detail(), /Project role Design \(1 of 2\) Saved tool Pi Saved state Idle/)
  assert.doesNotMatch(detail(), /Codex|Open jobs/)
  follow('a8')
  assert.match(detail(), /Requested by Design \(1 of 2\).*Blocks j41 Map.*Owner · Design \(2 of 2\)/)
  follow('j41')
  assert.match(detail(), /Owner Design \(2 of 2\).*Requests a8.*From Design \(1 of 2\)/)
  follow('Design (2 of 2)')
  assert.match(detail(), /Saved tool Claude Code Saved state Idle.*Open jobs j41/)
  send({ ...state, revision: 2, select: 'j42' })
  assert.match(detail(), /No owner link · Design/)
  assert.doesNotMatch(detail(), /of 2/)
  assert.equal(get('detail').children.some(n => n.className === 'linked'), false)
  get('query').value = 'Design (2 of 2)'
  get('query').oninput()
  assert.equal(get('results').children.length, 1)
  assert.match(detail(), /j41 · Build/)
  assert.deepEqual(messages, [{ kind: 'ready' }])
  get('terminals').children[0].onclick()
  assert.deepEqual(messages[1], { kind: 'focus', revision: 2, id: 7 })
})

function controlled(policy = 'suggest') {
  const state = saved()
  const row = state.status.board.sessions[0].key
  const session = (key, label) => ({ kind: 'session', key, label })
  const binding = {
    policy, canChangePolicy: true, canHandoff: true,
    active: session('vaaaaaaaaaaaa', 'Pi · Map'),
    alternatives: [
      { ...session('vbbbbbbbbbbbb', 'Codex · Type'), approved: true, reason: 'Has the label layout.' },
      { ...session('vcccccccccccc', 'Claude Code · Print'), approved: false, reason: 'Has the print draft.' },
    ],
  }
  if (policy === 'suggest') binding.suggested = binding.alternatives[0].key
  state.roleControls = { version: 1, byRow: { [row]: binding } }
  return { state, binding, row }
}

const tree = node => [node, ...node.children.flatMap(tree)]
const content = node => tree(node).map(n => n.textContent).filter(Boolean).join(' ')
const actions = get => tree(get('detail')).filter(n => n.className === 'role-action')

test('only the bound saved row gets controls, without inferring a session from its name or source', () => {
  const { get, send, messages } = client()
  const { state } = controlled()
  send(saved())
  assert.match(content(get('detail')), /Role control unavailable/)
  assert.equal(actions(get).length, 0)
  send({ ...state, revision: 2 })
  assert.match(content(get('detail')), /Active session Pi · Map/)
  assert.match(content(get('detail')), /Suggested.*Codex · Type.*Has the label layout/)
  assert.doesNotMatch(content(get('detail')), /va{12}|vb{12}/)
  const old = actions(get)
  assert.equal(old.length, 4)
  get('results').children[1].onclick()
  assert.doesNotMatch(content(get('detail')), /Active session|Suggested/)
  old.forEach(b => b.onclick())
  send({ ...state, revision: 3, status: { ...state.status, live: true } })
  get('sessions').onclick()
  assert.doesNotMatch(content(get('detail')), /Role control|Active session/)
  assert.deepEqual(messages, [{ kind: 'ready' }])
})

test('handoff and policy requests are revision-bound review intents, never optimistic changes', () => {
  for (const policy of ['manual', 'suggest']) {
    const { get, send, messages } = client()
    const { state, binding, row } = controlled(policy)
    send(state)
    const old = actions(get)
    send({ ...state, revision: 2 })
    old.forEach(b => b.onclick())
    const handoff = actions(get).find(b => b.textContent === 'Review handoff')
    handoff.onclick()
    handoff.onclick()
    assert.deepEqual(messages.slice(1), [{ kind: 'roleHandoff', version: 1, revision: 2, row, target: binding.alternatives[0].key }])
    assert.match(content(get('detail')), /Active session Pi · Map/)
    send({ ...state, revision: 3 })
    actions(get).find(b => b.textContent === 'Review Automatic').onclick()
    assert.deepEqual(messages.at(-1), { kind: 'rolePolicy', version: 1, revision: 3, row, policy: 'automatic' })
    assert.equal(messages.length, 3)
  }
})

test('automatic shows the approved set and waits for writer handoff, with no automatic client action', () => {
  const { get, send, messages } = client()
  const { state, binding } = controlled('automatic')
  send(state)
  assert.match(content(get('detail')), /approved.*writer hands off/)
  assert.match(content(get('detail')), /Approved.*Codex · Type.*Outside list.*Claude Code · Print/)
  assert.deepEqual(actions(get).map(b => b.textContent), ['Review Manual', 'Review Suggest'])
  binding.canChangePolicy = false
  send({ ...state, revision: 2 })
  assert.equal(actions(get).length, 0)
  assert.deepEqual(messages, [{ kind: 'ready' }])
})

test('invalid role controls, helpers and ambiguous alternatives fall back to a plain saved record', () => {
  for (const mutate of [
    (b, s) => { s.roleControls.version = 2 },
    b => { b.policy = 'other' }, b => { b.active = null },
    b => { b.active.kind = 'helper' }, b => { b.alternatives[0].kind = 'helper' },
    b => { b.alternatives[0].key = b.active.key }, b => { b.suggested = b.active.key },
    b => { b.alternatives[1].label = b.active.label.toUpperCase() },
    b => { b.active.key = 'bad key' }, b => { b.canHandoff = 'yes' },
    b => { b.alternatives[1].approved = 1 }, b => { b.alternatives = null },
  ]) {
    const { get, send } = client()
    const { state, binding } = controlled()
    mutate(binding, state)
    send(state)
    assert.match(content(get('detail')), /Role control unavailable/)
    assert.equal(actions(get).length, 0)
  }
})

test('no approved list or review capability means no corresponding action', () => {
  const { get, send } = client()
  const { state, binding } = controlled('manual')
  binding.canHandoff = false
  binding.alternatives[0].approved = false
  send(state)
  assert.deepEqual(actions(get).map(b => b.textContent), ['Review Suggest'])
})

test('removing the binding or its automatic list revokes existing controls', () => {
  const { get, send, messages } = client()
  const { state, binding } = controlled('automatic')
  send(state)
  const old = actions(get)
  binding.alternatives[0].approved = false
  send({ ...state, revision: 2 })
  assert.match(content(get('detail')), /Role control unavailable/)
  send({ ...saved(), revision: 3 })
  old.forEach(b => b.onclick())
  assert.equal(actions(get).length, 0)
  assert.deepEqual(messages, [{ kind: 'ready' }])
})

test('live rows are labelled at read time and fallback never presents a saved publication as live', () => {
  const { get, send, messages } = client()
  const state = saved()
  send({ ...state, status:{...state.status, live:true, toggle:true} })
  assert.equal(get('heading').textContent, 'Local database')
  get('sessions').onclick()
  assert.equal(get('detail').children.some(n => n.className === 'role-facts'), false)
  assert.equal(get('switch').hidden, false)
  assert.match(get('published').textContent, /Read /)
  get('switch').onclick()
  assert.equal(messages.at(-1).kind,'switch')
  send({ ...state, revision:2, status:{...state.status, live:false, unavailable:true, toggle:false} })
  assert.equal(get('heading').textContent, 'Saved board')
  assert.equal(get('switch').hidden,true)
  assert.match(get('published').textContent, /Published /)
  assert.equal(get('notice').hidden,false)
})

test('the unavailable notice shows the host sentence as text, else the old sentence', () => {
  const { get, send } = client()
  const state = saved()
  const reason = 'Too many open jobs and asks to show here. Use the board in a terminal.'
  send({ ...state, status:{...state.status, live:false, unavailable:true, notice:reason} })
  assert.equal(get('notice').hidden,false)
  assert.equal(get('notice').textContent,reason)
  // An older host sends no sentence; a non-string or empty one is ignored.
  for (const [revision, notice] of [[2, undefined], [3, ''], [4, {html:'<b>x</b>'}], [5, 7]]) {
    send({ ...state, revision, status:{...state.status, live:false, unavailable:true, notice} })
    assert.equal(get('notice').textContent,'Local database unavailable. Refresh to retry. Check the project link if this continues.')
  }
  send({ ...state, revision:6, status:{...state.status, live:false, unavailable:false, notice:reason} })
  assert.equal(get('notice').hidden,true)
  assert.equal(get('notice').textContent,'')
})

test('publication age updates in place, retains UTC and clears on loss of the saved board', () => {
  const { get, send, advance } = client()
  const state = saved()
  send(state)
  assert.match(get('published').textContent, /2026-12-10 14:30 UTC/)
  advance(59)
  assert.equal(get('age').hidden, true)
  advance(2)
  assert.equal(get('age').textContent, '1h ago')
  assert.equal(get('age').hidden, false)
  advance(1440)
  assert.equal(get('age').textContent, '1d 1h ago')
  send({ ...state, revision: 2, status: null })
  advance(60)
  assert.equal(get('age').hidden, true)
  assert.equal(get('published').textContent, 'Unavailable')
})

test('Machine is explicit and sends only the latest revision, even without a saved board', () => {
  const { get, send, messages } = client()
  const state = saved()
  get('machine').onclick()
  send(state)
  send({ ...state, revision: 8, status: { ...state.status, board: null } })
  send({ ...state, revision: 3 })
  assert.deepEqual(messages, [{ kind: 'ready' }])
  assert.equal(get('machine').disabled, false)
  get('machine').onclick()
  assert.deepEqual(messages.slice(1), [{ kind: 'machine', revision: 8 }])
})

test('session choices stay native without a board and stale terminals cannot focus', () => {
  const { get, messages, send } = client()
  assert.deepEqual(messages, [{ kind: 'ready' }])
  const status = { version: 1, tools: { claude: true, pi: false, codex: false, agy: false }, resume: ['claude'], board: null }
  const state = { kind: 'state', revision: 2, folder: 'Coast', status, terminals: [
    { id: 7, label: '<img> sample', name: 'Claude Code', active: false },
  ], error: '' }
  send(state)
  const first = get('terminals').children[0]
  first.onclick()
  for (const id of ['new', 'resume', 'board', 'refresh', 'terminal']) get(id).onclick()
  send({ ...state, revision: 3, terminals: [], status: { ...status, resume: [] } })
  send(state)
  first.onclick()
  get('resume').onclick()
  get('new').onclick()
  assert.deepEqual(messages.slice(1), [
    { kind: 'focus', revision: 2, id: 7 },
    { kind: 'new', revision: 2 }, { kind: 'resume', revision: 2 },
    { kind: 'board', revision: 2 }, { kind: 'refresh', revision: 2 },
    { kind: 'new', revision: 3 },
  ])
})

test('handoffs form a separate first view with native chat buttons and no silent launch',()=>{
  const {get,send,messages}=client()
  const state=saved()
  const handoffs={apps:{claude:true},entries:[{slug:'coordinator',label:'Coordinator'},{slug:'dev',label:'Dev'}]}
  send({...state,handoffs})
  assert(!get('handoffs').hidden && get('work-view').hidden && get('terminal-view').hidden)
  assert(get('copy-brief').disabled && !get('go-claude').hidden)
  get('brief-list').children[0].onclick()
  assert.deepEqual(messages.at(-1),{kind:'readBrief',revision:1,slug:'coordinator'})
  const note={slug:'coordinator',text:'# Context\n\nCheck j5 and <img src="unknown">.'}
  send({...state,revision:2,select:'handoffs',handoffs:{...handoffs,active:note}})
  assert(!get('copy-brief').disabled)
  assert.match(JSON.stringify(get('brief-text').children),/Check j5/)
  get('copy-brief').onclick()
  assert.deepEqual(messages.at(-1),{kind:'copyBrief',slug:'coordinator',revision:2})
  get('go-claude').onclick()
  assert.deepEqual(messages.at(-1),{kind:'nativeView',tool:'claude',revision:2})
  get('show-work').onclick()
  assert(!get('work-view').hidden && get('handoffs').hidden)
  get('show-terminals').onclick()
  assert(!get('terminal-view').hidden && get('handoffs').hidden)
  get('show-roles').onclick()
  assert(!get('handoffs').hidden)
  send({...state,revision:3,select:state.status.board.sessions[0].key,handoffs:{...handoffs,active:note}})
  assert(!get('work-view').hidden && get('handoffs').hidden)
  send({...state,folder:'Other',revision:4})
  assert(get('handoffs').hidden)
  assert.equal(get('brief-text').children.length,0)
  assert.equal(get('brief-source').textContent,'')
  assert(get('copy-brief').disabled)
  assert(!get('work-view').hidden && !get('terminal-view').hidden)
  assert(!messages.some(m=>m.kind==='resume'||m.kind==='new'))
})

test('empty handoff command explains how to continue without opening a terminal',()=>{
  const {get,send,messages}=client()
  const state=saved()
  const handoffs={apps:{claude:true},entries:[]}
  send({...state,select:'handoffs',handoffs})
  assert(!get('brief-notice').hidden && !get('go-claude').hidden)
  assert.match(get('brief-notice').textContent,/No local role handoffs/)
  assert(get('copy-brief').disabled && get('handoffs').hidden)
  send({...state,revision:2,handoffs:{...handoffs,notice:'Handoffs unavailable.'}})
  assert.equal(get('brief-notice').textContent,'Handoffs unavailable.')
  assert(!messages.some(m=>m.kind==='resume'||m.kind==='new'))
})

test('a handoff heading cannot swallow the next line, and only local open jobs appear',()=>{
  const {get,send}=client()
  const state=saved()
  const ref='j47'
  state.status.board.jobs.push({key:ref,ref,title:'Check the workspace',source:'Dev',state:'Open',detail:'Review changes'})
  const handoffs={apps:{claude:false},entries:[{slug:'dev',label:'Dev'}],
    active:{slug:'dev',text:'# Dev\nLook at '+ref+' and j9999999.\n## Next\nVerify changes.'}}
  send({...state,handoffs})
  const parts=get('brief-text').children
  assert.deepEqual(parts.map(row=>row.textContent),['Dev','Look at '+ref+' and j9999999.','Next','Verify changes.'])
  assert(get('brief-jobs').hidden)
  assert.match(get('brief-source').textContent,/Saved board/)
  assert.doesNotMatch(get('brief-source').textContent,/Local jobs/)
  send({...state,revision:2,status:{...state.status,live:true},handoffs})
  assert.match(get('brief-source').textContent,/Local jobs .*1 open .*0 requests .*2026-12-10 14:30 UTC/)
  assert(!get('brief-jobs').hidden)
  assert.equal(get('brief-jobs').children.length,2)
  assert.equal(get('brief-jobs').children[1].textContent,ref)
  get('brief-jobs').children[1].onclick()
  assert(!get('work-view').hidden && get('handoffs').hidden)
  send({...state,revision:3,status:{...state.status,live:true},handoffs})
  assert(!get('work-view').hidden && get('handoffs').hidden)
})

test('a request names the asking chat, opens it through the host and offers no way to answer here', () => {
  const { get, send, messages } = client()
  const state = saved()
  const board = state.status.board
  const [asker, quiet] = board.sessions
  asker.title = 'Review'
  const need = asker.key + ':a8'
  const orphan = 's' + '9'.repeat(24) + ':a9'
  board.needs = [
    { key: need, ref: 'a8', title: 'Which scale?', source: 'Review', state: 'Now', detail: 'Pick one.' },
    { key: orphan, ref: 'a9', title: 'Which hill?', source: 'Gone', state: 'Now', detail: '' },
  ]
  board.open = 2
  const chats = () => tree(get('detail')).filter(n => n.className === 'chat-action')
  const fields = () => tree(get('detail')).filter(n => ['input', 'textarea', 'form'].includes(n.tagName))
  send({ ...state, select: need })
  assert(content(get('detail')).includes("Pick one. Answer in Review's chat. Nothing is answered on this page. Open Review's chat"))
  assert.equal(chats().length, 1)
  assert.equal(chats()[0].tagName, 'button')
  chats()[0].onclick()
  assert.deepEqual(messages.at(-1), { kind: 'chat', revision: 1, key: asker.key })
  assert.deepEqual(fields(), [])
  send({ ...state, revision: 2, select: orphan })
  assert(content(get('detail')).includes('Answer in the chat that asked. Nothing is answered on this page.'))
  assert.equal(chats().length, 0)
  assert.deepEqual(fields(), [])
  // A role with requests: the same button once, above its Requests list.
  send({ ...state, revision: 3, select: asker.key })
  const parts = get('detail').children
  const at = parts.findIndex(n => n.className === 'chat-action')
  assert.equal(chats().length, 1)
  assert.equal(parts[at + 1].textContent, 'Requests')
  parts[at].onclick()
  assert.deepEqual(messages.at(-1), { kind: 'chat', revision: 3, key: asker.key })
  send({ ...state, revision: 4, select: quiet.key })
  assert.equal(chats().length, 0)
  // A button left from a board that no longer holds its row posts nothing.
  send({ ...state, revision: 5, select: need })
  const stale = chats()[0]
  send({ ...state, revision: 6, status: { ...state.status, board: { ...board, sessions: [quiet] } } })
  const before = messages.length
  stale.onclick()
  assert.equal(messages.length, before)
})
