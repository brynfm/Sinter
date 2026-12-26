"""merge's row numbers, kept in its record: how far each table counted in the database copy the merge took, and when it
had written. They tell that copy from any other, and the rows written between the two, by no clock. Part of
sessions.py, one module per area."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import sessions_store as store
from sessions_foreign_store import foreign_reading

COPY_KEY, READ_KEY, READ_BEFORE_KEY = 'copy', 'read', 'read_before'
NOT_PARTIES = ('undone', COPY_KEY)  # keys of a record's `counts` that hold no party's counts
# None gives a number out twice: AUTOINCREMENT, or a history no row leaves; msg_log loses its oldest rows alone
MARKED = ('jobs', 'notes', 'asks', 'messages', 'refused', 'projects', 'job_history', 'project_history', 'role_log',
          'msg_log')
READERS = {'notes': 'read_by', 'messages': 'collected_by'}  # set on an old row, with no number of its own


@dataclass(frozen=True)
class Taken:
    """The copy as made."""
    highest: Mapping[str, int]
    read: Mapping[str, frozenset[int]]  # READERS' rows somebody had read


@dataclass(frozen=True)
class Marks:
    numbers: Mapping[str, tuple[int, int]]  # MARKED: the highest in the copy, the highest once the merge had written
    read: Mapping[str, frozenset[int]]  # READERS' rows a party read between the two
    read_before: Mapping[str, str]  # READERS' rows the copy holds read, by `read_digest`; empty: the merge kept none

    def is_between(self, table: str, number: int) -> bool:
        copied, written = self.numbers[table]
        return copied < number <= written


def highest_numbers(conn: store.Connection) -> dict[str, int]:
    """By MARKED table, any schema: 0 for one it lacks. A chat's questions are written anew with every change of it, so
    their rowids say nothing: the project's question number, never given again, stands for them."""
    with store.classified(conn.path):
        return {table: 0 if not store._has_table(conn, table) else store.last_ask_id(conn) if table == 'asks' else
                conn.execute(f'SELECT COALESCE(MAX(rowid), 0) FROM {table}').fetchone()[0] for table in MARKED}


def take(path: Path) -> Taken:
    """Read from the copy's file: the live store may be written between the copy and this."""
    with foreign_reading(path) as conn:
        if conn is None:
            raise store.StoreDamaged(path, 'the copy is empty')
        return Taken(highest_numbers(conn), read_rows(conn))


def read_rows(conn: store.Connection) -> dict[str, frozenset[int]]:
    """By READERS table, any schema: the rows somebody had read."""
    return {table: frozenset(row['id'] for row in conn.execute(f'SELECT id FROM {table} WHERE {column} IS NOT NULL'))
            if store._has_table(conn, table) else frozenset() for table, column in READERS.items()}


def read_digest(rows: Mapping[str, frozenset[int]]) -> dict[str, str]:
    return {table: hashlib.sha256(' '.join(map(str, sorted(numbers))).encode()).hexdigest()[:16]
            for table, numbers in rows.items()}


def recorded(conn: store.Connection, target: int, taken: Taken) -> dict:
    """The record's COPY_KEY, in the merge's transaction once its folds are written: {table: [copied, written]}, and
    under READ_KEY the rows with a party's read that the copy holds unread or lacks."""
    highest = highest_numbers(conn)
    held = {'notes': target, 'messages': str(target)}
    return {**{table: [taken.highest[table], highest[table]] for table in MARKED},
            READ_BEFORE_KEY: read_digest(taken.read),
            READ_KEY: {table: [row['id'] for row in conn.execute(
                f'SELECT id FROM {table} WHERE {column} = ? ORDER BY id', (held[table],)) if row['id'] not in taken.read[table]]
                for table, column in READERS.items()}}


def marks_of(record: store.MergeRecord) -> Marks | None:
    """None: a merge that kept none, or no numbers that can be read."""
    kept = record.counts.get(COPY_KEY)
    read = kept.get(READ_KEY) if isinstance(kept, dict) else None
    if not isinstance(kept, dict) or not isinstance(read, dict):
        return None
    pairs = {table: _numbers(kept.get(table)) for table in MARKED}
    rows = {table: _numbers(read.get(table)) for table in READERS}
    if None in rows.values() or any(pair is None or len(pair) != 2 for pair in pairs.values()):
        return None
    before = kept.get(READ_BEFORE_KEY)
    before = before if isinstance(before, dict) else {}
    return Marks({table: (pair[0], pair[1]) for table, pair in pairs.items() if pair is not None},
                 {table: frozenset(numbers or ()) for table, numbers in rows.items()},
                 {table: before[table] for table in READERS if isinstance(before.get(table), str)})


def _numbers(found: object) -> list[int] | None:
    return found if isinstance(found, list) and all(type(each) is int for each in found) else None
