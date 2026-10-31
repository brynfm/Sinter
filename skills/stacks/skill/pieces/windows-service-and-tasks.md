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
- Service host puts the module's own folder on the import path, command line and GUI do not; project module named like a stdlib one shadowed it; failure caught at start, clean exit, looked stopped not broken -> clean the import path at the service entry; traceback in the Application event log; no project module named like stdlib; start test imports through the host's path (pywin32 311, a data web app, by 2026-10).
- Services and scheduled jobs ran from the checkout sessions worked in: uncommitted edits could run in production, a local commit blocked the next fast-forward deploy -> treat that checkout as deployed code; every job builds in a worktree off main; checkout moves only by a deploy pinned to a commit, then service restart. Set up before the first service runs (a data web app, 2026-10).
- Disabled Scheduled Task left data stale ~9 days, unnoticed -> essential upkeep in the always-on service, heals on start and timer; Scheduled Tasks only for jobs needing the user's logins (a data web app, 2026-07).
- Clean service stop exits 0 = intended, restart-on-failure actions never fire -> watchdog decides on restart, from the start (a data web app, 2026-07).
- Watchdog alerted once, silent while the fault lasted 17 h -> escalation ladder: heal, alert again, restart (a data web app, 2026-07).

## Proven by

- A data web app: a background service as a Windows service, jobs as Scheduled Tasks (2026-10-21).

## Instead

- Docker: not used; one Windows box, no need.
- In-process threads -> daemon-thread-jobs for short page jobs only.
