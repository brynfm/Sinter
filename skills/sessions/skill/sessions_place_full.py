"""place-full (j791 T1, j786 step 0): how long every coordinator place was full while a plan item waited for one.

`advance` notes each run; a gap past GAP_MINUTES between two notes starts a new interval, never bridges it (a project
without the coordinator mod measures only while advance runs). State: FILES_DIR/place-full.json
{since, read, intervals: [[started, last_seen, places], ...]} as UTC stamps. Notes never raise: a failed write loses
one tick of the measurement, never an advance."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from sessions_base import FILES_DIR, _parse_stamp, _stamp
from sessions_files import write_atomic

FILE_NAME = 'place-full.json'
GAP_MINUTES = 10
REPORT_DAYS = 7
KEEP_DAYS = 35  # intervals older than this are dropped on write


def _path(project: Path) -> Path:
    return project / FILES_DIR / FILE_NAME


def _load(project: Path) -> dict | None:
    """The state file as a dict; None when missing or unreadable."""
    try:
        data = json.loads(_path(project).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _moment(value: object) -> datetime | None:
    return _parse_stamp(value) if isinstance(value, str) else None


def _intervals(data: dict) -> list[tuple[datetime, datetime, int]]:
    found = []
    for row in data.get('intervals') or []:
        if isinstance(row, list) and len(row) == 3 and isinstance(row[2], int):
            begin, last = _moment(row[0]), _moment(row[1])
            if begin is not None and last is not None:
                found.append((begin, last, row[2]))
    return found


def _save(project: Path, data: dict, now: datetime) -> None:
    keep = now - timedelta(days=KEEP_DAYS)
    data['intervals'] = [[_stamp(begin), _stamp(last), places] for begin, last, places in _intervals(data)
                         if last >= keep]
    write_atomic(_path(project), json.dumps(data))


def note(project: Path, filling: bool, full: bool, places: int, now: datetime) -> None:
    """One advance run: `filling` (the day is open and running) starts the measurement; `full` (every place held and a
    pending item blocked by that alone) extends the newest interval when the last note is within GAP_MINUTES, else
    opens a new one. Any OS or JSON error is swallowed."""
    try:
        if not filling and not full:
            return
        data = _load(project) or {}
        changed = False
        if filling and _moment(data.get('since')) is None:
            data['since'], changed = _stamp(now), True
        if full:
            rows = _intervals(data)
            if rows and timedelta(0) <= now - rows[-1][1] <= timedelta(minutes=GAP_MINUTES):
                begin, _, peak = rows[-1]
                rows[-1] = (begin, now, max(peak, places))
            else:
                rows.append((now, now, places))
            data['intervals'] = [[_stamp(begin), _stamp(last), count] for begin, last, count in rows]
            changed = True
        if changed:
            _save(project, data, now)
    except (OSError, ValueError, TypeError):
        return


def since(project: Path) -> datetime | None:
    """When the measurement began (the first filling note); None without a readable file or before it."""
    data = _load(project)
    return None if data is None else _moment(data.get('since'))


def minutes(project: Path, begin: datetime, end: datetime) -> float | None:
    """Minutes of full places inside the window (each interval's last_seen - started, clipped); None without a
    readable file."""
    data = _load(project)
    if data is None:
        return None
    total = timedelta(0)
    for started, last, _ in _intervals(data):
        total += max(timedelta(0), min(last, end) - max(started, begin))
    return total.total_seconds() / 60


def brief_line(project: Path, now: datetime) -> str | None:
    """The coordinator's brief line: once a week of measurement exists and the last report was not read this week."""
    data = _load(project)
    if data is None:
        return None
    since, read = _moment(data.get('since')), _moment(data.get('read'))
    window = timedelta(days=REPORT_DAYS)
    if since is None or now - since < window or (read is not None and now - read < window):
        return None
    full = minutes(project, now - window, now) or 0
    return (f'Places full {round(full)} min in {REPORT_DAYS} days while a job waited: sessions.py speed --roles, then '
            'place-full --read (j786 step 0)')


def run_place_full(project: Path, now: datetime, read: bool) -> int:
    """`place-full [--read]`: the last REPORT_DAYS' full minutes; --read marks the report read (silences the brief
    line for REPORT_DAYS)."""
    data = _load(project)
    if read:
        data = data or {}
        data['read'] = _stamp(now)
        try:
            _save(project, data, now)
        except OSError as error:
            print(f'place-full: the mark was not written ({error.strerror or error}).')
            return 1
    full = minutes(project, now - timedelta(days=REPORT_DAYS), now)
    shown = 'no measurement yet' if full is None else f'{round(full)} min full in {REPORT_DAYS} days'
    print(f'Places {shown}' + ('; marked read.' if read else '.'))
    return 0
