"""j277 Task 13 (spec D23 l.358-372; plan P6, PF12): code-made output of a Pi private run.

The worker returns only `schema.json`: sheet + column names, a kind per column, enum shape bands, row counts.
`validate` keeps it only when every field fits its declared shape: names fit the name shape (length bounds, charset,
digit-run and word caps), every other field is an enum value or a bounded count; anything else -> `SchemaRefused`
with an enum reason, no schema text. `headers` = the validated schema re-serialised (D4 name scan when lists exist);
`stand-in` = a workbook whose every value code generates from the schema (seeded); `result_status` = exit code, output
names + sizes, row counts per sheet, an error class enum.
Residual (spec l.363, PF12): a real name that fits a name field's shape (a person's name as a column header) passes
`validate`; only the lists' scan in `write_headers` catches it, and only for names on the lists.
"""
from __future__ import annotations

import csv
import io
import json
import os
import random
import re
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from privacy_scan import Lists, matcher, scan_text

KINDS = ('text', 'number', 'date', 'money', 'category', 'id', 'empty')
FORMATS = ('csv', 'xlsx')
SCHEMA_VERSION = 1
# band enums: value -> bounds the generator draws from
LENGTH_BANDS = {'1-4': (1, 4), '5-12': (5, 12), '13-40': (13, 40), '41-200': (41, 200)}  # characters per value
DECIMALS = (0, 1, 2, 3, 4)
MAGNITUDE_BANDS = {'0-1': (0, 1), '1-100': (1, 100), '100-10k': (100, 10_000), '10k-1m': (10_000, 1_000_000),
                   '1m+': (1_000_000, 1_000_000_000)}  # size of the numbers, sign left out
DISTINCT_BANDS = {'1': (1, 1), '2-10': (2, 10), '11-100': (11, 100), '101+': (101, 1000)}  # different values
EMPTY_BANDS = {'none': 0.0, 'under-10%': 0.05, '10-50%': 0.3, 'over-50%': 0.75}  # share of empty cells
BAND_KEYS = ('length', 'decimals', 'magnitude', 'distinct', 'empty')
DEFAULTS: dict[str, Any] = {'length': '5-12', 'decimals': 0, 'magnitude': '1-100', 'distinct': None, 'empty': 'none'}
KIND_DEFAULTS: dict[str, dict[str, Any]] = {'money': {'decimals': 2}, 'category': {'distinct': '2-10'}}

# PF12 name shape: a value outside it is refused (a sentence, an address, an email, an account number)
SHEET_NAME_CHARS = (1, 31)  # Excel's sheet-name bounds
COLUMN_NAME_CHARS = (0, 64)  # 0: a blank header is a real sheet's shape
NAME_MAX_WORDS = 6
NAME_MAX_DIGIT_RUN = 4  # a year fits; a phone, account or card number does not
NAME_PUNCTUATION = frozenset(' _-.()#%&+/')
SHEET_PUNCTUATION = NAME_PUNCTUATION - {'/'}  # Excel refuses `/` in a sheet name
RESERVED_SHEETS = ('_about', 'history')  # case-folded: the marker sheet; Excel's reserved name
MAX_SHEETS = 64
MAX_COLUMNS = 1024
MAX_ROWS = 1_048_576  # Excel's row limit
DIGIT_RUN = re.compile(r'[0-9]+')

REFUSALS = ('not-an-object', 'unknown-key', 'missing-key', 'out-of-enum', 'bad-count', 'name-shape',
            'duplicate-sheet', 'names-found')  # SchemaRefused.reason: code-chosen, never schema text

STAND_IN_ROWS_CAP = 200  # data rows per stand-in sheet: shape, not size
STAND_IN_FILE = 'stand-in.xlsx'
HEADERS_FILE = 'headers.json'
MARKER = 'stand-in-maker format 1'  # copy of check_stand_in.MARKER (private-data skill, not importable here; T16 pins)
GENERATOR_VERSION_LINE = 'Pi generator version: 1.0.0'  # _about A2 (P6)
ABOUT_LINES = ('Made by a Pi private run from a schema of the file.',
               'Every value is generated; none is read from the file.')
TEXT_LETTERS = 'bcdfghjklmnpqrstvwxz'  # no vowels: a made value never reads as a word or a name
DATE_RANGE = (date(1990, 1, 1), date(2029, 12, 31))
EXCEL_EPOCH = date(1899, 12, 30)
ID_PREFIX = 'SI-'
STYLE_DATE, STYLE_MONEY = 1, 2  # cellXfs index in STYLES

# result status
ERROR_CLASSES = ('none', 'test-failed', 'no-output', 'output-cap', 'unreadable-output')
OUTPUT_FILES_MAX = 200
OUTPUT_PATH_DEPTH = 4
OUTPUT_PATH_CHARS = (1, 200)
OUTPUT_SEGMENT_CHARS = (1, 64)
OUTPUT_READ_MAX = 50 * 1024 * 1024  # bytes read from one output (csv, one xlsx part) to count rows
OUTPUT_PARTS_MAX = 2000

MAIN_NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
REL_NS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PACKAGE_REL_NS = 'http://schemas.openxmlformats.org/package/2006/relationships'


class SchemaRefused(Exception):
    """A schema not handed over: `reason` is one of REFUSALS; the message is the reason alone."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Column:
    name: str
    kind: str
    length: str
    decimals: int
    magnitude: str
    distinct: str | None
    empty: str


@dataclass(frozen=True)
class Sheet:
    name: str
    rows: int
    columns: tuple[Column, ...]


@dataclass(frozen=True)
class Schema:
    format: str
    sheets: tuple[Sheet, ...]

    def as_json(self) -> dict[str, Any]:
        return {'version': SCHEMA_VERSION, 'format': self.format, 'sheets': [
            {'name': sheet.name, 'rows': sheet.rows, 'columns': [
                {'name': column.name, 'kind': column.kind, **{key: getattr(column, key) for key in BAND_KEYS}}
                for column in sheet.columns]} for sheet in self.sheets]}


# -- prompt ------------------------------------------------------------------------------------------------------------

def _listed(values: Any) -> str:
    return ', '.join(str(value) for value in values)


SCHEMA_PROMPT = f"""Describe the file's shape, never its values. Write one file, `schema.json`, in the current folder:
a JSON object with exactly these keys:
- "version": {SCHEMA_VERSION}
- "format": one of {_listed(FORMATS)}
- "sheets": a list, one entry per sheet in file order (a csv file: one entry, any short name). Each entry has
  "name" (the sheet name as the file has it), "rows" (data rows, header row left out, 0 to {MAX_ROWS}) and "columns".
- "columns": a list in file order; each column has "name" (its header text) and "kind", one of {_listed(KINDS)};
  optional bands, each one value from its list:
  - "length" (characters per text value): one of {_listed(LENGTH_BANDS)}
  - "decimals" (number or money): one of {_listed(DECIMALS)}
  - "magnitude" (size of a number or money value): one of {_listed(MAGNITUDE_BANDS)}
  - "distinct" (how many different values): one of {_listed(DISTINCT_BANDS)}
  - "empty" (share of empty cells): one of {_listed(EMPTY_BANDS)}
Sheet and column names are the only text. Names: up to {SHEET_NAME_CHARS[1]} characters (sheet) or
{COLUMN_NAME_CHARS[1]} (column); letters, digits, spaces and {''.join(sorted(NAME_PUNCTUATION - {' '}))} only; at
most {NAME_MAX_WORDS} words. Any other key, any value outside its list, or any text from a cell refuses the whole run.
When the task asks for a result: write its output files under `out/` and nothing else anywhere.
"""


# -- validate ----------------------------------------------------------------------------------------------------------

def _object(raw: object, required: tuple[str, ...], optional: tuple[str, ...] = ()) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise SchemaRefused('not-an-object')
    if any(key not in (*required, *optional) for key in raw):
        raise SchemaRefused('unknown-key')
    if any(key not in raw for key in required):
        raise SchemaRefused('missing-key')
    return raw


def _enum(value: object, allowed: Any) -> Any:
    if isinstance(value, bool) or not isinstance(value, (str, int)) or value not in allowed:
        raise SchemaRefused('out-of-enum')
    return value


def _count(value: object, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise SchemaRefused('bad-count')
    return value


def fits_name(text: object, bounds: tuple[int, int], punctuation: frozenset[str]) -> bool:
    """PF12 name shape: within `bounds` characters, letters (any script), digits, `punctuation` only, at most
    NAME_MAX_WORDS words, no digit run past NAME_MAX_DIGIT_RUN."""
    if not isinstance(text, str) or not bounds[0] <= len(text) <= bounds[1]:
        return False
    if any(not (char.isalpha() or char in '0123456789' or char in punctuation) for char in text):
        return False
    if len(text.split()) > NAME_MAX_WORDS:
        return False
    return all(len(run) <= NAME_MAX_DIGIT_RUN for run in DIGIT_RUN.findall(text))


def _column(raw: object) -> Column:
    given = _object(raw, ('name', 'kind'), BAND_KEYS)
    if not fits_name(given['name'], COLUMN_NAME_CHARS, NAME_PUNCTUATION):
        raise SchemaRefused('name-shape')
    kind = _enum(given['kind'], KINDS)
    bands = {**DEFAULTS, **KIND_DEFAULTS.get(kind, {})}
    enums = {'length': LENGTH_BANDS, 'decimals': DECIMALS, 'magnitude': MAGNITUDE_BANDS, 'distinct': DISTINCT_BANDS,
             'empty': EMPTY_BANDS}
    for key in BAND_KEYS:
        if key in given:
            bands[key] = _enum(given[key], enums[key])
    return Column(given['name'], kind, **bands)


def _sheet(raw: object) -> Sheet:
    given = _object(raw, ('name', 'rows', 'columns'))
    name = given['name']
    if not fits_name(name, SHEET_NAME_CHARS, SHEET_PUNCTUATION) or name.casefold() in RESERVED_SHEETS:
        raise SchemaRefused('name-shape')
    columns = given['columns']
    if not isinstance(columns, list):
        raise SchemaRefused('not-an-object')
    _count(len(columns), 0, MAX_COLUMNS)
    return Sheet(name, _count(given['rows'], 0, MAX_ROWS), tuple(_column(column) for column in columns))


def validate(raw: object) -> Schema:
    """The schema when every field fits its shape (PF12), else SchemaRefused."""
    given = _object(raw, ('version', 'format', 'sheets'))
    _enum(given['version'], (SCHEMA_VERSION,))
    file_format = _enum(given['format'], FORMATS)
    sheets = given['sheets']
    if not isinstance(sheets, list):
        raise SchemaRefused('not-an-object')
    _count(len(sheets), 1, MAX_SHEETS)
    validated = tuple(_sheet(sheet) for sheet in sheets)
    if len({sheet.name.casefold() for sheet in validated}) != len(validated):
        raise SchemaRefused('duplicate-sheet')
    return Schema(file_format, validated)


# -- writing -----------------------------------------------------------------------------------------------------------

def _replace_with(target: Path, data: bytes) -> None:
    """Whole file at once: temp file in the folder, then replace."""
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=target.parent, prefix='.' + target.name, suffix='.tmp')
    try:
        with os.fdopen(handle, 'wb') as stream:
            stream.write(data)
        os.replace(temporary, target)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def write_headers(schema: Schema, out: Path, lists: Lists | None) -> Path:
    """`<out>/headers.json` = the validated schema; with lists, a listed name or key in it -> SchemaRefused
    ('names-found'), nothing written."""
    data = (json.dumps(schema.as_json(), indent=2, ensure_ascii=False) + '\n').encode('utf-8')
    if lists is not None and scan_text(HEADERS_FILE, data, matcher(lists), ()):
        raise SchemaRefused('names-found')
    target = out / HEADERS_FILE
    _replace_with(target, data)
    return target


def _letters(number: int) -> str:
    """1 -> A, 26 -> Z, 27 -> AA: column letters, category labels."""
    text = ''
    while number:
        number, rest = divmod(number - 1, 26)
        text = chr(ord('A') + rest) + text
    return text


Cell = str | float | int | tuple[int, int] | None  # (value, style) for a date or money number


def _text(rng: random.Random, length: str) -> str:
    low, high = LENGTH_BANDS[length]
    letters = ''.join(rng.choice(TEXT_LETTERS) for _ in range(rng.randint(low, high)))
    return ' '.join(letters[start:start + 8] for start in range(0, len(letters), 8))


def _number(rng: random.Random, column: Column) -> float | int:
    low, high = MAGNITUDE_BANDS[column.magnitude]
    value = round(rng.uniform(low, high), column.decimals)
    return int(value) if column.decimals == 0 else value


def _values(rng: random.Random, column: Column, rows: int) -> list[Any]:
    """Every cell of one column, made from its kind and bands only."""
    pool: list[Any] | None = None
    if column.distinct is not None and column.kind in ('text', 'category'):
        low, high = DISTINCT_BANDS[column.distinct]
        size = max(1, min(rng.randint(low, high), rows or 1))
        if column.kind == 'category':
            pool = [f'Category {_letters(number)}' for number in range(1, size + 1)]
        else:
            made: dict[str, None] = {}
            while len(made) < size:
                made[_text(rng, column.length)] = None
            pool = list(made)
    id_start = rng.randrange(1, 9_000_000)
    empty_share = EMPTY_BANDS[column.empty]
    cells: list[Any] = []
    for index in range(rows):
        if column.kind == 'empty' or rng.random() < empty_share:
            cells.append(None)
        elif pool is not None:
            cells.append(rng.choice(pool))
        elif column.kind == 'text':
            cells.append(_text(rng, column.length))
        elif column.kind == 'number':
            cells.append(_number(rng, column))
        elif column.kind == 'money':
            cells.append((_number(rng, column), STYLE_MONEY))
        elif column.kind == 'date':
            span = (DATE_RANGE[1] - DATE_RANGE[0]).days
            cells.append(((DATE_RANGE[0] - EXCEL_EPOCH).days + rng.randint(0, span), STYLE_DATE))
        elif column.kind == 'id':
            cells.append(f'{ID_PREFIX}{id_start + index:07d}')
        else:  # category with no distinct band cannot happen (KIND_DEFAULTS)
            cells.append(None)
    return cells


def _cell_xml(reference: str, value: Any) -> str:
    if value is None:
        return ''
    if isinstance(value, str):
        return f'<c r="{reference}" t="inlineStr"><is><t xml:space="preserve">{escape(value)}</t></is></c>'
    number, style = value if isinstance(value, tuple) else (value, 0)
    shown = repr(number) if isinstance(number, float) else str(number)
    styled = f' s="{style}"' if style else ''
    return f'<c r="{reference}"{styled}><v>{shown}</v></c>'


def _sheet_xml(rows: list[list[Any]]) -> str:
    body = []
    for number, row in enumerate(rows, 1):
        cells = ''.join(_cell_xml(f'{_letters(index)}{number}', value) for index, value in enumerate(row, 1))
        if cells:
            body.append(f'<row r="{number}">{cells}</row>')
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<worksheet xmlns="{MAIN_NS}"><sheetData>'
            + ''.join(body) + '</sheetData></worksheet>')


STYLES = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<styleSheet xmlns="{MAIN_NS}">'
          '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
          '<fills count="2"><fill><patternFill patternType="none"/></fill>'
          '<fill><patternFill patternType="gray125"/></fill></fills>'
          '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
          '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
          '<cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
          '<xf numFmtId="14" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
          '<xf numFmtId="4" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/></cellXfs>'
          '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')


def _workbook(sheets: list[tuple[str, list[list[Any]]]]) -> bytes:
    """A minimal xlsx (stdlib zip + XML): inline strings, one styles part; sheets in the given order."""
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    sheet_type = 'application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml'
    overrides = ''.join(f'<Override PartName="/xl/worksheets/sheet{number}.xml" ContentType="{sheet_type}"/>'
                        for number in range(1, len(sheets) + 1))
    content_types = (
        f'{head}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        f'{overrides}</Types>')
    package_rels = (f'{head}<Relationships xmlns="{PACKAGE_REL_NS}"><Relationship Id="rId1" '
                    f'Type="{REL_NS}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
    sheet_entries = ''.join(f'<sheet name={quoteattr(name)} sheetId="{number}" r:id="rId{number}"/>'
                            for number, (name, _) in enumerate(sheets, 1))
    workbook = f'{head}<workbook xmlns="{MAIN_NS}" xmlns:r="{REL_NS}"><sheets>{sheet_entries}</sheets></workbook>'
    relations = ''.join(f'<Relationship Id="rId{number}" Type="{REL_NS}/worksheet" '
                        f'Target="worksheets/sheet{number}.xml"/>' for number in range(1, len(sheets) + 1))
    relations += f'<Relationship Id="rId{len(sheets) + 1}" Type="{REL_NS}/styles" Target="styles.xml"/>'
    workbook_rels = f'{head}<Relationships xmlns="{PACKAGE_REL_NS}">{relations}</Relationships>'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as book:
        book.writestr('[Content_Types].xml', content_types)
        book.writestr('_rels/.rels', package_rels)
        book.writestr('xl/workbook.xml', workbook)
        book.writestr('xl/_rels/workbook.xml.rels', workbook_rels)
        book.writestr('xl/styles.xml', STYLES)
        for number, (_, rows) in enumerate(sheets, 1):
            book.writestr(f'xl/worksheets/sheet{number}.xml', _sheet_xml(rows))
    return buffer.getvalue()


def write_stand_in(schema: Schema, out: Path, seed: int) -> Path:
    """`<out>/stand-in.xlsx`: `_about` first (MARKER, GENERATOR_VERSION_LINE), then each sheet: header row = column
    names, up to STAND_IN_ROWS_CAP rows of generated values. Same schema + seed -> same cells."""
    rng = random.Random(seed)
    sheets: list[tuple[str, list[list[Any]]]] = [('_about', [[MARKER], [GENERATOR_VERSION_LINE],
                                                             *([line] for line in ABOUT_LINES)])]
    for sheet in schema.sheets:
        rows = min(sheet.rows, STAND_IN_ROWS_CAP)
        columns = [_values(rng, column, rows) for column in sheet.columns]
        header = [column.name or None for column in sheet.columns]
        sheets.append((sheet.name, [header, *([cells[index] for cells in columns] for index in range(rows))]))
    target = out / STAND_IN_FILE
    _replace_with(target, _workbook(sheets))
    return target


# -- result status -----------------------------------------------------------------------------------------------------

def _read_capped(stream: Any) -> bytes:
    data = stream.read(OUTPUT_READ_MAX + 1)
    if len(data) > OUTPUT_READ_MAX:
        raise ValueError('over the read cap')
    return data


def _xml(data: bytes) -> ET.Element:
    text = data.decode('utf-8')
    if '<!DOCTYPE' in text.upper() or '<!ENTITY' in text.upper():  # entity-expansion attacks
        raise ValueError('declarations')
    return ET.fromstring(text)


def _xlsx_rows(path: Path) -> list[int]:
    """Rows per sheet in workbook order (`row` elements, as a spreadsheet reads them)."""
    main = f'{{{MAIN_NS}}}'
    with zipfile.ZipFile(path) as book:
        infos = book.infolist()
        if len(infos) > OUTPUT_PARTS_MAX or any(info.file_size > OUTPUT_READ_MAX for info in infos):
            raise ValueError('over the part caps')
        with book.open('xl/workbook.xml') as stream:
            workbook = _xml(_read_capped(stream))
        with book.open('xl/_rels/workbook.xml.rels') as stream:
            targets = {rel.get('Id'): rel.get('Target') or '' for rel in _xml(_read_capped(stream))}
        counts = []
        for sheet in workbook.iter(f'{main}sheet'):
            target = targets[sheet.get(f'{{{REL_NS}}}id')]
            part = target.lstrip('/') if target.startswith('/') else f'xl/{target}'
            with book.open(part) as stream:
                counts.append(sum(1 for _ in _xml(_read_capped(stream)).iter(f'{main}row')))
        return counts


def _csv_rows(path: Path) -> list[int]:
    with path.open('rb') as stream:
        text = _read_capped(stream).decode('utf-8-sig', errors='replace')
    return [sum(1 for _ in csv.reader(io.StringIO(text, newline='')))]


def _shown_name(relative: str) -> str | None:
    """The output's path when it fits the output-name shape, else None (its size and rows still shown)."""
    segments = relative.split('/')
    if len(segments) > OUTPUT_PATH_DEPTH or not OUTPUT_PATH_CHARS[0] <= len(relative) <= OUTPUT_PATH_CHARS[1]:
        return None
    if not all(fits_name(segment, OUTPUT_SEGMENT_CHARS, SHEET_PUNCTUATION) for segment in segments):
        return None
    return relative


def _outputs(out_dir: Path) -> tuple[list[Path], bool]:
    """Regular files under `out_dir` (links and junctions skipped), sorted; True when one was skipped."""
    found: list[Path] = []
    skipped = False
    for folder, folders, files in os.walk(out_dir):
        kept = [name for name in folders if not (Path(folder, name).is_symlink() or Path(folder, name).is_junction())]
        skipped |= len(kept) != len(folders)
        folders[:] = sorted(kept)
        for name in files:
            path = Path(folder, name)
            if path.is_symlink() or not path.is_file():
                skipped = True
            else:
                found.append(path)
    return sorted(found, key=lambda path: path.relative_to(out_dir).as_posix()), skipped


def result_status(test_exit: int | None, out_dir: Path) -> dict[str, Any]:
    """Code-made status of a `result` run (None = no test ran): exit code, each output's name (when it fits the
    shape) + bytes + rows per sheet (csv, xlsx; else None), one ERROR_CLASSES value. No text from any file."""
    outputs: list[dict[str, Any]] = []
    unreadable = False
    files: list[Path] = []
    if out_dir.is_dir() and not out_dir.is_symlink() and not out_dir.is_junction():
        files, unreadable = _outputs(out_dir)
    for path in files[:OUTPUT_FILES_MAX]:
        rows: list[int] | None = None
        size: int | None = None
        try:
            size = path.stat().st_size
            suffix = path.suffix.casefold()
            if suffix == '.xlsx':
                rows = _xlsx_rows(path)
            elif suffix == '.csv':
                rows = _csv_rows(path)
        except Exception:  # every failure alike: the class only, never its message
            unreadable = True
        outputs.append({'name': _shown_name(path.relative_to(out_dir).as_posix()), 'bytes': size, 'rows': rows})
    if test_exit not in (None, 0):
        error = 'test-failed'
    elif not files:
        error = 'no-output'
    elif len(files) > OUTPUT_FILES_MAX:
        error = 'output-cap'
    elif unreadable:
        error = 'unreadable-output'
    else:
        error = 'none'
    return {'testExit': test_exit, 'error': error, 'outputs': outputs}
