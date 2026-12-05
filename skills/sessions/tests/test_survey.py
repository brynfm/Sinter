"""Tests for `survey`: a read-only map of the repositories in a project folder, for suggesting spaces and sessions
(spec 2026-10-14-spaces-design §4)."""
import itertools
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

import pytest

import sessions
from helpers import project, with_spaces
from sessions import Space

pytestmark = pytest.mark.skipif(shutil.which('git') is None, reason='git is not installed')
NUMBERS = itertools.count()


def git_in(folder, *args, when=None):
    env = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't',
           'GIT_COMMITTER_EMAIL': 't@t'}
    if when:
        env.update(GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    done = subprocess.run(['git', '-C', str(folder), *args], capture_output=True, text=True, env=env)
    assert done.returncode == 0, done.stderr
    return done.stdout


def repo(folder, remote=None):
    folder.mkdir(parents=True, exist_ok=True)
    git_in(folder, 'init', '-q')
    if remote:
        git_in(folder, 'remote', 'add', 'origin', remote)
    return folder


def commit(folder, *paths, days_ago=0):
    """Write each file (fresh content) and commit them, dated `days_ago` days back."""
    for path in paths:
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f'{next(NUMBERS)}\n', encoding='utf-8')
    git_in(folder, 'add', '-A')
    when = (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime('%Y-%m-%dT%H:%M:%S+0000')
    git_in(folder, 'commit', '-q', '-m', 'work', when=when)


def survey(root, capsys, days=90):
    assert sessions.run_survey(root, {'CLAUDE_CONFIG_DIR': str(root)}, days) == 0
    return capsys.readouterr().out


def relative(here, found):
    return sorted(path.relative_to(here).as_posix() for path in found)


# -- finding the repositories ---------------------------------------------------------------------

def test_finds_side_by_side_repos_group_folders_and_a_clone_in_an_ignored_folder(tmp_path, capsys):
    here = project(tmp_path)
    for path in ('infra/platform', 'infra/network', 'security/docs'):
        commit(repo(here / path), 'README.md')
    zeta = repo(here / 'zeta')
    (zeta / '.gitignore').write_text('external_repos/\n', encoding='utf-8')
    commit(zeta, 'README.md')
    commit(repo(zeta / 'external_repos' / 'k8s'), 'charts/a.yaml')
    found, unreadable = sessions.find_repositories(here)
    assert relative(here, found) == ['infra/network', 'infra/platform', 'security/docs', 'zeta', 'zeta/external_repos/k8s']
    assert unreadable == 0
    out = survey(tmp_path, capsys)
    assert out.splitlines()[0] == f'Survey of {here.as_posix()}: 5 repositories; commits in the last 90 days.'
    assert out.count('Group infra/ (2 repositories)') == 1 and 'Group security/ (1 repository)' in out
    assert 'Group zeta' not in out  # a repository, and a folder inside one, are no group
    assert out.index('Group infra/') < out.index('infra/network (') < out.index('infra/platform (')


def test_the_walk_stops_at_depth_four_and_skips_hidden_and_tool_folders(tmp_path):
    here = project(tmp_path)
    repo(here / 'a' / 'b' / 'c' / 'four')
    repo(here / 'a' / 'b' / 'c' / 'd' / 'five')
    repo(here / 'node_modules' / 'pkg')
    repo(here / '.cache' / 'tool')
    repo(here / 'Saved' / 'old')
    assert relative(here, sessions.find_repositories(here)[0]) == ['a/b/c/four']


def test_the_walk_never_follows_a_link_or_junction(tmp_path):
    here = project(tmp_path)
    outside = repo(tmp_path / 'elsewhere' / 'secret').parent
    link = here / 'linked'
    try:
        if sys.platform == 'win32':
            import _winapi
            _winapi.CreateJunction(str(outside), str(link))
        else:
            os.symlink(outside, link, target_is_directory=True)
    except OSError as error:
        pytest.skip(f'cannot make a link here: {error}')
    assert sessions.find_repositories(here)[0] == []


def test_a_folder_that_cannot_be_read_is_counted(tmp_path, capsys, monkeypatch):
    here = project(tmp_path)
    commit(repo(here / 'open'), 'a.txt')
    (here / 'locked').mkdir()
    real = sessions.Path.iterdir

    def iterdir(self):
        if self.name == 'locked':
            raise PermissionError(13, 'Permission denied')
        return real(self)

    monkeypatch.setattr(sessions.Path, 'iterdir', iterdir)
    assert sessions.find_repositories(here)[1] == 1
    assert survey(tmp_path, capsys).splitlines()[-1] == '1 folder could not be read.'


# -- what it reports ------------------------------------------------------------------------------

@pytest.mark.parametrize('url, shown', [
    ('https://oauth2:glpat-secret@gitlab.com/g/r.git', 'https://gitlab.com/g/r.git (credentials removed)'),
    ('https://glpat-secret@host.example/g/r.git', 'https://host.example/g/r.git (credentials removed)'),
    ('https://gitlab.com/g/r.git', 'https://gitlab.com/g/r.git'),
    ('git@gitlab.com:g/r.git', 'git@gitlab.com:g/r.git'),
    ('ssh://git@host.example/g/r.git', 'ssh://git@host.example/g/r.git'),
    ('ssh://git:pw@host.example/r.git', 'ssh://git@host.example/r.git (credentials removed)'),
    ('user:pw@host.example:g/r.git', 'user@host.example:g/r.git (credentials removed)'),
    ('C:/repos/r', 'C:/repos/r'),
])
def test_a_remote_is_shown_without_credentials(url, shown):
    assert sessions.public_remote(url) == shown


def test_a_remote_survey_cannot_read_is_named_and_the_rest_goes_on(tmp_path, capsys):
    # Final review M2: urlsplit raised on it, and the whole survey stopped with a traceback.
    assert sessions.public_remote('https://[::1/x') == 'an address survey cannot read'
    here = project(tmp_path)
    commit(repo(here / 'odd', remote='https://[::1/x'), 'a.txt')
    commit(repo(here / 'plain'), 'b.txt')
    out = survey(tmp_path, capsys)
    assert 'odd (an address survey cannot read, last commit ' in out and 'plain (no remote, last commit ' in out


def test_counts_files_and_recent_commits_by_folder_with_busiest_subfolders(tmp_path, capsys):
    here = project(tmp_path)
    vm = repo(here / 'infra' / 'platform', remote='git@gitlab.example.com:infra/platform.git')
    commit(vm, 'terraform/backup/main.tf', days_ago=100)  # outside the window
    for _ in range(6):
        commit(vm, 'terraform/secrets/main.tf')
    for _ in range(2):
        commit(vm, 'terraform/login/main.tf')
    commit(vm, 'ansible/site.yml', 'ansible/roles/x.yml')
    result = sessions.survey_repository(here, vm, 90)
    assert (result.path, result.problem) == ('infra/platform', '')
    assert result.remote == 'git@gitlab.example.com:infra/platform.git'
    assert result.commits == {'terraform': 8, 'ansible': 1}
    assert result.sub_commits == {'terraform/secrets': 6, 'terraform/login': 2, 'ansible/roles': 1}
    assert result.files == {'terraform': 3, 'ansible': 2}
    assert result.last == datetime.now(timezone.utc).strftime('%Y-%m-%d')  # HEAD's date, its zone UTC
    out = survey(tmp_path, capsys)
    assert f'infra/platform (git@gitlab.example.com:infra/platform.git, last commit {result.last})' in out
    assert '  terraform: 3 files, 8 commits (secrets 6, login 2)\n  ansible: 2 files, 1 commit (roles 1)\n' in out


def test_a_repository_with_no_commits_or_remote_says_so(tmp_path, capsys):
    repo(project(tmp_path) / 'new')
    assert 'new (no remote, last commit none)' in survey(tmp_path, capsys)


def test_reads_the_readme_line_and_recent_plans(tmp_path):
    here = project(tmp_path)
    docs = repo(here / 'security' / 'docs')
    (docs / 'README.md').write_text('# Security docs\n\n[![badge](x)](y)\n===\n\nPolicies and runbooks.\n',
                                    encoding='utf-8')
    commit(docs, 'plans/2026-10-01-vault.md', 'plans/old.md', 'notes/plans.md')
    month_ago = time.time() - 40 * 86400
    os.utime(docs / 'plans' / 'old.md', (month_ago, month_ago))
    (docs / 'plans' / 'draft.md').write_text('new\n', encoding='utf-8')  # untracked counts too
    result = sessions.survey_repository(here, docs, 90)
    assert result.readme == 'Policies and runbooks.'
    assert sorted(result.plans) == ['2026-10-01-vault.md', 'draft.md']


def test_not_covered_compares_project_relative_paths(tmp_path, capsys):
    here = project(tmp_path)
    vm = repo(here / 'infra' / 'platform')
    for _ in range(6):
        commit(vm, 'terraform/secrets/main.tf')
    for _ in range(5):
        commit(vm, 'ansible/roles/web/x.yml')
    assert 'No spaces yet.' in survey(tmp_path, capsys)
    covering = 'INFRA/PLATFORM/TERRAFORM' if sys.platform == 'win32' else 'infra/platform/terraform'
    with_spaces(tmp_path, Space('Infrastructure', 'VMs.', (), (covering,)))
    out = survey(tmp_path, capsys)
    assert out.endswith('Not covered by any space:\n  infra/platform/ansible (5 commits; roles 5)\n')
    with_spaces(tmp_path, Space('Infrastructure', 'VMs.', (), (covering, 'infra/platform/ansible')))
    assert survey(tmp_path, capsys).endswith('Every busy folder is in a space.\n')


def test_a_git_refusal_or_timeout_is_shown_and_the_rest_goes_on(tmp_path, capsys, monkeypatch):
    here = project(tmp_path)
    for name in ('a', 'b', 'c'):
        commit(repo(here / name), 'src/x.py')
    real = subprocess.run

    def run(args, **options):
        where = sessions.Path(args[args.index('-C') + 1]).name if '-C' in args else ''
        if where == 'a':
            raise subprocess.TimeoutExpired(args, 60)
        if where == 'b':
            return subprocess.CompletedProcess(args, 128, '', "fatal: detected dubious ownership in repository\nhint")
        return real(args, **options)

    monkeypatch.setattr(sessions.subprocess, 'run', run)
    out = survey(tmp_path, capsys)
    assert 'a: git did not answer in 60 s\n' in out
    assert 'b: fatal: detected dubious ownership in repository\n' in out
    assert 'c (no remote, last commit ' in out and '  src: 1 file, 1 commit\n' in out


def test_no_repositories_lists_top_folders_by_size(tmp_path, capsys):
    here = project(tmp_path)
    for name in ('a.md', 'b.md', 'c/d.md'):
        (here / 'docs' / name).parent.mkdir(parents=True, exist_ok=True)
        (here / 'docs' / name).write_text('x', encoding='utf-8')
    (here / 'scripts').mkdir()
    (here / 'scripts' / 'x.ps1').write_text('x', encoding='utf-8')
    out = survey(tmp_path, capsys)
    assert out.splitlines()[1:] == ['No git repositories here: top folders by file count.', '  docs: 3 files',
                                    '  scripts: 1 file']


def test_without_git_survey_says_so(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(sessions.shutil, 'which', lambda name: None)
    assert sessions.run_survey(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path)}, 90) == 1
    assert capsys.readouterr().out == 'git is not installed: survey cannot read history.\n'


def test_the_command_line_takes_survey_and_checks_its_days(tmp_path, capsys):
    assert sessions.main(['survey', '--days', '30'], {'CLAUDE_CONFIG_DIR': str(tmp_path)}) == 0
    assert 'commits in the last 30 days' in capsys.readouterr().out
    assert sessions.main(['survey', '--days', '0'], {'CLAUDE_CONFIG_DIR': str(tmp_path)}) == 2
    assert capsys.readouterr().out == '--days must be 1-3650.\n'


# -- loose git objects (j102) ---------------------------------------------------------------------

def loose_blobs(folder, how_many):
    """`how_many` new loose objects: a blob each, written by hash-object."""
    for _ in range(how_many):
        (folder / 'blob.txt').write_text(f'blob {next(NUMBERS)}\n', encoding='utf-8')
        git_in(folder, 'hash-object', '-w', 'blob.txt')


def test_a_repository_over_the_loose_object_flag_gets_a_slow_git_line_with_the_command(tmp_path, capsys, monkeypatch):
    import sessions_spaces
    monkeypatch.setattr(sessions_spaces, 'LOOSE_OBJECTS_FLAG', 3)
    here = project(tmp_path)
    slow = repo(here / 'slow')
    loose_blobs(slow, 6)
    result = sessions.survey_repository(here, slow, 90)
    assert result.loose_objects == 6 and result.loose_kib is not None and result.loose_kib >= 0
    out = survey(tmp_path, capsys)
    # The size is on-disk KiB: a volume with large clusters shows more than 0.0 MB for six blobs.
    assert re.search(rf'  slow git: 6 loose objects \(\d+\.\d MB\); pack them: git -C {re.escape(slow.as_posix())} '
                     r'gc --prune=never\n', out)
    assert git_in(slow, 'count-objects', '-v').split('count: ')[1].startswith('6\n')  # survey packed nothing


def test_the_printed_command_quotes_a_repository_path_with_a_space(tmp_path, capsys, monkeypatch):
    import sessions_spaces
    monkeypatch.setattr(sessions_spaces, 'LOOSE_OBJECTS_FLAG', 3)
    here = project(tmp_path)
    slow = repo(here / 'slow repo')
    loose_blobs(slow, 6)
    assert f'git -C "{slow.as_posix()}" gc --prune=never' in survey(tmp_path, capsys)


def test_a_repository_under_the_loose_object_flag_gets_no_line(tmp_path, capsys, monkeypatch):
    import sessions_spaces
    monkeypatch.setattr(sessions_spaces, 'LOOSE_OBJECTS_FLAG', 3)
    here = project(tmp_path)
    quiet = repo(here / 'quiet')
    loose_blobs(quiet, 3)
    assert sessions.survey_repository(here, quiet, 90).loose_objects == 3  # counted, not flagged
    out = survey(tmp_path, capsys)
    assert 'quiet (no remote' in out and 'slow git' not in out and 'loose objects' not in out


def test_a_loose_object_count_git_cannot_give_is_unknown_not_zero_and_the_survey_goes_on(tmp_path, capsys, monkeypatch):
    here = project(tmp_path)
    commit(repo(here / 'a'), 'src/x.py')
    real = subprocess.run

    def run(args, **options):
        if 'count-objects' in args:
            return subprocess.CompletedProcess(args, 128, '', 'fatal: bad object store\nhint')
        return real(args, **options)

    monkeypatch.setattr(sessions.subprocess, 'run', run)
    result = sessions.survey_repository(here, here / 'a', 90)
    assert result.loose_objects is None and result.loose_kib is None
    out = survey(tmp_path, capsys)
    assert '  loose objects: unknown (fatal: bad object store)\n' in out
    assert 'a (no remote, last commit ' in out and '  src: 1 file, 1 commit\n' in out
    assert 'slow git' not in out
