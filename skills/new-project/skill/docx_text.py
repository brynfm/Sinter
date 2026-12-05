"""A DOCX's body as plain text for reading in a session: `python docx_text.py <file.docx>`.

Stdlib only (zipfile + xml.etree): runs on every surface, no converter to install. Paragraphs in order; a heading
style (heading 1..9, Title; named through word/styles.xml, so a localized style id counts) marked with `#` per level;
a table as one line per row, cells joined by ` | `, a nested table inside its cell as `a / b; c / d`.
Exit 2 with one line on stderr: missing file, not a zip, no or unreadable word/document.xml, a DOCTYPE (no entity
expansion), a document part over MAX_DOCUMENT_BYTES.
"""
from __future__ import annotations

import re
import sys
import zipfile
import zlib
from collections.abc import Iterator
from pathlib import Path
from xml.etree import ElementTree

WORD = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
FALLBACK = '{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback'  # a Choice's copy: skipped
DOCUMENT_PART = 'word/document.xml'
STYLES_PART = 'word/styles.xml'
MAX_DOCUMENT_BYTES = 100 * 1024 * 1024  # uncompressed; a design document's text is far smaller
HEADING_STYLE = re.compile(r'heading\s*(\d)', re.IGNORECASE)
UNREADABLE = (zipfile.BadZipFile, zlib.error, RuntimeError, NotImplementedError, EOFError, OSError)


class NotDocx(Exception):
    """The file cannot be read as a DOCX; the message is the one line printed."""


def parse_part(archive: zipfile.ZipFile, name: str, path: Path) -> ElementTree.Element:
    """One XML part, read within the size cap; a DOCTYPE is refused, so no entity expands."""
    size = archive.getinfo(name).file_size
    if size > MAX_DOCUMENT_BYTES:
        raise NotDocx(f'{name} is {size / 2**20:.0f} MB, over the {MAX_DOCUMENT_BYTES / 2**20:.0f} MB cap: {path}')
    data = archive.read(name)
    if b'<!DOCTYPE' in data:
        raise NotDocx(f'not a DOCX ({name} holds a DOCTYPE): {path}')
    try:
        return ElementTree.fromstring(data)
    except ElementTree.ParseError as error:
        raise NotDocx(f'not a DOCX ({name} unreadable: {error}): {path}') from None


def load(path: Path) -> tuple[ElementTree.Element, dict[str, str]]:
    """The document body and the style names by style id ({} when styles.xml is missing)."""
    if not path.is_file():
        raise NotDocx(f'no such file: {path}')
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            if DOCUMENT_PART not in names:
                raise NotDocx(f'not a DOCX (no {DOCUMENT_PART}): {path}')
            root = parse_part(archive, DOCUMENT_PART, path)
            styles = style_names(parse_part(archive, STYLES_PART, path)) if STYLES_PART in names else {}
    except UNREADABLE as error:
        raise NotDocx(f'not a readable DOCX ({type(error).__name__}: {error}): {path}') from None
    body = root.find(f'{WORD}body')
    if body is None:
        raise NotDocx(f'not a DOCX (no body in {DOCUMENT_PART}): {path}')
    return body, styles


def style_names(styles: ElementTree.Element) -> dict[str, str]:
    names = {}
    for style in styles.iter(f'{WORD}style'):
        name = style.find(f'{WORD}name')
        if name is not None:
            names[style.get(f'{WORD}styleId', '')] = name.get(f'{WORD}val', '')
    return names


def heading_level(paragraph: ElementTree.Element, styles: dict[str, str]) -> int:
    """1-9 for a heading or title style, 0 for body text; the style's name, else its id."""
    style = paragraph.find(f'{WORD}pPr/{WORD}pStyle')
    style_id = style.get(f'{WORD}val', '') if style is not None else ''
    name = styles.get(style_id, style_id)
    if name.lower() == 'title':
        return 1
    match = HEADING_STYLE.fullmatch(name)
    return int(match.group(1)) if match else 0


def text_nodes(node: ElementTree.Element) -> Iterator[str]:
    """Text, tabs and breaks in document order; an mc:Fallback copy skipped."""
    for child in node:
        if child.tag == FALLBACK:
            continue
        if child.tag == f'{WORD}t':
            yield child.text or ''
        elif child.tag == f'{WORD}tab':
            yield '\t'
        elif child.tag in (f'{WORD}br', f'{WORD}cr'):
            yield ' '
        else:
            yield from text_nodes(child)


def paragraph_text(paragraph: ElementTree.Element) -> str:
    return ''.join(text_nodes(paragraph)).strip()


def blocks(container: ElementTree.Element) -> Iterator[ElementTree.Element]:
    """Paragraphs and tables in order, a content control's (w:sdt) own included."""
    for block in container:
        if block.tag in (f'{WORD}p', f'{WORD}tbl'):
            yield block
        elif block.tag == f'{WORD}sdt':
            content = block.find(f'{WORD}sdtContent')
            if content is not None:
                yield from blocks(content)


def rows(table: ElementTree.Element) -> list[list[str]]:
    return [[cell_text(cell) for cell in row.findall(f'{WORD}tc')] for row in table.findall(f'{WORD}tr')]


def cell_text(cell: ElementTree.Element) -> str:
    parts = []
    for block in blocks(cell):
        if block.tag == f'{WORD}p':
            parts.append(paragraph_text(block))
        else:  # a nested table inside the cell, kept apart from the outer row's ` | `
            parts.append('; '.join(' / '.join(row) for row in rows(block)))
    return ' '.join(part for part in parts if part)


def table_lines(table: ElementTree.Element) -> list[str]:
    return [line for line in (' | '.join(row) for row in rows(table)) if line.replace('|', '').strip()]


def body_lines(body: ElementTree.Element, styles: dict[str, str]) -> list[str]:
    lines: list[str] = []
    for block in blocks(body):
        if block.tag == f'{WORD}tbl':
            lines.extend(table_lines(block))
            continue
        text, level = paragraph_text(block), heading_level(block, styles)
        lines.append(f'{"#" * level} {text}' if text and level else text)
    return [line for line in lines if line]


def main(arguments: list[str]) -> int:
    if len(arguments) != 1:
        print('usage: python docx_text.py <file.docx>', file=sys.stderr)
        return 2
    try:
        lines = body_lines(*load(Path(arguments[0])))
    except NotDocx as error:
        print(f'docx_text: {error}', file=sys.stderr)
        return 2
    sys.stdout.reconfigure(encoding='utf-8')  # type: ignore[union-attr]
    print('\n'.join(lines))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
