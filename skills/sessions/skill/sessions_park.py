"""Parks (j55 D1): data only. A parked session is never ready, nudged, placed or granted until lifted or lapsed.
Stored in the coordinator's record, `data['parks']`, keyed as the queue is (park_key). Commands: sessions_day.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from datetime import datetime
from typing import TYPE_CHECKING

from sessions_base import _parse_stamp, SESSION_ID, _stamp, _text
from sessions_coordination import CoordinatorRecord
from sessions_files import SessionFile
from sessions_when import when_text

if TYPE_CHECKING:  # annotations only
    from sessions_directory import Directory

PARK_BY = ('coordinator', 'self')


@dataclasses.dataclass(frozen=True)
class Park:
    by: str  # PARK_BY: the coordinator's park only the coordinator lifts
    since: datetime
    until: datetime | None  # None: until lifted; past it, no park for any reader (no write needed)
    reason: str


def park_key(session_id: str, file: SessionFile | None) -> str:
    """Where a session's park (and queue) is kept: its file's id, which follows it through every /clear (its former
    ids); a running id it has not written under yet does not (review F1)."""
    return file.session_id if file is not None else session_id


def _park(item: object) -> Park | None:
    """A park as the record holds it; None when damaged."""
    if not isinstance(item, Mapping) or item.get('by') not in PARK_BY:
        return None
    since, until_text = _parse_stamp(_text(item.get('since'))), item.get('until')
    until = _parse_stamp(until_text) if isinstance(until_text, str) else None
    reason = _text(item.get('reason'))
    if since is None or not reason or (until_text is not None and until is None):
        return None
    return Park(by=str(item['by']), since=since, until=until, reason=reason)


def _live(park: Park, now: datetime) -> bool:
    return park.until is None or now < park.until


def parks_data(coordinator: CoordinatorRecord | None, now: datetime) -> dict[str, dict]:
    """The record's parks as stored, lapsed and damaged ones dropped: what a park write keeps."""
    raw = coordinator.data.get('parks') if coordinator is not None else None
    return {key: dict(value) for key, value in (raw.items() if isinstance(raw, dict) else ())
            if isinstance(key, str) and SESSION_ID.fullmatch(key) and (park := _park(value)) is not None
            and _live(park, now)}


def parks(coordinator: CoordinatorRecord | None, now: datetime) -> dict[str, Park]:
    """Every park standing at `now`, by park key; lapsed ones excluded."""
    return {key: park for key, value in parks_data(coordinator, now).items() if (park := _park(value)) is not None}


def park_found(coordinator: CoordinatorRecord | None, session_id: str, file: SessionFile | None,
               now: datetime) -> tuple[str, Park] | None:
    """A session's park and the key it is kept under, looked up under every id it has had (as _queued_of)."""
    standing = parks(coordinator, now)
    ids = [session_id, *((file.session_id, *file.former_ids) if file is not None else ())]
    return next(((key, standing[key]) for key in ids if key in standing), None)


def park_of(coordinator: CoordinatorRecord | None, session_id: str, file: SessionFile | None, now: datetime) -> Park | None:
    """A session's park at `now`, or None."""
    found = park_found(coordinator, session_id, file, now)
    return found[1] if found is not None else None


def _park_lines(coordinator: CoordinatorRecord, directory: Directory, now: datetime) -> list[str]:
    """Each standing park as one line, a closed session's marked."""
    standing, stored = parks(coordinator, now), parks_data(coordinator, now)
    names = {}
    for row in directory.running:
        found = park_found(coordinator, row.session_id, directory.files.get(row.session_id), now)
        if found is not None:
            names[found[0]] = row.name or row.short_id
    return [f'{names.get(key) or _text(stored[key].get("name")) or key[:8]}: by {park.by} since '
            f'{when_text(_stamp(park.since), now)}'
            + (f', until {when_text(_stamp(park.until), now)}' if park.until is not None else '')
            + f': {park.reason}' + ('' if key in names else ' (closed)') for key, park in standing.items()]


def _list_parks(coordinator: CoordinatorRecord, directory: Directory, now: datetime) -> int:
    """`park` bare: each standing park, a closed session's marked."""
    lines = _park_lines(coordinator, directory, now)
    print('\n'.join(lines) if lines else 'No session is parked.')
    return 0
