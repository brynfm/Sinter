// Sinter's colours against the ground each sits on: text at least TEXT_FLOOR (WCAG AA), icons and marks at least
// MARK_FLOOR (WCAG non-text), so dim text still reads on a dim or badly set screen (CIDE j494: ignored files were
// #4a4a4a on #050505, 2.3:1, unreadable on the user's other screens). A new foreground key fails until it is listed.
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const THEMES = ['sinter', 'sinter-light', 'sinter-dark'].map(name =>
  [name, JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'themes', `${name}-color-theme.json`), 'utf8'))])
let theme = THEMES[0][1]
let colors = theme.colors
const each = (title, check) => {
  for (const [name, read] of THEMES) test(`${name}: ${title}`, () => { theme = read; colors = read.colors; check() })
}
const TEXT_FLOOR = 4.5
const MARK_FLOOR = 3

// Grounds: a key, or [a translucent key, the key it lies over]. Rows: plain, hovered, selected in an unfocused list
// (a focused selection draws its label in list.activeSelectionForeground, decorations included).
const BASE = 'sideBar.background'
const ROW = [BASE, 'list.hoverBackground', 'list.inactiveSelectionBackground']
const WIDGET = 'editorWidget.background'
// The editor and its cursor line; a selection's tint is left out: it lasts only while text is selected.
const EDITOR = ['editor.background', 'editor.lineHighlightBackground']

const TEXT = {
  'foreground': [...ROW, WIDGET],
  'descriptionForeground': [...ROW, WIDGET],
  'disabledForeground': [BASE, 'menu.background'],
  'errorForeground': [BASE, WIDGET],
  'textLink.foreground': [...EDITOR, 'textBlockQuote.background', 'editorHoverWidget.background'],
  'textLink.activeForeground': EDITOR,
  'textPreformat.foreground': ['textPreformat.background'],
  'button.foreground': ['button.background', 'button.hoverBackground'],
  'button.secondaryForeground': ['button.secondaryBackground', 'button.secondaryHoverBackground'],
  'input.foreground': ['input.background'],
  'input.placeholderForeground': ['input.background'],
  'inputOption.activeForeground': [['inputOption.activeBackground', 'input.background']],
  'dropdown.foreground': ['dropdown.background'],
  'checkbox.foreground': ['checkbox.background'],
  'badge.foreground': ['badge.background'],
  'activityBarBadge.foreground': ['activityBarBadge.background'],
  'list.activeSelectionForeground': ['list.activeSelectionBackground'],
  'list.inactiveSelectionForeground': ['list.inactiveSelectionBackground'],
  'list.hoverForeground': ['list.hoverBackground'],
  'list.highlightForeground': [...ROW, 'list.activeSelectionBackground', 'quickInput.background'],
  'list.errorForeground': ROW,
  'list.warningForeground': ROW,
  'menu.foreground': ['menu.background'],
  'menu.selectionForeground': ['menu.selectionBackground'],
  'menubar.selectionForeground': ['menubar.selectionBackground'],
  'sideBar.foreground': ROW,
  'sideBarTitle.foreground': [BASE],
  'sideBarSectionHeader.foreground': ['sideBarSectionHeader.background'],
  'editor.foreground': EDITOR,
  'editorLineNumber.foreground': ['editorGutter.background'],
  'editorLineNumber.activeForeground': ['editorGutter.background'],
  'editorLink.activeForeground': EDITOR,
  'editorCodeLens.foreground': EDITOR,
  'editorWidget.foreground': [WIDGET],
  'editorHoverWidget.foreground': ['editorHoverWidget.background'],
  'editorSuggestWidget.foreground': ['editorSuggestWidget.background'],
  'editorSuggestWidget.highlightForeground': ['editorSuggestWidget.background', 'editorSuggestWidget.selectedBackground'],
  'breadcrumb.foreground': ['breadcrumb.background'],
  'breadcrumb.focusForeground': ['breadcrumb.background'],
  'breadcrumb.activeSelectionForeground': ['breadcrumb.background'],
  'tab.activeForeground': ['tab.activeBackground'],
  'tab.inactiveForeground': ['tab.inactiveBackground', 'tab.hoverBackground'],
  'tab.unfocusedActiveForeground': ['tab.activeBackground'],
  'tab.unfocusedInactiveForeground': ['tab.inactiveBackground', 'tab.hoverBackground'],
  'titleBar.activeForeground': ['titleBar.activeBackground'],
  'titleBar.inactiveForeground': ['titleBar.inactiveBackground'],
  'commandCenter.foreground': ['commandCenter.background'],
  'statusBar.foreground': ['statusBar.background', 'statusBarItem.hoverBackground'],
  'statusBar.debuggingForeground': ['statusBar.debuggingBackground'],
  'statusBarItem.remoteForeground': ['statusBarItem.remoteBackground'],
  'statusBarItem.errorForeground': ['statusBarItem.errorBackground'],
  'statusBarItem.warningForeground': ['statusBarItem.warningBackground'],
  'panelTitle.activeForeground': ['panel.background'],
  'panelTitle.inactiveForeground': ['panel.background'],
  'terminal.foreground': ['terminal.background'],
  'notifications.foreground': ['notifications.background'],
  'quickInput.foreground': ['quickInput.background'],
  'quickInputList.focusForeground': ['quickInputList.focusBackground'],
  'pickerGroup.foreground': ['quickInput.background'],
  'keybindingLabel.foreground': ['keybindingLabel.background'],
  'chat.slashCommandForeground': ['chat.slashCommandBackground'],
  'charts.foreground': ['panel.background'],
}
for (const key of Object.keys(colors)) {
  if (key.startsWith('gitDecoration.')) TEXT[key] = ROW
  if (key.startsWith('terminal.ansi') && key !== 'terminal.ansiBlack') TEXT[key] = ['terminal.background']
}

const MARK = {
  'icon.foreground': ROW,
  'activityBar.foreground': ['activityBar.background'],
  'activityBar.inactiveForeground': ['activityBar.background'],
  'editorCursor.foreground': EDITOR,
  'terminalCursor.foreground': ['terminal.background'],
  'editorError.foreground': EDITOR,
  'editorWarning.foreground': EDITOR,
  'editorInfo.foreground': EDITOR,
  'editorGutter.addedBackground': ['editorGutter.background'],
  'editorGutter.modifiedBackground': ['editorGutter.background'],
  'editorGutter.deletedBackground': ['editorGutter.background'],
  'notificationsErrorIcon.foreground': ['notifications.background'],
  'notificationsWarningIcon.foreground': ['notifications.background'],
  'notificationsInfoIcon.foreground': ['notifications.background'],
}

// Not text: lines and whitespace dots, faint by design; ANSI black, the terminal's own ground by convention.
const EXEMPT = ['textSeparator.foreground', 'editorWhitespace.foreground', 'editorRuler.foreground', 'terminal.ansiBlack']

// Text that should read as less than normal text, while still above the floor.
const DIM = ['descriptionForeground', 'disabledForeground', 'input.placeholderForeground', 'editorLineNumber.foreground',
  'editorCodeLens.foreground', 'breadcrumb.foreground', 'tab.inactiveForeground', 'tab.unfocusedInactiveForeground',
  'titleBar.inactiveForeground', 'statusBar.foreground', 'panelTitle.inactiveForeground',
  'gitDecoration.ignoredResourceForeground', 'terminal.ansiBrightBlack']

const rgba = hex => {
  assert.match(hex, /^#[0-9a-f]{6}([0-9a-f]{2})?$/i, `not a colour: ${hex}`)
  const n = i => parseInt(hex.slice(i, i + 2), 16)
  return [n(1), n(3), n(5), hex.length === 9 ? n(7) / 255 : 1]
}
const over = (top, under) => top.slice(0, 3).map((c, i) => c * top[3] + under[i] * (1 - top[3])).concat(1)
const luminance = ([r, g, b]) => {
  const linear = c => { const s = c / 255; return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4 }
  return 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b)
}
const contrast = (a, b) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}
const color = key => { assert.ok(key in colors, `no colour ${key}`); return rgba(colors[key]) }
const ground = g => Array.isArray(g) ? over(color(g[0]), color(g[1])) : color(g)
const shortfalls = (table, floor) => Object.entries(table).flatMap(([key, grounds]) => grounds
  .map(g => ({ key, on: [g].flat().join(' over '), ratio: contrast(over(color(key), ground(g)), ground(g)) }))
  .filter(pair => pair.ratio < floor)
  .map(pair => `${pair.key} ${colors[pair.key]} on ${pair.on}: ${pair.ratio.toFixed(2)}`))

test('the contrast sum: white on black is 21:1, a colour on itself 1:1', () => {
  assert.equal(contrast(rgba('#ffffff'), rgba('#000000')).toFixed(1), '21.0')
  assert.equal(contrast(rgba('#050505'), rgba('#050505')), 1)
  assert.equal(contrast(rgba('#4a4a4a'), rgba('#050505')).toFixed(1), '2.3') // the ignored files j494 found
})

// The accent marks only action, live, wanted, the active tab and focus (design-system principles.md): the primary
// button fills with it under the ink; group headings, a peek's frame and info notes stay neutral.
test('accent discipline: primary button in the accent under the ink; headings, frames and info notes neutral', () => {
  const template = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', 'build', 'theme-template.json'), 'utf8')).colors
  const want = {
    'button.background': '{accent}', 'button.hoverBackground': '{accentbright}', 'button.foreground': '{onfill}',
    'button.secondaryBackground': '{hover}', 'button.secondaryForeground': '{text}',
    'pickerGroup.foreground': '{muted}', 'peekView.border': '{outline}',
    'notificationsInfoIcon.foreground': '{text}', 'inputValidation.infoBorder': '{outline}',
    'editorInfo.foreground': '{accent}',
  }
  assert.deepEqual(Object.fromEntries(Object.keys(want).map(key => [key, template[key]])), want)
})

each('every foreground and terminal colour is judged as text or a mark, or named as not text', () => {
  const judged = new Set([...Object.keys(TEXT), ...Object.keys(MARK), ...EXEMPT])
  const unjudged = Object.keys(colors).filter(key => /foreground$/i.test(key) || key.startsWith('terminal.ansi'))
    .filter(key => !judged.has(key))
  assert.deepEqual(unjudged, [])
})

each(`every text colour reads at ${TEXT_FLOOR}:1 or more on each ground it sits on`, () => {
  assert.deepEqual(shortfalls(TEXT, TEXT_FLOOR), [])
})

each(`every icon and mark reads at ${MARK_FLOOR}:1 or more`, () => {
  assert.deepEqual(shortfalls(MARK, MARK_FLOOR), [])
})

each(`every syntax colour reads at ${TEXT_FLOOR}:1 or more in the editor`, () => {
  const tokens = theme.tokenColors.filter(rule => rule.settings.foreground)
  const short = tokens.flatMap(rule => EDITOR.map(g => ({ rule, ratio: contrast(rgba(rule.settings.foreground), color(g)) }))
    .filter(pair => pair.ratio < TEXT_FLOOR)
    .map(pair => `${[pair.rule.scope].flat()[0]} ${pair.rule.settings.foreground}: ${pair.ratio.toFixed(2)}`))
  assert.deepEqual(short, [])
})

each('dim text stays dimmer than normal text', () => {
  const base = color('sideBar.background')
  const normal = contrast(color('foreground'), base)
  assert.deepEqual(DIM.filter(key => contrast(color(key), base) >= normal), [])
})
