"""j277 T13: D23 code-made output (privacy_schema; spec D23 l.358-372, plan P6, PF12). Shape rules refuse a value
that does not fit its field's kind; code makes every stand-in value; result status carries no message text.
Fake names only: Quillon (user list)."""
import json
import re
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
    'Ref 0412345678',  # a digit run past NAME_MAX_DIGIT_RUN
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
