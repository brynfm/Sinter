"""The sandbox default for private Pi runs (j277 T19; decisions d178, d181; spec D22/D23): shipped before the Linux
sandbox probe (job j447). Untested under the sandbox -> `pi run --private` refused whenever the sandbox may be on. No
terminal route: pi run needs a session caller."""
from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path

import sessions_setup
from sessions_base import Refusal, config_root

PLATFORM = sys.platform  # the seam tests replace (refuse_sandboxed reads it per call)
SANDBOX_MARKER = 'SANDBOX_RUNTIME'  # set in Claude Code's sandboxed Bash (T1 spike (d); sessions_check reads it too)
SANDBOXED = ('private runs are not available from a sandboxed session yet: Sinter has not tested them under the sandbox '
             '(probe j447)')
DROP_INS = 'managed-settings.d'  # sessions_setup.managed_files' drop-in folder


def managed_scope_files(root: Path) -> list[Path]:
    """Every managed settings file: each managed folder's file and drop-ins, then the server-managed cache in the
    config root `root`. A drop-in folder present but not listable raises OSError (Path.glob would swallow it)."""
    files: list[Path] = []
    for folder in sessions_setup.managed_folders():
        files.append(folder / 'managed-settings.json')
        drop_ins = folder / DROP_INS
        try:
            entries = os.scandir(drop_ins)
        except FileNotFoundError:
            # A dangling link is present but unreadable. Only a genuinely missing directory is neutral.
            try:
                drop_ins.lstat()
            except FileNotFoundError:
                continue
            raise
        with entries:
            files.extend(sorted(Path(entry.path) for entry in entries
                                if not entry.name.startswith('.') and Path(entry.name).match('*.json')))
    return [*files, root / sessions_setup.REMOTE_SETTINGS]


def _scope_files(env: Mapping[str, str], project: Path) -> list[Path]:
    """Every settings file that can set `sandbox.enabled`: the managed ones, the user's, the project's shared and
    local files."""
    root = config_root(env)
    return [*managed_scope_files(root), root / 'settings.json', project / '.claude' / 'settings.json',
            project / '.claude' / 'settings.local.json']


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Conflicting keys make the effective sandbox setting ambiguous."""
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Duplicate setting')
    return result


def _invalid_constant(value: str) -> None:
    """The JSON decoder otherwise permits NaN and signed infinity anywhere in a settings file."""
    raise ValueError('Invalid JSON number')


def _enabled_in(path: Path) -> bool:
    """Missing settings are neutral. Unreadable files or ambiguous sandbox settings count as on."""
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    try:
        data = json.loads(path.read_bytes().decode('utf-8'), object_pairs_hook=_unique_object,
                          parse_constant=_invalid_constant)
    except (OSError, ValueError, RecursionError):
        return True
    if not isinstance(data, dict):
        return True
    sandbox = data.get('sandbox', {})
    return not isinstance(sandbox, dict) or sandbox.get('enabled', False) is not False


def sandbox_on(env: Mapping[str, str], project: Path, platform: str = sys.platform) -> bool:
    """Whether a session here may run its Bash sandboxed. Windows: never (no sandbox there). Else T1's marker set,
    or `sandbox.enabled` true (or a scope file unreadable) in any scope."""
    if platform == 'win32':
        return False
    if env.get(SANDBOX_MARKER, '') not in ('', '0'):
        return True
    try:
        files = _scope_files(env, project)
    except OSError:  # a managed drop-in folder present but not listable (or a file in its place)
        return True
    return any(_enabled_in(path) for path in files)


def refuse_sandboxed(env: Mapping[str, str], project: Path) -> None:
    """`pi run --private`: sandbox on -> refused with SANDBOXED, whoever calls (d181)."""
    if sandbox_on(env, project, PLATFORM):
        raise Refusal(SANDBOXED)
