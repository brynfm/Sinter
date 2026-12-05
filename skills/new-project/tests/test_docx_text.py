"""docx_text.py: a DOCX's body as text, stdlib only; headings marked, tables as rows."""
import importlib.util
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / 'skill' / 'docx_text.py'
NAMESPACE = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
COMPATIBILITY = 'http://schemas.openxmlformats.org/markup-compatibility/2006'


def paragraph(text: str, style: str = '') -> str:
    properties = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ''
    return f'<w:p>{properties}<w:r><w:t>{text}</w:t></w:r></w:p>'


def cell(content: str) -> str:
    return f'<w:tc>{content if content.startswith("<") else paragraph(content)}</w:tc>'


def table(*rows: tuple[str, ...]) -> str:
    return '<w:tbl>' + ''.join('<w:tr>' + ''.join(cell(text) for text in row) + '</w:tr>' for row in rows) + '</w:tbl>'


def document_xml(body: str, prolog: str = '') -> str:
    return (f'<?xml version="1.0" encoding="UTF-8"?>{prolog}<w:document xmlns:w="{NAMESPACE}" '
            f'xmlns:mc="{COMPATIBILITY}"><w:body>{body}</w:body></w:document>')


def write_docx(path: Path, body: str, styles: str = '', prolog: str = '',
               compression: int = zipfile.ZIP_STORED) -> Path:
    with zipfile.ZipFile(path, 'w', compression) as archive:
        archive.writestr('[Content_Types].xml', '<Types/>')
        archive.writestr('word/document.xml', document_xml(body, prolog))
        if styles:
            archive.writestr('word/styles.xml', f'<w:styles xmlns:w="{NAMESPACE}">{styles}</w:styles>')
    return path


def run(path: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), str(path)], capture_output=True, text=True, encoding='utf-8',
                          timeout=30)


def lines_of(path: Path) -> list[str]:
    result = run(path)
    assert result.returncode == 0, result.stderr
    return result.stdout.splitlines()


def refused(result: subprocess.CompletedProcess) -> bool:
    return result.returncode == 2 and result.stdout == '' and len(result.stderr.strip().splitlines()) == 1


def test_headings_paragraphs_and_tables_print_in_order(tmp_path):
    body = (paragraph('Pitch', 'Heading1') + paragraph('A small game.') + paragraph('Cast', 'Heading2')
            + table(('Name', 'Role'), ('Ana', 'Hero'))
            + '<w:p><w:r><w:t xml:space="preserve">Split </w:t></w:r><w:r><w:t>run</w:t></w:r></w:p>')
    assert lines_of(write_docx(tmp_path / 'design.docx', body)) == ['# Pitch', 'A small game.', '## Cast',
                                                                     'Name | Role', 'Ana | Hero', 'Split run']


def test_a_title_style_is_a_top_heading_and_empty_paragraphs_are_skipped(tmp_path):
    body = paragraph('My Game', 'Title') + '<w:p/>' + paragraph('Text')
    assert lines_of(write_docx(tmp_path / 'design.docx', body)) == ['# My Game', 'Text']


def test_a_tab_and_a_break_keep_the_words_apart(tmp_path):
    body = '<w:p><w:r><w:t>A</w:t><w:tab/><w:t>B</w:t><w:br/><w:t>C</w:t></w:r></w:p>'
    assert lines_of(write_docx(tmp_path / 'design.docx', body)) == ['A\tB C']


def test_a_content_control_block_prints_its_paragraphs_and_tables(tmp_path):
    body = f'<w:sdt><w:sdtContent>{paragraph("Contents", "Heading1")}{table(("a", "b"))}</w:sdtContent></w:sdt>'
    assert lines_of(write_docx(tmp_path / 'design.docx', body)) == ['# Contents', 'a | b']


def test_a_nested_table_stays_inside_its_cell(tmp_path):
    inner = table(('x', 'y'), ('z', 'w'))
    body = table(('Outer', paragraph('Grid') + inner))
    assert lines_of(write_docx(tmp_path / 'design.docx', body)) == ['Outer | Grid x / y; z / w']


def test_a_localized_heading_style_id_is_named_by_styles_xml(tmp_path):
    # a German Word writes the style id 'berschrift1' for the style named 'heading 1'
    styles = ('<w:style w:type="paragraph" w:styleId="berschrift1"><w:name w:val="heading 1"/></w:style>'
              '<w:style w:type="paragraph" w:styleId="Titel"><w:name w:val="Title"/></w:style>')
    body = paragraph('Spiel', 'Titel') + paragraph('Idee', 'berschrift1') + paragraph('Text')
    assert lines_of(write_docx(tmp_path / 'design.docx', body, styles)) == ['# Spiel', '# Idee', 'Text']


def test_alternate_content_prints_its_text_once(tmp_path):
    run_text = ('<w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:t>Box text</w:t></mc:Choice>'
                '<mc:Fallback><w:t>Box text</w:t></mc:Fallback></mc:AlternateContent></w:r>')
    assert lines_of(write_docx(tmp_path / 'design.docx', f'<w:p>{run_text}</w:p>')) == ['Box text']


def test_a_doctype_is_refused_so_no_entity_expands(tmp_path):
    prolog = '<!DOCTYPE w:document [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]>'
    assert refused(run(write_docx(tmp_path / 'bomb.docx', paragraph('&b;'), prolog=prolog)))


def test_a_file_that_is_not_a_docx_exits_2_with_one_line(tmp_path):
    plain = tmp_path / 'notes.docx'
    plain.write_text('not a zip', encoding='utf-8')
    other_zip = tmp_path / 'other.docx'
    with zipfile.ZipFile(other_zip, 'w') as archive:
        archive.writestr('readme.txt', 'no document part')
    for path in (plain, other_zip, tmp_path / 'missing.docx'):
        assert refused(run(path)), path.name


def patch_entry_headers(path: Path, local: tuple[int, bytes], central: tuple[int, bytes]) -> None:
    """Overwrite a field in every local and central header: (offset in the header, new bytes)."""
    data = bytearray(path.read_bytes())
    for signature, (offset, value) in ((b'PK\x03\x04', local), (b'PK\x01\x02', central)):
        start = data.find(signature)
        while start != -1:
            data[start + offset:start + offset + len(value)] = value
            start = data.find(signature, start + 4)
    path.write_bytes(bytes(data))


def corrupt_deflate(path: Path) -> None:
    """Garble document.xml's compressed bytes: the local header is 30 bytes plus the name and extra field."""
    data = bytearray(path.read_bytes())
    header = data.find(b'PK\x03\x04')
    while data[header + 30:header + 30 + len(b'word/document.xml')] != b'word/document.xml':
        header = data.find(b'PK\x03\x04', header + 4)
        assert header != -1
    name_length, extra_length = struct.unpack('<HH', data[header + 26:header + 30])
    start = header + 30 + name_length + extra_length
    data[start:start + 8] = b'\xff' * 8
    path.write_bytes(bytes(data))


@pytest.mark.parametrize('damage', ['encrypted', 'unknown compression', 'bad deflate stream'])
def test_an_unreadable_document_part_exits_2_with_one_line(tmp_path, damage):
    path = write_docx(tmp_path / 'damaged.docx', paragraph('Text'),
                      compression=zipfile.ZIP_DEFLATED if damage == 'bad deflate stream' else zipfile.ZIP_STORED)
    if damage == 'encrypted':  # general purpose flag bit 0
        patch_entry_headers(path, (6, b'\x01\x00'), (8, b'\x01\x00'))
    elif damage == 'unknown compression':
        patch_entry_headers(path, (8, b'\x63\x00'), (10, b'\x63\x00'))
    else:
        corrupt_deflate(path)
    assert refused(run(path)), damage


def load_script():
    spec = importlib.util.spec_from_file_location('docx_text', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_document_part_over_the_size_cap_is_refused_before_reading(tmp_path, monkeypatch, capsys):
    script = load_script()
    monkeypatch.setattr(script, 'MAX_DOCUMENT_BYTES', 64)
    assert script.main([str(write_docx(tmp_path / 'big.docx', paragraph('x' * 100)))]) == 2
    captured = capsys.readouterr()
    assert captured.out == '' and len(captured.err.strip().splitlines()) == 1 and 'MB' in captured.err
