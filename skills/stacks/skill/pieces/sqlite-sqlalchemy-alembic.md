---
name: sqlite-sqlalchemy-alembic
kind: piece
realm: any
status: proven
proven_by: data web app, trainer web app
description: SQLite WAL + SQLAlchemy 2 ORM + Alembic behind a repository layer; schema kept Postgres-portable.
---

## Pick it when

- Single-machine app, one writer process at a time; data must survive schema changes.

## Pros

- No server; WAL lets readers run beside the writer; `foreign_keys` on.
- Alembic migrations; UTC timestamps; schema written to be Postgres-portable (CI has not proven it).
- SQLAlchemy Core for hot bulk inserts (a trainer web app).
- Repository layer: nothing above it imports SQLAlchemy -> engine swappable.

## Cons

- One writer: a stranded transaction locks everyone (`database is locked`).
- Portability discipline: no SQLite-only types or behaviour.

## Lessons

- Stranded transaction with no rollback froze the app 17 h (`database is locked`, 2026-07-10) -> one transaction seam (a data web app, 2026-07).
- Tuning `wal_autocheckpoint` -> one checkpoint owner instead (a data web app ADR-0143, by 2026-10). Case: steady readers starved automatic checkpoints, WAL past 2 GB, long writer lock waits -> also split large writes into bounded chunks (a data web app, 2026-07).
- Eight worker threads shared one connection; comment read `threadsafety=3` as safe, but it protects only SQLite's own structures, not statements and commits running together; intermittent errors looked like separate faults -> one connection per thread (a data web app, by 2026-10).
- Deleted superseded rows lose history -> mark superseded, never delete (a trainer web app, 2026-08).

## Proven by

- A data web app: app data, before 2026-07 (2026-10-21).
- A trainer web app: event logs, Core bulk inserts; 2026-08.

## Instead

- Postgres: deferred, "the engine didn't cause the incident - the discipline did" (ADR-0146). Swap in for
  multi-user or networked hosting; schema written to be portable, unproven.
