"""The roadmap page's real files: untrusted text stays text, nothing external, and the install list matches the generator."""
import base64
import hashlib
import json
import re
from pathlib import Path

import pytest

import sessions_roadmap as roadmap
from mods.build import make_themes

SINTER = Path(__file__).resolve().parents[3]
PAGE = SINTER / 'mods' / 'coordinator' / 'roadmap'
SOURCES = ('app.ts', 'app.js', 'index.html', 'style.css')
SVG_NAMESPACE = 'http://www.w3.org/2000/svg'
FONTS = SINTER / 'mods' / 'sinter-extension' / 'fonts'
URL = re.compile(r'''[a-z][a-z0-9+.-]*://[^\s"'`)]*|["'(]//[^\s"'`)]*|\bdata:(?:[a-z]+/|[,;])[^\s"'`)]*''',
                 re.IGNORECASE)  # data: with a mime type, `,` or `;`: never TypeScript's `data: RoadmapData`
HEX = re.compile(r'#[0-9a-fA-F]{3,8}(?![0-9a-zA-Z_])')  # a colour; not `#${id}` in a template text


# These two packaged illustrations are the only embedded resources. Keep the expected
# digests independent of the generator. A new image needs review in both places.
ART = {
    'lightside': '9d5d1fefe39cec939b070f40c1a028f1eaf875666f22109f39b72c00bd3496a6',
    'darkside': '446dd7535ff92fcb0fb01c977d90a397d6d4df9c542e65c4de75218722995c0d',
}
FACES = ('JetBrainsMono-Regular.ttf', 'JetBrainsMono-Bold.ttf', 'Inter-Regular.ttf', 'Inter-SemiBold.ttf')


def _page_resources(css):
    """Require exact resources and locations in the generated sheet, then scan the rest as before."""
    for theme, digest in ART.items():
        image = SINTER / 'mods/sinter-extension/resources/workspace' / (theme + '.svg')
        raw = image.read_bytes().replace(b'\r\n', b'\n')
        assert hashlib.sha256(raw).hexdigest() == digest
        uri = 'data:image/svg+xml;base64,' + base64.b64encode(raw).decode('ascii')
        scope = f':root[data-theme="{theme}"] {{\n'
        declaration = f'  --panorama: url("{uri}");\n'
        assert css.count(scope + declaration) == 1, theme
        css = css.replace(scope + declaration, scope, 1)
    # Do not grant an exemption to a type, a directory, or the rest of a skin.
    for font in FACES:
        assert (FONTS / font).is_file()
        value = f'url("{roadmap.FONTS_DIR}/{font}")'
        assert re.search(r'^@font-face \{[^{}]*' + re.escape(value) + r';[^{}]*\}$', css, re.M), font
        css = css.replace(value, '', 1)
    assert not re.search(r'--panorama\s*:|data\s*:|@import|(?:url|image-set)\s*\(', css, re.I)
    assert not URL.search(css)


@pytest.mark.parametrize('name', SOURCES)
def test_no_innerhtml_or_external_url(name):
    text = (PAGE / name).read_text(encoding='utf-8')
    assert not re.search(r'innerHTML|outerHTML|insertAdjacentHTML|document\.write|@import', text)
    if name == 'style.css':
        _page_resources(text)
    else:
        assert set(URL.findall(text)) <= {SVG_NAMESPACE}


@pytest.mark.parametrize('line', ['url(data:font/woff2;base64,AAAA)', 'src="data:,x"', "'DATA:image/png;base64,AA'",
                                  'https://x.example', '"//x.example/a.js"'])
def test_url_pattern_catches(line):
    assert URL.search(line)


def test_url_pattern_leaves_a_typescript_annotation():
    assert not URL.search('const draw = (data: RoadmapData): void => {')


def test_page_loads_only_its_own_files():
    html = (PAGE / 'index.html').read_text(encoding='utf-8')
    assert set(re.findall(r'(?:src|href)="([^"]+)"', html)) == {'style.css', roadmap.DATA_FILE, 'theme.js', 'app.js'}
    css = (PAGE / 'style.css').read_text(encoding='utf-8')
    _page_resources(css)


@pytest.mark.parametrize('extra', [
    'url(data:font/woff2;base64,AAAA)', 'URL("DATA:image/svg+xml;base64,AA")',
    'url(extra.svg)', 'UrL("https://example.org/a")', 'image-set("remote.png" 1x)',
    'url("fonts/../Inter-Regular.ttf")', 'url("fonts/Inter-Regular.ttf")',
    '@import "print.css"', '--panorama: none',
])
def test_reject_unlisted_page_resources(extra):
    css = (PAGE / 'style.css').read_text(encoding='utf-8')
    with pytest.raises(AssertionError):
        _page_resources(css + '\n.test { background: ' + extra + '; }')


def test_art_must_be_unchanged_and_only_in_its_own_scope():
    css = (PAGE / 'style.css').read_text(encoding='utf-8')
    first, second = re.findall(r'^  --panorama: [^\n]+\n', css, re.M)
    for replacement in ('', first.replace('base64,', 'base64,A'), second, first + first):
        with pytest.raises(AssertionError):
            _page_resources(css.replace(first, replacement, 1))
    with pytest.raises(AssertionError):
        _page_resources(css.replace(first, '', 1) + '\n.different {\n' + first + '}\n')


def test_the_page_draws_in_theme_tokens_alone():
    # j23: a colour written into the drawing code stays the same in every theme: black dots on the light one.
    # j105 D25: the project hues went, so no hex is left in the drawing code at all.
    source = (PAGE / 'app.ts').read_text(encoding='utf-8')
    assert [line for line in source.splitlines() if HEX.search(line)] == []


def test_the_hex_rule_catches_a_colour_and_leaves_a_template_text():
    assert HEX.search("fill: '#ff7a3d',") and HEX.search('stroke="#000"')
    assert not HEX.search('throw new Error(`index.html has no #${id}`)')


def test_track_keeps_exact_counts_with_blocks_for_small_sets_and_a_solid_dense_segment():
    # The DOM tests exercise both the whole and project tracks. Check the shipped drawing and CSS together.
    source = (PAGE / 'app.js').read_text(encoding='utf-8')
    track = source.split('const track =', 1)[1].split('return line', 1)[0]
    assert "line.setAttribute('aria-label', countsText(jobs))" in track
    assert "const count = jobs[kind].length" in track and 'part.style.flexGrow = String(count)' in track
    assert ("if (kind === 'now' && count <= 32) for (let task = 0; task < count; task++) "
            "part.append(element('b', ''))") in track
    assert track.count('part.append(') == 1 and 'line.append(part)' in track
    css = (PAGE / 'style.css').read_text(encoding='utf-8')
    assert '.track .now:empty { background: var(--accent); }' in css


def test_narrow_track_blocks_and_gaps_fit_before_the_queued_segment():
    # Even a 320px page can give Now only a few pixels beside a large queue. The blocks can shrink to
    # zero and the 31 gaps at the last individual-block count must leave space for the blocks themselves.
    css = (PAGE / 'style.css').read_text(encoding='utf-8')
    assert re.search(r'(?m)^[.]track i [{] flex-basis: 0; flex-shrink: 1; [^}]*min-width: 2px;', css)
    now = re.findall(r'(?m)^[.]track [.]now [{]([^}]*)[}]', css)
    assert len(now) == 1 and 'display: flex;' in now[0] and 'min-width:' not in now[0]
    gap = re.search(r'gap: min\((\d+)px, (\d+)%\);', now[0])
    assert gap
    pixels, percent = map(int, gap.groups())
    assert re.search(r'(?m)^[.]track [.]now b [{] flex: 1 1 0; min-width: 0; background: var\(--accent\);', css)
    for width in (2, 24, 296):  # minimum segment, small share, entire 320px track after page padding
        assert 0 < 31 * min(pixels, width * percent / 100) < width


def test_date_warning_draws_amber():
    css = (PAGE / 'style.css').read_text(encoding='utf-8')
    assert re.search(r'[.]project [.]date-state [{][^}]*color: var[(]--amber[)]', css)


def _roadmap_styles(css: str) -> tuple[str, str]:
    """Only the generated, root-scoped opt-ins may change the original page style."""
    mods = SINTER / 'mods'
    themes = json.loads((mods / 'build/palette.json').read_text(encoding='utf-8'))['themes']
    keys = [key for key, spec in themes.items() if spec.get('styled') is True]
    assert keys and not set(keys).intersection(('sinter', 'dark', 'light'))
    before, tail = css.split(make_themes.SKINS_BEGIN)
    inside, after = tail.split(make_themes.SKINS_END)
    skins = make_themes.SKINS_BEGIN + inside + make_themes.SKINS_END
    # The generator checks balanced fragments. Independently pin every outer selector, including the shared one.
    assert skins == make_themes.skins(mods, themes, 'coordinator/roadmap/style.css')
    attrs = [f'[data-theme="{key}"]' for key in keys]
    scopes = [f':root:is({", ".join(attrs)})', *(':root' + attr for attr in attrs)]
    assert [line for line in inside.splitlines() if line and not line.startswith(' ')] == [
        line for scope in scopes for line in (scope + ' {', '}')]
    return before + after, inside


def _focus_rings(base: str, skins: str):
    # The explorer contains the map, task buttons and inspector, including its narrow dialog.
    for selector, width in [('summary:focus-visible', 1), ('.theme-switch button:focus-visible', 1),
                            ('.views button:focus-visible, .explore :focus-visible', 2)]:
        assert f'\n{selector} {{ outline: {width}px solid var(--accent);' in base
    # Only this complete rule removes the decorative border from an unfocused view switch.
    exception = '.views button:not(:focus-visible) { outline: none; }'
    skins = re.sub(r'(?<=[{}])\s*' + re.escape(exception), '', skins, count=1)
    for prop, value in re.findall(r'(?<![-\w])(outline(?:-width|-style|-color)?)\s*:\s*([^;}]+)', base + skins, re.I):
        if prop == 'outline-color':
            assert value == 'var(--accent)'
        else:
            assert prop == 'outline' and re.fullmatch(r'[1-9]\d*px solid var\(--(?:accent|text|outline)\)', value), value


def test_every_fold_takes_a_focus_ring():
    _focus_rings(*_roadmap_styles((PAGE / 'style.css').read_text(encoding='utf-8')))
    assert 'tabindex' not in (PAGE / 'app.ts').read_text(encoding='utf-8')


def test_no_boxes_brackets_or_capitals():
    # j105 D2, D13: sections sit on the page ground under a hairline; no corner brackets, tracking or capitals.
    css, _ = _roadmap_styles((PAGE / 'style.css').read_text(encoding='utf-8'))
    assert not re.search(r'[.]win[ {,]|--bracket|text-transform|letter-spacing|::after', css)
    # The one full border: the theme switch's buttons (clear, then the outline colour when pressed).
    assert re.findall(r'[{ ]border: [^;]*;', css) == [' border: 1px solid transparent;']
    assert re.findall(r'border-radius: [^;]*;', css) == ['border-radius: 3px;']


def test_columns_stack_then_sit_three_abreast():
    css = (PAGE / 'style.css').read_text(encoding='utf-8')
    assert '.columns { display: grid; grid-template-columns: minmax(0, 1fr);' in css
    wide = css[css.index('@media (min-width: 720px)'):]
    assert '.columns { grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--space-5); }' in wide
    assert '.column.done { order: -1; }' in wide
    # app.ts opens the Done fold at the same width the columns sit side by side.
    assert "const WIDE = '(min-width: 720px)'" in (PAGE / 'app.ts').read_text(encoding='utf-8')


def test_ghost_draws_the_queued_track_never_text():
    # j105 D22: the ghost grey is under the text floor; it may fill a mark only.
    css = (PAGE / 'style.css').read_text(encoding='utf-8')
    rules = css[css.index('/* tokens:end */'):]
    readers = [line for line in rules.splitlines() if 'var(--ghost)' in line]
    assert len(readers) == 1 and readers[0].startswith('.track .next {') and ' color:' not in readers[0], readers


def test_the_window_token_is_gone_with_the_boxes():
    for name in SOURCES:
        assert '--window' not in (PAGE / name).read_text(encoding='utf-8'), name


def test_sessions_tier_runs_when_the_page_fonts_change():
    tiers = json.loads((SINTER / '.claude' / 'tests.json').read_text(encoding='utf-8'))['targets']
    assert 'mods/sinter-extension/fonts/**' in next(tier for tier in tiers if tier['name'] == 'sessions')['inputs']


def test_includes_list_every_page_file():
    includes = json.loads((SINTER / 'skills' / 'sessions' / 'includes.json').read_text(encoding='utf-8'))
    wanted = {f'roadmap/{name}': f'mods/coordinator/roadmap/{name}' for name in roadmap.PAGE_FILES}
    wanted |= {f'roadmap/{roadmap.FONTS_DIR}/{font.name}': f'mods/sinter-extension/fonts/{font.name}'
               for font in FONTS.iterdir()}
    assert len(wanted) == len(roadmap.PAGE_FILES) + 6  # JetBrains Mono regular, bold, licence; Inter the same (j308)
    assert {inner: source for inner, source in includes.items() if inner.startswith('roadmap/')} == wanted
    assert all((SINTER / source).is_file() for source in wanted.values())
