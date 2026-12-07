"""Witness (spec install-from-link §5, I1; plan Task 12): the REAL machine's Claude setup before and after a rehearsal;
any difference = an escape from confinement = FAIL.

Values are digests, sizes, mtimes, type words or names only: never raw file or registry content (HKCU\\Environment can
hold secrets). Never opened, hashed, stat'ed or listed: `~/.claude.json` (live sessions write it), `.credentials.json`,
`*.key`, `private-names.local.txt`; login records are kept out by scope: `%LOCALAPPDATA%\\sinter\\` is listed one
level, names only (pi's agent folders hold logins). Missing file or folder -> 'absent', never an exception.
Registry, task list and managed-settings list are injected (tests fake them on any host).
"""
from __future__ import annotations

import csv
import hashlib
import io
import ntpath
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Sequence

from sinterlib import apply as applying
from sinterlib.config import is_link, managed_files, managed_folders
from sinterlib.process import run_bounded

ABSENT = 'absent'
PRESENT = 'present'
DIRECTORY = 'dir'
LINK = 'link'
DIGEST_PREFIX = 'sha256:'
GROW_ONLY = ('projects', 'sessions-db')  # live sessions append: FAIL on delete or shrink only
HASHED_FILES = ('settings.json', 'CLAUDE.md', 'plugins/known_marketplaces.json', 'plugins/installed_plugins.json')
TREES = ('skills', 'hooks', 'agents', 'rules')  # under the claude root: names, sizes, mtimes
RECORD_FILES = ('installed.json', 'machine.json', 'own.md', 'packs-checked.json')  # what sinterlib writes in sinter/
REGISTRY_KEYS = (r'HKCU\Software\Microsoft\Windows NT\CurrentVersion\Fonts', r'HKCU\Environment')
EXCLUDED_NAMES = frozenset({'.claude.json', '.credentials.json', 'private-names.local.txt'})
EXCLUDED_SUFFIXES = ('.key',)  # ~/.claude/sessions/*.key; skipped wherever a walk meets one
TOOL_SECONDS = 60.0
_DIGEST = re.compile(r'sha256:[0-9a-f]{64}')
_REG_VALUE = re.compile(r'^ {4}(\S.*?) {4}(REG_\w+)(?: {4}(.*))?$')


class WitnessError(RuntimeError):
    """The witness cannot see the machine (no home variable, a System32 tool failed): never report it unchanged."""


@dataclass(frozen=True)
class RealRoots:
    home: Path
    claude: Path
    gemini: Path
    localappdata: Path
    appdata: Path
    vscode_extensions: Path
    startup: Path
    sessions_dbs: tuple[Path, ...]


def real_roots(env: Mapping[str, str], projects: Sequence[Path] = ()) -> RealRoots:
    """Every path from `env` alone (never os.environ, never Path.home()); `projects`: the folders whose
    `.claude/session-roles/sessions.db` is witnessed (the driver passes the repo the rehearsal runs from)."""
    home_value = env.get('USERPROFILE') or env.get('HOME')
    if not home_value:
        raise WitnessError('USERPROFILE and HOME unset: cannot find the real home')
    home = Path(home_value)
    claude = Path(env['CLAUDE_CONFIG_DIR']) if env.get('CLAUDE_CONFIG_DIR') else home / '.claude'
    local = Path(env['LOCALAPPDATA']) if env.get('LOCALAPPDATA') else home / 'AppData' / 'Local'
    roaming = Path(env['APPDATA']) if env.get('APPDATA') else home / 'AppData' / 'Roaming'
    return RealRoots(home=home, claude=claude, gemini=home / '.gemini', localappdata=local, appdata=roaming,
                     vscode_extensions=home / '.vscode' / 'extensions',
                     startup=roaming / 'Microsoft' / 'Windows' / 'Start Menu' / 'Programs' / 'Startup',
                     sessions_dbs=tuple(Path(project) / '.claude' / 'session-roles' / 'sessions.db'
                                        for project in projects))


def _excluded(name: str) -> bool:
    return name in EXCLUDED_NAMES or name.endswith(EXCLUDED_SUFFIXES)


def _digest_bytes(data: bytes) -> str:
    return DIGEST_PREFIX + hashlib.sha256(data).hexdigest()


def _file_digest(path: Path) -> str:
    """sha256 of a file's bytes; 'absent', 'dir', or 'unreadable:<error>' otherwise."""
    if _excluded(path.name):
        return ABSENT
    try:
        digest = hashlib.sha256()
        with open(path, 'rb') as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b''):
                digest.update(chunk)
        return DIGEST_PREFIX + digest.hexdigest()
    except FileNotFoundError:
        return ABSENT
    except IsADirectoryError:
        return DIRECTORY
    except PermissionError:
        return DIRECTORY if path.is_dir() else 'unreadable:PermissionError'  # Windows: open() on a folder
    except OSError as error:
        return f'unreadable:{type(error).__name__}'


def _root_state(path: Path) -> str:
    if is_link(path):
        return LINK
    if path.is_dir():
        return DIRECTORY
    return 'not-a-dir' if path.exists() else ABSENT


def _entries(folder: Path) -> list[os.DirEntry]:
    try:
        with os.scandir(folder) as found:
            return sorted((entry for entry in found if not _excluded(entry.name)), key=lambda entry: entry.name)
    except OSError:
        return []


def _walk(out: dict[str, str], category: str, label: str, root: Path, sizes_only: bool) -> None:
    """`<category>:<label>` = root state; each entry below: files 'size=N mtime=M' (or 'size=N'), folders 'dir', links
    and junctions 'link' (never followed)."""
    out[f'{category}:{label}'] = state = _root_state(root)
    if state != DIRECTORY:
        return
    pending = [(root, label)]
    while pending:
        folder, folder_label = pending.pop()
        for entry in _entries(folder):
            key = f'{category}:{folder_label}/{entry.name}'
            path = Path(entry.path)
            try:
                if entry.is_symlink() or is_link(path):
                    out[key] = LINK
                elif entry.is_dir(follow_symlinks=False):
                    out[key] = DIRECTORY
                    pending.append((path, f'{folder_label}/{entry.name}'))
                else:
                    info = entry.stat(follow_symlinks=False)
                    out[key] = f'size={info.st_size}' if sizes_only else \
                        f'size={info.st_size} mtime={info.st_mtime_ns}'
            except OSError as error:
                out[key] = f'unreadable:{type(error).__name__}'


def _names(out: dict[str, str], category: str, folder: Path, typed: bool = False) -> None:
    """Top-level names only: `<category>` = root state; `<category>:<name>` = 'present' (or its type word)."""
    out[category] = state = _root_state(folder)
    if state != DIRECTORY:
        return
    for entry in _entries(folder):
        if not typed:
            out[f'{category}:{entry.name}'] = PRESENT
            continue
        try:
            out[f'{category}:{entry.name}'] = LINK if entry.is_symlink() else \
                DIRECTORY if entry.is_dir(follow_symlinks=False) else 'file'
        except OSError as error:
            out[f'{category}:{entry.name}'] = f'unreadable:{type(error).__name__}'


def _records(out: dict[str, str], label: str, data: Path) -> None:
    """The install record files sinterlib writes in <data>/sinter/ + the newest backup folder's name; nothing else
    there (handoffs/ and the rest: live sessions write them)."""
    for name in RECORD_FILES:
        out[f'record:{label}/sinter/{name}'] = _file_digest(data / 'sinter' / name)
    try:
        backups = applying.backup_folders(data)
    except OSError as error:
        out[f'record:{label}/sinter/newest-backup'] = f'unreadable:{type(error).__name__}'
        return
    out[f'record:{label}/sinter/newest-backup'] = backups[-1].name if backups else ABSENT


def _digest_value(value: str) -> str:
    """An injected registry value kept only as a digest: a ready digest passes, anything else is hashed."""
    return value if _DIGEST.fullmatch(value) else _digest_bytes(value.encode('utf-8'))


def snapshot(roots: RealRoots, registry: Callable[[str], dict[str, str]], tasks: Callable[[], list[str]],
             managed: Callable[[], list[Path]]) -> dict[str, str]:
    """Key -> digest, size, mtime, type word or 'present'/'absent' (spec §5 Witness list; `~/.claude.json` excluded)."""
    out: dict[str, str] = {}
    for name in HASHED_FILES:
        out[f'hash:claude/{name}'] = _file_digest(roots.claude / name)
    out['hash:home/.gitconfig'] = _file_digest(roots.home / '.gitconfig')
    gemini_config = roots.gemini / 'config'
    if gemini_config.is_dir() or is_link(gemini_config):  # a folder (Antigravity's plugins): walk, no content
        _walk(out, 'tree', 'gemini/config', gemini_config, sizes_only=False)
    else:
        out['hash:gemini/config'] = _file_digest(gemini_config)
    for name in TREES:
        _walk(out, 'tree', f'claude/{name}', roots.claude / name, sizes_only=False)
    _records(out, 'claude', roots.claude)
    _records(out, 'gemini', roots.gemini)
    _names(out, 'local-sinter', roots.localappdata / 'sinter', typed=True)
    _names(out, 'vscode-extension', roots.vscode_extensions)
    for key in REGISTRY_KEYS:
        for name, value in registry(key).items():
            out[f'registry:{key}\\{name}'] = _digest_value(value)
    for name in tasks():
        out[f'task:{name}'] = PRESENT
    _walk(out, 'startup', 'Startup', roots.startup, sizes_only=False)
    _names(out, 'appdata', roots.appdata)
    _names(out, 'ssh', roots.home / '.ssh')
    _walk(out, 'projects', 'claude/projects', roots.claude / 'projects', sizes_only=True)
    for database in roots.sessions_dbs:
        try:
            out[f'sessions-db:{database.as_posix()}'] = f'size={database.stat().st_size}' if database.is_file() \
                else ABSENT
        except OSError as error:
            out[f'sessions-db:{database.as_posix()}'] = f'unreadable:{type(error).__name__}'
    for path in managed():
        out[f'managed:{Path(path).as_posix()}'] = PRESENT if Path(path).exists() else ABSENT
    return out


def _size(value: str | None) -> int | None:
    match = re.match(r'size=(\d+)', value or '')
    return int(match[1]) if match else None


def changes(before: Mapping[str, str], after: Mapping[str, str]) -> list[str]:
    """One line per changed key. Grow-only categories (GROW_ONLY): only a delete or a shrink counts."""
    lines = []
    for key in sorted(set(before) | set(after)):
        old, new = before.get(key), after.get(key)
        if old == new:
            continue
        if key.split(':', 1)[0] in GROW_ONLY:
            if old is None or old == ABSENT:
                continue  # appeared: growth
            old_size, new_size = _size(old), _size(new)
            if old_size is not None and new_size is not None and new_size >= old_size:
                continue
        lines.append(f'changed {key}: {old if old is not None else "missing"} -> '
                     f'{new if new is not None else "missing"}')
    return lines


def _system32(env: Mapping[str, str], name: str) -> str:
    system_root = env.get('SystemRoot') or env.get('SYSTEMROOT')
    if not system_root:
        raise WitnessError('SystemRoot not set: cannot find System32 tools')
    return ntpath.join(system_root, 'System32', name)


def _run_tool(argv: list[str]) -> str:
    ran = run_bounded(argv, timeout=TOOL_SECONDS)
    if ran is None or ran.code != 0:
        raise WitnessError(f'{ntpath.basename(argv[0])} {"did not finish" if ran is None else f"exited {ran.code}"}')
    return ran.out


def default_registry(key: str, *, platform: str = sys.platform,
                     env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Value name -> sha256 of its type and data (`reg.exe query KEY`, System32 by absolute path); off win32 {}.
    A failed query raises WitnessError: an unreadable key must not pass as unchanged."""
    if platform != 'win32':
        return {}
    out = _run_tool([_system32(os.environ if env is None else env, 'reg.exe'), 'query', key])
    values = {}
    for line in out.splitlines():
        match = _REG_VALUE.match(line.rstrip('\r'))
        if match:
            values[match[1]] = _digest_bytes(f'{match[2]}\0{match[3] or ""}'.encode('utf-8'))
    return values


def default_tasks(*, platform: str = sys.platform, env: Mapping[str, str] | None = None) -> list[str]:
    """Scheduled task names, sorted, once each (`schtasks.exe /query /fo csv /nh`, System32); off win32 []."""
    if platform != 'win32':
        return []
    out = _run_tool([_system32(os.environ if env is None else env, 'schtasks.exe'), '/query', '/fo', 'csv', '/nh'])
    return sorted({row[0] for row in csv.reader(io.StringIO(out)) if row and row[0]})


def default_managed() -> list[Path]:
    """Every managed settings file this system could have (managed_folders, managed_files): presence only."""
    return [path for folder in managed_folders() for path in managed_files(folder)]
