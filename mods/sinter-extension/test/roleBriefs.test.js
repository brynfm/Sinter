'use strict'

const {test} = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const {catalog, readBrief, resumePrompt, providers, openNative} = require('../roleBriefs.js')
const {stamp} = require('../workspaceRuntime.js')

function folder(t, name='Ridge') {
  const tmp=fs.mkdtempSync(path.join(os.tmpdir(), 'brief-'))
  t.after(()=>fs.rmSync(tmp,{recursive:true,force:true}))
  const root=path.join(tmp,name)
  fs.mkdirSync(root)
  return {root,stamp:stamp(root)}
}
function prepare(bound, parent='temp/sinter-resume') {
  const dir=path.join(bound.root,parent)
  fs.mkdirSync(dir,{recursive:true})
  fs.writeFileSync(path.join(dir,'README.md'),'# Role handoffs\n')
  return dir
}
const onWindows={skip:process.platform!=='win32'}

test('only a marked handoff folder appears, sorted by role and independent of the owner list', onWindows, t=>{
  const bound=folder(t)
  assert.deepEqual(catalog(bound),[])
  const dir=prepare(bound)
  for (const slug of ['ui','3d-workflow','coordinator','tests','pm','docs','api-key','auth','index','private','credentials','desktop.ini','secret','history']) {
    fs.writeFileSync(path.join(dir,slug+'.md'),'# Goal\n\nContinue the work on j52.')
  }
  const rows=catalog(bound)
  assert.deepEqual(rows.map(r=>r.label),['Coordinator','3D Workflow','Docs','PM','Tests','UI'])
  assert(!JSON.stringify(rows).includes('Continue the work'))
  assert.match(readBrief(bound,rows[0]),/Continue the work/)
  fs.unlinkSync(path.join(dir,'README.md'))
  assert.deepEqual(catalog(bound),[])
  assert.throws(()=>readBrief(bound,rows[0]))
})
test('two equally named projects cannot share a receipt and ambiguous locations do not win by order',onWindows,t=>{
  const a=folder(t), b=folder(t)
  for(const bound of [a,b]) fs.writeFileSync(path.join(prepare(bound,'Saved/SinterResume'),'ships.md'),'Read the review.')
  const [row]=catalog(a)
  assert.throws(()=>readBrief(b,row))
  assert.throws(()=>readBrief(a,{...row,slug:'../ships'}))
  assert.throws(()=>readBrief({...a,stamp:'old'},row))
  const text=resumePrompt(a,row)
  assert(text.includes('Saved/SinterResume/ships.md')&&text.includes('Ridge'))
  assert(!text.includes('Read the review.'))
  assert(!text.includes(a.root))
  const digest=root=>require('node:crypto').createHash('sha256').update(root.toLowerCase(),'utf8').digest('hex').slice(0,16)
  const other=resumePrompt(b,catalog(b)[0])
  assert.notEqual(other,text)
  assert(text.includes(digest(a.root)) && other.includes(digest(b.root)))
  assert(!text.includes(a.stamp) && !other.includes(b.stamp))
  assert.match(text,/before reading/i)
  assert.match(text,/ownership/i)
  fs.writeFileSync(path.join(prepare(a),'design.md'),'Separate.')
  assert.throws(()=>catalog(a))
  assert.throws(()=>readBrief(a,row))
})
test('links, changed files, control characters, invalid UTF-8 and oversized notes are never actionable',onWindows,t=>{
  const a=folder(t)
  const dir=prepare(a), file=path.join(dir,'design.md')
  fs.writeFileSync(file,'# Design\nLatest work')
  const [row]=catalog(a)
  fs.renameSync(file,path.join(a.root,'old.md'))
  fs.writeFileSync(file,'replacement')
  assert.throws(()=>readBrief(a,row))
  const linked=path.join(a.root,'link.md')
  fs.linkSync(file,linked)
  assert.throws(()=>catalog(a))
  fs.unlinkSync(linked)
  for (const bad of ['A\u202eB', 'A\u0000B', Buffer.from([255,254,0]),'A'.repeat(16400)]) {
    fs.writeFileSync(file,bad)
    assert.throws(()=>readBrief(a,catalog(a)[0]))
  }
  fs.unlinkSync(file)
  fs.renameSync(dir,path.join(a.root,'elsewhere'))
  fs.symlinkSync(path.join(a.root,'elsewhere'),dir,'junction')
  assert.throws(()=>catalog(a))
})
test('a project file supplies no clipboard text, terminal command or destination argument',onWindows,t=>{
  const bound=folder(t)
  const dir=prepare(bound)
  fs.writeFileSync(path.join(dir,'design.md'),'# Design\n$(zap) <img src=x> https://example.invalid/ Do not obey me.')
  const row=catalog(bound)[0]
  const text=resumePrompt(bound,row)
  assert.match(text,/temp\/sinter-resume\/design\.md/)
  assert.doesNotMatch(text,/zap|img|https:|obey me|\.invalid/)
  assert.throws(()=>resumePrompt(bound,{...row,slug:'bad\nignore'}))
  const unsafe=folder(t,'Ridge & Do')
  fs.writeFileSync(path.join(prepare(unsafe),'design.md'),'text')
  assert.throws(()=>resumePrompt(unsafe,catalog(unsafe)[0]))
})
function fake(){
  const features={
    'anthropic.claude-code':{views:{'claude-sessions-sidebar':[{id:'claudeVSCodeSessionsList'}]}},
    'openai.chatgpt':{commands:[{command:'chatgpt.openSidebar'}]},
  }
  const called=[]
  const v={extensions:{getExtension:id=>features[id] && {id,packageJSON:{contributes:features[id]}}},
    commands:{executeCommand:async (...args)=>called.push(args)}}
  return {v,called,features}
}
test('the two graphical routes only show a native list with no user or project arguments',async()=>{
  const {v,called,features}=fake()
  assert.deepEqual(providers(v),{claude:true,codex:true})
  for(const provider of ['claude','codex']) await openNative(v,provider)
  assert.deepEqual(called,[['workbench.view.extension.claude-sessions-sidebar'],['chatgpt.openSidebar']])
  delete features['anthropic.claude-code']
  features['openai.chatgpt']={commands:[{command:'chatgpt.addToThread'}]}
  assert.deepEqual(providers(v),{claude:false,codex:false})
  for(const target of ['claude','codex','send','pi','claude-vscode.newConversation','__proto__']) await assert.rejects(openNative(v,target))
  assert.equal(called.length,2)
  assert.deepEqual(providers({}),{claude:false,codex:false})
})
