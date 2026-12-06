"""sinter.py doctor's `memory` key (j194 D6): Claude Code auto memory for the working project, read only.

Says whether memory is on, which layer decides (highest first: env disable/force, CLAUDE_MDS, managed settings with
the last drop-in winning, project local, project, user, default on), its folder, and whether that folder (or its
nearest existing parent) is writable. Creates nothing; never reads ~/.claude.json or any credential or login file.
Facts: docs/knowledge/claude-code-auto-memory.md (owner-only)."""
import json
import os
import re
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Any

from sinterlib import config
from sinterlib.config import posix

if TYPE_CHECKING:
    from sinterlib.doctor import Probes

DISABLE_AUTO_MEMORY = 'CLAUDE_CODE_DISABLE_AUTO_MEMORY'  # 1 off, 0 forces on over every setting
DISABLE_CLAUDE_MDS = 'CLAUDE_CODE_DISABLE_CLAUDE_MDS'  # no CLAUDE.md loaded, auto memory included
PROJECT_DIR_NAME = 'CLAUDE_CODE_PROJECT_DIR_NAME'  # names the folder under <config>/projects
ENABLED_KEY = 'autoMemoryEnabled'
DIRECTORY_KEY = 'autoMemoryDirectory'  # managed, project local and user settings only: shared project settings never
NOT_CHECKED = 'not checked here'  # config dir absent or read-only: sandbox, cloud
# Doctor cannot see how a session started, so this cause is always named.
KNOWN_LIMIT = 'note: memory is off in background sessions and in sessions another session started'
TRUE_WORDS = frozenset({'1', 'true', 'yes', 'on'})
FALSE_WORDS = frozenset({'0', 'false', 'no', 'off'})


def project_key(root: PurePath) -> str:
    """The project's folder name under <config>/projects: every character but a letter or digit as '-'. Same rule as
    sessions' project_key_of (a test compares them; sinterlib never imports sessions code)."""
    return re.sub(r'[^A-Za-z0-9]', '-', str(root))


def main_tree(root: Path) -> Path:
    """A linked worktree's main tree (its `.git` file's gitdir, that folder's commondir): it shares the main repo's
    memory. Any other folder as given. Same walk as sessions' main_tree."""
    try:
        line = (root / '.git').read_text(encoding='utf-8').strip() if (root / '.git').is_file() else ''
        if not line.startswith('gitdir:'):
            return root
        admin = root / line.removeprefix('gitdir:').strip()  # absolute, or relative to the worktree
        common = Path(os.path.normpath(admin / (admin / 'commondir').read_text(encoding='utf-8').strip()))
    except OSError:
        return root  # no commondir: a submodule's or a repository's own gitdir
    return common.parent if common.name == '.git' else root


def _exists(path: Path) -> bool:
    """exists() that never raises: a folder without search permission (EACCES) reads as absent."""
    try:
        return path.exists()
    except OSError:
        return False


def project_of(cwd: Path) -> Path:
    """The git root at or above cwd (nearest `.git`, folder or file), a worktree's main tree; no git: cwd itself."""
    folder = Path(os.path.abspath(cwd))
    for candidate in (folder, *folder.parents):
        if _exists(candidate / '.git'):
            return main_tree(candidate)
    return folder


def _read_settings(path: Path, skipped: list[str]) -> dict | None:
    """A settings file as a dict; None when absent. One that does not read or parse as an object goes in skipped."""
    if not _exists(path):
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        skipped.append(posix(path))
        return None
    return data


def _word(value: bool) -> str:
    return 'true' if value else 'false'


def _last_managed(managed: list[tuple[Path, dict]], key: str, kind: type) -> tuple[Path, Any] | None:
    """The last managed file (managed-settings.json, then drop-ins in order) setting key to a value of kind."""
    found = None
    for path, data in managed:
        value = data.get(key)
        if isinstance(value, kind) and (kind is not str or value):
            found = (path, value)
    return found


def _enabled(env, managed, local, shared, user) -> tuple[bool, str]:
    """(on, the deciding layer and its value)."""
    raw = env.get(DISABLE_AUTO_MEMORY, '').strip()
    if raw.lower() in TRUE_WORDS:
        return False, f'env {DISABLE_AUTO_MEMORY}={raw}'
    if raw.lower() in FALSE_WORDS:
        return True, f'env {DISABLE_AUTO_MEMORY}={raw} (forced on)'
    raw = env.get(DISABLE_CLAUDE_MDS, '').strip()
    if raw.lower() in TRUE_WORDS:
        return False, f'env {DISABLE_CLAUDE_MDS}={raw} (no CLAUDE.md or memory loaded)'
    found = _last_managed(managed, ENABLED_KEY, bool)
    if found:
        return found[1], f'managed settings {ENABLED_KEY} {_word(found[1])} ({posix(found[0])})'
    for label, data in (('project local settings', local), ('project settings', shared), ('user settings', user)):
        if data is not None and isinstance(data.get(ENABLED_KEY), bool):
            return data[ENABLED_KEY], f'{label} {ENABLED_KEY} {_word(data[ENABLED_KEY])}'
    return True, 'default on'


def _expand(value: str, home: Path, project: Path) -> Path:
    """`~` -> the home doctor surveys; a relative path -> under the project."""
    if value[:1] == '~' and value[1:2] in ('', '/', os.sep):
        return home / value[2:] if len(value) > 2 else home
    path = Path(value)
    return path if path.is_absolute() else project / path


def _folder(probes: 'Probes', claude: Path, project: Path, managed, local, user) -> Path:
    found = _last_managed(managed, DIRECTORY_KEY, str)
    if found:
        return _expand(found[1], probes.home, project)
    for data in (local, user):
        value = data.get(DIRECTORY_KEY) if data is not None else None
        if isinstance(value, str) and value:
            return _expand(value, probes.home, project)
    return claude / 'projects' / (probes.env.get(PROJECT_DIR_NAME) or project_key(project)) / 'memory'


def _nearest_existing(path: Path) -> Path | None:
    for candidate in (path, *path.parents):
        if _exists(candidate):
            return candidate
    return None


def _not_checked(reason: str) -> dict:
    return {'enabled': None, 'why': f'{reason}; {KNOWN_LIMIT}', 'folder': None, 'writable': None}


def memory_state(probes: 'Probes', claude: Path) -> dict:
    """{'enabled': bool | None, 'why': str, 'folder': str | None, 'writable': bool | None}."""
    if not _exists(claude) or not claude.is_dir() or not os.access(claude, os.W_OK):
        return _not_checked(NOT_CHECKED)
    try:
        project = project_of(probes.cwd())
    except OSError:  # working folder deleted or unreadable
        return _not_checked(f'{NOT_CHECKED}: working folder unreadable')
    skipped: list[str] = []
    managed = []
    for managed_folder in config.managed_folders():
        try:
            files = config.managed_files(managed_folder)
        except OSError:  # drop-in folder unlistable
            skipped.append(posix(managed_folder))
            continue
        for path in files:
            data = _read_settings(path, skipped)
            if data is not None:
                managed.append((path, data))
    local = _read_settings(project / '.claude' / 'settings.local.json', skipped)
    shared = _read_settings(project / '.claude' / 'settings.json', skipped)
    user = _read_settings(claude / 'settings.json', skipped)
    enabled, decider = _enabled(probes.env, managed, local, shared, user)
    folder = _folder(probes, claude, project, managed, local, user)
    nearest = _nearest_existing(folder)
    writable = None if nearest is None else nearest.is_dir() and os.access(nearest, os.W_OK)
    parts = [decider, *(['skipped unreadable ' + ', '.join(skipped)] if skipped else []), KNOWN_LIMIT]
    return {'enabled': enabled, 'why': '; '.join(parts), 'folder': posix(folder), 'writable': writable}
