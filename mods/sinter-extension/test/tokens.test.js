// One palette by role name (mods/build/palette.json) makes the editor themes and both pages' colour tokens
// (mods/build/make_themes.py). Here: nothing drifted from it, every role the template names exists, each page's tokens
// read at contrast.test.js's floors in every theme, and no page writes a colour outside its generated block.
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { spawnSync } = require('node:child_process')

const MODS = path.join(__dirname, '..', '..')
const SCRIPT = path.join(MODS, 'build', 'make_themes.py')
// The interpreter: SINTER_PYTHON when set (a runner hands its own in), else the first usual name that starts here; none
// starts: the first name, so the failure names it.
const pickPython = (env, platform, starts) => {
  const names = platform === 'win32' ? ['python', 'py', 'python3'] : ['python3', 'python']
  return env.SINTER_PYTHON || names.find(starts) || names[0]
}
const PYTHON = pickPython(process.env, process.platform, name => spawnSync(name, ['-c', '']).status === 0)
const PAGES = ['coordinator/dashboard/style.css', 'coordinator/roadmap/style.css']
// The board view's waiting page (no board folder yet): its style holds a block of the same tokens.
const WAITING = 'sinter-extension/waiting.ts'
const REGISTRY = require('../../build/palette.json').themes
const THEMES = Object.keys(REGISTRY)
const PACKAGE = 'sinter-extension/package.json'
const CHOICES = ['coordinator/dashboard/header.ts', 'coordinator/roadmap/app.ts', 'sinter-extension/board.ts']
const contributions = require('../package.json').contributes.themes
const THEME_FILES = contributions.map(entry => 'sinter-extension/' + entry.path.slice(2))
const SKINS = PAGES.flatMap(page => ['build/skins/', ...THEMES.filter(key => REGISTRY[key].styled)
  .map(key => `build/skins/${key}/`)].map(dir => dir + page.split('/')[1] + '.css'))
// The design system (mods/design-system/sinter): generated files, hand-written guidance, the fonts it ships from sinter-extension.
const DS = 'design-system/sinter'
const DS_FILES = [`${DS}/design-system.json`, `${DS}/build/tokens.css`, `${DS}/build/design_tokens.py`]
const DS_GUIDANCE = ['principles', 'components', 'tone'].map(name => `${DS}/guidance/${name}.md`)
// Sorted as the manifest lists them; OFL.txt = JetBrains Mono's licence, Inter-OFL.txt = Inter's.
const FONT_NAMES = ['Inter-OFL.txt', 'Inter-Regular.ttf', 'Inter-SemiBold.ttf', 'JetBrainsMono-Bold.ttf', 'JetBrainsMono-Regular.ttf', 'OFL.txt']
const FONT_FILES = FONT_NAMES.map(name => `sinter-extension/fonts/${name}`)
const BEGIN = '/* tokens:begin (generated: make_themes.py) */'
const END = '/* tokens:end */'
const read = file => fs.readFileSync(path.join(MODS, file), 'utf8')
// The board page's source parts, as its tsconfig lists them (the build joins them into app.js).
const DASHBOARD_PARTS = JSON.parse(read('coordinator/dashboard/tsconfig.json')).files
  .map(name => `coordinator/dashboard/${name}`)
const generator = (...args) => spawnSync(PYTHON, [SCRIPT, ...args], { encoding: 'utf8' })
const output = run => `${run.error ?? ''}${run.stdout}${run.stderr}`

// The floors are contrast.test.js's own: one rule for the editor and the pages.
const floor = name => Number(new RegExp(`const ${name} = ([0-9.]+)`).exec(read('sinter-extension/test/contrast.test.js'))[1])
const TEXT_FLOOR = floor('TEXT_FLOOR')
const MARK_FLOOR = floor('MARK_FLOOR')

// A page's style file: its generated block, and the rest with the comments taken out.
const split = (file, css = read(file)) => {
  assert.equal(css.split(BEGIN).length, 2, `${file}: one begin marker`)
  assert.equal(css.split(END).length, 2, `${file}: one end marker`)
  const [from, to] = [css.indexOf(BEGIN), css.indexOf(END) + END.length]
  return { block: css.slice(from, to), rest: (css.slice(0, from) + css.slice(to)).replace(/\/\*[\s\S]*?\*\//g, '') }
}
// theme -> { '--token': value }, from the block's rules.
const tokens = file => Object.fromEntries(
  [...split(file).block.matchAll(/:root(?:\[data-theme="([a-z0-9-]+)"\])? \{([^}]*)\}/g)].map(([, theme, body]) =>
    [theme ?? 'sinter', Object.fromEntries([...body.matchAll(/(--[a-z0-9-]+): ([^;]+);/g)].map(([, name, value]) => [name, value]))]))

const rgba = value => {
  const hex = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/.exec(value)
  if (hex) return [...hex.slice(1).map(pair => parseInt(pair, 16)), 1]
  const tint = /^rgba\((\d+), (\d+), (\d+), ([0-9.]+)\)$/.exec(value)
  assert.ok(tint, `not a colour: ${value}`)
  return tint.slice(1).map(Number)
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

// Opacity dims every colour under it, and the pairs below never see it. The selectors (or `@keyframes name`) whose
// rule sets one under 1, but for a disabled control (exempt from the floor: design D29) and what holds no text: a
// graph bar, a spark bar, the cursor's blink.
const NO_TEXT = [/^\.bar\b/, /^\.spark > i\b/, /^@keyframes blink$/]
const dimmed = css => {
  const dims = body => [...body.matchAll(/(?:^|[;\s{])(?:fill-|stroke-)?opacity:\s*([0-9.]+)/g)].some(([, value]) => Number(value) < 1)
  const frames = [...css.matchAll(/@keyframes ([a-z-]+) \{((?:[^{}]*\{[^{}]*\})*)\s*\}/g)]
  const rules = [...frames.reduce((rest, [whole]) => rest.replace(whole, ''), css).matchAll(/([^{}]+)\{([^{}]*)\}/g)]
  return [...frames.filter(([, , steps]) => dims(steps)).map(([, name]) => `@keyframes ${name}`),
    ...rules.filter(([, , body]) => dims(body)).flatMap(([, selectors]) => selectors.split(',').map(selector => selector.trim()))]
    .filter(selector => !selector.endsWith(':disabled') && !NO_TEXT.some(mark => mark.test(selector)))
}

// A copy of the generator's inputs and outputs, so a test can spoil one and run it for real.
const copyOfMods = t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'sinter-themes-'))
  t.after(() => fs.rmSync(root, { recursive: true, force: true }))
  for (const file of ['build/palette.json', 'build/theme-template.json', PACKAGE, ...CHOICES, ...SKINS, ...PAGES, ...THEME_FILES, WAITING,
    'sinter-extension/resources/workspace/lightside.svg', 'sinter-extension/resources/workspace/darkside.svg',
    ...DS_FILES, ...DS_GUIDANCE, ...FONT_FILES]) {
    fs.mkdirSync(path.dirname(path.join(root, file)), { recursive: true })
    fs.copyFileSync(path.join(MODS, file), path.join(root, file))
  }
  return { root, at: file => path.join(root, file), text: file => fs.readFileSync(path.join(root, file), 'utf8') }
}

test('the contrast sum and the floors: white on black is 21:1, text above marks', () => {
  assert.equal(contrast(rgba('#ffffff'), rgba('#000000')).toFixed(1), '21.0')
  assert.deepEqual(over(rgba('rgba(255, 255, 255, 0.5)'), rgba('#000000')), [127.5, 127.5, 127.5, 1])
  assert.ok(TEXT_FLOOR > MARK_FLOOR && MARK_FLOOR > 1)
})

test('the generator runs under SINTER_PYTHON when set, else under the first usual interpreter that starts', () => {
  assert.equal(pickPython({ SINTER_PYTHON: '/opt/py/bin/python' }, 'linux', () => false), '/opt/py/bin/python')
  assert.equal(pickPython({}, 'win32', name => name === 'py'), 'py')
  assert.equal(pickPython({}, 'linux', name => name === 'python'), 'python')
  assert.equal(pickPython({}, 'linux', () => true), 'python3')
  assert.equal(pickPython({}, 'win32', () => false), 'python')
})

test('registered editor labels round-trip through the host, webview and browser storage', () => {
  const { themeScript } = require('../board.js')
  const { themeForVsCode, browserTheme } = require('../../coordinator/dashboard/app.js')
  assert.equal(contributions.length, THEMES.length)
  for (const [i, key] of THEMES.entries()) {
    const { kind, label } = REGISTRY[key]
    const editor = key === 'sinter' ? 'Sinter' : 'Sinter ' + label
    const entry = contributions[i]
    assert.equal(entry.label, editor)
    assert.equal(entry.uiTheme, kind === 'light' ? 'vs' : 'vs-dark')
    const file = JSON.parse(read(THEME_FILES[i]))
    assert.deepEqual([file.name, file.type], [editor, kind])
    assert.equal(themeScript(editor, kind === 'light'), `window.__THEME__ = "${key}";\n`)
    assert.equal(themeForVsCode(editor, kind === 'light'), key)
    assert.equal(browserTheme(undefined, key + ' '), key)
    assert.equal(browserTheme(key, 'light ' + key), 'light')
    assert.equal(browserTheme(key, 'dark previous'), key)
  }
})

test('registered themes and both pages token blocks are what the generator makes from the palette: no drift', () => {
  const run = generator('--check')
  assert.equal(run.status, 0, output(run))
  for (const file of [...THEME_FILES, ...PAGES, WAITING, ...DS_FILES, ...CHOICES, PACKAGE]) {
    assert.ok(run.stdout.includes(`same: ${file}`), `${file} not checked: ${output(run)}`)
  }
})

test("the board view's waiting page carries the board's tokens, a rule per theme on the body as VS Code marks it", () => {
  const { block } = split(WAITING)
  const page = tokens(PAGES[0])
  const selectors = Object.fromEntries(THEMES.map((key, i) => [key, `body[data-vscode-theme-name="${contributions[i].label}"]`]))
  Object.assign(selectors, { sinter: 'body', light: 'body.vscode-light' })
  for (const theme of THEMES) {
    const from = block.indexOf(`${selectors[theme]} {`)
    assert.ok(from >= 0, `${theme}: no rule for ${selectors[theme]}`)
    const rule = block.slice(from, block.indexOf('}', from))
    assert.ok(Object.keys(page[theme]).length > 10, theme)
    // The waiting page loads no font file: Inter (bundled, never installed) is left out so the stack says what renders.
    for (const [name, value] of Object.entries(page[theme]))
      assert.ok(rule.includes(`  ${name}: ${name === '--font' ? value.replace('"Inter", ', '') : value};`), `${theme} ${name}`)
  }
  assert.equal(block.includes('Inter'), false, 'no Inter on the waiting page (j308 M-c)')
  assert.equal(block.includes('`') || block.includes('${'), false, 'the block sits inside a template text')
})

test('the check names each file that drifted and writes nothing; a run puts them right', t => {
  const copy = copyOfMods(t)
  const [theme, page] = [THEME_FILES[2], PAGES[1]]
  const drifted = {
    [theme]: copy.text(theme).replace(/"focusBorder": "#[0-9a-f]{6}"/, '"focusBorder": "#123456"'),
    [CHOICES[0]]: copy.text(CHOICES[0]).replace('const THEMES = [', 'const THEMES = [[], '),
    [PACKAGE]: copy.text(PACKAGE).replace('"label": "Sinter"', '"label": "Drift"'),
    [page]: copy.text(page).replace(/--accent: #[0-9a-f]{6};/, '--accent: #123456;'),
  }
  for (const [file, text] of Object.entries(drifted)) {
    assert.notEqual(text, read(file), file)
    fs.writeFileSync(copy.at(file), text)
  }
  const check = generator('--root', copy.root, '--check')
  assert.equal(check.status, 1, output(check))
  for (const line of [`drifted: ${theme}`, `drifted: ${page}`, `same: ${PAGES[0]}`]) {
    assert.ok(check.stdout.includes(line), `${line}: ${output(check)}`)
  }
  for (const [file, text] of Object.entries(drifted)) assert.equal(copy.text(file), text, file)
  const run = generator('--root', copy.root)
  assert.equal(run.status, 0, output(run))
  for (const file of [...PAGES, ...THEME_FILES]) assert.equal(copy.text(file), read(file), file)
  assert.equal(generator('--root', copy.root, '--check').status, 0)
})

test('a page without exactly one begin and one end marker, in that order, stops the run before any file is written', t => {
  const spoils = {
    'no end marker': css => css.replace(END, ''),
    'two begin markers': css => css.replace(BEGIN, `${BEGIN}\n${BEGIN}`),
    'the end marker first': css => css.replace(BEGIN, END).replace(/\/\* tokens:end \*\/(?![\s\S]*\/\* tokens:end \*\/)/, BEGIN),
  }
  for (const [what, spoil] of Object.entries(spoils)) {
    const copy = copyOfMods(t)
    const stale = copy.text(THEME_FILES[0]).replace(/"focusBorder": "#[0-9a-f]{6}"/, '"focusBorder": "#123456"')
    const spoiled = spoil(copy.text(PAGES[1]))
    assert.notEqual(stale, read(THEME_FILES[0]), what)
    assert.notEqual(spoiled, read(PAGES[1]), what)
    fs.writeFileSync(copy.at(THEME_FILES[0]), stale)
    fs.writeFileSync(copy.at(PAGES[1]), spoiled)
    const run = generator('--root', copy.root)
    assert.equal(run.status, 2, `${what}: ${output(run)}`)
    assert.ok(run.stderr.includes(PAGES[1]), `${what}: ${output(run)}`)
    assert.equal(copy.text(THEME_FILES[0]), stale, what)
    assert.equal(copy.text(PAGES[1]), spoiled, what)
    assert.equal(copy.text(PAGES[0]), read(PAGES[0]), what)
  }
})

test('a new ordinary palette alone adds the editor, page switches, waiting note and design tokens', t => {
  const copy = copyOfMods(t)
  const palette = JSON.parse(copy.text('build/palette.json'))
  const key = 'fixture-6'
  palette.themes[key] = { label: 'Fixture', kind: 'light' }
  for (const table of [palette.roles, palette.page, palette['design-system'].tokens, palette.type]) {
    for (const entry of Object.values(table)) {
      if (typeof entry === 'object' && 'light' in entry) entry[key] = entry.light
    }
  }
  palette['design-system'].version += '-test'
  fs.writeFileSync(copy.at('build/palette.json'), JSON.stringify(palette))
  const run = generator('--root', copy.root)
  assert.equal(run.status, 0, output(run))
  const theme = JSON.parse(copy.text(PACKAGE)).contributes.themes.at(-1)
  assert.equal(theme.label, 'Sinter Fixture')
  assert.equal(theme.uiTheme, 'vs')
  assert.equal(JSON.parse(copy.text('sinter-extension/' + theme.path)).type, 'light')
  for (const file of CHOICES) assert.ok(copy.text(file).includes('["fixture-6", "Fixture", "Sinter Fixture"]'))
  for (const file of PAGES) {
    const { block, rest } = split(file, copy.text(file))
    assert.ok(block.includes('[data-theme="fixture-6"]') && !rest.includes('fixture-6'))
  }
  assert.ok(copy.text(WAITING).includes('body[data-vscode-theme-name="Sinter Fixture"]'))
  assert.ok(copy.text(DS_FILES[1]).includes('[data-theme="fixture-6"]'))
  assert.ok(copy.text(DS_FILES[2]).includes('"fixture-6"'))
  assert.equal(generator('--root', copy.root, '--check').status, 0)
})

test('an unbalanced skin cannot escape its theme or swallow the next one', t => {
  const copy = copyOfMods(t)
  const file = SKINS[0], before = copy.text(PAGES[0])
  for (const fragment of ['}', '.row {', '} body {', '/*', '.x { content: " }']) {
    fs.writeFileSync(copy.at(file), fragment)
    const run = generator('--root', copy.root)
    assert.equal(run.status, 2, output(run))
    assert.match(run.stderr, /skin/)
    assert.equal(copy.text(PAGES[0]), before)
  }
  fs.writeFileSync(copy.at(file), '.row::before { content: "}"; } /* { */')
  const ok = generator('--root', copy.root)
  assert.equal(ok.status, 0, output(ok))
})

test('only the fixed offline landscapes ship on the two instrument panels', t => {
  const copy = copyOfMods(t)
  for (const id of ['lightside','darkside']) {
    const file = 'sinter-extension/resources/workspace/' + id + '.svg'
    const image = read(file).replaceAll('\r\n','\n')
    assert.doesNotMatch(image, /<script|<image|<foreignObject|\son\w+=|href="(?!#)|url\((?!#)/i)
    const data = 'data:image/svg+xml;base64,' + Buffer.from(image).toString('base64')
    for (const page of PAGES) assert.equal(read(page).split(data).length, 2)
    const before=copy.text(file)
    fs.writeFileSync(copy.at(file), before + '<!-- unreviewed -->')
    const refused=generator('--root',copy.root)
    assert.equal(refused.status,2)
    assert.match(refused.stderr,/panorama/)
    fs.writeFileSync(copy.at(file),before)
  }
  fs.appendFileSync(copy.at('build/skins/lightside/dashboard.css'),'\nbackground: url(unexpected.svg);\n')
  assert.equal(generator('--root',copy.root).status,2)
})

test('optional layouts preserve small screens, hidden sections and roadmap selection', () => {
  for (const file of PAGES) {
    const [base, skins] = read(file).split('/* skins:begin')
    assert.match(base, /\.theme-switch \{[^}]*flex-wrap: wrap/)
    assert.ok(skins.includes('@media (max-width:') && !skins.includes('#theme-row {'))
    for (const key of THEMES)
      assert.equal(skins.includes(`[data-theme="${key}"]`), Boolean(REGISTRY[key].styled), key)
  }
  assert.match(read(PAGES[0]), /\.label:not\(\[hidden\]\) \{\s+display: flex/)
  const sw = read('build/skins/sw/roadmap.css')
  for (const marker of ['.plot::before', '.plot::after', '.node[aria-pressed="true"]::before', 'repeating-conic-gradient'])
    assert.ok(sw.includes(marker), marker)
})

test('theme-specific labels and selection fills meet the text contrast floor', () => {
  const colours = tokens(PAGES[0])
  for (const key of THEMES.filter(name => REGISTRY[name].styled)) {
    const colour = token => rgba(colours[key][token])
    for (const [text, fill] of [['--on-fill', '--mark-active'], ['--success', '--tint-success'],
      ['--accent', '--tint-accent'], ['--amber', '--tint-amber'], ['--red', '--tint-amber'], ['--red', '--tint-accent']])
      assert.ok(contrast(colour(text), colour(fill)) >= TEXT_FLOOR, `${key}: ${text} on ${fill}`)
  }
})

test('places, progress, graph columns and roadmap states stand out from their grounds in every theme', () => {
  const board = read(PAGES[0])
  assert.match(ruleOf(PAGES[0], '.meter'), /background: var\(--track\)/)
  assert.match(board, /\.slot:not\(\.gap\) \{[^}]*background: var\(--track\)/)
  assert.doesNotMatch(board, /\.meter \{[^}]*background: (?!var\(--track\))/)
  assert.doesNotMatch(board, /\.(?:bar|spark)\b[^{]*\{[^}]*(?:opacity: 0|brightness\()/)
  assert.match(ruleOf(PAGES[0], '.row.queued::before'), /background: var\(--text-muted\)/)
  for (const file of PAGES) {
    const colours = tokens(file)
    for (const key of THEMES) {
      const colour = name => rgba(colours[key]['--' + name])
      const check = (marks, grounds) => {
        for (const ground of grounds) for (const mark of marks) {
          const ratio = contrast(colour(mark), over(colour(ground), colour('scrim')))
          assert.ok(ratio >= MARK_FLOOR, [file, key, mark, ground, ratio].join(' '))
        }
      }
      check(['ghost', 'accent', 'text-muted', 'amber', 'success'], ['scrim', 'raised'])
      check(['accent', 'text-muted', 'amber'], ['track', 'line', 'hover'])
      if (REGISTRY[key].styled) {
        check(['mark-active', 'mark-complete', 'mark-queued', 'mark-urgent'],
          ['scrim', 'raised', 'track', 'line', 'plot', 'hover', 'tint-amber', 'tint-success', 'tint-accent'])
      } else {
        check(['accent', 'text-muted'], ['outline'])
      }
    }
  }
})

test('a palette the generator cannot build from is refused by the role at fault: exit 2, nothing written', t => {
  const spare = Object.fromEntries(THEMES.map(key => [key, '#111111']))
  const spoils = {
    'duplicate labels': [palette => { palette.themes.dark.label = palette.themes.light.label }, 'duplicate label'],
    'invalid key': [palette => { palette.themes['../other'] = palette.themes.light }, 'invalid key'],
    'a role without a colour for one theme': [palette => { delete palette.roles.accent.light }, "role 'accent'"],
    'a role that is no object': [palette => { palette.roles.accent = '#123456' }, "role 'accent'"],
    'a colour that is no text': [palette => { palette.roles.accent.dark = 5 }, "role 'accent'"],
    'a token that names no role': [palette => { palette.page['--accent'] = ['accent'] }, '--accent'],
    'a role nothing reads': [palette => { palette.roles.spare = spare }, "role 'spare'"],
    'a per-theme alpha outside 0 to 1': [palette => { palette.page['--glow-tint'].light = { role: 'accent', alpha: 2 } }, '--glow-tint'],
    'a per-theme value nested past role + alpha': [palette => { palette.page['--glow-tint'].dark = { sinter: 'accent' } }, '--glow-tint'],
  }
  for (const [what, [spoil, named]] of Object.entries(spoils)) {
    const copy = copyOfMods(t)
    const palette = JSON.parse(copy.text('build/palette.json'))
    spoil(palette)
    fs.writeFileSync(copy.at('build/palette.json'), JSON.stringify(palette))
    const stale = copy.text(THEME_FILES[0]).replace(/"focusBorder": "#[0-9a-f]{6}"/, '"focusBorder": "#123456"')
    assert.notEqual(stale, read(THEME_FILES[0]), what)
    fs.writeFileSync(copy.at(THEME_FILES[0]), stale)
    // A refusal is exit 2 under --check too: exit 1 there means drift.
    for (const run of [generator('--root', copy.root), generator('--root', copy.root, '--check')]) {
      assert.equal(run.status, 2, `${what}: ${output(run)}`)
      assert.ok(run.stderr.includes(named) && !run.stderr.includes('Traceback'), `${what}: ${output(run)}`)
    }
    assert.equal(copy.text(THEME_FILES[0]), stale, what)
    for (const file of [...PAGES, WAITING]) assert.equal(copy.text(file), read(file), `${what}: ${file}`)
  }
})

test('every role the template and the page tokens name has a colour in the palette for each theme', () => {
  const palette = JSON.parse(read('build/palette.json'))
  const inTemplate = [...read('build/theme-template.json').matchAll(/"\{([a-z]+)\}(?:[0-9a-f]{2})?"/g)].map(found => found[1])
  const inPage = Object.values(palette.page)
    .flatMap(function roles(spec) { return typeof spec === 'string' ? [spec] : spec.role ? [spec.role] : Object.values(spec).flatMap(roles) })
  assert.ok(inTemplate.length > 0 && inPage.length > 0)
  const missing = [...new Set([...inTemplate, ...inPage])].flatMap(role =>
    THEMES.filter(theme => !/^#[0-9a-f]{6}$/.test(palette.roles[role]?.[theme] ?? '')).map(theme => `${role}.${theme}`))
  assert.deepEqual(missing, [])
})

test('the template holds roles, never a colour of its own: only clear and the shadow stay written', () => {
  const template = JSON.parse(read('build/theme-template.json'))
  const values = [...Object.values(template.colors), ...template.tokenColors.map(rule => rule.settings.foreground).filter(Boolean)]
  assert.ok(values.length > 200)
  assert.deepEqual(values.filter(value => !/^\{[a-z]+\}([0-9a-f]{2})?$/.test(value) && !['#00000000', '#00000080'].includes(value)), [])
})

// Text: on the page, a raised area and a hovered row; in Needs you, on the amber wash over the page.
const TEXT = ['--text', '--text-dim', '--text-muted', '--accent', '--amber', '--red']
const GROUNDS = ['--scrim', '--raised', '--hover']
const ON_AMBER = ['--text', '--text-dim', '--text-muted', '--amber']
for (const file of PAGES) {
  for (const theme of THEMES) {
    const colours = () => {
      const token = tokens(file)[theme]
      assert.ok(token, `no ${theme} block`)
      return name => { assert.ok(name in token, `no ${name}`); return rgba(token[name]) }
    }

    test(`${file}, ${theme}: text reads at ${TEXT_FLOOR}:1 or more on each ground it sits on, a ghost mark at ${MARK_FLOOR}:1`, () => {
      const colour = colours()
      const page = colour('--scrim')
      const pairs = [
        ...GROUNDS.flatMap(ground => TEXT.map(name => [name, ground, colour(ground), TEXT_FLOOR])),
        ...ON_AMBER.map(name => [name, '--tint-amber over --scrim', over(colour('--tint-amber'), page), TEXT_FLOOR]),
        ['--ghost', '--scrim', page, MARK_FLOOR],
      ]
      const short = pairs.map(([name, on, ground, least]) => ({ name, on, least, ratio: contrast(colour(name), ground) }))
        .filter(pair => pair.ratio < pair.least)
        .map(pair => `${pair.name} ${tokens(file)[theme][pair.name]} on ${pair.on}: ${pair.ratio.toFixed(2)}`)
      assert.deepEqual(short, [])
    })

    test(`${file}, ${theme}: muted text reads dimmer than dim text, and dim text dimmer than text`, () => {
      const colour = colours()
      const [text, dim, muted] = ['--text', '--text-dim', '--text-muted'].map(name => contrast(colour(name), colour('--scrim')))
      assert.ok(text > dim && dim > muted, `${text.toFixed(2)} > ${dim.toFixed(2)} > ${muted.toFixed(2)}`)
    })
  }

  test(`${file}: every theme sets the same tokens, the font and the bold weight among them`, () => {
    const names = Object.fromEntries(Object.entries(tokens(file)).map(([theme, token]) => [theme, Object.keys(token)]))
    assert.deepEqual(Object.keys(names).sort(), [...THEMES].sort())
    for (const theme of THEMES) assert.deepEqual(names[theme], names.sinter, theme)
    for (const name of ['--font', '--bold', '--font-mono', '--on-fill', '--glow-tint', '--space-1', '--space-6']) {
      assert.ok(names.sinter.includes(name), name)
    }
  })

  test(`${file}: no colour is written outside the generated token block`, () => {
    const written = (split(file).rest.match(/\{[^{}]*\}/g) ?? [])
      .flatMap(body => body.match(/#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?)\([^)]*\)/g) ?? [])
    assert.deepEqual(written, [])
  })

  test(`${file}: no rule dims text with opacity`, () => {
    assert.deepEqual(dimmed(split(file).rest), [])
  })
}

test('the opacity rule: a dimmed row and a fading step are caught; a disabled control, a mark and full strength pass', () => {
  assert.deepEqual(dimmed('.row.closed, .bar.cold { opacity: .6; }'), ['.row.closed'])
  assert.deepEqual(dimmed('@media (min-width: 720px) { .a { color: red; } .gone { margin: 0; opacity: 0.99 } }'), ['.gone'])
  assert.deepEqual(dimmed('@keyframes blink { 50% { opacity: 0; } } @keyframes fade { from { opacity: 1; } to { opacity: 0; } }'),
    ['@keyframes fade'])
  assert.deepEqual(dimmed('.ctl:disabled { opacity: .5; } .ctl[aria-pressed="true"]:disabled, .row { opacity: 1; } .spark > i.few { opacity: 0.3; }'), [])
  assert.deepEqual(dimmed('text { fill-opacity: .4; }'), ['text'])
})

test("neither page's drawing code writes a colour: the tokens alone colour both, the tab icon too", () => {
  const colour = /#[0-9a-fA-F]{3,8}(?![0-9a-zA-Z_])|\b(?:rgba?|hsla?)\(/
  assert.ok(colour.test("fill: '#ff7a3d',") && colour.test('g.fillStyle = "#000"') && colour.test('rgba(0, 0, 0, .5)'))
  assert.equal(colour.test('throw new Error(`index.html has no #${id}`)'), false)
  for (const file of [...DASHBOARD_PARTS, 'coordinator/roadmap/app.ts']) {
    assert.deepEqual(read(file).split(/\n/).filter(line => colour.test(line)), [], file)
  }
})

test('--window is gone with the boxes: not in the palette, a page, the waiting note or the drawing code', () => {
  assert.equal('--window' in JSON.parse(read('build/palette.json')).page, false)
  const holders = [...PAGES, WAITING, ...DASHBOARD_PARTS, 'coordinator/roadmap/app.ts']
    .filter(file => read(file).includes('--window'))
  assert.deepEqual(holders, [], 'a page ground is --scrim')
})

// The design system: tokens.css and design_tokens.py are generated from the palette's design-system, type and general parts.
const REQUIRED = [
  '--surface-ground', '--surface-raised', '--surface-sunken', '--surface-hover', '--surface-selected',
  '--line', '--line-strong', '--text-strong', '--text', '--text-muted', '--text-faint',
  '--accent', '--accent-tint', '--accent-ink', '--glow-tint', '--warning', '--warning-tint', '--danger', '--danger-tint', '--success', '--success-tint',
  '--font-body', '--font-mono', '--weight-bold',
  '--space-1', '--space-2', '--space-3', '--space-4', '--space-5', '--space-6',
  '--font-size-1', '--font-size-2', '--font-size-3', '--font-size-4', '--font-size-5',
  '--weight-regular', '--line-height', '--radius-1', '--radius-2',
]
const DS_SELECTORS = Object.fromEntries(THEMES.map(key => [key, key === 'sinter' ? ':root' : `[data-theme="${key}"]`]))
// theme -> { '--token': value, 'color-scheme': kind }, from tokens.css's rules.
const designTokens = (css = read(`${DS}/build/tokens.css`)) => Object.fromEntries(Object.entries(DS_SELECTORS).map(([theme, selector]) => {
  const from = css.indexOf(`\n${selector} {`)
  assert.ok(from >= 0, `${theme}: no rule for ${selector}`)
  const body = css.slice(from, css.indexOf('}', from))
  return [theme, Object.fromEntries([...body.matchAll(/([a-z0-9-]+): ([^;]+);/g)].map(([, name, value]) => [name, value]))]
}))

test(`the design system sets the ${REQUIRED.length} required tokens, the same names in the :root rule and each [data-theme] rule`, () => {
  assert.equal(REQUIRED.length, 39)
  const css = designTokens()
  for (const theme of Object.keys(DS_SELECTORS)) {
    const { 'color-scheme': scheme, ...named } = css[theme]
    assert.deepEqual(Object.keys(named), REQUIRED, theme)
    assert.ok(['dark', 'light'].includes(scheme), `${theme}: color-scheme ${scheme}`)
  }
})

test('design_tokens.py carries tokens.css values: THEMES per theme, the default theme at module level', () => {
  const script = 'import json,runpy,sys; m=runpy.run_path(sys.argv[1]); print(json.dumps({"d": m["DEFAULT_THEME"], "t": m["THEMES"], '
    + '"top": {k: v for k, v in m.items() if k.isupper() and k != "THEMES" and k != "DEFAULT_THEME"}}))'
  const run = spawnSync(PYTHON, ['-c', script, path.join(MODS, DS, 'build', 'design_tokens.py')], { encoding: 'utf8' })
  assert.equal(run.status, 0, output(run))
  const { d, t, top } = JSON.parse(run.stdout)
  const css = designTokens()
  assert.equal(d, 'sinter')
  assert.deepEqual(Object.keys(t), THEMES)
  for (const theme of Object.keys(t)) {
    for (const token of REQUIRED) {
      const name = token.slice(2).toUpperCase().replaceAll('-', '_')
      assert.equal(t[theme][name], css[theme][token], `${theme} ${name}`)
    }
  }
  assert.deepEqual(top, t.sinter)
})

test('design system text tokens read at TEXT_FLOOR on every surface; faint text on all but selected', () => {
  const css = designTokens()
  const SURFACES = ['--surface-ground', '--surface-raised', '--surface-sunken', '--surface-hover', '--surface-selected']
  const TEXTS = ['--text-strong', '--text', '--text-muted', '--accent', '--warning', '--danger', '--success']
  for (const theme of Object.keys(css)) {
    const colour = name => rgba(css[theme][name])
    const short = [
      ...SURFACES.flatMap(surface => TEXTS.map(name => [name, surface])),
      ...SURFACES.filter(surface => surface !== '--surface-selected').map(surface => ['--text-faint', surface]),
    ].map(([name, surface]) => ({ name, surface, ratio: contrast(colour(name), colour(surface)) }))
      .filter(pair => pair.ratio < TEXT_FLOOR).map(pair => `${theme} ${pair.name} on ${pair.surface}: ${pair.ratio.toFixed(2)}`)
    assert.deepEqual(short, [])
    const [strong, text, muted, faint] = ['--text-strong', '--text', '--text-muted', '--text-faint']
      .map(name => contrast(colour(name), colour('--surface-ground')))
    assert.ok(strong > text && text > muted && muted > faint, `${theme}: ${[strong, text, muted, faint].map(n => n.toFixed(2))}`)
  }
})

test('the board block keeps its own names: --font and --bold from palette type, no design-system name', () => {
  const { type } = JSON.parse(read('build/palette.json'))
  for (const theme of THEMES) {
    const board = tokens(PAGES[0])[theme]
    assert.equal(board['--font'], type.stacks[type.body[theme]], theme)
    assert.equal(board['--bold'], type.bold[theme], theme)
    assert.deepEqual(Object.keys(board).filter(name => name.startsWith('--surface-')), [], theme)
  }
})

test('ink on a fill: --on-fill reads at TEXT_FLOOR on the accent, red and amber fills of every theme; the design system has it as --accent-ink', () => {
  const { roles } = JSON.parse(read('build/palette.json'))
  const css = designTokens()
  for (const file of PAGES) {
    for (const theme of THEMES) {
      const token = tokens(file)[theme]
      assert.equal(token['--on-fill'], roles.onfill[theme], `${file} ${theme}`)
      const short = ['--accent', '--red', '--amber'].map(fill => [fill, contrast(rgba(token['--on-fill']), rgba(token[fill]))])
        .filter(([, ratio]) => ratio < TEXT_FLOOR)
      assert.deepEqual(short, [], `${file} ${theme}`)
    }
  }
  for (const theme of THEMES) assert.equal(css[theme]['--accent-ink'], roles.onfill[theme], theme)
})

test('glow: --glow-tint is the accent at half strength in the dark themes and fully clear in light, on both pages and the design system', () => {
  const { roles } = JSON.parse(read('build/palette.json'))
  const css = designTokens()
  for (const theme of THEMES) {
    const [r, g, b] = rgba(roles.accent[theme])
    const want = `rgba(${r}, ${g}, ${b}, ${REGISTRY[theme].kind === 'light' ? 0 : 0.5})`
    for (const file of PAGES) assert.equal(tokens(file)[theme]['--glow-tint'], want, `${file} ${theme}`)
    assert.equal(css[theme]['--glow-tint'], want, theme)
  }
})

test('the page block carries --font-mono and the 4px space steps, copied from palette type and general', () => {
  const { type, general } = JSON.parse(read('build/palette.json'))
  const spaces = Object.entries(general).filter(([name]) => name.startsWith('--space-'))
  assert.equal(spaces.length, 6)
  for (const file of [...PAGES, WAITING]) {
    const text = read(file)
    assert.ok(text.includes(`  --font-mono: ${type.stacks.mono};`), file)
    for (const [name, value] of spaces) assert.ok(text.includes(`  ${name}: ${value};`), `${file} ${name}`)
  }
  for (const theme of THEMES) {
    const board = tokens(PAGES[0])[theme]
    assert.equal(board['--font-mono'], type.stacks.mono, theme)
    for (const [name, value] of spaces) assert.equal(board[name], value, `${theme} ${name}`)
  }
})

// A top-level rule's body outside the generated block, by its exact selector text; comments are out already.
const ruleOf = (file, selector) => {
  const found = split(file).rest.split('}').find(chunk => chunk.split('{')[0].trim() === selector)
  assert.ok(found, `${file}: no ${selector} rule`)
  return found.split('{')[1]
}

test('text on a fill takes the ink, --on-fill, never the page ground: the open-terminal chip and both stale flags', () => {
  for (const file of PAGES) assert.equal(split(file).rest.includes('color: var(--scrim)'), false, file)
  for (const selector of ['.stale-flag', '.w-foot .stale', '.ctl.term.open, .ctl.term.open:hover']) {
    assert.ok(ruleOf(PAGES[0], selector).includes('color: var(--on-fill)'), selector)
  }
})

test('the accent stays off data series and done work: token-use segment hatched in --text, week marker --text, roadmap done and activity --text-dim', () => {
  const segment = ruleOf(PAGES[0], '.meter.stack > i.c-new')
  assert.ok(!segment.includes('--accent') && segment.includes('repeating-linear-gradient') && segment.includes('var(--text)'), segment)
  assert.ok(ruleOf(PAGES[0], '.spark > i > b').includes('background: var(--text);'))
  assert.ok(ruleOf(PAGES[1], '.track .done').includes('background: var(--text-dim);'))
  assert.ok(ruleOf(PAGES[1], '.day.some').includes('background: var(--text-dim);'))
  assert.ok(ruleOf(PAGES[1], '.track .now b').includes('background: var(--accent);'), 'now stays live')
})

test('focus rings use --glow-tint on both pages and the board cursor is a steady dot', () => {
  const glow = 'box-shadow: 0 0 6px var(--glow-tint);'
  const cursor = ruleOf(PAGES[0], '.cursor')
  assert.ok(cursor.includes('border-radius: 50%') && !cursor.includes('animation') && !cursor.includes('box-shadow'))
  assert.ok(ruleOf(PAGES[0], '.board.stale .cursor').includes('background: var(--red)'))
  assert.ok(ruleOf(PAGES[0], '.board :is(input, button, summary, a, [tabindex]):focus-visible').includes(glow))
  assert.ok(ruleOf(PAGES[1], ':focus-visible').includes(glow))
})

test('tokens.css follows the device: with no data-theme, a light device gets the light rule word for word', () => {
  const css = read(`${DS}/build/tokens.css`)
  const opener = '@media (prefers-color-scheme: light) {\n  :root:not([data-theme]) {\n'
  assert.equal(css.split(opener).length, 2, 'one device block')
  const body = css.slice(css.indexOf(opener) + opener.length, css.indexOf('\n  }\n}', css.indexOf(opener)))
  const inBlock = Object.fromEntries([...body.matchAll(/([a-z0-9-]+): ([^;]+);/g)].map(([, name, value]) => [name, value]))
  assert.deepEqual(inBlock, designTokens(css).light)
})

test('the guidance says the theme review rules (j308): accent allowed list, ink on fills, glow, follow the device, motion', () => {
  const principles = read(`${DS}/guidance/principles.md`)
  const components = read(`${DS}/guidance/components.md`)
  for (const words of ['Never headings,', '--glow-tint', 'prefers-color-scheme', '150ms', 'prefers-reduced-motion'])
    assert.ok(principles.includes(words), `principles.md: ${words}`)
  for (const words of ['--accent-ink', 'box-shadow: 0 0 6px var(--glow-tint)'])
    assert.ok(components.includes(words), `components.md: ${words}`)
})

test('Inter for reading (j308 P6): first in the sans stack, a face per bundled weight in tokens.css; the sinter body stays mono', () => {
  const { type } = JSON.parse(read('build/palette.json'))
  assert.equal(type.stacks.sans, '"Inter", "Segoe UI", system-ui, -apple-system, "Helvetica Neue", Arial, sans-serif')
  assert.deepEqual(Object.keys(type.body).sort(), [...THEMES].sort())
  assert.equal(type.body.sinter, 'mono')
  for (const key of THEMES) assert.ok(type.stacks[type.body[key]], key)
  const css = read(`${DS}/build/tokens.css`)
  for (const [family, file, weight] of [['JetBrains Mono', 'JetBrainsMono-Regular.ttf', 400], ['JetBrains Mono', 'JetBrainsMono-Bold.ttf', 700],
    ['Inter', 'Inter-Regular.ttf', 400], ['Inter', 'Inter-SemiBold.ttf', 600]])
    assert.ok(css.includes(`@font-face {\n  font-family: "${family}";\n  src: url("fonts/${file}") format("truetype");\n  font-weight: ${weight};`), file)
  assert.ok(read('sinter-extension/fonts/Inter-OFL.txt').includes('SIL Open Font License, Version 1.1'))
})

test('workspace keeps counts, clock and handles mono while status and usage follow the theme font', () => {
  const body = ruleOf(PAGES[0], 'body')
  assert.ok(body.includes('var(--font)') && body.includes('font-variant-numeric: tabular-nums;'))
  for (const selector of ['.clock', '.label .count, .group-title .count', '.handle']) {
    const rule = ruleOf(PAGES[0], selector)
    assert.ok(rule.includes('var(--font-mono)') && rule.includes('font-variant-numeric: tabular-nums;'), selector)
  }
  for (const selector of ['.readout', '.state', '.gauges dd'])
    assert.equal(ruleOf(PAGES[0], selector).includes('--font-mono'), false, selector)
})

test('a build-file change with an unchanged design-system version is refused: exit 2, nothing written; a raised version writes', t => {
  const copy = copyOfMods(t)
  const palette = JSON.parse(copy.text('build/palette.json'))
  palette.general['--space-1'] = '5px'
  fs.writeFileSync(copy.at('build/palette.json'), JSON.stringify(palette))
  const before = Object.fromEntries(DS_FILES.map(file => [file, copy.text(file)]))
  for (const run of [generator('--root', copy.root), generator('--root', copy.root, '--check')]) {
    assert.equal(run.status, 2, output(run))
    assert.ok(run.stderr.includes('design-system') && run.stderr.includes('version') && !run.stderr.includes('Traceback'), output(run))
  }
  for (const file of DS_FILES) assert.equal(copy.text(file), before[file], file)
  const raised = palette['design-system'].version.replace(/[0-9]+$/, patch => String(Number(patch) + 1))
  palette['design-system'].version = raised
  fs.writeFileSync(copy.at('build/palette.json'), JSON.stringify(palette))
  const run = generator('--root', copy.root)
  assert.equal(run.status, 0, output(run))
  assert.ok(copy.text(`${DS}/build/tokens.css`).includes('--space-1: 5px;'))
  const manifest = JSON.parse(copy.text(`${DS}/design-system.json`))
  assert.deepEqual([manifest.version, manifest.released], [raised, raised])
  assert.equal(generator('--root', copy.root, '--check').status, 0)
})

test('a palette type naming no stack is refused by name', t => {
  const copy = copyOfMods(t)
  const palette = JSON.parse(copy.text('build/palette.json'))
  palette.type.body.light = 'serif'
  fs.writeFileSync(copy.at('build/palette.json'), JSON.stringify(palette))
  const run = generator('--root', copy.root)
  assert.equal(run.status, 2, output(run))
  assert.ok(run.stderr.includes('serif') && !run.stderr.includes('Traceback'), output(run))
})

test('the manifest names every guidance file and hashes the fonts the skill ships', () => {
  const manifest = JSON.parse(read(`${DS}/design-system.json`))
  const guidance = fs.readdirSync(path.join(MODS, DS, 'guidance')).filter(name => name.endsWith('.md')).sort()
  assert.equal(guidance.length, 3)
  assert.deepEqual(manifest.guidance, guidance.map(name => `guidance/${name}`))
  assert.deepEqual(Object.keys(manifest.fonts.files),
    FONT_NAMES.map(name => `fonts/${name}`))
  assert.deepEqual(manifest.fonts.licence, ['fonts/OFL.txt', 'fonts/Inter-OFL.txt']) // JetBrains Mono's, Inter's
  assert.equal(manifest.shipped, true)
  assert.deepEqual(manifest.platforms, { web: 'build/tokens.css', python: 'build/design_tokens.py' })
})

test('a font change with an unchanged design-system version is refused: exit 2, nothing written', t => {
  const copy = copyOfMods(t)
  fs.appendFileSync(copy.at('sinter-extension/fonts/OFL.txt'), 'changed')
  const before = Object.fromEntries(DS_FILES.map(file => [file, copy.text(file)]))
  const run = generator('--root', copy.root)
  assert.equal(run.status, 2, output(run))
  assert.ok(run.stderr.includes('version') && !run.stderr.includes('Traceback'), output(run))
  for (const file of DS_FILES) assert.equal(copy.text(file), before[file], file)
})

test('system litter in the fonts folder is never listed in the manifest', t => {
  const copy = copyOfMods(t)
  for (const litter of ['.DS_Store', 'Thumbs.db', 'desktop.ini']) fs.writeFileSync(copy.at(`sinter-extension/fonts/${litter}`), 'litter')
  const run = generator('--root', copy.root, '--check')
  assert.equal(run.status, 0, output(run))
  assert.deepEqual(Object.keys(JSON.parse(copy.text(`${DS}/design-system.json`)).fonts.files),
    FONT_NAMES.map(name => `fonts/${name}`))
})

// j308 P7: spacing on the 4px grid. Drawing geometry keeps its literals; each entry says why (key: selector | property).
const GRID_EXEMPT = {
  '.standby | padding': 'left: the 26px of .ctl.fold plus one step, so the text starts at one place with or without it',
  '.standby > .ctl.fold | top': 'its 26px box centred on the first line of text',
  '.graph-box | padding': 'plot: top under the cold line calc, left mirrored by .graph-agents, right 38px for the axis labels',
  '.graph-box::before, .graph-box::after | right': 'axis labels inside the plot',
  '.graph-box::before | top': 'axis label "now"',
  '.graph-box::after | bottom': 'axis label "3 d" centred on the floor line',
  '.graph-cold | bottom': 'cold line height, over the box top padding',
  '.graph-cold::after | right': 'axis label "cold"',
  '.graph-cold::after | top': 'axis label "cold"',
  '.bar.coordinator | margin-right': 'graph column spacer; .agent-col.coordinator mirrors it',
  '.agent-col.coordinator | margin-right': 'graph column spacer; mirrors .bar.coordinator',
  '.graph-agents | padding': 'sides mirror .graph-box; 3px top and bottom fit AGENT_BOXES_MOST boxes in its 36px',
  '.spark | padding-top': 'spark chart: room for the week marker tick',
  '.spark > i > b | top': 'spark chart: the week marker tick',
}
const SPACING = /^(margin(-[a-z]+)?|padding(-[a-z]+)?|scroll-margin|gap|row-gap|column-gap|top|right|bottom|left|inset|--gutter)$/
// Spacing declarations after the token block, as [selector, property, value]; a rule in @media keeps its own selector.
const spacing = file => {
  const css = split(file).rest
  const found = [], open = []
  let last = 0
  for (let at = 0; at < css.length; at++) {
    if (css[at] === '{') { open.push(css.slice(last, at).trim().replace(/\s+/g, ' ')); last = at + 1 }
    else if (css[at] === ';' || css[at] === '}') {
      const declaration = css.slice(last, at).match(/^\s*([a-z-]+)\s*:\s*([\s\S]*?)\s*$/)
      if (declaration && open.length && SPACING.test(declaration[1])) found.push([open.at(-1), declaration[1], declaration[2]])
      if (css[at] === '}') open.pop()
      last = at + 1
    }
  }
  return found
}

test('board and roadmap spacing sits on the 4px grid through --space-n (j308 P7): no off-grid literal, no step written as px', () => {
  const steps = new Set(Object.entries(JSON.parse(read('build/palette.json')).general)
    .filter(([name]) => name.startsWith('--space-')).map(([, value]) => parseFloat(value)))
  const problems = [], declared = new Set()
  for (const file of PAGES) {
    assert.ok(split(file).rest.includes('var(--space-'), file)
    for (const [selector, property, value] of spacing(file)) {
      const key = `${selector} | ${property}`
      declared.add(key)
      if (key in GRID_EXEMPT) continue
      for (const [, number] of value.matchAll(/(-?\d+(?:\.\d+)?)px/g)) {
        const size = Math.abs(Number(number))
        if (size > 2 && (size % 4 !== 0 || steps.has(size))) problems.push(`${file}: ${selector} { ${property}: ${value} }`) // 1-2px: hairline
      }
    }
  }
  assert.deepEqual(problems, [])
  for (const key of Object.keys(GRID_EXEMPT)) assert.ok(declared.has(key), `exempt entry names no declaration: ${key}`)
})

test('nested rows indent one --space-3 a level, written as one series (j308 M-a)', () => {
  for (const depth of [1, 2, 3, 4])
    assert.ok(ruleOf(PAGES[0], `.nested.depth-${depth}`).includes(`margin-left: calc(var(--space-3) * ${depth});`), depth)
})

test('roadmap counts take the mono stack with tabular figures, as the board does (j308 M-d)', () => {
  for (const selector of ['.label .count', '.project-head .count, .project-head .due', '.whole-count', '.generated'])
    assert.ok(ruleOf(PAGES[1], selector).includes('font-family: var(--font-mono);'), selector)
})

test('only commands get padding, so a zero running fraction has no visible segment', () => {
  const board = PAGES[0]
  assert.ok(ruleOf(board, 'p.run, button.run').includes('padding: var(--space-1) var(--space-2);'))
  assert.match(ruleOf(board, '.meter > i'), /height: 100%; width: var\(--v, 0%\)/)
  assert.doesNotMatch(split(board).rest, /(?:^|[\s,])\.run\b|i\.run\s*\{[^}]*(?:padding|border|margin|width|height)/)
})

test('the grid keeps the binding worked examples (proposal P7)', () => {
  const board = PAGES[0]
  for (const selector of ['.graph-box', '.graph-agents']) assert.ok(ruleOf(board, selector).includes('gap: var(--space-1);'))
  assert.ok(ruleOf(board, '.readout').includes('margin-top: var(--space-1);'))
  assert.ok(ruleOf(board, '.readout .what').includes('padding: var(--space-2);'))
  assert.ok(ruleOf(board, '.row-top').includes('gap: var(--space-3);'))
  assert.ok(ruleOf(board, '.ask-summary').includes('margin: 0 0 var(--space-2);'))
  assert.ok(ruleOf(board, '.ctl, .toggle, .theme-switch button').includes('padding: var(--space-1) var(--space-2);'))
})
