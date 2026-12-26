"""git_start.py: what a folder's config, hooks and records name is never run by a verb that reads."""
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills' / 'sessions' / 'skill'))

import git_start  # noqa: E402

COPIES = ('skills/testing/skill', 'skills/knowledge/skill', 'skills/backup/skill', 'skills/toolbox/skill/graph',
          'sinterlib')


def test_every_part_holds_the_same_file():
    """Fault: a safety fix reaches one part and not the others."""
    first = (ROOT / 'skills/sessions/skill/git_start.py').read_bytes()
    assert [part for part in COPIES if (ROOT / part / 'git_start.py').read_bytes() != first] == []


class Planted:
    """A repository `main` with a worktree `one`, both changed on disk; `mark` appears when a planted program runs."""

    def __init__(self, top: Path):
        self.main, self.one, self.mark = top / 'main', top / 'one', top / 'started'
        self.leave = f"sh -c 'echo x >> {self.mark.as_posix()}; cat'"
        self.new(self.main)
        self.git(self.main, 'worktree', 'add', '-q', '-b', 'one', str(self.one))
        for folder in (self.main, self.one):
            (folder / 'a.txt').write_text('two\n')
        self.record = self.main / '.git' / 'worktrees' / 'one'

    @staticmethod
    def git(folder: Path, *args: str) -> str:
        return subprocess.run(['git', *args], cwd=folder, capture_output=True, text=True, check=True).stdout.strip()

    def new(self, folder: Path) -> Path:
        folder.mkdir()
        self.git(folder, 'init', '-q', '-b', 'main')
        for name, value in (('user.name', 'Test'), ('user.email', 'test@example.invalid'), ('commit.gpgsign', 'false')):
            self.git(folder, 'config', name, value)
        (folder / 'a.txt').write_text('one\n')
        self.git(folder, 'add', '.')
        self.git(folder, 'commit', '-qm', 'one')
        return folder

    def filter(self, folder: Path) -> None:
        self.git(folder, 'config', 'filter.p.clean', self.leave)
        (folder / '.git' / 'info').mkdir(exist_ok=True)
        (folder / '.git' / 'info' / 'attributes').write_text('* filter=p\n')

    def ran(self) -> bool:
        there = self.mark.exists()
        self.mark.unlink(missing_ok=True)
        return there


@pytest.fixture
def planted(tmp_path):
    return Planted(tmp_path)


def fsmonitor(at: Planted):
    at.git(at.main, 'config', 'core.fsmonitor', at.leave)
    return ['status', '--porcelain']


def hook(at: Planted):
    path = at.main / '.git' / 'hooks' / 'post-index-change'
    path.parent.mkdir(exist_ok=True)
    path.write_text(f'#!/bin/sh\necho x >> {at.mark.as_posix()}\n', newline='\n')
    path.chmod(0o755)
    (at.main / 'a.txt').write_text('one\n')
    os.utime(at.main / 'a.txt', (1, 1))
    return ['diff']


def fetch_on_demand(at: Planted):
    blob = at.git(at.main, 'rev-parse', 'HEAD:a.txt')
    held = at.main / '.git' / 'objects' / blob[:2] / blob[2:]
    held.chmod(0o644)
    held.unlink()
    for name, value in (('core.repositoryformatversion', '1'), ('extensions.partialClone', 'o'), ('remote.o.url', '.'),
                        ('remote.o.promisor', 'true'), ('remote.o.uploadpack', at.leave.replace('; cat', ''))):
        at.git(at.main, 'config', name, value)
    return ['cat-file', '-t', blob]


def signature(at: Planted):
    program = at.mark.with_name('gpg.sh')
    program.write_text(f'#!/bin/sh\necho x >> {at.mark.as_posix()}\n', newline='\n')
    program.chmod(0o755)
    head, _, body = at.git(at.main, 'cat-file', 'commit', 'HEAD').partition('\n\n')
    signed = f'{head}\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n x\n -----END PGP SIGNATURE-----\n\n{body}\n'
    made = subprocess.run(['git', 'hash-object', '-t', 'commit', '-w', '--stdin'], cwd=at.main, input=signed.encode(),
                          capture_output=True, check=True).stdout.decode().strip()
    at.git(at.main, 'config', 'gpg.program', program.as_posix())
    at.git(at.main, 'config', 'log.showSignature', 'true')
    return ['log', '-1', made]


def signature_by_format(at: Planted):
    args = signature(at)
    at.git(at.main, 'config', 'log.showSignature', 'false')
    at.git(at.main, 'config', 'format.pretty', '%G?')
    return args


def signature_in_a_reflog(at: Planted):
    at.git(at.main, 'update-ref', '--create-reflog', '-m', 'x', 'refs/heads/two', signature(at)[-1])
    return ['reflog', 'show', '--format=%gd', 'two']  # its own one-line form looks at no signature


def signature_in_the_stash(at: Planted):
    at.git(at.main, 'update-ref', '--create-reflog', '-m', 'x', 'refs/stash', signature(at)[-1])
    return ['stash', 'list']


def textconv(at: Planted):
    at.git(at.main, 'config', 'diff.p.textconv', at.leave.replace('cat', 'cat "$0"'))
    (at.main / '.git' / 'info').mkdir(exist_ok=True)
    (at.main / '.git' / 'info' / 'attributes').write_text('* diff=p\n')
    return ['blame', 'HEAD', '--', 'a.txt']


def external_diff(at: Planted):
    at.git(at.main, 'config', 'diff.external', at.leave)
    return ['diff', 'HEAD']


@pytest.mark.parametrize('way', [fsmonitor, hook, fetch_on_demand, signature, signature_by_format, external_diff,
                                 signature_in_a_reflog, signature_in_the_stash, textconv])
def test_a_read_starts_nothing_the_config_names(planted, way):
    """Fault: a chat that can write a folder has its program run by the next session that looks there."""
    args = way(planted)
    subprocess.run(['git', *args], cwd=planted.main, capture_output=True)
    assert planted.ran(), 'the trap itself does not work here'
    if way is hook:  # the first look refreshed the index
        os.utime(planted.main / 'a.txt', (2, 2))
    git_start.git(planted.main, *args, own=True)
    assert not planted.ran()


def test_a_read_shows_what_is_stored_and_writes_no_file(planted, tmp_path):
    """Faults: a word taken for a commit empties a file of the user's; a planted parent makes a commit an ancestor; a
    message in another encoding hides a word from who looks for it."""
    kept = tmp_path / 'kept.txt'
    kept.write_text('mine')
    for verb in ('rev-list', 'log', 'show', 'diff-tree'):
        for word in (f'--output={kept.as_posix()}', f'--outp={kept.as_posix()}'):
            with pytest.raises(ValueError):
                git_start.git(planted.main, verb, word, 'HEAD')
    assert kept.read_text() == 'mine'
    first = planted.git(planted.main, 'rev-parse', 'HEAD')
    other = planted.git(planted.main, 'commit-tree', '-m', 'other', 'HEAD^{tree}')
    (planted.main / '.git' / 'info').mkdir(exist_ok=True)
    (planted.main / '.git' / 'info' / 'grafts').write_text(f'{first} {other}\n')
    planted.git(planted.main, 'config', 'i18n.logOutputEncoding', 'UTF-16LE')
    planted.git(planted.main, 'merge-base', '--is-ancestor', other, first)  # the trap itself works
    assert git_start.git(planted.main, 'merge-base', '--is-ancestor', other, first).returncode == 1
    assert git_start.text(planted.main, 'log', '-1', '--format=%s') == 'one'


def test_a_commit_graph_gives_no_commit_another_parent(planted):
    """Fault: git takes a parent from `objects/info/commit-graph` unchecked: the scan of a push skips a commit."""
    ids = [planted.git(planted.main, 'rev-parse', 'HEAD')]
    for name in ('two', 'three'):
        planted.git(planted.main, 'commit', '-qm', name, '--allow-empty')
        ids.append(planted.git(planted.main, 'rev-parse', 'HEAD'))
    planted.git(planted.main, 'commit-graph', 'write', '--reachable')
    graph = planted.main / '.git' / 'objects' / 'info' / 'commit-graph'
    held = bytearray(graph.read_bytes())
    parts = {held[at:at + 4].decode(): struct.unpack('>Q', held[at + 4:at + 12])[0]
             for at in range(8, 8 + 12 * held[6], 12)}
    order = sorted(ids)
    row = parts['CDAT'] + 36 * order.index(ids[2]) + 20
    held[row:row + 4] = struct.pack('>I', order.index(ids[0]))
    graph.chmod(0o666)
    graph.write_bytes(held)
    asked = ('rev-list', '--count', ids[2], f'^{ids[0]}')
    assert planted.git(planted.main, *asked) == '1', 'the trap itself does not work here'
    assert git_start.text(planted.main, *asked) == '2'


@pytest.mark.skipif(sys.platform != 'win32', reason='only Windows signs in to look at a path')
def test_a_record_that_names_another_machine_is_never_looked_at(planted, monkeypatch):
    """Fault: one planted record sends this user's sign-in to a server at every question about any worktree."""
    looked, real = [], os.path.realpath
    monkeypatch.setattr(os.path, 'realpath', lambda path, **more: looked.append(str(path)) or real(
        planted.main if git_start._is_share(str(path)) else path, **more))
    other = planted.record.parent / 'two'
    shutil.copytree(planted.record, other)
    (other / 'gitdir').write_text('//nowhere.invalid/x/.git\n')
    tree = git_start.Tree(planted.main, planted.one)
    assert git_start.git(planted.one, 'status', '--porcelain', tree=tree).stdout == b' M a.txt\n'
    (planted.record / 'commondir').write_text('\\\\nowhere.invalid\\x\n')
    with pytest.raises(git_start.NoRecord):
        git_start.git(planted.one, 'status', '--porcelain', tree=tree)
    assert looked and not [path for path in looked if 'nowhere' in path]


def test_a_worktree_is_judged_by_the_main_trees_record(planted, tmp_path):
    """Faults: `.git` or the record's own files send git to a planted config; a folder without a record is trusted."""
    tree, args = git_start.Tree(planted.main, planted.one), ('status', '--porcelain')
    evil = planted.new(tmp_path / 'evil')
    planted.filter(evil)
    (planted.one / '.git').unlink()
    (planted.one / '.git').write_text(f'gitdir: {(evil / ".git").as_posix()}\n')
    os.utime(planted.one / 'a.txt', (1, 1))  # else git may take the file for evil's own: same size, same second
    subprocess.run(['git', *args], cwd=planted.one, capture_output=True)
    assert planted.ran(), 'the trap itself does not work here'
    done = git_start.git(planted.one, *args, tree=tree)
    assert done.stdout == b' M a.txt\n' and not planted.ran(), done
    main = git_start.git(planted.main, *args, tree=git_start.Tree(planted.main, planted.main))
    assert main.stdout == b' M a.txt\n', main
    remove = ('worktree', 'remove', str(planted.one))
    with pytest.raises(ValueError):  # git's own look inside goes by the record's `commondir`
        git_start.git(planted.main, *remove, tree=tree)
    with pytest.raises(ValueError):  # another folder than the one judged
        git_start.git(planted.main, 'worktree', 'remove', '--force', str(evil), tree=tree)
    with pytest.raises(git_start.NoRecord):
        git_start.git(evil, *args, tree=git_start.Tree(planted.main, evil))
    for name, said in (('config.worktree', ''), ('commondir', (evil / '.git').as_posix())):
        held = planted.record / name
        before = held.read_text() if held.exists() else None
        held.write_text(said)
        with pytest.raises(git_start.NoRecord):
            git_start.git(planted.one, *args, tree=tree)
        held.unlink() if before is None else held.write_text(before)
    other = planted.record.parent / 'two'
    shutil.copytree(planted.record, other)
    for said in ('any', '.git/', '', ' '):  # another chat's record names this folder too; git reads some of these
        (other / 'gitdir').write_text(f'{planted.one.as_posix()}/{said}\n')
        with pytest.raises(git_start.NoRecord):
            git_start.git(planted.one, *args, tree=tree)
    shutil.rmtree(other)
    planted.git(planted.main, 'config', 'branch.fix-worktreeConfig.merge', 'x')
    planted.git(planted.main, 'config', 'extensions.worktreeConfig', 'false')
    assert git_start.git(planted.one, *args, tree=tree).returncode == 0
    planted.git(planted.main, 'config', 'extensions.worktreeConfig', 'on')
    with pytest.raises(git_start.NoRecord):
        git_start.git(planted.one, *args, tree=tree)
    planted.git(planted.main, 'config', '--unset', 'extensions.worktreeConfig')
    (planted.one / '.git').write_text(f'gitdir: {planted.record.as_posix()}\n')  # else git itself refuses to remove it
    inner = planted.new(planted.one / 'inner')
    planted.git(planted.one, 'add', 'inner')
    assert git_start.holds_another(tree)
    inner.rename(tmp_path / 'away')  # as `git worktree add` leaves a submodule: git removes such a tree
    inner.mkdir()
    assert not git_start.holds_another(tree)
    inner.rmdir()
    (tmp_path / 'away').rename(inner)
    with pytest.raises(git_start.NoRecord):  # `status` by the record is silent about work in there
        git_start.git(planted.main, *remove, '--force', tree=tree)
    planted.git(planted.one, 'rm', '-qf', '--cached', 'inner')
    assert (inner / 'a.txt').is_file()
    left = planted.record / 'modules'
    left.mkdir()
    with pytest.raises(git_start.NoRecord):  # its index names no submodule now, but the commits in there are not gone
        git_start.git(planted.main, *remove, '--force', tree=tree)
    assert planted.one.is_dir() and left.is_dir()
    left.rmdir()
    assert git_start.git(planted.main, *remove, '--force', tree=tree).returncode == 0 and not planted.ran()
    assert not planted.one.exists()


@pytest.mark.parametrize('args, needs', [
    (['status'], True), (['ls-files', '-zm'], True), (['ls-files', '-z'], False), (['diff', 'HEAD'], True),
    (['diff', 'HEAD', 'a.txt'], True), (['diff', 'HEAD', 'one', '--'], False), (['diff', 'HEAD..one', '--'], False),
    (['diff', '../a..b'], True), (['grep', '-O', 'x'], True),
    (['diff', '--cached'], False),
    (['diff-index', '--cached', 'HEAD', '--'], False), (['diff-index', '-z', 'HEAD', '--'], True),
    (['hash-object', 'a.txt'], True), (['-c', 'core.quotePath=false', 'blame', 'a.txt'], True),
    (['log', '--textc'], True), (['log', '--format=%G?'], True), (['log', '--pretty=mine'], True),
    (['log', '--format=%H', '--text'], False), (['for-each-ref', '--format=%(signature)'], True),
    (['cat-file', '--batch-command'], True), (['describe', '--always'], False), (['describe', '--dirty'], True),
    (['hash-object', '--stdin'], False), (['hash-object', '--stdin', '--path=a.txt'], True),
    (['commit', '-am', 'x'], True),
    (['reset', '--hard'], True), (['worktree', 'list'], False), (['worktree', 'remove', '../one'], True),
    (['config', '--get', 'user.name'], False), (['config', 'user.name', 'x'], True), (['no-such-verb'], True),
    (['tag', '--list', 'v*'], False), (['tag', '-v', 'x'], True), (['branch', '--list', '--format=%(refname)'], False),
    (['branch', '--list', '--format=%(signature)'], True), (['branch', 'new'], True),
    (['reflog', 'show', 'HEAD'], False), (['reflog', 'expire', '--all'], True), (['reflog'], True),
    (['stash', 'list'], False), (['stash'], True), (['stash', 'show'], True),
    (['fetch'], True), (['push'], True)])
def test_a_call_that_could_start_a_filter_says_whose_folder_it_is(planted, args, needs):
    """Fault: a caller reads a stranger's work tree without anyone having decided it."""
    planted.filter(planted.main)
    if needs:
        with pytest.raises(ValueError):
            git_start.git(planted.main, *args)
    else:
        assert git_start.git(planted.main, *args).returncode == 0
    assert not planted.ran()


def test_place_asks_once_and_never_repeats_a_configs_lie(planted, tmp_path, monkeypatch):
    """Faults: a start for each of the three; a caller deletes in the folder `core.worktree` names."""
    monkeypatch.setenv('GIT_DIR', str(tmp_path / 'elsewhere'))  # as inside a git hook
    before = git_start.starts['rev-parse']
    for _ in range(2):
        found = git_start.place(planted.one)
    assert git_start.starts['rev-parse'] == before + 1 and found == git_start.Place(
        *(Path(os.path.realpath(path)) for path in (planted.one, planted.main / '.git', planted.record)))
    monkeypatch.delenv('GIT_DIR')
    assert git_start.text(planted.one, 'status', '--porcelain', own=True) == ' M a.txt'
    planted.git(planted.main, 'config', 'core.worktree', str(tmp_path / 'other'))
    (tmp_path / 'other').mkdir()
    git_start.forget_places()
    assert git_start.place(planted.main) is None and git_start.place(tmp_path) is None


@pytest.mark.skipif(sys.platform != 'win32', reason='only Windows starts a .cmd by the bare name')
def test_a_git_cmd_first_on_path_is_never_started(planted, tmp_path, monkeypatch):
    """Faults: cmd eats the `^` of a revision, so a commit reads as absent; it runs what an argument holds."""
    (tmp_path / 'early').mkdir()
    (tmp_path / 'early' / 'git.cmd').write_text('@echo x>>"%~dp0started"\n@git.exe %*\n')
    monkeypatch.setenv('PATH', str(tmp_path / 'early') + os.pathsep + os.environ['PATH'])
    head = planted.git(planted.main, 'rev-parse', 'HEAD')
    assert git_start.text(planted.main, 'rev-parse', '--verify', '-q', 'HEAD^{commit}') == head
    assert git_start.text(planted.main, 'config', '--get', 'user.name') == 'Test'
    assert not (tmp_path / 'early' / 'started').exists()
