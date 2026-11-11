"""The workbook fixtures: committed bytes = what make_fixtures builds; planted markers; twins (same allowed facts,
every cell different, different row structure). Read by a small stdlib reader here, never SheetJS."""
import datetime
import io
import json
import math
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import make_fixtures  # noqa: E402

FIXTURES = HERE / 'fixtures'
MAIN = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RELATIONSHIP = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
PACKAGE_RELS = '{http://schemas.openxmlformats.org/package/2006/relationships}'
DATE_FORMAT_IDS = set(range(14, 23)) | {45, 46, 47}
# One marker per place in spec line 196; EMAIL and LONGHEAD prove the default untick of such headings.
PLACES = {'AUTHOR', 'COMPANY', 'CUSTOMPROP', 'COMMENT', 'EXTERNAL', 'DEFNAME', 'HYPERLINK', 'VALIDATION', 'NUMFMT',
          'HIDDENROW', 'HIDDENCOL', 'TITLE', 'SHEETNAME', 'HIDDENSHEET', 'OUTSIDE', 'EMAIL', 'LONGHEAD'}
MARKER = re.compile(r'PLANTED-([A-Z]+)-[0-9a-f]{8}')


def column_number(reference: str) -> tuple[int, int]:
    letters = re.match(r'[A-Z]+', reference).group()
    number = 0
    for letter in letters:
        number = number * 26 + ord(letter) - 64
    return int(reference[len(letters):]), number


def read_book(data: bytes) -> dict:
    """{'date1904': bool, 'sheets': [{'name', 'state', 'cells': {(row, column): (kind, value)}}]};
    kind in text, number, date, bool, error; a formula = its stored value."""
    archive = zipfile.ZipFile(io.BytesIO(data))
    workbook = ET.fromstring(archive.read('xl/workbook.xml'))
    properties = workbook.find(f'{MAIN}workbookPr')
    date1904 = properties is not None and properties.get('date1904') in ('1', 'true')
    targets = {rel.get('Id'): rel.get('Target')
               for rel in ET.fromstring(archive.read('xl/_rels/workbook.xml.rels')).iter(f'{PACKAGE_RELS}Relationship')}
    strings = []
    if 'xl/sharedStrings.xml' in archive.namelist():
        for item in ET.fromstring(archive.read('xl/sharedStrings.xml')).iter(f'{MAIN}si'):
            strings.append(''.join(text.text or '' for text in item.iter(f'{MAIN}t')))
    styles = ET.fromstring(archive.read('xl/styles.xml'))
    formats = [int(xf.get('numFmtId', '0')) for xf in styles.find(f'{MAIN}cellXfs').iter(f'{MAIN}xf')]
    sheets = []
    for sheet in workbook.find(f'{MAIN}sheets').iter(f'{MAIN}sheet'):
        root = ET.fromstring(archive.read('xl/' + targets[sheet.get(RELATIONSHIP)]))
        cells = {}
        for cell in root.iter(f'{MAIN}c'):
            value = cell.find(f'{MAIN}v')
            if value is None:
                continue
            kind, text = cell.get('t', 'n'), value.text
            if kind == 's':
                cells[column_number(cell.get('r'))] = ('text', strings[int(text)])
            elif kind in ('str', 'inlineStr'):
                cells[column_number(cell.get('r'))] = ('text', text)
            elif kind == 'b':
                cells[column_number(cell.get('r'))] = ('bool', text == '1')
            elif kind == 'e':
                cells[column_number(cell.get('r'))] = ('error', text)
            else:
                dated = formats[int(cell.get('s', '0'))] in DATE_FORMAT_IDS
                cells[column_number(cell.get('r'))] = ('date' if dated else 'number', text)
        sheets.append({'name': sheet.get('name'), 'state': sheet.get('state', 'visible'), 'cells': cells})
    return {'date1904': date1904, 'sheets': sheets}


def headings(sheet: dict) -> dict[int, object]:
    return {column: value for (row, column), value in sheet['cells'].items() if row == 1}


def last_row(sheet: dict) -> int:
    return max(row for row, column in sheet['cells'])


def columns(sheet: dict) -> dict[int, list]:
    """Each heading column's data cells, row 2 to the last row; None = no cell."""
    rows = range(2, last_row(sheet) + 1)
    return {column: [sheet['cells'].get((row, column)) for row in rows] for column in headings(sheet)}


def twins() -> tuple[dict, dict]:
    built = make_fixtures.build()
    return read_book(built['twin-a.xlsx']), read_book(built['twin-b.xlsx'])


def filled(cells: list) -> list:
    """Cells that count as filled: an error counts as empty (spec Transform)."""
    return [cell for cell in cells if cell is not None and cell[0] != 'error']


def column_type(cells: list) -> str:
    counts = Counter(kind for kind, value in filled(cells)).most_common()
    if not counts or (len(counts) > 1 and counts[0][1] == counts[1][1]):
        return 'text'
    return counts[0][0]


def number(cell) -> float | None:
    return None if cell is None or cell[0] not in ('number', 'date') else float(cell[1])


def sortedness(values: list) -> str:
    present = [value for value in values if value is not None]
    if len(set(present)) < 2:
        return 'none'
    if all(a <= b for a, b in zip(present, present[1:])):
        return 'ascending'
    if all(a >= b for a, b in zip(present, present[1:])):
        return 'descending'
    return 'none'


def outward(value: float, up: bool) -> float:
    if value == 0:
        return 0
    magnitude = 10 ** math.floor(math.log10(abs(value)))
    return (math.ceil if up else math.floor)(value / magnitude) * magnitude


def month(serial: float, date1904: bool) -> tuple[int, int]:
    day = (datetime.date(1904, 1, 1) if date1904 else datetime.date(1899, 12, 30)) + datetime.timedelta(int(serial))
    return day.year, day.month


def facts(cells: list, date1904: bool) -> dict:
    """The allowed facts of one column (spec Transform): type, different-value count, empty share; numbers with
    more than 20 values: bounds rounded outward, decimals; dates: month range, sortedness."""
    kept = filled(cells)
    found = {'type': column_type(cells), 'different': len(set(kept)), 'empty': len(cells) - len(kept)}
    if found['type'] == 'number' and found['different'] > 20:
        values = [float(value) for kind, value in kept if kind == 'number']
        decimals = Counter(min(len(value.partition('.')[2]), 4) for kind, value in kept if kind == 'number')
        found.update(bounds=(outward(min(values), False), outward(max(values), True)),
                     decimals=decimals.most_common(1)[0][0])
    if found['type'] == 'date':
        values = [number(cell) for cell in cells if cell is not None and cell[0] == 'date']
        found.update(months=(month(min(values), date1904), month(max(values), date1904)),
                     sorted=sortedness([number(cell) for cell in cells]))
    return found


def test_committed_fixtures_are_what_the_maker_script_builds():
    built = make_fixtures.build()
    assert set(built) == {'planted.xlsx', 'twin-a.xlsx', 'twin-b.xlsx', 'macro.xlsm', 'dates1904.xlsx',
                          'markers.json'}
    assert make_fixtures.build() == built  # deterministic
    for name, data in built.items():
        assert (FIXTURES / name).read_bytes() == data, f'{name}: run python skills/private-data/tests/make_fixtures.py'


def test_planted_holds_each_marker_once_or_more():
    built = make_fixtures.build()
    markers = json.loads(built['markers.json'])['markers']
    archive = zipfile.ZipFile(io.BytesIO(built['planted.xlsx']))
    parts = b''.join(archive.read(name) for name in archive.namelist())
    assert len(markers) >= 14 and len(set(markers)) == len(markers)
    assert {MARKER.fullmatch(marker).group(1) for marker in markers} == PLACES
    for marker in markers:
        assert marker.encode() in parts, marker


def test_marker_list_texts_are_long_unique_data_cell_texts():
    built = make_fixtures.build()
    texts = json.loads(built['markers.json'])['texts']
    book = read_book(built['planted.xlsx'])
    assert len(texts) == len(set(texts)) and all(len(text) >= 8 for text in texts)
    found = {value for sheet in book['sheets'] for (row, column), (kind, value) in sheet['cells'].items()
             if kind == 'text' and row > (3 if sheet['name'] == 'Sales' else 1)}
    assert set(texts) == found
    assert {'<img src=x onerror=alert(1)>', '<script>alert(1)</script>'} <= found


def test_planted_sales_headings_sit_on_row_3_from_column_b():
    sales = read_book(make_fixtures.build()['planted.xlsx'])['sheets'][0]
    assert sales['name'] == 'Sales'
    row3 = sorted(column for row, column in sales['cells'] if row == 3)
    assert row3[0] == 2 and row3 == list(range(2, row3[-1] + 1))
    assert not any(row == 2 for row, column in sales['cells'])
    heading_texts = [sales['cells'][(3, column)][1] for column in row3]
    assert any('@' in text for text in heading_texts) and any(len(text) == 45 for text in heading_texts)
    assert len(heading_texts) - len(set(heading_texts)) == 1  # one duplicate pair


def test_twins_share_no_cell_value():
    a, b = twins()
    assert [(s['name'], s['state']) for s in a['sheets']] == [(s['name'], s['state']) for s in b['sheets']]
    assert any(sheet['state'] == 'hidden' for sheet in a['sheets'])
    for sheet_a, sheet_b in zip(a['sheets'], b['sheets']):
        assert headings(sheet_a) == headings(sheet_b)
        assert last_row(sheet_a) == last_row(sheet_b)
        for column, cells in columns(sheet_a).items():
            for row, (cell_a, cell_b) in enumerate(zip(cells, columns(sheet_b)[column]), start=2):
                assert cell_a != cell_b, (sheet_a['name'], row, column)


def test_twins_share_every_allowed_fact():
    a, b = twins()
    kinds = set()
    for sheet_a, sheet_b in zip(a['sheets'], b['sheets']):
        for column, cells in columns(sheet_a).items():
            found = facts(cells, a['date1904'])
            assert found == facts(columns(sheet_b)[column], b['date1904']), (sheet_a['name'], column)
            kinds.add(found['type'] if found['type'] != 'number' or found['different'] <= 20 else 'many numbers')
            if found['type'] == 'date':
                kinds.add(found['sorted'])
    assert {'text', 'number', 'many numbers', 'date', 'bool', 'ascending', 'descending'} <= kinds


def test_twins_differ_in_row_structure():
    a, b = twins()
    for sheet_a, sheet_b in zip(a['sheets'], b['sheets']):
        for column, cells_a in columns(sheet_a).items():
            cells_b = columns(sheet_b)[column]
            where = (sheet_a['name'], column)

            def partition(cells):
                groups = {}
                for row, cell in enumerate(cells):
                    groups.setdefault(cell, set()).add(row)
                return {frozenset(group) for group in groups.values()}

            assert partition(cells_a) != partition(cells_b), where
            assert ({row for row, cell in enumerate(cells_a) if cell is None}
                    != {row for row, cell in enumerate(cells_b) if cell is None}), where
            if column_type(cells_a) in ('number', 'date'):
                values_a, values_b = [number(cell) for cell in cells_a], [number(cell) for cell in cells_b]
                assert sortedness(values_a) == sortedness(values_b), where

                def ranks(values):
                    order = sorted({value for value in values if value is not None})
                    return [None if value is None else order.index(value) for value in values]

                assert ranks(values_a) != ranks(values_b), where
