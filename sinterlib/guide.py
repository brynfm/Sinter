"""The guide page (spec docs/2026-12-11-j454-guide-page-design.md): hand prose `guide/source.md` + generated blocks ->
one self-contained `guide/index.html` (scroll mode, slide mode); `sinter.py guide` writes, checks or opens it.

source.md: `# ` title (first heading), `## ` hand sections (id = slug of the text), `<!-- generated: NAME -->` a block of
BLOCKS, `<!-- slide -->` a new slide; anything else is Markdown for guide_markdown.render. A HAND_LISTS marker is
followed on the next line by its hand list, "- `name`: line" per skill or stack (d182: people-facing lines, checked
against the source names); the parser takes it, never renders it as prose. A Refusal writes nothing."""
import html
import os
import re
import webbrowser
from pathlib import Path
from typing import Callable, Mapping

from . import guide_images, guide_page
from . import guide_sources as sources
from .config import Refusal
from .guide_markdown import inline, render, slug

SOURCE = 'guide/source.md'
PAGE = Path('guide') / 'index.html'
ASSETS = Path('sinterlib') / 'guide_assets'
README = sources.README
WRITE_COMMAND = 'python sinter.py guide --write'
GENERATED = re.compile(r'<!--\s*generated:\s*(\S+?)\s*-->')
SLIDE = re.compile(r'<!--\s*slide\s*-->')
HAND_ITEM = re.compile(r'- `([^`]+)`: (\S.*)')
CONSOLE_BROWSERS = ('lynx', 'w3m', 'links', 'elinks', 'www-browser')
RESERVED_IDS = ('slides',)  # page.js: `#slides` = slide mode

# Items per slide in slide mode (list blocks: one item = one `<li>`; types: one item = one area). Scroll mode unchanged.
# One section ~ one slide; types split at an area (all areas on one slide overflow the 960x540 frame; guide-browser
# checks overflow).
SLIDE_ITEMS: dict[str, int] = {'roles': 12, 'skills': 10, 'statuses': 8, 'types': 4}


def _intro(sinter: Path) -> tuple[str, str]:
    intro = sources.readme_intro(sinter)
    body = sources.cross_references(intro.body, README, intro.first_line)
    return f'{README}, first paragraph under "# Sinter"', render(body, README, '../', intro.first_line)


def _roles(sinter: Path) -> tuple[str, str]:
    items = [f'<li>{html.escape(role)}</li>' for role in sources.core_roles(sinter)]
    return f'{sources.ROLES_FILE.as_posix()}, CORE_ROLE_NAMES', '\n'.join(['<ul class="inline">', *items, '</ul>'])


HandList = list[tuple[int, str]]  # (source.md line number, line) of a block's hand list; empty for other blocks
# machines/*.json id -> the name a person knows it by (the skills note: "not on Claude Code on the web or Linux").
MACHINE_NAMES: dict[str, str] = {
    'cloud': 'Claude Code on the web',
    'linux': 'Linux',
    'linux-sandbox': 'sandboxed Linux',
    'macos': 'macOS',
    'windows': 'Windows',
}


def machines_phrase(ids: list[str]) -> str:
    """Machine ids -> "A", "A or B", "A, B or C" in MACHINE_NAMES words."""
    names = [MACHINE_NAMES[machine] for machine in ids]
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' or ' + names[-1]


def _hand_lines(block: str, marker: int, items: HandList, names: list[str], kind: str, where: str) -> dict[str, str]:
    """name -> rendered hand line; every source name has exactly one line, every line a source name. `kind` = one item
    ("skill"), `where` = its source as "<kind>s in <file>"."""
    found: dict[str, str] = {}
    for number, line in items:
        match = HAND_ITEM.fullmatch(line.rstrip())
        if not match:
            raise Refusal(f'{SOURCE} line {number}: "{line.strip()[:80]}" is not "- `name`: line" in the {block} list. '
                          f'Write each {kind} on one line in that shape; a blank line ends the list.')
        name, text = match.groups()
        if name in found:
            raise Refusal(f'{SOURCE} line {number}: a second line for `{name}` in the {block} list. Remove one.')
        if name not in names:
            raise Refusal(f'{SOURCE} line {number}: `{name}` is not one of the {where}: remove its line from {SOURCE}.')
        found[name] = inline(text, SOURCE, '', number)
    for name in names:
        if name not in found:
            raise Refusal(f'{SOURCE} line {marker}: no line for `{name}`: add a line for `{name}` under '
                          f'<!-- generated: {block} --> in {SOURCE}.')
    return found


def _skills(sinter: Path, marker: int, items: HandList) -> tuple[str, str]:
    unnamed = [machine for machine in sources.machine_ids(sinter) if machine not in MACHINE_NAMES]
    if unnamed:
        raise Refusal(f'machines/{unnamed[0]}.json: the machine id "{unnamed[0]}" has no name for people in '
                      f'MACHINE_NAMES in sinterlib/guide.py. Add one there.')
    found = sources.skills(sinter)
    lines = _hand_lines('skills', marker, items, [skill.name for skill in found], 'skill', 'skills in machines/*.json')
    rows = []
    for skill in found:
        note = f' <span class="note">not on {html.escape(machines_phrase(list(skill.missing_on)))}</span>' \
            if skill.missing_on else ''
        rows.append(f'<li><code>{html.escape(skill.name)}</code>: {lines[skill.name]}{note}</li>')
    return f'machines/*.json skills, {SOURCE} lines', '\n'.join(['<ul>', *rows, '</ul>'])


def _types(sinter: Path, marker: int, items: HandList) -> tuple[str, str]:
    areas = sources.stack_areas(sinter)
    lines = _hand_lines('types', marker, items, [stack.name for area in areas for stack in area.stacks], 'stack',
                        f'stacks in {(sources.STACKS_DIR / "INDEX.md").as_posix()}')
    rows = []
    for area in areas:
        if not area.stacks:
            continue  # pieces only: nothing to list, and an empty heading says nothing
        name = area.name[:1].upper() + area.name[1:]  # sentence case; INDEX keeps its ids
        rows.extend([f'<h3>{html.escape(name)}</h3>', '<ul>'])
        rows.extend(f'<li><code>{html.escape(stack.name)}</code> '
                    f'<span class="note">{html.escape(stack.status)}</span>: {lines[stack.name]}</li>'
                    for stack in area.stacks)
        rows.append('</ul>')
    return f'{(sources.STACKS_DIR / "INDEX.md").as_posix()}, {SOURCE} lines', '\n'.join(rows)


def _statuses(sinter: Path) -> tuple[str, str]:
    items = [f'<li><code>{html.escape(status)}</code>: {html.escape(meaning)}</li>'
             for status, meaning in sources.statuses(sinter)]
    return f'{(sources.STACKS_DIR / "SKILL.md").as_posix()}, Statuses', '\n'.join(['<ul>', *items, '</ul>'])


def _sources_only(collect: Callable[[Path], tuple[str, str]]) -> Callable[[Path, int, HandList], tuple[str, str]]:
    return lambda sinter, marker, items: collect(sinter)


# Block name -> (source label, HTML), from the Sinter folder, the marker's line and its hand list.
BLOCKS: dict[str, Callable[[Path, int, HandList], tuple[str, str]]] = {
    'intro': _sources_only(_intro),
    'roles': _sources_only(_roles),
    'skills': _skills,
    'types': _types,
    'statuses': _sources_only(_statuses),
    'board': _sources_only(lambda root: guide_images.figure(root, 'board')),
    'workspace': _sources_only(lambda root: guide_images.figure(root, 'workspace')),
    'roadmap': _sources_only(lambda root: guide_images.figure(root, 'roadmap')),
}
HAND_LISTS = ('skills', 'types')


def _chunks(items: list, size: int) -> list:
    return [items[start:start + size] for start in range(0, len(items), size)] or [[]]


def _slide_parts(name: str, body: str) -> list[str]:
    """A block's HTML cut into slide parts by SLIDE_ITEMS (a list by `<li>`, types by area); other blocks whole."""
    if name not in SLIDE_ITEMS:
        return [body]
    lines = body.split('\n')
    size = SLIDE_ITEMS[name]
    if lines[0].startswith('<ul') and lines[-1] == '</ul>':
        return ['\n'.join([lines[0], *chunk, lines[-1]]) for chunk in _chunks(lines[1:-1], size)]
    groups: list[list[str]] = []
    for line in lines:
        if line.startswith('<h3') or not groups:
            groups.append([])
        groups[-1].append(line)
    return ['\n'.join(line for group in chunk for line in group) for chunk in _chunks(groups, size)]


class _Section:
    def __init__(self, heading: str, line: int):
        self.heading = heading
        self.anchor = slug(heading)
        if not self.anchor:
            raise Refusal(f'{SOURCE} line {line}: the section heading "{heading}" has no letters or digits '
                          f'(it would have an empty id). Reword it.')
        if self.anchor in RESERVED_IDS:
            raise Refusal(f'{SOURCE} line {line}: the section heading "{heading}" would take the id "{self.anchor}", '
                          f'which the page keeps for slide mode (#{self.anchor}). Reword it.')
        self.title = inline(heading, SOURCE, '', line)
        self.slides = [[f'<h2>{self.title}</h2>']]
        self.prose: list[tuple[int, str]] = []

    def new_slide(self, subject: str = '') -> None:
        self.flush()
        title = f'{self.title}: {html.escape(subject)}' if subject else self.title
        self.slides.append([f'<p class="slide-title">{title}</p>'])

    def flush(self) -> None:
        if any(text.strip() for _, text in self.prose):
            rendered = render('\n'.join(text for _, text in self.prose), SOURCE, first_line=self.prose[0][0],
                              heading_offset=0)
            self.slides[-1].append(rendered)
        self.prose = []

    def add_block(self, name: str, sinter: Path, marker: int, items: HandList) -> None:
        self.flush()
        label, body = BLOCKS[name](sinter, marker, items)
        attribute = html.escape(label, quote=True)
        for index, part in enumerate(_slide_parts(name, body)):
            if index:
                self.new_slide()  # continued slide: the section title again
                self.slides[-1].append(f'<div class="block continued" data-source="{attribute}">')
            else:
                self.slides[-1].append(f'<!-- generated: {name}, source: {label} -->')
                self.slides[-1].append(f'<div class="block" data-source="{attribute}">')
            self.slides[-1].extend([part, '</div>'])

    def html(self) -> str:
        self.flush()
        slides = ['<div class="slide">\n' + '\n'.join(slide) + '\n</div>' for slide in self.slides]
        return f'<section id="{self.anchor}">\n' + '\n'.join(slides) + '\n</section>'


def _parse(sinter: Path) -> tuple[str, list[_Section]]:
    text = sources.read_text(sinter / SOURCE, f'Restore {SOURCE}: the guide page is built from it.')
    title, sections = None, []
    lines = text.split('\n')
    index = 0
    while index < len(lines):
        line, number = lines[index], index + 1
        index += 1
        stripped = line.strip()
        if line.startswith('# '):
            if title is not None or sections:
                raise Refusal(f'{SOURCE} line {number}: a second "# " title; the page has one, on the first heading.')
            title = inline(line[2:].strip(), SOURCE, '', number)
            continue
        if line.startswith('## '):
            if title is None:
                raise Refusal(f'{SOURCE} line {number}: a section before the "# " title. Put the title first.')
            if sections:
                sections[-1].flush()
            sections.append(_Section(line[3:].strip(), number))
            continue
        if not sections:
            if stripped:
                raise Refusal(f'{SOURCE} line {number}: text before the first "## " section. Move it into a section.')
            continue
        generated, slide = GENERATED.fullmatch(stripped), SLIDE.fullmatch(stripped)
        if generated:
            name = generated.group(1)
            if name not in BLOCKS:
                raise Refusal(f'{SOURCE} line {number}: unknown generated block "{name}". Known: '
                              f'{", ".join(sorted(BLOCKS))}; fix the marker or add the block to sinterlib/guide.py.')
            items: HandList = []
            if name in HAND_LISTS:
                if index >= len(lines) or not lines[index].startswith('- '):
                    raise Refusal(f'{SOURCE} line {number}: <!-- generated: {name} --> needs its hand list on the next '
                                  f'line, one "- `name`: line" each, no blank line between. Add the list.')
                while index < len(lines) and lines[index].strip():  # to a blank line or the end
                    following = lines[index].strip()
                    if lines[index].startswith('#') or SLIDE.fullmatch(following) or GENERATED.fullmatch(following):
                        raise Refusal(f'{SOURCE} line {index + 1}: the {name} list runs into "{following}". A blank '
                                      f'line must end the list: add one before that line.')
                    items.append((index + 1, lines[index]))
                    index += 1
            sections[-1].add_block(name, sinter, number, items)
        elif slide:
            sections[-1].new_slide()
        else:
            sections[-1].prose.append((number, line))
    if title is None or not sections:
        raise Refusal(f'{SOURCE} needs a "# " title and at least one "## " section.')
    return title, sections


def _check_anchors(page: str) -> None:
    problems = guide_page.anchor_problems(page)
    if problems:
        raise Refusal(f'The guide page would be broken: {"; ".join(problems)}. Ids come from headings in {SOURCE} '
                      f'(section ids = heading slugs); an in-page link comes from a hand link [text](#id) in {SOURCE} '
                      f'or a cross-reference in the README intro (GUIDE_SECTIONS in sinterlib/guide_sources.py). '
                      f'Fix that source.')


def generate(sinter: Path) -> str:
    """The whole page text, LF, deterministic: same sources -> same bytes, from any folder."""
    title, sections = _parse(sinter)
    nav = [f'<li><a href="#{section.anchor}">{section.title}</a></li>' for section in sections]
    page = guide_page.assemble(
        title=title, nav='\n'.join(nav), main='\n'.join(section.html() for section in sections),
        tokens=sources.tokens_css(sinter).rstrip('\n'),
        css=sources.read_text(sinter / ASSETS / 'page.css').rstrip('\n'),
        script=sources.read_text(sinter / ASSETS / 'page.js').rstrip('\n'))
    _check_anchors(page)
    return page


def run(sinter: Path, mode: str) -> tuple[int, str]:
    """`write`: rewrite guide/index.html only when changed (whole text first, then a temp file + replace);
    `check`: exit 1 on drift, LF-normalised."""
    if mode not in ('write', 'check'):
        raise ValueError(mode)
    page = generate(sinter)
    path = sinter / PAGE
    try:
        current = path.read_bytes().decode('utf-8').replace('\r\n', '\n') if path.is_file() else None
    except UnicodeDecodeError:
        current = ''  # not UTF-8: drift, overwritten by --write
    if current == page:
        return 0, f'{PAGE.as_posix()} is current.'
    if mode == 'check':
        state = 'is missing' if current is None else 'is out of date'
        return 1, f'{PAGE.as_posix()} {state}: run {WRITE_COMMAND}.'
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    try:
        with open(temporary, 'w', encoding='utf-8', newline='\n') as handle:
            handle.write(page)
        os.replace(temporary, path)
    except OSError as error:
        raise Refusal(f'Cannot write {PAGE.as_posix()}: {error}. The page was not changed.') from error
    finally:
        temporary.unlink(missing_ok=True)  # gone after os.replace; a failed write leaves none
    return 0, f'{PAGE.as_posix()} written.'


def gui_likely(env: Mapping[str, str], platform: str) -> bool:
    """A browser window can open: Windows, macOS; elsewhere only with a display; never in a remote session."""
    if env.get('CLAUDE_CODE_REMOTE', '').lower() == 'true':
        return False
    if platform.startswith('win') or platform == 'darwin':
        return True
    return bool(env.get('DISPLAY') or env.get('WAYLAND_DISPLAY'))


def _default_opener(uri: str) -> None:
    """The system browser; a console browser (it would take over the terminal) is skipped."""
    browser = webbrowser.get()
    name = os.path.basename(getattr(browser, 'name', '') or '').lower()
    if name.endswith('.exe'):
        name = name[:-4]
    if name in CONSOLE_BROWSERS:
        return
    browser.open(uri)


def open_guide(sinter: Path, env: Mapping[str, str], platform: str, opener: Callable[[str], object] | None,
               say: Callable[[str], object] | None = None) -> tuple[int, str]:
    """The page's path; opened in a browser only when a GUI is likely. Writes nothing. With `say`, the path is said
    before the browser starts (a browser may hold the terminal) and the message is empty."""
    path = sinter / PAGE
    if not path.is_file():
        return 1, f'No guide page at {path}: run {WRITE_COMMAND}.'
    message = str(path)
    if say is not None:
        say(message)
        message = ''
    if gui_likely(env, platform):
        try:
            (opener or _default_opener)(path.absolute().as_uri())
        except webbrowser.Error:
            pass  # no browser found: the printed path is the answer
    return 0, message
