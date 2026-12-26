"""merge's proof (j219, spec 2026-11-30 M10): after a fold the target's open counts equal the parties' sum, and no
merge record leaves an orphan. Reads only. Apply runs it inside its write transaction (any line -> rollback); merge
--check and the board on the committed database. A low part (store, base, files, agreement, coordination, directory,
role work only): the board calls it (`board_orphans`, `live_names`). Part of sessions.py, one module per area."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

import sessions_role_work as work
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import DATABASE, SESSION_ID, SHELF_PREFIX
from sessions_files import _reading
from sessions_agreement import project_spaces, Space
from sessions_coordination import Coordinator, CoordinatorRecord, plan_items
from sessions_seat import record_in
from sessions_directory import Directory

BOARD_ORPHANS = 'orphans: {count} after merges: merge --check'  # the board's line, spec M10
ORPHAN_ROW = '{table} row {row}: {column} {value} has no sessions row'
ORPHAN_KEY = 'coordinator {where}: {field} {sid} resolves to no session'
ORPHAN_NAME = '{where}: {field} {name} is a retired name, merged into {new}'
COUNTS_OFF = 'counts: target {target} holds {after} open {what}, the parties held {before}'

# Spec M10's integer references, (table, column, rows that count): jobs and projects open only (a closed row is
# history); the rest have no closed state. Only references to the record's own rows count (R5: a dangling reference
# no merge made is not a merge's orphan, and would block every merge).
_REFERENCES = (
    ('jobs', 'owner', 'closed_at IS NULL'), ('jobs', 'origin_from', 'closed_at IS NULL'), ('waits', 'session', '1'),
    ('waits', 'on_session', '1'), ('asks', 'session', '1'), ('ask_answers', 'session', '1'),
    ('projects', 'lead', 'closed_at IS NULL'), ('starts', 'session', '1'), ('former_ids', 'session', '1'),
    ('merged_sessions', 'target', '1'), ('merges', 'target', '1'), ('relayed_answers', 'session', '1'),
    ('relayed_answers', 'recorder', '1'),  # IN (marks) skips a NULL recorder
    # j478 schema 21: every sessions key (sessions_notes_store._SESSION_KEYS); rows never close
    ('notes', 'owner', '1'), ('notes', 'origin_from', '1'), ('notes', 'read_by', '1'), ('job_links', 'by', '1'),
    ('refused', 'target', '1'), ('refused', 'sender', '1'),
    ('role_members', 'session_row', '1'))  # j508 schema 22: the role tables' one integer key


@dataclass(frozen=True)
class _Reading:
    """What every record's proof reads, read once: the board proves every record on each render."""
    coordinator: CoordinatorRecord | None
    spaces: tuple[Space, ...]
    known: frozenset[str]  # conversation ids that resolve: sessions, former_ids, every merge record's ids
    live: frozenset[str]  # names a live session goes by, trimmed and casefold


def _folded(name: str) -> str:
    return name.strip().casefold()


def _open_counts(conn: store.Connection, row: int) -> dict[str, int]:
    """One party's open jobs by origin and its open asks: the planner's before-counts shape (sessions_merge)."""
    found = {item['origin']: item['n'] for item in conn.execute(
        'SELECT origin, COUNT(*) AS n FROM jobs WHERE owner = ? AND closed_at IS NULL GROUP BY origin', (row,))}
    found['asks'] = conn.execute('SELECT COUNT(*) FROM asks WHERE session = ?', (row,)).fetchone()[0]
    return found


def _count_lines(conn: store.Connection, target: int, before: Mapping) -> list[str]:
    """The target's counts now against the sum over every party before (none closed by the fold: spec M10)."""
    wanted: dict[str, int] = {}
    for party in before.values():
        for key, number in (party.items() if isinstance(party, Mapping) else ()):
            if isinstance(number, int) and not isinstance(number, bool):
                wanted[key] = wanted.get(key, 0) + number
    after = _open_counts(conn, target)
    return [COUNTS_OFF.format(target=target, after=after.get(key, 0), before=wanted.get(key, 0),
                              what='asks' if key == 'asks' else f'{key} jobs')
            for key in sorted(set(wanted) | set(after), key=lambda key: (key == 'asks', key))
            if after.get(key, 0) != wanted.get(key, 0)]


def _record_rows(record: store.MergeRecord) -> list[int]:
    """The sessions rows a record names: its target and each source's old row."""
    rows = {record.target, *(source.get('old_id') for source in record.sources)}
    return sorted(row for row in rows if isinstance(row, int) and not isinstance(row, bool))


def _reference_orphans(conn: store.Connection, record: store.MergeRecord) -> list[str]:
    rows = _record_rows(record)
    if not rows:
        return []
    marks = ', '.join('?' * len(rows))
    return [ORPHAN_ROW.format(table=table, row=found['number'], column=column, value=found['ref'])
            for table, column, counted in _REFERENCES
            for found in conn.execute(f'SELECT rowid AS number, {column} AS ref FROM {table} WHERE {counted} AND '
                                      f'{column} IN ({marks}) AND {column} NOT IN (SELECT id FROM sessions) '
                                      'ORDER BY rowid', rows)]


def _party_ids(conn: store.Connection, record: store.MergeRecord) -> set[str]:
    """The conversation ids a record's parties go by: each source's recorded ids, and the current and former ids of
    every row the record names (the target; a source row a faulty fold left)."""
    found = {sid for source in record.sources for sid in source['ids']}
    rows = _record_rows(record)
    if rows:
        marks = ', '.join('?' * len(rows))
        found |= {row[0] for row in conn.execute(f'SELECT conversation_id FROM sessions WHERE id IN ({marks}) UNION '
                                                 f'SELECT conversation_id FROM former_ids WHERE session IN ({marks})',
                                                 [*rows, *rows])}
    return found


def _coordinator_entries(coordinator: CoordinatorRecord) -> list[tuple[str, str, str, str | None]]:
    """(where, field, conversation id, name) for each id the coordinator's record keys or names, read as
    sessions_coordination reads it (a damaged entry is no reference): holder, grants, parks, triage, plan. Name: None
    for a keyed part; a plan item's `name` ('' when it has none)."""
    found: list[tuple[str, str, str, str | None]] = [
        *([('holder', 'id', coordinator.holder, None)] if isinstance(coordinator, Coordinator) else []),
        *(('grants', 'key', grant.session_id, None) for grant in coordinator.grants)]
    for part in ('parks', 'triage'):
        raw = coordinator.data.get(part)
        found += [(part, 'key', key, None) for key, value in (raw.items() if isinstance(raw, dict) else ())
                  if isinstance(key, str) and SESSION_ID.fullmatch(key) and isinstance(value, dict)]
    return found + [(f"plan {item['id']}", 'sessionId', item['sessionId'],
                     item['name'] if isinstance(item.get('name'), str) else '')
                    for item in plan_items(coordinator.data)]


def _key_orphans(conn: store.Connection, record: store.MergeRecord, reading: _Reading,
                 names: set[str]) -> list[str]:
    """Coordinator entries naming one of the record's parties whose id resolves through neither sessions, former_ids
    nor a merge record's ids. Names a party (task 7 I1 ruling): a keyed part by one of its ids; a plan item by NEW or
    a retired name (`names`). Another session's entry is no merge's orphan (spec R5): a grant or park for a running
    session not written yet has no row, and a park stands until lifted. A party's id resolves through the record by
    construction: the lines come from plan items."""
    if reading.coordinator is None:
        return []
    parties = _party_ids(conn, record)
    return [ORPHAN_KEY.format(where=where, field=field, sid=sid)
            for where, field, sid, name in _coordinator_entries(reading.coordinator)
            if (sid in parties if name is None else _folded(name) in names) and sid not in reading.known]


def _name_orphans(conn: store.Connection, record: store.MergeRecord, reading: _Reading,
                  retired: set[str]) -> list[str]:
    """Open jobs (owner_name), plan items and Spaces `sessions:` entries naming one of the record's retired names. A
    building role's name stands for the role in Spaces and on its shelf's jobs: neither is left over."""
    if not retired:
        return []
    named: list[tuple[str, str, str]] = [
        (f"jobs row {row['id']}", 'owner_name', row['owner_name']) for row in conn.execute(
            'SELECT id, owner_name FROM jobs WHERE closed_at IS NULL AND owner_name IS NOT NULL AND owner NOT IN '
            '(SELECT id FROM sessions WHERE substr(conversation_id, 1, ?) = ?) ORDER BY id',
            (len(SHELF_PREFIX), SHELF_PREFIX))]
    named += [(f"coordinator plan {item['id']}", 'name', item['name'])
              for item in (plan_items(reading.coordinator.data) if reading.coordinator is not None else ())
              if isinstance(item.get('name'), str)]
    listed = [(space.name, entry) for space in reading.spaces for entry in space.sessions if _folded(entry) in retired]
    role_names = work.building_names(conn, {_folded(entry) for _, entry in listed})
    named += [(f'Spaces {space}', 'sessions entry', entry) for space, entry in listed
              if _folded(entry) not in role_names]
    return [ORPHAN_NAME.format(where=where, field=field, name=name, new=record.new_name)
            for where, field, name in named if _folded(name) in retired]


def _record_orphans(conn: store.Connection, record: store.MergeRecord, reading: _Reading) -> list[str]:
    """Spec M10's three orphan kinds for one record. Retired: its names no live session goes by."""
    retired = {_folded(name) for name in record.names} - reading.live
    return (_reference_orphans(conn, record) + _key_orphans(conn, record, reading, retired | {_folded(record.new_name)})
            + _name_orphans(conn, record, reading, retired))


def _spaces_of(conn: store.Connection) -> tuple[Space, ...]:
    """The board agreement's Spaces (project_spaces), the project read off the database's path (`<root>/` +
    DATABASE); none when the database sits elsewhere or the agreement does not decode (project_spaces catches OSError
    only). read_text there: universal newlines (a CRLF agreement exists in the wild)."""
    path = Path(conn.path)
    if path.parts[-len(DATABASE.parts):] != DATABASE.parts:
        return ()
    try:
        return project_spaces(path.parents[len(DATABASE.parts) - 1]).spaces
    except ValueError:
        return ()


def _proof_reading(conn: store.Connection, records: list[store.MergeRecord], data: object, spaces: tuple[Space, ...],
                   live: set[str] | None) -> _Reading:
    """One reading for `records`' proofs. Live: has_file 1 rows not a merged conversation, by sessions.name, plus
    `live` (the directory's names, titles included, from a caller that holds it)."""
    merged = {sid for each in records for source in each.sources for sid in source['ids']}
    known = {row[0] for row in conn.execute('SELECT conversation_id FROM sessions UNION '
                                            'SELECT conversation_id FROM former_ids')} | merged
    names = [row['name'] for row in conn.execute(
        'SELECT conversation_id, name FROM sessions WHERE has_file = 1 AND name IS NOT NULL')
        if row['conversation_id'] not in merged]
    return _Reading(coordinator=record_in(conn, data), spaces=spaces, known=frozenset(known),
                    live=frozenset(_folded(name) for name in (*names, *(live or ()))))


def db_proof(conn: store.Connection, record: store.MergeRecord, before: dict | None, data: dict | None = None,
             live: set[str] | None = None, known: Iterable[str] = ()) -> list[str]:
    """Spec M10's failures for one merge record, a line each naming table, row and reference; [] = proved.
    `before` (apply, inside its transaction): every party's open counts as the planner took them (`MergePlan.counts`
    shape); the target's now must equal their sum, and the agreement is skipped: apply writes it after commit (spec
    M5), so its Spaces still list the sources. `before` None (merge --check, the board): no equation, Spaces read.
    `data`: the coordinator's record (None: read from the database). `live`: names live sessions go by, titles
    included (a caller holding the directory passes them; None: sessions.name only). `known`: conversation ids that
    resolve though no row holds them yet: apply's caller after a /clear, the target not yet written under it (task 9:
    a plan item named NEW under that id is the target's, never an orphan)."""
    with store.classified(conn.path):
        lines = _count_lines(conn, record.target, before) if before is not None else []
        reading = _proof_reading(conn, [*store.merge_records(conn), record],
                        data if data is not None else store.read_coordinator(conn),
                        _spaces_of(conn) if before is None else (), live)
        reading = replace(reading, known=reading.known | frozenset(known))
        return lines + _record_orphans(conn, record, reading)


def merge_orphan_count(conn: store.Connection, live: set[str] | None = None) -> int:
    """Orphans left by merges (the board's line, spec M10): the orphan lines over every record, each line once (a
    plan item for a shared NEW shows from every record); a record whose target has no sessions row is skipped. The
    records, coordinator and agreement read once. `live`: as db_proof's."""
    with store.classified(conn.path):
        if not store._has_merges(conn):
            return 0
        records = store.merge_records(conn)
        reading = _proof_reading(conn, records, store.read_coordinator(conn), _spaces_of(conn), live)
        return len({line for record in records if store.conversation_of(conn, record.target, kept=True) is not None
                    for line in _record_orphans(conn, record, reading)})


def live_names(directory: Directory) -> set[str]:
    """The names live sessions go by, titles included, merged conversations left out: `live` for db_proof and
    merge_orphan_count (a later session going by a retired name through its title alone keeps that name live)."""
    merged = directory.merged.ids
    names = {row.name for row in directory.running if row.name and row.merged_into is None}
    names |= {entry.name for entry in (*directory.dormant, *directory.old) if entry.name}
    return names | {file.name for sid, file in directory.files.items()
                    if sid not in merged and file is not None and file.name}


def board_orphans(project: Path, directory: Directory) -> int:
    """The board's orphan count (spec M10): read only when the project holds a merge record whose target has a row
    (the directory's lookup), so a board without merges reads nothing more; a store error counts none."""
    merged = directory.merged
    if not (merged.ids or merged.names or merged.new_names):
        return 0
    try:
        with _reading(project) as conn:
            return 0 if conn is None else merge_orphan_count(conn, live_names(directory))
    except store.StoreError:
        return 0
