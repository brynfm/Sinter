"""`routes` (j347 D1): the two undocumented Claude Code routes Sinter opens sessions by, checked once per installed
version of the Claude Code VS Code extension. A = command `claude-vscode.editor.open` (sinter-extension reopen, open
all, bring forward); B = link `vscode://anthropic.claude-code/open?session=<id>` (restore). Facts:
docs/knowledge/vscode-session-actions-for-sinter-extension.md. Part of sessions.py, one module per area (j207)."""
from __future__ import annotations

import dataclasses
import json
import re
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path

from sessions_base import config_root
from sessions_files import write_atomic
from sessions_state import state_dir

OPEN_COMMAND = 'claude-vscode.editor.open'  # route A: package.json contributes.commands (2.1.337)
OPEN_PATH_MARKER = 'case"/open":'  # route B: extension.js URI handler's /open path (2.1.337, minified)
SESSION_PARAM_MARKER = '.get("session")'  # route B: /open reads the session query param (2.1.337, minified)
SESSION_PARAM_REACH = 300  # chars after OPEN_PATH_MARKER the session read must start in (2.1.337: well inside)
RECORD_NAME = 'claude-routes.json'  # in the Sinter state folder: {version, editorOpen, openLink, checkedAt}
_FOLDER = re.compile(r'anthropic\.claude-code-(\d+)\.(\d+)\.(\d+)(?:-[A-Za-z0-9_.-]+)?')
_LABELS = (('editorOpen', 'open command'), ('openLink', 'open link'))


@dataclasses.dataclass(frozen=True)
class Routes:
    version: str
    editor_open: bool
    open_link: bool
    checked_at: str

    def as_record(self) -> dict[str, object]:
        return {'version': self.version, 'editorOpen': self.editor_open, 'openLink': self.open_link,
                'checkedAt': self.checked_at}


@dataclasses.dataclass(frozen=True)
class Check:
    """What `current` found: the routes now (None: no extension) and the record it replaced (None: none or same)."""
    folder: Path
    routes: Routes | None
    previous: Routes | None


def extensions_folder(env: Mapping[str, str], home: Path) -> Path:
    """VS Code's extensions folder: VSCODE_EXTENSIONS when set, else <home>/.vscode/extensions."""
    given = env.get('VSCODE_EXTENSIONS')
    return Path(given) if given else home / '.vscode' / 'extensions'


def find_extension(env: Mapping[str, str], home: Path) -> tuple[str, Path] | None:
    """The newest installed Claude Code extension: (version, its folder); None when none."""
    folder = extensions_folder(env, home)
    try:
        entries = list(folder.iterdir())
    except OSError:
        return None
    found: list[tuple[tuple[int, int, int], Path]] = []
    for entry in entries:
        named = _FOLDER.fullmatch(entry.name)
        if named and entry.is_dir():
            found.append(((int(named[1]), int(named[2]), int(named[3])), entry))
    if not found:
        return None
    number, place = max(found, key=lambda pair: (pair[0], pair[1].name))
    return '.'.join(str(part) for part in number), place


def _lists_open_command(place: Path) -> bool:
    try:
        package = json.loads((place / 'package.json').read_text(encoding='utf-8'))
        commands = package['contributes']['commands']
        return any(isinstance(row, dict) and row.get('command') == OPEN_COMMAND for row in commands)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _handles_open_link(place: Path) -> bool:
    """extension.js holds the /open handler and reads `session` after it (one 3.8 MB read)."""
    try:
        text = (place / 'extension.js').read_text(encoding='utf-8', errors='replace')
    except OSError:
        return False
    start = text.find(OPEN_PATH_MARKER)
    return start >= 0 and text.find(SESSION_PARAM_MARKER, start, start + SESSION_PARAM_REACH + len(SESSION_PARAM_MARKER)) >= 0


def check_folder(version: str, place: Path, now: datetime) -> Routes:
    stamp = now.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    return Routes(version, _lists_open_command(place), _handles_open_link(place), stamp)


def record_path(env: Mapping[str, str]) -> Path:
    return state_dir(config_root(env)) / RECORD_NAME


def read_record(env: Mapping[str, str]) -> Routes | None:
    try:
        data = json.loads(record_path(env).read_text(encoding='utf-8'))
        routes = Routes(data['version'], data['editorOpen'], data['openLink'], data['checkedAt'])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    fields = (routes.version, routes.editor_open, routes.open_link, routes.checked_at)
    return routes if [type(value) for value in fields] == [str, bool, bool, str] else None


def current(env: Mapping[str, str], home: Path, now: datetime, fresh: bool = False, record: bool = True) -> Check:
    """The installed version's routes: the record when it names that version (and not `fresh`), else checked now and
    recorded. `previous` = the record a new check replaced."""
    folder = extensions_folder(env, home)
    found = find_extension(env, home)
    if found is None:
        return Check(folder, None, None)
    version, place = found
    old = read_record(env)
    if old is not None and old.version == version and not fresh:
        return Check(folder, old, None)
    routes = check_folder(version, place, now)
    if record:  # j347 M4: a dry run checks, never records
        write_atomic(record_path(env), json.dumps(routes.as_record()) + '\n')
    return Check(folder, routes, old)


def changes(routes: Routes, previous: Routes | None) -> list[str]:
    """Each route that flipped versus the record: `open link ok -> GONE`."""
    if previous is None:
        return []
    now, before = routes.as_record(), previous.as_record()
    return [f'{label} {_word(before[key])} -> {_word(now[key])}' for key, label in _LABELS if now[key] != before[key]]


def _word(ok: object) -> str:
    return 'ok' if ok else 'GONE'


def run_routes(env: Mapping[str, str], home: Path, now: datetime, fresh: bool, as_json: bool) -> int:
    """`routes [--fresh] [--json]`: exit 0 both routes there, 1 any GONE, 3 no extension found."""
    check = current(env, home, now, fresh)
    routes = check.routes
    if routes is None:
        line = f'No Claude Code extension found in {check.folder.as_posix()}'
        print(json.dumps({'version': None, 'error': line}) if as_json else line)
        return 3
    flipped = changes(routes, check.previous)
    if as_json:
        previous = check.previous.version if check.previous is not None else None
        print(json.dumps({**routes.as_record(), 'previous': previous, 'changed': flipped}))
    else:
        print(f'Claude Code {routes.version}: open command {_word(routes.editor_open)}, '
              f'open link {_word(routes.open_link)}')
        if flipped:
            print(f'changed since {check.previous.version if check.previous else "?"}: {", ".join(flipped)}')
    return 0 if routes.editor_open and routes.open_link else 1
