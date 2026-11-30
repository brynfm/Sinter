"""seen: when the user last looked at each session (j209), SEEN_FILE in the board folder. The claude-board extension
stamps the tab in front; `sessions.py seen` is the no-mod path. The board's finished-not-seen rule reads it.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sessions_base import (FILES_DIR, NOT_SET_UP, _parse_moment, process_state, Refusal, SEEN_FILE, SEEN_KEEP_DAYS,
                           State)
from sessions_directory import build_directory, find_caller
from sessions_resolve import resolve_session
from sessions_files import write_atomic


def _seen_path(project: Path) -> Path:
    return project / FILES_DIR / 'dashboard' / SEEN_FILE


def _raw_entries(project: Path) -> dict[str, str]:
    """SEEN_FILE's {id: ISO} entries as written; missing, unreadable or not an object = none (U1)."""
    try:
        data = json.loads(_seen_path(project).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return {key: value for key, value in data.items() if isinstance(value, str)} if isinstance(data, dict) else {}


def read_seen(project: Path) -> dict[str, datetime]:
    """Each session's last seen moment, by id; an entry whose stamp does not read is skipped."""
    moments = {key: _parse_moment(value) for key, value in _raw_entries(project).items()}
    return {key: moment for key, moment in moments.items() if moment is not None}


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def write_seen(project: Path, session_ids: Iterable[str], now: datetime) -> None:
    """Merge: read, stamp these ids now, drop entries older than SEEN_KEEP_DAYS, write whole (temp + replace)."""
    oldest = now - timedelta(days=SEEN_KEEP_DAYS)
    entries = {key: value for key, value in _raw_entries(project).items()
               if (moment := _parse_moment(value)) is not None and moment >= oldest}
    entries.update({session_id: _iso(now) for session_id in session_ids})
    write_atomic(_seen_path(project), json.dumps(entries))


def run_seen(root: Path, env: Mapping[str, str], now: datetime, target: str,
             state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`seen <session | all>` (U2 b): stamp it (or every running session) seen now; prints `Seen: <names>`."""
    caller = find_caller(root, env)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    directory = build_directory(root, env, now, state_of, caller=caller)
    if target.strip().casefold() == 'all':
        rows = [row for row in directory.running if not row.empty]
        if not rows:
            raise Refusal('No session is running here.')
        stamped = [(row.name or row.short_id, row.session_id) for row in rows]
    else:
        who = resolve_session(directory, target)
        stamped = [(who.name, who.session_id)]
    write_seen(caller.root, [session_id for _, session_id in stamped], now)
    print('Seen: ' + ', '.join(name for name, _ in stamped))
    return 0
