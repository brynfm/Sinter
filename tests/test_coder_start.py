"""j48 T3: scripts/coder-start.sh, Sinter's Coder start script. Refusals come before any git call; a pinned commit (or
main, opted in) is fetched into a clone, then `sinter.py install --machine linux --apply` runs. The script under test is
this tree's; the Sinter it installs is HEAD's, cloned from a bare origin. Git's own sh on Windows, never bash or WSL."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import ROOT, working_python3
from sinterlib.old_names import OLD_ENV_PREFIX

SCRIPT = ROOT / 'scripts' / 'coder-start.sh'
NOTHING = 'Nothing to write; the record is up to date.'
GIT = shutil.which('git')


def find_sh() -> Path | None:
    if sys.platform == 'win32':
        if not GIT:
            return None
        # Git's own sh: <git>/bin/sh.exe, whether PATH found <git>/cmd/git.exe or <git>/mingw64/bin/git.exe
        return next((parent / 'bin' / 'sh.exe' for parent in Path(GIT).parents[1:3]
                     if (parent / 'bin' / 'sh.exe').is_file()), None)
    found = shutil.which('sh')
    return Path(found) if found else None


SH = find_sh()
pytestmark = pytest.mark.skipif(SH is None, reason='no POSIX sh here')


def git(*args) -> str:
    return subprocess.run(['git', *map(str, args)], check=True, capture_output=True, text=True).stdout.strip()


HEAD = git('-C', ROOT, 'rev-parse', 'HEAD')
PARENT = git('-C', ROOT, 'rev-parse', 'HEAD~1')


def branches(repo: Path) -> list:
    return git('-C', repo, 'for-each-ref', '--format=%(refname)', 'refs/heads').split()


def bare_origin(folder: Path, good: str | None = None, source: Path = ROOT) -> str:
    """A bare origin at `folder`: main = ROOT's HEAD, old = the commit before it, good = `good` when given. Its file://
    URL. No other branch: `source`'s own (its `good` above all) must never gate a workspace here (review I2)."""
    git('clone', '-q', '--bare', source, folder)
    deletes = ''.join(f'delete {name}\n' for name in branches(folder))
    # bytes: text mode on Windows would send CRLF, and update-ref takes the CR as part of the name
    subprocess.run(['git', '-C', str(folder), 'update-ref', '--stdin'], input=deletes.encode('utf-8'), check=True)
    git('-C', folder, 'update-ref', 'refs/heads/main', HEAD)
    # source on another branch (a worktree): HEAD named that deleted branch -> clones checked out nothing
    git('-C', folder, 'symbolic-ref', 'HEAD', 'refs/heads/main')
    git('-C', folder, 'update-ref', 'refs/heads/old', PARENT)
    if good is not None:
        git('-C', folder, 'update-ref', 'refs/heads/good', good)
    return folder.as_uri()


@pytest.fixture(scope='module')
def origin(tmp_path_factory):
    """(The shared bare origin's file:// URL, the HEAD commit id)."""
    return bare_origin(tmp_path_factory.mktemp('origin') / 'sinter.git'), HEAD


class Workspace:
    """A fake workspace: its home (SINTER_DIR defaults to home/sinter), a Claude config dir, and a bin folder first on PATH
    holding a `python3` shim. PATH holds git's folder and nothing else of this machine's: no editor command line."""

    def __init__(self, tmp: Path, url: str, python_folder: Path | None = None):
        self.home, self.bin = tmp / 'home', tmp / 'bin'
        self.claude, self.clone = self.home / '.claude', self.home / 'sinter'
        self.claude.mkdir(parents=True)
        self.bin.mkdir()
        self.shim('python3', f'exec "{Path(sys.executable).as_posix()}" "$@"')
        places = [str(self.bin), str(Path(GIT).parent)]
        if python_folder is not None:  # j172 D1: install's check runs `python3` itself, not through sh's shim
            places.append(str(python_folder))
        if sys.platform != 'win32':
            places += ['/usr/bin', '/bin']
        self.env = {'HOME': str(self.home), 'USERPROFILE': str(self.home), 'CLAUDE_CONFIG_DIR': str(self.claude),
                    'PATH': os.pathsep.join(places), 'SINTER_URL': url, 'TEMP': str(tmp), 'TMP': str(tmp)}
        if 'SYSTEMROOT' in os.environ:  # Windows: Python needs it to start
            self.env['SYSTEMROOT'] = os.environ['SYSTEMROOT']

    def shim(self, name: str, body: str) -> None:
        path = self.bin / name
        path.write_bytes(f'#!/bin/sh\n{body}\n'.encode('utf-8'))
        path.chmod(0o755)

    def spy_on_git(self) -> Path:
        """A `git` shim that only leaves a mark: the mark's path."""
        mark = self.bin.parent / 'git-was-called'
        self.shim('git', f': > "{mark.as_posix()}"\nexit 1')
        return mark

    def log_git(self) -> Path:
        """A `git` shim that logs each call's arguments, then runs git: the log's path."""
        log = self.bin.parent / 'git-calls.txt'
        self.shim('git', f'printf \'%s\\n\' "$*" >> "{log.as_posix()}"\nexec "{Path(GIT).as_posix()}" "$@"')
        return log

    def start(self, before: str = '', cwd: Path | None = None, **values) -> subprocess.CompletedProcess:
        """Run the script with `values` set (None = unset); `before`: PATH entries ahead of bin, `cwd` its folder."""
        env = dict(self.env)
        for name, value in values.items():
            if value is None:
                env.pop(name, None)
            else:
                env[name] = value
        # Git's sh.exe puts its own folders before PATH: bin goes first again inside, so its shims win there too.
        first = self.bin.as_posix()
        if sys.platform == 'win32':
            first = '/' + first[0].lower() + first[2:]  # C:/x -> /c/x: a drive colon would split PATH
        # With `before`, the script is sourced: Git's sh makes a relative PATH entry absolute when it starts another.
        run = '. "$2"' if before else 'exec sh "$2"'
        return subprocess.run([str(SH), '-c', f'PATH="$1:$PATH"; export PATH; {run}', 'sh', before + first,
                               str(SCRIPT)], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding='utf-8', errors='replace', timeout=180, cwd=cwd)


@pytest.fixture(scope='module')
def python_folder(tmp_path_factory):
    """One working python3 for the module's workspaces (a Windows copy is ~7 MB: once, not per test)."""
    folder = tmp_path_factory.mktemp('python3')
    working_python3(folder)
    return folder


@pytest.fixture
def workspace(tmp_path, origin, python_folder):
    return Workspace(tmp_path, origin[0], python_folder)


def said(run) -> str:
    return run.stdout + run.stderr


def test_pinned_sha_installs_and_second_start_changes_nothing(workspace, origin):
    runs = [workspace.start(SINTER_REF=origin[1]) for _ in range(2)]
    for run in runs:
        assert run.returncode == 0, said(run)
    assert 'Written: ' in runs[0].stdout
    assert NOTHING in runs[1].stdout and 'Written: ' not in runs[1].stdout
    assert git('-C', workspace.clone, 'rev-parse', 'HEAD') == origin[1]
    assert subprocess.run(['git', '-C', str(workspace.clone), 'symbolic-ref', '-q', 'HEAD']).returncode != 0


@pytest.mark.parametrize('url', ['https://u:x@example.invalid/sinter.git', 'https://token@example.invalid/sinter.git',
                                 'https://user@example.invalid/sinter.git', 'ssh://git:pw@example.invalid/sinter.git',
                                 'git+ssh://git:pw@example.invalid/sinter.git'])
def test_userinfo_url_is_refused_before_any_git_call(workspace, origin, url):
    mark = workspace.spy_on_git()
    run = workspace.start(SINTER_URL=url, SINTER_REF=origin[1])
    assert run.returncode == 2, said(run)
    assert 'SINTER_URL holds a user name or token' in run.stdout
    assert not mark.exists() and not workspace.clone.exists()
    assert url.split('//')[1].split('/')[0] not in said(run)  # the user part and host, as written


@pytest.mark.parametrize('url', ['ssh://git@example.invalid/sinter.git', 'git+ssh://git@example.invalid/sinter.git',
                                 'ssh+git://git@example.invalid/sinter.git'])
def test_ssh_user_without_a_password_passes_the_url_check(workspace, origin, url):
    mark = workspace.spy_on_git()  # its clone fails: exit 4, after the URL check
    run = workspace.start(SINTER_URL=url, SINTER_REF=origin[1])
    assert run.returncode == 4, said(run)
    assert 'SINTER_URL holds' not in run.stdout and mark.exists()


def test_url_starting_with_a_dash_is_refused(workspace, origin):
    mark = workspace.spy_on_git()
    run = workspace.start(SINTER_URL='--upload-pack=touch here', SINTER_REF=origin[1])
    assert run.returncode == 2, said(run)
    assert 'SINTER_URL must not start with -' in run.stdout
    assert not mark.exists()


def test_relative_sinter_dir_is_refused(workspace, origin):
    mark = workspace.spy_on_git()
    run = workspace.start(SINTER_DIR='relative/sinter', SINTER_REF=origin[1])
    assert run.returncode == 2, said(run)
    assert 'SINTER_DIR must be an absolute path' in run.stdout
    assert not mark.exists()


@pytest.mark.parametrize('url', ['http://example.invalid/sinter.git', 'git://example.invalid/sinter.git'])
def test_follow_refuses_unauthenticated_transports(workspace, origin, url):
    mark = workspace.spy_on_git()
    run = workspace.start(SINTER_URL=url, SINTER_FOLLOW='main')
    assert run.returncode == 2, said(run)
    assert 'SINTER_FOLLOW=main needs' in run.stdout
    assert not mark.exists()


def test_follow_other_than_main_is_refused(workspace, origin):
    mark = workspace.spy_on_git()
    run = workspace.start(SINTER_FOLLOW='master', SINTER_REF=origin[1])
    assert run.returncode == 2, said(run)
    assert 'SINTER_FOLLOW takes only main.' in run.stdout
    assert not mark.exists() and not workspace.clone.exists()


@pytest.mark.parametrize('ref', [None, '', 'main', 'short', 'upper', 'long'])
def test_missing_or_short_ref_without_follow_is_refused(workspace, origin, ref):
    head = origin[1]
    ref = {'short': head[:39], 'upper': 'A' + head[1:], 'long': head + '0'}.get(ref, ref)
    mark = workspace.spy_on_git()
    run = workspace.start(SINTER_REF=ref)
    assert run.returncode == 2, said(run)
    assert 'SINTER_REF must be a full 40-character commit id' in run.stdout
    assert not mark.exists() and not workspace.clone.exists()


def test_follow_main_checks_out_fetch_head_detached(workspace, origin):
    run = workspace.start(SINTER_FOLLOW='main', SINTER_REF='not-a-commit')
    assert run.returncode == 0, said(run)
    assert 'Following main (SINTER_FOLLOW=main): SINTER_REF is ignored.' in run.stdout
    assert 'Following main: origin has no good branch, so main is checked out.' in run.stdout
    assert 'Written: ' in run.stdout
    assert git('-C', workspace.clone, 'rev-parse', 'HEAD') == origin[1]
    assert subprocess.run(['git', '-C', str(workspace.clone), 'symbolic-ref', '-q', 'HEAD']).returncode != 0


def test_follow_main_takes_the_branch_not_a_tag_named_main(workspace, tmp_path):
    url = bare_origin(tmp_path / 'tagged.git')
    git('-C', tmp_path / 'tagged.git', 'tag', 'main', PARENT)
    run = workspace.start(SINTER_URL=url, SINTER_FOLLOW='main')
    assert run.returncode == 0, said(run)
    assert git('-C', workspace.clone, 'rev-parse', 'HEAD') == HEAD


# j172 review I1: the install's gate refuses a HEAD origin/good does not hold; nobody is there to pass --unproven.
GOOD_LINE = 'Following main: origin has a good branch (proven on the canary machine), so good is checked out.'


def log_install(workspace) -> Path:
    """A `python3` shim that logs its arguments and installs nothing: the log's path."""
    log = workspace.bin.parent / 'python3-args.txt'
    workspace.shim('python3', f'echo "$*" > "{log.as_posix()}"')
    return log


def test_follow_main_installs_origin_good_when_it_is_behind_main(workspace, tmp_path):
    url = bare_origin(tmp_path / 'good.git', good=PARENT)
    run = workspace.start(SINTER_URL=url, SINTER_FOLLOW='main')
    assert run.returncode == 0, said(run)
    assert GOOD_LINE in run.stdout and 'Written: ' in run.stdout
    assert git('-C', workspace.clone, 'rev-parse', 'HEAD') == PARENT


def test_a_later_start_fetches_the_moved_good(workspace, tmp_path):
    url = bare_origin(tmp_path / 'good.git', good=PARENT)
    log = log_install(workspace)
    assert workspace.start(SINTER_URL=url, SINTER_FOLLOW='main').returncode == 0
    assert git('-C', workspace.clone, 'rev-parse', 'HEAD') == PARENT
    git('-C', tmp_path / 'good.git', 'update-ref', 'refs/heads/good', HEAD)
    run = workspace.start(SINTER_URL=url, SINTER_FOLLOW='main')
    assert run.returncode == 0, said(run)
    assert git('-C', workspace.clone, 'rev-parse', 'HEAD') == HEAD
    assert log.read_text(encoding='utf-8').split() == ['sinter.py', 'install', '--machine', 'linux', '--apply']


def test_a_good_gone_from_origin_no_longer_holds_main_back(workspace, tmp_path):
    url = bare_origin(tmp_path / 'good.git', good=PARENT)
    git('clone', '-q', '--no-checkout', url, workspace.clone)  # the clone holds origin/good
    git('-C', tmp_path / 'good.git', 'update-ref', '-d', 'refs/heads/good')
    log_install(workspace)
    run = workspace.start(SINTER_URL=url, SINTER_FOLLOW='main')
    assert run.returncode == 0, said(run)
    assert 'Following main: origin has no good branch, so main is checked out.' in run.stdout
    assert git('-C', workspace.clone, 'rev-parse', 'HEAD') == HEAD
    assert 'refs/remotes/origin/good' not in git('-C', workspace.clone, 'for-each-ref', '--format=%(refname)')


def test_a_failed_read_of_good_never_drops_it_for_unproven_main(workspace, tmp_path):
    # Final M7: a passing fault on good's fetch while main's works is no "origin has no good": the stale origin/good
    # stays and the copy already here is installed, never unproven main.
    url = bare_origin(tmp_path / 'good.git', good=PARENT)
    log_install(workspace)
    assert workspace.start(SINTER_URL=url, SINTER_FOLLOW='main').returncode == 0
    workspace.shim('git', 'case "$*" in *refs/heads/good*) echo "fatal: unable to access origin" >&2; exit 128;; esac\n'
                          f'exec "{Path(GIT).as_posix()}" "$@"')
    run = workspace.start(SINTER_URL=url, SINTER_FOLLOW='main')
    assert run.returncode == 0, said(run)
    assert 'Could not fetch Sinter: installing the copy already here.' in run.stdout, said(run)
    assert 'origin has no good branch' not in run.stdout, said(run)
    assert git('-C', workspace.clone, 'rev-parse', 'HEAD') == PARENT
    assert git('-C', workspace.clone, 'rev-parse', 'refs/remotes/origin/good') == PARENT


def test_a_pinned_commit_ahead_of_good_installs(workspace, tmp_path):
    url = bare_origin(tmp_path / 'good.git', good=PARENT)
    run = workspace.start(SINTER_URL=url, SINTER_REF=HEAD)
    assert run.returncode == 0, said(run)
    assert 'Written: ' in run.stdout and 'Not yet installed cleanly' not in run.stdout
    assert git('-C', workspace.clone, 'rev-parse', 'HEAD') == HEAD


def test_a_pin_from_before_the_gate_gets_no_unproven_flag(workspace, tmp_path):
    """A pinned commit without sinterlib/proven.py (from before the gate) installs without --unproven. Every real such
    commit also predates sinter.py (the rename came later), so the test makes one: HEAD less that file."""
    folder = tmp_path / 'gate.git'
    url = bare_origin(folder)
    env = {**os.environ, 'GIT_INDEX_FILE': str(tmp_path / 'gate-index'), 'GIT_AUTHOR_NAME': 'test',
           'GIT_AUTHOR_EMAIL': 'test@example.invalid', 'GIT_COMMITTER_NAME': 'test',
           'GIT_COMMITTER_EMAIL': 'test@example.invalid'}

    empty = tmp_path / 'gate-work'  # update-index wants a work tree; --force-remove never reads it
    empty.mkdir()

    def bare(*args) -> str:
        return subprocess.run(['git', '-C', str(folder), f'--work-tree={empty}', *args], env=env, check=True,
                              capture_output=True, text=True).stdout.strip()
    bare('read-tree', HEAD)
    bare('update-index', '--force-remove', 'sinterlib/proven.py')
    before = bare('commit-tree', bare('write-tree'), '-p', HEAD, '-m', 'before the gate')
    bare('update-ref', 'refs/heads/main', before)  # reachable: a fetch by id needs it
    log = log_install(workspace)
    run = workspace.start(SINTER_URL=url, SINTER_REF=before)
    assert run.returncode == 0, said(run)
    assert log.read_text(encoding='utf-8').split() == ['sinter.py', 'install', '--machine', 'linux', '--apply']
    assert workspace.start(SINTER_URL=url, SINTER_REF=HEAD).returncode == 0
    assert log.read_text(encoding='utf-8').split()[-1] == '--unproven'


def test_a_good_branch_in_the_source_repo_never_reaches_the_origin(tmp_path):
    # I2: clone --bare copies every local branch; the real repo's `good` (made by a canary install) must not gate here.
    source = tmp_path / 'source.git'
    git('clone', '-q', '--bare', ROOT, source)
    for name in ('good', 'side'):
        git('-C', source, 'update-ref', f'refs/heads/{name}', PARENT)
    bare_origin(tmp_path / 'plain.git', source=source)
    assert branches(tmp_path / 'plain.git') == ['refs/heads/main', 'refs/heads/old']
    bare_origin(tmp_path / 'gated.git', good=PARENT, source=source)
    assert branches(tmp_path / 'gated.git') == ['refs/heads/good', 'refs/heads/main', 'refs/heads/old']


def test_head_mismatch_exits_3(workspace, origin):
    real = Path(GIT).as_posix()
    workspace.shim('git', f'case "$*" in *"rev-parse HEAD"*) echo {"0" * 40}; exit 0 ;; esac\nexec "{real}" "$@"')
    run = workspace.start(SINTER_REF=origin[1])
    assert run.returncode == 3, said(run)
    assert 'HEAD is not the commit SINTER_REF names: nothing installed.' in run.stdout
    assert 'Written: ' not in run.stdout and not (workspace.claude / 'sinter' / 'installed.json').exists()


@pytest.mark.parametrize('key, value', [('credential.helper', 'store'),
                                        ('http.https://example.invalid/.extraheader', 'AUTHORIZATION: secret-x'),
                                        ('http.extraheader', 'AUTHORIZATION: secret-x'),
                                        ('url.https://example.invalid/.insteadOf', 'file:///elsewhere'),
                                        ('remote.origin.pushurl', 'https://u:secret-x@example.invalid/sinter.git'),
                                        # ledger T3-M3: a rewrite to a URL with a token; a token only in a key
                                        ('url.https://u:secret-x@example.invalid/.insteadOf', 'https://x.invalid/'),
                                        ('http.https://u:secret-x@example.invalid/.sslVerify', 'true'),
                                        # ledger SEC-N1: settings that run a command of the clone's choosing
                                        ('core.hooksPath', '/secret-x/hooks'), ('core.fsmonitor', 'secret-x'),
                                        ('core.sshCommand', 'ssh -i /secret-x'),
                                        # SEC-N4: more settings that run a command of the clone's choosing
                                        ('filter.x.clean', 'secret-x'), ('filter.x.process', 'secret-x'),
                                        ('remote.origin.uploadpack', 'secret-x'),
                                        ('remote.origin.receivepack', 'secret-x'),
                                        ('core.gitProxy', 'secret-x'), ('core.askPass', 'secret-x')])
def test_credential_helper_in_git_config_is_refused(workspace, origin, key, value):
    git('clone', '-q', '--no-checkout', origin[0], workspace.clone)
    git('-C', workspace.clone, 'config', key, value)
    run = workspace.start(SINTER_REF=origin[1])
    assert run.returncode == 3, said(run)
    assert "The clone's git config holds" in run.stdout
    assert 'secret-x' not in said(run)
    assert not (workspace.claude / 'sinter' / 'installed.json').exists()


@pytest.mark.parametrize('key', ['include.path', 'includeIf.gitdir:/nowhere/.path'])  # includeIf: ledger T3-M3
def test_an_included_config_file_is_refused(workspace, origin, tmp_path, key):
    included = tmp_path / 'included.cfg'
    included.write_text('[credential]\n\thelper = store\n', encoding='utf-8')
    git('clone', '-q', '--no-checkout', origin[0], workspace.clone)
    git('-C', workspace.clone, 'config', key, included.as_posix())
    run = workspace.start(SINTER_REF=origin[1])
    assert run.returncode == 3, said(run)
    assert "The clone's git config holds" in run.stdout
    assert not (workspace.claude / 'sinter' / 'installed.json').exists()


def test_credential_check_runs_before_any_fetch(workspace, origin):
    git('clone', '-q', '--no-checkout', origin[0], workspace.clone)
    git('-C', workspace.clone, 'config', 'credential.helper', 'store')
    log = workspace.log_git()
    run = workspace.start(SINTER_REF=origin[1])
    assert run.returncode == 3, said(run)
    assert not [line for line in log.read_text(encoding='utf-8').splitlines() if ' fetch ' in f' {line} ']


def test_ssh_push_url_in_git_config_is_allowed(workspace, origin):
    git('clone', '-q', '--no-checkout', origin[0], workspace.clone)
    git('-C', workspace.clone, 'config', 'remote.origin.pushurl', 'ssh://git@example.invalid/sinter.git')
    run = workspace.start(SINTER_REF=origin[1])
    assert run.returncode == 0, said(run)
    assert 'Written: ' in run.stdout


def test_a_clone_of_another_origin_is_refused(workspace, origin):
    git('clone', '-q', '--no-checkout', origin[0], workspace.clone)
    run = workspace.start(SINTER_URL='https://example.invalid/other.git', SINTER_REF=origin[1])
    assert run.returncode == 3, said(run)
    assert "The clone's origin is not SINTER_URL" in run.stdout
    assert not (workspace.claude / 'sinter' / 'installed.json').exists()


def test_a_second_origin_url_ahead_of_sinter_url_is_refused(workspace, origin, tmp_path):
    # Ledger T3-M1 = SEC-N2: git fetches from the first origin URL; every one must be SINTER_URL.
    git('clone', '-q', '--no-checkout', origin[0], workspace.clone)
    git('-C', workspace.clone, 'config', 'remote.origin.url', (tmp_path / 'other.git').as_uri())
    git('-C', workspace.clone, 'config', '--add', 'remote.origin.url', origin[0])
    run = workspace.start(SINTER_REF=origin[1])
    assert run.returncode == 3, said(run)
    assert "The clone's origin is not SINTER_URL" in run.stdout
    assert not (workspace.claude / 'sinter' / 'installed.json').exists()


def test_a_hook_planted_in_the_clone_never_runs(workspace, origin, tmp_path):
    # Ledger SEC-N1: fetch and checkout run with hooks off; a clone's own hooks would run with the workspace's access.
    git('clone', '-q', '--no-checkout', origin[0], workspace.clone)
    mark = tmp_path / 'hook-ran'
    for name in ('post-checkout', 'reference-transaction'):
        hook = workspace.clone / '.git' / 'hooks' / name
        hook.write_bytes(f'#!/bin/sh\n: > "{mark.as_posix()}"\n'.encode('utf-8'))
        hook.chmod(0o755)
    run = workspace.start(SINTER_REF=origin[1])
    assert run.returncode == 0, said(run)
    assert not mark.exists()


def test_follow_with_a_fresh_clone_whose_fetch_fails_exits_4(workspace, tmp_path):
    # Ledger T3-M3: main is gone from origin, so the fetch fails and the new clone has nothing checked out.
    url = bare_origin(tmp_path / 'no-main.git')
    git('-C', tmp_path / 'no-main.git', 'symbolic-ref', 'HEAD', 'refs/heads/old')
    git('-C', tmp_path / 'no-main.git', 'update-ref', '-d', 'refs/heads/main')
    run = workspace.start(SINTER_URL=url, SINTER_FOLLOW='main')
    assert run.returncode == 4, said(run)
    assert 'The clone holds no checked-out Sinter to install.' in run.stdout
    assert not (workspace.claude / 'sinter' / 'installed.json').exists()


def test_a_relative_python3_on_path_is_never_run(workspace, origin, tmp_path):
    # Ledger T3-M3: `command -v` gives a relative PATH entry's python3 as `rel/python3`; the script takes
    # /usr/bin/python3 instead (absent on Windows: sh says so and exits 127).
    (workspace.bin / 'python3').unlink()
    (tmp_path / 'rel').mkdir()
    mark = tmp_path / 'relative-python3-ran'
    relative = tmp_path / 'rel' / 'python3'
    relative.write_bytes(f'#!/bin/sh\n: > "{mark.as_posix()}"\nexit 1\n'.encode('utf-8'))
    relative.chmod(0o755)
    run = workspace.start(before='rel:', cwd=tmp_path, SINTER_REF=origin[1])
    assert not mark.exists(), said(run)
    assert run.returncode == 0 or '/usr/bin/python3' in said(run), said(run)


def test_fetch_failure_with_a_clone_installs_what_is_there(workspace, origin, tmp_path):
    first = workspace.start(SINTER_FOLLOW='main')
    assert first.returncode == 0, said(first)
    gone = (tmp_path / 'gone.git').as_uri()
    git('-C', workspace.clone, 'remote', 'set-url', 'origin', gone)
    run = workspace.start(SINTER_URL=gone, SINTER_FOLLOW='main')
    assert run.returncode == 0, said(run)
    assert 'Could not fetch Sinter: installing the copy already here.' in run.stdout
    assert NOTHING in run.stdout


def test_pinned_fetch_failure_with_the_clone_at_another_commit_installs_nothing(workspace, origin, tmp_path):
    git('clone', '-q', '--single-branch', '--branch', 'old', '--no-tags', origin[0], workspace.clone)
    gone = (tmp_path / 'gone.git').as_uri()
    git('-C', workspace.clone, 'remote', 'set-url', 'origin', gone)
    run = workspace.start(SINTER_URL=gone, SINTER_REF=HEAD)
    assert run.returncode == 4, said(run)
    assert 'Could not fetch SINTER_REF and the clone is at another commit: nothing installed.' in run.stdout
    assert not (workspace.claude / 'sinter' / 'installed.json').exists()


def test_pinned_commit_here_already_is_checked_out_when_the_fetch_fails(workspace, origin, tmp_path):
    git('clone', '-q', origin[0], workspace.clone)
    git('-C', workspace.clone, 'checkout', '-q', '--detach', PARENT)
    gone = (tmp_path / 'gone.git').as_uri()
    git('-C', workspace.clone, 'remote', 'set-url', 'origin', gone)
    run = workspace.start(SINTER_URL=gone, SINTER_REF=HEAD)
    assert run.returncode == 0, said(run)
    assert git('-C', workspace.clone, 'rev-parse', 'HEAD') == HEAD
    assert 'Written: ' in run.stdout


def test_fresh_clone_whose_fetch_fails_exits_4(workspace, origin):
    run = workspace.start(SINTER_REF='a' * 40)  # no such commit in origin: the clone works, the fetch fails
    assert run.returncode == 4, said(run)
    assert (workspace.clone / '.git').is_dir()
    assert not (workspace.claude / 'sinter' / 'installed.json').exists()


def test_checkout_failure_exits_3(workspace, origin):
    git('clone', '-q', '--no-checkout', origin[0], workspace.clone)
    (workspace.clone / '.git' / 'index.lock').write_text('', encoding='utf-8')  # checkout cannot take the index
    run = workspace.start(SINTER_REF=origin[1])
    assert run.returncode == 3, said(run)
    assert 'Could not check out Sinter: nothing installed.' in run.stdout
    assert not (workspace.claude / 'sinter' / 'installed.json').exists()


def test_fetch_failure_without_a_clone_exits_4(workspace, origin, tmp_path):
    run = workspace.start(SINTER_URL=(tmp_path / 'gone.git').as_uri(), SINTER_REF=origin[1])
    assert run.returncode == 4, said(run)
    assert 'Could not clone Sinter, and there is no copy here to install.' in run.stdout
    assert not (workspace.claude / 'sinter' / 'installed.json').exists()


def test_untracked_shipped_file_makes_install_refuse(workspace, origin):
    git('clone', '-q', origin[0], workspace.clone)
    (workspace.clone / 'rules' / 'stray.md').write_text('# Stray\n', encoding='utf-8')
    run = workspace.start(SINTER_REF=origin[1])
    assert run.returncode == 1, said(run)
    assert 'Shipped files have uncommitted changes' in run.stdout and 'rules/stray.md' in run.stdout
    assert not (workspace.claude / 'sinter' / 'installed.json').exists()


def test_an_edited_installed_file_fails_with_the_adopt_line(workspace, origin):
    first = workspace.start(SINTER_REF=origin[1])
    assert first.returncode == 0, said(first)
    agent = workspace.claude / 'agents' / 'lean-worker.md'
    agent.write_text(agent.read_text(encoding='utf-8') + '\nEdited here.\n', encoding='utf-8')
    run = workspace.start(SINTER_REF=origin[1])
    assert run.returncode == 1, said(run)
    assert 'Edited on this machine, so nothing was written' in run.stdout
    assert 'adopt <id>' in run.stdout and '--discard <id>' in run.stdout


def old(name: str) -> str:
    """A variable's name before the rename (T12 shell fallback): only through old_names, never a literal."""
    return OLD_ENV_PREFIX + name


def test_old_url_variable_still_read(workspace, origin):
    mark = workspace.spy_on_git()
    run = workspace.start(SINTER_URL=None, SINTER_REF=origin[1], **{old('URL'): 'https://u:x@example.invalid/s.git'})
    assert run.returncode == 2, said(run)
    assert 'SINTER_URL holds a user name or token' in run.stdout
    assert not mark.exists()


@pytest.mark.parametrize('name, value, said_line', [('FOLLOW', 'master', 'SINTER_FOLLOW takes only main.'),
                                                    ('DIR', 'relative/old', 'SINTER_DIR must be an absolute path')])
def test_old_variables_still_read(workspace, origin, name, value, said_line):
    mark = workspace.spy_on_git()
    run = workspace.start(SINTER_REF=origin[1], **{old(name): value})
    assert run.returncode == 2, said(run)
    assert said_line in run.stdout and not mark.exists()


def test_old_ref_variable_still_read(workspace, origin):
    mark = workspace.spy_on_git()  # past the ref check: git is called and its clone fails (exit 4)
    run = workspace.start(SINTER_REF=None, **{old('REF'): origin[1]})
    assert run.returncode == 4, said(run)
    assert mark.exists()


def test_new_variable_wins_over_old(workspace, origin):
    mark = workspace.spy_on_git()
    run = workspace.start(SINTER_REF=origin[1], SINTER_DIR='relative/new', **{old('DIR'): str(workspace.home)})
    assert run.returncode == 2, said(run)
    assert 'SINTER_DIR must be an absolute path' in run.stdout and not mark.exists()
