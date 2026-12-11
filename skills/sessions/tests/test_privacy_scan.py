"""j277 T3: the one name and secret scanner (privacy_scan; spec D3, D4, D5, D11, D20; plan P15). Fake names only:
Quillon (user list), Moraine (project list), Brask (compat list); keys built at run time."""
import bz2
import gzip
import io
import lzma
import socket
import subprocess
import zipfile
import zlib

import pytest

import privacy_scan
from privacy_scan import Entry, Lists

pytestmark = pytest.mark.usefixtures('privacy_git')

PROJECT_ID = '0123456789abcdef' * 2
AWS = 'AKIA' + 'Q' * 16


@pytest.fixture
def lists_folder(tmp_path, monkeypatch):
    folder = tmp_path / 'claude-config' / 'sinter'
    monkeypatch.setattr(privacy_scan, 'LISTS_DIR_OF', lambda env: folder)
    return folder


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / 'project'
    folder.mkdir()
    return folder


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))


def git(cwd, *args):
    done = subprocess.run(['git', '-c', 'user.name=T', '-c', 'user.email=t@example.invalid', *args], cwd=cwd,
                          capture_output=True)
    assert done.returncode == 0, done.stderr.decode(errors='replace')


def hit(entries, text):
    return bool(privacy_scan.matcher_of(entries).hits(text))


# -- matcher (D4) --------------------------------------------------------------------------------------------------

def test_glued_forms_hit():
    assert [hit(['name'], text) for text in ('name_2', 'name123', 'nameOnly', 'myName', 'a name.')] == [True] * 5
    assert [hit(['name'], text) for text in ('rename', 'names', 'NAMEONLY')] == [False] * 3


def test_hump_after_nfkc_before_casefold():
    fullwidth = 'my' + chr(0xFF31) + 'uillon'  # a fullwidth Q: NFKC turns it into Q, a hump after `my`
    assert hit(['quillon'], fullwidth)
    assert not hit(['quillon'], 'myquillon') and not hit(['quillon'], 'MYQUILLON')
    modifier = 'my' + chr(0x1D34) + 'ovrin'  # review M3 (T3): U+1D34 is lowercase until NFKC makes it H
    assert hit(['hovrin'], modifier) and not hit(['hovrin'], 'myhovrin')


def test_invisibles_dropped_before_edges():  # review M3 (T3): a soft hyphen inside a word is no token edge
    assert not hit(['quillon'], 'my' + chr(0xAD) + 'quillon') and hit(['quillon'], 'my ' + chr(0xAD) + 'quillon')


def test_tilde_substring():
    assert hit(['~zeph'], 'theZephyr') and hit(['~zeph'], 'ZEPHYR')
    assert not hit(['zeph'], 'zephyr')


def test_bang_exact_case():
    assert hit(['!Brask'], 'Brask said') and hit(['!Brask'], 'BraskOnly')
    assert not hit(['!Brask'], 'brask said') and not hit(['!Brask'], 'BRASK')


def test_spaced_entry_across_separators():
    hits = ['alice corp', 'alice_corp', 'alice.corp', 'alicecorp', 'Alice-Corp', 'AliceCorp', 'alice  corp']
    assert [hit(['alice corp'], text) for text in hits] == [True] * len(hits)
    assert [hit(['alice corp'], text) for text in ('alice corporate', 'malice corp', 'alice')] == [False] * 3


def test_nfkc_lookalike_hits():
    fullwidth = ''.join(chr(0xFF41 + ord(letter) - ord('a')) for letter in 'quillon')
    bold = ''.join(chr(0x1D41A + ord(letter) - ord('a')) for letter in 'quillon')  # mathematical bold
    for text in (fullwidth, bold, 'quil' + chr(0x200B) + 'lon', 'quil' + chr(0xAD) + 'lon'):
        assert hit(['quillon'], text), ascii(text)


def test_combining_mark_on_a_letter_hits():  # review M1 (T3): a second form with nonspacing marks dropped
    acute = chr(0x301)
    for text in ('Quillon' + acute, 'Quil' + acute + 'lon', 'Quill' + chr(0xF6) + 'n'):
        assert hit(['quillon'], text), ascii(text)
    assert hit(['quill' + chr(0xF6) + 'n'], 'Quillon')  # the entry's form without marks too
    assert privacy_scan.matcher_of(['quillon']).mask('a Quil' + acute + 'lon b') == 'a *** b'  # mark inside the span
    assert not hit(['quillon'], 'my' + acute + 'quillon') and not hit(['quillon'], 'Quillons' + acute)


def test_conjoining_sequences_hit_their_composed_entry():  # review M2 (T3): prefilter and spans see one form
    syllable, jamo = chr(0xAC00), chr(0x1100) + chr(0x1161)
    matcher = privacy_scan.matcher_of([syllable])
    assert matcher.may_hit(jamo) and matcher.hits(jamo) and matcher.mask('x ' + jamo + ' y') == 'x *** y'
    assert privacy_scan.matcher_of([jamo]).hits(syllable)
    assert hit([chr(0x30AC)], chr(0xFF76) + chr(0xFF9E))  # halfwidth KA + voiced sound mark -> GA
    assert hit([chr(0x995) + chr(0x9CB)], chr(0x995) + chr(0x9C7) + chr(0x9BE))  # Bengali two-part vowel sign
    odd = 'Quillon x' + chr(0x301) * 40 + chr(0xFF9E)  # past CLUSTER_LIMIT the parts do not add up: the line masks whole
    assert privacy_scan.matcher_of(['quillon']).mask(odd + '\nok\n') == '***\nok\n'


def test_minus_phrase_passes(root, lists_folder):
    assert not hit(['brask', '-brask street'], 'Brask Street')
    assert hit(['brask', '-brask street'], 'brask said') and hit(['brask', '-brask street'], 'Brask Street, brask')
    write(lists_folder / 'private-names.txt', 'Quillon\n-quillon road  # a street name\n')
    lists = privacy_scan.load_lists(root, {}, None, required=False)
    assert lists.allowed_phrases == ['quillon road']
    matcher = privacy_scan.matcher(lists)
    assert not matcher.hits('at Quillon Road') and matcher.hits('Quillon said')


def test_matcher_of_findings_and_mask():
    matcher = privacy_scan.matcher_of(['quillon', '~zeph'])
    assert matcher.findings('ok\nQuillon and theZephyr\n') == [(2, Entry('quillon', 'C', 1)),
                                                             (2, Entry('~zeph', 'C', 2))]
    assert matcher.mask('ok\nQuillon and theZephyr\n') == 'ok\n*** and the***yr\n'
    assert matcher.mask('clean text') == 'clean text' and matcher.findings('clean text') == []
    assert privacy_scan.matcher_of([]).hits('anything') == []


# -- readings (D5) -------------------------------------------------------------------------------------------------

def test_utf16_odd_offset_hits():
    matcher = privacy_scan.matcher_of(['quillon'])
    for codec in ('utf-16-le', 'utf-16-be'):
        data = b'\x01' + 'note: quillon\n'.encode(codec)  # one stray byte: the text starts at an odd offset
        texts, complete = privacy_scan.readings(data)
        assert complete and any(matcher.hits(text) for text in texts), codec
        found = privacy_scan.scan_text('a.bin', data, matcher, [])
        assert [(finding.line, finding.kind, finding.entry) for finding in found] == [(1, 'private name', 'C1')]


@pytest.mark.parametrize('codec', ['utf-32', 'utf-32-le', 'utf-32-be'])
def test_utf32_text_hits(codec):  # final-b M2: UTF-32 read as such, with its BOM or without
    matcher = privacy_scan.matcher_of(['quillon'])
    data = 'one\nnote: quillon \u4e2d\n'.encode(codec)
    texts, complete = privacy_scan.readings(data)
    assert complete and any(matcher.hits(text) for text in texts)
    found = privacy_scan.scan_text('a.txt', data, matcher, [])
    assert [(finding.line, finding.kind, finding.entry) for finding in found] == [(2, 'private name', 'C1')]
    for stray in (b'', b'\x01'):  # a stray byte before the text shifts every code unit
        assert any(matcher.hits(text) for text in privacy_scan.readings(stray + data)[0]), stray
    lines = [line.decode('utf-8', 'surrogateescape') for line in data.split(b'\n')]  # git splits at the byte
    assert any(matcher.hits(text) for text in privacy_scan.line_readings(lines[1]))


def test_json_escaped_name_hits():
    matcher = privacy_scan.matcher_of(['quillon'])
    found = privacy_scan.scan_text('a.json', b'{"who": "\\u0051uillon"}\n', matcher, [])
    assert [(finding.line, finding.kind) for finding in found] == [(1, 'private name')]


def test_binary_and_invalid_utf8_scanned_without_crash():
    matcher = privacy_scan.matcher_of(['quillon'])
    binary = bytes(range(256)) + b'\xc3\x28 met quillon \xff\xfe\x00\xd8' + bytes(range(255, -1, -1))
    assert ('private name', 'C1') in {(f.kind, f.entry) for f in privacy_scan.scan_text('b.bin', binary, matcher, [])}
    office = io.BytesIO()
    with zipfile.ZipFile(office, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('docProps/core.xml', '<dc:creator>Quillon</dc:creator>')
        archive.writestr('word/document.xml', '<w:t>clean</w:t>')
    for data in (office.getvalue(), gzip.compress(b'by quillon\n')):
        texts, complete = privacy_scan.readings(data)
        assert complete and any(matcher.hits(text) for text in texts)
    texts, complete = privacy_scan.readings(b'PK\x03\x04' + b'\x00' * 40)  # a zip header and nothing behind it
    assert not complete
    assert [f.kind for f in privacy_scan.scan_text('c.zip', b'PK\x03\x04' + b'\x00' * 40, matcher, [])] == [
        'not fully checked']



@pytest.mark.parametrize('form', ['bz2', 'xz', '7z', 'zstd', 'rar', 'lz4'])
def test_compressed_magic_not_fully_checked(form):  # review I1 (T3): D5 compressed parts -> not fully checked
    data = {'bz2': bz2.compress(b'by quillon\n'), 'xz': lzma.compress(b'by quillon\n'),
            '7z': b'7z\xbc\xaf\x27\x1c' + b'\x00' * 30, 'zstd': b'\x28\xb5\x2f\xfd' + b'\x00' * 30,
            'rar': b'Rar!\x1a\x07\x01\x00' + b'\x00' * 30, 'lz4': b'\x04\x22\x4d\x18' + b'\x00' * 30}[form]
    assert privacy_scan.readings(data)[1] is False
    matcher = privacy_scan.matcher_of(['quillon'])
    assert 'not fully checked' in [f.kind for f in privacy_scan.scan_text('a.tar.' + form, data, matcher, [])]


def test_text_starting_bzh_is_read_as_text():  # S1 N3: only a whole bz2 header is compressed data
    matcher = privacy_scan.matcher_of(['quillon'])
    texts, complete = privacy_scan.readings(b'BZhang wrote this with quillon\n')
    assert complete is True and any(matcher.hits(text) for text in texts)
    assert privacy_scan.readings(bz2.compress(b''))[1] is False  # an empty stream: end-of-stream header


def test_opaque_verdict_survives_an_appended_zip():  # S1 N1: a prefixed zip's members never vouch for the prefix
    zipped = io.BytesIO()
    with zipfile.ZipFile(zipped, 'w') as archive:
        archive.writestr('note.txt', 'clean')
    stream = zlib.compress(b'BT (Quillon) Tj ET')
    pdf = b'%PDF-1.4\n1 0 obj << /Filter /FlateDecode >>\nstream\n' + stream + b'\nendstream\nendobj\n'
    for prefix in (bz2.compress(b'by quillon\n'), pdf):
        assert privacy_scan.readings(prefix + zipped.getvalue())[1] is False


def test_pdf_filter_stream_not_fully_checked():  # review I1
    stream = zlib.compress(b'BT (Quillon) Tj ET')
    data = (b'%PDF-1.4\n1 0 obj << /Length ' + str(len(stream)).encode() + b' /Filter /FlateDecode >>\nstream\n' + stream
            + b'\nendstream\nendobj\n%%EOF\n')
    assert privacy_scan.readings(data)[1] is False
    plain = b'%PDF-1.4\n1 0 obj << /Length 18 >>\nstream\nBT (clean) Tj ET\nendstream\nendobj\n%%EOF\n'
    assert privacy_scan.readings(plain)[1] is True


def prefixed_zip(text):
    archive_bytes = io.BytesIO()
    with zipfile.ZipFile(archive_bytes, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('note.txt', text)
    return b'MZ' + b'\x90' * 100 + archive_bytes.getvalue()  # a 102-byte prefix, as a self-extracting archive has


def test_prefixed_zip_members_read():  # review I1: a zip not at offset 0 is opened and its members read
    matcher = privacy_scan.matcher_of(['quillon'])
    texts, complete = privacy_scan.readings(prefixed_zip('by quillon ' * 20))
    assert complete is True and any(matcher.hits(text) for text in texts)
    broken = bytearray(prefixed_zip('by quillon ' * 20))
    start = broken.index(b'note.txt') + len('note.txt')  # deflated data follows the local header's file name
    broken[start:start + 8] = b'\xff' * 8
    assert privacy_scan.readings(bytes(broken))[1] is False


def test_past_scan_limit_utf8_and_runs_only(monkeypatch):  # review M7 (T3): no unbounded readings of a big blob
    import privacy_readings
    monkeypatch.setattr(privacy_readings, 'SCAN_LIMIT', 64)
    matcher = privacy_scan.matcher_of(['quillon'])
    texts, complete = privacy_scan.readings(b'x' * 80 + b' by quillon\n')
    assert complete is False and any(matcher.hits(text) for text in texts)
    wide = b'\x00' * 80 + 'by quillon'.encode('utf-16-le')  # only a UTF-16 reading would show it
    texts, complete = privacy_scan.readings(wide)
    assert complete is False and not any(matcher.hits(text) for text in texts)
    texts, complete = privacy_scan.readings(b'\x00' * 80 + b' by quillon \x00')
    assert complete is False and any(matcher.hits(text) for text in texts)  # printable runs still read
    assert privacy_scan.readings(gzip.compress(b'by quillon\n'))[1] is True  # under the limit: as before
    texts, complete = privacy_scan.readings(prefixed_zip('by quillon'))  # archive past it, members under it
    assert complete is True and any(matcher.hits(text) for text in texts)


def test_scp_remote_is_no_email():  # review M5 (T3): `git@host:owner/repo` is a clone URL, not an address
    text = 'git@github.com:owner/repo.git\nclone git@gitlab.alicecorp.net:team/app\nbob@alicecorp.net\n'
    assert [(f.line, f.kind) for f in privacy_scan.email_findings(text, [])] == [(3, 'email address')]
    assert [f.line for f in privacy_scan.email_findings('ask bob@alicecorp.net: he knows\n', [])] == [1]
    assert privacy_scan.email_findings('git@alicecorp.net\n', []) == []

# -- findings (D20) ------------------------------------------------------------------------------------------------

def test_findings_hold_no_entry_text(root, lists_folder):
    write(lists_folder / 'private-names.txt', '# mine\nQuillon\n')
    matcher = privacy_scan.matcher(privacy_scan.load_lists(root, {}, None, required=False))
    data = f'met Quillon on examplehost\naws = {AWS}\n'.encode()
    found = privacy_scan.scan_text('notes/quillon-plan.md', data, matcher, [('host name', 'examplehost')])
    shown = [privacy_scan.shown(finding) for finding in found]
    assert shown == ['notes/***-plan.md: private name U2', 'notes/***-plan.md:1: private name U2',
                     'notes/***-plan.md:1: run-time term (host name)', 'notes/***-plan.md:2: AWS access key']
    for text in (repr(found), *shown):
        assert 'quillon' not in text.lower() and 'examplehost' not in text and AWS not in text


def test_key_secret_file_and_email_rules():
    assert privacy_scan.key_findings(f'one\nkey {AWS}\n') == [(2, 'AWS access key')]
    for path in ('.env', 'app/.env.local', 'id_rsa', 'keys/server.pem', 'aws-credentials.json', '.npmrc'):
        assert privacy_scan.secret_file(path, []), path
    for path in ('.env.example', 'notes.md', 'environment.py'):
        assert not privacy_scan.secret_file(path, []), path
    assert not privacy_scan.secret_file('tests/fixtures/id_rsa', ['tests/fixtures/'])
    text = 'a@gmail.com b@alicecorp.net c@example.invalid\nd@alicecorp.net\n'
    assert [(f.line, f.kind) for f in privacy_scan.email_findings(text, [])] == [(1, 'email address'),
                                                                                 (2, 'email address')]
    assert privacy_scan.email_findings(text, ['@alicecorp.net']) == []


# -- lists (D3, P15) -----------------------------------------------------------------------------------------------

def test_lists_union(root, lists_folder):
    write(lists_folder / 'private-names.txt', 'Quillon\n')
    write(lists_folder / 'private-names' / f'{PROJECT_ID}.txt', '# clients\nMoraine = a client\n')
    write(root / 'private-names.local.txt', 'Brask\n')
    lists = privacy_scan.load_lists(root, {}, {'id': PROJECT_ID}, required=True)
    assert (lists.user, lists.project, lists.compat) == (
        [Entry('Quillon', 'U', 1)], [Entry('Moraine', 'P', 2)], [Entry('Brask', 'C', 1)])
    found = privacy_scan.matcher(lists).findings('Quillon, Moraine and brask\n')
    assert [f'{entry.list_id}{entry.line}' for _, entry in found] == ['U1', 'P2', 'C1']


def test_worktree_reads_main_checkout_compat_list(tmp_path, lists_folder):
    main = tmp_path / 'main'
    main.mkdir()
    git(main, 'init', '-q', '-b', 'main')
    write(main / 'README.md', 'hello\n')
    git(main, 'add', 'README.md')
    git(main, 'commit', '-q', '-m', 'first')
    git(main, 'worktree', 'add', '-q', '-b', 'side', str(tmp_path / 'linked'))
    write(main / 'private-names.local.txt', 'Brask\n')
    lists = privacy_scan.load_lists(tmp_path / 'linked', {}, None, required=False)
    assert lists.compat == [Entry('Brask', 'C', 1)]


def test_list_absent_not_required_is_empty(root, lists_folder):
    assert privacy_scan.load_lists(root, {}, None, required=False) == Lists([], [], [], [])
    assert privacy_scan.load_lists(root, {}, {'id': PROJECT_ID}, required=False) == Lists([], [], [], [])


def test_list_folder_at_path_unreadable_both_modes(root, lists_folder):
    user = lists_folder / 'private-names.txt'
    user.mkdir(parents=True)
    for required in (True, False):
        with pytest.raises(privacy_scan.ListsUnreadable) as caught:
            privacy_scan.load_lists(root, {}, {'id': PROJECT_ID}, required=required)
        assert caught.value.path == user and str(user) in str(caught.value)
    user.rmdir()
    write(user, 'Quillon\n')
    project = lists_folder / 'private-names' / f'{PROJECT_ID}.txt'
    project.parent.mkdir(parents=True)
    project.write_bytes(b'Mor\xffaine\n')  # not UTF-8
    with pytest.raises(privacy_scan.ListsUnreadable) as caught:
        privacy_scan.load_lists(root, {}, {'id': PROJECT_ID}, required=False)
    assert caught.value.path == project
    project.unlink()
    (root / 'private-names.local.txt').mkdir()
    with pytest.raises(privacy_scan.ListsUnreadable) as caught:
        privacy_scan.load_lists(root, {}, None, required=False)
    assert caught.value.path == root / 'private-names.local.txt'


def test_empty_user_list_required_missing(root, lists_folder):
    user = lists_folder / 'private-names.txt'
    write(user, '# only a comment\n\n')
    write(lists_folder / 'private-names' / f'{PROJECT_ID}.txt', '')
    with pytest.raises(privacy_scan.ListsMissing) as caught:
        privacy_scan.load_lists(root, {}, {'id': PROJECT_ID}, required=True)
    assert caught.value.path == user and str(user) in str(caught.value)
    assert privacy_scan.load_lists(root, {}, {'id': PROJECT_ID}, required=False).user == []
    write(user, 'Quillon\n')
    assert privacy_scan.load_lists(root, {}, {'id': PROJECT_ID}, required=True).project == []  # may be empty
    other = 'f' * 32
    with pytest.raises(privacy_scan.ListsMissing) as caught:
        privacy_scan.load_lists(root, {}, {'id': other}, required=True)
    assert caught.value.path == lists_folder / 'private-names' / f'{other}.txt'


# -- run-time terms ------------------------------------------------------------------------------------------------

def test_url_owner_term_only_with_owner_terms(tmp_path, monkeypatch):
    monkeypatch.setattr(socket, 'gethostname', lambda: 'examplehost-box')
    repo = tmp_path / 'repo'
    repo.mkdir()
    git(repo, 'init', '-q')
    url = 'https://github.com/alicecorp/secret-repo.git'
    with_owner = privacy_scan.run_time_terms({}, repo, [url], owner_terms=True)
    without = privacy_scan.run_time_terms({}, repo, [url], owner_terms=False)
    assert ('url owner', 'alicecorp') in with_owner and ('url', 'github.com/alicecorp/secret-repo') in with_owner
    assert not [term for term in without if term[0] == 'url owner']
    assert ('host name', 'examplehost-box') in without
