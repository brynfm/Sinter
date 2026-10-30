---
name: windows-service-and-tasks
kind: piece
realm: any
status: proven
proven_by: data web app
description: Long-running workers as a Windows service with a single-runner lease; unattended jobs as Scheduled Tasks.
---

## Pick it when

- Hosting = the user's own Windows box; worker must outlive the GUI (long-running workers).
- Unattended periodic jobs needing the user's own logins.

## Pros

- Service (pywin32) restarts with the machine; separate from the GUI process.
- Single runner lease = OS file lock (ADR-0101): never two runners.
- Scheduled Tasks in user context keep the user's `claude login`.
- LAN access via `--host 0.0.0.0`; no Docker.

## Cons

- Windows only; pywin32 dependency.
- No container isolation; machine = production.

## Lessons

- A service lacks the user's `claude login` -> unattended jobs as Scheduled Tasks in user context (a data web app, by 2026-10).

## Proven by

- A data web app: a background service as a Windows service, jobs as Scheduled Tasks (2026-10-21).

## Instead

- Docker: not used; one Windows box, no need.
- In-process threads -> daemon-thread-jobs for short page jobs only.
