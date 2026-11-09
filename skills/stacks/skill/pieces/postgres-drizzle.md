---
name: postgres-drizzle
kind: piece
realm: web
status: suggested
proven_by:
description: PostgreSQL everywhere (local and production) with Drizzle; two test tiers: PGlite in-process, embedded real Postgres for locks.
---

## Pick it when

- Money or other state where row locks, idempotency and transaction behaviour must match between tests and production.
- A TypeScript app that wants SQL-shaped, typed queries and migrations as plain SQL files.

## Pros

- Same database in dev, tests and production: `FOR UPDATE SKIP LOCKED`, partial unique indexes, real transactions.
- Drizzle is light and SQL-shaped; plain SQL migrations both test tiers apply.
- Fast tier: PGlite in-process, no server, for most tests. Slow tier: embedded real Postgres for race and lock tests on
  the money path.

## Cons

- PGlite serialises transactions: race and lock tests need the real-Postgres tier.
- Drizzle is pre-1.0: stay on 0.x until 1.0 ships; a 2026 CVE is fixed in 0.45.4, so pin at or above it (2026-11).
- A hosted serverless Postgres has its own limits (vercel: pooled transaction mode, compute kept awake by cron).

## Lessons

None recorded: chosen, not built yet.

## Proven by

Not yet used by a project of the user's. Chosen after research and an independent review for a public marketplace web
app taking held payments (PostgreSQL 18, Drizzle 0.45; 2026-11, build not started).

## Instead

- SQLite in dev + Postgres in prod: hides the lock and transaction bugs that cost money (2026-11).
- Prisma: heavier client, less SQL control (2026-11).
- A local single-user Python app -> sqlite-sqlalchemy-alembic (proven).
