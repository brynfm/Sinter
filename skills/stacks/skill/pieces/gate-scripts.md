---
name: gate-scripts
kind: piece
realm: any
status: proven
proven_by: data web app, game project
description: Test, lint/build and run-check scripts: exit non-zero, print only failures, enforce a minimum test count.
---

## Pick it when

- Every project: the user reviews no code; done = gates pass.

## Pros

- Quiet: failures + one summary line naming the log.
- Minimum test count: a vanished suite fails the gate.
- Run check proves the app starts: throwaway DB + page loads, or dedicated server + clients.
- Two tiers: targeted tests while working (what a change can affect), the full suite at key gates. The runner
  (`testing.py`, skill `testing`) is the default selector: it maps changed files to tests. (CIDE runner, 2026-10:
  tiers, record/reuse, budget and timing not yet proven in a project.)
- Record and reuse: a run is recorded against the code's id; the same code, same machine, within the age cap is
  REUSED, not re-run.
- Budget and timing: the full gate has a time budget; the output prints seconds per target and flags OVER BUDGET and
  SLOWER, so a creeping suite shows before it hurts.

## Cons

- Scripts to maintain per project.
- Run checks are the slowest gate: they start the real app or server.
- Several sessions on one machine contend for it -> lock needed.

## Lessons

- Sessions sharing one machine collided on builds and editor runs -> machine-wide gate lock, one gate at a time (a game project, 2026-09).
- Tests that cannot fail prove nothing -> reviewers mutate code to prove a test fails (a trainer web app, 2026-08).
- Golden fixtures (recorded logs) = highest-value test asset (a trainer web app, 2026-08).
- Agents re-ran the whole suite after every step: 133 h of test waits in 14 days, 70% of agents re-ran full suites
  (CIDE, 2026-10) -> targeted while working, full at key gates, a reviewer reads the record.

## Proven by

- A data web app: Python gate scripts; run check on a throwaway DB loads pages (2026-10-21).
- A game project: PowerShell gates, build/test/dedicated server with clients, gate lock; since 2026-08.

## Instead

- CI alone: too late for a session's loop; gates run locally first, CI may run them too.
