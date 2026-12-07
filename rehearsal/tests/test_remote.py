"""remote.py: publish-tree bare remote (plan Task 10, spec Publish tree). Every repo in tmp_path; git runs with no
system or global config (fixture and build_tree alike), never the real one."""
import os
import subprocess
from pathlib import Path

import pytest

import remote
from sinterlib.publish_checks import build_tree

IDENTITY = {'GIT_AUTHOR_NAME': 'Test', 'GIT_AUTHOR_EMAIL': 'test@example.invalid',
            'GIT_COMMITTER_NAME': 'Test', 'GIT_COMMITTER_EMAIL': 'test@example.invalid'}


@pytest.fixture(autouse=True)
def _no_real_git_config(monkeypatch):
    """build_tree reads os.environ: point its config away from the real machine too."""
    for key in list(os.environ):
        if key.upper().startswith('GIT_'):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', os.devnull)


def git(folder: Path, *args: str) -> str:
    done = subprocess.run(['git', '-C', str(folder), *args], capture_output=True, text=True, check=True,
                          env={**os.environ, **IDENTITY}, stdin=subprocess.DEVNULL)
    return done.stdout


def make_repo(root: Path, files: dict[str, str]) -> tuple[Path, str]:
    repo = root / 'home-repo'
    repo.mkdir()
    git(repo, 'init', '-q', '--initial-branch=main')
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'fixture')
    return repo, git(repo, 'rev-parse', 'HEAD').strip()


FULL_FILES = {'.gitattributes': '/docs/** export-ignore publish-ignore\n',
              'AGENTS.md': 'agents\n',
              'sinterlib/rehearsal_seam.py': 'SEAM = 1\n',
              'docs/x.md': 'owner doc\n'}


def test_remote_holds_publish_tree_at_main_and_good(tmp_path):
    repo, good = make_repo(tmp_path, FULL_FILES)
    remote_dir = tmp_path / 'stage' / 'remote' / 'Sinter.git'
    info = remote.make_remote(repo, good, remote_dir)
    expected_tree = build_tree(repo, good)[0]
    assert info.tree == expected_tree
    assert git(remote_dir, 'rev-parse', 'main^{tree}').strip() == expected_tree
    assert git(remote_dir, 'rev-parse', 'refs/heads/main').strip() == info.commit
    assert git(remote_dir, 'rev-parse', 'refs/heads/good').strip() == info.commit
    listed = git(remote_dir, 'ls-tree', '-r', '--name-only', 'main').split()
    assert 'docs/x.md' not in listed
    assert {'AGENTS.md', 'sinterlib/rehearsal_seam.py', '.gitattributes'} <= set(listed)
    assert info.url == 'file:///' + remote_dir.resolve().as_posix().lstrip('/')
    assert ' ' not in info.url


def test_home_repo_gains_no_ref_or_config(tmp_path):
    repo, good = make_repo(tmp_path, FULL_FILES)
    refs_before = git(repo, 'for-each-ref')
    config_before = (repo / '.git' / 'config').read_bytes()
    remote.make_remote(repo, good, tmp_path / 'stage' / 'remote' / 'Sinter.git')
    assert git(repo, 'for-each-ref') == refs_before
    assert (repo / '.git' / 'config').read_bytes() == config_before


def test_remote_refuses_space_in_path(tmp_path):
    repo, good = make_repo(tmp_path, FULL_FILES)
    remote_dir = tmp_path / 'with space' / 'Sinter.git'
    with pytest.raises(remote.RemoteRefused):
        remote.make_remote(repo, good, remote_dir)
    assert not remote_dir.parent.exists()


def test_remote_refuses_tree_without_j310_files(tmp_path):
    files = {name: text for name, text in FULL_FILES.items() if name != 'sinterlib/rehearsal_seam.py'}
    repo, good = make_repo(tmp_path, files)
    remote_dir = tmp_path / 'stage' / 'remote' / 'Sinter.git'
    with pytest.raises(remote.RemoteRefused, match='good holds no j310 commit'):
        remote.make_remote(repo, good, remote_dir)
    assert not remote_dir.exists()
