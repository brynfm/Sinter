"""tokens (j743): the token store, {claude}/sinter/tokens.db, and its incremental update over every transcript on this
machine. Each transcript's contribution is kept apart (rows keyed by its path), so a shrunk or rewound transcript, or
a new definition version, replaces only its own rows; a transcript gone from disk keeps its rows. Reading the lines:
sessions_tokens_read. Then the weekly summary read from the store (the text view and `board --json`'s `tokens`).
Design: docs/2026-10-29-token-view-design.md, Stored, Markers, Display and Running.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import math
import os
import shutil
import sqlite3
import statistics
import subprocess
import sys
import textwrap
import time
import traceback
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from sessions_base import DETACHED_PROCESS, NO_WINDOW, process_creation_time, process_state, _stamp, State, WARM_MINUTES
from sessions_busy import busy_reasons, MACHINE_BUSY
from sessions_state import state_dir
import sessions_tokens_cache
from sqlite_journal import foreign_journal, places_of, refuse_linked
from sessions_tokens_read import (bucket_value, Contribution, JOB_COUNTS, JOB_VERSION, LONG_TEST_SECONDS, read_file,
                                  ReadState, Source, UNEXPLAINED, with_job_state)

DEFINITION_VERSION = 4  # raise when the reader's accounting changes: transcripts still on disk are read again
# The tables' layout (PRAGMA user_version): a store from a newer layout is refused, never dropped (it holds the days
# of transcripts gone from disk). 0 = before layouts (d74ce65): the same tables less transcripts.tail. 1 = less the
# buckets' TEST_COLUMNS (j752): added at 0, the rows kept. 2 = less JOB_TABLES and transcripts.job_version (j71):
# added, rows kept; the scan backfills job rows (BACKFILL_WEEKS), never through a DEFINITION_VERSION bump. Way down
# (a rollback to a layout-2 script): `PRAGMA user_version = 2`, tables and column kept; a layout-3 script later
# backfills what the older one read (its rows' job_version back at 0).
STORE_LAYOUT = 3
JOBS_LAYOUT = 3  # the layout that added JOB_TABLES: a read-only store below it has none
# Input-equivalent tokens per token kind (docs/2026-10-24-capture-and-agent-cost.md): the one source;
# mods/coordinator/hooks/agents.ts stepCost copies it.
INPUT_EQUIVALENT_WEIGHTS = {'uncached': 1, 'cache_write': 1.25, 'cache_read': 0.1, 'output': 5}
BACKFILL_WEEKS = 8  # the longest job report window: a stored read whose file is older gets no job rows (spec item 5)
BUSY_TIMEOUT_MS = 2000
LOCK_WRITE_SECONDS = 10  # an unreadable lock younger than this is a scan writing it, not junk
TAIL_BYTES = 4096  # resume check: the bytes before the stored offset must hash as they did when read
LOG_LINES = 200  # tokens.log keeps this many: the failures a detached scan could not print
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
CHANGES_PATH = Path(__file__).with_name('token-changes.json')  # spec Markers: dated cuts, the week columns they aim at
SUMMARY_WEEKS = 12
WHO_ROWS = 10
TEXT_CATEGORIES = 8  # per week in the text view (the JSON carries them all)
INSTRUCTIONS = 'instructions'
NO_TRANSCRIPTS = 'No transcripts read yet.'
FOOTNOTES = ('Input includes cache reads; output includes thinking.',
             'Not recorded: compaction requests (shown apart, estimated) and small helper requests.',
             'Task mix, model and effort differ week to week: markers show when things changed, not what each change '
             'saved.')

KEY_COLUMNS = ('day', 'project', 'kind', 'model', 'effort')
TEST_COLUMNS = ('test_runs', 'test_wait_seconds', 'test_runs_long', 'test_background')  # layout 2 (j752 D8)
TOTAL_COLUMNS = ('calls', 'uncached', 'cache_write', 'cache_read', 'output', 'compactions', 'compaction_pre',
                 *TEST_COLUMNS)
# Totals' dicts -> (table, name column, value column): one row per transcript, Key and name.
PART_TABLES = (('categories', 'category', 'tokens', 'categories'), ('cache', 'label', 'tokens', 'cache'),
               ('input_histogram', 'bucket', 'calls', 'input_buckets'))
_KEY = ', '.join(KEY_COLUMNS)

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS transcripts (
    path TEXT PRIMARY KEY,  -- under {{claude}}/projects, '/'-separated
    version INTEGER NOT NULL, offset INTEGER NOT NULL, size INTEGER NOT NULL, mtime REAL NOT NULL,
    state TEXT NOT NULL,  -- ReadState JSON: the open read, resumed at offset
    tail TEXT NOT NULL DEFAULT '',  -- hash of the TAIL_BYTES before offset, '' = not known: read again
    job_version INTEGER NOT NULL DEFAULT 0);  -- ReadState.job_version: below JOB_VERSION = no job rows yet
CREATE TABLE IF NOT EXISTS buckets (
    path TEXT NOT NULL, day TEXT NOT NULL, project TEXT NOT NULL, kind TEXT NOT NULL, model TEXT NOT NULL,
    effort TEXT NOT NULL, calls INTEGER NOT NULL, uncached INTEGER NOT NULL, cache_write INTEGER NOT NULL,
    cache_read INTEGER NOT NULL, output INTEGER NOT NULL, compactions INTEGER NOT NULL,
    compaction_pre INTEGER NOT NULL, version INTEGER NOT NULL,
    {', '.join(f'{name} INTEGER NOT NULL DEFAULT 0' for name in TEST_COLUMNS)},  -- last: where layout 1 adds them
    PRIMARY KEY (path, {_KEY}));
CREATE TABLE IF NOT EXISTS categories (
    path TEXT NOT NULL, day TEXT NOT NULL, project TEXT NOT NULL, kind TEXT NOT NULL, model TEXT NOT NULL,
    effort TEXT NOT NULL, category TEXT NOT NULL, tokens INTEGER NOT NULL, PRIMARY KEY (path, {_KEY}, category));
CREATE TABLE IF NOT EXISTS cache (
    path TEXT NOT NULL, day TEXT NOT NULL, project TEXT NOT NULL, kind TEXT NOT NULL, model TEXT NOT NULL,
    effort TEXT NOT NULL, label TEXT NOT NULL, tokens INTEGER NOT NULL, PRIMARY KEY (path, {_KEY}, label));
CREATE TABLE IF NOT EXISTS input_histogram (
    path TEXT NOT NULL, day TEXT NOT NULL, project TEXT NOT NULL, kind TEXT NOT NULL, model TEXT NOT NULL,
    effort TEXT NOT NULL, bucket INTEGER NOT NULL, calls INTEGER NOT NULL, PRIMARY KEY (path, {_KEY}, bucket));
CREATE TABLE IF NOT EXISTS agents (
    path TEXT PRIMARY KEY, day TEXT NOT NULL, project TEXT NOT NULL, kind TEXT NOT NULL, model TEXT NOT NULL,
    effort TEXT NOT NULL, first_input INTEGER, total_input INTEGER NOT NULL, output INTEGER NOT NULL,
    calls INTEGER NOT NULL, version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS skipped (
    path TEXT NOT NULL, kind TEXT NOT NULL, lines INTEGER NOT NULL, PRIMARY KEY (path, kind));
CREATE TABLE IF NOT EXISTS job_tokens (  -- j71: a transcript's calls per job and day, job '' = none
    path TEXT NOT NULL, project_key TEXT NOT NULL, job TEXT NOT NULL, day TEXT NOT NULL,
    {', '.join(f'{name} INTEGER NOT NULL' for name in JOB_COUNTS)},
    first_at REAL, last_at REAL,  -- epoch seconds of its first and last call
    PRIMARY KEY (path, job, day));
CREATE TABLE IF NOT EXISTS job_tool_tokens (
    path TEXT NOT NULL, project_key TEXT NOT NULL, job TEXT NOT NULL, day TEXT NOT NULL, category TEXT NOT NULL,
    tokens INTEGER NOT NULL, PRIMARY KEY (path, job, day, category));
CREATE TABLE IF NOT EXISTS job_reads (  -- Read calls, a reread = count above 1 (job_rows)
    path TEXT NOT NULL, project_key TEXT NOT NULL, job TEXT NOT NULL, segment INTEGER NOT NULL,
    file_key TEXT NOT NULL, read_range TEXT NOT NULL, count INTEGER NOT NULL,
    PRIMARY KEY (path, job, segment, file_key, read_range));
CREATE TABLE IF NOT EXISTS agent_calls (  -- a transcript's Agent calls: the job current at each
    path TEXT NOT NULL, tool_use_id TEXT NOT NULL, job TEXT NOT NULL, PRIMARY KEY (path, tool_use_id));
CREATE TABLE IF NOT EXISTS agent_links (  -- an agent transcript's Agent call (meta toolUseId) and brief job
    -- parent_path: the session transcript, a nested agent's too (one flat subagents folder), never its caller
    path TEXT PRIMARY KEY, project_key TEXT NOT NULL, parent_path TEXT NOT NULL, tool_use_id TEXT NOT NULL,
    brief_job TEXT NOT NULL, depth INTEGER NOT NULL);
"""
JOB_TABLES = ('job_tokens', 'job_tool_tokens', 'job_reads', 'agent_calls', 'agent_links')
_PATH_TABLES = ('buckets', 'categories', 'cache', 'input_histogram', 'agents', 'skipped', *JOB_TABLES)


@dataclass
class UpdateResult:
    files_read: int  # transcripts opened and read
    bytes_read: int
    rescanned: int  # stored ones read again from the start: shrunk, mtime gone back, rewritten, older definition
    vanished: int  # listed, gone when opened: rows kept
    failed: int = 0  # the read or its write raised: rows unchanged, read again next scan, the error in tokens.log
    backfilled: int = 0  # stored reads given their job rows by a job-only pass (spec item 5)


class StoreTooNew(Exception):
    """The store was made by a newer layout than this script knows."""


def db_path(claude: Path) -> Path:
    return state_dir(claude) / 'tokens.db'


def lock_path(claude: Path) -> Path:
    return state_dir(claude) / 'tokens.lock'


def log_path(claude: Path) -> Path:
    return state_dir(claude) / 'tokens.log'


def _check_layout(connection: sqlite3.Connection, path: Path) -> int:
    layout = connection.execute('PRAGMA user_version').fetchone()[0]
    if layout > STORE_LAYOUT:
        connection.close()
        raise StoreTooNew(f'The token store {path} has layout {layout}; this script knows up to {STORE_LAYOUT}: '
                          'update the sessions skill.')
    return layout


def open_store(claude: Path) -> sqlite3.Connection:
    """The write path (the update only): WAL, so readers never wait on a scan; the schema made when absent."""
    path = db_path(claude)
    path.parent.mkdir(parents=True, exist_ok=True)
    if (journal := foreign_journal(path)) is not None:
        raise StoreTooNew(f'{journal} was not written by Sinter, so the token store stays closed: move that file aside, '
                          'then run this again.')
    connection = sqlite3.connect(path, isolation_level=None)  # transactions explicit: one per transcript
    connection.execute(f'PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}')
    layout = _check_layout(connection, path)
    connection.execute('PRAGMA journal_mode = WAL')
    connection.execute('PRAGMA synchronous = NORMAL')
    if layout < STORE_LAYOUT:
        connection.execute('BEGIN IMMEDIATE')
        try:
            columns = [row[1] for row in connection.execute('PRAGMA table_info(transcripts)')]
            if columns and 'tail' not in columns:  # layout 0: its rows' tails unknown, so each is read again
                connection.execute("ALTER TABLE transcripts ADD COLUMN tail TEXT NOT NULL DEFAULT ''")
            if columns and 'job_version' not in columns:  # layout 0-2: no job rows yet, the scan backfills them
                connection.execute('ALTER TABLE transcripts ADD COLUMN job_version INTEGER NOT NULL DEFAULT 0')
            columns = [row[1] for row in connection.execute('PRAGMA table_info(buckets)')]
            for name in TEST_COLUMNS if columns else ():  # layout 0 or 1: rows kept, no test run counted (0)
                if name not in columns:
                    connection.execute(f'ALTER TABLE buckets ADD COLUMN {name} INTEGER NOT NULL DEFAULT 0')
            for statement in SCHEMA.split(';'):
                if statement.strip():
                    connection.execute(statement)
            connection.execute(f'PRAGMA user_version = {STORE_LAYOUT}')
            connection.execute('COMMIT')
        except BaseException:
            connection.execute('ROLLBACK')
            connection.close()
            raise
    return connection


def read_store(claude: Path) -> sqlite3.Connection | None:
    """The read path: None before the first scan; never creates the store or its folder, never writes it. Known
    limit: on an existing store SQLite itself may leave its -wal and -shm files beside it (the next scan removes
    them). StoreTooNew: a newer layout."""
    path = db_path(claude)
    if not path.is_file():
        return None
    from outside_hook_core import read_only_uri  # a share's empty authority (j570)
    refuse_linked(places_of(path))
    connection = sqlite3.connect(read_only_uri(path.resolve()), uri=True)
    connection.execute('PRAGMA query_only = 1')
    connection.execute(f'PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}')
    _check_layout(connection, path)
    return connection


def last_update(claude: Path) -> datetime | None:
    connection = read_store(claude)
    if connection is None:
        return None
    try:
        row = connection.execute("SELECT value FROM meta WHERE name = 'last_update'").fetchone()
    except sqlite3.Error:
        return None  # the file exists, its schema not yet: a first scan just began
    finally:
        connection.close()
    try:
        return datetime.fromisoformat(row[0]) if row else None
    except ValueError:
        return None


def list_transcripts(projects: Path) -> list[Path]:
    """Every main transcript and every agent transcript under {claude}/projects."""
    return sorted([*projects.glob('*/*.jsonl'), *projects.glob('*/*/subagents/agent-*.jsonl')])


def source_of(path: Path, projects: Path, warm_minutes: int) -> Source:
    """Kind, meta model and effort from the transcript's place and an agent's meta beside it; project = the folder
    key, the reader's fallback when no entry carries a cwd."""
    key = path.relative_to(projects).parts[0]
    if path.parent.name != 'subagents':
        return Source(project=key, kind='main', meta_model='', meta_effort='', warm_minutes=warm_minutes)
    meta: object = {}
    with contextlib.suppress(OSError, ValueError):
        meta = json.loads(path.with_name(path.name.removesuffix('.jsonl') + '.meta.json').read_text(encoding='utf-8'))
    data = meta if isinstance(meta, dict) else {}
    depth = data.get('spawnDepth')
    return Source(project=key, kind=f"agent:{data.get('agentType') or '?'}", meta_model=str(data.get('model') or ''),
                  meta_effort=str(data.get('effort') or ''), warm_minutes=warm_minutes,
                  tool_use_id=str(data.get('toolUseId') or ''), description=str(data.get('description') or ''),
                  depth=depth if isinstance(depth, int) and not isinstance(depth, bool) else 0)


def _upsert(connection: sqlite3.Connection, table: str, columns: tuple[str, ...], conflict: tuple[str, ...],
            added: tuple[str, ...], values: tuple) -> None:
    """Insert a row, or add `added` columns to the row already there."""
    updates = ', '.join(f'{name} = {name} + excluded.{name}' for name in added)
    connection.execute(f'INSERT INTO {table} ({", ".join(columns)}) VALUES ({", ".join("?" * len(columns))}) '
                       f'ON CONFLICT ({", ".join(conflict)}) DO UPDATE SET {updates}', values)


def _add(connection: sqlite3.Connection, path: str, contribution: Contribution) -> None:
    """Add one read's contribution to the transcript's rows: a later read of the same Key adds, never replaces."""
    for key, totals in contribution.buckets.items():
        _upsert(connection, 'buckets', ('path', *KEY_COLUMNS, *TOTAL_COLUMNS, 'version'), ('path', *KEY_COLUMNS),
                TOTAL_COLUMNS, (path, *key, *(getattr(totals, name) for name in TOTAL_COLUMNS), DEFINITION_VERSION))
        for table, name, value, field in PART_TABLES:
            for item, amount in getattr(totals, field).items():
                _upsert(connection, table, ('path', *KEY_COLUMNS, name, value), ('path', *KEY_COLUMNS, name),
                        (value,), (path, *key, item, amount))
    agent = contribution.agent
    if agent is not None:
        # The first read holding calls fixes day, project, model, effort and the first call's input.
        connection.execute(
            'INSERT INTO agents (path, day, project, kind, model, effort, first_input, total_input, output, calls, '
            'version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (path) DO UPDATE SET '
            'first_input = COALESCE(first_input, excluded.first_input), '
            'total_input = total_input + excluded.total_input, output = output + excluded.output, '
            'calls = calls + excluded.calls',
            (path, agent.day, agent.project, agent.kind, agent.model, agent.effort, agent.first_input,
             agent.total_input, agent.output, agent.calls, DEFINITION_VERSION))
    for kind, lines in contribution.skipped.items():
        _upsert(connection, 'skipped', ('path', 'kind', 'lines'), ('path', 'kind'), ('lines',), (path, kind, lines))
    _add_jobs(connection, path, contribution)


def _parent_path(path: str) -> str:
    """An agent transcript's session transcript: `<key>/<session>/subagents/agent-x.jsonl` -> `<key>/<session>.jsonl`."""
    parts = path.split('/')
    return '/'.join(parts[:-2]) + '.jsonl' if len(parts) >= 4 and parts[-2] == 'subagents' else ''


def _add_jobs(connection: sqlite3.Connection, path: str, contribution: Contribution) -> None:
    """The job parts of one read (spec items 3-4): added to the transcript's job rows, the link replaced."""
    project_key = path.split('/', 1)[0]  # the folder name under {claude}/projects, whole
    adds = ', '.join(f'{name} = {name} + excluded.{name}' for name in JOB_COUNTS)
    for (job, day), totals in contribution.jobs.items():
        connection.execute(
            f'INSERT INTO job_tokens (path, project_key, job, day, {", ".join(JOB_COUNTS)}, first_at, last_at) '
            f'VALUES ({", ".join("?" * (len(JOB_COUNTS) + 6))}) ON CONFLICT (path, job, day) DO UPDATE SET {adds}, '
            'first_at = COALESCE(MIN(first_at, excluded.first_at), first_at, excluded.first_at), '
            'last_at = COALESCE(MAX(last_at, excluded.last_at), last_at, excluded.last_at)',
            (path, project_key, job, day, *(getattr(totals, name) for name in JOB_COUNTS), totals.first_at,
             totals.last_at))
        for category, tokens in totals.tools.items():
            _upsert(connection, 'job_tool_tokens', ('path', 'project_key', 'job', 'day', 'category', 'tokens'),
                    ('path', 'job', 'day', 'category'), ('tokens',), (path, project_key, job, day, category, tokens))
    for (job, segment, file_key, read_range), count in contribution.reads.items():
        _upsert(connection, 'job_reads', ('path', 'project_key', 'job', 'segment', 'file_key', 'read_range', 'count'),
                ('path', 'job', 'segment', 'file_key', 'read_range'), ('count',),
                (path, project_key, job, segment, file_key, read_range, count))
    for tool_use_id, job in contribution.agent_calls.items():
        connection.execute('INSERT OR REPLACE INTO agent_calls (path, tool_use_id, job) VALUES (?, ?, ?)',
                           (path, tool_use_id, job))
    link = contribution.link
    if link is not None:
        connection.execute('INSERT OR REPLACE INTO agent_links (path, project_key, parent_path, tool_use_id, brief_job, '
                           'depth) VALUES (?, ?, ?, ?, ?, ?)',
                           (path, project_key, _parent_path(path), link.tool_use_id, link.brief_job, link.depth))


def _tail(path: Path, offset: int) -> str:
    """Hash of the TAIL_BYTES before `offset` (all of them when fewer): the resume check that the file was not
    rewritten under the stored offset. '' when the file is shorter than the offset."""
    begin = max(0, offset - TAIL_BYTES)
    with open(path, 'rb') as handle:
        handle.seek(begin)
        data = handle.read(offset - begin)
    return hashlib.sha1(data).hexdigest() if len(data) == offset - begin else ''


def _error_line(error: BaseException) -> str:
    return traceback.format_exception_only(type(error), error)[-1].strip()


def _log(claude: Path, lines: list[str]) -> None:
    """Add lines to tokens.log, keeping its last LOG_LINES: a detached scan has no output to print to."""
    path = log_path(claude)
    with contextlib.suppress(OSError):
        kept = path.read_text(encoding='utf-8').splitlines() if path.is_file() else []
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(''.join(line + '\n' for line in (kept + lines)[-LOG_LINES:]), encoding='utf-8')


def _scan(connection: sqlite3.Connection, path: Path, name: str, projects: Path, row: tuple | None,
          warm_minutes: int, result: UpdateResult, since: float | None) -> None:
    """Read one transcript from where it stopped (or from 0) and store what it added, in one transaction. A stored
    read below JOB_VERSION whose file changed since `since` (epoch seconds) first gets a job-only pass over the lines
    it read (spec item 5); an older one stays without job rows. since None (a foreground scan): no job-only pass, the
    read stays below JOB_VERSION for a scan with one."""
    status = path.stat()
    fresh = (row is None or row[0] < DEFINITION_VERSION or status.st_size < row[2] or status.st_mtime < row[3])
    backfill = False
    if row is None or fresh:
        offset, state = 0, ReadState()
    else:
        unchanged = status.st_size == row[2] and status.st_mtime == row[3]
        if not unchanged and _tail(path, row[1]) != row[5]:
            fresh, offset, state = True, 0, ReadState()  # rewritten under the stored offset
        else:
            if unchanged and not row[5]:  # no tail yet (a layout-0 row): written now, so growth resumes
                connection.execute('UPDATE transcripts SET tail = ? WHERE path = ?', (_tail(path, row[1]), name))
            backfill = since is not None and row[6] < JOB_VERSION and status.st_mtime >= since
            if unchanged and not backfill:
                return
            offset, state = row[1], ReadState.from_json(json.loads(row[4]))
    source = source_of(path, projects, warm_minutes)
    job_pass = None  # the job-only pass over the stored read's lines
    if backfill:
        job_pass, _, job_state = read_file(path, 0, ReadState(), source, end=offset)
        state = with_job_state(state, job_state)
    contribution, end, state = read_file(path, offset, state, source)
    if job_pass is not None:
        contribution.add_jobs(job_pass)
    elif state.job_version < JOB_VERSION:
        contribution.drop_jobs()  # read before job attribution, outside the window: no job rows
    tail = _tail(path, end)
    connection.execute('BEGIN IMMEDIATE')
    try:
        if fresh and row is not None:
            for table in _PATH_TABLES:
                connection.execute(f'DELETE FROM {table} WHERE path = ?', (name,))
        elif backfill:
            for table in JOB_TABLES:
                connection.execute(f'DELETE FROM {table} WHERE path = ?', (name,))
        _add(connection, name, contribution)
        connection.execute(
            'INSERT OR REPLACE INTO transcripts (path, version, offset, size, mtime, state, tail, job_version) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (name, DEFINITION_VERSION, end, max(status.st_size, end), status.st_mtime, json.dumps(state.to_json()),
             tail, state.job_version))  # size: lines appended after the stat were read too
        connection.execute('COMMIT')
    except BaseException:
        connection.execute('ROLLBACK')
        raise
    result.files_read += 1
    result.bytes_read += end - offset
    result.rescanned += fresh and row is not None
    result.backfilled += backfill


def update(claude: Path, now: datetime, warm_minutes: int, backfill: bool = True) -> UpdateResult:
    """Read what each transcript gained since the last scan, one transaction per transcript. A transcript whose read
    or write raises is counted failed and logged; its rows stay as they were, so the next scan tries it again.
    backfill False (a foreground scan): no job-only pass (spec item 5: the detached scan's, minutes on a first run)."""
    projects = claude / 'projects'
    result = UpdateResult(files_read=0, bytes_read=0, rescanned=0, vanished=0)
    failures: list[str] = []
    connection = open_store(claude)
    since = (now - timedelta(weeks=BACKFILL_WEEKS)).timestamp() if backfill else None
    try:
        stored = {row[0]: tuple(row[1:]) for row in connection.execute(
            'SELECT path, version, offset, size, mtime, state, tail, job_version FROM transcripts')}
        for path in list_transcripts(projects):
            name = path.relative_to(projects).as_posix()
            try:
                _scan(connection, path, name, projects, stored.get(name), warm_minutes, result, since)
            except FileNotFoundError:
                result.vanished += 1  # listed, then deleted (the mod's daily tidy of old agent transcripts)
            except Exception as error:  # one transcript must not stop the rest, nor last_update
                result.failed += 1
                failures.append(f'{now.isoformat()} {name}: {_error_line(error)}')
        connection.execute("INSERT OR REPLACE INTO meta (name, value) VALUES ('last_update', ?)", (now.isoformat(),))
    finally:
        connection.close()
        if failures:
            _log(claude, failures)
    return result


def backfill_waiting(claude: Path, now: datetime) -> int:
    """Transcripts a scan with the backfill would give job rows (spec item 5): stored below JOB_VERSION, on disk,
    changed inside BACKFILL_WEEKS. 0 before the first scan or on a store not scanned since an older layout."""
    connection = read_store(claude)
    if connection is None:
        return 0
    try:
        if connection.execute('PRAGMA user_version').fetchone()[0] < JOBS_LAYOUT:
            return 0
        names = [name for (name,) in connection.execute('SELECT path FROM transcripts WHERE job_version < ?',
                                                         (JOB_VERSION,))]
    except sqlite3.OperationalError:
        return 0  # the file there, its tables not yet: a first scan just began
    finally:
        connection.close()
    since, count = (now - timedelta(weeks=BACKFILL_WEEKS)).timestamp(), 0
    for name in names:
        with contextlib.suppress(OSError):  # gone: never backfilled
            count += (claude / 'projects' / name).stat().st_mtime >= since
    return count


def waiting_line(count: int) -> str:
    return (f"job figures still filling: {count:,} transcript{'s' if count != 1 else ''} waiting (a background scan "
            'is reading them)')


def input_equivalent(row: Mapping[str, float]) -> float:
    """Tokens weighed by INPUT_EQUIVALENT_WEIGHTS: their cost in uncached input tokens."""
    return sum(row[name] * weight for name, weight in INPUT_EQUIVALENT_WEIGHTS.items())


def jobless_transcripts(connection: sqlite3.Connection, project_key: str | None = None) -> int:
    """Transcripts stored without job rows: read before job attribution, their files older than the backfill window
    or gone (spec item 5). A store not scanned since an older layout: 0 (no job_version column yet)."""
    if connection.execute('PRAGMA user_version').fetchone()[0] < JOBS_LAYOUT:
        return 0
    scope, values = ('', ()) if project_key is None else (' AND substr(path, 1, ?) = ?',
                                                          (len(project_key) + 1, project_key + '/'))
    return connection.execute(f'SELECT COUNT(*) FROM transcripts WHERE job_version < ?{scope}',
                              (JOB_VERSION, *values)).fetchone()[0]


def agent_jobs(connection: sqlite3.Connection, project_key: str | None = None) -> dict[str, tuple[str, str]]:
    """Each agent transcript's (project_key, resolved job), by path; job '' = none. Resolved: its brief's, else the job
    current at the Agent call that started it in its parent; when that parent is an agent itself (nested), that
    agent's resolved job. A store below JOBS_LAYOUT: none."""
    scope, values = ('', ()) if project_key is None else (' WHERE project_key = ?', (project_key,))
    if connection.execute('PRAGMA user_version').fetchone()[0] < JOBS_LAYOUT:
        return {}
    links = {path: (key, tool_use_id, brief_job, parent) for path, key, tool_use_id, brief_job, parent in
             connection.execute(f'SELECT path, project_key, tool_use_id, brief_job, parent_path FROM agent_links{scope}',
                                values)}
    calls: dict[str, dict[str, str]] = {}  # tool_use id -> {transcript holding that Agent call: its job}
    for path, tool_use_id, job in connection.execute('SELECT path, tool_use_id, job FROM agent_calls ORDER BY path'):
        calls.setdefault(tool_use_id, {})[path] = job
    resolved: dict[str, str] = {}

    def caller_of(tool_use_id: str, parent: str) -> tuple[str, str]:
        """The transcript holding the Agent call and its job there: the session transcript's own call first (a
        fork's copy of it holds the same id), else the first, a sibling agent for a nested one."""
        holders = calls.get(tool_use_id, {})
        path = parent if parent in holders else next(iter(holders), '')
        return path, holders.get(path, '')

    def job_of(path: str, seen: frozenset[str] = frozenset()) -> str:
        if path not in resolved:
            _, tool_use_id, job, parent = links[path]
            caller, caller_job = caller_of(tool_use_id, parent)
            if not job and caller:
                job = job_of(caller, seen | {path}) if caller in links and caller not in seen else caller_job
            resolved[path] = job
        return resolved[path]

    return {path: (key, job_of(path)) for path, (key, *_) in links.items()}


def job_rows(connection: sqlite3.Connection, project_key: str | None = None) -> list[dict]:
    """Every transcript's calls summed per (project_key, job), sorted so (spec items 3-4); job '' = none. An agent
    transcript counts whole for its resolved job (agent_jobs). Each dict: project_key, job, JOB_COUNTS,
    input_equivalent, tools {category: tokens}, rereads (Read calls of a range already read in the same transcript and
    segment), agents (agent transcripts resolved to it), spans [[path, first_at, last_at], ...] (its session
    transcripts' first and last call, epoch seconds, by path)."""
    scope, values = ('', ()) if project_key is None else (' WHERE project_key = ?', (project_key,))
    if connection.execute('PRAGMA user_version').fetchone()[0] < JOBS_LAYOUT:
        return []  # a store not scanned since an older layout: no job tables yet
    agents = agent_jobs(connection, project_key)
    rows: dict[tuple[str, str], dict] = {}

    def row_of(key: str, job: str) -> dict:
        return rows.setdefault((key, job), {'project_key': key, 'job': job, **{name: 0 for name in JOB_COUNTS},
                                            'tools': {}, 'rereads': 0, 'agents': 0, 'spans': {}})

    def owner(path: str, job: str) -> str:
        return agents[path][1] if path in agents else job

    for path, key, job, *counts, first_at, last_at in connection.execute(
            f'SELECT path, project_key, job, {", ".join(JOB_COUNTS)}, first_at, last_at FROM job_tokens{scope}',
            values):
        row = row_of(key, owner(path, job))
        for name, value in zip(JOB_COUNTS, counts):
            row[name] += value
        if path not in agents and first_at is not None and last_at is not None:
            span = row['spans'].setdefault(path, [path, first_at, last_at])
            span[1], span[2] = min(span[1], first_at), max(span[2], last_at)
    for path, key, job, category, tokens in connection.execute(
            f'SELECT path, project_key, job, category, tokens FROM job_tool_tokens{scope}', values):
        tools = row_of(key, owner(path, job))['tools']
        tools[category] = tools.get(category, 0) + tokens
    ranges: dict[tuple, int] = {}
    for path, key, job, segment, file_key, read_range, count in connection.execute(
            f'SELECT path, project_key, job, segment, file_key, read_range, count FROM job_reads{scope}', values):
        read = (key, owner(path, job), path, segment, file_key, read_range)
        ranges[read] = ranges.get(read, 0) + count
    for (key, job, *_), count in ranges.items():
        row_of(key, job)['rereads'] += max(0, count - 1)
    for key, job in agents.values():
        row_of(key, job)['agents'] += 1
    result = []
    for _, row in sorted(rows.items()):
        row['spans'] = [row['spans'][path] for path in sorted(row['spans'])]
        row['input_equivalent'] = input_equivalent(row)
        result.append(row)
    return result


def start_detached_update(claude: Path, if_older_minutes: int | None, platform: str = sys.platform) -> bool:
    """`tokens --update --detach`: start the scan as its own console-less, below-normal-priority process and return.
    True when started. POSIX: `nice -n 10` in front when the machine has it (no preexec_fn: unsafe with threads)."""
    command = [sys.executable, str(Path(__file__).with_name('sessions.py')), 'tokens', '--update', '--quiet',
               '--weekly-checks']
    if if_older_minutes is not None:
        command += ['--if-older', str(if_older_minutes)]
    options: dict = {'env': {**os.environ, 'CLAUDE_CONFIG_DIR': str(claude)}, 'stdin': subprocess.DEVNULL,
                     'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL, 'close_fds': True}
    if platform == 'win32':
        options['creationflags'] = DETACHED_PROCESS | NO_WINDOW | BELOW_NORMAL_PRIORITY_CLASS
    else:
        options['start_new_session'] = True
        nice = shutil.which('nice')
        if nice:
            command = [nice, '-n', '10', *command]
    try:
        subprocess.Popen(command, **options)
    except OSError:
        return False
    return True


def _holder(data: bytes | None) -> tuple[int, int | None] | None:
    """(pid, start) from a lock's content; None when it cannot be read as one."""
    try:
        held = json.loads(data or b'')
        pid, start = int(held['pid']), held.get('start')
    except (ValueError, TypeError, KeyError):
        return None
    return pid, start if isinstance(start, int) else None


def _take_over(path: Path, stale: bytes) -> int | None:
    """Remove a dead holder's lock only if it is still the one read: rename it aside, compare. None when removed;
    else the pid now holding it (0: not known), the file put back when it was another scan's new lock."""
    aside = path.with_name(f'{path.name}.{os.getpid()}-{uuid.uuid4().hex}.stale')
    try:
        os.rename(path, aside)
    except OSError:
        return 0  # gone: another scan took it over first
    try:
        moved: bytes | None = aside.read_bytes()
    except OSError:
        moved = None
    if moved == stale:
        aside.unlink(missing_ok=True)
        return None
    with contextlib.suppress(OSError):
        os.link(aside, path)  # another scan's lock: back in place (fails, never overwrites, when a third holds it)
    aside.unlink(missing_ok=True)
    held = _holder(moved)
    return held[0] if held else 0


def _take_lock(claude: Path) -> int | None:
    """Take the scan lock: None when taken, else the pid of the scan holding it (0: not known). A dead holder's
    lock is taken over. Two scans at once would both add the same lines: the lock is what keeps the sums single."""
    path = lock_path(claude)
    mine = json.dumps({'pid': os.getpid(), 'start': process_creation_time(os.getpid())})
    for _ in range(3):
        try:
            with open(path, 'x', encoding='utf-8') as handle:
                handle.write(mine)
            return None
        except FileExistsError:
            pass
        try:
            stale = path.read_bytes()
        except FileNotFoundError:
            continue
        except OSError:
            return 0
        held = _holder(stale)
        if held is None:
            with contextlib.suppress(OSError):
                if time.time() - path.stat().st_mtime < LOCK_WRITE_SECONDS:
                    return 0  # being written by a scan starting now
        elif process_state(*held) != State.GONE:
            return held[0]
        winner = _take_over(path, stale)
        if winner is not None:
            return winner
    return 0  # others kept taking it between our tries


def _release_lock(claude: Path) -> None:
    path = lock_path(claude)
    held = None
    with contextlib.suppress(OSError):
        held = _holder(path.read_bytes())
    if held and held[0] == os.getpid():
        path.unlink(missing_ok=True)


def _fresh_enough(root: Path, now: datetime, minutes: int | None) -> bool:
    if minutes is None:
        return False
    last = last_update(root)
    return last is not None and now - last < timedelta(minutes=minutes)


def week_of(day: date) -> str:
    """ISO week, Monday first: `2026-W44`."""
    year, number, _ = day.isocalendar()
    return f'{year}-W{number:02d}'


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def load_changes(path: Path | None = None) -> list[dict]:
    """token-changes.json: [{date, title, metrics}]; [] when absent or not a list."""
    try:
        data = json.loads((path or CHANGES_PATH).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return [change for change in data if isinstance(change, dict)] if isinstance(data, list) else []


def markers(connection: sqlite3.Connection, changes: list[dict]) -> dict[str, list[str]]:
    """Week label -> what changed that week: the file's titles by date, then `first seen: <model>` and `first seen:
    agent <type>` from the rows, unless that week is the first stored week of a source holding the id then."""
    found: dict[str, list[str]] = {}
    for change in sorted(changes, key=lambda item: str(item.get('date'))):
        try:
            label = week_of(date.fromisoformat(str(change.get('date'))))
        except ValueError:
            continue
        found.setdefault(label, []).append(str(change.get('title') or ''))
    # Sources: main rows and agent rows, each from its own first stored week (agent transcripts are deleted after 30
    # days, so agent rows start later). An id first seen in a holding source's first week is retention, not a change.
    starts = {agent: week_of(date.fromisoformat(day)) for agent, day in connection.execute(
        "SELECT kind LIKE 'agent:%', MIN(day) FROM buckets GROUP BY kind LIKE 'agent:%'")}
    models: dict[str, dict[int, str]] = {}  # model -> source (1 = agent rows) -> its first week there
    for model, agent, day in connection.execute(
            "SELECT model, kind LIKE 'agent:%', MIN(day) FROM buckets GROUP BY model, kind LIKE 'agent:%'"):
        models.setdefault(model, {})[agent] = week_of(date.fromisoformat(day))
    seen: list[tuple[str, str]] = []
    for model in sorted(models):
        first = min(models[model].values())
        if model != '-' and all(starts[agent] != first for agent, label in models[model].items() if label == first):
            seen.append((first, f'first seen: {model}'))
    for kind, day in connection.execute(
            "SELECT kind, MIN(day) FROM buckets WHERE kind LIKE 'agent:%' GROUP BY kind ORDER BY kind"):
        label = week_of(date.fromisoformat(day))
        if kind != 'agent:?' and label != starts.get(1):
            seen.append((label, f"first seen: agent {kind.removeprefix('agent:')}"))
    for label, title in seen:
        found.setdefault(label, []).append(title)
    return found


def _quantile(histogram: Mapping[int, int], fraction: float) -> int | None:
    """Nearest rank over the input histogram, as its bucket's middle (bucket_value): within the bucket's error."""
    count = sum(histogram.values())
    if count <= 0:
        return None
    rank, seen = max(1, math.ceil(fraction * count)), 0
    for bucket in sorted(histogram):
        seen += histogram[bucket]
        if seen >= rank:
            return bucket_value(bucket)
    return None


def _median(values: list[int]) -> int | float | None:
    if not values:
        return None
    middle = statistics.median(values)
    return int(middle) if float(middle).is_integer() else float(middle)


def _rows(totals: Mapping, name: str, value: str) -> list[dict]:
    """A map as a list of rows, largest first (board.ts reads lists of rows, never index signatures)."""
    return [{name: key, value: amount} for key, amount in sorted(totals.items(), key=lambda item: (-item[1], item[0]))]


def _shares(totals: Mapping[str, int], name: str) -> list[dict]:
    whole = sum(totals.values())
    return [{name: row[name], 'share': row['share'] / whole} for row in _rows(totals, name, 'share')] if whole else []


@dataclass
class _Week:
    calls: int = 0
    input: int = 0
    output: int = 0
    compactions: int = 0
    compaction_pre: int = 0
    tests: dict[str, int] = field(default_factory=dict)  # TEST_COLUMNS -> sum
    models: dict[str, int] = field(default_factory=dict)  # model -> input
    efforts: dict[str, int] = field(default_factory=dict)  # effort -> input
    cache: dict[str, int] = field(default_factory=dict)
    categories: dict[str, int] = field(default_factory=dict)
    histogram: dict[int, int] = field(default_factory=dict)
    agent_starts: list[int] = field(default_factory=list)
    agent_inputs: list[int] = field(default_factory=list)


def summary(claude: Path, now: datetime, weeks: int = SUMMARY_WEEKS, project: str | None = None) -> dict | None:
    """The token view's numbers from the store, never a scan: weeks newest first (the current one so far, back to
    the store's oldest week), this week's and last week's categories, this week's cache view and who rows, skipped
    kinds, the unexplained share. None before the first scan or while the scope holds no call. StoreTooNew: a newer
    layout."""
    connection = read_store(claude)
    if connection is None:
        return None
    try:
        count = max(1, weeks)
        code = [Path(__file__).with_name(name) for name in ('sessions_tokens.py', 'sessions_tokens_read.py',
                                                             'sessions_base.py')]  # each shapes the numbers
        wanted = sessions_tokens_cache.key(db_path(claude), (CHANGES_PATH, *code),
                                           (now.astimezone().date().isoformat(), count, project))
        data = sessions_tokens_cache.cached(state_dir(claude) / 'tokens-summary.json', wanted,
                                            lambda: _summary(connection, now, count, project))
        return None if data is None else {**data, 'generatedAt': _stamp(now)}
    except sqlite3.OperationalError:
        return None  # the file there, its tables not yet: a first scan just began
    finally:
        connection.close()


def _summary(connection: sqlite3.Connection, now: datetime, count: int, project: str | None) -> dict | None:
    scope, scoped = (' AND project = ?', (project,)) if project else ('', ())
    if not connection.execute(f'SELECT SUM(calls) FROM buckets WHERE 1 = 1{scope}', scoped).fetchone()[0]:
        return None
    current = _monday(now.astimezone().date())
    oldest = connection.execute(f'SELECT MIN(day) FROM buckets WHERE 1 = 1{scope}', scoped).fetchone()[0]
    floor = _monday(date.fromisoformat(oldest)) if oldest else current
    mondays = [monday for monday in (current - timedelta(weeks=back) for back in range(count)) if monday >= floor]
    mondays = mondays or [current]
    last_week = week_of(current - timedelta(weeks=1))
    since = min(mondays[-1], current - timedelta(weeks=1)).isoformat()
    window = f'day >= ? AND day < ?{scope}'
    bounds = (since, (current + timedelta(weeks=1)).isoformat(), *scoped)
    found: dict[str, _Week] = {}
    labels: dict[str, str] = {}

    def at(day: str) -> _Week:
        label = labels.get(day) or labels.setdefault(day, week_of(date.fromisoformat(day)))
        return found.setdefault(label, _Week())

    for day, model, effort, calls, total, output, compactions, pre in connection.execute(
            'SELECT day, model, effort, SUM(calls), SUM(uncached + cache_write + cache_read), SUM(output), '
            f'SUM(compactions), SUM(compaction_pre) FROM buckets WHERE {window} GROUP BY day, model, effort', bounds):
        week = at(day)
        week.calls, week.input, week.output = week.calls + calls, week.input + total, week.output + output
        week.compactions, week.compaction_pre = week.compactions + compactions, week.compaction_pre + pre
        week.models[model] = week.models.get(model, 0) + total
        week.efforts[effort] = week.efforts.get(effort, 0) + total
    sums = ', '.join(f'SUM({name})' for name in TEST_COLUMNS)
    for day, *numbers in connection.execute(f'SELECT day, {sums} FROM buckets WHERE {window} GROUP BY day', bounds):
        tests = at(day).tests
        for name, number in zip(TEST_COLUMNS, numbers):
            tests[name] = tests.get(name, 0) + (number or 0)
    for table, name, value, part_of in (('cache', 'label', 'tokens', 'cache'),
                                        ('categories', 'category', 'tokens', 'categories'),
                                        ('input_histogram', 'bucket', 'calls', 'histogram')):
        for day, item, amount in connection.execute(
                f'SELECT day, {name}, SUM({value}) FROM {table} WHERE {window} GROUP BY day, {name}', bounds):
            part = getattr(at(day), part_of)
            part[item] = part.get(item, 0) + amount
    for day, first, total in connection.execute(f'SELECT day, first_input, total_input FROM agents WHERE {window}',
                                                bounds):
        week = at(day)
        if first is not None:
            week.agent_starts.append(first)
        week.agent_inputs.append(total)
    marked = markers(connection, load_changes())
    rows = []
    for monday in mondays:
        label = week_of(monday)
        week = found.get(label, _Week())
        rows.append({
            'label': label, 'soFar': monday == current, 'ratio': week.input / week.output if week.output else None,
            'input': week.input, 'output': week.output, 'calls': week.calls,
            'inputPerCallMedian': _quantile(week.histogram, 0.5), 'inputPerCallP90': _quantile(week.histogram, 0.9),
            'rewriteCold': week.cache.get('rewrite cold', 0), 'rewriteOther': week.cache.get('rewrite other', 0),
            'rewriteAfterDrop': week.cache.get('rewrite after thinking drop', 0),
            'compactions': week.compactions, 'compactionPre': week.compaction_pre,
            # Wall time on shell test runs, from tool_use to result (j752 D8); background runs untimed.
            'testHours': round(week.tests.get('test_wait_seconds', 0) / 3600, 2),
            'testRuns': week.tests.get('test_runs', 0), 'testRunsLong': week.tests.get('test_runs_long', 0),
            'testBackground': week.tests.get('test_background', 0),
            'agentStartMedian': _median(week.agent_starts), 'agentInputMedian': _median(week.agent_inputs),
            'instructionsShare': week.categories.get(INSTRUCTIONS, 0) / week.input if week.input else None,
            'models': _shares(week.models, 'id'), 'efforts': _shares(week.efforts, 'level'),
            'markers': marked.get(label, [])})
    this = found.get(week_of(current), _Week())
    who = connection.execute(
        'SELECT project, kind, model, effort, SUM(uncached + cache_write + cache_read) AS input, SUM(output) '
        f'FROM buckets WHERE {window} GROUP BY project, kind, model, effort '
        f'ORDER BY input DESC, project, kind, model, effort LIMIT {WHO_ROWS}',
        (current.isoformat(), *bounds[1:])).fetchall()
    skipped = connection.execute(
        'SELECT kind, SUM(lines) FROM skipped'
        + (' WHERE path IN (SELECT path FROM buckets WHERE project = ?)' if project else '')
        + ' GROUP BY kind', scoped).fetchall()
    unexplained = connection.execute(
        f'SELECT SUM(tokens) FROM categories WHERE category = ?{scope}', (UNEXPLAINED, *scoped)).fetchone()[0] or 0
    total_input = connection.execute(f'SELECT SUM(uncached + cache_write + cache_read) FROM buckets WHERE 1 = 1{scope}',
                                     scoped).fetchone()[0] or 0
    # Rows a DEFINITION_VERSION bump could not read again: their transcripts gone from disk (spec Stored).
    older = connection.execute(
        'SELECT COUNT(*) FROM transcripts WHERE version < ?'
        + (' AND path IN (SELECT path FROM buckets WHERE project = ?)' if project else ''),
        (DEFINITION_VERSION, *scoped)).fetchone()[0]
    stored = connection.execute("SELECT value FROM meta WHERE name = 'last_update'").fetchone()
    try:
        last = _stamp(datetime.fromisoformat(stored[0])) if stored else None
    except ValueError:
        last = None
    return {
        'generatedAt': _stamp(now), 'lastUpdate': last, 'scope': project or 'all', 'weeks': rows,
        'categories': {'thisWeek': _rows(this.categories, 'name', 'tokens'),
                       'lastWeek': _rows(found.get(last_week, _Week()).categories, 'name', 'tokens')},
        'cache': _rows(this.cache, 'key', 'tokens'),
        'who': [{'project': row[0], 'kind': row[1], 'model': row[2], 'effort': row[3], 'input': row[4],
                 'output': row[5]} for row in who],
        'skipped': _rows(dict(skipped), 'kind', 'count'),
        'unexplainedShare': unexplained / total_input if total_input else None, 'olderDefinition': older,
        'testLongMinutes': LONG_TEST_SECONDS // 60}


def _millions(tokens: float) -> str:
    return f'{tokens / 1e6:,.1f}'


def _thousands(tokens: float | None, approximate: bool = False) -> str:
    return '-' if tokens is None else ('≈' if approximate else '') + f'{tokens / 1e3:,.0f}k'


def _share_percent(share: float | None, digits: int | None = None) -> str:
    """A share (0-1) as a percent: whole from 1%, one decimal under (else 0.46% reads 0%); a nonzero share under half
    the last digit reads `<0.1%` or `>-0.1%`, its sign kept, as the page's shareText."""
    if share is None:
        return '-'
    value = share * 100
    places = digits if digits is not None else 0 if abs(value) >= 1 else 1
    least = 10 ** -places
    if value != 0 and abs(value) < least / 2:
        return f'<{least:g}%' if value > 0 else f'>-{least:g}%'
    return f'{value:.{places}f}%'


def _ratio(ratio: float | None) -> str:
    return '-' if ratio is None else f'{ratio:.0f}' if ratio >= 10 else f'{ratio:.1f}'


def _short_model(model: str) -> str:
    return model.removeprefix('claude-')


def _top_share(shares: list[dict], name: str) -> str:
    return f"{_short_model(str(shares[0][name]))} {_share_percent(shares[0]['share'])}" if shares else '-'


def _wrapped(text: str, indent: str = '    ') -> list[str]:
    return textwrap.wrap(text, width=120, subsequent_indent=indent, break_on_hyphens=False) or ['']


def _week_line(week: dict) -> str:
    return (f"{week['label'] + ('*' if week['soFar'] else ''):<10}{_ratio(week['ratio']):>6}"
            f"{_millions(week['input']):>9}{_millions(week['output']):>7}{week['calls']:>7,}"
            f"{_thousands(week['inputPerCallMedian']):>7}{_thousands(week['inputPerCallP90']):>7}"
            f"{_millions(week['rewriteCold']):>7}{_millions(week['rewriteOther']):>7}{week['compactions']:>4}"
            f"{_thousands(week['agentStartMedian']):>6}{_thousands(week['agentInputMedian']):>8}"
            f"{_share_percent(week['instructionsShare']):>6}  {_top_share(week['models'], 'id'):<16}"
            f"{_top_share(week['efforts'], 'level')}")


def older_definition_line(count: int) -> str:
    """Transcripts whose rows an older DEFINITION_VERSION made (final review M4); dashboard tokens.ts says the same."""
    if count == 1:
        return '1 transcript counted under an older definition (its file is gone).'
    return f'{count:,} transcripts counted under an older definition (their files are gone).'


def format_tokens(data: dict | None, jobs: str = '') -> list[str]:
    """The text view (spec Display), one screen: this week so far (then `jobs`, the jobs line, when given), the weekly
    table, markers, content categories this week and last (the top positives, then every negative, signed), the cache
    view, who, skipped kinds, the footnotes."""
    if not data:
        return [NO_TRANSCRIPTS]
    weeks = data['weeks']
    now = weeks[0]
    scope = 'all projects' if data['scope'] == 'all' else f"project {data['scope']}"
    lines = [f"Tokens, {scope}: last scan {data['lastUpdate'] or 'never'}; {len(weeks)} week(s), newest first.",
             f"This week so far ({now['label']}): ratio {_ratio(now['ratio'])} input tokens per output token.",
             f"  Input {_millions(now['input'])}M, output {_millions(now['output'])}M, {now['calls']:,} calls; "
             f"input per call {_thousands(now['inputPerCallMedian'], True)} median, "
             f"{_thousands(now['inputPerCallP90'], True)} p90.",
             FOOTNOTES[0], *([jobs] if jobs else []), '',
             f"{'Week':<10}{'Ratio':>6}{'In M':>9}{'Out M':>7}{'Calls':>7}{'≈Med':>7}{'≈P90':>7}{'Cold M':>7}"
             f"{'Oth M':>7}{'Cmp':>4}{'AgSt':>6}{'AgIn':>8}{'Instr':>6}  {'Top model':<16}Top effort"]
    lines += [_week_line(week) for week in weeks]
    lines += _wrapped('* so far. ≈ = from the input histogram (within 6%). Cold/Oth M: cache re-written cold / other. '
                      'Cmp: compactions. AgSt/AgIn: agent first-call / total input, median. Instr: instructions share. '
                      "Top model/effort: share of the week's input.",
                      '  ')
    marked = [week for week in weeks if week['markers']]
    if marked:
        lines.append('Markers:')
        for week in marked:
            lines += _wrapped(f"  {week['label']}  " + '; '.join(week['markers']), ' ' * 12)
    if now['compactions']:
        lines += _wrapped(f"Compactions this week: {now['compactions']}; their input "
                          f"≈{_millions(now['compactionPre'])}M (from preTokens, not recorded usage: estimate; "
                          'outside the ratio and the categories).')
    prior = weeks[1] if len(weeks) > 1 else {}
    if any(week.get(name) for week in (now, prior) for name in ('testRuns', 'testBackground')):
        lines += _wrapped(f"Waiting on tests: {now.get('testHours', 0):.1f} h this week, "
                          f"{prior.get('testHours', 0):.1f} h last week (wall time: includes lock waits and "
                          f"permission prompts; overlapping runs add together); "
                          f"this week {now.get('testRuns', 0):,} runs, "
                          f"{now.get('testRunsLong', 0):,} over "
                          f"{LONG_TEST_SECONDS // 60} min, {now.get('testBackground', 0):,} started in the background "
                          '(not timed).')
    weeks_rows = (data['categories']['thisWeek'], data['categories']['lastWeek'])
    lines += ['', f"{'Content this week (M, share; within a step split by size: estimate)':<70}Last week"]
    totals = [sum(row['tokens'] for row in rows) for rows in weeks_rows]
    this, last = ([row for row in rows if row['tokens'] > 0] for rows in weeks_rows)  # the top rows: positives
    for index in range(min(TEXT_CATEGORIES, max(len(this), len(last)))):
        cells = []
        for rows, total in ((this, totals[0]), (last, totals[1])):
            row = rows[index] if index < len(rows) else None
            cells.append('' if row is None else f"  {row['name'][:30]:<31}{_millions(row['tokens']):>12} "
                         f"{_share_percent(row['tokens'] / total if total else None):>4}")
        lines.append(f'{cells[0]:<70}{cells[1]}'.rstrip())
    # Every negative category, signed, whatever the top rows hold (final review I1): thinking dropped was charged to
    # output kept, so without it the positives overstate what the context still carries.
    for label, rows, total in (('this week', weeks_rows[0], totals[0]), ('last week', weeks_rows[1], totals[1])):
        negatives = sorted((row for row in rows if row['tokens'] < 0), key=lambda row: (row['tokens'], row['name']))
        if negatives:
            lines += _wrapped(f'  less {label}: ' + ' · '.join(
                f"{row['name']} {_millions(row['tokens'])}M {_share_percent(row['tokens'] / total if total else None)}"
                for row in negatives))
    whole = sum(row['tokens'] for row in data['cache'])
    cache = ' · '.join(f"{row['key']} {_millions(row['tokens'])}M "
                       f"{_share_percent(row['tokens'] / whole if whole else None)}" for row in data['cache'])
    lines += [''] + _wrapped(f'Cache this week: {cache or "no calls"}.')
    lines += ['', f"{'Who this week (top 10)':<24}{'kind':<26}{'model':<18}{'effort':<8}{'in M':>10}{'out M':>8}"]
    for row in data['who']:
        lines.append(f"  {row['project'][:21]:<22}{row['kind'][:25]:<26}{_short_model(row['model'])[:17]:<18}"
                     f"{row['effort'][:7]:<8}{_millions(row['input']):>10}{_millions(row['output']):>8}")
    skipped = ', '.join(f"{row['kind']} {row['count']:,}" for row in data['skipped'])
    lines += [''] + _wrapped(f'Skipped kinds (lines not counted): {skipped or "none"}.')
    lines.append(f"Unexplained: {_share_percent(data['unexplainedShare'], 2)} of all stored input.")
    older = data.get('olderDefinition') or 0
    if older:
        lines.append(older_definition_line(older))
    lines += list(FOOTNOTES[1:])
    return lines


def _scan_now(root: Path, env: Mapping[str, str], now: datetime, if_older: int | None,
              backfill: bool = True) -> tuple[int, str, UpdateResult | None, float]:
    """One scan now: (exit code, the line when it did not run, its result, seconds). Busy -> MACHINE_BUSY;
    another scan running -> 0 with its line; fresh enough -> 0, nothing. backfill: as update's."""
    if _fresh_enough(root, now, if_older):
        return 0, '', None, 0.0
    reasons = busy_reasons(env)
    if reasons:
        held = f'Busy: {", ".join(reasons)}. Token scan held; it runs when the machine is free.'
        return MACHINE_BUSY, held, None, 0.0
    lock_path(root).parent.mkdir(parents=True, exist_ok=True)
    holder = _take_lock(root)
    if holder is not None:
        return 0, f'A token scan already runs (pid {holder}).' if holder else 'A token scan already runs.', None, 0.0
    try:
        if _fresh_enough(root, now, if_older):
            return 0, '', None, 0.0  # a scan finished between the first check and the lock
        started = time.monotonic()
        result = update(root, now, WARM_MINUTES, backfill)
        return 0, '', result, time.monotonic() - started
    finally:
        _release_lock(root)


def _scanned_line(root: Path, result: UpdateResult, seconds: float) -> str:
    failed = f', {result.failed} failed (see {log_path(root)})' if result.failed else ''
    backfilled = f', {result.backfilled} given job figures' if result.backfilled else ''
    return (f'Tokens: {result.files_read} transcript(s) read, {result.bytes_read / 1e6:.1f} MB in {seconds:.1f} s; '
            f'{result.rescanned} read again from the start, {result.vanished} gone before reading{backfilled}{failed}.')


def _failed_line(root: Path, now: datetime, error: Exception) -> str:
    """A whole scan's failure: logged (a detached scan's only trace), and its line."""
    line = _error_line(error)
    _log(root, [f'{now.isoformat()} scan: {line}'])
    return f'Token scan failed: {line} (logged in {log_path(root)}).'


def run_tokens(root: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace,
               start_scan: Callable[[Path, int | None], bool] | None = None) -> int:
    """`tokens [--json] [--weeks N] [--project NAME] [--no-update]`: an update first (busy or another scan running:
    one line, then the stored numbers), then the view. `tokens --jobs [--weeks N] [--json]`: the same update, then
    tokens per finished job of the working folder's project (sessions_tokens_jobs). `tokens --update [--detach]
    [--if-older MINUTES] [--quiet]`: bring the store up to date only, the job backfill too (spec item 5). The views'
    scan leaves the backfill to a detached scan (start_scan, default start_detached_update), started while any
    transcript waits for it, and say how many wait."""
    as_json = bool(getattr(args, 'json', False))
    try:
        if args.detach:
            if _fresh_enough(root, now, args.if_older):
                return 0
            if not start_detached_update(root, args.if_older):
                print('Could not start the token scan.')
                return 1
            return 0
        if args.update:
            try:
                code, held, result, seconds = _scan_now(root, env, now, args.if_older)
            except StoreTooNew as error:
                _log(root, [f'{now.isoformat()} scan: {error}'])  # a detached scan prints to nothing
                raise
            except Exception as error:
                print(_failed_line(root, now, error))
                return 1
            if held:
                print(held)
            elif result is not None and not args.quiet:
                print(_scanned_line(root, result, seconds))
            return code
        result = None
        if not getattr(args, 'no_update', False):
            try:
                _, held, result, seconds = _scan_now(root, env, now, None, backfill=False)
            except StoreTooNew:
                raise
            except Exception as error:
                held, result = _failed_line(root, now, error) + ' Showing the stored numbers.', None
            line = held or (_scanned_line(root, result, seconds) if result is not None and result.failed else '')
            if line:
                print(line, file=sys.stderr if as_json else sys.stdout)  # stdout stays one JSON document
        waiting = backfill_waiting(root, now)
        if waiting:
            if result is not None:  # this scan ran: neither busy nor another scan reading
                (start_scan or start_detached_update)(root, None)
            print(waiting_line(waiting), file=sys.stderr if as_json else sys.stdout)
        import sessions_tokens_jobs as per_job  # it imports this module: loaded here, not at the top
        if getattr(args, 'jobs', False):
            report = per_job.job_report(root, None, now, getattr(args, 'weeks', None) or per_job.REPORT_WEEKS)
            print(json.dumps(report) if as_json else '\n'.join(per_job.format_job_report(report)))
            return 0
        project = getattr(args, 'project', None)
        data = summary(root, now, getattr(args, 'weeks', None) or SUMMARY_WEEKS, project)
        unknown = data is None and bool(project) and summary(root, now, 1) is not None
        own = project is None or project.casefold() == per_job.working_project().name.casefold()
        jobs = '' if as_json or data is None or not own else per_job.jobs_line(per_job.job_report(root, None, now))
    except StoreTooNew as error:
        print(error)
        return 1
    if unknown and not as_json:
        print(f'No calls for project {project}.')
        return 0
    print(json.dumps(data) if as_json else '\n'.join(format_tokens(data, jobs)))
    return 0

