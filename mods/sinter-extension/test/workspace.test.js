'use strict'

const { test } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const fs = require('node:fs')
const { parse, args, bind } = require('../workspaceRuntime.js')
const { mount, markup, numbered } = require('../workspace.js')
const key = 's' + '1'.repeat(24)
const other = 's' + '2'.repeat(24)
const stamp = 'a'.repeat(64)
const board = {
  version: 1, name: 'Coast', at: '2026-12-12T14:20:00Z', open: 1,
  sessions: [key, other].map(key => ({ key, ref: '', title: 'Studio', state: 'Idle', source: 'Pi', detail: '<img src=x> & "a"' })),
  needs: [{ key: key + ':a4', ref: 'a4', title: 'Which hill?', state: 'Now', source: 'Studio', detail: 'Blocks j5.' }],
  jobs: [{ key: 'j5', ref: 'j5', title: 'Summit', state: 'Build', source: 'Studio', detail: 'Ready.' }],
  requestJobs: { [key + ':a4']: 'j5' }, jobOwners: { j5: other },
}
const data = (b = board) => ({
  version: 1, tools: { pi: true, claude: true, codex: true, agy: true },
  resume: ['pi', 'claude', 'codex'], board: b, project: stamp,
})

test('workspace package is one existing extension with an independent Explorer tree', () => {
  const p = JSON.parse(fs.readFileSync(path.join(__dirname, '../package.json')))
  assert.equal(p.publisher + '.' + p.name, 'sinter.sinter')
  assert.equal(p.contributes.views.explorer[0].id, 'sinter.sessions')
  assert.match(p.contributes.views.explorer[0].when, /isWorkspaceTrusted/)
  assert.equal(p.contributes.views.claudeBoard[0].id, 'claudeBoard.view')
  assert.equal(p.contributes.themes.length, 5)
  for (const command of ['new', 'resume', 'board', 'refresh', 'find', 'end', 'rename']) {
    assert(p.contributes.commands.some(row => row.command === 'sinter.workspace.' + command))
  }
})

test('the bridge accepts only the matching project data shape, never agent text as actions', () => {
  const raw = JSON.stringify(data())
  const parsed = parse(raw)
  assert.deepEqual(parsed, data())
  for (const change of [
    a => { a.project = 'wrong' },
    a => { a.resume.push('agy') },
    a => { a.tools.doThis = true },
    a => { a.linked = false; a.local = a.board },
    a => { a.linked = true; a.local = { ...a.board, at: '' } },
    a => { a.board.at = '' },
    a => { a.board.sessions.push(a.board.sessions[0]) },
    a => { a.board.sessions[0].title = 'Fake\ncommand' },
    a => { a.board.requestJobs[key + ':a4'] = 'j9' },
    a => { a.board.jobOwners.j5 = 'someone' },
  ]) {
    const a = JSON.parse(raw)
    change(a)
    assert.throws(() => parse(JSON.stringify(a)))
  }
  assert.deepEqual(args({ tool: 'pi', resume: false }, parsed), ['launch', 'pi', '--bound', stamp])
  assert.deepEqual(args({ tool: 'codex', resume: true }, parsed), ['launch', 'codex', '--resume', '--bound', stamp])
  assert.deepEqual(args({ tool: 'board', view: 'jobs' }, parsed),
    ['board', '--view', 'jobs', '--source', 'saved', '--bound', stamp])
  for (const tool of ['agy', '__proto__', 'npm', 'pi --prompt', 'board', '', null]) {
    assert.throws(() => args({ tool, resume: true }, parsed))
  }
  assert.throws(() => args({ tool: 'pi', resume: false }, { ...parsed, tools: {} }))
  assert.throws(() => args({ tool: 'board', view: 'needs' }, data(null)))
})

test('no untrusted, empty, parent, remote, virtual or multi-root fallback', () => {
  const folder = { uri: { scheme: 'file', fsPath: __dirname } }
  const env = { remoteName: undefined }
  const ws = { isTrusted: true, workspaceFolders: [folder] }
  if (process.platform === 'win32') assert.equal(bind({ env, workspace: ws }).root, __dirname)
  for (const override of [{isTrusted: false}, {workspaceFolders: []}, {workspaceFolders: [folder,folder]},
    {workspaceFile: {}}, {workspaceFolders: [{uri:{scheme:'file',fsPath:path.parse(__dirname).root}}]},
    {workspaceFolders:[{uri:{scheme:'virtual',fsPath:__dirname}}]}]) {
    assert.equal(bind({ env, workspace: {...ws, ...override} }), undefined)
  }
  assert.equal(bind({env:{ remoteName:'ssh-remote' },workspace:ws}),undefined)
})

test('stable duplicate labels and isolated content without host interpolation', () => {
  const names = numbered(board.sessions)
  const reversed = numbered([...board.sessions].reverse())
  assert.notEqual(names.get(key), names.get(other))
  assert.equal(names.get(key), reversed.get(key))
  const colliding = numbered([...board.sessions, {key:'s'+'0'.repeat(24),title:'Studio (1 of 2)'}])
  assert.equal(new Set(colliding.values()).size,3)
  const web = { asWebviewUri: u => 'vscode-resource:/' + path.basename(u.fsPath), cspSource:'vscode-resource:' }
  const html = markup({ Uri: { joinPath: (base, name) => ({fsPath:path.join(base,name)}) } }, web,
    path.join(__dirname,'../resources/workspace'))
  assert.match(html, /Content-Security-Policy/)
  assert.match(html, /default-src 'none'/)
  const nonce = html.match(/script-src 'nonce-([a-f0-9]{48})'/)[1]
  assert(html.includes('<script nonce="' + nonce + '"'))
  assert(!html.includes('{{') && !html.includes(key) && !html.includes('<img src=x>'))
  assert.doesNotMatch(html, /<iframe|<form|command:|<a /i)
})

const turn = () => new Promise(resolve => setImmediate(resolve))
const deferred = () => {
  let resolve
  const promise = new Promise(r => {resolve=r})
  return {promise,resolve}
}
function windowFixture() {
  class Events {
    listeners = new Set()
    event = fn => {
      this.listeners.add(fn)
      return {dispose:()=>this.listeners.delete(fn)}
    }
    fire = arg => {for (const fn of this.listeners) fn(arg)}
    dispose = () => this.listeners.clear()
  }
  const on = Object.fromEntries(['folder','close','active','focus','trust','visible','data','receive','dispose'].map(k=>[k,new Events()]))
  const scope = {root:'C:\\Fictional\\Ridge',folder:{uri:{fsPath:'C:\\Fictional\\Ridge'}}}
  const messages=[], tabs=[], pushes=[], commands=new Map(), windows=[]
  const fake = { scope, snapshot:data(), on, commands, messages,tabs,pushes,windows,confirm:false,inputs:0,reads:0 }
  let provider
  const context={ extensionUri:path.join(__dirname,'..'), subscriptions:[] }
  const view = {onDidChangeVisibility:on.visible.event,visible:true,dispose(){}}
  const v={
    EventEmitter:Events, TreeItem:class {constructor(label){this.label=label}}, ThemeIcon:class {},
    TreeItemCollapsibleState:{Expanded:2,Collapsed:1,None:0}, RelativePattern:class {},ViewColumn:{One:1},
    Uri:{joinPath(base,name,extra) {const value = path.join(base,name,...(extra ? [extra] : []));return extra ? value : {fsPath:value}}},
    workspace:{
      onDidGrantWorkspaceTrust:on.trust.event,
      onDidChangeWorkspaceFolders:on.folder.event,
      createFileSystemWatcher:()=>({onDidChange:on.data.event,onDidCreate:on.data.event,onDidDelete:on.data.event,
        dispose(){on.data.dispose()}}),
    },
    commands:{registerCommand:(name,fn)=>{commands.set(name,fn);return {dispose:()=>commands.delete(name)}}},
    window:{
      createTreeView:(name,options)=>{assert.equal(name,'sinter.sessions');provider=options.treeDataProvider;return view},
      onDidCloseTerminal:on.close.event,onDidChangeActiveTerminal:on.active.event,onDidChangeWindowState:on.focus.event,
      terminals:tabs,showWarningMessage:async (...args)=>{
        messages.push(args[0])
        if(args.length>1 && fake.confirm) return fake.endWait ? fake.endWait.promise : 'End terminal'
      },
      showInformationMessage:async msg => messages.push(msg),
      showInputBox:async()=>fake.label,
      showQuickPick:items=>{fake.inputs++;return fake.pick ? fake.pick(items) : Promise.resolve()},
      createTerminal:options=>{
        const session={options,shows:0,closed:0,name:options.name,show(){this.shows++},
          dispose(){ this.closed++;tabs.splice(tabs.indexOf(this),1);on.close.fire(this) }}
        tabs.push(session)
        return session
      },
      createWebviewPanel:(id,title,column,settings)=>{
        assert.equal(column,1)
        assert(!settings.enableCommandUris && !settings.enableForms && settings.localResourceRoots.length===1)
        const panel={
          title,webview:{
            cspSource:'vscode-resource:',asWebviewUri:u=>'vscode-resource:/'+path.basename(u.fsPath),
            postMessage:async s=>{pushes.push(s);return true},onDidReceiveMessage:on.receive.event,
          },onDidDispose:on.dispose.event,reveal(){},dispose(){on.dispose.fire()}
        }
        windows.push(panel)
        return panel
      },
    },
  }
  const client={
    bind:()=>fake.scope, current:bound=>bound===fake.scope,
    async read(bound,signal,expected) {
      assert.equal(bound,fake.scope)
      assert.ok(!signal.aborted)
      fake.reads++
      if (fake.read) return fake.read()
      if (expected!==undefined) assert.equal(expected,fake.snapshot.project)
      return fake.snapshot
    },
    terminal(bound,info,request,name) {
      assert.equal(bound,fake.scope)
      return {cwd:bound.root,name,args:args(request,info)}
    },
  }
  mount(v,context,client)
  fake.run=(name,...args)=>commands.get('sinter.workspace.'+name)(...args)
  fake.get=id=>provider.getChildren().find(row=>row.id===id)
  fake.item=row=>provider.getTreeItem(row)
  fake.done=()=>context.subscriptions.forEach(s=>s.dispose())
  return fake
}

test('database and publication views stay distinct and cannot reuse each other’s terminal', async () => {
  const a=windowFixture()
  const local={...board, jobs:[],jobOwners:{},requestJobs:{},needs:[],open:0}
  a.snapshot={...data(),local,linked:true}
  await a.run('refresh')
  await a.run('open')
  a.on.receive.fire({kind:'ready'})
  const localState=a.pushes.at(-1)
  assert.equal(localState.status.live,true)
  assert.equal(localState.status.board.jobs.length,0)
  assert.equal(a.get('jobs').children.length,0)
  await a.run('board')
  assert.ok(a.tabs[0].options.args.includes('live'))
  a.on.receive.fire({kind:'switch',revision:a.pushes.at(-1).revision})
  assert.equal(a.get('jobs').children[0].row.ref,'j5')
  assert.equal(a.pushes.at(-1).status.live,false)
  await a.run('board')
  assert.equal(a.tabs.length,2)
  assert.ok(a.tabs[1].options.args.includes('saved'))
  a.on.receive.fire({kind:'switch',revision:localState.revision})
  assert.equal(a.pushes.at(-1).status.live,false)
  a.on.receive.fire({kind:'switch',revision:a.pushes.at(-1).revision})
  a.snapshot={...data(),local:null,linked:true}
  await a.run('refresh')
  assert.equal(a.pushes.at(-1).status.live,false)
  assert.equal(a.pushes.at(-1).status.unavailable,true)
  assert.equal(a.pushes.at(-1).status.toggle,false)
  a.done()
})

test('a delayed database refresh cannot replay a selection or open a terminal on the other source', async () => {
  const a=windowFixture()
  a.snapshot={...data(),local:{...board, name:'Local'},linked:true}
  await a.run('refresh')
  const gate=deferred()
  a.read=()=>gate.promise
  const reading=a.run('refresh')
  const opening=a.run('board')
  await a.run('select',a.get('jobs').children[0])
  gate.resolve({...data(),linked:true,local:null})
  await Promise.all([reading,opening])
  a.on.receive.fire({kind:'ready'})
  assert.equal(a.pushes.at(-1).status.live,false)
  assert.equal(a.pushes.at(-1).select,undefined)
  assert.equal(a.tabs.length,0)
  await a.run('board')
  assert.equal(a.tabs.length,1)
  assert.ok(a.tabs[0].options.args.includes('saved'))
  a.done()
})

test('no start until a person chooses a native tool; open, focus and confirm end are handle scoped', async () => {
  const a=windowFixture()
  await turn()
  assert.deepEqual(a.tabs,[])
  assert.equal(a.get('sessions').children.length,2)
  await a.run('new',{tool:'claude'})
  assert.deepEqual(a.tabs,[])
  a.pick=items=>({...items[0]})
  await a.run('new')
  assert.deepEqual(a.tabs,[])
  a.pick=items=>items.find(x=>x.tool==='pi')
  await a.run('new')
  const first=a.tabs[0],entry=a.get('running').children[0]
  assert.deepEqual(first.options.args,['launch','pi','--bound',stamp])
  assert.equal(first.shows,1)
  await a.run('select',{...entry})
  assert.equal(first.shows,1)
  await a.run('select',entry)
  assert.equal(first.shows,2)
  await a.run('end',entry)
  assert.equal(first.closed,0)
  a.label='Studio'
  await a.run('rename',entry)
  assert.equal(a.get('running').children[0].label,'Studio')
  const foreign={name:first.name,dispose(){assert.fail('a matching name never confers ownership')}}
  a.tabs.push(foreign)
  a.confirm=true
  await a.run('end',a.get('running').children[0])
  assert.equal(first.closed,1)
  assert.deepEqual(a.tabs,[foreign])
  assert.equal(a.get('running'),undefined)
  a.done()
})

test('single overview, exact detail, picker scope, stale panel actions and terminal board reuse', async () => {
  const a=windowFixture()
  await turn()
  await a.run('open')
  a.on.receive.fire({kind:'ready'})
  let state=a.pushes.at(-1)
  assert.equal(state.folder,'Ridge')
  assert.equal(state.status.project,undefined)
  const previous=a.get('needs').children[0]
  await a.run('select',previous)
  assert.equal(a.windows.length,1)
  assert.equal(a.pushes.at(-1).select,key+':a4')
  state=a.pushes.at(-1)
  a.on.receive.fire({kind:'new',revision:state.revision-1})
  a.on.receive.fire({kind:'end',revision:state.revision,id:1})
  assert.equal(a.inputs,0)
  a.on.receive.fire({kind:'new',revision:state.revision,tool:'pi'})
  await turn()
  assert.equal(a.inputs,1)
  assert.equal(a.tabs.length,0)
  await a.run('board')
  await a.run('board')
  assert.equal(a.tabs.length,1)
  assert.equal(a.tabs[0].shows,2)
  state=a.pushes.at(-1)
  a.on.receive.fire({kind:'focus',revision:state.revision,id:state.terminals[0].id})
  assert.equal(a.tabs[0].shows,3)
  a.pick=items=>{assert.deepEqual(items.map(i=>i.tool),['pi','claude','codex']);return items[2]}
  await a.run('resume')
  assert.deepEqual(a.tabs[1].options.args,['launch','codex','--resume','--bound',stamp])
  assert.equal(a.item(previous).label,'Unavailable')
  a.done()
  assert.equal(a.tabs[1].closed,0)
})

test('late folder changes cancel a pending launch, close and stale load without affecting terminals', async () => {
  const a=windowFixture()
  await turn()
  a.pick=items=>items[0]
  await a.run('new')
  const kept=a.tabs[0]
  const wait=deferred(), close=deferred()
  a.pick=items=>wait.promise.then(()=>items[1])
  const launching=a.run('new')
  a.confirm=true
  a.endWait=close
  const ending=a.run('end',a.get('running').children[0])
  await turn()
  const gate=deferred()
  a.read=()=>gate.promise
  const refreshing=a.run('refresh')
  a.scope=undefined
  a.on.folder.fire()
  wait.resolve()
  close.resolve('End terminal')
  gate.resolve(data())
  await Promise.all([launching,ending,refreshing])
  assert.equal(a.tabs.length,1)
  assert.equal(kept.closed,0)
  assert.equal(a.get('running'),undefined)
  assert.equal(a.get('sessions'),undefined)
  a.done()
})

test('a newer read superseding post-picker verification cancels the start', async () => {
  const a=windowFixture()
  await turn()
  const first=deferred(),second=deferred()
  a.pick=items=>items[0]
  let count=0
  a.read=()=>++count===1?first.promise:second.promise
  const begin=a.run('new')
  await turn()
  assert.equal(count,1)
  const replacing=a.run('refresh')
  assert.equal(count,2)
  first.resolve(data())
  await begin
  second.resolve({ ...data(), tools:{ ...data().tools,pi:false } })
  await replacing
  assert.equal(a.tabs.length,0)
  a.done()
})

test('a renamed chat cannot collide with a later generated label or its close prompt', async () => {
  const a=windowFixture()
  await turn()
  a.pick=items=>items[0]
  await a.run('new')
  a.label='Ｐi   2'
  await a.run('rename',a.get('running').children[0])
  await a.run('new')
  const rows = a.get('running').children
  const normalized = s => s.normalize('NFKC').replace(/\s+/g,' ').trim().toLowerCase()
  assert.notEqual(normalized(rows[0].label),normalized(rows[1].label))
  await a.run('end',rows[0])
  assert.match(a.messages.at(-1), /Pi 1/)
  await a.run('end',rows[1])
  assert.match(a.messages.at(-1), /Pi 2/)
  assert.equal(a.tabs.length,2)
  a.done()
})

test('bad or absent board clears old rows without disabling independent new local sessions', async () => {
  const a=windowFixture()
  await turn()
  a.snapshot=data(null)
  await a.run('refresh')
  assert(!a.get('sessions'))
  await a.run('board')
  assert.equal(a.tabs.length,0)
  a.pick=items=>items[1]
  await a.run('new')
  assert.deepEqual(a.tabs[0].options.args,['launch','claude','--bound',stamp])
  a.done()
})
