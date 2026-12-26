"""`here`'s own line, apart from the board that shows it too: the mod asks it after every turn. Part of
sessions.py, one module per area."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sessions_when import when_text
from sessions_base import _cut, HERE_PART_MAX, _stamp, _stuck_kind
from sessions_files import SessionFile, Status
from sessions_ask_items import answered_stuck, Ask
from sessions_park import Park


def _file_status(file: SessionFile | None) -> Status | None:
    return file.status if file is not None else None


def _job_progress(row) -> str:
    if not row['plan_file']:
        return row['stage']
    total = row['plan_total']
    return f"{row['stage']} {row['plan_done'] or 0}/{total if total is not None else '?'}"


def _here_part(text: str) -> str:
    return text if len(text) <= HERE_PART_MAX else text[:HERE_PART_MAX - 3] + '...'


def _here_line(job, left: tuple[int, int] | None, next_jobs: Sequence[int], status: Status | None,
               park: Park | None = None, asks: Sequence[Ask] = (), *, now: datetime) -> str:
    """A session's own line: its park first (j55), its current job (stage, plan progress) or what it says it is doing,
    what is left of its grant, its next job; a wait last. A question for the user is the whole line; one with its
    answer recorded (`asks`, j145) waits on this session: `answered:` last, never `waiting on you`."""
    kind = _stuck_kind(status)
    answered = answered_stuck(status, asks)
    if kind == 'user' and not answered:
        return _cut(f'waiting on you: {status.stuck}')
    parts = []
    if park is not None:
        until = f' until {when_text(_stamp(park.until), now)}' if park.until is not None else ''
        parts.append(f'parked{until}: {_here_part(park.reason)}')
    if job is not None:
        parts.append(f"j{job['id']} {_job_progress(job)}")
    else:
        parts.append(_here_part(status.doing) if status is not None and status.doing else 'no current task')
    if left is not None:
        parts.append(f'cleared {left[0]} of {left[1]}')
    if next_jobs:
        parts.append(f'next j{next_jobs[0]}' + (f' +{len(next_jobs) - 1}' if len(next_jobs) > 1 else ''))
    if status is not None and answered:
        parts.append(f'answered: {_here_part(status.stuck)}')
    elif kind:
        parts.append(f"{'blocked' if kind == 'blocked' else 'waits'}: {_here_part(status.stuck)}")
    return _cut(' · '.join(parts))
