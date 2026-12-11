"""Markdown subset -> HTML for the guide page generator (spec docs/2026-12-11-j454-guide-page-design.md, "Sources").
Subset: `#`..`###` headings, paragraphs, `-` bullets and `1.` items (indented continuation, no nesting), pipe tables,
inline code, `[text](link)`. Anything else a source might hold (bold, emphasis, image, HTML, fence, quote, nested or
loose list, rule, indented code, titled or root-relative link) -> Refusal naming source + line: fail loud, never render
wrong. Output: one block part per line (paragraph, list item, table row), wrapped source lines joined by a space."""
import html
import re

from .config import Refusal

HEADING = re.compile(r'(#{1,6})\s+(\S.*?)\s*$')
BULLET = re.compile(r'-\s+(\S.*)$')
ORDERED = re.compile(r'\d+\.\s+(\S.*)$')
NESTED = re.compile(r'\s+(?:[-*+]|\d+\.)\s')
SEPARATOR = re.compile(r'\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?$')
LINK_LABEL = r'\[((?:[^\]`]|`[^`]*`)*)\]\('
LINK = re.compile(LINK_LABEL + r'([^)\s]*)\)')
LINK_OPENER = re.compile(LINK_LABEL)
ABSOLUTE = re.compile(r'(?:[A-Za-z][A-Za-z0-9+.-]*:|//)')
HTML_TAG = re.compile(r'<[A-Za-z/!?]')
EMPHASIS = re.compile(r'\*[^*\s][^*]*\*')
UNSUPPORTED_BLOCK = (('```', 'a fenced code block'), ('~~~', 'a fenced code block'), ('>', 'a block quote'))
UNSUPPORTED_LINE = ((re.compile(r'[*+]\s'), 'a "*" or "+" list marker (use "-")'),
                    (re.compile(r'\d+\)\s'), 'a "1)" list marker (use "1.")'),
                    (re.compile(r'(?:-{3,}|\*{3,}|_{3,})\s*$'), 'a horizontal rule'),
                    (re.compile(r'(?: {4}|\t)'), 'an indented code block'))


def slug(heading: str) -> str:
    return re.sub(r'[^a-z0-9]+', '-', heading.lower()).strip('-')


def _refuse(source: str, line: int, what: str) -> Refusal:
    return Refusal(f'{source} line {line}: {what}; reword that source text or extend sinterlib/guide_markdown.py')


def _plain(text: str, source: str, line: int) -> str:
    for marker in ('**', '__'):
        position = text.find(marker)
        if position >= 0:
            raise _refuse(source, line + text.count('\n', 0, position), f'bold ({marker}) is outside the Markdown subset')
    match = HTML_TAG.search(text)
    if match:
        raise _refuse(source, line + text.count('\n', 0, match.start()),
                      'an HTML tag outside a code span is outside the Markdown subset')
    match = EMPHASIS.search(text)
    if match:
        raise _refuse(source, line + text.count('\n', 0, match.start()), 'emphasis (*...*) is outside the Markdown subset')
    return html.escape(text)


def _href(target: str, link_prefix: str, source: str, line: int) -> str:
    if not target:
        raise _refuse(source, line, 'a link with an empty target')
    if target.startswith('#'):
        return target
    if target[0] in '/\\' and not target.startswith('//'):
        raise _refuse(source, line, f'a root-relative link target ({target}) is outside the Markdown subset')
    if ABSOLUTE.match(target):
        raise _refuse(source, line, f'an absolute link ({target}) is outside the Markdown subset')
    return link_prefix + target


def inline(text: str, source: str, link_prefix: str = '', line: int = 1, path_breaks: bool = False) -> str:
    """Inline code spans and links; `line` = file line of text's first character (newlines in text count).
    `path_breaks`: `/` in a code span gets a `<wbr>` after it (table cells: long paths wrap at a folder, not mid-word)."""
    out = []
    plain_start = 0
    position = 0

    def flush(end: int) -> None:
        if end > plain_start:
            out.append(_plain(text[plain_start:end], source, line + text.count('\n', 0, plain_start)))

    while position < len(text):
        here = line + text.count('\n', 0, position)
        if text[position] == '`':
            run = len(text) - position - len(text[position:].lstrip('`'))
            close = text.find('`' * run, position + run)
            if close < 0:
                raise _refuse(source, here, 'an unclosed backtick')
            flush(position)
            code = html.escape(text[position + run:close])
            out.append('<code>' + (code.replace('/', '/<wbr>') if path_breaks else code) + '</code>')
            position = plain_start = close + run
        elif text.startswith('![', position):
            raise _refuse(source, here, 'an image is outside the Markdown subset')
        elif text[position] == '[':
            match = LINK.match(text, position)
            if match:
                flush(position)
                label_line = line + text.count('\n', 0, match.start(1))
                label = inline(match.group(1), source, link_prefix, label_line)
                href = html.escape(_href(match.group(2), link_prefix, source, here), quote=True)
                out.append(f'<a href="{href}">{label}</a>')
                position = plain_start = match.end()
            elif LINK_OPENER.match(text, position):
                raise _refuse(source, here, 'an unparseable link (a title, a space or an odd bracket in it)')
            else:
                position += 1
        else:
            position += 1
    flush(len(text))
    return ''.join(out)


def _split_row(row: str) -> list:
    """Cells of one pipe-table row; a pipe inside a code span or after a backslash stays in the cell."""
    row = row.strip()
    if row.startswith('|'):
        row = row[1:]
    cells, current, in_code, index = [], [], False, 0
    while index < len(row):
        char = row[index]
        if char == '\\' and row[index + 1:index + 2] == '|':
            current.append('|')
            index += 1
        elif char == '`':
            in_code = not in_code
            current.append(char)
        elif char == '|' and not in_code:
            cells.append(''.join(current).strip())
            current = []
        else:
            current.append(char)
        index += 1
    tail = ''.join(current).strip()
    if tail:
        cells.append(tail)
    return cells


def render(text: str, source: str, link_prefix: str = '', first_line: int = 1, id_prefix: str = '',
           heading_offset: int = 1) -> str:
    """Block HTML of `text`; `first_line` = file line of its first line (Refusal messages); heading `#`*n -> h(n+offset)."""
    lines = text.replace('\r\n', '\n').split('\n')
    blocks = []
    paragraph = []  # (line index, text)
    items = []  # [line index, [text lines]]
    list_tag = ''
    closed_tag = ''  # list kind a blank line just closed: a same-kind item right after = a loose list
    seen_ids = set()

    def inl(value: str, index: int, path_breaks: bool = False) -> str:
        return inline(value, source, link_prefix, first_line + index, path_breaks).replace('\n', ' ')

    def end_paragraph() -> None:
        if paragraph:
            blocks.append('<p>' + inl('\n'.join(part for _, part in paragraph), paragraph[0][0]) + '</p>')
            paragraph.clear()

    def end_list() -> None:
        nonlocal list_tag
        if items:
            blocks.append(f'<{list_tag}>')
            blocks.extend('<li>' + inl('\n'.join(parts), start) + '</li>' for start, parts in items)
            blocks.append(f'</{list_tag}>')
            items.clear()
        list_tag = ''

    index = 0
    while index < len(lines):
        raw = lines[index]
        stripped = raw.strip()
        here = first_line + index
        if not stripped:
            end_paragraph()
            if items:
                closed_tag = list_tag
            end_list()
            index += 1
            continue
        just_closed, closed_tag = closed_tag, ''
        if just_closed and raw[0] in ' \t':
            raise _refuse(source, here, 'an indented paragraph after a blank line in a list (a loose list) is outside the '
                                        'Markdown subset')
        if items and raw[0] in ' \t':
            if NESTED.match(raw):
                raise _refuse(source, here, 'a nested list is outside the Markdown subset')
            items[-1][1].append(stripped)
            index += 1
            continue
        for marker, name in UNSUPPORTED_BLOCK:
            if raw.startswith(marker):
                raise _refuse(source, here, f'{name} is outside the Markdown subset')
        for pattern, name in UNSUPPORTED_LINE:
            if pattern.match(raw):
                raise _refuse(source, here, f'{name} is outside the Markdown subset')
        heading = HEADING.match(raw)
        if heading:
            end_paragraph()
            end_list()
            depth = len(heading.group(1))
            if depth > 3:
                raise _refuse(source, here, f'a level-{depth} heading is outside the Markdown subset (levels 1 to 3)')
            title = heading.group(2)
            level = depth + heading_offset
            if not slug(title):
                raise _refuse(source, here, 'a heading with no letters or digits (it would have an empty id)')
            anchor = id_prefix + slug(title)
            if anchor in seen_ids:
                raise _refuse(source, here, f'a duplicate heading id ({anchor})')
            seen_ids.add(anchor)
            blocks.append(f'<h{level} id="{html.escape(anchor, quote=True)}">{inl(title, index)}</h{level}>')
            index += 1
            continue
        if raw.startswith('|'):
            end_paragraph()
            end_list()
            if index + 1 >= len(lines) or not SEPARATOR.match(lines[index + 1].strip()):
                raise _refuse(source, here, 'a table row without a header separator line (| --- |) under it')
            header = _split_row(raw)
            divider = _split_row(lines[index + 1])
            if len(divider) != len(header):
                raise _refuse(source, here + 1, f'a separator with {len(divider)} cells under a {len(header)}-cell header')
            if any(':' in cell for cell in divider):
                raise _refuse(source, here + 1, 'table column alignment (a colon in the separator) is outside the Markdown subset')
            blocks.append('<table>')
            blocks.append('<thead><tr>' + ''.join(f'<th>{inl(cell, index)}</th>' for cell in header) + '</tr></thead>')
            index += 2
            while index < len(lines) and lines[index].startswith('|'):
                cells = _split_row(lines[index])
                if len(cells) != len(header):
                    raise _refuse(source, first_line + index,
                                  f'a table row with {len(cells)} cells under a {len(header)}-cell header')
                blocks.append('<tr>' + ''.join(f'<td>{inl(cell, index, True)}</td>' for cell in cells) + '</tr>')
                index += 1
            blocks.append('</table>')
            continue
        item = BULLET.match(raw) or ORDERED.match(raw)
        if item:
            end_paragraph()
            tag = 'ul' if BULLET.match(raw) else 'ol'
            if just_closed == tag:
                raise _refuse(source, here, 'a blank line inside a list (a loose list) is outside the Markdown subset')
            if list_tag and list_tag != tag:
                end_list()
            list_tag = tag
            items.append([index, [item.group(1).strip()]])
            index += 1
            continue
        if items:
            raise _refuse(source, here, 'an unindented line right after a list item (indent it to continue the item)')
        paragraph.append((index, stripped))
        index += 1
    end_paragraph()
    end_list()
    return '\n'.join(blocks)
