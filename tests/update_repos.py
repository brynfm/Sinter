"""Temp git repos for the update tests: a bare origin, a seed clone that writes to it, clones under test.

Git config confined (isolated_git, copied from test_join_lines); home roots and the config dir confined by conftest
(CONFINED_PREFIXES 'test_update'); the install record written under that confined config dir. No network."""
import json
import os
import subprocess
from pathlib import Path

import pytest

import helpers  # noqa: F401  (puts the repo root on sys.path)
from sinterlib import config


def git(repo, *args, check=True):
    done = subprocess.run(['git', *args], cwd=repo, capture_output=True)
    if check and done.returncode != 0:
        raise AssertionError(f'git {args}: {done.stderr.decode(errors="replace")}')
    return done.stdout.decode(errors='replace').strip() if check else done.returncode


@pytest.fixture(autouse=True)
def isolated_git(tmp_path_factory, monkeypatch):
    """test_join_lines' fixture, less HOME/USERPROFILE: confine_roots already points those at a temp folder."""
    config_file = tmp_path_factory.mktemp('gitcfg') / 'gitconfig'
    config_file.write_text('[user]\n\tname = Zebulon Tester\n\temail = zebulon@example.invalid\n'
                           '[init]\n\tdefaultBranch = main\n', encoding='utf-8')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(config_file))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    monkeypatch.delenv('GIT_DIR', raising=False)
    monkeypatch.delenv('GIT_WORK_TREE', raising=False)
    monkeypatch.delenv('GIT_INDEX_FILE', raising=False)


def environment() -> dict:
    return dict(os.environ)


def write_record(clone, harness: str = config.CLAUDE) -> None:
    data_parent = config.harness_dirs(environment(), harness)[1]
    path = data_parent / 'sinter' / 'installed.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'machine': 'home', 'sinter': config.posix(clone)}), encoding='utf-8')


class Repos:
    """origin.git (bare) and seed (the clone that pushes to it) under `root`; one commit 'first' on main."""

    def __init__(self, root: Path):
        self.root = root
        self.origin = root / 'origin.git'
        self.seed = root / 'seed'
        git(root, 'init', '-q', '--bare', '-b', 'main', str(self.origin))
        git(root, 'clone', '-q', str(self.origin), str(self.seed))
        self.first = self.commit('first')

    def commit(self, subject: str, repo: Path | None = None, name: str | None = None, branch: str = 'main') -> str:
        """A commit adding `name` (default <subject>.txt) in `repo` (default seed, pushed to origin `branch`)."""
        repo = repo or self.seed
        name = name or f'{subject.replace(" ", "-")}.txt'
        (repo / name).write_text(subject + '\n', encoding='utf-8')
        git(repo, 'add', '-f', name)
        git(repo, 'commit', '-q', '-m', subject)
        if repo == self.seed:
            git(repo, 'push', '-q', '-f', 'origin', f'HEAD:refs/heads/{branch}')
        return git(repo, 'rev-parse', 'HEAD')

    def ship(self, subject: str, files: dict) -> str:
        """One commit on origin's main writing `files` (path -> text; folders made) from the seed."""
        for name, text in files.items():
            (self.seed / name).parent.mkdir(parents=True, exist_ok=True)
            (self.seed / name).write_text(text, encoding='utf-8')
            git(self.seed, 'add', '-f', name)
        git(self.seed, 'commit', '-q', '-m', subject)
        git(self.seed, 'push', '-q', '-f', 'origin', 'HEAD:refs/heads/main')
        return git(self.seed, 'rev-parse', 'HEAD')

    def clone(self, name: str = 'clone', *flags: str, url: str | None = None) -> Path:
        path = self.root / name
        git(self.root, 'clone', '-q', *flags, url or str(self.origin), str(path))
        return path

    def set_good(self, commit: str) -> None:
        git(self.seed, 'push', '-q', '-f', 'origin', f'{commit}:refs/heads/good')

    def drop_good(self) -> None:
        git(self.seed, 'push', '-q', 'origin', ':refs/heads/good')

    def replace_history(self, *subjects: str) -> str:
        """Origin's main becomes an unrelated history (orphan) of `subjects`; returns its tip."""
        git(self.seed, 'switch', '-q', '--orphan', 'replaced')
        tip = ''
        for subject in subjects or ('new start',):
            tip = self.commit(subject)
        return tip
