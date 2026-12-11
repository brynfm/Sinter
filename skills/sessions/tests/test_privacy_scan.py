"""j277 T3: the one name and secret scanner (privacy_scan; spec D3, D4, D5, D11, D20; plan P15). Fake names only:
Quillon (user list), Moraine (project list), Brask (compat list); keys built at run time."""
import gzip
import io
import socket
import subprocess
import zipfile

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
