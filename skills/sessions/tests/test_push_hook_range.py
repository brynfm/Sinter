"""What the installed pre-push hook scans: every commit the push address lacks, whatever this clone remembers of a server.
A break here lets a key out that the scan never read, or refuses pushes for what the server has had all along."""
import subprocess

import pytest

import privacy_hooks
import push_range
import sessions_claude_md as auto
from test_privacy_hooks import commit, git, head, KEY, new_repo, privacy_on, ZERO

pytestmark = pytest.mark.usefixtures('privacy_git')


@pytest.fixture(params=['privacy off', 'privacy on'])
def repo(tmp_path, request):
    """One clean commit on the server's main, then the hook installed."""
    folder = new_repo(tmp_path, 'repo')
    privacy_on(folder, tmp_path, mode=request.param == 'privacy on')
    commit(folder, 'README.md', '# Project\n', 'start')
    git(folder, 'push', '-q', 'origin', 'main')
    assert auto.install_hook(folder) == 'installed'
    return folder


def pushed(folder, *what):
    return subprocess.run(['git', 'push', 'origin', *what], cwd=folder, capture_output=True, text=True, encoding='utf-8',
                          errors='replace')


def with_a_key(folder, branch):
    """`branch`, a commit with a key on it, on the server past the hook; then a clean one that is not."""
    git(folder, 'switch', '-q', '-c', branch)
    commit(folder, 'keys.txt', f'aws = {KEY}\n')
    git(folder, 'push', '-q', '--no-verify', 'origin', branch)
    commit(folder, 'later.txt', 'clean\n')


def gone_from_the_server(folder, tmp_path):
    with_a_key(folder, 'old')
    git(tmp_path / 'repo-remote.git', 'update-ref', '-d', 'refs/heads/old')
    git(folder, 'switch', '-q', '-c', 'work')
    return 'work'


def another_push_address(folder, tmp_path):
    with_a_key(folder, 'work')
    public = tmp_path / 'public.git'
    git(tmp_path, 'clone', '-q', '--bare', '--single-branch', '--branch', 'main', str(tmp_path / 'repo-remote.git'), str(public))
    git(folder, 'remote', 'set-url', '--push', 'origin', public.as_posix())
    return 'work'


def a_branch_that_address_has(folder, tmp_path):
    branch = another_push_address(folder, tmp_path)
    git(folder, 'switch', '-q', 'main')
    git(folder, 'merge', '-q', '--ff-only', branch)
    return 'main'


def an_address_git_rewrites(folder, tmp_path):
    """A question to the push address goes to a mirror that still has the branch, by `insteadOf`; the push does not."""
    with_a_key(folder, 'work')
    server, mirror = tmp_path / 'repo-remote.git', tmp_path / 'mirror.git'
    git(tmp_path, 'clone', '-q', '--mirror', str(server), str(mirror))
    git(server, 'update-ref', '-d', 'refs/heads/work')
    git(folder, 'remote', 'set-url', 'origin', 'short:repo')
    git(folder, 'config', f'url.{server.as_posix()}.pushInsteadOf', 'short:repo')
    git(folder, 'config', f'url.{mirror.as_posix()}.insteadOf', server.as_posix())
    return 'work'


@pytest.mark.parametrize('arrange', [gone_from_the_server, another_push_address, a_branch_that_address_has,
                                     an_address_git_rewrites])
def test_a_commit_the_push_address_lacks_is_scanned(repo, tmp_path, arrange):
    branch = arrange(repo, tmp_path)
    before = git(repo, 'ls-remote', git(repo, 'remote', 'get-url', '--push', 'origin'))
    done = pushed(repo, branch)
    assert done.returncode != 0 and 'keys.txt' in done.stderr and KEY not in done.stderr, done.stderr
    assert git(repo, 'ls-remote', git(repo, 'remote', 'get-url', '--push', 'origin')) == before


def test_what_the_push_address_has_is_not_scanned_again(repo):
    with_a_key(repo, 'work')
    git(repo, 'push', '-q', '--no-verify', 'origin', 'work:main')
    git(repo, 'switch', '-q', '-c', 'topic')
    commit(repo, 'topic.txt', 'fine\n')
    done = pushed(repo, 'topic')
    assert done.returncode == 0, done.stderr


def test_the_server_is_asked_only_when_a_commit_may_be_there_and_no_answer_means_all_is_scanned(repo, tmp_path, capfd):
    nowhere, start = (tmp_path / 'nowhere.git').as_posix(), head(repo)

    def refused(before):
        line = f'refs/heads/work {head(repo)} refs/heads/work {before}'
        return privacy_hooks.pre_push(repo, 'origin', nowhere, [line])
    commit(repo, 'plain.txt', 'fine\n')
    assert refused(start) == 0 and 'could not be asked' not in capfd.readouterr().err  # git named the server's commit: nothing to ask
    with_a_key(repo, 'work')
    assert refused(ZERO) == 1
    said = capfd.readouterr().err
    assert 'keys.txt' in said and 'could not be asked' in said and KEY not in said


def test_a_partial_clone_does_not_fetch_what_the_server_names(tmp_path):
    """Fault: git fetches each id the clone lacks, one connection apiece: a push to a big server looks hung."""
    source, clone = new_repo(tmp_path, 'repo'), tmp_path / 'clone'
    git(source, 'config', 'user.name', 'Test Author')
    git(source, 'config', 'user.email', 'author@project.example')
    commit(source, 'README.md', '# Project\n', 'start')
    git(source, 'push', '-q', 'origin', 'main')
    server = tmp_path / 'repo-remote.git'
    git(server, 'config', 'uploadpack.allowFilter', 'true')
    git(tmp_path, 'clone', '-q', '--filter=blob:none', server.as_uri(), str(clone))
    git(source, 'switch', '-q', '-c', 'theirs')
    commit(source, 'theirs.txt', 'unknown to the clone\n')
    git(source, 'push', '-q', 'origin', 'theirs')
    packs, tip = set((clone / '.git/objects/pack').iterdir()), head(clone)
    address = push_range.PushAddress(clone, server.as_uri(), [f'refs/heads/new {tip} refs/heads/new {ZERO}'])
    assert address.lacks(tip) == [] and set((clone / '.git/objects/pack').iterdir()) == packs
