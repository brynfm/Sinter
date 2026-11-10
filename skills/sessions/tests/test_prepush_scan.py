"""Tests for the pre-push secret scan (j68 T3, spec 2026-11-10): `mode autonomous` installs a git pre-push hook that
scans what is about to be pushed for common keys and the owner's private names; a failed scan refuses the push.
Fake secrets are built from parts at run time: no secret-shaped literal sits in this tracked file."""
import io
import subprocess
import sys

import pytest

import prepush_scan
import sessions_autonomous as auto
import sessions_files
import sessions_store as store
from helpers import cli, project

DASHES = '-' * 5
COMMIT = ['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m']
AWS = 'AKIA' + 'A' * 16
GITHUB = 'ghp_' + 'a' * 36


@pytest.fixture(autouse=True)
def plain_git(tmp_path, monkeypatch):
    """No machine or user git config reaches these repos (a global core.hooksPath would steer the install)."""
    empty = tmp_path / 'gitconfig'
    empty.write_text('', encoding='utf-8')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(empty))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')


def git(cwd, *args):
    return subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True)


def commit(folder, name, text):
    (folder / name).write_text(text, encoding='utf-8', newline='\n')
    assert git(folder, 'add', name).returncode == 0
    assert git(folder, *COMMIT, f'add {name}').returncode == 0


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """The set-up project as a git repo with one commit pushed to a bare remote `origin`, no hook yet."""
    folder = project(tmp_path)
    monkeypatch.chdir(folder)
    remote = tmp_path / 'remote.git'
    assert git(tmp_path, 'init', '-q', '--bare', '-b', 'main', str(remote)).returncode == 0
    assert git(folder, 'init', '-q', '-b', 'main').returncode == 0
    assert git(folder, 'remote', 'add', 'origin', remote.as_posix()).returncode == 0
    commit(folder, 'README.md', '# Acme\n')
    assert git(folder, 'push', '-q', 'origin', 'main').returncode == 0
    return tmp_path, folder


def remote_head(folder, branch='main'):
    return git(folder, 'ls-remote', 'origin', f'refs/heads/{branch}').stdout.split('\t')[0]


def setting(folder, key):
    with sessions_files._reading(folder) as conn:
        return store.get_setting(conn, key) if conn is not None else None


# -- scan ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize('secret', [
    AWS,
    'AKIA' + 'Z9' * 8,
    GITHUB,
    'github_pat_' + 'A1' * 11 + '_' + 'b' * 59,
    'sk-ant-' + 'api03-' + 'x' * 40,
    'xoxb-' + '1' * 12 + '-' + 'a' * 24,
    'xoxp-' + '2' * 12,
    f'{DASHES}BEGIN PRIVATE KEY{DASHES}',
    f'{DASHES}BEGIN RSA PRIVATE KEY{DASHES}',
    f'{DASHES}BEGIN EC PRIVATE KEY{DASHES}',
    f'{DASHES}BEGIN OPENSSH PRIVATE KEY{DASHES}',
])
def test_scan_finds_common_keys(secret):
    findings = prepush_scan.scan(f'line one\nkey = "{secret}"\n', [])
    assert len(findings) == 1 and findings[0].endswith(' at line 2')


def test_scan_passes_ordinary_code():
    text = '\n'.join([
        "token = os.environ['GITHUB_TOKEN']",
        'AWS keys start with AKIA; GitHub ones with ghp_ and github_pat_; Anthropic with sk-ant-; Slack xoxb-',
        f'{DASHES}BEGIN PUBLIC KEY{DASHES}',
        'AKIA' + 'a' * 16,
        'ghp_' + 'a' * 20,
        'def scan(text, names): return []',
    ])
    assert prepush_scan.scan(text, []) == []


def test_private_names_follow_the_pack_format(tmp_path):
    (tmp_path / 'private-names.local.txt').write_text(
        '# a comment line\nQuillon\n!Brask\n~zeph\nMoraine = a colleague  # what text says instead\n\n',
        encoding='utf-8')
    names = prepush_scan.read_names(tmp_path)
    assert names == ['Quillon', '!Brask', '~zeph', 'Moraine']
    hits = ['quillon here', 'QUILLON', 'Brask said', 'theZephyr', 'moraine']
    misses = ['Quillons', 'brask said', 'a comment line', 'colleague', 'what text says instead']
    assert [bool(prepush_scan.scan(text, names)) for text in hits] == [True] * len(hits)
    assert [prepush_scan.scan(text, names) for text in misses] == [[]] * len(misses)
    assert prepush_scan.scan('ok\nquillon\n', names) == ['private name at line 2']


def test_no_names_file_means_no_names(tmp_path):
    assert prepush_scan.read_names(tmp_path) == []
    assert prepush_scan.scan('anything at all\n', []) == []


# -- main, as git runs it --------------------------------------------------------------------------------------------


def run_main(monkeypatch, stdin, remote='origin'):
    monkeypatch.setattr(sys, 'stdin', io.StringIO(stdin))
    return prepush_scan.main(['prepush_scan.py', remote, 'url'])


def test_main_exit_codes(repo, monkeypatch, capsys):
    _, folder = repo
    base = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    commit(folder, 'keys.txt', f'aws = {AWS}\n')
    head = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    assert run_main(monkeypatch, f'refs/heads/main {head} refs/heads/main {base}\n') == 1
    assert 'keys.txt: AWS access key at line 1' in capsys.readouterr().err
    assert run_main(monkeypatch, f'refs/heads/main {base} refs/heads/main {base}\n') == 0
    assert run_main(monkeypatch, f'refs/heads/main {"0" * 40} refs/heads/main {base}\n') == 0
    assert run_main(monkeypatch, f'refs/heads/main {head} refs/heads/main {"1" * 40}\n') == 2
    assert run_main(monkeypatch, f'refs/heads/main {"1" * 40} refs/heads/other {"0" * 40}\n') == 2
    assert run_main(monkeypatch, 'not four fields\n') == 2


def test_main_outside_a_repo_is_2(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert run_main(monkeypatch, f'refs/heads/main {"1" * 40} refs/heads/main {"2" * 40}\n') == 2
    assert capsys.readouterr().err


# -- through git push ------------------------------------------------------------------------------------------------


def test_a_planted_key_is_refused_and_a_clean_push_passes(repo):
    _, folder = repo
    assert auto.install_hook(folder) == 'installed'
    before = remote_head(folder)
    commit(folder, 'keys.txt', f'aws = {AWS}\n')
    pushed = git(folder, 'push', 'origin', 'main')
    assert pushed.returncode != 0 and 'AWS access key' in pushed.stderr
    assert remote_head(folder) == before
    git(folder, 'reset', '-q', '--hard', 'HEAD~1')
    commit(folder, 'clean.txt', 'nothing to see\n')
    assert git(folder, 'push', 'origin', 'main').returncode == 0
    assert remote_head(folder) == git(folder, 'rev-parse', 'HEAD').stdout.strip()


def test_a_new_branch_is_scanned_and_a_delete_passes(repo):
    _, folder = repo
    auto.install_hook(folder)
    git(folder, 'checkout', '-q', '-b', 'feature')
    commit(folder, 'token.txt', f'gh = {GITHUB}\n')
    commit(folder, 'later.txt', 'clean\n')
    pushed = git(folder, 'push', 'origin', 'feature')
    assert pushed.returncode != 0 and 'token.txt: GitHub token at line 1' in pushed.stderr
    assert remote_head(folder, 'feature') == ''
    git(folder, 'checkout', '-q', 'main')
    git(folder, 'checkout', '-q', '-b', 'tidy')
    commit(folder, 'tidy.txt', 'fine\n')
    assert git(folder, 'push', 'origin', 'tidy').returncode == 0
    assert git(folder, 'push', 'origin', '--delete', 'tidy').returncode == 0
    assert remote_head(folder, 'tidy') == ''


def test_a_private_name_is_refused(repo):
    _, folder = repo
    auto.install_hook(folder)
    (folder / 'private-names.local.txt').write_text('Quillon\n', encoding='utf-8')
    commit(folder, 'notes.md', 'Ask QUILLON about it.\n')
    pushed = git(folder, 'push', 'origin', 'main')
    assert pushed.returncode != 0 and 'notes.md: private name at line 1' in pushed.stderr


def test_core_hooks_path_is_honoured(repo):
    _, folder = repo
    git(folder, 'config', 'core.hooksPath', '.githooks')
    assert auto.install_hook(folder) == 'installed'
    assert (folder / '.githooks' / 'pre-push').is_file() and not (folder / '.git' / 'hooks' / 'pre-push').exists()
    commit(folder, 'keys.txt', f'aws = {AWS}\n')
    assert git(folder, 'push', 'origin', 'main').returncode != 0


def test_a_moved_skill_fails_closed(repo):
    _, folder = repo
    auto.install_hook(folder, scanner=folder / 'gone' / 'prepush_scan.py')
    commit(folder, 'clean.txt', 'clean\n')
    before = remote_head(folder)
    assert git(folder, 'push', 'origin', 'main').returncode != 0
    assert remote_head(folder) == before


# -- the hook file and `mode` --------------------------------------------------------------------------------------


def test_install_writes_the_marked_hook(repo):
    _, folder = repo
    auto.install_hook(folder)
    hook = folder / '.git' / 'hooks' / 'pre-push'
    lines = hook.read_bytes().decode('utf-8').split('\n')
    assert lines[:2] == ['#!/bin/sh', '# cide prepush-scan']
    scanner = auto.SCANNER_PATH.as_posix()
    assert f'exec {"python" if sys.platform == "win32" else "python3"} "{scanner}" "$@"' in lines
    assert b'\r' not in hook.read_bytes() and auto.SCANNER_PATH.is_file()
    assert auto.hook_state(folder) == 'ours'


def test_mode_autonomous_installs_and_attended_removes(repo, capsys):
    root, folder = repo
    hook = folder / '.git' / 'hooks' / 'pre-push'
    assert cli(root, 'mode', 'autonomous') == 0
    assert capsys.readouterr().out == 'mode: autonomous\n'
    assert auto.hook_state(folder) == 'ours' and auto.mode_label(folder) == 'autonomous'
    hook.unlink()
    assert auto.mode_label(folder) == 'autonomous (no push scan)'
    assert cli(root, 'mode', 'autonomous') == 0
    assert cli(root, 'mode', 'attended') == 0
    assert capsys.readouterr().out.endswith('mode: attended\n')
    assert not hook.exists()


def test_a_foreign_hook_is_kept_and_the_chaining_shown(repo, capsys):
    root, folder = repo
    hook = folder / '.git' / 'hooks' / 'pre-push'
    foreign = b'#!/bin/sh\necho mine\n'
    hook.write_bytes(foreign)
    assert cli(root, 'mode', 'autonomous') == 0
    out = capsys.readouterr().out
    assert hook.read_bytes() == foreign and setting(folder, 'mode') == 'autonomous'
    assert f'"{auto.SCANNER_PATH.as_posix()}" "$@" || exit 1' in out
    assert out.endswith('mode: autonomous (no push scan)\n')
    assert auto.hook_state(folder) == 'foreign' and auto.mode_label(folder) == 'autonomous (no push scan)'
    assert cli(root, 'mode', 'attended') == 0
    assert hook.read_bytes() == foreign


def test_outside_git_mode_autonomous_is_refused_and_nothing_changes(tmp_path, monkeypatch, capsys):
    folder = project(tmp_path)
    monkeypatch.chdir(folder)
    assert cli(tmp_path, 'mode', 'autonomous') == 2
    assert 'git' in capsys.readouterr().out
    assert setting(folder, 'mode') is None and not (folder / 'CLAUDE.md').exists()


def test_the_section_says_the_scan_is_not_every_secret():
    text = ' '.join(auto.template_text().split())
    assert 'after the pre-push secret scan passes' in text
    assert 'A pattern scan catches common keys, not every secret.' in text
