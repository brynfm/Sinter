"""The sessions database: <project>/.claude/session-roles/sessions.db, one per project. Every session's record and
the coordinator's, as rows; backlog entries and queued items are rows of `jobs`. Only sessions.py opens it.

Spec: docs/2026-10-15-jobs-and-database-design.md (stage 1a; job ids and usage: stage 1b). The store takes and gives
the shapes sessions.py has always written (a session's payload dict, the coordinator's data dict), so its commands
behave as they did on files; the rows let later stages query jobs directly. Next lists: stage 4.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import sessions_next as next_lines

DB_NAME = 'sessions.db'
SCHEMA_VERSION = 20
BUSY_SECONDS = 5  # how long a statement waits on another process's write before it gives up (spec J8)
BACKUPS_KEPT = 7
CONVERSATION_ID = re.compile(r'[0-9A-Za-z-]{1,64}')  # a queue key the coordinator could have written
STAGES = ('intake', 'spec', 'plan', 'build', 'review', 'gates', 'done')  # a job's ladder (spec stage 2), in order

# Each session's newest rate-limit reading (stage 1b, J6): one row per session, its latest.
_USAGE = """CREATE TABLE usage (
        session INTEGER PRIMARY KEY REFERENCES sessions(id),
        at TEXT NOT NULL,
        five_hour REAL, five_hour_resets TEXT,
        seven_day REAL, seven_day_resets TEXT)"""

# Stage 2: each job's stage, whether it is its session's current job (one at most: the unique index), when it was
# set aside (R18), its plan's progress; and every stage or owner change, in job_history.
_JOB_STAGES = (
    "ALTER TABLE jobs ADD COLUMN stage TEXT NOT NULL DEFAULT 'intake' CHECK (stage IN "
    "('intake', 'spec', 'plan', 'build', 'review', 'gates', 'done'))",
    'ALTER TABLE jobs ADD COLUMN stage_at TEXT',
    'ALTER TABLE jobs ADD COLUMN current INTEGER NOT NULL DEFAULT 0',
    'ALTER TABLE jobs ADD COLUMN set_aside TEXT',
    'ALTER TABLE jobs ADD COLUMN plan_file TEXT',
    'ALTER TABLE jobs ADD COLUMN plan_task INTEGER',
    'ALTER TABLE jobs ADD COLUMN plan_done INTEGER',
    'ALTER TABLE jobs ADD COLUMN plan_total INTEGER',
    'CREATE UNIQUE INDEX jobs_current ON jobs (owner) WHERE current = 1',
    """CREATE TABLE job_history (
        job INTEGER NOT NULL REFERENCES jobs(id), stage TEXT NOT NULL, at TEXT NOT NULL,
        by TEXT NOT NULL CHECK (by IN ('mod', 'session', 'command', 'import')), note TEXT NOT NULL DEFAULT '')""",
    'CREATE INDEX job_history_job ON job_history (job)',
)
# The 2 -> 3 upgrade's rows: a done job at done; each job's stage time and one history row (R25).
_JOB_STAGES_FILL = (
    "UPDATE jobs SET stage = 'done' WHERE closed_how = 'done'",
    "UPDATE jobs SET stage_at = COALESCE(closed_at, NULLIF(created_at, ''), strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))",
    "INSERT INTO job_history (job, stage, at, by, note) SELECT id, stage, stage_at, 'import', 'stage 2' FROM jobs",
)

# Stage 4: jobs remade (SQLite cannot alter a CHECK): origin `next`, `next_rank` = the place on its owner's next
# list; R44: a listed job is open and not current, or the write raises. Columns in the stage-3 order, next_rank last.
_JOBS_V4 = """CREATE TABLE jobs_v4 (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner INTEGER NOT NULL REFERENCES sessions(id),
        title TEXT NOT NULL, text TEXT NOT NULL,
        origin TEXT NOT NULL CHECK (origin IN ('handover', 'queued', 'request', 'log', 'next', 'external')),
        origin_from INTEGER REFERENCES sessions(id), origin_id TEXT, origin_name TEXT NOT NULL DEFAULT '',
        owner_name TEXT,
        created_at TEXT NOT NULL, closed_at TEXT,
        closed_how TEXT CHECK (closed_how IN ('done', 'dropped', 'merged')),
        backlog_order INTEGER,
        stage TEXT NOT NULL DEFAULT 'intake' CHECK (stage IN
            ('intake', 'spec', 'plan', 'build', 'review', 'gates', 'done')),
        stage_at TEXT, current INTEGER NOT NULL DEFAULT 0, set_aside TEXT,
        plan_file TEXT, plan_task INTEGER, plan_done INTEGER, plan_total INTEGER,
        next_rank INTEGER,
        CHECK (next_rank IS NULL OR (current = 0 AND closed_at IS NULL)))"""
_JOB_COLUMNS = ('id, owner, title, text, origin, origin_from, origin_id, origin_name, owner_name, created_at, '
                'closed_at, closed_how, backlog_order, stage, stage_at, current, set_aside, plan_file, plan_task, '
                'plan_done, plan_total')
_JOB_INDEXES = ('CREATE INDEX jobs_open ON jobs (owner, origin) WHERE closed_at IS NULL',
                'CREATE UNIQUE INDEX jobs_current ON jobs (owner) WHERE current = 1')


def _remake_jobs(conn: Connection, table: str, create: str, indexes: Iterable[str], columns: str | None = None) -> None:
    """jobs replaced by `table`, which `create` makes: `columns` copied (None: each column both tables hold; a test's
    hand-made older table may lack some; an old column the new table lacks is refused, StoreDamaged); ids, the id sequence, the rows naming jobs(id) and `indexes` kept. The drop
    deletes the sequence's row and the copy sets it to max(id): the old value is read first. Foreign keys were never
    enforced, so a broken reference is old data: said, kept. The file's one DROP of jobs (test_job_store guards it)."""
    if conn.execute('PRAGMA foreign_keys').fetchone()[0]:  # the drop deletes every row: job_history's key would
        raise RuntimeError('The jobs rebuild needs foreign keys off (connect leaves them off).')  # refuse it
    found = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'jobs'").fetchone()
    old = found[0] if found is not None else 0
    conn.execute(create)
    if columns is None:
        held = [row[1] for row in conn.execute('PRAGMA table_info(jobs)')]
        made = [row[1] for row in conn.execute(f'PRAGMA table_info({table})')]
        lost = [name for name in held if name not in made]
        if lost:  # a hand-added column (T1-M1): refused before the drop; the caller's rollback keeps the old table
            raise StoreDamaged(conn.path, f'its jobs table holds {", ".join(lost)}, which the rebuild has no place for')
        columns = ', '.join(name for name in made if name in held)
    conn.execute(f'INSERT INTO {table} ({columns}) SELECT {columns} FROM jobs')
    conn.execute('DROP TABLE jobs')
    conn.execute(f'ALTER TABLE {table} RENAME TO jobs')
    raise_job_sequence(conn, old)
    for statement in indexes:
        conn.execute(statement)
    for problem in conn.execute('PRAGMA foreign_key_check').fetchall():
        print(f'sessions.db: {tuple(problem)} names a missing row; kept as it was', file=sys.stderr)


def _rebuild_jobs(conn: Connection) -> None:
    """3 -> 4 (R51): jobs remade with origin `next` and `next_rank`; job_history kept."""
    _remake_jobs(conn, 'jobs_v4', _JOBS_V4, _JOB_INDEXES, _JOB_COLUMNS)


def _list_status_lines(conn: Connection) -> None:
    """3 -> 4 (R52): each status row's next lines onto its session's list (rules 1-2 and new; what is left out
    said on stderr); the column holds nothing after."""
    stamp = conn.execute("SELECT strftime('%Y-%m-%dT%H:%M:%SZ', 'now')").fetchone()[0]
    for row in conn.execute('SELECT session, next, at FROM statuses').fetchall():
        try:
            raw = json.loads(row['next'] or '[]')
        except ValueError:
            raw = []
        lines = [line for line in raw if isinstance(line, str) and line.strip()] if isinstance(raw, list) else []
        for said in (import_next(conn, row['session'], lines, row['at'] or stamp, stamp, visible_only=False)
                     if lines else ()):
            print(f'sessions.db upgrade: {said}', file=sys.stderr)
    conn.execute("UPDATE statuses SET next = '[]'")

# Journal mode DELETE (never WAL): every commit writes sessions.db itself, which the coordinator mod's beat watches.
SCHEMA = (
    """CREATE TABLE sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id TEXT NOT NULL UNIQUE,
        has_file INTEGER NOT NULL DEFAULT 1,
        note TEXT, name TEXT, pid INTEGER, proc_start TEXT,
        cwd TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT '',
        ask_last INTEGER NOT NULL DEFAULT 0,
        queue_done TEXT NOT NULL DEFAULT '[]',
        extra TEXT)""",
    """CREATE TABLE former_ids (
        conversation_id TEXT PRIMARY KEY,
        session INTEGER NOT NULL REFERENCES sessions(id),
        position INTEGER NOT NULL)""",
    """CREATE TABLE statuses (
        session INTEGER PRIMARY KEY REFERENCES sessions(id),
        doing TEXT NOT NULL, next TEXT NOT NULL, stuck TEXT NOT NULL, stuck_on TEXT, at TEXT NOT NULL)""",
    """CREATE TABLE waits (
        session INTEGER PRIMARY KEY REFERENCES sessions(id),
        on_session INTEGER REFERENCES sessions(id), on_id TEXT NOT NULL, on_name TEXT NOT NULL,
        job TEXT NOT NULL, then_text TEXT NOT NULL, since TEXT NOT NULL)""",
    """CREATE TABLE starts (
        session INTEGER NOT NULL REFERENCES sessions(id), position INTEGER NOT NULL,
        day TEXT NOT NULL, task TEXT NOT NULL, at TEXT NOT NULL, started_by TEXT NOT NULL, grant_stamp TEXT,
        PRIMARY KEY (session, position))""",
    """CREATE TABLE asks (
        session INTEGER NOT NULL REFERENCES sessions(id), id INTEGER NOT NULL,
        run TEXT NOT NULL, why TEXT NOT NULL, at TEXT NOT NULL,
        PRIMARY KEY (session, id))""",
    """CREATE TABLE jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner INTEGER NOT NULL REFERENCES sessions(id),
        title TEXT NOT NULL, text TEXT NOT NULL,
        origin TEXT NOT NULL CHECK (origin IN ('handover', 'queued', 'request', 'log', 'external')),
        origin_from INTEGER REFERENCES sessions(id), origin_id TEXT, origin_name TEXT NOT NULL DEFAULT '',
        owner_name TEXT,
        created_at TEXT NOT NULL, closed_at TEXT,
        closed_how TEXT CHECK (closed_how IN ('done', 'dropped', 'merged')),
        backlog_order INTEGER)""",
    'CREATE INDEX jobs_open ON jobs (owner, origin) WHERE closed_at IS NULL',
    """CREATE TABLE coordinator (
        only INTEGER PRIMARY KEY CHECK (only = 1),
        data TEXT NOT NULL)""",
    """CREATE TABLE settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL)""",
    _USAGE,
    *_JOB_STAGES,  # jobs made in its version-2 shape, then altered: one source for create and upgrade
)

# 4 -> 5 (projects spec): a delivery date, its reason, tasks linked from any session, task-after-task holds.
# Foreign keys stay off (the jobs rebuild needs them off): sessions.py checks every reference before it writes.
_JOBS_PROJECT_INDEX = 'CREATE INDEX jobs_project ON jobs (project) WHERE project IS NOT NULL'
_PROJECTS = (
    """CREATE TABLE projects (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        lead INTEGER REFERENCES sessions(id),
        start TEXT NOT NULL,
        due TEXT,
        due_why TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL, closed_at TEXT,
        closed_how TEXT CHECK (closed_how IN ('done', 'dropped')))""",
    """CREATE TABLE project_history (
        project INTEGER NOT NULL REFERENCES projects(id), at TEXT NOT NULL,
        by TEXT NOT NULL CHECK (by IN ('session', 'command')), change TEXT NOT NULL)""",
    'ALTER TABLE jobs ADD COLUMN project INTEGER REFERENCES projects(id)',
    "ALTER TABLE jobs ADD COLUMN phase TEXT CHECK (phase IS NULL OR phase IN ('analysis', 'design', 'build', "
    "'rollout'))",
    """CREATE TABLE job_after (
        job INTEGER NOT NULL REFERENCES jobs(id), after INTEGER NOT NULL REFERENCES jobs(id),
        PRIMARY KEY (job, after), CHECK (job <> after))""",
    _JOBS_PROJECT_INDEX,
)

# Schema 6 (analysis and design spec): a project's documents folder, absolute or relative to the workspace root.
_PROJECT_DOCS = ('ALTER TABLE projects ADD COLUMN docs TEXT',)

# Schema 7 (j441, j444): an ask is a command or, with no command, a question for the user; it names the job it was
# asked in, and `turn` marks one the mod made from a turn that ended on a question (the user's next prompt answers it).
_ASK_FIELDS = ('ALTER TABLE asks ADD COLUMN job INTEGER', 'ALTER TABLE asks ADD COLUMN turn INTEGER NOT NULL DEFAULT 0')
# j152: `turn` 2 = a turn's ask whose question dialog is open (payload `dialog`). No schema bump: an older reader takes
# 2 as a truthy turn, as before.
TURN_DIALOG = 2

# Schema 8 (the user, 2026-10-22): each session's running agents, as its mod last counted them (`agents`); the board
# draws one box per agent under its bar.
_AGENTS = ("""CREATE TABLE IF NOT EXISTS agents (
        session INTEGER PRIMARY KEY REFERENCES sessions(id),
        running INTEGER NOT NULL,
        at TEXT NOT NULL)""",)

# Schema 9 (j631, remote mode): an ask's detail (the options, for a phone) and whether it waits for the user at the PC;
# `ask_answers` holds the user's words the coordinator relayed, apart from `asks` because a session's own write
# deletes and re-inserts its asks (write_session): an answer column would be lost to a write racing it.
_ASK_REMOTE = (
    "ALTER TABLE asks ADD COLUMN detail TEXT NOT NULL DEFAULT ''",
    'ALTER TABLE asks ADD COLUMN at_pc INTEGER NOT NULL DEFAULT 0',
    """CREATE TABLE IF NOT EXISTS ask_answers (
        session INTEGER NOT NULL REFERENCES sessions(id), id INTEGER NOT NULL,
        text TEXT NOT NULL, at TEXT NOT NULL, by TEXT NOT NULL,
        PRIMARY KEY (session, id))""",
)

# Schema 10 (roadmap page): a project's place on the roadmap; None: unranked.
_PROJECT_RANK = ('ALTER TABLE projects ADD COLUMN rank INTEGER',)

# Schema 11 (roadmap difficulty): the strongest agent seen under a job; None: no agent seen.
_JOB_AGENT_LEVEL = ('ALTER TABLE jobs ADD COLUMN model TEXT', 'ALTER TABLE jobs ADD COLUMN effort TEXT')

# Schema 12 (OpenRig pick 3): what a session's calls showed for its current job, a row per sighting: `committed` (the
# hash), `pushed` (the ref updated), `tested` (`<result>: <counts>`, the runner's total line). Rows only, never a claim.
FACT_KINDS = ('committed', 'pushed', 'tested')
_JOB_FACTS = (
    """CREATE TABLE IF NOT EXISTS job_facts (
        job INTEGER NOT NULL REFERENCES jobs(id),
        kind TEXT NOT NULL CHECK (kind IN ('committed', 'pushed', 'tested')),
        value TEXT NOT NULL, at TEXT NOT NULL)""",
    'CREATE INDEX IF NOT EXISTS job_facts_job ON job_facts (job)',
)


def _per_job_blocks(conn: Connection) -> None:
    """Schema 13 (j68 T5): the job an ask or stuck line holds (`--job`, autonomous mode); NULL: the whole session.
    Added only where missing: a test's hand-made older table may lack or hold them."""
    for table, column in (('asks', 'blocks'), ('statuses', 'stuck_job')):
        if column not in {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}:
            conn.execute(f'ALTER TABLE {table} ADD COLUMN {column} INTEGER')


def _decisions(conn: Connection) -> None:
    """Schema 14 (j68 T6, spec D5): each decision a session took for the user (`decided`); `session` = its
    conversation id, `where_` = the file or commit holding it, `job` = the job it was taken in, else NULL."""
    conn.execute("""CREATE TABLE IF NOT EXISTS decisions (
        id INTEGER PRIMARY KEY, at TEXT NOT NULL, session TEXT NOT NULL, text TEXT NOT NULL, where_ TEXT NOT NULL,
        taste INTEGER NOT NULL DEFAULT 0 CHECK (taste IN (0,1)), job INTEGER)""")


def _key_flag(conn: Connection) -> None:
    """Schema 15 (j108 D1): a session's key flag; NULL = default (lead of an open project, else the coordinator),
    1 = key, 0 = not key. Lives on the sessions row: a row merged away loses its flag (plan ruling M8)."""
    if 'key_flag' not in {row[1] for row in conn.execute('PRAGMA table_info(sessions)')}:
        conn.execute('ALTER TABLE sessions ADD COLUMN key_flag INTEGER')


def _ask_log(conn: Connection) -> None:
    """Schema 16 (j171 D1, D5): an ask's `later` (when you can: off the phone's buzz), added only where missing; and
    `ask_log`, every ask ever stored, filled by a trigger: a record rewrite re-inserts its asks, and the log's key
    keeps that from counting twice. Backfilled from the asks open now. Additive: no row rewritten."""
    if 'later' not in {row[1] for row in conn.execute('PRAGMA table_info(asks)')}:
        conn.execute('ALTER TABLE asks ADD COLUMN later INTEGER NOT NULL DEFAULT 0')
    conn.execute("""CREATE TABLE IF NOT EXISTS ask_log (
        session INTEGER NOT NULL, id INTEGER NOT NULL, at TEXT NOT NULL, run TEXT NOT NULL, why TEXT NOT NULL,
        PRIMARY KEY (session, id))""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS ask_logged AFTER INSERT ON asks BEGIN
        INSERT OR IGNORE INTO ask_log (session, id, at, run, why) VALUES (NEW.session, NEW.id, NEW.at, NEW.run, NEW.why);
        END""")
    conn.execute('INSERT OR IGNORE INTO ask_log (session, id, at, run, why) SELECT session, id, at, run, why FROM asks')


# Schema 17 (j58, cross-harness inbox): jobs remade (SQLite cannot alter a CHECK): origin `external` = filed by an
# outside harness; `cleared_at`, `cleared_by` = the coordinator cleared it. Columns in an upgraded table's order:
# _JOBS_V4's, schema 5's project and phase, schema 11's model and effort, then the two new.
_JOBS_V17 = """CREATE TABLE jobs_v17 (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner INTEGER NOT NULL REFERENCES sessions(id),
        title TEXT NOT NULL, text TEXT NOT NULL,
        origin TEXT NOT NULL CHECK (origin IN ('handover', 'queued', 'request', 'log', 'next', 'external')),
        origin_from INTEGER REFERENCES sessions(id), origin_id TEXT, origin_name TEXT NOT NULL DEFAULT '',
        owner_name TEXT,
        created_at TEXT NOT NULL, closed_at TEXT,
        closed_how TEXT CHECK (closed_how IN ('done', 'dropped', 'merged')),
        backlog_order INTEGER,
        stage TEXT NOT NULL DEFAULT 'intake' CHECK (stage IN
            ('intake', 'spec', 'plan', 'build', 'review', 'gates', 'done')),
        stage_at TEXT, current INTEGER NOT NULL DEFAULT 0, set_aside TEXT,
        plan_file TEXT, plan_task INTEGER, plan_done INTEGER, plan_total INTEGER,
        next_rank INTEGER,
        project INTEGER REFERENCES projects(id),
        phase TEXT CHECK (phase IS NULL OR phase IN ('analysis', 'design', 'build', 'rollout')),
        model TEXT, effort TEXT,
        cleared_at TEXT, cleared_by TEXT CHECK (cleared_by IN ('coordinator')),
        CHECK (next_rank IS NULL OR (current = 0 AND closed_at IS NULL)))"""
# An outside harness's name, once added; the coordinator's messages to one, read_at NULL until it reads them.
_INBOX = (
    'CREATE TABLE IF NOT EXISTS externals (name TEXT PRIMARY KEY, added_at TEXT NOT NULL)',
    """CREATE TABLE IF NOT EXISTS outbox (
        id INTEGER PRIMARY KEY, to_name TEXT NOT NULL, from_session TEXT NOT NULL, from_name TEXT NOT NULL,
        text TEXT NOT NULL, created_at TEXT NOT NULL, read_at TEXT)""",
)


def _rebuild_jobs_v17(conn: Connection) -> None:
    """16 -> 17: jobs remade from _JOBS_V17 by its own columns, each copied by name; job_history, job_after and
    job_facts kept (ids kept)."""
    _remake_jobs(conn, 'jobs_v17', _JOBS_V17, (*_JOB_INDEXES, _JOBS_PROJECT_INDEX))


# Schema 18 (j219, merge): one `merges` row per merge (counts, sources: JSON); one `merged_sessions` row per retired
# name, name_key casefold, newest merge wins. Column `target`: `into` is an SQLite keyword (spec rev 2.1).
_MERGES = (
    """CREATE TABLE IF NOT EXISTS merges (
        id INTEGER PRIMARY KEY, target INTEGER REFERENCES sessions(id), at TEXT, new_name TEXT, plan_id TEXT,
        snapshot TEXT, counts TEXT, sources TEXT)""",
    """CREATE TABLE IF NOT EXISTS merged_sessions (
        name TEXT, name_key TEXT UNIQUE, target INTEGER REFERENCES sessions(id),
        merge_id INTEGER REFERENCES merges(id))""",
)

# Schema 19 (j404): an opened session's own sessions columns; logic in sessions_opened_store (this file's line budget).
_OPENED = ('parent INTEGER', "opened_state TEXT CHECK (opened_state IN ('opening', 'running'))", 'opened_at TEXT',
           "opened_route TEXT CHECK (opened_route IN ('vscode', 'console'))", 'opened_model TEXT')


class _OpenedRows(Protocol):  # what this file calls of sessions_opened_store, typed (review M4)
    def add_columns(self, conn: sqlite3.Connection, definitions: Iterable[str]) -> None: ...
    def repoint_parents(self, conn: sqlite3.Connection, gone: int, into: int) -> None: ...
    def mark_running(self, conn: sqlite3.Connection, key: int) -> None: ...
    def clear_opened(self, conn: sqlite3.Connection, key: int) -> None: ...


def _opened() -> _OpenedRows:
    import sessions_opened_store  # lazy: it imports this module
    return sessions_opened_store


def _opened_columns(conn: Connection) -> None:
    _opened().add_columns(conn, _OPENED)


# Schema 20 (j377 G10): each answer the coordinator relayed, kept for the board after the ask's answer is read; merge
# moves its rows, forget keeps them (audit). `session`, `recorder`: sessions keys.
_RELAYED_ANSWERS = ('CREATE TABLE IF NOT EXISTS relayed_answers (id INTEGER PRIMARY KEY, at TEXT NOT NULL, session '
                    'INTEGER NOT NULL, ask_id INTEGER NOT NULL, question TEXT NOT NULL, words TEXT NOT NULL, recorder '
                    'INTEGER, typed_after TEXT, shown_at TEXT)',)


# Steps taking version N to N + 1, in order: SQL text, or a callable taking the connection.
UPGRADES: dict[int, tuple[str | Callable[[Connection], None], ...]] = {
    1: (_USAGE,), 2: (*_JOB_STAGES, *_JOB_STAGES_FILL), 3: (_rebuild_jobs, _list_status_lines), 4: _PROJECTS,
    5: _PROJECT_DOCS, 6: _ASK_FIELDS, 7: _AGENTS, 8: _ASK_REMOTE, 9: _PROJECT_RANK, 10: _JOB_AGENT_LEVEL,
    11: _JOB_FACTS, 12: (_per_job_blocks,), 13: (_decisions,), 14: (_key_flag,), 15: (_ask_log,),
    16: (_rebuild_jobs_v17, *_INBOX), 17: _MERGES, 18: (_opened_columns,),
    # 19 -> 20 adds the opened columns again where missing: a database the j377 branch made at its own 19 lacks them
    19: (_opened_columns, *_RELAYED_ANSWERS)}


class StoreError(Exception):
    """The database could not be used; `path` names its file."""

    def __init__(self, path: Path | None, detail: str) -> None:
        super().__init__(detail)
        self.path, self.detail = path, detail


class StoreBusy(StoreError):
    """Busy, locked, or not openable now: SQLite's OperationalError. Never damage (spec J1)."""


class StoreReadOnly(StoreError):
    """The database or its folder cannot be written here (CIDE #6: the Bash sandbox mounts .claude read-only)."""


class StoreDamaged(StoreError):
    """Not a database, or malformed: a bare sqlite3.DatabaseError (SQLite's NOTADB, CORRUPT)."""


class StoreNewer(StoreError):
    """Its schema is newer than this script."""


class Connection(sqlite3.Connection):
    """A connection that knows its file, for the errors' words."""

    path: Path


@contextlib.contextmanager
def classified(path: Path | None) -> Iterator[None]:
    """sqlite3's errors as the store's. An IntegrityError and the like (a bug) pass unchanged."""
    try:
        yield
    except sqlite3.OperationalError as error:
        if _read_only(error):
            raise StoreReadOnly(path, str(error)) from error
        raise StoreBusy(path, str(error)) from error
    except sqlite3.DatabaseError as error:
        if type(error) is sqlite3.DatabaseError:
            raise StoreDamaged(path, str(error)) from error
        raise


def _read_only(error: sqlite3.OperationalError) -> bool:
    """SQLITE_READONLY or one of its extended codes (low byte 8); Python 3.10 has no code, so the text."""
    code = getattr(error, 'sqlite_errorcode', None)
    return (code & 0xFF) == 8 if isinstance(code, int) else 'readonly' in str(error).lower()


# -- outside text (j58): the cleaner, here so every row read can use it ----------------------------------------------

TITLE_MAX = 120
UNTITLED = '(untitled)'
# controls, formats (bidi, zero width), surrogates, private use, unassigned, Unicode line and paragraph breaks
DROPPED_CATEGORIES = frozenset({'Cc', 'Cf', 'Cs', 'Co', 'Cn', 'Zl', 'Zp'})
KEPT_CONTROLS = frozenset({'\n', '\t'})


def sanitize(text: str) -> str:
    """Every line break -> `\\n`; drops each character that could forge a line, hide text or reorder it."""
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    return ''.join(character for character in text
                   if character in KEPT_CONTROLS or unicodedata.category(character) not in DROPPED_CATEGORIES)


def title_of(text: str) -> str:
    """First non-blank line of the sanitised text, stripped, cut to TITLE_MAX; none -> `(untitled)`."""
    for line in sanitize(text).split('\n'):
        stripped = line.strip()
        if stripped:
            return stripped[:TITLE_MAX].rstrip()
    return UNTITLED


def _row(cursor: sqlite3.Cursor, values: tuple[Any, ...]) -> sqlite3.Row:
    """Each row as sqlite3.Row; a job row of origin `external` (it names origin and title) with its title cleaned
    again by title_of: stored outside text is same-user writable, so every print path gets the clean title (j58 I1).
    A title that is no text reads `(untitled)`."""
    if 'external' in values:
        names = [column[0] for column in cursor.description]
        if 'origin' in names and 'title' in names and values[names.index('origin')] == 'external':
            at = names.index('title')
            title = values[at]
            values = (*values[:at], title_of(title if isinstance(title, str) else ''), *values[at + 1:])
    return sqlite3.Row(cursor, values)


def connect(path: Path, read_only: bool = False) -> Connection:
    """A connection in autocommit mode (Python issues no BEGIN of its own: spec J8). Read-write sets the journal to
    DELETE, which a database left in WAL would otherwise keep; read-only opens an existing file only."""
    with classified(path):
        if read_only:
            conn = sqlite3.connect(f'{path.resolve().as_uri()}?mode=ro', uri=True, timeout=BUSY_SECONDS,
                                   isolation_level=None, factory=Connection)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists() and not os.access(path.parent, os.W_OK):  # SQLite would say CANTOPEN: busy
                raise StoreReadOnly(path, f'{path.parent} cannot be written')
            conn = sqlite3.connect(path, timeout=BUSY_SECONDS, isolation_level=None, factory=Connection)
    conn.path = path
    conn.row_factory = _row
    if not read_only:
        with classified(path):
            conn.execute('PRAGMA journal_mode = DELETE')
    return conn


def begin_write(conn: Connection) -> None:
    """Take the write lock now (BEGIN IMMEDIATE), waiting up to BUSY_SECONDS for another write to end."""
    with classified(conn.path):
        conn.execute('BEGIN IMMEDIATE')


def begin_read(conn: Connection) -> None:
    """One read transaction: what the reads inside it see is one moment's."""
    with classified(conn.path):
        conn.execute('BEGIN')


def commit(conn: Connection) -> None:
    with classified(conn.path):
        if conn.in_transaction:
            conn.execute('COMMIT')


def rollback(conn: Connection) -> None:
    with classified(conn.path):
        if conn.in_transaction:
            conn.execute('ROLLBACK')


def version(conn: Connection) -> int:
    """The schema version (0: never made). Newer than this script: StoreNewer."""
    with classified(conn.path):
        found = conn.execute('PRAGMA user_version').fetchone()[0]
    if found > SCHEMA_VERSION:
        raise StoreNewer(conn.path, f'schema {found}, this script knows {SCHEMA_VERSION}')
    return found


def create(conn: Connection) -> None:
    """The schema, in the open write transaction, on a database at version 0."""
    with classified(conn.path):
        for statement in SCHEMA:
            conn.execute(statement)
        _rebuild_jobs(conn)  # SCHEMA is the version-3 shape: one source for create and upgrade
        for statement in (*_PROJECTS, *_PROJECT_DOCS, *_ASK_FIELDS, *_AGENTS, *_ASK_REMOTE, *_PROJECT_RANK,
                          *_JOB_AGENT_LEVEL, *_JOB_FACTS):
            conn.execute(statement)
        _per_job_blocks(conn)
        _decisions(conn)
        _key_flag(conn)
        _ask_log(conn)
        _rebuild_jobs_v17(conn)  # the upgrade's own step: a fresh table and an upgraded one alike
        for statement in (*_INBOX, *_MERGES, *_RELAYED_ANSWERS):
            conn.execute(statement)
        _opened_columns(conn)
        conn.execute(f'PRAGMA user_version = {SCHEMA_VERSION}')


def upgrade(conn: Connection, found: int) -> None:
    """An older schema brought forward to SCHEMA_VERSION, in the open write transaction."""
    with classified(conn.path):
        for step in range(found, SCHEMA_VERSION):
            for statement in UPGRADES.get(step, ()):
                statement(conn) if callable(statement) else conn.execute(statement)
        conn.execute(f'PRAGMA user_version = {SCHEMA_VERSION}')


def get_setting(conn: Connection, key: str) -> object:
    with classified(conn.path):
        row = conn.execute('SELECT value FROM settings WHERE key = ?', (key,)).fetchone()
    return json.loads(row['value']) if row is not None else None


def set_setting(conn: Connection, key: str, value: object) -> None:
    with classified(conn.path):
        conn.execute('INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)', (key, json.dumps(value)))


def last_job_id(conn: Connection) -> int:
    """The highest job id ever given (AUTOINCREMENT's sequence): no id at or below it is given again."""
    with classified(conn.path):
        row = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'jobs'").fetchone()
    return row['seq'] if row is not None else 0


def raise_job_sequence(conn: Connection, at_least: int) -> None:
    """Jobs made from now on get ids above `at_least` (the import: past every queue id ever given)."""
    if at_least <= last_job_id(conn):
        return
    with classified(conn.path):
        if conn.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = 'jobs'", (at_least,)).rowcount == 0:
            conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('jobs', ?)", (at_least,))


def backup(conn: Connection, folder: Path, today: str) -> Path:
    """A consistent copy (sqlite3's backup API, safe while others write) to <folder>/backup/sessions-<today>.db;
    the newest BACKUPS_KEPT kept. Errors name the source database."""
    target_folder = folder / 'backup'
    target_folder.mkdir(parents=True, exist_ok=True)
    target = target_folder / f'sessions-{today}.db'
    _copy(conn, target)
    for old in sorted(target_folder.glob('sessions-*.db'))[:-BACKUPS_KEPT]:
        with contextlib.suppress(OSError):
            old.unlink()
    return target


REPLACE_TRIES = 10
REPLACE_PAUSE_SECONDS = 0.05


def replace_with_retries(source: str | Path, target: Path) -> None:
    """os.replace, retried briefly on PermissionError (Windows: the target is open in a reader; review M6). Here, not
    in sessions_files: that imports this module."""
    for attempt in range(REPLACE_TRIES):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == REPLACE_TRIES - 1:
                raise
            time.sleep(REPLACE_PAUSE_SECONDS)


def _copy(conn: Connection, target: Path) -> None:
    """Copy to `<target>.partial` (no backup glob matches it), check it, then rename onto `target`: a copy cut short
    never stands as a backup (review B-F7). On any failure the partial goes."""
    partial = target.with_name(target.name + '.partial')
    try:
        with classified(conn.path):
            copy = sqlite3.connect(partial)
            try:
                conn.backup(copy)
                verdict = copy.execute('PRAGMA quick_check').fetchone()[0]
            finally:
                copy.close()
        if verdict != 'ok':
            raise StoreDamaged(conn.path, f'its copy failed the check: {verdict}')
        replace_with_retries(partial, target)
    finally:
        with contextlib.suppress(OSError):
            partial.unlink()


def backup_before_upgrade(conn: Connection, folder: Path, today: str) -> Path:
    """The copy before an upgrade rewrites a table (R43, R51): <folder>/backup/pre-v<N>-<today>.db, outside the
    daily copies' prune, so kept. Only outside a transaction: a backup from a connection holding a write
    transaction waits on itself for ever (measured: hung > 120 s)."""
    target = folder / 'backup' / f'pre-v{SCHEMA_VERSION}-{today}.db'
    if target.is_file():
        return target  # P6: the first copy stands; a second process may copy after the first one's upgrade
    target.parent.mkdir(parents=True, exist_ok=True)
    _copy(conn, target)
    return target


def newest_backup(folder: Path) -> Path | None:
    found = sorted((folder / 'backup').glob('sessions-*.db')) if (folder / 'backup').is_dir() else []
    return found[-1] if found else None


# -- a session's record ------------------------------------------------------------------------------------------

_PAYLOAD_KEYS = {'sessionId', 'note', 'name', 'pid', 'procStart', 'cwd', 'updatedAt', 'askLast', 'backlog', 'waiting',
                 'status', 'starts', 'formerIds', 'queueDone', 'asks', 'nextJobs', 'currentJob'}


def _key_of(conn: Connection, conversation_id: str, follow_merged: bool = True) -> int | None:
    """The row of a conversation: the session now under that id, else the one that had it before a /clear, else
    (`follow_merged`) the target of a merge that took it in."""
    row = conn.execute('SELECT id FROM sessions WHERE conversation_id = ?', (conversation_id,)).fetchone()
    if row is not None:
        return row['id']
    row = conn.execute('SELECT session FROM former_ids WHERE conversation_id = ?', (conversation_id,)).fetchone()
    if row is not None:
        return row['session']
    return merged_conversation(conn, conversation_id) if follow_merged else None


# -- merge records (j219, spec M7) ---------------------------------------------------------------------------------

@dataclass(frozen=True)
class MergeRecord:
    """A `merges` row, JSON read; `names`: the retired names it still holds (a newer merge may have taken some)."""
    id: int
    target: int
    at: str
    new_name: str
    plan_id: str
    snapshot: str
    counts: dict
    sources: list[dict]
    names: list[str]


def record_merge(conn: Connection, target: int, new_name: str, plan_id: str, snapshot: str, counts: dict,
                 sources: list[dict], names: list[str], stamp: str) -> int:
    """One merge recorded: its `merges` row and a `merged_sessions` row per name; a name another merge holds is
    replaced (newest wins). Returns the merge's id. A malformed record (counts not a dict; a source not a dict
    with a list of str `ids`): ValueError, nothing written."""
    if not isinstance(counts, dict) or _well_formed(sources) is None:
        raise ValueError('record_merge: counts must be a dict, sources a list of dicts each with a list of str ids')
    with classified(conn.path):
        conn.execute('INSERT INTO merges (target, at, new_name, plan_id, snapshot, counts, sources) '
                     'VALUES (?, ?, ?, ?, ?, ?, ?)',
                     (target, stamp, new_name, plan_id, snapshot, json.dumps(counts), json.dumps(sources)))
        number: int = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        conn.executemany('INSERT OR REPLACE INTO merged_sessions (name, name_key, target, merge_id) '
                         'VALUES (?, ?, ?, ?)', [(name, name.casefold(), target, number) for name in names])
    return number


def merged_name(conn: Connection, name: str) -> tuple[int, str] | None:
    """A retired name's target row and the name as recorded; casefold match."""
    with classified(conn.path):
        row = conn.execute('SELECT target, name FROM merged_sessions WHERE name_key = ?', (name.casefold(),)).fetchone()
    return (row['target'], row['name']) if row is not None else None


def _well_formed(sources: object) -> list[dict] | None:
    """`sources` when a list of dicts each with a list of str `ids`; else None."""
    if not isinstance(sources, list) or not all(
            isinstance(item, dict) and isinstance(item.get('ids'), list)
            and all(isinstance(sid, str) for sid in item['ids']) for item in sources):
        return None
    return sources


def _parsed(row: sqlite3.Row) -> tuple[dict, list[dict]] | None:
    """A stored record's counts and sources; None when either is not valid JSON of its shape (a hand-edited or
    damaged row: skipped by every reader, never raised)."""
    try:
        counts, sources = json.loads(row['counts'] or ''), json.loads(row['sources'] or '')
    except ValueError:
        return None
    well = _well_formed(sources)
    return (counts, well) if isinstance(counts, dict) and well is not None else None


def _has_merges(conn: Connection) -> bool:
    """Schema 18's tables there: an upgrade's earlier steps (and their tests) run on a database without them."""
    return _has_table(conn, 'merges')


def _has_table(conn: Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def merged_conversation(conn: Connection, conversation_id: str) -> int | None:
    """The target of the newest merge whose sources held this conversation id (any of a source's ids)."""
    with classified(conn.path):
        if not _has_merges(conn):
            return None
        rows = conn.execute('SELECT target, counts, sources FROM merges ORDER BY id DESC').fetchall()
    for row in rows:
        parsed = _parsed(row)
        if parsed is not None and any(conversation_id in item['ids'] for item in parsed[1]):
            return row['target']
    return None


def merge_records(conn: Connection) -> list[MergeRecord]:
    """Every merge, oldest first; a malformed stored record skipped."""
    with classified(conn.path):
        rows = conn.execute('SELECT * FROM merges ORDER BY id').fetchall()
        names: dict[int, list[str]] = {}
        for found in conn.execute('SELECT merge_id, name FROM merged_sessions ORDER BY rowid'):
            names.setdefault(found['merge_id'], []).append(found['name'])
    return [MergeRecord(id=row['id'], target=row['target'], at=row['at'], new_name=row['new_name'],
                        plan_id=row['plan_id'], snapshot=row['snapshot'], counts=parsed[0], sources=parsed[1],
                        names=names.get(row['id'], [])) for row in rows if (parsed := _parsed(row)) is not None]


def conversation_of(conn: Connection, session: int, kept: bool = False) -> str | None:
    """A sessions row's conversation id; None when no such row, or with `kept` a row with no record (forget)."""
    with classified(conn.path):
        row = conn.execute('SELECT conversation_id FROM sessions WHERE id = ?' + (' AND has_file = 1' if kept else ''),
                           (session,)).fetchone()
    return row['conversation_id'] if row is not None else None


def party(conn: Connection, conversation_id: str, name: str | None) -> int:
    """The row of a session another row names (a sender, a wait's target, a queue's owner); one with no record of
    its own (has_file 0) when it has none yet (spec J13). It never lists as a session."""
    with classified(conn.path):
        key = _key_of(conn, conversation_id)
        if key is not None:
            return key
        return conn.execute('INSERT INTO sessions (conversation_id, has_file, name) VALUES (?, 0, ?)',
                            (conversation_id, name or None)).lastrowid


def _merge(conn: Connection, gone: int, into: int, stamp: str, carried_asks: Mapping[int, int] | None = None,
           set_aside_all: bool = False) -> None:
    """Row `gone` becomes row `into`: what names it names `into`; its own rows and itself go. Of two current jobs,
    `into`'s stays current and `gone`'s is set aside at `stamp` (one current job a session); `set_aside_all`: `gone`'s
    set aside even when `into` has none (merge, R29). `carried_asks`: its ask id -> the adopter's new id; their
    relayed answers move with them (review B-F8). Merge records naming `gone` as target name `into`, always (a
    target adopted keeps its retired names, R10; else they would dangle)."""
    conn.executemany('UPDATE OR REPLACE ask_answers SET session = ?, id = ? WHERE session = ? AND id = ?',
                     [(into, new, gone, old) for old, new in (carried_asks or {}).items()])
    if set_aside_all:
        _set_current_aside(conn, gone, stamp)
    conn.execute('UPDATE jobs SET current = 0, set_aside = ? WHERE owner = ? AND current = 1 '
                 'AND EXISTS (SELECT 1 FROM jobs WHERE owner = ? AND current = 1)', (stamp, gone, into))
    if _has_merges(conn):
        for table in ('merges', 'merged_sessions'):
            conn.execute(f'UPDATE {table} SET target = ? WHERE target = ?', (into, gone))
    conn.execute('UPDATE jobs SET next_rank = next_rank + (SELECT COALESCE(MAX(next_rank) + 1, 0) FROM jobs '
                 'WHERE owner = ?) WHERE owner = ? AND next_rank IS NOT NULL', (into, gone))  # after the adopter's
    conn.execute('UPDATE jobs SET owner = ? WHERE owner = ?', (into, gone))
    conn.execute('UPDATE jobs SET origin_from = ? WHERE origin_from = ?', (into, gone))
    conn.execute('UPDATE waits SET on_session = ? WHERE on_session = ?', (into, gone))
    conn.execute('UPDATE projects SET lead = ? WHERE lead = ?', (into, gone))  # P6: the adopter leads
    conn.execute('UPDATE OR REPLACE former_ids SET session = ? WHERE session = ?', (into, gone))
    conn.execute('DELETE FROM usage WHERE session = ? AND at < (SELECT at FROM usage WHERE session = ?)', (into, gone))
    conn.execute('UPDATE OR IGNORE usage SET session = ? WHERE session = ?', (into, gone))  # the newer reading stays
    # G10: an audit line moves, never goes; a carried ask's takes its new id. Every caller writes an upgraded
    # database: the table is there (T5a-m2: no guard; a missing one fails loud).
    carried = carried_asks or {}  # by row, all read first: a chain (1->2, 2->5) never applies twice
    conn.executemany('UPDATE relayed_answers SET ask_id = ? WHERE id = ?', [
        (carried[ask], row) for row, ask in conn.execute(
            'SELECT id, ask_id FROM relayed_answers WHERE session = ?', (gone,)).fetchall() if ask in carried])
    for column in ('session', 'recorder'):
        conn.execute(f'UPDATE relayed_answers SET {column} = ? WHERE {column} = ?', (into, gone))
    for table in ('statuses', 'waits', 'starts', 'asks', 'ask_answers', 'usage', 'agents'):
        conn.execute(f'DELETE FROM {table} WHERE session = ?', (gone,))
    _opened().repoint_parents(conn, gone, into)  # j404: its children follow; its parent and state carry over
    conn.execute('DELETE FROM sessions WHERE id = ?', (gone,))


def reown_open_jobs(conn: Connection, gone: int, into: int, stamp: str, owner_name: str | None = None) -> list[int]:
    """Row `gone`'s open jobs become row `into`'s (external release, spec D2), _merge's job lines on open jobs only:
    ranked after `into`'s; a current one set aside at `stamp` (never `into`'s current work); `owner_name`, when given,
    the queue's name for them. `gone`'s rows (starts, statuses) and its closed jobs stay. Returns the moved ids."""
    with classified(conn.path):
        moved = [row['id'] for row in conn.execute('SELECT id FROM jobs WHERE owner = ? AND closed_at IS NULL '
                                                   'ORDER BY id', (gone,))]
        conn.execute('UPDATE jobs SET current = 0, set_aside = ? WHERE owner = ? AND current = 1 AND closed_at IS NULL',
                     (stamp, gone))
        conn.execute('UPDATE jobs SET next_rank = next_rank + (SELECT COALESCE(MAX(next_rank) + 1, 0) FROM jobs '
                     'WHERE owner = ?) WHERE owner = ? AND closed_at IS NULL AND next_rank IS NOT NULL', (into, gone))
        conn.execute('UPDATE jobs SET owner = ?, owner_name = COALESCE(?, owner_name) WHERE owner = ? '
                     'AND closed_at IS NULL', (into, owner_name, gone))
        for number in moved:
            stage = conn.execute('SELECT stage FROM jobs WHERE id = ?', (number,)).fetchone()['stage']
            _history(conn, number, stage, stamp, 'command', f'moved to {owner_name}' if owner_name else 'moved')
    return moved


def _own_row(conn: Connection, conversation_id: str, previous_id: str | None, stamp: str) -> int:
    """The writer's row: under its id; else the row of the id it had before (/clear), which takes the new id; else
    a new one. A party row under the new id (others named it first) folds in."""
    row = conn.execute('SELECT id FROM sessions WHERE conversation_id = ?', (conversation_id,)).fetchone()
    before = None
    if previous_id and previous_id != conversation_id:
        found = conn.execute('SELECT id FROM sessions WHERE conversation_id = ?', (previous_id,)).fetchone()
        before = found['id'] if found is not None else None
    if before is not None:
        if row is not None:
            _merge(conn, row['id'], before, stamp)
        conn.execute('UPDATE sessions SET conversation_id = ? WHERE id = ?', (conversation_id, before))
        conn.execute('DELETE FROM former_ids WHERE conversation_id = ?', (conversation_id,))
        return before
    if row is not None:
        return row['id']
    return conn.execute('INSERT INTO sessions (conversation_id) VALUES (?)', (conversation_id,)).lastrowid


def _write_former(conn: Connection, key: int, conversation_id: str, former: Iterable[str], stamp: str) -> None:
    conn.execute('DELETE FROM former_ids WHERE session = ?', (key,))
    for position, sid in enumerate(former):
        if not isinstance(sid, str) or sid == conversation_id:
            continue
        other = conn.execute('SELECT id, has_file FROM sessions WHERE conversation_id = ?', (sid,)).fetchone()
        if other is not None and other['id'] != key and not other['has_file']:
            _merge(conn, other['id'], key, stamp)  # a party row under an id this session had: it was this session
        conn.execute('INSERT OR REPLACE INTO former_ids (conversation_id, session, position) VALUES (?, ?, ?)',
                     (sid, key, position))


def _sender_name(name: object, sender_id: object) -> str:
    """A sender's name as sessions.py reads it back (`_entry`): an empty one is its id's first 8 characters. Stored
    and matched this way, an entry from an unnamed session keeps its job when written back (final review I1)."""
    if isinstance(name, str) and name:
        return name
    return sender_id[:8] if isinstance(sender_id, str) else ''


def _write_backlog(conn: Connection, key: int, entries: Iterable[Mapping], stamp: str) -> None:
    """The backlog as the session's open handover jobs: an entry naming its job (`id`) keeps that job; one that
    names none (a record from before the database) keeps a job matched by content, in order; a new one is a new job;
    a job no longer listed is closed done (`backlog done`)."""
    jobs = conn.execute("SELECT id, origin_id, origin_name, title, text, created_at FROM jobs WHERE owner = ? "
                        "AND origin = 'handover' AND closed_at IS NULL ORDER BY backlog_order, id", (key,)).fetchall()
    unclaimed = {job['id']: job for job in jobs}
    pending: list[tuple[int, Mapping]] = []
    for order, item in enumerate(entries):
        number = item.get('id')
        if isinstance(number, int) and not isinstance(number, bool) and number in unclaimed:
            del unclaimed[number]
            conn.execute('UPDATE jobs SET backlog_order = ? WHERE id = ?', (order, number))
        else:
            pending.append((order, item))
    pool: dict[tuple, list[int]] = {}
    for job in unclaimed.values():
        pool.setdefault((job['origin_id'], _sender_name(job['origin_name'], job['origin_id']), job['title'],
                         job['text'], job['created_at']), []).append(job['id'])
    for order, item in pending:
        name = _sender_name(item.get('from'), item.get('fromId'))
        found = pool.get((item.get('fromId'), name, item.get('job') or '', item.get('text') or '',
                          item.get('received') or ''))
        if found:
            number = found.pop(0)
            del unclaimed[number]
            conn.execute('UPDATE jobs SET backlog_order = ? WHERE id = ?', (order, number))
            continue
        sender = party(conn, item['fromId'], item.get('from')) if isinstance(item.get('fromId'), str) else None
        received = item.get('received') or ''
        number = conn.execute("INSERT INTO jobs (owner, title, text, origin, origin_from, origin_id, origin_name, "
                              "created_at, backlog_order, stage_at, project, phase) "
                              "VALUES (?, ?, ?, 'handover', ?, ?, ?, ?, ?, ?, ?, ?)",
                              (key, item.get('job') or '', item.get('text') or '', sender, item.get('fromId'), name,
                               received, order, received or stamp, item.get('project'),
                               item.get('phase'))).lastrowid  # P10: the link in the INSERT
        _history(conn, number, 'intake', received or stamp, 'command', 'new')
    for number in unclaimed:
        close_job(conn, number, 'done', stamp, 'command')


def _queue_ids(numbers: Iterable[object]) -> list[int]:
    """Queue ids as sessions.py's `_number` takes them: whole numbers from 1, never a bool."""
    return [number for number in numbers if isinstance(number, int) and not isinstance(number, bool) and number >= 1]


def write_session(conn: Connection, payload: Mapping, stamp: str, previous_id: str | None = None,
                  absorbs: str | None = None, carried_asks: Mapping[int, int] | None = None) -> None:
    """A session's payload (sessions.py's `_payload` shape) as rows, in the open write transaction; `stamp`: now,
    for the jobs it closes.

    `previous_id`: the id its conversation had before (/clear, a fork); that row takes the new id. `absorbs`: an
    adopted session's id, whose rows become this one's first, so its jobs keep their ids (spec J22);
    `carried_asks`: its ask ids -> their new ids here, for their answers. Ids in queueDone close those queued jobs
    done."""
    conversation_id = payload['sessionId']
    with classified(conn.path):
        key = _own_row(conn, conversation_id, previous_id, stamp)
        if absorbs is not None:
            theirs = _key_of(conn, absorbs, follow_merged=False)  # never a merge's target through a source's id
            if theirs is not None and theirs != key:
                _merge(conn, theirs, key, stamp, carried_asks)
        extra = {name: value for name, value in payload.items() if name not in _PAYLOAD_KEYS}
        done = _queue_ids(payload.get('queueDone') or [])
        conn.execute('UPDATE sessions SET has_file = 1, note = ?, name = ?, pid = ?, proc_start = ?, cwd = ?, '
                     'updated_at = ?, ask_last = ?, queue_done = ?, extra = ? WHERE id = ?',
                     (payload.get('note'), payload.get('name'), payload.get('pid'), payload.get('procStart'),
                      payload.get('cwd') or '', payload.get('updatedAt') or '', payload.get('askLast') or 0,
                      json.dumps(done), json.dumps(extra) if extra else None, key))
        _write_former(conn, key, conversation_id, payload.get('formerIds') or [], stamp)
        _opened().mark_running(conn, key)  # j404: an opened row's register; parent and opened_* never touched
        status = payload.get('status')
        conn.execute('DELETE FROM statuses WHERE session = ?', (key,))
        if isinstance(status, Mapping):
            conn.execute('INSERT INTO statuses (session, doing, next, stuck, stuck_on, stuck_job, at) '
                         'VALUES (?, ?, ?, ?, ?, ?, ?)',
                         (key, status.get('doing') or '', '[]',  # next lives in jobs.next_rank since stage 4; read nowhere
                          status.get('stuck') or '', status.get('stuckOn'), status.get('stuckJob'),
                          status.get('at') or ''))
        waiting = payload.get('waiting')
        conn.execute('DELETE FROM waits WHERE session = ?', (key,))
        if isinstance(waiting, Mapping) and isinstance(waiting.get('onId'), str):
            conn.execute('INSERT INTO waits (session, on_session, on_id, on_name, job, then_text, since) '
                         'VALUES (?, ?, ?, ?, ?, ?, ?)',
                         (key, party(conn, waiting['onId'], waiting.get('on')), waiting['onId'],
                          waiting.get('on') or '', waiting.get('job') or '', waiting.get('then') or '',
                          waiting.get('since') or ''))
        conn.execute('DELETE FROM starts WHERE session = ?', (key,))
        for position, start in enumerate(payload.get('starts') or []):
            conn.execute('INSERT INTO starts (session, position, day, task, at, started_by, grant_stamp) '
                         'VALUES (?, ?, ?, ?, ?, ?, ?)',
                         (key, position, start.get('day') or '', start.get('task') or '', start.get('at') or '',
                          start.get('by') or '', start.get('grant')))
        conn.execute('DELETE FROM asks WHERE session = ?', (key,))
        seen: set[int] = set()
        for ask in payload.get('asks') or []:
            if ask['id'] in seen:
                continue  # a hand-edited record: the first ask under an id stands (final review M3)
            seen.add(ask['id'])
            conn.execute('INSERT INTO asks (session, id, run, why, at, job, turn, detail, at_pc, blocks, later) '
                         'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                         (key, ask['id'], ask.get('run') or '', ask.get('why') or '', ask.get('at') or '',
                          ask.get('job'), TURN_DIALOG if ask.get('dialog') else 1 if ask.get('turn') else 0, ask.get('detail') or '',
                          1 if ask.get('atPc') else 0, ask.get('blocks'), 1 if ask.get('later') else 0))
        kept = ', '.join('?' * len(seen))  # an answer outlives the session's rewrites, not its ask
        conn.execute(f'DELETE FROM ask_answers WHERE session = ? AND id NOT IN ({kept})', (key, *seen))
        _write_backlog(conn, key, payload.get('backlog') or [], stamp)
        if done:
            marks = ', '.join('?' * len(done))
            for found in conn.execute(f"SELECT id FROM jobs WHERE (origin = 'queued' OR (origin = 'external' AND "
                                      f'cleared_at IS NOT NULL AND owner = ?)) AND closed_at IS NULL AND id IN ({marks})',
                                      (key, *done)).fetchall():  # j58 Q2, R26: only its owner closes outside work
                close_job(conn, found['id'], 'done', stamp, 'command')


def _grouped(rows: Iterable[sqlite3.Row], column: str) -> dict[int, list[sqlite3.Row]]:
    found: dict[int, list[sqlite3.Row]] = {}
    for row in rows:
        found.setdefault(row[column], []).append(row)
    return found


def _status_payload(row: sqlite3.Row | None, titles: list[str], listed_at: str) -> dict | None:
    """A status line as payloads carry it, its next tasks from the list (stage 4); a session with a list and no
    status row (an adopter after _merge) gets one built from it (R59)."""
    if row is None:
        return {'doing': '', 'next': titles, 'stuck': '', 'at': listed_at} if titles else None
    return {'doing': row['doing'], 'next': titles, 'stuck': row['stuck'],
            **({'stuckOn': row['stuck_on']} if row['stuck_on'] is not None else {}),
            **({'stuckJob': row['stuck_job']} if row['stuck_job'] is not None else {}), 'at': row['at']}


def _answer_of(row: sqlite3.Row | None) -> dict:
    """The answer fields of an ask's payload: none while unanswered."""
    return {} if row is None else {'answer': row['text'], 'answeredAt': row['at']}


def read_sessions(conn: Connection) -> list[dict]:
    """Every session with a record of its own, as the payload it last wrote, oldest row first."""
    with classified(conn.path):
        rows = conn.execute('SELECT * FROM sessions WHERE has_file = 1 ORDER BY id').fetchall()
        former = _grouped(conn.execute('SELECT * FROM former_ids ORDER BY session, position'), 'session')
        statuses = {row['session']: row for row in conn.execute('SELECT * FROM statuses')}
        waits = {row['session']: row for row in conn.execute('SELECT * FROM waits')}
        starts = _grouped(conn.execute('SELECT * FROM starts ORDER BY session, position'), 'session')
        asks = _grouped(conn.execute('SELECT * FROM asks ORDER BY session, id'), 'session')
        answers = {(row['session'], row['id']): row for row in conn.execute('SELECT * FROM ask_answers')}
        backlog = _grouped(conn.execute("SELECT * FROM jobs WHERE origin = 'handover' AND closed_at IS NULL "
                                        'ORDER BY owner, backlog_order, id'), 'owner')
        listed = _grouped(conn.execute('SELECT id, owner, title, origin FROM jobs WHERE next_rank IS NOT NULL '
                                       f'AND {_VISIBLE_JOB} ORDER BY owner, next_rank, id'), 'owner')
        currents = {row['owner']: row['id'] for row in conn.execute('SELECT id, owner FROM jobs WHERE current = 1')}
        listed_at = {row['owner']: row['at'] for row in conn.execute(
            'SELECT jobs.owner, MAX(job_history.at) AS at FROM job_history JOIN jobs ON jobs.id = job_history.job '
            'WHERE jobs.next_rank IS NOT NULL GROUP BY jobs.owner')}
    payloads = []
    for row in rows:
        key, status, wait = row['id'], statuses.get(row['id']), waits.get(row['id'])
        mine = listed.get(key, [])
        titles = [job['title'] or f"j{job['id']}" for job in mine]  # a handover may have no title: never empty
        payloads.append({
            'sessionId': row['conversation_id'], 'note': row['note'], 'name': row['name'], 'pid': row['pid'],
            'procStart': row['proc_start'], 'cwd': row['cwd'], 'updatedAt': row['updated_at'],
            'backlog': [{'id': job['id'], 'from': job['origin_name'], 'fromId': job['origin_id'], 'job': job['title'],
                         'text': job['text'], 'received': job['created_at']} for job in backlog.get(key, [])],
            'waiting': None if wait is None else {'on': wait['on_name'], 'onId': wait['on_id'], 'job': wait['job'],
                                                  'then': wait['then_text'], 'since': wait['since']},
            'status': _status_payload(status, titles, listed_at.get(key, '')),
            **({'nextJobs': [job['id'] for job in mine]} if mine else {}),
            **({'currentJob': currents[key]} if key in currents else {}),
            'starts': [{'day': start['day'], 'task': start['task'], 'at': start['at'], 'by': start['started_by'],
                        **({'grant': start['grant_stamp']} if start['grant_stamp'] is not None else {})}
                       for start in starts.get(key, [])],
            'formerIds': [item['conversation_id'] for item in former.get(key, [])],
            'queueDone': json.loads(row['queue_done']),
            'asks': [{'id': ask['id'], 'run': ask['run'], 'why': ask['why'], 'at': ask['at'],
                      **({'job': ask['job']} if ask['job'] is not None else {}),
                      **({'turn': True} if ask['turn'] else {}),
                      **({'dialog': True} if ask['turn'] == TURN_DIALOG else {}),
                      **({'detail': ask['detail']} if ask['detail'] else {}),
                      **({'atPc': True} if ask['at_pc'] else {}),
                      **({'blocks': ask['blocks']} if ask['blocks'] is not None else {}),
                      **({'later': True} if ask['later'] else {}),
                      **_answer_of(answers.get((key, ask['id'])))}
                     for ask in asks.get(key, [])],
            'askLast': row['ask_last'],
            **(json.loads(row['extra']) if row['extra'] else {}),
        })
    return payloads


def drop_asks(conn: Connection, conversation_id: str, ids: Iterable[int], unlog: bool = False) -> None:
    """Asks taken out of another session's record (j443): the user did that command, or a session's ask holds it.
    `unlog`: their ask_log rows go too (j171 M2: a copy a session's own ask took over is one question, counted once)."""
    key = _key_of(conn, conversation_id)
    if key is not None:
        pairs = [(key, number) for number in ids]
        conn.executemany('DELETE FROM asks WHERE session = ? AND id = ?', pairs)
        if unlog:
            conn.executemany('DELETE FROM ask_log WHERE session = ? AND id = ?', pairs)


def last_ask_id(conn: Connection) -> int:
    """The highest ask id the project holds or held (d111): every session's ask_last (dropped asks) and every ask
    row (an old duplicate pair too). Ids count across the project, so a bare a<N> names one ask; read it on the
    write transaction that stores the new ask, so a second writer waits and never takes the same id."""
    with classified(conn.path):
        row = conn.execute('SELECT MAX(COALESCE((SELECT MAX(ask_last) FROM sessions), 0), '
                           'COALESCE((SELECT MAX(id) FROM asks), 0))').fetchone()
    return row[0]


def add_ask(conn: Connection, conversation_id: str, ask: Mapping) -> int:
    """An ask put on another session's record (j533): the coordinator's question that is that session's. Its id:
    one past the project's last (d111), taken in this write; returned."""
    with classified(conn.path):
        key = _key_of(conn, conversation_id)
        if key is None:
            raise StoreError(conn.path, f'No session record for {conversation_id}: nothing to put the ask on.')
        number = last_ask_id(conn) + 1
        conn.execute('INSERT INTO asks (session, id, run, why, at, job, turn, detail, at_pc, later) '
                     'VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)',
                     (key, number, ask.get('run') or '', ask['why'], ask['at'], ask.get('job'),
                      ask.get('detail', ''), 1 if ask.get('atPc', False) else 0, 1 if ask.get('later') else 0))
        conn.execute('UPDATE sessions SET ask_last = MAX(ask_last, ?) WHERE id = ?', (number, key))
    return number


def set_at_pc(conn: Connection, conversation_id: str, ask_id: int) -> bool:
    """An ask marked as waiting for the user at the PC (j631); False when the session has no such ask."""
    with classified(conn.path):
        key = _key_of(conn, conversation_id)
        if key is None:
            return False
        return conn.execute('UPDATE asks SET at_pc = 1 WHERE session = ? AND id = ?', (key, ask_id)).rowcount > 0


def put_answer(conn: Connection, conversation_id: str, ask_id: int, text: str, at: str, by: str) -> None:
    """The user's words for an ask, relayed by the coordinator `by` (insert or replace). Kept in `ask_answers`: the
    session's own writes drop an answer only when its ask has gone."""
    with classified(conn.path):
        key = _key_of(conn, conversation_id)
        if key is None:
            raise StoreError(conn.path, f'No session record for {conversation_id}: nothing to put the answer on.')
        conn.execute('INSERT OR REPLACE INTO ask_answers (session, id, text, at, by) VALUES (?, ?, ?, ?, ?)',
                     (key, ask_id, text, at, by))


def drop_answer(conn: Connection, conversation_id: str, ask_id: int) -> None:
    """An ask's answer taken away (the session read it, or the ask was done)."""
    with classified(conn.path):
        key = _key_of(conn, conversation_id)
        if key is not None:
            conn.execute('DELETE FROM ask_answers WHERE session = ? AND id = ?', (key, ask_id))


def unstick_answered(conn: Connection, conversation_id: str, question: str) -> None:
    """Another session's stuck line cleared when it is this question, on the user (j533): answered, it waits on no
    one, as its own `ask --done` clears it."""
    with classified(conn.path):
        key = _key_of(conn, conversation_id)
        conn.execute("UPDATE statuses SET stuck = '', stuck_on = NULL WHERE session = ? AND stuck_on = 'user' "
                     'AND stuck = ?', (key, question))


def forget_session(conn: Connection, conversation_id: str, stamp: str) -> list[str]:
    """`forget`: the session's open jobs closed dropped, its own rows deleted; its row stays with no record of its
    own, so the jobs naming it keep a valid owner (ruling R5). A merge target's retired names are freed (its
    `merges` rows stay); returns them. A merged source's id is never followed: no-op."""
    with classified(conn.path):
        key = _key_of(conn, conversation_id, follow_merged=False)
        if key is None:
            return []
        freed = [row['name'] for row in conn.execute('SELECT name FROM merged_sessions WHERE target = ? '
                                                      'ORDER BY rowid', (key,))]
        conn.execute('DELETE FROM merged_sessions WHERE target = ?', (key,))
        for found in conn.execute('SELECT id FROM jobs WHERE owner = ? AND closed_at IS NULL', (key,)).fetchall():
            close_job(conn, found['id'], 'dropped', stamp, 'command')
        for table in ('statuses', 'waits', 'starts', 'asks', 'ask_answers', 'former_ids', 'usage', 'agents'):
            conn.execute(f'DELETE FROM {table} WHERE session = ?', (key,))
        conn.execute('UPDATE projects SET lead = NULL WHERE lead = ?', (key,))  # D10: a forgotten lead leads nothing
        conn.execute("UPDATE sessions SET has_file = 0, note = NULL, pid = NULL, proc_start = NULL, "
                     "queue_done = '[]', extra = NULL WHERE id = ?", (key,))
        _opened().clear_opened(conn, key)  # j404: no parent, no state: nests nothing, holds no name
    return freed


def write_usage(conn: Connection, conversation_id: str, reading: Mapping) -> None:
    """A session's newest rate-limit reading, in the open write transaction (`usage`, J6): `at`, and each window as
    {percentUsed, resetsAt} or None. A session with no row yet gets a party row."""
    def window(name: str) -> tuple[float | None, str | None]:
        value = reading.get(name)
        return (value['percentUsed'], value.get('resetsAt')) if isinstance(value, Mapping) else (None, None)

    with classified(conn.path):
        key = party(conn, conversation_id, None)
        conn.execute('INSERT OR REPLACE INTO usage (session, at, five_hour, five_hour_resets, seven_day, '
                     'seven_day_resets) VALUES (?, ?, ?, ?, ?, ?)',
                     (key, reading['at'], *window('fiveHour'), *window('sevenDay')))


def usage_seven_day_resets(conn: Connection, conversation_id: str) -> str | None:
    """When the seven-day window this session last reported resets: read before `write_usage` overwrites it."""
    with classified(conn.path):
        key = _key_of(conn, conversation_id)
        row = None if key is None else conn.execute('SELECT seven_day_resets FROM usage WHERE session = ?',
                                                    (key,)).fetchone()
    return None if row is None else row['seven_day_resets']


def newest_usage(conn: Connection) -> dict | None:
    """The newest reading any session saved, as the coordinator mod reads it: {at, fiveHour, sevenDay}; None
    before any."""
    with classified(conn.path):
        row = conn.execute('SELECT * FROM usage ORDER BY at DESC LIMIT 1').fetchone()
    if row is None:
        return None

    def window(percent: float | None, resets: str | None) -> dict | None:
        return None if percent is None else {'percentUsed': percent, 'resetsAt': resets}

    return {'at': row['at'], 'fiveHour': window(row['five_hour'], row['five_hour_resets']),
            'sevenDay': window(row['seven_day'], row['seven_day_resets'])}


def usage_readings(conn: Connection) -> list[sqlite3.Row]:
    """Every session's newest reading, with its conversation id (j279: each session's own limit)."""
    with classified(conn.path):
        return conn.execute('SELECT usage.*, sessions.conversation_id FROM usage '
                            'JOIN sessions ON sessions.id = usage.session').fetchall()


def write_agents(conn: Connection, conversation_id: str, running: int, at: str) -> None:
    """A session's running agents as its mod counted them at `at`, in the open write transaction (`agents`)."""
    with classified(conn.path):
        key = party(conn, conversation_id, None)
        conn.execute('INSERT OR REPLACE INTO agents (session, running, at) VALUES (?, ?, ?)', (key, running, at))


def agents_counts(conn: Connection) -> dict[str, tuple[int, str]]:
    """Each session's last count: (running, when it was counted), by conversation id."""
    with classified(conn.path):
        rows = conn.execute('SELECT agents.running, agents.at, sessions.conversation_id FROM agents '
                            'JOIN sessions ON sessions.id = agents.session').fetchall()
    return {row['conversation_id']: (row['running'], row['at']) for row in rows}


# -- the roadmap's reads (review C-F18: its SQL lives with the schema) ----------------------------------------------

def statuses_with_conversation(conn: Connection) -> list[sqlite3.Row]:
    """Every status row with its session's conversation id, oldest first."""
    with classified(conn.path):
        return conn.execute('SELECT statuses.*, sessions.conversation_id FROM statuses '
                            'JOIN sessions ON sessions.id = statuses.session ORDER BY statuses.at').fetchall()


def next_job_titles(conn: Connection) -> list[sqlite3.Row]:
    """Open jobs with a next rank: title and owner's conversation id, by rank then id."""
    with classified(conn.path):
        return conn.execute('SELECT jobs.title, jobs.origin, sessions.conversation_id FROM jobs '
                            'JOIN sessions ON sessions.id = jobs.owner '
                            f'WHERE jobs.closed_at IS NULL AND jobs.next_rank IS NOT NULL AND {_VISIBLE_JOB} '
                            'ORDER BY jobs.next_rank, jobs.id').fetchall()


def unanswered_ask_sessions(conn: Connection) -> list[str]:
    """The conversation id of each ask with no relayed answer, once per ask."""
    with classified(conn.path):
        rows = conn.execute('SELECT sessions.conversation_id FROM asks JOIN sessions ON sessions.id = asks.session '
                            'LEFT JOIN ask_answers ON ask_answers.session = asks.session AND ask_answers.id = asks.id '
                            'WHERE ask_answers.id IS NULL').fetchall()
    return [row['conversation_id'] for row in rows]


def waits_count(conn: Connection) -> int:
    with classified(conn.path):
        return conn.execute('SELECT COUNT(*) FROM waits').fetchone()[0]


def jobs_not_dropped(conn: Connection) -> list[sqlite3.Row]:
    """Every job, open or closed, but those dropped or merged."""
    with classified(conn.path):
        return conn.execute("SELECT * FROM jobs WHERE (closed_how IS NULL OR closed_how NOT IN ('dropped', "
                            f"'merged')) AND {_VISIBLE_JOB}").fetchall()


# -- jobs: stages, the current job, history (spec stage 2)--------------------------------------------------------

_JOB_SELECT = 'SELECT jobs.*, sessions.conversation_id AS owner_id FROM jobs JOIN sessions ON sessions.id = jobs.owner'
# j58: outside work stays out of every session and board listing until the coordinator clears it; the coordinator's
# own reads of uncleared rows use their own query
_VISIBLE_JOB = "(jobs.origin != 'external' OR jobs.cleared_at IS NOT NULL)"
_SETTABLE = frozenset({'title', 'plan_file', 'plan_task', 'plan_done', 'plan_total'})


def rank(stage: str) -> int:
    return STAGES.index(stage)


def key_of(conn: Connection, conversation_id: str) -> int | None:
    """The row a conversation writes: the session now under that id, else the one that had it before a /clear."""
    with classified(conn.path):
        return _key_of(conn, conversation_id)


def _history(conn: Connection, job: int, stage: str, stamp: str, by: str, note: str = '') -> None:
    conn.execute('INSERT INTO job_history (job, stage, at, by, note) VALUES (?, ?, ?, ?, ?)',
                 (job, stage, stamp, by, note))


def _set_current_aside(conn: Connection, owner: int, stamp: str) -> None:
    conn.execute('UPDATE jobs SET current = 0, set_aside = ? WHERE owner = ? AND current = 1', (stamp, owner))


def _make_current_row(conn: Connection, number: int) -> None:
    """A job becomes its owner's current job and leaves its next list, in one UPDATE (R44's CHECK)."""
    conn.execute('UPDATE jobs SET current = 1, set_aside = NULL, next_rank = NULL WHERE id = ?', (number,))


def _promote(conn: Connection, owner: int) -> None:
    """The owner's newest set-aside open job becomes current (J12); none: no current job."""
    found = conn.execute('SELECT id FROM jobs WHERE owner = ? AND closed_at IS NULL AND set_aside IS NOT NULL '
                         'ORDER BY set_aside DESC, id DESC LIMIT 1', (owner,)).fetchone()
    if found is not None:
        _make_current_row(conn, found['id'])


def job(conn: Connection, number: int) -> sqlite3.Row | None:
    """One job by id; an uncleared outside job reads as missing (j58 R19): its target never sees it by handle."""
    with classified(conn.path):
        return conn.execute(f'{_JOB_SELECT} WHERE jobs.id = ? AND {_VISIBLE_JOB}', (number,)).fetchone()


def current_job(conn: Connection, owner: int) -> sqlite3.Row | None:
    with classified(conn.path):
        return conn.execute(f'{_JOB_SELECT} WHERE jobs.owner = ? AND jobs.current = 1 AND {_VISIBLE_JOB}',
                            (owner,)).fetchone()


def open_jobs(conn: Connection, owner: int) -> list[sqlite3.Row]:
    """The owner's open jobs: current first, then set aside (newest first), then the rest by id."""
    return _open_jobs(conn, owner, visible_only=True)


def _open_jobs(conn: Connection, owner: int, visible_only: bool) -> list[sqlite3.Row]:
    """`visible_only` False: the 3 -> 4 upgrade, on jobs with no cleared_at column (no outside row yet)."""
    visible = f' AND {_VISIBLE_JOB}' if visible_only else ''
    with classified(conn.path):
        return conn.execute(f'{_JOB_SELECT} WHERE jobs.owner = ? AND jobs.closed_at IS NULL{visible} '
                            'ORDER BY jobs.current '
                            'DESC, jobs.set_aside IS NULL, jobs.set_aside DESC, jobs.id', (owner,)).fetchall()


def new_job(conn: Connection, owner: int, title: str, stage: str, stamp: str, by: str, current: bool,
            origin: str = 'request', text: str = '') -> int:
    """A new job at `stage`; `current`: it becomes the owner's current job, the one before set aside."""
    with classified(conn.path):
        if current:
            _set_current_aside(conn, owner, stamp)
        number = conn.execute('INSERT INTO jobs (owner, title, text, origin, created_at, stage, stage_at, current) '
                              'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                              (owner, title, text, origin, stamp, stage, stamp, int(current))).lastrowid
        _history(conn, number, stage, stamp, by, 'new')
    return number


def add_job_fact(conn: Connection, job: int, kind: str, value: str, stamp: str) -> None:
    """One sighting of a fact (FACT_KINDS) for the job, in the open write transaction."""
    with classified(conn.path):
        conn.execute('INSERT INTO job_facts (job, kind, value, at) VALUES (?, ?, ?, ?)', (job, kind, value, stamp))


def job_facts(conn: Connection, jobs: Iterable[int] | None = None) -> dict[int, dict]:
    """Each job's facts (`jobs`: those only) as the board shows them: `committed` {count, last}, `pushed` {ref} (the
    last), `tested` {result, counts} (the last run's); a kind never seen is absent. A job with none is absent."""
    found: dict[int, dict] = {}
    wanted = None if jobs is None else sorted(set(jobs))
    if wanted == []:
        return found
    where = '' if wanted is None else f" WHERE job IN ({', '.join('?' * len(wanted))})"
    with classified(conn.path):
        rows = conn.execute(f'SELECT job, kind, value FROM job_facts{where} ORDER BY rowid', wanted or ()).fetchall()
    for row in rows:
        facts = found.setdefault(row['job'], {})
        if row['kind'] == 'committed':
            facts['committed'] = {'count': facts.get('committed', {}).get('count', 0) + 1, 'last': row['value']}
        elif row['kind'] == 'pushed':
            facts['pushed'] = {'ref': row['value']}
        elif row['kind'] == 'tested':
            result, _, counts = row['value'].partition(': ')
            facts['tested'] = {'result': result, 'counts': counts}
    return found


def make_current(conn: Connection, number: int, stamp: str) -> None:
    """The job becomes its owner's current job; the one before is set aside."""
    with classified(conn.path):
        found = conn.execute('SELECT owner, current FROM jobs WHERE id = ?', (number,)).fetchone()
        if found is None or found['current']:
            return
        _set_current_aside(conn, found['owner'], stamp)
        _make_current_row(conn, number)


def set_stage(conn: Connection, number: int, stage: str, stamp: str, by: str, note: str = '') -> bool:
    """The job at `stage` (any direction: the rules choose), with a history row; False when it was there already."""
    with classified(conn.path):
        found = conn.execute('SELECT stage FROM jobs WHERE id = ?', (number,)).fetchone()
        if found is None or found['stage'] == stage:
            return False
        conn.execute('UPDATE jobs SET stage = ?, stage_at = ? WHERE id = ?', (stage, stamp, number))
        _history(conn, number, stage, stamp, by, note)
    return True


MODEL_FAMILIES = ('haiku', 'sonnet', 'opus', 'fable')  # weakest first
EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')  # weakest first


def _agent_level(seen: str) -> tuple[str, str | None] | None:
    """`<model> [effort]`: an alias or a full id, by family word. No known family: None; unknown effort: not known."""
    words = seen.lower().split()
    family = next((name for name in MODEL_FAMILIES if words and name in words[0]), None)
    if family is None:
        return None
    return family, words[1] if len(words) > 1 and words[1] in EFFORTS else None


def _level_order(model: str, effort: str | None) -> tuple[int, int]:
    return MODEL_FAMILIES.index(model), EFFORTS.index(effort) if effort in EFFORTS else -1


def keep_agent_level(conn: Connection, number: int, seen: str) -> None:
    """The job keeps the strongest agent seen: model first, then effort, as one pair. No history row."""
    level = _agent_level(seen)
    if level is None:
        return
    with classified(conn.path):
        found = conn.execute('SELECT model, effort FROM jobs WHERE id = ?', (number,)).fetchone()
        kept = found['model'] if found is not None else None
        if found is None or (kept in MODEL_FAMILIES and _level_order(kept, found['effort']) >= _level_order(*level)):
            return
        conn.execute('UPDATE jobs SET model = ?, effort = ? WHERE id = ?', (*level, number))


def set_fields(conn: Connection, number: int, **fields: object) -> None:
    """The title and plan fields given replace theirs; the rest are kept."""
    if not fields:
        return
    unknown = set(fields) - _SETTABLE
    if unknown:
        raise ValueError(f'not a settable job field: {", ".join(sorted(unknown))}')
    with classified(conn.path):
        assignments = ', '.join(f'{name} = ?' for name in fields)
        conn.execute(f'UPDATE jobs SET {assignments} WHERE id = ?', (*fields.values(), number))


def close_job(conn: Connection, number: int, how: str, stamp: str, by: str, note: str = '') -> None:
    """Closed `how` (done | dropped | merged): done sets stage done, the others keep theirs (J36); a current job's
    place goes to its owner's newest set-aside job (J12)."""
    with classified(conn.path):
        found = conn.execute('SELECT owner, stage, current, closed_at FROM jobs WHERE id = ?', (number,)).fetchone()
        if found is None or found['closed_at'] is not None:
            return
        stage = 'done' if how == 'done' else found['stage']
        conn.execute('UPDATE jobs SET closed_at = ?, closed_how = ?, stage = ?, stage_at = ?, current = 0, '
                     'set_aside = NULL, backlog_order = NULL, next_rank = NULL WHERE id = ?', (stamp, how, stage, stamp, number))
        _history(conn, number, stage, stamp, by, note or how)
        if found['current']:
            _promote(conn, found['owner'])


def reopen_job(conn: Connection, number: int, stamp: str, by: str) -> str:
    """A closed job open again (CIDE #19), at its last stage before it closed, and its owner's current job; that
    stage."""
    with classified(conn.path):
        found = conn.execute('SELECT origin, cleared_at, closed_how FROM jobs WHERE id = ?', (number,)).fetchone()
        if found is not None and found['origin'] == 'external' and found['cleared_at'] is None:
            raise ValueError(f'j{number} is outside work the coordinator has not cleared: never reopened')  # j58 R5
        if found is not None and found['origin'] == 'external' and found['closed_how'] == 'dropped':
            raise ValueError(f'j{number} is outside work that was dropped: never reopened')  # j58 R27
        rows = conn.execute('SELECT stage FROM job_history WHERE job = ? ORDER BY rowid', (number,)).fetchall()
        stage = next((row['stage'] for row in reversed(rows) if row['stage'] != 'done'), 'intake')
        conn.execute('UPDATE jobs SET closed_at = NULL, closed_how = NULL, stage = ?, stage_at = ? WHERE id = ?',
                     (stage, stamp, number))
        _history(conn, number, stage, stamp, by, 'reopened')
    make_current(conn, number, stamp)
    return stage


def _after_targets(conn: Connection) -> set[int]:
    """Jobs an open job comes after: an automatic drop keeps them open (P4); only a command closes one. None before
    the table exists: an upgrade from 3 lists next lines (step 3) before step 4 makes it."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'job_after'").fetchone() is None:
        return set()
    return {row['after'] for row in conn.execute(
        'SELECT job_after.after FROM job_after JOIN jobs ON jobs.id = job_after.job WHERE jobs.closed_at IS NULL')}


def set_next_list(conn: Connection, owner: int, entries: Iterable[tuple[int | None, str]], stamp: str, by: str,
                  created: str | None = None, held: Collection[int] = ()
                  ) -> tuple[list[int], list[int], list[int], list[int]]:
    """The owner's next list (stage 4) as `entries` in order: (job id, title); id None = a new job of origin
    `next` at intake. A job listed before and not now leaves the list; one of origin `next` never started (not
    current, never set aside) closes dropped. `created`: new jobs' created and stage time (an import: its status
    line's), else `stamp`. Returns the listed, new, dropped and kept ids (kept: off the list, open, as another open
    job comes after it (P4) or it is in `held`, cleared by the coordinator: CIDE #10). A job kept so is looked at
    again each write, and drops at the first after its hold ends."""
    made = created or stamp
    with classified(conn.path):
        before = [row['id'] for row in conn.execute(
            "SELECT id FROM jobs WHERE owner = ? AND (next_rank IS NOT NULL OR (origin = 'next' AND current = 0 AND "
            'set_aside IS NULL AND closed_at IS NULL)) ORDER BY id', (owner,)).fetchall()]
        conn.execute('UPDATE jobs SET next_rank = NULL WHERE owner = ? AND next_rank IS NOT NULL', (owner,))
        listed: list[int] = []
        new: list[int] = []
        for place, (number, title) in enumerate(entries):
            if number is None:
                number = conn.execute("INSERT INTO jobs (owner, title, text, origin, created_at, stage, stage_at, "
                                      "next_rank) VALUES (?, ?, '', 'next', ?, 'intake', ?, ?)",
                                      (owner, title, made, made, place)).lastrowid
                _history(conn, number, 'intake', made, by, 'new')
                new.append(number)
            else:
                found = conn.execute('SELECT current, closed_at FROM jobs WHERE id = ?', (number,)).fetchone()
                if found is None or found['current'] or found['closed_at'] is not None:
                    continue  # R44: never listed; resolve leaves it off, this guards a caller that did not
                conn.execute('UPDATE jobs SET next_rank = ? WHERE id = ?', (place, number))
            listed.append(number)
        dropped: list[int] = []
        kept: list[int] = []
        targets = _after_targets(conn)
        for number in before:
            if number in listed:
                continue
            found = conn.execute('SELECT origin, current, set_aside, closed_at FROM jobs WHERE id = ?',
                                 (number,)).fetchone()
            if (found['origin'] == 'next' and not found['current'] and found['set_aside'] is None
                    and found['closed_at'] is None):
                if number in targets or number in held:
                    kept.append(number)
                    continue
                close_job(conn, number, 'dropped', stamp, by, 'off the next list')
                dropped.append(number)
    return listed, new, dropped, kept


def import_next(conn: Connection, owner: int, lines: Iterable[str], at: str, stamp: str,
                visible_only: bool = True) -> list[str]:
    """A status line's next lines onto the owner's list as an upgrade or a JSON import takes them (R50, R52):
    rules 1-2 and new, never refused; returns what was left out, said. `visible_only` False: the 3 -> 4
    upgrade (_list_status_lines), whose jobs have no cleared_at yet."""
    jobs = _open_jobs(conn, owner, visible_only)
    listing = next_lines.resolve(list(lines), jobs, strict=False)
    set_next_list(conn, owner, zip(listing.ids, listing.titles), stamp, 'import', created=at or stamp)
    return list(listing.skipped) + [f'j{number} is current: left off' for number in listing.left_off]


def history(conn: Connection, number: int) -> list[sqlite3.Row]:
    with classified(conn.path):
        return conn.execute('SELECT * FROM job_history WHERE job = ? ORDER BY rowid', (number,)).fetchall()


# -- projects (schemas 5-6): rows, history, links, holds, docs -----------------------------------------------------------

_PROJECT_SELECT = ('SELECT projects.*, sessions.conversation_id AS lead_id FROM projects '
                   'LEFT JOIN sessions ON sessions.id = projects.lead')
_PROJECT_FIELDS = frozenset({'name', 'lead', 'start', 'due', 'due_why', 'closed_at', 'closed_how', 'docs',
                             'rank'})


def _project_history(conn: Connection, number: int, stamp: str, by: str, change: str) -> None:
    conn.execute('INSERT INTO project_history (project, at, by, change) VALUES (?, ?, ?, ?)',
                 (number, stamp, by, change))


def new_project(conn: Connection, name: str, lead: int | None, start: str, due: str | None, due_why: str,
                stamp: str, by: str, docs: str | None = None) -> int:
    with classified(conn.path):
        number = conn.execute('INSERT INTO projects (name, lead, start, due, due_why, created_at, docs) '
                              'VALUES (?, ?, ?, ?, ?, ?, ?)', (name, lead, start, due, due_why, stamp, docs)).lastrowid
        assert number is not None  # an INSERT always gives a row id
        _project_history(conn, number, stamp, by, 'new')
    return number


def project(conn: Connection, number: int) -> sqlite3.Row | None:
    """The row, with `lead_id` the lead's conversation id (None: no lead)."""
    with classified(conn.path):
        return conn.execute(f'{_PROJECT_SELECT} WHERE projects.id = ?', (number,)).fetchone()


def projects(conn: Connection, closed: bool, today: str) -> list[sqlite3.Row]:
    """Open projects, by id; `closed`: every one. Always also any closed at or after `today` (a stamp) and any closed
    one an open job still links (P5)."""
    where = ('1' if closed else 'projects.closed_at IS NULL OR projects.closed_at >= ? OR EXISTS (SELECT 1 FROM jobs '
             'WHERE jobs.project = projects.id AND jobs.closed_at IS NULL)')
    with classified(conn.path):
        return conn.execute(f'{_PROJECT_SELECT} WHERE {where} ORDER BY projects.id',
                            () if closed else (today,)).fetchall()


def change_project(conn: Connection, number: int, stamp: str, by: str, change: str, **fields: object) -> None:
    """The fields given replace theirs; one history row says `change`."""
    unknown = set(fields) - _PROJECT_FIELDS
    if unknown:
        raise ValueError(f'not a project field: {", ".join(sorted(unknown))}')
    with classified(conn.path):
        if fields:
            assignments = ', '.join(f'{name} = ?' for name in fields)
            conn.execute(f'UPDATE projects SET {assignments} WHERE id = ?', (*fields.values(), number))
        _project_history(conn, number, stamp, by, change)


def project_history(conn: Connection, number: int, limit: int | None = None) -> list[sqlite3.Row]:
    """Oldest first; `limit`: the newest that many, still oldest first."""
    with classified(conn.path):
        rows = conn.execute('SELECT * FROM project_history WHERE project = ? ORDER BY rowid', (number,)).fetchall()
    return rows[-limit:] if limit else rows


def link_job(conn: Connection, number: int, project: int | None, phase: str | None, stamp: str | None = None,
             note: str = '') -> None:
    """The job's project and phase (None: unlinked); sessions.py checks both exist first (foreign keys are off).
    `stamp`: one history row at the job's stage, `note` naming who (`by` is CHECK-limited)."""
    with classified(conn.path):
        conn.execute('UPDATE jobs SET project = ?, phase = ? WHERE id = ?', (project, phase, number))
        if stamp is not None:
            stage = conn.execute('SELECT stage FROM jobs WHERE id = ?', (number,)).fetchone()['stage']
            _history(conn, number, stage, stamp, 'session', note)


def set_after(conn: Connection, number: int, afters: Iterable[int]) -> None:
    """The jobs `number` comes after: the list replaces its rows (D7)."""
    with classified(conn.path):
        conn.execute('DELETE FROM job_after WHERE job = ?', (number,))
        conn.executemany('INSERT INTO job_after (job, after) VALUES (?, ?)', [(number, after) for after in afters])


def after_edges(conn: Connection) -> list[sqlite3.Row]:
    """Every hold, with both jobs' state: a target closed long ago is still named (review I4)."""
    with classified(conn.path):
        return conn.execute(
            'SELECT job_after.job, held.closed_at AS job_closed_at, job_after.after, target.closed_at AS '
            'after_closed_at, owner.conversation_id AS after_owner_id, target.stage AS after_stage, target.title AS '
            'after_title FROM job_after '
            'JOIN jobs AS held ON held.id = job_after.job JOIN jobs AS target ON target.id = job_after.after '
            'JOIN sessions AS owner ON owner.id = target.owner ORDER BY job_after.job, job_after.after').fetchall()


def project_counts(conn: Connection) -> list[sqlite3.Row]:
    """Linked jobs counted by project, phase and how closed (None: open); every linked job, whoever owns it."""
    with classified(conn.path):
        return conn.execute('SELECT project, phase, closed_how, COUNT(*) AS n FROM jobs WHERE project IS NOT NULL '
                            'GROUP BY project, phase, closed_how').fetchall()


def project_jobs(conn: Connection, number: int) -> list[sqlite3.Row]:
    """Every job linked to the project, open or closed, by owner then id."""
    with classified(conn.path):
        return conn.execute(f'{_JOB_SELECT} WHERE jobs.project = ? AND {_VISIBLE_JOB} ORDER BY jobs.owner, '
                            'jobs.id', (number,)).fetchall()


def job_list(conn: Connection, owner: int | None, closed: bool, since: str | None = None,
             limit: int = 50) -> list[sqlite3.Row]:
    """Open jobs (one owner's or all, by owner, current first) or closed ones (newest first, at most `limit`,
    closed at or after `since`)."""
    where, args = ['jobs.closed_at IS NOT NULL' if closed else 'jobs.closed_at IS NULL', _VISIBLE_JOB], []
    if owner is not None:
        where.append('jobs.owner = ?')
        args.append(owner)
    if closed and since:
        where.append('jobs.closed_at >= ?')
        args.append(since)
    order = ('jobs.closed_at DESC, jobs.id DESC LIMIT ?' if closed else
             'jobs.owner, jobs.current DESC, jobs.set_aside IS NULL, jobs.set_aside DESC, jobs.id')
    if closed:
        args.append(limit)
    with classified(conn.path):
        return conn.execute(f'{_JOB_SELECT} WHERE {" AND ".join(where)} ORDER BY {order}', args).fetchall()


def board_jobs(conn: Connection, today: str, limit: int = 50) -> tuple[list[sqlite3.Row], dict[int, list]]:
    """The board's jobs (stage 3): every open job, every job closed at or after `today` (a stamp), and the newest
    `limit` closed (today's among them), by id; with each one's history, oldest row first. One read, so jobs and
    history agree."""
    where = ('(jobs.closed_at IS NULL OR jobs.closed_at >= ? OR jobs.id IN (SELECT id FROM jobs WHERE closed_at IS '
             f'NOT NULL ORDER BY closed_at DESC, id DESC LIMIT ?)) AND {_VISIBLE_JOB}')
    with classified(conn.path):
        rows = conn.execute(f'{_JOB_SELECT} WHERE {where} ORDER BY jobs.id', (today, limit)).fetchall()
        found: dict[int, list] = {}
        for item in conn.execute(f'SELECT job_history.* FROM job_history JOIN jobs ON jobs.id = job_history.job '
                                 f'WHERE {where} ORDER BY job_history.rowid', (today, limit)):
            found.setdefault(item['job'], []).append(item)
    return rows, found


# -- decisions and the digest (j68 T6) -----------------------------------------------------------------------------

def add_decision(conn: Connection, at: str, session: str, text: str, where: str, taste: bool,
                 job: int | None) -> int:
    with classified(conn.path):
        return conn.execute('INSERT INTO decisions (at, session, text, where_, taste, job) VALUES (?, ?, ?, ?, ?, ?)',
                            (at, session, text, where, int(taste), job)).lastrowid or 0


def set_key_flag(conn: Connection, conversation_id: str, on: bool | None) -> None:
    """A session's key flag (j108 D1): True on, False off, None back to the default."""
    key = party(conn, conversation_id, None)
    with classified(conn.path):
        conn.execute('UPDATE sessions SET key_flag = ? WHERE id = ?', (None if on is None else int(on), key))


def key_flags(conn: Connection) -> dict[str, bool]:
    """Conversation id -> its key flag, sessions with one set only."""
    with classified(conn.path):
        rows = conn.execute('SELECT conversation_id, key_flag FROM sessions WHERE key_flag IS NOT NULL '
                            'ORDER BY id').fetchall()
    return {row['conversation_id']: bool(row['key_flag']) for row in rows}


def open_project_leads(conn: Connection) -> dict[str, int]:
    """Lead's conversation id -> its open project (the lowest id when it leads several)."""
    with classified(conn.path):
        rows = conn.execute('SELECT sessions.conversation_id, projects.id FROM projects JOIN sessions ON sessions.id '
                            '= projects.lead WHERE projects.closed_at IS NULL ORDER BY projects.id').fetchall()
    leads: dict[str, int] = {}
    for row in rows:
        leads.setdefault(row[0], row[1])
    return leads


def decisions_since(conn: Connection, since: str) -> list[sqlite3.Row]:
    """Decisions taken at or after `since` (a stamp), newest first."""
    with classified(conn.path):
        return conn.execute('SELECT * FROM decisions WHERE at >= ? ORDER BY at DESC, id DESC', (since,)).fetchall()


def done_jobs_since(conn: Connection, since: str) -> list[sqlite3.Row]:
    """Jobs closed done at or after `since`, by owner, then in the order they closed."""
    with classified(conn.path):
        return conn.execute(f"{_JOB_SELECT} WHERE jobs.closed_how = 'done' AND jobs.closed_at >= ? "
                            f'AND {_VISIBLE_JOB} ORDER BY jobs.owner, jobs.closed_at, jobs.id',
                            (since,)).fetchall()


def asks_logged_since(conn: Connection, since: str) -> list[sqlite3.Row]:
    """j171 D5: every ask the log holds asked at or after `since` (a stamp), oldest first; `session` = the asking
    session's conversation id. Answered, done or dropped since: still there."""
    with classified(conn.path):
        return conn.execute('SELECT sessions.conversation_id AS session, ask_log.id, ask_log.at, ask_log.run, '
                            'ask_log.why FROM ask_log JOIN sessions ON sessions.id = ask_log.session '
                            'WHERE ask_log.at >= ? ORDER BY ask_log.at, ask_log.session, ask_log.id',
                            (since,)).fetchall()


def open_asks(conn: Connection) -> list[sqlite3.Row]:
    """Every session's asks with no answer recorded, oldest first; `owner_id` = the asking session's id."""
    with classified(conn.path):
        return conn.execute('SELECT asks.*, sessions.conversation_id AS owner_id FROM asks '
                            'JOIN sessions ON sessions.id = asks.session WHERE NOT EXISTS (SELECT 1 FROM ask_answers '
                            'WHERE ask_answers.session = asks.session AND ask_answers.id = asks.id) '
                            'ORDER BY asks.at, asks.session, asks.id').fetchall()


# -- the coordinator's record ------------------------------------------------------------------------------------

def write_coordinator(conn: Connection, data: Mapping, stamp: str) -> list[int]:
    """The coordinator's data (sessions.py's dict) in the open write transaction: one JSON value, its `queue` as
    queued jobs keeping their queue ids (ruling R1). An open queued job the queue no longer lists is closed dropped
    at `stamp`; an item some session lists in queueDone is written closed done. A queue key or holder no session
    could have is skipped, as sessions.py's reader skips it. Returns the unlisted queued jobs kept open because an
    open job comes after them (P4): such a job comes back in read_coordinator's queue and _tidied_queue drops it at
    each save, kept again each time: stable, harmless."""
    stored = {name: value for name, value in data.items() if name != 'queue'}
    raw = data.get('queue')
    queue = raw if isinstance(raw, Mapping) else {}
    holder = data.get('holder')
    holder = holder if isinstance(holder, str) and CONVERSATION_ID.fullmatch(holder) else None
    with classified(conn.path):
        conn.execute('INSERT OR REPLACE INTO coordinator (only, data) VALUES (1, ?)', (json.dumps(stored),))
        finished = {number for row in conn.execute('SELECT queue_done FROM sessions')
                    for number in json.loads(row['queue_done'])}
        sender = party(conn, holder, None) if holder else None
        listed: list[int] = []
        for conversation_id, value in queue.items():
            if not CONVERSATION_ID.fullmatch(str(conversation_id)) or not isinstance(value, Mapping):
                continue
            name = value.get('name') or conversation_id[:8]
            owner = party(conn, conversation_id, name)
            for entry in value.get('items') or []:
                if not isinstance(entry, Mapping) or not _queue_ids([entry.get('id')]):
                    continue
                number = entry['id']
                listed.append(number)
                found = conn.execute('SELECT origin, closed_at, owner, current, stage FROM jobs WHERE id = ?',
                                     (number,)).fetchone()
                if found is None:
                    closed = number in finished
                    stage = 'done' if closed else 'intake'
                    conn.execute("INSERT INTO jobs (id, owner, title, text, origin, origin_from, origin_id, "
                                 "owner_name, created_at, closed_at, closed_how, stage, stage_at) "
                                 "VALUES (?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?, ?)",
                                 (number, owner, entry.get('job') or '', entry.get('text') or '', sender, holder, name,
                                  entry.get('queued') or '', stamp if closed else None, 'done' if closed else None,
                                  stage, stamp))
                    _history(conn, number, stage, stamp, 'command', 'new')
                elif found['origin'] == 'external':
                    continue  # j58 R1: outside work is never written back through the queue: owner, title, text kept
                elif found['origin'] != 'queued':
                    raise ValueError(f'queue id {number} is job {number}, which is not queued work (write the '
                                     'coordinator before any backlog in a fixture)')
                elif found['closed_at'] is None:
                    if found['owner'] != owner:  # re-queued to another session: never its current job (one a session)
                        conn.execute('UPDATE jobs SET current = 0, set_aside = NULL, next_rank = NULL WHERE id = ?', (number,))
                        if found['current']:
                            _promote(conn, found['owner'])
                        _history(conn, number, found['stage'], stamp, 'command', f'queued to {name}')
                    conn.execute('UPDATE jobs SET owner = ?, owner_name = ?, title = ?, text = ?, created_at = ? '
                                 'WHERE id = ?', (owner, name, entry.get('job') or '', entry.get('text') or '',
                                                 entry.get('queued') or '', number))
        marks = ', '.join('?' * len(listed))
        keep = f' AND id NOT IN ({marks})' if listed else ''
        return _drop_queued(conn, conn.execute(f"SELECT id FROM jobs WHERE origin = 'queued' AND closed_at IS NULL"
                                               f'{keep}', listed).fetchall(), stamp)


def queue_work(conn: Connection, owner_id: str, owner_name: str, sender: int | None, sender_id: str,
               sender_name: str, title: str, text: str, stamp: str) -> int:
    """Work a session files for another (`queue` from a session that is not the coordinator, spec 2026-10-17 D3), in
    the open write transaction: one queued job under the owner (keyed as the coordinator's queue keys it), its sender
    the filing session (`sender`: its row; its id and name as read back by read_coordinator). The job's id is the
    next the database gives, past every queue id (the coordinator's next passes it: sessions.py's _next_queue_id).
    Never through write_coordinator, which names the coordinator as every new item's sender."""
    with classified(conn.path):
        owner = party(conn, owner_id, owner_name)
        number = conn.execute("INSERT INTO jobs (owner, title, text, origin, origin_from, origin_id, origin_name, "
                              "owner_name, created_at, stage, stage_at) "
                              "VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?, 'intake', ?)",
                              (owner, title, text, sender, sender_id, _sender_name(sender_name, sender_id),
                               owner_name, stamp, stamp)).lastrowid
        assert number is not None  # the INSERT made a row
        _history(conn, number, 'intake', stamp, 'command', 'new')
    return number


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
        _history(conn, number, 'intake', stamp, 'command', 'new')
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
                            "AND jobs.origin = 'external'", (number,)).fetchone()


def uncleared_externals(conn: Connection) -> list[sqlite3.Row]:
    """Open outside jobs the coordinator has not cleared, oldest first, with their owner's conversation id: the
    board's own read for its clearing lines (j58 T5), past _VISIBLE_JOB; the board shows them only to the coordinator
    and the user."""
    with classified(conn.path):
        return conn.execute('SELECT jobs.id, jobs.origin, jobs.origin_name, jobs.title, sessions.conversation_id AS '
                            'owner_id, sessions.name AS session_name FROM jobs JOIN sessions ON sessions.id = jobs.owner '
                            "WHERE jobs.origin = 'external' AND jobs.cleared_at IS NULL AND jobs.closed_at IS NULL "
                            'ORDER BY jobs.id').fetchall()


def clear_external(conn: Connection, number: int, stamp: str) -> bool:
    """The coordinator clears an open uncleared outside job (j58): its target lists it from now on. False: no such row."""
    with classified(conn.path):
        found = conn.execute("SELECT stage FROM jobs WHERE id = ? AND origin = 'external' AND closed_at IS NULL "
                             'AND cleared_at IS NULL', (number,)).fetchone()
        if found is None:
            return False
        conn.execute("UPDATE jobs SET cleared_at = ?, cleared_by = 'coordinator' WHERE id = ?", (stamp, number))
        _history(conn, number, found['stage'], stamp, 'command', 'cleared by the coordinator')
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


def _drop_queued(conn: Connection, rows: Iterable[sqlite3.Row], stamp: str) -> list[int]:
    """Queued jobs the queue no longer holds, closed dropped; one an open job comes after kept open (P4)."""
    targets, kept = _after_targets(conn), []
    for found in rows:
        if found['id'] in targets:
            kept.append(found['id'])
        else:
            close_job(conn, found['id'], 'dropped', stamp, 'command')
    return kept


def read_coordinator(conn: Connection) -> dict | None:
    """The coordinator's data as last written, its `queue` from the open queued jobs (by id, under each owner's
    current conversation id), an item filed by a session carrying its `sender` {id, name}, and the open cleared outside
    jobs carrying `external` (their outside name: j58 R1, the target's backlog reads them here; cleaned to one line as
    at filing: the database is same-user writable); None when no session took the role."""
    with classified(conn.path):
        row = conn.execute('SELECT data FROM coordinator WHERE only = 1').fetchone()
        if row is None:
            return None
        jobs = conn.execute('SELECT jobs.*, sessions.conversation_id FROM jobs JOIN sessions ON sessions.id = '
                            "jobs.owner WHERE (jobs.origin = 'queued' OR (jobs.origin = 'external' AND "
                            'jobs.cleared_at IS NOT NULL)) AND jobs.closed_at IS NULL ORDER BY jobs.id').fetchall()
    data = json.loads(row['data'])
    queue: dict[str, dict] = {}
    for job in jobs:
        held = queue.setdefault(job['conversation_id'], {'name': job['owner_name'], 'items': []})
        held['items'].append({'id': job['id'], 'job': job['title'], 'text': job['text'], 'queued': job['created_at'],
                              **({'external': ' '.join(sanitize(job['origin_name'] or '').split())}
                                 if job['origin'] == 'external' else
                                 {'sender': {'id': job['origin_id'], 'name': job['origin_name']}}
                                 if job['origin_name'] and job['origin_id'] else {})})
    if queue:
        data['queue'] = queue
    return data


def set_triage_stamp(conn: Connection, owner: str, count: int, today: str) -> bool:
    """j161 R7: `triage[owner] = {date: today, count}` in the coordinator's data, in the open write transaction (the
    rest of the record, its holder and grants, untouched); stamps of other days go (they no longer count). False
    when no session holds the role."""
    with classified(conn.path):
        row = conn.execute('SELECT data FROM coordinator WHERE only = 1').fetchone()
        if row is None:
            return False
        data = json.loads(row['data'])
        old = data.get('triage')
        kept = {key: value for key, value in (old.items() if isinstance(old, dict) else ())
                if isinstance(value, dict) and value.get('date') == today}
        data['triage'] = {**kept, owner: {'date': today, 'count': count}}
        conn.execute('UPDATE coordinator SET data = ? WHERE only = 1', (json.dumps(data),))
        return True


def delete_coordinator(conn: Connection, stamp: str) -> list[int]:
    """No session holds the role: its record goes, and its queue with it (open queued jobs closed dropped, but an
    after-target kept open: P4). Returns the kept ids."""
    with classified(conn.path):
        conn.execute('DELETE FROM coordinator')
        return _drop_queued(conn, conn.execute("SELECT id FROM jobs WHERE origin = 'queued' AND closed_at IS NULL")
                            .fetchall(), stamp)
