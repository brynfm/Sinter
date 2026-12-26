"""The agreement (.claude/rules/sessions.md): its parts, rendering, and its spaces.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable, Sequence
from pathlib import Path

from sessions_base import (
    AGREEMENT, AGREEMENT_MARK, COORDINATOR_PART, PROJECT_PART, Refusal, SPACE_LINE, SPACE_SUBLINE, SPACES_INTRO,
    SPACES_PART)


def _skill_file(name: str) -> str:
    """A text file installed beside this script. A skill folder copied in part is one line, never a traceback."""
    try:
        return (Path(__file__).resolve().parent / name).read_text(encoding='utf-8')
    except OSError as error:
        raise Refusal(f'The skill is missing {name} beside {Path(__file__).name} ({error}): install it again '
                      '(sinter.py install).') from error


AGENTS_PART = "<!-- below: Sinter's block in a project's AGENTS.md, for Codex -->"  # agreement.md: a rule file's text, then this line, then AGENTS.md's


def _template() -> str:
    return _skill_file('agreement.md').partition(AGENTS_PART)[0]


def agents_block() -> str:
    """Sinter's text for a project's AGENTS.md: committed there, so it holds no path of this machine and no name."""
    block = _skill_file('agreement.md').partition(AGENTS_PART)[2].strip()
    if not block:
        raise Refusal('The installed agreement.md has no text for AGENTS.md: install Sinter again.')
    return block


def _coordinator_template() -> str:
    return _skill_file('coordinator-rules.md')


def render_coordinator_part(user: str, script: str) -> str:
    """The agreement's `## With a coordinator` section, from the installed template."""
    return _coordinator_template().replace('<user>', user).replace('<script>', script).strip()


def _script_path(root: Path) -> str:
    """Where the installed script lives, as the agreement names it: forward slashes work in every shell."""
    return (root / 'skills' / 'sessions' / 'sessions.py').as_posix()


WORKSPACE = 'workspace'  # the one value a `Style:` line may hold (j223)
PER_PROJECT = 'per project'  # no `Style:` line: one board per project; boards set up before j223 unchanged
STYLE_PREFIX = 'Style:'
STYLE_FLAGS = {'workspace': WORKSPACE, 'per-project': PER_PROJECT}  # setup --style's values -> agreement_style's
WORKSPACE_NOTE = ('In a workspace: run git, testing.py, knowledge.py and backup.py from inside your repository '
                  '(go names it); cd there before an isolated agent too: its worktree is made in the repository your '
                  'shell is in.')  # j233 (design D6 post-fix): the line under `Style: workspace`
# Every note a board may hold under its Style line: refresh replaces any of them, never keeps two (j233)
KNOWN_NOTES = (WORKSPACE_NOTE,
               'In a workspace: run git, testing.py, knowledge.py and backup.py from inside your repository '
               '(go names it).')  # j225's


def render_agreement(template: str, user: str, script: str, project_part: str, coordinator_part: str = '',
                     spaces_part: str = '', style: str = '') -> str:
    """A project's agreement: a line naming whose it is, `Style: workspace` and WORKSPACE_NOTE for a workspace, the
    standard part, then `## With a coordinator`, `## Spaces` and `## This project`, when the project has them."""
    standard = template.replace('<user>', user).replace('<script>', script).strip()
    style_line = f'{STYLE_PREFIX} {WORKSPACE}\n{WORKSPACE_NOTE}\n' if style == WORKSPACE else ''
    text = f'<!-- /sessions agreement for: {user} -->\n{style_line}{standard}\n'
    for part in (coordinator_part, spaces_part):
        if part.strip():
            text += f'\n{part.strip()}\n'
    part = project_part.strip()
    if part:
        if not part.startswith(PROJECT_PART):
            part = f'{PROJECT_PART}\n\n{part}'
        text += f'\n{part}\n'
    return text


def _style_value(text: str) -> str | None:
    """The value of the `Style:` line directly after the agreement's first line, or None when it has none."""
    lines = text.split('\n', 2)
    if len(lines) < 2 or not AGREEMENT_MARK.fullmatch(lines[0].rstrip('\r')):
        return None
    second = lines[1].strip()
    return second[len(STYLE_PREFIX):].strip() if second.startswith(STYLE_PREFIX) else None


def agreement_style(text: str) -> str:
    """WORKSPACE when the agreement says so, else PER_PROJECT (an unknown value too: style_problem names it)."""
    return WORKSPACE if _style_value(text) == WORKSPACE else PER_PROJECT


def style_problem(text: str) -> str | None:
    """A `Style:` line whose value is not a known style, named; None when there is no such line."""
    value = _style_value(text)
    shown = f'{STYLE_PREFIX} {value}' if value else STYLE_PREFIX  # j223 review M4: an empty value, no trailing space
    return None if value in (None, WORKSPACE) else f'`{shown}` unknown; known: {WORKSPACE}'


def _without_style(text: str) -> str:
    """The text with its `Style:` line (directly after the first line) left out, and a KNOWN_NOTES line under it."""
    if _style_value(text) is None:
        return text
    first, _, rest = text.partition('\n')
    rest = rest.partition('\n')[2]
    note, _, after = rest.partition('\n')
    return first + '\n' + (after if note.rstrip('\r') in KNOWN_NOTES else rest)


def _agreement_user(text: str) -> str | None:
    match = AGREEMENT_MARK.search(text)
    return match.group(1) if match else None


def _project_at(text: str) -> int:
    return text.find('\n' + PROJECT_PART)


def _heading_at(text: str, heading: str) -> int:
    """Where a heading starts (the line break before it), or -1. Only the heading alone on its line counts:
    `## With a coordinator (draft)` is not `## With a coordinator`."""
    match = re.search('\n' + re.escape(heading) + r'[ \t]*(?=\n|\Z)', text)
    return match.start() if match else -1


def _part_starts(text: str) -> dict[str, int]:
    """Where each known section starts (the line break before its heading). Coordinator and spaces count only
    before `## This project`: the same words inside the project part are the project's own text."""
    project = _project_at(text)
    starts = {PROJECT_PART: project} if project >= 0 else {}
    for heading in (COORDINATOR_PART, SPACES_PART):
        at = _heading_at(text, heading)
        if at >= 0 and (project < 0 or at < project):
            starts[heading] = at
    return starts


def _part(text: str, heading: str) -> str:
    """A section, from its heading to the nearest known heading after it (spec review I1: a hand edit may put the
    sections out of order, and slicing to `## This project` alone read the coordinator section as empty)."""
    starts = _part_starts(text)
    at = starts.get(heading, -1)
    if at < 0:
        return ''
    after = [other for other in starts.values() if other > at]
    return text[at + 1:min(after) if after else len(text)].strip()


def _coordinator_at(text: str) -> int:
    """Where the coordinator section starts, or -1."""
    return _part_starts(text).get(COORDINATOR_PART, -1)


def _project_part(text: str) -> str:
    at = _project_at(text)
    return text[at + 1:] if at >= 0 else ''


def _coordinator_part(text: str) -> str:
    """The `## With a coordinator` section, or '' when the project has none."""
    return _part(text, COORDINATOR_PART)


def _spaces_part(text: str) -> str:
    """The `## Spaces` section, or '' when the project has none."""
    return _part(text, SPACES_PART)


def _standard_part(text: str) -> str:
    starts = _part_starts(text).values()
    return (text[:min(starts)] if starts else text).strip()


def _in_order(text: str) -> bool:
    """Whether the sections the agreement has stand in the order render_agreement writes them."""
    order = [COORDINATOR_PART, SPACES_PART, PROJECT_PART]
    starts = _part_starts(text)
    present = sorted(starts, key=starts.get)
    return present == [heading for heading in order if heading in starts]


def _assemble(text: str, spaces_part: str) -> str:
    """The agreement with its spaces part replaced and its other parts as they stand, in render_agreement's order.
    The standard part is kept, not re-rendered: only setup --refresh changes it."""
    out = _standard_part(text) + '\n'
    for part in (_coordinator_part(text), spaces_part.strip(), _project_part(text).strip()):
        if part:
            out += f'\n{part}\n'
    return out


DECLINED_PREFIX = 'Declined roles:'  # R11 (j387): one line in the project part, written by `decline`, read by `ready`
DECLINED_LINE = re.compile(r'^(?:- )?Declined roles:(?P<items>.*)$', re.MULTILINE)
DECLINED_ITEM = re.compile(r'\s*(?P<role>\w+)(?P<rest>[^(]*)(?:\((?P<date>[^)]*)\))?')  # `role (date)`; else first word


def declined_role(words: str) -> str:
    """A role as `decline` takes it and `declined_items` reads it: lower case, `project manager` -> pm (review 3b
    M2)."""
    role = ' '.join(words.split()).lower()
    return 'pm' if role == 'project manager' else role


def project_body(text: str) -> str:
    """The project part without its heading, stripped; '' when the agreement has none."""
    part = _project_part(text).strip()
    return part[len(PROJECT_PART):].strip() if part.startswith(PROJECT_PART) else part


def declined_items(text: str) -> list[tuple[str, str]]:
    """The project part's `Declined roles:` entries as (role, date), in written order; date '' when none."""
    found = DECLINED_LINE.search(_project_part(text))
    if found is None:
        return []
    items = []
    for chunk in found.group('items').split(','):
        match = DECLINED_ITEM.match(chunk)
        if match:
            named = declined_role(match.group('role') + match.group('rest'))
            role = named if named == 'pm' else match.group('role').lower()
            items.append((role, (match.group('date') or '').strip()))
    return items


def declined_line(items: list[tuple[str, str]]) -> str:
    return DECLINED_PREFIX + ' ' + ', '.join(f'{role} ({date})' if date else role for role, date in items)


def with_project_body(text: str, body: str) -> str:
    """The agreement with its project part's body replaced (none: the part goes); all above it kept verbatim."""
    at = _project_at(text)
    out = (text[:at] if at >= 0 else text).rstrip('\n') + '\n'
    body = re.sub(r'\n{3,}', '\n\n', body).strip()
    return out + (f'\n{PROJECT_PART}\n\n{body}\n' if body else '')


def with_declined(text: str, items: list[tuple[str, str]]) -> str:
    """The agreement with its `Declined roles:` line holding `items` (none: the line goes), in the project part,
    which is made when the agreement has none."""
    body = project_body(text)
    line = declined_line(items) if items else ''
    found = DECLINED_LINE.search(body)
    if found is not None:
        bullet = '- ' if found.group(0).startswith('- ') and line else ''  # a hand-written bullet stays one
        body = body[:found.start()] + bullet + line + body[found.end():]
    elif line:
        body = f'{body}\n\n{line}'
    return with_project_body(text, body)


STAGED_PLAN = """Role plan: staged-v1
- Coordinator: start first.
- Security: planned before sensitive work. Review risk at the first milestone.
- Backup: planned as soon as there is work worth protecting.
- Tests: planned at the first checkable result.
- PM: optional when scope warrants it.
- First milestone: review the roles without waking everyone."""


def _staged_body(body: str) -> bool:
    """Only the exact first paragraph. A second plan or project heading makes it ambiguous."""
    first, _, rest = body.partition('\n\n')
    return first.removesuffix('\n') == STAGED_PLAN and not re.search(
        r'^[ \t]*(?:Role plan:|## This project\b)', rest, re.MULTILINE | re.IGNORECASE)


def staged_roles(text: str) -> bool:
    part = _project_part(text)
    start = PROJECT_PART + '\n\n'
    return part.startswith(start) and _staged_body(part[len(start):])


def without_declined(body: str) -> str:
    """Only project content counts for first fill and for matching stack roles (`decline`)."""
    if _staged_body(body):
        body = body[len(STAGED_PLAN):]
    return DECLINED_LINE.sub('', body).strip()


def project_part_present(agreement_text: str) -> bool:
    """R9 resume and R10 first fill: a plan and declines alone are not the design."""
    body = project_body(agreement_text)
    if _staged_body(body) and not staged_roles(agreement_text):
        return True  # malformed marker or heading: don't replace it
    return bool(without_declined(body))


@dataclasses.dataclass(frozen=True)
class Space:
    """A named group of sessions (the agreement's `## Spaces`): grouping only, no ownership or permission."""
    name: str
    purpose: str
    sessions: tuple[str, ...] = ()
    folders: tuple[str, ...] = ()
    former: tuple[str, ...] = ()  # names of sessions merged into one of its sessions (j219): grep finds them


@dataclasses.dataclass(frozen=True)
class Spaces:
    spaces: tuple[Space, ...] = ()
    lost: tuple[str, ...] = ()  # lines a write would drop (spec review I2): every `space` write refuses while any
    doubled: tuple[str, ...] = ()  # session names in more than one space: the first space wins


def parse_spaces(part: str) -> Spaces:
    """The spaces in a `## Spaces` section, the lines a write would drop, and the names held twice."""
    intro = {line.strip() for line in SPACES_INTRO.splitlines()}
    found: list[dict] = []
    lost: list[str] = []
    current: dict | None = None
    for line in part.splitlines():
        text = line.rstrip()
        if not text.strip() or text.strip() == SPACES_PART or text.strip() in intro:
            continue
        head = SPACE_LINE.match(text)
        if head:
            name = head['name'].strip()
            if any(space['name'].casefold() == name.casefold() for space in found):
                lost.append(text.strip())
                current = None  # its lines go with it
            else:
                current = {'name': name, 'purpose': head['purpose'].strip(), 'sessions': (), 'folders': (),
                           'former': (), 'keys': set()}
                found.append(current)
            continue
        sub = SPACE_SUBLINE.match(text)
        if sub and current is not None and sub['key'].lower() not in current['keys']:
            # A repeated key is lost text (final review M1): keeping the last dropped the first's names on a write.
            current['keys'].add(sub['key'].lower())
            current[sub['key'].lower()] = tuple(item.strip() for item in sub['items'].split(';') if item.strip())
            continue
        lost.append(text.strip())
    spaces = tuple(Space(name=space['name'], purpose=space['purpose'], sessions=space['sessions'],
                         folders=space['folders'], former=space['former']) for space in found)
    seen: dict[str, int] = {}
    doubled: list[str] = []
    for space in spaces:
        for name in {member.casefold() for member in space.sessions}:
            seen[name] = seen.get(name, 0) + 1
            if seen[name] == 2:
                doubled.append(name)
    return Spaces(spaces, tuple(lost), tuple(doubled))


def render_spaces(spaces: Iterable[Space]) -> str:
    """A `## Spaces` section, or '' when there are none (the section goes)."""
    spaces = list(spaces)
    if not spaces:
        return ''
    lines = [SPACES_PART, '', SPACES_INTRO, '']
    for space in spaces:
        lines.append(f'- **{space.name}**: {space.purpose}')
        if space.sessions:
            lines.append('  - sessions: ' + '; '.join(space.sessions))
        if space.folders:
            lines.append('  - folders: ' + '; '.join(space.folders))
        if space.former:
            lines.append('  - former: ' + '; '.join(space.former))
    return '\n'.join(lines)


def project_spaces(project: Path) -> Spaces:
    """A project's spaces, from its agreement; none when it has no agreement or it cannot be read."""
    try:
        return parse_spaces(_spaces_part((project / AGREEMENT).read_text(encoding='utf-8')))
    except OSError:
        return Spaces()


def space_of(spaces: Spaces, name: str | None, role_names: Sequence[str] = ()) -> str | None:
    """The space whose sessions list holds this name (casefold, trimmed), else that of the first of `role_names` any
    list holds: one may name a role, whose chat then changes. A name in two lists: the first."""
    for listed in (name, *role_names):
        key = (listed or '').strip().casefold()
        found = next((space.name for space in spaces.spaces
                      if key in {member.casefold() for member in space.sessions}), None) if key else None
        if found is not None:
            return found
    return None


def _agreement_owner(project: Path) -> str:
    """The user the project's agreement is for, or 'the user'."""
    try:
        return _agreement_user((project / AGREEMENT).read_text(encoding='utf-8')) or 'the user'
    except OSError:
        return 'the user'
