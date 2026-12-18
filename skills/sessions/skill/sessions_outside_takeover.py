"""Successor takeover (j353 spec D3 [I4, R2-I1, R2-m8]; plan R5; ruling T4c-a): a joined Pi session whose runtime ended
(/new, fork, resume) has its successor marked in its state by that runtime (hook `end`: `successor`, `endedAt`). The
successor's `pi session join --role R` then takes the role over in one join, under the role's join lock
(sessions_pi_session.join_own_tree): name, open jobs, grant, its starts and current job move to its row; the old
row is unbound (`bound` removed under the core lock) and its wake file deleted. Stage 2 spec D5: any session's join
takes a role over the same way once every Pi process its row listed is gone (a crash, a closed terminal), unless a
mark leaves it to another row. Store calls through sessions_store's own functions, but _repoint_waits's two UPDATEs
(here, its only caller: j380 M2) and _repoint_messages's one (S2.2: uncollected messages follow the role). Part of sessions.py, one module per area."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import outside_hook_core as core
import outside_hook_process as process
import sessions_outside_rows as outside_rows
import sessions_store as store
from sessions_base import Refusal
from sessions_coordination import _coordinator_from
from sessions_high_water import inherit
from sessions_store import Connection

QUEUE_LOST = ('Taking {name} over would drop queued work {jobs} from the coordinator queue: nothing changed. Tell the '
              'coordinator.')  # review M7, carried decision 6 (as merge)


class NameBound(Refusal):
    """The name bound to another row (texts.bound): a join losing that race keeps the role's tree (the winner's)."""


def marks(state: outside_rows.ChatState, successor: str) -> bool:
    """Whether a row's state marks `successor` as the session that took it over: `successor` names it and `endedAt` is
    not before the last `seenAt` (no hook call since the end; hook `end` may stamp both in one write, the same
    second). A stamp present but not a moment (review M4): False, fail closed."""
    return state.successor == successor and outside_rows.ended_since_seen(state.ended_at, state.seen_at)


def succeeded_by(folder: Path, row: str, successor: str, project: Path) -> bool:
    """The D3 mark check alone: whether Pi row `row`'s state (this project's) marks `successor` (marks). Not a Pi row
    (review M3), no mark, another successor, a hook call after the end (the old session runs on, or was resumed), or
    another project's state: False. The join checks `takeable` (the mark, or every listed process gone: D5)."""
    return outside_rows.harness_of(row) == outside_rows.PI \
        and marks(outside_rows.row_state(folder, row, project), successor)


def gone(state: outside_rows.ChatState) -> bool:
    """Stage 2 spec D5 [C1]: every Pi process the row's hook listed has ended. True only when `processes` reads, lists
    one at least, and process_state reads each GONE. RUNNING, UNVERIFIED, a check that fails, the key absent or
    malformed, an unreadable state, an entry of another pid view or of none on Linux (final review I2: a pid from
    another view counts as running): False. A wrong True hands a live session's role away: doubt keeps the role."""
    if not state.processes:
        return False
    here = process.pid_view()
    for pid, start, view in state.processes:
        try:
            if not process.same_view(view, here) or process.process_state(pid, start) is not process.State.GONE:
                return False
        except Exception:  # noqa: BLE001 -- a check that fails: alive (C1)
            return False
    return True


def may_take(state: outside_rows.ChatState, caller: str) -> bool:
    """Whether row `caller` may take over the row whose state this is: the state marks the caller (marks), or no live
    mark names another row (that successor's to take: spec D3) and its processes are gone (D5). The join checks it,
    take_over again under the core lock."""
    marks_other = state.successor not in (None, caller) and outside_rows.ended_since_seen(state.ended_at,
                                                                                          state.seen_at)
    return marks(state, caller) or (not marks_other and gone(state))


def takeable(folder: Path, row: str, caller: str, project: Path) -> bool:
    """The join's check (D5): a Pi row (review M3) whose state, this project's, the caller may_take. Missing, damaged
    or another project's state: UNSEEN, no mark and no processes: False, the join stays BOUND."""
    return outside_rows.harness_of(row) == outside_rows.PI \
        and may_take(outside_rows.row_state(folder, row, project), caller)


def take_over(conn: Connection, folder: Path, project: Path, holder: dict, own: dict, name: str, stamp: str,
              bound_text: str) -> outside_rows.Bound | None:
    """In join's open write transaction, under the role's join lock: `holder` (the payload of the row bound to `name`,
    which takeable found the caller may take) hands the role to `own` (the caller's payload). The name and its
    status line (B-M5: doing, its question; else the unlisted old row would hide them); other sessions' status lines
    and waits on the holder, re-pointed to the successor (_repoint_waits); the starts
    of the coordinator's open day and every start under the moved grant's stamp, whatever its day (a roll carries a
    grant unchanged; review I1), stamps kept: clearance neither resets nor leaks; other days' starts stay. The grant
    and the coordinator's plan items for the holder (as merge; review M6), written before the jobs move (its queue as
    read still names the holder, so it queues nothing back, as external release; an open queued job lost -> Refusal,
    review M7). The open jobs, the current one current again. Last the holder's `bound` removed under the core lock,
    may_take checked again under it (review M5: resumed since; D5: a listed process not GONE, or a new one listed ->
    NameBound with `bound_text`); refused -> Refusal, the transaction rolls back, nothing changed. Returns that `bound`
    (None: it had none) for the caller to put back when its own `bound` write or the commit fails."""
    old_row, new_row = holder['sessionId'], own['sessionId']
    inherit(old_row, new_row, datetime.now(timezone.utc))  # rev 2.5 N5: fails -> raises, the takeover rolls back
    data = store.read_coordinator(conn)
    coordinator = _coordinator_from(data) if data is not None else None
    today = coordinator.day.id if coordinator is not None and coordinator.day is not None else None
    grants = data.get('grants') if data is not None else None
    grant = grants.get(old_row) if isinstance(grants, dict) else None
    granted = grant.get('granted') if isinstance(grant, dict) else None
    starts = holder.get('starts') or []
    moved = [start for start in starts if (today is not None and start.get('day') == today)
             or (isinstance(granted, str) and start.get('by') == 'grant' and start.get('grant') == granted)]
    store.write_session(conn, {**holder, 'name': None, 'starts': [start for start in starts if start not in moved],
                               'status': None, 'updatedAt': stamp}, stamp)
    # A closed sibling stays with the old owner. Never let its departure make a title-only start unique.
    moved = _resolved_starts(conn, old_row, moved)
    prior = _resolved_starts(conn, new_row, own.get('starts') or [])
    store.write_session(conn, {**own, 'name': name, 'pid': None, 'procStart': None, 'cwd': str(project),
                               'starts': [*prior, *moved],
                               'status': holder.get('status') or own.get('status'), 'updatedAt': stamp}, stamp)
    if data is not None:
        _write_coordinator(conn, data, old_row, new_row, name, stamp)
    _repoint_waits(conn, old_row, new_row)  # a Claude session's status --on / wait on the role (Outside scope 1)
    _repoint_messages(conn, old_row, new_row)
    old_key, new_key = store.key_of(conn, old_row), store.key_of(conn, new_row)
    if old_key is not None and new_key is not None:
        current = store.current_job(conn, old_key)
        store.reown_open_jobs(conn, old_key, new_key, stamp, owner_name=name)  # sets the current one aside
        if current is not None:
            store.make_current(conn, current['id'], stamp)
    cleared = outside_rows.row_state(folder, old_row, project).bound
    if not outside_rows.write_bound(folder, old_row, project, None, check=lambda state: may_take(state, new_row)):
        raise NameBound(bound_text)
    return cleared


def _resolved_starts(conn: Connection, row: str, starts: list[dict]) -> list[dict]:
    """Pin each start under its original owner before the two job lists merge. Unverified starts stay at 0."""
    if not starts:
        return []
    key = store.key_of(conn, row)
    if key is None:
        return [{**s, 'piJob': 0} for s in starts]
    with store.classified(conn.path):
        ids = core.pi_start_ids(conn, key, [(' '.join(s['task'].split()), s.get('piJob')) for s in starts])
    return [{**s, 'piJob': job} for s, job in zip(starts, ids)]


def _repoint_waits(conn: Connection, old_id: str, new_id: str) -> None:
    """Every status line stuck on conversation `old_id`, and every wait on it, now on `new_id` (a Pi takeover: the
    role moved rows), in the caller's transaction. Both together: wait --done clears a line only while it names the
    wait's row."""
    into = store.key_of(conn, new_id)
    with store.classified(conn.path):
        conn.execute('UPDATE statuses SET stuck_on = ? WHERE stuck_on = ?', (new_id, old_id))
        conn.execute('UPDATE waits SET on_id = ?, on_session = COALESCE(?, on_session) WHERE on_id = ?',
                     (new_id, into, old_id))


def _repoint_messages(conn: Connection, old_row: str, new_row: str) -> None:
    """S2 spec D3 Pi: the holder's uncollected messages (to_member = its Pi row id, its member id) wait for the
    successor; collected ones keep their reader."""
    with store.classified(conn.path):
        conn.execute('UPDATE messages SET to_member = ? WHERE to_member = ? AND collected_at IS NULL', (new_row, old_row))


def _write_coordinator(conn: Connection, data: dict, old_row: str, new_row: str, name: str, stamp: str) -> None:
    """The coordinator's record with the holder's grant and plan items under the successor's row id; written only
    when one moves. Every open queued job still open after (the queue as read written back), else Refusal."""
    raw_grants, plan = data.get('grants'), data.get('plan')
    grants: dict = raw_grants if isinstance(raw_grants, dict) else {}
    grant_moves = old_row in grants
    items = plan if isinstance(plan, list) else []
    plan_moves = any(isinstance(item, dict) and item.get('sessionId') == old_row for item in items)
    if not grant_moves and not plan_moves:
        return
    changed = dict(data)
    if grant_moves:
        changed['grants'] = _grant_moved(grants, old_row, new_row)
    if plan_moves:
        changed['plan'] = [{**item, 'sessionId': new_row, 'name': name}
                           if isinstance(item, dict) and item.get('sessionId') == old_row else item for item in items]
    before = _open_queued(conn)
    store.write_coordinator(conn, changed, stamp)
    lost = before - _open_queued(conn)
    if lost:
        raise Refusal(QUEUE_LOST.format(name=name, jobs=', '.join(f'j{number}' for number in sorted(lost))))


def _open_queued(conn: Connection) -> set[int]:
    return {job['id'] for job in store.job_list(conn, None, False) if job['origin'] == 'queued'}


def _grant_moved(grants: dict, old_row: str, new_row: str) -> dict:
    """The coordinator's grants with the holder's under the successor's row id, in its place; one the successor held
    before (a resumed row's, from an earlier join) gives way."""
    return {(new_row if key == old_row else key): value for key, value in grants.items() if key != new_row}
