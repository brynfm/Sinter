"""Schema 22's rows (j508, spec docs/2026-12-14-j508-role-handover-spec.md D1, D6): role_members (chats registered to
a role), role_bindings (one seat per role; revision +1 on every move; rows never deleted), role_notes (release notes,
one per revision), role_log (each role verb's line). Store only: no identity, text or output. sessions_store reaches
this module lazily, so either loads first."""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass

from sessions_store import Connection, classified, get_setting, set_setting

ROLE_NOTE_TEXT_MAX = 8000  # chars of a release note's text (spec D1)
COORDINATOR = 'coordinator'  # the role coordinator.data mirrors (spec D6)
OWN_JOBS_KEY = 'role_own_jobs'  # settings: row -> the jobs it keeps whatever role it holds (sessions_role_work's rules)
MIRROR_KEYS = ('holder', 'holderPid', 'holderProcStart')  # coordinator.data's holder fields: the binding's alone

ROLE_DDL: tuple[str, ...] = (
    """CREATE TABLE IF NOT EXISTS role_members (
        role TEXT NOT NULL, member_id TEXT NOT NULL, session_row INTEGER,
        harness TEXT NOT NULL,  -- no CHECK: a new harness needs no table rebuild (d230)
        pid INTEGER, proc_start TEXT, label TEXT NOT NULL, joined_at TEXT NOT NULL, joined_how TEXT NOT NULL,
        left_at TEXT, PRIMARY KEY (role, member_id))""",
    """CREATE TABLE IF NOT EXISTS role_bindings (
        role TEXT NOT NULL PRIMARY KEY, holder TEXT, reserved_for TEXT, since TEXT NOT NULL,
        revision INTEGER NOT NULL, fence_hash TEXT, claim_tip TEXT)""",
    """CREATE TABLE IF NOT EXISTS role_notes (
        role TEXT NOT NULL, revision INTEGER NOT NULL, written_by TEXT NOT NULL, at TEXT NOT NULL,
        facts TEXT NOT NULL, text TEXT NOT NULL, PRIMARY KEY (role, revision))""",
    """CREATE TABLE IF NOT EXISTS role_log (
        at TEXT NOT NULL, role TEXT NOT NULL, revision INTEGER NOT NULL, member_id TEXT, action TEXT NOT NULL,
        detail TEXT NOT NULL)""",
)
_MEMBER = 'role, member_id, session_row, harness, pid, proc_start, label, joined_at, joined_how, left_at'
_MEMBER_READ = f'{_MEMBER}, chat_member'  # schema 25's column last: Member's default keeps older constructors


class SeatChanged(Exception):
    """The seat moved since the caller read it (stale revision, or a first claim beaten): nothing written."""


@dataclass(frozen=True)
class Member:
    role: str
    member_id: str  # str(session_row) for Claude; minted `codex-<8 hex>` for Codex; the Pi row id as is (`pi-...`)
    session_row: int | None
    harness: str
    pid: int | None
    proc_start: str | None
    label: str
    joined_at: str
    joined_how: str
    left_at: str | None
    chat_member: str | None = None  # schema 25 (j614 S6 P8): a Codex member's chat_members.member_id; None = unknown


@dataclass(frozen=True)
class Binding:
    role: str
    holder: str | None  # a member_id; None = vacant
    reserved_for: str | None  # vacant but held for this member_id
    since: str
    revision: int
    fence_hash: str | None  # always NULL now; one an older version stored opens nothing
    claim_tip: str | None


@dataclass(frozen=True)
class Note:
    role: str
    revision: int
    written_by: str
    at: str
    facts: dict
    text: str


def create_tables(conn: sqlite3.Connection) -> None:
    """Schema 22's tables, for sessions_store's create and its 21 -> 22 upgrade (one source for both). Empty: no
    binding at install; a project's fence starts at its first claim."""
    for statement in ROLE_DDL:
        conn.execute(statement)


def add_chat_member(conn: sqlite3.Connection) -> None:
    """Schema 25 (j614 S6 P8): role_members gains nullable chat_member; existing rows NULL. Skipped when there (a
    create() store and its 24 -> 25 step alike)."""
    if 'chat_member' not in {found[1] for found in conn.execute('PRAGMA table_info(role_members)')}:
        conn.execute('ALTER TABLE role_members ADD COLUMN chat_member TEXT')


# -- members ---------------------------------------------------------------------------------------------------------

def _member_read(conn: sqlite3.Connection) -> str:
    """The member columns to select: chat_member, or NULL in its place on a store before schema 25 (a foreign read
    never upgrades, review T2R7). Seen once, kept on the connection."""
    kept = getattr(conn, '__dict__', {})
    if not kept.get('role_chat_member'):
        if 'chat_member' not in {found[1] for found in conn.execute('PRAGMA table_info(role_members)')}:
            return f'{_MEMBER}, NULL'
        kept['role_chat_member'] = True
    return _MEMBER_READ


def member(conn: Connection, role: str, member_id: str) -> Member | None:
    with classified(conn.path):
        found = conn.execute(f'SELECT {_member_read(conn)} FROM role_members WHERE role = ? AND member_id = ?',
                             (role, member_id)).fetchone()
    return Member(*found) if found is not None else None


def members(conn: Connection, role: str) -> list[Member]:
    """Every member row of `role`, left ones included (left_at set), by join time."""
    with classified(conn.path):
        return [Member(*found) for found in conn.execute(
            f'SELECT {_member_read(conn)} FROM role_members WHERE role = ? ORDER BY joined_at, member_id', (role,))]


def add_member(conn: Connection, row: Member) -> None:
    """A member joins. One already there (left or not) is re-activated in its own row: left_at NULL, its process
    and label refreshed; joined_at and joined_how keep the first join (the log keeps each). chat_member written
    only when the row names one: a rejoin without it keeps the link."""
    with classified(conn.path):
        conn.execute(f'INSERT INTO role_members ({_MEMBER_READ}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?) '
                     'ON CONFLICT (role, member_id) DO UPDATE SET left_at = NULL, pid = excluded.pid, '
                     'proc_start = excluded.proc_start, label = excluded.label, '
                     'chat_member = COALESCE(excluded.chat_member, chat_member)',
                     (row.role, row.member_id, row.session_row, row.harness, row.pid, row.proc_start, row.label,
                      row.joined_at, row.joined_how, row.chat_member))


def set_row(conn: Connection, role: str, member_id: str, row: int) -> None:
    """The sessions row that has this member's jobs. add_member never changes one on a rejoin."""
    with classified(conn.path):
        conn.execute('UPDATE role_members SET session_row = ? WHERE role = ? AND member_id = ?', (row, role, member_id))


def set_left(conn: Connection, role: str, member_id: str, at: str) -> None:
    with classified(conn.path):
        conn.execute('UPDATE role_members SET left_at = ? WHERE role = ? AND member_id = ?', (at, role, member_id))


def refresh_process(conn: Connection, member_id: str, pid: int, proc_start: str) -> None:
    """A Claude member's current process, in every role it belongs to (each role command refreshes it)."""
    with classified(conn.path):
        conn.execute('UPDATE role_members SET pid = ?, proc_start = ? WHERE member_id = ?', (pid, proc_start, member_id))


# -- the seat --------------------------------------------------------------------------------------------------------

def binding(conn: Connection, role: str) -> Binding | None:
    with classified(conn.path):
        found = conn.execute('SELECT role, holder, reserved_for, since, revision, fence_hash, claim_tip '
                             'FROM role_bindings WHERE role = ?', (role,)).fetchone()
    return Binding(*found) if found is not None else None


def move_seat(conn: Connection, role: str, seen_revision: int | None, *, holder: str | None, reserved_for: str | None,
              fence_hash: str | None, claim_tip: str | None, since: str) -> int:
    """The seat's next state, compare-and-set on the revision the caller read; returns the new revision. None = the
    role's first claim: revision 1 (a row already there -> SeatChanged). The caller holds the write transaction. A
    row is never deleted, so a revision never repeats (ABA)."""
    if holder is not None and reserved_for is not None:
        raise ValueError('a seat is held or reserved, never both')
    with classified(conn.path):
        if seen_revision is None:
            try:
                conn.execute('INSERT INTO role_bindings (role, holder, reserved_for, since, revision, fence_hash, '
                             'claim_tip) VALUES (?, ?, ?, ?, 1, ?, ?)',
                             (role, holder, reserved_for, since, fence_hash, claim_tip))
            except sqlite3.IntegrityError as error:
                if binding(conn, role) is None:
                    raise  # not a lost race (NOT NULL): a caller bug stays visible
                raise SeatChanged(role) from error
            return 1
        moved = conn.execute('UPDATE role_bindings SET holder = ?, reserved_for = ?, since = ?, revision = revision + 1, '
                             'fence_hash = ?, claim_tip = ? WHERE role = ? AND revision = ?',
                             (holder, reserved_for, since, fence_hash, claim_tip, role, seen_revision)).rowcount
    if moved == 0:
        raise SeatChanged(role)
    return seen_revision + 1


# -- notes and log ---------------------------------------------------------------------------------------------------

def write_note(conn: Connection, role: str, revision: int, written_by: str, at: str, facts: Mapping,
               text: str) -> None:
    """The release note for `revision`; text over ROLE_NOTE_TEXT_MAX -> ValueError before any write."""
    if len(text) > ROLE_NOTE_TEXT_MAX:
        raise ValueError(f'note text is {len(text)} characters, over {ROLE_NOTE_TEXT_MAX}')
    with classified(conn.path):
        conn.execute('INSERT INTO role_notes (role, revision, written_by, at, facts, text) VALUES (?, ?, ?, ?, ?, ?)',
                     (role, revision, written_by, at, json.dumps(dict(facts)), text))


def latest_note(conn: Connection, role: str) -> Note | None:
    with classified(conn.path):
        found = conn.execute('SELECT role, revision, written_by, at, facts, text FROM role_notes WHERE role = ? '
                             'ORDER BY revision DESC LIMIT 1', (role,)).fetchone()
    if found is None:
        return None
    facts = json.loads(found[4])
    return Note(found[0], found[1], found[2], found[3], facts if isinstance(facts, dict) else {}, found[5])


def log(conn: Connection, at: str, role: str, revision: int, member_id: str | None, action: str,
        detail: Mapping) -> None:
    """One role_log line; `detail` as JSON. Seat changes (claim, release, takeover) carry {"from": <holder before or
    null>, "to": <holder after or null>}."""
    with classified(conn.path):
        conn.execute('INSERT INTO role_log (at, role, revision, member_id, action, detail) VALUES (?, ?, ?, ?, ?, ?)',
                     (at, role, revision, member_id, action, json.dumps(dict(detail))))


# -- own jobs --------------------------------------------------------------------------------------------------------

def own_job_lists(conn: Connection) -> dict[str, list[int]]:
    """Each row's own jobs, by the row's number as text; a damaged entry left out."""
    found = get_setting(conn, OWN_JOBS_KEY)
    return {row: [number for number in jobs if type(number) is int]
            for row, jobs in (found.items() if isinstance(found, dict) else ()) if isinstance(jobs, list)}


# -- the coordinator mirror and merges -------------------------------------------------------------------------------

def mirror_fields(conn: Connection) -> dict | None:
    """coordinator.data's holder fields as the coordinator binding sets them (spec D6). None: no binding (the
    caller's dict stands). {}: a Codex holder, vacant or reserved (fields absent: readers see no coordinator). A
    Claude holder: its conversation id, pid and process start (a NULL one left out)."""
    with classified(conn.path):
        found = conn.execute(
            'SELECT b.holder, m.harness, m.pid, m.proc_start, s.conversation_id FROM role_bindings AS b '
            'LEFT JOIN role_members AS m ON m.role = b.role AND m.member_id = b.holder '
            'LEFT JOIN sessions AS s ON s.id = m.session_row WHERE b.role = ?', (COORDINATOR,)).fetchone()
    if found is None:
        return None
    _, harness, pid, proc_start, conversation_id = found
    if harness != 'claude' or conversation_id is None:
        return {}
    fields: dict = {'holder': conversation_id}
    if pid is not None:
        fields['holderPid'] = pid
    if proc_start is not None:
        fields['holderProcStart'] = proc_start
    return fields


def repoint(conn: Connection, gone: int, into: int, stamp: str) -> None:
    """Row `gone` merging into `into` (store._merge only, before `gone` goes): every role key naming it names `into`.
    Both members of one role: the earlier joined row kept (process fields from `into`'s row), active when either was;
    a 'merge' log line. Its own jobs join `into`'s: they stay out of a role's work."""
    old, new = str(gone), str(into)
    pairs = conn.execute('SELECT a.role, a.joined_at, b.joined_at, a.left_at IS NULL OR b.left_at IS NULL, b.pid, b.proc_start '
                         'FROM role_members AS a JOIN role_members AS b ON b.role = a.role AND b.member_id = ? '
                         'WHERE a.member_id = ?', (new, old)).fetchall()
    for role, old_joined, new_joined, active, new_pid, new_start in pairs:
        kept, dropped = (old, new) if old_joined < new_joined else (new, old)
        conn.execute('DELETE FROM role_members WHERE role = ? AND member_id = ?', (role, dropped))
        conn.execute('UPDATE role_members SET pid = ?, proc_start = ? WHERE role = ? AND member_id = ?',
                     (new_pid, new_start, role, kept))
        if active:
            conn.execute('UPDATE role_members SET left_at = NULL WHERE role = ? AND member_id = ?', (role, kept))
    conn.execute('UPDATE role_members SET session_row = ? WHERE session_row = ?', (into, gone))
    for statement in ('UPDATE role_members SET member_id = ? WHERE member_id = ?',
                      'UPDATE role_bindings SET holder = ? WHERE holder = ?',
                      'UPDATE role_bindings SET reserved_for = ? WHERE reserved_for = ?',
                      'UPDATE role_notes SET written_by = ? WHERE written_by = ?',
                      'UPDATE role_log SET member_id = ? WHERE member_id = ?'):
        conn.execute(statement, (new, old))
    for role, old_joined, new_joined, *_ in pairs:
        seat = conn.execute('SELECT revision FROM role_bindings WHERE role = ?', (role,)).fetchone()
        conn.execute('INSERT INTO role_log (at, role, revision, member_id, action, detail) VALUES (?, ?, ?, ?, ?, ?)',
                     (stamp, role, seat[0] if seat is not None else 0, new, 'merge',
                      json.dumps({'from': old, 'to': new, 'joined_at': min(old_joined, new_joined)})))
    from sessions_seat_move import merged  # call time: it imports this module
    merged(conn, old, new)
    own = own_job_lists(conn)
    if joining := own.pop(old, None):
        set_setting(conn, OWN_JOBS_KEY, {**own, new: sorted({*own.get(new, ()), *joining})})
