"""Schema 21's rows (j478, spec docs/2026-12-11-j478-job-queue-bloat-spec.md): notes (P1: a message filed as
information, never a job), job_links (S, P2.4: a replaced job folded under its new one, a possible repeat flagged;
append-only, a pair's state its newest row) and refused (an unlabelled message turned away). Store only: no labels,
warnings or output (spec R). No row goes; a note's title and text never change (test_job_store guards both).
sessions_store reaches this module lazily, so either loads first."""
from __future__ import annotations

import contextlib
import functools
import sqlite3
from collections.abc import Iterable

from sessions_base import CUT_REST, LINE_MAX, _cut_text, _one_line
from sessions_store import Connection, StoreError, classified

LINK_KINDS = ('folds', 'unfolds', 'possible_repeat', 'not_repeat')  # folds/unfolds old -> new; the rest new -> earlier

NOTES_DDL: tuple[str, ...] = (
    """CREATE TABLE IF NOT EXISTS notes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner INTEGER NOT NULL REFERENCES sessions(id),
        job INTEGER REFERENCES jobs(id),
        origin TEXT NOT NULL CHECK (origin IN ('queued', 'handover', 'notice')),
        origin_from INTEGER REFERENCES sessions(id), origin_name TEXT NOT NULL DEFAULT '',
        title TEXT NOT NULL, text TEXT NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL,
        read_at TEXT, read_by INTEGER REFERENCES sessions(id),
        promoted INTEGER REFERENCES jobs(id))""",
    'CREATE INDEX IF NOT EXISTS notes_owner ON notes (owner)',
    'CREATE INDEX IF NOT EXISTS notes_job ON notes (job)',
    """CREATE TABLE IF NOT EXISTS job_links (
        job INTEGER NOT NULL REFERENCES jobs(id), other INTEGER NOT NULL REFERENCES jobs(id),
        kind TEXT NOT NULL CHECK (kind IN ('folds', 'unfolds', 'possible_repeat', 'not_repeat')),
        at TEXT NOT NULL, by INTEGER REFERENCES sessions(id))""",
    'CREATE INDEX IF NOT EXISTS job_links_job ON job_links (job)',
    'CREATE INDEX IF NOT EXISTS job_links_other ON job_links (other)',
    """CREATE TABLE IF NOT EXISTS refused (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        target INTEGER NOT NULL REFERENCES sessions(id),
        sender INTEGER REFERENCES sessions(id), sender_name TEXT NOT NULL DEFAULT '',
        title TEXT NOT NULL, text TEXT NOT NULL, at TEXT NOT NULL,
        resent INTEGER, resent_kind TEXT CHECK (resent_kind IN ('job', 'note')))""",  # resent: the jobs.id or
    # notes.id a matching labelled resend filed; resent_kind says which (the two id spaces overlap)
)

# Every sessions key these tables hold, repointed by a merge (sessions_merge_proof._REFERENCES lists the same). A
# link's `by` is who wrote it, never the pair's state: the one change job_links takes.
_SESSION_KEYS = ('UPDATE notes SET owner = ? WHERE owner = ?', 'UPDATE notes SET origin_from = ? WHERE origin_from = ?',
                 'UPDATE notes SET read_by = ? WHERE read_by = ?', 'UPDATE job_links SET by = ? WHERE by = ?',
                 'UPDATE refused SET target = ? WHERE target = ?', 'UPDATE refused SET sender = ? WHERE sender = ?')
# The newest row of its ordered pair: that pair's state
_NEWEST = ('link.rowid = (SELECT MAX(newer.rowid) FROM job_links AS newer WHERE newer.job = link.job '
           'AND newer.other = link.other)')


TABLES = ('notes', 'job_links', 'refused')
NOT_SCHEMA_21 = ('table {table} holds columns {found}, not schema 21\'s ({wanted}): an interim build made it; '
                 'nothing upgraded. Way out: keep its rows aside with `ALTER TABLE {table} RENAME TO {table}_interim` '
                 '(any sqlite3 tool), then rerun')


def _columns(conn: sqlite3.Connection, table: str) -> list[tuple]:
    """PRAGMA table_info's rows, the column number dropped: name, type, not null, default, key."""
    return [tuple(found)[1:] for found in conn.execute(f'PRAGMA table_info({table})')]


@functools.cache
def _shapes() -> dict[str, list[tuple]]:
    """Each table's columns as NOTES_DDL makes them, read off an empty in-memory database (one source: the DDL)."""
    with contextlib.closing(sqlite3.connect(':memory:')) as model:
        for statement in NOTES_DDL:
            model.execute(statement)
        return {table: _columns(model, table) for table in TABLES}


def create_tables(conn: Connection) -> None:
    """Schema 21's tables, for sessions_store's create and its 20 -> 21 upgrade (one source for both). A table there
    already of another shape (IF NOT EXISTS keeps it; review F6): StoreError, in the caller's transaction, before
    user_version moves. Tables first, so the shape is named before an index trips on a missing column."""
    tables = [statement for statement in NOTES_DDL if statement.startswith('CREATE TABLE')]
    for statement in tables:
        conn.execute(statement)
    for table, wanted in _shapes().items():
        found = _columns(conn, table)
        if found != wanted:
            raise StoreError(conn.path, NOT_SCHEMA_21.format(table=table, found=', '.join(row[0] for row in found),
                                                             wanted=', '.join(row[0] for row in wanted)))
    for statement in NOTES_DDL:
        if statement not in tables:
            conn.execute(statement)


def repoint_sessions(conn: sqlite3.Connection, gone: int, into: int) -> None:
    """Row `gone` merging into `into` (store._merge, before `gone` goes): every key naming it names `into`."""
    for statement in _SESSION_KEYS:
        conn.execute(statement, (into, gone))


def _cut(title: str, text: str, rest: str = CUT_REST) -> tuple[str, str]:
    """As a queued job's (sessions_base._trim_job, _cut_text), saying nothing: the title one line, over LINE_MAX cut
    to LINE_MAX - 1 + '…' with the whole line heading the text; the text kept to TEXT_MAX (`rest`: where the cut
    part is)."""
    whole = _one_line(title)
    if len(whole) > LINE_MAX:
        whole, text = whole[:LINE_MAX - 1] + '…', f'{whole}\n\n{text}' if text else whole
    return whole, _cut_text(text, rest)


def _keys(numbers: Iterable[int]) -> tuple[list[int], str]:
    """The distinct ids, sorted, and their placeholders."""
    found = sorted(set(numbers))
    return found, ', '.join('?' * len(found))


# -- notes -----------------------------------------------------------------------------------------------------------

def add_note(conn: Connection, owner: int, title: str, text: str, reason: str, origin: str, stamp: str,
             origin_from: int | None = None, origin_name: str = '', job: int | None = None,
             rest: str = CUT_REST) -> int:
    """A note for row `owner`, unread, in the open write transaction; its id (printed `n<id>`). `reason`: `label`,
    `into jN`, `relabelled`, `copy of jN`, `notice` (spec P1); `origin` outside the table's three: IntegrityError."""
    title, text = _cut(title, text, rest)
    with classified(conn.path):
        number = conn.execute('INSERT INTO notes (owner, job, origin, origin_from, origin_name, title, text, reason, '
                              'created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                              (owner, job, origin, origin_from, origin_name, title, text, reason, stamp)).lastrowid
    assert number is not None  # the INSERT made a row
    return number


def unread_notes(conn: Connection, owners: Iterable[int]) -> list[sqlite3.Row]:
    """Unread notes of any of `owners` (every key a session has had), oldest first."""
    keys, marks = _keys(owners)
    if not keys:
        return []
    with classified(conn.path):
        return conn.execute(f'SELECT * FROM notes WHERE owner IN ({marks}) AND read_at IS NULL ORDER BY id',
                            keys).fetchall()


def notes_of(conn: Connection, owners: Iterable[int], limit: int = 50) -> list[sqlite3.Row]:
    """Notes of any of `owners`, read or not, newest first, at most `limit`."""
    keys, marks = _keys(owners)
    if not keys:
        return []
    with classified(conn.path):
        return conn.execute(f'SELECT * FROM notes WHERE owner IN ({marks}) ORDER BY id DESC LIMIT ?',
                            (*keys, limit)).fetchall()


def note(conn: Connection, number: int) -> sqlite3.Row | None:
    with classified(conn.path):
        return conn.execute('SELECT * FROM notes WHERE id = ?', (number,)).fetchone()


def notes_on_job(conn: Connection, job: int) -> list[sqlite3.Row]:
    """The notes on job `job` (into jN, copies), oldest first."""
    with classified(conn.path):
        return conn.execute('SELECT * FROM notes WHERE job = ? ORDER BY id', (job,)).fetchall()


def unread_count(conn: Connection, owners: Iterable[int]) -> int:
    keys, marks = _keys(owners)
    if not keys:
        return 0
    with classified(conn.path):
        return conn.execute(f'SELECT COUNT(*) FROM notes WHERE owner IN ({marks}) AND read_at IS NULL',
                            keys).fetchone()[0]


def mark_notes_read(conn: Connection, numbers: Iterable[int], stamp: str, by: int | None = None) -> None:
    """The named notes still unread, read at `stamp` by row `by`; one read before keeps its time and reader."""
    keys, marks = _keys(numbers)
    if not keys:
        return
    with classified(conn.path):
        conn.execute(f'UPDATE notes SET read_at = ?, read_by = ? WHERE read_at IS NULL AND id IN ({marks})',
                     (stamp, by, *keys))


def set_promoted(conn: Connection, number: int, job: int) -> None:
    """Note `number` made job `job` (relabel note -> work), once: no such note, or promoted before: ValueError."""
    with classified(conn.path):
        found = conn.execute('SELECT promoted FROM notes WHERE id = ?', (number,)).fetchone()
        if found is None:
            raise ValueError(f'set_promoted: no note n{number}')
        if found['promoted'] is not None:
            raise ValueError(f"set_promoted: n{number} was made j{found['promoted']} already")
        conn.execute('UPDATE notes SET promoted = ? WHERE id = ?', (job, number))


def set_note_job(conn: Connection, number: int, job: int) -> None:
    """Note `number` now on job `job` (relabel into jN)."""
    with classified(conn.path):
        conn.execute('UPDATE notes SET job = ? WHERE id = ?', (job, number))


def move_job_notes(conn: Connection, job: int, owner: int) -> int:
    """The notes on job `job` follow it to row `owner` (a job moved, F2); how many moved."""
    with classified(conn.path):
        return conn.execute('UPDATE notes SET owner = ? WHERE job = ?', (owner, job)).rowcount


# -- job links: append-only; a pair (job, other) is ordered, its state its newest row by rowid -------------------------

def add_link(conn: Connection, job: int, other: int, kind: str, stamp: str, by: int | None) -> None:
    """One link row: `folds`/`unfolds` job = the old job, other = the new; `possible_repeat`/`not_repeat` job = the
    new job, other = the earlier. A kind outside LINK_KINDS: ValueError (the table's CHECK refuses it too)."""
    if kind not in LINK_KINDS:
        raise ValueError(f'add_link: kind {kind!r} not one of {LINK_KINDS}')
    with classified(conn.path):
        conn.execute('INSERT INTO job_links (job, other, kind, at, by) VALUES (?, ?, ?, ?, ?)',
                     (job, other, kind, stamp, by))


def pair_state(conn: Connection, job: int, other: int) -> str | None:
    """The pair's newest row's kind; None when it has none."""
    with classified(conn.path):
        found = conn.execute('SELECT kind FROM job_links WHERE job = ? AND other = ? ORDER BY rowid DESC LIMIT 1',
                             (job, other)).fetchone()
    return found['kind'] if found is not None else None


def folds(conn: Connection) -> dict[int, int]:
    """Each folded job -> the job it folds under: pairs whose newest row is `folds` and whose new job is open."""
    with classified(conn.path):
        rows = conn.execute('SELECT link.job, link.other FROM job_links AS link JOIN jobs ON jobs.id = link.other '
                            f"WHERE link.kind = 'folds' AND jobs.closed_at IS NULL AND {_NEWEST} ORDER BY link.rowid"
                            ).fetchall()
    return {row['job']: row['other'] for row in rows}


def folded_under(conn: Connection, new: int, open_only: bool = True) -> list[int]:
    """The jobs whose pair with `new` has `folds` as its newest row, by id (`new` open or not); `open_only`: those
    still open."""
    only = ' AND jobs.closed_at IS NULL' if open_only else ''
    with classified(conn.path):
        rows = conn.execute('SELECT link.job FROM job_links AS link JOIN jobs ON jobs.id = link.job '
                            f"WHERE link.other = ? AND link.kind = 'folds' AND {_NEWEST}{only} ORDER BY link.job",
                            (new,)).fetchall()
    return [row['job'] for row in rows]


def repeats_of(conn: Connection, job: int, open_only: bool = False) -> list[int]:
    """The earlier jobs `job` may repeat: pairs whose newest row is `possible_repeat`, by id; `open_only`: those
    still open (what a job line shows)."""
    only = ' AND jobs.closed_at IS NULL' if open_only else ''
    with classified(conn.path):
        rows = conn.execute("SELECT link.other FROM job_links AS link JOIN jobs ON jobs.id = link.other "
                            f"WHERE link.job = ? AND link.kind = 'possible_repeat' AND {_NEWEST}{only} "
                            "ORDER BY link.other", (job,)).fetchall()
    return [row['other'] for row in rows]


def repeat_pairs(conn: Connection) -> dict[int, list[int]]:
    """Every job with a live possible-repeat flag -> its earlier jobs still open (what `jobs` tags in one read)."""
    with classified(conn.path):
        rows = conn.execute("SELECT link.job, link.other FROM job_links AS link JOIN jobs ON jobs.id = link.other "
                            f"WHERE link.kind = 'possible_repeat' AND jobs.closed_at IS NULL AND {_NEWEST} "
                            "ORDER BY link.job, link.other").fetchall()
    found: dict[int, list[int]] = {}
    for row in rows:
        found.setdefault(row['job'], []).append(row['other'])
    return found


# -- refused ---------------------------------------------------------------------------------------------------------

def add_refused(conn: Connection, target: int, sender: int | None, sender_name: str, title: str, text: str,
                stamp: str) -> int:
    """An unlabelled message turned away, kept (title and text cut as a queued job's); its id."""
    title, text = _cut(title, text)
    with classified(conn.path):
        number = conn.execute('INSERT INTO refused (target, sender, sender_name, title, text, at) '
                              'VALUES (?, ?, ?, ?, ?, ?)', (target, sender, sender_name, title, text, stamp)).lastrowid
    assert number is not None  # the INSERT made a row
    return number


def refused_since(conn: Connection, since: str) -> list[sqlite3.Row]:
    """Refused rows at or after `since`, oldest first (the coordinator's board: the last day's)."""
    with classified(conn.path):
        return conn.execute('SELECT * FROM refused WHERE at >= ? ORDER BY id', (since,)).fetchall()


def unmatched_refused(conn: Connection, target: int, sender: int | None) -> list[sqlite3.Row]:
    """`sender`'s refused messages to `target` not yet resent, newest first; sender None: the unnamed ones."""
    with classified(conn.path):
        return conn.execute('SELECT * FROM refused WHERE target = ? AND sender IS ? AND resent IS NULL '
                            'ORDER BY id DESC', (target, sender)).fetchall()


def set_resent(conn: Connection, number: int, filed: int, kind: str) -> None:
    """Refused row `number` was resent as job or note `filed` (`kind` 'job' or 'note'; else IntegrityError); a row
    marked before keeps its first match."""
    with classified(conn.path):
        conn.execute('UPDATE refused SET resent = ?, resent_kind = ? WHERE id = ? AND resent IS NULL',
                     (filed, kind, number))
