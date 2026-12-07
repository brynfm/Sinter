"""Witness (spec install-from-link §5, I1; plan Task 12): the REAL machine's Claude setup before and after a rehearsal;
any difference = an escape from confinement = FAIL.

Values are digests, sizes, mtimes, type words or names only: never raw file or registry content (HKCU\\Environment can
hold secrets). Never opened, hashed, stat'ed or listed (any case): names starting `.claude.json` (live sessions write
it and its backups), `.credentials.json`, `*.key`, `private-names.local.txt`; login records kept out by scope:
`%LOCALAPPDATA%\\sinter\\` is listed one level, names and types only (pi's agent folders hold logins). Links and
junctions: never followed, value `link:` + digest of the target path (a retarget = a change). Missing file or folder
-> 'absent'; an unlistable folder -> 'unreadable:<error>' under its key; never an exception.
Registry, task list and managed-settings list are injected (tests fake them on any host).
Residual: projects/ is grow-only, so an appended note there (projects/*/memory/*.md included) passes.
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
from sinterlib import config, packs, plan
from sinterlib.config import is_link, managed_files, managed_folders
from sinterlib.process import run_bounded

ABSENT = 'absent'
PRESENT = 'present'
DIRECTORY = 'dir'
LINK_PREFIX = 'link:'
DIGEST_PREFIX = 'sha256:'
GROW_ONLY = ('projects', 'sessions-db')  # live sessions append: FAIL on delete or shrink only
HASHED_FILES = ('settings.json', 'settings.local.json', 'CLAUDE.md', 'plugins/known_marketplaces.json',
                'plugins/installed_plugins.json')
TREES = ('skills', 'hooks', 'agents', 'rules', 'commands', 'output-styles')  # under the claude root: names, sizes, mtimes
REGISTRY_KEYS = (r'HKCU\Software\Microsoft\Windows NT\CurrentVersion\Fonts', r'HKCU\Environment',
                 r'HKCU\Software\Microsoft\Windows\CurrentVersion\Run')
REGISTRY_ROOTS = {'HKCU': 'HKEY_CURRENT_USER'}  # winreg attribute per root; nothing outside the user's hive
REGISTRY_KEY_ABSENT = '<key absent>'  # default_registry's one entry for a missing key (value ABSENT)
EXCLUDED_NAMES = frozenset({'.credentials.json', 'private-names.local.txt'})  # compared casefolded
EXCLUDED_PREFIXES = ('.claude.json',)  # .claude.json, .claude.json.backup, ...
EXCLUDED_SUFFIXES = ('.key',)  # ~/.claude/sessions/*.key; skipped wherever a walk meets one
TOOL_SECONDS = 60.0
_DIGEST = re.compile(r'sha256:[0-9a-f]{64}')


class WitnessError(RuntimeError):
    """The witness cannot see the machine (no home variable, a registry or System32 tool failure): never report it
    unchanged."""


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


def record_files(data: Path) -> tuple[str, ...]:
    """The install record files sinterlib writes in <data>/sinter/, named by their sources."""
    return (plan.record_path(data).name, config.local_list(data).name, config.OWN_RULES_FILE,
            packs.stamp_path(data).name)


def _excluded(name: str) -> bool:
    folded = name.casefold()
    return folded in EXCLUDED_NAMES or folded.startswith(EXCLUDED_PREFIXES) or folded.endswith(EXCLUDED_SUFFIXES)


def _digest_bytes(data: bytes) -> str:
    return DIGEST_PREFIX + hashlib.sha256(data).hexdigest()


def _error(error: OSError) -> str:
    return f'unreadable:{type(error).__name__}'


def _link_value(path: Path) -> str:
    """`link:` + digest of the link's target path; the target is never opened or listed."""
    try:
        return LINK_PREFIX + _digest_bytes(os.fsencode(os.readlink(path)))
    except OSError as error:
        return LINK_PREFIX + _error(error)


def _file_digest(path: Path) -> str:
    """sha256 of a file's bytes; a link's target digest (never read through); 'absent', 'dir' or 'unreadable:<error>'."""
    if _excluded(path.name):
        return ABSENT
    if is_link(path):
        return _link_value(path)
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
        return _error(error)


def _root_state(path: Path) -> str:
    if is_link(path):
        return _link_value(path)
    if path.is_dir():
        return DIRECTORY
    return 'not-a-dir' if path.exists() else ABSENT


def _scan(folder: Path) -> tuple[list[os.DirEntry], str | None]:
    """(entries minus excluded names, by name; None) or ([], 'unreadable:<error>')."""
    try:
        with os.scandir(folder) as found:
            return sorted((entry for entry in found if not _excluded(entry.name)), key=lambda entry: entry.name), None
    except OSError as error:
        return [], _error(error)


def _walk(out: dict[str, str], category: str, label: str, root: Path, sizes_only: bool) -> None:
    """`<category>:<label>` = root state; each entry below: files 'size=N mtime=M' (or 'size=N'), folders 'dir', links
    and junctions their target digest (never followed); an unlistable folder's own key 'unreadable:<error>'."""
    out[f'{category}:{label}'] = state = _root_state(root)
    if state != DIRECTORY:
        return
    pending = [(root, label)]
    while pending:
        folder, folder_label = pending.pop()
        entries, failed = _scan(folder)
        if failed:
            out[f'{category}:{folder_label}'] = failed
            continue
        for entry in entries:
            key = f'{category}:{folder_label}/{entry.name}'
            path = Path(entry.path)
            try:
                if entry.is_symlink() or is_link(path):
                    out[key] = _link_value(path)
                elif entry.is_dir(follow_symlinks=False):
                    out[key] = DIRECTORY
                    pending.append((path, f'{folder_label}/{entry.name}'))
                else:
                    info = entry.stat(follow_symlinks=False)
                    out[key] = f'size={info.st_size}' if sizes_only else \
                        f'size={info.st_size} mtime={info.st_mtime_ns}'
            except OSError as error:
                out[key] = _error(error)


def _names(out: dict[str, str], category: str, folder: Path, typed: bool = False) -> None:
    """Top-level names only (no stat, no open): `<category>` = root state (or 'unreadable:<error>');
    `<category>:<name>` = 'present', or with `typed` its type word / link target digest."""
    out[category] = state = _root_state(folder)
    if state != DIRECTORY:
        return
    entries, failed = _scan(folder)
    if failed:
        out[category] = failed
        return
    for entry in entries:
        key = f'{category}:{entry.name}'
        if not typed:
            out[key] = PRESENT
            continue
        try:
            out[key] = _link_value(Path(entry.path)) if entry.is_symlink() or is_link(Path(entry.path)) else \
                DIRECTORY if entry.is_dir(follow_symlinks=False) else 'file'
        except OSError as error:
            out[key] = _error(error)


def _records(out: dict[str, str], label: str, data: Path) -> None:
    """The install record files sinterlib writes in <data>/sinter/ + the newest backup folder's name; nothing else
    there (handoffs/ and the rest: live sessions write them)."""
    folder = plan.record_path(data).parent  # sinterlib's own record folder: one source
    for name in record_files(data):
        out[f'record:{label}/sinter/{name}'] = _file_digest(folder / name)
    try:
        backups = applying.backup_folders(data)
    except OSError as error:
        out[f'record:{label}/sinter/newest-backup'] = _error(error)
        return
    out[f'record:{label}/sinter/newest-backup'] = backups[-1].name if backups else ABSENT


def _digest_value(value: str) -> str:
    """An injected registry value kept only as a digest: a ready digest or ABSENT passes, anything else is hashed."""
    return value if value == ABSENT or _DIGEST.fullmatch(value) else _digest_bytes(value.encode('utf-8'))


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
    _names(out, 'claude-top', roots.claude)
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
    _names(out, 'home', roots.home)
    _names(out, 'appdata', roots.appdata)
    _names(out, 'ssh', roots.home / '.ssh')
    _walk(out, 'projects', 'claude/projects', roots.claude / 'projects', sizes_only=True)
    for database in roots.sessions_dbs:
        try:
            out[f'sessions-db:{database.as_posix()}'] = f'size={database.stat().st_size}' if database.is_file() \
                else ABSENT
        except OSError as error:
            out[f'sessions-db:{database.as_posix()}'] = _error(error)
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


def default_registry(key: str, *, platform: str = sys.platform) -> dict[str, str]:
    """Value name -> sha256 of its type and repr(data) (stdlib winreg, HKCU only); a missing key ->
    {REGISTRY_KEY_ABSENT: ABSENT}; off win32 {}. Any other failure raises WitnessError: an unreadable key must not pass
    as unchanged."""
    if platform != 'win32':
        return {}
    import winreg  # Windows-only stdlib module
    root_name, _, sub_key = key.partition('\\')
    if root_name not in REGISTRY_ROOTS:
        raise WitnessError(f'{root_name}: only the user hive is witnessed')
    values = {}
    try:
        with winreg.OpenKey(getattr(winreg, REGISTRY_ROOTS[root_name]), sub_key) as handle:
            for index in range(winreg.QueryInfoKey(handle)[1]):
                name, data, kind = winreg.EnumValue(handle, index)
                values[name] = _digest_bytes(f'{kind}\0{data!r}'.encode('utf-8', 'surrogatepass'))
    except FileNotFoundError:
        return {REGISTRY_KEY_ABSENT: ABSENT}
    except OSError as error:
        raise WitnessError(f'{key}: {type(error).__name__}') from None
    return values


def _system32(env: Mapping[str, str], name: str) -> str:
    system_root = env.get('SystemRoot') or env.get('SYSTEMROOT')
    if not system_root:
        raise WitnessError('SystemRoot not set: cannot find System32 tools')
    return ntpath.join(system_root, 'System32', name)


def default_tasks(*, platform: str = sys.platform, env: Mapping[str, str] | None = None) -> list[str]:
    """Scheduled task names, sorted, once each (`schtasks.exe /query /fo csv /nh`, System32); off win32 []."""
    if platform != 'win32':
        return []
    argv = [_system32(os.environ if env is None else env, 'schtasks.exe'), '/query', '/fo', 'csv', '/nh']
    ran = run_bounded(argv, timeout=TOOL_SECONDS)
    if ran is None or ran.code != 0:
        raise WitnessError(f'schtasks.exe {"did not finish" if ran is None else f"exited {ran.code}"}')
    return sorted({row[0] for row in csv.reader(io.StringIO(ran.out)) if row and row[0]})


def default_managed() -> list[Path]:
    """Every managed settings file this system could have (managed_folders, managed_files): presence only."""
    return [path for folder in managed_folders() for path in managed_files(folder)]
