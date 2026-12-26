// The session board's page. Data: `window.__BOARD__`, set by board-data.js, which the coordinator mod rewrites within
// seconds of a change and at least every two minutes (shape: coordinator/hooks/board.ts, DashboardData). Opened as a
// file, the page re-loads that script every 10 s; in the VS Code side bar the extension posts the data in instead. A load that fails, or a file caught
// half-written, keeps the last good data.

// Board page part, the entry (last): the test's exports, then the page's start.
// Parts share one scope: the build joins them, in tsconfig.json `files` order, into app.js (one classic script).

// Loaded by a test (sinter-extension/test/page.test.js): hand over the pure parts and draw nothing.
if (typeof module === 'object' && module.exports)
  module.exports = { themeForVsCode, browserTheme, stillChoice, span, needsYou, holdsClearance, kindOf, asleep, counts, sorted, heightOf, stateText, needsOf, needKey, runLine, askMarks, boardNeedsCount, askSummaryText, askNudgeText, relayedText, decidedText, renderRelayed, renderNeeds, needGroups, needCount, needWhenText, needGroupOpen, needGroupToggled, needChoicesKept, merge,
    doingOf, byActivity, needChanges, needRow, needGroupRow, spaceForRow,
    spaceGroups, boardView, foldKey, pageColors, pagePainter, sidebarTheme,
    signatures, changedIds, usageAsOf, staleness, pace, dayLine, coordinatorLine, today, stepped, recentResults,
    accountPace, combinedPace, weekView, daysText, weekSuffix, accountRowText, gaugeFableText, fableMarkView, accountsTotalText, accountChoices, accountsNote, fiveHourShown, placesOf, agentBoxes, agentsText, agentsTotal, backgroundLineText, backgroundBoxes, usageItems, readoutWords, placeWhy, placeHolders, agEntries, agBlock, piEntries, piBlock, codexEntries, codexBlock,
    stuckKind, stuckLabel, paceText, statusAge, emptyTabsLine, weekDaysOf, waitSaidByStuck, termTarget, coordinatorEntry, totalChoices, coordinatorBar, needOpens, fillOf, columnOf, GRAPH_COLD, GRAPH_FLOOR, closedColumns, openMeText, canCloseMark, unseenMark, closeControl,
    jobsByStage, jobsBySession, jobRow, doneToday, earlierJobs, stageDots, jobProgress, jobTags, needLead, keptChoice, openAllText, dayModeText, remoteMark, roadmapLink,
    jobsViewOf, nextOf, dayTasks, foldedCounts, parkText, filterBoard, modeMark, modeRequest, projectFacts, projectStateClass,
    projectTasks, projectsOf, keepFocus, keepVisibleFocus, projectDocsLine, tokenCount, tokensView, scannedText, renderTokens, renderPiSpend, piCapRefused, renderSinterUpdate, levelMark, renderLevelMark, levelRow, extensionSetsLevel, renderAccounts, PI_CAP_USD_MOST,
    troubleLines, goneSummary, goneMark, goneRow, sessionRow, reopenTitle, nestRows, nestedClass, groupNested, spaceRows, otherParent, projectRowFacts, projectLeadLine, systemTitle, systemOpens, footLines, iconColours, foldMark, stageTitle,
    renderRoles, roleLineText, roleMemberText, roleBoard, roleGroup, roleMemberLine }

// The page itself, drawn only with a DOM: a test load has none and stops at the exports above.
const start = (): void => {
  // ---- Filter box (j92): typing filters Jobs and Sessions; Esc clears it ------------------------------------------

  const filterBox = byId('filter')
  const activity = document.getElementById('activity-filter')
  if (activity) {
    for (const [value, label] of [['all', 'All'], ['busy', 'Busy'], ['idle', 'Idle']] as const) {
      const control = h('button.ctl', { type: 'button', 'aria-pressed': String(activityFilter === value), onclick: () => {
        activityFilter = value
        for (const other of Array.from(activity.children)) other.setAttribute('aria-pressed', String(other === control))
        renderSessions(data && data.board, new Set())
      } }, label)
      activity.append(control)
    }
  }
  if (filterBox instanceof HTMLInputElement) {
    const refilter = () => {
      filterText = filterBox.value
      renderJobs(data && data.board)
      renderSessions(data && data.board, new Set())
    }
    filterBox.addEventListener('input', refilter)
    filterBox.addEventListener('keydown', e => {
      if (e.key !== 'Escape') return
      filterBox.value = ''
      refilter()
    })
  }

  // ---- Roadmap link: a browser tab's; the side bar has the view's toolbar button (extension) ----

  byId('roadmap').hidden = Boolean(vscode)
  byId('roadmap').addEventListener('click', e => {
    if (roadmapLink(data ? data.board : null).missing) {
      e.preventDefault()
      byId('roadmap').textContent = 'Run sessions.py roadmap'
    }
  })

  // ---- Theme (j23): the side bar follows VS Code's; a browser tab has its own switch ----------------------------------

  const paint = pagePainter(document.documentElement)
  const showTheme = (name: string, colors: string[] | null): void => {
    paint(name, colors)
    iconState = null // the tab icon wears the theme's tokens: drawn again at the next tick
  }
  let readTheme = (): void => {} // a browser tab's, again after each theme.js read
  if (vscode) {
    const { follow, receive } = sidebarTheme(() =>
      themeForVsCode(document.body.dataset.vscodeThemeName, document.body.classList.contains('vscode-light')), showTheme)
    window.addEventListener('message', event => receive(event.data))
    follow()
    new MutationObserver(follow).observe(document.body, { attributes: true, attributeFilter: ['class', 'data-vscode-theme-name'] })
  } else {
    const kept = keptChoice('theme', 'sinter-theme')
    const box = document.createElement('span')
    box.className = 'theme-switch'
    box.setAttribute('role', 'group')
    box.setAttribute('aria-label', 'Theme')
    let base: string | undefined
    let colors: string[] | null = null
    const paintTheme = (): void => {
      const deviceLight = typeof window.matchMedia === 'function' && window.matchMedia('(prefers-color-scheme: light)').matches
      const now = browserTheme(base, kept.read(), deviceLight, !!colors)
      if (now === 'custom' && base) showTheme(base, colors)
      else showTheme(now, null)
      for (const button of Array.from(box.children) as HTMLElement[]) button.setAttribute('aria-pressed', String(button.dataset.theme === now))
    }
    const choice = (name: string, label: string): HTMLButtonElement => {
      const button = document.createElement('button')
      button.type = 'button'
      button.textContent = label
      button.dataset.theme = name
      button.addEventListener('click', () => {
        kept.write(`${name} ${themeScope(base, !!colors)}`)
        paintTheme()
      })
      return button
    }
    for (const [name, label] of THEMES) box.append(choice(name, label))
    const custom = choice('custom', 'Custom')
    readTheme = () => {
      base = window.__THEME__
      colors = pageColors(base, window.__SINTER_COLORS__)
      if (colors && !custom.parentNode) box.append(custom)
      if (!colors) custom.remove()
      paintTheme()
    }
    readTheme()
    const row = document.getElementById('theme-row') // in the System fold (j105 D5); an older index.html has none
    if (row) {
      row.hidden = false
      row.append('Theme', box)
    } else byId('roadmap').after(box)
  }

  // ---- Motion switch -------------------------------------------------------------------------------------------------

  const storedStill = (): boolean | undefined => {
    if (vscode) {
      const kept = (vscode.getState() || {}).still
      return typeof kept === 'boolean' ? kept : undefined
    }
    const kept = localStorage.getItem(STILL_KEY)
    return kept === null ? undefined : kept === '1'
  }
  const readStill = (): boolean => {
    const reduced = typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
    try {
      return stillChoice(storedStill(), reduced)
    } catch {
      return reduced // storage refused (a private window): the device decides
    }
  }
  const writeStill = (value: boolean): void => {
    try {
      if (vscode) vscode.setState({ ...(vscode.getState() || {}), still: value })
      else localStorage.setItem(STILL_KEY, value ? '1' : '0')
    } catch {
      // Storage refused (a private window): the switch still works until the page closes.
    }
  }
  const showStill = (): void => {
    byId('board').classList.toggle('still', still)
    const button = byId('motion')
    button.textContent = 'Motion' // its state is aria-pressed alone; set here for an older index.html's bracketed text
    button.setAttribute('aria-pressed', String(!still))
  }
  still = readStill()
  showStill()
  byId('motion').addEventListener('click', () => {
    still = !still
    writeStill(still)
    showStill()
  })

  // ---- Data in -----------------------------------------------------------------------------------------------------

  if (vscode) {
    window.addEventListener('message', event => {
      const message = event.data as ExtensionMessage | null | undefined // the extension's posts
      if (message && message.type === 'board') {
        extensionSetsLevel(message)
        accept(message.data)
      }
      if (message && message.type === 'pending' && Number.isInteger(message.count)) {
        pending = message.count
        if (pending === 0) asked = {} // applied or refused: the board and the results say which
        keepVisibleFocus(document, () => renderGauges(data && data.board))
      }
      if (message && message.type === 'openAll' && Number.isInteger(message.done) && Number.isInteger(message.total)) {
        openAllProgress = { done: message.done, total: message.total }
        renderOpenAll()
      }
      if (message && message.type === 'capRefused' && typeof message.provider === 'string') piCapRefused(message.provider)
      if (message && message.type === 'terminals' && Array.isArray(message.ids)) {
        terminalIds = new Set(message.ids)
        renderSessions(data && data.board, new Set())
      }
    })
    renderOpenAll()
    vscode.postMessage({ type: 'ready' })
  } else {
    // A file:// page cannot fetch, so it loads the data as a script. Clear the slot first: a file caught
    // half-written fails to parse and leaves it empty, and the last good data stays.
    const reload = (): void => {
      window.__BOARD__ = undefined
      const script = h('script', { src: `board-data.js?t=${Date.now()}` })
      const done = () => {
        script.remove()
        if (window.__BOARD__) accept(window.__BOARD__)
      }
      script.addEventListener('load', done)
      script.addEventListener('error', done)
      document.body.append(script)
      // VS Code's theme may have changed since this tab opened. No file: left as it is.
      // Older publishers write only the base. Keep the last good selection locally until a script loads.
      window.__SINTER_COLORS__ = undefined
      const theme = h('script', { src: `theme.js?t=${Date.now()}` })
      theme.addEventListener('load', () => { theme.remove(); readTheme() })
      theme.addEventListener('error', () => theme.remove())
      document.body.append(theme)
    }
    if (window.__BOARD__) accept(window.__BOARD__)
    setInterval(reload, POLL_MS)
  }

  render()
  setInterval(live, 1000)
  setInterval(() => { if (data && Date.now() - receivedAt >= 15_000) render() }, 30_000) // idle times move on
}
if (typeof document !== 'undefined') start()
