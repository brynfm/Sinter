"""A bound Pi row's wake file (Pi sessions spec D4 [I1, I8, m1, m5]; plan T5): `<pi state>/sessions/<row id>.wake`,
empty, made after the database commit on a grant with clearance, a message to the row (an outbox post, a reverse-path
note), a clear of an outside job filed for it and the end of the user's halt over a job cleared to it; deleted on
leave, release and a takeover. The Pi extension sees it and starts a turn. At most PI_WAKES_PER_DAY
made per row a day, counted in its state file's `wakes` under the core lock. A failed write never fails the verb: the
grant line then says the session sees it when it next runs. Part of sessions.py, one module per area; imports only
outside_hook_core, files, store and outside_rows."""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import tempfile
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

import outside_hook_core as core
import sessions_outside_rows as outside_rows
import sessions_store as store
from sessions_files import once_saved
from sessions_store import Connection

UNWOKEN = '{name} still has a cleared job, and its wake was not written: it sees it at its next go.'
NOT_STARTED = ('This is stored, but Pi chat {row} was not woken ({why}): '
               'it sees this when it next runs. Type a line in that chat to start it.')
SPENT = 'its {most} wakes of today are used up'
NOT_WRITTEN = 'its wake file could not be written'
NOT_LOOKED = 'Which Pi chats still have a cleared job could not be read: one that waits idle needs a message or a new grant.'
PI_WAKES_PER_DAY = 20  # spec D4 proposal (AG's); AG has no wake file, so no AG constant to sit beside


def write_wake(env: Mapping[str, str], row_id: str, now: datetime, folder: Path | None = None) -> bool:
    """Make Pi row `row_id`'s wake file (core.wake_file; `folder`: the state folder the caller holds, None: env's
    {pi_state}). Call after the commit (wake_later). Under the core lock: a file there is made again over the old one,
    uncounted (True), as the chat may not have been able to remove it and only a new event wakes it; else the state
    file's `wakes` for today's local date below PI_WAKES_PER_DAY -> created (_make) and counted (True).
    Over the cap, no readable state, the lock refused, not a Pi row, any OSError: False, nothing made."""
    if outside_rows.harness_of(row_id) != outside_rows.PI:
        return False
    folder = outside_rows.state_folder(outside_rows.PI, env) if folder is None else folder
    try:
        wake, state = core.wake_file(row_id, folder), core.state_file(folder, row_id)
        with core.locked(core.lock_file(state), outside_rows.STATE_LOCK_WAIT_S):  # refused: LockBusy, an OSError
            if wake.exists():
                _make(wake)
                return True
            data = json.loads(state.read_text(encoding='utf-8'))
            if not isinstance(data, dict):
                return False
            day = now.astimezone().strftime(core.COST_DAY_FORMAT)
            count = _count_on(data.get(core.KEY_WAKES), day)
            if count >= PI_WAKES_PER_DAY:
                return False
            _make(wake)
            core.write_atomic(state, {**data, core.KEY_WAKES: {core.WAKES_DATE: day, core.WAKES_COUNT: count + 1}})
            return True
    except (OSError, ValueError):  # a sandboxed caller cannot write {pi_state}; damaged state
        return False


def _make(wake: Path) -> None:
    """The empty wake file, by rename of a closed temp file beside it (A-M1): never open under its own name, so the
    extension's unlink on the watch event cannot meet this handle (Windows refuses unlinking a file Python holds)."""
    handle, temp = tempfile.mkstemp(dir=wake.parent, prefix=wake.name + '.', suffix='.tmp')
    try:
        os.close(handle)
        os.replace(temp, wake)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(temp)
        raise


def _count_on(wakes: object, day: str) -> int:
    """Wakes made on `day`: 0 for another day or none kept; a damaged count -> the cap (fail closed)."""
    if not isinstance(wakes, dict) or wakes.get(core.WAKES_DATE) != day:
        return 0
    count = wakes.get(core.WAKES_COUNT)
    return count if isinstance(count, int) and not isinstance(count, bool) and count >= 0 else PI_WAKES_PER_DAY


def wake_later(env: Mapping[str, str], row_id: str | None, now: datetime) -> None:
    """write_wake for `row_id` after the running command's commit (sessions_files.once_saved), and a line when none was
    made; None or no Pi row: nothing."""
    if row_id is None or outside_rows.harness_of(row_id) != outside_rows.PI:
        return
    found: str = row_id

    def wake() -> None:
        if not write_wake(env, found, now):
            print(NOT_STARTED.format(row=found, why=_why_none(env, found, now)))

    once_saved(wake)


def _why_none(env: Mapping[str, str], row_id: str, now: datetime) -> str:
    """Why write_wake just made none, read without the lock: words for the sender, never a decision."""
    folder = outside_rows.state_folder(outside_rows.PI, env)
    with contextlib.suppress(OSError, ValueError):
        data = json.loads(core.state_file(folder, row_id).read_text(encoding='utf-8'))
        day = now.astimezone().strftime(core.COST_DAY_FORMAT)
        if (isinstance(data, dict) and not core.wake_file(row_id, folder).exists()
                and _count_on(data.get(core.KEY_WAKES), day) >= PI_WAKES_PER_DAY):
            return SPENT.format(most=PI_WAKES_PER_DAY)
    return NOT_WRITTEN


def wake_cleared(project: Path, env: Mapping[str, str], now: datetime) -> None:
    """After the running command's commit: a wake for each bound Pi row whose grant clears a job it has not started, since
    one written while the user's halt stood was used up without work; a line for each that got none."""
    def wake() -> None:
        try:
            with core.snapshot(project / core.DATABASE, store.BUSY_SECONDS) as conn:
                rows = [found[0] for found in conn.execute(
                    'SELECT conversation_id FROM sessions WHERE substr(conversation_id, 1, ?) = ?',
                    (len(core.PI_PREFIX), core.PI_PREFIX))]
                bound = {row: core.binding_in(conn, row, core.PI_HARNESS) for row in rows}
                cleared = [(row, held.name) for row, held in bound.items() if held is not None
                           and any(kind == 'work' for _, kind in core.pending_in(conn, held, row, now))]
        except (sqlite3.Error, OSError, core.Unreadable):
            print(NOT_LOOKED)
            return
        for row, name in cleared:
            if not write_wake(env, row, now):
                print(UNWOKEN.format(name=name))

    once_saved(wake)


def drop_wake(folder: Path, row: str) -> None:
    """Pi row `row`'s wake file (core.wake_file in the state folder the caller holds: review M8) deleted, after the
    commit of a takeover, leave or release (spec D1 [m13]). Best effort: a file another process holds open stays."""
    with contextlib.suppress(OSError, ValueError):
        core.wake_file(row, folder).unlink(missing_ok=True)


def drop_later(folder: Path, row: str) -> None:
    once_saved(lambda: drop_wake(folder, row))


def pi_row_named(conn: Connection, name: str) -> str | None:
    """The bound Pi row holding `name` (its row id); None: no Pi row holds it."""
    return next((payload['sessionId'] for payload in store.read_sessions(conn)
                 if payload.get('name') == name and outside_rows.harness_of(payload['sessionId']) == outside_rows.PI),
                None)


def grant_line_for(row: outside_rows.OutsideRow, wrote: bool, what: str, line: str) -> str:
    """grant's line for a Pi row (spec D4 [m5]): busy, or idle and seen within PI_BUSY_STALE_S, with its wake written
    -> GRANT_PI_AWAKE; quiet, never seen, ended cleanly since last seen (B-I1: no process reads the wake), or no wake
    -> GRANT_PI_LINE (it sees it when it next runs). A runtime killed without its end reads idle-recent until stale."""
    awake = wrote and row.seen_at is not None and row.quiet is None \
        and not outside_rows.ended_since_seen(row.ended_at, row.seen_at)
    template = outside_rows.GRANT_PI_AWAKE if awake else outside_rows.GRANT_PI_LINE
    return template.format(name=row.name, what=what, line=line)


def granted(env: Mapping[str, str], now: datetime, row: outside_rows.OutsideRow, what: str, line: str,
            is_sandboxed: bool = False) -> None:
    """After a grant's commit: the row's wake, then its grant line (grant_line_for). `is_sandboxed`: a coordinator that
    may be unable to write the wake, so that is what a missing one says."""
    wrote = write_wake(env, row.session_id, now)
    print(outside_rows.GRANT_PI_UNWOKEN.format(name=row.name, what=what, line=line) if is_sandboxed and not wrote else
          grant_line_for(row, wrote, what, line))
