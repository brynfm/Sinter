"""Measure the largest workbook the stand-in maker page turns into a stand-in within the time limit (M5).

Builds deflated workbooks (zip level 6; text, numbers and dates) of each size in a temp folder, runs each through the
built page in Edge (pick -> confirm -> Make -> download ready), and writes the dated table to
docs/evidence/j77/max-file-bytes.md. Stops at the first size over the limit. Run only when `sessions.py busy` exits 0.
Prints the suggested MAX_FILE_BYTES; setting it in maker.js and rebuilding the page stay separate steps.
"""
import datetime
import platform
import random
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PAGE = ROOT / 'skills' / 'private-data' / 'skill' / 'stand-in-maker.html'
EVIDENCE = ROOT / 'docs' / 'evidence' / 'j77' / 'max-file-bytes.md'
SIZES_MB = (5, 10, 25, 50, 100)
LIMIT_SECONDS = 60
MEGABYTE = 1024 * 1024
ROWS_PER_WRITE = 500
HEADROOM = 512 * 1024  # stop this far under the target: deflate's buffer, the last rows and the zip directory
COLUMNS = ('Customer', 'Region', 'Units', 'Price', 'Order date', 'Status', 'Notes', 'Amount')
WORDS = ('north', 'south', 'east', 'west', 'harbour', 'mill', 'farm', 'supplies', 'holdings', 'trading', 'stock',
         'delivery', 'invoice', 'pallet', 'credit', 'site', 'office', 'order', 'shipped', 'awaiting', 'gate')
MAIN_NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
REL_NS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
STATIC_PARTS = {
    '[Content_Types].xml': (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>'),
    '_rels/.rels': (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{REL_NS}/officeDocument" Target="xl/workbook.xml"/></Relationships>'),
    'xl/workbook.xml': (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="{MAIN_NS}" xmlns:r="{REL_NS}">'
        '<sheets><sheet name="Orders" sheetId="1" r:id="rId1"/></sheets></workbook>'),
    'xl/_rels/workbook.xml.rels': (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{REL_NS}/worksheet" Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{REL_NS}/styles" Target="styles.xml"/></Relationships>'),
    'xl/styles.xml': (  # style 1 = built-in date format 14
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="{MAIN_NS}">'
        '<fonts count="1"><font/></fonts><fills count="1"><fill/></fills><borders count="1"><border/></borders>'
        '<cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="2"><xf/><xf numFmtId="14" applyNumberFormat="1"/>'
        '</cellXfs></styleSheet>'),
}


def letters(column: int) -> str:
    text = ''
    while column:
        column, rest = divmod(column - 1, 26)
        text = chr(65 + rest) + text
    return text


def row_xml(row: int, draw: random.Random) -> str:
    def text(value: str) -> str:
        return f't="inlineStr"><is><t>{value}</t></is></c>'
    values = [
        text(f'{draw.choice(WORDS).title()} {draw.choice(WORDS).title()} {draw.randrange(1000)}'),
        text(draw.choice(WORDS[:4])),
        f'><v>{draw.randrange(1, 500)}</v></c>',
        f'><v>{draw.randrange(100, 100000) / 100}</v></c>',
        f's="1"><v>{45000 + draw.randrange(700)}</v></c>',
        text(draw.choice(WORDS[18:])),
        text(' '.join(draw.choice(WORDS) for _ in range(draw.randrange(3, 9)))),
        f'><v>{draw.randrange(1, 10 ** 6) / 100}</v></c>',
    ]
    cells = ''.join(f'<c r="{letters(c)}{row}" {value}' for c, value in enumerate(values, start=1))
    return f'<row r="{row}">{cells}</row>'


def build(path: Path, target_bytes: int) -> int:
    """Streams rows into a level-6 deflated sheet up to just under target_bytes; returns the data rows.

    The file stays at or under target_bytes: the page refuses a file over its cap, so a size over it is never timed.
    """
    draw = random.Random(target_bytes)
    rows = 0
    with open(path, 'wb') as handle:
        with zipfile.ZipFile(handle, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for name, text in STATIC_PARTS.items():
                archive.writestr(name, text)
            with archive.open('xl/worksheets/sheet1.xml', 'w', force_zip64=True) as sheet:
                head = ''.join(f'<c r="{letters(c)}1" t="inlineStr"><is><t>{name}</t></is></c>'
                               for c, name in enumerate(COLUMNS, start=1))
                sheet.write((f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="{MAIN_NS}">'
                             f'<sheetData><row r="1">{head}</row>').encode())
                while handle.tell() < target_bytes - HEADROOM:
                    sheet.write(''.join(row_xml(rows + 2 + k, draw) for k in range(ROWS_PER_WRITE)).encode())
                    rows += ROWS_PER_WRITE
                sheet.write(b'</sheetData></worksheet>')
    if path.stat().st_size > target_bytes:
        raise RuntimeError(f'{path.name}: {path.stat().st_size:,} bytes, over the {target_bytes:,} measured')
    return rows


def run_through_page(page, path: Path) -> float | str:
    """Seconds from pick to download ready, else why not: the page's refusal text, or past the time limit."""
    page.goto(PAGE.as_uri())
    began = time.monotonic()
    page.set_input_files('#picker', str(path))
    try:
        page.wait_for_selector('#screen-confirm', state='visible', timeout=LIMIT_SECONDS * 1000)
        page.click('#make')
        left = LIMIT_SECONDS - (time.monotonic() - began)
        page.wait_for_selector('#download[href^="blob:"]', state='attached', timeout=max(left, 0.1) * 1000)
    except Exception:  # Playwright's TimeoutError: the page refused the file or ran past the limit
        said = page.evaluate("document.getElementById('message').hidden ? '' : "
                             "document.getElementById('message').textContent")
        return f'refused: {said}' if said else f'past {LIMIT_SECONDS} s'
    return time.monotonic() - began


def main() -> int:
    from playwright.sync_api import sync_playwright
    lines = []
    largest = 0
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='msedge')
        page = browser.new_page()
        page.goto(PAGE.as_uri())
        if page.evaluate('MAX_FILE_BYTES') < max(SIZES_MB) * MEGABYTE:  # else the page refuses the big ones (P3)
            print(f'set MAX_FILE_BYTES to {max(SIZES_MB)} MB and rebuild the page before measuring')
            browser.close()
            return 2
        for megabytes in SIZES_MB:
            path = Path(folder) / f'size-{megabytes}.xlsx'
            rows = build(path, megabytes * MEGABYTE)
            seconds = run_through_page(page, path)
            shown = seconds if isinstance(seconds, str) else f'{seconds:.1f}'
            lines.append(f'| {megabytes} | {path.stat().st_size:,} | {rows:,} | {shown} |')
            print(lines[-1], flush=True)
            path.unlink()
            if isinstance(seconds, str):
                break
            largest = megabytes
        version = browser.version
        browser.close()
    table = [f'# MAX_FILE_BYTES measurement, {datetime.date.today().isoformat()}', '',
             f'- Machine: {platform.node()}, {platform.processor() or platform.machine()}',
             f'- Browser: Edge {version}', f'- Limit: pick -> download ready within {LIMIT_SECONDS} s', '',
             '| Size (MB) | Bytes | Data rows | Seconds |', '|---|---|---|---|', *lines, '',
             f'Largest within the limit: {largest} MB.', '']
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE.write_bytes('\n'.join(table).encode('utf-8'))
    print(f'MAX_FILE_BYTES = {largest} * 1024 * 1024' if largest else 'no size finished within the limit')
    return 0 if largest else 1


if __name__ == '__main__':
    sys.exit(main())
