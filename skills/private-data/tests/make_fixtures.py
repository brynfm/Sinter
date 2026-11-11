"""Builds the workbook fixtures (stdlib zip + XML; independent of SheetJS). `python skills/private-data/tests/
make_fixtures.py` writes them to fixtures/; test_fixtures.py proves the committed bytes equal `build()`.

planted.xlsx: a unique marker `PLANTED-<PLACE>-<8 hex>` in every place a stand-in must not copy (spec line 196).
twin-a/twin-b.xlsx: same allowed facts, every data cell different, different row structure (C1).
Deterministic: stored (uncompressed) parts in sorted order, fixed dates, no platform field.
The comment has no VML drawing part: readers take its text from the comments part; nothing opens a fixture in Excel
(Excel may offer to repair it, which is no maker fault)."""
import datetime
import hashlib
import io
import json
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

FIXTURES = Path(__file__).resolve().parent / 'fixtures'
ZIP_DATE = (1980, 1, 1, 0, 0, 0)

MAIN_NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
REL_NS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PACKAGE_REL_NS = 'http://schemas.openxmlformats.org/package/2006/relationships'
XML_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
WORKBOOK_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml'
MACRO_WORKBOOK_TYPE = 'application/vnd.ms-excel.sheet.macroEnabled.main+xml'
CUSTOM_FORMAT_ID = 164
STYLE_CUSTOM, STYLE_DATE = 1, 2  # cellXfs index: 0 general, 1 the planted custom format, 2 builtin 14 (a date)

MARKUP = ('<img src=x onerror=alert(1)>', '<script>alert(1)</script>')


def marker(place: str) -> str:
    return f'PLANTED-{place}-' + hashlib.sha256(b'stand-in fixture:' + place.encode()).hexdigest()[:8]


# Cell: (kind, value[, style]). kind: s text, n number, d date (serial, style date), b bool, e error,
# f formula (value = (formula, cached number)).
@dataclass
class Sheet:
    name: str
    cells: dict = field(default_factory=dict)  # (row, column) -> cell
    state: str = 'visible'
    hidden_rows: set = field(default_factory=set)
    hidden_columns: set = field(default_factory=set)
    merges: list = field(default_factory=list)
    validations: list = field(default_factory=list)  # (range, list formula)
    hyperlinks: list = field(default_factory=list)  # (cell, target)
    comments: list = field(default_factory=list)  # (cell, text)


@dataclass
class Book:
    sheets: list
    date1904: bool = False
    macro: bool = False
    defined_names: list = field(default_factory=list)  # (name, formula)
    author: str = ''
    company: str = ''
    custom: list = field(default_factory=list)  # (name, text)


def letters(column: int) -> str:
    name = ''
    while column:
        column, rest = divmod(column - 1, 26)
        name = chr(65 + rest) + name
    return name


def reference(row: int, column: int) -> str:
    return f'{letters(column)}{row}'


def serial(day: datetime.date, date1904: bool = False) -> int:
    return (day - (datetime.date(1904, 1, 1) if date1904 else datetime.date(1899, 12, 30))).days


def number_text(value) -> str:
    return str(value) if isinstance(value, int) else repr(value)


def cell_xml(row: int, column: int, cell: tuple, strings: dict) -> str:
    kind, value = cell[0], cell[1]
    style = cell[2] if len(cell) > 2 else (STYLE_DATE if kind == 'd' else 0)
    attributes = f'r="{reference(row, column)}"' + (f' s="{style}"' if style else '')
    if kind == 's':
        index = strings.setdefault(value, len(strings))
        return f'<c {attributes} t="s"><v>{index}</v></c>'
    if kind == 'b':
        return f'<c {attributes} t="b"><v>{int(value)}</v></c>'
    if kind == 'e':
        return f'<c {attributes} t="e"><v>{escape(value)}</v></c>'
    if kind == 'f':
        formula, cached = value
        return f'<c {attributes}><f>{escape(formula)}</f><v>{number_text(cached)}</v></c>'
    return f'<c {attributes}><v>{number_text(value)}</v></c>'


def sheet_xml(sheet: Sheet, strings: dict, rels: list) -> str:
    rows = sorted({row for row, column in sheet.cells})
    columns = sorted({column for row, column in sheet.cells})
    parts = [XML_HEAD, f'<worksheet xmlns="{MAIN_NS}" xmlns:r="{REL_NS}">',
             f'<dimension ref="{reference(rows[0], columns[0])}:{reference(rows[-1], columns[-1])}"/>']
    if sheet.hidden_columns:
        parts.append('<cols>' + ''.join(f'<col min="{column}" max="{column}" width="12" hidden="1" customWidth="1"/>'
                                        for column in sorted(sheet.hidden_columns)) + '</cols>')
    parts.append('<sheetData>')
    for row in rows:
        hidden = ' hidden="1"' if row in sheet.hidden_rows else ''
        cells = ''.join(cell_xml(row, column, sheet.cells[(row, column)], strings)
                        for column in sorted(column for r, column in sheet.cells if r == row))
        parts.append(f'<row r="{row}"{hidden}>{cells}</row>')
    parts.append('</sheetData>')
    if sheet.merges:
        parts.append(f'<mergeCells count="{len(sheet.merges)}">'
                     + ''.join(f'<mergeCell ref="{merge}"/>' for merge in sheet.merges) + '</mergeCells>')
    if sheet.validations:
        parts.append(f'<dataValidations count="{len(sheet.validations)}">' + ''.join(
            f'<dataValidation type="list" allowBlank="1" showInputMessage="1" showErrorMessage="1" sqref="{area}">'
            f'<formula1>{escape(formula)}</formula1></dataValidation>' for area, formula in sheet.validations)
            + '</dataValidations>')
    if sheet.hyperlinks:
        links = []
        for cell, target in sheet.hyperlinks:
            rels.append(('hyperlink', target, True))
            links.append(f'<hyperlink ref="{cell}" r:id="rId{len(rels)}"/>')
        parts.append('<hyperlinks>' + ''.join(links) + '</hyperlinks>')
    parts.append('</worksheet>')
    return ''.join(parts)


def comments_xml(sheet: Sheet) -> str:
    listed = ''.join(f'<comment ref="{cell}" authorId="0"><text><r><t>{escape(text)}</t></r></text></comment>'
                     for cell, text in sheet.comments)
    return (f'{XML_HEAD}<comments xmlns="{MAIN_NS}"><authors><author>Reviewer</author></authors>'
            f'<commentList>{listed}</commentList></comments>')


def rels_xml(rels: list) -> str:
    """rels: (type, target, external); a type without '/' is under the officeDocument relationships namespace."""
    items = []
    for number, (kind, target, external) in enumerate(rels, start=1):
        kind = kind if '/' in kind else f'{REL_NS}/{kind}'
        mode = ' TargetMode="External"' if external else ''
        items.append(f'<Relationship Id="rId{number}" Type="{kind}" Target={quoteattr(target)}{mode}/>')
    return f'{XML_HEAD}<Relationships xmlns="{PACKAGE_REL_NS}">' + ''.join(items) + '</Relationships>'


def styles_xml(custom_format: str) -> str:
    formats = (f'<numFmts count="1"><numFmt numFmtId="{CUSTOM_FORMAT_ID}" formatCode={quoteattr(custom_format)}/>'
               '</numFmts>' if custom_format else '')
    custom_id = CUSTOM_FORMAT_ID if custom_format else 0
    return (f'{XML_HEAD}<styleSheet xmlns="{MAIN_NS}">{formats}'
            '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
            '<fills count="2"><fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
            f'<xf numFmtId="{custom_id}" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
            '<xf numFmtId="14" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/></cellXfs>'
            '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')


def parts_of(book: Book, custom_format: str = '') -> dict[str, bytes]:
    parts, strings, overrides = {}, {}, {}
    workbook_rels = []
    sheet_entries = []
    for number, sheet in enumerate(book.sheets, start=1):
        rels = []
        if sheet.comments:
            rels.append(('comments', f'../comments{number}.xml', False))
            parts[f'xl/comments{number}.xml'] = comments_xml(sheet)
            overrides[f'/xl/comments{number}.xml'] = \
                'application/vnd.openxmlformats-officedocument.spreadsheetml.comments+xml'
        parts[f'xl/worksheets/sheet{number}.xml'] = sheet_xml(sheet, strings, rels)
        overrides[f'/xl/worksheets/sheet{number}.xml'] = \
            'application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml'
        if rels:
            parts[f'xl/worksheets/_rels/sheet{number}.xml.rels'] = rels_xml(rels)
        workbook_rels.append(('worksheet', f'worksheets/sheet{number}.xml', False))
        state = f' state="{sheet.state}"' if sheet.state != 'visible' else ''
        sheet_entries.append(f'<sheet name={quoteattr(sheet.name)} sheetId="{number}"{state} r:id="rId{number}"/>')
    workbook_rels.append(('styles', 'styles.xml', False))
    parts['xl/styles.xml'] = styles_xml(custom_format)
    overrides['/xl/styles.xml'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml'
    if strings:
        workbook_rels.append(('sharedStrings', 'sharedStrings.xml', False))
        items = ''.join(f'<si><t xml:space="preserve">{escape(text)}</t></si>' for text in strings)
        uses = sum(1 for sheet in book.sheets for cell in sheet.cells.values() if cell[0] == 's')
        parts['xl/sharedStrings.xml'] = (f'{XML_HEAD}<sst xmlns="{MAIN_NS}" count="{uses}" '
                                         f'uniqueCount="{len(strings)}">{items}</sst>')
        overrides['/xl/sharedStrings.xml'] = \
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml'
    if book.macro:
        workbook_rels.append(('http://schemas.microsoft.com/office/2006/relationships/vbaProject', 'vbaProject.bin',
                              False))
        parts['xl/vbaProject.bin'] = hashlib.sha256(b'stand-in fixture: vba').digest()[:16]
    names = ''.join(f'<definedName name="{name}">{escape(formula)}</definedName>'
                    for name, formula in book.defined_names)
    parts['xl/workbook.xml'] = (
        f'{XML_HEAD}<workbook xmlns="{MAIN_NS}" xmlns:r="{REL_NS}">'
        + ('<workbookPr date1904="1"/>' if book.date1904 else '<workbookPr/>')
        + '<sheets>' + ''.join(sheet_entries) + '</sheets>'
        + (f'<definedNames>{names}</definedNames>' if names else '') + '</workbook>')
    parts['xl/_rels/workbook.xml.rels'] = rels_xml(workbook_rels)
    overrides['/xl/workbook.xml'] = MACRO_WORKBOOK_TYPE if book.macro else WORKBOOK_TYPE
    package_rels = [('officeDocument', 'xl/workbook.xml', False)]
    if book.author:
        package_rels.append((f'{PACKAGE_REL_NS}/metadata/core-properties', 'docProps/core.xml', False))
        parts['docProps/core.xml'] = (
            f'{XML_HEAD}<cp:coreProperties '
            'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f'<dc:creator>{escape(book.author)}</dc:creator><cp:lastModifiedBy>{escape(book.author)}'
            '</cp:lastModifiedBy><dcterms:created xsi:type="dcterms:W3CDTF">2026-01-05T09:00:00Z</dcterms:created>'
            '</cp:coreProperties>')
        overrides['/docProps/core.xml'] = 'application/vnd.openxmlformats-package.core-properties+xml'
    if book.company:
        package_rels.append(('extended-properties', 'docProps/app.xml', False))
        parts['docProps/app.xml'] = (
            f'{XML_HEAD}<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
            f'<Application>Microsoft Excel</Application><Company>{escape(book.company)}</Company></Properties>')
        overrides['/docProps/app.xml'] = 'application/vnd.openxmlformats-officedocument.extended-properties+xml'
    if book.custom:
        package_rels.append(('custom-properties', 'docProps/custom.xml', False))
        properties = ''.join(f'<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="{pid}" '
                             f'name={quoteattr(name)}><vt:lpwstr>{escape(text)}</vt:lpwstr></property>'
                             for pid, (name, text) in enumerate(book.custom, start=2))
        parts['docProps/custom.xml'] = (
            f'{XML_HEAD}<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" '
            f'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">{properties}'
            '</Properties>')
        overrides['/docProps/custom.xml'] = 'application/vnd.openxmlformats-officedocument.custom-properties+xml'
    parts['_rels/.rels'] = rels_xml(package_rels)
    defaults = ('<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                + ('<Default Extension="bin" ContentType="application/vnd.ms-office.vbaProject"/>'
                   if book.macro else ''))
    parts['[Content_Types].xml'] = (
        f'{XML_HEAD}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">{defaults}'
        + ''.join(f'<Override PartName="{name}" ContentType="{kind}"/>' for name, kind in sorted(overrides.items()))
        + '</Types>')
    return {name: data if isinstance(data, bytes) else data.encode('utf-8') for name, data in parts.items()}


def zip_bytes(parts: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_STORED) as archive:
        for name in sorted(parts):
            info = zipfile.ZipInfo(name, date_time=ZIP_DATE)
            info.create_system = 0  # else the platform: Linux and Windows would build different bytes
            info.external_attr = 0
            archive.writestr(info, parts[name])
    return buffer.getvalue()


# --- planted.xlsx ---------------------------------------------------------------------------------------------

PLANTED_ROWS = 60
HEADING_ROW, FIRST_COLUMN = 3, 2  # Sales: headings on row 3 from column B, merged title on row 1
FIRST_NAMES = ('Abernethy', 'Brightwater', 'Calloway', 'Dunmore', 'Ellsworth', 'Fairbrook', 'Glenhaven', 'Hartwell',
               'Ingleby', 'Jessamine')
LAST_NAMES = ('Supplies', 'Holdings', 'Trading', 'Logistics', 'Partners', 'Workshop')
STATUSES = ('Awaiting stock', 'Shipped in full', 'On credit hold')
NOTE_WORDS = ('ring before delivery', 'leave at the back gate', 'invoice the head office', 'pallet needs wrapping',
              'call the site manager', 'second drop on Friday')


def long_heading() -> str:
    heading = marker('LONGHEAD') + ' net sales by region'
    assert len(heading) == 45, len(heading)
    return heading


def planted_sales() -> Sheet:
    sheet = Sheet('Sales')
    title = marker('TITLE') + ' Quarterly sales report'
    heading_names = ['Customer', 'Units', 'Price', 'Order date', 'Paid', 'Check', 'Status', 'Notes',
                     marker('EMAIL') + '@example.com', long_heading(), 'Amount', 'Amount', 'Remarks', 'Internal code']
    last_column = FIRST_COLUMN + len(heading_names) - 1
    sheet.cells[(1, FIRST_COLUMN)] = ('s', title)
    sheet.merges.append(f'{reference(1, FIRST_COLUMN)}:{reference(1, last_column)}')
    sheet.hyperlinks.append((reference(1, FIRST_COLUMN), 'https://example.invalid/report/' + marker('HYPERLINK')))
    for offset, name in enumerate(heading_names):
        sheet.cells[(HEADING_ROW, FIRST_COLUMN + offset)] = ('s', name)
    first_day = datetime.date(2026, 1, 20)
    hidden_row_index = 26
    for i in range(PLANTED_ROWS):
        row = HEADING_ROW + 1 + i
        customer = (marker('HIDDENROW') if i == hidden_row_index
                    else f'{FIRST_NAMES[i % 10]} {LAST_NAMES[i // 10]}')
        if i % 7 == 3:
            check = ('e', '#N/A')
        elif i % 11 == 5:
            check = ('e', '#DIV/0!')
        else:
            check = ('n', (i * 13) % 17)
        status = (('s', STATUSES[i % 3]) if i % 5 < 3 else ('n', i * 3) if i % 5 == 3 else ('b', i % 2 == 0))
        notes = None if i % 5 == 2 else ('s', f'{NOTE_WORDS[i % 6].capitalize()} (order {i + 101})')
        remarks = ('s', MARKUP[i]) if i < len(MARKUP) else ('s', f'Remark on order {i + 101}')
        values = [('s', customer), ('n', (12, 25, 37, 48, 50)[i % 5], STYLE_CUSTOM),
                  ('n', round(10.07 + ((7 * i) % PLANTED_ROWS) * 1.5, 2)),
                  ('d', serial(first_day + datetime.timedelta((i * 2) // 3))), ('b', i % 3 != 0), check, status,
                  notes, ('s', f'buyer{i + 1:02}@example.org'), ('n', i * 100 + 7), ('n', (i * 37) % 90 + 10),
                  ('n', (i * 53) % 70 + 5), remarks, ('s', f'{marker("HIDDENCOL")}-{i + 1:02}')]
        for offset, value in enumerate(values):
            if value is not None:
                sheet.cells[(row, FIRST_COLUMN + offset)] = value
    # Leak proofs on cells a maker reads: a hyperlink on a Customer data cell, a formula (cached number, so the
    # column keeps its type) in an Amount data cell. Same markers as B1 and Q7: a marker may sit in two parts.
    sheet.hyperlinks.append((reference(HEADING_ROW + 5, FIRST_COLUMN),
                             'https://example.invalid/customer/' + marker('HYPERLINK')))
    amount = (HEADING_ROW + 11, FIRST_COLUMN + 10)
    sheet.cells[amount] = ('f', (f"'..\\shared\\[{marker('EXTERNAL')}.xlsx]Data'!$A$2", sheet.cells[amount][1]))
    sheet.hidden_rows.add(HEADING_ROW + 1 + hidden_row_index)
    sheet.hidden_columns.add(last_column)
    # Outside the heading columns: left of the first, right of the last.
    outside = last_column + 2
    sheet.cells[(5, outside)] = ('s', marker('OUTSIDE'))
    sheet.cells[(6, 1)] = ('s', marker('OUTSIDE'))
    sheet.cells[(7, outside)] = ('f', (f"'..\\shared\\[{marker('EXTERNAL')}.xlsx]Data'!$A$1", 42))
    sheet.comments.append((reference(HEADING_ROW + 2, FIRST_COLUMN + 1), marker('COMMENT')))
    status_column = letters(FIRST_COLUMN + 6)
    sheet.validations.append((f'{status_column}{HEADING_ROW + 1}:{status_column}{HEADING_ROW + PLANTED_ROWS}',
                              f'"{marker("VALIDATION")},Shipped,Held"'))
    return sheet


def planted() -> Book:
    targets = Sheet('Targets', {(1, 1): ('s', 'Region'), (1, 2): ('s', 'Target')})
    hidden = Sheet(marker('SHEETNAME'), state='hidden')
    hidden.cells[(1, 1)], hidden.cells[(1, 2)] = ('s', 'Code'), ('s', 'Value')
    for i in range(5):
        hidden.cells[(2 + i, 1)] = ('s', f'{marker("HIDDENSHEET")} item {i + 1}')
        hidden.cells[(2 + i, 2)] = ('n', 1000 + i * 250)
    return Book([planted_sales(), targets, hidden], author=marker('AUTHOR'), company=marker('COMPANY'),
                custom=[('Project', marker('CUSTOMPROP'))],
                defined_names=[('ReportOwner', f'"{marker("DEFNAME")}"')])


PLACES = ('AUTHOR', 'COMPANY', 'CUSTOMPROP', 'COMMENT', 'EXTERNAL', 'DEFNAME', 'HYPERLINK', 'VALIDATION', 'NUMFMT',
          'HIDDENROW', 'HIDDENCOL', 'TITLE', 'SHEETNAME', 'HIDDENSHEET', 'OUTSIDE', 'EMAIL', 'LONGHEAD')


def markers_json(book: Book) -> bytes:
    """markers: every planted marker; texts: each different text value of a data cell (below its sheet's heading
    row; no heading, no sheet name)."""
    heading_rows = {'Sales': HEADING_ROW}
    texts = []
    for sheet in book.sheets:
        for (row, column) in sorted(sheet.cells):
            kind, value = sheet.cells[(row, column)][:2]
            if kind == 's' and row > heading_rows.get(sheet.name, 1) and value not in texts:
                texts.append(value)
    assert all(len(text) >= 8 for text in texts)
    data = {'markers': [marker(place) for place in PLACES], 'texts': texts}
    return (json.dumps(data, indent=2) + '\n').encode('utf-8')


# --- twins ----------------------------------------------------------------------------------------------------

TWIN_ROWS = 40
CUSTOMERS = {'a': ('Harrow Mills', 'Quenby Foods', 'Ashgrove Ltd', 'Pellham & Co', 'Tarrant Bakes', 'Wexcombe Farm',
                   'Orrin Textiles', 'Lindell Paper', 'Morrow Steel', 'Cadwell Inns', 'Brisco Tools', 'Selby Print'),
             'b': ('Yarrow Dairy', 'Kestle Wines', 'Fenwick Glass', 'Rudd Joinery', 'Ulverly Hotel', 'Nashe Motors',
                   'Graveny Farms', 'Holm & Sons', 'Vantry Optics', 'Droxford Ltd', 'Ebbsley Mill', 'Jarrow Paints')}
TWIN_STATUSES = {'a': ('Awaiting stock', 'Shipped in full', 'On credit hold'),
                 'b': ('Back ordered', 'Part shipped', 'Cancelled order')}
TWIN_NOTES = {'a': ('Fragile', 'Two boxes', 'Signed for', 'Left at door', 'Late drop', 'Collect'),
              'b': ('Heavy', 'One pallet', 'No signature', 'Front desk', 'Early drop', 'Courier')}


# Price repeats some values on each side (a different set of rows each), so the row grouping of Price, and of Total
# (twice Price), differs on rows filled on both sides, not only through the empties.
PRICE_CYCLE = {'a': 30, 'b': 29}
REVIEW_CYCLE = {'a': 24, 'b': 25}


def twin_empty(side: str, i: int, name: str, column: int) -> bool:
    """Same count per column on both sides, never the same row."""
    if name == 'Notes':
        return i % 5 == (1 if side == 'a' else 3)  # 20% empty
    if name == 'Total':
        return twin_empty(side, i, 'Price', 3)  # a formula on an empty price stays empty
    return (i + column) % 10 == (3 if side == 'a' else 7)


def twin_orders(side: str) -> Sheet:
    a = side == 'a'
    sheet = Sheet('Orders')
    names = ['Customer', 'Units', 'Price', 'Order date', 'Ship date', 'Paid', 'Check', 'Status', 'Total', 'Notes',
             'Review date']
    for column, name in enumerate(names, start=1):
        sheet.cells[(1, column)] = ('s', name)
    order_day, ship_day, review_day = datetime.date(2026, 1, 10), datetime.date(2026, 4, 6), datetime.date(2026, 1, 20)
    for i in range(TWIN_ROWS):
        row = i + 2
        back = TWIN_ROWS - 1 - i
        price = (round(10.03 + ((7 * i) % PRICE_CYCLE['a']) * 2.2, 2) if a
                 else round(10.07 + ((11 * i + 5) % PRICE_CYCLE['b']) * 2.2, 2))
        if a:
            check = ('e', '#N/A') if (i + 7) % 10 == 5 else ('n', (100, 200, 300)[i % 3])
            phase = i % 4
            status = (('s', TWIN_STATUSES['a'][(i // 4) % 3]) if phase < 2 else
                      ('n', (7, 8)[(i // 4) % 2]) if phase == 2 else ('b', (i // 4) % 2 == 0))
            # Paid: true/false with a text cell on some rows; the twins put the text on different rows
            paid = ('s', 'Pending') if i % 8 == 5 else ('b', i % 3 == 0)
            # Review date: unsorted, with repeats
            review = serial(review_day + datetime.timedelta(2 * ((7 * i) % REVIEW_CYCLE['a'])))
        else:
            check = ('e', '#DIV/0!') if (i + 7) % 10 == 9 else ('n', (150, 250, 350)[(i // 5) % 3])
            phase = i % 4
            status = (('s', TWIN_STATUSES['b'][(i // 4 + 1) % 3]) if phase in (1, 2) else
                      ('b', (i // 4) % 2 == 1) if phase == 0 else ('n', (9, 12)[(i // 4) % 2]))
            paid = ('s', 'Awaiting') if i % 8 == 1 else ('b', i % 3 != 0)
            review = serial(review_day + datetime.timedelta(1 + 2 * min((9 * i + 3) % REVIEW_CYCLE['b'], 22)))
        values = [
            ('s', CUSTOMERS['a'][i % 12] if a else CUSTOMERS['b'][(i // 3) % 12]),
            ('n', (10, 20, 30, 40, 50)[i % 5] if a else (15, 25, 35, 45, 55)[(i // 4) % 5]),
            ('n', price),
            # Dates: a tie every two rows, offset by one row between the twins; 20 different days on both sides.
            ('d', serial(order_day + datetime.timedelta(3 * (i // 2) if a else 3 * min((i + 1) // 2, 19) + 1))),
            ('d', serial(ship_day + datetime.timedelta(3 * (back // 2) if a else 3 * min((back + 1) // 2, 19) + 1))),
            paid,
            check,
            status,
            ('f', (f'ROUND(C{row}*2,2)', round(price * 2, 2))),
            ('s', TWIN_NOTES['a'][i % 6] if a else TWIN_NOTES['b'][(i // 2) % 6]),
            ('d', review),
        ]
        for column, (name, value) in enumerate(zip(names, values), start=1):
            if not twin_empty(side, i, name, column):
                sheet.cells[(row, column)] = value
    return sheet


def twin_archive(side: str) -> Sheet:
    a = side == 'a'
    sheet = Sheet('Archive', state='hidden')
    sheet.cells[(1, 1)], sheet.cells[(1, 2)] = ('s', 'Ref'), ('s', 'Amount')
    for i in range(6):
        if i != (1 if a else 4):
            sheet.cells[(i + 2, 1)] = ('s', ('North ledger', 'South ledger', 'East ledger')[i % 3] if a
                                       else ('Old ledger', 'Spare ledger', 'Loan ledger')[i // 2])
        if i != (2 if a else 0):
            sheet.cells[(i + 2, 2)] = ('n', (5, 8)[i % 2] if a else (6, 9)[(i * 2 // 3) % 2])
    return sheet


def twin(side: str) -> Book:
    return Book([twin_orders(side), twin_archive(side)])


# --- small ones -----------------------------------------------------------------------------------------------

def dates1904() -> Book:
    sheet = Sheet('Dates', {(1, 1): ('s', 'Day')})
    for i in range(10):
        sheet.cells[(i + 2, 1)] = ('d', serial(datetime.date(2026, 2, 24) + datetime.timedelta(i), date1904=True))
    return Book([sheet], date1904=True)


def macro() -> Book:
    sheet = Sheet('Sheet1', {(1, 1): ('s', 'Item'), (1, 2): ('s', 'Qty')})
    for i, (item, quantity) in enumerate((('Bolts', 40), ('Washers', 120), ('Hinges', 8))):
        sheet.cells[(i + 2, 1)], sheet.cells[(i + 2, 2)] = ('s', item), ('n', quantity)
    return Book([sheet], macro=True)


def build() -> dict[str, bytes]:
    """File name -> bytes."""
    book = planted()
    custom_format = f'"{marker("NUMFMT")} "0'
    return {
        'planted.xlsx': zip_bytes(parts_of(book, custom_format)),
        'twin-a.xlsx': zip_bytes(parts_of(twin('a'))),
        'twin-b.xlsx': zip_bytes(parts_of(twin('b'))),
        'macro.xlsm': zip_bytes(parts_of(macro())),
        'dates1904.xlsx': zip_bytes(parts_of(dates1904())),
        'markers.json': markers_json(book),
    }


def main() -> int:
    built = build()  # every file computed before any is written
    FIXTURES.mkdir(exist_ok=True)
    for name, data in built.items():
        (FIXTURES / name).write_bytes(data)
    print(f'wrote {len(built)} files to {FIXTURES.name}/')
    return 0


if __name__ == '__main__':
    sys.exit(main())
