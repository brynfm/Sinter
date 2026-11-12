"""The stand-in maker page in a real browser (spec line 212, I3): opened from file:, a workbook picked, the
stand-in downloaded. Proves no request leaves (CSP-blocked, a control page without CSP shows the block is the CSP's),
storage stays empty, nothing private reaches the download or the console, and every screen is wired to the choices.
One browser, one context for the module: Edge, then Chrome, then the bundled Chromium. No Playwright or no browser
-> skip (unverified)."""
import html
import http.server
import json
import re
import shutil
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
FIXTURES = HERE / 'fixtures'
FACTS = json.loads((FIXTURES / 'markers.json').read_text('utf-8'))
SECRETS = FACTS['markers'] + FACTS['texts']
SALES, TARGETS, HIDDEN = 0, 1, 2  # planted.xlsx sheet indexes; Sales headings on row 3 from column B
HEADING_ROW = make_fixtures.HEADING_ROW
EMAIL_HEADING = make_fixtures.marker('EMAIL') + '@example.com'
HIDDEN_SHEET = make_fixtures.marker('SHEETNAME')
TIMEOUT_MS = 60000
QUIET_MS = 1000  # wait for a download that must not start
REVOKE_DELAY_MS = 60000  # maker.js page part: a dropped blob: URL is revoked this long after (M10)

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
    return where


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
        context.close()
        launched.close()


@dataclass
class Opened:
    page: object
    url: str
    requests: list = field(default_factory=list)
    console: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    dialogs: list = field(default_factory=list)
    downloads: list = field(default_factory=list)

    def violations(self) -> list:
        return self.page.evaluate('window.__violations')

    def quiet(self):
        """Nothing printed, thrown, shown as a dialog, or blocked by the CSP."""
        assert self.console == [] and self.errors == [] and self.dialogs == []
        assert self.violations() == []


@pytest.fixture
def opener(browser):
    pages = []

    def open_page(url: str, clock: bool = False) -> Opened:
        page = browser.new_page()
        if clock:
            page.clock.install()  # fake timers: run_for moves them on
        opened = Opened(page, url)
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

    yield open_page
    for page in pages:
        page.close()


@pytest.fixture
def maker(opener, folder):
    return opener((folder / 'stand-in-maker.html').as_uri())


# --- reading the download --------------------------------------------------------------------------------------

@dataclass
class Workbook:
    names: list  # sheet names in order
    rows: dict  # sheet name -> [[cell text in column order], ...] in row order
    parts: dict  # zip part -> bytes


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

    def text_of(node) -> str:
        return ''.join(each.text or '' for each in node.iter(MAIN + 't'))

    shared = [text_of(item) for item in ET.fromstring(parts['xl/sharedStrings.xml']).findall(MAIN + 'si')] \
        if 'xl/sharedStrings.xml' in parts else []
    targets = {each.get('Id'): each.get('Target') for each in ET.fromstring(parts['xl/_rels/workbook.xml.rels'])}
    names, rows = [], {}
    for sheet in ET.fromstring(parts['xl/workbook.xml']).find(MAIN + 'sheets'):
        target = targets[sheet.get(RELATIONSHIP)].lstrip('/')
        part = target if target.startswith('xl/') else 'xl/' + target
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
    return Workbook(names, rows, parts)


def leaks(book: Workbook) -> list:
    """(part, secret) for every planted marker or data-cell text found raw, XML-unescaped, or as UTF-16LE."""
    found = []
    for name, data in book.parts.items():
        text = data.decode('utf-8', 'replace')
        plain = html.unescape(text)
        for secret in SECRETS:
            if secret in text or secret in plain or secret.encode('utf-16-le') in data:
                found.append((name, secret))
    return found


def about_is_right(book: Workbook, page) -> None:
    assert book.names[0] == '_about' and book.names.count('_about') == 1
    first = [row[0] for row in book.rows['_about'][:3]]
    assert first == [page.evaluate('MARKER'), 'Maker version: ' + page.evaluate('VERSION'),
                     'Every value in this workbook is made up.']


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
    about_is_right(book, page)
    assert leaks(book) == []
    assert HIDDEN_SHEET not in book.names and book.names == ['_about', 'Sales', 'Targets']
    headings = book.rows['Sales'][0]
    assert 'Customer' in headings and EMAIL_HEADING not in headings
    assert re.fullmatch(r'Column \d+', headings[8]) and re.fullmatch(r'Column \d+', headings[9])  # email, 45 chars
    # Every request is the page's own file: load or a blob:.
    assert maker.requests and all(url == page.url or url.startswith('blob:') for url in maker.requests)
    assert page.evaluate(STORAGE) == {'local': 0, 'session': 0, 'cookie': '', 'databases': 0}
    maker.quiet()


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


def test_served_from_a_website_the_page_says_p1_and_the_picker_stays_off(opener, listener):
    base, _ = listener
    served = opener(base + '/stand-in-maker.html')
    assert message(served) == served.page.evaluate('MESSAGES.P1')
    assert served.page.is_disabled('#picker')
    served.quiet()


def test_with_its_scripts_blocked_the_picker_stays_off(opener, folder):
    blocked = opener((folder / 'blocked.html').as_uri())
    assert blocked.page.is_disabled('#picker')
    assert message(blocked) == ''
    # Only the first hash is broken: SheetJS is blocked, maker.js runs and finds no XLSX, so its page part stays off.
    wait_until(blocked.page, 'window.__violations.length >= 1')
    assert blocked.violations() == ['script-src-elem']
    assert blocked.page.evaluate('typeof XLSX') == 'undefined'


@pytest.mark.parametrize('name, key', [('a.xls', 'P2'), ('protected.xlsx', 'P4'), ('garbage.xlsx', 'P5')])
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
    page.check('#hide-more')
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
    page.click('#back')
    assert page.get_attribute('#download', 'href') is None
    assert page.evaluate('window.__revoked') == []  # a download already started may still read it
    page.clock.run_for(REVOKE_DELAY_MS)
    assert page.evaluate('window.__revoked') == [first]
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


def test_pick_another_file_cancel_same_file_again_and_the_newest_pick_wins(maker):
    page = maker.page
    planted_ready(maker)
    page.click('#confirm-back')
    at_start_with(maker, '')
    page.set_input_files('#picker', [])  # Cancel on the second pick: nothing happens
    page.wait_for_timeout(QUIET_MS)
    at_start_with(maker, '')
    pick(maker, FIXTURES / 'planted.xlsx')  # the same file again
    page.click('#confirm-back')
    page.set_input_files('#picker', str(FIXTURES / 'planted.xlsx'))
    page.set_input_files('#picker', str(FIXTURES / 'twin-a.xlsx'))
    wait_until(page, "document.querySelector('#sheets .sheet-name strong') !== null && "
                     "document.querySelector('#sheets .sheet-name strong').textContent === 'Orders'")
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
WIDE_COLUMNS, WIDE_ROWS, SHEETS = 210, 1000, 255


def hostile_book(path: Path) -> None:
    """Sheet 1: hostile name, hostile headings, 210 columns x 1,000 rows of numbers. Then an empty sheet and small
    sheets up to 255 in all, one holding markup in a data cell."""
    headings = ['=1+1', RTL_HEADING, '<script>alert(3)</script>', 'H' * 50]
    headings += [f'Heading {n}' for n in range(len(headings) + 1, WIDE_COLUMNS + 1)]
    wide = make_fixtures.Sheet(HOSTILE_SHEET)
    for column, heading in enumerate(headings, start=1):
        wide.cells[(1, column)] = ('s', heading)
    for row in range(2, WIDE_ROWS + 2):
        for column in range(1, WIDE_COLUMNS + 1):
            wide.cells[(row, column)] = ('n', row * column % 997)
    sheets = [wide, make_fixtures.Sheet('Empty', {(1, 1): ('n', 0)})]  # its cells are dropped below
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
    assert data_rows(book, HOSTILE_SHEET) == page.evaluate('ROW_CAP')
    assert all(len(row) == WIDE_COLUMNS for row in book.rows[HOSTILE_SHEET])
    maker.quiet()
