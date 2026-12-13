'use strict'

const {test} = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const {connectionArgs, parseConnections} = require('../workspaceRuntime.js')
const {connections} = require('../connections.js')

const project='c'.repeat(64), tag='b'.repeat(64)
const tools=['pi', 'claude', 'codex', 'agy']
function result(service='github', etag=tag) {
  return {project, etag, service, entries:tools.map((id,i)=>({
    id,name:id,scope:'Tool scope',installed:i===0,supported:true,access:'unknown',wanted:false,
    steps:['First','Second'],notes:'Review first',
  }))}
}

test('only closed local preferences pass through, never a URL, a command or an access grant',()=>{
  assert.deepEqual(connectionArgs(project,'github'),['connections','--bound',project,'--json','--service','github'])
  assert.deepEqual(connectionArgs(project,'custom',{tool:'pi',etag:tag}).slice(-4),['--toggle','pi','--etag',tag])
  for (const [id,service,action] of [[project,'all'],['x','github'],[project,'drive',{tool:'npm',etag:tag}],
    [project,'custom',{tool:'pi',etag:'../x'}]]) assert.throws(()=>connectionArgs(id,service,action))
  assert.deepEqual(parseConnections(JSON.stringify(result()),project,'github'),result())
  for(const change of [
    a=>{a.project=tag},a=>{a.service='drive'},a=>{a.etag=1},a=>{a.entries.pop()},
    a=>{a.entries[1]=a.entries[0]},a=>{a.entries[0].installed=1},a=>{a.entries[1].id='constructor'},
    a=>{a.entries[1].access='verified'},a=>{a.entries[2].scope='x\ny'},a=>{a.entries[0].steps=[true]},
    a=>{a.entries[0].url='https://example.invalid/'},a=>{a.entries[1].wanted='true'},
  ]){
    const raw=result()
    change(raw)
    assert.throws(()=>parseConnections(JSON.stringify(raw),project,'github'))
  }
})

const turn=()=>new Promise(resolve=>setImmediate(resolve))
function fixture(){
  const scope={root:path.join('example','Coast')}
  const host={scope,seen:[],links:[],calls:[],panels:[],warnings:[],data:result()}
  const api={ViewColumn:{One:1},Uri:{joinPath:(...items)=>path.join(...items),parse:link=>({link})},
    env:{openExternal:async uri=>{host.links.push(uri.link);return true}},
    window:{showWarningMessage:async text=>host.warnings.push(text),createWebviewPanel:(id,title,col,options)=>{
      assert.equal(id,'sinter.connections')
      assert.equal(col,1)
      assert(!options.enableCommandUris&&!options.enableForms&&options.localResourceRoots.length===1)
      const p={reveals:0,closed:false,reveal(){this.reveals++},
        webview:{postMessage:async x=>{host.seen.push(x);return true},onDidReceiveMessage(fn){p.receive=fn;return {dispose(){}}}},
        onDidDispose(fn){p.end=fn},dispose(){p.closed=true;p.end()}}
      host.panels.push(p)
      return p
    }}}
  const client={connections:async (folder,signal,token,service,change)=>{
    assert.equal(folder,scope);assert.equal(token,project)
    host.calls.push({service,change,signal})
    if(host.wait)return host.wait
    if(host.error)throw new Error('sensitive local file')
    return {...host.data,service}
  }}
  const manager=connections(api,{extensionUri:'base'},client,x=>x===host.scope,()=>'<main>')
  host.open=()=>manager.show(scope,project)
  host.close=()=>manager.dispose()
  host.emit=async data=>{host.panels.at(-1).receive(data);await turn()}
  host.click=(kind,extra={})=>host.emit({kind,revision:host.seen.at(-1).revision,...extra})
  return host
}

test('project panel reuses one tab, pins service, suppresses stale choices and opens approved guides only',async()=>{
  const a=fixture()
  a.open()
  await a.emit({kind:'ready'})
  const first=a.seen.at(-1)
  assert.equal(first.selected,'github')
  assert.equal(first.project,'Coast')
  assert(!JSON.stringify(first).includes(tag))
  a.open()
  assert.equal(a.panels.length,1)
  assert.equal(a.panels[0].reveals,1)
  await a.click('select',{service:'drive'})
  assert.equal(a.seen.at(-1).selected,'drive')
  await a.emit({kind:'toggle',revision:first.revision,tool:'pi'})
  await a.click('toggle',{tool:'other'})
  await a.click('toggle',{tool:'pi',service:'custom'})
  await a.click('guide',{tool:'agy',url:'https://example.invalid/'})
  assert.equal(a.links.length,0)
  assert.equal(a.calls.filter(x=>x.change).length,0)
  await a.click('guide',{tool:'agy'})
  assert.deepEqual(a.links,['https://developers.google.com/workspace/drive/api/guides/configure-mcp-server'])
  await a.click('toggle',{tool:'pi'})
  assert.deepEqual(a.calls.at(-1).change,{tool:'pi',etag:tag})
  assert.equal(a.calls.at(-1).service,'drive')
  a.scope=undefined
  await a.click('toggle',{tool:'codex'})
  assert.equal(a.calls.filter(x=>x.change).length,1)
  a.close()
  assert(a.panels[0].closed)
})

test('a second click, stale response or late folder switch cannot redirect a setup choice',async()=>{
  const a=fixture()
  a.open()
  await a.emit({kind:'ready'})
  const count=a.seen.length
  let resolve
  a.wait=new Promise(r=>{resolve=r})
  await a.click('toggle',{tool:'codex'})
  await a.click('toggle',{tool:'codex'})
  await a.click('select',{service:'custom'})
  assert.equal(a.calls.filter(x=>x.change).length,1)
  a.close()
  assert(a.calls.at(-1).signal.aborted)
  resolve(result())
  await turn()
  assert.equal(a.seen.length,count)
})

test('ambiguous update failures are reported without repeating a write or leaking diagnostics',async()=>{
  const a=fixture()
  a.open()
  await a.emit({kind:'ready'})
  a.error=true
  await a.click('toggle',{tool:'pi'})
  assert.equal(a.calls.filter(x=>x.change).length,1)
  assert.ok(a.warnings.length)
  assert(!JSON.stringify([a.seen,a.warnings]).includes('sensitive'))
  assert(!a.seen.at(-1).entries)
  a.close()
})
