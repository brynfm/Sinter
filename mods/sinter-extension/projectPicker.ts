// New Project uses an isolated, packaged planner. Only the native folder picker can supply a parent.
// A picker message is a request to preview. It cannot grant access, start a session or confirm a write.
'use strict'

import type * as vs from 'vscode'
import type { Folder, RuntimeApi } from './workspaceRuntime'
const { bind, stamp, startPython, failureText, outside }: RuntimeApi = require('./workspaceRuntime.js')
const child: typeof import('node:child_process') = require('node:child_process')
const crypto: typeof import('node:crypto') = require('node:crypto')
const fs: typeof import('node:fs') = require('node:fs')
const os: typeof import('node:os') = require('node:os')
const path: typeof import('node:path') = require('node:path')

type Render = (host: typeof vs, web: vs.Webview, assets: vs.Uri, style: string) => string
type Harness = 'choose' | 'codex' | 'claude' | 'pi' | 'agy'
type Pick = { kind: 'plan'; revision: string; template: string; name: string; coordinator: Harness }
type Plan = { template: string; name: string; coordinator: Harness; parent: string }
type Action = { action: 'list' } | ({ action: 'plan' } & Plan) | ({ action: 'create'; token: string } & Plan)
type Planner = (request: Action) => Promise<unknown>
type Card = { id: string; label: string; status: string; organization: boolean }

const object = (x: unknown): x is Record<string, unknown> => !!x && typeof x === 'object' && !Array.isArray(x)
const words = (s: unknown, limit: number): s is string =>
  typeof s === 'string' && s.length > 0 && s.length <= limit && !/[\p{Cc}\p{Cf}]/u.test(s)
const safeName = (s: unknown): s is string => words(s, 255) && /^[a-z][a-z0-9]*$/.test(s) &&
  !/^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/.test(s)
const id = (s: unknown): s is string => words(s, 70) && /^[a-z0-9][a-z0-9-]*$/.test(s)
const harness = (s: unknown): s is Harness => s === 'choose' || s === 'codex' || s === 'claude' || s === 'pi' || s === 'agy'
const digest = (s: unknown): s is string => words(s, 64) && /^[a-f0-9]{64}$/.test(s)
const card = (item: unknown): item is Card => object(item) && id(item.id) && words(item.label, 96) &&
  typeof item.organization === 'boolean' && words(item.status, 24)
const display = (name: string) => name.replace(/\$\(/g, '＄(')
const valid = (s: unknown, revision: string): s is Pick => object(s) && Object.keys(s).length === 5 &&
  s.kind === 'plan' && !!revision && s.revision === revision && id(s.template) && harness(s.coordinator) &&
  (s.name === '' || safeName(s.name))

function requireValid(ok: unknown): asserts ok {
  if (!ok) throw new Error('Unexpected project plan')
}

// Supply only the directories the installed checker uses to locate the organization stack and exclude
// configuration roots. Do not forward executable search paths, credentials, Python settings or chat state.
function environment(env: NodeJS.ProcessEnv, home: string): NodeJS.ProcessEnv {
  const result: NodeJS.ProcessEnv = { HOME: home, USERPROFILE: home }
  for (const key of ['SystemRoot', 'WINDIR', 'SINTER_ORG_STACKS', 'CLAUDE_CONFIG_DIR', 'CODEX_HOME',
    'PI_CODING_AGENT_DIR', 'GEMINI_CLI_HOME', 'XDG_CONFIG_HOME', 'XDG_STATE_HOME', 'APPDATA', 'LOCALAPPDATA',
    'SINTER_HOME', 'SINTER_ROOT', 'SINTER_PI_STATE', 'SINTER_AG_STATE', 'CIDE_PI_STATE', 'CIDE_AG_STATE']) {
    if (env[key]) result[key] = env[key]
  }
  return result
}

function args(entry: string, request: Action): string[] {
  const start = ['-I', '-B', '-S', '-X', 'utf8', entry]
  if (request.action === 'list') return [...start, '--json']
  requireValid(request.action === 'plan' || request.action === 'create')
  requireValid(id(request.template) && safeName(request.name) && harness(request.coordinator))
  requireValid(words(request.parent, 32767) && /^[A-Za-z]:\\/.test(request.parent) &&
    path.win32.normalize(request.parent) === request.parent && !request.parent.slice(2).includes(':'))
  const argv = [...start, request.template, '--name', request.name, '--parent', request.parent,
    '--coordinator', request.coordinator, '--json']
  if (request.action === 'create') {
    requireValid(digest(request.token))
    argv.push('--apply', request.token)
  }
  return argv
}

// `project`: the open folder, if any; its files never run as the planner's Python (as the workspace runtime).
function installed(extensionPath: string, project: () => Folder | undefined = () => undefined, python = startPython): Planner {
  return async (request: Action) => {
    const home = os.homedir()
    const executable = python()
    const entry = path.join(extensionPath, 'workspace', 'starters', 'new-project', 'project_templates.py')
    const bound = project()
    requireValid(!bound || outside(bound.root, executable))
    stamp(executable, true)
    stamp(entry, true)
    const argv = args(entry, request)
    const text = await new Promise<string>((resolve, reject) => {
      child.execFile(executable, argv, {
        cwd: path.dirname(entry), shell: false, windowsHide: true, encoding: 'utf8',
        env: environment(process.env, home), timeout: 20000, maxBuffer: 512 * 1024,
      }, (error, stdout, stderr) => {
        if (error || stderr) reject(new Error('Project action unavailable'))
        else resolve(stdout)
      })
    })
    return JSON.parse(text)
  }
}

function contained(root: string, target: string) {
  const rel = path.win32.relative(root, target)
  return !path.win32.isAbsolute(rel) && rel !== '..' && !rel.startsWith('..\\')
}

const setName = 'Enter a short code name starting with a lowercase letter. Use only a to z and digits.'
const createdAction = 'Open in New Window'
const approve = 'Create Project'
const review = 'Read Starter Note'

type Send = (message: object) => void
type FileStamp = typeof stamp

// Recheck the reviewed bytes immediately before handing the folder to VS Code. No other file may
// have appeared in the meantime. A matching filename or file identity alone cannot prove this.
function reviewedFolder(note: string, identity: string, brief: string) {
  const directory = path.dirname(note)
  const entries = fs.opendirSync(directory)
  try {
    requireValid(entries.readSync()?.name === 'SINTER-START.md' && entries.readSync() === null)
  } finally { entries.closeSync() }
  const expected = Buffer.from(brief)
  const fd = fs.openSync(note, 'r')
  try {
    const st = fs.fstatSync(fd, { bigint: true })
    requireValid(st.isFile() && st.nlink === 1n && st.size === BigInt(expected.length) &&
      identity.split('/')[0] === [st.dev, st.ino, st.birthtimeNs].join(':'))
    const actual = Buffer.alloc(expected.length + 1)
    requireValid(fs.readSync(fd, actual) === expected.length && actual.subarray(0, expected.length).equals(expected))
  } finally { fs.closeSync(fd) }
}

async function prepare(v: typeof vs, current: () => boolean, folder: Folder | undefined, selection: Pick, selected: Card,
    run: Planner, send: Send, identity: FileStamp, verify = reviewedFolder): Promise<boolean> {
  let creating = false, created = false
  const cancel = () => {
    if (current()) send({ kind: 'cancel' })
    return false
  }
  try {
    const choice = await v.window.showOpenDialog({
      title: 'Choose the parent folder for the new project', openLabel: 'Review Here',
      canSelectFolders: true, canSelectFiles: false, canSelectMany: false,
    })
    if (!current() || !choice) return cancel()
    requireValid(choice.length === 1)
    const uri = choice[0]
    requireValid(uri.scheme === 'file' && !uri.authority && !uri.query && !uri.fragment)
    const parent = uri.fsPath
    const mark = identity(parent)
    const name = selection.name || await v.window.showInputBox({
      title: 'Project code name', prompt: 'A new folder in ' + display(parent),
      validateInput: value => safeName(value) ? undefined : setName,
    })
    if (!current() || name === undefined) return cancel()
    requireValid(safeName(name))
    const to = path.win32.join(parent, name)
    requireValid(!folder || !contained(folder.root, to))
    const target: Plan = { template: selected.id, coordinator: selection.coordinator, name, parent }
    const plan = await run({ ...target, action: 'plan' })
    if (!current()) return false
    requireValid(object(plan) && plan.action === 'plan' && digest(plan.token) && plan.folder === to &&
      card(plan.template) && JSON.stringify(plan.template) === JSON.stringify(selected) &&
      plan.coordinator === target.coordinator && plan.file === 'SINTER-START.md' &&
      typeof plan.brief === 'string' && plan.brief.length > 0 && plan.brief.length <= 65536 &&
      !/[\p{Cf}\u0000-\u0009\u000b-\u001f\u007f]/u.test(plan.brief))
    const title = 'Create ' + display(name) + ' from ' + display(selected.label) + '?'
    const summary = 'New folder\n' + display(to) + '\n\nWrite one file, SINTER-START.md, with the starter brief and planned roles. ' +
      'No chat or model will start. Git and editor settings stay unchanged.'
    let answer = await v.window.showWarningMessage(title, { modal: true, detail: summary }, approve, review)
    if (!current()) return false
    if (answer === review) {
      answer = await v.window.showWarningMessage(title, {
        modal: true, detail: display(to) + '\n\n' + display(plan.brief),
      }, approve)
    }
    if (answer !== approve || !current()) return cancel()
    requireValid(identity(parent) === mark)
    creating = true
    // Never cancel or retry a potentially partial write. A planner failure needs inspection.
    const result = await run({ ...target, action: 'create', token: plan.token })
    requireValid(object(result) && result.action === 'created' && result.folder === to &&
      result.coordinator === target.coordinator && result.file === plan.file &&
      JSON.stringify(result.template) === JSON.stringify(selected) && words(result.prompt, 2048))
    const targetId = identity(to)
    const note = path.win32.join(to, 'SINTER-START.md')
    const noteId = identity(note, true)
    created = true
    if (!current()) {
      void v.window.showInformationMessage('Sinter created ' + display(to) + '. Open its starter note when ready.')
      return true
    }
    send({ kind: 'created', name, prompt: result.prompt })
    const open = await v.window.showInformationMessage('Created ' + display(to) + '.', createdAction)
    if (open === createdAction && current()) {
      requireValid(identity(to) === targetId && identity(note, true) === noteId)
      verify(note, noteId, plan.brief)
      requireValid(current() && identity(to) === targetId && identity(note, true) === noteId)
      await v.commands.executeCommand('vscode.openFolder', v.Uri.file(to), { forceNewWindow: true })
    }
    return true
  } catch (error) {
    const text = created ? 'Created the project. Check the folder before opening it manually.' :
      creating ? 'Creation was not verified. Check the chosen folder before trying again.' :
      failureText(error, 'Choose a new code name and a local parent outside existing projects. Reopen New Project if the templates changed.')
    if (created || !current()) void v.window.showWarningMessage(text)
    else send({ kind: 'error', text })
    return created
  }
}

function projectPicker(v: typeof vs, context: vs.ExtensionContext, render: Render,
    run = installed(context.extensionPath, () => bind(v)), identity: FileStamp = stamp) {
  let panel: vs.WebviewPanel | undefined, done = false, undelivered = false, retry: (() => void) | undefined
  const dispose = () => {
    const prior = panel
    panel = retry = undefined
    undelivered = false
    prior?.dispose()
  }
  function show() {
    const allowed = () => v.workspace.isTrusted && !v.workspace.workspaceFile && v.env.remoteName === undefined
    const empty = () => !v.workspace.workspaceFolders?.length
    const folder = bind(v)
    if (!allowed() || (!folder && !empty())) {
      void v.window.showInformationMessage('Open one trusted local folder or an empty Windows window to start a project.')
      return
    }
    if (panel && (!done || undelivered)) {
      panel.reveal(v.ViewColumn.One)
      retry?.()
      return
    }
    dispose()
    const assets = v.Uri.joinPath(context.extensionUri, 'resources', 'project')
    const next = v.window.createWebviewPanel('sinter.project', 'Sinter · New Project', v.ViewColumn.One, {
      enableScripts: true, enableForms: false, enableCommandUris: false,
      localResourceRoots: [assets], retainContextWhenHidden: true,
    })
    panel = next
    done = false
    let busy = false, revision = '', cards: Card[] = []
    const validWindow = (): boolean => {
      if (next !== panel || !allowed()) return false
      const now = bind(v)
      return folder ? now?.folder === folder.folder && now.root === folder.root && now.stamp === folder.stamp : empty()
    }
    // A hidden webview may reject a result. Retain only the response, never the request or token.
    let response: object | undefined, sending = false
    const deliver = async () => {
      const value = response
      if (sending || !value || !next.visible || !validWindow()) return
      sending = true
      try {
        if (await next.webview.postMessage(value) && value === response && validWindow()) {
          response = undefined
          undelivered = false
        }
      } catch { /* Keep the response for the next reveal. */ }
      finally {
        sending = false
        if (response && value !== response) void deliver()
      }
    }
    const send: Send = message => {
      if (!validWindow()) return
      response = message
      undelivered = true
      void deliver()
    }
    retry = () => { void deliver() }
    next.onDidChangeViewState(retry)
    const receive = async (input: unknown) => {
      if (!validWindow() || done || busy || !object(input)) return
      busy = true
      try {
        if (input.kind === 'ready' && Object.keys(input).length === 1) {
          const result = await run({ action: 'list' })
          requireValid(object(result) && result.action === 'list' && Array.isArray(result.templates) &&
            result.templates.length <= 512 && result.templates.every(card) &&
            new Set(result.templates.map(t => t.id)).size === result.templates.length)
          cards = result.templates
          revision = crypto.randomBytes(24).toString('hex')
          send({ kind: 'state', revision, templates: cards, core: result.core,
            review: result.review, skills: result.skills, warning: result.warning })
        } else if (valid(input, revision)) {
          const chosen = cards.find(t => t.id === input.template)
          requireValid(chosen)
          const created = await prepare(v, validWindow, folder, input, chosen, run, send, identity)
          if (next === panel) done = created
        } else send({ kind: 'error', text: 'Reopen New Project to review the latest templates.' })
      } catch (error) {
        send({ kind: 'error', text: failureText(error, 'The project planner is unavailable. Check the installed Sinter files and Python.') })
      } finally {
        busy = false
      }
    }
    next.onDidDispose(() => { if (panel === next) panel = retry = undefined })
    next.webview.onDidReceiveMessage(input => { void receive(input) })
    next.webview.html = render(v, next.webview, assets, 'starter.css')
  }
  return { show, dispose }
}

export type ProjectApi = { projectPicker: typeof projectPicker }
module.exports = { projectPicker, prepare, valid, args, environment, contained, safeName, reviewedFolder, installed }
