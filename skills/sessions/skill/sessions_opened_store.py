"""Opened sessions' rows (j404): a session `sessions.py open` starts gets its sessions row before the spawn, in own
columns (schema 19; never `extra`, which every register write replaces): `parent` = the opener's row key;
`opened_state` 'opening' (written before the spawn) -> 'running' (its first register write); `opened_at`;
`opened_route` 'vscode' | 'console'; `opened_model`. A register write touches only the state.

Spec: docs/2026-12-09-j404-coordinator-opens-sessions-spec.md, Design (row, merge, stale, forget). Writers run in the
caller's write transaction (sessions_files._writing); sessions_store calls in by lazy import (its line budget)."""
from __future__ import annotations

import sqlite3
from collections.abc import Callable, Collection, Iterable
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sessions_store as store
from sessions_base import FILES_DIR, Refusal, STAMP_FORMAT, _stamp

OPEN_START_MINUTES = 10  # 'opening' this long, no register: did not start, name free (REOPEN_WAIT_MINUTES' span)
ROUTES = ('vscode', 'console')
# Carried over together by a merge; never opened_route/opened_model: the target was not opened in that terminal tab
# nor on that model (final review I3: restore would skip it, a reopen resume it on the child's model).
_GROUP = ('opened_state', 'opened_at')
ID_START = 8  # a conversation id named by its start: at least this many characters (sessions_resolve's rule)
OPENED_DIR = 'opened'  # in FILES_DIR: each opened session's brief, <uuid>.md
OFFER_ENV = 'SINTER_OFFER'  # in a pressed outside chat's environment: its offer's uuid (sessions_offer_outside)


class NameTaken(Exception):
    """record_opening: an opening, or a live running, opened session holds the name."""


def add_columns(conn: sqlite3.Connection, definitions: Iterable[str]) -> None:
    """Schema 19's columns on sessions, each only where missing: a test's database made by current code and set back
    to an older version holds them already."""
    have = {found[1] for found in conn.execute('PRAGMA table_info(sessions)')}
    for definition in definitions:
        if definition.split()[0] not in have:
            conn.execute(f'ALTER TABLE sessions ADD COLUMN {definition}')


def _cutoff(now: datetime) -> str:
    """The stamp an 'opening' row older than is stale at `now`."""
    return _stamp(now - timedelta(minutes=OPEN_START_MINUTES))


def brief_copy(project: Path, uuid: str) -> Path:
    """Where open keeps the session's brief: the first prompt names it."""
    return project / FILES_DIR / OPENED_DIR / f'{uuid}.md'


def _holder(conn: sqlite3.Connection, name: str, cutoff: str, is_live: Callable[[str], bool],
            besides: int | None = None) -> sqlite3.Row | None:
    """The opened row, other than `besides`, holding this name (casefold): 'opening', not stale; or 'opening' past the
    cutoff or 'running' with `is_live` true of its conversation (a closed one frees its name; review I1, M1: a child
    stuck on a prompt keeps it)."""
    rows = conn.execute("SELECT id, conversation_id, opened_state, opened_at, name FROM sessions "
                        "WHERE opened_state IN ('running', 'opening')").fetchall()
    wanted = name.strip().casefold()
    return next((found for found in rows
                 if found['id'] != besides and (found['name'] or '').strip().casefold() == wanted
                 and ((found['opened_state'] == 'opening' and found['opened_at'] >= cutoff)
                      or is_live(found['conversation_id']))), None)


def record_opening(conn: store.Connection, conversation_id: str, name: str, parent_key: int | None, route: str,
                   model: str, stamp: str, live: Collection[str], *, unsure: bool = False, cwd: str = '') -> int:
    """The opened session's row, written before its spawn: has_file 0 (no record: never listed as a session),
    'opening' at `stamp`, `cwd` the opener's project folder as written (launch runs Claude Code there: final
    review I1; its register write sets the same). A name an opening or a live running opened row holds (_holder;
    `live`: the directory's running conversation ids; `unsure`: some records unread, every running one counts live;
    review M3): NameTaken, nothing written. Ordinary running sessions: the caller checks. Check and write run in the
    caller's write transaction (BEGIN IMMEDIATE): two openers queue, the second sees the first's."""
    if not conn.in_transaction:
        raise RuntimeError('record_opening: run inside the write transaction')
    if route not in ROUTES:
        raise ValueError(f'record_opening: route {route!r} not one of {ROUTES}')
    moment = datetime.strptime(stamp, STAMP_FORMAT).replace(tzinfo=timezone.utc)
    with store.classified(conn.path):
        if _holder(conn, name, _cutoff(moment), lambda conversation: unsure or conversation in live) is not None:
            raise NameTaken(name)
        cursor = conn.execute("INSERT INTO sessions (conversation_id, has_file, name, parent, opened_state, opened_at, "
                              "opened_route, opened_model, cwd) VALUES (?, 0, ?, ?, 'opening', ?, ?, ?, ?)",
                              (conversation_id, name, parent_key, stamp, route, model, cwd))
    return int(cursor.lastrowid or 0)


def renew_opening(conn: store.Connection, key: int, parent: int | None, route: str, stamp: str,
                  live: Collection[str], *, unsure: bool = False) -> None:
    """The row of a start that never registered, started again: 'opening' at `stamp`, under the coordinator of now.
    NameTaken as record_opening's."""
    with store.classified(conn.path):
        name = conn.execute('SELECT name FROM sessions WHERE id = ?', (key,)).fetchone()['name'] or ''
        moment = datetime.strptime(stamp, STAMP_FORMAT).replace(tzinfo=timezone.utc)
        if _holder(conn, name, _cutoff(moment), lambda conversation: unsure or conversation in live, besides=key):
            raise NameTaken(name)
        conn.execute("UPDATE sessions SET opened_state = 'opening', opened_at = ?, opened_route = ?, parent = ? "
                     'WHERE id = ?', (stamp, route, parent, key))


def held_elsewhere(conn: store.Connection, key: int, now: datetime, is_live: Callable[[str], bool]) -> bool:
    """Row `key` is a stale 'opening' row (OPEN_START_MINUTES past at `now`) and another opened row holds its name
    (_holder; `is_live`: true unless its conversation is surely closed): its first run would give two sessions one
    name (review M2)."""
    with store.classified(conn.path):
        found = conn.execute('SELECT name, opened_state, opened_at FROM sessions WHERE id = ?', (key,)).fetchone()
        cutoff = _cutoff(now)
        return (found is not None and found['opened_state'] == 'opening' and found['opened_at'] < cutoff
                and _holder(conn, found['name'] or '', cutoff, is_live, besides=key) is not None)


def set_route(conn: store.Connection, key: int, route: str) -> None:
    """Where the session opened, once known (route D started it: 'vscode')."""
    if route not in ROUTES:
        raise ValueError(f'set_route: route {route!r} not one of {ROUTES}')
    with store.classified(conn.path):
        conn.execute('UPDATE sessions SET opened_route = ? WHERE id = ?', (route, key))


def set_parent(conn: store.Connection, key: int, parent: int | None) -> None:
    """The session row `key` lists under, when it has none yet; never itself."""
    if parent is not None and parent != key:
        with store.classified(conn.path):
            conn.execute('UPDATE sessions SET parent = COALESCE(parent, ?) WHERE id = ?', (parent, key))


def mark_running(conn: sqlite3.Connection, key: int) -> None:
    """A register write: an 'opening' row is now 'running'; any other row unchanged."""
    conn.execute("UPDATE sessions SET opened_state = 'running' WHERE id = ? AND opened_state = 'opening'", (key,))


def delete_opening(conn: store.Connection, key: int) -> None:
    """A failed spawn: its row goes, only while it is an 'opening' row with no record (nothing names it yet)."""
    with store.classified(conn.path):
        conn.execute("DELETE FROM sessions WHERE id = ? AND has_file = 0 AND opened_state = 'opening'", (key,))


def repoint_parents(conn: sqlite3.Connection, gone: int, into: int) -> None:
    """Row `gone` merging into `into` (store._merge, before `gone` goes): its children move to `into`; its parent,
    and its state and when it opened (_GROUP), carry over where `into` has none; 'opening' lands as 'running' on a row
    with a record (the merge command registers nothing after; review M3); a row its own parent has none."""
    conn.execute('UPDATE sessions SET parent = ? WHERE parent = ?', (into, gone))
    theirs = conn.execute(f'SELECT parent, {", ".join(_GROUP)} FROM sessions WHERE id = ?', (gone,)).fetchone()
    if theirs is not None:
        conn.execute('UPDATE sessions SET parent = COALESCE(parent, ?) WHERE id = ?', (theirs['parent'], into))
        if theirs['opened_state'] is not None:
            conn.execute(f'UPDATE sessions SET {", ".join(f"{column} = ?" for column in _GROUP)} '
                         'WHERE id = ? AND opened_state IS NULL', (*(theirs[column] for column in _GROUP), into))
            conn.execute("UPDATE sessions SET opened_state = 'running' WHERE id = ? AND has_file = 1 "
                         "AND opened_state = 'opening'", (into,))
    conn.execute('UPDATE sessions SET parent = NULL WHERE id = ? AND parent = id', (into,))


def clear_opened(conn: sqlite3.Connection, key: int) -> None:
    """`forget`: the row is no longer an opened session's (no parent, no state): it nests nothing, holds no name."""
    conn.execute('UPDATE sessions SET parent = NULL, opened_state = NULL WHERE id = ?', (key,))


def in_terminal_tab(project: Path, ids: Iterable[str]) -> set[str]:
    """The ids among `ids` whose opened row says route D started them (opened_route 'vscode', by opened_row: a
    former id too): their VS Code terminal tab revives them, so restore and reopen leave them alone."""
    from sessions_files import _reading
    with _reading(project) as conn:
        if conn is None:
            return set()
        return {found for found in ids
                if (row := opened_row(conn, found)) is not None and row['opened_route'] == 'vscode'}


def stale_opening(conn: store.Connection, now: datetime) -> list[int]:
    """'opening' rows past OPEN_START_MINUTES at `now` with no register: did not start. Read only: listed (the board's
    'did not start') until `forget` clears them; record_opening already counts their names free."""
    with store.classified(conn.path):
        return [found['id'] for found in conn.execute(
            "SELECT id FROM sessions WHERE opened_state = 'opening' AND opened_at < ? ORDER BY id", (_cutoff(now),))]


def opened_row(conn: store.Connection, conversation_id: str) -> sqlite3.Row | None:
    """The opened session's row under this id, or under the id it took after a /clear (the row's conversation_id is
    the current one); None when unknown, never opened, or forgotten."""
    with store.classified(conn.path):
        key = store._key_of(conn, conversation_id, follow_merged=False)
        if key is None:
            return None
        found: sqlite3.Row | None = conn.execute('SELECT * FROM sessions WHERE id = ? AND opened_state IS NOT NULL',
                                                 (key,)).fetchone()
    return found


def _unstarted(conn: store.Connection, key: str) -> sqlite3.Row | None:
    """The opened row with no record `forget` names: by name (casefold) or by its id's start (ID_START+)."""
    wanted = key.strip().casefold()
    rows = conn.execute('SELECT id, conversation_id, name, opened_state, opened_at FROM sessions WHERE has_file = 0 '
                        'AND opened_state IS NOT NULL ORDER BY id').fetchall()
    by_id = [found for found in rows
             if len(wanted) >= ID_START and found['conversation_id'].casefold().startswith(wanted)]
    matches = by_id if len(by_id) == 1 else [found for found in rows if (found['name'] or '').casefold() == wanted]
    if len(matches) > 1:
        raise Refusal(f'{len(matches)} opened sessions that never started are called {key.strip()}: name one by the '
                      f'start of its id ({", ".join(found["conversation_id"][:ID_START] for found in matches)}).')
    return matches[0] if matches else None


def forget_unstarted(project: Path, key: str, running: Collection[str], now: datetime) -> str | None:
    """`forget` of an opened session that never registered (no file: the closed-session lookup finds none): its row
    cleared as forget clears any. Returns its name; None when no such row, or its conversation runs. One still
    within OPEN_START_MINUTES may register yet: refused (review M2)."""
    from sessions_files import _writing  # sessions_files loads the store first: no cycle at import
    with _writing(project) as conn:
        found = _unstarted(conn, key)
        if found is None or found['conversation_id'] in running:
            return None
        name: str = found['name'] or found['conversation_id'][:ID_START]
        if found['opened_state'] == 'opening' and found['opened_at'] >= _cutoff(now):
            raise Refusal(f'{name} is still starting: forget it once {OPEN_START_MINUTES} minutes have passed since '
                          f'it opened ({found["opened_at"]}) with no register.')
        store.forget_session(conn, found['conversation_id'], _stamp(now))
    drop_briefs(project, [found['conversation_id']])
    return name


def brief_ids(project: Path, conversation_id: str) -> list[str]:
    """The ids an opened session's row has had, now's first (its brief copy is named by the one open gave it, a
    former id after a /clear); [] for a row never opened, or forgotten. Read before forget clears the row."""
    from sessions_files import _reading
    with _reading(project) as conn:
        if conn is None:
            return []
        with store.classified(conn.path):
            key = store._key_of(conn, conversation_id, follow_merged=False)
            found = None if key is None else conn.execute(
                'SELECT conversation_id FROM sessions WHERE id = ? AND opened_state IS NOT NULL', (key,)).fetchone()
            if found is None:
                return []
            former = [row['conversation_id'] for row in conn.execute(
                'SELECT conversation_id FROM former_ids WHERE session = ? ORDER BY position', (key,))]
    return [found['conversation_id'], *former]


def drop_briefs(project: Path, ids: Iterable[str]) -> None:
    """A forgotten opened session's brief copies, once the forget is saved (review M4); only files named
    <id>.md in OPENED_DIR, never anything else there."""
    from sessions_files import _unlink_once_saved
    for conversation_id in ids:
        if conversation_id and Path(conversation_id).name == conversation_id:
            path = brief_copy(project, conversation_id)
            if path.is_file():
                _unlink_once_saved(path)
