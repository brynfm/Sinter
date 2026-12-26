"""push_range: what the push address lacks, through both scans (prepush_scan mode off, privacy_hooks mode on)."""
import pytest

import prepush_scan
import privacy_commits
import privacy_hooks
import push_range
from test_privacy_hooks import KEY, ZERO, commit, git, head, new_repo, privacy_on, url

pytestmark = pytest.mark.usefixtures('privacy_git')
UNKNOWN = 'd' * 40


@pytest.fixture
def topic(tmp_path):
    """main pushed clean; branch topic: a key added, then taken out, pushed and still named by its tracking ref."""
    folder = new_repo(tmp_path, 'repo')
    git(folder, 'config', 'user.name', 'Test Author')
    git(folder, 'config', 'user.email', 'author@project.example')
    commit(folder, 'README.md', '# Project\n')
    git(folder, 'push', '-q', 'origin', 'main')
    git(folder, 'checkout', '-q', '-b', 'topic')
    commit(folder, 'key.md', f'{KEY}\n')
    commit(folder, 'key.md', 'gone\n')
    git(folder, 'push', '-q', 'origin', 'topic')
    return folder


def at_address(folder):
    """The ids the push address names, as `git ls-remote` gives them."""
    address = git(folder, 'remote', 'get-url', '--push', 'origin')
    return [line.split('\t')[0] for line in git(folder, 'ls-remote', address).splitlines()]


def scanned(folder, mode_on, **held):
    lines = [f'refs/heads/topic {head(folder)} refs/heads/topic {ZERO}']
    if mode_on:
        scope = privacy_commits.scope_of(folder, {})
        return [finding.path for finding in privacy_hooks.push_findings(folder, url(folder), lines, scope, None, **held)]
    return prepush_scan.scan_push(folder, 'origin', url(folder), lines, **held)


@pytest.mark.parametrize('mode_on', [False, True])
def test_a_branch_deleted_on_the_server_is_scanned_again(topic, tmp_path, mode_on):
    """Fault: the tracking ref left behind hides the key from the scan of the branch pushed anew."""
    if mode_on:
        privacy_on(topic, tmp_path)
    git(tmp_path / 'repo-remote.git', 'update-ref', '-d', 'refs/heads/topic')
    assert any('key.md' in found for found in scanned(topic, mode_on, held=[*at_address(topic), UNKNOWN]))


@pytest.mark.parametrize('mode_on', [False, True])
def test_a_push_address_other_than_the_fetch_address_is_the_one_that_counts(topic, tmp_path, mode_on):
    """Fault: what the fetch server holds is taken for what the push server holds."""
    if mode_on:
        privacy_on(topic, tmp_path)
    git(tmp_path, 'init', '-q', '--bare', '-b', 'main', str(tmp_path / 'other.git'))
    git(topic, 'remote', 'set-url', '--push', 'origin', (tmp_path / 'other.git').as_posix())
    assert at_address(topic) == []
    for held in ([], None):  # an empty server, and one that gave no answer
        assert any('key.md' in found for found in scanned(topic, mode_on, held=held))


def test_only_commits_here_are_subtracted(topic, monkeypatch, tmp_path):
    """Faults: a server's id read as an option, a blob, tree or unknown id failing the scan, a stand-in commit or
    another repository's GIT_DIR deciding the range."""
    root, first, tip = git(topic, 'rev-parse', 'main'), git(topic, 'rev-parse', 'HEAD~1'), head(topic)
    git(topic, 'tag', '-a', 'v1', '-m', 'one', first)
    tag = git(topic, 'rev-parse', 'refs/tags/v1')
    others = [UNKNOWN, git(topic, 'rev-parse', 'HEAD:key.md'), git(topic, 'rev-parse', 'HEAD^{tree}'), '--all', '^' + tip]
    git(topic, 'replace', '--graft', tip)  # shown as a root commit
    monkeypatch.setenv('GIT_DIR', str(tmp_path / 'nowhere'))
    assert push_range.commits_lacking(topic, tip, [*others, root]) == [tip, first]
    assert push_range.commits_lacking(topic, tip, [*others, tag]) == [tip]
    assert push_range.commits_lacking(topic, tip, others) == [tip, first, root]
    for bad in ('topic', '--all', UNKNOWN):
        with pytest.raises(push_range.RangeUnknown):
            push_range.commits_lacking(topic, bad, [])


@pytest.mark.parametrize('mode_on', [False, True])
def test_the_repositorys_own_files_hide_no_commit_and_no_message(topic, tmp_path, mode_on):
    """Fault: a parent planted in `info/grafts`, a cut in `shallow` or a message shown in another encoding takes a key
    out of the scan's sight."""
    if mode_on:
        privacy_on(topic, tmp_path)
    root, first, tip = git(topic, 'rev-parse', 'main'), git(topic, 'rev-parse', 'HEAD~1'), head(topic)
    twin = git(topic, 'commit-tree', '-m', 'same files', f'{first}^{{tree}}')
    (topic / '.git' / 'info').mkdir(exist_ok=True)
    (topic / '.git' / 'info' / 'grafts').write_text(f'{tip} {root}\n')
    assert git(topic, 'rev-list', '--count', f'{root}..{tip}') == '1'  # the trap itself works
    assert any('key.md' in found for found in scanned(topic, mode_on, held=[root]))
    (topic / '.git' / 'info' / 'grafts').write_text(f'{first} {twin}\n')  # shown as changing nothing
    assert any('key.md' in found for found in scanned(topic, mode_on, held=[root]))
    git(topic, '-c', 'i18n.commitEncoding=CP037', 'commit', '-q', '--allow-empty', '-m', f'says {KEY}', '--')
    assert any('commit message' in found or 'message' in found for found in scanned(topic, mode_on, held=[tip]))
    (topic / '.git' / 'shallow').write_text(f'{tip}\n')
    with pytest.raises(push_range.RangeUnknown, match='git fetch --unshallow'):
        scanned(topic, mode_on, held=[root])
