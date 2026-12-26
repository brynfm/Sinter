"""Schema 23's rows (S2 messaging, spec docs/s2/2026-12-14-s2-messaging-spec.md D1): chat_members (Codex chats; one
live row, pending or member, per thread hash; rows never deleted), messages (AUTOINCREMENT: an id never comes back),
msg_log (one line per msg verb event; rows past MSG_LOG_DAYS dropped at write), jobs.prefer_harness/prefer_model
(D8). Store only: no identity, text or output. sessions_store reaches this module lazily, so either loads first."""
from __future__ import annotations

import contextlib
import functools
import json
import re
import secrets
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import role_identity as identity
from role_identity import HARNESSES  # S1's harness names, the only ones written (plan rev 2.1 R3)
from sessions_base import DATABASE, STAMP_FORMAT, Refusal, _stamp
from sessions_store import Connection, StoreError, classified
import harness_table
import role_note_text as note_text
import sessions_role_store as roles

CHAT_GONE = 'has left the message box: nobody works there'  # after a role member's name
MSG_BODY_DAYS = 30  # a collected body is cleared this long after collection; row, hash and receipt kept (spec D1)
MSG_LOG_DAYS = 90  # msg_log rows older than this go at the next log write (spec D1)
STATES = ('pending', 'member', 'left', 'revoked')
LIVE = ('pending', 'member')  # at most one such row per thread hash
KINDS = ('note', 'question', 'finding', 'reply')  # labels only, never authority (spec D3)
UNCOLLECTED_PER_RECIPIENT = 50  # uncollected messages one member or role may hold
JOB_COLUMNS = ('prefer_harness', 'prefer_model')  # spec D8: no CHECK, validated in code
AGREEMENT = Path('.claude', 'rules', 'sessions.md')  # a project's agreement: msg_root's test for a main tree
CODEX_ID_TRIES = 64  # 8 hex digits: a clash is rare; a run of them means a broken random source
SHA256_HEX = re.compile('[0-9a-f]{64}')  # the only thread_hash / code_hash written: never a raw id or code
GIT_FAILED = 'cannot tell which store this worktree uses: git failed'
UNREAD = "cannot tell which store this worktree uses: the main tree's AGENTS.md cannot be read"
NOT_SCHEMA_23 = ('table {table} holds columns {found}, not schema 23\'s ({wanted}): an interim build made it; '
                 'nothing upgraded. Way out: keep its rows aside with `ALTER TABLE {table} RENAME TO {table}_interim` '
                 '(any sqlite3 tool), then rerun')

MSG_DDL: tuple[str, ...] = (
    """CREATE TABLE IF NOT EXISTS chat_members (
        member_id TEXT PRIMARY KEY, harness TEXT NOT NULL,  -- no CHECK: HARNESSES in code (S1 d230)
        label TEXT NOT NULL, thread_hash TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('pending', 'member', 'left', 'revoked')),
        code_hash TEXT, code_expires TEXT, joined_at TEXT, admitted_at TEXT, admitted_by TEXT, ended_at TEXT,
        ended_by TEXT)""",
    "CREATE UNIQUE INDEX IF NOT EXISTS chat_members_live_thread ON chat_members (thread_hash) "
    "WHERE state IN ('pending', 'member')",
    "CREATE INDEX IF NOT EXISTS chat_members_pending_code ON chat_members (code_hash) WHERE state = 'pending'",
    """CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT, from_member TEXT NOT NULL, from_harness TEXT NOT NULL,
        to_member TEXT, to_role TEXT, kind TEXT NOT NULL CHECK (kind IN ('note', 'question', 'finding', 'reply')),
        reply_to INTEGER, body TEXT, body_hash TEXT NOT NULL, created_at TEXT NOT NULL, collected_at TEXT,
        collected_by TEXT, body_cleared_at TEXT, CHECK ((to_member IS NULL) != (to_role IS NULL)))""",
    'CREATE INDEX IF NOT EXISTS messages_to_member ON messages (to_member, collected_at)',
    'CREATE INDEX IF NOT EXISTS messages_to_role ON messages (to_role, collected_at)',
    'CREATE INDEX IF NOT EXISTS messages_from ON messages (from_member, created_at)',
    """CREATE TABLE IF NOT EXISTS msg_log (
        at TEXT NOT NULL, member_id TEXT, action TEXT NOT NULL, detail TEXT NOT NULL)""",
    'CREATE INDEX IF NOT EXISTS msg_log_at ON msg_log (at)',
)
_MEMBER = ('member_id, harness, label, thread_hash, state, code_hash, code_expires, joined_at, admitted_at, '
           'admitted_by, ended_at, ended_by')
_MESSAGE = ('id, from_member, from_harness, to_member, to_role, kind, reply_to, body, body_hash, created_at, '
            'collected_at, collected_by, body_cleared_at')
_MESSAGE_INSERT = _MESSAGE.removeprefix('id, ')
# Every key naming a Claude sessions row as str(id), repointed by a merge (a Pi chat's keys are its row id, `pi-...`:
# no Pi merge exists; a takeover repoints them, sessions_outside_takeover). Text keys: not in
# sessions_merge_proof._REFERENCES (spec D1).
_MEMBER_KEYS = ('UPDATE messages SET from_member = ? WHERE from_member = ?',
                'UPDATE messages SET to_member = ? WHERE to_member = ?',
                'UPDATE messages SET collected_by = ? WHERE collected_by = ?',
                'UPDATE msg_log SET member_id = ? WHERE member_id = ?',
                'UPDATE chat_members SET admitted_by = ? WHERE admitted_by = ?',
                'UPDATE chat_members SET ended_by = ? WHERE ended_by = ?')


@dataclass(frozen=True)
class ChatMember:
    member_id: str  # `codex-<8 hex>`, mint_codex_id
    harness: str  # one of role_identity.HARNESSES
    label: str
    thread_hash: str  # sha256 hex of the thread id, never the id
    state: str  # one of STATES
    code_hash: str | None  # sha256 hex of the admission code, never the code; None once the row leaves pending
    code_expires: str | None
    joined_at: str | None
    admitted_at: str | None
    admitted_by: str | None  # the admitting caller's member id (a Claude row: str(id))
    ended_at: str | None
    ended_by: str | None


@dataclass(frozen=True)
class Message:
    id: int  # insert_message ignores it (pass 0): the store assigns the next, never a reused one
    from_member: str  # a member id: str(sessions row) for Claude or Pi, `codex-...` for Codex
    from_harness: str  # one of role_identity.HARNESSES
    to_member: str | None  # exactly one of to_member, to_role
    to_role: str | None
    kind: str  # one of KINDS
    reply_to: int | None
    body: str | None  # None once cleared (body_cleared_at set)
    body_hash: str
    created_at: str
    collected_at: str | None
    collected_by: str | None
    body_cleared_at: str | None


# -- the schema ------------------------------------------------------------------------------------------------------

def _shape(conn: sqlite3.Connection, table: str) -> list[tuple]:
    """PRAGMA table_info's rows, the column number dropped: name, type, not null, default, key."""
    return [tuple(found)[1:] for found in conn.execute(f'PRAGMA table_info({table})')]


@functools.cache
def _shapes() -> dict[str, list[tuple]]:
    """Each table's columns as MSG_DDL makes them, read off an empty in-memory database (one source: the DDL)."""
    with contextlib.closing(sqlite3.connect(':memory:')) as model:
        for statement in MSG_DDL:
            model.execute(statement)
        return {table: _shape(model, table) for table in ('chat_members', 'messages', 'msg_log')}


def create_tables(conn: sqlite3.Connection) -> None:
    """Schema 23's tables, for sessions_store's create and its 22 -> 23 upgrade (one source for both). Empty. A table
    there already of another shape (an interim S2 build; IF NOT EXISTS keeps it; review T2-M2, as schema 21's F6):
    StoreError, in the caller's transaction, before user_version moves. Tables first, so the shape is named before an
    index trips on a missing column."""
    tables = [statement for statement in MSG_DDL if statement.startswith('CREATE TABLE')]
    for statement in tables:
        conn.execute(statement)
    for table, wanted in _shapes().items():
        found = _shape(conn, table)
        if found != wanted:
            raise StoreError(getattr(conn, 'path', None), NOT_SCHEMA_23.format(
                table=table, found=', '.join(row[0] for row in found), wanted=', '.join(row[0] for row in wanted)))
    for statement in MSG_DDL:
        if statement not in tables:
            conn.execute(statement)


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f'PRAGMA table_info({table})')]


def add_job_columns(conn: sqlite3.Connection) -> None:
    """jobs gains JOB_COLUMNS (ALTER TABLE ADD COLUMN, no CHECK); one already there is left. In create() after
    _rebuild_jobs_v17: else its rebuild finds columns it has no place for."""
    held = _columns(conn, 'jobs')
    for name in JOB_COLUMNS:
        if name not in held:
            conn.execute(f'ALTER TABLE jobs ADD COLUMN {name} TEXT')


def carry_job_columns(conn: sqlite3.Connection, table: str) -> None:
    """The jobs rebuild's new `table` (sessions_store._remake_jobs) gains each JOB_COLUMNS name the old jobs table
    holds, so it is copied, never refused as hand-added. Only a store set back from 23 holds one (a test's older
    shape); a real 16 holds none."""
    held, made = _columns(conn, 'jobs'), _columns(conn, table)
    for name in JOB_COLUMNS:
        if name in held and name not in made:
            conn.execute(f'ALTER TABLE {table} ADD COLUMN {name} TEXT')


SESSION, OWNER_JOIN = 'session', 'owner-join'  # harnesses.json `membership`: Claude by session, Codex by owner code
EXTENSION_JOIN, LATER = 'extension-join', 'later'  # Pi by its own `pi session join` (j614 S2b); no route yet


def membership(harness: str | None) -> str | None:
    """harnesses.json `membership` of a harness, None when unknown (j676 ratchet: read the table, never compare names)."""
    return harness_table.get(harness).membership if harness in harness_table.names() else None


def msg_root(caller_root: Path) -> Path:
    """The project folder whose store every msg verb opens: the git common dir's parent (the main tree) when it holds
    the agreement (AGREEMENT) or is set up for Codex (is_set_up), else `caller_root`; no
    repository: `caller_root`. git failing or timing out: Refusal GIT_FAILED, never a silent fall back to the caller's
    own store (controller ruling; S1's fence refuses alike).
    Awaits T0 item 3 (do worktrees resolve their own store?) before the plan keeps the main-tree rule."""
    try:
        database = identity.project_db(caller_root)
    except identity.ProjectUnknown as error:
        raise Refusal(GIT_FAILED) from error
    if database is None:
        return caller_root
    main = identity.project_main(database)
    if (main / AGREEMENT).is_file():
        return main
    from sessions_setup_agents import is_set_up  # here, not at the top: it sits above this part
    try:
        return main if is_set_up(main) else caller_root
    except OSError as error:
        raise Refusal(UNREAD) from error


def readable_root(caller_root: Path) -> Path | None:
    """msg_root for a command that only adds a line of messages to its own output and goes on without it: None when
    that store is unknown or not there. A main tree runs no git."""
    try:
        project = caller_root if (caller_root / '.git').is_dir() else msg_root(caller_root)
    except Refusal:
        return None
    return project if (project / DATABASE).is_file() else None


def task_root(caller_root: Path) -> Path:
    """msg_root for a read on every listing (open tasks, their release): git only in a worktree (`.git` a file), where
    the main tree's store holds the tasks; a main tree or a folder with no `.git` answers itself, as msg_root does."""
    return msg_root(caller_root) if (caller_root / '.git').is_file() else caller_root


def require_hash(field: str, value: str | None, *, optional: bool = False) -> None:
    """ValueError unless `value` is a sha256 hex digest (64 lowercase hex; None too when `optional`). Every writer of
    thread_hash or code_hash calls it first (review T2-I1). The message names the field, never the value."""
    if value is None and optional:
        return
    if not isinstance(value, str) or SHA256_HEX.fullmatch(value) is None:
        raise ValueError(f'{field} must be a sha256 hex digest (64 lowercase hex): nothing written')


def _harness(harness: str) -> None:
    if harness not in HARNESSES:
        raise ValueError(f'unknown harness {harness!r}: one of {", ".join(HARNESSES)}')


# -- chat members ----------------------------------------------------------------------------------------------------

def mint_codex_id(conn: Connection) -> str:
    """A new Codex member id, `codex-<8 hex>`, held by no chat_members or role_members row (S1's role join mints here
    too). The caller holds the write transaction, so the id is still free when its row goes in."""
    with classified(conn.path):
        for _ in range(CODEX_ID_TRIES):
            candidate = f'codex-{secrets.token_hex(4)}'
            if conn.execute('SELECT 1 FROM chat_members WHERE member_id = ? UNION ALL '
                            'SELECT 1 FROM role_members WHERE member_id = ?', (candidate, candidate)).fetchone() is None:
                return candidate
    raise RuntimeError(f'no free Codex member id in {CODEX_ID_TRIES} draws')


def chat_member(conn: Connection, member_id: str) -> ChatMember | None:
    with classified(conn.path):
        found = conn.execute(f'SELECT {_MEMBER} FROM chat_members WHERE member_id = ?', (member_id,)).fetchone()
    return ChatMember(*found) if found is not None else None


def chat_named(chat: ChatMember) -> str:
    """A chat for the user's eye: its label, the chat's own text cleaned to one line, and its id."""
    return f'{note_text.one_line(chat.label)} ({chat.member_id})'


def chat_member_by_thread(conn: Connection, thread_hash: str) -> ChatMember | None:
    """The thread's live row (pending or member); None when it has none."""
    with classified(conn.path):
        found = conn.execute(f'SELECT {_MEMBER} FROM chat_members WHERE thread_hash = ? AND state IN (?, ?)',
                             (thread_hash, *LIVE)).fetchone()
    return ChatMember(*found) if found is not None else None


def is_shut_out(conn: Connection, member_id: str, since: str) -> bool:
    """Whether that chat was thrown out at `since` or later, or was never let in: one that left was not. A chat let in again
    has a new id: its thread tells it."""
    chat = chat_member(conn, member_id)
    if chat is None or chat.state == 'revoked':
        return True
    with classified(conn.path):  # 'expired': its code ran out, nobody threw it out
        return conn.execute("SELECT 1 FROM chat_members WHERE thread_hash = ? AND state = 'revoked' AND ended_by != 'expired' "
                            'AND ended_at >= ? LIMIT 1', (chat.thread_hash, since)).fetchone() is not None


def was_revoked(conn: Connection, thread_hash: str) -> bool:
    """Someone here ended this thread's membership (a pending row ended only to make room does not count)."""
    with classified(conn.path):
        return conn.execute("SELECT 1 FROM chat_members WHERE thread_hash = ? AND state = 'revoked' AND "
                            "ended_by != 'expired' LIMIT 1", (thread_hash,)).fetchone() is not None


def insert_pending(conn: Connection, row: ChatMember) -> None:
    """A join's pending row, as given. Not pending, a harness outside HARNESSES, or a thread_hash / code_hash (None
    allowed) that is not sha256 hex: ValueError, nothing written. A live row already there for the thread:
    sqlite3.IntegrityError (the caller checks chat_member_by_thread first)."""
    _harness(row.harness)
    require_hash('thread_hash', row.thread_hash)
    require_hash('code_hash', row.code_hash, optional=True)
    if row.state != 'pending':
        raise ValueError(f'a new chat row is pending, not {row.state!r}')
    with classified(conn.path):
        conn.execute(f'INSERT INTO chat_members ({_MEMBER}) VALUES ({", ".join("?" * 12)})',
                     (row.member_id, row.harness, row.label, row.thread_hash, row.state, row.code_hash,
                      row.code_expires, row.joined_at, row.admitted_at, row.admitted_by, row.ended_at, row.ended_by))


def set_state(conn: Connection, member_id: str, state: str, at: str, by: str) -> bool:
    """A live row moves on: 'member' (from pending; admitted_at/by) or 'left'/'revoked' (from pending or member;
    ended_at/by). The code hash goes with pending (a spent code never matches again). False: no such live row, nothing
    written. Any other state: ValueError."""
    before: tuple[str, ...]
    if state == 'member':
        sets, before = 'admitted_at = ?, admitted_by = ?', ('pending',)
    elif state in ('left', 'revoked'):
        sets, before = 'ended_at = ?, ended_by = ?', LIVE
    else:
        raise ValueError(f'a chat row moves to member, left or revoked, not {state!r}')
    with classified(conn.path):
        moved = conn.execute(f'UPDATE chat_members SET state = ?, {sets}, code_hash = NULL, code_expires = NULL '
                             f'WHERE member_id = ? AND state IN ({", ".join("?" * len(before))})',
                             (state, at, by, member_id, *before)).rowcount
    return moved > 0


def set_code(conn: Connection, member_id: str, code_hash: str, code_expires: str, joined_at: str, label: str) -> bool:
    """A pending row's new admission code (its chat joins again after the code expired): code hash, expiry, join time
    and label replaced. False: no such pending row, nothing written."""
    require_hash('code_hash', code_hash)  # review T2-I1: only a sha256 hex ever reaches the store
    with classified(conn.path):
        return conn.execute("UPDATE chat_members SET code_hash = ?, code_expires = ?, joined_at = ?, label = ? "
                            "WHERE member_id = ? AND state = 'pending'",
                            (code_hash, code_expires, joined_at, label, member_id)).rowcount > 0


def live_members(conn: Connection) -> list[ChatMember]:
    """Every live row (pending or member), oldest join first."""
    with classified(conn.path):
        found = conn.execute(f'SELECT {_MEMBER} FROM chat_members WHERE state IN (?, ?) ORDER BY joined_at, member_id',
                             LIVE).fetchall()
    return [ChatMember(*row) for row in found]


# -- messages --------------------------------------------------------------------------------------------------------

def _messages(conn: Connection, where: str, values: Iterable[object]) -> list[Message]:
    with classified(conn.path):
        return [Message(*found) for found in conn.execute(f'SELECT {_MESSAGE} FROM messages {where}', tuple(values))]


def insert_message(conn: Connection, row: Message) -> int:
    """The new message's id (row.id ignored). A harness outside HARNESSES, an unknown kind, or not exactly one of
    to_member and to_role: ValueError, nothing written."""
    _harness(row.from_harness)
    if row.kind not in KINDS:
        raise ValueError(f'unknown kind {row.kind!r}: one of {", ".join(KINDS)}')
    if (row.to_member is None) == (row.to_role is None):
        raise ValueError('a message goes to one member or one role')
    with classified(conn.path):
        number = conn.execute(
            f'INSERT INTO messages ({_MESSAGE_INSERT}) VALUES ({", ".join("?" * 12)})',
            (row.from_member, row.from_harness, row.to_member, row.to_role, row.kind, row.reply_to, row.body,
             row.body_hash, row.created_at, row.collected_at, row.collected_by, row.body_cleared_at)).lastrowid
    assert number is not None  # the INSERT made a row
    return number


def message(conn: Connection, id: int) -> Message | None:  # noqa: A002 -- the plan's interface name
    found = _messages(conn, 'WHERE id = ?', (id,))
    return found[0] if found else None


def find_duplicate(conn: Connection, from_member: str, to_member: str | None, to_role: str | None, kind: str,
                   reply_to: int | None, body_hash: str, since: str) -> int | None:
    """The newest message with this whole key created at or after `since`, collected or not (spec D3 dedupe)."""
    with classified(conn.path):
        found = conn.execute('SELECT id FROM messages WHERE from_member = ? AND to_member IS ? AND to_role IS ? '
                             'AND kind = ? AND reply_to IS ? AND body_hash = ? AND created_at >= ? '
                             'ORDER BY id DESC LIMIT 1',
                             (from_member, to_member, to_role, kind, reply_to, body_hash, since)).fetchone()
    return found[0] if found is not None else None


def uncollected(conn: Connection, to_members: Iterable[str], to_roles: Iterable[str], limit: int) -> list[Message]:
    """Uncollected messages to any of `to_members` or `to_roles`, oldest first, at most `limit`."""
    members, held = tuple(to_members), tuple(to_roles)
    targets = [f'{column} IN ({", ".join("?" * len(names))})' for column, names in (('to_member', members),
                                                                                    ('to_role', held)) if names]
    if not targets:
        return []
    return _messages(conn, f'WHERE collected_at IS NULL AND ({" OR ".join(targets)}) ORDER BY id LIMIT ?',
                     (*members, *held, limit))


def collect(conn: Connection, ids: Iterable[int], at: str, by: str) -> None:
    """Marks `ids` collected at `at` by `by`; one collected already keeps its first receipt."""
    with classified(conn.path):
        conn.executemany('UPDATE messages SET collected_at = ?, collected_by = ? WHERE id = ? AND collected_at IS NULL',
                         [(at, by, number) for number in ids])


def sent_by(conn: Connection, member_id: str, all_: bool) -> list[Message]:
    """`member_id`'s sent messages, oldest first: those whose body is not cleared yet (uncollected, or collected
    within MSG_BODY_DAYS); `all_`: every one."""
    return _messages(conn, 'WHERE from_member = ?' + ('' if all_ else ' AND body_cleared_at IS NULL') + ' ORDER BY id',
                     (member_id,))


def count_uncollected(conn: Connection, to_member: str | None = None, to_role: str | None = None,
                      from_member: str | None = None) -> int:
    """Uncollected messages matching every filter given (none given: all of them)."""
    filters = [(column, value) for column, value in (('to_member', to_member), ('to_role', to_role),
                                                     ('from_member', from_member)) if value is not None]
    where = ''.join(f' AND {column} = ?' for column, _ in filters)
    with classified(conn.path):
        return conn.execute(f'SELECT COUNT(*) FROM messages WHERE collected_at IS NULL{where}',
                            tuple(value for _, value in filters)).fetchone()[0]


def sent_since(conn: Connection, member_id: str, since: str) -> int:
    with classified(conn.path):
        return conn.execute('SELECT COUNT(*) FROM messages WHERE from_member = ? AND created_at >= ?',
                            (member_id, since)).fetchone()[0]


def roles_held_by(conn: Connection, member_id: str) -> tuple[str, ...]:
    """The roles whose S1 seat `member_id`, a role member or a chat, holds now (a reservation is not holding), by name."""
    with classified(conn.path):
        held = conn.execute('SELECT role, holder FROM role_bindings WHERE holder IS NOT NULL ORDER BY role').fetchall()
    return tuple(role for role, holder in held if member_id in (holder, _chat_id(conn, role, holder)))


def roles_kept_for(conn: Connection, chat_id: str) -> tuple[str, ...]:
    """The roles that wait for a member of chat `chat_id` to claim them, by name."""
    with classified(conn.path):
        kept = conn.execute('SELECT role, reserved_for FROM role_bindings WHERE reserved_for IS NOT NULL ORDER BY role')
        waiting = kept.fetchall()
    return tuple(role for role, member in waiting if chat_id == _chat_id(conn, role, member))


def _chat_id(conn: Connection, role: str, holder: str) -> str:
    """The chat behind a role's holder: a Codex chat's role member has an id of its own. It says whose messages they
    are, never who may use a role's powers: those ask the seat's own proof."""
    found = roles.member(conn, role, holder)
    return found.chat_member or holder if found is not None else holder


def chat_gone(conn: Connection, chat_id: str | None) -> bool:
    """Whether a role member's Codex chat has left or was revoked; one never linked to a chat is not gone."""
    chat = chat_member(conn, chat_id) if chat_id else None
    return bool(chat_id) and (chat is None or chat.state != 'member')


def holder_chat(conn: Connection, role: str, holder: str | None) -> ChatMember | None:
    """The Codex chat that holds `role`, in whatever state; None: no chat known here does."""
    return chat_member(conn, _chat_id(conn, role, holder)) if holder else None


def clear_old_bodies(conn: Connection, now: datetime) -> int:
    """Bodies collected MSG_BODY_DAYS or more before `now` set NULL, body_cleared_at = now; row, hash and receipt kept,
    uncollected bodies stay. Run at every msg write. Returns how many were cleared."""
    with classified(conn.path):
        return conn.execute('UPDATE messages SET body = NULL, body_cleared_at = ? WHERE body IS NOT NULL '
                            'AND collected_at IS NOT NULL AND collected_at <= ?',
                            (_stamp(now), _stamp(now - timedelta(days=MSG_BODY_DAYS)))).rowcount


# -- the log and merges ----------------------------------------------------------------------------------------------

def _utc_now() -> datetime:
    """The clock log's cutoff is bounded by (a test sets its own)."""
    return datetime.now(timezone.utc)


def log(conn: Connection, at: str, member_id: str | None, action: str, detail: Mapping) -> None:
    """One msg_log line (`at` a STAMP_FORMAT stamp; `detail` as JSON: a reason, never a body or code); lines older
    than MSG_LOG_DAYS before `at` go, the cutoff never past the clock's (review T2-M4: a future stamp from skew or a
    wrong argument never empties the log)."""
    moment = min(datetime.strptime(at, STAMP_FORMAT).replace(tzinfo=timezone.utc), _utc_now())
    with classified(conn.path):
        conn.execute('INSERT INTO msg_log (at, member_id, action, detail) VALUES (?, ?, ?, ?)',
                     (at, member_id, action, json.dumps(dict(detail))))
        conn.execute('DELETE FROM msg_log WHERE at < ?', (_stamp(moment - timedelta(days=MSG_LOG_DAYS)),))


def log_times(conn: Connection, member_id: str, action: str, detail: Mapping, after: str) -> list[str]:
    """When `member_id` logged `action` with exactly `detail` (as `log` stores it), later than `after`; oldest first."""
    with classified(conn.path):
        return [found[0] for found in conn.execute(
            'SELECT at FROM msg_log WHERE member_id = ? AND action = ? AND detail = ? AND at > ? ORDER BY at',
            (member_id, action, json.dumps(dict(detail)), after))]


def last_use(conn: Connection, member_id: str) -> str | None:
    """The member's latest message sent or collected; None = never."""
    with classified(conn.path):
        found = conn.execute('SELECT MAX(at) FROM (SELECT created_at AS at FROM messages WHERE from_member = ? '
                             'UNION ALL SELECT collected_at FROM messages WHERE collected_by = ?)',
                             (member_id, member_id)).fetchone()
    return found[0] if found is not None else None


def last_proof(conn: Connection, member_id: str) -> str | None:
    """How the member's latest logged use was proven (msg_log detail `proof`: ruling d410 'walk' or 'env'); None =
    none logged."""
    with classified(conn.path):
        found = conn.execute("SELECT json_extract(detail, '$.proof') FROM msg_log WHERE member_id = ? AND "
                             "json_extract(detail, '$.proof') IS NOT NULL ORDER BY rowid DESC LIMIT 1",
                             (member_id,)).fetchone()
    return str(found[0]) if found is not None else None


def repoint(conn: sqlite3.Connection, gone: int, into: int) -> None:
    """Row `gone` merging into `into` (store._merge only, before `gone` goes): every message, log and admission key
    naming str(gone) names str(into)."""
    for statement in _MEMBER_KEYS:
        conn.execute(statement, (str(into), str(gone)))
