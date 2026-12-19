"""Notes, glossary and rule files of a project's knowledge base (j227). One parser for the frontmatter subset a note
may use, shared by `find`, `index` and `check`: a note outside the subset is an error, never half-indexed."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

LIBRARY = 'docs/knowledge'
GLOSSARY = f'{LIBRARY}/glossary.md'
INDEX = f'{LIBRARY}/INDEX.md'
ARCHIVE = f'{LIBRARY}/archive/'  # notes kept out of every search, index and check
RULES = '.claude/rules'

NO_FRONTMATTER = 'no frontmatter'
UNCLOSED = 'frontmatter not closed (no second ---)'
MULTI_LINE = 'block or multi-line value'
PATHS_UNPARSED = 'paths: does not parse; would load in every session'
PATHS_EMPTY = 'paths: empty; would load in every session'
# A plain scalar holding one of these must be quoted: they are YAML's own syntax, so every YAML reader agrees on the
# line. YAML also reserves the start characters for aliases, anchors, tags, directives and (| >) block scalars.
PLAIN_FORBIDDEN = ':,#[]{}'
PLAIN_START_FORBIDDEN = '*&!%@`'
KEY_LINE = re.compile(r'([A-Za-z_][A-Za-z0-9_-]*):(?:[ \t]+(.*))?')
PATHS_LINE = re.compile(r'paths:(?:[ \t]+(.*))?')
LIST_ITEM = re.compile(r'([ \t]*)-(?:[ \t]+(.*))?')
HEADING_LINE = re.compile(r' {0,3}(#{1,6})[ \t]+(.+?)[ \t]*')
FENCE_LINE = re.compile(r' {0,3}(`{3,}|~{3,})')
ENTRY_LINE = re.compile(r'- \*\*(.+?)\*\* -- (.+)')


def project_root(start: Path) -> Path:
    """Nearest folder at or above `start` holding `.git` (a folder, or a file in a linked work tree); `start` when
    none does."""
    start = start.resolve()
    return next((folder for folder in (start, *start.parents) if (folder / '.git').exists()), start)


class UnsafePath(Exception):
    """A generated file's path holds a link or leads out of the project: a repository can commit either."""


def _check_inside(root: Path, path: Path) -> None:
    """UnsafePath when `path` or a folder under `root` is a link, or it resolves outside `root`. A junction is not a
    symlink to Python: the resolve catches one that leaves."""
    relative = path.relative_to(root)
    for part in (root / Path(*relative.parts[:depth]) for depth in range(1, len(relative.parts) + 1)):
        if part.is_symlink():
            raise UnsafePath(f'{part} is a link')
    if not path.resolve().is_relative_to(root.resolve()):
        raise UnsafePath(f'{path} leads outside {root}')


def reserve_inside(root: Path, path: Path) -> None:
    """Create `path` empty, only when no file or link holds the name (FileExistsError otherwise): two writers of one
    name never both win. UnsafePath as write_inside."""
    _check_inside(root, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_BINARY', 0)))


def write_inside(root: Path, path: Path, data: bytes) -> None:
    """`path`'s bytes, written by a replace; UnsafePath when it or a folder under `root` is a link, or it resolves
    outside `root`."""
    _check_inside(root, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    try:
        with open(temporary, 'xb') as handle:  # x: never follows a link already there
            handle.write(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def read_text(path: Path) -> tuple[str, list[str]]:
    """(text with LF newlines and no byte-order mark, problems): unreadable or non-UTF-8 files are problems."""
    try:
        raw = path.read_bytes()
    except OSError as error:
        return '', [f'unreadable: {error.strerror or error}']
    problems: list[str] = []
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        text = raw.decode('utf-8', errors='replace')
        problems.append('not valid UTF-8')
    return text.replace('\r\n', '\n').removeprefix('﻿'), problems


def _line_count(text: str) -> int:
    return text.count('\n') + (1 if text and not text.endswith('\n') else 0)


# --- Markdown structure -----------------------------------------------------------------------------------------

@dataclass
class Block:
    level: int
    heading: str  # without the `#` marks
    line: str  # the heading line as written
    text: list[str]  # the lines under it, up to the next heading of any level


def _closes(fence: str, line: str) -> bool:
    stripped = line.strip()
    return len(stripped) >= len(fence) and set(stripped) == {fence[0]}


def classified(body: str) -> Iterator[tuple[str, bool]]:
    """Each line of a Markdown body with whether it sits in a code fence (the fence lines included)."""
    fence = ''  # the opening run of marks while inside a code fence
    for line in body.split('\n'):
        if fence:
            in_code = True
            if _closes(fence, line):
                fence = ''
        else:
            opened = FENCE_LINE.match(line)
            if opened:
                fence = opened.group(1)
            in_code = opened is not None
        yield line, in_code


def prose(body: str) -> list[str]:
    """The lines of a Markdown body outside code fences."""
    return [line for line, in_code in classified(body) if not in_code]


def blocks(body: str) -> list[Block]:
    """The headings of a Markdown body with the lines under each. A code fence holds no headings; lines above the
    first heading belong to no block."""
    found: list[Block] = []
    for line, in_code in classified(body):
        heading = None if in_code else HEADING_LINE.fullmatch(line)
        if heading:
            found.append(Block(len(heading.group(1)), re.sub(r'[ \t]+#+$', '', heading.group(2)), line, []))
        elif found:
            found[-1].text.append(line)
    return found


def sections(body: str) -> list[tuple[str, str]]:
    """(heading text without `#`, the text up to the next heading of any level) for each heading."""
    return [(block.heading, '\n'.join(block.text).strip('\n')) for block in blocks(body)]


# --- frontmatter subset -----------------------------------------------------------------------------------------

def _split_frontmatter(text: str) -> tuple[list[str], str, str | None]:
    """(frontmatter lines, body, problem); a file with no `---` first line, or never closing it, has none."""
    lines = text.split('\n')
    if lines[0].rstrip() != '---':
        return [], text, NO_FRONTMATTER
    for index in range(1, len(lines)):
        if lines[index].rstrip() == '---':
            return lines[1:index], '\n'.join(lines[index + 1:]), None
    return [], text, UNCLOSED


def _unquote(text: str) -> tuple[str | None, int]:
    """(value, index after the closing quote) of the quoted string at the start of `text`; (None, 0) when it never
    closes. Escapes: a backslash before a quote or a backslash in a double-quoted string, a doubled quote in a
    single-quoted one; any other backslash is literal."""
    quote = text[0]
    out: list[str] = []
    index = 1
    while index < len(text):
        char = text[index]
        if quote == '"' and char == '\\' and text[index + 1:index + 2] in ('"', '\\'):
            out.append(text[index + 1])
            index += 2
        elif char == quote and quote == "'" and text[index + 1:index + 2] == "'":
            out.append("'")
            index += 2
        elif char == quote:
            return ''.join(out), index + 1
        else:
            out.append(char)
            index += 1
    return None, 0


def _split_flow(inner: str) -> list[str] | None:
    """The items inside a flow list or map, split on commas outside quotes; None when a quote never closes. A quote
    opens a string only where a scalar may start: at an item's start or after its `:`."""
    items: list[str] = []
    start = index = 0
    while index < len(inner):
        char = inner[index]
        before = inner[start:index].rstrip()
        if char in '"\'' and (not before or before.endswith(':')):
            value, end = _unquote(inner[index:])
            if value is None:
                return None
            index += end
            continue
        if char == ',':
            items.append(inner[start:index])
            start = index + 1
        index += 1
    items.append(inner[start:])
    return items


def _parse_scalar(text: str) -> tuple[str, str | None]:
    """(value, problem): a quoted string, or plain text that holds none of PLAIN_FORBIDDEN."""
    text = text.strip()
    if text[:1] in ('"', "'"):
        value, end = _unquote(text)
        if value is None:
            return '', 'unterminated quoted string'
        return (value, None) if not text[end:].strip() else ('', 'text after the closing quote')
    if text[:1] in ('|', '>') or text.startswith('- ') or text == '-':
        return '', MULTI_LINE
    if text[:1] and text[0] in PLAIN_START_FORBIDDEN:
        return '', f"value starts with '{text[0]}'; quote it"
    bad = next((char for char in text if char in PLAIN_FORBIDDEN), None)
    return ('', f"plain value holds '{bad}'; quote it") if bad else (text, None)


def _parse_list(text: str) -> tuple[list[str], str | None]:
    if not text.endswith(']'):
        return [], "flow list does not end with ']'"
    inner = text[1:-1]
    if not inner.strip():
        return [], None
    pieces = _split_flow(inner)
    if pieces is None:
        return [], 'unterminated quoted string'
    items: list[str] = []
    for piece in pieces:
        if not piece.strip():
            return [], 'empty list item'
        value, problem = _parse_scalar(piece)
        if problem:
            return [], problem
        items.append(value)
    return items, None


def _parse_pair(piece: str) -> tuple[str, str, str | None]:
    """(key, value, problem) of one `key: value` item of a flow map."""
    piece = piece.strip()
    no_colon = ('', '', "map item has no ': '")
    if piece[:1] in ('"', "'"):
        key, end = _unquote(piece)
        rest = piece[end:].lstrip()
        if key is None:
            return '', '', 'unterminated quoted string'
        if not rest.startswith(':'):
            return no_colon
        rest = rest[1:]
    else:
        text, colon, rest = piece.partition(':')
        if not colon:
            return no_colon
        key, problem = _parse_scalar(text)
        if problem:
            return '', '', problem
    if rest and not rest[0].isspace():
        return no_colon
    value, problem = _parse_scalar(rest)
    if problem or not key:
        return '', '', problem or 'empty map key'
    return key, value, None


def _parse_map(text: str) -> tuple[dict[str, str], str | None]:
    if not text.endswith('}'):
        return {}, "flow map does not end with '}'"
    inner = text[1:-1]
    if not inner.strip():
        return {}, None
    pieces = _split_flow(inner)
    if pieces is None:
        return {}, 'unterminated quoted string'
    result: dict[str, str] = {}
    for piece in pieces:
        key, value, problem = _parse_pair(piece)
        if problem:
            return {}, problem
        result[key] = value
    return result, None


def _parse_value(text: str) -> tuple[object, str | None]:
    """(value, problem) for what follows `key:`: a quoted string, plain scalar, flow list or flow map."""
    if text.startswith('['):
        return _parse_list(text)
    if text.startswith('{'):
        return _parse_map(text)
    return _parse_scalar(text)


def _parse_block(lines: list[str]) -> tuple[dict, list[str]]:
    fields: dict = {}
    problems: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        number = index + 2  # file line number: the opening --- is line 1
        index += 1
        if not line.strip() or line.startswith('#'):
            continue
        if line[0] in ' \t':
            problems.append(f'line {number}: unexpected indentation')
            continue
        match = KEY_LINE.fullmatch(line.rstrip())
        if match is None:
            problems.append(f'line {number}: not "key: value"')
            continue
        key, value = match.group(1), (match.group(2) or '').strip()
        continued = False
        while index < len(lines) and (not lines[index].strip() or lines[index][0] in ' \t-'):
            continued = continued or bool(lines[index].strip())
            index += 1
        if continued:
            problems.append(f'{key}: {MULTI_LINE}')
            continue
        if key in fields:
            problems.append(f'{key}: duplicate key')
            continue
        parsed, problem = _parse_value(value)
        if problem:
            problems.append(f'{key}: {problem}')
        else:
            fields[key] = parsed
    return fields, problems


def parse_frontmatter(text: str) -> tuple[dict, list[str], str]:
    """(fields, problems, body). Subset: one `key: value` line per key; a value is a plain scalar, a quoted string,
    a flow list `[a, b]` or a flow map `{k: v}`. Any other form is a problem and its key stays out of `fields`; a
    key this module does not know is kept."""
    text = text.replace('\r\n', '\n').removeprefix('﻿')
    lines, body, problem = _split_frontmatter(text)
    if problem:
        return {}, [problem], text
    fields, problems = _parse_block(lines)
    return fields, problems, body


# --- notes ------------------------------------------------------------------------------------------------------

@dataclass
class Note:
    path: str  # POSIX, relative to the project root
    title: str  # the first H1, else the filename's words
    fields: dict
    problems: list[str]
    body: str
    headings: list[str]
    lines: int  # of the whole file


def note_from_text(path: str, text: str) -> Note:
    """`text` as the note at `path` (POSIX, from the project root), as `read_note` builds it: for a note not yet
    written (decide validates both notes before writing either)."""
    text = text.replace('\r\n', '\n').removeprefix('﻿')
    fields, problems, body = parse_frontmatter(text)
    found = blocks(body)
    stem = path.rsplit('/', 1)[-1].removesuffix('.md')
    title = next((block.heading for block in found if block.level == 1), '') or re.sub(r'[-_]+', ' ', stem)
    return Note(path, title, fields, problems, body, [block.heading for block in found], _line_count(text))


def read_note(root: Path, relative: str) -> Note:
    """The Markdown file `relative` (POSIX, from `root`) read as a note."""
    text, read_problems = read_text(root / relative)
    note = note_from_text(relative, text)
    note.problems = read_problems + note.problems
    return note


def is_decision(note: Note) -> bool:
    """A decision note (j194): frontmatter `kind: decision`."""
    return note.fields.get('kind') == 'decision'


def load_notes(root: Path) -> list[Note]:
    """Every `docs/knowledge/**/*.md` except the top-level glossary.md and INDEX.md and all under ARCHIVE, sorted by
    path."""
    folder = root / LIBRARY
    paths = sorted(path.relative_to(root).as_posix() for path in folder.rglob('*.md') if path.is_file()) \
        if folder.is_dir() else []
    return [read_note(root, path) for path in paths if path not in (GLOSSARY, INDEX) and not path.startswith(ARCHIVE)]


# --- glossary ---------------------------------------------------------------------------------------------------

@dataclass
class GlossaryEntry:
    term: str
    meaning: str  # everything after ` -- `, "defined in <path>" included
    line: int


def load_glossary(root: Path) -> tuple[list[GlossaryEntry], list[str]]:
    """(entries, problems): one `- **term** -- meaning` per line; blank lines and `#` headings are allowed, and any
    other line, such as a wrapped continuation, is a problem."""
    path = root / GLOSSARY
    if not path.is_file():
        return [], []
    text, problems = read_text(path)
    entries: list[GlossaryEntry] = []
    for number, line in enumerate(text.split('\n'), 1):
        line = line.rstrip()
        entry = ENTRY_LINE.fullmatch(line)
        if entry:
            entries.append(GlossaryEntry(entry.group(1).strip(), entry.group(2).strip(), number))
        elif line and not line.startswith('#'):
            problems.append(f'line {number}: not one glossary entry (- **term** -- meaning)')
    return entries, problems


# --- rule files -------------------------------------------------------------------------------------------------

@dataclass
class RuleFile:
    path: str
    paths: list[str] | None  # None: no usable `paths:`, so Claude Code loads the file in every session
    problems: list[str]
    sections: list[tuple[str, str]]


def _without_comment(text: str) -> str:
    """`text` up to a YAML ` #` comment; quoted strings and flow lists are left whole."""
    text = text.strip()
    return text if text[:1] in ('"', "'", '[') else re.split(r'(?:^|[ \t])#', text, maxsplit=1)[0].strip()


def _yaml_scalar(text: str) -> str | None:
    """One rule-file scalar as YAML reads it; None when YAML would refuse it (an alias, an unclosed quote, a `: `
    inside, text after the closing quote)."""
    text = _without_comment(text)
    if text[:1] in ('"', "'"):
        value, end = _unquote(text)
        rest = text[end:].strip()
        return value if value is not None and (not rest or rest.startswith('#')) else None
    if not text or text[0] in PLAIN_START_FORBIDDEN + '|>[{' or text.startswith('- ') or ': ' in text \
            or text.endswith(':'):
        return None
    return text


def _split_patterns(value: str) -> list[str]:
    """`value` split on commas outside `{...}`, so `*.{ts,tsx}` stays one pattern; blanks dropped."""
    parts: list[str] = []
    depth = start = 0
    for index, char in enumerate(value):
        if char == '{':
            depth += 1
        elif char == '}':
            depth = max(0, depth - 1)
        elif char == ',' and depth == 0:
            parts.append(value[start:index])
            start = index + 1
    parts.append(value[start:])
    return [part.strip() for part in parts if part.strip()]


def _block_list(content: list[str]) -> list[str] | None:
    """The items of a YAML block list, one indent for all and no tabs in it; None when YAML would refuse it."""
    items: list[str] = []
    indent: str | None = None
    for line in content:
        entry = LIST_ITEM.fullmatch(line.rstrip())
        if entry is None or '\t' in entry.group(1) or indent not in (None, entry.group(1)):
            return None
        indent = entry.group(1)
        item = _yaml_scalar(entry.group(2) or '')
        if item is None:
            return None
        items.append(item)
    return items


def _rule_paths(lines: list[str]) -> tuple[list[str] | None, str | None]:
    """(patterns, problem) for the `paths:` key of a rule file's frontmatter, read as YAML does: a block list, a
    flow list, or a string split on commas outside braces. (None, None) when the file has no such key."""
    start = next((number for number, line in enumerate(lines) if PATHS_LINE.fullmatch(line.rstrip())), None)
    if start is None:
        return None, None
    value = _without_comment(PATHS_LINE.fullmatch(lines[start].rstrip()).group(1) or '')
    rest: list[str] = []
    for line in lines[start + 1:]:
        if line.strip() and line[0] not in ' \t-#':
            break
        rest.append(line)
    content = [line for line in rest if line.strip() and not line.lstrip().startswith('#')]
    patterns: list[str] | None
    if not value:
        patterns = _block_list(content)
    elif value.startswith('['):
        joined = re.sub(r',\s*\]$', ']', ' '.join([value] + [line.strip() for line in content]))
        items, problem = _parse_list(joined)
        patterns = None if problem else items
    elif content:
        patterns = None
    else:
        text = _yaml_scalar(value)
        patterns = None if text is None else _split_patterns(text)
    if patterns is None:
        return None, PATHS_UNPARSED
    patterns = [pattern.strip() for pattern in patterns if pattern.strip()]
    return (patterns, None) if patterns else (None, PATHS_EMPTY)


def read_rule(root: Path, relative: str) -> RuleFile:
    """The rule file `relative` (POSIX, from `root`): its `paths:` and its sections."""
    text, problems = read_text(root / relative)
    return rule_from_text(relative, text, problems)


def rule_from_text(relative: str, text: str, problems: list[str] | None = None) -> RuleFile:
    """A rule file from its normalised text (LF, no BOM); `problems` = read problems found before parsing."""
    problems = list(problems or [])
    lines, body, issue = _split_frontmatter(text)
    paths = None
    if issue is None:
        paths, problem = _rule_paths(lines)
        problems += [problem] if problem else []
    elif issue == UNCLOSED:
        problems.append(f'{UNCLOSED}; would load in every session')
    return RuleFile(relative, paths, problems, sections(body))


def load_rules(root: Path) -> list[RuleFile]:
    """Every `.claude/rules/**/*.md`, sorted by path."""
    folder = root / RULES
    paths = sorted(path.relative_to(root).as_posix() for path in folder.rglob('*.md') if path.is_file()) \
        if folder.is_dir() else []
    return [read_rule(root, path) for path in paths]
