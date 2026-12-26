"""j205 D4/D5 (spec docs/2026-11-27-two-repos-spec.md): the outgoing tree of a publish and the checks before its push
(sinterlib/publish_checks.py). Temp repos under tmp_path only; home and git config redirected; the private-names list
is a temp file of invented words. Fake keys are built from parts at run time: no key-shaped literal in this file."""
import base64
import fnmatch
import gzip
import io
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import zipfile
import zlib
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pytest

import helpers  # puts the repo root on sys.path
from sinterlib import pack, proven, publish
from sinterlib import publish_checks as checks
from sinterlib.config import Refusal

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 11, 27, 9, 30, 15, tzinfo=timezone.utc)
EPOCH = int(NOW.timestamp())
STAMP = '2026-11-27 09:30Z'
PERSON = checks.IDENTITY  # never a literal here (j214: the main repo's IDENTITY is checked by the replace tool)
GITHUB = 'ghp_' + 'a' * 36
BACKSLASH = chr(92)  # no backslash literal: written test text has lost them before
NAMES = ['zebulon', '~quiddle']
HOST = 'brackenhollow-box'  # socket.gethostname() in every test: invented
NAMES_FILE = 'zebulon\n~quiddle = a stand-in\n# a comment line\n'
IMAGE = bytes(range(256))
TEMPLATE_FILES = {
    '.gitignore': 'private-names.local.txt\n',
    'README.md': 'Sinter readme\n',
    'sinter.py': 'print("sinter")\n',
    'docs/plan.md': 'owner plan\n',
    'docs/sub/deep.md': 'owner deep\n',
    'docs/linux-team-sandbox.md': 'colleague doc\n',
    'skills/x/docs/notes.md': 'skill notes\n',
    'skills/x/docs/sub/more.md': 'more notes\n',
    'skills/x/skill/SKILL.md': 'skill\n',
    'skills/x/tests/test_y.py': 'def test_y(): pass\n',
    'mods/docs/design.md': 'mods design\n',
    'mods/m/main.py': 'main\n',
    'tests/test_thing.py': 'def test_thing(): pass\n',
}
EXPECTED_MARKED = [
    '/docs/** export-ignore publish-ignore',
    '/docs/linux-team-sandbox.md -export-ignore -publish-ignore',
    '/skills/*/docs export-ignore publish-ignore',
    '/skills/*/docs/** export-ignore publish-ignore',
    '/mods/docs export-ignore publish-ignore',
    '/mods/docs/** export-ignore publish-ignore',
]


def git(repo, *args, stdin=None, env=None):
    done = subprocess.run(['git', *args], cwd=repo, input=stdin, capture_output=True, env=env)
    if done.returncode != 0:
        raise AssertionError(f'git {args}: {done.stderr.decode(errors="replace")}')
    return done.stdout


def text(repo, *args, stdin=None):
    return git(repo, *args, stdin=stdin).decode().strip()


def isolate(patch, root):
    patch.setattr(socket, 'gethostname', lambda: HOST)
    config_file = root / 'gitconfig'
    config_file.write_text('[user]\n\tname = Test Author\n\temail = author@example.invalid\n'
                           '[init]\n\tdefaultBranch = main\n[core]\n\tautocrlf = false\n', encoding='utf-8')
    home = root / 'home'
    home.mkdir(exist_ok=True)
    for name, value in {'HOME': str(home), 'USERPROFILE': str(home), 'GIT_CONFIG_GLOBAL': str(config_file),
                        'GIT_CONFIG_NOSYSTEM': '1'}.items():
        patch.setenv(name, value)
    for name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE'):
        patch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def isolated_git(tmp_path_factory, monkeypatch):
    isolate(monkeypatch, tmp_path_factory.mktemp('gitenv'))


def write(repo, files):
    for name, content in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, str):
            path.write_text(content, encoding='utf-8', newline='\n')
        else:
            path.write_bytes(content)


@pytest.fixture(scope='session')
def template(tmp_path_factory):
    root = tmp_path_factory.mktemp('template')
    patch = pytest.MonkeyPatch()  # session scope: env set by hand, the autouse fixture is per test
    isolate(patch, root)
    try:
        repo = root / 'repo'
        repo.mkdir()
        git(repo, 'init', '-q', '-b', 'main')
        shutil.copyfile(ROOT / '.gitattributes', repo / '.gitattributes')  # the real file, read only
        write(repo, TEMPLATE_FILES)
        (repo / pack.PRIVATE_NAMES).write_text(NAMES_FILE, encoding='utf-8')
        git(repo, 'add', '-A')
        git(repo, 'commit', '-q', '-m', 'template')
    finally:
        patch.undo()
    return repo


@pytest.fixture
def repo(template, tmp_path):
    target = tmp_path / 'repo'
    shutil.copytree(template, target)
    return target


def head(repo):
    return text(repo, 'rev-parse', 'HEAD')


def commit(repo, files=None, remove=(), message='work'):
    write(repo, files or {})
    for name in remove:
        git(repo, 'rm', '-q', '--', name)
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '--allow-empty', '-m', message)
    return head(repo)


def tree_paths(repo, treeish):
    listing = git(repo, 'ls-tree', '-r', '-z', '--name-only', '--full-tree', treeish).decode()
    return [path for path in listing.split('\0') if path]


def publish_message(good):
    return f'Publish {STAMP}\n\nPublished-from: {good}\n'


def raw_commit(repo, tree, parent=None, *, epoch=EPOCH, offset='+0000', extra='', message):
    """A commit object written byte for byte: the publish name and email, the given time and offset."""
    lines = [f'tree {tree}', *([f'parent {parent}'] if parent else []),
             f'author {PERSON} {epoch} {offset}', f'committer {PERSON} {epoch} {offset}']
    body = '\n'.join(lines) + '\n' + extra + '\n' + message
    return text(repo, 'hash-object', '-t', 'commit', '-w', '--stdin', stdin=body.encode())


def outgoing(repo, good, *, tree=None, shared_tip=None, message=None):
    built, ignored = checks.build_tree(repo, good)
    message = publish_message(good) if message is None else message
    new = raw_commit(repo, tree or built, shared_tip, message=message)
    return checks.Outgoing(repo=repo, new=new, good=good, shared_tip=shared_tip, ignored=ignored, message=message,
                           now=NOW)


def clean(o, *, names=NAMES, terms=(), allow=(), binary_rule=True):
    return checks.content_clean(o, list(names), list(terms), list(allow), binary_rule=binary_rule)


def content_of(repo, files, *, names=None, terms=(), message=None):
    """C2 and C3 reasons for the template plus `files`; names from the temp list unless given."""
    o = outgoing(repo, commit(repo, files), message=message)
    return clean(o, names=pack._names(repo) if names is None else names, terms=terms)


def zipped(members):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return buffer.getvalue()


# D5: the outgoing tree


def test_the_colleague_doc_is_linux_team_sandbox_only():
    assert checks.COLLEAGUE_DOCS == frozenset({'docs/linux-team-sandbox.md'})
    assert 'macos-clone' not in (ROOT / '.gitattributes').read_text(encoding='utf-8')
    assert not (ROOT / 'docs/macos-clone.md').exists()


def test_build_tree_drops_docs_keeps_colleague_docs(repo):
    good = head(repo)
    tree, ignored = checks.build_tree(repo, good)
    paths = tree_paths(repo, tree)
    assert sorted(path for path in paths if path.startswith('docs/')) == ['docs/linux-team-sandbox.md']
    assert not [path for path in paths if re.match(r'skills/[^/]+/docs/', path)]
    assert not [path for path in paths if path.startswith('mods/docs/')]
    for kept in ('tests/test_thing.py', 'skills/x/tests/test_y.py', 'skills/x/skill/SKILL.md', 'mods/m/main.py',
                 'README.md', '.gitattributes'):
        assert kept in paths
    assert ignored == frozenset(tree_paths(repo, good)) - frozenset(paths)
    assert {'docs/sub/deep.md', 'skills/x/docs/sub/more.md', 'mods/docs/design.md'} <= ignored


def test_build_tree_uses_goods_attributes_not_work_tree(repo):
    good = head(repo)
    attributes = (repo / '.gitattributes').read_text(encoding='utf-8')
    write(repo, {'.gitattributes': attributes.replace(' publish-ignore', '') + '/README.md publish-ignore\n',
                 'docs/.gitattributes': '* -publish-ignore\n'})
    git(repo, 'add', '.gitattributes')  # staged in the home index too
    tree, ignored = checks.build_tree(repo, good)
    paths = tree_paths(repo, tree)
    assert 'docs/plan.md' not in paths and 'docs/plan.md' in ignored
    assert 'README.md' in paths and 'README.md' not in ignored


def test_build_tree_refuses_on_git_failure(repo):
    with pytest.raises(Refusal, match='git read-tree failed: fatal'):
        checks.build_tree(repo, '0' * 40)


def test_build_tree_refuses_a_valued_attribute_or_a_local_override(repo):
    attributes = (repo / '.gitattributes').read_text(encoding='utf-8')
    valued = commit(repo, {'.gitattributes': attributes + '/README.md publish-ignore=maybe\n'})
    with pytest.raises(Refusal, match='publish-ignore'):
        checks.build_tree(repo, valued)
    good = commit(repo, {'.gitattributes': attributes})
    local = repo / '.git' / 'info' / 'attributes'
    local.parent.mkdir(exist_ok=True)
    local.write_text('/docs/** -publish-ignore\n', encoding='utf-8')
    with pytest.raises(Refusal, match='info/attributes'):
        checks.build_tree(repo, good)


def test_build_tree_leaves_home_index_and_work_tree(repo):
    good = head(repo)
    write(repo, {'staged.txt': 'staged\n'})
    git(repo, 'add', 'staged.txt')
    write(repo, {'README.md': 'changed, not staged\n'})
    quiet = {**os.environ, 'GIT_OPTIONAL_LOCKS': '0'}
    status_args = ('status', '--porcelain=v1', '-z', '--untracked-files=all')
    status = git(repo, *status_args, env=quiet)
    index = (repo / '.git' / 'index').read_bytes()
    checks.build_tree(repo, good)
    assert (repo / '.git' / 'index').read_bytes() == index
    assert git(repo, *status_args, env=quiet) == status
    assert b'A  staged.txt\0' in status and b' M README.md\0' in status
    assert (repo / 'README.md').read_text(encoding='utf-8') == 'changed, not staged\n'


def test_publish_ignore_only_on_docs():
    lines = (ROOT / '.gitattributes').read_text(encoding='utf-8').splitlines()
    rules = [line for line in lines if not line.startswith('#')]
    assert [line for line in rules if 'publish-ignore' in line] == EXPECTED_MARKED
    assert len([line for line in lines if line.startswith('#') and 'publish-ignore' in line]) == 1
    for unchanged in ('/tests export-ignore', '/tests/** export-ignore', '/CLAUDE.md export-ignore',
                      '/benchmark export-ignore', '/.github export-ignore'):
        assert unchanged in rules


def test_no_test_target_names_a_path_that_never_publishes():
    """j214 final I3: .claude/tests.json publishes, publish-ignore paths do not: a target naming one fails every full
    run on a public clone (pytest exit 4). Such suites run by hand (docs/j489, docs/j214)."""
    ignored = [line.split()[0].lstrip('/') for line in EXPECTED_MARKED if ' publish-ignore' in line]
    kept = {line.split()[0].lstrip('/') for line in EXPECTED_MARKED if ' -publish-ignore' in line}

    def private(text: str) -> bool:
        probe = text.split('*', 1)[0].rstrip('/') + '/x'  # a file under the path, or under a glob's fixed part
        return text not in kept and any(fnmatch.fnmatchcase(probe, pattern) for pattern in ignored)
    targets = json.loads((ROOT / '.claude' / 'tests.json').read_text(encoding='utf-8'))['targets']
    found = [(target['name'], text) for target in targets
             for text in [*target.get('paths', []), *target['command']]
             if not text.startswith('-') and '{' not in text and private(text)]
    assert found == []


# C1, C1b: tree


def test_c1_extra_path_refused(repo):
    good = head(repo)
    whole = text(repo, 'rev-parse', f'{good}^{{tree}}')
    reasons = checks.tree_matches(outgoing(repo, good, tree=whole))
    assert 'C1 docs/plan.md: in the outgoing tree, not in good minus the ignored paths' in reasons
    assert checks.tree_matches(outgoing(repo, good)) == []


def test_c1_stale_path_refused(repo):
    stale, _ = checks.build_tree(repo, head(repo))
    good = commit(repo, {'README.md': 'newer readme\n', 'added.txt': 'added\n'}, remove=['sinter.py'])
    reasons = checks.tree_matches(outgoing(repo, good, tree=stale))
    assert 'C1 README.md: differs from good (mode, type or object)' in reasons
    assert 'C1 sinter.py: in the outgoing tree, not in good minus the ignored paths' in reasons
    assert 'C1 added.txt: in good, missing from the outgoing tree' in reasons


def test_c1b_new_top_refused_unless_named(repo):
    first = outgoing(repo, head(repo))
    assert checks.top_level_known(first, []) == []  # first publish: the plan prints every entry
    o = outgoing(repo, commit(repo, {'newdir/file.txt': 'new\n'}), shared_tip=first.new)
    assert 'newdir' in checks.top_level(o) and 'README.md' in checks.top_level(o)
    assert checks.top_level_known(o, []) == [
        'C1b newdir: new top-level entry, not in the published tip; name it with --new-top newdir']
    assert checks.top_level_known(o, ['newdir']) == []


# C2, C3: content


def test_c2_utf16_name_found(repo):
    c2, _ = content_of(repo, {'notes.txt': 'first line\nsecond\nhere is ZEBULON now\n'.encode('utf-16')})
    assert 'C2 notes.txt:3: private name' in c2
    assert not [reason for reason in c2 if 'other binary' in reason]  # UTF-16 with its BOM is text


def test_c2_name_in_zip_member(repo):
    c2, _ = content_of(repo, {'pack.zip': zipped({'inner.txt': 'clean\nthe zebulon plan\n'}),
                              'notes.txt.gz': gzip.compress(b'one\ntwo\nthe quiddle list\n', mtime=0)})
    assert 'C2 pack.zip!inner.txt:2: private name' in c2
    assert 'C2 notes.txt.gz (unpacked):3: private name' in c2
    assert not [reason for reason in c2 if 'other binary' in reason]  # text members: no binary rule


def test_c2_name_in_member_name(repo):
    c2, _ = content_of(repo, {'pack.zip': zipped({'zebulon-notes.txt': 'clean\n'})})
    assert 'C2 pack.zip!***-notes.txt (member name): private name' in c2


def test_c2_binary_member_makes_archive_binary(repo):
    o = outgoing(repo, commit(repo, {'pack.zip': zipped({'image.bin': IMAGE, 'read.txt': 'clean\n'})}))
    reason = 'C2 pack.zip: other binary, new or changed since the published tip; allow with --allow-binary pack.zip'
    assert reason in clean(o)[0]
    assert reason not in clean(o, allow=['pack.zip'])[0]


def test_c2_name_in_path(repo):
    c2, _ = content_of(repo, {'notes/zebulon-plan.md': 'clean\n'})
    assert 'C2 notes/***-plan.md (path): private name' in c2


def test_c2_run_time_term_found_with_kind(repo):
    remote = 'https://github.com/' + 'quorvath/secret-repo.git'
    env = {'USERNAME': 'qtester', 'COMPUTERNAME': 'QBOX-4471', 'USERPROFILE': 'C:/Users/qtester', 'HOME': ''}
    terms = checks.run_time_terms(env, repo, [remote])
    windows_home = BACKSLASH.join(['C:', 'Users', 'qtester'])
    for term in [('user name', 'qtester'), ('host name', 'QBOX-4471'), ('home path', 'C:/Users/qtester'),
                 ('home path', windows_home), ('git name', 'Test Author'), ('git email', 'author@example.invalid'),
                 ('url', 'github.com/quorvath/secret-repo'), ('url owner', 'quorvath')]:
        assert term in terms
    assert all(value for _, value in terms)  # empty values dropped: HOME was empty
    c2, _ = content_of(repo, {'README.md': 'intro\nbuilt on qbox-4471 today\n'}, terms=terms)
    assert 'C2 README.md:2: run-time term (host name)' in c2


def test_c2_short_term_whole_word_only(repo):
    c2, _ = content_of(repo, {'a.txt': 'the qbxlong word\n', 'b.txt': 'one\nsee qbx here\n'},
                       terms=[('user name', 'qbx')])
    assert 'C2 b.txt:2: run-time term (user name)' in c2
    assert not [reason for reason in c2 if reason.startswith('C2 a.txt')]
    c2, _ = content_of(repo, {'c.txt': 'theqbxqbxword\n'}, terms=[('user name', 'qbxqbx')])  # 6+: inside words
    assert 'C2 c.txt:1: run-time term (user name)' in c2


def test_c2_missing_list_refused(repo):
    c2, _ = content_of(repo, {'a.txt': 'clean\n'}, names=[])
    assert c2 == ['C2 no private-names list']
    (repo / pack.PRIVATE_NAMES).unlink()
    c2, _ = content_of(repo, {'b.txt': 'clean\n'})  # names from pack._names: the list is gone
    assert c2 == ['C2 no private-names list']


def test_c2_unknown_binary_refused_unless_allowed(repo):
    reason = 'C2 img.bin: other binary, new or changed since the published tip; allow with --allow-binary img.bin'
    first = outgoing(repo, commit(repo, {'img.bin': IMAGE}))
    assert reason in clean(first)[0]
    assert reason not in clean(first, allow=['img.bin'])[0]
    assert reason not in clean(first, binary_rule=False)[0]
    later = outgoing(repo, commit(repo, {'other.txt': 'other\n'}), shared_tip=first.new)
    assert reason not in clean(later)[0]  # the same blob as the shared tip's
    changed = outgoing(repo, commit(repo, {'img.bin': IMAGE + b'more'}), shared_tip=first.new)
    assert reason in clean(changed)[0]


def test_c2_reason_never_echoes_name(repo):
    files = {'zebulon/notes.txt': 'see zebulon here\n', 'bigquiddlething.md': 'clean\n',
             'pack.zip': zipped({'zebulon.txt': 'quiddle inside\n'}), 'host.txt': 'on qhostbox\n',
             'wide.txt': 'the Zebulon file\n'.encode('utf-16')}
    c2, c3 = content_of(repo, files, message=f'Publish {STAMP}\n\nfor zebulon\n',
                        terms=[('host name', 'qhostbox')])
    assert len(c2) >= 6
    for reason in c2 + c3:
        assert 'zebulon' not in reason.lower() and 'quiddle' not in reason.lower() and 'qhostbox' not in reason


def test_c3_key_in_message(repo):
    message = f'Publish {STAMP}\n\ntoken {GITHUB}\n'
    _, c3 = content_of(repo, {'keyfile.txt': f'one\n{GITHUB}\n', f'k-{GITHUB}.txt': 'x\n'}, message=message)
    assert 'C3 message:3: GitHub token' in c3
    assert 'C3 keyfile.txt:2: GitHub token' in c3
    assert 'C3 k-***.txt (path): GitHub token' in c3
    assert not [reason for reason in c3 if GITHUB in reason]


# C5, C6, C7: identity and reach


def test_c5_raw_object_exact(repo):
    good = head(repo)
    o = outgoing(repo, good)
    tree = text(repo, 'rev-parse', f'{o.new}^{{tree}}')
    expected = (f'tree {tree}\nauthor {PERSON} {EPOCH} +0000\ncommitter {PERSON} {EPOCH} +0000\n\n'
                + publish_message(good)).encode()
    assert git(repo, 'cat-file', 'commit', o.new) == expected
    assert checks.identity_exact(o) == []
    encoded = raw_commit(repo, tree, extra='encoding ISO-8859-1\n', message=o.message)
    assert checks.identity_exact(replace(o, new=encoded)) == [f'C5 commit {encoded}: extra header encoding']
    later = raw_commit(repo, tree, epoch=EPOCH + 3600, message=o.message)  # header time is not the message's
    assert checks.identity_exact(replace(o, new=later)) == [
        f'C5 commit {later}: author line differs from the expected',
        f'C5 commit {later}: committer line differs from the expected']
    assert 'C5 message: not the publish message for now and good' in checks.identity_exact(
        replace(o, message='Publish\n'))
    assert checks.identity_exact(replace(o, now=NOW.replace(tzinfo=None))) == ['C5 now: not an aware UTC time']


def test_c5_local_offset_caught(repo):
    o = outgoing(repo, head(repo))
    tree = text(repo, 'rev-parse', f'{o.new}^{{tree}}')
    local = raw_commit(repo, tree, offset='+0100', message=o.message)
    assert checks.identity_exact(replace(o, new=local)) == [
        f'C5 commit {local}: author line differs from the expected',
        f'C5 commit {local}: committer line differs from the expected']


def test_c6_private_commit_reachable_refused(repo):
    good = head(repo)
    tree, _ = checks.build_tree(repo, good)
    private = raw_commit(repo, tree, offset='+0100', message='ordinary work\n')
    shared = raw_commit(repo, tree, private, message=publish_message(good))
    assert checks.reach_only_publish(outgoing(repo, good, shared_tip=shared)) == [
        f'C6 commit {private}: not a publish commit']
    publish_root = raw_commit(repo, tree, message=publish_message(good))
    assert checks.reach_only_publish(outgoing(repo, good, shared_tip=publish_root)) == []
    assert checks.reach_only_publish(outgoing(repo, good)) == []  # first publish
    stray = replace(outgoing(repo, good, shared_tip=private), shared_tip=publish_root)
    reasons = checks.reach_only_publish(stray)
    assert f'C6 commit {private}: reachable from new, not from the published tip' in reasons
    assert f"C6 commit {publish_root}: in the published tip's history, not reachable from new" in reasons


def test_c7_foreign_tip_refused(repo):
    good = head(repo)
    tree, _ = checks.build_tree(repo, good)
    foreign = raw_commit(repo, tree, offset='+0100', message='ordinary work\n')
    assert checks.tip_is_publish(repo, foreign) == [f'C7 published tip {foreign}: not a publish commit']
    assert not checks.is_publish_commit(repo, foreign)
    publish = raw_commit(repo, tree, message=publish_message(good))
    assert checks.is_publish_commit(repo, publish)
    assert checks.tip_is_publish(repo, publish) == []
    assert checks.tip_is_publish(repo, None) == []


# Fix round (task-2-review I1, I2, M1, M2, M3)


def first_member_data_offset(data):
    """Where the first zip member's stored bytes start: after its local header, name and extra field."""
    name_length = int.from_bytes(data[26:28], 'little')
    extra_length = int.from_bytes(data[28:30], 'little')
    return 30 + name_length + extra_length


def deflate_corrupt_zip():
    data = bytearray(zipped({'inner.txt': 'clean words ' * 40}))
    data[first_member_data_offset(data)] = 0x07  # deflate block type 3: reserved, zlib refuses it
    return bytes(data)


def lzma_corrupt_zip():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_LZMA) as archive:
        archive.writestr('inner.txt', 'clean words ' * 40)
    data = bytearray(buffer.getvalue())
    start = first_member_data_offset(data) + 9  # past the 4-byte LZMA header and 5 property bytes
    data[start:start + 8] = b'\xff' * 8
    return bytes(data)


def corrupt_gzip():
    data = bytearray(gzip.compress(b'clean words ' * 40, mtime=0))
    data[10] = 0x07  # first deflate byte after the 10-byte gzip header
    return bytes(data)


def encrypted_zip():
    """A zip whose member carries the encrypted flag (general purpose bit 0) in both headers."""
    data = bytearray(zipped({'inner.txt': 'clean\n'}))
    data[6] |= 1
    central = data.find(b'PK\x01\x02')
    data[central + 8] |= 1
    return bytes(data)


def unreadable(path):
    return f'C2 {path}: archive not fully readable'


def test_c2_corrupt_archive_refused_not_raised(repo):
    files = {'deflate.zip': deflate_corrupt_zip(), 'lzma.zip': lzma_corrupt_zip(), 'body.gz': corrupt_gzip()}
    o = outgoing(repo, commit(repo, files))
    c2, _ = clean(o)
    for path in files:
        assert unreadable(path) in c2
        assert not [reason for reason in c2 if reason.startswith(f'C2 {path}: other binary')]


def test_c2_unreadable_archive_not_cleared_by_allow(repo, monkeypatch):
    nested = zipped({'inner.zip': zipped({'deep.txt': 'clean\n'})})
    files = {'locked.zip': encrypted_zip(), 'nested.zip': nested,
             'big.zip': zipped({'a.txt': 'x' * 64, 'b.txt': 'y' * 64}), 'big.gz': gzip.compress(b'z' * 64, mtime=0)}
    o = outgoing(repo, commit(repo, files))
    monkeypatch.setattr(checks, 'UNPACK_LIMIT', 32)
    for allow, binary_rule in ((list(files), True), ((), False)):
        c2, _ = clean(o, allow=allow, binary_rule=binary_rule)
        for path in files:
            assert unreadable(path) in c2
    monkeypatch.setattr(checks, 'UNPACK_LIMIT', 256 * 1024 * 1024)
    c2, _ = clean(o)
    assert unreadable('big.zip') not in c2 and unreadable('big.gz') not in c2
    image = outgoing(repo, commit(repo, {'pack.zip': zipped({'image.bin': IMAGE})}))
    assert unreadable('pack.zip') not in clean(image)[0]  # fully read, binary member: plain other binary


def test_build_tree_refuses_root_attributes_missing_or_not_a_file(repo):
    missing = commit(repo, remove=['.gitattributes'])
    with pytest.raises(Refusal, match='root .gitattributes'):
        checks.build_tree(repo, missing)
    restored = commit(repo, {'.gitattributes': (ROOT / '.gitattributes').read_text(encoding='utf-8')})
    checks.build_tree(repo, restored)
    target = text(repo, 'hash-object', '-w', '--stdin', stdin=b'elsewhere/attributes')
    git(repo, 'update-index', '--add', '--cacheinfo', f'120000,{target},.gitattributes')
    git(repo, 'commit', '-q', '-m', 'attributes as a link')
    linked = head(repo)
    assert git(repo, 'ls-tree', linked, '.gitattributes').startswith(b'120000 ')
    with pytest.raises(Refusal, match='root .gitattributes'):
        checks.build_tree(repo, linked)


@pytest.mark.parametrize('rule', ['* publish-ignore', '* -publish-ignore', '* !publish-ignore',
                                  '* publish-ignore=kept'])
def test_build_tree_refuses_publish_ignore_in_other_attributes(repo, rule):
    good = commit(repo, {'docs/sub/.gitattributes': rule + '\n'})
    with pytest.raises(Refusal, match='docs/sub/.gitattributes'):
        checks.build_tree(repo, good)


def test_build_tree_allows_other_attributes_without_publish_ignore(repo):
    good = commit(repo, {'skills/x/.gitattributes': '*.md text eol=lf\n'})
    _, ignored = checks.build_tree(repo, good)
    assert 'docs/plan.md' in ignored


def test_build_tree_refuses_empty_ignored_set_with_owner_docs(repo):
    attributes = (ROOT / '.gitattributes').read_text(encoding='utf-8')
    dropped = commit(repo, {'.gitattributes': attributes.replace(' publish-ignore', '')})
    with pytest.raises(Refusal, match='docs/'):
        checks.build_tree(repo, dropped)
    owner_docs = ['docs/plan.md', 'docs/sub/deep.md', 'skills/x/docs/notes.md', 'skills/x/docs/sub/more.md',
                  'mods/docs/design.md']
    only_colleague = commit(repo, remove=owner_docs)
    _, ignored = checks.build_tree(repo, only_colleague)  # no owner docs anywhere: nothing to drop
    assert 'docs/plan.md' not in ignored


def test_c5_shared_tip_not_a_full_hash(repo):
    o = outgoing(repo, head(repo))
    reasons = checks.identity_exact(replace(o, shared_tip='refs/sinter/shared/main'))
    assert reasons == ['C5 published tip: not a full hash']


def test_mask_reasons_masks_names_terms_and_keys():
    reasons = ['C1 docs/zebulon.md: in good', f'C1 k-{GITHUB}.txt: x', 'C1b bigquiddlething: new', 'C1 qhost.txt: y']
    masked = checks.mask_reasons(reasons, NAMES, [('host name', 'qhost')])
    assert masked == ['C1 docs/***.md: in good', 'C1 k-***.txt: x', 'C1b big***thing: new', 'C1 ***.txt: y']


def test_every_check_masks_its_reasons(repo):
    first = outgoing(repo, head(repo))
    good = commit(repo, {'zebulon-dir/notes.txt': 'clean\n', 'quiddle.txt': 'clean\n'})
    o = outgoing(repo, good, tree=text(repo, 'rev-parse', f'{first.good}^{{tree}}'), shared_tip=first.new)
    c1 = checks.tree_matches(o, names=NAMES)
    assert 'C1 zebulon-dir/notes.txt: in good, missing from the outgoing tree' not in c1
    assert 'C1 ***-dir/notes.txt: in good, missing from the outgoing tree' in c1
    built = outgoing(repo, good, shared_tip=first.new)
    c1b = checks.top_level_known(built, [], names=NAMES)
    assert 'C1b ***-dir: new top-level entry, not in the published tip; name it with --new-top ***-dir' in c1b
    reasons = (c1 + c1b + checks.identity_exact(o, names=NAMES) + checks.reach_only_publish(o, names=NAMES)
               + checks.tip_is_publish(repo, first.new, names=NAMES))
    for reason in reasons:
        assert 'zebulon' not in reason.lower() and 'quiddle' not in reason.lower()


# Fix round (task-4-review I2): one scan per unique blob across commits

def test_blob_findings_cache_scans_each_unique_blob_once(repo, monkeypatch):
    first = commit(repo, {'pack.zip': zipped({'inner.txt': 'the zebulon plan\n'}), 'a.txt': 'clean\n'})
    second = commit(repo, {'b.txt': 'the quiddle list\n'})
    third = commit(repo, {'a.txt': 'the zebulon note\n'})
    expected = [clean(outgoing(repo, good)) for good in (first, second, third)]
    calls = []
    real = checks._text_findings

    def spy(scanner, data, lists, *depth):
        calls.append(data)
        return real(scanner, data, lists, *depth)
    monkeypatch.setattr(checks, '_text_findings', spy)
    cache = {}
    outs = [outgoing(repo, good) for good in (first, second, third)]
    got = [checks.content_clean(o, NAMES, [], [], binary_rule=False, blob_findings=cache) for o in outs]
    blobs = {line.split()[2] for o in outs for line in text(repo, 'ls-tree', '-r', '--full-tree', o.new).splitlines()}
    assert len(calls) == len(blobs) + 1, (len(calls), len(blobs))  # +1: the one member of the archive
    assert set(cache) == blobs
    assert got == [clean(outgoing(repo, good), binary_rule=False) for good in (first, second, third)]
    assert any('pack.zip!inner.txt' in reason for reason in got[0][0]) and expected
    calls.clear()
    assert checks.content_clean(outgoing(repo, first), NAMES, [], [], binary_rule=False, blob_findings=cache) == got[0]
    assert calls == []


def test_blob_findings_cache_keeps_the_binary_rule_per_commit(repo):
    first = commit(repo, {'pic.bin': IMAGE})
    second = commit(repo, {'other.txt': 'plain\n'})
    cache = {}
    one = checks.content_clean(outgoing(repo, first), NAMES, [], [], blob_findings=cache)
    two = checks.content_clean(outgoing(repo, second), NAMES, [], [], blob_findings=cache)
    assert any('pic.bin: other binary' in reason for reason in one[0])
    assert any('pic.bin: other binary' in reason for reason in two[0])
    allowed = checks.content_clean(outgoing(repo, second), NAMES, [], ['pic.bin'], blob_findings=cache)
    assert not any('other binary' in reason for reason in allowed[0])


@pytest.mark.parametrize('dropped', ['/docs/**', '/skills/*/docs', '/mods/docs'])
def test_build_tree_refuses_any_unmarked_owner_docs_area(repo, dropped):
    """T2-m4: other publish-ignore lines kept, so something is ignored; one owner-docs area left unmarked refuses."""
    attributes = (ROOT / '.gitattributes').read_text(encoding='utf-8')
    kept = ''.join(line + chr(10) for line in attributes.splitlines() if not line.startswith(dropped))
    assert kept != attributes
    good = commit(repo, {'.gitattributes': kept})
    with pytest.raises(Refusal, match='not marked publish-ignore'):
        checks.build_tree(repo, good)


def test_git_email_domain_is_a_term_unless_a_public_host(repo, monkeypatch, tmp_path):
    """N3: the domain of the global git email, alone, is a term; a public mail host or a reserved name is not."""
    config = tmp_path / 'other.gitconfig'
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(config))
    git(repo, 'config', '--file', str(config), 'user.email', 'q.tester@quorvathlabs.net')
    terms = checks.run_time_terms({}, repo, [])
    assert ('git email domain', 'quorvathlabs.net') in terms, terms
    c2, _ = content_of(repo, {'README.md': 'intro\nmail goes to quorvathlabs.net now\n'}, terms=terms)
    assert 'C2 README.md:2: run-time term (git email domain)' in c2
    for public in ('q.tester@gmail.com', 'q.tester@Outlook.com', 'q.tester@example.invalid', '1+q@users.noreply.github.com'):
        git(repo, 'config', '--file', str(config), 'user.email', public)
        assert not [term for term in checks.run_time_terms({}, repo, []) if term[0] == 'git email domain'], public


def test_host_name_is_the_invented_one():
    """T3-M5: the real host name never meets fixture words (and never shows in a failure)."""
    redirected = socket.gethostname() == HOST
    assert redirected


# Frozen identity boundary (j285 T5): neutral person patterns, injected, so no value flips at the rename.
NEW_PERSON = re.compile(rb'NewP <newp@example[.]invalid> [0-9]+ [+]0000')
OLD_PERSON = re.compile(rb'OldP <oldp@example[.]invalid> [0-9]+ [+]0000')


@pytest.fixture
def neutral_people(monkeypatch):
    monkeypatch.setattr(checks, 'PUBLISH_PERSON', NEW_PERSON)
    monkeypatch.setattr(checks, 'OLD_PUBLISH_PERSON', OLD_PERSON)
    monkeypatch.setattr(checks, 'PRE_SINTER_COMMIT', None)


def person_raw(repo, person, source, *, committer=None):
    """The raw publish commit bytes: `person` as author, `committer` (default the same) as committer."""
    tree = text(repo, 'rev-parse', 'HEAD^{tree}')
    stamp = f'{EPOCH} +0000'
    lines = [f'tree {tree}', f'author {person} {stamp}', f'committer {committer or person} {stamp}']
    return ('\n'.join(lines) + '\n\n' + publish_message(source)).encode()


def stored(repo, raw):
    return text(repo, 'hash-object', '-t', 'commit', '-w', '--stdin', stdin=raw)


def history(repo):
    """(before, boundary, after, side): main's commits around the boundary, and one not on its history."""
    before = head(repo)
    boundary = commit(repo, {'a.txt': 'one\n'})
    git(repo, 'checkout', '-q', '-b', 'side', before)
    side = commit(repo, {'s.txt': 'side\n'})
    git(repo, 'checkout', '-q', 'main')
    after = commit(repo, {'b.txt': 'two\n'})
    return before, boundary, after, side


def test_old_identity_allowed_before_boundary_only(repo, neutral_people, monkeypatch):
    before, boundary, after, side = history(repo)
    monkeypatch.setattr(checks, 'PRE_SINTER_COMMIT', boundary)
    for source, allowed in ((before, True), (boundary, True), (after, False), (side, False)):
        raw = person_raw(repo, 'OldP <oldp@example.invalid>', source)
        assert checks.publish_identity_ok(repo, raw) is allowed, source
        assert checks.is_publish_commit(repo, stored(repo, raw)) is allowed, source
    mixed = person_raw(repo, 'OldP <oldp@example.invalid>', before, committer='NewP <newp@example.invalid>')
    assert not checks.publish_identity_ok(repo, mixed)


def test_new_identity_always_allowed(repo, neutral_people, monkeypatch):
    before, boundary, after, side = history(repo)
    for pre in (None, 'f' * 40, boundary):
        monkeypatch.setattr(checks, 'PRE_SINTER_COMMIT', pre)
        for source in (before, after, side, 'e' * 40):
            raw = person_raw(repo, 'NewP <newp@example.invalid>', source)
            assert checks.publish_identity_ok(repo, raw), (pre, source)
    wrong = person_raw(repo, 'Other <other@example.invalid>', before)
    assert not checks.publish_identity_ok(repo, wrong)
    assert not checks.publish_identity_ok(repo, person_raw(repo, 'NewP <newp@example.invalid>', before)[:-1] + b'x')


def test_boundary_missing_fails_closed(repo, neutral_people, monkeypatch, tmp_path):
    before, boundary, after, side = history(repo)
    old = person_raw(repo, 'OldP <oldp@example.invalid>', before)
    assert not checks.publish_identity_ok(repo, old)  # no boundary set
    for missing in ('f' * 40, 'not-a-hash', ''):
        monkeypatch.setattr(checks, 'PRE_SINTER_COMMIT', missing)
        assert not checks.publish_identity_ok(repo, old), missing  # boundary absent or not a hash
    monkeypatch.setattr(checks, 'PRE_SINTER_COMMIT', boundary)
    assert checks.publish_identity_ok(repo, old)
    assert not checks.publish_identity_ok(repo, person_raw(repo, 'OldP <oldp@example.invalid>', 'e' * 40))  # no object
    shallow = tmp_path / 'shallow'
    git(tmp_path, 'clone', '-q', '--depth', '1', repo.as_uri(), str(shallow))
    assert text(shallow, 'rev-parse', '--is-shallow-repository') == 'true'
    assert not checks.publish_identity_ok(shallow, old)  # the Published-from commit is not in the clone
    assert checks.publish_identity_ok(shallow, person_raw(shallow, 'NewP <newp@example.invalid>', before))


def test_public_terms_hold_old_and_current(repo, monkeypatch):
    monkeypatch.setattr(checks, 'PUBLIC_TERMS', {'newname', 'newname@example.invalid'})
    monkeypatch.setattr(checks, 'FORMER_PUBLIC_TERMS', frozenset({'oldname', 'oldname@example.invalid'}))
    terms = checks.run_time_terms({'USERNAME': 'OldName', 'USERPROFILE': 'NewName', 'HOME': 'qtester2'}, repo, [],
                                  sinter_path=True)
    assert ('user name', 'OldName') not in terms and ('home path', 'NewName') not in terms
    assert ('home path', 'qtester2') in terms


def test_old_reflog_line_read(repo, monkeypatch):
    monkeypatch.setattr(proven, 'PROVEN_REFLOG', 'newp install: proven')
    monkeypatch.setattr(proven, 'FORMER_PROVEN_REFLOG', 'oldp install: proven')

    def reasons_for(line):
        git(repo, 'update-ref', '-m', line, 'refs/heads/good', commit(repo, {'r.txt': line}))
        return [reason for reason in publish.provenance(repo, True)[1] if 'reflog' in reason]

    assert reasons_for('newp install: proven') == []
    assert reasons_for('oldp install: proven') == []
    assert len(reasons_for('another line')) == 1


def test_c6_old_identity_history_allowed_before_boundary_only(repo, neutral_people, monkeypatch):
    """A shared history of old-identity publish commits: C6 passes while every source is at or before the boundary."""
    before, boundary, after, _ = history(repo)
    monkeypatch.setattr(checks, 'PRE_SINTER_COMMIT', boundary)
    tree = text(repo, 'rev-parse', 'HEAD^{tree}')

    def chain(person, source, parent=None):
        lines = [f'tree {tree}', *([f'parent {parent}'] if parent else []), f'author {person} {EPOCH} +0000',
                 f'committer {person} {EPOCH} +0000']
        return stored(repo, ('\n'.join(lines) + '\n\n' + publish_message(source)).encode())

    old = chain('OldP <oldp@example.invalid>', before)
    new = chain('NewP <newp@example.invalid>', after, old)
    o = checks.Outgoing(repo=repo, new=new, good=after, shared_tip=old, ignored=frozenset(),
                        message=publish_message(after), now=NOW)
    assert checks.reach_only_publish(o) == []
    assert checks.tip_is_publish(repo, old) == []
    late = chain('OldP <oldp@example.invalid>', after)  # an old-identity commit claiming a source past the boundary
    later = chain('NewP <newp@example.invalid>', after, late)
    o = replace(o, new=later, shared_tip=late)
    assert checks.reach_only_publish(o) == [f'C6 commit {late}: not a publish commit']
    assert checks.tip_is_publish(repo, late) == [f'C7 published tip {late}: not a publish commit']


def test_public_terms_follow_the_identity():
    """j214 I1: the publish identity's name and email are in every public commit by design; the dev repo's identity
    stays dropped too (it is many machines' git name)."""
    name, email = re.fullmatch(r'(.*) <(.*)>', checks.IDENTITY).groups()
    assert checks.PUBLIC_TERMS == {name.lower(), email.lower()}
    assert {'sinter', 'sinter@example.invalid'} <= checks.FORMER_PUBLIC_TERMS


def test_a_url_owner_equal_to_the_identity_name_is_no_term(repo):
    """j214 I1: the public URL's owner is the identity's own login: dropped from C2 terms; any other owner stays one."""
    owner = checks.IDENTITY.split(' <')[0]
    urls = [f'https://github.com/{owner}/kit.git', 'https://github.com/zarnwick/kit.git']
    terms = checks.run_time_terms({}, repo, urls, sinter_path=True)
    assert [value for kind, value in terms if kind == 'url owner'] == ['zarnwick'], terms


def test_the_repo_path_keeps_the_identity_login_as_a_url_owner_term(repo):
    """j214 final M2: PUBLIC_TERMS drops only on Sinter's path; `--repo` keeps its terms as before j214."""
    owner = checks.IDENTITY.split(' <')[0]
    urls = [f'https://github.com/{owner}/kit.git', 'https://github.com/zarnwick/kit.git']
    terms = checks.run_time_terms({}, repo, urls)
    assert [value for kind, value in terms if kind == 'url owner'] == [owner.lower(), 'zarnwick'], terms
    assert not {value for _, value in terms} & checks.FORMER_PUBLIC_TERMS


# j214 D1/D2: the rebuilt public history (REBUILT_TIP) accepted on Sinter's path only; its content is still audited.
REBUILT_PERSON = 'Rebuilt Person <rebuilt@example.invalid>'  # j489's rebuilt commits: +0100, no Published-from line


def rebuilt_chain(repo):
    """(first, tip): two rebuilt-shaped commits on the template tree, neither a publish commit."""
    tree = text(repo, 'rev-parse', 'HEAD^{tree}')

    def made(parent, message):
        lines = [f'tree {tree}', *([f'parent {parent}'] if parent else []),
                 f'author {REBUILT_PERSON} {EPOCH} +0100', f'committer {REBUILT_PERSON} {EPOCH} +0100']
        return stored(repo, ('\n'.join(lines) + '\n\n' + message + '\n').encode())
    first = made(None, 'rebuilt one')
    return first, made(first, 'rebuilt two')


def on_top(repo, parent, *, person=PERSON, published=True):
    """A commit on `parent`, publish-shaped unless `published` is False (no Published-from line)."""
    good = head(repo)
    tree = text(repo, 'rev-parse', 'HEAD^{tree}')
    message = publish_message(good) if published else 'made by hand\n'
    lines = [f'tree {tree}', f'parent {parent}', f'author {person} {EPOCH} +0000', f'committer {person} {EPOCH} +0000']
    return stored(repo, ('\n'.join(lines) + '\n\n' + message).encode())


def reach(repo, tip, new, identity=PERSON, sinter_path=True):
    good = head(repo)
    o = checks.Outgoing(repo=repo, new=new, good=good, shared_tip=tip, ignored=frozenset(),
                        message=publish_message(good), now=NOW, identity=identity, sinter_path=sinter_path)
    return checks.reach_only_publish(o)


def not_publish(*commits):
    return [f'C6 commit {commit}: not a publish commit' for commit in commits]


def test_rebuilt_constants_unset_or_full_hashes():
    assert checks.REBUILT_TIP is None or checks.FULL_HASH.fullmatch(checks.REBUILT_TIP)
    assert all(checks.FULL_HASH.fullmatch(blob) for blob in checks.REBUILT_FIXTURE_BLOBS)


def test_c7_accepts_the_rebuilt_tip_alone(repo, monkeypatch):
    first, tip = rebuilt_chain(repo)
    assert checks.tip_is_publish(repo, tip, sinter_path=True) == [f'C7 published tip {tip}: not a publish commit']  # unset: none
    monkeypatch.setattr(checks, 'REBUILT_TIP', tip)
    assert checks.tip_is_publish(repo, tip, sinter_path=True) == []
    assert checks.tip_is_publish(repo, first, sinter_path=True) == [f'C7 published tip {first}: not a publish commit']  # behind it
    assert checks.rebuilt_commits(repo, first) == frozenset()  # the boundary is not on that history
    assert checks.rebuilt_commits(repo, tip) == frozenset({first, tip})


def test_c6_passes_a_publish_commit_on_the_rebuilt_chain(repo, monkeypatch):
    first, tip = rebuilt_chain(repo)
    new = on_top(repo, tip)
    assert reach(repo, tip, new) == not_publish(tip, first)  # unset: fails closed
    monkeypatch.setattr(checks, 'REBUILT_TIP', tip)
    assert reach(repo, tip, new) == []


def test_c6_refuses_a_non_publish_commit_after_the_boundary(repo, monkeypatch):
    first, tip = rebuilt_chain(repo)
    monkeypatch.setattr(checks, 'REBUILT_TIP', tip)
    for stray in (on_top(repo, tip, person=REBUILT_PERSON, published=False),  # rebuilt-shaped, past the boundary
                  on_top(repo, tip, published=False)):  # the publish identity without a Published-from line: forged
        assert reach(repo, stray, on_top(repo, stray)) == not_publish(stray), stray
        assert checks.tip_is_publish(repo, stray, sinter_path=True) == [f'C7 published tip {stray}: not a publish commit']


def test_a_missing_rebuilt_tip_object_waives_nothing(repo, monkeypatch):
    first, tip = rebuilt_chain(repo)
    monkeypatch.setattr(checks, 'REBUILT_TIP', 'f' * 40)
    assert reach(repo, tip, on_top(repo, tip)) == not_publish(tip, first)
    assert checks.tip_is_publish(repo, tip, sinter_path=True) == [f'C7 published tip {tip}: not a publish commit']
    assert checks.rebuilt_commits(repo, tip) == frozenset()


def test_rebuilt_waivers_are_off_on_the_repo_path(repo, monkeypatch):
    first, tip = rebuilt_chain(repo)
    monkeypatch.setattr(checks, 'REBUILT_TIP', tip)
    project = 'Project Person <project@example.invalid>'
    assert reach(repo, tip, on_top(repo, tip, person=project), identity=project,
                 sinter_path=False) == not_publish(tip, first)
    assert checks.tip_is_publish(repo, tip, identity=project) == [f'C7 published tip {tip}: not a publish commit']


def test_rebuilt_waivers_follow_the_path_not_the_identity(repo, monkeypatch):
    """j214 final M1: a `--repo` project whose identity equals IDENTITY gets no rebuilt waiver; Sinter's path does."""
    first, tip = rebuilt_chain(repo)
    monkeypatch.setattr(checks, 'REBUILT_TIP', tip)
    new = on_top(repo, tip)
    assert reach(repo, tip, new, sinter_path=False) == not_publish(tip, first)
    assert checks.tip_is_publish(repo, tip) == [f'C7 published tip {tip}: not a publish commit']  # default: no waiver
    assert reach(repo, tip, new) == []
    assert checks.tip_is_publish(repo, tip, sinter_path=True) == []


# data: URIs and PNG text (publish_media): whole binary payloads masked, decoded bytes read

SIGNATURE = b'\x89PNG\r\n\x1a\n'
SHORT = 'qzxv'  # a listed 4-letter name in the tests below


def png_file(*chunks, tail=b''):
    """A PNG built here: IHDR, `chunks` (kind, body), IDAT, IEND, CRCs; `tail` after IEND."""
    out = SIGNATURE
    for kind, body in ((b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 0, 0, 0, 0)), *chunks,
                       (b'IDAT', zlib.compress(bytes(2))), (b'IEND', b'')):
        out += struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))
    return out + tail


def edge_png(*chunks, tail=b''):
    """A PNG whose base64 holds `/qzxv+`: the name at word edges, by chance as far as the scanner knows."""
    target = base64.b64decode('A/' + SHORT + '+A')
    for shift in range(3):
        data = png_file((b'prVt', bytes(shift) + target), *chunks, tail=tail)
        if '/' + SHORT + '+' in b64(data):
            return data
    raise AssertionError('no alignment')


def b64(data):
    return base64.b64encode(data).decode()


def findings(c2, path):
    return [reason for reason in c2 if reason.startswith(f'C2 {path}') and 'other binary' not in reason]


def test_data_uri_whole_png_masked(repo):
    """The loosen: a whole PNG's base64 is masked; the same PNG with bytes after IEND (I1b) is not."""
    whole = edge_png()
    trailing = edge_png(tail=bytes(3))
    assert '/' + SHORT + '+' in b64(trailing)
    files = {'whole.html': f'<img src="data:image/png;base64,{b64(whole)}">\n',
             'tail.html': f'<img src="data:image/png;base64,{b64(trailing)}">\n'}
    c2, _ = content_of(repo, files, names=[SHORT])
    assert findings(c2, 'whole.html') == []
    assert findings(c2, 'tail.html') == ['C2 tail.html:1: private name']


def test_data_uri_text_or_invalid_payload_kept(repo):
    note = b64(b'note by ' + SHORT.encode())
    files = {'text.md': f'intro\ndata:text/plain;base64,{note}\n',
             'bad.md': f'data:text/plain;base64,ab+{SHORT}+c*\n'}
    c2, _ = content_of(repo, files, names=[SHORT])
    assert findings(c2, 'text.md') == ['C2 text.md:2: private name (data: URI)']
    assert findings(c2, 'bad.md') == ['C2 bad.md:1: private name']


def test_png_text_read_inline_and_as_a_file(repo):
    author = png_file((b'tEXt', b'Author' + bytes(1) + b'zebulon'))
    packed = png_file((b'zTXt', b'Author' + bytes(2) + zlib.compress(b'zebulon')))
    files = {'page.html': f'<p>x</p>\n<img src="data:image/png;base64,{b64(author)}">\n', 'img.png': packed}
    c2, _ = content_of(repo, files)
    assert 'C2 page.html:2: private name (data: URI)' in c2
    assert 'C2 img.png (PNG text): private name' in c2


def test_png_text_bombs_capped_and_unreadable(repo):
    bomb = zlib.compress(bytes(2 * 1024 * 1024))
    ztxt = png_file((b'zTXt', b'Comment' + bytes(2) + bomb))
    files = {'z.png': ztxt, 'i.png': png_file((b'iTXt', b'Comment' + bytes(1) + bytes([1, 0]) + bytes(2) + bomb)),
             'cut.png': SIGNATURE + struct.pack('>I', 999) + b'tEXtAuthor', 'inline.md': f'data:;base64,{b64(ztxt)}\n'}
    c2, _ = content_of(repo, files)
    for path in ('z.png', 'i.png', 'cut.png'):
        assert f'C2 {path}: image not fully readable' in c2
    assert 'C2 inline.md:1: image not fully readable (data: URI)' in c2


def test_percent_encoded_svg_read(repo):
    svg = f'data:image/svg+xml,%3Csvg%3E%3Ctext%3E{SHORT}%3C%2Ftext%3E%3C%2Fsvg%3E'
    c2, _ = content_of(repo, {'raw.md': f'{svg}\n'}, names=[SHORT])
    assert findings(c2, 'raw.md') == ['C2 raw.md:1: private name (data: URI)']  # raw: `3E` + name is no word edge


def test_wrapped_payload_masked_line_numbers_hold(repo):
    image = edge_png((b'fill', bytes(400)))
    lines = base64.encodebytes(image).decode()
    assert len(image) % 57 and '/' + SHORT + '+' in lines.splitlines()[0]
    text = f'intro\nurl(data:image/png;base64,\n{lines}{SHORT} after\n'
    c2, _ = content_of(repo, {'wrap.css': text}, names=[SHORT])
    assert findings(c2, 'wrap.css') == [f'C2 wrap.css:{len(lines.splitlines()) + 3}: private name']


def test_span_never_swallows_prose(repo):
    """I1a: a payload ends at its first whitespace unless wrapped; the name on the next line is found."""
    padded = b64(png_file((b'fill', bytes(1))))
    assert padded.endswith('=')
    files = {'loose.md': f'data:image/png;base64,{padded.rstrip("=")}\n{SHORT} wrote this\n',
             'alone.md': f'data:image/png;base64,{b64(edge_png((b"fill", bytes(5))))}\n{SHORT}\n'}
    c2, _ = content_of(repo, files, names=[SHORT])
    assert findings(c2, 'loose.md') == ['C2 loose.md:2: private name']
    assert findings(c2, 'alone.md') == ['C2 alone.md:2: private name']


def test_the_plans_git_starts_nothing_the_config_or_a_hook_names(repo, tmp_path):
    """Fault: a plan, which should only look, runs a program of the folder it looks at."""
    mark, hook = tmp_path / 'started', repo / '.git' / 'hooks' / 'post-index-change'
    helpers.trap(repo, mark)
    assert checks.run_git(repo, 'diff', '--quiet') == b'' and not mark.exists()
    git(repo, 'config', '--unset', 'core.fsmonitor')
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f'#!/bin/sh\necho x >> {mark.as_posix()}\n', newline='\n')
    hook.chmod(0o755)
    git(repo, 'read-tree', 'HEAD', env={**os.environ, 'GIT_INDEX_FILE': str(tmp_path / 'one')})
    assert mark.exists(), 'the trap itself does not work here'
    mark.unlink()
    checks._index_git(repo, tmp_path / 'two', 'read-tree', 'HEAD')
    assert (tmp_path / 'two').is_file() and not mark.exists()
