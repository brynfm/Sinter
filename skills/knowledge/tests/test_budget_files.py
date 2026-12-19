"""Tests for the budget read set (j550): confined reads, the normalising read, hardened git calls.

Real git in tmp repos, reading no machine config (GIT_CONFIG_GLOBAL empty, GIT_CONFIG_NOSYSTEM). Hostile-config tests
plant a recording script and first show plain git runs it (control) where a plain call can, then that no helper does.
Limits are test values passed as parameters.
"""
import codecs
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

import knowledge_budget_files as files

TIMEOUT = 60.0  # behaviour tests: never the reason a test fails on a slow machine
CAP = 4096  # bytes read from one file or blob
NEWLINE = chr(10)
CRLF = bytes([13, 10])
HOOK_NAMES = ('pre-commit', 'post-commit', 'post-checkout', 'post-index-change', 'reference-transaction',
              'pre-auto-gc', 'post-rewrite', 'fsmonitor-watchman', 'pre-push', 'post-merge', 'push-to-checkout')


@pytest.fixture(autouse=True)
def isolated_git(tmp_path_factory, monkeypatch):
    """No real global or system git config (its hooks, signing, fsmonitor) in any test git call."""
    config = tmp_path_factory.mktemp('git-config') / 'gitconfig'
    config.write_bytes(b'')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(config))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')


def setup_git(top: Path, *args: str) -> str:
    """Test setup git: never runs a planted program itself."""
    ran = subprocess.run(['git', '-c', 'core.hooksPath=', '-c', 'core.fsmonitor=false', '-c', 'user.name=Test',
                          '-c', 'user.email=test@example.invalid', '-c', 'commit.gpgsign=false', *args],
                         cwd=top, check=True, capture_output=True)
    return ran.stdout.decode('utf-8').strip()


def put(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.fixture
def repo(tmp_path) -> Path:
    """A committed repo: a.md (BOM + CRLF), CLAUDE.md, an ignored folder holding a start folder's files."""
    top = tmp_path / 'proj'
    top.mkdir()
    setup_git(top, 'init', '-q')
    put(top / 'a.md', codecs.BOM_UTF8 + b'alpha' + CRLF + b'beta' + CRLF)
    put(top / 'CLAUDE.md', b'# Project' + NEWLINE.encode())
    put(top / '.gitignore', b'ignored/' + NEWLINE.encode())
    setup_git(top, 'add', '-A')
    setup_git(top, 'commit', '-q', '-m', 'one')
    put(top / 'ignored' / 'CLAUDE.md', b'# Nested')
    put(top / 'ignored' / '.claude' / 'rules' / 'x.md', b'# Rule')
    return top


class Recorder:
    """A python script appending its label to a log outside the repo; `command(label)` = a shell line running it."""

    def __init__(self, folder: Path):
        folder.mkdir(parents=True, exist_ok=True)
        self.log = folder / 'ran.txt'
        self.script = put(folder / 'record.py', NEWLINE.join([
            'import sys',
            'with open(sys.argv[1], "a") as log:',
            '    log.write(sys.argv[2] + chr(10))',
            'sys.exit(1)', '']).encode())

    def command(self, label: str) -> str:
        return f'"{Path(sys.executable).as_posix()}" "{self.script.as_posix()}" "{self.log.as_posix()}" {label}'

    def ran(self) -> list[str]:
        return self.log.read_text(encoding='utf-8').split() if self.log.exists() else []

    def clear(self) -> None:
        self.log.unlink(missing_ok=True)


@pytest.fixture
def recorder(tmp_path) -> Recorder:
    return Recorder(tmp_path / 'tools')


def run_every_helper(top: Path) -> set[str]:
    """Every git helper `budget` or `fits` calls, by name; returns the names that succeeded. A failure (planted
    program's exit) is not this test's subject, yet a guard test asserts git did run (else it passes vacuously)."""
    calls = {'file_list': lambda: files.file_list(top, TIMEOUT),
             'ref_exists': lambda: files.ref_exists(top, 'HEAD', TIMEOUT),
             'blob': lambda: files.blob(top, 'HEAD', 'a.md', TIMEOUT, CAP),
             'is_ignored': lambda: files.is_ignored(top, 'ignored/x', TIMEOUT),
             'ignored_start_files': lambda: files.ignored_start_files(top, TIMEOUT)}
    succeeded: set[str] = set()
    for name, call in calls.items():
        try:
            call()
        except files.BudgetFilesError:
            continue
        succeeded.add(name)
    return succeeded


# --- read set ---

def test_a_sibling_prefix_folder_and_its_case_variant_are_outside(tmp_path):
    root = tmp_path / 'proj'
    put(root / 'a.md', b'a')
    evil = put(tmp_path / 'proj-evil' / 'x.md', b'x')
    assert files.inside(root / 'a.md', root)
    assert not files.inside(evil, root)
    assert not files.inside(tmp_path / 'PROJ-Evil' / 'x.md', root)
    assert files.read_inside(evil, root, cap=100) is None
    # The root under another case: the same folder where the file system folds case (normcase says so), else another.
    assert files.inside(Path(str(root).upper()) / 'a.md', root) == (os.path.normcase('A') == 'a')


def test_a_link_out_of_the_root_is_never_opened(tmp_path, monkeypatch):
    root = tmp_path / 'proj'
    secret = put(tmp_path / 'outside' / 'secret.md', b'secret')
    rules = root / '.claude' / 'rules'
    rules.mkdir(parents=True)
    try:
        os.symlink(secret, rules / 'out.md')
        linked = rules / 'out.md'
    except OSError:
        if sys.platform != 'win32':
            raise
        import _winapi  # a junction needs no symlink privilege
        _winapi.CreateJunction(str(secret.parent), str(rules / 'linked'))
        linked = rules / 'linked' / 'secret.md'
    opened = []
    real_open, real_os_open = open, os.open
    monkeypatch.setattr('builtins.open', lambda *a, **k: opened.append(a[0]) or real_open(*a, **k))
    monkeypatch.setattr(os, 'open', lambda *a, **k: opened.append(a[0]) or real_os_open(*a, **k))
    assert files.read_inside(linked, root, cap=100) is None
    assert opened == []


@pytest.mark.skipif(sys.platform == 'win32', reason='no FIFOs on Windows')
def test_a_fifo_under_rules_is_skipped_unopened(tmp_path):
    root = tmp_path / 'proj'
    (root / '.claude' / 'rules').mkdir(parents=True)
    fifo = root / '.claude' / 'rules' / 'pipe.md'
    os.mkfifo(fifo)
    assert files.read_inside(fifo, root, cap=100) is None  # an open would block: the test would hang


def test_a_file_over_the_cap_reads_at_most_the_cap_and_sizes_from_stat(tmp_path, monkeypatch):
    root = tmp_path / 'proj'
    big = put(root / 'big.md', ('é' * 50).encode('utf-8'))  # 100 bytes; cap 11 cuts the sixth character in half
    read_sizes = []
    real_read = os.read
    monkeypatch.setattr(os, 'read', lambda fd, n: read_sizes.append(n) or real_read(fd, n))
    text, size = files.read_inside(big, root, cap=11)
    assert (text, size) == ('é' * 5, 100)
    assert sum(read_sizes) <= 11


def test_the_read_strips_the_bom_and_turns_crlf_into_lf(tmp_path):
    root = tmp_path / 'proj'
    data = codecs.BOM_UTF8 + b'one' + CRLF + b'two' + CRLF
    path = put(root / 'r.md', data)
    assert files.normalise(data) == 'one' + NEWLINE + 'two' + NEWLINE
    assert files.read_inside(path, root, cap=1000) == ('one' + NEWLINE + 'two' + NEWLINE, len(data))


def test_bytes_not_utf8_raise_not_utf8(tmp_path):
    root = tmp_path / 'proj'
    path = put(root / 'r.md', b'ok ' + bytes([0xff, 0xfe]) + b' no')
    with pytest.raises(files.NotUtf8):
        files.normalise(path.read_bytes())
    with pytest.raises(files.NotUtf8):
        files.read_inside(path, root, cap=1000)


def test_a_missing_file_or_a_folder_reads_as_none(tmp_path):
    root = tmp_path / 'proj'
    (root / 'folder').mkdir(parents=True)
    assert files.read_inside(root / 'gone.md', root, cap=100) is None
    assert files.read_inside(root / 'folder', root, cap=100) is None


# --- git helpers ---

def test_the_helpers_answer_from_git(repo):
    put(repo / 'new é.md', b'new')
    listed = files.file_list(repo, TIMEOUT)
    assert sorted(listed) == ['.gitignore', 'CLAUDE.md', 'a.md', 'new é.md']
    assert files.ref_exists(repo, 'HEAD', TIMEOUT)
    assert not files.ref_exists(repo, 'no-such-branch', TIMEOUT)
    assert not files.ref_exists(repo, '--output=x', TIMEOUT)
    assert files.blob(repo, 'HEAD', 'a.md', TIMEOUT, CAP) == ('alpha' + NEWLINE + 'beta' + NEWLINE, 16)
    assert files.blob(repo, 'HEAD', 'a.md', TIMEOUT, 4) == ('a', 16)  # BOM + 'a': the cap; size from ls-tree
    assert files.blob(repo, 'HEAD', 'new é.md', TIMEOUT, CAP) is None
    with pytest.raises(files.UnknownRef):
        files.blob(repo, 'no-such-branch', 'a.md', TIMEOUT, CAP)
    assert files.is_ignored(repo, 'ignored/CLAUDE.md', TIMEOUT)
    assert not files.is_ignored(repo, 'CLAUDE.md', TIMEOUT)
    assert sorted(files.ignored_start_files(repo, TIMEOUT)) == ['ignored/.claude/rules/x.md', 'ignored/CLAUDE.md']


def test_an_inherited_pathspec_key_never_changes_the_ignored_start_files(repo, monkeypatch):
    for key in ('GIT_LITERAL_PATHSPECS', 'GIT_NOGLOB_PATHSPECS', 'GIT_ICASE_PATHSPECS'):
        monkeypatch.setenv(key, '1')
    assert sorted(files.ignored_start_files(repo, TIMEOUT)) == ['ignored/.claude/rules/x.md', 'ignored/CLAUDE.md']


def test_a_name_with_pathspec_magic_is_a_plain_path_to_is_ignored(repo):
    """`:(exclude)` made check-ignore fail; `:(top)` would answer for `ignored/CLAUDE.md`, which is ignored."""
    assert not files.is_ignored(repo, ':(exclude)a.md', TIMEOUT)
    assert not files.is_ignored(repo, ':(top)ignored/CLAUDE.md', TIMEOUT)
    assert files.blob(repo, 'HEAD', ':(exclude)a.md', TIMEOUT, CAP) is None


def test_a_folder_or_a_submodule_at_ref_is_not_a_file_there(repo):
    put(repo / 'folder' / 'inner.md', b'inner')
    setup_git(repo, 'add', '-A')
    setup_git(repo, 'update-index', '--add', '--cacheinfo', '160000,' + '1' * 40 + ',submodule')
    setup_git(repo, 'commit', '-q', '-m', 'two')
    assert files.blob(repo, 'HEAD', 'folder', TIMEOUT, CAP) is None
    assert files.blob(repo, 'HEAD', 'submodule', TIMEOUT, CAP) is None
    assert files.blob(repo, 'HEAD', 'folder/inner.md', TIMEOUT, CAP) == ('inner', 5)
    assert files.blob(repo, 'HEAD', '*.md', TIMEOUT, CAP) is None  # a name, never a pattern


def test_git_past_the_timeout_is_cannot_list_with_no_walk(tmp_path, monkeypatch):
    fake = put(tmp_path / 'fake' / 'git.py', NEWLINE.join(['import time', 'time.sleep(120)', '']).encode())
    monkeypatch.setattr(files, '_git_program', lambda: [sys.executable, str(fake)])
    walked = []
    monkeypatch.setattr(Path, 'rglob', lambda self, *a, **k: walked.append(self) or iter(()))
    top = tmp_path / 'proj'
    top.mkdir()
    started = time.monotonic()
    with pytest.raises(files.CannotList):
        files.file_list(top, timeout=0.5)
    assert files.ignored_start_files(top, timeout=0.5) is None
    assert time.monotonic() - started < 60  # killed, never waited out
    assert walked == []


def test_not_a_work_tree_or_no_git_is_no_git(tmp_path, monkeypatch):
    parent = tmp_path / 'parent'
    parent.mkdir()
    setup_git(parent, 'init', '-q')
    below = parent / 'below'  # inside a repo but no .git of its own: never the parent's files
    below.mkdir()
    empty_git = tmp_path / 'empty'
    (empty_git / '.git').mkdir(parents=True)
    for top in (below, empty_git):
        with pytest.raises(files.NoGit):
            files.file_list(top, TIMEOUT)
    monkeypatch.setenv('PATH', str(tmp_path / 'no-programs'))
    with pytest.raises(files.NoGit):
        files.file_list(parent, TIMEOUT)


# --- hostile repo config: one test per key family (docs/evidence/j550/git-keys.md) ---

@pytest.mark.parametrize('where', ['repo config', 'include.path'])
def test_core_fsmonitor_is_never_run(repo, recorder, tmp_path, where):
    if where == 'repo config':
        setup_git(repo, 'config', 'core.fsmonitor', recorder.command('fsmonitor'))
    else:
        included = tmp_path / 'tools' / 'included.gitconfig'
        setup_git(repo, 'config', '-f', str(included), 'core.fsmonitor', recorder.command('fsmonitor'))
        setup_git(repo, 'config', 'include.path', included.as_posix())
    subprocess.run(['git', 'ls-files'], cwd=repo, capture_output=True)
    assert 'fsmonitor' in recorder.ran()  # control: plain git runs it
    recorder.clear()
    run_every_helper(repo)
    assert recorder.ran() == []


def test_hooks_are_never_run(repo, recorder, tmp_path):
    hooks = tmp_path / 'tools' / 'hooks'
    for name in HOOK_NAMES:
        for folder in (hooks, repo / '.git' / 'hooks'):
            hook = put(folder / name, NEWLINE.join(['#!/bin/sh', recorder.command(name), '']).encode())
            hook.chmod(hook.stat().st_mode | stat.S_IEXEC)
    setup_git(repo, 'config', 'core.hooksPath', hooks.as_posix())
    assert {'file_list', 'ref_exists'} <= run_every_helper(repo)
    assert recorder.ran() == []


def test_a_partial_clone_never_fetches(repo, recorder, tmp_path):
    """A missing object in a partial clone: plain cat-file fetches from the promisor remote, which runs
    remote.origin.uploadpack (same path: core.sshCommand, ext::, remote helpers, credential helpers)."""
    object_id = setup_git(repo, 'rev-parse', 'HEAD:a.md')
    loose = repo / '.git' / 'objects' / object_id[:2] / object_id[2:]
    loose.chmod(stat.S_IWRITE | stat.S_IREAD)
    loose.unlink()
    (tmp_path / 'remote').mkdir()
    for key, value in (('core.repositoryformatversion', '1'), ('extensions.partialClone', 'origin'),
                       ('remote.origin.url', (tmp_path / 'remote').as_posix()), ('remote.origin.promisor', 'true'),
                       ('remote.origin.uploadpack', recorder.command('uploadpack')), ('protocol.allow', 'always'),
                       ('protocol.file.allow', 'always')):
        setup_git(repo, 'config', key, value)
    subprocess.run(['git', 'cat-file', 'blob', object_id], cwd=repo, capture_output=True,
                   env={key: value for key, value in os.environ.items() if not key.startswith('GIT_NO_LAZY')})
    assert 'uploadpack' in recorder.ran()  # control
    recorder.clear()
    with pytest.raises(files.CannotList):
        files.blob(repo, 'HEAD', 'a.md', TIMEOUT, CAP)
    run_every_helper(repo)
    assert recorder.ran() == []


def test_filters_and_textconv_are_never_run(repo, recorder):
    put(repo / '.gitattributes', b'* filter=planted diff=planted' + NEWLINE.encode())
    setup_git(repo, 'add', '.gitattributes')
    setup_git(repo, 'commit', '-q', '-m', 'attributes')
    for key in ('filter.planted.clean', 'filter.planted.smudge', 'filter.planted.process', 'diff.planted.textconv',
                'diff.planted.command', 'diff.external'):
        setup_git(repo, 'config', key, recorder.command(key))
    subprocess.run(['git', 'cat-file', '--textconv', 'HEAD:a.md'], cwd=repo, capture_output=True)
    assert recorder.ran()  # control: plain git runs a planted filter or textconv
    recorder.clear()
    run_every_helper(repo)
    assert recorder.ran() == []


def test_a_pager_is_never_run(repo, recorder):
    for key in ('core.pager', 'pager.ls-files', 'pager.cat-file', 'pager.rev-parse', 'pager.check-ignore'):
        setup_git(repo, 'config', key, recorder.command(key))
    assert {'file_list', 'ref_exists'} <= run_every_helper(repo)
    assert recorder.ran() == []
