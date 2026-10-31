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
URL = re.compile(r'''[a-z][a-z0-9+.-]*://[^\s"'`)]*|["'(]//[^\s"'`)]*''', re.IGNORECASE)


@pytest.mark.parametrize('name', SOURCES)
def test_no_innerhtml_or_external_url(name):
    text = (PAGE / name).read_text(encoding='utf-8')
    assert not re.search(r'innerHTML|outerHTML|insertAdjacentHTML|document\.write|@import', text)
    assert set(URL.findall(text)) <= {SVG_NAMESPACE}


def test_page_loads_only_its_own_files():
    html = (PAGE / 'index.html').read_text(encoding='utf-8')
    assert set(re.findall(r'(?:src|href)="([^"]+)"', html)) == {'style.css', roadmap.DATA_FILE, 'app.js'}
    css = (PAGE / 'style.css').read_text(encoding='utf-8')
    fonts = re.findall(r'''url\(["']?([^"')]+)''', css)
    assert fonts and all(font.startswith(roadmap.FONTS_DIR + '/') for font in fonts)
    assert all((FONTS / Path(font).name).is_file() for font in fonts)


def test_includes_list_every_page_file():
    includes = json.loads((CIDE / 'skills' / 'sessions' / 'includes.json').read_text(encoding='utf-8'))
    wanted = {f'roadmap/{name}': f'mods/coordinator/roadmap/{name}' for name in roadmap.PAGE_FILES}
    wanted |= {f'roadmap/{roadmap.FONTS_DIR}/{font.name}': f'mods/cide-look/fonts/{font.name}'
               for font in FONTS.iterdir()}
    assert len(wanted) == len(roadmap.PAGE_FILES) + 3  # regular, bold, licence
    assert {inner: source for inner, source in includes.items() if inner.startswith('roadmap/')} == wanted
    assert all((CIDE / source).is_file() for source in wanted.values())
