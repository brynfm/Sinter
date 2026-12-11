"""hand_out.py and check_stand_in.py: the page leaves the skill only when its sha256 holds; only a marked stand-in opens."""

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import pytest

HERE = Path(__file__).resolve().parent
PRIVATE_DATA = HERE.parent
ROOT = PRIVATE_DATA.parent.parent
SKILL = PRIVATE_DATA / 'skill'
FIXTURES = HERE / 'fixtures'
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SKILL / 'scripts'))

import check_stand_in  # noqa: E402
import hand_out  # noqa: E402
from sinterlib import chat_pack  # noqa: E402

sys.path.append(str(ROOT / 'skills' / 'sessions' / 'skill'))  # Pi generator; appended: shadows nothing here
import privacy_schema  # noqa: E402

DAMAGED = ('This copy of the page is damaged or changed. Do not use it. '
           'Take stand-in-maker.html from the pack folder, beside HOW-TO.md.')
REFUSED = 'Not a stand-in from the stand-in maker. Not opened.'
MARKER = 'stand-in-maker format 1'
PAGE_NAME = 'stand-in-maker.html'


# --- hand_out ---------------------------------------------------------------------------------------------------

@pytest.fixture
def skill_copy(tmp_path):
    copy = tmp_path / 'skill'
    shutil.copytree(SKILL, copy, ignore=shutil.ignore_patterns('__pycache__'))
    return copy


@pytest.fixture
def outputs(tmp_path):
    folder = tmp_path / 'outputs'
    folder.mkdir()
    return folder


def test_hand_out_copies_the_page_byte_equal_and_says_so(skill_copy, outputs):
    facts = json.loads((skill_copy / 'page.json').read_text('utf-8'))
    code, line = hand_out.hand_out(skill_copy, outputs)
    assert code == 0
    assert line == f'Handed out {PAGE_NAME} ({facts["bytes"]} bytes, version {facts["version"]}). Checked: unchanged.'
    assert (outputs / PAGE_NAME).read_bytes() == (SKILL / PAGE_NAME).read_bytes()
    assert [path.name for path in outputs.iterdir()] == [PAGE_NAME]


def test_hand_out_refuses_a_truncated_page(skill_copy, outputs):
    page = skill_copy / PAGE_NAME
    page.write_bytes(page.read_bytes()[:-1])
    assert hand_out.hand_out(skill_copy, outputs) == (1, DAMAGED)
    assert list(outputs.iterdir()) == []


def test_hand_out_refuses_one_changed_byte(skill_copy, outputs):
    page = skill_copy / PAGE_NAME
    raw = bytearray(page.read_bytes())
    raw[len(raw) // 2] ^= 1
    page.write_bytes(bytes(raw))
    assert hand_out.hand_out(skill_copy, outputs) == (1, DAMAGED)
    assert list(outputs.iterdir()) == []


def test_hand_out_refuses_a_missing_page(skill_copy, outputs):
    (skill_copy / PAGE_NAME).unlink()
    assert hand_out.hand_out(skill_copy, outputs) == (1, DAMAGED)
    assert list(outputs.iterdir()) == []


def test_hand_out_refuses_a_missing_page_json(skill_copy, outputs):
    (skill_copy / 'page.json').unlink()
    assert hand_out.hand_out(skill_copy, outputs) == (1, DAMAGED)
    assert list(outputs.iterdir()) == []


@pytest.mark.parametrize('damage', ['sha', 'garbage', 'version'])
def test_hand_out_refuses_a_page_json_that_does_not_fit(skill_copy, outputs, damage):
    path = skill_copy / 'page.json'
    facts = json.loads(path.read_text('utf-8'))
    if damage == 'sha':
        facts['sha256'] = '0' * 64
    elif damage == 'version':
        facts['version'] = '1.0.0\nforged line'
    path.write_text('{not json' if damage == 'garbage' else json.dumps(facts), 'utf-8')
    assert hand_out.hand_out(skill_copy, outputs) == (1, DAMAGED)
    assert list(outputs.iterdir()) == []


def test_hand_out_to_a_missing_folder_says_so(skill_copy, tmp_path):
    missing = tmp_path / 'nowhere'
    assert hand_out.hand_out(skill_copy, missing) == (1, f'No such folder: {missing}.')
    assert not missing.exists()


def test_hand_out_replaces_an_existing_page_and_leaves_no_temp_file(skill_copy, outputs):
    (outputs / PAGE_NAME).write_bytes(b'old page')
    assert hand_out.hand_out(skill_copy, outputs)[0] == 0
    assert (outputs / PAGE_NAME).read_bytes() == (SKILL / PAGE_NAME).read_bytes()
    assert [path.name for path in outputs.iterdir()] == [PAGE_NAME]


def test_hand_out_never_leaves_a_half_written_page(skill_copy, outputs, monkeypatch):
    (outputs / PAGE_NAME).write_bytes(b'old page')

    def fail(*args, **kwargs):
        raise OSError('disk full')

    monkeypatch.setattr(hand_out.os, 'replace', fail)
    code, line = hand_out.hand_out(skill_copy, outputs)
    assert code == 1 and 'disk full' not in line
    assert (outputs / PAGE_NAME).read_bytes() == b'old page'
    assert [path.name for path in outputs.iterdir()] == [PAGE_NAME]


def test_hand_out_script_prints_the_line_and_the_folder_argument_wins(skill_copy, outputs):
    (skill_copy / 'scripts').mkdir(exist_ok=True)
    shutil.copy(SKILL / 'scripts' / 'hand_out.py', skill_copy / 'scripts' / 'hand_out.py')
    done = subprocess.run([sys.executable, '-I', str(skill_copy / 'scripts' / 'hand_out.py'), str(outputs)],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and done.stderr == ''
    assert done.stdout.startswith(f'Handed out {PAGE_NAME} (') and done.stdout.endswith('Checked: unchanged.\n')
    assert (outputs / PAGE_NAME).read_bytes() == (SKILL / PAGE_NAME).read_bytes()


def test_main_without_a_folder_uses_the_outputs_folder_when_it_exists(tmp_path, outputs, monkeypatch, capsys):
    other = tmp_path / 'elsewhere'
    other.mkdir()
    monkeypatch.setattr(hand_out, 'OUTPUTS_FOLDER', outputs)
    monkeypatch.chdir(other)
    assert hand_out.main([]) == 0
    assert capsys.readouterr().out.startswith(f'Handed out {PAGE_NAME} (')
    assert (outputs / PAGE_NAME).read_bytes() == (SKILL / PAGE_NAME).read_bytes()
    assert list(other.iterdir()) == []


def test_main_without_a_folder_falls_back_to_the_working_folder(tmp_path, outputs, monkeypatch, capsys):
    monkeypatch.setattr(hand_out, 'OUTPUTS_FOLDER', tmp_path / 'no-outputs-here')
    monkeypatch.chdir(outputs)
    assert hand_out.main([]) == 0
    assert capsys.readouterr().out.startswith(f'Handed out {PAGE_NAME} (')
    assert (outputs / PAGE_NAME).read_bytes() == (SKILL / PAGE_NAME).read_bytes()


def test_hand_out_refuses_when_the_written_copy_does_not_hash_right(skill_copy, outputs, monkeypatch):
    (outputs / PAGE_NAME).write_bytes(b'old page')
    real_fdopen = hand_out.os.fdopen

    class ShortWriter:
        """The temp file loses its last byte on the way to disk."""
        def __init__(self, handle):
            self.inner = real_fdopen(handle, 'wb')

        def __enter__(self):
            self.inner.__enter__()
            return self

        def __exit__(self, *exc):
            return self.inner.__exit__(*exc)

        def write(self, data):
            return self.inner.write(data[:-1])

        def __getattr__(self, name):
            return getattr(self.inner, name)

    monkeypatch.setattr(hand_out.os, 'fdopen', lambda handle, mode: ShortWriter(handle))
    assert hand_out.hand_out(skill_copy, outputs) == (1, DAMAGED)
    assert (outputs / PAGE_NAME).read_bytes() == b'old page'
    assert [path.name for path in outputs.iterdir()] == [PAGE_NAME]


@pytest.mark.skipif(os.name == 'nt', reason='file modes are POSIX')
def test_the_handed_out_page_gets_the_source_files_ordinary_mode(skill_copy, outputs):
    (skill_copy / PAGE_NAME).chmod(0o644)
    assert hand_out.hand_out(skill_copy, outputs)[0] == 0
    assert (outputs / PAGE_NAME).stat().st_mode & 0o777 == 0o644


# --- check_stand_in ---------------------------------------------------------------------------------------------

WORKBOOK = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
            '{sheets}</sheets></workbook>')
RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels}</Relationships>')
SHEET = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
         '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{rows}</sheetData>'
         '</worksheet>')
SHARED = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">{items}</sst>')
VERSION_TEXT = 'Maker version: 1.0.0'


def cell(reference: str, text: str, kind: str, table: list) -> str:
    text = escape(text)
    if kind == 'shared':
        table.append(text)
        return f'<c r="{reference}" t="s"><v>{len(table) - 1}</v></c>'
    if kind == 'str':
        return f'<c r="{reference}" t="str"><v>{text}</v></c>'
    return f'<c r="{reference}" t="inlineStr"><is><r><t>{text}</t></r></is></c>'


def make_book(path: Path, kind='str', first='_about', a1=MARKER, a2=VERSION_TEXT, extra=None, pad=0,
              about_second=False, sheet_xml=None) -> Path:
    """A tiny workbook: `first` sheet holds A1/A2 in the given cell kind, a second sheet follows."""
    table: list = []
    rows = (f'<row r="1">{cell("A1", a1, kind, table)}</row><row r="2">{cell("A2", a2, kind, table)}</row>')
    sheets = (f'<sheet name="{first}" sheetId="1" r:id="rId1"/><sheet name="Data" sheetId="2" r:id="rId2"/>')
    if about_second:  # Data first (sheet2.xml), `_about` second (sheet1.xml, holding the marker)
        sheets = '<sheet name="Data" sheetId="2" r:id="rId2"/><sheet name="_about" sheetId="1" r:id="rId1"/>'
    rels = ('<Relationship Id="rId1" Type="x" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="x" Target="worksheets/sheet2.xml"/>')
    sheet_text = (sheet_xml if sheet_xml is not None else SHEET.format(rows=rows)) + ' ' * pad
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as book:
        book.writestr('xl/workbook.xml', WORKBOOK.format(sheets=sheets))
        book.writestr('xl/_rels/workbook.xml.rels', RELS.format(rels=rels))
        book.writestr('xl/worksheets/sheet1.xml', sheet_text)
        book.writestr('xl/worksheets/sheet2.xml', SHEET.format(rows='<row r="1"><c r="A1"><v>1</v></c></row>'))
        if table:
            book.writestr('xl/sharedStrings.xml', SHARED.format(items=''.join(f'<si><t>{t}</t></si>' for t in table)))
        for name, data in (extra or {}).items():
            book.writestr(name, data)
    return path


def run_script(path: Path):
    return subprocess.run([sys.executable, '-I', str(SKILL / 'scripts' / 'check_stand_in.py'), str(path)],
                          capture_output=True, text=True, timeout=60)


def assert_refused(path: Path) -> None:
    assert check_stand_in.check(path) == (1, REFUSED)
    done = run_script(path)
    assert done.returncode == 1
    assert done.stdout + done.stderr == REFUSED + '\n'


def test_check_accepts_the_golden_stand_in():
    assert check_stand_in.check(FIXTURES / 'stand-in-golden.xlsx') == (0, 'Stand-in from maker 1.0.0.')
    done = run_script(FIXTURES / 'stand-in-golden.xlsx')
    assert (done.returncode, done.stdout, done.stderr) == (0, 'Stand-in from maker 1.0.0.\n', '')


@pytest.mark.parametrize('kind', ['shared', 'str', 'inline'])
def test_check_accepts_the_marker_as_a_shared_str_or_inline_string(tmp_path, kind):
    book = make_book(tmp_path / 'book.xlsx', kind=kind)
    assert check_stand_in.check(book) == (0, 'Stand-in from maker 1.0.0.')


GENERATOR_SCHEMA = {'version': 1, 'format': 'xlsx', 'sheets': [{'name': 'Clients', 'rows': 3, 'columns': [
    {'name': 'Region', 'kind': 'category', 'distinct': '2-10'},
    {'name': 'Amount', 'kind': 'money', 'decimals': 2, 'magnitude': '100-10k'}]}]}


def test_check_accepts_generator_stand_in(tmp_path):
    """D24: a Pi private run's stand-in, made by the generator itself, passes step 4 and says where it came from."""
    book = privacy_schema.write_stand_in(privacy_schema.validate(GENERATOR_SCHEMA), tmp_path, seed=1)
    assert check_stand_in.check(book) == (0, 'Stand-in from Pi generator 1.0.0.')
    done = run_script(book)
    assert (done.returncode, done.stdout, done.stderr) == (0, 'Stand-in from Pi generator 1.0.0.\n', '')


def test_marker_matches_privacy_schema():
    assert check_stand_in.MARKER == privacy_schema.MARKER


@pytest.mark.parametrize('a2', ['Pi generator version: 1.0', 'pi generator version: 1.0.0',
                                'Pi Generator version: 1.0.0', 'Pi generator version 1.0.0', 'Pi generator version: 12345.0.0',
                                'Pi generator version: 1.0.0 ', 'Maker Pi generator version: 1.0.0',
                                'Pi generator Maker version: 1.0.0'])
def test_check_refuses_a_near_generator_line(tmp_path, a2):
    assert_refused(make_book(tmp_path / 'book.xlsx', a2=a2))


def test_check_refuses_the_planted_file(tmp_path):
    assert_refused(FIXTURES / 'planted.xlsx')


def test_check_refuses_a_text_file_and_an_empty_file_and_a_missing_file(tmp_path):
    text = tmp_path / 'note.xlsx'
    text.write_text('hello, not a zip', 'utf-8')
    empty = tmp_path / 'empty.xlsx'
    empty.write_bytes(b'')
    for path in (text, empty, tmp_path / 'absent.xlsx', tmp_path):
        assert_refused(path)


def test_check_refuses_about_not_first(tmp_path):
    assert_refused(make_book(tmp_path / 'book.xlsx', first='Data2'))


def test_check_refuses_about_second_even_when_it_holds_the_marker(tmp_path):
    assert check_stand_in.check(make_book(tmp_path / 'first.xlsx'))[0] == 0
    assert_refused(make_book(tmp_path / 'second.xlsx', about_second=True))


def test_check_refuses_about_first_with_another_a1(tmp_path):
    assert_refused(make_book(tmp_path / 'book.xlsx', a1='Quarterly figures'))


def test_check_refuses_a_version_that_is_not_three_numbers(tmp_path):
    for a2 in ('Maker version: 1.0', 'Maker version: 1.0.0.0', 'Maker version: <b>x</b>', 'Maker version: 1.0.0\n',
               'Maker version: ' + '9' * 10000, 'Version: 1.0.0', 'Maker version: 1.0.' + '0' * 10000):
        assert_refused(make_book(tmp_path / 'book.xlsx', a2=a2))


def test_check_refuses_a_version_number_over_four_digits_so_no_long_number_is_echoed(tmp_path):
    assert check_stand_in.check(make_book(tmp_path / 'ok.xlsx', a2='Maker version: 9999.10.0')) == (
        0, 'Stand-in from maker 9999.10.0.')
    for a2 in ('Maker version: ' + '4' * 100 + '.0.0', 'Maker version: 1.' + '7' * 5 + '.0',
               'Maker version: 1.0.' + '8' * 60):
        assert_refused(make_book(tmp_path / 'book.xlsx', a2=a2))


def test_check_refuses_a_zip_holding_one_part_name_twice(tmp_path):
    sheet2 = SHEET.format(rows='<row r="1"><c r="A1"><v>1</v></c></row>')
    with pytest.warns(UserWarning, match='Duplicate name'):
        book = make_book(tmp_path / 'twice.xlsx', extra={'xl/worksheets/sheet2.xml': sheet2})
    assert_refused(book)


def test_check_refuses_a_shared_string_index_that_is_negative_or_not_plain_digits(tmp_path):
    items = f'<si><t>{VERSION_TEXT}</t></si><si><t>{MARKER}</t></si>'
    head = SHEET.split('<sheetData>')[0]

    def book_with(a1_index: str, name: str) -> Path:
        rows = (f'<row r="1"><c r="A1" t="s"><v>{a1_index}</v></c></row>'
                '<row r="2"><c r="A2" t="s"><v>0</v></c></row>')
        return make_book(tmp_path / name, sheet_xml=f'{head}<sheetData>{rows}</sheetData></worksheet>',
                         extra={'xl/sharedStrings.xml': SHARED.format(items=items)})

    assert check_stand_in.check(book_with('1', 'ok.xlsx'))[0] == 0
    for index, name in (('-1', 'negative.xlsx'), ('+1', 'plus.xlsx'), (' 1', 'space.xlsx')):
        assert_refused(book_with(index, name))


def test_check_refuses_with_no_arguments_or_two():
    for args in ([], ['a', 'b']):
        done = subprocess.run([sys.executable, '-I', str(SKILL / 'scripts' / 'check_stand_in.py'), *args],
                              capture_output=True, text=True, timeout=60)
        assert (done.returncode, done.stdout + done.stderr) == (1, REFUSED + '\n')


def test_check_reads_a1_from_the_sheet_data_rows_only_and_refuses_a_duplicate(tmp_path):
    good = '<row r="1"><c r="A1" t="str"><v>' + MARKER + '</v></c></row><row r="2"><c r="A2" t="str"><v>'         + VERSION_TEXT + '</v></c></row>'
    wrong = '<row r="1"><c r="A1" t="str"><v>Quarterly figures</v></c></row><row r="2"><c r="A2" t="str"><v>'         + VERSION_TEXT + '</v></c></row>'
    hidden = '<extLst><ext><c r="A1" t="str"><v>' + MARKER + '</v></c></ext></extLst>'
    head = SHEET.split('<sheetData>')[0]
    cases = {
        'extlst-after-wrong': f'{head}<sheetData>{wrong}</sheetData>{hidden}</worksheet>',
        'extlst-only': f'{head}<sheetData><row r="2"><c r="A2" t="str"><v>{VERSION_TEXT}</v></c></row></sheetData>'
                       f'{hidden}</worksheet>',
        'duplicate': f'{head}<sheetData>{good}<row r="1"><c r="A1" t="str"><v>{MARKER}</v></c></row></sheetData>'
                     '</worksheet>',
        'duplicate-wrong-first': f'{head}<sheetData>{wrong}{good}</sheetData></worksheet>',
    }
    for name, xml in cases.items():
        assert_refused(make_book(tmp_path / f'{name}.xlsx', sheet_xml=xml))
    assert check_stand_in.check(make_book(tmp_path / 'ok.xlsx', sheet_xml=f'{head}<sheetData>{good}</sheetData>'
                                          '</worksheet>'))[0] == 0


def test_check_refuses_a_part_declared_over_the_read_cap(tmp_path):
    cap = check_stand_in.MAX_PART_BYTES
    assert cap == 50 * 1024 * 1024
    assert check_stand_in.check(make_book(tmp_path / 'fits.xlsx', pad=1024))[0] == 0
    assert_refused(make_book(tmp_path / 'big.xlsx', pad=cap))


@pytest.mark.parametrize('tag', ['<!DOCTYPE x [<!ENTITY a "b">]>', '<!DOCTYPE foo>', '<!ENTITY x "y">',
                                 '<!doctype x [<!entity a "b">]>'])
def test_check_refuses_a_part_holding_a_doctype_or_entity(tmp_path, tag):
    book = make_book(tmp_path / 'book.xlsx', extra={'xl/styles.xml': f'<?xml version="1.0"?>{tag}<styleSheet/>'})
    assert_refused(book)
    inside = tmp_path / 'inside.xlsx'
    make_book(inside)
    with zipfile.ZipFile(inside) as source, zipfile.ZipFile(tmp_path / 'sheet.xlsx', 'w') as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == 'xl/worksheets/sheet1.xml':
                data = data.replace(b'<worksheet', tag.encode() + b'<worksheet', 1)
            target.writestr(item.filename, data)
    assert_refused(tmp_path / 'sheet.xlsx')


def test_check_refuses_a_part_in_another_encoding(tmp_path):
    book = tmp_path / 'book.xlsx'
    make_book(book)
    with zipfile.ZipFile(book) as source, zipfile.ZipFile(tmp_path / 'wide.xlsx', 'w') as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == 'xl/worksheets/sheet1.xml':
                data = data.decode('utf-8').encode('utf-16')
            target.writestr(item.filename, data)
    assert_refused(tmp_path / 'wide.xlsx')


def test_check_refuses_a_sheet_target_outside_the_zip_and_a_broken_xml_part(tmp_path):
    book = make_book(tmp_path / 'book.xlsx')
    with zipfile.ZipFile(book) as source, zipfile.ZipFile(tmp_path / 'lost.xlsx', 'w') as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename.endswith('workbook.xml.rels'):
                data = data.replace(b'worksheets/sheet1.xml', b'../../secret.xml')
            target.writestr(item.filename, data)
    assert_refused(tmp_path / 'lost.xlsx')
    with zipfile.ZipFile(book) as source, zipfile.ZipFile(tmp_path / 'broken.xlsx', 'w') as target:
        for item in source.infolist():
            data = source.read(item.filename)
            target.writestr(item.filename, b'<worksheet><sheetData>' if item.filename.endswith('sheet1.xml') else data)
    assert_refused(tmp_path / 'broken.xlsx')


# --- packed text ------------------------------------------------------------------------------------------------

def test_packed_scripts_pass_the_ban_check():
    files = {name: (SKILL / 'scripts' / name).read_bytes() for name in ('hand_out.py', 'check_stand_in.py')}
    assert chat_pack.ban_hits(files, []) == []
    for data in files.values():
        assert b'\r' not in data and not data.startswith(b'\xef\xbb\xbf')
