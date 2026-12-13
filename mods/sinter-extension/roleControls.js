// Native review only. The adapter owns registration, policy, release and the atomic revision check.
'use strict'

const { randomBytes } = require('node:crypto')
const policies = new Map([['manual', 'Manual'], ['suggest', 'Suggest'], ['automatic', 'Automatic']])
const tools = new Map(Object.entries({ claude: 'Claude Code', codex: 'Codex' }))
const reasons = new Map([
  ['available', 'Available for this role.'], ['capacity', 'Has capacity for this work.'],
  ['continuity', 'Has context for this work.'], ['unavailable', 'Not available for handoff.'],
])
const positive = n => Number.isSafeInteger(n) && n > 0
const key = () => 'v' + randomBytes(16).toString('hex')
function check(ok) {
  if (!ok) throw new Error('Role review unavailable')
}

function issue(scope, snapshot) {
  const { folder, project, board } = scope
  check(positive(scope.revision) && typeof project === 'string' && /^[a-f0-9]{64}$/.test(project))
  check(snapshot && Object.isFrozen(snapshot) && snapshot.folder === folder && snapshot.project === project &&
    snapshot.board === board && Array.isArray(snapshot.seats) && Object.isFrozen(snapshot.seats) &&
    snapshot.seats.length > 0 && snapshot.seats.length <= board.sessions.length)
  const roles = new Set(), rows = new Map(), byRow = Object.create(null)
  for (const seat of snapshot.seats) {
    const { row, role, active, alternatives, policy, canHandoff, canChangePolicy, suggested } = seat
    check(Object.isFrozen(seat) && positive(role) && !roles.has(role) && positive(seat.revision) &&
      seat.uncertain === false && seat.complete === true && board.sessions.includes(row) &&
      /^s[0-9a-f]{24}$/.test(row.key) && !rows.has(row.key))
    check(policies.has(policy) && typeof canHandoff === 'boolean' && typeof canChangePolicy === 'boolean' &&
      Array.isArray(alternatives) && Object.isFrozen(alternatives) && alternatives.length <= 8)
    roles.add(role)
    const slots = new Set(), targets = new Map(), approved = []
    function display(run) {
      check(Object.isFrozen(run) && run.kind === 'session' && run.project === project && run.role === role &&
        tools.has(run.tool) && positive(run.slot) && !slots.has(run.slot) && positive(run.generation) &&
        typeof run.eligible === 'boolean')
      slots.add(run.slot)
      return { kind: 'session', key: key(), label: tools.get(run.tool) + ' · chat ' + run.slot }
    }
    check(active.eligible === true)
    const visible = { policy, active: display(active), canHandoff: canHandoff && seat.released === true &&
      policy !== 'automatic', canChangePolicy, alternatives: [] }
    for (const run of alternatives) {
      const option = display(run)
      check(reasons.has(run.reason) && typeof run.approved === 'boolean' && (!canHandoff || run.eligible))
      if (run.approved) approved.push(option.label)
      if (run === suggested) visible.suggested = option.key
      if (visible.canHandoff) targets.set(option.key, { run, label: option.label })
      visible.alternatives.push({ ...option, approved: run.approved, reason: reasons.get(run.reason) })
    }
    check((suggested === undefined || policy === 'suggest' && visible.suggested) &&
      (policy !== 'automatic' || approved.length > 0))
    byRow[row.key] = visible
    rows.set(row.key, { seat, source: visible.active.label, targets, approved })
  }
  return { rows, view: { version: 1, byRow } }
}

// Exact structured-clone request. Capture all primitives before yielding to the modal.
function intent(msg, frame) {
  const handoff = msg.kind === 'roleHandoff'
  const fields = ['kind', 'version', 'row', 'revision', handoff ? 'target' : 'policy']
  check(Object.getPrototypeOf(msg) === Object.prototype && Reflect.ownKeys(msg).length === fields.length &&
    fields.every(k => Object.hasOwn(msg, k)) && msg.version === 1 && msg.revision === frame.scope.revision)
  const { seat, source, targets, approved } = frame.rows.get(msg.row)
  const project = frame.scope.folder.root
  check(project && !/[\p{C}\p{Zl}\p{Zp}]/u.test(project))
  const detail = project + '\nActive session · ' + source + '\n'
  if (handoff) {
    const target = targets.get(msg.target)
    check(target)
    return { seat, title: 'Hand off role ' + seat.role + '?', detail: detail + 'Incoming session · ' + target.label,
      confirm: 'Hand off', method: 'handover', value: target.run }
  }
  const mode = msg.policy
  check(msg.kind === 'rolePolicy' && seat.canChangePolicy && policies.has(mode) && mode !== seat.policy &&
    (mode !== 'automatic' || approved.length > 0))
  return { seat, title: 'Change policy for role ' + seat.role + '?', confirm: 'Confirm policy',
    detail: detail + policies.get(seat.policy) + ' → ' + policies.get(mode) +
      (mode === 'automatic' ? '\nAfter release, only these approved sessions can take over:\n' + approved.join('\n') : ''),
    method: 'reviewPolicy', value: mode }
}

function same(a, b) {
  return a && b && a.folder === b.folder && a.project === b.project && a.board === b.board &&
    a.panel === b.panel && a.revision === b.revision
}

class RoleHost {
  constructor(window, service, scope) {
    this.window = window
    this.service = service
    this.scope = scope
  }

  reset() { this.frame = undefined }

  view() {
    if (!this.service || this.busy) return
    try {
      const scope = this.scope()
      if (!scope) return this.reset()
      if (same(scope, this.frame?.scope)) return this.frame.view
      this.reset()
      const { read, handover, reviewPolicy } = this.service
      check([read, handover, reviewPolicy].every(f => typeof f === 'function'))
      const snapshot = read.call(this.service, scope.folder, scope.project, scope.board)
      const data = issue(scope, snapshot)
      check(same(scope, this.scope()))
      this.frame = { scope, snapshot, read, handover, reviewPolicy, ...data }
      return data.view
    } catch { this.reset() }
  }

  verify(frame) {
    const { folder, project, board, panel } = frame.scope
    check(same(frame.scope, this.scope()) && this.frame === frame && this.service.read === frame.read)
    check(this.service.read(folder, project, board) === frame.snapshot)
    check(same(frame.scope, this.scope()) && this.frame === frame && panel.active === true && panel.visible === true &&
      this.service.handover === frame.handover && this.service.reviewPolicy === frame.reviewPolicy)
  }

  async review(msg) {
    if (this.busy) { this.reset(); return false }
    this.busy = true
    const frame = this.frame
    try {
      check(frame)
      const action = intent(msg, frame)
      this.verify(frame)
      const choice = await this.window.showWarningMessage(action.title, { modal: true, detail: action.detail }, action.confirm)
      if (choice !== action.confirm) return true
      this.verify(frame)
      return await frame[action.method].call(this.service, frame.snapshot, action.seat, action.value) === true
    } catch { return false }
    finally { this.reset(); this.busy = false }
  }
}

module.exports = { RoleHost }
