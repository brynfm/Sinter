---
name: encrypted-archive-backup
kind: piece
realm: any
status: proven
proven_by: data web app
description: Scripted 7-Zip encrypted archive copied to a synced folder, for data and secrets git does not hold; proven by a restore.
---

## Pick it when

- Project holds data and secrets git does not, or has no git remote: history on one disk only.
- Skill `backup` plans where it goes and proves it.

## Pros

- Each run tests the archive, compares its listing with the plan, checks a wrong password is refused, copies off the machine, keeps the newest three.
- Services keep working during a backup; database snapshots taken while they run.
- 1.93 GB in 3 min with the machine in use (2026-10-31). Restore proved it (2026-10-22).

## Cons

- Sync client must be running; a synced folder = a single off-machine copy.
- User runs it, types the password in their own terminal: not unattended.

## Lessons

- 7-Zip reads the password from stdin (bare `-p` on write, none on read), never the command line.
- Slow runs blamed on git history; real cost a large data file, fix the compression level: level 5 ~5x the time for a quarter less space vs level 1 (a data web app, by 2026-10).
- Runtime lock files restored with the archive make a restored service think another runs -> leave them out (a data web app, by 2026-10).

## Proven by

- A data web app: archive about 2 GB, PowerShell script, Google Drive synced folder; since 2026-09.

## Instead

- Archiving by hand: replaced.
- Leaving the large re-downloadable cache out by default: kept as an opt-in fast mode.
