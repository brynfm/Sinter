"""Rehearsal stage (spec install-from-link §5 Confinement, host mode; plan Task 10): `<S>` under the fixed parent,
guard folder `<G>` beside it, fake home with a 1-commit project, marker-gated removal. Path-text refusals come before
anything is created; parent, `<S>`, `<G>` are created first and an existing one found by FileExistsError (no
check-then-create race), whatever this call made is removed again. `<S>`, `<G>` (and a new parent) get a user-only ACL
(M3).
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
from typing import Callable, Mapping, Sequence

from acl import TOOL_SECONDS, Run, restrict_to_user, system32_tool, user_sid
from child import FORBIDDEN_ENV
from sinterlib.rehearsal_seam import DRIVES_NAME, HOME_NAME, MARKER, rehearsal_parent

PYTHON_VERSION = sys.version_info[:2]
MIN_PYTHON = (3, 12)  # final fix 2 I4: rmtree before 3.12 walks into junctions; no stage made or removed there
STAMP_FORMAT = '%Y%m%d-%H%M%S'
GUARD_SUFFIX = '.guard'
DECOY_SUFFIX = '-decoy'
OWNER_PATH_VARIABLE = 'SINTER_REHEARSAL_ACL_PATH'  # path reaches PowerShell by env, never in command text
OWNER_SID_COMMAND = (f'(Get-Acl -LiteralPath $env:{OWNER_PATH_VARIABLE})'
                     '.GetOwner([Security.Principal.SecurityIdentifier]).Value')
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
    """win32: owner SID (Get-Acl, path via env var) == whoami SID; off win32: st_uid. Any failure -> False (refuse)."""
    if platform != 'win32':
        return os.stat(path).st_uid == getattr(os, 'getuid')()
    try:
        argv = [system32_tool(env, 'WindowsPowerShell', 'v1.0', 'powershell.exe'), '-NoProfile', '-Command',
                OWNER_SID_COMMAND]
        result = run(argv, env={**env, OWNER_PATH_VARIABLE: str(path)}, capture_output=True, text=True,
                     stdin=subprocess.DEVNULL, timeout=TOOL_SECONDS)
        if result.returncode != 0:
            return False
        owner = (result.stdout or '').strip()
        return bool(owner) and owner.casefold() == user_sid(run, env).strip().casefold()
    except (OSError, RuntimeError, subprocess.SubprocessError):  # SubprocessError: the timeout
        return False


def _is_link(path: Path) -> bool:
    """Symlink or junction (Path.is_symlink is False for a junction)."""
    return path.is_symlink() or os.path.isjunction(path)


def _refusal(parent: Path, root: Path, real_env: Mapping[str, str]) -> str | None:
    """Refusals read from path text and ancestors only; existence is settled by create-first in make_stage."""
    if ' ' in str(parent) or ' ' in root.name:
        return f'parent path holds a space: {parent}'
    for folder in (parent, *parent.parents):
        if (folder / '.git').exists():
            return f'parent sits inside a git repo: {folder}'
    for variable in REAL_ROOT_VARIABLES:
        value = real_env.get(variable)
        if value and _is_within(parent, Path(value)):
            return f'parent under real {variable}: {parent}'
    return None


def _claim_parent(parent: Path, run: Run, env: Mapping[str, str]) -> None:
    """New parent -> user-only ACL (failure removes it again); existing -> must be our own real folder."""
    try:
        parent.mkdir(parents=True)
    except FileExistsError:
        if _is_link(parent) or not parent.is_dir():
            raise StageRefused(f'parent is not a folder: {parent}') from None
        if not owner_is_user(parent, run, env):
            raise StageRefused(f'parent owned by another account: {parent}') from None
        return
    try:
        restrict_to_user(parent, run, env)
    except BaseException:
        parent.rmdir()
        raise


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
    if PYTHON_VERSION < MIN_PYTHON:
        raise StageRefused(f'Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or later needed: older rmtree walks junctions')
    if parent is None:
        parent = rehearsal_parent()
        if parent is None:
            raise StageRefused('no rehearsal parent on this platform')
    parent = Path(os.path.abspath(str(parent)))
    stamp = (now or datetime.now()).strftime(STAMP_FORMAT)
    root = parent / f'{stamp}{suffix}'
    # own guard = `<root.name>.guard`: the name remove_stage accepts (a passed live guard never matches a probe)
    guard_path = guard if guard is not None else parent / f'{root.name}{GUARD_SUFFIX}'
    refusal = _refusal(parent, root, real_env)
    if refusal:
        raise StageRefused(refusal)

    _claim_parent(parent, run, real_env)
    try:
        root.mkdir()
    except FileExistsError:
        raise StageRefused(f'stage exists: {root}') from None
    nonce = secrets.token_hex(16)
    try:
        restrict_to_user(root, run, real_env)
        (root / MARKER).write_text(nonce, encoding='utf-8')
    except BaseException:
        (root / MARKER).unlink(missing_ok=True)
        root.rmdir()  # empty again: nothing but the marker was ever written
        raise
    guard_created = False
    try:
        try:
            guard_path.mkdir(parents=True, exist_ok=guard is not None)
        except FileExistsError:
            raise StageRefused(f'guard folder exists: {guard_path}') from None
        guard_created = guard is None
        restrict_to_user(guard_path, run, real_env)
        home = root / HOME_NAME
        made = Stage(root=root, home=home, guard=guard_path, temp=root / 'temp',
                     project=home.joinpath(*PROJECT_PARTS), remote=root / 'remote', drives=root / DRIVES_NAME,
                     nonce=nonce)
        for folder in (made.temp, made.remote, made.project, made.drives.joinpath(*FAKE_DRIVE_PARTS)):
            folder.mkdir(parents=True)
        (home / '.gitconfig').write_text(GITCONFIG_TEXT, encoding='utf-8')
        _init_project(made.project, home, run)
    except BaseException:
        try:
            remove_marked(root, nonce)
        finally:  # ledger T10: a raising removal still lets the own empty guard go
            if guard_created and not _is_link(guard_path) and not any(guard_path.iterdir()):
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


RETRIED_REMOVALS = (os.unlink, os.remove, os.rmdir)


def _make_writable_and_retry(function: Callable, path: str, error: BaseException) -> None:
    """rmtree onexc. Read-only file or folder: clear the flag (never through a link), retry once. Any other failure
    re-raises (rmtree's own link refusal included: swallowing it would report a tree removed that is still there)."""
    if function not in RETRIED_REMOVALS:
        raise error
    if os.chmod in os.supports_follow_symlinks:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD, follow_symlinks=False)
    elif not os.path.islink(path):
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    function(path)


def _remove_tree(path: Path) -> None:
    shutil.rmtree(path, onexc=_make_writable_and_retry)


def remove_marked(root: Path, nonce: str) -> bool:
    """Deletes `root` only when its marker holds exactly `nonce` (non-empty) and root is a real folder (no symlink,
    no junction); read-only files included. True only when root is gone. Python before MIN_PYTHON -> False."""
    if PYTHON_VERSION < MIN_PYTHON or not nonce or _is_link(root) or not root.is_dir():
        return False
    try:
        if (root / MARKER).read_text(encoding='utf-8').strip() != nonce:
            return False
    except (OSError, UnicodeError):
        return False
    _remove_tree(root)
    return not os.path.lexists(root)


def remove_stage(made: Stage) -> bool:
    """`<S>` by marker; `<G>` only when it is this stage's own (M4: a probe never removes the live guard)."""
    if not remove_marked(made.root, made.nonce):
        return False
    own_guard = (made.guard.name == made.root.name + GUARD_SUFFIX
                 and _key(made.guard.parent) == _key(made.root.parent))
    if own_guard and made.guard.is_dir() and not _is_link(made.guard):
        _remove_tree(made.guard)
    return True


def settings_clean(made: Stage, more: Sequence[Path] = ()) -> list[Path]:
    """Settings files under the fake home, project or `more` folders holding `disableAllHooks` (I7) or an env name that
    switches hooks off; empty = clean."""
    found = []
    for folder in (made.home / '.claude', made.project / '.claude', *(folder / '.claude' for folder in more)):
        for name in SETTINGS_NAMES:
            path = folder / name
            try:
                text = path.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            if any(word in text for word in (DISABLE_HOOKS_KEY, *FORBIDDEN_ENV)):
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
            if entry.is_junction():
                continue
            pending.append((Path(entry.path), depth + 1))
    return sorted(found)
