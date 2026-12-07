"""Publish-tree remote (spec install-from-link, Publish tree; plan Task 10): `good` minus publish-ignore, as one commit,
in a fresh bare repo at refs main + good. Objects travel by pack-objects -> index-pack: never `git archive` (applies
export-ignore), never a ref, config change or push in the home repo (pre-push scan never fires).
"""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from sinterlib.config import Refusal
from sinterlib.publish_checks import build_tree

REQUIRED_FILES = ('AGENTS.md', 'sinterlib/rehearsal_seam.py')
IDENTITY_NAME = 'Sinter'
IDENTITY_EMAIL = 'sinter@example.invalid'
BRANCHES = ('refs/heads/main', 'refs/heads/good')


class RemoteRefused(RuntimeError):
    """The remote cannot be built as asked; nothing is left in the home repo."""


@dataclass(frozen=True)
class RemoteInfo:
    commit: str
    tree: str
    url: str


def _git_env() -> dict[str, str]:
    """Inherited env minus every GIT_* (no GIT_DIR redirect); no system or global config; publish identity."""
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith('GIT_')}
    env.update({'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_TERMINAL_PROMPT': '0',
                'GIT_NO_REPLACE_OBJECTS': '1',
                'GIT_AUTHOR_NAME': IDENTITY_NAME, 'GIT_AUTHOR_EMAIL': IDENTITY_EMAIL,
                'GIT_COMMITTER_NAME': IDENTITY_NAME, 'GIT_COMMITTER_EMAIL': IDENTITY_EMAIL})
    return env


def _git(folder: Path, *args: str, stdin: bytes | None = None) -> bytes:
    """`git -C folder args` as bytes, no shell; non-zero exit -> RemoteRefused with git's first stderr line."""
    try:
        done = subprocess.run(['git', '-C', str(folder), *args], input=stdin, capture_output=True, env=_git_env(),
                              stdin=None if stdin is not None else subprocess.DEVNULL)
    except OSError as error:
        raise RemoteRefused(f'git did not run: {error}') from error
    if done.returncode != 0:
        first = (done.stderr.decode('utf-8', 'replace').strip().splitlines() or [f'exit {done.returncode}'])[0]
        raise RemoteRefused(f'git {args[0]} failed: {first}')
    return done.stdout


def _file_url(path: Path) -> str:
    return 'file:///' + path.as_posix().lstrip('/')


def make_remote(repo: Path, good: str, remote_dir: Path) -> RemoteInfo:
    """Bare repo at `remote_dir` holding build_tree(repo, good) as one parentless commit at main and good."""
    remote_dir = Path(remote_dir).resolve()
    if ' ' in str(remote_dir):
        raise RemoteRefused(f'remote folder {remote_dir} holds a space: the file URL must not cross one')
    if remote_dir.exists():
        raise RemoteRefused(f'remote folder {remote_dir} already exists')
    try:
        tree = build_tree(repo, good)[0]
    except Refusal as error:
        raise RemoteRefused(f'publish tree not built: {error}') from error
    listed = set(_git(repo, 'ls-tree', '-r', '-z', '--name-only', tree).decode('utf-8', 'surrogateescape')
                 .split('\0'))
    missing = [name for name in REQUIRED_FILES if name not in listed]
    if missing:
        raise RemoteRefused(f'good holds no j310 commit: publish tree lacks {", ".join(missing)}')
    message = f'Rehearsal publish tree\n\nGood: {good}\n'.encode()
    commit = _git(repo, 'commit-tree', tree, stdin=message).decode().strip()
    remote_dir.parent.mkdir(parents=True, exist_ok=True)
    _git(remote_dir.parent, 'init', '-q', '--bare', '--initial-branch=main', str(remote_dir))
    pack = _git(repo, 'pack-objects', '--revs', '--stdout', '-q', stdin=f'{commit}\n'.encode())
    _git(remote_dir, 'index-pack', '--stdin', stdin=pack)
    for branch in BRANCHES:
        _git(remote_dir, 'update-ref', branch, commit)
    landed = _git(remote_dir, 'rev-parse', '--verify', 'refs/heads/main^{tree}').decode().strip()
    if landed != tree:
        raise RemoteRefused(f'remote main holds tree {landed}, expected {tree}')
    return RemoteInfo(commit=commit, tree=tree, url=_file_url(remote_dir))
