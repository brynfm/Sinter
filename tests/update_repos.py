"""Temp git repos for the update tests: a bare origin, a seed clone that writes to it, clones under test.

Git config confined (isolated_git, copied from test_join_lines); home roots and the config dir confined by conftest
(CONFINED_PREFIXES 'test_update'); the install record written under that confined config dir. No network."""
import json
import os
import shutil
import subprocess
import tempfile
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
    for name in ('GIT_AUTHOR_DATE', 'GIT_COMMITTER_DATE'):  # the same content, the same commit: a clone is made once
        monkeypatch.setenv(name, '1790000000 +0000')
    monkeypatch.setenv('GIT_TEMPLATE_DIR', '')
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


_ready: tempfile.TemporaryDirectory | None = None
_first = ''  # the commit 'first'
_clones: dict[tuple, Path] = {}  # what origin held and the flags -> a clone git made of that


def _moved(folder: Path, old: Path, new: Path, *names: str) -> None:
    """The paths git wrote into these files of a copied repository, now the copy's own."""
    for name in names:
        for path in filter(Path.is_file, folder.glob(name)):
            text = path.read_text(encoding='utf-8')
            for form in (str, Path.as_posix, lambda each: str(each).replace('\\', '\\\\')):
                text = text.replace(form(old), form(new))
            with path.open('r+', encoding='utf-8', newline='\n') as held:  # 'w' may not: git hides a worktree's .git
                held.write(text)
                held.truncate()


def _ready_pair() -> Path:
    """origin.git and its worktree seed at the commit 'first', made once a process: a copy costs no git command."""
    global _ready, _first
    if _ready is None:
        made = tempfile.TemporaryDirectory(prefix='update-repos-', ignore_cleanup_errors=True)
        root = Path(made.name).resolve()
        git(root, 'init', '-q', '--bare', '-b', 'main', '--template=', 'origin.git')
        git(root, 'clone', '-q', (root / 'origin.git').as_posix(), 'maker')
        (root / 'maker' / 'first.txt').write_text('first\n', encoding='utf-8')
        git(root / 'maker', 'add', '-f', 'first.txt')
        git(root / 'maker', 'commit', '-q', '-m', 'first')
        git(root / 'maker', 'push', '-q', 'origin', 'HEAD:refs/heads/main')
        git(root / 'origin.git', 'worktree', 'add', '-q', '--detach', str(root / 'seed'), 'main')
        _first = git(root / 'seed', 'rev-parse', 'HEAD')
        _ready = made  # only once whole: a failed step is made again, never copied
    return Path(_ready.name).resolve()


class Repos:
    """origin.git (bare) and seed under `root`; one commit 'first' on main. seed is a worktree of origin: what it
    commits is in origin at once, a branch there moves by its ref, nothing is pushed."""

    def __init__(self, root: Path):
        self.root = root
        self.origin = root / 'origin.git'
        self.seed = root / 'seed'
        ready = _ready_pair()
        shutil.copytree(ready / 'origin.git', self.origin)
        shutil.copytree(ready / 'seed', self.seed)
        _moved(self.origin, ready, root, 'worktrees/seed/gitdir')
        _moved(self.seed, ready, root, '.git')
        self.first = _first

    def _set(self, branch: str, commit: str) -> str:
        (self.origin / 'refs' / 'heads' / branch).write_text(commit + '\n', encoding='utf-8', newline='\n')
        return commit

    def _tip(self) -> str:
        """The seed's commit."""
        own = self.origin / 'worktrees' / 'seed'
        head = (own / 'HEAD').read_text(encoding='utf-8').strip()
        return head if not head.startswith('ref: ') else (own / head[5:]).read_text(encoding='utf-8').strip()

    def commit(self, subject: str, repo: Path | None = None, name: str | None = None, branch: str = 'main') -> str:
        """A commit adding `name` (default <subject>.txt) in `repo` (default seed, on origin's `branch`)."""
        name = name or f'{subject.replace(" ", "-")}.txt'
        if repo is None or repo == self.seed:
            return self.ship(subject, {name: subject + '\n'}, branch)
        (repo / name).write_text(subject + '\n', encoding='utf-8')
        git(repo, 'add', '-f', name)
        git(repo, 'commit', '-q', '-m', subject)
        return git(repo, 'rev-parse', 'HEAD')

    def ship(self, subject: str, files: dict, branch: str = 'main') -> str:
        """One commit on origin's `branch` writing `files` (path -> text; folders made) from the seed."""
        for name, text in files.items():
            (self.seed / name).parent.mkdir(parents=True, exist_ok=True)
            (self.seed / name).write_text(text, encoding='utf-8')
        git(self.seed, 'add', '-f', *files)
        git(self.seed, 'commit', '-q', '-m', subject)
        return self._set(branch, self._tip())

    def clone(self, name: str = 'clone', *flags: str, url: str | None = None) -> Path:
        path = self.root / name
        holds = tuple((ref.name, ref.read_text()) for ref in sorted((self.origin / 'refs' / 'heads').iterdir()))
        key = (*holds, flags, url and url.replace(self.root.as_posix(), ''))
        if key in _clones:
            kept = _clones[key]
            shutil.copytree(kept / 'clone', path)
            _moved(path / '.git', Path((kept / 'root').read_text(encoding='utf-8')), self.root, 'config', 'logs/**/*')
            return path
        git(self.root, 'clone', '-q', *flags, url or str(self.origin), str(path))
        kept = _ready_pair() / f'kept-{len(_clones)}'
        shutil.copytree(path, kept / 'clone')
        (kept / 'root').write_text(str(self.root), encoding='utf-8')
        _clones[key] = kept
        return path

    def set_good(self, commit: str) -> None:
        self._set('good', commit)

    def drop_good(self) -> None:
        (self.origin / 'refs' / 'heads' / 'good').unlink()

    def replace_history(self, *subjects: str) -> str:
        """Origin's main becomes an unrelated history (orphan) of `subjects`; returns its tip."""
        git(self.seed, 'rm', '-rfq', '.')
        # A ref of this worktree alone: origin shows no new branch.
        git(self.seed, 'update-ref', '-d', 'refs/worktree/replaced')
        git(self.seed, 'symbolic-ref', 'HEAD', 'refs/worktree/replaced')
        tip = ''
        for subject in subjects or ('new start',):
            tip = self.commit(subject)
        return tip
