"""The roadmap page's real files: untrusted text stays text, nothing external, and the install list matches the generator."""
import json
import re
from pathlib import Path

import pytest

import sessions_roadmap as roadmap

CIDE = Path(__file__).resolve().parents[3]
PAGE = CIDE / 'mods' / 'coordinator' / 'roadmap'
SOURCES = ('app.ts', 'app.js', 'index.html', 'style.css')
SVG_NAMESPACE = 'http://www.w3.org/2000/svg'
FONTS = CIDE / 'mods' / 'cide-look' / 'fonts'
URL = re.compile(r'''[a-z][a-z0-9+.-]*://[^\s"'`)]*|["'(]//[^\s"'`)]*|\bdata:(?:[a-z]+/|[,;])[^\s"'`)]*''',
                 re.IGNORECASE)  # data: with a mime type, `,` or `;`: never TypeScript's `data: RoadmapData`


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


def test_the_page_draws_in_theme_tokens_except_its_data_hues():
    # j23: a colour written into the drawing code stays the same in every theme: black dots on the light one.
    source = (PAGE / 'app.ts').read_text(encoding='utf-8')
    written = [line for line in source.splitlines() if re.search(r'#[0-9a-fA-F]{3,8}', line)]
    assert all(re.match(r"\s*(cide:|'light':|'dark':|const NONE = )", line) for line in written), written


def test_date_warning_draws_amber():
    css = (PAGE / 'style.css').read_text(encoding='utf-8')
    assert re.search(r'\.row \.state \{[^}]*color: var\(--amber\)', css)


def test_sessions_tier_runs_when_the_page_fonts_change():
    tiers = json.loads((CIDE / '.claude' / 'tests.json').read_text(encoding='utf-8'))['targets']
    assert 'mods/cide-look/fonts/**' in next(tier for tier in tiers if tier['name'] == 'sessions')['inputs']


def test_includes_list_every_page_file():
    includes = json.loads((CIDE / 'skills' / 'sessions' / 'includes.json').read_text(encoding='utf-8'))
    wanted = {f'roadmap/{name}': f'mods/coordinator/roadmap/{name}' for name in roadmap.PAGE_FILES}
    wanted |= {f'roadmap/{roadmap.FONTS_DIR}/{font.name}': f'mods/cide-look/fonts/{font.name}'
               for font in FONTS.iterdir()}
    assert len(wanted) == len(roadmap.PAGE_FILES) + 3  # regular, bold, licence
    assert {inner: source for inner, source in includes.items() if inner.startswith('roadmap/')} == wanted
    assert all((CIDE / source).is_file() for source in wanted.values())
