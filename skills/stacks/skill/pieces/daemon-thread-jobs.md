---
name: daemon-thread-jobs
kind: piece
realm: any
status: proven
proven_by: data web app
description: Small in-process registry of named daemon threads for a local GUI's background jobs.
---

## Pick it when

- Localhost single-user GUI starts page jobs (long computations, imports) and shows progress.

## Pros

- ~100 lines; no broker, no extra process, no deploy.
- Named jobs: page can find, poll, refuse a duplicate.

## Cons

- Jobs die with the app; no retry or queue persistence.
- GIL: CPU-heavy work stalls the GUI -> run it out of process.

## Lessons

None recorded.

## Proven by

- A data web app: page jobs in its Dash GUI; ADR-0052 (2026-10-21).

## Instead

- Celery, Dash background callbacks: rejected, too heavy for a localhost single-user GUI (ADR-0052).
- ML training: out of process. Long-running workers -> windows-service-and-tasks.
