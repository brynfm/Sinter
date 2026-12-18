"""Pi rows as project role members (j614 S2b T6): the one Pi member row (`pi_member`), and schema 24's migration of
today's `externals` `pi:<role>` seats into the project's roles. Truth = role_bindings; the Pi row's name `pi:<role>`,
its `externals` row and its state `bound` stay as they are (they follow the binding); plumbing keyed `pi:<role>`
(grants, queue, outbox, wake), jobs, branch `pi/<role>` and worktree `.claude/worktrees/pi-<role>` are never touched.
sessions_store reaches this module lazily (its 23 -> 24 step), so either loads first."""
from __future__ import annotations

import contextlib
import json
import os
import re
from datetime import datetime, timezone

import outside_hook_core as core

import sessions_role_store as roles
from role_fence import ROLE_POWERS
from sessions_store import Connection, after_commit, classified

PI_NAME_PREFIX = 'pi:'  # sessions_outside_rows.PI_HARNESS: a Pi row's bound name
PI_ROW_PREFIX = 'pi-'  # outside_hook_core.PI_PREFIX: a Pi row's conversation id
PI_HARNESS = 'pi'  # harnesses.json key
ROLE_PATTERN = re.compile(r'[a-z0-9-]{1,32}')  # outside_hook_core.ROLE_PATTERN
STAMP_FORMAT = '%Y-%m-%dT%H:%M:%SZ'  # sessions_base.STAMP_FORMAT
MIGRATED = 'migrate'  # role_log action of every line the migration writes
JOINED_HOW = 'migration'  # role_members.joined_how of a member the migration adds
STATE_LOCK_WAIT_S = 2.0  # sessions_outside_rows.STATE_LOCK_WAIT_S (a writer's wait; this module imports no such part)


def pi_member(role: str, row_id: str, session_row: int | None, label: str, stamp: str, how: str,
              pid: int | None = None, proc_start: str | None = None) -> roles.Member:
    """A Pi chat's member row: member_id = its Pi row id as is (`pi-...`, never prefixed again), session_row = that
    row's sessions key, harness 'pi'."""
    return roles.Member(role, row_id, session_row, PI_HARNESS, pid, proc_start, label, stamp, how, None)


def migrate(conn: Connection, now: datetime | None = None) -> None:
    """Schema 23 -> 24, in the upgrade's write transaction (sessions_files backs the file up first). Each `externals`
    `pi:<role>` (a role-shaped name) -> project role <role>:
    - no binding and no bound Pi row -> a vacant binding (revision 1), no member;
    - a bound Pi row -> member; holder when the seat is new or vacant and not reserved;
    - the seat held (any other member, live or not: no process check inside an upgrade) or reserved -> member
      only, the holder kept; the Pi row's name and its state `bound` cleared (never two parties acting for a role),
      a role_log line; its jobs, grant and outbox stay keyed as they are;
    - a role in role_fence.ROLE_POWERS -> never a binding made or moved (a vacant coordinator binding would hide the
      project's coordinator: role_store.mirror_fields), never a Pi member; a bound Pi row's name and `bound`
      cleared, a log line.
    Every write checks first: a second run changes nothing."""
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime(STAMP_FORMAT)
    with classified(conn.path):
        names = [row[0] for row in conn.execute('SELECT name FROM externals ORDER BY name')]
    for name in names:
        role = name[len(PI_NAME_PREFIX):] if isinstance(name, str) and name.startswith(PI_NAME_PREFIX) else ''
        if ROLE_PATTERN.fullmatch(role):
            _migrate_role(conn, role, name, stamp)


def _migrate_role(conn: Connection, role: str, name: str, stamp: str) -> None:
    with classified(conn.path):
        # substr, not LIKE: LIKE matches any case, and a `PI-...` id is off core.ROW_ID (review M6)
        bound = conn.execute('SELECT id, conversation_id FROM sessions WHERE name = ? '
                             'AND substr(conversation_id, 1, ?) = ? ORDER BY id',
                             (name, len(PI_ROW_PREFIX), PI_ROW_PREFIX)).fetchall()
    seat = roles.binding(conn, role)
    powers = role in ROLE_POWERS
    if not bound:
        if seat is None and not powers:
            revision = roles.move_seat(conn, role, None, holder=None, reserved_for=None, fence_hash=None,
                                       claim_tip=None, since=stamp)
            roles.log(conn, stamp, role, revision, None, MIGRATED, {'external': name, 'from': None, 'to': None})
        return
    for key, row_id in bound:  # one in practice: a name binds one row (sessions_pi_session's join checks)
        if roles.member(conn, role, row_id) is not None:
            continue  # migrated before: its seat and log stand
        if powers:  # review M2: a Pi chat never belongs to a role power
            _unbind(conn, key, row_id, name)
            roles.log(conn, stamp, role, seat.revision if seat is not None else 0, row_id, MIGRATED,
                      {'external': name, 'member': None, 'kept': seat.holder if seat is not None else None,
                       'why': 'role power', 'unbound': row_id})
            continue
        roles.add_member(conn, pi_member(role, row_id, key, name, stamp, JOINED_HOW))
        seat = roles.binding(conn, role)
        free = seat is None or (seat.holder is None and seat.reserved_for is None)
        if free:
            revision = roles.move_seat(conn, role, seat.revision if seat is not None else None, holder=row_id,
                                       reserved_for=None, fence_hash=None, claim_tip=None, since=stamp)
            roles.log(conn, stamp, role, revision, row_id, MIGRATED, {'external': name, 'from': None, 'to': row_id})
        else:
            kept = (seat.holder or seat.reserved_for) if seat is not None else None
            _unbind(conn, key, row_id, name)
            roles.log(conn, stamp, role, seat.revision if seat is not None else 0, row_id, MIGRATED,
                      {'external': name, 'member': row_id, 'kept': kept, 'unbound': row_id,
                       'why': 'held' if seat is not None and seat.holder else 'reserved'})


def _unbind(conn: Connection, key: int, row_id: str, name: str) -> None:
    """Review I2: the Pi row no longer acts for the role: its name cleared in the upgrade's write, and its state
    file's `bound` (this name only) dropped once the upgrade commits (review M8: a rollback keeps both). Its jobs,
    grant and outbox stay keyed as they were."""
    with classified(conn.path):
        conn.execute('UPDATE sessions SET name = NULL WHERE id = ?', (key,))
    after_commit(conn, lambda: _drop_bound(row_id, name))


def _drop_bound(row_id: str, name: str) -> None:
    """The state's `bound` naming `name` dropped under the core lock, a writer's wait; best effort (review M6, M7: an
    id off core.ROW_ID, no state, or a lock still held -> left; `pi session leave` or a join heals it:
    sessions_pi_session.drop_stale_bound)."""
    with contextlib.suppress(OSError, ValueError, core.LockBusy):
        state = core.state_file(core.pi_state_dir(os.environ), row_id)
        with core.locked(core.lock_file(state), STATE_LOCK_WAIT_S):
            data = json.loads(state.read_text(encoding='utf-8'))
            bound = data.get(core.KEY_BOUND) if isinstance(data, dict) else None
            if isinstance(bound, dict) and bound.get(core.BOUND_NAME) == name:
                data.pop(core.KEY_BOUND)
                core.write_atomic(state, data)
