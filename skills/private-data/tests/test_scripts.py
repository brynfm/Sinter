"""hand_out.py and check_stand_in.py: the page leaves the skill only when its sha256 holds; only a marked stand-in opens."""

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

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
from cidelib import chat_pack  # noqa: E402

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


def test_hand_out_script_defaults_to_the_working_folder(skill_copy, outputs):
    (skill_copy / 'scripts').mkdir(exist_ok=True)
    shutil.copy(SKILL / 'scripts' / 'hand_out.py', skill_copy / 'scripts' / 'hand_out.py')
    done = subprocess.run([sys.executable, '-I', str(skill_copy / 'scripts' / 'hand_out.py')],
                          capture_output=True, text=True, timeout=60, cwd=outputs)
    expected = Path('/mnt/user-data/outputs') if Path('/mnt/user-data/outputs').is_dir() else outputs
    assert done.returncode == 0
    assert (expected / PAGE_NAME).read_bytes() == (SKILL / PAGE_NAME).read_bytes()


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
    if kind == 'shared':
        table.append(text)
        return f'<c r="{reference}" t="s"><v>{len(table) - 1}</v></c>'
    if kind == 'str':
        return f'<c r="{reference}" t="str"><v>{text}</v></c>'
    return f'<c r="{reference}" t="inlineStr"><is><r><t>{text}</t></r></is></c>'


def make_book(path: Path, kind='str', first='_about', a1=MARKER, a2=VERSION_TEXT, extra=None, pad=0) -> Path:
    """A tiny workbook: `first` sheet holds A1/A2 in the given cell kind, a second sheet follows."""
    table: list = []
    rows = (f'<row r="1">{cell("A1", a1, kind, table)}</row><row r="2">{cell("A2", a2, kind, table)}</row>')
    sheets = (f'<sheet name="{first}" sheetId="1" r:id="rId1"/><sheet name="Data" sheetId="2" r:id="rId2"/>')
    rels = ('<Relationship Id="rId1" Type="x" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="x" Target="worksheets/sheet2.xml"/>')
    sheet_text = SHEET.format(rows=rows) + ' ' * pad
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


def test_check_refuses_about_first_with_another_a1(tmp_path):
    assert_refused(make_book(tmp_path / 'book.xlsx', a1='Quarterly figures'))


def test_check_refuses_a_version_that_is_not_three_numbers(tmp_path):
    for a2 in ('Maker version: 1.0', 'Maker version: 1.0.0.0', 'Maker version: <b>x</b>', 'Maker version: 1.0.0\n',
               'Maker version: ' + '9' * 10000, 'Version: 1.0.0'):
        assert_refused(make_book(tmp_path / 'book.xlsx', a2=a2))


def test_check_refuses_with_no_arguments_or_two():
    for args in ([], ['a', 'b']):
        done = subprocess.run([sys.executable, '-I', str(SKILL / 'scripts' / 'check_stand_in.py'), *args],
                              capture_output=True, text=True, timeout=60)
        assert (done.returncode, done.stdout + done.stderr) == (1, REFUSED + '\n')


def test_check_refuses_a_part_declared_over_the_read_cap(tmp_path):
    cap = check_stand_in.MAX_PART_BYTES
    assert cap == 50 * 1024 * 1024
    assert check_stand_in.check(make_book(tmp_path / 'fits.xlsx', pad=1024))[0] == 0
    assert_refused(make_book(tmp_path / 'big.xlsx', pad=cap))


@pytest.mark.parametrize('tag', ['<!DOCTYPE foo>', '<!ENTITY x "y">', '<!doctype foo>'])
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
