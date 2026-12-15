"""j454 task 3: the guide page (sinterlib/guide.py, guide_page.py) and `sinter.py guide`. Every test works on a tmp copy
of the sources the page reads, with a fixture guide/source.md; no real browser (opener injected or webbrowser faked)."""
import ast
import contextlib
import html
import io
import json
import re
import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

import pytest

from helpers import ROOT, installer
from sinterlib import config, guide, guide_images, guide_page, guide_sources
from sinterlib.config import Refusal

COPIED = ('README.md', 'INSTALL.md', 'AGENTS.md', 'mods/README.md', 'skills/stacks/skill/INDEX.md',
          'skills/stacks/skill/SKILL.md', 'skills/sessions/skill/sessions_base.py',
          'mods/design-system/sinter/build/tokens.css')
SKILL_NAMES = [skill.name for skill in guide_sources.skills(ROOT)]
STACK_NAMES = [stack.name for area in guide_sources.stack_areas(ROOT) for stack in area.stacks]


def hand_list(names) -> str:
    return '\n'.join(f'- `{name}`: a line for `{name}` with R&D.' for name in names)


SKILLS_LIST, TYPES_LIST = hand_list(SKILL_NAMES), hand_list(STACK_NAMES)
FIXTURE = f'''# Sinter guide

## Sinter in one page

<!-- generated: intro -->

It is for people who want work proven by checks. Read `README.md` for more.

## Is it worth installing

- Checks are code.

<!-- generated: board -->

<!-- generated: workspace -->

<!-- generated: roadmap -->

## What day one gives you

- A team of sessions.

<!-- slide -->

The skills each machine gets.

<!-- generated: skills -->
{SKILLS_LIST}

## Where it runs

- Everywhere Claude Code runs.

## Installing

The steps without a session: [the install guide](../INSTALL.md).

## Your session team

Core roles:

<!-- generated: roles -->

## Project types

<!-- generated: types -->
{TYPES_LIST}

<!-- slide -->

<!-- generated: statuses -->

## Updating and undoing

- Run the install again.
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
    shutil.copytree(ROOT / 'guide' / 'images', folder / 'guide' / 'images')
    shutil.copytree(ROOT / 'sinterlib' / 'guide_assets', folder / 'sinterlib' / 'guide_assets')
    write(folder / 'guide' / 'source.md', source)
    return folder


@pytest.fixture
def folder(tmp_path):
    return copy_of_sinter(tmp_path / 'sinter')


@pytest.fixture(autouse=True)
def no_name_lists(monkeypatch):
    """The image name check never reads the machine's name lists here; its own tests set them."""
    monkeypatch.setattr(guide_images, 'NAME_HITS', lambda root: lambda text: 0)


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


def block_of(page: str, name: str) -> tuple[str, str]:
    """(source label, HTML of every part) of a generated block on the page."""
    label = html.unescape(re.search(rf'<!-- generated: {name}, source: (.*?) -->', page).group(1))
    attribute = re.escape(html.escape(label, quote=True))
    parts = re.findall(rf'<div class="block(?: continued)?" data-source="{attribute}">\n(.*?)\n</div>', page, re.S)
    return label, '\n'.join(parts)


def test_block_names_source(folder):
    page = guide.generate(folder)
    assert set(guide.BLOCKS) == {'intro', 'roles', 'skills', 'types', 'statuses', 'board', 'workspace', 'roadmap'}
    for name in guide.BLOCKS:
        label, body = block_of(page, name)
        assert label and '--' not in label and body.strip()
        attribute = guide.html.escape(label, quote=True)
        assert f'<div class="block" data-source="{attribute}">' in page
    blocks = re.findall(r'<div class="block[^"]*"([^>]*)>', page)
    assert blocks and all(' data-source="' in attributes for attributes in blocks)
    assert '<a href="../INSTALL.md">' in page


def test_hand_lines_rendered_inline_not_as_prose(folder):
    page = guide.generate(folder)
    skills = block_of(page, 'skills')[1]
    assert skills.count('<li>') == len(SKILL_NAMES)
    assert '<li><code>new-project</code>: a line for <code>new-project</code> with R&amp;D.' in skills
    assert '- `' not in page  # the list is consumed, never rendered as Markdown text
    stack = STACK_NAMES[0]
    status = next(item.status for area in guide_sources.stack_areas(ROOT) for item in area.stacks if item.name == stack)
    assert (f'<li><code>{stack}</code> <span class="note">{status}</span>: a line for <code>{stack}</code> '
            f'with R&amp;D.</li>') in block_of(page, 'types')[1]


def test_skills_in_source_order_with_machine_note(tmp_path):
    reordered = FIXTURE.replace(SKILLS_LIST, hand_list(reversed(SKILL_NAMES)))
    folder = copy_of_sinter(tmp_path / 'sinter', reordered)
    for machine in ('cloud', 'linux', 'macos'):  # backup left out on three machines
        path = folder / 'machines' / f'{machine}.json'
        data = json.loads(path.read_text(encoding='utf-8'))
        data['skills'] = [name for name in data['skills'] if name != 'backup']
        write(path, json.dumps(data))
    skills = block_of(guide.generate(folder), 'skills')[1]
    assert re.findall(r'<li><code>([^<]+)</code>:', skills) == SKILL_NAMES
    assert '<span class="note">not on Claude Code on the web, Linux or macOS</span></li>' in skills


def test_machine_names_for_people():
    assert guide.machines_phrase(['linux']) == 'Linux'
    assert guide.machines_phrase(['cloud', 'linux']) == 'Claude Code on the web or Linux'
    assert guide.machines_phrase(['linux-sandbox', 'macos', 'windows']) == 'sandboxed Linux, macOS or Windows'
    assert set(guide.MACHINE_NAMES) == {path.stem for path in (ROOT / 'machines').glob('*.json')}
    page = REAL_PAGE.read_text(encoding='utf-8')
    assert 'not on:' not in page and not re.search(r'class="note">not on [^<]*\b(cloud|linux|macos|windows)\b', page)


def test_machine_without_a_name_refused(folder):
    write(folder / 'machines' / 'zz-small.json', '{"system": "zz-small", "skills": ["backup"]}')
    with pytest.raises(Refusal) as caught:
        guide.generate(folder)
    assert 'sinterlib/guide.py' in str(caught.value) and 'zz-small' in str(caught.value)


def test_slide_split_marker(folder):
    slides = slides_of(guide.generate(folder), 'project-types')
    assert 'data-source="skills/stacks/skill/INDEX.md' in slides[0] and 'SKILL.md, Statuses' not in slides[0]
    statuses = [slide for slide in slides if 'SKILL.md, Statuses' in slide]
    assert len(statuses) == 1 and 'INDEX.md' not in statuses[0]  # the marker opened a slide of its own


def test_slide_items_split_large_block(folder, monkeypatch):
    monkeypatch.setitem(guide.SLIDE_ITEMS, 'skills', 5)
    page = guide.generate(folder)
    label = html.escape(block_of(page, 'skills')[0], quote=True)
    parts = [slide for slide in slides_of(page, 'what-day-one-gives-you') if f'data-source="{label}"' in slide]
    blocks = [re.search(rf'data-source="{re.escape(label)}">\n(.*?)\n</div>', part, re.S).group(1) for part in parts]
    assert len(parts) == -(-len(SKILL_NAMES) // 5) > 1
    assert sum(block.count('<li>') for block in blocks) == len(SKILL_NAMES)
    assert all(block.count('<li>') <= 5 for block in blocks)


def test_real_skills_take_two_slides():
    assert -(-len(SKILL_NAMES) // guide.SLIDE_ITEMS['skills']) == 2


def test_types_areas_sentence_case_no_counts_no_empty(folder):
    body = block_of(guide.generate(folder), 'types')[1]
    areas = guide_sources.stack_areas(folder)
    assert any(not area.stacks and area.pieces for area in areas)  # the INDEX holds an area with pieces only
    for area in areas:
        name = area.name[:1].upper() + area.name[1:]
        if not area.stacks:
            assert f'<h3>{name}' not in body and f'<h3>{area.name}' not in body
            continue
        assert f'<h3>{name}</h3>' in body
    assert 'class="count"' not in body
    lines = body.split('\n')
    assert all(lines[index + 1] == '<ul>' for index, line in enumerate(lines) if line.startswith('<h3>'))


def test_continued_skill_slides_carry_the_section_title(folder):
    page = guide.generate(folder)
    slides = slides_of(page, 'what-day-one-gives-you')
    label = html.escape(block_of(page, 'skills')[0], quote=True)
    continued = [slide for slide in slides if f'<div class="block continued" data-source="{label}">' in slide]
    assert continued and all('<p class="slide-title">What day one gives you</p>' in slide for slide in continued)


# Hand lists: each Refusal names guide/source.md, the line and what to do; nothing is written.

def refusal_with(tmp_path, source: str) -> str:
    folder = copy_of_sinter(tmp_path / 'sinter', source)
    with pytest.raises(Refusal) as caught:
        guide.generate(folder)
    return str(caught.value)


def marker_line(source: str, name: str) -> int:
    return source.split('\n').index(f'<!-- generated: {name} -->') + 1


@pytest.mark.parametrize('name, listed', [('skills', SKILLS_LIST), ('types', TYPES_LIST)])
def test_hand_list_missing_refused(tmp_path, name, listed):
    source = FIXTURE.replace(listed + '\n', '')
    message = refusal_with(tmp_path, source)
    assert f'guide/source.md line {marker_line(source, name)}' in message and 'list' in message


@pytest.mark.parametrize('after', ['<!-- slide -->', '## Next section', '<!-- generated: roles -->'])
@pytest.mark.parametrize('name, listed', [('skills', SKILLS_LIST), ('types', TYPES_LIST)])
def test_hand_list_run_into_next_line_refused(tmp_path, name, listed, after):
    source = FIXTURE.replace(listed, listed + '\n' + after)
    message = refusal_with(tmp_path, source)
    line = marker_line(source, name) + len(listed.split('\n')) + 1
    assert f'guide/source.md line {line}' in message and 'A blank line must end the list' in message


@pytest.mark.parametrize('name, listed', [('skills', SKILLS_LIST), ('types', TYPES_LIST)])
def test_hand_list_blank_line_before_list_refused(tmp_path, name, listed):
    source = FIXTURE.replace(listed, '\n' + listed)
    assert f'guide/source.md line {marker_line(source, name)}' in refusal_with(tmp_path, source)


@pytest.mark.parametrize('bad', ['- backup: no code span.', '- `backup` makes backups.', '* `backup`: star.',
                                 '- `backup`:', '  goes on from the line before'])
def test_hand_list_item_shape_refused(tmp_path, bad):
    source = FIXTURE.replace(SKILLS_LIST, SKILLS_LIST + '\n' + bad)
    message = refusal_with(tmp_path, source)
    line = marker_line(source, 'skills') + len(SKILL_NAMES) + 1
    assert f'guide/source.md line {line}' in message and '- `name`: ' in message


@pytest.mark.parametrize('name, listed, item', [('skills', SKILLS_LIST, SKILL_NAMES[0]),
                                                ('types', TYPES_LIST, STACK_NAMES[0])])
def test_hand_list_duplicate_refused(tmp_path, name, listed, item):
    source = FIXTURE.replace(listed, listed + f'\n- `{item}`: again.')
    message = refusal_with(tmp_path, source)
    line = marker_line(source, name) + len(listed.split('\n')) + 1
    assert f'guide/source.md line {line}' in message and f'`{item}`' in message and 'Remove' in message


@pytest.mark.parametrize('name, listed, item', [('skills', SKILLS_LIST, SKILL_NAMES[-1]),
                                                ('types', TYPES_LIST, STACK_NAMES[-1])])
def test_hand_list_source_name_without_line_refused(tmp_path, name, listed, item):
    source = FIXTURE.replace(listed, '\n'.join(line for line in listed.split('\n') if f'`{item}`:' not in line))
    message = refusal_with(tmp_path, source)
    assert f'guide/source.md line {marker_line(source, name)}' in message
    assert f'add a line for `{item}` under <!-- generated: {name} --> in guide/source.md' in message


@pytest.mark.parametrize('name, listed', [('skills', SKILLS_LIST), ('types', TYPES_LIST)])
def test_hand_list_unknown_name_refused(tmp_path, name, listed):
    source = FIXTURE.replace(listed, listed + '\n- `no-such-thing`: made up.')
    message = refusal_with(tmp_path, source)
    line = marker_line(source, name) + len(listed.split('\n')) + 1
    where = 'skills in machines/*.json' if name == 'skills' else 'stacks in skills/stacks/skill/INDEX.md'
    assert f'guide/source.md line {line}' in message
    assert f'`no-such-thing` is not one of the {where}: remove its line from guide/source.md' in message


def test_only_the_reviewed_product_images_work_offline(folder):
    import base64
    page = guide.generate(folder)
    assert page.count('<img ') == len(guide_images.SCREENS) == 3
    for name, screen in guide_images.SCREENS.items():
        path = f'guide/images/sinter-{name}.png'
        data = (folder / path).read_bytes()
        value = 'data:image/png;base64,' + base64.b64encode(data).decode('ascii')
        assert path in page and f'src="{value}"' in page and screen.alt in page
        assert path in (folder / 'README.md').read_text(encoding='utf-8')
        assert int.from_bytes(data[16:20], 'big') == screen.width
        assert int.from_bytes(data[20:24], 'big') == screen.height
        assert guide_page.check_self_contained(f'<img src="{value}">') == []
        for bad in (f'<img src="{value}x">', f'<script src="{value}"></script>', f'<a href="{value}">x</a>',
                    '<img src="data:image/png;base64,dGVzdA==">', '<img src="data:image/svg+xml;base64,PHN2Zy8+">',
                    '<img src="data:image/png;base64,%%%">'):
            problems = guide_page.check_self_contained(bad)
            assert problems and all('base64' not in problem for problem in problems)


def test_changed_or_missing_image_keeps_the_existing_guide(folder):
    assert main(folder, '--write')[0] == 0
    path = folder / 'guide' / 'images' / 'sinter-board.png'
    page = folder / 'guide' / 'index.html'
    before = page.read_bytes()
    path.write_bytes(path.read_bytes() + b'unreviewed')
    for damage in ('changed', 'missing'):
        if damage == 'missing':
            path.unlink()
        code, out = main(folder, '--write')
        assert code == 1 and 'sinter-board.png' in out
        assert page.read_bytes() == before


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
    assert 'slide-only' not in css and 'scroll-only' not in css and '.count' not in css  # README tables, counts: gone
    assert not re.search(r'\b(table|th|td)\b', css)  # no table on the page: no table rules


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
    write(folder / 'guide' / 'source.md', FIXTURE.replace(SKILLS_LIST, SKILLS_LIST + '\n- `no-such-skill`: made up.'))
    code, out = main(folder, '--write')
    assert code == 1 and 'guide/source.md line' in out and 'no-such-skill' in out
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
    assert sorted(path.name for path in (folder / 'guide').iterdir()) == ['images', 'source.md']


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


def real_hand_lines(name: str) -> dict[str, str]:
    """`- `x`: line` items right under `<!-- generated: NAME -->` in the real source.md: name -> line."""
    lines = REAL_SOURCE.read_text(encoding='utf-8').splitlines()
    found = {}
    for line in lines[lines.index(f'<!-- generated: {name} -->') + 1:]:
        match = re.fullmatch(r'- `([^`]+)`: (.+)', line)
        if not match:
            break
        found[match.group(1)] = match.group(2)
    return found


def test_every_skill_and_stack_on_the_page_with_its_hand_line():
    page = REAL_PAGE.read_text(encoding='utf-8')
    skills, stacks = real_hand_lines('skills'), real_hand_lines('types')
    assert set(skills) == set(SKILL_NAMES) and set(stacks) == set(STACK_NAMES)
    for name, line in [*skills.items(), *stacks.items()]:
        rendered = guide.inline(line, guide.SOURCE)
        assert re.search(rf'<li><code>{re.escape(name)}</code>[^\n]*: {re.escape(rendered)}', page), name


def github_slug(heading: str) -> str:
    """GitHub's heading anchor: lowercase, punctuation dropped (hyphen and underscore kept), spaces to `-`."""
    return re.sub(r'[^\w\- ]', '', heading.strip().lower()).replace(' ', '-')


def doc_link_problems(source: str, root: Path) -> list[str]:
    """Each `](../<doc>.md#anchor)` or `](../<doc>.md)` in source, <doc> one of the top-level docs (j488: WHY, UPDATING
    and PRIVACY hold sections moved out of README): the file exists; an anchor names a heading."""
    problems = []
    for target, anchor in re.findall(r'\]\(\.\./((?:README|INSTALL|WHY|UPDATING|PRIVACY)\.md)(?:#([^)]*))?\)', source):
        path = root / target
        if not path.is_file():
            problems.append(f'{target}: no such file')
            continue
        headings = re.findall(r'^#{1,6}\s+(.+?)\s*$', path.read_text(encoding='utf-8'), re.M)
        if anchor and anchor not in {github_slug(heading) for heading in headings}:
            problems.append(f'{target}#{anchor}: no heading with that anchor')
    return problems


def test_doc_link_checker_reports_each_kind(tmp_path):
    write(tmp_path / 'README.md', '# Sinter\n\n## Is it worth installing?\n')
    assert github_slug('Is it worth installing?') == 'is-it-worth-installing'
    assert github_slug('Updates are proven on one machine first') == 'updates-are-proven-on-one-machine-first'
    write(tmp_path / 'WHY.md', '# Is it worth installing?\n\n## Limits\n')
    planted = ('[a](../README.md#is-it-worth-installing) [b](../README.md#no-such) [c](../INSTALL.md) '
               '[d](../README.md) [e](../WHY.md#limits) [f](../WHY.md#no-such) [g](../UPDATING.md#updates) '
               '[h](../PRIVACY.md)')
    assert doc_link_problems(planted, tmp_path) == ['README.md#no-such: no heading with that anchor',
                                                    'INSTALL.md: no such file',
                                                    'WHY.md#no-such: no heading with that anchor',
                                                    'UPDATING.md: no such file', 'PRIVACY.md: no such file']


def test_source_links_to_readme_and_install_resolve():
    source = REAL_SOURCE.read_text(encoding='utf-8')
    for target in ('](../README.md#', '](../INSTALL.md', '](../WHY.md#', '](../UPDATING.md#'):
        assert target in source, target  # j488: the case for installing and the update rule moved out of README
    assert doc_link_problems(source, ROOT) == []


# Owner (d182): people read the guide in a few minutes; README holds the depth behind links.
# Visible words, tags stripped.
MAX_SECTION_WORDS = 400  # largest real section: skills, 348 on 2026-12-11; room for a few new skills before a trim
MAX_PAGE_WORDS = 2000


def visible_words(fragment: str) -> int:
    text = re.sub(r'<(script|style)\b.*?</\1>', ' ', fragment, flags=re.S)
    text = re.sub(r'<!--.*?-->', ' ', text, flags=re.S)
    return len(html.unescape(re.sub(r'<[^>]+>', ' ', text)).split())


def test_page_short_enough_to_read_in_minutes():
    page = REAL_PAGE.read_text(encoding='utf-8')
    sections = re.findall(r'<section id="([^"]+)">\n(.*?)\n</section>', page, re.S)
    assert sections
    long = {name: words for name, body in sections if (words := visible_words(body)) > MAX_SECTION_WORDS}
    assert long == {}
    body = re.search(r'<body[^>]*>(.*)</body>', page, re.S).group(1)
    assert visible_words(body) <= MAX_PAGE_WORDS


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
            elif span.startswith('/') and span[1:] in skill_names:
                continue  # a skill's slash command
            elif span not in skill_names and span not in index_entries and not (ROOT / span).exists():
                problems.append(f'line {number}: code span names nothing real: {span}')
    return problems


def test_hand_prose_rules():
    lines = hand_prose()
    assert sum(1 for _, line in lines if line.strip()) > len(real_sections())  # prose present, not an emptied file
    checked = {line for _, line in lines}
    for name, text in [*real_hand_lines('skills').items(), *real_hand_lines('types').items()]:
        assert f'`{name}`: {text}' in checked, name  # hand list lines are hand prose too
    assert prose_problems(lines) == []


def test_hand_prose_checker_reports_each_kind():
    planted = [(1, 'the 5 core sessions'), (2, 'about twelve skills'), (3, 'run `sessions.py nosuch`'),
               (4, 'see `no-such-skill`'), (5, 'run `python sinter.py guide`, the `testing` skill, `README.md`'),
               (6, 'run `/no-such-skill`'), (7, 'run `/sessions`')]
    assert [problem.split(':')[0] for problem in prose_problems(planted)] == ['line 1', 'line 2', 'line 3', 'line 4',
                                                                              'line 6']


def test_hand_prose_checker_catches_numbers_and_unknown_names():
    assert NUMBER_WORDS.search('the five core sessions') and not NUMBER_WORDS.search('one session, often')
    assert SCRIPT_COMMAND.match('python sinter.py guide').groups() == ('sinter', 'guide')
    assert 'guide' in sinter_commands() and 'nosuch' not in sinter_commands()
    assert {'go', 'raise', 'land'} <= sessions_commands() and 'nosuch' not in sessions_commands()


def test_readme_points_at_the_guide():
    readme = (ROOT / 'README.md').read_text(encoding='utf-8')
    intro = guide_sources.readme_intro(ROOT).body
    assert 'guide/index.html' not in intro and 'sinter.py guide' in readme and 'guide/index.html' in readme


def test_an_image_a_list_entry_hits_inside_its_base64_is_refused(folder, monkeypatch):
    import base64
    data = (folder / 'guide/images/sinter-board.png').read_bytes()
    token = base64.b64encode(data).decode('ascii')[200:208]
    monkeypatch.setattr(guide_images, 'NAME_HITS', lambda root: lambda text: text.count(token))
    with pytest.raises(Refusal, match='sinter-board.png'):
        guide.generate(folder)


def test_the_image_name_check_is_publishs_matcher_over_its_lists(folder, monkeypatch, tmp_path):
    from sinterlib import publish_checks
    scanner = publish_checks._scanner()
    lists = tmp_path / 'lists'
    lists.mkdir()
    (lists / scanner.USER_LIST).write_text('Zebrafinch\n', encoding='utf-8')
    monkeypatch.setattr(scanner, 'LISTS_DIR_OF', lambda env: lists)
    hits = guide_images._list_hits(folder)
    assert hits('a+zebrafinch/b') == 1  # base64's `+` and `/` are word edges: a chance hit
    assert hits('Azebrafinchb') == 0
