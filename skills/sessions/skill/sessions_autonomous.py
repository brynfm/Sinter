"""`mode` (j68, spec 2026-11-10 D1, D2): autonomous project mode, switched from the user's own terminal only. The switch
lives in the project's database (`settings` keys `mode`, `dayStart`, `share`); absent = attended, which changes nothing.
Part of sessions.py, one module per area (j207)."""
from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import Refusal
from sessions_files import _reading, _writing
from sessions_directory import find_caller, _terminal_caller

ATTENDED, AUTONOMOUS = 'attended', 'autonomous'
DEFAULT_DAY_START = '08:00'
_CLOCK = re.compile(r'(?:[01]\d|2[0-3]):[0-5]\d')


def read_mode(project: Path) -> str:
    """`autonomous` when the project's switch says so; else `attended` (never set, or damaged)."""
    with _reading(project) as conn:
        value = store.get_setting(conn, 'mode') if conn is not None else None
    return AUTONOMOUS if value == AUTONOMOUS else ATTENDED


def read_day_start(project: Path) -> str:
    with _reading(project) as conn:
        value = store.get_setting(conn, 'dayStart') if conn is not None else None
    return value if isinstance(value, str) and _CLOCK.fullmatch(value) else DEFAULT_DAY_START


def run_mode(root: Path, env: Mapping[str, str], now: datetime, action: str | None, share: int | None,
             start: str | None, rewrite: bool) -> int:
    """Show the mode (any caller), or switch it (the terminal only). `rewrite`: the CLAUDE.md section, a later task."""
    if action is None:
        if share is not None or start is not None or rewrite:
            raise Refusal('--share, --start and --rewrite go with mode autonomous.')
        print(f'mode: {read_mode(find_caller(root, env, need_records=False).root)}')
        return 0
    project = _terminal_caller(root, env)
    if action == ATTENDED:
        if share is not None or start is not None or rewrite:
            raise Refusal('mode attended takes no --share, --start or --rewrite.')
        with _writing(project) as conn:
            store.set_setting(conn, 'mode', ATTENDED)
        print(f'mode: {ATTENDED}')
        return 0
    if start is not None and not _CLOCK.fullmatch(start):
        raise Refusal(f'--start is a time of day, HH:MM from 00:00 to 23:59 (got {start}).')
    if share is not None and not 1 <= share <= 100:
        raise Refusal(f'--share is a percent of the account\'s week, 1 to 100 (got {share}).')
    with _writing(project) as conn:
        store.set_setting(conn, 'mode', AUTONOMOUS)
        if start is not None:
            store.set_setting(conn, 'dayStart', start)
        if share is not None:
            store.set_setting(conn, 'share', share)
    print(f'mode: {AUTONOMOUS}')
    return 0
