"""docx_text.py: a DOCX's body as text, stdlib only; headings marked, tables as rows."""
import subprocess
import sys
import zipfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / 'skill' / 'docx_text.py'
NAMESPACE = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'


def paragraph(text: str, style: str = '') -> str:
    properties = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ''
    return f'<w:p>{properties}<w:r><w:t>{text}</w:t></w:r></w:p>'


def cell(text: str) -> str:
    return f'<w:tc>{paragraph(text)}</w:tc>'


def write_docx(path: Path, body: str) -> Path:
    document = f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{NAMESPACE}"><w:body>{body}</w:body></w:document>'
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('[Content_Types].xml', '<Types/>')
        archive.writestr('word/document.xml', document)
    return path


def run(path: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), str(path)], capture_output=True, text=True, encoding='utf-8',
                          timeout=30)


def test_headings_paragraphs_and_tables_print_in_order(tmp_path):
    table = f'<w:tbl><w:tr>{cell("Name")}{cell("Role")}</w:tr><w:tr>{cell("Ana")}{cell("Hero")}</w:tr></w:tbl>'
    body = (paragraph('Pitch', 'Heading1') + paragraph('A small game.') + paragraph('Cast', 'Heading2') + table
            + '<w:p><w:r><w:t xml:space="preserve">Split </w:t></w:r><w:r><w:t>run</w:t></w:r></w:p>')
    result = run(write_docx(tmp_path / 'design.docx', body))
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ['# Pitch', 'A small game.', '## Cast', 'Name | Role', 'Ana | Hero',
                                          'Split run']


def test_a_title_style_is_a_top_heading_and_empty_paragraphs_are_skipped(tmp_path):
    body = paragraph('My Game', 'Title') + '<w:p/>' + paragraph('Text')
    result = run(write_docx(tmp_path / 'design.docx', body))
    assert result.stdout.splitlines() == ['# My Game', 'Text']


def test_a_file_that_is_not_a_docx_exits_2_with_one_line(tmp_path):
    plain = tmp_path / 'notes.docx'
    plain.write_text('not a zip', encoding='utf-8')
    other_zip = tmp_path / 'other.docx'
    with zipfile.ZipFile(other_zip, 'w') as archive:
        archive.writestr('readme.txt', 'no document part')
    for path in (plain, other_zip, tmp_path / 'missing.docx'):
        result = run(path)
        assert result.returncode == 2 and result.stdout == ''
        assert len(result.stderr.strip().splitlines()) == 1, result.stderr
