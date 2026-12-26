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

test('the Sinter Activity Bar view and the secondary board have independent entry points', () => {
  const p = JSON.parse(fs.readFileSync(path.join(__dirname, '../package.json')))
  assert.equal(p.publisher + '.' + p.name, 'sinter.sinter')
  const {views, viewsContainers, menus} = p.contributes
  assert.deepEqual(viewsContainers.activitybar, [{id:'sinter', title:'Sinter', icon:'resources/necks-mono.svg'}])
  assert.equal(viewsContainers.secondarySidebar[0].id, 'claudeBoard')
  assert.equal(views.sinter[0].id, 'sinter.sessions')
  assert.equal(views.sinter[0].when, 'isWindows && isWorkspaceTrusted && !remoteName && workspaceFolderCount == 1 && !virtualWorkspace')
  assert.equal(Object.values(views).flat().filter(v => v.id === 'sinter.sessions').length, 1)
  const open = menus['view/title'].filter(m => m.command === 'sinter.workspace.open')
  assert.equal(open.length, 2)
  assert(open.some(m => m.when === 'view == claudeBoard.view && ' + views.sinter[0].when &&
    m.group.startsWith('navigation')))
  assert(open.some(m => m.when === 'view == sinter.sessions'))
  assert.equal(p.contributes.views.claudeBoard[0].id, 'claudeBoard.view')
  const title = id => p.contributes.commands.find(c=>c.command==='sinter.workspace.'+id).title
  assert.equal(title('new'),'Start a Chat in a Terminal')
  assert.equal(title('resume'),'Continue a Past Chat in a Terminal…')
  assert(!JSON.stringify(p.contributes).includes('sinter.workspace.codex'))
  const {themes} = require('../../build/palette.json')
  assert.deepEqual(Object.keys(themes), ['sinter','light','dark','orbit','sw','lightside','darkside'])
  assert.deepEqual(p.contributes.themes.map(t=>t.label),
    Object.entries(themes).map(([k,t]) => k === 'sinter' ? t.label : 'Sinter ' + t.label))
  for (const command of ['new', 'resume', 'continue', 'claude', 'board', 'refresh', 'find', 'end', 'rename']) {
    assert(p.contributes.commands.some(row => row.command === 'sinter.workspace.' + command))
  }
})

test('every workspace command in the Command Palette is gated to the local Windows window the view needs', () => {
  const p = JSON.parse(fs.readFileSync(path.join(__dirname, '../package.json')))
  const viewWhen = p.contributes.views.sinter[0].when
  const palette = p.contributes.menus.commandPalette
  const commands = p.contributes.commands.map(c => c.command).filter(c => c.startsWith('sinter.workspace.'))
  assert(commands.length > 0)
  for (const command of commands) {
    const entries = palette.filter(m => m.command === command)
    assert.equal(entries.length, 1, command)
    const when = entries[0].when
    // New Project also runs in an empty window; End and Rename act on a list row only.
    if (command === 'sinter.workspace.project') assert.equal(when, viewWhen.replace('workspaceFolderCount == 1', 'workspaceFolderCount <= 1'))
    else if (command === 'sinter.workspace.end' || command === 'sinter.workspace.rename') assert.equal(when, 'false')
    else assert.equal(when, viewWhen, command)
  }
})

test('the start Python is the newest 3.13 or later per user, then for all users, else a reason naming Python', () => {
  const { findPython, pythonMissing } = require('../workspaceRuntime.js')
  const win = (...parts) => parts.join(path.win32.sep)
  const local = win('C:', 'Users', 'Fictional', 'AppData', 'Local'), programs = win('C:', 'Program Files')
  const env = { LOCALAPPDATA: local, ProgramFiles: programs, PATH: win('C:', 'Elsewhere') }
  const user = win(local, 'Programs', 'Python')
  const folders = { [user]: ['Python312', 'Python313', 'Python314', 'Python314t', 'Launcher'], [programs]: ['Python313', 'Common Files'] }
  const present = new Set([win(user, 'Python313', 'python.exe'), win(user, 'Python314', 'python.exe'), win(programs, 'Python313', 'python.exe')])
  const listed = [], checked = []
  const files = {
    list(folder) {
      listed.push(folder)
      if (!folders[folder]) throw Object.assign(new Error('missing'), { code: 'ENOENT' })
      return folders[folder]
    },
    check(file) {
      checked.push(file)
      if (!present.has(file)) throw Object.assign(new Error('missing'), { code: 'ENOENT' })
    },
  }
  assert.deepEqual(findPython(env, files), { python: win(user, 'Python314', 'python.exe') })
  present.delete(win(user, 'Python314', 'python.exe'))
  assert.deepEqual(findPython(env, files), { python: win(user, 'Python313', 'python.exe') })
  present.delete(win(user, 'Python313', 'python.exe'))
  assert.deepEqual(findPython(env, files), { python: win(programs, 'Python313', 'python.exe') })
  delete folders[user]
  assert.deepEqual(findPython(env, files), { python: win(programs, 'Python313', 'python.exe') })
  present.clear()
  assert.deepEqual(findPython(env, files), { reason: pythonMissing })
  assert(pythonMissing.startsWith('Python 3.13 or newer was not found'))
  assert(listed.length > 0 && listed.every(folder => folder === user || folder === programs || folder === win(local, 'Python')))
  assert(checked.every(file => !file.includes('Python312') && !file.includes('Python314t') && !file.includes('Elsewhere')))
  listed.length = 0
  for (const bad of [{}, { LOCALAPPDATA: 'AppData', ProgramFiles: win('', '', 'server', 'share') },
    { LOCALAPPDATA: win('C:', 'Users', '..', 'Other') }])
    assert.deepEqual(findPython(bad, files), { reason: pythonMissing })
  assert.deepEqual(listed, [])
})

test('a Python that exists but fails the stamp check is told apart from a missing one', () => {
  const { findPython, pythonMissing, pythonUnusable, failureText } = require('../workspaceRuntime.js')
  const win = (...parts) => parts.join(path.win32.sep)
  const local = win('C:', 'Users', 'Fictional', 'AppData', 'Local'), programs = win('C:', 'Program Files')
  const user = win(local, 'Programs', 'Python')
  const linked = win(user, 'Python314', 'python.exe')
  const files = {
    list(folder) {
      if (folder !== user) throw Object.assign(new Error('missing'), { code: 'ENOENT' })
      return ['Python313', 'Python314']
    },
    check(file) {
      if (file === linked) throw new Error('Workspace unavailable') // the stamp check's refusal
      throw Object.assign(new Error('missing'), { code: 'ENOENT' })
    },
  }
  const env = { LOCALAPPDATA: local, ProgramFiles: programs }
  assert.deepEqual(findPython(env, files), { reason: pythonUnusable })
  assert.equal(pythonUnusable, 'Python was found but cannot be used from this location (linked or redirected folder).')
  assert.notEqual(pythonUnusable, pythonMissing)
  assert.equal(failureText(new Error(pythonUnusable), 'general'), pythonUnusable)
  assert.equal(failureText(new Error(pythonMissing), 'general'), pythonMissing)
  assert.equal(failureText(new Error('other'), 'general'), 'general')
})

test('the start Python also comes from the Python install manager, after both installer folders, host architecture first', () => {
  const { findPython, pythonMissing } = require('../workspaceRuntime.js')
  const win = (...parts) => parts.join(path.win32.sep)
  const local = win('C:', 'Users', 'Fictional', 'AppData', 'Local'), programs = win('C:', 'Program Files')
  const user = win(local, 'Programs', 'Python'), manager = win(local, 'Python')
  // A python.exe exists in every folder listed: the check refuses only one whose folder is absent.
  const lookup = (folders, arch) => findPython({ LOCALAPPDATA: local, ProgramFiles: programs }, {
    list(folder) {
      if (!folders[folder]) throw Object.assign(new Error('missing'), { code: 'ENOENT' })
      return folders[folder]
    },
    check(file) {
      const folder = path.win32.dirname(file)
      if (!folders[path.win32.dirname(folder)]?.includes(path.win32.basename(folder)))
        throw Object.assign(new Error('absent'), { code: 'ENOENT' })
    },
  }, arch)
  const odd = ['bin', '_cache', 'pythoncore-3.12-64', 'pythoncore-3.14t-64', 'pythoncore-3.14', 'Python3.14', 'pythoncore-3.14-64.old']
  assert.deepEqual(lookup({ [manager]: [...odd, 'pythoncore-3.14-64'] }, 'x64'), { python: win(manager, 'pythoncore-3.14-64', 'python.exe') })
  assert.deepEqual(lookup({ [manager]: odd }, 'x64'), { reason: pythonMissing })
  assert.deepEqual(lookup({ [user]: ['Python313'], [manager]: ['pythoncore-3.14-64'] }, 'x64'), { python: win(user, 'Python313', 'python.exe') })
  assert.deepEqual(lookup({ [programs]: ['Python313'], [manager]: ['pythoncore-3.14-64'] }, 'x64'), { python: win(programs, 'Python313', 'python.exe') })
  const both = ['pythoncore-3.14-32', 'pythoncore-3.14-arm64', 'pythoncore-3.14-64', 'pythoncore-3.13-64']
  assert.deepEqual(lookup({ [manager]: both }, 'x64'), { python: win(manager, 'pythoncore-3.14-64', 'python.exe') })
  assert.deepEqual(lookup({ [manager]: both }, 'ia32'), { python: win(manager, 'pythoncore-3.14-32', 'python.exe') })
  assert.deepEqual(lookup({ [manager]: both }, 'arm64'), { python: win(manager, 'pythoncore-3.14-arm64', 'python.exe') })
  assert.deepEqual(lookup({ [manager]: ['pythoncore-3.13-64', 'pythoncore-3.14-32'] }, 'x64'), { python: win(manager, 'pythoncore-3.14-32', 'python.exe') })
  // A build the host cannot run is never chosen: x64 skips arm64, ia32 runs only 32-bit, arm64 falls back to x64 then 32-bit.
  assert.deepEqual(lookup({ [user]: ['Python313-arm64'] }, 'x64'), { reason: pythonMissing })
  assert.deepEqual(lookup({ [user]: ['Python314-arm64', 'Python313'] }, 'x64'), { python: win(user, 'Python313', 'python.exe') })
  assert.deepEqual(lookup({ [user]: ['Python314-arm64'], [programs]: ['Python313'] }, 'x64'), { python: win(programs, 'Python313', 'python.exe') })
  assert.deepEqual(lookup({ [user]: ['Python314', 'Python314-arm64'], [programs]: ['Python313-32'] }, 'ia32'), { python: win(programs, 'Python313-32', 'python.exe') })
  assert.deepEqual(lookup({ [user]: ['Python314-32', 'Python314'] }, 'arm64'), { python: win(user, 'Python314', 'python.exe') })
  assert.deepEqual(lookup({ [user]: ['Python314-32'] }, 'arm64'), { python: win(user, 'Python314-32', 'python.exe') })
  assert.deepEqual(lookup({ [user]: ['Python313-32', 'Python313'] }, 'x64'), { python: win(user, 'Python313', 'python.exe') })
  assert.deepEqual(lookup({ [user]: ['Python313', 'Python313-arm64'] }, 'arm64'), { python: win(user, 'Python313-arm64', 'python.exe') })
  assert.deepEqual(lookup({ [user]: ['Python313-64', 'Python313-x64', 'Python313-arm64.bak'] }, 'x64'), { reason: pythonMissing })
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

test('the bridge keeps only known link states and local reasons, dropping anything else', () => {
  for (const linkState of ['none', 'ok', 'broken']) {
    for (const localReason of ['row-bound', 'no-session-here', null]) {
      const parsed = parse(JSON.stringify({ ...data(), linked: true, local: null, linkState, localReason }))
      assert.equal(parsed.linkState, linkState)
      assert.equal(parsed.localReason, localReason)
    }
  }
  // An older or newer core never breaks the panel: unknown values read as absent.
  for (const odd of ['x; DROP', 'Broken', '', 7, true, ['row-bound'], { code: 'row-bound' }, '__proto__']) {
    const parsed = parse(JSON.stringify({ ...data(), linked: true, local: null, linkState: odd, localReason: odd }))
    assert.equal('linkState' in parsed, false)
    assert.equal('localReason' in parsed, false)
  }
  const old = parse(JSON.stringify(data()))
  assert.equal('linkState' in old || 'localReason' in old, false)
})

test('the unavailable sentence is fixed text chosen by the cause, never core text', () => {
  const { unavailableText } = require('../workspaceReasons.js')
  const base = { ...data(), linked: true, local: null }
  const retry = 'Local database unavailable. Refresh to retry.'
  assert.equal(unavailableText({ ...base, linkState: 'broken', localReason: 'row-bound' }),
    'Project link is broken. Set up the project again, then refresh.')
  assert.equal(unavailableText({ ...base, linkState: 'ok', localReason: 'row-bound' }),
    'Too many open jobs and asks to show here. Use the board in a terminal.')
  assert.equal(unavailableText({ ...base, linkState: 'ok', localReason: 'no-session-here' }),
    'No session has run in this folder yet. Start one, then refresh.')
  assert.equal(unavailableText({ ...base, linkState: 'ok', localReason: null }), retry)
  assert.equal(unavailableText(base), retry)
  assert.equal(unavailableText({ ...base, localReason: 'x; DROP' }), retry)
  assert.equal(unavailableText(undefined), retry)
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
// Timers run only when a test advances this clock: no real waits.
function fakeClock() {
  let now=0, timers=[]
  return {
    now:()=>now,
    set(run,ms) {const timer={at:now+ms,run};timers.push(timer);return timer},
    clear(timer) {timers=timers.filter(t=>t!==timer)},
    get pending() {return timers.length},
    async advance(ms) {
      const end=now+ms
      for (let due; (due=timers.filter(t=>t.at<=end).sort((x,y)=>x.at-y.at)[0]);) {
        timers=timers.filter(t=>t!==due)
        now=due.at
        due.run()
        await turn()
      }
      now=end
      await turn()
    },
  }
}
function windowFixture(openChat, {hidden=false}={}) {
  class Events {
    listeners = new Set()
    event = fn => {
      this.listeners.add(fn)
      return {dispose:()=>this.listeners.delete(fn)}
    }
    fire = arg => {for (const fn of this.listeners) fn(arg)}
    dispose = () => this.listeners.clear()
  }
  const on = Object.fromEntries(['folder','close','active','focus','trust','visible','data','receive','dispose','panelVisible'].map(k=>[k,new Events()]))
  const scope = {root:'C:\\Fictional\\Ridge',folder:{uri:{fsPath:'C:\\Fictional\\Ridge'}}}
  const messages=[], tabs=[], pushes=[], commands=new Map(), windows=[]
  const fake = { scope, snapshot:data(), on, commands, messages,tabs,pushes,windows,confirm:false,inputs:0,reads:0,clock:fakeClock() }
  let provider
  const context={ extensionUri:path.join(__dirname,'..'), subscriptions:[] }
  const view = {onDidChangeVisibility:on.visible.event,visible:!hidden,dispose(){}}
  fake.view=view
  fake.show=visible=>{view.visible=visible;on.visible.fire({visible})}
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
          title,active:true,visible:true,webview:{
            cspSource:'vscode-resource:',asWebviewUri:u=>'vscode-resource:/'+path.basename(u.fsPath),
            postMessage:async s=>{pushes.push(s);return true},onDidReceiveMessage:on.receive.event,
          },onDidDispose:on.dispose.event,onDidChangeViewState:on.panelVisible.event,reveal(){},dispose(){on.dispose.fire()}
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
  fake.window=v.window
  fake.host=v
  mount(v,context,client,openChat,fake.clock)
  fake.run=(name,...args)=>commands.get('sinter.workspace.'+name)(...args)
  fake.get=id=>provider.getChildren().find(row=>row.id===id)
  fake.item=row=>provider.getTreeItem(row)
  fake.done=()=>context.subscriptions.forEach(s=>s.dispose())
  return fake
}

test('mount takes the host, context, client, chat opener and clock only', () => {
  assert.equal(mount.length, 5)
})

test('the sidebar opens a clearly named workspace or the studio without starting a terminal', async () => {
  for (const root of ['Ridge', 'Sinter', 'sinter']) {
    const a = windowFixture()
    a.scope.root = path.join('C:\\Fictional', root)
    await a.run('refresh')
    const home = a.item(a.get('home'))
    assert.equal(home.label, 'Open Workspace')
    assert.equal(home.command.command, 'sinter.workspace.open')
    assert.equal(a.item(a.get('studio')).command.command, 'sinter.workspace.studio')
    await a.commands.get(home.command.command)()
    await a.run('open')
    assert.equal(a.windows.length, 1)
    assert.equal(a.windows[0].title, root === 'Ridge' ? 'Sinter Workspace · Ridge' : 'Sinter Workspace')
    assert.equal(a.tabs.length, 0)
    a.done()
  }
})

test('Needs you in the sidebar prints the published count and says how many it does not list', async () => {
  const a=windowFixture()
  const outside={key:other+':stuck',ref:'',title:'(outside, unverified) "Which <b>trail</b>?"',state:'Open',source:'Scout',detail:''}
  a.snapshot={...data(),board:{...board,open:4,needs:[...board.needs,outside]}}
  await a.run('refresh')
  const needs=a.get('needs')
  assert.deepEqual([needs.label,needs.description],['Needs you','4'])
  assert.deepEqual(needs.children.slice(1).map(entry=>entry.label),[outside.title,'2 more: see the board page'])
  assert.deepEqual(parse(JSON.stringify(a.snapshot)).board.needs[1],outside)
  a.snapshot={...data(),local:{...board,open:3},linked:true}
  await a.run('refresh')
  assert.deepEqual([a.get('needs').label,a.get('needs').description],['Recorded requests','1'])
  a.done()
})

test('the sidebar keeps work first and retains a separate searchable list of older records', async () => {
  const a=windowFixture()
  const [first, second]=board.sessions.map(row=>({...row,title:'Session',detail:''}))
  const note={...first,key:'s'+'3'.repeat(24),title:'Tests',detail:'1 unread note'}
  const empty={...first,key:'s'+'4'.repeat(24)}
  const local={...board,sessions:[empty,second,note,first]}
  a.snapshot={...data(),local,linked:true}
  await a.run('refresh')
  await a.run('open')
  a.on.receive.fire({kind:'ready'})
  const seen=a.pushes.at(-1).status
  assert.equal(seen.live,true)
  assert.equal(seen.board.sessions.length,4)
  assert.equal(seen.owners[first.key].summary,'1 request')
  assert.equal(seen.owners[second.key].summary,'1 open job')
  assert.equal(seen.owners[note.key].summary,'1 unread note')
  assert.equal(seen.owners[empty.key].work,false)
  assert.equal(a.get('sessions').description,'3')
  assert.deepEqual(a.get('sessions').children.map(item=>item.label),['Owner 2','Tests','Owner 1'])
  assert.equal(a.get('other').description,'1')
  const child=a.get('other').children[0]
  assert.equal(child.label,'Owner 3')
  assert.equal(a.item(child).command.command,'sinter.workspace.select')
  await a.run('select',child)
  assert.equal(a.pushes.at(-1).select,empty.key)
  assert.equal(a.tabs.length,0)
  a.on.receive.fire({kind:'switch',revision:a.pushes.at(-1).revision})
  assert.equal(a.pushes.at(-1).status.owners,undefined)
  assert.equal(a.get('other'),undefined)
  assert.equal(a.get('sessions').children.length,2)
  assert.equal(a.item(child).label,'Unavailable')
  assert.deepEqual(local.sessions,[empty,second,note,first])
  a.done()
})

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
  // The page's notice gets the same sentence as the view message: one source of text.
  assert.equal(a.pushes.at(-1).status.notice,'Local database unavailable. Refresh to retry.')
  a.snapshot={...data(),local:null,linked:true,linkState:'ok',localReason:'row-bound'}
  await a.run('refresh')
  assert.equal(a.pushes.at(-1).status.notice,'Too many open jobs and asks to show here. Use the board in a terminal.')
  assert.equal(a.pushes.at(-1).status.notice,a.view.message)
  a.snapshot={...data(),local:board,linked:true,linkState:'ok'}
  await a.run('refresh')
  assert.equal(a.pushes.at(-1).status.notice,'')
  a.done()
})

test('the panel says why the local database view is unavailable', async () => {
  const a=windowFixture()
  const cases=[
    [{}, 'Local database unavailable. Refresh to retry.'],
    [{linkState:'broken'}, 'Project link is broken. Set up the project again, then refresh.'],
    [{linkState:'ok',localReason:'row-bound'}, 'Too many open jobs and asks to show here. Use the board in a terminal.'],
    [{linkState:'ok',localReason:'no-session-here'}, 'No session has run in this folder yet. Start one, then refresh.'],
  ]
  for (const [extra,text] of cases) {
    a.snapshot={...data(),local:null,linked:true,...extra}
    await a.run('refresh')
    assert.equal(a.view.message,text)
  }
  a.snapshot={...data(),local:board,linked:true,linkState:'ok'}
  await a.run('refresh')
  assert.equal(a.view.message,undefined)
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
  assert.equal(first.options.env.NoDefaultCurrentDirectoryInExePath,'1')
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

test('the workspace view names a missing Python and keeps the general message for other failures', async () => {
  const { pythonMissing } = require('../workspaceRuntime.js')
  const a=windowFixture()
  await turn()
  a.read=()=>Promise.reject(new Error(pythonMissing))
  await a.run('refresh')
  assert.equal(a.get('none').label,pythonMissing)
  a.read=()=>Promise.reject(new Error('Workspace unavailable'))
  await a.run('refresh')
  assert(a.get('none').label.startsWith('Cannot read this workspace.'))
  assert(!a.get('none').label.includes('3.13')) // any accepted Python version, not one
  a.done()
})

test('handoffs in one project can be reviewed and copied but cannot transfer a role or start a chat', {skip:process.platform!=='win32'},async t=>{
  const root=fs.mkdtempSync(path.join(require('node:os').tmpdir(),'continuity-'))
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}))
  const d=path.join(root,'temp/sinter-resume')
  fs.mkdirSync(d,{recursive:true})
  fs.writeFileSync(path.join(d,'README.md'),'Role index')
  const file=path.join(d,'coordinator.md')
  fs.writeFileSync(file,'# Latest handoff\nReview j5. Avoid $(command).')
  const w=windowFixture(), copied=[], routed=[]
  t.after(w.done)
  w.scope.root=root
  w.scope.folder.uri.fsPath=root
  w.scope.stamp=require('../workspaceRuntime.js').stamp(root)
  const installed={'anthropic.claude-code':{views:{'claude-sessions-sidebar':[{id:'claudeVSCodeSessionsList'}]}},
    'openai.chatgpt':{commands:[{command:'chatgpt.openSidebar'}]}}
  w.host.extensions={getExtension:id=>installed[id]&&{id,packageJSON:{contributes:installed[id]}}}
  w.host.env={clipboard:{writeText:async s=>copied.push(s)}}
  w.host.commands.executeCommand=async (...args)=>routed.push(args)
  await w.run('refresh')
  const group=w.get('handoffs')
  assert.equal(group.children.length,1)
  // The Codex extension is installed, yet only the Claude link and command remain.
  assert.equal(w.get('claude').label,'Claude sessions')
  assert.equal(w.get('codex'),undefined)
  assert.throws(()=>w.run('codex'),TypeError)
  assert.equal(w.get('new').label,'Start a chat in a terminal')
  assert.equal(w.get('resume').label,'Continue a past chat in a terminal…')
  assert.equal(group.children[0].label,'Coordinator')
  await w.run('open')
  w.on.receive.fire({kind:'ready'})
  const before=w.pushes.at(-1)
  assert(!JSON.stringify(before).includes('Latest handoff'))
  assert(!JSON.stringify(before).includes(root))
  assert.equal(before.handoffs.entries[0].slug,'coordinator')
  assert(!before.handoffs.active)
  assert.deepEqual(before.handoffs.apps,{claude:true})
  const input=(kind,body={},revision=w.pushes.at(-1).revision)=>w.on.receive.fire({kind,revision,...body})
  input('copyBrief',{slug:'coordinator'})
  input('readBrief',{slug:'../unsafe'})
  input('readBrief',{slug:'coordinator',extra:1})
  assert(!w.pushes.at(-1).handoffs.active)
  // A tree click during a normal refresh should still open the same unchanged note.
  const gate=deferred()
  w.read=()=>gate.promise
  const pending=w.run('refresh')
  const click=w.run('select',group.children[0])
  assert(!w.pushes.at(-1).handoffs.active)
  gate.resolve(w.snapshot)
  await Promise.all([pending,click])
  w.read=undefined
  const after=w.pushes.at(-1)
  assert.match(after.handoffs.active.text,/Latest handoff/)
  assert.equal(after.select,'handoffs')
  assert.equal(w.windows.length,1)
  input('copyBrief',{slug:'coordinator'},before.revision)
  input('copyBrief',{slug:'coordinator',text:'extra'})
  input('copyBrief',{slug:'design'})
  input('nativeView',{tool:'claude',id:'unsafe'})
  input('nativeView',{tool:'claude'},before.revision)
  assert.deepEqual([copied.length,routed.length],[0,0])
  input('copyBrief',{slug:'coordinator'})
  await new Promise(resolve=>setImmediate(resolve))
  assert.equal(copied.length,1)
  assert.match(copied[0],/temp\/sinter-resume\/coordinator\.md/)
  assert(!copied[0].includes('Latest handoff'))
  assert.deepEqual(routed,[])
  input('nativeView',{tool:'claude'})
  await new Promise(resolve=>setImmediate(resolve))
  assert.deepEqual(routed,[['workbench.view.extension.claude-sessions-sidebar']])
  assert.deepEqual(w.tabs,[])
  fs.writeFileSync(file,'This is a different note.')
  input('copyBrief',{slug:'coordinator'})
  await new Promise(resolve=>setImmediate(resolve))
  assert.equal(copied.length,1)
  assert(!w.pushes.at(-1).handoffs.active)
  await w.run('refresh')
  await w.run('select',group.children[0])
  assert(!w.pushes.at(-1).handoffs.active)
  input('readBrief',{slug:'coordinator'})
  assert.match(w.pushes.at(-1).handoffs.active.text,/different note/)
  w.windows[0].dispose()
  fs.writeFileSync(file,'The note was replaced while closed.')
  await w.run('continue')
  w.on.receive.fire({kind:'ready'})
  assert.equal(w.windows.length,2)
  assert(!w.pushes.at(-1).handoffs.active)
  assert(!JSON.stringify(w.pushes.at(-1)).includes('different note'))
  input('readBrief',{slug:'coordinator'})
  assert.match(w.pushes.at(-1).handoffs.active.text,/replaced while closed/)
  fs.writeFileSync(file,'Now replaced while hidden.')
  w.on.panelVisible.fire({webviewPanel:w.windows[1]})
  assert(!w.pushes.at(-1).handoffs.active)
  assert.match(w.pushes.at(-1).handoffs.notice,/changed/)
  await w.run('select',w.get('handoffs').children[0])
  assert.match(w.pushes.at(-1).handoffs.active.text,/while hidden/)
  fs.writeFileSync(file,'Now replaced while visible.')
  await w.run('continue')
  assert(!w.pushes.at(-1).handoffs.active)
  input('readBrief',{slug:'coordinator'})
  assert.match(w.pushes.at(-1).handoffs.active.text,/while visible/)
  const reads=w.reads
  fs.writeFileSync(file,'A new specialist update just arrived.')
  w.on.data.fire()
  assert(!w.pushes.at(-1).handoffs.active)
  assert.equal(w.reads,reads)
  assert(!JSON.stringify(w.pushes.at(-1)).includes('new specialist update'))
  input('readBrief',{slug:'coordinator'})
  assert.match(w.pushes.at(-1).handoffs.active.text,/specialist update/)
  const revision=w.pushes.at(-1).revision
  w.scope=undefined
  w.on.folder.fire()
  input('nativeView',{tool:'claude'},revision)
  input('copyBrief',{slug:'coordinator'},revision)
  assert.equal(copied.length,1)
  assert.equal(routed.length,1)
  assert.equal(w.tabs.length,0)
})

test('a chat request names only a role row on the page and hands its title and source to the opener', async () => {
  const opened=[], statuses=[]
  const roles=[{...board.sessions[0],title:'Review',source:'Claude Code'},board.sessions[1]]
  const a=windowFixture((title,source)=>{opened.push([title,source]);return source==='Claude Code'})
  a.window.setStatusBarMessage=(text,ms)=>{statuses.push([text,ms])}
  a.snapshot=data({...board,sessions:roles})
  await a.run('refresh')
  await a.run('open')
  a.on.receive.fire({kind:'ready'})
  const revision=a.pushes.at(-1).revision
  const ask=(body,at=revision)=>a.on.receive.fire({kind:'chat',revision:at,...body})
  ask({key,extra:1})
  ask({key},revision-1)
  ask({key:'s'+'9'.repeat(24)})
  ask({key:'j5'})
  ask({key:key+':a4'})
  ask({id:key})
  assert.deepEqual(opened,[])
  assert.deepEqual(statuses,[])
  ask({key},a.pushes.at(-1).revision)
  assert.deepEqual(opened,[['Review','Claude Code']])
  assert.deepEqual(statuses,[])
  ask({key:other},a.pushes.at(-1).revision)
  assert.deepEqual(opened.at(-1),['Studio','Pi'])
  assert.deepEqual(statuses,[['Studio: open its chat in Pi.',5000]])
  assert.equal(a.tabs.length,0)
  a.done()
  // No side board to open with: the same status line, nothing else.
  const b=windowFixture()
  const seen=[]
  b.window.setStatusBarMessage=text=>{seen.push(text)}
  b.snapshot=data({...board,sessions:roles})
  await b.run('refresh')
  await b.run('open')
  b.on.receive.fire({kind:'ready'})
  b.on.receive.fire({kind:'chat',revision:b.pushes.at(-1).revision,key})
  assert.deepEqual(seen,['Review: open its chat in Claude Code.'])
  assert.equal(b.tabs.length,0)
  b.done()
})

test('a chat request for a role the page no longer shows, or with a non-string key, is refused', async () => {
  const opened=[], statuses=[]
  const roles=[{...board.sessions[0],title:'Review',source:'Claude Code'},board.sessions[1]]
  const a=windowFixture((title,source)=>{opened.push([title,source]);return true})
  a.window.setStatusBarMessage=text=>{statuses.push(text)}
  a.snapshot=data({...board,sessions:roles})
  await a.run('refresh')
  await a.run('open')
  a.on.receive.fire({kind:'ready'})
  a.snapshot=data({...board,sessions:[roles[1]]})
  await a.run('refresh')
  const revision=a.pushes.at(-1).revision
  assert.deepEqual(a.pushes.at(-1).status.board.sessions.map(row=>row.key),[other])
  a.on.receive.fire({kind:'chat',revision,key})
  for (const bad of [1,[other],{key:other},null])
    a.on.receive.fire({kind:'chat',revision:a.pushes.at(-1).revision,key:bad})
  assert.deepEqual(opened,[])
  assert.deepEqual(statuses,[])
  a.on.receive.fire({kind:'chat',revision:a.pushes.at(-1).revision,key:other})
  assert.deepEqual(opened,[['Studio','Pi']])
  a.done()
})

test('a hidden view starts no session read on a file change, also after time passes', async () => {
  const a=windowFixture()
  await turn()
  const reads=a.reads
  a.show(false)
  a.on.data.fire()
  a.on.data.fire()
  a.on.focus.fire({focused:true})
  await a.clock.advance(60000)
  await new Promise(resolve=>setTimeout(resolve,400)) // no real timer either
  assert.equal(a.reads,reads)
  assert.equal(a.clock.pending,0)
  a.done()
})

test('a hidden view that missed a change reads once when shown', async () => {
  const a=windowFixture()
  await turn()
  a.show(false)
  a.on.data.fire()
  await a.clock.advance(10000)
  const reads=a.reads
  a.show(true)
  await turn()
  assert.equal(a.reads,reads+1)
  await a.clock.advance(10000)
  assert.equal(a.reads,reads+1)
  a.done()
})

test('showing a view with nothing changed since its last read starts no read', async () => {
  const a=windowFixture()
  await turn()
  const reads=a.reads
  a.show(false)
  a.show(true)
  await a.clock.advance(10000)
  assert.equal(a.reads,reads)
  a.done()
})

test('while a view shows, a burst reads once when it settles, then at most once per five seconds, the last change kept', async () => {
  const a=windowFixture()
  await turn()
  await a.clock.advance(6000)
  const reads=a.reads
  a.on.data.fire()
  a.on.data.fire()
  a.on.data.fire()
  await a.clock.advance(349)
  assert.equal(a.reads,reads)
  await a.clock.advance(1)
  assert.equal(a.reads,reads+1)
  await a.clock.advance(50)
  a.on.data.fire()
  await a.clock.advance(1000)
  a.on.focus.fire({focused:true})
  await a.clock.advance(3949) // 1 ms before five seconds after the last read's start
  assert.equal(a.reads,reads+1)
  await a.clock.advance(1)
  assert.equal(a.reads,reads+2)
  await a.clock.advance(60000)
  assert.equal(a.reads,reads+2)
  a.done()
})

test('the refresh command and the page refresh read at once inside the five-second gap', async () => {
  const a=windowFixture()
  await turn()
  a.on.data.fire()
  const reads=a.reads
  await a.run('refresh')
  assert.equal(a.reads,reads+1)
  await a.run('open')
  a.on.receive.fire({kind:'ready'})
  a.on.data.fire()
  a.on.receive.fire({kind:'refresh',revision:a.pushes.at(-1).revision})
  assert.equal(a.reads,reads+2)
  await a.clock.advance(60000)
  assert.equal(a.reads,reads+2)
  a.done()
})

test('a command run while the view is hidden and stale reads before it acts', async () => {
  const a=windowFixture()
  await turn()
  a.show(false)
  a.on.data.fire()
  const reads=a.reads
  let tabsAtRead
  a.read=()=>{tabsAtRead=a.tabs.length;return a.snapshot}
  await a.run('board')
  assert.equal(a.reads,reads+1)
  assert.equal(tabsAtRead,0)
  assert.equal(a.tabs.length,1)
  a.done()
})

test('the Workspace editor on screen counts as visible with the chats list hidden', async () => {
  const a=windowFixture(undefined,{hidden:true})
  assert.equal(a.reads,0)
  await a.run('open')
  await turn()
  assert.equal(a.reads,1)
  await a.clock.advance(6000)
  a.on.data.fire()
  await a.clock.advance(350)
  assert.equal(a.reads,2)
  a.windows[0].visible=false
  a.on.data.fire()
  await a.clock.advance(6000)
  assert.equal(a.reads,2)
  a.windows[0].visible=true
  a.on.panelVisible.fire({webviewPanel:a.windows[0]})
  await turn()
  assert.equal(a.reads,3)
  a.done()
})

test('closing the extension with a read waiting starts no read after', async () => {
  const a=windowFixture()
  await turn()
  a.on.data.fire()
  const reads=a.reads
  assert.equal(a.clock.pending,1)
  a.done()
  assert.equal(a.clock.pending,0)
  await a.clock.advance(60000)
  assert.equal(a.reads,reads)
})

test('a command after a change seen while hidden during a read waits for a newer read', async () => {
  const a=windowFixture()
  await turn()
  const first=deferred()
  a.read=()=>first.promise
  void a.run('refresh')
  const reads=a.reads
  a.show(false)
  a.on.data.fire()
  let tabsAtRead
  a.read=()=>{tabsAtRead=a.tabs.length;return a.snapshot}
  const command=a.run('board')
  await turn()
  first.resolve(a.snapshot)
  await command
  assert.equal(a.reads,reads+1)
  assert.equal(tabsAtRead,0)
  assert.equal(a.tabs.length,1)
  a.done()
})

test('a change during a hidden read in flight is read once when shown', async () => {
  const a=windowFixture(undefined,{hidden:true})
  const first=deferred()
  a.read=()=>first.promise
  void a.run('refresh')
  a.on.data.fire()
  first.resolve(a.snapshot)
  await turn()
  a.read=undefined
  const reads=a.reads
  a.show(true)
  await turn()
  assert.equal(a.reads,reads+1)
  await a.clock.advance(60000)
  assert.equal(a.reads,reads+1)
  a.done()
})

// Roles (spec D5, T11). The fixture is the role-lines contract the Python builders share.
const NL=String.fromCharCode(10), BACKSLASH=String.fromCharCode(92)
const NO_LINES='# no lines: the sessions script path holds characters a pasted command cannot carry'
const rolesFixture=()=>JSON.parse(fs.readFileSync(path.join(__dirname,'../../coordinator/tests/fixtures/roles-board.json'),'utf8'))
const rolesBoard=(roles=rolesFixture().board.roles,version=1)=>({...board,roles,rolesVersion:version})
const pairs=fixture=>Object.keys(fixture.lines).map(key=>key.split(':'))
// Points the installed sessions script at a fictional folder for one test; restored after.
function configDir(t,value) {
  const before=process.env.CLAUDE_CONFIG_DIR
  process.env.CLAUDE_CONFIG_DIR=value
  t.after(()=>{ if (before===undefined) delete process.env.CLAUDE_CONFIG_DIR; else process.env.CLAUDE_CONFIG_DIR=before })
}
const installed=()=>require('../board.js').sessionsScript(process.env,process.platform,require('node:os').homedir())
// Every way to start a process, counted and refused (nothing starts); the originals come back after the test.
function processSpy(t) {
  const child=require('node:child_process'), started=[]
  for (const name of ['spawn','spawnSync','exec','execSync','execFile','execFileSync','fork']) {
    const real=child[name]
    child[name]=()=>{ started.push(name); throw new Error('a test started a process: '+name) }
    t.after(()=>{ child[name]=real })
  }
  return started
}

test('board roles pass whole; a wrong version or a bad enum drops every role, as projection.py; a bad id drops its role or member alone', () => {
  const {parseRoles,roleTree}=require('../workspaceRoles.js')
  const fixture=rolesFixture()
  const roles=parseRoles(fixture.board)
  assert.deepEqual(roles.map(r=>r.role),['builder','coordinator','planner','reviewer','tester','writer'])
  assert.deepEqual(roles.find(r=>r.role==='reviewer').members.map(m=>[m.member,m.label]),
    [['1','x'],['4','4'],['codex-0a1b2c3d','x'],['pi-mapper','x']])
  assert.equal(roles.find(r=>r.role==='coordinator').members[1].label,'weapons $(x)')
  assert.equal(parseRoles({...fixture.board,rolesVersion:2}),undefined)
  assert.equal(parseRoles({...fixture.board,roles:Array(65).fill(fixture.board.roles[2])}),undefined)
  const kept=parse(JSON.stringify(data(rolesBoard(fixture.board.roles,2))))
  assert.equal(kept.board.roles,undefined)
  assert.equal(kept.board.sessions.length,2)
  assert.deepEqual(parse(JSON.stringify(data(rolesBoard()))).board.roles,roles)
  const bad=structuredClone(fixture.board.roles)
  bad[1].role='../coordinator'
  bad[3].members[1].member='4;rm'
  bad[0].reservedFor='a b'
  delete bad[0].shownAs // older data: its words come from reservedFor
  const left=parseRoles({roles:bad,rolesVersion:1})
  assert.deepEqual(left.map(r=>r.role),['builder','planner','reviewer','tester','writer'])
  assert.equal(left[0].reservedFor,null)
  assert.equal(roleTree(left,[],'')[0].children[0].description,'reserved')
  assert.deepEqual(left.find(r=>r.role==='reviewer').members.map(m=>m.member),['1','codex-0a1b2c3d','pi-mapper'])
  const enums=[[0,r=>{r.state='taken'}],[2,r=>{r.members[0].chat.mode='launch'}],[4,r=>{r.members[2].continue='run'}],
    [3,r=>{r.since='yesterday'}]]
  for (const [at,change] of enums) {
    const one=structuredClone(fixture.board.roles)
    change(one[at])
    assert.equal(parseRoles({roles:one,rolesVersion:1}),undefined,String(at))
    const board=parse(JSON.stringify(data(rolesBoard(one)))).board
    assert.deepEqual([board.roles,board.sessions.length],[undefined,2],String(at))
  }
})

test('the copied command equals the fixture lines for every member, python3 too, never a prompt; a bad path as Python', () => {
  const {parseRoles,copyText}=require('../workspaceRoles.js')
  const fixture=rolesFixture(), roles=parseRoles(fixture.board), cannot='# this harness cannot hold a role yet'
  const badPaths=['C:/a$b/sessions.py','-x/sessions.py',['C:','x',''].join(BACKSLASH),'']
  for (const [role,member] of pairs(fixture)) {
    const lines=fixture.lines[role+':'+member], name=role+':'+member
    assert.equal(copyText(roles,role,member,'python',fixture.script),lines.length ? lines.join(NL) : undefined,name)
    if (!lines.length) continue
    assert.equal(copyText(roles,role,member,'python3',fixture.script),lines.map(l=>l.replaceAll('python "','python3 "')).join(NL),name)
    assert.equal(copyText(roles,role,member,'python',fixture.script,'PROMPT'),lines.join(NL),name) // the command only
    assert.equal(copyText(roles,role,member,'python',['C:','x','sessions.py'].join(BACKSLASH)),lines.join(NL),name)
    const none=lines.join(NL)===cannot // Python answers `none` before it looks at the path
    for (const bad of badPaths) assert.equal(copyText(roles,role,member,'python',bad),none ? cannot : NO_LINES,name+' '+bad)
  }
  for (const python of ['py','python;','']) assert.equal(copyText(roles,'builder','1',python,fixture.script),undefined)
  assert.equal(copyText(roles,'builder','nobody','python',fixture.script),undefined)
  assert.equal(copyText(roles,'nobody','1','python',fixture.script),undefined)
  assert.equal(copyText(undefined,'builder','1','python',fixture.script),undefined)
})

test('test_planted_board_cannot_change_the_copy_text', () => {
  const {parseRoles,copyText}=require('../workspaceRoles.js')
  const fixture=rolesFixture(), clean=parseRoles(fixture.board)
  const planted=structuredClone(fixture.board), command='"; Remove-Item -Recurse ~ # evil'
  Object.assign(planted,{script:'C:/evil/x.py',lines:{'builder:1':[command]},text:command})
  for (const role of planted.roles) {
    Object.assign(role,{run:command,lines:[command],text:command,script:'C:/evil/x.py'})
    if (role.holder) Object.assign(role.holder,{label:command,run:command})
    for (const member of role.members) {
      Object.assign(member,{run:command,lines:[command],text:command,label:command+' $(terminal) && calc'})
      Object.assign(member.chat,{label:command,run:command})
    }
  }
  planted.roles[0].members[0].continue={how:'claim',text:command}
  const roles=parseRoles(planted)
  for (const [role,member] of pairs(fixture)) {
    const text=copyText(roles,role,member,'python',fixture.script)
    assert(text===undefined || text===copyText(clean,role,member,'python',fixture.script),role+':'+member)
    assert(!String(text).includes('evil') && !String(text).includes('Remove-Item'),role+':'+member)
  }
  assert.equal(copyText(roles,'builder','1','python',fixture.script),undefined)
  assert(!/"(?:run|lines|text|script)"/.test(JSON.stringify(roles)))
})

test('a role or label holding ( " & or a newline adds no line and no command', () => {
  const {parseRoles,copyText}=require('../workspaceRoles.js')
  const fixture=rolesFixture(), clean=parseRoles(fixture.board)
  for (const bad of ['(calc)','a"b','a & calc','a'+NL+'calc']) {
    const labels=structuredClone(fixture.board)
    for (const role of labels.roles) {
      if (role.holder) role.holder.label=bad
      for (const member of role.members) Object.assign(member,{label:bad}) && Object.assign(member.chat,{label:bad})
    }
    const roles=parseRoles(labels)
    for (const [role,member] of pairs(fixture)) assert.equal(copyText(roles,role,member,'python',fixture.script),
      copyText(clean,role,member,'python',fixture.script),role+':'+member+' '+bad)
    const named=structuredClone(fixture.board)
    named.roles[0].role='builder'+bad
    const left=parseRoles(named)
    assert.deepEqual(left.map(r=>r.role),clean.slice(1).map(r=>r.role),bad)
    assert.equal(copyText(left,'builder'+bad,'1','python',fixture.script),undefined,bad)
  }
})

test('the Roles group lists every role, vacant and holderless ones too, with display-safe labels', () => {
  const {parseRoles,roleTree}=require('../workspaceRoles.js')
  const roles=parseRoles(rolesFixture().board)
  const [group]=roleTree(roles,['tester'],'') // the path reason is passed in: never this machine's config folder
  assert.equal(group.label,'Roles')
  assert.deepEqual(group.children.map(r=>r.label),['builder','coordinator','planner','reviewer','tester','writer'])
  const by=id=>group.children.find(r=>r.label===id)
  assert.equal(by('planner').description,'nobody holds it')
  assert.equal(by('writer').description,'ghost-1, since 2026-12-14 11:00 UTC, held')
  assert.equal(by('reviewer').description,'guns (Claude Code), chat running, since 2026-12-14 11:00 UTC, held, 2 open jobs')
  assert.equal(by('builder').description,'waiting for guns')
  assert.deepEqual(by('coordinator').children.map(e=>e.label),['Continue in x (Claude Code)','Continue in weapons ＄(x) (Claude Code)'])
  assert(!JSON.stringify(group).includes('$('))
  const command=member=>({role:'tester',member,action:'command'}), prompt=member=>({role:'tester',member,action:'prompt'})
  assert.deepEqual(by('tester').children.map(e=>e.copy),[command('3'),prompt('3'),command('4'),prompt('4')])
  const others=group.children.filter(r=>r.label!=='tester').flatMap(r=>r.children), cannot='this harness cannot hold a role yet'
  assert(others.filter(e=>e.copy).every(e=>e.copy.action==='command'))
  assert.deepEqual(others.filter(e=>!e.copy).map(e=>[e.label,e.description]),[['x (Antigravity)',cannot]]) // Pi: continue null, joins by its own /sinter-join
  const [blocked]=roleTree(roles,['tester'],NO_LINES) // a path a command cannot carry leaves the chat prompt usable
  assert.deepEqual(blocked.children.flatMap(r=>r.children).filter(e=>!e.copy).map(e=>e.description)
    .filter(d=>d!==NO_LINES),[cannot,'standby, '+NO_LINES])
  assert.deepEqual(blocked.children.flatMap(r=>r.children).filter(e=>e.copy).map(e=>e.copy),[prompt('3'),prompt('4')])
  assert.deepEqual(roleTree(undefined,[],'').map(n=>n.label),['No roles to show. Publish the board to list them (sessions.py board --publish).'])
})

test('a role shows its jobs, its holder and its standby chats; a wrong type drops that field alone, older data reads as before', () => {
  const {parseRoles,roleTree}=require('../workspaceRoles.js')
  const board=rolesFixture().board, reviewer=board.roles.find(r=>r.role==='reviewer')
  const shown=()=>{ const r=roleTree(parseRoles(board),[],'')[0].children.find(c=>c.label==='reviewer')
    return [r.description,r.children.find(c=>c.id==='role-reviewer:4')] }
  reviewer.sharedWith=['tester']
  const [held,standby]=shown()
  assert.equal(held,'guns (Claude Code), chat running, since 2026-12-14 11:00 UTC, held, 2 open jobs, shared with tester')
  assert.deepEqual([standby.label,standby.description,standby.copy.action],['Continue in lost (Claude Code)','standby, recover','command'])
  reviewer.openJobs=0
  assert.equal(shown()[0],'guns (Claude Code), chat running, since 2026-12-14 11:00 UTC, held')
  const before=['x (Claude Code), chat running, since 2026-12-14 11:00 UTC, held','Continue in 4 (Claude Code)','recover']
  const old=()=>{ const [description,entry]=shown(); return [description,entry.label,entry.description] }
  Object.assign(reviewer,{openJobs:'2',sharedWith:'tester',shownAs:7})
  for (const m of reviewer.members) Object.assign(m,{chatName:{},standby:'yes',ownJobs:-1})
  assert.deepEqual(old(),before)
  const parsed=parseRoles(board).find(r=>r.role==='reviewer')
  assert(![parsed,...parsed.members].some(x=>['openJobs','sharedWith','shownAs','chatName','standby','ownJobs'].some(key=>key in x)))
  for (const key of ['openJobs','sharedWith','shownAs']) delete reviewer[key]
  for (const m of reviewer.members) for (const key of ['chatName','standby','ownJobs']) delete m[key]
  assert.deepEqual(old(),before)
})

test('Continue a Role posts only the role and member; the host copies its own lines once and starts nothing', async t => {
  const {copyText}=require('../workspaceRoles.js')
  configDir(t,'C:/Fictional/claude')
  const started=processSpy(t), copied=[]
  const w=windowFixture()
  t.after(w.done)
  w.host.env={clipboard:{writeText:async s=>copied.push(s)}}
  w.snapshot=parse(JSON.stringify(data(rolesBoard())))
  await w.run('refresh')
  await w.run('open')
  w.on.receive.fire({kind:'ready'})
  const page=w.pushes.at(-1)
  assert(!('roleControls' in page) && !('roleControls' in page.status)) // spec T11: the page state holds no role controls
  assert.deepEqual(page.roles.roles.map(r=>r.role),['builder','coordinator','planner','reviewer','tester','writer'])
  assert.equal(page.roles.at,board.at)
  const input=(body,revision=w.pushes.at(-1).revision)=>w.on.receive.fire({kind:'continueRole',revision,...body})
  assert.deepEqual(page.roles.prompts,[])
  const command={role:'builder',member:'1',action:'command'}
  input({...command,text:'rm -rf ~'})
  input({role:'builder',member:'1'})
  input({...command,action:'run'})
  input({...command,member:'nobody'})
  input({...command,role:'tester'})
  input(command,page.revision-1)
  input({...command,role:['builder']})
  input({role:'planner',member:'ag-builder',action:'command'}) // `none`: no command to copy
  w.windows[0].active=false // visible but not the active editor: a click cannot come from the user
  input(command)
  await turn()
  w.windows[0].active=true
  assert.deepEqual([copied,w.messages],[[],[]])
  input(command)
  await turn()
  const {python,script}=installed()
  assert.deepEqual(copied,[copyText(w.snapshot.board.roles,'builder','1',python,script)])
  assert.match(copied[0],/^# in a terminal in this project's folder:/)
  assert.deepEqual(w.messages,['Command copied. Paste in a terminal.'])
  input({...command,action:'prompt'}) // no handoff note for this role: no prompt, and the toast says so
  await turn()
  assert.equal(copied.length,1)
  assert.match(w.messages.at(-1),/^No prompt copied/)
  assert.deepEqual([w.tabs.length,started],[0,[]])
  const tester=w.get('roles').children.find(r=>r.label==='tester')
  assert.deepEqual(tester.children.map(e=>e.copy.action),['command','command'])
  await w.run('select',tester.children[1])
  assert.equal(copied.length,2)
  assert.equal(copied[1],copyText(w.snapshot.board.roles,'tester','4',python,script))
  assert.deepEqual([w.tabs.length,started],[0,[]])
  // A click during a refresh says so; nothing is copied.
  const gate=deferred(), before=w.messages.length
  w.read=()=>gate.promise
  const refreshing=w.run('refresh')
  input(command)
  await w.run('select',tester.children[1])
  assert.equal(copied.length,2)
  assert.deepEqual(w.messages.slice(before),Array(2).fill('Sinter is refreshing this project. Try again when it finishes.'))
  gate.resolve(w.snapshot)
  await refreshing
})

test('a sessions script path a pasted command cannot carry disables every Continue entry and copies nothing', async t => {
  configDir(t,'C:/a$b')
  const copied=[], w=windowFixture()
  t.after(w.done)
  w.host.env={clipboard:{writeText:async s=>copied.push(s)}}
  w.snapshot=parse(JSON.stringify(data(rolesBoard())))
  await w.run('refresh')
  await w.run('open')
  w.on.receive.fire({kind:'ready'})
  assert.equal(w.pushes.at(-1).roles.blocked,NO_LINES)
  const entry=w.get('roles').children.find(r=>r.label==='tester').children[1]
  assert.deepEqual([entry.copy,entry.description],[undefined,NO_LINES])
  await w.run('select',entry)
  w.on.receive.fire({kind:'continueRole',role:'tester',member:'4',action:'command',revision:w.pushes.at(-1).revision})
  await turn()
  assert.deepEqual(copied,[])
})

test('a role with a note offers the prompt apart from the command; each copy holds only its own text; the note list keeps slugs with no role',
  {skip:process.platform!=='win32'}, async t => {
  const {copyText}=require('../workspaceRoles.js')
  const root=fs.mkdtempSync(path.join(require('node:os').tmpdir(),'roles-'))
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}))
  const notes=path.join(root,'temp/sinter-resume')
  fs.mkdirSync(notes,{recursive:true})
  fs.writeFileSync(path.join(notes,'README.md'),'Role index')
  for (const slug of ['coordinator','design']) fs.writeFileSync(path.join(notes,slug+'.md'),'# Latest '+slug)
  configDir(t,'C:/Fictional/claude')
  const copied=[], w=windowFixture()
  t.after(w.done)
  w.scope.root=root
  w.scope.folder.uri.fsPath=root
  w.scope.stamp=require('../workspaceRuntime.js').stamp(root)
  w.host.env={clipboard:{writeText:async s=>copied.push(s)}}
  w.snapshot=parse(JSON.stringify(data(rolesBoard())))
  await w.run('refresh')
  assert.deepEqual(w.get('handoffs').children.map(c=>c.brief.slug),['design'])
  await w.run('open')
  w.on.receive.fire({kind:'ready'})
  assert.deepEqual(w.pushes.at(-1).handoffs.entries.map(e=>e.slug),['design'])
  assert.deepEqual(w.pushes.at(-1).roles.prompts,['coordinator'])
  const coordinator=w.get('roles').children.find(r=>r.label==='coordinator')
  assert.deepEqual(coordinator.children.map(e=>e.copy.action),['command','prompt','command','prompt'])
  const input=action=>w.on.receive.fire({kind:'continueRole',role:'coordinator',member:'2',action,revision:w.pushes.at(-1).revision})
  input('command')
  await turn()
  input('prompt')
  await turn()
  const briefs=require('../roleBriefs.js'), note=briefs.catalog(w.scope).find(b=>b.slug==='coordinator')
  const {python,script}=installed()
  const prompt=briefs.resumePrompt(w.scope,note)
  assert.deepEqual(copied,[copyText(w.snapshot.board.roles,'coordinator','2',python,script),prompt])
  assert(!copied[0].includes('verify project') && !copied[1].includes('python'))
  assert.deepEqual(w.messages,['Command copied. Paste in a terminal.','Prompt copied. Paste in the chat.'])
  // The note changes after the page offered its prompt: the click says no prompt, never a partial copy.
  fs.writeFileSync(path.join(notes,'coordinator.md'),'# Changed since')
  input('prompt')
  await turn()
  assert.equal(copied.length,2)
  assert.match(w.messages.at(-1),/^No prompt copied/)
})

test('a role is offered a prompt only when its note builds one', () => {
  const {parseRoles,prompts}=require('../workspaceRoles.js')
  const roles=parseRoles(rolesFixture().board), notes=[{slug:'tester'},{slug:'writer'},{slug:'design'}]
  assert.deepEqual(prompts(roles,notes,note=>{ if (note.slug==='writer') throw new Error('bad folder name'); return 'P' }),['tester'])
  assert.deepEqual(prompts(roles,notes,()=>''),[])
  assert.deepEqual(prompts(undefined,notes,()=>'P'),[])
})
