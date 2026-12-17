"""Push fence (j508 spec D7): the push power's check the git pre-push hook runs before any scan, read-only. Home of
the role table, the power refusal text, the token's env name and the power rule fence_rule (sessions_role imports
them; its role_check runs fence_rule: one source). Stdlib plus role_identity only, no sessions import: the hook loads
it through privacy_hooks.py or prepush_scan.py."""
from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TypeVar

import role_identity as identity

ROLE_POWERS = {'coordinator': ('push', 'grant', 'queue', 'land', 'publish')}  # one place; docs name it
POWER_REFUSED = ('{role} is held by {member} ({harness}) since {time}. You may read and discuss only (role show {role}). '
                 'Ask the user if you think you should hold it.')
NESTED_REFUSED = ('This Claude Code counts as a worker and holds no role: it was started from a Codex or Pi chat, or by a '
                  'node program Sinter cannot identify. The holder acts from a Claude Code window started outside those.')
FENCE_ENV = 'SINTER_ROLE_FENCE'  # a Codex holder's token by env (spec D2); never printed
TOKEN_LINE = f'Set {FENCE_ENV} in the shell before starting codex; never paste it into a chat.'  # one source
ROLE_FENCE_DB_SECONDS = 5  # a writer's lock waited for, per read
HOT_JOURNAL_LINE = 'The role store has an unfinished write: run any sessions.py command, then push again.'
UNREADABLE_LINE = 'Push refused: cannot read role holder.'
UNREADABLE_CAUSE = 'Cause: {kind}.'  # the error's class only: its message may hold a path or identity value (D20)
PUSH = 'push'

Walk = list[identity.Proc] | None
Read = TypeVar('Read')


def fence_hash(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def role_of(power: str) -> str:
    """The role holding `power`; KeyError when none does (sessions_role.role_of words it for the user)."""
    found = [role for role, powers in ROLE_POWERS.items() if power in powers]
    if not found:
        raise KeyError(power)
    return found[0]


def _harness(conn: sqlite3.Connection, role: str, member: str) -> str | None:
    found = conn.execute('SELECT harness FROM role_members WHERE role = ? AND member_id = ?', (role, member)).fetchone()
    return found[0] if found is not None else None


def _session_rows(caller: identity.Caller) -> set[str]:
    return {str(row) for row in caller.session_rows} if caller.how in ('env', 'bridge') else set()


def holder_proof(caller: identity.Caller, fence: str | None, holder: str | None, stored: str | None) -> bool:
    """The one holder proof (power rule and release): the caller's own session row is the seat's holder, or `fence`
    hashes to the seat's stored token hash. A display form, a former token or no seat proves nothing; nor does the
    token a Claude worker inherited from a Codex holder's env (j682)."""
    if identity.nested_claude(caller):
        return False
    if holder is not None and holder in _session_rows(caller):
        return True
    return bool(fence and stored and secrets.compare_digest(fence_hash(fence), stored))


def fence_rule(power: str, caller: identity.Caller, fence: str | None, conn: sqlite3.Connection,
               owner: Callable[[], bool]) -> str | None:
    """The power rule (spec D7), every power: None = allowed, else the refusal line. Plain sqlite3 errors (the
    pre-push hook reads them; sessions_role.role_check wraps it for the store's). Owner proof asked last (it waits on
    the console)."""
    role = role_of(power)
    seat = conn.execute('SELECT holder, since, fence_hash FROM role_bindings WHERE role = ?', (role,)).fetchone()
    if seat is None:
        return None
    holder, since, stored = seat
    if holder_proof(caller, fence, holder, stored):
        return None
    rows = _session_rows(caller)
    if power == 'land' and rows and not any(_harness(conn, role, row) is not None for row in rows):
        return None
    if owner():
        return None
    if identity.nested_claude(caller):
        return NESTED_REFUSED
    harness = _harness(conn, role, holder) if holder else None
    return POWER_REFUSED.format(role=role, member=holder or 'nobody', harness=harness or 'vacant', time=since)


class _LazyConsole:
    """The console opened only when owner_at_console asks the code (never for a chat or a holder's push)."""

    def __init__(self, factory: Callable[[], identity.Console | None]) -> None:
        self.factory = factory

    def ask(self, prompt: str, seconds: int) -> str | None:
        console = self.factory()
        return None if console is None else console.ask(prompt, seconds)


def _read(db: Path, read: Callable[[sqlite3.Connection], Read]) -> Read:
    """`read` in one read transaction on identity.db_uri's read-only URI (UNC paths too), closed after."""
    conn = sqlite3.connect(identity.db_uri(db), uri=True, timeout=ROLE_FENCE_DB_SECONDS, isolation_level=None)
    try:
        conn.execute('BEGIN')
        return read(conn)
    finally:
        conn.close()


def unreadable(error: BaseException) -> str:
    """UNREADABLE_LINE, then the cause's class on its own line (diagnosis without the message)."""
    return f'{UNREADABLE_LINE}\n{UNREADABLE_CAUSE.format(kind=type(error).__name__)}'


def _hot_journal(error: sqlite3.Error, db: Path) -> bool:
    """A killed writer's journal a read-only open cannot roll back (probe 2026-12-14: SQLITE_READONLY_ROLLBACK). By
    the error's text and the journal file, never sqlite_errorcode: Python 3.10, the floor, has none."""
    return 'readonly' in str(error).lower() and Path(f'{os.path.abspath(db)}-journal').is_file()


def _bound(conn: sqlite3.Connection, role: str) -> bool:
    """The role's binding row is there (role tables absent: an older schema, not adopted)."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'role_bindings'").fetchone() is None:
        return False
    return conn.execute('SELECT 1 FROM role_bindings WHERE role = ?', (role,)).fetchone() is not None


def _refusal(cwd: Path, env: Mapping[str, str], walk_of: Callable[[], Walk],
             console: Callable[[], identity.Console | None]) -> str | None:
    """push_refusal with the walk read only once the db holds a binding: a project not adopted never reads the
    process chain. Each read holds the db's shared lock only for itself (never across the walk or the console)."""
    try:
        db = identity.project_db(cwd)
    except identity.ProjectUnknown:
        return UNREADABLE_LINE
    if db is None or not db.is_file():
        return None
    role, fence = role_of(PUSH), env.get(FENCE_ENV) or None
    asked: list[bool] = []

    def deferred() -> bool:
        asked.append(True)
        return False

    def ruled(conn: sqlite3.Connection) -> str | None:
        if not _bound(conn, role):  # first read takes the shared lock: resolve's reads never wait alone
            return None
        return fence_rule(PUSH, identity.resolve(env, identity.project_main(db), walk, conn), fence, conn, deferred)
    try:
        if not _read(db, lambda conn: _bound(conn, role)):
            return None
        walk = walk_of()
        refusal = _read(db, ruled)
    except sqlite3.Error as error:
        return HOT_JOURNAL_LINE if _hot_journal(error, db) else unreadable(error)
    if refusal is not None and asked and identity.owner_at_console(env, walk, _LazyConsole(console), f'use {PUSH}'):
        return None
    return refusal


def push_refusal(cwd: Path, env: Mapping[str, str], walk: Walk,
                 console: Callable[[], identity.Console | None]) -> str | None:
    """The push power for the caller `env` and `walk` describe, in `cwd`'s main tree db. None = allowed: db absent,
    role tables absent, no binding, the holder, the current token (FENCE_ENV) or the owner's proof; a vacant seat is
    refused; else POWER_REFUSED; HOT_JOURNAL_LINE when a killed writer's journal blocks the read; UNREADABLE_LINE
    when git cannot name the project, plus the error's class (`unreadable`) when sqlite cannot read the db. `console`:
    a factory, called only to ask the owner's code."""
    return _refusal(cwd, env, lambda: walk, console)


def push_gate(root: Path, env: Mapping[str, str]) -> int:
    """The one entry both pre-push routes call, once per push: refused -> the line on stderr, 1; else 0. Any failure
    refuses (a gate never lets an error through), naming the error's class."""
    try:
        refusal = _refusal(root, env, lambda: identity.read_walk(), lambda: identity.open_console())
    except Exception as error:
        refusal = unreadable(error)
    if refusal is None:
        return 0
    print(refusal, file=sys.stderr)
    return 1
