---
name: gate-scripts
kind: piece
realm: any
status: proven
proven_by: data web app, game project, native desktop app
description: Test, lint/build and run-check scripts: exit non-zero, print only failures, enforce a minimum test count.
---

## Pick it when

- Every project: the user reviews no code; done = gates pass.

## Pros

- Quiet: failures + one summary line naming the log.
- Minimum test count: a vanished suite fails the gate.
- Run check proves the app starts: throwaway DB + page loads, or dedicated server + clients.
- Three tiers: targeted tests once per job (what a change can affect), the main run (top seam tests) at key gates, the
  full suite before production. The runner
  (`testing.py`, skill `testing`) is the default selector: it maps changed files to tests. (Sinter runner: tiers,
  record/reuse, budget and timing tried in a native desktop app, days not weeks, 2026-10-30.)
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
- Tests that cannot fail prove nothing -> reviewers mutate code to prove a test fails (a trainer web app, 2026-08). Second project: four tests in one branch could not fail, all found by mutation, none by reading (a data web app, 2026-08).
- Golden fixtures (recorded logs) = highest-value test asset (a trainer web app, 2026-08).
- Agents re-ran the whole suite after every step: 133 h of test waits in 14 days, 70% of agents re-ran full suites
  (Sinter, 2026-10) -> targeted while working, full at key gates, a reviewer reads the record.
- Run check passed with no game code exercised: default map had no game mode, players joined as spectators -> assert from the server log: requested map loaded, expected mode ran, enough players joined and got characters. Process start is never success (a game project, by 2026-10).
- Gates opened windows, pulled the user out of full-screen games, competed for the machine -> run hidden or offscreen; refuse to start while a named game runs; distinct exit code = paused, not failed (a game project, 2026-09).
- Blanket stop-on-error catches no failure that raises no error (handle that did nothing, stale report not cleared), replaces the reason with a stack trace -> assert the outcome, print a plain reason, exit non-zero (a game project, by 2026-10).
- One timeout budget for start-up + run reported a slow start as a missing result -> separate clocks; message names which ran out (a game project, 2026-10).
- Effect systems create nothing without a renderer: a count under a null renderer reads zero for working and broken code alike -> count your own code's decisions (a game project, by 2026-10).
- Gate piped into a take-first-N filter stopped right after the build, read as failure -> filter without stopping, or capture output first (a game project, 2026-09).
- ~280,000 old test folders filled the temp folder -> tests remove theirs on exit; gate gives each run its own temp folder, fails a passing run that leaves anything; better than periodic clean-up, a new leak shows at once (a native desktop app, 2026-10).
- User data that cannot be rebuilt, tests exercising delete and overwrite -> guard snapshots real data folders before the suite, fails the run if data changed or went missing; data-folder lookup refuses a non-temp folder under test (a native desktop app, 2026-10).
- Guard failed with no test failing: the app running on the same machine made a new data file -> guard must allow for a live copy; logs that only grow pass; new or growing data files undecided at 2026-10-31 (a native desktop app).
- Failing-first run executes the unfixed code: delete-function test redirected the project root, unfixed code resolved a relative path against the current folder, deleted a real git-ignored folder -> confine before the first run: current folder = temp folder, every case path under it, never a real project path as a test value (a data web app, 2026-10).
- Time budget flagged over while other work loaded the machine, raised once from 28 runs, flagged again under load -> set budgets from a spread of runs; read a flag beside the machine's load before raising it (a native desktop app, 2026-10).
- Calculation results can change while every unit test passes -> golden gate re-runs reference cases against recorded numbers; input-data fingerprint tells a data change from a code change. ~7 min (2026-10): runs on calculation-code changes only. Re-record only with a stated reason, in the code change's commit (a data web app, since 2026-10).

## Proven by

- A data web app: Python gate scripts; run check on a throwaway DB loads pages (2026-10-21).
- A game project: PowerShell gates, build/test/dedicated server with clients, gate lock; since 2026-08.
- A native desktop app: PowerShell gates, data guard, temp-folder check; since 2026-10.

## Instead

- CI alone: too late for a session's loop; gates run locally first, CI may run them too.
