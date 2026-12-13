"""Stacks entry rules, shared by Sinter's tests (shipped entries) and stacks.py check (organisation entries).
Stdlib only, Python 3.10; imports nothing from Sinter. Link resolution stays with the caller."""
import re

KINDS = {'stack': 'stacks', 'piece': 'pieces'}  # kind -> its folder
REALMS = {'web', 'desktop', 'game', 'tools', 'media', 'office', 'any'}
STATUSES = {'proven', 'tried', 'suggested', 'gap'}
KEYS = {'name', 'kind', 'realm', 'status', 'proven_by', 'description'}
SECTIONS = {
    'piece': ['## Pick it when', '## Pros', '## Cons', '## Lessons', '## Proven by', '## Instead'],
    'stack': ['## Pick it when', '## Not for', '## Pieces', '## Roles', '## Tools', '## Proven by', '## Gaps'],
}
MACHINE_PATH = re.compile(r'(?<![A-Za-z])[A-Za-z]:[\\/]|/home/|Users/')  # a drive letter, not a URL's scheme
ROLE = re.compile(r'^- [^(\n]+ \((proven|tried|suggested)\): ', re.MULTILINE)
TOOL = re.compile(r'^- [^(\n]+ \((proven|tried|suggested|declined)(, \d{4}-\d{2})?\): ', re.MULTILINE)
LINK = re.compile(r'\]\(\.\./(pieces|stacks)/([a-z0-9-]+)\.md\)')
PIECE_LINK = re.compile(r'\]\(\.\./pieces/([a-z0-9-]+)\.md\)')
FRONT = re.compile(r'---\n(.*?)^---(?:\n|\Z)', re.DOTALL | re.MULTILINE)


def split_front(text: str) -> tuple[dict[str, str], str]:
    """Frontmatter fields and body. BOM stripped, CRLF -> LF. ValueError when there is no frontmatter block."""
    text = text.lstrip('\ufeff').replace('\r\n', '\n')
    found = FRONT.match(text)
    if not found:
        raise ValueError('no frontmatter block')
    fields = {}
    for line in found.group(1).splitlines():
        if not line.strip():
            continue
        key, colon, value = line.partition(':')
        if not colon or not key.strip():
            raise ValueError(f'frontmatter line without a key: {line!r}')
        if key.strip() in fields:
            raise ValueError(f'frontmatter key repeated: {key.strip()}')
        fields[key.strip()] = value.strip()
    return fields, text[found.end():]


def section(body: str, heading: str) -> str:
    """Text under a `## ` heading, up to the next one; empty when the heading is absent."""
    found = re.search(r'^' + re.escape(heading) + r'(?:\n|\Z)', body, re.MULTILINE)
    if not found:
        return ''
    return body[found.end():].split('\n## ', 1)[0]


def linked_names(body: str) -> list[tuple[str, str]]:
    """(kind folder, name) for each `](../pieces/x.md)` or `](../stacks/x.md)` link."""
    return LINK.findall(body)


def privacy_problems(text: str) -> list[str]:
    """Machine paths (shipped entries only: an organisation's own files may name its own paths)."""
    return [f'machine path: {found.group(0)!r}' for found in MACHINE_PATH.finditer(text)]


def _field_problems(fields: dict, stem: str, folder: str) -> list[str]:
    problems = []
    missing, extra = KEYS - set(fields), set(fields) - KEYS
    if missing:
        problems.append(f'keys: missing {", ".join(sorted(missing))}')
    if extra:
        problems.append(f'keys: unexpected {", ".join(sorted(extra))}')
    if 'name' in fields and fields['name'] != stem:
        problems.append(f'name: {fields["name"]!r} is not the file name {stem!r}')
    if 'kind' in fields and KINDS.get(fields['kind']) != folder:
        problems.append(f'kind: {fields["kind"]!r} does not match folder {folder!r}')
    if 'realm' in fields and fields['realm'] not in REALMS:
        problems.append(f'realm: {fields["realm"]!r} is not one of {", ".join(sorted(REALMS))}')
    if 'status' in fields and fields['status'] not in STATUSES:
        problems.append(f'status: {fields["status"]!r} is not one of {", ".join(sorted(STATUSES))}')
    elif fields.get('status') == 'gap' and fields.get('kind') != 'stack':
        problems.append('status: a gap is a need, only a stack can be one')
    if 'status' in fields and 'proven_by' in fields and fields['status'] in STATUSES:
        if bool(fields['proven_by']) != (fields['status'] in ('proven', 'tried')):
            problems.append('proven_by: set exactly for proven and tried entries')
    if 'description' in fields and not fields['description']:
        problems.append('description: empty')
    return problems


def _pieces_problems(body: str) -> list[str]:
    return [] if linked_names(section(body, '## Pieces')) else ['Pieces: a stack links at least one piece']


def _stack_lines_problems(body: str, heading: str) -> list[str]:
    problems = []
    roles = [line for line in section(body, heading).splitlines() if line.startswith('- ')]
    if not roles or not all(ROLE.match(line) for line in roles):
        problems.append('Roles: each line is "- role (proven|tried|suggested): ..."')
    tools = [line for line in section(body, '## Tools').splitlines() if line.startswith('- ')]
    if not tools or not all(TOOL.match(line) for line in tools):
        problems.append('Tools: each line is "- tool (proven|tried|suggested|declined[, YYYY-MM]): ..."')
    elif any('(declined' in line and not re.search(r'\(declined, \d{4}-\d{2}\)', line) for line in tools):
        problems.append('Tools: a declined tool says when, "(declined, YYYY-MM)"')
    return problems


def structural_problems(fields: dict, body: str, stem: str, folder: str) -> list[str]:
    """Every rule an entry follows, as one line each naming the field or section; [] when the entry is sound."""
    problems = _field_problems(fields, stem, folder)
    kind = fields.get('kind')
    if kind in SECTIONS:
        found = re.findall(r'^## .*$', body, re.MULTILINE)
        # Accept the original heading in older organisation stacks. Preserve the exact order and reject both.
        expected = SECTIONS[kind]
        if kind == 'stack' and '## Sessions' in found:
            expected = ['## Sessions' if title == '## Roles' else title for title in expected]
        if found != expected:
            problems.append(f'sections: expected {", ".join(SECTIONS[kind])}; found {", ".join(found) or "none"}')
        elif kind == 'stack':
            problems.extend(_stack_lines_problems(body, '## Sessions' if '## Sessions' in found else '## Roles'))
    if kind == 'stack':  # whatever the section order, a stack links a piece
        problems.extend(_pieces_problems(body))
    return problems
