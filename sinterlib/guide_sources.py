"""Source collectors of the guide page (spec docs/2026-12-11-j454-guide-page-design.md, "Sources"): read README
sections, machine skill lists, SKILL.md descriptions, the stacks INDEX, core roles and design tokens into plain data.
Every read normalises CRLF to LF; a missing or unreadable source -> Refusal naming file + heading/line. Order is
source order or sorted, never set iteration. Rendering lives in guide_markdown / the page builder."""
import ast
import json
import re
from dataclasses import dataclass
from pathlib import Path

from . import chat_pack
from .config import Refusal
from .guide_markdown import slug

README = 'README.md'
ROLES_FILE = Path('skills/sessions/skill/sessions_base.py')
STACKS_DIR = Path('skills/stacks/skill')
TOKENS_FILE = Path('mods/design-system/sinter/build/tokens.css')

# README heading -> guide section heading (id = slug(text)); None = not in the guide, cited as README.md, "<heading>".
# Task 4's guide/source.md `##` headings equal these texts.
GUIDE_SECTIONS: dict[str, str | None] = {
    'Where it runs': 'Where it runs',
    'Install': 'Installing',
    'For an AI agent asked to install Sinter': None,
}

HEADING = re.compile(r'(#{1,6})\s+(\S.*?)\s*$')
CODE_SPAN = re.compile(r'`[^`]*`')  # may wrap, as the renderer's spans do
# At most one line break in the quoted heading and one before the direction: never across a blank line.
CROSS_REFERENCE = re.compile(r'"(?P<heading>[^"\n]+(?:\n[^"\n]+)?)"(?:[ \t]+|[ \t]*\n[ \t]*)(?P<direction>above|below)\b')
REFERENCE_OR_CODE = re.compile(f'{CODE_SPAN.pattern}|{CROSS_REFERENCE.pattern}')
LINE_LEAD = re.compile(r'[ \t]*(?:(?:[-*+]|\d+\.|#{1,6})[ \t]+)?')  # indent and block marker: never a break point
SPACES = re.compile(r'[ \t]+')
INDEX_LINE = re.compile(r'- \[([^\]]+)\]\(([^)]+)\) (stack|piece), ([a-z-]+): (\S.*)$')
STATUS_LINE = re.compile(r'- `([a-z-]+)`: (\S.*)$')
FONT_FACE = re.compile(r'@font-face\s*\{[^}]*\}\s*')


def read_text(path: Path, hint: str = 'Restore the file.') -> str:
    try:
        return path.read_bytes().decode('utf-8-sig').replace('\r\n', '\n')
    except (OSError, UnicodeDecodeError) as error:
        raise Refusal(f'Cannot read {path.name} ({path}): {error}. {hint}') from error


@dataclass(frozen=True)
class Section:
    heading: str
    level: int
    body: str
    first_line: int  # README line of the body's first line


def _headings(lines: list[str]) -> list[tuple[int, int, str]]:
    """(line index, level, text) of every heading outside a fenced block."""
    found, fenced = [], False
    for index, line in enumerate(lines):
        if line.startswith(('```', '~~~')):
            fenced = not fenced
        elif not fenced and (match := HEADING.match(line)):
            found.append((index, len(match.group(1)), match.group(2)))
    return found


def _trimmed(lines: list[str], start: int, end: int) -> tuple[str, int]:
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    return '\n'.join(lines[start:end]), start + 1


def readme_section(sinter: Path, heading: str) -> Section:
    """The `##`/`###` README section with exactly this heading: body to the next heading of the same or higher level."""
    lines = read_text(sinter / README).split('\n')
    found = _headings(lines)
    for position, (index, level, text) in enumerate(found):
        if level in (2, 3) and text == heading:
            end = next((later for later, lower, _ in found[position + 1:] if lower <= level), len(lines))
            body, first_line = _trimmed(lines, index + 1, end)
            return Section(heading, level, body, first_line)
    raise Refusal(f'{README} has no "## {heading}" or "### {heading}" heading. The guide pulls that section: '
                  f'restore the heading or update the section list in sinterlib/guide_sources.py.')


def readme_intro(sinter: Path) -> Section:
    """First paragraph under `# Sinter`, to the first blank line."""
    lines = read_text(sinter / README).split('\n')
    for index, level, text in _headings(lines):
        if level == 1 and text == 'Sinter':
            start = index + 1
            while start < len(lines) and not lines[start].strip():
                start += 1
            end = start
            while end < len(lines) and lines[end].strip():
                end += 1
            if end == start:
                break
            return Section(text, 1, '\n'.join(lines[start:end]), start + 1)
    raise Refusal(f'{README} has no "# Sinter" heading followed by a paragraph. Restore the intro paragraph.')


def cross_references(text: str, source: str, first_line: int) -> str:
    """Each `"<heading>" (above|below)` outside code spans -> in-page link or a plain README citation. A wrapped
    reference keeps its line breaks (later Refusal line numbers hold): each moves into a space before it on its line,
    else one goes after it; no place left -> Refusal."""
    done, position = '', 0
    for match in REFERENCE_OR_CODE.finditer(text):
        if match.group(0).startswith('`'):
            continue
        heading = ' '.join(match.group('heading').split())
        line = first_line + text.count('\n', 0, match.start())
        if heading not in GUIDE_SECTIONS:
            raise Refusal(f'{source} line {line}: cross-reference "{heading}" {match.group("direction")} names a README '
                          f'heading the guide cannot place. Add it to GUIDE_SECTIONS in sinterlib/guide_sources.py.')
        target = GUIDE_SECTIONS[heading]
        replacement = f'{README}, "{heading}"' if target is None else f'[{target}](#{slug(target)})'
        done += text[position:match.start()]
        position = match.end()
        breaks = match.group(0).count('\n')
        if breaks:
            indent = re.search(r'\n([ \t]*)[^\n]*$', match.group(0)).group(1)
            start = done.rfind('\n') + 1
            current = done[start:]
            lead = LINE_LEAD.match(current).end()
            places = [space for space in SPACES.finditer(current) if space.start() >= lead][-breaks:]
            for space in reversed(places):
                current = current[:space.start()] + '\n' + indent + current[space.end():]
            done = done[:start] + current
            rest = text[position:].split('\n', 1)[0]
            if breaks - len(places) == 1 and rest.strip():
                replacement += '\n' + indent
            elif breaks > len(places):
                raise Refusal(f'{source} line {line}: cross-reference "{heading}" {match.group("direction")} is '
                              f'wrapped where its line breaks have no place in the guide text. Rejoin it onto one line.')
        done += replacement
    return done + text[position:]


def core_roles(sinter: Path) -> list[str]:
    """Names in `CORE_ROLE_NAMES = frozenset({...})`, read by AST: the module is never imported."""
    path = sinter / ROLES_FILE
    try:
        tree = ast.parse(read_text(path), filename=str(path))
    except (SyntaxError, ValueError) as error:
        raise Refusal(f'{ROLES_FILE} line {getattr(error, "lineno", None) or 1}: cannot parse it ({error}). '
                      f'The guide reads the core roles from it: fix the file.') from error
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == 'CORE_ROLE_NAMES'
                                                for target in node.targets):
            call = node.value
            if (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == 'frozenset'
                    and len(call.args) == 1 and isinstance(call.args[0], ast.Set)):
                try:
                    return sorted(ast.literal_eval(call.args[0]))
                except (ValueError, TypeError):  # a non-literal, or names of mixed types
                    break
            break
    raise Refusal(f'{ROLES_FILE} has no `CORE_ROLE_NAMES = frozenset({{...}})` of string literals. '
                  f'The guide reads the core roles from it: restore that shape or update sinterlib/guide_sources.py.')


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    missing_on: tuple[str, ...]


def skills(sinter: Path) -> list[Skill]:
    """Union of `skills` over the machine lists, by name; `missing_on` = machine names lacking the skill."""
    lists = {}
    for path in sorted((sinter / 'machines').glob('*.json')):
        try:
            names = json.loads(read_text(path))['skills']
        except (ValueError, KeyError, TypeError) as error:
            raise Refusal(f'{path.name} has no readable "skills" list ({error!r}). Fix the machine file.') from error
        if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
            raise Refusal(f'{path.name}: "skills" must be a list of names. Fix the machine file.')
        lists[path.stem] = set(names)
    if not lists:
        raise Refusal(f'{sinter / "machines"} has no *.json machine list. The guide lists the skills they install: '
                      f'restore the machines/ folder.')
    found = []
    for name in sorted(set().union(*lists.values())):
        path = sinter / 'skills' / name / 'skill' / 'SKILL.md'
        hint = f'Add skills/{name}/skill/SKILL.md or drop "{name}" from the machine lists.'
        front = chat_pack.frontmatter(read_text(path, hint), strict=False)
        if not front or not front.get('description'):
            raise Refusal(f'skills/{name}/skill/SKILL.md has no readable flat frontmatter with a description. '
                          f'The guide shows that description: fix the file.')
        missing = tuple(sorted(machine for machine, listed in lists.items() if name not in listed))
        found.append(Skill(name, front['description'], missing))
    return found


@dataclass(frozen=True)
class Stack:
    name: str
    status: str
    line: str


@dataclass(frozen=True)
class Area:
    name: str
    stacks: tuple[Stack, ...]
    pieces: int


def stack_areas(sinter: Path) -> list[Area]:
    """INDEX `## ` areas in file order: their `stack` entries and the count of `piece` entries."""
    path = sinter / STACKS_DIR / 'INDEX.md'
    areas: list[tuple[str, list[Stack], int]] = []
    for number, line in enumerate(read_text(path).split('\n'), 1):
        if line.startswith('## '):
            areas.append((line[3:].strip(), [], 0))
        elif re.match(r'[-*+][ \t]*\[', line):  # any entry-like line: a malformed one is refused, never dropped
            match = INDEX_LINE.match(line)
            if not match or not areas:
                raise Refusal(f'{path.name} line {number}: cannot read "{line[:80]}" as `- [name](path) stack|piece, '
                              f'status: text` under a `## area` heading. Fix the INDEX line.')
            name, stacks, pieces = areas[-1]
            if match.group(3) == 'stack':
                stacks.append(Stack(match.group(1), match.group(4), match.group(5)))
            else:
                areas[-1] = (name, stacks, pieces + 1)
    return [Area(name, tuple(stacks), pieces) for name, stacks, pieces in areas]


def statuses(sinter: Path) -> list[tuple[str, str]]:
    """(status, meaning) from the bullets under "Statuses" in the stacks SKILL.md."""
    path = sinter / STACKS_DIR / 'SKILL.md'
    lines = read_text(path).split('\n')
    start = next((index for index, line in enumerate(lines) if line.startswith('Statuses')), None)
    found = []
    for line in lines[start + 1:] if start is not None else []:
        match = STATUS_LINE.match(line)
        if not match:
            break
        found.append((match.group(1), match.group(2)))
    if not found:
        raise Refusal(f'{path.name} has no "Statuses" line followed by `- `status`: meaning` bullets. '
                      f'The guide shows that legend: restore it.')
    return found


def tokens_css(sinter: Path) -> str:
    """The design tokens without `@font-face` blocks (their font files do not ship in the page)."""
    return FONT_FACE.sub('', read_text(sinter / TOKENS_FILE)).lstrip('\n')
