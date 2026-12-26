"""Tests for the pre-push secret scan (j68 T3, spec 2026-11-10): `mode autonomous` installs a git pre-push hook that
scans what is about to be pushed for common keys and the owner's private names; a failed scan refuses the push.
Fake secrets are built from parts at run time: no secret-shaped literal sits in this tracked file."""
import io
import subprocess
import sys
from pathlib import Path

import pytest

import prepush_scan
import privacy_hooks
import sessions_claude_md as auto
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
    # utf-8 read: the hook writes its findings in UTF-8 whatever the parent shell's code page (j100a)
    return subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True, encoding='utf-8', errors='replace')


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
    f'{DASHES}BEGIN DSA PRIVATE KEY{DASHES}',
    f'{DASHES}BEGIN ENCRYPTED PRIVATE KEY{DASHES}',
    f'{DASHES}BEGIN PGP PRIVATE KEY BLOCK{DASHES}',
    'glpat-' + 'x1' * 10,  # F11: GitLab personal access token
    'gho_' + 'b' * 36,  # GitHub OAuth, user-to-server, server-to-server, refresh tokens
    'ghu_' + 'c' * 36,
    'ghs_' + 'd' * 36,
    'ghr_' + 'e' * 76,
    'AIza' + 'Sy' + 'f' * 33,  # Google API key: 39 characters
    'sk_live_' + 'g4' * 12,  # Stripe secret and restricted live keys
    'rk_live_' + 'h5' * 12,
    'sk-proj-' + 'i' * 40,  # OpenAI project key
    'npm_' + 'j' * 36,
    'pypi-' + 'AgEIcHlwaS5vcmc' + 'k' * 60,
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
        'GitLab: glpat-' + 'a' * 10, 'gho_' + 'a' * 20, 'ghs_status', 'AIza' + 'b' * 10,  # F11 near misses
        'sk_test_' + 'c' * 24, 'sk_live_' + 'd' * 8, 'sk-proj-short', 'npm_config_registry',
        'npm_' + 'e' * 20, 'pypi-upload', 'pypi-' + 'f' * 60,
    ])
    assert prepush_scan.scan(text, []) == []


def test_normalise_url_forms():
    """j205: one form per remote, so the shared repo's URL compares equal however it is spelled."""
    forms = ['https://GitHub.com/A/B.git/', 'git@github.com:a/b', 'ssh://git@github.com/a/b.git',
             'https://u:t@github.com/a/b']
    assert [prepush_scan.normalise_url(form) for form in forms] == ['github.com/a/b'] * 4
    assert prepush_scan.normalise_url('C:/temp/shared.git') == 'c:/temp/shared'  # a drive letter is no scp host
    assert prepush_scan.SHARED_URL_KEY == 'sinter.sharedUrl'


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


def run_main(monkeypatch, stdin, remote='origin', url='url'):
    monkeypatch.setattr(sys, 'stdin', io.StringIO(stdin))
    return prepush_scan.main(['prepush_scan.py', remote, url])


def test_main_exit_codes(repo, monkeypatch, capsys):
    _, folder = repo
    base = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    commit(folder, 'keys.txt', f'aws = {AWS}\n')
    head = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    assert run_main(monkeypatch, f'refs/heads/main {head} refs/heads/main {base}\n') == 1
    assert 'keys.txt: AWS access key at line 1' in capsys.readouterr().err
    assert run_main(monkeypatch, f'refs/heads/main {base} refs/heads/main {base}\n') == 0
    assert run_main(monkeypatch, f'refs/heads/main {"0" * 40} refs/heads/main {base}\n') == 0
    capsys.readouterr()  # the server's old value is unknown here: everything it may lack is scanned
    assert run_main(monkeypatch, f'refs/heads/main {head} refs/heads/main {"1" * 40}\n') == 1
    assert 'keys.txt: AWS access key at line 1' in capsys.readouterr().err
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


def named_commit(folder):
    """A pending commit whose file holds a listed name and a key; returns (base, head)."""
    (folder / 'private-names.local.txt').write_text('Quillon\n', encoding='utf-8')
    base = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    commit(folder, 'notes.md', 'Ask QUILLON about it.\n')
    return base, git(folder, 'rev-parse', 'HEAD').stdout.strip()


def test_prepush_names_only_to_shared(repo, monkeypatch, capsys):
    """j205 D7: a private repo may hold names; the shared one may not. Names count only when the push URL is sinter.sharedUrl."""
    _, folder = repo
    base, head = named_commit(folder)
    entry = f'refs/heads/main {head} refs/heads/main {base}\n'
    git(folder, 'config', '--local', 'sinter.sharedUrl', 'https://github.com/org/shared-repo.git')
    assert run_main(monkeypatch, entry, url='git@github.com:Org/other-repo.git') == 0  # the private repo
    assert run_main(monkeypatch, entry, url='https://token@GitHub.com/org/shared-repo/') == 1  # same repo, other spelling
    assert 'notes.md: private name at line 1' in capsys.readouterr().err
    assert run_main(monkeypatch, entry, url='git@github.com:org/shared-repo.git') == 1


def test_prepush_names_scanned_when_no_shared_url(repo, monkeypatch, capsys):
    """Key unset: as before, names count on every push."""
    _, folder = repo
    base, head = named_commit(folder)
    assert git(folder, 'config', '--local', '--get', 'sinter.sharedUrl').returncode == 1
    assert run_main(monkeypatch, f'refs/heads/main {head} refs/heads/main {base}\n', url='https://x.test/any') == 1
    assert 'notes.md: private name at line 1' in capsys.readouterr().err


def test_prepush_says_how_many_names_it_looks_for(repo, monkeypatch, capsys):
    """No list where the scan looks: the push passed like one checked for every name."""
    _, folder = repo
    base = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    commit(folder, 'notes.md', 'clean\n')
    head = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    entry = f'refs/heads/main {head} refs/heads/main {base}\n'
    assert run_main(monkeypatch, entry, url='https://x.test/any') == 0
    assert 'pre-push scan: No private names list: names are not checked.\n' in capsys.readouterr().err
    (folder / 'private-names.local.txt').write_text('# emptied\n', encoding='utf-8')
    assert run_main(monkeypatch, entry, url='https://x.test/any') == 0
    assert 'pre-push scan: WARNING: private names: 0 loaded' in capsys.readouterr().err
    (folder / 'private-names.local.txt').write_text('zorblat\n~quimby = a stand-in\n', encoding='utf-8')
    assert run_main(monkeypatch, entry, url='https://x.test/any') == 0
    said = capsys.readouterr().err
    assert 'pre-push scan: Private names: 2 loaded from 1 list' in said and 'zorblat' not in said


def test_prepush_unreadable_names_list_refuses_naming_it(repo, monkeypatch, capsys):
    """Review M6 (T3, P15): a compat list present but unreadable (a folder at the path) refuses a counted push (2)."""
    _, folder = repo
    base = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    commit(folder, 'notes.md', 'clean\n')
    head = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    (folder / 'private-names.local.txt').mkdir()
    assert run_main(monkeypatch, f'refs/heads/main {head} refs/heads/main {base}\n', url='https://x.test/any') == 2
    assert str(folder / 'private-names.local.txt') in capsys.readouterr().err


def test_prepush_names_scanned_when_shared_url_is_blank(repo, monkeypatch, capsys):
    """A blank or whitespace-only value is no URL: treated as unset, names count on every push (fail closed)."""
    _, folder = repo
    base, head = named_commit(folder)
    git(folder, 'config', '--local', 'sinter.sharedUrl', '')
    git(folder, 'config', '--local', '--add', 'sinter.sharedUrl', '   ')
    entry = f'refs/heads/main {head} refs/heads/main {base}\n'
    assert run_main(monkeypatch, entry, url='https://x.test/any') == 1
    assert 'notes.md: private name at line 1' in capsys.readouterr().err
    git(folder, 'config', '--local', '--add', 'sinter.sharedUrl', 'https://github.com/org/shared-repo.git')
    assert run_main(monkeypatch, entry, url='https://x.test/any') == 0  # a real value alongside blanks still narrows


def test_prepush_keys_always(repo, monkeypatch, capsys):
    """A key is refused on any push, the shared URL or not; with the shared URL set a name alone passes elsewhere."""
    _, folder = repo
    base = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    commit(folder, 'keys.txt', f'aws = {AWS}\n')
    head = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    git(folder, 'config', '--local', 'sinter.sharedUrl', 'https://github.com/org/shared-repo.git')
    entry = f'refs/heads/main {head} refs/heads/main {base}\n'
    assert run_main(monkeypatch, entry, url='https://github.com/org/other.git') == 1
    assert 'keys.txt: AWS access key at line 1' in capsys.readouterr().err
    assert run_main(monkeypatch, entry, url='https://github.com/org/shared-repo.git') == 1


def test_core_hooks_path_is_honoured(repo):
    _, folder = repo
    git(folder, 'config', 'core.hooksPath', '.githooks')
    assert auto.install_hook(folder) == 'installed'
    assert (folder / '.githooks' / 'pre-push').is_file() and not (folder / '.git' / 'hooks' / 'pre-push').exists()
    commit(folder, 'keys.txt', f'aws = {AWS}\n')
    assert git(folder, 'push', 'origin', 'main').returncode != 0


def test_a_moved_skill_fails_closed(repo, tmp_path):
    _, folder = repo
    moved = tmp_path / 'moved' / 'privacy_hooks.py'
    moved.parent.mkdir()
    moved.write_bytes(auto.SCANNER_PATH.read_bytes())
    auto.install_hook(folder, scanner=moved)
    moved.unlink()  # j277: the shim refuses with the fix (an install refuses a missing script outright)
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
    assert lines[:2] == ['#!/bin/sh', '# sinter privacy-hook']  # j277 T6: the privacy hooks' shim
    assert f"py='{Path(sys.executable).as_posix()}'" in lines and f"hooks='{auto.SCANNER_PATH.as_posix()}'" in lines
    assert 'exec "$py" "$hooks" pre-push "$@"' in lines
    assert b'\r' not in hook.read_bytes() and auto.SCANNER_PATH.is_file()
    assert auto.hook_state(folder) == 'ours'


def test_mode_autonomous_installs_and_attended_removes(repo, capsys):
    root, folder = repo
    hook = folder / '.git' / 'hooks' / 'pre-push'
    assert cli(root, 'mode', 'autonomous') == 0
    assert capsys.readouterr().out == 'mode: autonomous\nstart 08:00, no share: the week is not gated\n'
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
    assert auto.chain_line(folder) in out and (folder / '.git' / 'sinter-hooks' / 'pre-push').is_file()
    assert out.endswith('mode: autonomous (no push scan)\nstart 08:00, no share: the week is not gated\n')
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


# -- fix round 1 (review of T3) --------------------------------------------------------------------------------------


def push_fails_with(folder, branch, text):
    pushed = git(folder, 'push', 'origin', branch)
    assert pushed.returncode != 0 and text in pushed.stderr, pushed.stderr
    return pushed


def test_a_key_added_then_removed_in_one_push_is_refused(repo):
    _, folder = repo
    auto.install_hook(folder)
    before = remote_head(folder)
    commit(folder, 'keys.txt', f'aws = {AWS}\n')
    assert git(folder, 'rm', '-q', 'keys.txt').returncode == 0
    assert git(folder, *COMMIT, 'remove keys').returncode == 0
    push_fails_with(folder, 'main', 'keys.txt: AWS access key at line 1')
    assert remote_head(folder) == before


def test_a_key_only_in_a_merge_resolution_is_refused(repo):
    _, folder = repo
    auto.install_hook(folder)
    git(folder, 'checkout', '-q', '-b', 'side')
    commit(folder, 'conf.txt', 'side\n')
    git(folder, 'checkout', '-q', 'main')
    commit(folder, 'conf.txt', 'main\n')
    merged = git(folder, '-c', 'user.name=t', '-c', 'user.email=t@t', 'merge', '-q', 'side')
    assert 'CONFLICT' in merged.stdout + merged.stderr
    git(folder, 'config', 'log.diffMerges', 'off')  # the user's own setting for `git log` hides nothing here
    commit(folder, 'conf.txt', f'merged {AWS}\n')
    assert len(git(folder, 'rev-list', '--parents', '-n', '1', 'HEAD').stdout.split()) == 3  # HEAD is the merge
    push_fails_with(folder, 'main', 'conf.txt: AWS access key at line 1')


@pytest.mark.parametrize('hider', ['diff.external', 'GIT_EXTERNAL_DIFF', 'textconv'])
def test_an_external_diff_or_textconv_cannot_hide_a_key(repo, monkeypatch, hider):
    _, folder = repo
    auto.install_hook(folder)
    if hider == 'diff.external':
        git(folder, 'config', 'diff.external', 'true')
    elif hider == 'GIT_EXTERNAL_DIFF':
        monkeypatch.setenv('GIT_EXTERNAL_DIFF', 'true')
    else:
        (folder / '.git' / 'info').mkdir(exist_ok=True)
        (folder / '.git' / 'info' / 'attributes').write_text('*.txt diff=hide\n', encoding='utf-8')
        git(folder, 'config', 'diff.hide.textconv', 'true')
    commit(folder, 'keys.txt', f'aws = {AWS}\n')
    push_fails_with(folder, 'main', 'keys.txt: AWS access key at line 1')


def test_an_ignored_submodules_path_is_read(repo, monkeypatch, capsys):
    _, folder = repo
    (folder / 'private-names.local.txt').write_text('Quillon\n', encoding='utf-8')
    git(folder, 'config', 'diff.ignoreSubmodules', 'all')
    base = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    git(folder, 'update-index', '--add', '--cacheinfo', f'160000,{"1" * 40},quillon-parts')
    assert git(folder, *COMMIT, 'add a submodule').returncode == 0
    head = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    assert run_main(monkeypatch, f'refs/heads/main {head} refs/heads/main {base}\n') == 1
    assert '***-parts (file name): private name' in capsys.readouterr().err


def test_log_show_root_off_cannot_hide_a_key_in_a_root_commit(repo):
    _, folder = repo
    auto.install_hook(folder)
    git(folder, 'config', 'log.showRoot', 'false')
    git(folder, 'checkout', '-q', '--orphan', 'rooted')
    git(folder, 'rm', '-rq', '--cached', '.')
    commit(folder, 'keys.txt', f'aws = {AWS}\n')
    push_fails_with(folder, 'rooted', 'keys.txt: AWS access key at line 1')


def test_a_replace_ref_cannot_hide_a_key_commit(repo):
    _, folder = repo
    auto.install_hook(folder)
    commit(folder, 'keys.txt', f'aws = {AWS}\n')
    keyed = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    parent = git(folder, 'rev-parse', 'HEAD~1').stdout.strip()
    clean_tree = git(folder, 'rev-parse', 'HEAD~1^{tree}').stdout.strip()
    stand_in = git(folder, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit-tree', clean_tree, '-p', parent,
                   '-m', 'stand-in').stdout.strip()
    assert git(folder, 'replace', keyed, stand_in).returncode == 0
    push_fails_with(folder, 'main', 'keys.txt: AWS access key at line 1')


def test_an_annotated_tag_message_is_scanned(repo):
    _, folder = repo
    auto.install_hook(folder)
    assert git(folder, '-c', 'user.name=t', '-c', 'user.email=t@t', 'tag', '-a', 'v1', '-m',
               f'release\n\nkey {AWS}').returncode == 0
    push_fails_with(folder, 'v1', 'AWS access key')
    assert git(folder, 'ls-remote', 'origin', 'refs/tags/v1').stdout == ''


@pytest.mark.parametrize('kind', ['blob', 'tree'])
def test_a_tag_on_a_blob_or_tree_is_scanned(repo, kind):
    _, folder = repo
    auto.install_hook(folder)
    (folder / 'keys.txt').write_text(f'one\naws = {AWS}\n', encoding='utf-8', newline='\n')
    if kind == 'blob':
        sha = git(folder, 'hash-object', '-w', 'keys.txt').stdout.strip()
    else:
        git(folder, 'add', 'keys.txt')
        sha = git(folder, 'write-tree').stdout.strip()
    assert git(folder, 'tag', 'loose', sha).returncode == 0
    push_fails_with(folder, 'loose', 'AWS access key at line 2')
    assert git(folder, 'ls-remote', 'origin', 'refs/tags/loose').stdout == ''


@pytest.mark.parametrize('bom, encoding', [(b'\xff\xfe', 'utf-16-le'), (b'\xfe\xff', 'utf-16-be'),
                                           (b'\xff\xfe\x00\x00', 'utf-32-le'), (b'', 'utf-32-be')])  # final-b M2
def test_utf16_text_is_decoded(repo, bom, encoding):
    _, folder = repo
    auto.install_hook(folder)
    (folder / 'wide.txt').write_bytes(bom + f'one\naws = {AWS}\nthree\n'.encode(encoding))
    git(folder, 'add', 'wide.txt')
    git(folder, *COMMIT, 'wide')
    push_fails_with(folder, 'main', 'wide.txt: AWS access key at line 2')


def test_private_names_reach_a_push_from_a_linked_worktree(repo):
    root, folder = repo
    auto.install_hook(folder)
    (folder / 'private-names.local.txt').write_text('Quillon\n', encoding='utf-8')
    linked = root / 'linked'
    assert git(folder, 'worktree', 'add', '-q', '-b', 'side', str(linked)).returncode == 0
    commit(linked, 'notes.md', 'Ask QUILLON about it.\n')
    push_fails_with(linked, 'side', 'notes.md: private name at line 1')


def test_a_scanner_path_with_shell_characters_runs(repo, tmp_path):
    _, folder = repo
    odd = tmp_path / "it's $HOME `x`"
    odd.mkdir()
    scanner = odd / auto.SCANNER_PATH.name
    skill = auto.SCANNER_PATH.parent
    for module in [*skill.glob('privacy_*.py'), *skill.glob('outside_hook_*.py'), skill / 'prepush_scan.py',
                   skill / 'role_fence.py', skill / 'role_identity.py', skill / 'role_console.py',
                   skill / 'pid_namespace.py', skill / 'push_range.py', skill / 'git_start.py']:
        (odd / module.name).write_bytes(module.read_bytes())  # j277: the hooks script and its imports
    auto.install_hook(folder, scanner=scanner)
    assert "'\\''" in (folder / '.git' / 'hooks' / 'pre-push').read_text(encoding='utf-8')
    commit(folder, 'keys.txt', f'aws = {AWS}\n')
    push_fails_with(folder, 'main', 'keys.txt: AWS access key at line 1')


def test_attended_says_when_git_cannot_find_the_hooks_folder(repo, monkeypatch, capsys):
    root, folder = repo
    assert cli(root, 'mode', 'autonomous') == 0
    hook = folder / '.git' / 'hooks' / 'pre-push'
    capsys.readouterr()
    monkeypatch.setattr(auto, 'hooks_dir', lambda project: None)
    assert cli(root, 'mode', 'attended') == 0
    out = capsys.readouterr().out
    assert 'pre-push' in out and out.endswith('mode: attended\n') and hook.exists()


@pytest.mark.parametrize('failure', ['git fails', 'git missing'])
def test_mode_label_reads_a_git_failure_as_no_push_scan(repo, monkeypatch, failure):
    root, folder = repo
    assert cli(root, 'mode', 'autonomous') == 0
    assert auto.mode_label(folder) == 'autonomous'
    if failure == 'git fails':
        monkeypatch.setenv('GIT_DIR', str(folder / 'no-such-git-dir'))
    else:
        monkeypatch.setenv('PATH', str(folder / 'no-bin'))
    assert auto.mode_label(folder) == 'autonomous (no push scan)'


def test_the_printed_chain_keeps_the_foreign_hooks_stdin(repo, tmp_path, capsys):
    """Final review I4: git-lfs's pre-push reads the ref lines on stdin after our scan; the printed chain replays
    them. The chain is pasted right after the shebang, as printed; the hook then echoes its stdin to a file."""
    root, folder = repo
    hook = folder / '.git' / 'hooks' / 'pre-push'
    received = tmp_path / 'received.txt'
    hook.write_bytes(b'#!/bin/sh\necho mine\n')
    assert cli(root, 'mode', 'autonomous') == 0
    out = capsys.readouterr().out.split('\n')
    start = next(index for index, line in enumerate(out) if 'right after its shebang line' in line) + 1
    end = next(index for index, line in enumerate(out) if line.startswith('mode: '))
    chain = '\n'.join(out[start:end])
    hook.write_bytes(f'#!/bin/sh\n{chain}\ncat > {privacy_hooks.sh_quoted(received.as_posix())}\n'.encode('utf-8'))
    hook.chmod(0o755)  # j101: git on Linux ignores a hook without its execute bit (Windows has none)
    commit(folder, 'clean.txt', 'clean\n')
    head = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    assert git(folder, 'push', 'origin', 'main').returncode == 0
    assert f'refs/heads/main {head} refs/heads/main ' in received.read_text(encoding='utf-8')
    commit(folder, 'keys.txt', f'aws = {AWS}\n')
    push_fails_with(folder, 'main', 'keys.txt: AWS access key at line 1')


def test_the_section_says_no_scan_means_push_only_on_the_users_word():
    """N5: a foreign hook means no scan; the section must not read as cleared to push then."""
    text = ' '.join(auto.template_text().split())
    assert 'No scan installed (`mode` shows `no push scan`): push only on the user\'s word.' in text


def test_a_private_name_or_key_only_in_a_commit_message_is_refused(repo, monkeypatch, capsys):
    """F4: the message is pushed too, and only a history rewrite removes it."""
    _, folder = repo
    (folder / 'private-names.local.txt').write_text('Quillon\n', encoding='utf-8')
    base = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    (folder / 'plain.txt').write_text('clean\n', encoding='utf-8')
    assert git(folder, 'add', 'plain.txt').returncode == 0
    assert git(folder, *COMMIT, f'Ask Quillon\n\nkey {AWS}').returncode == 0
    head = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    assert run_main(monkeypatch, f'refs/heads/main {head} refs/heads/main {base}\n') == 1
    said = capsys.readouterr().err
    assert f'{head[:8]} (commit message): private name at line 1' in said
    assert f'{head[:8]} (commit message): AWS access key at line 3' in said


@pytest.mark.parametrize('how', ['new empty file', 'rename'])
def test_a_private_name_only_in_a_file_name_is_refused(repo, monkeypatch, capsys, how):
    """F4: a path such as `clients/<name>/x` is pushed with no added line naming it."""
    _, folder = repo
    (folder / 'private-names.local.txt').write_text('Quillon\n', encoding='utf-8')
    if how == 'rename':
        commit(folder, 'notes.txt', 'some notes\n')
        assert git(folder, 'push', '-q', 'origin', 'main').returncode == 0
        assert git(folder, 'mv', 'notes.txt', 'quillon-notes.txt').returncode == 0
    else:
        (folder / 'clients' / 'Quillon').mkdir(parents=True)
        (folder / 'clients' / 'Quillon' / 'x.txt').write_text('', encoding='utf-8')
        assert git(folder, 'add', 'clients').returncode == 0
    base = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    assert git(folder, *COMMIT, 'move a file').returncode == 0
    head = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    assert run_main(monkeypatch, f'refs/heads/main {head} refs/heads/main {base}\n') == 1
    path = '***-notes.txt' if how == 'rename' else 'clients/***/x.txt'  # j277 T5 review M4: the label is masked
    said = capsys.readouterr().err
    assert f'{path} (file name): private name at line 1' in said and 'quillon' not in said.lower()


def test_an_edited_file_name_is_not_scanned(repo, monkeypatch):
    """Review M2: its name is already on the remote; only its added lines are new."""
    _, folder = repo
    commit(folder, 'quillon.txt', 'x\n')
    assert git(folder, 'push', '-q', 'origin', 'main').returncode == 0
    (folder / 'private-names.local.txt').write_text('Quillon\n', encoding='utf-8')
    base = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    (folder / 'quillon.txt').write_text('x\ny\n', encoding='utf-8', newline='\n')
    assert git(folder, 'add', 'quillon.txt').returncode == 0
    assert git(folder, *COMMIT, 'edit').returncode == 0
    head = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    assert run_main(monkeypatch, f'refs/heads/main {head} refs/heads/main {base}\n') == 0


def test_a_deleted_file_name_is_not_scanned(repo, monkeypatch):
    """Its name is already on the remote: removing it must not be refused."""
    _, folder = repo
    commit(folder, 'quillon.txt', 'x\n')
    assert git(folder, 'push', '-q', 'origin', 'main').returncode == 0
    (folder / 'private-names.local.txt').write_text('Quillon\n', encoding='utf-8')
    base = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    assert git(folder, 'rm', '-q', 'quillon.txt').returncode == 0
    assert git(folder, *COMMIT, 'tidy').returncode == 0
    head = git(folder, 'rev-parse', 'HEAD').stdout.strip()
    assert run_main(monkeypatch, f'refs/heads/main {head} refs/heads/main {base}\n') == 0


def test_a_non_ascii_path_is_named_as_written(repo, monkeypatch):
    """T3-M2: the session needs the path to remove the key; git's default quotes it in octal. A cp1252 parent
    (j100 review M2) still gets UTF-8 from the hook, whatever shell runs the tests."""
    monkeypatch.setenv('PYTHONIOENCODING', 'cp1252')
    monkeypatch.setenv('PYTHONUTF8', '0')
    _, folder = repo
    auto.install_hook(folder)
    commit(folder, 'café.txt', f'aws = {AWS}\n')
    push_fails_with(folder, 'main', 'café.txt: AWS access key at line 1')


def test_prepush_reads_old_shared_url_when_new_absent(repo, monkeypatch, capsys):
    """An earlier product name's key still narrows the names to the shared push, until the new key is set (neutral keys)."""
    monkeypatch.setattr(prepush_scan, 'SHARED_URL_KEY', 'newname.sharedUrl')
    monkeypatch.setattr(prepush_scan, 'OLD_SHARED_URL_KEY', 'oldname.sharedUrl')
    _, folder = repo
    base, head = named_commit(folder)
    entry = f'refs/heads/main {head} refs/heads/main {base}\n'
    git(folder, 'config', '--local', 'oldname.sharedUrl', 'https://github.com/org/shared-repo.git')
    assert run_main(monkeypatch, entry, url='git@github.com:Org/other-repo.git') == 0  # private repo: names do not count
    assert run_main(monkeypatch, entry, url='https://github.com/org/shared-repo.git') == 1
    assert 'notes.md: private name at line 1' in capsys.readouterr().err
    git(folder, 'config', '--local', 'newname.sharedUrl', 'https://github.com/org/new-repo.git')  # the new key wins
    assert run_main(monkeypatch, entry, url='https://github.com/org/shared-repo.git') == 0
    assert run_main(monkeypatch, entry, url='https://github.com/org/new-repo.git') == 1


def test_prepush_old_key_alone_with_blank_value_counts_names_on_every_push(repo, monkeypatch):
    monkeypatch.setattr(prepush_scan, 'SHARED_URL_KEY', 'newname.sharedUrl')
    monkeypatch.setattr(prepush_scan, 'OLD_SHARED_URL_KEY', 'oldname.sharedUrl')
    _, folder = repo
    base, head = named_commit(folder)
    git(folder, 'config', '--local', 'oldname.sharedUrl', '  ')
    assert run_main(monkeypatch, f'refs/heads/main {head} refs/heads/main {base}\n', url='https://x.test/any') == 1


def test_prepush_a_blank_new_key_counts_names_on_every_push_never_the_old_key(repo, monkeypatch):
    """A blank value under the new key is misconfigured: fail closed there, never fall through to the old key
    (neutral keys)."""
    monkeypatch.setattr(prepush_scan, 'SHARED_URL_KEY', 'newname.sharedUrl')
    monkeypatch.setattr(prepush_scan, 'OLD_SHARED_URL_KEY', 'oldname.sharedUrl')
    _, folder = repo
    base, head = named_commit(folder)
    git(folder, 'config', '--local', 'oldname.sharedUrl', 'https://github.com/org/shared-repo.git')
    git(folder, 'config', '--local', 'newname.sharedUrl', '  ')
    entry = f'refs/heads/main {head} refs/heads/main {base}\n'
    assert run_main(monkeypatch, entry, url='git@github.com:Org/other-repo.git') == 1
