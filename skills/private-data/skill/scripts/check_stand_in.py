"""Accept a workbook only when it is a stand-in made by the stand-in maker or the Pi generator (a private run, D24).

Usage: python check_stand_in.py <file>
Exit 0: `Stand-in from maker <version>.` or `Stand-in from Pi generator <version>.` Exit 1: one fixed line. Nothing
from the file is ever printed.
Marker: first sheet is `_about`, A1 = MARKER, A2 = `Maker version: <n>.<n>.<n>` or `Pi generator version: <n>.<n>.<n>`.
"""

import posixpath
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

MARKER = 'stand-in-maker format 1'
REFUSED = 'Not a stand-in from the stand-in maker. Not opened.'
MAX_PART_BYTES = 50 * 1024 * 1024  # by ZipInfo.file_size, before any read; the read itself is capped too
MAX_PARTS = 2000
MAX_TOTAL_BYTES = 200 * 1024 * 1024  # declared sizes of all parts together
MAX_TEXT_CHARS = 200  # a cell read here: longer is never a marker
VERSION_LINE = re.compile(r'(Maker|Pi generator) version: ([0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4})')  # printed: bounded
MAKERS = {'Maker': 'maker', 'Pi generator': 'Pi generator'}  # A2's maker id -> its name in the accept line
SHARED_INDEX = re.compile(r'[0-9]{1,9}')  # plain digits: no sign, no space, so no index from the end
MAIN = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RELATIONSHIPS = '{http://schemas.openxmlformats.org/package/2006/relationships}'
REL_ID = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'


class Refused(Exception):
    """Any reason to refuse; never carries text from the file."""


def read_part(book: zipfile.ZipFile, name: str) -> bytes:
    info = book.getinfo(name)
    if info.file_size > MAX_PART_BYTES:
        raise Refused
    with book.open(info) as part:
        data = part.read(MAX_PART_BYTES + 1)
    if len(data) > MAX_PART_BYTES:
        raise Refused
    return data


def vet_xml(data: bytes) -> None:
    """UTF-8 only, no NUL, no DTD or entity declaration (entity-expansion attacks)."""
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError:
        raise Refused from None
    upper = text.upper()
    if '\x00' in text or '<!DOCTYPE' in upper or '<!ENTITY' in upper:
        raise Refused


def parse_part(book: zipfile.ZipFile, name: str) -> ET.Element:
    data = read_part(book, name)
    vet_xml(data)
    return ET.fromstring(data)


def first_sheet_part(book: zipfile.ZipFile) -> str:
    """Part name of the first sheet in xl/workbook.xml order when that sheet is named `_about`."""
    sheets = parse_part(book, 'xl/workbook.xml').find(f'{MAIN}sheets')
    first = None if sheets is None else sheets.find(f'{MAIN}sheet')
    if first is None or first.get('name') != '_about':
        raise Refused
    target_id = first.get(REL_ID)
    for relation in parse_part(book, 'xl/_rels/workbook.xml.rels').iter(f'{RELATIONSHIPS}Relationship'):
        if relation.get('Id') == target_id:
            target = relation.get('Target') or ''
            path = posixpath.normpath(target[1:] if target.startswith('/') else posixpath.join('xl', target))
            if path.startswith('..') or path not in book.namelist():
                raise Refused
            return path
    raise Refused


def string_of(element: ET.Element) -> str:
    """Text of a rich-text container (`si` or `is`): its `t` children and run texts, phonetic runs left out."""
    pieces = []
    for child in element:
        if child.tag == f'{MAIN}t':
            pieces.append(child.text or '')
        elif child.tag == f'{MAIN}r':
            pieces.extend(run.text or '' for run in child.findall(f'{MAIN}t'))
    return ''.join(pieces)


def cell_text(book: zipfile.ZipFile, cell: ET.Element, shared: list[str] | None) -> str:
    kind = cell.get('t')
    if kind == 'inlineStr':
        inline = cell.find(f'{MAIN}is')
        if inline is None:
            raise Refused
        return string_of(inline)
    value = cell.find(f'{MAIN}v')
    if value is None or value.text is None:
        raise Refused
    if kind == 'str':
        return value.text
    if kind == 's':
        if shared is None:
            raise Refused
        if SHARED_INDEX.fullmatch(value.text) is None:
            raise Refused
        return shared[int(value.text)]
    raise Refused


def check(path: Path) -> tuple[int, str]:
    """(exit code, the one line to print) for a candidate stand-in."""
    try:
        with zipfile.ZipFile(path) as book:
            infos = book.infolist()
            if len({info.filename for info in infos}) != len(infos):  # a name twice: readers may take either copy
                raise Refused
            if len(infos) > MAX_PARTS or any(info.file_size > MAX_PART_BYTES for info in infos):
                raise Refused
            if sum(info.file_size for info in infos) > MAX_TOTAL_BYTES:
                raise Refused
            for info in infos:  # every XML part is vetted, read or not
                if info.filename.endswith(('.xml', '.rels', '.vml')):
                    vet_xml(read_part(book, info.filename))
            sheet = parse_part(book, first_sheet_part(book))
            sheet_data = sheet.find(f'{MAIN}sheetData')
            if sheet_data is None:
                raise Refused
            wanted = {}
            for cell in sheet_data.findall(f'{MAIN}row/{MAIN}c'):  # direct rows only, as a spreadsheet reads them
                if cell.get('r') in ('A1', 'A2'):
                    if cell.get('r') in wanted:
                        raise Refused
                    wanted[cell.get('r')] = cell
            if set(wanted) != {'A1', 'A2'}:
                raise Refused
            shared = None
            if 'xl/sharedStrings.xml' in book.namelist():
                shared = [string_of(item) for item in parse_part(book, 'xl/sharedStrings.xml').findall(f'{MAIN}si')]
            marker = cell_text(book, wanted['A1'], shared)
            version_text = cell_text(book, wanted['A2'], shared)
        if marker != MARKER or len(version_text) > MAX_TEXT_CHARS:
            raise Refused
        found = VERSION_LINE.fullmatch(version_text)
        if found is None:
            raise Refused
        return 0, f'Stand-in from {MAKERS[found.group(1)]} {found.group(2)}.'
    except Exception:  # every failure, hostile or plain, is the same refusal
        return 1, REFUSED


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    code, line = check(Path(args[0])) if len(args) == 1 else (1, REFUSED)
    print(line)
    return code


if __name__ == '__main__':
    sys.exit(main())
