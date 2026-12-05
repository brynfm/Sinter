"""A DOCX's body as plain text for reading in a session: `python docx_text.py <file.docx>`.

Stdlib only (zipfile + xml.etree): runs on every surface, no converter to install. Paragraphs in order; a heading
style (Heading1..9, Title) marked with `#` per level; a table as one line per row, cells joined by ` | `.
Exit 2 with one line on stderr: missing file, not a zip, or no word/document.xml.
"""
from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree

WORD = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
DOCUMENT_PART = 'word/document.xml'
HEADING_STYLE = re.compile(r'heading\s*(\d)', re.IGNORECASE)


class NotDocx(Exception):
    """The file cannot be read as a DOCX; the message is the one line printed."""


def load_body(path: Path) -> ElementTree.Element:
    if not path.is_file():
        raise NotDocx(f'no such file: {path}')
    try:
        with zipfile.ZipFile(path) as archive:
            document = archive.read(DOCUMENT_PART)
    except zipfile.BadZipFile:
        raise NotDocx(f'not a DOCX (not a zip archive): {path}') from None
    except KeyError:
        raise NotDocx(f'not a DOCX (no {DOCUMENT_PART}): {path}') from None
    try:
        root = ElementTree.fromstring(document)
    except ElementTree.ParseError as error:
        raise NotDocx(f'not a DOCX ({DOCUMENT_PART} unreadable: {error}): {path}') from None
    body = root.find(f'{WORD}body')
    if body is None:
        raise NotDocx(f'not a DOCX (no body in {DOCUMENT_PART}): {path}')
    return body


def heading_level(paragraph: ElementTree.Element) -> int:
    """1-9 for a heading or title style, 0 for body text."""
    style = paragraph.find(f'{WORD}pPr/{WORD}pStyle')
    name = style.get(f'{WORD}val', '') if style is not None else ''
    if name.lower() == 'title':
        return 1
    match = HEADING_STYLE.fullmatch(name)
    return int(match.group(1)) if match else 0


def paragraph_text(paragraph: ElementTree.Element) -> str:
    """Text runs, tabs and breaks in document order."""
    parts = []
    for node in paragraph.iter():
        if node.tag == f'{WORD}t':
            parts.append(node.text or '')
        elif node.tag == f'{WORD}tab':
            parts.append('\t')
        elif node.tag in (f'{WORD}br', f'{WORD}cr'):
            parts.append(' ')
    return ''.join(parts).strip()


def paragraph_line(paragraph: ElementTree.Element) -> str:
    text = paragraph_text(paragraph)
    level = heading_level(paragraph)
    return f'{"#" * level} {text}' if text and level else text


def cell_text(cell: ElementTree.Element) -> str:
    return ' '.join(text for text in (paragraph_text(paragraph) for paragraph in cell.iter(f'{WORD}p')) if text)


def table_lines(table: ElementTree.Element) -> list[str]:
    rows = (' | '.join(cell_text(cell) for cell in row.findall(f'{WORD}tc')) for row in table.findall(f'{WORD}tr'))
    return [row for row in rows if row.replace('|', '').strip()]


def body_lines(body: ElementTree.Element) -> list[str]:
    lines: list[str] = []
    for block in body:
        if block.tag == f'{WORD}p':
            lines.append(paragraph_line(block))
        elif block.tag == f'{WORD}tbl':
            lines.extend(table_lines(block))
        elif block.tag == f'{WORD}sdt':  # content control (e.g. a table of contents): its own paragraphs and tables
            content = block.find(f'{WORD}sdtContent')
            if content is not None:
                lines.extend(body_lines(content))
    return [line for line in lines if line]


def main(arguments: list[str]) -> int:
    if len(arguments) != 1:
        print('usage: python docx_text.py <file.docx>', file=sys.stderr)
        return 2
    try:
        lines = body_lines(load_body(Path(arguments[0])))
    except NotDocx as error:
        print(f'docx_text: {error}', file=sys.stderr)
        return 2
    sys.stdout.reconfigure(encoding='utf-8')
    print('\n'.join(lines))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
