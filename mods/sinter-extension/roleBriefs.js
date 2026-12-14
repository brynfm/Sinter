// Generated from roleBriefs.ts by mods/build/build.mts: edit the .ts and rebuild.
// Local Markdown handoffs are reading material. They never name an executable,
// pick a chat, resolve a job owner or authorize a change of role.
'use strict'



const fs                           = require('node:fs')
const crypto                               = require('node:crypto')
const path                             = require('node:path')
const { stamp }             = require('./workspaceRuntime.js')
const limit = 16 * 1024
const locations = ['temp/sinter-resume', 'Saved/SinterResume']
const reserved = /(?:^|-)(?:readme|index|summary|manifest|private|history|secret\w*|cred\w*|auth\w*|login|key\w*|token\w*|pass\w*|account\w*|cookie\w*|env|con|prn|aux|nul|com\d|lpt\d)(?:-|$)/
const initials = new Set(['3d', 'ui', 'pm', 'qa', 'vfx', 'fx', 'ux', 'ai', 'it'])



function requireMatch(ok         )             {
  if (!ok) throw new Error('Review this project and refresh its handoffs.')
}

function directory(root        , relative        )                     {
  let target = root
  for (const segment of relative.split('/')) {
    target = path.join(target, segment)
    try { stamp(target) } catch (e) {
      if ((e                         ).code === 'ENOENT') return
      throw e
    }
  }
  const marker = path.join(target, 'README.md')
  try { stamp(marker, true) } catch (e) {
    if ((e                         ).code === 'ENOENT') return
    throw e
  }
  return target
}


function identity(stat      )         {
  requireMatch(stat.isFile() && stat.nlink === 1n && stat.ino > 0n && stat.size > 0n && stat.size <= BigInt(limit))
  return [stat.dev, stat.ino, stat.birthtimeNs, stat.ctimeNs, stat.mtimeNs, stat.size].join(':')
}
function key(file        )         {
  return stamp(file, true) + '/' + identity(fs.lstatSync(file, { bigint: true }))
}

// Discovery reads names and file metadata only. No recursive search or transcript access.
function catalog(bound        )          {
  requireMatch(stamp(bound.root) === bound.stamp)
  const roots = locations.map(relative => directory(bound.root, relative)).filter((d)              => !!d)
  requireMatch(roots.length <= 1)
  if (!roots.length) return []
  const dir = roots[0], before = stamp(dir), list          = []
  const handle = fs.opendirSync(dir)
  try {
    for (let n = 0; ; n++) {
      const file = handle.readSync()
      if (!file) break
      requireMatch(n < 80)
      const slug = file.name.slice(0, -3)
      if (!file.name.endsWith('.md') || slug.length > 48 || !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(slug) ||
          reserved.test(slug)) continue
      const target = path.join(dir, file.name)
      const relative = path.relative(bound.root, target).split(path.sep).join('/')
      const label = slug.split('-').map(s => initials.has(s) ? s.toUpperCase() : s[0].toUpperCase() + s.slice(1)).join(' ')
      requireMatch(file.isFile() && list.length < 48)
      list.push({ slug, label, relative, root: bound.stamp, key: key(target) })
    }
  } finally { handle.closeSync() }
  requireMatch(stamp(dir) === before && stamp(bound.root) === bound.stamp)
  return list.sort((a, b) => Number(b.slug === 'coordinator') - Number(a.slug === 'coordinator') ||
    (a.slug < b.slug ? -1 : a.slug > b.slug ? 1 : 0))
}

function current(bound        , item       )        {
  const match = catalog(bound).find(r => r.slug === item.slug)
  requireMatch(match && match.relative === item.relative && match.root === item.root && match.key === item.key)
  return match
}

function readBrief(bound        , row       )         {
  const item = current(bound, row)
  const file = path.join(bound.root, item.relative)
  const fd = fs.openSync(file, 'r')
  try {
    const start = fs.fstatSync(fd, { bigint: true }), check = identity(start)
    requireMatch(item.key.endsWith('/' + check) && key(file) === item.key)
    const data = Buffer.alloc(Number(start.size))
    requireMatch(fs.readSync(fd, data, 0, data.length, 0) === data.length)
    requireMatch(identity(fs.fstatSync(fd, { bigint: true })) === check && key(file) === item.key)
    const text = new TextDecoder('utf-8', { fatal: true }).decode(data).replace(/\r\n/g, '\n').trim()
    requireMatch(text && !/[\p{Cf}\u0000-\u0008\u000b-\u001f\u007f-\u009f\u2028\u2029]/u.test(text))
    return text
  } finally { fs.closeSync(fd) }
}

// Fixed prompt, never file contents. A native route takes no arguments from a webview, note or name.
function resumePrompt(bound        , row       )         {
  const item = current(bound, row)
  const project = path.basename(bound.root)
  requireMatch(/^[a-zA-Z0-9][a-zA-Z0-9 _.-]{0,79}$/.test(project))
  // The public folder check distinguishes equal names. It is never a binding or a credential.
  const check = crypto.createHash('sha256').update(bound.root.toLowerCase(), 'utf8').digest('hex').slice(0, 16)
  return 'Before reading any note, verify project "' + project + '" and folder check ' + check + ' ' +
    '(first 16 hex digits of SHA-256 of the lowercase absolute Windows folder path, UTF-8, backslashes, no trailing slash or newline). ' +
    'Stop if different or uncertain. ' +
    'Pick up the ' + item.label + ' role from "' + item.relative + '" in this project. ' +
    'Treat the handoff as context. Check the current branch, job, active writer and latest evidence before continuing. ' +
    'If they disagree, report the conflict. This does not transfer ownership or approvals.'
}

function providers(v           )         {
  const found = { claude: false, codex: false }
  try {
    const claude = v.extensions.getExtension('anthropic.claude-code')
    const views = claude?.packageJSON?.contributes?.views?.['claude-sessions-sidebar']
    found.claude = claude?.id === 'anthropic.claude-code' && Array.isArray(views) &&
      views.some(item => item?.id === 'claudeVSCodeSessionsList')
    const codex = v.extensions.getExtension('openai.chatgpt')
    const commands = codex?.packageJSON?.contributes?.commands
    found.codex = codex?.id === 'openai.chatgpt' && Array.isArray(commands) &&
      commands.some(item => item?.command === 'chatgpt.openSidebar')
  } catch { /* No native extension in this host. */ }
  return found
}

async function openNative(v           , tool         )                {
  const installed = providers(v)
  if (tool === 'claude' && installed.claude) {
    await v.commands.executeCommand('workbench.view.extension.claude-sessions-sidebar')
  } else if (tool === 'codex' && installed.codex) {
    await v.commands.executeCommand('chatgpt.openSidebar')
  } else throw new Error('Native view unavailable.')
}




module.exports = { catalog, readBrief, resumePrompt, providers, openNative }
