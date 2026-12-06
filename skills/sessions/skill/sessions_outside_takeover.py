"""Successor takeover (j353 spec D3 [I4, R2-I1, R2-m8]; plan R5; ruling T4c-a): a joined Pi session whose runtime ended
(/new, fork, resume) has its successor marked in its state by that runtime (hook `end`: `successor`, `endedAt`). The
successor's `pi session join --role R` then takes the role over in one join, under the role's join lock
(sessions_pi_session.join_own_tree): name, open jobs, grant, today's starts and current job move to its row; the old
row is unbound (`bound` removed under the core lock) and its wake file deleted. Store calls through sessions_store's
own functions only. Part of sessions.py, one module per area."""

from __future__ import annotations

import contextlib
from pathlib import Path

import outside_hook_core as core
import sessions_outside_rows as outside_rows
import sessions_store as store
from sessions_base import _parse_moment
from sessions_coordination import _coordinator_from
from sessions_store import Connection


def succeeded_by(folder: Path, row: str, successor: str, project: Path) -> bool:
    """Whether `row`'s state (this project's) marks `successor` as the session that took it over: `successor` names it
    and `endedAt` is not before the last `seenAt` (no hook call since the end; hook `end` may stamp both in one write,
    the same second). No mark, another successor, a hook call after the end (the old session runs on, or was resumed),
    or another project's state: False, the join stays BOUND (spec D3)."""
    state = outside_rows.row_state(folder, row, project)
    ended, seen = _parse_moment(state.ended_at), _parse_moment(state.seen_at)
    return state.successor == successor and ended is not None and (seen is None or ended >= seen)


def take_over(conn: Connection, folder: Path, project: Path, holder: dict, own: dict, name: str,
              stamp: str) -> outside_rows.Bound | None:
    """In join's open write transaction, under the role's join lock: `holder` (the payload of the row bound to `name`,
    which succeeded_by found marking the caller) hands the role to `own` (the caller's payload). The name; the starts
    of the coordinator's open day, grant stamps kept (clearance neither resets nor leaks), earlier days' stay; the
    grant (the coordinator's record, written before the jobs move: its queue as read still names the holder, so it
    queues nothing back, as external release); the open jobs, the current one current again. Last the holder's `bound`
    removed under the core lock: refused -> Refusal, the transaction rolls back, nothing changed. Returns that `bound`
    (None: it had none) for the caller to put back when its own `bound` write or the commit fails."""
    old_row, new_row = holder['sessionId'], own['sessionId']
    data = store.read_coordinator(conn)
    coordinator = _coordinator_from(data) if data is not None else None
    today = coordinator.day.id if coordinator is not None and coordinator.day is not None else None
    starts = holder.get('starts') or []
    moved = [start for start in starts if today is not None and start.get('day') == today]
    store.write_session(conn, {**holder, 'name': None, 'starts': [start for start in starts if start not in moved],
                               'updatedAt': stamp}, stamp)
    store.write_session(conn, {**own, 'name': name, 'pid': None, 'procStart': None, 'cwd': str(project),
                               'starts': [*(own.get('starts') or []), *moved], 'updatedAt': stamp}, stamp)
    grants = data.get('grants') if data is not None else None
    if data is not None and isinstance(grants, dict) and old_row in grants:
        store.write_coordinator(conn, {**data, 'grants': _grant_moved(grants, old_row, new_row)}, stamp)
    gone, into = store.key_of(conn, old_row), store.key_of(conn, new_row)
    if gone is not None and into is not None:
        current = store.current_job(conn, gone)
        store.reown_open_jobs(conn, gone, into, stamp, owner_name=name)  # sets the current one aside
        if current is not None:
            store.make_current(conn, current['id'], stamp)
    cleared = outside_rows.row_state(folder, old_row, project).bound
    outside_rows.write_bound(folder, old_row, project, None)
    return cleared


def _grant_moved(grants: dict, old_row: str, new_row: str) -> dict:
    """The coordinator's grants with the holder's under the successor's row id, in its place; one the successor held
    before (a resumed row's, from an earlier join) gives way."""
    return {(new_row if key == old_row else key): value for key, value in grants.items() if key != new_row}


def drop_wake(folder: Path, row: str) -> None:
    """After the takeover's commit: the old row's wake file (core.wake_file) deleted, its runtime ended. Best effort: a
    file another process holds open stays, unread."""
    with contextlib.suppress(OSError, ValueError):
        core.wake_file(row, folder).unlink(missing_ok=True)
