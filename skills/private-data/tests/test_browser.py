"""The stand-in maker page in a real browser (spec line 212, I3): opened from file:, a workbook picked, the
stand-in downloaded. Proves no request leaves (CSP-blocked, a control page without CSP shows the block is the CSP's),
storage stays empty, nothing private reaches the download or the console, and every screen is wired to the choices.
One browser, one context for the module: Edge, then Chrome, then the bundled Chromium. No Playwright or no browser
-> skip (unverified)."""
import html
import io
import http.server
import json
import re
import shutil
import subprocess
import sys
import threading
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import make_fixtures  # noqa: E402

PAGE = HERE.parent / 'skill' / 'stand-in-maker.html'
PAGE_FACTS = json.loads((HERE.parent / 'skill' / 'page.json').read_text('utf-8'))
FIXTURES = HERE / 'fixtures'
CHECK_STAND_IN = HERE.parent / 'skill' / 'scripts' / 'check_stand_in.py'
FACTS = json.loads((FIXTURES / 'markers.json').read_text('utf-8'))
SECRETS = FACTS['markers'] + FACTS['texts']
SALES, TARGETS, HIDDEN = 0, 1, 2  # planted.xlsx sheet indexes; Sales headings on row 3 from column B
HEADING_ROW = make_fixtures.HEADING_ROW
EMAIL_HEADING = make_fixtures.marker('EMAIL') + '@example.com'
HIDDEN_SHEET = make_fixtures.marker('SHEETNAME')
TIMEOUT_MS = 60000
QUIET_MS = 1000  # wait for a download that must not start
# maker.js page part's own constant (inside its closure, not on window): a dropped blob: URL is revoked this long after.
REVOKE_DELAY_MS = int(re.search(rb'const REVOKE_DELAY_MS = (\d+);', PAGE.read_bytes()).group(1))
PREFIX = 12  # a secret's first characters also count as a leak: a name cut to 31 can still carry them
ABOUT_FIRST = 'stand-in-maker format 1'  # Global Constraints: _about A1, until T8 checks with check_stand_in
SENTINEL = 'http://127.0.0.1:9/sentinel'  # quiet()'s last fetch: the CSP blocks it

MAIN = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RELATIONSHIP = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'

# Records CSP violations from page start; Playwright injects it outside the page's CSP.
VIOLATIONS_SCRIPT = """
window.__violations = [];
document.addEventListener('securitypolicyviolation', event => {
  window.__violations.push(event.violatedDirective);
});
"""
PLANTED_FETCH = "url => fetch(url, {mode: 'no-cors'}).then(() => 'sent', () => 'blocked')"
# Per tab, so per page (sessionStorage). `cookie` proves something only on the http page (P1): Chromium keeps no
# file: cookies, so on file: it is always ''. Module end checks the context's stored state as well (browser fixture).
STORAGE = """async () => ({
  local: localStorage.length, session: sessionStorage.length, cookie: document.cookie,
  databases: (await indexedDB.databases()).length,
})"""
CONTROL_PAGE = '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>control</title></head>' \
               '<body><p>No CSP here.</p></body></html>\n'


# --- the browser and the local listener ------------------------------------------------------------------------

def _launch(playwright):
    """(browser, '') or (None, why): Edge, then Chrome, then the bundled Chromium (website_render's pattern)."""
    last = 'no browser found'
    for channel in ('msedge', 'chrome', None):
        try:
            return playwright.chromium.launch(channel=channel), ''
        except Exception as error:  # Playwright's Error, or a missing driver
            last = (str(error).strip().splitlines() or [type(error).__name__])[0]
    return None, last


@pytest.fixture(scope='module')
def folder(tmp_path_factory):
    """Temp folder: the built page, a control page with no CSP, a copy whose SheetJS hash is wrong, refused picks."""
    where = tmp_path_factory.mktemp('stand-in-page')
    shutil.copyfile(PAGE, where / 'stand-in-maker.html')
    (where / 'control.html').write_bytes(CONTROL_PAGE.encode('utf-8'))
    page = PAGE.read_bytes()
    assert page.count(b"script-src 'sha256-") == 1
    (where / 'blocked.html').write_bytes(page.replace(b"script-src 'sha256-", b"script-src 'sha256-AAAA"))
    (where / 'a.xls').write_bytes(b'not a workbook')
    (where / 'protected.xlsx').write_bytes(bytes([0xd0, 0xcf, 0x11, 0xe0]) + bytes(60))
    # Zip head, then zeros: no encryption flag (a set flag reads as an encrypted zip -> P4).
    (where / 'garbage.xlsx').write_bytes(b'PK\x03\x04' + bytes(300))
    # A whole zip whose entry has flag bit 0 (encrypted) set: SheetJS says "Unsupported ZIP encryption" -> P4 by
    # choice (spec: "or ZIP encryption"); a damaged file with that bit set reads as protected too.
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        archive.writestr('[Content_Types].xml', '<Types/>')
    encrypted = bytearray(buffer.getvalue())
    encrypted[6] |= 1  # local header flag
    encrypted[encrypted.find(b'PK\x01\x02') + 8] |= 1  # central directory flag
    (where / 'encrypted.xlsx').write_bytes(bytes(encrypted))
    (where / 'renamed-ods.xlsx').write_bytes(opendocument_sheet())
    return where


def opendocument_sheet() -> bytes:
    """An OpenDocument sheet SheetJS reads (bookType 'ods'): a zip the pick checks pass; the page reads xlsx/xlsm only."""
    office = 'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"'
    row = ('<table:table-row><table:table-cell office:value-type="string"><text:p>{}</text:p></table:table-cell>'
           '</table:table-row>')
    content = (f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {office}'
               ' xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"'
               ' xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.2">'
               '<office:body><office:spreadsheet><table:table table:name="Sales">'
               + row.format('Customer') + row.format(html.escape(SECRETS[0]))
               + '</table:table></office:spreadsheet></office:body></office:document-content>')
    manifest = ('<?xml version="1.0" encoding="UTF-8"?><manifest:manifest'
                ' xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2">'
                '<manifest:file-entry manifest:full-path="/"'
                ' manifest:media-type="application/vnd.oasis.opendocument.spreadsheet"/></manifest:manifest>')
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        archive.writestr('mimetype', 'application/vnd.oasis.opendocument.spreadsheet')
        archive.writestr('META-INF/manifest.xml', manifest)
        archive.writestr('styles.xml', f'<?xml version="1.0" encoding="UTF-8"?><office:document-styles {office}/>')
        archive.writestr('content.xml', content)
    return buffer.getvalue()


@pytest.fixture(scope='module')
def listener(folder):
    """http://127.0.0.1:<port>: serves the temp folder; counts hits on /ping-* paths."""
    hits = []

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(folder), **kwargs)

        def do_GET(self):
            if self.path.startswith('/ping-'):
                hits.append(self.path)
                self.send_response(204)
                self.end_headers()
                return
            super().do_GET()

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{server.server_address[1]}', hits
    server.shutdown()
    server.server_close()


@pytest.fixture(scope='module')
def browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip('Playwright is not installed (pip install playwright)')
    with sync_playwright() as playwright:
        launched, why = _launch(playwright)
        if launched is None:
            pytest.skip(f'no browser could start: {why}')
        context = launched.new_context(accept_downloads=True)
        context.set_default_timeout(TIMEOUT_MS)
        context.add_init_script(VIOLATIONS_SCRIPT)
        yield context
        # Module end: nothing stored in any origin the module opened, IndexedDB included.
        state, cookies = context.storage_state(indexed_db=True), context.cookies()
        context.close()
        launched.close()
        assert state == {'cookies': [], 'origins': []} and cookies == []


@dataclass
class Opened:
    page: object
    url: str
    requests: list = field(default_factory=list)
    console: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    dialogs: list = field(default_factory=list)
    downloads: list = field(default_factory=list)
    sentinels: int = 0

    def violations(self) -> list:
        return self.page.evaluate('window.__violations')

    def quiet(self):
        """Every flow ends here: nothing printed, thrown, shown as a dialog, sent (each request the page's own URL or a
        blob:), stored, or blocked by the CSP. Ends with a sentinel fetch the CSP blocks: violation events queue in
        order, so once the sentinel's lands any earlier one has too."""
        assert self.console == [] and self.errors == [] and self.dialogs == []
        assert self.requests and all(url == self.page.url or url.startswith('blob:') for url in self.requests), \
            self.requests
        assert self.page.evaluate(STORAGE) == {'local': 0, 'session': 0, 'cookie': '', 'databases': 0}
        self.sentinels += 1
        assert self.page.evaluate(PLANTED_FETCH, SENTINEL) == 'blocked'
        wait_until(self.page, f'window.__violations.length >= {self.sentinels}')
        assert self.violations() == ['connect-src'] * self.sentinels


@dataclass
class ContextRecord:
    """The whole context, not one page: a popup (window.open, target=_blank) or a service worker fires its events on
    the context only, and the CSP does not stop a new window."""
    made: list = field(default_factory=list)  # pages open_page made
    addresses: list = field(default_factory=list)  # the URLs it opened
    seen: list = field(default_factory=list)  # every page the context opened
    requests: list = field(default_factory=list)  # (url, the page it came from, or None for a worker)
    workers: list = field(default_factory=list)

    def strays(self) -> tuple:
        """(pages nobody asked for, requests to anything but an opened URL or a blob:, service workers). The browser's
        own downloads page (Edge opens edge://downloads-hub/ on a download) and its requests: not the page's doing."""
        return ([page for page in self.seen if page not in self.made and not browser_own(page)],
                [url for url, owner in self.requests
                 if url not in self.addresses and not url.startswith('blob:') and not browser_own(owner)],
                self.workers)

    def forgive(self, part: str) -> None:
        """Drop requests a positive control sent on purpose."""
        self.requests[:] = [(url, owner) for url, owner in self.requests if part not in url]


def browser_own(page) -> bool:
    return page is not None and page.opener() is None and page.url.split(':', 1)[0] in ('edge', 'chrome')


@pytest.fixture
def opener(browser):
    """open_page(url) -> Opened. Teardown: no stray page, request or service worker in the whole context."""
    record = ContextRecord()
    pages = record.made

    def on_page(page):
        record.seen.append(page)

    def on_request(request):
        try:
            owner = request.frame.page
        except Exception:  # a service worker's request has no frame
            owner = None
        record.requests.append((request.url, owner))

    def on_worker(worker):
        record.workers.append(worker)
    handlers = (('page', on_page), ('request', on_request), ('serviceworker', on_worker))
    for event, handler in handlers:
        browser.on(event, handler)

    def open_page(url: str, clock: bool = False) -> Opened:
        page = browser.new_page()
        if clock:
            page.clock.install()  # fake timers: run_for moves them on
        opened = Opened(page, url)
        record.addresses.append(url)
        page.on('request', lambda request: opened.requests.append(request.url))
        page.on('console', lambda message: opened.console.append(message.text))
        page.on('pageerror', lambda error: opened.errors.append(str(error)))
        page.on('download', lambda download: opened.downloads.append(download))

        def dialog(shown):
            opened.dialogs.append(shown.message)
            shown.dismiss()
        page.on('dialog', dialog)
        page.goto(url)
        pages.append(page)
        return opened

    open_page.record = record
    yield open_page
    for page in pages + [each for each in record.seen if browser_own(each)]:
        page.close()
    for event, handler in handlers:
        browser.remove_listener(event, handler)
    assert record.strays() == ([], [], [])


@pytest.fixture
def maker(opener, folder):
    return opener((folder / 'stand-in-maker.html').as_uri())


# --- reading the download --------------------------------------------------------------------------------------

@dataclass
class Workbook:
    names: list  # sheet names in order
    rows: dict  # sheet name -> [[cell text in column order], ...] in row order
    parts: dict  # zip part -> bytes
    raw: bytes = b''  # the download as saved
    entries: list = field(default_factory=list)  # zip entry names
    comment: bytes = b''  # zip comment
    extras: list = field(default_factory=list)  # each entry's extra field
    sheet_parts: dict = field(default_factory=dict)  # sheet name -> its worksheet part


def _column(reference: str) -> int:
    letters = re.match(r'[A-Z]+', reference).group(0)
    number = 0
    for letter in letters:
        number = number * 26 + ord(letter) - 64
    return number


def read_workbook(path: Path) -> Workbook:
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() is None
        parts = {name: archive.read(name) for name in archive.namelist()}
        entries, comment = archive.namelist(), archive.comment
        extras = [info.extra for info in archive.infolist()]

    def text_of(node) -> str:
        return ''.join(each.text or '' for each in node.iter(MAIN + 't'))

    shared = [text_of(item) for item in ET.fromstring(parts['xl/sharedStrings.xml']).findall(MAIN + 'si')] \
        if 'xl/sharedStrings.xml' in parts else []
    targets = {each.get('Id'): each.get('Target') for each in ET.fromstring(parts['xl/_rels/workbook.xml.rels'])}
    names, rows, sheet_parts = [], {}, {}
    for sheet in ET.fromstring(parts['xl/workbook.xml']).find(MAIN + 'sheets'):
        target = targets[sheet.get(RELATIONSHIP)].lstrip('/')
        part = target if target.startswith('xl/') else 'xl/' + target
        sheet_parts[sheet.get('name')] = part
        grid = {}
        for cell in ET.fromstring(parts[part]).iter(MAIN + 'c'):
            kind, value = cell.get('t'), cell.find(MAIN + 'v')
            if kind == 's':
                text = shared[int(value.text)]
            elif kind == 'inlineStr':
                text = text_of(cell)
            else:
                text = value.text if value is not None and value.text is not None else ''
            row = int(re.search(r'\d+', cell.get('r')).group(0))
            grid.setdefault(row, {})[_column(cell.get('r'))] = text
        names.append(sheet.get('name'))
        rows[sheet.get('name')] = [[cells[c] for c in sorted(cells)] for _, cells in sorted(grid.items())]
    return Workbook(names, rows, parts, path.read_bytes(), entries, comment, extras, sheet_parts)


def _ooxml_unescaped(text: str) -> str:
    """OOXML `_xHHHH_` escapes (a character XML cannot hold) back to the character."""
    return re.sub(r'_x([0-9A-Fa-f]{4})_', lambda match: chr(int(match.group(1), 16)), text)


def leaks(book: Workbook) -> list:
    """(where, secret) for every planted marker or data-cell text, whole or its first PREFIX characters, found in a
    part, the raw download, an entry name, the zip comment or an extra field: as UTF-8 raw, XML-unescaped or
    `_xHHHH_`-decoded, or as UTF-16LE raw or XML-escaped."""
    places = dict(book.parts)
    places.update({'(download)': book.raw, '(entry names)': '\n'.join(book.entries).encode('utf-8'),
                   '(zip comment)': book.comment, '(extra fields)': b''.join(book.extras)})
    found = []
    for where, data in places.items():
        text = data.decode('utf-8', 'replace')
        plain = html.unescape(text)
        decoded = _ooxml_unescaped(plain)
        for secret in SECRETS:
            for needle in (secret, secret[:PREFIX]):
                wide = {form.encode('utf-16-le') for form in (needle, html.escape(needle), html.escape(needle, False))}
                if needle in text or needle in plain or needle in decoded or any(form in data for form in wide):
                    found.append((where, secret))
                    break
    return found


def about_is_right(book: Workbook) -> None:
    assert book.names[0] == '_about' and book.names.count('_about') == 1
    first = [row[0] for row in book.rows['_about'][:3]]
    assert first == [ABOUT_FIRST, 'Maker version: ' + PAGE_FACTS['version'], 'Every value in this workbook is made up.']


# --- page steps ------------------------------------------------------------------------------------------------

def wait_until(page, script: str) -> None:
    """Poll by evaluate: wait_for_function can evaluate a string, which a CSP without unsafe-eval blocks."""
    for _ in range(TIMEOUT_MS // 100):
        if page.evaluate(script):
            return
        page.wait_for_timeout(100)
    raise AssertionError('never true: ' + script)


def pick(opened: Opened, path: Path, screen: str = '#screen-confirm') -> None:
    opened.page.set_input_files('#picker', str(path))
    opened.page.wait_for_selector(screen, state='visible')


def choose_row(opened: Opened, sheet: int, row: int) -> None:
    opened.page.click(f'.heading-row[data-sheet="{sheet}"][data-row="{row}"]')
    opened.page.wait_for_selector(f'.heading-row.chosen[data-sheet="{sheet}"][data-row="{row}"]')


def make(opened: Opened) -> None:
    opened.page.click('#make')
    opened.page.wait_for_selector('#screen-preview', state='visible')


def download(opened: Opened, where: Path, how=None) -> Workbook:
    page = opened.page
    with page.expect_download() as info:
        (how or (lambda: page.click('#download')))()
    taken = info.value
    assert taken.suggested_filename == 'stand-in.xlsx'
    target = where / f'stand-in-{len(list(where.iterdir()))}.xlsx'
    taken.save_as(target)
    checked = subprocess.run([sys.executable, '-I', str(CHECK_STAND_IN), str(target)],
                             capture_output=True, text=True, timeout=60)
    assert (checked.returncode, checked.stdout.strip()) == (0, f'Stand-in from maker {PAGE_FACTS["version"]}.')
    return read_workbook(target)


def planted_ready(opened: Opened) -> None:
    pick(opened, FIXTURES / 'planted.xlsx')
    choose_row(opened, SALES, HEADING_ROW)


def card(opened: Opened, sheet: int):
    return opened.page.locator('#sheets > .sheet').nth(sheet)


def column_headings(opened: Opened, sheet: int) -> list:
    return card(opened, sheet).locator('table.columns tbody tr td:nth-child(2)').all_text_contents()


def message(opened: Opened) -> str:
    return opened.page.evaluate("document.getElementById('message').hidden ? '' : "
                                "document.getElementById('message').textContent")


def at_start_with(opened: Opened, text: str) -> None:
    page = opened.page
    assert message(opened) == text
    assert page.is_visible('#screen-start') and not page.is_visible('#screen-confirm')
    assert not page.is_visible('#screen-preview')
    assert page.evaluate("document.getElementById('picker').value") == ''
    assert page.evaluate("document.getElementById('sheets').children.length") == 0


def data_rows(book: Workbook, name: str) -> int:
    return len(book.rows[name]) - 1


# --- the flow: no request, no storage, nothing private --------------------------------------------------------

def test_default_flow_sends_nothing_stores_nothing_and_the_download_holds_nothing_private(maker, tmp_path):
    planted_ready(maker)
    page = maker.page
    # Markup cells shown as text: no element made from them, no dialog, no request.
    shown = page.locator('#sheets td').all_text_contents()
    assert all(markup in shown for markup in make_fixtures.MARKUP)
    assert page.evaluate("document.querySelectorAll('img, iframe, object, embed').length") == 0
    assert page.evaluate('document.scripts.length') == 2
    make(maker)
    book = download(maker, tmp_path)
    about_is_right(book)
    assert leaks(book) == []
    assert HIDDEN_SHEET not in book.names and book.names == ['_about', 'Sales', 'Targets']
    headings = book.rows['Sales'][0]
    assert 'Customer' in headings and EMAIL_HEADING not in headings
    assert re.fullmatch(r'Column \d+', headings[8]) and re.fullmatch(r'Column \d+', headings[9])  # email, 45 chars
    # Heading row 3: rows 1-2 above it are not data; every row below it is (under the cap).
    assert data_rows(book, 'Sales') == min(make_fixtures.PLANTED_ROWS, page.evaluate('ROW_CAP'))
    maker.quiet()  # no request but its own file: and blob:, nothing stored


def test_the_leak_check_looks_in_names_comment_raw_bytes_and_cut_or_escaped_forms(tmp_path):
    secret = FACTS['markers'][0]
    cases = {
        'entry name': ({'xl/' + secret + '.xml': b'<a/>'}, b''),
        'zip comment': ({}, secret.encode('utf-8')),
        'cut to 31': ({'xl/a.xml': secret[:PREFIX].encode('utf-8')}, b''),
        'OOXML escape': ({'xl/a.xml': ('_x' + format(ord(secret[0]), '04X') + '_' + secret[1:]).encode('utf-8')}, b''),
        'UTF-16LE escaped': ({'xl/a.xml': html.escape(FACTS['texts'][4]).encode('utf-16-le')}, b''),
    }
    for case, (extra, comment) in cases.items():
        path = tmp_path / (case.replace(' ', '-') + '.xlsx')
        with zipfile.ZipFile(path, 'w') as archive:
            for name, data in extra.items():
                archive.writestr(name, data)
            archive.comment = comment
        with zipfile.ZipFile(path) as archive:
            book = Workbook([], {}, {name: archive.read(name) for name in archive.namelist()}, path.read_bytes(),
                            archive.namelist(), archive.comment, [info.extra for info in archive.infolist()])
        assert leaks(book), case


def test_a_fetch_is_blocked_by_the_csp_and_reaches_no_listener(maker, opener, folder, listener):
    base, hits = listener
    assert maker.page.evaluate(PLANTED_FETCH, base + '/ping-page') == 'blocked'
    wait_until(maker.page, 'window.__violations.length >= 1')
    assert maker.violations() == ['connect-src']
    assert hits == [] and not any(url.startswith('http') for url in maker.requests)
    # Control: same folder, no CSP, same fetch -> the listener hears it, so the block above is the CSP's.
    control = opener((folder / 'control.html').as_uri())
    assert control.page.evaluate(PLANTED_FETCH, base + '/ping-control') == 'sent'
    assert hits == ['/ping-control'] and control.violations() == []
    opener.record.forgive('/ping-control')  # sent on purpose: not a stray


def test_the_recorders_bite_a_request_storage_and_a_popup_from_a_page_without_csp(opener, folder, listener, browser):
    """Positive control for quiet(), the context record and the module-end storage check."""
    base, hits = listener
    control = opener((folder / 'control.html').as_uri())
    assert control.page.evaluate(PLANTED_FETCH, base + '/ping-quiet') == 'sent'
    with pytest.raises(AssertionError):
        control.quiet()  # a request left
    control.requests.remove(base + '/ping-quiet')
    control.page.evaluate("sessionStorage.setItem('x', '1')")
    with pytest.raises(AssertionError):
        control.quiet()  # something stored in this tab
    control.page.evaluate('sessionStorage.clear()')
    # The module-end check sees an http origin's storage (the P1 page's); it lists no file: origin, which quiet()
    # covers instead: localStorage on file: is one origin for every page, so a later page's quiet() sees it.
    served = opener(base + '/control.html')
    served.page.evaluate("localStorage.setItem('x', '1')")
    assert browser.storage_state(indexed_db=True)['origins'] != []
    served.page.evaluate('localStorage.clear()')
    assert browser.storage_state(indexed_db=True)['origins'] == []
    # A new window: the CSP does not stop it, the page's own recorder misses it, the context record sees it.
    control.page.evaluate("url => { window.open(url); }", base + '/ping-popup')
    for _ in range(TIMEOUT_MS // 100):
        if '/ping-popup' in hits and len(opener.record.seen) == 3:
            break
        control.page.wait_for_timeout(100)
    pages, requests, workers = opener.record.strays()
    assert len(pages) == 1 and set(requests) == {base + '/ping-quiet', base + '/ping-popup'} and workers == []
    assert base + '/ping-popup' not in control.requests
    pages[0].close()
    opener.record.seen.remove(pages[0])  # made on purpose: not a stray
    opener.record.forgive('/ping-')


def test_served_from_a_website_the_page_says_p1_and_the_picker_stays_off(opener, listener):
    base, _ = listener
    served = opener(base + '/stand-in-maker.html')
    assert message(served) == served.page.evaluate('MESSAGES.P1')
    assert served.page.is_disabled('#picker')
    served.page.wait_for_timeout(QUIET_MS)  # a late enable would show now
    assert message(served) == served.page.evaluate('MESSAGES.P1') and served.page.is_disabled('#picker')
    served.quiet()


def test_with_its_scripts_blocked_the_picker_stays_off(opener, folder):
    blocked = opener((folder / 'blocked.html').as_uri())
    assert blocked.page.is_disabled('#picker')
    assert message(blocked) == ''
    # Only the first hash is broken: SheetJS is blocked, maker.js runs and finds no XLSX, so its page part stays off.
    wait_until(blocked.page, 'window.__violations.length >= 1')
    assert blocked.violations() == ['script-src-elem']
    assert blocked.page.evaluate('typeof XLSX') == 'undefined'


@pytest.mark.parametrize('name, key', [('a.xls', 'P2'), ('protected.xlsx', 'P4'),
                                       ('encrypted.xlsx', 'P4'), ('garbage.xlsx', 'P5'),
                                       ('renamed-ods.xlsx', 'P5')])
def test_a_refused_pick_shows_its_message_on_the_start_screen_only(maker, folder, name, key):
    pick(maker, folder / name, '#message')
    at_start_with(maker, maker.page.evaluate(f'MESSAGES.{key}'))
    maker.quiet()


def test_a_file_over_the_limit_is_refused_before_it_is_read(maker, tmp_path):
    limit = maker.page.evaluate('MAX_FILE_BYTES')
    big = tmp_path / 'big.xlsx'
    with open(big, 'wb') as handle:
        handle.truncate(limit + 1)
    pick(maker, big, '#message')
    at_start_with(maker, maker.page.evaluate('MESSAGES.P3(MAX_FILE_BYTES / (1024 * 1024))'))
    maker.quiet()


# --- screen wiring ---------------------------------------------------------------------------------------------

def test_unticked_names_become_plain_and_a_ticked_hidden_sheet_goes_in(maker, tmp_path):
    planted_ready(maker)
    page = maker.page
    page.uncheck('.column-tick[data-sheet="0"][data-column="0"]')  # Customer
    page.uncheck(f'.sheet-tick[data-sheet="{TARGETS}"]')
    make(maker)
    book = download(maker, tmp_path)
    assert 'Targets' not in book.names and re.fullmatch(r'Sheet \d+', book.names[2])
    assert re.fullmatch(r'Column \d+', book.rows['Sales'][0][0]) and 'Customer' not in book.rows['Sales'][0]
    assert leaks(book) == []
    page.click('#back')
    page.check(f'.sheet-tick[data-sheet="{HIDDEN}"]')
    make(maker)
    book = download(maker, tmp_path)
    assert HIDDEN_SHEET in book.names
    assert any(secret == HIDDEN_SHEET for _, secret in leaks(book))  # the leak check sees a name let through
    maker.quiet()


def test_hide_more_locks_the_ticks_and_names_everything_plainly(maker, tmp_path):
    planted_ready(maker)
    page = maker.page
    page.uncheck('.column-tick[data-sheet="0"][data-column="0"]')
    holds = card(maker, SALES).locator('table.columns tbody tr td:nth-child(5)')  # "What the stand-in holds"
    kept, kept_hidden = page.evaluate('[KEPT, KEPT_HIDDEN]')
    rule_of = {text: rule for rule, text in kept.items()}
    before = holds.all_text_contents()
    assert before and all(text in rule_of for text in before)
    page.check('#hide-more')
    assert holds.all_text_contents() == [kept_hidden[rule_of[text]] for text in before] != before
    assert page.evaluate("[...document.querySelectorAll('.sheet-tick, .column-tick')].every(box => box.disabled)")
    hide_in, hide_out = page.evaluate('[SCREEN.hideMoreIn, SCREEN.hideMoreOut]')
    assert hide_in in card(maker, SALES).inner_text() and hide_in in card(maker, TARGETS).inner_text()
    assert hide_out in card(maker, HIDDEN).inner_text()
    rows = page.evaluate("SCREEN.rows('\\u0000', String(HIDE_MORE_ROWS)).split('\\u0000')[1]")
    assert page.evaluate('HIDE_MORE_ROWS') == 500 and rows in card(maker, SALES).inner_text()
    assert page.evaluate("SCREEN.rows('\\u0000', '0').split('\\u0000')[1]") in card(maker, TARGETS).inner_text()
    make(maker)
    book = download(maker, tmp_path)
    assert book.names[0] == '_about' and all(re.fullmatch(r'Sheet \d+', name) for name in book.names[1:])
    assert len(book.names) == 3
    for name in book.names[1:]:
        assert all(re.fullmatch(r'Column \d+', heading) for heading in book.rows[name][0])
    assert sorted(data_rows(book, name) for name in book.names[1:]) == [0, 500]
    assert leaks(book) == []
    page.click('#back')
    page.uncheck('#hide-more')  # off again: the earlier ticks are back, unlocked
    first = page.locator('.column-tick[data-sheet="0"][data-column="0"]')
    assert not first.is_checked() and first.is_enabled()
    assert hide_in not in card(maker, SALES).inner_text()
    assert holds.all_text_contents() == before
    maker.quiet()


def test_another_heading_row_rereads_that_sheets_columns_and_keeps_other_ticks(maker):
    planted_ready(maker)
    page = maker.page
    assert column_headings(maker, SALES)[0] == 'Customer'
    page.uncheck('.column-tick[data-sheet="0"][data-column="0"]')
    page.uncheck(f'.sheet-tick[data-sheet="{TARGETS}"]')
    choose_row(maker, SALES, 1)
    assert 'Customer' not in column_headings(maker, SALES)
    assert page.locator('.heading-row.chosen[data-sheet="0"]').count() == 1
    choose_row(maker, SALES, HEADING_ROW)
    assert column_headings(maker, SALES)[0] == 'Customer'
    assert page.is_checked('.column-tick[data-sheet="0"][data-column="0"]')  # defaults again on a new row
    assert not page.is_checked(f'.sheet-tick[data-sheet="{TARGETS}"]')  # another sheet's tick kept
    maker.quiet()


def test_preview_shows_output_names_and_five_rows_then_next_steps_after_download(maker, tmp_path):
    planted_ready(maker)
    make(maker)
    page = maker.page
    assert page.inner_text('#warning-preview') == page.evaluate('MESSAGES.W1')
    assert not page.is_visible('#screen-next')
    tables = page.locator('#preview .preview-sheet')
    assert tables.locator('h3').all_text_contents() == ['Sales', 'Targets']
    preview_headings = tables.nth(0).locator('thead th').all_text_contents()
    assert tables.nth(0).locator('tbody tr').count() == 5
    book = download(maker, tmp_path)
    assert preview_headings == book.rows['Sales'][0]
    assert page.is_visible('#screen-next') and page.inner_text('#next') == page.evaluate('MESSAGES.N1')
    maker.quiet()


REVOKE_SPY = """() => {
  const revoke = URL.revokeObjectURL.bind(URL);
  window.__revoked = [];
  URL.revokeObjectURL = address => { window.__revoked.push(address); revoke(address); };
}"""


def test_make_again_after_back_gives_a_new_download_and_keeps_the_ticks(opener, folder, tmp_path):
    maker = opener((folder / 'stand-in-maker.html').as_uri(), clock=True)
    page = maker.page
    page.evaluate(REVOKE_SPY)
    planted_ready(maker)
    page.uncheck('.column-tick[data-sheet="0"][data-column="0"]')
    make(maker)
    first = page.get_attribute('#download', 'href')
    assert first.startswith('blob:')
    download(maker, tmp_path)
    page.clock.pause_at(page.evaluate('Date.now()') + 1000)  # time stops: run_for alone moves it, to the millisecond
    page.click('#back')
    assert page.get_attribute('#download', 'href') is None
    assert page.evaluate('window.__revoked') == []  # a download already started may still read it
    page.clock.run_for(REVOKE_DELAY_MS - 1)
    assert page.evaluate('window.__revoked') == []  # not before the delay
    page.clock.run_for(1)
    assert page.evaluate('window.__revoked') == [first]
    page.clock.resume()
    assert not page.is_checked('.column-tick[data-sheet="0"][data-column="0"]')
    page.evaluate("document.getElementById('download').click()")  # after Back: nothing starts
    page.wait_for_timeout(QUIET_MS)
    assert len(maker.downloads) == 1 and not page.is_visible('#screen-next')
    make(maker)
    second = page.get_attribute('#download', 'href')
    assert second.startswith('blob:') and second != first
    book = download(maker, tmp_path)
    assert re.fullmatch(r'Column \d+', book.rows['Sales'][0][0])
    maker.quiet()


# Holds the next file read (File.arrayBuffer, maker.js's one read) until window.__held[0]() releases it.
HOLD_NEXT_READ = """() => {
  const read = File.prototype.arrayBuffer;
  window.__held = [];
  let holding = true;
  File.prototype.arrayBuffer = function () {
    const bytes = read.call(this);
    if (!holding) return bytes;
    holding = false;
    return new Promise(resolve => window.__held.push(() => resolve(bytes)));
  };
}"""
FIRST_SHEET_IS_ORDERS = ("document.querySelector('#sheets .sheet-name strong') !== null && "
                         "document.querySelector('#sheets .sheet-name strong').textContent === 'Orders'")


def test_pick_another_file_cancel_same_file_again_and_the_newest_pick_wins(maker):
    page = maker.page
    planted_ready(maker)
    page.click('#confirm-back')
    at_start_with(maker, '')
    # Cancel on the second pick: Chromium fires `cancel` and leaves the picker empty; an empty change as well.
    page.evaluate("document.getElementById('picker').dispatchEvent(new Event('cancel'))")
    page.set_input_files('#picker', [])
    page.wait_for_timeout(QUIET_MS)
    at_start_with(maker, '')
    pick(maker, FIXTURES / 'planted.xlsx')  # the same file again
    page.click('#confirm-back')
    # Two quick picks, the first read still running when the second lands: the second must win.
    page.evaluate(HOLD_NEXT_READ)
    page.set_input_files('#picker', str(FIXTURES / 'planted.xlsx'))
    wait_until(page, 'window.__held.length === 1')
    page.set_input_files('#picker', str(FIXTURES / 'twin-a.xlsx'))
    wait_until(page, FIRST_SHEET_IS_ORDERS)
    page.evaluate('window.__held[0]()')  # the older read finishes last
    page.wait_for_timeout(QUIET_MS)
    names = page.locator('#sheets .sheet-name strong').all_text_contents()
    assert names[0] == 'Orders' and 'Sales' not in names
    maker.quiet()


def test_keyboard_use_and_accessible_names(maker, tmp_path):
    pick(maker, FIXTURES / 'planted.xlsx')
    page = maker.page
    page.focus('#hide-more')
    page.keyboard.press('Tab')
    assert page.evaluate("document.activeElement.matches('.sheet-tick[data-sheet=\"0\"]')")
    page.keyboard.press('Tab')
    assert page.evaluate("document.activeElement.matches('.heading-row[data-sheet=\"0\"][data-row=\"1\"]')")
    page.focus(f'.heading-row[data-sheet="0"][data-row="{HEADING_ROW}"]')
    page.keyboard.press('Enter')
    chosen = f'.heading-row.chosen[data-sheet="0"][data-row="{HEADING_ROW}"]'
    page.wait_for_selector(chosen)
    assert page.evaluate(f"document.activeElement.matches('{chosen}')")  # focus back on the row after re-render
    assert page.evaluate(f"getComputedStyle(document.querySelector('{chosen}')).outlineStyle") == 'solid'
    page.focus('.heading-row[data-sheet="0"][data-row="1"]')
    page.keyboard.press(' ')
    page.wait_for_selector('.heading-row.chosen[data-sheet="0"][data-row="1"]')
    page.focus(f'.heading-row[data-sheet="0"][data-row="{HEADING_ROW}"]')
    page.keyboard.press(' ')
    page.wait_for_selector(chosen)
    assert page.get_by_role('checkbox', name='Keep heading 1: Customer', exact=True).count() == 1
    make(maker)
    button = page.get_by_role('button', name='Download stand-in.xlsx', exact=True)
    assert button.count() == 1
    for key in ('Enter', ' '):
        def press(key=key):
            button.focus()
            page.keyboard.press(key)
        assert download(maker, tmp_path, press).names[0] == '_about'
    assert len(maker.downloads) == 2
    maker.quiet()


# --- failures --------------------------------------------------------------------------------------------------

def test_a_forced_exception_shows_p5_only_and_prints_nothing(maker):
    planted_ready(maker)
    page = maker.page
    page.evaluate("() => { XLSX.utils.encode_cell = () => { throw new Error('forced'); }; }")
    page.click('#make')
    page.wait_for_selector('#screen-start', state='visible')
    at_start_with(maker, page.evaluate('MESSAGES.P5'))
    assert page.inner_text('#preview') == '' and page.get_attribute('#download', 'href') is None
    maker.quiet()


def test_an_error_from_another_script_leaves_the_screen_and_its_own_shows_p5(maker):
    pick(maker, FIXTURES / 'planted.xlsx')
    page = maker.page
    page.evaluate("window.dispatchEvent(new ErrorEvent('error', {filename: 'https://elsewhere.invalid/x.js'}))")
    assert page.is_visible('#screen-confirm') and message(maker) == ''
    page.evaluate("window.dispatchEvent(new ErrorEvent('error', {filename: document.URL}))")
    page.wait_for_selector('#screen-start', state='visible')
    at_start_with(maker, page.evaluate('MESSAGES.P5'))
    maker.quiet()


# --- hostile names, wide and many-sheet workbooks --------------------------------------------------------------

HOSTILE_SHEET = '<img src=x onerror=alert(2)>'
RTL_HEADING = 'שלום ‮evil'
WIDE_COLUMNS, WIDE_ROWS, SHEETS = 210, 1005, 255  # rows past the page's ROW_CAP: the cap cuts them
LONG_SHEET = 'A sheet name longer than Excel allows'  # over 31 characters: written as Sheet n


def hostile_book(path: Path) -> None:
    """Sheet 1: hostile name, hostile headings, WIDE_COLUMNS x WIDE_ROWS of numbers. Then an empty sheet, a sheet
    named over 31 characters, and small sheets up to 255 in all, each holding markup in a data cell."""
    headings = ['=1+1', RTL_HEADING, '<script>alert(3)</script>', 'H' * 50]
    headings += [f'Heading {n}' for n in range(len(headings) + 1, WIDE_COLUMNS + 1)]
    wide = make_fixtures.Sheet(HOSTILE_SHEET)
    for column, heading in enumerate(headings, start=1):
        wide.cells[(1, column)] = ('s', heading)
    for row in range(2, WIDE_ROWS + 2):
        for column in range(1, WIDE_COLUMNS + 1):
            wide.cells[(row, column)] = ('n', row * column % 997)
    sheets = [wide, make_fixtures.Sheet('Empty', {(1, 1): ('n', 0)}),  # its cells are dropped below
              make_fixtures.Sheet(LONG_SHEET, {(1, 1): ('s', 'Item'), (2, 1): ('s', 'one')})]
    for n in range(len(sheets) + 1, SHEETS + 1):
        sheets.append(make_fixtures.Sheet(f'Small {n}', {(1, 1): ('s', 'Item'), (2, 1): ('s', '<b onmouseover=x>')}))
    parts = make_fixtures.parts_of(make_fixtures.Book(sheets))
    parts['xl/worksheets/sheet2.xml'] = f'<worksheet xmlns="{make_fixtures.MAIN_NS}"><sheetData/></worksheet>'.encode()
    path.write_bytes(make_fixtures.zip_bytes(parts))


def test_hostile_names_wide_and_many_sheets_show_as_text_and_download_whole(maker, tmp_path):
    source = tmp_path / 'hostile.xlsx'
    hostile_book(source)
    page = maker.page
    pick(maker, source)
    assert card(maker, 0).locator('.sheet-name strong').text_content() == HOSTILE_SHEET
    headings = column_headings(maker, 0)
    assert headings[:4] == ['=1+1', RTL_HEADING, '<script>alert(3)</script>', 'H' * 50]
    assert len(headings) == WIDE_COLUMNS
    assert page.locator('#sheets > .sheet').count() == SHEETS
    assert card(maker, 1).locator('.sheet-tick').is_disabled()  # empty sheet
    assert card(maker, 2).locator('.sheet-name strong').text_content() == LONG_SHEET
    rows_note = page.evaluate(f"SCREEN.rows(({WIDE_ROWS}).toLocaleString('en-GB'), ROW_CAP.toLocaleString('en-GB'))")
    assert page.evaluate('ROW_CAP') < WIDE_ROWS and rows_note in card(maker, 0).inner_text()
    assert page.evaluate("document.querySelectorAll('img, b, script').length") == 2  # the page's own two scripts
    make(maker)
    assert page.locator('#preview h3').first.text_content() == HOSTILE_SHEET
    assert page.evaluate("document.querySelectorAll('img, b').length") == 0

    def download_then_back():
        page.click('#download')
        page.click('#back')
    book = download(maker, tmp_path, download_then_back)
    assert page.is_visible('#screen-confirm')
    assert book.names[0] == '_about' and 'Empty' not in book.names and len(book.names) == SHEETS
    assert len(set(book.names)) == len(book.names) and all(len(name) <= 31 for name in book.names)
    assert HOSTILE_SHEET in book.names
    assert book.names[2] == 'Sheet 2' and not any(LONG_SHEET[:PREFIX] in name for name in book.names)
    assert data_rows(book, HOSTILE_SHEET) == page.evaluate('ROW_CAP')
    assert all(len(row) == WIDE_COLUMNS for row in book.rows[HOSTILE_SHEET])
    written = book.rows[HOSTILE_SHEET][0]
    assert written[:3] == ['=1+1', RTL_HEADING, '<script>alert(3)</script>'] and re.fullmatch(r'Column \d+', written[3])
    # '=1+1' written as text, never as a formula: no <f> in any sheet, its cell a string type.
    for part in book.sheet_parts.values():
        assert list(ET.fromstring(book.parts[part]).iter(MAIN + 'f')) == []
    first_cell = next(ET.fromstring(book.parts[book.sheet_parts[HOSTILE_SHEET]]).iter(MAIN + 'c'))
    assert first_cell.get('r') == 'A1' and first_cell.get('t') in ('s', 'inlineStr', 'str')
    maker.quiet()
