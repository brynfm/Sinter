"""j277 T13: D23 code-made output (privacy_schema; spec D23 l.358-372, plan P6, PF12). Shape rules refuse a value
that does not fit its field's kind; code makes every stand-in value; result status carries no message text.
Fake names only: Quillon (user list)."""
import json
import os
import pathlib
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

import privacy_schema
from privacy_scan import Entry, Lists
from privacy_schema import SchemaRefused

MAIN = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
REL_ID = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
CHECK_STAND_IN = Path(__file__).resolve().parents[2] / 'private-data' / 'skill' / 'scripts' / 'check_stand_in.py'

# the "real" file the schema describes: its cells must never come back in a stand-in
SOURCE_ROWS = [
    ['Customer', 'Region', 'Amount', 'Joined', 'Account', 'Notes'],
    ['Quillon Ashby', 'North', 1234.5, '2021-03-04', 'C-1001', 'paid late'],
    ['Mira Tallow', 'South', 88.0, '2019-11-30', 'C-1002', 'vip'],
    ['Odo Fenwick', 'North', 410.25, '2020-06-15', 'C-1003', ''],
]


def source_schema():
    return {'version': 1, 'format': 'xlsx', 'sheets': [{'name': 'Clients 2021', 'rows': 3, 'columns': [
        {'name': 'Customer', 'kind': 'text', 'length': '5-12', 'distinct': '2-10', 'empty': 'none'},
        {'name': 'Region', 'kind': 'category', 'distinct': '2-10'},
        {'name': 'Amount', 'kind': 'money', 'decimals': 2, 'magnitude': '100-10k'},
        {'name': 'Joined', 'kind': 'date', 'empty': 'none'},
        {'name': 'Account', 'kind': 'id'},
        {'name': 'Notes', 'kind': 'text', 'length': '1-4', 'empty': '10-50%'},
        {'name': 'Spare', 'kind': 'empty'},
    ]}, {'name': 'Totals', 'rows': 40, 'columns': [
        {'name': 'Count', 'kind': 'number', 'decimals': 0, 'magnitude': '1-100'},
    ]}]}


def cells_of(path: Path) -> dict[str, list[list[str]]]:
    """{sheet name: rows of cell texts} in workbook order, read the way a spreadsheet reads the parts."""
    with zipfile.ZipFile(path) as book:
        workbook = ET.fromstring(book.read('xl/workbook.xml'))
        rels = {rel.get('Id'): rel.get('Target') for rel in ET.fromstring(book.read('xl/_rels/workbook.xml.rels'))}
        out = {}
        for sheet in workbook.iter(f'{MAIN}sheet'):
            part = ET.fromstring(book.read('xl/' + rels[sheet.get(REL_ID)]))
            rows = []
            for row in part.iter(f'{MAIN}row'):
                texts = []
                for cell in row.findall(f'{MAIN}c'):
                    inline = cell.find(f'{MAIN}is/{MAIN}t')
                    value = cell.find(f'{MAIN}v')
                    texts.append(inline.text if inline is not None else value.text)
                rows.append(texts)
            out[sheet.get('name')] = rows
        return out


def names_lists(*names):
    return Lists([Entry(name, 'U', number) for number, name in enumerate(names, 1)], [], [], [])


# -- validate: shape rules (PF12) -------------------------------------------------------------------------------------

@pytest.mark.parametrize('name', [
    'quillon.ashby@example.com',  # outside the name charset
    'Customer ' + 'x' * 70,  # past COLUMN_NAME_CHARS
    'Ref 0412345678',  # a digit run past NAME_MAX_DIGITS
    'twelve High Street Lower Townsville by the old mill',  # past NAME_MAX_WORDS
    'Name\nQuillon',  # a control character
])
def test_column_name_outside_name_shape_refused(name):
    raw = source_schema()
    raw['sheets'][0]['columns'][0]['name'] = name
    with pytest.raises(SchemaRefused) as refused:
        privacy_schema.validate(raw)
    assert refused.value.reason == 'name-shape'
    assert name not in str(refused.value)


@pytest.mark.parametrize('name', ['', 'x' * 32, 'Sheet:1', '_about', 'History'])
def test_sheet_name_outside_sheet_shape_refused(name):
    raw = source_schema()
    raw['sheets'][0]['name'] = name
    with pytest.raises(SchemaRefused) as refused:
        privacy_schema.validate(raw)
    assert refused.value.reason == 'name-shape'


def test_example_key_outside_schema_layout_refused():
    raw = source_schema()
    raw['sheets'][0]['columns'][0]['example'] = 'Quillon Ashby'
    with pytest.raises(SchemaRefused) as refused:
        privacy_schema.validate(raw)
    assert refused.value.reason == 'unknown-key'
    assert 'Quillon' not in str(refused.value)


def test_category_values_list_where_band_expected_refused():
    raw = source_schema()
    raw['sheets'][0]['columns'][1]['distinct'] = ['North', 'South']
    with pytest.raises(SchemaRefused) as refused:
        privacy_schema.validate(raw)
    assert refused.value.reason == 'out-of-enum'


@pytest.mark.parametrize('where, key, value', [
    (('sheets', 0, 'columns', 0), 'kind', 'name'),
    (('sheets', 0, 'columns', 2), 'magnitude', 'Quillon'),
    (('sheets', 0, 'columns', 2), 'decimals', True),
    (('sheets', 0), 'rows', -1),
    ((), 'format', 'Quillon'),
])
def test_value_outside_its_enum_or_bounds_refused(where, key, value):
    raw = source_schema()
    target = raw
    for step in where:
        target = target[step]
    target[key] = value
    with pytest.raises(SchemaRefused) as refused:
        privacy_schema.validate(raw)
    assert refused.value.reason in ('out-of-enum', 'bad-count')


@pytest.mark.parametrize('raw', [[], 'schema', None, {'version': 1, 'format': 'csv'}])
def test_not_a_schema_object_refused(raw):
    with pytest.raises(SchemaRefused) as refused:
        privacy_schema.validate(raw)
    assert refused.value.reason in privacy_schema.REFUSALS


@pytest.mark.parametrize('name', [
    '1234-5678-9012-3456',  # card, dashes
    '4111.1111.1111.1111',  # card, dots
    '4111 1111 1111 1111',  # card, spaces
    '0161 496 0000',  # phone, spaces
    '+44 (0)161-496-0000',  # phone, mixed separators
    'GB29 NWBK 6016 1331 9268 19',  # IBAN, grouped
])
def test_name_over_digit_cap_refused_whatever_separators(name):
    for where in ('column', 'sheet'):
        raw = source_schema()
        if where == 'column':
            raw['sheets'][0]['columns'][0]['name'] = name
        else:
            raw['sheets'][0]['name'] = name
        with pytest.raises(SchemaRefused) as refused:
            privacy_schema.validate(raw)
        assert refused.value.reason == 'name-shape', where


@pytest.mark.parametrize('name', ['Q1 2021', 'Sales 2023-24', 'FY2024 Q3'])
def test_name_within_digit_cap_kept(name):
    raw = source_schema()
    raw['sheets'][0]['columns'][0]['name'] = name
    assert privacy_schema.validate(raw).sheets[0].columns[0].name == name


@pytest.mark.parametrize('name', [
    '\u0917\u094d\u0930\u093e\u0939\u0915 \u0928\u093e\u092e',  # Hindi: virama (Mn), vowel signs (Mc)
    '\u0e0a\u0e37\u0e48\u0e2d\u0e25\u0e39\u0e01\u0e04\u0e49\u0e32',  # Thai: stacked vowel and tone marks (Mn)
    '\u05e9\u05c1\u05b5\u05dd \u05dc\u05b8\u05e7\u05d5\u05b9\u05d7\u05b7',  # pointed Hebrew: shin dot and vowel points (Mn)
])
def test_name_with_combining_marks_after_letters_kept(name):
    for where in ('column', 'sheet'):
        raw = source_schema()
        if where == 'column':
            raw['sheets'][0]['columns'][0]['name'] = name
            assert privacy_schema.validate(raw).sheets[0].columns[0].name == unicodedata.normalize('NFC', name)
        else:
            raw['sheets'][0]['name'] = name
            assert privacy_schema.validate(raw).sheets[0].name == unicodedata.normalize('NFC', name)


@pytest.mark.parametrize('name', ['\u0301Total', 'Q1 \u0301', '12\u0301', 'Ref-\u093e'])
def test_combining_mark_not_after_a_letter_refused(name):
    raw = source_schema()
    raw['sheets'][0]['columns'][0]['name'] = name
    with pytest.raises(SchemaRefused) as refused:
        privacy_schema.validate(raw)
    assert refused.value.reason == 'name-shape'

@pytest.mark.parametrize('name', ['John_Smith_owes_1234_to_Acme_Ltd_by_Friday', 'a.b.c.d.e.f.g',
                                  'one-two-three-four-five-six-seven', 'a/b/c/d/e/f/g', 'a&b&c&d&e&f&g',
                                  'a+b+c+d+e+f+g', 'a(b)c#d%e f g'])
def test_words_counted_over_every_name_separator(name):
    raw = source_schema()
    raw['sheets'][0]['columns'][0]['name'] = name
    with pytest.raises(SchemaRefused) as refused:
        privacy_schema.validate(raw)
    assert refused.value.reason == 'name-shape'


def test_name_normalised_to_nfc_before_shape():
    decomposed = unicodedata.normalize('NFD', 'Café total')
    assert decomposed != 'Café total'
    raw = source_schema()
    raw['sheets'][0]['columns'][0]['name'] = decomposed
    raw['sheets'][0]['name'] = unicodedata.normalize('NFD', 'Données')
    schema = privacy_schema.validate(raw)
    assert schema.sheets[0].columns[0].name == 'Café total' and schema.sheets[0].name == 'Données'


# -- stand-in ---------------------------------------------------------------------------------------------------------

def test_valid_schema_stand_in_cells_from_generator_none_equal_source(tmp_path):
    schema = privacy_schema.validate(source_schema())
    path = privacy_schema.write_stand_in(schema, tmp_path / 'out', seed=7)
    assert path == tmp_path / 'out' / 'stand-in.xlsx'
    sheets = cells_of(path)
    assert list(sheets) == ['_about', 'Clients 2021', 'Totals']
    about = sheets['_about']
    assert about[0] == [privacy_schema.MARKER]
    assert about[1] == ['Pi generator version: 1.0.0']
    client_rows = sheets['Clients 2021']
    assert client_rows[0] == ['Customer', 'Region', 'Amount', 'Joined', 'Account', 'Notes', 'Spare']
    assert all(len(row) <= 6 for row in client_rows[1:])  # `Spare` (kind empty) holds no cell
    assert len(client_rows) == 1 + 3 and len(sheets['Totals']) == 1 + 40
    source_cells = {str(cell) for row in SOURCE_ROWS[1:] for cell in row if cell != ''}
    generated = [cell for rows in (client_rows[1:], sheets['Totals'][1:]) for row in rows for cell in row]
    assert generated and not source_cells & set(generated)
    regions = {row[1] for row in client_rows[1:]}
    assert all(re.fullmatch(r'Category [A-Z]+', region) for region in regions)


def test_stand_in_same_seed_same_cells(tmp_path):
    schema = privacy_schema.validate(source_schema())
    first = cells_of(privacy_schema.write_stand_in(schema, tmp_path / 'a', seed=3))
    again = cells_of(privacy_schema.write_stand_in(schema, tmp_path / 'b', seed=3))
    other = cells_of(privacy_schema.write_stand_in(schema, tmp_path / 'c', seed=4))
    assert first == again and first != other


def test_stand_in_rows_capped(tmp_path):
    raw = source_schema()
    raw['sheets'][1]['rows'] = 1_000_000
    path = privacy_schema.write_stand_in(privacy_schema.validate(raw), tmp_path, seed=1)
    assert len(cells_of(path)['Totals']) == 1 + privacy_schema.STAND_IN_ROWS_CAP


def test_marker_is_check_stand_in_marker():
    text = CHECK_STAND_IN.read_text(encoding='utf-8')
    assert f"MARKER = '{privacy_schema.MARKER}'" in text


def test_ampersand_names_escaped_in_workbook(tmp_path):
    raw = {'version': 1, 'format': 'xlsx', 'sheets': [{'name': 'R&D', 'rows': 2, 'columns': [
        {'name': 'P&L', 'kind': 'number'}]}]}
    sheets = cells_of(privacy_schema.write_stand_in(privacy_schema.validate(raw), tmp_path, seed=1))
    assert list(sheets) == ['_about', 'R&D'] and sheets['R&D'][0] == ['P&L']


def one_column_sheet(tmp_path, column, rows=200, seed=5):
    raw = {'version': 1, 'format': 'csv', 'sheets': [{'name': 'Data', 'rows': rows, 'columns': [column]}]}
    return cells_of(privacy_schema.write_stand_in(privacy_schema.validate(raw), tmp_path, seed=seed))['Data'][1:]


@pytest.mark.parametrize('length', list(privacy_schema.LENGTH_BANDS))
def test_stand_in_text_lengths_within_band(tmp_path, length):
    low, high = privacy_schema.LENGTH_BANDS[length]
    cells = [row[0] for row in one_column_sheet(tmp_path, {'name': 'Notes', 'kind': 'text', 'length': length})]
    assert len(cells) == 200 and all(low <= len(cell) <= high for cell in cells)
    assert all(cell == cell.strip() for cell in cells)


@pytest.mark.parametrize('kind', ['number', 'money', 'date', 'id', 'text', 'category'])
@pytest.mark.parametrize('band', ['1', '2-10'])
def test_distinct_band_honoured_on_every_kind(tmp_path, kind, band):
    low, high = privacy_schema.DISTINCT_BANDS[band]
    cells = [row[0] for row in one_column_sheet(tmp_path, {'name': 'Value', 'kind': kind, 'distinct': band})]
    assert len(cells) == 200 and low <= len(set(cells)) <= high


def test_money_format_follows_decimals(tmp_path):
    raw = {'version': 1, 'format': 'csv', 'sheets': [{'name': 'Data', 'rows': 3, 'columns': [
        {'name': 'Whole', 'kind': 'money', 'decimals': 0}, {'name': 'Fine', 'kind': 'money', 'decimals': 3}]}]}
    path = privacy_schema.write_stand_in(privacy_schema.validate(raw), tmp_path, seed=1)
    with zipfile.ZipFile(path) as book:
        styles = ET.fromstring(book.read('xl/styles.xml'))
        sheet = ET.fromstring(book.read('xl/worksheets/sheet2.xml'))
    codes = {fmt.get('numFmtId'): fmt.get('formatCode') for fmt in styles.iter(f'{MAIN}numFmt')}
    xfs = list(styles.find(f'{MAIN}cellXfs'))
    shown = {}
    for cell in sheet.iter(f'{MAIN}c'):
        if cell.get('s'):
            shown.setdefault(cell.get('r')[0], set()).add(codes[xfs[int(cell.get('s'))].get('numFmtId')])
    assert shown == {'A': {'#,##0'}, 'B': {'#,##0.000'}}


# -- headers ----------------------------------------------------------------------------------------------------------

def test_headers_is_validated_schema_only(tmp_path):
    raw = source_schema()
    schema = privacy_schema.validate(raw)
    path = privacy_schema.write_headers(schema, tmp_path / 'out', names_lists('Quillon'))
    written = json.loads(path.read_text(encoding='utf-8'))
    assert written == schema.as_json()
    assert set(written) == {'version', 'format', 'sheets'}
    column_keys = {key for sheet in written['sheets'] for column in sheet['columns'] for key in column}
    assert column_keys <= {'name', 'kind', 'length', 'decimals', 'magnitude', 'distinct', 'empty'}


def test_headers_with_a_listed_name_refused_nothing_written(tmp_path):
    raw = source_schema()
    raw['sheets'][0]['columns'][0]['name'] = 'Quillon'
    schema = privacy_schema.validate(raw)  # fits the name shape: the residual the lists catch
    with pytest.raises(SchemaRefused) as refused:
        privacy_schema.write_headers(schema, tmp_path / 'out', names_lists('Quillon'))
    assert refused.value.reason == 'names-found'
    assert not (tmp_path / 'out' / 'headers.json').exists()


def test_runs_with_no_lists(tmp_path):
    schema = privacy_schema.validate(source_schema())
    headers = privacy_schema.write_headers(schema, tmp_path, None)
    stand_in = privacy_schema.write_stand_in(schema, tmp_path, seed=0)
    assert headers.is_file() and stand_in.is_file()


# -- result status ----------------------------------------------------------------------------------------------------

def test_result_status_has_no_message_text(tmp_path):
    out = tmp_path / 'out'
    (out / 'parts').mkdir(parents=True)
    (out / 'summary.csv').write_text('Customer,Amount\nQuillon Ashby,1234.5\nMira Tallow,88\n', encoding='utf-8')
    (out / 'parts' / 'log.txt').write_text('Traceback: KeyError Quillon Ashby\n', encoding='utf-8')
    (out / 'Quillon Ashby @ home.txt').write_text('x', encoding='utf-8')
    status = privacy_schema.result_status(1, out)
    shown = json.dumps(status)
    assert 'Quillon' not in shown and 'Traceback' not in shown and 'KeyError' not in shown
    assert status['testExit'] == 1 and status['error'] == 'test-failed'
    assert set(status) == {'testExit', 'error', 'outputs'}
    by_name = {entry['name']: entry for entry in status['outputs']}
    assert by_name['summary.csv'] == {'name': 'summary.csv', 'bytes': (out / 'summary.csv').stat().st_size,
                                      'rows': [3]}
    assert by_name['parts/log.txt']['rows'] is None
    assert None in by_name  # the name outside the output-name shape is withheld, its size kept


def test_result_status_counts_xlsx_rows_per_sheet(tmp_path):
    schema = privacy_schema.validate(source_schema())
    privacy_schema.write_stand_in(schema, tmp_path / 'out', seed=2)
    status = privacy_schema.result_status(0, tmp_path / 'out')
    assert status['error'] == 'none'
    assert status['outputs'][0]['rows'] == [4, 4, 41]  # _about (4 rows), header + 3, header + 40


def test_result_status_no_test_no_output(tmp_path):
    status = privacy_schema.result_status(None, tmp_path / 'missing')
    assert status == {'testExit': None, 'error': 'no-output', 'outputs': []}


def test_result_status_unreadable_workbook(tmp_path):
    (tmp_path / 'broken.xlsx').write_bytes(b'not a zip')
    status = privacy_schema.result_status(0, tmp_path)
    assert status['error'] == 'unreadable-output' and status['outputs'][0]['rows'] is None


def make_link(target: Path, link: Path) -> None:
    if sys.platform == 'win32':
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link)


def test_result_status_skips_link_or_junction_under_out(tmp_path):
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    (elsewhere / 'secret.csv').write_text('a\n', encoding='utf-8')
    out = tmp_path / 'out'
    out.mkdir()
    (out / 'kept.csv').write_text('a\n', encoding='utf-8')
    make_link(elsewhere, out / 'linked')
    status = privacy_schema.result_status(0, out)
    assert [entry['name'] for entry in status['outputs']] == ['kept.csv']
    assert status['error'] == 'unreadable-output'


def test_result_status_out_folder_a_link_is_no_output(tmp_path):
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    (elsewhere / 'secret.csv').write_text('a\n', encoding='utf-8')
    make_link(elsewhere, tmp_path / 'out')
    assert privacy_schema.result_status(0, tmp_path / 'out') == {'testExit': 0, 'error': 'no-output', 'outputs': []}


def test_result_status_without_junction_api(tmp_path, monkeypatch):  # Python 3.10/3.11: no is_junction, isjunction
    monkeypatch.delattr(pathlib.Path, 'is_junction', raising=False)
    monkeypatch.delattr(os.path, 'isjunction', raising=False)
    out = tmp_path / 'out'
    out.mkdir()
    (out / 'a.csv').write_bytes(b'x\n')
    status = privacy_schema.result_status(0, out)
    assert status == {'testExit': 0, 'error': 'none', 'outputs': [{'name': 'a.csv', 'bytes': 2, 'rows': [1]}]}


def test_result_status_fails_closed_on_any_error(tmp_path, monkeypatch):
    def broken(*_):
        raise RuntimeError('Quillon Ashby')
    monkeypatch.setattr(privacy_schema, '_outputs', broken)
    assert privacy_schema.result_status(0, tmp_path) == {'testExit': 0, 'error': 'unreadable-output', 'outputs': []}


def test_result_status_unreadable_folder_is_an_error(tmp_path, monkeypatch):
    (tmp_path / 'a.csv').write_text('x\n', encoding='utf-8')

    def walk(top, onerror=None, **_):
        yield str(top), [], ['a.csv']
        if onerror is not None:
            onerror(PermissionError('denied'))
    monkeypatch.setattr(privacy_schema.os, 'walk', walk)
    status = privacy_schema.result_status(0, tmp_path)
    assert status['error'] == 'unreadable-output' and status['outputs'][0]['name'] == 'a.csv'


def workbook_with_entries(path: Path, entries: int) -> None:
    """A workbook whose `entries` sheet entries all name one part."""
    sheets = ''.join(f'<sheet name="S{n}" sheetId="{n}" r:id="rId1"/>' for n in range(1, entries + 1))
    rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    with zipfile.ZipFile(path, 'w') as book:
        book.writestr('xl/workbook.xml', f'<workbook xmlns="{MAIN[1:-1]}" xmlns:r="{rel}"><sheets>{sheets}'
                                         '</sheets></workbook>')
        book.writestr('xl/_rels/workbook.xml.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/'
                      'package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/>'
                      '</Relationships>')
        book.writestr('xl/worksheets/sheet1.xml', f'<worksheet xmlns="{MAIN[1:-1]}"><sheetData><row r="1"/>'
                                                  '<row r="2"/></sheetData></worksheet>')


def test_result_status_bounds_sheets_per_output(tmp_path):
    workbook_with_entries(tmp_path / 'many.xlsx', privacy_schema.OUTPUT_SHEETS_MAX + 1)
    status = privacy_schema.result_status(0, tmp_path)
    assert status['error'] == 'unreadable-output' and status['outputs'][0]['rows'] is None


def test_result_status_reads_a_repeated_part_once(tmp_path, monkeypatch):
    workbook_with_entries(tmp_path / 'same.xlsx', 3)
    parsed = []
    real = privacy_schema._xml
    monkeypatch.setattr(privacy_schema, '_xml', lambda data: parsed.append(1) or real(data))
    status = privacy_schema.result_status(0, tmp_path)
    assert status['outputs'][0]['rows'] == [2, 2, 2] and len(parsed) == 3  # workbook, rels, the one part


# -- prompt -----------------------------------------------------------------------------------------------------------

def test_schema_prompt_lists_every_kind_and_band():
    prompt = privacy_schema.SCHEMA_PROMPT
    values = [*privacy_schema.KINDS, *privacy_schema.FORMATS, *privacy_schema.LENGTH_BANDS,
              *privacy_schema.MAGNITUDE_BANDS, *privacy_schema.DISTINCT_BANDS, *privacy_schema.EMPTY_BANDS,
              *map(str, privacy_schema.DECIMALS)]
    for value in values:
        assert re.search(rf'(?<![\w-]){re.escape(value)}(?![\w%-])', prompt), value
    named_files = set(re.findall(r'`([^`]*(?:\.\w+|/))`', prompt))
    assert named_files == {'schema.json', 'out/'}


def test_schema_prompt_gives_blank_names_without_a_header_row():
    prompt = privacy_schema.SCHEMA_PROMPT
    assert 'no header row' in prompt and '"name": ""' in prompt
