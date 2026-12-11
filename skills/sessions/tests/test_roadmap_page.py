"""The roadmap page's real files: untrusted text stays text, nothing external, and the install list matches the generator."""
import json
import re
from pathlib import Path

import pytest

import sessions_roadmap as roadmap

SINTER = Path(__file__).resolve().parents[3]
PAGE = SINTER / 'mods' / 'coordinator' / 'roadmap'
SOURCES = ('app.ts', 'app.js', 'index.html', 'style.css')
SVG_NAMESPACE = 'http://www.w3.org/2000/svg'
FONTS = SINTER / 'mods' / 'sinter-extension' / 'fonts'
URL = re.compile(r'''[a-z][a-z0-9+.-]*://[^\s"'`)]*|["'(]//[^\s"'`)]*|\bdata:(?:[a-z]+/|[,;])[^\s"'`)]*''',
                 re.IGNORECASE)  # data: with a mime type, `,` or `;`: never TypeScript's `data: RoadmapData`
HEX = re.compile(r'#[0-9a-fA-F]{3,8}(?![0-9a-zA-Z_])')  # a colour; not `#${id}` in a template text


@pytest.mark.parametrize('name', SOURCES)
def test_no_innerhtml_or_external_url(name):
    text = (PAGE / name).read_text(encoding='utf-8')
    assert not re.search(r'innerHTML|outerHTML|insertAdjacentHTML|document\.write|@import', text)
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
    fonts = re.findall(r'''url\(["']?([^"')]+)''', css)
    assert fonts and all(font.startswith(roadmap.FONTS_DIR + '/') for font in fonts)
    assert all((FONTS / Path(font).name).is_file() for font in fonts)


def test_the_page_draws_in_theme_tokens_alone():
    # j23: a colour written into the drawing code stays the same in every theme: black dots on the light one.
    # j105 D25: the project hues went, so no hex is left in the drawing code at all.
    source = (PAGE / 'app.ts').read_text(encoding='utf-8')
    assert [line for line in source.splitlines() if HEX.search(line)] == []


def test_the_hex_rule_catches_a_colour_and_leaves_a_template_text():
    assert HEX.search("fill: '#ff7a3d',") and HEX.search('stroke="#000"')
    assert not HEX.search('throw new Error(`index.html has no #${id}`)')


def test_a_track_keeps_a_block_for_every_task_in_progress():
    # A narrow track gave the segment less than its blocks need: they ran over the queued part beside it.
    css = (PAGE / 'style.css').read_text(encoding='utf-8')
    assert re.search(r'(?m)^[.]track [.]now [{][^}]*min-width: min-content;', css)


def test_date_warning_draws_amber():
    css = (PAGE / 'style.css').read_text(encoding='utf-8')
    assert re.search(r'[.]project [.]date-state [{][^}]*color: var[(]--amber[)]', css)


def test_every_fold_takes_a_focus_ring():
    # The folds are the page's only controls besides the theme switch: a keyboard must see where it is.
    css = (PAGE / 'style.css').read_text(encoding='utf-8')
    assert re.search(r'(?m)^summary:focus-visible [{][^}]*outline: 1px solid var[(]--accent[)]', css)
    assert re.search(r'[.]theme-switch button:focus-visible [{][^}]*outline: 1px solid var[(]--accent[)]', css)
    assert not re.search(r'outline: *(none|0)[; ]', css)
    assert 'tabindex' not in (PAGE / 'app.ts').read_text(encoding='utf-8')


def test_no_boxes_brackets_or_capitals():
    # j105 D2, D13: sections sit on the page ground under a hairline; no corner brackets, tracking or capitals.
    css = (PAGE / 'style.css').read_text(encoding='utf-8')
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
