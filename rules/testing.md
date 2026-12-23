# Testing: light by default, one targeted run per job

Testing must not slow the work (owner 2026-12-16): waiting for a test turn counts as testing. A project's harden or
release stage may demand more. Runner: `python ~/.claude/skills/testing/testing.py`
(`$CLAUDE_CONFIG_DIR/skills/...` when set; `python3` where `python` is absent), for a project with `.claude/tests.json`.

- While building: no test runs, no test-first ceremony.
- Test at the seam: each module's interface, by a handful of tests. New code gets one only where its seam has none
  and a break hurts (guards, data, history, money, concurrency, netcode, security, deployments). No internals, none
  for wording, docs or config. Look inside only when a seam test fails.
- Delete tests that do not earn their keep (inside a working seam, wording pins, duplicates, chronic flakes), by
  kinds the owner approves (the project's record); one that caught a real bug stays. A failing test is fixed, deleted
  only under such a kind, or reported; never loosened to pass.
- Budget: test machine time per kind of day (map `day_budget`): measured, a warning, never a per-session cap; the
  testing role owns it, owner gets a weekly line.
- A job gets ONE targeted run, when finished (the runner enforces it): `testing.py run --since <BASE> --job j<id>` (or
  its branch or commit subjects name it), by whoever wrote the code; a builder's run counts. After a failure: fix,
  then `run --failed`: what failed, plus what the fix newly touches (the runner picks it). Your own run: the turn's last step, `run_in_background`, `cd <tree> && python
  <testing.py> run ... --queue > <file> 2>&1`; end the turn; its end wakes you: read the file's tail; `reserved` ->
  again. Builder agents, or no background tasks (Pi, Codex, chat): foreground.
  No map -> the touched files' own tests, once. Never `--files <a test file>` (selects every reader). Nobody re-runs a
  recorded run: quote `testing.py status --json` lines.
- A failure in code the change did not touch: name it not yours; alone (`testing.py run --one TARGET TEST`) it
  passes -> flaky, report; fails again -> tell the coordinator (else the owner), never fix it.
- Risky areas (above) pass their run before landing. A project with a behind runner: other work lands after
  a quick check (builds, starts, the change used once) and its tests run behind; a reported failure -> the session
  that landed it fixes first, else reverts.
- Engine runs, netchecks, builds used as checks and project gate scripts are test runs: once per job or push, never
  per step; a caller doing so: change it.
- Three tiers: the job run (above); the main run (publish, a playtest, others the project's CLAUDE.md names, before
  irreversible work such as history rewrites or data migrations, or the user asks): top seam tests, at most half of
  all (`main: true` targets in tests.json; none: full); the full run, every test, only before production:
  `testing.py run --full --fresh`. A push and its publish need neither when every change in the range passed its own
  run (`testing.py covered`); an uncovered range needs the main run and a targeted run of what it touches,
  passed on a clean tree at the tip, run by the coordinator, else the pushing session. None per job, plan, landing, merge. Failures go to the
  commit's session.
- Test-count ceiling scaled to the project's size (the project's record); past it, delete before adding.
- A job that changes what a person sees or runs ends with one real run of that use (`run` skill, command or
  page), its result quoted; tests alone do not close it. Cannot run here -> unverified, and why.
- A test of a bug that deletes, overwrites or writes outside the test: confine it (temp working folder, every root
  redirected, a guard) before its first failing run.
- Machine load never holds a run. Exit 75 PAUSED = a heavy program the user named runs, or memory cannot hold one
  worker: report `not run: PAUSED`, run later. Exit 75 `reserved` = another run's turn: own run: above; else
  `testing.py turn --wait` in the foreground, then run at once.
- Exit 3 CANNOT RUN = unverified, report it. Exit 2 NOT COVERED = run the affected targets (`--target`) or add the
  paths to the map; docs only -> none. Long runs otherwise: foreground, timeout covering it, never polled.
- OVER BUDGET, SLOWER, FELL BACK, CHECK DUE -> the project's testing role (skill `testing`, check mode).
- Precedence: overrides every skill's or prompt's demand for more tests or runs (superpowers test-driven-development,
  verification-before-completion, executing-plans, subagent-driven-development, dispatching-parallel-agents): a plan's
  test command = the job-end run; its PASS and REUSED lines are their evidence. Only a project's CLAUDE.md
  naming key moments, or the user, adds runs.

