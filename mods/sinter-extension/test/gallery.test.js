'use strict'

const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const { images, gallery } = require('../gallery.js')

const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=', 'base64')
const uri = fsPath => ({scheme:'file',fsPath})
function files(t) {
  const base=fs.mkdtempSync(path.join(fs.realpathSync.native(os.tmpdir()),'sinter-images-'))
  t.after(()=>fs.rmSync(base,{recursive:true,force:true}))
  const root=path.join(base,'Ridge')
  const put=(name,data=png)=>{
    const f=path.resolve(root,name)
    fs.mkdirSync(path.dirname(f),{recursive:true})
    fs.writeFileSync(f,data,{flag:'wx'})
    return uri(f)
  }
  const a=put('before/Map.png'),b=put('after/Map.png')
  return {root,a,b,put}
}

test('display only a bounded local pair with names but no paths',async t=>{
  const {root,a,b}=files(t)
  const pair=await images(root,[a,b])
  assert.deepEqual(pair,[a,b].map(()=>({label:'Map.png',src:'data:image/png;base64,'+png.toString('base64')})))
  assert.equal((await images(root,[b])).length,1)
  for(const invalid of [[],[a,a],[a,b,b],[{...a,scheme:'https'}],[{...a,authority:'remote'}],[{...a,query:'x'}],
    [{...a,fragment:'x'}],[{...a,fsPath:'before/Map.png'}]]) {
    await assert.rejects(images(root,invalid))
  }
})

test('reject files outside the project, hidden folders, links and misleading suffixes',async t=>{
  const {root,a,put}=files(t)
  const hard=path.join(root,'linked.png')
  const original=put('a.png')
  fs.linkSync(original.fsPath,hard)
  const link=path.join(root,'junction')
  fs.symlinkSync(path.dirname(a.fsPath),link,process.platform==='win32'?'junction':'dir')
  for(const bad of [put('../Ridge-Other/b.png'),put('.hidden/ok.png'),put('map.jpg'),put('b.svg'),
    put('fake.png',Buffer.from('<svg onload="x"/>')),uri(hard),original,uri(path.join(link,'Map.png'))]){
    await assert.rejects(images(root,[bad]))
  }
})

test('reject pathological dimensions, animation, truncated files and oversized input',async t=>{
  const {root,put}=files(t)
  const huge=Buffer.from(png)
  huge.writeUInt32BE(32768,16)
  const animated=Buffer.from(png)
  animated.write('acTL',37,'ascii')
  const large=put('large.png')
  fs.truncateSync(large.fsPath,16*1024*1024+1)
  for(const bad of [put('bad.png',huge),put('frames.png',animated),large,put('partial.png',png.subarray(0,27)),
    put('partial.jpg',Buffer.from('ffd8ffda0002ffd9','hex'))]){
    await assert.rejects(images(root,[bad]))
  }
})

test('a comparison cannot mix replacements during either asynchronous read',async t=>{
  const {root,a,b}=files(t)
  const open=fs.promises.open
  t.after(()=>{fs.promises.open=open})
  const replacement=Buffer.concat([png,Buffer.from('changed')])
  fs.promises.open=async (file,...args)=>{
    if(file===b.fsPath)fs.writeFileSync(a.fsPath,replacement)
    return open(file,...args)
  }
  await assert.rejects(images(root,[a,b]))
  fs.writeFileSync(a.fsPath,png)
  fs.promises.open=async (file,...args)=>{
    if(file===a.fsPath){
      const changed=Buffer.from(png)
      changed.writeUInt32BE(2,16)
      fs.writeFileSync(b.fsPath,changed)
      fs.utimesSync(b.fsPath,new Date(2000,0,1),new Date(2000,0,1))
    }
    return open(file,...args)
  }
  await assert.rejects(images(root,[a,b]))
})

test('the native picker alone selects images, with a single reused and revocable panel',async t=>{
  const {root,a,b}=files(t)
  const records=[],panels=[]
  let onReady,onClose,resolve,accepted=true,chosen=[a,b]
  const folder={root,folder:{uri:uri(root)}}
  const api={window:{
    showOpenDialog:async opts=>{assert.equal(opts.defaultUri.fsPath,root);return chosen},
    showWarningMessage:async()=>assert.fail(),
    createWebviewPanel:(view,title,column,options)=>{
      assert.equal(view,'sinter.gallery')
      assert.equal(options.enableCommandUris,false)
      assert.equal(options.localResourceRoots.length,1)
      const panel={webview:{onDidReceiveMessage:cb=>{onReady=cb;return {dispose(){}}},postMessage:async m=>records.push(m)},
        onDidDispose:cb=>{onClose=cb},reveal(){},dispose(){onClose()}}
      panels.push(panel)
      return panel
    }},
    Uri:{joinPath:(base,...names)=>uri(path.join(base.fsPath,...names))},ViewColumn:{One:1}}
  const ctl=gallery(api,{extensionUri:uri(__dirname)},()=>accepted,()=>'<html></html>')
  await ctl.show(folder)
  assert.equal(panels.length,1)
  assert.equal(records.length,0)
  onReady({kind:'open',src:'file'})
  assert.equal(records.length,0)
  onReady({kind:'ready'})
  assert.equal(records[0].images.length,2)
  chosen=[a]
  await ctl.show(folder)
  assert.equal(panels.length,1)
  assert.equal(records[1].images.length,1)
  chosen=new Promise(r=>{resolve=r})
  const closing=ctl.show(folder)
  panels[0].dispose()
  resolve([b])
  await closing
  assert.equal(panels.length,1)
  assert.equal(records.length,2)
  chosen=new Promise(r=>{resolve=r})
  const pending=ctl.show(folder)
  accepted=false
  ctl.dispose()
  resolve([a])
  await pending
  onReady({kind:'ready'})
  assert.equal(panels.length,1)
  assert.equal(records.length,2)
})
