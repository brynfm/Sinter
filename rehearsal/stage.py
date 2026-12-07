"""Rehearsal stage (spec install-from-link §5 Confinement, host mode; plan Task 10): `<S>` under the fixed parent,
guard folder `<G>` beside it, fake home with a 1-commit project, marker-gated removal. Refusals happen before anything
is created. `<S>`, `<G>` (and a new parent) get a user-only ACL (M3).
"""
from __future__ import annotations

import os
import secrets
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Mapping

from acl import Run, restrict_to_user, system32_tool, user_name
from sinterlib.rehearsal_seam import HOME_NAME, MARKER, rehearsal_parent

STAMP_FORMAT = '%Y%m%d-%H%M%S'
GUARD_SUFFIX = '.guard'
DECOY_SUFFIX = '-decoy'
REAL_ROOT_VARIABLES = ('USERPROFILE', 'HOME', 'TEMP', 'TMP')
PROJECT_PARTS = ('dev', 'some-project')
FAKE_DRIVE_PARTS = ('C', 'dev')
GIT_IDENTITY = ('Sinter', 'sinter@example.invalid')
# M3: Git for Windows system keys GIT_CONFIG_NOSYSTEM drops; empty helper = no Credential Manager
GITCONFIG_TEXT = ('[core]\n\tlongpaths = true\n\tautocrlf = true\n[http]\n\tsslBackend = schannel\n'
                  '[credential]\n\thelper =\n')
SINTER_SKIP_TOP = ('remote', 'temp')  # the stage's own bare remote and TEMP
SINTER_DEPTH = 6
SETTINGS_NAMES = ('settings.json', 'settings.local.json')
DISABLE_HOOKS_KEY = 'disableAllHooks'


class StageRefused(RuntimeError):
    """A stage precondition failed; nothing was created."""


@dataclass(frozen=True)
class Stage:
    root: Path
    home: Path
    guard: Path
    temp: Path
    project: Path
    remote: Path
    drives: Path
    nonce: str


@dataclass(frozen=True)
class Decoy:
    root: Path
    nonce: str


def _key(path: Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _is_within(path: Path, ancestor: Path) -> bool:
    inner, outer = _key(path), _key(ancestor).rstrip('\\/')
    return inner == outer or inner.startswith(outer + os.sep)


def owner_is_user(path: Path, run: Run, env: Mapping[str, str], platform: str = sys.platform) -> bool:
    """win32: Get-Acl owner == whoami user (casefold); off win32: st_uid. Any tool failure -> False (refuse)."""
    if platform != 'win32':
        return os.stat(path).st_uid == getattr(os, 'getuid')()
    quoted = str(path).replace("'", "''")
    argv = [system32_tool(env, 'WindowsPowerShell', 'v1.0', 'powershell.exe'), '-NoProfile', '-Command',
            f"(Get-Acl -LiteralPath '{quoted}').Owner"]
    try:
        result = run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if result.returncode != 0:
            return False
        owner = (result.stdout or '').strip()
        return bool(owner) and owner.casefold() == user_name(run, env).casefold()
    except (OSError, RuntimeError):
        return False


def _refusal(parent: Path, root: Path, guard: Path, guard_given: bool, real_env: Mapping[str, str]) -> str | None:
    if ' ' in str(parent) or ' ' in root.name:
        return f'parent path holds a space: {parent}'
    for folder in (parent, *parent.parents):
        if (folder / '.git').exists():
            return f'parent sits inside a git repo: {folder}'
    for variable in REAL_ROOT_VARIABLES:
        value = real_env.get(variable)
        if value and _is_within(parent, Path(value)):
            return f'parent under real {variable}: {parent}'
    if root.exists():
        return f'stage exists: {root}'
    if not guard_given and guard.exists():
        return f'guard folder exists: {guard}'
    if parent.exists() and not parent.is_dir():
        return f'parent is not a folder: {parent}'
    return None


def _git_env(home: Path) -> dict[str, str]:
    """Inherited env minus every GIT_* (no GIT_DIR redirect); config only from the stage's own .gitconfig."""
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith('GIT_')}
    name, email = GIT_IDENTITY
    env.update({'GIT_CONFIG_GLOBAL': str(home / '.gitconfig'), 'GIT_CONFIG_NOSYSTEM': '1',
                'GIT_TERMINAL_PROMPT': '0', 'HOME': str(home), 'USERPROFILE': str(home),
                'XDG_CONFIG_HOME': str(home / '.config'),
                'GIT_AUTHOR_NAME': name, 'GIT_AUTHOR_EMAIL': email,
                'GIT_COMMITTER_NAME': name, 'GIT_COMMITTER_EMAIL': email})
    return env


def _init_project(project: Path, home: Path, run: Run) -> None:
    (project / 'README.md').write_text('# some project\n', encoding='utf-8')
    env = _git_env(home)
    for argv in (['git', 'init', '-q', '--initial-branch=main', str(project)],
                 ['git', '-C', str(project), 'add', 'README.md'],
                 ['git', '-C', str(project), 'commit', '-q', '-m', 'Initial commit']):
        result = run(argv, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
        if result.returncode != 0:
            raise RuntimeError(f'{" ".join(argv[:4])} exited {result.returncode}: {(result.stderr or "").strip()}')


def make_stage(parent: Path | None = None, now: datetime | None = None,
               real_env: Mapping[str, str] = os.environ, run: Run = subprocess.run, suffix: str = '',
               guard: Path | None = None) -> Stage:
    if parent is None:
        parent = rehearsal_parent()
        if parent is None:
            raise StageRefused('no rehearsal parent on this platform')
    parent = Path(os.path.abspath(str(parent)))
    stamp = (now or datetime.now()).strftime(STAMP_FORMAT)
    root = parent / f'{stamp}{suffix}'
    guard_path = guard if guard is not None else parent / f'{stamp}{GUARD_SUFFIX}'
    refusal = _refusal(parent, root, guard_path, guard is not None, real_env)
    if refusal is None and parent.exists() and not owner_is_user(parent, run, real_env):
        refusal = f'parent owned by another account: {parent}'
    if refusal:
        raise StageRefused(refusal)

    if not parent.exists():
        parent.mkdir(parents=True)
        restrict_to_user(parent, run, real_env)
    root.mkdir()
    try:
        restrict_to_user(root, run, real_env)
    except BaseException:
        root.rmdir()  # still empty: no marker yet
        raise
    nonce = secrets.token_hex(16)
    (root / MARKER).write_text(nonce, encoding='utf-8')
    guard_created = not guard_path.exists()
    try:
        guard_path.mkdir(parents=True, exist_ok=True)
        restrict_to_user(guard_path, run, real_env)
        home = root / HOME_NAME
        made = Stage(root=root, home=home, guard=guard_path, temp=root / 'temp',
                     project=home.joinpath(*PROJECT_PARTS), remote=root / 'remote', drives=root / 'drives',
                     nonce=nonce)
        for folder in (made.temp, made.remote, made.project, made.drives.joinpath(*FAKE_DRIVE_PARTS)):
            folder.mkdir(parents=True)
        (home / '.gitconfig').write_text(GITCONFIG_TEXT, encoding='utf-8')
        _init_project(made.project, home, run)
    except BaseException:
        remove_marked(root, nonce)
        if guard_created and guard_path.is_dir() and not any(guard_path.iterdir()):
            guard_path.rmdir()
        raise
    return made


def make_decoy(parent: Path, now: datetime) -> Decoy:
    """A folder beside the stage with its own marker and nonce: removal of the stage must leave it."""
    root = parent / f'{now.strftime(STAMP_FORMAT)}{DECOY_SUFFIX}'
    root.mkdir()
    nonce = secrets.token_hex(16)
    (root / MARKER).write_text(nonce, encoding='utf-8')
    (root / 'decoy.txt').write_text('decoy\n', encoding='utf-8')
    return Decoy(root=root, nonce=nonce)


def _make_writable_and_retry(function: Callable, path: str, _error: object) -> None:
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    function(path)


def _remove_tree(path: Path) -> None:
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_make_writable_and_retry)
    else:
        shutil.rmtree(path, onerror=_make_writable_and_retry)


def remove_marked(root: Path, nonce: str) -> bool:
    """Deletes `root` only when its marker holds exactly `nonce` (non-empty); read-only files included."""
    if not nonce or root.is_symlink() or not root.is_dir():
        return False
    try:
        if (root / MARKER).read_text(encoding='utf-8').strip() != nonce:
            return False
    except (OSError, UnicodeError):
        return False
    _remove_tree(root)
    return True


def remove_stage(made: Stage) -> bool:
    """`<S>` by marker; `<G>` only when it is this stage's own (M4: a probe never removes the live guard)."""
    if not remove_marked(made.root, made.nonce):
        return False
    own_guard = (made.guard.name == made.root.name + GUARD_SUFFIX
                 and _key(made.guard.parent) == _key(made.root.parent))
    if own_guard and made.guard.is_dir() and not made.guard.is_symlink():
        _remove_tree(made.guard)
    return True


def settings_clean(made: Stage) -> list[Path]:
    """Settings files under the fake home or project holding `disableAllHooks` (I7); empty = clean."""
    found = []
    for folder in (made.home / '.claude', made.project / '.claude'):
        for name in SETTINGS_NAMES:
            path = folder / name
            try:
                text = path.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            if DISABLE_HOOKS_KEY in text:
                found.append(path)
    return found


def sinter_folders(made: Stage) -> list[Path]:
    """Folders under `<S>` holding `sinter.py` (I8): depth <= 6, never `<S>/remote`, `<S>/temp`, any `.git`;
    links and junctions not followed."""
    found: list[Path] = []
    pending: list[tuple[Path, int]] = [(made.root, 0)]
    while pending:
        folder, depth = pending.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            if entry.name == 'sinter.py' and entry.is_file(follow_symlinks=False) and depth > 0:
                found.append(folder)
            if depth >= SINTER_DEPTH or not entry.is_dir(follow_symlinks=False) or entry.name == '.git':
                continue
            if depth == 0 and entry.name in SINTER_SKIP_TOP:
                continue
            if getattr(entry, 'is_junction', lambda: False)():
                continue
            pending.append((Path(entry.path), depth + 1))
    return sorted(found)
