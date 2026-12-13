"""Outside work's rows (j58): the harness names that may file work, outside jobs (uncleared until the coordinator
clears them), and the replies waiting for an outside name. Moved out of sessions_store.py (j478, its line budget):
sessions_store re-exports every name, callers keep `store.<name>`; load sessions_store first, never this module."""
from __future__ import annotations

import sqlite3
from collections.abc import Iterable

from sessions_store import CLEARED_NOTE, Connection, NEW_NOTE, _VISIBLE_JOB, _history, classified, close_job


def add_external(conn: Connection, name: str, stamp: str) -> None:
    """An outside harness name the coordinator lets file work (j58); a name already kept stays as it was."""
    with classified(conn.path):
        conn.execute('INSERT OR IGNORE INTO externals (name, added_at) VALUES (?, ?)', (name, stamp))


def remove_external(conn: Connection, name: str) -> None:
    """The name gone, with its unread replies: a name added again later never reads what was meant for this one."""
    with classified(conn.path):
        conn.execute('DELETE FROM externals WHERE name = ?', (name,))
        conn.execute('DELETE FROM outbox WHERE to_name = ? AND read_at IS NULL', (name,))


def externals(conn: Connection) -> list[str]:
    with classified(conn.path):
        return [row['name'] for row in conn.execute('SELECT name FROM externals ORDER BY name')]


def file_external(conn: Connection, owner_row_id: int, name: str, title: str, text: str, stamp: str) -> int:
    """Outside work for a session (j58), in the open write transaction: one job of origin `external` under the
    owner's row, uncleared (no listing shows it until the coordinator clears it: _VISIBLE_JOB)."""
    with classified(conn.path):
        number = conn.execute("INSERT INTO jobs (owner, title, text, origin, origin_name, created_at, stage, stage_at) "
                              "VALUES (?, ?, ?, 'external', ?, ?, 'intake', ?)",
                              (owner_row_id, title, text, name, stamp, stamp)).lastrowid
        assert number is not None  # the INSERT made a row
        _history(conn, number, 'intake', stamp, 'command', NEW_NOTE)
    return number


def open_external_count(conn: Connection, name: str | None) -> int:
    """Open outside jobs, uncleared or cleared (spec D3: a clear frees no place under the caps; done or dropped
    does): one name's, or the whole project's (None)."""
    query = "SELECT COUNT(*) FROM jobs WHERE origin = 'external' AND closed_at IS NULL"
    with classified(conn.path):
        if name is None:
            return conn.execute(query).fetchone()[0]
        return conn.execute(f'{query} AND origin_name = ?', (name,)).fetchone()[0]


def post_outbox(conn: Connection, to_name: str, from_session: str, from_name: str, text: str, stamp: str) -> int:
    """A session's reply to an outside name (j58 T6), unread until that name's inbox reads it."""
    with classified(conn.path):
        number = conn.execute('INSERT INTO outbox (to_name, from_session, from_name, text, created_at) '
                              'VALUES (?, ?, ?, ?, ?)', (to_name, from_session, from_name, text, stamp)).lastrowid
        assert number is not None  # the INSERT made a row
    return number


def unread_outbox(conn: Connection, name: str) -> list[sqlite3.Row]:
    """One outside name's unread replies, oldest first."""
    with classified(conn.path):
        return conn.execute('SELECT * FROM outbox WHERE to_name = ? AND read_at IS NULL ORDER BY id',
                            (name,)).fetchall()


def mark_read(conn: Connection, ids: Iterable[int], stamp: str) -> None:
    """Stamp these replies read; only rows still unread are stamped (a read one keeps its first stamp)."""
    with classified(conn.path):
        conn.executemany('UPDATE outbox SET read_at = ? WHERE id = ? AND read_at IS NULL',
                         [(stamp, number) for number in ids])


def external_job(conn: Connection, number: int) -> sqlite3.Row | None:
    """One outside job as the coordinator's verbs read it (external show|clear|drop, j58 R19), cleared or not, open or
    closed, with its owner's session name and conversation id: their own query, past _VISIBLE_JOB. None for any
    other id."""
    with classified(conn.path):
        return conn.execute('SELECT jobs.*, sessions.name AS session_name, sessions.conversation_id AS '
                            'session_conversation FROM jobs JOIN sessions ON sessions.id = jobs.owner WHERE jobs.id = ? '
                            "AND jobs.origin = 'external' AND ((jobs.cleared_at IS NULL AND jobs.cleared_by IS NULL) "
                            f"OR {_VISIBLE_JOB})", (number,)).fetchone()


def uncleared_externals(conn: Connection) -> list[sqlite3.Row]:
    """Open outside jobs the coordinator has not cleared, oldest first, with their owner's conversation id: the
    board's own read for its clearing lines (j58 T5), past _VISIBLE_JOB; the board shows them only to the coordinator
    and the user."""
    with classified(conn.path):
        return conn.execute('SELECT jobs.id, jobs.origin, jobs.origin_name, jobs.title, sessions.conversation_id AS '
                            'owner_id, sessions.name AS session_name FROM jobs JOIN sessions ON sessions.id = jobs.owner '
                            "WHERE jobs.origin COLLATE BINARY = 'external' AND jobs.cleared_at IS NULL "
                            'AND jobs.cleared_by IS NULL AND jobs.closed_at IS NULL '
                            'ORDER BY jobs.id').fetchall()


def clear_external(conn: Connection, number: int, stamp: str) -> bool:
    """The coordinator clears an open uncleared outside job (j58): its target lists it from now on. False: no such row."""
    with classified(conn.path):
        found = conn.execute("SELECT stage FROM jobs WHERE id = ? AND origin = 'external' AND closed_at IS NULL "
                             'AND cleared_at IS NULL AND cleared_by IS NULL', (number,)).fetchone()
        if found is None:
            return False
        conn.execute("UPDATE jobs SET cleared_at = ?, cleared_by = 'coordinator' WHERE id = ?", (stamp, number))
        _history(conn, number, found['stage'], stamp, 'command', CLEARED_NOTE)
        return True


def drop_external(conn: Connection, number: int, stamp: str) -> bool:
    """The coordinator drops an open outside job (j58), cleared or not: closed dropped, its name's place under the
    cap free again. False: no such row."""
    with classified(conn.path):
        found = conn.execute("SELECT 1 FROM jobs WHERE id = ? AND origin = 'external' AND closed_at IS NULL",
                             (number,)).fetchone()
        if found is None:
            return False
        close_job(conn, number, 'dropped', stamp, 'command', 'dropped by the coordinator')
        return True
