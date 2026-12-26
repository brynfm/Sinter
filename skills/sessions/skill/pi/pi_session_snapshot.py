"""The Pi session hook's database read (stage 2 D2: one snapshot per event): split from pi_session_hook.py (file
size). Stdlib only, read-only through outside_hook_core; the hook puts this folder and the core's on sys.path first.
Installed beside the hook (sessions_pi_session_install.INSTALLED)."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

import outside_hook_core as core

UNREAD_FROM = 24  # sessions_store.SCHEMA_VERSION where a Pi chat is a role member (j614 S2b): below it, no count


class Snapshot(NamedTuple):
    """What one database read gives: the row's notify keys, its bound name, the free `pi:` roles and whether a
    coordinator is present (both only while the row is unbound)."""
    keys: list[tuple[str, str]]
    name: str | None
    free_roles: list[str]
    coordinated: bool
    unread: int | None = None  # uncollected messages for the bound row's member (S2.2); None below UNREAD_FROM


EMPTY = Snapshot([], None, [], False)


def read(project: Path, row: str, now: datetime) -> Snapshot | None:
    """The row's notify keys and its bound name, read-only through the core, in one snapshot: EMPTY's shape when the
    row is not bound (free roles and the coordinator flag read then) or the project never had a database; None when
    the database cannot be read, or is gone though a backup shows there was one."""
    db = project / core.DATABASE
    if not db.is_file():
        backups = db.parent / 'backup'
        return None if any(any(backups.glob(name)) for name in ('sessions-*.db', 'pre-*.db')) else EMPTY
    try:
        with core.snapshot(db) as conn:
            bound = core.binding_in(conn, row, core.PI_HARNESS)
            if bound is not None:
                unread = unread_in(conn, row) if conn.execute('PRAGMA user_version').fetchone()[0] >= UNREAD_FROM \
                    else None
                return Snapshot(core.pending_in(conn, bound, row, now), bound.name, [], False, unread)
            return Snapshot([], None, core.free_roles_in(conn, core.PI_HARNESS), core.has_coordinator(conn))
    except (sqlite3.Error, OSError, core.Unreadable):
        return None


def unread_in(conn: sqlite3.Connection, row: str) -> int:
    """Uncollected messages the Pi row's member reads (sessions_msg_unread's rule, a count only, never a body): to its
    member id (the row id) or to a role whose seat it holds; none it sent itself."""
    return conn.execute('SELECT COUNT(*) FROM messages WHERE collected_at IS NULL AND from_member != ? AND '
                        '(to_member = ? OR to_role IN (SELECT role FROM role_bindings WHERE holder = ?))',
                        (row, row, row)).fetchone()[0]


def pending(keys: list[tuple[str, str]]) -> bool:
    """An unread message or a cleared unstarted job: the wake's settle check (spec D5 R2-m6)."""
    return any(key.startswith('message:') or kind == 'work' for key, kind in keys)
