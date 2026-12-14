"""Another project's sessions database, read only (j552): `all` and the board's every-project read never make,
upgrade, journal or write a database that is not the caller's own project's. Part of sessions.py, one module per
area (j207)."""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from pathlib import Path

import sessions_store as store

HEADER_BYTES = 20  # SQLite header through bytes 18-19: file format write and read versions
WAL_FORMAT = 2  # either version byte 2 = WAL mode; 1 = rollback journal


class StoreUnfit(store.StoreError):
    """Another project's database whose schema this script's reader does not fit (a table or column missing or
    changed, older or newer): its sessions are listed from Claude Code's records alone (spec J21)."""


@contextlib.contextmanager
def foreign_reading(path: Path) -> Iterator[store.Connection | None]:
    """One read transaction on another project's database at `path`, opened mode=ro (store.connect quotes the
    path in the URI). None: no file (none made) or never filled (version 0: its JSON files are read). Any schema
    is read as it is, older or newer, never upgraded; what the reader cannot fit raises StoreUnfit. A database
    in WAL mode is not opened: a read-only open would make its -wal and -shm files (StoreReadOnly)."""
    if not path.is_file():
        yield None
        return
    if _in_wal_mode(path):
        raise store.StoreReadOnly(path, 'in WAL mode: a read-only open would make its -wal and -shm files')
    conn = store.connect(path, read_only=True)
    try:
        with store.classified(path):
            found = conn.execute('PRAGMA user_version').fetchone()[0]
        if found == 0:
            yield None
            return
        store.begin_read(conn)
        try:
            yield conn
        except store.StoreError:
            raise
        except Exception as error:  # review M1: any reader error (missing column, NULL id) stays this project's
            raise StoreUnfit(path, f'schema {found}, this script reads {store.SCHEMA_VERSION}: {error}') from error
        store.commit(conn)
    finally:
        conn.close()


def _in_wal_mode(path: Path) -> bool:
    try:
        with path.open('rb') as file:
            header = file.read(HEADER_BYTES)
    except OSError as error:
        raise store.StoreBusy(path, str(error)) from error
    return len(header) == HEADER_BYTES and WAL_FORMAT in header[18:20]
