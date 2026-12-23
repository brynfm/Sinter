// Board page part: the usage level: the marker beside the clock and the Level row, first under Accounts.
// Parts share one scope: the build joins them, in tsconfig.json `files` order, into app.js (one classic script).

const LEVEL_SESSIONS = 'Sessions started before a change keep the old level until restarted.'

// The marker: `L<number>`, or `L–` with no level recorded or read. Null (hidden) in data from before levels.
const levelMark = (level: BoardLevel | null | undefined): { text: string; label: string; title: string } | null => {
  if (level === undefined) return null
  if (level === null) return { text: 'L–', label: 'Usage level: could not be read', title: 'The usage level could not be read.' }
  if (level.name === null) return { text: 'L–', label: 'Usage level: not recorded', title: `Usage level: not recorded. ${level.scope}` }
  const name = `Usage level: ${level.name}, ${level.number} of ${level.names.length}`
  return { text: `L${level.number}`, label: name, title: `${name}. ${level.scope} ${LEVEL_SESSIONS}` }
}

// Opens the System fold at Accounts, where the Level row is.
const showAccounts = (): void => {
  document.getElementById('system')?.setAttribute('open', '')
  document.getElementById('accounts')?.scrollIntoView({ behavior: still ? 'auto' : 'smooth', block: 'center' })
}

const renderLevelMark = (level: BoardLevel | null | undefined): void => {
  const el = document.getElementById('level') // an older index.html has none
  if (!el) return
  const mark = levelMark(level)
  el.hidden = !mark
  if (!mark) return
  fill(el, mark.text)
  el.title = mark.title
  el.setAttribute('aria-label', `${mark.label}. Show it under Accounts.`)
  el.onclick = showAccounts
}

// The page can be newer than the window's extension until a reload: one that drops setLevel gets no buttons.
let setsLevel = false
const extensionSetsLevel = (message: { setsLevel?: unknown }): void => { setsLevel = message.setsLevel === true }

// The Level row. Its buttons only name a level: the extension shows VS Code's own confirm, and only that runs a change.
// `keep` is a request like an account's; off while it waits. A browser page: text only.
const levelRow = (level: BoardLevel | null | undefined): HTMLElement[] => {
  if (level === undefined) return []
  if (level === null) return [h('dt', {}, 'Level'), h('dd.muted', {}, 'could not be read')]
  const keep = level.name === null ? null : control(`keep ${level.name}`,
    'Hides this hint until the level or your largest tracked plan changes', asked.levelKeep ? null : { levelKeep: true })
  return [h('dt', {}, 'Level'), h('dd.level-row', {}, level.name ?? 'not recorded',
    setsLevel ? controls(...level.names.map(name => h('button.ctl', { type: 'button', 'aria-pressed': String(name === level.name),
      'data-focus': `level:${name}`, title: `Asks first, then installs Sinter at level ${name} in a terminal`,
      onclick: () => vscode?.postMessage({ type: 'setLevel', level: name }) }, name))) : null,
    h('p', {}, level.scope),
    vscode && !setsLevel ? h('p', {}, 'Reload this window to change it here.') : null,
    level.hint ? h('p', {}, level.hint, controls(keep)) : null)]
}
