"""j454 task 3: the guide page (sinterlib/guide.py, guide_page.py) and `sinter.py guide`. Every test works on a tmp copy
of the sources the page reads, with a fixture guide/source.md; no real browser (opener injected or webbrowser faked)."""
import ast
import contextlib
import html
import io
import re
import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

import pytest

from helpers import ROOT, installer
from sinterlib import config, guide, guide_page, guide_sources
from sinterlib.config import Refusal
from sinterlib.guide_markdown import slug

COPIED = ('README.md', 'INSTALL.md', 'AGENTS.md', 'mods/README.md', 'skills/stacks/skill/INDEX.md',
          'skills/stacks/skill/SKILL.md', 'skills/sessions/skill/sessions_base.py',
          'mods/design-system/sinter/build/tokens.css')
FIXTURE = '''# Sinter guide

## Sinter in one page

<!-- generated: intro -->

It is for people who want work proven by checks. Read `README.md` for more.

## Is it worth installing

<!-- generated: worth -->

## What day one gives you

<!-- generated: gives -->

<!-- slide -->

<!-- generated: contents -->

<!-- generated: skills -->

## Where it runs

<!-- generated: runs -->

## Installing

<!-- generated: install -->

The steps without a session: [the install guide](../INSTALL.md).

## Your session team

Core roles:

<!-- generated: roles -->

<!-- generated: using -->

## Project types

<!-- generated: types -->

<!-- generated: statuses -->

## Updating and undoing

<!-- generated: daily -->
'''


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))
    return path


def copy_of_sinter(folder: Path, source: str = FIXTURE) -> Path:
    """The sources the page reads plus the files its links name: a tmp copy, never the real clone."""
    for name in COPIED:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, folder / name)
    for skill in sorted((ROOT / 'skills').glob('*/skill/SKILL.md')):
        target = folder / skill.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(skill, target)
    shutil.copytree(ROOT / 'machines', folder / 'machines')
    shutil.copytree(ROOT / 'sinterlib' / 'guide_assets', folder / 'sinterlib' / 'guide_assets')
    write(folder / 'guide' / 'source.md', source)
    return folder


@pytest.fixture
def folder(tmp_path):
    return copy_of_sinter(tmp_path / 'sinter')


def section_of(page: str, section_id: str) -> str:
    match = re.search(rf'<section id="{section_id}">\n(.*?)\n</section>', page, re.S)
    assert match, section_id
    return match.group(1)


def slides_of(page: str, section_id: str) -> list[str]:
    return section_of(page, section_id).split('<div class="slide">')[1:]


def main(folder, *args, **options):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = installer().main(['guide', *args], env={}, sinter_dir=folder, **options)
    return code, out.getvalue()


def dummy_page(folder: Path) -> Path:
    return write(folder / 'guide' / 'index.html', '<!DOCTYPE html>\n')


# generate

GENERATE = 'import sys; from pathlib import Path; from sinterlib import guide; ' \
           'Path(sys.argv[2]).write_bytes(guide.generate(Path(sys.argv[1])).encode())'


def test_generate_deterministic(folder, tmp_path):
    first = guide.generate(folder)
    assert first == guide.generate(folder)
    assert '\r' not in first and first.endswith('\n')
    assert str(folder) not in first and folder.as_posix() not in first
    for seed in ('1', '2'):  # another process, another string-hash order: same bytes
        out = tmp_path / f'page-{seed}.html'
        env = {**os.environ, 'PYTHONHASHSEED': seed, 'PYTHONPATH': str(ROOT)}
        subprocess.run([sys.executable, '-c', GENERATE, str(folder), str(out)], env=env, cwd=tmp_path, check=True)
        assert out.read_bytes().decode('utf-8') == first, seed


def test_same_page_from_two_folders(tmp_path):
    one = copy_of_sinter(tmp_path / 'one' / 'sinter')
    other = copy_of_sinter(tmp_path / 'with space' / 'sinter')
    assert guide.generate(one) == guide.generate(other)


def test_crlf_sources_same_page(tmp_path):
    plain = copy_of_sinter(tmp_path / 'plain')
    crlf = copy_of_sinter(tmp_path / 'crlf')
    paths = [crlf / name for name in COPIED] + sorted(crlf.glob('skills/*/skill/SKILL.md'))
    paths += sorted((crlf / 'machines').glob('*.json')) + sorted((crlf / 'sinterlib' / 'guide_assets').glob('*'))
    paths.append(crlf / 'guide' / 'source.md')
    for path in paths:
        text = path.read_bytes().decode('utf-8').replace('\r\n', '\n')
        path.write_bytes(text.replace('\n', '\r\n').encode('utf-8'))
    assert guide.generate(crlf) == guide.generate(plain)


def test_unknown_block_refused(tmp_path):
    folder = copy_of_sinter(tmp_path / 'sinter', FIXTURE.replace('<!-- generated: roles -->', '<!-- generated: nope -->'))
    with pytest.raises(Refusal, match=r'guide/source\.md line \d+.*nope'):
        guide.generate(folder)


def test_ids_unique_and_nav_matches(folder):
    page = guide.generate(folder)
    ids = re.findall(r'\sid="([^"]+)"', page)
    assert len(ids) == len(set(ids))
    sections = re.findall(r'<section id="([^"]+)">', page)
    nav = re.search(r'<nav[^>]*>\n(.*?)\n</nav>', page, re.S).group(1)
    assert re.findall(r'<a href="#([^"]+)">', nav) == sections
    assert sections[0] == 'sinter-in-one-page' and 'installing' in sections and 'where-it-runs' in sections
    assert page.count('<h1>') == 1 and '<h1>Sinter guide</h1>' in page


def test_block_headings_kept_unless_section(folder):
    page = guide.generate(folder)
    assert 'id="readme-where-it-runs"' not in page  # same slug as its hand section: dropped
    assert 'id="readme-install"' not in page  # GUIDE_SECTIONS maps Install to the Installing section: dropped
    for heading in ('Every day', 'Updates are proven on one machine first', 'Removing Sinter', 'What it gives you'):
        assert f'<h3 id="readme-{guide.slug(heading)}">{heading}</h3>' in page
    assert '<h4 id="readme-what-code-enforces">What code enforces</h4>' in page
    assert '<h4 id="readme-limits">Limits</h4>' in page
    assert '<a href="../INSTALL.md">' in page and '<a href="#where-it-runs">Where it runs</a>' in page


def test_block_names_source(folder):
    page = guide.generate(folder)
    assert set(guide.BLOCKS) == {'intro', 'worth', 'gives', 'contents', 'runs', 'install', 'using', 'roles', 'skills',
                                 'types', 'statuses', 'daily'}
    for name, collect in guide.BLOCKS.items():
        label, body = collect(folder)
        assert label and '--' not in label and body.strip()
        attribute = guide.html.escape(label, quote=True)
        assert f'<!-- generated: {name}, source: {label} -->' in page
        assert f'<div class="block" data-source="{attribute}">' in page
    blocks = re.findall(r'<div class="block[^"]*"([^>]*)>', page)
    assert blocks and all(' data-source="' in attributes for attributes in blocks)
    assert guide.BLOCKS['worth'](folder)[0] == 'README.md, "Is it worth installing?"'


def test_description_escaped_not_rendered(folder):
    page = guide.generate(folder)
    assert 'p&lt;id&gt;' in page and 'p<id>' not in page
    assert '<code>new-project</code>' in page


def test_slide_split_marker(folder):
    page = guide.generate(folder)
    slides = slides_of(page, 'what-day-one-gives-you')
    assert 'id="readme-what-it-gives-you"' in slides[0] and 'id="readme-what-is-in-it"' not in slides[0]
    assert 'id="readme-what-is-in-it"' in slides[1]


def test_slide_items_split_large_block(folder, monkeypatch):
    monkeypatch.setitem(guide.SLIDE_ITEMS, 'skills', 5)
    page = guide.generate(folder)
    count = len(guide.BLOCKS['skills'](folder)[1].split('<li>')) - 1
    label = guide.html.escape(guide.BLOCKS['skills'](folder)[0], quote=True)
    parts = [slide for slide in slides_of(page, 'what-day-one-gives-you') if f'data-source="{label}"' in slide]
    blocks = [re.search(rf'data-source="{re.escape(label)}">\n(.*?)\n</div>', part, re.S).group(1) for part in parts]
    assert len(parts) == -(-count // 5) > 1
    assert sum(block.count('<li>') for block in blocks) == count
    assert all(block.count('<li>') <= 5 for block in blocks)
    worth = slides_of(page, 'is-it-worth-installing')  # one slide per README ### subsection
    subsections = guide.sources.readme_section(folder, 'Is it worth installing?').body.count('\n### ')
    assert subsections > 1 and sum(1 for slide in worth if '<h4 ' in slide) == subsections
    assert all(slide.count('<h4 ') <= 1 for slide in worth)


def test_lead_rides_with_first_subsection(folder):
    worth = slides_of(guide.generate(folder), 'is-it-worth-installing')
    assert '<p>For a person' in worth[0] and '<h4 id="readme-what-code-enforces">' in worth[0]


def test_table_split_by_rows_header_repeated(folder):
    page = guide.generate(folder)
    assert guide.TABLE_ROWS >= 1
    for section_id in ('is-it-worth-installing', 'where-it-runs'):
        slides = slides_of(page, section_id)
        full = re.findall(r'<table class="scroll-only">\n(.*?)\n</table>', section_of(page, section_id), re.S)
        assert full, section_id  # scroll mode: the whole table, once
        rows = full[0].count('<tr><td>')
        assert rows > guide.TABLE_ROWS
        chunks = [chunk for slide in slides
                  for chunk in re.findall(r'<table class="slide-only">\n(.*?)\n</table>', slide, re.S)]
        assert all(slide.count('<table class="slide-only">') <= 1 for slide in slides)
        first_table = chunks[:-(-rows // guide.TABLE_ROWS)]
        assert len(first_table) == -(-rows // guide.TABLE_ROWS)
        assert all(chunk.startswith('<thead>') and chunk.count('<tr><td>') <= guide.TABLE_ROWS for chunk in first_table)
        assert sum(chunk.count('<tr><td>') for chunk in first_table) == rows


def test_types_areas_sentence_case_counts_no_empty(folder):
    body = guide.BLOCKS['types'](folder)[1]
    areas = guide_sources.stack_areas(folder)
    assert any(not area.stacks and area.pieces for area in areas)  # the INDEX holds an area with pieces only
    for area in areas:
        name = area.name[:1].upper() + area.name[1:]
        if not area.stacks:
            assert f'<h3>{name}' not in body and f'<h3>{area.name}' not in body
            continue
        count = f'{len(area.stacks)} stack{"" if len(area.stacks) == 1 else "s"}'
        if area.pieces:
            count += f', {area.pieces} piece{"" if area.pieces == 1 else "s"}'
        assert f'<h3>{name} <span class="count">{count}</span></h3>' in body
    lines = body.split('\n')
    assert all(lines[index + 1] == '<ul>' for index, line in enumerate(lines) if line.startswith('<h3>'))


def test_continued_skill_slides_titled(folder):
    slides = slides_of(guide.generate(folder), 'what-day-one-gives-you')
    label = html.escape(guide.BLOCKS['skills'](folder)[0], quote=True)
    continued = [slide for slide in slides if f'<div class="block continued" data-source="{label}">' in slide]
    assert continued and all('<p class="slide-title">What day one gives you: skills</p>' in slide for slide in continued)


def test_continued_table_slides_carry_subsection(folder):
    slides = slides_of(guide.generate(folder), 'is-it-worth-installing')
    heading, checked = '', 0
    for slide in slides:
        found = re.findall(r'<h4 id="[^"]*">(.*?)</h4>', slide)
        if '<div class="block continued"' in slide and not found:
            assert f'<p class="slide-title">Is it worth installing: {heading}</p>' in slide, heading
            checked += 1
        heading = re.sub(r'<[^>]+>', '', found[-1]) if found else heading
    assert checked and heading


def test_self_contained(folder):
    page = guide.generate(folder)
    assert guide_page.check_self_contained(page, folder) == []
    assert guide_page.check_self_contained(page) == []
    planted = {
        'src': '<img src="https://example.com/a.png" alt="">',
        'url': '<style>main { background: url(a.png); }</style>',
        'text': '<p>see https://example.com now</p>',
        'fragment': '<a href="#no-such-id">x</a>',
        'outside': '<a href="../../elsewhere.md">x</a>',
        'script': '<script src="a.js"></script>',
        'import': '<style>@import "a.css";</style>',
        'font': '<style>@font-face { font-family: x; }</style>',
        'stylesheet': '<link rel="stylesheet" href="a.css">',
        'protocol-relative': '<script>fetch("//example.com/x");</script>',
        'refresh': '<meta http-equiv="refresh" content="0;url=a.html">',
    }
    for name, html_text in planted.items():
        assert guide_page.check_self_contained(page.replace('</main>', html_text + '\n</main>')), name
    missing = page.replace('</main>', '<a href="../NO-SUCH.md">x</a>\n</main>')
    assert guide_page.check_self_contained(missing, folder)


def test_colours_only_tokens(folder):
    page = guide.generate(folder)
    assert guide_page.check_colours(page) == []
    for planted in ('<style>a { color: #fff; }</style>', '<p style="color: rgb(1, 2, 3)">x</p>',
                    '<style>a { color: white; }</style>', '<p style="background: 1px solid Black">x</p>',
                    '<svg><rect fill="#fff"></rect></svg>', '<svg><path stroke="red"></path></svg>',
                    '<table bgcolor="navy"></table>', '<font color="blue">x</font>'):
        assert guide_page.check_colours(page.replace('</main>', planted + '\n</main>')), planted
    for allowed in ('<style>a { color: var(--accent); background: none; white-space: nowrap; }</style>',
                    '<style>a { border-color: currentColor; background: transparent; }</style>'):
        assert guide_page.check_colours(page.replace('</main>', allowed + '\n</main>')) == [], allowed


def test_page_has_nav_and_inline_script(folder):
    page = guide.generate(folder)  # no-script view: tests/test_guide_browser.py
    assert '<nav' in page and '<script>' in page and '<script src' not in page


def test_continued_spacing_only_in_slide_mode():
    rules = (ROOT / 'sinterlib' / 'guide_assets' / 'page.css').read_text(encoding='utf-8').split('\n')
    assert 'html.slides .block.continued > :first-child { margin-top: var(--space-3); }' in rules
    assert not [rule for rule in rules if rule.startswith('.block.continued > :first-child')]
    assert '.block.continued > ul:first-child { margin-top: var(--space-1); }' in rules  # scroll: list reads whole


def test_page_css_screenshot_review_rules():
    css = (ROOT / 'sinterlib' / 'guide_assets' / 'page.css').read_text(encoding='utf-8')
    rules = css.split('\n')
    assert 'html.slides .slide.current:focus-visible { outline: none; box-shadow: none; }' in rules  # frame: no ring
    assert 'code { font-family: var(--font-mono); font-size: var(--font-size-2); color: var(--text-strong); }' in rules
    assert 'h4 { font-size: var(--font-size-4); }' in rules
    assert 'gap: var(--space-1) var(--space-6);' in css  # inline role list: item gap wider than a word gap
    assert 'table.slide-only { display: none; }' in rules and 'html.slides table.scroll-only { display: none; }' in rules


def test_page_script_focus_and_keys():
    script = (ROOT / 'sinterlib' / 'guide_assets' / 'page.js').read_text(encoding='utf-8')
    assert 'ArrowDown' in script and 'ArrowUp' in script
    assert "closest('button')" not in script  # Space skips only Previous and Next, never the mode switch
    assert 'event.target === previousButton || event.target === nextButton' in script
    assert 'show(current - 1, true)' in script  # paging back lands at the end of the previous slide


def test_section_slug_slides_refused(tmp_path):
    folder = copy_of_sinter(tmp_path / 'sinter', FIXTURE + '\n## Slides\n\nText.\n')
    with pytest.raises(Refusal, match=r'guide/source\.md line \d+.*slides'):
        guide.generate(folder)


def test_dangling_hand_link_refused_naming_both_causes(tmp_path):
    folder = copy_of_sinter(tmp_path / 'sinter', FIXTURE + '\nSee [this](#no-such-section).\n')
    with pytest.raises(Refusal) as caught:
        guide.generate(folder)
    message = str(caught.value)
    assert '#no-such-section' in message and 'hand link' in message and 'GUIDE_SECTIONS' in message


# write, check

def test_write_then_check_clean(folder):
    code, message = guide.run(folder, 'write')
    page = folder / 'guide' / 'index.html'
    assert code == 0 and page.is_file() and b'\r\n' not in page.read_bytes()
    assert page.read_bytes().decode('utf-8') == guide.generate(folder)
    stamp = page.stat().st_mtime_ns
    assert guide.run(folder, 'write')[0] == 0 and page.stat().st_mtime_ns == stamp
    assert guide.run(folder, 'check')[0] == 0


def test_check_reports_drift_exit_1(folder):
    assert main(folder, '--check')[0] == 1  # no page yet
    assert main(folder, '--write')[0] == 0
    assert main(folder, '--check')[0] == 0
    page = folder / 'guide' / 'index.html'
    page.write_bytes(page.read_bytes() + b'<p>drift</p>\n')
    code, out = main(folder, '--check')
    assert code == 1 and 'python sinter.py guide --write' in out
    crlf = page.read_bytes().replace(b'<p>drift</p>\n', b'').replace(b'\n', b'\r\n')
    page.write_bytes(crlf)
    assert main(folder, '--check')[0] == 0  # LF-normalised compare


def test_refusal_leaves_page_unchanged(folder):
    assert main(folder, '--write')[0] == 0
    page = folder / 'guide' / 'index.html'
    before = page.read_bytes()
    readme = folder / 'README.md'
    text = readme.read_text(encoding='utf-8')
    marker = 'A project runs as a team from its first day.'
    assert marker in text
    readme.write_bytes(text.replace(marker, marker + ' A **bold** claim.').encode('utf-8'))
    code, out = main(folder, '--write')
    assert code == 1 and 'README.md line' in out and 'bold' in out
    assert page.read_bytes() == before
    assert not list((folder / 'guide').glob('*.tmp'))


def test_unreadable_page_is_drift_and_overwritten(folder):
    page = folder / 'guide' / 'index.html'
    page.write_bytes(b'\xff\xfe not utf-8')
    assert guide.run(folder, 'check')[0] == 1
    assert guide.run(folder, 'write')[0] == 0 and page.read_bytes().decode('utf-8') == guide.generate(folder)


def test_failed_write_leaves_no_temp_file(folder, monkeypatch):
    def refuse(source, target):
        raise OSError('disk full')
    monkeypatch.setattr(guide.os, 'replace', refuse)
    code, out = main(folder, '--write')
    assert code == 1 and 'disk full' in out
    assert sorted(path.name for path in (folder / 'guide').iterdir()) == ['source.md']


# open

def test_open_says_path_before_opening(folder):
    page = dummy_page(folder)
    said, seen = [], []
    code, message = guide.open_guide(folder, {}, 'win32', lambda uri: seen.append(list(said)), say=said.append)
    assert code == 0 and message == '' and said == [str(page)] and seen == [[str(page)]]


def test_open_writes_nothing_and_calls_opener(folder):
    page = dummy_page(folder)
    before = {path: path.stat().st_mtime_ns for path in folder.rglob('*')}
    calls = []
    code, message = guide.open_guide(folder, {}, 'win32', calls.append)
    assert (code, message) == (0, str(page))
    assert calls == [page.as_uri()] and calls[0].startswith('file:')
    assert {path: path.stat().st_mtime_ns for path in folder.rglob('*')} == before


def test_open_headless_no_call(folder):
    page = dummy_page(folder)
    for env, platform in (({}, 'linux'), ({'CLAUDE_CODE_REMOTE': 'true'}, 'win32'),
                          ({'CLAUDE_CODE_REMOTE': 'true', 'DISPLAY': ':0'}, 'linux')):
        calls = []
        assert guide.open_guide(folder, env, platform, calls.append) == (0, str(page))
        assert calls == [], (env, platform)
    for env, platform in (({'DISPLAY': ':0'}, 'linux'), ({'WAYLAND_DISPLAY': 'wayland-0'}, 'linux'), ({}, 'darwin')):
        assert guide.gui_likely(env, platform), (env, platform)
    missing = guide.open_guide(folder / 'nowhere', {}, 'win32', calls.append)
    assert missing[0] == 1 and 'sinter.py guide --write' in missing[1] and calls == []


def test_open_uses_file_uri_with_spaces(tmp_path):
    folder = tmp_path / 'a folder' / 'sinter'
    page = dummy_page(folder)
    calls = []
    guide.open_guide(folder, {}, 'win32', calls.append)
    assert calls == [page.as_uri()] and '%20' in calls[0] and ' ' not in calls[0]


class FakeBrowser:
    def __init__(self, name):
        self.name = name
        self.opened = []

    def open(self, uri):
        self.opened.append(uri)
        return True


def test_default_opener_skips_console_browser(folder, monkeypatch):
    page = dummy_page(folder)
    for name, opened in (('lynx', False), ('/usr/bin/w3m', False), ('www-browser', False), ('firefox', True)):
        browser = FakeBrowser(name)
        monkeypatch.setattr(webbrowser, 'get', lambda using=None: browser)
        assert guide.open_guide(folder, {}, 'win32', None) == (0, str(page))
        assert browser.opened == ([page.as_uri()] if opened else []), name


def test_default_opener_no_browser_prints_path(folder, monkeypatch):
    page = dummy_page(folder)

    def no_browser(using=None):
        raise webbrowser.Error('could not locate runnable browser')
    monkeypatch.setattr(webbrowser, 'get', no_browser)
    assert guide.open_guide(folder, {}, 'win32', None) == (0, str(page))


def test_cli_guide_before_install_context(folder, monkeypatch):
    page = dummy_page(folder)
    sinter = installer()
    monkeypatch.setattr(config, 'select_harness', lambda *args: (_ for _ in ()).throw(AssertionError('harness')))
    monkeypatch.setattr(sinter, '_context', lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError('context')))
    monkeypatch.setattr(guide, 'gui_likely', lambda env, platform: True)
    calls = []
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = sinter.main(['guide'], env={}, sinter_dir=folder, opener=lambda uri: calls.append((uri, out.getvalue())))
    assert code == 0 and out.getvalue() == str(page) + '\n'
    assert calls == [(page.as_uri(), str(page) + '\n')]  # the path printed before the browser opens
    assert main(folder, '--write')[0] == 0 and main(folder, '--check')[0] == 0


# j454 task 4: the real guide/source.md and the committed page, read-only.
REAL_PAGE = ROOT / 'guide' / 'index.html'
REAL_SOURCE = ROOT / 'guide' / 'source.md'
NUMBER_WORDS = re.compile(r'\b(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|'
                          r'sixteen|seventeen|eighteen|nineteen|twenty|dozen|hundred|thousand|twice)\b', re.I)
CODE_SPAN = re.compile(r'`([^`]+)`')
SCRIPT_COMMAND = re.compile(r'(?:python3? )?(sinter|sessions)\.py (\S+)')


def real_sections() -> set[str]:
    return {line[3:] for line in REAL_SOURCE.read_text(encoding='utf-8').splitlines() if line.startswith('## ')}


def heading_texts(page: str) -> set[str]:
    return {re.sub(r'<[^>]+>', '', inner) for inner in re.findall(r'<h[234][^>]*>(.*?)</h[234]>', page)}


def sessions_commands() -> set[str]:
    """Top-level sessions.py commands: `commands.add_parser('<name>'` in sessions.py and sessions_*.py, by AST."""
    names = set()
    for path in (ROOT / 'skills' / 'sessions' / 'skill').glob('sessions*.py'):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'add_parser'
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == 'commands'
                    and node.args and isinstance(node.args[0], ast.Constant)):
                names.add(node.args[0].value)
    return names


def sinter_commands() -> set[str]:
    parser = installer().build_parser()
    return set(next(action.choices for action in parser._actions if getattr(action, 'choices', None)))


def hand_prose() -> list[tuple[int, str]]:
    """source.md lines a person wrote: marker comments dropped, list markers and link targets cut."""
    lines = []
    for number, line in enumerate(REAL_SOURCE.read_text(encoding='utf-8').splitlines(), 1):
        if line.lstrip().startswith('<!--'):
            continue
        line = re.sub(r'^\s*(?:-|\d+\.)\s+', '', line)
        lines.append((number, re.sub(r'\]\([^)]*\)', ']', line)))
    return lines


def test_committed_page_matches_sources():
    fresh = guide.generate(ROOT)
    committed = REAL_PAGE.read_text(encoding='utf-8').replace('\r\n', '\n')
    assert fresh == committed, 'guide/index.html is out of date with its sources: run python sinter.py guide --write'


def test_every_skill_and_stack_listed():
    page = REAL_PAGE.read_text(encoding='utf-8')
    assert guide_sources.skills(ROOT) and any(area.stacks for area in guide_sources.stack_areas(ROOT))
    for skill in guide_sources.skills(ROOT):
        assert f'>{skill.name}<' in page and html.escape(' '.join(skill.description.split())) in page, skill.name
    for area in guide_sources.stack_areas(ROOT):
        for stack in area.stacks:
            assert f'>{stack.name}<' in page and html.escape(stack.line) in page, stack.name


def test_every_pulled_heading_present():
    from test_guide_markdown import SECTIONS
    texts = heading_texts(REAL_PAGE.read_text(encoding='utf-8'))
    section_slugs = {slug(name) for name in real_sections()}
    for heading in SECTIONS:
        body = guide_sources.readme_section(ROOT, heading).body
        nested = [line.lstrip('#').strip() for line in body.splitlines() if line.startswith('###')]
        for text in [heading] + nested:
            mapped = guide_sources.GUIDE_SECTIONS.get(text) in real_sections()  # dropped: the section says it
            assert slug(text) in section_slugs or mapped or html.escape(text) in texts, text


def test_guide_sections_match_map():
    sections = real_sections()
    for readme_heading, guide_heading in guide_sources.GUIDE_SECTIONS.items():
        assert guide_heading is None or guide_heading in sections, (readme_heading, guide_heading)


def test_real_page_self_contained():
    assert guide_page.check_self_contained(REAL_PAGE.read_text(encoding='utf-8'), ROOT) == []


def test_real_page_colours_only_tokens():
    assert guide_page.check_colours(REAL_PAGE.read_text(encoding='utf-8')) == []


def prose_problems(lines: list[tuple[int, str]]) -> list[str]:
    """T5: no number in hand prose; every code span names a real command, skill, INDEX entry or repo path."""
    skill_names = {skill.name for skill in guide_sources.skills(ROOT)}
    index_text = (ROOT / 'skills' / 'stacks' / 'skill' / 'INDEX.md').read_text(encoding='utf-8')
    index_entries = set(re.findall(r'^- \[([^\]]+)\]', index_text, re.M))
    commands = {'sinter': sinter_commands(), 'sessions': sessions_commands()}
    problems = []
    for number, line in lines:
        text = CODE_SPAN.sub('', line)
        if re.search(r'\d', text) or NUMBER_WORDS.search(text):
            problems.append(f'line {number}: a number in prose: {line}')
        for span in CODE_SPAN.findall(line):
            command = SCRIPT_COMMAND.match(span)
            if command:
                if command.group(2) not in commands[command.group(1)]:
                    problems.append(f'line {number}: no such command: {span}')
            elif span not in skill_names and span not in index_entries and not (ROOT / span).exists():
                problems.append(f'line {number}: code span names nothing real: {span}')
    return problems


def test_hand_prose_rules():
    lines = hand_prose()
    assert sum(1 for _, line in lines if line.strip()) > len(real_sections())  # prose present, not an emptied file
    assert prose_problems(lines) == []


def test_hand_prose_checker_reports_each_kind():
    planted = [(1, 'the 5 core sessions'), (2, 'about twelve skills'), (3, 'run `sessions.py nosuch`'),
               (4, 'see `no-such-skill`'), (5, 'run `python sinter.py guide`, the `testing` skill, `README.md`')]
    assert [problem.split(':')[0] for problem in prose_problems(planted)] == ['line 1', 'line 2', 'line 3', 'line 4']


def test_hand_prose_checker_catches_numbers_and_unknown_names():
    assert NUMBER_WORDS.search('the five core sessions') and not NUMBER_WORDS.search('one session, often')
    assert SCRIPT_COMMAND.match('python sinter.py guide').groups() == ('sinter', 'guide')
    assert 'guide' in sinter_commands() and 'nosuch' not in sinter_commands()
    assert {'go', 'raise', 'land'} <= sessions_commands() and 'nosuch' not in sessions_commands()


def test_readme_points_at_the_guide():
    readme = (ROOT / 'README.md').read_text(encoding='utf-8')
    intro = guide_sources.readme_intro(ROOT).body
    assert 'guide/index.html' not in intro and 'sinter.py guide' in readme and 'guide/index.html' in readme
