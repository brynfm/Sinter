"""Markdown subset -> HTML for the guide page generator (spec docs/2026-12-11-j454-guide-page-design.md, "Sources").
Subset: `#`..`###` headings, paragraphs, `-` bullets and `1.` items (indented continuation, no nesting), pipe tables,
inline code, `[text](link)`. Anything else a source might hold (bold, image, HTML, fence, quote, nested list)
-> Refusal naming source + line: fail loud, never render wrong."""
import html
import re

from .config import Refusal

HEADING = re.compile(r'(#{1,6})\s+(\S.*?)\s*$')
BULLET = re.compile(r'-\s+(\S.*)$')
ORDERED = re.compile(r'\d+\.\s+(\S.*)$')
NESTED = re.compile(r'\s+(?:[-*+]|\d+\.)\s')
SEPARATOR = re.compile(r'\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?$')
LINK = re.compile(r'\[((?:[^\]`]|`[^`]*`)*)\]\(([^)\s]*)\)')
ABSOLUTE = re.compile(r'(?:[A-Za-z][A-Za-z0-9+.-]*:|//)')
HTML_TAG = re.compile(r'<[A-Za-z/!?]')
UNSUPPORTED_BLOCK = (('```', 'a fenced code block'), ('~~~', 'a fenced code block'), ('>', 'a block quote'))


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
    return html.escape(text)


def _href(target: str, link_prefix: str, source: str, line: int) -> str:
    if not target:
        raise _refuse(source, line, 'a link with an empty target')
    if target.startswith('#'):
        return target
    if ABSOLUTE.match(target):
        raise _refuse(source, line, f'an absolute link ({target}) is outside the Markdown subset')
    return link_prefix + target


def inline(text: str, source: str, link_prefix: str = '', line: int = 1) -> str:
    """Inline code spans and links; `line` = file line of text's first character (newlines in text count)."""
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
            out.append('<code>' + html.escape(text[position + run:close]) + '</code>')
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
    lines = text.splitlines()
    blocks = []
    paragraph = []  # (line index, text)
    items = []  # [line index, [text lines]]
    list_tag = ''

    def inl(value: str, index: int) -> str:
        return inline(value, source, link_prefix, first_line + index)

    def end_paragraph() -> None:
        if paragraph:
            blocks.append('<p>' + inl('\n'.join(part for _, part in paragraph), paragraph[0][0]) + '</p>')
            paragraph.clear()

    def end_list() -> None:
        nonlocal list_tag
        if items:
            body = ''.join('<li>' + inl('\n'.join(parts), start) + '</li>' for start, parts in items)
            blocks.append(f'<{list_tag}>{body}</{list_tag}>')
            items.clear()
        list_tag = ''

    index = 0
    while index < len(lines):
        raw = lines[index]
        stripped = raw.strip()
        here = first_line + index
        if not stripped:
            end_paragraph()
            end_list()
            index += 1
            continue
        if items and raw[0] in ' \t':
            if NESTED.match(raw):
                raise _refuse(source, here, 'a nested list is outside the Markdown subset')
            items[-1][1].append(stripped)
            index += 1
            continue
        for marker, name in UNSUPPORTED_BLOCK:
            if raw.startswith(marker):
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
            anchor = html.escape(id_prefix + slug(title), quote=True)
            blocks.append(f'<h{level} id="{anchor}">{inl(title, index)}</h{level}>')
            index += 1
            continue
        if raw.startswith('|'):
            end_paragraph()
            end_list()
            if index + 1 >= len(lines) or not SEPARATOR.match(lines[index + 1].strip()):
                raise _refuse(source, here, 'a table row without a header separator line (| --- |) under it')
            header = _split_row(raw)
            head_html = ''.join(f'<th>{inl(cell, index)}</th>' for cell in header)
            body_html = ''
            index += 2
            while index < len(lines) and lines[index].startswith('|'):
                cells = _split_row(lines[index])
                if len(cells) != len(header):
                    raise _refuse(source, first_line + index,
                                  f'a table row with {len(cells)} cells under a {len(header)}-cell header')
                body_html += '<tr>' + ''.join(f'<td>{inl(cell, index)}</td>' for cell in cells) + '</tr>'
                index += 1
            blocks.append(f'<table><thead><tr>{head_html}</tr></thead><tbody>{body_html}</tbody></table>')
            continue
        item = BULLET.match(raw) or ORDERED.match(raw)
        if item:
            end_paragraph()
            tag = 'ul' if BULLET.match(raw) else 'ol'
            if list_tag and list_tag != tag:
                end_list()
            list_tag = tag
            items.append([index, [item.group(1).strip()]])
            index += 1
            continue
        end_list()
        paragraph.append((index, stripped))
        index += 1
    end_paragraph()
    end_list()
    return '\n'.join(blocks)
