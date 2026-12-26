"""j277 T5: the privacy git hook bodies (privacy_hooks, privacy_commits; spec D6, D10, D11, Checks rows 1-7; plan
P15, PF5). Fake names only: Quillon (user list), Moraine (project list); keys built at run time; git only in repos
under the temp folder. Exit 0 clean, 1 findings, 2 failure (fail closed)."""
import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

import prepush_scan
import privacy_commits
import privacy_config
import privacy_hooks
import privacy_scan
import sessions_claude_md as auto
from outside_hook_privacy import CONFIG, read_config

pytestmark = pytest.mark.usefixtures('privacy_git')

KEY = 'AKIA' + 'Q' * 16
ZERO = '0' * 40
LISTED = ('quillon', 'moraine')
REAL = {'name': 'Quillon Smith', 'email': 'quillon@home.example'}


def git(cwd, *args, env=None):
    done = subprocess.run(['git', *args], cwd=cwd, capture_output=True, env=env)
    assert done.returncode == 0, done.stderr.decode(errors='replace')
    return done.stdout.decode('utf-8', 'replace').strip()


def write(folder, name, text):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))


def stage(folder, name, text, force=False):
    write(folder, name, text)
    git(folder, 'add', *(['-f'] if force else []), '--', name)


def head(folder):
    return git(folder, 'rev-parse', 'HEAD')


def commit(folder, name, text, message=None, **identity):
    stage(folder, name, text)
    git(folder, 'commit', '-q', '-m', message or f'add {name}', env={**os.environ, **identity} if identity else None)
    return head(folder)


def lists_folder(tmp_path):
    return tmp_path / '.claude' / 'sinter'


def user_list(tmp_path):
    return lists_folder(tmp_path) / privacy_scan.USER_LIST


def project_list(tmp_path, folder):
    return lists_folder(tmp_path) / privacy_scan.PROJECT_LISTS / f"{read_config(folder)['id']}.txt"


def privacy_on(folder, tmp_path, mode=True):
    """privacy.json (mode as given), local identity = its identity, both lists under the temp Claude config."""
    config = privacy_config.new_config('Lantern Works')
    config['mode'] = mode
    privacy_config.write_config(folder, config)
    privacy_config.set_identity(folder)
    user_list(tmp_path).parent.mkdir(parents=True, exist_ok=True)
    user_list(tmp_path).write_bytes(b'Quillon\n')
    project_list(tmp_path, folder).parent.mkdir(parents=True, exist_ok=True)
    project_list(tmp_path, folder).write_bytes(b'Moraine\n')


def change_config(folder, **changes):
    config = read_config(folder)
    config.update(changes)
    privacy_config.write_config(folder, config)


def new_repo(tmp_path, name):
    folder = tmp_path / name
    folder.mkdir()
    git(folder, 'init', '-q', '-b', 'main')
    remote = tmp_path / f'{name}-remote.git'
    git(tmp_path, 'init', '-q', '--bare', '-b', 'main', str(remote))
    git(folder, 'remote', 'add', 'origin', remote.as_posix())
    return folder


@pytest.fixture
def repo(tmp_path):
    """Privacy on, lists present, one clean commit pushed to `origin` (no hook installed: raw pushes pass)."""
    folder = new_repo(tmp_path, 'repo')
    privacy_on(folder, tmp_path)
    commit(folder, 'README.md', '# Project\n', 'start')
    git(folder, 'push', '-q', 'origin', 'main')
    return folder


def url(folder):
    return git(folder, 'remote', 'get-url', 'origin')


def remote_head(folder, branch='main'):
    return git(folder, 'ls-remote', 'origin', f'refs/heads/{branch}').split('\t')[0] or ZERO


def push(folder, branch='main', remote_sha=None):
    line = f'refs/heads/{branch} {head(folder)} refs/heads/{branch} {remote_sha or remote_head(folder, branch)}'
    return privacy_hooks.pre_push(folder, 'origin', url(folder), [line])


def message_file(tmp_path, text):
    path = tmp_path / 'COMMIT_EDITMSG'
    path.write_bytes(text.encode('utf-8'))
    return path


def told(capsys):
    """stderr less a push's line of loaded names; no list entry, key or identity value anywhere in the output (D20)."""
    out, err = capsys.readouterr()
    shown = (out + err).lower()
    assert not [word for word in (*LISTED, KEY.lower()) if word in shown], 'a listed name or key was printed'
    return ''.join(line for line in err.splitlines(True) if 'private names' not in line.lower())


def test_a_push_in_privacy_mode_says_how_many_names_it_looks_for(repo, capsys):
    git(repo, 'tag', '-a', 'v1', '-m', 'Release one')
    line = f'refs/tags/v1 {git(repo, "rev-parse", "v1")} refs/tags/v1 {ZERO}'
    privacy_hooks.pre_push(repo, 'origin', url(repo), [line])
    assert 'privacy pre-push: Private names: ' in capsys.readouterr().err


# -- pre-commit ------------------------------------------------------------------------------------------------------

def test_pre_commit_refuses_staged_name(repo, capsys):
    stage(repo, 'notes.md', 'first\nAsk Quillon about it.\n')
    stage(repo, 'keys.txt', f'aws = {KEY}\n')
    assert privacy_hooks.pre_commit(repo) == 1
    err = told(capsys)
    assert 'notes.md:2: private name U1' in err and 'keys.txt:1: AWS access key' in err


def test_pre_commit_refuses_added_path_name(repo, capsys):
    stage(repo, 'moraine-notes.md', 'clean\n')
    assert privacy_hooks.pre_commit(repo) == 1
    assert '***-notes.md: private name P1' in told(capsys)


def test_pre_commit_refuses_secret_file_name(repo, capsys):
    stage(repo, 'keys/id_rsa', 'clean\n')
    assert privacy_hooks.pre_commit(repo) == 1
    assert 'keys/id_rsa: secret file' in told(capsys)


@pytest.mark.parametrize('path', ['temp/notes.txt', 'docs/temp/run.log', 'config.local.json', '.env', 'app/.env.prod'])
def test_pre_commit_refuses_force_added_temp_file(repo, capsys, path):
    stage(repo, path, 'clean\n', force=True)
    assert privacy_hooks.pre_commit(repo) == 1
    assert f'{path}: machine-only path' in told(capsys)


def test_pre_commit_refuses_staged_marked_path(repo, capsys):
    change_config(repo, private=[{'path': '/reports/', 'level': 'personal'}])
    stage(repo, 'reports/q3.txt', 'clean\n')
    assert privacy_hooks.pre_commit(repo) == 1
    assert 'reports/q3.txt: marked private path' in told(capsys)


def test_pre_commit_refuses_identity_differs(repo, capsys, monkeypatch):
    stage(repo, 'clean.md', 'fine\n')
    monkeypatch.setenv('GIT_AUTHOR_NAME', 'Someone Else')
    assert privacy_hooks.pre_commit(repo) == 1
    err = told(capsys)
    assert 'commit author' in err and 'Someone' not in err


def test_pre_commit_passes_allowed_fixture(repo, capsys):
    change_config(repo, allow={'emails': [], 'binaries': [], 'paths': ['tests/fixtures/']})
    stage(repo, 'tests/fixtures/id_rsa', 'not a real key\n')
    stage(repo, '.env.example', 'NAME=value\n')
    assert privacy_hooks.pre_commit(repo) == 0
    assert told(capsys) == ''


@pytest.mark.parametrize('path', ['templates/index.html', 'src/temporal/a.py', '.envrc', 'app/.environment.md'])
def test_pre_commit_passes_a_name_that_only_starts_like_machine_only(repo, capsys, path):
    """Review I1: `temp/` and `.env` name those names, not every longer name starting with them."""
    stage(repo, path, 'clean\n', force=True)
    assert privacy_hooks.pre_commit(repo) == 0
    assert told(capsys) == ''


def test_pre_commit_allow_path_clears_only_what_it_names(repo, capsys):
    """Review I1: allow `/config/.env` and `tests/fixtures` never clear `.env.production` or `fixtures2/`."""
    change_config(repo, allow={'emails': [], 'binaries': [], 'paths': ['/config/.env', 'tests/fixtures']})
    stage(repo, 'config/.env.production', 'clean\n', force=True)
    stage(repo, 'tests/fixtures2/id_rsa', 'clean\n')
    assert privacy_hooks.pre_commit(repo) == 1
    err = told(capsys)
    assert 'config/.env.production: machine-only path' in err and 'config/.env.production: secret file' in err
    assert 'tests/fixtures2/id_rsa: secret file' in err


def test_pre_commit_reads_a_submodule_replaced_by_a_file(repo, capsys):
    """Review M2: a gitlink -> file change (status T) reads the new blob whole; the submodule commit is not here."""
    git(repo, 'update-index', '--add', '--cacheinfo', f'160000,{"1" * 40},sub')
    git(repo, 'commit', '-q', '-m', 'add a submodule entry')
    git(repo, 'rm', '-q', '--cached', 'sub')
    stage(repo, 'sub', 'Quillon now.\n')
    assert privacy_hooks.pre_commit(repo) == 1
    assert 'sub:1: private name U1' in told(capsys)


def test_an_ignored_submodules_path_is_read_at_commit_and_at_push(repo, capsys):
    stage(repo, '.gitmodules', '[submodule "s"]\n\tpath = quillon-parts\n\turl = ./parts\n\tignore = all\n')
    git(repo, 'commit', '-q', '-m', 'name a submodule')
    git(repo, 'update-index', '--add', '--cacheinfo', f'160000,{"1" * 40},quillon-parts')
    assert privacy_hooks.pre_commit(repo) == 1
    assert '***-parts' in told(capsys)
    git(repo, 'commit', '-q', '-m', 'add it')
    found = privacy_commits.scan_commits(repo, [head(repo)], None)
    assert {finding.path.partition(':')[2] for finding in found} == {'***-parts'}


def test_pre_commit_passes_local_real_identity_pair(repo, capsys):
    git(repo, 'config', '--local', 'user.name', REAL['name'])
    git(repo, 'config', '--local', 'user.email', REAL['email'])
    git(repo, 'config', '--local', privacy_config.REAL_IDENTITY_FLAG, 'true')
    stage(repo, 'clean.md', 'fine\n')
    assert privacy_hooks.pre_commit(repo) == 0
    git(repo, 'config', '--local', privacy_config.REAL_IDENTITY_FLAG, 'false')
    assert privacy_hooks.pre_commit(repo) == 1  # the flag is what accepts the pair
    told(capsys)


def test_pre_commit_warns_non_allowed_email(repo, capsys):
    stage(repo, 'contact.md', 'Write to sales@acme-widgets.com today.\n')
    assert privacy_hooks.pre_commit(repo) == 0
    err = told(capsys)
    assert 'contact.md:1: email address' in err and 'warning' in err
    assert 'sales@' not in err and 'acme-widgets' not in err


def test_pre_commit_allowed_email_silent(repo, capsys):
    change_config(repo, allow={'emails': ['@acme-widgets.com'], 'binaries': [], 'paths': []})
    stage(repo, 'contact.md', 'Write to sales@acme-widgets.com or a.person@gmail.com.\n')
    assert privacy_hooks.pre_commit(repo) == 0
    assert told(capsys) == ''


def test_pre_commit_scans_added_lines_only(repo, capsys):
    """A name already in a tracked file (before privacy on) is not refused when another line of it changes."""
    commit(repo, 'old.md', 'Quillon wrote this.\nsecond\n')
    stage(repo, 'old.md', 'Quillon wrote this.\nsecond, edited\n')
    assert privacy_hooks.pre_commit(repo) == 0
    told(capsys)


# -- commit-msg ------------------------------------------------------------------------------------------------------

def test_commit_msg_refuses_name(repo, tmp_path, capsys):
    assert privacy_hooks.commit_msg(repo, message_file(tmp_path, f'Fix for quillon\n\nkey {KEY}\n')) == 1
    err = told(capsys)
    assert 'commit message:1: private name U1' in err and 'commit message:3: AWS access key' in err


def test_commit_msg_passes_clean(repo, tmp_path, capsys):
    text = ('Tidy the parser\n# ------------------------ >8 ------------------------\n'
            '# Do not modify or remove the line above.\n# Everything below it will be ignored.\n'
            'diff --git a/x.md b/x.md\n+Moraine in a diff below\n')
    assert privacy_hooks.commit_msg(repo, message_file(tmp_path, text)) == 0  # commit -v: below the scissors, a diff
    assert told(capsys) == ''


def test_commit_msg_scans_past_a_scissors_line_with_no_diff_below(repo, capsys):
    """Review M1: `commit -m` keeps a scissors-shaped line (cleanup whitespace): no diff below, so all is message."""
    install_bodies(repo)
    stage(repo, 'clean.md', 'fine\n')
    message = 'Tidy\n# ------------------------ >8 ------------------------\nAsk Quillon\n'
    done = subprocess.run(['git', 'commit', '-m', message], cwd=repo, capture_output=True)
    assert done.returncode != 0 and b'commit message:3: private name U1' in done.stderr
    assert b'quillon' not in done.stderr.lower()


def test_commit_msg_refuses_identity_differs(repo, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv('GIT_COMMITTER_EMAIL', 'someone@elsewhere.example')
    assert privacy_hooks.commit_msg(repo, message_file(tmp_path, 'clean\n')) == 1
    assert 'commit committer' in told(capsys)


# -- pre-push --------------------------------------------------------------------------------------------------------

def test_pre_push_refuses_env_author_with_name(repo, capsys):
    base = head(repo)
    commit(repo, 'clean.md', 'fine\n', GIT_AUTHOR_NAME='Quillon Smith', GIT_AUTHOR_EMAIL='q@example.com')
    assert push(repo, remote_sha=base) == 1
    err = told(capsys)
    assert '(author): identity holds' in err and 'committer' not in err


def test_pre_push_refuses_ref_name_with_name(repo, capsys):
    git(repo, 'checkout', '-q', '-b', 'feature-quillon')
    commit(repo, 'clean.md', 'fine\n')
    assert push(repo, 'feature-quillon') == 1
    assert 'refs/heads/feature-*** (ref name): private name U1' in told(capsys)


def test_pre_push_refuses_add_then_remove_in_one_push(repo, capsys):
    base = head(repo)
    commit(repo, 'keys.txt', f'aws = {KEY}\n')
    git(repo, 'rm', '-q', 'keys.txt')
    git(repo, 'commit', '-q', '-m', 'remove it')
    assert push(repo, remote_sha=base) == 1
    assert 'keys.txt:1: AWS access key' in told(capsys)


def test_pre_push_refuses_cherry_pick_and_merge(repo, capsys):
    base = head(repo)
    git(repo, 'checkout', '-q', '-b', 'side')
    picked = commit(repo, 'side.md', 'Moraine called.\n')
    git(repo, 'push', '-q', 'origin', 'side')  # on the remote already: the side commit itself is not scanned again
    git(repo, 'checkout', '-q', 'main')
    git(repo, 'cherry-pick', '-x', picked)  # -x: a new commit even within one second (else the same sha)
    assert push(repo, remote_sha=base) == 1
    assert 'side.md:1: private name P1' in told(capsys)
    git(repo, 'reset', '-q', '--hard', base)
    git(repo, 'merge', '-q', '--no-ff', '-m', 'merge side', 'side')
    assert push(repo, remote_sha=base) == 1  # the merge brings the line against its first parent
    assert 'side.md:1: private name P1' in told(capsys)


def real_pair(repo):
    git(repo, 'config', '--local', 'user.name', REAL['name'])
    git(repo, 'config', '--local', 'user.email', REAL['email'])
    git(repo, 'config', '--local', privacy_config.REAL_IDENTITY_FLAG, 'true')


def test_pre_push_refuses_real_name_other_email(repo, capsys):
    real_pair(repo)
    base = head(repo)
    commit(repo, 'clean.md', 'fine\n', GIT_AUTHOR_NAME=REAL['name'], GIT_AUTHOR_EMAIL='quillon@work.example')
    assert push(repo, remote_sha=base) == 1
    assert '(author): identity holds' in told(capsys)


def test_pre_push_passes_real_identity_pair_with_flag(repo, capsys):
    real_pair(repo)
    base = head(repo)
    commit(repo, 'clean.md', 'fine\n')
    assert push(repo, remote_sha=base) == 0
    assert told(capsys) == ''


def test_pre_push_passes_colleague_identity(repo, capsys):
    """A colleague on the project list: their identity passes (D6: user-list names and run-time terms only)."""
    base = head(repo)
    commit(repo, 'clean.md', 'fine\n', GIT_AUTHOR_NAME='Moraine Hale', GIT_AUTHOR_EMAIL='hale@example.com')
    assert push(repo, remote_sha=base) == 0
    assert told(capsys) == ''


def test_pre_push_passes_web_merge_identity(repo, capsys):
    base = head(repo)
    commit(repo, 'clean.md', 'fine\n', GIT_COMMITTER_NAME='GitHub', GIT_COMMITTER_EMAIL='noreply@github.com')
    assert push(repo, remote_sha=base) == 0
    assert told(capsys) == ''


def test_pre_push_passes_commits_remote_has(repo, capsys):
    commit(repo, 'old.md', 'Quillon was here before privacy.\n')
    git(repo, 'push', '-q', 'origin', 'main')
    git(repo, 'branch', 'copy')
    assert push(repo) == 0  # remote already at head
    assert push(repo, 'copy', remote_sha=ZERO) == 0  # a new ref to commits the remote has
    assert told(capsys) == ''


def test_new_branch_push_scans_only_missing(repo, capsys):
    commit(repo, 'old.md', 'Quillon was here before privacy.\n')
    git(repo, 'push', '-q', 'origin', 'main')
    git(repo, 'checkout', '-q', '-b', 'topic')
    commit(repo, 'clean.md', 'fine\n')
    assert push(repo, 'topic', remote_sha=ZERO) == 0
    commit(repo, 'new.md', 'Moraine too.\n')
    assert push(repo, 'topic', remote_sha=ZERO) == 1
    err = told(capsys)
    assert 'new.md:1: private name P1' in err and 'old.md' not in err


def test_pre_push_scans_an_annotated_tag(repo, capsys):
    git(repo, 'tag', '-a', 'v1', '-m', 'Release for Quillon')
    line = f'refs/tags/v1 {git(repo, "rev-parse", "v1")} refs/tags/v1 {ZERO}'
    assert privacy_hooks.pre_push(repo, 'origin', url(repo), [line]) == 1
    assert 'refs/tags/v1 (tag):6: private name U1' in told(capsys)  # object, type, tag, tagger, blank, message


def test_pre_push_passes_tag_by_real_identity_pair_with_flag(repo, capsys):
    """Review I2: the tagger line is an identity (D6, accepted pair passes), never scanned as content."""
    real_pair(repo)
    git(repo, 'tag', '-a', 'v1', '-m', 'Release one')
    line = f'refs/tags/v1 {git(repo, "rev-parse", "v1")} refs/tags/v1 {ZERO}'
    assert privacy_hooks.pre_push(repo, 'origin', url(repo), [line]) == 0
    assert told(capsys) == ''


def test_pre_push_scans_a_merge_commits_mergetag(repo, capsys):
    """Review M3: a merged signed tag rides in the merge commit's `mergetag` header: message and tagger checked."""
    base = head(repo)
    git(repo, 'checkout', '-q', '-b', 'side')
    side = commit(repo, 'side.md', 'fine\n')
    git(repo, 'checkout', '-q', 'main')
    ident = git(repo, 'var', 'GIT_AUTHOR_IDENT')
    tag = [f'object {side}', 'type commit', 'tag v1', 'tagger Quillon Smith <q@elsewhere.example> 1700000000 +0000',
           '', 'Release for Moraine', '-----BEGIN PGP SIGNATURE-----', '', 'not a real signature',
           '-----END PGP SIGNATURE-----']
    text = '\n'.join([f'tree {git(repo, "rev-parse", "side^{tree}")}', f'parent {base}', f'parent {side}',
                      f'author {ident}', f'committer {ident}', 'mergetag ' + '\n '.join(tag), '', "Merge tag 'v1'", ''])
    made = subprocess.run(['git', 'hash-object', '-t', 'commit', '-w', '--stdin'], cwd=repo,
                          input=text.encode('utf-8'), capture_output=True)
    assert made.returncode == 0, made.stderr.decode(errors='replace')
    git(repo, 'update-ref', 'refs/heads/main', made.stdout.decode('ascii').strip())
    assert push(repo, remote_sha=base) == 1
    err = told(capsys)
    assert 'mergetag (tag):6: private name P1' in err and 'mergetag (tagger): identity holds' in err


def test_pre_push_scans_a_tree_refs_entry_paths(repo, capsys):
    """Review M6: a ref at a tree: each entry's path name and the D10/D11 path rules, beside its contents."""
    def stored(command, data):
        done = subprocess.run(['git', *command], cwd=repo, input=data, capture_output=True)
        assert done.returncode == 0, done.stderr.decode(errors='replace')
        return done.stdout.decode('ascii').strip()
    blob = stored(['hash-object', '-w', '--stdin'], b'clean\n')
    tree = stored(['mktree'], f'100644 blob {blob}\tnotes-quillon.md\n100644 blob {blob}\t.env\n'.encode('utf-8'))
    line = f'refs/tags/t1 {tree} refs/tags/t1 {ZERO}'
    assert privacy_hooks.pre_push(repo, 'origin', url(repo), [line]) == 1
    err = told(capsys)
    assert 'refs/tags/t1:notes-***.md: private name U1' in err and 'refs/tags/t1:.env: machine-only path' in err


def test_prepush_entry_runs_the_privacy_body_when_on(repo, capsys, monkeypatch):
    base = head(repo)
    commit(repo, 'notes.md', 'Moraine again.\n')
    monkeypatch.chdir(repo)
    monkeypatch.setattr(sys, 'stdin', io.StringIO(f'refs/heads/main {head(repo)} refs/heads/main {base}\n'))
    assert prepush_scan.main(['prepush_scan.py', 'origin', url(repo)]) == 1
    assert 'notes.md:1: private name P1' in told(capsys)


# -- lists, config, first commit, subprocess -------------------------------------------------------------------------

def every_hook(repo, tmp_path):
    return [privacy_hooks.pre_commit(repo), privacy_hooks.commit_msg(repo, message_file(tmp_path, 'clean\n')),
            push(repo)]


def test_mode_on_user_list_deleted_refuses_naming_path(repo, tmp_path, capsys):
    stage(repo, 'clean.md', 'fine\n')
    user_list(tmp_path).unlink()
    assert every_hook(repo, tmp_path) == [2, 2, 2]
    assert told(capsys).count(str(user_list(tmp_path))) == 3


def test_mode_on_user_list_unreadable_refuses(repo, tmp_path, capsys):
    user_list(tmp_path).unlink()
    user_list(tmp_path).mkdir()
    assert every_hook(repo, tmp_path) == [2, 2, 2]
    assert str(user_list(tmp_path)) in told(capsys)


def test_mode_on_user_list_empty_refuses(repo, tmp_path, capsys):
    user_list(tmp_path).write_bytes(b'')
    assert every_hook(repo, tmp_path) == [2, 2, 2]
    assert str(user_list(tmp_path)) in told(capsys)


def test_mode_on_project_list_missing_refuses(repo, tmp_path, capsys):
    project_list(tmp_path, repo).unlink()
    assert every_hook(repo, tmp_path) == [2, 2, 2]
    assert str(project_list(tmp_path, repo)) in told(capsys)


def test_mode_off_autonomous_without_lists_as_today(tmp_path):
    folder = new_repo(tmp_path, 'plain')
    commit(folder, 'README.md', '# Plain\n', 'start', GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t',
           GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')
    assert auto.install_hook(folder) == 'installed'
    identity = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
    commit(folder, 'notes.md', 'Quillon is on no list here.\n', **identity)
    pushed = subprocess.run(['git', 'push', '-q', 'origin', 'main'], cwd=folder, capture_output=True)
    assert pushed.returncode == 0, pushed.stderr.decode(errors='replace')
    commit(folder, 'keys.txt', f'aws = {KEY}\n', **identity)
    pushed = subprocess.run(['git', 'push', 'origin', 'main'], cwd=folder, capture_output=True)
    assert pushed.returncode != 0 and b'keys.txt: AWS access key at line 1' in pushed.stderr  # keys always, as today


def test_mode_off_pre_push_list_present_unreadable_refuses(repo, tmp_path, capsys):
    change_config(repo, mode=False)
    base = head(repo)
    commit(repo, 'clean.md', 'fine\n')
    user_list(tmp_path).unlink()
    user_list(tmp_path).mkdir()
    assert push(repo, remote_sha=base) == 2
    assert str(user_list(tmp_path)) in told(capsys)
    user_list(tmp_path).rmdir()
    assert push(repo, remote_sha=base) == 0  # absent: no names, as today


def test_mode_off_pre_push_reads_lists_when_present(repo, capsys):
    """P15: mode off, the user and project lists count when present (as today's compat list does)."""
    change_config(repo, mode=False)
    base = head(repo)
    commit(repo, 'notes.md', 'Moraine said so.\n')
    assert push(repo, remote_sha=base) == 1
    assert 'notes.md: private name at line 1' in told(capsys)


def test_mode_off_pre_push_ref_name_with_name(repo, capsys):
    """Review M5: mode off scans ref names too, masked (P15 lists)."""
    change_config(repo, mode=False)
    git(repo, 'checkout', '-q', '-b', 'feature-quillon')
    commit(repo, 'clean.md', 'fine\n')
    assert push(repo, 'feature-quillon') == 1
    assert 'refs/heads/feature-*** (ref name): private name' in told(capsys)


def test_mode_off_commit_hooks_pass(repo, tmp_path, capsys):
    change_config(repo, mode=False)
    stage(repo, 'notes.md', 'Quillon\n')
    assert privacy_hooks.pre_commit(repo) == 0
    assert privacy_hooks.commit_msg(repo, message_file(tmp_path, 'Quillon\n')) == 0
    assert told(capsys) == ''


def test_hook_refuses_corrupt_config(repo, tmp_path, capsys):
    (repo / CONFIG).write_bytes(b'{not json')
    assert every_hook(repo, tmp_path) == [2, 2, 2]
    assert str(repo / CONFIG) in told(capsys)


def test_first_commit_scanned(tmp_path, capsys):
    folder = new_repo(tmp_path, 'fresh')
    privacy_on(folder, tmp_path)
    stage(folder, 'notes.md', 'Quillon\n')
    assert privacy_hooks.pre_commit(folder) == 1
    assert 'notes.md:1: private name U1' in told(capsys)
    git(folder, 'commit', '-q', '-m', 'first')
    assert push(folder) == 1  # the root commit, to an empty remote
    assert 'notes.md:1: private name U1' in told(capsys)


def test_hook_subprocess_lists_dir_under_tmp(repo, tmp_path):
    user_list(tmp_path).unlink()
    stage(repo, 'clean.md', 'fine\n')
    done = subprocess.run([sys.executable, privacy_hooks.__file__, 'pre-commit'], cwd=repo, capture_output=True)
    err = done.stderr.decode('utf-8', 'replace')
    assert done.returncode == 2, err
    named = user_list(tmp_path)
    assert str(named) in err and named.is_relative_to(tmp_path)


def install_bodies(folder):
    """Plain hooks running the bodies by path, as the shim will (T6 installs the real one)."""
    script, python = Path(privacy_hooks.__file__).as_posix(), Path(sys.executable).as_posix()
    for hook, argument in (('pre-commit', ''), ('commit-msg', ' "$1"')):
        path = folder / '.git' / 'hooks' / hook
        path.write_bytes(f"#!/bin/sh\nexec '{python}' '{script}' {hook}{argument}\n".encode('utf-8'))
        path.chmod(0o755)


def test_git_runs_the_bodies_with_its_own_index_and_author(repo):
    install_bodies(repo)
    commit(repo, 'notes.md', 'clean\n')  # both hooks pass a clean commit by the project identity
    write(repo, 'notes.md', 'Quillon now.\n')
    runs = [subprocess.run(['git', 'commit', '-m', 'edit', '--', 'notes.md'], cwd=repo, capture_output=True)]
    assert b'notes.md:1: private name U1' in runs[-1].stderr  # pre-commit read git's temporary index
    write(repo, 'notes.md', 'clean again\n')
    runs.append(subprocess.run(['git', 'commit', '-am', 'about moraine'], cwd=repo, capture_output=True))
    assert b'commit message:1: private name P1' in runs[-1].stderr
    runs.append(subprocess.run(['git', 'commit', '-am', 'tidy', '--author', 'Some One <one@elsewhere.example>'],
                               cwd=repo, capture_output=True))
    assert b'commit author: identity is neither' in runs[-1].stderr
    assert all(run.returncode != 0 for run in runs)
    assert not [run for run in runs if b'quillon' in run.stderr.lower() or b'moraine' in run.stderr.lower()]
    assert subprocess.run(['git', 'commit', '-qam', 'tidy'], cwd=repo, capture_output=True).returncode == 0


def test_hook_entry_unknown_hook_fails_closed(repo, monkeypatch, capsys):
    monkeypatch.chdir(repo)
    assert privacy_hooks.main(['privacy_hooks.py', 'post-commit']) == 2
    assert privacy_hooks.main(['privacy_hooks.py', 'commit-msg']) == 2  # no message file named
    assert told(capsys)


def test_a_file_a_partial_clone_lacks_is_said_and_never_fetched(repo, tmp_path):
    """Fault: a scan starts the program the config names for fetching, to read a file that is not there."""
    mark, blob = tmp_path / 'started', git(repo, 'rev-parse', 'HEAD:README.md')
    held = repo / '.git' / 'objects' / blob[:2] / blob[2:]
    held.chmod(0o644)
    held.unlink()
    for name, value in (('core.repositoryformatversion', '1'), ('extensions.partialClone', 'o'), ('remote.o.url', '.'),
                        ('remote.o.promisor', 'true'), ('remote.o.uploadpack', f"sh -c 'echo x >> {mark.as_posix()}'")):
        git(repo, 'config', name, value)
    subprocess.run(['git', 'cat-file', '-t', blob], cwd=repo, capture_output=True)
    assert mark.exists(), 'the trap itself does not work here'
    mark.unlink()
    with pytest.raises(privacy_commits.GitFailed, match='this partial clone lacks files.*--no-filter o`'):
        privacy_commits.objects(repo, [blob])
    assert not mark.exists()
