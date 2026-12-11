"""The guide page (spec docs/2026-12-11-j454-guide-page-design.md): hand prose `guide/source.md` + generated blocks ->
one self-contained `guide/index.html` (scroll mode, slide mode); `sinter.py guide` writes, checks or opens it.

source.md: `# ` title (first heading), `## ` hand sections (id = slug of the text), `<!-- generated: NAME -->` a block of
BLOCKS, `<!-- slide -->` a new slide; anything else is Markdown for guide_markdown.render. A Refusal writes nothing."""
import html
import os
import re
import webbrowser
from pathlib import Path
from typing import Callable, Mapping

from . import guide_page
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
HEADING_LINE = re.compile(r'<h[34][ >]')
HEADING_TEXT = re.compile(r'^<h[34][^>]*>(.*)</h[34]>$', re.M)
CONSOLE_BROWSERS = ('lynx', 'w3m', 'links', 'elinks', 'www-browser')
RESERVED_IDS = ('slides',)  # page.js: `#slides` = slide mode

# Items per slide in slide mode (list blocks: one item = one `<li>`; types: one item = one area). Scroll mode unchanged.
SLIDE_ITEMS: dict[str, int] = {'roles': 12, 'skills': 4, 'statuses': 8, 'types': 3}
# Body rows per slide for a README table: a longer table shows whole in scroll mode, split (header repeated) in slides.
TABLE_ROWS = 3
# Continued slides of these blocks name what they list after the section title ("What day one gives you: skills").
BLOCK_TITLES: dict[str, str] = {'skills': 'skills'}


def _readme_html(section: sources.Section) -> str:
    """A whole README section, its own heading kept: `##` -> h3, `###` -> h4; ids prefixed `readme-`."""
    body = sources.cross_references(section.body, README, section.first_line)
    level = section.level + 1
    title = inline(section.heading, README, '../', section.first_line - 1)
    heading = f'<h{level} id="readme-{slug(section.heading)}">{title}</h{level}>'
    return heading + '\n' + render(body, README, link_prefix='../', first_line=section.first_line,
                                   id_prefix='readme-', heading_offset=1)


def _readme_block(*headings: str) -> Callable[[Path], tuple[str, str]]:
    def collect(sinter: Path) -> tuple[str, str]:
        label = README + ', ' + ', '.join(f'"{heading}"' for heading in headings)
        return label, '\n'.join(_readme_html(sources.readme_section(sinter, heading)) for heading in headings)
    return collect


def _intro(sinter: Path) -> tuple[str, str]:
    intro = sources.readme_intro(sinter)
    body = sources.cross_references(intro.body, README, intro.first_line)
    return f'{README}, first paragraph under "# Sinter"', render(body, README, '../', intro.first_line)


def _roles(sinter: Path) -> tuple[str, str]:
    items = [f'<li>{html.escape(role)}</li>' for role in sources.core_roles(sinter)]
    return f'{sources.ROLES_FILE.as_posix()}, CORE_ROLE_NAMES', '\n'.join(['<ul class="inline">', *items, '</ul>'])


def _skills(sinter: Path) -> tuple[str, str]:
    items = []
    for skill in sources.skills(sinter):
        note = f' <span class="note">not on: {html.escape(", ".join(skill.missing_on))}</span>' if skill.missing_on else ''
        description = html.escape(' '.join(skill.description.split()))
        items.append(f'<li><code>{html.escape(skill.name)}</code>: {description}{note}</li>')
    return 'machines/*.json skills, skills/<name>/skill/SKILL.md descriptions', '\n'.join(['<ul>', *items, '</ul>'])


def _types(sinter: Path) -> tuple[str, str]:
    lines = []
    for area in sources.stack_areas(sinter):
        if not area.stacks:
            continue  # pieces only: nothing to list, and an empty heading says nothing
        counts = [f'{len(area.stacks)} stack{"" if len(area.stacks) == 1 else "s"}']
        if area.pieces:
            counts.append(f'{area.pieces} piece{"" if area.pieces == 1 else "s"}')
        name = area.name[:1].upper() + area.name[1:]  # sentence case; INDEX keeps its ids
        lines.append(f'<h3>{html.escape(name)} <span class="count">{", ".join(counts)}</span></h3>')
        lines.append('<ul>')
        lines.extend(f'<li><code>{html.escape(stack.name)}</code>, {html.escape(stack.status)}: '
                     f'{html.escape(stack.line)}</li>' for stack in area.stacks)
        lines.append('</ul>')
    return (sources.STACKS_DIR / 'INDEX.md').as_posix(), '\n'.join(lines)


def _statuses(sinter: Path) -> tuple[str, str]:
    items = [f'<li><code>{html.escape(status)}</code>: {html.escape(meaning)}</li>'
             for status, meaning in sources.statuses(sinter)]
    return f'{(sources.STACKS_DIR / "SKILL.md").as_posix()}, Statuses', '\n'.join(['<ul>', *items, '</ul>'])


# Block name -> (source label, HTML). README blocks keep every paragraph, list, table and subsection of their section.
BLOCKS: dict[str, Callable[[Path], tuple[str, str]]] = {
    'intro': _intro,
    'worth': _readme_block('Is it worth installing?'),
    'gives': _readme_block('What it gives you'),
    'contents': _readme_block('What is in it'),
    'runs': _readme_block('Where it runs'),
    'install': _readme_block('Install'),
    'using': _readme_block('Using it'),
    'roles': _roles,
    'skills': _skills,
    'types': _types,
    'statuses': _statuses,
    'daily': _readme_block('Every day', 'Updates are proven on one machine first', 'Removing Sinter'),
}


def _chunks(items: list, size: int) -> list:
    return [items[start:start + size] for start in range(0, len(items), size)] or [[]]


def _table_parts(lines: list[str]) -> list[str]:
    """One README part, its tables over TABLE_ROWS rows split: the whole table for scroll mode (`scroll-only`), then
    TABLE_ROWS-row pieces with the header repeated for slides (`slide-only`), each piece after the first a new part."""
    parts: list[list[str]] = [[]]
    index = 0
    while index < len(lines):
        if lines[index] != '<table>':
            parts[-1].append(lines[index])
            index += 1
            continue
        end = lines.index('</table>', index)
        header, rows = lines[index + 1], lines[index + 2:end]
        if len(rows) <= TABLE_ROWS:
            parts[-1].extend(lines[index:end + 1])
        else:
            parts[-1].extend(['<table class="scroll-only">', header, *rows, '</table>'])
            for number, chunk in enumerate(_chunks(rows, TABLE_ROWS)):
                if number:
                    parts.append([])
                parts[-1].extend(['<table class="slide-only">', header, *chunk, '</table>'])
        index = end + 1
    return ['\n'.join(part) for part in parts]


def _slide_parts(name: str, body: str) -> list[str]:
    """A block's HTML cut into slide parts: list blocks by SLIDE_ITEMS; README blocks at a heading once the part holds
    one (a lead paragraph rides with the first subsection), long tables by TABLE_ROWS."""
    lines = body.split('\n')
    if name in SLIDE_ITEMS:
        size = SLIDE_ITEMS[name]
        if lines[0].startswith('<ul') and lines[-1] == '</ul>':
            return ['\n'.join([lines[0], *chunk, lines[-1]]) for chunk in _chunks(lines[1:-1], size)]
        groups: list[list[str]] = []
        for line in lines:
            if line.startswith('<h3') or not groups:
                groups.append([])
            groups[-1].append(line)
        return ['\n'.join(line for group in chunk for line in group) for chunk in _chunks(groups, size)]
    parts: list[list[str]] = [[]]
    for line in lines:
        if HEADING_LINE.match(line) and any(HEADING_LINE.match(earlier) for earlier in parts[-1]):
            parts.append([])
        parts[-1].append(line)
    return [piece for part in parts for piece in _table_parts(part)]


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

    def add_block(self, name: str, sinter: Path) -> None:
        self.flush()
        label, body = BLOCKS[name](sinter)
        # README heading = this section's heading (same slug, or GUIDE_SECTIONS maps it here): said once.
        same = {self.anchor} | {slug(readme) for readme, target in sources.GUIDE_SECTIONS.items()
                                if target and slug(target) == self.anchor}
        if any(body.startswith(f'<h3 id="readme-{anchor}">') for anchor in sorted(same)):
            body = body.split('\n', 1)[1] if '\n' in body else ''
        attribute = html.escape(label, quote=True)
        subsection = ''  # last heading text seen: a part that opens without one continues it ("...: What code enforces")
        for index, part in enumerate(_slide_parts(name, body)):
            if index:
                opens_with_heading = HEADING_LINE.match(part) is not None
                self.new_slide(BLOCK_TITLES.get(name, '') if opens_with_heading or not subsection else subsection)
                self.slides[-1].append(f'<div class="block continued" data-source="{attribute}">')
            else:
                self.slides[-1].append(f'<!-- generated: {name}, source: {label} -->')
                self.slides[-1].append(f'<div class="block" data-source="{attribute}">')
            self.slides[-1].extend([part, '</div>'])
            headings = HEADING_TEXT.findall(part)
            if headings:
                subsection = html.unescape(re.sub(r'<[^>]+>', '', headings[-1]))

    def html(self) -> str:
        self.flush()
        slides = ['<div class="slide">\n' + '\n'.join(slide) + '\n</div>' for slide in self.slides]
        return f'<section id="{self.anchor}">\n' + '\n'.join(slides) + '\n</section>'


def _parse(sinter: Path) -> tuple[str, list[_Section]]:
    text = sources.read_text(sinter / SOURCE, f'Restore {SOURCE}: the guide page is built from it.')
    title, sections = None, []
    for number, line in enumerate(text.split('\n'), 1):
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
            sections[-1].add_block(name, sinter)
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
                      f'(section ids = heading slugs) and README blocks (ids start "readme-"); an in-page link comes '
                      f'from a hand link [text](#id) in {SOURCE} or a README cross-reference (GUIDE_SECTIONS in '
                      f'sinterlib/guide_sources.py). Fix that source.')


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
