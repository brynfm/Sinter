"""The autonomous mode's store (j68, spec 2026-11-10 D1, D10): the project's switch (`settings` keys `mode`,
`dayStart`, `share`) and each autonomous project's share of the account's week in {claude}/sinter/shares.json.
Store and files only, no command: sessions_day (grant, the day roll) and sessions_advance read it, below the modules
that import sessions_handover. Part of sessions.py, one module per area (j207)."""
from __future__ import annotations

import json
import re
import sys
from collections.abc import Mapping
from pathlib import Path

import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import config_root, Refusal
from sessions_coordination import file_lock
from sessions_files import _reading, project_root, write_atomic
from sessions_state import state_dir

ATTENDED, AUTONOMOUS = 'attended', 'autonomous'
DEFAULT_DAY_START = '08:00'
_CLOCK = re.compile(r'(?:[01]\d|2[0-3]):[0-5]\d')


def read_mode(project: Path) -> str:
    """`autonomous` when the project's switch says so; else `attended` (never set, or damaged)."""
    with _reading(project) as conn:
        value = store.get_setting(conn, 'mode') if conn is not None else None
    return AUTONOMOUS if value == AUTONOMOUS else ATTENDED


PERMISSION_DENIAL = ('denied: this is an autonomous project and nobody is there to answer a permission prompt. Name this '
                     'step as denied in your report, then carry on with the rest of the task another way, or record it '
                     'with sessions.py ask if it cannot be done without the user.')
_ASKS_THE_USER = ('AskUserQuestion', 'ExitPlanMode')  # their prompt is the point of the tool: left to show


def _main_project(project: Path) -> Path:
    """An agent worktree's `.git` is a file `gitdir: <X>/.git/worktrees/<name>`: its main project <X> holds the mode (the
    sessions database is not in a worktree). Anything else, or unreadable or odd: the folder as found. No subprocess."""
    marker = project / '.git'
    try:
        if not marker.is_file():
            return project
        line = marker.read_text(encoding='utf-8').splitlines()[0]
        if not line.startswith('gitdir:'):
            return project
        git_dir = Path(project, line[len('gitdir:'):].strip())
        if git_dir.parent.name == 'worktrees' and git_dir.parent.parent.name == '.git' and git_dir.name:
            return git_dir.parent.parent.parent
    except (OSError, ValueError, IndexError):
        pass
    return project


def permission_denial(hook_text: str) -> str:
    """j123, `permission --hook`: the PermissionRequest deny JSON when the hook's `cwd` is in an autonomous project and
    the tool is not one that asks the user; else '' (the prompt shows). Any failure -> '': fail open."""
    try:
        asked = json.loads(hook_text)
        folder, tool = asked['cwd'], asked['tool_name']
        if not isinstance(folder, str) or not folder or not isinstance(tool, str) or tool in _ASKS_THE_USER:
            return ''
        if read_mode(_main_project(project_root(Path(folder)))) != AUTONOMOUS:
            return ''
        return json.dumps({'hookSpecificOutput': {'hookEventName': 'PermissionRequest', 'decision': {
            'behavior': 'deny', 'message': PERMISSION_DENIAL}}})
    except Exception:
        return ''


def read_day_start(project: Path) -> str:
    with _reading(project) as conn:
        value = store.get_setting(conn, 'dayStart') if conn is not None else None
    return value if isinstance(value, str) and _CLOCK.fullmatch(value) else DEFAULT_DAY_START


SHARES_LOCK = 'shares.json.lock'  # beside shares.json
SHARE_SPENT = ('This project used its share of the week ({share}%): nothing starts until the week turns or the share '
               'grows.')


def shares_path(env: Mapping[str, str]) -> Path:
    """{claude}/sinter/shares.json: project -> percent of the account's week (D10); Claude's config folder is the
    account's."""
    return state_dir(config_root(env)) / 'shares.json'


def share_key(project: Path) -> str:
    """A project's key in shares.json: its resolved path, case-folded on Windows (one folder, any case)."""
    key = str(project.resolve())
    return key.casefold() if sys.platform == 'win32' else key


def _valid_share(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 100


def read_share(project: Path) -> int | None:
    """The project's share of the week when it is autonomous and one is set (D10); else None. Its use against the
    share: sessions_day.past_share."""
    with _reading(project) as conn:
        mode = store.get_setting(conn, 'mode') if conn is not None else None
        share = store.get_setting(conn, 'share') if conn is not None else None
    return share if mode == AUTONOMOUS and isinstance(share, int) and _valid_share(share) else None


def _read_shares(path: Path) -> dict[str, int]:
    try:
        text = path.read_text(encoding='utf-8')
    except FileNotFoundError:
        return {}
    except OSError as error:
        raise Refusal(f'{path.as_posix()} cannot be read ({error}); run again in a moment.') from error
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if not isinstance(data, dict) or not all(_valid_share(value) for value in data.values()):
        raise Refusal(f"{path.as_posix()} is damaged: fix or delete it (it holds each autonomous project's share "
                      'of the week), then run again.')
    return data


def set_share_entry(env: Mapping[str, str], project: Path, percent: int | None) -> int | None:
    """Register the project's share in shares.json (`percent`), or delete its entry (None); refused when the shares
    would sum past 100. Entries whose folder is gone drop (T9-M4). Read-modify-write under a file lock; nothing
    written when nothing changes. Returns the entry it replaced."""
    path = shares_path(env)
    if percent is None and not path.exists():
        return None  # nothing to delete: no folder, lock or file made
    key = share_key(project)
    with file_lock(path.with_name(SHARES_LOCK), f'{path.as_posix()} is busy: run again in a moment.'):
        shares = _read_shares(path)
        # T9-M4: a project whose folder is gone holds nothing; its database keeps the share should it come back
        others = {name: value for name, value in shares.items() if name != key and Path(name).is_dir()}
        taken = sum(others.values())
        if percent is not None and taken + percent > 100:
            left = 100 - taken
            ways = (f'Lower a share, switch a project to attended, or run mode autonomous --share {left} or less'
                    if left >= 1 else 'Lower a share, or switch a project to attended')
            raise Refusal(f"A share of {percent}% would put this account's week past 100%: other projects hold "
                          + ', '.join(f'{name} {value}%' for name, value in sorted(others.items()))
                          + f' ({taken}% taken, {left}% left). {ways}.')
        changed = others if percent is None else {**others, key: percent}
        if changed != shares:
            write_atomic(path, json.dumps(changed, indent=2, sort_keys=True) + '\n')
    return shares.get(key)
