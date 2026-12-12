"""The stand-in maker page: built from its parts, hash-only content policy, own code free of network and DOM-string
sinks, user-read text free of project jargon. Spec lines 100-118, 204-208."""
import base64
import hashlib
import html.parser
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PRIVATE_DATA = HERE.parent
ROOT = PRIVATE_DATA.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(PRIVATE_DATA))

import build_page  # noqa: E402
from sinterlib import chat_pack  # noqa: E402

PAGE = ROOT / 'skills' / 'private-data' / 'skill' / 'stand-in-maker.html'
PAGE_JSON = ROOT / 'skills' / 'private-data' / 'skill' / 'page.json'
SHELL = PRIVATE_DATA / 'page' / 'shell.html'
MAKER = PRIVATE_DATA / 'page' / 'maker.js'
SHEETJS = ROOT / 'third-party' / 'sheetjs' / 'xlsx.mini.min.js'
SOURCE = ROOT / 'third-party' / 'sheetjs' / 'SOURCE.md'
SHEETJS_BASE64 = 'DLNT+DDXKIOFSSyD0newWN3qxmTKUc8Tk6of0+K3CTk='
OWN_CODE_BANS = ('fetch', 'XMLHttpRequest', 'WebSocket', 'EventSource', 'sendBeacon', 'import(', 'importScripts',
                 'open(', '.submit(', 'localStorage', 'sessionStorage', 'indexedDB', 'cookie', 'innerHTML',
                 'outerHTML', 'insertAdjacentHTML', 'document.write', 'eval(', 'new Function', 'http:', 'https:')
JARGON = re.compile(r'\b(repo|test|gate|commit|cli)\b', re.IGNORECASE)


def sha256_base64(data: bytes) -> str:
    return base64.b64encode(hashlib.sha256(data).digest()).decode('ascii')


def script_texts(page: bytes) -> list[bytes]:
    return re.findall(rb'<script>(.*?)</script>', page, re.DOTALL)


def maker_version() -> str:
    return re.search(r"const VERSION = '([^']+)'", MAKER.read_text(encoding='utf-8')).group(1)


class TextNodes(html.parser.HTMLParser):
    """Text a person reads: everything outside script and style, plus title text."""

    def __init__(self):
        super().__init__()
        self.skip = 0
        self.texts = []

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.texts.append(data.strip())


def shell_text() -> str:
    parser = TextNodes()
    parser.feed(SHELL.read_text(encoding='utf-8'))
    return '\n'.join(parser.texts)


def message_strings() -> list[str]:
    """Strings the user reads from maker.js: each quoted string in MESSAGES, KEPT and SCREEN. Read from the source."""
    source = MAKER.read_text(encoding='utf-8')
    found = []
    for name in ('MESSAGES', 'KEPT', 'SCREEN'):
        block = re.search(r'const %s = \{(.*?)\n\};' % name, source, re.DOTALL).group(1)
        found += re.findall(r"'((?:[^'\\]|\\.)*)'", block)
    return found


def test_check_is_clean_and_page_json_describes_the_page():
    assert build_page.main(['--check']) == 0
    page = PAGE.read_bytes()
    info = json.loads(PAGE_JSON.read_text(encoding='utf-8'))
    assert list(info) == ['name', 'version', 'bytes', 'sha256', 'sheetjs']
    assert info['name'] == 'stand-in-maker.html'
    assert info['bytes'] == len(page)
    assert info['sha256'] == hashlib.sha256(page).hexdigest()
    assert info['version'] == maker_version()
    assert info['sheetjs'] == {'version': '0.20.3', 'sha256': hashlib.sha256(SHEETJS.read_bytes()).hexdigest()}


def test_build_is_reproducible_lf_and_without_bom():
    first = build_page.build(ROOT)
    assert first == build_page.build(ROOT)
    assert set(first) == {'skills/private-data/skill/stand-in-maker.html', 'skills/private-data/skill/page.json'}
    for data in first.values():
        assert b'\r' not in data and not data.startswith(b'\xef\xbb\xbf') and data.endswith(b'\n')


def test_script_one_is_the_vendored_file():
    page = PAGE.read_bytes()
    first = script_texts(page)[0]
    vendored = SHEETJS.read_bytes()
    assert first == vendored
    recorded = re.search(r'xlsx\.mini\.min\.js sha256 ([0-9a-f]{64})', SOURCE.read_text(encoding='utf-8')).group(1)
    assert hashlib.sha256(first).hexdigest() == recorded
    assert sha256_base64(first) == SHEETJS_BASE64


def test_policy_meta_is_second_in_head_and_exact():
    page = PAGE.read_bytes()
    scripts = script_texts(page)
    style = re.findall(rb'<style>(.*?)</style>', page, re.DOTALL)
    assert len(scripts) == 2 and len(style) == 1
    expected = ("default-src 'none'; script-src 'sha256-%s' 'sha256-%s'; style-src 'sha256-%s'; img-src data:; "
                "form-action 'none'; base-uri 'none'" % (sha256_base64(scripts[0]), sha256_base64(scripts[1]),
                                                         sha256_base64(style[0])))
    text = page.decode('utf-8')
    head = text[text.index('<head>') + len('<head>'):text.index('</head>')]
    elements = re.findall(r'<(\w+)[^>]*>', head)
    assert elements[0] == 'meta' and elements[1] == 'meta'
    assert head.lstrip().startswith('<meta charset="utf-8">')
    second = re.findall(r'<meta[^>]*>', head)[1]
    assert second == '<meta http-equiv="Content-Security-Policy" content="%s">' % expected
    assert scripts[1] == MAKER.read_bytes()


def test_page_markup_has_no_other_loaders():
    page = PAGE.read_bytes().decode('utf-8')
    outside = re.sub(r'<script>.*?</script>', '<script></script>', page, flags=re.DOTALL)  # script 1 holds <style strings
    assert page.count('<script') == 2 and outside.count('<style') == 1
    assert 'src=' not in outside
    assert not re.search(r' on[a-z]+=', outside)
    assert 'style=' not in outside
    assert '<form' not in outside and '<link' not in outside
    assert 'unsafe-inline' not in outside and 'unsafe-eval' not in outside


def test_shell_holds_each_placeholder_once_in_order():
    shell = SHELL.read_text(encoding='utf-8')
    for placeholder in ('<script>/*SHEETJS*/</script>', '<script>/*MAKER*/</script>', 'content="/*CSP*/"'):
        assert shell.count(placeholder) == 1
    assert shell.index('/*SHEETJS*/') < shell.index('/*MAKER*/')


@pytest.mark.parametrize('path', [MAKER, SHELL], ids=lambda path: path.name)
def test_own_code_holds_no_network_or_string_sinks(path):
    text = path.read_text(encoding='utf-8')
    for ban in OWN_CODE_BANS:
        assert ban not in text, f'{path.name}: {ban}'
    for ban in ('style=', '<form', '<link', 'src='):
        assert ban not in text, f'{path.name}: {ban}'


def test_location_is_read_once_and_only_as_the_protocol():
    own = MAKER.read_text(encoding='utf-8') + SHELL.read_text(encoding='utf-8')
    assert own.count('location') == own.count('location.protocol') == 1


def test_shell_has_no_link_target_and_no_refresh():
    shell = SHELL.read_text(encoding='utf-8').lower()
    assert 'href' not in shell
    assert 'refresh' not in shell


def test_the_download_link_gets_only_a_blob_address():
    """The anchor's href is set in one place, to a URL.createObjectURL result, and removed when dropped."""
    shell = SHELL.read_text(encoding='utf-8')
    assert re.findall(r'<a [^>]*>', shell) == ['<a id="download" class="button" role="button" download="stand-in.xlsx">']
    maker = MAKER.read_text(encoding='utf-8')
    uses = re.findall(r'[^\n]*href[^\n]*', maker)
    sets = [line for line in uses if re.fullmatch(r'\s*ui\.download\.href = blobUrl;', line)]
    drops = [line for line in uses if re.fullmatch(r"\s*ui\.download\.removeAttribute\('href'\);", line)]
    assert len(sets) == 1 and len(drops) == 1 and len(uses) == 2, uses
    assigned = re.findall(r'\bblobUrl = ([^;]*);', maker)
    made = 'URL.createObjectURL(new Blob([bytes], {type: WORKBOOK_TYPE}))'
    assert set(assigned) == {made, 'null'} and assigned.count(made) == 1, assigned
    assert 'setAttribute' not in maker and '.download =' not in maker


def test_the_file_picker_has_a_label():
    label = re.search(r'<label for="picker"[^>]*>([^<]+)</label>', SHELL.read_text(encoding='utf-8'))
    assert label and label.group(1).strip()


def test_shell_and_maker_name_the_elements_the_browser_check_drives():
    shell = SHELL.read_text(encoding='utf-8')
    for name in ('picker', 'message', 'hide-more', 'make', 'download', 'back'):
        assert shell.count('id="%s"' % name) == 1, name
    maker = MAKER.read_text(encoding='utf-8')
    for name in ('sheet-tick', 'column-tick', 'heading-row'):
        assert re.search(r"'([a-z-]+ )*%s'" % name, maker), name  # a class given in a string
    for name in ('dataset.sheet', 'dataset.row', 'column: String(c)'):
        assert name in maker, name


def test_user_read_text_has_no_project_jargon():
    for text in [shell_text(), *message_strings()]:
        assert not JARGON.search(text), text


def test_packed_text_passes_the_ban_check():
    files = {path.name: path.read_bytes() for path in (PAGE, MAKER, SHELL)}
    assert chat_pack.ban_hits(files, []) == []


def test_footer_names_versions_and_browsers():
    page = PAGE.read_bytes().decode('utf-8')
    assert 'Maker version ' + maker_version() in page
    assert 'SheetJS Community Edition 0.20.3 (Apache-2.0)' in page
    assert 'Tested in Edge and Chrome on Windows. Other browsers were not tested.' in page


def test_the_page_alone_reaches_the_sheetjs_licence_text():
    """Apache-2.0 s4(a): the page goes to people without the repo; its SheetJS note names where the licence text is.
    No scheme: own code holds no `https:` (OWN_CODE_BANS), as the note's source pointer."""
    page = PAGE.read_bytes().decode('utf-8')
    note = page[:page.index('<script>')].rsplit('<!--', 1)[1]
    assert 'SheetJS' in note and 'www.apache.org/licenses/LICENSE-2.0' in note


def copy_parts(tmp: Path) -> None:
    for relative in ('skills/private-data/page/shell.html', 'skills/private-data/page/maker.js',
                     'third-party/sheetjs/xlsx.mini.min.js', 'third-party/sheetjs/SOURCE.md',
                     'skills/private-data/skill/stand-in-maker.html', 'skills/private-data/skill/page.json'):
        target = tmp / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)


def test_check_on_a_copy_is_clean_and_a_changed_byte_names_the_files(tmp_path, capsys):
    copy_parts(tmp_path)
    assert build_page.main(['--check', '--root', str(tmp_path)]) == 0
    maker = tmp_path / 'skills' / 'private-data' / 'page' / 'maker.js'
    data = bytearray(maker.read_bytes())
    data[-3] ^= 0x01
    maker.write_bytes(bytes(data))
    capsys.readouterr()
    assert build_page.main(['--check', '--root', str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert 'stand-in-maker.html' in out and 'page.json' in out


def test_build_refuses_a_vendored_file_that_differs_from_its_recorded_hash(tmp_path):
    copy_parts(tmp_path)
    vendored = tmp_path / 'third-party' / 'sheetjs' / 'xlsx.mini.min.js'
    vendored.write_bytes(vendored.read_bytes() + b'\n')
    with pytest.raises(build_page.BuildError):
        build_page.build(tmp_path)


def edit_part(tmp: Path, relative: str, old: bytes, new: bytes) -> None:
    part = tmp / relative
    data = part.read_bytes()
    assert data.count(old) >= 1, f'{old!r} not in {relative}'
    part.write_bytes(data.replace(old, new, 1))


SHELL_PART = 'skills/private-data/page/shell.html'
MAKER_PART = 'skills/private-data/page/maker.js'
SOURCE_PART = 'third-party/sheetjs/SOURCE.md'


@pytest.mark.parametrize('relative, old, new, said', [
    (SHELL_PART, b'</head>', b'\r\n</head>', 'holds CR'),
    (MAKER_PART, b"'use strict';", b"'use strict';\r", 'holds CR'),
    (MAKER_PART, b"'use strict';", b"'use strict'; // <script>", 'holds a script tag'),
    (MAKER_PART, b"'use strict';", b"'use strict'; // </SCRIPT", 'holds a script tag'),
    (MAKER_PART, b"'use strict';", b"'use strict';\x00", 'holds NUL or CR'),
    (SHELL_PART, b'<script>/*MAKER*/</script>', b'', 'exactly once'),
    (SHELL_PART, b'content="/*CSP*/"', b'content="/*CSP*/" content="/*CSP*/"', 'exactly once'),
    (SHELL_PART, b'</body>', b'<script></script></body>', 'exactly the two script placeholders'),
    (SOURCE_PART, b'Version: ', b'Release: ', 'lacks the sha256 or Version line'),
    (MAKER_PART, b"const VERSION = '", b"let VERSION = '", 'lacks const VERSION'),
    (SHELL_PART, b'<p>Maker version 1.0.0</p>', b'<p>Maker version 1.0.0.1</p>', 'footer must read'),
    (SHELL_PART, b'<p>Maker version 1.0.0</p>', b'<p>Maker version 1.0.01</p>', 'footer must read'),
    (SHELL_PART, b'</head>', b'<style></style></head>', 'exactly one style block'),
])
def test_build_refuses_each_bad_input_with_its_reason(tmp_path, relative, old, new, said):
    copy_parts(tmp_path)
    edit_part(tmp_path, relative, old, new)
    with pytest.raises(build_page.BuildError, match=re.escape(said)):
        build_page.build(tmp_path)


def test_build_refuses_a_missing_part_and_the_scripts_out_of_order(tmp_path):
    copy_parts(tmp_path)
    (tmp_path / SOURCE_PART).unlink()
    with pytest.raises(build_page.BuildError, match='cannot read'):
        build_page.build(tmp_path)
    copy_parts(tmp_path)
    shell = tmp_path / SHELL_PART
    data = shell.read_bytes().replace(b'<script>/*SHEETJS*/</script>', b'<script>/*SWAP*/</script>')
    data = data.replace(b'<script>/*MAKER*/</script>', b'<script>/*SHEETJS*/</script>')
    shell.write_bytes(data.replace(b'<script>/*SWAP*/</script>', b'<script>/*MAKER*/</script>'))
    with pytest.raises(build_page.BuildError, match='must come before'):
        build_page.build(tmp_path)


def test_a_policy_placeholder_inside_maker_js_stays_as_written_and_its_hash_holds(tmp_path):
    copy_parts(tmp_path)
    edit_part(tmp_path, MAKER_PART, b"'use strict';", b"'use strict'; // content=\"/*CSP*/\"")
    maker = (tmp_path / MAKER_PART).read_bytes()
    page = build_page.build(tmp_path)[build_page.PAGE]
    assert page.count(b'<script>' + maker + b'</script>') == 1
    assert ("'sha256-" + build_page.sha256_base64(maker) + "'").encode('ascii') in page


@pytest.mark.parametrize('argv', [['--chek'], ['--check', '--extra'], ['-c'], ['check']])
def test_an_unknown_argument_exits_2_and_writes_nothing(tmp_path, argv, capsys):
    copy_parts(tmp_path)
    page = tmp_path / 'skills' / 'private-data' / 'skill' / 'stand-in-maker.html'
    page.write_bytes(b'old')
    assert build_page.main(argv + ['--root', str(tmp_path)]) == 2
    assert page.read_bytes() == b'old'
    assert 'wrote' not in capsys.readouterr().out


def test_write_mode_writes_the_two_files(tmp_path):
    copy_parts(tmp_path)
    for name in ('stand-in-maker.html', 'page.json'):
        (tmp_path / 'skills' / 'private-data' / 'skill' / name).unlink()
    assert build_page.main(['--root', str(tmp_path)]) == 0
    assert build_page.main(['--check', '--root', str(tmp_path)]) == 0
    assert (tmp_path / 'skills' / 'private-data' / 'skill' / 'stand-in-maker.html').read_bytes() == PAGE.read_bytes()


# --- T6 review fixes: static checks on the page part (real-browser proof: T7) -----------------------------------

def page_part() -> str:
    source = MAKER.read_text(encoding='utf-8')
    parts = source.split("\nif (typeof document !== 'undefined'")
    assert len(parts) == 2
    return parts[1]


@pytest.mark.parametrize('path', [MAKER, SHELL], ids=lambda path: path.name)
def test_own_code_logs_nothing_and_sets_no_style_or_attribute(path):
    text = path.read_text(encoding='utf-8')
    for ban in ('console', '.style', 'setAttribute'):
        assert ban not in text, f'{path.name}: {ban}'


def test_no_docblock_sits_on_another():
    lines = MAKER.read_text(encoding='utf-8').splitlines()
    for number, (line, after) in enumerate(zip(lines, lines[1:]), 1):
        assert not (line.strip().endswith('*/') and after.lstrip().startswith('/**')), number


def test_the_picker_starts_off_and_only_a_file_page_turns_it_on():
    assert re.search(r'<input id="picker" type="file" accept="\.xlsx,\.xlsm" disabled>', SHELL.read_text(encoding='utf-8'))
    page = page_part()
    on = page.index('ui.picker.disabled = false;')
    assert page.count('ui.picker.disabled = false;') == 1
    assert page.index("location.protocol !== 'file:'") < on


def test_a_pick_overtaken_by_a_newer_one_is_dropped():
    page = page_part()
    read = page.index('await file.arrayBuffer()')
    assert page.index('if (ui.picker.files[0] !== file) return;', read) > read


def test_the_window_error_handler_takes_only_the_page_own_errors():
    handler = re.search(r"window\.addEventListener\('error', event => \{(.*?)\n  \}\);", page_part(), re.DOTALL)
    assert handler and 'event.filename' in handler.group(1)
    body = handler.group(1)
    assert body.index('event.filename') < body.index('event.preventDefault()')


def test_download_is_a_button_that_space_and_enter_press():
    shell = SHELL.read_text(encoding='utf-8')
    assert '<a id="download" class="button" role="button" download="stand-in.xlsx">' in shell
    page = page_part()
    keys = re.search(r"ui\.download\.addEventListener\('keydown', guarded\(event => \{(.*?)\}\)\);", page, re.DOTALL)
    assert keys and "' '" in keys.group(1) and 'ui.download.click()' in keys.group(1)


def test_a_dropped_download_address_is_revoked_later_not_at_once():
    page = page_part()
    revokes = re.findall(r'[^\n]*URL\.revokeObjectURL[^\n]*', page)
    assert len(revokes) == 1 and 'setTimeout(' in revokes[0], revokes


def test_each_column_tick_has_a_name_a_screen_reader_says():
    page = page_part()
    assert re.search(r'\.ariaLabel = SCREEN\.columnTickName\(', page)
    assert 'columnTickName' in MAKER.read_text(encoding='utf-8').split('const SCREEN = {')[1].split('\n};')[0]


def test_hide_more_locks_the_ticks_and_words_the_cards_as_made():
    page = page_part()
    assert 'tickLocks(sheet, state.screen.hideMore)' in page
    assert 'sheetNotes(sheet,' in page
    assert 'keptText(column, state.screen.hideMore)' in page
    assert 'column.kept' not in page


def test_the_pinned_files_are_never_line_converted():
    # both are sha256-pinned: an eol conversion on checkout would break the pin
    if shutil.which('git') is None:
        pytest.skip('no git')
    paths = ['third-party/sheetjs/xlsx.mini.min.js', 'skills/private-data/skill/stand-in-maker.html']
    ran = subprocess.run(['git', 'check-attr', 'text', '--', *paths], cwd=ROOT, capture_output=True, text=True)
    if ran.returncode != 0:
        pytest.skip('not a git checkout')
    for path in paths:
        assert f'{path}: text: unset' in ran.stdout, ran.stdout
