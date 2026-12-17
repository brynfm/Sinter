// Board page part: Pi plan use (j484), paid spend this month (board `pi.spend`, j402), and on a capped provider's row
// the side bar's Set cap (j417): a `setCap` message; the extension types `pi models budget` into a terminal, unrun
// (j438): only the user's Enter applies it. No request file, so nothing waits and `asked` is never set.
// Parts share one scope: the build joins them, in tsconfig.json `files` order, into app.js (one classic script).

type PiSpendRow = import('../hooks/board').PiSummary['spend'][number]
type PiPlanRow = import('../hooks/board').PiPlanRow

const PI_LEVELS_SHOWN = ['warn', 'wind-down', 'spent'] // sessions_pi_board.py SHOWN_LEVELS
// What is typed in a cap box, by provider: kept through Save and redraws (a refusal keeps it to fix), dropped once
// the board shows that cap.
const piCapDrafts = new Map<string, string>()
// Focus and selection alone are not edits. A typed "12." can still report the current cap of 12.
const piCapEditing = new WeakSet<Element>()
// Providers whose Set cap typed a command: the row says where it went until the board shows that cap.
const piCapTyped = new Set<string>()
const PI_CAP_TYPED = 'typed into the Sinter: set cap terminal: press Enter to apply'
let piSpendBoard: Board | null | undefined = null // the last drawn: Save redraws it
// Copy of board.ts CAP_USD_MOST (a page test pins it): the row says typed only for what capCommand takes (fix M2).
const PI_CAP_USD_MOST = 10000
const piCapTakes = (usd: number): boolean =>
  usd >= 0 && usd <= PI_CAP_USD_MOST && Math.abs(usd * 100 - Math.round(usd * 100)) <= 1e-6
const piCapCommand = (provider: string): string => `sessions.py pi models budget ${provider} --monthly-usd N`
const dollars = (usd: number): string => `$${usd.toFixed(2)}`

// A capped row's Set cap: a number box (the cap, or what is typed) and Save; Save posts the box's number, nothing when
// it is not one. The extension refuses a bad value with a warning; `pi models budget` checks it again.
const piCapControl = (provider: string, cap: number): HTMLElement | null => {
  if (!vscode) return null
  const box = h('input.cap', { type: 'number', min: 0, step: 0.01, value: piCapDrafts.get(provider) ?? String(cap),
    'aria-label': `${provider} monthly cap, USD`, 'data-focus': `pi-cap:${provider}`,
    oninput: () => { piCapEditing.add(box); piCapDrafts.set(provider, box.value) },
    onblur: () => {
      if (!piCapEditing.delete(box) || box.value === '') return
      // Removing a focused editor during recovery can fire blur with stale spend in the new board.
      const pi = piSpendBoard?.pi
      if (!pi || Object.prototype.hasOwnProperty.call(pi, 'diagnostic')) return
      const current = pi.spend?.find(row => row.provider === provider)
      if (Number(box.value) === current?.budget) piCapDrafts.delete(provider)
    } }) as HTMLInputElement
  const save = (): void => {
    const text = String(box.value ?? '').trim()
    const usd = Number(text)
    if (text === '' || !Number.isFinite(usd)) return
    vscode?.postMessage({ type: 'setCap', provider, usd }) // a refused value too: the extension's warning names it
    if (piCapTakes(usd)) piCapTyped.add(provider)
    else piCapTyped.delete(provider)
    redrawPiSpend()
  }
  return controls(box, h('button.ctl', { type: 'button', onclick: save, 'data-focus': `pi-save:${provider}`,
    title: `Set ${provider}'s monthly Pi cap in USD, shared by every workspace: the command is ${PI_CAP_TYPED}. ` +
      `Without the side bar: ${piCapCommand(provider)}` },
  'Set cap'))
}

// The extension's capRefused: nothing was typed for this provider, so its row drops the hint.
const piCapRefused = (provider: string): void => {
  if (piCapTyped.delete(provider)) redrawPiSpend()
}

// Save and refusal can move controls when the acknowledgement wraps.
const redrawPiSpend = (): void => keepVisibleFocus(document, () => renderPiSpend(piSpendBoard))

// Span both gauge columns so a plan name never widens the provider column beside a cap box.
const piPlanCount = new Intl.NumberFormat('en-US')
const piPlanWindow = (period: string, tokens: number, reads: number): HTMLElement =>
  h('div', {}, `${period} · ${piPlanCount.format(tokens)} tokens, `,
    h('span', { style: { display: 'inline-block', maxWidth: '100%' } }, `${piPlanCount.format(reads)} cache reads`))

const piPlanDetails = (row: PiPlanRow): HTMLElement => {
  const { out, workerRuns7d: runs } = row
  const warning = !out ? null : out.until === null
    ? h('div', {}, 'out until cleared · After access returns, run this Sinter command ',
      h('code', {}, `sessions.py pi models plan-clear ${row.provider}`))
    : h('div', {}, 'out until ', h('time', { datetime: out.until }, out.until.replace('T', ' ').replace(/Z$/, ' UTC')))
  return h(`dd.usage${out ? '.warn' : ''}`, { style: { overflowWrap: 'anywhere' } },
    h('div', { style: { minWidth: '0' } },
      piPlanWindow('5 h', row.tokens5h, row.cacheRead5h),
      piPlanWindow('7 d', row.tokens7d, row.cacheRead7d),
      h('div', {}, `${piPlanCount.format(runs)} worker run${runs === 1 ? '' : 's'} in 7 d`),
      warning))
}

const renderPiSpend = (board: Board | null | undefined): void => {
  piSpendBoard = board
  const el = document.getElementById('pi-spend') // an older index.html has none
  if (!el) return
  const title = document.getElementById('pi-title')
  if (board?.pi && Object.prototype.hasOwnProperty.call(board.pi, 'diagnostic')) {
    // A stale spend row must never acknowledge a draft or offer a cap change during recovery.
    const detail = (text: string, warn = false): HTMLElement =>
      h(warn ? 'dd.usage.warn' : 'dd.usage', { style: { overflowWrap: 'anywhere' } },
        h('span', { style: { minWidth: '0' } }, text))
    el.hidden = false
    if (title) {
      title.hidden = false
      fill(title, 'Pi configuration')
    }
    const diagnostic = board.pi.diagnostic
    const hasText = (value: unknown): boolean => typeof value === 'string' && value.trim().length > 0
    if (!diagnostic || typeof diagnostic !== 'object' || Array.isArray(diagnostic) || !hasText(diagnostic.warning)
      || !Array.isArray(diagnostic.budgets) || !diagnostic.budgets.every(hasText)) {
      fill(el, h('dt.wide', {}, 'Configuration unavailable'), detail('Unreadable Pi diagnostic.', true))
      return
    }
    const { warning, budgets } = diagnostic
    fill(el, h('dt.wide', {}, 'Provider name conflict'), detail(warning, true),
      budgets.length ? h('dt.wide', {}, 'Configured limits') : null, budgets.map(text => detail(text)))
    return
  }
  const rows: PiSpendRow[] = (board && board.pi && board.pi.spend) || []
  // A number input's value cannot represent a partial sign, decimal or selection.
  // Leave its entire control group connected while updating the figures and neighbouring rows.
  const active = document.activeElement
  const key = active && el.contains(active) ? active.getAttribute('data-focus') : null
  const matching = key ? rows.filter(row => key === `pi-cap:${row.provider}` || key === `pi-save:${row.provider}`) : []
  const unique = matching.length === 1 && matching[0].budget !== null &&
    [...el.querySelectorAll('[data-focus]')].filter(node => node.getAttribute('data-focus') === key).length === 1
  const editor = unique && key?.startsWith('pi-cap:') ? active as HTMLInputElement : null
  const held = editor?.closest('dd')
  const out: HTMLElement[] = []
  for (const row of rows) {
    const existing = row === matching[0] ? held : null
    const draft = piCapDrafts.get(row.provider)
    if (draft !== undefined && draft !== '' && row.budget !== null && Number(draft) === row.budget) {
      if (!existing || !editor || !piCapEditing.has(editor)) piCapDrafts.delete(row.provider)
      piCapTyped.delete(row.provider) // applied: the board shows it
    }
    const warn = PI_LEVELS_SHOWN.includes(row.level)
    if (existing && editor && !piCapDrafts.has(row.provider) && editor.value !== String(row.budget))
      editor.value = String(row.budget)
    const figures = existing ? existing.children[0] as HTMLElement : h('span')
    fill(figures,
      row.budget === null ? null : meter(row.budget > 0 ? row.usd / row.budget : 1, warn),
      dollars(row.usd) + (row.budget === null ? '' : ` of ${dollars(row.budget)}`) + (warn ? ` (${row.level})` : ''),
      piCapTyped.has(row.provider) ? h('span.muted', {}, ` ${PI_CAP_TYPED}`) : null)
    const cell = existing || h('dd', { title: `Set the cap: ${piCapCommand(row.provider)}` },
      figures, row.budget === null ? null : piCapControl(row.provider, row.budget))
    cell.className = warn ? 'warn' : ''
    out.push(h('dt', {}, row.provider), cell)
  }
  const plans = Array.isArray(board?.pi?.plan) ? board.pi.plan : [] // a malformed plan never blanks the section
  for (const plan of plans) {
    out.push(h('dt.wide', { title: 'Estimated session use on this machine. Worker runs counted separately.',
      style: { overflowWrap: 'anywhere' } }, `ChatGPT plan (${plan.provider})`), piPlanDetails(plan))
  }
  el.hidden = out.length === 0
  if (title) {
    title.hidden = el.hidden
    const label = !plans.length ? 'Pi spend this month' : rows.length ? 'Pi plan use and monthly API spend' : 'Pi plan use'
    if (title.textContent !== label) fill(title, label)
  }
  if (!unique) return fill(el, out)
  if (!held) return keepFocus(document, () => el, () => fill(el, out))
  for (const child of [...el.children]) if (child !== held) el.removeChild(child)
  const index = out.indexOf(held)
  held.before(...out.slice(0, index))
  held.after(...out.slice(index + 1))
}
