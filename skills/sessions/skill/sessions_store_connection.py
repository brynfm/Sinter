"""The sessions database's connection. Another chat may write beside the database at any moment, so: every lock taken from
outside a transaction goes through sqlite_journal.Guard, the journal's name is looked at before the first write, and no
transaction ends by SQLite's own ROLLBACK, which reads the open journal's end and deletes the file named there.
sessions_store opens it. Limits: SQLite rolls back by itself on a full disk or a failed read or write, as when another
program locks bytes of the file, and when a connection is dropped unclosed."""
from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlite_journal import FIRST_READ, Guard, places_of, refuse_linked

READING = frozenset({'SELECT', 'VALUES', 'EXPLAIN', 'PRAGMA', 'SAVEPOINT', 'RELEASE', 'COMMIT', 'END', 'ROLLBACK'})


class Connection(sqlite3.Connection):
    """A connection that knows its file, for the errors' words; `pending`: calls for after its commit
    (sessions_store.after_commit). `guard`: a writing one's; None = read only, which plays no journal back."""

    path: Path
    _places: list[str] | None = None  # sqlite_journal.places_of `path`, once
    pending: list[Callable[[], None]]
    guard: Guard | None = None
    _wrote = False  # in the open transaction
    _is_locked = False  # a plain BEGIN waits with its lock for the first read: slow work may come before that
    is_held = False  # by sqlite_journal: a reader kept its undo from ending
    _is_closed = False

    def execute(self, sql: str, parameters: Any = (), /) -> sqlite3.Cursor:
        if self.guard is None:
            if not self.in_transaction:
                self._places = self._places or places_of(self.path)
                refuse_linked(self._places)
            return super().execute(sql, parameters)
        if self.is_held:
            raise sqlite3.OperationalError('database is locked')
        words = sql.upper().replace(';', ' ').split(None, 2)
        verb = words[0] if words else ''
        writes = verb not in READING or (verb == 'PRAGMA' and 'USER_VERSION' in sql.upper() and ('=' in sql or '(' in sql))
        if self.in_transaction:
            if verb == 'ROLLBACK' and words[1:2] != ['TO']:
                self._undo()
                return self.cursor()
            if verb not in ('COMMIT', 'END'):
                self._lock()
            if writes:
                self._before_a_write()
            return super().execute(sql, parameters)
        if verb == 'BEGIN':
            return self._begin(sql)
        if not writes:
            return self.guard.take(self, lambda: super(Connection, self).execute(sql, parameters))
        self._begin('BEGIN IMMEDIATE')  # its own commit would wait for the guard
        try:
            cursor = self.execute(sql, parameters)
            self.execute('COMMIT')
            return cursor
        except BaseException:
            self._undo()
            raise

    def executemany(self, sql: str, parameters: Any, /) -> sqlite3.Cursor:
        if self.guard is not None:
            if not self.in_transaction:
                raise sqlite3.ProgrammingError('executemany needs an open transaction')
            self._lock()
            self._before_a_write()
        return super().executemany(sql, parameters)

    def executescript(self, sql: str, /) -> sqlite3.Cursor:
        if self.guard is not None:
            raise sqlite3.ProgrammingError('executescript ends the open transaction and starts its own')
        return super().executescript(sql)

    def backup(self, target: sqlite3.Connection, **options: Any) -> None:
        if self.guard is None:
            return super().backup(target, **options)
        if self.in_transaction:
            self._lock()
            return super().backup(target, **options)
        self._begin('BEGIN')
        try:
            self._lock()
            super().backup(target, **options)
        finally:
            self._undo()

    def rollback(self) -> None:
        self._undo()

    def close(self) -> None:
        if self._is_closed:
            return
        if self.guard is not None:
            self._undo()
            self.guard.close()
        self._is_closed = True
        if not self.is_held:
            super().close()

    def _begin(self, sql: str) -> sqlite3.Cursor:
        assert self.guard is not None
        self._wrote, self._is_locked = False, sql.split() != ['BEGIN']
        try:
            return self.guard.begin(self, sql)
        except BaseException:
            self.is_held = self.in_transaction
            raise

    def _lock(self) -> None:
        if not self._is_locked and self.guard is not None:
            self.guard.take(self, lambda: super(Connection, self).execute(FIRST_READ).fetchone())
            self._is_locked = True

    def _before_a_write(self) -> None:
        """The first write opens the journal, through a link put under its name since the lock."""
        if self.is_held:
            raise sqlite3.OperationalError('database is locked')
        if not self._wrote and self.guard is not None:
            self.guard.look()
        self._wrote = True

    def _undo(self) -> None:
        if self.is_held or not self.in_transaction:
            return
        if self.guard is None:
            super().execute('ROLLBACK')
        else:
            self.is_held = not self.guard.end(self, self._wrote)
