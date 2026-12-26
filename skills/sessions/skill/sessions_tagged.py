"""Untouched jobs tagged to triage (j478 spec B): an intake job never started, untouched UNTOUCHED_DAYS (KEPT_QUIET_DAYS
after `job jN keep`), is tagged, computed live: no stored flag. Code never closes, drops or moves a tagged job; it
leaves the ready, work, top, open-me and needs-you counts (sessions_workload) and is counted `to triage`. Part of
sessions.py, one module per area (j207). Low: store, fold, projects, coordination's plan reader only."""

from __future__ import annotations

import re
import sqlite3
import string
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any

import sessions_fold  # beside this script: folded jobs are the new job's, never tagged (j478 S)
import sessions_projects  # beside this script: after edges
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import (CLEARED_NOTE, CURRENT_NOTE, grant_job_ids, KEPT_NOTE, KEPT_QUIET_DAYS, LINK_BY, LINK_PHASE,
                           LINK_PHASE_SET, LINK_PROJECT, MERGE_MOVED, MOVE_NOTE, MOVED_NOTE, MOVED_TO, NEW_NOTE,
                           _parse_stamp, QUEUED_TO, STAGE_2_NOTE, TO_TRIAGE_NOTE, UNTOUCHED_DAYS)
from sessions_coordination import plan_items

COORDINATOR_PREFIX = 'coordinator: '  # F1: a note the coordinator writes for an owner, classified by the rest
FLAG_PREFIX = COORDINATOR_PREFIX + TO_TRIAGE_NOTE.split('{', 1)[0]  # F1's flag row: `coordinator: to triage: `
UNDO_PREFIX = COORDINATOR_PREFIX + 'undo: '  # F1: the coordinator's undo row; never itself undone (a redo = a new act)
LIVE_PLAN = ('pending', 'granted')  # a plan item in these states holds the jobs it names


def _pattern(template: str, **fields: str) -> str:
    """A note template as a regex: its text escaped, each field any text unless `fields` gives its own."""
    return ''.join(re.escape(text) + (fields.get(field, '.+') if field is not None else '')
                   for text, field, _, _ in string.Formatter().parse(template))


MERGE_BACK = 'back from {target} (merge {number} undone)'  # a job whose merge was undone
_LINK = '|'.join(_pattern(template) for template in (LINK_PROJECT, LINK_PHASE, LINK_PHASE_SET))
# Bookkeeping notes (spec B.1 + CURRENT_NOTE): a row with one of these never restarts a job's untouched clock
ADMIN_NOTES: tuple[re.Pattern, ...] = (
    *(re.compile(_pattern(template)) for template in (NEW_NOTE, MOVED_TO, MOVED_NOTE, MERGE_MOVED, MOVE_NOTE,
                                                      QUEUED_TO, CLEARED_NOTE, STAGE_2_NOTE, CURRENT_NOTE, MERGE_BACK,
                                                      TO_TRIAGE_NOTE)),  # F1's flag: never restarts the clock
    re.compile(_pattern(LINK_BY, change=f'(?:{_LINK})(?:, (?:{_LINK}))*')))
_KEPT = re.compile(_pattern(KEPT_NOTE))


def bare_note(note: str) -> str:
    """A history note without the coordinator's prefix (its undo's too): classified by the rest."""
    for prefix in (UNDO_PREFIX, COORDINATOR_PREFIX):
        if note.startswith(prefix):
            return note[len(prefix):]
    return note


def is_admin(note: str) -> bool:
    """Bookkeeping, not work on the job; an empty note is activity (a stage change with no words)."""
    rest = bare_note(note or '')
    return bool(rest) and any(pattern.fullmatch(rest) for pattern in ADMIN_NOTES)


def held_jobs(conn: store.Connection, coordinator: Any, files: Mapping[str, Any]) -> set[int]:
    """Jobs a live discussion names, never tagged (spec B.1): a pending or granted plan item, a grant, an ask's job or
    the job it blocks, either end of an after edge between open jobs. `coordinator`: sessions_coordination's, or
    None; `files`: session files by id."""
    named: set[int] = set()
    if coordinator is not None:
        for item in plan_items(coordinator.data):
            if item['state'] in LIVE_PLAN:
                named |= grant_job_ids(item['tasks'])
        for grant in coordinator.grants:
            named |= grant_job_ids(grant.tasks)
    for file in files.values():
        if file is None:
            continue
        named |= {number for ask in file.asks for number in (ask.job, ask.blocks) if number is not None}
    for number, edges in sessions_projects.held(store.after_edges(conn)).items():
        named |= {number, *(edge['after'] for edge in edges)}
    return named


def _first_current(conn: store.Connection) -> int | None:
    """The first CURRENT_NOTE row: schema 21's first make_current. A job whose history starts before it (or with none
    yet) was made before current rows were written."""
    with store.classified(conn.path):
        return conn.execute('SELECT MIN(rowid) FROM job_history WHERE note = ?', (CURRENT_NOTE,)).fetchone()[0]


def _started(rows: list[sqlite3.Row], has_facts: bool, first_current: Any) -> bool:
    """A current row; a job made before schema 21: also a row past intake or a job fact. `first_current`: a callable
    (read only when needed: a scan of the history)."""
    if any(row['note'] == CURRENT_NOTE for row in rows):
        return True
    if not has_facts and all(row['stage'] == 'intake' for row in rows):
        return False
    first = first_current()
    return first is None or not rows or rows[0]['position'] < first


def ever_current(conn: store.Connection, number: int) -> bool:
    """The job was ever its owner's current job: a CURRENT_NOTE row; made before schema 21, a history row at a stage
    other than intake or a job_facts row counts."""
    with store.classified(conn.path):
        rows = conn.execute('SELECT rowid AS position, stage, note FROM job_history WHERE job = ? ORDER BY rowid',
                            (number,)).fetchall()
        facts = conn.execute('SELECT 1 FROM job_facts WHERE job = ? LIMIT 1', (number,)).fetchone() is not None
    return _started(rows, facts, lambda: _first_current(conn))


def _last_activity(job: sqlite3.Row, rows: list[sqlite3.Row], noted: str | None) -> tuple[datetime, bool] | None:
    """The job's newest activity and whether it is a keep: its newest non-admin history row or its newest note,
    whichever is later; neither: its creation (its first history row when created_at is empty)."""
    found: tuple[datetime, bool] | None = None
    for row in rows:
        moment = _parse_stamp(row['at'])
        if moment is not None and not is_admin(row['note']) and (found is None or moment >= found[0]):
            found = (moment, _KEPT.fullmatch(bare_note(row['note'] or '')) is not None)
    note_moment = _parse_stamp(noted) if noted else None
    if note_moment is not None and (found is None or note_moment > found[0]):
        found = (note_moment, False)
    if found is not None:
        return found
    made = _parse_stamp(job['created_at']) or (_parse_stamp(rows[0]['at']) if rows else None)
    return (made, False) if made is not None else None


def tagged_jobs(conn: store.Connection, owners: Iterable[int], now: datetime, held: set[int],
                next_listed: set[int]) -> dict[int, datetime]:
    """The owners' jobs tagged to triage -> each one's tag moment (last activity + its window). Open, stage intake,
    not current or set aside, never current (ever_current), not folded, not in `held` (held_jobs) or `next_listed`
    (a running session's next list), last activity older than UNTOUCHED_DAYS, or KEPT_QUIET_DAYS when it is a keep.
    Reads only."""
    keys = sorted(set(owners))
    if not keys:
        return {}
    folded = sessions_fold.open_folds(conn)
    candidates = {row['id']: row for key in keys for row in store.open_jobs(conn, key)
                  if row['stage'] == 'intake' and not row['current'] and row['set_aside'] is None
                  and row['id'] not in folded and row['id'] not in held and row['id'] not in next_listed}
    if not candidates:
        return {}
    marks = ', '.join('?' * len(keys))
    mine = (f"jobs.owner IN ({marks}) AND jobs.closed_at IS NULL AND jobs.stage = 'intake' AND jobs.current = 0")
    with store.classified(conn.path):
        history: dict[int, list[sqlite3.Row]] = {}
        for row in conn.execute('SELECT job_history.rowid AS position, job_history.job, job_history.stage, '
                                'job_history.at, job_history.note FROM job_history JOIN jobs ON jobs.id = '
                                f'job_history.job WHERE {mine} ORDER BY job_history.rowid', keys):
            history.setdefault(row['job'], []).append(row)
        facts = {row['job'] for row in conn.execute(
            f'SELECT DISTINCT job_facts.job FROM job_facts JOIN jobs ON jobs.id = job_facts.job WHERE {mine}', keys)}
        noted = {row['job']: row['at'] for row in conn.execute(
            f'SELECT notes.job, MAX(notes.created_at) AS at FROM notes JOIN jobs ON jobs.id = notes.job WHERE {mine} '
            'GROUP BY notes.job', keys)}
    first: list[int | None] = []

    def first_current() -> int | None:
        if not first:
            first.append(_first_current(conn))
        return first[0]

    found: dict[int, datetime] = {}
    for number, job in candidates.items():
        rows = history.get(number, [])
        if _started(rows, number in facts, first_current):
            continue
        last = _last_activity(job, rows, noted.get(number))
        if last is None:
            continue
        tag = last[0] + timedelta(days=KEPT_QUIET_DAYS if last[1] else UNTOUCHED_DAYS)
        if now > tag:
            found[number] = tag
    return found


def last_activity(conn: store.Connection, numbers: Iterable[int]) -> dict[int, datetime]:
    """Each job's newest activity (as the tag reads it): `triage` says how long a tagged job sat untouched."""
    found: dict[int, datetime] = {}
    for number in numbers:
        job = store.job(conn, number)
        if job is None:
            continue
        with store.classified(conn.path):
            noted = conn.execute('SELECT MAX(created_at) FROM notes WHERE job = ?', (number,)).fetchone()[0]
        last = _last_activity(job, store.history(conn, number), noted)
        if last is not None:
            found[number] = last[0]
    return found


def flags(conn: store.Connection, numbers: Iterable[int], since: datetime | None) -> dict[int, str]:
    """Live coordinator flags (F1, j478 T): job -> the reason of its newest `coordinator: to triage: <why>` row newer
    than `since` (the owner's triage stamp; None: no stamp, every flag live). Reads only."""
    jobs = sorted(set(numbers))
    if not jobs:
        return {}
    marks = ', '.join('?' * len(jobs))
    with store.classified(conn.path):
        rows = conn.execute(f'SELECT job, at, note FROM job_history WHERE job IN ({marks}) AND substr(note, 1, ?) = ? '
                            'ORDER BY rowid', [*jobs, len(FLAG_PREFIX), FLAG_PREFIX]).fetchall()
    found: dict[int, str] = {}
    for row in rows:
        moment = _parse_stamp(row['at'])
        if moment is not None and (since is None or moment > since):
            found[row['job']] = row['note'][len(FLAG_PREFIX):]
    return found
