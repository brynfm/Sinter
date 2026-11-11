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


def normalized(cell):
    """Numbers and dates compare as floats: '100' and '100.0' are one value."""
    return (cell[0], float(cell[1])) if cell is not None and cell[0] in ('number', 'date') else cell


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
                     decimals=max(decimals, key=lambda places: (decimals[places], places)))  # tie -> larger, as maker.js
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
                assert normalized(cell_a) != normalized(cell_b), (sheet_a['name'], row, column)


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


def shared_rows(cells_a: list, cells_b: list) -> list[int]:
    """Rows where both twins hold a cell: the empties cannot make two columns look different there."""
    return [row for row, (a, b) in enumerate(zip(cells_a, cells_b)) if a is not None and b is not None]


def partition_over(cells: list, rows: list[int]) -> set:
    groups = {}
    for row in rows:
        groups.setdefault(normalized(cells[row]), set()).add(row)
    return {frozenset(group) for group in groups.values()}


def ranks_over(cells: list, rows: list[int]) -> list:
    values = {row: number(cells[row]) for row in rows}
    order = sorted({value for value in values.values() if value is not None})
    return [None if values[row] is None else order.index(values[row]) for row in rows]


def test_twins_differ_in_row_structure():
    a, b = twins()
    for sheet_a, sheet_b in zip(a['sheets'], b['sheets']):
        for column, cells_a in columns(sheet_a).items():
            cells_b = columns(sheet_b)[column]
            where = (sheet_a['name'], column)
            rows = shared_rows(cells_a, cells_b)
            assert len(rows) >= 4, where
            # which rows share a value: compared on rows filled on both sides, so the empties cannot carry it
            assert partition_over(cells_a, rows) != partition_over(cells_b, rows), where
            assert ({row for row, cell in enumerate(cells_a) if cell is None}
                    != {row for row, cell in enumerate(cells_b) if cell is None}), where
            if column_type(cells_a) in ('number', 'date'):
                values_a, values_b = [number(cell) for cell in cells_a], [number(cell) for cell in cells_b]
                assert sortedness(values_a) == sortedness(values_b), where
                rows = [row for row in rows if values_a[row] is not None and values_b[row] is not None]
                assert ranks_over(cells_a, rows) != ranks_over(cells_b, rows), where


def test_twins_hold_an_unsorted_date_column_beside_the_sorted_ones():
    a, b = twins()
    orders_a, orders_b = a['sheets'][0], b['sheets'][0]
    sorts = {}
    for column, cells in columns(orders_a).items():
        if column_type(cells) == 'date':
            sorts[column] = (sortedness([number(cell) for cell in cells]),
                             sortedness([number(cell) for cell in columns(orders_b)[column]]))
    assert sorted(set(sort for pair in sorts.values() for sort in pair)) == ['ascending', 'descending', 'none']
    unsorted = [column for column, pair in sorts.items() if pair == ('none', 'none')]
    assert unsorted
    for column in unsorted:  # a real shuffle, not a constant column
        assert len({cell for cell in columns(orders_a)[column] if cell}) > 5


# --- what the maker wrote, read back from the XML (the byte test alone proves only that nothing drifted) ---------

def archive_of(name: str) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(make_fixtures.build()[name]))


def root_of(archive: zipfile.ZipFile, part: str):
    return ET.fromstring(archive.read(part))


def hidden_columns(sheet_root) -> set[int]:
    return {number for col in sheet_root.iter(f'{MAIN}col') if col.get('hidden') == '1'
            for number in range(int(col.get('min')), int(col.get('max')) + 1)}


def test_macro_workbook_carries_the_macro_content_type_and_a_vba_part():
    archive = archive_of('macro.xlsm')
    types = {override.get('PartName'): override.get('ContentType')
             for override in root_of(archive, '[Content_Types].xml').iter(
                 '{http://schemas.openxmlformats.org/package/2006/content-types}Override')}
    assert types['/xl/workbook.xml'] == 'application/vnd.ms-excel.sheet.macroEnabled.main+xml'
    assert len(archive.read('xl/vbaProject.bin')) == 16
    assert any(rel.get('Target') == 'vbaProject.bin' and rel.get('Type').endswith('/vbaProject')
               for rel in root_of(archive, 'xl/_rels/workbook.xml.rels').iter(f'{PACKAGE_RELS}Relationship'))
    assert [sheet['name'] for sheet in read_book(make_fixtures.build()['macro.xlsm'])['sheets']] == ['Sheet1']


def test_only_the_1904_workbook_sets_the_1904_date_system():
    built = make_fixtures.build()
    flags = {name: root_of(archive_of(name), 'xl/workbook.xml').find(f'{MAIN}workbookPr').get('date1904')
             for name in ('planted.xlsx', 'twin-a.xlsx', 'twin-b.xlsx', 'macro.xlsm', 'dates1904.xlsx')}
    assert flags == {'planted.xlsx': None, 'twin-a.xlsx': None, 'twin-b.xlsx': None, 'macro.xlsm': None,
                     'dates1904.xlsx': '1'}
    book = read_book(built['dates1904.xlsx'])
    dates = [cell for (row, column), cell in book['sheets'][0]['cells'].items() if row > 1]
    assert book['date1904'] and len(dates) == 10 and all(kind == 'date' for kind, value in dates)
    # the same serial read as a 1900-system date lands four years and a day earlier
    assert month(float(dates[0][1]), True) == (2026, 2) and month(float(dates[0][1]), False) == (2022, 2)


def test_planted_hidden_and_structural_parts_are_really_set():
    archive = archive_of('planted.xlsx')
    workbook = root_of(archive, 'xl/workbook.xml')
    states = [(sheet.get('name'), sheet.get('state', 'visible')) for sheet in workbook.find(f'{MAIN}sheets')]
    assert [state for name, state in states] == ['visible', 'visible', 'hidden']
    assert states[2][0] == make_fixtures.marker('SHEETNAME')
    sales = root_of(archive, 'xl/worksheets/sheet1.xml')
    assert {int(row.get('r')) for row in sales.iter(f'{MAIN}row') if row.get('hidden') == '1'} == {30}
    assert hidden_columns(sales) == {15}  # O, the Internal code column
    assert [merge.get('ref') for merge in sales.iter(f'{MAIN}mergeCell')] == ['B1:O1']
    validations = list(sales.iter(f'{MAIN}dataValidation'))
    assert len(validations) == 1 and validations[0].get('sqref') == 'H4:H63' and validations[0].get('type') == 'list'
    assert make_fixtures.marker('VALIDATION') in validations[0].find(f'{MAIN}formula1').text
    names = {name.get('name'): name.text for name in workbook.iter(f'{MAIN}definedName')}
    assert names == {'ReportOwner': f'"{make_fixtures.marker("DEFNAME")}"'}
    book = read_book(make_fixtures.build()['planted.xlsx'])
    cells = book['sheets'][0]['cells']
    assert cells[(30, 2)] == ('text', make_fixtures.marker('HIDDENROW'))
    assert [cells[(row, 15)] for row in (4, 63)] == [('text', make_fixtures.marker('HIDDENCOL') + '-01'),
                                                     ('text', make_fixtures.marker('HIDDENCOL') + '-60')]
    assert cells[(1, 2)][1].startswith(make_fixtures.marker('TITLE'))
    assert cells[(5, 17)] == ('text', make_fixtures.marker('OUTSIDE')) == cells[(6, 1)]
    assert book['sheets'][1]['cells'] and not any(row > 1 for row, column in book['sheets'][1]['cells'])


def test_each_planted_marker_sits_in_its_intended_part():
    archive = archive_of('planted.xlsx')
    strings = 'xl/sharedStrings.xml'
    where = {'AUTHOR': 'docProps/core.xml', 'COMPANY': 'docProps/app.xml', 'CUSTOMPROP': 'docProps/custom.xml',
             'COMMENT': 'xl/comments1.xml', 'EXTERNAL': 'xl/worksheets/sheet1.xml', 'DEFNAME': 'xl/workbook.xml',
             'SHEETNAME': 'xl/workbook.xml', 'HYPERLINK': 'xl/worksheets/_rels/sheet1.xml.rels',
             'VALIDATION': 'xl/worksheets/sheet1.xml', 'NUMFMT': 'xl/styles.xml', 'HIDDENROW': strings,
             'HIDDENCOL': strings, 'TITLE': strings, 'HIDDENSHEET': strings, 'OUTSIDE': strings, 'EMAIL': strings,
             'LONGHEAD': strings}
    assert set(where) == PLACES
    for place, part in where.items():
        assert make_fixtures.marker(place).encode() in archive.read(part), (place, part)
    core = archive.read('docProps/core.xml').decode()
    assert core.count(make_fixtures.marker('AUTHOR')) == 2  # creator and lastModifiedBy
    comment_cells = [comment.get('ref') for comment in root_of(archive, 'xl/comments1.xml').iter(f'{MAIN}comment')]
    assert comment_cells == ['C5']
    # a marker the output must not keep never sits in a kept sheet name
    book = read_book(make_fixtures.build()['planted.xlsx'])
    assert not any(MARKER.search(sheet['name']) for sheet in book['sheets'] if sheet['state'] == 'visible')


def test_planted_leak_markers_also_sit_on_data_cells_of_ticked_columns():
    """A maker that copies SheetJS cell objects drags `.l` (hyperlink) and `.f` (formula) along: both must sit on a
    cell it reads, a data cell below the headings in a column ticked by default."""
    archive = archive_of('planted.xlsx')
    sales = root_of(archive, 'xl/worksheets/sheet1.xml')
    cells = read_book(make_fixtures.build()['planted.xlsx'])['sheets'][0]['cells']
    hidden = hidden_columns(sales)
    ticked = {column for (row, column), (kind, value) in cells.items()
              if row == 3 and '@' not in value and len(value) != 45 and column not in hidden}
    hidden_rows = {int(row.get('r')) for row in sales.iter(f'{MAIN}row') if row.get('hidden') == '1'}

    def on_ticked_data_cell(reference: str) -> bool:
        row, column = column_number(reference)
        return row > 3 and column in ticked and row not in hidden_rows

    rels = {rel.get('Id'): rel for rel in root_of(archive, 'xl/worksheets/_rels/sheet1.xml.rels').iter(
        f'{PACKAGE_RELS}Relationship')}
    links = {link.get('ref'): rels[link.get(RELATIONSHIP)].get('Target') for link in sales.iter(f'{MAIN}hyperlink')}
    marked_links = [ref for ref, target in links.items() if make_fixtures.marker('HYPERLINK') in target]
    assert 'B1' in marked_links  # the title cell keeps its link
    assert [ref for ref in marked_links if on_ticked_data_cell(ref)]
    formulas = {cell.get('r'): (cell.find(f'{MAIN}f').text, cell.find(f'{MAIN}v').text, cell.get('t'))
                for cell in sales.iter(f'{MAIN}c') if cell.find(f'{MAIN}f') is not None}
    marked = [ref for ref, (text, cached, kind) in formulas.items() if make_fixtures.marker('EXTERNAL') in text]
    assert 'Q7' in marked  # outside every heading column, as before
    inside = [ref for ref in marked if on_ticked_data_cell(ref)]
    assert inside
    for ref in inside:  # numeric cached value: the column keeps its type and its allowed facts
        assert formulas[ref][2] is None
        assert cells[column_number(ref)][0] == 'number'
